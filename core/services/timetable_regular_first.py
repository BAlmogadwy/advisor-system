"""Regular-first re-seating (owner, 2026-12-15), behind ``TIMETABLE_REGULAR_FIRST_SEATING``.

The seating (``timetable_student_assignment.assign_students_to_sections``) seats
students with a failed course first, then students near graduation, then
everyone else. That guarantees them a place, but regular students mostly come
last and get the sections nobody took. Once everyone is seated, this pass moves
seated students between the sections of the courses they already hold, so that
REGULAR students (``StudentProfile.is_regular``: they take every timetabled
course of their own plan term not yet passed, see ``timetable_regular_students``)
wait as little as possible between classes, and only then everyone else. Another
student may get a worse week for it, but keeps every seat and gains no clash, so
they can still register (owner, 2026-12-15).

Where sections belong to departments (``SectionState.home``), a seat in another
department counts as the seating counts it: some minutes more waiting
(``minutes_elsewhere``). So a student leaves the own department for a better week only.

What it never changes (the guard re-checks each one; a failure restores the
seating exactly as it was):

* who is seated in which course, and every unresolved course: only the section
  of a seated course changes;
* clashes: a student moves only to a clash-free week, and a student whose week
  already clashes stays where they are;
* a regular student's waiting time: it never rises;
* a student's "mainly for programme" grouping cost: it never rises;
* seats: no section passes its capacity and no section's reserve use rises (a
  section holds at most today's count or its regular limit, whichever is more).

Reserve use can fall, when a student leaves a section over its regular limit.
Moving students between sections of one course never changes the course's free
seats, so, like the programme grouping pass, this pass adds its change to each
section's reserve use to ``reserve_shift`` and every reserve reader subtracts it:
each section reads exactly as it did without the pass (never below zero). So
every count the panel shows and every position of the objective but the waiting
time (seated, unseated, clashes, the course tiers, reserve, reserve-heavy
sections) is the same with or without it. What changes is who sits in which
section: each section's head count and the moved students' weeks (waiting time,
day load), and so the soft quality penalty that reads them, which is only a
tie-break of Optimise's ranking (and Optimise's ranking never runs the pass).

The answer is exact. Students with the same seated courses, programme, regular
flag and current sections are interchangeable, so the model has one integer per
(group of such students, week the group may take): how many of them take it.
CP-SAT minimises, in order, (1) the regular students' total waiting minutes and
(2) everyone else's, and among equal answers keeps the most students where they
were. One worker, a fixed seed and a deterministic work budget: the same board
gives the same seating on every read. A stage stopped by its budget keeps the
best answer found, which is never worse than today's (today's seating is the
solver's first answer); with no answer the seating stays as it was.

A timetable of several departments has too many weeks for that model (scenario
82, 1,142 students: up to 126,000, where one department has some 2,000): it used
its whole budget and moved almost nobody. Past ``MAX_MODEL_WEEKS`` the two stages
are the same, but the model is given only the weeks that can shorten the waiting
(``_solve_large``); its search is counted work too. The linear relaxation says how
good any answer can be: ``proven`` means that no answer has less waiting.

Only the quality panel and the plan lens ask for it (the ``regular_first`` flag),
on the seating that the pages and exports show. Optimise's trial seatings never
run it: it would make Optimise several times slower, and it never changes a
count that Optimise ranks first.
"""

from __future__ import annotations

import logging
import time
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from core.services import timetable_student_assignment as ssa
from core.services.timetable_assignment_models import (
    SectionState,
    StudentAssignmentState,
    StudentProfile,
)

logger = logging.getLogger(__name__)

#: Steps spent listing one course set's clash-free weeks. Past it, the students
#: holding that course set stay where they are (the boards measured need < 1,000).
MAX_WEEK_STEPS = 20_000
#: CP-SAT deterministic work per stage (about seconds of one core). The largest
#: boards measured need under 0.5 per stage.
STAGE_WORK = 10.0
#: A wall-clock ceiling per stage: a safety net only, never reached on a normal board.
STAGE_SECONDS = 30.0
#: The most (group, week) numbers one model is given at once. The boards of one
#: department have up to 2,400 and are proven in a second.
MAX_MODEL_WEEKS = 10_000
#: Past it: how many weeks a group may add in one round, and the least a week must
#: save (minutes, by the linear model's prices) to be added.
WEEKS_PER_GROUP = 5
LEAST_SAVING = 1e-6
#: The search for whole students gets this many weeks and may branch this many times:
#: counted work, so the same board always gets the same seating.
WEEKS_SEARCHED = 5_000
SEARCH_BRANCHES = 40

Week = tuple[str, ...]


def _week_gap(infos: list[ssa._SecInfo]) -> int:
    """A week's waiting minutes, as ``_Seat.from_state`` adds them up."""
    by_day: dict[int, list[tuple[int, int]]] = {}
    for info in infos:
        for day, meetings, _ordered, _alone in info.campus:
            by_day.setdefault(day, []).extend(meetings)
    total = 0
    for chain in by_day.values():
        chain.sort(key=ssa._START)
        total += ssa._sorted_gap(chain)
    return total


def _clash_free_weeks(
    courses: tuple[str, ...], pairs_by_course: ssa._CoursePairs
) -> list[tuple[Week, int]] | None:
    """Every clash-free choice of one section per course, with its waiting minutes.

    A meeting clashes with any other meeting it overlaps on the same day, online
    ones included and a section's own meetings too: the objective's clash count
    (``_meeting_pairs``) is zero exactly for these weeks. ``None`` when listing
    them would take more than ``MAX_WEEK_STEPS`` steps.
    """
    options = [pairs_by_course[course] for course in courses]
    weeks: list[tuple[Week, int]] = []
    chosen: list[tuple[str, ssa._SecInfo]] = []
    occupied: dict[int, int] = defaultdict(int)
    steps = 0

    def walk(index: int) -> bool:
        nonlocal steps
        if index == len(options):
            weeks.append(
                (tuple(sid for sid, _info in chosen), _week_gap([i for _sid, i in chosen]))
            )
            return True
        for section, info in options[index]:
            steps += 1
            if steps > MAX_WEEK_STEPS:
                return False
            placed: list[tuple[int, int]] = []
            for day, mask in info.dm:
                if occupied[day] & mask:
                    break
                occupied[day] |= mask
                placed.append((day, mask))
            else:
                chosen.append((section.section_id, info))
                finished = walk(index + 1)
                chosen.pop()
                for day, mask in placed:
                    occupied[day] &= ~mask
                if not finished:
                    return False
                continue
            for day, mask in placed:
                occupied[day] &= ~mask
        return True

    return weeks if walk(0) else None


class _Board:
    """The seated board as the pass reads it: marks, programmes, regular flags."""

    def __init__(
        self,
        states: dict[str, StudentAssignmentState],
        profiles: Mapping[str, StudentProfile],
        pairs_by_course: ssa._CoursePairs,
    ) -> None:
        self.states = states
        self.pairs_by_course = pairs_by_course
        self.infos = pairs_by_course.infos
        self.sections_by_id: dict[str, SectionState] = self.infos.sections_by_id
        self.mark = {
            sid: str(section.preferred_programme or "").strip().upper()
            for sid, section in self.sections_by_id.items()
        }
        own: dict[str, set[str]] = defaultdict(set)
        for sid, section in self.sections_by_id.items():
            if self.mark[sid]:
                own[section.course_code].add(self.mark[sid])
        self.own = own
        self.programme = {
            sid: str(getattr(profiles.get(sid), "department", "") or "").strip().upper()
            for sid in states
        }
        self.regular = {
            sid: bool(getattr(profiles.get(sid), "is_regular", False)) for sid in states
        }
        #: The department of each programme, "" where no section belongs to one.
        self.home = {self.programme[sid]: getattr(profiles.get(sid), "home", "") for sid in states}

    def grouping_cost(self, programme: str, courses: tuple[str, ...], week: Week) -> int:
        return sum(
            ssa.programme_grouping_cost(
                programme,
                self.mark[section_id],
                bool(programme) and programme in self.own.get(course, ()),
            )
            for course, section_id in zip(courses, week, strict=True)
        )

    def minutes_elsewhere(self, programme: str, week: Week) -> int:
        """What the week's seats in other departments cost a student of ``programme``."""
        home = self.home[programme]
        if not home:
            return 0
        return sum(ssa.minutes_elsewhere(home, self.sections_by_id[sid]) for sid in week)

    def clash_pairs(self, section_ids) -> int:
        return ssa._meeting_pairs([self.infos.seated(sid).dm for sid in section_ids])


def _empty_report() -> dict:
    return {
        "students": 0,
        "regular_students": 0,
        "students_moved": 0,
        "students_kept_in_place": 0,
        "regular_gap_minutes_before": 0,
        "regular_gap_minutes_after": 0,
        "other_gap_minutes_before": 0,
        "other_gap_minutes_after": 0,
        "regular_students_worse": 0,
        "other_students_worse": 0,
        "proven": False,
        "outcome": "unchanged",
    }


def reseat_regular_first(
    states: dict[str, StudentAssignmentState],
    profiles: Mapping[str, StudentProfile],
    pairs_by_course: ssa._CoursePairs,
    seats: dict[str, ssa._Seat],
    report: dict | None = None,
    reserve_shift: dict[str, int] | None = None,
) -> None:
    """Re-section the seated students regular-first, in place (module docstring).

    ``states``, ``pairs_by_course`` and ``seats`` are the finished seating's own
    (``assign_students_to_sections``). ``report`` (optional) receives what the
    pass did; ``outcome`` is ``moved``, ``unchanged``, ``reverted`` (the guard
    restored the seating; logged as an error) or ``failed`` (an error left the
    seating as it was; logged). ``reserve_shift`` (optional) is the seating's own
    dict: the pass adds its change to each section's reserve use to it, so the
    reserve readers that subtract it read every section as without the pass.
    """
    out = _empty_report()
    try:
        _run(states, profiles, pairs_by_course, seats, out, reserve_shift)
    except Exception:
        logger.exception("regular-first re-seating failed; the seating is left as it was")
        out["outcome"] = "failed"
    if report is not None:
        report.update(out)


def _run(
    states: dict[str, StudentAssignmentState],
    profiles: Mapping[str, StudentProfile],
    pairs_by_course: ssa._CoursePairs,
    seats: dict[str, ssa._Seat],
    out: dict,
    reserve_shift: dict[str, int] | None = None,
) -> None:
    board = _Board(states, profiles, pairs_by_course)
    seated = sorted(sid for sid, state in states.items() if state.assigned_sections)
    gap_before = {sid: states[sid].total_gap_minutes for sid in seated}
    out["students"] = len(seated)
    out["regular_students"] = sum(1 for sid in seated if board.regular[sid])
    regular_total = sum(gap_before[sid] for sid in seated if board.regular[sid])
    other_total = sum(gap_before[sid] for sid in seated if not board.regular[sid])
    out["regular_gap_minutes_before"] = out["regular_gap_minutes_after"] = regular_total
    out["other_gap_minutes_before"] = out["other_gap_minutes_after"] = other_total

    # Interchangeable students: same seated courses, programme, flag and week.
    groups: dict[tuple, list[str]] = defaultdict(list)
    for sid in seated:
        assigned = states[sid].assigned_sections
        courses = tuple(sorted(assigned))
        week = tuple(assigned[course] for course in courses)
        groups[(courses, board.programme[sid], board.regular[sid], week)].append(sid)

    weeks_of: dict[tuple[str, ...], list[tuple[Week, int]] | None] = {}
    gaps_of: dict[tuple[str, ...], dict[Week, int]] = {}
    movable: list[tuple[tuple, list[tuple[Week, int]]]] = []
    kept_in_place = 0
    for key in sorted(groups):
        courses, programme, regular, current = key
        if courses not in weeks_of:
            weeks_of[courses] = _clash_free_weeks(courses, pairs_by_course)
            gaps_of[courses] = dict(weeks_of[courses] or ())
        weeks = weeks_of[courses]
        gap_now = gaps_of[courses].get(current)
        if weeks is None or gap_now is None:  # too many weeks to list, or a clash today
            kept_in_place += len(groups[key])
            continue
        cost_now = board.grouping_cost(programme, courses, current)
        allowed = [
            (week, gap + board.minutes_elsewhere(programme, week))
            for week, gap in weeks
            if (not regular or gap <= gap_now)
            and board.grouping_cost(programme, courses, week) <= cost_now
        ]
        if len(allowed) > 1:
            movable.append((key, allowed))
    out["students_kept_in_place"] = kept_in_place
    if not movable:
        out["proven"] = True
        return

    solution, proven = _solve(board, groups, movable)
    out["proven"] = proven
    if solution is None:
        return
    moves = _moves(groups, movable, solution)
    if not moves:
        return
    _apply_moves(board, seats, moves, gap_before, out, reserve_shift)


def _solve(
    board: _Board,
    groups: dict[tuple, list[str]],
    movable: list[tuple[tuple, list[tuple[Week, int]]]],
) -> tuple[dict[tuple[int, int], int] | None, bool]:
    """Two lexicographic stages. Returns ``{(group, week): count}`` (a week left out
    has nobody) and whether both stages are proven."""
    if sum(len(allowed) for _key, allowed in movable) > MAX_MODEL_WEEKS:
        return _solve_large(board, groups, movable)
    return _solve_whole(board, groups, movable)


def _seats_for_movers(
    board: _Board,
    groups: dict[tuple, list[str]],
    movable: list[tuple[tuple, list[tuple[Week, int]]]],
) -> dict[str, int]:
    """Each section's seats for the students who may move: those they hold and those free.

    Never past capacity, and never more reserve than today.
    """
    movers_in: dict[str, int] = defaultdict(int)
    for key, _allowed in movable:
        for section_id in key[3]:
            movers_in[section_id] += len(groups[key])
    seats = {}
    for section_id in {s for _key, allowed in movable for week, _gap in allowed for s in week}:
        section = board.sections_by_id[section_id]
        limit = max(section.current_enrollment, section.regular_limit())
        seats[section_id] = limit - (section.current_enrollment - movers_in[section_id])
    return seats


def _solve_whole(
    board: _Board,
    groups: dict[tuple, list[str]],
    movable: list[tuple[tuple, list[tuple[Week, int]]]],
) -> tuple[dict[tuple[int, int], int] | None, bool]:
    """CP-SAT on every week at once."""
    from ortools.sat.python import cp_model

    model = cp_model.CpModel()
    counts: dict[tuple[int, int], cp_model.IntVar] = {}
    load: dict[str, list] = defaultdict(list)
    regular_terms, other_terms, kept_terms = [], [], []
    students = 0
    for g, (key, allowed) in enumerate(movable):
        size = len(groups[key])
        students += size
        current = key[3]
        row = []
        for w, (week, gap) in enumerate(allowed):
            var = model.NewIntVar(0, size, f"g{g}w{w}")
            counts[g, w] = var
            row.append(var)
            (regular_terms if key[2] else other_terms).append(gap * var)
            if week == current:
                kept_terms.append(var)
            for section_id in week:
                load[section_id].append(var)
            model.AddHint(var, size if week == current else 0)
        model.Add(sum(row) == size)
    seats = _seats_for_movers(board, groups, movable)
    for section_id in sorted(load):
        model.Add(sum(load[section_id]) <= seats[section_id])

    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = 1
    solver.parameters.random_seed = 0
    solver.parameters.max_deterministic_time = STAGE_WORK
    solver.parameters.max_time_in_seconds = STAGE_SECONDS

    proven = True
    solution = None
    stages = []
    if regular_terms:
        stages.append(sum(regular_terms))
    # Everyone else's waiting time first, then the most students left in place.
    stages.append((students + 1) * sum(other_terms) - sum(kept_terms))
    for objective in stages:
        model.Minimize(objective)
        status = solver.Solve(model)
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            return solution, False
        proven = proven and status == cp_model.OPTIMAL
        solution = {index: int(solver.Value(var)) for index, var in counts.items()}
        model.Add(objective <= int(round(solver.ObjectiveValue())))
        model.ClearHints()
        for index, var in counts.items():
            model.AddHint(var, solution[index])
    return solution, proven


class _WeekTable:
    """Every (group, allowed week) of a large board as one row, to price all at once."""

    def __init__(
        self,
        board: _Board,
        groups: dict[tuple, list[str]],
        movable: list[tuple[tuple, list[tuple[Week, int]]]],
    ) -> None:
        import numpy as np

        seats = _seats_for_movers(board, groups, movable)
        section_ids = sorted(seats)
        number = {section_id: i for i, section_id in enumerate(section_ids)}
        self.seats = [seats[section_id] for section_id in section_ids]
        self.sizes = [len(groups[key]) for key, _allowed in movable]
        #: Each row's place in ``movable``: (group, week of its list).
        self.index = [
            (g, w) for g, (_key, allowed) in enumerate(movable) for w in range(len(allowed))
        ]
        self.group = np.array([g for g, _w in self.index], dtype=np.int64)
        width = max(len(key[0]) for key, _allowed in movable)
        # A short week is filled with one more section, which has no price.
        self.sections = np.full((len(self.index), width), len(section_ids), dtype=np.int64)
        gaps = np.zeros(len(self.index), dtype=np.int64)
        regular = np.zeros(len(self.index), dtype=bool)
        #: Is this the week the group's students have now?
        self.current = np.zeros(len(self.index), dtype=bool)
        for row, (g, w) in enumerate(self.index):
            key, allowed = movable[g]
            week, gap = allowed[w]
            self.sections[row, : len(week)] = [number[section_id] for section_id in week]
            gaps[row], regular[row], self.current[row] = gap, key[2], week == key[3]
        #: The waiting each stage counts: the regular students' and everyone else's.
        self.stages = (np.where(regular, gaps, 0), np.where(regular, 0, gaps))
        #: Every total is a multiple of this many minutes.
        self.step = max(1, int(np.gcd.reduce(gaps)))
        #: Taken off a student's present week in the last stage: too little, all
        #: together, to be worth one step, so it only decides between equal answers.
        self.stay = self.step / (2 * (sum(self.sizes) + 1))

    def sections_of(self, row: int) -> list[int]:
        return [int(s) for s in self.sections[row] if s < len(self.seats)]


@dataclass(frozen=True)
class _Stage:
    """What one stage lowers (``costs``, one per row) and what it may not pass."""

    costs: Any
    held: tuple[Any, int] | None  # the stage before: its costs and the total it reached


@dataclass(frozen=True)
class _Linear:
    """The best answer of a stage in fractions of students."""

    total: float  # no whole answer is below it
    used: dict[int, float]  # its weeks: {row: students}
    above: Any  # by how much a student in a week makes an answer worse, one per row


def _solve_large(
    board: _Board,
    groups: dict[tuple, list[str]],
    movable: list[tuple[tuple, list[tuple[Week, int]]]],
) -> tuple[dict[tuple[int, int], int], bool]:
    """The two stages of ``_solve_whole``, each on the weeks that can help it.

    The weeks the students have now are the first answer. In each stage every week that
    can lower the total joins (``_linear_answer``), and then a better whole answer is
    searched (``_whole_answer``) among those that matter most (``_weeks_to_search``).
    A stage that finds nothing keeps the answer before it. Proven: no answer has less
    waiting, because the linear total is less than one step below.
    """
    table = _WeekTable(board, groups, movable)
    answer = {row: table.sizes[g] for row, (g, _w) in enumerate(table.index) if table.current[row]}
    joined = set(answer)
    proven = True
    held: tuple[Any, int] | None = None
    for costs in table.stages:
        last = held is not None
        stage = _Stage(costs - table.stay * table.current if last else costs, held)
        linear = _linear_answer(table, stage, joined)
        if linear is None:
            proven = False
            break
        answer = _whole_answer(
            table, stage, _weeks_to_search(table, linear, joined, answer), answer
        )
        total = sum(int(costs[row]) * count for row, count in answer.items())
        proven = proven and total < linear.total + table.step - LEAST_SAVING
        held = (costs, total)
    return {table.index[row]: count for row, count in answer.items()}, proven


def _linear_answer(table: _WeekTable, stage: _Stage, joined: set[int]) -> _Linear | None:
    """The best answer in fractions of students, ``None`` when the solver has none.

    The linear model of the joined weeks prices each seat and each group's place. A
    week that costs less than its seats and its place are worth lowers the total: it
    is added to ``joined`` and the model is solved again, until there is none left.
    """
    import numpy as np
    from ortools.math_opt.python import mathopt  # type: ignore[import-untyped]

    model = mathopt.Model(name="reseat_large")
    places = [model.add_linear_constraint(lb=size, ub=size) for size in table.sizes]
    seats = [model.add_linear_constraint(ub=free) for free in table.seats]
    held: Any = None
    limit: Any = None
    if stage.held:
        held, most = stage.held
        limit = model.add_linear_constraint(ub=most)
    active = np.zeros(len(table.index), dtype=bool)
    parts = {}

    def join(row: int) -> None:
        var = parts[row] = model.add_variable(lb=0)
        active[row] = True
        places[table.group[row]].set_coefficient(var, 1.0)
        for section in table.sections_of(row):
            seats[section].set_coefficient(var, 1.0)
        if stage.costs[row]:
            model.objective.set_linear_coefficient(var, float(stage.costs[row]))
        if held is not None and held[row]:
            limit.set_coefficient(var, float(held[row]))

    for row in sorted(joined):
        join(row)
    solver = mathopt.IncrementalSolver(model, mathopt.SolverType.GLOP)
    until = time.monotonic() + STAGE_SECONDS
    while True:
        seconds = max(0.0, until - time.monotonic())
        params = mathopt.SolveParameters(time_limit=timedelta(seconds=seconds), threads=1)
        result = solver.solve(params=params)
        if result.termination.reason != mathopt.TerminationReason.OPTIMAL:
            logger.warning("regular-first re-seating: linear model %s", result.termination.reason)
            return None
        worth = np.append(np.array(result.dual_values(seats)), 0.0)
        left = stage.costs - np.array(result.dual_values(places))[table.group]
        left = left - worth[table.sections].sum(axis=1)
        if held is not None:
            left = left - result.dual_values(limit) * held
        fresh = np.nonzero((left < -LEAST_SAVING) & ~active)[0]
        if not len(fresh):
            joined.update(parts)
            values = result.variable_values(list(parts.values()))
            used = {row: x for row, x in zip(parts, values, strict=True) if x > LEAST_SAVING}
            return _Linear(result.objective_value(), used, left)
        added: dict[int, int] = defaultdict(int)
        for row in fresh[np.argsort(left[fresh], kind="stable")]:
            group = int(table.group[row])
            if added[group] < WEEKS_PER_GROUP:
                added[group] += 1
                join(int(row))


def _weeks_to_search(
    table: _WeekTable, linear: _Linear, joined: set[int], before: dict[int, int]
) -> list[int]:
    """The rows that can be part of a good whole answer, ``WEEKS_SEARCHED`` of them.

    First the weeks of the linear answer (most groups are whole in it already), every
    joined week of the groups it splits, and the weeks of the answer ``before``. Then
    the others, those that make an answer the least worse first.
    """
    import numpy as np

    split = {
        int(table.group[row]) for row, x in linear.used.items() if abs(x - round(x)) > LEAST_SAVING
    }
    has_joined = np.zeros(len(table.index), dtype=bool)
    has_joined[list(joined)] = True
    first = has_joined & np.isin(table.group, list(split))
    first[[*linear.used, *before]] = True
    order = np.lexsort((~has_joined, np.round(linear.above, 6), ~first))
    return [int(row) for row in order[: max(WEEKS_SEARCHED, int(first.sum()))]]


def _whole_answer(
    table: _WeekTable, stage: _Stage, rows: list[int], before: dict[int, int]
) -> dict[int, int]:
    """Whole students on these weeks, ``{row: students}``, searched from the answer
    ``before`` (its weeks are among them) and never worse than it. HiGHS, one thread."""
    from ortools.math_opt.python import mathopt

    model = mathopt.Model(name="reseat_large_whole")
    counts = {}
    of_group: dict[int, list] = defaultdict(list)
    load: dict[int, list] = defaultdict(list)
    for row in sorted(rows):
        group = int(table.group[row])
        var = model.add_variable(lb=0, ub=table.sizes[group], is_integer=True)
        counts[row] = var
        of_group[group].append(var)
        for section in table.sections_of(row):
            load[section].append(var)
    for group, size in enumerate(table.sizes):
        model.add_linear_constraint(mathopt.fast_sum(of_group[group]) == size)
    for section in sorted(load):
        model.add_linear_constraint(mathopt.fast_sum(load[section]) <= table.seats[section])

    def total_of(costs: Any) -> Any:
        return mathopt.fast_sum(
            [float(costs[row]) * var for row, var in counts.items() if costs[row]]
        )

    if stage.held and stage.held[0][list(counts)].any():
        model.add_linear_constraint(total_of(stage.held[0]) <= stage.held[1])
    model.minimize(total_of(stage.costs))
    params = mathopt.SolveParameters(
        time_limit=timedelta(seconds=STAGE_SECONDS),
        relative_gap_tolerance=0.0,
        # The last stage must also be right about who stays in place.
        absolute_gap_tolerance=(table.stay if stage.held else table.step) / 2,
        node_limit=SEARCH_BRANCHES,
    )
    # HiGHS keeps one thread scheduler per process: like its other callers, ask for one
    # thread, through its own options.
    params.highs.int_options["threads"] = 1
    start = mathopt.SolutionHint({var: float(before.get(row, 0)) for row, var in counts.items()})
    result = mathopt.solve(
        model,
        mathopt.SolverType.HIGHS,
        params=params,
        model_params=mathopt.ModelSolveParameters(solution_hints=[start]),
    )
    if result.termination.limit == mathopt.Limit.TIME:  # another read may end elsewhere
        logger.warning("regular-first re-seating: the search was stopped by the clock")
    total = sum(float(stage.costs[row]) * count for row, count in before.items())
    if not result.has_primal_feasible_solution() or result.objective_value() > total:
        return before
    values = result.variable_values(list(counts.values()))
    return {row: round(x) for row, x in zip(counts, values, strict=True) if round(x)}


def _moves(
    groups: dict[tuple, list[str]],
    movable: list[tuple[tuple, list[tuple[Week, int]]]],
    solution: dict[tuple[int, int], int],
) -> list[tuple[str, tuple[str, ...], Week]]:
    """Who goes where: in each group the first ids keep their week, in id order."""
    moves = []
    for g, (key, allowed) in enumerate(movable):
        courses, _programme, _regular, current = key
        members = groups[key]
        stay = next(
            (solution.get((g, w), 0) for w, (week, _gap) in enumerate(allowed) if week == current),
            0,
        )
        queue = iter(members[stay:])
        for w, (week, _gap) in enumerate(allowed):
            if week == current:
                continue
            for _ in range(solution.get((g, w), 0)):
                moves.append((next(queue), courses, week))
    return moves


def _copy_seat(seat: ssa._Seat) -> ssa._Seat:
    copy = ssa._Seat()
    copy.by_day = {day: list(chain) for day, chain in seat.by_day.items()}
    copy.gap_by_day = dict(seat.gap_by_day)
    copy.total = seat.total
    return copy


def _apply_moves(
    board: _Board,
    seats: dict[str, ssa._Seat],
    moves: list[tuple[str, tuple[str, ...], Week]],
    gap_before: dict[str, int],
    out: dict,
    reserve_shift: dict[str, int] | None = None,
) -> None:
    states = board.states
    sections_by_id = board.sections_by_id
    # Undo log: the ORIGINAL containers, so a revert restores the exact objects.
    saved_states: dict[str, tuple] = {}
    saved_sections: dict[str, tuple[int, set[str]]] = {}

    def revert() -> None:
        for sid, (assigned, ids, occupied, gap, seat) in saved_states.items():
            state = states[sid]
            state.assigned_sections = assigned
            state.section_ids = ids
            state.occupied_mask_by_day = occupied
            state.total_gap_minutes = gap
            seats[sid] = seat
        for section_id, (enrolled, ids) in saved_sections.items():
            section = sections_by_id[section_id]
            section.current_enrollment = enrolled
            section.enrolled_student_ids = ids

    try:
        before: dict[str, tuple] = {}
        courses_touched: set[str] = set()
        for sid, courses, _week in moves:
            state = states[sid]
            before[sid] = (
                set(state.assigned_sections),
                dict(state.unresolved_courses),
                board.clash_pairs(state.section_ids),
                board.grouping_cost(
                    board.programme[sid],
                    courses,
                    tuple(state.assigned_sections[c] for c in courses),
                ),
            )
            saved_states[sid] = (
                state.assigned_sections,
                state.section_ids,
                state.occupied_mask_by_day,
                state.total_gap_minutes,
                seats[sid],
            )
            state.assigned_sections = dict(state.assigned_sections)
            state.section_ids = set(state.section_ids)
            state.occupied_mask_by_day = dict(state.occupied_mask_by_day)
            seats[sid] = _copy_seat(seats[sid])
            courses_touched.update(courses)
        for course in sorted(courses_touched):
            for section, _info in board.pairs_by_course[course]:
                saved_sections[section.section_id] = (
                    section.current_enrollment,
                    section.enrolled_student_ids,
                )
                section.enrolled_student_ids = set(section.enrolled_student_ids)

        for sid, courses, week in moves:
            state = states[sid]
            seat = seats[sid]
            changed = [
                (course, section_id)
                for course, section_id in zip(courses, week, strict=True)
                if state.assigned_sections[course] != section_id
            ]
            for course, _section_id in changed:
                ssa._remove(
                    state, seat, sections_by_id[state.assigned_sections[course]], board.infos
                )
            for _course, section_id in changed:
                ssa._apply(state, seat, sections_by_id[section_id], board.infos.seated(section_id))
            # Keep the student's courses in their seated order (``_apply`` appends).
            original = saved_states[sid][0]
            state.assigned_sections = {c: state.assigned_sections[c] for c in original}
        failures = _guard(board, moves, before, gap_before, saved_sections)
    except Exception:
        revert()
        raise
    if failures:
        # A safety net only: the model already keeps every rule.
        logger.error("regular-first re-seating reverted: %s", "; ".join(failures[:5]))
        revert()
        out["outcome"] = "reverted"
        return

    if reserve_shift is not None:
        # Re-sectioning within a course is not capacity pressure: hand the change
        # in each section's reserve use to the readers that subtract it.
        for section_id, (enrolled, _ids) in saved_sections.items():
            section = sections_by_id[section_id]
            change = section.reserve_used() - max(0, enrolled - section.regular_limit())
            if change:
                shift = reserve_shift.get(section_id, 0) + change
                if shift:
                    reserve_shift[section_id] = shift
                else:
                    reserve_shift.pop(section_id, None)

    moved = {sid for sid, _courses, _week in moves}
    out["students_moved"] = len(moved)
    out["outcome"] = "moved"
    out["regular_gap_minutes_after"] = sum(
        states[sid].total_gap_minutes for sid in gap_before if board.regular[sid]
    )
    out["other_gap_minutes_after"] = sum(
        states[sid].total_gap_minutes for sid in gap_before if not board.regular[sid]
    )
    out["other_students_worse"] = sum(
        1
        for sid in moved
        if not board.regular[sid] and states[sid].total_gap_minutes > gap_before[sid]
    )


def _guard(
    board: _Board,
    moves: list[tuple[str, tuple[str, ...], Week]],
    before: dict[str, tuple],
    gap_before: dict[str, int],
    saved_sections: dict[str, tuple[int, set[str]]],
) -> list[str]:
    """Every rule of the module docstring, re-checked on the moved board."""
    failures = []
    states = board.states
    for sid, courses, _week in moves:
        state = states[sid]
        courses_before, unresolved_before, pairs_before, cost_before = before[sid]
        if set(state.assigned_sections) != courses_before:
            failures.append(f"student {sid} changed courses")
        if dict(state.unresolved_courses) != unresolved_before:
            failures.append(f"student {sid} changed unresolved courses")
        if board.clash_pairs(state.section_ids) > pairs_before:
            failures.append(f"student {sid} gained a clash")
        if board.regular[sid] and state.total_gap_minutes > gap_before[sid]:
            failures.append(f"regular student {sid} waits longer")
        week = tuple(state.assigned_sections[c] for c in courses)
        if board.grouping_cost(board.programme[sid], courses, week) > cost_before:
            failures.append(f"student {sid} grouping cost rose")
    by_course: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for section_id, (enrolled, _ids) in saved_sections.items():
        section = board.sections_by_id[section_id]
        if section.current_enrollment > max(enrolled, section.regular_limit()):
            failures.append(f"section {section_id} took more seats than it may")
        if len(section.enrolled_student_ids) != len(saved_sections[section_id][1]) + (
            section.current_enrollment - enrolled
        ):
            failures.append(f"section {section_id} lost count of its students")
        by_course[section.course_code][0] += enrolled
        by_course[section.course_code][1] += section.current_enrollment
    for course, (enrolled, now) in by_course.items():
        if enrolled != now:
            failures.append(f"{course} enrolment changed")
    return failures
