"""English access: an intensive English course is never blocked by a co-course's hours.

The rule of ``docs/ENGLISH-ACCESS-DOR.md`` (design H-EA v2, sections A.1-A.7).

Identity
    The English set is every course key whose ``get_course_meeting_policy`` is
    :data:`ENGLISH_INTENSIVE_POLICY`. No course code is named here and no tier is
    read, so the two intensive courses are identical by construction. The two
    *bundles* (AM and PM) are the policy's own weekly patterns.

Classes
    ``occ(σ)`` is the set of bundles a section's meetings touch: a meeting on a
    bundle day whose half-open interval meets the bundle window (16:00-17:15
    touches nothing). Every meeting counts, labs and online meetings included,
    because the seating counts them too. Per course the seats fall into four
    classes, named for the English bundle they fit beside:

    ====  ===========  ===========================================
    N     occ = {}     fits beside either English bundle
    A     occ = {PM}   fits beside AM English only
    P     occ = {AM}   fits beside PM English only
    X     occ = both   fits beside no English section
    ====  ===========  ===========================================

    ``Free(C)`` is the set of bundles at least one section of C leaves free. A
    course with no placed section imposes nothing.

The measure ``V = Σ_E T(E) + Σ_pairs S(E, C)`` (closed forms in
:func:`t_term`, :func:`english_seat_bound`, :func:`pair_flow` and
:func:`pair_need`; both are exact max flows, see the rule tests). The rule is
``V = 0``. ``B`` (blocked students) and ``capacity_short`` are reported, never
part of ``V``. A pair of two English courses is counted once, under the smaller
key.

``V`` is NOT monotone in general (design A.7 says it is): ``S(E, C)`` counts
only shared students with a free bundle, so a placement that empties ``F_i``
for a student of several short pairs moves that student into ``T`` once and
out of every pair, and ``V`` can fall while ``B`` rises (pinned by
``test_a_blocking_placement_can_lower_v``). A caller that ranks options by a
ledger delta must floor it at 0 and should watch ``B``.

Pure: no Django, no model, no database and no flag is read at import time or at
call time. The callers read ``TIMETABLE_ENGLISH_ACCESS_RULE``
(``timetable_flags.is_english_access_rule_enabled``). Phase 1 of the design
ships the measure, the report, the delta form and the greedy's ledger; the
evaluator's side band, ``E_time`` and the ledger's DB loader come later.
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

# day code -> ((start, end, bit), ...): every bundle window on that day.
_WINDOWS_BY_DAY: dict[str, tuple[tuple[int, int, int], ...]] = {}
for _bundle in ENGLISH_BUNDLES:
    for _day, _start, _end in _bundle.windows:
        _WINDOWS_BY_DAY[_day] = (*_WINDOWS_BY_DAY.get(_day, ()), (_start, _end, _bundle.bit))
del _bundle, _day, _start, _end

# Slot reserved for the evaluator's seating effect (design A.6, ``E_time``):
# :func:`english_access_report` leaves it ``None``; the evaluator fills it.
TIME_UNSEATED_KEY = "time_unseated"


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

    Half-open: a meeting ``[start, end)`` touches a window ``[ws, we)`` on the same
    day iff ``start < we and ws < end``. Accepts ``SectionMeeting`` objects (day
    index, SUN = 0) and the workspace's ``{"day", "start", "end"}`` rows.
    """
    mask = 0
    for meeting in meetings:
        day, start, end = _cell(meeting)
        for w_start, w_end, bit in _WINDOWS_BY_DAY.get(day, ()):
            if start < w_end and w_start < end:
                mask |= bit
    return mask


def free_bundles(cls: int) -> int:
    """The bundles a section of class ``cls`` leaves free."""
    return BOTH & ~cls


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

    ``alpha`` is the flow through AM English (beside N or A seats of C), ``pi``
    through PM English (beside N or P); N seats are shared by both.
    """
    alpha = min(cap_am + flex, n + a, s_am + s_both)
    pi = min(cap_pm + flex, n + p, s_pm + s_both)
    return min(alpha + pi, n + a + p, s_am + s_pm + s_both, cap_am + cap_pm + flex)


def pair_need(
    shared: int, cap_am: int, cap_pm: int, n: int, a: int, p: int, x: int, flex: int = 0
) -> int:
    """What the pair could seat with no time conflict: capacity only."""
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
) -> int:
    """``S(E, C) = need - flow``, always >= 0."""
    shared = s_am + s_pm + s_both
    return pair_need(shared, cap_am, cap_pm, n, a, p, x, flex) - pair_flow(
        s_am, s_pm, s_both, cap_am, cap_pm, n, a, p, flex
    )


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


def _facts(seats: list[int], counts: list[int], projected_seats: int, projected: int) -> _Facts:
    free = BOTH if projected else 0
    for cls in range(4):
        if counts[cls]:
            free |= BOTH & ~cls
    return _Facts(free, (seats[0], seats[1], seats[2], seats[3]), projected_seats)


def _iter_sections(sections_by_id: Mapping[str, Any] | Iterable[Any]) -> Iterable[Any]:
    return sections_by_id.values() if isinstance(sections_by_id, Mapping) else sections_by_id


def _facts_of(rows: Iterable[tuple[str, int, int]]) -> dict[str, _Facts]:
    """``{course: facts}`` from ``(course, class, seats)`` rows of placed sections."""
    seats: dict[str, list[int]] = {}
    counts: dict[str, list[int]] = {}
    for course, cls, n in rows:
        if course not in seats:
            seats[course] = [0, 0, 0, 0]
            counts[course] = [0, 0, 0, 0]
        seats[course][cls] += n
        counts[course][cls] += 1
    return {course: _facts(seats[course], counts[course], 0, 0) for course in seats}


def _section_rows(sections: Iterable[Any], meetings_by_id: Mapping[str, Any] | None = None):
    for sec in sections:
        meetings = sec.meetings
        if meetings_by_id is not None and sec.section_id in meetings_by_id:
            meetings = meetings_by_id[sec.section_id]
        yield sec.course_code, occ_class(meetings), sec.max_capacity


_Lookup = Callable[[str], "_Facts | None"]


def _overlay(facts: Mapping[str, _Facts], override: Mapping[str, _Facts] | None) -> _Lookup:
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


def _count(english: str, facts_e: _Facts, lookup: _Lookup, demand: EnglishDemand) -> _Counts:
    cap_am, cap_pm, flex = facts_e.english_caps()
    open_e = (AM_BIT if cap_am + flex > 0 else 0) | (PM_BIT if cap_pm + flex > 0 else 0)
    n = [0, 0, 0, 0]
    pairs: dict[str, list[int]] = {}
    for sid in demand.students_of(english):
        g = BOTH
        others = []
        for course in demand.courses_of(sid):
            if course == english:
                continue
            facts_c = lookup(course)
            if facts_c is None:  # no placed section: imposes nothing
                continue
            g &= facts_c.free
            others.append(course)
        f = open_e & g
        n[f] += 1
        for course in others:
            if course < english and is_english_course(course):
                continue  # an English pair is counted once, under the smaller key
            shared = pairs.get(course)
            if shared is None:
                shared = pairs[course] = [0, 0, 0, 0]
            shared[f] += 1
    return _Counts(cap_am, cap_pm, flex, n, pairs)


def _english_term(english: str, lookup: _Lookup, demand: EnglishDemand) -> int:
    """``T(E) + Σ S(E, C)`` over the pairs counted under E."""
    facts_e = lookup(english)
    if facts_e is None:
        return 0
    counts = _count(english, facts_e, lookup, demand)
    cap_am, cap_pm, flex, n, pairs = counts
    total = t_term(demand.demand_of(english), n[AM_BIT], n[PM_BIT], n[BOTH], cap_am, cap_pm, flex)
    for course, s in pairs.items():
        c_n, c_a, c_p, c_x = lookup(course).classes()  # type: ignore[union-attr]
        total += pair_shortfall(
            s[AM_BIT], s[PM_BIT], s[BOTH], cap_am, cap_pm, c_n, c_a, c_p, c_x, flex
        )
    return total


def _english_courses(facts: Mapping[str, _Facts]) -> list[str]:
    return sorted(course for course in facts if is_english_course(course))


# ── Whole board ──────────────────────────────────────────────────────────


def english_access_violations(
    sections_by_id: Mapping[str, Any] | Iterable[Any], demand: Any
) -> int:
    """``V`` of a board of ``SectionState``-like sections (0 with no demand)."""
    demand = as_english_demand(demand)
    if not demand:
        return 0
    facts = _facts_of(_section_rows(_iter_sections(sections_by_id)))
    lookup = facts.get
    return sum(_english_term(e, lookup, demand) for e in _english_courses(facts))


def _binding_sections(
    ids_by_class: Mapping[int, list[str]],
    s: list[int],
    caps: tuple[int, int, int],
    classes: tuple[int, int, int, int],
) -> list[str]:
    """The co-course sections whose class caps the pair flow, plus every X section.

    ``alpha`` capped by ``N+A`` (strictly below the English and student bounds)
    names the P sections (they hold AM); ``pi`` capped by ``N+P`` names the A
    sections (they hold PM).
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


def english_access_report(
    sections_by_id: Mapping[str, Any] | Iterable[Any], demand: Any
) -> dict[str, Any]:
    """The rule's measure and its explanation (JSON-ready).

    ``{"violations": V, "blocked_students": B, "time_unseated": None,
    "by_course": {E: {...}}, "pairs": [...], "capacity_short": {E: n}}``.
    ``pairs`` lists only the pairs with a shortfall, largest first; each has
    ``english``, ``course``, ``shared`` (all students needing both), ``need``,
    ``flow``, ``shortfall``, ``classes`` (N/A/P/X seats), ``students`` (the
    shared students by free bundles) and ``binding_sections``.
    ``time_unseated`` is the slot the evaluator fills with ``E_time``.
    """
    demand = as_english_demand(demand)
    sections = list(_iter_sections(sections_by_id))
    rows = list(_section_rows(sections))
    facts = _facts_of(rows)
    ids: dict[str, dict[int, list[str]]] = {}
    for sec, (course, cls, _seats) in zip(sections, rows, strict=True):
        ids.setdefault(course, {}).setdefault(cls, []).append(sec.section_id)
    lookup = facts.get

    violations = 0
    blocked = 0
    by_course: dict[str, dict[str, Any]] = {}
    capacity_short: dict[str, int] = {}
    pairs_out: list[dict[str, Any]] = []
    for english in _english_courses(facts):
        facts_e = facts[english]
        counts = _count(english, facts_e, lookup, demand)
        cap_am, cap_pm, flex, n, pairs = counts
        d = demand.demand_of(english)
        seat = english_seat_bound(n[AM_BIT], n[PM_BIT], n[BOTH], cap_am, cap_pm, flex)
        t = t_term(d, n[AM_BIT], n[PM_BIT], n[BOTH], cap_am, cap_pm, flex)
        pair_total = 0
        for course in sorted(pairs):
            s = pairs[course]
            classes = facts[course].classes()
            c_n, c_a, c_p, c_x = classes
            shared = s[AM_BIT] + s[PM_BIT] + s[BOTH]
            need = pair_need(shared, cap_am, cap_pm, c_n, c_a, c_p, c_x, flex)
            flow = pair_flow(s[AM_BIT], s[PM_BIT], s[BOTH], cap_am, cap_pm, c_n, c_a, c_p, flex)
            if need - flow <= 0:
                continue
            pair_total += need - flow
            pairs_out.append(
                {
                    "english": english,
                    "course": course,
                    "shared": shared + s[0],
                    "need": need,
                    "flow": flow,
                    "shortfall": need - flow,
                    "classes": {"N": c_n, "A": c_a, "P": c_p, "X": c_x},
                    "students": {
                        "AM": s[AM_BIT],
                        "PM": s[PM_BIT],
                        "both": s[BOTH],
                        "blocked": s[0],
                    },
                    "binding_sections": _binding_sections(
                        ids.get(course, {}), s, (cap_am, cap_pm, flex), classes
                    ),
                }
            )
        short = max(0, d - (cap_am + cap_pm + flex))
        violations += t + pair_total
        blocked += n[0]
        capacity_short[english] = short
        by_course[english] = {
            "demand": d,
            "seats": {"AM": cap_am, "PM": cap_pm},
            "unbundled_seats": facts_e.placed[CLASS_N] + facts_e.placed[CLASS_X],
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
    }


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
    that are moved or share a student with a moved course are re-evaluated, and a
    move that keeps every moved section's class costs nothing.
    """
    demand = as_english_demand(demand)
    if not demand or not before_meetings_by_id:
        return 0
    sections = list(_iter_sections(sections_by_id))
    moved = [sec for sec in sections if sec.section_id in before_meetings_by_id]
    if all(
        occ_class(sec.meetings) == occ_class(before_meetings_by_id[sec.section_id]) for sec in moved
    ):
        return 0
    moved_courses = {sec.course_code for sec in moved}
    after = _facts_of(_section_rows(sections))
    before = _facts_of(
        _section_rows(
            (sec for sec in sections if sec.course_code in moved_courses), before_meetings_by_id
        )
    )
    after_lookup = after.get
    before_lookup = _overlay(after, before)
    return sum(
        _english_term(e, after_lookup, demand) - _english_term(e, before_lookup, demand)
        for e in _english_courses(after)
        if _touches(e, moved_courses, demand)
    )


# ── The greedy's incremental ledger ──────────────────────────────────────


def projected_english_access_violations(
    placed: Iterable[tuple[str, int, int]],
    unplaced: Mapping[str, Iterable[int]],
    demand: Any,
) -> int:
    """``V`` of a part-built board, from scratch (the ledger's oracle).

    ``placed`` are ``(course, class, seats)`` rows; ``unplaced`` maps a course to
    the seats of each planned section not placed yet. Projection (design E.21):
    an unplaced section is an N section of the co-course, and an unplaced English
    seat may sit in either bundle, so a board with nothing placed has ``V = 0``.
    """
    demand = as_english_demand(demand)
    seats: dict[str, list[int]] = {}
    counts: dict[str, list[int]] = {}
    projected: dict[str, list[int]] = {}
    for course, cls, n in placed:
        seats.setdefault(course, [0, 0, 0, 0])[cls] += n
        counts.setdefault(course, [0, 0, 0, 0])[cls] += 1
    for course, blocks in unplaced.items():
        blocks = list(blocks)
        if blocks:
            projected[course] = blocks
    facts = {
        course: _facts(
            seats.get(course, [0, 0, 0, 0]),
            counts.get(course, [0, 0, 0, 0]),
            sum(projected.get(course, ())),
            len(projected.get(course, ())),
        )
        for course in set(seats) | set(projected)
    }
    lookup = facts.get
    return sum(_english_term(e, lookup, demand) for e in _english_courses(facts))


class EnglishAccessLedger:
    """Incremental ``V`` for a greedy that places one section at a time.

    Seed it with the demand, the sections already placed (``SectionState``-like
    or ``(course, class, seats)`` rows) and ``unplaced`` (course -> the seats of
    each planned section still to place). :meth:`delta` prices a candidate
    placement by its class only, cached per ``(course, class, seats)`` until the
    next :meth:`apply`; :meth:`apply` commits a placement and returns its delta.
    :meth:`from_scratch` recomputes ``V`` with no incremental state (the oracle).
    The deltas telescope exactly to the final ``V``; a delta can be negative
    (see the module docstring), so a rank built on it must floor it at 0.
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
        self._counts: dict[str, list[int]] = {}
        self._projected: dict[str, list[int]] = {}
        for item in placed:
            self._add_row(*_row_of(item))
        for course, blocks in (unplaced or {}).items():
            blocks = [int(b) for b in blocks]
            if blocks:
                self._projected[course] = blocks
        self._facts: dict[str, _Facts] = {
            course: self._course_facts(course) for course in set(self._seats) | set(self._projected)
        }
        # English courses whose term a course's facts can change.
        affects: dict[str, set[str]] = {}
        english_set = {c for c in set(self._facts) | self.demand.courses if is_english_course(c)}
        for english in english_set:
            affects.setdefault(english, set()).add(english)
            for sid in self.demand.students_of(english):
                for course in self.demand.courses_of(sid):
                    affects.setdefault(course, set()).add(english)
        self._affects = {course: tuple(sorted(es)) for course, es in affects.items()}
        lookup = self._facts.get
        self._terms = {e: _english_term(e, lookup, self.demand) for e in sorted(english_set)}
        self.violations = sum(self._terms.values())
        self._cache: dict[tuple[str, int, int], tuple[int, dict[str, int], _Facts]] = {}

    # state helpers
    def _add_row(self, course: str, cls: int, seats: int) -> None:
        self._rows.append((course, cls, seats))
        self._seats.setdefault(course, [0, 0, 0, 0])[cls] += seats
        self._counts.setdefault(course, [0, 0, 0, 0])[cls] += 1

    def _course_facts(self, course: str) -> _Facts:
        blocks = self._projected.get(course, ())
        return _facts(
            self._seats.get(course, [0, 0, 0, 0]),
            self._counts.get(course, [0, 0, 0, 0]),
            sum(blocks),
            len(blocks),
        )

    def _seats_for(self, course: str, seats: int | None) -> int:
        if seats is not None:
            return int(seats)
        blocks = self._projected.get(course)
        if not blocks:
            raise ValueError(f"No planned section of {course!r} is left to place; pass seats.")
        return blocks[0]

    def _placed_facts(self, course: str, cls: int, seats: int) -> _Facts:
        blocks = list(self._projected.get(course, ()))
        if blocks:
            blocks.remove(seats if seats in blocks else blocks[0])
        placed = list(self._seats.get(course, [0, 0, 0, 0]))
        counts = list(self._counts.get(course, [0, 0, 0, 0]))
        placed[cls] += seats
        counts[cls] += 1
        return _facts(placed, counts, sum(blocks), len(blocks))

    # public API
    @staticmethod
    def option_class(meetings: Iterable[Any]) -> int:
        """The class of a candidate placement (:func:`occ_class`)."""
        return occ_class(meetings)

    def delta(self, course: str, option: int | Iterable[Any], seats: int | None = None) -> int:
        """The change in ``V`` if one planned section of ``course`` is placed as ``option``.

        ``option`` is a class (0..3) or the candidate's meetings; ``seats``
        defaults to the next planned section's seats.
        """
        cls = option if isinstance(option, int) else occ_class(option)
        seats = self._seats_for(course, seats)
        key = (course, cls, seats)
        hit = self._cache.get(key)
        if hit is None:
            new_facts = self._placed_facts(course, cls, seats)
            lookup = _overlay(self._facts, {course: new_facts})
            after = {
                e: _english_term(e, lookup, self.demand) for e in self._affects.get(course, ())
            }
            delta = sum(after[e] - self._terms[e] for e in after)
            hit = self._cache[key] = (delta, after, new_facts)
        return hit[0]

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
        cls = occ_class(meetings or ())
        seats = self._seats_for(course, seats)
        delta = self.delta(course, cls, seats)
        _delta, after, new_facts = self._cache[(course, cls, seats)]
        blocks = self._projected.get(course)
        if blocks:
            blocks.remove(seats if seats in blocks else blocks[0])
            if not blocks:
                del self._projected[course]
        self._add_row(course, cls, seats)
        self._facts[course] = new_facts
        self._terms.update(after)
        self.violations += delta
        self._cache.clear()
        return delta

    def from_scratch(self) -> int:
        """``V`` of the ledger's board recomputed with no incremental state."""
        return projected_english_access_violations(
            list(self._rows), {c: list(b) for c, b in self._projected.items()}, self.demand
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
    "ENGLISH_BUNDLES",
    "EnglishAccessLedger",
    "EnglishBundle",
    "EnglishDemand",
    "PM_BIT",
    "TIME_UNSEATED_KEY",
    "as_english_demand",
    "demand_course_key",
    "english_access_delta",
    "english_access_report",
    "english_access_violations",
    "english_seat_bound",
    "free_bundles",
    "is_english_course",
    "occ_class",
    "pair_flow",
    "pair_need",
    "pair_shortfall",
    "projected_english_access_violations",
    "t_term",
]
