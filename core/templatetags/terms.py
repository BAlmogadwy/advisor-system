"""How the pages write a term, a number of hours, and a name.

``{% load terms %}{% term_name year term %}`` gives "Term 1, 1448" or «الفصل 1، 1448»,
``{% hours_name 3 %}`` gives "3 hours" or «3 ساعات», and ``{{ name|course_name }}`` and
``{{ name|person_name }}`` write a name that is recorded in capitals in a reader's letters.
``{{ when|said_day }}`` and ``{{ when|said_moment }}`` give "3 January" and "3 January 10:12", and
``{{ name|letter }}`` the letter that stands for a person in an ``.avatar``. ``{{ 3965|figure }}``
gives "3,965", as the scripts of the pages do.
"""

from __future__ import annotations

from datetime import date, datetime

from django import template
from django.utils import timezone
from django.utils.html import format_html
from django.utils.safestring import SafeString
from django.utils.translation import get_language

from core.services import days_said
from core.services.readable_names import course_name, person_name
from core.services.student_home_cards import arabic_count

register = template.Library()
register.filter("course_name", course_name)
register.filter("person_name", person_name)

_HOURS = {
    "zero": "ساعات",
    "one": "ساعة واحدة",
    "two": "ساعتان",
    "few": "ساعات",
    "many": "ساعة",
    "other": "ساعة",
}


def _arabic() -> bool:
    return (get_language() or "").startswith("ar")


def _language() -> str:
    return "ar" if _arabic() else "en"


@register.filter
def said_day(value: date | datetime | None) -> SafeString | str:
    if value is None:
        return ""
    the_day = days_said.as_day(value)
    return format_html(
        '<time datetime="{}">{}</time>', the_day.isoformat(), days_said.day(value, _language())
    )


@register.filter
def said_moment(value: datetime | None) -> SafeString | str:
    if value is None:
        return ""
    return format_html(
        '<time datetime="{}">{}</time>',
        timezone.localtime(value).isoformat(timespec="minutes"),
        days_said.moment(value, _language()),
    )


@register.filter
def figure(value: object) -> object:
    return f"{value:,}" if isinstance(value, int) else value


#: What stands before a name and is not one.
_TITLES = ("dr", "prof", "eng", "mr", "mrs", "ms", "د", "أ", "م", "الدكتور", "الدكتورة")


@register.filter
def letter(name: object) -> str:
    words = str(name or "").split()
    while len(words) > 1 and words[0].rstrip(".").casefold() in _TITLES:
        words = words[1:]
    return words[0][:1].upper() if words else ""


@register.simple_tag
def term_name(academic_year: object, term: object) -> str:
    return f"الفصل {term}، {academic_year}" if _arabic() else f"Term {term}, {academic_year}"


@register.simple_tag
def hours_name(hours: int) -> str:
    if _arabic():
        return arabic_count(hours, _HOURS)
    return f"{hours} hour{'' if hours == 1 else 's'}"
