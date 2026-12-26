"""The English access rule in the mandatory repairs (docs/ENGLISH-ACCESS-DOR.md D.17-D.20).

The hard rule being repaired (daily cap, instructor clash, teaching time) still
wins: only its legal choices are ranked. Among them the least-harm key is
``(V,) + score`` with ``TIMETABLE_ENGLISH_ACCESS_RULE`` on (the cap repair, the
clash fallback and the availability single-session choice, early breaks
included); a coordinated clash choice (``_safe_choices``) never raises V; the
availability bundle mode breaks equal broken-meeting counts by V; the
fixed-pattern ``repair_clashes`` keep path keeps an instructor-clash fix that
raises V and reports it. Each repair's report gains ``english_access_delta``;
``record_mandatory_repair_english_access`` folds the rises into
``result['english_access']['raised_by_mandatory_repairs']`` (never rolled back).

English shape (every test, ENG101 and ENG102 with identical numbers): one AM
section and three PM sections of 10 seats; 40 students take English and C1
(one 40-seat section). C1 beside the English bundles reads V = 0 (16:00-17:15
or any TUE time), V = 20 in the AM window (09:00, 10:30) and V = 60 in the PM
window (13:00, 14:30, 14:45). The student score is the real evaluator's
replaced by a stand-in that prefers 13:00, so the lowest score is always the
one that raises V most.

With the rule off every repair chooses exactly as at 5a642c6: the ``rule-off``
expectations were recorded by running these cases against a ``git archive`` of
5a642c6 (see the stream report). Each test names the code it pins.
"""

from __future__ import annotations

import dataclasses
import importlib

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
from core.services import timetable_candidate_eval as candidate_eval
from core.services import timetable_course_policy as course_policy
from core.services import timetable_fixed_pattern_search as fixed_pattern
from core.services import timetable_instructor_cap_repair as repair
from core.services import timetable_optimizer_v2 as v2
from core.services.course_instructor_assignment import apply_primary_instructor
from core.services.timetable_assignment_models import RiskTier, StudentProfile
from core.services.timetable_pr4_instructor import normalise_instructor

pytestmark = pytest.mark.django_db

english = pytest.mark.parametrize("code", ("ENG101", "ENG102"))
rule = pytest.mark.parametrize("rule_on", [True, False], ids=["rule-on", "rule-off"])

ENG_DAYS = ("SUN", "MON", "WED", "THU")
AM_BUNDLE = [(day, "09:00", "12:00") for day in ENG_DAYS]
PM_BUNDLE = [(day, "13:00", "16:00") for day in ENG_DAYS]
TUE = 2
#: The stand-in score's gap position by C1's start minute: 13:00 cheapest.
GAP_BY_START = {780: 0, 540: 1, 960: 2}

REPAIR_FLAGS = {
    "TIMETABLE_PR4_INSTRUCTOR_CLASH_ENABLED": True,
    "TIMETABLE_INSTRUCTOR_LINKS_ENABLED": True,
    "TIMETABLE_INSTRUCTOR_DAILY_CAP_ENABLED": True,
    "TIMETABLE_INSTRUCTOR_DAILY_CAP": 3,
    "TIMETABLE_SECTION_DAY_SPREAD": False,
}


def _slots(*cells: tuple[str, str]) -> list[dict]:
    return [{"start": start, "end": end} for start, end in cells]


#: A plain 75-minute grid for the cases that only need some legal cells.
REPAIR_SLOTS = _slots(
    ("09:00", "10:15"),
    ("10:30", "11:45"),
    ("13:00", "14:15"),
    ("14:30", "15:45"),
    ("16:00", "17:15"),
)


def _board(name: str, plan, *, slots: list[dict], seats: dict[str, int], blocked=()):
    """One scenario and board. ``plan``: ``(course, label, meetings, teacher,
    locked)`` rows; a course with a teacher gets a primary CourseInstructor row
    and the name fanned onto its meetings. ``seats``: max_per_section by course.
    ``blocked``: (day, start) cells of the scenario's blocked slots."""
    scenario = TimetableScenario.objects.create(
        academic_year="1448",
        term="1",
        name=name,
        gender="M",
        programs=["AI"],
        slot_config=slots,
        lab_slot_config=[],
        blocked_slots=[{"day": day, "start": start} for day, start in blocked],
    )
    board = DeliveryBoard.objects.create(
        scenario=scenario, label="T1", nominal_term=1, program="AI"
    )
    for course, cap in seats.items():
        ScenarioSectionBudget.objects.create(
            scenario=scenario,
            course_key=course,
            course_code=course,
            department="AI",
            credit_hours=3,
            total_demand=40,
            planned_sections=1,
            max_per_section=cap,
            programme_term=1,
        )
    teachers: dict[str, Instructor] = {}
    linked: set[str] = set()
    for course, label, meetings, teacher, locked in plan:
        ts = TermSection.objects.create(
            scenario=scenario,
            course_key=course,
            course_code=course,
            course_number=course,
            course_name=course,
            section=label,
            available_capacity=40,
            source_tag="english_access_repairs",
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
        if teacher:
            if teacher not in teachers:
                teachers[teacher] = Instructor.objects.create(
                    full_name=teacher, normalised_name=normalise_instructor(teacher)
                )
            if course not in linked:
                linked.add(course)
                CourseInstructor.objects.create(
                    program="AI",
                    course_code=course,
                    section="M",
                    instructor=teachers[teacher],
                    role="primary",
                )
            apply_primary_instructor(ts, scenario, board, course)
    return scenario, teachers


def _english_rows(code: str, *, locked: bool = False) -> list[tuple]:
    """One AM and three PM sections of 10 seats (cap_AM 10, cap_PM 30);
    ``locked`` keeps the optional bundle search from moving them."""
    return [(code, "S1", AM_BUNDLE, None, locked)] + [
        (code, label, PM_BUNDLE, None, locked) for label in ("S2", "S3", "S4")
    ]


def _profiles(code: str, co: str = "C1", n: int = 40) -> dict[str, StudentProfile]:
    return {
        f"st{i:03d}": StudentProfile(f"st{i:03d}", "AI", [code, co], RiskTier.C, 1.0)
        for i in range(n)
    }


def _c1_cells(scenario) -> list[tuple[str, str, str]]:
    return sorted(
        SectionPlacement.objects.filter(
            board__scenario=scenario, term_section__course_code="C1"
        ).values_list("day", "start_time", "end_time")
    )


@pytest.fixture
def repair_scope(settings, monkeypatch):
    """Repair flags, the scenario's demand, and an evaluator whose V band is the
    real one but whose student score is a stand-in: ``score_of(states)``."""
    for name, value in REPAIR_FLAGS.items():
        setattr(settings, name, value)
    monkeypatch.setattr(repair, "assign_rooms_to_board", lambda *_args, **_kwargs: None)
    state: dict = {}
    # Loaded before the stand-in: a module that takes the evaluator by name when it is first
    # imported would keep the stand-in for every test after these.
    for late in ("timetable_local_search_chains", "timetable_local_search_v2"):
        importlib.import_module(f"core.services.{late}")
    real = candidate_eval.evaluate_generated_timetable_candidate

    def stand_in(*args, **kwargs):
        result = real(*args, **kwargs)
        sections = kwargs.get("generated_sections", args[1] if len(args) > 1 else None)
        score = state["score_of"](sections) if state.get("score_of") else None
        if score is None:
            return result
        return dataclasses.replace(result, lexicographic_score=score)

    monkeypatch.setattr(
        v2, "build_student_profiles_for_scenario", lambda _sid, **_kw: state["profiles"]
    )
    monkeypatch.setattr(v2, "build_course_rigidity_for_scenario", lambda _sid: {})
    stand_in.__wrapped_real__ = real  # type: ignore[attr-defined]
    monkeypatch.setattr(candidate_eval, "evaluate_generated_timetable_candidate", stand_in)

    def use(code: str, score_of=None, *, priority: bool = False, co: str = "C1") -> None:
        settings.TIMETABLE_INSTRUCTOR_PRIORITY_ENABLED = priority
        state["profiles"] = _profiles(code, co)
        state["score_of"] = score_of

    return use


def _gap_by_c1_start(baseline_cell: tuple[int, int]):
    """The stand-in score: C1's first meeting picks the gap position, 9 at its
    starting cell (so every relocation looks no worse than the start)."""

    def score_of(states):
        c1 = next(s for s in states if s.course_code == "C1")
        meeting = c1.meetings[0]
        cell = (meeting.day, meeting.start_min)
        gap = 9 if cell == baseline_cell else GAP_BY_START.get(meeting.start_min, 5)
        return (0, 0, 0, 0, gap, 0)

    return score_of


def _flat(_states):
    return (0, 0, 0, 0, 0, 0)


# ── D.17: least-harm keys (V,) + score ─────────────────────────────────────


def _overloaded_tuesday(code: str, c1: tuple[str, str], slots: list[dict]):
    """Dr Cap teaches F1-F3 and C1 on TUE (4 > the cap of 3); C1 starts last,
    so its meeting is the one the cap repair moves."""
    plan = _english_rows(code) + [
        ("F1", "S1", [("TUE", "09:00", "10:15")], "Dr Cap", False),
        ("F2", "S1", [("TUE", "10:30", "11:45")], "Dr Cap", False),
        ("F3", "S1", [("TUE", "13:00", "14:15")], "Dr Cap", False),
        ("C1", "S1", [("TUE", *c1)], "Dr Cap", False),
    ]
    return _board(f"cap {code} {c1}", plan, slots=slots, seats={code: 10, "C1": 40})[0]


@english
@rule
def test_cap_repair_takes_the_v_neutral_relocation_over_a_lower_score_that_raises_v(
    code: str, rule_on: bool, repair_scope
) -> None:
    """Every relocation looks no worse than the start on the stand-in score; the
    first one tried (SUN 13:00, the lowest score) puts C1 in the PM window
    (V 0 -> 60). Rule on: (V,) + score passes it and SUN 09:00 (V 20), and the
    early break takes SUN 16:00 (V 0). Rule off: SUN 13:00, as at 5a642c6.

    Mutations: drop V from the cap repair's key; break early on the score alone."""
    slots = _slots(("13:00", "14:15"), ("09:00", "10:15"), ("16:00", "17:15"), ("10:30", "11:45"))
    scenario = _overloaded_tuesday(code, ("16:00", "17:15"), slots)
    repair_scope(code, _gap_by_c1_start((TUE, 960)))
    with override_settings(TIMETABLE_ENGLISH_ACCESS_RULE=rule_on):
        report = repair.repair_instructor_daily_overloads(scenario.id)
    assert report["remaining_violations"] == 0 and report["unplaced"] == []
    if rule_on:
        assert _c1_cells(scenario) == [("SUN", "16:00", "17:15")]
        assert report["english_access_delta"] == 0
    else:
        assert _c1_cells(scenario) == [("SUN", "13:00", "14:15")]
        assert "english_access_delta" not in report


@english
@rule
def test_cap_repair_takes_the_smallest_v_rise_when_every_relocation_raises_v(
    code: str, rule_on: bool, repair_scope
) -> None:
    """No grid cell beside the English bundles: every relocation of C1 raises V
    (AM window +20, PM window +60). Rule on: the smallest rise, SUN 09:00, and
    the report says +20. Rule off: SUN 13:00 (+60), as at 5a642c6.

    Mutations: drop V from the key; report the delta of the wrong boards."""
    slots = _slots(("13:00", "14:15"), ("09:00", "10:15"), ("10:30", "11:45"), ("14:30", "15:45"))
    scenario = _overloaded_tuesday(code, ("14:30", "15:45"), slots)
    repair_scope(code, _gap_by_c1_start((TUE, 870)))
    with override_settings(TIMETABLE_ENGLISH_ACCESS_RULE=rule_on):
        report = repair.repair_instructor_daily_overloads(scenario.id)
    assert report["remaining_violations"] == 0
    if rule_on:
        assert _c1_cells(scenario) == [("SUN", "09:00", "10:15")]
        assert report["english_access_delta"] == 20
    else:
        assert _c1_cells(scenario) == [("SUN", "13:00", "14:15")]
        assert "english_access_delta" not in report


def _persisted_v(scenario, code: str) -> int:
    """V of the persisted board, measured afresh with the real evaluator (call it
    with the rule on: the band exists only then)."""
    from core.services.timetable_optimisation_policy import english_access_violation_count

    states = v2.build_section_states_for_scenario(scenario.id)
    real = candidate_eval.evaluate_generated_timetable_candidate.__wrapped_real__
    return english_access_violation_count(real("persisted", states, _profiles(code), {}))


@english
@rule
def test_cap_repair_reports_the_persisted_v_change_when_it_unplaces_a_whole_section(
    code: str, rule_on: bool, repair_scope
) -> None:
    """The attack's 665 case in miniature: Dr Cap teaches F1-F3 and C1 S2 on TUE
    (4 > the cap of 3), every other day is blocked, so C1 S2 (C1's only N
    section, TUE 16:00) has nowhere to go and is unplaced, the documented last
    resort. C1 S1 sits in the PM window, so V goes 0 -> 60. The repair's
    english_access_delta is measured on its in-memory board, where the unplaced
    section is a state with no meeting: it must read as no section at all, so
    the reported delta (60) equals the change of the persisted board's V. Rule
    off: the same unplacement, no delta reported. The real evaluator throughout.

    Mutation: count a section state with no meeting as a placed (free) section
    in the English access measure (the reported delta is then 0)."""
    starts = [slot["start"] for slot in REPAIR_SLOTS]
    blocked = [(day, start) for day in ("SUN", "MON", "WED", "THU") for start in starts]
    plan = _english_rows(code) + [
        ("F1", "S1", [("TUE", "09:00", "10:15")], "Dr Cap", False),
        ("F2", "S1", [("TUE", "10:30", "11:45")], "Dr Cap", False),
        ("F3", "S1", [("TUE", "13:00", "14:15")], "Dr Cap", False),
        ("C1", "S1", [("MON", "14:30", "15:45")], None, False),
        ("C1", "S2", [("TUE", "16:00", "17:15")], "Dr Cap", False),
    ]
    scenario, _teachers = _board(
        f"unplace {code}", plan, slots=REPAIR_SLOTS, seats={code: 10, "C1": 40}, blocked=blocked
    )
    repair_scope(code)
    with override_settings(TIMETABLE_ENGLISH_ACCESS_RULE=True):
        before = _persisted_v(scenario, code)
    with override_settings(TIMETABLE_ENGLISH_ACCESS_RULE=rule_on):
        report = repair.repair_instructor_daily_overloads(scenario.id)
    assert [row["section"] for row in report["unplaced"]] == ["C1 S2"]
    assert report["repaired"] == [] and report["remaining_violations"] == 0
    assert _c1_cells(scenario) == [("MON", "14:30", "15:45")]
    with override_settings(TIMETABLE_ENGLISH_ACCESS_RULE=True):
        after = _persisted_v(scenario, code)
    assert (before, after) == (0, 60)
    if rule_on:
        assert report["english_access_delta"] == after - before
    else:
        assert "english_access_delta" not in report


def _sunday_clash(code: str, slots: list[dict]):
    """Dr Clash teaches F (locked) and C1 at SUN 16:00-17:15: C1 is the mover."""
    plan = _english_rows(code) + [
        ("F", "S1", [("SUN", "16:00", "17:15")], "Dr Clash", True),
        ("C1", "S1", [("SUN", "16:00", "17:15")], "Dr Clash", False),
    ]
    return _board(f"clash {code} {len(slots)}", plan, slots=slots, seats={code: 10, "C1": 40})[0]


@english
@rule
def test_clash_fallback_takes_the_v_neutral_slot_over_a_lower_score_that_raises_v(
    code: str, rule_on: bool, repair_scope
) -> None:
    """Priority off, so the coordinated search is skipped and the mandatory
    fallback relocates C1. Its first slot (MON 13:00, the lowest score) is in
    the PM window. Rule on: MON 16:00 (V 0) by (V,) + score and its early break.
    Rule off: MON 13:00, as at 5a642c6.

    Mutations: drop V from the fallback's key; break early on the score alone."""
    slots = _slots(("13:00", "14:15"), ("09:00", "10:15"), ("16:00", "17:15"))
    scenario = _sunday_clash(code, slots)
    repair_scope(code, _gap_by_c1_start((0, 960)), priority=False)
    with override_settings(TIMETABLE_ENGLISH_ACCESS_RULE=rule_on):
        report = repair.repair_instructor_clashes(scenario.id)
    assert report["remaining_clashes"] == 0
    assert [row["instructor_safe"] for row in report["repaired"]] == [False]
    if rule_on:
        assert _c1_cells(scenario) == [("MON", "16:00", "17:15")]
        assert report["english_access_delta"] == 0
    else:
        assert _c1_cells(scenario) == [("MON", "13:00", "14:15")]
        assert "english_access_delta" not in report


@english
@rule
def test_availability_single_session_takes_the_v_neutral_cell(
    code: str, rule_on: bool, repair_scope, monkeypatch
) -> None:
    """Dr Time may not teach on TUE, where C1 meets. The legal cells are tried
    SUN 09:00 (V +20), SUN 13:00 (+60), SUN 16:00 (0), ...; the stand-in score
    calls each no worse than the start. Rule on: SUN 16:00. Rule off: SUN 09:00
    (the first, by the early break), as at 5a642c6.

    Mutations: drop V from the single-session key; break early on the score."""
    from core.services.instructor_availability import KIND_UNAVAILABLE
    from tests.test_instructor_availability_engine import _av, _inject

    slots = _slots(("13:00", "14:15"), ("09:00", "10:15"), ("16:00", "17:15"))
    plan = _english_rows(code) + [("C1", "S1", [("TUE", "16:00", "17:15")], "Dr Time", False)]
    scenario, teachers = _board(f"time {code}", plan, slots=slots, seats={code: 10, "C1": 40})
    _inject(monkeypatch, _av((teachers["Dr Time"].pk, KIND_UNAVAILABLE, ("TUE",), 0, 24 * 60)))
    repair_scope(code, _gap_by_c1_start((TUE, 960)))
    with override_settings(TIMETABLE_ENGLISH_ACCESS_RULE=rule_on):
        report = repair.repair_instructor_availability(scenario.id)
    assert report["remaining_violations"] == 0 and len(report["repaired"]) == 1
    if rule_on:
        assert _c1_cells(scenario) == [("SUN", "16:00", "17:15")]
        assert report["english_access_delta"] == 0
    else:
        assert _c1_cells(scenario) == [("SUN", "09:00", "10:15")]
        assert "english_access_delta" not in report


# ── D.18: a coordinated clash choice never raises V ─────────────────────────


@english
@rule
def test_safe_clash_choice_refuses_a_v_rise(code: str, rule_on: bool, repair_scope) -> None:
    """Priority on: the coordinated search tries C1's same-day slots. SUN
    14:45-16:00 keeps the teacher's week (no idle) but is in the PM window
    (V 0 -> 60); SUN 17:15-18:30 keeps it too and is beside English. Rule on:
    the V rise is refused, C1 goes to 17:15. Rule off: 14:45, as at 5a642c6.

    Mutation: drop the V check of _safe_choices."""
    slots = _slots(("16:00", "17:15"), ("14:45", "16:00"), ("17:15", "18:30"))
    scenario = _sunday_clash(code, slots)
    repair_scope(code, _flat, priority=True)
    with override_settings(TIMETABLE_ENGLISH_ACCESS_RULE=rule_on):
        report = repair.repair_instructor_clashes(scenario.id)
    assert report["remaining_clashes"] == 0
    assert [row["instructor_safe"] for row in report["repaired"]] == [True]
    assert report["instructor_before"] == report["instructor_after"]
    if rule_on:
        assert _c1_cells(scenario) == [("SUN", "17:15", "18:30")]
        assert report["english_access_delta"] == 0
    else:
        assert _c1_cells(scenario) == [("SUN", "14:45", "16:00")]
        assert "english_access_delta" not in report


@english
@rule
def test_safe_clash_choice_takes_the_least_v_rise_when_every_safe_choice_raises_v(
    code: str, rule_on: bool, repair_scope
) -> None:
    """Priority on. Dr Clash teaches G (locked, SUN 09:00) and F (locked, SUN
    16:00), and C1 at SUN 16:00 clashes with F. The teacher-safe choices are SUN
    14:45 (PM window, V 0 -> 60, tried first) and SUN 10:15 (AM window, V 0 ->
    20); every other day costs the teacher a working day or breaks the cap.
    Every safe choice raises V, and a clash fix is never refused for V (the hard
    rule wins): the least rise, SUN 10:15, is taken, still instructor-safe, and
    recorded (english_access_raised and english_access_delta 20). A second clash
    on MON (C2, which no student takes, against F2) is then fixed at MON 14:45
    with V level at 20: no further rise is recorded. Rule off: SUN 14:45, the
    first safe choice, as at 5a642c6.

    Mutations: refuse every V-raising safe choice (the old D.18: the hard
    fallback then moves C1 to another day); take the first V-raising choice
    instead of the least; drop the record; measure the second fix's rise from
    the pass start instead of the board in hand."""
    slots = _slots(("16:00", "17:15"), ("14:45", "16:00"), ("10:15", "11:30"))
    plan = _english_rows(code) + [
        ("G", "S1", [("SUN", "09:00", "10:15")], "Dr Clash", True),
        ("F", "S1", [("SUN", "16:00", "17:15")], "Dr Clash", True),
        ("C1", "S1", [("SUN", "16:00", "17:15")], "Dr Clash", False),
        ("G2", "S1", [("MON", "09:00", "10:15")], "Dr Clash", True),
        ("F2", "S1", [("MON", "16:00", "17:15")], "Dr Clash", True),
        ("C2", "S1", [("MON", "16:00", "17:15")], "Dr Clash", False),
    ]
    scenario = _board(f"safe rise {code}", plan, slots=slots, seats={code: 10, "C1": 40})[0]
    repair_scope(code, _flat, priority=True)
    with override_settings(TIMETABLE_ENGLISH_ACCESS_RULE=rule_on):
        report = repair.repair_instructor_clashes(scenario.id)
    assert report["remaining_clashes"] == 0
    assert [(row["section"], row["to"], row["instructor_safe"]) for row in report["repaired"]] == [
        ("C1 S1", "SUN 10:15" if rule_on else "SUN 14:45", True),
        ("C2 S1", "MON 14:45", True),
    ]
    if rule_on:
        assert _c1_cells(scenario) == [("SUN", "10:15", "11:30")]
        assert (report["english_access_raised"], report["english_access_delta"]) == (20, 20)
    else:
        assert _c1_cells(scenario) == [("SUN", "14:45", "16:00")]
        assert "english_access_raised" not in report and "english_access_delta" not in report


@english
@rule
def test_safe_clash_choice_takes_a_v_neutral_choice_on_a_board_that_already_has_v(
    code: str, rule_on: bool, repair_scope
) -> None:
    """Priority on, the board starts at V = 60: C1 clashes with F (locked) at SUN
    14:45, in the PM window (English is locked, so the optional bundle search
    cannot lower V first). The first teacher-safe choice, SUN 13:30, keeps C1 in
    the window (V stays 60: no rise against the board in hand), so it is taken
    at once, as with the rule off; SUN 16:00 (V 0) is never needed. Nothing is
    recorded as raised.

    Mutation: compare a safe choice's V with 0 instead of the board in hand's
    (13:30 then reads as a rise and 16:00 is taken)."""
    slots = _slots(("14:45", "16:00"), ("13:30", "14:45"), ("16:00", "17:15"))
    plan = _english_rows(code, locked=True) + [
        ("F", "S1", [("SUN", "14:45", "16:00")], "Dr Clash", True),
        ("C1", "S1", [("SUN", "14:45", "16:00")], "Dr Clash", False),
    ]
    scenario = _board(f"safe level {code}", plan, slots=slots, seats={code: 10, "C1": 40})[0]
    repair_scope(code, _flat, priority=True)
    with override_settings(TIMETABLE_ENGLISH_ACCESS_RULE=rule_on):
        report = repair.repair_instructor_clashes(scenario.id)
    assert report["remaining_clashes"] == 0
    assert report["weekly_pattern_search"]["accepted"] == 0
    assert [row["instructor_safe"] for row in report["repaired"]] == [True]
    assert _c1_cells(scenario) == [("SUN", "13:30", "14:45")]
    if rule_on:
        assert (report["english_access_raised"], report["english_access_delta"]) == (0, 0)
        with override_settings(TIMETABLE_ENGLISH_ACCESS_RULE=True):
            assert _persisted_v(scenario, code) == 60


# ── D.15/D.20: the fixed-pattern keep path keeps an instructor fix, reports V ──


def _english_teacher_clash(code: str):
    """Dr Eng teaches the only English section (AM, 40 seats) and K at SUN
    11:45-13:00, which overlaps English's SUN meeting. C1 (40 seats, MON
    14:30-15:45) sits in the PM window: English in AM reads V = 0, in PM 80."""
    plan = [
        (code, "S1", AM_BUNDLE, "Dr Eng", False),
        ("K", "S1", [("SUN", "11:45", "13:00")], "Dr Eng", False),
        ("C1", "S1", [("MON", "14:30", "15:45")], None, False),
    ]
    slots = _slots(("09:00", "10:15"), ("14:30", "15:45"))
    return _board(f"eng clash {code}", plan, slots=slots, seats={code: 40, "C1": 40})[0]


def _english_cells(scenario, code: str) -> set[str]:
    return set(
        SectionPlacement.objects.filter(
            board__scenario=scenario, term_section__course_code=code
        ).values_list("start_time", flat=True)
    )


@english
@rule
def test_the_clash_keep_path_keeps_a_v_raising_fix_and_reports_it(
    code: str, rule_on: bool, repair_scope
) -> None:
    """The English bundle moves to PM because that removes the teacher's clash
    (the instructor rule wins), though V goes 0 -> 80 (the stand-in score is
    flat, so the hard positions are no worse). The rise is kept and reported:
    the bundle pass's english_access_delta and english_access_raised, the clash
    repair's english_access_delta, and record_mandatory_repair_english_access
    puts it under raised_by_mandatory_repairs. Rule off: the same move, nothing
    reported, as at 5a642c6.

    Mutations: veto the keep path on V; drop the raised count; drop the nested
    delta from the clash repair's report."""
    scenario = _english_teacher_clash(code)
    repair_scope(code, _flat, priority=True)
    with override_settings(TIMETABLE_ENGLISH_ACCESS_RULE=rule_on):
        report = repair.repair_instructor_clashes(scenario.id)
    assert _english_cells(scenario, code) == {"13:00"}
    weekly = report["weekly_pattern_search"]
    assert weekly["accepted"] == 1 and report["detected"] == []
    if not rule_on:  # the record's rule-off no-op: the next test
        assert set(weekly) == {"evaluated", "accepted"}
        assert "english_access_delta" not in report
        return
    assert (weekly["english_access_delta"], weekly["english_access_raised"]) == (80, 80)
    assert report["english_access_delta"] == 80
    result = {"instructor_clash_repair": report, "english_access": {"violations": 80}}
    with override_settings(TIMETABLE_ENGLISH_ACCESS_RULE=True):
        rises = repair.record_mandatory_repair_english_access(result)
    assert rises == {"instructor_clash_repair": 80}
    assert result["english_access"] == {
        "violations": 80,
        "raised_by_mandatory_repairs": {"instructor_clash_repair": 80},
    }


def test_record_mandatory_repair_english_access_keeps_only_rises() -> None:
    """Only a stage whose report says V rose is listed; a fall or a missing
    report is not; the record merges into an existing band; rule off: no write.

    Mutations: list falls; overwrite the band."""
    result = {
        "instructor_cap_repair": {"english_access_delta": 3},
        "instructor_clash_repair": {"english_access_delta": -2},
        "instructor_availability_repair": {"enabled": False},
        "english_access": {"violations": 5},
    }
    with override_settings(TIMETABLE_ENGLISH_ACCESS_RULE=True):
        assert repair.record_mandatory_repair_english_access(result) == {"instructor_cap_repair": 3}
    assert result["english_access"] == {
        "violations": 5,
        "raised_by_mandatory_repairs": {"instructor_cap_repair": 3},
    }
    fresh = {"instructor_availability_repair": {"english_access_delta": 1}}
    with override_settings(TIMETABLE_ENGLISH_ACCESS_RULE=False):
        assert repair.record_mandatory_repair_english_access(fresh) == {
            "instructor_availability_repair": 1
        }
    assert "english_access" not in fresh


# ── D.19: the availability bundle mode breaks equal counts by V ─────────────

MID = course_policy.WeeklyPattern(
    pattern_id="ENG_INTENSIVE_V1_MID",
    meetings=tuple(course_policy.WeeklyMeeting(day, 600, 780) for day in ENG_DAYS),
)
THREE_BUNDLES = course_policy.CourseMeetingPolicy(
    policy_id="ENG_INTENSIVE_V1",
    patterns=(*course_policy.ENGLISH_INTENSIVE_POLICY.patterns, MID),
)


@english
@rule
def test_the_bundle_mode_breaks_equal_broken_meeting_counts_by_v(
    code: str, rule_on: bool, repair_scope, monkeypatch
) -> None:
    """The English policy has two bundles, so a tie needs a third: the search
    is given AM, PM and MID (10:00-13:00, which the measure reads as AM). Dr Eng
    may not teach 09:00-10:00, so AM breaks four meetings and PM and MID none.
    C1 sits in the PM window: PM reads V = 80, MID 0. Rule on: MID (the lower V
    among equal counts). Rule off: PM (the first among equals), as at 5a642c6.

    Mutations: keep the first among equals with the rule on; prefer the higher V."""
    from core.services.instructor_availability import KIND_UNAVAILABLE
    from tests.test_instructor_availability_engine import _av, _inject

    plan = [
        (code, "S1", AM_BUNDLE, "Dr Eng", False),
        ("C1", "S1", [("MON", "14:30", "15:45")], None, False),
    ]
    slots = _slots(("09:00", "10:15"), ("14:30", "15:45"))
    scenario, teachers = _board(f"bundle {code}", plan, slots=slots, seats={code: 40, "C1": 40})
    _inject(monkeypatch, _av((teachers["Dr Eng"].pk, KIND_UNAVAILABLE, ENG_DAYS, 9 * 60, 10 * 60)))
    monkeypatch.setattr(
        fixed_pattern,
        "get_course_meeting_policy",
        lambda *keys: THREE_BUNDLES if course_policy.get_course_meeting_policy(*keys) else None,
    )
    persisted: list = []
    monkeypatch.setattr(
        v2,
        "persist_section_states_to_scenario",
        lambda _sid, sections: persisted.append(
            {
                s.section_id: sorted((m.day, m.start_min) for m in s.meetings)
                for s in sections.values()
            }
        ),
    )
    repair_scope(code)
    with override_settings(TIMETABLE_ENGLISH_ACCESS_RULE=rule_on):
        report = fixed_pattern.improve_fixed_course_patterns(scenario.id, repair_availability=True)
    assert report["accepted"] == 1 and len(persisted) == 1
    starts = {start for _day, start in persisted[0][f"{code}_S1"]}
    if rule_on:
        assert starts == {600}
        assert report["english_access_delta"] == 0
    else:
        assert starts == {780}
        assert "english_access_delta" not in report


@english
@rule
def test_the_availability_bundle_switch_reports_its_v_rise(
    code: str, rule_on: bool, repair_scope, monkeypatch
) -> None:
    """Dr Eng may not teach 09:00-10:00 on the English days, so the availability
    repair's bundle pass moves the English section from AM to PM (the real
    two-pattern policy; the teaching-time rule wins), though C1 sits in the PM
    window: V 0 -> 80. The bundle pass reports english_access_delta 80, and the
    availability repair's own english_access_delta (its moves plus the nested
    pass) is 80. Rule off: the same switch, no delta.

    Mutation: report the bundle pass's delta as 0."""
    from core.services.instructor_availability import KIND_UNAVAILABLE
    from tests.test_instructor_availability_engine import _av, _inject

    plan = [
        (code, "S1", AM_BUNDLE, "Dr Eng", False),
        ("C1", "S1", [("MON", "14:30", "15:45")], None, False),
    ]
    slots = _slots(("09:00", "10:15"), ("14:30", "15:45"))
    scenario, teachers = _board(f"switch {code}", plan, slots=slots, seats={code: 40, "C1": 40})
    _inject(monkeypatch, _av((teachers["Dr Eng"].pk, KIND_UNAVAILABLE, ENG_DAYS, 9 * 60, 10 * 60)))
    repair_scope(code)
    with override_settings(TIMETABLE_ENGLISH_ACCESS_RULE=rule_on):
        report = repair.repair_instructor_availability(scenario.id)
    assert _english_cells(scenario, code) == {"13:00"}
    weekly = report["weekly_pattern_search"]
    assert weekly["accepted"] == 1
    if rule_on:
        assert weekly["english_access_delta"] == 80
        assert report["english_access_delta"] == 80
        with override_settings(TIMETABLE_ENGLISH_ACCESS_RULE=True):
            assert _persisted_v(scenario, code) == 80
    else:
        assert "english_access_delta" not in weekly and "english_access_delta" not in report


@english
@rule
def test_the_bundle_mode_breaks_a_paid_tie_by_v(
    code: str, rule_on: bool, repair_scope, monkeypatch
) -> None:
    """The paid tier of the availability bundle mode: the instructor-week gate is
    made to refuse every bundle (a stand-in for the saved week), so the legal
    bundles PM and MID (both break no meeting and cost the same: nothing) are
    paid candidates with equal (cost, broken meetings). C1 sits in the PM
    window: PM reads V = 80, MID 0 (an off-pattern English section is not
    measured). Rule on: MID, the lower V. Rule off: PM, the first among equals,
    as at 5a642c6.

    Mutation: drop V from the paid tier's rank."""
    from core.services import timetable_optimisation_policy as policy_module
    from core.services.instructor_availability import KIND_UNAVAILABLE
    from tests.test_instructor_availability_engine import _av, _inject

    plan = [
        (code, "S1", AM_BUNDLE, "Dr Eng", False),
        ("C1", "S1", [("MON", "14:30", "15:45")], None, False),
    ]
    slots = _slots(("09:00", "10:15"), ("14:30", "15:45"))
    scenario, teachers = _board(f"paid {code}", plan, slots=slots, seats={code: 40, "C1": 40})
    _inject(monkeypatch, _av((teachers["Dr Eng"].pk, KIND_UNAVAILABLE, ENG_DAYS, 9 * 60, 10 * 60)))
    monkeypatch.setattr(
        fixed_pattern,
        "get_course_meeting_policy",
        lambda *keys: THREE_BUNDLES if course_policy.get_course_meeting_policy(*keys) else None,
    )
    refused: list[int] = []
    monkeypatch.setattr(
        policy_module, "week_move_breaks_gate", lambda *_args: refused.append(1) or True
    )
    persisted: list = []
    monkeypatch.setattr(
        v2,
        "persist_section_states_to_scenario",
        lambda _sid, sections: persisted.append(
            {
                s.section_id: sorted((m.day, m.start_min) for m in s.meetings)
                for s in sections.values()
            }
        ),
    )
    repair_scope(code)
    with override_settings(TIMETABLE_ENGLISH_ACCESS_RULE=rule_on):
        report = fixed_pattern.improve_fixed_course_patterns(scenario.id, repair_availability=True)
    assert report["accepted"] == 1 and len(persisted) == 1
    assert len(refused) == 2  # PM and MID: both refused, so the switch is paid
    starts = {start for _day, start in persisted[0][f"{code}_S1"]}
    assert starts == ({600} if rule_on else {780})


@english
@rule
def test_availability_paid_cells_are_ranked_by_v_first(
    code: str, rule_on: bool, repair_scope, monkeypatch
) -> None:
    """The paid tier of the single-session choice (inside the saved week, which
    refuses every rise in a teacher's idle): Dr Time may teach only on SUN and
    MON, where G and H (locked) meet 11:45-13:00. C1 (TUE 16:00, forbidden) can
    go to 09:00 (AM window, V +20) or 14:30 (PM window, V +60) on either day,
    each 90 idle minutes, the cheapest cost; the stand-in score prefers 14:30.
    Rule on: the paid cells are ranked by (V,) + score, so SUN 09:00. Rule off:
    SUN 14:30, as at 5a642c6.

    Mutation: rank the paid cells by the score alone."""
    from core.services.instructor_availability import KIND_UNAVAILABLE
    from core.services.timetable_optimisation_policy import saved_week_scope
    from tests.test_instructor_availability_engine import _av, _inject

    slots = _slots(("09:00", "10:15"), ("14:30", "15:45"), ("16:00", "17:15"), ("11:45", "13:00"))
    plan = _english_rows(code) + [
        ("G", "S1", [("SUN", "11:45", "13:00")], "Dr Time", True),
        ("H", "S1", [("MON", "11:45", "13:00")], "Dr Time", True),
        ("C1", "S1", [("TUE", "16:00", "17:15")], "Dr Time", False),
    ]
    scenario, teachers = _board(f"paid cell {code}", plan, slots=slots, seats={code: 10, "C1": 40})
    _inject(
        monkeypatch,
        _av((teachers["Dr Time"].pk, KIND_UNAVAILABLE, ("TUE", "WED", "THU"), 0, 24 * 60)),
    )

    def score_of(states):
        meeting = next(s for s in states if s.course_code == "C1").meetings[0]
        gap = 0 if meeting.day == TUE else {870: 1, 540: 2}.get(meeting.start_min, 5)
        return (0, 0, 0, 0, gap, 0)

    repair_scope(code, score_of)
    with override_settings(TIMETABLE_ENGLISH_ACCESS_RULE=rule_on), saved_week_scope():
        report = repair.repair_instructor_availability(scenario.id)
    assert report["remaining_violations"] == 0 and len(report["repaired"]) == 1
    assert report["repaired"][0]["cost"]["idle_minutes"] == {str(teachers["Dr Time"].pk): 90}
    if rule_on:
        assert _c1_cells(scenario) == [("SUN", "09:00", "10:15")]
        assert report["english_access_delta"] == 20
    else:
        assert _c1_cells(scenario) == [("SUN", "14:30", "15:45")]
