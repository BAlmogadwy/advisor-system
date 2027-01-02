"""A day and a moment as people say them on a page: 3 January, Sunday 3 January, 3 January 10:12.

Django's Arabic formats add marks and other digits. The year is said only when it is another one;
on a letter a day always has its year (``extensions.dates``).
"""

from __future__ import annotations

from datetime import date, datetime

from django.utils import timezone

MONTHS: tuple[tuple[str, str], ...] = (
    ("January", "يناير"),
    ("February", "فبراير"),
    ("March", "مارس"),
    ("April", "أبريل"),
    ("May", "مايو"),
    ("June", "يونيو"),
    ("July", "يوليو"),
    ("August", "أغسطس"),
    ("September", "سبتمبر"),
    ("October", "أكتوبر"),
    ("November", "نوفمبر"),
    ("December", "ديسمبر"),
)
#: Monday first, as Python counts them.
WEEKDAYS: tuple[tuple[str, str], ...] = (
    ("Monday", "الاثنين"),
    ("Tuesday", "الثلاثاء"),
    ("Wednesday", "الأربعاء"),
    ("Thursday", "الخميس"),
    ("Friday", "الجمعة"),
    ("Saturday", "السبت"),
    ("Sunday", "الأحد"),
)


def as_day(value: date | datetime) -> date:
    """The day of a moment, in the site's own time zone."""
    if isinstance(value, datetime):
        return timezone.localdate(value)
    return value


def day(value: date | datetime | None, language: str) -> str:
    """3 January, or 3 January 2026 in another year."""
    if value is None:
        return ""
    the_day = as_day(value)
    said = f"{the_day.day} {MONTHS[the_day.month - 1][language == 'ar']}"
    return said if the_day.year == timezone.localdate().year else f"{said} {the_day.year}"


def weekday(value: date | datetime, language: str) -> str:
    """Sunday 3 January: a day that somebody has to keep in mind."""
    return f"{WEEKDAYS[as_day(value).weekday()][language == 'ar']} {day(value, language)}"


def moment(value: datetime | None, language: str) -> str:
    """3 January 10:12."""
    if value is None:
        return ""
    return f"{day(value, language)} {timezone.localtime(value):%H:%M}"


__all__ = ["MONTHS", "WEEKDAYS", "as_day", "day", "moment", "weekday"]
