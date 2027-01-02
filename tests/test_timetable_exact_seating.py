"""Exact seat counts (``timetable_exact_seating``).

Checked three ways: against an independent per-student CP-SAT model on many
small random boards (same rules, a different formulation and solver), against
the panel's own greedy seating (the exact counts are never worse), and on
hand-made boards whose answers can be read off by eye.
"""

from __future__ import annotations

import random
from collections import Counter, defaultdict
from dataclasses import replace
from itertools import combinations
from time import perf_counter

import pytest
from django.test import override_settings
from ortools.math_opt.python import mathopt
from ortools.sat.python import cp_model

from core.services import timetable_exact_seating
from core.services.timetable_assignment_models import (
    RiskTier,
    SectionMeeting,
    SectionState,
    StudentAssignmentState,
    StudentProfile,
)
from core.services.timetable_exact_seating import (
    ExactSeatingUnavailable,
    exact_seat_counts,
    exact_seating,
)
from core.services.timetable_student_assignment import (
    assign_students_to_sections,
    build_sections_by_course,
    build_sections_by_id,
    decode_score,
    evaluate_assignability_lexicographic,
)

ENGLISH = "ENG102::ENGLISH_LANGUAGE_II"


def _sec(sid, course, meetings, cap, *, enrolled=0, reserve=0):
    return SectionState(
        section_id=sid,
        course_code=course,
        meetings=[SectionMeeting(day, start, end) for day, start, end in meetings],
        max_capacity=cap,
        reserve_capacity=reserve,
        current_enrollment=enrolled,
    )


def _student(sid, courses, tier=RiskTier.C):
    return StudentProfile(
        student_id=sid,
        department="X",
        recommended_courses=list(courses),
        risk_tier=tier,
        intra_tier_score=0.0,
    )


def _flags(*, tiered=True, tolerance=3, english_rule=True):
    return override_settings(
        TIMETABLE_TIERED_OBJECTIVE_ENABLED=tiered,
        TIMETABLE_TIERED_T2_TOLERANCE=tolerance,
        TIMETABLE_ENGLISH_ACCESS_RULE=english_rule,
    )


# ── an independent model: one 0/1 per (student, section), solved by CP-SAT ──


def _reference(sections, profiles, tiers, *, tolerance, english_rule, split=None):
    """Every goal's best value, goal after goal, from a per-student model.

    With ``split`` (unseated requests by course), it also checks that a seating
    with every goal at its best leaves out exactly that many of each course.
    """
    tiered = tiers is not None
    free = {s.section_id: s.max_capacity - s.current_enrollment for s in sections}
    by_course = defaultdict(list)
    for s in sections:
        if free[s.section_id] > 0:
            by_course[s.course_code].append(s)

    def clash(a, b):
        return any(ma.day == mb.day and ma.mask & mb.mask for ma in a.meetings for mb in b.meetings)

    def tier(course):
        return tiers.get(course, "T1")

    def tolerance_of(course):
        return 0 if english_rule and course.startswith("ENG10") else tolerance

    model = cp_model.CpModel()
    x = {}
    miss = {}
    for sid, profile in profiles.items():
        courses = sorted(set(profile.recommended_courses))
        for course in courses:
            picks = [
                x.setdefault((sid, s.section_id), model.new_bool_var(f"x_{sid}_{s.section_id}"))
                for s in by_course.get(course, [])
            ]
            model.add(sum(picks) <= 1)
            miss[sid, course] = 1 - sum(picks)
        options = [(c, s) for c in courses for s in by_course.get(c, [])]
        for (c1, s1), (c2, s2) in combinations(options, 2):
            if c1 != c2 and clash(s1, s2):
                model.add(x[sid, s1.section_id] + x[sid, s2.section_id] <= 1)
    for s in sections:
        seated = [v for (_sid, sec), v in x.items() if sec == s.section_id]
        if seated:
            model.add(sum(seated) <= free[s.section_id])

    def any_miss(sid, courses):
        flag = model.new_bool_var(f"any_{sid}_{len(courses)}")
        for course in courses:
            model.add(flag >= miss[sid, course])
        return flag

    goals = {}
    if tiered:
        goals["high_risk"] = sum(
            any_miss(sid, [c for c in set(p.recommended_courses) if tier(c) in ("T1", "T2")])
            for sid, p in profiles.items()
            if p.risk_tier == RiskTier.A
        )
        goals["t1"] = sum(m for (_sid, c), m in miss.items() if tier(c) == "T1")
        overs = []
        for course in sorted({c for (_sid, c) in miss if tier(c) == "T2"}):
            over = model.new_int_var(0, len(profiles), f"over_{course}")
            model.add(
                over >= sum(m for (_s, c), m in miss.items() if c == course) - tolerance_of(course)
            )
            overs.append(over)
        goals["t2_over"] = sum(overs)
    else:
        goals["tier_a_students"] = sum(
            any_miss(sid, list(set(p.recommended_courses)))
            for sid, p in profiles.items()
            if p.risk_tier == RiskTier.A
        )
        goals["students"] = sum(
            any_miss(sid, list(set(p.recommended_courses))) for sid, p in profiles.items()
        )
    goals["total"] = sum(miss.values())

    solver = cp_model.CpSolver()
    solver.parameters.num_workers = 1
    solver.parameters.max_time_in_seconds = 30
    best = {}
    for name, expr in goals.items():
        if isinstance(expr, int):
            best[name] = expr
            continue
        model.minimize(expr)
        assert solver.solve(model) == cp_model.OPTIMAL
        best[name] = round(solver.objective_value)
        model.add(expr <= best[name])
    if split is not None:
        wanted = sorted({c for (_sid, c) in miss})
        assert set(split) <= set(wanted), "a course nobody wants"
        for course in wanted:
            left = sum(m for (_sid, c), m in miss.items() if c == course)
            if isinstance(left, int):  # no free section: every request is out
                assert left == split.get(course, 0), course
            else:
                model.add(left == split.get(course, 0))
        assert solver.solve(model) in (cp_model.OPTIMAL, cp_model.FEASIBLE), "no best seating"
    return best


def _check_courses(got):
    """The answer's ``courses``: by key, each above 0, adding up to the total."""
    courses = got["courses"]
    assert list(courses) == sorted(courses)
    assert all(isinstance(n, int) and n > 0 for n in courses.values())
    assert sum(courses.values()) == got["total"]


COURSES = ["CS101::A", "CS102::B", "MATH201::C", "STAT103::D", ENGLISH]


def _random_board(seed):
    """A small, clash-heavy board: 2-5 courses, 1-3 sections each, 2-7 students."""
    rng = random.Random(seed)
    courses = rng.sample(COURSES, rng.randint(2, 5))
    sections = []
    for course in courses:
        if rng.random() < 0.1:
            continue  # wanted, but no section at all
        for k in range(rng.randint(1, 3)):
            meetings = []
            for _ in range(rng.randint(1, 2)):
                day, start = rng.randint(0, 2), 480 + 30 * rng.randint(0, 6)
                meetings.append((day, start, start + rng.choice([50, 75, 100])))
            cap = rng.randint(0, 3)
            enrolled = rng.randint(0, cap) if rng.random() < 0.2 else 0
            sections.append(_sec(f"{course}_S{k + 1}", course, meetings, cap, enrolled=enrolled))
    profiles = {}
    for i in range(rng.randint(2, 7)):
        wanted = rng.sample(courses, rng.randint(1, min(4, len(courses))))
        if rng.random() < 0.1:
            wanted.append("GS999::NO_SECTION")
        sid = f"s{i:02d}"
        profiles[sid] = _student(sid, wanted, rng.choice(list(RiskTier)))
    tiers = {
        c: rng.choice(["T1", "T2", "T3"])
        for c in [*courses, "GS999::NO_SECTION"]
        if rng.random() < 0.85  # the rest fall back to T1, as in the evaluator
    }
    return sections, profiles, tiers, rng.randint(0, 2), rng.random() < 0.5


@pytest.mark.parametrize("seed", range(60))
def test_tiered_counts_match_an_independent_per_student_model(seed):
    sections, profiles, tiers, tolerance, english_rule = _random_board(seed)
    with _flags(tolerance=tolerance, english_rule=english_rule):
        got = exact_seat_counts(sections, profiles, tiers)
    _check_courses(got)
    want = _reference(
        sections,
        profiles,
        tiers,
        tolerance=tolerance,
        english_rule=english_rule,
        split=got["courses"],
    )
    assert got["goals"] == want
    required = want["t1"] + want["t2_over"]
    assert (got["high_risk"], got["required"], got["flexible"], got["total"]) == (
        want["high_risk"],
        required,
        want["total"] - required,
        want["total"],
    )


def _crowded_board(seed, fewest, most):
    """``_random_board`` plus more students on its courses: crowded boards whose
    linear relaxation is often fractional, so the integer step must do the work."""
    rng = random.Random(seed)
    sections, profiles, tiers, tolerance, english_rule = _random_board(seed)
    courses = sorted({s.course_code for s in sections}) or ["CS101::A"]
    for i in range(rng.randint(fewest, most)):
        sid = f"w{i:02d}"
        wanted = rng.sample(courses, rng.randint(1, min(3, len(courses))))
        profiles[sid] = _student(sid, wanted, rng.choice(list(RiskTier)))
    return sections, profiles, tiers, tolerance, english_rule


# Seeds 24, 34, 187 (4-8 more students) and 73, 387 (8-14) are boards where an
# integer step that forgot the goals already held gives a wrong answer.
CROWDED = sorted(
    {(4, 8, seed) for seed in (24, 34, 187, *range(30))}
    | {(8, 14, seed) for seed in (73, 387, *range(30))}
)


@pytest.mark.parametrize(("fewest", "most", "seed"), CROWDED)
def test_crowded_boards_match_an_independent_per_student_model(fewest, most, seed):
    sections, profiles, tiers, tolerance, english_rule = _crowded_board(seed, fewest, most)
    with _flags(tolerance=tolerance, english_rule=english_rule):
        got = exact_seat_counts(sections, profiles, tiers)
    _check_courses(got)
    assert got["goals"] == _reference(
        sections,
        profiles,
        tiers,
        tolerance=tolerance,
        english_rule=english_rule,
        split=got["courses"],
    )


@pytest.mark.parametrize("seed", range(30))
def test_legacy_counts_match_an_independent_per_student_model(seed):
    sections, profiles, _tiers, _tolerance, _english = _random_board(1000 + seed)
    with _flags(tiered=False):
        got = exact_seat_counts(sections, profiles, None)
    _check_courses(got)
    want = _reference(
        sections, profiles, None, tolerance=0, english_rule=False, split=got["courses"]
    )
    assert got["layout"] == "legacy"
    assert got["goals"] == want
    assert got["total"] == want["total"]


def sections_copy(sections):
    return [
        _sec(
            s.section_id,
            s.course_code,
            [(m.day, m.start_min, m.end_min) for m in s.meetings],
            s.max_capacity,
            enrolled=s.current_enrollment,
            reserve=s.reserve_capacity,
        )
        for s in sections
    ]


def _greedy(sections, profiles, tiers):
    """The panel's own seating and its decoded score."""
    by_id = build_sections_by_id(sections)
    states, _ = assign_students_to_sections(
        profiles, by_id, build_sections_by_course(by_id), {}, course_tiers=tiers
    )
    score = evaluate_assignability_lexicographic(states, profiles, by_id, None, tiers)
    return states, decode_score(score)


@pytest.mark.parametrize("seed", range(40))
def test_never_worse_than_the_panels_greedy_seating_and_the_hint_changes_nothing(seed):
    tiered = seed % 2 == 0
    sections, profiles, tiers, tolerance, english_rule = _random_board(2000 + seed)
    tiers = tiers if tiered else None
    with _flags(tiered=tiered, tolerance=tolerance, english_rule=english_rule):
        states, score = _greedy(sections_copy(sections), profiles, tiers)
        plain = exact_seat_counts(sections, profiles, tiers)
        hinted = exact_seat_counts(sections, profiles, tiers, hint=states)
    assert hinted["goals"] == plain["goals"]
    if tiered:
        greedy = (
            score["highrisk_unresolved"],
            score["t1_unresolved"],
            score["t2_unresolved_over_tol"],
            score["unresolved_courses"],
        )
    else:
        greedy = (
            score["unresolved_tier_a"],
            score["blocked_students"],
            score["unresolved_courses"],
        )
    assert tuple(plain["goals"].values()) <= greedy


def test_beats_the_greedy_where_a_first_come_seat_blocks_a_later_student():
    # X has a seat on Sunday and one on Monday; Y meets only on Monday. The
    # at-risk student, seated first, takes X's Sunday seat (lowest section id),
    # which leaves the other student X on Monday against Y: one unseated. The
    # best seating gives the at-risk student Monday and seats everyone.
    sections = [
        _sec("X_S1", "X::A", [(0, 540, 615)], 1),
        _sec("X_S2", "X::A", [(1, 540, 615)], 1),
        _sec("Y_S1", "Y::B", [(1, 540, 615)], 1),
    ]
    profiles = {
        "a": _student("a", ["X::A"], RiskTier.A),
        "b": _student("b", ["X::A", "Y::B"]),
    }
    tiers = {"X::A": "T1", "Y::B": "T1"}
    with _flags():
        _states, score = _greedy(sections_copy(sections), profiles, tiers)
        exact = exact_seat_counts(sections, profiles, tiers)
    assert score["unresolved_courses"] == 1
    assert (exact["high_risk"], exact["required"], exact["total"]) == (0, 0, 0)
    assert exact["courses"] == {}


def _crowd(course, n, tier=RiskTier.C):
    return {f"{course[:3]}{i}": _student(f"{course[:3]}{i}", [course], tier) for i in range(n)}


@pytest.mark.parametrize(
    ("course", "english_rule", "required", "flexible"),
    [
        ("STAT103::D", True, 1, 3),  # 4 unseated, tolerance 3: one over
        (ENGLISH, True, 4, 0),  # English tolerates none under the English rule
        (ENGLISH, False, 1, 3),  # ... and the global tolerance without it
    ],
)
def test_t2_requests_over_the_tolerance_are_required(course, english_rule, required, flexible):
    sections = [_sec("S1", course, [(0, 540, 615)], 1)]
    with _flags(tolerance=3, english_rule=english_rule):
        got = exact_seat_counts(sections, _crowd(course, 5), {course: "T2"})
    assert (got["required"], got["flexible"], got["total"]) == (required, flexible, 4)
    assert got["courses"] == {course: 4}


def test_a_high_risk_student_counts_once_and_t3_never_makes_them_high_risk():
    sections = [
        _sec("A1", "A::A", [(0, 540, 615)], 1),
        _sec("B1", "B::B", [(0, 540, 615)], 1),
        _sec("C1", "C::C", [(0, 540, 615)], 1),
        _sec("G1", "G::G", [(2, 540, 615)], 0),  # a gen-ed with no free seat
    ]
    profiles = {
        "r": _student("r", ["A::A", "B::B", "C::C"], RiskTier.A),
        "g": _student("g", ["G::G"], RiskTier.A),
    }
    with _flags():
        got = exact_seat_counts(
            sections, profiles, {"A::A": "T1", "B::B": "T1", "C::C": "T1", "G::G": "T3"}
        )
    # r keeps one of three clashing T1 courses: 2 T1 misses, one high-risk student.
    assert got["goals"] == {"high_risk": 1, "t1": 2, "t2_over": 0, "total": 3}
    # Which one r keeps is the seating's own choice: only the shape is fixed.
    courses = dict(got["courses"])
    assert courses.pop("G::G") == 1
    assert sorted(courses.values()) == [1, 1] and set(courses) < {"A::A", "B::B", "C::C"}


def test_courses_with_no_free_seat_are_unseated_and_untiered_courses_count_as_t1():
    sections = [
        _sec("F1", "F::FULL", [(0, 540, 615)], 2, enrolled=2),  # no free seat left
        _sec("K1", "K::KEPT", [(1, 540, 615)], 5),
    ]
    profiles = {
        "a": _student("a", ["F::FULL", "K::KEPT", "N::NONE"], RiskTier.A),
        "c": _student("c", ["N::NONE"]),
    }
    with _flags():
        got = exact_seat_counts(sections, profiles, {"K::KEPT": "T3"})
    # F and N are always unseated, and both fall back to T1.
    assert got["goals"] == {"high_risk": 1, "t1": 3, "t2_over": 0, "total": 3}
    assert got["courses"] == {"F::FULL": 1, "N::NONE": 2}


def test_a_section_meeting_over_itself_can_still_be_taken():
    # Like COE332 S3 on live scenario 71: its own lecture and lab overlap on one
    # day. The greedy never checks a section against itself, and neither does this.
    sections = [_sec("L1", "L::LAB", [(3, 1060, 1160), (3, 1125, 1200)], 2)]
    profiles = {"a": _student("a", ["L::LAB"]), "b": _student("b", ["L::LAB"])}
    with _flags():
        got = exact_seat_counts(sections, profiles, {"L::LAB": "T1"})
        _states, score = _greedy(sections_copy(sections), profiles, {"L::LAB": "T1"})
    assert got["total"] == 0
    assert score["unresolved_courses"] == 0


def test_sections_meeting_at_the_same_times_add_up_their_seats():
    same = [(0, 540, 615), (2, 540, 615)]
    sections = [
        _sec("T_S1", "T::TWIN", same, 1),
        _sec("T_S2", "T::TWIN", same, 1),
        _sec("T_S3", "T::TWIN", [(1, 540, 615)], 1),
        _sec("O_S1", "O::OTHER", [(1, 540, 615)], 3),
    ]
    profiles = {sid: _student(sid, ["T::TWIN", "O::OTHER"]) for sid in "abc"}
    with _flags():
        got = exact_seat_counts(sections, profiles, {"T::TWIN": "T1", "O::OTHER": "T1"})
    # The two Sunday/Tuesday twins seat two students beside O on Monday; the
    # third student's T must be the Monday section, which clashes with O.
    assert got["goals"]["total"] == 1


def test_it_refuses_rather_than_guesses():
    sections = [
        _sec("A1", "A::A", [(0, 540, 615)], 1),
        _sec("A2", "A::A", [(1, 540, 615)], 1),
        _sec("B1", "B::B", [(0, 540, 615)], 1),
    ]
    profiles = {sid: _student(sid, ["A::A", "B::B"]) for sid in "abc"}
    tiers = {"A::A": "T1", "B::B": "T1"}
    with _flags():
        with pytest.raises(ExactSeatingUnavailable) as too_large:
            exact_seat_counts(sections, profiles, tiers, max_weeks=1)
        with pytest.raises(ExactSeatingUnavailable) as late:
            exact_seat_counts(sections, profiles, tiers, time_limit=0.0)
    assert (too_large.value.reason, late.value.reason) == ("too_large", "out_of_time")


def test_a_solve_stopped_by_its_time_limit_is_out_of_time_and_any_other_stop_not_proven():
    from types import SimpleNamespace

    from ortools.math_opt.python import mathopt

    def stopped(reason, limit):
        return SimpleNamespace(termination=SimpleNamespace(reason=reason, limit=limit))

    timed = timetable_exact_seating._ended(
        stopped(mathopt.TerminationReason.NO_SOLUTION_FOUND, mathopt.Limit.TIME), "LP", mathopt
    )
    other = timetable_exact_seating._ended(
        stopped(mathopt.TerminationReason.NUMERICAL_ERROR, None), "integer step", mathopt
    )
    assert (timed.reason, str(timed)) == ("out_of_time", "LP ended NO_SOLUTION_FOUND")
    assert (other.reason, str(other)) == ("not_proven", "integer step ended NUMERICAL_ERROR")


def test_the_week_guard_counts_the_weeks_of_every_group():
    """Two groups want the same two courses (one student is high-risk, so they count apart):
    one listing of 4 weeks, but 8 columns, and the guard counts the columns."""
    sections = [_sec("A1", "A::A", [(0, 540, 615)], 5), _sec("B1", "B::B", [(1, 540, 615)], 5)]
    profiles = {
        "a": _student("a", ["A::A", "B::B"], RiskTier.A),
        "c": _student("c", ["A::A", "B::B"]),
    }
    tiers = {"A::A": "T1", "B::B": "T1"}
    with _flags():
        assert exact_seat_counts(sections, profiles, tiers, max_weeks=8)["weeks"] == 8
        with pytest.raises(ExactSeatingUnavailable, match="more than 7 weeks") as refused:
            exact_seat_counts(sections, profiles, tiers, max_weeks=7)
    assert refused.value.reason == "too_large"


def test_the_time_limit_holds_while_weeks_are_listed():
    """Seven courses of three sections that never clash: 4**7 = 16,384 weeks for one student.
    Out of time, the listing itself stops, before any solver runs."""
    sections = [
        _sec(f"C{c}S{k}", f"C{c}::X", [(k, 480 + 90 * c, 555 + 90 * c)], 1)
        for c in range(7)
        for k in range(3)
    ]
    profiles = {"a": _student("a", [f"C{c}::X" for c in range(7)])}
    tiers = {f"C{c}::X": "T1" for c in range(7)}
    with _flags():
        assert exact_seat_counts(sections, profiles, tiers)["weeks"] == 4**7
        with pytest.raises(ExactSeatingUnavailable, match="out of time listing weeks") as late:
            exact_seat_counts(sections, profiles, tiers, time_limit=0.0)
    assert late.value.reason == "out_of_time"


def _triangle():
    """Three high-risk students who each want two of three one-seat courses: the LP seats 1.5
    of them fully, so the integer step runs; the best whole seating leaves 2 students short."""
    sections = [
        _sec("A1", "A::A", [(0, 540, 615)], 1),
        _sec("B1", "B::B", [(1, 540, 615)], 1),
        _sec("C1", "C::C", [(2, 540, 615)], 1),
    ]
    profiles = {
        "a": _student("a", ["A::A", "B::B"], RiskTier.A),
        "b": _student("b", ["B::B", "C::C"], RiskTier.A),
        "c": _student("c", ["A::A", "C::C"], RiskTier.A),
    }
    return sections, profiles


def _two_triangles():
    """Two triangles side by side: the LP leaves 1.5 + 1.5 = 3 students short, a whole number
    that no whole seating reaches (2 + 2), so the target has to rise from 3 to 4."""
    sections, profiles = _triangle()
    sections += [_sec(f"{c}1", f"{c}::{c}", [(day, 700, 775)], 1) for day, c in enumerate("DEF")]
    for sid, wants in (("d", "DE"), ("e", "EF"), ("f", "DF")):
        profiles[sid] = _student(sid, [f"{c}::{c}" for c in wants], RiskTier.A)
    return sections, profiles


def _searching(monkeypatch, *, nothing_for):
    """The integer search, finding nothing for the goals in ``nothing_for`` (solver trouble);
    like the real one, it refuses once out of time."""
    real = timetable_exact_seating._Solver._mip

    def search(solver, keep, goal, target, *, presolve=True):
        if goal not in nothing_for:
            return real(solver, keep, goal, target, presolve=presolve)
        solver._remaining()
        return None

    monkeypatch.setattr(timetable_exact_seating._Solver, "_mip", search)


def test_an_integer_search_that_finds_nothing_stops_at_the_known_seating(monkeypatch):
    """Were the integer search to find nothing, the target stops at a seating already known
    and the call refuses at once instead of running out its time: for the first goal that is
    everyone on their all-skip week (3 students short), for a later one the last goal's best
    seating (2 short), never everyone unseated again."""
    sections, profiles = _triangle()
    with _flags(tiered=False):
        assert exact_seat_counts(sections, profiles, None)["goals"] == {
            "tier_a_students": 2,
            "students": 2,
            "total": 3,
        }
        with monkeypatch.context() as patch:
            _searching(patch, nothing_for={"tier_a_students"})
            with pytest.raises(
                ExactSeatingUnavailable, match="^tier_a_students: no whole answer up to 3$"
            ):
                exact_seat_counts(sections, profiles, None, time_limit=5.0)
        _searching(monkeypatch, nothing_for={"students"})
        with pytest.raises(
            ExactSeatingUnavailable, match="^students: no whole answer up to 2$"
        ) as trouble:
            exact_seat_counts(sections, profiles, None, time_limit=5.0)
    assert trouble.value.reason == "not_proven"


def test_the_integer_target_may_reach_the_known_seatings_value():
    """The cap's edge: when the search finds nothing below the known seating's value (3) but
    an answer worth exactly 3, that answer is taken, not refused."""
    import numpy as np

    sections, profiles = _triangle()
    rules = timetable_exact_seating._rules(None)
    board = timetable_exact_seating._fold_sections(sections)
    groups = timetable_exact_seating._group_students(profiles, board, rules)
    deadline = timetable_exact_seating.perf_counter() + 60.0
    cols = timetable_exact_seating._list_weeks(groups, board, rules, 1000, deadline)
    solver = timetable_exact_seating._Solver(groups, cols, board, rules, deadline)
    answer = {cols.empty[0]: 1}
    tried = []

    def search(keep, goal, target, *, presolve=True):
        tried.append((target, presolve))
        return (3, answer) if target == 3 else None

    solver._mip = search
    rc = np.zeros(len(cols.group))
    assert solver._integer_step("total", {}, rc, 1.5, 2, 3) == (3, answer)
    assert tried == [(2, True), (2, True), (2, True), (2, False), (3, True)]


@pytest.mark.parametrize(
    "board",
    [_triangle, _two_triangles, (4, 8, 24), (8, 14, 73)],
    ids=["triangle", "two triangles", "crowded 24", "crowded 73"],
)
def test_a_none_of_highs_presolve_never_raises_the_proven_best(monkeypatch, board):
    """HiGHS's presolve can say "none" of a set that holds an answer. Were it to say so
    every time, the counts would still be the best there are: before the target is raised
    the question is asked again without presolve. Mutations: no second question; the second
    question with presolve on; presolve not switched off at the solver."""
    if callable(board):
        (sections, profiles), tiers, flags = board(), None, {"tiered": False}
    else:
        fewest, most, seed = board
        sections, profiles, tiers, tolerance, english = _crowded_board(seed, fewest, most)
        flags = {"tolerance": tolerance, "english_rule": english}
    real, real_solve, asked, reached = timetable_exact_seating._Solver._mip, mathopt.solve, [], []

    def search(solver, keep, goal, target, *, presolve=True):
        asked.append(presolve)
        return None if presolve else real(solver, keep, goal, target, presolve=False)

    def solve(model, solver, *args, params=None, **kwargs):
        reached.append(dict(params.highs.string_options))
        return real_solve(model, solver, *args, params=params, **kwargs)

    with _flags(**flags):
        best = exact_seat_counts(sections, profiles, tiers)
        monkeypatch.setattr(timetable_exact_seating._Solver, "_mip", search)
        monkeypatch.setattr(mathopt, "solve", solve)
        again = exact_seat_counts(sections, profiles, tiers)
    assert again["goals"] == best["goals"]
    assert False in asked and reached
    assert all(options == {"presolve": "off"} for options in reached)


def test_highs_is_asked_without_presolve_only_after_a_none(monkeypatch):
    """It takes about twice the time, so it is asked only where a "none" would raise the
    target: on the two triangles once for each of the first two goals, at 3. Mutations: ask it
    after the "none" of the first two searches too, which only widen the set of weeks; switch
    presolve off in every question."""
    real, real_solve = timetable_exact_seating._Solver._mip, mathopt.solve
    heard, reached = [], Counter()

    def search(solver, keep, goal, target, *, presolve=True):
        got = real(solver, keep, goal, target, presolve=presolve)
        heard.append((goal, target, presolve, got and got[0]))
        return got

    def solve(model, solver, *args, params=None, **kwargs):
        reached[params.highs.string_options.get("presolve", "on")] += 1
        return real_solve(model, solver, *args, params=params, **kwargs)

    monkeypatch.setattr(timetable_exact_seating._Solver, "_mip", search)
    monkeypatch.setattr(mathopt, "solve", solve)
    sections, profiles = _two_triangles()
    with _flags(tiered=False):
        goals = exact_seat_counts(sections, profiles, None)["goals"]
    assert goals == {"tier_a_students": 4, "students": 4, "total": 6}
    rises = [(3, True, None)] * 3 + [(3, False, None), (4, True, 4)]
    assert heard == [
        *(("tier_a_students", *one) for one in rises),
        *(("students", *one) for one in rises),
        ("total", 6, True, None),
        ("total", 6, True, 6),
    ]
    assert reached["off"] == 2 and reached["on"] >= 3 and len(reached) == 2
    heard.clear()
    for fewest, most, seed in ((4, 8, 24), (4, 8, 27), (8, 14, 73)):
        sections, profiles, tiers, tolerance, english = _crowded_board(seed, fewest, most)
        with _flags(tolerance=tolerance, english_rule=english):
            exact_seat_counts(sections, profiles, tiers)
    assert len(heard) >= 5 and all(presolve for _goal, _target, presolve, _got in heard)


def test_the_answer_has_the_panels_shape():
    sections = [_sec("A1", "A::A", [(0, 540, 615)], 1)]
    profiles = {"a": _student("a", ["A::A"]), "b": _student("b", ["A::A"])}
    with _flags():
        tiered = exact_seat_counts(sections, profiles, {"A::A": "T1"})
    with _flags(tiered=False):
        legacy = exact_seat_counts(sections, profiles, None)
    assert {
        k: tiered[k] for k in ("assessed", "layout", "high_risk", "required", "flexible", "total")
    } == {
        "assessed": True,
        "layout": "tiered",
        "high_risk": 0,
        "required": 1,
        "flexible": 0,
        "total": 1,
    }
    assert {k: legacy[k] for k in ("assessed", "layout", "total")} == {
        "assessed": True,
        "layout": "legacy",
        "total": 1,
    }
    assert "high_risk" not in legacy
    assert tiered["courses"] == legacy["courses"] == {"A::A": 1}
    assert tiered["weeks"] >= 1 and tiered["seconds"] >= 0


# ── the seating itself (``exact_seating``, the workspace's Best seating) ──


def _clash(first, second):
    return any(a.day == b.day and a.mask & b.mask for a in first.meetings for b in second.meetings)


def _check_seating(got, sections, profiles, tiers, *, tolerance=0, english_rule=False):
    """``exact_seating``'s seating, checked from scratch: every student listed,
    only courses they want, each in a section of that course with a free seat,
    never two courses at once; and what it leaves unseated is the answer's
    ``courses``, with every goal at the answer's proven value."""
    by_id = {section.section_id: section for section in sections}
    seating = got["seating"]
    assert set(seating) == set(profiles)
    load, unseated, goals = Counter(), Counter(), Counter()

    def tier(course):
        return (tiers or {}).get(course, "T1")

    for student_id, seats in seating.items():
        wanted = set(profiles[student_id].recommended_courses)
        assert set(seats) <= wanted, student_id
        for course, section_id in seats.items():
            assert by_id[section_id].course_code == course, (student_id, section_id)
            load[section_id] += 1
        for first, second in combinations(sorted(seats.values()), 2):
            assert not _clash(by_id[first], by_id[second]), (student_id, first, second)
        missed = sorted(wanted - set(seats))
        unseated.update(missed)
        tier_a = profiles[student_id].risk_tier == RiskTier.A
        if tiers is not None:
            goals["high_risk"] += tier_a and any(tier(c) in ("T1", "T2") for c in missed)
            goals["t1"] += sum(tier(c) == "T1" for c in missed)
        else:
            goals["tier_a_students"] += tier_a and bool(missed)
            goals["students"] += bool(missed)
        goals["total"] += len(missed)
    for section_id, seated in load.items():
        section = by_id[section_id]
        assert seated <= section.max_capacity - section.current_enrollment, section_id
    assert dict(unseated) == got["courses"]
    if tiers is not None:
        goals["t2_over"] = sum(
            max(0, n - (0 if english_rule and c.startswith("ENG10") else tolerance))
            for c, n in unseated.items()
            if tier(c) == "T2"
        )
    assert {goal: goals[goal] for goal in got["goals"]} == got["goals"]


@pytest.mark.parametrize("seed", range(40))
def test_the_seating_is_one_that_gives_the_proven_counts(seed):
    """The answer is ``exact_seat_counts``' own, and its seating reaches it:
    checked from scratch, with the greedy's seating as the hint or without.
    Mutations: skip a week's students; drop the twin unfolding's seat count;
    seat a student in the hint's section whatever its week."""
    tiered = seed % 2 == 0
    if seed % 4 >= 2:
        sections, profiles, tiers, tolerance, english_rule = _crowded_board(3000 + seed, 4, 10)
    else:
        sections, profiles, tiers, tolerance, english_rule = _random_board(3000 + seed)
    tiers = tiers if tiered else None
    hinted = seed % 3 != 0
    with _flags(tiered=tiered, tolerance=tolerance, english_rule=english_rule):
        states, _score = _greedy(sections_copy(sections), profiles, tiers)
        counts = exact_seat_counts(sections, profiles, tiers)
        got = exact_seating(sections, profiles, tiers, hint=states if hinted else None)
    _check_seating(got, sections, profiles, tiers, tolerance=tolerance, english_rule=english_rule)
    # The same answer; with a hint, the best seating found may split its
    # unseated requests between courses another way.
    leave = {"seating", "seconds"} | ({"courses"} if hinted else set())
    assert {k: v for k, v in got.items() if k not in leave} == {
        k: v for k, v in counts.items() if k not in leave
    }


def _seated(student_id, **sections):
    """A hint's student: course key -> section id."""
    return StudentAssignmentState(student_id=student_id, assigned_sections=dict(sections))


def test_where_the_best_leaves_a_choice_the_hints_is_kept():
    """Two students want X (a seat on Sunday, one on Monday) and T (two sections at
    the same times, a seat each): every way round is best. Without a hint the
    seating goes in order; with one, each student keeps the hint's sections.
    A hint is only a preference, never a seat it does not have. Mutations: give
    the weeks out in order whatever the hint; unfold twins in order whatever the
    hint; keep the hint's twin with no seat left in it."""
    sections = [
        _sec("T1", "T::TWIN", [(2, 540, 615)], 1),
        _sec("T2", "T::TWIN", [(2, 540, 615)], 1),
        _sec("X1", "X::A", [(0, 540, 615)], 1),
        _sec("X2", "X::A", [(1, 540, 615)], 1),
    ]
    profiles = {sid: _student(sid, ["T::TWIN", "X::A"]) for sid in "ab"}
    tiers = {"T::TWIN": "T1", "X::A": "T1"}
    hint = {
        "a": _seated("a", **{"T::TWIN": "T2", "X::A": "X2"}),
        "b": _seated("b", **{"T::TWIN": "T1", "X::A": "X1"}),
    }
    with _flags():
        plain = exact_seating(sections, profiles, tiers)
        kept = exact_seating(sections, profiles, tiers, hint=hint)
    assert plain["total"] == kept["total"] == 0
    assert plain["seating"] == {
        "a": {"T::TWIN": "T1", "X::A": "X1"},
        "b": {"T::TWIN": "T2", "X::A": "X2"},
    }
    assert kept["seating"] == {sid: state.assigned_sections for sid, state in hint.items()}
    # A hint that puts both students in T2, which has one seat: the second goes to T1.
    both = {
        "a": _seated("a", **{"T::TWIN": "T2", "X::A": "X2"}),
        "b": _seated("b", **{"T::TWIN": "T2", "X::A": "X1"}),
    }
    with _flags():
        crowded = exact_seating(sections, profiles, tiers, hint=both)
    assert crowded["seating"] == {
        "a": {"T::TWIN": "T2", "X::A": "X2"},
        "b": {"T::TWIN": "T1", "X::A": "X1"},
    }


def test_a_student_the_best_seats_elsewhere_moves_off_the_hint():
    """The board where the greedy's first-come seat blocks a later student: the
    best seating moves the at-risk student to Monday so the other one gets both
    courses, whatever the hint says."""
    sections = [
        _sec("X_S1", "X::A", [(0, 540, 615)], 1),
        _sec("X_S2", "X::A", [(1, 540, 615)], 1),
        _sec("Y_S1", "Y::B", [(1, 540, 615)], 1),
    ]
    profiles = {
        "a": _student("a", ["X::A"], RiskTier.A),
        "b": _student("b", ["X::A", "Y::B"]),
    }
    tiers = {"X::A": "T1", "Y::B": "T1"}
    with _flags():
        states, _score = _greedy(sections_copy(sections), profiles, tiers)
        got = exact_seating(sections, profiles, tiers, hint=states)
    assert states["a"].assigned_sections == {"X::A": "X_S1"}  # the greedy's first come
    assert got["seating"] == {"a": {"X::A": "X_S2"}, "b": {"X::A": "X_S1", "Y::B": "Y_S1"}}


def test_students_left_without_any_seat_are_listed_with_none():
    """No wanted course has a free seat, so nothing is solved: everyone is still
    listed. Mutation: answer no one when nothing is solved."""
    sections = [_sec("F1", "F::FULL", [(0, 540, 615)], 2, enrolled=2)]
    profiles = {"a": _student("a", ["F::FULL"]), "b": _student("b", ["N::NONE"])}
    with _flags():
        got = exact_seating(sections, profiles, {"F::FULL": "T1"})
    assert got["seating"] == {"a": {}, "b": {}}
    assert got["courses"] == {"F::FULL": 1, "N::NONE": 1}


def test_the_seating_refuses_rather_than_misplace_a_student():
    """A solution whose weeks do not match its students, or sections with fewer
    seats than it was solved for, are refused, never seated anyway. Mutations:
    drop either check."""
    sections = [
        _sec("T1", "T::TWIN", [(2, 540, 615)], 1),
        _sec("T2", "T::TWIN", [(2, 540, 615)], 1),
    ]
    profiles = {sid: _student(sid, ["T::TWIN"]) for sid in "ab"}
    with _flags():
        answer = timetable_exact_seating._solve(
            sections,
            profiles,
            {"T::TWIN": "T1"},
            hint=None,
            deadline=perf_counter() + 60.0,
            max_weeks=1000,
        )
    assert timetable_exact_seating._expand(answer, sections, None) == {
        "a": {"T::TWIN": "T1"},
        "b": {"T::TWIN": "T2"},
    }
    (week,) = [j for j, n in answer.solution.items() if n]
    one_more = replace(answer, solution={**answer.solution, week: answer.solution[week] + 1})
    with pytest.raises(ExactSeatingUnavailable, match="a group's weeks do not match"):
        timetable_exact_seating._expand(one_more, sections, None)
    fewer = [sections[0], _sec("T2", "T::TWIN", [(2, 540, 615)], 1, enrolled=1)]
    with pytest.raises(ExactSeatingUnavailable, match="a section is over its seats"):
        timetable_exact_seating._expand(answer, fewer, None)
