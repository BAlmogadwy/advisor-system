"""Who may do what in a timetable of several departments, while the roles decide.

Its sections each have a department (``ScenarioSectionHome``). Somebody of one of those
departments looks at the whole timetable, without the names of its students, and changes
that department's sections. The rest stays the superuser's:

* AD1 — which timetables have such parts; with ``TIMETABLE_DEPARTMENT_SECTIONS`` off, none;
* AD2 — looking: which addresses open for one department, and that no student is named;
* AD3 — changing: a section of the own department, and of nobody else's;
* AD4 — a section that is given to another department while the change waits;
* AD5 — the page's own script holds back what is refused here, and nothing else.

The two pages: ``tests/frontend/timetable-own-sections.test.cjs``.
"""

from __future__ import annotations

import io
import json
import re
import uuid
import zipfile
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext, override_settings
from django.urls import reverse
from django.utils import timezone

from core import authz, urls
from core.models import (
    DeliveryBoard,
    Department,
    Instructor,
    PlannerJob,
    ScenarioSectionBudget,
    ScenarioSectionCapacity,
    ScenarioSectionHome,
    ScenarioStudentCourseRequest,
    ScenarioStudentMap,
    SectionInstructor,
    SectionPlacement,
    TermSection,
    TimetableRepairJob,
    TimetableRepairRun,
    TimetableScenario,
)
from core.services.access import catalogue as can
from core.services.access import targets
from core.services.access.resolver import pairs_of
from core.services.access.routes import ROUTES
from core.services.access.write_guard import WriteGuard
from tests.access_kit import (
    AreaSpec,
    college,
    department,
    keep_superuser,
    lesson,
    person,
    programme,
    role,
    student,
    timetable,
)
from tests.test_department_sections import ON

pytestmark = pytest.mark.django_db

STUDENTS = range(4460001, 4460031)
NEEDED = ["CS111", "CS112", "IS201"]
#: Course, number and the department that opened it. The last one is nobody's.
SECTIONS = (
    ("CS111", "M1", "CS"),
    ("IS201", "M1", "IS"),
    ("CS112", "M1", "CS"),
    ("GS101", "M1", None),
)


@pytest.fixture(autouse=True)
def _on(settings):
    for name, value in ON.items():
        setattr(settings, name, value)
    settings.ACCESS_ROLES_ENABLED = True
    authz._rate_buckets.clear()


@pytest.fixture
def both(_on) -> SimpleNamespace:
    """CS and IS in one timetable for the men. All its classes are on Sunday at 08:00, on
    two boards, so 30 students of CS who need three of the courses can have one only."""
    keep_superuser()
    scenario = timetable("Both", ["CS", "CS2", "IS"], boards=["CS,CS2,IS", "IS"])
    first, second = scenario.boards.order_by("pk")
    classes = {}
    for course, label, home in SECTIONS:
        placed = lesson(scenario, course, label)
        classes[course] = placed
        ScenarioSectionBudget.objects.create(
            scenario=scenario, course_key=course, course_code=course, planned_sections=3
        )
        for number in (label, "S1", "S2") if home else ():
            ScenarioSectionHome.objects.create(
                scenario=scenario, course_key=course, section_label=number, department=_of(home)
            )
    SectionPlacement.objects.filter(pk=classes["IS201"].pk).update(board=second)
    for number in STUDENTS:
        student(number, "CS")
        ScenarioStudentMap.objects.create(
            scenario=scenario,
            student_id=number,
            primary_term=1,
            recommended_courses=NEEDED,
            recommended_course_keys=NEEDED,
        )
        for course in NEEDED:
            ScenarioStudentCourseRequest.objects.create(
                scenario=scenario, student_id=number, course_key=course, course_code=course
            )
    return SimpleNamespace(
        scenario=scenario, board=first, own=classes["CS111"], second=classes["CS112"],
        other=classes["IS201"], nobodys=classes["GS101"],
    )  # fmt: skip


def _of(code: str) -> Department:
    return Department.objects.get(code=code)


def client_of(user: User) -> Client:
    client = Client(raise_request_exception=False)
    client.force_login(user)
    return client


def head(*areas: AreaSpec, name: str = "head") -> Client:
    return client_of(person(f"{name}-{uuid.uuid4().hex[:6]}", role(name, *areas)))


def superuser() -> Client:
    return client_of(keep_superuser())


def post(client: Client, address: str, body: dict[str, Any], *args: object) -> Any:
    authz._rate_buckets.clear()
    return client.post(
        reverse(address, args=args), json.dumps(body), content_type="application/json"
    )


def refused(answer: Any, why: str = "OUTSIDE_AREA") -> str:
    """The words of a refusal of the roles."""
    assert answer.status_code == 403, answer.content[:300]
    error = answer.json()["error"]
    assert error["code"] == why, error
    return error["message"]


# ── AD1: which timetables have parts ─────────────────────────────


def test_the_parts_are_the_departments_with_their_programmes_and_side(both):
    parts = {"CS": pairs_of(["CS", "CS2"], "M"), "IS": pairs_of(["IS"], "M")}
    assert targets.scenario_parts([both.scenario.pk]) == {both.scenario.pk: parts}
    place = targets.timetable(both.scenario.pk)
    assert (place.pairs, place.parts, place.timetable_id) == (
        frozenset(),
        parts,
        both.scenario.pk,
    )


@pytest.mark.parametrize(
    "why, change",
    [
        ("no section has a department", lambda s: s.section_homes.all().delete()),
        ("one department", lambda s: setattr(s, "programs", ["CS", "CS2"])),
        ("no side", lambda s: setattr(s, "gender", "")),
        ("an unknown programme", lambda s: setattr(s, "programs", ["CS", "CS2", "IS", "ZZ"])),
        ("a board of another programme", lambda s: s.boards.update(program="COE")),
        ("no programme", lambda s: setattr(s, "programs", [])),
    ],
    ids=lambda value: value.replace(" ", "-") if isinstance(value, str) else "",
)
def test_any_other_timetable_has_no_parts(both, why, change):
    if why == "one department":
        both.scenario.boards.update(program="CS")
    change(both.scenario)
    both.scenario.save()
    assert targets.scenario_parts([both.scenario.pk]) == {}
    assert targets.timetable(both.scenario.pk).parts == {}


def test_switched_off_the_departments_are_not_looked_up(both, settings):
    settings.TIMETABLE_DEPARTMENT_SECTIONS = False
    with CaptureQueriesContext(connection) as asked:
        assert targets.scenario_parts([both.scenario.pk]) == {}
    assert not asked.captured_queries


def test_more_timetables_and_more_sections_ask_the_database_no_more(both):
    """Whose sections they are is one question for the whole list."""
    client = head(department("CS"), department("IS", "M"))
    lists, one = reverse("tw_scenarios_list"), reverse("tw_board_detail", args=[both.board.pk])

    def questions(url: str) -> int:
        client.get(url)  # whatever is kept in memory is there both times
        with CaptureQueriesContext(connection) as asked:
            assert client.get(url).status_code == 200
        return len(asked)

    before = questions(lists), questions(one)
    for number in range(3):
        more = timetable(f"More {number}", ["CS", "CS2", "IS"])
        for course, home in (("CS111", "CS"), ("IS201", "IS")):
            ScenarioSectionHome.objects.create(
                scenario=more, course_key=course, section_label="M1", department=_of(home)
            )
    assert len(targets.scenario_parts(TimetableScenario.objects.values_list("pk", flat=True))) == 4
    assert (questions(lists), questions(one)) == before


# ── AD2: looking ─────────────────────────────────────────────────

#: What somebody of one department opens. A new address joins this list on purpose, once
#: it is known that its answer names no student.
OPEN = set(
    """
    tw_scenario_detail tw_boards_list tw_board_detail tw_scenario_budget tw_scenario_export
    tw_scenario_export_per_plan tw_scenario_quality tw_scenario_readiness
    tw_scenario_builder_actions tw_scenario_clean_room_assignments tw_scenario_safe_time_moves
    tw_scenario_move_suggestions tw_scenario_best_seating tw_scenario_departments
    tw_scenario_plan_lens tw_scenario_student_groups tw_scenario_student_blockers
    tw_board_summary tw_board_conflicts tw_board_capacity tw_board_unplaced
    tw_board_planned_slot_candidates tw_placement_slot_candidates tw_placement_room_candidates
    planner_job_poll
    """.split()
)
_FINDERS = {
    targets.scenario: "scenario",
    targets.scenario_in_query: "query",
    targets.board: "board",
    targets.placement: "placement",
    targets.planner_job: "planner_job",
    targets.repair_job: "repair_job",
    targets.repair_run: "repair_run",
}
#: Every address that reads one timetable, whichever way it names it.
READS = {
    name: _FINDERS[route.read.at]
    for name, route in ROUTES.items()
    if route.read is not None and route.read.at in _FINDERS and name != "timetable_part_page"
}


#: What an address answers with only when it is asked for.
MORE = {
    "tw_scenario_quality": "?lens=1&blockers=1&lanes=1&best=1",
    "tw_board_planned_slot_candidates": "?course_code=CS111&verdict=1",
}


def _words(said: bytes) -> bytes:
    """All that an answer says: an Excel file is a packed folder of texts, and the export of
    each programme a packed folder of Excel files."""
    if said[:2] != b"PK":
        return said
    with zipfile.ZipFile(io.BytesIO(said)) as packed:
        return b"".join(_words(packed.read(name)) for name in packed.namelist())


def _address(both, name: str) -> str:
    kind = READS[name]
    if kind == "query":
        return f"{reverse(name)}?scenario_id={both.scenario.pk}"
    if kind == "planner_job":
        job = PlannerJob.objects.create(
            id=uuid.uuid4(), scenario=both.scenario, mode=PlannerJob.MODE_FULL_REBUILD
        )
        return reverse(name, args=[job.pk])
    if kind == "repair_job":
        job = TimetableRepairJob.objects.create(
            kind=TimetableRepairJob.KIND_ANALYSIS, scenario=both.scenario, request_signature="one"
        )
        return reverse(name, args=[job.pk])
    if kind == "repair_run":
        run = TimetableRepairRun.objects.create(scenario=both.scenario, target_placement=both.own)
        more = [1] if name == "tw_repair_candidate_detail" else []
        return reverse(name, args=[run.pk, *more])
    number = {"scenario": both.scenario.pk, "board": both.board.pk, "placement": both.own.pk}
    return reverse(name, args=[number[kind]])


def test_what_opens_for_one_department_is_known():
    assert {name for name, route in ROUTES.items() if route.read and route.read.part} == OPEN
    changes = [name for name, route in ROUTES.items() if route.change and route.change.part]
    # Its own change of nothing: the Excel file by POST.
    assert changes == ["tw_scenario_export_per_plan"]


@pytest.mark.parametrize("name", sorted(READS))
def test_who_opens_it(both, name):
    """A head and an advisor of one of the departments; the head of another department, or
    of the other side, never; the head of one of its programmes only, neither."""
    url = _address(both, name) + MORE.get(name, "")
    seen = {}
    for who, client in {
        "head": head(department("CS")),
        "of men and of women": head(department("CS", "M"), department("IS", "F")),
        "advisor": head(department("IS", "M"), name="general_advisor"),
        "another department": head(department("COE")),
        "the other side": head(department("CS", "F")),
        "one programme of it": head(programme("CS2")),
    }.items():
        authz._rate_buckets.clear()
        answer = client.get(url, headers={"accept": "application/json"})
        seen[who] = answer.status_code != 403
        if answer.status_code < 300:
            said = getattr(answer, "content", b"") or b"".join(answer.streaming_content)
            text = _words(said)
            assert said[:2] != b"PK" or b"CS111" in text, "the export is not read"
            assert not re.search(rb"4460\d{3}|Student 44", text), (who, text[:400])
    inside = name in OPEN
    assert seen == {
        "head": inside,
        "of men and of women": inside,
        "advisor": inside,
        "another department": False,
        "the other side": False,
        "one programme of it": False,
    }


def test_the_superuser_reads_who_the_students_are(both):
    """So the test above looks for names where there are some."""
    client = superuser()
    for name in ("tw_board_conflicts", "tw_scenario_student_blockers"):
        answer = client.get(_address(both, name))
        assert re.search(rb"4460\d{3}", answer.content), name


def test_the_counts_stay_when_the_students_are_left_out(both):
    """Only the lists of students are emptied; everything else is said to both."""
    clients = {"all": superuser(), "own": head(department("CS"))}

    def read(name: str) -> dict[str, Any]:
        return {who: one.get(_address(both, name)).json() for who, one in clients.items()}

    blockers = read("tw_scenario_student_blockers")
    assert any(course["sample_students"] for course in blockers["all"]["courses"])
    for course in blockers["all"]["courses"]:
        course["sample_students"] = []
    assert blockers["own"] == blockers["all"]

    conflicts = read("tw_board_conflicts")
    assert conflicts["all"]["cross_board_conflicts"][0]["overlap_count"] == len(STUDENTS)
    for clash in conflicts["all"]["cross_board_conflicts"]:
        for listed in ("affected_student_ids", "affected_student_ids_sample", "affected_students"):
            assert clash[listed]
            clash[listed] = []
    for overlap in conflicts["all"]["student_impact"]["overlap_details"]:
        assert overlap["students"]
        overlap["students"] = []
    assert overlap
    assert conflicts["own"] == conflicts["all"]


def test_the_list_and_the_timetable_say_whose_sections_may_be_changed(both, settings):
    def said(client: Client) -> list:
        rows = client.get(reverse("tw_scenarios_list"), {"year": "1448", "term": "1"}).json()
        row = next((one for one in rows["scenarios"] if one["id"] == both.scenario.pk), {})
        detail = client.get(_address(both, "tw_scenario_detail"))
        opened = detail.json().get("scenario", {})
        keys = ("can_edit", "edit_departments")
        assert detail.status_code == 403 or [row.get(k) for k in keys] == [
            opened.get(k) for k in keys
        ]
        return [row.get(key, "—") for key in keys] if row else []

    people = {
        "superuser": superuser(),
        "head": head(department("CS")),
        "of both": head(department("CS"), department("IS")),
        "committee": head(college(), name="timetable_committee"),
        "advisor": head(department("CS"), name="general_advisor"),
        "another": head(department("COE")),
    }
    assert {who: said(client) for who, client in people.items()} == {
        "superuser": [True, "—"],
        "head": [False, ["CS"]],
        "of both": [False, ["CS", "IS"]],
        "committee": [False, ["CS", "IS"]],
        "advisor": [False, []],
        "another": [],
    }
    settings.TIMETABLE_DEPARTMENT_SECTIONS = False
    assert {who: said(client) for who, client in people.items()} == {
        "superuser": [True, "—"],
        "head": [],
        "of both": [],
        "committee": [],
        "advisor": [],
        "another": [],
    }


PLACES = "This timetable is for several departments. "


@pytest.mark.parametrize(
    "areas, address, english, arabic",
    [
        (
            department("COE"),
            "tw_scenario_detail",
            PLACES + "None of them is in your area.",
            "هذا الجدول لعدة أقسام، وليس بينها قسم ضمن نطاقك.",
        ),
        (
            department("CS"),
            "tw_placement_student_evidence",
            PLACES + "Only the superuser can open this part of it.",
            "هذا الجدول لعدة أقسام، وهذا الجزء منه لا يفتحه إلا مدير النظام.",
        ),
    ],
    ids=["another department", "names students"],
)
def test_the_words_of_a_refusal(both, areas, address, english, arabic):
    client, url = head(areas), _address(both, address)
    assert refused(client.get(url, headers={"accept": "application/json"})) == english
    spoken = {"accept": "application/json", "accept-language": "ar"}
    assert refused(client.get(url, headers=spoken)) == arabic


def test_a_link_opens_the_page_at_the_timetable(both):
    """For who sees all of it; for anybody else the page opens without it."""
    link = f"{reverse('timetable_workspace_split_page')}?scenario={both.scenario.pk}"
    line = 'const INITIAL_SCENARIO = "{}";'
    for code, number in (("CS", both.scenario.pk), ("COE", "")):
        page = head(department(code)).get(link)
        assert (page.status_code, line.format(number) in page.content.decode()) == (200, True), code


@pytest.mark.parametrize("name", sorted(READS))
def test_switched_off_the_timetable_is_the_superusers_as_before(both, settings, name):
    settings.TIMETABLE_DEPARTMENT_SECTIONS = False
    for areas in ([department("CS"), department("IS")], [college()]):
        answer = head(*areas).get(_address(both, name), headers={"accept": "application/json"})
        said = answer.json()
        assert answer.status_code == 403
        assert "does not name one department" in str(said), said


def test_a_section_still_to_place_and_a_suggested_move_say_their_department(both, monkeypatch):
    TermSection.objects.create(
        scenario=both.scenario, source_tag="budget", course_code="IS", course_number="201",
        course_key="IS201", section="S1", available_capacity=25,
    )  # fmt: skip
    client = head(department("CS"))
    rows = client.get(_address(both, "tw_board_unplaced")).json()["unplaced"]
    said = {(row["course_key"], row["section"]): row["department"] for row in rows}
    assert said["IS201", "S1"] == {"code": "IS", "short": "IS"}
    moves = client.get(_address(both, "tw_scenario_move_suggestions")).json()
    listed = {
        row["course_key"]: row["department"]
        for lists in moves["groups"].values()
        for rows in lists.values()
        for row in rows
    }
    assert listed, moves
    codes = {course: {"code": home, "short": home} for course, _, home in SECTIONS if home}
    assert listed.items() <= codes.items()


# ── AD3: changing ────────────────────────────────────────────────


def _at_another_time(placed: SectionPlacement) -> dict[str, Any]:
    return {"day": "MON", "start_time": "10:00", "end_time": "10:50", "room": ""}


def _now(placed: SectionPlacement) -> SectionPlacement | None:
    return SectionPlacement.objects.filter(pk=placed.pk).first()


def _name_a_teacher(client: Client, placed: SectionPlacement) -> Any:
    """In a timetable that keeps its teachers, with one teacher per section."""
    TimetableScenario.objects.filter(pk=placed.board.scenario_id).update(
        teachers_kept_at=timezone.now()
    )
    teacher, _ = Instructor.objects.get_or_create(
        normalised_name="dr new", defaults={"full_name": "Dr New"}
    )
    with override_settings(TIMETABLE_ONE_TEACHER_PER_SECTION=True):
        return post(
            client,
            "tw_section_teacher",
            {
                "term_section_id": placed.term_section_id,
                "teacher_id": teacher.pk,
                "seen": None,
            },
        )


def _limit(placed: SectionPlacement) -> int | None:
    course = placed.term_section.course_key
    row = ScenarioSectionCapacity.objects.filter(course_key=course, section_label="M1").first()
    return row and row.max_students


#: A change of one section, by its class: the request, and whether it is saved.
CHANGES: dict[str, tuple[Callable[[Client, SectionPlacement], Any], Callable[[Any], bool]]] = {
    "lock": (
        lambda client, placed: post(client, "tw_placement_lock", {}, placed.pk),
        lambda placed: _now(placed).is_locked,
    ),
    "move": (
        lambda client, placed: post(
            client, "tw_placement_move", _at_another_time(placed), placed.pk
        ),
        lambda placed: _now(placed).day == "MON",
    ),
    "remove": (
        lambda client, placed: post(client, "tw_placement_remove", {}, placed.pk),
        lambda placed: _now(placed) is None,
    ),
    "place a second time": (
        lambda client, placed: post(
            client,
            "tw_placement_create",
            {
                "board_id": placed.board_id,
                "term_section_id": placed.term_section_id,
                **_at_another_time(placed),
            },
        ),
        lambda placed: placed.term_section.placements.filter(day="MON").exists(),
    ),
    "students per section": (
        lambda client, placed: post(
            client,
            "tw_section_capacity",
            {"term_section_id": placed.term_section_id, "max_students": 7},
        ),
        lambda placed: _limit(placed) == 7,
    ),
    "another teacher": (
        _name_a_teacher,
        lambda placed: SectionInstructor.objects.filter(
            course_key=placed.term_section.course_key,
            section=placed.term_section.section,
            instructor__full_name="Dr New",
        ).exists(),
    ),
    "a planned section": (
        lambda client, placed: post(
            client,
            "tw_placement_create_planned",
            {
                "board_id": placed.board_id,
                "course_code": placed.term_section.course_key,
                "course_key": placed.term_section.course_key,
                "section_label": "S1",
                "day": "MON",
                "start_time": "10:00",
                "end_time": "10:50",
            },
        ),
        lambda placed: TermSection.objects.filter(
            course_key=placed.term_section.course_key, section="S1"
        ).exists(),
    ),
    "one more section": (
        lambda client, placed: post(
            client,
            "tw_scenario_budget",
            {
                "course_key": placed.term_section.course_key,
                "sections": 1,
                "department": _home(placed),
            },
            placed.board.scenario_id,
        ),
        lambda placed: ScenarioSectionBudget.objects.get(
            course_key=placed.term_section.course_key
        ).planned_sections
        > 3,
    ),
}


def _home(placed: SectionPlacement) -> str:
    row = ScenarioSectionHome.objects.filter(course_key=placed.term_section.course_key).first()
    return row.department.code if row else ""


@pytest.mark.parametrize("name", CHANGES)
def test_a_head_changes_the_sections_of_their_own_department(both, name):
    change, saved = CHANGES[name]
    answer = change(head(department("CS")), both.own)
    assert answer.status_code < 300, answer.content[:300]
    assert saved(both.own)
    assert not re.search(rb"4460\d{3}", answer.content)


@pytest.mark.parametrize("name", CHANGES)
@pytest.mark.parametrize("whose", ["other", "nobodys"])
def test_a_head_changes_no_other_section(both, name, whose):
    change, saved = CHANGES[name]
    placed = getattr(both, whose)
    words = refused(change(head(department("CS")), placed))
    assert not saved(placed)
    assert words == (
        "This section covers IS (men). That is outside your area."
        if whose == "other"
        else "This section has no department of its own in this timetable, so only the "
        "superuser can change it."
    )


@pytest.mark.parametrize("name", CHANGES)
def test_who_else_changes_a_section(both, name):
    """The whole college's committee changes every section that a department opened, the
    superuser every section; a vice dean, an advisor, the women's head and a head of one
    programme of the department none."""
    change, saved = CHANGES[name]
    for client, why in (
        (head(department("CS"), name="general_advisor"), "NO_ABILITY"),
        (head(college(), name="vice_dean"), "NO_ABILITY"),
        (head(department("CS", "F")), "OUTSIDE_AREA"),
        (head(programme("CS2")), "OUTSIDE_AREA"),
        (head(department("COE")), "OUTSIDE_AREA"),
    ):
        refused(change(client, both.own), why)
        assert not saved(both.own)
    committee = head(college(), name="timetable_committee")
    refused(change(committee, both.nobodys))
    assert change(committee, both.other).status_code < 300
    assert saved(both.other)
    if name != "one more section":  # a new section has a department
        assert change(superuser(), both.nobodys).status_code < 300
        assert saved(both.nobodys)


def _group(client: Client, *placed: SectionPlacement) -> Any:
    rows = [{"term_section_id": one.term_section_id, "group": 1} for one in placed]
    return post(client, "tw_section_group", {"board_id": placed[0].board_id, "assignments": rows})


def test_two_sections_at_once_are_both_of_ones_own(both):
    SectionPlacement.objects.filter(pk=both.other.pk).update(board=both.board)
    client = head(department("CS"))
    assert _group(client, both.own, both.second).status_code == 200
    refused(_group(client, both.own, both.other))
    refused(_group(client, both.own, both.nobodys))
    refused(post(client, "tw_section_group", {"board_id": both.board.pk, "assignments": []}))
    # One nobody knows, and one that is not this timetable's although it stands on it.
    stranger = SimpleNamespace(term_section_id=999999, board_id=both.board.pk)
    refused(_group(client, both.own, stranger))
    outside = lesson(both.scenario, "CS111", "S2")
    TermSection.objects.filter(pk=outside.term_section_id).update(
        scenario=None, academic_year="1448", term="1"
    )
    refused(_group(client, both.own, outside))
    refused(post(client, "tw_placement_remove", {}, outside.pk))
    assert _group(head(department("CS"), department("IS")), both.own, both.other).status_code == 200


def test_half_by_one_role_and_half_by_another_is_not_both(both):
    SectionPlacement.objects.filter(pk=both.other.pk).update(board=both.board)
    roles = role("head", department("CS")), role("timetable_committee", department("IS"))
    client = client_of(person("two-roles", *roles))
    refused(_group(client, both.own, both.other))
    assert _group(client, both.other).status_code == _group(client, both.own).status_code == 200


def test_a_planned_section_is_the_course_it_says(both):
    """It is stored under the code that is sent, and its department is the key's."""
    client = head(department("CS"))
    body = {"board_id": both.board.pk, "section_label": "S1", **_at_another_time(both.own)}
    for false in (
        {"course_code": "IS201", "course_key": "CS111"},
        {"course_code": "", "course_key": "CS111"},
        {"course_code": "CS111", "course_key": "IS201"},
        {"course_code": "CS999"},
    ):
        refused(post(client, "tw_placement_create_planned", {**body, **false}))
    refused(
        post(
            client,
            "tw_placement_create_planned",
            {**body, "course_code": "CS111", "section_label": "S9"},
        )
    )
    assert not TermSection.objects.filter(section__in=["S1", "S9"]).exists()
    # Small letters and a missing key are read as the page reads them.
    fine = post(client, "tw_placement_create_planned", {**body, "course_code": "cs111"})
    assert fine.status_code == 201, fine.content[:300]
    assert TermSection.objects.get(section="S1").course_key == "CS111"


def test_more_sections_are_for_a_department_of_the_timetable(both):
    client, wide = head(department("CS")), head(college(), name="timetable_committee")
    ask = {"course_key": "IS201", "sections": 1}
    for one, named in ((client, {}), (client, {"department": "IS"}), (client, {"department": "COE"}),
                       (wide, {}), (wide, {"department": "COE"})):  # fmt: skip
        refused(post(one, "tw_scenario_budget", {**ask, **named}, both.scenario.pk))
    # Also a course of the others, for one's own students; the page sends the code as it is.
    answer = post(client, "tw_scenario_budget", {**ask, "department": " cs "}, both.scenario.pk)
    assert answer.status_code == 200, answer.content[:300]
    homes = ScenarioSectionHome.objects.filter(course_key="IS201")
    assert sorted(home.department.code for home in homes) == ["CS", "IS", "IS", "IS"]


def test_nobody_gets_a_section_of_the_others_by_adding_one(both):
    """S1 and S2 of IS stand on the board, and an S9 the plan did not ask for; M1 was taken
    off, so its name is the next one the plan gives out. A section CS adds is another one,
    and M1 stays a section of IS."""
    for label in ("S1", "S2", "S9"):
        lesson(both.scenario, "IS201", label)
    assert post(head(department("IS")), "tw_placement_remove", {}, both.other.pk).status_code == 200
    client = head(department("CS"))

    def place(label: str) -> Any:
        body = {"board_id": both.board.pk, "course_code": "IS201", "section_label": label}
        return post(client, "tw_placement_create_planned", {**body, **_at_another_time(both.own)})

    refused(place("M1"))
    ask = {"course_key": "IS201", "sections": 1, "department": "CS"}
    answer = post(client, "tw_scenario_budget", ask, both.scenario.pk)
    assert answer.status_code == 200, answer.content[:300]
    homes = dict(
        ScenarioSectionHome.objects.filter(course_key="IS201").values_list(
            "section_label", "department__code"
        )
    )
    (added,) = [label for label, code in homes.items() if code == "CS"]
    assert homes == {"M1": "IS", "S1": "IS", "S2": "IS", added: "CS"}
    refused(place("M1"))
    assert place(added).status_code == 201


#: What is more than single sections: the address, its number and what it is sent.
WHOLE = {
    "publish": ("tw_scenario_publish", "scenario", {}),
    "copy": ("tw_scenario_copy", "scenario", {"name": "New"}),
    "optimise": ("tw_optimise_v2", "scenario", {}),
    "columns": ("tw_scenario_slots_update", "scenario", {}),
    "blocked times": ("tw_blocked_slots", "scenario", {"day": "SUN", "start": "08:00"}),
    "weekly meetings": ("tw_scenario_budget_meeting_pattern", "scenario", {"course_key": "CS111"}),
    "a new board": ("tw_board_create", None, {"label": "Term 9", "program": "CS"}),
    "repair": ("tw_repair_analyse", None, {}),
    "a run": ("planner_job_submit", None, {"mode": "current"}),
}


@pytest.mark.parametrize("name", WHOLE)
def test_the_whole_timetable_is_the_superusers(both, name):
    address, numbered, body = WHOLE[name]
    args = [both.scenario.pk] if numbered else []
    named = {} if numbered else {"scenario_id": both.scenario.pk, "placement_id": both.own.pk}
    boards = DeliveryBoard.objects.count()
    for client in (head(department("CS")), head(college(), name="timetable_committee")):
        answer = post(client, address, {**body, **named}, *args)
        assert answer.status_code == 403
        assert "You can change the sections of your own department only" in str(answer.json())
        spoken = client.post(
            reverse(address, args=args),
            json.dumps({**body, **named}),
            content_type="application/json",
            headers={"accept-language": "ar"},
        )
        assert "يمكنك تعديل شعب قسمك فقط" in str(spoken.json())
    assert DeliveryBoard.objects.count() == boards


def test_a_class_of_another_timetable_is_not_reached_through_this_one(both):
    """The board is of the joint timetable and the section of another one."""
    theirs = lesson(timetable("IS men", ["IS"]), "IS201").term_section
    own = lesson(timetable("CS men", ["CS"]), "CS111", "M7").term_section
    client = head(department("CS"))
    for section in (theirs, own):
        body = {"board_id": both.board.pk, "term_section_id": section.pk}
        assert (
            post(client, "tw_placement_create", {**body, **_at_another_time(both.own)}).status_code
            == 403
        )
        assert section.placements.count() == 1


# ── AD4: while the change waits ──────────────────────────────────


@pytest.mark.parametrize("name", ["lock", "move", "remove", "students per section"])
def test_a_section_given_to_another_department_meanwhile_is_not_changed(both, name, monkeypatch):
    """The gate has let the person in; the section changes hands before the first row."""
    change, saved = CHANGES[name]
    client = head(department("CS"))
    decide = WriteGuard._decide

    def handed_over(self, using):
        monkeypatch.setattr(WriteGuard, "_decide", decide)
        self._checking = True
        ScenarioSectionHome.objects.filter(course_key="CS111").update(department=_of("IS"))
        self._checking = False
        return decide(self, using)

    monkeypatch.setattr(WriteGuard, "_decide", handed_over)
    answer = change(client, both.own)
    assert answer.status_code == 403, answer.content[:300]
    connection.set_rollback(False)
    assert not saved(both.own)


# ── AD5: the page's own script ───────────────────────────────────


def test_the_page_holds_back_what_is_refused_here_and_nothing_else():
    """``OF_SECTIONS`` in timetable-access.js names the addresses of single sections."""
    script = Path(__file__).parents[1] / "static/js/timetable-access.js"
    found = re.search(r"const OF_SECTIONS = /(.+)/;", script.read_text(encoding="utf-8"))
    pattern = re.compile(found[1].replace(r"\/", "/"))
    of_sections = {
        targets.placed_section,
        targets.sections_in_body,
        targets.planned_section,
        targets.more_sections,
    }
    seen = set()
    for one in urls.urlpatterns:
        change = ROUTES[one.name].change
        if change is None or change.ability != can.TIMETABLE_EDIT:
            continue
        address = "/" + re.sub(r"<\w+:\w+>", "7", str(one.pattern))
        single = change.at in of_sections
        assert bool(pattern.match(address)) is single, (one.name, address)
        seen |= {one.name} if single else set()
    assert len(seen) == 15, sorted(seen)
