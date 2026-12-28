"""The last day on which the university lets students change their registration, for one term.

It is announced by the university and written here by whoever may change the college's settings.
It stands beside the terms (`AcademicSettings`) with the term it was written for and says nothing
of another: once the next term is planned, the day of the last one is silent by itself.

NO DAY IS NOT "NO LIMIT". Where none is on file the pages say that it is not known here, and
nothing is refused for it.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from django.utils import timezone

from core.models import AcademicSettings
from core.services.real_sections import Term, named

#: How far from today a day may be: one of another year is a slip of the pen. A day that has
#: passed can be written too, by whoever learns of it late.
MOST_BACK = timedelta(days=60)
MOST_AHEAD = timedelta(days=150)


def _row() -> AcademicSettings:
    row, _ = AcademicSettings.objects.get_or_create(pk=1)
    return row


def on_file() -> tuple[Term, date] | None:
    """The day that was written and the term it is for, whichever term that is."""
    row = _row()
    if row.registration_last_day is None:
        return None
    return named(row.registration_last_day_term), row.registration_last_day


def last_day(year: object, term: object) -> date | None:
    """The last day to change registration for this term, None where none is on file."""
    found = on_file()
    if found is None or found[0] != Term(str(year), str(term)):
        return None
    return found[1]


def of_planned_term() -> date | None:
    """The last day for the term being planned: the one students send timetables for."""
    row = _row()
    if row.registration_last_day_term != f"{row.academic_year}/{row.term}":
        return None
    return row.registration_last_day


def is_over(day: date | None, now: datetime | None = None) -> bool:
    """Whether ``day`` has passed. The day itself is still a day to change something."""
    return day is not None and timezone.localdate(now) > day


def bounds(now: datetime | None = None) -> tuple[date, date]:
    """The first and the last day that can be written today."""
    today = timezone.localdate(now)
    return today - MOST_BACK, today + MOST_AHEAD


def set_day(term: Term, day: date) -> None:
    """Write the day for ``term``, in the place of whatever stood there."""
    _row()
    AcademicSettings.objects.filter(pk=1).update(
        registration_last_day=day, registration_last_day_term=str(term)
    )


def take_away() -> None:
    """No day is on file any more."""
    AcademicSettings.objects.filter(pk=1).update(
        registration_last_day=None, registration_last_day_term=""
    )


__all__ = [
    "bounds",
    "is_over",
    "last_day",
    "of_planned_term",
    "on_file",
    "set_day",
    "take_away",
]
