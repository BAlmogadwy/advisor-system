"""One teacher per section: who is charged for each section's meetings.

A ``CourseInstructor`` link says who MAY teach a course (owner ruling
2026-10-19: any section of it, for the programmes whose own plan names that
course identity — ``section_instructor_resolver``). Without this module the
engine charged EVERY linked teacher with EVERY section of the course at once.
That invented clashes, over-cap days, working days and idle for people who
teach none of it: in lab scenario 667 53-61% of the reported instructor idle
belonged to nobody, and one lecturer was charged 15 sessions a week, which no
layout can fit into four days. Here each section is charged to exactly one
eligible teacher, or to nobody — "teacher to be decided" (TBD). An unassigned
section is normal (scheduler D5); it is reported as missing coverage, never
silently counted as a better week.

Everything here is behind ``TIMETABLE_ONE_TEACHER_PER_SECTION``
(``timetable_flags.is_one_teacher_active``). With it off no caller reaches this
module and nothing reads ``section_instructors``.

**Rules.** Hard, inside the assignment itself: no teacher clash (half-open
overlap of distinct physical meetings, sibling sections included) and the daily
cap, each only while the board enforces it; at most ``weekly_ceiling()``
sessions a week, and no more credit hours than the teacher's own weekly limit
(``Instructor.max_weekly_hours``; blank: none), every section counted; and D10 — a course running more than 3 sections gives one
teacher at most 2 of them, fewer for a meeting-policy course; a teacher whose
course link carries a number (``CourseInstructor.max_sections``) holds at most
that many instead, at any section count (the policy cap still applies). A section not
placed yet is charged only to a teacher who keeps one of its placer options
free of clash and of the daily cap, so the required-section retry can still
place it: on lab scenario 667 the days-first optimum otherwise gave instructor
298 all three AI124 sections, and DS331 S1, which only 298 teaches, had none
of its 190 options left. The greedy placer keeps the rule while it places
(``PlacerGuard``). Soft: the day-off target of 12 sessions a week, then
campus working days, then campus idle, then keeping the current teacher, then
the lowest id. A section nobody can take is TBD with the reason that stopped
each teacher.

**Teaching-time rules** (``TIMETABLE_INSTRUCTOR_AVAILABILITY``, through
``timetable_instructor_availability``). With them on, ``_collect`` writes each
ruled teacher's rules into the slots once (``Slot.blocked_teachers``: the placed
section's meetings break that teacher's rule; ``Slot.teacher_options``: that
teacher's legal weekly options), so every consumer — the ledger, the exact
solve, the closure, the placer guard — stays a pure function of the slots and a
teacher is never newly picked for a section at a time he may not teach (TBD
reason ``availability``). A charged teacher whose placed section already breaks
his rule is KEPT while he has a legal week for the course (the kept rule: the
repair pass moves the meeting); a stored engine row whose teacher has no legal
week at all is released on an engine read only (display reads and a manual
create never drop a stored row). Online sections are exempt. Off, or with no
rule for a teacher of the scenario, the slots carry nothing new and every
result is byte-identical.

**Fixed inputs.** A primary ``SectionInstructor`` row in the scenario whose
``source`` is not ``"engine"`` is a pin (department or registrar decision); the
engine never writes or deletes it. A section this scenario does not own, or
shares with another scenario's board, is teacher-frozen
(``board_ownership.teacher_frozen_section_ids``): its teacher is read from its
owner's row, else its meeting name, and counts as fixed load. A time lock does
NOT fix the teacher.

**A timetable that keeps its teachers** (``TimetableScenario.teachers_kept_at``,
``timetable_kept_teachers``) is published, or its term is over or running. Its own rows
say who teaches, whatever the links, the limits and the weekly hours say now: every one
is a pin, the engine's picks too (``source="kept"``), and nobody is chosen for a section
without one. Such a section is still to be decided when its course had somebody to
choose from (``TimetableScenario.teachers_kept_courses``); else it has no links.

**Storage.** The engine's picks are primary rows with ``source="engine"``, one
per assigned section. TBD is never stored (``instructor`` is a non-null FK):
the read path re-derives it. Every map the engine persists is closure-complete
on its layout, so reading it back on the same layout returns that map exactly,
TBDs included; and every rule the read path applies to stored rows ignores the
layout, so a manual edit never changes or drops a stored row.

**One map per run.** ``pinned_assignment`` holds one map for a whole run, so a
consumer that reads it from the database sees the very object the others were
handed; ``assignment_scope`` memoises the layout-independent reads for one
request.

**Two sections of one course at the same time** (``TIMETABLE_SAME_TIME_TEACHERS``,
through ``timetable_section_holders``). With it on, the map also says which two
sections of a course may meet (``holders_of``): a pin puts that answer in force for
the run, ``board_holders_scope`` for a page read. No pick of this module may make
two sections meet that were allowed to until then: the exact solve counts such
pairs first of all (L0), the closure leaves a section to be decided (reason
``same_time``) rather than cause one, and a re-pick that still does gives way to the
map in force. Off, nothing here is read or added and every result is byte-identical.
"""

from __future__ import annotations

import logging
import time
from collections import Counter, defaultdict
from collections.abc import Container, Iterable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from itertools import combinations
from typing import Any

from django.conf import settings
from django.db import transaction

from core.services import real_sections
from core.services.instructor_availability import EMPTY_AVAILABILITY
from core.services.natural_order import natural_key
from core.services.section_names import Placed, kept_section_names, names_to_place
from core.services.timetable_course_policy import CourseMeetingPolicy
from core.services.timetable_flags import is_same_time_teachers_active
from core.services.timetable_instructor_availability import (
    OnlineExemption,
    availability_for,
    availability_scope,
    clear_released,
    meetings_blocked,
    online_exemption,
    record_release,
    released_sections,
    reset_released,
    rule_ids,
    rules_enabled,
    section_online_exempt,
)
from core.services.timetable_section_holders import (
    NOT_KNOWN,
    SectionFacts,
    SectionHolders,
    build_holders,
    forbidden_pairs,
    holders_in_force,
    holders_scope,
    is_large,
    meetings_clash,
)
from core.services.timetable_work_budget import WALL_CEILING, record_search_stop

logger = logging.getLogger(__name__)

#: D10 (``scheduler.instructors``): sections of one course a teacher may hold
#: once the course runs more than ``D10_APPLIES_ABOVE``. Pinned equal by a test;
#: ``core`` must not import ``scheduler`` at module level.
D10_MAX_SECTIONS = 2
D10_APPLIES_ABOVE = 3
#: Owner ruling: the weekly ceiling (H8: 3 sessions a day x 5 days).
WEEKLY_SESSION_CEILING = 15
#: The day-off target (3 a day x 4 days). SOFT only: an objective stage.
SOFT_WEEKLY_SESSIONS = 12

SOURCE_ENGINE = "engine"
SOURCE_DEPARTMENT = "department"
SOURCE_REGISTRAR = "registrar"
#: A frozen section's teacher carried into a scenario copy as a pin.
SOURCE_COPIED_FROZEN = "copied_frozen"
#: The engine's pick in a timetable that keeps its teachers
#: (``timetable_kept_teachers``): a pin that nobody typed.
SOURCE_KEPT = "kept"
ROLE_PRIMARY = "primary"

STATUS_ENGINE = "engine"
STATUS_PINNED = "pinned"
STATUS_FROZEN = "frozen"
STATUS_FROZEN_UNKNOWN = "frozen_unknown"
STATUS_TBD = "tbd"
STATUS_NO_LINKS = "no_links"
#: An English section whose board copies do not share one complete weekly
#: pattern, read for display (``incomplete="collect"``): its meetings are not
#: known, so its teacher is not shown ("—" with ``REASON_INCOMPLETE_PATTERN``).
#: Its stored teacher, if any, stays as it is and counts as fixed load; the map
#: leaves the section out (as a frozen section with no known teacher), so the
#: clash checks read its meeting name.
STATUS_UNKNOWN = "unknown"
REASON_INCOMPLETE_PATTERN = "incomplete_english_pattern"
CHARGED = frozenset({STATUS_ENGINE, STATUS_PINNED, STATUS_FROZEN})

#: TBD reasons, in the order a teacher's first blocker is looked for.
TBD_REASONS = ("d10", "weekly_ceiling", "clash", "daily_cap", "bound")
#: Every eligible teacher's teaching-time rules forbid the section's time (or,
#: not placed yet, every option). Not in ``TBD_REASONS``: ``coverage_of`` adds
#: its count only while the rules bind some slot, so no payload gains a key
#: with them off.
AVAILABILITY_REASON = "availability"
#: Somebody could take the section, but then two others of its course would stand
#: at one time with one supposed teacher. Only with the same-time rule on, and like
#: ``AVAILABILITY_REASON`` counted only where it occurs.
SAME_TIME_REASON = "same_time"
#: The timetable keeps its teachers, and the section had none when it began to.
#: Counted only where it occurs.
KEPT_REASON = "kept"
_LAYOUT_REASONS = frozenset({"clash", "daily_cap", "bound", AVAILABILITY_REASON, SAME_TIME_REASON})
_STAGES = ("L1", "L2", "L3", "L4", "L5", "L6", "L7")


def daily_cap() -> int:
    """The board's own daily session cap (``TIMETABLE_INSTRUCTOR_DAILY_CAP``)."""
    from core.services.timetable_pr4_instructor import get_instructor_daily_cap

    return get_instructor_daily_cap()


def weekly_ceiling() -> int:
    """15 sessions, or fewer when the daily cap cannot fill 15 in five days."""
    return min(WEEKLY_SESSION_CEILING, 5 * daily_cap())


def soft_weekly() -> int:
    """The day-off target: 12 sessions, or what four capped days can hold."""
    return min(SOFT_WEEKLY_SESSIONS, 4 * daily_cap())


def most_sections(
    sections: int, policy: CourseMeetingPolicy | None, own: Iterable[tuple[int, int]]
) -> tuple[int | None, tuple[tuple[int, int], ...]]:
    """How many of a course's ``sections`` one teacher may hold: anybody (None: all of them),
    and the teachers with a number of their ``own``, ``(teacher, most)``.

    Such a number stands in the place of D10, at any count of sections and also above 2. A
    course with fixed weeks (``policy``) has no more times than weeks, so nobody holds more.
    """
    anybody = D10_MAX_SECTIONS if sections > D10_APPLIES_ABOVE else None
    if policy is None:
        return anybody, tuple(own)
    weeks = len(policy.patterns)
    return min(anybody or weeks, weeks), tuple((teacher, min(most, weeks)) for teacher, most in own)


def weekly_sessions(
    course_code: str, course_key: str, credit_hours: int | None, meeting_pattern: str
) -> tuple[int, CourseMeetingPolicy | None]:
    """The classes a week of one section, and the course's fixed weeks if it has any."""
    from core.services.timetable_autoplace import get_meeting_pattern
    from core.services.timetable_course_policy import get_course_meeting_policy

    policy = get_course_meeting_policy(course_code, course_key)
    pattern = (
        policy.durations
        if policy
        else get_meeting_pattern(credit_hours or 3, meeting_pattern=meeting_pattern)
    )
    return len(pattern), policy


def _clash_on() -> bool:
    from core.services.timetable_pr4_instructor import is_instructor_clash_enabled

    return is_instructor_clash_enabled()


def _cap_on() -> bool:
    from core.services.timetable_pr4_instructor import is_instructor_daily_cap_enabled

    return is_instructor_daily_cap_enabled()


def _day_off_max_days() -> int | None:
    """The exact solve's L3 under the day-off policy: most working days a
    teacher keeps a day off with (R1), else None (the soft weekly target)."""
    from core.services.timetable_optimisation_policy import (
        MAX_WORKING_DAYS,
        is_day_off_policy_active,
    )

    return MAX_WORKING_DAYS if is_day_off_policy_active() else None


def _norm(value: object) -> str:
    return str(value or "").strip().upper()


# ── Data model ───────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Slot:
    """One section the assignment decides, or a fixed one it must respect.

    ``course_key`` is the planner identity as boards key it (``course_key or
    course_code``). ``meetings`` are the distinct physical meetings on the
    current layout as ``(day, start_min, end_min)``; empty when not placed.
    ``nominal_sessions`` is layout-free (the budget's meeting pattern) and is
    what the weekly ceiling counts. ``eligible`` is sorted, with teachers who
    hold a co/lab row on this section removed. ``course_sections`` is the D10
    count N_c and ``course_cap`` the resulting per-teacher limit (None: none).
    ``teacher_caps`` are the explicit limits ``(teacher, most sections)`` of
    the teachers whose course link carries a number
    (``CourseInstructor.max_sections``), already held to the meeting-policy cap:
    such a teacher's limit REPLACES the D10 one, at any section count (empty:
    no teacher of this course has a number, the common case). Every reader asks
    :meth:`cap_for`, never ``course_cap`` alone.
    ``hours`` are the section's credit hours (:meth:`_Static.credits`) and
    ``teacher_hours`` the weekly limits ``(teacher, most credit hours)`` of its
    eligible teachers who have one; read through :meth:`hours_limit`.
    ``source`` says where a fixed or stored teacher comes from: a pin's row
    source, ``owner`` (the owner scenario's row) or ``meeting`` (the meeting
    name) for a frozen section, ``engine`` for a stored engine row.
    ``options`` (a section not placed yet) are the placer's own weekly options
    for it, each as distinct ``(day, start_min, end_min)`` meetings: its
    teacher must keep one of them free (``_Ledger.free_option``).

    Teaching-time rules (empty unless they bind this slot):
    ``blocked_teachers`` are the candidate teachers whose rules the placed
    section's meetings break; ``teacher_options`` holds, per ruled teacher
    whose legal weekly options differ from ``options``, those legal options —
    ``(teacher, ())`` when the teacher has no legal week for the course at all
    (on a placed slot only that case is stored).

    The same-time rule (empty with it off): ``named`` are the people in the meeting
    rows of a section the map charges to nobody (no linked teacher, or shared from a
    timetable that does not say): an instructor's id, or a typed name nobody
    carries; ``helpers`` the other people busy with it: those of its co-teaching
    and lab rows, and the further names in the classes of a shared section;
    ``twice`` says that two sections of the timetable have this course and label, so
    what is known of one may not be true of the other.
    """

    course_key: str
    label: str
    rank: int
    n_c: int
    term_section_id: int | None
    owner_scenario_id: int | None
    placed: bool
    campus: bool
    meetings: tuple[tuple[int, int, int], ...]
    nominal_sessions: int
    eligible: tuple[int, ...]
    fixed: int | None = None
    fixed_kind: str | None = None
    current: int | None = None
    course_sections: int = 0
    course_cap: int | None = None
    teacher_caps: tuple[tuple[int, int], ...] = ()
    stored: int | None = None
    frozen_name: str = ""
    display_code: str = ""
    source: str = ""
    options: tuple[tuple[tuple[int, int, int], ...], ...] = ()
    teacher_options: tuple[tuple[int, tuple[tuple[tuple[int, int, int], ...], ...]], ...] = ()
    blocked_teachers: tuple[int, ...] = ()
    named: tuple[int | str, ...] = ()
    helpers: tuple[int | str, ...] = ()
    twice: bool = False
    hours: int = 0
    teacher_hours: tuple[tuple[int, int], ...] = ()
    #: In a timetable that keeps its teachers, where nobody is ``eligible``: this
    #: section has none, and its course had somebody to choose from.
    still_open: bool = False

    def hours_limit(self, teacher: int) -> int | None:
        """The most credit hours a week ``teacher`` may hold (None: no limit)."""
        return next((most for t, most in self.teacher_hours if t == teacher), None)

    def cap_for(self, teacher: int) -> int | None:
        """The most sections of this course ``teacher`` may hold (None: no
        limit): his explicit limit when he has one, else the course default
        (D10 above 3 sections, the meeting-policy cap)."""
        for t, cap in self.teacher_caps:
            if t == teacher:
                return cap
        return self.course_cap

    def options_for(self, teacher: int) -> tuple:
        """The options of this section (not placed yet) ``teacher`` may teach."""
        return next((o for t, o in self.teacher_options if t == teacher), self.options)

    def has_legal_week(self, teacher: int) -> bool:
        """``teacher``'s rules leave some weekly option of this course."""
        return all(t != teacher or o for t, o in self.teacher_options)

    @property
    def key(self) -> str:
        """The V2 ``section_id`` (``build_section_states_for_scenario``)."""
        return f"{self.course_key}_{self.label}"

    @property
    def pr4_key(self) -> str:
        """The placer's ``"course|label"`` key."""
        return f"{self.course_key}|{self.label}"

    @property
    def row_key(self) -> tuple[str, str]:
        return (_norm(self.course_key), _norm(self.label))

    @property
    def is_choice(self) -> bool:
        return self.fixed_kind is None and bool(self.eligible)


@dataclass(frozen=True)
class TeacherAssignment:
    """A complete one-teacher map over a slot universe, with its report."""

    teacher: dict[str, int | None]
    status: dict[str, str]
    tbd_reason: dict[str, str]
    kept: frozenset[str]
    universe: frozenset[int]
    report: dict[str, Any] = field(default_factory=dict)
    slots: tuple[Slot, ...] = ()
    #: The English sections a display read left out (``IncompletePolicyPattern``
    #: errors, ``load_assignment(incomplete="collect")``); their slots are
    #: ``STATUS_UNKNOWN``. Always empty for an engine read, which raises instead.
    incomplete: tuple = ()
    #: Its ``SectionHolders`` once asked for (``holders_of``): one map always gives
    #: one answer. Not carried over by ``replace``: another map, other holders.
    _holders: list[SectionHolders] = field(
        default_factory=list, init=False, repr=False, compare=False
    )

    def v2_map(self) -> dict[str, frozenset[int]]:
        """``{section_id: frozenset({teacher})}`` for every charged section."""
        return {
            key: frozenset({teacher})
            for key, teacher in self.teacher.items()
            if teacher is not None and self.status.get(key) in CHARGED
        }

    def pr4_map(self) -> dict[str, set[int]]:
        """The placer's map: a TBD section is PRESENT with an empty set, which
        charges nobody and suppresses the free-text fallback. No-links and
        unknown frozen sections are absent, so the free-text path applies."""
        out: dict[str, set[int]] = {}
        for slot in self.slots:
            status = self.status.get(slot.key)
            teacher = self.teacher.get(slot.key)
            if status in CHARGED and teacher is not None:
                out[slot.pr4_key] = {teacher}
            elif status == STATUS_TBD:
                out[slot.pr4_key] = set()
        return out

    def slot(self, key: str) -> Slot | None:
        return next((s for s in self.slots if s.key == key), None)


# ── Run pinning and the per-request memo ─────────────────────────────────

_PINNED: ContextVar[dict[int, TeacherAssignment] | None] = ContextVar(
    "one_teacher_pinned", default=None
)
_SCOPES: ContextVar[dict[int, dict[str, Any]] | None] = ContextVar(
    "one_teacher_scopes", default=None
)


@contextmanager
def pinned_assignment(scenario_id: int, assignment: TeacherAssignment) -> Iterator[None]:
    """Inside, ``load_assignment(scenario_id)`` returns ``assignment`` verbatim.

    A run pins its map so every consumer — handed the map or reading it from the
    database — charges the same teachers; nothing is re-derived mid-run (a
    repair unplacing a meeting cannot change who teaches what). A nested pin
    replaces the outer one for its scenario until it exits.

    With the same-time rule on, who holds each section (``holders_of``) is in force
    inside too.
    """
    holders = holders_of(scenario_id, assignment)
    pins = dict(_PINNED.get() or {})
    pins[scenario_id] = assignment
    token = _PINNED.set(pins)
    try:
        if holders is None:
            yield
        else:
            with holders_scope(holders):
                _follow_releases(scenario_id)
                yield
    finally:
        _PINNED.reset(token)


def current_pin(scenario_id: int) -> TeacherAssignment | None:
    return (_PINNED.get() or {}).get(scenario_id)


# ── Who holds each section (the same-time rule) ──────────────────────────


def section_facts(assignment: TeacherAssignment) -> list[SectionFacts]:
    """What the same-time rule needs to know about each section of ``assignment``.

    A course with a meeting policy (English) is left out: its sections may meet as
    it is, and nobody asks. A section shared from a timetable that does not say who
    teaches it has somebody, not known. So have two sections with one course and
    label: the map keeps one teacher for the two."""
    from core.services.timetable_course_policy import get_course_meeting_policy

    out: list[SectionFacts] = []
    policy: dict[str, bool] = {}
    for slot in assignment.slots:
        status = assignment.status.get(slot.key)
        if status is None:
            continue
        if slot.course_key not in policy:
            policy[slot.course_key] = bool(
                get_course_meeting_policy(slot.display_code, slot.course_key)
            )
        if policy[slot.course_key]:
            continue
        teacher = assignment.teacher.get(slot.key)
        people: tuple[int | str, ...] = ()
        if slot.twice:
            pass
        elif status in CHARGED and teacher is not None:
            people = (teacher,)
        elif status in (STATUS_NO_LINKS, STATUS_FROZEN_UNKNOWN):
            people = slot.named
        out.append(
            SectionFacts(
                key=slot.key,
                course_key=slot.course_key,
                rank=slot.rank,
                course_sections=max(slot.course_sections, slot.n_c),
                people=frozenset(people),
                helpers=frozenset(slot.helpers),
                unknown=slot.twice
                or (not people and status in (STATUS_FROZEN_UNKNOWN, STATUS_UNKNOWN)),
                typed=bool(people) and status != STATUS_ENGINE and slot.source != SOURCE_KEPT,
                meetings=slot.meetings,
            )
        )
    return out


def _facts_by_course(assignment: TeacherAssignment) -> dict[str, list[SectionFacts]]:
    out: dict[str, list[SectionFacts]] = defaultdict(list)
    for fact in section_facts(assignment):
        out[fact.course_key].append(fact)
    return out


def _forbidden_same_times(facts: list[SectionFacts]) -> int:
    """How many pairs of sections of one course stand at one time although they may
    not, by the names and the week in ``facts``."""
    return len(forbidden_pairs(facts, build_holders(facts)))


def _class_times(scenario_id: int) -> tuple[tuple[int, int], ...]:
    """The class times of the timetable's grids ``(start, end)``, lectures and labs,
    without the evening windows of online classes."""
    from core.models import TimetableScenario
    from core.services.timetable_autoplace import (
        DEFAULT_LAB_SLOTS,
        DEFAULT_SLOTS,
        placeable_slots,
    )

    grids: tuple[Any, Any] = (
        TimetableScenario.objects.filter(pk=scenario_id)
        .values_list("slot_config", "lab_slot_config")
        .first()
    ) or (None, None)
    defaults: tuple[Any, Any] = (DEFAULT_SLOTS, DEFAULT_LAB_SLOTS)
    rows = [
        row
        for own, default in zip(grids, defaults, strict=True)
        for row in placeable_slots(own or default)
    ]
    return tuple(sorted({(_minutes(row["start"]), _minutes(row["end"])) for row in rows}))


def holders_of(scenario_id: int, assignment: TeacherAssignment) -> SectionHolders | None:
    """Who holds each section under ``assignment``, on the layout it was read on: the
    answer to "may these two sections of one course meet?". None with the same-time
    rule off. Worked out once per map."""
    if not is_same_time_teachers_active():
        return None
    if not assignment._holders:
        assignment._holders.append(
            build_holders(
                section_facts(assignment),
                windows=_class_times(scenario_id),
                scenario_id=scenario_id,
            )
        )
    return assignment._holders[0]


@contextmanager
def map_holders_scope(scenario_id: int, assignment: TeacherAssignment) -> Iterator[None]:
    """Inside, the same-course rule knows who holds each section under ``assignment``:
    for a board judged under a map that is not pinned any more. The old rule with the
    same-time rule off."""
    with holders_scope(holders_of(scenario_id, assignment)):
        yield


@contextmanager
def board_holders_scope(scenario_id: int) -> Iterator[None]:
    """Inside, the same-course rule knows who holds each section of ``scenario_id``:
    for a page, a report or a pass outside a run's pin. A run's own answer stays in
    force; otherwise it is read from the week as it stands now. A pass-through with
    the same-time rule off."""
    if not is_same_time_teachers_active():
        yield
        return
    held = holders_in_force()
    if held is not None and held.scenario_id == scenario_id and current_pin(scenario_id):
        yield
        return
    with (
        assignment_scope(scenario_id),
        holders_scope(holders_of(scenario_id, load_assignment(scenario_id, incomplete="collect"))),
    ):
        yield


@dataclass(frozen=True)
class SameTimeAnswer:
    """What the same-course rule says once one section stands at other times
    (:meth:`CourseWeek.once`), or now that it does (:meth:`CourseWeek.since`)."""

    key: str
    known: frozenset[str]
    #: Why the section may not stand beside each other section it then meets.
    mine: dict[str, str]
    #: The pairs that could stand together before the change and no longer may, and
    #: why: the supposed teachers are worked out from the week, so moving one section
    #: can leave two others, or itself and another, with one of them. The section
    #: itself always comes second.
    broken: tuple[tuple[str, str, str], ...] = ()

    def refuses(self, other: str) -> bool:
        """Whether the section may not stand at the time of ``other`` (V2 id), a
        section of its course: its own other class, one the rule does not know, or
        one of the same person."""
        return other == self.key or other not in self.known or other in self.mine

    def why(self, other: str) -> str:
        return self.mine.get(other, NOT_KNOWN)


class CourseWeek:
    """One course's sections as they stand, with who teaches each, for a page that
    asks what the same-course rule says once some of them stand at other times: the
    answer the board itself gives after the change."""

    def __init__(self, scenario_id: int, course_key: str) -> None:
        self.scenario_id = scenario_id
        self.course_key = course_key
        self.facts = [
            fact
            for fact in section_facts(load_assignment(scenario_id, incomplete="collect"))
            if fact.course_key == course_key
        ]
        self.windows = _class_times(scenario_id)
        #: ``{(V2 id, V2 id): why}``: the sections at one time now that may not be.
        self.wrong = self._wrong(self.facts)

    def _wrong(self, facts: list[SectionFacts]) -> dict[tuple[str, str], str]:
        holders = build_holders(facts, windows=self.windows)
        return {pair: holders.why_not(*pair) for pair in forbidden_pairs(facts, holders)}

    def _moved(self, weeks: Mapping[str, Iterable[tuple[int, int, int]]]) -> list[SectionFacts]:
        """The sections, each of ``weeks`` (label -> its meetings ``(day index, start
        minute, end minute)``: all of them, on every board) there. One the timetable
        does not have yet joins them."""
        placed = {
            f"{self.course_key}_{label}": tuple(sorted(set(meetings)))
            for label, meetings in weeks.items()
        }
        facts = [replace(f, meetings=placed.pop(f.key, f.meetings)) for f in self.facts]
        for key, meetings in placed.items():
            count = len(facts) + 1
            facts.append(
                SectionFacts(
                    key=key,
                    course_key=self.course_key,
                    rank=count,
                    course_sections=count,
                    meetings=meetings,
                )
            )
        return facts

    def wrong_once(
        self, weeks: Mapping[str, Iterable[tuple[int, int, int]]]
    ) -> dict[tuple[str, str], str]:
        """:attr:`wrong` once each section of ``weeks`` stands there (:meth:`_moved`)."""
        return self._wrong(self._moved(weeks))

    def once(self, label: str, meetings: Iterable[tuple[int, int, int]]) -> SameTimeAnswer:
        """The rule's answer once section ``label`` stands at ``meetings`` ``(day
        index, start minute, end minute)``: all its meetings, on every board."""
        facts = self._moved({label: meetings})
        return self._answer(label, facts, self._wrong(facts), self.wrong)

    def since(self, before: CourseWeek, label: str) -> SameTimeAnswer:
        """The rule's answer for section ``label`` where it stands, after a change to
        it made since ``before`` was read."""
        return self._answer(label, self.facts, self.wrong, before.wrong)

    def unjudged(self, label: str) -> SameTimeAnswer:
        """An answer that lets section ``label`` stand beside every other one: for the
        check of one class by a caller that judges the sections together itself."""
        return self._answer(label, self.facts, {}, {})

    def _answer(
        self,
        label: str,
        facts: list[SectionFacts],
        wrong: Mapping[tuple[str, str], str],
        before: Mapping[tuple[str, str], str],
    ) -> SameTimeAnswer:
        key = f"{self.course_key}_{label}"
        return SameTimeAnswer(
            key=key,
            known=frozenset(fact.key for fact in facts),
            mine={(a if b == key else b): why for (a, b), why in wrong.items() if key in (a, b)},
            broken=tuple(
                (b, a, why) if a == key else (a, b, why)
                for (a, b), why in sorted(wrong.items())
                if (a, b) not in before
            ),
        )


def course_week(scenario_id: int, course_key: str) -> CourseWeek | None:
    """:class:`CourseWeek` of one course, or None: the old rule (no two sections of
    the course ever meet), with the same-time rule off."""
    return CourseWeek(scenario_id, course_key) if is_same_time_teachers_active() else None


def who_has_each_section(scenario_id: int) -> list[list] | None:
    """Who has each section as the same-time rule sees it, in plain values: for a saved
    answer that must not outlive it. None with the rule off."""
    if not is_same_time_teachers_active():
        return None
    return [
        [
            fact.key,
            fact.course_sections,
            sorted(map(str, fact.people)),
            sorted(map(str, fact.helpers)),
            fact.unknown,
            fact.typed,
        ]
        for fact in section_facts(load_assignment(scenario_id, incomplete="collect"))
    ]


def teachers_still_to_find(scenario_id: int) -> dict[str, int]:
    """``{course key: how many}``: the people a course's sections without a teacher
    need, at the times they have, beyond one for each two of them. Empty with the
    same-time rule off."""
    if not is_same_time_teachers_active():
        return {}
    holders = holders_of(scenario_id, load_assignment(scenario_id, incomplete="collect"))
    return dict(holders.extra) if holders is not None else {}


# ── Sections a run released from their engine teacher (fix plan D-B) ─────


def release_in_run(scenario_id: int, section_id: str, instructor_ids) -> None:
    """The placer could give ``section_id`` (V2 id) no option its ENGINE teachers
    ``instructor_ids`` may teach that passes the clash, cap and same-course
    filters, so it RELEASES them for the rest of the run: the section is charged
    to nobody (TBD, reason ``availability``) and placed from its ordinary
    options. Every later read of the run sees it: the pinned map it was released
    under (:func:`load_assignment`), the unpinned engine reads (the stored row is
    ignored, ``_validated_rows``) and every re-pick's kept rule
    (:func:`propose_layout_assignment`, :func:`close_on_layout`), until a map
    closure-complete on the real layout is stored (``_persist``) and chooses the
    section's teacher there: another eligible teacher with a legal free option,
    else TBD. Kept on the run's teaching-time rule scope.

    With the same-time rule on, nobody is known to hold it from here on, so it is
    placed at the time of no other section of its course."""
    record_release(scenario_id, section_id, instructor_ids, current_pin(scenario_id))
    _follow_releases(scenario_id)


def _follow_releases(scenario_id: int) -> None:
    """The holders in force see the sections the run has released under its pin."""
    holders = holders_in_force()
    if holders is None or holders.scenario_id != scenario_id:
        return
    pin = current_pin(scenario_id)
    holders.released.clear()
    holders.released.update(
        key for key, (_ids, under) in released_sections(scenario_id).items() if under is pin
    )


def restore_releases(scenario_id: int, released: Mapping[str, tuple[tuple[int, ...], Any]]) -> None:
    """The run releases exactly ``released`` (a ``released_sections`` read) again,
    after an attempt was undone."""
    reset_released(scenario_id, released)
    _follow_releases(scenario_id)


def released_view(assignment: TeacherAssignment, released: Mapping[str, Iterable[int]]):
    """``assignment`` with each section of ``released`` (V2 id -> released
    teachers) still charged to one of them as an ENGINE pick shown released: no
    teacher, TBD, reason ``availability``. ``assignment`` itself when none is."""
    keys = {
        key
        for key, ids in released.items()
        if assignment.status.get(key) == STATUS_ENGINE and assignment.teacher.get(key) in set(ids)
    }
    if not keys:
        return assignment
    return replace(
        assignment,
        teacher={**assignment.teacher, **dict.fromkeys(keys)},
        status={**assignment.status, **dict.fromkeys(keys, STATUS_TBD)},
        tbd_reason={**assignment.tbd_reason, **dict.fromkeys(keys, AVAILABILITY_REASON)},
    )


def _run_released(scenario_id: int) -> dict[str, tuple[int, ...]]:
    """The run's released sections and the teachers each was released from."""
    return {key: ids for key, (ids, _pin) in released_sections(scenario_id).items()}


def _without_released(seed: Mapping[str, int], released: Mapping[str, tuple[int, ...]]):
    """``seed`` (key -> teacher) without the pairs the run released."""
    return {key: teacher for key, teacher in seed.items() if teacher not in released.get(key, ())}


def _gate_released(assignment: TeacherAssignment, released: Iterable[str]) -> TeacherAssignment:
    """The re-pick of a section released for a teaching-time rule passes the same
    instructor-week gate as any other re-pick (B2-4, review finding ADV-4).

    Each ``released`` section the closure gave to a NEW teacher is taken back, in
    key order, when that teacher's week would break the gate (a teacher keeps at
    least one day off; a spare day may be spent: ``week_move_breaks_gate``): it
    stays to be decided, reason ``availability``, and the run is not rolled back
    for it. Sections that are not released are left as they are; ``assignment``
    itself when nothing changes."""
    from core.services.timetable_optimisation_policy import saved_week_scope, week_move_breaks_gate

    picked = [
        key
        for key in sorted(set(released))
        if assignment.status.get(key) == STATUS_ENGINE and assignment.teacher.get(key) is not None
    ]
    if not picked:
        return assignment
    teacher, status, reason = (
        dict(assignment.teacher),
        dict(assignment.status),
        dict(assignment.tbd_reason),
    )
    for key in picked:  # start from the week WITHOUT the re-picks
        teacher[key], status[key], reason[key] = None, STATUS_TBD, AVAILABILITY_REASON
    current = schedule_of(replace(assignment, teacher=teacher, status=status))
    for key in picked:
        teacher[key], status[key] = assignment.teacher[key], STATUS_ENGINE
        reason.pop(key, None)
        trial = schedule_of(replace(assignment, teacher=teacher, status=status))
        # Outside a run's saved-week scope: that scope is the repair's. A release
        # normally happens in the required-section pre-step, before the run's
        # baseline is measured, so the re-pick is part of the baseline the final
        # gate compares with and a spare day may be spent on it. The one release
        # after the baseline (the optimiser's closing reinstatement of a section a
        # stage unplaced) is judged like any other re-pick, by the C7 week gate
        # and the final day and idle rows: a run it would worsen is blocked.
        with saved_week_scope(False):
            breaks = week_move_breaks_gate(current, (), trial, ())
        if breaks:
            teacher[key], status[key], reason[key] = None, STATUS_TBD, AVAILABILITY_REASON
        else:
            current = trial
    if all(status[key] == STATUS_ENGINE for key in picked):
        return assignment
    return replace(assignment, teacher=teacher, status=status, tbd_reason=reason)


@contextmanager
def assignment_scope(scenario_id: int) -> Iterator[None]:
    """Memoise one request's layout-independent reads for ``scenario_id``.

    Slots' eligibility, budgets, instructors and the ``section_instructors``
    rows are read once. Each ``load_assignment`` inside still re-reads the
    placements and re-runs the in-memory closure when they changed, so a write
    earlier in the same request (a drag, a manual create) is seen. The
    teaching-time rules are read once in it too (``availability_scope``).
    """
    with availability_scope(scenario_id):
        scopes = _SCOPES.get()
        if scopes is not None and (scenario_id in scopes or _EVERY_SCENARIO in scopes):
            yield
            return
        new = dict(scopes or {})
        new[scenario_id] = {}
        token = _SCOPES.set(new)
        try:
            yield
        finally:
            _SCOPES.reset(token)


_EVERY_SCENARIO = 0  # never a primary key


@contextmanager
def request_scope() -> Iterator[None]:
    """``assignment_scope`` for every scenario one request touches — for a view
    that learns its scenario only after reading its arguments (a drag, a
    create, the board detail): one read of the stored rows per request (and of
    the teaching-time rules, per scenario)."""
    with availability_scope(None):
        scopes = _SCOPES.get()
        if scopes is not None and _EVERY_SCENARIO in scopes:
            yield
            return
        new = dict(scopes or {})
        new[_EVERY_SCENARIO] = {}
        token = _SCOPES.set(new)
        try:
            yield
        finally:
            _SCOPES.reset(token)


def _scope_cache(scenario_id: int) -> dict[str, Any] | None:
    scopes = _SCOPES.get()
    if not scopes:
        return None
    cache = scopes.get(scenario_id)
    if cache is None and _EVERY_SCENARIO in scopes:
        cache = scopes[scenario_id] = {}
    return cache


def invalidate_scope(scenario_id: int) -> None:
    cache = _scope_cache(scenario_id)
    if cache is not None:
        cache.clear()


# ── Inputs ───────────────────────────────────────────────────────────────


def assignment_programmes(scenario) -> tuple[list[str], str]:
    """The programmes whose links staff ``scenario``, and where they came from.

    ``scenario.programs`` when set. Several live scenarios (615/616/617/620)
    have it empty; then the boards' programmes, in board order — the set the
    solver fallback and ``apply_primary_instructor`` already use.
    """
    programs = [p for p in (getattr(scenario, "programs", None) or []) if p]
    if programs:
        return list(dict.fromkeys(programs)), "scenario"
    from core.models import DeliveryBoard
    from core.services.timetable_online import programmes_for_board

    out: list[str] = []
    for board in DeliveryBoard.objects.filter(scenario_id=scenario.pk).order_by(
        "display_order", "pk"
    ):
        for program in programmes_for_board(board):
            if program not in out:
                out.append(program)
    return out, "boards"


@dataclass
class _Static:
    """Reads that do not depend on the layout (memoised per request)."""

    scenario_id: int
    gender: str
    status: str
    programmes: list[str]
    programmes_source: str
    budgets: dict[str, Any]
    resolve: Any
    active: set[int]
    names: dict[int, str]
    by_normalised: dict[str, int]
    # The teachers with a weekly limit of their own, in credit hours.
    weekly_hours: dict[int, int] = field(default_factory=dict)
    # Of a timetable that keeps its teachers: the courses that had somebody to
    # choose from. None: its teachers follow the Instructors screen.
    kept_courses: frozenset[str] | None = None
    plan_credits: dict[str, int] | None = None
    # The same for every instructor, active or not (an active one first): who a name
    # in a class IS, never whom to choose.
    anybody: dict[str, int] = field(default_factory=dict)
    grids: tuple[list, list, list] = ([], [], [])
    limit: Any = None
    resolved: dict[tuple[str, str], tuple[int, ...]] = field(default_factory=dict)
    resolved_limits: dict[tuple[str, str], tuple[tuple[int, int], ...]] = field(
        default_factory=dict
    )
    placer_options: dict[str, tuple] = field(default_factory=dict)
    # The daytime option dicts per course (the generator's own output), and, with
    # teaching-time rules, one ruled teacher's legal options per (course,
    # teacher) for the availability object they were computed with.
    daytime_options: dict[str, list] = field(default_factory=dict)
    teacher_placer_options: dict[tuple[str, int], tuple] = field(default_factory=dict)
    # Whether such a teacher has any legal option at all, where only that is asked.
    teacher_has_option: dict[tuple[str, int], bool] = field(default_factory=dict)
    teacher_av: Any = None
    daytime_option_cells: dict[str, tuple] = field(default_factory=dict)
    # Whether a course is online on each board of its term (the one online
    # exemption's static half, ``timetable_instructor_availability``).
    online: OnlineExemption | None = None

    def eligible(self, course_key: str, display_code: str) -> tuple[int, ...]:
        cache_key = (course_key, display_code)
        if cache_key not in self.resolved:
            self.resolved[cache_key] = tuple(sorted(self.resolve(course_key, display_code)))
        return self.resolved[cache_key]

    def explicit_limits(self, course_key: str, display_code: str) -> tuple[tuple[int, int], ...]:
        """``((teacher, limit), ...)`` sorted: the teachers of the course whose
        link carries a number (empty without any)."""
        if self.limit is None:
            return ()
        cache_key = (course_key, display_code)
        if cache_key not in self.resolved_limits:
            self.resolved_limits[cache_key] = tuple(
                sorted(self.limit(course_key, display_code).items())
            )
        return self.resolved_limits[cache_key]

    def credits(self, course_key: str, budget: Any) -> int:
        """One section's credit hours, wherever and whether it is placed: the
        timetable's own number for the course, else the study plans' (3 when neither
        has one, as everywhere in the planner). The plans are read only where a
        teacher has a weekly limit, the one thing that asks."""
        if budget is not None:
            return budget.credit_hours or 3
        if not self.weekly_hours:
            return 3
        if self.plan_credits is None:
            self.plan_credits = _credits_by_course()
        key = _norm(course_key)
        by_code = self.plan_credits.get(key.split("::")[0], 3)
        return self.plan_credits.get(key, by_code)

    def options(self, course_key: str, budget) -> tuple:
        """The weekly options ``auto_place_board`` tries for a missing section
        of ``course_key`` — the same generator, display code, credit hours and
        the scenario's own grids — as distinct ``(day, start, end)`` meetings.

        With ``TIMETABLE_ONLINE_EVENING_WINDOWS`` on, a course online on every
        board of its term gets the online-window options the placer gives it; a
        course online on some of those boards only gets both sets (the guard
        only ranks options, so the superset never hides a real one)."""
        if course_key not in self.placer_options:
            slot_config, lab_slot_config, blocked = self.grids
            online_everywhere, window_options = self._online_window_options(
                budget, slot_config, lab_slot_config, blocked
            )
            daytime = [] if online_everywhere else self._daytime(course_key, budget)
            self.placer_options[course_key] = _option_cells([*daytime, *window_options])
        return self.placer_options[course_key]

    def _daytime(self, course_key: str, budget) -> list:
        """The generator's daytime options for the course (option dicts)."""
        if course_key not in self.daytime_options:
            from core.services.timetable_autoplace import (
                DEFAULT_LAB_SLOTS,
                DEFAULT_SLOTS,
                generate_course_meeting_options,
            )

            slot_config, lab_slot_config, blocked = self.grids
            self.daytime_options[course_key] = generate_course_meeting_options(
                budget.course_code,
                budget.credit_hours or 3,
                slot_config or DEFAULT_SLOTS,
                lab_slot_config or DEFAULT_LAB_SLOTS,
                blocked or [],
                course_key=course_key,
                meeting_pattern=budget.meeting_pattern,
            )
        return self.daytime_options[course_key]

    def teacher_options(self, course_key: str, budget, teacher: int, availability) -> tuple:
        """EVERY daytime week of the course ``teacher``'s teaching-time rules
        leave (fix plan D-C: the complete legal set,
        ``timetable_autoplace.availability_complete_options``, the same arguments
        as :meth:`options`), so the placer guard and the exact solve never miss a
        legal week the greedy may take. ``()``: no legal week.

        Only a section not placed yet that the rules bind asks (a placed one asks
        :meth:`has_teacher_option`; both in ``_with_availability``). The evening
        online-window options are every teacher's only for a section online on
        every board it sits on and would be placed on (fix plan D-A), and such a
        section never asks; a bound section meets on campus somewhere, so its
        teacher's legality is judged on the daytime options alone (a teacher who
        may teach only the evening windows has no legal week, foundation:F1)."""
        self._rules_read(availability)
        cache_key = (course_key, teacher)
        if cache_key not in self.teacher_placer_options:
            from core.services.timetable_autoplace import (
                DEFAULT_LAB_SLOTS,
                DEFAULT_SLOTS,
                availability_complete_options,
            )

            slot_config, lab_slot_config, blocked = self.grids
            daytime = availability_complete_options(
                availability,
                (teacher,),
                budget.course_code,
                budget.credit_hours or 3,
                slot_config or DEFAULT_SLOTS,
                lab_slot_config or DEFAULT_LAB_SLOTS,
                blocked or [],
                course_key=course_key,
                meeting_pattern=budget.meeting_pattern,
                course_options=self._daytime(course_key, budget),
            )
            self.teacher_placer_options[cache_key] = _option_cells(daytime)
        return self.teacher_placer_options[cache_key]

    def has_teacher_option(self, course_key: str, budget, teacher: int, availability) -> bool:
        """``bool(self.teacher_options(...))`` without listing the weeks: the search
        stops at the first legal one (``availability_has_option``).

        All a PLACED section asks (``_with_availability``). Listing every week for
        it cost about a second on each display read of a scenario whose teachers
        have rules (a board opens with several such reads)."""
        self._rules_read(availability)
        cache_key = (course_key, teacher)
        if cache_key in self.teacher_placer_options:
            return bool(self.teacher_placer_options[cache_key])
        if cache_key not in self.teacher_has_option:
            from core.services.timetable_autoplace import (
                DEFAULT_LAB_SLOTS,
                DEFAULT_SLOTS,
                availability_has_option,
            )

            slot_config, lab_slot_config, blocked = self.grids
            self.teacher_has_option[cache_key] = availability_has_option(
                availability,
                (teacher,),
                budget.course_code,
                budget.credit_hours or 3,
                slot_config or DEFAULT_SLOTS,
                lab_slot_config or DEFAULT_LAB_SLOTS,
                blocked or [],
                course_key=course_key,
                meeting_pattern=budget.meeting_pattern,
            )
        return self.teacher_has_option[cache_key]

    def _rules_read(self, availability) -> None:
        """The per-teacher answers belong to one availability object: forget them
        when another one is asked with."""
        if availability is not self.teacher_av:
            self.teacher_av = availability
            self.teacher_placer_options = {}
            self.teacher_has_option = {}

    def daytime_cells(self, course_key: str, budget) -> tuple:
        """Every daytime week of the course as :func:`_option_cells`, complete
        like :meth:`teacher_options` (what a teacher no rule restricts may take:
        its baseline, so a teacher whose rules close no cell of the course's
        grids gets no entry)."""
        if course_key not in self.daytime_option_cells:
            from core.services.timetable_autoplace import (
                DEFAULT_LAB_SLOTS,
                DEFAULT_SLOTS,
                availability_complete_options,
            )

            slot_config, lab_slot_config, blocked = self.grids
            self.daytime_option_cells[course_key] = _option_cells(
                availability_complete_options(
                    EMPTY_AVAILABILITY,
                    (),
                    budget.course_code,
                    budget.credit_hours or 3,
                    slot_config or DEFAULT_SLOTS,
                    lab_slot_config or DEFAULT_LAB_SLOTS,
                    blocked or [],
                    course_key=course_key,
                    meeting_pattern=budget.meeting_pattern,
                    course_options=self._daytime(course_key, budget),
                )
            )
        return self.daytime_option_cells[course_key]

    def online_everywhere(self, budget) -> bool:
        """The budget's course is online on every board of its term (the boards
        :meth:`_online_window_options` judges), whatever the windows flag says:
        the one online exemption's view of a section not placed yet
        (``OnlineExemption.course_online_everywhere``)."""
        return bool(
            self._exemption().course_online_everywhere(budget.course_key or budget.course_code)
        )

    def _exemption(self) -> OnlineExemption:
        """This read's :class:`OnlineExemption`, built on its own budgets (no
        query until a course is asked, the very reads the windows always made)."""
        if self.online is None:
            self.online = OnlineExemption(self.scenario_id, budgets=self.budgets)
        return self.online

    def _online_window_options(
        self, budget, slot_config: list, lab_slot_config: list, blocked: list
    ) -> tuple[bool, list[list[dict]]]:
        """``(online on every board of its term, window options)`` for the
        budget's course; ``(False, [])`` when it is online on none of them, with
        the flag off, or without a drawable window.

        A budget whose term has no board (FE2 at term 10, say) is placed by the
        greedy's cross-term step (1b) on a board of another term and judged
        online there, so every board of the scenario is asked for it."""
        from core.services.timetable_autoplace import get_meeting_pattern
        from core.services.timetable_online_windows import (
            active_online_windows,
            online_window_meeting_options,
        )
        from core.services.timetable_validation import blocked_slot_keys

        windows = active_online_windows(slot_config, lab_slot_config)
        if not windows:
            return False, []
        online = self._board_online_flags(budget)
        if not any(online):
            return False, []
        return (
            all(online),
            online_window_meeting_options(
                len(
                    get_meeting_pattern(
                        budget.credit_hours or 3, meeting_pattern=budget.meeting_pattern
                    )
                ),
                windows,
                blocked_slot_keys(blocked),
            ),
        )

    def _board_online_flags(self, budget) -> list[bool]:
        """Whether the budget's course is online on each board of its term (the
        flag-on golden pins the term rule for courses not online there)."""
        return self._exemption().board_flags(budget.course_code, budget.programme_term)


def _option_cells(options) -> tuple:
    """Placer options as sorted distinct ``(day, start_min, end_min)`` meetings."""
    from core.services.timetable_autoplace import WEEKDAYS

    found: set[tuple[tuple[int, int, int], ...]] = set()
    for option in options:
        cells = set()
        for meeting in option:
            day = str(meeting.get("day", "")).upper()
            if day not in WEEKDAYS:
                break
            cells.add((WEEKDAYS.index(day), _minutes(meeting["start"]), _minutes(meeting["end"])))
        else:
            if cells:
                found.add(tuple(sorted(cells)))
    return tuple(sorted(found))


def _minutes(value: object) -> int:
    hours, minutes = str(value)[:5].split(":")
    return int(hours) * 60 + int(minutes)


def _credits_by_course() -> dict[str, int]:
    """``{course key: credit hours}`` of the study plans and the electives they are
    mapped to, and the same by the bare code, which is all a registrar's section
    has; the larger number where two differ."""
    from core.models import ElectiveCourse, ProgrammeRequirement
    from core.services.course_identity import planner_course_key

    out: dict[str, int] = {}
    for model in (ElectiveCourse, ProgrammeRequirement):
        for code, name, credits in model.objects.filter(credit_hours__gt=0).values_list(
            "course_code", "course_name", "credit_hours"
        ):
            for key in {_norm(planner_course_key(code, name)), _norm(planner_course_key(code))}:
                out[key] = max(credits or 0, out.get(key, 0))
    return out


def _nobody(_course_key: object, _display_code: object) -> set[int]:
    return set()


def _as_kept(rows: Iterable[tuple], scenario_id: int) -> list[tuple]:
    """The rows as a timetable that keeps its teachers reads them: its own engine rows,
    which an undo or a run may bring back, are kept ones too."""
    return [
        (*row[:6], SOURCE_KEPT, *row[7:])
        if row[1] == scenario_id and row[6] == SOURCE_ENGINE
        else row
        for row in rows
    ]


def _load_static(scenario_id: int) -> _Static | None:
    from core.models import Instructor, ScenarioSectionBudget, TimetableScenario
    from core.services.timetable_pr4_instructor import section_resolvers

    scenario = TimetableScenario.objects.filter(pk=scenario_id).first()
    if scenario is None:
        return None
    programmes, source = assignment_programmes(scenario)
    gender = scenario.gender or ""
    budgets = {
        (b.course_key or b.course_code): b
        for b in ScenarioSectionBudget.objects.filter(scenario_id=scenario_id).order_by("pk")
    }
    active: set[int] = set()
    names: dict[int, str] = {}
    by_normalised: dict[str, int] = {}
    anybody: dict[str, int] = {}
    weekly_hours: dict[int, int] = {}
    for pk, full_name, normalised, is_active, most_hours in Instructor.objects.values_list(
        "id", "full_name", "normalised_name", "is_active", "max_weekly_hours"
    ):
        names[pk] = full_name
        if most_hours is not None and most_hours > 0:  # 0 is shown as "no limit"
            weekly_hours[pk] = most_hours
        anybody.setdefault(normalised, pk)
        if is_active:
            active.add(pk)
            by_normalised[normalised] = pk
    kept_courses = None
    if scenario.teachers_kept_at is None:
        resolve, limit = section_resolvers(programmes, gender)
    else:
        # Its own rows say who teaches: nobody is chosen, so nobody is eligible and no
        # limit counts. Sections of another timetable stay their owner's.
        resolve, limit, weekly_hours = _nobody, None, {}
        kept_courses = frozenset(scenario.teachers_kept_courses or ())
    return _Static(
        scenario_id=scenario_id,
        gender=gender,
        status=scenario.status or "",
        programmes=programmes,
        programmes_source=source,
        budgets=budgets,
        resolve=resolve,
        limit=limit,
        active=active,
        names=names,
        by_normalised=by_normalised,
        weekly_hours=weekly_hours,
        kept_courses=kept_courses,
        anybody={**anybody, **by_normalised},
        grids=(
            list(scenario.slot_config or []),
            list(scenario.lab_slot_config or []),
            list(scenario.blocked_slots or []),
        ),
    )


def _static(scenario_id: int) -> _Static | None:
    cache = _scope_cache(scenario_id)
    if cache is None:
        return _load_static(scenario_id)
    if "static" not in cache:
        cache["static"] = _load_static(scenario_id)
    return cache["static"]


def _section_instructor_rows(scenario_id: int, owners: frozenset, real: frozenset):
    """One read of every row the assignment needs: this scenario's own, plus
    the owner scopes of its teacher-frozen sections. ``real`` holds (year, term,
    course) for the ones the registrar runs: a label has another teacher in
    another term."""
    from django.db.models import Q

    from core.models import SectionInstructor

    cache = _scope_cache(scenario_id)
    cache_key = ("rows", owners, real)
    if cache is not None and cache_key in cache:
        return cache[cache_key]
    query = Q(scenario_id=scenario_id)
    if owners:
        query |= Q(scenario_id__in=sorted(owners))
    for year, term in sorted({key[:2] for key in real}):
        courses = sorted(key[2] for key in real if key[:2] == (year, term))
        teachers = real_sections.teachers_of_term(year, term).filter(course_key__in=courses)
        query |= Q(pk__in=teachers.values("pk"))
    rows = list(
        SectionInstructor.objects.filter(query)
        .order_by("pk")
        .values_list(
            "pk",
            "scenario_id",
            "course_key",
            "section",
            "instructor_id",
            "role",
            "source",
            "academic_year",
            "term",
        )
    )
    if cache is not None:
        cache[cache_key] = rows
    return rows


def _still_to_place(
    static: _Static,
    layout: set[tuple[str, str]],
    terms: Mapping[int, int | None],
    on_boards: list[tuple[int, bool, tuple]],
    own_rows: list[tuple],
) -> list[tuple[str, str]]:
    """The planned sections still to be placed, as ``(course key, name)``.

    ``names_to_place``, the placers' own question, for each board of the course's
    term: so the list holds every section a board places next, and no other. A
    course whose term has no board is asked about for the timetable as a whole.

    ``layout`` holds the ``(course key, name)`` of the sections that stand,
    ``terms`` each board's term, ``on_boards`` the ``(board, locked, section
    row)`` stored on them. A section only the layout has counts on every board.
    """
    boards: dict[int | None, list[int | None]] = defaultdict(list)
    for board_id, term in terms.items():
        boards[term].append(board_id)
    placed: dict[str, list[Placed]] = defaultdict(list)
    only_layout = set(layout)
    for board_id, locked, row in on_boards:
        course_key, name = row[2] or row[3], row[5]
        if (course_key, name) in layout:
            only_layout.discard((course_key, name))
            is_own = row[1] == static.scenario_id
            placed[course_key].append(Placed(board_id, row[0], is_own, locked, name))
    for course_key, name in only_layout:
        placed[course_key].append(Placed(None, name, True, True, name))
    own: dict[str, set[str]] = defaultdict(set)
    for row in own_rows:
        own[row[2] or row[3]].add(row[5])

    return [
        (course_key, name)
        for course_key, budget in static.budgets.items()
        for board in boards.get(budget.programme_term) or [None]
        for name in names_to_place(
            int(budget.planned_sections or 0),
            board,
            placed[course_key],
            kept=kept_section_names(static.scenario_id, course_key),
            own=own[course_key],
        )
    ]


def _collect(
    scenario_id: int,
    *,
    sections=None,
    placed_filter: set[int] | None = None,
    incomplete: str = "raise",
) -> tuple[list[Slot], dict[str, Any]]:
    """Slots plus the collection report (see :func:`collect_slots`).

    ``incomplete`` is ``build_section_states_for_scenario``'s, used when
    ``sections`` is not given: ``"collect"`` (a display read) gives each English
    section without one complete weekly pattern a ``STATUS_UNKNOWN`` slot and
    lists its error in ``info["incomplete"]``; ``"raise"`` raises.
    """
    from core.models import DeliveryBoard, TermSection, TermSectionMeeting
    from core.services.board_ownership import teacher_frozen_section_ids
    from core.services.course_identity import course_display_code
    from core.services.timetable_course_policy import get_course_meeting_policy
    from core.services.timetable_pr4_instructor import normalise_instructor

    info: dict[str, Any] = {
        "programmes_source": "",
        "pins_orphaned": [],
        "non_primary_conflicts": [],
        "key_collisions": [],
        "frozen_unknown": [],
        "stale_row_keys": [],
        "engine_rows": {},
        "incomplete": [],
    }
    static = _static(scenario_id)
    if static is None or not static.gender:
        return [], info
    info["programmes_source"] = static.programmes_source

    if sections is None:
        from core.services.timetable_optimizer_v2 import build_section_states_for_scenario

        # Slots read identity, meetings and delivery only, never a seat cap.
        sections = build_section_states_for_scenario(
            scenario_id, incomplete=incomplete, collected=info["incomplete"], seat_caps=False
        )
    unknown_ids = {exc.term_section_id for exc in info["incomplete"]}

    # Physical sections behind the keys: this scenario's own first, then any
    # section placed on its boards (another scenario's, or a global one). An
    # empty board gives one row, without a section.
    terms: dict[int, int | None] = {}
    on_boards: list[tuple[int, bool, tuple]] = []
    for board_id, nominal_term, is_locked, *section_row in (
        DeliveryBoard.objects.filter(scenario_id=scenario_id)
        .values_list(
            "pk",
            "nominal_term",
            "placements__is_locked",
            "placements__term_section_id",
            "placements__term_section__scenario_id",
            "placements__term_section__course_key",
            "placements__term_section__course_code",
            "placements__term_section__course_number",
            "placements__term_section__section",
            "placements__term_section__academic_year",
            "placements__term_section__term",
        )
        .distinct()
    ):
        terms[board_id] = nominal_term
        if section_row[0] is not None:
            on_boards.append((board_id, is_locked, tuple(section_row)))
    own_rows = list(
        TermSection.objects.filter(scenario_id=scenario_id).values_list(
            "id",
            "scenario_id",
            "course_key",
            "course_code",
            "course_number",
            "section",
            "academic_year",
            "term",
        )
    )
    ts_by_key: dict[tuple[str, str], tuple] = {}
    for row in own_rows:
        ts_by_key[((row[2] or row[3]), row[5])] = row
    for row in dict.fromkeys(row for _board_id, _locked, row in on_boards):
        key = ((row[2] or row[3]), row[5])
        existing = ts_by_key.get(key)
        if existing is not None and existing[0] != row[0]:
            # A foreign section sharing a local identity: the local slot wins.
            info["key_collisions"].append(f"{key[0]}_{key[1]}")
            continue
        ts_by_key[key] = row
    frozen_ids = teacher_frozen_section_ids(scenario_id)

    states_by_id = {state.section_id: state for state in sections}
    universe: dict[str, tuple[str, str]] = {}
    ts_section_ids = {f"{ck}_{label}": (ck, label) for (ck, label) in ts_by_key}
    for section_id, state in states_by_id.items():
        pair = ts_section_ids.get(section_id)
        if pair is None:
            prefix = f"{state.course_code}_"
            label = section_id[len(prefix) :] if section_id.startswith(prefix) else section_id
            pair = (state.course_code, label)
        universe[section_id] = pair
    # A display read left these placed English sections out of the states:
    # they still get a slot (STATUS_UNKNOWN below), budgeted or not.
    for (ck, label), row in ts_by_key.items():
        if row[0] in unknown_ids:
            universe.setdefault(f"{ck}_{label}", (ck, label))
    # The planned sections still to be placed: a teacher is kept free for each.
    layout = set(universe.values())
    for course_key, label in _still_to_place(static, layout, terms, on_boards, own_rows):
        universe.setdefault(f"{course_key}_{label}", (course_key, label))

    ts_ids = [row[0] for key, row in ts_by_key.items() if f"{key[0]}_{key[1]}" in universe]
    meeting_names: dict[int, list[str]] = defaultdict(list)
    for ts_id, name in (
        TermSectionMeeting.objects.filter(term_section_id__in=ts_ids)
        .order_by("pk")
        .values_list("term_section_id", "instructor")
    ):
        if name and name.strip():
            meeting_names[ts_id].append(name)

    frozen_rows = [ts_by_key[pair] for pair in universe.values() if pair in ts_by_key]
    frozen_rows = [row for row in frozen_rows if row[0] in frozen_ids]
    owners = frozenset(row[1] for row in frozen_rows if row[1] is not None)
    real = frozenset((*row[6:], _norm(row[2] or row[3])) for row in frozen_rows if row[1] is None)
    rows = _section_instructor_rows(scenario_id, owners, real)
    if static.kept_courses is not None:
        rows = _as_kept(rows, scenario_id)
    info["rows"] = [row[:7] for row in rows if row[1] == scenario_id]

    own_primary: dict[tuple[str, str], tuple[int, str]] = {}
    non_primary: dict[tuple[str, str], set[int]] = defaultdict(set)
    owner_primary: dict[tuple[object, ...], int] = {}
    owner_helpers: dict[tuple[object, ...], set[int]] = defaultdict(set)
    for _pk, row_scenario, course_key, label, instructor_id, role, source, *term in rows:
        row_key = (_norm(course_key), _norm(label))
        if row_scenario == scenario_id:
            if role == ROLE_PRIMARY:
                own_primary[row_key] = (instructor_id, source or "")
            else:
                non_primary[row_key].add(instructor_id)
        if role == ROLE_PRIMARY:
            owner_primary[(row_scenario, *term, *row_key)] = instructor_id
        else:
            owner_helpers[(row_scenario, *term, *row_key)].add(instructor_id)

    same_time = is_same_time_teachers_active()
    collided = set(info["key_collisions"]) if same_time else set()

    def named_people(ts_id: int | None) -> tuple[int | str, ...]:
        """The people in a section's meeting rows, in their order. A rebuild deletes
        the rows of a section that is neither locked nor shared, and the names with
        them, so there such a section has none."""
        survives = placed_filter is None or ts_id in placed_filter or ts_id in frozen_ids
        if ts_id is None or not survives:
            return ()
        found = [normalise_instructor(name) for name in meeting_names.get(ts_id, ())]
        return tuple(dict.fromkeys(static.anybody.get(name, name) for name in found if name))

    def busy_with(
        ts: tuple | None, row_key: tuple[str, str], fixed: int | None, origin: str
    ) -> tuple[int | str, ...]:
        """The people busy with a section beside its teacher ``fixed``. A section of
        another timetable, or the registrar's, has its co-teachers and lab people in
        its own timetable's rows; one whose teacher is read from its classes
        (``origin``) may have a further name there."""
        people: set[int | str] = set(non_primary.get(row_key, ()))
        if ts is not None and ts[0] in frozen_ids:
            people |= owner_helpers.get((ts[1], *ts[6:], *row_key), set())
            if origin == "meeting" and fixed is not None:
                people |= {*named_people(ts[0])} - {fixed}
        return tuple(sorted(people, key=str))

    def name_teacher(ts_id: int | None) -> int | None:
        for name in meeting_names.get(ts_id, ()) if ts_id is not None else ():
            normalised = normalise_instructor(name)
            if normalised and normalised in static.by_normalised:
                return static.by_normalised[normalised]
        return None

    by_course: dict[str, list[str]] = defaultdict(list)
    for key, (course_key, _label) in universe.items():
        by_course[course_key].append(key)
    for course_key in by_course:
        by_course[course_key].sort(key=lambda k: natural_key(universe[k][1]))

    slots: list[Slot] = []
    seen_row_keys: set[tuple[str, str]] = set()
    reserve = _clash_on() or _cap_on()
    for course_key, keys in sorted(by_course.items()):
        budget = static.budgets.get(course_key)
        policy = None
        nominal_budget = None
        if budget is not None:
            nominal_budget, policy = weekly_sessions(
                budget.course_code, course_key, budget.credit_hours, budget.meeting_pattern
            )
        n_course = int(budget.planned_sections or 0) if budget is not None else len(keys)
        for rank, key in enumerate(keys, start=1):
            _ck, label = universe[key]
            ts = ts_by_key.get((course_key, label))
            ts_id = ts[0] if ts else None
            if ts is not None:
                display = course_display_code(ts[2], ts[3], ts[4])
            elif budget is not None:
                display = budget.course_code
            else:
                display = course_display_code(course_key, course_key, "")
            if budget is None and policy is None and ts is not None:
                policy = get_course_meeting_policy(ts[3], ts[2], ts[4])
            state = states_by_id.get(key)
            placed = state is not None and (placed_filter is None or ts_id in placed_filter)
            meetings: tuple[tuple[int, int, int], ...] = ()
            campus = True
            if placed:
                meetings = tuple(sorted({(m.day, m.start_min, m.end_min) for m in state.meetings}))
                campus = not (state.delivery_is_online or state.is_online)
            nominal = nominal_budget if nominal_budget is not None else max(1, len(meetings))
            # A missing section keeps its placer options, so its teacher keeps
            # one free (only while the board enforces clash or the daily cap).
            options = ()
            if not placed and reserve and budget is not None:
                options = static.options(course_key, budget)
            cap_c, teacher_caps = most_sections(
                n_course, policy, static.explicit_limits(course_key, display)
            )
            if static.kept_courses is not None:
                cap_c = None
            row_key = (_norm(course_key), _norm(label))
            seen_row_keys.add(row_key)
            eligible = static.eligible(course_key, display)
            blocked = non_primary.get(row_key, set())
            for teacher in eligible:
                if teacher in blocked:
                    info["non_primary_conflicts"].append({"section": key, "instructor_id": teacher})
            eligible = tuple(t for t in eligible if t not in blocked)
            fixed = None
            fixed_kind = None
            stored = None
            frozen_name = ""
            origin = ""
            if ts_id is not None and ts_id in frozen_ids:
                fixed = owner_primary.get((ts[1], *ts[6:], *row_key))
                origin = "owner"
                if fixed is None:
                    fixed, origin = name_teacher(ts_id), "meeting"
                if fixed is None:
                    fixed_kind = STATUS_FROZEN_UNKNOWN
                    frozen_name = next(iter(meeting_names.get(ts_id, ())), "")
                    origin = "meeting" if frozen_name else ""
                    info["frozen_unknown"].append(
                        {"course_key": course_key, "label": label, "name": frozen_name}
                    )
                else:
                    fixed_kind = STATUS_FROZEN
            elif row_key in own_primary:
                teacher, source = own_primary[row_key]
                origin = source or "pin"
                if source != SOURCE_ENGINE:
                    fixed, fixed_kind = teacher, "pin"
                else:
                    stored = teacher
                    info["engine_rows"][key] = teacher
            current = None
            if fixed_kind is None:
                if stored is not None and stored in eligible and stored in static.active:
                    current = stored
                else:
                    by_name = name_teacher(ts_id)
                    current = by_name if by_name in eligible else None
            if ts_id is not None and ts_id in unknown_ids:
                # Placed, but with no one complete weekly pattern, so its
                # meetings are not known: its teacher is not shown. The teacher
                # it holds (pin, frozen owner, or a valid stored engine row)
                # stays fixed load, so no other section takes that load; its
                # stored row is neither re-picked nor dropped (_validated_rows).
                held = fixed
                if held is None and stored is not None and stored in eligible:
                    held = stored if stored in static.active else None
                fixed, fixed_kind, current, options = held, STATUS_UNKNOWN, None, ()
            slots.append(
                Slot(
                    course_key=course_key,
                    label=label,
                    rank=rank,
                    n_c=len(keys),
                    term_section_id=ts_id,
                    owner_scenario_id=ts[1] if ts else scenario_id,
                    placed=placed,
                    campus=campus,
                    meetings=meetings,
                    nominal_sessions=nominal,
                    eligible=eligible,
                    fixed=fixed,
                    fixed_kind=fixed_kind,
                    current=current,
                    course_sections=n_course,
                    course_cap=cap_c,
                    teacher_caps=teacher_caps,
                    stored=stored,
                    frozen_name=frozen_name,
                    display_code=display,
                    source=origin,
                    options=options,
                    named=named_people(ts_id)
                    if same_time and (fixed_kind == STATUS_FROZEN_UNKNOWN or not eligible)
                    else (),
                    helpers=busy_with(ts, row_key, fixed, origin) if same_time else (),
                    twice=key in collided,
                    hours=static.credits(course_key, budget),
                    teacher_hours=tuple(
                        (t, static.weekly_hours[t]) for t in eligible if t in static.weekly_hours
                    ),
                    still_open=fixed_kind is None
                    and static.kept_courses is not None
                    and row_key[0] in static.kept_courses,
                )
            )
    for row_key, (_teacher, source) in sorted(own_primary.items()):
        if row_key in seen_row_keys:
            continue
        if source == SOURCE_ENGINE:
            info["stale_row_keys"].append(list(row_key))
        elif source != SOURCE_KEPT:
            info["pins_orphaned"].append({"course_key": row_key[0], "label": row_key[1]})
    if rules_enabled():
        universe = {t for s in slots for t in s.eligible} | {
            s.fixed for s in slots if s.fixed is not None
        }
        availability = availability_for(scenario_id, universe=universe)
        if availability:
            slots = _with_availability(static, slots, availability, scenario_id)
    return slots, info


def _with_availability(static: _Static, slots: list[Slot], availability, scenario_id: int):
    """The slots with the teaching-time rules of their candidate teachers
    written in (``Slot.blocked_teachers`` / ``Slot.teacher_options``). A slot
    no ruled candidate touches is returned as it is. Exempt: an unknown
    section, and a section online on every board it sits on and on every board
    it would be placed on (``section_online_exempt``, fix plan D-A: the placed
    copies from the scope's ``online_exemption``, the boards of the course's
    term from this read's own budgets). A bound section's teachers are judged
    on the DAYTIME options (``_Static.teacher_options``).
    A section not placed yet that a rule touches gets its placer options even
    when neither clash nor the daily cap would need them, so its teacher must
    keep a LEGAL one."""
    online_flags: dict[int, tuple[bool, ...]] | None = None
    out: list[Slot] = []
    for slot in slots:
        candidates = ()
        if slot.fixed_kind not in (STATUS_UNKNOWN, STATUS_FROZEN_UNKNOWN):
            candidates = rule_ids(availability, (*slot.eligible, slot.fixed))
        if not candidates:
            out.append(slot)
            continue
        budget = static.budgets.get(slot.course_key)
        if online_flags is None:
            online_flags = {
                ts_id: flags for ts_id, _key, flags in online_exemption(scenario_id).placed_rows()
            }
        placed_flags: tuple[bool, ...] = ()
        if slot.placed:
            # A section placed only in memory (``sections`` given) is judged by
            # the board its state reads.
            placed_flags = online_flags.get(slot.term_section_id) or (not slot.campus,)
        if section_online_exempt(
            placed_flags, static.online_everywhere(budget) if budget is not None else None
        ):
            out.append(slot)
            continue
        blocked: tuple[int, ...] = ()
        if slot.placed and slot.meetings:
            blocked = tuple(
                t for t in candidates if meetings_blocked(availability, (t,), slot.meetings)
            )
        per_teacher: list[tuple[int, tuple]] = []
        options = slot.options
        if budget is not None and slot.placed:
            # Only "no legal week at all" is written into a placed slot.
            per_teacher = [
                (teacher, ())
                for teacher in candidates
                if not static.has_teacher_option(slot.course_key, budget, teacher, availability)
            ]
        elif budget is not None:
            unrestricted = static.daytime_cells(slot.course_key, budget)
            for teacher in candidates:
                legal = static.teacher_options(slot.course_key, budget, teacher, availability)
                if legal != unrestricted:
                    per_teacher.append((teacher, legal))
            if per_teacher:
                options = static.options(slot.course_key, budget)
        if not blocked and not per_teacher:
            out.append(slot)
            continue
        out.append(
            replace(
                slot,
                options=options,
                teacher_options=tuple(per_teacher),
                blocked_teachers=blocked,
            )
        )
    return out


def collect_slots(scenario_id: int, *, sections=None, placed_filter=None) -> list[Slot]:
    """The slot universe of ``scenario_id`` on a layout.

    Every placed section (``build_section_states_for_scenario``, or the
    in-memory ``sections`` given), and the planned ones that are still to be
    placed, under the names the placer gives them (``section_names``).
    ``placed_filter`` (term-section ids) limits what counts as placed — a
    rebuild sees only the locked sections that survive its reset.
    """
    return _collect(scenario_id, sections=sections, placed_filter=placed_filter)[0]


# ── The ledger: one teacher's committed load, shared by every engine ─────


def _overlaps(a: Iterable[tuple[int, int, int]], b: Iterable[tuple[int, int, int]]) -> bool:
    b = list(b)
    return any(d1 == d2 and s1 < e2 and s2 < e1 for d1, s1, e1 in a for d2, s2, e2 in b)


def _merged_idle(intervals: Iterable[tuple[int, int]]) -> int:
    idle, end = 0, None
    for start, finish in sorted(intervals):
        if end is not None:
            idle += max(0, start - end)
        end = finish if end is None else max(end, finish)
    return idle


class _Ledger:
    """Committed load per teacher: sessions, credit hours, sections per course, meetings, and
    the sections not placed yet whose options each teacher must keep free."""

    def __init__(self) -> None:
        self.load: Counter = Counter()
        self.hours: Counter = Counter()
        self.per_course: Counter = Counter()
        self.cells: dict[int, list[tuple[int, int, int, str]]] = defaultdict(list)
        self.campus: dict[int, dict[int, list[tuple[int, int]]]] = defaultdict(
            lambda: defaultdict(list)
        )
        self.pending: dict[int, list[Slot]] = defaultdict(list)
        self.clash_on = _clash_on()
        self.cap_on = _cap_on()
        self.cap = daily_cap()
        self.ceiling = weekly_ceiling()
        self.soft = soft_weekly()

    def add(self, slot: Slot, teacher: int) -> None:
        """Charge ``slot`` to ``teacher``. A section not placed yet that has
        options is held as pending, so no later pick takes its last option."""
        self.load[teacher] += slot.nominal_sessions
        self.hours[teacher] += slot.hours
        self.per_course[(teacher, slot.course_key)] += 1
        if slot.placed:
            for day, start, end in slot.meetings:
                self.cells[teacher].append((day, start, end, slot.key))
                if slot.campus:
                    self.campus[teacher][day].append((start, end))
        elif slot.options:
            self.pending[teacher].append(slot)

    def free_option(
        self, slot: Slot, teacher: int, extra: Iterable[tuple[int, int, int]] = ()
    ) -> str | None:
        """None when ``teacher`` still has an option of ``slot`` (not placed yet)
        free of clash and of the daily cap — with ``extra`` meetings added —
        as the placer's two teacher filters test it; else the rule that took the
        last one: ``"clash"`` when no option is clash-free, ``"daily_cap"``;
        ``"availability"`` when the teacher's teaching-time rules leave none."""
        options = slot.options_for(teacher)
        if slot.options and not options:
            return AVAILABILITY_REASON
        if not (self.clash_on or self.cap_on):
            return None
        mine = [(d, s, e) for d, s, e, _key in self.cells.get(teacher, ())] + list(extra)
        per_day = Counter(d for d, _s, _e in mine)
        clash_free = False
        for option in options:
            if self.clash_on and _overlaps(option, mine):
                continue
            clash_free = True
            if self.cap_on and any(
                per_day[day] + count > self.cap
                for day, count in Counter(d for d, _s, _e in option).items()
            ):
                continue
            return None
        return "daily_cap" if clash_free else "clash"

    def boxes(self, slot: Slot, teacher: int) -> str | None:
        """Taking placed ``slot`` would leave one of ``teacher``'s pending
        sections without a free option. One already without (a kept section,
        or a stored row after a layout edit) stays as it is: nothing is moved
        to win it back."""
        for other in self.pending.get(teacher, ()):
            if self.free_option(other, teacher) is None:
                reason = self.free_option(other, teacher, extra=slot.meetings)
                if reason is not None:
                    return reason
        return None

    def days(self, teacher: int) -> int:
        return sum(1 for day in self.campus.get(teacher, {}).values() if day)

    def idle(self, teacher: int) -> int:
        return sum(_merged_idle(day) for day in self.campus.get(teacher, {}).values())

    def increments(self, slot: Slot, teacher: int) -> tuple[int, int]:
        """Campus days and idle minutes ``slot`` would add to ``teacher``."""
        if not (slot.placed and slot.campus and slot.meetings):
            return 0, 0
        days_now = self.campus.get(teacher, {})
        new_days = 0
        idle_added = 0
        for day in sorted({d for d, _s, _e in slot.meetings}):
            before = list(days_now.get(day, ()))
            if not before:
                new_days += 1
            after = before + [(s, e) for d, s, e in slot.meetings if d == day]
            idle_added += _merged_idle(after) - _merged_idle(before)
        return new_days, idle_added

    def at_cap(self, slot: Slot, teacher: int) -> bool:
        """``teacher`` already holds the most sections of this course he may
        (his explicit limit, else the course default)."""
        cap = slot.cap_for(teacher)
        return cap is not None and self.per_course[(teacher, slot.course_key)] >= cap

    def over_week(self, slot: Slot, teacher: int) -> bool:
        """``slot`` would take ``teacher`` over the weekly ceiling or over their
        own weekly limit of credit hours."""
        most = slot.hours_limit(teacher)
        return self.load[teacher] + slot.nominal_sessions > self.ceiling or (
            most is not None and self.hours[teacher] + slot.hours > most
        )

    def layout_free_blocker(self, slot: Slot, teacher: int) -> str | None:
        """D10 or a weekly limit: what stops ``teacher`` at any time."""
        if self.at_cap(slot, teacher):
            return "d10"
        if self.over_week(slot, teacher):
            return "weekly_ceiling"
        return None

    def blocker(self, slot: Slot, teacher: int, bounds=None) -> str | None:
        """The first rule that stops ``teacher`` taking ``slot`` (2.5 order)."""
        reason = self.layout_free_blocker(slot, teacher)
        if reason is not None:
            return reason
        if slot.placed and teacher in slot.blocked_teachers:
            return AVAILABILITY_REASON
        if slot.placed and slot.meetings:
            mine = [(d, s, e) for d, s, e, key in self.cells.get(teacher, ()) if key != slot.key]
            if self.clash_on and _overlaps(slot.meetings, mine):
                return "clash"
            if self.cap_on:
                per_day = Counter(d for d, _s, _e in mine)
                for day, count in Counter(d for d, _s, _e in slot.meetings).items():
                    if per_day[day] + count > self.cap:
                        return "daily_cap"
            reason = self.boxes(slot, teacher)
            if reason is not None:
                return reason
        elif not slot.placed and slot.options:
            reason = self.free_option(slot, teacher)
            if reason is not None:
                return reason
        if bounds is not None and not self.within_bounds(slot, teacher, bounds):
            return "bound"
        return None

    def within_bounds(self, slot: Slot, teacher: int, bounds) -> bool:
        limit_days, limit_idle, allowance = bounds.get(str(teacher), (0, 0, 0))
        new_days, idle_added = self.increments(slot, teacher)
        days_after = self.days(teacher) + new_days
        idle_after = self.idle(teacher) + idle_added
        return days_after <= limit_days and idle_after <= limit_idle + allowance * (
            limit_days - days_after
        )


def _fixed_ledger(slots: Iterable[Slot], kept: Mapping[str, int]) -> _Ledger:
    ledger = _Ledger()
    for slot in slots:
        if slot.fixed is not None:
            ledger.add(slot, slot.fixed)
        elif slot.key in kept:
            ledger.add(slot, kept[slot.key])
    return ledger


def _current_map(slots: Iterable[Slot], current) -> dict[str, int]:
    """Normalise ``current`` (an assignment, a key->teacher map or None)."""
    if current is None:
        return {s.key: s.current for s in slots if s.is_choice and s.current is not None}
    if isinstance(current, TeacherAssignment):
        raw = {k: t for k, t in current.teacher.items() if current.status.get(k) == STATUS_ENGINE}
    else:
        raw = dict(current)
    return {
        s.key: raw[s.key]
        for s in slots
        if s.is_choice and raw.get(s.key) is not None and raw[s.key] in s.eligible
    }


# ── Greedy: the fallback, the closure, the hint and the pre-build seed ───


def _greedy_fill(
    ledger: _Ledger,
    todo: Iterable[Slot],
    current: Mapping[str, int],
    bounds=None,
    last: Container[str] = (),
) -> dict[str, int | None]:
    picks: dict[str, int | None] = {}
    order = sorted(
        todo,
        key=lambda s: (
            s.key in last,
            len(s.eligible),
            not s.placed,
            s.course_key,
            s.rank,
            s.label,
        ),
    )
    for slot in order:
        best = None
        for teacher in slot.eligible:
            if ledger.blocker(slot, teacher, bounds) is not None:
                continue
            new_days, idle_added = ledger.increments(slot, teacher)
            rank = (
                ledger.load[teacher] + slot.nominal_sessions > ledger.soft,
                new_days,
                idle_added,
                teacher != current.get(slot.key),
                ledger.load[teacher],
                teacher,
            )
            if best is None or rank < best[0]:
                best = (rank, teacher)
        picks[slot.key] = None if best is None else best[1]
        if best is not None:
            ledger.add(slot, best[1])
    return picks


def greedy_assign(
    slots,
    *,
    current=None,
    bounds=None,
    seed: Mapping[str, int] | None = None,
    last: Container[str] = (),
) -> TeacherAssignment:
    """Most constrained section first; each to the eligible teacher that keeps
    the day-off target, adds the fewest campus days, then the least idle, then
    keeps the current teacher, then the lightest load, then the lowest id.

    Every hard rule is a filter, so the result is always hard-feasible. With
    ``seed`` (key -> teacher) those sections are fixed load and only the rest
    are filled: that is the closure. The sections ``last`` come after the others.
    """
    slots = list(slots)
    cur = _current_map(slots, current)
    seed = {
        k: t
        for k, t in (seed or {}).items()
        if t is not None and any(s.key == k and s.is_choice and t in s.eligible for s in slots)
    }
    ledger = _fixed_ledger(slots, seed)
    todo = [s for s in slots if s.is_choice and s.key not in seed]
    picks = dict(seed)
    picks.update(_greedy_fill(ledger, todo, cur, bounds, last))
    report = {"engine": "greedy", "bounded": bounds is not None}
    return _assemble(slots, picks, cur, bounds=bounds, kept=frozenset(), report=report)


def _closure(
    slots: list[Slot], seed: Mapping[str, int], *, released: Iterable[str] = (), bounds: Any = None
) -> tuple[TeacherAssignment, list[str]]:
    """Fill every choice section without a seed that some teacher can still take
    on this layout. Returns the map and the keys the closure filled.

    A section a teaching-time rule affects (an eligible teacher's rules block its
    placed meetings, or the run ``released`` it) is filled only by a teacher whose
    week passes the instructor-week gate (:func:`_gate_released`, B2-4): it stays
    to be decided otherwise. Every closure applies it, so a map that is closure-
    complete stays so. The same with the sections the same-time rule leaves to be
    decided (:func:`_keep_apart`): the rest is filled first, then they are asked
    again until none finds a teacher."""
    given, added = dict(seed), []
    last: set[str] = set()
    while True:
        filled = greedy_assign(slots, seed=given, bounds=bounds, last=last)
        filled, more = _gated_closure(slots, filled, given, released)
        added += more
        given.update({key: teacher for key in more if (teacher := filled.teacher[key]) is not None})
        left = {key for key, why in filled.tbd_reason.items() if why == SAME_TIME_REASON}
        if left <= last:
            return filled, added
        last |= left


def _gated_closure(
    slots: Iterable[Slot],
    filled: TeacherAssignment,
    seed: Mapping[str, int],
    released: Iterable[str] = (),
) -> tuple[TeacherAssignment, list[str]]:
    added = [
        key
        for key, teacher in filled.teacher.items()
        if teacher is not None and filled.status.get(key) == STATUS_ENGINE and key not in seed
    ]
    affected = {s.key for s in slots if s.blocked_teachers} | set(released)
    gated = (
        _gate_released(filled, [key for key in added if key in affected]) if affected else filled
    )
    if gated is not filled:
        filled = gated
        added = [key for key in added if filled.status.get(key) == STATUS_ENGINE]
    if added and is_same_time_teachers_active():
        filled, added = _keep_apart(filled, added)
    return filled, added


def _keep_apart(filled: TeacherAssignment, added: list[str]) -> tuple[TeacherAssignment, list[str]]:
    """The sections ``added`` to the map, without those whose teacher would make two
    sections of the course stand at one time that may not.

    A name on one section of a supposed pair leaves the other alone, and two left
    alone at one time are one supposed teacher's: the week was right and would show a
    clash because a teacher was found. Such a section stays to be decided (reason
    ``same_time``)."""
    new = set(added)
    refused: set[str] = set()
    for facts in _facts_by_course(filled).values():
        waiting = [f.key for f in sorted(facts, key=lambda f: (f.rank, f.key)) if f.key in new]
        if not waiting:
            continue

        def without(open_keys: set[str], facts: list[SectionFacts] = facts) -> int:
            return _forbidden_same_times(
                [replace(f, people=frozenset()) if f.key in open_keys else f for f in facts]
            )

        # All the names together, else one after the other in label order.
        now = without(set(waiting))
        while waiting:
            for group in (waiting, *([key] for key in waiting)):
                then = without(set(waiting) - set(group))
                if then <= now:
                    now, waiting = then, [key for key in waiting if key not in group]
                    break
            else:
                break
        refused.update(waiting)
    if not refused:
        return filled, added
    return replace(
        filled,
        teacher={**filled.teacher, **dict.fromkeys(refused)},
        status={**filled.status, **dict.fromkeys(refused, STATUS_TBD)},
        tbd_reason={**filled.tbd_reason, **dict.fromkeys(refused, SAME_TIME_REASON)},
    ), [key for key in added if key not in refused]


# ── Exact: the staged lexicographic CP-SAT ───────────────────────────────


def _same_time_courses(
    slots: list[Slot], picks: Mapping[str, int | None]
) -> dict[str, list[SectionFacts]]:
    """The courses with two sections at one time, each with its sections as they are
    before anybody is chosen (``picks``: the teachers already fixed). Empty with the
    same-time rule off."""
    if not is_same_time_teachers_active():
        return {}
    teacher, status = _who(slots, picks)
    before = TeacherAssignment(
        teacher=teacher,
        status=status,
        tbd_reason={},
        kept=frozenset(),
        universe=frozenset(),
        slots=tuple(slots),
    )
    return {
        course: facts
        for course, facts in _facts_by_course(before).items()
        if any(meetings_clash(a.meetings, b.meetings) for a, b in combinations(facts, 2))
    }


def _same_time_terms(
    model: Any, courses: Iterable[list[SectionFacts]], x: Mapping, t: Mapping
) -> list:
    """The pairs of sections of one course that stand at one time although they may
    not, as the picks decide it: what ``forbidden_pairs`` counts, so 1 for a pair
    that no pick changes. ``t[key]`` is 1 while a section has no teacher."""
    terms: list = []
    for facts in courses:
        apart: list[tuple[SectionFacts, SectionFacts]] = []
        meeting: list[tuple[SectionFacts, SectionFacts]] = []
        for a, b in combinations(facts, 2):
            (meeting if meetings_clash(a.meetings, b.meetings) else apart).append((a, b))
        large = is_large(facts)
        for a, b in meeting:
            always = a.unknown or b.unknown
            always = always or bool((a.people | a.helpers) & (b.people | b.helpers))
            # Nobody helps in one section and teaches the other.
            wrong_if = [
                x[(one.key, h)]
                for one, other in ((a, b), (b, a))
                for h in sorted(other.helpers, key=str)
                if (one.key, h) in x
            ]
            if not large:  # without a teacher a section of a small course meets no other
                always = always or any(f.is_nameless and f.key not in t for f in (a, b))
                wrong_if += [t[f.key] for f in (a, b) if f.key in t]
            if always:
                terms.append(1)
            elif len(wrong_if) == 1:
                terms += wrong_if
            elif wrong_if:
                wrong = model.new_bool_var("")
                for literal in wrong_if:
                    model.add_implication(literal, wrong)
                terms.append(wrong)
        if not large or not any(a.is_nameless and b.is_nameless for a, b in meeting):
            continue
        # Two by two: ``pairs`` of nameless sections that do not meet have one supposed
        # teacher; of those left alone, two more than the rule allows are one person's.
        pairs: dict[str, list] = defaultdict(list)
        for a, b in apart:
            if a.is_nameless and b.is_nameless:
                pair = model.new_bool_var("")
                pairs[a.key].append(pair)
                pairs[b.key].append(pair)
        alone = []
        for fact in facts:
            if fact.is_nameless:
                nameless_here = t.get(fact.key, 1)
                if pairs[fact.key]:
                    model.add(sum(pairs[fact.key]) <= nameless_here)
                alone.append(nameless_here - sum(pairs[fact.key]))
        wrong = model.new_int_var(0, len(alone), "")
        model.add(2 * wrong >= sum(alone) - sum(1 for f in facts if f.typed) - 1)
        terms.append(wrong)
    return terms


def _components(choice: list[Slot], one_course: Container[str] = ()) -> list[list[Slot]]:
    """Connected components of sections <-> eligible teachers, in ascending
    order of each component's smallest teacher id. The sections of a course in
    ``one_course`` are in one component whoever may teach them."""
    parent: dict[int, int] = {}
    first_of: dict[str, int] = {}

    def find(i: int) -> int:
        while parent.setdefault(i, i) != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def join(one: int, other: int) -> None:
        a, b = find(one), find(other)
        if a != b:
            parent[max(a, b)] = min(a, b)

    for slot in choice:
        first = slot.eligible[0]
        for other in slot.eligible[1:]:
            join(first, other)
        if slot.course_key in one_course:
            join(first, first_of.setdefault(slot.course_key, first))
    groups: dict[int, list[Slot]] = defaultdict(list)
    for slot in choice:
        groups[find(slot.eligible[0])].append(slot)
    return [sorted(groups[root], key=lambda s: s.key) for root in sorted(groups)]


def _solve_component(
    comp: list[Slot],
    ledger: _Ledger,
    current: Mapping[str, int],
    bounds,
    big: int,
    hint: Mapping[str, int | None],
    deadline: float,
    stages_out: list,
    exempt: frozenset[str] = frozenset(),
    same_time: Mapping[str, list[SectionFacts]] | None = None,
) -> tuple[dict[str, int | None], dict[str, Any]]:
    from ortools.sat.python import cp_model

    from core.services.cpsat_resources import BudgetedCpModel
    from core.services.timetable_run_seed import seed_for

    model = BudgetedCpModel()
    teachers = sorted({t for s in comp for t in s.eligible})
    fixed_cells = {t: [(d, s, e) for d, s, e, _k in ledger.cells.get(t, ())] for t in teachers}
    fixed_days = {t: Counter(d for d, _s, _e in fixed_cells[t]) for t in teachers}

    def fixed_free(option, teacher: int) -> bool:
        """``option`` (of a section not placed yet) clears ``teacher``'s fixed load."""
        if ledger.clash_on and _overlaps(option, fixed_cells[teacher]):
            return False
        return not (
            ledger.cap_on
            and any(
                fixed_days[teacher][day] + count > ledger.cap
                for day, count in Counter(d for d, _s, _e in option).items()
            )
        )

    cand: dict[str, list[int]] = {}
    live: dict[tuple[str, int], list] = {}
    for slot in comp:
        allowed = []
        for teacher in slot.eligible:
            if ledger.at_cap(slot, teacher):
                continue
            if ledger.over_week(slot, teacher):
                continue
            if slot.placed and teacher in slot.blocked_teachers:
                continue
            if slot.placed and slot.meetings:
                if ledger.clash_on and _overlaps(slot.meetings, fixed_cells[teacher]):
                    continue
                if ledger.cap_on and any(
                    fixed_days[teacher][day] + count > ledger.cap
                    for day, count in Counter(d for d, _s, _e in slot.meetings).items()
                ):
                    continue
            elif (
                not slot.placed
                and slot.options
                and (ledger.clash_on or ledger.cap_on or slot.teacher_options)
            ):
                live[(slot.key, teacher)] = [
                    o for o in slot.options_for(teacher) if fixed_free(o, teacher)
                ]
                if not live[(slot.key, teacher)]:
                    continue
            allowed.append(teacher)
        cand[slot.key] = allowed

    x: dict[tuple[str, int], Any] = {}
    t: dict[str, Any] = {}
    for slot in comp:
        for teacher in cand[slot.key]:
            x[(slot.key, teacher)] = model.new_bool_var("")
        t[slot.key] = model.new_bool_var("")
        model.add_exactly_one([*(x[(slot.key, i)] for i in cand[slot.key]), t[slot.key]])

    mine = {teacher: [s for s in comp if (s.key, teacher) in x] for teacher in teachers}
    for teacher in teachers:
        own = mine[teacher]
        room = ledger.ceiling - ledger.load[teacher]
        if sum(s.nominal_sessions for s in own) > room:
            model.add(sum(s.nominal_sessions * x[(s.key, teacher)] for s in own) <= room)
        most_hours = own[0].hours_limit(teacher) if own else None
        if most_hours is not None:
            room = most_hours - ledger.hours[teacher]
            if sum(s.hours for s in own) > room:
                model.add(sum(s.hours * x[(s.key, teacher)] for s in own) <= room)
        courses: dict[str, list[Slot]] = defaultdict(list)
        for slot in own:
            if slot.cap_for(teacher) is not None:
                courses[slot.course_key].append(slot)
        for course_key, members in courses.items():
            limit = members[0].cap_for(teacher) - ledger.per_course[(teacher, course_key)]
            if len(members) > limit:
                model.add(sum(x[(s.key, teacher)] for s in members) <= limit)
        placed = [s for s in own if s.placed and s.meetings]
        if ledger.clash_on:
            for a in range(len(placed)):
                for b in range(a + 1, len(placed)):
                    if _overlaps(placed[a].meetings, placed[b].meetings):
                        model.add(x[(placed[a].key, teacher)] + x[(placed[b].key, teacher)] <= 1)
        if ledger.cap_on:
            for day in sorted({d for s in placed for d, _s, _e in s.meetings}):
                terms = [
                    (sum(1 for d, _s, _e in s.meetings if d == day), s)
                    for s in placed
                    if any(d == day for d, _s, _e in s.meetings)
                ]
                limit = ledger.cap - fixed_days[teacher][day]
                if sum(c for c, _s in terms) > limit:
                    model.add(sum(c * x[(s.key, teacher)] for c, s in terms) <= limit)

    def keep_one_free(teacher: int, options, enforce) -> None:
        """At least one of ``options`` (already clear of ``teacher``'s fixed load)
        stays clear of the placed sections ``teacher`` is given, under clash and
        the daily cap — whenever ``enforce`` holds (None: always). Options that
        ask the same of the choices share one literal."""
        placed = [s for s in mine[teacher] if s.placed and s.meetings]
        needs: set[tuple[tuple[str, ...], tuple[tuple[int, int], ...]]] = set()
        for option in options:
            hits = tuple(
                sorted(s.key for s in placed if ledger.clash_on and _overlaps(option, s.meetings))
            )
            caps = []
            if ledger.cap_on:
                for day, count in sorted(Counter(d for d, _s, _e in option).items()):
                    limit = ledger.cap - fixed_days[teacher][day] - count
                    on_day = sum(sum(1 for d, _s, _e in s.meetings if d == day) for s in placed)
                    if on_day > limit:
                        caps.append((day, limit))
            if not hits and not caps:
                return  # this option stays free whoever teaches what
            needs.add((hits, tuple(caps)))
        free_literals = []
        for hits, caps in sorted(needs):
            free = model.new_bool_var("")
            for key in hits:
                model.add(x[(key, teacher)] == 0).only_enforce_if(free)
            for day, limit in caps:
                model.add(
                    sum(
                        sum(1 for d, _s, _e in s.meetings if d == day) * x[(s.key, teacher)]
                        for s in placed
                        if any(d == day for d, _s, _e in s.meetings)
                    )
                    <= limit
                ).only_enforce_if(free)
            free_literals.append(free)
        constraint = model.add_bool_or(free_literals)
        if enforce is not None:
            constraint.only_enforce_if(enforce)

    # A section not placed yet keeps an option free for its teacher, so the
    # required-section retry can place it: a choice section whenever it is
    # given to that teacher, a pinned one always (unless the kept rule exempts
    # it: the map in force had already left it none).
    for (key, teacher), options in sorted(live.items()):
        if teacher in cand[key]:
            keep_one_free(teacher, options, x[(key, teacher)])
    for teacher in teachers:
        for pending in ledger.pending.get(teacher, ()):
            if pending.key in exempt:
                continue
            options = [o for o in pending.options_for(teacher) if fixed_free(o, teacher)]
            if options:
                keep_one_free(teacher, options, None)

    weights = {s.key: big * int(s.placed) + (s.n_c + 1 - s.rank) for s in comp}
    l1 = [t[s.key] for s in comp]
    l2 = [weights[s.key] * t[s.key] for s in comp]
    l3, l4, l5 = [], [], []
    day_terms: dict[int, list] = defaultdict(list)
    idle_terms: dict[int, list] = defaultdict(list)
    const_days: Counter = Counter()
    const_idle: Counter = Counter()
    # With the day-off policy L3 counts the teachers left without a day off
    # (R1) instead of the sessions over the soft weekly target.
    max_days = _day_off_max_days()
    for teacher in teachers:
        own = mine[teacher]
        load_terms = [s.nominal_sessions * x[(s.key, teacher)] for s in own]
        most = ledger.load[teacher] + sum(s.nominal_sessions for s in own)
        if max_days is None and own and most > ledger.soft:
            over = model.new_int_var(0, most, "")
            model.add(over >= ledger.load[teacher] + sum(load_terms) - ledger.soft)
            l3.append(over)
        fixed_campus = ledger.campus.get(teacher, {})
        choice_days = sorted({d for s in own if s.placed and s.campus for d, _s, _e in s.meetings})
        for day, intervals in fixed_campus.items():
            if intervals and day not in choice_days:
                const_days[teacher] += 1
                const_idle[teacher] += _merged_idle(intervals)
        for day in choice_days:
            meetings = [
                (s, st, en)
                for s in own
                if s.placed and s.campus
                for d, st, en in s.meetings
                if d == day
            ]
            fixed_here = list(fixed_campus.get(day, ()))
            day_slots = sorted({s.key for s, _st, _en in meetings})
            if fixed_here:
                const_days[teacher] += 1
            else:
                present = model.new_bool_var("")
                for key in day_slots:
                    model.add_implication(x[(key, teacher)], present)
                model.add_bool_or([x[(key, teacher)] for key in day_slots]).only_enforce_if(present)
                l4.append(present)
                day_terms[teacher].append(present)
            first = model.new_int_var(0, 1440, "")
            last = model.new_int_var(0, 1440, "")
            for s, st, en in meetings:
                model.add(first <= st).only_enforce_if(x[(s.key, teacher)])
                model.add(last >= en).only_enforce_if(x[(s.key, teacher)])
            for st, en in fixed_here:
                model.add(first <= st)
                model.add(last >= en)
            model.add(last >= first)
            idle = model.new_int_var(0, 1440, "")
            busy = sum((en - st) * x[(s.key, teacher)] for s, st, en in meetings)
            model.add(idle >= last - first - busy - sum(en - st for st, en in fixed_here))
            l5.append(idle)
            idle_terms[teacher].append(idle)
        if (
            max_days is not None
            and own
            and len(day_terms[teacher]) + const_days[teacher] > max_days
        ):
            five = model.new_bool_var("")  # 1 when this teacher works all five days
            model.add(sum(day_terms[teacher]) + const_days[teacher] <= max_days + five)
            l3.append(five)
        if bounds is not None:
            limit_days, limit_idle, allowance = bounds.get(str(teacher), (0, 0, 0))
            days_expr = sum(day_terms[teacher]) + const_days[teacher]
            idle_expr = sum(idle_terms[teacher]) + const_idle[teacher]
            _add_bound(model, days_expr <= limit_days)
            _add_bound(
                model, idle_expr + allowance * days_expr <= limit_idle + allowance * limit_days
            )
    l6 = [
        1 - x[(s.key, current[s.key])]
        for s in comp
        if current.get(s.key) is not None and (s.key, current[s.key]) in x
    ]
    l7 = [
        index * x[(s.key, teacher)]
        for s in comp
        for index, teacher in enumerate(s.eligible)
        if (s.key, teacher) in x and index
    ]

    stages = list(zip(_STAGES, (l1, l2, l3, l4, l5, l6, l7), strict=True))
    same_time = same_time or {}
    together = [same_time[c] for c in sorted({s.course_key for s in comp} & set(same_time))]
    wrong = _same_time_terms(model, together, x, t)
    if any(not isinstance(term, int) for term in wrong):
        named = {s.key: frozenset({current[s.key]}) for s in comp if s.key in current}
        most = sum(
            _forbidden_same_times([replace(f, people=named.get(f.key, f.people)) for f in facts])
            for facts in (together if named else ())
        )
        if most:
            # A person made them, by moving a class. The week is there to be moved
            # again, so no teacher is given up for them: the pick only adds none, and
            # clears those it can for nothing.
            pairs = sum(len(facts) * (len(facts) - 1) // 2 for facts in together)
            more = model.new_int_var(0, pairs, "")
            model.add(more >= sum(wrong) - most)
            stages[5:5] = [("L5b", wrong)]
            wrong = [more]
        stages.insert(0, ("L0", wrong))

    for slot in comp:
        chosen = hint.get(slot.key)
        for teacher in cand[slot.key]:
            model.add_hint(x[(slot.key, teacher)], chosen == teacher)
        model.add_hint(t[slot.key], chosen not in cand[slot.key])

    solver = cp_model.CpSolver()
    solver.parameters.num_workers = 1
    solver.parameters.random_seed = seed_for("classic:one_teacher")
    solver.parameters.max_deterministic_time = float(
        getattr(settings, "TIMETABLE_ONE_TEACHER_STAGE_DETERMINISTIC_TIME", 1.0)
    )
    variables = list(x.values()) + list(t.values())
    solution: dict[str, int | None] | None = None
    meta = {"proven": True, "wall_capped": False, "elements": model.elements}
    for name, terms in stages:
        if not terms:
            stages_out.append([name, "EMPTY", 0, 0.0])
            continue
        objective = sum(terms)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            meta["wall_capped"] = True
            break
        solver.parameters.max_time_in_seconds = max(0.01, min(remaining, 3.0))
        model.minimize(objective)
        status = solver.solve(model)
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            stages_out.append([name, solver.status_name(status), None, 0.0])
            if solver.wall_time >= solver.parameters.max_time_in_seconds * 0.95:
                meta["wall_capped"] = True
            break
        value = int(round(solver.objective_value))
        stages_out.append(
            [name, solver.status_name(status), value, round(float(solver.deterministic_time), 4)]
        )
        solution = {
            s.key: next((i for i in cand[s.key] if solver.value(x[(s.key, i)])), None) for s in comp
        }
        model.clear_hints()
        for var in variables:
            model.add_hint(var, solver.value(var))
        if status == cp_model.OPTIMAL:
            model.add(objective == value)
        else:
            meta["proven"] = False
            if solver.wall_time >= solver.parameters.max_time_in_seconds * 0.95:
                meta["wall_capped"] = True
            model.add(objective <= value)
    meta["elements"] = model.elements
    if solution is None:
        raise _NoSolution
    return solution, meta


class _NoSolution(Exception):
    """CP-SAT returned no solution at its first stage."""


def _add_bound(model, constraint) -> None:
    """Add a bound that may have folded to a constant (a teacher with only fixed
    days): a true constant is dropped, a false one makes the solve infeasible."""
    if isinstance(constraint, bool):
        if not constraint:
            raise _NoSolution
        return
    model.add(constraint)


def solve_layout_aware(
    slots, *, current=None, bounds=None, kept: Iterable[str] = frozenset()
) -> TeacherAssignment:
    """The exact assignment on the slots' layout (staged lexicographic CP-SAT).

    Stages: L0 (only with the same-time rule, for a course with two sections at one
    time) the pairs of one course that stand at one time and may not, past those the
    ``current`` teachers have already (L5b, after L5: those too),
    L1 TBD count, L2 TBD position (unplaced before placed, then the
    highest rank of its course), L3 sessions over the day-off target (with the
    day-off policy: teachers left with no day off, R1), L4 campus working days,
    L5 campus idle, L6 changes from ``current``, L7 the lowest instructor id.
    Clash, the daily cap, the weekly ceiling and D10 are
    constraints, and so is a free option for each section not placed yet (see
    ``Slot.options``); ``kept`` sections (charged under ``current`` and already
    in a clash, an over-cap day, or left no option) are fixed to their current
    teacher, and a kept pinned section is exempt from the free-option rule.
    ``bounds`` (``teacher_bounds``) caps each teacher's days and idle. All-TBD
    satisfies every constraint, so a solve is always feasible; anything that
    fails falls back to the greedy, which is hard-feasible too.
    """
    started = time.monotonic()
    slots = list(slots)
    cur = _current_map(slots, current)
    exempt = frozenset(kept)
    kept_map = {k: cur[k] for k in exempt if k in cur}
    ledger = _fixed_ledger(slots, kept_map)
    choice = [s for s in slots if s.is_choice and s.key not in kept_map]
    # The hint, and a failed component's answer: the greedy (2.9), where the
    # current teacher only breaks ties. Seeding the current teachers first
    # replays a stale map instead: on lab scenario 667 the union era's meeting
    # names filled instructor 298's week to the ceiling, and a section only 298
    # can teach was left without a teacher.
    hint = _greedy_fill(_fixed_ledger(slots, kept_map), choice, cur, bounds)
    report: dict[str, Any] = {
        "engine": "cpsat",
        "components": 0,
        "stages": [],
        "wall_s": 0.0,
        "elements_max": 0,
        "fallback_reason": None,
        "kept": len(kept_map),
        "bounded": bounds is not None,
        "proven": True,
        "wall_capped": False,
    }
    picks: dict[str, int | None] = dict(kept_map)
    big = max((s.n_c for s in slots), default=0) + 1
    budget = float(getattr(settings, "TIMETABLE_ONE_TEACHER_TIME_LIMIT_SECONDS", 10.0))
    deadline = started + max(0.05, budget)
    same_time = _same_time_courses(slots, kept_map)
    components = _components(choice, same_time)
    report["components"] = len(components)
    fallbacks = 0
    for index, comp in enumerate(components):
        stages: list = []
        try:
            solution, meta = _solve_component(
                comp,
                ledger,
                cur,
                bounds,
                big,
                hint,
                deadline,
                stages,
                exempt=exempt,
                same_time=same_time,
            )
            report["elements_max"] = max(report["elements_max"], meta["elements"])
            report["proven"] = report["proven"] and meta["proven"]
            report["wall_capped"] = report["wall_capped"] or meta["wall_capped"]
        except Exception as exc:  # noqa: BLE001 - every failure has the same safe answer
            from core.services.cpsat_resources import ModelTooLarge

            fallbacks += 1
            if isinstance(exc, ModelTooLarge):
                reason = "model_too_large"
            elif isinstance(exc, _NoSolution):
                reason = "no_solution"
            elif isinstance(exc, ImportError):
                reason = "solver_unavailable"
            else:
                reason = "solver_error"
                logger.exception("One-teacher solve failed; using the greedy assignment")
            report["fallback_reason"] = report["fallback_reason"] or reason
            solution = {s.key: hint.get(s.key) for s in comp}
        report["stages"].append([index, stages])
        picks.update(solution)
    if components and fallbacks == len(components):
        report["engine"] = "greedy"
    elif fallbacks:
        report["engine"] = "mixed"
    report["wall_s"] = round(time.monotonic() - started, 4)
    if report["wall_capped"]:  # the wall clock, not the solver's work limit, ended a solve
        record_search_stop(
            "teacher_assignment",
            WALL_CEILING,
            work=0,
            work_limit=None,
            seconds=report["wall_s"],
            ceiling_seconds=budget,
        )
    return _assemble(slots, picks, cur, bounds=bounds, kept=frozenset(kept_map), report=report)


# ── Assembly, reasons and measurement ────────────────────────────────────


def _who(
    slots: Iterable[Slot], picks: Mapping[str, int | None]
) -> tuple[dict[str, int | None], dict[str, str]]:
    """The teacher and the status of every section, given the ``picks``."""
    teacher: dict[str, int | None] = {}
    status: dict[str, str] = {}
    for slot in slots:
        if slot.fixed_kind == "pin":
            teacher[slot.key], status[slot.key] = slot.fixed, STATUS_PINNED
        elif slot.fixed_kind == STATUS_FROZEN:
            teacher[slot.key], status[slot.key] = slot.fixed, STATUS_FROZEN
        elif slot.fixed_kind == STATUS_FROZEN_UNKNOWN:
            teacher[slot.key], status[slot.key] = None, STATUS_FROZEN_UNKNOWN
        elif slot.fixed_kind == STATUS_UNKNOWN:
            teacher[slot.key], status[slot.key] = None, STATUS_UNKNOWN
        elif not slot.eligible:
            teacher[slot.key] = None
            status[slot.key] = STATUS_TBD if slot.still_open else STATUS_NO_LINKS
        else:
            chosen = picks.get(slot.key)
            chosen = chosen if chosen in slot.eligible else None
            teacher[slot.key] = chosen
            status[slot.key] = STATUS_ENGINE if chosen is not None else STATUS_TBD
    return teacher, status


def _assemble(
    slots: list[Slot],
    picks: Mapping[str, int | None],
    current: Mapping[str, int],
    *,
    bounds,
    kept: frozenset[str],
    report: dict[str, Any],
) -> TeacherAssignment:
    teacher, status = _who(slots, picks)
    ledger = _Ledger()
    for slot in slots:
        if teacher.get(slot.key) is not None:
            ledger.add(slot, teacher[slot.key])
        elif slot.fixed_kind == STATUS_UNKNOWN and slot.fixed is not None:
            ledger.add(slot, slot.fixed)  # held load, as the fill counted it
    reasons: dict[str, str] = {}
    blockers: dict[str, dict[str, str | None]] = {}
    for slot in slots:
        if status[slot.key] != STATUS_TBD:
            continue
        if slot.still_open:
            reasons[slot.key] = KEPT_REASON
            continue
        per = {str(i): ledger.blocker(slot, i, bounds) for i in slot.eligible}
        found = [b for b in per.values()]
        if found and all(b == "d10" for b in found):
            reason = "d10"
        elif found and all(b in ("d10", "weekly_ceiling") for b in found):
            reason = "weekly_ceiling"
        elif "clash" in found:
            reason = "clash"
        elif "daily_cap" in found:
            reason = "daily_cap"
        elif AVAILABILITY_REASON in found:
            reason = AVAILABILITY_REASON
        else:
            reason = "bound"
        reasons[slot.key] = reason
        if len(blockers) < 50:
            blockers[slot.key] = per
    universe = frozenset(
        {i for s in slots for i in s.eligible} | {s.fixed for s in slots if s.fixed is not None}
    )
    report = dict(report)
    report["tbd_blockers"] = blockers
    out = TeacherAssignment(
        teacher=teacher,
        status=status,
        tbd_reason=reasons,
        kept=kept,
        universe=universe,
        report=report,
        slots=tuple(slots),
    )
    if is_same_time_teachers_active():
        # Somebody could take the section and it still has nobody: is it this rule?
        free = {
            k: next(int(i) for i, why in per.items() if why is None)
            for k, per in blockers.items()
            if None in per.values()
        }
        for facts in _facts_by_course(out).values() if free else ():
            now = None
            for fact in facts:
                if fact.key not in free:
                    continue
                now = _forbidden_same_times(facts) if now is None else now
                named = replace(fact, people=frozenset({free[fact.key]}))
                if _forbidden_same_times([named if f is fact else f for f in facts]) > now:
                    reasons[fact.key] = SAME_TIME_REASON
    return out


def _charged_windows(a: TeacherAssignment) -> dict[int, list[tuple[int, int, int, str]]]:
    windows: dict[int, list[tuple[int, int, int, str]]] = defaultdict(list)
    for slot in a.slots:
        teacher = a.teacher.get(slot.key)
        if teacher is None or a.status.get(slot.key) not in CHARGED or not slot.placed:
            continue
        for day, start, end in slot.meetings:
            windows[teacher].append((day, start, end, slot.key))
    return windows


def violations(a: TeacherAssignment) -> dict[str, Any]:
    """Clash pairs and over-cap sessions of ``a`` on its own layout, counting
    each physical meeting once (a shared section's board copies are one)."""
    clash_pairs: set[tuple[str, str, int]] = set()
    over_cap = 0
    cap = daily_cap()
    for teacher, windows in _charged_windows(a).items():
        ordered = sorted(windows)
        for i in range(len(ordered)):
            for j in range(i + 1, len(ordered)):
                d1, s1, e1, k1 = ordered[i]
                d2, s2, e2, k2 = ordered[j]
                if d1 != d2:
                    break
                if k1 != k2 and s1 < e2 and s2 < e1:
                    clash_pairs.add((min(k1, k2), max(k1, k2), teacher))
        for count in Counter(d for d, _s, _e, _k in windows).values():
            over_cap += max(0, count - cap)
    out: dict[str, Any] = {"clash_pairs": len(clash_pairs), "over_cap_sessions": over_cap}
    if _availability_active(a.slots):
        # Charged placed sections whose meetings break their teacher's rules.
        out["availability"] = sum(
            1
            for s in a.slots
            if s.placed
            and a.status.get(s.key) in CHARGED
            and a.teacher.get(s.key) in s.blocked_teachers
        )
    if is_same_time_teachers_active():
        out["same_time"] = _forbidden_same_times(section_facts(a))
    return out


def unavoidable_violations(scenario_id: int, availability) -> dict[str, int]:
    """V2 id -> the fewest meetings its FIXED teacher (pin or teacher-frozen) may
    not teach that any week of the course has, for each fixed section whose
    teacher has no legal week (fix plan D-M: CP-SAT and the greedy's rank-last
    place it at that minimum; the persist guard forgives it). Read from the map
    in force (pinned in runs); empty without such a section."""
    if not availability:
        return {}
    assignment = load_assignment(scenario_id, release_unteachable=True)
    static = None
    out: dict[str, int] = {}
    for slot in assignment.slots:
        teacher = assignment.teacher.get(slot.key)
        if assignment.status.get(slot.key) not in (STATUS_PINNED, STATUS_FROZEN):
            continue
        if teacher is None or slot.has_legal_week(teacher):
            continue
        static = static or _static(scenario_id)
        budget = static.budgets.get(slot.course_key) if static is not None else None
        if budget is None:
            continue
        weeks = static.daytime_cells(slot.course_key, budget)
        out[slot.key] = min(
            (sum(1 for d, s, e in week if availability.blocks(teacher, d, s, e)) for week in weeks),
            default=0,
        )
    return out


def _availability_active(slots: Iterable[Slot]) -> bool:
    """Teaching-time rules bind some slot (the only case a new key appears)."""
    return any(s.blocked_teachers or s.teacher_options for s in slots)


def _violating_keys(slots: list[Slot], current: Mapping[str, int]) -> set[str]:
    """Choice sections charged under ``current`` that sit in a clash pair or an
    over-cap day of their teacher on this layout (the kept rule), plus the
    sections not placed yet — choice or pinned — whose teacher under
    ``current`` has none of their options left (``_unplaceable_keys``)."""
    keep = _clash_or_cap_keys(slots, current)
    keep |= _unplaceable_keys(slots, current)
    # Teaching-time rules: a charged teacher whose placed section breaks his
    # rule stays (the repair pass moves the meeting) while the course has a
    # legal week for him at all.
    keep |= {
        s.key
        for s in slots
        if s.fixed is None
        and s.blocked_teachers
        and current.get(s.key) in s.blocked_teachers
        and s.has_legal_week(current[s.key])
    }
    return keep


def _unplaceable_keys(slots: Iterable[Slot], current: Mapping[str, int]) -> set[str]:
    """Sections not placed yet, charged (fixed, or under ``current``) to a
    teacher whose placed sections leave no option of theirs free."""
    slots = list(slots)
    ledger = _Ledger()
    for slot in slots:
        teacher = slot.fixed if slot.fixed is not None else current.get(slot.key)
        if teacher is not None:
            ledger.add(slot, teacher)
    out: set[str] = set()
    for slot in slots:
        teacher = slot.fixed if slot.fixed is not None else current.get(slot.key)
        if teacher is not None and not slot.placed and slot.options:
            # Left no LEGAL option by its teacher's rules: released, not kept,
            # so a re-pick can give it a teacher who can teach it.
            if ledger.free_option(slot, teacher) not in (None, AVAILABILITY_REASON):
                out.add(slot.key)
    return out


def _clash_or_cap_keys(slots: list[Slot], current: Mapping[str, int]) -> set[str]:
    """Choice sections charged under ``current`` in a clash pair or an over-cap
    day of their teacher on this layout."""
    windows: dict[int, list[tuple[int, int, int, str, bool]]] = defaultdict(list)
    for slot in slots:
        teacher = slot.fixed if slot.fixed is not None else current.get(slot.key)
        if teacher is None or not slot.placed:
            continue
        choice = slot.fixed is None and slot.key in current
        for day, start, end in slot.meetings:
            windows[teacher].append((day, start, end, slot.key, choice))
    keep: set[str] = set()
    clash_on, cap_on, cap = _clash_on(), _cap_on(), daily_cap()
    for rows in windows.values():
        if clash_on:
            for i in range(len(rows)):
                for j in range(i + 1, len(rows)):
                    d1, s1, e1, k1, c1 = rows[i]
                    d2, s2, e2, k2, c2 = rows[j]
                    if d1 == d2 and k1 != k2 and s1 < e2 and s2 < e1:
                        if c1:
                            keep.add(k1)
                        if c2:
                            keep.add(k2)
        if cap_on:
            per_day = Counter(d for d, *_rest in rows)
            for d, _s, _e, key, choice in rows:
                if choice and per_day[d] > cap:
                    keep.add(key)
    return keep


def schedule_of(a: TeacherAssignment) -> dict[str, Any]:
    """Campus working days and merged idle per teacher of ``a`` on its layout —
    ``instructor_schedule_metrics`` computed on distinct physical meetings."""
    ledger = _Ledger()
    for slot in a.slots:
        teacher = a.teacher.get(slot.key)
        if teacher is not None and a.status.get(slot.key) in CHARGED:
            ledger.add(slot, teacher)
    teachers = sorted({t for t in a.teacher.values() if t is not None})
    days = {str(t): ledger.days(t) for t in teachers}
    idle = {str(t): ledger.idle(t) for t in teachers}
    return {
        "working_days": sum(days.values()),
        "idle_minutes": sum(idle.values()),
        "working_days_by_instructor": days,
        "idle_minutes_by_instructor": idle,
        "load_by_instructor": {str(t): ledger.load[t] for t in teachers},
    }


def assignment_key(a: TeacherAssignment) -> tuple[int, int, int, int, int]:
    """(L1..L5) of ``a`` measured on its own layout, merged idle for L5."""
    big = max((s.n_c for s in a.slots), default=0) + 1
    tbd = [s for s in a.slots if a.status.get(s.key) == STATUS_TBD]
    schedule = schedule_of(a)
    soft = soft_weekly()
    over = sum(max(0, load - soft) for load in schedule["load_by_instructor"].values())
    return (
        len(tbd),
        sum(big * int(s.placed) + (s.n_c + 1 - s.rank) for s in tbd),
        over,
        schedule["working_days"],
        schedule["idle_minutes"],
    )


def adds_violations(candidate: TeacherAssignment, incumbent: TeacherAssignment) -> bool:
    new, old = violations(candidate), violations(incumbent)
    return (
        new["clash_pairs"] > old["clash_pairs"]
        or new["over_cap_sessions"] > old["over_cap_sessions"]
        or new.get("availability", 0) > old.get("availability", 0)
        or new.get("same_time", 0) > old.get("same_time", 0)
    )


def tbd_d10_floor(slots: Iterable[Slot]) -> int:
    """A layout-free lower bound on the TBD sections D10 and the teachers'
    explicit limits force (2.10).

    Without an explicit limit in the course this is D10 alone (above 3
    sections). With one, a teacher's own cap counts at any section count; a
    teacher with no cap at all leaves the course unbounded, so it adds nothing.
    When a course's slots disagree on a teacher's cap (a display code that
    differs), the most generous one is taken: a bound may only be too low."""
    by_course: dict[str, list[Slot]] = defaultdict(list)
    for slot in slots:
        by_course[slot.course_key].append(slot)
    floor = 0
    for members in by_course.values():
        n_c = members[0].course_sections
        cap_c = members[0].course_cap
        explicit = any(s.teacher_caps for s in members)
        if not explicit and (n_c <= D10_APPLIES_ABOVE or cap_c is None):
            continue
        eligible = {t for s in members for t in s.eligible}
        if not eligible:
            continue
        fixed = [s for s in members if s.fixed is not None or s.fixed_kind]
        fixed_by = Counter(s.fixed for s in fixed if s.fixed is not None)
        if not explicit:
            capacity: int | None = sum(max(0, cap_c - fixed_by[t]) for t in eligible)
        else:
            capacity = 0
            for t in eligible:
                caps = [s.cap_for(t) for s in members if t in s.eligible]
                if any(c is None for c in caps):
                    capacity = None
                    break
                capacity += max(0, max(caps) - fixed_by[t])
        if capacity is None:
            continue
        floor += max(0, (n_c - len(fixed)) - capacity)
    return floor


def coverage_of(a: TeacherAssignment) -> dict[str, Any]:
    """Who teaches what, next to the days and idle (F4): a section with no
    teacher must never make the numbers look better unseen."""
    counts = Counter(a.status.values())
    tbd_slots = [s for s in a.slots if a.status.get(s.key) == STATUS_TBD]
    floor = tbd_d10_floor(a.slots)
    schedule = schedule_of(a)
    soft = soft_weekly()
    loads = schedule["load_by_instructor"]
    reasons = Counter(a.tbd_reason.get(s.key, "bound") for s in tbd_slots)
    fixed_per_course: Counter = Counter()
    course_slot: dict[str, Slot] = {}
    for slot in a.slots:
        course_slot[slot.course_key] = slot
        if slot.fixed is not None:
            fixed_per_course[(slot.course_key, slot.fixed)] += 1
    d10_by_pins = sorted(
        (course, teacher)
        for (course, teacher), n in fixed_per_course.items()
        if course_slot[course].cap_for(teacher) is not None
        and n > course_slot[course].cap_for(teacher)
    )
    fixed_only = TeacherAssignment(
        teacher={s.key: s.fixed for s in a.slots if s.fixed is not None},
        status={s.key: STATUS_FROZEN for s in a.slots if s.fixed is not None},
        tbd_reason={},
        kept=frozenset(),
        universe=frozenset(),
        slots=a.slots,
    )
    report = a.report or {}
    tbd_reasons = {reason: reasons.get(reason, 0) for reason in TBD_REASONS}
    if _availability_active(a.slots):
        tbd_reasons[AVAILABILITY_REASON] = reasons.get(AVAILABILITY_REASON, 0)
    if is_same_time_teachers_active():
        tbd_reasons[SAME_TIME_REASON] = reasons.get(SAME_TIME_REASON, 0)
    if reasons[KEPT_REASON]:
        tbd_reasons[KEPT_REASON] = reasons[KEPT_REASON]
    return {
        "sections_total": len(a.slots),
        "sections_with_links": sum(
            1 for s in a.slots if s.eligible or s.fixed is not None or s.still_open
        ),
        "assigned": sum(counts[s] for s in CHARGED),
        "assigned_engine": counts[STATUS_ENGINE],
        "pinned": counts[STATUS_PINNED],
        "frozen": counts[STATUS_FROZEN],
        "frozen_unknown": [
            {"course_key": s.course_key, "label": s.label, "name": s.frozen_name}
            for s in a.slots
            if a.status.get(s.key) == STATUS_FROZEN_UNKNOWN
        ],
        "tbd": len(tbd_slots),
        "tbd_d10_floor": floor,
        "tbd_beyond_d10": max(0, len(tbd_slots) - floor),
        "tbd_reasons": tbd_reasons,
        "tbd_layout": sum(1 for s in tbd_slots if a.tbd_reason.get(s.key) in _LAYOUT_REASONS),
        "no_links": counts[STATUS_NO_LINKS],
        "placed_without_teacher": sum(
            1
            for s in a.slots
            if s.placed and a.status.get(s.key) in (STATUS_TBD, STATUS_FROZEN_UNKNOWN)
        ),
        # Sections not placed yet whose teacher has no option of theirs left:
        # the required-section retry cannot place them while this map holds.
        "unplaced_teacher_busy": sorted(
            _unplaceable_keys(
                a.slots,
                {
                    k: t
                    for k, t in a.teacher.items()
                    if t is not None and a.status.get(k) in CHARGED
                },
            )
        ),
        "teachers": len(loads),
        "max_weekly_sessions": max(loads.values(), default=0),
        "teachers_over_12": sorted(int(t) for t, load in loads.items() if load > soft),
        "violations": violations(a),
        "kept_in_violation": sorted(a.kept),
        "fixed_conflicts": violations(fixed_only),
        "stale_rows_ignored": int(report.get("stale_rows_ignored", 0)),
        "pins_orphaned": list(report.get("pins_orphaned", [])),
        "non_primary_conflicts": list(report.get("non_primary_conflicts", [])),
        "d10_violated_by_pins": [list(row) for row in d10_by_pins],
        "programmes_source": report.get("programmes_source", ""),
        "tbd_sections": [
            {
                "course_key": s.course_key,
                "label": s.label,
                "placed": s.placed,
                "reason": a.tbd_reason.get(s.key),
                # What stops each eligible teacher (teacher id -> rule).
                "blocked_by": (report.get("tbd_blockers") or {}).get(s.key, {}),
            }
            for s in sorted(tbd_slots, key=lambda s: s.key)
        ][:50],
    }


def stage_report(
    assignment: TeacherAssignment, *, solver: TeacherAssignment | None = None, **extra: Any
) -> dict:
    """One run stage's record in ``result["section_teachers"]``: how the map was
    chosen and what it covers. ``solver`` is the solve behind a map that was
    stored and read back (whose own report only says ``"stored"``): its stages,
    proof and fallback reason are the record; the coverage is the stored map's."""
    source = solver if solver is not None else assignment
    report = {k: v for k, v in (source.report or {}).items() if k != "tbd_blockers"}
    return {"report": report, "coverage": coverage_of(assignment), **extra}


def pad_schedule_metrics(metrics: Mapping, universe: Iterable) -> dict:
    """``instructor_schedule_metrics`` with a 0 for every teacher in
    ``universe`` it does not mention, so a teacher who lost every section reads
    0 rather than missing evidence. The totals are unchanged (they are sums of
    zeros) and ``affected_instructors`` counts the padded set, so the evidence
    checks in ``_instructor_metric_regressions`` stay consistent."""
    padded = dict(metrics)
    ids = {str(i) for i in universe}
    for key in ("working_days_by_instructor", "idle_minutes_by_instructor"):
        values = {str(i): v for i, v in (metrics.get(key) or {}).items()}
        ids |= set(values)
        padded[key] = values
    for key in ("working_days_by_instructor", "idle_minutes_by_instructor"):
        padded[key] = {i: padded[key].get(i, 0) for i in sorted(ids)}
    padded["working_days"] = int(metrics.get("working_days") or 0)
    padded["idle_minutes"] = int(metrics.get("idle_minutes") or 0)
    padded["affected_instructors"] = len(ids)
    return padded


class WeekClosureGuard:
    """An optional stage must not make the closure give a teacher a blocked week.

    Inside a run every stage charges the PINNED map, where a section with no
    teacher costs nobody anything. The board is read, stored and judged by the
    final gate under the map's closure on the layout the stages leave, and a stage
    that frees a section for its only teacher (a compaction that clears the day
    cap, a search that moves the clash away) hands that teacher the section's
    week: a fifth working day no stage's gate saw, which rolls the whole run back
    at the end. ``breach`` treats that hand-over as one more move, judged by
    ``week_move_breaks_gate`` from the week the pinned map gives to the week its
    closure gives. ``introduced`` is what a stage added: a breach already there
    when the stage began (a mandatory repair freed the section) is not the
    stage's, and the final gate keeps it. Inert outside ``week_closure_scope``
    (Generate, a standalone pass) and without one teacher per section."""

    def __init__(self, scenario_id: int) -> None:
        self.scenario_id = scenario_id
        self.active = self._active()
        self.before = self.breach() if self.active else None

    @staticmethod
    def _active() -> bool:
        from core.services.timetable_flags import is_one_teacher_active
        from core.services.timetable_optimisation_policy import week_closure_guarded

        return week_closure_guarded() and is_one_teacher_active()

    def breach(self, score: Iterable[int] = ()) -> dict[str, Any] | None:
        """The hand-over the closure would make on the board in the database now,
        when ``week_move_breaks_gate`` blocks it; None otherwise."""
        if not self.active:
            return None
        from core.services.timetable_optimisation_policy import (
            current_day_off_policy,
            instructor_schedule_metrics,
            week_move_breaks_gate,
        )
        from core.services.timetable_optimizer_v2 import build_section_states_for_scenario

        pinned = load_assignment(self.scenario_id, release_unteachable=True)
        # Not a stage's read (those get the pin): the map the board is stored and read as.
        closed = _read_assignment(self.scenario_id, ignore_pin=True, release_unteachable=True)
        pinned_map, closed_map = pinned.v2_map(), closed.v2_map()
        if pinned_map == closed_map:
            return None
        states = build_section_states_for_scenario(self.scenario_id)
        policy = current_day_off_policy()
        board_score = tuple(score) or (tuple(policy.score) if policy is not None else ())
        before = instructor_schedule_metrics(states, pinned_map)
        after = instructor_schedule_metrics(states, closed_map)
        if not week_move_breaks_gate(before, board_score, after, board_score):
            return None
        handed = sorted(
            key for key in closed.teacher if closed.teacher.get(key) != pinned.teacher.get(key)
        )
        return {
            "metric": "week_closure",
            "label": "A section without a teacher would be handed to a teacher at a blocked week",
            "sections": handed,
            "instructor_ids": sorted(
                {str(closed.teacher[key]) for key in handed if closed.teacher.get(key)}
            ),
            "days_before": before.get("working_days_by_instructor"),
            "days_after": after.get("working_days_by_instructor"),
        }

    def introduced(self, score: Iterable[int] = ()) -> dict[str, Any] | None:
        """``breach`` now, unless it was already there when the guard was made: a stage
        is answerable for a teacher or a section the earlier breach did not cover."""
        if not self.active:
            return None
        now = self.breach(score)
        if now is None or self.before is None:
            return now
        known_sections, known_teachers = (
            set(self.before["sections"]),
            set(self.before["instructor_ids"]),
        )
        if set(now["sections"]) <= known_sections and set(now["instructor_ids"]) <= known_teachers:
            return None
        return now


def run_stage_under_week_closure(
    scenario_id: int, stage, *, score: Iterable[int] = ()
) -> tuple[Any, dict[str, Any] | None]:
    """``stage()`` (a pass that writes the board), undone in its own savepoint
    when it introduced a ``WeekClosureGuard`` breach. Returns ``(stage's result,
    the breach or None)``; a stage the guard does not watch runs as it is."""
    guard = WeekClosureGuard(scenario_id)
    if not guard.active:
        return stage(), None
    with transaction.atomic():
        out = stage()
        breach = guard.introduced(score)
        if breach is not None:
            transaction.set_rollback(True)
    if breach is not None:
        invalidate_scope(scenario_id)
    return out, breach


def record_dropped_stage(result: dict, stage: str, breach: Mapping[str, Any]) -> None:
    """``result["week_closure_dropped"]``: an optional stage the week-closure guard
    undid, with the sections and teachers the closure would have handed a blocked
    week (absent when no stage was dropped)."""
    result.setdefault("week_closure_dropped", []).append({"stage": stage, **breach})


def closure_handover(chosen: TeacherAssignment, stored: TeacherAssignment) -> list[dict[str, Any]]:
    """The sections ``stored`` (what a persist wrote: the closure of ``chosen`` on the
    layout) gives a teacher ``chosen`` did not: what a re-pick's judgement never saw."""
    return [
        {"section": key, "instructor_id": str(teacher)}
        for key, teacher in sorted(stored.teacher.items())
        if teacher is not None and chosen.teacher.get(key) != teacher
    ]


def teacher_bounds(before_metrics: Mapping) -> dict[str, tuple[int, int, int]]:
    """Each teacher's run-start week as a bound: ``(days, idle, allowance)``.

    The allowance is the bounded day trade's idle per saved day when that trade
    is active, else 0 — the runner's own per-instructor rules (C5/C7).
    """
    from core.services.timetable_pr4_instructor import (
        get_instructor_day_trade_config,
        is_instructor_day_trade_active,
    )

    allowance = (
        get_instructor_day_trade_config()["idle_allowance"]
        if is_instructor_day_trade_active()
        else 0
    )
    days = before_metrics.get("working_days_by_instructor") or {}
    idle = before_metrics.get("idle_minutes_by_instructor") or {}
    return {
        str(i): (int(d), int(idle.get(i, idle.get(str(i), 0)) or 0), allowance)
        for i, d in days.items()
    }


# ── Read path ────────────────────────────────────────────────────────────


def _validated_rows(
    slots: list[Slot],
    info: Mapping[str, Any],
    *,
    release_unteachable: bool = False,
    released: Mapping[str, tuple[int, ...]] | None = None,
) -> tuple[dict[str, int], list]:
    """The stored engine rows that still hold, every check layout-free (1.4).

    ``release_unteachable`` (an engine read): a row whose teacher's
    teaching-time rules leave no legal week for the course is ignored too, so
    the run re-picks that section; so is the row of a section the run itself
    RELEASED from that teacher (``released``, fix plan D-B). A display read or a
    manual create never drops a stored row for a rule."""
    by_key = {s.key: s for s in slots}
    ignored: list[list[str]] = [list(k) for k in info.get("stale_row_keys", [])]
    valid: dict[str, int] = {}
    for key, teacher in info.get("engine_rows", {}).items():
        slot = by_key.get(key)
        if slot is not None and slot.fixed_kind == STATUS_UNKNOWN:
            # Kept as stored: neither a seed (its load is already fixed) nor
            # ignored (an ignored row is deleted by the next persist).
            continue
        if slot is None or not slot.is_choice or teacher not in slot.eligible:
            ignored.append(list(slot.row_key) if slot else [key, ""])
            continue
        if release_unteachable and not slot.has_legal_week(teacher):
            ignored.append(list(slot.row_key))
            continue
        if released and teacher in released.get(key, ()):
            ignored.append(list(slot.row_key))
            continue
        valid[key] = teacher
    ledger = _fixed_ledger(slots, {})
    # D10 and the policy cap: keep the lowest-ranked rows of each (teacher, course).
    groups: dict[tuple[int, str], list[Slot]] = defaultdict(list)
    for key, teacher in valid.items():
        groups[(teacher, by_key[key].course_key)].append(by_key[key])
    for (teacher, course_key), members in groups.items():
        cap_c = members[0].cap_for(teacher)
        if cap_c is None:
            continue
        limit = max(0, cap_c - ledger.per_course[(teacher, course_key)])
        for slot in sorted(members, key=lambda s: s.rank)[limit:]:
            valid.pop(slot.key, None)
            ignored.append(list(slot.row_key))
    # The weekly ceiling and the teacher's own hours: drop the highest-ranked rows
    # until both hold.
    per_teacher: dict[int, list[Slot]] = defaultdict(list)
    for key, teacher in valid.items():
        per_teacher[teacher].append(by_key[key])
    for teacher, members in per_teacher.items():
        load = ledger.load[teacher] + sum(s.nominal_sessions for s in members)
        hours = ledger.hours[teacher] + sum(s.hours for s in members)
        most = members[0].hours_limit(teacher)
        for slot in sorted(members, key=lambda s: (-s.rank, s.course_key), reverse=False):
            if load <= ledger.ceiling and (most is None or hours <= most):
                break
            valid.pop(slot.key, None)
            ignored.append(list(slot.row_key))
            load -= slot.nominal_sessions
            hours -= slot.hours
    return valid, ignored


def _unteachable_rows(slots: list[Slot], info: Mapping[str, Any]) -> frozenset[str]:
    """Keys of the stored engine rows an engine read releases for a rule
    (``_validated_rows(release_unteachable=True)``); empty without rules."""
    by_key = {s.key: s for s in slots}
    return frozenset(
        key
        for key, teacher in info.get("engine_rows", {}).items()
        if key in by_key and not by_key[key].has_legal_week(teacher)
    )


def _layout_fingerprint(scenario_id: int) -> tuple:
    from core.models import SectionPlacement

    return tuple(
        SectionPlacement.objects.filter(board__scenario_id=scenario_id)
        .order_by("pk")
        .values_list("pk", "term_section_id", "day", "start_time", "end_time")
    )


def memoised_assignment(scenario_id: int) -> TeacherAssignment | None:
    """The scope's last validated map of ``scenario_id`` WITHOUT reading the layout
    again (no query); None outside a scope, inside a run's pin, or before the first
    read. For a display read made right after a validated ``load_assignment`` with
    no write in between (the workspace's display door)."""
    if current_pin(scenario_id) is not None:
        return None
    cache = _scope_cache(scenario_id)
    hit = cache.get("assignment") if cache is not None else None
    return hit[1] if hit is not None else None


def _in_mode(assignment: TeacherAssignment, incomplete: str) -> TeacherAssignment:
    """``assignment`` as a read in ``incomplete`` mode sees it: an engine read
    (``"raise"``) of a map with unknown sections raises the first one's error."""
    if incomplete == "raise" and assignment.incomplete:
        raise assignment.incomplete[0]
    return assignment


def load_assignment(
    scenario_id: int,
    *,
    ignore_pin: bool = False,
    incomplete: str = "raise",
    release_unteachable: bool = False,
) -> TeacherAssignment:
    """The map in force for ``scenario_id`` on its current layout (``_read_assignment``)."""
    return _read_assignment(
        scenario_id,
        ignore_pin=ignore_pin,
        incomplete=incomplete,
        release_unteachable=release_unteachable,
    )


def _read_assignment(
    scenario_id: int,
    *,
    ignore_pin: bool = False,
    incomplete: str = "raise",
    release_unteachable: bool = False,
) -> TeacherAssignment:
    """The map in force for ``scenario_id`` on its current layout. Never writes.

    Pinned inside a run (``ignore_pin`` reads what is stored instead). Otherwise:
    the stored engine rows that still hold (eligible, active, within D10/the
    policy cap/the weekly ceiling — every check ignores the layout), pins and
    frozen teachers as fixed load, and the layout-aware greedy closure for the
    sections without a valid row.

    An English section without one complete weekly pattern raises
    ``IncompletePolicyPattern`` (``incomplete="raise"``, every engine). A
    display read (``incomplete="collect"``: the board, the exports, the checks
    a manual edit runs) gets it as ``STATUS_UNKNOWN`` instead, and every other
    section keeps its teacher. One request's memo serves both: a collected map
    re-raises for an engine read.

    ``release_unteachable`` (opt-in, fix plan D-H: only an engine phase passes
    it — ``run_placer``, ``prepare_section_teachers`` rebuild/layout, the
    optimiser's and the stages' map reads) ignores a stored engine row whose
    teacher's teaching-time rules leave no legal week for the course
    (``_validated_rows``). Every other read (the staff reconcile action,
    ``apply_primary_instructor`` without a map, the scenario quality, the
    display) keeps the stored teacher. The memo keeps the released map apart
    only when it differs, and serves it whether or not a plain read came first.
    """
    from core.services.timetable_optimizer_v2 import INCOMPLETE_MODES

    if incomplete not in INCOMPLETE_MODES:
        raise ValueError(f"incomplete must be one of {INCOMPLETE_MODES}, not {incomplete!r}")
    release = release_unteachable
    pinned = None if ignore_pin else current_pin(scenario_id)
    if pinned is not None:
        # A section the run released under this very map reads released (D-B).
        released_here = {
            key: ids for key, (ids, pin) in released_sections(scenario_id).items() if pin is pinned
        }
        return released_view(pinned, released_here) if released_here else pinned
    # An engine read ignores the stored row of a section the run released.
    run_released = _run_released(scenario_id) if release else {}
    released_token = tuple(sorted(run_released.items()))
    cache = _scope_cache(scenario_id)
    fingerprint = None
    if cache is not None:
        fingerprint = _layout_fingerprint(scenario_id)
        if release:
            released = cache.get("assignment_released")
            if (
                released is not None
                and released[0] == fingerprint
                and released[2] == released_token
            ):
                return _in_mode(released[1], incomplete)
        hit = cache.get("assignment")
        if hit is not None and hit[0] == fingerprint and not (release and (hit[2] or run_released)):
            return _in_mode(hit[1], incomplete)
    slots, info = _collect(scenario_id, incomplete=incomplete)
    unteachable = _unteachable_rows(slots, info)
    valid, ignored = _validated_rows(
        slots, info, release_unteachable=release, released=run_released
    )
    filled, added = _closure(slots, valid, released=run_released)
    dropped: dict[str, int] = {}
    if release and unteachable:
        by_key = {s.key: s for s in slots}
        dropped = {
            key: info["engine_rows"][key]
            for key in sorted(unteachable)
            if by_key[key].fixed_kind != STATUS_UNKNOWN
            and by_key[key].is_choice
            and info["engine_rows"][key] in by_key[key].eligible
        }
    report = dict(filled.report)
    report.update(
        engine="read",
        programmes_source=info["programmes_source"],
        pins_orphaned=info["pins_orphaned"],
        non_primary_conflicts=info["non_primary_conflicts"],
        key_collisions=info["key_collisions"],
        stale_rows_ignored=len(ignored),
        ignored_row_keys=ignored,
        closure_keys=added,
    )
    if dropped:
        # The stored ENGINE rows this read ignored for a rule alone, with their
        # teacher: a placer that places such a section records the release, so the
        # stored row is replaced (RR-1). Absent without a rule.
        report["unteachable_rows"] = dropped
    assignment = TeacherAssignment(
        teacher=filled.teacher,
        status=filled.status,
        tbd_reason=filled.tbd_reason,
        kept=frozenset(),
        universe=filled.universe,
        report=report,
        slots=filled.slots,
        incomplete=tuple(info["incomplete"]),
    )
    if cache is not None:
        if release and (unteachable or run_released):
            cache["assignment_released"] = (fingerprint, assignment, released_token)
        else:
            cache["assignment"] = (fingerprint, assignment, unteachable)
    return assignment


def close_on_layout(scenario_id: int, assignment: TeacherAssignment, *, bounds=None):
    """``assignment`` closure-completed on the saved layout (K of 3.1 G5 / 3.3 C7):
    its engine picks are fixed load, and every other section some teacher can
    still take gets one."""
    slots, info = _collect(scenario_id)
    seed = {
        key: teacher
        for key, teacher in assignment.teacher.items()
        if teacher is not None and assignment.status.get(key) == STATUS_ENGINE
    }
    released = _run_released(scenario_id)
    if released:  # a teacher the run released is not kept as a seed (D-B)
        seed = _without_released(seed, released)
    closed, _added = _closure(slots, seed, released=released, bounds=bounds)
    closed.report.update(engine="closure", programmes_source=info["programmes_source"])
    return closed


def propose_layout_assignment(
    scenario_id: int,
    *,
    sections=None,
    current=None,
    bounds=None,
    keep_violations_of=None,
    built_under=None,
) -> TeacherAssignment:
    """The exact assignment on a layout, in memory only.

    ``sections`` is an in-memory layout (a ranked candidate); default the saved
    board. ``current`` anchors stability; ``keep_violations_of`` names the map
    in force whose clashing/over-cap sections are kept (the kept rule).

    With the same-time rule on, a pick that makes more pairs of one course stand at
    one time against the rule than the map the layout was made under
    (``built_under``, else ``keep_violations_of``) gives way to that map, closed on
    the layout: the week is right, only its names would make it wrong.
    """
    slots, info = _collect(scenario_id, sections=sections)
    cur = _current_map(slots, current) if current is not None else None
    kept: set[str] = set()
    released: dict[str, tuple[int, ...]] = {}
    if keep_violations_of is not None:
        in_force = _current_map(slots, keep_violations_of)
        released = _run_released(scenario_id)
        if released:  # the kept rule never keeps a teacher the run released (D-B)
            in_force = _without_released(in_force, released)
        kept = _violating_keys(slots, in_force)
    result = solve_layout_aware(
        slots, current=cur if cur is not None else None, bounds=bounds, kept=kept
    )
    if released:  # a re-pick of a released section passes the week gate (B2-4)
        result = _gate_released(result, released)
    made_under = built_under if built_under is not None else keep_violations_of
    if made_under is not None and is_same_time_teachers_active():
        wrong = _forbidden_same_times(section_facts(result))
        if wrong:
            left = _run_released(scenario_id)
            seed = _without_released(_current_map(slots, made_under), left)
            stay, _added = _closure(slots, seed, released=left, bounds=bounds)
            if _forbidden_same_times(section_facts(stay)) < wrong:
                stay.report.update(engine="same_time_kept", components=0, stages=[])
                result = stay
    result.report.update(
        programmes_source=info["programmes_source"],
        pins_orphaned=info["pins_orphaned"],
        non_primary_conflicts=info["non_primary_conflicts"],
        key_collisions=info["key_collisions"],
    )
    return result


# ── The placer: the free-option rule while it places ─────────────────────

#: Added to the first element of an option's score in ``auto_place_board``
#: when ``PlacerGuard`` ranks it last — above any count of student conflicts.
GUARD_RANK = 10**9


class PlacerGuard:
    """The free-option rule kept while the greedy placer places (spec 3.2).

    The assignment gives a section not placed yet only to a teacher who keeps
    one of its placer options free. The placer then places that teacher's
    sections one at a time, blind to the rule, and could take the option the
    later section needed: on lab scenario 667 (board P_G333, Generate, seed
    4242) the candidate build put instructor 308's three AI124 sections on
    Sunday, Monday and Tuesday, three sessions each, so DS331 S1 — 308's and
    only 308's — had none of its 190 options left; the required-section retry
    placed it with no teacher. :meth:`check` ranks such an option after every
    option that does not do it, and likewise an option of a section still to
    be decided at which none of its eligible teachers could take it. Neither
    is a hard filter: when every option ranks last the best of them is still
    placed (the required-section guarantee) and the section stays to be
    decided, with its reason in the coverage.

    Teaching-time rules: a pending section keeps a LEGAL option of its teacher
    (``Slot.options_for``), and an option of a section still to be decided
    ranks last unless some open teacher may both take and TEACH it
    (``availability``, the placer's own object; an online section is exempt).
    """

    RANK = GUARD_RANK

    def __init__(self, assignment: TeacherAssignment, availability=EMPTY_AVAILABILITY) -> None:
        from core.services.timetable_autoplace import WEEKDAYS

        ledger = _Ledger()
        for slot in assignment.slots:
            teacher = assignment.teacher.get(slot.key)
            if teacher is not None and assignment.status.get(slot.key) in CHARGED:
                ledger.add(slot, teacher)
        self.clash_on, self.cap_on, self.cap = ledger.clash_on, ledger.cap_on, ledger.cap
        self.availability = availability
        self.days = {day: index for index, day in enumerate(WEEKDAYS)}
        #: teacher -> [(placer key, options)] of the sections charged to them
        #: that were not placed when the map was chosen.
        self.pending: dict[int, list[tuple[str, tuple]]] = {
            teacher: [(slot.pr4_key, slot.options_for(teacher)) for slot in slots]
            for teacher, slots in ledger.pending.items()
        }
        #: placer key -> the eligible teachers of a section still to be decided
        #: whom only the layout stops (not D10, not the weekly ceiling).
        self.open: dict[str, tuple[int, ...]] = {}
        for slot in assignment.slots:
            if assignment.status.get(slot.key) != STATUS_TBD:
                continue
            free = tuple(
                t
                for t in slot.eligible
                if ledger.layout_free_blocker(slot, t) is None and slot.has_legal_week(t)
            )
            if free:
                self.open[slot.pr4_key] = free

    def release(self, key: str) -> None:
        """The placer released ``key`` (``course|label``) from its engine teacher
        (fix plan D-B): no teacher keeps an option of it free any more."""
        for teacher, pending in self.pending.items():
            self.pending[teacher] = [(other, options) for other, options in pending if other != key]

    def _meetings(self, option) -> list[tuple[int, int, int]]:
        return [
            (self.days[m["day"].upper()], _minutes(m["start"]), _minutes(m["end"]))
            for m in option
            if m["day"].upper() in self.days
        ]

    def _load(self, schedule, teacher) -> tuple[list, Counter]:
        cells = [
            (self.days[day], start, end)
            for _section, day, start, end in schedule.get(teacher, ())
            if day in self.days
        ]
        return cells, Counter(day for day, _s, _e in cells)

    def _free(self, option, cells, per_day) -> bool:
        """``option`` clears a teacher holding ``cells`` (clash, daily cap)."""
        if self.clash_on and _overlaps(option, cells):
            return False
        return not (
            self.cap_on
            and any(
                per_day[day] + count > self.cap
                for day, count in Counter(d for d, _s, _e in option).items()
            )
        )

    def check(self, key: str, teachers, schedule, *, availability_exempt: bool = False):
        """For the section ``key`` (``course|label``) about to be placed, an
        ``option -> bool`` that is True when the option ranks last, or None when
        nothing is at stake. ``teachers`` are the section's charged teachers
        (none: still to be decided) and ``schedule`` the placer's
        ``instructor_schedule_full`` (teacher -> ``{(key, DAY, start, end)}``).
        ``availability_exempt``: the section is online, so no teaching-time
        rule applies to it."""
        if not (self.clash_on or self.cap_on or self.availability):
            return None
        if teachers:
            at_stake = []
            for teacher in teachers:
                cells, per_day = self._load(schedule, teacher)
                placed = {section for section, *_rest in schedule.get(teacher, ())}
                for other, options in self.pending.get(teacher, ()):
                    if other == key or other in placed:
                        continue
                    # One already without a free option stays as it is: the
                    # placer is not held back to win it a time.
                    if any(self._free(o, cells, per_day) for o in options):
                        at_stake.append((options, cells, per_day))
            if not at_stake:
                return None

            def boxes_a_later_section(option) -> bool:
                mine = self._meetings(option)
                added = Counter(day for day, _s, _e in mine)
                return any(
                    not any(self._free(o, cells + mine, per_day + added) for o in options)
                    for options, cells, per_day in at_stake
                )

            return boxes_a_later_section
        candidates = self.open.get(key)
        if not candidates:
            return None
        loads = [(teacher, *self._load(schedule, teacher)) for teacher in candidates]
        rules = self.availability if not availability_exempt else EMPTY_AVAILABILITY

        def no_teacher_can_take_it(option) -> bool:
            mine = self._meetings(option)
            return not any(
                self._free(mine, cells, per_day)
                and not (rules and meetings_blocked(rules, (teacher,), mine))
                for teacher, cells, per_day in loads
            )

        return no_teacher_can_take_it


# ── Write path ───────────────────────────────────────────────────────────


def _engine_rows_by_key(rows) -> dict[tuple[str, str], tuple[int, int]]:
    """This scenario's engine rows by key, from the rows ``_collect`` read."""
    return {
        (_norm(ck), _norm(label)): (pk, teacher)
        for pk, _scenario, ck, label, teacher, role, source in rows
        if source == SOURCE_ENGINE and role == ROLE_PRIMARY
    }


def _non_engine_primary_keys(rows) -> set[tuple[str, str]]:
    return {
        (_norm(ck), _norm(label))
        for _pk, _scenario, ck, label, _teacher, role, source in rows
        if role == ROLE_PRIMARY and source != SOURCE_ENGINE
    }


def _frozen_row_keys(scenario_id: int) -> set[tuple[str, str]]:
    """Row keys of the teacher-frozen sections, computed at write time (the
    same helper the snapshot restore uses)."""
    from core.services.timetable_board_persistence import _teacher_frozen_row_keys

    return _teacher_frozen_row_keys(scenario_id)


def persist_assignment(
    scenario_id: int,
    assignment: TeacherAssignment,
    *,
    only_missing: bool = False,
    incomplete: str = "raise",
) -> dict[str, Any]:
    """Store the engine's picks as ``source="engine"`` primary rows.

    The map is first closure-completed on the saved layout, so it reads back
    exactly. A full persist replaces every engine row of a non-frozen section;
    ``only_missing`` deletes only the rows the read path ignored and inserts
    only what the closure filled. Pins and frozen sections are never written,
    and neither is an unknown section (``incomplete="collect"``): its row stays.
    """
    return _persist(scenario_id, assignment, only_missing=only_missing, incomplete=incomplete)[1]


def persist_and_read(
    scenario_id: int, assignment: TeacherAssignment
) -> tuple[TeacherAssignment, dict[str, Any]]:
    """Full persist, returning the stored map as the read path will see it on
    this layout (the closure-complete map that was written) without reading
    ``section_instructors`` again."""
    stored, report = _persist(scenario_id, assignment, only_missing=False)
    return stored, report


def _persist(
    scenario_id: int,
    assignment: TeacherAssignment,
    *,
    only_missing: bool,
    incomplete: str = "raise",
) -> tuple[TeacherAssignment, dict[str, Any]]:
    from core.models import SectionInstructor

    with transaction.atomic():
        slots, info = _collect(scenario_id, incomplete=incomplete)
        seed = {
            key: teacher
            for key, teacher in assignment.teacher.items()
            if teacher is not None and assignment.status.get(key) == STATUS_ENGINE
        }
        final, _added = _closure(slots, seed, released=_run_released(scenario_id))
        # An unknown section's row is held, like a frozen one's: never deleted.
        frozen_keys = _frozen_row_keys(scenario_id) | {
            slot.row_key for slot in slots if slot.fixed_kind == STATUS_UNKNOWN
        }
        pinned_keys = _non_engine_primary_keys(info.get("rows", []))
        existing = _engine_rows_by_key(info.get("rows", []))
        if only_missing:
            ignored = {tuple(k) for k in (assignment.report or {}).get("ignored_row_keys", [])}
            doomed = [
                pk
                for key, (pk, _t) in existing.items()
                if key in ignored and key not in frozen_keys
            ]
        else:
            doomed = [pk for key, (pk, _t) in existing.items() if key not in frozen_keys]
        deleted = 0
        if doomed:
            deleted, _ = SectionInstructor.objects.filter(pk__in=doomed).delete()
        kept_rows = {key for key, (pk, _t) in existing.items() if pk not in set(doomed)}
        skipped: list[str] = []
        new_rows = []
        for slot in final.slots:
            teacher = final.teacher.get(slot.key)
            if teacher is None or final.status.get(slot.key) != STATUS_ENGINE:
                continue
            row_key = slot.row_key
            if row_key in frozen_keys:
                continue
            if row_key in pinned_keys:
                skipped.append(slot.key)
                continue
            if row_key in kept_rows:
                continue
            new_rows.append(
                SectionInstructor(
                    scenario_id=scenario_id,
                    course_key=row_key[0],
                    section=row_key[1],
                    instructor_id=teacher,
                    role=ROLE_PRIMARY,
                    source=SOURCE_ENGINE,
                )
            )
        for row in new_rows:
            if row.source != SOURCE_ENGINE or row.role != ROLE_PRIMARY:  # pragma: no cover
                raise ValueError("the engine only ever writes engine primary rows")
        if new_rows:
            SectionInstructor.objects.bulk_create(new_rows, batch_size=500)
    invalidate_scope(scenario_id)
    # The stored map is closure-complete on the real layout: it chose a teacher
    # (or none) for every section the run released (D-B).
    clear_released(scenario_id)
    if skipped:
        logger.warning("One-teacher persist skipped pinned sections %s", skipped[:10])
    stored = TeacherAssignment(
        teacher=final.teacher,
        status=final.status,
        tbd_reason=final.tbd_reason,
        kept=frozenset(
            k for k in assignment.kept if final.teacher.get(k) == assignment.teacher.get(k)
        ),
        universe=final.universe,
        report={
            **final.report,
            "engine": "stored",
            "programmes_source": info.get("programmes_source", ""),
        },
        slots=final.slots,
    )
    return stored, {"written": len(new_rows), "deleted": deleted, "skipped_pinned": skipped}


def _scenario_rows(scenario_id: int) -> list[tuple]:
    from core.models import SectionInstructor, TimetableScenario

    rows = list(
        SectionInstructor.objects.filter(scenario_id=scenario_id).values_list(
            "pk", "scenario_id", "course_key", "section", "instructor_id", "role", "source"
        )
    )
    kept = TimetableScenario.objects.filter(pk=scenario_id, teachers_kept_at__isnull=False)
    return _as_kept(rows, scenario_id) if kept.exists() else rows


def delete_engine_rows(scenario_id: int) -> int:
    """Drop the engine rows of every non-frozen section (a rebuild's first step)."""
    from core.models import SectionInstructor

    frozen_keys = _frozen_row_keys(scenario_id)
    doomed = [
        pk
        for key, (pk, _t) in _engine_rows_by_key(_scenario_rows(scenario_id)).items()
        if key not in frozen_keys
    ]
    deleted = SectionInstructor.objects.filter(pk__in=doomed).delete()[0] if doomed else 0
    invalidate_scope(scenario_id)
    return deleted


def prepare_section_teachers(
    scenario_id: int,
    *,
    phase: str,
    sections=None,
    incomplete: str = "raise",
    release_unteachable: bool = False,
) -> dict[str, Any]:
    """The run hooks (section 3 of the Phase 1 spec).

    ``rebuild``: after the ownership check, keep the previous map, drop the
    engine rows and seed a time-blind map on what survives the reset (the
    locked sections) — ``{"assignment", "previous"}``. ``layout``: re-pick on
    the saved layout, stable against the map in force and keeping its
    violations, persist it and re-write the names. ``ensure``: persist the read
    path's closure for the sections that have no row yet, and name only those.

    ``incomplete`` (``load_assignment``'s) is read by ``ensure`` only: a manual
    edit names its section with ``"collect"`` (an English section elsewhere
    without one complete pattern is left as it is); a run's phases raise.
    ``release_unteachable`` is read by ``ensure`` only: a run (``run_placer``)
    lets it drop a stored row whose teacher's teaching-time rules leave no
    legal week for the course, exactly as the map it places under does; a
    manual create never does (every other stored row stays as it is).
    ``rebuild`` and ``layout`` are engine phases: their reads always release
    (fix plan D-H).
    """
    from core.services.board_ownership import assert_rebuild_ownership
    from core.services.timetable_board_persistence import locked_physical_section_ids

    if phase == "rebuild":
        assert_rebuild_ownership(scenario_id)
        previous = load_assignment(scenario_id, release_unteachable=True)
        delete_engine_rows(scenario_id)
        slots, info = _collect(
            scenario_id, sections=sections, placed_filter=locked_physical_section_ids(scenario_id)
        )
        seed = greedy_assign(slots, current=previous)
        seed.report.update(engine="pre_build", programmes_source=info["programmes_source"])
        written = persist_assignment(scenario_id, seed)
        return {"assignment": seed, "previous": previous, "persist": written}
    if phase == "layout":
        current = load_assignment(scenario_id, release_unteachable=True)
        chosen = propose_layout_assignment(scenario_id, current=current, keep_violations_of=current)
        written = persist_assignment(scenario_id, chosen)
        chosen = load_assignment(scenario_id, release_unteachable=True)
        write_names(scenario_id, chosen)
        return {"assignment": chosen, "previous": current, "persist": written}
    if phase == "ensure":
        current = load_assignment(
            scenario_id, incomplete=incomplete, release_unteachable=release_unteachable
        )
        written = persist_assignment(scenario_id, current, only_missing=True, incomplete=incomplete)
        keys = set((current.report or {}).get("closure_keys") or [])
        write_names(scenario_id, current, only_keys=keys)
        return {"assignment": current, "persist": written}
    raise ValueError(f"unknown phase {phase!r}")


def resolve_released_sections(scenario_id: int, released_rows) -> None:
    """Choose the teacher of the sections a placement just released (RR-1).

    ``released_rows``: the placer's ``instructor_availability["released"]`` rows
    (``{"section": "code|label", "instructor_ids": [...]}``), each a section this
    call newly placed whose stored engine teacher the placement did not charge. Its
    stored row is replaced by another eligible teacher with a legal free option on
    the board just placed, or by none. Only those sections' rows are touched: a
    stored row of an already placed section stays as it is. Nothing happens
    without rows."""
    wanted = {row["section"]: tuple(row.get("instructor_ids") or ()) for row in released_rows or ()}
    if not wanted:
        return
    with availability_scope(scenario_id):
        for section, ids in wanted.items():
            code, _bar, label = section.partition("|")
            record_release(scenario_id, f"{code}_{label}", ids)
        current = load_assignment(scenario_id, release_unteachable=True)
        row_keys = {tuple(s.row_key) for s in current.slots if s.pr4_key in wanted}
        v2_keys = {s.key for s in current.slots if s.pr4_key in wanted}
        report = dict(current.report or {})
        report["ignored_row_keys"] = [
            k for k in report.get("ignored_row_keys", []) if tuple(k) in row_keys
        ]
        scoped = replace(current, report=report)
        persist_assignment(scenario_id, scoped, only_missing=True)
        write_names(scenario_id, current, only_keys=v2_keys)


def run_placer(scenario_id: int, place, *, rebuild: bool):
    """A greedy build with one teacher per section (spec 3.2).

    ``rebuild`` (the board was just cleared): the time-blind pre-build map is
    pinned while ``place()`` runs, then the teachers are re-picked on the board
    it produced, stable against that map. Otherwise (place what is missing and
    keep the rest): the closure is stored before and after ``place()``, which
    runs under the map in force — existing teachers stay.

    The whole build is one teaching-time rule scope (``availability_scope``):
    the rules are read once, and every stage of it (greedy, CP-SAT, annealing)
    sees the same availability.
    """
    with availability_scope(scenario_id):
        if rebuild:
            prepared = prepare_section_teachers(scenario_id, phase="rebuild")
            with pinned_assignment(scenario_id, prepared["assignment"]):
                result = place()
            final = prepare_section_teachers(scenario_id, phase="layout")["assignment"]
        else:
            prepare_section_teachers(scenario_id, phase="ensure")
            with pinned_assignment(
                scenario_id, load_assignment(scenario_id, release_unteachable=True)
            ):
                result = place()
            final = prepare_section_teachers(scenario_id, phase="ensure", release_unteachable=True)[
                "assignment"
            ]
        if isinstance(result, dict) and availability_for(scenario_id):
            # The authoritative count of the persisted board under the map just
            # stored (B2-7); a NEW key, only while a rule binds a teacher.
            from core.services.timetable_instructor_availability_report import (
                attachable,
                scenario_instructor_availability_report,
            )

            result["instructor_availability_report"] = attachable(
                scenario_instructor_availability_report(scenario_id)
            )
    if isinstance(result, dict):
        result["section_teachers"] = {"enabled": True, "final": stage_report(final)}
    return result


def name_new_section(scenario_id: int, term_section, board) -> dict:
    """After a manual create (3.4): store the closure for the sections that have
    no teacher yet — the layout-aware closure picks a teacher with no clash or
    over-cap day when there is one — and name the new section.

    A manual edit: an English section elsewhere in the scenario without one
    complete weekly pattern does not stop it (``incomplete="collect"``); that
    section keeps its stored teacher and its names untouched."""
    from core.services.course_identity import course_display_code
    from core.services.course_instructor_assignment import apply_primary_instructor

    prepared = prepare_section_teachers(scenario_id, phase="ensure", incomplete="collect")
    apply_primary_instructor(
        term_section,
        board.scenario,
        board,
        course_display_code(
            term_section.course_key, term_section.course_code, term_section.course_number
        ),
        assignment=prepared["assignment"],
    )
    return prepared["persist"]


def write_names(scenario_id: int, assignment: TeacherAssignment, *, only_keys=None) -> int:
    """Write each section's own teacher into its meeting rows (5.1).

    Engine and pinned sections get their teacher's name, a TBD section an
    empty name; frozen, unknown-frozen and no-links sections are not touched.
    """
    from core.models import Instructor, TermSectionMeeting

    names = dict(
        Instructor.objects.filter(
            pk__in={t for t in assignment.teacher.values() if t is not None}
        ).values_list("pk", "full_name")
    )
    updated = 0
    for slot in assignment.slots:
        if slot.term_section_id is None or (only_keys is not None and slot.key not in only_keys):
            continue
        status = assignment.status.get(slot.key)
        if status in (STATUS_ENGINE, STATUS_PINNED):
            name = names.get(assignment.teacher[slot.key], "")
        elif status == STATUS_TBD:
            name = ""
        else:
            continue
        if (
            TermSectionMeeting.objects.filter(term_section_id=slot.term_section_id)
            .exclude(instructor=name)
            .update(instructor=name)
        ):
            updated += 1
    return updated


def status_by_term_section_id(
    scenario_id: int,
) -> dict[int, tuple[int | None, str | None, str, str | None]]:
    """``{term_section_id: (teacher_id, teacher_name, status, tbd_reason)}``,
    from the one map in force — what the drawer, the export and the name
    writers show, so they agree with the engine before any reconcile."""
    return {
        ts_id: (
            row["id"],
            row["name"] if row["id"] is not None else None,
            row["status"],
            row["reason"],
        )
        for ts_id, row in section_teacher_display(scenario_id).items()
    }


def section_teacher_display(scenario_id: int) -> dict[int, dict[str, Any]]:
    """``{term_section_id: {"id", "name", "status", "source", "reason"}}`` — the
    drawer's and the export's teacher per placed section, from the one map in
    force (``status_by_term_section_id`` is the same map as tuples).

    ``source`` says where the teacher comes from: the stored row's source for
    ``engine`` and ``pinned`` (``derived`` for a teacher the read path chose
    that no row stores yet), ``owner`` or ``meeting`` for ``frozen``; for
    ``frozen_unknown`` the name is the meeting's free text. ``reason`` is the
    TBD reason, or ``REASON_INCOMPLETE_PATTERN`` for an ``unknown`` section (an
    English section without one complete weekly pattern: a display read never
    raises for it, and every other section keeps its teacher). ``with`` (only with
    the same-time rule on, for a section without a teacher): the labels of the
    sections the rule supposes the same teacher for.
    """
    return section_teacher_view(scenario_id)[0]


def section_teacher_view(scenario_id: int) -> tuple[dict[int, dict[str, Any]], tuple]:
    """``section_teacher_display``'s rows and the unknown sections' errors
    (``IncompletePolicyPattern``: section and boards), from one read — what an
    export needs to print "—" and say why."""
    from core.models import Instructor

    assignment = load_assignment(scenario_id, incomplete="collect")
    holders = holders_of(scenario_id, assignment)
    label_of = {slot.key: slot.label for slot in assignment.slots}
    names = dict(
        Instructor.objects.filter(
            pk__in={t for t in assignment.teacher.values() if t is not None}
        ).values_list("pk", "full_name")
    )
    out: dict[int, dict[str, Any]] = {}
    for slot in assignment.slots:
        if slot.term_section_id is None:
            continue
        teacher = assignment.teacher.get(slot.key)
        status = assignment.status.get(slot.key, STATUS_NO_LINKS)
        name = names.get(teacher) if teacher is not None else None
        source: str | None = None
        if status == STATUS_ENGINE:
            source = SOURCE_ENGINE if slot.stored == teacher else "derived"
        elif status in (STATUS_PINNED, STATUS_FROZEN):
            source = slot.source or status
        elif status == STATUS_FROZEN_UNKNOWN and slot.frozen_name:
            name, source = slot.frozen_name, "meeting"
        out[slot.term_section_id] = {
            "id": teacher,
            "name": name,
            "status": status,
            "source": source,
            "reason": assignment.tbd_reason.get(slot.key),
        }
        if holders is not None and slot.key in holders.mates:
            # Without a teacher: the sections the same supposed teacher has.
            out[slot.term_section_id]["with"] = [label_of[k] for k in holders.mates[slot.key]]
    # Every unknown section, slot or not (a foreign one sharing a local label
    # has none), reads unknown with its reason, never another's teacher.
    for exc in assignment.incomplete:
        if exc.term_section_id is not None:
            out[exc.term_section_id] = {
                "id": None,
                "name": None,
                "status": STATUS_UNKNOWN,
                "source": None,
                "reason": REASON_INCOMPLETE_PATTERN,
            }
    return out, assignment.incomplete


def bridge_section_teachers(
    scenario_id: int, rows: Mapping[tuple[str, str], int | None]
) -> dict | None:
    """The scheduler bridge's entry point: None (nothing touched) unless one
    teacher per section is on. Lets ``scheduler`` stay clear of the classic
    planner's own modules."""
    from core.services.timetable_flags import is_one_teacher_active

    if not is_one_teacher_active():
        return None
    return persist_bridge_assignment(scenario_id, rows)


def persist_bridge_assignment(scenario_id: int, rows: Mapping[tuple[str, str], int | None]) -> dict:
    """Store the scheduler bridge's per-section teachers under the classic rules.

    Touches engine rows of the bridge's own keys only. A row is written when
    its teacher is eligible for the scenario's programmes, keeps within the
    course cap, the weekly ceiling and their own weekly hours (classic nominal
    sessions and credit hours, counting the rows already accepted and every fixed teacher), and the section is neither
    pinned nor frozen. The rest are returned as rejected and left to the read
    path.
    """
    from core.models import SectionInstructor

    keys = {(_norm(ck), _norm(label)) for ck, label in rows}
    with transaction.atomic():
        existing = _engine_rows_by_key(_scenario_rows(scenario_id))
        doomed = [pk for key, (pk, _t) in existing.items() if key in keys]
        if doomed:
            SectionInstructor.objects.filter(pk__in=doomed).delete()
        invalidate_scope(scenario_id)
        slots, _info = _collect(scenario_id)
        by_row = {s.row_key: s for s in slots}
        ledger = _fixed_ledger(slots, {})
        for slot in slots:
            if slot.stored is not None and slot.row_key not in keys and slot.is_choice:
                ledger.add(slot, slot.stored)
        accepted, rejected = [], []
        for (course_key, label), teacher in sorted(
            rows.items(), key=lambda kv: (_norm(kv[0][0]), natural_key(_norm(kv[0][1])))
        ):
            slot = by_row.get((_norm(course_key), _norm(label)))
            reason = None
            if teacher is None:
                continue
            if slot is None:
                reason = "not_a_slot"
            elif not slot.is_choice:
                reason = "pinned_or_frozen" if slot.fixed_kind else "not_eligible"
            elif teacher not in slot.eligible:
                reason = "not_eligible"
            elif ledger.at_cap(slot, teacher):
                reason = "d10"
            elif ledger.over_week(slot, teacher):
                reason = "weekly_ceiling"
            if reason is not None:
                rejected.append(
                    {
                        "course_key": course_key,
                        "label": label,
                        "instructor_id": teacher,
                        "reason": reason,
                    }
                )
                continue
            ledger.add(slot, teacher)
            accepted.append(
                SectionInstructor(
                    scenario_id=scenario_id,
                    course_key=slot.row_key[0],
                    section=slot.row_key[1],
                    instructor_id=teacher,
                    role=ROLE_PRIMARY,
                    source=SOURCE_ENGINE,
                )
            )
        if accepted:
            SectionInstructor.objects.bulk_create(accepted, batch_size=500)
    invalidate_scope(scenario_id)
    return {"written": len(accepted), "deleted": len(doomed), "bridge_rejected": rejected}
