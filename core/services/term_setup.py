"""The page "Term setup": what a department decides before a term's timetable, step by step.

One department, some of its programmes and one side at a time. The page has no values of its own
(ADR-038). It shows and saves those of the other screens, and its numbers come from the functions
that Section Planning and Generate go by, so a step says what a timetable made now would have.

Lists of electives or of teachers that somebody is still choosing can stand in the place of the
saved ones. They are counted by the same functions too, so the page says the same before and after
the save.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from django.db.models import Count

from core.models import Department, Instructor, Student
from core.services import course_department
from core.services.course_identity import programmes_serving_course
from core.services.course_instructor_assignment import (
    ListKey,
    TeacherList,
    Teachers,
    lists_on_file,
    lists_to_wire,
    teachers_in,
)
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
from core.services.section_teacher_assignment import most_sections, weekly_sessions
from core.services.student_sections import cohort_of_student_section
from core.services.teacher_cover import Taught, share_out
from core.services.term_electives import SIDES
from core.services.timetable_online import normalise_course_code
from core.services.timetable_pr4_instructor import resolvers_of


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
        "sections": _sections(sized["plan"], setup, plans, demands.values()),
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
    rows: list[dict[str, Any]],
    setup: Setup,
    plans: Mapping[str, ElectiveSelection],
    demands: Iterable[PlanningDemand],
) -> list[dict[str, Any]]:
    """The rows of the plan, each with what the programmes say of it themselves.

    ``title`` is the name to show: a course that fills an elective has the one it was chosen by.
    Its ``course_name`` is the catalogue's, which may be in Arabic only.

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
    titles = {
        (program, code): option["course_name"]
        for program, _slot, code, _students in picks
        if (option := plans[program].catalogue_option(code)[0])
    }
    home = course_department.homes()
    for row in rows:
        code = row["course_code"]
        chosen = (titles.get((program, code)) for program in row["programs"])
        row["title"] = next(filter(None, chosen), row["course_name"])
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


def teachers(
    setup: Setup, rows: Iterable[Mapping[str, Any]], chosen: Iterable[TeacherList]
) -> dict[str, Any]:
    """Who may teach each course that a timetable gives times to, and how many of its sections
    each of them would get (``teacher_cover``). ``rows`` are the ``sections`` of ``numbers``.

    The ``lists`` of a course are as they are saved, and its ``hours`` are those of one section.
    The numbers are counted with the ``chosen`` ones, which are not saved yet, in the place of
    those: ``given`` by teacher, ``without`` for the sections that have nobody, and the ``hours``
    everybody would have in all these courses.
    """
    rows = [row for row in rows if not row["off_timetable"] and not row["no_course"]]
    chosen = list(chosen)
    if {one.program for one in chosen} - set(setup.programmes):
        raise SetupError("UNKNOWN_PROGRAMME", "A list is of a programme that is not set up.")
    on_file = lists_on_file(setup.side, setup.programmes)
    counted = {key: teachers_in(links) for key, links in on_file.items()}
    counted |= {one.key: one.teachers for one in chosen}
    serving = programmes_serving_course(setup.programmes)
    lists = [_lists_of(row, serving, counted) for row in rows]

    people = {
        link.instructor_id: link.instructor
        for keys in lists
        for key in keys
        for link in on_file.get(key, ())
    }
    added = {pk for one in chosen for pk, _most in one.teachers}
    people |= Instructor.objects.in_bulk(added)
    if added - people.keys():
        raise SetupError("UNKNOWN_TEACHER", "One of these teachers is not an instructor any more.")
    active = {pk: one for pk, one in people.items() if one.is_active}
    weekly = {pk: most for pk, one in active.items() if (most := one.max_weekly_hours or 0) > 0}

    resolve, limit = resolvers_of(
        ((*key, pk, most) for key, its in counted.items() for pk, most in its if pk in active),
        serving,
    )
    taught = [
        _taught(row, [pk for key in keys for pk, _most in counted.get(key, ())], resolve, limit)
        for row, keys in zip(rows, lists, strict=True)
    ]
    shares = share_out(taught, weekly)
    hours: Counter[int] = Counter()
    for one, share in zip(taught, shares, strict=True):
        hours.update({pk: number * one.hours for pk, number in share.items()})
    return {
        "courses": [
            {
                "course_key": row["course_key"],
                "course_code": row["course_code"],
                "lists": lists_to_wire({key: on_file.get(key, []) for key in keys}),
                "hours": one.hours,
                "given": share,
                "without": one.sections - sum(share.values()),
            }
            for row, keys, one, share in zip(rows, lists, taught, shares, strict=True)
        ],
        "people": [
            {
                "id": pk,
                "full_name": one.full_name,
                "full_name_ar": one.full_name_ar,
                "is_active": one.is_active,
                "max_weekly_hours": weekly.get(pk),
                "hours": hours[pk],
            }
            for pk, one in sorted(people.items())
        ],
    }


def _lists_of(
    row: Mapping[str, Any],
    serving: Callable[[object], list[str]],
    counted: Mapping[ListKey, Teachers],
) -> list[ListKey]:
    """The lists that name a course's teachers: one of each programme whose students sit in it,
    when that programme teaches it, or has such a list all the same."""
    code = normalise_course_code(row["course_code"])
    keys = [(program, code) for program in serving(row["course_key"])]
    return [key for key in keys if key[0] in row["limit_programmes"] or key in counted]


def _taught(
    row: Mapping[str, Any],
    named: Iterable[int],
    resolve: Callable[[object, object], set[int]],
    limit: Callable[[object, object], dict[int, int]],
) -> Taught:
    """A course as the timetable itself reads it: what a section of it takes of a teacher's
    week, who of those ``named`` may teach it, and how many sections of it."""
    key, code, sections = row["course_key"], row["course_code"], row["num_sections"]
    classes, policy = weekly_sessions(code, key, row["credit_hours"], "")
    anybody, own = most_sections(sections, policy, limit(key, code).items())
    most, may = dict(own), resolve(key, code)
    return Taught(
        sections=sections,
        classes=classes,
        hours=row["credit_hours"] or 3,
        most={pk: most.get(pk, anybody or sections) for pk in named if pk in may},
        ours=row["ours"],
    )
