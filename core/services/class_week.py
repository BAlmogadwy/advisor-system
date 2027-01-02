"""A week of classes: when its sections meet, and what the week asks of a student.

One reading of a class for everything that compares weeks: its day, its two times in minutes from
midnight, and whether it is held online. Nothing here reads the database or knows a student.

- Two classes meet when they share a minute. One that starts as another ends does not.
- An online class takes its time like any other, but it is no day on campus and no waiting.
- Half a week is not a week: a section with a class whose time cannot be read is not compared as if
  the rest of the week were free (`TimedSection.readable`). What is known of it takes its time.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import cached_property
from typing import Any, TypeVar

_Row = TypeVar("_Row", bound=Mapping[str, Any])

DAYS = ("SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT")
_DAY_INDEX = {day: index for index, day in enumerate(DAYS)}
#: The week as one number: a bit for every five minutes of it.
_STEP = 5
_DAY_BITS = 24 * 60 // _STEP


def minutes_of(clock: object) -> int | None:
    """Minutes from midnight of "08:00" or "08:00:00". None for what is not a time of day."""
    parts = str(clock or "").strip().split(":")
    if len(parts) not in (2, 3) or not all(part.isdecimal() for part in parts):
        return None
    hours, minutes = int(parts[0]), int(parts[1])
    if hours > 23 or minutes > 59 or (len(parts) == 3 and int(parts[2])):
        return None
    return hours * 60 + minutes


def clock_of(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def label_order(label: object) -> tuple[Any, ...]:
    """M2 before M11."""
    return tuple(
        (0, int(part), "") if part.isdigit() else (1, 0, part)
        for part in re.findall(r"\d+|\D+", str(label or "").upper())
    )


@dataclass(frozen=True, order=True)
class Meeting:
    """One class of a section, in minutes from midnight."""

    day: int
    start: int
    end: int
    online: bool = False

    def meets(self, other: Meeting) -> bool:
        """Whether nobody could be in both."""
        return self.day == other.day and self.start < other.end and other.start < self.end

    @property
    def row(self) -> dict[str, Any]:
        """The class as every page about a timetable names it."""
        return {
            "day": DAYS[self.day],
            "start": clock_of(self.start),
            "end": clock_of(self.end),
            "online": self.online,
        }


def read_meetings(
    classes: Iterable[tuple[object, object, object, bool]],
) -> tuple[tuple[Meeting, ...], bool]:
    """The classes, as (day, start, end, online), whose times can be read, in the order of the
    week; and whether those are all there are."""
    found: set[Meeting] = set()
    complete = True
    for raw_day, raw_start, raw_end, online in classes:
        day = _DAY_INDEX.get(str(raw_day or "").strip().upper()[:3])
        start, end = minutes_of(raw_start), minutes_of(raw_end)
        if day is None or start is None or end is None or end <= start:
            complete = False
            continue
        found.add(Meeting(day, start, end, online))
    return tuple(sorted(found)), complete


def read_rows(classes: Iterable[Mapping[str, Any]]) -> tuple[Meeting, ...]:
    """Classes as rows with a "day", a "start" and an "end", as far as their times can be read."""
    rows = ((m["day"], m["start"], m["end"], bool(m.get("online"))) for m in classes)
    return read_meetings(rows)[0]


def clash_days(
    one: Iterable[Mapping[str, Any]], other: Iterable[Mapping[str, Any]]
) -> tuple[str, ...]:
    """The days on which two courses' classes overlap, in the order of the week."""
    theirs = read_rows(other)
    return tuple(
        dict.fromkeys(
            DAYS[m.day] for m in read_rows(one) if any(m.meets(their) for their in theirs)
        )
    )


def held_together(
    one: Iterable[Mapping[str, Any]], other: Iterable[Mapping[str, Any]]
) -> tuple[Meeting, ...]:
    """When classes of both are held: each time from the later start to the earlier end."""
    theirs = read_rows(other)
    shared = {
        Meeting(m.day, max(m.start, their.start), min(m.end, their.end))
        for m in read_rows(one)
        for their in theirs
        if m.meets(their)
    }
    return tuple(sorted(shared))


def in_week_order(classes: Iterable[_Row]) -> list[_Row]:
    """Classes as rows with a "day" and a "start", in the order of the week. One on a day that is
    none comes last."""
    return sorted(
        classes, key=lambda row: (_DAY_INDEX.get(str(row["day"]), len(DAYS)), row["start"])
    )


class TimedSection:
    """What every kind of section has here: its classes, and what follows from them.

    A kind of section is a frozen dataclass with at least these fields.
    """

    id: int
    course: str
    label: str
    #: Its classes in the order of the week, as far as their times can be read.
    meetings: tuple[Meeting, ...]
    #: Whether that is every class on its record.
    complete: bool

    @cached_property
    def busy(self) -> int:
        """The five-minute steps of the week it takes, as the bits of one number."""
        bits = 0
        for m in self.meetings:
            first = m.day * _DAY_BITS + m.start // _STEP
            last = m.day * _DAY_BITS + -(-m.end // _STEP)
            bits |= (1 << last) - (1 << first)
        return bits

    @property
    def readable(self) -> bool:
        """Whether its whole week is known. Half a week would be compared as if the other half
        were free; the half that is known still takes its time."""
        return self.complete and bool(self.meetings)

    @property
    def times(self) -> list[dict[str, Any]]:
        return [m.row for m in self.meetings]

    def meets_with(self, others: Iterable[TimedSection]) -> bool:
        """Whether a class of it is held at the same time as one of theirs."""
        return any(self.busy & other.busy for other in others)


@dataclass(frozen=True)
class Section(TimedSection):
    """A section and nothing else about it."""

    id: int
    course: str
    label: str
    meetings: tuple[Meeting, ...]
    complete: bool = True


@dataclass(frozen=True)
class Facts:
    """What a week asks of a student."""

    #: The days with a class on campus.
    days: tuple[int, ...]
    #: Minutes between classes, over the whole week.
    waiting: int
    first: int | None
    last: int | None

    @property
    def row(self) -> dict[str, Any]:
        """The numbers as every page about a timetable names them."""
        return {
            "days_on_campus": len(self.days),
            "earliest_start": None if self.first is None else clock_of(self.first),
            "latest_end": None if self.last is None else clock_of(self.last),
            "idle_minutes": self.waiting,
        }


def facts_of(sections: Iterable[TimedSection]) -> Facts:
    return facts_of_meetings(m for section in sections for m in section.meetings)


def facts_of_meetings(meetings: Iterable[Meeting]) -> Facts:
    by_day: dict[int, list[tuple[int, int]]] = {}
    for m in meetings:
        if not m.online:
            by_day.setdefault(m.day, []).append((m.start, m.end))
    waiting = 0
    for classes in by_day.values():
        classes.sort()
        for before, after in zip(classes, classes[1:], strict=False):
            waiting += max(0, after[0] - before[1])
    everything = [entry for classes in by_day.values() for entry in classes]
    return Facts(
        days=tuple(sorted(by_day)),
        waiting=waiting,
        first=min((start for start, _end in everything), default=None),
        last=max((end for _start, end in everything), default=None),
    )
