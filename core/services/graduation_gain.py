"""Which courses bring a student's graduation forward if they are added to this term.

The same forecast as the student's own graduation page, run twice: from the timetable
the student has, and from that timetable with the course in it. Both plan the later
terms with the same credit cap, so the course is the only difference between them.

Read-only. It answers for the study plan alone: whether a section is open, has a seat or
fits the student's week is for the caller to ask.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from core.services.credit_policy import REGULATORY_MAX_CREDITS
from core.services.student_graduation import (
    REGISTERED_TIMETABLE,
    _programme_plan_rows,
    build_graduation_report,
)


@dataclass(frozen=True)
class GraduationGain:
    #: Main terms fewer until the plan is complete.
    terms_sooner: int
    #: The timetable has no room for it: it helps only in the place of another course.
    needs_swap: bool


def graduation_gains(
    student_id: int,
    year: int,
    term: int,
    codes: Iterable[str],
    *,
    query_cache: dict[object, object] | None = None,
) -> dict[str, GraduationGain]:
    """The courses of ``codes`` that shorten the way to graduation, each tried alone.

    The caller has checked that the student may take them this term. A course that would
    take the term over the most hours a student may register counts only if it still
    helps in the place of one course the student has now.
    """
    cache: dict[object, object] = query_cache if query_cache is not None else {}

    def forecast(courses: list[dict] | None) -> dict:
        return build_graduation_report(
            student_id,
            year,
            term,
            planning_baseline_kind=REGISTERED_TIMETABLE,
            _current_courses_override=courses,
            _query_cache=cache,
            _terms_only=True,
        )

    now = forecast(None)
    terms_now = now.get("estimated_additional_terms")
    if not terms_now:
        # No plan, a plan the forecast cannot finish, or nothing left after this term.
        return {}
    current = now["planning_baseline_courses_assumed_passed"]
    hours = int(now["registered_credits_now"])
    plan = _programme_plan_rows(now["program"], cache)

    def sooner(courses: list[dict]) -> int:
        terms = forecast(courses).get("estimated_additional_terms")
        return 0 if terms is None else max(0, terms_now - terms)

    gains: dict[str, GraduationGain] = {}
    for code in codes:
        row = plan.get(code)
        if row is None:
            continue
        course = {"code": code, "name": row["name"], "credits": row["credits"], "section": ""}
        best = sooner([*current, course])
        room = REGULATORY_MAX_CREDITS - hours - row["credits"]
        needs_swap = room < 0
        if best and needs_swap:
            best = max(
                (
                    sooner([*(kept for kept in current if kept is not dropped), course])
                    for dropped in current
                    if room + int(dropped["credits"]) >= 0
                ),
                default=0,
            )
        if best:
            gains[code] = GraduationGain(terms_sooner=best, needs_swap=needs_swap)
    return gains
