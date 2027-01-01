"""A timetable of several departments (owner, 2026-12-30; TIMETABLE_DEPARTMENT_SECTIONS).

"Each department counts its own students and opens the sections for them"; what stays free
is for the others. The counting itself is ``tests/test_section_homes.py``. Here:

* DS1 — off, and for one department, nothing is counted apart and nothing is kept;
* DS2 — Generate opens each department's sections, with its own limits, a lab's chairs
  the most a section taught there takes, and keeps whose each section is;
* DS3 — a section that a person adds belongs to the department they say;
* DS4 — seating: a department's own students first, a seat elsewhere for a better week only;
* DS5 — a class asks for a room of its section's own size, a lab too;
* DS6 — a copy keeps the departments; the report says what each has and what to look at;
* DS7 — the pages' answers: the class, the list, "Add section" and the report;
* DS8 — Section Planning shows the sections that Generate makes, on the page and in Excel.
"""

from __future__ import annotations

import json
from dataclasses import replace

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext, override_settings

from core.models import (
    AuditLog,
    Course,
    DeliveryBoard,
    Programme,
    ProgrammeRequirement,
    Room,
    ScenarioSectionBudget,
    ScenarioSectionCapacity,
    ScenarioSectionHome,
    ScenarioStudentMap,
    SectionPlacement,
    Student,
    TermElective,
    TermSection,
    TimetableScenario,
)
from core.services import timetable_student_assignment as ssa
from core.services.rbac import ROLE_ADVISOR
from core.services.reporting import build_planning_demand, clear_aggregate_cache
from core.services.section_home_plan import (
    chairs_by_section,
    departments_apart,
    departments_of_programmes,
    open_for_department,
    own_terms,
    section_homes,
    students_a_section,
    taught_in_a_lab,
    with_departments,
)
from core.services.section_home_report import (
    department_of_each_section,
    department_report,
    short_name,
)
from core.services.section_homes import Need, share_sections
from core.services.section_plan_pipeline import plan_all_programmes, plan_programmes
from core.services.section_planning import Sizes
from core.services.timetable_assignment_models import (
    RiskTier,
    SectionMeeting,
    SectionState,
    StudentProfile,
)
from core.services.timetable_autoplace import auto_place_board
from core.services.timetable_cpsat_polisher import polish_scenario_with_cpsat
from core.services.timetable_exact_rooming import build_meeting_demands
from core.services.timetable_generate import generate_workspace_scenario
from core.services.timetable_optimizer_v2 import (
    build_section_states_for_scenario,
    build_student_profiles_for_scenario,
)
from core.services.timetable_room_oracle import ROOM_OCCUPIED
from core.services.timetable_rooming import assign_rooms_to_board, simulate_buffer_impact
from core.services.timetable_scenario_copy import copy_timetable_scenario
from core.services.timetable_section_capacity import set_section_capacity
from core.services.timetable_solver import persist_solver_result
from core.services.timetable_workspace import (
    create_planned_section_placements,
    preview_placement_room_candidates,
)
from tests.one_teacher_support import FLAG_ON, place, section
from tests.section_limits_support import save_limit
from tests.test_cpsat_resources import _clashing_pair_polish_inputs
from tests.test_section_planning_rosters import _rows as _sheet_rows
from tests.test_section_planning_rosters import _workbook
from tests.test_section_planning_sizing import _export_rows, _publish, _slot
from tests.test_timetable_section_capacity import _client

ON = {**FLAG_ON, "TIMETABLE_SAME_TIME_TEACHERS": True, "TIMETABLE_DEPARTMENT_SECTIONS": True}
WRITING, LAB, OWN = "GS112::WRITING", "CS112::PROGRAMMING", "IS201::SYSTEMS"


@pytest.fixture
def switched_on(settings):
    for name, value in ON.items():
        setattr(settings, name, value)
    return settings


@pytest.fixture
def college(db, monkeypatch):
    """43 students of CS and 30 of IS, all men. Both take GS112 (CS declares 20 a section, IS
    25) and CS112, taught in a lab (40 and 20; the men's largest lab has 25 chairs). Two
    students of CS take GS112 only, so they are irregular. IS201 is of IS alone."""
    for code, credits, limits in (
        ("GS112 WRITING", 3, {"CS": 20, "IS": 25}),
        ("CS112 PROGRAMMING", 4, {"CS": 40, "IS": 20}),
        ("IS201 SYSTEMS", 3, {"IS": None}),
    ):
        code, name = code.split()
        Course.objects.create(
            course_code=code, department=code[:2], credit_hours=credits, description=name
        )
        for program, limit in limits.items():
            ProgrammeRequirement.objects.create(
                program=program,
                course_code=code,
                course_name=name,
                credit_hours=credits,
                type="Mandatory",
                programme_term=2,
            )
            save_limit(program, code, limit)
    takes: dict[int, list[str]] = {}
    for program, first, count, courses in (
        ("CS", 601000001, 41, ["GS112", "CS112"]),
        ("CS", 601000101, 2, ["GS112"]),
        ("IS", 602000001, 30, ["GS112", "CS112", "IS201"]),
    ):
        for sid in range(first, first + count):
            Student.objects.create(
                student_id=sid, registration_no=str(sid), program=program, section="M"
            )
            takes[sid] = list(courses)
    for code, kind, side, chairs in (
        ("LAB25", "lab", "M", 25),
        ("LAB20", "lab", "M", 20),
        ("LABF60", "lab", "F", 60),
        *((f"HALL{n}", "lecture", "M", 60) for n in range(1, 4)),
    ):
        Room.objects.create(
            room_code=code, room_type=kind, section=side, capacity=chairs, department="CS,IS"
        )

    def recommend(ids, *_scope, **_options):
        return {sid: list(takes.get(sid, [])) for sid in ids}

    for module in ("recommender_batch", "reporting"):
        for name in ("batch_recommend", "batch_recommend_multi_program"):
            monkeypatch.setattr(f"core.services.{module}.{name}", recommend)
    clear_aggregate_cache()
    yield takes
    clear_aggregate_cache()


def build(programs=("CS", "IS"), **options) -> TimetableScenario:
    options = {"run_autoplace": False, "scenario_name": f"departments {len(options)}", **options}
    made = generate_workspace_scenario(1448, 2, list(programs), section="M", **options)
    return TimetableScenario.objects.get(pk=made["scenario"]["id"])


def planned(scenario) -> dict[str, tuple[int, int]]:
    return {
        row.course_key: (row.planned_sections, row.max_per_section)
        for row in ScenarioSectionBudget.objects.filter(scenario=scenario)
    }


def own_limits(scenario) -> dict[tuple[str, str], int]:
    return {
        (row.course_key, row.section_label): row.max_students
        for row in ScenarioSectionCapacity.objects.filter(scenario=scenario)
    }


def homes_of(scenario, course_key: str) -> dict[str, str]:
    """The department of each section of one course."""
    return {k[1]: home for k, home in section_homes(scenario.pk).items() if k[0] == course_key}


def put(scenario, course_key: str, label: str, *meetings, room: str = "") -> TermSection:
    """A section on the timetable's first board."""
    made = section(scenario, course_key, label)
    board = DeliveryBoard.objects.filter(scenario=scenario).order_by("pk").first()
    place(board, made, meetings, room=room)
    return made


# ── DS1: when nobody is counted apart ────────────────────────────────────


def test_ds1_off_the_students_are_counted_together_as_before(college):
    scenario = build()
    # 73 students at the lowest limit, 20; 71 likewise.
    assert planned(scenario) == {WRITING: (4, 20), LAB: (4, 20), OWN: (1, 40)}
    assert not ScenarioSectionHome.objects.exists()
    assert not ScenarioSectionCapacity.objects.exists()
    assert department_report(scenario) is None


def test_ds1b_two_programmes_of_one_department_are_counted_together(college, switched_on):
    for program in ("AI", "DS"):
        ProgrammeRequirement.objects.create(
            program=program, course_code="GS112", course_name="WRITING", programme_term=2
        )
    Student.objects.filter(program="CS").update(program="AI")
    Student.objects.filter(program="IS").update(program="DS")
    assert departments_apart(["AI", "DS"]) == {}
    build(["AI", "DS"])
    assert not ScenarioSectionHome.objects.exists()


def test_ds1c_who_is_counted_apart(db, switched_on):
    assert departments_apart(["AI", "DS", "CS"]) == {"AI": "AIDS", "DS": "AIDS", "CS": "CS"}
    # A programme the college's list does not know: nobody is counted apart.
    assert departments_apart(["CS", "IS", "XX"]) == {}
    switched_on.TIMETABLE_DEPARTMENT_SECTIONS = False
    assert departments_apart(["AI", "CS"]) == {}


def test_ds1d_the_switch_needs_the_same_time_rule(db, switched_on):
    switched_on.TIMETABLE_SAME_TIME_TEACHERS = False
    assert departments_apart(["AI", "CS"]) == {}


def test_ds1e_switched_off_later_the_kept_departments_are_not_read(college, switched_on):
    scenario = build()
    assert section_homes(scenario.pk)
    switched_on.TIMETABLE_DEPARTMENT_SECTIONS = False
    assert section_homes(scenario.pk) == chairs_by_section(scenario.pk) == {}
    assert department_report(scenario) is None
    assert {p.home for p in build_student_profiles_for_scenario(scenario.pk).values()} == {""}


def test_ds1f_a_timetable_made_before_the_switch_has_no_departments(college, switched_on):
    switched_on.TIMETABLE_DEPARTMENT_SECTIONS = False
    scenario = build()
    switched_on.TIMETABLE_DEPARTMENT_SECTIONS = True
    assert departments_of_programmes(scenario.pk) == {}
    assert departments_of_programmes(build(scenario_name="after").pk)["CS"] == "CS"


# ── DS2: Generate ─────────────────────────────────────────────────────────


def test_ds2_each_department_opens_its_own_sections_with_its_own_limits(college, switched_on):
    scenario = build()
    # GS112: CS has 43 for 20, two sections and three over; IS 30 for 25, one and five
    # over. One more is needed: at IS, whose five are all regular (of the three, two are not).
    # CS112: at CS the lab's 25 chairs are the limit, not the 40 it declares.
    assert planned(scenario) == {WRITING: (4, 20), LAB: (4, 20), OWN: (1, 40)}
    assert section_homes(scenario.pk) == {
        (WRITING, "S1"): "CS",
        (WRITING, "S2"): "IS",
        (WRITING, "S3"): "CS",
        (WRITING, "S4"): "IS",
        (LAB, "S1"): "CS",
        (LAB, "S2"): "IS",
        (LAB, "S3"): "CS",
        (LAB, "S4"): "IS",
        (OWN, "S1"): "IS",
    }
    # The course has the lowest limit; a section with a higher one has its own.
    assert own_limits(scenario) == {
        (WRITING, "S2"): 25,
        (WRITING, "S4"): 25,
        (LAB, "S1"): 25,
        (LAB, "S3"): 25,
    }


def test_ds2b_a_limit_set_for_the_run_is_everybodys(college, switched_on):
    scenario = build(course_overrides={"GS112": 30})
    assert planned(scenario)[WRITING] == (3, 30)
    assert not [key for key in own_limits(scenario) if key[0] == WRITING]


def test_ds2c_the_other_sides_labs_say_nothing(college, switched_on):
    Student.objects.update(section="F")
    made = generate_workspace_scenario(
        1448, 2, ["CS", "IS"], section="F", scenario_name="women", run_autoplace=False
    )
    # The women's lab has 60 chairs, so CS keeps its 40: one section, and its 41st student
    # takes a free seat of IS.
    scenario = TimetableScenario.objects.get(pk=made["scenario"]["id"])
    assert planned(scenario)[LAB] == (3, 20)
    assert section_homes(scenario.pk)[LAB, "S2"] == "CS"
    assert own_limits(scenario)[LAB, "S2"] == 40


def test_ds2d_a_sheet_says_both_limits(db):
    def said(*needs: Need) -> int | str:
        (row,) = with_departments([{"course_key": "X"}], {"X": share_sections(needs)})
        return students_a_section(row)

    assert said(Need("CS", 40, 0, 40), Need("IS", 50, 0, 25)) == "25-40"
    assert said(Need("CS", 40, 0, 40), Need("IS", 40, 0, 40)) == 40
    # CS opens none: its limit is no section's.
    assert said(Need("CS", 3, 0, 20), Need("IS", 40, 0, 45)) == 45
    assert students_a_section({"max_per_section": 30}) == 30


def _row_of(*needs: Need) -> tuple:
    (row,) = with_departments([{"course_key": "X"}], {"X": share_sections(needs)})
    names = ("num_sections", "max_per_section", "avg_per_section", "fill_percent", "status")
    return tuple(row[name] for name in names)


def test_ds2e_the_row_of_a_course(db):
    # IS seats the 3 of CS, whose lower limit is then no section's: 43 for 45.
    assert _row_of(Need("CS", 3, 0, 20), Need("IS", 40, 0, 45)) == (1, 45, 43, 96, "")
    assert _row_of(Need("CS", 20, 1, 20), Need("IS", 20, 0, 21)) == (2, 20, 21, 100, "full")
    assert _row_of(Need("CS", 9, 0, 15)) == (1, 15, 9, 60, "underfilled")


def test_ds2f_the_courses_with_a_class_in_a_lab(db):
    ProgrammeRequirement.objects.create(
        program="CS", course_code="CS220", course_name="ONLINE", programme_term=2, is_online=True
    )
    courses = {"CS112::PROGRAMMING": 4, "CS220::ONLINE": 4, "ENG101::ENGLISH": 4, "GS112::W": 3}
    credits = {key: {"credit_hours": hours} for key, hours in courses.items()}
    assert taught_in_a_lab(["CS", "IS"], credits) == {"CS112::PROGRAMMING"}


# ── DS3: a section a person adds ─────────────────────────────────────────


def test_ds3_an_added_section_gets_its_department_and_that_departments_limit(college, switched_on):
    scenario = build()
    open_for_department(scenario, WRITING, ["S5"], "IS")
    open_for_department(scenario, WRITING, ["S6"], "CS")
    open_for_department(scenario, OWN, ["S2"], "CS")  # the first section of CS
    homes = section_homes(scenario.pk)
    assert (homes[WRITING, "S5"], homes[WRITING, "S6"], homes[OWN, "S2"]) == ("IS", "CS", "CS")
    chairs = chairs_by_section(scenario.pk)
    assert (chairs[WRITING, "S5"], chairs[WRITING, "S6"], chairs[OWN, "S2"]) == (25, 20, 40)


def test_ds3b_a_section_that_has_a_department_keeps_it_and_its_limit(college, switched_on):
    scenario = build()
    set_section_capacity(scenario, WRITING, "S2", 23)
    for department in ("CS", "IS"):
        open_for_department(scenario, WRITING, ["S2", "S5"], department)
        assert section_homes(scenario.pk)[WRITING, "S2"] == "IS"
        assert section_homes(scenario.pk)[WRITING, "S5"] == "CS"
        assert own_limits(scenario)[WRITING, "S2"] == 23


@pytest.mark.parametrize(
    ("declares", "slot_declares", "limit"),
    [(None, None, 40), (18, None, 18), (None, 15, 15), (45, None, 45)],
)
def test_ds3c_the_first_section_of_a_department_has_a_limit_it_declares(
    college, switched_on, declares, slot_declares, limit
):
    """IS201 is of IS alone, 40 a section. CS declares a limit for it, or for the elective
    slot it fills this term, and so its sections have it; or it declares none."""
    if declares:
        ProgrammeRequirement.objects.create(
            program="CS", course_code="IS201", course_name="SYSTEMS"
        )
        save_limit("CS", "IS201", declares)
    if slot_declares:
        _slot("CS", "CSE1", slot_declares)
        _publish("CS", "CSE1", "IS201")
        TermElective.objects.update(term=2)
    scenario = build()
    open_for_department(scenario, OWN, ["S2", "S3"], "CS")
    chairs = chairs_by_section(scenario.pk)
    assert (chairs[OWN, "S1"], chairs[OWN, "S2"], chairs[OWN, "S3"]) == (40, limit, limit)
    assert planned(scenario)[OWN][1] == 40


@pytest.mark.parametrize(("gender", "limit"), [("M", 40), ("F", 15)])
def test_ds3e_the_slot_it_fills_is_that_of_the_timetables_own_side(
    college, switched_on, gender, limit
):
    """IS201 fills the elective slot of CS for the women alone, and the slot declares 15."""
    _slot("CS", "CSE1", 15)
    _publish("CS", "CSE1", "IS201")
    TermElective.objects.update(term=2)
    TermElective.objects.filter(side="M").delete()
    scenario = build()
    scenario.gender = gender
    scenario.save(update_fields=["gender"])
    open_for_department(scenario, OWN, ["S2"], "CS")
    assert chairs_by_section(scenario.pk)[OWN, "S2"] == limit


@pytest.mark.parametrize(("gender", "limit"), [("M", 18), ("F", 22), ("", 18)])
def test_ds3f_the_limit_is_the_one_of_the_timetables_own_side(college, switched_on, gender, limit):
    """An old timetable of men and women goes by the lower of the two."""
    ProgrammeRequirement.objects.create(program="CS", course_code="IS201", course_name="SYSTEMS")
    save_limit("CS", "IS201", 18, sides="M")
    save_limit("CS", "IS201", 22, sides="F")
    scenario = build()
    scenario.gender = gender
    scenario.save(update_fields=["gender"])
    open_for_department(scenario, OWN, ["S2"], "CS")
    assert chairs_by_section(scenario.pk)[OWN, "S2"] == limit


def test_ds3d_a_first_section_in_a_lab_is_never_larger_than_the_lab(college, switched_on):
    """CS declares 40 for CS112, and the men's largest lab has 25 chairs."""
    for sid in college:
        if sid < 602000000:
            college[sid] = ["GS112"]
    scenario = build()
    assert set(homes_of(scenario, LAB).values()) == {"IS"}
    open_for_department(scenario, LAB, ["S7"], "CS")
    assert chairs_by_section(scenario.pk)[LAB, "S7"] == 25


# ── DS4: who gets a seat ─────────────────────────────────────────────────


def _section(sid: str, start: int, home: str = "", *, seats: int = 1, course: str = "A"):
    return SectionState(
        section_id=sid,
        course_code=course,
        meetings=[SectionMeeting(day=0, start_min=start, end_min=start + 60)],
        max_capacity=seats,
        reserve_capacity=0,
        home=home,
    )


def _student(sid: str, home: str = "", *, tier: int = 1, courses=("A",), regular: bool = False):
    return StudentProfile(
        student_id=sid,
        department=home,
        recommended_courses=list(courses),
        risk_tier=RiskTier(tier),
        intra_tier_score=0.0,
        is_regular=regular,
        home=home,
    )


def _seat(sections, students, **options) -> dict[str, dict[str, str]]:
    by_id = ssa.build_sections_by_id(sections)
    states, _unresolved = ssa.assign_students_to_sections(
        {student.student_id: student for student in students},
        by_id,
        ssa.build_sections_by_course(by_id),
        {},
        **options,
    )
    return {sid: dict(state.assigned_sections) for sid, state in states.items()}


@pytest.mark.parametrize("guest_tier", [1, 3])
@pytest.mark.parametrize("homes", [("CS", "IS"), ("", "")])
def test_ds4_a_guest_waits_until_every_own_student_has_a_seat(homes, guest_tier):
    """The guest's turn comes first (a failed course, or of two like students the later
    number), and the one seat of CS is for the student of CS."""
    students = [_student("the guest", homes[1], tier=guest_tier), _student("own", homes[0])]
    seated = _seat([_section("A1", 480, homes[0])], students)
    first = "own" if homes[0] else "the guest"  # without departments: as before
    assert {sid for sid, sections in seated.items() if sections} == {first}


def test_ds4b_a_guest_gets_the_seats_that_stay_free():
    students = [_student("guest", "IS", tier=3), _student("own", "CS")]
    seated = _seat([_section("A1", 480, "CS", seats=2)], students)
    assert seated == {"guest": {"A": "A1"}, "own": {"A": "A1"}}


@pytest.mark.parametrize("guest_tier", [1, 3])  # after the own student, and before
def test_ds4b2_an_own_student_who_cannot_come_leaves_the_seat(guest_tier):
    own = _student("own", "CS", tier=2, courses=("0", "A"))  # course 0 meets at the same time
    seated = _seat(
        [_section("A1", 480, "CS"), _section("O1", 480, course="0")],
        [own, _student("guest", "IS", tier=guest_tier)],
    )
    assert seated == {"own": {"0": "O1"}, "guest": {"A": "A1"}}


def test_ds4b3_a_seat_is_kept_for_the_own_students_still_to_come_only():
    """Three seats of CS: one own student sits already and one is still to come, so one seat
    is free for a guest, not two. The seats of nobody's section are kept for nobody."""
    students = [
        _student("own1", "CS", tier=3),
        *(_student(f"guest{n}", "IS", tier=2) for n in (1, 2)),
        _student("own2", "CS"),
    ]
    for sections, where in (
        ([_section("A1", 480, "CS", seats=3)], "A1"),
        ([_section("A1", 480, seats=1), _section("A2", 480, "CS", seats=2)], "A1"),
    ):
        seated = _seat(sections, students)
        assert seated["own1"] and seated["own2"]
        assert sorted(map(str, (seated["guest1"], seated["guest2"]))) == [
            f"{{'A': '{where}'}}",
            "{}",
        ]


def test_ds4b4_whoever_had_their_turn_needs_no_seat_kept():
    section = _section("A1", 480, "CS", seats=2)
    first, second, guest = _student("own1", "CS"), _student("own2", "CS"), _student("guest", "IS")
    doors = ssa._Doors([first, second, guest])
    option = (section, None, False)
    assert doors.open_to(guest, "A", [(section, None)], [option]) == []  # two seats, two to come
    doors.comes(first)
    assert doors.open_to(guest, "A", [(section, None)], [option]) == [option]


def _two_in_the_way(*more: SectionState) -> tuple[list[SectionState], list[StudentProfile]]:
    """The guest waits for C while its seat is kept for ``own``, who cannot come (Z meets
    then), and has taken the early A and B meanwhile: both stand in the way of C."""
    both = _section("C1", 480, "CS", course="C")
    both.meetings.append(SectionMeeting(day=1, start_min=480, end_min=540))
    late = _section("B1", 480, course="B")
    late.meetings[0] = SectionMeeting(day=1, start_min=480, end_min=540)
    sections = [
        both,
        _section("A1", 480, course="A"),
        _section("A2", 700, course="A"),
        late,
        _section("B2", 900, course="B"),
        _section("Z1", 480, course="0"),
        *more,
    ]
    guest = _student("guest", "IS", tier=3, courses=("A", "B", "C"))
    return sections, [guest, _student("own", "CS", courses=("0", "C"))]


def test_ds4b6_who_waited_for_a_seat_that_stayed_free_gets_it():
    seated = _seat(*_two_in_the_way())
    assert seated["guest"] == {"A": "A2", "B": "B2", "C": "C1"}
    assert seated["own"] == {"0": "Z1"}


@pytest.mark.parametrize("gone", [("A2", "B2"), ("A2",), ("B2",)])
def test_ds4b7_a_seat_that_would_cost_another_course_stays_free(gone):
    """A or B has nowhere else to go. The guest's week stays as it was, with the reason for
    C, and nobody is counted in a section they left."""
    sections, students = _two_in_the_way()
    by_id = ssa.build_sections_by_id([s for s in sections if s.section_id not in gone])
    states, _missing = ssa.assign_students_to_sections(
        {student.student_id: student for student in students},
        by_id,
        ssa.build_sections_by_course(by_id),
        {},
    )
    assert states["guest"].assigned_sections == {"A": "A1", "B": "B1"}
    assert {c: why.reason for c, why in states["guest"].unresolved_courses.items()} == {
        "C": "all_clash"
    }
    seated = {sid: sorted(section.enrolled_student_ids) for sid, section in by_id.items()}
    assert {sid: who for sid, who in seated.items() if who} == {
        **{"A1": ["guest"], "B1": ["guest"], "Z1": ["own"]}
    }
    assert {sid: section.current_enrollment for sid, section in by_id.items()} == {
        sid: len(who) for sid, who in seated.items()
    }


def test_ds4b5_a_section_of_nobody_is_open_to_everybody():
    """Also while a student of no department is still to come for its last seat."""
    seated = _seat(
        [_section("A1", 480), _section("A2", 480, "CS")],
        [_student("guest", "IS", tier=3), _student("own", "CS"), _student("nobody")],
    )
    assert seated == {"guest": {"A": "A1"}, "own": {"A": "A2"}, "nobody": {}}


@pytest.mark.parametrize(
    ("home_start", "chosen"),
    # B ends at 9:00. The class elsewhere follows at once; the one at home 10 or 20 later.
    [(550, "home"), (560, "away")],
)
def test_ds4c_a_seat_elsewhere_is_for_a_better_week_only(home_start, chosen):
    sections = [
        _section("B1", 480, course="B", seats=9),
        _section("home", home_start, "IS", seats=9),
        _section("away", 540, "CS", seats=9),
    ]
    student = _student("s", "IS", courses=("B", "A"))
    assert _seat(sections, [student])["s"]["A"] == chosen
    # A section of nobody and a student of no department know no price.
    nobody = _student("s", "", courses=("B", "A"))
    assert _seat(sections, [nobody])["s"]["A"] == "away"
    sections[2] = _section("nobody's", 540, seats=9)
    assert _seat(sections, [student])["s"]["A"] == "nobody's"


@pytest.mark.parametrize(("home_start", "chosen"), [(550, "home"), (560, "away")])
def test_ds4d_the_last_step_uses_the_same_price(home_start, chosen):
    """Regular-first re-seating (the pages' last step): the regular student was seated last
    and got what was left; now they may change with the one who sits better."""
    sections = [
        _section("B1", 480, course="B", seats=9),
        _section("home", home_start, "IS", seats=2),
        _section("away", 540, "CS", seats=2),
    ]
    regular = _student("reg", "IS", courses=("B", "A"), regular=True)
    others = [_student("cs", "CS", tier=3), _student("is", "IS", tier=3)]
    seated = _seat(sections, [regular, *others], regular_first=True)
    assert seated["reg"]["A"] == chosen


@override_settings(TIMETABLE_CPSAT_WORKERS=1)
def test_ds4f_the_exact_polisher_keeps_whose_sections_they_are(db):
    inputs = _clashing_pair_polish_inputs()
    inputs["current_sections"] = [
        replace(s, home=home)
        for s, home in zip(inputs["current_sections"], ["AIDS", "IS"], strict=True)
    ]
    result = polish_scenario_with_cpsat(**inputs)
    assert {s.section_id: s.home for s in result["improved_sections"]} == {
        "AI101_S1": "AIDS",
        "DS201_S1": "IS",
    }


def test_ds4e_the_timetable_says_whose_sections_and_students_are(college, switched_on):
    scenario = build()
    put(scenario, WRITING, "S1", ("SUN", "09:00", "10:15"), ("TUE", "09:00", "10:15"))
    put(scenario, WRITING, "S2", ("SUN", "10:50", "12:05"), ("TUE", "10:50", "12:05"))
    put(scenario, WRITING, "S9", ("MON", "09:00", "10:15"), ("WED", "09:00", "10:15"))
    states = {s.section_id: s for s in build_section_states_for_scenario(scenario.pk)}
    assert {sid: state.home for sid, state in states.items()} == {
        f"{WRITING}_S1": "CS",
        f"{WRITING}_S2": "IS",
        f"{WRITING}_S9": "",  # a section that nobody opened for a department
    }
    # A department's section asks for as many chairs as its limit; the other one for the
    # course's average and a tenth.
    assert [states[f"{WRITING}_S{n}"].demand_capacity for n in (1, 2, 9)] == [20, 25, 20]
    bare = build_section_states_for_scenario(scenario.pk, seat_caps=False)
    assert {state.home for state in bare} == {""}
    profiles = build_student_profiles_for_scenario(scenario.pk)
    assert profiles["601000001"].home == "CS" and profiles["602000001"].home == "IS"


# ── DS5: rooms ───────────────────────────────────────────────────────────


def _lab_classes(scenario) -> None:
    for label, day in (("S1", "SUN"), ("S2", "SUN")):
        put(scenario, LAB, label, (day, "09:00", "10:40"))


def rooms_of(scenario) -> dict[str, str]:
    return dict(
        SectionPlacement.objects.filter(board__scenario=scenario).values_list(
            "term_section__section", "room"
        )
    )


def test_ds5_a_class_gets_a_lab_with_a_chair_for_each_student(college, switched_on):
    scenario = build()
    _lab_classes(scenario)
    board = DeliveryBoard.objects.get(scenario=scenario)
    assert assign_rooms_to_board(board.pk)["unassigned"] == 0
    assert rooms_of(scenario) == {"S1": "LAB25", "S2": "LAB20"}  # 25 of CS, 20 of IS
    # The recovery step asks for the same, without a tenth more.
    needs = {d.term_section_id: d.required_capacity for d in build_meeting_demands(scenario.pk)}
    labels = dict(TermSection.objects.filter(scenario=scenario).values_list("pk", "section"))
    assert {labels[pk]: need for pk, need in needs.items()} == {"S1": 25, "S2": 20}


def test_ds5b_without_departments_a_labs_chairs_are_not_counted_as_before(college):
    scenario = build()
    _lab_classes(scenario)
    board = DeliveryBoard.objects.get(scenario=scenario)
    assert assign_rooms_to_board(board.pk)["unassigned"] == 0
    assert rooms_of(scenario) == {"S1": "LAB20", "S2": "LAB25"}


def test_ds5c_the_placer_and_the_audit_ask_for_the_sections_own_size(college, switched_on):
    scenario = build(run_autoplace=True)
    chairs = chairs_by_section(scenario.pk)
    capacity = dict(Room.objects.values_list("room_code", "capacity"))
    classes = SectionPlacement.objects.filter(board__scenario=scenario).select_related(
        "term_section"
    )
    assert {(p.term_section.course_key, p.term_section.section) for p in classes} == set(chairs)
    for row in classes:
        which = (row.term_section.course_key, row.term_section.section)
        assert capacity[row.room] >= chairs[which], which


def test_ds5c2_the_placer_looks_for_a_time_when_a_large_enough_lab_is_free(college, switched_on):
    """LAB25 is taken all week but for one time; LAB20, always free, is too small for CS."""
    scenario = build()
    ScenarioSectionBudget.objects.filter(scenario=scenario).exclude(course_key=LAB).delete()
    ScenarioSectionBudget.objects.filter(scenario=scenario).update(planned_sections=1)
    other = DeliveryBoard.objects.create(scenario=scenario, label="Other", nominal_term=9)
    taken = [
        (day, start, end)
        for day in ("SUN", "MON", "TUE", "WED", "THU")
        for start, end in (
            ("09:00", "10:40"),
            ("10:45", "12:25"),
            ("13:00", "14:40"),
            ("14:45", "16:25"),
            ("16:30", "18:10"),
        )
        if (day, start) != ("WED", "14:45")
    ]
    place(other, section(scenario, "XX1::OTHER", "S1"), taken, room="LAB25")
    board = DeliveryBoard.objects.exclude(pk=other.pk).get(scenario=scenario)
    auto_place_board(board.pk)
    lab = SectionPlacement.objects.get(board=board, start_time="14:45")
    assert (lab.day, lab.room) == ("WED", "LAB25")


def test_ds5c3_two_classes_at_one_time_and_one_large_enough_lab(college, switched_on):
    """The reason is the lab in use, not its size: nothing is added for late students."""
    switched_on.TIMETABLE_PR2_ROOM_ORACLE_ENABLED = True
    scenario = build()
    for label in ("S1", "S3"):  # both of CS, 25 each
        put(scenario, LAB, label, ("SUN", "09:00", "10:40"))
    board = DeliveryBoard.objects.get(scenario=scenario)
    done = assign_rooms_to_board(board.pk)
    assert (done["unassigned"], sorted(rooms_of(scenario).values())) == (1, ["LAB25", "UNASSIGNED"])
    assert [failure["reason"] for failure in done["room_failures"]] == [ROOM_OCCUPIED]
    # The comparison of buffers asks the same, whatever is added elsewhere.
    SectionPlacement.objects.filter(board=board).update(room="")
    tried = simulate_buffer_impact(board.pk, [1.0, 3.0])["results"]
    assert [(row["assigned"], row["unassigned"]) for row in tried] == [(1, 1), (1, 1)]


def test_ds5c4_the_rooms_offered_for_a_class_have_its_sections_size(college, switched_on):
    scenario = build()
    put(scenario, WRITING, "S2", ("SUN", "09:00", "10:15"))
    placement = SectionPlacement.objects.get(board__scenario=scenario)
    asked = preview_placement_room_candidates(placement.pk)["target"]["required_capacity"]
    assert asked == 25
    ScenarioSectionCapacity.objects.filter(scenario=scenario).update(max_students=30)
    asked = preview_placement_room_candidates(placement.pk)["target"]["required_capacity"]
    assert asked == 30


@pytest.mark.parametrize("on", [True, False])
def test_ds5d_a_placed_section_keeps_its_own_size(college, switched_on, on):
    """Repair and the seats of a board read the number kept with the section itself."""
    switched_on.TIMETABLE_DEPARTMENT_SECTIONS = on
    scenario = build(run_autoplace=True)
    course = {key: limit for key, (_sections, limit) in planned(scenario).items()}

    def kept() -> dict[tuple[str, str], int]:
        return {
            (row.course_key, row.section): row.available_capacity
            for row in TermSection.objects.filter(scenario=scenario)
        }

    placer = kept()
    assert placer == (chairs_by_section(scenario.pk) if on else {k: course[k[0]] for k in placer})
    assert (placer[WRITING, "S1"], placer[WRITING, "S2"]) == ((20, 25) if on else (20, 20))

    # The same from the exact placer, and from a person.
    board = DeliveryBoard.objects.get(scenario=scenario)
    SectionPlacement.objects.filter(board=board).delete()
    TermSection.objects.filter(scenario=scenario).delete()
    create_planned_section_placements(
        board.pk,
        course_code="GS112",
        course_key=WRITING,
        course_name="WRITING",
        section_label="S2",
        capacity=20,
        meetings=[{"day": "SUN", "start_time": "09:00", "end_time": "10:15"}],
        required_meetings=1,
    )
    persist_solver_result(
        board.pk,
        {
            "status": "optimal",
            "placements": [
                {
                    "course_code": WRITING,
                    "display_code": "GS112",
                    "section": "S4",
                    "meetings": [{"day": "MON", "start": "09:00", "end": "10:15"}],
                }
            ],
        },
    )
    assert kept() == {key: placer[key] for key in ((WRITING, "S2"), (WRITING, "S4"))}


# ── DS6: the copy and the report ─────────────────────────────────────────


def test_ds6_a_copy_keeps_the_departments(college, switched_on):
    scenario = build()
    before = section_homes(scenario.pk)
    copied = copy_timetable_scenario(scenario.pk, name="Copy", created_by="me").scenario
    assert section_homes(copied.pk) == before == section_homes(scenario.pk)
    assert chairs_by_section(copied.pk) == chairs_by_section(scenario.pk)


def test_ds6b_the_report(college, switched_on):
    scenario = build()
    report = department_report(scenario)
    rows = {row["code"]: row for row in report["departments"]}
    assert set(rows) == {"CS", "IS"}
    assert rows["CS"] | {"name": "", "name_ar": ""} == {
        "code": "CS",
        "short": "CS",
        "name": "",
        "name_ar": "",
        "programmes": ["CS"],
        "students": 43,
        "sections": 4,
        "seats": 90,
        "away": 3,
        "free": 9,
    }
    writing = next(row for row in report["courses"] if row["course_key"] == WRITING)
    assert writing["departments"] == [
        {
            "department": "CS",
            "sections": 2,
            "labels": ["S1", "S3"],
            "max_students": [20],
            "seats": 40,
            "regular": 41,
            "irregular": 2,
            "away": 3,
            "free": 0,
        },
        {
            "department": "IS",
            "sections": 2,
            "labels": ["S2", "S4"],
            "max_students": [25],
            "seats": 50,
            "regular": 30,
            "irregular": 0,
            "away": 0,
            "free": 20,
        },
    ]
    found = [(c["course_code"], c["code"], c.get("raised")) for c in report["checks"]]
    assert found == [
        ("CS112", "section_for_few_students", None),
        ("CS112", "small_raise_saves_a_section", 21),
        ("GS112", "section_for_few_students", None),
        ("GS112", "small_raise_saves_a_section", 24),
    ]


def test_ds6c_the_report_follows_what_a_person_changes(college, switched_on):
    scenario = build()
    # A limit above the largest lab, and fewer seats than students.
    ScenarioSectionCapacity.objects.filter(course_key=LAB, section_label="S1").update(
        max_students=26
    )
    ScenarioSectionHome.objects.filter(course_key=WRITING, section_label="S4").delete()
    checks = department_report(scenario)["checks"]
    assert [c for c in checks if c["code"] == "limit_above_the_labs"] == [
        {
            "course_key": LAB,
            "course_code": "CS112",
            "course_name": "PROGRAMMING",
            "code": "limit_above_the_labs",
            "sections": ["S1"],
            "chairs": 25,
        }
    ]
    assert [c["students"] for c in checks if c["code"] == "more_students_than_seats"] == [8]
    # As many seats as students is enough.
    ScenarioSectionCapacity.objects.create(
        scenario=scenario, course_key=OWN, section_label="S1", max_students=30
    )
    assert not [c for c in department_report(scenario)["checks"] if c["course_key"] == OWN]


def _raises(scenario) -> dict[str, int]:
    checks = department_report(scenario)["checks"]
    return {
        c["course_code"]: c["raised"] for c in checks if c["code"] == "small_raise_saves_a_section"
    }


def test_ds6c2_a_small_raise_is_said_only_where_it_saves_a_section(college, switched_on):
    scenario = build()
    assert _raises(scenario) == {"CS112": 21, "GS112": 24}
    open_for_department(scenario, WRITING, ["S5"], "IS")  # one more than the count asks for
    assert _raises(scenario) == {"CS112": 21}
    Room.objects.filter(room_code="LAB25").delete()  # the largest lab has 20 chairs now
    assert _raises(scenario) == {}


def test_ds6c3_few_students_are_not_said_where_seats_are_missing(college, switched_on):
    """Two students each: with one section less 4 have no seat, and 2 have none already."""
    scenario = build()
    labels = [f"S{number}" for number in range(1, 15)]
    open_for_department(scenario, OWN, labels[1:], "IS")
    ScenarioSectionCapacity.objects.filter(scenario=scenario, course_key=OWN).delete()
    ScenarioSectionCapacity.objects.bulk_create(
        ScenarioSectionCapacity(
            scenario=scenario, course_key=OWN, section_label=label, max_students=2
        )
        for label in labels
    )
    checks = department_report(scenario)["checks"]
    assert [c["code"] for c in checks if c["course_key"] == OWN] == ["more_students_than_seats"]


def test_ds6c4_a_small_section_beside_a_large_one_may_be_for_few_students(college, switched_on):
    """30 students of IS in sections for 25 and 7 beside it: 5 need the small one."""
    scenario = build()
    open_for_department(scenario, OWN, ["S2"], "IS")
    set_section_capacity(scenario, OWN, "S1", 25)
    set_section_capacity(scenario, OWN, "S2", 7)
    checks = department_report(scenario)["checks"]
    assert [c for c in checks if c["course_key"] == OWN and "few" in c["code"]] == [
        {
            **{"course_key": OWN, "course_code": "IS201", "course_name": "SYSTEMS"},
            **{"code": "section_for_few_students", "students": 5},
        }
    ]


def test_ds6d_the_short_name_leaves_the_second_plan_out():
    assert short_name(["DS2", "AI", "AI2", "DS"]) == "AI/DS"
    assert short_name(["CS2"]) == "CS"


# ── DS7: the pages' answers ──────────────────────────────────────────────


@pytest.fixture
def owner(db) -> Client:
    client = Client()
    client.force_login(User.objects.create_superuser("departments-owner"))
    return client


def test_ds7_a_class_says_which_department_opened_it(college, switched_on, owner):
    scenario = build()
    for label, start, end in (("S1", "09:00", "10:15"), ("S9", "10:50", "12:05")):
        put(scenario, WRITING, label, ("SUN", start, end), ("TUE", start, end))
    board = DeliveryBoard.objects.get(scenario=scenario)

    def classes():
        answer = owner.get(f"/ops/tw/boards/{board.pk}/").json()
        return {row["section"]: row for row in answer["placements"]}

    said = classes()
    assert said["S1"]["department"] == {"code": "CS", "short": "CS"}
    assert said["S9"]["department"] is None
    switched_on.TIMETABLE_DEPARTMENT_SECTIONS = False
    assert not any("department" in row for row in classes().values())
    with CaptureQueriesContext(connection) as asked:
        assert department_of_each_section(scenario.pk) == {}
    assert not asked.captured_queries


def _post(owner: Client, scenario, **body):
    return owner.post(
        f"/ops/tw/scenarios/{scenario.pk}/budget/",
        data=json.dumps(body),
        content_type="application/json",
    )


def test_ds7b_a_new_section_says_its_department(college, switched_on, owner):
    scenario = build()
    before = planned(scenario)
    refused = _post(owner, scenario, course_key=WRITING, sections=2)
    assert refused.status_code == 400
    assert refused.json()["error"]["code"] == "VALIDATION_DEPARTMENT"
    assert _post(owner, scenario, course_key=WRITING, department="AIDS").status_code == 400
    assert planned(scenario) == before

    answer = _post(owner, scenario, course_key=WRITING, sections=2, department="IS").json()
    assert [row["code"] for row in answer["departments"]] == ["CS", "IS"]
    homes = section_homes(scenario.pk)
    assert (homes[WRITING, "S5"], homes[WRITING, "S6"]) == ("IS", "IS")
    assert own_limits(scenario)[WRITING, "S6"] == 25
    row = next(row for row in answer["budget"] if row["course_key"] == WRITING)
    assert row["next_section_labels"] == ["S1", "S2", "S3", "S4", "S5", "S6"]
    assert [one["short"] for one in row["next_section_departments"]] == [
        *("CS", "IS", "CS", "IS", "IS", "IS")
    ]
    assert row["next_section_departments"][0] == {"code": "CS", "short": "CS"}
    entry = AuditLog.objects.filter(action="tw.scenario.budget.add").latest("pk")
    assert json.loads(entry.details_json)["department"] == "IS"


def test_ds7b2_one_more_section_when_all_are_placed(college, switched_on, owner):
    scenario = build()
    put(scenario, OWN, "S1", ("SUN", "09:00", "10:15"))
    assert _post(owner, scenario, course_key=OWN, sections=1, department="CS").status_code == 200
    homes = section_homes(scenario.pk)
    assert (homes[OWN, "S1"], homes[OWN, "S2"]) == ("IS", "CS")


def test_ds7b3_a_section_taken_off_stays_its_departments(college, switched_on, owner):
    """S1 of IS was taken off after somebody placed an S9 the plan does not ask for: S1 is
    the next name the plan gives out. A section CS adds gets another name, and S1 comes back
    as a section of IS; when IS adds one, S1 is that one."""
    for department, plan, names in (("CS", 3, ["S1", "S2"]), ("IS", 2, ["S1"])):
        scenario = build(scenario_name=department)
        put(scenario, OWN, "S9", ("SUN", "09:00", "10:15"), ("TUE", "09:00", "10:15"))
        section(scenario, OWN, "S1")
        set_section_capacity(scenario, OWN, "S1", 33)
        answer = _post(owner, scenario, course_key=OWN, sections=1, department=department).json()
        row = next(row for row in answer["budget"] if row["course_key"] == OWN)
        assert (row["planned_sections"], row["next_section_labels"]) == (plan, names)
        assert homes_of(scenario, OWN) == dict(zip(names, ["IS", department], strict=False))
        assert own_limits(scenario)[OWN, "S1"] == 33


def test_ds7c_a_new_course_is_opened_by_a_department_too(college, switched_on, owner):
    """With the number typed for it, whatever the plan of CS says (40)."""
    ProgrammeRequirement.objects.create(program="CS", course_code="CS499", course_name="PROJECT")
    save_limit("CS", "CS499", 40)
    scenario = build()
    body = {"course_key": "CS499", "course_code": "CS499", "max_per_section": 30, "sections": 1}
    assert _post(owner, scenario, **body, department="cs").status_code == 200
    assert section_homes(scenario.pk)["CS499", "S1"] == "CS"
    assert chairs_by_section(scenario.pk)["CS499", "S1"] == 30


def test_ds7d_any_other_timetable_answers_as_before(college, owner):
    scenario = build()
    answer = _post(owner, scenario, course_key=WRITING, sections=1, department="CS").json()
    assert "departments" not in answer
    assert not any("next_section_departments" in row for row in answer["budget"])
    assert not ScenarioSectionHome.objects.exists()
    report = owner.get(f"/ops/tw/scenarios/{scenario.pk}/departments/")
    assert report.json() == {"ok": True, "departments": None}


def test_ds7d2_the_limits_of_section_planning_are_each_departments(college, switched_on, owner):
    """With no programme on screen the page starts from the limit that the plan applies.
    Mutations: the lowest of all, whoever teaches the course; a department that does not
    teach it is asked too; a department without a limit of its own is left out."""

    def shown(side: str = "M") -> dict[str, tuple]:
        answer = owner.get("/ops/section-planning/courses/", {"section": side}).json()["courses"]
        return {
            c["course_code"]: (c["limit_scope"], c["programme_max"], c.get("department_limits"))
            for c in answer
        }

    assert shown() == {
        "GS112": ("by_department", 20, {"CS": 20, "IS": 25}),
        "CS112": ("by_department", 20, {"CS": 40, "IS": 20}),
        "IS201": ("lowest_declared", None, None),
    }
    before = shown("F")
    save_limit("CS", "GS112", None, sides="M")  # by the rule: 50
    save_limit("CS", "CS112", 20, sides="M")  # as IS
    save_limit("IS", "IS201", 30, sides="M")  # IS alone
    assert shown("F") == before
    assert shown() == {
        "GS112": ("by_department", 25, {"CS": 50, "IS": 25}),
        "CS112": ("lowest_declared", 20, None),
        "IS201": ("lowest_declared", 30, None),
    }
    switched_on.TIMETABLE_DEPARTMENT_SECTIONS = False
    assert shown()["GS112"] == ("lowest_declared", 25, None)


def test_ds7e_the_report_has_its_address(college, switched_on, owner):
    scenario = build()
    url = f"/ops/tw/scenarios/{scenario.pk}/departments/"
    with CaptureQueriesContext(connection) as few:
        report = owner.get(url).json()["departments"]
    assert report == json.loads(json.dumps(department_report(scenario)))
    assert len(few) < 40
    assert owner.get("/ops/tw/scenarios/999999/departments/").status_code == 404
    assert Client().get(url).status_code == 302
    refused = _client(ROLE_ADVISOR, "departments-advisor").get(url)
    assert (refused.status_code, refused.json()["error"]["code"]) == (403, "ROLE_REQUIRED")


def test_ds7f_every_programme_of_the_college_has_a_department(db):
    assert Programme.objects.filter(department__isnull=True).count() == 0


# ── DS8: Section Planning ────────────────────────────────────────────────

RULES = Sizes(max_local_4cr=25, max_local_other=40, max_external=50)


def _rows(plan) -> dict[str, dict]:
    """Each course's row without what only the page adds to it."""
    more = ("limit_source", "slots", "programs", "off_timetable", "no_course")
    rows = {row["course_key"]: {k: v for k, v in row.items() if k not in more} for row in plan}
    for row in rows.values():
        for its in row.get("departments", ()):
            its.pop("short", None)
    return rows


def _generated(section: str = "M") -> dict:
    return generate_workspace_scenario(
        1448, 1, ["CS", "IS"], section=section, scenario_name=f"DS8 {section}", run_autoplace=False
    )


@pytest.mark.parametrize("on", [True, False])
@pytest.mark.parametrize("side", ["M", "F"])
def test_ds8_the_page_plans_the_sections_that_generate_makes(college, switched_on, on, side):
    switched_on.TIMETABLE_DEPARTMENT_SECTIONS = on
    Student.objects.filter(program="IS").update(section=side)
    Student.objects.filter(program="CS").update(section=side)
    built = _rows(_generated(side)["section_plan"])
    page = plan_programmes(1448, 1, ["CS", "IS"], RULES, section=side)
    assert _rows(page["combined_plan"]) == built
    assert ("departments" in built[WRITING]) is on
    assert page["combined_summary"]["total_sections"] == sum(
        row["num_sections"] for row in built.values()
    )
    # Every programme with students: the same two, so the same rows.
    everybody = plan_all_programmes(1448, 1, RULES, section=side)
    assert _rows(everybody["plan"]) == built
    # A programme on its own is of one department.
    assert not any("departments" in row for one in page["programs"] for row in one["plan"])


def test_ds8b_a_student_with_no_programme_leaves_all_counted_together(college, switched_on):
    Student.objects.create(student_id=699, registration_no="699", program="", section="M")
    plan = plan_all_programmes(1448, 1, RULES, section="M")["plan"]
    assert len(plan) == 3 and not any("departments" in row for row in plan)


def test_ds8c_a_project_has_no_section_to_share(college, switched_on):
    """Generate makes no section of it, so its row stays as it is, and a student who does not
    take it is as regular on the page as there."""
    for program in ("CS", "IS"):
        ProgrammeRequirement.objects.create(
            program=program, course_code="GP491", course_name="GRADUATION PROJECT", programme_term=2
        )
    college[601000001].append("GP491")
    built = _rows(_generated()["section_plan"])
    page = _rows(plan_programmes(1448, 1, ["CS", "IS"], RULES, section="M")["combined_plan"])
    project = page.pop("GP491::GRADUATION_PROJECT")
    assert "departments" not in project and project["num_sections"] == 1
    assert page == built
    assert [its["regular"] for its in page[WRITING]["departments"]] == [41, 30]


def test_ds8d_a_students_own_term_is_the_one_generate_gives(college, switched_on):
    """An elective counts at the term of the slot it fills, which is not one term for all."""
    ProgrammeRequirement.objects.filter(course_code="GS112").update(programme_term=1)
    _slot("CS", "CS1", None)  # of term 7
    _slot("CS", "CS2", None)
    ProgrammeRequirement.objects.filter(course_code="CS2").update(programme_term=8)
    _slot("CS", "CS3", None)
    ProgrammeRequirement.objects.filter(course_code="CS3").update(programme_term=0)  # of none
    for number in (1, 2, 3):
        _publish("CS", f"CS{number}", f"CS48{number}")
    ids = [sid for sid in college if sid < 602000001]
    college[ids[0]] = ["GS112", "CS1", "CS112"]  # one of each term: the first met
    college[ids[1]] = ["CS1", "CS2", "GS112"]
    college[ids[2]] = ["CS2", "GS112"]
    college[ids[3]] = ["GS112", "XX999"]
    college[ids[4]] = ["XX999"]  # of no term at all
    college[ids[5]] = ["CS3", "GS112"]
    scenario = _generated()["scenario"]["id"]
    kept = dict(
        ScenarioStudentMap.objects.filter(scenario_id=scenario).values_list(
            "student_id", "primary_term"
        )
    )
    clear_aggregate_cache()
    demands = [build_planning_demand(1448, 1, program, section="M") for program in ("CS", "IS")]
    found = own_terms(
        {s.student_id: (s.program, s.courses) for d in demands for s in d.students},
        {sid: slots for d in demands for sid, slots in d.slot_of.items()},
    )
    assert [found.get(sid) for sid in ids[:6]] == [1, 7, 8, 1, None, 1]
    assert found == kept


def _departments(row: dict) -> list[tuple]:
    names = ("department", "sections", "max_per_section", "regular")
    return [tuple(its[name] for name in names) for its in row["departments"]]


def test_ds8f_an_elective_has_the_limit_of_each_departments_slot(college, switched_on):
    """The same course fills a slot of CS for 10 and one of IS for 15."""
    for program, slot, limit in (("CS", "CS1", 10), ("IS", "IS1", 15)):
        _slot(program, slot, limit)
        _publish(program, slot, "XX481")
    for sid in college:
        college[sid] = ["CS1"] if sid < 602000001 else ["IS1"]
    built = _rows(_generated()["section_plan"])
    page = plan_programmes(1448, 1, ["CS", "IS"], RULES, section="M")
    assert _rows(page["combined_plan"]) == built
    (row,) = built.values()
    # Three of CS are over: IS, with 30 for 2 x 15, has no seat for them.
    assert _departments(row) == [("CS", 5, 10, 43), ("IS", 2, 15, 30)]


def test_ds8i_each_side_is_counted_by_its_own_limits(college, switched_on):
    """Those of a course itself, and those of the slot that an elective fills."""
    for program, slot, men, women in (("CS", "CS1", 10, 14), ("IS", "IS1", 15, 12)):
        _slot(program, slot, men)
        _publish(program, slot, "XX481")
        save_limit(program, slot, women, sides="F")
        save_limit(program, "GS112", women + 10, sides="F")
    for sid in college:
        college[sid] = ["GS112", "CS1" if sid < 602000001 else "IS1"]
    limits = {}
    for side in "MF":
        Student.objects.update(section=side)
        clear_aggregate_cache()
        built = _rows(_generated(side)["section_plan"])
        page = plan_programmes(1448, 1, ["CS", "IS"], RULES, section=side)
        assert _rows(page["combined_plan"]) == built
        limits[side] = {
            row["course_code"]: {
                its["department"]: its["max_per_section"] for its in row["departments"]
            }
            for row in built.values()
        }
    assert limits == {
        "M": {"GS112": {"CS": 20, "IS": 25}, "XX481": {"CS": 10, "IS": 15}},
        "F": {"GS112": {"CS": 24, "IS": 22}, "XX481": {"CS": 14, "IS": 12}},
    }


def test_ds8g_a_limit_tried_on_the_page_holds_for_every_department(college, switched_on):
    rules = replace(RULES, course_overrides={"GS112": 30})
    (row,) = (
        row
        for row in plan_programmes(1448, 1, ["CS", "IS"], rules, section="M")["combined_plan"]
        if row["course_key"] == WRITING
    )
    assert _departments(row) == [("CS", 2, 30, 41), ("IS", 1, 30, 30)]
    assert row["limit_source"] == "draft"


def test_ds8h_a_department_is_named_by_its_programmes(college, switched_on):
    for rows in (Student.objects, ProgrammeRequirement.objects):
        rows.filter(program="IS").update(program="DS")
    page = plan_programmes(1448, 1, ["CS", "DS"], RULES, section="M")
    row = next(row for row in page["combined_plan"] if row["course_key"] == WRITING)
    assert [(its["department"], its["short"]) for its in row["departments"]] == [
        ("AIDS", "DS"),
        ("CS", "CS"),
    ]


def test_ds8e_the_excel_file_writes_each_departments_sections(college, switched_on, owner):
    ProgrammeRequirement.objects.create(
        program="CS", course_code="IS201", course_name="SYSTEMS", credit_hours=3, programme_term=4
    )
    college[601000001].append("IS201")  # one student of CS, who goes to the section of IS
    rows = {row["Course"]: row for row in _export_rows(owner, "M", program="CS,IS")}
    writing, own = rows["GS112"], rows["IS201"]
    assert (writing["Sections"], writing["Fill %"]) == (4, "81%")
    assert (writing["Max/Section"], own["Max/Section"]) == ("20-25", 40)
    assert writing["Limit from"] == "By department: CS 2 × 20, IS 2 × 25"
    assert own["Limit from"] == "By department: IS 1 × 40"
    switched_on.TIMETABLE_DEPARTMENT_SECTIONS = False
    clear_aggregate_cache()
    rows = {row["Course"]: row for row in _export_rows(owner, "M", program="CS,IS")}
    assert str(rows["GS112"]["Sections"]).startswith("=IF(")
    assert rows["GS112"]["Limit from"] == "Programme limit"
    assert rows["GS112"]["Max/Section"] == 20


def test_ds8f_the_roster_file_says_both_limits_too(college, switched_on, owner):
    for limit in ("20-25", 20):
        _response, book = _workbook(owner, "M", program="CS,IS")
        for sheet, header_row in (("Rosters", 2), ("Courses", 3)):
            rows = [r for r in _sheet_rows(book[sheet], header_row) if r["Course"] == "GS112"]
            assert {row["Max/Section"] for row in rows} == {limit}
        switched_on.TIMETABLE_DEPARTMENT_SECTIONS = False
        clear_aggregate_cache()
