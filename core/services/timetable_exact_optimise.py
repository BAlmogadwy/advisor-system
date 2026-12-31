"""Optimise Current's exact seat stage (docs/EXACT-OPTIMISE-DOR.md, step 3).

Behind ``TIMETABLE_EXACT_OPTIMISE`` (default off), after the CP-SAT polish and
before the board is saved, the stage takes re-pattern moves (the local search's
own: one section to another weekly pattern of its catalogue family) that the
proven-best seating says seat more at-risk students or more required requests.
Its key is the exact key ``(high_risk, t1, t2_over)`` of
``timetable_exact_moves.best_single_moves``, lower first. A move is taken only
when all three hold (DoR §4.3):

(a) the structural gates every optional move passes
    (``move_breaks_structural_rule``), today's vetoes against the board in hand
    (``evaluation_vetoes``: ``DayOffPolicy.step``'s inside a day-off scope) and
    the stage-boundary vetoes against the run's baseline (``stage_vetoes``);
(b) the panel's greedy positions 0-3 each no worse than the board in hand's;
(c) the exact key strictly lower: the search lists a row in its ``high_risk``
    or ``required`` group only then. The ``flexible`` group is never read.

(a) and (b) run inside the search's ``admissible`` callback, so every listed
row can be taken. The stage takes the top row (``high_risk`` first, else
``required``) and searches again from the new board, until no row is left or a
budget ends it. It works in memory, on the optimiser's ``sections_by_id``, and
writes nothing: the optimiser saves its board.

Unknown is never better (§4.6): a board in hand that cannot be proven stops the
stage, which keeps the moves it took, each proven better when taken; a moved
board that cannot be proven is not listed. Any other error drops every move
(the board as the stage found it), and the run goes on as with the switch off.
A cancel raised by ``checkpoint`` always propagates.
"""

from __future__ import annotations

import copy
import logging
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from time import perf_counter
from typing import Any

from core.services.instructor_availability import EMPTY_AVAILABILITY, InstructorAvailability
from core.services.timetable_assignment_models import (
    CanonicalPattern,
    SectionMeeting,
    SectionState,
    StudentProfile,
    TimetableEvaluationResult,
    TimetableMove,
)
from core.services.timetable_candidate_eval import evaluate_generated_timetable_candidate
from core.services.timetable_constraints import move_breaks_structural_rule
from core.services.timetable_exact_moves import Move, best_single_moves
from core.services.timetable_exact_seating import ExactSeatingUnavailable
from core.services.timetable_flags import (
    get_exact_optimise_max_moves,
    get_exact_optimise_max_work,
    get_exact_optimise_seconds,
    is_section_day_spread_enabled,
)
from core.services.timetable_local_search_v2 import generate_all_repattern_moves
from core.services.timetable_optimisation_policy import (
    MAX_WORKING_DAYS,
    availability_violation_count,
    current_day_off_policy,
    english_access_verdict,
    english_access_violation_count,
    evaluation_vetoes,
    lost_room_refuses,
    schedule_metrics_of,
    stage_vetoes,
)
from core.services.timetable_room_repair import PatternNotInCatalog, apply_move_to_grid
from core.services.timetable_work_budget import (
    COMPLETED,
    WALL_CEILING,
    WORK_LIMIT,
    record_search_stop,
)

logger = logging.getLogger(__name__)

#: The search-stop record's stage name (``timetable_work_budget``).
STAGE = "exact_seats"
#: The weeks guard of every proof: the panel's own (``BEST_SEATS_MAX_WEEKS``, pinned equal by
#: a test, because the stage does not load the panel's quality module).
EXACT_OPTIMISE_MAX_WEEKS = 150_000
#: Wall-clock ceiling of one iteration (one ``best_single_moves`` call: the proof of the board
#: in hand, then its moves), or the run's time left if less. A backstop: a full share costs
#: about 25 s on the bench's largest board (669: 0.7 s an evaluation, 2-3 s of proofs), so
#: the share ends an iteration first, with more than 2x margin (DoR section 4.5).
ITERATION_SECONDS = 60.0
#: Kept back from an iteration's time for what follows it (applying the move taken, its greedy
#: evaluation and the report), so the stage's own seconds stay within its ceiling.
RESERVE_SECONDS = 2.0
#: Work cap of one iteration: moves proven plus the acceptance rule's greedy evaluations,
#: within the run's work left (less the one evaluation of the move it takes). Sized on 669,
#: where one evaluation costs 0.7 s, so a full share takes about 25 s there.
ITERATION_MAX_WORK = 30
#: The least work an iteration needs: one move judged, proven and taken. With less left, the
#: stage stops (``work_limit``) rather than prove a board whose moves it cannot afford.
ITERATION_MIN_WORK = 3
#: Rows per list: the stage takes only the top row, and every listed row passed the acceptance
#: rule inside the search, so one row is enough.
KEEP = 1
#: The exact goals that make the stage's key, in rank order (DoR §2).
KEY_GOALS = ("high_risk", "t1", "t2_over")
#: The groups the stage reads, in the order it takes their top rows (never ``flexible``).
GROUPS = ("high_risk", "required")

# How the stage stopped (DoR §4.2 step 5, §4.4, §4.6): every value of ``report["stop"]``.
CONVERGED = "converged"
INCOMPLETE = "incomplete"
MOVE_LIMIT = "move_limit"
UNKNOWN_BASE = "unknown_base"
ERROR = "error"
DROPPED_AT_BOUNDARY = "dropped_at_boundary"
SKIPPED = "skipped"
STOPS = (
    CONVERGED,
    INCOMPLETE,
    MOVE_LIMIT,
    WORK_LIMIT,
    WALL_CEILING,
    UNKNOWN_BASE,
    ERROR,
    DROPPED_AT_BOUNDARY,
    SKIPPED,
)
#: Every refusal cause the report counts (``report["refused"]``), in the order they are named.
REFUSALS = (
    "structural",
    "english_v",
    "overload",
    "availability",
    "lost_room",
    "greedy_hard_worse",
    "teacher_rules",
    "baseline_veto",
)


class ExactStageDefect(RuntimeError):
    """The stage's own check failed: a defect, never a verdict. Its moves are dropped."""


# ── the board ──────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class BoardSnapshot:
    """An in-memory board as it is now: every section's object at its key, in order, with its
    time pattern, meetings and room. The search, chain and polish change those fields in
    place, and the polish replaces whole objects, so a restore puts back both."""

    rows: tuple[tuple[str, SectionState, str, tuple[SectionMeeting, ...], str | None], ...]

    @classmethod
    def take(cls, sections_by_id: Mapping[str, SectionState]) -> BoardSnapshot:
        return cls(
            tuple(
                (
                    sid,
                    section,
                    section.pattern_id,
                    tuple(section.meetings),
                    section.assigned_room_id,
                )
                for sid, section in sections_by_id.items()
            )
        )

    def restore(self, sections_by_id: dict[str, SectionState]) -> None:
        sections_by_id.clear()
        for sid, section, pattern_id, meetings, room in self.rows:
            section.pattern_id = pattern_id
            section.meetings = list(meetings)
            section.assigned_room_id = room
            sections_by_id[sid] = section


def board_digest(sections_by_id: Mapping[str, SectionState]) -> tuple:
    """What a restore must give back: every section, in order, the same object, with every
    field a stage could change (its pattern, meetings, room and seats)."""
    return tuple(
        (
            sid,
            id(section),
            section.pattern_id,
            tuple((m.day, m.start_min, m.end_min) for m in section.meetings),
            section.assigned_room_id,
            section.current_enrollment,
            tuple(sorted(section.enrolled_student_ids)),
        )
        for sid, section in sections_by_id.items()
    )


# ── the report ─────────────────────────────────────────────────────────────


@dataclass
class ExactStageOutcome:
    """The stage's report (``result["exact_stage"]``) and, when it kept moves, the greedy
    evaluation of the board it leaves in ``sections_by_id``; None: the board is as the stage
    found it."""

    report: dict[str, Any]
    evaluation: TimetableEvaluationResult | None = None


def exact_counts(goals: Mapping[str, int] | None) -> dict[str, int] | None:
    """A board's proven goals as the report gives them: the key's goals, ``required``
    (T1 + T2 over), ``flexible`` (the other unseated requests) and ``total``."""
    if goals is None:
        return None
    required = int(goals["t1"]) + int(goals["t2_over"])
    return {
        "high_risk": int(goals["high_risk"]),
        "t1": int(goals["t1"]),
        "t2_over": int(goals["t2_over"]),
        "required": required,
        "flexible": int(goals["total"]) - required,
        "total": int(goals["total"]),
    }


def exact_key(goals: Mapping[str, int]) -> tuple[int, ...]:
    return tuple(int(goals[g]) for g in KEY_GOALS)


def rule_counts(evaluation: TimetableEvaluationResult) -> dict[str, int | None]:
    """A board's rule counts, the bench bar's ``STAGE_RULE_KEYS``: English V, overloads,
    teaching-time violations, day-off breaches (the policy's breach vector summed; 0 without a
    day-off policy, which has nothing to breach; None when the policy cannot read the board)
    and the teachers on five days."""
    metrics = schedule_metrics_of(evaluation)
    policy = current_day_off_policy()
    breaches: int | None = 0
    if policy is not None:
        measured = policy.measure(metrics, tuple(evaluation.lexicographic_score))
        breaches = None if measured is None else sum(measured.breaches)
    days = metrics.get("working_days_by_instructor") or {}
    return {
        "english_v": english_access_violation_count(evaluation),
        "overloads": int(evaluation.instructor_overload_count),
        "availability": availability_violation_count(evaluation),
        "day_off_breaches": breaches,
        "five_day_teachers": sum(1 for d in days.values() if int(d) > MAX_WORKING_DAYS),
    }


# ── the stage ──────────────────────────────────────────────────────────────


@dataclass
class _Share:
    """One iteration's work: its cap, the acceptance rule's greedy evaluations and admissions,
    and whether the cap made the rule refuse a move unjudged."""

    budget: int
    evaluations: int = 0
    admitted: int = 0
    capped: bool = False


@dataclass
class _Run:
    sections_by_id: dict[str, SectionState]
    pattern_catalog: dict[str, list[CanonicalPattern]]
    student_profiles: Mapping[str, StudentProfile]
    course_rigidity: Mapping[str, float]
    course_tiers: Mapping[str, str]
    section_instructor_ids: Mapping[str, frozenset[int]] | None
    locked_section_ids: set[str]
    instructor_availability: InstructorAvailability
    baseline: TimetableEvaluationResult
    max_moves: int
    max_work: int
    day_spread: bool
    #: The greedy evaluation of the board in hand, and of the board the stage found.
    board: TimetableEvaluationResult | None = None
    first: TimetableEvaluationResult | None = None
    #: The proven goals of the board in hand, and of the board the stage found.
    goals: dict[str, int] | None = None
    first_goals: dict[str, int] | None = None
    work: int = 0
    evaluations: int = 0
    checked: int = 0
    iterations: int = 0
    timed_out: bool = False
    moves: list[dict[str, Any]] = field(default_factory=list)
    refused: Counter = field(default_factory=Counter)
    share: _Share | None = None

    # ── greedy ──
    def evaluate(self) -> TimetableEvaluationResult:
        """The panel's greedy evaluation of the board now in ``sections_by_id``, as the local
        search makes it; one unit of work."""
        self.evaluations += 1
        self.work += 1
        return evaluate_generated_timetable_candidate(
            candidate_id="exact_seats",
            generated_sections=list(self.sections_by_id.values()),
            student_profiles=self.student_profiles,
            course_rigidity=self.course_rigidity,
            section_instructor_ids=self.section_instructor_ids,
            course_tiers=self.course_tiers,
        )

    def refusal(self, moved: TimetableEvaluationResult) -> str | None:
        """None when ``moved`` passes (a) and (b) against the board in hand, else the cause.
        The decision is exactly (a) and (b); the cause only names, for the report, the first
        rule of ``REFUSALS`` it breaks."""
        here = self.board
        assert here is not None
        new, old = tuple(moved.lexicographic_score), tuple(here.lexicographic_score)
        hard_worse = len(new) != len(old) or any(
            n > o for n, o in zip(new[:4], old[:4], strict=True)
        )
        if not evaluation_vetoes(moved, here):
            if english_access_verdict(moved, here, here) == "refuse":
                return "english_v"
            if moved.instructor_overload_count > here.instructor_overload_count:
                return "overload"
            if availability_violation_count(moved) > availability_violation_count(here):
                return "availability"
            if lost_room_refuses(moved, here, here):
                return "lost_room"
            return "greedy_hard_worse" if hard_worse else "teacher_rules"
        if hard_worse:
            return "greedy_hard_worse"
        if not stage_vetoes(moved, self.baseline):
            return "baseline_veto"
        return None

    def breaks_structure(self, move: TimetableMove, snapshot: Any) -> bool:
        return move_breaks_structural_rule(
            [snapshot],
            {move.section_id_a},
            self.sections_by_id,
            self.section_instructor_ids,
            self.instructor_availability,
            day_spread=self.day_spread,
        )

    def judge(self, move: TimetableMove) -> str | None:
        """Apply ``move``, judge the moved board, put the board back. None when the move may
        be taken, else its refusal's cause."""
        snapshot = apply_move_to_grid(move, self.sections_by_id, self.pattern_catalog)
        try:
            if self.breaks_structure(move, snapshot):
                return "structural"
            return self.refusal(self.evaluate())
        finally:
            for snap in snapshot.snapshots:
                section = self.sections_by_id[snap.section_id]
                section.pattern_id = snap.old_pattern_id
                section.meetings = list(snap.old_meetings)
                section.assigned_room_id = snap.old_room_id

    # ── one iteration ──
    def candidates(self) -> tuple[list[Move], dict[int, TimetableMove]]:
        """The local search's own re-pattern moves of the board in hand (locked, external and
        online sections excluded), each as a ``Move`` of the section's whole pattern after
        it, keyed by its index in the generated list."""
        moves: list[Move] = []
        by_key: dict[int, TimetableMove] = {}
        generated = generate_all_repattern_moves(
            self.sections_by_id,
            self.pattern_catalog,
            None,
            locked_section_ids=self.locked_section_ids,
        )
        for index, move in enumerate(generated):
            section = self.sections_by_id[move.section_id_a]
            before = (section.pattern_id, section.meetings, section.assigned_room_id)
            try:
                apply_move_to_grid(move, self.sections_by_id, self.pattern_catalog)
            except PatternNotInCatalog:
                continue  # as the local search: a pattern the course's policy refuses
            meetings = tuple(section.meetings)
            section.pattern_id, section.meetings, section.assigned_room_id = before
            moves.append(Move(key=index, section_id=move.section_id_a, meetings=meetings))
            by_key[index] = move
        return moves, by_key

    def accept(self, by_key: Mapping[int, TimetableMove]) -> Callable[[Move], bool]:
        """``best_single_moves``' ``admissible``: parts (a) and (b), within the work cap."""

        def admissible(candidate: Move) -> bool:
            share = self.share
            assert share is not None
            # A judged move costs a greedy evaluation and, admitted, a proof: once that could
            # pass the iteration's work, every move is refused unjudged (never a verdict).
            if share.capped or share.evaluations + share.admitted + 2 > share.budget:
                share.capped = True
                return False
            # The share pays for the evaluations the judgement made: a move the structural
            # gates refuse makes none (a quarter of a millisecond, against 0.7 s for an
            # evaluation on the bench's largest board), so it costs no work.
            evaluations = self.evaluations
            cause = self.judge(by_key[candidate.key])
            share.evaluations += self.evaluations - evaluations
            if cause is not None:
                self.refused[cause] += 1
                return False
            share.admitted += 1
            return True

        return admissible

    def step(self, time_limit: float) -> str | None:
        """One iteration: prove the board in hand, rank its moves, take the top row. Returns
        the stop, or None to search again."""
        moves, by_key = self.candidates()
        self.share = share = _Share(
            # One unit is kept for the evaluation of the move taken, so the run's work never
            # passes its cap.
            budget=max(0, min(ITERATION_MAX_WORK, self.max_work - self.work - 1))
        )
        deadline = perf_counter() + time_limit
        self.iterations += 1
        found = best_single_moves(
            [copy.copy(s) for s in self.sections_by_id.values()],
            self.student_profiles,
            self.course_tiers,
            moves,
            admissible=self.accept(by_key),
            keep=KEEP,
            time_limit=time_limit,
            max_weeks=EXACT_OPTIMISE_MAX_WEEKS,
            max_checked=share.budget,
            groups=GROUPS,
        )
        complete = bool(found["complete"])
        timed_out = not complete and perf_counter() >= deadline
        self.checked += int(found["checked"])
        self.work += int(found["checked"])
        if found["layout"] != "tiered":
            raise ExactStageDefect("the exact search ranked a legacy layout")
        proven = {goal: int(value) for goal, value in found["goals"].items()}
        if self.goals is not None and proven != self.goals:
            raise ExactStageDefect(
                f"the board in hand proves {proven}; its move proved {self.goals}"
            )
        if self.first_goals is None:
            self.first_goals = proven
        self.goals = proven
        capped = share.capped or (not complete and int(found["checked"]) >= share.budget)
        rows = next(
            (found["groups"][g]["unlocked"] for g in GROUPS if found["groups"][g]["unlocked"]), []
        )
        if rows:
            self.take(rows[0], by_key)
            if timed_out and not capped:
                self.timed_out = True
                return WALL_CEILING
            return MOVE_LIMIT if len(self.moves) >= self.max_moves else None
        if capped:
            return WORK_LIMIT
        if timed_out:
            self.timed_out = True
            return WALL_CEILING
        return CONVERGED if complete else INCOMPLETE

    def take(self, row: Mapping[str, Any], by_key: Mapping[int, TimetableMove]) -> None:
        """Apply the top row's move for good, after judging it again."""
        goals = {goal: int(value) for goal, value in row["goals"].items()}
        if self.goals is None or not exact_key(goals) < exact_key(self.goals):
            raise ExactStageDefect(f"a listed row is not better by the exact key: {row}")
        move = by_key[row["move"]]
        from_pattern = self.sections_by_id[move.section_id_a].pattern_id
        snapshot = apply_move_to_grid(move, self.sections_by_id, self.pattern_catalog)
        if self.breaks_structure(move, snapshot):
            raise ExactStageDefect(f"the move taken breaks a structural gate: {move}")
        moved = self.evaluate()
        cause = self.refusal(moved)
        if cause is not None:
            raise ExactStageDefect(f"the move taken is refused when judged again ({cause}): {move}")
        self.board = moved
        self.goals = goals
        self.moves.append(
            {
                "section": move.section_id_a,
                "from": from_pattern,
                "to": move.to_pattern_id_a,
                "exact": exact_counts(goals),
            }
        )


def run_exact_seat_stage(
    *,
    sections_by_id: dict[str, SectionState],
    pattern_catalog: dict[str, list[CanonicalPattern]],
    student_profiles: Mapping[str, StudentProfile],
    course_rigidity: Mapping[str, float],
    course_tiers: Mapping[str, str] | None,
    section_instructor_ids: Mapping[str, frozenset[int]] | None,
    locked_section_ids: set[str],
    baseline: TimetableEvaluationResult,
    start: str,
    checkpoint: Callable[[], None] | None = None,
    instructor_availability: InstructorAvailability = EMPTY_AVAILABILITY,
) -> ExactStageOutcome:
    """Run the stage on the board now in ``sections_by_id``; ``start`` names it for the report
    (``"search"``: the board the search left; ``"baseline"``: the run's start, which the caller
    restored). Every move is judged against the run's ``baseline`` evaluation too. See the
    module docstring and DoR §4.

    Never raises but for a cancel from ``checkpoint``. Returns the report and, when the stage
    kept moves, the evaluation of its board; otherwise ``sections_by_id`` holds the board it
    found, in the same objects."""
    started = perf_counter()
    ceiling = get_exact_optimise_seconds()
    report: dict[str, Any] = {
        "ran": False,
        "reason": None,
        "stop": None,
        "start": start,
        "before": None,
        "after": None,
        "moves": [],
        "iterations": 0,
        "checked": 0,
        "greedy_evaluations": 0,
        "work": 0,
        "work_limit": get_exact_optimise_max_work(),
        "move_limit": get_exact_optimise_max_moves(),
        "seconds": 0.0,
        "ceiling_seconds": ceiling,
        "greedy_before": None,
        "greedy_after": None,
        "rules_before": None,
        "rules_after": None,
        "refused": {},
    }
    if course_tiers is None:  # the legacy layout (DoR §4.1)
        report.update(reason="legacy_layout", stop=SKIPPED)
        return ExactStageOutcome(report)

    found = BoardSnapshot.take(sections_by_id)
    run = _Run(
        sections_by_id=sections_by_id,
        pattern_catalog=pattern_catalog,
        student_profiles=student_profiles,
        course_rigidity=course_rigidity,
        course_tiers=course_tiers,
        section_instructor_ids=section_instructor_ids,
        locked_section_ids=set(locked_section_ids),
        instructor_availability=instructor_availability,
        baseline=baseline,
        max_moves=int(report["move_limit"]),
        max_work=int(report["work_limit"]),
        day_spread=is_section_day_spread_enabled(),
    )
    report["ran"] = True
    deadline = started + ceiling
    stop: str | None = None
    if run.max_moves < 1 or run.max_work < 1:
        # Nothing the stage could take: it reads nothing either.
        return _finish(run, report, MOVE_LIMIT if run.max_moves < 1 else WORK_LIMIT, started)
    try:
        run.first = run.board = run.evaluate()
        report["greedy_before"] = list(run.first.lexicographic_score)
        report["rules_before"] = rule_counts(run.first)
    except Exception as exc:
        if checkpoint:
            checkpoint()
        return _dropped(run, report, found, started, exc)

    while stop is None:
        if checkpoint:
            checkpoint()  # outside the error handling: a cancel always propagates
        if run.work + ITERATION_MIN_WORK > run.max_work:
            stop = WORK_LIMIT
            break
        time_limit = min(ITERATION_SECONDS, deadline - perf_counter() - RESERVE_SECONDS)
        if time_limit <= 0:
            run.timed_out = True
            stop = WALL_CEILING
            break
        try:
            stop = run.step(time_limit)
        except ExactSeatingUnavailable as exc:
            # The board in hand cannot be proven: the moves taken stay, each proven better.
            stop = UNKNOWN_BASE
            report["reason"] = exc.reason
            run.timed_out = exc.reason == "out_of_time"
            if exc.reason == "not_proven":
                logger.warning("Exact seat stage: the board in hand is not proven: %s", exc)
        except Exception as exc:
            if checkpoint:
                checkpoint()  # a cancel that arrives with an error still wins
            return _dropped(run, report, found, started, exc)

    if run.moves and run.board is not None and not stage_vetoes(run.board, baseline):
        # The backstop (DoR §4.4): every move passed the boundary vetoes against the
        # baseline, so a failure here is a defect.
        logger.error("Exact seat stage: its board fails the stage-boundary vetoes; moves dropped")
        found.restore(sections_by_id)
        report["dropped_moves"] = len(run.moves)
        run.moves, run.board, run.goals = [], run.first, run.first_goals
        stop = DROPPED_AT_BOUNDARY
    return _finish(run, report, stop, started)


def _dropped(
    run: _Run, report: dict[str, Any], found: BoardSnapshot, started: float, exc: Exception
) -> ExactStageOutcome:
    """An error (DoR §4.6): the board as the stage found it, every move dropped. Called inside
    the ``except`` block, so the log carries the traceback."""
    found.restore(run.sections_by_id)
    logger.exception("Exact seat stage failed; its moves are dropped")
    report["reason"] = f"{type(exc).__name__}: {exc}"[:300]
    report["dropped_moves"] = len(run.moves)
    run.moves, run.board, run.goals = [], run.first, run.first_goals
    return _finish(run, report, ERROR, started)


def _finish(
    run: _Run, report: dict[str, Any], stop: str | None, started: float
) -> ExactStageOutcome:
    report.update(
        stop=stop,
        before=exact_counts(run.first_goals),
        after=exact_counts(run.goals),
        moves=run.moves,
        iterations=run.iterations,
        checked=run.checked,
        greedy_evaluations=run.evaluations,
        work=run.work,
        refused={cause: run.refused[cause] for cause in REFUSALS if run.refused[cause]},
    )
    if run.board is not None:
        report["greedy_after"] = list(run.board.lexicographic_score)
        try:
            report["rules_after"] = rule_counts(run.board)
        except Exception:  # the report never fails the run
            logger.exception("Exact seat stage: the rule counts of its board failed")
    seconds = perf_counter() - started
    report["seconds"] = round(seconds, 3)
    record_search_stop(
        STAGE,
        WALL_CEILING if run.timed_out else WORK_LIMIT if stop == WORK_LIMIT else COMPLETED,
        work=run.work,
        work_limit=run.max_work,
        seconds=seconds,
        ceiling_seconds=report["ceiling_seconds"],
    )
    return ExactStageOutcome(report, run.board if run.moves else None)
