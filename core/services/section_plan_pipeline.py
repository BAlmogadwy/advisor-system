"""
core/services/section_plan_pipeline.py
The one pipeline behind Section Planning's Generate and Export.

The sections are the ones Generate makes: it reads the same courses for each student
(``reporting.resolve_elective_recommendations``, ``section_planning.course_facts``) and
sizes them with the same function (``section_planning.size_courses``). So an elective slot
without a course has a row under its own name (``no_course`` says why). Courses that never
stand on a timetable (projects, training, the 101 courses) keep their row too, because
somebody opens their sections; the row says ``off_timetable`` and they are added up apart.

The department plans ONE section (campus) at a time: the male section (``M``)
or the female section (``F``), never both together. Demand is per student
(``reporting.build_planning_demand``) of the chosen section only, so a student
of the other section never changes the plan; students with no recorded section
(``no_section``) and those who left (``left_students``) are in neither plan, only
counted.

Seat limits follow one order everywhere (``compute_section_plan``): a what-if
draft, then the lowest limit a programme in scope declares
(``lowest_declared_capacities``) or, for a resolved elective without a limit of
its own, its slot's (``slot_declared_limits`` + ``fold_slot_limits``), then the
25/40/50 rules. A limit belongs to a programme and a section: men and women
have limits of their own (``section_limits``).

Programmes of several departments planned together (``TIMETABLE_DEPARTMENT_SECTIONS``):
each department opens the sections of its own students, as the builder does
(``section_home_plan``), and a row says how many each of them opens.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from core.services.elective_slots import NO_COURSE_FOR_STUDENT
from core.services.reporting import (
    PLANNING_SECTIONS,
    PlanningDemand,
    StudentDemand,
    build_planning_demand,
)
from core.services.section_home_plan import (
    PlannedStudent,
    count_by_department,
    departments_apart,
    own_terms,
    with_departments,
)
from core.services.section_home_report import short_name
from core.services.section_planning import (
    Sizes,
    compute_plan_summary,
    course_facts,
    programmes_with_students,
    size_courses,
)
from core.services.timetable_course_exclusion import is_generate_excluded_course

__all__ = [
    "OFF_TIMETABLE",
    "PLANNING_SECTIONS",
    "not_planned_note",
    "plan_all_programmes",
    "plan_programme",
    "plan_programmes",
    "size_demand",
    "standing_text",
]


@dataclass
class _Aggregates:
    """Seat demand keyed by planner course identity."""

    demand: Counter[str]
    metadata: dict[str, dict[str, Any]]
    programs_of: dict[str, set[str]]
    #: course identity -> the students counted in it, in the order they were counted.
    students_of: dict[str, list[int]]
    #: student -> their courses, each its code and its identity.
    courses_of: dict[int, list[tuple[str, str]]]

    def off_timetable(self) -> set[str]:
        """The courses, by identity, that Generate leaves out of every timetable."""
        return {
            key
            for key, facts in self.metadata.items()
            if is_generate_excluded_course(facts["course_code"], facts["course_name"])
        }


def _aggregate(students: Iterable[StudentDemand]) -> _Aggregates:
    students = list(students)
    facts = course_facts((s.program, code) for s in students for code in s.courses)
    demand: Counter[str] = Counter()
    metadata: dict[str, dict[str, Any]] = {}
    programs_of: dict[str, set[str]] = defaultdict(set)
    students_of: dict[str, list[int]] = defaultdict(list)
    courses_of: dict[int, list[tuple[str, str]]] = {}
    for student in students:
        own = courses_of[student.student_id] = []
        for code in student.courses:
            its = facts[student.program, code]
            key = its["course_key"]
            metadata.setdefault(key, its)
            demand[key] += 1
            students_of[key].append(student.student_id)
            own.append((code, key))
            if student.program:
                programs_of[key].add(student.program)
    return _Aggregates(demand, metadata, programs_of, students_of, courses_of)


def _by_department(
    rows: list[dict[str, Any]],
    demands: list[PlanningDemand],
    aggregates: _Aggregates,
    sizes: Sizes,
    *,
    programs: Iterable[str],
    section: str,
) -> list[dict[str, Any]]:
    """The rows with the sections each department opens for its own students.

    As the timetable builder counts them, so for the courses on a timetable: the rows of a
    graduation project or a training stay as they are. The same rows when the programmes are
    of one department, or nobody counts them apart.
    """
    students = {s.student_id: s.program for d in demands for s in d.students}
    homes = departments_apart(sorted({*programs, *students.values()}))
    if not homes:
        return rows
    off = aggregates.off_timetable()
    planned = {
        sid: [(code, key) for code, key in courses if key not in off]
        for sid, courses in aggregates.courses_of.items()
    }
    terms = own_terms(
        {sid: (students[sid], [code for code, _key in own]) for sid, own in planned.items()},
        {sid: slots for d in demands for sid, slots in d.slot_of.items()},
    )
    shares = count_by_department(
        homes,
        [
            PlannedStudent(sid, students[sid], terms.get(sid), tuple(own))
            for sid, own in planned.items()
        ],
        aggregates.metadata,
        [pick for d in demands for pick in d.elective_picks],
        sizes,
        gender=section,
    )
    programmes_of = defaultdict(list)
    for program, department in homes.items():
        programmes_of[department].append(program)
    counted = with_departments(rows, shares)
    for row in counted:
        for its in row.get("departments", ()):
            its["short"] = short_name(programmes_of[its["department"]])
    return counted


def _dropped_report(dropped: Iterable[tuple[str, str, str, int]]) -> dict[str, Any]:
    """Students whom none of a slot's courses suits: stated, never silently lost.

    A slot without a course that could suit anybody has a row of its own in the plan, and
    says it there (``no_course``).
    """
    merged: Counter[tuple[str, str, str]] = Counter()
    for prog, slot, reason, n in dropped:
        if reason in NO_COURSE_FOR_STUDENT:
            merged[(prog, slot, reason)] += int(n)
    rows = [
        {"program": prog, "slot": slot, "reason": reason, "students": n}
        for (prog, slot, reason), n in sorted(merged.items())
    ]
    return {"dropped": rows, "dropped_total": sum(merged.values())}


def _distinct(student_ids: Iterable[int]) -> list[int]:
    """The students of one course, each once, in ascending id order.

    A roster names a student once, because they register once, even where the
    seat demand counted them twice (it is what sized the sections).
    """
    return sorted({int(sid) for sid in student_ids})


def not_planned_note(result: Mapping[str, Any]) -> str:
    """Whom a plan leaves out and why, as both workbooks say it; "" for nobody."""
    notes = []
    for key, why in (
        ("no_section", "no recorded section"),
        ("left_students", "left the university"),
    ):
        count = int(result.get(key) or 0)
        if count:
            plural, has, is_ = ("", "has", "is") if count == 1 else ("s", "have", "are")
            notes.append(f"{count} student{plural} {has} {why} and {is_} not in this plan.")
    return " ".join(notes)


#: How both workbooks mark a course that never stands on a timetable.
OFF_TIMETABLE = "Not on the timetable"
#: And an elective slot that stands in the plan itself, by why it does.
_NO_COURSE_TEXT = {
    "invalid_mapping": "The chosen courses cannot be used",
}


def standing_text(row: Mapping[str, Any]) -> str:
    """What a row of the plan is when it is no course with classes; "" for one that is."""
    if row.get("off_timetable"):
        return OFF_TIMETABLE
    reason = row.get("no_course")
    return _NO_COURSE_TEXT.get(str(reason), "No course chosen") if reason else ""


def size_demand(
    demands: Iterable[PlanningDemand],
    *,
    capacity_programs: Iterable[str],
    rules: Sizes,
    with_programs: bool = False,
    with_rosters: bool = False,
) -> dict[str, Any]:
    """Size one scope of ONE section: a row per course, the summary its KPIs total.

    ``no_course`` in a row is the reason why an elective slot stands there itself: nothing
    valid is published for it (``resolve_elective_recommendations``). It is "" for a course.

    ``with_rosters`` adds ``student_ids`` to every row: the students whose
    recommendations made that course's demand, each once. It is off by default
    so the page's own result never carries a student list it does not show.
    """
    demands = list(demands)
    capacity_programs = list(capacity_programs)
    sections = {demand.section for demand in demands}
    if len(sections) != 1:
        raise ValueError(f"a plan is for one section, not {sorted(sections)}")
    (section,) = sections
    aggregates = _aggregate(s for d in demands for s in d.students)
    sized = size_courses(
        aggregates.demand,
        aggregates.metadata,
        [pick for d in demands for pick in d.elective_picks],
        rules,
        programs=capacity_programs,
        sides=(section,),
    )
    rows = _by_department(
        sized.rows, demands, aggregates, rules, programs=capacity_programs, section=section
    )
    rows.sort(key=lambda r: (r["department"], r["course_code"], r["course_name"]))
    off_timetable = aggregates.off_timetable()
    # A slot that no published course suits has no row, whatever it is dropped for.
    dropped_for = {
        (prog, slot): reason for d in demands for prog, slot, reason, _n in d.dropped_slots
    }
    for row in rows:
        key, code = row["course_key"], row["course_code"]
        row["limit_source"] = sized.sources.get(key, "rule")
        if "departments" in row and row["limit_source"] != "draft":
            row["limit_source"] = "department"  # each its own, said with its sections
        slot = sized.slots.get(code)
        row["slots"] = sorted(slot["slots"]) if slot else []
        programs_of = sorted(aggregates.programs_of.get(key, set()))
        row["off_timetable"] = key in off_timetable
        row["no_course"] = next(
            (dropped_for[prog, code] for prog in programs_of if (prog, code) in dropped_for), ""
        )
        if with_programs:
            row["programs"] = programs_of
        if with_rosters:
            row["student_ids"] = _distinct(aggregates.students_of.get(key, ()))
    return {
        "section": section,
        "student_count": sum(len(d.students) for d in demands),
        "no_section": sum(d.no_section for d in demands),
        "left_students": sum(d.left_students for d in demands),
        "plan": rows,
        "summary": compute_plan_summary(rows),
        "electives": _dropped_report(r for d in demands for r in d.dropped_slots),
    }


def plan_programme(
    year: int,
    semester: int,
    program: str,
    rules: Sizes,
    *,
    section: str,
    with_rosters: bool = False,
) -> dict[str, Any]:
    """One programme's section, sized by the programme's own declared limits."""
    demand = build_planning_demand(year, semester, program, section=section)
    return size_demand(
        [demand], capacity_programs=[program], rules=rules, with_rosters=with_rosters
    )


def plan_programmes(
    year: int,
    semester: int,
    programs: list[str],
    rules: Sizes,
    *,
    section: str,
    with_rosters: bool = False,
) -> dict[str, Any]:
    """Several programmes' section: each on its own, and pooled as the builder pools them."""
    per_programme = []
    demands: list[PlanningDemand] = []
    for program in programs:
        demand = build_planning_demand(year, semester, program, section=section)
        demands.append(demand)
        per_programme.append(
            {
                "program": program,
                **size_demand(
                    [demand],
                    capacity_programs=[program],
                    rules=rules,
                    with_rosters=with_rosters,
                ),
            }
        )
    combined = size_demand(
        demands,
        capacity_programs=programs,
        rules=rules,
        with_programs=True,
        with_rosters=with_rosters,
    )
    return {
        "section": combined["section"],
        "student_count": combined["student_count"],
        "no_section": combined["no_section"],
        "left_students": combined["left_students"],
        "combined_plan": combined["plan"],
        "combined_summary": combined["summary"],
        "electives": combined["electives"],
        "programs": per_programme,
    }


def plan_all_programmes(
    year: int,
    semester: int,
    rules: Sizes,
    *,
    section: str,
    with_rosters: bool = False,
) -> dict[str, Any]:
    """Every student of the section, sized by the lowest limit any programme in scope declares.

    The programmes in scope are those with students, whatever their section:
    the limits panel shows the same lowest declared limit.
    """
    demand = build_planning_demand(year, semester, None, section=section)
    return size_demand(
        [demand],
        capacity_programs=programmes_with_students(),
        rules=rules,
        with_rosters=with_rosters,
    )
