"""Who sits in which section this term, as the registrar recorded it, and each student's week.

ABOUT REAL REGISTRATIONS. A forecast, a draft or a timetable being planned is never read here:
`timetable_snapshots` says which row is which. The pages about one student read one week at a
time (`student_sections.get_student_term_baseline`); a page about a section needs fifty at once,
so this reads them in a few queries, by the same rules, and a test holds the two together.

A SECTION counts as running when somebody sits in it. Its number of students is the students of
this college: how many seats it has, and who else takes them, only the portal knows.

A COURSE is its code, and where one code is the code of two courses also its name. In 1448 CS111
is "Programming I" in the old plans and "Fundamentals of programming" in the new ones: a section
of the one is no place for a student of the other, whatever programmes the two are open to.

Nothing here writes.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any

from django.db.models import Count, OuterRef, QuerySet, Subquery

from core.models import (
    Course,
    ElectiveCourse,
    ProgrammeRequirement,
    Student,
    StudentCourse,
    StudentTermSection,
    TermSection,
)
from core.services.arabic_text import normalise
from core.services.student_helpers import is_elective_slot, normalize_code
from core.services.student_plan import ONLINE_BUILDING, current_courses_will_be_done
from core.services.student_sections import (
    OTHER_BRANCH_SECTION_COHORT,
    cohort_of_student_section,
    section_course_key,
    section_gender,
    section_is_open_to,
    snapshot_class_filter,
)
from core.services.timetable_course_exclusion import (
    EXCLUDED_NAME_KEYWORDS,
    EXCLUDED_NAME_PATTERNS_PROJECT,
)
from core.services.timetable_snapshots import SnapshotClass

DAYS = ("SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT")
_DAY_INDEX = {day: index for index, day in enumerate(DAYS)}
_CLOCK = re.compile(r"(\d{1,2}):(\d{2})(?::00)?", re.ASCII)
#: The week as one number: a bit for every five minutes of it.
_STEP = 5
_DAY_BITS = 24 * 60 // _STEP
#: "PROJECT I", and not "PROJECT IMPLEMENTATION".
_PROJECT = re.compile(
    "|".join(rf"\b{re.escape(text)}\b" for text in sorted(EXCLUDED_NAME_PATTERNS_PROJECT))
)
#: A numbered project in Arabic, as in "مشروع (1)".
_PROJECT_ARABIC = re.compile(r"مشروع\s*\(\s*\d\s*\)")


def stays_with_its_supervisor(names: Iterable[object]) -> bool:
    """Whether a course of any of these names is a project or training.

    By NAME, never by number: IS383 and DS487 are ordinary courses with the numbers of a project.
    """
    for raw in names:
        name = " ".join(str(raw or "").split()).lower()
        if any(word in name for word in EXCLUDED_NAME_KEYWORDS):
            return True
        if _PROJECT.search(name) or _PROJECT_ARABIC.search(name):
            return True
    return False


def code_of(course: str) -> str:
    """The code people know a course by."""
    return course.partition("::")[0]


def _folded(name: object) -> str:
    """A course's name as it is compared: its letters and digits, however they are written."""
    return "".join(filter(str.isalnum, normalise(str(name or "")).upper()))


def label_order(label: object) -> tuple[Any, ...]:
    """M2 before M11."""
    return tuple(
        (0, int(part), "") if part.isdigit() else (1, 0, part)
        for part in re.findall(r"\d+|\D+", str(label or "").upper())
    )


def _minutes(clock: object) -> int | None:
    match = _CLOCK.fullmatch(str(clock or "").strip())
    if match is None:
        return None
    hours, minutes = int(match[1]), int(match[2])
    return hours * 60 + minutes if hours <= 23 and minutes <= 59 else None


def clock(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


@dataclass(frozen=True, order=True)
class Meeting:
    """One class of a section, in minutes from midnight."""

    day: int
    start: int
    end: int
    online: bool

    @property
    def row(self) -> dict[str, Any]:
        """The class as every page about a timetable names it."""
        return {
            "day": DAYS[self.day],
            "start": clock(self.start),
            "end": clock(self.end),
            "online": self.online,
        }


@dataclass(frozen=True)
class Section:
    """A section somebody sits in this term."""

    id: int
    #: Its code, or "code::name" where two courses have that code (`code_of` gives the code).
    course: str
    #: The name on its own record, which is often the Arabic one.
    name: str
    label: str
    #: "M", "F", or "" for a section both sides may take.
    side: str
    programmes: tuple[str, ...]
    #: How many students of this college are registered in it.
    students: int
    #: Its classes in the order of the week, as far as their times can be read.
    meetings: tuple[Meeting, ...]
    row: TermSection = field(repr=False, compare=False)
    #: Whether that is every class on its record.
    complete: bool = True

    @cached_property
    def busy(self) -> int:
        """The five-minute steps of the week it takes, as the bits of one number."""
        bits = 0
        for m in self.meetings:
            first = m.day * _DAY_BITS + m.start // _STEP
            last = m.day * _DAY_BITS + -(-m.end // _STEP)
            bits |= (1 << last) - (1 << first)
        return bits

    @property
    def readable(self) -> bool:
        """Whether its whole week is known. Half a week would be compared as if the other half
        were free; the half that is known still takes its time."""
        return self.complete and bool(self.meetings)

    @property
    def times(self) -> list[dict[str, Any]]:
        return [m.row for m in self.meetings]

    def meets_with(self, others: Iterable[Section]) -> bool:
        """Whether a class of it is held at the same time as one of theirs."""
        return any(self.busy & other.busy for other in others)


def _meetings_of(row: TermSection) -> tuple[tuple[Meeting, ...], bool]:
    """The classes whose times can be read, and whether those are all there are."""
    found: set[Meeting] = set()
    complete = True
    for m in row.meetings.all():
        day = _DAY_INDEX.get(str(m.day or "").strip().upper()[:3])
        start, end = _minutes(m.start_time), _minutes(m.end_time)
        if day is None or start is None or end is None or end <= start:
            complete = False
            continue
        found.add(Meeting(day, start, end, str(m.building or "").strip() == ONLINE_BUILDING))
    return tuple(sorted(found)), complete


@dataclass(frozen=True)
class Person:
    """A registered student and their real week."""

    id: int
    name: str
    programme: str
    #: "M" or "F", or "" when the record does not say.
    side: str
    status: str
    #: Course to the section it is held in, or to two of them for a lecture with its lab.
    week: Mapping[str, tuple[Section, ...]]
    #: Registered courses whose times are not all on file: nothing can be promised about them.
    untimed: tuple[str, ...] = ()
    #: Sections of the other side they are registered in. One of the two records is wrong, so
    #: these are not in their week.
    misplaced: tuple[Section, ...] = ()

    @property
    def sections(self) -> tuple[Section, ...]:
        return tuple(section for held in self.week.values() for section in held)

    @property
    def by_hand(self) -> bool:
        """Whether what is on file is not enough to trust what is said of their week."""
        return bool(self.untimed or self.misplaced)


def registered_rows(academic_year: str, term: str) -> QuerySet[StudentTermSection]:
    """What the registrar recorded for the term, and nothing else."""
    return StudentTermSection.objects.filter(
        snapshot_class_filter(SnapshotClass.REGISTRAR),
        academic_year=str(academic_year),
        term=str(term),
        term_section__scenario__isnull=True,
    )


def registered_term() -> tuple[str, str] | None:
    """The term whose registrations can still change: the one being planned once the registrar
    has recorded it, else the one that is running. None when neither has a registration."""
    from core.services.academic_settings import load_defaults

    d = load_defaults()
    for year, term in ((d["academic_year"], d["term"]), (d["currentYear"], d["currentTerm"])):
        if registered_rows(str(year), str(term)).exists():
            return str(year), str(term)
    return None


class Register:
    """The running sections of a term with the students in them, read as they are needed.

    One request makes one of these and asks everything of it, so a page cannot show two numbers
    for one section.
    """

    def __init__(self, academic_year: str, term: str) -> None:
        self.academic_year, self.term = str(academic_year), str(term)
        self._by_course: dict[str, tuple[Section, ...]] = {}
        self._by_id: dict[int, Section] = {}
        self._names: dict[str, tuple[str, str]] = {}
        self._tied: dict[str, bool] = {}
        self._open: dict[tuple[int, str, str], bool] = {}

    # -- sections ---------------------------------------------------------------

    @cached_property
    def students_in(self) -> dict[int, int]:
        """Section to the number of students registered in it."""
        return self._count(registered_rows(self.academic_year, self.term))

    def students_of(self, students: QuerySet[Student]) -> dict[int, int]:
        """Section to how many of these students are registered in it."""
        rows = registered_rows(self.academic_year, self.term)
        return self._count(rows.filter(student_id__in=students.values("student_id")))

    @staticmethod
    def _count(rows: QuerySet[StudentTermSection]) -> dict[int, int]:
        counted = (
            rows.order_by().values("term_section_id").annotate(n=Count("student_id", distinct=True))
        )
        return {int(row["term_section_id"]): int(row["n"]) for row in counted}

    @cached_property
    def _course_of(self) -> dict[int, str]:
        """Every running section to its course.

        Two courses with one code are told apart by the name on the registrar's record, however
        it is spelled. The programmes a section is open to cannot do it: some are left over from
        students who sit there no longer.
        """
        named: dict[str, dict[str, list[int]]] = defaultdict(lambda: defaultdict(list))
        running = self.students_in
        for row in TermSection.objects.filter(scenario__isnull=True).only(
            "id", "course_key", "course_code", "course_number", "course_name"
        ):
            if row.pk in running and (key := section_course_key(row)):
                named[key][_folded(row.course_name)].append(row.pk)
        found: dict[int, str] = {}
        for key, names in named.items():
            # No name tells nothing apart, and an English one cannot be held against an Arabic one.
            several = any(
                sum(1 for name in names if name and name.isascii() is english) > 1
                for english in (True, False)
            )
            for name, ids in names.items():
                found.update(dict.fromkeys(ids, f"{key}::{name}" if several else key))
        return found

    @cached_property
    def _ids_of(self) -> dict[str, list[int]]:
        """Course to its running sections."""
        found: dict[str, list[int]] = defaultdict(list)
        for section, course in self._course_of.items():
            found[course].append(section)
        return dict(found)

    @property
    def courses(self) -> tuple[str, ...]:
        return tuple(sorted(self._ids_of))

    def load(self, courses: Iterable[str]) -> None:
        """Read the sections of these courses, all in one go."""
        wanted = {normalize_code(course) for course in courses} - set(self._by_course)
        if not wanted:
            return
        found: dict[str, list[Section]] = defaultdict(list)
        ids = [pk for course in wanted for pk in self._ids_of.get(course, ())]
        for row in TermSection.objects.filter(pk__in=ids).prefetch_related(
            "meetings", "program_links"
        ):
            side = section_gender(row.section)
            if side == OTHER_BRANCH_SECTION_COHORT:
                continue
            meetings, complete = _meetings_of(row)
            section = Section(
                id=int(row.pk),
                course=self._course_of[int(row.pk)],
                name=" ".join(str(row.course_name or "").split()),
                label=str(row.section or "").strip(),
                side=side,
                programmes=tuple(sorted({link.program for link in row.program_links.all()})),
                students=self.students_in[int(row.pk)],
                meetings=meetings,
                row=row,
                complete=complete,
            )
            found[section.course].append(section)
            self._by_id[section.id] = section
        plans, elsewhere = _names_on_file({code_of(course) for course in wanted})
        seated = self._programmes_in(ids)
        for course in wanted:
            own = sorted(found.get(course, ()), key=lambda s: (s.side, label_order(s.label), s.id))
            self._by_course[course] = tuple(own)
            registrar = Counter(section.name for section in own if section.name)
            # Its plans are those of the students in it, and count by their number.
            students: Counter[str] = Counter()
            for section in own:
                students.update(seated[section.id])
            in_plans: Counter[str] = Counter()
            for programme, name in plans[code_of(course)]:
                if students[programme]:
                    in_plans[name] += students[programme]
            self._names[course] = _commonest(in_plans), _commonest(registrar)
            on_file = list(in_plans) or [
                *(name for _programme, name in plans[code_of(course)]),
                *elsewhere[code_of(course)],
            ]
            self._tied[course] = stays_with_its_supervisor(registrar) or (
                bool(on_file) and all(stays_with_its_supervisor([name]) for name in on_file)
            )

    def _programmes_in(self, sections: Collection[int]) -> dict[int, Counter[str]]:
        """Section to the programmes of the students in it, each with their number."""
        own = Student.objects.filter(student_id=OuterRef("student_id")).values("program")[:1]
        rows = (
            registered_rows(self.academic_year, self.term)
            .filter(term_section_id__in=sections)
            .order_by()
            .annotate(programme=Subquery(own))
            .values_list("term_section_id", "programme")
            .annotate(n=Count("student_id", distinct=True))
        )
        found: dict[int, Counter[str]] = defaultdict(Counter)
        for section, programme, n in rows:
            found[int(section)][str(programme or "").strip().upper()] += n
        return found

    def sections_of(self, course: str, side: str = "") -> tuple[Section, ...]:
        """The running sections of a course: all of them, or one side's and the shared ones."""
        course = normalize_code(course)
        self.load([course])
        return tuple(
            section
            for section in self._by_course[course]
            if not side or not section.side or section.side == side
        )

    def section(self, section_id: int) -> Section | None:
        """A running section by its id."""
        if section_id in self._course_of:
            self.load([self._course_of[section_id]])
        return self._by_id.get(section_id)

    def names_of(self, course: str) -> tuple[str, str]:
        """What the plans of the students in it call a course, and what the registrar does. The
        second is often Arabic. "" where nobody says."""
        course = normalize_code(course)
        self.load([course])
        return self._names[course]

    def is_tied(self, course: str) -> bool:
        """Whether the course is a project or training.

        The registrar's name says so, or every name that the plans of the students in it have for
        it. One plan is not enough: CYB386 is an internship in CYP and an ordinary class in CYP2.
        """
        course = normalize_code(course)
        self.load([course])
        return self._tied[course]

    def open_sections(self, course: str, person: Person) -> tuple[Section, ...]:
        """The sections of a course this student may take, whatever their week looks like: on
        their side and for their programme. Some may have no times to compare (`readable`)."""
        found = []
        for section in self.sections_of(course):
            key = (section.id, person.side, person.programme)
            if key not in self._open:
                self._open[key] = section_is_open_to(
                    section.row, cohort=person.side, program=person.programme
                )
            if self._open[key]:
                found.append(section)
        return tuple(found)

    # -- students ---------------------------------------------------------------

    def is_held_twice(self, course: str, side: str) -> bool:
        """Whether somebody sits in two sections of the course, as in a lecture and its lab."""
        ids = [section.id for section in self.sections_of(course, side)]
        held = registered_rows(self.academic_year, self.term).filter(term_section_id__in=ids)
        by_student = held.order_by().values("student_id")
        return (
            by_student.annotate(n=Count("term_section_id", distinct=True)).filter(n__gt=1).exists()
        )

    def student_ids(self, section: Section) -> list[int]:
        rows = registered_rows(self.academic_year, self.term).filter(term_section_id=section.id)
        return sorted(set(rows.values_list("student_id", flat=True)))

    def people(self, student_ids: Collection[int]) -> dict[int, Person]:
        """These students with their registered weeks, in a few reads however many there are.
        A number no student has is not in the result."""
        profiles = {
            int(row["student_id"]): row
            for row in Student.objects.filter(
                student_id__in=sorted({int(student) for student in student_ids})
            ).values("student_id", "name", "program", "section", "status")
        }
        links = [
            (int(student), int(section_id))
            for student, section_id in registered_rows(self.academic_year, self.term)
            .filter(student_id__in=list(profiles))
            .values_list("student_id", "term_section_id")
        ]
        self.load({self._course_of[pk] for _student, pk in links if pk in self._course_of})
        weeks: dict[int, dict[str, list[Section]]] = {student: {} for student in profiles}
        misplaced: dict[int, dict[int, Section]] = defaultdict(dict)
        for student, section_id in links:
            section = self._by_id.get(section_id)
            if section is None:
                continue
            side = cohort_of_student_section(profiles[student]["section"])
            # As `get_student_term_baseline` reads a week: never the other side's section.
            if section.side and side and section.side != side:
                misplaced[student][section.id] = section
                continue
            held = weeks[student].setdefault(section.course, [])
            if section not in held:
                held.append(section)
        programmes = {
            student: str(row["program"] or "").strip() for student, row in profiles.items()
        }
        without = self._without_a_section(weeks, programmes)
        people: dict[int, Person] = {}
        for student, row in profiles.items():
            week = {
                course: tuple(sorted(held, key=lambda s: label_order(s.label)))
                for course, held in sorted(weeks[student].items())
            }
            unreadable = [
                course for course, held in week.items() if not all(s.readable for s in held)
            ]
            people[student] = Person(
                id=student,
                name=" ".join(str(row["name"] or "").split()),
                programme=programmes[student].upper(),
                side=cohort_of_student_section(row["section"]),
                status=str(row["status"] or "").strip(),
                week=week,
                untimed=tuple(sorted({*unreadable, *without.get(student, ())})),
                misplaced=tuple(misplaced[student].values()),
            )
        return people

    def _without_a_section(
        self, held: Mapping[int, Collection[str]], programmes: Mapping[int, str]
    ) -> dict[int, list[str]]:
        """Courses the academic record says are being studied and no section is on file for.

        As the student planner reads them (`student_plan.held_rows`), but never an elective row of
        the plan: that is how the plan names a course which is there under its own code. Of a
        later term the record says nothing yet.
        """
        if not held or current_courses_will_be_done(self.academic_year, self.term):
            return {}
        slots: dict[str, set[str]] = defaultdict(set)
        for programme, code, kind in ProgrammeRequirement.objects.filter(
            program__in=set(programmes.values())
        ).values_list("program", "course_code", "type"):
            if is_elective_slot(kind):
                slots[str(programme).strip()].add(normalize_code(code))
        found: dict[int, list[str]] = defaultdict(list)
        # The record knows a course by its code alone.
        codes = {student: {code_of(course) for course in week} for student, week in held.items()}
        for student, raw in StudentCourse.objects.filter(
            student_id__in=list(held), status__iexact="studying"
        ).values_list("student_id", "course__course_code"):
            code = normalize_code(raw)
            if code and code not in codes[student] and code not in slots[programmes[student]]:
                found[int(student)].append(code)
        return dict(found)


def _commonest(names: Counter[str]) -> str:
    return min(names, key=lambda name: (-names[name], len(name), name), default="")


def _names_on_file(
    codes: Collection[str],
) -> tuple[dict[str, list[tuple[str, str]]], dict[str, list[str]]]:
    """By code, what each plan calls a course, with its programme; and what the elective
    catalogue and the course table call it."""
    plans: dict[str, list[tuple[str, str]]] = {code: [] for code in codes}
    elsewhere: dict[str, list[str]] = {code: [] for code in codes}
    for code, programme, raw in ProgrammeRequirement.objects.filter(
        course_code__in=sorted(codes)
    ).values_list("course_code", "program", "course_name"):
        if name := " ".join(str(raw or "").split()):
            plans[code].append((str(programme or "").strip().upper(), name))
    for model, name_field in ((ElectiveCourse, "course_name"), (Course, "description")):
        rows = model.objects.filter(course_code__in=sorted(codes)).order_by()
        for code, raw in rows.values_list("course_code", name_field).distinct():
            if name := " ".join(str(raw or "").split()):
                elsewhere[code].append(name)
    return plans, elsewhere
