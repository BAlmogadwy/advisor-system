"""A day and a moment as people say them on a page: 3 January, 3 January 10:12.

Django's Arabic formats add marks and other digits. The year is said only when it is another one;
on a letter a day always has its year (``extensions.dates``).
"""

from __future__ import annotations

from datetime import date, datetime

from django.utils import timezone

from core.services.extensions.dates import MONTHS, as_day


def day(value: date | datetime | None, language: str) -> str:
    """3 January, or 3 January 2026 in another year."""
    if value is None:
        return ""
    the_day = as_day(value)
    said = f"{the_day.day} {MONTHS[the_day.month - 1][language == 'ar']}"
    return said if the_day.year == timezone.localdate().year else f"{said} {the_day.year}"


def moment(value: datetime | None, language: str) -> str:
    """3 January 10:12."""
    if value is None:
        return ""
    return f"{day(value, language)} {timezone.localtime(value):%H:%M}"


__all__ = ["as_day", "day", "moment"]
