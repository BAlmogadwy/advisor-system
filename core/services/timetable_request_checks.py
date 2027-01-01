"""What stands in the way of a timetable request today, worked out when staff open it.

The planner checked all of this when the student made the timetable. Days pass, sections are
read again from the university, the registration moves, and the advisor is the one who meets
the result in the portal. So the request is checked again, with the planner's own readers,
against the records as they are now: each time the list is opened, and each time the request
is. Nothing is stored and nothing is refused; the advisor decides.

ONE ANSWER. The list and the request page ask the same function, so a request cannot be clear
on one and in trouble on the other.

A change the advisor marked not possible is left out of the week that is checked: the others
have to fit without it.

WHICH REGISTRATION. The registrar's rows as last imported, and never a forecast. They carry no
date, so nothing here says how old they are, and the page says they are the ones on file rather
than the portal's.

SEATS. A section is called full where the college's page gave its limit and the number
registered, and no seat is left. Only a seat the student still needs is looked for: not one in a
section they are in already, nor one an advisor marked done, which the portal has given. Where a
number is missing nothing is said of the seats.

WHAT IS SAID TO BE IN ORDER. Only what was looked at. A class with no time on file cannot be
compared, and a request that only drops courses places nothing, so neither is called clear.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from django.db.models import Prefetch

from core.models import (
    Student,
    TermSection,
    TermSectionMeeting,
    TimetableRequest,
    TimetableRequestChange,
)
from core.services import real_sections
from core.services.class_week import clash_days
from core.services.course_identity import SharedCodes
from core.services.credit_policy import MAIN_TERMS
from core.services.real_sections import Term
from core.services.student_plan import (
    HeldCourse,
    current_courses_will_be_done,
    held_courses,
    held_rows,
    is_online,
    joined_labels,
    prerequisite_facts,
    split_labels,
)
from core.services.student_plan_page import class_times, readable
from core.services.student_sections import (
    cohort_of_student_section,
    section_course_key,
    section_is_open_to,
)

Kind = TimetableRequestChange.Kind
Answer = TimetableRequestChange.Answer

#: Problems, in the order they are told: the first is the one a list has room for.
PASSED_SINCE = "PASSED_SINCE"
SECTION_GONE = "SECTION_GONE"
SECTION_NOT_OPEN = "SECTION_NOT_OPEN"
SECTION_MOVED = "SECTION_MOVED"
CLASH = "CLASH"
PREREQUISITES = "PREREQUISITES"
HOURS = "HOURS"
SECTION_FULL = "SECTION_FULL"
NOT_REGISTERED_NOW = "NOT_REGISTERED_NOW"
REGISTERED_SINCE = "REGISTERED_SINCE"
OTHER_SECTION_NOW = "OTHER_SECTION_NOW"
PROBLEMS = (
    PASSED_SINCE,
    SECTION_GONE,
    SECTION_NOT_OPEN,
    SECTION_MOVED,
    CLASH,
    PREREQUISITES,
    HOURS,
    SECTION_FULL,
    NOT_REGISTERED_NOW,
    REGISTERED_SINCE,
    OTHER_SECTION_NOW,
)

Times = Sequence[Mapping[str, Any]]


@dataclass(frozen=True)
class Problem:
    """One thing to know before the change is made in the portal."""

    code: str
    course: str = ""
    #: The section it is about: the one asked for, or the one on file now, '' when none is.
    section: str = ""
    #: The course it clashes with, or the courses still to pass.
    others: tuple[str, ...] = ()
    days: tuple[str, ...] = ()
    hours: int = 0
    limit: int = 0
    #: When the section meets now.
    times: tuple[Mapping[str, Any], ...] = ()


@dataclass(frozen=True)
class Report:
    problems: tuple[Problem, ...]
    #: Courses whose change the registration on file already shows.
    already: frozenset[str]
    #: Courses of that week with no time on file, so a clash with them cannot be seen.
    untimed: tuple[str, ...]
    #: Something is placed in that week, all of it has times, and no two courses of it meet at
    #: once, those the request leaves alone included.
    no_clash: bool
    #: Courses to register whose prerequisites are all passed.
    cleared: tuple[str, ...]
    #: Courses to register in a later term that still rest on this one, and what each needs of it.
    this_term_first: tuple[tuple[str, tuple[str, ...]], ...]
    #: Sections were asked for, and the student may still be in all of them, at the times they
    #: chose.
    sections_hold: bool
    hours_now: int
    hours_after: int
    #: None in a term whose limit this system may not quote.
    limit: int | None
    #: A registration is on file, and it is the one there was when the request was sent.
    unmoved: bool
    #: The week that was checked: the classes of each course in it. Not a finding.
    times: Mapping[str, Times] = field(default_factory=dict, compare=False)


@dataclass(frozen=True)
class _Student:
    """Who may be in which section is decided by these two. '' is not on file."""

    programme: str = ""
    cohort: str = ""
    #: One for all of them, so it is read once.
    shared: SharedCodes | None = None

    def may_be_in(self, sections: Iterable[TermSection]) -> bool:
        """Whether those sections are open to the student. A record that does not say who the
        student is says nothing against it."""
        if not (self.programme and self.cohort):
            return True
        return all(
            section_is_open_to(
                section, cohort=self.cohort, program=self.programme, shared=self.shared
            )
            for section in sections
        )


def check(case: TimetableRequest) -> Report:
    return check_many([case])[case.pk]


def check_many(cases: Iterable[TimetableRequest]) -> dict[uuid.UUID, Report]:
    """A report for each request, by its id. Their ``changes`` are read as prefetched."""
    cases = list(cases)
    shared = SharedCodes()
    students = {
        int(student_id): _Student(
            str(programme or "").strip(), cohort_of_student_section(side), shared
        )
        for student_id, programme, side in Student.objects.filter(
            student_id__in={case.student_id for case in cases}
        ).values_list("student_id", "program", "section")
    }
    running = real_sections.running() if cases else None
    sections = _sections_now(cases)
    return {
        case.pk: _report(
            case,
            students.get(int(case.student_id), _Student()),
            sections,
            running=running,
        )
        for case in cases
    }


def _sections_now(cases: Iterable[TimetableRequest]) -> dict[Any, list[TermSection]]:
    """The sections each change asks for as the catalogue has them now, by change id.

    By id, and by the course and label it must still carry: an import can give the id to
    another section, or the section another id. A lecture and its lab are two sections, and
    both have to be there. A change with no entry asks for a section that is not.

    Always among the sections of the request's own term: the next one has the same labels.
    """
    wanted = [
        (Term(str(case.academic_year), str(case.term)), change)
        for case in cases
        for change in case.changes.all()
        if change.kind != Kind.DROP
    ]
    catalogue = real_sections.of_any_term().prefetch_related(
        Prefetch("meetings", queryset=TermSectionMeeting.objects.order_by("pk")), "program_links"
    )
    by_id = {
        section.pk: section
        for section in catalogue.filter(
            pk__in={int(sid) for _term, change in wanted for sid in change.to_section_ids}
        )
    }
    found: dict[Any, list[TermSection]] = {}
    lost: list[tuple[Term, TimetableRequestChange]] = []
    for term, change in wanted:
        own = [
            by_id[sid]
            for sid in change.to_section_ids
            if sid in by_id and (by_id[sid].academic_year, by_id[sid].term) == term
        ]
        labels = joined_labels(
            section.section for section in own if section_course_key(section) == change.course_code
        )
        if own and labels == change.to_section:
            found[change.pk] = own
        else:
            lost.append((term, change))
    if lost:
        by_name = {
            (
                Term(section.academic_year, section.term),
                section_course_key(section),
                str(section.section or "").strip(),
            ): section
            for section in catalogue.filter(
                course_key__in={change.course_code for _term, change in lost},
                section__in={
                    label for _term, change in lost for label in split_labels(change.to_section)
                },
            )
        }
        for term, change in lost:
            wanted_names = [(term, change.course_code, x) for x in split_labels(change.to_section)]
            if wanted_names and all(name in by_name for name in wanted_names):
                found[change.pk] = [by_name[name] for name in wanted_names]
    return found


def times_of(sections: Iterable[TermSection]) -> list[dict[str, Any]]:
    """When those sections meet, or nothing when a time is missing or cannot be read."""
    times = [
        {
            "day": str(meeting.day or "").strip().upper()[:3],
            "start": str(meeting.start_time or ""),
            "end": str(meeting.end_time or ""),
            "online": is_online(meeting.building),
        }
        for section in sections
        for meeting in section.meetings.all()
    ]
    return times if times and readable(times) else []


def slots(times: Times) -> set[tuple[str, str, str]]:
    return {(str(m["day"]), str(m["start"]), str(m["end"])) for m in times}


def is_full(section: TermSection) -> bool:
    """Whether no seat is left in a section that is offered, as far as the numbers are on file."""
    full = real_sections.is_full(section.available_capacity, section.registered_count)
    return full and not section.closed


def is_there(change: TimetableRequestChange, held: Mapping[str, HeldCourse]) -> bool:
    """Whether the registration on file already shows the change."""
    now = held.get(change.course_code)
    if change.kind == Kind.DROP:
        return now is None
    return now is not None and now.section == change.to_section


def _report(
    case: TimetableRequest,
    student: _Student,
    sections: Mapping[Any, list[TermSection]],
    *,
    running: tuple[str, str] | None,
) -> Report:
    from core.services.planner_drafts import credit_ceiling

    year, term = str(case.academic_year), str(case.term)
    # Whether what is being studied now will be over when the term starts.
    later = current_courses_will_be_done(year, term, running)
    changes = list(case.changes.all())
    rows = held_rows(case.student_id, year, term, registered_only=True, running=running)
    held = held_courses(student.programme, rows)
    already = frozenset(c.course_code for c in changes if is_there(c, held))
    in_play = [change for change in changes if change.answer != Answer.NOT_POSSIBLE]
    placed = [change for change in in_play if change.kind != Kind.DROP]

    hours = {code: course.credits for code, course in held.items()}
    times: dict[str, Times] = dict(class_times(held, rows))
    problems: list[Problem] = []
    as_chosen: list[bool] = []
    for change in in_play:
        code = change.course_code
        if change.kind == Kind.DROP:
            hours.pop(code, None)
            times.pop(code, None)
            continue
        hours[code] = change.credits
        own = sections.get(change.pk) or []
        now: Times = times_of(own) if own else change.to_meetings
        times[code] = now
        # The portal let the student into a section they are registered in.
        gone = not own or any(section.closed for section in own)
        may_take = bool(own) and (code in already or (not gone and student.may_be_in(own)))
        as_chosen.append(may_take and slots(now) == slots(change.to_meetings))
        if as_chosen[-1] or code in already:
            continue
        if may_take:
            problems.append(Problem(SECTION_MOVED, code, change.to_section, times=tuple(now)))
        else:
            problems.append(
                Problem(SECTION_GONE if gone else SECTION_NOT_OPEN, code, change.to_section)
            )

    for change in placed:
        code = change.course_code
        kept = split_labels(held[code].section) if code in held else ()
        full = [section.section for section in sections.get(change.pk, ()) if is_full(section)]
        wanting = joined_labels(label for label in full if label not in kept)
        if wanting and change.answer != Answer.DONE:
            problems.append(Problem(SECTION_FULL, code, wanting))

    problems += clashes([change.course_code for change in placed], times)

    # A course already registered was let in by the portal, whatever this record says.
    to_add = [c.course_code for c in placed if c.kind == Kind.ADD and c.course_code not in held]
    needs = prerequisite_facts(case.student_id, student.programme, to_add)
    problems += [Problem(PASSED_SINCE, code) for code in to_add if code in needs.passed]
    # Without a programme there is no plan to read a prerequisite from.
    to_register = [c for c in to_add if student.programme and c not in needs.passed]
    unpassed = needs.missing(to_register, passed_only=True)
    gaps = needs.missing(to_register, passed_only=False) if later else unpassed
    problems += [
        Problem(PREREQUISITES, code, others=tuple(gaps[code]))
        for code in to_register
        if gaps.get(code)
    ]

    hours_now, hours_after = sum(c.credits for c in held.values()), sum(hours.values())
    limit = credit_ceiling(int(term)) if term.isdigit() and int(term) in MAIN_TERMS else None
    if limit is not None and hours_after > max(limit, hours_now):
        problems.append(Problem(HOURS, hours=hours_after, limit=limit))

    before = {
        str(course["code"]): str(course.get("section") or "")
        for course in (case.held or {}).get("courses", [])
        if course.get("registered")
    }
    now_held = {code: course.section for code, course in held.items()}
    problems += _moved_since(before, now_held, already)
    untimed = tuple(code for code in hours if not times.get(code)) if placed else ()
    return Report(
        # Stable, so the courses of one kind of problem stay in the order they are listed in.
        problems=tuple(sorted(problems, key=lambda problem: PROBLEMS.index(problem.code))),
        already=already,
        untimed=untimed,
        no_clash=bool(placed) and not untimed and not clashes(list(times), times),
        cleared=tuple(code for code in to_register if not unpassed[code]),
        this_term_first=tuple(
            (code, tuple(unpassed[code]))
            for code in to_register
            if unpassed[code] and not gaps[code]
        ),
        sections_hold=bool(as_chosen) and all(as_chosen),
        hours_now=hours_now,
        hours_after=hours_after,
        limit=limit,
        unmoved=bool(held) and now_held == before,
        times=times,
    )


def clashes(changed: Sequence[str], times: Mapping[str, Times]) -> list[Problem]:
    """Each pair once, and only pairs the request makes: two registered courses that already
    clash are not the request's doing."""
    found: list[Problem] = []
    for position, code in enumerate(changed):
        for other in (*changed[position + 1 :], *(c for c in times if c not in changed)):
            days = clash_days(times.get(code, ()), times.get(other, ()))
            if days:
                found.append(Problem(CLASH, code, others=(other,), days=days))
    return found


def _moved_since(
    before: Mapping[str, str], now: Mapping[str, str], already: Iterable[str]
) -> list[Problem]:
    """Where the registration on file is neither what it was nor what was asked for. Both are
    given as the section of each course, '' where none is on file."""
    done = set(already)
    found: list[Problem] = []
    for code in dict.fromkeys((*before, *now)):
        if code in done:
            continue
        if code not in now:
            found.append(Problem(NOT_REGISTERED_NOW, code, before[code]))
        elif code not in before:
            found.append(Problem(REGISTERED_SINCE, code, now[code]))
        # A section that is not on file, then or now, is not another section.
        elif before[code] and now[code] and now[code] != before[code]:
            found.append(Problem(OTHER_SECTION_NOW, code, now[code]))
    return found


__all__ = [
    "CLASH",
    "HOURS",
    "NOT_REGISTERED_NOW",
    "OTHER_SECTION_NOW",
    "PASSED_SINCE",
    "PREREQUISITES",
    "PROBLEMS",
    "Problem",
    "REGISTERED_SINCE",
    "Report",
    "SECTION_FULL",
    "SECTION_GONE",
    "SECTION_MOVED",
    "SECTION_NOT_OPEN",
    "check",
    "check_many",
    "clashes",
    "is_full",
    "is_there",
    "slots",
    "times_of",
]
