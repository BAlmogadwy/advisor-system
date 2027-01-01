"""What each department has in a timetable of several departments, for the pages.

Read from the timetable as it stands: the sections with the department that opened each
(``ScenarioSectionHome``), their own limits, and what the students ask for now. It counts
places, never people: who sits where is the seating's answer, and that changes with every
class that moves. So ``away`` are the students of a department who are more than its own
seats, and ``free`` the seats its own students leave to others.

``checks`` are the few things a person may want to change by hand. Nothing here changes
anything, and nothing here is asked with ``TIMETABLE_DEPARTMENT_SECTIONS`` off.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from typing import Any

from core.models import (
    Department,
    ProgrammeRequirement,
    ScenarioSectionBudget,
    Student,
    TimetableScenario,
)
from core.services import course_department
from core.services.natural_order import natural_key
from core.services.programme_meeting_patterns import scenario_programmes
from core.services.section_home_plan import (
    chairs_by_section,
    departments_apart,
    largest_lab,
    section_homes,
    taught_in_a_lab,
)
from core.services.section_homes import (
    FEW_STUDENTS,
    Need,
    Share,
    share_sections,
    small_raises,
    students_of_the_last_section,
)
from core.services.section_planning import lowest_declared_capacities
from core.services.student_helpers import normalize_code
from core.services.timetable_demand import load_scenario_course_demands
from core.services.timetable_regular_students import regular_student_ids


def short_name(programs: Iterable[str]) -> str:
    """A department as a class shows it: its programmes, a second plan not named (AI/DS)."""
    return "/".join(sorted({program.rstrip("0123456789") for program in programs}))


def limits_apart(
    programs: Iterable[str], rule: Mapping[str, int], *, side: str
) -> dict[str, dict[str, int]]:
    """Students a section in each department that teaches a course, by the course's code:
    only the courses for which that differs. Empty when nobody counts them apart.

    ``rule`` is the size of a section by the rule, for a department that declares no limit.
    The largest lab, which may lower a limit, is not asked: a limit is what is typed.
    """
    homes = departments_apart(programs)
    programmes: dict[str, list[str]] = defaultdict(list)
    for program, home in sorted(homes.items()):
        programmes[home].append(program)
    limits: dict[str, dict[str, int]] = defaultdict(dict)
    for own in programmes.values():
        taught = ProgrammeRequirement.objects.filter(program__in=own)
        codes = {normalize_code(c) for c in taught.values_list("course_code", flat=True)}
        codes &= rule.keys()
        declared = lowest_declared_capacities(
            own, {code: {"course_code": code} for code in codes}, sides=(side,)
        )
        for code in codes:
            limits[code][short_name(own)] = declared.get(code, rule[code])
    return {code: its for code, its in limits.items() if len(set(its.values())) > 1}


def departments_of(scenario: TimetableScenario) -> list[dict[str, Any]]:
    """The departments of a timetable whose sections have one, by code; empty for any other.

    ``name`` and ``name_ar`` are the college's own, ``short`` is what a class shows.
    """
    if not section_homes(scenario.pk):
        return []
    known = course_department.homes()
    programmes: dict[str, list[str]] = defaultdict(list)
    for program in scenario_programmes(scenario):
        if home := known.get(program):
            programmes[home].append(program)
    names = {
        code: (name, name_ar)
        for code, name, name_ar in Department.objects.values_list("code", "name", "name_ar")
    }
    return [
        {
            "code": code,
            "short": short_name(own),
            "name": names[code][0],
            "name_ar": names[code][1],
            "programmes": own,
        }
        for code, own in sorted(programmes.items())
    ]


def department_of_each_section(scenario_id: int) -> dict[tuple[str, str], dict[str, str]]:
    """The department on each class, by ``(course_key, section_label)``: its code and its
    short name. Empty for a timetable whose sections have no department."""
    homes = section_homes(scenario_id)
    if not homes:
        return {}
    short = {
        row["code"]: row["short"]
        for row in departments_of(TimetableScenario.objects.get(pk=scenario_id))
    }
    return {
        section: {"code": code, "short": short.get(code, code)} for section, code in homes.items()
    }


def department_report(scenario: TimetableScenario) -> dict[str, Any] | None:
    """The departments, their courses and the checks; None when no section has a department.

    ``courses`` has a row for each course the timetable plans, by its code, with one entry
    for each department that opens a section of it or has students who ask for it.
    """
    departments = departments_of(scenario)
    if not departments:
        return None
    codes = [row["code"] for row in departments]
    homes = section_homes(scenario.pk)
    limits: dict[str, dict[str, dict[str, int]]] = defaultdict(lambda: defaultdict(dict))
    for (course_key, label), chairs in chairs_by_section(scenario.pk).items():
        limits[course_key][homes[course_key, label]][label] = chairs
    asked, students = _asked(scenario.pk)

    budgets = {
        budget.course_key or budget.course_code: budget
        for budget in ScenarioSectionBudget.objects.filter(scenario=scenario)
    }
    programmes = scenario_programmes(scenario)
    in_labs = taught_in_a_lab(
        programmes,
        {
            key: {"course_code": budget.course_code, "credit_hours": budget.credit_hours}
            for key, budget in budgets.items()
        },
    )
    lab = largest_lab(programmes, scenario.gender)

    courses, checks = [], []
    totals: dict[str, Counter[str]] = {code: Counter() for code in codes}
    for key, budget in sorted(budgets.items(), key=lambda item: (item[1].course_code, item[0])):
        shares = {
            code: _share(
                code, limits[key].get(code, {}), asked[key].get(code), budget.max_per_section
            )
            for code in codes
            if limits[key].get(code) or asked[key].get(code)
        }
        course = {
            "course_key": key,
            "course_code": budget.course_code,
            "course_name": budget.course_name,
        }
        rows = [_row(share, limits[key].get(code, {})) for code, share in shares.items()]
        courses.append({**course, "departments": rows})
        for row in rows:
            totals[row["department"]].update(
                {name: row[name] for name in ("sections", "seats", "away", "free")}
            )
        checks += [
            {**course, **check}
            for check in _checks(shares, limits[key], lab if key in in_labs else None)
        ]
    return {
        "departments": [
            {**row, "students": students[row["code"]], **_all_named(totals[row["code"]])}
            for row in departments
        ],
        "courses": courses,
        "checks": checks,
    }


def _asked(scenario_id: int) -> tuple[Mapping[str, Mapping[str, Counter[bool]]], Counter[str]]:
    """The regular (True) and the irregular (False) students of each course, by department,
    and the students of each department."""
    rows = load_scenario_course_demands(scenario_id)
    programmes = {
        student: program or ""
        for student, program in Student.objects.filter(
            student_id__in={row.student_id for row in rows}
        ).values_list("student_id", "program")
    }
    known = course_department.homes()
    home = {student: known.get(program, "") for student, program in programmes.items()}
    # The planned courses are the offered ones, as when the sections were counted.
    regular = regular_student_ids(
        scenario_id, rows, programmes, offered={row.course_code for row in rows}
    )
    asked: dict[str, dict[str, Counter[bool]]] = defaultdict(lambda: defaultdict(Counter))
    for row in rows:
        asked[row.course_key][home.get(row.student_id, "")][row.student_id in regular] += 1
    return asked, Counter(home.values())


def _share(
    department: str, sections: Mapping[str, int], asking: Counter[bool] | None, course_max: int
) -> Share:
    """A department's sections of one course; its limit is the lowest of theirs."""
    count = asking or Counter()
    limit = min(sections.values(), default=course_max)
    return Share(Need(department, count[True], count[False], max(1, limit)), len(sections))


def _row(share: Share, sections: Mapping[str, int]) -> dict[str, Any]:
    seats = sum(sections.values())
    return {
        "department": share.department,
        "sections": share.sections,
        "labels": sorted(sections, key=natural_key),
        "max_students": sorted(set(sections.values())),
        "seats": seats,
        "regular": share.need.regular,
        "irregular": share.need.irregular,
        "away": max(0, share.need.students - seats),
        "free": max(0, seats - share.need.students),
    }


def _checks(
    shares: Mapping[str, Share], limits: Mapping[str, Mapping[str, int]], lab: int | None
) -> list[dict[str, Any]]:
    """What a person may want to look at for one course; ``lab``: its largest lab's chairs."""
    found: list[dict[str, Any]] = []
    asking = sum(share.need.students for share in shares.values())
    chairs_of_all = [
        chairs for of_department in limits.values() for chairs in of_department.values()
    ]
    missing = asking - sum(chairs_of_all)
    if missing > 0:
        found.append({"code": "more_students_than_seats", "students": missing})
    too_large = {
        label: chairs
        for of_department in limits.values()
        for label, chairs in of_department.items()
        if lab is not None and chairs > lab
    }
    if too_large:
        found.append(
            {
                "code": "limit_above_the_labs",
                "sections": sorted(too_large, key=natural_key),
                "chairs": lab,
            }
        )
    last = students_of_the_last_section(asking, chairs_of_all)
    if missing <= 0 < last <= FEW_STUDENTS:
        found.append({"code": "section_for_few_students", "students": last})
    needs = [share.need for share in shares.values()]
    # A raise saves a section of the count: only while the timetable has just as many.
    if sum(s.sections for s in shares.values()) == sum(s.sections for s in share_sections(needs)):
        found += [
            {
                "code": "small_raise_saves_a_section",
                "department": r.department,
                "max_students": r.limit,
                "raised": r.raised,
                "saved": r.sections - r.sections_then,
            }
            for r in small_raises(needs, highest=lab)
        ]
    return found


def _all_named(total: Counter[str]) -> dict[str, int]:
    return {name: total[name] for name in ("sections", "seats", "away", "free")}


__all__ = ["department_of_each_section", "department_report", "departments_of", "short_name"]
