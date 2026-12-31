"""
core/services/timetable_autoplace.py
Auto-placement algorithm for the Timetable Workspace feature.

This module implements a greedy constraint-satisfaction algorithm that assigns
university course sections to weekly time slots on delivery boards.  Each
board represents a single nominal term-level (e.g. "Level 3") and belongs to
a TimetableScenario.

The algorithm's primary goal is to **minimise student scheduling conflicts**
using a real student-overlap matrix (built from canonical course requests) rather
than fake cohort groupings.  Cross-course conflicts are soft penalties
proportional to shared student count; same-course overlap is hard.

Key concepts
------------
* **Delivery board** -- a grid of days x slots for one term level.
* **Overlap matrix** -- maps course pairs to their shared student count,
  built from canonical scenario course requests. Drives all conflict scoring.
* **Meeting pattern** -- how many weekly meetings a course needs, and the
  duration of each: by credit hours, unless the scenario's budget row chooses
  another shape for the course (``timetable_meeting_shape``).

Meeting patterns based on credit hours (the default)
-----------------------------------------------------
  4 credits --> 3 meetings/week (75 min, 75 min, 100 min) on 3 different days
  3 credits --> 2 meetings/week (75 min, 75 min) on 2 different days
  2 credits --> 1 meeting/week (100 min)
  1 credit  --> 1 meeting/week (75 min)  [fallback]
  A 3-credit course set to "2x100" meets 2 x 100 min on 2 different days, in
  the 100-minute columns and a lecture room. ENG101/ENG102 keep their fixed
  weekly bundles (``timetable_course_policy``).

Hard constraints (violations are never accepted)
-------------------------------------------------
  - No more than 1 meeting per day per section.
  - Same-course sections must not overlap (instructor double-booking).
  - Locked placements are honoured (when ``TIMETABLE_ENFORCE_LOCKS`` is on).
  - Blocked slots (scenario ``blocked_slots``) are never used.

  There is no runtime prayer rule: the fixed slot grids are curated so no
  lecture or lab starts inside the midday prayer window, so compliance holds
  by grid construction rather than being checked per meeting.

Soft constraints (penalised but not forbidden)
----------------------------------------------
  - Cross-course student overlap: penalty proportional to shared student count.
  - Same-course sections should form a back-to-back pair; for 2 sections,
    the second section is strongly pushed beside the first, and for 3+
    sections at least one pair should be consecutive.
  - Prefer the same class time across all meeting days for one course.
  - Minimise idle gaps between on-campus classes for courses sharing students.
  - Online courses should be placed in late slots.
  - Slot density: prefer less-populated time slots for better distribution.

Placement order
---------------
Sections are placed in *round-robin by section index*: all S1 sections first,
then all S2 sections, etc.  Within a round, courses are processed in
descending demand order (highest ``total_demand`` first).

English access (``TIMETABLE_ENGLISH_ACCESS_RULE``, ``docs/ENGLISH-ACCESS-DOR.md``
E.21-E.24): every section of every English-policy course is placed before the
round robin, an English course's sections are balanced across its AM and PM
bundles, and an option that would block English students (the ledger of
``timetable_english_access_db``) ranks after every option that does not, below
the day-run guard. A board that this steering leaves with a section unplaced is
placed again from where its call began, without the balance and then without
any English steering, and the attempt with the fewest unplaced sections (then
the lowest V, then the first) is kept: English never costs a placed section
(``_auto_place_board_english``). Off, nothing of this runs.
"""

from __future__ import annotations

import logging
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from dataclasses import dataclass
from itertools import combinations, product

from django.db import transaction
from django.db.models import Q

from core.models import (
    DeliveryBoard,
    ScenarioSectionBudget,
    SectionPlacement,
    TermSection,
    TermSectionMeeting,
)
from core.services.course_instructor_assignment import (
    apply_primary_instructor as _apply_course_instructor,
)
from core.services.instructor_availability import EMPTY_AVAILABILITY
from core.services.section_names import board_names_to_place
from core.services.section_source_tags import AUTO_SECTION_SOURCE_TAG
from core.services.timetable_board_persistence import locked_physical_section_ids
from core.services.timetable_constraints import days_form_day_run
from core.services.timetable_course_policy import (
    get_course_meeting_policy,
    meeting_options_for_policy,
)
from core.services.timetable_decision_trace import (
    INSTRUCTOR_CLASH,
    INSTRUCTOR_DAILY_CAP,
    INSTRUCTOR_UNAVAILABLE,
    SAME_COURSE_INSTRUCTOR_CLASH,
    STUDENT_CONFLICT,
    Alternative,
    DecisionTrace,
    is_decision_trace_enabled,
)
from core.services.timetable_demand import (
    compute_course_students_index,
    load_scenario_course_demands,
)
from core.services.timetable_english_access_db import (
    GreedyEnglishAccess,
    english_access_pass,
    pass_unplaced,
    record_unplaced,
    seed_greedy_english_access,
)
from core.services.timetable_english_plan import restrict_to_plan
from core.services.timetable_flags import (
    get_section_day_spread_weight,
    is_english_access_rule_enabled,
    is_english_bundle_balance_enabled,
    is_one_teacher_active,
    is_same_time_teachers_active,
    is_section_day_spread_enabled,
)
from core.services.timetable_instructor_availability import (
    availability_for,
    availability_scope,
    fixed_section_keys,
    online_exemption,
    option_blocked,
    option_meetings,
    released_sections,
    rule_ids,
    rules_enabled,
)
from core.services.timetable_lab_predicate import (
    is_lab_heuristic_unified,
    meeting_requires_lab_room,
)
from core.services.timetable_meeting_shape import configured_durations, shape_for
from core.services.timetable_online import OnlineCourseLookup, normalise_course_code
from core.services.timetable_online_windows import (
    active_online_windows,
    online_window_meeting_options,
)
from core.services.timetable_pr4_instructor import (
    build_section_instructor_ids,
    get_instructor_daily_cap,
    is_instructor_clash_enabled,
    is_instructor_daily_cap_enabled,
    is_instructor_gap_penalty_enabled,
    is_instructor_links_enabled,
    normalise_instructor,
)
from core.services.timetable_room_oracle import (
    NO_ROOM_CAPACITY,
    ROOM_BUFFER_REJECT,
    ROOM_OCCUPIED,
    RoomFailureReason,
    check_capacity_feasibility,
    check_gender_feasibility,
    check_occupancy,
    check_type_feasibility,
    is_room_oracle_enabled,
    room_failure_breakdown,
)
from core.services.timetable_run_seed import (
    current_run_seed,
    random_for,
    seed_for,
    seeded_timetable_run,
)
from core.services.timetable_same_course import (
    first_overlapping_same_course_window,
    make_meeting_window,
    same_course_candidate_penalty,
)
from core.services.timetable_section_holders import belong_together
from core.services.timetable_stage_telemetry import (
    empty_stage_telemetry,
    is_stage_telemetry_enabled,
    merge_stage_telemetry,
    record_stage_iterations,
    record_stage_ms,
)
from core.services.timetable_validation import (
    LOCK_RESPECT,
    RejectionReason,
    blocked_slot_keys,
    is_lock_enforcement_enabled,
)
from core.services.timetable_warm_start import (
    BaselinePlacement,
    apply_warm_start,
    compute_perturbation_metric,
    is_warm_start_enabled,
)
from core.services.timetable_workspace import _drop_stale_workspace_meetings, _time_mask

logger = logging.getLogger(__name__)

# ── Meeting Patterns ─────────────────────────────────────────────
# The Saudi academic week runs Sunday through Thursday.
WEEKDAYS = ["SUN", "MON", "TUE", "WED", "THU"]

# Maps credit hours to a list of meeting durations (minutes per meeting).
# The length of the list determines how many meetings per week.
MEETING_PATTERNS: dict[int, list[int]] = {
    4: [75, 75, 100],  # 3 meetings: two 75 min + one 100 min
    3: [75, 75],  # 2 meetings: two 75 min
    2: [100],  # 1 meeting: 100 min
    1: [75],  # 1 meeting: 75 min (fallback for rare 1-credit courses)
}


def get_meeting_pattern(
    credit_hours: int, course_code: str = "", *, meeting_pattern: str
) -> list[int]:
    """Return the per-meeting durations of one course, as a fresh list.

    Precedence: a course meeting policy (ENG101/ENG102's fixed bundles, found
    from ``course_code``), then the shape the scenario chose for the course
    (``meeting_pattern``, its ``ScenarioSectionBudget.meeting_pattern``), then
    the credit default (``MEETING_PATTERNS``; unknown credit hours fall back to
    the 3-credit pattern).

    ``meeting_pattern`` is keyword-only and has NO default on purpose: pass the
    budget row's value, or ``""`` where a course is known to have none. A door
    that forgot it would quietly plan 2 x 75 for a course its scenario teaches
    as 2 x 100, and the engines of one run would disagree.
    """
    policy = get_course_meeting_policy(course_code)
    if policy:
        return list(policy.durations)
    configured = configured_durations(meeting_pattern, credit_hours)
    if configured is not None:
        return configured
    return list(MEETING_PATTERNS.get(credit_hours, MEETING_PATTERNS[3]))


def generate_course_meeting_options(
    course_code: str,
    credit_hours: int,
    slot_config: list[dict] | None = None,
    lab_slot_config: list[dict] | None = None,
    blocked_slots: list[dict] | None = None,
    *,
    course_key: str = "",
    meeting_pattern: str,
    cell_blocked: Callable[[str, str, str], bool] | None = None,
) -> list[list[dict]]:
    """Complete course-scoped patterns; ordinary slot domains stay unchanged.

    ``meeting_pattern`` is the course's budget value (see
    :func:`get_meeting_pattern`); it is required for the same reason. It is
    the one door every greedy campus option and the one-teacher guard's copy
    of those options go through, so both follow the scenario's shape together.

    ``cell_blocked`` (a section's teacher's teaching-time rules, see
    :func:`availability_section_options`) reaches the generator of an
    ordinary course only; a meeting-policy course keeps its own bundles.
    """
    policy = get_course_meeting_policy(course_code, course_key)
    if policy:
        return meeting_options_for_policy(
            policy,
            blocked_slots=blocked_slots or [],
            slots=placeable_slots(slot_config or DEFAULT_SLOTS)
            + placeable_slots(lab_slot_config or DEFAULT_LAB_SLOTS),
        )
    return _generate_meeting_options(
        get_meeting_pattern(credit_hours, meeting_pattern=meeting_pattern),
        slot_config or [],
        lab_slot_config,
        blocked_slots,
        cell_blocked=cell_blocked,
    )


def availability_section_options(
    availability,
    instructor_ids,
    display_code: str,
    credit_hours: int,
    slot_config: list[dict] | None,
    lab_slot_config: list[dict] | None,
    blocked_slots: list[dict] | None,
    *,
    course_key: str,
    meeting_pattern: str,
    course_options: list[list[dict]],
) -> list[list[dict]]:
    """The weekly options of one section whose teacher has teaching-time rules
    (``TIMETABLE_INSTRUCTOR_AVAILABILITY``): only the options none of
    ``instructor_ids`` is forbidden to teach.

    An ordinary course runs the generator with the rules as blocked cells, so a
    meeting that cannot keep the first meeting's period falls back to the first
    period its teacher may teach that day: mixed-period weeks are generated,
    and an option exists iff each meeting can go on its own day in a period of
    its grid the teacher may teach. A meeting-policy course keeps the legal
    whole bundles of ``course_options`` (its own list). The arguments are the
    ones the caller passes :func:`generate_course_meeting_options`, so the
    greedy placer, the CP-SAT builders and the one-teacher assignment, which
    all ask here, agree on every option. ``[]``: no legal week.
    """
    from core.services.timetable_instructor_availability import cell_predicate, option_blocked

    if get_course_meeting_policy(display_code, course_key):
        return [
            option
            for option in course_options
            if not option_blocked(availability, instructor_ids, option)
        ]
    return generate_course_meeting_options(
        display_code,
        credit_hours,
        slot_config,
        lab_slot_config,
        blocked_slots,
        course_key=course_key,
        meeting_pattern=meeting_pattern,
        cell_blocked=cell_predicate(availability, instructor_ids),
    )


def availability_complete_options(
    availability,
    instructor_ids,
    display_code: str,
    credit_hours: int,
    slot_config: list[dict] | None,
    lab_slot_config: list[dict] | None,
    blocked_slots: list[dict] | None,
    *,
    course_key: str,
    meeting_pattern: str,
    course_options: list[list[dict]],
) -> list[list[dict]]:
    """EVERY weekly option of the section that none of ``instructor_ids`` is
    forbidden to teach (fix plan D-C): :func:`availability_section_options`'
    options first, in their order, then each other legal week (the product, per
    day combination, of the open cells of each meeting's grid on its day,
    de-duplicated). The same-hour generator can miss a legal week (a teacher
    allowed SUN 09:00-11:45 and TUE 13:00-15:45 never gets SUN 10:30 + TUE
    14:30); this set cannot. ``instructor_ids`` may be empty: then every week of
    the course. A meeting-policy course's legal bundles are already complete.
    The greedy asks it only when the per-teacher options leave nothing
    placeable; the one-teacher assignment (``_Static.teacher_options``) for every
    section not placed yet (:func:`availability_has_option` for a placed one)."""
    from core.services.timetable_instructor_availability import cell_predicate

    feed = availability_section_options(
        availability,
        instructor_ids,
        display_code,
        credit_hours,
        slot_config,
        lab_slot_config,
        blocked_slots,
        course_key=course_key,
        meeting_pattern=meeting_pattern,
        course_options=course_options,
    )
    if get_course_meeting_policy(display_code, course_key):
        return feed
    seen = {_meeting_signature(option) for option in feed}
    extra = [
        option
        for option in _generate_meeting_options(
            get_meeting_pattern(credit_hours, meeting_pattern=meeting_pattern),
            slot_config or [],
            lab_slot_config,
            blocked_slots,
            cell_blocked=cell_predicate(availability, instructor_ids),
            complete=True,
        )
        if _meeting_signature(option) not in seen
    ]
    return [*feed, *extra]


def availability_has_option(
    availability,
    instructor_ids,
    display_code: str,
    credit_hours: int,
    slot_config: list[dict] | None,
    lab_slot_config: list[dict] | None,
    blocked_slots: list[dict] | None,
    *,
    course_key: str,
    meeting_pattern: str,
) -> bool:
    """Whether :func:`availability_complete_options` has any option for these
    arguments: the same grids and rules, but the search stops at the first legal
    week instead of listing them all (thousands for a 4-credit course). For a
    reader that only asks IF a teacher can teach the course at all."""
    from core.services.timetable_instructor_availability import cell_predicate, option_blocked

    if get_course_meeting_policy(display_code, course_key):
        bundles = generate_course_meeting_options(
            display_code,
            credit_hours,
            slot_config,
            lab_slot_config,
            blocked_slots,
            course_key=course_key,
            meeting_pattern=meeting_pattern,
        )
        return any(not option_blocked(availability, instructor_ids, option) for option in bundles)
    return bool(
        _generate_meeting_options(
            get_meeting_pattern(credit_hours, meeting_pattern=meeting_pattern),
            slot_config or [],
            lab_slot_config,
            blocked_slots,
            cell_blocked=cell_predicate(availability, instructor_ids),
            complete=True,
            first_only=True,
        )
    )


# ── Default Slots ────────────────────────────────────────────────
# Five 75-minute teaching slots spanning the day, with a gap from 11:45 to
# 13:00 for the midday break.  A scenario may override these via its
# ``slot_config`` JSON field.  The grid is prayer-compliant by construction:
# no lecture slot starts in 11:30-12:59. This holds only by the curated start
# times below — it is not enforced by any check.

DEFAULT_SLOTS = [
    {"label": "09:00-10:15", "start": "09:00", "end": "10:15"},
    {"label": "10:30-11:45", "start": "10:30", "end": "11:45"},
    # Post-lab variant: lets students with a 09:00-10:40 lab catch the next
    # morning lecture (5-min turnaround). Starts at 10:50 — before the
    # 11:30-12:59 lecture prayer block — so the grid stays compliant. The
    # planner treats it as a distinct candidate; sections pick what fits.
    {"label": "10:50-12:05", "start": "10:50", "end": "12:05"},
    # -- midday break gap: no lecture slot starts in 11:30-12:59 --
    {"label": "13:00-14:15", "start": "13:00", "end": "14:15"},
    {"label": "14:30-15:45", "start": "14:30", "end": "15:45"},
    # Afternoon post-lab variant, mirroring the 10:50 morning slot: a student in
    # Lab 3 (13:00-14:40) overlaps the 14:30 lecture by 10 min and would otherwise
    # idle until 16:00. Starting at 14:45 (5-min turnaround after the lab) ends
    # exactly at 16:00, so it TOUCHES — does not overlap — the 16:00 slot. It does
    # overlap the 14:30 slot (a deliberate parallel option; interval-aware clash
    # handles it) and shares a start with Lab 4 (14:45), across grids.
    {"label": "14:45-16:00", "start": "14:45", "end": "16:00"},
    {"label": "16:00-17:15", "start": "16:00", "end": "17:15"},
]

# Lab slots: 100-minute dedicated time grid (separate from lecture slots).
DEFAULT_LAB_SLOTS = [
    {"label": "Lab 1", "start": "09:00", "end": "10:40"},
    {"label": "Lab 2", "start": "10:45", "end": "12:25"},
    {"label": "Lab 3", "start": "13:00", "end": "14:40"},
    {"label": "Lab 4", "start": "14:45", "end": "16:25"},
    {"label": "Lab 5", "start": "16:30", "end": "18:10"},
    # Owner rule, 2026-07-28: GS and GSE are online, and they run in these three
    # windows and nowhere else. No other course may use them.
    #
    # They are columns so an online class placed in one can be drawn, and
    # `online_only` keeps them out of every automatic placer's options -- nothing
    # in the estate is open in the evening, so a room-consuming class must never
    # be put here. With TIMETABLE_ONLINE_EVENING_WINDOWS on (owner, 2026-10-26),
    # an ONLINE section's options are these windows and nothing else
    # (`timetable_online_windows`); every other section still never gets them.
    {"label": "Online 1", "start": "15:50", "end": "17:30", "online_only": True},
    {"label": "Online 2", "start": "17:40", "end": "19:20", "online_only": True},
    {"label": "Online 3", "start": "19:30", "end": "21:10", "online_only": True},
]


def placeable_slots(slots: list[dict] | None) -> list[dict]:
    """The windows an automatic placer may use, from a declared slot list.

    Drops anything flagged ``online_only`` or ``policy_only``. Policy windows
    are display columns for course-scoped weekly bundles, whose alternatives
    come from the course policy rather than the ordinary placement grid.
    Online windows exist so an online
    class scheduled there has a column to be drawn in; they are not places a
    placer may put a class, because no engine here carries delivery mode
    through to placement and one would otherwise book a room at 18:30, when
    nothing in the estate is open.

    Every automatic path must go through this — the option generator, the
    CP-SAT polisher, and the availability grid all read the same declared list.
    Manual placement deliberately does not: a human choosing an online-only
    window for an online course is making a decision, not an error. With
    ``TIMETABLE_ONLINE_EVENING_WINDOWS`` on, the automatic placers give a section
    that is online for its board the windows instead of this list
    (:mod:`core.services.timetable_online_windows`), never alongside it.
    """
    return [s for s in (slots or []) if not s.get("online_only") and not s.get("policy_only")]


def _get_slots(slot_config: list[dict]) -> list[dict]:
    """Return *slot_config* if non-empty, otherwise fall back to DEFAULT_SLOTS."""
    return placeable_slots(slot_config if slot_config else DEFAULT_SLOTS)


# ── Auto-Placement ───────────────────────────────────────────────


def _matching_places(grid: list[tuple], others: list[tuple]) -> list[int | None]:
    """For each class time of a grid the place in the other one that goes with it: the
    nearest by the clock.

    Without the same-time rule it is the same place in the list, whatever the hour, as it
    always was. No two sections of a course may then be at one time, so with every lab at
    the hour of its lectures a course would have a time for as many sections as there are
    lab times, and none for the others.
    """
    if not is_same_time_teachers_active():
        return [place if place < len(others) else None for place in range(len(grid))]
    starts = [_to_min(pos[1]) for pos in others]
    return [
        min(range(len(starts)), key=lambda i: abs(starts[i] - _to_min(pos[1])), default=None)
        for pos in grid
    ]


def _generate_meeting_options(
    pattern: list[int],
    slot_config: list[dict],
    lab_slot_config: list[dict] | None = None,
    blocked_slots: list[dict] | None = None,
    *,
    cell_blocked: Callable[[str, str, str], bool] | None = None,
    complete: bool = False,
    first_only: bool = False,
) -> list[list[dict]]:
    """Generate every valid way to schedule a course's weekly meetings.

    The function enumerates combinations of (day, slot) assignments that
    satisfy the hard constraints (one meeting per day, blocked-slot
    avoidance) and produces a list of *candidate options* for the scorer
    to rank.

    Parameters
    ----------
    pattern : list[int]
        Per-meeting durations in minutes, e.g. ``[75, 75]`` for a 3-credit
        course or ``[75, 75, 100]`` for a 4-credit course with lab.
    slot_config : list[dict]
        Lecture slot definitions from the scenario, or ``DEFAULT_SLOTS``.
    lab_slot_config : list[dict] | None
        Lab (100-min) slot definitions. If ``None``, uses ``DEFAULT_LAB_SLOTS``.
    cell_blocked : callable | None
        ``(day, start, end) -> bool``: a cell the section's teacher may not
        teach (teaching-time rules), closed like a blocked slot. ``None`` keeps
        the generator exactly as without rules.
    complete : bool
        Instead of the same-hour heuristic (each meeting takes the class time
        of the first one, else the FIRST open cell of its day), every open
        cell of each meeting's grid on its day: for each day combination the
        product over the meetings, de-duplicated (fix plan D-C). Only the
        teaching-time rules ask for it (:func:`availability_complete_options`,
        :func:`availability_has_option`); it never changes the default list.
    first_only : bool
        With ``complete``: stop at the first week, so the list holds one option
        when any exists and none otherwise (:func:`availability_has_option`).

    Returns
    -------
    list[list[dict]]
        Each element is one complete option -- a list of meeting dicts, one
        per meeting in *pattern*.  Each meeting dict has keys:
        ``day`` (str), ``start`` (str "HH:MM"), ``end`` (str "HH:MM"),
        ``slot_idx`` (int -- the 0-based position in the relevant slot list),
        ``is_lab`` (bool -- True for 100-min lab meetings).

    Notes
    -----
    * 75 min meetings use the lecture slot grid.
    * 100 min meetings use the dedicated lab slot grid (separate time slots).
    * With the same-time rule a lab goes with its lectures by the clock, not by its place
      in the grid (:func:`_matching_places`): a new timetable has seven lecture times and
      five for labs. ``hour_idx``, only where it
      differs from ``slot_idx``: the place of the lecture time that the lab is at, or a
      number below zero where it is at the time of no lecture.
    * Labs must be on a different day than lectures of the same course.
    """
    slots = _get_slots(slot_config)
    lab_slots = (
        _get_slots(lab_slot_config) if lab_slot_config else placeable_slots(DEFAULT_LAB_SLOTS)
    )
    num_meetings = len(pattern)

    # All ways to pick *num_meetings* distinct days from the 5-day week.
    # Sort so combos with at least 1 gap day between meetings come first.
    # E.g. (SUN,TUE) before (SUN,MON) — avoids consecutive-day meetings.
    _DAY_IDX = {d: i for i, d in enumerate(WEEKDAYS)}

    def _day_spacing_score(combo: tuple[str, ...]) -> int:
        """Mild preference for non-consecutive days — easily overridden.

        Previously +10 per consecutive-day pair, which dominated the
        ordering and drove every 3-meeting course onto SUN+TUE+THU,
        leaving MON/WED labs empty. Dropped to +1 so SUN+TUE+THU still
        ranks marginally above MON+TUE+WED as a first try, but any
        stronger signal (room availability, student conflicts, same-
        course spread, slot-density load balance) comfortably overrides
        it — so MON/WED labs can be filled when SUN/TUE/THU is full.
        """
        indices = sorted(_DAY_IDX[d] for d in combo)
        penalty = 0
        for j in range(len(indices) - 1):
            if indices[j + 1] - indices[j] == 1:
                penalty += 1
        return penalty

    day_combos = sorted(combinations(WEEKDAYS, num_meetings), key=_day_spacing_score)

    # Build set of blocked (day, start) pairs for fast lookup
    _blocked_set: set[tuple[str, str]] = set()
    if blocked_slots:
        for bs in blocked_slots:
            _blocked_set.add((bs.get("day", ""), bs.get("start", "")))

    # For each meeting duration, pre-compute which (slot_idx, start, end)
    # positions are feasible. Every slot in the grid is a feasible cell; the
    # only exclusions applied here are the user's blocked_slots.
    lecture_positions = [(i, s["start"], s["end"]) for i, s in enumerate(slots)]

    def _open(day: str, pos: tuple) -> bool:
        """A blocked slot never; with rules, nor a cell the teacher may not teach."""
        return (day, pos[1]) not in _blocked_set and (
            cell_blocked is None or not cell_blocked(day, pos[1], pos[2])
        )

    lab_positions = [(i, s["start"], s["end"]) for i, s in enumerate(lab_slots)]

    lab_at = _matching_places(lecture_positions, lab_positions)
    lecture_at = _matching_places(lab_positions, lecture_positions)

    def _same_hour(place: int, first_grid: list[tuple], grid: list[tuple]) -> int | None:
        """The place in ``grid`` of the class time at ``place`` of the first meeting's grid."""
        if grid is first_grid:
            return place
        return (lab_at if grid is lab_positions else lecture_at)[place]

    def _week(days: tuple[str, ...], grids: list[list[tuple]], cells: tuple | list) -> list[dict]:
        """The meetings of one week. A lab says at which lecture's class time it is
        (``hour_idx``) where its place in its own grid would say something else."""
        lectures = [
            pos[0] for grid, pos in zip(grids, cells, strict=True) if grid is not lab_positions
        ]
        week = []
        for day, grid, pos in zip(days, grids, cells, strict=True):
            meeting = {"day": day, "start": pos[1], "end": pos[2], "slot_idx": pos[0]}
            if grid is lab_positions:
                other_hour = -1 - pos[0] if pos[0] in lectures else pos[0]
                hour = next((at for at in lectures if lab_at[at] == pos[0]), other_hour)
                if hour != pos[0]:
                    meeting["hour_idx"] = hour
            week.append(meeting)
        return week

    # Generate all unique permutations of the pattern so the lab can be
    # on any day (first, middle, or last meeting of the week).
    from itertools import permutations as _perms

    if len(set(pattern)) > 1:
        seen_pats: set[tuple[int, ...]] = set()
        pattern_variants = []
        for perm in _perms(pattern):
            if perm not in seen_pats:
                seen_pats.add(perm)
                pattern_variants.append(list(perm))
    else:
        pattern_variants = [pattern]

    all_options: list[list[dict]] = []

    if complete:
        seen: set[tuple] = set()
        for current_pattern in pattern_variants:
            grids = [lab_positions if d > 75 else lecture_positions for d in current_pattern]
            for days in day_combos:
                open_cells = [
                    [pos for pos in grids[m_idx] if _open(days[m_idx], pos)]
                    for m_idx in range(num_meetings)
                ]
                for cells in product(*open_cells):
                    signature = tuple(
                        (days[m_idx], pos[1], pos[2]) for m_idx, pos in enumerate(cells)
                    )
                    if signature in seen:
                        continue
                    seen.add(signature)
                    all_options.append(_week(days, grids, cells))
                    if first_only:
                        return all_options
        return all_options

    for current_pattern in pattern_variants:
        slot_options_per_duration = [
            lab_positions if d > 75 else lecture_positions for d in current_pattern
        ]

        for days in day_combos:
            # Iterate over every feasible slot position for the *first* meeting;
            # subsequent meetings try to keep its class time (time consistency)
            # and fall back to their first available position.
            for first_pos in slot_options_per_duration[0]:
                chosen: list[tuple] = []

                for day, positions in zip(days, slot_options_per_duration, strict=True):
                    target_slot_idx = _same_hour(
                        first_pos[0], slot_options_per_duration[0], positions
                    )
                    at_hour = (p for p in positions if p[0] == target_slot_idx and _open(day, p))
                    cell = next(at_hour, None) or next(
                        (p for p in positions if _open(day, p)), None
                    )
                    if cell is None:
                        break
                    chosen.append(cell)

                if len(chosen) == num_meetings:
                    all_options.append(_week(days, slot_options_per_duration, chosen))

    return all_options


def generate_meeting_options(
    pattern: list[int],
    slot_config: list[dict],
    lab_slot_config: list[dict] | None = None,
    blocked_slots: list[dict] | None = None,
) -> list[list[dict]]:
    """Public wrapper for generating complete weekly meeting patterns."""

    return _generate_meeting_options(pattern, slot_config, lab_slot_config, blocked_slots)


# ── Placement Strategies ─────────────────────────────────────────
#
# Each strategy adjusts how the scoring tuple is weighted.
# The auto_place_board function applies these weights when comparing options.

STRATEGIES: dict[str, dict] = {
    "compact": {
        "label": "Compact",
        "description": "Pack courses back-to-back, minimize idle time between classes",
        "gap_multiplier": 10,  # very strong gap penalty
        "slot_preference": 0,  # no slot position preference
    },
    "morning": {
        "label": "Morning-first",
        "description": "Pack courses into early slots, free afternoons for study",
        "gap_multiplier": 2,  # low gap penalty (gaps less important than being early)
        "slot_preference": 50,  # very strong preference for early slots
    },
    "balanced": {
        "label": "Balanced",
        "description": "Moderate gaps, try to use fewer days per course",
        "gap_multiplier": 5,  # moderate gap penalty
        "slot_preference": 0,
    },
    "optimal": {
        "label": "CP-SAT (per-board)",
        "description": "OR-Tools CP-SAT solve per board, time-limited — optimal within "
        "each board's budget, not a global optimum (slower)",
        "gap_multiplier": 10,
        "slot_preference": 0,
    },
    "hybrid": {
        "label": "Hybrid (Greedy + Annealing)",
        "description": "Greedy build + simulated-annealing improvement",
        "gap_multiplier": 10,
        "slot_preference": 0,
    },
    "load_balanced": {
        "label": "Load-Balanced",
        "description": "Equalize daily course load — no heavy/light days",
        "gap_multiplier": 5,
        "slot_preference": 0,
    },
    "adaptive": {
        "label": "Adaptive (Greedy + SA)",
        "description": "Greedy baseline → simulated-annealing polish",
        "gap_multiplier": 10,
        "slot_preference": 0,
    },
}

DEFAULT_STRATEGY = "compact"


def _to_min(t: str) -> int:
    """Convert an "HH:MM" string to total minutes since midnight.

    This is a local helper identical in behaviour to ``_to_minutes`` from
    ``timetable_workspace``, duplicated here to avoid an extra import in
    the hot scoring loop.
    """
    h, m = t.split(":")
    return int(h) * 60 + int(m)


def _placed_same_course_windows(
    placed_schedule: list[tuple[str, str, str, str, str]],
    my_code: str,
):
    return [
        make_meeting_window(
            my_code, entry[0], entry[1], entry[2], entry[4] if len(entry) > 4 else ""
        )
        for entry in placed_schedule
        if len(entry) > 3 and entry[3] == my_code
    ]


def _option_same_course_windows(option: list[dict], my_code: str, my_section: str = ""):
    return [
        make_meeting_window(my_code, meeting["day"], meeting["start"], meeting["end"], my_section)
        for meeting in option
    ]


def _same_course_overlap_context(
    option: list[dict],
    placed_schedule: list[tuple[str, str, str, str, str]],
    my_code: str,
    my_section: str = "",
) -> dict | None:
    """Return trace context if this option overlaps an existing same-course section
    it may not share a time with. ``my_section``: the V2 id of the section."""
    overlap = first_overlapping_same_course_window(
        _option_same_course_windows(option, my_code, my_section),
        _placed_same_course_windows(placed_schedule, my_code),
    )
    if overlap is not None:
        _candidate, existing = overlap
        return {
            "clashing_section": my_code,
            "same_course": True,
            "existing_day": existing.day,
            "existing_start": f"{existing.start_min // 60:02d}:{existing.start_min % 60:02d}",
            "existing_end": f"{existing.end_min // 60:02d}:{existing.end_min % 60:02d}",
        }
    return None


def _hhmm_to_min(value: str) -> int:
    """``"09:00"`` → 540. Returns -1 on malformed input."""
    try:
        hh, mm = value.split(":", 1)
        return int(hh) * 60 + int(mm)
    except (ValueError, AttributeError):
        return -1


def _day_gap_min(meetings: list[tuple[int, int]]) -> int:
    """Idle minutes between consecutive (start_min, end_min) meetings on one day.
    Mirrors ``_compute_day_gap`` in the student-assignment evaluator."""
    if len(meetings) <= 1:
        return 0
    ordered = sorted(meetings)
    return sum(max(0, ordered[i + 1][0] - ordered[i][1]) for i in range(len(ordered) - 1))


# Opt-in per placer call: Generate's candidate generation and the re-placement of its winner
# switch it on; every other caller (the required-section retry, manual auto-place, the comparison
# engines) places exactly as before.
_align_shared_section_days: ContextVar[bool] = ContextVar(
    "align_shared_section_days", default=False
)

#: Soft-cost units (the placer's student-gap scale) one teaching day beyond the day-off policy's
#: four costs a shared section's teacher: low enough that no overlap, clash or room term is ever
#: outweighed (those sit in higher score positions), high enough to beat density and gap terms.
FIFTH_DAY_WEIGHT = 300


@contextmanager
def aligning_shared_section_days(on: bool = True) -> Iterator[None]:
    """Within the block, a section already placed on another board of the scenario is placed so
    that its teacher keeps at most the day-off policy's four working days where an option allows
    it (while the day-off policy is active). Not inherited by a worker thread."""
    token = _align_shared_section_days.set(bool(on))
    try:
        yield
    finally:
        _align_shared_section_days.reset(token)


def _option_fifth_day_cost(
    option: list[dict],
    instructor_ids,
    schedule: dict[object, set[tuple[str, str, int, int]]],
    max_days: int,
) -> int:
    """Teaching days ``option`` would give the teachers ``instructor_ids`` beyond ``max_days``.

    A teacher who works ``max_days`` days or fewer so far and would work more with the option
    costs the days over; one who already works more has nothing left to lose and costs nothing.
    ``schedule`` is the placer's ``instructor_schedule_full``
    (teacher -> ``{(section, DAY, start, end)}``).
    """
    option_days = {m["day"].upper() for m in option}
    cost = 0
    for iid in instructor_ids:
        worked = {day for _section, day, _start, _end in schedule.get(iid, ())}
        if len(worked) > max_days:
            continue
        cost += max(0, len(worked | option_days) - max_days)
    return cost


def _option_instructor_gap_delta(
    option: list[dict],
    instructor_ids: set,
    instr_placed: dict[object, list[tuple[str, int, int]]],
) -> int:
    """Extra instructor idle minutes that placing ``option`` would introduce,
    summed over the section's instructors.

    For each instructor, on each day the option touches, the delta is
    ``gap(existing_day + option_day) − gap(existing_day)`` — i.e. only the idle
    time this placement *adds* to that instructor's day, mirroring how the
    greedy student-gap term scores against ``placed_schedule``. ``instr_placed``
    maps instructor id → list of (day, start_min, end_min) already committed.
    """
    if not instructor_ids:
        return 0
    opt_by_day: dict[str, list[tuple[int, int]]] = defaultdict(list)
    for m in option:
        s = _hhmm_to_min(m["start"])
        e = _hhmm_to_min(m["end"])
        if s >= 0 and e >= 0:
            opt_by_day[m["day"]].append((s, e))
    if not opt_by_day:
        return 0

    total = 0
    for iid in instructor_ids:
        existing_by_day: dict[str, list[tuple[int, int]]] = defaultdict(list)
        for day, s, e in instr_placed.get(iid, ()):  # type: ignore[union-attr]
            existing_by_day[day].append((s, e))
        for day, opt_meetings in opt_by_day.items():
            base = existing_by_day.get(day, [])
            total += _day_gap_min(base + opt_meetings) - _day_gap_min(base)
    return total


def _same_course_back_to_back_penalty(
    option: list[dict],
    placed_schedule: list[tuple[str, str, str, str, str]],
    my_code: str,
    my_section: str = "",
) -> int:
    return same_course_candidate_penalty(
        _option_same_course_windows(option, my_code, my_section),
        _placed_same_course_windows(placed_schedule, my_code),
    )


_WEEKDAY_INDEX = {day: index for index, day in enumerate(WEEKDAYS)}


def _section_day_spread_penalty(option: list[dict], weight: int) -> int:
    """Soft cost of a section's own meetings sitting on consecutive weekdays.

    Owner wish 2026-10-25 (``TIMETABLE_SECTION_DAY_SPREAD``). It joins the soft-cost
    bucket, below every hard, same-course and overlap term. THU->SUN does not wrap.
    ``weight`` 0 is the flag-off state and costs nothing.

    - 2 meetings: ``weight`` when the two days are adjacent, else 0.
    - 3 meetings: ``weight`` per adjacent pair, plus ``weight`` more when BOTH
      neighbours are adjacent (all three in a row), so SUN+MON+TUE costs
      ``3 * weight``, SUN+MON+WED (two and one) costs ``weight`` and SUN+TUE+THU
      (fully spread) costs 0. The owner accepts "two and one", at a penalty.
    - 1 meeting, or 4+ meetings (four in five days cannot avoid adjacency): 0.
    """
    if not weight or len(option) not in (2, 3):
        return 0
    indices = []
    for meeting in option:
        index = _WEEKDAY_INDEX.get(meeting["day"])
        if index is None:
            return 0
        indices.append(index)
    indices.sort()
    pairs = sum(1 for a, b in zip(indices, indices[1:], strict=False) if b - a == 1)
    return weight * pairs + (weight if pairs == 2 else 0)


# Rank added to the FIRST score element of a three-meeting option that sits on three
# consecutive weekdays, under ``TIMETABLE_SECTION_DAY_SPREAD``. It is a guard like the
# teacher guard (1e9), only smaller: such an option is chosen when NO other option
# exists, so the rule can never leave a section unplaced.
DAY_RUN_GUARD_RANK = 10**6

# Rank added to the FIRST score element of an option a section's FIXED teacher (a pin
# or a teacher-frozen section) is forbidden to teach, under
# ``TIMETABLE_INSTRUCTOR_AVAILABILITY``: above the teacher guard (1e9), so such an
# option is chosen only when every other option is gone, and the section is placed
# (reported "rule cannot be met") rather than left unplaced. It is added once per
# forbidden meeting, so the fallback breaks the rule as few times as it can (the
# persist guard and the run gates compare that count). An ENGINE teacher's
# forbidden option is filtered out instead (``INSTRUCTOR_UNAVAILABLE``).
AVAILABILITY_GUARD_RANK = 10**12

#: Marks the end of an option tier in ``auto_place_board``'s candidate list (fix
#: plan D-C, D-B): never an option, never scored.
_NEXT_TIER = object()


def _option_is_day_run(option: list[dict]) -> bool:
    """True iff a three-meeting option sits on three consecutive weekdays."""
    return len(option) == 3 and days_form_day_run(meeting["day"] for meeting in option)


def _availability_context(availability, instructor_ids, option) -> dict:
    """``INSTRUCTOR_UNAVAILABLE``'s context: the first teacher and meeting of
    ``option`` a teaching-time rule forbids."""
    for meeting in option:
        for day, start, end in option_meetings([meeting]):
            for iid in instructor_ids:
                if availability.blocks(iid, day, start, end):
                    return {
                        "instructor_id": iid,
                        "day": meeting["day"],
                        "start": meeting["start"],
                        "end": meeting["end"],
                    }
    return {}


def _forbidden_meetings(availability, instructor_ids, option) -> int:
    """How many meetings of ``option`` some teacher of ``instructor_ids`` may not teach."""
    return sum(
        1
        for day, start, end in option_meetings(option)
        if any(availability.blocks(iid, day, start, end) for iid in instructor_ids)
    )


def _meeting_signature(option) -> tuple:
    return tuple((m["day"], m["start"], m["end"]) for m in option)


def _score_option(
    option: list[dict],
    placed_masks: list[tuple[str, int]],
    course_students: dict[str, set[int]],
    my_students: set[int],
    my_code: str = "",
    placed_schedule: list[tuple[str, str, str, str, str]] | None = None,
    other_sections_masks: list[tuple[str, int]] | None = None,
    is_online: bool = False,
    online_codes_in_group: set[str] | None = None,
    overlap_matrix: dict | None = None,
    slot_density: dict[str, int] | None = None,
    late_nudge: bool = True,
    my_section: str = "",
) -> tuple[int, int, int, int, int, int]:
    """Score a candidate meeting option.  **Lower is better.**

    The returned 6-tuple is compared lexicographically by the caller, so
    earlier elements dominate.  The ordering encodes priority:

    1. ``hard_conflict`` -- highest priority.  Direct bitmask overlap with
       an already-placed section in the *same student group*.  Any non-zero
       value here means students physically cannot attend both courses.
    2. ``same_course_overlap`` -- overlap with another section of the *same*
       course code across all groups.  A single instructor typically teaches
       all sections, so they must not collide.
    3. ``student_gap`` -- total idle minutes between consecutive on-campus
       meetings for the student group on each day.  Large gaps waste student
       time.  Online courses are excluded from this calculation because
       students need not be on campus for them.
    4. ``instructor_spread`` -- online-course scheduling preference.  For
       online courses, earlier slot indices receive higher penalty, pushing
       them toward the end of the day so students can leave campus first.
    5. ``time_variance`` -- number of distinct slot indices used minus one.
       Zero means all meetings happen at the same time of day across
       different weekdays, which is easier for students to remember.
    6. ``student_overlap_penalty`` -- sum of shared-student counts across
       overlapping course pairs (semi-hard).  Returned last here; the
       caller (``auto_place_board``) re-weights it and reorders it into
       final-tuple position 3 so it dominates gap/density but not the
       same-course constraints.

    Parameters
    ----------
    option : list[dict]
        A candidate set of meetings (from ``_generate_meeting_options``).
    same_group_masks : list[tuple[str, int]]
        ``(course_code, bitmask)`` pairs for sections already placed in
        the *same* student group.
    course_students : dict[str, set[int]]
        Mapping of course code to the set of student IDs enrolled in that
        course (used for future weighted-conflict scoring -- currently
        reserved).
    my_students : set[int]
        Student IDs enrolled in the course being placed (reserved for
        weighted scoring).
    my_code : str
        Course code of the section being placed.
    same_group_schedule : list[tuple[str, str, str]] | None
        ``(day, start, end)`` triples of meetings already placed in the
        same student group, used for gap calculation.
    other_sections_masks : list[tuple[str, int]] | None
        ``(course_code, bitmask)`` pairs for *all* sections placed so far
        across *all* groups.  Used to detect same-course overlap.
    is_online : bool
        Whether the course being placed is delivered online.
    online_codes_in_group : set[str] | None
        Course codes flagged as online within the current group (reserved
        for future per-entry gap filtering).
    late_nudge : bool
        Whether an online course's options are pushed toward later slots
        (``instructor_spread``). False when its options are the online evening
        windows (``TIMETABLE_ONLINE_EVENING_WINDOWS``): they are all after
        campus hours, so the nudge would only make Online 3 win every tie.
    my_section : str
        The V2 id of the section being placed: with the same-time rule in force
        only the sections of its own teacher pull it onto their days.

    Returns
    -------
    tuple[int, int, int, int, int, int]
        ``(hard_conflict, same_course_overlap, student_gap,
        instructor_spread, time_variance)``
    """
    _online_in_group = online_codes_in_group or set()

    # Build a combined bitmask for all meetings in this option.
    # Each bit represents a 5-minute block on a specific day (see _time_mask).
    total_mask = 0
    for m in option:
        total_mask |= _time_mask(m["day"], m["start"], m["end"])

    # ── (1) Cross-course student overlap: weighted soft penalty ────────
    # Accumulated into student_overlap_penalty and added to the gap bucket
    # (position 2) so it competes with gap/density/room on a level field.
    # NOT lexicographically dominant — a slightly higher overlap count
    # can be accepted if the gap/room/density picture is much better.
    from core.services.timetable_overlap import shared_student_count as _ssc_score

    hard_conflict = 0  # reserved for future use
    student_overlap_penalty = 0
    for placed_code, placed_mask in placed_masks:
        if total_mask & placed_mask:
            if placed_code == my_code:
                continue  # same course handled in (2) below
            shared = _ssc_score(overlap_matrix, my_code, placed_code) if overlap_matrix else 0
            if shared > 0:
                student_overlap_penalty += shared

    # ── (2) Same-course overlap across ALL groups ─────────────────────
    # Prevents the same instructor from being double-booked, and pushes
    # sibling sections (S1/S2/S3 of the same course) onto the same day
    # so the instructor isn't scattered across the week. With the same-time
    # rule in force the hard filter lets through an overlap with a section of
    # another teacher: it costs 1 here, so it is taken when it is the better
    # week, not by accident.
    same_course_overlap = 0
    if other_sections_masks:
        for other_code, other_mask in other_sections_masks:
            if other_code == my_code and (total_mask & other_mask):
                same_course_overlap += 1
    # Different-day penalty: for every already-placed section of the
    # same course code NOT sharing a day with this candidate, add a
    # large penalty. Weight 1000 per pair — large enough to dominate
    # instructor_spread/time_variance but below hard overlap (+1 would
    # be counted hundreds-of-times in overlap).
    if placed_schedule:
        option_days = {m["day"] for m in option}
        same_course_days: dict[str, bool] = {}
        for entry in placed_schedule:
            entry_code = entry[3] if len(entry) > 3 else ""
            if entry_code != my_code or not belong_together(
                my_section, entry[4] if len(entry) > 4 else ""
            ):
                continue
            entry_day = entry[0]
            same_course_days.setdefault(entry_day, False)
            if entry_day in option_days:
                same_course_days[entry_day] = True
        for shared in same_course_days.values():
            if not shared:
                same_course_overlap += 1000

    # ── (3) Student gap: idle minutes between on-campus classes ───────
    # Online courses are excluded because students do not need to be
    # physically present.  When placing an online course (is_online=True),
    # it is not added to the day's interval list, so it does not inflate
    # the gap metric.
    day_intervals: dict[str, list[tuple[int, int]]] = defaultdict(list)
    if placed_schedule:
        for entry in placed_schedule:
            d, s, e = entry[0], entry[1], entry[2]
            entry_code = entry[3] if len(entry) > 3 else ""
            # Only include gaps with courses that share students
            if (
                overlap_matrix
                and entry_code
                and _ssc_score(overlap_matrix, my_code, entry_code) == 0
            ):
                continue
            day_intervals[d].append((_to_min(s), _to_min(e)))

    if not is_online:
        # On-campus course: include its meetings in the gap calculation.
        for m in option:
            day_intervals[m["day"]].append((_to_min(m["start"]), _to_min(m["end"])))

    # Calculate idle gaps. The midday break (11:45→13:00 = 75min) is
    # treated as a REAL gap — the algorithm should try to keep all
    # courses either before or after the break on each day.
    MIDDAY_END = 13 * 60  # 13:00

    student_gap = 0
    for _day, intervals in day_intervals.items():
        if len(intervals) >= 2:
            intervals.sort()
            has_morning = any(s < MIDDAY_END for s, e in intervals)
            has_afternoon = any(s >= MIDDAY_END for s, e in intervals)
            crosses_midday = has_morning and has_afternoon

            for i in range(len(intervals) - 1):
                idle = intervals[i + 1][0] - intervals[i][1]
                if idle > 0:
                    # Extra penalty for crossing the midday break
                    if crosses_midday and idle >= 60:
                        student_gap += idle * 2  # double penalty
                    else:
                        student_gap += idle

    # ── (4) Slot position preference + load balancing ─────────────────
    # Online courses: penalise early slots (push to late).
    # Non-online courses:
    #   - Gradient morning preference: 09:00 ideal, latest slot worst.
    #     This tiles mornings first when student-conflicts don't block,
    #     relieving peak mid-day saturation.
    #   - Slot-density load balancing: already-busy slots cost more, so
    #     the optimiser spreads horizontally rather than stacking every
    #     section at one peak slot (e.g. MON 14:30).
    # Keyed by ``m["start"]`` directly to avoid a slot-grid divergence: a
    # lab meeting's ``slot_idx`` indexes into DEFAULT_LAB_SLOTS (09:00,
    # 10:45, 13:00, 14:45, 16:30), not DEFAULT_SLOTS, so an index-based
    # gradient would silently mis-price labs (e.g. Lab 5 at 16:30 would
    # receive the lecture-slot-5 weight of 4 instead of the 8 it deserves
    # as the latest slot of its grid). Looking up by start time covers
    # both grids consistently.
    _SLOT_PENALTY_BY_START = {
        "09:00": 0,
        "10:30": 1,
        "10:45": 1,
        "10:50": 1,
        "13:00": 2,
        "14:30": 4,
        "14:45": 4,
        "16:00": 8,
        "16:30": 8,
    }
    instructor_spread = 0
    if is_online:
        if late_nudge:
            for m in option:
                instructor_spread += 10 - m["slot_idx"]
    else:
        for m in option:
            instructor_spread += _SLOT_PENALTY_BY_START.get(m["start"], 8)
            if slot_density is not None:
                instructor_spread += slot_density.get(m["start"], 0) * 2

    # ── (5) Time consistency across days ──────────────────────────────
    # Zero if all meetings have the same place in their list of class times; +1
    # for each additional one. (A lab with ``hour_idx``: its lectures' place.)
    slot_indices = [m.get("hour_idx", m["slot_idx"]) for m in option]
    time_variance = len(set(slot_indices)) - 1

    return (
        hard_conflict,
        same_course_overlap,
        student_gap,
        instructor_spread,
        time_variance,
        student_overlap_penalty,
    )


def _classify_pr3_alternative(
    option: tuple[dict, ...],
    placed_schedule: list[tuple[str, str, str, str, str]],
    course_students: dict[str, set],
    my_students: set,
) -> tuple[str, dict] | None:
    """Return ``(rejection_code, context)`` for a candidate option or ``None``.

    Commit-3 classifier: inspects each meeting of the option against
    already-placed meetings and returns the first hard reason that
    explains why this option would be a worse placement than the winner.
    Only known-sentinel codes are emitted — acceptance bar #2.

    Covered today:
    - ``STUDENT_CONFLICT`` — at least one shared student between this
      option and a placed section at the same day+time.
    - ``ROOM_OCCUPIED`` — same day+time as a placed section (no shared
      students). Falls out of the assumption that rooming contention
      dominates when multiple sections want the same slot; the PR2 room
      oracle would refine this with ``ROOM_BUFFER_REJECT`` etc. but
      post-placement re-check would duplicate feasibility work.

    Not covered here (emitted elsewhere):
    - ``INSTRUCTOR_CLASH`` — PR4 commit 3 lands real emission in the
      candidate-scoring loop (flag-gated on
      ``TIMETABLE_PR4_INSTRUCTOR_CLASH_ENABLED``). The loop accumulates
      clashes in ``pr4_instructor_rejected`` and surfaces them via
      ``_build_pr3_alternatives`` without going through this classifier.

    Returns ``None`` if no hard reason applies — the option was
    feasibility-clean and just lost on score. Those options are
    excluded from the trace to keep rejection codes meaningful.
    """
    from core.services.timetable_validation import _overlaps

    for m in option:
        for ps in placed_schedule:
            p_day, p_start, p_end, p_code = ps[:4]
            if p_day != m["day"]:
                continue
            if not _overlaps(m["start"], m["end"], p_start, p_end):
                continue
            # Same day + overlapping interval → hard clash.
            p_students = course_students.get(p_code, set())
            shared = my_students & p_students
            if shared:
                return STUDENT_CONFLICT, {
                    "clashing_section": p_code,
                    "shared_student_count": len(shared),
                }
            return ROOM_OCCUPIED, {"occupying_section": p_code}
    return None


def _normalise_baseline_map(
    baseline_placements: dict,
) -> dict[str, BaselinePlacement]:
    """Convert a caller-supplied baseline map into
    ``dict[str, BaselinePlacement]``.

    Accepts either dataclass instances or plain dicts
    (``{"day", "start_time", "end_time", ...}``) — fixture loaders and
    ad-hoc callers tend to pass dicts; production callers may pass the
    dataclass directly. Both shapes land in the same normalised form so
    the retention path below has one type to worry about.
    """
    out: dict[str, BaselinePlacement] = {}
    for section_code, entry in baseline_placements.items():
        if isinstance(entry, BaselinePlacement):
            out[section_code] = entry
            continue
        if not isinstance(entry, dict):
            continue
        if "|" in section_code:
            course_code, section = section_code.split("|", 1)
        else:
            course_code = section_code
            section = entry.get("section", "S1")
        # Day is uppercased to match ``WEEKDAYS`` ("SUN", "MON", …) that
        # ``_generate_meeting_options`` stamps into every candidate
        # option. Without this, fixture-style ``"Sun"`` / ``"Mon"`` never
        # pair with the option dicts and warm-start silently no-ops.
        out[section_code] = BaselinePlacement(
            course_code=course_code,
            section=section,
            day=str(entry.get("day", "")).upper(),
            start_time=str(entry.get("start_time", "")),
            end_time=str(entry.get("end_time", "")),
        )
    return out


def _build_pr3_alternatives(
    *,
    scored_options: list[tuple[tuple, tuple[dict, ...]]],
    winning_option: tuple[dict, ...],
    placed_schedule: list[tuple[str, str, str, str, str]],
    course_students: dict[str, set],
    my_students: set,
    my_code: str,
    meeting_results: list[dict],
    instructor_rejected: list[tuple[tuple[dict, ...], str, dict]] | None = None,
) -> list[Alternative]:
    """Build up to 3 ``Alternative`` entries for a placed section.

    Ordering rules (ChatGPT commit-3 ruling F1, extended in PR4 commit 3):
    - Instructor-clash rejected options come first — a "hard-filter,
      never scored" bucket surfaced ahead of scored losers.
    - Scored losers follow, ordered by ascending score (best-rejected
      first) — the option that would have scored next-best after the
      winner appears first.

    Capped at 3 total. The trace stops producing alternatives beyond
    that; this is a fixed cap per the DoR (not configurable).
    """
    alternatives: list[Alternative] = []
    for opt, code, context in (instructor_rejected or [])[:3]:
        if len(alternatives) >= 3:
            return alternatives
        first_m = opt[0]
        alternatives.append(
            Alternative(
                day=first_m["day"],
                start_time=first_m["start"],
                end_time=first_m["end"],
                room="",
                rejection_code=code,
                rejection_context=context,
            )
        )

    losers = sorted(
        (entry for entry in scored_options if entry[1] is not winning_option),
        key=lambda entry: entry[0],
    )
    for _score, opt in losers:
        if len(alternatives) >= 3:
            break
        classified = _classify_pr3_alternative(opt, placed_schedule, course_students, my_students)
        if classified is None:
            continue
        code, context = classified
        first_m = opt[0]
        alternatives.append(
            Alternative(
                day=first_m["day"],
                start_time=first_m["start"],
                end_time=first_m["end"],
                room="",
                rejection_code=code,
                rejection_context=context,
            )
        )

    # Avoid unused-parameter warnings — ``my_code`` and ``meeting_results``
    # are reserved for future classifier extensions (same-course overlap,
    # room-specific rejection refinement). Kept as keyword args so commit
    # 4/5 can extend without changing the signature.
    del my_code, meeting_results
    return alternatives


def _board_seed_scope(board: DeliveryBoard) -> str:
    """Logical cohort identity; regenerated database primary keys do not enter RNGs."""
    programmes = ",".join(sorted(p.strip() for p in (board.program or "").split(",") if p.strip()))
    return f"term={board.nominal_term}:programmes={programmes}:type={board.board_type}"


def _count_filter_rejection(rejections: dict[str, list], code: str, context: dict) -> None:
    """Tally one option a hard filter removed; the first context is kept as the example."""
    rejections.setdefault(code, [0, context])[0] += 1


# ── English access: the steering of one attempt, and the fallback ─────────


@dataclass(frozen=True)
class _EnglishMode:
    """How one attempt of a board steers for English access (design E.22-E.24)."""

    name: str
    #: Every English-policy section before the round robin (E.22).
    first: bool
    #: The AM/PM seat balance (E.23), also gated by TIMETABLE_ENGLISH_BUNDLE_BALANCE.
    balance: bool
    #: ``english_access_guard_rank`` in score[0] and in the warm-start check (E.24).
    guard: bool


_ENGLISH_FULL = _EnglishMode("full", first=True, balance=True, guard=True)
_ENGLISH_NO_BALANCE = _EnglishMode("no_balance", first=True, balance=False, guard=True)
_ENGLISH_OFF = _EnglishMode("off", first=False, balance=False, guard=False)


@dataclass
class _EnglishRun:
    """One attempt of a board: its steering (in) and the ledger it ended with
    (out; None when nothing English is in play)."""

    mode: _EnglishMode
    ledger: GreedyEnglishAccess | None = None
    #: An English-policy section was among the ones to place (else English
    #: first and the balance change nothing: "full" is "no_balance").
    english_to_place: bool = False


def auto_place_board(
    board_id: int,
    strategy: str = DEFAULT_STRATEGY,
    baseline_placements: dict | None = None,
) -> dict:
    """Auto-place all unplaced sections on a single delivery board.

    With ``TIMETABLE_ENGLISH_ACCESS_RULE`` on this is
    :func:`_auto_place_board_english` (the English steering, never at the cost
    of a placed section); off, the placer alone, exactly as before the rule.
    The placer (:func:`_auto_place_board`) operates on one board (one nominal
    term-level) and proceeds as follows:

    1. Load the board's scenario, slot configuration, and section budgets
       (sorted by descending ``total_demand`` so high-demand courses get
       first pick of slots).
    2. Build a ``course_students`` map from canonical course requests -- this
       records which students need each course and drives conflict scoring.
    3. Pre-compute feasible meeting options for every course (respecting
       credit hours, blocked slots, etc.).
    4. Place sections in **round-robin by group index**: all S1 sections
       first (round 1), then all S2 sections (round 2), and so on.
       Within each round, courses are sorted by credit hours descending
       (4-credit courses first) then by student count, so the most
       constrained courses claim slots first.
    5. For each section to place, score every candidate option against the
       current state of the board using ``_score_option``, pick the
       minimum-score option, and persist it as ``TermSection`` +
       ``TermSectionMeeting`` + ``SectionPlacement`` rows.

    Parameters
    ----------
    board_id : int
        Primary key of the ``DeliveryBoard`` to populate.

    Returns
    -------
    dict
        ``{"placed": int, "skipped": int, "placements": list[dict]}``
        where each placement dict contains ``course_code``, ``section``,
        ``credit_hours``, ``meetings`` (list of day/start/end dicts),
        and ``conflict_score``.
    """
    if not is_english_access_rule_enabled():
        return _auto_place_board(board_id, strategy, baseline_placements)
    return _auto_place_board_english(board_id, strategy, baseline_placements)


def _english_outcome(result: dict, run: _EnglishRun) -> tuple[int, int]:
    """What the fallback compares: (unplaced sections, V after the call)."""
    violations = run.ledger.violations if run.ledger is not None else 0
    return int(result.get("unplaced_count") or 0), violations


def _restore_run_state(scenario_id: int, released: dict) -> None:
    """After an attempt was undone (its savepoint rolled back): the run's
    in-memory state as the board's call found it. The sections the run released
    from their engine teacher (``release_in_run``) are those of before the
    attempt, and the one-teacher scope reads the restored board again."""
    from core.services.section_teacher_assignment import invalidate_scope, restore_releases

    restore_releases(scenario_id, released)
    invalidate_scope(scenario_id)


def _auto_place_board_english(
    board_id: int, strategy: str, baseline_placements: dict | None
) -> dict:
    """The placer with the English steering; English never costs a placed section.

    The first attempt steers fully (English first, the AM/PM balance, the
    guard). When something English is in play and the attempt leaves a section
    unplaced, the attempt is undone in its own savepoint (so only what this call
    wrote goes; it never wrote a locked, pre-placed or other board's row other
    than through the placer's own writes, which go with it) and the board is
    placed again from the same state: without the balance, then with no English
    steering at all (the rule-off order, no balance, no guard; its ledger still
    measures V). The attempt with the fewest unplaced sections, then the lowest
    V, then the first, is kept (lead decision D1: placement completeness ranks
    above V). Each attempt is deterministic (its tie streams are keyed per
    section), so a kept attempt that was not the last one run is placed again.
    The sections the kept attempt left unplaced leave the projection of the
    pass's later boards (``record_unplaced``).
    """
    scenario_id = (
        DeliveryBoard.objects.filter(pk=board_id).values_list("scenario_id", flat=True).first()
    )
    if scenario_id is None:
        return _auto_place_board(board_id, strategy, baseline_placements)
    released = released_sections(scenario_id)

    def attempt(mode: _EnglishMode, keep) -> tuple[_EnglishRun, dict, tuple[int, int], bool]:
        run = _EnglishRun(mode)
        with transaction.atomic():
            result = _auto_place_board(board_id, strategy, baseline_placements, english=run)
            outcome = _english_outcome(result, run)
            kept = keep(run, outcome)
            if not kept:
                transaction.set_rollback(True)
        if not kept:
            _restore_run_state(scenario_id, released)
        return run, result, outcome, kept

    # Kept at once when nothing English is in play, nothing is left unplaced, or
    # every missing section had no meeting option at all (never tried, so no
    # steering could have placed it): the fallback only re-places a board where
    # a section was tried and left unplaced (``left_unplaced`` beyond ``untried``).
    run, result, outcome, kept = attempt(
        _ENGLISH_FULL,
        lambda run, outcome: (
            run.ledger is None
            or outcome[0] == 0
            or sum(run.ledger.left_unplaced.values()) <= sum(run.ledger.untried.values())
        ),
    )
    if kept:
        if run.ledger is not None:
            record_unplaced(scenario_id, run.ledger.left_unplaced)
        return result

    # Without the balance flag, or with no English section to place (the balance
    # prices English options only, and English first then keeps the round
    # robin's order), "no_balance" places exactly as "full": not run again.
    modes = [
        _ENGLISH_FULL,
        *(
            [_ENGLISH_NO_BALANCE]
            if is_english_bundle_balance_enabled() and run.english_to_place
            else []
        ),
        _ENGLISH_OFF,
    ]
    tried = [(_ENGLISH_FULL, outcome)]
    best_mode, best_outcome = _ENGLISH_FULL, outcome
    final = None
    for index, mode in enumerate(modes[1:], start=1):
        last = index == len(modes) - 1
        bar = best_outcome

        def keep(run, outcome, last=last, bar=bar):
            # Strictly better than the best so far (a tie keeps the earlier one),
            # and nothing later can beat it: the last attempt, or nothing left
            # unplaced at V = 0.
            return outcome < bar and (last or outcome == (0, 0))

        run, result, outcome, kept = attempt(mode, keep)
        tried.append((mode, outcome))
        if outcome < best_outcome:
            best_mode, best_outcome = mode, outcome
        if kept:
            final = run, result
            break
    if final is None:
        run, result, outcome, _kept = attempt(best_mode, lambda run, outcome: True)
        if outcome != best_outcome:
            logger.warning(
                "auto_place_board(board=%s): the kept English attempt %r gave %s again, not %s",
                board_id,
                best_mode.name,
                outcome,
                best_outcome,
            )
        final = run, result
    run, result = final
    if run.ledger is not None:
        record_unplaced(scenario_id, run.ledger.left_unplaced)
    if isinstance(result.get("english_access"), dict):
        result["english_access"]["fallback"] = {
            "attempts": [
                {"mode": mode.name, "unplaced": unplaced, "violations": violations}
                for mode, (unplaced, violations) in tried
            ],
            "kept": best_mode.name,
        }
    return result


def _auto_place_board(
    board_id: int,
    strategy: str = DEFAULT_STRATEGY,
    baseline_placements: dict | None = None,
    english: _EnglishRun | None = None,
) -> dict:
    """The greedy placer of one board (see :func:`auto_place_board`).

    ``english``: the English steering of this attempt and where its ledger is
    handed back (``TIMETABLE_ENGLISH_ACCESS_RULE`` on); None places exactly as
    without the rule."""
    # PR3 commit 5 — normalise the caller-supplied baseline map into a
    # uniform ``dict[str, BaselinePlacement]`` keyed by ``"course|section"``.
    # Fixture loaders and test helpers tend to pass plain dicts; production
    # callers may pass dataclass instances. Both shapes land here.
    normalised_baseline: dict[str, BaselinePlacement] | None = (
        _normalise_baseline_map(baseline_placements) if baseline_placements else None
    )
    warm_start_on = is_warm_start_enabled()

    try:
        board = DeliveryBoard.objects.select_related("scenario").get(id=board_id)
    except DeliveryBoard.DoesNotExist:
        return {
            "placed": 0,
            "skipped": 0,
            "placements": [],
            "capacity_buffer": None,
            "pr1_lock_rejections": [],
            "room_failures": [],
            "room_failure_breakdown": {},
            "buffer_only_rejects": 0,
            "unplaced_count": 0,
            # PR3 commit 3 — schema-stable empty dict even on the board-
            # not-found fast path (DoR sign-off amendment on schema
            # stability across all payload exits).
            "decision_trace": {},
            # PR3 commit 5 — perturbation metric is always present.
            # With no placements and no baseline, all four counters are 0.
            # Board-not-found pre-dates budget discovery, so we cannot scope
            # the caller's baseline to this board's courses — pass ``None``
            # to avoid mis-attributing scenario-wide baseline entries as
            # ``removed`` here. Scenario-level aggregation (commit 6) sees
            # the true set via the boards that DO run through the pipeline.
            "perturbation_metric": compute_perturbation_metric([], None),
            # PR6 commit 3 — telemetry block always present, zeros here.
            "stage_telemetry": empty_stage_telemetry(),
        }

    scenario = board.scenario
    slot_config = scenario.slot_config if scenario.slot_config else DEFAULT_SLOTS
    lab_slot_config = scenario.lab_slot_config if scenario.lab_slot_config else DEFAULT_LAB_SLOTS

    # ── PR1 lock-respect enforcement (flag-gated; default OFF) ──────
    # Enforcement is structural, not advisory: when the flag is on, the
    # preload loop (below, after occupancy structures are initialised)
    # (1) collects locked SectionPlacement rows up front, (2) seeds the
    # same occupancy state the planner consults for conflict scoring and
    # room assignment, and (3) lets the count of what is still to be
    # placed (`board_names_to_place`) skip those sections in the
    # round-robin iteration — so no parallel "locked cells" path is
    # checked in isolation.
    #
    # Telemetry honesty: in PR1 ``pr1_lock_rejections`` records
    # lock-respect events from preloaded protected placements (one entry
    # per frozen physical meeting). It does NOT record per-candidate lock collisions
    # during round-robin placement — the structural skip makes those
    # collisions unreachable, so there is nothing to count there.
    lock_rule_on = is_lock_enforcement_enabled()
    pr1_lock_rejections: list[dict] = []

    # ── 0. Load rooms for this board's programme(s) ─────────────────
    from core.services.timetable_rooming import (
        RoomTracker,
        _build_rooming_budget_maps,
        get_board_gender,
        get_capacity_buffer,
        get_programme_rooms,
        own_chairs,
    )

    capacity_buffer = get_capacity_buffer()

    programmes = [p.strip() for p in (board.program or "").split(",") if p.strip()]
    room_list = get_programme_rooms(programmes) if programmes else []
    room_tracker = RoomTracker(room_list) if room_list else None
    online_lookup = OnlineCourseLookup()
    online_codes: set[str] = online_lookup.codes_for_board(board)
    # TIMETABLE_ONLINE_EVENING_WINDOWS: the windows an online section of this board
    # is offered instead of the day grid ([] with the flag off, or when this board
    # has no online course, or when the scenario's columns have no drawable window).
    online_windows = (
        active_online_windows(
            scenario.slot_config,
            scenario.lab_slot_config,
            warn_for=f"board {board.label!r} of scenario {scenario.id}",
        )
        if online_codes
        else []
    )
    # Board-wide gender derived from linked students (homogeneous in
    # practice). Restricts the room pool to matching-section rooms.
    board_gender = get_board_gender(board_id)

    # Pre-populate tracker with rooms already used by OTHER boards in this scenario
    if room_tracker:
        other_placements = (
            SectionPlacement.objects.filter(board__scenario=scenario)
            .exclude(board=board)
            .exclude(room="")
            .exclude(room="UNASSIGNED")
            .select_related("board", "term_section")
        )
        for other in other_placements:
            if get_course_meeting_policy(
                other.term_section.course_code,
                other.term_section.course_key,
                other.term_section.course_number,
            ) or online_lookup.is_online_course_for_board(
                other.board, other.term_section.course_code
            ):
                continue
            # Register in both indexes so overlap detection catches e.g.
            # 10:30-11:45 vs 10:50-12:05 collisions. Online sections are
            # skipped above — they occupy no physical room.
            _s = str(other.start_time)[:5]
            if other.end_time:
                _e = str(other.end_time)[:5]
                room_tracker.mark_used(other.day, _s, _e, other.room)
            else:
                room_tracker.usage[(other.day, _s)].add(other.room)

    # ── 1. Load section budgets for this board's term level ───────────
    # Ordered by descending demand so the most popular courses are placed
    # first and get the best (least-conflicting) slots.
    budgets = list(
        ScenarioSectionBudget.objects.filter(
            scenario=scenario,
            programme_term=board.nominal_term,
        ).order_by("-total_demand")
    )

    # ── 1b. Pick up cross-term courses ──────────────────────────────
    # Problem: Some courses (e.g. FE2) have programme_term=10 in one
    # plan but students needing them are on boards 3/5/7/9. The budget
    # filter in Step 1 (programme_term == board.nominal_term) misses them.
    #
    # Solution: Check if students on THIS board need courses that aren't
    # in the budget, and place them here — but ONLY if this board has
    # the most students who need the course (to avoid duplicate placement
    # on every board that has even one student needing it), and ONLY if no
    # board of the scenario has the course's own term: that board places it
    # from its budget (Step 1), and placed here as well each of its sections
    # would meet at two times of the week.
    from core.models import BoardStudentLink

    budget_codes = {b.course_key or b.course_code for b in budgets}
    board_student_ids = set(
        BoardStudentLink.objects.filter(board=board).values_list("student_id", flat=True)
    )
    if board_student_ids:
        # Find courses needed by students on this board but not in budget
        scenario_demands = load_scenario_course_demands(scenario.id)
        cross_term_demand: dict[str, int] = defaultdict(int)
        for demand in scenario_demands:
            if demand.student_id in board_student_ids and demand.course_key not in budget_codes:
                cross_term_demand[demand.course_key] += 1

        if cross_term_demand:
            # For each cross-term course, check if THIS board has the
            # most students who need it (across all boards in the scenario)
            all_boards = DeliveryBoard.objects.filter(scenario=scenario)
            board_terms = {other_board.nominal_term for other_board in all_boards}
            budget_by_course = {
                budget.course_key: budget
                for budget in ScenarioSectionBudget.objects.filter(
                    scenario=scenario, course_key__in=list(cross_term_demand)
                )
                if budget.programme_term not in board_terms
            }
            for course_code, this_board_count in cross_term_demand.items():
                cb = budget_by_course.get(course_code)
                if cb is None:  # no budget, or a board of its own term places it
                    continue
                # Check if already placed on another board
                already_placed = SectionPlacement.objects.filter(
                    board__scenario=scenario,
                    term_section__course_key=course_code,
                ).exists()
                if already_placed:
                    continue

                # Check if another board has MORE students needing this course
                best_board = True
                for other_board in all_boards:
                    if other_board.id == board.id:
                        continue
                    other_sids = set(
                        BoardStudentLink.objects.filter(board=other_board).values_list(
                            "student_id", flat=True
                        )
                    )
                    other_count = sum(
                        1
                        for demand in scenario_demands
                        if demand.student_id in other_sids and demand.course_key == course_code
                    )
                    if other_count > this_board_count:
                        best_board = False
                        break

                if best_board:
                    budgets.append(cb)
                    budget_codes.add(course_code)

    if not budgets:
        return {
            "placed": 0,
            "skipped": 0,
            "placements": [],
            "capacity_buffer": capacity_buffer,
            "pr1_lock_rejections": pr1_lock_rejections,
            "room_failures": [],
            "room_failure_breakdown": {},
            "buffer_only_rejects": 0,
            "unplaced_count": 0,
            # PR3 commit 3 — schema stability: the decision_trace key is
            # always present, even when there is nothing to place.
            "decision_trace": {},
            # PR3 commit 5 — perturbation metric present even on the
            # no-budget fast path. Same reasoning as the board-not-found
            # branch: without budgets we cannot scope baseline to this
            # board's courses, so pass ``None`` rather than falsely
            # attributing scenario-wide entries as ``removed``.
            "perturbation_metric": compute_perturbation_metric([], None),
            # PR6 commit 3 — zero telemetry on the no-budget fast path.
            "stage_telemetry": empty_stage_telemetry(),
        }

    # ── 2. Build student-to-course mapping ────────────────────────────
    # For each planner course key, collect the set of student IDs that need it.
    course_students = compute_course_students_index(scenario.id)

    # ── Build real student-overlap matrix ───────────────────────────────
    from core.services.timetable_overlap import (
        build_overlap_matrix as _build_om,
    )
    from core.services.timetable_overlap import (
        course_overlap_load as _col,
    )

    board_courses = set(budget_codes)
    overlap_matrix = _build_om(scenario.id, board_courses)

    # ── Placement tracking structures ─────────────────────────────────
    # placed_masks: flat list of (course_code, bitmask) for ALL placed sections
    #               Used for hard conflict detection via real student overlap.
    # placed_schedule: flat list of (day, start, end, course_code, V2 section id)
    #                  for gap calc and the same-course checks.
    #                  Gap only computed between courses that share students.
    # all_placed_masks: alias for same-course overlap detection (unchanged).
    placed_masks: list[tuple[str, int]] = []
    placed_schedule: list[tuple[str, str, str, str, str]] = []
    all_placed_masks: list[tuple[str, int]] = []
    # Slot density: count how many sections use each start_time.
    # Used to break ties by pushing courses to less-populated slots.
    slot_density: dict[str, int] = defaultdict(int)
    # Day-density parallel to slot_density so the scorer can distinguish
    # between "SUN 13:00" and "MON 13:00" — without this the tie was
    # always broken by sort order, which picks SUN+TUE+THU.
    day_density: dict[str, int] = defaultdict(int)
    placement_results: list[dict] = []
    total_placed = 0
    total_skipped = 0
    # PR2 commit 3 — typed failure records for the two silent-UNASSIGNED sites
    # inside auto_place_board (scoring best_option=None, and tracker None
    # fallback). Surfaced on the return dict as ``room_failures``.
    room_failures: list[dict] = []
    # Post-greedy rooming-repair pass: record every UNASSIGNED meeting
    # together with its demand / type / gender so a second pass can try
    # a direct fit or a 1-swap to recover room capacity the capacity-
    # ascending greedy left idle (e.g. large room empty at a slot where
    # a small section failed because its preferred small rooms were
    # already booked).
    unassigned_for_repair: list[dict] = []
    # Repair-pass safety net: per-course raw demand, used by
    # ``repair_unassigned_after_greedy`` when a swap candidate's
    # ``available_capacity`` is NULL/0 so the capacity filter doesn't
    # collapse to "any smallest room fits". Same ceil(total_demand /
    # planned_sections) formula used everywhere else for raw_cap, keyed by
    # planner identity: two budgets sharing a display code (CS112
    # PROGRAMMING I / II) must not overwrite each other's demand.
    repair_budget_map = _build_rooming_budget_maps(budgets, capacity_buffer)
    meeting_result_refs: dict[tuple[int, str, str], dict] = {}
    # PR3 commit 3 — decision-trace capture (observational, flag-gated).
    # When ``trace_enabled`` is True we record one ``DecisionTrace`` per
    # placed section: the chosen slot plus up to 3 alternatives ordered
    # by score rank (best-rejected first). When False, ``decision_trace``
    # stays empty but the key is still present in the return payload for
    # schema stability (DoR sign-off amendment). The captured codes today
    # are a subset of the DoR alphabet: STUDENT_CONFLICT is live;
    # INSTRUCTOR_CLASH is a defined sentinel but not emitted until
    # instructor-per-section data plumbing lands (ChatGPT commit-3 ruling
    # I2 — see docs/PR3-DOR.md and the scenario-pack README).
    trace_enabled = is_decision_trace_enabled()
    decision_trace: dict[str, dict] = {}

    # ── Instructor-clash plumbing (flag-gated) ──────────────────────
    # When ``TIMETABLE_PR4_INSTRUCTOR_CLASH_ENABLED`` is on we build two
    # per-run lookup tables so the candidate loop can reject any option that
    # double-books one of the section's instructors:
    #
    #   ``instructor_schedule_full`` — ``{instructor_id:
    #       {(section_code_full, day_upper, start_minute), ...}}``.
    #
    #   ``section_instructors`` — ``{section_code_full: {instructor_id, ...}}``
    #       (a SET — a section may have several instructors).
    #
    # ``instructor_id`` is an int from structured ``CourseInstructor`` assignments
    # when ``TIMETABLE_INSTRUCTOR_LINKS_ENABLED`` is on AND the section has
    # links (true multi-instructor: any assigned person clashing rejects the
    # option); otherwise it is the legacy normalised opaque free-text string
    # (single instructor, A6 discipline). Per section it is one source or the
    # other, never both. Both maps stay empty when the clash flag is off, so the
    # candidate loop's fast-path is untouched. Env overrides are the kill-switch.
    instructor_clash_on = is_instructor_clash_enabled()
    links_on = instructor_clash_on and is_instructor_links_enabled()
    # Keys are instructor ids: ints (structured links) or normalised opaque
    # strings (legacy free-text fallback). Membership tests are type-agnostic so
    # the consuming filter is identical for both. Per section: links if it has
    # any, else the free-text string — never both.
    # id -> {(section_full, day_upper, start_min, end_min)}. end_min is carried
    # so the clash filter can test interval OVERLAP (a 10:30-11:45 lecture vs a
    # 10:45-12:25 lab), not just an identical start minute.
    instructor_schedule_full: dict[object, set[tuple[str, str, int, int]]] = {}
    section_instructors: dict[str, set] = {}
    # Per-instructor committed meetings (id → [(day, start_min, end_min)]),
    # maintained as sections are placed so the greedy scorer can prefer options
    # that compact an instructor's day. Only used when the gap-penalty flag is on.
    instr_placed: dict[object, list[tuple[str, int, int]]] = {}
    gap_penalty_on = instructor_clash_on and is_instructor_gap_penalty_enabled()
    # Hard daily-session cap. Coupled to instructor_clash_on because the cap reads
    # the same section_instructors / instructor_schedule_full occupancy structures
    # the clash filter builds; with the cap OFF none of the new branches below run,
    # so output is byte-identical to before.
    daily_cap_on = instructor_clash_on and is_instructor_daily_cap_enabled()
    daily_cap = get_instructor_daily_cap()
    # Soft preference for spacing a two- or three-meeting section's days. 0 with the flag
    # OFF, which makes the penalty below 0 for every option (byte-identical).
    day_spread_on = is_section_day_spread_enabled()
    day_spread_weight = get_section_day_spread_weight() if day_spread_on else 0
    # One teacher per section: keeps the free-option rule while this board is
    # placed (``PlacerGuard``). None with the flag off, so nothing changes.
    teacher_guard = None
    teacher_guard_ranked_last: list[dict] = []
    # Day-off policy (Generate only, see ``aligning_shared_section_days``): the most working
    # days a shared section's teacher keeps. 0 = the preference is off for this board.
    fifth_day_max = 0
    # Teaching-time rules (``TIMETABLE_INSTRUCTOR_AVAILABILITY``): read once per
    # board, EMPTY (falsy) unless a teacher this scenario can charge has a rule.
    availability = EMPTY_AVAILABILITY
    _av_assignment = None
    if instructor_clash_on:
        if links_on and is_one_teacher_active():
            from core.services.section_teacher_assignment import PlacerGuard, load_assignment

            # The map ``build_section_instructor_ids`` would return, read once.
            _one_teacher_map = load_assignment(scenario.id, release_unteachable=True)
            link_map = _one_teacher_map.pr4_map()
            availability = availability_for(scenario.id, universe=_one_teacher_map.universe)
            _av_assignment = _one_teacher_map
            teacher_guard = PlacerGuard(_one_teacher_map, availability)
            from core.services.timetable_optimisation_policy import (
                MAX_WORKING_DAYS,
                is_day_off_policy_active,
            )

            if _align_shared_section_days.get() and is_day_off_policy_active():
                fifth_day_max = MAX_WORKING_DAYS
        else:
            # NB: build_section_instructor_ids reads scenario.gender/.programs, so
            # it must receive the scenario OBJECT — passing scenario.id (an int)
            # silently returns {} and disables the links-keyed clash.
            link_map = build_section_instructor_ids(scenario) if links_on else {}
        # Seed section->instructor IDENTITY from the link map BEFORE reading
        # meeting rows. Instructor clash is a HARD constraint, but the loop below
        # was the only writer of ``section_instructors`` and it iterates
        # ``TermSectionMeeting`` — which the V2 full rebuild has already deleted
        # via ``_reset_unlocked_placements``. So on every from-scratch build the
        # loop found nothing, ``section_instructors`` stayed empty, and the clash
        # (and cap) guards below read an empty set for every section: the builder
        # was effectively instructor-blind and baked in double-bookings that a
        # post-pass repair then had to undo at real student cost.
        # ``build_section_instructor_ids`` reads TermSection, not meetings, so it
        # is unaffected by that reset.
        # This seeds IDENTITY only. OCCUPANCY (``instructor_schedule_full``) is
        # the other half: it starts empty on a fresh build and is filled
        # within-run at the commit site below — which must be gated on
        # ``instructor_clash_on``, not the default-OFF daily-cap flag, or the
        # clash filter goes blind to same-board same-run placements.
        for _link_section, _link_ids in link_map.items():
            if _link_ids:
                section_instructors.setdefault(_link_section, set()).update(_link_ids)
        _meeting_scope = Q(term_section__scenario_id=scenario.id)
        if is_one_teacher_active():
            # One teacher per section: a section this scenario does not own
            # (another scenario's, or a global one placed only here) keeps its
            # teacher, so its meetings are that teacher's occupancy too.
            from core.services.board_ownership import teacher_frozen_section_ids

            _meeting_scope |= Q(term_section_id__in=teacher_frozen_section_ids(scenario.id))
        meeting_rows = TermSectionMeeting.objects.filter(_meeting_scope).values_list(
            "term_section__course_key",
            "term_section__section",
            "day",
            "start_time",
            "end_time",
            "instructor",
        )
        for cc, sec, day, start_time, end_time, instructor in meeting_rows:
            section_full = f"{cc}|{sec}"
            try:
                start_minute = _to_min(start_time)
                end_minute = _to_min(end_time)
            except (ValueError, AttributeError):
                continue
            day_upper = (day or "").upper()
            if section_full in link_map:
                ids: set = link_map[section_full]
            else:
                normalised = normalise_instructor(instructor)
                ids = {normalised} if normalised is not None else set()
            if not ids:
                continue
            for iid in ids:
                instructor_schedule_full.setdefault(iid, set()).add(
                    (section_full, day_upper, start_minute, end_minute)
                )
            section_instructors.setdefault(section_full, set()).update(ids)

    # The rules bind the section's own teacher whatever the clash flag says: with
    # it off the map is read here instead, and only once a rule is known to bind
    # a teacher of the scenario (fix plan D-L: with no rule row this costs the
    # one rule query and never reads the map, so it cannot raise where the
    # flag-off greedy did not read it).
    if not instructor_clash_on and rules_enabled() and availability_for(scenario.id):
        from core.services.section_teacher_assignment import load_assignment

        _av_assignment = load_assignment(scenario.id, release_unteachable=True)
        availability = availability_for(scenario.id, universe=_av_assignment.universe)
    # placer key -> the section's ruled charged teachers; the keys of the sections
    # whose teacher is fixed (rank-last instead of a filter).
    av_charged: dict[str, tuple[int, ...]] = {}
    av_fixed: frozenset[str] = frozenset()
    av_legal_cache: dict[tuple[str, tuple[int, ...]], list] = {}
    av_complete_cache: dict[tuple[str, tuple[int, ...]], list] = {}
    av_exemption = None  # the scope's OnlineExemption, asked on first need
    av_placed_online: dict[tuple[str, str], tuple[bool, ...]] | None = None
    availability_ranked_last: list[dict] = []
    availability_unplaced: list[dict] = []
    availability_released: list[dict] = []
    av_dropped: dict[str, int] = {}
    if availability and _av_assignment is not None:
        av_charged = {
            key: ids
            for key, teachers in _av_assignment.pr4_map().items()
            if (ids := rule_ids(availability, teachers))
        }
        av_fixed = fixed_section_keys(_av_assignment)
        # V2 section id -> the stored engine teacher the map in force ignored for a
        # rule alone (RR-1): a section placed here is recorded released from him, so
        # the stored row is replaced once the layout is known.
        av_dropped = dict((_av_assignment.report or {}).get("unteachable_rows") or {})

    # ── 2b. Existing-placement preload (PR1 locks included) ──────────
    # Every meeting already placed on THIS board is seeded into the same
    # occupancy structures the planner consults below:
    #   - placed_masks + all_placed_masks → same-course / cross-course
    #     student-overlap conflict detection
    #   - placed_schedule → idle-gap scoring and S2+ instructor-adjacency
    #     scoring for the same course
    #   - room_tracker.usage → room assignment avoids occupied rooms at
    #     the occupied (day, start) without any special-case branch
    #   - slot_density → tie-breaking pushes later placements toward
    #     less-populated slots, acknowledging the existing cell's pressure
    # A full rebuild resets the unlocked rows first, so there this is the PR1
    # lock preload alone. Any other call places only what is still missing
    # and keeps everything else on the board — the required-section
    # guarantee's retry is exactly that — so its sections must be visible
    # too: with only the locks seeded, the retry booked a reinstated section
    # into a room this board already used at that time, on top of its
    # students' other classes here (scenario 667: CS112 PROGRAMMING II in
    # AI124 S2's and CS114 S1's rooms).
    # The round-robin skip is automatic: ``board_names_to_place`` below
    # counts these rows as placed, so the sec_round loop never retries
    # those sections. One LOCK_RESPECT telemetry row is emitted per
    # protected cell (TIMETABLE_ENFORCE_LOCKS on) without changing its
    # original is_locked flag.
    protected_sections = locked_physical_section_ids(scenario.pk) if lock_rule_on else set()
    existing_placements = (
        SectionPlacement.objects.filter(board=board)
        .select_related("term_section")
        .order_by("day", "start_time")
    )
    for lp in existing_placements:
        cc = lp.term_section.course_key or lp.term_section.course_code
        mask = _time_mask(lp.day, lp.start_time, lp.end_time)
        placed_masks.append((cc, mask))
        placed_schedule.append(
            (lp.day, lp.start_time, lp.end_time, cc, f"{cc}_{lp.term_section.section}")
        )
        if gap_penalty_on:
            _lp_s = _hhmm_to_min(lp.start_time)
            _lp_e = _hhmm_to_min(lp.end_time)
            if _lp_s >= 0 and _lp_e >= 0:
                for _iid in section_instructors.get(f"{cc}|{lp.term_section.section}", ()):
                    instr_placed.setdefault(_iid, []).append((lp.day, _lp_s, _lp_e))
        all_placed_masks.append((cc, mask))
        slot_density[lp.start_time] += 1
        day_density[lp.day] += 1
        if (
            room_tracker
            and lp.room
            and lp.room != "UNASSIGNED"
            and normalise_course_code(lp.term_section.course_code) not in online_codes
            and not get_course_meeting_policy(
                lp.term_section.course_code,
                lp.term_section.course_key,
                lp.term_section.course_number,
            )
        ):
            room_tracker.mark_used(lp.day, str(lp.start_time)[:5], str(lp.end_time)[:5], lp.room)
        if lp.term_section_id not in protected_sections:
            continue
        pr1_lock_rejections.append(
            RejectionReason(
                code=LOCK_RESPECT,
                day=lp.day,
                start_time=lp.start_time,
                end_time=lp.end_time,
                course_code=cc,
                context={"locked_room": lp.room},
            ).to_dict()
        )
        # PR3 commit 5 — when warm-start is on and the caller
        # provided a baseline for a locked section at a DIFFERENT
        # slot, emit a DecisionTrace row showing the lock as chosen
        # and the baseline as the rejected alternative (with
        # rejection_code=LOCK_RESPECT). This is the only way the
        # registrar learns "your previous slot was overridden by a
        # lock" — the round-robin loop skips locked sections so
        # they never reach the per-section trace path below.
        # Priority order locked in: PR1 locks → PR3 warm-start →
        # cold-start (see fixture #5 notes).
        if trace_enabled and warm_start_on and normalised_baseline is not None:
            section_code_full = f"{cc}|{lp.term_section.section}"
            baseline_entry = normalised_baseline.get(section_code_full)
            if baseline_entry is not None and (
                baseline_entry.day != lp.day or baseline_entry.start_time != lp.start_time
            ):
                decision_trace_lock_alt = Alternative(
                    day=baseline_entry.day,
                    start_time=baseline_entry.start_time,
                    end_time=baseline_entry.end_time,
                    room="",
                    rejection_code=LOCK_RESPECT,
                    rejection_context={"locked_section": section_code_full},
                )
                decision_trace[section_code_full] = DecisionTrace(
                    section_code=section_code_full,
                    course_code=cc,
                    chosen_day=lp.day,
                    chosen_start_time=lp.start_time,
                    chosen_end_time=lp.end_time,
                    chosen_room=lp.room or "",
                    alternatives=(decision_trace_lock_alt,),
                ).to_dict()

    # ── 4. Pre-compute per-course data ────────────────────────────────
    # For each budgeted course, determine how many sections still need
    # placing and pre-generate all feasible meeting options.
    course_data: list[dict] = []
    unplaceable: Counter[str] = Counter()
    for budget in budgets:
        code = budget.course_key or budget.course_code
        display_code = budget.course_code
        course_name = budget.course_name or display_code
        credit_hours = budget.credit_hours or 3
        policy = get_course_meeting_policy(display_code, code)
        pattern = (
            list(policy.durations)
            if policy
            else get_meeting_pattern(credit_hours, meeting_pattern=budget.meeting_pattern)
        )
        new_labels = board_names_to_place(board, code, budget.planned_sections)
        to_place = len(new_labels)
        if to_place == 0:
            continue
        blocked = scenario.blocked_slots if scenario.blocked_slots else []
        is_online_course = normalise_course_code(display_code) in online_codes
        # An online section meets only in the online windows (flag-gated); a
        # course meeting policy keeps its own bundles (no online course has one).
        in_windows = bool(online_windows) and is_online_course and policy is None
        all_options = (
            online_window_meeting_options(len(pattern), online_windows, blocked_slot_keys(blocked))
            if in_windows
            else generate_course_meeting_options(
                display_code,
                credit_hours,
                slot_config,
                lab_slot_config,
                blocked,
                course_key=code,
                meeting_pattern=budget.meeting_pattern,
            )
        )
        if not all_options:
            total_skipped += to_place
            # English access: sections that cannot be tried are left unplaced
            # (out of the ledger's projection). Read only with the rule on.
            unplaceable[code] += to_place
            continue
        course_data.append(
            {
                "code": code,
                "display_code": display_code,
                "course_name": course_name,
                "budget": budget,
                "credit_hours": credit_hours,
                "pattern": pattern,
                "meeting_policy": policy,
                "to_place": to_place,
                "new_labels": new_labels,
                "all_options": all_options,
                "students": course_students.get(code, set()),
                "is_online": is_online_course,
                "online_windows": in_windows,
            }
        )

    def _hard_rejection(option, code: str, sec_label: str, meeting_policy):
        """The first hard filter (instructor clash, daily cap, same-course
        overlap) that removes ``option`` for the section ``code|sec_label``, as
        ``(code, context)``; None when it passes all three."""
        # PR4 commit 3 — INSTRUCTOR_CLASH filter (flag-gated).
        # Reject any option that would double-book the current
        # section's instructor at a (day, start_time) already
        # held by a different section with the same normalised
        # instructor id. This is a pre-score hard filter: options
        # that fail this check never reach the
        # scoring step. The first clashing meeting per option is
        # recorded; subsequent clashes in the same option are
        # noise (the option is already out of the candidate set).
        if instructor_clash_on:
            section_full_cur = f"{code}|{sec_label}"
            my_instrs = section_instructors.get(section_full_cur, set())
            if my_instrs:
                clash_ctx: dict | None = None
                for m in option:
                    m_day_up = m["day"].upper()
                    m_start_min = _to_min(m["start"])
                    m_end_min = _to_min(m["end"])
                    for my_instr in my_instrs:
                        for (
                            other_section,
                            bd,
                            bs,
                            be,
                        ) in instructor_schedule_full.get(my_instr, set()):
                            if other_section == section_full_cur:
                                continue
                            # Interval overlap on the same day (half-open):
                            # catches a 10:30-11:45 vs 10:45-12:25 clash the
                            # old start-equality (bs == m_start_min) missed.
                            if bd == m_day_up and bs < m_end_min and m_start_min < be:
                                clash_ctx = {
                                    "clashing_section": other_section,
                                    "clashing_instructor_id": my_instr,
                                }
                                break
                        if clash_ctx is not None:
                            break
                    if clash_ctx is not None:
                        break
                if clash_ctx is not None:
                    return INSTRUCTOR_CLASH, clash_ctx

        # INSTRUCTOR_DAILY_CAP filter (flag-gated, hard): reject any
        # option that would give one of this section's instructors more
        # than ``daily_cap`` sessions on a single day. Counts EXISTING
        # same-day sessions for that instructor (from other sections, via
        # instructor_schedule_full — which is updated within-run at the
        # commit site below) PLUS this option's own meetings that day.
        # Lectures and labs both count. Pre-score hard filter, like the
        # clash above.
        if daily_cap_on:
            section_full_cap = f"{code}|{sec_label}"
            my_instrs_cap = section_instructors.get(section_full_cap, set())
            if my_instrs_cap:
                cap_ctx: dict | None = None
                opt_day_counts: dict[str, int] = {}
                for m in option:
                    opt_day_counts[m["day"].upper()] = opt_day_counts.get(m["day"].upper(), 0) + 1
                for my_instr in my_instrs_cap:
                    existing_by_day: dict[str, int] = {}
                    for other_section, bd, _bs, _be in instructor_schedule_full.get(
                        my_instr, set()
                    ):
                        if other_section == section_full_cap:
                            continue
                        existing_by_day[bd] = existing_by_day.get(bd, 0) + 1
                    for day_up, add_cnt in opt_day_counts.items():
                        if existing_by_day.get(day_up, 0) + add_cnt > daily_cap:
                            cap_ctx = {
                                "instructor_id": my_instr,
                                "day": day_up,
                                "existing": existing_by_day.get(day_up, 0),
                                "adding": add_cnt,
                                "cap": daily_cap,
                            }
                            break
                    if cap_ctx is not None:
                        break
                if cap_ctx is not None:
                    return INSTRUCTOR_DAILY_CAP, cap_ctx

        # Same-course instructor clash: two sections of the same
        # course cannot overlap because the same instructor
        # typically teaches all sections of a course (with the
        # same-time rule in force: when one teacher has both).
        # This is independent of the INSTRUCTOR_CLASH filter above
        # (which requires the ``instructor_id`` field to be set) —
        # here we rely on the registrar's convention that course
        # code → instructor. Rejected options are logged to the
        # same trace bucket as INSTRUCTOR_CLASH.
        # Interval-overlap detection (catches e.g. 10:30-11:45 vs
        # 10:50-12:05) via the shared same-course window helper.
        same_course_ctx = (
            None
            if meeting_policy
            else _same_course_overlap_context(option, placed_schedule, code, f"{code}_{sec_label}")
        )
        if same_course_ctx is not None:
            return SAME_COURSE_INSTRUCTOR_CLASH, same_course_ctx
        return None

    def _complete_legal(cd: dict, display_code: str, ids: tuple[int, ...]) -> list:
        """Every legal week of ``cd``'s course for ``ids`` (fix plan D-C, cached per
        board). An online-window course's and a meeting-policy course's
        per-teacher options are complete already (filters of their own lists)."""
        cache_key = (cd["code"], ids)
        if cache_key not in av_complete_cache:
            av_complete_cache[cache_key] = (
                []
                if cd["online_windows"] or cd.get("meeting_policy")
                else availability_complete_options(
                    availability,
                    ids,
                    display_code,
                    cd["credit_hours"],
                    slot_config,
                    lab_slot_config,
                    scenario.blocked_slots if scenario.blocked_slots else [],
                    course_key=cd["code"],
                    meeting_pattern=cd["budget"].meeting_pattern,
                    course_options=cd["all_options"],
                )
            )
        return av_complete_cache[cache_key]

    def _av_online_everywhere(code: str, sec_label: str) -> bool:
        """The section, about to be placed on this board where its course is
        online, is exempt from its teachers' rules (fix plan D-A,
        ``section_online_exempt``): online here, on every board it already sits
        on (one scan per board) and on every board of its course's term, so a
        section a later board places on campus is bound on this board too."""
        nonlocal av_exemption, av_placed_online
        if av_exemption is None or av_placed_online is None:
            av_exemption = online_exemption(scenario.id)
            av_placed_online = av_exemption.placed_by_section()
        return av_exemption.exempt(code, (True, *av_placed_online.get((code, sec_label), ())))

    # ── 4b. English access (TIMETABLE_ENGLISH_ACCESS_RULE, design E.21-E.24) ──
    # The ledger is seeded from the database at the start of every call: every
    # placement of the scenario (earlier boards' too, written as they were
    # placed), each planned section not placed yet as N seats, the demand rows.
    # None with the rule off, with nothing to place, or with nothing English in
    # play: every path below then places exactly as without the rule. The
    # sections this pass left unplaced (earlier boards') and those this call
    # cannot try are not projected. ``english`` says how this attempt steers:
    # English first, the balance and the guard each only when its mode says so
    # (``_auto_place_board_english``); the ledger is kept to report V in every mode.
    english_rule_on = english is not None
    english_mode = english.mode if english is not None else _ENGLISH_OFF
    english_access = (
        seed_greedy_english_access(
            scenario.id,
            course_keys=[entry["code"] for entry in course_data],
            failed=pass_unplaced(scenario.id) + unplaceable,
        )
        if english_rule_on and course_data
        else None
    )
    if english_access is not None:
        english_access.left_unplaced.update(unplaceable)
        english_access.untried.update(unplaceable)
    if english is not None:
        english.ledger = english_access
        english.english_to_place = any(cd["meeting_policy"] is not None for cd in course_data)
    english_guard = english_access if english_mode.guard else None
    english_balance = (
        english_access if english_mode.balance and is_english_bundle_balance_enabled() else None
    )

    # ── 5. Round-robin placement: all S1s, then all S2s, ... ──────────
    # By placing all sections of the same group index together, we ensure
    # that S1 of different courses (which serve the *same* primary student
    # cohort) never overlap.  S2 sections get their own independent
    # conflict space, and so on.
    max_sections_needed = max((cd["to_place"] for cd in course_data), default=0)
    # Gap weighting: the primary group (S1) receives a 10x multiplier
    # on gap penalty, making the algorithm work hard to give them a
    # compact, zero-gap schedule.  Overflow groups (S2, S3, ...) get
    # progressively lower weights since their students are less likely
    # to take a full course load. The strategy does not depend on the round.
    strat = STRATEGIES.get(strategy, STRATEGIES[DEFAULT_STRATEGY])
    gap_base = strat["gap_multiplier"]
    slot_pref = strat["slot_preference"]
    # gap_weight now set per-course based on real overlap load (not sec_round)

    # Sort courses by credit hours descending -- place 4-credit courses
    # (3 meetings/week) first so they claim the best adjacent slot
    # patterns, then 3-credit, then 2-credit.  Ties broken by student
    # count descending (higher demand = higher priority). Nothing the loop
    # does changes a key, so one sort serves every round.
    course_data_sorted = sorted(
        course_data,
        key=lambda cd: (-cd["credit_hours"], -len(cd["students"])),
    )
    round_robin = [
        (cd, sec_round)
        for sec_round in range(1, max_sections_needed + 1)
        for cd in course_data_sorted
        if sec_round <= cd["to_place"]
    ]
    # English first (rule on): every section of every English-policy course
    # (most students first, then by section index), then the unchanged round
    # robin of the other courses, so the English bundles are chosen before any
    # co-course can close one.
    placement_phases = (
        (
            sorted(
                (entry for entry in round_robin if entry[0]["meeting_policy"] is not None),
                key=lambda entry: (-len(entry[0]["students"]), entry[1]),
            ),
            [entry for entry in round_robin if entry[0]["meeting_policy"] is None],
        )
        if english_rule_on and english_mode.first
        else (round_robin,)
    )

    # PR6 commit 3 — greedy stage instrumentation.
    # Per DoR §3 + ChatGPT commit-3 ruling:
    #   greedy.ms         = placement-loop wall time only (monotonic clock)
    #   greedy.iterations = section-placement decisions attempted
    #                       (includes failed/unassigned attempts)
    # Setup work (graph build, sort, room preload) is deliberately NOT
    # timed — that keeps the metric comparable across scenarios with
    # different setup costs. Flag-off short-circuits both reads so the
    # non-telemetry path has zero measurable overhead.
    _telemetry_on = is_stage_telemetry_enabled()
    _greedy_attempts = 0
    # perf_counter gives sub-millisecond resolution on Windows where
    # monotonic() can round to the 15ms OS tick — matters for tiny
    # fixtures where a 1-section placement finishes well under one tick.
    _greedy_t0 = time.perf_counter() if _telemetry_on else 0.0

    for placement_phase in placement_phases:
        for cd, sec_round in placement_phase:
            # PR6 commit 3 — count one placement decision attempted.
            # The sequence holds only (course, round) pairs with a section
            # to place, so rounds with nothing to do don't inflate the
            # counter. Failed/unassigned attempts still count (ChatGPT ruling a).
            _greedy_attempts += 1

            code = cd["code"]
            display_code = cd.get("display_code", code)
            sec_label = cd["new_labels"][sec_round - 1]
            my_students = cd["students"]
            all_options = cd["all_options"]
            # English access: the seats this section will hold in every
            # evaluation (``build_section_states_for_scenario``'s max_capacity).
            english_seats = cd["budget"].max_per_section

            # Teaching-time rules: the section's ruled charged teachers (none for
            # a section online on every board it is placed on) and the options
            # they may teach, generated per teacher so mixed-period weeks exist.
            # An ENGINE teacher's section gets only those (the course list when
            # there is none: the filter below then rejects every option); a FIXED
            # teacher's gets them first and then the rest, so the rank-last
            # fallback still has an option when every legal one is taken.
            av_key = f"{code}|{sec_label}"
            av_ids: tuple[int, ...] = ()
            av_exempt = False
            av_is_fixed = False
            # (released teachers, binding) once the section is released (D-B).
            av_released: tuple[tuple[int, ...], bool] | None = None
            if availability:
                av_exempt = bool(cd["is_online"]) and _av_online_everywhere(code, sec_label)
                av_ids = () if av_exempt else av_charged.get(av_key, ())
            if av_ids:
                av_is_fixed = av_key in av_fixed
                legal = av_legal_cache.get((code, av_ids))
                if legal is None:
                    if cd["online_windows"]:
                        legal = [
                            option
                            for option in cd["all_options"]
                            if not option_blocked(availability, av_ids, option)
                        ]
                    else:
                        legal = availability_section_options(
                            availability,
                            av_ids,
                            display_code,
                            cd["credit_hours"],
                            slot_config,
                            lab_slot_config,
                            scenario.blocked_slots if scenario.blocked_slots else [],
                            course_key=code,
                            meeting_pattern=cd["budget"].meeting_pattern,
                            course_options=cd["all_options"],
                        )
                    av_legal_cache[(code, av_ids)] = legal
                if av_is_fixed:
                    signatures = {_meeting_signature(option) for option in legal}
                    all_options = [
                        *legal,
                        *(
                            option
                            for option in cd["all_options"]
                            if _meeting_signature(option) not in signatures
                        ),
                    ]
                elif legal:
                    all_options = legal
            # English bundle plan (owner decision D19, Generate's English choice):
            # a planned English section keeps only its planned bundle's options
            # (``timetable_english_plan``). No plan, no change.
            if cd["meeting_policy"] is not None:
                all_options = restrict_to_plan(code, sec_round - 1, all_options)

            # Per-course gap weight based on real overlap load
            overlap_load = _col(overlap_matrix, code)
            gap_weight = max(1, min(gap_base, overlap_load // 5))

            # Use all placed masks + schedule (overlap matrix filters by real students)
            cur_placed = placed_masks.copy()
            cur_sched = placed_schedule.copy()

            best_score = (float("inf"),) * 6
            best_option = None
            tie_rng = random_for(
                f"classic:greedy:{_board_seed_scope(board)}:{strategy}:{code}:{sec_label}"
            )
            tied_best = 0

            # PR3 commit 3 — per-section trace accumulators. Only populated
            # when the flag is on (cheap early-out keeps the hot scoring
            # loop free of extra work when trace capture is disabled).
            pr3_scored_options: list[tuple[tuple, tuple[dict, ...]]] = []
            # PR4 commit 3 — parallel accumulator for INSTRUCTOR_CLASH
            # rejections. Populated only when the PR4 flag is on (the
            # outer ``instructor_clash_on`` gate elides the filter entirely
            # when dormant). Consumed by ``_build_pr3_alternatives`` so
            # the decision-trace alphabet can now include INSTRUCTOR_CLASH.
            pr4_instructor_rejected: list[tuple[tuple[dict, ...], str, dict]] = []
            # The same hard-filter rejections, counted whatever the trace flag:
            # when no option survives they are why the section stays unplaced.
            # code -> [options rejected, first rejection's context]
            filter_rejections: dict[str, list] = {}

            is_online = cd.get("is_online", False)

            # ── Score every candidate option and keep the best ────────
            # One teacher per section: an option that would leave a later
            # section of this section's teacher no free time — or, for a section
            # still to be decided, one none of its eligible teachers could take —
            # ranks after every option that does not.
            # A section that sits on two boards is the one the placer can keep on its teacher's
            # days: its teacher already works the other board's times. Only such a section.
            fifth_day_teachers: tuple = ()
            if fifth_day_max and not is_online:
                _own = f"{code}|{sec_label}"
                _teachers = tuple(section_instructors.get(_own, ()))
                if any(
                    entry[0] == _own
                    for t in _teachers
                    for entry in instructor_schedule_full.get(t, ())
                ):
                    fifth_day_teachers = _teachers
            guard_check = (
                teacher_guard.check(
                    f"{code}|{sec_label}",
                    section_instructors.get(f"{code}|{sec_label}", ()),
                    instructor_schedule_full,
                    # Passed only when it says something: without rules the call
                    # is exactly the one the guard always had.
                    **({"availability_exempt": True} if av_exempt else {}),
                )
                if teacher_guard is not None
                else None
            )

            # Use actual students per section (not theoretical max) for room matching
            # ceil division to ensure room can hold the largest possible section
            budget = cd["budget"]
            # Actual students per section scaled by TIMETABLE_CAPACITY_BUFFER
            # (default 1.1, i.e. +10% for late adds).
            raw_cap = (
                -(-budget.total_demand // budget.planned_sections)  # ceil division
                if budget.planned_sections > 0
                else budget.max_per_section
            )
            section_cap = int(raw_cap * capacity_buffer)
            # No chairs are counted in a lab: the students take turns there.
            lab_cap, room_buffer = 0, capacity_buffer
            # A section with a size of its own asks every room for it, no more.
            sized = own_chairs(repair_budget_map, code, sec_label)
            if sized is not None:
                raw_cap = section_cap = lab_cap = sized
                room_buffer = 1.0
            # Only 4-credit courses have actual lab meetings. 2-credit
            # courses have 100-min meetings that are long lectures, not labs.
            meeting_policy = cd.get("meeting_policy")
            is_lab_course = budget.credit_hours == 4 and meeting_policy is None
            # A configured weekly shape's 100-minute lectures share the lecture
            # rooms but overlap bookings that start at other times (09:00-10:40
            # runs into the 10:30 lecture; no lecture starts at 10:45 or 16:30),
            # which the exact-start room check below never sees: score them
            # against every booking they overlap. Every other section keeps the
            # exact-start check.
            room_check_interval = meeting_policy is None and (
                shape_for(budget.meeting_pattern, cd["credit_hours"]) is not None
            )

            # Teaching-time rules: the options above are tier 1. A marker after
            # them is met once tier 1 is scored; only when tier 1 left no LEGAL
            # placeable option (none placed, or a fixed teacher's best one is
            # forbidden) does it append every other legal week of the complete
            # set (tier 2, fix plan D-C). A section tier 1 places legally is
            # placed exactly as before. Without a ruled teacher: the list itself.
            # An ENGINE teacher's section that tier 2 cannot place either is
            # RELEASED (fix plan D-B): charged to nobody for the rest of the run
            # (no clash or cap ledger, no rule; the run's map shows it TBD), and
            # placed from the course's ordinary options under the filters that do
            # not depend on a teacher. A fixed teacher is never released.
            candidates = [*all_options, _NEXT_TIER] if av_ids else all_options
            av_tier = 1
            for option in candidates:
                if option is _NEXT_TIER:
                    if av_tier == 1 and (
                        best_option is None
                        or (av_is_fixed and option_blocked(availability, av_ids, best_option))
                    ):
                        av_tier = 2
                        tried = {_meeting_signature(o) for o in all_options}
                        candidates.extend(
                            o
                            for o in _complete_legal(cd, display_code, av_ids)
                            if _meeting_signature(o) not in tried
                        )
                        if not av_is_fixed:
                            candidates.append(_NEXT_TIER)
                    elif av_tier == 2 and best_option is None:
                        av_tier = 3
                        # Would the section have been placed under its teacher
                        # without the rule? (kept for the report; a section placed
                        # teacher-less below never is unplaced, see there).
                        av_binding = any(
                            option_blocked(availability, av_ids, o)
                            and _hard_rejection(o, code, sec_label, meeting_policy) is None
                            for o in cd["all_options"]
                        )
                        av_released = (av_ids, av_binding)
                        from core.services.section_teacher_assignment import release_in_run

                        release_in_run(scenario.id, f"{code}_{sec_label}", av_ids)
                        av_ids = ()
                        section_instructors[av_key] = set()
                        if teacher_guard is not None:
                            teacher_guard.release(av_key)
                            guard_check = teacher_guard.check(av_key, (), instructor_schedule_full)
                        candidates.extend(cd["all_options"])
                    continue
                rejection = _hard_rejection(option, code, sec_label, meeting_policy)
                if rejection is not None:
                    rejection_code, rejection_ctx = rejection
                    _count_filter_rejection(filter_rejections, rejection_code, rejection_ctx)
                    if trace_enabled:
                        pr4_instructor_rejected.append((option, rejection_code, rejection_ctx))
                    continue

                # Teaching-time rules (the 4th hard filter): an option the
                # section's ENGINE teacher may not teach is rejected; a FIXED
                # teacher's ranks after every other option (still placed). An
                # engine teacher's feed is legal-only whenever he has a legal
                # week, so the filter fires only when he has none and every
                # option goes (never traced); the section is then released.
                av_rank = 0
                if av_ids and option_blocked(availability, av_ids, option):
                    if av_is_fixed:
                        av_rank = AVAILABILITY_GUARD_RANK * _forbidden_meetings(
                            availability, av_ids, option
                        )
                    else:
                        _count_filter_rejection(
                            filter_rejections,
                            INSTRUCTOR_UNAVAILABLE,
                            _availability_context(availability, av_ids, option),
                        )
                        continue

                # Room feasibility: prefer options with rooms, penalize roomless
                room_penalty = 0
                if room_tracker and not is_online and not meeting_policy:
                    for m in option:
                        duration = _to_min(m["end"]) - _to_min(m["start"])
                        # Rule: only 4-credit courses (is_lab_course) go to
                        # labs. The unified duration predicate only gates the
                        # length; the cr==4 gate must stay on both paths.
                        if is_lab_heuristic_unified():
                            rtype = (
                                "lab"
                                if (is_lab_course and meeting_requires_lab_room(duration))
                                else "lecture"
                            )
                        else:
                            rtype = "lab" if (duration > 80 and is_lab_course) else "lecture"
                        room_cap = lab_cap if rtype == "lab" else section_cap
                        if not room_tracker.is_feasible(
                            m["day"],
                            m["start"],
                            room_cap,
                            rtype,
                            board_gender,
                            end=m["end"] if room_check_interval else None,
                        ):
                            room_penalty += 100  # heavy penalty but not a hard reject

                raw_score = _score_option(
                    option,
                    cur_placed,
                    course_students,
                    my_students,
                    my_code=code,
                    placed_schedule=cur_sched,
                    other_sections_masks=all_placed_masks,
                    is_online=is_online,
                    overlap_matrix=overlap_matrix,
                    slot_density=slot_density,
                    late_nudge=not cd.get("online_windows", False),
                    my_section=f"{code}_{sec_label}",
                )
                if meeting_policy:
                    # An English course's bundle balance (rule and
                    # TIMETABLE_ENGLISH_BUNDLE_BALANCE on): |AM - PM| seats of
                    # the course after the option. 0 otherwise, as before.
                    raw_score = (
                        raw_score[0],
                        english_balance.imbalance(code, option, english_seats)
                        if english_balance is not None
                        else 0,
                        *raw_score[2:],
                    )
                # Apply the group-dependent gap weight (element [2] is
                # student_gap).  This makes S1 gap-averse and S2+ tolerant.
                # Apply strategy weights:
                # - gap_weight: amplifies idle gap penalty
                # - slot_pref: for morning strategy, heavily penalize afternoon slots
                slot_penalty = 0
                if slot_pref > 0:
                    # Each meeting in slot 2+ (afternoon) gets a big penalty
                    # Slot 0,1 = morning (free), slot 2,3,4 = afternoon (penalized)
                    for m in option:
                        if m["slot_idx"] >= 2:  # afternoon slots
                            slot_penalty += slot_pref * (m["slot_idx"] - 1)
                # Time variance: light preference for same slot across meetings
                # Too high = all courses cluster in slots 1-2
                time_var_penalty = raw_score[4] * 3

                # Slot density: push courses toward less-populated slots.
                # This breaks ties when the first few courses are being placed
                # and all options score identically — without it, everything
                # lands in slot 1.  Weight 3: enough to break ties but won't
                # override student conflict avoidance (shared*2 per overlap).
                density_penalty = 0
                for m in option:
                    density_penalty += slot_density[m["start"]] * 3
                    # Day-density: heavier weight so MON/WED get filled instead
                    # of stacking every lab on SUN/TUE/THU. Time-only slot_density
                    # above doesn't distinguish days, so the scorer used to tie
                    # on "SUN 13:00" vs "MON 13:00" and the sort order (which
                    # prefers non-consecutive days) always picked SUN. This
                    # term pushes overused days up and forces MON to win when
                    # SUN/TUE/THU are crowded.
                    density_penalty += day_density[m["day"]] * 5

                # Same-course section adjacency: create the back-to-back
                # section pair during generation, not as a later optimiser
                # repair. The penalty is added to the high-priority overlap
                # bucket below so it dominates normal gap/density concerns.
                same_course_adjacency_penalty = _same_course_back_to_back_penalty(
                    option,
                    placed_schedule,
                    code,
                    f"{code}_{sec_label}",
                )

                # Two- and three-meeting day spacing (flag-gated): in the soft
                # bucket, so it never outranks a clash, an overlap or a roomless
                # meeting. The ENG intensive policy fixes its own days and is exempt.
                day_spread_penalty = (
                    0 if meeting_policy else _section_day_spread_penalty(option, day_spread_weight)
                )

                # raw_score[5] = student_overlap_penalty (sum of shared counts
                # for overlapping course pairs).  Placed in its own score
                # position between same_course_overlap and gap, so it
                # dominates gap/density but NOT same-course constraints.
                # This is intentionally "semi-hard": overlap is always worse
                # than any gap arrangement, but a course pair with 2 shared
                # students can be overlapped if the alternative requires
                # overlapping a pair with 5 shared students.
                # Instructor compaction (flag-gated): prefer options that add no
                # idle gap to this section's instructors' day. Folded into the
                # same soft bucket as student gaps and given the SAME gap_weight,
                # so an instructor's idle minute weighs like a student's during
                # construction. Students-first is still guaranteed structurally:
                # the canonical evaluator ranks instructor gap at position 6,
                # strictly below every student term.
                instructor_gap_penalty = 0
                if gap_penalty_on:
                    _sec_ids = section_instructors.get(f"{code}|{sec_label}")
                    if _sec_ids:
                        instructor_gap_penalty = _option_instructor_gap_delta(
                            option, _sec_ids, instr_placed
                        )

                guard_rank = (
                    teacher_guard.RANK if guard_check is not None and guard_check(option) else 0
                )
                # Three meetings on three consecutive days: a guard, not a cost
                # (flag-gated; the ENG intensive policy fixes its own days).
                if day_spread_on and not meeting_policy and _option_is_day_run(option):
                    guard_rank += DAY_RUN_GUARD_RANK
                fifth_day_penalty = (
                    FIFTH_DAY_WEIGHT
                    * _option_fifth_day_cost(
                        option, fifth_day_teachers, instructor_schedule_full, fifth_day_max
                    )
                    if fifth_day_teachers
                    else 0
                )
                # English access (design E.24): 1000 per unit of V the option
                # adds, capped below DAY_RUN_GUARD_RANK (and so below the
                # teacher guard and the availability rank) and above every
                # later score element (the different-day 1000 and adjacency
                # 5000 terms sit in elements 1 and 2). A rank, never a filter.
                english_rank = (
                    english_guard.rank(code, option, english_seats)
                    if english_guard is not None
                    else 0
                )
                score = (
                    raw_score[0] + guard_rank + av_rank + english_rank,
                    raw_score[1],
                    raw_score[5] + same_course_adjacency_penalty,
                    raw_score[2] * gap_weight
                    + slot_penalty
                    + time_var_penalty
                    + room_penalty
                    + density_penalty
                    + instructor_gap_penalty * gap_weight
                    + day_spread_penalty
                    + fifth_day_penalty,
                    raw_score[3],
                    raw_score[4],
                )
                if trace_enabled:
                    pr3_scored_options.append((score, option))
                if score < best_score:
                    best_score = score
                    best_option = option
                    tied_best = 1
                elif tie_rng is not None and score == best_score:
                    # Reservoir sampling changes only exact score ties. All hard
                    # filters and the complete quality tuple still lead selection.
                    tied_best += 1
                    if tie_rng.randrange(tied_best) == 0:
                        best_option = option

            # PR3 commit 5 — warm-start retention (flag-gated).
            # Priority: PR1 locks (handled by the preload skip above) →
            # PR3 warm-start retention → cold-start scoring. When a
            # baseline slot is still feasible (it survived room/feasibility
            # filtering into ``pr3_scored_options``), swap it in as the
            # chosen option.
            section_code_full = f"{code}|{sec_label}"
            baseline_failure_code: str | None = None
            baseline_failure_context: dict = {}
            baseline_option_matched: tuple[dict, ...] | None = None
            warm_start_retained = False
            if warm_start_on and normalised_baseline is not None:
                baseline_option_matched = apply_warm_start(
                    section_code_full, normalised_baseline, all_options
                )
                if baseline_option_matched is not None:
                    # Was it feasibility-clean (i.e. it was scored)?
                    feasible = any(opt is baseline_option_matched for _s, opt in pr3_scored_options)
                    # Never retained at a time its fixed teacher may not teach (an
                    # engine teacher's such options are filtered before scoring),
                    # nor at one that costs more English access than the best.
                    if (
                        feasible
                        and not (
                            av_ids and option_blocked(availability, av_ids, baseline_option_matched)
                        )
                        and not (
                            english_guard is not None
                            and best_option is not None
                            and english_guard.rank(code, baseline_option_matched, english_seats)
                            > english_guard.rank(code, best_option, english_seats)
                        )
                    ):
                        best_option = baseline_option_matched
                        warm_start_retained = True
                    # else: the baseline option was filtered out pre-score
                    # (e.g. instructor clash); no specific failure code is
                    # surfaced for the trace in that case.

            if best_option is None:
                total_skipped += 1
                # English access: a section tried and left unplaced is no longer
                # projected (both exits below), so the rest of this board, the
                # pass's later boards and the report price the board that exists.
                if english_access is not None:
                    english_access.fail(code)
                # Teaching-time rules: a section left off the board even with
                # its teacher released, that its teacher would have placed had
                # the rule not existed ("binding"). A released section is placed
                # by any option its teacher would pass the other filters with,
                # so this list stays empty; the key is kept (fix plan D-B).
                if av_released is not None and av_released[1]:
                    availability_unplaced.append(
                        {
                            "section": av_key,
                            "instructor_ids": list(av_released[0]),
                            "binding": True,
                        }
                    )
                # Room fit is only ever a penalty, so an option that reaches
                # scoring always wins something: no best option means the hard
                # filters (instructor clash, daily cap, same-course overlap)
                # removed every one. Report the filter that removed most, under
                # the course identity — scenario 667's CS112 PROGRAMMING II,
                # blocked by instructor clashes, used to read as a room shortage
                # of a bare "CS112".
                if filter_rejections:
                    reason, (_count, context) = max(
                        filter_rejections.items(), key=lambda item: item[1][0]
                    )
                    room_failures.append(
                        RoomFailureReason(
                            code=reason,
                            day="",
                            start_time="",
                            end_time="",
                            course_code=code,
                            section_code=sec_label,
                            context={
                                **context,
                                "options": len(all_options),
                                "rejected_by": {k: v[0] for k, v in filter_rejections.items()},
                            },
                        ).to_dict()
                    )
                    continue
                # PR2 commit 4 — Site 1: scoring loop found no feasible option.
                # No option survived scoring, so there's no specific (day,
                # start_time, end_time) to report — slot fields stay empty
                # strings. When the oracle is off, default to NO_ROOM_CAPACITY
                # (commit 3 parity). When it's on, run the Stage 1 refinement
                # chain against the overall room pool: type → gender → capacity.
                # We deliberately pick the required type from the course's
                # ``is_lab_course`` flag rather than any specific meeting —
                # the scoring loop ran against every option and none
                # survived, so the coarse pool check is what we can prove.
                refined: RoomFailureReason | None = None
                if is_room_oracle_enabled() and room_tracker:
                    section_dict = {
                        "course_code": display_code,
                        "section_code": sec_label,
                        "day": "",
                        "start_time": "",
                        "end_time": "",
                        "demand": raw_cap,
                        "room_type_required": "lab" if is_lab_course else "lecture",
                        "gender_required": board_gender,
                    }
                    refined = (
                        check_type_feasibility(section_dict, room_tracker.rooms)
                        or check_gender_feasibility(section_dict, room_tracker.rooms)
                        or check_capacity_feasibility(section_dict, room_tracker.rooms, room_buffer)
                    )
                if refined is None:
                    refined = RoomFailureReason(
                        code=NO_ROOM_CAPACITY,
                        day="",
                        start_time="",
                        end_time="",
                        course_code=display_code,
                        section_code=sec_label,
                    )
                room_failures.append(refined.to_dict())
                continue

            if guard_check is not None and guard_check(best_option):
                teacher_guard_ranked_last.append(
                    {
                        "section": f"{code}|{sec_label}",
                        "reason": "boxes_a_later_section"
                        if section_instructors.get(f"{code}|{sec_label}")
                        else "no_eligible_teacher_free",
                    }
                )
            if av_is_fixed and option_blocked(availability, av_ids, best_option):
                availability_ranked_last.append(
                    {
                        "section": av_key,
                        "instructor_ids": list(av_ids),
                        "reason": "rule_cannot_be_met",
                    }
                )
            if av_released is not None:
                availability_released.append(
                    {"section": av_key, "instructor_ids": list(av_released[0])}
                )
            elif av_dropped and f"{code}_{sec_label}" in av_dropped:
                # The map in force ignored this section's stored engine row for a
                # rule alone: record it like a release, so the stored row is
                # replaced by the teacher the layout allows (RR-1). Only a section
                # placed here: a row of an already placed one is left alone.
                from core.services.section_teacher_assignment import release_in_run

                dropped_id = av_dropped[f"{code}_{sec_label}"]
                availability_released.append({"section": av_key, "instructor_ids": [dropped_id]})
                release_in_run(scenario.id, f"{code}_{sec_label}", (dropped_id,))

            # ── Persist the chosen placement ──────────────────────────
            # TermSection: the logical section record (e.g. "MATH101 S1").
            ts, created = TermSection.objects.get_or_create(
                scenario=scenario,
                course_key=code,
                section=sec_label,
                defaults={
                    "course_code": display_code,
                    "course_number": display_code,
                    "course_name": cd.get("course_name") or display_code,
                    "available_capacity": sized or cd["budget"].max_per_section,
                    "source_tag": AUTO_SECTION_SOURCE_TAG,
                },
            )
            if not created:
                # A label Remove freed is reused: drop the meeting rows its
                # earlier pattern left behind (a workspace section of this
                # scenario on no board only), or they stand beside the new
                # ones - two 75-minute rows beside two 100-minute ones when a
                # course was re-shaped and placed again.
                _drop_stale_workspace_meetings(ts, scenario.id)

            # TermSectionMeeting + SectionPlacement: one row per meeting
            # day.  Also update the in-memory tracking structures so
            # subsequent placements see the new constraints.
            meeting_results = []
            preferred_room = None  # room stability: try same room for all meetings
            for m in best_option:
                # Assign room if tracker available
                assigned_room = ""
                if room_tracker and not is_online and not meeting_policy:
                    duration = _to_min(m["end"]) - _to_min(m["start"])
                    # Same cr==4 (is_lab_course) gate as the scoring loop above.
                    if is_lab_heuristic_unified():
                        rtype = (
                            "lab"
                            if (is_lab_course and meeting_requires_lab_room(duration))
                            else "lecture"
                        )
                    else:
                        rtype = "lab" if (duration > 80 and is_lab_course) else "lecture"
                    # Try preferred room first (same room as previous meetings)
                    if preferred_room and room_tracker.is_feasible(
                        m["day"], m["start"], section_cap, rtype, board_gender, end=m["end"]
                    ):
                        # Overlap-aware check: does any interval on this day
                        # that intersects [m.start, m.end] already hold
                        # preferred_room? Catches e.g. 10:30-11:45 vs 10:50-12:05.
                        busy_here = room_tracker._overlapping_rooms(
                            m["day"],
                            room_tracker._mins(m["start"]),
                            room_tracker._mins(m["end"]),
                        )
                        if preferred_room not in busy_here:
                            from core.models import Room as _RoomModel

                            pr_obj = _RoomModel.objects.filter(room_code=preferred_room).first()
                            if (
                                pr_obj
                                and pr_obj.capacity >= section_cap
                                and pr_obj.room_type == rtype
                                and (
                                    not board_gender
                                    or (pr_obj.section or "").upper() == board_gender
                                )
                            ):
                                room_tracker.mark_used(
                                    m["day"], m["start"], m["end"], preferred_room
                                )
                                assigned_room = preferred_room

                    if not assigned_room:
                        # For lab meetings, don't filter by capacity — lab rooms
                        # have fixed physical size. Section demand may exceed lab
                        # capacity because students rotate through lab slots.
                        room_cap = lab_cap if rtype == "lab" else section_cap
                        best_fit = room_tracker.assign_best_fit(
                            m["day"],
                            m["start"],
                            room_cap,
                            rtype,
                            board_gender,
                            end=m["end"],
                        )
                        if best_fit:
                            assigned_room = best_fit
                        else:
                            assigned_room = "UNASSIGNED"
                            # PR2 commit 4 — Site 2: tracker.assign_best_fit
                            # returned None for this meeting. Run the
                            # refinement chain: type → gender → capacity →
                            # occupancy. Labs pass demand=0 to the helpers
                            # because the existing control flow skips
                            # capacity filtering for lab rooms (rotation
                            # model); this keeps the oracle symmetric with
                            # the tracker behaviour so we don't spuriously
                            # report NO_ROOM_CAPACITY for a lab pool that
                            # the tracker would have treated as adequate.
                            m_section_dict = {
                                "course_code": display_code,
                                "section_code": sec_label,
                                "day": m["day"],
                                "start_time": m["start"],
                                "end_time": m["end"],
                                "demand": lab_cap if rtype == "lab" else raw_cap,
                                "room_type_required": rtype,
                                "gender_required": board_gender,
                            }
                            m_refined: RoomFailureReason | None = None
                            if is_room_oracle_enabled():
                                m_refined = (
                                    check_type_feasibility(m_section_dict, room_tracker.rooms)
                                    or check_gender_feasibility(m_section_dict, room_tracker.rooms)
                                    or check_capacity_feasibility(
                                        m_section_dict,
                                        room_tracker.rooms,
                                        room_buffer,
                                    )
                                    or check_occupancy(
                                        m_section_dict,
                                        room_tracker.rooms,
                                        room_tracker._overlapping_rooms(
                                            m["day"],
                                            room_tracker._mins(m["start"]),
                                            room_tracker._mins(m["end"]),
                                        ),
                                    )
                                )
                            if m_refined is None:
                                m_refined = RoomFailureReason(
                                    code=NO_ROOM_CAPACITY,
                                    day=m["day"],
                                    start_time=m["start"],
                                    end_time=m["end"],
                                    course_code=display_code,
                                    section_code=sec_label,
                                )
                            room_failures.append(m_refined.to_dict())
                            # Queue this meeting for the post-greedy repair pass,
                            # carrying the very failure record it raised so a
                            # rescue prunes exactly that record (the record names
                            # the display code, which two courses can share).
                            unassigned_for_repair.append(
                                {
                                    "ts_id": ts.id,
                                    "day": m["day"],
                                    "start": m["start"],
                                    "end": m["end"],
                                    "demand": lab_cap if rtype == "lab" else raw_cap,
                                    "room_type": rtype,
                                    "gender": board_gender,
                                    "course_key": code,
                                    "section_code": sec_label,
                                    "budget_map": repair_budget_map,
                                    "failure": room_failures[-1],
                                }
                            )
                    if not preferred_room and assigned_room and assigned_room != "UNASSIGNED":
                        preferred_room = assigned_room

                TermSectionMeeting.objects.get_or_create(
                    term_section=ts,
                    day=m["day"],
                    start_time=m["start"],
                    end_time=m["end"],
                    defaults={"room": "", "instructor": ""},
                )
                SectionPlacement.objects.get_or_create(
                    board=board,
                    term_section=ts,
                    day=m["day"],
                    start_time=m["start"],
                    defaults={"end_time": m["end"], "room": assigned_room},
                )
                mask = _time_mask(m["day"], m["start"], m["end"])
                placed_masks.append((code, mask))
                placed_schedule.append(
                    (m["day"], m["start"], m["end"], code, f"{code}_{sec_label}")
                )
                if gap_penalty_on:
                    _ms = _hhmm_to_min(m["start"])
                    _me = _hhmm_to_min(m["end"])
                    if _ms >= 0 and _me >= 0:
                        for _iid in section_instructors.get(f"{code}|{sec_label}", ()):
                            instr_placed.setdefault(_iid, []).append((m["day"], _ms, _me))
                if instructor_clash_on:
                    # Record this just-placed session so the CLASH filter (and the
                    # daily cap, when on) sees same-run siblings. Gated on
                    # instructor_clash_on, NOT daily_cap_on: the cap flag defaults
                    # OFF, so gating here left instructor_schedule_full frozen at
                    # DB state for the whole run. On a from-scratch rebuild that
                    # state is empty (_reset_unlocked_placements deletes the
                    # meeting rows), so two sections of DIFFERENT courses sharing
                    # an instructor could both be placed into overlapping slots on
                    # the SAME board within one call and neither could see the
                    # other. Cross-board clashes were caught only because each
                    # later board re-reads the meeting rows earlier boards wrote.
                    _section_full_cap = f"{code}|{sec_label}"
                    _start_min = _to_min(m["start"])
                    _end_min = _to_min(m["end"])
                    for _iid in section_instructors.get(_section_full_cap, ()):
                        instructor_schedule_full.setdefault(_iid, set()).add(
                            (_section_full_cap, m["day"].upper(), _start_min, _end_min)
                        )
                all_placed_masks.append((code, mask))
                slot_density[m["start"]] += 1
                day_density[m["day"]] += 1
                _meeting_entry = {
                    "day": m["day"],
                    "start": m["start"],
                    "end": m["end"],
                    "room": assigned_room,
                }
                meeting_results.append(_meeting_entry)
                meeting_result_refs[(ts.id, m["day"], m["start"])] = _meeting_entry

            # English access: commit the section to the ledger. A label another
            # board already holds is that same TermSection (get_or_create above),
            # now wider than the section the ledger knew: read it again.
            if english_access is not None:
                widened = english_access.widens_a_placed_section(code, sec_label)
                english_access.commit(code, sec_label, best_option, english_seats)
                reseeded = (
                    seed_greedy_english_access(
                        scenario.id,
                        course_keys=[entry["code"] for entry in course_data],
                        failed=english_access.failed,
                    )
                    if widened
                    else None
                )
                if reseeded is not None:
                    reseeded.violations_at_start = english_access.violations_at_start
                    reseeded.left_unplaced = english_access.left_unplaced
                    reseeded.untried = english_access.untried
                    english_access = reseeded
                    if english is not None:
                        english.ledger = reseeded
                    if english_guard is not None:
                        english_guard = reseeded
                    if english_balance is not None:
                        english_balance = reseeded

            # Course-level instructor → legacy free-text clash key. Resolve the
            # primary CourseInstructor for this scenario's gender + program and
            # fan its name into the section's meeting rows, so the default
            # INSTRUCTOR_CLASH path works with zero scenario coupling.
            if av_released is None:
                _apply_course_instructor(ts, scenario, board, display_code)
            else:
                # Released: the run's map charges nobody, so no name (D-B).
                from core.services.section_teacher_assignment import released_view

                _apply_course_instructor(
                    ts,
                    scenario,
                    board,
                    display_code,
                    assignment=released_view(
                        _av_assignment, {f"{code}_{sec_label}": av_released[0]}
                    ),
                )

            total_placed += 1
            placement_results.append(
                {
                    "course_key": code,
                    "course_code": display_code,
                    "course_name": cd.get("course_name") or display_code,
                    "section": sec_label,
                    "credit_hours": cd["credit_hours"],
                    "meetings": meeting_results,
                    "conflict_score": best_score[0],
                }
            )

            # PR3 commit 3 — build the DecisionTrace for this placement.
            # First-successful-placement only (ChatGPT commit-3 ruling E);
            # no re-capture on polish paths. Alternatives = top-3 by score
            # rank, best-rejected first (ruling F1), classified by the
            # first hard reason they fail. Options with no hard reason
            # (feasibility-clean but lost on score) are skipped — rejection
            # codes must be known sentinels (acceptance bar #2) and "lost
            # on score" has no honest name.
            if trace_enabled and best_option is not None:
                chosen_first = best_option[0]
                alternatives = _build_pr3_alternatives(
                    scored_options=pr3_scored_options,
                    winning_option=best_option,
                    placed_schedule=placed_schedule,
                    course_students=course_students,
                    my_students=my_students,
                    my_code=code,
                    meeting_results=meeting_results,
                    instructor_rejected=pr4_instructor_rejected,
                )
                # PR3 commit 5 — warm-start fallback: prepend the
                # baseline's real failure reason so the registrar can
                # see *why* the previous placement no longer works.
                # Only applies when warm-start was requested, baseline
                # matched a real option, but the option was filtered
                # before scoring (e.g. an instructor clash).
                if (
                    warm_start_on
                    and not warm_start_retained
                    and baseline_option_matched is not None
                    and baseline_failure_code is not None
                ):
                    baseline_first_meeting = baseline_option_matched[0]
                    baseline_alt = Alternative(
                        day=baseline_first_meeting["day"],
                        start_time=baseline_first_meeting["start"],
                        end_time=baseline_first_meeting["end"],
                        room="",
                        rejection_code=baseline_failure_code,
                        rejection_context=baseline_failure_context,
                    )
                    alternatives = [baseline_alt] + [
                        alt
                        for alt in alternatives
                        if not (
                            alt.day == baseline_alt.day
                            and alt.start_time == baseline_alt.start_time
                            and alt.end_time == baseline_alt.end_time
                        )
                    ]
                    alternatives = alternatives[:3]
                decision_trace[section_code_full] = DecisionTrace(
                    section_code=section_code_full,
                    course_code=display_code,
                    chosen_day=chosen_first["day"],
                    chosen_start_time=chosen_first["start"],
                    chosen_end_time=chosen_first["end"],
                    chosen_room=meeting_results[0].get("room", "") if meeting_results else "",
                    alternatives=tuple(alternatives),
                ).to_dict()

    # Post-greedy rooming-repair — try to rescue UNASSIGNED meetings by
    # re-fitting or 1-swapping against already-placed rooms. No-op when
    # the repair list is empty (all meetings got a room first try).
    if room_tracker and unassigned_for_repair:
        from core.services.timetable_rooming import repair_unassigned_after_greedy

        try:
            # English access (rule on): the attempt runs in a savepoint of its own
            # (``_auto_place_board_english``), so a database error this pass
            # swallows must stay in a savepoint too, or the rest of the attempt
            # could not query.
            with transaction.atomic() if english is not None else nullcontext():
                _repaired = repair_unassigned_after_greedy(
                    board=board,
                    tracker=room_tracker,
                    unassigned_records=unassigned_for_repair,
                    meeting_result_refs=meeting_result_refs,
                    room_failures=room_failures,
                )
            if _repaired:
                logger.info(
                    "auto_place_board(board=%s): rooming-repair rescued %d meeting(s)",
                    board_id,
                    _repaired,
                )
        except Exception:
            logger.exception(
                "auto_place_board(board=%s): rooming-repair pass failed; "
                "leaving UNASSIGNED placements as-is",
                board_id,
            )

    # PR6 commit 3 — stop the greedy clock. Flag-off path stays at zeros.
    _stage_telemetry = empty_stage_telemetry()
    if _telemetry_on:
        record_stage_ms(_stage_telemetry, "greedy", int((time.perf_counter() - _greedy_t0) * 1000))
        record_stage_iterations(_stage_telemetry, "greedy", _greedy_attempts)

    logger.info(
        "auto_place_board(board=%s): placed=%d skipped=%d "
        "lock_rule_on=%s (rejections=%d) warm_start_on=%s (baseline_provided=%s)",
        board_id,
        total_placed,
        total_skipped,
        lock_rule_on,
        len(pr1_lock_rejections),
        warm_start_on,
        normalised_baseline is not None,
    )

    _rfb = room_failure_breakdown(room_failures)
    return {
        "placed": total_placed,
        "skipped": total_skipped,
        "placements": placement_results,
        "capacity_buffer": capacity_buffer,
        "pr1_lock_rejections": pr1_lock_rejections,
        "room_failures": room_failures,
        "room_failure_breakdown": _rfb,
        # PR4 commit 7 — authoritative buffer-only counter, derived from
        # the breakdown so it cannot drift from the underlying failure
        # records.
        "buffer_only_rejects": _rfb.get(ROOM_BUFFER_REJECT, 0),
        "unplaced_count": total_skipped,
        # PR3 commit 3 — key is always present for schema stability.
        # Empty dict when the flag is off or no sections were placed.
        "decision_trace": decision_trace,
        # PR3 commit 5 — perturbation counters against the baseline.
        # With ``baseline_placements=None`` every placement is reported
        # as ``newly_placed``; with a baseline, the four counters split
        # placements into unchanged / changed / newly_placed / removed.
        #
        # PR3 commit 6 — scope the baseline to THIS board's course set
        # before counting. The caller (``auto_place_scenario`` /
        # ``optimise_scenario_timetable_v2``) fans a scenario-wide
        # baseline out to every board; without scoping, each board
        # would report every other board's baseline entries as
        # ``removed``, and summing the four counters at the scenario
        # level would over-count removals by (num_boards-1)×.
        # Scoping by course_code is sufficient because section codes
        # (``<course>|<section>``) are globally unique across boards
        # within a scenario — the same invariant that
        # ``_merge_board_decision_traces`` relies on.
        "perturbation_metric": compute_perturbation_metric(
            placement_results,
            (
                {
                    k: v
                    for k, v in normalised_baseline.items()
                    if k.split("|", 1)[0] in board_courses
                }
                if normalised_baseline is not None
                else None
            ),
        ),
        # PR6 commit 3 — schema-stable telemetry block. Keys always
        # present; values populated when the flag is on, zero otherwise.
        "stage_telemetry": _stage_telemetry,
        # One teacher per section only: the sections placed at an option the
        # guard ranked last, because every option was.
        **(
            {"teacher_guard": {"ranked_last": teacher_guard_ranked_last}}
            if teacher_guard is not None
            else {}
        ),
        # Teaching-time rules only (a teacher this scenario can charge has one):
        # the fixed-teacher sections placed at a time their teacher may not teach
        # ("rule cannot be met"), the sections the rule kept off the board even
        # teacher-less ("unplaced", empty in practice), and the sections placed
        # with their engine teacher released ("released", fix plan D-B).
        **(
            {
                "instructor_availability": {
                    "ranked_last": availability_ranked_last,
                    "unplaced": availability_unplaced,
                    "released": availability_released,
                }
            }
            if availability
            else {}
        ),
        # English access only (rule on and something English in play): V and B
        # of the scenario's boards after this call, planned sections not placed
        # yet projected as N seats (``timetable_english_access_db``).
        **({"english_access": english_access.report()} if english_access is not None else {}),
    }


def _adaptive_scenario(scenario_id: int, candidate_gen_budget: float | None = None) -> dict:
    """Adaptive portfolio: greedy → local search per board.

    1. Greedy compact baseline (always produces a feasible solution).
    2. (No CP-SAT solve: the warm-started one never changed a board; see Phase 2 below.)
    3. Simulated annealing polish on the greedy board.

    Never returns an empty board — greedy baseline is the floor.
    """
    import logging

    from core.services.timetable_local_search import optimize_and_persist_board

    logger = logging.getLogger(__name__)

    boards = DeliveryBoard.objects.filter(scenario_id=scenario_id).order_by("display_order")
    board_results = {}
    total_placed = 0
    total_skipped = 0
    phases_log = {}

    for board in boards:
        label = board.label
        phase_info = {"greedy": None, "cpsat": None, "local_search": None}

        # ── Phase 1: Greedy baseline ────────────────────────────
        greedy = auto_place_board(board.id, strategy="compact")
        phase_info["greedy"] = {"placed": greedy["placed"], "skipped": greedy["skipped"]}
        best_placed = greedy["placed"]

        # ── Phase 2: no CP-SAT solve ────────────────────────────
        # The warm-started placement solve that stood here never changed a board
        # (measured 2026-11-23: it returned "optimal" with nothing placed in every
        # solve of six scenarios, none was kept). Its model holds only the sections
        # still free after the greedy placement: empty when the greedy placed them
        # all, and otherwise "place every one of the sections the greedy could not",
        # which the solver does not finish (UNKNOWN after the whole 3-8 s budget,
        # and after 30 s on a crowded board). Its hints name placements that are
        # not in its model, and it was never kept in any measured solve: a kept
        # result would have replaced the greedy's placements
        # (``persist_solver_result`` clears them all) with its own leftovers.
        # ``solve_board_with_hints`` stays in ``timetable_solver`` for its own
        # callers; see tests/test_adaptive_no_hinted_solve.py.
        phase_info["cpsat"] = {
            "status": "skipped",
            "placed": 0,
            "objective": 0,
            "improved": False,
        }

        # ── Phase 3: Local search polish ────────────────────────
        _sa_seconds = 5.0
        if candidate_gen_budget and candidate_gen_budget > 0:
            _sa_seconds = min(_sa_seconds, candidate_gen_budget)
        try:
            sa = optimize_and_persist_board(board.id, max_seconds=_sa_seconds)
            phase_info["local_search"] = {
                "status": sa.get("status", "unknown"),
                "cost_before": sa.get("cost_before", 0),
                "cost_after": sa.get("cost_after", 0),
            }
        except Exception:
            logger.exception("adaptive[%s]: local search failed", label)
            phase_info["local_search"] = {"status": "error"}

        # ── Phase 4: Hotspot feasibility check ──────────────────
        from core.services.timetable_pair_feasibility import find_infeasible_hotspots

        try:
            from core.services.timetable_overlap import build_overlap_matrix as _bom_phase4

            board_courses_p4 = set(
                ScenarioSectionBudget.objects.filter(
                    scenario=board.scenario, programme_term=board.nominal_term
                ).values_list("course_key", flat=True)
            )
            om_p4 = _bom_phase4(board.scenario_id, board_courses_p4)
            infeasible = find_infeasible_hotspots(board.id, om_p4)
            phase_info["feasibility"] = {
                "checked": True,
                "infeasible_pairs": len(infeasible),
                "details": [
                    {
                        "pair": f"{r['course_a']} vs {r['course_b']}",
                        "shared": r["shared_students"],
                        "max_flow": r["max_assignable"],
                    }
                    for r in infeasible
                ],
            }
            if infeasible:
                logger.warning(
                    "adaptive[%s]: %d infeasible hotspot pairs detected",
                    label,
                    len(infeasible),
                )
        except Exception:
            logger.exception("adaptive[%s]: feasibility check failed", label)
            phase_info["feasibility"] = {"checked": False}

        # Report actual placements from DB (may have been improved by CP-SAT or SA)
        final_placements = list(
            SectionPlacement.objects.filter(board=board)
            .select_related("term_section")
            .values_list(
                "term_section__course_code",
                "term_section__section",
                "day",
                "start_time",
                "end_time",
            )
        )
        # Carry the greedy baseline's full schema (decision_trace,
        # stage_telemetry, room_failures, perturbation_metric,
        # capacity_buffer, etc.) forward, then overlay the adaptive
        # post-greedy phases. Keeps the observability payload shape
        # byte-identical across strategies.
        overlaid = dict(greedy)
        overlaid["placed"] = best_placed
        overlaid["placements"] = [
            {"course_code": cc, "section": sec, "meetings": [{"day": d, "start": s, "end": e}]}
            for cc, sec, d, s, e in final_placements
        ]
        board_results[label] = overlaid
        total_placed += best_placed
        total_skipped += greedy["skipped"]
        phases_log[label] = phase_info

    return {
        "boards": board_results,
        "total_placed": total_placed,
        "total_skipped": total_skipped,
        "adaptive_phases": phases_log,
    }


def _build_scenario_result(scenario_id: int) -> dict:
    """Build a result dict from the current DB state of a scenario.

    ``decision_trace`` is always emitted as an empty dict on this path
    because this builder reconstructs the result from DB state alone,
    after in-memory traces from the original placement calls have been
    discarded. PR3 schema-stability clause: the key is always present
    (and commit 6 adds ``perturbation_metric`` with the same invariant).
    """
    boards = DeliveryBoard.objects.filter(scenario_id=scenario_id).order_by("display_order")
    results = {}
    total_placed = 0
    for board in boards:
        placed = (
            SectionPlacement.objects.filter(board=board)
            .values("term_section_id")
            .distinct()
            .count()
        )
        results[board.label] = {
            "placed": placed,
            "skipped": 0,
            "decision_trace": {},
            "perturbation_metric": dict(_EMPTY_PERTURBATION_METRIC),
        }
        total_placed += placed
    return {
        "boards": results,
        "total_placed": total_placed,
        "total_skipped": 0,
        "decision_trace": {},
        "perturbation_metric": dict(_EMPTY_PERTURBATION_METRIC),
    }


def _with_greedy_availability_reports(result: dict, greedy: dict) -> dict:
    """``result`` (rebuilt from the database) with each board's greedy
    ``instructor_availability`` report carried over (fix plan D-N): the sections
    placed against a fixed teacher's rule, and those released from an engine
    teacher, are reported by every strategy. A board whose greedy carried no
    report (no rule binds a teacher of the scenario) gains nothing."""
    for label, board_result in greedy.items():
        report = board_result.get("instructor_availability")
        if report is not None and label in result["boards"]:
            result["boards"][label]["instructor_availability"] = report
    return result


def _merge_board_decision_traces(boards_result: dict) -> dict:
    """Merge per-board ``decision_trace`` dicts into a scenario-level dict.

    Used by every path through ``auto_place_scenario`` so the top-level
    return payload always carries a merged trace (PR3 schema stability).
    Section codes are scoped ``<course>|<section>`` and are unique across
    boards within a scenario, so flat-merging via ``dict.update`` is
    loss-free — if a duplicate ever appeared it would indicate a
    scenario-level invariant violation elsewhere.
    """
    merged: dict[str, dict] = {}
    for board_result in boards_result.values():
        trace = board_result.get("decision_trace", {})
        if trace:
            merged.update(trace)
    return merged


_EMPTY_PERTURBATION_METRIC: dict[str, int] = {
    "changes_from_baseline_count": 0,
    "unchanged_count": 0,
    "newly_placed_count": 0,
    "removed_count": 0,
}


def _sum_board_perturbation_metrics(boards_result: dict) -> dict:
    """Sum per-board ``perturbation_metric`` dicts at the scenario level.

    PR3 commit 6. Each of the four counters is additive across boards
    *provided* each board already scoped the caller-supplied baseline to
    its own course set before counting — otherwise ``removed_count``
    double-counts. ``auto_place_board`` handles the scoping; this helper
    is a pure sum.

    Boards that did not emit the key (e.g. a future non-greedy path) are
    treated as all-zero rather than raising, so adding new strategies
    does not break the schema-stability invariant.
    """
    totals = dict(_EMPTY_PERTURBATION_METRIC)
    for board_result in boards_result.values():
        metric = board_result.get("perturbation_metric") or {}
        for key in totals:
            totals[key] += int(metric.get(key, 0))
    return totals


def auto_place_scenario(
    scenario_id: int,
    strategy: str = DEFAULT_STRATEGY,
    baseline_placements: dict | None = None,
    candidate_gen_budget: float | None = None,
    cap_placement_model: bool = False,
) -> dict:
    """Place each board in a replayable strategy stream when a run seed is bound.

    ``cap_placement_model``: the "optimal" strategy does not build a CP-SAT placement model
    past ``OPTIMAL_PLACEMENT_MAX_MODEL_ELEMENTS`` (the V2 flow asks for it; see there)."""
    # Candidate evaluation and winner re-placement must enter the same logical
    # strategy stream, independently of which portfolio stages ran before them.
    context = (
        seeded_timetable_run(seed_for(f"classic:strategy:{strategy}"))
        if current_run_seed() is not None
        else nullcontext()
    )
    # One teaching-time rule read for the whole placement (every board, solve and
    # pass below); re-entrant under a run's own scope. English access (rule on):
    # one pass, so the boards share one demand read and a section a board left
    # unplaced leaves the later boards' projection.
    english_pass = (
        english_access_pass(scenario_id) if is_english_access_rule_enabled() else nullcontext()
    )
    with context, availability_scope(scenario_id), english_pass:
        return _auto_place_scenario(
            scenario_id,
            strategy=strategy,
            baseline_placements=baseline_placements,
            candidate_gen_budget=candidate_gen_budget,
            cap_placement_model=cap_placement_model,
        )


def _auto_place_scenario(
    scenario_id: int,
    strategy: str = DEFAULT_STRATEGY,
    baseline_placements: dict | None = None,
    candidate_gen_budget: float | None = None,
    cap_placement_model: bool = False,
) -> dict:
    """Auto-place sections on every board in a scenario.

    Iterates over all ``DeliveryBoard`` rows belonging to the scenario
    (ordered by ``display_order``) and calls ``auto_place_board`` for each.

    Parameters
    ----------
    scenario_id : int
        Primary key of the ``TimetableScenario``.
    strategy : str
        Placement strategy to apply.
    baseline_placements : dict | None
        PR3 commit 6 — optional scenario-wide warm-start baseline. Keys
        are ``"<course>|<section>"`` strings; values are either
        ``BaselinePlacement`` dataclasses or plain dicts with ``day``
        / ``start_time`` / ``end_time`` fields. Fanned out to every
        ``auto_place_board`` call unmodified; each board scopes the map
        down to its own courses internally (see the ``auto_place_board``
        return-site comment on why scoping lives there, not here).

    Returns
    -------
    dict
        ``{"boards": {label: board_result, ...}, "total_placed": int,
        "total_skipped": int, "decision_trace": {...},
        "perturbation_metric": {...}}`` where each *board_result* has
        the same shape as the return value of ``auto_place_board``.
        ``decision_trace`` is the scenario-level flat-merge of every
        board's per-section traces (PR3 commit 4). ``perturbation_metric``
        is the four-counter sum across boards (PR3 commit 6). Non-greedy
        strategies that cannot observe baseline (CP-SAT solver, SA, load
        balancer) emit an all-zero metric for schema stability.
    """

    # candidate_gen_budget caps the per-board solver budgets of the heavy
    # strategies when this run is only producing a *candidate* for ranking (the
    # V2 sweep). Candidates are re-placed and fully polished after the winner is
    # chosen, so a tight budget here saves wall-clock without affecting the final
    # board. ``None`` (the default — every standalone caller) leaves budgets at
    # full strength.
    def _cap(seconds: float) -> float:
        if candidate_gen_budget and candidate_gen_budget > 0:
            return min(seconds, candidate_gen_budget)
        return seconds

    # Adaptive: greedy baseline → local search polish
    if strategy == "adaptive":
        result = _adaptive_scenario(scenario_id, candidate_gen_budget=candidate_gen_budget)
        result.setdefault("decision_trace", _merge_board_decision_traces(result.get("boards", {})))
        # PR3 commit 6 — schema stability. Adaptive does not observe the
        # caller's baseline (no warm-start wire-through), so report the
        # all-zero metric rather than a silent omission.
        result.setdefault(
            "perturbation_metric", _sum_board_perturbation_metrics(result.get("boards", {}))
        )
        return result

    # Use CP-SAT solver for "optimal" strategy — per-board fallback to compact
    if strategy == "optimal":
        import logging

        from core.services.timetable_solver import (
            OPTIMAL_PLACEMENT_MAX_MODEL_ELEMENTS,
            solve_scenario,
        )

        logger = logging.getLogger(__name__)
        # With cap_placement_model (the V2 sweep and the re-placement of its winner) the
        # strategy does not build a placement model past production's size cap: every such
        # model answered UNKNOWN (see OPTIMAL_PLACEMENT_MAX_MODEL_ELEMENTS). Without it
        # (a standalone run) nothing changes.
        result = solve_scenario(
            scenario_id,
            time_limit_seconds=_cap(5.0),
            max_model_elements=OPTIMAL_PLACEMENT_MAX_MODEL_ELEMENTS
            if cap_placement_model
            else None,
        )
        boards_result = result.get("boards", {})

        # Per-board fallback: only re-run compact on boards that got 0 placements
        empty_boards = DeliveryBoard.objects.filter(
            scenario_id=scenario_id,
        ).exclude(label__in=[lbl for lbl, b in boards_result.items() if b.get("placed", 0) > 0])

        for board in empty_boards:
            logger.warning("optimal: CP-SAT empty on '%s', falling back to compact", board.label)
            r = auto_place_board(board.id, strategy="compact")
            boards_result[board.label] = r
            result["total_placed"] = result.get("total_placed", 0) + r["placed"]

        # PR3 commit 4: surface per-board traces at the scenario level. For
        # CP-SAT-placed boards there is no trace (solver is silent on
        # rejected alternatives); for compact-fallback boards we keep the
        # greedy trace.
        result["decision_trace"] = _merge_board_decision_traces(boards_result)
        # PR3 commit 6 — same schema-stability reasoning as the adaptive
        # branch above. The CP-SAT solver is baseline-agnostic today, so
        # this path emits an all-zero metric.
        result["perturbation_metric"] = _sum_board_perturbation_metrics(boards_result)
        return result

    # Load-balanced: greedy build + redistribution
    if strategy == "load_balanced":
        boards = DeliveryBoard.objects.filter(scenario_id=scenario_id).order_by("display_order")
        greedy = {board.label: auto_place_board(board.id, strategy="compact") for board in boards}
        from core.services.timetable_load_balanced import rebalance_scenario

        rebalance_scenario(scenario_id, max_seconds_per_board=_cap(5.0))
        # Re-query actual DB state after rebalancing
        return _with_greedy_availability_reports(_build_scenario_result(scenario_id), greedy)

    # Hybrid: greedy build + simulated annealing improvement
    if strategy == "hybrid":
        # Phase 1: greedy (compact) — build feasible solution
        boards = DeliveryBoard.objects.filter(scenario_id=scenario_id).order_by("display_order")
        greedy = {board.label: auto_place_board(board.id, strategy="compact") for board in boards}

        # Phase 2: simulated annealing improvement
        from core.services.timetable_local_search import optimize_scenario

        sa_result = optimize_scenario(scenario_id, max_seconds_per_board=_cap(5.0))

        # Re-query actual DB state after SA optimization
        result = _with_greedy_availability_reports(_build_scenario_result(scenario_id), greedy)
        result["optimization"] = sa_result
        return result

    boards = DeliveryBoard.objects.filter(scenario_id=scenario_id).order_by("display_order")
    results = {}
    total_placed = 0
    total_skipped = 0
    for board in boards:
        r = auto_place_board(
            board.id,
            strategy=strategy,
            baseline_placements=baseline_placements,
        )
        results[board.label] = r
        total_placed += r["placed"]
        total_skipped += r["skipped"]
    # PR6 commit 7 — scenario-level stage_telemetry = sum of board-level.
    # Aggregation rule per DoR §3: stage_ms and stage_iterations sum
    # board-wise; no averaging. auto_place_board only touches greedy and
    # rooming_repair, but the fold is key-agnostic so later stages (when
    # called through this path) aggregate the same way.
    _scenario_tel = empty_stage_telemetry()
    for _board_result in results.values():
        _bt = _board_result.get("stage_telemetry")
        if isinstance(_bt, dict):
            _scenario_tel = merge_stage_telemetry(_scenario_tel, _bt)
    return {
        "boards": results,
        "total_placed": total_placed,
        "total_skipped": total_skipped,
        "decision_trace": _merge_board_decision_traces(results),
        # PR3 commit 6 — scenario-level perturbation metric. Each board's
        # ``auto_place_board`` scopes its baseline to its own course set
        # before counting, so summing the four counters across boards is
        # loss-free (no double-counting of ``removed``).
        "perturbation_metric": _sum_board_perturbation_metrics(results),
        "stage_telemetry": _scenario_tel,
    }
