"""Run the student planner's real scripts in a DOM, on replies the real server gives.

The page is rendered by its view, and the drafts it reads come from the endpoints it calls, in
English and in Arabic: a field renamed on one side fails here. Then
``tests/frontend/student-planner.test.cjs`` runs ``static/js/page-student-planner.js`` and
``static/js/plan-week.js`` unmodified in jsdom. What a server cannot be asked for (a lost
connection, two windows, an expired plan) is scripted there. No browser, server or network is
used. Install the locked development dependencies with ``npm ci`` first.

The "send to my advisor" box is run the same way, on pages rendered with timetable requests
switched on and with the replies the send endpoint gave: a registered student's, and one whose
term holds only an expected timetable.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from django.urls import reverse

from core.models import PlannerDraft, StudentTermSection, TermSectionMeeting, TimetableRequest
from core.services import rate_limit
from core.services import timetable_request as requests
from core.services.academic_settings import save_defaults
from tests import student_planner_support as sp
from tests import timetable_request_support as tr

ROOT = Path(__file__).resolve().parents[1]
FORECAST_SID, EMPTY_SID = 4777003, 4777004


def _node() -> str:
    node = shutil.which("node")
    if not node or not (ROOT / "node_modules/jsdom/package.json").is_file():
        pytest.skip("Student planner DOM tests require Node.js and the locked npm ci dependencies")
    return node


def _run(suite: str, env: dict[str, str] | None = None, pattern: str = "") -> str:
    only = [f"--test-name-pattern={pattern}"] if pattern else []
    result = subprocess.run(
        [_node(), "--test", *only, suite],
        cwd=ROOT,
        env={**os.environ, **(env or {})},
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout


class _Student:
    """One student's page, asked for in one language."""

    def __init__(self, sid: int, language: str) -> None:
        self.client = sp.student_client(sid, headers={"accept-language": language})
        self.page_url = self.client.get(reverse("student_planner_start")).url
        self.draft_id = self.page_url.rstrip("/").split("/")[-1]

    def html(self) -> str:
        return self.client.get(self.page_url).content.decode("utf-8")

    def read(self) -> dict:
        return self.client.get(reverse("planner_draft_detail", args=[self.draft_id])).json()

    def build(self, *add: str, any_section=(), drop=(), pins=None) -> dict:
        for name, payload in (
            (
                "planner_draft_edit",
                {
                    "course_codes": list(add),
                    "fixed_sections": pins or {},
                    "open_courses": list(any_section),
                    "dropped_courses": list(drop),
                },
            ),
            ("planner_draft_generate", {}),
        ):
            response = self.client.post(
                reverse(name, args=[self.draft_id]),
                data=json.dumps(payload),
                content_type="application/json",
            )
            assert response.status_code == 200, response.content
        return response.json()


@pytest.mark.django_db
@pytest.mark.parametrize("language", ["en", "ar"])
def test_the_page_as_a_student_uses_it(tmp_path: Path, language: str) -> None:
    _node()
    world = sp.build_world()
    sp.add_student(FORECAST_SID)
    sp.add_student(EMPTY_SID)
    for key in sp.HELD:
        sp.hold(world.sections[key], sid=FORECAST_SID, source=sp.FORECAST)

    student, forecast = _Student(sp.SID, language), _Student(FORECAST_SID, language)
    html = student.html()
    assert f'lang="{language}"' in html
    replies = {
        "start": student.read(),
        "built": student.build("SP211", "SP212", any_section=["SP202"]),
        "none": student.build("SP212"),
        "dropped": student.build("SP212", drop=["SP202"]),
        "expected": forecast.read(),
        "expected_built": forecast.build("SP211"),
        "empty": _Student(EMPTY_SID, language).read(),
    }
    page, data = tmp_path / "page.html", tmp_path / "replies.json"
    page.write_text(html, encoding="utf-8")
    data.write_text(json.dumps(replies, ensure_ascii=False), encoding="utf-8")
    _run(
        "tests/frontend/student-planner.test.cjs",
        {"STP_HTML": str(page), "STP_REPLIES": str(data), "STP_LANGUAGE": language},
    )


@pytest.mark.django_db
def test_the_page_is_told_when_it_plans_the_term_after_the_running_one() -> None:
    """Its sentences then say "next term": see the test of that name in the script's own."""
    sp.build_world()
    planned = int(sp.YEAR), int(sp.TERM)
    html = {}
    for running in (planned, (planned[0] - 1, planned[1])):
        save_defaults(*planned, *running)
        html[running == planned] = _Student(sp.SID, "en").html()

    assert 'data-later="true"' in html[False]
    assert "data-later" not in html[True]


def test_the_week_both_sides_of_a_plan_are_drawn_with() -> None:
    _run("tests/frontend/plan-week.test.cjs")


# -- sending a timetable to the advisor ----------------------------------------

EXPECTED_SID, UNMET_SID = 4777006, 4777007
ADDED = ("SP211", "SP212")


def _answer(response) -> dict:
    """A reply as the page's script meets it."""
    return {
        "status": response.status_code,
        "body": response.json(),
        "wait": response.headers.get("Retry-After"),
    }


def _send(student: _Student, built: dict, **changes) -> dict:
    payload = {
        "option": built["alternatives"][0]["key"],
        "version": built["draft"]["version"],
        "note": "",
        **changes,
    }
    return _answer(
        student.client.post(
            reverse("planner_draft_send", args=[student.draft_id]),
            data=json.dumps(payload),
            content_type="application/json",
        )
    )


def _forecast_student(sid: int, world, language: str, *held: tuple[str, str]) -> _Student:
    sp.add_student(sid)
    for key in held:
        sp.hold(world.sections[key], sid=sid, source=sp.FORECAST)
    return _Student(sid, language)


def _generate(student: _Student) -> dict:
    """Timetables with nothing changed, as "Review and send" of an expected week asks."""
    response = student.client.post(
        reverse("planner_draft_generate", args=[student.draft_id]),
        data="{}",
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    return response.json()


def _suite(name: str, tmp_path: Path, html: str, replies: dict, language: str) -> None:
    """The tests of the script whose name begins with ``name``."""
    page, data = tmp_path / "page.html", tmp_path / "replies.json"
    page.write_text(html, encoding="utf-8")
    data.write_text(json.dumps(replies, ensure_ascii=False), encoding="utf-8")
    env = {"STP_HTML": str(page), "STP_REPLIES": str(data), "STP_LANGUAGE": language}
    output = _run(
        "tests/frontend/student-planner.test.cjs", env | {"STP_SUITE": name}, f"^{name}: "
    )
    assert f"{name}: " in output, "no test ran"


@pytest.mark.django_db
@pytest.mark.parametrize("language", ["en", "ar"])
def test_sending_a_timetable_from_the_planner(
    tmp_path: Path, language: str, settings, monkeypatch
) -> None:
    _node()
    tr.moving_clock(monkeypatch)
    world = sp.build_world()
    people = tr.make_people()

    # Switched off first: nothing of the feature on the page or in its replies.
    student = _Student(sp.SID, language)
    off = {"html": student.html(), "start": student.read()}
    off["built"] = student.build(*ADDED, any_section=["SP202"])

    tr.switch_on(settings)
    student = _Student(sp.SID, language)
    html = student.html()
    assert f'maxlength="{requests.STUDENT_TEXT_MAX_CHARS}"' in html
    # The same plan asked for again, so the page starts from a plan with nothing chosen.
    student.build()
    start = student.read()
    start["alternatives"], start["draft"]["has_current_generation"] = [], False
    dropped = student.build("SP212", drop=["SP202"])
    built = student.build(*ADDED, any_section=["SP202"])

    send = {
        "plan_changed": _send(student, built, version=built["draft"]["version"] - 1),
        "too_long": _send(student, built, note="x" * (requests.STUDENT_TEXT_MAX_CHARS + 1)),
    }
    settings.TIMETABLE_REQUESTS_ACCEPTING = False
    send["not_accepting"] = _send(student, built)
    settings.TIMETABLE_REQUESTS_ACCEPTING = True

    moved = TermSectionMeeting.objects.filter(term_section=world.sections["SP211", "M2"])
    moved.update(start_time="10:35")
    TermSectionMeeting.objects.filter(term_section=world.sections["SP211", "M1"]).update(
        start_time="10:35"
    )
    send["section_changed"] = _send(student, built)
    TermSectionMeeting.objects.filter(term_section__course_key="SP211").update(start_time="10:30")
    # The server has forgotten the timetables that named the old times.
    built = student.build(*ADDED, any_section=["SP202"])

    held = world.sections["SP203", "M1"]
    StudentTermSection.objects.filter(student_id=sp.SID, term_section=held).delete()
    send["registration_changed"] = _send(student, built)
    sp.hold(held)

    drafts = PlannerDraft.objects.filter(pk=student.draft_id)
    until = drafts.get().expires_at
    drafts.update(expires_at=until.replace(year=2000))
    send["expired"] = _send(student, built)
    drafts.update(expires_at=until)

    with monkeypatch.context() as budget:
        budget.setitem(rate_limit.LIMITS, rate_limit.TIMETABLE_REQUEST, (1, 3600))
        rate_limit.consume(rate_limit.TIMETABLE_REQUEST, sp.SID)
        send["rate_limited"] = _send(student, built)
    assert TimetableRequest.objects.count() == 0, "a refusal writes nothing"

    send["sent"] = _send(student, built)
    send["already_open"] = _send(student, built)
    assert {name: reply["status"] for name, reply in send.items()} == {
        "plan_changed": 409,
        "too_long": 400,
        "not_accepting": 409,
        "section_changed": 409,
        "registration_changed": 409,
        "expired": 410,
        "rate_limited": 429,
        "sent": 201,
        "already_open": 409,
    }

    # The plan as it reads at each stage of the request.
    reads = {"submitted": student.read()}
    case = TimetableRequest.objects.get()
    staff_service = tr.staff_service
    staff_service.ask(
        tr.staff(people.advisor),
        case.reference,
        version=case.version,
        marks={},
        message="Which of the two?",
    )
    reads["question"] = student.read()
    tr.finish(case, people.advisor, SP211="DONE", SP212="DONE", SP202="DONE")
    reads["finished"] = student.read()
    requests.mark_seen(case)
    requests.confirm(student_id=sp.SID, reference=case.reference, version=case.version)
    reads["closed"] = student.read()
    settings.TIMETABLE_REQUESTS_ACCEPTING = False
    reads["shut"] = student.read()
    settings.TIMETABLE_REQUESTS_ACCEPTING = True

    # Nobody's account can see this student, so the department answers.
    forecast = _forecast_student(EXPECTED_SID, world, language, *sp.HELD)
    expected = {"html": forecast.html(), "start": forecast.read()}
    expected["without"] = forecast.build(drop=["SP203"])
    expected["built"] = forecast.build()
    (as_it_is,) = [
        option
        for option in expected["built"]["alternatives"]
        if not option["dropped"] and all(c["change"] == "same" for c in option["courses"])
    ]
    expected["option"] = as_it_is["key"]
    expected["sent"] = _send(forecast, expected["built"], option=as_it_is["key"])

    # A forecast with a course that rests on one never passed: SP302 needs SP211.
    held = (("SP201", "M1"), ("SP202", "M1"), ("SP302", "M1"))
    shut = _forecast_student(UNMET_SID, world, language, *held)
    unmet = {"html": shut.html(), "start": shut.read()}
    unmet["without"] = shut.build(drop=["SP302"])
    unmet["built"] = shut.build(any_section=["SP202"])
    unmet["sent"] = _send(shut, unmet["built"])
    assert unmet["sent"]["status"] == 409

    # The plan as another window left it, and a plan for the term after this one: SP301 needs
    # SP201, which the student is taking now.
    other_window = student.build("SP211")
    save_defaults(1448, 1, 1447, 2)
    later = _Student(sp.SID, language)
    next_term = {"html": later.html(), "start": later.read(), "built": later.build("SP301")}
    first = next_term["built"]["alternatives"][0]
    assert "SP301" in [course["course_code"] for course in first["courses"]]

    replies = {
        "start": start,
        "built": built,
        "dropped": dropped,
        "send": send,
        "reads": reads,
        "off": off,
        "expected_week": expected,
        "unmet": unmet,
        "other_window": other_window,
        "later": next_term,
    }
    _suite("send", tmp_path, html, replies, language)


# -- the free seats of the college's page --------------------------------------


@pytest.mark.django_db
@pytest.mark.parametrize("language", ["en", "ar"])
def test_the_free_seats_on_the_page(tmp_path: Path, language: str, settings, monkeypatch) -> None:
    _node()
    tr.moving_clock(monkeypatch)
    world = sp.build_world()
    tr.make_people()
    tr.switch_on(settings)

    def upload(*full: tuple[str, str]) -> None:
        """The college's page of today. Besides those, two of the student's own sections are full;
        SP211 M2 has one seat left and every other section four."""
        for key, section in world.sections.items():
            taken = 24 if key == ("SP211", "M2") else 21
            sp.seats(section, 25, 25 if key in (("SP201", "M1"), ("SP202", "M1"), *full) else taken)
        sp.upload_seats()

    student = _Student(sp.SID, language)
    html = student.html()
    upload(("SP211", "M1"), ("SP212", "M1"))
    replies = {"start": student.read()}
    replies["built"] = student.build(*ADDED, any_section=["SP202"])
    chosen = {"SP212": world.id_of("SP212", "M1")}
    replies["chosen"] = student.build(*ADDED, any_section=["SP202"], pins=chosen)

    upload(("SP211", "M1"), ("SP211", "M2"))
    replies["none"] = student.build("SP211")
    student.build("SP211", drop=["SP203"])
    sp.seats(world.sections["SP211", "M2"], 25, 24)
    replies["again"] = student.read()

    # Expected in SP202 M1, which is no seat there.
    forecast = _forecast_student(EXPECTED_SID, world, language, *sp.HELD)
    replies["expected"] = forecast.read()
    replies["expected_built"] = forecast.build("SP211")
    _suite("seats", tmp_path, html, replies, language)
