"""Is a room left for every class? The shared rooms of a timetable, counted by size.

The searches of the optimiser move classes without a look at the rooms, which are given
out at the end. The planning of whole weeks (``timetable_group_week``) counts them, so its
week has a room for every class as far as there is one. This count keeps it so in the
steps after it (docs/TIMETABLE-CONSTRAINTS.md §1.7): inside a :func:`room_supply_scope`
every evaluation says for how many minutes a week classes stand without a room
(``quality_score["minutes_without_room"]``), and no optional step adds to them unless it
seats many students (``lost_room_refuses``).

It only counts: at each moment the largest class takes the largest room of its kind. Which
class gets which room is decided as before.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from itertools import pairwise
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.models import TimetableScenario
    from core.services.timetable_assignment_models import SectionState


@dataclass(frozen=True)
class RoomSupply:
    """The rooms one timetable may use, and what tells its labs from its lectures."""

    #: The chairs of each room, by kind ("lab", "lecture").
    rooms: Mapping[str, Sequence[int]]
    #: Each course's credit hours.
    credits: Mapping[str, int]

    def minutes_without_room(self, sections: Iterable[SectionState]) -> int:
        """The minutes a week in which a class has no room, all classes together. A class
        that no room of its kind can hold is left out: it has no better and no worse hour."""
        from core.services.timetable_rooming import _room_type_for_credit_duration

        classes: dict[tuple[str, int], list[tuple[int, int, int]]] = defaultdict(list)
        for section in sections:
            if not section.uses_shared_room or section.is_online or section.delivery_is_online:
                continue
            chairs, credits = section.room_demand(), self.credits.get(section.course_code) or 3
            # A section that stands on two boards has its classes twice, and one room.
            for day, start, end in {(m.day, m.start_min, m.end_min) for m in section.meetings}:
                kind = _room_type_for_credit_duration(credits, end - start)
                if chairs <= max(self.rooms.get(kind, ()), default=-1):
                    classes[kind, day].append((start, end, chairs))
        missing = 0
        for (kind, _day), here in classes.items():
            moments = sorted({moment for start, end, _chairs in here for moment in (start, end)})
            for since, until in pairwise(moments):
                asked = [chairs for start, end, chairs in here if start <= since and until <= end]
                missing += (until - since) * _too_many(asked, self.rooms[kind])
        return missing


def _too_many(asked: Iterable[int], rooms: Iterable[int]) -> int:
    """How many of the classes that ask for so many chairs at one moment get no room."""
    free, missing = sorted(rooms), 0
    for chairs in sorted(asked, reverse=True):
        # The largest room that is left: what does not fit there fits nowhere.
        if free and free[-1] >= chairs:
            free.pop()
        else:
            missing += 1
    return missing


def rooms_by_kind(scenario: TimetableScenario) -> dict[str, list[int]]:
    """The chairs of the rooms the boards of the timetable may use, by kind. Empty: no rooms
    are known, and then the site gives none either."""
    from core.models import DeliveryBoard
    from core.services.timetable_rooming import get_programme_rooms

    programmes = {
        programme.strip()
        for names in DeliveryBoard.objects.filter(scenario=scenario).values_list(
            "program", flat=True
        )
        for programme in (names or "").split(",")
        if programme.strip()
    }
    rooms: dict[str, list[int]] = defaultdict(list)
    for room in get_programme_rooms(sorted(programmes)):
        if scenario.gender not in ("M", "F") or room["section"] == scenario.gender:
            rooms[room["room_type"]].append(room["capacity"])
    return dict(rooms)


def credits_by_course(scenario_id: int) -> dict[str, int]:
    """The credit hours of each course of the timetable: a long class of 4 is a lab."""
    from core.models import ScenarioSectionBudget

    return {
        budget.course_key or budget.course_code: budget.credit_hours
        for budget in ScenarioSectionBudget.objects.filter(scenario_id=scenario_id)
    }


# ── The scope: the rooms in force ────────────────────────────────────────

_IN_FORCE: ContextVar[RoomSupply | None] = ContextVar("room_supply", default=None)


@contextmanager
def room_supply_scope(scenario_id: int) -> Iterator[None]:
    """Inside, the evaluations count the rooms of ``scenario_id``. Without the switch
    (``is_group_week_active``) or without any known room they count nothing. A timetable that
    avoids late classes has its rooms here without the switch too: the step that moves those
    classes asks for them (``timetable_late_class_moves``)."""
    from core.services.timetable_flags import is_group_week_active
    from core.services.timetable_late_classes import avoiding_late_classes

    supply = None
    if is_group_week_active() or avoiding_late_classes():
        from core.models import TimetableScenario

        rooms = rooms_by_kind(TimetableScenario.objects.get(pk=scenario_id))
        supply = RoomSupply(rooms, credits_by_course(scenario_id)) if rooms else None
    token = _IN_FORCE.set(supply)
    try:
        yield
    finally:
        _IN_FORCE.reset(token)


def rooms_in_force() -> RoomSupply | None:
    """The rooms of the scope, or None: nothing is counted."""
    return _IN_FORCE.get()


__all__ = [
    "RoomSupply",
    "credits_by_course",
    "room_supply_scope",
    "rooms_by_kind",
    "rooms_in_force",
]
