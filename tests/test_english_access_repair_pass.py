"""The closing English access repair pass (docs/ENGLISH-ACCESS-DOR.md G.27-G.32).

The incident board: two English sections, both in the PM bundle (SUN, MON, WED, THU
13:00-16:00, 50 seats each); STAT103 S1 on MON/WED 16:00-17:15 (class N) and S2 on
MON/WED 14:45-16:00 (class A, it touches the PM bundle), one teacher, 50 seats each; 77
students need English and STAT103. Every PM student can sit only S1: V = 77 - 50 = 27.

Every test runs for ENG101 and ENG102 with identical numbers. Each test names the code it
pins (the mutation it was checked against).
"""

from __future__ import annotations

import dataclasses

import pytest
from django.test import override_settings

from core.models import (
    CourseInstructor,
    DeliveryBoard,
    Instructor,
    ScenarioSectionBudget,
    SectionPlacement,
    TermSection,
    TermSectionMeeting,
    TimetableScenario,
)
from core.services import timetable_english_access_repair as ear
from core.services import timetable_optimizer_v2 as v2
from core.services.course_instructor_assignment import apply_primary_instructor
from core.services.timetable_assignment_models import RiskTier, StudentProfile
from core.services.timetable_constraints import (
    count_instructor_clashes,
    count_instructor_daily_overloads,
)
from core.services.timetable_english_access import EnglishDemand, english_access_report
from core.services.timetable_optimisation_policy import instructor_schedule_metrics
from core.services.timetable_pr4_instructor import normalise_instructor

pytestmark = pytest.mark.django_db

english = pytest.mark.parametrize("code", ("ENG101", "ENG102"))

ENG_DAYS = ("SUN", "MON", "WED", "THU")
PM_BUNDLE = [(day, "13:00", "16:00") for day in ENG_DAYS]
MW = ("MON", "WED")
STUDENTS = 77

FLAGS = {
    "TIMETABLE_PR4_INSTRUCTOR_CLASH_ENABLED": True,
    "TIMETABLE_INSTRUCTOR_LINKS_ENABLED": True,
    "TIMETABLE_INSTRUCTOR_DAILY_CAP_ENABLED": True,
    "TIMETABLE_INSTRUCTOR_DAILY_CAP": 3,
    "TIMETABLE_SECTION_DAY_SPREAD": False,
}
SLOTS = [
    {"start": "14:45", "end": "16:00"},
    {"start": "16:00", "end": "17:15"},
    {"start": "17:15", "end": "18:30"},
]
#: Only MON/WED cells exist: every other day is blocked at every cell start.
ONLY_MON_WED = [
    {"day": day, "start": start}
    for day in ("SUN", "TUE", "THU")
    for start in ("14:45", "16:00", "17:15")
]


def _meet(days, start, end):
    return [(day, start, end) for day in days]


def _board(code, *, locked_english, stat_rows, blocked=()):
    """One scenario. ``stat_rows``: (course, section, meetings) rows taught by 'Dr T'."""
    scenario = TimetableScenario.objects.create(
        academic_year="1448",
        term="1",
        name=f"ear {code}",
        gender="M",
        programs=["AI"],
        slot_config=SLOTS,
        lab_slot_config=[],
        blocked_slots=list(blocked),
    )
    board = DeliveryBoard.objects.create(
        scenario=scenario, label="T1", nominal_term=1, program="AI"
    )
    for course in (code, "STAT103", "OTH1"):
        ScenarioSectionBudget.objects.create(
            scenario=scenario,
            course_key=course,
            course_code=course,
            department="AI",
            credit_hours=1 if course == "OTH1" else 3,
            total_demand=STUDENTS,
            planned_sections=2,
            max_per_section=50,
            programme_term=1,
        )
    teacher = Instructor.objects.create(
        full_name="Dr T", normalised_name=normalise_instructor("Dr T")
    )
    rows = [
        (code, "S1", PM_BUNDLE, locked_english, False),
        (code, "S2", PM_BUNDLE, locked_english, False),
    ] + [(course, label, meetings, False, True) for course, label, meetings in stat_rows]
    linked = set()
    for course, label, meetings, locked, taught in rows:
        ts = TermSection.objects.create(
            scenario=scenario,
            course_key=course,
            course_code=course,
            course_number=course,
            course_name=course,
            section=label,
            available_capacity=50,
            source_tag="ear",
        )
        for day, start, end in meetings:
            TermSectionMeeting.objects.create(
                term_section=ts, day=day, start_time=start, end_time=end, room="", instructor=""
            )
            SectionPlacement.objects.create(
                board=board,
                term_section=ts,
                day=day,
                start_time=start,
                end_time=end,
                room="",
                is_locked=locked,
            )
        if taught:
            if course not in linked:
                linked.add(course)
                CourseInstructor.objects.create(
                    program="AI",
                    course_code=course,
                    section="M",
                    instructor=teacher,
                    role="primary",
                )
            apply_primary_instructor(ts, scenario, board, course)
    return scenario


def _incident(code, *, locked_english=False):
    """V = 27, and a Phase A cure (one English section to AM)."""
    return _board(
        code,
        locked_english=locked_english,
        stat_rows=[
            ("STAT103", "S1", _meet(MW, "16:00", "17:15")),
            ("STAT103", "S2", _meet(MW, "14:45", "16:00")),
        ],
    )


def _joint_board(code):
    """English locked; only MON/WED cells. S2 (class A) can reach a class N cell only at the
    time of S1 (16:00) or of the teacher's one-meeting course OTH1 (MON 17:15): both single
    moves fail on an instructor clash alone, and OTH1 (another pattern family) cannot swap
    with S2. Only S2 -> 17:15 with OTH1 moved elsewhere together cures V."""
    return _board(
        code,
        locked_english=True,
        stat_rows=[
            ("STAT103", "S1", _meet(MW, "16:00", "17:15")),
            ("STAT103", "S2", _meet(MW, "14:45", "16:00")),
            ("OTH1", "S1", _meet(("MON",), "17:15", "18:30")),
        ],
        blocked=ONLY_MON_WED,
    )


def _profiles(code, n=STUDENTS):
    return {
        f"st{i:03d}": StudentProfile(f"st{i:03d}", "AI", [code, "STAT103"], RiskTier.C, 1.0)
        for i in range(n)
    }


def _digest(scenario):
    return (
        sorted(
            SectionPlacement.objects.filter(board__scenario=scenario).values_list(
                "term_section__course_code",
                "term_section__section",
                "day",
                "start_time",
                "end_time",
                "room",
                "is_locked",
            )
        ),
        sorted(
            TermSectionMeeting.objects.filter(term_section__scenario=scenario).values_list(
                "term_section__course_code", "term_section__section", "day", "start_time"
            )
        ),
    )


def _v(scenario, code):
    states = v2.build_section_states_for_scenario(scenario.id)
    return english_access_report(states, EnglishDemand.from_profiles(_profiles(code)))["violations"]


def _week(scenario):
    states = v2.build_section_states_for_scenario(scenario.id)
    teachers = v2.build_section_instructor_map_for_scenario(scenario.id)
    metrics = instructor_schedule_metrics(states, teachers)
    sections = {s.section_id: s for s in states}
    return (
        metrics,
        count_instructor_clashes(sections, teachers),
        count_instructor_daily_overloads(sections, teachers, 3),
    )


@pytest.fixture(autouse=True)
def _flags(settings):
    for name, value in FLAGS.items():
        setattr(settings, name, value)


@pytest.fixture
def spy(monkeypatch):
    """Counts the full evaluations; ``hook(result, kwargs)`` may rewrite a result."""
    state = {"calls": 0, "ids": [], "hook": None}
    real = ear.evaluate_generated_timetable_candidate

    def wrapped(*args, **kwargs):
        state["calls"] += 1
        state["ids"].append(kwargs.get("candidate_id"))
        result = real(*args, **kwargs)
        if state["hook"] is not None:
            result = state["hook"](result, kwargs)
        return result

    monkeypatch.setattr(ear, "evaluate_generated_timetable_candidate", wrapped)
    return state


def _run(scenario, code, mode="current"):
    return ear.repair_english_access(scenario.id, mode=mode, profiles=_profiles(code), rigidity={})


def _english_starts(scenario, code):
    return sorted(
        sorted(
            set(
                SectionPlacement.objects.filter(
                    board__scenario=scenario,
                    term_section__course_code=code,
                    term_section__section=label,
                ).values_list("start_time", flat=True)
            )
        )
        for label in ("S1", "S2")
    )


@english
def test_incident_board_current_mode_v_27_to_0_without_touching_the_week(code, spy):
    """Phase A: one English section to AM lets 50 AM students sit STAT103 S2. V 27 -> 0 with
    no new clash, overload or availability violation; teacher days and idle are unchanged.

    Mutations: skip the Phase A candidates; drop the persist."""
    scenario = _incident(code)
    assert _v(scenario, code) == 27
    week_before = _week(scenario)
    report = _run(scenario, code)
    assert report["ran"] and report["applied"] and report["mode"] == "current"
    assert report["before"]["violations"] == 27 and report["after"]["violations"] == 0
    assert [m["phase"] for m in report["moves"]] == ["A"]
    assert report["residual_pairs"] == []
    assert _v(scenario, code) == 0
    assert _week(scenario) == week_before
    assert report["evaluations"] == spy["calls"] >= 2
    assert _english_starts(scenario, code) == [["09:00"], ["13:00"]]


@english
def test_english_locked_phase_b_relocates_s2_jointly_and_v_is_0(code, spy):
    """English locked: S2 alone can only move onto S1's slot or OTH1's (a clash); the joint
    move S2 -> 17:15 with OTH1 elsewhere cures V. Run in 'full' mode.

    Mutation: drop the joint moves (skip joint_candidates)."""
    scenario = _joint_board(code)
    assert _v(scenario, code) == 27
    week_before = _week(scenario)
    report = _run(scenario, code, mode="full")
    assert report["applied"] and report["after"]["violations"] == 0
    assert [m["phase"] for m in report["moves"]] == ["B"]
    assert {s["section_id"] for s in report["moves"][0]["sections"]} == {"STAT103_S2", "OTH1_S1"}
    assert _v(scenario, code) == 0
    metrics, clashes, overloads = _week(scenario)
    assert clashes == 0 and overloads == 0
    assert metrics["working_days_by_instructor"] == week_before[0]["working_days_by_instructor"]


@english
def test_everything_locked_changes_nothing_and_says_locked(code, spy):
    """No unlocked section: nothing moves, every residual pair reads 'locked'.

    Mutation: drop the locked filter on the targets."""
    scenario = _incident(code, locked_english=True)
    SectionPlacement.objects.filter(board__scenario=scenario).update(is_locked=True)
    digest = _digest(scenario)
    report = _run(scenario, code)
    assert not report["applied"] and report["moves"] == []
    assert report["after"]["violations"] == 27
    assert [row["reason"] for row in report["residual_pairs"]] == ["locked"]
    assert _digest(scenario) == digest


@english
def test_v_zero_at_the_start_evaluates_and_writes_nothing(code, spy):
    """STAT103 S2 moved out of the PM window: V = 0, so no evaluation and no write.

    Mutation: evaluate before the V = 0 return."""
    scenario = _board(
        code,
        locked_english=False,
        stat_rows=[
            ("STAT103", "S1", _meet(MW, "16:00", "17:15")),
            ("STAT103", "S2", _meet(MW, "17:15", "18:30")),
        ],
    )
    digest = _digest(scenario)
    report = _run(scenario, code)
    assert not report["ran"] and report["stop_reason"] == "completed"
    assert report["evaluations"] == 0 and spy["calls"] == 0
    assert _digest(scenario) == digest


@english
def test_a_failed_persisted_check_rolls_the_write_back(code, spy):
    """The persisted board is re-measured; a V the candidate did not promise rolls it back
    with reason 'persist'.

    Mutation: drop the persisted check (no set_rollback)."""

    def raise_v(result, kwargs):
        if kwargs.get("candidate_id") != "english_access_persisted":
            return result
        band = dict(result.quality_score["english_access"])
        band["violations"] += 1
        quality = {**result.quality_score, "english_access": band}
        return dataclasses.replace(result, quality_score=quality)

    spy["hook"] = raise_v
    scenario = _incident(code)
    digest = _digest(scenario)
    report = _run(scenario, code)
    assert "english_access_persisted" in spy["ids"]
    assert not report["applied"] and report["rolled_back"] == "persist"
    assert report["discarded_moves"] == 1 and report["moves"] == []
    assert report["after"]["violations"] == 27
    assert _digest(scenario) == digest


@english
def test_a_crash_inside_the_pass_rolls_back_and_never_fails_the_caller(code, spy, monkeypatch):
    """The pass is optional polish (review P1): a crash after it wrote rolls the write back
    and comes back as stop_reason 'error'; the planner hook attaches that report and does not
    raise, so a build that already persisted its board is never failed by the pass.

    Mutations: drop the try/except; drop the outer savepoint (the write survives)."""
    scenario = _incident(code)
    digest = _digest(scenario)
    real = v2.persist_section_states_to_scenario

    def write_then_crash(*args, **kwargs):
        real(*args, **kwargs)
        raise RuntimeError("boom")

    monkeypatch.setattr(v2, "persist_section_states_to_scenario", write_then_crash)
    report = _run(scenario, code)
    assert report["stop_reason"] == "error" and report["error"] == "RuntimeError: boom"
    assert not report["applied"] and not report["ran"]
    assert _digest(scenario) == digest

    def crash_early(*_args, **_kwargs):
        raise RuntimeError("early")

    monkeypatch.setattr(v2, "build_section_states_for_scenario", crash_early)
    result: dict = {}
    report = ear.enforce_english_access_after_build(scenario.id, result)
    assert result["english_access_repair"] is report
    assert report["stop_reason"] == "error" and report["error"] == "RuntimeError: early"
    assert _digest(scenario) == digest


@english
def test_a_v_lowering_move_that_raises_the_score_is_refused_d2(code, spy):
    """Any move off the start board raises the first hard position: D2 refuses every
    V-lowering candidate and the board is unchanged.

    Mutation: drop the [:4] comparison against the start."""
    first: dict = {}

    def worse_when_moved(result, kwargs):
        signature = tuple(
            sorted(
                (s.section_id, tuple((m.day, m.start_min) for m in s.meetings))
                for s in kwargs["generated_sections"]
            )
        )
        first.setdefault("signature", signature)
        if signature == first["signature"]:
            return result
        score = list(result.lexicographic_score)
        score[0] += 1
        return dataclasses.replace(result, lexicographic_score=tuple(score))

    spy["hook"] = worse_when_moved
    scenario = _incident(code)
    digest = _digest(scenario)
    report = _run(scenario, code)
    assert not report["applied"] and report["moves"] == []
    assert report["refused"].get("score", 0) >= 1
    assert report["after"]["violations"] == 27
    assert _digest(scenario) == digest


@english
def test_rule_off_runs_nothing(code, spy):
    """TIMETABLE_ENGLISH_ACCESS_RULE off: no evaluation, no write, the build hook leaves the
    result untouched.

    Mutation: drop the flag check."""
    scenario = _incident(code)
    digest = _digest(scenario)
    result: dict = {"final_score": [1]}
    with override_settings(TIMETABLE_ENGLISH_ACCESS_RULE=False):
        report = _run(scenario, code)
        assert ear.enforce_english_access_after_build(scenario.id, result) is None
    assert not report["ran"] and report["stop_reason"] == "rule_off"
    assert spy["calls"] == 0 and result == {"final_score": [1]}
    assert _digest(scenario) == digest


@english
def test_enforce_after_build_attaches_the_report(code, monkeypatch):
    """The planner jobs' hook runs the pass in 'current' mode and stores the report.

    Mutation: drop the assignment to result."""
    scenario = _incident(code)
    monkeypatch.setattr(
        v2, "build_student_profiles_for_scenario", lambda _sid, **_kw: _profiles(code)
    )
    result: dict = {}
    report = ear.enforce_english_access_after_build(scenario.id, result)
    assert result["english_access_repair"] is report and report["mode"] == "current"
    assert report["after"]["violations"] == 0 and _v(scenario, code) == 0
