"""The columns of a week in the timetable's Excel files: one for each period of the day.

Classes start at many times a few minutes apart (a lecture at 10:50, a lab at 10:45, a
class moved to 10:40), and a timetable may have any list of times. With a column for
each start, a break of ten minutes between two of them looked like a free hour (owner,
2026-12-31). Here a column is a period, and a class with another time says its own.

* :class:`Periods` are the regular slots that become columns. They do not overlap: as
  many of the slots in use as can follow one another, of several such rows the one
  with most classes, then the slots nobody uses where there is room for them.
* :meth:`Periods.table` adds the columns one table needs besides: for a class that
  fits none (an evening one), and for one that would share a cell with another it
  does not overlap.
* :meth:`Table.cells` places a day's classes. A class is in the column it shares most
  minutes with, and is drawn across the ones beside it of which it takes more than half,
  unless a class it does not meet is there.

So with any list of times two classes that one person can attend are in two columns,
in their order. And a column stays empty only while at least half of it is free; that
can fail only with odd times: one column inside another, or a class started off its slot
among columns of a few minutes.

Nothing here reads the database: times are minutes of the day.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Hashable, Iterable, Iterator
from dataclasses import dataclass
from itertools import combinations
from typing import Any, NamedTuple

Span = tuple[int, int]  # a start and an end


@dataclass(frozen=True, eq=False)
class Meeting:
    """One class of a week."""

    time: Span
    slot: Span  # its regular slot's time, for one that starts a few minutes off it
    section: Hashable
    drawn: Any = None  # what the caller draws


class Cell(NamedTuple):
    """The classes of one cell, and the first and last column (from 0) it covers."""

    first: int
    last: int
    meetings: list[Meeting]
    clash: bool  # one of them meets while another class of the day does


def shared(one: Span, other: Span) -> int:
    """The minutes two times have in common."""
    return max(0, min(one[1], other[1]) - max(one[0], other[0]))


def _length(time: Span) -> int:
    return time[1] - time[0]


def _taken(times: Iterable[Span], column: Span) -> int:
    """The minutes of a column in which there is a class."""
    minutes, reached = 0, column[0]
    for start, end in sorted(times):
        start, end = max(start, reached), min(end, column[1])
        if end > start:
            minutes, reached = minutes + end - start, end
    return minutes


class Periods:
    """The regular columns of a timetable's weeks: ``slots`` are its regular times and
    ``used`` the times its classes have, each as often as it is used."""

    def __init__(self, slots: Iterable[Span], used: Iterable[Span]) -> None:
        classes = Counter(used)

        def worth(slot: Span) -> tuple[int, ...]:
            near = sum(shared(slot, time) * count for time, count in classes.items())
            return (slot in classes, classes[slot], slot not in classes, near)

        rows: list[tuple[tuple[int, ...], list[Span]]] = [((0, 0, 0, 0), [])]
        for slot in sorted(set(slots), key=lambda slot: slot[::-1]):
            # The best row of slots that end before this one starts, and this one.
            value, row = max(
                (one for one in rows if not one[1] or one[1][-1][1] <= slot[0]),
                key=lambda one: one[0],
            )
            rows.append((tuple(map(sum, zip(value, worth(slot), strict=True))), [*row, slot]))
        self.columns = max(rows, key=lambda one: one[0])[1]

    def table(self, days: Iterable[Iterable[Meeting]]) -> Table:
        """The columns for the ``days`` of one table, each with its classes."""
        rows = [list(day) for day in days]
        table = Table(self.columns)
        while homeless := [time for day in rows for time in table.homeless(day)]:
            [(time, _count)] = Counter(homeless).most_common(1)
            table = Table(sorted([*table.columns, time]))
        return table


class Table:
    """The columns of one table, in order."""

    def __init__(self, columns: list[Span]) -> None:
        self.columns = columns

    def home(self, one: Meeting) -> int | None:
        """The column of a class: its own time's, else the one it shares most minutes
        with, at least half of the shorter of the two. ``None``: it fits none."""
        if one.time in self.columns:
            return self.columns.index(one.time)
        fits = [
            index
            for index, column in enumerate(self.columns)
            if 2 * shared(one.slot, column) >= min(_length(one.slot), _length(column))
        ]
        return max(fits, key=lambda index: shared(one.slot, self.columns[index]), default=None)

    def homeless(self, day: Iterable[Meeting]) -> Iterator[Span]:
        """The times that need a column of their own: of a class that fits none, and,
        of two after each other that are not in two columns in that order, of the one
        that fits its column less."""
        homes = {one: self.home(one) for one in sorted(day, key=lambda one: one.time)}
        yield from (one.time for one, home in homes.items() if home is None)
        placed = {one: home for one, home in homes.items() if home is not None}
        for (one, home), (later, its_home) in combinations(placed.items(), 2):
            if one.time[1] > later.time[0] or home < its_home:
                continue
            # With a column for each of their times they would be in order.
            movable = [meeting for meeting in (one, later) if meeting.time not in self.columns]
            yield min(
                movable, key=lambda meeting: shared(meeting.slot, self.columns[placed[meeting]])
            ).time

    def cells(self, day: Iterable[Meeting]) -> list[Cell]:
        """The filled cells of one of the table's days, from left to right."""
        meetings = sorted(day, key=lambda one: one.time)
        times = [one.time for one in meetings]
        in_column: dict[int, list[Meeting]] = defaultdict(list)
        for one in meetings:
            in_column[self.home(one) or 0].append(one)

        def covers(one: Meeting, index: int) -> bool:
            if not 0 <= index < len(self.columns):
                return False
            column, others = self.columns[index], in_column.get(index)
            most = 2 * shared(one.time, column) > _length(column)
            if others:  # one cell for a class and those it meets with
                return most and all(shared(one.time, other.time) for other in others)
            if most or 2 * _taken(times, column) <= _length(column):
                return most
            return one is max(meetings, key=lambda other: shared(other.time, column))

        cells: list[Cell] = []
        for index in sorted(in_column):
            for one in in_column[index]:
                first = last = index
                while covers(one, first - 1):
                    first -= 1
                while covers(one, last + 1):
                    last += 1
                clash = any(
                    shared(one.time, other.time) and one.section != other.section
                    for other in meetings
                )
                inside = [one]
                while cells and first <= cells[-1].last:  # they share a column
                    before = cells.pop()
                    first, last = min(first, before.first), max(last, before.last)
                    inside, clash = before.meetings + inside, clash or before.clash
                cells.append(Cell(first, last, inside, clash))
        return cells
