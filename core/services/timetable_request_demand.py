"""What the timetable requests ask for, added up: by course and section, by department and by
advisor, beside the seats each section has.

ONE COUNT. The page of a head of department, the vice dean's page, the advisor's list by course
and the links between them all read this module, so a number is the same wherever it stands.

WHICH REQUESTS. Those for the term being planned. An open one waits, whoever has it now. A
finished or closed one is answered. One the student took back is neither: it is kept apart, for
the number of all that were sent. So are those still open for another term, whose sections have
other seats.

WHAT IS STILL ASKED FOR. In an open request, each course to add, to have in another section or
to drop. What an advisor marked done is no longer asked for: the portal has it. What they marked
not possible still is: that student is still without the seat.

SEATS. Each of the registrar's sections has its own, and a lecture with its lab is two sections:
who keeps the lecture and asks for another lab needs one seat, in the lab. The limit and the
number registered are those of the college's page on the day it was uploaded. A section is short
of the seats that would let in everybody who asks for it, once those who ask to leave it have
left. Where the page did not give both numbers nothing is said: None is not known, and never 0.

WHO FINDS NO SEAT. Students who need a course and have no open request for it, because no section
of it has a seat for them (`course_need_sums`). They stand beside the students who ask, and are
never added to them.

WHAT STANDS IN THE WAY. The checks of `timetable_request_checks` say it, as they do on the list
of requests and on the page of one. Each request is counted once, with what they tell first.
Before them come a question the student has not answered yet, and an answer to every change: of
such a request nothing is left to register, whether it is not finished yet or its student sent it
back. What the checks found is kept for a few minutes, because a check reads the database a dozen
times; a request that changed, or whose sections have other seats since, is checked again at once.

IT ONLY READS. No registration, section or timetable is written here.
"""

from __future__ import annotations

import uuid
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import astuple, dataclass
from datetime import datetime
from time import time
from typing import Any

from django.core.cache import cache
from django.db.models import Q, QuerySet
from django.utils import timezone

from core.models import (
    TIMETABLE_REQUEST_DONE_STATUSES,
    Student,
    TimetableRequest,
    TimetableRequestChange,
)
from core.services import course_department, course_need_sums, real_sections
from core.services import timetable_request as service
from core.services import timetable_request_checks as checks
from core.services import timetable_request_wait as wait
from core.services.course_identity import (
    codes_of_two_courses,
    normalize_course_name,
    planner_course_key,
)
from core.services.course_need_sums import Needing
from core.services.credit_policy import EXPECTED_GRADUATE_STATUS
from core.services.natural_order import natural_key
from core.services.real_sections import Term
from core.services.student_helpers import normalize_code
from core.services.student_plan import joined_labels, split_labels
from core.services.student_sections import cohort_of_student_section, section_gender
from core.services.timetable_feedback_staff import bare_text
from core.services.timetable_request_staff import student_wrote_since

S = TimetableRequest.Status
Kind = TimetableRequestChange.Kind
Answer = TimetableRequestChange.Answer

#: One of the registrar's sections of the term: the code of its course, and its label.
Section = tuple[str, str]

#: The most requests of one page that are checked, those that have waited longest.
MOST_CHECKED = 300
#: How long what a check found is kept, unless its request changes.
_KEPT_SECONDS = 300
_KEPT_KEY = "timetable-request-demand:checked"

#: What an open request meets, beside the problems of the checks: nothing, so it can be
#: registered; a question to its student; an answer to every change, and then either its student
#: sent it back or nobody has finished it yet; and a class that could not be compared.
CLEAR = "CLEAR"
ASKED = "ASKED"
SENT_BACK = "SENT_BACK"
MARKED = "MARKED"
UNTIMED = "UNTIMED"


# ---------------------------------------------------------------------------
# What is read
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Seats:
    """What is on file about the seats of one section."""

    limit: int | None = None
    taken: int | None = None
    #: False where nobody can be put any more: the registrar closed it, or it is not on file.
    offered: bool = True

    @property
    def left(self) -> int | None:
        """The free seats, below zero where more are registered than the limit. None: not known."""
        return real_sections.free_seats(self.limit, self.taken) if self.offered else None

    def short(self, entering: int, leaving: int) -> int | None:
        left = self.left
        return None if left is None else max(0, entering - max(0, left + leaving))


NOT_OFFERED = Seats(offered=False)


@dataclass(frozen=True)
class Ask:
    """One change that an open request still asks for."""

    #: Its code, or CODE::NAME where the code is that of two courses.
    course: str
    code: str
    name: str
    name_ar: str
    kind: str
    #: The section asked for and the one held, as the student reads them; '' where there is none.
    section: str
    held: str
    #: Marked not possible by an advisor who has not finished yet.
    refused: bool = False

    @property
    def enters(self) -> tuple[Section, ...]:
        """The sections in which the student needs a seat."""
        held = split_labels(self.held)
        return tuple((self.code, x) for x in split_labels(self.section) if x not in held)

    @property
    def leaves(self) -> tuple[Section, ...]:
        kept = split_labels(self.section)
        return tuple((self.code, x) for x in split_labels(self.held) if x not in kept)


@dataclass(frozen=True)
class Sent:
    """One request, as far as a sum needs it."""

    pk: uuid.UUID
    reference: str
    term: Term
    version: int
    status: str
    student_id: int
    sent_at: datetime
    #: Since it was sent, as the list of requests counts them.
    days: int
    #: Since it last came to staff, None while it waits on nobody of them.
    waited: int | None
    #: It has waited on them for too long (`timetable_request_wait`).
    late: bool
    final: bool
    #: 'M' or 'F', '' where the record does not say.
    side: str
    #: The department of the student's programme, '' for a programme of none.
    department: str
    advisor_id: str
    #: It was finished, and the student says that something is not right.
    sent_back: bool = False
    #: The student wrote something that staff have not acted on yet.
    wrote: bool = False
    asks: tuple[Ask, ...] = ()
    #: Why the student was told that a change is not possible, once for each.
    told: tuple[str, ...] = ()

    @property
    def waiting(self) -> bool:
        return self.status not in TIMETABLE_REQUEST_DONE_STATUSES

    @property
    def marked(self) -> bool:
        """Open, with an answer to every change: nothing of it is left to register."""
        return self.waiting and all(ask.refused for ask in self.asks)


@dataclass(frozen=True)
class Demand:
    """The requests for one term, the oldest first, with the seats of the sections they name."""

    term: Term
    requests: tuple[Sent, ...]
    seats: Mapping[Section, Seats]
    #: The department of each programme.
    homes: Mapping[str, str]
    #: Requests for another term that are still open.
    elsewhere: tuple[Sent, ...] = ()
    #: Requests for this term that their students took back.
    withdrawn: tuple[Sent, ...] = ()
    #: Who needs a course and does not ask for it in a request.
    needs: tuple[Needing, ...] = ()

    def seats_of(self, section: Section) -> Seats:
        return self.seats.get(section, NOT_OFFERED)

    def seats_known(self, sides: Iterable[str]) -> bool:
        """Whether free seats are on file for a section of ``sides``, or for one of both."""
        letters = {*sides, ""}
        return any(
            seats.left is not None and section_gender(label) in letters
            for (_code, label), seats in self.seats.items()
        )

    def taught_by(self, code: str) -> str:
        """The department that teaches a course, '' when that is another college's."""
        return course_department.taught_by(code, self.homes)


def read(now: datetime | None = None, *, needs: bool = True) -> Demand:
    """The requests as they stand, in a fixed number of questions. ``needs``: and who finds no
    seat, which a list of requests has no place for."""
    term = real_sections.planned()
    sent = TimetableRequest.objects.filter(
        Q(academic_year=term.year, term=term.term) | service.OPEN
    )
    homes = course_department.homes()
    students = {
        number: (bare_text(programme).upper(), cohort_of_student_section(side), status, advisor)
        for number, programme, side, status, advisor in Student.objects.filter(
            student_id__in=sent.values("student_id")
        ).values_list("student_id", "program", "section", "status", "advisor_id")
    }
    asks = _asks(sent)
    told: dict[uuid.UUID, list[str]] = defaultdict(list)
    for case, reason in (
        TimetableRequestChange.objects.filter(case__in=sent)
        .exclude(told_reason="")
        .values_list("case_id", "told_reason")
    ):
        told[case].append(reason)
    now = now or timezone.now()
    today = timezone.localdate(now)
    came_again = wait.came_again(sent)
    here: list[Sent] = []
    elsewhere: list[Sent] = []
    withdrawn: list[Sent] = []
    for (
        pk,
        reference,
        year,
        number,
        version,
        status,
        student_id,
        sent_at,
        back,
        wrote,
        acted,
    ) in sent.order_by("created_at", "reference").values_list(
        "pk",
        "reference",
        "academic_year",
        "term",
        "version",
        "status",
        "student_id",
        "created_at",
        "reopened_at",
        "last_student_activity_at",
        "last_staff_action_at",
    ):
        programme, side, standing, advisor = students.get(student_id, ("", "", "", ""))
        its_term = Term(str(year), str(number))
        kept = here if its_term == term else elsewhere
        came = came_again.get(pk, sent_at)
        (withdrawn if status == S.WITHDRAWN else kept).append(
            Sent(
                pk=pk,
                reference=reference,
                term=its_term,
                version=version,
                status=status,
                student_id=student_id,
                sent_at=sent_at,
                days=max(0, (today - timezone.localdate(sent_at)).days),
                waited=max(0, (today - timezone.localdate(came)).days)
                if status in wait.WITH_STAFF
                else None,
                late=wait.is_late(status, came, now),
                final=standing == EXPECTED_GRADUATE_STATUS,
                side=side,
                department=homes.get(programme, ""),
                advisor_id=bare_text(advisor),
                sent_back=back is not None,
                wrote=student_wrote_since(wrote, acted, back),
                asks=tuple(asks.get(pk, ())),
                told=tuple(told.get(pk, ())),
            )
        )
    needed: tuple[Needing, ...] = ()
    if needs:
        moves: Counter[Section] = Counter()
        for one in here:
            for ask in one.asks:
                moves.update(ask.enters)
                moves.subtract(ask.leaves)
        needed = course_need_sums.read(term, moves)
    wanted = {ask.code for one in here for ask in one.asks} | {need.code for need in needed}
    return Demand(
        term, tuple(here), _seats(term, wanted), homes, tuple(elsewhere), tuple(withdrawn), needed
    )


def _asks(sent: QuerySet[TimetableRequest]) -> dict[uuid.UUID, list[Ask]]:
    rows = list(
        TimetableRequestChange.objects.filter(case__in=sent.filter(service.OPEN))
        .exclude(answer=Answer.DONE)
        .order_by("case_id", "position")
        .values_list(
            "case_id",
            "kind",
            "course_code",
            "course_name",
            "course_name_ar",
            "from_section",
            "to_section",
            "answer",
        )
    )
    two = codes_of_two_courses({row[2] for row in rows})
    found: dict[uuid.UUID, list[Ask]] = defaultdict(list)
    for case, kind, code, name, name_ar, held, section, answer in rows:
        found[case].append(
            Ask(
                course=planner_course_key(code, name) if code in two else code,
                code=code,
                name=name,
                name_ar=name_ar,
                kind=kind,
                section=_in_order(section),
                held=_in_order(held),
                refused=answer == Answer.NOT_POSSIBLE,
            )
        )
    return found


def _in_order(labels: str) -> str:
    """A lecture and its lab in one order, whichever way they were written."""
    parts = sorted(split_labels(labels), key=natural_key)
    return joined_labels(parts)


def _seats(term: Term, codes: Iterable[str]) -> dict[Section, Seats]:
    return {
        (code, label): Seats(limit, taken, offered=not closed)
        for code, label, limit, taken, closed in real_sections.of_term(term.year, term.term)
        .filter(course_key__in=set(codes))
        .values_list("course_key", "section", "available_capacity", "registered_count", "closed")
    }


# ---------------------------------------------------------------------------
# The sums
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Tally:
    """How one group of requests stands."""

    waiting: int = 0
    #: Of those waiting: in their final term, and late (`timetable_request_wait`).
    final: int = 0
    long: int = 0
    #: How many days ago the one that has waited longest on staff came to them, None where all
    #: that are open wait for their students.
    oldest: int | None = None
    answered: int = 0

    @property
    def sent(self) -> int:
        return self.waiting + self.answered


def tally(requests: Iterable[Sent]) -> Tally:
    requests = list(requests)
    waiting = [one for one in requests if one.waiting]
    return Tally(
        waiting=len(waiting),
        final=sum(one.final for one in waiting),
        long=sum(one.late for one in waiting),
        oldest=max((one.waited for one in waiting if one.waited is not None), default=None),
        answered=len(requests) - len(waiting),
    )


@dataclass(frozen=True)
class Wanted:
    """A section that somebody asks to enter or to leave."""

    label: str
    entering: int
    leaving: int
    seats: Seats

    @property
    def short(self) -> int | None:
        return self.seats.short(self.entering, self.leaving)


@dataclass(frozen=True)
class Seatless:
    """The students of one programme and side who find no seat in a course, and what they meet
    there (`open_sections`), which is the same for all of them."""

    programme: str
    side: str
    wall: str
    students: int
    final: int


@dataclass(frozen=True)
class Course:
    """What the open requests ask of one course, and who finds no seat in it."""

    key: str
    code: str
    name: str
    name_ar: str
    #: The department that teaches it, '' for another college's.
    department: str
    #: Students who are not in the course yet, and students who want another section of it.
    adding: int
    changing: int
    final: int
    #: Students by the department of their programme.
    asked_by: Mapping[str, int]
    sections: tuple[Wanted, ...]
    #: Students who could give each other their sections: how many on each side, and the two.
    swaps: tuple[tuple[int, str, str], ...]
    seatless: tuple[Seatless, ...] = ()
    #: Of the others who need it, for how many a free seat is left.
    served: int = 0

    @property
    def students(self) -> int:
        return self.adding + self.changing

    @property
    def needing(self) -> int:
        """How many find no seat in it."""
        return sum(one.students for one in self.seatless)

    @property
    def short(self) -> int | None:
        """The seats short in the sections whose numbers are known; None when none is."""
        known = [one.short for one in self.sections if one.short is not None]
        return sum(known) if known else None

    @property
    def could_swap(self) -> int:
        """How many pairs of students could give each other their sections."""
        return sum(n for n, _here, _there in self.swaps)


def courses(
    demand: Demand, requests: Iterable[Sent], needs: Iterable[Needing] = ()
) -> list[Course]:
    """What ``requests`` still ask for and who of ``needs`` finds no seat, course by course, the
    most wanted first. A course that is only dropped is not asked for."""
    asked: dict[str, list[tuple[Sent, Ask]]] = defaultdict(list)
    for request in requests:
        for ask in request.asks:
            asked[ask.course].append((request, ask))
    needed: dict[str, list[Needing]] = defaultdict(list)
    for need in needs:
        needed[need.course].append(need)
    return ranked(
        _course(demand, key, asked[key], needed[key])
        for key in {*asked, *needed}
        if any(ask.kind != Kind.DROP for _request, ask in asked[key])
        or not all(need.seat for need in needed[key])
    )


def ranked(courses: Iterable[Course]) -> list[Course]:
    """The most wanted first: by who asks for it and who finds no seat in it."""

    def order(one: Course) -> tuple[Any, ...]:
        final = one.final + sum(group.final for group in one.seatless)
        return -one.students - one.needing, -final, natural_key(one.key)

    return sorted(courses, key=order)


def _course(
    demand: Demand, key: str, asked: Sequence[tuple[Sent, Ask]], needed: Sequence[Needing]
) -> Course:
    wanting = [(request, ask) for request, ask in asked if ask.kind != Kind.DROP]
    entering = Counter(section for _request, ask in asked for section in ask.enters)
    leaving = Counter(section for _request, ask in asked for section in ask.leaves)
    sections = [
        Wanted(section[1], entering[section], leaving[section], demand.seats_of(section))
        for section in {*entering, *leaving}
    ]
    called = [ask for _request, ask in wanting] or needed
    code = called[0].code
    return Course(
        key=key,
        code=code,
        name=_most_used(one.name for one in called),
        name_ar=_most_used(one.name_ar for one in called),
        department=demand.taught_by(code),
        adding=sum(ask.kind == Kind.ADD for _request, ask in wanting),
        changing=sum(ask.kind == Kind.CHANGE for _request, ask in wanting),
        final=sum(request.final for request, _ask in wanting),
        asked_by=Counter(request.department for request, _ask in wanting),
        sections=tuple(
            sorted(
                sections,
                key=lambda one: (
                    -(one.short or 0),
                    -one.entering,
                    one.leaving,
                    natural_key(one.label),
                ),
            )
        ),
        swaps=_swaps(demand, [ask for _request, ask in wanting]),
        seatless=_seatless(needed),
        served=sum(need.seat for need in needed),
    )


def _seatless(needed: Iterable[Needing]) -> tuple[Seatless, ...]:
    """Those of one course without a seat, the most first."""
    same: dict[tuple[str, str, str], list[bool]] = defaultdict(list)
    for need in needed:
        if not need.seat:
            same[need.programme, need.side, need.wall].append(need.final)
    return tuple(
        sorted(
            (Seatless(*who, len(final), sum(final)) for who, final in same.items()),
            key=lambda one: (-one.students, -one.final, natural_key(one.programme), one.side),
        )
    )


def _most_used(names: Iterable[str]) -> str:
    """Plans spell a course in more than one way."""
    used = Counter(name for name in names if name)
    return min(used, key=lambda name: (-used[name], name)) if used else ""


def _swaps(demand: Demand, asks: Iterable[Ask]) -> tuple[tuple[int, str, str], ...]:
    moves = Counter(
        (ask.held, ask.section)
        for ask in asks
        if ask.kind == Kind.CHANGE
        and all(demand.seats_of(section).offered for section in ask.enters)
    )
    pairs = [
        (min(n, moves[there, here]), here, there)
        for (here, there), n in moves.items()
        if moves[there, here] and natural_key(here) < natural_key(there)
    ]
    return tuple(sorted(pairs, key=lambda one: (-one[0], natural_key(one[1]))))


def asking_for(course: str) -> Q:
    """The requests that ask for ``course``: the filter behind each link that says how many. Of an
    open request that is what it still asks for; one that is over is found by what it asked."""
    code, _, name = str(course).partition("::")
    wanted = TimetableRequestChange.objects.filter(course_code=code).exclude(kind=Kind.DROP)
    if name:
        spelt = wanted.order_by().values_list("course_name", flat=True).distinct()
        wanted = wanted.filter(
            course_name__in=[x for x in spelt if normalize_course_name(x) == name]
        )
    still = wanted.exclude(answer=Answer.DONE)
    return Q(pk__in=still.values("case_id")) | (
        Q(status__in=TIMETABLE_REQUEST_DONE_STATUSES) & Q(pk__in=wanted.values("case_id"))
    )


def course_key(value: object) -> str:
    """A course as an address names it: CS323, or CS111::PROGRAMMING_I."""
    code, sign, name = str(value or "").replace("\x00", "").strip()[:200].partition("::")
    named = normalize_course_name(name)
    return f"{normalize_code(code)}::{named}" if sign and named else normalize_code(code)


# ---------------------------------------------------------------------------
# What stands in the way
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Finding:
    """What the checks say of one open request, as the list of requests tells it."""

    problems: tuple[checks.Problem, ...] = ()
    #: Courses with no time on file, so a clash with them cannot be seen.
    untimed: tuple[str, ...] = ()

    @property
    def first(self) -> str:
        """What is told first, '' where there is nothing to tell."""
        return self.problems[0].code if self.problems else UNTIMED if self.untimed else ""


def in_the_way(demand: Demand, requests: Iterable[Sent]) -> dict[uuid.UUID, str]:
    """What each open request of ``requests`` meets first. Of more than `MOST_CHECKED` only those
    that have waited longest are looked at."""
    waiting = [one for one in requests if one.waiting]
    looked = sorted(waiting, key=lambda one: one.sent_at)[:MOST_CHECKED]
    # Whatever the checks say, there is nothing to register in these now.
    met = {one.pk: SENT_BACK if one.sent_back else MARKED for one in looked if one.marked}
    met |= {one.pk: ASKED for one in looked if one.status == S.NEEDS_INFORMATION}
    found = findings(demand, [one for one in looked if one.pk not in met])
    return {
        one.pk: met.get(one.pk) or found.get(one.pk, Finding()).first or CLEAR for one in looked
    }


def _needed(demand: Demand, request: Sent) -> list[Seats]:
    """The seats of each section that an open request still needs one in."""
    return [
        demand.seats_of(section)
        for ask in request.asks
        if not ask.refused
        for section in ask.enters
    ]


def seats_unknown(demand: Demand, requests: Iterable[Sent]) -> bool:
    """Whether one of ``requests`` needs a seat where the free seats are not known: then nobody
    can say that nothing stands in its way."""
    return any(
        request.term != demand.term or (seats.offered and seats.left is None)
        for request in requests
        for seats in _needed(demand, request)
    )


def findings(demand: Demand, requests: Sequence[Sent]) -> dict[uuid.UUID, Finding]:
    """What `timetable_request_checks` finds in each of ``requests``, all of them open."""
    now = time()
    # What a finding holds for: the request as it is, and the seats it still needs.
    stands = {
        one.pk: (one.version, [astuple(seats) for seats in _needed(demand, one)])
        for one in requests
    }
    kept: dict[uuid.UUID, tuple[object, Finding, float]] = {
        pk: one for pk, one in (cache.get(_KEPT_KEY) or {}).items() if one[2] > now
    }
    missing = [pk for pk, now_so in stands.items() if pk not in kept or kept[pk][0] != now_so]
    if missing:
        cases = TimetableRequest.objects.filter(pk__in=missing).prefetch_related("changes")
        for pk, report in checks.check_many(cases).items():
            found = Finding(report.problems, report.untimed)
            kept[pk] = (stands[pk], found, now + _KEPT_SECONDS)
        cache.set(_KEPT_KEY, kept, _KEPT_SECONDS)
    return {one.pk: kept[one.pk][1] for one in requests if one.pk in kept}


def refusals(requests: Iterable[Sent]) -> Counter[str]:
    """Why changes were not possible, as the students were told."""
    return Counter(reason for one in requests for reason in one.told)


__all__ = [
    "ASKED",
    "CLEAR",
    "MARKED",
    "MOST_CHECKED",
    "NOT_OFFERED",
    "SENT_BACK",
    "UNTIMED",
    "Ask",
    "Course",
    "Demand",
    "Finding",
    "Needing",
    "Seatless",
    "Seats",
    "Section",
    "Sent",
    "Tally",
    "Wanted",
    "asking_for",
    "course_key",
    "courses",
    "findings",
    "in_the_way",
    "ranked",
    "read",
    "refusals",
    "seats_unknown",
    "tally",
]
