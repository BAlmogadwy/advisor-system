"""A timetable that is finished keeps its teachers (core/services/timetable_kept_teachers.py).

Who may teach a course is said once, for every term. So naming the teachers of the next term
must leave alone what is published and what belongs to this term or an earlier one, whoever
makes the change and wherever.
"""

from __future__ import annotations

import ast
import json
import uuid
from io import StringIO
from pathlib import Path

import pytest
from django.core.management import call_command
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext

from core.models import (
    AuditLog,
    CourseTeacher,
    Instructor,
    PlannerJob,
    ProgrammeRequirement,
    ScenarioSectionBudget,
    SectionInstructor,
    SectionPlacement,
    TermSectionMeeting,
    TimetableScenario,
)
from core.services import db_admin_ops, planner_job_runner, timetable_kept_teachers
from core.services import section_teacher_assignment as sta
from core.services.academic_settings import save_defaults
from core.services.access import writer as access_writer
from core.services.timetable_kept_teachers import is_due, keep, keep_due, settle
from core.services.timetable_scenario_copy import copy_timetable_scenario
from tests.access_kit import ACTOR, department, keep_superuser, person, role
from tests.one_teacher_support import (
    FLAG_ON,
    budget,
    instructor,
    link,
    place,
    requirement,
    scenario,
    section,
)
from tests.teachers_support import SET_URL, edited_list, name_teachers
from tests.test_one_teacher_pipeline import _admin_client
from tests.tw_incomplete_english_support import IncompleteEnglishScenario
from tests.tw_scenario_seating_support import PRODUCTION

pytestmark = pytest.mark.django_db

ROOT = Path(__file__).resolve().parents[1]
THIS, NEXT = (1448, 1), (1448, 2)
SUNDAY_AT_NINE = [("SUN", "09:00", "10:15")]


@pytest.fixture(autouse=True)
def _a_term_runs_and_the_next_is_planned(settings):
    for name, value in FLAG_ON.items():
        setattr(settings, name, value)
    settings.TIMETABLE_INSTRUCTOR_AVAILABILITY = True
    _terms(planned=NEXT, running=THIS)


def _terms(*, planned: tuple[int, int], running: tuple[int, int]):
    return save_defaults(*planned, *running)


def staffed(year: int, term: int, *, status: str = "draft") -> TimetableScenario:
    """Dr A and Dr B teach AI201, whose three sections meet at one time: one has nobody.
    MA202 is another college's: the department of AI has Dr A for it, and CS, whose plan has the
    course too, nobody. Nobody is named for AI299: its class says a name of its own."""
    name = f"{year}/{term} {status} {uuid.uuid4().hex[:6]}"
    sc, board = scenario(name=name, programs=("AI", "CS"))
    TimetableScenario.objects.filter(pk=sc.pk).update(academic_year=year, term=term, status=status)
    sc.refresh_from_db()
    for key, sections, when in (
        ("AI201::ONE", ("S1", "S2", "S3"), SUNDAY_AT_NINE),
        ("MA202::TWO", ("S1",), [("MON", "09:00", "10:15")]),
        ("AI299::FREE", ("S1",), [("TUE", "09:00", "10:15")]),
    ):
        budget(sc, key, len(sections))
        for at, label in enumerate(sections):
            name = "Free Text" if key == "AI299::FREE" else ""
            row = section(sc, key, label)
            place(board, row, when, room=f"{key[:5]}-{at}", instructor_name=name)
    sta.prepare_section_teachers(sc.pk, phase="layout")
    return sc


@pytest.fixture
def people() -> dict[str, Instructor]:
    requirement("AI", "AI201", "ONE")
    requirement("AI", "MA202", "TWO")
    requirement("AI", "AI299", "FREE")
    requirement("CS", "MA202", "TWO")
    out = {name: instructor(f"Dr {name}") for name in "ABC"}
    for code, name in (("AI201", "A"), ("AI201", "B"), ("MA202", "A")):
        link("AI", code, out[name])
    return out


def shown(sc: TimetableScenario) -> dict[str, str]:
    """What a page, an export and the classes say of each section's teacher."""
    display = sta.section_teacher_display(sc.pk)
    typed = dict(
        TermSectionMeeting.objects.filter(term_section__scenario=sc).values_list(
            "term_section_id", "instructor"
        )
    )
    return {
        f"{one.course_code} {one.section}": f"{display[one.pk]['name'] or display[one.pk]['status']}"
        f" / {typed[one.pk]}"
        for one in sc.term_sections.all()
    }


AS_MADE = {
    "AI201 S1": "Dr B / Dr B",  # Dr A has MA202 as well
    "AI201 S2": "Dr A / Dr A",
    "AI201 S3": "tbd / ",
    "MA202 S1": "Dr A / Dr A",
    "AI299 S1": "no_links / Free Text",
}


def kept(sc: TimetableScenario) -> bool:
    sc.refresh_from_db()
    return sc.teachers_kept_at is not None


def sources(sc: TimetableScenario) -> dict[str, str]:
    return {
        f"{key[:5]} {label}": source
        for key, label, source in SectionInstructor.objects.filter(scenario=sc).values_list(
            "course_key", "section", "source"
        )
    }


# ── Which timetables are finished ────────────────────────────────


@pytest.mark.parametrize(
    "own, status, due",
    [
        ((1447, 2), "draft", True),  # over
        ((1448, 1), "draft", True),  # running, and the next is planned
        ((1448, 2), "draft", False),  # the planned one
        ((1449, 1), "draft", False),
        ((1448, 2), "published", True),
        ((1447, 2), "published", True),
    ],
)
def test_a_timetable_is_finished_when_it_is_published_or_its_term_runs_or_is_over(own, status, due):
    year, term = own
    sc = TimetableScenario(academic_year=str(year), term=str(term), status=status)
    assert is_due(sc) is due


def test_the_running_term_is_not_finished_while_it_is_still_the_planned_one():
    _terms(planned=THIS, running=THIS)
    assert not is_due(TimetableScenario(academic_year="1448", term="1", status="draft"))
    assert is_due(TimetableScenario(academic_year="1447", term="2", status="draft"))


def test_a_term_between_the_running_and_the_planned_one_is_not_finished():
    _terms(planned=(1449, 1), running=THIS)
    assert not is_due(TimetableScenario(academic_year="1448", term="2", status="draft"))


def test_a_term_that_is_no_number_is_never_finished_by_itself():
    assert not is_due(TimetableScenario(academic_year="Trial", term="x", status="draft"))


# ── Whoever changes who may teach ────────────────────────────────


def _signed_in(user) -> Client:
    client = Client()
    client.force_login(user)
    return client


def _post(client, url: str, body: dict):
    answer = client.post(url, json.dumps(body), content_type="application/json")
    assert answer.status_code == 200, answer.content[:300]


def _free_times(people):
    url = "/ops/instructors/time-rules/"
    client = _admin_client()
    seen = client.get(url, {"instructor_id": people["A"].pk}).json()["revision"]
    week = ["SUN", "MON", "TUE", "WED", "THU"]
    rule = {"kind": "unavailable", "days": week, "start": "07:00", "end": "23:00", "note": ""}
    body = {"instructor_id": people["A"].pk, "expected_revision": seen, "rules": [rule]}
    _post(client, f"{url}set/", body)


#: Without MA202, which is then in the plan of CS alone.
PLAN = "course_code,programme_term,credit_hours,type\nAI201,2,3,Mandatory\n"
CHANGES = {
    "another teacher": lambda people: name_teachers(
        "AI", "AI201", "M", [people["C"].pk, people["B"].pk]
    ),
    "nobody": lambda people: name_teachers("AI", "AI201", "M", []),
    "a teacher is switched off": lambda people: _post(
        _admin_client(),
        "/ops/instructors/set-active/",
        {"id": people["A"].pk, "is_active": False},
    ),
    "a weekly limit": lambda people: _post(
        _admin_client(),
        "/ops/instructors/update/",
        {"id": people["A"].pk, "max_weekly_hours": 1},
    ),
    "free times": _free_times,
    "a new study plan": lambda people: db_admin_ops.import_program_plan(
        "AI", PLAN, replace_existing=True
    ),
    "no study plan": lambda people: db_admin_ops.delete_program_catalog("AI"),
    "another department": lambda people: access_writer.move_programme(ACTOR, "AI", "CS"),
}


@pytest.fixture
def _no_backup(monkeypatch):
    monkeypatch.setattr(db_admin_ops, "create_backup_snapshot", lambda: {"ok": True})


@pytest.mark.usefixtures("_no_backup")
@pytest.mark.parametrize("change", CHANGES)
def test_a_change_of_who_may_teach_leaves_finished_timetables_alone(people, change):
    finished = [staffed(*THIS), staffed(*NEXT, status="published"), staffed(1447, 2)]
    planned = staffed(*NEXT)
    assert [shown(sc) for sc in (*finished, planned)] == [AS_MADE] * 4

    CHANGES[change](people)

    assert [shown(sc) for sc in finished] == [AS_MADE] * 3
    for sc in (*finished, planned):
        sta.prepare_section_teachers(sc.pk, phase="layout")  # as a run begins
    assert [shown(sc) for sc in finished] == [AS_MADE] * 3
    assert shown(planned) != AS_MADE  # the one still planned follows
    assert [kept(sc) for sc in (*finished, planned)] == [True, True, True, False]


def test_two_entries_of_one_teacher_become_one_in_a_finished_timetable_too(settings, people):
    from core.models import Person
    from core.services import people_repair

    settings.ACCESS_ROLES_ENABLED = True
    keep_superuser()
    sc = staffed(*THIS)
    for one in people.values():
        one.person = Person.objects.create(name=one.full_name)
        one.save(update_fields=["person"])
    stays, goes = people["A"].person_id, people["B"].person_id
    seen = people_repair.same(ACTOR, stays, goes).seen
    people_repair.same(ACTOR, stays, goes, seen=seen, confirmed=True)
    assert shown(sc) == {**AS_MADE, "AI201 S1": "Dr A / Dr A"}
    assert kept(sc)


def test_the_next_change_finds_nothing_left_to_do(people):
    sc = staffed(*THIS)
    keep_due()
    rows = list(SectionInstructor.objects.filter(scenario=sc).values())
    with CaptureQueriesContext(
        connection,
    ) as asked:
        keep_due()
    # The two terms, and who is finished and not kept yet.
    read = [one["sql"] for one in asked if one["sql"].startswith("SELECT")]
    assert (len(read), len(asked) - len(read)) == (2, 2)  # and the transaction's own two
    assert list(SectionInstructor.objects.filter(scenario=sc).values()) == rows


def test_a_head_switches_a_teacher_off_while_a_timetable_is_finished(settings, people):
    """With the roles on, a page that saves before it asks for the right is refused."""
    settings.ACCESS_ROLES_ENABLED = True
    keep_superuser()
    sc = staffed(*THIS)
    Instructor.objects.update(department="AI")
    head = _signed_in(person("head.ai", role("head", department("AIDS"))))
    for url, body in (
        ("/ops/instructors/update/", {"id": people["B"].pk, "max_weekly_hours": 9}),
        ("/ops/instructors/set-active/", {"id": people["A"].pk, "is_active": False}),
        (
            SET_URL,
            {"section": "M", "lists": [edited_list("AI", "AI201", [{"id": people["C"].pk}])]},
        ),
    ):
        TimetableScenario.objects.update(**timetable_kept_teachers.NOT_KEPT)
        _post(head, url, body)
        assert kept(sc), url
    assert shown(sc) == AS_MADE


def test_somebody_without_the_right_keeps_nothing(settings, people):
    settings.ACCESS_ROLES_ENABLED = True
    keep_superuser()
    sc = staffed(*THIS)
    Instructor.objects.update(department="AI")
    other = _signed_in(person("head.coe", role("head", department("COE"))))
    answer = other.post(
        "/ops/instructors/set-active/",
        json.dumps({"id": people["A"].pk, "is_active": False}),
        content_type="application/json",
    )
    assert (answer.status_code, kept(sc)) == (403, False)


# ── Every writer ─────────────────────────────────────────────────

#: The tables the engine picks a section's teacher from.
ASKED = {
    "CourseTeacher",
    "ElectiveCourse",
    "Instructor",
    "InstructorTimeRule",
    "Programme",
    "ProgrammeRequirement",
}
WRITES = {
    "save",
    "delete",
    "create",
    "update",
    "bulk_create",
    "bulk_update",
    "get_or_create",
    "update_or_create",
}
KEEPS = {"keep_due", "_keep_finished_timetables", "settle"}
#: Functions that write one of these tables and keep nothing themselves: why not.
#: (The import of a whole release empties the timetables too, and Django's own pages for the
#: study plans have a test below: both write through a model they do not name.)
OTHERS = {
    ("core/management/commands/bench_english_fixture.py", "_shape_incident"): "a test copy",
    ("core/services/course_teachers.py", "hand_over"): "`people_repair.same` keeps before it",
    ("core/services/db_admin_ops.py", "_clear_votes"): "the weekly meetings",
    ("core/services/db_admin_ops.py", "_restore_votes"): "the weekly meetings",
    ("core/services/people_names.py", "_link"): "whose entry it is",
    ("core/services/people_names.py", "teacher_of"): "a new teacher, named for nothing",
    ("core/services/people_repair.py", "_one_teacher"): "`same` keeps before it",
    ("core/services/programme_meeting_pattern_editor.py", "apply_pattern_writes"): (
        "the weekly meetings"
    ),
}


def _name(node: ast.AST) -> str:
    return node.attr if isinstance(node, ast.Attribute) else getattr(node, "id", "")


def _names(node: ast.AST) -> set[str]:
    return {one.id for one in ast.walk(node) if isinstance(one, ast.Name)}


def _first(node: ast.AST) -> str:
    """The name a chain such as ``Instructor.objects.filter(…).update`` begins with."""
    while isinstance(node, ast.Attribute | ast.Call | ast.Subscript):
        node = node.func if isinstance(node, ast.Call) else node.value
    return _name(node)


def _rows_of_the_tables(function: ast.AST) -> set[str]:
    """The names that hold such rows inside one function, and the tables themselves."""
    held = set(ASKED)
    for _ in range(3):  # a row of a list of rows
        for node in ast.walk(function):
            if isinstance(node, ast.Assign):
                pairs = [(target, node.value) for target in node.targets]
            elif isinstance(node, ast.For | ast.comprehension):
                pairs = [(node.target, node.iter)]
            elif isinstance(node, ast.NamedExpr | ast.AnnAssign) and node.value is not None:
                pairs = [(node.target, node.value)]
            elif isinstance(node, ast.arg) and node.annotation is not None:
                pairs = [(ast.Name(node.arg), node.annotation)]
            else:
                continue
            for target, value in pairs:
                if _first(value) in held or (
                    isinstance(value, ast.List | ast.ListComp | ast.Subscript | ast.BinOp)
                    and _names(value) & held
                ):
                    held |= _names(target)
    return held


def writers() -> set[tuple[str, str]]:
    """The functions that write a row of one of the tables without keeping first."""
    found = set()
    for folder in ("core", "scheduler"):
        for path in sorted((ROOT / folder).rglob("*.py")):
            file = path.relative_to(ROOT).as_posix()
            if "/migrations/" in file:
                continue
            tree = ast.parse(path.read_text(encoding="utf-8-sig"))
            kept: set[ast.AST] = set()
            for node in ast.walk(tree):  # A function comes before those inside it.
                if not isinstance(node, ast.FunctionDef) or node in kept:
                    continue
                calls = [one.func for one in ast.walk(node) if isinstance(one, ast.Call)]
                if {_name(call) for call in calls} & KEEPS:
                    kept |= set(ast.walk(node))
                    continue
                rows = _rows_of_the_tables(node)
                if any(
                    isinstance(call, ast.Attribute)
                    and call.attr in WRITES
                    and _first(call.value) in rows
                    for call in calls
                ):
                    found.add((file, node.name))
    return found


def test_every_writer_lets_finished_timetables_keep_their_teachers_first():
    found = writers()
    assert found - set(OTHERS) == set(), (
        "These change what the engine picks teachers from. Call `keep_due` before the change "
        "(`core.services.timetable_kept_teachers`), or say in OTHERS why it changes no teacher."
    )
    assert set(OTHERS) <= found, "These are no writers any more: take them off the list."


# ── What is stored ───────────────────────────────────────────────


def test_the_stored_teachers_are_exactly_those_that_were_shown(people):
    """A pick that is out of date goes, one never stored is stored, a person's stays."""
    sc = staffed(*THIS)
    rows = SectionInstructor.objects.filter(scenario=sc)
    rows.filter(course_key="MA202::TWO").delete()  # shown all the same
    rows.filter(course_key="AI201::ONE", section="S2").update(source="department")
    SectionInstructor.objects.create(
        scenario=sc,
        course_key="AI201::ONE",
        section="S3",
        instructor=people["A"],
        role="lab",
        source="registrar",
    )
    before = shown(sc)
    settle()
    assert shown(sc) == before == AS_MADE
    assert sources(sc) == {
        "AI201 S1": "kept",
        "AI201 S2": "department",
        "AI201 S3": "registrar",
        "MA202 S1": "kept",
    }
    sc.refresh_from_db()
    assert sc.teachers_kept_courses == ["AI201::ONE", "MA202::TWO"]


def test_a_stored_teacher_who_is_not_shown_any_more_is_not_kept(people):
    sc = staffed(*THIS)
    CourseTeacher.objects.filter(instructor=people["A"], course_key="MA202::TWO").delete()
    assert shown(sc)["MA202 S1"] == "no_links / Dr A"
    before = shown(sc)
    settle()
    assert shown(sc) == before
    assert "MA202 S1" not in sources(sc)


@pytest.mark.parametrize(
    "how", ["the command", "the next change", "a moved term", "publishing it", "after it was read"]
)
def test_one_that_was_finished_earlier_keeps_what_was_stored_for_it(people, monkeypatch, how):
    """The list changed after that, and the program of then kept nobody's teachers: the page
    shows somebody else by now, and what was stored is all that says who it was."""
    sc = staffed(*THIS)
    CourseTeacher.objects.filter(course_key="MA202::TWO").update(instructor=people["C"])
    Instructor.objects.filter(pk=people["A"].pk).update(is_active=False)
    assert shown(sc)["MA202 S1"] == "Dr C / Dr A"
    if how == "the command":
        call_command("keep_timetable_teachers", "--apply", stdout=StringIO())
    elif how == "the next change":
        name_teachers("AI", "MA202", "M", [people["B"].pk])
    elif how == "a moved term":
        assert _terms(planned=(1449, 1), running=NEXT).kept == [sc.pk]
    elif how == "publishing it":
        publish(sc, monkeypatch)
    else:
        with sta.request_scope():
            assert shown(sc)["MA202 S1"] == "Dr C / Dr A"
            keep_due()
    assert shown(sc) == AS_MADE
    assert set(sources(sc).values()) == {"kept"}


def test_a_section_without_a_teacher_stays_without_one(people):
    """Nobody is chosen in it any more, with more teachers to choose from either."""
    sc = staffed(*THIS)
    settle()
    link("AI", "AI201", people["C"])
    link("AI", "AI299", people["C"])
    assert shown(sc) == AS_MADE
    row = next(row for row in sta.section_teacher_display(sc.pk).values() if row["status"] == "tbd")
    assert row["reason"] == "kept"
    coverage = sta.coverage_of(sta.load_assignment(sc.pk))
    assert (coverage["assigned"], coverage["tbd"], coverage["no_links"]) == (3, 1, 1)
    assert coverage["tbd_reasons"]["kept"] == 1


def test_the_classes_say_the_name_that_is_shown(people):
    """A class still says the teacher of before, until somebody runs the timetable again."""
    sc = staffed(*THIS)
    CourseTeacher.objects.filter(course_key="MA202::TWO").update(instructor=people["C"])
    assert shown(sc)["MA202 S1"] == "Dr C / Dr A"
    settle()
    assert shown(sc)["MA202 S1"] == "Dr C / Dr C"


def test_a_section_without_a_place_gets_its_teacher_back_with_it(people):
    sc = staffed(*THIS)
    ScenarioSectionBudget.objects.filter(scenario=sc, course_code="MA202").delete()
    row = sc.term_sections.get(course_code="MA202")
    placed = SectionPlacement.objects.get(term_section=row)
    placed.delete()
    settle()
    assert sources(sc)["MA202 S1"] == "kept"
    # Nobody typed it, so nobody is told that it stands nowhere.
    assert sta.coverage_of(sta.load_assignment(sc.pk))["pins_orphaned"] == []
    CourseTeacher.objects.all().delete()
    placed.save(force_insert=True)
    assert sta.section_teacher_display(sc.pk)[row.pk]["name"] == "Dr A"


def test_a_section_whose_week_is_not_whole_keeps_the_teacher_it_holds(settings):
    """Its teacher is not shown, because nobody can say when it meets. Nobody loses it."""
    for name, value in PRODUCTION.items():
        setattr(settings, name, value)
    world = IncompleteEnglishScenario()
    sc = TimetableScenario.objects.get(pk=world.sc.pk)
    before = sta.section_teacher_display(sc.pk)
    assert before[world.s1.pk]["status"] == "unknown"
    keep(sc)
    CourseTeacher.objects.all().delete()
    after = sta.section_teacher_display(sc.pk)
    assert {pk: one["name"] for pk, one in after.items()} == {
        pk: one["name"] for pk, one in before.items()
    }
    held = SectionInstructor.objects.get(
        scenario=sc, course_key=world.s1.course_key, section=world.s1.section
    )
    assert (held.instructor.full_name, held.source) == ("Dr E", "kept")


def test_a_section_of_another_timetable_keeps_its_owners_teacher(people):
    """Both show one section, and its teacher is the one it has in its own timetable, by a
    row there or by its classes alone."""
    sc, owner = staffed(*THIS), staffed(*NEXT)
    shared, when = section(owner, "MA202::TWO", "S9"), [("WED", "09:00", "10:15")]
    place(owner.boards.get(), shared, when, room="R9")
    sta.prepare_section_teachers(owner.pk, phase="layout")
    by_name = section(owner, "MA202::TWO", "S8")
    for one in (owner, sc):
        place(one.boards.get(), by_name, when, room="R8", instructor_name="Dr C")
    place(sc.boards.get(), shared, when, room="R9")
    settle()
    assert kept(sc)
    assert not {"MA202 S8", "MA202 S9"} & set(sources(sc))
    assert sta.section_teacher_display(sc.pk)[by_name.pk]["name"] == "Dr C"
    assert sta.section_teacher_display(sc.pk)[shared.pk]["name"] == "Dr A"
    SectionInstructor.objects.filter(scenario=owner, section="S9").update(instructor=people["C"])
    assert sta.section_teacher_display(sc.pk)[shared.pk]["name"] == "Dr C"
    assert shown(sc) == AS_MADE


def test_who_helps_in_a_section_is_not_stored_as_its_teacher_too(people):
    """Nobody has a section twice, and one such section must not stop all the others."""
    sc, other = staffed(*THIS), staffed(*NEXT)
    mine = section(sc, "MA202::TWO", "S9")
    for one in (sc, other):
        place(one.boards.get(), mine, [("WED", "09:00", "10:15")], instructor_name="Dr A")
    of_it = {"scenario": sc, "course_key": "MA202::TWO", "section": "S9"}
    SectionInstructor.objects.create(
        **of_it, instructor=people["A"], role="lab", source="registrar"
    )
    settle()
    assert kept(sc)
    assert [one.role for one in SectionInstructor.objects.filter(**of_it)] == ["lab"]


@pytest.mark.parametrize("by", ["a row", "its classes"])
def test_its_own_section_keeps_its_teacher_once_another_timetable_lets_it_go(people, by):
    """While two timetables show it, its teacher is read from its classes where no row says
    more. After that only a row counts."""
    sc, other = staffed(*THIS), staffed(*NEXT)
    mine, when = section(sc, "MA202::TWO", "S9"), [("WED", "09:00", "10:15")]
    place(sc.boards.get(), mine, when, room="R9", instructor_name="Dr A")
    if by == "a row":
        sta.prepare_section_teachers(sc.pk, phase="layout")
    place(other.boards.get(), mine, when, room="R9")
    assert ("MA202 S9" in sources(sc)) is (by == "a row")
    settle()
    assert "MA202 S9" in sources(sc)
    CourseTeacher.objects.all().delete()
    SectionPlacement.objects.filter(board__scenario=other, term_section=mine).delete()
    assert shown(sc)["MA202 S9"] == "Dr A / Dr A"


def test_what_an_undo_brings_back_is_kept_too(people):
    """A snapshot from before holds the engine's rows."""
    sc = staffed(*THIS)
    settle()
    SectionInstructor.objects.filter(scenario=sc).update(source="engine")
    CourseTeacher.objects.all().delete()
    assert shown(sc) == AS_MADE
    assert sta.delete_engine_rows(sc.pk) == 0


def test_no_limit_counts_in_a_finished_timetable(people):
    """A person gives one teacher all four sections of a course."""
    sc = staffed(*THIS)
    ScenarioSectionBudget.objects.filter(course_code="AI201").update(planned_sections=4)
    Instructor.objects.update(max_weekly_hours=1)
    settle()
    SectionInstructor.objects.filter(scenario=sc).delete()
    for label in ("S1", "S2", "S3", "S4"):
        SectionInstructor.objects.create(
            scenario=sc,
            course_key="AI201::ONE",
            section=label,
            instructor=people["A"],
            role="primary",
            source="department",
        )
    assert sta.coverage_of(sta.load_assignment(sc.pk))["d10_violated_by_pins"] == []


def test_a_kept_pick_is_nobodys_own_choice(people):
    sc = staffed(*THIS)
    settle()
    SectionInstructor.objects.filter(section="S2").update(source="department")
    facts = sta.section_facts(sta.load_assignment(sc.pk))
    assert {one.key[:5] + one.key[-3:]: one.typed for one in facts if one.people} == {
        "AI201_S1": False,
        "AI201_S2": True,
        "MA202_S1": False,
    }


def test_another_request_may_have_done_it_while_this_one_waited(people, monkeypatch):
    sc, planned = staffed(*THIS), staffed(*NEXT)
    settle()
    sc.refresh_from_db()
    monkeypatch.setattr(timetable_kept_teachers, "due_ids", lambda **_: [sc.pk, planned.pk])
    done = settle()
    assert (done.kept, done.following) == ([], [])
    since = sc.teachers_kept_at
    sc.refresh_from_db()
    assert sc.teachers_kept_at == since


def test_a_run_moves_the_classes_and_leaves_the_teachers(people):
    """Every stage that picks teachers reads them as fixed, and deletes none."""
    sc = staffed(*THIS)
    settle()
    rows = list(SectionInstructor.objects.filter(scenario=sc).order_by("pk").values())
    sta.prepare_section_teachers(sc.pk, phase="rebuild")
    sta.delete_engine_rows(sc.pk)
    SectionPlacement.objects.filter(term_section__scenario=sc, term_section__section="S2").update(
        day="WED"
    )
    sta.prepare_section_teachers(sc.pk, phase="layout")
    assert list(SectionInstructor.objects.filter(scenario=sc).order_by("pk").values()) == rows
    assert shown(sc) == AS_MADE


def test_a_timetable_without_a_class_has_no_teachers_to_keep(people):
    """Whoever makes a timetable for the running term gets its teachers from the engine."""
    sc, _board = scenario()
    TimetableScenario.objects.filter(pk=sc.pk).update(academic_year=1448, term=1)
    settle()
    assert not kept(sc)


def test_without_one_teacher_per_section_nothing_is_kept(settings, people):
    sc = staffed(*THIS)
    settings.TIMETABLE_ONE_TEACHER_PER_SECTION = False
    settle()
    assert not kept(sc)


@pytest.mark.parametrize(
    ("language", "said"),
    [
        ("en", "those of the running term and before while a later term is planned"),
        ("ar", "جداول الفصل الجاري وما قبله متى كان فصل التخطيط بعده"),
    ],
)
def test_the_instructors_page_says_which_timetables_an_assignment_reaches(settings, language, said):
    client = _admin_client()

    def page() -> str:
        answer = client.get("/instructor-management/", HTTP_ACCEPT_LANGUAGE=language)
        return answer.content.decode()

    assert said in page()
    settings.TIMETABLE_ONE_TEACHER_PER_SECTION = False
    assert said not in page()


# ── Publishing, and moving a term ────────────────────────────────


def publish(sc: TimetableScenario, monkeypatch) -> dict:
    monkeypatch.setattr(
        "core.timetable_workspace_views.check_publish_readiness", lambda pk: {"ready": True}
    )
    answer = _admin_client().post(f"/ops/tw/scenarios/{sc.pk}/publish/")
    assert answer.status_code == 200, answer.content[:300]
    return answer.json()["scenario"]


def test_a_published_timetable_keeps_its_teachers_from_that_moment(people, monkeypatch):
    sc = staffed(*NEXT)
    CourseTeacher.objects.filter(course_key="MA202::TWO").update(instructor=people["C"])
    assert publish(sc, monkeypatch)["teachers_kept"] is True
    assert kept(sc)
    CourseTeacher.objects.all().delete()
    assert shown(sc) == {**AS_MADE, "MA202 S1": "Dr C / Dr C"}


def test_moving_the_planned_term_on_settles_the_one_before(people):
    _terms(planned=THIS, running=THIS)
    this, later = staffed(*THIS), staffed(*NEXT)
    done = _terms(planned=NEXT, running=THIS)
    assert (done.kept, done.following) == ([this.pk], [])
    assert (kept(this), kept(later)) == (True, False)


def test_a_term_moved_by_mistake_and_set_back_changes_nothing(people):
    """The teachers follow the list again, but not those a person named, nor a published one."""
    draft, published = staffed(*NEXT), staffed(*NEXT, status="published")
    SectionInstructor.objects.filter(scenario=draft, section="S2").update(source="department")
    first = (shown(draft), sources(draft))
    assert _terms(planned=(1449, 1), running=NEXT).kept == [draft.pk, published.pk]
    assert set(sources(draft).values()) == {"kept", "department"}

    assert _terms(planned=NEXT, running=THIS).following == [draft.pk]

    assert (kept(draft), kept(published)) == (False, True)
    assert (shown(draft), sources(draft)) == first
    draft.refresh_from_db()
    assert draft.teachers_kept_courses is None
    name_teachers("AI", "MA202", "M", [people["C"].pk])
    assert shown(draft)["MA202 S1"].startswith("Dr C")
    assert shown(published) == AS_MADE


def test_the_record_of_a_moved_term_names_the_timetables(people):
    _terms(planned=THIS, running=THIS)
    sc = staffed(*THIS)
    body = {"academic_year": 1448, "term": 2, "currentYear": 1448, "currentTerm": 1}
    _post(_admin_client(), "/ops/settings/defaults/", body)
    row = json.loads(AuditLog.objects.filter(action="settings.academic_term").get().details_json)
    assert row["timetables_keep_teachers"] == [sc.pk]


def command(*words: str) -> list[str]:
    out = StringIO()
    call_command("keep_timetable_teachers", *words, stdout=out)
    return out.getvalue().splitlines()


def test_the_command_says_which_and_does_it_when_told(people):
    due, _planned = staffed(*THIS), staffed(*NEXT)
    rows = list(SectionInstructor.objects.order_by("pk").values())
    which = f"{due.pk}  1448/1  M  draft: keeps them"
    assert command() == [which, "Nothing was changed. --apply does it."]
    assert not kept(due)
    assert list(SectionInstructor.objects.order_by("pk").values()) == rows
    assert command("--apply") == [which, "Done: 1 keep them, 0 follow again."]
    assert kept(due)
    assert command() == ["Nothing to do."]


def test_the_command_names_every_section_that_is_not_what_it_seems(people):
    sc = staffed(*THIS)
    CourseTeacher.objects.filter(course_key="MA202::TWO").update(instructor=people["C"])
    # From before the program stored any: only its classes name somebody, each its own.
    SectionInstructor.objects.filter(scenario=sc, section="S2").delete()
    second = sc.term_sections.get(section="S2")
    place(sc.boards.get(), second, [("THU", "09:00", "10:15")], instructor_name="Dr Lab")
    second.meetings.filter(day="SUN").update(instructor="Dr Before")
    # Another course with the same code, and a section of it with the same name.
    twin = section(sc, "AI201::TWIN", "S2")
    place(sc.boards.get(), twin, [("WED", "12:00", "13:15")], instructor_name="Dr Twin")
    SectionInstructor.objects.create(
        scenario=sc, course_key="AI201::TWIN", section="S2", instructor=people["B"], source="engine"
    )
    expected = [
        "     AI201::ONE S2: Dr A (its classes said Dr Before, Dr Lab)",
        "     AI201::TWIN S2: Dr B (its classes said Dr Twin)",
        "     MA202::TWO S1: Dr A (the pages showed Dr C)",
    ]
    assert command()[1:-1] == expected
    assert command("--apply")[1:-1] == expected


def test_a_copy_that_an_older_program_made_follows_the_list_again(people):
    """It took the kept teachers along, and not the mark that it does not know."""
    copy = staffed(*NEXT)
    SectionInstructor.objects.filter(scenario=copy).update(source="kept")
    CourseTeacher.objects.filter(course_key="MA202::TWO").update(instructor=people["C"])
    assert shown(copy)["MA202 S1"] == "Dr A / Dr A"
    said = command("--apply")
    assert said[0] == f"{copy.pk}  1448/2  M  draft: follows the Instructors page again"
    assert said[-1] == "Done: 0 keep them, 1 follow again."
    assert shown(copy)["MA202 S1"] == "Dr C / Dr A"
    assert set(sources(copy).values()) == {"engine"}
    assert command() == ["Nothing to do."]


# ── A run that was working meanwhile ─────────────────────────────


@pytest.mark.parametrize("meanwhile", [False, True])
def test_a_run_is_thrown_away_when_the_teachers_were_settled_meanwhile(
    people, monkeypatch, meanwhile
):
    sc = staffed(*NEXT)
    job = PlannerJob.objects.create(
        id=uuid.uuid4(), scenario=sc, mode=PlannerJob.MODE_OPTIMISE_V2_CURRENT
    )
    real = planner_job_runner._teachers_kept_at

    def read(scenario_id: int, *, hold: bool = False):
        if hold and meanwhile:
            timetable_kept_teachers.keep(TimetableScenario.objects.get(pk=scenario_id))
        return real(scenario_id, hold=hold)

    monkeypatch.setattr(planner_job_runner, "_teachers_kept_at", read)
    monkeypatch.setattr(planner_job_runner, "_execute_engine", lambda job, report: {"ok": True})
    planner_job_runner._run_planner_job(job.pk)
    job.refresh_from_db()
    assert job.status == ("failed" if meanwhile else "succeeded")
    if meanwhile:
        assert job.error_message == timetable_kept_teachers.CHANGED_MEANWHILE


# ── A copy ───────────────────────────────────────────────────────


def test_a_copy_of_a_finished_term_keeps_the_teachers_too(people):
    source = staffed(*THIS)
    settle()
    copy = copy_timetable_scenario(source.pk, name="Copy").scenario
    assert kept(copy)
    name_teachers("AI", "AI201", "M", [])
    assert shown(copy) == AS_MADE
    assert sources(copy) == sources(source)


def test_a_copy_of_a_published_timetable_of_the_planned_term_follows_the_list(people):
    """It is a draft: work goes on in it."""
    source = staffed(*NEXT, status="published")
    settle()
    copy = copy_timetable_scenario(source.pk, name="Copy").scenario
    copy.refresh_from_db()
    assert (copy.teachers_kept_at, copy.teachers_kept_courses) == (None, None)
    assert set(sources(copy).values()) == {"engine"}
    assert shown(copy) == AS_MADE
    name_teachers("AI", "MA202", "M", [people["C"].pk])
    assert shown(copy)["MA202 S1"].startswith("Dr C")
    assert shown(source) == AS_MADE


@pytest.mark.parametrize("how", ["change", "delete", "delete selected"])
def test_the_study_plan_pages_of_the_site_admin_keep_them_too(people, admin_client, how):
    sc = staffed(*THIS)
    row = ProgrammeRequirement.objects.get(program="AI", course_code="MA202")
    page = "/admin/core/programmerequirement/"
    if how == "change":
        form = admin_client.get(f"{page}{row.pk}/change/").context["adminform"].form
        body = {name: value for name, value in form.initial.items() if value is not None}
        answer = admin_client.post(f"{page}{row.pk}/change/", {**body, "course_name": "Other"})
    elif how == "delete":
        answer = admin_client.post(f"{page}{row.pk}/delete/", {"post": "yes"})
    else:
        body = {"action": "delete_selected", "_selected_action": [row.pk], "post": "yes"}
        answer = admin_client.post(page, body)
    assert answer.status_code == 302, answer.content[:300]
    plan = ProgrammeRequirement.objects.filter(program="AI", course_name="TWO")
    assert not plan.exists()
    assert kept(sc)
    assert shown(sc) == AS_MADE
