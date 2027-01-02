"""The best single-meeting moves of a board, by the exact seat counts.

``timetable_exact_seating`` proves the fewest unseated students and requests a
board allows. This module asks the same question of every board one move away:
one meeting of one section at another time, everything else as it is. It
returns, for each group of goals, the moves whose proven-best seating is best,
best first, and how far the search got. Every count it returns is proven; what
the search may leave unproven when time runs out is only whether a better move
exists, and it says so (``complete``).

A move's counts are the exact module's, with the same rules and goals, on the
moved board (the move's section at its new weekly pattern: Suggest moves gives
one meeting at another time, the exact seat stage a whole re-pattern, which may
move several meetings of the section; the search compares whole patterns either
way). Moves are grouped
by the first goal they improve, in the order the counts rank them:

- tiered: ``high_risk`` (seats more high-risk students), ``required`` (fewer
  unseated T1 requests or T2 requests over tolerance, at-risk students as
  now), ``flexible`` (fewer unseated requests in all, the goals above as now);
- legacy: ``students`` (fewer tier-A students, or students, with an unseated
  course), ``total`` (fewer unseated requests, the students as now).

Within a group, moves rank by the goals from the group's first one on, one row
per section (its best move). A move that makes an earlier goal worse is in no
group. ``best`` lists any move; ``unlocked`` only moves of an unlocked meeting.

The search, from cheapest to dearest:

1. the board itself, solved once; each goal's final LP (its prices and basis)
   is kept;
2. a lower bound for every move from those prices (a Lagrangian bound: the
   prices stay, the moved section's old seats leave, its new weeks are priced
   in, at most its free seats taken). A move whose bound does not improve the
   board cannot improve it;
3. dominance: two moves of one section differ only in the sections their new
   pattern clashes with. When one clashes with fewer (a subset), every seating
   of the other is a seating of it, so it is at least as good. A move that one
   which cannot improve dominates cannot improve either, and within a group a
   dominated move never beats its dominator;
4. branch and bound: the remaining moves, dominators first, each proven goal
   by goal, and only while it could still make a list: each goal's LP starts
   from the board's own basis for that goal, so a move costs a few pivots.

Display only, with one exception: it reads the same inputs as the panel and
writes nothing, and no engine reads it except Optimise Current's exact seat
stage (``timetable_exact_optimise``), behind ``TIMETABLE_EXACT_OPTIMISE``, which
takes the top row of its at-risk and required groups
(docs/EXACT-OPTIMISE-DOR.md). It solves its own LPs (GLOP) and integer steps
(HiGHS, one thread) from arrays built for each solve, which is what makes
hundreds of boards affordable in one request. Its rules are the exact module's,
so a change to the greedy seating's rules must change both.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Callable, Collection, Hashable, Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from time import perf_counter
from typing import Any

from core.services.timetable_assignment_models import (
    SectionMeeting,
    SectionState,
    StudentProfile,
)
from core.services.timetable_exact_seating import (
    _INT_EPS,
    _PER_GROUP,
    _PRICE_EPS,
    _RC_CHECK_EPS,
    _T2_OVER,
    MAX_WEEKS,
    ExactSeatingUnavailable,
    _Board,
    _fold_sections,
    _group_students,
    _Groups,
    _list_weeks,
    _recheck,
    _Rules,
    _rules,
)

#: Rows per list: the best moves of each group, one per section.
DEFAULT_KEEP = 3
#: Wall-clock budget for one search, the board's own solve included.
DEFAULT_TIME_LIMIT_SECONDS = 20.0
#: The groups of goals, in the order the counts rank them.
TIERED_GROUPS = (
    ("high_risk", ("high_risk",)),
    ("required", ("t1", _T2_OVER)),
    ("flexible", ("total",)),
)
LEGACY_GROUPS = (("students", ("tier_a_students", "students")), ("total", ("total",)))
#: The lists of each group: any move, and only moves of an unlocked meeting.
LISTS = ("best", "unlocked")
#: A bound's slack before it is rounded up to a whole count.
_BOUND_EPS = 1e-6
#: Below this a group can gain from a new section of a course (the course screen).
_GAIN_EPS = 1e-7
#: A proven move's group when it improves no goal (equal, or worse first).
_NO_GROUP = -1


@dataclass(frozen=True)
class Move:
    """One section at another weekly pattern: one of its meetings at another
    time (Suggest moves), or several (a re-pattern of the exact seat stage).

    ``key`` is the caller's name for the move, returned as given. ``meetings``
    is the section's whole weekly pattern after the move (the moved meetings at
    their new times, the others as they are), as ``SectionState.meetings``
    holds it; the search compares whole patterns. ``locked``: a moved meeting is
    locked, so the move needs it unlocked first.
    """

    key: Hashable
    section_id: str
    meetings: tuple[SectionMeeting, ...]
    locked: bool = False


def _masks_of(meetings: Sequence[SectionMeeting]) -> tuple[tuple[int, int], ...]:
    by_day: dict[int, int] = defaultdict(int)
    for meeting in meetings:
        by_day[meeting.day] |= meeting.mask
    return tuple(sorted(by_day.items()))


def _clash(a: tuple[tuple[int, int], ...], b: tuple[tuple[int, int], ...]) -> bool:
    days = dict(a)
    return any(days.get(day, 0) & mask for day, mask in b)


# ── the board's arrays ────────────────────────────────────────────────


@dataclass
class _Arrays:
    """Weeks as arrays: their group, their sections (padded with ``pad_rep``),
    the T2 courses they skip (padded with ``pad_t2``) and what they cost on
    each week goal."""

    gidx: Any
    secs: Any
    t2: Any
    coef: dict[str, Any]

    def rows(self, idx: Any) -> _Arrays:
        return _Arrays(
            self.gidx[idx], self.secs[idx], self.t2[idx], {g: v[idx] for g, v in self.coef.items()}
        )


class _Joined(Sequence):
    """Two lists read as one: the board's weeks, then a move's own."""

    def __init__(self, first: Sequence, second: Sequence) -> None:
        self.first = first
        self.second = second
        self.cut = len(first)

    def __len__(self) -> int:
        return self.cut + len(self.second)

    def __getitem__(self, j: Any) -> Any:
        return self.first[j] if j < self.cut else self.second[j - self.cut]


@dataclass
class _WeekLists:
    """What ``_recheck`` reads of the weeks: their group, sections and choices."""

    group: Sequence[int]
    secs: Sequence[tuple[int, ...]]
    week: Sequence[tuple[int, ...]]


@dataclass
class _Caps:
    """What ``_recheck`` reads of a board: each folded section's free seats."""

    rep_cap: list[int]


@dataclass
class _View:
    """One board to solve: the base board, or the base board with one move made.

    ``caps`` has one more entry than the base board has folded sections: the
    moved section's new time, when it is a time no section of its course has.
    Its weeks are the base board's then the move's own (``extra``), so a base
    week keeps its index on every board. ``pool`` (moved boards): the weeks
    priced first, before every week is (the base board's LP weeks and the
    move's own), with their arrays."""

    arrays: _Arrays
    weeks: _WeekLists
    caps: list[int]
    pool: Any = None
    pool_arrays: _Arrays | None = None
    extra: int = 0

    @property
    def board(self) -> _Caps:
        return _Caps(self.caps)


def _pad(rows: Sequence[Sequence[int]], fill: int, np: Any) -> Any:
    width = max(1, max((len(row) for row in rows), default=1))
    out = np.full((len(rows), width), fill, dtype=np.int64)
    for j, row in enumerate(rows):
        out[j, : len(row)] = row
    return out


def _stack(a: Any, b: Any, fill: int, np: Any) -> Any:
    width = max(a.shape[1], b.shape[1])
    if a.shape[1] < width:
        a = np.hstack([a, np.full((a.shape[0], width - a.shape[1]), fill, dtype=np.int64)])
    if b.shape[1] < width:
        b = np.hstack([b, np.full((b.shape[0], width - b.shape[1]), fill, dtype=np.int64)])
    return np.vstack([a, b])


def _join(a: _Arrays, b: _Arrays, pad_rep: int, pad_t2: int, np: Any) -> _Arrays:
    return _Arrays(
        gidx=np.concatenate([a.gidx, b.gidx]),
        secs=_stack(a.secs, b.secs, pad_rep, np),
        t2=_stack(a.t2, b.t2, pad_t2, np),
        coef={g: np.concatenate([a.coef[g], b.coef[g]]) for g in a.coef},
    )


# ── the LP and its whole-number search, built from arrays ─────────────


@dataclass
class _Basis:
    """A simplex basis: the status of each week it names (any other week is at
    0), of the over and goal variables (``tail``) and of every row."""

    weeks: Any
    status: Any
    tail: Any
    rows: Any


@dataclass
class _Answer:
    """One LP solve: its value, the active weeks' values and reduced costs as the
    solver gives them, its prices (``mu`` per group, ``pi`` per folded section,
    ``rho`` per T2 course, ``sigma`` per goal) and its final basis."""

    z: float
    x: Any
    solver_rc: Any
    mu: Any
    pi: Any
    rho: Any
    sigma: dict[str, float]
    basis: _Basis


class _Lp:
    """The seating model of one board, as ``timetable_exact_seating`` states it,
    with one variable per goal: each goal's row sets its variable to the goal's
    count, the goal being solved is the objective, and a goal already solved is
    held by its variable's upper bound. Built afresh as a model message for
    every solve (no model objects, so no per-coefficient Python work), solved
    by GLOP (the LP, from a basis when one is given) or HiGHS (the whole-number
    search, one thread)."""

    def __init__(self, groups: _Groups, rules: _Rules, t2_courses: list[str], reps: int) -> None:
        import numpy as np
        from ortools.math_opt import model_parameters_pb2, model_pb2, result_pb2, solution_pb2
        from ortools.math_opt.core.python import solver as core
        from ortools.math_opt.python import callback, init_arguments, mathopt, model_parameters

        self.np = np
        self.model_pb2 = model_pb2
        self.result_pb2 = result_pb2
        self.model_parameters_pb2 = model_parameters_pb2
        self.core = core
        self.mathopt = mathopt
        self.at_lower = solution_pb2.BASIS_STATUS_AT_LOWER_BOUND
        self.basic = solution_pb2.BASIS_STATUS_BASIC
        self.goals = rules.goals
        self.sizes = np.array(groups.sizes, dtype=np.float64)
        self.groups = len(groups.sizes)
        self.reps = reps  # cap rows: the base board's, then the moved section's new time
        self.t2 = len(t2_courses)
        self.cap_row = self.groups
        self.t2_row = self.cap_row + reps + 1
        self.goal_row = self.t2_row + self.t2
        self.rows = self.goal_row + len(self.goals)
        self.tolerance = np.array([rules.tolerance_of(c) for c in t2_courses], dtype=np.float64)
        self.init = init_arguments.StreamableSolverInitArguments().to_proto()
        self.callbacks = callback.CallbackRegistration().to_proto()
        # Every price and reduced cost, and only the values that are not 0.
        self.model_params = model_parameters.ModelSolveParameters(
            variable_values_filter=mathopt.SparseVectorFilter(skip_zero_values=True)
        ).to_proto()

    def _message(
        self,
        arrays: _Arrays,
        idx: Any,
        caps: Sequence[int],
        holds: Mapping[str, float],
        goal: str,
        *,
        whole: bool,
    ) -> Any:
        """The model message: ``idx`` are the weeks it has (in this order), then
        one over variable per T2 course, then one variable per goal."""
        np = self.np
        n = len(idx)
        count = n + self.t2 + len(self.goals)
        col = np.arange(n, dtype=np.int64)
        parts_r = [arrays.gidx[idx]]
        parts_c = [col]
        parts_v = [np.ones(n)]
        secs = arrays.secs[idx]
        live = secs != self.reps + 1
        parts_r.append(self.cap_row + secs[live])
        parts_c.append(np.broadcast_to(col[:, None], secs.shape)[live])
        parts_v.append(np.ones(int(live.sum())))
        t2 = arrays.t2[idx]
        live = t2 != self.t2
        parts_r.append(self.t2_row + t2[live])
        parts_c.append(np.broadcast_to(col[:, None], t2.shape)[live])
        parts_v.append(-np.ones(int(live.sum())))
        for k, name in enumerate(self.goals):
            if name == _T2_OVER:
                over = np.arange(self.t2, dtype=np.int64)
                parts_r.append(self.t2_row + over)
                parts_c.append(n + over)
                parts_v.append(np.ones(self.t2))
                parts_r.append(np.full(self.t2, self.goal_row + k, dtype=np.int64))
                parts_c.append(n + over)
                parts_v.append(-np.ones(self.t2))
                continue
            coef = arrays.coef[name][idx]
            nonzero = coef != 0
            parts_r.append(np.full(int(nonzero.sum()), self.goal_row + k, dtype=np.int64))
            parts_c.append(col[nonzero])
            parts_v.append(-coef[nonzero])
        goal_vars = n + self.t2 + np.arange(len(self.goals), dtype=np.int64)
        parts_r.append(self.goal_row + np.arange(len(self.goals), dtype=np.int64))
        parts_c.append(goal_vars)
        parts_v.append(np.ones(len(self.goals)))
        rows = np.concatenate(parts_r)
        cols = np.concatenate(parts_c)
        vals = np.concatenate(parts_v)
        order = np.lexsort((cols, rows))

        message = self.model_pb2.ModelProto()
        variables = message.variables
        variables.ids.extend(range(count))
        inf = math.inf
        upper = (self.sizes[arrays.gidx[idx]].tolist() if whole else [inf] * n) + [inf] * self.t2
        for name in self.goals:
            upper.append(float(holds[name]) if name in holds else inf)
        variables.lower_bounds.extend([0.0] * (n + self.t2) + [-inf] * len(self.goals))
        variables.upper_bounds.extend(upper)
        variables.integers.extend([whole] * n + [False] * (self.t2 + len(self.goals)))
        constraints = message.linear_constraints
        constraints.ids.extend(range(self.rows))
        lower = self.sizes.tolist() + [-inf] * (self.reps + 1) + (-self.tolerance).tolist()
        lower += [0.0] * len(self.goals)
        upper_rows = self.sizes.tolist() + [float(c) for c in caps] + [inf] * self.t2
        upper_rows += [0.0] * len(self.goals)
        constraints.lower_bounds.extend(lower)
        constraints.upper_bounds.extend(upper_rows)
        matrix = message.linear_constraint_matrix
        matrix.row_ids.extend(rows[order].tolist())
        matrix.column_ids.extend(cols[order].tolist())
        matrix.coefficients.extend(vals[order].tolist())
        message.objective.maximize = False
        message.objective.linear_coefficients.ids.append(int(goal_vars[self.goals.index(goal)]))
        message.objective.linear_coefficients.values.append(1.0)
        return message

    def _run(self, message: Any, solver: Any, params: Any, model_params: Any) -> Any:
        return self.core.solve(
            message, solver.value, self.init, params, model_params, None, self.callbacks, None, None
        )

    def _start(self, idx: Any, start: _Basis) -> Any:
        """The solve's model parameters with ``start`` as its first basis: the
        weeks it names keep their status, every other week starts at 0."""
        np = self.np
        status = np.full(len(idx), self.at_lower, dtype=np.int64)
        if len(start.weeks) and len(idx):
            pos = np.minimum(np.searchsorted(start.weeks, idx), len(start.weeks) - 1)
            hit = start.weeks[pos] == idx
            status[hit] = start.status[pos[hit]]
        params = self.model_parameters_pb2.ModelSolveParametersProto()
        params.CopyFrom(self.model_params)
        basis = params.initial_basis
        count = len(idx) + len(start.tail)
        basis.variable_status.ids.extend(range(count))
        basis.variable_status.values.extend(status.tolist() + start.tail.tolist())
        basis.constraint_status.ids.extend(range(self.rows))
        basis.constraint_status.values.extend(start.rows.tolist())
        return params

    def _dense(self, vector: Any, size: int, fill: float) -> Any:
        np = self.np
        out = np.full(size, fill)
        if len(vector.ids):
            out[np.fromiter(vector.ids, dtype=np.int64)] = np.fromiter(
                vector.values, dtype=np.float64
            )
        return out

    def solve(
        self,
        arrays: _Arrays,
        idx: Any,
        caps: Sequence[int],
        holds: Mapping[str, float],
        goal: str,
        seconds: float,
        start: _Basis | None,
    ) -> _Answer:
        """The LP on the weeks ``idx`` (GLOP, from ``start`` when given),
        refused unless proven optimal."""
        np = self.np
        mathopt = self.mathopt
        message = self._message(arrays, idx, caps, holds, goal, whole=False)
        params = mathopt.SolveParameters(time_limit=timedelta(seconds=seconds), threads=1)
        model_params = self.model_params if start is None else self._start(idx, start)
        result = self._run(message, mathopt.SolverType.GLOP, params.to_proto(), model_params)
        self._refuse_unless_optimal(result, "LP")
        solution = result.solutions[0]
        n = len(idx)
        count = n + self.t2 + len(self.goals)
        x = self._dense(solution.primal_solution.variable_values, count, 0.0)
        duals = self._dense(solution.dual_solution.dual_values, self.rows, 0.0)
        rc = self._dense(solution.dual_solution.reduced_costs, count, 0.0)
        status = self._dense(solution.basis.variable_status, count, self.at_lower)
        rows = self._dense(solution.basis.constraint_status, self.rows, self.at_lower)
        return _Answer(
            z=solution.primal_solution.objective_value,
            x=x[:n],
            solver_rc=rc[:n],
            mu=duals[: self.groups],
            pi=duals[self.cap_row : self.t2_row],
            rho=duals[self.t2_row : self.goal_row],
            sigma={name: float(duals[self.goal_row + k]) for k, name in enumerate(self.goals)},
            basis=_Basis(
                weeks=idx,
                status=status[:n].astype(np.int64),
                tail=status[n:].astype(np.int64),
                rows=rows.astype(np.int64),
            ),
        )

    def whole(
        self,
        arrays: _Arrays,
        keep: Any,
        caps: Sequence[int],
        holds: Mapping[str, float],
        goal: str,
        target: int,
        seconds: float,
        *,
        presolve: bool = True,
    ) -> tuple[int, dict[int, int]] | None:
        """The best whole answer worth at most ``target`` on the weeks in ``keep``,
        the goals in ``holds`` held; ``None`` when there is none (HiGHS)."""
        np = self.np
        mathopt = self.mathopt
        if len(np.unique(arrays.gidx[keep])) < self.groups:
            return None  # some group has no week here: nothing whole on this set
        message = self._message(arrays, keep, caps, {**holds, goal: target}, goal, whole=True)
        params = mathopt.SolveParameters(
            time_limit=timedelta(seconds=seconds),
            relative_gap_tolerance=0.0,
            absolute_gap_tolerance=0.5,  # every goal is a whole number
        )
        # One thread, as every solver of the app (mathopt's own ``threads`` is
        # refused for HiGHS).
        params.highs.int_options["threads"] = 1
        if not presolve:
            params.highs.string_options["presolve"] = "off"
        result = self._run(message, mathopt.SolverType.HIGHS, params.to_proto(), self.model_params)
        reason = result.termination.reason
        if reason in (
            self.result_pb2.TERMINATION_REASON_INFEASIBLE,
            self.result_pb2.TERMINATION_REASON_INFEASIBLE_OR_UNBOUNDED,
        ):
            return None
        self._refuse_unless_optimal(result, "integer step")
        solution = result.solutions[0].primal_solution
        values = dict(
            zip(solution.variable_values.ids, solution.variable_values.values, strict=True)
        )
        chosen = {int(keep[i]): round(values.get(i, 0.0)) for i in range(len(keep))}
        return round(solution.objective_value), {j: v for j, v in chosen.items() if v}

    def _refuse_unless_optimal(self, result: Any, what: str) -> None:
        term = result.termination
        if term.reason == self.result_pb2.TERMINATION_REASON_OPTIMAL:
            return
        timed_out = term.limit == self.result_pb2.LIMIT_TIME
        raise ExactSeatingUnavailable(
            f"{what} ended {self.result_pb2.TerminationReasonProto.Name(term.reason)}",
            reason="out_of_time" if timed_out else "not_proven",
        )


# ── one board, solved goal by goal ────────────────────────────────────


@dataclass
class _Stage:
    """A goal's final LP on the base board: its prices (for the bounds) and its
    basic weeks with their basis (where every moved board starts that goal)."""

    z: float
    mu: Any
    pi: Any
    rho: Any
    sigma: dict[str, float]
    start: _Basis


@dataclass
class _Candidate:
    move: Move
    index: int
    rep: int  # the section's folded section on the base board
    free: int
    course: str
    masks: tuple[tuple[int, int], ...]
    fold: int | None  # a folded section of its course already at the new time
    clash: frozenset[int] = frozenset()
    bound: tuple[float, ...] = ()
    goals: tuple[int, ...] = ()  # proven so far, in goal order
    complete: bool = False  # every goal proven
    group: int | None = None  # the group it first improves; _NO_GROUP: none; None: not known
    admissible: bool | None = None


@dataclass
class _Entry:
    key: tuple[int, ...]
    candidate: _Candidate


class _Search:
    def __init__(
        self,
        sections: list[SectionState],
        profiles: Mapping[str, StudentProfile],
        course_tiers: Mapping[str, str] | None,
        *,
        deadline: float,
        max_weeks: int,
    ) -> None:
        import numpy as np

        self.np = np
        self.deadline = deadline
        self.max_weeks = max_weeks
        self.rules = _rules(course_tiers)
        self.goals = self.rules.goals
        self.sections = {section.section_id: section for section in sections}
        self.board = _fold_sections(sections)
        self.groups = _group_students(profiles, self.board, self.rules)
        self.constants = tuple(self.groups.constants[g] for g in self.goals)
        self.deciding = any(courses for courses, _flags in self.groups.keys)
        self.weeks = 0
        if not self.deciding:
            self.z = self.constants
            return
        cols = self.cols = _list_weeks(self.groups, self.board, self.rules, max_weeks, deadline)
        self.weeks = len(cols.group)
        self.reps = len(self.board.rep_cap)
        self.t2_index = {course: t for t, course in enumerate(cols.t2_courses)}
        self.base = _Arrays(
            gidx=np.array(cols.group, dtype=np.int64),
            secs=_pad(cols.secs, self.reps + 1, np),
            t2=_pad(cols.t2, len(cols.t2_courses), np),
            coef={g: np.array(v, dtype=np.float64) for g, v in cols.coef.items()},
        )
        self.empty = np.array(sorted(int(j) for j in cols.empty), dtype=np.int64)
        self.empty_of = {int(cols.group[j]): int(j) for j in cols.empty}
        # The listing is group by group: each group's weeks are one range.
        counts = np.bincount(self.base.gidx, minlength=len(self.groups.sizes))
        self.starts = np.concatenate([[0], np.cumsum(counts)])
        self.counting = {
            g: bool(cols.t2_courses) if g == _T2_OVER else bool(self.base.coef[g].any())
            for g in self.goals
        }
        self.lp = _Lp(self.groups, self.rules, cols.t2_courses, self.reps)
        self.ext_cache: dict[tuple[str, tuple[tuple[int, int], ...]], tuple] = {}
        # New times whose weeks would be too many: refused again at once.
        self.ext_too_large: set[tuple[str, tuple[tuple[int, int], ...]]] = set()
        self.stages: dict[str, _Stage | None] = {}
        base = _View(
            self.base,
            _WeekLists(cols.group, cols.secs, cols.week),
            list(self.board.rep_cap) + [0],
        )
        self.z, _complete = self._solve(base, record=True)

    # ── time ──
    def _remaining(self) -> float:
        left = self.deadline - perf_counter()
        if left <= 0:
            raise ExactSeatingUnavailable("out of time", reason="out_of_time")
        return left

    # ── prices ──
    def _price(self, arrays: _Arrays, answer: _Answer | _Stage) -> Any:
        np = self.np
        pi = np.append(answer.pi, 0.0)
        rho = np.append(answer.rho, 0.0)
        rc = -answer.mu[arrays.gidx] - pi[arrays.secs].sum(1) + rho[arrays.t2].sum(1)
        for name in self.goals:
            sigma = answer.sigma[name]
            if name != _T2_OVER and sigma:
                rc = rc + sigma * arrays.coef[name]
        return rc

    def _fresh(self, rows: Any, rc: Any, gidx: Any, active: Any) -> Any:
        """The weeks of ``rows`` to add: those that price below 0 and are not in
        the LP yet, at most ``_PER_GROUP`` a group, the cheapest first."""
        np = self.np
        negative = rc < -_PRICE_EPS
        weeks = rows[negative]
        prices = rc[negative]
        new = ~active[weeks]
        weeks, prices = weeks[new], prices[new]
        if not len(weeks):
            return weeks
        groups = gidx[weeks]
        order = np.lexsort((prices, groups))
        groups = groups[order]
        starts = np.concatenate([[0], np.nonzero(np.diff(groups))[0] + 1])
        rank = np.arange(len(groups)) - np.repeat(starts, np.diff(np.append(starts, len(groups))))
        return weeks[order][rank < _PER_GROUP]

    def _with_constants(self, values: Mapping[str, int]) -> tuple[int, ...]:
        return tuple(
            values[g] + c for g, c in zip(self.goals, self.constants, strict=True) if g in values
        )

    # ── one board ──
    def _solve(
        self,
        view: _View,
        *,
        record: bool = False,
        useful: Callable[[tuple[int, ...]], bool] | None = None,
    ) -> tuple[tuple[int, ...], bool]:
        """The board's proven goals (with the constants), as ``exact_seat_counts``
        proves them: each goal's LP by column generation over every listed week,
        then, when its answer is not whole, a rounding of it or the integer step;
        the goal is then held. Returns the goals proven and whether that is all
        of them: after each goal but the last, ``useful`` (optional) is asked
        whether the goals so far still matter, and when they do not the solve
        stops there.

        ``record`` (the base board): keep each goal's final LP (``stages``) and
        the weeks the LPs used (``pool``). Any other board starts each goal from
        the base board's: its basic weeks, with their basis."""
        np = self.np
        arrays = view.arrays
        n = len(arrays.gidx)
        every = np.arange(n, dtype=np.int64)
        active = np.zeros(n, dtype=bool)
        active[self.empty] = True
        holds: dict[str, float] = {}
        values: dict[str, int] = {}
        incumbent: dict[int, int] = {
            int(j): self.groups.sizes[self.cols.group[j]] for j in self.empty
        }
        solution: dict[int, int] = {}
        start: _Basis | None = None
        for goal in self.goals:
            if not self.counting[goal]:
                values[goal] = 0
                holds[goal] = 0
                if record:
                    self.stages[goal] = None
                continue
            if not record:
                stage = self.stages[goal]
                assert stage is not None  # the same goals count on every board
                active = np.zeros(n, dtype=bool)
                active[self.empty] = True
                active[list(incumbent)] = True
                active[stage.start.weeks] = True
                start = stage.start
            while True:
                idx = np.nonzero(active)[0]
                answer = self.lp.solve(
                    arrays, idx, view.caps, holds, goal, self._remaining(), start
                )
                start = answer.basis
                fresh = None
                if view.pool is not None:
                    pool_rc = self._price(view.pool_arrays, answer)  # type: ignore[arg-type]
                    fresh = self._fresh(view.pool, pool_rc, arrays.gidx, active)
                if fresh is None or not len(fresh):
                    rc = self._price(arrays, answer)
                    fresh = self._fresh(every, rc, arrays.gidx, active)
                    if not len(fresh):
                        break
                active[fresh] = True
            # The proof rests on these prices: check them against the solver's own.
            error = float(np.max(np.abs(rc[idx] - answer.solver_rc), initial=0.0))
            if error > _RC_CHECK_EPS:
                raise ExactSeatingUnavailable(f"reduced costs off by {error:.2e}")
            if record:
                basic = answer.basis.status == self.lp.basic
                self.stages[goal] = _Stage(
                    answer.z,
                    answer.mu,
                    answer.pi,
                    answer.rho,
                    answer.sigma,
                    _Basis(
                        idx[basic], answer.basis.status[basic], answer.basis.tail, answer.basis.rows
                    ),
                )
            z = answer.z
            target = math.ceil(z - _INT_EPS)
            if float(np.max(np.abs(answer.x - np.round(answer.x)), initial=0.0)) < _INT_EPS:
                value = round(z)
                solution = {
                    int(j): round(x) for j, x in zip(idx, answer.x, strict=True) if round(x)
                }
            else:
                rounded = self._round(view, idx, answer.x, rc, goal, target, holds)
                if rounded is not None:
                    value, solution = target, rounded
                else:
                    known, _ = _recheck(incumbent, self.groups, view.weeks, view.board, self.rules)
                    value, solution = self._integer_step(
                        view, goal, idx, answer.x, rc, z, target, known[goal], holds
                    )
            active[list(solution)] = True
            values[goal] = value
            holds[goal] = value
            incumbent = solution
            last = goal == self.goals[-1]
            if useful is not None and not last and not useful(self._with_constants(values)):
                counts, _ = _recheck(solution, self.groups, view.weeks, view.board, self.rules)
                if any(counts[g] != v for g, v in values.items()):
                    raise ExactSeatingUnavailable(
                        "recheck: the seating does not give the proven counts"
                    )
                return self._with_constants(values), False
        # "total" always has weeks that count, so the last goal's seating is the
        # final one and meets every held goal.
        rechecked, _ = _recheck(solution, self.groups, view.weeks, view.board, self.rules)
        if rechecked != values:
            raise ExactSeatingUnavailable("recheck: the seating does not give the proven counts")
        if record:
            self.pool = np.nonzero(active)[0]
            self.pool_arrays = self.base.rows(self.pool)
        return self._with_constants(values), True

    def _round(
        self,
        view: _View,
        idx: Any,
        x: Any,
        rc: Any,
        goal: str,
        target: int,
        holds: Mapping[str, float],
    ) -> dict[int, int] | None:
        """A whole seating from the LP's answer worth ``target`` (so the best:
        no whole seating is below the LP), or ``None``: each week keeps the
        whole part of its students; the rest of each group go, in turn, to its
        LP weeks with the largest share left, then its cheapest, while they
        have seats, and the remainder to its all-skip week. Kept only when the
        recount meets ``target`` and every held goal."""
        np = self.np
        arrays = view.arrays
        whole = np.floor(x + _INT_EPS)
        groups = arrays.gidx[idx]
        left = np.array(self.groups.sizes, dtype=np.int64) - np.rint(
            np.bincount(groups, weights=whole, minlength=len(self.groups.sizes))
        ).astype(np.int64)
        secs = arrays.secs[idx]
        room = np.append(np.array(view.caps, dtype=np.int64), 1 << 40)  # the pad never binds
        room -= np.rint(
            np.bincount(secs.ravel(), weights=np.repeat(whole, secs.shape[1]), minlength=len(room))
        ).astype(np.int64)
        solution: dict[int, int] = {
            int(j): int(v) for j, v in zip(idx, whole, strict=True) if v > 0
        }
        share = x - whole
        # What each week costs on the goal: a tie on the share goes to the cheaper.
        if goal == _T2_OVER:
            cost = (arrays.t2[idx] != len(self.cols.t2_courses)).sum(1)
        else:
            cost = arrays.coef[goal][idx]
        for g in np.nonzero(left > 0)[0].tolist():
            need = int(left[g])
            mine = np.nonzero(groups == g)[0]
            for p in mine[np.lexsort((rc[idx[mine]], cost[mine], -share[mine]))].tolist():
                week = secs[p]
                take = min(need, int(room[week].min()))
                if take <= 0:
                    continue
                room[week] -= take
                j = int(idx[p])
                solution[j] = solution.get(j, 0) + take
                need -= take
                if not need:
                    break
            if need:
                j = self.empty_of[g]
                solution[j] = solution.get(j, 0) + need
        try:
            counts, _ = _recheck(solution, self.groups, view.weeks, view.board, self.rules)
        except ExactSeatingUnavailable:
            return None
        if counts[goal] > target or any(counts[h] > v for h, v in holds.items()):
            return None
        if counts[goal] < target:
            raise ExactSeatingUnavailable(f"{goal}: a seating below the LP's bound")
        return solution

    def _integer_step(
        self,
        view: _View,
        goal: str,
        idx: Any,
        x: Any,
        rc: Any,
        z: float,
        target: int,
        upper: int,
        holds: Mapping[str, float],
    ) -> tuple[int, dict[int, int]]:
        """``timetable_exact_seating``'s integer step: the LP's weeks first, then
        the split groups' cheap weeks, then every week whose reduced cost fits
        under ``target - z``, raising ``target`` up to ``upper`` (the goal's
        value at a whole seating that meets every held goal). As there, a "none"
        of the last search counts only when HiGHS says it without its presolve
        too."""
        np = self.np
        arrays = view.arrays

        def search(
            keep: Any, worth: int, *, presolve: bool = True
        ) -> tuple[int, dict[int, int]] | None:
            left = self._remaining()
            return self.lp.whole(
                arrays, keep, view.caps, holds, goal, worth, left, presolve=presolve
            )

        support = idx[x > 1e-9]
        got = search(support, target)
        if got is None:
            split = np.unique(arrays.gidx[idx[np.abs(x - np.round(x)) > _INT_EPS]])
            cheap = np.nonzero(rc <= target - z + _INT_EPS)[0]
            wide = np.union1d(support, cheap[np.isin(arrays.gidx[cheap], split)])
            got = search(wide, target)
        while got is None:
            cheap = np.nonzero(rc <= target - z + _INT_EPS)[0]
            keep = np.union1d(support, cheap)
            got = search(keep, target) or search(keep, target, presolve=False)
            if got is None:
                target += 1
                if target > upper:
                    raise ExactSeatingUnavailable(f"{goal}: no whole answer up to {upper}")
        value, solution = got
        if value != target:
            raise ExactSeatingUnavailable(f"{goal}: found {value}, expected {target}")
        return value, solution

    # ── a move ──
    def _candidate(self, move: Move, index: int) -> _Candidate | None:
        """``None`` when the move cannot change any seating: its section has no
        free seat (it is not on the seating board), or its pattern is as now."""
        rep = self.board.rep_of_section.get(move.section_id)
        section = self.sections.get(move.section_id)
        if rep is None or section is None or not move.meetings:
            return None
        masks = _masks_of(move.meetings)
        if masks == self.board.rep_masks[rep]:
            return None
        course = self.board.rep_course[rep]
        fold = next(
            (
                other
                for other in self.board.reps_by_course[course]
                if other != rep and self.board.rep_masks[other] == masks
            ),
            None,
        )
        return _Candidate(
            move=move,
            index=index,
            rep=rep,
            free=section.max_capacity - section.current_enrollment,
            course=course,
            masks=masks,
            fold=fold,
        )

    def _view(self, candidate: _Candidate) -> _View:
        np = self.np
        caps = list(self.board.rep_cap) + [0]
        caps[candidate.rep] -= candidate.free
        cols = self.cols
        weeks = _WeekLists(cols.group, cols.secs, cols.week)
        if candidate.fold is not None:
            caps[candidate.fold] += candidate.free
            return _View(self.base, weeks, caps, self.pool, self.pool_arrays)
        caps[self.reps] = candidate.free
        group, secs, week, arrays = self._extra_weeks(candidate.course, candidate.masks)
        if not len(group):
            return _View(self.base, weeks, caps, self.pool, self.pool_arrays)
        pad_rep, pad_t2 = self.reps + 1, len(cols.t2_courses)
        own = self.weeks + np.arange(len(group), dtype=np.int64)
        return _View(
            _join(self.base, arrays, pad_rep, pad_t2, np),
            _WeekLists(
                _Joined(cols.group, group), _Joined(cols.secs, secs), _Joined(cols.week, week)
            ),
            caps,
            np.concatenate([self.pool, own]),
            _join(self.pool_arrays, arrays, pad_rep, pad_t2, np),
            extra=len(group),
        )

    def _extra_weeks(self, course: str, masks: tuple[tuple[int, int], ...]) -> tuple:
        """The weeks a section of ``course`` at ``masks`` adds: every clash-free
        week of every group that wants the course, the course taken at the new
        time (index ``reps``, after the base board's folded sections). Listed by
        ``_list_weeks`` itself, the course taken there, so its weeks cost what
        the base board's do."""
        key = (course, masks)
        cached = self.ext_cache.get(key)
        if cached is not None:
            return cached
        if key in self.ext_too_large:
            raise ExactSeatingUnavailable(
                f"more than {self.max_weeks} weeks to list", reason="too_large"
            )
        np = self.np
        board = self.board
        wanting = [gi for gi, (courses, _f) in enumerate(self.groups.keys) if course in courses]
        sub_groups = _Groups(
            keys=[self.groups.keys[gi] for gi in wanting],
            sizes=[self.groups.sizes[gi] for gi in wanting],
            members=[[] for _ in wanting],
            constants={},
            dead=self.groups.dead,
        )
        sub_board = _Board(
            rep_course=[*board.rep_course, course],
            rep_masks=[*board.rep_masks, masks],
            rep_cap=[*board.rep_cap, 1],
            rep_of_section={},
            reps_by_course={**board.reps_by_course, course: [self.reps]},
        )
        # Weeks the board has room for: more raise too_large while listing.
        try:
            listed = _list_weeks(
                sub_groups,
                sub_board,
                self.rules,
                self.max_weeks - self.weeks,
                self.deadline,
                take={course: self.reps},
            )
        except ExactSeatingUnavailable as exc:
            if exc.reason == "too_large":
                self.ext_too_large.add(key)
            raise
        group = [wanting[g] for g in listed.group]
        t2 = [tuple(self.t2_index[listed.t2_courses[t]] for t in row) for row in listed.t2]
        arrays = _Arrays(
            gidx=np.array(group, dtype=np.int64),
            secs=_pad(listed.secs, self.reps + 1, np),
            t2=_pad(t2, len(self.cols.t2_courses), np),
            coef={g: np.array(v, dtype=np.float64) for g, v in listed.coef.items()},
        )
        out = (group, listed.secs, listed.week, arrays)
        self.ext_cache[key] = out
        return out

    def evaluate(
        self, candidate: _Candidate, useful: Callable[[tuple[int, ...]], bool] | None = None
    ) -> tuple[tuple[int, ...], bool]:
        """The moved board's proven goals (with the constants), goal by goal while
        ``useful`` says they matter; and whether they are all of them."""
        return self._solve(self._view(candidate), useful=useful)

    # ── the bound ──
    def _bounds(self, candidates: list[_Candidate]) -> None:
        """A lexicographic lower bound on each move's goals from the base board's
        final prices of each goal (``_Stage``): for goal k, the Lagrangian value
        of the moved board at those prices,

            z_k - pi[r] * free + loss + gain,

        ``r`` the section's old folded section and ``free`` its free seats: the
        old seats leave (their price is returned; when the section is alone
        there, the groups that took it lose those weeks, ``loss``), and the
        groups that want the course may take a week at the new time, the best
        ones first, at most ``free`` students (``gain``). Rounded up, a goal's
        bound holds whenever the move is no worse on every goal before it, so
        after the first goal it proves worse the rest are left at minus
        infinity: then the vector is a lexicographic lower bound. Raises
        ``ExactSeatingUnavailable`` (``out_of_time``) when time runs out."""
        rules = self.rules
        board = self.board
        groups = self.groups
        wanting: dict[str, list[tuple[int, int]]] = defaultdict(list)
        for gi, (courses, _f) in enumerate(groups.keys):
            for ci, course in enumerate(courses):
                wanting[course].append((gi, ci))
        rc_of = {
            goal: self._price(self.base, stage)
            for goal, stage in self.stages.items()
            if stage is not None
        }
        old_cache: dict[tuple[int, int, str], float] = {}

        def leave(gi: int, rep: int, goal: str) -> float:
            """The least base reduced cost of group gi's weeks that do not take
            ``rep`` (never below 0: the LP's own weeks price at 0)."""
            key = (gi, rep, goal)
            got = old_cache.get(key)
            if got is None:
                lo, hi = int(self.starts[gi]), int(self.starts[gi + 1])
                keep = ~(self.base.secs[lo:hi] == rep).any(1)
                rcs = rc_of[goal][lo:hi][keep]
                got = old_cache[key] = max(0.0, float(rcs.min())) if len(rcs) else 0.0
            return got

        def skip_price(goal: str, stage: _Stage, course: str) -> float:
            """What skipping ``course`` adds to a week's reduced cost (the part
            that adds up course by course)."""
            sigma = stage.sigma
            value = sigma.get("total", 0.0)
            if rules.tiered:
                if rules.tier(course) == "T1":
                    value += sigma.get("t1", 0.0)
                elif rules.tier(course) == "T2" and course in self.t2_index:
                    value += float(stage.rho[self.t2_index[course]])
            return value

        def whole_price(
            stage: _Stage, flags: tuple[bool, ...], any_hr: bool, any_skip: bool
        ) -> float:
            """The part that does not add up course by course (never below 0)."""
            sigma = stage.sigma
            if rules.tiered:
                return sigma.get("high_risk", 0.0) if flags[0] and any_hr else 0.0
            value = 0.0
            if any_skip:
                if flags[0]:
                    value += sigma.get("tier_a_students", 0.0)
                if flags[1]:
                    value += sigma.get("students", 0.0)
            return value

        price_cache: dict[tuple, float] = {}

        def least(gi: int, ci: int, masks: tuple, goal: str, stage: _Stage, cap: float) -> float:
            """min(cap, the least reduced cost) of group gi's clash-free weeks that
            take course ci at ``masks`` (a section priced 0): depth first, cut by
            a bound that ignores clashes."""
            key = (gi, ci, masks, goal, cap)
            got = price_cache.get(key)
            if got is not None:
                return got
            self._remaining()  # the bound's one costly step keeps to the budget
            courses, flags = groups.keys[gi]
            options: list[tuple[float, list[tuple[int, float]], float, bool] | None] = []
            for i, course in enumerate(courses):
                if i == ci:
                    options.append(None)
                    continue
                skip = skip_price(goal, stage, course)
                takes = [(rep, -float(stage.pi[rep])) for rep in board.reps_by_course[course]]
                low = min([skip] + [v for _r, v in takes])
                options.append((skip, takes, low, rules.counts_for_high_risk(course)))
            rest = [0.0] * (len(courses) + 1)
            for i in range(len(courses) - 1, -1, -1):
                option = options[i]
                rest[i] = rest[i + 1] + (option[2] if option else 0.0)
            base = -float(stage.mu[gi])
            best = [cap]
            if base + rest[0] < cap - 1e-9:

                def walk(
                    i: int, occupied: dict[int, int], part: float, hr: bool, skipped: bool
                ) -> None:
                    if part + rest[i] >= best[0] - 1e-12:
                        return
                    if i == len(courses):
                        total = part + whole_price(stage, flags, hr, skipped)
                        if total < best[0]:
                            best[0] = total
                        return
                    option = options[i]
                    if option is None:
                        walk(i + 1, occupied, part, hr, skipped)
                        return
                    skip, takes, _low, counts_hr = option
                    walk(i + 1, occupied, part + skip, hr or counts_hr, True)
                    for rep, value in takes:
                        rep_masks = board.rep_masks[rep]
                        if any(occupied.get(day, 0) & mask for day, mask in rep_masks):
                            continue
                        grown = dict(occupied)
                        for day, mask in rep_masks:
                            grown[day] = grown.get(day, 0) | mask
                        walk(i + 1, grown, part + value, hr, skipped)

                walk(0, dict(masks), base, False, False)
            price_cache[key] = best[0]
            return best[0]

        # A group can gain from a section of course c at some time only if its
        # least reduced cost with that section clashing with nothing (the best
        # any time could do) is below 0 at some goal.
        gaining: dict[str, set[tuple[int, int]]] = defaultdict(set)
        for course, pairs in wanting.items():
            for gi, ci in pairs:
                if any(
                    least(gi, ci, (), goal, stage, 0.0) < -_GAIN_EPS
                    for goal, stage in self.stages.items()
                    if stage is not None
                ):
                    gaining[course].add((gi, ci))
        for candidate in candidates:
            alone = board.rep_cap[candidate.rep] <= candidate.free
            bound: list[float] = []
            for k, goal in enumerate(self.goals):
                stage = self.stages[goal]
                if stage is None:
                    bound.append(self.z[k])
                    continue
                gains: list[tuple[float, int]] = []
                loss = 0.0
                for gi, ci in wanting[candidate.course]:
                    old = leave(gi, candidate.rep, goal) if alone else 0.0
                    loss += groups.sizes[gi] * old
                    if (gi, ci) in gaining[candidate.course] or old > 0:
                        new = least(gi, ci, candidate.masks, goal, stage, old)
                        if new < old:
                            gains.append((new - old, groups.sizes[gi]))
                # Every new week seats a student at the new time: at most its free seats.
                seats, gain = candidate.free, 0.0
                for per_student, students in sorted(gains):
                    take = min(students, seats)
                    gain += take * per_student
                    seats -= take
                    if not seats:
                        break
                value = stage.z - float(stage.pi[candidate.rep]) * candidate.free + loss + gain
                bound.append(math.ceil(value - _BOUND_EPS) + self.constants[k])
            for k in range(len(bound)):
                if bound[k] > self.z[k]:
                    bound[k + 1 :] = [-math.inf] * (len(bound) - k - 1)
                    break
            candidate.bound = tuple(bound)

    # ── dominance ──
    def _clashes(self, candidates: list[_Candidate]) -> None:
        """Each move's new pattern's clashes: the folded sections of the courses
        wanted with its course (by any group) that meet in the same cells."""
        board = self.board
        with_course: dict[str, set[str]] = defaultdict(set)
        for courses, _flags in self.groups.keys:
            for course in courses:
                with_course[course].update(courses)
        for candidate in candidates:
            hits = set()
            for other in with_course[candidate.course] - {candidate.course}:
                for rep in board.reps_by_course.get(other, []):
                    if _clash(board.rep_masks[rep], candidate.masks):
                        hits.add(rep)
            candidate.clash = frozenset(hits)

    # ── the search ──
    def run(
        self,
        moves: Sequence[Move],
        admissible: Callable[[Move], bool] | None,
        keep: int,
        max_checked: int | None = None,
        groups: Collection[str] | None = None,
    ) -> dict[str, Any]:
        layout = TIERED_GROUPS if self.rules.tiered else LEGACY_GROUPS
        # The groups whose lists are filled: every one, or the ones the caller reads.
        wanted = [g for g, (name, _goals) in enumerate(layout) if groups is None or name in groups]
        z = self.z
        first = [self.goals.index(goals[0]) for _name, goals in layout]
        ends = [f + len(goals) for f, (_name, goals) in zip(first, layout, strict=True)]
        group_of = {self.goals.index(g): i for i, (_n, goals) in enumerate(layout) for g in goals}
        lists: dict[tuple[int, str], dict[str, _Entry]] = {
            (g, name): {} for g in range(len(layout)) for name in LISTS
        }
        ranked: dict[tuple[int, str], list[tuple[tuple[int, ...], str]]] = {
            slot: [] for slot in lists
        }
        report = {"moves": len(moves), "may_improve": 0, "checked": 0, "complete": True}
        if not self.deciding:
            return self._report(layout, lists, report, keep)
        candidates = [
            c for c in (self._candidate(move, i) for i, move in enumerate(moves)) if c is not None
        ]
        try:
            self._bounds(candidates)
        except ExactSeatingUnavailable:
            # Time ran out before any move was weighed.
            report["complete"] = False
            return self._report(layout, lists, report, keep)
        self._clashes(candidates)
        by_section: dict[str, list[_Candidate]] = defaultdict(list)
        for candidate in candidates:
            by_section[candidate.move.section_id].append(candidate)
        # A move that one which cannot improve dominates cannot improve either.
        open_ = [
            c
            for c in candidates
            if c.bound < z
            and not any(
                other is not c and other.clash <= c.clash and not other.bound < z
                for other in by_section[c.move.section_id]
            )
        ]
        report["may_improve"] = len(open_)
        proven: dict[str, list[_Candidate]] = defaultdict(list)
        known: dict[tuple[str, frozenset[int]], tuple[tuple[int, ...], bool]] = {}

        def group_of_goals(goals: tuple[int, ...], complete: bool) -> int | None:
            """The group of a move whose first goals are ``goals``: _NO_GROUP when
            it improves none, None when that is not known yet."""
            j = next((j for j in range(len(goals)) if goals[j] != z[j]), None)
            if j is None:
                return _NO_GROUP if complete else None
            return _NO_GROUP if goals[j] > z[j] else group_of[j]

        def bar(g: int, name: str, section: str) -> tuple[int, ...] | None:
            """The ``keep``-th best row of the other sections; None: fewer."""
            seen = 0
            for key, other in ranked[g, name]:
                if other != section:
                    seen += 1
                    if seen == keep:
                        return key
            return None

        def covered(c: _Candidate, g: int, name: str) -> bool:
            """A move of the same section that clashes with no more proves c
            cannot make list (g, name): it improves nothing, or c's group is no
            earlier than its own and on that list it did not beat the rows."""
            for x in proven[c.move.section_id]:
                if x is c or not x.clash <= c.clash or x.group is None:
                    continue
                if x.group == _NO_GROUP:
                    return True
                if g <= x.group and (name == "best" or not x.move.locked):
                    return True
            return False

        def useful(c: _Candidate, goals: tuple[int, ...]) -> bool:
            """Whether c, ``goals`` proven and its bound for the rest, could still
            make a list."""
            n = len(goals)
            key = list(goals) + list(c.bound[n:])
            if any(goals[j] > z[j] for j in range(n)):
                key[n:] = [-math.inf] * (len(key) - n)  # the later bounds no longer hold
            section = c.move.section_id
            for g in wanted:
                f, end = first[g], ends[g]
                if any((key[j] != z[j]) if j < n else (key[j] > z[j]) for j in range(f)):
                    continue  # its first change is before the group
                if n >= end and all(key[j] == z[j] for j in range(f, end)):
                    continue  # the group's goals are as now: its change comes later
                b = tuple(key[f:])
                for name in LISTS:
                    if name == "unlocked" and c.move.locked:
                        continue
                    if covered(c, g, name):
                        continue
                    own = lists[g, name].get(section)
                    if own is not None and not b < own.key:
                        continue
                    line = bar(g, name, section)
                    if line is not None and not b < line:
                        continue
                    if own is None and line is None and not b[: end - f] < z[f:end]:
                        continue
                    return True
            return False

        def place(c: _Candidate) -> None:
            if not c.complete or c.group not in wanted or not c.admissible:
                return
            key = c.goals[first[c.group] :]
            for name in LISTS:
                if name == "unlocked" and c.move.locked:
                    continue
                slot = lists[c.group, name]
                own = slot.get(c.move.section_id)
                if own is None or key < own.key:
                    slot[c.move.section_id] = _Entry(key, c)
                    ranked[c.group, name] = sorted(
                        (entry.key, section) for section, entry in slot.items()
                    )

        # Dominators first: a smaller clash set is tried before its supersets.
        open_.sort(key=lambda c: (len(c.clash), c.bound, c.index))
        for c in open_:
            if perf_counter() >= self.deadline:
                report["complete"] = False
                break
            if not useful(c, ()):
                continue
            if max_checked is not None and report["checked"] >= max_checked:
                # The work cap: a move that could still make a list is not weighed.
                report["complete"] = False
                break
            if c.admissible is None:
                c.admissible = True if admissible is None else bool(admissible(c.move))
            if not c.admissible:
                continue
            got = known.get((c.move.section_id, c.clash))
            if got is not None and not got[1] and useful(c, got[0]):
                got = None  # proven only in part, and the rest now matters
            if got is None:
                try:
                    got = self.evaluate(c, lambda goals, c=c: useful(c, goals))
                except ExactSeatingUnavailable as exc:
                    # Never shown, and a better move may hide behind it.
                    report["complete"] = False
                    if exc.reason == "out_of_time":
                        break
                    continue
                known[c.move.section_id, c.clash] = got
            c.goals, c.complete = got
            c.group = group_of_goals(c.goals, c.complete)
            report["checked"] += 1
            proven[c.move.section_id].append(c)
            place(c)
        return self._report(layout, lists, report, keep)

    def _report(
        self,
        layout: tuple,
        lists: dict[tuple[int, str], dict[str, _Entry]],
        report: dict[str, Any],
        keep: int,
    ) -> dict[str, Any]:
        out_groups = {}
        for g, (name, _goals) in enumerate(layout):
            out_groups[name] = {
                list_name: [
                    {
                        "move": entry.candidate.move.key,
                        "goals": dict(zip(self.goals, entry.candidate.goals, strict=True)),
                    }
                    for entry in sorted(
                        lists[g, list_name].values(), key=lambda e: (e.key, e.candidate.index)
                    )[:keep]
                ]
                for list_name in LISTS
            }
        return {
            "layout": "tiered" if self.rules.tiered else "legacy",
            "goals": dict(zip(self.goals, self.z, strict=True)),
            "groups": out_groups,
            **report,
            "weeks": self.weeks,
        }


def best_single_moves(
    sections: list[SectionState],
    profiles: Mapping[str, StudentProfile],
    course_tiers: Mapping[str, str] | None,
    moves: Sequence[Move],
    *,
    admissible: Callable[[Move], bool] | None = None,
    keep: int = DEFAULT_KEEP,
    time_limit: float = DEFAULT_TIME_LIMIT_SECONDS,
    max_weeks: int = MAX_WEEKS,
    max_checked: int | None = None,
    groups: Collection[str] | None = None,
) -> dict[str, Any]:
    """The best of ``moves`` by the proven-best seating, group by group.

    ``sections``, ``profiles`` and ``course_tiers`` are the panel's inputs, as
    ``exact_seat_counts`` takes them. ``admissible`` (optional) is asked, at
    most once a move and only for a move that could make a list, whether the
    move may be shown; a move it refuses is never shown.

    Returns ``layout``; ``goals``, the board's own proven goals; ``groups``,
    for each group (``TIERED_GROUPS`` or ``LEGACY_GROUPS``) its ``best`` and
    ``unlocked`` lists, each at most ``keep`` rows best first, one row per
    section: ``move`` (the move's key) and ``goals`` (its proven goals);
    ``moves`` (given), ``may_improve`` (left by the bound and dominance),
    ``checked`` (proven, in full or as far as it mattered), ``complete`` (False
    when time ran out or a moved board could not be proven: the lists hold
    proven moves, but a better one may exist), ``weeks`` and ``seconds``.

    ``max_checked`` (optional; None: no cap) is a work cap: once that many
    moves are proven, the search stops before the next move that could still
    make a list, and says ``complete: False``. It never stops one already
    being proven, and a search that has no such move left stays complete.

    ``groups`` (optional; None: every group) names the groups the caller reads.
    A move that could make only another group's list is neither asked about nor
    proven, and the other groups' lists stay empty; the lists of the groups
    named are the ones the search gives without it.

    Raises ``ExactSeatingUnavailable`` when the board itself cannot be proven
    within ``time_limit`` seconds or has more than ``max_weeks`` weeks.
    """
    started = perf_counter()
    search = _Search(
        sections,
        profiles,
        course_tiers,
        deadline=started + time_limit,
        max_weeks=max_weeks,
    )
    known = {name for layout in (TIERED_GROUPS, LEGACY_GROUPS) for name, _goals in layout}
    if groups is not None and not set(groups) <= known:
        raise ValueError(f"unknown groups: {sorted(set(groups) - known)}")
    result = search.run(moves, admissible, keep, max_checked, groups)
    result["seconds"] = round(perf_counter() - started, 3)
    return result
