"""Avoid late classes: a choice of each timetable (owner, 2026-12-31: "Let staff choose").

The tick "Avoid late classes" of the Generate window is kept with the timetable
(``TimetableScenario.avoid_late_classes``), off unless staff tick it. A timetable with it is
generated, rebuilt and optimised so that few classes start late. It is a wish, never a rule
(docs/TIMETABLE-CONSTRAINTS.md §2.5): a late hour stays free to use, and a class goes there when a
student would lose a seat otherwise.

Inside :func:`late_classes_scope` every evaluation of a run counts the late classes
(``quality_score["late_classes"]``). Whole weeks are planned for it, for one department too
(``is_planned_by_groups``). The planning and the rankings charge ``LATE_CLASS`` for each late
class, a step of its own moves those that are left in a timetable of one department
(``timetable_late_class_moves``), and no optional step adds one unless it buys something that
comes first (``late_class_refuses``). Without the tick nothing is counted and every run is as
before.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from core.services.timetable_assignment_models import SectionMeeting, SectionState

#: A class is late when it starts at a quarter to four or later: 16:00 and 16:30 in the usual
#: times, 15:50 where the last class of the day starts then.
LATE_FROM = 15 * 60 + 45


def is_late(start_min: int) -> bool:
    return start_min >= LATE_FROM


def late_meetings(meetings: Iterable[SectionMeeting]) -> int:
    """How many classes of one section's week start late."""
    return len({(m.day, m.start_min) for m in meetings if is_late(m.start_min)})


def late_classes(sections: Iterable[SectionState]) -> int:
    """How many classes a week start late on campus. Nobody stays there for an online one."""
    return sum(
        late_meetings(section.meetings)
        for section in sections
        if not (section.is_online or section.delivery_is_online)
    )


# ── The scope: the choice in force ───────────────────────────────────────

_IN_FORCE: ContextVar[bool] = ContextVar("avoid_late_classes", default=False)


@contextmanager
def late_classes_scope(scenario_id: int) -> Iterator[None]:
    """Inside, the evaluations count the late classes if ``scenario_id`` avoids them."""
    from core.models import TimetableScenario

    avoid = TimetableScenario.objects.filter(pk=scenario_id, avoid_late_classes=True).exists()
    token = _IN_FORCE.set(avoid)
    try:
        yield
    finally:
        _IN_FORCE.reset(token)


def avoiding_late_classes() -> bool:
    return _IN_FORCE.get()


__all__ = [
    "LATE_FROM",
    "avoiding_late_classes",
    "is_late",
    "late_classes",
    "late_classes_scope",
    "late_meetings",
]
