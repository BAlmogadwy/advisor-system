"""Exact seat counts: the fewest unseated students and requests a board allows.

The workspace panel's seat counts come from the greedy seating
(``timetable_student_assignment.assign_students_to_sections``): students in
priority order, each taking the best free, clash-free section of each course in
turn, then one repair pass. That is ONE seating, and often not the best the
board allows: on a live 637-student scenario it left 59 required requests
unseated where 22 is the proven best (2026-12-07).

This module answers the same counts exactly, under the greedy's own rules:

- a student takes at most one section of each course they want;
- two of a student's sections never meet on the same day in overlapping 5-minute
  cells (``SectionMeeting.mask``, online meetings included). A section's own
  meetings are never checked against each other, as in the greedy;
- a section takes at most ``max_capacity - current_enrollment`` students. Reserve
  seats are open to every student in the greedy (tier C seats with reserves
  released), so here they are seats like any other;
- a wanted course with no section, or none with a free seat, is unseated.

and the panel's counts, each goal solved to a proven optimum and then held while
the next one is solved, in the order the score ranks them
(``evaluate_assignability_lexicographic``):

- tiered: high-risk students with an unseated T1/T2 course, then unseated T1
  requests, then unseated T2 requests over each course's tolerance (0 for an
  English course under the English access rule), then all unseated requests
  (the panel's total: the score ranks student gap minutes, which are not a
  seat count, before the rest of it);
- legacy: tier-A students with an unseated course, then students with an
  unseated course, then unseated requests.

The model groups the students who want the same courses (and count the same way
in the student goals) and lists every clash-free "week" of those courses: one
section or a skip per course. One variable counts a group's students on a week.
Its linear relaxation is solved by column generation: a week joins the LP only
when its reduced cost says it can lower the goal, and when none can, the LP value
bounds every seating. If the LP answer is not whole, HiGHS searches only the
weeks that can still be in a best answer (reduced-cost fixing), so the integer
search stays small and complete.

Display only, with one exception: it reads the same inputs as the panel and
writes nothing, and no optimiser stage reads it except Optimise Current's exact
seat stage (``timetable_exact_optimise``, through ``timetable_exact_moves``),
behind ``TIMETABLE_EXACT_OPTIMISE`` (docs/EXACT-OPTIMISE-DOR.md). Its rules are
the greedy's, written again here, so a change to the greedy seating's rules must
change this model too (``test_never_worse_than_the_panels_greedy_seating`` is the
net).
"""

from __future__ import annotations

import logging
import math
from collections import Counter, defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from time import perf_counter
from typing import Any

from core.services.timetable_assignment_models import (
    RiskTier,
    SectionState,
    StudentAssignmentState,
    StudentProfile,
)
from core.services.timetable_english_access import is_english_course
from core.services.timetable_flags import (
    get_tiered_t2_tolerance,
    is_english_access_rule_enabled,
    is_tiered_objective_enabled,
)

logger = logging.getLogger(__name__)

#: Above this many weeks, counted over every group (one LP column each), a board
#: is not assessed (a memory and time guard; the largest local board has about
#: 37,000).
MAX_WEEKS = 400_000
#: While weeks are listed, the time limit is checked once per this many.
_LIST_CHECK_EVERY = 1024
#: Wall-clock budget for one board, all goals together.
DEFAULT_TIME_LIMIT_SECONDS = 20.0
#: Weeks one group may add to the LP in one pricing round.
_PER_GROUP = 5
#: A week joins the LP when its reduced cost is below minus this.
_PRICE_EPS = 1e-7
#: Whole-number and bound tolerance.
_INT_EPS = 1e-6
#: Most a self-computed reduced cost may differ from the solver's own.
_RC_CHECK_EPS = 1e-6

TIERED_GOALS = ("high_risk", "t1", "t2_over", "total")
LEGACY_GOALS = ("tier_a_students", "students", "total")
_T2_OVER = "t2_over"


class ExactSeatingUnavailable(Exception):
    """The counts could not be proven. ``reason`` says why, for a reader to word:
    ``too_large`` (more weeks than the guard allows), ``out_of_time``, or
    ``not_proven`` (solver trouble)."""

    def __init__(self, message: str, *, reason: str = "not_proven") -> None:
        super().__init__(message)
        self.reason = reason


def _ended(res: Any, what: str, mathopt: Any) -> ExactSeatingUnavailable:
    """The refusal for a solve that did not end optimal: ``out_of_time`` when the
    solver's own time limit stopped it."""
    term = res.termination
    timed_out = getattr(term, "limit", None) == mathopt.Limit.TIME
    return ExactSeatingUnavailable(
        f"{what} ended {term.reason.name}", reason="out_of_time" if timed_out else "not_proven"
    )


@dataclass(frozen=True)
class _Rules:
    """The objective's settings, read once per call (the same flags as the evaluator)."""

    tiered: bool
    tiers: Mapping[str, str]
    tolerance: int
    english_rule: bool
    _english: dict[str, bool] = field(default_factory=dict, compare=False)

    @property
    def goals(self) -> tuple[str, ...]:
        return TIERED_GOALS if self.tiered else LEGACY_GOALS

    def tier(self, course: str) -> str:
        return self.tiers.get(course, "T1")

    def tolerance_of(self, course: str) -> int:
        if not self.english_rule:
            return self.tolerance
        english = self._english.get(course)
        if english is None:
            english = self._english[course] = bool(is_english_course(course))
        return 0 if english else self.tolerance

    def counts_for_high_risk(self, course: str) -> bool:
        return self.tier(course) in ("T1", "T2")


def _rules(course_tiers: Mapping[str, str] | None) -> _Rules:
    # The evaluator's own switch: tiered only with a tier map AND the flag on.
    tiered = course_tiers is not None and is_tiered_objective_enabled()
    return _Rules(
        tiered=tiered,
        tiers=dict(course_tiers or {}) if tiered else {},
        tolerance=get_tiered_t2_tolerance() if tiered else 0,
        english_rule=tiered and is_english_access_rule_enabled(),
    )


@dataclass
class _Board:
    """Sections folded by time: sections of one course that meet at exactly the
    same cells are interchangeable for seating, so they become one section with
    their free seats added up. Sections with no free seat are left out."""

    rep_course: list[str]
    rep_masks: list[tuple[tuple[int, int], ...]]
    rep_cap: list[int]
    rep_of_section: dict[str, int]
    reps_by_course: dict[str, list[int]]


def _fold_sections(sections: list[SectionState]) -> _Board:
    index: dict[tuple[str, tuple[tuple[int, int], ...]], int] = {}
    board = _Board([], [], [], {}, defaultdict(list))
    for section in sorted(sections, key=lambda s: s.section_id):
        free = section.max_capacity - section.current_enrollment
        if free <= 0:
            continue
        by_day: dict[int, int] = defaultdict(int)
        for meeting in section.meetings:
            by_day[meeting.day] |= meeting.mask
        masks = tuple(sorted(by_day.items()))
        key = (section.course_code, masks)
        rep = index.get(key)
        if rep is None:
            rep = index[key] = len(board.rep_course)
            board.rep_course.append(section.course_code)
            board.rep_masks.append(masks)
            board.rep_cap.append(0)
            board.reps_by_course[section.course_code].append(rep)
        board.rep_cap[rep] += free
        board.rep_of_section[section.section_id] = rep
    board.reps_by_course = dict(board.reps_by_course)
    return board


@dataclass
class _Groups:
    """Students who want the same seatable courses and count the same way.

    ``flags`` say which student goals a group's misses count towards: tiered
    ``(high_risk,)``; legacy ``(tier_a_students, students)``. A student already
    certain to count (a wanted course has no section with a free seat) is a
    constant, and the flag is cleared so the model never counts them twice.
    ``dead`` counts those requests by course: unseated in every seating.
    """

    keys: list[tuple[tuple[str, ...], tuple[bool, ...]]]
    sizes: list[int]
    members: list[list[str]]
    constants: dict[str, int]
    dead: Counter[str]


def _group_students(
    profiles: Mapping[str, StudentProfile], board: _Board, rules: _Rules
) -> _Groups:
    constants = {goal: 0 for goal in rules.goals}
    dead_requests: Counter[str] = Counter()
    by_key: dict[tuple[tuple[str, ...], tuple[bool, ...]], list[str]] = {}
    for student_id in sorted(profiles):
        profile = profiles[student_id]
        courses = sorted(set(profile.recommended_courses))
        live = tuple(c for c in courses if c in board.reps_by_course)
        dead = [c for c in courses if c not in board.reps_by_course]
        dead_requests.update(dead)
        tier_a = profile.risk_tier == RiskTier.A
        if rules.tiered:
            sure = tier_a and any(rules.counts_for_high_risk(c) for c in dead)
            constants["high_risk"] += sure
            flags: tuple[bool, ...] = (tier_a and not sure,)
        else:
            constants["tier_a_students"] += tier_a and bool(dead)
            constants["students"] += bool(dead)
            flags = (tier_a and not dead, not dead)
        by_key.setdefault((live, flags), []).append(student_id)
    for course, count in dead_requests.items():
        constants["total"] += count
        if rules.tiered:
            tier = rules.tier(course)
            if tier == "T1":
                constants["t1"] += count
            elif tier == "T2":
                constants[_T2_OVER] += max(0, count - rules.tolerance_of(course))
    keys = sorted(by_key)
    return _Groups(
        keys=keys,
        sizes=[len(by_key[k]) for k in keys],
        members=[by_key[k] for k in keys],
        constants=constants,
        dead=dead_requests,
    )


@dataclass
class _Columns:
    """Every (group, clash-free week) with what it costs on each goal."""

    group: list[int]
    week: list[tuple[int, ...]]  # per course of the group: a folded section, or -1
    secs: list[tuple[int, ...]]
    t2: list[tuple[int, ...]]  # indices into ``t2_courses``
    coef: dict[str, list[int]]
    t2_courses: list[str]
    empty: list[int]  # each group's all-skip week
    at: dict[tuple[int, tuple[int, ...]], int]


def _list_weeks(
    groups: _Groups,
    board: _Board,
    rules: _Rules,
    max_weeks: int,
    deadline: float,
    take: Mapping[str, int] | None = None,
) -> _Columns:
    """Every clash-free week of every group, with what it costs on each goal.

    ``take`` (optional): courses every listed week takes, each at the folded
    section given; no listed week skips them (``timetable_exact_moves`` lists a
    moved section's own weeks with it)."""
    listed: dict[tuple[str, ...], list[tuple[int, ...]]] = {}
    total = 0

    def weeks_of(courses: tuple[str, ...]) -> list[tuple[int, ...]]:
        nonlocal total
        must = [c in take for c in courses] if take else [False] * len(courses)
        options = [
            [take[c]] if forced and take else board.reps_by_course[c]
            for c, forced in zip(courses, must, strict=True)
        ]
        masks = board.rep_masks
        out: list[tuple[int, ...]] = []
        chosen: list[int] = []

        def walk(i: int, occupied: dict[int, int]) -> None:
            nonlocal total
            if i == len(options):
                out.append(tuple(chosen))
                total += 1
                if total > max_weeks:
                    raise ExactSeatingUnavailable(
                        f"more than {max_weeks} weeks to list", reason="too_large"
                    )
                if not total % _LIST_CHECK_EVERY and perf_counter() > deadline:
                    raise ExactSeatingUnavailable("out of time listing weeks", reason="out_of_time")
                return
            if not must[i]:
                chosen.append(-1)
                walk(i + 1, occupied)
                chosen.pop()
            for rep in options[i]:
                rep_masks = masks[rep]
                if any(occupied.get(day, 0) & mask for day, mask in rep_masks):
                    continue
                grown = dict(occupied)
                for day, mask in rep_masks:
                    grown[day] = grown.get(day, 0) | mask
                chosen.append(rep)
                walk(i + 1, grown)
                chosen.pop()

        walk(0, {})
        return out

    t2_index: dict[str, int] = {}
    cols = _Columns([], [], [], [], {goal: [] for goal in rules.goals}, [], [], {})
    for gi, (courses, flags) in enumerate(groups.keys):
        weeks = listed.get(courses)
        if weeks is None:
            weeks = listed[courses] = weeks_of(courses)
        # Groups with the same courses (but counting differently) share one
        # listing, yet each needs its own columns: the guard counts columns.
        if len(cols.group) + len(weeks) > max_weeks:
            raise ExactSeatingUnavailable(
                f"more than {max_weeks} weeks to list", reason="too_large"
            )
        for week in weeks:
            skipped = [c for c, rep in zip(courses, week, strict=True) if rep < 0]
            j = len(cols.group)
            cols.group.append(gi)
            cols.week.append(week)
            cols.secs.append(tuple(rep for rep in week if rep >= 0))
            cols.at[gi, week] = j
            if len(skipped) == len(courses):
                cols.empty.append(j)
            cols.coef["total"].append(len(skipped))
            if rules.tiered:
                cols.coef["high_risk"].append(
                    int(flags[0] and any(rules.counts_for_high_risk(c) for c in skipped))
                )
                cols.coef["t1"].append(sum(1 for c in skipped if rules.tier(c) == "T1"))
                cols.coef[_T2_OVER].append(0)  # this goal lives on the over variables
                t2 = []
                for c in skipped:
                    if rules.tier(c) == "T2":
                        if c not in t2_index:
                            t2_index[c] = len(cols.t2_courses)
                            cols.t2_courses.append(c)
                        t2.append(t2_index[c])
                cols.t2.append(tuple(t2))
            else:
                cols.coef["tier_a_students"].append(int(flags[0] and bool(skipped)))
                cols.coef["students"].append(int(flags[1] and bool(skipped)))
                cols.t2.append(())
    return cols


class _Solver:
    """The column-generation LP and its integer step, one goal after another."""

    def __init__(
        self, groups: _Groups, cols: _Columns, board: _Board, rules: _Rules, deadline: float
    ) -> None:
        import numpy as np
        from ortools.math_opt.python import mathopt

        self.np = np
        self.mathopt = mathopt
        self.groups = groups
        self.cols = cols
        self.board = board
        self.rules = rules
        self.deadline = deadline
        n = len(cols.group)
        self.gidx = np.array(cols.group, dtype=np.int64)
        width = max(1, max((len(s) for s in cols.secs), default=1))
        self.sec_pad = np.full((n, width), len(board.rep_cap), dtype=np.int64)
        for j, secs in enumerate(cols.secs):
            self.sec_pad[j, : len(secs)] = secs
        width = max(1, max((len(t) for t in cols.t2), default=1))
        self.t2_pad = np.full((n, width), len(cols.t2_courses), dtype=np.int64)
        for j, t2 in enumerate(cols.t2):
            self.t2_pad[j, : len(t2)] = t2
        self.coef = {goal: np.array(v, dtype=np.float64) for goal, v in cols.coef.items()}
        self.active = np.zeros(n, dtype=bool)

        model = self.model = mathopt.Model(name="exact_seating")
        self.group_rows = [model.add_linear_constraint(lb=size, ub=size) for size in groups.sizes]
        self.cap_rows = [model.add_linear_constraint(ub=cap) for cap in board.rep_cap]
        self.over_vars = [model.add_variable(lb=0) for _ in cols.t2_courses]
        self.t2_rows = []
        for var, course in zip(self.over_vars, cols.t2_courses, strict=True):
            row = model.add_linear_constraint(lb=-rules.tolerance_of(course))
            row.set_coefficient(var, 1.0)
            self.t2_rows.append(row)
        self.locks: list[tuple[str, Any]] = []  # (goal, row) per goal already held
        self.held: list[tuple[str, int]] = []
        self.vars: dict[int, Any] = {}
        self.goal = rules.goals[0]
        for j in cols.empty:
            self._add(j)
        # A whole seating that meets every goal held so far: everyone on their
        # all-skip week at first, then each goal's best seating.
        self.incumbent = {j: groups.sizes[cols.group[j]] for j in cols.empty}
        self.lp = mathopt.IncrementalSolver(model, mathopt.SolverType.GLOP)

    # ── model upkeep ──
    def _add(self, j: int) -> None:
        var = self.model.add_variable(lb=0)
        self.vars[j] = var
        self.active[j] = True
        cols = self.cols
        self.group_rows[cols.group[j]].set_coefficient(var, 1.0)
        for rep in cols.secs[j]:
            self.cap_rows[rep].set_coefficient(var, 1.0)
        for t in cols.t2[j]:
            self.t2_rows[t].set_coefficient(var, -1.0)
        for goal, row in self.locks:
            if goal != _T2_OVER and self.coef[goal][j]:
                row.set_coefficient(var, float(self.coef[goal][j]))
        if self.goal != _T2_OVER and self.coef[self.goal][j]:
            self.model.objective.set_linear_coefficient(var, float(self.coef[self.goal][j]))

    def add_hint(self, hint: Mapping[str, StudentAssignmentState]) -> None:
        """Start the LP with the weeks a known seating (the greedy's) uses."""
        rep_of = self.board.rep_of_section
        for gi, (courses, _flags) in enumerate(self.groups.keys):
            for student_id in self.groups.members[gi]:
                state = hint.get(student_id)
                if state is None:
                    continue
                week = []
                for course in courses:
                    section_id = state.assigned_sections.get(course)
                    week.append(rep_of.get(section_id, -1) if section_id else -1)
                j = self.cols.at.get((gi, tuple(week)))
                if j is not None and not self.active[j]:
                    self._add(j)

    def _remaining(self) -> float:
        left = self.deadline - perf_counter()
        if left <= 0:
            raise ExactSeatingUnavailable("out of time", reason="out_of_time")
        return left

    def _goal_terms(self, goal: str, keep: list[int], xs: Mapping[int, Any]) -> list[Any]:
        if goal == _T2_OVER:
            raise AssertionError("the over goal has no week terms")
        coef = self.coef[goal]
        return [xs[j] * float(coef[j]) for j in keep if coef[j]]

    # ── one goal ──
    def solve_goal(self, goal: str) -> tuple[int, dict[int, int] | None]:
        """The goal's proven best, held from now on, and a seating that reaches
        it (``None`` when no week can count towards the goal: it is 0)."""
        np = self.np
        mathopt = self.mathopt
        if (not self.over_vars) if goal == _T2_OVER else (not self.coef[goal].any()):
            self._hold(goal, 0)
            return 0, None
        self.goal = goal
        objective = self.model.objective
        objective.clear()
        if goal == _T2_OVER:
            for var in self.over_vars:
                objective.set_linear_coefficient(var, 1.0)
        else:
            coef = self.coef[goal]
            for j, var in self.vars.items():
                if coef[j]:
                    objective.set_linear_coefficient(var, float(coef[j]))
        while True:
            params = mathopt.SolveParameters(
                time_limit=timedelta(seconds=self._remaining()), threads=1
            )
            res = self.lp.solve(params=params)
            if res.termination.reason != mathopt.TerminationReason.OPTIMAL:
                raise _ended(res, "LP", mathopt)
            rc = self._reduced_costs(res, goal)
            fresh = np.nonzero((rc < -_PRICE_EPS) & ~self.active)[0]
            if not len(fresh):
                break
            per_group: Counter[int] = Counter()
            for j in fresh[np.argsort(rc[fresh], kind="stable")]:
                g = int(self.gidx[j])
                if per_group[g] < _PER_GROUP:
                    per_group[g] += 1
                    self._add(int(j))
        z = res.objective_value()
        active = list(self.vars)
        values = res.variable_values([self.vars[j] for j in active])
        xs = dict(zip(active, values, strict=True))
        target = math.ceil(z - _INT_EPS)
        if max((abs(x - round(x)) for x in values), default=0.0) < _INT_EPS:
            value, solution = round(z), {j: round(x) for j, x in xs.items() if round(x)}
        else:
            known, _ = _recheck(self.incumbent, self.groups, self.cols, self.board, self.rules)
            value, solution = self._integer_step(goal, xs, rc, z, target, known[goal])
        for j in solution:
            if not self.active[j]:
                self._add(j)
        self._hold(goal, value)
        self.incumbent = solution
        return value, solution

    def _reduced_costs(self, res: Any, goal: str) -> Any:
        np = self.np
        mu = np.array(res.dual_values(self.group_rows))
        pi = np.append(np.array(res.dual_values(self.cap_rows)), 0.0)
        rho = np.append(np.array(res.dual_values(self.t2_rows)), 0.0)
        cost = self.coef[goal] if goal != _T2_OVER else np.zeros(len(self.gidx))
        rc = cost - mu[self.gidx] - pi[self.sec_pad].sum(1) + rho[self.t2_pad].sum(1)
        for held, row in self.locks:
            if held != _T2_OVER:
                rc = rc - res.dual_values(row) * self.coef[held]
        # The proof rests on these prices: check them against the solver's own.
        active = list(self.vars)
        solver_rc = res.reduced_costs([self.vars[j] for j in active])
        error = max((abs(rc[j] - r) for j, r in zip(active, solver_rc, strict=True)), default=0.0)
        if error > _RC_CHECK_EPS:
            raise ExactSeatingUnavailable(f"reduced costs off by {error:.2e}")
        return rc

    def _integer_step(
        self, goal: str, xs: dict[int, float], rc: Any, z: float, target: int, upper: int
    ) -> tuple[int, dict[int, int]]:
        """The best whole answer, proven: no whole answer is below ``ceil(z)``,
        so one worth ``target`` found on any set of weeks is the best. Search
        the LP's weeks first, then the split groups' cheap weeks, then every
        week whose reduced cost fits under ``target - z`` (no whole answer worth
        ``target`` can use another), raising ``target`` while none exists.
        ``upper`` is the goal's value at the known seating, which meets every
        held goal: ``target`` never needs to pass it, so a search that has
        found nothing by then is solver trouble, refused at once.

        HiGHS's presolve can say "none" of a set that holds an answer (real
        boards short of seats, 2027-01: 3 of 8,272 questions; without presolve
        none). In the first two searches that costs time only; in the last it
        would make the proven best one too high. So there the question is asked
        again without presolve, and only that "none" raises ``target``."""
        np = self.np
        support = sorted(j for j, x in xs.items() if x > 1e-9)
        got = self._mip(support, goal, target)
        if got is None:
            split = {int(self.gidx[j]) for j, x in xs.items() if abs(x - round(x)) > _INT_EPS}
            cheap = np.nonzero(rc <= target - z + _INT_EPS)[0]
            wide = sorted(set(support) | {int(j) for j in cheap if int(self.gidx[j]) in split})
            got = self._mip(wide, goal, target)
        while got is None:
            cheap = np.nonzero(rc <= target - z + _INT_EPS)[0]
            keep = sorted(set(support) | {int(j) for j in cheap})
            got = self._mip(keep, goal, target) or self._mip(keep, goal, target, presolve=False)
            if got is None:
                target += 1
                if target > upper:
                    raise ExactSeatingUnavailable(f"{goal}: no whole answer up to {upper}")
        value, solution = got
        if value != target:
            raise ExactSeatingUnavailable(f"{goal}: found {value}, expected {target}")
        return value, solution

    def _mip(
        self, keep: list[int], goal: str, target: int, *, presolve: bool = True
    ) -> tuple[int, dict[int, int]] | None:
        """The best whole answer worth at most ``target`` on the weeks in ``keep``;
        ``None`` when there is none (see ``_integer_step`` on ``presolve``)."""
        mathopt = self.mathopt
        cols = self.cols
        model = mathopt.Model(name="exact_seating_mip")
        xs = {
            j: model.add_variable(lb=0, ub=self.groups.sizes[cols.group[j]], is_integer=True)
            for j in keep
        }
        by_group: dict[int, list[Any]] = defaultdict(list)
        by_rep: dict[int, list[Any]] = defaultdict(list)
        by_t2: dict[int, list[Any]] = defaultdict(list)
        for j, var in xs.items():
            by_group[cols.group[j]].append(var)
            for rep in cols.secs[j]:
                by_rep[rep].append(var)
            for t in cols.t2[j]:
                by_t2[t].append(var)
        if len(by_group) < len(self.groups.sizes):
            return None  # some group has no week here: nothing whole on this set
        for g, size in enumerate(self.groups.sizes):
            model.add_linear_constraint(mathopt.fast_sum(by_group[g]) == size)
        for rep, vs in by_rep.items():
            model.add_linear_constraint(mathopt.fast_sum(vs) <= self.board.rep_cap[rep])
        overs = []
        for t, course in enumerate(cols.t2_courses):
            over = model.add_variable(lb=0)
            if by_t2[t]:
                model.add_linear_constraint(
                    over >= mathopt.fast_sum(by_t2[t]) - self.rules.tolerance_of(course)
                )
            overs.append(over)

        def expression(name: str) -> Any:
            """The goal over this set of weeks; ``None`` when nothing here counts."""
            terms = overs if name == _T2_OVER else self._goal_terms(name, keep, xs)
            return mathopt.fast_sum(terms) if terms else None

        for held, value in self.held:
            expr = expression(held)
            if expr is not None:
                model.add_linear_constraint(expr <= value)
        objective = expression(goal)
        if objective is not None:  # else nothing kept here counts: any seating is worth 0
            model.add_linear_constraint(objective <= target)
            model.minimize(objective)
        return self._mip_answer(model, keep, xs, presolve)

    def _mip_answer(
        self, model: Any, keep: list[int], xs: Mapping[int, Any], presolve: bool
    ) -> tuple[int, dict[int, int]] | None:
        mathopt = self.mathopt
        params = mathopt.SolveParameters(
            time_limit=timedelta(seconds=self._remaining()),
            relative_gap_tolerance=0.0,
            absolute_gap_tolerance=0.5,  # every goal is a whole number
        )
        # One thread, as every solver of the app; HiGHS takes it through its own
        # options (mathopt's generic ``threads`` is refused for HiGHS).
        params.highs.int_options["threads"] = 1
        if not presolve:
            params.highs.string_options["presolve"] = "off"
        res = mathopt.solve(model, mathopt.SolverType.HIGHS, params=params)
        reason = res.termination.reason
        if reason in (
            mathopt.TerminationReason.INFEASIBLE,
            mathopt.TerminationReason.INFEASIBLE_OR_UNBOUNDED,
        ):
            return None
        if reason != mathopt.TerminationReason.OPTIMAL:
            raise _ended(res, "integer step", mathopt)
        values = res.variable_values([xs[j] for j in keep])
        solution = {j: round(v) for j, v in zip(keep, values, strict=True) if round(v)}
        return round(res.objective_value()), solution

    def _hold(self, goal: str, value: int) -> None:
        row = self.model.add_linear_constraint(ub=value)
        if goal == _T2_OVER:
            for var in self.over_vars:
                row.set_coefficient(var, 1.0)
        else:
            coef = self.coef[goal]
            for j, var in self.vars.items():
                if coef[j]:
                    row.set_coefficient(var, float(coef[j]))
        self.locks.append((goal, row))
        self.held.append((goal, value))


def _recheck(
    solution: dict[int, int], groups: _Groups, cols: _Columns, board: _Board, rules: _Rules
) -> tuple[dict[str, int], Counter[str]]:
    """Count the goals again straight from a seating, and check it.

    Also the seating's unseated requests by course, for the courses it decides
    (``groups.dead`` holds the rest).
    """
    seated: Counter[int] = Counter()
    load: Counter[int] = Counter()
    unseated: Counter[str] = Counter()
    counts = dict.fromkeys(rules.goals, 0)
    for j, n in solution.items():
        gi = cols.group[j]
        seated[gi] += n
        courses, flags = groups.keys[gi]
        for rep in cols.secs[j]:
            load[rep] += n
        skipped = [c for c, rep in zip(courses, cols.week[j], strict=True) if rep < 0]
        unseated.update({c: n for c in skipped})
        counts["total"] += n * len(skipped)
        if rules.tiered:
            counts["high_risk"] += n * int(
                flags[0] and any(rules.counts_for_high_risk(c) for c in skipped)
            )
            counts["t1"] += n * sum(1 for c in skipped if rules.tier(c) == "T1")
        else:
            counts["tier_a_students"] += n * int(flags[0] and bool(skipped))
            counts["students"] += n * int(flags[1] and bool(skipped))
    if rules.tiered:
        counts[_T2_OVER] = sum(
            max(0, k - rules.tolerance_of(c)) for c, k in unseated.items() if rules.tier(c) == "T2"
        )
    if any(seated[g] != size for g, size in enumerate(groups.sizes)):
        raise ExactSeatingUnavailable("recheck: a group is not fully placed")
    if any(load[rep] > board.rep_cap[rep] for rep in load):
        raise ExactSeatingUnavailable("recheck: a section is over its seats")
    return counts, unseated


def exact_seat_counts(
    sections: list[SectionState],
    profiles: Mapping[str, StudentProfile],
    course_tiers: Mapping[str, str] | None,
    *,
    hint: Mapping[str, StudentAssignmentState] | None = None,
    time_limit: float = DEFAULT_TIME_LIMIT_SECONDS,
    max_weeks: int = MAX_WEEKS,
) -> dict[str, Any]:
    """The proven-best seat counts of a board, in the panel's ``seats`` shape.

    ``sections``, ``profiles`` and ``course_tiers`` are the panel's own inputs;
    ``hint`` (optional) is a seating to start from, such as the greedy's
    ``assignment_states``: it only speeds the search, never the answer.

    Tiered: ``high_risk`` (students), ``required`` (T1 + T2 over tolerance),
    ``flexible`` and ``total`` (requests), as ``_seat_tiers`` reads them off the
    greedy. Legacy: ``total`` only. Then ``courses``: each course's unseated
    requests in the best seating found, by course key (a course with none is
    left out); they add up to ``total``. Only the counts are proven: another
    seating as good on every goal may split them between courses differently.
    Plus ``goals`` (every goal's proven value, in order), ``seconds`` and
    ``weeks`` (listed).

    Raises ``ExactSeatingUnavailable`` when the counts cannot be proven within
    ``time_limit`` seconds or the board has more than ``max_weeks`` weeks over
    all its groups.
    """
    started = perf_counter()
    answer = _solve(
        sections,
        profiles,
        course_tiers,
        hint=hint,
        deadline=started + time_limit,
        max_weeks=max_weeks,
    )
    return _counts(answer, started)


def exact_seating(
    sections: list[SectionState],
    profiles: Mapping[str, StudentProfile],
    course_tiers: Mapping[str, str] | None,
    *,
    hint: Mapping[str, StudentAssignmentState] | None = None,
    time_limit: float = DEFAULT_TIME_LIMIT_SECONDS,
    max_weeks: int = MAX_WEEKS,
) -> dict[str, Any]:
    """``exact_seat_counts``' answer and the seating itself: ``seating`` maps
    every student of ``profiles`` to their sections in that proven-best
    seating, course key -> section id (empty for a student with no seat).

    The counts are the proven ones; the seating is one of the seatings that
    reach them. Where the seating leaves a choice (which students of a group
    take which week, which of two sections that meet at the same times), it
    keeps ``hint``'s, so a student the hint seats well keeps their sections
    (``_expand``). For the workspace's Apply best seating, display only:
    nothing is saved and no optimiser stage reads it.

    Raises ``ExactSeatingUnavailable`` as ``exact_seat_counts`` does.
    """
    started = perf_counter()
    answer = _solve(
        sections,
        profiles,
        course_tiers,
        hint=hint,
        deadline=started + time_limit,
        max_weeks=max_weeks,
    )
    seating = _expand(answer, sections, hint)
    result = _counts(answer, started)
    result["seating"] = seating
    return result


@dataclass
class _Answer:
    """A board's proven-best seating as the solver leaves it: ``solution``
    holds how many students of each group take each listed week of ``cols``
    (None, with no solution, when no group wants a seatable course);
    ``counts`` every goal with the constants added; ``misses`` the unseated
    requests by course."""

    rules: _Rules
    board: _Board
    groups: _Groups
    cols: _Columns | None
    solution: dict[int, int]
    counts: dict[str, int]
    misses: Counter[str]
    weeks: int


def _solve(
    sections: list[SectionState],
    profiles: Mapping[str, StudentProfile],
    course_tiers: Mapping[str, str] | None,
    *,
    hint: Mapping[str, StudentAssignmentState] | None,
    deadline: float,
    max_weeks: int,
) -> _Answer:
    rules = _rules(course_tiers)
    board = _fold_sections(sections)
    groups = _group_students(profiles, board, rules)
    values = dict.fromkeys(rules.goals, 0)
    misses: Counter[str] = Counter(groups.dead)
    weeks = 0
    cols: _Columns | None = None
    solution: dict[int, int] = {}
    deciding = [g for g, (courses, _flags) in enumerate(groups.keys) if courses]
    if deciding:
        cols = _list_weeks(groups, board, rules, max_weeks, deadline)
        weeks = len(cols.group)
        solver = _Solver(groups, cols, board, rules, deadline=deadline)
        if hint:
            solver.add_hint(hint)
        for goal in rules.goals:
            values[goal], reached = solver.solve_goal(goal)
            if reached is not None:
                solution = reached
        # "total" always has weeks that count (every group can skip a course), so
        # the last goal's seating is the final one and meets every held goal.
        rechecked, decided = _recheck(solution, groups, cols, board, rules)
        if rechecked != values:
            raise ExactSeatingUnavailable("recheck: the seating does not give the proven counts")
        misses.update(decided)
    counts = {goal: values[goal] + groups.constants[goal] for goal in rules.goals}
    return _Answer(rules, board, groups, cols, solution, counts, misses, weeks)


def _expand(
    answer: _Answer,
    sections: list[SectionState],
    hint: Mapping[str, StudentAssignmentState] | None,
) -> dict[str, dict[str, str]]:
    """Each student's sections in the answer's seating: course key -> section id.

    The model counts the students of a group on each week, and they are
    interchangeable, so this only decides WHO takes each week and which of a
    folded section's sections (same course, same times) each of its students
    sits in. Both keep the hint's choice where the seating allows it:

    - a week goes first to the group's students the hint seats on that very
      week, then to the rest in id order, the weeks in order;
    - a folded section's students go first to the section the hint seats them
      in while it has a free seat, then each to the one with the most free
      seats left (then the lowest id).

    The answer itself never changes: the same weeks, the same seats per folded
    section, so the counts stay the proven ones.
    """
    groups, board, cols = answer.groups, answer.board, answer.cols
    hint = hint or {}
    seating: dict[str, dict[str, str]] = {
        student_id: {} for members in groups.members for student_id in members
    }
    if cols is None:
        return seating
    rep_of = board.rep_of_section
    left_by_group: dict[int, dict[tuple[int, ...], int]] = defaultdict(dict)
    for j, n in answer.solution.items():
        if n > 0:
            left_by_group[cols.group[j]][cols.week[j]] = n
    holders: dict[int, list[tuple[str, str]]] = defaultdict(list)

    def take(student_id: str, courses: tuple[str, ...], week: tuple[int, ...]) -> None:
        for course, rep in zip(courses, week, strict=True):
            if rep >= 0:
                holders[rep].append((student_id, course))

    for gi, (courses, _flags) in enumerate(groups.keys):
        left = left_by_group.get(gi, {})
        rest: list[str] = []
        for student_id in groups.members[gi]:
            state = hint.get(student_id)
            own = tuple(
                rep_of.get(state.assigned_sections.get(course, ""), -1) if state else -1
                for course in courses
            )
            if left.get(own, 0) > 0:
                left[own] -= 1
                take(student_id, courses, own)
            else:
                rest.append(student_id)
        weeks = [week for week in sorted(left) for _ in range(left[week])]
        if len(weeks) != len(rest):
            raise ExactSeatingUnavailable("expand: a group's weeks do not match its students")
        for student_id, week in zip(rest, weeks, strict=True):
            take(student_id, courses, week)

    twins: dict[int, list[str]] = defaultdict(list)
    free: dict[str, int] = {}
    for section in sorted(sections, key=lambda s: s.section_id):
        rep = rep_of.get(section.section_id)
        if rep is not None:
            twins[rep].append(section.section_id)
            free[section.section_id] = section.max_capacity - section.current_enrollment
    for rep in sorted(holders):
        later: list[tuple[str, str]] = []
        for student_id, course in holders[rep]:
            state = hint.get(student_id)
            mine = state.assigned_sections.get(course) if state is not None else None
            if mine is not None and rep_of.get(mine) == rep and free[mine] > 0:
                free[mine] -= 1
                seating[student_id][course] = mine
            else:
                later.append((student_id, course))
        for student_id, course in later:
            pick = min(twins[rep], key=lambda section_id: (-free[section_id], section_id))
            if free[pick] <= 0:
                raise ExactSeatingUnavailable("expand: a section is over its seats")
            free[pick] -= 1
            seating[student_id][course] = pick
    return seating


def _counts(answer: _Answer, started: float) -> dict[str, Any]:
    """``exact_seat_counts``' answer from a solved board."""
    rules, counts, misses, weeks = answer.rules, answer.counts, answer.misses, answer.weeks
    courses = {course: misses[course] for course in sorted(misses) if misses[course] > 0}
    seconds = round(perf_counter() - started, 3)
    if rules.tiered:
        required = counts["t1"] + counts[_T2_OVER]
        return {
            "assessed": True,
            "layout": "tiered",
            "high_risk": counts["high_risk"],
            "required": required,
            "flexible": counts["total"] - required,
            "total": counts["total"],
            "courses": courses,
            "goals": counts,
            "seconds": seconds,
            "weeks": weeks,
        }
    return {
        "assessed": True,
        "layout": "legacy",
        "total": counts["total"],
        "courses": courses,
        "goals": counts,
        "seconds": seconds,
        "weeks": weeks,
    }
