"""The trial page of the Chrome helper, on the site's side: who finds it, and what it keeps.

What the helper itself does in a browser is in test_portal_helper_browser.py.
"""

from __future__ import annotations

import json
import re
from typing import Any

import pytest
from django.contrib.auth.models import User
from django.test import Client

from core.models import (
    AuditLog,
    Course,
    ElectiveCourse,
    PortalReading,
    ProgrammeRequirement,
    Student,
    StudentCourse,
    StudentTermSection,
    TermSection,
    TermSectionMeeting,
)
from core.services import portal_helper, section_snapshot_guard
from core.services.academic_settings import save_defaults
from core.services.rbac import ROLE_GENERAL_ADVISOR
from core.services.section_snapshot_guard import section_snapshot_operation_guard
from tests.access_kit import department, person, role
from tests.electives_support import map_elective
from tests.imitation_portal import pages_of
from tests.test_scrape_student_response_validation import _confirmed_empty_timetable_html
from tests.timetable_request_support import staff_user

pytestmark = pytest.mark.django_db

PAGE = "/ops/portal-helper/"
READ = "/ops/portal-helper/read/"
LIST = "/ops/portal-helper/list/"
STUDENT = 4990101


@pytest.fixture(autouse=True)
def _the_trial_is_on(db: None, settings: Any, tmp_path: Any, monkeypatch: Any) -> None:
    settings.DEBUG = True
    settings.PORTAL_HELPER_FOLDER = str(settings.BASE_DIR / "chrome_helper")
    save_defaults(1448, 2, 1448, 1)
    # A lock of its own: another run of the tests in this folder holds the usual one now and then.
    monkeypatch.setattr(section_snapshot_guard, "_LOCK_PATH", tmp_path / "import.lock")


@pytest.fixture
def owner() -> Client:
    client = Client()
    client.force_login(User.objects.create_superuser("owner", password="not-used-here"))
    return client


@pytest.fixture(autouse=True)
def student(db: None) -> Student:
    return Student.objects.create(
        student_id=STUDENT,
        registration_no=str(STUDENT),
        name="Name Before",
        status="ACTIVE",
        gpa=3.5,
        program="CS2",
        section="M",
    )


def _send(client: Client, **body: object) -> tuple[int, dict[str, Any]]:
    answer = client.post(READ, json.dumps(body), content_type="application/json")
    return answer.status_code, answer.json()


def _everything() -> dict[str, list[dict[str, Any]]]:
    """All that a scrape writes."""
    written = (Student, Course, StudentCourse, TermSection, TermSectionMeeting, StudentTermSection)
    return {one.__name__: list(one.objects.order_by("pk").values()) for one in written}


def _notes() -> list[tuple[str, dict[str, Any]]]:
    rows = AuditLog.objects.filter(action="portal_helper_read").order_by("pk")
    return [(row.status, json.loads(row.details_json)) for row in rows]


# ── who finds the page ──


def test_the_page_names_the_folder_and_the_version_of_the_helper(
    owner: Client, settings: Any
) -> None:
    page = owner.get(PAGE).content.decode()
    with open(f"{settings.PORTAL_HELPER_FOLDER}/manifest.json", encoding="utf-8") as file:
        assert f'data-version="{json.load(file)["version"]}"' in page
    assert settings.PORTAL_HELPER_FOLDER in page


def test_its_english_words_keep_their_order_in_an_arabic_frame(owner: Client) -> None:
    page = owner.get(PAGE, HTTP_ACCEPT_LANGUAGE="ar").content.decode()
    assert re.search(r'<html[^>]* dir="rtl"', page)
    # Without this the full stops and the numbers of the steps stand on the wrong side.
    assert re.search(r'id="phRoot" lang="en" dir="ltr"', page)
    assert '<span lang="en" dir="ltr">Your own Chrome reads' in page


def test_whoever_is_not_signed_in_comes_to_the_form_and_then_to_the_page() -> None:
    User.objects.create_superuser("owner", password="not-used-here")
    client = Client()
    first = client.get(PAGE)
    assert (first.status_code, first["Location"]) == (302, f"/login/?next={PAGE}")
    then = client.post(first["Location"], {"username": "owner", "password": "not-used-here"})
    assert (then.status_code, then["Location"]) == (302, PAGE)
    # What the page's script asks is refused, and the page says so in its own words.
    for address in (READ, LIST):
        assert Client().post(address, "{}", content_type="application/json").status_code == 401


@pytest.mark.parametrize("missing", ["debug", "folder", "computer"])
def test_it_is_not_there_unless_all_three_hold(owner: Client, settings: Any, missing: str) -> None:
    settings.DEBUG = missing != "debug"
    if missing == "folder":
        settings.PORTAL_HELPER_FOLDER = ""
    # A header that says otherwise does not help.
    far = {"REMOTE_ADDR": "10.0.0.7", "HTTP_X_FORWARDED_FOR": "127.0.0.1"}
    more = far if missing == "computer" else {}
    assert owner.get(PAGE, **more).status_code == 404
    for address in (READ, LIST):
        answer = owner.post(address, "{}", content_type="application/json", **more)
        assert answer.status_code == 404


@pytest.mark.parametrize("roles", [True, False], ids=["roles on", "roles off"])
def test_only_who_may_import_data_gets_in(settings: Any, roles: bool) -> None:
    settings.ACCESS_ROLES_ENABLED = roles
    # Somebody with much to do on the site, and no right to bring data into it.
    if roles:
        head = person("head", role("head", department("CS")))
    else:
        head = staff_user("head", ROLE_GENERAL_ADVISOR, departments="CS")
    client = Client()
    client.force_login(head)
    assert client.get(PAGE).status_code == 403
    for address in (READ, LIST):
        assert client.post(address, "{}", content_type="application/json").status_code == 403
    assert not PortalReading.objects.exists()


# ── looking, and saving ──


def test_looking_shows_what_is_new_and_keeps_nothing(owner: Client) -> None:
    before = _everything()
    status, found = _send(owner, student=str(STUDENT), pages=pages_of(STUDENT, "Name After"))
    assert (status, found["ok"], found["saved"]) == (200, True, False)
    assert _everything() == before
    assert found["student"] == {"id": str(STUDENT), "name": "Name After", "program": "CS2"}
    assert (found["term"], found["complete"], found["courses"]) == ("1448/1", True, 30)
    assert found["week"] == [
        {
            "course": "VX101",
            "name": "Validation Course 101",
            "section": "M7",
            "times": "Sun 09:00–10:15 (B1 F1 R101)",
        }
    ]
    new = {(one["part"], one["what"]): (one["before"], one["after"]) for one in found["changes"]}
    assert new["The student", "Name"] == ("Name Before", "Name After")
    assert new["The student", "GPA"] == ("3.5", "3.75")
    assert new["The student", "Advisor"] == ("", "New Advisor")
    assert new["Courses", "VX101 Validation Course 101"] == (None, "Studying")
    assert new["Courses", "VX102 Validation Course 102"] == (None, "Passed · A · 90")
    assert new["Timetable of 1448/1", "VX101 M7"] == (None, "Sun 09:00–10:15 (B1 F1 R101)")
    assert ("The student", "Status") in new and len(new) == len(found["changes"])


def test_saving_keeps_what_was_shown_and_then_nothing_is_new(owner: Client) -> None:
    pages = pages_of(STUDENT, "Name After")
    _status, shown = _send(owner, student=str(STUDENT), pages=pages)
    _status, kept = _send(owner, student=str(STUDENT), pages=pages, save=True)
    assert (kept["saved"], kept["changes"]) == (True, shown["changes"])
    assert Student.objects.get(pk=STUDENT).name == "Name After"
    assert StudentTermSection.objects.get().term_section.section == "M7"
    _status, again = _send(owner, student=str(STUDENT), pages=pages)
    assert (again["ok"], again["changes"]) == (True, [])
    # Another room is new as well.
    pages["timetable"] = pages["timetable"].replace("R101", "R999")
    _status, moved = _send(owner, student=str(STUDENT), pages=pages)
    assert moved["changes"] == [
        {
            "part": "Timetable of 1448/1",
            "what": "VX101 M7",
            "before": "Sun 09:00–10:15 (B1 F1 R101)",
            "after": "Sun 09:00–10:15 (B1 F1 R999)",
        }
    ]


@pytest.mark.parametrize("save", ["true", 1, None])
def test_only_a_plain_yes_saves(owner: Client, save: object) -> None:
    before = _everything()
    _status, found = _send(owner, student=str(STUDENT), pages=pages_of(STUDENT), save=save)
    assert (found["ok"], found["saved"]) == (True, False)
    assert _everything() == before


@pytest.mark.parametrize(
    ("term", "named", "counted"),
    [(1, "الأول", ("Studying", "Studying")), (2, "الثاني", (None, "Not taken"))],
    ids=["running", "next"],
)
def test_an_elective_is_counted_for_its_row_as_after_every_scrape(
    owner: Client, term: int, named: str, counted: tuple[str | None, str]
) -> None:
    """Only the timetable of the running term says what is studied now."""
    ProgrammeRequirement.objects.create(
        program="CS2", course_code="CS1", programme_term=7, credit_hours=3
    )
    elective = ElectiveCourse.objects.create(
        course_code="CS403", course_name="Chosen Elective", programme="CS", credit_hours=3
    )
    map_elective(
        academic_year="1448", term=term, programme="CS", placeholder_code="CS1", elective=elective
    )
    pages = pages_of(STUDENT)
    row = "<td>A</td><td>90</td><td>3</td><td>130</td><td>VX</td>"
    assert row in pages["plan"]
    pages["plan"] = pages["plan"].replace(row, "<td></td><td></td><td>3</td><td>1</td><td>CS</td>")
    for old, new in (("<td>VX</td><td>101</td>", "<td>CS</td><td>403</td>"), ("الأول", named)):
        assert old in pages["timetable"]
        pages["timetable"] = pages["timetable"].replace(old, new)
    _status, found = _send(owner, student=str(STUDENT), pages=pages)
    assert found["term"] == f"1448/{term}"
    courses = {
        one["what"].split()[0]: one["after"] for one in found["changes"] if one["part"] == "Courses"
    }
    assert (courses.get("CS403"), courses["CS1"]) == counted


@pytest.mark.parametrize("planned", [2, 1], ids=["the next term is here", "one term only"])
def test_a_student_without_a_timetable_is_stored_as_by_a_scrape(
    owner: Client, planned: int
) -> None:
    """An empty page does not say of which term it is. With the next one here it may be that one's."""
    save_defaults(1448, planned, 1448, 1)
    _send(owner, student=str(STUDENT), pages=pages_of(STUDENT), save=True)
    pages = {**pages_of(STUDENT, "Name After"), "timetable": _confirmed_empty_timetable_html()}
    status, found = _send(owner, student=str(STUDENT), pages=pages, save=True)
    assert (status, found["complete"], found["saved"], found["week"]) == (200, False, True, [])
    assert Student.objects.get(pk=STUDENT).name == "Name After"
    stays = planned == 2
    assert StudentTermSection.objects.exists() is stays
    said = {one["what"]: (one["before"], one["after"]) for one in found["changes"]}
    assert said["Name"] == ("Invented Student", "Name After")
    assert said.get("VX101 M7") == (None if stays else ("Sun 09:00–10:15 (B1 F1 R101)", None))


@pytest.mark.parametrize(
    ("number", "pages", "said"),
    [
        (4990102, pages_of(4990102), "not among the students"),
        (STUDENT, pages_of(4990102), "not requested student"),
        (
            STUDENT,
            {**pages_of(STUDENT), "timetable": pages_of(4990102)["timetable"]},
            "not requested student",
        ),
        (
            STUDENT,
            {
                **pages_of(STUDENT),
                "timetable": pages_of(STUDENT)["timetable"].replace("1448", "1447"),
            },
            "1447/1 is neither the running term (1448/1) nor the next (1448/2)",
        ),
        (STUDENT, {**pages_of(STUDENT), "plan": "<p>Another page</p>"}, "Study plan"),
        (STUDENT, {**pages_of(STUDENT), "timetable": "<p>Another page</p>"}, "imetable"),
    ],
    ids=["unknown", "anothers-plan", "anothers-week", "a-term-that-is-over", "no-plan", "no-week"],
)
def test_pages_that_must_not_be_used_are_refused(
    owner: Client, number: int, pages: dict[str, str], said: str
) -> None:
    before = _everything()
    status, found = _send(owner, student=str(number), pages=pages, save=True)
    assert (status, found["ok"], found["noted"]) == (400, False, True)
    assert said in found["error"]
    assert _everything() == before
    assert [(one, details["reason"]) for one, details in _notes()] == [("refused", found["error"])]


def test_a_list_of_students_that_is_not_in_order_is_said(owner: Client) -> None:
    Student.objects.create(student_id=4990103, status="ACTIVE", program="CS2", section="")
    status, found = _send(owner, student=str(STUDENT), pages=pages_of(STUDENT), save=True)
    assert (status, found["noted"]) == (400, True)
    assert "missing programme or invalid section" in found["error"]
    assert [one for one, _details in _notes()] == ["refused"]


def test_it_waits_for_no_other_import(owner: Client) -> None:
    before = _everything()
    with section_snapshot_operation_guard() as held:
        assert held
        status, found = _send(owner, student=str(STUDENT), pages=pages_of(STUDENT), save=True)
    assert (status, found["ok"]) == (400, False)
    assert _everything() == before


def test_a_reading_that_failed_is_noted_with_what_the_helper_said(owner: Client) -> None:
    before = _everything()
    report = [{"kind": "plan", "quick": "form_again", "trouble": "other"}]
    assert _send(owner, student=str(STUDENT), report=report) == (200, {"ok": True})
    assert _everything() == before
    [(status, details)] = _notes()
    assert status == "failed"
    assert (details["student_id"], json.loads(details["report"])) == (str(STUDENT), report)
    # However long it is, it stays a note.
    _send(owner, student=str(STUDENT), report=["x" * 100_000])
    assert len(_notes()[-1][1]["report"]) == 4000


# ── all students, one after the other ──


def _others(*numbers: int, **different: str) -> None:
    for number in numbers:
        row = {"status": "ACTIVE", "program": "CS2", "section": "F", **different}
        Student.objects.create(student_id=number, name=f"Student {number}", **row)


def _begin(client: Client) -> dict[str, Any]:
    return client.post(LIST).json()


def _standing(client: Client) -> dict[str, Any]:
    return client.get(LIST).json()


def _hand_in(client: Client, number: int, **more: object) -> dict[str, Any]:
    _status, done = _send(client, student=str(number), list=True, **more)
    return done


def test_the_list_has_everybody_that_a_scrape_reads_and_begins_anew(owner: Client) -> None:
    nobody = {"total": 0, "read": 0, "new": 0, "refused": 0, "failed": 0}
    nothing = {"ok": True, **nobody, "left": [], "again": [], "not_read": []}
    assert _standing(owner) == nothing
    _others(4990102)
    _others(4990103, status="GRADUATED")
    _others(4990104, program="LAW")
    numbers = [str(STUDENT), "4990102"]
    assert _begin(owner) == {**nothing, "total": 2, "left": numbers}
    _hand_in(owner, STUDENT, pages=pages_of(STUDENT))
    _others(4990105)
    # Who came later is on the next one.
    assert _standing(owner)["left"] == ["4990102"]
    assert _begin(owner)["left"] == [*numbers, "4990105"]
    begun = AuditLog.objects.filter(action="portal_helper_list").order_by("pk")
    assert [json.loads(one.details_json)["students"] for one in begun] == [2, 3]


def test_a_list_cannot_begin_while_the_students_are_not_in_order(owner: Client) -> None:
    _begin(owner)
    _others(4990103, section="")
    answer = owner.post(LIST)
    assert answer.status_code == 400
    assert "missing programme or invalid section" in answer.json()["error"]
    assert _standing(owner)["left"] == [str(STUDENT)]


def test_each_is_stored_at_once_and_counted(owner: Client) -> None:
    _others(4990102)
    _begin(owner)
    done = _hand_in(owner, STUDENT, pages=pages_of(STUDENT, "Name After"), report=[{"ms": 5}])
    assert done == {
        "ok": True,
        "state": "read",
        **{"total": 2, "read": 1, "new": 1, "refused": 0, "failed": 0},
    }
    assert Student.objects.get(pk=STUDENT).name == "Name After"
    assert StudentTermSection.objects.get().student_id == STUDENT
    assert _standing(owner)["left"] == ["4990102"]
    row = PortalReading.objects.get(pk=STUDENT)
    assert (json.loads(row.report), row.read_at is not None) == ([{"ms": 5}], True)
    # The same pages once more: nothing is new.
    again = _hand_in(owner, STUDENT, pages=pages_of(STUDENT, "Name After"))
    assert (again["read"], again["new"]) == (1, 0)
    # Thousands would fill the log.
    assert _notes() == []


def _over(student: int) -> dict[str, str]:
    """The timetable is of a term before the running one."""
    pages = pages_of(student)
    return {**pages, "timetable": pages["timetable"].replace("1448", "1447")}


def _in_another_programme() -> None:
    for number in range(401, 405):
        ProgrammeRequirement.objects.create(
            program="CS2", course_code=f"ZZ{number}", programme_term=1, credit_hours=3
        )


@pytest.mark.parametrize(
    ("change", "sent", "said"),
    [
        (None, {"why": "no_student"}, "no_student"),
        (None, {"pages": _over(STUDENT)}, "1447/1 is neither the running term"),
        (_in_another_programme, {"pages": pages_of(STUDENT)}, "does not match CSV programme CS2"),
        (
            lambda: Student.objects.filter(pk=STUDENT).update(status="GRADUATED"),
            {"pages": pages_of(STUDENT)},
            "not among the students the site reads",
        ),
    ],
    ids=["unknown-there", "a-term-that-is-over", "another-programme", "not-read-any-more"],
)
def test_what_would_be_the_same_again_is_refused_and_not_asked_again(
    owner: Client, change: Any, sent: dict[str, Any], said: str
) -> None:
    _others(4990102)
    _begin(owner)
    if change:
        change()
    before = _everything()
    done = _hand_in(owner, STUDENT, **sent)
    assert (done["state"], done["refused"], done["failed"]) == ("refused", 1, 0)
    assert _everything() == before
    found = _standing(owner)
    assert (found["left"], found["again"]) == (["4990102"], [])
    (row,) = found["not_read"]
    assert said in row.pop("why")
    assert row == {"id": str(STUDENT), "name": "Name Before", "program": "CS2"}


@pytest.mark.parametrize(
    ("pages", "said"),
    [
        ({"plan": "<p>Another page</p>"}, "Study plan"),
        ({"timetable": "<p>Another page</p>"}, "imetable"),
        ({"plan": pages_of(4990102)["plan"]}, "not requested student"),
        ({"timetable": pages_of(4990102)["timetable"]}, "not requested student"),
        (
            {"timetable": pages_of(STUDENT)["timetable"].replace("الأول", "")},
            "year or term could not be parsed",
        ),
    ],
    ids=["no-plan", "no-week", "anothers-plan", "anothers-week", "half-a-term"],
)
def test_pages_that_are_not_whole_are_asked_for_again_as_by_a_scrape(
    owner: Client, pages: dict[str, str], said: str
) -> None:
    _begin(owner)
    before = _everything()
    done = _hand_in(owner, STUDENT, pages={**pages_of(STUDENT), **pages})
    assert (done["state"], done["refused"], done["failed"]) == ("failed", 0, 1)
    assert _everything() == before
    found = _standing(owner)
    assert (found["left"], found["again"]) == ([], [str(STUDENT)])
    assert said in found["not_read"][0]["why"]
    assert _hand_in(owner, STUDENT, pages=pages_of(STUDENT))["state"] == "read"


def test_what_is_wrong_on_the_site_refuses_nobody(owner: Client) -> None:
    """Or everybody would be refused one after the other, and nobody asked again."""
    _begin(owner)
    _others(4990103, section="")
    assert _hand_in(owner, STUDENT, pages=pages_of(STUDENT))["state"] == "failed"
    assert "missing programme or invalid section" in _standing(owner)["not_read"][0]["why"]


def test_who_failed_is_asked_again_the_longest_ago_first(owner: Client) -> None:
    _others(4990102, 4990103)
    _begin(owner)
    done = _hand_in(owner, 4990102, why="slow", report=[{"trouble": "slow"}])
    assert (done["state"], done["failed"]) == ("failed", 1)
    _hand_in(owner, STUDENT, why="slow")
    found = _standing(owner)
    assert (found["left"], found["again"]) == (["4990103"], ["4990102", str(STUDENT)])
    assert [(one["id"], one["why"]) for one in found["not_read"]] == [
        (str(STUDENT), "slow"),
        ("4990102", "slow"),
    ]
    # Once more in vain, and the other one is before them.
    _hand_in(owner, 4990102, why="slow")
    assert _standing(owner)["again"] == [str(STUDENT), "4990102"]
    done = _hand_in(owner, STUDENT, pages=pages_of(STUDENT))
    assert (done["state"], done["read"], done["failed"]) == ("read", 1, 1)
    assert PortalReading.objects.get(pk=STUDENT).why == ""
    assert _standing(owner)["again"] == ["4990102"]


@pytest.mark.parametrize("breaks", ["the student", "the row"])
def test_one_who_cannot_be_stored_does_not_stand_in_the_way(
    owner: Client, monkeypatch: Any, breaks: str
) -> None:
    """And nothing of them is kept: the row and the student change together, or not at all."""
    _others(4990102)
    _begin(owner)
    before = _everything()
    with monkeypatch.context() as broken:
        if breaks == "the student":
            last = "resolve_elective_placeholders"
            broken.setattr(portal_helper, last, lambda *a, **k: 1 / 0)
        else:
            save = PortalReading.save
            broken.setattr(
                PortalReading,
                "save",
                lambda row: 1 / 0 if row.state == PortalReading.State.READ else save(row),
            )
        done = _hand_in(owner, STUDENT, pages=pages_of(STUDENT, "Name After"))
    assert (done["ok"], done["state"], done["failed"]) == (True, "failed", 1)
    assert _everything() == before
    row = PortalReading.objects.get(pk=STUDENT)
    assert (row.why, row.changes) == ("not_stored", 0)
    assert row.report.startswith("ZeroDivisionError")
    assert _hand_in(owner, 4990102, pages=pages_of(4990102))["read"] == 1
    assert _standing(owner)["again"] == [str(STUDENT)]


@pytest.mark.parametrize("number", ["4990109", "12", "x", ""])
def test_only_who_is_on_the_list_is_handed_in(owner: Client, number: str) -> None:
    _begin(owner)
    before = _everything()
    for more in ({"pages": pages_of(STUDENT)}, {"why": "slow"}):
        status, done = _send(owner, student=number, list=True, **more)
        assert (status, done["ok"]) == (400, False)
        assert "not on the list" in done["error"]
    assert _everything() == before
    assert _standing(owner)["left"] == [str(STUDENT)]


def test_while_something_else_is_read_in_the_student_waits(owner: Client) -> None:
    _begin(owner)
    before = _everything()
    with section_snapshot_operation_guard() as held:
        assert held
        done = _hand_in(owner, STUDENT, pages=pages_of(STUDENT))
    assert done["state"] == "failed"
    assert _everything() == before
    found = _standing(owner)
    assert (found["again"], found["not_read"][0]["why"]) == ([str(STUDENT)], "busy")
