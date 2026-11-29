"""The greedy placer's English access ledger, seeded from the database.

Design ``docs/ENGLISH-ACCESS-DOR.md`` E.21-E.24. ``auto_place_board`` calls
:func:`seed_greedy_english_access` once at the start of each call (only with
``TIMETABLE_ENGLISH_ACCESS_RULE`` on) and asks the returned
:class:`GreedyEnglishAccess` three things per candidate option of a section:

- :meth:`GreedyEnglishAccess.rank`, ``english_access_guard_rank`` of the
  ledger's delta: the change in ``V`` if the section is placed there;
- :meth:`GreedyEnglishAccess.imbalance`, ``|seats_AM - seats_PM|`` of an
  English course after the option (the bundle balance, E.23);

and commits the chosen option with :meth:`GreedyEnglishAccess.commit`.

The seed reads (as ``build_section_states_for_scenario`` does) every
``SectionPlacement`` on every board of the scenario, one section per
``TermSection`` with the union of its board copies and ``max_per_section`` of
its budget as its seats (40 without a budget); each planned section of a
budget not placed yet anywhere in the scenario is projected as N seats at
``max_per_section`` (an unplaced English seat may sit in either bundle, so an
empty board has ``V = 0``); the demand is ``load_scenario_course_demands``.

``auto_place_board`` writes each placement as it is chosen, so a call seeded
after an earlier board's call sees that board: no ledger is carried between
calls.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from core.services.timetable_english_access import (
    CLASS_A,
    CLASS_P,
    EnglishAccessLedger,
    EnglishDemand,
    _count,
    _english_courses,
    _facts,
    english_access_guard_rank,
    is_english_course,
    occ_class,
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


class GreedyEnglishAccess:
    """The English access rule as one ``auto_place_board`` call sees it.

    ``placed`` are ``(course, label, meetings, seats)`` rows of the sections on
    the scenario's boards, ``unplaced`` maps a course to the seats of each
    planned section not placed yet. :meth:`rank` and :meth:`imbalance` price an
    option by its class only (:meth:`option_class`, cached per option object);
    the ledger caches its delta per ``(course, class, seats)`` until the next
    :meth:`commit`.
    """

    def __init__(
        self,
        demand: EnglishDemand,
        *,
        placed: Iterable[tuple[str, str, list[Any], int]] = (),
        unplaced: Mapping[str, Iterable[int]] | None = None,
    ) -> None:
        self.demand = demand
        self._rows: list[tuple[str, int, int]] = []
        self._labels: set[tuple[str, str]] = set()
        self._bundle_seats: dict[str, list[int]] = {}
        for course, label, meetings, seats in placed:
            row = (course, occ_class(meetings), int(seats))
            self._rows.append(row)
            self._labels.add((course, label))
            self._add_bundle_seats(*row)
        self._projected: dict[str, list[int]] = {
            course: [int(b) for b in blocks]
            for course, blocks in (unplaced or {}).items()
            if blocks
        }
        self.ledger = EnglishAccessLedger(demand, placed=self._rows, unplaced=self._projected)
        self.violations_at_start = self.ledger.violations
        self._classes: dict[int, tuple[Any, int]] = {}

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
        cls = self.option_class(option)
        delta = self.ledger.apply(course, meetings=option, seats=seats)
        row = (course, cls, seats)
        self._rows.append(row)
        self._labels.add((course, label))
        blocks = self._projected.get(course)
        if blocks:
            blocks.remove(seats if seats in blocks else blocks[0])
            if not blocks:
                del self._projected[course]
        self._add_bundle_seats(*row)
        return delta

    def widens_a_placed_section(self, course: str, label: str) -> bool:
        return (course, label) in self._labels

    def _add_bundle_seats(self, course: str, cls: int, seats: int) -> None:
        if cls in (CLASS_P, CLASS_A) and is_english_course(course):
            bundle = self._bundle_seats.setdefault(course, [0, 0])
            bundle[0 if cls == CLASS_P else 1] += seats

    # ── report ───────────────────────────────────────────────────────
    @property
    def violations(self) -> int:
        return self.ledger.violations

    def blocked_students(self) -> int:
        """``B`` on the ledger's board: (student, English course) pairs with ``F_i = ∅``.

        Same projection as ``V`` (a planned section not placed yet is N seats).
        """
        seats: dict[str, list[int]] = {}
        for course, cls, n in self._rows:
            seats.setdefault(course, [0, 0, 0, 0])[cls] += n
        facts = {}
        for course in set(seats) | set(self._projected):
            course_facts = _facts(
                seats.get(course, [0, 0, 0, 0]), sum(self._projected.get(course, ()))
            )
            if course_facts is not None:
                facts[course] = course_facts
        lookup = facts.get
        return sum(
            _count(english, facts[english], lookup, self.demand).free_students[0]
            for english in _english_courses(facts)
        )

    def report(self) -> dict[str, Any]:
        """``result["english_access"]`` (JSON-ready).

        ``violations`` and ``blocked_students`` are V and B of the scenario's
        boards after this call, every planned section not placed yet projected
        as N seats (none left once every board is placed);
        ``violations_at_start`` is V when the call began, ``projected_sections``
        the planned sections still unplaced.
        """
        return {
            "violations": self.violations,
            "blocked_students": self.blocked_students(),
            "violations_at_start": self.violations_at_start,
            "projected_sections": sum(len(blocks) for blocks in self._projected.values()),
        }


def seed_greedy_english_access(
    scenario_id: int, *, course_keys: Iterable[str] = ()
) -> GreedyEnglishAccess | None:
    """The ledger for one ``auto_place_board`` call of ``scenario_id``.

    None when nothing English is in play: no demand row names an English course
    and no course of ``course_keys`` (the board's) is English. Every delta would
    be 0 and no bundle would be balanced, so the call places as without the rule.
    """
    from core.models import ScenarioSectionBudget, SectionPlacement
    from core.services.timetable_demand import load_scenario_course_demands

    demand = EnglishDemand.from_demand_rows(load_scenario_course_demands(scenario_id))
    if not any(is_english_course(course) for course in demand.courses) and not any(
        is_english_course(course) for course in course_keys
    ):
        return None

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

    placed = []
    placed_count: dict[str, int] = {}
    for course, label, meetings in sections.values():
        if not meetings:  # the section states skip a section with no readable meeting
            continue
        placed.append((course, label, meetings, seats_of.get(course, DEFAULT_SECTION_SEATS)))
        placed_count[course] = placed_count.get(course, 0) + 1
    unplaced = {
        course: [seats_of[course]] * (planned - placed_count.get(course, 0))
        for course, planned in planned_of.items()
        if planned > placed_count.get(course, 0)
    }
    return GreedyEnglishAccess(demand, placed=placed, unplaced=unplaced)


__all__ = ["DEFAULT_SECTION_SEATS", "GreedyEnglishAccess", "seed_greedy_english_access"]
