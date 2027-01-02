"""Which department of the college teaches a course: the letters of its code name a programme."""

from __future__ import annotations

import re
from collections.abc import Mapping

from core.models import Department, Programme
from core.services.section_planning import LOCAL_DEPARTMENTS

#: The letters of a course code where the programme of that name is written otherwise.
_PROGRAMME_OF_LETTERS = {"CYB": "CYP"}


def programme_of(code: str) -> str:
    """The programme that the letters of a course code name, '' for another college's course."""
    letters = re.match(r"[A-Z]*", code)
    word = letters[0] if letters else ""
    return _PROGRAMME_OF_LETTERS.get(word, word) if word in LOCAL_DEPARTMENTS else ""


def homes() -> dict[str, str]:
    """The department of each programme, both as codes."""
    return dict(Programme.objects.values_list("code", "department__code"))


def taught_by(code: str, homes: Mapping[str, str]) -> str:
    """The department that teaches a course, '' when that is another college's."""
    return homes.get(programme_of(code), "")


def programmes_of(department: str, homes: Mapping[str, str]) -> list[str]:
    """The programmes of a department."""
    return sorted(code for code, home in homes.items() if home == department)


def names() -> dict[str, tuple[str, str]]:
    """The name of the department of each programme, in English and in Arabic."""
    rows = Programme.objects.values_list("code", "department__name", "department__name_ar")
    return {code: (name, name_ar) for code, name, name_ar in rows}


def titles() -> dict[str, dict[str, str]]:
    """The name of each department by its own code, for a page that writes both languages."""
    rows = Department.objects.values_list("code", "name", "name_ar")
    return {code: {"name": name, "name_ar": name_ar} for code, name, name_ar in rows}


__all__ = ["homes", "names", "programme_of", "programmes_of", "taught_by", "titles"]
