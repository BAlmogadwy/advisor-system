"""Optimise Current's exact seat stage (``timetable_exact_optimise``, docs/EXACT-OPTIMISE-DOR.md).

On small random boards with a pattern catalogue (two crowded days and three free ones, so a
re-pattern can end a clash), each run of the stage is replayed by a brute force: every move
the local search would generate from the board in hand, judged by the structural gates, the
greedy hard positions and the vetoes, each moved board counted cold by ``exact_seat_counts``.
Every move the stage takes must be one of the best of its group there (at-risk first, then
required), and a stage that says it converged must leave no such move. Then its stops, its
report, the cause it names for each refusal, its restores (an error, a defect, an unknown
board), the cancel, repeatability, the work and weeks guards, one thread per solve, the
sections it never moves, and its place in the code: only Optimise Current runs it, only with
its switch on, and nothing else loads it.
"""

from __future__ import annotations

import ast
import copy
import dataclasses
import logging
import random
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.test.utils import override_settings
from ortools.math_opt.python import mathopt

from core.services import timetable_exact_moves as tem
from core.services import timetable_exact_optimise as teo
from core.services.instructor_availability import (
    EMPTY_AVAILABILITY,
    KIND_UNAVAILABLE,
    TimeRule,
    compile_rules,
    mask_from_days,
)
from core.services.timetable_assignment_models import (
    CanonicalPattern,
    RiskTier,
    SectionMeeting,
    SectionState,
)
from core.services.timetable_candidate_eval import evaluate_generated_timetable_candidate
from core.services.timetable_constraints import move_breaks_structural_rule
from core.services.timetable_exact_moves import Move, best_single_moves
from core.services.timetable_exact_seating import ExactSeatingUnavailable, exact_seat_counts
from core.services.timetable_local_search_v2 import generate_all_repattern_moves
from core.services.timetable_optimisation_policy import (
    english_access_violation_count,
    evaluation_vetoes,
    stage_vetoes,
)
from core.services.timetable_room_repair import PatternNotInCatalog, apply_move_to_grid
from core.services.timetable_work_budget import COMPLETED, WALL_CEILING, capture_search_stops
from tests.test_timetable_exact_seating import _student

ROOT = Path(__file__).resolve().parents[1]

# ── the boards ─────────────────────────────────────────────────────────────

#: Two families: one 50-minute meeting, or two 75-minute meetings on days two or three apart.
FAMILIES = {
    "L1": [((day, start, start + 50),) for day in range(5) for start in (480, 540, 600)],
    "L2": [
        tuple((day, start, start + 75) for day in days)
        for days in ((0, 2), (1, 3), (2, 4), (0, 3), (1, 4))
        for start in (480, 570)
    ],
}
#: Where every section starts: the first two days, so sections clash and a move can end it.
CROWDED = {
    "L1": [p for p in FAMILIES["L1"] if p[0][0] < 2 and p[0][1] < 600],
    "L2": [p for p in FAMILIES["L2"] if p[0][0] < 2 and p[0][1] == 480 and p[1][0] - p[0][0] == 2],
}
COURSES = ["CS101::A", "CS102::B", "MATH201::C", "STAT103::D", "GS111::F", "PHYS101::G"]


def _pid(family, meetings):
    return family + ":" + "/".join(f"{day}@{start}" for day, start, _end in meetings)


def _catalog(families=None):
    return {
        family: [
            CanonicalPattern(
                pattern_id=_pid(family, meetings),
                signature=_pid(family, meetings),
                meetings=[SectionMeeting(*m) for m in meetings],
                pattern_family=family,
                duration_permutation="",
                is_lab_mixed=False,
                meeting_count=len(meetings),
                days_used=frozenset(m[0] for m in meetings),
                slot_fingerprint=_pid(family, meetings),
            )
            for meetings in patterns
        ]
        for family, patterns in (FAMILIES if families is None else families).items()
    }


def _section(sid, course, family, meetings, cap, **fields):
    return SectionState(
        section_id=sid,
        course_code=course,
        meetings=[SectionMeeting(*m) for m in meetings],
        max_capacity=cap,
        reserve_capacity=0,
        pattern_id=_pid(family, meetings),
        pattern_family=family,
        **fields,
    )


@dataclass
class _Board:
    sections: dict
    catalog: dict
    profiles: dict
    rigidity: dict
    tiers: dict
    teachers: dict | None
    locked: set
    tolerance: int


def _board(seed):
    """3-6 courses of 1-2 roomy sections, every section on a crowded pattern; 8-20 students
    wanting 2-4 courses; 1-3 teachers; some sections locked; random tiers and T2 tolerance.
    Short of times more than seats, so a run often takes several moves."""
    rng = random.Random(seed)
    courses = rng.sample(COURSES, rng.randint(3, 6))
    sections, teachers = {}, {}
    for course in courses:
        family = rng.choice(sorted(FAMILIES))
        for k in range(rng.randint(1, 2)):
            sid = f"{course}_S{k + 1}"
            sections[sid] = _section(
                sid, course, family, rng.choice(CROWDED[family]), rng.randint(4, 10)
            )
            teachers[sid] = frozenset({rng.randint(1, 3)})
    profiles = {}
    for i in range(rng.randint(8, 20)):
        wanted = rng.sample(courses, rng.randint(2, min(4, len(courses))))
        profiles[f"s{i:02d}"] = _student(f"s{i:02d}", wanted, rng.choice(list(RiskTier)))
    return _Board(
        sections=sections,
        catalog=_catalog(),
        profiles=profiles,
        rigidity={course: round(rng.random(), 3) for course in courses},
        tiers={course: rng.choice(["T1", "T2", "T3"]) for course in courses},
        teachers=teachers,
        locked={sid for sid in sections if rng.random() < 0.2},
        tolerance=rng.randint(0, 2),
    )


def _flags(board, *, priority=False, **extra):
    return override_settings(
        **{
            "TIMETABLE_TIERED_OBJECTIVE_ENABLED": True,
            "TIMETABLE_TIERED_T2_TOLERANCE": board.tolerance,
            "TIMETABLE_ENGLISH_ACCESS_RULE": True,
            "TIMETABLE_INSTRUCTOR_PRIORITY_ENABLED": priority,
            "TIMETABLE_PR4_INSTRUCTOR_CLASH_ENABLED": True,
            "TIMETABLE_INSTRUCTOR_DAILY_CAP_ENABLED": False,
            "TIMETABLE_SECTION_DAY_SPREAD": True,
            **extra,
        }
    )


def _evaluate(board):
    return evaluate_generated_timetable_candidate(
        candidate_id="oracle",
        generated_sections=list(board.sections.values()),
        student_profiles=board.profiles,
        course_rigidity=board.rigidity,
        section_instructor_ids=board.teachers,
        course_tiers=board.tiers,
    )


def _stage(board, baseline, **kwargs):
    return teo.run_exact_seat_stage(
        sections_by_id=board.sections,
        pattern_catalog=board.catalog,
        student_profiles=board.profiles,
        course_rigidity=board.rigidity,
        course_tiers=kwargs.pop("course_tiers", board.tiers),
        section_instructor_ids=board.teachers,
        locked_section_ids=board.locked,
        baseline=baseline,
        start="search",
        **kwargs,
    )


def _patterns(sections):
    return {sid: s.pattern_id for sid, s in sections.items()}


def _searched(seed, *, priority=False):
    """A board and the run's baseline: the board as it was (the baseline), then up to two of
    its sections at another crowded time (the board the search left), so the baseline's
    vetoes judge another board than the board in hand."""
    board = _board(seed)
    rng = random.Random(seed + 1000)
    with _flags(board, priority=priority):
        baseline = _evaluate(board)
    for sid in rng.sample(sorted(board.sections), min(2, len(board.sections))):
        section = board.sections[sid]
        family = section.pattern_family
        meetings = rng.choice([p for p in CROWDED[family] if _pid(family, p) != section.pattern_id])
        section.meetings = [SectionMeeting(*m) for m in meetings]
        section.pattern_id = _pid(family, meetings)
    return board, baseline


# ── the brute force ────────────────────────────────────────────────────────


def _rows(board, here, baseline):
    """The moves the stage may take from ``board`` (``here``: its greedy evaluation), by
    group: the local search's candidates that pass the structural gates, keep the greedy hard
    positions and pass the vetoes against ``here`` and the baseline (DoR §4.3), each moved
    board counted cold. A move's group is the first goal it changes, when that is a gain;
    its rank is its goals from the group's first one on."""
    base = exact_seat_counts(list(board.sections.values()), board.profiles, board.tiers)["goals"]
    names = list(base)
    rows = {"high_risk": [], "required": []}
    for move in generate_all_repattern_moves(
        board.sections, board.catalog, None, locked_section_ids=board.locked
    ):
        section = board.sections[move.section_id_a]
        before = (section.pattern_id, list(section.meetings), section.assigned_room_id)
        try:
            snapshot = apply_move_to_grid(move, board.sections, board.catalog)
        except PatternNotInCatalog:
            continue
        try:
            if move_breaks_structural_rule(
                [snapshot],
                {move.section_id_a},
                board.sections,
                board.teachers,
                EMPTY_AVAILABILITY,
                day_spread=True,
            ):
                continue
            moved = _evaluate(board)
            hard = all(
                n <= o
                for n, o in zip(
                    moved.lexicographic_score[:4], here.lexicographic_score[:4], strict=True
                )
            )
            if not (hard and evaluation_vetoes(moved, here) and stage_vetoes(moved, baseline)):
                continue
            goals = exact_seat_counts(list(board.sections.values()), board.profiles, board.tiers)[
                "goals"
            ]
        finally:
            section.pattern_id, section.meetings, section.assigned_room_id = before
        j = next((j for j, name in enumerate(names) if goals[name] != base[name]), None)
        if j is None or goals[names[j]] > base[names[j]]:
            continue
        group = {"high_risk": "high_risk", "t1": "required", "t2_over": "required"}.get(names[j])
        if group:
            first = names.index("high_risk" if group == "high_risk" else "t1")
            rows[group].append((tuple(goals[n] for n in names[first:]), move, goals))
    return base, rows


def _replay(start, report, baseline):
    """The stage's moves taken again on a copy of ``start``, each checked against the brute
    force; returns the board after them, its evaluation, its counts and its rows."""
    board = copy.deepcopy(start)
    here = _evaluate(board)
    for step, taken in enumerate(report["moves"]):
        base, rows = _rows(board, here, baseline)
        if step == 0:
            assert report["before"] == teo.exact_counts(base)
        group = "high_risk" if rows["high_risk"] else "required"
        assert rows[group], ("a move the brute force cannot take", step, taken)
        best = min(rank for rank, _move, _goals in rows[group])
        (match,) = [
            row
            for row in rows[group]
            if row[1].section_id_a == taken["section"] and row[1].to_pattern_id_a == taken["to"]
        ]
        assert match[0] == best, ("not the best of its group", step, taken, best)
        assert taken["exact"] == teo.exact_counts(match[2])
        assert taken["from"] == board.sections[taken["section"]].pattern_id
        apply_move_to_grid(match[1], board.sections, board.catalog)
        here = _evaluate(board)
    base, rows = _rows(board, here, baseline)
    return board, here, base, rows


def test_every_move_the_stage_takes_is_the_best_of_its_group_by_a_brute_force(monkeypatch):
    """The stage's descent, replayed: each move one of the best of the first group that has
    one (at-risk, then required) among the moves the acceptance rule admits, counted cold;
    the counts it reports are the boards' own; a stage that converged leaves no such move;
    its board is the replayed board, its evaluation that board's; locked sections stay put.
    The priority is on for every third board, so both sets of vetoes judge. The checks at the
    end keep the test honest: moves were taken, some runs took several, both groups were
    used, and the gates, the greedy, the teacher rules and the baseline refused moves.
    Mutations: take the required group first; drop the greedy hard positions or the baseline
    vetoes from the rule; skip the structural gate; take the last row; let ``flexible`` in.
    The work caps are raised (to the design's provisional 300 and 3,000) so that no run stops
    on its work: this test judges the descent, and the budget tests judge the caps."""
    monkeypatch.setattr(teo, "ITERATION_MAX_WORK", 300)
    taken, chains, judged, groups, refused, stops = 0, 0, Counter(), Counter(), Counter(), Counter()
    for seed in range(24):
        priority = seed % 3 == 2
        start, baseline = _searched(seed, priority=priority)
        board = copy.deepcopy(start)
        with _flags(board, priority=priority, TIMETABLE_EXACT_OPTIMISE_MAX_WORK=3000):
            outcome = _stage(board, baseline)
            report = outcome.report
            final, here, base, rows = _replay(start, report, baseline)
        where = (seed, report["stop"], report["moves"])
        assert report["ran"] is True and report["start"] == "search", where
        assert report["after"] == teo.exact_counts(base), where
        assert report["stop"] in (teo.CONVERGED, teo.MOVE_LIMIT), where
        if report["stop"] == teo.CONVERGED:
            assert rows == {"high_risk": [], "required": []}, where
        assert _patterns(board.sections) == _patterns(final.sections), where
        if report["moves"]:
            assert outcome.evaluation.lexicographic_score == here.lexicographic_score, where
            assert report["greedy_after"] == list(here.lexicographic_score), where
        else:
            assert outcome.evaluation is None and report["after"] == report["before"], where
        assert report["work"] == report["greedy_evaluations"] + report["checked"], where
        assert report["work"] <= report["work_limit"], where
        assert not {m["section"] for m in report["moves"]} & start.locked, where
        taken += len(report["moves"])
        chains += len(report["moves"]) >= 2
        judged[priority] += len(report["moves"])
        groups.update(
            "high_risk" if m["exact"]["high_risk"] < before["high_risk"] else "required"
            for before, m in zip(
                [report["before"]] + [m["exact"] for m in report["moves"]],
                report["moves"],
                strict=False,
            )
        )
        refused.update(report["refused"])
        stops[report["stop"]] += 1
    assert taken >= 10 and chains >= 2 and judged[True] >= 1, (taken, chains, judged)
    assert groups["high_risk"] and groups["required"], groups
    assert {"structural", "greedy_hard_worse", "teacher_rules", "baseline_veto"} <= set(refused)
    assert stops[teo.CONVERGED] >= 20, stops


# ── the refusal's cause ────────────────────────────────────────────────────


def _bare_run(**fields):
    defaults = dict(
        sections_by_id={},
        pattern_catalog={},
        student_profiles={},
        course_rigidity={},
        course_tiers={},
        section_instructor_ids=None,
        locked_section_ids=set(),
        instructor_availability=EMPTY_AVAILABILITY,
        baseline=None,
        max_moves=20,
        max_work=3000,
        day_spread=False,
    )
    return teo._Run(**{**defaults, **fields})


@pytest.mark.parametrize(
    "vetoes, english, overload, availability, score, baseline_ok, cause",
    [
        # One cause at a time.
        (False, "refuse", 0, 0, (1, 1, 1, 1, 5), True, "english_v"),
        (False, None, 1, 0, (1, 1, 1, 1, 5), True, "overload"),
        (False, None, 0, 1, (1, 1, 1, 1, 5), True, "availability"),
        (False, None, 0, 0, (1, 1, 2, 1, 5), True, "greedy_hard_worse"),
        (False, None, 0, 0, (1, 1, 1, 1, 5), True, "teacher_rules"),
        (True, None, 0, 0, (1, 1, 1, 2, 5), True, "greedy_hard_worse"),
        (True, None, 0, 0, (1, 1, 1, 1), True, "greedy_hard_worse"),  # another layout
        (True, None, 0, 0, (1, 1, 1, 1, 5), False, "baseline_veto"),
        (True, None, 0, 0, (1, 1, 1, 1, 99), True, None),  # the soft tail may rise
        # Several at once: the first in REFUSALS' order is named.
        (False, "refuse", 1, 1, (2, 1, 1, 1, 5), False, "english_v"),
        (False, None, 1, 1, (2, 1, 1, 1, 5), False, "overload"),
        (False, None, 0, 1, (2, 1, 1, 1, 5), False, "availability"),
        (True, None, 0, 0, (2, 1, 1, 1, 5), False, "greedy_hard_worse"),
    ],
)
def test_each_refusal_names_its_cause_and_the_decision_is_the_rule(
    monkeypatch, vetoes, english, overload, availability, score, baseline_ok, cause
):
    """The decision is (a) and (b) exactly: the vetoes against the board in hand, the greedy
    hard positions 0-3 each no worse, the vetoes against the baseline. The cause only names
    the first rule broken, for the report. Mutations: compare position 4; reorder the causes;
    accept on a failed baseline veto."""
    here = SimpleNamespace(
        lexicographic_score=(1, 1, 1, 1, 9), instructor_overload_count=0, availability=0
    )
    moved = SimpleNamespace(
        lexicographic_score=score, instructor_overload_count=overload, availability=availability
    )
    baseline = object()
    monkeypatch.setattr(teo, "evaluation_vetoes", lambda m, h: (m, h) == (moved, here) and vetoes)
    monkeypatch.setattr(teo, "english_access_verdict", lambda m, h, b: english)
    monkeypatch.setattr(teo, "availability_violation_count", lambda e: e.availability)
    # A lost room: tests/test_timetable_room_supply.py.
    monkeypatch.setattr(teo, "lost_room_refuses", lambda *_boards: False)
    monkeypatch.setattr(
        teo, "stage_vetoes", lambda m, b: (m, b) == (moved, baseline) and baseline_ok
    )
    run = _bare_run(board=here, baseline=baseline)
    assert run.refusal(moved) == cause


# ── stops, restores, cancel ────────────────────────────────────────────────


def _seed_with_moves(at_least):
    """A board on which the stage takes at least ``at_least`` moves (found, not assumed)."""
    for seed in range(40):
        start, baseline = _searched(seed)
        board = copy.deepcopy(start)
        with _flags(board):
            if len(_stage(board, baseline).report["moves"]) >= at_least:
                return seed
    raise AssertionError("no board in range")


@pytest.fixture(scope="module")
def two_move_seed():
    return _seed_with_moves(2)


def _flaky(monkeypatch, fail_on, exc):
    """``best_single_moves`` as it is, but call ``fail_on`` raises ``exc``."""
    real = teo.best_single_moves
    calls = []

    def search(*args, **kwargs):
        calls.append(1)
        if len(calls) == fail_on:
            raise exc
        return real(*args, **kwargs)

    monkeypatch.setattr(teo, "best_single_moves", search)
    return calls


def test_a_board_in_hand_that_cannot_be_proven_ends_the_stage_with_its_moves(
    monkeypatch, caplog, two_move_seed
):
    """Unknown is never better, and never a reason to drop what was proven: the move taken
    stays, the stop says why, and ``not_proven`` is logged. Mutations: drop the moves; record
    a ceiling for ``not_proven``."""
    start, baseline = _searched(two_move_seed)
    board = copy.deepcopy(start)
    _flaky(monkeypatch, 2, ExactSeatingUnavailable("solver trouble", reason="not_proven"))
    with _flags(board), capture_search_stops() as stops, caplog.at_level(logging.WARNING):
        outcome = _stage(board, baseline)
    report = outcome.report
    assert (report["stop"], report["reason"], len(report["moves"])) == (
        teo.UNKNOWN_BASE,
        "not_proven",
        1,
    )
    (move,) = report["moves"]
    changed = {
        sid for sid, p in _patterns(board.sections).items() if p != start.sections[sid].pattern_id
    }
    assert changed == {move["section"]} and board.sections[move["section"]].pattern_id == move["to"]
    assert outcome.evaluation is not None and report["after"] == move["exact"]
    assert "not proven" in caplog.text
    assert [(s["stage"], s["reason"]) for s in stops] == [(teo.STAGE, COMPLETED)]


@pytest.mark.parametrize(
    "reason, recorded", [("out_of_time", WALL_CEILING), ("too_large", COMPLETED)]
)
def test_a_first_board_that_cannot_be_proven_leaves_the_board_as_it_was(
    monkeypatch, reason, recorded
):
    start, baseline = _searched(3)
    board = copy.deepcopy(start)
    digest = teo.board_digest(board.sections)
    _flaky(monkeypatch, 1, ExactSeatingUnavailable("no", reason=reason))
    with _flags(board), capture_search_stops() as stops:
        outcome = _stage(board, baseline)
    assert (outcome.report["stop"], outcome.report["reason"]) == (teo.UNKNOWN_BASE, reason)
    assert outcome.evaluation is None and outcome.report["moves"] == []
    assert outcome.report["before"] is None and outcome.report["after"] is None
    assert teo.board_digest(board.sections) == digest
    assert [(s["stage"], s["reason"]) for s in stops] == [(teo.STAGE, recorded)]


def _fail_take_after(monkeypatch, n):
    real = teo._Run.take

    def take(self, row, by_key):
        real(self, row, by_key)
        if len(self.moves) == n:
            raise RuntimeError("boom after a take")

    monkeypatch.setattr(teo._Run, "take", take)


@pytest.mark.parametrize("where", ["first evaluation", "second search", "after the second take"])
def test_an_error_drops_every_move_and_gives_back_the_board_it_found(
    monkeypatch, caplog, two_move_seed, where
):
    """Any error: the board as the stage found it (the same objects, every field), no move,
    the error logged with its traceback, and the run goes on. Mutations: keep the moves; skip
    the restore; restore only the fields of the moved sections."""
    start, baseline = _searched(two_move_seed)
    board = copy.deepcopy(start)
    digest = teo.board_digest(board.sections)
    if where == "first evaluation":
        monkeypatch.setattr(
            teo,
            "evaluate_generated_timetable_candidate",
            lambda **kwargs: (_ for _ in ()).throw(RuntimeError("no evaluation")),
        )
    elif where == "second search":
        _flaky(monkeypatch, 2, RuntimeError("search failed"))
    else:
        _fail_take_after(monkeypatch, 2)
    with _flags(board), caplog.at_level(logging.ERROR):
        outcome = _stage(board, baseline)
    report = outcome.report
    assert report["stop"] == teo.ERROR and report["reason"].startswith("RuntimeError: ")
    assert report["moves"] == [] and outcome.evaluation is None
    assert report["dropped_moves"] == {"first evaluation": 0, "second search": 1}.get(where, 2)
    assert teo.board_digest(board.sections) == digest
    assert report["after"] == report["before"]
    assert report["greedy_after"] == report["greedy_before"]
    assert "Traceback" in caplog.text or any(r.exc_info for r in caplog.records)


@pytest.mark.parametrize("defect", ["a row no better", "a board that proves other goals"])
def test_a_check_of_its_own_that_fails_is_a_defect_and_drops_the_moves(
    monkeypatch, two_move_seed, defect
):
    """The stage checks what the search tells it: a listed row strictly better by the key,
    and the board in hand proving the goals its move was proven at. Mutations: drop either
    check."""
    start, baseline = _searched(two_move_seed)
    board = copy.deepcopy(start)
    digest = teo.board_digest(board.sections)
    real = teo.best_single_moves
    calls = []

    def search(*args, **kwargs):
        calls.append(1)
        found = real(*args, **kwargs)
        if defect == "a row no better" and len(calls) == 1:
            for group in found["groups"].values():
                for row in group["unlocked"]:
                    row["goals"] = dict(found["goals"])
        if defect == "a board that proves other goals" and len(calls) == 2:
            found["goals"] = {**found["goals"], "total": found["goals"]["total"] + 1}
        return found

    monkeypatch.setattr(teo, "best_single_moves", search)
    with _flags(board):
        outcome = _stage(board, baseline)
    named, dropped = {
        "a row no better": ("a listed row is not better by the exact key", 0),
        "a board that proves other goals": ("the board in hand proves", 1),
    }[defect]
    assert outcome.report["stop"] == teo.ERROR
    assert outcome.report["reason"].startswith(f"ExactStageDefect: {named}")
    assert outcome.report["dropped_moves"] == dropped
    assert outcome.evaluation is None and teo.board_digest(board.sections) == digest


@pytest.mark.parametrize("check", ["refusal", "breaks_structure"])
def test_a_move_taken_is_judged_again_and_a_refusal_then_is_a_defect(
    monkeypatch, two_move_seed, check
):
    """``take`` judges the listed move again (the search only lists what the acceptance
    admitted, so a refusal there is a defect): every move dropped, the board as found.
    Forced here: the check refuses inside the second take only. Mutations: skip either
    check in ``take``."""
    start, baseline = _searched(two_move_seed)
    board = copy.deepcopy(start)
    digest = teo.board_digest(board.sections)
    real_take, real_check = teo._Run.take, getattr(teo._Run, check)
    taking = []

    def take(self, row, by_key):
        taking.append(len(self.moves))
        try:
            real_take(self, row, by_key)
        finally:
            taking.pop()

    def refuse(self, *args):
        if taking and taking[-1] == 1:
            return "teacher_rules" if check == "refusal" else True
        return real_check(self, *args)

    monkeypatch.setattr(teo._Run, "take", take)
    monkeypatch.setattr(teo._Run, check, refuse)
    with _flags(board):
        outcome = _stage(board, baseline)
    report = outcome.report
    assert report["stop"] == teo.ERROR and report["dropped_moves"] == 1
    assert report["reason"].startswith("ExactStageDefect: the move taken ")
    assert outcome.evaluation is None and teo.board_digest(board.sections) == digest


def test_a_board_that_fails_the_boundary_vetoes_at_the_end_is_dropped_whole(
    monkeypatch, caplog, two_move_seed
):
    """The backstop (DoR §4.4): every move taken passed the vetoes against the baseline, so
    the board it ends on cannot fail them; were it to, every move is dropped, the board is
    the one the stage found and the defect is logged. Forced here: the vetoes refuse every
    board once the search has stopped. Mutations: skip the backstop; keep the moves; leave
    the board moved."""
    start, baseline = _searched(two_move_seed)
    board = copy.deepcopy(start)
    digest = teo.board_digest(board.sections)
    real_step, real_vetoes = teo._Run.step, teo.stage_vetoes
    stopped = []

    def step(self, time_limit):
        stop = real_step(self, time_limit)
        stopped.append(stop is not None)
        return stop

    monkeypatch.setattr(teo._Run, "step", step)
    monkeypatch.setattr(
        teo, "stage_vetoes", lambda out, inp: not any(stopped) and real_vetoes(out, inp)
    )
    with _flags(board), caplog.at_level(logging.ERROR):
        outcome = _stage(board, baseline)
    report = outcome.report
    assert report["stop"] == teo.DROPPED_AT_BOUNDARY and report["dropped_moves"] == 2
    assert report["moves"] == [] and outcome.evaluation is None
    assert teo.board_digest(board.sections) == digest
    assert report["after"] == report["before"]
    assert report["greedy_after"] == report["greedy_before"]
    assert "stage-boundary vetoes" in caplog.text


class _Cancelled(Exception):
    """As the planner's cancel: a plain Exception."""


@pytest.mark.parametrize("when", ["between iterations", "first evaluation fails", "a search fails"])
def test_a_cancel_always_propagates(monkeypatch, two_move_seed, when):
    """Between iterations, and when an error and a cancel arrive together, in the first
    evaluation or in an iteration. Mutations: drop the checkpoint between iterations; drop
    it from either error path."""
    start, baseline = _searched(two_move_seed)
    board = copy.deepcopy(start)
    calls, failed = [], []

    def checkpoint():
        calls.append(1)
        if failed or (when == "between iterations" and len(calls) == 2):
            raise _Cancelled

    def fail(*args, **kwargs):
        failed.append(1)
        raise RuntimeError("boom")

    if when == "first evaluation fails":
        monkeypatch.setattr(teo, "evaluate_generated_timetable_candidate", fail)
    elif when == "a search fails":
        monkeypatch.setattr(teo, "best_single_moves", fail)
    with _flags(board), pytest.raises(_Cancelled):
        _stage(board, baseline, checkpoint=checkpoint)
    assert bool(failed) == (when != "between iterations")


def test_the_stage_is_repeatable(two_move_seed):
    """Two runs on the same board take the same moves to the same board and report the same,
    but for the time. Mutations: order candidates by a set; key moves by id()."""
    start, baseline = _searched(two_move_seed)
    runs = []
    for _ in range(2):
        board = copy.deepcopy(start)
        with _flags(board):
            report = dict(_stage(board, baseline).report)
        report.pop("seconds")
        runs.append((report, _patterns(board.sections)))
    assert runs[0] == runs[1] and runs[0][0]["moves"]


def test_the_work_cap_holds_and_stops_the_stage(monkeypatch, two_move_seed):
    """Work (greedy evaluations plus moves proven) never passes the cap, whatever the cap; a
    cap of nothing reads nothing; a cap that ends the stage says so; no iteration starts
    that cannot afford a judged move, its proof and the move taken. Mutations: forget the
    unit kept for the move taken; let the search prove more than its share; start an
    iteration that cannot afford a move."""
    start, baseline = _searched(two_move_seed)
    with _flags(start):
        full = _stage(copy.deepcopy(start), baseline).report
    shares = []
    real = teo.best_single_moves

    def search(*args, **kwargs):
        shares.append(kwargs["max_checked"])
        return real(*args, **kwargs)

    monkeypatch.setattr(teo, "best_single_moves", search)
    stops = Counter()
    # Each judged move asks for room for its proof too, so the run that converged needs a
    # little more than the work it reported; well past it, the capped run is that run.
    for cap in range(0, full["work"] + 12):
        board = copy.deepcopy(start)
        with _flags(board, TIMETABLE_EXACT_OPTIMISE_MAX_WORK=cap):
            report = _stage(board, baseline).report
        assert report["work"] <= cap, (cap, report["work"])
        assert report["work"] == report["greedy_evaluations"] + report["checked"], cap
        if cap == 0:
            assert report["stop"] == teo.WORK_LIMIT and report["greedy_before"] is None
        stops[report["stop"]] += 1
        last = report
    assert stops[teo.WORK_LIMIT] >= 3 and stops[teo.CONVERGED], stops
    assert last["moves"] == full["moves"] and last["work"] == full["work"]
    assert min(shares) >= teo.ITERATION_MIN_WORK - 1, sorted(set(shares))[:5]


def test_a_search_its_work_share_cut_with_nothing_listed_is_a_work_stop(monkeypatch, two_move_seed):
    """When the search's own cap (``max_checked``, the iteration's share) ends it with no row
    listed, the stage stops on its work, never ``incomplete``. ``accept``'s stricter cap
    makes this unreachable today, so it is forced. Mutations: read only ``accept``'s cap."""
    start, baseline = _searched(two_move_seed)
    board = copy.deepcopy(start)
    real = teo.best_single_moves

    def search(*args, **kwargs):
        found = real(*args, **kwargs)
        found.update(complete=False, checked=kwargs["max_checked"])
        for lists in found["groups"].values():
            for rows in lists.values():
                rows.clear()
        return found

    monkeypatch.setattr(teo, "best_single_moves", search)
    with _flags(board):
        report = _stage(board, baseline).report
    assert (report["stop"], report["moves"], report["iterations"]) == (teo.WORK_LIMIT, [], 1)


def test_a_move_the_structural_gates_refuse_costs_no_work(monkeypatch, two_move_seed):
    """A move the structural gates refuse makes no greedy evaluation, so it takes none of the
    iteration's work. With a share that affords a single judged move, and gates that refuse
    every move but the one the stage takes first, the stage takes that move; the next
    iteration's gates refuse every move it asks about (two or more), its search completes,
    and the stage ends converged, not on its work. Mutation: charge the share for every move
    asked about, judged or not."""
    start, baseline = _searched(two_move_seed)
    with _flags(start):
        first = _stage(copy.deepcopy(start), baseline).report["moves"][0]
    wanted = (first["section"], first["to"])
    asked = []
    real = teo._Run.breaks_structure

    def gates(self, move, snapshot):
        asked.append((move.section_id_a, move.to_pattern_id_a))
        return asked[-1] != wanted or real(self, move, snapshot)

    monkeypatch.setattr(teo._Run, "breaks_structure", gates)
    monkeypatch.setattr(teo, "ITERATION_MAX_WORK", teo.ITERATION_MIN_WORK)
    board = copy.deepcopy(start)
    with _flags(board):
        report = _stage(board, baseline).report
    # The move is asked about, then judged again as it is taken; the next iteration asks the rest.
    taken = asked.index(wanted)
    assert asked[taken + 1] == wanted and len(asked) - taken - 2 >= 2, asked
    assert report["moves"] == [first], report["moves"]
    assert (report["stop"], report["iterations"]) == (teo.CONVERGED, 2), report
    assert report["refused"] == {"structural": len(asked) - 2}, (report["refused"], len(asked))


def test_a_move_listed_as_the_iterations_time_ran_out_is_taken_and_the_stage_stops(
    monkeypatch, two_move_seed
):
    """The iteration's time ran out, the run's had not, and a row was listed: a listed row
    is proven, so it is taken, and the stage stops there on its ceiling (not repeatable).
    Mutations: search again after such a take; drop the ceiling stop."""
    start, baseline = _searched(two_move_seed)
    board = copy.deepcopy(start)
    real_search, real_clock = teo.best_single_moves, teo.perf_counter
    late = []

    def search(*args, **kwargs):
        found = real_search(*args, **kwargs)
        found["complete"] = False
        late.append(1)  # from here on, the iteration's time (not the run's) has passed
        return found

    monkeypatch.setattr(teo, "best_single_moves", search)
    monkeypatch.setattr(
        teo, "perf_counter", lambda: real_clock() + (teo.ITERATION_SECONDS + 1 if late else 0)
    )
    with _flags(board), capture_search_stops() as stops:
        outcome = _stage(board, baseline)
    report = outcome.report
    assert (report["stop"], report["iterations"], len(report["moves"])) == (WALL_CEILING, 1, 1)
    assert outcome.evaluation is not None
    assert [(s["stage"], s["reason"]) for s in stops] == [(teo.STAGE, WALL_CEILING)]


def test_the_move_cap_holds(two_move_seed):
    start, baseline = _searched(two_move_seed)
    for cap in (0, 1):
        board = copy.deepcopy(start)
        with _flags(board, TIMETABLE_EXACT_OPTIMISE_MAX_MOVES=cap):
            outcome = _stage(board, baseline)
        assert (outcome.report["stop"], len(outcome.report["moves"])) == (teo.MOVE_LIMIT, cap)
        assert (outcome.evaluation is None) == (cap == 0)


def test_with_no_time_left_the_stage_stops_at_its_ceiling(two_move_seed):
    start, baseline = _searched(two_move_seed)
    board = copy.deepcopy(start)
    digest = teo.board_digest(board.sections)
    with _flags(board, TIMETABLE_EXACT_OPTIMISE_SECONDS=1.0), capture_search_stops() as stops:
        outcome = _stage(board, baseline)
    assert outcome.report["stop"] == WALL_CEILING and outcome.evaluation is None
    assert teo.board_digest(board.sections) == digest
    assert [(s["stage"], s["reason"]) for s in stops] == [(teo.STAGE, WALL_CEILING)]


# ── the board it keeps ─────────────────────────────────────────────────────


def test_a_snapshot_gives_back_the_same_board_and_the_digest_sees_every_field():
    """What the search, chain and polish do between the snapshots: fields changed in place,
    a whole object replaced, the dict's keys reordered. Mutations: restore only the fields;
    restore only the objects; leave a field out of the digest."""
    board = _board(5)
    sections = board.sections
    digest = teo.board_digest(sections)
    snapshot = teo.BoardSnapshot.take(sections)
    first, second, *_rest = list(sections)
    sections[first].pattern_id = "moved"
    sections[first].meetings = [SectionMeeting(4, 900, 950)]
    sections[first].assigned_room_id = "R9"
    sections[second] = dataclasses.replace(sections[second])
    sections[first] = sections.pop(first)  # to the end
    sections["extra"] = dataclasses.replace(sections[second], section_id="extra")
    snapshot.restore(sections)
    assert teo.board_digest(sections) == digest

    def changed(apply):
        twin = copy.deepcopy(board.sections)
        before = teo.board_digest(twin)
        apply(twin)
        return teo.board_digest(twin) != before

    target = first
    for mutate in (
        lambda s: setattr(s[target], "pattern_id", "x"),
        lambda s: setattr(s[target], "meetings", [SectionMeeting(4, 900, 950)]),
        lambda s: setattr(s[target], "assigned_room_id", "R1"),
        lambda s: setattr(s[target], "current_enrollment", 1),
        lambda s: s[target].enrolled_student_ids.add("s99"),
    ):
        assert changed(mutate)
    twin = dict(board.sections)
    twin[target] = dataclasses.replace(twin[target])
    assert teo.board_digest(twin) != teo.board_digest(board.sections)  # the object itself
    reordered = dict(reversed(list(board.sections.items())))
    assert teo.board_digest(reordered) != teo.board_digest(board.sections)


def _blocked(kind):
    """Course A's one section clashes with B for a high-risk student who wants both; only A
    has another time (B's family has one pattern), and A is ``kind``: locked (as an external
    section is, in the optimiser's frozen set) or online."""
    catalog = _catalog()
    catalog["B1"] = [
        dataclasses.replace(catalog["L1"][0], pattern_id="B1:0@480", pattern_family="B1")
    ]
    a = _section("A_S1", "CS101::A", "L1", FAMILIES["L1"][0], 1)
    b = _section("B_S1", "CS102::B", "L1", FAMILIES["L1"][0], 1)
    b.pattern_family, b.pattern_id = "B1", "B1:0@480"
    if kind == "online":
        a.is_online = True
    elif kind == "delivery online":
        a.delivery_is_online = True
    board = _Board(
        sections={"A_S1": a, "B_S1": b},
        catalog=catalog,
        profiles={"r": _student("r", ["CS101::A", "CS102::B"], RiskTier.A)},
        rigidity={"CS101::A": 0.5, "CS102::B": 0.5},
        tiers={"CS101::A": "T1", "CS102::B": "T1"},
        teachers=None,
        locked={"A_S1"} if kind == "locked" else set(),
        tolerance=0,
    )
    return board


@pytest.mark.parametrize("kind", ["locked", "online", "delivery online"])
def test_a_locked_external_or_online_section_never_moves(kind):
    """Its move would be the best (proven here), yet the stage never makes it; with A free it
    does. Mutations: drop the locked ids from the candidates; ignore the online marks."""
    board = _blocked(kind)
    with _flags(board):
        away = Move("away", "A_S1", (SectionMeeting(3, 480, 530),))
        found = best_single_moves(
            list(board.sections.values()), board.profiles, board.tiers, [away]
        )
        assert found["groups"]["high_risk"]["best"], found  # the move A may not make is best
        baseline = _evaluate(board)
        outcome = _stage(board, baseline)
    assert outcome.report["moves"] == [] and outcome.report["stop"] == teo.CONVERGED
    free = _blocked("free")
    with _flags(free):
        moved = _stage(free, _evaluate(free)).report
    assert [m["section"] for m in moved["moves"]] == ["A_S1"]
    assert moved["after"]["high_risk"] == 0


def test_an_at_risk_gain_comes_before_any_number_of_required_seats():
    """Two moves: one seats the high-risk student, the other three T1 requests. The stage
    takes the first, then the second. Mutations: read ``required`` first; rank by the total."""
    catalog = _catalog()
    sections = {
        "A_S1": _section("A_S1", "CS101::A", "L1", FAMILIES["L1"][0], 1),
        "B_S1": _section("B_S1", "CS102::B", "L1", FAMILIES["L1"][0], 1),
        "C_S1": _section("C_S1", "MATH201::C", "L1", FAMILIES["L1"][3], 3),
        "D_S1": _section("D_S1", "STAT103::D", "L1", FAMILIES["L1"][3], 3),
    }
    profiles = {"r": _student("r", ["CS101::A", "CS102::B"], RiskTier.A)}
    profiles.update(
        {f"s{i}": _student(f"s{i}", ["MATH201::C", "STAT103::D"], RiskTier.C) for i in range(3)}
    )
    board = _Board(
        sections=sections,
        catalog=catalog,
        profiles=profiles,
        rigidity=dict.fromkeys(("CS101::A", "CS102::B", "MATH201::C", "STAT103::D"), 0.5),
        tiers=dict.fromkeys(("CS101::A", "CS102::B", "MATH201::C", "STAT103::D"), "T1"),
        teachers=None,
        locked={"B_S1", "D_S1"},
        tolerance=0,
    )
    with _flags(board):
        report = _stage(board, _evaluate(board)).report
    assert [m["section"] for m in report["moves"]] == ["A_S1", "C_S1"], report["moves"]
    assert report["before"]["high_risk"] == 1 and report["moves"][0]["exact"]["high_risk"] == 0
    assert report["after"]["required"] < report["moves"][0]["exact"]["required"]


#: The English PM bundle (SUN, MON, WED, THU 13:00-16:00), as the course policy defines it.
ENGLISH_PM = [(day, 780, 960) for day in (0, 1, 3, 4)]


@pytest.mark.parametrize("rule", [False, True])
def test_a_move_that_seats_more_but_blocks_english_is_refused(rule):
    """A's only times away from B are inside the English PM bundle (B and the English
    section locked): moving A seats five A+B students and blocks the one A+English student,
    so the exact key improves and V rises from 0. With the English access rule on, the stage
    refuses the move (``english_v``); with it off it takes it, so the refusal is the rule's.
    Mutations: drop the English veto from the acceptance."""
    times = [[(2, 480, 530)], [(0, 780, 830)], [(1, 780, 830)]]
    courses = ("CS101::A", "CS102::B", "ENG102::E")
    sections = {
        "A_S1": _section("A_S1", "CS101::A", "LX", times[0], 10),
        "B_S1": _section("B_S1", "CS102::B", "LX", times[0], 10),
        "E_S1": _section("E_S1", "ENG102::E", "ENG", ENGLISH_PM, 10),
    }
    profiles = {f"s{i}": _student(f"s{i}", list(courses[:2]), RiskTier.C) for i in range(5)}
    profiles["e"] = _student("e", ["CS101::A", "ENG102::E"], RiskTier.C)
    board = _Board(
        sections=sections,
        catalog=_catalog({"LX": times}),
        profiles=profiles,
        rigidity=dict.fromkeys(courses, 0.5),
        tiers=dict.fromkeys(courses, "T1"),
        teachers=None,
        locked={"B_S1", "E_S1"},
        tolerance=0,
    )
    with _flags(board, TIMETABLE_ENGLISH_ACCESS_RULE=rule):
        start = _evaluate(board)
        report = _stage(board, start).report
        assert english_access_violation_count(start) == 0
    assert report["before"]["t1"] == 5 and report["stop"] == teo.CONVERGED
    if rule:
        assert report["moves"] == [] and report["refused"] == {"english_v": 2}, report
    else:
        assert [m["section"] for m in report["moves"]] == ["A_S1"], report
        assert report["after"]["t1"] == 1 and board.sections["A_S1"].meetings[0].start_min == 780


def _one_cure(now, cure):
    """A high-risk student wants A and B, which meet together on SUN at 08:00; B never moves,
    and A's one other time, ``cure``, seats them. A is taught by teacher 7."""
    fixed = [(0, 480, 530)]
    courses = ("CS101::A", "CS102::B")
    return _Board(
        sections={
            "A_S1": _section("A_S1", courses[0], "LA", now, 5),
            "B_S1": _section("B_S1", courses[1], "LB", fixed, 5),
        },
        catalog=_catalog({"LA": [now, cure], "LB": [fixed]}),
        profiles={"r": _student("r", list(courses), RiskTier.A)},
        rigidity=dict.fromkeys(courses, 0.5),
        tiers=dict.fromkeys(courses, "T1"),
        teachers={"A_S1": frozenset({7}), "B_S1": frozenset({8})},
        locked=set(),
        tolerance=0,
    )


@pytest.mark.parametrize("rule", [False, True])
def test_a_move_to_three_days_in_a_row_is_refused_under_the_day_spread_rule(rule):
    """A meets three times; its cure is MON, TUE and WED, a day run. With the day-spread rule
    the stage refuses it as structural (the greedy evaluation never reads the rule, so
    nothing else would); without the rule it takes it. Mutations: drop the day spread from
    the structural gates."""
    board = _one_cure(
        [(0, 480, 530), (2, 480, 530), (4, 480, 530)],
        [(1, 600, 650), (2, 600, 650), (3, 600, 650)],
    )
    with _flags(board, TIMETABLE_SECTION_DAY_SPREAD=rule):
        report = _stage(board, _evaluate(board)).report
    assert report["before"]["high_risk"] == 1 and report["stop"] == teo.CONVERGED
    if rule:
        assert report["moves"] == [] and set(report["refused"]) == {"structural"}, report
    else:
        assert [m["section"] for m in report["moves"]] == ["A_S1"], report
        assert report["after"]["high_risk"] == 0


#: Teacher 7 cannot teach MON or WED before 13:00.
NO_MON_WED_MORNINGS = compile_rules(
    [TimeRule(7, KIND_UNAVAILABLE, mask_from_days(("MON", "WED")), 0, 13 * 60)]
)


@pytest.mark.parametrize("rule", [False, True])
def test_a_move_to_a_time_the_teacher_may_not_teach_is_refused(rule):
    """A's cure is MON and WED mornings, when its teacher may not teach. With the rule the
    stage refuses it as structural; without it, it takes it. Outside a run's teaching-time
    scope the greedy evaluation counts no availability breach, so the structural gate is the
    only one that sees it here. Mutations: give the structural gates no availability."""
    board = _one_cure([(0, 480, 555), (2, 480, 555)], [(1, 480, 555), (3, 480, 555)])
    availability = NO_MON_WED_MORNINGS if rule else EMPTY_AVAILABILITY
    with _flags(board):
        report = _stage(board, _evaluate(board), instructor_availability=availability).report
    assert report["before"]["high_risk"] == 1 and report["stop"] == teo.CONVERGED
    if rule:
        assert report["moves"] == [] and set(report["refused"]) == {"structural"}, report
    else:
        assert [m["section"] for m in report["moves"]] == ["A_S1"], report
        assert report["after"]["high_risk"] == 0


def test_under_the_legacy_layout_the_stage_is_skipped():
    board = _board(2)
    digest = teo.board_digest(board.sections)
    with _flags(board), capture_search_stops() as stops:
        outcome = _stage(board, object(), course_tiers=None)
    assert outcome.report["stop"] == teo.SKIPPED and outcome.report["reason"] == "legacy_layout"
    assert outcome.report["ran"] is False and outcome.evaluation is None
    assert teo.board_digest(board.sections) == digest and stops == []


@pytest.mark.django_db
def test_the_stage_reads_and_writes_no_database(django_assert_num_queries, two_move_seed):
    start, baseline = _searched(two_move_seed)
    with _flags(start), django_assert_num_queries(0):
        assert _stage(start, baseline).report["moves"]


# ── its solves ─────────────────────────────────────────────────────────────


def test_every_search_uses_the_panels_weeks_guard_and_reads_only_the_key_groups(
    monkeypatch, two_move_seed
):
    """The panel's guard, pinned equal because the stage does not load the panel's module.
    Mutations: another guard; drop ``groups``; keep more rows; no work cap."""
    from core.services.timetable_scenario_quality import BEST_SEATS_MAX_WEEKS

    assert teo.EXACT_OPTIMISE_MAX_WEEKS == BEST_SEATS_MAX_WEEKS
    seen = []
    real = teo.best_single_moves

    def spy(*args, **kwargs):
        seen.append(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(teo, "best_single_moves", spy)
    start, baseline = _searched(two_move_seed)
    with _flags(start):
        _stage(start, baseline)
    assert len(seen) >= 3
    for kwargs in seen:
        assert kwargs["max_weeks"] == BEST_SEATS_MAX_WEEKS
        assert kwargs["groups"] == ("high_risk", "required") and kwargs["keep"] == 1
        assert 2 <= kwargs["max_checked"] <= teo.ITERATION_MAX_WORK
        assert 0 < kwargs["time_limit"] <= teo.ITERATION_SECONDS


def test_every_solve_of_the_stage_runs_on_one_thread(monkeypatch):
    """HiGHS keeps one thread scheduler per process, so every HiGHS caller asks for one
    thread (the integer steps, by HiGHS' own option); GLOP by mathopt's. Mutations: drop
    either thread setting."""
    seen = []
    real_run = tem._Lp._run
    real_solve = mathopt.solve

    def spy_run(self, message, solver, params, model_params):
        seen.append((solver, params))
        return real_run(self, message, solver, params, model_params)

    def spy_solve(model, solver, *args, params=None, **kwargs):
        seen.append((solver, params))
        return real_solve(model, solver, *args, params=params, **kwargs)

    monkeypatch.setattr(tem._Lp, "_run", spy_run)
    monkeypatch.setattr(mathopt, "solve", spy_solve)
    # Without the rounding, fractional LP answers go to the integer step: run the stage on
    # the boards until one of them reaches it.
    monkeypatch.setattr(tem._Search, "_round", lambda self, *args, **kwargs: None)
    for seed in range(24):
        start, baseline = _searched(seed)
        with _flags(start):
            _stage(start, baseline)
        if any(solver == mathopt.SolverType.HIGHS for solver, _p in seen):
            break
    glop = [p for solver, p in seen if solver == mathopt.SolverType.GLOP]
    highs = [p for solver, p in seen if solver == mathopt.SolverType.HIGHS]
    assert glop and highs
    assert all(p.threads == 1 for p in glop)
    assert all(p.highs.int_options["threads"] == 1 for p in highs)


def test_the_known_callers_of_highs_always_ask_for_one_thread():
    """A new HiGHS caller in the engine must ask for one thread before it is listed here:
    the Optimise worker then never meets a HiGHS scheduler made for more. Mutations: a solve
    site without the option; HiGHS named in another module."""
    callers = {}
    for folder in ("core", "scheduler"):
        for path in (ROOT / folder).rglob("*.py"):
            source = path.read_text(encoding="utf-8")
            if re.search("highs", source, re.IGNORECASE):
                callers[path.relative_to(ROOT).as_posix()] = source
    assert set(callers) == {
        "core/services/teacher_cover.py",
        "core/services/timetable_exact_moves.py",
        "core/services/timetable_exact_seating.py",
        "core/services/timetable_regular_first.py",
    }
    for name, source in callers.items():
        sites = source.count("mathopt.SolverType.HIGHS")
        assert sites >= 1 and source.count('int_options["threads"] = 1') >= sites, name


# ── its place in the code ──────────────────────────────────────────────────

OPTIMISER = ROOT / "core/services/timetable_optimizer_v2.py"


def _parents(tree):
    parents = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node
    return parents


def _ancestors(node, parents):
    while node in parents:
        node = parents[node]
        yield node


def _under_the_switch(node, parents):
    """Inside ``_optimise_current_timetable``, in the body of an ``if exact_stage_on:``."""
    chain = [node, *_ancestors(node, parents)]
    inside_if = any(
        isinstance(parent, ast.If)
        and isinstance(parent.test, ast.Name)
        and parent.test.id == "exact_stage_on"
        and child in parent.body
        for child, parent in zip(chain, chain[1:], strict=False)
    )
    in_function = any(
        isinstance(a, ast.FunctionDef) and a.name == "_optimise_current_timetable" for a in chain
    )
    return inside_if and in_function


def test_only_optimise_current_runs_the_stage_and_only_with_its_switch_on():
    """The switch is read once (``exact_stage_on``); the stage's module is imported, and the
    stage called, only under it. Mutations: call the stage outside the ``if``; import it at
    the top; read the switch twice."""
    tree = ast.parse(OPTIMISER.read_text(encoding="utf-8"))
    parents = _parents(tree)
    imports = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        and node.module == "core.services.timetable_exact_optimise"
    ]
    calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "run_exact_seat_stage"
    ]
    reads = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "is_exact_optimise_enabled"
    ]
    assert len(imports) == 2 and len(calls) == 1 and len(reads) == 1
    assert all(_under_the_switch(node, parents) for node in [*imports, *calls])
    (read,) = reads
    assign = parents[read]
    assert isinstance(assign, ast.Assign) and [t.id for t in assign.targets] == ["exact_stage_on"]
    assert any(
        isinstance(a, ast.FunctionDef) and a.name == "_optimise_current_timetable"
        for a in _ancestors(read, parents)
    )


def test_the_stage_reads_no_display_module_and_no_model():
    """Its inputs are the optimiser's, in memory: never the panel, the previews, Suggest
    moves, the views or the ORM. Mutations: import the quality read or a model."""
    source = (ROOT / "core/services/timetable_exact_optimise.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported = {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)} | {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    for banned in ("move_suggestions", "scenario_quality", "preview", "views", "core.models"):
        assert not [m for m in imported if banned in m], banned
    assert "django.db" not in imported
    assert {m for m in imported if "exact" in m} == {
        "core.services.timetable_exact_moves",
        "core.services.timetable_exact_seating",
    }


def test_the_switch_is_off_unless_asked_for_and_no_deploy_file_asks():
    """The owner's decision, after the bench verdict: nothing in the repository turns it on."""
    settings_source = (ROOT / "config/settings.py").read_text(encoding="utf-8")
    assert re.search(
        r'TIMETABLE_EXACT_OPTIMISE = os\.getenv\("TIMETABLE_EXACT_OPTIMISE", "false"\)',
        settings_source,
    )
    for name in ("render.yaml", ".env.example"):
        assert "TIMETABLE_EXACT_OPTIMISE" not in (ROOT / name).read_text(encoding="utf-8"), name
    from django.conf import settings

    assert settings.TIMETABLE_EXACT_OPTIMISE is False
