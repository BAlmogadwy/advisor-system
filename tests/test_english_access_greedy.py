"""English access in the greedy placer (``docs/ENGLISH-ACCESS-DOR.md`` E.21-E.24).

Owner order 2026-11-29: "Fix the engine so ENG102 never clashes like this; ENG101
should be the same as ENG102." Production scenario 63: both ENG102 sections PM
13:00-16:00, STAT103 S2 at 14:45-16:00 inside the English window, 27 ENG102
students lost ENG102. ``auto_place_board`` now

- seeds an ``EnglishAccessLedger`` from the database at the start of each call
  (``timetable_english_access_db``): the placements on every board of the
  scenario, each planned section not placed yet projected as N seats, the demand
  of ``load_scenario_course_demands``;
- places every section of every English-policy course first;
- balances an English course's AM and PM seats (``TIMETABLE_ENGLISH_BUNDLE_BALANCE``);
- adds ``english_access_guard_rank(delta)`` to an option's first score element: a
  RANK below the day-run guard, never a filter;
- reports the greedy's V and B under ``result["english_access"]``.

Every behavioural test runs for ENG101 and for ENG102 with the same numbers. V is
checked against the phase-1 measure on the persisted board
(``english_access_report`` over ``build_section_states_for_scenario``), never
against the ledger alone. With ``TIMETABLE_ENGLISH_ACCESS_RULE`` off the boards
are those of 5a642c6: ``PINNED_DIGESTS`` were recorded on that commit by
``test_record_flag_off_digests``.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
from pathlib import Path

import pytest

from core.models import (
    DeliveryBoard,
    Instructor,
    ProgrammeRequirement,
    Room,
    ScenarioSectionBudget,
    ScenarioStudentCourseRequest,
    SectionInstructor,
    SectionPlacement,
    TermSection,
    TermSectionMeeting,
)
from core.services.course_identity import planner_course_key
from core.services.instructor_availability import KIND_AVAILABLE_ONLY
from tests import one_teacher_support as ots
from tests._instructor_availability_fixture import AVAILABILITY_FLAGS, rule
from tests._labs_by_place import labs_by_place

pytestmark = pytest.mark.django_db

ENGLISH_CODES = ("ENG101", "ENG102")
ENGLISH_DAYS = ("SUN", "MON", "WED", "THU")
RECORD_ENV = "ENGLISH_ACCESS_GREEDY_DIGEST_RECORD"
PM = [(day, "13:00", "16:00") for day in ENGLISH_DAYS]
AM = [(day, "09:00", "12:00") for day in ENGLISH_DAYS]


@pytest.fixture
def av_on(settings):
    """Production's engine flags plus the teaching-time rules (the incident's)."""
    for name, value in AVAILABILITY_FLAGS.items():
        setattr(settings, name, value)
    return settings


# ── builders ─────────────────────────────────────────────────────────────


def _course(sc, code, name, *, planned, seats, demand, credit, term=2, program="AI"):
    ProgrammeRequirement.objects.create(
        program=program,
        course_code=code,
        course_name=name,
        programme_term=term,
        credit_hours=credit,
    )
    key = planner_course_key(code, name)
    ScenarioSectionBudget.objects.create(
        scenario=sc,
        course_key=key,
        course_code=code,
        course_name=name,
        department="AI",
        credit_hours=credit,
        planned_sections=planned,
        max_per_section=seats,
        total_demand=demand,
        programme_term=term,
    )
    return key


def _request(sc, student_id, key):
    code, _sep, name = key.partition("::")
    return ScenarioStudentCourseRequest(
        scenario=sc, student_id=student_id, course_key=key, course_code=code, course_name=name
    )


def _incident(
    code: str,
    *,
    shared: int = 77,
    english_rule: bool = True,
    stat_planned: int = 2,
    stat_credit: int = 3,
    english_term: int = 2,
):
    """Scenario 63's shape: ``code`` 2 x 50 seats for 100 students, PM only (its
    two teachers may teach only 13:00-16:00); STAT103 2 x 50 seats for 100
    students, one teacher; ``shared`` students need both. ``english_term=1``
    puts English on a Term 1 board placed before STAT103's Term 2 board."""
    sc, board = ots.scenario(f"english access {code}")
    english_board = board
    if english_term != 2:
        DeliveryBoard.objects.filter(pk=board.pk).update(display_order=2)
        english_board = DeliveryBoard.objects.create(
            scenario=sc,
            label=f"Term {english_term}",
            nominal_term=english_term,
            program="AI",
            display_order=1,
        )
    english = _course(
        sc, code, "ENGLISH", planned=2, seats=50, demand=100, credit=4, term=english_term
    )
    stat = _course(
        sc,
        "STAT103",
        "STATISTICS",
        planned=stat_planned,
        seats=50,
        demand=100,
        credit=stat_credit,
    )
    e1, e2, s = ots.instructor("Dr E1"), ots.instructor("Dr E2"), ots.instructor("Dr Stat")
    ots.link("AI", code, e1)
    ots.link("AI", code, e2, role="co")
    ots.link("AI", "STAT103", s)
    if english_rule:
        for person in (e1, e2):
            rule(person, KIND_AVAILABLE_ONLY, start="13:00", end="16:00")
    rows = []
    sid = 7_000_000
    for index in range(100):
        sid += 1
        rows.append(_request(sc, sid, english))
        if index < shared:
            rows.append(_request(sc, sid, stat))
    for _ in range(100 - shared):
        sid += 1
        rows.append(_request(sc, sid, stat))
    ScenarioStudentCourseRequest.objects.bulk_create(rows)
    return sc, board, english, stat, english_board


def _place_english_pm(sc, board, english):
    for label in ("S1", "S2"):
        ots.place(board, ots.section(sc, english, label), PM, room="")


# (code, name, planned, seats, credit, programme term)
_CORPUS_COURSES = (
    (None, "ENGLISH", 3, 50, 4, 2),
    ("STAT103", "STATISTICS", 2, 50, 3, 2),
    ("CS101", "INTRO", 2, 40, 3, 2),
    ("MATH101", "CALCULUS", 2, 45, 4, 2),
    ("AI101", "AI BASICS", 1, 40, 3, 2),
    ("CS201", "DATA STRUCTURES", 2, 40, 3, 4),
    ("PHYS101", "PHYSICS", 1, 40, 4, 4),
    ("DS201", "DATA SCIENCE", 2, 40, 3, 4),
)


def _english_corpus(seed: int, code: str = "ENG102"):
    """Two boards, an English course with 3 sections on the first, seven co-courses
    over both, 140 students with seeded demand, teachers for three courses and a
    small room estate."""
    rng = random.Random(seed)
    sc = ots.scenario(f"english corpus {seed}")[0]
    DeliveryBoard.objects.filter(scenario=sc).update(display_order=1)
    DeliveryBoard.objects.create(
        scenario=sc, label="Term 4", nominal_term=4, program="AI", display_order=2
    )
    for index in range(5):
        Room.objects.create(
            room_code=f"EA-L{index + 1}",
            capacity=40 + 5 * index,
            room_type="lecture",
            department="AI",
        )
    Room.objects.create(room_code="EA-LAB1", capacity=40, room_type="lab", department="AI")
    keys = {}
    wanted: dict[str, list[int]] = {}
    for course_code, name, _planned, _seats, _credit, _term in _CORPUS_COURSES:
        keys[name] = planner_course_key(course_code or code, name)
        wanted[name] = []
    for student in range(140):
        sid = 8_000_000 + seed * 1000 + student
        for _course_code, name, _planned, _seats, _credit, _term in _CORPUS_COURSES:
            if rng.random() < (0.7 if name == "ENGLISH" else 0.35):
                wanted[name].append(sid)
    for course_code, name, planned, seats, credit, term in _CORPUS_COURSES:
        _course(
            sc,
            course_code or code,
            name,
            planned=planned,
            seats=seats,
            demand=len(wanted[name]),
            credit=credit,
            term=term,
        )
    ScenarioStudentCourseRequest.objects.bulk_create(
        [_request(sc, sid, keys[name]) for name, sids in wanted.items() for sid in sids]
    )
    for name, course_code in (("STAT", "STAT103"), ("Math", "MATH101"), ("Cs", "CS101")):
        ots.link("AI", course_code, ots.instructor(f"Dr {name}"))
    english_teachers = [ots.instructor(f"Dr English {n}") for n in (1, 2, 3)]
    for index, person in enumerate(english_teachers):
        ots.link("AI", code, person, role="co" if index else "primary")
    return sc


# ── reading the board ────────────────────────────────────────────────────


def _meetings(sc, key, label) -> list[tuple[str, str, str]]:
    return sorted(
        SectionPlacement.objects.filter(
            board__scenario=sc, term_section__course_key=key, term_section__section=label
        ).values_list("day", "start_time", "end_time")
    )


def _inside_english_pm(meetings) -> bool:
    """Independent of the code under test: a meeting on an English day that
    overlaps 13:00-16:00 (HH:MM strings compare as times)."""
    return any(
        day in ENGLISH_DAYS and start < "16:00" and end > "13:00" for day, start, end in meetings
    )


def _bundle(meetings) -> str:
    starts = {start for _day, start, _end in meetings}
    assert {day for day, _s, _e in meetings} == set(ENGLISH_DAYS), meetings
    assert len(starts) == 1, meetings
    return {"09:00": "AM", "13:00": "PM"}[starts.pop()]


def _measured(sc) -> dict:
    """The phase-1 measure on the persisted board: V and B of every board."""
    from core.services.timetable_demand import load_scenario_course_demands
    from core.services.timetable_english_access import english_access_report
    from core.services.timetable_optimizer_v2 import build_section_states_for_scenario

    return english_access_report(
        build_section_states_for_scenario(sc.id), load_scenario_course_demands(sc.id)
    )


def _board_result(result: dict, label: str = "Term 2") -> dict:
    return result["boards"][label]


def _place(sc, strategy="compact", seed=None, **kwargs) -> dict:
    from core.services.timetable_autoplace import auto_place_scenario
    from core.services.timetable_run_seed import seeded_timetable_run

    with seeded_timetable_run(seed):
        return auto_place_scenario(sc.id, strategy=strategy, **kwargs)


# ── E.22: English first ──────────────────────────────────────────────────


def _order_board(codes_and_students):
    """One board: each English course of ``codes_and_students`` (2 sections) with
    its student count, MATH101 (4 credits, 100 students) and CS101 (3 credits, 60
    students), 2 sections each, no shared student. Without the rule the round
    robin opens with MATH101 S1 (4 credits, most students)."""
    sc, board = ots.scenario("english first")
    keys = {}
    sid = 6_000_000
    rows = []
    for code, name, students, credit in [
        *[(code, "ENGLISH", n, 4) for code, n in codes_and_students],
        ("MATH101", "CALCULUS", 100, 4),
        ("CS101", "INTRO", 60, 3),
    ]:
        keys[code] = _course(sc, code, name, planned=2, seats=60, demand=students, credit=credit)
        for _ in range(students):
            sid += 1
            rows.append(_request(sc, sid, keys[code]))
    ScenarioStudentCourseRequest.objects.bulk_create(rows)
    return sc, board, keys


def _order(result) -> list[tuple[str, str]]:
    return [
        (p["course_key"].split("::")[0], p["section"]) for p in _board_result(result)["placements"]
    ]


@pytest.mark.parametrize("code", ENGLISH_CODES)
def test_english_sections_are_placed_before_every_other_section(av_on, code) -> None:
    """The round robin is unchanged after the English phase. Mutation: drop the
    English phase (``placement_phases = (round_robin,)``) and MATH101 S1 leads."""
    sc, _board, _keys = _order_board([(code, 30)])

    order = _order(_place(sc))

    assert order == [
        (code, "S1"),
        (code, "S2"),
        ("MATH101", "S1"),
        ("CS101", "S1"),
        ("MATH101", "S2"),
        ("CS101", "S2"),
    ]


@pytest.mark.parametrize("code", ENGLISH_CODES)
def test_without_the_rule_the_round_robin_is_kept(av_on, code) -> None:
    av_on.TIMETABLE_ENGLISH_ACCESS_RULE = False
    sc, _board, _keys = _order_board([(code, 30)])

    order = _order(_place(sc))

    assert order == [
        ("MATH101", "S1"),
        (code, "S1"),
        ("CS101", "S1"),
        ("MATH101", "S2"),
        (code, "S2"),
        ("CS101", "S2"),
    ]


@pytest.mark.parametrize("larger", ENGLISH_CODES)
def test_the_english_course_with_more_students_goes_first(av_on, larger) -> None:
    """Both English courses: every section of the one with more students, then
    the other's (by students, then section index), the label never decides.
    Mutation: sort the English phase by section index first."""
    smaller = next(code for code in ENGLISH_CODES if code != larger)
    sc, _board, _keys = _order_board([(smaller, 40), (larger, 70)])

    order = _order(_place(sc))

    assert order[:4] == [(larger, "S1"), (larger, "S2"), (smaller, "S1"), (smaller, "S2")]


# ── E.23: bundle balance ─────────────────────────────────────────────────


def _english_only(code: str):
    sc, board = ots.scenario(f"english only {code}")
    key = _course(sc, code, "ENGLISH", planned=2, seats=50, demand=60, credit=4)
    ScenarioStudentCourseRequest.objects.bulk_create(
        [_request(sc, 5_000_000 + n, key) for n in range(60)]
    )
    return sc, board, key


@pytest.mark.parametrize("code", ENGLISH_CODES)
@pytest.mark.parametrize("strategy", ["compact", "morning", "balanced"])
def test_two_english_sections_split_am_and_pm_on_an_empty_board(av_on, code, strategy) -> None:
    """Mutation: zero the balance term (raw_score[1] back to 0) and both sections
    share one bundle."""
    sc, _board, key = _english_only(code)

    _place(sc, strategy)

    assert sorted(_bundle(_meetings(sc, key, label)) for label in ("S1", "S2")) == ["AM", "PM"]


@pytest.mark.parametrize("code", ENGLISH_CODES)
@pytest.mark.parametrize("strategy", ["compact", "morning", "balanced"])
def test_without_the_balance_both_sections_share_the_morning_bundle(av_on, code, strategy) -> None:
    av_on.TIMETABLE_ENGLISH_BUNDLE_BALANCE = False
    sc, _board, key = _english_only(code)

    _place(sc, strategy)

    assert [_bundle(_meetings(sc, key, label)) for label in ("S1", "S2")] == ["AM", "AM"]


@pytest.mark.parametrize("code", ENGLISH_CODES)
@pytest.mark.parametrize("locked", [False, True], ids=["pre-placed", "locked"])
@pytest.mark.parametrize("strategy", ["compact", "morning"])
def test_an_english_section_already_in_am_sends_the_next_one_to_pm(
    av_on, code, locked, strategy
) -> None:
    """English S1 is already on the board in AM (pre-placed, or locked with the
    locks enforced): the balance counts its seats, so S2 takes PM. Mutation: seed
    the balance without the English seats already on the boards and S2 joins S1
    in AM (the AM/PM tie goes to the morning)."""
    av_on.TIMETABLE_ENFORCE_LOCKS = locked
    sc, board, key = _english_only(code)
    ots.place(board, ots.section(sc, key, "S1"), AM, room="", locked=locked)

    result = _place(sc, strategy)

    assert _bundle(_meetings(sc, key, "S1")) == "AM"
    assert _bundle(_meetings(sc, key, "S2")) == "PM"
    assert [p["section"] for p in _board_result(result)["placements"]] == ["S2"]


# ── E.24: the guard, on the incident ─────────────────────────────────────


@pytest.mark.parametrize("code", ENGLISH_CODES)
@pytest.mark.parametrize("strategy", ["compact", "balanced"])
def test_the_incident_keeps_stat103_out_of_the_english_window(av_on, code, strategy) -> None:
    """English forced PM by its teachers' rules; STAT103 2 x 50 with one teacher;
    77 shared students. Both STAT103 sections leave SUN/MON/WED/THU 13:00-16:00,
    V = 0 on the persisted board, and no instructor clash is added. Mutation:
    zero the guard (``english_rank = 0``) and S2 lands at 14:45 with V = 27."""
    from core.services.timetable_instructor_backstop import scenario_instructor_clash_report

    sc, _board, english, stat, _eb = _incident(code)

    result = _place(sc, strategy)

    assert [_bundle(_meetings(sc, english, label)) for label in ("S1", "S2")] == ["PM", "PM"]
    for label in ("S1", "S2"):
        assert _meetings(sc, stat, label), label
        assert not _inside_english_pm(_meetings(sc, stat, label)), (
            label,
            _meetings(sc, stat, label),
        )
    measured = _measured(sc)
    assert measured["violations"] == 0
    assert measured["blocked_students"] == 0
    assert _board_result(result)["english_access"] == {
        "violations": 0,
        "blocked_students": 0,
        "violations_at_start": 0,
        "projected_sections": 0,
        "placed_violations": 0,
        "placed_blocked_students": 0,
        "unplaced_sections": 0,
    }
    clashes = scenario_instructor_clash_report(sc.id)
    assert clashes["checked"] is True
    assert clashes["count"] == 0


@pytest.mark.parametrize("code", ENGLISH_CODES)
@pytest.mark.parametrize("strategy", ["compact", "balanced"])
def test_without_the_rule_the_incident_comes_back(av_on, code, strategy) -> None:
    """The control: the same board without the rule is scenario 63 (S2 at 14:45
    beside S1 at 16:00, V = 27), and the result carries no English key."""
    av_on.TIMETABLE_ENGLISH_ACCESS_RULE = False
    sc, _board, _english, stat, _eb = _incident(code)

    result = _place(sc, strategy)

    assert {start for _d, start, _e in _meetings(sc, stat, "S2")} == {"14:45"}
    assert {start for _d, start, _e in _meetings(sc, stat, "S1")} == {"16:00"}
    assert _measured(sc)["violations"] == 27
    assert "english_access" not in _board_result(result)


def _english_after_a_pm_co_course(code: str):
    """STAT103 2 x 50 seats on Term 1 (placed first), its one teacher may teach
    only 13:00-16:00, so both its sections sit in PM; ``code`` 2 x 50 seats on
    Term 2 (no teacher rule) for 100 students, 77 of whom need STAT103."""
    sc, board = ots.scenario(f"english after {code}")
    DeliveryBoard.objects.filter(pk=board.pk).update(display_order=2)
    DeliveryBoard.objects.create(
        scenario=sc, label="Term 1", nominal_term=1, program="AI", display_order=1
    )
    english = _course(sc, code, "ENGLISH", planned=2, seats=50, demand=100, credit=4, term=2)
    stat = _course(sc, "STAT103", "STATISTICS", planned=2, seats=50, demand=100, credit=3, term=1)
    teacher = ots.instructor("Dr Stat")
    ots.link("AI", "STAT103", teacher)
    rule(teacher, KIND_AVAILABLE_ONLY, start="13:00", end="16:00")
    rows, sid = [], 7_100_000
    for index in range(100):
        sid += 1
        rows.append(_request(sc, sid, english))
        if index < 77:
            rows.append(_request(sc, sid, stat))
    for _ in range(23):
        sid += 1
        rows.append(_request(sc, sid, stat))
    ScenarioStudentCourseRequest.objects.bulk_create(rows)
    return sc, english, stat


@pytest.mark.parametrize("code", ENGLISH_CODES)
@pytest.mark.parametrize("strategy", ["compact", "morning", "balanced"])
def test_english_placed_after_a_pm_co_course_takes_the_morning(av_on, code, strategy) -> None:
    """The guard prices an English section's own options against the co-courses
    already placed: with STAT103 in PM on an earlier board, both English sections
    take AM (V = 0), the balance notwithstanding. Mutation: no English rank for a
    meeting-policy course, and the balance sends S2 to PM (V > 0)."""
    sc, english, stat = _english_after_a_pm_co_course(code)

    result = _place(sc, strategy)

    for label in ("S1", "S2"):
        assert _inside_english_pm(_meetings(sc, stat, label)), _meetings(sc, stat, label)
    assert [_bundle(_meetings(sc, english, label)) for label in ("S1", "S2")] == ["AM", "AM"]
    assert _measured(sc)["violations"] == 0
    assert _board_result(result)["english_access"]["violations"] == 0


def _block_the_mornings(sc) -> None:
    """Blocked cells (``{day, start}``): every morning lecture start, so a section
    the English window does not push away takes 13:00 (the cheapest slot left)."""
    sc.blocked_slots = [
        {"day": day, "start": start} for day in ots.DAYS for start in ("09:00", "10:30", "10:50")
    ]
    sc.save(update_fields=["blocked_slots"])


@pytest.mark.parametrize("code", ENGLISH_CODES)
def test_an_earlier_board_s_english_is_seen_by_the_next_board(av_on, code) -> None:
    """English on Term 1 (placed first), STAT103 on Term 2 with every morning
    blocked: nothing on Term 2 itself pulls STAT103 away from 13:00, only the
    ledger, seeded from the database where Term 1's English already is. Both
    sections end at 16:00 or later on English days, V = 0. Mutations: seed only
    the placements of the board's own courses, or zero the guard: STAT103 takes
    the English window."""
    sc, _board, english, stat, _eb = _incident(code, english_term=1)
    _block_the_mornings(sc)

    result = _place(sc)

    assert [_bundle(_meetings(sc, english, label)) for label in ("S1", "S2")] == ["PM", "PM"]
    for label in ("S1", "S2"):
        assert _meetings(sc, stat, label), label
        assert not _inside_english_pm(_meetings(sc, stat, label)), _meetings(sc, stat, label)
    assert _measured(sc)["violations"] == 0
    # Term 1 ends with English placed and STAT103 still projected (2 sections).
    assert _board_result(result, "Term 1")["english_access"] == {
        "violations": 0,
        "blocked_students": 0,
        "violations_at_start": 0,
        "projected_sections": 2,
        "placed_violations": 0,
        "placed_blocked_students": 0,
        "unplaced_sections": 0,
    }
    assert _board_result(result, "Term 2")["english_access"]["violations"] == 0


@pytest.mark.parametrize("code", ENGLISH_CODES)
def test_without_the_rule_the_next_board_takes_the_english_window(av_on, code) -> None:
    """The control: the same two boards without the rule put STAT103 in the window."""
    av_on.TIMETABLE_ENGLISH_ACCESS_RULE = False
    sc, _board, _english, stat, _eb = _incident(code, english_term=1)
    _block_the_mornings(sc)

    _place(sc)

    assert _inside_english_pm(_meetings(sc, stat, "S1") + _meetings(sc, stat, "S2"))
    assert _measured(sc)["violations"] > 0


# ── E.24: a rank, never a filter ─────────────────────────────────────────

_NOT_PM_STARTS = ("09:00", "10:30", "10:50", "16:00")


def _block_every_non_pm_lecture_cell(sc) -> None:
    """Blocked cells (``{day, start}``): every lecture start outside
    SUN/MON/WED/THU 13:00-16:00, TUE whole. English PM is untouched."""
    cells = [{"day": day, "start": start} for day in ots.DAYS for start in _NOT_PM_STARTS]
    cells += [{"day": "TUE", "start": start} for start in ("13:00", "14:30", "14:45")]
    sc.blocked_slots = cells
    sc.save(update_fields=["blocked_slots"])


@pytest.mark.parametrize("code", ENGLISH_CODES)
def test_the_guard_never_leaves_a_section_unplaced(av_on, code) -> None:
    """S1 is already at MON/WED 16:00-17:15; every STAT103 cell outside the English
    window is blocked. S2 is still placed (in the window) and the residual is
    reported: V = 27, B = 0. Mutation: skip an option with a positive English
    rank (a filter) and S2 stays unplaced."""
    sc, board, english, stat, _eb = _incident(code)
    ots.place(
        board, ots.section(sc, stat, "S1"), [("MON", "16:00", "17:15"), ("WED", "16:00", "17:15")]
    )
    _block_every_non_pm_lecture_cell(sc)

    result = _place(sc)

    assert _inside_english_pm(_meetings(sc, stat, "S2"))
    assert _board_result(result)["unplaced_count"] == 0
    assert _measured(sc)["violations"] == 27
    assert _board_result(result)["english_access"] == {
        "violations": 27,
        "blocked_students": 0,
        "violations_at_start": 0,
        "projected_sections": 0,
        "placed_violations": 27,
        "placed_blocked_students": 0,
        "unplaced_sections": 0,
    }


@pytest.mark.parametrize("code", ENGLISH_CODES)
def test_reinstatement_puts_a_missing_stat103_section_outside_the_english_window(
    av_on, code
) -> None:
    """The required-section guarantee's retry is the same greedy: English PM and
    STAT103 S1 at MON/WED 16:00 are on the board, S2 is missing. Mutation: zero
    the guard and S2 lands at MON/WED 14:45 (V = 27)."""
    from core.services.timetable_required_sections import reinstate_missing_required_sections

    sc, board, english, stat, _eb = _incident(code)
    _place_english_pm(sc, board, english)
    ots.place(
        board, ots.section(sc, stat, "S1"), [("MON", "16:00", "17:15"), ("WED", "16:00", "17:15")]
    )

    outcome = reinstate_missing_required_sections(sc.id)

    assert outcome["after_missing"] == []
    assert _meetings(sc, stat, "S2")
    assert not _inside_english_pm(_meetings(sc, stat, "S2"))
    assert _measured(sc)["violations"] == 0


@pytest.mark.parametrize("code", ENGLISH_CODES)
def test_without_the_rule_reinstatement_takes_the_english_window(av_on, code) -> None:
    from core.services.timetable_required_sections import reinstate_missing_required_sections

    av_on.TIMETABLE_ENGLISH_ACCESS_RULE = False
    sc, board, english, stat, _eb = _incident(code)
    _place_english_pm(sc, board, english)
    ots.place(
        board, ots.section(sc, stat, "S1"), [("MON", "16:00", "17:15"), ("WED", "16:00", "17:15")]
    )

    reinstate_missing_required_sections(sc.id)

    assert _meetings(sc, stat, "S2") == [("MON", "14:45", "16:00"), ("WED", "14:45", "16:00")]
    assert _measured(sc)["violations"] == 27


# ── E.24: where the rank sits ────────────────────────────────────────────


def test_the_rank_sits_below_every_guard_and_above_every_later_term() -> None:
    from core.services.section_teacher_assignment import GUARD_RANK
    from core.services.timetable_autoplace import AVAILABILITY_GUARD_RANK, DAY_RUN_GUARD_RANK
    from core.services.timetable_english_access import english_access_guard_rank

    assert english_access_guard_rank(0) == 0
    assert english_access_guard_rank(1) == 1000
    largest = english_access_guard_rank(10**9)
    assert largest == 999_000 < DAY_RUN_GUARD_RANK < GUARD_RANK < AVAILABILITY_GUARD_RANK
    assert largest + english_access_guard_rank(10**9) < 2 * DAY_RUN_GUARD_RANK


def _keep_only(monkeypatch, course_code: str, *predicates) -> None:
    """``course_code``'s generated options become the first option meeting each
    predicate, in the generator's own order (the meeting dicts are real ones)."""
    from core.services import timetable_autoplace as autoplace

    original = autoplace.generate_course_meeting_options

    def patched(display_code, *args, **kwargs):
        options = original(display_code, *args, **kwargs)
        if display_code != course_code:
            return options
        chosen = [next(o for o in options if predicate(o)) for predicate in predicates]
        return [o for o in options if any(o is c for c in chosen)]

    monkeypatch.setattr(autoplace, "generate_course_meeting_options", patched)


def _days(option) -> set[str]:
    return {m["day"] for m in option}


def _cells(option) -> list[tuple[str, str, str]]:
    return [(m["day"], m["start"], m["end"]) for m in option]


@pytest.mark.parametrize("code", ENGLISH_CODES)
def test_a_day_run_option_never_beats_an_english_costly_one(av_on, monkeypatch, code) -> None:
    """A 4-credit STAT103 section may sit on MON+TUE+WED mornings (a day run,
    10**6, clear of English) or on SUN+TUE+THU afternoons (English-costly, < 10**6).
    The English-costly option wins and its cost is reported. Mutation: an
    English rank of 10**6 per unit and the day run wins."""
    sc, _board, _english, stat, _eb = _incident(code, stat_planned=1, stat_credit=4)
    _keep_only(
        monkeypatch,
        "STAT103",
        lambda o: _days(o) == {"MON", "TUE", "WED"} and all(m["end"] <= "12:30" for m in o),
        lambda o: _days(o) == {"SUN", "TUE", "THU"} and _inside_english_pm(_cells(o)),
    )

    result = _place(sc)

    placed = _meetings(sc, stat, "S1")
    assert {day for day, _s, _e in placed} == {"SUN", "TUE", "THU"}
    assert _inside_english_pm(placed)
    v = _measured(sc)["violations"]
    assert v > 0
    assert _board_result(result)["english_access"]["violations"] == v


@pytest.mark.parametrize("code", ENGLISH_CODES)
def test_a_v_costly_option_never_wins_on_the_same_day_preference(av_on, monkeypatch, code) -> None:
    """STAT103 S1 sits at MON/WED 16:00 (clear of English PM); 51 shared students,
    so S2 inside the window costs V = 1 (one shared student finds no seat). S2 may
    sit at MON/WED 13:00 (S1's days, V + 1) or at TUE/THU 09:00 (other days: the
    different-day term adds 1000 a day of S1, V + 0). The rank sits in score[0], so
    the V-free option wins (design E.24: the guard outranks the different-day
    1000 and adjacency 5000 terms). Mutation: the rank in score[1], beside the
    different-day term, and MON/WED 13:00 wins (2000 > 1000)."""
    sc, board, _english, stat, _eb = _incident(code, shared=51)
    ots.place(
        board, ots.section(sc, stat, "S1"), [("MON", "16:00", "17:15"), ("WED", "16:00", "17:15")]
    )
    _keep_only(
        monkeypatch,
        "STAT103",
        lambda o: _cells(o) == [("MON", "13:00", "14:15"), ("WED", "13:00", "14:15")],
        lambda o: _cells(o) == [("TUE", "09:00", "10:15"), ("THU", "09:00", "10:15")],
    )

    result = _place(sc)

    assert _meetings(sc, stat, "S2") == [("THU", "09:00", "10:15"), ("TUE", "09:00", "10:15")]
    assert _measured(sc)["violations"] == 0
    assert _board_result(result)["english_access"]["violations"] == 0


@pytest.mark.parametrize("code", ENGLISH_CODES)
def test_a_fixed_teacher_s_forbidden_option_never_beats_an_english_costly_one(av_on, code) -> None:
    """STAT103 S1's pinned teacher may teach only 13:00-16:00: every legal option
    is English-costly, every option clear of English is forbidden (10**12 a
    meeting). A legal one is chosen; V and B are reported (V = T + S = 77 + 50,
    B = 77: one 50-seat section in PM blocks every shared student). Mutation: an
    English rank of 10**12 per unit and a forbidden option wins."""
    sc, _board, _english, stat, _eb = _incident(code, stat_planned=1)
    from core.services import section_teacher_assignment as sta

    person = Instructor.objects.get(full_name="Dr Stat")
    SectionInstructor.objects.create(
        scenario=sc,
        course_key=stat,
        section="S1",
        instructor=person,
        role=sta.ROLE_PRIMARY,
        source=sta.SOURCE_DEPARTMENT,
    )
    rule(person, KIND_AVAILABLE_ONLY, start="13:00", end="16:00")

    result = _place(sc)

    placed = _meetings(sc, stat, "S1")
    assert placed and _inside_english_pm(placed)
    assert _board_result(result)["instructor_availability"]["ranked_last"] == []
    measured = _measured(sc)
    assert (measured["violations"], measured["blocked_students"]) == (127, 77)
    assert _board_result(result)["english_access"]["violations"] == 127
    assert _board_result(result)["english_access"]["blocked_students"] == 77


# ── PR3 warm start ───────────────────────────────────────────────────────


@pytest.mark.parametrize("code", ENGLISH_CODES)
def test_a_baseline_is_not_retained_at_a_higher_english_cost(av_on, code) -> None:
    """The winner re-placement passes the saved board as a warm-start baseline:
    STAT103 S2's baseline at 14:45 (English-costly) is not kept when the best
    option costs nothing. Mutation: drop the English condition of the retention
    and S2 is kept at 14:45 (V = 27)."""
    av_on.TIMETABLE_PR3_WARM_START_ENABLED = True
    av_on.TIMETABLE_PR3_DECISION_TRACE_ENABLED = True
    sc, _board, _english, stat, _eb = _incident(code)
    baseline = {
        f"{stat}|S1": {"day": "SUN", "start_time": "16:00", "end_time": "17:15"},
        f"{stat}|S2": {"day": "SUN", "start_time": "14:45", "end_time": "16:00"},
    }

    _place(sc, baseline_placements=baseline)

    assert {start for _d, start, _e in _meetings(sc, stat, "S1")} == {"16:00"}
    assert not _inside_english_pm(_meetings(sc, stat, "S2"))
    assert _measured(sc)["violations"] == 0


@pytest.mark.parametrize("code", ENGLISH_CODES)
def test_a_baseline_at_no_higher_english_cost_is_still_retained(av_on, code) -> None:
    av_on.TIMETABLE_PR3_WARM_START_ENABLED = True
    av_on.TIMETABLE_PR3_DECISION_TRACE_ENABLED = True
    sc, _board, _english, stat, _eb = _incident(code)
    baseline = {f"{stat}|S2": {"day": "SUN", "start_time": "09:00", "end_time": "10:15"}}

    _place(sc, baseline_placements=baseline)

    assert _meetings(sc, stat, "S2") == [("SUN", "09:00", "10:15"), ("TUE", "09:00", "10:15")]


#: Lecture cells inside the English PM window, as a baseline's first meeting.
_WINDOW_FIRST_CELLS = [
    (day, start, end)
    for day in ("SUN", "MON", "WED")
    for start, end in (("13:00", "14:15"), ("14:30", "15:45"), ("14:45", "16:00"))
]


@pytest.mark.parametrize("code", ENGLISH_CODES)
def test_a_baseline_tied_with_an_english_costly_best_is_still_retained(av_on, code) -> None:
    """Every option STAT103 S2 has is in the English window (the rank-not-filter
    geometry), so the best one costs English access too. A baseline at another
    window cell costs exactly as much (rank <= the best's) and is kept. Mutation:
    refuse a baseline at any positive English rank (not only above the best's) and
    S2 goes back to the greedy's own pick."""
    av_on.TIMETABLE_PR3_WARM_START_ENABLED = True
    av_on.TIMETABLE_PR3_DECISION_TRACE_ENABLED = True
    sc, board, _english, stat, _eb = _incident(code)
    ots.place(
        board, ots.section(sc, stat, "S1"), [("MON", "16:00", "17:15"), ("WED", "16:00", "17:15")]
    )
    _block_every_non_pm_lecture_cell(sc)
    _place(sc)
    own_pick = _meetings(sc, stat, "S2")
    v_own = _measured(sc)["violations"]
    assert own_pick and _inside_english_pm(own_pick) and v_own > 0
    ots.unplace(TermSection.objects.get(scenario=sc, course_key=stat, section="S2"))
    day, start, end = next(cell for cell in _WINDOW_FIRST_CELLS if cell not in own_pick)
    baseline = {f"{stat}|S2": {"day": day, "start_time": start, "end_time": end}}

    _place(sc, baseline_placements=baseline)

    kept = _meetings(sc, stat, "S2")
    assert (day, start, end) in kept and kept != own_pick
    assert _measured(sc)["violations"] == v_own


# ── the DB seed ──────────────────────────────────────────────────────────


@pytest.mark.parametrize("code", ENGLISH_CODES)
def test_the_seed_reads_every_board_and_projects_the_unplaced_sections(av_on, code) -> None:
    """English PM on Term 1, STAT103 S1 at MON/WED 14:45 on Term 2, S2 planned:
    projected as 50 N seats, V = 27 (B = 0). With S2 also in PM every shared
    student is blocked: V = T + S = 77 + 77, B = 77. Mutations: the default 40
    seats instead of max_per_section (V 37), no projection (STAT103 is S1 alone:
    V 127), this board only (V 0)."""
    from core.services.timetable_english_access_db import seed_greedy_english_access

    sc, board, english, stat, english_board = _incident(code, english_term=1)
    _place_english_pm(sc, english_board, english)
    ots.place(
        board, ots.section(sc, stat, "S1"), [("MON", "14:45", "16:00"), ("WED", "14:45", "16:00")]
    )

    seeded = seed_greedy_english_access(sc.id, course_keys=[stat])

    assert seeded is not None
    # Placed alone, STAT103 is its PM S1: V = T + S = 77 + 50, B = 77.
    assert seeded.report() == {
        "violations": 27,
        "blocked_students": 0,
        "violations_at_start": 27,
        "projected_sections": 1,
        "placed_violations": 127,
        "placed_blocked_students": 77,
        "unplaced_sections": 0,
    }
    ots.place(
        board, ots.section(sc, stat, "S2"), [("SUN", "13:00", "14:15"), ("TUE", "13:00", "14:15")]
    )
    full = seed_greedy_english_access(sc.id, course_keys=[stat])
    measured = _measured(sc)
    assert full.report()["violations"] == measured["violations"] == 154
    assert full.report()["blocked_students"] == measured["blocked_students"] == 77


@pytest.mark.parametrize("code", ENGLISH_CODES)
def test_a_label_another_board_holds_is_read_again(av_on, code) -> None:
    """STAT103 S1 already sits on Term 1 at SUN/TUE 14:45 (in the English
    window). Term 2's greedy places STAT103 as S1 and S2: its S1 is that same
    section (``get_or_create``), widened, so the ledger is seeded again after it
    and ends on the measure of the board. Mutation: no re-seed and the ledger
    counts three STAT103 sections (it reads V = 0 where the board has 27)."""
    sc, board, english, stat, english_board = _incident(code, english_term=1)
    other = english_board
    ots.place(
        other, ots.section(sc, stat, "S1"), [("SUN", "14:45", "16:00"), ("TUE", "14:45", "16:00")]
    )

    result = _place(sc)

    assert len(_meetings(sc, stat, "S1")) == 4  # two copies of one section
    report = _board_result(result)["english_access"]
    assert report["projected_sections"] == 0
    assert report["violations"] == _measured(sc)["violations"] == 27


@pytest.mark.parametrize("code", ENGLISH_CODES)
def test_a_re_seed_keeps_the_v_the_call_started_from(av_on, monkeypatch, code) -> None:
    """STAT103 S2 already sits on Term 1 at SUN/TUE 16:00 (clear of English PM);
    on Term 2 S1 takes TUE/THU 09:00 (free) and S2, the same section widened,
    takes MON/WED 13:00 (its only option left), inside the window: the ledger is
    seeded again after it. Term 2 began at V = 0 and ends at the measure, 27.
    Mutation: the re-seed keeps its own V (27) as ``violations_at_start``."""
    sc, _board, english, stat, english_board = _incident(code, english_term=1)
    ots.place(
        english_board,
        ots.section(sc, stat, "S2"),
        [("SUN", "16:00", "17:15"), ("TUE", "16:00", "17:15")],
    )
    _keep_only(
        monkeypatch,
        "STAT103",
        lambda o: _cells(o) == [("MON", "13:00", "14:15"), ("WED", "13:00", "14:15")],
        lambda o: _cells(o) == [("TUE", "09:00", "10:15"), ("THU", "09:00", "10:15")],
    )

    result = _place(sc)

    assert _meetings(sc, stat, "S1") == [("THU", "09:00", "10:15"), ("TUE", "09:00", "10:15")]
    assert len(_meetings(sc, stat, "S2")) == 4  # two copies of one section
    report = _board_result(result)["english_access"]
    assert report["violations_at_start"] == 0
    assert report["violations"] == report["placed_violations"] == _measured(sc)["violations"] == 27


@pytest.mark.parametrize("code", ENGLISH_CODES)
def test_the_seed_reads_every_meeting_of_every_board_copy(av_on, code) -> None:
    """STAT103 S1 has a copy on each board: MON/SUN 16:00 (clear of English PM) on
    Term 1, TUE/WED 13:00 on Term 2. Only its third and fourth meetings (in the
    seed's day order) touch the PM window, and the section is the union of its
    copies, as in the measure: it holds PM, so with S2 projected V = 27 (B = 0)
    and on the placed section alone V = 127, B = 77, the measure. Mutation: keep
    only a section's first two meetings and S1 reads as clear (V = 0)."""
    from core.services.timetable_english_access_db import seed_greedy_english_access

    sc, board, english, stat, english_board = _incident(code, english_term=1)
    _place_english_pm(sc, english_board, english)
    s1 = ots.section(sc, stat, "S1")
    ots.place(english_board, s1, [("MON", "16:00", "17:15"), ("SUN", "16:00", "17:15")])
    ots.place(board, s1, [("TUE", "13:00", "14:15"), ("WED", "13:00", "14:15")])

    report = seed_greedy_english_access(sc.id, course_keys=[stat]).report()

    measured = _measured(sc)
    assert (report["violations"], report["blocked_students"]) == (27, 0)
    assert (report["placed_violations"], report["placed_blocked_students"]) == (127, 77)
    assert (measured["violations"], measured["blocked_students"]) == (127, 77)


def _ledger_state(ledger) -> tuple:
    return (
        ledger.violations,
        ledger.counts(),
        ledger.placed_counts(),
        ledger.projected_sections,
        ledger.bundle_seats(),
    )


@pytest.mark.parametrize(
    ("kind", "seed", "strategy", "code"),
    [
        ("corpus", 5, "compact", "ENG102"),
        ("corpus", 8, "morning", "ENG101"),
        ("corpus", 21, "balanced", "ENG102"),
        ("incident", None, "compact", "ENG101"),
        ("after", None, "balanced", "ENG102"),
        ("preplaced", None, "morning", "ENG101"),
    ],
)
def test_the_ledger_equals_a_fresh_seed_after_every_commit(
    av_on, monkeypatch, kind, seed, strategy, code
) -> None:
    """After every section the greedy commits, the incremental ledger equals a
    ledger seeded afresh from the database (V, V and B from scratch, the placed
    sections' V and B, the projected sections and every English course's AM/PM
    seats), and its V is its own from-scratch V. Mutation: seed the balance
    without the English seats already on the boards (an English section placed
    on an earlier board, or pre-placed)."""
    from core.services import timetable_english_access_db as dbm

    if kind == "corpus":
        sc = _english_corpus(seed, code=code)
    elif kind == "incident":
        sc = _incident(code)[0]
    elif kind == "after":
        sc = _english_after_a_pm_co_course(code)[0]
    else:
        sc, board, key = _english_only(code)
        ots.place(board, ots.section(sc, key, "S1"), AM, room="")
    checked: list[str] = []
    differences: list[tuple] = []
    original = dbm.GreedyEnglishAccess.commit

    def commit(self, course, label, option, seats):
        widened = self.widens_a_placed_section(course, label)
        delta = original(self, course, label, option, seats)
        if not widened:
            fresh = dbm.seed_greedy_english_access(sc.id, failed=self.failed)
            checked.append(f"{course}|{label}")
            got, want = _ledger_state(self), _ledger_state(fresh)
            if got != want or got[0] != got[1][0] or fresh.ledger.from_scratch() != want[0]:
                differences.append((course, label, got, want))
        return delta

    monkeypatch.setattr(dbm.GreedyEnglishAccess, "commit", commit)

    _place(sc, strategy, seed)

    assert checked
    assert differences == []


@pytest.mark.parametrize("code", ENGLISH_CODES)
def test_a_section_left_unplaced_is_no_longer_projected(av_on, monkeypatch, code) -> None:
    """STAT103 (Term 1, placed first) plans three sections but has two options,
    both in the English PM window: S3 is tried and left unplaced (same-course
    clash). It is not projected on its own board, nor on Term 2, where English is
    placed after it: the last board's report is the measure of the persisted
    boards (V = T + S = 77 + 77, B = 77, nothing projected, one section left
    unplaced). Mutations: keep a failed section projected (V 27 on Term 2), or
    let a later board's seed ignore the sections the pass left unplaced."""
    sc, _board, english, stat, english_board = _incident(code, stat_planned=3)
    DeliveryBoard.objects.filter(pk=english_board.pk).update(display_order=2)
    term1 = DeliveryBoard.objects.create(
        scenario=sc, label="Term 1", nominal_term=1, program="AI", display_order=1
    )
    ScenarioSectionBudget.objects.filter(scenario=sc, course_key=stat).update(programme_term=1)
    _keep_only(
        monkeypatch,
        "STAT103",
        lambda o: _cells(o) == [("SUN", "13:00", "14:15"), ("WED", "13:00", "14:15")],
        lambda o: _cells(o) == [("MON", "14:30", "15:45"), ("THU", "14:30", "15:45")],
    )

    result = _place(sc)

    assert term1.label in result["boards"]
    first = _board_result(result, "Term 1")
    assert first["unplaced_count"] == 1
    assert first["english_access"]["projected_sections"] == 2  # English, on Term 2
    assert first["english_access"]["unplaced_sections"] == 1
    last = _board_result(result, "Term 2")["english_access"]
    measured = _measured(sc)
    assert (measured["violations"], measured["blocked_students"]) == (154, 77)
    assert last == {
        "violations": 154,
        "blocked_students": 77,
        "violations_at_start": last["violations_at_start"],
        "projected_sections": 0,
        "placed_violations": 154,
        "placed_blocked_students": 77,
        "unplaced_sections": 1,
    }


def test_the_seed_is_none_without_anything_english(av_on) -> None:
    from core.services.timetable_english_access_db import seed_greedy_english_access
    from tests.test_one_teacher_flag_parity import build_corpus

    sc = build_corpus(11)

    assert seed_greedy_english_access(sc.id, course_keys=["CS112::PROGRAMMING I"]) is None
    assert seed_greedy_english_access(sc.id, course_keys=["ENG102::ENGLISH"]) is not None


@pytest.mark.parametrize(
    ("seed", "code", "strategy"),
    [(5, "ENG102", "compact"), (8, "ENG101", "morning"), (3, "ENG102", "balanced")],
)
def test_the_ledger_ends_on_the_measure_of_the_persisted_board(av_on, seed, code, strategy) -> None:
    """Two boards, seven co-courses: the last board's reported V and B are the
    phase-1 measure of the persisted scenario, and every board's V never falls
    below the V it started from (placing only narrows)."""
    sc = _english_corpus(seed, code=code)

    result = _place(sc, strategy, seed)

    last = _board_result(result, "Term 4")["english_access"]
    assert last["projected_sections"] == 0
    measured = _measured(sc)
    assert (last["violations"], last["blocked_students"]) == (
        measured["violations"],
        measured["blocked_students"],
    )
    for board in result["boards"].values():
        report = board["english_access"]
        assert report["violations"] >= report["violations_at_start"]


# ── never at a placed section's cost: the fallback (lead decision D1) ────

#: Scenario 669's lecture and lab grids (Term 2 there lost CS112 S6 to the balance).
_GRID_669 = [
    ("08:30", "09:45"),
    ("09:55", "11:10"),
    ("10:15", "11:30"),
    ("11:20", "12:35"),
    ("13:00", "14:15"),
    ("14:25", "15:40"),
    ("14:45", "16:00"),
    ("15:50", "17:05"),
]
_LABS_669 = [
    ("08:30", "10:10"),
    ("09:55", "11:35"),
    ("10:15", "11:55"),
    ("10:25", "12:05"),
    ("13:00", "14:40"),
    ("14:50", "16:30"),
]


def _crowded_programming(code: str, *, shared: int = 60):
    """Scenario 669's Term 2 in small: ``code`` 3 x 25 seats for 110 students;
    CS112 PROGRAMMING I, 4 credits, 6 x 20 seats for 105 students with one
    teacher, so its six sections may not overlap and fill the week's grid;
    ``shared`` students need both; 669's slot grids."""
    sc, board = ots.scenario(f"crowded programming {code}")
    sc.slot_config = [{"label": f"{s}-{e}", "start": s, "end": e} for s, e in _GRID_669]
    sc.lab_slot_config = [{"label": f"Lab {s}", "start": s, "end": e} for s, e in _LABS_669]
    sc.save(update_fields=["slot_config", "lab_slot_config"])
    english = _course(sc, code, "ENGLISH", planned=3, seats=25, demand=110, credit=4)
    programming = _course(sc, "CS112", "PROGRAMMING I", planned=6, seats=20, demand=105, credit=4)
    ots.link("AI", "CS112", ots.instructor("Dr Programming"))
    for n in range(3):
        ots.link("AI", code, ots.instructor(f"Dr English {n}"), role="co" if n else "primary")
    rows, sid = [], 9_100_000
    for index in range(110):
        sid += 1
        rows.append(_request(sc, sid, english))
        if index < shared:
            rows.append(_request(sc, sid, programming))
    for _ in range(105 - shared):
        sid += 1
        rows.append(_request(sc, sid, programming))
    ScenarioStudentCourseRequest.objects.bulk_create(rows)
    return sc, board, english, programming


def _meeting_rows(sc) -> list[tuple]:
    return sorted(
        TermSectionMeeting.objects.filter(term_section__scenario=sc).values_list(
            "term_section__course_key", "term_section__section", "day", "start_time", "end_time"
        )
    )


def _placed_sections(sc) -> set[tuple[str, str]]:
    return set(
        SectionPlacement.objects.filter(board__scenario=sc).values_list(
            "term_section__course_key", "term_section__section"
        )
    )


@pytest.mark.parametrize("code", ENGLISH_CODES)
def test_no_fallback_when_the_missing_sections_had_no_option(av_on, monkeypatch, code) -> None:
    """Review P1: a section with no meeting option at all stays unplaced in every
    attempt, so the fallback does not place the board again for it: one placement
    of the board, not four. Mutation: drop the ``left_unplaced`` condition."""
    from core.services import timetable_autoplace as autoplace

    sc, _board, _english, _stat, _english_board = _incident(code)
    original = autoplace.generate_course_meeting_options
    monkeypatch.setattr(
        autoplace,
        "generate_course_meeting_options",
        lambda display_code, *a, **k: (
            [] if display_code == "STAT103" else original(display_code, *a, **k)
        ),
    )
    calls: list[int] = []
    real = autoplace._auto_place_board

    def counted(*args, **kwargs):
        calls.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(autoplace, "_auto_place_board", counted)

    result = _place(sc)

    assert _board_result(result)["unplaced_count"] == 2  # both STAT103 sections
    assert len(calls) == len(result["boards"])  # one placement per board


@pytest.mark.parametrize("code", ENGLISH_CODES)
@pytest.mark.parametrize("seed", [3, 5])
@pytest.mark.parametrize("shared", [60, 105])
def test_the_balance_never_costs_a_section_the_rule_off_greedy_places(
    av_on, code, seed, shared
) -> None:
    """669's incident in small: with English first and its three sections split
    AM/PM, CS112's six non-overlapping sections no longer fit (S6 is left out by
    the same-course clash), where the rule-off greedy places all six. The board is
    placed again without the balance and that attempt is kept: every section the
    rule-off greedy places is placed. Mutation: keep the first attempt whatever it
    left unplaced (no fallback) and CS112 S6 is missing."""
    from core.services.timetable_board_persistence import reset_scenario

    sc, _board, english, programming = _crowded_programming(code, shared=shared)
    av_on.TIMETABLE_ENGLISH_ACCESS_RULE = False
    off = _place(sc, "morning", seed)
    placed_off = _placed_sections(sc)
    assert _board_result(off)["unplaced_count"] == 0
    reset_scenario(sc.id, keep_locked=True)
    av_on.TIMETABLE_ENGLISH_ACCESS_RULE = True

    result = _place(sc, "morning", seed)

    board = _board_result(result)
    assert board["unplaced_count"] == 0
    assert placed_off <= _placed_sections(sc)
    assert {label for key, label in _placed_sections(sc) if key == programming} == {
        f"S{n}" for n in range(1, 7)
    }
    report = board["english_access"]
    attempts = report["fallback"]["attempts"]
    assert attempts[0]["mode"] == "full" and attempts[0]["unplaced"] == 1
    kept = next(a for a in attempts if a["mode"] == report["fallback"]["kept"])
    assert kept["unplaced"] == 0 and kept["violations"] == report["violations"]
    measured = _measured(sc)
    assert (report["placed_violations"], report["placed_blocked_students"]) == (
        measured["violations"],
        measured["blocked_students"],
    )
    assert report["projected_sections"] == 0 and report["unplaced_sections"] == 0


@pytest.mark.parametrize("code", ENGLISH_CODES)
def test_the_kept_attempt_is_that_attempt_s_own_board(av_on, code) -> None:
    """The undone attempts leave nothing behind: the kept board is exactly the
    board its attempt places from the call's starting state (placements, rooms,
    meetings; no stray section), and a pre-placed section and another board's
    section are untouched (same rows). Mutation: undo an attempt by deleting only
    its placements (its meetings and sections stay)."""
    from core.services import timetable_autoplace as autoplace
    from core.services.timetable_board_persistence import reset_scenario
    from core.services.timetable_run_seed import seed_for, seeded_timetable_run

    sc, board, _english, programming = _crowded_programming(code, shared=60)
    other = DeliveryBoard.objects.create(
        scenario=sc, label="Term 4", nominal_term=4, program="AI", display_order=2
    )
    DeliveryBoard.objects.filter(pk=board.pk).update(display_order=1)
    stat = _course(sc, "STAT103", "STATISTICS", planned=1, seats=40, demand=10, credit=3)
    ots.place(board, ots.section(sc, stat, "S1"), [("THU", "15:50", "17:05")], locked=True, room="")
    ots.place(other, ots.section(sc, stat, "S9"), [("TUE", "13:00", "14:15")], room="")

    def rows(model, **scope):
        return sorted(model.objects.filter(**scope).values_list("id", "day", "start_time"))

    kept_rows = (
        rows(SectionPlacement, term_section__course_key=stat),
        rows(TermSectionMeeting, term_section__course_key=stat),
    )

    result = _place(sc, "morning", 3)

    kept = result["boards"]["Term 2"]["english_access"]["fallback"]["kept"]
    assert kept != "full"
    assert (
        rows(SectionPlacement, term_section__course_key=stat),
        rows(TermSectionMeeting, term_section__course_key=stat),
    ) == kept_rows
    board_after = _placement_rows(sc)
    meetings_after = _meeting_rows(sc)
    sections_after = sorted(
        TermSection.objects.filter(scenario=sc).values_list("course_key", "section")
    )
    assert (programming, "S6") in sections_after
    reset_scenario(sc.id, keep_locked=True)
    ots.place(
        other,
        TermSection.objects.get(scenario=sc, course_key=stat, section="S9"),
        [("TUE", "13:00", "14:15")],
        room="",
    )
    mode = {"no_balance": autoplace._ENGLISH_NO_BALANCE, "off": autoplace._ENGLISH_OFF}[kept]
    # The streams ``auto_place_scenario`` enters under run seed 3.
    with seeded_timetable_run(3), seeded_timetable_run(seed_for("classic:strategy:morning")):
        autoplace._auto_place_board(board.id, "morning", english=autoplace._EnglishRun(mode))

    assert _placement_rows(sc) == board_after
    assert _meeting_rows(sc) == meetings_after
    assert (
        sorted(TermSection.objects.filter(scenario=sc).values_list("course_key", "section"))
        == sections_after
    )


def test_an_undone_attempt_s_releases_are_undone_too(av_on) -> None:
    """The run's in-memory releases (a section freed from its engine teacher) are
    what the call found once an attempt is undone. Mutation: skip the restore."""
    from core.services.timetable_autoplace import _restore_run_state
    from core.services.timetable_instructor_availability import (
        availability_scope,
        record_release,
        released_sections,
    )

    sc, _board = ots.scenario("releases")
    with availability_scope(sc.id):
        record_release(sc.id, "CS112_S1", (5,), None)
        before = released_sections(sc.id)
        record_release(sc.id, "CS112_S2", (6,), None)
        record_release(sc.id, "CS112_S1", (7,), None)

        _restore_run_state(sc.id, before)

        assert released_sections(sc.id) == before == {"CS112_S1": ((5,), None)}


# ── the seed's reads ─────────────────────────────────────────────────────


def _count_demand_reads(monkeypatch) -> list[int]:
    """Counts the seed's demand reads: ``EnglishDemand.from_demand_rows``, which
    only the seed calls while the greedy runs (one entry per read)."""
    from core.services.timetable_english_access import EnglishDemand

    reads: list[int] = []
    original = EnglishDemand.from_demand_rows

    def counted(cls, rows):
        reads.append(1)
        return original(rows)

    monkeypatch.setattr(EnglishDemand, "from_demand_rows", classmethod(counted))
    return reads


def test_the_seed_reads_no_demand_without_anything_english(av_on, monkeypatch) -> None:
    """No budget, no placed section and no board course is English: the seed
    answers None before it reads a demand row. Mutation: read the demand first."""
    from core.services.timetable_english_access_db import seed_greedy_english_access
    from tests.test_one_teacher_flag_parity import build_corpus

    sc = build_corpus(11)
    reads = _count_demand_reads(monkeypatch)

    assert seed_greedy_english_access(sc.id, course_keys=["CS112::PROGRAMMING I"]) is None
    assert reads == []


@pytest.mark.parametrize("code", ENGLISH_CODES)
def test_one_pass_reads_the_demand_once(av_on, monkeypatch, code) -> None:
    """The two boards of one ``auto_place_scenario`` pass share one demand read; a
    new pass reads again, and so does a board after a demand row was written.
    Mutations: no pass cache (a read per board), or a cache blind to a write."""
    from core.services import timetable_autoplace as autoplace
    from core.services.timetable_board_persistence import reset_scenario

    sc = _english_corpus(5, code=code)
    reads = _count_demand_reads(monkeypatch)

    _place(sc, "compact", 5)

    assert len(reads) == 1
    reset_scenario(sc.id, keep_locked=True)
    _place(sc, "compact", 5)
    assert len(reads) == 2

    board_call = autoplace.auto_place_board
    calls: list[int] = []

    def write_after_the_first_board(board_id, *args, **kwargs):
        out = board_call(board_id, *args, **kwargs)
        if not calls:
            key = ScenarioSectionBudget.objects.filter(scenario=sc).first().course_key
            ScenarioStudentCourseRequest.objects.create(
                scenario=sc, student_id=8_999_999, course_key=key, course_code=key.split("::")[0]
            )
        calls.append(board_id)
        return out

    monkeypatch.setattr(autoplace, "auto_place_board", write_after_the_first_board)
    reset_scenario(sc.id, keep_locked=True)

    _place(sc, "compact", 5)

    assert len(calls) == 2
    assert len(reads) == 4


# ── flag off = 5a642c6 ───────────────────────────────────────────────────


def _placement_rows(sc) -> list[list[str]]:
    return sorted(
        list(row)
        for row in SectionPlacement.objects.filter(board__scenario=sc).values_list(
            "board__label",
            "term_section__course_key",
            "term_section__section",
            "day",
            "start_time",
            "end_time",
            "room",
        )
    )


def _greedy_digest(sc, result: dict) -> str:
    """The board (every placement with its room) and the greedy's placement order."""
    boards = result.get("boards") or {}
    order = {
        label: [[p["course_key"], p["section"]] for p in board.get("placements", [])]
        for label, board in sorted(boards.items())
    }
    payload = json.dumps(
        {"placements": _placement_rows(sc), "order": order}, sort_keys=True, ensure_ascii=True
    )
    return hashlib.sha256(payload.encode()).hexdigest()


@labs_by_place()
def _run_case(case: str) -> str:
    kind, arg, strategy, seed = IDENTITY_CASES[case]
    if kind == "incident":
        sc = _incident(arg)[0]
    elif kind == "corpus":
        sc = _english_corpus(seed, code=arg)
    else:
        from tests.test_one_teacher_flag_parity import build_corpus

        sc = build_corpus(seed)
    return _greedy_digest(sc, _place(sc, strategy, seed))


#: case -> (builder, its argument, strategy, run seed). The no-English parity
#: corpus proves the rule leaves a board without English alone in both states.
IDENTITY_CASES = {
    "incident-ENG102-compact": ("incident", "ENG102", "compact", None),
    "incident-ENG101-balanced": ("incident", "ENG101", "balanced", 7),
    "corpus-ENG102-compact-5": ("corpus", "ENG102", "compact", 5),
    "corpus-ENG101-morning-8": ("corpus", "ENG101", "morning", 8),
    "corpus-ENG102-balanced-3": ("corpus", "ENG102", "balanced", 3),
    "parity-corpus-compact-11": ("parity", None, "compact", 11),
}

#: Recorded on 5a642c6 (the commit before the greedy rule) with
#: ``ENGLISH_ACCESS_GREEDY_DIGEST_RECORD=<file> pytest -k record``, twice, equal.
#: Never re-record them from a branch that changes the placer.
PINNED_DIGESTS = {
    "corpus-ENG101-morning-8": "2c20fd6df7e235b7d6c31bc379df9509103d2c120cfbaf0122edaed15c74574a",
    "corpus-ENG102-balanced-3": "94895fffd2ec75406ad1d3e03ec2da1b34edb53fe342cd52d4cbeb05d15b03bd",
    "corpus-ENG102-compact-5": "45e79459d4d2e0945d5ee92f81206f90c3c2aa3ce0df977c098e56fbc4543d99",
    "incident-ENG101-balanced": "6e2fb1548135fa38062743835eb3cf9d7f9bd9568d3aa541615cf23d0bf9368f",
    "incident-ENG102-compact": "1a298c75167d4627442fcf15662260868267636bde50d2ebd4d579c7b48a2387",
    "parity-corpus-compact-11": "783f00573996633c491e2a5b6f7d47e7314d05a042df29ad129bc7119291cd03",
}


@pytest.mark.skipif(not os.environ.get(RECORD_ENV), reason=f"set {RECORD_ENV} to record")
@pytest.mark.parametrize("case", sorted(IDENTITY_CASES))
def test_record_flag_off_digests(av_on, case) -> None:
    """Records the digests; run it on the commit BEFORE the greedy rule only."""
    target = Path(os.environ[RECORD_ENV])
    data = json.loads(target.read_text(encoding="utf-8")) if target.exists() else {}
    data[case] = _run_case(case)
    target.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n", encoding="utf-8")


@pytest.mark.parametrize("case", sorted(IDENTITY_CASES))
def test_with_the_rule_off_the_greedy_boards_are_5a642c6_s(av_on, case) -> None:
    """Placements, rooms and placement order. Mutation: read the English-first
    order, the balance or the guard whatever the flag says."""
    av_on.TIMETABLE_ENGLISH_ACCESS_RULE = False

    assert _run_case(case) == PINNED_DIGESTS[case]


def test_with_the_rule_on_a_scenario_without_english_is_untouched(av_on) -> None:
    assert _run_case("parity-corpus-compact-11") == PINNED_DIGESTS["parity-corpus-compact-11"]


def test_without_anything_english_no_board_reports_english_access(av_on) -> None:
    """No ledger is seeded (no English demand, no English course on the board), so
    no board result gains the key. Mutation: seed a ledger whatever is in play."""
    from tests.test_one_teacher_flag_parity import build_corpus

    sc = build_corpus(11)

    result = _place(sc, "compact", 11)

    assert result["boards"]
    assert all("english_access" not in board for board in result["boards"].values())


@pytest.mark.parametrize("case", ["incident-ENG102-compact", "incident-ENG101-balanced"])
def test_with_the_rule_on_the_incident_boards_change(av_on, case) -> None:
    """The pinned English cases exercise the rule: on, their boards differ."""
    assert _run_case(case) != PINNED_DIGESTS[case]
