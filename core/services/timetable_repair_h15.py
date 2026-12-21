"""The publish check's overlap rule (H15) for a repair's move set.

The repair's hard filter judged a student overlap by ``validate_placement``'s
older rule: critical once the two courses share HARD_OVERLAP_THRESHOLD
students. The publish check (``detect_board_conflicts``) judges differently:

* such an overlap blocks only when no clash-free pair of the two courses'
  sections is left (``_h15_blocked_students``): while one pair fits, the
  shared students take that pair. The older rule threw such times away
  before the student solver could look at them (AI352, 2026-12-20: 9 of 30
  times);
* a move can also turn an overlap it does not touch critical, by taking away
  the last clash-free pair of two courses (an H15 effect), which the older
  rule never saw.

:class:`RepairH15Judge` answers both for a move set, so the repair rejects
what the publish check would block and leaves the rest to the student solver
(owner, 2026-12-20). It reads the scenario's placements and course demand
once, when first asked; one judge serves every candidate of an analysis.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from core.models import SectionPlacement
from core.services.student_helpers import normalize_code
from core.services.timetable_overlap import HARD_OVERLAP_THRESHOLD, build_course_students_map
from core.services.timetable_workspace import _h15_blocked_students, _time_mask

H15_EFFECT_CODE = "H15_OVERLAP_EFFECT"
_EFFECT_PAIR_LIMIT = 5  # overlap pairs listed per effect; the count covers all


@dataclass(frozen=True)
class _Meeting:
    placement_id: int
    section_id: int
    board_id: int
    mask: int
    label: str
    when: str


def move_masks(moves: Iterable[Mapping[str, Any]]) -> dict[int, int]:
    """``{placement_id: weekly mask}`` of a move set's new times."""
    masks: dict[int, int] = {}
    for move in moves:
        try:
            placement_id = int(move.get("placement_id") or 0)
        except (TypeError, ValueError):
            continue
        if placement_id:
            masks[placement_id] = _time_mask(
                str(move.get("day") or ""),
                str(move.get("start") or move.get("start_time") or ""),
                str(move.get("end") or move.get("end_time") or ""),
            )
    return masks


class RepairH15Judge:
    """H15 for move sets in one scenario.

    ``ignored_section_ids`` are the sections the analysis's planning scope
    ignores overlaps with (``ignore_overlap_term_section_ids``), as
    ``validate_placement`` does for the direct overlaps.
    """

    def __init__(self, scenario_id: int, *, ignored_section_ids: Iterable[int] = ()) -> None:
        self.scenario_id = int(scenario_id)
        self.ignored_section_ids = frozenset(int(value) for value in ignored_section_ids)
        self._loaded = False
        self._course_of: dict[int, str] = {}
        self._meetings: dict[str, list[_Meeting]] = {}
        self._students: dict[str, set[int]] = {}
        self._shared: dict[tuple[str, str], int] = {}
        self._before: dict[str, list[int]] = {}

    def _load(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        rows = SectionPlacement.objects.filter(board__scenario_id=self.scenario_id).values_list(
            "id",
            "term_section_id",
            "board_id",
            "term_section__course_key",
            "term_section__course_code",
            "term_section__section",
            "day",
            "start_time",
            "end_time",
        )
        raw_keys: set[str] = set()
        for placement_id, section_id, board_id, key, code, section, day, start, end in rows:
            raw = str(key or code or "")
            course = normalize_code(raw)
            if not course:
                continue
            raw_keys.add(raw)
            self._course_of[int(placement_id)] = course
            self._meetings.setdefault(course, []).append(
                _Meeting(
                    placement_id=int(placement_id),
                    section_id=int(section_id),
                    board_id=int(board_id),
                    mask=_time_mask(day, start, end),
                    label=f"{code}-{section}",
                    when=f"{day} {start}-{end}",
                )
            )
        self._students = build_course_students_map(self.scenario_id, raw_keys) if raw_keys else {}

    def course_of(self, placement_id: Any) -> str | None:
        self._load()
        try:
            return self._course_of.get(int(placement_id))
        except (TypeError, ValueError):
            return None

    def shared(self, course_a: str, course_b: str) -> int:
        """How many students need both courses (the scenario's demand)."""
        self._load()
        key = (course_a, course_b) if course_a <= course_b else (course_b, course_a)
        if key not in self._shared:
            self._shared[key] = len(
                self._students.get(course_a, set()) & self._students.get(course_b, set())
            )
        return self._shared[key]

    def section_masks(self, course: str, moved: Mapping[int, int]) -> list[int]:
        """The course's section masks as the publish check builds them
        (``_placed_section_masks``), with ``moved`` placements at their new masks."""
        self._load()
        touched = any(self._course_of.get(placement_id) == course for placement_id in moved)
        if not touched and course in self._before:
            return self._before[course]
        sections: dict[int, int] = {}
        for meeting in self._meetings.get(course, ()):
            mask = moved.get(meeting.placement_id, meeting.mask) if touched else meeting.mask
            sections[meeting.section_id] = sections.get(meeting.section_id, 0) | mask
        masks = [mask for mask in sections.values() if mask]
        if not touched:
            self._before[course] = masks
        return masks

    def rejudge_overlaps(
        self,
        placement_id: int,
        overlaps: list[dict[str, Any]],
        moved: Mapping[int, int],
    ) -> list[dict[str, Any]]:
        """``validate_placement``'s overlap rows of one moved meeting, each
        cross-course critical row judged again by H15 after the whole move:
        a warning while a clash-free pair of the two courses is left.

        A same-course row (``shared_students`` None) and a row whose course
        is unknown keep their severity.
        """
        course_a = self.course_of(placement_id)
        judged: list[dict[str, Any]] = []
        for row in overlaps:
            shared = row.get("shared_students")
            course_b = self.course_of(row.get("id")) if shared is not None else None
            if row.get("severity") != "critical" or course_a is None or course_b is None:
                judged.append(row)
                continue
            blocked = _h15_blocked_students(
                int(shared),
                self.section_masks(course_a, moved),
                self.section_masks(course_b, moved),
            )
            judged.append(
                {
                    **row,
                    "blocked_students": blocked,
                    "severity": "critical" if blocked >= HARD_OVERLAP_THRESHOLD else "warning",
                }
            )
        return judged

    def effect_rejections(self, moved: Mapping[int, int]) -> list[dict[str, Any]]:
        """The overlaps the move does not touch that it turns critical.

        For each course of a moved meeting and each other course sharing at
        least HARD_OVERLAP_THRESHOLD students: a clash-free pair of their
        sections existed before the move and none is left after it, and some
        unmoved meetings of the two courses overlap on one board -- the publish
        check would now call that overlap critical. A moved meeting's own
        overlaps are the direct rows (:meth:`rejudge_overlaps`), not effects.
        """
        self._load()
        rejections: list[dict[str, Any]] = []
        moved_courses = sorted(
            {course for placement_id in moved if (course := self._course_of.get(placement_id))}
        )
        for course_a in moved_courses:
            after_a = self.section_masks(course_a, moved)
            before_a = self.section_masks(course_a, {})
            meetings_a = [
                meeting
                for meeting in self._meetings.get(course_a, ())
                if meeting.placement_id not in moved
                and meeting.section_id not in self.ignored_section_ids
            ]
            for course_b in sorted(self._meetings):
                if course_b == course_a:
                    continue
                shared = self.shared(course_a, course_b)
                if shared < HARD_OVERLAP_THRESHOLD:
                    continue
                if (
                    _h15_blocked_students(shared, after_a, self.section_masks(course_b, moved))
                    < HARD_OVERLAP_THRESHOLD
                ):
                    continue
                if (
                    _h15_blocked_students(shared, before_a, self.section_masks(course_b, {}))
                    >= HARD_OVERLAP_THRESHOLD
                ):
                    continue  # critical before the move already: not its doing
                pairs = [
                    (meeting_a, meeting_b)
                    for meeting_a in meetings_a
                    for meeting_b in self._meetings[course_b]
                    if meeting_b.placement_id not in moved
                    and meeting_b.section_id not in self.ignored_section_ids
                    and meeting_a.board_id == meeting_b.board_id
                    and meeting_a.mask & meeting_b.mask
                ]
                if not pairs:
                    continue
                rejections.append(
                    {
                        "code": H15_EFFECT_CODE,
                        "message": (
                            f"The move leaves {shared} students who need both courses no "
                            "clash-free pair of sections, so an overlap it does not touch "
                            "becomes critical"
                        ),
                        "details": {
                            "course_keys": [course_a, course_b],
                            "shared_students": shared,
                            "overlap_count": len(pairs),
                            "overlaps": [
                                {
                                    "ids": [meeting_a.placement_id, meeting_b.placement_id],
                                    "sections": [meeting_a.label, meeting_b.label],
                                    "detail": f"{meeting_a.when} vs {meeting_b.when}",
                                }
                                for meeting_a, meeting_b in pairs[:_EFFECT_PAIR_LIMIT]
                            ],
                        },
                    }
                )
        return rejections
