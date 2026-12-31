"""Days as people read them, on a page and on a letter.

Django's Arabic formats add marks and other digits, and a day written 2027-01-17 is hard to say.
So a day is its number, the month's name and the year: 17 January 2027, 17 يناير 2027.
"""

from __future__ import annotations

from datetime import date, datetime

from django.utils import timezone
from django.utils.html import format_html
from django.utils.safestring import SafeString
from hijridate import Gregorian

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
HIJRI_MONTHS: tuple[str, ...] = (
    "محرم",
    "صفر",
    "ربيع الأول",
    "ربيع الآخر",
    "جمادى الأولى",
    "جمادى الآخرة",
    "رجب",
    "شعبان",
    "رمضان",
    "شوال",
    "ذو القعدة",
    "ذو الحجة",
)


def as_day(value: date | datetime) -> date:
    """The day of a moment, in the site's own time zone."""
    if isinstance(value, datetime):
        return timezone.localdate(value)
    return value


def plain(value: date | datetime | None, language: str) -> str:
    """17 January 2027."""
    if value is None:
        return ""
    day = as_day(value)
    return f"{day.day} {MONTHS[day.month - 1][language == 'ar']} {day.year}"


def told(value: date | datetime | None, language: str) -> SafeString:
    """The same for a page: kept on one line, with the day for a machine to read."""
    if value is None:
        return SafeString("")
    return format_html(
        '<time class="ext-day" datetime="{}">{}</time>',
        as_day(value).isoformat(),
        plain(value, language),
    )


def gregorian_on_paper(day: date) -> str:
    """17 يناير 2027م"""
    return f"{plain(day, 'ar')}م"


def hijri_on_paper(day: date) -> str:
    """9 شعبان 1448هـ, by the calendar of Umm al-Qura."""
    hijri = Gregorian.fromdate(day).to_hijri()
    return f"{hijri.day} {HIJRI_MONTHS[hijri.month - 1]} {hijri.year}هـ"


__all__ = ["as_day", "gregorian_on_paper", "hijri_on_paper", "plain", "told"]
