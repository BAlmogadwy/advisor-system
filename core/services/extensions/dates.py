"""Days as a letter prints them, and as the pages of the services say them.

A day is its number, the month's name and the year: 17 January 2027, 17 يناير 2027. A page says it
without the year while it is this one (``core.services.days_said``).
"""

from __future__ import annotations

from datetime import date, datetime

from django.utils.html import format_html
from django.utils.safestring import SafeString
from hijridate import Gregorian

from core.services.days_said import MONTHS, as_day
from core.services.days_said import day as day_said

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


def plain(value: date | datetime | None, language: str) -> str:
    """17 January 2027."""
    if value is None:
        return ""
    day = as_day(value)
    return f"{day.day} {MONTHS[day.month - 1][language == 'ar']} {day.year}"


def told(value: date | datetime | None, language: str, *, whole: bool = False) -> SafeString:
    """A day for a page: kept on one line, with the day for a machine to read. ``whole``: with its
    year always, where it is compared with the paper."""
    if value is None:
        return SafeString("")
    return format_html(
        '<time class="ext-day" datetime="{}">{}</time>',
        as_day(value).isoformat(),
        plain(value, language) if whole else day_said(value, language),
    )


def gregorian_on_paper(day: date) -> str:
    """17 يناير 2027م"""
    return f"{plain(day, 'ar')}م"


def hijri_on_paper(day: date) -> str:
    """9 شعبان 1448هـ, by the calendar of Umm al-Qura."""
    hijri = Gregorian.fromdate(day).to_hijri()
    return f"{hijri.day} {HIJRI_MONTHS[hijri.month - 1]} {hijri.year}هـ"


__all__ = ["as_day", "gregorian_on_paper", "hijri_on_paper", "plain", "told"]
