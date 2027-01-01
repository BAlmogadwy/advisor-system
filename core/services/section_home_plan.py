"""The sections each department opens in a timetable of several departments.

``section_homes`` holds the owner's rule (2026-12-30) and counts one course from
numbers. Here those numbers come from the students, the study plans and the rooms, and
the answer is kept: ``ScenarioSectionHome`` says which department opened a section, and
``ScenarioSectionCapacity`` its own limit where the departments' limits differ.

Generate and Section Planning both ask ``count_by_department``, so the page shows the
sections that Generate makes.

Everything here is only for a timetable whose programmes belong to two departments or
more, with ``TIMETABLE_DEPARTMENT_SECTIONS`` on (``departments_apart``). Any other is
counted as before, all its students together.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from core.models import (
    Department,
    ProgrammeRequirement,
    ScenarioSectionBudget,
    ScenarioSectionCapacity,
    ScenarioSectionHome,
    TimetableScenario,
)
from core.services import course_department
from core.services.elective_resolver import plan_elective_slots
from core.services.programme_meeting_patterns import scenario_programmes
from core.services.section_homes import Need, Share, deal_departments, share_sections
from core.services.section_names import first_free_section_labels
from core.services.section_planning import (
    compute_section_plan,
    fold_slot_limits,
    lowest_declared_capacities,
    percent_half_up,
    slot_declared_limits,
)
from core.services.student_helpers import normalize_code
from core.services.term_electives import sides_of
from core.services.timetable_course_policy import get_course_meeting_policy
from core.services.timetable_demand import StudentCourseDemand
from core.services.timetable_flags import is_department_sections_active
from core.services.timetable_regular_students import regular_student_ids
from core.services.timetable_section_capacity import (
    DEFAULT_COURSE_MAX,
    capacity_overrides,
    course_max_students,
    set_section_capacity,
)


def departments_apart(programs: Iterable[str]) -> dict[str, str]:
    """The department of each of these programmes, when each department counts its own.

    Empty with the switch off, when they are all of one department, and when the
    college's list does not know one of them: then nobody is counted apart.
    """
    if not is_department_sections_active():
        return {}
    known = course_department.homes()
    apart = {program: known.get(program, "") for program in programs}
    return apart if all(apart.values()) and len(set(apart.values())) > 1 else {}


@dataclass(frozen=True)
class PlannedStudent:
    """One student as the sections are counted: who they are and what they take."""

    student_id: int
    program: str
    #: The plan term most of their courses belong to, None when no course says one.
    own_term: int | None
    #: The courses they take: the plain code and the course's own key.
    courses: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class Sizes:
    """How large a section may be where no programme says it (Generate's own numbers)."""

    max_local_4cr: int
    max_local_other: int
    max_external: int
    course_overrides: Mapping[str, int] = field(default_factory=dict)


def count_by_department(
    homes: Mapping[str, str],
    students: Iterable[PlannedStudent],
    metadata: Mapping[str, Mapping[str, object]],
    picks: Iterable[tuple[str, str, str, int]],
    sizes: Sizes,
    *,
    gender: str,
) -> dict[str, tuple[Share, ...]]:
    """What each department opens of each course, by the course's key.

    ``homes`` is ``departments_apart``'s answer, ``metadata`` what the callers know of
    each course (``compute_section_plan``'s own), ``picks`` the electives that fill a
    slot: (programme, slot, course, students).
    """
    students = list(students)
    regular = _regular(students)
    asking: dict[str, dict[str, Counter[bool]]] = defaultdict(lambda: defaultdict(Counter))
    for student in students:
        for _code, key in student.courses:
            asking[key][homes[student.program]][student.student_id in regular] += 1
    limits = _limits(homes, asking, metadata, list(picks), sizes, sides_of(gender))
    largest = largest_lab(homes, gender)
    if largest is not None:
        in_labs = taught_in_a_lab(homes, metadata)
        limits = {
            department: {
                key: min(limit, largest) if key in in_labs else limit
                for key, limit in by_course.items()
            }
            for department, by_course in limits.items()
        }
    return {
        key: share_sections(
            Need(department, count[True], count[False], limits[department][key])
            for department, count in by_department.items()
        )
        for key, by_department in asking.items()
    }


def own_terms(
    students: Mapping[int, tuple[str, Iterable[str]]],
    slot_of: Mapping[int, Mapping[str, str]],
) -> dict[int, int]:
    """The plan term most of each student's courses belong to, as Generate finds it.

    ``students`` has each one's programme and the codes of their courses, ``slot_of`` the
    slot a course fills for them: an elective is of its slot's term. Of two terms with as
    many courses it is the one met first; a student none of whose courses has a term is
    left out.
    """
    term_of = {
        (program, normalize_code(code)): term
        for program, code, term in ProgrammeRequirement.objects.filter(
            program__in={program for program, _codes in students.values()},
            programme_term__isnull=False,
        ).values_list("program", "course_code", "programme_term")
    }
    found = {}
    for student_id, (program, codes) in students.items():
        slots = slot_of.get(student_id, {})
        # (A slot at term 0 has no term of its own.)
        of_each = (
            term_of.get((program, slots.get(code, ""))) or term_of.get((program, code))
            for code in codes
        )
        terms = Counter(term for term in of_each if term is not None)
        if terms:
            found[student_id] = terms.most_common(1)[0][0]
    return found


def _regular(students: Iterable[PlannedStudent]) -> set[int]:
    """The regular students among these, by the courses that are planned."""
    students = list(students)
    rows = [
        StudentCourseDemand(
            scenario_id=0,
            student_id=student.student_id,
            course_key=key,
            course_code=code,
            primary_term=student.own_term,
        )
        for student in students
        for code, key in student.courses
    ]
    return regular_student_ids(
        0,
        rows,
        {student.student_id: student.program for student in students},
        offered={row.course_code for row in rows},
    )


def _limits(
    homes: Mapping[str, str],
    asking: Mapping[str, Mapping[str, Counter[bool]]],
    metadata: Mapping[str, Mapping[str, object]],
    picks: list[tuple[str, str, str, int]],
    sizes: Sizes,
    sides: tuple[str, ...],
) -> dict[str, dict[str, int]]:
    """Each department's limit for each course its students take.

    The same functions that size a timetable of one department, asked for the
    programmes of this one only: another department's lower limit is not its own.
    """
    overrides = dict(sizes.course_overrides)
    limits: dict[str, dict[str, int]] = {}
    for department in sorted(set(homes.values())):
        demand = Counter(
            {
                key: by_department[department].total()
                for key, by_department in asking.items()
                if department in by_department
            }
        )
        if not demand:
            continue
        own = {key: metadata.get(key, {}) for key in demand}
        capacities = lowest_declared_capacities(
            sorted(program for program, home in homes.items() if home == department),
            own,
            sides=sides,
        )
        slots = slot_declared_limits(
            (pick for pick in picks if homes.get(pick[0]) == department), overrides, sides=sides
        )
        fold_slot_limits(capacities, own, slots, overrides)
        rows = compute_section_plan(
            demand,
            max_local_4cr=sizes.max_local_4cr,
            max_local_other=sizes.max_local_other,
            max_external=sizes.max_external,
            course_overrides=overrides,
            programme_capacities=capacities,
            course_metadata={key: dict(meta) for key, meta in own.items()},
        )
        limits[department] = {row["course_key"]: row["max_per_section"] for row in rows}
    return limits


def taught_in_a_lab(
    programs: Iterable[str], metadata: Mapping[str, Mapping[str, object]]
) -> set[str]:
    """The courses with a class in a lab, by key; one taught online needs none."""
    from core.services.timetable_autoplace import get_meeting_pattern
    from core.services.timetable_online import OnlineCourseLookup, normalise_course_code
    from core.services.timetable_rooming import _room_type_for_credit_duration

    online = OnlineCourseLookup().codes_for_programmes(programs)
    found = set()
    for key, meta in metadata.items():
        code = str(meta.get("course_code") or key.split("::", 1)[0])
        if get_course_meeting_policy(code, key) or normalise_course_code(code) in online:
            continue
        credits = int(str(meta.get("credit_hours") or 3))
        lengths = get_meeting_pattern(credits, key, meeting_pattern="")
        if any(_room_type_for_credit_duration(credits, minutes) == "lab" for minutes in lengths):
            found.add(key)
    return found


def largest_lab(programs: Iterable[str], gender: str) -> int | None:
    """The chairs of the largest lab these programmes have on this side, None without one."""
    from core.services.timetable_rooming import get_programme_rooms

    return max(
        (
            room["capacity"]
            for room in get_programme_rooms(sorted(programs))
            if room["room_type"] == "lab"
            and room["capacity"] > 0
            and gender in ("", room["section"])
        ),
        default=None,
    )


def with_departments(
    rows: Iterable[Mapping[str, Any]], shares: Mapping[str, tuple[Share, ...]]
) -> list[dict[str, Any]]:
    """The plan's rows with the sections the departments open, and who opens them.

    The course's own limit is the lowest among its sections: whoever knows no
    department promises no seat that is not there. A section with a higher one has it
    beside its name (``save_section_homes``).
    """
    return [
        {**row, **_counted(shares[key])} if (key := row["course_key"]) in shares else dict(row)
        for row in rows
    ]


def _counted(shares: tuple[Share, ...]) -> dict[str, Any]:
    sections = sum(share.sections for share in shares)
    lowest = _lowest_limit(shares)
    students = sum(share.need.students for share in shares)
    seats = sum(share.seats for share in shares)
    average = math.ceil(students / sections)
    status = "underfilled" if average < 10 else ""
    return {
        "num_sections": sections,
        "max_per_section": lowest,
        "avg_per_section": average,
        "fill_percent": percent_half_up(students, seats),
        "status": "full" if students >= seats else status,
        "departments": [
            {
                "department": share.department,
                "sections": share.sections,
                "max_per_section": share.limit,
                "regular": share.need.regular,
                "irregular": share.need.irregular,
                "away": share.away,
                "free": share.free,
            }
            for share in shares
        ],
    }


def students_a_section(row: Mapping[str, Any]) -> int | str:
    """The most students in a section of a planned course, for a sheet: a number, or from
    the lowest to the highest ("25-40") where the departments' limits differ."""
    limits = {its["max_per_section"] for its in row.get("departments", ()) if its["sections"]}
    if len(limits) > 1:
        return f"{min(limits)}-{max(limits)}"
    return int(row.get("max_per_section") or 0)


def _lowest_limit(shares: Iterable[Share]) -> int:
    return min(share.limit for share in shares if share.sections)


def save_section_homes(
    scenario: TimetableScenario, shares: Mapping[str, tuple[Share, ...]]
) -> None:
    """Keep whose each section of a new timetable is, and the limits that differ. (The
    section's name, S1 and so on, says nothing about the department.)"""
    ids = dict(Department.objects.values_list("code", "pk"))
    homes, limits = [], []
    for course_key, of_course in shares.items():
        limit_of = {share.department: share.limit for share in of_course}
        lowest = _lowest_limit(of_course)
        dealt = deal_departments(of_course)
        for label, department in zip(first_free_section_labels([], len(dealt)), dealt, strict=True):
            section = {"scenario": scenario, "course_key": course_key, "section_label": label}
            homes.append(ScenarioSectionHome(**section, department_id=ids[department]))
            if limit_of[department] != lowest:
                limits.append(ScenarioSectionCapacity(**section, max_students=limit_of[department]))
    ScenarioSectionHome.objects.bulk_create(homes, batch_size=500)
    ScenarioSectionCapacity.objects.bulk_create(limits, batch_size=500)


def open_for_department(
    scenario: TimetableScenario, course_key: str, labels: Iterable[str], department: str
) -> None:
    """Keep that a person opened these sections of a course for this department.

    A name that has a department already keeps it, and its limit: a section taken off the
    timetable is still its department's. Each of the others gets the limit of the
    department's other sections of the course. A department's first one gets the limit its
    own programmes declare; where they declare none, or the course is new to the
    timetable, the course's own number.
    """
    homes = section_homes(scenario.pk)
    of_course = {label: home for (key, label), home in homes.items() if key == course_key}
    course = course_max_students(scenario.pk).get(course_key, DEFAULT_COURSE_MAX)
    limit = course
    if department in of_course.values():
        chairs = chairs_by_section(scenario.pk)
        limit = min(
            chairs[course_key, label] for label in of_course if of_course[label] == department
        )
    elif of_course:
        limit = _own_limit(scenario, course_key, department) or course
    opened_by = Department.objects.get(code=department)
    for label in labels:
        if label in of_course:
            continue
        ScenarioSectionHome.objects.create(
            scenario=scenario, course_key=course_key, section_label=label, department=opened_by
        )
        set_section_capacity(scenario, course_key, label, None if limit == course else limit)


def _own_limit(scenario: TimetableScenario, course_key: str, department: str) -> int | None:
    """The limit a department's programmes in this timetable declare for a course, or for
    the elective slot it fills, and never more than the largest lab has chairs where it is
    taught in one. None when they declare none."""
    budget = ScenarioSectionBudget.objects.get(scenario=scenario, course_key=course_key)
    course = {course_key: {"course_code": budget.course_code, "credit_hours": budget.credit_hours}}
    programmes = scenario_programmes(scenario)
    own = [program for program, home in departments_apart(programmes).items() if home == department]
    sides = sides_of(scenario.gender)
    limits = lowest_declared_capacities(own, course, sides=sides)
    code = normalize_code(budget.course_code)
    slots = plan_elective_slots(
        own, academic_year=scenario.academic_year, term=scenario.term, sides=sides
    )
    picks = [(slot.program, slot.code, code, 1) for slot in slots if code in slot.courses]
    fold_slot_limits(limits, course, slot_declared_limits(picks, {}, sides=sides), {})
    limit = limits.get(course_key)
    largest = largest_lab(programmes, scenario.gender)
    if limit and largest and taught_in_a_lab(programmes, course):
        return min(limit, largest)
    return limit


def section_homes(scenario_id: int) -> dict[tuple[str, str], str]:
    """The department of every section that has one, by ``(course_key, section_label)``.

    Empty with the switch off: whoever asks then seats and draws as before.
    """
    if not is_department_sections_active():
        return {}
    return {
        (course_key, label): department
        for course_key, label, department in ScenarioSectionHome.objects.filter(
            scenario_id=scenario_id
        ).values_list("course_key", "section_label", "department__code")
    }


def chairs_by_section(scenario_id: int) -> dict[tuple[str, str], int]:
    """The chairs the room of each section with a department must have: its own limit.

    The departments' sections of one course differ in size, so the course's average says
    nothing of one of them. Seating fills a section up to its limit and never beyond it: at
    this size each of its students has a chair, and one more would stay empty. Empty for a
    timetable whose sections have no department (:func:`section_homes`): there the course's
    average decides, as before.
    """
    homes = section_homes(scenario_id)
    if not homes:
        return {}
    own, course = capacity_overrides(scenario_id), course_max_students(scenario_id)
    return {key: own.get(key, course.get(key[0], DEFAULT_COURSE_MAX)) for key in homes}


def departments_of_programmes(scenario_id: int) -> dict[str, str]:
    """The department of every programme, for a timetable whose sections have one
    (:func:`section_homes`); empty for any other."""
    if not is_department_sections_active():
        return {}
    if not ScenarioSectionHome.objects.filter(scenario_id=scenario_id).exists():
        return {}
    return course_department.homes()


__all__ = [
    "PlannedStudent",
    "Sizes",
    "chairs_by_section",
    "count_by_department",
    "departments_apart",
    "departments_of_programmes",
    "largest_lab",
    "open_for_department",
    "own_terms",
    "save_section_homes",
    "section_homes",
    "students_a_section",
    "taught_in_a_lab",
    "with_departments",
]
