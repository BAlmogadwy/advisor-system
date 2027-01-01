"""The page "Term setup": what a department decides before a term's timetable, step by step.

One department, some of its programmes and one side at a time. The page has no values of its own
(ADR-038). It shows and saves those of the other screens, and its numbers come from the functions
that Section Planning and Generate go by, so a step says what a timetable made now would have.

Lists of electives that somebody is still choosing can stand in the place of the saved ones. They
are counted by the same functions too, so the page says the same before and after the save.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from django.db.models import Count

from core.models import Department, Student
from core.services import course_department
from core.services.elective_lists import lists_to_edit
from core.services.elective_validation import (
    ElectiveSelection,
    programme_variants,
    validate_scope,
)
from core.services.reporting import (
    PlanningDemand,
    StudentDemand,
    StudentRecords,
    build_planning_demand,
    counts_as_demand,
)
from core.services.section_limits import known_programmes, saved_limits, teaches
from core.services.section_plan_pipeline import size_demand
from core.services.section_planning import Sizes, size_by_rule, slot_declared_limits
from core.services.student_sections import cohort_of_student_section
from core.services.term_electives import SIDES


class SetupError(ValueError):
    """What was asked for is nothing that can be set up, with a code the page has words for."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Setup:
    """What is being set up: programmes of one department, one side, one term."""

    year: int
    term: int
    side: str
    department: str
    programmes: tuple[str, ...]


def setup_of(year: Any, term: Any, side: Any, programmes: Iterable[str]) -> Setup:
    """The setup a request names, or ``SetupError`` / ``ElectiveMappingError`` (the term)."""
    codes = tuple(sorted(set(programmes)))
    if not codes:
        raise SetupError("NO_PROGRAMME", "Choose at least one programme.")
    if side not in SIDES:
        raise SetupError("NO_SIDE", "Choose the men's or the women's section.")
    home = course_department.homes()
    if unknown := [code for code in codes if code not in home]:
        raise SetupError("UNKNOWN_PROGRAMME", f"There is no programme {unknown[0]}.")
    departments = {home[code] for code in codes}
    if len(departments) > 1:
        raise SetupError("ONE_DEPARTMENT", "Choose the programmes of one department.")
    named_year, named_term, _program = validate_scope(year, term, codes[0])
    return Setup(int(named_year), named_term, side, departments.pop(), codes)


def departments(may_see: Callable[[str, str], bool]) -> list[dict[str, Any]]:
    """The departments with their programmes, and how many students of each side are planned for.

    Only what somebody ``may_see``, by programme and side: a side that is missing is not theirs.
    And only programmes with a degree plan, as in the window that generates the timetable: of
    another one there is nothing to set up, and no limit can be saved.
    """
    students: Counter[tuple[str, str]] = Counter()
    for code, section, status, number in (
        Student.objects.order_by()
        .values_list("program", "section", "status")
        .annotate(number=Count("pk"))
    ):
        side = cohort_of_student_section(section)
        if side and counts_as_demand(status):
            students[str(code), side] += number
    found, planned = [], known_programmes()
    for department in Department.objects.filter(is_active=True).prefetch_related("programmes"):
        programmes = []
        for one in department.programmes.all():
            sides = [side for side in SIDES if may_see(one.code, side)]
            if one.is_active and one.code in planned and sides:
                own = {side: students[one.code, side] for side in sides}
                programmes.append({"code": one.code, "students": own})
        if programmes:
            found.append(
                {
                    "code": department.code,
                    "name": department.name,
                    "name_ar": department.name_ar,
                    "programmes": programmes,
                }
            )
    return found


def numbers(setup: Setup, chosen: Mapping[str, Any]) -> dict[str, Any]:
    """What the steps show. ``chosen`` has the lists of electives that are not saved yet, by
    programme, each as the save takes it (``elective_validation.replace_mappings``).

    ``without_elective`` counts the students who need an elective that has no course for them.
    """
    year, term, side = setup.year, setup.term, setup.side
    if set(chosen) - set(setup.programmes):
        raise SetupError("UNKNOWN_PROGRAMME", "A list is of a programme that is not set up.")
    plans = {code: ElectiveSelection(code, str(year), term, side=side) for code in setup.programmes}
    unsaved = {(code, side): plans[code].replacement(rows) for code, rows in chosen.items()}
    demands = {
        code: build_planning_demand(
            year,
            term,
            code,
            section=side,
            # AI2 offers what AI offers, so it changes with the list of AI.
            unsaved={key: unsaved[key] for key in unsaved if key[0] in programme_variants(code)},
        )
        for code in setup.programmes
    }
    sized = size_demand(
        demands.values(), capacity_programs=setup.programmes, rules=Sizes(), with_programs=True
    )
    return {
        "programmes": [
            _programme(code, setup, plans[code], demands[code]) for code in setup.programmes
        ],
        "students": sized["student_count"],
        "no_section": sized["no_section"],
        "left_students": sized["left_students"],
        "without_elective": sum(
            bool(slots) for demand in demands.values() for slots in demand.dropped_of.values()
        ),
        "sections": _sections(sized["plan"], setup, demands.values()),
        "summary": sized["summary"],
    }


def _programme(
    code: str, setup: Setup, plan: ElectiveSelection, demand: PlanningDemand
) -> dict[str, Any]:
    """One programme: its lists of electives as they are saved, and who needs which elective.

    ``needs`` has each elective that somebody needs in this term: how many students do, how many
    of them can take each course that fits it, and how many are left without one.
    """
    lists = lists_to_edit(code, setup.year, setup.term)
    courses = plan.courses()
    wanted: dict[str, list[StudentDemand]] = defaultdict(list)
    for student in demand.students:
        filled = demand.slot_of.get(student.student_id, {})
        for slot in {*filled.values(), *demand.dropped_of.get(student.student_id, {})}:
            wanted[slot].append(student)
    records = StudentRecords({s.student_id for students in wanted.values() for s in students})
    needs = {}
    for slot in lists["slots"]:
        students = wanted.get(slot["code"])
        if not students:
            continue
        options = [courses[course] for course in slot["fits"]]
        can: Counter[str] = Counter()
        for student in students:
            filled = demand.slot_of.get(student.student_id, {})
            can.update(
                records.open_to(
                    student.student_id,
                    options,
                    # What fills an elective of theirs now could as well fill this one.
                    on_the_list=set(student.courses) - filled.keys(),
                )
            )
        needs[slot["code"]] = {
            "students": len(students),
            "can": {course: can[course] for course in slot["fits"]},
            "without": sum(
                slot["code"] in demand.dropped_of.get(student.student_id, {})
                for student in students
            ),
        }
    return {"code": code, "students": len(demand.students), "lists": lists, "needs": needs}


def _sections(
    rows: list[dict[str, Any]], setup: Setup, demands: Iterable[PlanningDemand]
) -> list[dict[str, Any]]:
    """The rows of the plan, each with what the programmes say of it themselves.

    ``limit_programmes`` are the programmes a limit of that course is saved for,
    ``programme_limits`` has the limit of each that has one, and ``default_max`` is the one that
    holds where none has: that of the elective it fills, or the rule. ``ours`` is a course this
    department teaches.
    """
    sides = (setup.side,)
    codes = {row["course_code"] for row in rows}
    limits = saved_limits(setup.programmes, codes, sides=sides)
    teaching = teaches(codes)
    picks = [pick for demand in demands for pick in demand.elective_picks]
    of_slots = slot_declared_limits(picks, {}, sides=sides, own_limits=False)
    home = course_department.homes()
    for row in rows:
        code = row["course_code"]
        row["ours"] = course_department.taught_by(code, home) == setup.department
        row["limit_programmes"] = [
            program for program in setup.programmes if program in teaching.get(code, {})
        ]
        row["programme_limits"] = {
            program: limits[program, code]
            for program in setup.programmes
            if (program, code) in limits
        }
        row["default_max"] = of_slots.get(code, {}).get("limit") or size_by_rule(row)
    return rows
