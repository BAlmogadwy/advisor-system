"""English bundle plans: how many of an English course's sections a build puts in the morning.

Owner decision D19 (2026-12-21, ``docs/ENGLISH-ACCESS-DOR.md``): splitting the
intensive English sections between the AM and PM bundles is NOT mandatory. Each
English section has its own teacher, so two sections may meet at the same time,
and Generate chooses all-morning, all-afternoon or a split by the score of the
finished timetable (``timetable_optimizer_v2`` surveys the arrangements inside
:func:`english_bundle_survey`; ``timetable_v2_runner`` finishes the best ones),
not by a rule.

A plan maps an English course key to the number of its sections a build places
in the morning. Inside :func:`english_bundle_plan` the placers (the greedy and
the per-board solver) give a planned course's section only the options of its
planned bundle: the section at position ``i`` among the course's sections the
board still has to place (``board_names_to_place`` order, which is the order both
placers use) is AM when ``i < plan[course]`` and PM otherwise. A course the plan
does not name, and every non-English course, keep every option. When no option
of the planned bundle is left (blocked slots, teaching-time rules) the section
keeps all of its options: a plan steers a build, it never leaves a section
unplaced.

Outside a plan (the default) nothing changes: every caller sees ``None``.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from core.services.timetable_course_policy import (
    ENGLISH_INTENSIVE_POLICY,
    get_course_meeting_policy,
)

AM = "AM"
PM = "PM"

_PLAN: ContextVar[Mapping[str, int] | None] = ContextVar("english_bundle_plan", default=None)
_SURVEY: ContextVar[bool] = ContextVar("english_bundle_survey", default=False)


@contextmanager
def english_bundle_survey(wanted: bool = True) -> Iterator[None]:
    """Inside (``wanted``), Generate surveys the other English arrangements. The
    runner asks for it on the run whose survey it will finish; no other caller of
    Generate pays for the survey's builds."""
    token = _SURVEY.set(bool(wanted))
    try:
        yield
    finally:
        _SURVEY.reset(token)


def survey_wanted() -> bool:
    return _SURVEY.get()


@contextmanager
def english_bundle_plan(plan: Mapping[str, int] | None) -> Iterator[None]:
    """Place under ``plan`` (``{course_key: sections in the morning}``) inside the block.

    ``None`` or an empty mapping is no plan, so a caller can always wrap its
    placement call and pass what it has.
    """
    token = _PLAN.set(dict(plan) if plan else None)
    try:
        yield
    finally:
        _PLAN.reset(token)


def active_plan() -> Mapping[str, int] | None:
    """The plan in force, or ``None``."""
    return _PLAN.get()


def bundle_of(meetings: Iterable[Any]) -> str | None:
    """``"AM"`` or ``"PM"`` for a complete English weekly pattern, else ``None``.

    ``meetings`` are option dicts (``day``/``start``/``end``) or meeting objects,
    anything :meth:`CourseMeetingPolicy.pattern_for` reads.
    """
    pattern = ENGLISH_INTENSIVE_POLICY.pattern_for(meetings)
    if pattern is None:
        return None
    name = pattern.pattern_id.rsplit("_", 1)[-1]
    return name if name in (AM, PM) else None


def planned_bundle(course_key: str, position: int) -> str | None:
    """The bundle the plan in force gives the section at ``position``, or ``None``."""
    plan = _PLAN.get()
    if not plan or course_key not in plan:
        return None
    return AM if position < int(plan[course_key]) else PM


def restrict_to_plan(course_key: str, position: int, options: Sequence[Any]) -> list[Any]:
    """``options`` of an English section narrowed to its planned bundle.

    Unchanged (as a new list) without a plan for ``course_key``, for a course
    without the English policy, or when no option of the planned bundle is left.
    """
    options = list(options)
    want = planned_bundle(course_key, position)
    if want is None or get_course_meeting_policy(course_key) is not ENGLISH_INTENSIVE_POLICY:
        return options
    kept = [option for option in options if bundle_of(option) == want]
    return kept or options
