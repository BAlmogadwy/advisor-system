"""The same-time rule (``TIMETABLE_SAME_TIME_TEACHERS``) for a repair's move set.

Which sections of a course without a teacher are supposed to share one depends on
all the classes of the course. ``validate_placement`` looks at one class at its new
time with the section's other classes where they are now: for a move of two classes
that is a week nobody will ever see. Judged so, a move could leave a clash the board
shows and the publish check refuses, and a clean one could be refused.

:class:`RepairSameTimeJudge` asks the rule once for the whole move set, every class at
its new time. The analysis, approve and apply judge a move set in one place
(``_hard_feasibility_rejections_for_move_set``), so all three judge alike.
"""

from __future__ import annotations

import copy
from collections import defaultdict
from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING, Any

from core.models import SectionPlacement
from core.services.timetable_workspace import (
    _pair_overlaps,
    _pairs_at_one_time,
    _section_key_of,
    _week_span,
    course_classes,
    course_week_of,
)

if TYPE_CHECKING:
    from core.services.section_teacher_assignment import CourseWeek, SameTimeAnswer


class RepairSameTimeJudge:
    """The rule for move sets in one scenario. A course is read once, when first asked
    about, so one judge serves every candidate of an analysis.

    ``ignored_section_ids`` are the sections the analysis's planning scope ignores
    overlaps with, as ``validate_placement`` does.
    """

    def __init__(self, scenario_id: int, *, ignored_section_ids: Iterable[int] = ()) -> None:
        self.scenario_id = int(scenario_id)
        self.ignored_section_ids = frozenset(int(value) for value in ignored_section_ids)
        self._weeks: dict[str, CourseWeek | None] = {}
        self._classes: dict[str, list[SectionPlacement]] = {}

    def _week(self, placement: SectionPlacement) -> CourseWeek | None:
        """The course of ``placement`` as it stands; None for an English course, whose
        sections may always be at one time."""
        section = placement.term_section
        key = section.course_key or section.course_code
        if key not in self._weeks:
            self._weeks[key] = course_week_of(placement.board, section)
            self._classes[key] = course_classes(self.scenario_id, key)
        return self._weeks[key]

    def one_class(self, placement: SectionPlacement) -> SameTimeAnswer | None:
        """What the check of one class is told: its section may stand beside every
        other one of the course, :meth:`rejections` judges them together."""
        week = self._week(placement)
        return week.unjudged(placement.term_section.section) if week is not None else None

    def rejections(
        self,
        placements_by_id: Mapping[int, SectionPlacement],
        moves: Iterable[Mapping[str, Any]],
    ) -> list[dict[str, Any]]:
        """Why the rule refuses the move set, one reason per course: a moved class
        would stand beside a section of the same person, or the move leaves two
        sections that stand together, on any board, with one supposed teacher. A clash
        of two classes that stay, there before the move, is not its doing."""
        times: dict[int, Mapping[str, Any]] = {}
        moved_of: dict[str, list[SectionPlacement]] = defaultdict(list)
        for move in moves:
            placement = placements_by_id.get(int(move.get("placement_id") or 0))
            week = self._week(placement) if placement is not None else None
            if placement is not None and week is not None:
                times[placement.id] = move
                moved_of[week.course_key].append(placement)
        reasons = []
        for course_key, moved in moved_of.items():
            overlaps = self._overlaps(course_key, moved, times)
            if overlaps:
                reasons.append(
                    {
                        "code": "TIME_OR_INSTRUCTOR_CONFLICT",
                        "message": f"{len(overlaps)} critical timetable issue(s)",
                        "details": {
                            "overlaps": overlaps,
                            "instructor_clashes": [],
                            "placement_id": moved[0].id,
                        },
                    }
                )
        return reasons

    def _overlaps(
        self,
        course_key: str,
        moved: list[SectionPlacement],
        times: Mapping[int, Mapping[str, Any]],
    ) -> list[dict[str, Any]]:
        """The course's clashes once the move set ``times`` (placement id -> move) is
        made, as rows of ``validate_placement``."""
        before = self._weeks[course_key]
        assert before is not None  # rejections() asks only then
        classes = [_once_moved(row, times.get(row.id)) for row in self._classes[course_key]]
        wrong = before.wrong_once(
            {
                label: [
                    _week_span(row.day, row.start_time, row.end_time)
                    for row in classes
                    if row.term_section.section == label
                ]
                for label in {row.term_section.section for row in moved}
            }
        )
        board_id = moved[0].board_id
        met = []
        for a, b, why in _pairs_at_one_time(
            classes, [(*pair, why) for pair, why in sorted(wrong.items())], board_id=board_id
        ):
            pair = (_section_key_of(a.term_section), _section_key_of(b.term_section))
            if self.ignored_section_ids & {a.term_section_id, b.term_section_id}:
                continue
            if a.id not in times and b.id not in times and pair in before.wrong:
                continue
            # The row points at the class that stays.
            met.append((b, a, why) if a.id in times else (a, b, why))
        return _pair_overlaps(met, board_id)


def _once_moved(row: SectionPlacement, move: Mapping[str, Any] | None) -> SectionPlacement:
    """``row`` where ``move`` puts it: a copy, never saved."""
    if move is None:
        return row
    row = copy.copy(row)
    row.day, row.start_time, row.end_time = str(move["day"]), str(move["start"]), str(move["end"])
    return row
