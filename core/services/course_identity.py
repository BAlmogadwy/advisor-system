from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from functools import cached_property
from typing import NamedTuple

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


#: The courses that share their code with another, as the plans and as the registrar's lists call
#: them: CS111, CS112 and PHYS103 are two courses each. Nothing else on file translates a name.
#: All 1,965 registrations of 1448/1 in courses of these names were in sections called as here.
#: CYB386, AI492 and DS492 will be two courses each when the new plans get that far, from 1449/2
#: on: their names belong here as soon as the registrar's lists have them.
_IN_ARABIC = {
    normalize_course_name(name): arabic
    for name, arabic in (
        ("PROGRAMMING I", "برمجة (1)"),
        ("PROGRAMMING II", "برمجة (2)"),
        ("FUNDAMENTALS OF PROGRAMMING", "أساسيات البرمجة"),
        ("PHYSICS I", "فيزياء (1)"),
        ("PHYSICS", "مقدمة في الفيزياء"),
    )
}
_IN_PLANS = {registrar_course_name(arabic): name for name, arabic in _IN_ARABIC.items()}


def name_in_arabic(name: object | None) -> str:
    """What the registrar calls the course that the plans call so, or nothing if that is not one
    of those that share their code."""
    return _IN_ARABIC.get(normalize_course_name(name), "")


def codes_of_two_courses(codes: Iterable[object]) -> frozenset[str]:
    """Those of ``codes`` that the plans give to two courses known to be two, as CS111. Two
    spellings of one course are one course."""
    from core.models import ProgrammeRequirement

    known: dict[str, set[str]] = defaultdict(set)
    for code, name in ProgrammeRequirement.objects.filter(
        course_code__in={normalize_code(code) for code in codes}
    ).values_list("course_code", "course_name"):
        known[normalize_code(code)].add(name_in_arabic(name))
    return frozenset(code for code, names in known.items() if len(names - {""}) > 1)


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


#: What two plans write, or leave out, in the name of one and the same course.
_SMALL_WORDS = frozenset({"A", "AN", "AND", "COURSE", "FOR", "IN", "OF", "ON", "THE", "TO", "WITH"})
_IN_FULL = {"INTRO": "INTRODUCTION"}
#: One course whose two names no rule can tell from those of two courses, as PHYSICS and
#: PHYSICS I are. The plan of CYP2 leaves the number out; the registrar has one name for it.
_THE_SAME = {"MATH243::LINEAR_ALGEBRA": "MATH243::LINEAR_ALGEBRA_I"}


def one_course(course_key: object | None) -> str:
    """A planner identity as it is for every plan that has the course.

    CS424 is "INTRO TO PARALLEL COMPUTING" in one plan and "INTRODUCTION TO PARALLEL COMPUTING" in
    another: one course. CS112 is PROGRAMMING I in the new plans and PROGRAMMING II in the old
    ones: two. The lists of teachers are stored under it (``course_teachers``), so a change of
    this rule takes a migration.
    """
    code, _, name = str(course_key or "").strip().upper().partition("::")
    words = (_IN_FULL.get(word, word) for word in name.split("_"))
    kept = "_".join(word for word in words if word and word not in _SMALL_WORDS)
    course = f"{code}::{kept}" if kept else code
    return _THE_SAME.get(course, course)


class NamedCourse(NamedTuple):
    """A course as a plan or the catalogue of electives has it."""

    name: str
    credit_hours: int | None


def named_courses() -> dict[str, dict[str, NamedCourse]]:
    """The courses that the plans and the catalogue of electives name, by their code and then as
    ``one_course`` has them. CS112 has two."""
    from core.models import ElectiveCourse, ProgrammeRequirement

    found: dict[str, dict[str, NamedCourse]] = defaultdict(dict)
    for model in (ProgrammeRequirement, ElectiveCourse):
        rows = model.objects.order_by("pk").values_list(
            "course_code", "course_name", "credit_hours"
        )
        for code, name, hours in rows:
            its = found[normalize_code(code)]
            course = one_course(planner_course_key(code, name))
            first = its.get(course, NamedCourse(name or "", hours))
            its[course] = first._replace(credit_hours=first.credit_hours or hours)
    return dict(found)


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

    Facts keyed by ``(programme, course_code)`` are sound per programme, because a
    code is unique within one plan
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
    ones. The plans say it in English and the registrar's sections in Arabic. As in the exam
    timetable, the plan of a registered student names the course they sit in: a name of the
    registrar's is another course than a plan's when others are registered under it, and the
    students of that plan elsewhere. Where they sit under both names, as with two spellings of one
    course, both are theirs.

    Students plan before they register. Until enough of them have, the names decide where both, the
    plan's and the section's, are known in two languages (`name_in_arabic`). Where one is not, it
    may be another spelling of the same course, and every section is theirs.

    The programmes a section is marked for cannot tell. They come from lists made before anybody
    registered, one of which marked the sections of the new CS111 for the old plans too, and from
    the students who sit in the section.

    What the registrar calls a course does not change with the term, and the next term's sections
    stand empty for weeks: the latest term in which enough have registered decides, for the
    sections of every term. The registrations of two terms are never added up. Who registered
    before a name was on the list has not chosen against it.
    """

    def __init__(self, codes: Iterable[object] | None = None) -> None:
        """Of these codes, or of all. Read once, when first asked."""
        self._codes = None if codes is None else {normalize_code(code) for code in codes} - {""}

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
        """Code and registrar's name to its sections, where it can be told what course that is."""
        from core.services import real_sections

        found: dict[tuple[str, str], list[int]] = defaultdict(list)
        for section, code, raw in (
            real_sections.of_any_term()
            .filter(course_key__in=sorted(self._plans))
            .values_list("pk", "course_key", "course_name")
        ):
            if name := registrar_course_name(raw):
                found[normalize_code(code), name].append(section)
        names = Counter(code for code, _name in found)
        return {
            (code, name): sections
            for (code, name), sections in found.items()
            if names[code] > 1 or name in _IN_PLANS
        }

    @cached_property
    def _students(self) -> dict[tuple[str, str], dict[tuple[str, str], Counter[str]]]:
        """For each term, the latest first, and under the same keys: how many are registered
        there, by the name in their plan."""
        from django.db.models import Case, Count, OuterRef, Subquery, Value, When

        from core.models import Student
        from core.services import real_sections
        from core.services.student_sections import snapshot_class_filter
        from core.services.timetable_snapshots import SnapshotClass

        keys = list(self._sections)
        under = [
            When(term_section__in=self._sections[key], then=Value(n)) for n, key in enumerate(keys)
        ]
        programme = Student.objects.filter(student_id=OuterRef("student_id")).values("program")[:1]
        found: dict[tuple[str, str], dict[tuple[str, str], Counter[str]]] = {}
        for year, term, n, program, students in (
            real_sections.links_of_any_term()
            .filter(
                snapshot_class_filter(SnapshotClass.REGISTRAR),
                term_section__in=[pk for ids in self._sections.values() for pk in ids],
            )
            .order_by()
            .annotate(under=Case(*under), programme=Subquery(programme))
            .values_list("academic_year", "term", "under", "programme")
            .annotate(students=Count("student_id", distinct=True))
        ):
            if in_plan := self._plans[keys[n][0]].get(normalize_code(program)):
                of_term = found.setdefault((year, term), {key: Counter() for key in keys})
                of_term[keys[n]][in_plan] += students
        return dict(sorted(found.items(), reverse=True))

    def __contains__(self, code: object) -> bool:
        """Whether the plans have two courses under this code."""
        return normalize_code(code) in self._plans

    def others(self, program: object) -> frozenset[int]:
        """The sections that share their code with a course of this programme's plan and are
        another course."""
        found: set[int] = set()
        for (code, name), sections in self._sections.items():
            own = self._plans[code].get(normalize_code(program), "")
            if self._is_another(code, name, own):
                found.update(sections)
        return frozenset(found)

    def _is_another(self, code: str, name: str, own: str) -> bool:
        """Whether the registrar's ``name`` is not the course that a plan calls ``own``."""
        for students in self._students.values():
            there = students[code, name]
            of_the_plan = sum(
                seats[own] for (same, _name), seats in students.items() if same == code
            )
            known = min(of_the_plan, there.total())
            if known >= _ENOUGH:
                return there[own] * _ONE_IN < known
        in_plans = _IN_PLANS.get(name, own)
        return own in _IN_ARABIC and in_plans != own and in_plans in self._plans[code].values()

    def in_arabic(self, program: object) -> dict[str, str]:
        """What the registrar calls the course in this programme's plan, by code, where known."""
        names = {
            code: name_in_arabic(plans.get(normalize_code(program)))
            for code, plans in self._plans.items()
        }
        return {code: name for code, name in names.items() if name}
