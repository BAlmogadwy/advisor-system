"""The greedy placer's English access ledger, seeded from the database.

Design ``docs/ENGLISH-ACCESS-DOR.md`` E.21-E.24. ``auto_place_board`` calls
:func:`seed_greedy_english_access` once at the start of each call (only with
``TIMETABLE_ENGLISH_ACCESS_RULE`` on) and asks the returned
:class:`GreedyEnglishAccess` three things per candidate option of a section:

- :meth:`GreedyEnglishAccess.rank`, ``english_access_guard_rank`` of the
  ledger's delta: the change in ``V`` if the section is placed there;
- :meth:`GreedyEnglishAccess.imbalance`, ``|seats_AM - seats_PM|`` of an
  English course after the option (the bundle balance, E.23);

commits the chosen option with :meth:`GreedyEnglishAccess.commit`, and tells it
with :meth:`GreedyEnglishAccess.fail` that a section was tried and left
unplaced (it is then no longer projected).

The seed reads (as ``build_section_states_for_scenario`` does) every
``SectionPlacement`` on every board of the scenario, one section per
``TermSection`` with the union of its board copies and ``max_per_section`` of
its budget as its seats (40 without a budget); a seated English section whose
meetings are not exactly one of the policy patterns makes its course unmeasured
(``english_pattern_bundle``), as in the measure. Each planned section of a
budget not placed yet anywhere in the scenario, and not left unplaced earlier
in the same pass (:func:`english_access_pass`), is projected as N seats at
``max_per_section`` (an unplaced English seat may sit in either bundle, so an
empty board has ``V = 0``); the demand is ``load_scenario_course_demands``.

``auto_place_board`` writes each placement as it is chosen, so a call seeded
after an earlier board's call sees that board: no ledger is carried between
calls. Inside one ``auto_place_scenario`` pass (:func:`english_access_pass`) the
demand is read once per scenario, again only when the demand rows change, and
the sections a board left unplaced stay out of every later board's projection.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from core.services.timetable_english_access import (
    CLASS_A,
    CLASS_P,
    EnglishAccessLedger,
    EnglishDemand,
    english_access_guard_rank,
    english_pattern_bundle,
    is_english_course,
    occ_class,
    projected_english_access_counts,
)

#: ``build_section_states_for_scenario``'s seats for a section without a budget.
DEFAULT_SECTION_SEATS = 40

_WEEKDAYS = ("SUN", "MON", "TUE", "WED", "THU")


def _minutes(value: object) -> int | None:
    """``"HH:MM"`` -> minutes, as the section states read it; None when malformed."""
    try:
        parts = str(value).split(":")
        return int(parts[0]) * 60 + int(parts[1])
    except (IndexError, TypeError, ValueError):
        return None


def _meeting(day: object, start: object, end: object) -> dict[str, Any] | None:
    """A placement row as an occupancy meeting; None when the state would skip it."""
    day_code = str(day or "").strip().upper()
    start_min, end_min = _minutes(start), _minutes(end)
    if day_code not in _WEEKDAYS or start_min is None or end_min is None:
        return None
    return {"day": day_code, "start_min": start_min, "end_min": end_min}


def _off_pattern(course: str, meetings: list[Any], seats: int) -> bool:
    """A seated English section not placed exactly on one policy pattern (phase 1c)."""
    return seats > 0 and is_english_course(course) and english_pattern_bundle(meetings) is None


class _PlacedSection:
    """A placed section as ``EnglishAccessLedger`` reads a ``SectionState``.

    The ledger takes its class from ``meetings`` and marks an off-pattern English
    section's course unmeasured, which a ``(course, class, seats)`` row cannot say.
    Not a tuple: the ledger reads a tuple as such a row.
    """

    __slots__ = ("course_code", "max_capacity", "meetings")

    def __init__(self, course_code: str, meetings: list[Any], max_capacity: int) -> None:
        self.course_code = course_code
        self.meetings = meetings
        self.max_capacity = max_capacity


class GreedyEnglishAccess:
    """The English access rule as one ``auto_place_board`` call sees it.

    ``placed`` are ``(course, label, meetings, seats)`` rows of the sections on
    the scenario's boards, ``unplaced`` maps a course to the seats of each
    planned section not placed yet, ``failed`` counts per course the sections
    already tried and left unplaced (not projected; carried into a re-seed).
    :meth:`rank` and :meth:`imbalance` price an option by its class only
    (:meth:`option_class`, cached per option object); the ledger caches its delta
    per ``(course, class, seats)`` until the next :meth:`commit`.
    """

    def __init__(
        self,
        demand: EnglishDemand,
        *,
        placed: Iterable[tuple[str, str, list[Any], int]] = (),
        unplaced: Mapping[str, Iterable[int]] | None = None,
        failed: Mapping[str, int] | None = None,
    ) -> None:
        self.demand = demand
        self._sections: list[_PlacedSection] = []
        self._rows: list[tuple[str, int, int]] = []
        self._labels: set[tuple[str, str]] = set()
        self._bundle_seats: dict[str, list[int]] = {}
        self._unmeasured: set[str] = set()
        for course, label, meetings, seats in placed:
            meetings = list(meetings)
            self._add_section(course, label, meetings, int(seats), occ_class(meetings))
        self._projected: dict[str, list[int]] = {
            course: [int(b) for b in blocks]
            for course, blocks in (unplaced or {}).items()
            if blocks
        }
        #: Sections (per course) tried and left unplaced: this pass's before the
        #: call and this call's own (:meth:`fail`).
        self.failed: Counter[str] = Counter({c: n for c, n in (failed or {}).items() if n > 0})
        #: The sections this call left unplaced (:meth:`fail`), per course.
        self.left_unplaced: Counter[str] = Counter()
        #: Of those, the sections this call could not even try (no meeting option).
        self.untried: Counter[str] = Counter()
        self.ledger = self._new_ledger()
        self.violations_at_start = self.ledger.violations
        self._classes: dict[int, tuple[Any, int]] = {}

    def _new_ledger(self) -> EnglishAccessLedger:
        return EnglishAccessLedger(self.demand, placed=self._sections, unplaced=self._projected)

    def _add_section(
        self, course: str, label: str, meetings: list[Any], seats: int, cls: int
    ) -> None:
        self._sections.append(_PlacedSection(course, meetings, seats))
        self._rows.append((course, cls, seats))
        self._labels.add((course, label))
        if _off_pattern(course, meetings, seats):
            self._unmeasured.add(course)
        if cls in (CLASS_P, CLASS_A) and is_english_course(course):
            bundle = self._bundle_seats.setdefault(course, [0, 0])
            bundle[0 if cls == CLASS_P else 1] += seats

    # ── pricing ──────────────────────────────────────────────────────
    def option_class(self, option: Any) -> int:
        """The class of ``option`` (:func:`occ_class`), cached per option object."""
        hit = self._classes.get(id(option))
        if hit is not None and hit[0] is option:
            return hit[1]
        cls = occ_class(option)
        self._classes[id(option)] = (option, cls)
        return cls

    def delta(self, course: str, option: Any, seats: int) -> int:
        """The change in ``V`` if a section of ``course`` with ``seats`` is placed as ``option``."""
        return self.ledger.delta(course, self.option_class(option), int(seats))

    def rank(self, course: str, option: Any, seats: int) -> int:
        """``english_access_guard_rank`` of :meth:`delta`: 1000 per unit of V, < 10**6."""
        return english_access_guard_rank(self.delta(course, option, seats))

    def imbalance(self, course: str, option: Any, seats: int) -> int:
        """``|seats_AM - seats_PM|`` of ``course`` after placing ``option`` (scenario-wide)."""
        am, pm = self._bundle_seats.get(course, (0, 0))
        cls = self.option_class(option)
        if cls == CLASS_P:
            am += int(seats)
        elif cls == CLASS_A:
            pm += int(seats)
        return abs(am - pm)

    # ── commit ───────────────────────────────────────────────────────
    def commit(self, course: str, label: str, option: Any, seats: int) -> int:
        """Record a placement; returns its delta.

        A label already placed on another board when the ledger was seeded is the
        same ``TermSection`` (``get_or_create``): its new copy widens that one
        section, which the ledger cannot price as a new one, so its delta is the
        approximation of a new section and the caller re-seeds after it
        (:meth:`widens_a_placed_section`).
        """
        seats = int(seats)
        meetings = list(option)
        cls = self.option_class(option)
        delta = self.ledger.apply(course, meetings=meetings, seats=seats)
        self._add_section(course, label, meetings, seats, cls)
        blocks = self._projected.get(course)
        if blocks:
            blocks.remove(seats if seats in blocks else blocks[0])
            if not blocks:
                del self._projected[course]
        return delta

    def fail(self, course: str, count: int = 1) -> None:
        """``count`` sections of ``course`` were tried and left unplaced.

        They will not be placed by this pass, so they are no longer projected:
        one projected block of the course goes per section (while any is left)
        and the ledger is built again on the narrowed projection (its facts
        re-derived from scratch). ``V`` may move either way; the rank of every
        later option is priced on the board that will really exist.
        """
        if count <= 0:
            return
        self.failed[course] += count
        self.left_unplaced[course] += count
        blocks = self._projected.get(course)
        if not blocks:
            return
        del blocks[: min(count, len(blocks))]
        if not blocks:
            del self._projected[course]
        self.ledger = self._new_ledger()

    def widens_a_placed_section(self, course: str, label: str) -> bool:
        return (course, label) in self._labels

    # ── report ───────────────────────────────────────────────────────
    @property
    def violations(self) -> int:
        return self.ledger.violations

    def counts(self) -> tuple[int, int]:
        """``(V, B)`` from scratch under the ledger's projection (the oracle)."""
        return projected_english_access_counts(
            self._rows, self._projected, self.demand, self._unmeasured
        )

    def placed_counts(self) -> tuple[int, int]:
        """``(V, B)`` of the placed sections alone: the measure of the persisted boards."""
        return projected_english_access_counts(self._rows, {}, self.demand, self._unmeasured)

    def blocked_students(self) -> int:
        """``B`` on the ledger's board: (student, English course) pairs with ``F_i = ∅``.

        Same projection as ``V`` (a planned section not placed yet is N seats).
        """
        return self.counts()[1]

    @property
    def projected_sections(self) -> int:
        return sum(len(blocks) for blocks in self._projected.values())

    def bundle_seats(self) -> dict[str, tuple[int, int]]:
        """``{English course: (AM seats, PM seats)}`` of its placed pattern sections."""
        return {course: (am, pm) for course, (am, pm) in self._bundle_seats.items()}

    def report(self) -> dict[str, Any]:
        """``result["english_access"]`` (JSON-ready).

        ``violations`` and ``blocked_students`` are V and B of the scenario's
        boards after this call, every planned section not placed yet projected
        as N seats (none left once every board is placed); a section tried and
        left unplaced is not projected. ``placed_violations`` and
        ``placed_blocked_students`` are V and B of the placed sections alone,
        the measure of the persisted boards (``english_access_report`` over
        ``build_section_states_for_scenario``). ``violations_at_start`` is V
        when the call began, ``projected_sections`` the planned sections still
        projected, ``unplaced_sections`` the sections this pass left unplaced
        so far (earlier boards' and this call's).
        """
        _violations, blocked = self.counts()
        placed_violations, placed_blocked = self.placed_counts()
        return {
            "violations": self.violations,
            "blocked_students": blocked,
            "violations_at_start": self.violations_at_start,
            "projected_sections": self.projected_sections,
            "placed_violations": placed_violations,
            "placed_blocked_students": placed_blocked,
            "unplaced_sections": sum(self.failed.values()),
        }


# ── one auto_place_scenario pass ─────────────────────────────────────────


class _PassState:
    """What the boards of one pass share for a scenario."""

    __slots__ = ("demand", "failed")

    def __init__(self) -> None:
        #: ``(fingerprint of the demand rows, EnglishDemand)`` once read.
        self.demand: tuple[tuple[Any, ...], EnglishDemand] | None = None
        #: Sections (per course) a board of the pass tried and left unplaced.
        self.failed: Counter[str] = Counter()


_PASSES: ContextVar[dict[int, _PassState] | None] = ContextVar(
    "english_access_passes", default=None
)


@contextmanager
def english_access_pass(scenario_id: int) -> Iterator[None]:
    """One ``auto_place_scenario`` pass over ``scenario_id``'s boards.

    Inside, the seeds of the pass's ``auto_place_board`` calls read the demand
    once (again only when the scenario's demand rows change: their count, last
    id or last ``updated_at``), and a section a board tried and left unplaced
    (:func:`record_unplaced`) is no longer projected by a later board's seed.
    Every pass starts fresh: a pass opened inside another for the same scenario
    has its own state until it exits.
    """
    passes = _PASSES.get()
    new = dict(passes or {})
    new[scenario_id] = _PassState()
    token = _PASSES.set(new)
    try:
        yield
    finally:
        _PASSES.reset(token)


def _pass_state(scenario_id: int) -> _PassState | None:
    passes = _PASSES.get()
    return passes.get(scenario_id) if passes else None


def record_unplaced(scenario_id: int, failed: Mapping[str, int]) -> None:
    """The open pass of ``scenario_id`` (none: nothing kept) left these sections unplaced."""
    state = _pass_state(scenario_id)
    if state is not None:
        state.failed.update({course: n for course, n in failed.items() if n > 0})


def pass_unplaced(scenario_id: int) -> Counter[str]:
    """The sections the open pass of ``scenario_id`` left unplaced so far (a copy)."""
    state = _pass_state(scenario_id)
    return Counter(state.failed) if state is not None else Counter()


def _demand_fingerprint(scenario_id: int) -> tuple[Any, ...]:
    from django.db.models import Count, Max

    from core.models import ScenarioStudentCourseRequest
    from core.services.timetable_demand import ACTIVE_DEMAND_STATUSES

    agg = ScenarioStudentCourseRequest.objects.filter(
        scenario_id=scenario_id, status__in=ACTIVE_DEMAND_STATUSES
    ).aggregate(rows=Count("id"), last=Max("id"), stamp=Max("updated_at"))
    return (agg["rows"], agg["last"], agg["stamp"])


def scenario_english_demand(scenario_id: int) -> EnglishDemand:
    """The scenario's demand (``load_scenario_course_demands``) as ``EnglishDemand``.

    Read once per open pass (:func:`english_access_pass`) and again when the
    demand rows changed; outside a pass, every call reads.
    """
    from core.services.timetable_demand import load_scenario_course_demands

    state = _pass_state(scenario_id)
    if state is None:
        return EnglishDemand.from_demand_rows(load_scenario_course_demands(scenario_id))
    fingerprint = _demand_fingerprint(scenario_id)
    if state.demand is not None and state.demand[0] == fingerprint:
        return state.demand[1]
    demand = EnglishDemand.from_demand_rows(load_scenario_course_demands(scenario_id))
    state.demand = (fingerprint, demand)
    return demand


def seed_greedy_english_access(
    scenario_id: int,
    *,
    course_keys: Iterable[str] = (),
    failed: Mapping[str, int] | None = None,
) -> GreedyEnglishAccess | None:
    """The ledger for one ``auto_place_board`` call of ``scenario_id``.

    ``failed``: the sections (per course) already tried and left unplaced, kept
    out of the projection; by default the open pass's (:func:`pass_unplaced`).

    None when nothing English is in play: no budget, no placed section and no
    course of ``course_keys`` (the board's) is English. Every delta would be 0
    and no bundle would be balanced, so the call places as without the rule.
    That is decided before the demand is read.
    """
    from core.models import ScenarioSectionBudget, SectionPlacement

    seats_of: dict[str, int] = {}
    planned_of: dict[str, int] = {}
    for key, code, planned, seats in ScenarioSectionBudget.objects.filter(
        scenario_id=scenario_id
    ).values_list("course_key", "course_code", "planned_sections", "max_per_section"):
        course = key or code
        seats_of[course] = int(seats)
        planned_of[course] = int(planned or 0)

    sections: dict[int, tuple[str, str, list[dict[str, Any]]]] = {}
    for ts_id, key, code, label, day, start, end in (
        SectionPlacement.objects.filter(board__scenario_id=scenario_id)
        .order_by("term_section_id", "day", "start_time")
        .values_list(
            "term_section_id",
            "term_section__course_key",
            "term_section__course_code",
            "term_section__section",
            "day",
            "start_time",
            "end_time",
        )
    ):
        meeting = _meeting(day, start, end)
        entry = sections.get(ts_id)
        if entry is None:
            entry = sections[ts_id] = (key or code, label, [])
        if meeting is not None:
            entry[2].append(meeting)

    if not (
        any(is_english_course(course) for course in course_keys)
        or any(is_english_course(course) for course in seats_of)
        or any(is_english_course(entry[0]) for entry in sections.values())
    ):
        return None

    demand = scenario_english_demand(scenario_id)
    failed = Counter(failed) if failed is not None else pass_unplaced(scenario_id)

    placed = []
    placed_count: dict[str, int] = {}
    for course, label, meetings in sections.values():
        if not meetings:  # the section states skip a section with no readable meeting
            continue
        placed.append((course, label, meetings, seats_of.get(course, DEFAULT_SECTION_SEATS)))
        placed_count[course] = placed_count.get(course, 0) + 1
    unplaced = {}
    for course, planned in planned_of.items():
        left = planned - placed_count.get(course, 0) - failed.get(course, 0)
        if left > 0:
            unplaced[course] = [seats_of[course]] * left
    return GreedyEnglishAccess(demand, placed=placed, unplaced=unplaced, failed=failed)


__all__ = [
    "DEFAULT_SECTION_SEATS",
    "GreedyEnglishAccess",
    "english_access_pass",
    "pass_unplaced",
    "record_unplaced",
    "scenario_english_demand",
    "seed_greedy_english_access",
]
