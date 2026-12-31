"""The student groups of a timetable, counted the department's way (owner, 2026-12-22).

The department plans each level as groups ("AI Level 9-1", "AI Level 9-2"): a
group is one week, with one section of every course of the level. The groups are
NOT the seated students. They show what the level's REGULAR students
(``timetable_regular_students``) need from the sections:

* **How many groups.** The regular students divided by the smallest section
  limit of the level's courses, rounded up: 85 students and a course of 20 a
  section make 5 groups (:func:`group_counts`). Programmes that share a course
  are counted on it together, as the hand-made sheets do: 57 AI2 and 43 DS2
  students on CS112's 27 seats a section are 4 groups, two each. This gives the
  20 groups of the registrar's 1448 Term 2 list, level by level.
* **What a group holds.** One section of every plan course of the level that its
  regular students take; a course not placed yet is named and still counts.
  Electives stand for each other: when half the level takes DS482 and half DS484,
  half the groups hold each.
* **Which sections go together.** All the groups of the timetable are chosen at
  once (:func:`choose_weeks`), because programmes share sections; by exchanges where
  the timetable is too large for the solver (:func:`_by_exchange`). In order: no
  section gets more students than it holds; no group has two classes at one
  time; a section marked mainly for a programme goes to that programme's groups;
  every section is used if it can be; and the weeks have the least waiting and
  the fewest days. A larger course has fewer sections, so several groups share
  one.

Read only, and never an input to seating or to an optimiser: the groups say what
the timetable offers a regular student, not who sits where.
"""

from __future__ import annotations

import logging
import math
import random
import threading
from collections import Counter, OrderedDict, defaultdict
from collections.abc import Container, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import combinations, product

from core.services.instructor_availability import day_index, to_minutes
from core.services.natural_order import natural_key
from core.services.section_programme_preference import normalise_programme

logger = logging.getLogger(__name__)

#: A section may run this share over its limit, and so may a level's groups on a
#: course it shares: 57 of 100 students in two groups are 28 and 29 on a limit of
#: 27, which the department accepts rather than open a third group for three.
SPREAD = 0.10
#: Weeks listed per level. The largest level in a timetable of one department has under
#: 500, in one of eight programmes 5,000 to 37,000. With 10,000, some of those lost the
#: very section that has no clash.
MAX_WEEKS = 20_000
#: CP-SAT deterministic work per stage (about seconds of one core), and a
#: wall-clock ceiling per stage. On 17 live timetables every stage was proven
#: best in under half a second.
STAGE_WORK = 2.0
STAGE_SECONDS = 5.0
#: A timetable with more weeks than this is not given to the solver. In 82 parts of real
#: timetables with 300 to 17,000 weeks it proved 32 of 39 answers below this and none of
#: 43 above. There it took 3 to 13 seconds, and 18 times it found nothing; the exchanges
#: took one or two, and were as good or better in 42. The live timetables of one
#: department have at most 2,100 weeks.
SOLVER_WEEKS = 3_000
#: How many exchanges are tried then, in one to four seconds. Most of the clashes and
#: full sections are settled in the first thousand; five times as many changed little.
EXCHANGES = 2_000
#: An exchange that only saves waiting saves at least this many minutes (a day counts as
#: one). With smaller gains one moved class changed the weeks of more groups.
WORTH = 60
#: Students are counted in tenths, so a group of 28.5 stays whole in the model.
TENTHS = 10
#: Plans kept in memory. Choosing the weeks is nearly all the work (up to four
#: seconds on the largest timetable), and the workspace asks again after every
#: edit, most of which change neither a time nor a student (:func:`_kept_plan`).
KEPT_PLANS = 32

LevelKey = tuple[str, int]
Meeting = tuple[int, int, int, bool]  # day, start minute, end minute, on campus


@dataclass(frozen=True)
class GroupSection:
    """One section, as the groups read it.

    A course with no placed section has one with a negative id and no meetings:
    its groups count on it all the same, and say that it is not placed.
    """

    id: int
    course_key: str
    label: str
    limit: int
    mark: str = ""  # the programme it is mainly for, when marks are on
    meetings: tuple[Meeting, ...] = ()


@dataclass(frozen=True)
class LevelDemand:
    """What one programme's regular students of one plan term take.

    ``courses`` and ``electives`` map a course key to how many of them take it,
    whether the timetable has placed it yet or not.
    """

    program: str
    term: int
    regular: int
    courses: Mapping[str, int]
    electives: Mapping[str, int] = field(default_factory=dict)

    @property
    def key(self) -> LevelKey:
        return (self.program, self.term)


@dataclass(frozen=True)
class GroupCourse:
    course_key: str
    section_id: int | None  # None: the course has no placed section yet
    students: int  # the regular students planned for it from this group


@dataclass(frozen=True)
class GroupClash:
    """Two sections of one group meeting at the same time."""

    first: int
    second: int
    day: int
    start: int
    end: int


@dataclass(frozen=True)
class StudentGroup:
    number: int
    students: int
    courses: tuple[GroupCourse, ...]
    clashes: tuple[GroupClash, ...] = ()

    @property
    def section_ids(self) -> frozenset[int]:
        return frozenset(c.section_id for c in self.courses if c.section_id is not None)


@dataclass(frozen=True)
class LevelGroups:
    """One level's groups, and the course whose limit sets how many there are
    ("" when it is the level's electives together).

    ``counted_with`` are the other levels with that course in their plan term:
    the groups of all of them are counted on it together.
    """

    program: str
    term: int
    regular: int
    limit_course: str
    limit: int
    groups: tuple[StudentGroup, ...]
    counted_with: tuple[LevelKey, ...] = ()


@dataclass(frozen=True)
class GroupPlan:
    """Every level's groups, by ``(programme, term)``, the programme upper-case.

    ``known`` is false when the timetable stores no student demand: how many
    groups there should be cannot be told. ``settled`` is false when a goal ran
    out of time before it was proven best: asked again, it may answer better.
    """

    levels: Mapping[LevelKey, LevelGroups]
    known: bool = True
    settled: bool = True

    def programme(self, program: str) -> dict[int, LevelGroups]:
        """One programme's levels, by plan term."""
        name = normalise_programme(program)
        return {level.term: level for level in self.levels.values() if level.program == name}

    def sharers(self, section_id: int) -> list[tuple[str, int, int]]:
        """The ``(programme, term, group number)`` of every group using a section."""
        return [
            (level.program, level.term, group.number)
            for level in self.levels.values()
            for group in level.groups
            if section_id in group.section_ids
        ]


# ── how many groups ──────────────────────────────────────────────────────────


def usual_limit(sections: Iterable[GroupSection]) -> int:
    """A course's section limit: the one most of its sections have, the smaller
    on a tie (one section capped for a small room does not make the course small)."""
    counts = Counter(section.limit for section in sections if section.limit > 0)
    return min(counts, key=lambda limit: (-counts[limit], limit)) if counts else 0


def electives_per_group(level: LevelDemand) -> int:
    """How many electives a regular student of the level takes, to the nearest one."""
    if level.regular <= 0:
        return 0
    return min(
        len(level.electives), math.floor(sum(level.electives.values()) / level.regular + 0.5)
    )


def _round_up(value: float) -> int:
    return math.ceil(value - 1e-9)


def _own_need(
    level: LevelDemand, limits: Mapping[str, int], shared: Container[str]
) -> tuple[int, str]:
    """The groups a level needs by itself, and the course that needs them ("" for
    its electives together). On a ``shared`` course its groups may run ``SPREAD``
    over the limit, as :func:`group_counts` counts that course again."""
    needs = []  # (-groups, plan course before electives, -how full, course)
    for course, students in level.courses.items():
        ask = students / limits[course]
        groups = _round_up(ask / (1 + SPREAD) if course in shared else ask)
        needs.append((-groups, 0, -ask, course))
    picks = electives_per_group(level)
    if picks:
        asks = {course: students / limits[course] for course, students in level.electives.items()}
        needs += [(-_round_up(ask), 1, -ask, course) for course, ask in asks.items()]
        # Each elective needs its own groups, and a group holds only ``picks`` of
        # them, so together they need the sum of their groups over ``picks``.
        together = sum(asks.values()) / picks
        needs.append((-_round_up(together), 2, -together, ""))
    most = min(needs)
    return -most[0], most[3]


def group_counts(
    levels: Sequence[LevelDemand], limits: Mapping[str, int]
) -> dict[LevelKey, tuple[int, str]]:
    """How many groups each level has, and the course that sets the number.

    A course needs as many groups as sections: the regular students who take it
    over its section limit, rounded up. One that several levels have in their plan
    term is counted on all their students together: while it has fewer groups than
    it needs, the level whose groups are fullest there gets one more.
    """
    takers: dict[str, list[LevelDemand]] = defaultdict(list)
    for level in levels:
        for course in level.courses:
            takers[course].append(level)
    shared = {
        course: sum(level.courses[course] for level in sharing) / limits[course]
        for course, sharing in takers.items()
        if len(sharing) > 1
    }
    counts = {level.key: _own_need(level, limits, shared) for level in levels}
    for course in sorted(shared, key=lambda course: (-shared[course], course)):
        sharing = takers[course]
        while sum(counts[level.key][0] for level in sharing) < _round_up(shared[course]):
            fullest = min(
                sharing,
                key=lambda level: (-level.courses[course] / counts[level.key][0], level.key),
            )
            counts[fullest.key] = (counts[fullest.key][0] + 1, course)
    return counts


def _shares(total: int, parts: int) -> list[int]:
    """``total`` students over ``parts`` groups, the first ones taking the rest."""
    return [total // parts + (1 if part < total % parts else 0) for part in range(parts)]


def elective_shares(level: LevelDemand, groups: int) -> dict[str, int]:
    """How many of the level's groups hold each elective, by how many take it."""
    picks = electives_per_group(level) * groups
    total = sum(level.electives.values())
    if not picks or not total:
        return {}
    asked = {course: picks * n / total for course, n in level.electives.items()}
    held = {course: min(groups, math.floor(ask)) for course, ask in asked.items()}
    order = sorted(asked, key=lambda course: (held[course] - asked[course], course))
    while sum(held.values()) < picks:
        free = [course for course in order if held[course] < groups]
        if not free:
            break
        for course in free[: picks - sum(held.values())]:
            held[course] += 1
    return {course: n for course, n in held.items() if n}


# ── which sections go together ───────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class _Week:
    sections: tuple[int, ...]
    courses: frozenset[str]
    foreign: int  # sections marked mainly for another programme
    clash_pairs: int
    clash_minutes: int
    waiting: int
    days: int


def _overlap(first: GroupSection, second: GroupSection) -> int:
    """The minutes two sections meet at the same time in a week."""
    return sum(
        max(0, min(a_end, b_end) - max(a_start, b_start))
        for a_day, a_start, a_end, _a in first.meetings
        for b_day, b_start, b_end, _b in second.meetings
        if a_day == b_day
    )


def _waiting(sections: Sequence[GroupSection]) -> tuple[int, int]:
    """``(minutes between classes, days)`` of a week on campus."""
    by_day: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for section in sections:
        for day, start, end, campus in section.meetings:
            if campus:
                by_day[day].append((start, end))
    waiting = 0
    for chain in by_day.values():
        chain.sort()
        free_from = chain[0][1]
        for start, end in chain[1:]:
            waiting += max(0, start - free_from)
            free_from = max(free_from, end)
    return waiting, len(by_day)


def _level_weeks(
    level: LevelDemand,
    held: Mapping[str, int],
    by_course: Mapping[str, Sequence[GroupSection]],
) -> list[_Week]:
    """Every week a group of the level could have: one section per course.

    Past ``MAX_WEEKS`` a level keeps the sections of each course that clash
    least with the rest of the level, so the list stays short enough to solve.
    """
    choices = [
        tuple(level.courses) + chosen
        for chosen in combinations(sorted(held), electives_per_group(level) if held else 0)
    ]
    options = {course: list(by_course[course]) for course in {c for row in choices for c in row}}
    overlap: dict[tuple[int, int], int] = {}
    everything = [section for sections in options.values() for section in sections]
    for first, second in combinations(everything, 2):
        if first.course_key != second.course_key:
            minutes = _overlap(first, second)
            if minutes:
                overlap[first.id, second.id] = overlap[second.id, first.id] = minutes

    def size() -> int:
        return sum(math.prod(len(options[course]) for course in row) for row in choices)

    while size() > MAX_WEEKS:
        longest = max(options, key=lambda course: (len(options[course]), course))
        if len(options[longest]) == 1:
            break  # one section of every course is left: nothing more to drop
        worst = max(
            options[longest],
            key=lambda section: (
                sum(1 for other in everything if (section.id, other.id) in overlap),
                natural_key(section.label),
            ),
        )
        options[longest].remove(worst)

    weeks = []
    for row in choices:
        courses = frozenset(row)
        for sections in product(*(options[course] for course in row)):
            clashes = [
                minutes
                for a, b in combinations(sections, 2)
                if (minutes := overlap.get((a.id, b.id), 0))
            ]
            waiting, days = _waiting(sections)
            weeks.append(
                _Week(
                    sections=tuple(section.id for section in sections),
                    courses=courses,
                    foreign=sum(1 for s in sections if s.mark and s.mark != level.program),
                    clash_pairs=len(clashes),
                    clash_minutes=sum(clashes),
                    waiting=waiting,
                    days=days,
                )
            )
    return weeks


def _tenths(level: LevelDemand, groups: int, held: Mapping[str, int]) -> dict[str, int]:
    """How many students, in tenths, one group brings to each course."""
    return {
        **{c: math.ceil(TENTHS * n / groups) for c, n in level.courses.items()},
        **{c: math.ceil(TENTHS * level.electives[c] / n) for c, n in held.items()},
    }


def _room(section: GroupSection) -> int:
    """The tenths of a student a section takes, with the share over its limit."""
    return math.floor(TENTHS * section.limit * (1 + SPREAD) + 1e-9)


class _Choice:
    """The weeks chosen so far, and the best week for one more group beside them.

    A section is its column in the arrays, a level its place in ``levels``, a week its
    place in the level's list. Students are counted in tenths.
    """

    def __init__(
        self,
        levels: Sequence[LevelDemand],
        counts: Mapping[LevelKey, int],
        by_course: Mapping[str, Sequence[GroupSection]],
        weeks: Mapping[LevelKey, Sequence[_Week]],
    ) -> None:
        import numpy as np

        self.np = np
        sections = [section for options in by_course.values() for section in options]
        column = {section.id: n for n, section in enumerate(sections)}
        self.room = np.array([_room(section) for section in sections], dtype=np.int64)
        self.load = np.zeros_like(self.room)
        self.groups_in = np.zeros_like(self.room)
        self.sums = np.zeros(3, dtype=np.int64)  # clash, foreign, waiting of the chosen weeks
        #: Per level: the students one group brings to each section of its courses,
        self.brings = np.zeros((len(levels), len(sections)), dtype=np.int64)
        #: its weeks as sections, what each costs, and which of them hold each elective,
        self.sections: list[np.ndarray] = []
        self.costs: list[np.ndarray] = []
        self.holding: list[dict[str, np.ndarray]] = []
        #: the groups still to choose, and how many of them hold each elective.
        self.groups_left = [counts[level.key] for level in levels]
        self.electives_left = [
            Counter(elective_shares(level, counts[level.key])) for level in levels
        ]
        for n, level in enumerate(levels):
            held = self.electives_left[n]
            for course, tenths in _tenths(level, counts[level.key], held).items():
                self.brings[n, [column[section.id] for section in by_course[course]]] = tenths
            listed = weeks[level.key]
            columns = [[column[i] for i in week.sections] for week in listed]
            costs = [
                (w.clash_pairs * 10_000 + w.clash_minutes, w.foreign, w.waiting + w.days)
                for w in listed
            ]
            self.sections.append(np.array(columns, dtype=np.int64))
            self.costs.append(np.array(costs, dtype=np.int64))
            self.holding.append(
                {course: np.array([course in week.courses for week in listed]) for course in held}
            )

    def best(self, level: int, draw: random.Random | None = None) -> int:
        """The level's best week for the goals of the module docstring, in their order;
        with ``draw`` any of the weeks that are best for the first two.

        Every elective gets exactly its groups: one that needs all the groups left is in
        this one, and one that has its groups already is not.
        """
        np = self.np
        allowed = np.ones(len(self.sections[level]), dtype=bool)
        for course, holding in self.holding[level].items():
            if self.electives_left[level][course] == self.groups_left[level]:
                allowed &= holding
            elif not self.electives_left[level][course]:
                allowed &= ~holding
        weeks = np.flatnonzero(allowed)
        filled = self.load + self.brings[level]
        over = np.maximum(filled - self.room, 0) - np.maximum(self.load - self.room, 0)
        empty = self.groups_in == 0
        clash, foreign, waiting = self.costs[level].T
        goals = (
            lambda some: over[self.sections[level][some]].sum(axis=1),
            lambda some: clash[some],
            lambda some: foreign[some],
            lambda some: -empty[self.sections[level][some]].sum(axis=1),
            lambda some: waiting[some],
        )
        for goal in goals[:2] if draw else goals:
            cost = goal(weeks)
            weeks = weeks[cost == cost.min()]
        return int(draw.choice(weeks) if draw else weeks[0])

    def put(self, level: int, week: int, sign: int = 1) -> None:
        """One more group of the level takes the week; with ``sign`` -1 one gives it back."""
        columns = self.sections[level][week]
        self.load[columns] += sign * self.brings[level, columns]
        self.groups_in[columns] += sign
        self.sums += sign * self.costs[level][week]
        self.groups_left[level] -= sign
        for course, holding in self.holding[level].items():
            if holding[week]:
                self.electives_left[level][course] -= sign

    def total(self) -> tuple[int, ...]:
        """What the chosen weeks cost, goal by goal."""
        clash, foreign, waiting = self.sums.tolist()
        over = int(self.np.maximum(self.load - self.room, 0).sum())
        return over, clash, foreign, int((self.groups_in == 0).sum()), waiting

    def takers(self, level: int, week: int) -> set[int]:
        """The levels that take a course of the week."""
        bring = self.brings[:, self.sections[level][week]]
        return set(self.np.flatnonzero(bring.sum(axis=1)).tolist())

    def in_trouble(self, groups: Sequence[tuple[int, int]]) -> set[int]:
        """The groups with a clash in their week, or with a section that is too full."""
        full = self.load > self.room
        return {
            n
            for n, (level, week) in enumerate(groups)
            if self.costs[level][week, 0] or full[self.sections[level][week]].any()
        }


def _by_exchange(
    levels: Sequence[LevelDemand],
    counts: Mapping[LevelKey, int],
    by_course: Mapping[str, Sequence[GroupSection]],
    weeks: Mapping[LevelKey, Sequence[_Week]],
) -> dict[tuple[LevelKey, int], int]:
    """The weeks of a timetable too large for the solver (eight programmes at once:
    30 levels, 39,000 weeks).

    First one group after another takes its best week around the students of the groups
    before it, the level with the fewest weeks first. Then, ``EXCHANGES`` times, a few
    groups give their weeks back and take the best ones again, one after another; unless
    the whole gets better each keeps the week it had. Mostly they are a group with a clash
    or a section that is too full, and some that take one of its courses.

    There is no clock and the draws are fixed: the same timetable gives the same groups.
    Every exchange draws for itself, in one order of all the groups, so that after the
    user moves a class most exchanges, and most groups, are the ones of before.
    """
    choice = _Choice(levels, counts, by_course, weeks)
    groups: list[tuple[int, int]] = []

    def take(level: int, draw: random.Random | None = None) -> tuple[int, int]:
        week = choice.best(level, draw)
        choice.put(level, week)
        return level, week

    for level in sorted(
        range(len(levels)), key=lambda n: (len(weeks[levels[n].key]), levels[n].key)
    ):
        groups += [take(level) for _ in range(counts[levels[level].key])]

    reached = choice.total()
    for exchange in range(EXCHANGES):
        draw = random.Random(exchange)  # nosec B311 - which groups to try, not security
        order = draw.sample(range(len(groups)), len(groups))
        few = draw.randint(1, 5)
        troubled = choice.in_trouble(groups)
        if troubled and draw.random() < 0.7:
            first = next(n for n in order if n in troubled)
            near = choice.takers(*groups[first])
            some = [first, *[n for n in order if groups[n][0] in near and n != first][:few]]
        else:
            some = order[: few + 1]
        before = [groups[n] for n in some]
        for group in before:
            choice.put(*group, sign=-1)
        for n in draw.sample(some, len(some)):
            groups[n] = take(groups[n][0], draw if draw.random() < 0.15 else None)
        now = choice.total()
        if (*now[:-1], now[-1] + WORTH) <= reached:
            reached = now
            continue
        for n in some:
            choice.put(*groups[n], sign=-1)
        for n, group in zip(some, before, strict=True):
            choice.put(*group)
            groups[n] = group
    return Counter((levels[level].key, week) for level, week in groups)


def choose_weeks(
    levels: Sequence[LevelDemand],
    counts: Mapping[LevelKey, int],
    by_course: Mapping[str, Sequence[GroupSection]],
) -> tuple[dict[LevelKey, list[tuple[int, ...]]], bool]:
    """Each level's groups as section ids, all levels chosen together, and
    whether asking again would give the same (``GroupPlan.settled``)."""
    weeks = {
        level.key: _level_weeks(level, elective_shares(level, counts[level.key]), by_course)
        for level in levels
    }
    if sum(map(len, weeks.values())) > SOLVER_WEEKS:
        chosen, settled = _by_exchange(levels, counts, by_course, weeks), True
    else:
        chosen, settled = _by_solver(levels, counts, by_course, weeks)
    return {
        level.key: [
            week.sections
            for index, week in enumerate(weeks[level.key])
            for _ in range(chosen.get((level.key, index), 0))
        ]
        for level in levels
    }, settled


def _by_solver(
    levels: Sequence[LevelDemand],
    counts: Mapping[LevelKey, int],
    by_course: Mapping[str, Sequence[GroupSection]],
    weeks: Mapping[LevelKey, Sequence[_Week]],
) -> tuple[dict[tuple[LevelKey, int], int], bool]:
    """How many groups take each week, and whether every goal was proven best.

    Exact (CP-SAT over the weeks of :func:`_level_weeks`): groups of one level
    are interchangeable, so the model counts how many take each week. The goals
    of the module docstring are solved one after another, each kept while the
    next is solved. One worker, a fixed seed and a deterministic budget: the same
    timetable gives the same groups. A stage its budget stops keeps the best
    weeks found; when there are none at all, :func:`_by_exchange` chooses them.
    """
    from ortools.sat.python import cp_model

    if not levels:
        return {}, True
    model = cp_model.CpModel()
    taken: dict[tuple[LevelKey, int], cp_model.IntVar] = {}
    load: dict[int, list] = defaultdict(list)
    uses: dict[int, list] = defaultdict(list)
    foreign, clashing, waiting = [], [], []
    for level in levels:
        groups = counts[level.key]
        held = elective_shares(level, groups)
        size = _tenths(level, groups, held)
        row = []
        holders: dict[str, list] = defaultdict(list)
        for index, week in enumerate(weeks[level.key]):
            var = model.NewIntVar(0, groups, f"{level.program}{level.term}w{index}")
            taken[level.key, index] = var
            row.append(var)
            for course in week.courses & held.keys():
                holders[course].append(var)
            for section_id in week.sections:
                uses[section_id].append(var)
            if week.foreign:
                foreign.append(week.foreign * var)
            if week.clash_pairs:
                clashing.append((week.clash_pairs * 10_000 + week.clash_minutes) * var)
            waiting.append((week.waiting + week.days) * var)
        model.Add(sum(row) == groups)
        for course, n in held.items():
            model.Add(sum(holders[course]) == n)
        section_course = {s.id: s.course_key for c in size for s in by_course[c]}
        for index, week in enumerate(weeks[level.key]):
            for section_id in week.sections:
                load[section_id].append(size[section_course[section_id]] * taken[level.key, index])

    room_of = {s.id: _room(s) for sections in by_course.values() for s in sections}
    most = sum(TENTHS * level.regular * 2 for level in levels) + 1
    over, unused = [], []
    for section_id in sorted(load):
        extra = model.NewIntVar(0, most, f"over{section_id}")
        model.Add(sum(load[section_id]) <= room_of[section_id] + extra)
        over.append(extra)
        empty = model.NewBoolVar(f"unused{section_id}")
        model.Add(sum(uses[section_id]) + empty >= 1)
        unused.append(empty)

    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = 1
    solver.parameters.random_seed = 0
    solver.parameters.max_deterministic_time = STAGE_WORK
    solver.parameters.max_time_in_seconds = STAGE_SECONDS

    chosen: dict[tuple[LevelKey, int], int] = {}
    proven = True
    variables = [*taken.values(), *over, *unused]
    for goal in (over, clashing, foreign, unused, waiting):
        if not goal:
            continue
        objective = sum(goal)
        model.Minimize(objective)
        status = solver.Solve(model)
        proven = proven and status == cp_model.OPTIMAL
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            break
        chosen = {index: int(solver.Value(var)) for index, var in taken.items()}
        model.Add(objective <= int(round(solver.ObjectiveValue())))
        model.ClearHints()
        for var in variables:
            model.AddHint(var, solver.Value(var))
    if not chosen:
        return _by_exchange(levels, counts, by_course, weeks), False
    return chosen, proven


# ── the plan ─────────────────────────────────────────────────────────────────


def _clashes(sections: Sequence[GroupSection]) -> tuple[GroupClash, ...]:
    found = [
        GroupClash(a.id, b.id, a_day, max(a_start, b_start), min(a_end, b_end))
        for a, b in combinations(sections, 2)
        for a_day, a_start, a_end, _a in a.meetings
        for b_day, b_start, b_end, _b in b.meetings
        if a_day == b_day and max(a_start, b_start) < min(a_end, b_end)
    ]
    return tuple(sorted(found, key=lambda clash: (clash.day, clash.start, clash.first)))


def plan_groups(levels: Sequence[LevelDemand], sections: Iterable[GroupSection]) -> GroupPlan:
    """Every level's groups (pure: demand and sections in, groups out)."""
    by_course: dict[str, list[GroupSection]] = defaultdict(list)
    by_id: dict[int, GroupSection] = {}
    for section in sorted(sections, key=lambda s: (s.course_key, natural_key(s.label), s.id)):
        by_course[section.course_key].append(section)
        by_id[section.id] = section
    limits = {course: usual_limit(options) for course, options in by_course.items()}
    # A level with no plan course and no usual elective has no week.
    levels = sorted(
        (
            level
            for level in levels
            if level.regular > 0 and (level.courses or electives_per_group(level))
        ),
        key=lambda level: level.key,
    )
    counts = group_counts(levels, limits)
    weeks, settled = choose_weeks(
        levels, {key: groups for key, (groups, _by) in counts.items()}, by_course
    )

    plan: dict[LevelKey, LevelGroups] = {}
    for level in levels:
        _groups, limit_course = counts[level.key]
        # Group 1 has the first section of the course that sets the count.
        lead = [limit_course, *sorted(c for c in level.courses if c != limit_course)]

        def order(week: tuple[int, ...], lead: list[str] = lead) -> list:
            labels = {by_id[s].course_key: natural_key(by_id[s].label) for s in week}
            # A week without the course (an elective other groups hold) is last.
            return [labels.get(course, ((2,),)) for course in lead] + sorted(week)

        chosen = sorted(weeks[level.key], key=order)
        holders: dict[str, int] = Counter(by_id[s].course_key for week in chosen for s in week)
        shares = {
            course: _shares(level.courses.get(course) or level.electives.get(course, 0), n)
            for course, n in holders.items()
        }
        students = _shares(level.regular, len(chosen)) if chosen else []
        groups = []
        for number, week in enumerate(chosen, start=1):
            courses = tuple(
                # An elective may have more takers than its groups have students.
                GroupCourse(
                    by_id[s].course_key,
                    s if s > 0 else None,
                    min(students[number - 1], shares[by_id[s].course_key].pop(0)),
                )
                for s in sorted(week, key=lambda s: by_id[s].course_key)
            )
            groups.append(
                StudentGroup(
                    number, students[number - 1], courses, _clashes([by_id[s] for s in week])
                )
            )
        plan[level.key] = LevelGroups(
            level.program,
            level.term,
            level.regular,
            limit_course,
            limits.get(limit_course, 0),
            tuple(groups),
            counted_with=tuple(
                other.key
                for other in levels
                if other.key != level.key
                and limit_course in level.courses
                and limit_course in other.courses
            ),
        )
    return GroupPlan(plan, settled=settled)


_kept: OrderedDict[tuple, GroupPlan] = OrderedDict()
_kept_lock = threading.Lock()


def _kept_plan(levels: Sequence[LevelDemand], sections: Sequence[GroupSection]) -> GroupPlan:
    """:func:`plan_groups`, remembered by everything it reads: the same students
    and sections are the same groups. A plan the clock cut is not kept."""
    key = (
        tuple(
            (
                level.key,
                level.regular,
                tuple(sorted(level.courses.items())),
                tuple(sorted(level.electives.items())),
            )
            for level in sorted(levels, key=lambda level: level.key)
        ),
        frozenset(sections),
    )
    with _kept_lock:
        if key in _kept:
            _kept.move_to_end(key)
            return _kept[key]
    plan = plan_groups(levels, sections)
    if plan.settled:
        with _kept_lock:
            _kept[key] = plan
            while len(_kept) > KEPT_PLANS:
                _kept.popitem(last=False)
    return plan


# ── one scenario's groups ────────────────────────────────────────────────────


def _placed_sections(scenario_id: int) -> list[GroupSection]:
    """Every section of the scenario with a time, its limit and its mark."""
    from core.models import SectionPlacement
    from core.services.timetable_flags import is_section_programme_preference_enabled
    from core.services.timetable_online import OnlineCourseLookup
    from core.services.timetable_programme_view import _term_section_course_key
    from core.services.timetable_section_capacity import (
        DEFAULT_COURSE_MAX,
        capacity_overrides,
        course_max_students,
        section_capacity_key,
    )

    own_limits = capacity_overrides(scenario_id)
    course_limits = course_max_students(scenario_id)
    marks_on = is_section_programme_preference_enabled()
    online = OnlineCourseLookup()
    sections: dict[int, object] = {}
    meetings: dict[int, set[Meeting]] = defaultdict(set)
    placements = SectionPlacement.objects.filter(board__scenario_id=scenario_id).select_related(
        "term_section", "board"
    )
    for placement in placements:
        section = placement.term_section
        day = day_index(placement.day)
        start, end = to_minutes(placement.start_time), to_minutes(placement.end_time)
        if section is None or day is None or start is None or end is None or end <= start:
            continue
        sections[section.id] = section
        campus = not online.is_online_course_for_board(placement.board, section.course_code)
        meetings[section.id].add((day, start, end, campus))
    out = []
    for section_id, section in sections.items():
        key = section_capacity_key(section)
        out.append(
            GroupSection(
                id=section_id,
                course_key=_term_section_course_key(section),
                label=section.section or "",
                limit=own_limits.get(key) or course_limits.get(key[0]) or DEFAULT_COURSE_MAX,
                mark=normalise_programme(section.preferred_programme) if marks_on else "",
                meetings=tuple(sorted(meetings[section_id])),
            )
        )
    return out


def scenario_groups(scenario) -> GroupPlan:
    """The groups of a scenario's timetable, from its stored student demand.

    ``known`` is false when it stores none (a timetable typed in by hand).
    """
    from core.models import Student
    from core.services.timetable_demand import load_scenario_course_demands
    from core.services.timetable_programme_view import (
        _course_key_from_values,
        _norm,
        get_scenario_programs,
        programme_context,
        scenario_course_keys,
    )
    from core.services.timetable_regular_students import regular_student_ids
    from core.services.timetable_section_capacity import DEFAULT_COURSE_MAX, course_max_students

    demand = load_scenario_course_demands(scenario.id)
    if not demand:
        return GroupPlan({}, known=False)
    students = {int(row.student_id) for row in demand}
    programs = {
        int(student_id): program or ""
        for student_id, program in Student.objects.filter(student_id__in=students).values_list(
            "student_id", "program"
        )
    }
    regular = regular_student_ids(scenario.id, demand, programs)
    own_term: dict[int, int] = {}
    takes: dict[int, set[str]] = defaultdict(set)
    for row in demand:
        student_id = int(row.student_id)
        if student_id not in regular:
            continue
        takes[student_id].add(
            _norm(row.course_key) or _course_key_from_values(row.course_code, row.course_name)
        )
        if row.primary_term is not None:
            own_term.setdefault(student_id, int(row.primary_term))
    members: dict[LevelKey, list[int]] = defaultdict(list)
    for student_id in sorted(regular):
        members[normalise_programme(programs[student_id]), own_term[student_id]].append(student_id)

    course_keys = scenario_course_keys(scenario)
    levels = []
    seen: set[str] = set()
    for spelling in get_scenario_programs(scenario):
        program = normalise_programme(spelling)
        if program in seen:
            continue
        seen.add(program)
        plan_terms, elective_terms, _fills = programme_context(spelling, scenario, course_keys)
        # A level with an elective slot may fill it with any of the programme's
        # electives, whichever slot the mapping gave the course (DS484 fills a
        # Term 8 slot, and half of Term 10 takes it); a level without one, none.
        slot_terms = {slot_term for terms in elective_terms.values() for slot_term in terms}
        for (member_program, term), ids in members.items():
            if member_program != program:
                continue
            wanted = Counter(key for student_id in ids for key in takes[student_id] & course_keys)
            levels.append(
                LevelDemand(
                    program=program,
                    term=term,
                    regular=len(ids),
                    courses={
                        key: n
                        for key, n in sorted(wanted.items())
                        if key not in elective_terms and plan_terms.get(key) == term
                    },
                    electives={
                        key: n
                        for key, n in sorted(wanted.items())
                        if key in elective_terms and term in slot_terms
                    },
                )
            )

    sections = _placed_sections(scenario.id)
    needed = {course for level in levels for course in (*level.courses, *level.electives)}
    missing = sorted(needed - {section.course_key for section in sections})
    limits = course_max_students(scenario.id)
    sections += [
        GroupSection(-number, course, "", limits.get(course) or DEFAULT_COURSE_MAX)
        for number, course in enumerate(missing, start=1)
    ]
    return _kept_plan(levels, sections)
