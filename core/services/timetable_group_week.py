"""The week of a timetable, planned group by group.

Owner, 2026-12-30: the regular students of a department are planned together, in groups,
each with one full week; the others come next; each two sections of one teacher stand back
to back, also across departments; everybody has a seat before anybody has a better week.

Given are the sections with their limits and teachers, and the courses each student needs.
The answer is one week for each section. A START looks for it in two stages:

1. **Groups.** Students of one department and programme who need the same courses move as
   one, ``GROUP`` of them at most. So the first big choices, which morning belongs to whom,
   are made for whole groups. The regular students are in it, and the others whose course
   takes a half of the week (intensive English).
2. **Students.** The groups are taken apart. Each student keeps the sections the group had,
   the others join, and everybody may change section alone.

Both stages are simulated annealing: try a small change, keep it when it makes the week
better, keep it now and then when it makes it worse, and that less and less often. The
changes: another week for one section; two weeks back to back for the two sections of one
teacher; two sections of one student change places; a student or a group goes to another
section, or two of them change places.

Everything has ONE price, in minutes of one student's waiting a week (the constants below).
The large ones are the owner's order: seats, a free day for every teacher, one hour for a
section, back to back, less waiting, the own department.

Nobody is seated here. The seats of a start only show it which weeks are good; the site
seats the students by its own rules afterwards, and its own ranking chooses among the
starts and the weeks of the other builders (``timetable_group_week_candidates``).

Pure: no Django, no settings, no queries, one thread. The same problem and the same random
numbers always give the same weeks: it stops on counted tries, never on a clock.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Callable, Hashable, Mapping, Sequence
from dataclasses import dataclass
from operator import mul
from random import Random

DAYS = 5

# ── The prices, in minutes of one student's waiting a week ───────────────

#: A request without a seat: two courses at one time, or a student over a section's limit.
NO_SEAT = 8_000
#: A teacher who comes on all five days, though the hours allow a free one.
NO_FREE_DAY = 8_000
#: A section whose classes are more than one class time apart ("one hour, or one class time
#: before or after"), and each class time between its earliest and its latest class.
FAR_FROM_ITS_HOUR = 4_800
OFF_ITS_HOUR = 480
#: A section of two classes that has them on two days in a row.
NEXT_DAY = 1_000
#: Two sections of one teacher: a class without one of the other section right before or
#: after it, and one that has only the noon break between.
CLASS_APART = 600
CLASS_OVER_NOON = 200
#: A teacher's day at work, and a minute between two classes of a teacher.
TEACHER_DAY = 80
TEACHER_MINUTE = 8
#: A seat in a section of another department.
ELSEWHERE = 15
#: A class that starts late, in a timetable that avoids them (``WeekProblem.late_from``), and
#: a request without a seat there: more than all the classes of one section, four at most, and
#: all that one student can wait in a week, 1,875 minutes. So no section starts early at the
#: price of a seat.
LATE_CLASS = 4_000
NO_SEAT_AVOIDING_LATE = 20_000
#: What may not be: one person in two places, more classes a day than a teacher may have,
#: no room. A price far above all others, so a start may pass through it and hardly ever ends
#: there. Whoever uses the weeks compares them with the one before (``PlannedWeek.forbidden``).
FORBIDDEN = 120_000

# ── The size of the search ───────────────────────────────────────────────
#
# Measured on timetable 82 (181 sections, 1,142 students, 2026-12-30), twelve starts for
# each choice. All students alone from the beginning end at a price half as high again;
# more tries for a start, or a second warming-up, gain less than another start.

#: The most students that move as one in the first stage: half a usual section.
GROUP = 25
#: Tries of a change of week in each stage: for each section that may move, and at most.
TRIES_A_SECTION = 1_800
MOST_TRIES = 300_000
#: So many tries go together before the students' turn comes.
TURN = 20
#: Once in so many tries the search asks whether it has to stop.
ASK_EVERY = 2_000


@dataclass(frozen=True)
class _Stage:
    """How warm a stage starts and ends. A change that costs as much as the warmth is kept
    about once in three times."""

    weeks: tuple[float, float]
    seats: tuple[float, float]
    #: Tries of a student's section for each try of a section's week.
    seat_tries: int


#: A group of 25 waits 25 times as long as one student, so its stage is as much warmer.
GROUPS = _Stage(weeks=(60_000, 2_000), seats=(20_000, 300), seat_tries=6)
STUDENTS = _Stage(weeks=(3_000, 40), seats=(400, 5), seat_tries=14)

# ── The problem ──────────────────────────────────────────────────────────

#: ``(day, start minute, end minute)``.
Class = tuple[int, int, int]
#: The classes of one section, in the order of the days.
Week = tuple[Class, ...]


@dataclass(frozen=True)
class PlanSection:
    """One section. ``weeks`` are the weeks it may have (none: it stays at ``now``)."""

    key: str
    course: str
    limit: int
    now: Week
    weeks: tuple[Week, ...] = ()
    #: The department whose section it is ("": nobody's).
    home: str = ""
    #: Its classes make nobody wait, and nobody comes to the campus for them.
    online: bool = False
    #: The teachers whose days it fills.
    teachers: tuple[Hashable, ...] = ()
    #: The chairs its room must have; 0: it needs none of the shared rooms.
    chairs: int = 0
    #: The class lengths (minutes) it has in a lab, the others in a lecture room.
    lab_lengths: frozenset[int] = frozenset()


@dataclass(frozen=True)
class PlanStudent:
    """One student and the courses still to be taken."""

    key: str
    courses: tuple[str, ...]
    home: str = ""
    programme: str = ""
    regular: bool = True
    #: Belongs to the first stage: the regular students, and who takes an intensive course.
    in_groups: bool = True


@dataclass(frozen=True)
class WeekProblem:
    """What a start needs to know. Sections are named by their place in ``sections``."""

    sections: tuple[PlanSection, ...]
    students: tuple[PlanStudent, ...]
    #: Two sections that may not stand at one time (one person, or one course).
    never_together: frozenset[tuple[int, int]] = frozenset()
    #: Each two sections of one teacher that want to stand back to back.
    pairs: tuple[tuple[int, int], ...] = ()
    #: How a class follows another: 2 the next class time, 1 over the noon break, else 0.
    follows: Callable[[Class, Class], int] = lambda _a, _b: 0
    #: The class times of the day, on campus and online: when each of them starts. One may
    #: have two starts (10:30 and 10:50 in a new timetable).
    starts: tuple[tuple[int, ...], ...] = ()
    online_starts: tuple[tuple[int, ...], ...] = ()
    #: The chairs of each room, by kind ("lab", "lecture"). None: rooms do not count.
    rooms: Mapping[str, Sequence[int]] | None = None
    #: The most classes a teacher has on one day.
    daily_cap: int = 3
    #: From this minute of the day on a class on campus starts late, and costs
    #: ``LATE_CLASS``. None: the hour of a class costs nothing.
    late_from: int | None = None


@dataclass(frozen=True)
class PlannedWeek:
    """One finished start: the week of every section, in the order of the problem, and
    what it is worth. ``forbidden``: how often something is that may not be, each kind by
    itself: two sections at one time, a class without a room, a class too many on a teacher's
    day. The waiting is the average of a student, in minutes a week."""

    weeks: tuple[Week, ...]
    price: int
    no_seat: int
    forbidden: tuple[int, int, int]
    waiting_regular: int
    waiting_others: int
    teachers_on_every_day: int


@dataclass(frozen=True)
class Plan:
    """The finished starts, in the order they were made. ``never_free``: the teachers whose
    sections leave no day of the week free, whatever weeks they get; only another teacher
    for one of them, or more hours, gives this one a free day. ``forbidden_before``: what
    may not be, counted in the week the starts began with, as in each of them."""

    starts: tuple[PlannedWeek, ...]
    never_free: tuple[Hashable, ...]
    groups: int
    forbidden_before: tuple[int, int, int] = (0, 0, 0)


def plan_weeks(
    problem: WeekProblem,
    rng: Random,
    *,
    starts: int,
    stop: Callable[[int], bool] = lambda _tries: False,
) -> Plan:
    """Make so many ``starts``.

    ``stop`` is called again and again with the tries made since the last call; when it
    says True the search ends, and the start it was at does not count.
    """
    search = _Search(problem, rng, stop)
    done: list[PlannedWeek] = []
    groups, before = 0, (0, 0, 0)
    while search.movable and len(done) < starts:
        found = search.start()
        if found is None:
            break
        done.append(found)
        groups, before = search.groups, search.forbidden_before
    never_free = tuple(t for t in search.taught if not search.days_that_can_be_free(t))
    return Plan(tuple(done), never_free, groups, before)


# ── The price of a day ───────────────────────────────────────────────────

#: A day is a number: for each class time (start, end, online) how many classes, in so many
#: bits. So a class more or less on a day is one addition, whoever's day it is.
_BITS = 4
_MANY = (1 << _BITS) - 1
_Window = tuple[int, int, bool]


class _DayPrice(dict[int, int]):
    """The price of a day by its number, worked out the first time it is asked."""

    def __init__(
        self, windows: Sequence[_Window], *, minute: int, overlap: int, day: int = 0, most: int = 99
    ) -> None:
        super().__init__()
        self.windows = windows
        self.minute, self.overlap, self.day, self.most = minute, overlap, day, most

    def __missing__(self, code: int) -> int:
        classes: list[_Window] = []
        left = code
        for window in self.windows:
            if not left:
                break
            classes += [window] * (left & _MANY)
            left >>= _BITS
        overlaps = sum(
            a[0] < b[1] and b[0] < a[1] for i, a in enumerate(classes) for b in classes[i + 1 :]
        )
        campus = sorted((start, end) for start, end, online in classes if not online)
        waiting, until = 0, None
        for start, end in campus:
            if until is not None and start > until:
                waiting += start - until
            until = end if until is None else max(until, end)
        price = self[code] = (
            self.minute * waiting
            + self.overlap * overlaps
            + (self.day if campus else 0)
            + FORBIDDEN * max(0, len(classes) - self.most)
        )
        return price


class _Change(dict[int, int]):
    """What one change of a day costs, by the day it is made on."""

    __slots__ = ("prices", "change")

    def __init__(self, prices: _DayPrice, change: int) -> None:
        super().__init__()
        self.prices, self.change = prices, change

    def __missing__(self, code: int) -> int:
        cost = self[code] = self.prices[code + self.change] - self.prices[code]
        return cost


class _Changes(dict[int, _Change]):
    """:class:`_Change` by the change."""

    def __init__(self, prices: _DayPrice) -> None:
        super().__init__()
        self.prices = prices

    def __missing__(self, change: int) -> _Change:
        row = self[change] = _Change(self.prices, change)
        return row


#: How a section's change of week changes the days: ``{day: change of the day's number}``.
_Shift = dict[int, int]
#: The same for a unit that goes from one week to another, a row for each day: the units'
#: numbers of that day, the change, what it costs, and what the way back costs.
_SeatShift = tuple[tuple[list[int], int, _Change, _Change], ...]


class _Search:
    """The tables of one problem and the state of the start at work.

    Weeks are numbered: ``week[s]`` is the number of section ``s``'s week. A "unit" is a
    group in the first stage, one student in the second.
    """

    def __init__(self, problem: WeekProblem, rng: Random, stop: Callable[[int], bool]) -> None:
        self.problem, self.rng, self.stop = problem, rng, stop
        sections = self.sections = problem.sections
        self.count = len(sections)
        self.limit = [section.limit for section in sections]
        self.home = [section.home for section in sections]
        self.of_course: dict[str, list[int]] = defaultdict(list)
        for s, section in enumerate(sections):
            self.of_course[section.course].append(s)
        self._number_the_weeks()
        self.movable = [s for s in range(self.count) if self.may_have[s]]
        alike: dict[tuple[int, ...], int] = {}
        self.options_no = [alike.setdefault(weeks, len(alike)) for weeks in self.may_have]
        self.options_set = [frozenset(weeks) for weeks in self.may_have]
        self.not_with: list[list[int]] = [[] for _ in sections]
        for a, b in sorted(problem.never_together):
            self.not_with[a].append(b)
            self.not_with[b].append(a)
        self.partner: list[list[int]] = [[] for _ in sections]
        for a, b in problem.pairs:
            self.partner[a].append(b)
            self.partner[b].append(a)
        self.pairs = [(a, b) for a, b in problem.pairs if self.may_have[a] and self.may_have[b]]
        self.taught: dict[Hashable, list[int]] = defaultdict(list)
        for s, section in enumerate(sections):
            if not section.online:
                for teacher in section.teachers:
                    self.taught[teacher].append(s)
        self.teachers_of = [() if section.online else section.teachers for section in sections]
        #: What a request without a seat costs here.
        self.seat_price = NO_SEAT if problem.late_from is None else NO_SEAT_AVOIDING_LATE
        self.student_day = _DayPrice(self.windows, minute=1, overlap=self.seat_price)
        self.teacher_day = _DayPrice(
            self.windows,
            minute=TEACHER_MINUTE,
            overlap=0,
            day=TEACHER_DAY,
            most=problem.daily_cap,
        )
        self.student_change = _Changes(self.student_day)
        self.teacher_change = _Changes(self.teacher_day)
        self._count_the_rooms()
        self._apart: dict[tuple[int, int], int] = {}
        self._beside: dict[tuple[int, int], list[int]] = {}

    # ── Tables ───────────────────────────────────────────────────────────

    def _number_the_weeks(self) -> None:
        """Every week that some section has or may have gets a number, and with it the days
        it fills, the time it takes and what it costs by itself."""
        windows: dict[_Window, int] = {}
        numbers: dict[tuple[Week, bool], int] = {}
        self.weeks: list[Week] = []
        self.fills: list[tuple[tuple[int, int], ...]] = []
        self.own_price: list[int] = []

        def number(week: Week, online: bool) -> int:
            known = numbers.get((week, online))
            if known is None:
                known = numbers[week, online] = len(self.weeks)
                self.weeks.append(week)
                self.fills.append(
                    tuple(
                        (day, windows.setdefault((start, end, online), len(windows)))
                        for day, start, end in week
                    )
                )
                self.own_price.append(self._price_of_a_week(week, online))
            return known

        self.first = [number(section.now, section.online) for section in self.sections]
        self.may_have: list[tuple[int, ...]] = []
        for section, now in zip(self.sections, self.first, strict=True):
            options = {number(week, section.online) for week in section.weeks}
            self.may_have.append(tuple(sorted(options)) if options - {now} else ())
        self.windows = list(windows)
        # The minutes between two moments at which a class starts or ends are taken together
        # or not at all: one bit for each such piece of the day, exact to the minute.
        moments = sorted({minute for window in self.windows for minute in window[:2]})
        pieces = [
            sum(1 << k for k, moment in enumerate(moments) if start <= moment < end)
            for start, end, _online in self.windows
        ]
        self.time = [
            sum(pieces[window] << (day * len(moments)) for day, window in fills)
            for fills in self.fills
        ]
        self.fills = [
            tuple((day, 1 << (_BITS * window)) for day, window in fills) for fills in self.fills
        ]

    def _price_of_a_week(self, week: Week, online: bool) -> int:
        """One hour all week, two classes not on two days in a row, and no late class where
        they are avoided."""
        late_from = self.problem.late_from
        price = 0
        if late_from is not None and not online:
            price += LATE_CLASS * sum(start >= late_from for _day, start, _end in week)
        if len(week) < 2:
            return price
        times = self.problem.online_starts if online else self.problem.starts
        if times:
            hours = [
                min(range(len(times)), key=lambda k: min(abs(at - start) for at in times[k]))
                for _day, start, _end in week
            ]
            off = max(hours) - min(hours)
            price += OFF_ITS_HOUR * off + (FAR_FROM_ITS_HOUR if off > 1 else 0)
        if len(week) == 2 and abs(week[1][0] - week[0][0]) == 1:
            price += NEXT_DAY
        return price

    def _count_the_rooms(self) -> None:
        """Where rooms can run short: a CELL is a kind of room, a number of chairs and a
        moment of the week, ``rooms_for[cell]`` the rooms with at least so many chairs. Only
        a number of chairs that more sections ask for than there are rooms gets cells."""
        self.rooms_for: list[int] = []
        self.rooms_used: list[int] = []
        self._cell: dict[tuple[str, int, int, int], int] = {}
        self._short: dict[str, list[tuple[int, int]]] = {}
        self._moments = sorted({start for start, _end, online in self.windows if not online})
        asking: dict[str, list[int]] = {"lab": [], "lecture": []}
        for section in self.sections:
            if section.chairs and not section.online:
                for kind in {self._room_kind(section, *times) for _day, *times in section.now}:
                    asking[kind].append(section.chairs)
        rooms = self.problem.rooms or {}
        for kind, all_chairs in asking.items():
            for chairs in sorted(set(all_chairs)):
                there = sum(size >= chairs for size in rooms.get(kind, ()))
                # Without any such room there is no better and no worse hour.
                if 0 < there < sum(asked >= chairs for asked in all_chairs):
                    self._short.setdefault(kind, []).append((chairs, there))
        # The cells of each week, one table for all sections that ask for the same rooms.
        tables: dict[tuple[int, frozenset[int]], dict[int, tuple[int, ...]]] = defaultdict(dict)
        self._cells_of = [
            tables[0 if section.online else section.chairs, section.lab_lengths]
            for section in self.sections
        ]

    @staticmethod
    def _room_kind(section: PlanSection, start: int, end: int) -> str:
        return "lab" if end - start in section.lab_lengths else "lecture"

    def _cells(self, s: int, week: int) -> tuple[int, ...]:
        """The cells in which section ``s`` takes a room when it has ``week``."""
        known = self._cells_of[s].get(week)
        if known is None:
            section, found = self.sections[s], []
            for day, start, end in () if section.online else self.weeks[week]:
                kind = self._room_kind(section, start, end)
                for chairs, there in self._short.get(kind, ()):
                    for moment in self._moments if section.chairs >= chairs else ():
                        if start <= moment < end:
                            place = (kind, chairs, day, moment)
                            if place not in self._cell:
                                self._cell[place] = len(self.rooms_for)
                                self.rooms_for.append(there)
                                self.rooms_used.append(0)
                            found.append(self._cell[place])
            known = self._cells_of[s][week] = tuple(found)
        return known

    def _apart_price(self, one: int, other: int) -> int:
        """What two sections of one teacher cost at these two weeks."""
        key = (one, other) if one < other else (other, one)
        known = self._apart.get(key)
        if known is None:
            shorter, longer = sorted((self.weeks[week] for week in key), key=len)
            known = 0
            for a in shorter:
                best = max((self.problem.follows(a, b) for b in longer), default=0)
                known += (CLASS_APART, CLASS_OVER_NOON, 0)[best]
            self._apart[key] = known
        return known

    def _weeks_beside(self, week: int, section: int) -> list[int]:
        """The weeks of ``section`` that stand wholly back to back with ``week``."""
        key = (week, self.options_no[section])
        known = self._beside.get(key)
        if known is None:
            taken = self.time[week]
            known = self._beside[key] = [
                other
                for other in self.may_have[section]
                if not taken & self.time[other] and not self._apart_price(week, other)
            ]
        return known

    # ── One start ────────────────────────────────────────────────────────

    def start(self) -> PlannedWeek | None:
        self.week = list(self.first)
        self._make_groups()
        self.groups = len(self.units)
        self.forbidden_before = self._forbidden()
        if not self._run(GROUPS):
            return None
        self._take_groups_apart()
        if not self._run(STUDENTS):
            return None
        return self._result()

    def _make_groups(self) -> None:
        """Like students together, at most ``GROUP``: a section of the own department with
        seats left for each course, any one of them."""
        like: dict[tuple, list[int]] = defaultdict(list)
        students = self.problem.students
        for i, student in enumerate(students):
            if student.in_groups:
                courses = self._courses(student)
                like[not student.regular, student.home, student.programme, courses].append(i)
        self.units: list[list[int]] = []
        for (_others, _home, _programme, courses), members in sorted(like.items()):
            # A group must fit in one section of each course.
            most = min((max(self.limit[s] for s in self.of_course[c]) for c in courses), default=1)
            parts = -(-len(members) // max(1, min(GROUP, most)))
            self.units += [members[part::parts] for part in range(parts)]
        load = [0] * self.count
        self.sits: list[dict[str, int]] = []
        for unit in self.units:
            student, size = students[unit[0]], len(unit)
            seats = {}
            for course in self._courses(student):
                best = min(
                    self.of_course[course],
                    key=lambda s: (
                        max(0, load[s] + size - self.limit[s]),
                        self.home[s] not in ("", student.home),
                        self.rng.random(),
                    ),
                )
                seats[course] = best
                load[best] += size
            self.sits.append(seats)
        self._count_everything()

    def _take_groups_apart(self) -> None:
        """Each student alone, in the sections the group had; then the others, each course
        in the section that costs them least."""
        students = self.problem.students
        units = [[i] for unit in self.units for i in unit]
        sits = [
            dict(seats) for unit, seats in zip(self.units, self.sits, strict=True) for _i in unit
        ]
        load = Counter(s for seats in sits for s in seats.values())
        others = [i for i, student in enumerate(students) if not student.in_groups]
        self.rng.shuffle(others)
        for i in others:
            student = students[i]
            days = [0] * DAYS
            seats = {}
            for course in sorted(self._courses(student), key=lambda c: len(self.of_course[c])):

                def price(s: int, home: str = student.home, days: list[int] = days) -> int:
                    return (
                        self.seat_price * (load[s] >= self.limit[s])
                        + (ELSEWHERE if home and self.home[s] not in ("", home) else 0)
                        + sum(
                            self.student_change[bit][days[day]]
                            for day, bit in self.fills[self.week[s]]
                        )
                    )

                best = min(self.of_course[course], key=lambda s: (price(s), s))
                seats[course] = best
                load[best] += 1
                for day, bit in self.fills[self.week[best]]:
                    days[day] += bit
            units.append([i])
            sits.append(seats)
        self.units, self.sits = units, sits
        self._count_everything()

    def _courses(self, student: PlanStudent) -> tuple[str, ...]:
        return tuple(sorted({c for c in student.courses if c in self.of_course}))

    def _count_everything(self) -> None:
        """The state that follows from ``week``, ``units`` and ``sits``."""
        students = self.problem.students
        self.size = [len(unit) for unit in self.units]
        self.alone = max(self.size, default=1) == 1
        self.unit_home = [students[unit[0]].home for unit in self.units]
        self.day = [[0] * len(self.units) for _ in range(DAYS)]
        self.seated: list[list[int]] = [[] for _ in range(self.count)]
        self.seated_size: list[list[int]] = [[] for _ in range(self.count)]
        self.load = [0] * self.count
        for unit, seats in enumerate(self.sits):
            for s in seats.values():
                self.seated[s].append(unit)
                self.seated_size[s].append(self.size[unit])
                self.load[s] += self.size[unit]
                for day, bit in self.fills[self.week[s]]:
                    self.day[day][unit] += bit
        self.work = {teacher: [0] * DAYS for teacher in self.taught}
        for teacher, sections in self.taught.items():
            for s in sections:
                for day, bit in self.fills[self.week[s]]:
                    self.work[teacher][day] += bit
        self.rooms_used = [0] * len(self.rooms_for)
        for s in range(self.count):
            for cell in self._cells(s, self.week[s]):
                self.rooms_used[cell] += 1
        #: The courses in which a unit can choose, and the shifts between two weeks as the
        #: students' turn needs them (they hold on to the lists made above).
        self._choices = [
            (unit, course)
            for unit, seats in enumerate(self.sits)
            for course in seats
            if len(self.of_course[course]) > 1
        ]
        self._shifts: dict[tuple[int, int], _SeatShift] = {}

    def _run(self, stage: _Stage) -> bool:
        """One stage from warm to cold; False: told to stop."""
        tries = min(MOST_TRIES, TRIES_A_SECTION * len(self.movable))
        turns = max(1, tries // TURN)
        since = 0
        for turn in range(turns):
            done = turn / turns
            heat = stage.weeks[0] * (stage.weeks[1] / stage.weeks[0]) ** done
            seat_heat = stage.seats[0] * (stage.seats[1] / stage.seats[0]) ** done
            self._move_sections(TURN, heat)
            self._move_students(TURN * stage.seat_tries, seat_heat)
            since += TURN
            if since >= ASK_EVERY:
                if self.stop(since):
                    return False
                since = 0
        return not self.stop(since)

    # ── Changes of week ──────────────────────────────────────────────────

    def _move_sections(self, tries: int, heat: float) -> None:
        rand, week, may_have, movable = self.rng.random, self.week, self.may_have, self.movable
        may = self.options_set
        for _ in range(tries):
            kind = rand()
            if kind < 0.4 and self.pairs:
                # The two sections of one teacher, to two weeks back to back.
                a, b = self.pairs[int(rand() * len(self.pairs))]
                if rand() < 0.5:
                    a, b = b, a
                options = may_have[a]
                to_a = options[int(rand() * len(options))] if rand() < 0.7 else week[a]
                beside = self._weeks_beside(to_a, b)
                if beside:
                    to_b = beside[int(rand() * len(beside))]
                    self._try(((a, to_a), (b, to_b)), heat)
            elif kind < 0.7:
                # Two sections of one student change places.
                a = movable[int(rand() * len(movable))]
                units = self.seated[a]
                if units:
                    seats = list(self.sits[units[int(rand() * len(units))]].values())
                    b = seats[int(rand() * len(seats))]
                    if week[a] != week[b] and week[b] in may[a] and week[a] in may[b]:
                        self._try(((a, week[b]), (b, week[a])), heat)
            else:
                a = movable[int(rand() * len(movable))]
                options = may_have[a]
                self._try(((a, options[int(rand() * len(options))]),), heat)

    def _try(self, moves: tuple[tuple[int, int], ...], heat: float) -> bool:
        """These sections get these weeks, all of them or none."""
        moves = tuple(move for move in moves if move[1] != self.week[move[0]])
        if not moves:
            return False
        alone = len(moves) == 1
        total = 0
        done: list[tuple[int, int, _Shift]] = []
        for section, week in moves[:-1]:
            price, shift = self._price(section, week)
            total += price
            done.append((section, self.week[section], shift))
            self._put(section, week, shift)
        section, week = moves[-1]
        price, shift = self._price(section, week, give_up=alone)
        total += price
        if total <= 0 or self.rng.random() < math.exp(-total / heat):
            self._put(section, week, shift)
            return True
        for section, before, shift in done:
            self._put(section, before, {day: -change for day, change in shift.items()})
        return False

    def _price(self, section: int, week: int, give_up: bool = False) -> tuple[int, _Shift]:
        """What it costs to give ``section`` this week, and the shift of its days. With
        ``give_up`` a change that is out of the question is not worked out to the end."""
        now = self.week[section]
        shift: _Shift = {day: -bit for day, bit in self.fills[now]}
        for day, bit in self.fills[week]:
            shift[day] = shift.get(day, 0) + bit
        price = self.own_price[week] - self.own_price[now]
        before, after = self.time[now], self.time[week]
        for other in self.not_with[section]:
            taken = self.time[self.week[other]]
            if taken & after:
                price += FORBIDDEN
            if taken & before:
                price -= FORBIDDEN
        leaves, takes = self._cells(section, now), self._cells(section, week)
        if leaves or takes:
            used, there = self.rooms_used, self.rooms_for
            for cell in leaves:
                used[cell] -= 1
            for cell in takes:
                if used[cell] >= there[cell]:
                    price += FORBIDDEN
            for cell in leaves:
                if used[cell] >= there[cell]:
                    price -= FORBIDDEN
                used[cell] += 1
        for other in self.partner[section]:
            beside = self.week[other]
            price += self._apart_price(week, beside) - self._apart_price(now, beside)
        for teacher in self.teachers_of[section]:
            work = self.work[teacher]
            free = more_free = work.count(0)
            for day, change in shift.items():
                if change:
                    code = work[day]
                    price += self.teacher_change[change][code]
                    more_free += (code + change == 0) - (code == 0)
            price += NO_FREE_DAY * ((more_free == 0) - (free == 0))
        if give_up and price >= FORBIDDEN // 2:
            return price, shift
        seated, day_codes, changes = self.seated[section], self.day, self.student_change
        for day, change in shift.items():
            if change:
                costs = map(changes[change].__getitem__, map(day_codes[day].__getitem__, seated))
                price += sum(costs if self.alone else map(mul, self.seated_size[section], costs))
        return price, shift

    def _put(self, section: int, week: int, shift: _Shift) -> None:
        for cell in self._cells(section, self.week[section]):
            self.rooms_used[cell] -= 1
        for cell in self._cells(section, week):
            self.rooms_used[cell] += 1
        for teacher in self.teachers_of[section]:
            work = self.work[teacher]
            for day, change in shift.items():
                work[day] += change
        for day, change in shift.items():
            if change:
                codes = self.day[day]
                for unit in self.seated[section]:
                    codes[unit] += change
        self.week[section] = week

    # ── A free day for a teacher ─────────────────────────────────────────

    def days_that_can_be_free(self, teacher: Hashable) -> list[int]:
        """The days without a class for some choice of weeks for the teacher's sections: no
        two at one time, no more classes a day than allowed. (A search that grows too long
        counts as a yes.)"""
        most = self.problem.daily_cap
        steps = 0

        def fits(options: list[list[int]], taken: int, classes: list[int]) -> bool:
            nonlocal steps
            steps += 1
            if not options or steps > 20_000:
                return True
            for week in options[0]:
                if taken & self.time[week]:
                    continue
                more = list(classes)
                for class_day, _bit in self.fills[week]:
                    more[class_day] += 1
                if max(more) <= most and fits(options[1:], taken | self.time[week], more):
                    return True
            return False

        out = []
        for day in range(DAYS):
            options = []
            for section in self.taught[teacher]:
                weeks = self.may_have[section] or (self.first[section],)
                # Of the weeks that take the same time one is enough.
                other = {self.time[w]: w for w in weeks if day not in dict(self.fills[w])}
                options.append(list(other.values()))
            steps = 0
            if fits(sorted(options, key=len), 0, [0] * DAYS):
                out.append(day)
        return out

    # ── Changes of section ───────────────────────────────────────────────

    def _move_students(self, tries: int, heat: float) -> None:
        """A unit goes to another section of a course, alone or in exchange for another. The
        busiest loop of the search: nothing in it is looked up twice."""
        rand, exp = self.rng.random, math.exp
        sits, size, week, limit, load = self.sits, self.size, self.week, self.limit, self.load
        seated, seated_size = self.seated, self.seated_size
        home, unit_home, of_course = self.home, self.unit_home, self.of_course
        shifts, choices, seat_price = self._shifts, self._choices, self.seat_price
        if not choices:
            return
        for _ in range(tries):
            unit, course = choices[int(rand() * len(choices))]
            options = of_course[course]
            here, there = sits[unit][course], options[int(rand() * len(options))]
            if here == there:
                continue
            weeks = (week[here], week[there])
            shift = shifts.get(weeks)
            if shift is None:
                shift = shifts[weeks] = self._shift_between(*weeks)
            price = 0
            for codes_of_day, _change, costs, _back in shift:
                price += costs[codes_of_day[unit]]
            other_home = home[here] != home[there]
            if other_home and unit_home[unit]:
                mine = unit_home[unit]
                price += ELSEWHERE * (
                    (home[there] not in ("", mine)) - (home[here] not in ("", mine))
                )
            many = size[unit]
            price *= many
            over = load[there] + many - limit[there]
            if over <= 0 or rand() < 0.3:
                # Alone; past the limit each student too many is one without a seat.
                if over > 0:
                    price += seat_price * min(over, many)
                if load[here] > limit[here]:
                    price -= seat_price * min(load[here] - limit[here], many)
                if price <= 0 or rand() < exp(-price / heat):
                    for codes_of_day, change, _costs, _back in shift:
                        codes_of_day[unit] += change
                    sits[unit][course] = there
                    row, sizes = seated[here], seated_size[here]
                    at = row.index(unit)
                    row[at], sizes[at] = row[-1], sizes[-1]
                    row.pop()
                    sizes.pop()
                    seated[there].append(unit)
                    seated_size[there].append(many)
                    load[here] -= many
                    load[there] += many
                continue
            row = seated[there]
            if not row:
                continue
            at = int(rand() * len(row))
            other = row[at]
            back = 0
            for codes_of_day, _change, _costs, costs_back in shift:
                back += costs_back[codes_of_day[other]]
            if other_home and unit_home[other]:
                mine = unit_home[other]
                back += ELSEWHERE * (
                    (home[here] not in ("", mine)) - (home[there] not in ("", mine))
                )
            others = size[other]
            price += back * others
            more = many - others
            if more:
                price += seat_price * (
                    max(0, load[here] - more - limit[here])
                    - max(0, load[here] - limit[here])
                    + max(0, load[there] + more - limit[there])
                    - max(0, load[there] - limit[there])
                )
            if price <= 0 or rand() < exp(-price / heat):
                for codes_of_day, change, _costs, _back in shift:
                    codes_of_day[unit] += change
                    codes_of_day[other] -= change
                sits[unit][course], sits[other][course] = there, here
                place = seated[here].index(unit)
                seated[here][place], row[at] = other, unit
                if more:
                    seated_size[here][place], seated_size[there][at] = others, many
                    load[here] -= more
                    load[there] += more

    def _shift_between(self, one: int, other: int) -> _SeatShift:
        if len(self._shifts) > 100_000:
            self._shifts.clear()  # never seen; a bound for the memory
        shift: _Shift = {day: -bit for day, bit in self.fills[one]}
        for day, bit in self.fills[other]:
            shift[day] = shift.get(day, 0) + bit
        costs = self.student_change
        return tuple(
            (self.day[day], change, costs[change], costs[-change])
            for day, change in shift.items()
            if change
        )

    # ── What it is worth ─────────────────────────────────────────────────

    def _forbidden(self) -> tuple[int, int, int]:
        """What may not be, in the week as it stands now (``PlannedWeek.forbidden``)."""
        return (
            sum(
                bool(self.time[self.week[a]] & self.time[self.week[b]])
                for a, b in self.problem.never_together
            ),
            sum(
                max(0, used - there)
                for used, there in zip(self.rooms_used, self.rooms_for, strict=True)
            ),
            sum(self.teacher_day[code] // FORBIDDEN for w in self.work.values() for code in w),
        )

    def _result(self) -> PlannedWeek:
        """The whole price, added up from the beginning."""
        problem, week = self.problem, self.week
        regular = [problem.students[unit[0]].regular for unit in self.units]
        waiting, there, clashes = {True: 0, False: 0}, {True: 0, False: 0}, 0
        elsewhere = 0
        for unit, seats in enumerate(self.sits):
            size, mine = self.size[unit], self.unit_home[unit]
            for codes in self.day:
                overlaps, minutes = divmod(self.student_day[codes[unit]], self.seat_price)
                clashes += size * overlaps
                waiting[regular[unit]] += size * minutes
            there[regular[unit]] += size
            if mine:
                elsewhere += size * sum(self.home[s] not in ("", mine) for s in seats.values())
        no_seat = clashes + sum(
            max(0, load - limit) for load, limit in zip(self.load, self.limit, strict=True)
        )
        forbidden = self._forbidden()
        teachers = sum(self.teacher_day[code] % FORBIDDEN for w in self.work.values() for code in w)
        every_day = sum(all(work) for work in self.work.values())
        price = (
            self.seat_price * no_seat
            + FORBIDDEN * sum(forbidden)
            + NO_FREE_DAY * every_day
            + teachers
            + sum(self._apart_price(week[a], week[b]) for a, b in problem.pairs)
            + sum(self.own_price[w] for w in week)
            + sum(waiting.values())
            + ELSEWHERE * elsewhere
        )
        return PlannedWeek(
            weeks=tuple(self.weeks[w] for w in week),
            price=price,
            no_seat=no_seat,
            forbidden=forbidden,
            waiting_regular=round(waiting[True] / max(1, there[True])),
            waiting_others=round(waiting[False] / max(1, there[False])),
            teachers_on_every_day=every_day,
        )
