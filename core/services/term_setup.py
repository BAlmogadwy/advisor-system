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
from dataclasses import dataclass, field
from typing import Any

from django.db.models import Count

from core.models import Department, Instructor, Student
from core.services import course_department
from core.services.course_teachers import ListKey, TeacherList, TeacherLists, Teachers
from core.services.elective_lists import lists_to_edit
from core.services.elective_validation import (
    ElectiveSelection,
    UnsavedLists,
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
from core.services.section_home_report import short_name
from core.services.section_limits import known_programmes, saved_limits, teaches
from core.services.section_plan_pipeline import size_demand
from core.services.section_planning import Sizes, size_by_rule, slot_declared_limits
from core.services.section_teacher_assignment import most_sections, weekly_sessions
from core.services.student_sections import cohort_of_student_section
from core.services.teacher_cover import Taught, share_out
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
    plans = {code: _electives(setup, code) for code in setup.programmes}
    demands = _demands(setup, setup.programmes, _unsaved(setup, chosen))
    sized = _sized(demands)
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


def _electives(setup: Setup, code: str) -> ElectiveSelection:
    return ElectiveSelection(code, str(setup.year), setup.term, side=setup.side)


def _unsaved(setup: Setup, chosen: Mapping[str, Any]) -> UnsavedLists:
    """The lists of electives of a request, which are not saved yet."""
    if set(chosen) - set(setup.programmes):
        raise SetupError("UNKNOWN_PROGRAMME", "A list is of a programme that is not set up.")
    return {
        (code, setup.side): _electives(setup, code).replacement(rows)
        for code, rows in chosen.items()
    }


def _demands(
    setup: Setup, programmes: Iterable[str], unsaved: UnsavedLists
) -> dict[str, PlanningDemand]:
    """The courses that the students of each of these programmes need in the term."""
    return {
        code: build_planning_demand(
            setup.year,
            setup.term,
            code,
            section=setup.side,
            # AI2 offers what AI offers, so it changes with the list of AI.
            unsaved={key: unsaved[key] for key in unsaved if key[0] in programme_variants(code)},
        )
        for code in programmes
    }


def _sized(demands: Mapping[str, PlanningDemand]) -> dict[str, Any]:
    """The sections these programmes need together, as Section Planning has them."""
    return size_demand(
        demands.values(), capacity_programs=demands, rules=Sizes(), with_programs=True
    )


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
    setup: Setup,
    sections: Iterable[Mapping[str, Any]],
    chosen: Mapping[str, Any],
    unsaved: Iterable[TeacherList],
) -> dict[str, Any]:
    """Who may teach the courses that a timetable gives times to, and how many of the sections
    each of them would get (``teacher_cover``). ``sections`` and ``chosen`` are those of
    ``numbers``.

    ``courses`` has a row for each list that this department names the teachers of, with all the
    sections that go by it (ADR-042). A course it teaches (``ours``) has one list for the whole
    college: the sections of the other departments' students are counted too, and ``for`` says how
    many each department has. A course of another college has those of its own students. After
    them come the other departments' courses that these students need. There are the names only,
    and who chose them (``chosen_by``).

    The teachers of a row are as they are saved, and its ``hours`` are those of one section. The
    numbers are counted with the ``unsaved`` lists in the place of the saved ones: ``given`` by
    teacher, ``without`` for the sections that have nobody, and for each of the ``people`` the
    ``hours`` they would have in all of it.
    """
    lists = TeacherLists(setup.side)
    new = {one.key: one.teachers for one in unsaved}
    if any(lists.in_charge(key) != setup.department for key in new):
        raise SetupError("NOT_THEIRS", "Another department names the teachers of this course.")
    found = _by_list(setup, sections, chosen, lists)
    own = {key: one for key, one in found.items() if lists.in_charge(key) == setup.department}

    added = {pk for its in new.values() for pk, _most in its} - lists.people.keys()
    people = lists.people | Instructor.objects.in_bulk(added)
    if added - people.keys():
        raise SetupError("UNKNOWN_TEACHER", "One of these teachers is not an instructor any more.")
    counted = {key: new.get(key, lists.teachers(key)) for key in own}
    named = {pk for key in own for pk, _most in (*lists.teachers(key), *counted[key])}
    active = {pk for pk in named if people[pk].is_active}
    weekly = {pk: most for pk in active if (most := people[pk].max_weekly_hours or 0) > 0}

    taught = [
        one.taught(tuple(its for its in counted[key] if its[0] in active), ours=not key.students_of)
        for key, one in own.items()
    ]
    shares = share_out(taught, weekly)
    hours: Counter[int] = Counter()
    for course, share in zip(taught, shares, strict=True):
        hours.update({pk: number * course.hours for pk, number in share.items()})
    titles = course_department.titles()
    return {
        "courses": [
            {
                **one.to_wire(),
                **lists.to_wire(key),
                "ours": course.ours,
                "hours": course.hours,
                "given": share,
                "without": course.sections - sum(share.values()),
            }
            for (key, one), course, share in zip(own.items(), taught, shares, strict=True)
        ]
        + [
            {
                **one.to_wire(),
                "course": key.course,
                "ours": False,
                "chosen_by": titles[lists.in_charge(key)],
                "instructors": lists.names(key),
            }
            for key, one in found.items()
            if key not in own
        ],
        "people": [
            {
                "id": pk,
                "full_name": people[pk].full_name,
                "full_name_ar": people[pk].full_name_ar,
                "is_active": people[pk].is_active,
                "max_weekly_hours": weekly.get(pk),
                "hours": hours[pk],
            }
            for pk in sorted(named)
        ],
    }


@dataclass
class _Sections:
    """The sections that go by one list of teachers. ``row`` is the first of their rows in the
    plans. ``of`` has how many there are for each department, or for the part of it that is set
    up, and ``mixed`` whether others than that part have some."""

    row: Mapping[str, Any]
    title: str
    of: Counter[str] = field(default_factory=Counter)
    mixed: bool = False

    def taught(self, named: Teachers, *, ours: bool) -> Taught:
        """The course as the timetable itself reads it: what a section of it takes of a
        teacher's week, and how many of them each of those ``named`` may have."""
        hours, sections = self.row["credit_hours"], self.of.total()
        classes, policy = weekly_sessions(
            self.row["course_code"], self.row["course_key"], hours, ""
        )
        numbers = [(pk, most) for pk, most in named if most is not None]
        anybody, limits = most_sections(sections, policy, numbers)
        most = dict.fromkeys((pk for pk, _most in named), anybody or sections) | dict(limits)
        return Taught(sections, classes, hours or 3, most, ours)

    def to_wire(self) -> dict[str, Any]:
        each = [{"name": name, "sections": number} for name, number in self.of.items()]
        return {
            "course_code": self.row["course_code"],
            "title": self.title,
            "sections": self.of.total(),
            "for": each if self.mixed else [],
        }


def _by_list(
    setup: Setup,
    sections: Iterable[Mapping[str, Any]],
    chosen: Mapping[str, Any],
    lists: TeacherLists,
) -> dict[ListKey, _Sections]:
    """The sections that these programmes need, by the list of teachers they go by, and with them
    every other section that goes by a list of this department."""
    found: dict[ListKey, _Sections] = {}

    def add(department: str, programmes: Iterable[str], rows: Iterable[Mapping[str, Any]]) -> None:
        others = programmes is not setup.programmes
        whole = sorted(programmes) == course_department.programmes_of(department, lists.homes)
        name = short_name(programmes) if whole else "/".join(programmes)
        for row in rows:
            key = lists.key_of(row["course_key"], department)
            if row["off_timetable"] or row["no_course"]:
                continue
            if others and lists.in_charge(key) != setup.department:
                continue
            title = row.get("title") or lists.about(key).name or row["course_name"]
            one = found.setdefault(key, _Sections(row, title))
            one.of[name] += row["num_sections"]
            one.mixed |= others

    add(setup.department, setup.programmes, sections)
    rest: dict[str, list[str]] = defaultdict(list)
    for code, department in sorted(lists.homes.items()):
        if code not in setup.programmes:
            rest[department].append(code)
    unsaved = _unsaved(setup, chosen)
    for department in sorted(rest, key=lambda one: (one != setup.department, one)):
        # Each department by itself, as its own page has it.
        add(
            department,
            rest[department],
            _sized(_demands(setup, rest[department], unsaved))["plan"],
        )
    return found
