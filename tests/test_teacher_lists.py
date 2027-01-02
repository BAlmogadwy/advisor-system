"""One save for everybody who names teachers: the Instructors page and "Term setup".

Several lists go together, all of them or none. A list that somebody else has changed since it
was read is not written over: the answer is a refusal with that list as it is now. Each list that
changed has a row in the audit log, in the same transaction. The teachers of a course are named by
the department that teaches it, and by nobody else.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from django.http import HttpResponse
from django.test import Client

from core.models import AuditLog, CourseTeacher, Instructor, ProgrammeRequirement
from core.services import audit, timetable_kept_teachers
from core.services.access.writer import RoleSpec
from core.services.course_teachers import list_version
from tests.access_kit import college, department, keep_superuser, person, programme, role
from tests.teachers_support import SET_URL, edited_list, name_teachers, teachers_now

pytestmark = pytest.mark.django_db
LIST_URL = "/ops/instructors/course-assignments/"


@pytest.fixture(autouse=True)
def plans(settings) -> None:
    """AI301 and AI302 are ours, and DS2 has AI301 too. IS201 is taught by IS, and MATH101 by
    another college."""
    settings.ACCESS_ROLES_ENABLED = True
    for program, code, name in (
        ("AI", "AI301", "MACHINE VISION"),
        ("DS2", "AI301", "MACHINE VISION"),
        ("AI", "AI302", "ROBOTS"),
        ("AI", "IS201", "DATABASES"),
        ("AI", "MATH101", "CALCULUS I"),
        ("IS", "MATH101", "CALCULUS I"),
        ("IS", "IS201", "DATABASES"),
    ):
        ProgrammeRequirement.objects.create(
            program=program, course_code=code, course_name=name, programme_term=1, credit_hours=3
        )


@pytest.fixture
def staff() -> dict[str, int]:
    names = ("A", "B", "C")
    return {
        one: Instructor.objects.create(full_name=f"Dr {one}", normalised_name=f"dr {one}").pk
        for one in names
    }


def signed_in(name: str, *roles: RoleSpec) -> Client:
    keep_superuser()
    client = Client()
    client.force_login(person(name, *roles))
    return client


@pytest.fixture
def head() -> Client:
    """The head of the department that has AI, AI2, DS and DS2."""
    return signed_in("head.ai", role("head", department("AIDS")))


def save(client: Client, *lists: dict[str, Any], side: str = "M", **headers: str) -> HttpResponse:
    body = {"section": side, "lists": list(lists)}
    return client.post(SET_URL, json.dumps(body), content_type="application/json", headers=headers)


def read(client: Client, its: str = "AIDS", side: str = "M", **headers: str) -> HttpResponse:
    return client.get(LIST_URL, {"department": its, "section": side}, headers=headers)


def ids(*which: int) -> list[dict[str, int]]:
    return [{"id": one} for one in which]


def records() -> list[dict[str, Any]]:
    rows = AuditLog.objects.filter(action="course_instructor_set").order_by("id")
    return [json.loads(row.details_json) for row in rows]


def version_read(client: Client, code: str) -> str:
    """The version the Instructors page gets with the course."""
    rows = read(client).json()["courses"]
    return next(row["version"] for row in rows if row["course_code"] == code)


# ── saving ───────────────────────────────────────────────────────


def test_several_lists_are_saved_together(head, staff):
    a, b, c = staff.values()
    name_teachers("AI", "AI302", "M", [c])
    answer = save(
        head,
        edited_list("AI", "AI301", [{"id": b, "max_sections": 2}, {"id": a}]),
        edited_list("AI", "MATH101", ids(c)),
        edited_list("AI", "AI302", []),
    )
    assert answer.status_code == 200
    # For the students of every programme, the main teacher first.
    assert teachers_now("AI", "AI301") == teachers_now("DS2", "AI301") == ((b, 2), (a, None))
    assert teachers_now("AI", "AI302") == ()
    first, second, third = answer.json()["lists"]
    assert (first["course"], first["students_of"]) == ("AI301::MACHINE_VISION", "")
    assert [(one["full_name"], one["max_sections"]) for one in first["instructors"]] == [
        ("Dr B", 2),
        ("Dr A", None),
    ]
    assert (second["course"], second["students_of"]) == ("MATH101::CALCULUS_I", "AIDS")
    assert third["instructors"] == []


def test_the_other_side_and_the_other_departments_stay_as_they_are(head, staff):
    a, b, _c = staff.values()
    name_teachers("AI", "MATH101", "F", [b])
    name_teachers("IS", "MATH101", "M", [b])
    assert save(head, edited_list("AI", "MATH101", ids(a))).status_code == 200
    assert teachers_now("AI", "MATH101", "F") == teachers_now("IS", "MATH101") == ((b, None),)


def test_the_version_of_an_answer_is_good_for_the_next_save(head, staff):
    a, b, _c = staff.values()
    nobody = version_read(head, "AI301")
    first = save(head, edited_list("AI", "AI301", ids(a), seen=nobody)).json()["lists"][0]
    assert first["version"] == version_read(head, "AI301") != nobody
    second = save(head, edited_list("AI", "AI301", ids(a, b), seen=first["version"]))
    assert second.status_code == 200


def test_one_list_that_somebody_else_changed_stops_the_whole_save(head, staff):
    a, b, c = staff.values()
    name_teachers("AI", "AI301", "M", [a])
    mine = [edited_list("AI", "AI301", ids(a, b)), edited_list("AI", "AI302", ids(b))]
    name_teachers("AI", "AI301", "M", [a, c], {a: 3})

    answer = save(head, *mine)

    assert answer.status_code == 409
    error = answer.json()["error"]
    assert error["code"] == "STALE"
    assert error["message"].startswith("Somebody else has changed these teachers meanwhile.")
    (theirs,) = error["details"]["lists"]
    assert (theirs["course"], theirs["students_of"]) == ("AI301::MACHINE_VISION", "")
    assert [(one["full_name"], one["max_sections"]) for one in theirs["instructors"]] == [
        ("Dr A", 3),
        ("Dr C", None),
    ]
    assert teachers_now("AI", "AI301") == ((a, 3), (c, None))
    assert teachers_now("AI", "AI302") == ()
    assert records() == []
    # With theirs in hand the same wish is saved.
    again = edited_list("AI", "AI301", ids(a, b, c), seen=theirs["version"])
    assert save(head, again, mine[1]).status_code == 200


@pytest.mark.parametrize("how", ["another number", "another order", "nobody any more"])
def test_every_change_of_a_list_makes_what_was_read_old(head, staff, how):
    a, b, c = staff.values()
    name_teachers("AI", "AI301", "M", [a, b])
    mine = edited_list("AI", "AI301", ids(a, b, c))
    theirs = {
        "another number": ([a, b], {b: 1}),
        "another order": ([b, a], {}),
        "nobody any more": ([], {}),
    }
    name_teachers("AI", "AI301", "M", *theirs[how])
    kept = teachers_now("AI", "AI301")
    assert save(head, mine).status_code == 409
    assert teachers_now("AI", "AI301") == kept


def test_a_list_that_is_already_as_it_is_wanted_is_no_conflict_and_no_change(head, staff):
    """Somebody else did the same, or the answer to the same save got lost on its way."""
    a, b, _c = staff.values()
    before = edited_list("AI", "AI301", ids(a))
    assert save(head, before).status_code == 200
    rows = list(CourseTeacher.objects.values_list("pk", flat=True))
    answer = save(head, before, edited_list("AI", "AI302", ids(b)))
    assert answer.status_code == 200
    saved = ["AI301::MACHINE_VISION", "AI302::ROBOTS"]
    assert [one["course"] for one in answer.json()["lists"]] == saved
    assert set(rows) <= set(CourseTeacher.objects.values_list("pk", flat=True))
    assert [one["course"] for one in records()] == saved


def test_each_list_that_changed_is_on_record_without_a_name(head, staff):
    a, b, _c = staff.values()
    name_teachers("AI", "AI301", "M", [a], {a: 2})
    save(
        head,
        edited_list("AI", "AI301", [{"id": b, "max_sections": 1}, {"id": a}]),
        edited_list("AI", "MATH101", ids(a)),
    )
    first, second = records()
    assert {key: first[key] for key in ("course", "students_of", "section")} == {
        "course": "AI301::MACHINE_VISION",
        "students_of": "",
        "section": "M",
    }
    assert first["before"] == [{"id": a, "max_sections": 2}]
    assert first["instructors"] == [{"id": b, "max_sections": 1}, {"id": a, "max_sections": None}]
    assert (second["students_of"], second["before"]) == ("AIDS", [])
    row = AuditLog.objects.filter(action="course_instructor_set").first()
    assert row is not None
    assert (row.actor_username, row.status) == ("head.ai", "success")
    assert "Dr " not in row.details_json


def test_without_its_record_nothing_is_saved(head, staff, monkeypatch):
    a, b, _c = staff.values()
    name_teachers("AI", "AI301", "M", [a])
    real = audit._append_audit_row

    def second_fails(**row):
        if row["action"] == "course_instructor_set" and "AI302" in row["details_json"]:
            raise RuntimeError("no room left")
        return real(**row)

    monkeypatch.setattr(audit, "_append_audit_row", second_fails)
    answer = save(head, edited_list("AI", "AI301", ids(b)), edited_list("AI", "AI302", ids(b)))
    assert (answer.status_code, answer.json()["error"]["code"]) == (503, "AUDIT_UNAVAILABLE")
    assert "nothing was saved" in answer.json()["error"]["message"]
    assert teachers_now("AI", "AI301") == ((a, None),)
    assert teachers_now("AI", "AI302") == ()
    assert records() == []


def test_finished_timetables_are_settled_before_anything_is_read(head, staff, monkeypatch):
    order = []
    monkeypatch.setattr(
        timetable_kept_teachers, "keep_due", lambda: order.append(teachers_now("AI", "AI301"))
    )
    assert save(head, edited_list("AI", "AI301", ids(staff["A"]))).status_code == 200
    assert order == [()]


# ── who names whom ───────────────────────────────────────────────


def test_only_the_department_that_teaches_a_course_names_its_teachers(head, staff):
    """The students of AI take IS201 as well. One such list stops the whole save."""
    a, *_ = staff.values()
    answer = save(head, edited_list("AI", "AI301", ids(a)), edited_list("AI", "IS201", ids(a)))
    assert answer.status_code == 403
    said = answer.json()["error"]["message"]
    assert said.startswith("This list of teachers covers IS and IS2 (men).")
    assert not CourseTeacher.objects.exists()


def test_nobody_makes_a_list_of_their_own_for_another_departments_course(head, staff):
    """The list of IS201 is for everybody's students. There is none for those of AI and DS."""
    own = edited_list("AI", "IS201", ids(staff["A"])) | {"students_of": "AIDS"}
    answer = save(head, own)
    assert (answer.status_code, answer.json()["error"]["code"]) == (404, "NOT_FOUND")
    assert not CourseTeacher.objects.exists()


def test_for_a_course_of_another_college_each_department_names_its_own(head, staff):
    a, *_ = staff.values()
    assert save(head, edited_list("IS", "MATH101", ids(a))).status_code == 403
    assert save(head, edited_list("AI", "MATH101", ids(a))).status_code == 200
    assert teachers_now("IS", "MATH101") == ()


def test_a_head_of_the_men_names_nobody_for_the_women(staff):
    client = signed_in("head.men", role("head", department("AIDS", "M")))
    a = staff["A"]
    assert save(client, edited_list("AI", "AI301", ids(a), side="F"), side="F").status_code == 403
    assert read(client, side="F").status_code == 403
    assert save(client, edited_list("AI", "AI301", ids(a))).status_code == 200
    assert teachers_now("AI", "AI301", "F") == ()


def test_a_role_for_some_programmes_of_a_department_sees_its_lists_and_changes_none(staff):
    """The list is for the students of all of them."""
    client = signed_in("half", role("head", programme("AI"), programme("AI2"), programme("DS")))
    a = staff["A"]
    name_teachers("AI", "AI301", "M", [a])
    seen = read(client).json()
    assert seen["may_change"] is False
    (row,) = [row for row in seen["courses"] if row["course_code"] == "AI301"]
    assert [one["id"] for one in row["instructors"]] == [a]
    answer = save(client, edited_list("AI", "AI301", []))
    assert answer.status_code == 403
    assert teachers_now("AI", "AI301") == ((a, None),)


def test_who_may_only_look_at_a_department_names_nobody_there(staff):
    client = signed_in("both", role("vice_dean", college()), role("head", department("AIDS")))
    a = staff["A"]
    assert read(client, "IS").json()["may_change"] is False
    assert save(client, edited_list("IS", "IS201", ids(a))).status_code == 403
    assert read(client).json()["may_change"] is True
    assert save(client, edited_list("AI", "AI301", ids(a))).status_code == 200
    assert teachers_now("IS", "IS201") == ()


@pytest.mark.parametrize(
    ("language", "words"),
    [
        ("en", "This list of teachers covers IS and IS2 (men). That is outside your area."),
        ("ar", "كشف المدرسين هذا يخص"),
    ],
)
def test_another_departments_lists_are_not_shown(head, language, words):
    answer = read(head, "IS", **{"accept-language": language})
    assert (answer.status_code, answer.json()["error"]["code"]) == (403, "OUTSIDE_AREA")
    assert answer.json()["error"]["message"].startswith(words)


@pytest.mark.parametrize(
    "asked",
    [
        {"department": "NOWHERE", "section": "M"},
        {"department": "", "section": "M"},
        {"section": "M"},
        {"department": "AIDS"},
        {"department": "AIDS", "section": "X"},
    ],
    ids=str,
)
def test_a_reading_names_a_department_and_a_side(head, asked):
    answer = head.get(LIST_URL, asked)
    assert (answer.status_code, answer.json()["error"]["code"]) == (400, "VALIDATION")


# ── what is no list ──────────────────────────────────────────────

NONE = list_version(())
RIGHT = {"course": "AI301::MACHINE_VISION", "students_of": "", "instructors": [], "seen": NONE}


@pytest.mark.parametrize(
    "lists",
    [
        None,
        {},
        "AI301",
        [],
        ["AI301"],
        [RIGHT, None],
        [{**RIGHT, "course": " "}],
        [{**RIGHT, "course": None}],
        [{**RIGHT, "seen": None}],
        [{**RIGHT, "seen": ""}],
        [{**RIGHT, "seen": 7}],
        [{**RIGHT, "instructors": None}],
        [RIGHT, {**RIGHT, "course": " ai301::the machine_vision ".replace(" m", "_m")}],
        [{**RIGHT, "instructors": [{"id": 2**63}]}],
        [{**RIGHT, "instructors": [{"id": 0}]}],
        [{**RIGHT, "instructors": [{"id": 1, "max_sections": "9" * 5000}]}],
    ],
)
def test_what_is_no_list_is_refused_in_words(head, staff, lists):
    name_teachers("AI", "AI301", "M", [staff["A"]])
    body = json.dumps({"section": "M", "lists": lists})
    answer = head.post(SET_URL, body, content_type="application/json")
    assert (answer.status_code, answer.json()["error"]["code"]) == (400, "VALIDATION")
    assert teachers_now("AI", "AI301") == ((staff["A"], None),)


@pytest.mark.parametrize(
    "its",
    [
        {"course": "AI999::NO_SUCH_COURSE"},
        {"course": ["AI301"]},
        {"students_of": "AIDS"},
        {"students_of": ["AIDS"]},
        {"course": "MATH101::CALCULUS_I"},
        {"course": "MATH101::CALCULUS_I", "students_of": "NOWHERE"},
    ],
    ids=str,
)
def test_a_list_that_cannot_be_is_not_saved(head, its):
    answer = save(head, {**RIGHT, **its})
    assert (answer.status_code, answer.json()["error"]["code"]) == (404, "NOT_FOUND")
    assert not CourseTeacher.objects.exists()


@pytest.mark.parametrize("side", [None, "", "X", "MF"])
def test_a_save_names_its_side(head, staff, side):
    assert save(head, edited_list("AI", "AI301", ids(staff["A"])), side=side).status_code == 400
    assert not CourseTeacher.objects.exists()


def test_a_course_is_saved_in_one_writing(head, staff):
    wanted = edited_list("AI", "AI301", ids(staff["A"])) | {"course": " ai301::THE_machine_vision "}
    answer = save(head, wanted)
    assert answer.status_code == 200
    saved = CourseTeacher.objects.values_list("course_key", flat=True)
    assert list(saved) == ["AI301::MACHINE_VISION"]


OLD_LIST = {"program": "AI", "course_code": "AI301", "instructors": [], "seen": NONE}


@pytest.mark.parametrize(
    "old",
    [{"program": "AI", "course_code": "AI301", "instructors": []}, {"lists": [OLD_LIST]}],
    ids=["one list", "a list of a programme"],
)
@pytest.mark.parametrize("language", ["en", "ar"])
def test_a_page_from_before_an_update_is_told_to_load_again(head, old, language):
    words = {"en": "Reload it.", "ar": "أعد تحميلها."}
    headers = {"accept-language": language}
    saved = head.post(
        SET_URL,
        json.dumps({"section": "M", **old}),
        content_type="application/json",
        headers=headers,
    )
    seen = head.get(LIST_URL, {"program": "AI", "section": "M"}, headers=headers)
    for answer in (saved, seen):
        assert (answer.status_code, answer.json()["error"]["code"]) == (400, "PAGE_TOO_OLD")
        assert answer.json()["error"]["message"].endswith(words[language])
    assert not CourseTeacher.objects.exists()


def test_the_refusals_speak_arabic(head, staff):
    a, b, _c = staff.values()
    mine = edited_list("AI", "AI301", ids(a))
    name_teachers("AI", "AI301", "M", [b])
    answer = save(head, mine, **{"accept-language": "ar"})
    assert answer.status_code == 409
    assert answer.json()["error"]["message"].startswith("غيّر شخص آخر هؤلاء المدرسين")
