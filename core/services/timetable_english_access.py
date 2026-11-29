"""English access: an intensive English course is never blocked by a co-course's hours.

The rule of ``docs/ENGLISH-ACCESS-DOR.md`` (design H-EA v2, sections A.1-A.7, as
corrected after the phase-1 attack).

Identity
    The English set is every course key whose ``get_course_meeting_policy`` is
    :data:`ENGLISH_INTENSIVE_POLICY`. No course code is named here and no tier is
    read, so the two intensive courses are identical by construction. The two
    *bundles* (AM and PM) are the policy's own weekly patterns.

Classes
    ``occ(σ)`` is the set of bundles a section's meetings touch, on the seating's
    own 5-minute grid: a meeting on a bundle day touches a bundle window when
    their floored slot ranges overlap, half-open, exactly as two
    ``SectionMeeting.mask`` values would (16:00-17:15 touches nothing, and
    08:00-09:02 does not touch AM because its last slot starts at 09:00). Every
    meeting counts, labs and online meetings included, because the seating counts
    them too. Per course the seats fall into four classes, named for the English
    bundle they fit beside:

    ====  ===========  ===========================================
    N     occ = {}     fits beside either English bundle
    A     occ = {PM}   fits beside AM English only
    P     occ = {AM}   fits beside PM English only
    X     occ = both   fits beside no English section
    ====  ===========  ===========================================

    ``Free(C)`` is the set of bundles at least one section of C *with a seat*
    leaves free: a section of 0 seats seats nobody, so it frees nothing. A course
    with no placed section imposes nothing, and neither does a course none of
    whose sections has a seat (it is treated as unplaced in every role).

The measure ``V = Σ_E T(E) + Σ_pairs S(E, C)`` (closed forms in
:func:`t_term`, :func:`english_seat_bound`, :func:`pair_flow` and
:func:`pair_need`; both are exact max flows, see the rule tests). The rule is
``V = 0``. A pair's ``need`` counts EVERY student who needs both courses: a
student blocked by a third course (``F_i = ∅``) cannot be routed, so they stay
in ``need`` and add to ``S``. A pair of the two English courses is counted once,
as the larger of its two orientations (``S(E1, E2)`` routes through E1's
bundles, ``S(E2, E1)`` through E2's), reported under the smaller key. ``B``
(blocked students) and ``capacity_short`` are reported, never part of ``V``.

Unmeasured courses: an English course with a seated section OFF its policy
patterns (not exactly the AM or the PM weekly pattern: one day only, a shifted
window, an extra meeting) is *unmeasured*. Its students could sit in that
section, so ``V`` makes no claim about it: it has no ``T`` and no pair of its
own, it is listed under ``unmeasured`` in the report, and it still counts as a
co-course of the other English course by its occupancy (forward orientation
only). The English pattern rule forbids such sections; only legacy or
hand-made boards carry one.

Monotone: placing a projected section, adding occupancy to a section or placing
English flex seats in a bundle only narrows the flow networks while every
``need`` and ``min(d, cap)`` stays fixed, so ``V`` never falls under narrowing
(pinned by the ledger test: every delta >= 0). Placing an English section off
its patterns makes its course unmeasured and is the one placement that can
lower ``V``. ``V`` is a severity score: ``V > 0`` proves at least one unresolved
request (when a co-course is oversubscribed, that request may be its capacity
loss); a blocked student is counted in ``T`` and in each of their pairs, so
``V`` may exceed the number of students lost.

Pure: no Django, no model, no database and no flag is read at import time or at
call time. The callers read ``TIMETABLE_ENGLISH_ACCESS_RULE``
(``timetable_flags.is_english_access_rule_enabled``).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, NamedTuple

from core.services.timetable_course_policy import (
    ENGLISH_INTENSIVE_POLICY,
    WEEKDAYS,
    get_course_meeting_policy,
    meeting_signature,
)

# ── Bundles, from the policy's own patterns ──────────────────────────────


@dataclass(frozen=True)
class EnglishBundle:
    """One weekly English pattern as a set of half-open ``(day, start, end)`` windows."""

    name: str
    bit: int
    windows: tuple[tuple[str, int, int], ...]


def _bundles_from_policy() -> tuple[EnglishBundle, ...]:
    return tuple(
        EnglishBundle(
            name=pattern.pattern_id.rsplit("_", 1)[-1],
            bit=1 << index,
            windows=tuple(sorted((m.day, m.start_min, m.end_min) for m in pattern.meetings)),
        )
        for index, pattern in enumerate(ENGLISH_INTENSIVE_POLICY.patterns)
    )


ENGLISH_BUNDLES: tuple[EnglishBundle, ...] = _bundles_from_policy()
_BY_NAME = {bundle.name: bundle for bundle in ENGLISH_BUNDLES}
AM_BIT: int = _BY_NAME["AM"].bit
PM_BIT: int = _BY_NAME["PM"].bit
BOTH: int = AM_BIT | PM_BIT

# Section classes by their occupancy mask (see the module docstring).
CLASS_N = 0
CLASS_P = AM_BIT  # touches AM: fits beside PM English
CLASS_A = PM_BIT  # touches PM: fits beside AM English
CLASS_X = BOTH
CLASS_LABELS: dict[int, str] = {CLASS_N: "N", CLASS_A: "A", CLASS_P: "P", CLASS_X: "X"}

# The seating's grid: ``SectionMeeting`` builds its mask from 5-minute slots with
# floored indexes (``start // 5`` up to ``end // 5``), and two meetings clash iff
# their masks share a slot. Occupancy is read on that grid, never in raw minutes.
SLOT_MINUTES = 5


def _slots(start: int, end: int) -> tuple[int, int]:
    """The half-open slot range ``[start // 5, end // 5)`` a meeting occupies."""
    return start // SLOT_MINUTES, end // SLOT_MINUTES


# day code -> ((first slot, end slot, bit), ...): every bundle window on that day.
_WINDOWS_BY_DAY: dict[str, tuple[tuple[int, int, int], ...]] = {}
for _bundle in ENGLISH_BUNDLES:
    for _day, _start, _end in _bundle.windows:
        _WINDOWS_BY_DAY[_day] = (
            *_WINDOWS_BY_DAY.get(_day, ()),
            (*_slots(_start, _end), _bundle.bit),
        )
del _bundle, _day, _start, _end

# Slot reserved for the evaluator's seating effect (design A.6, ``E_time``):
# :func:`english_access_report` leaves it ``None``; :func:`english_access_band`
# fills it.
TIME_UNSEATED_KEY = "time_unseated"

# Greedy rank term (design E.24): 1000 per unit of V, capped at 999 units, so it
# always stays below DAY_RUN_GUARD_RANK (10**6) and every rank above it.
ENGLISH_ACCESS_GUARD_STEP = 1000
ENGLISH_ACCESS_GUARD_MAX_UNITS = 999


# ── Identity and occupancy ───────────────────────────────────────────────


@lru_cache(maxsize=4096)
def is_english_course(course_key: str) -> bool:
    """True iff the course key (``CODE::NAME`` or a bare code) has the English policy."""
    return get_course_meeting_policy(course_key) is ENGLISH_INTENSIVE_POLICY


def _cell(meeting: Any) -> tuple[str, int, int]:
    day = getattr(meeting, "day", None)
    if isinstance(day, int) and hasattr(meeting, "start_min"):  # SectionMeeting fast path
        return (
            WEEKDAYS[day] if 0 <= day < len(WEEKDAYS) else "",
            meeting.start_min,
            meeting.end_min,
        )
    return meeting_signature(meeting)


def occ_class(meetings: Iterable[Any]) -> int:
    """The bundles ``meetings`` touch, as a 2-bit mask (:data:`CLASS_LABELS`).

    On the seating's 5-minute grid, half-open: a meeting touches a window on the
    same day iff their slot ranges ``[start // 5, end // 5)`` overlap, which is
    exactly when the two ``SectionMeeting.mask`` values would share a bit.
    Accepts ``SectionMeeting`` objects (day index, SUN = 0) and the workspace's
    ``{"day", "start", "end"}`` rows.
    """
    mask = 0
    for meeting in meetings:
        day, start, end = _cell(meeting)
        windows = _WINDOWS_BY_DAY.get(day)
        if not windows:
            continue
        first, stop = _slots(start, end)
        for w_first, w_stop, bit in windows:
            if max(first, w_first) < min(stop, w_stop):
                mask |= bit
    return mask


_PATTERN_CELLS: dict[frozenset[tuple[str, int, int]], int] = {
    frozenset(bundle.windows): bundle.bit for bundle in ENGLISH_BUNDLES
}


def english_pattern_bundle(meetings: Iterable[Any]) -> int | None:
    """The bundle bit whose policy pattern ``meetings`` follow exactly, else ``None``.

    Exact minutes, as the English pattern rule (``CourseMeetingPolicy.pattern_for``)
    compares them; a meeting repeated by a section's copies on several boards
    counts once.
    """
    try:
        cells = frozenset(_cell(meeting) for meeting in meetings)
    except (AttributeError, IndexError, TypeError, ValueError):
        return None
    return _PATTERN_CELLS.get(cells)


def free_bundles(cls: int) -> int:
    """The bundles a section of class ``cls`` leaves free."""
    return BOTH & ~cls


def _meetings_overlap(a: Iterable[Any], b: Iterable[Any]) -> bool:
    """True iff two meeting lists share a slot of the 5-minute grid on some day."""
    cells_b = []
    for meeting in b:
        day, start, end = _cell(meeting)
        cells_b.append((day, *_slots(start, end)))
    for meeting in a:
        day, start, end = _cell(meeting)
        first, stop = _slots(start, end)
        for b_day, b_first, b_stop in cells_b:
            if b_day == day and max(first, b_first) < min(stop, b_stop):
                return True
    return False


# ── Closed forms (design A.4-A.5) ────────────────────────────────────────
# ``flex`` is the ledger's projection: seats of English sections not placed yet,
# which may sit in either bundle. It is 0 on a real board, where every form is
# exactly the design's.


def english_seat_bound(
    n_am: int, n_pm: int, n_both: int, cap_am: int, cap_pm: int, flex: int = 0
) -> int:
    """``seat_E``: the most students of E that E's bundles can seat (2-bundle max flow).

    ``n_am``/``n_pm``/``n_both`` count E's students whose free English bundles
    ``F_i`` are {AM}, {PM} and both.
    """
    return min(
        n_am + n_pm + n_both,
        n_pm + n_both + cap_am + flex,
        n_am + n_both + cap_pm + flex,
        cap_am + cap_pm + flex,
    )


def t_term(
    demand: int, n_am: int, n_pm: int, n_both: int, cap_am: int, cap_pm: int, flex: int = 0
) -> int:
    """``T(E) = min(d_E, cap_E) - seat_E``: never counts pure capacity."""
    return min(demand, cap_am + cap_pm + flex) - english_seat_bound(
        n_am, n_pm, n_both, cap_am, cap_pm, flex
    )


def pair_flow(
    s_am: int,
    s_pm: int,
    s_both: int,
    cap_am: int,
    cap_pm: int,
    n: int,
    a: int,
    p: int,
    flex: int = 0,
) -> int:
    """The most shared students seated in E and in C at once (exact max flow).

    Only students with a free English bundle can be routed (a blocked student has
    no flow class). ``alpha`` is the flow through AM English (beside N or A seats
    of C), ``pi`` through PM English (beside N or P); N seats are shared by both.
    """
    alpha = min(cap_am + flex, n + a, s_am + s_both)
    pi = min(cap_pm + flex, n + p, s_pm + s_both)
    return min(alpha + pi, n + a + p, s_am + s_pm + s_both, cap_am + cap_pm + flex)


def pair_need(
    shared: int, cap_am: int, cap_pm: int, n: int, a: int, p: int, x: int, flex: int = 0
) -> int:
    """What the pair could seat with no time conflict: capacity only.

    ``shared`` is every student who needs both courses, blocked ones included.
    """
    return min(shared, cap_am + cap_pm + flex, n + a + p + x)


def pair_shortfall(
    s_am: int,
    s_pm: int,
    s_both: int,
    cap_am: int,
    cap_pm: int,
    n: int,
    a: int,
    p: int,
    x: int,
    flex: int = 0,
    blocked: int = 0,
) -> int:
    """``S(E, C) = need - flow``, always >= 0.

    ``blocked`` counts the shared students with ``F_i = ∅``: they are in
    ``need`` (they need both courses) but cannot be routed, so they add to ``S``.
    """
    shared = s_am + s_pm + s_both + blocked
    return pair_need(shared, cap_am, cap_pm, n, a, p, x, flex) - pair_flow(
        s_am, s_pm, s_both, cap_am, cap_pm, n, a, p, flex
    )


def english_access_guard_rank(delta: int) -> int:
    """The greedy's rank term for an option's ledger delta (design E.24).

    ``1000 * min(max(delta, 0), 999)``: a delta is floored at 0 defensively (the
    ledger's deltas are >= 0 under narrowing, but a rank must never reward an
    option), and capped so the term stays below ``DAY_RUN_GUARD_RANK`` (10**6),
    the teacher guard (10**9) and availability (10**12).
    """
    units = min(max(int(delta), 0), ENGLISH_ACCESS_GUARD_MAX_UNITS)
    return ENGLISH_ACCESS_GUARD_STEP * units


# ── Demand ───────────────────────────────────────────────────────────────


def demand_course_key(value: object) -> str:
    """A demand row's course key, exactly as the seating matches it.

    Identical to ``timetable_demand._course_key`` (strip only): the seating
    looks a recommended course up by exact equality with
    ``SectionState.course_code`` (``ts.course_key or ts.course_code``), and the
    profiles' ``recommended_courses`` are these stripped keys.
    """
    return str(value or "").strip()


def _field(row: Any, name: str) -> Any:
    return row.get(name) if isinstance(row, Mapping) else getattr(row, name, None)


class EnglishDemand:
    """Student -> the set of course keys the student needs (read-only).

    Build it with :meth:`from_profiles` (the evaluator's ``StudentProfile`` map),
    :meth:`from_demand_rows` (``load_scenario_course_demands`` rows) or
    :meth:`from_mapping` (plain ``{student: keys}``). Student ids are strings, as
    the profile map keys them.
    """

    __slots__ = ("_courses", "_students")

    def __init__(self, courses_by_student: Mapping[Any, Iterable[str]] | None = None) -> None:
        courses: dict[str, frozenset[str]] = {}
        for sid, keys in (courses_by_student or {}).items():
            wanted = frozenset(k for k in keys if k)
            if wanted:
                sid = str(sid)
                courses[sid] = courses.get(sid, frozenset()) | wanted
        students: dict[str, list[str]] = {}
        for sid in sorted(courses):
            for course in courses[sid]:
                students.setdefault(course, []).append(sid)
        self._courses = courses
        self._students = {course: tuple(sids) for course, sids in students.items()}

    @classmethod
    def from_profiles(cls, profiles: Mapping[str, Any]) -> EnglishDemand:
        """From ``{sid: StudentProfile}``; ``recommended_courses`` taken verbatim.

        One-entry identity cache: the same profiles object (``is``) returns the
        same demand, so an evaluator called thousands of times per run indexes it
        once. Profile maps are built once per run and never mutated.
        """
        cached = _PROFILES_CACHE[0]
        if cached is not None and cached[0] is profiles:
            return cached[1]
        demand = cls({sid: profile.recommended_courses for sid, profile in profiles.items()})
        _PROFILES_CACHE[0] = (profiles, demand)
        return demand

    @classmethod
    def from_demand_rows(cls, rows: Iterable[Any]) -> EnglishDemand:
        """From ``StudentCourseDemand`` rows (or mappings with ``student_id``/``course_key``)."""
        grouped: dict[str, set[str]] = {}
        for row in rows:
            key = demand_course_key(_field(row, "course_key"))
            if key:
                grouped.setdefault(str(_field(row, "student_id")), set()).add(key)
        return cls(grouped)

    @classmethod
    def from_mapping(cls, mapping: Mapping[Any, Iterable[object]]) -> EnglishDemand:
        """From ``{student: course keys}``; each key normalised by :func:`demand_course_key`."""
        return cls({sid: {demand_course_key(k) for k in keys} for sid, keys in mapping.items()})

    def courses_of(self, student_id: str) -> frozenset[str]:
        return self._courses.get(str(student_id), frozenset())

    def students_of(self, course_key: str) -> tuple[str, ...]:
        return self._students.get(course_key, ())

    def demand_of(self, course_key: str) -> int:
        return len(self._students.get(course_key, ()))

    @property
    def courses(self) -> frozenset[str]:
        return frozenset(self._students)

    def as_dict(self) -> dict[str, list[str]]:
        return {sid: sorted(keys) for sid, keys in sorted(self._courses.items())}

    def __len__(self) -> int:
        return len(self._courses)

    def __eq__(self, other: object) -> bool:
        return isinstance(other, EnglishDemand) and self._courses == other._courses

    __hash__ = None  # type: ignore[assignment]


_PROFILES_CACHE: list[tuple[Any, EnglishDemand] | None] = [None]
EMPTY_DEMAND = EnglishDemand()


def as_english_demand(demand: Any) -> EnglishDemand:
    """An :class:`EnglishDemand` from a demand, a profile map, a plain mapping or ``None``."""
    if isinstance(demand, EnglishDemand):
        return demand
    if not demand:
        return EMPTY_DEMAND
    if isinstance(demand, Mapping):
        first = next(iter(demand.values()))
        if hasattr(first, "recommended_courses"):
            return EnglishDemand.from_profiles(demand)
        return EnglishDemand.from_mapping(demand)
    return EnglishDemand.from_demand_rows(demand)


# ── Course facts ─────────────────────────────────────────────────────────


class _Facts(NamedTuple):
    """What one course contributes: placed seats by class, projected seats, Free."""

    free: int
    placed: tuple[int, int, int, int]  # seats by occupancy mask
    projected: int  # seats of planned sections not placed yet (ledger only)

    def classes(self) -> tuple[int, int, int, int]:
        """``(N, A, P, X)`` in the co-course role; a projected section is an N section."""
        placed = self.placed
        return placed[CLASS_N] + self.projected, placed[CLASS_A], placed[CLASS_P], placed[CLASS_X]

    def english_caps(self) -> tuple[int, int, int]:
        """``(cap_AM, cap_PM, flex)`` in the English role."""
        return self.placed[CLASS_P], self.placed[CLASS_A], self.projected


def _facts(seats: list[int], projected_seats: int) -> _Facts | None:
    """A course's facts; ``None`` when no section of it (placed or planned) has a seat.

    ``Free`` comes only from seats: a 0-seat section frees no bundle, and a course
    with no seat at all imposes nothing, exactly like a course with no section.
    A projected (planned, unplaced) seat counts as an N seat, which frees both.
    """
    if projected_seats <= 0 and not any(seats):
        return None
    free = BOTH if projected_seats > 0 else 0
    for cls in range(4):
        if seats[cls] > 0:
            free |= BOTH & ~cls
    return _Facts(free, (seats[0], seats[1], seats[2], seats[3]), projected_seats)


def _iter_sections(sections_by_id: Mapping[str, Any] | Iterable[Any]) -> Iterable[Any]:
    return sections_by_id.values() if isinstance(sections_by_id, Mapping) else sections_by_id


def _facts_of(rows: Iterable[tuple[str, int, int]]) -> dict[str, _Facts]:
    """``{course: facts}`` from ``(course, class, seats)`` rows of placed sections."""
    seats: dict[str, list[int]] = {}
    for course, cls, n in rows:
        if course not in seats:
            seats[course] = [0, 0, 0, 0]
        seats[course][cls] += n
    out = {}
    for course, by_class in seats.items():
        facts = _facts(by_class, 0)
        if facts is not None:
            out[course] = facts
    return out


def _placed_meetings(sections: Iterable[Any], meetings_by_id: Mapping[str, Any] | None = None):
    """``(section, meetings)`` of every PLACED section, ``meetings_by_id`` overriding.

    A section with no meeting is not on the board (a repair that unplaced every
    meeting of it leaves such a state behind), so it is no section at all here:
    it neither seats nor frees nor blocks anyone.
    """
    for sec in sections:
        meetings = sec.meetings
        if meetings_by_id is not None and sec.section_id in meetings_by_id:
            meetings = meetings_by_id[sec.section_id]
        if meetings:
            yield sec, meetings


def _section_rows(sections: Iterable[Any], meetings_by_id: Mapping[str, Any] | None = None):
    for sec, meetings in _placed_meetings(sections, meetings_by_id):
        yield sec.course_code, occ_class(meetings), sec.max_capacity


def placed_section_count(sections_by_id: Mapping[str, Any] | Iterable[Any]) -> int:
    """The number of placed sections (with at least one meeting) on a board."""
    return sum(1 for _placed in _placed_meetings(_iter_sections(sections_by_id)))


def _is_off_pattern(course: str, meetings: Iterable[Any], seats: int) -> bool:
    """A seated English section whose meetings are not one of the policy patterns."""
    return seats > 0 and is_english_course(course) and english_pattern_bundle(meetings) is None


def _off_pattern(
    sections: Iterable[Any], meetings_by_id: Mapping[str, Any] | None = None
) -> dict[str, list[str]]:
    """``{English course: sorted ids of its seated off-pattern sections}``."""
    out: dict[str, list[str]] = {}
    for sec, meetings in _placed_meetings(sections, meetings_by_id):
        if _is_off_pattern(sec.course_code, meetings, sec.max_capacity):
            out.setdefault(sec.course_code, []).append(sec.section_id)
    return {course: sorted(ids) for course, ids in out.items()}


_Lookup = Callable[[str], "_Facts | None"]


def _overlay(facts: Mapping[str, _Facts], override: Mapping[str, _Facts | None] | None) -> _Lookup:
    if not override:
        return facts.get
    return lambda course: override[course] if course in override else facts.get(course)


# ── The terms of one English course ──────────────────────────────────────


class _Counts(NamedTuple):
    cap_am: int
    cap_pm: int
    flex: int
    free_students: list[int]  # by F_i mask: [blocked, AM only, PM only, both]
    pairs: dict[str, list[int]]  # co-course -> shared students by F_i mask


def _open_bundles(facts_e: _Facts) -> int:
    """``O_E``: the bundles with an English seat (a projected seat may sit in either)."""
    cap_am, cap_pm, flex = facts_e.english_caps()
    return (AM_BIT if cap_am + flex > 0 else 0) | (PM_BIT if cap_pm + flex > 0 else 0)


def _free_mask(
    english: str, open_e: int, sid: str, lookup: _Lookup, demand: EnglishDemand
) -> tuple[int, list[str]]:
    """``F_i = O_E ∩ G_i`` of one student, and the student's placed other courses."""
    g = BOTH
    others = []
    for course in demand.courses_of(sid):
        if course == english:
            continue
        facts_c = lookup(course)
        if facts_c is None:  # no section with a seat: imposes nothing
            continue
        g &= facts_c.free
        others.append(course)
    return open_e & g, others


def _count(english: str, facts_e: _Facts, lookup: _Lookup, demand: EnglishDemand) -> _Counts:
    """E's students by ``F_i``, and per placed co-course the shared students by ``F_i``.

    Every co-course is listed, English ones included; which orientation of the
    English pair is counted where is decided by the callers.
    """
    cap_am, cap_pm, flex = facts_e.english_caps()
    open_e = _open_bundles(facts_e)
    n = [0, 0, 0, 0]
    pairs: dict[str, list[int]] = {}
    for sid in demand.students_of(english):
        f, others = _free_mask(english, open_e, sid, lookup, demand)
        n[f] += 1
        for course in others:
            shared = pairs.get(course)
            if shared is None:
                shared = pairs[course] = [0, 0, 0, 0]
            shared[f] += 1
    return _Counts(cap_am, cap_pm, flex, n, pairs)


def _shared_counts(
    english: str, facts_e: _Facts, course: str, lookup: _Lookup, demand: EnglishDemand
) -> list[int]:
    """The students of ``english`` who also need ``course``, by ``F_i`` in E's role."""
    open_e = _open_bundles(facts_e)
    s = [0, 0, 0, 0]
    for sid in demand.students_of(english):
        if course in demand.courses_of(sid):
            f, _others = _free_mask(english, open_e, sid, lookup, demand)
            s[f] += 1
    return s


def _shortfall(s: list[int], caps: tuple[int, int, int], classes: tuple[int, int, int, int]) -> int:
    cap_am, cap_pm, flex = caps
    c_n, c_a, c_p, c_x = classes
    return pair_shortfall(
        s[AM_BIT], s[PM_BIT], s[BOTH], cap_am, cap_pm, c_n, c_a, c_p, c_x, flex, blocked=s[0]
    )


def _reverse_shortfall(english: str, partner: str, lookup: _Lookup, demand: EnglishDemand) -> int:
    """``S(partner, english)``: the English pair routed through the partner's bundles."""
    facts_p = lookup(partner)
    facts_e = lookup(english)
    if facts_p is None or facts_e is None:
        return 0
    s = _shared_counts(partner, facts_p, english, lookup, demand)
    return _shortfall(s, facts_p.english_caps(), facts_e.classes())


def _english_term(
    english: str,
    lookup: _Lookup,
    demand: EnglishDemand,
    unmeasured: frozenset[str] | set[str] = frozenset(),
) -> int:
    """``T(E) + Σ S(E, C)`` over the pairs counted under E.

    The English pair is counted under the smaller key as
    ``max(S(E1, E2), S(E2, E1))``, so ``V`` never depends on which intensive
    course is called which. An unmeasured English course (an off-pattern
    section) has no term; beside it the other English course counts the forward
    orientation only, whatever the keys' order.
    """
    if english in unmeasured:
        return 0
    facts_e = lookup(english)
    if facts_e is None:
        return 0
    counts = _count(english, facts_e, lookup, demand)
    cap_am, cap_pm, flex, n, pairs = counts
    caps = (cap_am, cap_pm, flex)
    total = t_term(demand.demand_of(english), n[AM_BIT], n[PM_BIT], n[BOTH], cap_am, cap_pm, flex)
    for course, s in pairs.items():
        facts_c = lookup(course)
        if facts_c is None:  # _count lists placed co-courses only
            continue
        if is_english_course(course) and course not in unmeasured:
            if course < english:
                continue  # counted under the smaller key
            total += max(
                _shortfall(s, caps, facts_c.classes()),
                _reverse_shortfall(english, course, lookup, demand),
            )
        else:
            total += _shortfall(s, caps, facts_c.classes())
    return total


def _english_courses(
    facts: Mapping[str, _Facts | None], unmeasured: frozenset[str] | set[str] = frozenset()
) -> list[str]:
    return sorted(
        course
        for course, f in facts.items()
        if f is not None and is_english_course(course) and course not in unmeasured
    )


# ── Whole board ──────────────────────────────────────────────────────────


def english_access_violations(
    sections_by_id: Mapping[str, Any] | Iterable[Any], demand: Any
) -> int:
    """``V`` of a board of ``SectionState``-like sections (0 with no demand)."""
    demand = as_english_demand(demand)
    if not demand:
        return 0
    sections = list(_iter_sections(sections_by_id))
    facts = _facts_of(_section_rows(sections))
    unmeasured = frozenset(_off_pattern(sections))
    lookup = facts.get
    return sum(
        _english_term(e, lookup, demand, unmeasured) for e in _english_courses(facts, unmeasured)
    )


def _binding_sections(
    ids_by_class: Mapping[int, list[str]],
    s: list[int],
    caps: tuple[int, int, int],
    classes: tuple[int, int, int, int],
) -> list[str]:
    """The co-course sections whose class caps the pair flow, plus every X section.

    ``alpha`` capped by ``N+A`` (strictly below the English and student bounds)
    names the P sections (they hold AM); ``pi`` capped by ``N+P`` names the A
    sections (they hold PM). Only sections with a seat are named.
    """
    cap_am, cap_pm, flex = caps
    c_n, c_a, c_p, _c_x = classes
    binding: list[str] = []
    if c_n + c_a < min(cap_am + flex, s[AM_BIT] + s[BOTH]):
        binding += ids_by_class.get(CLASS_P, [])
    if c_n + c_p < min(cap_pm + flex, s[PM_BIT] + s[BOTH]):
        binding += ids_by_class.get(CLASS_A, [])
    binding += ids_by_class.get(CLASS_X, [])
    return sorted(binding)


def _pair_row(
    english: str,
    course: str,
    s: list[int],
    caps: tuple[int, int, int],
    classes: tuple[int, int, int, int],
    ids_by_class: Mapping[int, list[str]],
) -> dict[str, Any]:
    """One orientation of a pair: E's bundles, C's classes."""
    cap_am, cap_pm, flex = caps
    c_n, c_a, c_p, c_x = classes
    shared = s[0] + s[AM_BIT] + s[PM_BIT] + s[BOTH]
    need = pair_need(shared, cap_am, cap_pm, c_n, c_a, c_p, c_x, flex)
    flow = pair_flow(s[AM_BIT], s[PM_BIT], s[BOTH], cap_am, cap_pm, c_n, c_a, c_p, flex)
    return {
        "english": english,
        "course": course,
        "co_course": course,
        "shared": shared,
        "need": need,
        "flow": flow,
        "shortfall": need - flow,
        "classes": {"N": c_n, "A": c_a, "P": c_p, "X": c_x},
        "students": {"AM": s[AM_BIT], "PM": s[PM_BIT], "both": s[BOTH], "blocked": s[0]},
        "binding_sections": _binding_sections(ids_by_class, s, caps, classes),
    }


def english_access_report(
    sections_by_id: Mapping[str, Any] | Iterable[Any], demand: Any
) -> dict[str, Any]:
    """The rule's measure and its explanation (JSON-ready).

    ``{"violations": V, "blocked_students": B, "time_unseated": None,
    "by_course": {E: {...}}, "pairs": [...], "capacity_short": {E: n}}``.
    ``pairs`` lists only the pairs with a shortfall, largest first; each has
    ``english``, ``course``, ``co_course`` (the course whose sections ``classes``
    and ``binding_sections`` describe), ``shared`` (every student needing both,
    blocked ones included), ``need``, ``flow``, ``shortfall``, ``classes`` (the
    co-course's N/A/P/X seats), ``students`` (the shared students by free
    bundles, with ``blocked``) and ``binding_sections``.

    The English pair is one entry under the smaller key (``english`` < ``course``)
    with ``shortfall = max`` of its two orientations. Its numbers are those of the
    orientation that attains the max (the smaller key's on a tie), named by
    ``orientation`` (the English course whose bundles carry them; ``co_course``
    is then the other one); both orientations are under ``orientations``.
    ``unmeasured`` maps an English course with a seated off-pattern section to
    ``{"reason": "off_pattern", "sections": [...], "seats": n}``; such a course
    has no ``by_course`` entry, no pair of its own and no ``capacity_short``.
    ``time_unseated`` is the slot :func:`english_access_band` fills with ``E_time``.
    """
    demand = as_english_demand(demand)
    sections = list(_iter_sections(sections_by_id))
    placed = [sec for sec, _meetings in _placed_meetings(sections)]
    rows = list(_section_rows(placed))
    facts = _facts_of(rows)
    ids: dict[str, dict[int, list[str]]] = {}
    seats_by_id: dict[str, int] = {}
    for sec, (course, cls, seats) in zip(placed, rows, strict=True):
        seats_by_id[sec.section_id] = seats
        if seats > 0:
            ids.setdefault(course, {}).setdefault(cls, []).append(sec.section_id)
    off = {course: off_ids for course, off_ids in _off_pattern(sections).items() if course in facts}
    unmeasured = frozenset(off)
    lookup = facts.get

    violations = 0
    blocked = 0
    by_course: dict[str, dict[str, Any]] = {}
    capacity_short: dict[str, int] = {}
    pairs_out: list[dict[str, Any]] = []
    for english in _english_courses(facts, unmeasured):
        facts_e = facts[english]
        counts = _count(english, facts_e, lookup, demand)
        cap_am, cap_pm, flex, n, pairs = counts
        caps = (cap_am, cap_pm, flex)
        d = demand.demand_of(english)
        seat = english_seat_bound(n[AM_BIT], n[PM_BIT], n[BOTH], cap_am, cap_pm, flex)
        t = t_term(d, n[AM_BIT], n[PM_BIT], n[BOTH], cap_am, cap_pm, flex)
        pair_total = 0
        for course in sorted(pairs):
            symmetric = is_english_course(course) and course not in unmeasured
            if symmetric and course < english:
                continue  # the English pair is counted under the smaller key
            facts_c = facts[course]
            row = _pair_row(
                english, course, pairs[course], caps, facts_c.classes(), ids.get(course, {})
            )
            if symmetric:
                s_rev = _shared_counts(course, facts_c, english, lookup, demand)
                reverse = _pair_row(
                    course,
                    english,
                    s_rev,
                    facts_c.english_caps(),
                    facts_e.classes(),
                    ids.get(english, {}),
                )
                chosen = row if row["shortfall"] >= reverse["shortfall"] else reverse
                row = {
                    **chosen,
                    "english": english,
                    "course": course,
                    "orientation": chosen["english"],
                    "orientations": [row, reverse],
                }
            if row["shortfall"] <= 0:
                continue
            pair_total += row["shortfall"]
            pairs_out.append(row)
        short = max(0, d - (cap_am + cap_pm + flex))
        violations += t + pair_total
        blocked += n[0]
        capacity_short[english] = short
        by_course[english] = {
            "demand": d,
            "seats": {"AM": cap_am, "PM": cap_pm},
            "free_students": {"AM": n[AM_BIT], "PM": n[PM_BIT], "both": n[BOTH]},
            "blocked": n[0],
            "seat_bound": seat,
            "unseated": t,
            "pair_shortfall": pair_total,
            "violations": t + pair_total,
            "capacity_short": short,
        }
    pairs_out.sort(key=lambda row: (-row["shortfall"], row["english"], row["course"]))
    return {
        "violations": violations,
        "blocked_students": blocked,
        TIME_UNSEATED_KEY: None,
        "by_course": by_course,
        "pairs": pairs_out,
        "capacity_short": capacity_short,
        "unmeasured": {
            course: {
                "reason": "off_pattern",
                "sections": off_ids,
                "seats": sum(seats_by_id[sid] for sid in off_ids),
            }
            for course, off_ids in sorted(off.items())
        },
    }


# ── The seating effect (design A.6) ──────────────────────────────────────

#: The seating's reasons that mean "a time clash is in the way" (``_diagnose``):
#: every section clashes, or the ones that do not clash are full or in reserve.
_TIME_REASONS = frozenset({"all_clash", "mixed_blockers"})


def english_time_unseated(
    states: Mapping[str, Any], sections_by_id: Mapping[str, Any] | Iterable[Any]
) -> int:
    """``E_time``: (student, course) requests the seating lost to English hours.

    Counts (a) every (student, English course) pair left unresolved with reason
    ``all_clash`` or ``mixed_blockers``, and (b) every (student, C) pair where the
    student sits in an English section ``e``, C is unresolved with reason
    ``all_clash`` or ``mixed_blockers`` (some sections clash, the others are full:
    the incident's STAT103, S1 full and S2 in the English hours) and some section
    of C overlaps ``e`` on the seating's 5-minute grid. Capacity losses (``full``, ``reserve_only``, ``no_sections``) never
    count. ``states`` are ``StudentAssignmentState``-like (``assigned_sections``
    course -> section id, ``unresolved_courses`` course -> ``UnresolvedReason``).
    """
    sections = (
        sections_by_id
        if isinstance(sections_by_id, Mapping)
        else {sec.section_id: sec for sec in sections_by_id}
    )
    by_course: dict[str, list[Any]] | None = None
    total = 0
    for state in states.values():
        unresolved = state.unresolved_courses
        if not unresolved:
            continue
        seated: list[Any] | None = None
        for course, why in unresolved.items():
            reason = getattr(why, "reason", why)
            if is_english_course(course):
                if reason in _TIME_REASONS:
                    total += 1
                continue
            if reason not in _TIME_REASONS:
                continue
            if seated is None:
                seated = [
                    sections[sid]
                    for seated_course, sid in state.assigned_sections.items()
                    if is_english_course(seated_course) and sid in sections
                ]
            if not seated:
                continue
            if by_course is None:
                by_course = {}
                for sec in sections.values():
                    by_course.setdefault(sec.course_code, []).append(sec)
            if any(
                _meetings_overlap(sec.meetings, e.meetings)
                for sec in by_course.get(course, ())
                for e in seated
            ):
                total += 1
    return total


def english_access_band(
    sections_by_id: Mapping[str, Any] | Iterable[Any],
    demand: Any,
    states: Mapping[str, Any],
) -> dict[str, Any]:
    """The evaluator's side band (design C.12), JSON-ready.

    ``{violations: V, blocked_students: B, time_unseated: E_time, by_course,
    pairs, capacity_short, unmeasured, placed_sections}``: the board's
    :func:`english_access_report` with ``E_time`` (:func:`english_time_unseated`)
    and the number of placed sections filled in. Never part of a score. The
    relations read ``placed_sections`` so that V never rewards a board that
    places fewer sections (a dropped blocking section lowers V).
    """
    report = english_access_report(sections_by_id, demand)
    report[TIME_UNSEATED_KEY] = english_time_unseated(states, sections_by_id)
    report["placed_sections"] = placed_section_count(sections_by_id)
    return report


# ── Delta form ───────────────────────────────────────────────────────────


def _touches(english: str, courses: set[str], demand: EnglishDemand) -> bool:
    if english in courses:
        return True
    return any(
        not courses.isdisjoint(demand.courses_of(sid)) for sid in demand.students_of(english)
    )


def english_access_delta(
    sections_by_id: Mapping[str, Any],
    demand: Any,
    before_meetings_by_id: Mapping[str, Iterable[Any]],
) -> int:
    """``V(after) - V(before)`` of a move, recomputing only the affected terms.

    ``sections_by_id`` is the moved board; ``before_meetings_by_id`` maps each
    moved section id to its meetings before the move. Only the English courses
    that are moved or share a student with a moved course are re-evaluated (the
    English pair's reverse orientation involves only students of both courses,
    so it is reached the same way), and a move that keeps every moved section's
    class costs nothing.
    """
    demand = as_english_demand(demand)
    if not demand or not before_meetings_by_id:
        return 0
    sections = list(_iter_sections(sections_by_id))
    moved = [sec for sec in sections if sec.section_id in before_meetings_by_id]
    if all(
        bool(sec.meetings) == bool(before_meetings_by_id[sec.section_id])  # placed or not
        and occ_class(sec.meetings) == occ_class(before_meetings_by_id[sec.section_id])
        and _is_off_pattern(sec.course_code, sec.meetings, sec.max_capacity)
        == _is_off_pattern(sec.course_code, before_meetings_by_id[sec.section_id], sec.max_capacity)
        for sec in moved
    ):
        return 0
    moved_courses = {sec.course_code for sec in moved}
    after = _facts_of(_section_rows(sections))
    before = _facts_of(
        _section_rows(
            (sec for sec in sections if sec.course_code in moved_courses), before_meetings_by_id
        )
    )
    unmeasured_after = frozenset(_off_pattern(sections))
    unmeasured_before = frozenset(_off_pattern(sections, before_meetings_by_id))
    after_lookup = after.get
    before_lookup = _overlay(after, before)
    return sum(
        _english_term(e, after_lookup, demand, unmeasured_after)
        - _english_term(e, before_lookup, demand, unmeasured_before)
        for e in _english_courses(after)
        if _touches(e, moved_courses, demand)
    )


# ── The greedy's incremental ledger ──────────────────────────────────────


def _projected_facts(
    placed: Iterable[tuple[str, int, int]], unplaced: Mapping[str, Iterable[int]]
) -> dict[str, _Facts]:
    seats: dict[str, list[int]] = {}
    for course, cls, n in placed:
        seats.setdefault(course, [0, 0, 0, 0])[cls] += n
    projected = {course: sum(blocks) for course, blocks in unplaced.items()}
    facts: dict[str, _Facts] = {}
    for course in set(seats) | set(projected):
        course_facts = _facts(seats.get(course, [0, 0, 0, 0]), projected.get(course, 0))
        if course_facts is not None:
            facts[course] = course_facts
    return facts


def projected_english_access_counts(
    placed: Iterable[tuple[str, int, int]],
    unplaced: Mapping[str, Iterable[int]],
    demand: Any,
    unmeasured: Iterable[str] = (),
) -> tuple[int, int]:
    """``(V, B)`` of a part-built board under the ledger's projection, from scratch.

    The same projection as :func:`projected_english_access_violations`; ``B`` counts
    the (student, English course) pairs with no free bundle. With ``unplaced``
    empty it is the measure of the placed sections alone.
    """
    demand = as_english_demand(demand)
    unmeasured = frozenset(unmeasured)
    facts = _projected_facts(placed, unplaced)
    lookup = facts.get
    violations = blocked = 0
    for english in _english_courses(facts, unmeasured):
        violations += _english_term(english, lookup, demand, unmeasured)
        blocked += _count(english, facts[english], lookup, demand).free_students[0]
    return violations, blocked


def projected_english_access_violations(
    placed: Iterable[tuple[str, int, int]],
    unplaced: Mapping[str, Iterable[int]],
    demand: Any,
    unmeasured: Iterable[str] = (),
) -> int:
    """``V`` of a part-built board, from scratch (the ledger's oracle).

    ``placed`` are ``(course, class, seats)`` rows; ``unplaced`` maps a course to
    the seats of each planned section not placed yet. Projection (design E.21):
    an unplaced section is an N section of the co-course, and an unplaced English
    seat may sit in either bundle, so a board with nothing placed has ``V = 0``.
    ``unmeasured`` names the English courses with a seated off-pattern section
    (rows carry classes only, so the caller says which).
    """
    unmeasured = frozenset(unmeasured)
    demand = as_english_demand(demand)
    facts = _projected_facts(placed, unplaced)
    lookup = facts.get
    return sum(
        _english_term(e, lookup, demand, unmeasured) for e in _english_courses(facts, unmeasured)
    )


class EnglishAccessLedger:
    """Incremental ``V`` for a greedy that places one section at a time.

    Seed it with the demand, the sections already placed (``SectionState``-like
    or ``(course, class, seats)`` rows) and ``unplaced`` (course -> the seats of
    each planned section still to place). :meth:`delta` prices a candidate
    placement by its class only, cached per ``(course, class, seats)`` until the
    next :meth:`apply`; :meth:`apply` commits a placement and returns its delta.
    :meth:`from_scratch` recomputes ``V`` with no incremental state (the oracle).
    The deltas telescope exactly to the final ``V``. Placing a planned section
    only narrows the projection, so every delta is >= 0, except an English
    section placed off its policy patterns, which makes its course unmeasured
    (see the module docstring; a candidate given by its meetings is checked, a
    candidate given by its class is taken to follow a pattern); a rank built on
    a delta goes through :func:`english_access_guard_rank`.
    """

    def __init__(
        self,
        demand: Any,
        *,
        placed: Iterable[Any] = (),
        unplaced: Mapping[str, Iterable[int]] | None = None,
    ) -> None:
        self.demand = as_english_demand(demand)
        self._rows: list[tuple[str, int, int]] = []
        self._seats: dict[str, list[int]] = {}
        self._projected: dict[str, list[int]] = {}
        self._unmeasured: set[str] = set()
        for item in placed:
            if not isinstance(item, tuple) and not item.meetings:
                continue  # an unplaced state is not on the board
            course, cls, seats = _row_of(item)
            self._add_row(course, cls, seats)
            if not isinstance(item, tuple) and _is_off_pattern(course, item.meetings, seats):
                self._unmeasured.add(course)
        for course, blocks in (unplaced or {}).items():
            blocks = [int(b) for b in blocks]
            if blocks:
                self._projected[course] = blocks
        self._facts: dict[str, _Facts] = {}
        for course in set(self._seats) | set(self._projected):
            course_facts = self._course_facts(course)
            if course_facts is not None:
                self._facts[course] = course_facts
        # English courses whose term a course's facts can change: the English
        # course itself and every course one of its students needs (the reverse
        # orientation of the English pair involves only students of both).
        affects: dict[str, set[str]] = {}
        english_set = {c for c in set(self._facts) | self.demand.courses if is_english_course(c)}
        for english in english_set:
            affects.setdefault(english, set()).add(english)
            for sid in self.demand.students_of(english):
                for course in self.demand.courses_of(sid):
                    affects.setdefault(course, set()).add(english)
        self._affects = {course: tuple(sorted(es)) for course, es in affects.items()}
        lookup = self._facts.get
        self._terms = {
            e: _english_term(e, lookup, self.demand, self._unmeasured) for e in sorted(english_set)
        }
        self.violations = sum(self._terms.values())
        self._cache: dict[
            tuple[str, int, int, bool], tuple[int, dict[str, int], _Facts | None]
        ] = {}

    # state helpers
    def _add_row(self, course: str, cls: int, seats: int) -> None:
        self._rows.append((course, cls, seats))
        self._seats.setdefault(course, [0, 0, 0, 0])[cls] += seats

    def _course_facts(self, course: str) -> _Facts | None:
        return _facts(self._seats.get(course, [0, 0, 0, 0]), sum(self._projected.get(course, ())))

    def _seats_for(self, course: str, seats: int | None) -> int:
        if seats is not None:
            return int(seats)
        blocks = self._projected.get(course)
        if not blocks:
            raise ValueError(f"No planned section of {course!r} is left to place; pass seats.")
        return blocks[0]

    def _placed_facts(self, course: str, cls: int, seats: int) -> _Facts | None:
        blocks = list(self._projected.get(course, ()))
        if blocks:
            blocks.remove(seats if seats in blocks else blocks[0])
        placed = list(self._seats.get(course, [0, 0, 0, 0]))
        placed[cls] += seats
        return _facts(placed, sum(blocks))

    # public API
    @staticmethod
    def option_class(meetings: Iterable[Any]) -> int:
        """The class of a candidate placement (:func:`occ_class`)."""
        return occ_class(meetings)

    def delta(self, course: str, option: int | Iterable[Any], seats: int | None = None) -> int:
        """The change in ``V`` if one planned section of ``course`` is placed as ``option``.

        ``option`` is a class (0..3) or the candidate's meetings; ``seats``
        defaults to the next planned section's seats. A class is taken to be a
        policy pattern for an English course; meetings are checked, and an
        off-pattern English placement makes its course unmeasured.
        """
        seats = self._seats_for(course, seats)
        if isinstance(option, int):
            cls, off = option, False
        else:
            meetings = list(option)
            cls, off = occ_class(meetings), _is_off_pattern(course, meetings, seats)
        return self._quote(course, cls, seats, off)[0]

    def _quote(
        self, course: str, cls: int, seats: int, off: bool
    ) -> tuple[int, dict[str, int], _Facts | None]:
        key = (course, cls, seats, off)
        hit = self._cache.get(key)
        if hit is None:
            new_facts = self._placed_facts(course, cls, seats)
            lookup = _overlay(self._facts, {course: new_facts})
            unmeasured = self._unmeasured | {course} if off else self._unmeasured
            after = {
                e: _english_term(e, lookup, self.demand, unmeasured)
                for e in self._affects.get(course, ())
            }
            delta = sum(after[e] - self._terms[e] for e in after)
            hit = self._cache[key] = (delta, after, new_facts)
        return hit

    def apply(
        self, section: Any, meetings: Iterable[Any] | None = None, seats: int | None = None
    ) -> int:
        """Commit a placement; returns its delta. ``section`` is a course key or a
        ``SectionState``-like object (its ``meetings`` and ``max_capacity`` are the
        defaults)."""
        if isinstance(section, str):
            course = section
        else:
            course = section.course_code
            if meetings is None:
                meetings = section.meetings
            if seats is None:
                seats = section.max_capacity
        seats = self._seats_for(course, seats)
        if meetings is None:  # a bare course key: the class is N, no pattern to check
            cls, off = CLASS_N, False
        else:
            meetings = list(meetings)
            cls, off = occ_class(meetings), _is_off_pattern(course, meetings, seats)
        delta, after, new_facts = self._quote(course, cls, seats, off)
        if off:
            self._unmeasured.add(course)
        blocks = self._projected.get(course)
        if blocks:
            blocks.remove(seats if seats in blocks else blocks[0])
            if not blocks:
                del self._projected[course]
        self._add_row(course, cls, seats)
        if new_facts is None:
            self._facts.pop(course, None)
        else:
            self._facts[course] = new_facts
        self._terms.update(after)
        self.violations += delta
        self._cache.clear()
        return delta

    def from_scratch(self) -> int:
        """``V`` of the ledger's board recomputed with no incremental state."""
        return projected_english_access_violations(
            list(self._rows),
            {c: list(b) for c, b in self._projected.items()},
            self.demand,
            self._unmeasured,
        )


def _row_of(item: Any) -> tuple[str, int, int]:
    if isinstance(item, tuple):
        course, cls, seats = item
        return str(course), int(cls), int(seats)
    return item.course_code, occ_class(item.meetings), int(item.max_capacity)


__all__ = [
    "AM_BIT",
    "BOTH",
    "CLASS_A",
    "CLASS_LABELS",
    "CLASS_N",
    "CLASS_P",
    "CLASS_X",
    "EMPTY_DEMAND",
    "ENGLISH_ACCESS_GUARD_MAX_UNITS",
    "ENGLISH_ACCESS_GUARD_STEP",
    "ENGLISH_BUNDLES",
    "EnglishAccessLedger",
    "EnglishBundle",
    "EnglishDemand",
    "PM_BIT",
    "SLOT_MINUTES",
    "TIME_UNSEATED_KEY",
    "as_english_demand",
    "demand_course_key",
    "english_access_band",
    "english_access_delta",
    "english_access_guard_rank",
    "english_access_report",
    "english_access_violations",
    "english_pattern_bundle",
    "english_seat_bound",
    "english_time_unseated",
    "free_bundles",
    "is_english_course",
    "occ_class",
    "pair_flow",
    "pair_need",
    "pair_shortfall",
    "placed_section_count",
    "projected_english_access_counts",
    "projected_english_access_violations",
    "t_term",
]
