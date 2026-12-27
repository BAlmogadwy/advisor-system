"""The values a manual timetable edit may store.

A manual edit is never refused for a clash (the owner's rule): it is saved and
shown. Only a value no class can have is refused: a day the grid does not have,
a time no clock shows, an end that is not after its start, a number of seats
that is not one, a text no label or room code is as long as. Every reader of a
saved class (the grid, the checks, the quality panel, the Excel files) counts
on that.

The days and the time format are the grid's own (``timetable_slot_config``), so
any cell a page draws can be sent. A time is stored as ``HH:MM``.
"""

from __future__ import annotations

import json
from collections.abc import Collection, Mapping
from typing import Any

from core.services.timetable_slot_config import GRID_DAYS, _hhmm

MIN_CAPACITY = 1
MAX_CAPACITY = 1000
#: The label and room columns have no length of their own: this is the limit
#: the section budget sets for a course code.
MAX_TEXT_LENGTH = 100
#: The students' seating counts a week in steps of five minutes (07:53 would be
#: read as 07:50), so a start the user types is on one.
STEP_MINUTES = 5
_SHOWN_LENGTH = 40


class ImpossibleValue(ValueError):
    """A value no class can have. The message names it and says what is allowed."""


def _shown(value: object) -> str:
    """The value as the request wrote it, cut to what a message can carry."""
    if isinstance(value, str) and len(value) > _SHOWN_LENGTH:
        value = f"{value[:_SHOWN_LENGTH]}…"
    text = json.dumps(value, ensure_ascii=False, default=str)
    return text if len(text) <= 2 * _SHOWN_LENGTH else f"{text[:_SHOWN_LENGTH]}…"


def _no_day(value: object) -> ImpossibleValue:
    return ImpossibleValue(
        f"The day {_shown(value)} is not on the timetable. Use one of {', '.join(GRID_DAYS)}."
    )


def _no_time(name: str, value: object) -> ImpossibleValue:
    return ImpossibleValue(
        f"The {name} time {_shown(value)} is not a time of day. Use HH:MM, from 00:00 to 23:59."
    )


def not_an_id(name: str, value: object) -> ImpossibleValue:
    return ImpossibleValue(f"{name} {_shown(value)} is not an id. Use a whole number above 0.")


def not_a_meeting(value: object) -> ImpossibleValue:
    return ImpossibleValue(
        f"{_shown(value)} is not a meeting. Each one needs day, start_time and end_time."
    )


def meeting_slot(day: object, start: object, end: object) -> tuple[str, str, str]:
    """A meeting's day, start and end as they are stored (``SUN``, ``HH:MM``)."""
    stored_day = str(day).strip().upper()
    if stored_day not in GRID_DAYS:
        raise _no_day(day)
    stored_start, stored_end = _hhmm(start), _hhmm(end)
    if stored_start is None:
        raise _no_time("start", start)
    if stored_end is None:
        raise _no_time("end", end)
    if stored_end <= stored_start:
        raise ImpossibleValue(
            f"A class from {stored_start} to {stored_end} is not possible. "
            "The end must be later than the start."
        )
    return stored_day, stored_start, stored_end


def stepped_start(value: object) -> str:
    """The start a user gives one class (``timetable_own_times``), as it is stored."""
    start = _hhmm(value)
    if start is None:
        raise _no_time("start", value)
    if int(start[-2:]) % STEP_MINUTES:
        raise ImpossibleValue(
            f"The start time {start} is not possible. Use a time that ends in 0 or 5: "
            "the students' seating counts in steps of five minutes."
        )
    return start


def check_blocked_cell(day: str, start: str, column_starts: Collection[str]) -> None:
    """Refuse to block a cell no board can have.

    A blocked cell is matched by its own text (``blocked_slot_keys``), so it is
    stored as sent: the start is a column's start as the scenario stores it, or
    a plain ``HH:MM`` (an English column is not one of the scenario's).
    """
    if day not in GRID_DAYS:
        raise _no_day(day)
    if start not in column_starts and _hhmm(start) != start:
        raise _no_time("start", start)


def seat_count(value: object) -> int:
    """A new section's number of seats."""
    try:
        number = int(str(value))
    except ValueError:
        number = 0
    if not MIN_CAPACITY <= number <= MAX_CAPACITY:
        raise ImpossibleValue(
            f"The capacity {_shown(value)} is not possible. "
            f"Use a whole number from {MIN_CAPACITY} to {MAX_CAPACITY}."
        )
    return number


def check_text(name: str, value: object) -> None:
    if len(str(value or "").strip()) > MAX_TEXT_LENGTH:
        raise ImpossibleValue(
            f"The {name} {_shown(value)} is too long. Use at most {MAX_TEXT_LENGTH} characters."
        )


def check_rooms(payload: Mapping[str, Any]) -> None:
    """The room of an edit, and of every row in its ``meetings`` or ``placements``."""
    rows: list[Any] = [payload]
    for name in ("meetings", "placements"):
        listed = payload.get(name)
        if isinstance(listed, list):
            rows += listed
    for row in rows:
        if isinstance(row, Mapping):
            check_text("room", row.get("room"))
