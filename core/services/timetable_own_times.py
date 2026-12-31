"""A class's own time: a few minutes off its regular slot (owner, 2026-12-27).

The grid's columns are the only times the engines place a class at. A user may
start one class a little earlier or later. It ends as much earlier or later, so
it keeps its length, and with it its kind (lecture or lab) and the kind of room
it needs. ``start_time`` and ``end_time`` are its real time, as for every other
class: the students' seating, every clash and the Excel files count on it with
nothing added here. Two texts on the placement remember where it belongs:

``own_start``
    the start the user gave it (``07:50``);
``regular_start``
    the start of its column (``08:00``).

They count only while the class starts at ``own_start`` and no column of its
kind does (:meth:`Columns.regular_times`). So code that moves a class needs to
know nothing about them: put elsewhere, it is a regular class at once, and
undoing that move gives it its own time again.

What the column is for:

- the pages draw the class in it, with its real time on it, and not in the "Off
  grid" list. The Excel files draw it by its real time (ADR-026);
- a move starts from it, and a blocked cell or an evening window is found by it;
- :func:`put_back_unlocked`: an optimiser run starts by putting every own time
  that no lock keeps back in its column, so the engines get the board they would
  have had.

No engine and no seating code reads either text
(``tests/test_timetable_own_times.py`` guards it).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from django.db import transaction

from core.models import SectionPlacement
from core.services.timetable_edit_values import ImpossibleValue, meeting_slot, stepped_start
from core.services.timetable_slot_config import (
    GRID_DAYS,
    _hhmm,
    _minutes,
    effective_lab_slots,
    effective_lecture_slots,
    is_lab_meeting,
    offered_move_columns,
)

#: The midday break: the regular columns are chosen so that no class starts in it.
BREAK = ("11:30", "13:00")

_STATE_FIELDS = ("start_time", "end_time", "own_start", "regular_start", "is_locked")


class ClassLocked(ValueError):
    """A lock keeps the class's time."""


def _at(time: object) -> int:
    return _minutes(time) or 0


def _length(placement: Any) -> int:
    return _at(placement.end_time) - _at(placement.start_time)


def _end(placement: Any, start: str) -> str:
    """When a class of this length ends if it starts at ``start``."""
    end = _at(start) + _length(placement)
    return f"{end // 60:02d}:{end % 60:02d}"


def _starts(columns: Iterable[dict]) -> list[str]:
    return [start for start in (_hhmm(column.get("start")) for column in columns) if start]


@dataclass(frozen=True)
class Columns:
    """A scenario's columns, and which of them a class is in. A class is a
    ``SectionPlacement``, or anything with its times and its two texts."""

    lecture: list[dict]
    lab: list[dict]

    @classmethod
    def of(cls, scenario: Any) -> Columns:
        return cls(effective_lecture_slots(scenario), effective_lab_slots(scenario))

    def regular_times(self, placement: Any) -> tuple[str, str] | None:
        """The start and end a class with its own time has in its column; None for
        any other class: one that never had one, was moved since, stands at a time
        that is a column now, or whose column has gone."""
        own, regular = placement.own_start, placement.regular_start
        if not own or own != _hhmm(placement.start_time):
            return None
        starts = _starts(self._kind(placement))
        if own in starts or regular not in starts:
            return None
        return regular, _end(placement, regular)

    def times(self, placement: Any) -> tuple[str, str]:
        """The start and end that say which column a class is in."""
        return self.regular_times(placement) or (placement.start_time, placement.end_time)

    def home(self, placement: Any, start: str) -> str:
        """The column of a class that would start at ``start``, by its start; ""
        when that is itself a column's start, or no column can take the class.

        The column it is in now while at least half of the class stays within it,
        else the one that starts nearest (the earlier of two as near). Only a
        column that a manual move could offer it (``offered_move_columns``).
        """
        kind = self._kind(placement)
        if start in _starts(kind):
            return ""
        now = _hhmm(self.times(placement)[0]) or ""
        offered = _starts(offered_move_columns(kind, now))
        if now in offered and 2 * abs(_at(start) - _at(now)) <= _length(placement):
            return now
        return min(offered, key=lambda column: (abs(_at(column) - _at(start)), column), default="")

    def _kind(self, placement: Any) -> list[dict]:
        is_lab = is_lab_meeting(placement.start_time, placement.end_time)
        return self.lab if is_lab else self.lecture


def grid_times(placement: SectionPlacement) -> tuple[str, str]:
    """:meth:`Columns.times` of one class. Reads nothing for a class that never had
    its own time."""
    if not placement.own_start:
        return placement.start_time, placement.end_time
    return Columns.of(placement.board.scenario).times(placement)


@dataclass(frozen=True)
class NewTime:
    """One class, every copy of it in the scenario, and the time it gets."""

    rows: tuple[SectionPlacement, ...]
    start: str
    end: str
    #: The start of its column; "" when ``start`` is a column's own.
    regular_start: str


@dataclass(frozen=True)
class TimeChange:
    """What a change of time does: the classes that get it, in week order, and
    the section's classes at that time that a lock keeps."""

    classes: tuple[NewTime, ...]
    locked: tuple[SectionPlacement, ...]

    @property
    def rows(self) -> list[SectionPlacement]:
        return [row for one in self.classes for row in one.rows]

    def by_placement(self) -> dict[int, NewTime]:
        return {row.pk: one for one in self.classes for row in one.rows}


def plan_change(
    anchor: SectionPlacement, start: object, *, whole_section: bool = False
) -> TimeChange:
    """The classes that would start at ``start``, each with its end and column.

    The anchor's class or, with ``whole_section``, every class of its section that
    has the anchor's time and column now (its Sunday and its Tuesday). A class on
    several boards of the scenario is one class: all its copies change. One with a
    locked copy keeps its time: :class:`ClassLocked` for the anchor's, listed for
    another. A start no class can have is ``ImpossibleValue``. Reads only.
    """
    new_start = stepped_start(start)
    columns = Columns.of(anchor.board.scenario)
    classes: dict[tuple[str, str, str], list[SectionPlacement]] = {}
    for row in (
        SectionPlacement.objects.filter(
            term_section_id=anchor.term_section_id, board__scenario_id=anchor.board.scenario_id
        )
        .select_related("board", "term_section")
        .order_by("board__display_order", "board_id", "id")
    ):
        classes.setdefault((row.day, row.start_time, row.end_time), []).append(row)
    mine = (anchor.day, anchor.start_time, anchor.end_time)
    if mine not in classes:
        raise SectionPlacement.DoesNotExist
    column = columns.times(anchor)
    chosen = [mine]
    if whole_section:
        chosen = [
            key
            for key, rows in classes.items()
            if key[1:] == mine[1:] and columns.times(rows[0]) == column
        ]
        chosen.sort(key=lambda key: GRID_DAYS.index(key[0]) if key[0] in GRID_DAYS else 9)
    planned: list[NewTime] = []
    locked: list[SectionPlacement] = []
    for key in chosen:
        rows = classes[key]
        if any(row.is_locked for row in rows):
            if key == mine:
                raise ClassLocked
            locked.append(rows[0])
            continue
        _day, first, last = meeting_slot(key[0], new_start, _end(rows[0], new_start))
        planned.append(NewTime(tuple(rows), first, last, columns.home(rows[0], first)))
    return TimeChange(tuple(planned), tuple(locked))


def preview_change(anchor: SectionPlacement, change: TimeChange) -> dict[str, Any]:
    """What a change of time would do, before it is saved: reads only.

    Each class with its time now and then, the regular time it would belong to
    (None when the new one is regular), the clashes it gets (``new``), loses
    (``gone``) and keeps (``staying``, their counts), and whether another class of
    its section starts then already (``own_section_meeting``: the change would be
    refused). ``moves``: every copy that changes, as ``student-outcome-candidates``
    takes them for the students' numbers. ``in_break``: the midday break (its start
    and end) when a class would start in it and none of the timetable's columns does.
    """
    from core.services.timetable_workspace import preview_placement_slot_candidates

    classes = []
    for one in change.classes:
        row = next((copy for copy in one.rows if copy.board_id == anchor.board_id), one.rows[0])
        judged = preview_placement_slot_candidates(row.pk, include_verdict=True, change=change)
        regular = one.regular_start
        classes.append(
            {
                "placement_id": row.pk,
                "day": row.day,
                "start": row.start_time,
                "end": row.end_time,
                "new_start": one.start,
                "new_end": one.end,
                "regular_slot": {"start": regular, "end": _end(row, regular)} if regular else None,
                **judged["change"],
            }
        )
    columns = Columns.of(anchor.board.scenario)
    in_break = any(_in_break(one.start) for one in change.classes) and not any(
        map(_in_break, _starts([*columns.lecture, *columns.lab]))
    )
    return {
        "classes": classes,
        "locked": [{"day": row.day, "start": row.start_time} for row in change.locked],
        "moves": [
            {"placement_id": row.pk, "day": row.day, "start": one.start, "end": one.end}
            for one in change.classes
            for row in one.rows
        ],
        "in_break": BREAK if in_break else None,
    }


def _in_break(start: str) -> bool:
    return BREAK[0] <= start < BREAK[1]


def class_state(row: SectionPlacement) -> dict[str, Any]:
    """What a change of time may alter in one placement, for an exact way back."""
    return {"placement_id": row.pk, **{name: getattr(row, name) for name in _STATE_FIELDS}}


def write_change(change: TimeChange, *, lock: bool = False) -> list[dict[str, Any]]:
    """Give the classes their new time; ``lock`` also locks them. Returns the state
    each placement had, for :func:`restore`."""
    before = [class_state(row) for row in change.rows]
    with transaction.atomic():
        for one in change.classes:
            for row in one.rows:
                row.start_time, row.end_time = one.start, one.end
                row.own_start = one.start if one.regular_start else ""
                row.regular_start = one.regular_start
                row.is_locked = row.is_locked or lock
                row.save(update_fields=[*_STATE_FIELDS, "updated_at"])
    return before


def restore(
    anchor: SectionPlacement, states: Iterable[Mapping[str, Any]], *, override: bool = False
) -> list[SectionPlacement]:
    """Put classes of the anchor's section back in the states (:func:`class_state`)
    they had before a change of time, or after it: undo and redo. ``override``: the
    change itself had locked them; otherwise a lock put since then keeps the class
    (:class:`ClassLocked`)."""
    rows = []
    with transaction.atomic():
        for state in states:
            row = SectionPlacement.objects.select_related("board__scenario", "term_section").get(
                pk=state["placement_id"],
                term_section_id=anchor.term_section_id,
                board__scenario_id=anchor.board.scenario_id,
            )
            if row.is_locked and not override:
                raise ClassLocked
            _day, row.start_time, row.end_time = meeting_slot(
                row.day, state["start_time"], state["end_time"]
            )
            row.own_start = stored_start(state["own_start"])
            row.regular_start = stored_start(state["regular_start"])
            row.is_locked = state["is_locked"] is True
            row.save(update_fields=[*_STATE_FIELDS, "updated_at"])
            rows.append(row)
    return rows


def stored_start(value: object) -> str:
    """One of the two texts as a page sends it back: ``HH:MM``, or empty."""
    text = str(value or "")
    if text and _hhmm(text) != text:
        raise ImpossibleValue("This is not a start time a class had. Use HH:MM.")
    return text


def _going_back(scenario_id: int) -> list[tuple[SectionPlacement, tuple[str, str]]]:
    """The placements whose own time no lock keeps, each with its regular times.

    One locked class keeps its whole section's times, as in the engines; a section
    another scenario also places is not this scenario's to change. A class stays
    where it is when another class of its section already starts there that day.
    """
    from core.services.board_ownership import external_shared_section_ids
    from core.services.timetable_board_persistence import locked_physical_section_ids

    marked = list(
        SectionPlacement.objects.filter(board__scenario_id=scenario_id)
        .exclude(own_start="")
        .select_related("board__scenario")
        .order_by("id")
    )
    if not marked:
        return []
    columns = Columns.of(marked[0].board.scenario)
    kept = locked_physical_section_ids(scenario_id) | external_shared_section_ids(scenario_id)
    taken = set(
        SectionPlacement.objects.filter(
            board__scenario_id=scenario_id,
            term_section_id__in={row.term_section_id for row in marked},
        ).values_list("board_id", "term_section_id", "day", "start_time")
    )
    going = []
    for row in marked:
        regular = columns.regular_times(row)
        if regular is None or row.term_section_id in kept:
            continue
        there = (row.board_id, row.term_section_id, row.day, regular[0])
        if there in taken:
            continue
        taken.add(there)
        going.append((row, regular))
    return going


def _classes(rows: Iterable[SectionPlacement]) -> int:
    """How many classes the placements are: a copy on another board is no other class."""
    return len({(row.term_section_id, row.day, row.start_time) for row in rows})


def going_back_ids(scenario_id: int) -> frozenset[int]:
    """The placements an optimiser run would put back (:func:`put_back_unlocked`)."""
    return frozenset(row.pk for row, _regular in _going_back(scenario_id))


def unlocked_count(scenario_id: int) -> int:
    """How many classes an optimiser run would put back (:func:`put_back_unlocked`):
    the pages say it before they start one."""
    return _classes(row for row, _regular in _going_back(scenario_id))


def put_back_unlocked(scenario_id: int) -> int:
    """Put every own time that no lock keeps back in its column, before an
    optimiser run (:func:`_going_back`). Returns how many classes went back. A
    class keeps its room: the run gives rooms as it always does.
    """
    with transaction.atomic():
        going = _going_back(scenario_id)
        count = _classes(row for row, _regular in going)
        for row, regular in going:
            row.start_time, row.end_time = regular
            row.own_start = row.regular_start = ""
            row.save(update_fields=[*_STATE_FIELDS, "updated_at"])
        return count
