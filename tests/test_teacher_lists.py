"""One save for everybody who names teachers: the Instructors page and "Term setup".

Several lists go together, all of them or none. A list that somebody else has changed since it
was read is not written over: the answer is a refusal with that list as it is now. Each list that
changed has a row in the audit log, in the same transaction.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from django.http import HttpResponse
from django.test import Client

from core.models import AuditLog, CourseInstructor, Instructor, ProgrammeRequirement
from core.services import audit, timetable_kept_teachers
from core.services.course_instructor_assignment import list_version
from tests.access_kit import college, keep_superuser, person, programme, role
from tests.teachers_support import SET_URL, edited_list, name_teachers, teachers_now

pytestmark = pytest.mark.django_db
LIST_URL = "/ops/instructors/course-assignments/"


@pytest.fixture
def staff() -> dict[str, int]:
    names = ("A", "B", "C")
    return {
        one: Instructor.objects.create(full_name=f"Dr {one}", normalised_name=f"dr {one}").pk
        for one in names
    }


@pytest.fixture
def head(settings) -> Client:
    """The head of the department that has AI and AI2."""
    settings.ACCESS_ROLES_ENABLED = True
    keep_superuser()
    client = Client()
    client.force_login(person("head.ai", role("head", programme("AI"), programme("AI2"))))
    return client


def save(client: Client, *lists: dict[str, Any], side: str = "M", **headers: str) -> HttpResponse:
    body = {"section": side, "lists": list(lists)}
    return client.post(SET_URL, json.dumps(body), content_type="application/json", headers=headers)


def ids(*which: int) -> list[dict[str, int]]:
    return [{"id": one} for one in which]


def records() -> list[dict[str, Any]]:
    rows = AuditLog.objects.filter(action="course_instructor_set").order_by("id")
    return [json.loads(row.details_json) for row in rows]


def version_read(client: Client, program: str, code: str, side: str = "M") -> str:
    """The version the Instructors page gets with the course."""
    rows = client.get(LIST_URL, {"program": program, "section": side}).json()["courses"]
    return next(row["version"] for row in rows if row["course_code"] == code)


def test_several_lists_are_saved_together(head, staff):
    a, b, c = staff.values()
    name_teachers("AI2", "AI301", "M", [c])
    answer = save(
        head,
        edited_list("AI", "AI301", [{"id": a, "max_sections": 2}, {"id": b}]),
        edited_list("AI2", "AI301", []),
    )
    assert answer.status_code == 200
    assert teachers_now("AI", "AI301") == ((a, 2), (b, None))
    assert teachers_now("AI2", "AI301") == ()
    roles = CourseInstructor.objects.order_by("id").values_list("instructor_id", "role")
    assert list(roles) == [(a, "primary"), (b, "co")]
    first, second = answer.json()["lists"]
    assert (first["program"], first["course_code"]) == ("AI", "AI301")
    assert [(one["full_name"], one["max_sections"]) for one in first["instructors"]] == [
        ("Dr A", 2),
        ("Dr B", None),
    ]
    assert second["instructors"] == []


def test_the_primary_comes_first_whenever_they_were_added(staff):
    """A save writes them in their order; lists from before it may have another one."""
    a, b, _c = staff.values()
    for one, its_role in ((a, "co"), (b, "primary")):
        CourseInstructor.objects.create(
            program="AI", course_code="AI301", section="M", instructor_id=one, role=its_role
        )
    assert teachers_now("AI", "AI301") == ((b, None), (a, None))


def test_the_other_side_and_the_other_programmes_stay_as_they_are(head, staff):
    a, b, _c = staff.values()
    name_teachers("AI", "AI301", "F", [b])
    name_teachers("DS", "AI301", "M", [b])
    assert save(head, edited_list("AI", "AI301", ids(a))).status_code == 200
    assert teachers_now("AI", "AI301", "F") == teachers_now("DS", "AI301") == ((b, None),)


def test_the_version_of_an_answer_is_good_for_the_next_save(head, staff):
    a, b, _c = staff.values()
    ProgrammeRequirement.objects.create(
        program="AI", course_code="AI301", course_name="n", programme_term=1, credit_hours=3
    )
    nobody = version_read(head, "AI", "AI301")
    first = save(head, edited_list("AI", "AI301", ids(a), seen=nobody)).json()["lists"][0]
    assert first["version"] == version_read(head, "AI", "AI301") != nobody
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
    assert (theirs["program"], theirs["course_code"]) == ("AI", "AI301")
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
    rows = list(CourseInstructor.objects.values_list("pk", flat=True))
    answer = save(head, before, edited_list("AI", "AI302", ids(b)))
    assert answer.status_code == 200
    assert [one["course_code"] for one in answer.json()["lists"]] == ["AI301", "AI302"]
    assert set(rows) <= set(CourseInstructor.objects.values_list("pk", flat=True))
    assert [one["course_code"] for one in records()] == ["AI301", "AI302"]


def test_each_list_that_changed_is_on_record_without_a_name(head, staff):
    a, b, _c = staff.values()
    name_teachers("AI", "AI301", "M", [a], {a: 2})
    save(
        head,
        edited_list("AI", "AI301", [{"id": b, "max_sections": 1}, {"id": a}]),
        edited_list("AI2", "AI301", ids(a)),
    )
    first, second = records()
    assert {key: first[key] for key in ("program", "course_code", "section")} == {
        "program": "AI",
        "course_code": "AI301",
        "section": "M",
    }
    assert first["before"] == [{"id": a, "max_sections": 2}]
    assert first["instructors"] == [{"id": b, "max_sections": 1}, {"id": a, "max_sections": None}]
    assert (second["program"], second["before"]) == ("AI2", [])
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


def test_a_list_of_another_department_stops_the_whole_save(head, staff):
    a, *_ = staff.values()
    answer = save(head, edited_list("AI", "AI301", ids(a)), edited_list("IS", "IS201", ids(a)))
    assert answer.status_code == 403
    assert not CourseInstructor.objects.exists()


def test_a_head_of_the_men_names_nobody_for_the_women(settings, staff):
    settings.ACCESS_ROLES_ENABLED = True
    keep_superuser()
    client = Client()
    client.force_login(person("head.men", role("head", programme("AI", "M"))))
    a = staff["A"]
    assert save(client, edited_list("AI", "AI301", ids(a), side="F"), side="F").status_code == 403
    assert save(client, edited_list("AI", "AI301", ids(a))).status_code == 200
    assert teachers_now("AI", "AI301", "F") == ()


def test_who_may_only_look_at_a_programme_names_nobody_there(settings, staff):
    settings.ACCESS_ROLES_ENABLED = True
    both = person("both", role("vice_dean", college()), role("head", programme("AI")))
    client = Client()
    client.force_login(both)
    a = staff["A"]
    assert save(client, edited_list("IS", "IS201", ids(a))).status_code == 403
    assert save(client, edited_list("AI", "AI301", ids(a))).status_code == 200
    assert teachers_now("IS", "IS201") == ()


def test_finished_timetables_are_settled_before_anything_is_read(head, staff, monkeypatch):
    order = []
    monkeypatch.setattr(
        timetable_kept_teachers, "keep_due", lambda: order.append(teachers_now("AI", "AI301"))
    )
    assert save(head, edited_list("AI", "AI301", ids(staff["A"]))).status_code == 200
    assert order == [()]


NONE = list_version(())
RIGHT = {"program": "AI", "course_code": "AI301", "instructors": [], "seen": NONE}


@pytest.mark.parametrize(
    "lists",
    [
        None,
        {},
        "AI301",
        [],
        ["AI301"],
        [RIGHT, None],
        [{**RIGHT, "program": "XX"}],
        [{**RIGHT, "program": None}],
        [{**RIGHT, "program": ["AI"]}],
        [{**RIGHT, "course_code": " "}],
        [{**RIGHT, "course_code": None}],
        [{**RIGHT, "seen": None}],
        [{**RIGHT, "seen": ""}],
        [{**RIGHT, "seen": 7}],
        [{**RIGHT, "instructors": None}],
        [RIGHT, {**RIGHT, "course_code": " ai301 "}],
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


@pytest.mark.parametrize("side", [None, "", "X", "MF"])
def test_a_save_names_its_side(head, staff, side):
    assert save(head, edited_list("AI", "AI301", ids(staff["A"])), side=side).status_code == 400
    assert not CourseInstructor.objects.exists()


def test_the_code_of_a_course_is_saved_in_one_writing(head, staff):
    answer = save(head, edited_list("AI", "AI301", ids(staff["A"])) | {"course_code": " ai301 "})
    assert answer.status_code == 200
    assert list(CourseInstructor.objects.values_list("course_code", flat=True)) == ["AI301"]


@pytest.mark.parametrize("language", ["en", "ar"])
def test_a_page_from_before_an_update_is_told_to_load_again(head, staff, language):
    old = {"program": "AI", "section": "M", "course_code": "AI301"}
    answer = head.post(
        SET_URL,
        json.dumps({**old, "instructors": ids(staff["A"])}),
        content_type="application/json",
        headers={"accept-language": language},
    )
    assert (answer.status_code, answer.json()["error"]["code"]) == (400, "PAGE_TOO_OLD")
    words = {"en": "Reload it, then save.", "ar": "أعد تحميلها، ثم احفظ."}
    assert answer.json()["error"]["message"].endswith(words[language])
    assert not CourseInstructor.objects.exists()


def test_the_refusals_speak_arabic(head, staff):
    a, b, _c = staff.values()
    mine = edited_list("AI", "AI301", ids(a))
    name_teachers("AI", "AI301", "M", [b])
    answer = save(head, mine, **{"accept-language": "ar"})
    assert answer.status_code == 409
    assert answer.json()["error"]["message"].startswith("غيّر شخص آخر هؤلاء المدرسين")
