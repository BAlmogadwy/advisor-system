"""One interval-aware home for the hard scheduling rules.

Historically each optimise stage (greedy, local search, chain search, CP-SAT,
SA) re-implemented the same hard rules, and the copies drifted — most sharply,
instructor-clash keyed on exact ``start_min`` while same-course overlap already
used true interval overlap. So an instructor teaching a 10:30–11:45 lecture and
a 10:45–12:25 lab (overlapping intervals, different starts — the lecture/lab
grids interleave by design) was genuinely double-booked yet invisible to every
clash gate.

This module is the single interval-aware implementation. It is pure — no DB, no
Django models — and operates on the in-memory ``SectionState`` map and the
``{section_id: frozenset[instructor_id]}`` mapping the stages already build.
Each rule offers two forms:

- **whole-board** (``has_*`` / ``count_*``) — for evaluation and repair signals.
- **delta** (``move_introduces_*``) — checks only the *moved* sections against
  the rest, so a pre-existing unrelated violation never blocks an unrelated
  improving move (the whole-board-absolute gates used to paralyse local/chain
  search on any already-imperfect board).

See ``docs/CONSTRAINT-ENGINE-DOR.md``. PR-2a covers instructor clash; the daily
cap, same-course, and room rules migrate onto this module in PR-2b–d.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from core.services.timetable_course_policy import get_course_meeting_policy
from core.services.timetable_english_access import (
    english_access_delta,
    english_access_violations,
)
from core.services.timetable_same_course import (
    has_same_course_overlap as _windows_have_overlap,
)
from core.services.timetable_same_course import (
    make_meeting_window,
    stand_at_one_time_wrongly,
)

# An instructor time window: (day, start_min, end_min, section_id).
_Window = tuple[int, int, int, str]


def _intervals_overlap(a_start: int, a_end: int, b_start: int, b_end: int) -> bool:
    """True iff [a_start, a_end) and [b_start, b_end) overlap.

    The half-open interval test same-course already relies on
    (``timetable_same_course.meeting_gap_or_overlap``): touching end-to-start
    (a_end == b_start) is *not* an overlap.
    """
    return a_start < b_end and b_start < a_end


def _instructor_windows(
    sections_by_id: Mapping[str, Any],
    section_instructor_ids: Mapping[str, Iterable[int]],
) -> dict[int, list[_Window]]:
    """Group every instructor's meeting windows across all their sections."""
    windows: dict[int, list[_Window]] = {}
    for section_id, instr_ids in section_instructor_ids.items():
        sec = sections_by_id.get(section_id)
        if sec is None:
            continue
        for iid in instr_ids:
            bucket = windows.setdefault(iid, [])
            for meeting in sec.meetings:
                bucket.append((meeting.day, meeting.start_min, meeting.end_min, section_id))
    return windows


def _overlapping_pair_list(windows: list[_Window]) -> list[tuple[_Window, _Window]]:
    """The window pairs on the same day whose intervals overlap.

    Windows belonging to the *same* section are ignored — a section's own
    meetings are its schedule, not a double-booking of the instructor. Only
    cross-section overlaps are an instructor clash.

    This is the primitive: ``_overlapping_pairs`` is ``len()`` of it, so the
    count and the detail can never disagree about what a clash is. (The whole
    point of this module is that the copies used to drift.)
    """
    ordered = sorted(windows)
    pairs: list[tuple[_Window, _Window]] = []
    for i in range(len(ordered)):
        day_i, start_i, end_i, sec_i = ordered[i]
        for j in range(i + 1, len(ordered)):
            day_j, start_j, end_j, sec_j = ordered[j]
            if day_j != day_i:
                break  # sorted by day → no further same-day windows
            if sec_i == sec_j:
                continue
            if _intervals_overlap(start_i, end_i, start_j, end_j):
                pairs.append((ordered[i], ordered[j]))
    return pairs


def _overlapping_pairs(windows: list[_Window]) -> int:
    """Count of overlapping cross-section window pairs."""
    return len(_overlapping_pair_list(windows))


def has_instructor_clash(
    sections_by_id: Mapping[str, Any],
    section_instructor_ids: Mapping[str, Iterable[int]] | None,
) -> bool:
    """True if any instructor is double-booked — two sessions of *different*
    sections whose times overlap on the same day (interval overlap, not just an
    identical start). Early-exits on the first clash, so it is cheap inside a
    move-evaluation loop. Cross-course double-booking (an instructor teaching two
    different courses at once) is exactly what this catches.
    """
    if not section_instructor_ids:
        return False
    for windows in _instructor_windows(sections_by_id, section_instructor_ids).values():
        ordered = sorted(windows)
        for i in range(len(ordered)):
            day_i, start_i, end_i, sec_i = ordered[i]
            for j in range(i + 1, len(ordered)):
                day_j, start_j, end_j, sec_j = ordered[j]
                if day_j != day_i:
                    break
                if sec_i == sec_j:
                    continue
                if _intervals_overlap(start_i, end_i, start_j, end_j):
                    return True
    return False


def count_instructor_clashes(
    sections_by_id: Mapping[str, Any],
    section_instructor_ids: Mapping[str, Iterable[int]] | None,
) -> int:
    """Number of overlapping cross-section window pairs across all instructors —
    0 means clash-free. A monotonic repair signal (fewer is better)."""
    if not section_instructor_ids:
        return 0
    return sum(
        _overlapping_pairs(windows)
        for windows in _instructor_windows(sections_by_id, section_instructor_ids).values()
    )


def list_instructor_clashes(
    sections_by_id: Mapping[str, Any],
    section_instructor_ids: Mapping[str, Iterable[int]] | None,
) -> list[dict[str, Any]]:
    """Detail form of :func:`count_instructor_clashes` — one row per clashing pair.

    ``len(list_instructor_clashes(...)) == count_instructor_clashes(...)`` always
    (both derive from ``_overlapping_pair_list``). Used by the persist-time
    backstop to report *which* instructor is double-booked where, so a violation
    is actionable rather than just a number.
    """
    if not section_instructor_ids:
        return []
    rows: list[dict[str, Any]] = []
    windows_by_instr = _instructor_windows(sections_by_id, section_instructor_ids)
    for instructor_id in sorted(windows_by_instr):
        for (day, start_a, end_a, sec_a), (_d, start_b, end_b, sec_b) in _overlapping_pair_list(
            windows_by_instr[instructor_id]
        ):
            rows.append(
                {
                    "instructor_id": instructor_id,
                    "day": day,
                    "sections": [sec_a, sec_b],
                    "windows": [[start_a, end_a], [start_b, end_b]],
                }
            )
    return rows


def move_introduces_instructor_clash(
    sections_by_id: Mapping[str, Any],
    section_instructor_ids: Mapping[str, Iterable[int]] | None,
    moved_section_ids: Iterable[str],
) -> bool:
    """Delta form: True iff a *moved* section now overlaps another of its
    instructor's sessions.

    Only overlaps that involve at least one moved section are considered, so a
    pre-existing clash elsewhere on the board does not reject an unrelated
    improving move. Use this in local/chain search instead of the whole-board
    ``has_instructor_clash`` (which rejects every move while any violation
    exists anywhere).
    """
    if not section_instructor_ids:
        return False
    moved = set(moved_section_ids)
    if not moved:
        return False
    windows_by_instr = _instructor_windows(sections_by_id, section_instructor_ids)
    for windows in windows_by_instr.values():
        ordered = sorted(windows)
        for i in range(len(ordered)):
            day_i, start_i, end_i, sec_i = ordered[i]
            for j in range(i + 1, len(ordered)):
                day_j, start_j, end_j, sec_j = ordered[j]
                if day_j != day_i:
                    break
                if sec_i == sec_j:
                    continue
                if (sec_i in moved or sec_j in moved) and _intervals_overlap(
                    start_i, end_i, start_j, end_j
                ):
                    return True
    return False


# ── Instructor daily-session cap ──────────────────────────────────────────
# A cap on sessions per (instructor, day) — labs + lectures. Unlike clash this
# is a per-day COUNT, so no interval logic is involved; the engine owns it for a
# single source + a delta form (below) that mirrors the clash rule.


def _instructor_day_counts(
    sections_by_id: Mapping[str, Any],
    section_instructor_ids: Mapping[str, Iterable[int]],
) -> dict[tuple[int, int], int]:
    """Sessions per (instructor_id, day) across all sections."""
    counts: dict[tuple[int, int], int] = {}
    for section_id, instr_ids in section_instructor_ids.items():
        sec = sections_by_id.get(section_id)
        if sec is None:
            continue
        for iid in instr_ids:
            for meeting in sec.meetings:
                key = (iid, meeting.day)
                counts[key] = counts.get(key, 0) + 1
    return counts


def exceeds_instructor_daily_cap(
    sections_by_id: Mapping[str, Any],
    section_instructor_ids: Mapping[str, Iterable[int]] | None,
    cap: int,
) -> bool:
    """True if any (instructor, day) would hold more than ``cap`` sessions.

    A section taught by N instructors counts toward each of those N. Duck-typed
    over the in-memory section states, cheap enough for a move-evaluation loop.
    """
    if not section_instructor_ids:
        return False
    return any(
        c > cap for c in _instructor_day_counts(sections_by_id, section_instructor_ids).values()
    )


def count_instructor_daily_overloads(
    sections_by_id: Mapping[str, Any],
    section_instructor_ids: Mapping[str, Iterable[int]] | None,
    cap: int,
) -> int:
    """Total over-cap sessions = Σ over (instructor, day) of ``max(0, count-cap)``.

    A side-band diagnostic (not part of the lexicographic score); 0 means every
    instructor-day is within the cap.
    """
    if not section_instructor_ids:
        return 0
    return sum(
        max(0, c - cap)
        for c in _instructor_day_counts(sections_by_id, section_instructor_ids).values()
    )


def move_exceeds_instructor_daily_cap(
    sections_by_id: Mapping[str, Any],
    section_instructor_ids: Mapping[str, Iterable[int]] | None,
    cap: int,
    moved_section_ids: Iterable[str],
) -> bool:
    """Delta form: True iff a *moved* section now lands on an (instructor, day)
    cell whose total session count exceeds ``cap``.

    Only (instructor, day) cells a moved section actually occupies are checked,
    so a pre-existing over-cap on a cell this move doesn't touch never rejects an
    unrelated improving move (mirrors ``move_introduces_instructor_clash``).
    """
    if not section_instructor_ids:
        return False
    touched: set[tuple[int, int]] = set()
    for sid in moved_section_ids:
        sec = sections_by_id.get(sid)
        if sec is None:
            continue
        for iid in section_instructor_ids.get(sid, ()):  # type: ignore[union-attr]
            for meeting in sec.meetings:
                touched.add((iid, meeting.day))
    if not touched:
        return False
    counts = _instructor_day_counts(sections_by_id, section_instructor_ids)
    return any(counts.get(cell, 0) > cap for cell in touched)


# ── Same-course overlap ───────────────────────────────────────────────────
# Sibling sections of one course must not overlap in time. Registrar convention:
# one instructor teaches all sections of a course, so overlapping siblings are an
# instructor clash even when the instructor_id field is blank. Already
# interval-aware via the timetable_same_course window primitives; the engine owns
# the board-level + delta forms so every stage shares one home. With one teacher
# per section (TIMETABLE_ONE_TEACHER_PER_SECTION) siblings may have different
# teachers, but the rule stays until TIMETABLE_SAME_TIME_TEACHERS is on (owner,
# 2026-12-30, the old Q5): then two siblings may overlap when different people hold
# them (timetable_section_holders.may_meet, asked of the holders in force).


def _same_course_windows_by_course(sections_by_id: Mapping[str, Any]) -> dict[str, list]:
    """Group every section's meeting windows by course_code."""
    by_course: dict[str, list] = {}
    for sec in sections_by_id.values():
        if get_course_meeting_policy(sec.course_code):
            continue
        bucket = by_course.setdefault(sec.course_code, [])
        for meeting in sec.meetings:
            bucket.append(
                make_meeting_window(
                    sec.course_code, meeting.day, meeting.start_min, meeting.end_min, sec.section_id
                )
            )
    return by_course


def has_same_course_overlap(sections_by_id: Mapping[str, Any]) -> bool:
    """True iff two sections of the same course overlap in time (interval)."""
    return any(
        _windows_have_overlap(windows)
        for windows in _same_course_windows_by_course(sections_by_id).values()
    )


def move_introduces_same_course_overlap(
    sections_by_id: Mapping[str, Any],
    moved_section_ids: Iterable[str],
) -> bool:
    """Delta form: True iff a *moved* section now overlaps a same-course sibling.

    Only overlaps involving a moved section (within the courses those sections
    belong to) are considered, so a pre-existing same-course overlap elsewhere on
    the board does not reject an unrelated improving move.
    """
    moved = set(moved_section_ids)
    if not moved:
        return False
    by_course = _same_course_windows_by_course(sections_by_id)
    moved_courses = {sections_by_id[sid].course_code for sid in moved if sid in sections_by_id}
    for course in moved_courses:
        windows = by_course.get(course, [])
        for i in range(len(windows)):
            wa = windows[i]
            for j in range(i + 1, len(windows)):
                wb = windows[j]
                if wa.section_key == wb.section_key:
                    continue
                if (wa.section_key in moved or wb.section_key in moved) and (
                    stand_at_one_time_wrongly(wa, wb)
                ):
                    return True
    return False


# ── Section day run (the section day-spread flag) ─────────────────────────
# Owner 2026-10-25: a section with exactly three meetings must not sit on three
# consecutive weekdays (SUN-MON-TUE, MON-TUE-WED, TUE-WED-THU). Under the section
# day-spread flag the improvement stages treat it like the same-course rule above: a
# move that CREATES a new such run is rejected, while a run that already exists may
# stay or improve. The callers read the flag; nothing here does, so manual moves and
# validation can never reach it. A section with a meeting policy (ENG intensive) fixes its own
# days and is exempt, like everywhere else.

_DAY_NAMES = ("SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT")


def _day_number(day: Any) -> int | None:
    """A weekday as 0..6 from an int (``SectionMeeting.day``) or a name (``"SUN"``)."""
    if isinstance(day, int):
        return day
    name = str(day or "").strip().upper()
    return _DAY_NAMES.index(name) if name in _DAY_NAMES else None


def days_form_day_run(days: Iterable[Any]) -> bool:
    """True iff ``days`` are exactly three DISTINCT, consecutive weekdays."""
    numbers = [_day_number(day) for day in days]
    if len(numbers) != 3 or None in numbers or len(set(numbers)) != 3:
        return False
    ordered = sorted(n for n in numbers if n is not None)
    return ordered[1] - ordered[0] == 1 and ordered[2] - ordered[1] == 1


def move_introduces_day_run(
    sections_by_id: Mapping[str, Any],
    before_meetings_by_id: Mapping[str, Iterable[Any]],
) -> bool:
    """Delta form: True iff a section in ``before_meetings_by_id`` is now a day run
    that it was not before.

    ``before_meetings_by_id`` maps each moved section id to its meetings BEFORE the
    move (``SectionMeeting`` objects); ``sections_by_id`` holds the moved board. A
    section that was already a run and still is one does not count.
    """
    for section_id, before in before_meetings_by_id.items():
        sec = sections_by_id.get(section_id)
        if sec is None or get_course_meeting_policy(sec.course_code):
            continue
        if days_form_day_run(m.day for m in sec.meetings) and not days_form_day_run(
            m.day for m in before
        ):
            return True
    return False


def before_meetings_of(snapshots: Iterable[Any]) -> dict[str, list[Any]]:
    """The pre-move meetings of every section in ``snapshots`` (the first wins).

    ``snapshots`` are ``SectionGridSnapshot`` objects (``section_id``,
    ``old_meetings``); when a chain moves one section twice its original meetings
    are the first snapshot's.
    """
    before: dict[str, list[Any]] = {}
    for snap in snapshots:
        before.setdefault(snap.section_id, list(snap.old_meetings))
    return before


# ── Instructor teaching-time rules (TIMETABLE_INSTRUCTOR_AVAILABILITY) ────
# A meeting violates when it overlaps a forbidden window of a teacher charged to
# its section (``core.services.instructor_availability``: half-open, touching is
# not overlap). Counted per DISTINCT meeting ``(day, start, end)``, so a shared
# section's board copies count once. ``availability`` is duck-typed (``blocks``
# and truthiness); the callers read the flag and pass an empty availability when
# it is off, so manual moves and validation never reach a rule. ``exempt`` names
# the sections the rules do not bind (online on every board they are placed on,
# ``timetable_instructor_availability.online_exempt_sections``): online-ness is
# per board, so nothing here guesses it from a ``SectionState``.


def _distinct_meetings(meetings: Iterable[Any]) -> list[tuple[int, int, int]]:
    return sorted({(m.day, m.start_min, m.end_min) for m in meetings})


def _blocked_meeting_count(
    meetings: Iterable[Any], instructor_ids: Iterable[Any], availability: Any
) -> int:
    ids = tuple(instructor_ids or ())
    if not ids:
        return 0
    return sum(
        1
        for day, start, end in _distinct_meetings(meetings)
        if any(availability.blocks(iid, day, start, end) for iid in ids)
    )


def section_availability_violations(
    section: Any, instructor_ids: Iterable[Any], availability: Any
) -> int:
    """Distinct meetings of ``section`` that break a rule of any of ``instructor_ids``."""
    if section is None or not availability:
        return 0
    return _blocked_meeting_count(section.meetings, instructor_ids, availability)


def count_instructor_availability_violations(
    sections_by_id: Mapping[str, Any],
    section_instructor_ids: Mapping[str, Iterable[Any]],
    availability: Any,
    *,
    exempt: Iterable[str] = (),
    allowance: Mapping[str, int] | None = None,
) -> int:
    """Whole board: blocked distinct meetings over every charged, non-exempt section.

    ``allowance`` (section id -> meetings) forgives a section that many: the
    fewest forbidden meetings a FIXED teacher with no legal week cannot avoid
    (fix plan D-M), so a writer that places him at that minimum adds none."""
    if not availability:
        return 0
    skip = set(exempt)
    forgiven = allowance or {}
    return sum(
        max(
            0,
            section_availability_violations(sections_by_id.get(section_id), ids, availability)
            - forgiven.get(section_id, 0),
        )
        for section_id, ids in section_instructor_ids.items()
        if section_id not in skip
    )


def list_instructor_availability_violations(
    sections_by_id: Mapping[str, Any],
    section_instructor_ids: Mapping[str, Iterable[Any]],
    availability: Any,
    *,
    exempt: Iterable[str] = (),
) -> list[dict[str, Any]]:
    """Whole board, one row per (distinct meeting, teacher whose rule it breaks):
    ``section_id``, ``instructor_id``, ``day``, ``start_min``, ``end_min``, sorted."""
    if not availability:
        return []
    skip = set(exempt)
    rows: list[dict[str, Any]] = []
    for section_id in sorted(section_instructor_ids):
        sec = sections_by_id.get(section_id)
        if sec is None or section_id in skip:
            continue
        ids = sorted(section_instructor_ids[section_id] or (), key=str)
        for day, start, end in _distinct_meetings(sec.meetings):
            for iid in ids:
                if availability.blocks(iid, day, start, end):
                    rows.append(
                        {
                            "section_id": section_id,
                            "instructor_id": iid,
                            "day": day,
                            "start_min": start,
                            "end_min": end,
                        }
                    )
    return rows


def move_adds_availability_violation(
    sections_by_id: Mapping[str, Any],
    section_instructor_ids: Mapping[str, Iterable[Any]],
    availability: Any,
    before_meetings_by_id: Mapping[str, Iterable[Any]],
    *,
    exempt: Iterable[str] = (),
) -> bool:
    """Strict form (fix plan D-D): True iff a moved section now holds a blocked
    meeting it did not ALREADY HAVE before the move (same day, start and end).

    ``before_meetings_by_id`` maps each moved section id to its meetings BEFORE
    the move (:func:`before_meetings_of`); ``sections_by_id`` holds the moved
    board. A violating meeting may stay where it is and a section may move from
    a forbidden time to a legal one, but no move takes any meeting INTO a
    forbidden time, even when the section's count would fall. Only the
    whole-board nets (persist guard, recovery runner, evaluator side band)
    compare counts.
    """
    if not availability:
        return False
    skip = set(exempt)
    for section_id, before in before_meetings_by_id.items():
        sec = sections_by_id.get(section_id)
        if sec is None or section_id in skip:
            continue
        ids = tuple(section_instructor_ids.get(section_id) or ())
        if not ids:
            continue
        had = {(m.day, m.start_min, m.end_min) for m in before}
        if any(
            cell not in had and any(availability.blocks(iid, *cell) for iid in ids)
            for cell in _distinct_meetings(sec.meetings)
        ):
            return True
    return False


# ── English access (TIMETABLE_ENGLISH_ACCESS_RULE) ────────────────────────
# Rule H-EA (docs/ENGLISH-ACCESS-DOR.md): V counts the students who need an
# intensive English course and lose it, or lose a co-course, to the board's hours
# beyond pure capacity; the rule is V = 0. The measure lives in
# ``core.services.timetable_english_access``; these are its SectionState forms.
# ``demand`` is an ``EnglishDemand``, the evaluator's profile map or a plain
# ``{student: course keys}`` mapping, keyed exactly as the seating matches
# ``SectionState.course_code``. The callers read the flag; nothing here does.


def count_english_access_violations(sections_by_id: Mapping[str, Any], demand: Any) -> int:
    """Whole board: the English access measure ``V`` (0 with no demand)."""
    if not demand:
        return 0
    return english_access_violations(sections_by_id, demand)


def move_worsens_english_access(
    sections_by_id: Mapping[str, Any],
    demand: Any,
    before_meetings_by_id: Mapping[str, Iterable[Any]],
) -> bool:
    """Delta form: True iff the move raises ``V``.

    ``before_meetings_by_id`` maps each moved section id to its meetings BEFORE the
    move (:func:`before_meetings_of`); ``sections_by_id`` holds the moved board.
    Only the English courses the moved sections can reach are re-measured, and a
    move that keeps every moved section's bundle class is free, so a violation
    elsewhere never blocks an unrelated move.
    """
    if not demand or not before_meetings_by_id:
        return False
    return english_access_delta(sections_by_id, demand, before_meetings_by_id) > 0


def move_breaks_structural_rule(
    snapshots: Iterable[Any],
    moved_ids: Iterable[str],
    sections_by_id: Mapping[str, Any],
    section_instructor_ids: Mapping[str, Iterable[int]] | None,
    availability: Any,
    *,
    day_spread: bool,
    check_instructor_clash: bool = True,
) -> bool:
    """The structural gates every optional move passes (the chain search's own):
    a same-course overlap, a day-run, a teaching-time violation, an instructor over
    the daily cap, and an instructor clash. ``snapshots`` (the move's
    ``SectionGridSnapshot`` list) give the pre-move meetings. ``day_spread`` is the
    caller's reading of the day-spread rule (this module reads no flag of it); the
    instructor flags are read at call time. ``check_instructor_clash=False`` leaves the clash out, so a
    caller can tell a move that fails ONLY on the clash (a joint move may cure it).
    """
    from core.services.timetable_pr4_instructor import (
        get_instructor_daily_cap,
        is_instructor_clash_enabled,
        is_instructor_daily_cap_enabled,
    )

    moved = set(moved_ids)
    if move_introduces_same_course_overlap(sections_by_id, moved):
        return True
    before = before_meetings_of([s for snap in snapshots for s in snap.snapshots])
    if day_spread and move_introduces_day_run(sections_by_id, before):
        return True
    if availability and move_adds_availability_violation(
        sections_by_id, section_instructor_ids or {}, availability, before
    ):
        return True
    if is_instructor_daily_cap_enabled() and move_exceeds_instructor_daily_cap(
        sections_by_id, section_instructor_ids, get_instructor_daily_cap(), moved
    ):
        return True
    return bool(
        check_instructor_clash
        and is_instructor_clash_enabled()
        and move_introduces_instructor_clash(sections_by_id, section_instructor_ids, moved)
    )


__all__ = [
    "before_meetings_of",
    "count_english_access_violations",
    "count_instructor_availability_violations",
    "count_instructor_clashes",
    "count_instructor_daily_overloads",
    "days_form_day_run",
    "exceeds_instructor_daily_cap",
    "has_instructor_clash",
    "has_same_course_overlap",
    "list_instructor_availability_violations",
    "list_instructor_clashes",
    "move_adds_availability_violation",
    "move_breaks_structural_rule",
    "move_exceeds_instructor_daily_cap",
    "move_introduces_day_run",
    "move_introduces_instructor_clash",
    "move_introduces_same_course_overlap",
    "move_worsens_english_access",
    "section_availability_violations",
]
