"""What an extension says about itself, and how a refusal is told."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from core.models import Department, DepartmentExtension

#: The same words in English and in Arabic.
Words = tuple[str, str]


class Refused(Exception):
    """Something that was not done, and why. ``status`` is the HTTP answer, ``said`` fills the
    sentence of ``code``."""

    def __init__(self, code: str, *, status: int = 409, **said: object) -> None:
        super().__init__(code)
        self.code = code
        self.status = status
        self.said: Mapping[str, object] = said


@dataclass(frozen=True)
class Missing:
    """One thing a department has to do before students can use an extension."""

    #: The part of the settings page where it is done.
    part: str
    words: Words


@dataclass(frozen=True)
class Extension:
    """One service a department can switch on. The registry holds one of these for each."""

    key: str
    #: The series its requests are numbered in: TRN-2027-00012.
    prefix: str
    name: Words
    #: One of what it gives, as a student asks for it.
    single: Words
    about: Words
    #: The path of its icon in the menus, drawn in a box of 24 by 24.
    icon: str
    #: The abilities it takes to see its requests, to answer them, to decide on an exception and
    #: to change its settings.
    view: str
    handle: str
    decide: str
    manage: str
    #: URL names: the student's page, the department's list and, with a department's code, the
    #: settings and the page as a student sees it.
    student_page: str
    staff_page: str
    settings_page: str
    example_page: str
    #: What a department still has to do before it can be switched on.
    missing: Callable[[Department], list[Missing]]
    #: The programmes whose students take part, from the department's row alone: the menu of
    #: every student page asks.
    programmes: Callable[[DepartmentExtension], frozenset[str]]
    #: The line on a student's home page, by their number and the language: the newest answer
    #: that was not read yet, as title, body, url and link.
    home: Callable[[int, str], dict[str, Any] | None]
    #: What one student asked for, by their number and the language, a row each for the list of all
    #: they asked for: reference, url, title, state, tone, sent and unread (`student_asks.Asked`).
    asked: Callable[[int, str], list[dict[str, Any]]]
