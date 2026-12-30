"""The weeks planned group by group, inside Generate (``timetable_group_week_candidates``).

* GC1 — switched off nobody plans a week, and no score knows of it;
* GC2 — what the planner is told of a timetable: each rule comes from its own place;
* GC3 — a planned week given back moves the classes and nothing else;
* GC4 — which week the run goes on with, and what no week may do;
* GC5 — whole runs.

The planning itself: ``tests/test_group_week.py``.
"""

from __future__ import annotations

import copy
import itertools
from contextlib import nullcontext
from dataclasses import replace
from types import SimpleNamespace

import pytest
from django.test.utils import override_settings

from core.models import (
    DeliveryBoard,
    Department,
    InstructorTimeRule,
    ProgrammeRequirement,
    Room,
    ScenarioSectionBudget,
    ScenarioSectionCapacity,
    ScenarioSectionHome,
    SectionInstructor,
    SectionPlacement,
    Student,
    TermSection,
)
from core.services import section_teacher_assignment as sta
from core.services import timetable_candidate_eval as evaluation
from core.services import timetable_group_week_candidates as gwc
from core.services.timetable_assignment_models import SectionMeeting
from core.services.timetable_flags import is_group_week_active
from core.services.timetable_group_week import Plan, PlannedWeek
from core.services.timetable_instructor_availability import availability_for
from core.services.timetable_optimisation_policy import CLASS_APART_MINUTES, ranked_score
from core.services.timetable_optimizer_v2 import (
    build_course_rigidity_for_scenario,
    build_course_tier_map_for_scenario,
    build_locked_section_ids_for_scenario,
    build_section_instructor_map_for_scenario,
    build_section_states_for_scenario,
    build_student_profiles_for_scenario,
    persist_section_states_to_scenario,
)
from core.services.timetable_run_seed import seeded_timetable_run
from tests import one_teacher_support as ots
from tests.one_teacher_support import FLAG_ON
from tests.test_one_teacher_pipeline import _current_run, _full_run, _score_of_saved_board
from tests.tw_slot_verdict_support import demand

pytestmark = pytest.mark.django_db

SWITCHES = {
    **FLAG_ON,
    "TIMETABLE_SAME_TIME_TEACHERS": True,
    "TIMETABLE_DEPARTMENT_SECTIONS": True,
    "TIMETABLE_GROUP_WEEK": True,
}
ALL_ON = {name for name, value in SWITCHES.items() if value is True}
LECTURES = [
    {"label": f"L{number}", "start": start, "end": end}
    for number, (start, end) in enumerate(
        (("09:00", "10:15"), ("10:50", "12:05"), ("13:00", "14:15"), ("14:45", "16:00")), start=1
    )
]
LABS = [
    {"label": "Lab 1", "start": "09:00", "end": "10:40"},
    {"label": "Lab 2", "start": "13:00", "end": "14:40"},
    {"label": "Online 1", "start": "17:40", "end": "19:20", "online_only": True},
    {"label": "Online 2", "start": "19:30", "end": "21:10", "online_only": True},
]
NINE, TEN, ONE, THREE = ((slot["start"], slot["end"]) for slot in LECTURES)


@pytest.fixture
def on(settings):
    for name, value in SWITCHES.items():
        setattr(settings, name, value)
    settings.TIMETABLE_ONLINE_EVENING_WINDOWS = True
    settings.TIMETABLE_SECONDARY_RECOVERY_ENABLED = False
    settings.TIMETABLE_INSTRUCTOR_COMPACTION_TIME_BUDGET_SECONDS = 5
    return settings


@pytest.fixture
def college():
    """Men of CS and IS in one timetable. CS163: five sections, S1 and S2 of Dr Amal, S3 to
    S5 of nobody, so S3 and S5, which stand back to back, are one supposed teacher's. CS112:
    two lectures and a lab, locked in place. CS210: one class of a hundred minutes, not in a
    lab. GS300 is online, ENG101 the intensive course."""
    sc, board = ots.scenario("group week", programs=("CS", "IS"))
    sc.slot_config, sc.lab_slot_config = LECTURES, LABS
    sc.save()
    amal = ots.instructor("Dr Amal")
    keys = {}
    for code, name, credit, planned in (
        ("CS163", "DISCRETE", 3, 5),
        ("CS112", "PROGRAMMING", 4, 1),
        ("CS201", "SYSTEMS", 3, 1),
        ("CS210", "TALKS", 2, 1),
        ("GS300", "WRITING", 2, 1),
        ("ENG101", "ENGLISH", 8, 1),
    ):
        keys[code] = ots.requirement("CS", code, name, credit=credit)
        ots.budget(sc, keys[code], planned, credit=credit)
    ots.link("CS", "CS163", amal)
    ProgrammeRequirement.objects.filter(course_code="GS300").update(is_online=True)
    english = [(day, "09:00", "12:00") for day in ("SUN", "MON", "WED", "THU")]
    for code, label, meetings in (
        ("CS163", "S1", [("SUN", *NINE), ("TUE", *NINE)]),
        ("CS163", "S2", [("SUN", *TEN), ("TUE", *TEN)]),
        ("CS163", "S3", [("MON", *NINE), ("WED", *NINE)]),
        ("CS163", "S4", [("SUN", *NINE), ("TUE", *NINE)]),
        ("CS163", "S5", [("MON", *TEN), ("WED", *TEN)]),
        ("CS112", "S1", [("SUN", *ONE), ("TUE", *ONE), ("THU", "09:00", "10:40")]),
        ("CS201", "S1", [("MON", *ONE), ("WED", *ONE)]),
        ("CS210", "S1", [("THU", "13:00", "14:40")]),
        ("GS300", "S1", [("MON", "17:40", "19:20")]),
        ("ENG101", "S1", english),
    ):
        made = ots.section(sc, keys[code], label)
        ots.place(board, made, meetings, locked=code == "CS112", room="")
    for label, home in (("S1", "CS"), ("S2", "IS")):
        ScenarioSectionHome.objects.create(
            scenario=sc,
            course_key=keys["CS163"],
            section_label=label,
            department=Department.objects.get(code=home),
        )
    ScenarioSectionCapacity.objects.create(
        scenario=sc, course_key=keys["CS163"], section_label="S2", max_students=25
    )
    demand(sc, keys["CS163"], range(970_001, 970_061))
    demand(sc, keys["CS112"], range(970_001, 970_021))
    demand(sc, keys["CS201"], range(970_001, 970_011))
    demand(sc, keys["CS210"], range(970_011, 970_021))
    demand(sc, keys["GS300"], range(970_041, 970_061))
    demand(sc, keys["ENG101"], range(970_051, 970_061))
    for number in range(1, 61):
        program = "CS" if number <= 30 else "IS"
        Student.objects.create(
            student_id=970_000 + number,
            registration_no=str(970_000 + number),
            program=program,
            section="M",
        )
    return SimpleNamespace(sc=sc, board=board, amal=amal, keys=keys)


def _read(sc):
    """The timetable as Generate would hand it over, and everything the call needs."""
    availability = availability_for(sc.id)
    facts = {
        "student_profiles": build_student_profiles_for_scenario(sc.id),
        "course_rigidity": build_course_rigidity_for_scenario(sc.id),
        "section_instructor_ids": build_section_instructor_map_for_scenario(sc.id),
        "course_tiers": build_course_tier_map_for_scenario(sc.id),
        "locked_section_ids": build_locked_section_ids_for_scenario(sc.id),
        "availability": availability,
    }
    return build_section_states_for_scenario(sc.id), facts


def _timetable(sc, sections=None) -> gwc._Timetable:
    states, facts = _read(sc)
    return gwc._Timetable(
        sc.id,
        states if sections is None else sections,
        teachers=facts["section_instructor_ids"],
        holders=gwc.holders_in_force(),
        availability=facts["availability"],
        locked=facts["locked_section_ids"],
    )


def _problem(sc, **changed):
    """What the planner is told, and its sections by their short names."""
    _states, facts = _read(sc)
    with sta.board_holders_scope(sc.id):
        problem = _timetable(sc).problem({**facts["student_profiles"], **changed})
    return problem, {_short(section.key): section for section in problem.sections}


def _short(key: str) -> str:
    return f"{key.split('::')[0]}-{key.rsplit('_', 1)[1]}"


# ── GC1: switched off ────────────────────────────────────────────────────


def test_gc1_the_week_needs_every_switch_before_it(on) -> None:
    assert is_group_week_active()
    for name in ALL_ON - {"TIMETABLE_INSTRUCTOR_DAILY_CAP_ENABLED"}:
        with override_settings(**{name: False}):
            assert not is_group_week_active(), name


def test_gc1b_switched_off_nothing_is_asked_and_no_price_is_shown(
    on, college, monkeypatch, django_assert_num_queries
) -> None:
    on.TIMETABLE_GROUP_WEEK = False
    monkeypatch.setattr(gwc, "plan_weeks", lambda *_a, **_k: pytest.fail("a week was planned"))
    states, facts = _read(college.sc)
    with sta.board_holders_scope(college.sc.id):
        start = _judged(states, facts)
        candidates = [{"id": "compact_0", "strategy": "compact", "sections": states}]
        with django_assert_num_queries(0):
            assert gwc.add_group_weeks(college.sc.id, candidates, [start], **facts) is None
    assert start.quality_score["section_pairs"] == {"wanted": 4, "apart": 0}


def test_gc1c_a_timetable_of_one_department_is_built_as_before(on, college, monkeypatch) -> None:
    """No section has a department there: no week is planned, no price is charged."""
    monkeypatch.setattr(gwc, "plan_weeks", lambda *_a, **_k: pytest.fail("a week was planned"))
    ScenarioSectionHome.objects.all().delete()
    states, facts = _read(college.sc)
    with sta.board_holders_scope(college.sc.id):
        start = _judged(states, facts)
        candidates = [{"id": "compact_0", "strategy": "compact", "sections": states}]
        assert gwc.add_group_weeks(college.sc.id, candidates, [start], **facts) is None
    assert start.quality_score["section_pairs"] == {"wanted": 4, "apart": 0}
    assert ranked_score(start) == start.lexicographic_score


# ── GC2: what the planner is told ────────────────────────────────────────


def test_gc2_each_section_as_the_timetable_has_it(on, college) -> None:
    _all, told = _problem(college.sc)
    assert set(told) == {
        *(f"CS163-S{n}" for n in range(1, 6)),
        *("CS112-S1", "CS201-S1", "CS210-S1", "GS300-S1", "ENG101-S1"),
    }
    first, second = told["CS163-S1"], told["CS163-S2"]
    assert (first.home, second.home, told["CS163-S3"].home) == ("CS", "IS", "")
    # The section's own limit, and as many chairs for a section of a department; for the
    # others an equal part of the hundred students and a tenth more.
    assert [told[f"CS163-S{n}"].limit for n in (1, 2, 3)] == [40, 25, 40]
    assert [told[f"CS163-S{n}"].chairs for n in (1, 2, 3)] == [40, 25, 22]
    assert first.teachers == second.teachers == (college.amal.pk,)
    assert told["CS163-S3"].teachers == ()
    assert first.now == ((0, 540, 615), (2, 540, 615))
    # A hundred minutes of a course of four hours are a lab, of any other course they are not.
    assert {name: told[name].lab_lengths for name in told if told[name].lab_lengths} == {
        "CS112-S1": {100}
    }
    # Neither an online class nor English asks for one of the shared rooms.
    assert [told[name].chairs for name in ("GS300-S1", "ENG101-S1")] == [0, 0]
    assert [name for name, section in told.items() if section.online] == ["GS300-S1"]
    # Online stays online when its classes count for the waiting.
    on.TIMETABLE_ONLINE_GAP_EXCLUSION_ENABLED = False
    assert _problem(college.sc)[1]["GS300-S1"] == told["GS300-S1"]


def test_gc2b_the_weeks_a_section_may_have(on, college) -> None:
    """From the catalogue of its own kind; a locked one stays. An online section has the
    online class times and no other section has them."""
    _all, told = _problem(college.sc)
    assert told["CS112-S1"].weeks == ()
    weeks = told["CS163-S1"].weeks
    assert told["CS163-S1"].now in weeks
    assert len(set(weeks)) == len(weeks)
    assert {len(week) for week in weeks} == {2}
    assert {end - start for week in weeks for _day, start, end in week} == {75}
    assert {start for week in weeks for _day, start, _end in week} == {540, 650, 780, 885}
    evenings = {(day, start, start + 100) for day in range(5) for start in (1060, 1170)}
    assert {week[0] for week in told["GS300-S1"].weeks} == evenings
    # English has its two weeks, the morning and the afternoon.
    assert sorted(week[0] for week in told["ENG101-S1"].weeks) == [(0, 540, 720), (0, 780, 960)]
    assert told["ENG101-S1"].now in told["ENG101-S1"].weeks


def test_gc2c_a_blocked_time_is_in_no_week(on, college) -> None:
    college.sc.blocked_slots = [
        {"day": "SUN", "start": "09:00"},
        {"day": "MON", "start": "17:40"},
    ]
    college.sc.save()
    _all, told = _problem(college.sc)
    assert not any((0, 540, 615) in week for week in told["CS163-S1"].weeks)
    assert told["CS163-S1"].weeks
    assert (1, 1060, 1160) not in {week[0] for week in told["GS300-S1"].weeks}


def test_gc2d_without_online_windows_an_online_section_stays(on, college) -> None:
    on.TIMETABLE_ONLINE_EVENING_WINDOWS = False
    problem, told = _problem(college.sc)
    assert told["GS300-S1"].weeks == ()
    assert problem.online_starts == ()
    # With them, one whose class has another length than theirs.
    on.TIMETABLE_ONLINE_EVENING_WINDOWS = True
    SectionPlacement.objects.filter(term_section__course_code="GS300").update(end_time="18:55")
    _all, told = _problem(college.sc)
    assert told["GS300-S1"].now == ((1, 1060, 1135),)
    assert told["GS300-S1"].weeks == ()


def test_gc2d2_an_online_section_of_two_classes(on, college) -> None:
    """Two days, each in one of the two evening times. The start of an online class counts
    from the times one class may have, so it needs no section of one class."""
    evening = SectionPlacement.objects.get(term_section__course_code="GS300")
    ots.place(college.board, evening.term_section, [("WED", "19:30", "21:10")], room="")
    states, facts = _read(college.sc)
    alone = [state for state in states if state.course_code.startswith("GS300")]
    with sta.board_holders_scope(college.sc.id):
        problem = _timetable(college.sc, alone).problem(facts["student_profiles"])
    (section,) = problem.sections
    assert section.now == ((1, 1060, 1160), (3, 1170, 1270))
    assert section.now in section.weeks
    assert len(section.weeks) == 10 * 2 * 2
    assert problem.online_starts == ((1060,), (1170,))


@pytest.mark.parametrize("name", ["CS201-S1", "GS300-S1"])
def test_gc2d3_a_section_on_two_boards_stays_and_counts_once(on, college, name) -> None:
    other = DeliveryBoard.objects.create(
        scenario=college.sc, label="Term 4", nominal_term=4, program="IS"
    )
    rows = SectionPlacement.objects.filter(term_section__course_code=name[:5])
    week = [(row.day, row.start_time, row.end_time) for row in rows]
    ots.place(other, rows[0].term_section, week, room="")
    states, facts = _read(college.sc)
    with sta.board_holders_scope(college.sc.id):
        timetable = _timetable(college.sc, states)
        problem = timetable.problem(facts["student_profiles"])
        assert timetable.sections_with([section.now for section in problem.sections]) == states
    (told,) = [section for section in problem.sections if _short(section.key) == name]
    assert (len(told.now), told.weeks) == (len(week), ())


def test_gc2d4_english_on_two_boards_moves_on_both(on, college) -> None:
    """It is read from one of its boards, so it may have its other week, and is saved on all."""
    other = DeliveryBoard.objects.create(
        scenario=college.sc, label="Term 4", nominal_term=4, program="IS"
    )
    rows = SectionPlacement.objects.filter(term_section__course_code="ENG101")
    week = [(row.day, row.start_time, row.end_time) for row in rows]
    ots.place(other, rows[0].term_section, week, room="")
    states, facts = _read(college.sc)
    with sta.board_holders_scope(college.sc.id):
        timetable = _timetable(college.sc, states)
        problem = timetable.problem(facts["student_profiles"])
    names = [_short(section.key) for section in problem.sections]
    at = names.index("ENG101-S1")
    now = [section.now for section in problem.sections]
    (afternoon,) = set(problem.sections[at].weeks) - {now[at]}
    made = timetable.sections_with([*now[:at], afternoon, *now[at + 1 :]])
    persist_section_states_to_scenario(college.sc.id, {s.section_id: s for s in made})
    assert {
        board: {str(row.start_time)[:5] for row in rows.all() if row.board_id == board}
        for board in (college.board.pk, other.pk)
    } == {college.board.pk: {"13:00"}, other.pk: {"13:00"}}


def test_gc2e_a_teacher_with_hours_teaches_inside_them_only(on, college) -> None:
    on.TIMETABLE_INSTRUCTOR_AVAILABILITY = True
    InstructorTimeRule.objects.create(  # Sunday to Tuesday, 09:00 to 12:05
        instructor=college.amal,
        kind="available_only",
        day_mask=0b111,
        start_minute=540,
        end_minute=725,
    )
    _all, told = _problem(college.sc)
    hours = {(day, start) for week in told["CS163-S1"].weeks for day, start, _end in week}
    assert hours == set(itertools.product((0, 1, 2), (540, 650)))
    # Nobody has S3, so nobody's hours bind it.
    assert {day for week in told["CS163-S3"].weeks for day, *_ in week} == set(range(5))


def test_gc2e2_hours_in_two_parts_of_the_day(on, college) -> None:
    """They leave weeks that no catalogue has without them: Sunday morning and Wednesday
    afternoon. The teachers are those of Generate, chosen before a class has a time."""
    states, facts = _read(college.sc)
    on.TIMETABLE_INSTRUCTOR_AVAILABILITY = True
    for day_mask, start, end in ((0b1, 540, 725), (0b1000, 780, 960)):
        InstructorTimeRule.objects.create(
            instructor=college.amal,
            kind="available_only",
            day_mask=day_mask,
            start_minute=start,
            end_minute=end,
        )
    with sta.board_holders_scope(college.sc.id):
        problem = gwc._Timetable(
            college.sc.id,
            states,
            teachers=facts["section_instructor_ids"],
            holders=gwc.holders_in_force(),
            availability=availability_for(college.sc.id),
            locked=set(),
        ).problem(facts["student_profiles"])
    (first,) = [section for section in problem.sections if _short(section.key) == "CS163-S1"]
    assert first.teachers == (college.amal.pk,)
    possible = {
        ((0, morning, morning + 75), (3, afternoon, afternoon + 75))
        for morning, afternoon in itertools.product((540, 650), (780, 885))
    }
    assert first.weeks and set(first.weeks) <= possible


def test_gc2f_three_days_in_a_row_only_where_nothing_else_is_left(on, college) -> None:
    """The lab course is free to move here: three classes a week."""
    SectionPlacement.objects.update(is_locked=False)
    _all, told = _problem(college.sc)
    days = {tuple(day for day, *_ in week) for week in told["CS112-S1"].weeks}
    assert days
    assert not days & {(0, 1, 2), (1, 2, 3), (2, 3, 4)}
    college.sc.blocked_slots = [
        {"day": day, "start": slot["start"]} for day in ("WED", "THU") for slot in LECTURES + LABS
    ]
    college.sc.save()
    _all, told = _problem(college.sc)
    assert {tuple(day for day, *_ in week) for week in told["CS112-S1"].weeks} == {(0, 1, 2)}


def test_gc2g_who_may_not_meet_and_who_stands_together(on, college) -> None:
    """Dr Amal's two, and the two of the supposed teacher; S4 may meet all the others."""
    problem, _told = _problem(college.sc)
    names = [_short(section.key) for section in problem.sections]

    def named(pairs) -> set[tuple[str, str]]:
        return {(names[a], names[b]) for a, b in pairs}

    two = {("CS163-S1", "CS163-S2"), ("CS163-S3", "CS163-S5")}
    assert named(problem.never_together) == two
    assert named(problem.pairs) == two
    assert problem.follows((0, 540, 615), (0, 650, 725)) == 2
    # A teacher of two courses is in one place at a time, whatever the courses.
    ots.link("CS", "CS201", college.amal)
    problem, told = _problem(college.sc)
    assert told["CS201-S1"].teachers == (college.amal.pk,)
    hers = {("CS163-S1", "CS201-S1"), ("CS163-S2", "CS201-S1")}
    assert named(problem.never_together) == two | hers
    assert named(problem.pairs) == two
    # Whoever helps in a section is busy there too, and it is no pair of hers.
    SectionInstructor.objects.create(
        scenario=college.sc,
        course_key=college.keys["CS163"],
        section="S5",
        instructor=college.amal,
        role="lab",
        source="department",
    )
    problem, told = _problem(college.sc)
    assert told["CS163-S5"].teachers == ()
    helps = {("CS163-S1", "CS163-S5"), ("CS163-S2", "CS163-S5"), ("CS163-S5", "CS201-S1")}
    assert named(problem.never_together) == two | hers | helps
    assert named(problem.pairs) == two


def test_gc2g2_three_of_one_course_english_and_online(on, college) -> None:
    """Three sections of nobody: one supposed teacher, so no two of them at one time, and
    one pair: the third stands alone. Two of English may be at one time and are no pair;
    two online ones of one person are not at one time and are no pair either."""
    for code, label, meetings in (
        ("CS201", "S2", [("MON", *NINE), ("WED", *NINE)]),
        ("CS201", "S3", [("MON", *TEN), ("WED", *TEN)]),
        ("ENG101", "S2", [(day, "13:00", "16:00") for day in ("SUN", "MON", "WED", "THU")]),
        ("GS300", "S2", [("MON", "19:30", "21:10")]),
    ):
        made = ots.section(college.sc, college.keys[code], label)
        ots.place(college.board, made, meetings, room="")
    ScenarioSectionBudget.objects.filter(course_code="CS201").update(planned_sections=3)
    ScenarioSectionBudget.objects.filter(course_code__in=("ENG101", "GS300")).update(
        planned_sections=2
    )
    badr = ots.instructor("Dr Badr")
    ots.link("CS", "GS300", badr)
    problem, told = _problem(college.sc)
    assert told["GS300-S1"].teachers == told["GS300-S2"].teachers == (badr.pk,)
    names = [_short(section.key) for section in problem.sections]
    two = {("CS163-S1", "CS163-S2"), ("CS163-S3", "CS163-S5")}
    assert {(names[a], names[b]) for a, b in problem.never_together} == {
        *two,
        *itertools.combinations(("CS201-S1", "CS201-S2", "CS201-S3"), 2),
        ("GS300-S1", "GS300-S2"),
    }
    pairs = {(names[a], names[b]) for a, b in problem.pairs}
    assert pairs - two == {("CS201-S1", "CS201-S2")}
    # Somebody who has the two of English and another one is in one place at a time.
    ots.link("CS", "ENG101", badr)
    problem, told = _problem(college.sc)
    badrs = [name for name in names if told[name].teachers == (badr.pk,)]
    assert {"ENG101-S1", "ENG101-S2"} < set(badrs)
    apart = {(names[a], names[b]) for a, b in problem.never_together}
    assert set(itertools.combinations(badrs, 2)) <= apart


def test_gc2h_the_class_times_the_rooms_and_the_cap(on, college) -> None:
    problem, _told = _problem(college.sc)
    assert problem.starts == ((540,), (650,), (780,), (885,))
    assert problem.online_starts == ((1060,), (1170,))
    assert problem.daily_cap == 3
    assert problem.rooms is None  # the college has no rooms yet
    for code, kind, side, chairs, department in (
        ("H1", "lecture", "M", 40, "CS"),
        ("H2", "lecture", "M", 25, "IS,CYP"),
        ("L1", "lab", "M", 24, "CS,IS"),
        ("HF", "lecture", "F", 90, "CS"),
        ("HC", "lecture", "M", 90, "COE"),
    ):
        Room.objects.create(
            room_code=code, room_type=kind, section=side, capacity=chairs, department=department
        )
    on.TIMETABLE_INSTRUCTOR_DAILY_CAP_ENABLED = False
    problem, _told = _problem(college.sc)
    # Those of the boards' programmes, for men.
    assert problem.rooms == {"lecture": [25, 40], "lab": [24]}
    assert problem.daily_cap > 5 * len(LECTURES)


def test_gc2h2_two_starts_that_overlap_are_one_class_time(on, college) -> None:
    """The class times of a new timetable: 10:30 and 10:50, 14:30 and 14:45."""
    college.sc.slot_config = []
    college.sc.save()
    problem, _told = _problem(college.sc)
    assert problem.starts == ((540,), (630, 650), (780,), (870, 885), (960,))


def test_gc2i_who_is_planned_in_groups(on, college) -> None:
    """The regular students, and everybody who takes English. Nobody takes all six courses of
    the second term, so nobody is regular and all are planned; with three of them in that
    term the first ten are."""
    problem, _told = _problem(college.sc)
    assert len(problem.students) == 60
    assert all(student.regular and student.in_groups for student in problem.students)

    other_term = ("CS210", "GS300", "ENG101")
    ProgrammeRequirement.objects.filter(course_code__in=other_term).update(programme_term=4)
    problem, _told = _problem(college.sc)
    of = {student.key: student for student in problem.students}
    assert [key for key, student in of.items() if student.regular] == sorted(of)[:10]
    assert [key for key, student in of.items() if student.in_groups] == [
        *sorted(of)[:10],
        *sorted(of)[50:],  # English
    ]
    first, last = of["970001"], of["970060"]
    assert first.courses == tuple(college.keys[code] for code in ("CS112", "CS163", "CS201"))
    assert (first.programme, first.home) == ("CS", "CS")
    assert (last.programme, last.home) == ("IS", "IS")
    # A new timetable: its students are read before it has a section, and all of them pass
    # for regular then. The planner asks again, by the sections of the week it has.
    on.TIMETABLE_REGULAR_FIRST_SEATING = True
    states, facts = _read(college.sc)
    TermSection.objects.filter(scenario=college.sc).delete()
    early = build_student_profiles_for_scenario(college.sc.id)
    assert sum(profile.is_regular for profile in early.values()) == 30  # all of CS
    with sta.board_holders_scope(college.sc.id):
        again = _timetable(college.sc, states).problem(early)
    assert [student.key for student in again.students if student.regular] == sorted(of)[:10]


def test_gc2i2_a_student_of_nothing_here_is_no_student_of_it(on, college) -> None:
    _states, facts = _read(college.sc)
    profiles = facts["student_profiles"]
    problem, _told = _problem(
        college.sc, **{"970001": replace(profiles["970001"], recommended_courses=["X"])}
    )
    assert len(problem.students) == 59


# ── GC3: and back ────────────────────────────────────────────────────────


def test_gc3_only_the_class_times_change(on, college) -> None:
    states, _facts = _read(college.sc)
    before = copy.deepcopy(states)
    with sta.board_holders_scope(college.sc.id):
        timetable = _timetable(college.sc, states)
        problem = timetable.problem(_facts["student_profiles"])
        now = [section.now for section in problem.sections]
        assert timetable.sections_with(now) == states
        at = [_short(section.key) for section in problem.sections].index("CS163-S1")
        wanted = next(
            week for week in problem.sections[at].weeks if [d for d, *_ in week] == [1, 4]
        )
        made = timetable.sections_with([*now[:at], wanted, *now[at + 1 :]])
    assert states == before
    assert [a == b for a, b in zip(made, states, strict=True)] == [
        index != at for index in range(len(states))
    ]
    moved = made[at]
    assert [(m.day, m.start_min, m.end_min) for m in moved.meetings] == list(wanted)
    (pattern,) = [
        pattern
        for pattern in timetable.catalog[moved.pattern_family]
        if gwc._week_of(pattern.meetings) == wanted
    ]
    assert moved.pattern_id == pattern.pattern_id != states[at].pattern_id
    assert (
        replace(moved, meetings=states[at].meetings, pattern_id=states[at].pattern_id)
        == (states[at])
    )


def test_gc3b_every_week_has_the_name_the_other_searches_know(on, college) -> None:
    """English has names of its own; an evening of an online section is in no catalogue."""
    states, facts = _read(college.sc)
    names = [_short(state.section_id) for state in states]
    weeks = [gwc._week_of(state.meetings) for state in states]
    online, english = names.index("GS300-S1"), names.index("ENG101-S1")
    weeks[online] = ((3, 1170, 1270),)
    weeks[english] = tuple((day, 780, 960) for day in (0, 1, 3, 4))
    with sta.board_holders_scope(college.sc.id):
        timetable = _timetable(college.sc, states)
        timetable.problem(facts["student_profiles"])
        made = timetable.sections_with(weeks)
    assert [(m.day, m.start_min, m.end_min) for m in made[online].meetings] == [(3, 1170, 1270)]
    assert made[online].pattern_id not in ("", states[online].pattern_id)
    assert states[english].pattern_id == "ENG_INTENSIVE_V1_AM"
    assert made[english].pattern_id == "ENG_INTENSIVE_V1_PM"


# ── GC4: the choice ──────────────────────────────────────────────────────


def _judged(sections, facts, name: str = "compact_0"):
    return evaluation.evaluate_generated_timetable_candidate(
        candidate_id=name,
        generated_sections=sections,
        student_profiles=facts["student_profiles"],
        course_rigidity=facts["course_rigidity"],
        section_instructor_ids=facts["section_instructor_ids"],
        course_tiers=facts["course_tiers"],
    )


def _week(price: int, weeks, forbidden=(0, 0, 0)) -> PlannedWeek:
    return PlannedWeek(
        weeks=tuple(weeks),
        price=price,
        no_seat=0,
        forbidden=forbidden,
        waiting_regular=0,
        waiting_others=0,
        teachers_on_every_day=0,
    )


def _with_planned(college, monkeypatch, *planned, never_free=(), forbidden_before=(0, 0, 0)):
    """``add_group_weeks`` on the saved timetable when the planner's weeks are ``planned``:
    (price, {section: its week}, and how much in it may not be). CS201 stands at the time of
    the locked CS112 before, so ten students miss it. Returns what came of it, the
    candidates and the first rank."""
    row = SectionPlacement.objects.filter(term_section__course_code="CS201")
    for before, after in (("MON", "SUN"), ("WED", "TUE")):
        row.filter(day=before).update(day=after)
    states, facts = _read(college.sc)
    now = [gwc._week_of(state.meetings) for state in states]
    names = [_short(state.section_id) for state in states]

    def plan(problem, _rng, *, starts, stop):
        assert starts == gwc.STARTS
        assert [_short(section.key) for section in problem.sections] == names
        weeks = [
            _week(
                price,
                [moved.get(name, week) for name, week in zip(names, now, strict=True)],
                *forbidden,
            )
            for price, moved, *forbidden in planned
        ]
        return Plan(tuple(weeks), tuple(never_free), 7, forbidden_before)

    monkeypatch.setattr(gwc, "plan_weeks", plan)
    candidates = [
        {"id": "compact_3", "strategy": "compact", "sections": states},
        {"id": "morning_4", "strategy": "morning", "sections": copy.deepcopy(states)},
    ]
    with sta.board_holders_scope(college.sc.id):
        first = evaluation.rank_evaluated_candidates(
            [_judged(c["sections"], facts, c["id"]) for c in candidates]
        )
        made = gwc.add_group_weeks(college.sc.id, candidates, first, **facts)
    return made, candidates, first


MONDAY = {"CS201-S1": ((1, 780, 855), (3, 780, 855))}
#: Free as well, and an hour of waiting more for its ten students.
LATE = {"CS201-S1": ((1, 885, 960), (3, 885, 960))}


@pytest.mark.parametrize("prices", [(5, 9), (9, 5)])
def test_gc4_of_the_better_weeks_the_one_with_the_lowest_price_goes_on(
    on, college, monkeypatch, prices
) -> None:
    made, candidates, first = _with_planned(
        college, monkeypatch, (prices[0], MONDAY), (prices[1], LATE)
    )
    assert first[0].candidate_id == "compact_3"
    # They carry the strategy whose placements they move, and the next free numbers.
    assert [c["id"] for c in candidates] == ["compact_3", "morning_4", "compact_5", "compact_6"]
    assert {c["strategy"] for c in candidates[2:]} == {"compact"}
    assert (made.kept, made.groups, made.weeks) == (True, 7, 2)
    assert made.ranked[0].candidate_id == ("compact_5" if prices[0] < prices[1] else "compact_6")
    # Every candidate is still there, once, and the ranking is as it was behind the first.
    assert sorted(r.candidate_id for r in made.ranked) == sorted(c["id"] for c in candidates)
    behind = [r for r in made.ranked[1:]]
    assert behind == evaluation.rank_evaluated_candidates(behind)
    assert made.ranked[0].lexicographic_score < first[0].lexicographic_score


def test_gc4b_a_week_no_better_than_the_strategies_is_not_kept(on, college, monkeypatch) -> None:
    """The same week again: the ranking is a tie, and the strategies' own goes on."""
    made, candidates, first = _with_planned(college, monkeypatch, (1, {}))
    assert (made.kept, made.weeks, len(candidates)) == (False, 1, 3)
    assert made.ranked[0] is first[0]


def test_gc4c_a_week_that_breaks_a_rule_is_left_out(on, college, monkeypatch, caplog) -> None:
    """Dr Amal in two places, though everybody has a seat. The other week stays."""
    twice = {**MONDAY, "CS163-S1": ((0, 650, 725), (2, 650, 725))}
    made, candidates, _first = _with_planned(college, monkeypatch, (1, twice), (2, LATE))
    assert [c["id"] for c in candidates] == ["compact_3", "morning_4", "compact_5"]
    assert (made.kept, made.weeks) == (True, 1)
    assert made.ranked[0].candidate_id == "compact_5"
    assert "breaks more rules" in caplog.text


@pytest.mark.parametrize("more", [(3, 0, 0), (0, 3, 0), (0, 0, 3), (3, 2, 2)])
def test_gc4c2_the_planner_counts_what_the_site_does_not(on, college, monkeypatch, more) -> None:
    """A helper in two places, a class without a room: as much of it as before is no reason
    to leave a week out. More of one kind is, however much less there is of the others."""
    made, candidates, _first = _with_planned(
        college, monkeypatch, (1, MONDAY, more), (2, LATE, (2, 2, 2)), forbidden_before=(2, 2, 2)
    )
    assert [c["id"] for c in candidates] == ["compact_3", "morning_4", "compact_5"]
    assert (made.kept, made.weeks) == (True, 1)
    assert {_short(s.section_id): gwc._week_of(s.meetings) for s in candidates[2]["sections"]}[
        "CS201-S1"
    ] == LATE["CS201-S1"]


def test_gc4d_the_rules_no_week_may_break_more(on, college) -> None:
    states, facts = _read(college.sc)
    teachers = facts["section_instructor_ids"]
    amal = frozenset({college.amal.pk})
    by_name = {_short(state.section_id): state for state in states}

    def broken(availability=facts["availability"], people=teachers, **weeks) -> tuple[int, ...]:
        moved = [
            replace(state, meetings=[SectionMeeting(*meeting) for meeting in weeks[name]])
            if (name := _short(state.section_id).replace("-", "_")) in weeks
            else state
            for state in states
        ]
        with sta.board_holders_scope(college.sc.id):
            return gwc._broken_rules(moved, people, availability)

    assert broken() == (0, 0, 0, 0)
    first = gwc._week_of(by_name["CS163-S1"].meetings)
    # In two places twice a week, and so two sections of one course that may not meet.
    assert broken(CS163_S2=first) == (2, 0, 0, 1)
    # S3 and S5 are one supposed teacher's: no person is in two places.
    assert broken(CS163_S5=gwc._week_of(by_name["CS163-S3"].meetings)) == (0, 0, 0, 1)
    more = {**teachers, by_name["CS112-S1"].section_id: amal, by_name["CS201-S1"].section_id: amal}
    # Four classes on Sunday and on Tuesday: one over the cap on each.
    assert broken(people=more, CS201_S1=((0, 885, 960), (2, 885, 960))) == (0, 2, 0, 0)
    on.TIMETABLE_INSTRUCTOR_AVAILABILITY = True
    InstructorTimeRule.objects.create(
        instructor=college.amal, kind="unavailable", day_mask=1, start_minute=0, end_minute=1440
    )
    # Not on Sunday, where both sections have a class. An online class is not bound.
    monday = by_name["GS300-S1"].section_id
    InstructorTimeRule.objects.create(
        instructor=college.amal, kind="unavailable", day_mask=2, start_minute=0, end_minute=1440
    )
    hours = availability_for(college.sc.id)
    assert broken(hours) == broken(hours, {**teachers, monday: amal}) == (0, 0, 2, 0)


@pytest.mark.parametrize("why", ["nothing finished", "no candidate", "nobody holds a section"])
def test_gc4e_without_a_week_the_run_goes_on_as_it_was(on, college, monkeypatch, why) -> None:
    states, facts = _read(college.sc)
    monkeypatch.setattr(gwc, "plan_weeks", lambda *_a, **_k: Plan((), (), 7))
    candidates = [{"id": "compact_0", "sections": states}]
    scope = nullcontext() if why.startswith("nobody") else sta.board_holders_scope(college.sc.id)
    with scope:
        ranked = [] if why == "no candidate" else [_judged(states, facts)]
        assert gwc.add_group_weeks(college.sc.id, candidates, ranked, **facts) is None
    assert len(candidates) == 1


def test_gc4f_the_planning_stops_at_its_ceiling_and_says_so(on, college) -> None:
    from core.services.timetable_work_budget import capture_search_stops, repeatability_report

    problem, _told = _problem(college.sc)
    asked = []
    with capture_search_stops() as stops:
        plan = gwc._plan(problem, lambda: asked.append(1))
    assert len(plan.starts) == gwc.STARTS
    assert asked
    assert [(stop["stage"], stop["reason"]) for stop in stops] == [("group_week", "completed")]
    on.TIMETABLE_GROUP_WEEK_CEILING_SECONDS = 0
    with capture_search_stops() as stops:
        assert gwc._plan(problem, None).starts == ()
    assert repeatability_report(stops)["ceilings_hit"] == ["group_week"]


def test_gc4f1_a_run_can_be_cancelled_while_a_week_is_planned(on, college) -> None:
    class CancelledError(Exception):
        pass

    def checkpoint() -> None:
        raise CancelledError

    states, facts = _read(college.sc)
    candidates = [{"id": "compact_0", "sections": states}]
    with sta.board_holders_scope(college.sc.id):
        ranked = [_judged(states, facts)]
        with pytest.raises(CancelledError):
            gwc.add_group_weeks(college.sc.id, candidates, ranked, **facts, checkpoint=checkpoint)
    assert len(candidates) == 1


def test_gc4f2_the_seed_of_the_run_decides_what_is_tried(on, college) -> None:
    problem, _told = _problem(college.sc)

    def planned(seed: int | None) -> list:
        with seeded_timetable_run(seed) if seed is not None else nullcontext():
            return [start.weeks for start in gwc._plan(problem, None).starts]

    assert planned(5) == planned(5) != planned(6)
    assert planned(None) == planned(None)


def test_gc4g_who_can_have_no_free_day_is_named_while_it_is_true(on, college, monkeypatch) -> None:
    """Named when the finished week has the teacher on five days with the same sections."""
    other = ots.instructor("Dr Badr")
    made, _candidates, _first = _with_planned(
        college, monkeypatch, (1, MONDAY), never_free=(college.amal.pk, other.pk, ("x", 1))
    )
    _states, facts = _read(college.sc)
    teachers = facts["section_instructor_ids"]

    def named(days, people=teachers) -> list[str]:
        schedule = {"instructor_schedule": {"working_days_by_instructor": days}}
        return made.report(schedule, people)["no_free_day"]

    amal = str(college.amal.pk)
    assert named({amal: 5}) == ["Dr Amal"]
    assert named({amal: 4}) == []
    first = next(iter(teachers))
    assert named({amal: 5}, {key: who for key, who in teachers.items() if key != first}) == []
    assert made.report(None, None) == {"groups": 7, "weeks": 1, "kept": True, "no_free_day": []}


@pytest.mark.parametrize("tiered", [True, False])
def test_gc4h_the_ranking_charges_what_the_distances_cost(on, college, tiered) -> None:
    """S1 and S2 of Dr Amal two days apart: the price is read from the score's own place. The
    older score has it in its waiting already, so nothing is charged for it again."""
    states, facts = _read(college.sc)
    if not tiered:
        facts["course_tiers"] = None
    with sta.board_holders_scope(college.sc.id):
        near = _judged(states, facts)
        apart = [
            replace(state, meetings=[SectionMeeting(4, 650, 725), SectionMeeting(1, 780, 855)])
            if _short(state.section_id) == "CS163-S2"
            else state
            for state in states
        ]
        far = _judged(apart, facts)
    for judged in (near, far):
        score, band = judged.lexicographic_score, judged.quality_score["section_pairs"]
        assert band.get("price") == (score[7] if tiered else None)
        charged = CLASS_APART_MINUTES * band["apart"] + band.get("price", 0)
        assert ranked_score(judged)[4] == score[4] + charged
    assert far.quality_score["section_pairs"]["apart"] == 2
    price = 7 if tiered else 4
    assert far.lexicographic_score[price] > near.lexicographic_score[price]


# ── GC5: whole runs ──────────────────────────────────────────────────────


def _saved(sc) -> dict[str, tuple]:
    out: dict[str, list] = {}
    for row in SectionPlacement.objects.filter(board__scenario=sc).select_related("term_section"):
        name = f"{row.term_section.course_code}-{row.term_section.section}"
        out.setdefault(name, []).append((row.day, str(row.start_time)[:5]))
    return {name: tuple(sorted(rows)) for name, rows in out.items()}


@pytest.fixture
def searches(monkeypatch) -> list[str]:
    """The searches a run called, in order."""
    from core.services import (
        timetable_cpsat_polisher,
        timetable_local_search_chains,
        timetable_local_search_v2,
        timetable_optimizer_v2,
    )

    seen: list[str] = []
    for module, function, name in (
        (timetable_optimizer_v2, "_survey_english_bundle_plans", "english"),
        (timetable_local_search_v2, "diagnostic_driven_local_search", "local"),
        (timetable_local_search_chains, "chain_local_search", "chain"),
        (timetable_cpsat_polisher, "polish_scenario_with_cpsat", "polish"),
    ):
        real = getattr(module, function)

        def called(*args, _real=real, _name=name, **options):
            seen.append(_name)
            return _real(*args, **options)

        monkeypatch.setattr(module, function, called)
    return seen


def test_gc5_generate_goes_on_with_the_planned_week(on, college, monkeypatch, searches) -> None:
    """It places all, says what it did and saves what it scored. The two long searches and
    the English tries are left out; the local search is not."""
    result = _full_run(college.sc, run_chain=True, run_cpsat=True, cpsat_limit=5)
    assert result["safety_blocked"] is False
    told = result["group_week"]
    assert (told["kept"], told["weeks"], told["no_free_day"]) == (True, gwc.STARTS, [])
    assert told["groups"] > 0
    assert searches == ["local"]
    assert len(_saved(college.sc)) == 10
    with sta.board_holders_scope(college.sc.id):
        assert result["final_score"] == _score_of_saved_board(college.sc)
    # Optimise works on the week as it is and plans none.
    monkeypatch.setattr(gwc, "plan_weeks", lambda *_a, **_k: pytest.fail("a week was planned"))
    again = _current_run(college.sc)
    assert again["safety_blocked"] is False
    assert "group_week" not in again


@pytest.mark.parametrize("english", ["first", "other"])
def test_gc5b_when_another_week_is_better_the_run_is_as_before(
    on, college, monkeypatch, searches, english
) -> None:
    """The planner gives the strategies' week back: a tie, so theirs goes on, with every
    search, and once more with English in the other half of the day, for which nothing is
    planned again. The result says that a week was tried, whichever of the two is kept."""
    asked = []
    monkeypatch.setattr(
        "core.services.timetable_v2_runner._finished_is_better", lambda *_a: english == "other"
    )

    def same(problem, _rng, **_options):
        asked.append(problem)
        return Plan((_week(1, [section.now for section in problem.sections]),), (), 7)

    monkeypatch.setattr(gwc, "plan_weeks", same)
    result = _full_run(college.sc, run_chain=True, run_cpsat=True, cpsat_limit=5)
    assert result["safety_blocked"] is False
    assert result["group_week"] == {"groups": 7, "weeks": 1, "kept": False, "no_free_day": []}
    assert searches == ["english", "local", "chain", "polish"] * 2
    assert (result["english_bundle_choice"]["kept"] == "first") == (english == "first")
    assert len(asked) == 1


def test_gc5c_the_same_seed_gives_the_same_timetable(on, college) -> None:
    runs = []
    for seed in (5, 5, 6):
        with seeded_timetable_run(seed):
            result = _full_run(college.sc)
        runs.append((_saved(college.sc), result["group_week"], result["final_score"]))
    assert runs[0] == runs[1]
    assert runs[0][0] != runs[2][0]


def test_gc5d_a_teacher_without_a_free_day_is_named_in_the_result(on, college) -> None:
    """Five sections of one class each, and hours that hold one a day."""
    late = [ots.requirement("CS", f"CS30{number}", "LATE", credit=1) for number in range(5)]
    badr = ots.instructor("Dr Badr")
    for number, (key, day) in enumerate(zip(late, ots.DAYS, strict=True)):
        ots.budget(college.sc, key, 1, credit=1)
        ots.link("CS", f"CS30{number}", badr)
        ots.place(college.board, ots.section(college.sc, key, "S1"), [(day, *THREE)], room="")
        demand(college.sc, key, range(970_001, 970_011))
    on.TIMETABLE_INSTRUCTOR_AVAILABILITY = True
    InstructorTimeRule.objects.create(  # every day, 14:45 to 16:00
        instructor=badr, kind="available_only", day_mask=0b11111, start_minute=885, end_minute=960
    )
    result = _full_run(college.sc)
    assert result["safety_blocked"] is False
    assert result["group_week"]["no_free_day"] == ["Dr Badr"]
