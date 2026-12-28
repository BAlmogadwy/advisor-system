"""A student says that they need a course and find no seat in it.

WHAT IT IS. One press on the page of the course, for whoever could plan it now if there were a seat:
no section of it is open to them, all of those are full, or nobody here can say whether one has a
seat. It registers nothing, holds no seat and gets no answer of its own. The department that
teaches the course reads how many need it, and no name (`timetable_request_demand`).

WITHOUT A PRESS. Who asked for the course and was told that the section is full needs it still: the
answer ends the request and not the need. The last answer about a course decides, and what follows
from it can be taken back like a word of the student's own. Somebody who had said it before needs
the course since then: asking for it does not cost them their place.

ONLY A COURSE CAN BE NEEDED. Any of several courses fills a university or a free elective of the
plan (GSE1 is met by GS303): that GSE1 has no section, or only full ones, says nothing of a seat.
Without this rule such rows stood first in what the departments read, and nobody was without one.

HOW IT STANDS is worked out by `standing` whenever it is read, for one student and for all: what
was passed, is being taken or is registered for the term is not needed any more, and what an open
request asks for is counted there.

NO CODE THAT MAKES A TIMETABLE READS THIS, as with the requests.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from django.db import transaction
from django.db.models import QuerySet
from django.utils import timezone

from core.models import (
    Course,
    CourseNeed,
    Student,
    StudentCourse,
    TimetableRequest,
    TimetableRequestChange,
)
from core.services import real_sections
from core.services import timetable_request as requests
from core.services.course_sections import Look, look_at
from core.services.elective_row_filling import choice_rows
from core.services.open_sections import (
    ALL_FULL,
    NO_SECTION,
    NOT_PUBLISHED,
    SEAT,
    OpenSections,
)
from core.services.real_sections import Term
from core.services.student_helpers import normalize_code
from core.services.student_sections import snapshot_class_filter
from core.services.timetable_feedback_workflow import WorkflowRefused
from core.services.timetable_snapshots import SnapshotClass

Change = TimetableRequestChange

#: So many courses a student can say that they need, at one time.
MOST_AT_ONCE = 8


class NeedRefused(WorkflowRefused):
    """The word of a student that they need a course was not taken, and why."""


@dataclass(frozen=True)
class Need:
    """One course that a student needs and has no seat in."""

    code: str
    name: str
    name_ar: str
    #: When the student said it or was told that the section is full, whichever came first.
    since: datetime
    #: The request with that answer, '' where the student said it.
    reference: str = ""
    #: What they met when they said it (`open_sections`), '' for an answer.
    wall: str = ""


@dataclass(frozen=True)
class _Told:
    """One answer to a student about a course."""

    at: datetime
    done: bool
    #: They asked for the course, and the section is full.
    full: bool
    reference: str
    name: str
    name_ar: str


# ---------------------------------------------------------------------------
# What stands
# ---------------------------------------------------------------------------


def standing(term: Term, student_id: int | None = None) -> dict[int, dict[str, Need]]:
    """The courses that each student, or one, needs in that term and has no seat in, by code, the
    one needed longest first. In a fixed number of questions."""
    said = CourseNeed.objects.filter(academic_year=term.year, term=term.term)
    if student_id is not None:
        said = said.filter(student_id=student_id)
    words = {(one.student_id, one.course_code): one for one in said}
    answers = _answers(term, student_id)
    needed = {
        key: need
        for key in {*words, *answers}
        if (need := _left_of(key[1], words.get(key), answers.get(key, ()))) is not None
    }
    if not needed:
        return {}
    settled = _settled(term, {student for student, _ in needed}, {code for _, code in needed})
    no_course = choice_rows()
    found: dict[int, dict[str, Need]] = defaultdict(dict)
    for (student, code), need in sorted(needed.items(), key=lambda one: (one[1].since, one[0])):
        if code not in no_course and (student, code) not in settled:
            found[student][code] = need
    return dict(found)


def _answers(term: Term, student_id: int | None) -> dict[tuple[int, str], list[_Told]]:
    """What each student was told about each course they had asked something for, in its order."""
    told = TimetableRequestChange.objects.filter(
        case__academic_year=term.year, case__term=term.term
    ).exclude(told_answer="")
    if student_id is not None:
        told = told.filter(case__student_id=student_id)
    found: dict[tuple[int, str], list[_Told]] = defaultdict(list)
    for change in told.select_related("case").order_by("case__finished_at", "case__created_at"):
        found[change.case.student_id, change.course_code].append(
            _Told(
                at=change.case.finished_at or change.case.created_at,
                done=change.told_answer == Change.Answer.DONE,
                full=change.kind == Change.Kind.ADD and change.told_reason == Change.Reason.FULL,
                reference=change.case.reference,
                name=change.course_name,
                name_ar=change.course_name_ar,
            )
        )
    return dict(found)


def _left_of(code: str, word: CourseNeed | None, answers: Sequence[_Told]) -> Need | None:
    """What a student needs still of one course, by their own word and what they were told after
    it. A seat ends the need. A refusal for another reason leaves their word as it is."""
    own = None
    spoken = None if word is None else word.withdrawn_at or word.said_at
    if word is not None and spoken is not None and word.withdrawn_at is None:
        own = Need(code, word.course_name, word.course_name_ar, spoken, wall=word.wall)
    need = own
    for told in answers:
        if spoken is not None and told.at <= spoken:
            continue
        if told.full:
            since = need.since if need else told.at
            need = Need(code, told.name, told.name_ar, since, reference=told.reference)
        elif told.done:
            need = own = None
        else:
            need = own
    return need


def _settled(term: Term, students: Collection[int], codes: Collection[str]) -> set[tuple[int, str]]:
    """Which of those courses those students passed, are taking or are registered in for the
    term, and which an open request of theirs asks for."""
    courses = {
        pk: code
        for pk, raw in Course.objects.values_list("pk", "course_code")
        if (code := normalize_code(raw)) in codes
    }
    done = StudentCourse.objects.filter(
        student_id__in=students,
        course_id__in=courses,
        status__in=(StudentCourse.Status.PASSED, StudentCourse.Status.STUDYING),
    )
    seats = real_sections.links_of_term(*term).filter(
        snapshot_class_filter(SnapshotClass.REGISTRAR),
        student_id__in=students,
        term_section__course_key__in=codes,
    )
    asked = _asked_for(term, students).filter(course_code__in=codes)
    return {
        *(
            (student, courses[course])
            for student, course in done.values_list("student_id", "course_id")
        ),
        *seats.values_list("student_id", "term_section__course_key"),
        *asked.values_list("case__student_id", "course_code"),
    }


def _asked_for(term: Term, students: Collection[int]) -> QuerySet[TimetableRequestChange]:
    """What the open requests of those students ask for. What staff marked there is not told yet:
    the request asks for the course all the same."""
    return TimetableRequestChange.objects.filter(
        case__in=TimetableRequest.objects.filter(
            requests.OPEN, academic_year=term.year, term=term.term, student_id__in=students
        )
    ).exclude(kind=Change.Kind.DROP)


def in_a_list(open_to: OpenSections, plannable: Collection[str]) -> tuple[set[str], set[str]]:
    """For a list of courses: those the student needs, and those of ``plannable`` that are known
    to have no seat left, so that they can say it. The page of the course decides (`why_not`)."""
    term, student_id = open_to.term, open_to.student_id
    needed = set(standing(term, student_id).get(student_id, {}))
    if not requests.accepting_for(open_to.program):
        return needed, set()
    asked = _asked_for(term, [student_id]).values_list("course_code", flat=True)
    walls = open_to.walls(set(plannable) - needed - set(asked) - choice_rows())
    return needed, {code for code, wall in walls.items() if wall.kind in (NO_SECTION, ALL_FULL)}


# ---------------------------------------------------------------------------
# What the student does
# ---------------------------------------------------------------------------


def why_not(look: Look, needed: Mapping[str, Need]) -> str:
    """Why the student cannot say now that they need this course, '' where they can. The page asks
    it before it offers the button, and the press asks it again. What is not about the course
    comes last: with it, the student finds no seat all the same. ``needed``: what stands."""
    if not requests.switched_on_for(look.program):
        return "CLOSED"
    if look.code in look.held.registered or not look.can_plan or look.wall is None:
        return "NOT_THIS_COURSE"
    if look.asked_for:
        return "ASKED_FOR"
    if look.wall.kind == SEAT:
        return "SEAT_FREE"
    if look.wall.kind == NOT_PUBLISHED:
        return "NOT_PUBLISHED"
    if requests.registration_is_over():
        return "TOO_LATE"
    if look.code in choice_rows():
        return "ANY_OF_SEVERAL"
    if sum(not one.reference for one in needed.values()) >= MOST_AT_ONCE:
        return "TOO_MANY"
    return ""


def say(student_id: int, code: str) -> None:
    """The student needs this course. Pressed twice, it was said once."""
    code = normalize_code(code)
    term = real_sections.planned()
    with transaction.atomic():
        program = _alone(student_id)
        needed = standing(term, student_id).get(student_id, {})
        if code in needed:
            return
        look = look_at(student_id, program, code, term)
        if refusal := why_not(look, needed):
            raise NeedRefused(refusal, status=409)
        names, names_ar = requests.names_of([code], program)
        CourseNeed.objects.update_or_create(
            student_id=student_id,
            academic_year=term.year,
            term=term.term,
            course_code=code,
            defaults={
                "course_name": names.get(code, ""),
                "course_name_ar": names_ar.get(code, ""),
                "wall": look.wall.kind if look.wall else "",
                "said_at": timezone.now(),
                "withdrawn_at": None,
            },
        )


def take_back(student_id: int, code: str) -> None:
    """The student needs it no longer, whoever said that they do. Never refused, and nothing is
    written of a course they do not need."""
    code = normalize_code(code)
    term = real_sections.planned()
    with transaction.atomic():
        _alone(student_id)
        need = standing(term, student_id).get(student_id, {}).get(code)
        if need is None:
            return
        now = timezone.now()
        CourseNeed.objects.update_or_create(
            student_id=student_id,
            academic_year=term.year,
            term=term.term,
            course_code=code,
            defaults={"withdrawn_at": now},
            create_defaults={
                "course_name": need.name,
                "course_name_ar": need.name_ar,
                "withdrawn_at": now,
            },
        )


def _alone(student_id: int) -> str:
    """One press of a student after the other, for what stands is counted. Their programme, ''
    for a student who is not on the roster."""
    own = Student.objects.select_for_update().filter(student_id=student_id)
    return str(own.values_list("program", flat=True).first() or "").strip()


__all__ = [
    "MOST_AT_ONCE",
    "Need",
    "NeedRefused",
    "in_a_list",
    "say",
    "standing",
    "take_back",
    "why_not",
]
