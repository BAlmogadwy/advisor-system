"""Where two boards of one scenario contradict each other.

A section is one class: it cannot meet at one time on one board and at another
time on the next. A room holds one class at a time, whichever boards the two
classes are on. The publish check warns about both and never blocks for them; a
manual move that causes either is saved and shown (the owner's rule;
docs/TIMETABLE-WORKSPACE-UI.md 7.1, no. 3).

Neither rule is this module's own. A section's copies differ when
``timetable_shared_section`` says so, and a room is taken twice when the quality
panel's audit says so (``room_clash_pairs``; online classes and classes that
need no room are not in it), so the publish check and the panel count the same
meetings.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from django.db import transaction

from core.models import DeliveryBoard, SectionPlacement
from core.services.natural_order import natural_key
from core.services.timetable_exact_rooming import MeetingDemand, build_meeting_demands
from core.services.timetable_recovery_rooming import room_clash_pairs
from core.services.timetable_room_audit import actual_rooms
from core.services.timetable_shared_section import analyze_shared_sections
from core.services.timetable_slot_config import GRID_DAYS

logger = logging.getLogger(__name__)

#: How many sections, or rooms, a warning names; ``more`` counts the others.
EXAMPLES = 3


@dataclass(frozen=True)
class BoardWarning:
    """One warning of ``check_publish_readiness``: its text and its item's parts."""

    text: str
    code: str
    count: int
    params: dict[str, Any]


def cross_board_warnings(
    scenario_id: int,
    placements: Sequence[SectionPlacement],
    board_by_id: Mapping[int, DeliveryBoard],
) -> list[BoardWarning]:
    """At most one warning per rule, for the scenario's ``placements``.

    Each is measured in a savepoint, as the English access warning is, and one
    that fails is logged and warns nothing: a warning must never be what stops
    a scenario being checked or published. (Rooms the audit cannot read are
    "not assessed" in the quality panel too.)
    """
    found = []
    for measure in (_section_times, _shared_rooms):
        try:
            with transaction.atomic():
                warning = measure(scenario_id, placements, board_by_id)
        except Exception:
            logger.exception("Could not compare the boards of scenario %s", scenario_id)
            continue
        if warning is not None:
            found.append(warning)
    return found


def _section_times(
    scenario_id: int,
    placements: Sequence[SectionPlacement],
    board_by_id: Mapping[int, DeliveryBoard],
) -> BoardWarning | None:
    """Sections that meet at different days or times on two boards."""
    differing = sorted(
        (s for s in analyze_shared_sections(scenario_id).shared_sections if s.schedule_divergent),
        key=lambda s: (s.course_code, natural_key(s.section), s.term_section_id),
    )
    if not differing:
        return None

    examples: list[dict[str, Any]] = []
    named: list[str] = []
    for shared in differing[:EXAMPLES]:
        boards: list[dict[str, Any]] = []
        on_boards: list[str] = []
        for board in sorted((board_by_id[b] for b in shared.board_ids), key=_board_order):
            meetings = sorted(
                shared.schedule_by_board[board.id], key=lambda m: (_rank(m.day), m.start)
            )
            boards.append(
                {
                    "board_label": board.label,
                    "meetings": [{"day": m.day, "start": m.start, "end": m.end} for m in meetings],
                }
            )
            times = ", ".join(f"{m.day} {m.start}-{m.end}" for m in meetings)
            on_boards.append(f"{board.label}: {times}")
        examples.append(
            {"course_code": shared.course_code, "section": shared.section, "boards": boards}
        )
        named.append(f"{shared.course_code} {shared.section} ({' / '.join(on_boards)})")
    return _warning(
        "cross_board_section_times",
        f"{len(differing)} section{'' if len(differing) == 1 else 's'} at different days or "
        "times on different boards",
        count=len(differing),
        examples=examples,
        named=named,
        more=len(differing) - len(examples),
    )


def _shared_rooms(
    scenario_id: int,
    placements: Sequence[SectionPlacement],
    board_by_id: Mapping[int, DeliveryBoard],
) -> BoardWarning | None:
    """Rooms two boards use at the same time.

    ``count`` is the number of meetings, the unit of the quality panel's
    clashes. Two meetings one board shows in the room together are left out:
    that board's own check already blocks publishing (``board_room_conflicts``).
    """
    by_id = {placement.id: placement for placement in placements}

    def held(meeting: MeetingDemand) -> set[tuple[str, int]]:
        """The rooms the meeting holds, each with a board that shows it there."""
        return {
            (room, by_id[placement_id].board_id)
            for placement_id, room in zip(
                meeting.placement_ids, meeting.incumbent_rooms, strict=True
            )
            if actual_rooms([room])
        }

    clashes = [
        (left, right)
        for left, right in room_clash_pairs(build_meeting_demands(scenario_id))
        if not held(left) & held(right)
    ]
    if not clashes:
        return None
    clashes.sort(
        key=lambda pair: (
            _rank(pair[0].day),
            max(meeting.start_min for meeting in pair),
            [meeting.demand_id for meeting in pair],
        )
    )

    examples: list[dict[str, Any]] = []
    named: list[str] = []
    for left, right in clashes[:EXAMPLES]:
        rooms = {room for room, _board in held(left)} & {room for room, _board in held(right)}
        sides: list[tuple[list[DeliveryBoard], MeetingDemand]] = []
        for meeting in (left, right):
            boards = {board_by_id[b] for room, b in held(meeting) if room in rooms}
            sides.append((sorted(boards, key=_board_order), meeting))
        sections: list[dict[str, Any]] = []
        classes: list[str] = []
        for shown_on, meeting in sorted(sides, key=lambda side: _board_order(side[0][0])):
            section = by_id[meeting.placement_ids[0]].term_section.section
            labels = [board.label for board in shown_on]
            sections.append(
                {"course_code": meeting.course_code, "section": section, "board_labels": labels}
            )
            classes.append(f"{meeting.course_code} {section} on {' + '.join(labels)}")
        room = ", ".join(sorted(rooms))
        # While both classes are in it.
        start = _hhmm(max(left.start_min, right.start_min))
        end = _hhmm(min(left.end_min, right.end_min))
        examples.append(
            {"room": room, "day": left.day, "start": start, "end": end, "sections": sections}
        )
        named.append(f"{room} {left.day} {start}-{end} ({', '.join(classes)})")
    count = len({meeting.demand_id for pair in clashes for meeting in pair})
    return _warning(
        "cross_board_room_conflicts",
        f"{count} meetings in a room also booked on another board at that time",
        count=count,
        examples=examples,
        named=named,
        more=len(clashes) - len(examples),
    )


def _warning(
    code: str,
    what: str,
    *,
    count: int,
    examples: list[dict[str, Any]],
    named: list[str],
    more: int,
) -> BoardWarning:
    """``named`` says the ``examples`` in the text; ``more`` are not in either."""
    text = f"{what}: {'; '.join(named)}" + (f" +{more} more" if more else "")
    return BoardWarning(text, code, count, {"examples": examples, "more": more})


def _board_order(board: DeliveryBoard) -> tuple[int, int]:
    return board.display_order, board.id


def _rank(day: str) -> int:
    return GRID_DAYS.index(day) if day in GRID_DAYS else len(GRID_DAYS)


def _hhmm(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"
