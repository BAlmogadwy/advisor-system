"""What a student's planning draft means, read against what they hold today.

A draft stores only what the student CHANGED: courses to add, registered courses that may
take another section, registered courses they ask to drop, and the sections they fixed. What
they hold is never copied into it. It is read here, every time, so a registration that moves
after the draft was made moves the plan with it instead of leaving a stale copy behind.

One reading for every user of a draft. The solver call, the page and whatever is later sent to
an advisor all have to agree on which courses stay, which may move and which cannot be added
yet; three spellings of that would disagree about the same student in the same minute.

Nothing here writes.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from core.services.student_helpers import (
    get_program_prerequisites,
    get_student_passed_and_studying,
    is_elective_slot,
    normalize_code,
)

#: How the timetable names the building of an online class. The one piece of evidence that a
#: class is not on campus: it is never inferred from the hour (evening classes are held on
#: campus too) and never from the room's name.
ONLINE_BUILDING = "أونلاين"

#: Why a course the student asked for was not handed to the solver.
PREREQUISITES = "PREREQUISITES"
ALREADY_PASSED = "ALREADY_PASSED"
#: It left the student's plan, or the department withdrew the elective, after it was asked for.
NOT_OFFERED = "NOT_OFFERED"

#: The source `append_unmapped_studying_courses` gives a registered course with no section on file.
_UNMAPPED = "fallback_studying"


@dataclass(frozen=True)
class HeldCourse:
    """One course the student already has this term."""

    code: str
    name: str
    credits: int
    #: The label as it is on file, "" when the course is registered but its section is not known.
    section: str
    section_ids: tuple[int, ...]
    #: False for a forecast. A forecast must never be called a registration.
    registered: bool


@dataclass(frozen=True)
class Refusal:
    """A course the student asked for that no timetable may include yet."""

    code: str
    reason_code: str
    #: What is still to be passed: course codes, and an hour gate in its plan form ("90(HOURS)").
    missing: tuple[str, ...] = ()


@dataclass(frozen=True)
class StudentPlan:
    """The draft, resolved."""

    student_id: int
    program: str
    #: The student's side, whose electives are offered to them: "M", "F", or "" when none is known.
    side: str
    #: Every held row, one per meeting, exactly as the solver and the page both see it.
    rows: tuple[dict[str, Any], ...]
    held: Mapping[str, HeldCourse]
    kept: tuple[str, ...]
    #: Held courses that may take another section. Each stays in every timetable.
    movable: tuple[str, ...]
    dropped: tuple[str, ...]
    added: tuple[str, ...]
    refused: tuple[Refusal, ...]
    #: Only pins that still decide something: on an added course, or on a held one that moves.
    pins: Mapping[str, int]
    limit: int
    held_hours: int = field(default=0)
    #: Courses about which a stored choice can no longer be kept: the course itself is not
    #: offered any more, or the section it was fixed to is gone. What is here is not in ``pins``.
    gone: tuple[str, ...] = ()

    @property
    def cap(self) -> int:
        """The most hours a timetable may carry for THIS student.

        Never below what they already hold: 158 students hold more than the limit, and a cap of 19
        over a registered 21 would refuse even an exchange of one course for another of the same
        size. Adding on top of a full load still finds no hours left.
        """
        return max(self.limit, self.held_hours)

    @property
    def held_kind(self) -> str:
        """What the held courses are, taken together: REGISTERED, EXPECTED_PLAN or EMPTY.

        A course the academic record says is being studied can stand beside a forecast. The whole
        is then a forecast: calling it registered would claim the forecast courses are.
        """
        if not self.held:
            return "EMPTY"
        registered = all(course.registered for course in self.held.values())
        return "REGISTERED" if registered else "EXPECTED_PLAN"

    @property
    def kept_rows(self) -> list[dict[str, Any]]:
        kept = set(self.kept)
        return [dict(row) for row in self.rows if _row_code(row) in kept]

    @property
    def movable_section_ids(self) -> tuple[int, ...]:
        """Where the student has a seat in those courses. A forecast is no seat."""
        own = (self.held[code] for code in self.movable)
        return tuple(sid for course in own if course.registered for sid in course.section_ids)

    def settled_sections(self, code: str) -> set[int]:
        """The sections of a course for which it does not matter that they are full: the one the
        student chose, and those they are registered in. A forecast is no seat."""
        held = self.held.get(code)
        own = set(held.section_ids) if held and held.registered else set()
        return own | {self.pins[code]} if code in self.pins else own

    def full_sections(self, sections: Mapping[str, Sequence[Mapping[str, Any]]]) -> tuple[int, ...]:
        """Of the sections open to the student, by course, those that no timetable takes them
        into because they are full (`open_sections.OpenSections.of`).

        A course that is only expected and may take any section is in every timetable: where all
        of its sections are full, all of them stay.
        """
        found: set[int] = set()
        for code, offered in sections.items():
            settled = self.settled_sections(code)
            full = {section["id"] for section in offered if section["full"]} - settled
            if settled or code not in self.movable or len(full) < len(offered):
                found |= full
        return tuple(sorted(found))


def _row_code(row: Mapping[str, Any]) -> str:
    return normalize_code(row.get("course_key") or row.get("course_code") or "")


def codes_of(raw: Any) -> list[str]:
    """Distinct course codes of a stored or posted list, in the order given.

    Anything that is not a list of codes is no codes. A draft row written before these columns
    existed holds NULL in them, and that means the student changed nothing.
    """
    if not isinstance(raw, list | tuple):
        return []
    return [code for code in dict.fromkeys(normalize_code(str(item)) for item in raw) if code]


def current_courses_will_be_done(
    academic_year: str, term: str, running: tuple[str, str] | None = None
) -> bool:
    """Whether the courses being studied now will be over when the planned term starts.

    Planning the term that is running, they will not: a course cannot rest on one taken beside
    it, so only passed courses count. Planning a LATER term, the running courses are the ones
    before it, and refusing everything that rests on them would refuse the ordinary next step of
    every student's plan. ``running`` is `real_sections.running`, when the caller has asked it.
    """
    from core.services import real_sections

    if not (str(academic_year).isdigit() and str(term).isdigit()):
        return False
    year, number = running or real_sections.running()
    return (int(academic_year), int(term)) > (int(year), int(number))


#: Between the sections of ONE course: a lecture and its lab are "M1 + ML1".
_WITH_ITS_LAB = " + "


def joined_labels(labels: Iterable[object]) -> str:
    """The sections of one course as one label."""
    return _WITH_ITS_LAB.join(
        dict.fromkeys(label for raw in labels if (label := str(raw or "").strip()))
    )


def split_labels(joined: object) -> tuple[str, ...]:
    """The labels `joined_labels` put together."""
    return tuple(part for part in str(joined or "").split(_WITH_ITS_LAB) if part)


def held_rows(
    student_id: int,
    academic_year: str,
    term: str,
    *,
    registered_only: bool = False,
    running: tuple[str, str] | None = None,
) -> list[dict[str, Any]]:
    """The student's timetable for the term, with the registered courses no section is on file for.

    Registrar evidence wins; a forecast stands in only when the term has none. A course the
    academic record says is being studied but that no section maps is appended without times, so
    the hours are honest: leaving it out offered room the student does not have.

    With ``registered_only`` a forecast never stands in: only what is registered is returned.
    ``running`` is `real_sections.running`, when the caller has asked it: what is being studied
    now is in no other term than that one.
    """
    from core.models import ProgrammeRequirement, Student
    from core.services import real_sections
    from core.services.student_sections import (
        append_unmapped_studying_courses,
        get_student_term_baseline,
    )
    from core.services.timetable_snapshots import Snapshot

    rows = [
        dict(row)
        for row in get_student_term_baseline(
            student_id,
            academic_year,
            term,
            snapshot=Snapshot.REGISTERED if registered_only else Snapshot.EFFECTIVE,
        )
    ]
    running = running or real_sections.running()
    if current_courses_will_be_done(academic_year, term, running):
        # What is being studied now belongs to the term before the planned one.
        return rows

    program = str(
        Student.objects.filter(student_id=student_id).values_list("program", flat=True).first()
        or ""
    ).strip()
    slots: set[str] = set()
    credits: dict[str, int] = {}
    for raw_code, kind, hours in ProgrammeRequirement.objects.filter(
        program__iexact=program
    ).values_list("course_code", "type", "credit_hours"):
        if code := normalize_code(raw_code):
            credits[code] = hours or 0
            if is_elective_slot(kind):
                slots.add(code)
    known = [
        dict(row)
        for row in append_unmapped_studying_courses(
            student_id,
            rows,
            academic_year=academic_year,
            term=term,
            student_program=program,
            credit_map=credits,
            running=running,
        )
    ]
    return [
        row
        for row in known
        # An elective slot whose course is on the timetable carries no hours of its own: it is how
        # the plan names that course, not a second registration.
        if not (
            row.get("source") == _UNMAPPED and not row.get("credits") and _row_code(row) in slots
        )
    ]


def held_courses(program: str, rows: Iterable[Mapping[str, Any]]) -> dict[str, HeldCourse]:
    """The courses those rows are about, in timetable order."""
    from core.services.student_planner import kept_course_credits
    from core.services.timetable_snapshots import SnapshotClass, classify_source

    grouped: dict[str, list[Mapping[str, Any]]] = {}
    for row in rows:
        code = _row_code(row)
        if code:
            grouped.setdefault(code, []).append(row)
    hours = kept_course_credits(program, grouped)

    held: dict[str, HeldCourse] = {}
    for code, own in grouped.items():
        ids = dict.fromkeys(
            int(row["term_section_id"]) for row in own if row.get("term_section_id") is not None
        )
        held[code] = HeldCourse(
            code=code,
            name=str(own[0].get("course_name") or ""),
            credits=int(hours[code]),
            section=joined_labels(row.get("section") for row in own),
            section_ids=tuple(ids),
            registered=classify_source(own[0].get("source")) is SnapshotClass.REGISTRAR,
        )
    return held


def held_section_ids(student_id: int, academic_year: str, term: str) -> dict[str, set[int]]:
    """Which courses the student holds, and the sections they hold them in."""
    found: dict[str, set[int]] = {}
    for row in held_rows(student_id, academic_year, term):
        code = _row_code(row)
        if not code:
            continue
        ids = found.setdefault(code, set())
        if row.get("term_section_id") is not None:
            ids.add(int(row["term_section_id"]))
    return found


@dataclass(frozen=True)
class PrerequisiteFacts:
    """What some courses need and what a student has done: read once, judged as often as asked."""

    required: Mapping[str, list[str]]
    passed: set[str]
    studying: set[str]
    earned: int
    registered: int

    def missing(self, codes: Collection[str], *, passed_only: bool) -> dict[str, list[str]]:
        """What the student still has to pass before each course. An empty list is nothing.

        With ``passed_only`` a course being taken now does not count: what is missing then and
        not otherwise is what the present term still has to bring.
        """
        from core.services.eligibility import evaluate_prerequisites

        return {
            code: sorted(
                evaluate_prerequisites(
                    self.required.get(code, []),
                    self.passed,
                    self.studying,
                    strict_passed_only=passed_only,
                    earned_credits=self.earned,
                    registered_credits=self.registered,
                ).missing
            )
            for code in {normalize_code(code) for code in codes} - {""}
        }


def prerequisite_facts(student_id: int, program: str, codes: Collection[str]) -> PrerequisiteFacts:
    """What `missing_prerequisites` judges for these courses, in one go.

    An approved elective is in no programme plan, so its prerequisites come from the elective
    catalogue; reading the plan alone reported every one of them as free to take. Nothing is
    read when no course is asked about.
    """
    from core.models import Student
    from core.services.elective_validation import catalogue_electives, prerequisites_of

    wanted = {normalize_code(code) for code in codes} - {""}
    if not wanted:
        return PrerequisiteFacts({}, set(), set(), 0, 0)
    required = get_program_prerequisites(program) if program else {}
    for code, elective in catalogue_electives(program, wanted).items():
        required.setdefault(code, prerequisites_of(elective))

    passed, studying = get_student_passed_and_studying(student_id)
    earned, registered = Student.objects.filter(student_id=student_id).values_list(
        "total_earned_credits", "current_registered_credits"
    ).first() or (0, 0)
    return PrerequisiteFacts(
        required=required,
        passed={normalize_code(code) for code in passed},
        studying={normalize_code(code) for code in studying},
        earned=int(earned or 0),
        registered=int(registered or 0),
    )


def missing_prerequisites(
    student_id: int,
    program: str,
    codes: Collection[str],
    *,
    academic_year: str,
    term: str,
) -> dict[str, list[str]]:
    """What the student still has to pass before each course. An empty list is nothing.

    THE rule of the student planner, read by the list that offers a course and by the build that
    places it. Planning a later term, a course being taken now counts as passed by then.
    """
    facts = prerequisite_facts(student_id, program, codes)
    return facts.missing(codes, passed_only=not current_courses_will_be_done(academic_year, term))


def refusals(
    student_id: int, program: str, codes: Collection[str], *, academic_year: str, term: str
) -> tuple[Refusal, ...]:
    """Why the student cannot add those courses to a plan for that term, in the order of the
    codes. One that is not here can be added. Not to be asked about a course they hold."""
    from core.services.student_planner import permitted_course_codes
    from core.services.student_sections import student_gender

    if not codes:
        return ()
    offered = permitted_course_codes(
        program, side=student_gender(student_id), academic_year=academic_year, term=term
    )
    passed = {normalize_code(code) for code in get_student_passed_and_studying(student_id)[0]}
    gaps = missing_prerequisites(student_id, program, codes, academic_year=academic_year, term=term)
    found: list[Refusal] = []
    for code in codes:
        if code in passed:
            found.append(Refusal(code, ALREADY_PASSED))
        elif code not in offered:
            found.append(Refusal(code, NOT_OFFERED))
        elif gaps[code]:
            found.append(Refusal(code, PREREQUISITES, tuple(gaps[code])))
    return tuple(found)


def _open_pins(
    student_id: int, pins: Mapping[str, int], academic_year: str, term: str
) -> dict[str, int]:
    """The pins whose section is still there, still that course's and open to the student.

    The sections are read again from the university while a plan is being made, so one that was
    fixed last week may not exist today.
    """
    from core.services import real_sections
    from core.services.student_sections import section_is_available_to_student

    if not pins:
        return {}
    sections = {
        int(section.id): section
        for section in real_sections.of_term(academic_year, term).filter(id__in=set(pins.values()))
    }
    return {
        code: section_id
        for code, section_id in pins.items()
        if (section := sections.get(section_id)) is not None
        and normalize_code(
            section.course_key or f"{section.course_code or ''}{section.course_number or ''}"
        )
        == code
        and section_is_available_to_student(section, student_id=student_id)
    }


def read_plan(draft: Any, *, rows: list[dict[str, Any]] | None = None) -> StudentPlan:
    """Resolve one draft against the student's record as it is now.

    ``rows`` is the held timetable when the caller has already read it, so the solver runs on
    exactly the rows that were fingerprinted and not on a second read a scrape could have changed.
    """
    from core.models import Student
    from core.services.planner_drafts import credit_ceiling
    from core.services.student_sections import cohort_of_student_section

    year, term = str(draft.academic_year), str(draft.term)
    student_id = int(draft.student_id)
    if rows is None:
        rows = held_rows(student_id, year, term)
    student = Student.objects.filter(student_id=student_id).values_list("program", "section")
    of_program, of_section = student.first() or ("", "")
    program = str(of_program or "").strip()
    held = held_courses(program, rows)

    stored_pins = {
        normalize_code(code): int(section_id)
        for code, section_id in dict(draft.fixed_sections or {}).items()
    }
    pins = _open_pins(student_id, stored_pins, year, term)
    dropped = tuple(code for code in codes_of(draft.dropped_courses) if code in held)
    may_move = set(codes_of(draft.open_courses))
    if not draft.keep_current_sections:
        # A draft made to rebuild the whole week: every registered course may take any section.
        # Not one with no section on file, unless the student asks: it may have none to take, and
        # a build that has to place it would find no timetable at all.
        may_move |= {code for code, course in held.items() if course.section_ids}
    movable = tuple(
        code
        for code in held
        if code not in dropped
        # A pin on the section the student is already in asks for nothing.
        and (code in may_move or (code in pins and pins[code] not in held[code].section_ids))
    )
    kept = tuple(code for code in held if code not in dropped and code not in movable)

    asked = [code for code in codes_of(draft.course_codes) if code not in held]
    refused = refusals(student_id, program, asked, academic_year=year, term=term)
    refused_codes = {item.code for item in refused}
    added = tuple(code for code in asked if code not in refused_codes)

    return StudentPlan(
        student_id=student_id,
        program=program,
        side=cohort_of_student_section(of_section),
        rows=tuple(rows),
        held=held,
        kept=kept,
        movable=movable,
        dropped=dropped,
        added=added,
        refused=refused,
        pins={code: pins[code] for code in (*added, *movable) if code in pins},
        limit=credit_ceiling(int(term)) if term.isdigit() else 0,
        held_hours=sum(course.credits for course in held.values()),
        gone=(
            *(item.code for item in refused if item.reason_code == NOT_OFFERED),
            *(code for code in stored_pins if code not in pins and (code in held or code in added)),
        ),
    )


def is_online(building: object) -> bool:
    """Whether a class with this building is held online."""
    return str(building or "").strip() == ONLINE_BUILDING


def online_meetings(section_ids: Collection[int]) -> set[tuple[int, str, str]]:
    """The classes held online: (section, day, start time) for each."""
    from core.models import TermSectionMeeting

    return {
        (int(section_id), str(day or "").strip().upper()[:3], str(start or ""))
        for section_id, day, start, building in TermSectionMeeting.objects.filter(
            term_section_id__in=set(section_ids)
        ).values_list("term_section_id", "day", "start_time", "building")
        if is_online(building)
    }


__all__ = [
    "ALREADY_PASSED",
    "HeldCourse",
    "NOT_OFFERED",
    "PREREQUISITES",
    "PrerequisiteFacts",
    "Refusal",
    "StudentPlan",
    "codes_of",
    "current_courses_will_be_done",
    "held_courses",
    "held_rows",
    "held_section_ids",
    "is_online",
    "joined_labels",
    "missing_prerequisites",
    "online_meetings",
    "prerequisite_facts",
    "read_plan",
    "refusals",
    "split_labels",
]
