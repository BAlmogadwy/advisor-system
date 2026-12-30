"""Sections of one course next to each other in the week: the one home of the rule.

As it always was: no two sections of a course stand at the same time, and they want
to stand back to back. While the same-time rule is in force (a
``timetable_section_holders.holders_scope``), two sections of different people may
stand at one time, and only the sections of one person want to stand back to back.
Every check and price below asks the holders in force; each window therefore says
which section it belongs to (``section_key``, the V2 id ``course_key_label``). A
window without it is judged by the old rule.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from core.services.timetable_course_policy import get_course_meeting_policy
from core.services.timetable_section_holders import (
    DIRECT,
    OVER_NOON,
    SectionHolders,
    belong_together,
    holders_in_force,
    may_meet,
)

SAME_COURSE_BACK_TO_BACK_GRACE_MINUTES = 15
SAME_COURSE_MISSING_ADJACENT_PAIR_PENALTY = 5000
SAME_COURSE_DIFFERENT_DAY_PENALTY = 1000
SAME_COURSE_OVERLAP_PENALTY = 10000
#: Back to back with the noon break between the two: the second choice.
SAME_COURSE_OVER_NOON_PENALTY = 60
DAY_ORDER = {"SUN": 0, "MON": 1, "TUE": 2, "WED": 3, "THU": 4, "FRI": 5, "SAT": 6}


@dataclass(frozen=True)
class SameCourseMeetingWindow:
    course_code: str
    day: Any
    start_min: int
    end_min: int
    section_key: str = ""


def parse_time_to_minutes(value: int | str) -> int:
    if isinstance(value, int):
        return value
    hours, minutes = value.split(":")
    return int(hours) * 60 + int(minutes)


def make_meeting_window(
    course_code: str,
    day: Any,
    start: int | str,
    end: int | str,
    section_key: str = "",
) -> SameCourseMeetingWindow:
    return SameCourseMeetingWindow(
        course_code=course_code,
        day=day,
        start_min=parse_time_to_minutes(start),
        end_min=parse_time_to_minutes(end),
        section_key=section_key,
    )


def meeting_gap_or_overlap(
    left: SameCourseMeetingWindow,
    right: SameCourseMeetingWindow,
) -> int | None:
    """Return same-day idle gap, -1 for overlap, or None for different days."""
    if left.day != right.day:
        return None
    if left.start_min < right.end_min and right.start_min < left.end_min:
        return -1
    return (
        right.start_min - left.end_min
        if left.end_min <= right.start_min
        else left.start_min - right.end_min
    )


def is_back_to_back_gap(gap: int | None) -> bool:
    return gap is not None and 0 <= gap <= SAME_COURSE_BACK_TO_BACK_GRACE_MINUTES


def stand_at_one_time_wrongly(
    left: SameCourseMeetingWindow, right: SameCourseMeetingWindow
) -> bool:
    """Two meetings of two sections of one course that overlap although they may not."""
    return meeting_gap_or_overlap(left, right) == -1 and not may_meet(
        left.section_key, right.section_key
    )


def has_back_to_back_pair(meetings: Sequence[SameCourseMeetingWindow]) -> bool:
    for idx, left in enumerate(meetings):
        for right in meetings[idx + 1 :]:
            if left.course_code != right.course_code:
                continue
            if is_back_to_back_gap(meeting_gap_or_overlap(left, right)):
                return True
    return False


def first_overlapping_same_course_window(
    candidate_meetings: Sequence[SameCourseMeetingWindow],
    existing_meetings: Sequence[SameCourseMeetingWindow],
) -> tuple[SameCourseMeetingWindow, SameCourseMeetingWindow] | None:
    for candidate in candidate_meetings:
        if get_course_meeting_policy(candidate.course_code):
            continue
        for existing in existing_meetings:
            if candidate.course_code != existing.course_code:
                continue
            if stand_at_one_time_wrongly(candidate, existing):
                return candidate, existing
    return None


def has_same_course_overlap(meetings: Sequence[SameCourseMeetingWindow]) -> bool:
    for idx, left in enumerate(meetings):
        if get_course_meeting_policy(left.course_code):
            continue
        for right in meetings[idx + 1 :]:
            if left.course_code != right.course_code:
                continue
            if left.section_key and left.section_key == right.section_key:
                continue
            if stand_at_one_time_wrongly(left, right):
                return True
    return False


def same_course_candidate_penalty(
    candidate_meetings: Sequence[SameCourseMeetingWindow],
    existing_meetings: Sequence[SameCourseMeetingWindow],
) -> int:
    """Penalty for placing a section away from existing same-course sections (with the
    same-time rule: from the sections of the same person)."""
    if not existing_meetings:
        return 0
    if candidate_meetings and get_course_meeting_policy(candidate_meetings[0].course_code):
        return 0
    holders = holders_in_force()
    if holders is not None:
        return _penalty_beside_one_person(candidate_meetings, existing_meetings, holders)

    existing_pair = has_back_to_back_pair(existing_meetings)
    missing_adjacent_meetings = 0
    spread_penalty = 0

    for candidate in candidate_meetings:
        same_course_existing = [
            existing
            for existing in existing_meetings
            if existing.course_code == candidate.course_code
        ]
        if not same_course_existing:
            continue

        gaps = [meeting_gap_or_overlap(candidate, existing) for existing in same_course_existing]
        if any(gap == -1 for gap in gaps):
            spread_penalty += SAME_COURSE_OVERLAP_PENALTY
            continue

        same_day_gaps = [gap for gap in gaps if gap is not None]
        if not same_day_gaps:
            missing_adjacent_meetings += 1
            spread_penalty += SAME_COURSE_DIFFERENT_DAY_PENALTY
            continue

        nearest_gap = min(same_day_gaps)
        if is_back_to_back_gap(nearest_gap):
            continue

        missing_adjacent_meetings += 1
        spread_penalty += _same_day_gap_penalty(nearest_gap)

    if not existing_pair and missing_adjacent_meetings:
        spread_penalty += missing_adjacent_meetings * SAME_COURSE_MISSING_ADJACENT_PAIR_PENALTY
    return spread_penalty


def _penalty_beside_one_person(
    candidate_meetings: Sequence[SameCourseMeetingWindow],
    existing_meetings: Sequence[SameCourseMeetingWindow],
    holders: SectionHolders,
) -> int:
    """``same_course_candidate_penalty`` under the same-time rule: each meeting of the
    section wants to stand right before or after one of the same person's. The first
    pair the person has is worth the most; a third section of theirs asks for less."""
    section = candidate_meetings[0].section_key if candidate_meetings else ""
    theirs = [m for m in existing_meetings if belong_together(section, m.section_key)]
    if not theirs:
        return 0
    nearest = [_nearest(meeting, theirs, holders) for meeting in candidate_meetings]
    missing = sum(1 for _price, adjacent in nearest if not adjacent)
    if any(
        left.section_key != right.section_key and _adjacency(left, right, holders)
        for idx, left in enumerate(theirs)
        for right in theirs[idx + 1 :]
    ):
        missing = 0
    return (
        sum(price for price, _adjacent in nearest)
        + missing * SAME_COURSE_MISSING_ADJACENT_PAIR_PENALTY
    )


def _adjacency(
    left: SameCourseMeetingWindow, right: SameCourseMeetingWindow, holders: SectionHolders
) -> int:
    return holders.meetings_adjacency(
        (left.day, left.start_min, left.end_min), (right.day, right.start_min, right.end_min)
    )


def meeting_distance(
    left: SameCourseMeetingWindow, right: SameCourseMeetingWindow, holders: SectionHolders
) -> tuple[int, bool]:
    """Under the same-time rule: the price of two meetings of one person's sections,
    and whether they stand back to back (free, a little over the noon break)."""
    adjacency = _adjacency(left, right, holders)
    if adjacency == DIRECT:
        return 0, True
    if adjacency == OVER_NOON:
        return SAME_COURSE_OVER_NOON_PENALTY, True
    gap = meeting_gap_or_overlap(left, right)
    if gap is None:
        return SAME_COURSE_DIFFERENT_DAY_PENALTY, False
    if gap == -1:
        return SAME_COURSE_OVERLAP_PENALTY, False
    return _same_day_gap_penalty(gap), False


def _nearest(
    meeting: SameCourseMeetingWindow,
    others: Sequence[SameCourseMeetingWindow],
    holders: SectionHolders,
) -> tuple[int, bool]:
    """:func:`meeting_distance` of ``meeting`` to the nearest of ``others``, one
    back to back before any that is not."""
    return min(
        (meeting_distance(meeting, other, holders) for other in others),
        key=lambda found: (not found[1], found[0]),
    )


@dataclass(frozen=True)
class SectionPairs:
    """How well the sections of one teacher stand back to back, two by two (the
    same-time rule). ``wanted`` counts the classes that want one of the other
    section right before or after them, ``apart`` those of them that have none, and
    ``price`` is what the distances cost (minutes-equivalent)."""

    wanted: int = 0
    apart: int = 0
    price: int = 0


def section_pairs(
    section_meetings_by_course: Mapping[str, Sequence[Sequence[SameCourseMeetingWindow]]],
    holders: SectionHolders,
) -> SectionPairs:
    """:class:`SectionPairs` of a whole board: each person, real or supposed, has the
    sections of a course two by two, as the week shows them best. Two sections of
    different people want nothing from each other."""
    wanted = apart = price = 0
    for code, sections in section_meetings_by_course.items():
        if len(sections) < 2 or get_course_meeting_policy(code):
            continue
        windows = {meetings[0].section_key: meetings for meetings in sections if meetings}
        pairs = holders.two_by_two(
            {
                key: [(m.day, m.start_min, m.end_min) for m in meetings]
                for key, meetings in windows.items()
            }
        )
        for pair in pairs:
            # Counted from the section with fewer classes: the others have no partner.
            shorter, longer = sorted((windows[key] for key in pair), key=len)
            for meeting in shorter:
                cost, adjacent = _nearest(meeting, longer, holders)
                wanted += 1
                apart += not adjacent
                price += cost
    return SectionPairs(wanted, apart, price)


def same_course_section_spread_penalty(
    section_meetings_by_course: Mapping[str, Sequence[Sequence[SameCourseMeetingWindow]]],
) -> int:
    """Penalty for courses whose sections do not form at least one adjacent pair.

    The rule is shared by timetable generation, post-processing, and the
    student-assignment evaluator:

    * one-section courses are neutral
    * two-section courses should be back-to-back
    * three-or-more-section courses should have at least one back-to-back pair

    While the same-time rule is in force, the sections of one person two by two
    instead (:func:`section_pairs`).
    """
    holders = holders_in_force()
    if holders is not None:
        return section_pairs(section_meetings_by_course, holders).price
    total = 0
    for code, sections in section_meetings_by_course.items():
        if get_course_meeting_policy(code):
            continue
        if len(sections) < 2:
            continue

        anchors: list[SameCourseMeetingWindow] = []
        for meetings in sections:
            if not meetings:
                continue
            anchors.append(min(meetings, key=_meeting_sort_key))

        if len(anchors) < 2:
            continue

        has_adjacent_pair = False
        for idx, left in enumerate(anchors):
            for right in anchors[idx + 1 :]:
                gap = meeting_gap_or_overlap(left, right)
                if gap is None:
                    total += SAME_COURSE_DIFFERENT_DAY_PENALTY
                elif gap == -1:
                    total += SAME_COURSE_OVERLAP_PENALTY
                elif is_back_to_back_gap(gap):
                    has_adjacent_pair = True
                else:
                    total += _same_day_gap_penalty(gap)

        if not has_adjacent_pair:
            total += SAME_COURSE_MISSING_ADJACENT_PAIR_PENALTY
    return total


def _same_day_gap_penalty(gap: int) -> int:
    if gap <= 30:
        return 30
    if gap <= 120:
        return 120
    return gap


def same_day_gap_penalty(gap: int) -> int:
    return _same_day_gap_penalty(gap)


def _meeting_sort_key(meeting: SameCourseMeetingWindow) -> tuple[int, int, int, str]:
    if isinstance(meeting.day, int):
        day_index = meeting.day
    else:
        day_index = DAY_ORDER.get(str(meeting.day).upper()[:3], 99)
    return (day_index, meeting.start_min, meeting.end_min, str(meeting.day))
