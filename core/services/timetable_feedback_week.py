"""The timetable expected of a student, as it is now: beside a case of feedback about it, for the
staff who answer and for the student who sent it."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any

from django.utils.html import format_html_join
from django.utils.safestring import SafeString

from core.services import timetable_feedback as feedback
from core.services import timetable_feedback_copy as copy
from core.services.student_home_week import home_week
from core.services.student_term_timetable import (
    StudentTermTimetable,
    read_student_term_timetable,
)

#: The days as the week has them.
_ORDER = {day: place for place, day in enumerate(copy.DAY)}


def times(meetings: Iterable[tuple[str, str, str, str]], language: str) -> SafeString:
    """'Sunday 09:00–10:15, Tuesday 09:00–10:15', each day kept together with its hours."""
    in_order = sorted(meetings, key=lambda one: (_ORDER.get(one[0], len(_ORDER)), one[1]))
    return format_html_join(
        copy.strings(language)["list_separator"],
        '<span class="fbk-when">{} <bdi dir="ltr">{}–{}</bdi></span>',
        ((copy.day_label(day, language), start, end) for day, start, end, _room in in_order),
    )


def drawn(
    timetable: StudentTermTimetable,
    sections: Sequence[feedback.SeenSection],
    language: str,
    *,
    key: str,
) -> dict[str, Any]:
    """An expected timetable that was read, as the page draws it: its week, which is nothing where it
    holds no section, and what is in it on no day."""
    week = None
    if sections:
        shown = home_week(timetable.forecast_rows, key=key, hues={}, language=language)
        week = {
            **shown["week"],
            "lines": [
                {
                    "code": section.course_key,
                    "section": section.section,
                    "times": times(section.meetings, language),
                }
                for section in sections
            ],
        }
    return {
        "week": week,
        "untimed": [
            f"{section.course_key} {section.section}"
            for section in sections
            if not section.meetings
        ],
    }


def expected_now(student_id: int, programme: object, language: str, *, key: str) -> dict[str, Any]:
    """The expected timetable of the term that is being planned. Raises `TimetableUnavailable`,
    never an empty week in its place."""
    academic_year, term = feedback.planning_term()
    timetable = read_student_term_timetable(student_id, academic_year, term)
    sections = feedback.seen_sections(timetable, programme=str(programme or ""), language=language)
    return {
        "fingerprint": feedback.forecast_fingerprint(
            academic_year=academic_year,
            term=term,
            forecast_class=timetable.forecast_class,
            sections=sections,
        ),
        "registered": timetable.has_registration,
        **drawn(timetable, sections, language, key=key),
    }


__all__ = ["drawn", "expected_now", "times"]
