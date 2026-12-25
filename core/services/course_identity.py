from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from functools import cached_property

from core.services.arabic_text import normalise
from core.services.student_helpers import normalize_code

#: What `SharedCodes` says of a name rests on at least this many registered students...
_ENOUGH = 10
#: ...of whom fewer than one in this many sit across.
_ONE_IN = 10


def normalize_course_name(value: object | None) -> str:
    """Return a stable planner-safe name fragment."""
    text = str(value or "").replace("\u00a0", " ").strip().upper()
    text = re.sub(r"\s+", "_", text)
    text = re.sub(r"[^A-Z0-9_]+", "", text)
    return text.strip("_")


def registrar_course_name(value: object | None) -> str:
    """The registrar's name of a course as it is compared: its letters and digits, however they
    are written. `normalize_course_name` is for the plans, and keeps no Arabic letter."""
    return "".join(filter(str.isalnum, normalise(str(value or "")).upper()))


def planner_course_key(course_code: object | None, course_name: object | None = None) -> str:
    """Build the internal identity used by timetable planning.

    The registrar-facing course code remains visible, but same-code courses
    with genuinely different names must not collapse into one section budget.
    """
    code = normalize_code(course_code)
    name = normalize_course_name(course_name)
    if not name or name == code:
        return code
    return f"{code}::{name}"


def display_course_label(course_code: object | None, course_name: object | None = None) -> str:
    code = normalize_code(course_code)
    name = str(course_name or "").strip()
    if not name or normalize_course_name(name) == code:
        return code
    return f"{code} - {name}"


def course_display_code(
    course_key: object | None, course_code: object | None, course_number: object | None = None
) -> str:
    """Resolve registrar code from a planner identity or split TermSection fields.

    Generated rows may store AI / 221 while imported rows store AI221 in both
    fields. Decode the authoritative planner key first. This is for linking
    institutional facts only; it must never replace the full offering identity.
    """
    key = normalize_code(course_key)
    code, number = normalize_code(course_code), normalize_code(course_number)
    if "::" in key:
        return key.split("::", 1)[0]
    # Legacy keys can be opaque section-like identifiers (e.g. C1S1). A
    # complete explicit registrar code is safer than decoding those keys.
    if any(char.isdigit() for char in code):
        return code
    if key:
        return key
    if not number:
        return code
    if number.startswith(code):
        return number
    return f"{code}{number}"


def programme_course_names(program: object, codes: Iterable[object]) -> dict[str, str]:
    """What the programme's own plan calls these courses, where it names them.

    The course table has one name for a code. For one student's courses this comes first.
    """
    from core.models import ProgrammeRequirement

    wanted = {normalize_code(code) for code in codes} - {""}
    return {
        normalize_code(code): name
        for code, raw in ProgrammeRequirement.objects.filter(
            program__iexact=str(program or "").strip(), course_code__in=sorted(wanted)
        ).values_list("course_code", "course_name")
        if (name := str(raw or "").strip())
    }


def programmes_serving_course(programs: Iterable[str]) -> Callable[[object], list[str]]:
    """Return ``serving(course_key)``: which of ``programs`` teach that course.

    Facts keyed by ``(programme, course_code)`` — ``CourseInstructor`` above all —
    are sound per programme, because a code is unique within one plan
    (``uq_programme_requirements_program_code``). They are NOT sound across
    programmes: CS112 is PROGRAMMING I in AI2/DS2 and PROGRAMMING II in AI/DS, so
    pooling every programme's CS112 row gives PROGRAMMING II the PROGRAMMING I
    lecturers. A programme serves ``course_key`` when its own plan names a course
    whose ``planner_course_key`` is that key.

    Two cases keep the old every-programme answer, because there is nothing to
    tell apart: a bare key (no name part), and a key no plan names — a resolved
    catalogue elective such as AI463 lives in ``ElectiveCourse``, not in any
    plan, and dropping its staffing would be a regression, not a fix. The
    result keeps the order of ``programs`` (callers pick a primary by it).
    """
    from core.models import ProgrammeRequirement

    ordered = list(dict.fromkeys(p for p in programs if p))
    owners: dict[str, set[str]] = defaultdict(set)
    for program, code, name in ProgrammeRequirement.objects.filter(program__in=ordered).values_list(
        "program", "course_code", "course_name"
    ):
        owners[planner_course_key(code, name)].add(program)

    def serving(course_key: object) -> list[str]:
        key = str(course_key or "").strip().upper()
        if "::" not in key:
            return list(ordered)
        own = owners.get(key, set())
        return [p for p in ordered if p in own] or list(ordered)

    return serving


class SharedCodes:
    """Which section of the registrar's is which course, where one code is the code of two.

    In 1448 CS111 is PROGRAMMING I in the old plans and FUNDAMENTALS OF PROGRAMMING in the new
    ones. The plans say it in English and the registrar's sections in Arabic, and nothing on file
    translates the one into the other. The students do. As in the exam timetable, the plan of a
    registered student names the course they sit in: a name of the registrar's is another course
    than a plan's when others are registered under it, and the students of that plan elsewhere.
    Where they sit under both names, as with two spellings of one course, both are theirs. So is
    every section as long as too few have registered to say otherwise.

    The programmes a section is marked for cannot tell. They come from lists made before anybody
    registered, and one of those marked the sections of the new CS111 for the old plans too.

    Only registrations of the sections' own term count. The next term's sections take over their
    rows, whichever course those were, and the students of the last term stay on them.
    """

    def __init__(
        self, codes: Iterable[object] | None = None, *, term: tuple[str, str] | None = None
    ) -> None:
        """Of these codes, or of all, in that year and term, or in the one being planned. Read
        once, when first asked."""
        self._codes = None if codes is None else {normalize_code(code) for code in codes} - {""}
        self._term = term

    @cached_property
    def _plans(self) -> dict[str, dict[str, str]]:
        """Code to programme to the name in its plan, for the codes the plans disagree about."""
        from core.models import ProgrammeRequirement

        rows = ProgrammeRequirement.objects.all()
        if self._codes is not None:
            rows = rows.filter(course_code__in=self._codes)
        found: dict[str, dict[str, str]] = defaultdict(dict)
        for program, code, raw in rows.values_list("program", "course_code", "course_name"):
            if name := normalize_course_name(raw):
                found[normalize_code(code)][normalize_code(program)] = name
        return {code: names for code, names in found.items() if len(set(names.values())) > 1}

    @cached_property
    def _sections(self) -> dict[tuple[str, str], list[int]]:
        """Code and registrar's name to its sections, for the codes with two such names as well."""
        from core.models import TermSection

        found: dict[tuple[str, str], list[int]] = defaultdict(list)
        for section, code, raw in TermSection.objects.filter(
            scenario__isnull=True, course_key__in=sorted(self._plans)
        ).values_list("pk", "course_key", "course_name"):
            if name := registrar_course_name(raw):
                found[normalize_code(code), name].append(section)
        names = Counter(code for code, _name in found)
        return {key: sections for key, sections in found.items() if names[key[0]] > 1}

    @cached_property
    def _students(self) -> dict[tuple[str, str], Counter[str]]:
        """Under the same keys: how many are registered there, by the name in their plan."""
        from django.db.models import Case, Count, OuterRef, Subquery, Value, When

        from core.models import Student
        from core.services.planner_drafts import planning_term
        from core.services.student_sections import registered_rows

        keys = list(self._sections)
        under = [
            When(term_section__in=self._sections[key], then=Value(n)) for n, key in enumerate(keys)
        ]
        programme = Student.objects.filter(student_id=OuterRef("student_id")).values("program")[:1]
        found: dict[tuple[str, str], Counter[str]] = {key: Counter() for key in keys}
        for n, program, students in (
            registered_rows(*(self._term or planning_term()))
            .filter(term_section__in=[pk for ids in self._sections.values() for pk in ids])
            .order_by()
            .annotate(under=Case(*under), programme=Subquery(programme))
            .values_list("under", "programme")
            .annotate(students=Count("student_id", distinct=True))
        ):
            if in_plan := self._plans[keys[n][0]].get(normalize_code(program)):
                found[keys[n]][in_plan] += students
        return found

    def others(self, program: object) -> frozenset[int]:
        """The sections that share their code with a course of this programme's plan and are
        another course."""
        found: set[int] = set()
        for (code, name), sections in self._sections.items():
            own = self._plans[code].get(normalize_code(program), "")
            of_the_plan = sum(
                seats[own] for (same, _name), seats in self._students.items() if same == code
            )
            there = self._students[code, name]
            known = min(of_the_plan, there.total())
            if known >= _ENOUGH and there[own] * _ONE_IN < known:
                found.update(sections)
        return frozenset(found)
