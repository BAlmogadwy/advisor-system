"""The student groups of a timetable, board by board (display only).

The workspace draws every student group as one whole week, as the programme Excel
does (docs/STUDENT-GROUPS.md). :mod:`timetable_student_groups` decides the groups.
This module says which board shows which level, and finds the meetings that board
does not hold itself: a group may use a section of another term's board.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from typing import Any

from core.models import DeliveryBoard, SectionPlacement
from core.services.section_programme_preference import normalise_programme
from core.services.timetable_programme_view import (
    _term_section_course_key,
    get_scenario_programs,
)
from core.services.timetable_student_groups import GroupPlan, LevelGroups, scenario_groups


def _programmes(text: str | None) -> set[str]:
    """The programmes a board lists ("AI,AI2"); empty for a board of any."""
    return {name for name in map(normalise_programme, (text or "").split(",")) if name}


def home_board(
    level: LevelGroups, boards: Sequence[DeliveryBoard], on_board: dict[int, set[int]]
) -> int | None:
    """The board that shows a level: one of its term for its programme, or, for
    boards that name no term, any; of several, the one with most of its sections."""
    sections = {section_id for group in level.groups for section_id in group.section_ids}
    own = [
        board
        for board in boards
        if board.nominal_term == level.term
        and level.program in (_programmes(board.program) or {level.program})
    ]
    held = {board.id: len(sections & on_board[board.id]) for board in own or boards}
    best = max(held, key=held.__getitem__, default=None)  # the first board on a tie
    return best if own or (best is not None and held[best]) else None


def _meeting(placement: SectionPlacement) -> tuple:
    return (
        placement.term_section_id,
        (placement.day or "").upper()[:3],
        placement.start_time,
        placement.end_time,
    )


def _level(level: LevelGroups, sections: dict[int, Any]) -> dict[str, Any]:
    def course(entry) -> dict[str, Any]:
        code, _, name = entry.course_key.partition("::")
        section = sections.get(entry.section_id)
        return {
            "key": entry.course_key,
            "code": code,
            "name": section.course_name if section else name,
            "section_id": entry.section_id,  # None: not placed yet
            "section": section.section if section else None,
            "students": entry.students,
        }

    return {
        "program": level.program,
        "term": level.term,
        "regular": level.regular,
        "limit_course": level.limit_course.partition("::")[0],
        "limit": level.limit,
        "counted_with": [list(key) for key in level.counted_with],
        "groups": [
            {
                "number": group.number,
                "students": group.students,
                "courses": [course(entry) for entry in group.courses],
            }
            for group in level.groups
        ],
    }


def _elsewhere(
    levels: Iterable[LevelGroups], board_id: int, placements: Sequence[SectionPlacement]
) -> list[SectionPlacement]:
    """The meetings of the levels' courses that only other boards hold, each once.

    Of every section, not only the groups' own: a page that keeps its groups
    while the user edits finds their classes, wherever they are by now.
    """
    courses = {c.course_key for level in levels for group in level.groups for c in group.courses}
    seen = {_meeting(p) for p in placements if p.board_id == board_id}
    rows = []
    for placement in placements:
        if (
            _term_section_course_key(placement.term_section) in courses
            and _meeting(placement) not in seen
        ):
            seen.add(_meeting(placement))
            rows.append(placement)
    return rows


def scenario_board_groups(scenario) -> tuple[dict[str, Any], dict[int, list[SectionPlacement]]]:
    """The groups each board of a scenario shows, and each board's meetings from
    other boards, for the caller to describe as it describes its own.

    ``known`` is false when the timetable stores no student demand. ``placed``
    are the sections with a time: the page keeps the groups it draws while the
    user moves a class, and takes new ones when this set changes.
    """
    plan: GroupPlan = scenario_groups(scenario)
    boards = list(DeliveryBoard.objects.filter(scenario=scenario).order_by("display_order", "id"))
    placements = list(
        SectionPlacement.objects.filter(board__scenario=scenario)
        .select_related("term_section", "board")
        .order_by("board__display_order", "id")
    )
    sections = {p.term_section_id: p.term_section for p in placements}
    on_board: dict[int, set[int]] = defaultdict(set)
    for placement in placements:
        on_board[placement.board_id].add(placement.term_section_id)

    shown: dict[int, list[LevelGroups]] = defaultdict(list)
    for level in plan.levels.values():
        board_id = home_board(level, boards, on_board)
        if board_id is not None and level.groups:
            shown[board_id].append(level)
    return (
        {
            "known": plan.known,
            "programmes": list(
                dict.fromkeys(map(normalise_programme, get_scenario_programs(scenario)))
            ),
            "placed": sorted(sections),
            "boards": {
                str(board_id): {"levels": [_level(level, sections) for level in levels]}
                for board_id, levels in shown.items()
            },
        },
        {board_id: _elsewhere(levels, board_id, placements) for board_id, levels in shown.items()},
    )
