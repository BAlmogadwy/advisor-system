"""What a department sees on the page "Instructors": its courses, and who may teach them."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable
from typing import Any

from core.models import ElectiveCourse, ProgrammeRequirement
from core.services import course_department
from core.services.course_identity import one_course, planner_course_key
from core.services.course_teachers import TeacherLists
from core.services.elective_resolver import _classify_placeholder
from core.services.student_helpers import normalize_code
from core.services.term_electives import SIDES, offered, offered_in_any_term

#: After every term of a plan.
_LAST = 99


def base_cohort(program: str) -> str:
    """AI for AI2: the catalogue of electives and the courses offered for them are under it."""
    return re.sub(r"\d+$", "", program) or program


def teachers_of(
    department: str, year: str | int, term: str | int, *, side: str
) -> list[dict[str, Any]]:
    """The courses of ``courses_of``, each with who may teach it on one side.

    Where this department names the teachers, a row has its list as a page edits it
    (``TeacherLists.to_wire``). For a course of another department it has the names alone, and
    who chose them (``chosen_by``). A list of this department that says nothing about any course
    any more has a row as well (``is_orphan``), so that it can be emptied.
    """
    titles, lists = course_department.titles(), TeacherLists(side)
    rows = courses_of(department, year, term, side=side)
    keys = [lists.key_of(row["course"], department) for row in rows]
    for row, key in zip(rows, keys, strict=True):
        by = lists.in_charge(key)
        if by == department:
            row |= lists.to_wire(key)
        else:
            row |= {"chosen_by": titles[by], "instructors": lists.names(key)}
    return rows + [
        {
            "course_code": key.code,
            "course_name": lists.about(key).name,
            "credit_hours": lists.about(key).credit_hours,
            "terms": {},
            "is_orphan": True,
            **lists.to_wire(key),
        }
        for key in lists.unused(keys)
        if lists.in_charge(key) == department
    ]


def courses_of(
    department: str, year: str | int, term: str | int, *, side: str
) -> list[dict[str, Any]]:
    """Those the department teaches, whichever plan they are in, and the others of its own plans.

    ``terms`` has the terms of the course in each of the department's own plans that have it.

    An elective stands in a plan as a slot, AI1, which no timetable gives times to. The courses
    that can fill it are listed in its place: those of the catalogue, and those offered for it in
    any term, because who may teach a course is said for every term. ``offered_this_term`` is
    about the term that is asked for. A slot that nothing fills is listed itself
    (``is_placeholder``), so that the gap is seen.
    """
    rows = _Rows(department)
    plans: dict[str, list[ProgrammeRequirement]] = defaultdict(list)
    for one in ProgrammeRequirement.objects.order_by("programme_term", "course_code"):
        plans[one.program].append(one)
    catalogue = list(ElectiveCourse.objects.order_by("course_code"))
    offered_for: dict[tuple[str, str], list[ElectiveCourse]] = defaultdict(list)
    for one_side in SIDES:
        for one in offered_in_any_term(one_side).select_related("elective").order_by("pk"):
            offered_for[one.programme, normalize_code(one.placeholder_code)].append(one.elective)

    def can_fill(program: str, slot: str) -> list[ElectiveCourse]:
        like = sorted({program, base_cohort(program)})
        if _classify_placeholder(slot) != "program_elective":
            return [course for one in like for course in offered_for[one, slot]]
        chosen = [
            course
            for (programme, code), courses in offered_for.items()
            if programme in like and _classify_placeholder(code) == "program_elective"
            for course in courses
        ]
        return chosen + [course for course in catalogue if course.programme in like]

    for program in rows.own:
        rows.require(program, plans[program])
    for program in rows.own:
        required = {normalize_code(one.course_code) for one in plans[program]}
        for one in plans[program]:
            slot = normalize_code(one.course_code)
            if _classify_placeholder(slot) is None:
                continue
            courses = can_fill(program, slot)
            for course in courses:
                # What the plan requires is no elective in it.
                if normalize_code(course.course_code) not in required:
                    rows.add(course, program, one.programme_term, elective=True)
            if not courses:
                rows.add(one, program, one.programme_term, slot=True)
    for program in sorted(plans.keys() - set(rows.own)):
        rows.require(program, plans[program])
    for course in catalogue:
        rows.add(course, elective=True)
    now = offered(year, term, side).values_list("elective__course_code", flat=True)
    return rows.in_order({normalize_code(code) for code in now})


class _Rows:
    """The list while it is made. Who names a course first says what it is."""

    def __init__(self, department: str) -> None:
        self._department = department
        self._homes = course_department.homes()
        self.own = course_department.programmes_of(department, self._homes)
        self._found: dict[str, dict[str, Any]] = {}
        self._codes: set[str] = set()

    def require(self, program: str, plan: Iterable[ProgrammeRequirement]) -> None:
        """The courses of a plan; of another department's plan those that this one teaches."""
        for one in plan:
            if _classify_placeholder(normalize_code(one.course_code)) is None:
                self.add(one, program, one.programme_term)

    def add(
        self,
        one: ProgrammeRequirement | ElectiveCourse,
        program: str = "",
        term: int | None = None,
        *,
        elective: bool = False,
        slot: bool = False,
    ) -> None:
        mine, code = program in self.own, normalize_code(one.course_code)
        ours = course_department.taught_by(code, self._homes) == self._department
        if not code or not (mine or ours):
            return
        key = code if slot else one_course(planner_course_key(code, one.course_name))
        if elective and key == code and code in self._codes and key not in self._found:
            return  # Without a name that can be compared it is the course of that code.
        self._codes.add(code)
        row = self._found.setdefault(
            key,
            {
                "course": key,
                "course_code": code,
                "course_name": one.course_name or "",
                "credit_hours": one.credit_hours,
                "terms": {},
                "is_elective": elective,
                "is_placeholder": slot,
            },
        )
        if mine:
            terms = row["terms"].setdefault(program, [])
            if term and term not in terms:
                terms.append(term)

    def in_order(self, offered_now: set[str]) -> list[dict[str, Any]]:
        """By the term in the department's own plans; what is in none of them comes last."""
        for row in self._found.values():
            row["offered_this_term"] = not row["is_elective"] or row["course_code"] in offered_now

        def place(row: dict[str, Any]) -> tuple[int, bool, str, str]:
            first = min((term for terms in row["terms"].values() for term in terms), default=_LAST)
            return first, row["is_elective"], row["course_code"], row["course"]

        return sorted(self._found.values(), key=place)
