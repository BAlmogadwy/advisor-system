"""Which sections have to change so that a course fits, and the week that comes of it.

ONE SEARCH for every screen that asks: the planners, where a new course is left out because a
registered one is in its way, the advisor chat, and the page about moving a student. Each of them
hands over a week as rows and gets back ways. Nothing here reads the database, writes anything or
knows a screen, and only the portal knows whether a section has a seat.

A ROW is a course of the week. ``here`` is where it is. ``free`` is where else it may go without
asking anybody: a course that is only planned, or one the person said may take any section.
``change`` is where it could go if the student changed a section they hold. A row with neither
stays where it is, and is in the way for good.

NOTHING CHANGES THAT DOES NOT HAVE TO. A section is tried for the course asked about; only what is
in its way goes elsewhere, and only what is in the way there goes on in turn. So a way never holds
a change that could be left out, and where any way exists with so many changes, one is found.

WHAT STAYS, for every screen (`registered`): a project or training, which belongs to a supervisor
or a place of work; and a course held in two sections, a lecture and its lab.

WHAT IS PASSED OVER, because too little is on file to offer it: a section with a class at an
unknown time; and, where a registered course would have to make room, every other section of one
whose own times are only half known, and of an elective under the code it has in the plan (AI1),
which does not say what course it is. So is a section the caller does without, a full one in the
student's planner. While one of these could make room, nobody can say that nothing does
(`Steps.passed_over`).

WHAT COUNTS AS BETTER. A day less on campus, or at least `CLEAR_WAITING` minutes less waiting
between classes in the week, with neither of the two clearly worse. The first and the last class
of the week decide between two equal weeks. They never decide the group: one early morning says
little about a whole week.
"""

from __future__ import annotations

import sys
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, replace
from functools import cached_property
from typing import Any, Generic, TypeVar, cast

from core.services.class_week import Facts, Meeting, TimedSection, facts_of, label_order

#: The caller's own kind of section. What comes back is what was handed over.
S = TypeVar("S", bound=TimedSection)

#: Minutes of waiting in a week that a student would notice. Less than this is no difference.
CLEAR_WAITING = 30

#: What a way does to the student's week, best first.
GAIN, SAME, LOSE = "gain", "same", "lose"
_RANK = {GAIN: 0, SAME: 1, LOSE: 2}

#: How many sections a student is asked to change so that a course fits. Every change is a place
#: given up on the portal before the next one is certain; more than this is another timetable.
MOST_CHANGES = 2
#: How many ways are worth reading for one course.
WAYS_SHOWN = 3


@dataclass(frozen=True)
class Change(Generic[S]):
    """One course in another section."""

    #: None when the student has no place in the course yet.
    old: S | None
    new: S
    #: The other sections of the course at exactly these times, any of which would do as well.
    #: Only the portal knows which of them has a seat.
    same_times: tuple[S, ...] = ()

    @property
    def course(self) -> str:
        return self.new.course


@dataclass(frozen=True)
class Way(Generic[S]):
    """A way to give a student a section, and the week that comes of it."""

    #: What was asked about first, then each course that has to change section for it.
    changes: tuple[Change[S], ...]
    now: Facts
    after: Facts
    #: The courses that go to another section without asking anybody.
    moved: tuple[Change[S], ...] = ()

    @property
    def switches(self) -> tuple[Change[S], ...]:
        """The sections the student gives up for another one."""
        return tuple(c for c in self.changes if c.old is not None and c.old.id != c.new.id)

    @property
    def fewer_days(self) -> int:
        return len(self.now.days) - len(self.after.days)

    @property
    def less_waiting(self) -> int:
        return self.now.waiting - self.after.waiting

    @property
    def later_start(self) -> int:
        """Minutes by which the first class of the week is later. 0 when one week has none."""
        if self.now.first is None or self.after.first is None:
            return 0
        return self.after.first - self.now.first

    @property
    def later_end(self) -> int:
        if self.now.last is None or self.after.last is None:
            return 0
        return self.after.last - self.now.last

    @property
    def group(self) -> str:
        if self.fewer_days < 0 or self.less_waiting <= -CLEAR_WAITING:
            return LOSE
        if self.fewer_days > 0 or self.less_waiting >= CLEAR_WAITING:
            return GAIN
        return SAME

    @property
    def order(self) -> tuple[Any, ...]:
        """Best first: a free day counts most, then less waiting, then a day not made longer."""
        return (
            _RANK[self.group],
            -self.fewer_days,
            -self.less_waiting,
            max(0, -self.later_start) + max(0, self.later_end),
            len(self.changes),
            tuple((change.course, label_order(change.new.label)) for change in self.changes),
        )

    @property
    def asks(self) -> tuple[int, int]:
        """What the week after it asks of the student: days on campus, then waiting."""
        return len(self.after.days), self.after.waiting

    def clearly_better_than(self, other: Way[S]) -> bool:
        """Whether it is worth asking a student to change one course more for it."""
        if self.group != other.group and LOSE in (self.group, other.group):
            return other.group == LOSE
        if len(self.after.days) != len(other.after.days):
            return len(self.after.days) < len(other.after.days)
        return other.after.waiting - self.after.waiting >= CLEAR_WAITING


@dataclass(frozen=True)
class Row(Generic[S]):
    """A course of a week: where it is, and the other sections it could be in."""

    course: str
    here: tuple[S, ...] = ()
    free: tuple[S, ...] = ()
    change: tuple[S, ...] = ()

    @cached_property
    def busy(self) -> int:
        bits = 0
        for section in self.here:
            bits |= section.busy
        return bits


def registered(
    course: str,
    here: Sequence[S],
    elsewhere: Iterable[S],
    *,
    tied: bool,
    elective: bool,
) -> Row[S]:
    """A course the student holds. ``elsewhere`` are the sections open to them, ``tied`` says that
    it is a project or training, and ``elective`` that its code is the one an elective has in the
    plan. What stays and what is passed over is said above."""
    if tied or len(here) != 1:
        return Row(course, tuple(here))
    others = tuple(section for section in elsewhere if section.id != here[0].id)
    if elective or not here[0].readable:
        # Every kind of section is a dataclass, which the type of `S` cannot say.
        others = tuple(replace(cast(Any, section), complete=False) for section in others)
    return Row(course, tuple(here), change=others)


class Steps:
    """How much of a search may still be done, and whether it has seen everything.

    Counted, not timed: the same question has the same answer on a busy day. One search of
    several gets a `share`, so that a long one leaves the others theirs.
    """

    def __init__(self, limit: int = sys.maxsize, whole: Steps | None = None) -> None:
        self.left = limit
        self.ran_out = False
        #: The courses with a section that might do, and was not offered: it says too little.
        self.passed_over: set[str] = set()
        self._whole = whole

    def share(self, limit: int) -> Steps:
        return Steps(limit, self)

    def take(self) -> bool:
        if self.left <= 0 or (self._whole and not self._whole.take()):
            self.ran_out = True
            return False
        self.left -= 1
        return True


def make_room(
    wanted: Iterable[Row[S]],
    week: Iterable[Row[S]],
    *,
    most: int = 1,
    now: Facts | None = None,
    steps: Steps | None = None,
) -> Iterator[Way[S]]:
    """Every way to give each ``wanted`` row one of its sections beside the week.

    At most ``most`` of the sections taken are a row's ``change``. ``now`` is what the week asks
    as it is. A row that is asked about counts in it where it is, unless the caller says otherwise.
    """
    wanted, week = tuple(wanted), tuple(week)
    if now is None:
        now = facts_of(section for row in (*week, *wanted) for section in row.here)
    for staying, put in _settle(wanted, week, 0, most, (), steps or Steps()):
        asked_about, others = put[: len(wanted)], put[len(wanted) :]
        yield Way(
            changes=(
                *(change for change, _asks in asked_about),
                *(change for change, asks in others if asks),
            ),
            now=now,
            after=facts_of(
                [
                    *(section for row in staying for section in row.here),
                    *(change.new for change, _asks in put),
                ]
            ),
            moved=tuple(change for change, asks in others if not asks),
        )


#: A section taken, and whether taking it asks the student for a change.
_Put = tuple[Change[S], bool]


def _settle(
    todo: tuple[Row[S], ...],
    staying: tuple[Row[S], ...],
    taken: int,
    left: int,
    put: tuple[_Put[S], ...],
    steps: Steps,
) -> Iterator[tuple[tuple[Row[S], ...], tuple[_Put[S], ...]]]:
    """Put the first of the rows still to be placed, then the rest and whatever it pushed out."""
    if not todo:
        yield staying, put
        return
    row, rest = todo[0], todo[1:]
    old = row.here[0] if row.here else None
    for sections, asks in ((row.free, False), (row.change, True)):
        if asks and not left:
            return
        for section in sections:
            if not steps.take():
                return
            if section.busy & taken:
                continue
            pushed = [other for other in staying if other.busy & section.busy]
            stay = [other for other in staying if not other.busy & section.busy]
            still = (*rest, *pushed)
            if not all(other.free or other.change for other in pushed):
                continue
            # Each of them that can go nowhere freely will ask for a change of its own.
            if sum(not other.free for other in still) > left - asks:
                continue
            ways = _settle(
                still,
                tuple(stay),
                taken | section.busy,
                left - asks,
                (*put, (Change(old, section), asks)),
                steps,
            )
            if section.readable:
                yield from ways
            elif next(ways, None) is not None:
                steps.passed_over.add(section.course)


@dataclass(frozen=True)
class Answer(Generic[S]):
    """What came of looking for room for a course that was left out."""

    #: The ways worth reading, the best one first. All of them change as few sections as will do.
    ways: tuple[Way[S], ...] = ()
    #: It fits as the week is, so nobody has to change anything.
    fits: bool = False
    #: Whether every way was looked at, and no unknown time leaves one open. Only then does no
    #: way mean that there is none.
    complete: bool = True


def fewest_changes(
    wanted: Iterable[Row[S]],
    week: Iterable[Row[S]],
    *,
    now: Facts | None = None,
    most: int = MOST_CHANGES,
    show: int = WAYS_SHOWN,
    steps: Steps | None = None,
) -> Answer[S]:
    """How to fit the ``wanted`` rows into the week with the fewest changes of a section.

    Sections of one course at the same times are one choice here, and are named together. ``now``
    is the one of `make_room`.
    """
    same: _Same[S] = {}
    wanted = [_one_for_each_time(row, same) for row in wanted]
    week = [_one_for_each_time(row, same) for row in week]
    steps = steps or Steps()
    ways: list[Way[S]] = []
    for changes in range(most + 1):
        found = make_room(wanted, week, most=changes, now=now, steps=steps)
        if not changes:
            if next(found, None) is not None:
                return Answer(fits=True)
        elif ways := list(found):
            break
    week_is_known = all(section.readable for row in week for section in row.here)
    return Answer(
        tuple(_with_same_times(way, same) for way in _worth_reading(ways, show)),
        complete=week_is_known and not (steps.ran_out or steps.passed_over),
    )


#: The sections of a course at the same times.
_Same = dict[tuple[str, tuple[Meeting, ...]], list[S]]


def _one_for_each_time(row: Row[S], same: _Same[S]) -> Row[S]:
    """The row with one of its sections for each set of times: the one it is in, or else the
    first. The rest are kept in ``same``.

    One whose times are only half known has the times of no other, and stands by itself.
    """

    def first_of(sections: tuple[S, ...]) -> tuple[S, ...]:
        first: dict[tuple[Meeting, ...], S] = {}
        for section in sorted(sections, key=lambda s: (s not in row.here, label_order(s.label))):
            if section.readable:
                first.setdefault(section.meetings, section)
                same.setdefault((row.course, section.meetings), []).append(section)
        return (*first.values(), *(section for section in sections if not section.readable))

    return replace(row, free=first_of(row.free), change=first_of(row.change))


def _with_same_times(way: Way[S], same: _Same[S]) -> Way[S]:
    def named(change: Change[S]) -> Change[S]:
        others = same[change.course, change.new.meetings]
        return replace(change, same_times=tuple(s for s in others if s.id != change.new.id))

    return replace(way, changes=tuple(map(named, way.changes)), moved=tuple(map(named, way.moved)))


def week_after(rows: Iterable[Row[S]], way: Way[S]) -> tuple[Row[S], ...]:
    """The rows of a week, and of what was asked about, once a way is taken."""
    new = {change.course: (change.new,) for change in (*way.changes, *way.moved)}
    return tuple(replace(row, here=new.get(row.course, row.here)) for row in rows)


def _worth_reading(ways: Iterable[Way[S]], show: int) -> tuple[Way[S], ...]:
    """The best way for each course that could change, then other sections of the same courses.

    Two ways that ask the student for the same change are one: the better week stands for both.
    """
    ranked = sorted(ways, key=lambda way: (len(way.switches), way.asks, len(way.moved), way.order))
    by_change: dict[frozenset[int], Way[S]] = {}
    for way in ranked:
        by_change.setdefault(frozenset(c.new.id for c in way.switches), way)
    by_course: dict[frozenset[str], Way[S]] = {}
    for way in by_change.values():
        by_course.setdefault(frozenset(c.course for c in way.switches), way)
    first = list(by_course.values())
    others = [way for way in by_change.values() if not any(way is one for one in first)]
    return tuple((*first, *others)[:show])
