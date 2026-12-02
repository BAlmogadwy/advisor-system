"""Programme lanes by hand: the lane the user puts a section in, on one board.

Display only (owner 2026-12-01: "never change the optimiser or the planner,
it's only display"). This module is the one writer of
``BoardSectionArrangement``. The board's lanes (``timetable_board_lanes``)
read it and a scenario copy carries it. Nothing in Generate, Optimise,
seating, the scheduler, the planner or the exports names either
(``tests/test_timetable_board_arrangement.py`` pins that), so a section put in
a lane by hand is seated, scored and exported exactly as before.
"""

from __future__ import annotations

from dataclasses import dataclass

from django.db import transaction

from core.models import BoardSectionArrangement, DeliveryBoard, TermSection, TimetableScenario
from core.services.section_programme_preference import allowed_programmes, normalise_programme
from core.services.timetable_board_lanes import SHARED


def section_key(section: TermSection) -> tuple[str, str]:
    """The key a section is arranged by: its course and its number, as the
    lanes read a placed section (``build_board_lanes``)."""
    return (str(section.course_key or section.course_code or ""), str(section.section or ""))


def allowed_lanes(scenario: TimetableScenario) -> list[str]:
    """The lanes a section of ``scenario`` may be put in by hand: the
    programmes a section may be marked for (``allowed_programmes``), then
    Shared. "" (automatic) is always allowed besides."""
    return [*allowed_programmes(scenario), SHARED]


#: The most groups a lane may be split into by hand (a bound, not a goal).
MAX_GROUP = 30


@dataclass(frozen=True)
class LaneChange:
    """What a hand placement did: the lane before and after ("" =
    automatic), and whether anything was written."""

    before: str
    after: str
    changed: bool
    #: The group it was pinned to before (a lane put by hand clears it).
    group_before: int | None = None


def set_section_lane(board: DeliveryBoard, section: TermSection, lane: object) -> LaneChange:
    """Put ``section`` in ``lane`` on ``board``, or back to automatic ("").

    Raises ``ValueError`` for a lane that is not a string or not one of
    ``allowed_lanes(board.scenario)``. The caller checks that the section is
    on the board and that the scenario may change. Writes only this table:
    no section, placement, seating or scenario row is touched.
    """
    if not isinstance(lane, str):
        raise ValueError("lane must be a string")
    wanted = normalise_programme(lane)
    if wanted and wanted not in allowed_lanes(board.scenario):
        raise ValueError(f"lane {wanted!r} is not one of this scenario's lanes")
    course_key, label = section_key(section)
    with transaction.atomic():
        row = (
            BoardSectionArrangement.objects.select_for_update()
            .filter(board=board, course_key=course_key, section_label=label)
            .first()
        )
        before = row.lane if row is not None else ""
        group_before = row.group_no if row is not None else None
        if before == wanted:
            return LaneChange(before, wanted, False, group_before)
        # Group numbers belong to one lane: a lane put by hand (or given back
        # to the rule) clears the section's group pin.
        if not wanted:
            BoardSectionArrangement.objects.filter(pk=row.pk).delete()
        else:
            # A first placement made by two requests at once: get_or_create
            # inside takes the row the other one made (a savepoint keeps this
            # transaction).
            BoardSectionArrangement.objects.update_or_create(
                board=board,
                course_key=course_key,
                section_label=label,
                defaults={"lane": wanted, "group_no": None},
            )
    return LaneChange(before, wanted, True, group_before)


@dataclass(frozen=True)
class GroupChange:
    """What pinning one section's group did: the group before and after
    (None = the lane's packing decides), and whether anything was written."""

    term_section_id: int
    before: int | None
    after: int | None
    changed: bool


def set_section_groups(
    board: DeliveryBoard, assignments: list[tuple[TermSection, object]]
) -> list[GroupChange]:
    """Pin each section to its group of its lane on ``board`` (1 = G1), or
    back to the lane's own packing (None): all of them, or none.

    Raises ``ValueError`` for a group that is not None or a whole number from
    1 to ``MAX_GROUP``. The caller checks that every section is on the board.
    A row that would say nothing (automatic lane, automatic group) goes.
    """
    for _section, group in assignments:
        if group is not None and (
            isinstance(group, bool) or not isinstance(group, int) or not 1 <= group <= MAX_GROUP
        ):
            raise ValueError(f"group must be None or 1..{MAX_GROUP}")
    changes: list[GroupChange] = []
    with transaction.atomic():
        for section, group in assignments:
            course_key, label = section_key(section)
            row = (
                BoardSectionArrangement.objects.select_for_update()
                .filter(board=board, course_key=course_key, section_label=label)
                .first()
            )
            before = row.group_no if row is not None else None
            if before == group:
                changes.append(GroupChange(section.id, before, group, False))
                continue
            if group is None and not row.lane:
                BoardSectionArrangement.objects.filter(pk=row.pk).delete()
            else:
                BoardSectionArrangement.objects.update_or_create(
                    board=board,
                    course_key=course_key,
                    section_label=label,
                    defaults={"group_no": group},
                )
            changes.append(GroupChange(section.id, before, group, True))
    return changes
