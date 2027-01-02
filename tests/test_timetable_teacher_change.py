"""Another teacher for one section of a timetable that keeps its teachers
(core/services/timetable_teacher_change.py and its two addresses)."""

from __future__ import annotations

import json
import uuid

import pytest
from django.test import Client

from core.models import (
    AuditLog,
    CourseTeacher,
    Instructor,
    InstructorTimeRule,
    PlannerJob,
    ProgrammeRequirement,
    RoleAssignment,
    SectionInstructor,
    SectionPlacement,
    TermSection,
    TermSectionMeeting,
    TimetableScenario,
)
from core.services import section_teacher_assignment as sta
from core.services.academic_settings import save_defaults
from core.services.timetable_kept_teachers import settle
from tests.access_kit import department, person, role
from tests.one_teacher_support import FLAG_ON, budget, instructor, link, place, requirement
from tests.one_teacher_support import scenario as new_scenario
from tests.one_teacher_support import section as new_section
from tests.test_one_teacher_pipeline import _admin_client

pytestmark = pytest.mark.django_db

NINE, NEXT_HOUR = ("SUN", "09:00", "10:15"), ("SUN", "10:15", "11:30")
MONDAY = ("MON", "09:00", "10:15")


@pytest.fixture(autouse=True)
def _flags(settings):
    for name, value in FLAG_ON.items():
        setattr(settings, name, value)
    settings.TIMETABLE_INSTRUCTOR_AVAILABILITY = True
    save_defaults(1448, 2, 1448, 1)


@pytest.fixture
def people() -> dict[str, Instructor]:
    requirement("AI", "AI201", "ONE")
    requirement("AI", "AI202", "TWO")
    out = {name: instructor(f"Dr {name}") for name in "DCBA"}
    out["gone"] = instructor("Dr Gone", active=False)
    for code, name in (("AI201", "B"), ("AI202", "A")):
        link("AI", code, out[name])
    return out


@pytest.fixture
def kept(people) -> TimetableScenario:
    """Of the running term: AI201 S1 (Dr B) at the time of AI202 S1 (Dr A), AI201 S2 (Dr B)
    right after it, and AI202 S2 (Dr A) at the same hour of another day."""
    sc, board = new_scenario()
    TimetableScenario.objects.filter(pk=sc.pk).update(academic_year=1448, term=1)
    for key, label, when, room in (
        ("AI201::ONE", "S1", NINE, "R1"),
        ("AI201::ONE", "S2", NEXT_HOUR, "R1"),
        ("AI202::TWO", "S1", NINE, "R2"),
        ("AI202::TWO", "S2", MONDAY, "R2"),
    ):
        if label == "S1":
            budget(sc, key, 2)
        place(board, new_section(sc, key, label), [when], room=room)
    sta.prepare_section_teachers(sc.pk, phase="layout")
    settle()
    sc.refresh_from_db()
    assert sc.teachers_kept_at is not None
    return sc


def of(sc: TimetableScenario, label: str, code: str = "AI201") -> TermSection:
    return TermSection.objects.get(scenario=sc, course_code=code, section=label)


def teacher_of(section: TermSection) -> tuple[str, str]:
    """What the pages show, and what the classes say."""
    shown = sta.section_teacher_display(section.scenario_id)[section.pk]["name"]
    return shown, TermSectionMeeting.objects.filter(term_section=section).get().instructor


def choices(section: TermSection, client=None):
    placed = SectionPlacement.objects.filter(term_section=section).first()
    answer = (client or _admin_client()).get(f"/ops/tw/placements/{placed.pk}/teachers/")
    return answer.status_code, answer.json()


def send(client=None, **body):
    answer = (client or _admin_client()).post(
        "/ops/tw/section-teacher/", json.dumps(body), content_type="application/json"
    )
    return answer.status_code, answer.json()


def change(section: TermSection, teacher: Instructor | None, seen: Instructor | None, client=None):
    return send(
        client,
        term_section_id=section.pk,
        teacher_id=teacher and teacher.pk,
        seen=seen and seen.pk,
    )


def take_back(section: TermSection, answer, seen: Instructor | None, client=None):
    """``answer``: what the change that is taken back said."""
    return send(client, term_section_id=section.pk, seen=seen and seen.pk, back=answer[1]["back"])


def code_of(answer) -> tuple[int, str]:
    return answer[0], answer[1]["error"]["code"]


def records() -> list[dict]:
    rows = AuditLog.objects.filter(action="tw.section.teacher").order_by("pk")
    said = [json.loads(row.details_json) for row in rows]
    return [{name: row[name] for name in row if name != "actor_user_id"} for row in said]


# ── Who may be chosen ────────────────────────────────────────────


def test_everyone_is_there_with_what_speaks_against_them(kept, people):
    InstructorTimeRule.objects.create(
        instructor=people["C"], kind="unavailable", day_mask=1, start_minute=540, end_minute=600
    )
    status, answer = choices(of(kept, "S1"))
    assert status == 200
    assert answer["teacher_id"] == people["B"].pk
    assert [
        (one["name"], one["named"], one["busy"], one["away"]) for one in answer["teachers"]
    ] == [
        ("Dr B", True, [], False),  # named for the course: first
        ("Dr A", False, ["AI202 S1"], False),
        ("Dr C", False, [], True),
        ("Dr D", False, [], False),
    ]


def test_an_online_section_is_bound_by_nobodys_hours(kept, people):
    """As the engine has it: whoever does not teach at that time may still teach it online."""
    InstructorTimeRule.objects.create(
        instructor=people["C"], kind="unavailable", day_mask=1, start_minute=540, end_minute=600
    )
    ProgrammeRequirement.objects.filter(course_code="AI201").update(is_online=True)
    assert not any(one["away"] for one in choices(of(kept, "S1"))[1]["teachers"])


def test_a_teacher_with_the_section_in_another_role_is_not_offered(kept, people):
    SectionInstructor.objects.create(
        scenario=kept,
        course_key="AI201::ONE",
        section="S1",
        instructor=people["C"],
        role="lab",
        source="registrar",
    )
    names = [one["name"] for one in choices(of(kept, "S1"))[1]["teachers"]]
    assert names == ["Dr B", "Dr A", "Dr D"]
    answer = change(of(kept, "S1"), people["C"], people["B"])
    assert code_of(answer) == (409, "TEACHER_HAS_ROLE")


def test_the_present_teacher_is_there_after_they_left(kept, people):
    Instructor.objects.filter(pk=people["B"].pk).update(is_active=False)
    answer = choices(of(kept, "S1"))[1]
    assert answer["teacher_id"] == people["B"].pk
    assert "Dr B" in [one["name"] for one in answer["teachers"]]


# ── The course of another department (ADR-042) ────────────────────


def committee_of(*departments: str) -> Client:
    """Who builds their timetables and names the teachers of their courses."""
    areas = [department(one) for one in departments]
    its = role(RoleAssignment.Role.TIMETABLE_COMMITTEE, *areas)
    client = Client()
    client.force_login(person("of " + " and ".join(departments), its))
    return client


@pytest.fixture
def builder(settings) -> Client:
    settings.ACCESS_ROLES_ENABLED = True
    return committee_of("AIDS")


@pytest.fixture
def both(builder) -> Client:
    return committee_of("AIDS", "IS")


@pytest.fixture
def of_is(kept, people) -> TermSection:
    """The students of AI also take IS301, for which IS has named Dr C. Nobody has it yet."""
    requirement("AI", "IS301", "THREE")
    link("IS", "IS301", people["C"])
    row = new_section(kept, "IS301::THREE", "S1")
    place(kept.boards.get(), row, [("TUE", "09:00", "10:15")], room="R3")
    return row


def offered(section: TermSection, client) -> tuple[list[str], dict | None]:
    answer = choices(section, client)[1]
    return [one["name"] for one in answer["teachers"]], answer["chosen_by"]


def test_only_those_the_teaching_department_has_named_are_offered(
    kept, people, of_is, builder, both
):
    information_systems = {"name": "Information Systems", "name_ar": "نظم المعلومات"}
    assert offered(of_is, builder) == (["Dr C"], information_systems)
    everybody = ["Dr A", "Dr B", "Dr C", "Dr D"]
    assert offered(of(kept, "S1"), builder) == (["Dr B", "Dr A", "Dr C", "Dr D"], None)
    # Nobody here is in charge of another college's course, so anybody may teach it.
    math = new_section(kept, "MATH205::CALCULUS", "S1")
    place(kept.boards.get(), math, [("WED", "09:00", "10:15")], room="R3")
    assert offered(math, builder) == (everybody, None)
    # And whoever names them for that department as well has the whole list.
    assert offered(of_is, both) == (["Dr C", "Dr A", "Dr B", "Dr D"], None)
    CourseTeacher.objects.filter(course_key__startswith="IS301").delete()
    assert offered(of_is, builder) == ([], information_systems)


def test_nobody_else_can_be_given_such_a_course(kept, people, of_is, builder, both):
    for somebody in ("D", "A"):
        answer = change(of_is, people[somebody], None, builder)
        assert code_of(answer) == (409, "TEACHER_NOT_NAMED")
    assert (teacher_of(of_is), records()) == ((None, ""), [])
    assert change(of_is, people["C"], None, builder)[0] == 200
    assert teacher_of(of_is) == ("Dr C", "Dr C")
    assert change(of_is, None, people["C"], builder)[0] == 200
    assert change(of(kept, "S1"), people["D"], people["B"], builder)[0] == 200
    assert change(of_is, people["D"], None, both)[0] == 200


def test_who_has_such_a_course_keeps_it_and_gets_it_back(kept, people, of_is, builder, both):
    """Also when IS takes the name off its list, or had never put it there."""
    assert change(of_is, people["D"], None, both)[0] == 200
    assert offered(of_is, builder)[0] == ["Dr C", "Dr D"]
    assert change(of_is, people["D"], people["D"], builder)[1]["changed"] is False
    answer = change(of_is, people["C"], people["D"], builder)
    assert offered(of_is, builder)[0] == ["Dr C"]
    assert take_back(of_is, answer, people["C"], builder)[0] == 200
    assert teacher_of(of_is) == ("Dr D", "Dr D")


# ── The change ───────────────────────────────────────────────────


def test_another_teacher_takes_the_section(kept, people):
    first, second = of(kept, "S1"), of(kept, "S2")
    where = list(SectionPlacement.objects.order_by("pk").values())
    status, answer = change(first, people["D"], people["B"])
    assert answer.pop("back")
    assert (status, answer) == (
        200,
        {
            "ok": True,
            "term_section_id": first.pk,
            "teacher_id": people["D"].pk,
            "before": people["B"].pk,
            "changed": True,
        },
    )
    assert teacher_of(first) == ("Dr D", "Dr D")
    assert teacher_of(second) == ("Dr B", "Dr B")
    assert list(SectionPlacement.objects.order_by("pk").values()) == where
    assert records() == [
        {
            "scenario_id": kept.pk,
            "term_section_id": first.pk,
            "course_key": "AI201::ONE",
            "section": "S1",
            "from": people["B"].pk,
            "to": people["D"].pk,
        }
    ]


def test_a_section_can_wait_for_its_teacher(kept, people):
    first = of(kept, "S1")
    assert change(first, None, people["B"])[0] == 200
    assert teacher_of(first) == (None, "")
    row = sta.section_teacher_display(kept.pk)[first.pk]
    assert (row["status"], row["reason"]) == ("tbd", "kept")
    answer = change(first, people["D"], None)
    assert teacher_of(first) == ("Dr D", "Dr D")
    assert take_back(first, answer, people["D"])[0] == 200
    assert teacher_of(first) == (None, "")


def test_the_teacher_it_has_already_changes_nothing(kept, people):
    assert change(of(kept, "S2"), None, people["B"])[0] == 200
    before = (list(SectionInstructor.objects.values()), records())
    for label, teacher in (("S1", people["B"]), ("S2", None)):
        assert change(of(kept, label), teacher, teacher)[1]["changed"] is False
    assert (list(SectionInstructor.objects.values()), records()) == before


def test_nobody_overwrites_a_change_they_have_not_seen(kept, people):
    first = of(kept, "S1")
    change(first, people["D"], people["B"])
    assert code_of(change(first, people["C"], people["B"])) == (409, "TEACHER_CHANGED")
    assert code_of(change(first, None, None)) == (409, "TEACHER_CHANGED")
    assert teacher_of(first) == ("Dr D", "Dr D")


@pytest.mark.parametrize("source", ["kept", "registrar", "department"])
def test_taking_a_change_back_gives_exactly_what_was_there(kept, people, source):
    """Whoever chose that teacher, and also when the teacher has left since."""
    first = of(kept, "S1")
    row = SectionInstructor.objects.filter(course_key="AI201::ONE", section="S1")
    row.update(source=source)
    answer = change(first, people["D"], people["B"])
    Instructor.objects.filter(pk=people["B"].pk).update(is_active=False)
    assert code_of(change(first, people["B"], people["D"])) == (404, "TEACHER_NOT_FOUND")
    status, undone = take_back(first, answer, people["D"])
    assert (status, undone["teacher_id"], undone["before"]) == (
        200,
        people["B"].pk,
        people["D"].pk,
    )
    assert teacher_of(first) == ("Dr B", "Dr B")
    assert row.get().source == source
    assert [(one["from"], one["to"]) for one in records()] == [
        (people["B"].pk, people["D"].pk),
        (people["D"].pk, people["B"].pk),
    ]


@pytest.fixture
def visited(kept) -> TermSection:
    """Nobody is named for its course, and its classes name somebody who is not on the list."""
    row = new_section(kept, "AI299::FREE", "S1")
    place(kept.boards.get(), row, [("TUE", "09:00", "10:15")], instructor_name="Dr Visitor")
    return row


@pytest.mark.parametrize("to", ["D", None])
def test_a_teacher_who_is_not_on_the_list_is_said_and_comes_back(kept, people, visited, to):
    answer = choices(visited)[1]
    assert (answer["teacher_id"], answer["name"]) == (None, "Dr Visitor")
    assert choices(of(kept, "S1"))[1]["name"] == ""
    teacher = people[to] if to else None
    answer = change(visited, teacher, None)
    assert answer[1]["changed"] is True
    assert teacher_of(visited) == (("Dr D", "Dr D") if to else (None, ""))
    assert take_back(visited, answer, teacher)[0] == 200
    assert teacher_of(visited) == (None, "Dr Visitor")
    assert choices(visited)[1]["name"] == "Dr Visitor"
    # The record alone would say that nobody had it.
    assert [(one.get("from_name"), one.get("to_name")) for one in records()] == [
        ("Dr Visitor", None),
        (None, "Dr Visitor"),
    ]


@pytest.mark.parametrize("moved", [False, True])
def test_every_class_gets_its_own_name_back(kept, people, visited, moved):
    for day, name in (("THU", "Dr Lab"), ("WED", "")):
        place(kept.boards.get(), visited, [(day, "09:00", "10:15")], instructor_name=name)
    assert choices(visited)[1]["name"] == "Dr Visitor / Dr Lab"
    answer = change(visited, people["D"], None)
    if moved:  # By somebody else meanwhile: nothing says any more whose class it was.
        visited.meetings.filter(day="THU").update(day="MON")
    assert take_back(visited, answer, people["D"])[0] == 200
    assert dict(visited.meetings.values_list("day", "instructor")) == {
        "TUE": "Dr Visitor",
        "WED": "",
        **({"MON": "Dr Visitor"} if moved else {"THU": "Dr Lab"}),
    }


def test_only_a_change_of_this_section_can_be_taken_back(kept, people):
    first, second = of(kept, "S1"), of(kept, "S2")
    answer = change(first, people["D"], people["B"])
    assert code_of(take_back(second, answer, people["B"])) == (400, "INVALID_INPUT")
    said = (answer[0], {**answer[1], "back": answer[1]["back"] + "x"})
    assert code_of(take_back(first, said, people["D"])) == (400, "INVALID_INPUT")
    later = change(first, people["C"], people["D"])
    assert code_of(take_back(first, answer, people["D"])) == (409, "TEACHER_CHANGED")
    people["D"].delete()
    assert code_of(take_back(first, later, people["C"])) == (404, "TEACHER_NOT_FOUND")
    assert (teacher_of(first), teacher_of(second)) == (("Dr C", "Dr C"), ("Dr B", "Dr B"))


def test_the_choice_of_a_person_outlives_the_next_run_and_a_term_moved_back(kept, people):
    first = of(kept, "S1")
    change(first, people["D"], people["B"])
    sta.prepare_section_teachers(kept.pk, phase="rebuild")
    sta.delete_engine_rows(kept.pk)
    sta.prepare_section_teachers(kept.pk, phase="layout")
    assert teacher_of(first)[0] == "Dr D"
    save_defaults(1448, 1, 1448, 1)
    kept.refresh_from_db()
    assert kept.teachers_kept_at is None
    sta.prepare_section_teachers(kept.pk, phase="layout")
    assert (teacher_of(first)[0], teacher_of(of(kept, "S2"))[0]) == ("Dr D", "Dr B")


@pytest.mark.parametrize("who", ["gone", "nobody"])
def test_only_a_teacher_of_the_list(kept, people, who):
    teacher = people["gone"] if who == "gone" else Instructor(pk=987654)
    assert code_of(change(of(kept, "S1"), teacher, people["B"])) == (404, "TEACHER_NOT_FOUND")
    assert teacher_of(of(kept, "S1")) == ("Dr B", "Dr B")


# ── Where it is not for a person to say ──────────────────────────


def test_a_timetable_that_follows_the_list_is_refused(kept, people):
    """There the engine picks, and the Instructors page says who may teach."""
    TimetableScenario.objects.update(teachers_kept_at=None)
    assert code_of(choices(of(kept, "S1"))) == (409, "TEACHERS_FROM_LIST")
    answer = change(of(kept, "S1"), people["D"], people["B"])
    assert code_of(answer) == (409, "TEACHERS_FROM_LIST")


def test_without_one_teacher_per_section_it_is_refused(settings, kept, people):
    settings.TIMETABLE_ONE_TEACHER_PER_SECTION = False
    answer = change(of(kept, "S1"), people["D"], people["B"])
    assert code_of(answer) == (409, "TEACHERS_FROM_LIST")


def test_a_section_that_two_timetables_show_is_refused_in_both(kept, people):
    other, board = new_scenario("Other")
    shared = new_section(kept, "AI202::TWO", "S9")
    for one in (kept.boards.get(), board):
        place(one, shared, [("MON", "09:00", "10:15")], room="R9")
    client = _admin_client()
    for placed in SectionPlacement.objects.filter(term_section=shared):
        answer = client.get(f"/ops/tw/placements/{placed.pk}/teachers/")
        assert code_of((answer.status_code, answer.json())) == (
            409,
            "PLACEMENT_EXTERNALLY_OWNED",
        )
    answer = change(shared, people["D"], None)
    assert code_of(answer) == (409, "PLACEMENT_EXTERNALLY_OWNED")


def test_a_section_of_the_registrars_is_refused(kept, people):
    theirs = new_section(kept, "AI202::TWO", "M9")
    TermSection.objects.filter(pk=theirs.pk).update(scenario=None, academic_year="1448", term="1")
    place(kept.boards.get(), theirs, [("MON", "09:00", "10:15")], room="R9")
    assert code_of(choices(theirs)) == (409, "SECTION_NOT_SCENARIO_OWNED")
    answer = change(theirs, people["D"], None)
    assert code_of(answer) == (409, "SECTION_NOT_SCENARIO_OWNED")


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"term_section_id": 1, "teacher_id": 1},
        {"term_section_id": 1, "seen": None},
        {"term_section_id": "x", "teacher_id": 1, "seen": None},
        {"term_section_id": 1, "teacher_id": "x", "seen": None},
        {"term_section_id": 1, "teacher_id": True, "seen": None},
        {"term_section_id": 1, "back": "x"},
        {"term_section_id": 1, "back": 5, "seen": None},
        {"term_section_id": 2**63, "teacher_id": 1, "seen": None},
    ],
)
def test_what_is_missing_or_no_number_is_refused(body):
    answer = _admin_client().post(
        "/ops/tw/section-teacher/", json.dumps(body), content_type="application/json"
    )
    assert (answer.status_code, answer.json()["error"]["code"]) == (400, "INVALID_INPUT")


def test_a_section_or_class_that_is_gone():
    body = {"term_section_id": 999, "teacher_id": None, "seen": None}
    client = _admin_client()
    answer = client.post(
        "/ops/tw/section-teacher/", json.dumps(body), content_type="application/json"
    )
    assert (answer.status_code, answer.json()["error"]["code"]) == (404, "NOT_FOUND")
    answer = client.get("/ops/tw/placements/999/teachers/")
    assert (answer.status_code, answer.json()["error"]["code"]) == (404, "NOT_FOUND")


# ── Published, and while a run works ─────────────────────────────


def test_a_published_timetable_gets_another_teacher_and_nothing_else(kept, people):
    TimetableScenario.objects.update(status="published")
    first = of(kept, "S1")
    assert change(first, people["D"], people["B"])[0] == 200
    assert teacher_of(first) == ("Dr D", "Dr D")
    answer = _admin_client().post(
        "/ops/tw/section-capacity/",
        json.dumps({"term_section_id": first.pk, "max_students": 7}),
        content_type="application/json",
    )
    assert answer.status_code in (400, 409)


def test_not_while_a_run_works_on_the_timetable(kept, people):
    PlannerJob.objects.create(
        id=uuid.uuid4(), scenario=kept, mode=PlannerJob.MODE_OPTIMISE_V2_CURRENT
    )
    status, answer = change(of(kept, "S1"), people["D"], people["B"])
    assert status == 409, answer
    assert teacher_of(of(kept, "S1")) == ("Dr B", "Dr B")
