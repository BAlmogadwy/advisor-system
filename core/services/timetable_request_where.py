"""Who has a student's request now, how far they are, and since when.

READ FROM THE HISTORY, never guessed from the status alone. "In review" is a word of the staff's
list. The student asks something else: does anybody have it, have they looked, have they begun?

WHO HAS IT is the staff side's own rule (`timetable_request_staff.with_department`): the student's
advisor, or the department. "Your advisor" is always the one they have TODAY. What an earlier
advisor opened or began is not told of the present one, and a head of department who looks at a
request has not opened it for the advisor.

A REQUEST CHANGES HANDS when it is sent, passed on, given back, answered or sent back by the
student, or opened again to correct it. Whatever happened before the last of these is over: a
request that came back this morning was not "opened last week".

NOBODY HAS BEGUN until whoever has it marks a change or writes to the student. Only then does a
page say that they are on it.

Every person's pages may ask this, so it answers in codes, days and ids. The words are in
`timetable_request_copy`, and what of it a page says is decided in `timetable_request_facts`.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any

from django.utils import timezone

from core.models import Department, Student, TimetableRequest, TimetableRequestEvent
from core.services import timetable_request as requests
from core.services import timetable_request_wait as wait
from core.services.access.people import advisor_names
from core.services.advisor_names import advisor_display_name
from core.services.timetable_feedback_staff import bare_text, department_can_answer, holders_of
from core.services.timetable_request_staff import CAME_OVER, with_department

S = TimetableRequest.Status
Event = TimetableRequestEvent.Kind


class State(StrEnum):
    """Where a request stands, as its student is told."""

    #: Sent, and nobody who has it has begun.
    WAITING = "WAITING"
    #: The same, after the advisor passed it to the department, after the department gave it
    #: back, after the student answered a question, and after they sent it back.
    PASSED_ON = "PASSED_ON"
    GIVEN_BACK = "GIVEN_BACK"
    REPLIED = "REPLIED"
    SENT_BACK = "SENT_BACK"
    #: Whoever has it has begun.
    WORKING = "WORKING"
    #: Staff opened it again to correct its answers.
    CORRECTING = "CORRECTING"
    #: A question waits for the student.
    ASKED = "ASKED"
    #: Every change is answered; and the days in which a problem can be reported are over.
    ANSWERED = "ANSWERED"
    SETTLED = "SETTLED"
    #: Finished by the student, withdrawn, or replaced by another.
    OVER = "OVER"


#: Where the next step is staff's.
WITH_STAFF = frozenset(
    {
        State.WAITING,
        State.PASSED_ON,
        State.GIVEN_BACK,
        State.REPLIED,
        State.SENT_BACK,
        State.WORKING,
        State.CORRECTING,
    }
)
#: What puts a request into other hands, or into the same ones afresh.
_HANDED_OVER = frozenset({*CAME_OVER, Event.CHANGED_ANSWERS})
#: How it stands after that, until somebody begins.
_UNTIL_BEGUN: Mapping[str, State] = {
    Event.SUBMITTED: State.WAITING,
    Event.FORWARDED: State.PASSED_ON,
    Event.GIVEN_BACK: State.GIVEN_BACK,
    Event.STUDENT_REPLY: State.REPLIED,
    Event.REOPENED: State.SENT_BACK,
}
#: What shows that somebody has begun.
_WORK = frozenset({Event.ANSWERED, Event.STAFF_MESSAGE})


@dataclass(frozen=True)
class Place:
    """Who answers one student: the advisor they have today, and their department."""

    #: The advisor's name as the college has it, '' where it has none.
    advisor: str = ""
    #: The accounts that act as this advisor. None: the department answers.
    holders: frozenset[int] = frozenset()
    #: Somebody has signed in with one of them.
    signed_in: bool = False
    #: The department's name in English and in Arabic, '' where the programme is in none.
    department: tuple[str, str] = ("", "")
    #: Somebody in charge there may answer.
    in_charge: bool = False


@dataclass(frozen=True)
class Stand:
    """Where one request stands."""

    state: State
    #: The day it came to stand so.
    since: datetime
    #: The department has it, and not the student's advisor.
    department: bool = False
    #: The advisor who passed it on is the one the student has today.
    passed_by_advisor: bool = False
    #: Whoever has it now has begun.
    begun: bool = False
    #: When the advisor who has it first opened it after it came to them. None: not yet, or the
    #: department has it, of which this is not told.
    opened: datetime | None = None
    #: The day it last came to staff, and whether it has waited on them for too long.
    came: datetime | None = None
    late: bool = False
    place: Place = field(default_factory=Place)

    @property
    def department_helps(self) -> bool:
        """The department can answer what the advisor has: said once it is late, and from the
        beginning of an advisor who never signed in."""
        return self._department_could and (self.late or not self.place.signed_in)

    @property
    def department_would_help(self) -> bool:
        """The same, not yet said."""
        return self._department_could and not self.department_helps

    @property
    def _department_could(self) -> bool:
        return self.state in WITH_STAFF and not self.department and self.place.in_charge


def place_of(student_id: int) -> Place:
    """Who answers this student, in a fixed number of questions."""
    rows = Student.objects.filter(student_id=student_id)
    student: Mapping[str, Any] = rows.values("program", "section", "advisor_id").first() or {}
    advisor_id = bare_text(student.get("advisor_id"))
    holders = holders_of(advisor_id)
    names = Department.objects.filter(programmes__code=bare_text(student.get("program")).upper())
    return Place(
        advisor=advisor_display_name(advisor_names([advisor_id]).get(advisor_id)),
        holders=frozenset(holders),
        signed_in=any(holders.values()),
        department=names.values_list("name", "name_ar").first() or ("", ""),
        in_charge=department_can_answer(student),
    )


@dataclass(frozen=True)
class _Line:
    """One line of a request's history."""

    kind: str
    at: datetime
    actor: int | None
    from_value: str
    to_value: str


def _histories(cases: Collection[TimetableRequest]) -> dict[uuid.UUID, list[_Line]]:
    found: dict[uuid.UUID, list[_Line]] = defaultdict(list)
    kinds = {*_HANDED_OVER, *_WORK, Event.VIEWED}
    rows = TimetableRequestEvent.objects.filter(case__in=cases, kind__in=kinds)
    columns = ("kind", "created_at", "actor_id", "from_value", "to_value")
    for case, *line in rows.values_list("case_id", *columns):
        found[case].append(_Line(*line))
    for lines in found.values():
        # What was marked in the same write as a hand-over was marked before it.
        lines.sort(key=lambda line: (line.at, line.kind in _HANDED_OVER))
    return found


def _stand(
    case: TimetableRequest,
    history: Sequence[_Line],
    *,
    department: bool,
    place: Place,
    now: datetime,
) -> Stand:
    sent = _Line(Event.SUBMITTED, case.created_at, None, "", S.SUBMITTED)
    again = [line.at for line in history if wait.comes_to_staff(line.from_value, line.to_value)]
    came = again[-1] if again else sent.at

    def stands(state: State, since: datetime | None, **more: object) -> Stand:
        return Stand(
            state=state,
            since=since or case.updated_at,
            department=department,
            came=came,
            late=wait.is_late(case.status, came, now),
            place=place,
            **more,  # type: ignore[arg-type]
        )

    if not requests.is_open(case) and case.status != S.FINISHED:
        return stands(State.OVER, case.closed_at)
    if case.status == S.FINISHED:
        over = now > requests.reopen_until(case)
        return stands(State.SETTLED if over else State.ANSWERED, case.finished_at)
    if case.status == S.NEEDS_INFORMATION:
        asked = [line.at for line in history if line.to_value == S.NEEDS_INFORMATION]
        return stands(State.ASKED, asked[-1] if asked else None)

    handed = next((line for line in reversed(history) if line.kind in _HANDED_OVER), sent)

    def has_it(line: _Line) -> bool:
        """Whether whoever has the request now did this: one of the advisor's accounts, or, for
        the department, any other member of staff."""
        return (line.actor in place.holders) != department

    after = [line for line in history if line.at > handed.at and has_it(line)]
    begun = next((line.at for line in after if line.kind in _WORK), None)
    opened = next((line.at for line in after if line.kind == Event.VIEWED), None)
    seen = None if department or begun else opened
    if handed.kind == Event.CHANGED_ANSWERS:
        # Said before anything else: the marks of a correction are not told, nor that there are
        # any.
        by_them = has_it(handed) or begun is not None
        return stands(State.CORRECTING, handed.at, begun=by_them)
    if begun:
        return stands(State.WORKING, begun, begun=True)
    state = _UNTIL_BEGUN[handed.kind]
    if state == State.GIVEN_BACK and department:
        # Given back to an advisor who has no account any more.
        state = State.WAITING
    by_advisor = state == State.PASSED_ON and handed.actor in place.holders
    return stands(state, handed.at, opened=seen, passed_by_advisor=by_advisor)


def stands(
    cases: Sequence[TimetableRequest], *, now: datetime | None = None
) -> dict[uuid.UUID, Stand]:
    """Where the requests of ONE student stand, by their ids, in a fixed number of questions."""
    if not cases:
        return {}
    now = now or timezone.now()
    student = {case.student_id for case in cases}
    if len(student) != 1:
        raise ValueError("the requests of one student at a time")
    place = place_of(student.pop())
    departments = with_department(cases)
    histories = _histories(cases)
    return {
        case.pk: _stand(
            case,
            histories.get(case.pk, []),
            department=case.pk in departments,
            place=place,
            now=now,
        )
        for case in cases
    }


def stand_of(case: TimetableRequest, *, now: datetime | None = None) -> Stand:
    return stands([case], now=now)[case.pk]


__all__ = ["WITH_STAFF", "Place", "Stand", "State", "place_of", "stand_of", "stands"]
