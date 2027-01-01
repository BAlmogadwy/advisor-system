"""How the pages write a term, a number of hours, and a name.

``{% load terms %}{% term_name year term %}`` gives "Term 1, 1448" or «الفصل 1، 1448»,
``{% hours_name 3 %}`` gives "3 hours" or «3 ساعات», and ``{{ name|course_name }}`` and
``{{ name|person_name }}`` write a name that is recorded in capitals in a reader's letters.
"""

from __future__ import annotations

from django import template
from django.utils.translation import get_language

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


@register.simple_tag
def term_name(academic_year: object, term: object) -> str:
    return f"الفصل {term}، {academic_year}" if _arabic() else f"Term {term}, {academic_year}"


@register.simple_tag
def hours_name(hours: int) -> str:
    if _arabic():
        return arabic_count(hours, _HOURS)
    return f"{hours} hour{'' if hours == 1 else 's'}"
