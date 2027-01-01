"""Run the real scripts of the timetable request pages in a DOM, on what the server really gives.

The staff page (with marks, without, and finished) and the student's request page are rendered
by their views in English and Arabic, and the replies come from the action endpoint. Then
``tests/frontend/staff-timetable-request.test.cjs`` runs
``static/js/page-staff-timetable-request.js`` and ``plan-week.js`` unmodified in jsdom. What the
script posts there is posted back to the real endpoint, with CSRF enforced. The planner's "send"
dialog is in ``tests/test_student_planner_frontend.py``. Nobody in it exists. No browser, server or network
is used. Install the locked development dependencies with ``npm ci`` first.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.test import Client
from django.urls import reverse

from core.models import Student, TermSection, TimetableRequest
from core.services import timetable_request_staff_copy as scopy
from tests import student_planner_support as sp
from tests import timetable_request_support as tr
from tests.test_student_planner_frontend import _run

SUITE = "tests/frontend/staff-timetable-request.test.cjs"
#: A second student of the same advisor, whose request the server's replies are taken from.
SECOND_SID = 4777005
NAME = 'SAMPLE "Q" & <R>'

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _switched_on(settings, monkeypatch):
    tr.switch_on(settings)
    tr.moving_clock(monkeypatch)


def _asked(sid: int = sp.SID) -> TimetableRequest:
    """Two courses to add and one section to change."""
    return tr.sent_request("SP211", "SP212", any_section=["SP202"], sid=sid)


def _world() -> SimpleNamespace:
    """The student and their advisor, with one request that has three changes."""
    world = sp.build_world()
    world.people = tr.make_people()
    Student.objects.filter(student_id=sp.SID).update(name=NAME)
    world.case = _asked()
    return world


def _second(world: SimpleNamespace) -> TimetableRequest:
    sp.add_student(SECOND_SID)
    for key in sp.HELD:
        sp.hold(world.sections[key], sid=SECOND_SID)
        sp.record(key[0], "studying", sid=SECOND_SID)
    Student.objects.filter(student_id=SECOND_SID).update(advisor_id=tr.ADVISOR)
    return _asked(SECOND_SID)


def _signed_in(user, language: str, **extra) -> Client:
    client = Client(headers={"accept-language": language}, **extra)
    client.force_login(user)
    return client


def _html(client: Client, name: str, case: TimetableRequest, language: str) -> str:
    response = client.get(reverse(name, args=[case.reference]))
    assert response.status_code == 200
    html = response.content.decode("utf-8")
    assert f'lang="{language}"' in html
    # The page runs the scripts this suite runs, and draws its week without one of its own.
    assert html.count("js/plan-week.js") == 1 and 'data-week="ttrWeek"' in html
    return html


def _post(client: Client, case: TimetableRequest, marks: dict[str, str], **fields):
    """The action endpoint as the page's script asks it, with ``marks`` by course code."""
    case.refresh_from_db()
    data = {"version": case.version, "action": "save", **fields}
    for change in case.changes.all():
        if change.course_code in marks:
            answer, _, reason = marks[change.course_code].partition(":")
            data[f"answer-{change.pk}"], data[f"reason-{change.pk}"] = answer, reason
    return client.post(
        reverse("staff_timetable_request_action", args=[case.reference]),
        data,
        headers={"accept": "application/json"},
    )


def _reply(response) -> dict:
    kind = response["Content-Type"]
    body = response.json() if kind.startswith("application/json") else None
    return {"status": response.status_code, "type": kind, "body": body}


def _words(language: str) -> dict[str, str]:
    t = scopy.strings(language)
    names = ("saved", "saving", "not_saved", "not_here", "show_now", "copied", "clear_mark")
    words = {name: t[name] for name in names}
    words |= {name: scopy.raw(f"count_{name}", language) for name in ("some", "reason")}
    # With every answer there, the line is the heading of the words the student will read.
    return words | {"all": t["will_read"]}


@pytest.mark.parametrize("language", ["en", "ar"])
def test_the_request_pages_as_they_are_used(tmp_path: Path, language: str) -> None:
    world = _world()
    case, second = world.case, _second(world)
    advisor = _signed_in(world.people.advisor, language, enforce_csrf_checks=True)
    other = _signed_in(world.people.other, language)
    replies_of = _signed_in(world.people.advisor, language)
    student = sp.student_client(sp.SID, headers={"accept-language": language})
    second_student = sp.student_client(SECOND_SID, headers={"accept-language": language})
    pages = {
        "open": _html(advisor, "staff_timetable_request", case, language),
        "student": _html(student, "student_timetable_request", case, language),
    }

    # A course with no time on file has no meetings in the request's copy of the week.
    asked = second.asked
    TimetableRequest.objects.filter(pk=second.pk).update(asked={**asked, "meetings": []})
    pages["untimed"] = _html(second_student, "student_timetable_request", second, language)
    TimetableRequest.objects.filter(pk=second.pk).update(asked=asked)

    stale = second.version
    replies = {
        "saved": _reply(_post(replies_of, second, {"SP211": "DONE", "SP212": "NOT_POSSIBLE:FULL"})),
        "changed": _reply(_post(replies_of, second, {"SP202": "DONE"}, version=stale)),
        "invalid": _reply(_post(replies_of, second, {"SP202": "MAYBE"})),
        "gone": _reply(_post(other, second, {"SP202": "DONE"})),
    }
    assert [replies[name]["status"] for name in replies] == [200, 409, 400, 404]
    second.refresh_from_db()
    assert set(replies["saved"]["body"]) == {"version", "status", "status_code", "parts"}
    assert replies["saved"]["body"]["version"] == second.version == stale + 1
    assert replies["saved"]["body"]["status_code"] == second.status == "IN_REVIEW"
    assert set(replies["invalid"]["body"]) == {"error", "code"}
    assert replies["gone"]["body"]["code"] == "CASE_NOT_FOUND"
    # The form posted by a page that was told so: the words stay, the marks are the stored ones.
    unsent = second.changes.get(course_code="SP202").pk
    late = replies_of.post(
        reverse("staff_timetable_request_action", args=[second.reference]),
        {"version": stale, "action": "finish", "message": "kept", f"answer-{unsent}": "DONE"},
    )
    html = late.content.decode("utf-8")
    assert late.status_code == 409 and "kept</textarea>" in html
    assert re.search(f'id="ttrYes-{unsent}"[^>]*checked', html) is None
    pages["marked"] = _html(replies_of, "staff_timetable_request", second, language)
    # A save by the script leaves no notice for the next page.
    assert 'id="ttfNotice"' not in pages["marked"]
    # A press refused for want of words is drawn with the marks it carried: one taken off, one new.
    marks = {"SP211": "", "SP212": "NOT_POSSIBLE", "SP202": "DONE"}
    pks = {change.course_code: change.pk for change in second.changes.all()}
    refused = replies_of.post(
        reverse("staff_timetable_request_action", args=[second.reference]),
        {"version": second.version, "action": "ask", f"reason-{pks['SP212']}": "FULL"}
        | {f"answer-{pks[code]}": mark for code, mark in marks.items()},
    )
    assert refused.status_code == 400
    pages["refused"] = refused.content.decode("utf-8")
    every = {"SP211": "DONE", "SP212": "NOT_POSSIBLE:FULL", "SP202": "DONE"}
    replies["complete"] = _reply(_post(replies_of, second, every))
    assert replies["complete"]["status"] == 200
    tr.finish(second, world.people.advisor, SP211="DONE", SP212="NOT_POSSIBLE:FULL", SP202="DONE")
    pages["finished"] = _html(replies_of, "staff_timetable_request", second, language)
    # The two courses to add meet at one time today.
    one, other_one = (
        TermSection.objects.get(pk=case.changes.get(course_code=code).to_section_ids[0])
        for code in ("SP211", "SP212")
    )
    times = list(other_one.meetings.values_list("pk", "day", "start_time", "end_time"))
    for meeting, (_, day, start, end) in zip(
        other_one.meetings.order_by("pk"),
        one.meetings.order_by("pk").values_list("pk", "day", "start_time", "end_time"),
        strict=True,
    ):
        type(meeting).objects.filter(pk=meeting.pk).update(day=day, start_time=start, end_time=end)
    pages["clash"] = _html(advisor, "staff_timetable_request", case, language)
    for pk, day, start, end in times:
        other_one.meetings.filter(pk=pk).update(day=day, start_time=start, end_time=end)

    data = {
        "language": language,
        "pages": pages,
        "replies": replies,
        "words": _words(language),
        "action": reverse("staff_timetable_request_action", args=[case.reference]),
        "student": {"name": NAME, "id": sp.SID},
    }
    (tmp_path / "replies.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    _run(SUITE, {"TTR_DIR": str(tmp_path)})

    # What the script posted, one request after another, is what the server takes.
    posted = json.loads((tmp_path / "posted.json").read_text(encoding="utf-8"))
    assert [dict(body)["action"] for body in posted][-1] == "finish"
    for body in posted:
        entries = dict(body)
        assert len(entries) == len(body), body
        script = entries["action"] == "save"
        response = advisor.post(
            data["action"], entries, headers={"accept": "application/json"} if script else {}
        )
        assert response.status_code == (200 if script else 302), response.content
    case.refresh_from_db()
    assert case.status == TimetableRequest.Status.FINISHED
    assert tr.answers_of(case) == {
        "SP211": "DONE",
        "SP212": "NOT_POSSIBLE:FULL",
        "SP202": "DONE",
    }
