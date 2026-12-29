"""A timetable a student asks their advisor to register: sending it, and the student's side.

WHAT IT IS. A student builds timetables in the planner, picks one and sends it. The
advisor makes the changes in the university portal, marks each one, and the student reads
the answers. Nothing here registers anything, and nothing here is read by the code that
builds, optimises or seats timetables.

WHAT IS SENT. The changes, worked out by the planner's own comparison
(`student_plan_page.compare_options`), with a copy of the week asked for and of the week
held. A student whose term has only a forecast holds no registration this system knows of,
so every course of their timetable is a course to register, the forecast ones included.

THE STATE MACHINE

A request is SUBMITTED, then IN_REVIEW once its advisor has begun. It may wait on the
student (NEEDS_INFORMATION) or on the department (FORWARDED); a reply goes to the department
while the request is with them, and otherwise to the advisor. It is FINISHED when every
change is answered, and CLOSED when the student has found the changes on their timetable or
has sent another one. The student may withdraw it until the advisor has begun, because after
that some of the changes may already be in the portal.

THE CLAIM

As with feedback, every write names the request, the version AND the status it read, through
a queryset already scoped to the caller, in one UPDATE. Two people acting on one request
cannot both succeed, and one outside the caller's scope is simply not there. The student says
that the answers are right, or wrong, only of the ones their page showed: that page's version
comes with the press. A form pressed twice is posted twice, and the second is answered like
the first, without a second write.

WHAT THE STUDENT READS. An answer is theirs to read once the advisor finishes
(``told_answer``), never while the marks are still being made. It is unread while
``last_student_visible_at`` is later than ``student_seen_at``, by the feedback's own rule.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable, Mapping
from datetime import datetime, timedelta
from typing import Any

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import F, Q, QuerySet
from django.utils import timezone

from core.models import (
    TIMETABLE_REQUEST_DONE_STATUSES,
    Student,
    TermSection,
    TimetableRequest,
    TimetableRequestChange,
    TimetableRequestEvent,
    TimetableRequestMessage,
)
from core.services import rate_limit, real_sections, registration_day
from core.services.student_helpers import get_student_passed_and_studying, normalize_code
from core.services.timetable_feedback_workflow import (
    STUDENT_TEXT_MAX_CHARS,
    WorkflowRefused,
    clean_student_text,
    student_visible_at,
    visible,
)

S = TimetableRequest.Status
Change = TimetableRequestChange
Event = TimetableRequestEvent.Kind
STAFF = "STAFF"
STUDENT = "STUDENT"

#: Moves an advisor or the department may make.
STAFF_MOVES: Mapping[str, frozenset[str]] = {
    S.SUBMITTED: frozenset({S.IN_REVIEW, S.NEEDS_INFORMATION, S.FORWARDED, S.FINISHED}),
    S.IN_REVIEW: frozenset({S.NEEDS_INFORMATION, S.FORWARDED, S.FINISHED}),
    S.NEEDS_INFORMATION: frozenset({S.FORWARDED, S.FINISHED}),
    S.FORWARDED: frozenset({S.IN_REVIEW, S.NEEDS_INFORMATION, S.FINISHED}),
    # Only to change the answers, and only while the student has not closed it.
    S.FINISHED: frozenset({S.IN_REVIEW}),
    S.CLOSED: frozenset(),
    S.WITHDRAWN: frozenset(),
}
#: Moves the student may make.
STUDENT_MOVES: Mapping[str, frozenset[str]] = {
    S.SUBMITTED: frozenset({S.WITHDRAWN}),
    S.IN_REVIEW: frozenset(),
    S.NEEDS_INFORMATION: frozenset({S.IN_REVIEW, S.FORWARDED, S.WITHDRAWN}),
    S.FORWARDED: frozenset(),
    S.FINISHED: frozenset({S.CLOSED, S.IN_REVIEW}),
    S.CLOSED: frozenset(),
    S.WITHDRAWN: frozenset(),
}
MOVES: Mapping[str, Mapping[str, frozenset[str]]] = {STAFF: STAFF_MOVES, STUDENT: STUDENT_MOVES}

#: Messages a student may add to one request unasked, apart from replies.
MAX_FOLLOW_UPS = 5
#: The statuses such a message may be added in. Waiting on the student, the request wants
#: a REPLY; finished, it wants "it is there" or "still a problem".
FOLLOW_UP_STATUSES = frozenset({S.SUBMITTED, S.IN_REVIEW, S.FORWARDED})

#: Refusals of a timetable that names what is no longer so. It would be refused each time.
_OUTDATED = frozenset({"SECTION_CHANGED", "COURSE_NOT_OPEN"})
#: How soon the same words again are the same press, where another message could follow.
SAME_PRESS = timedelta(minutes=1)
#: Lines of the history in which one of the two said something to the other.
_SAID = (
    Event.STUDENT_REPLY,
    Event.STUDENT_FOLLOWUP,
    Event.REOPENED,
    Event.STAFF_MESSAGE,
    Event.FINISHED,
)
#: Actions that say something of the answers.
_OF_THE_ANSWERS = frozenset({"confirm", "reopen"})

#: Any request still being worked on.
OPEN = ~Q(status__in=TIMETABLE_REQUEST_DONE_STATUSES)


class RequestRefused(WorkflowRefused):
    """A request, or a write to one, that was not made, and why.

    ``course`` names the course it is about, and ``reference`` the request, when there is one.
    """

    def __init__(
        self,
        code: str,
        *,
        status: int = 409,
        retry_after: int = 0,
        course: str = "",
        reference: str = "",
    ) -> None:
        super().__init__(code, status=status, retry_after=retry_after)
        self.course = course
        self.reference = reference


# ---------------------------------------------------------------------------
# Shared by both sides
# ---------------------------------------------------------------------------


def enabled() -> bool:
    return bool(settings.TIMETABLE_REQUESTS_ENABLED)


def switched_on_for(programme: object) -> bool:
    """Whether requests are taken from students of this programme at all."""
    if not (settings.TIMETABLE_REQUESTS_ENABLED and settings.TIMETABLE_REQUESTS_ACCEPTING):
        return False
    pilot = settings.TIMETABLE_REQUESTS_PROGRAMMES
    return not pilot or str(programme or "").strip().upper() in pilot


def registration_is_over() -> bool:
    """After the last day to change it nothing can be changed in the portal, so nothing new is
    taken. What was sent before goes on."""
    return registration_day.is_over(registration_day.of_planned_term())


def accepting_for(programme: object) -> bool:
    """Whether students of this programme can send a timetable now."""
    return switched_on_for(programme) and not registration_is_over()


def accepting_from(student_id: int) -> bool:
    """`accepting_for` the programme this student is in."""
    own = Student.objects.filter(student_id=student_id)
    return accepting_for(own.values_list("program", flat=True).first())


def request_reference(value: object) -> str:
    """A reference as typed, normalised (TTR-2026-00012), or '' when the text cannot be one."""
    reference = str(value or "").strip().upper()
    prefix, _, rest = reference.partition("-")
    year, _, number = rest.partition("-")
    digits = year + number
    if prefix == "TTR" and len(year) == 4 and number and digits.isascii() and digits.isdigit():
        return reference
    return ""


def is_open(case: TimetableRequest) -> bool:
    return case.status not in TIMETABLE_REQUEST_DONE_STATUSES


def as_shown(case: TimetableRequest, version: object) -> bool:
    """Whether the page that posted ``version`` showed the request as it is now."""
    try:
        return int(str(version).strip()) == case.version
    except ValueError:
        return False


def may_move(actor: str, from_status: str, to_status: str) -> bool:
    return to_status in MOVES[actor].get(from_status, frozenset())


def claim(
    scoped: QuerySet[TimetableRequest],
    case: TimetableRequest,
    *,
    actor: str,
    now: datetime,
    to_status: str | None = None,
    **changes: Any,
) -> None:
    """Claim ``case`` as it was read, and move it if ``to_status`` is given.

    The scope goes in as a subquery on the id while the claim stays on the row's own
    columns, for the reason `timetable_feedback_workflow.cas_transition` gives: PostgreSQL
    re-checks a row that changed during the wait for its lock only against the outer
    condition.
    """
    if "status" in changes:
        raise TypeError("claim takes a new status only as to_status")
    if (to_status == S.CLOSED) != bool(changes.get("close_reason")):
        raise ValueError("a move to CLOSED, and nothing else, takes a close_reason")
    if to_status is not None:
        if not may_move(actor, case.status, to_status):
            raise RequestRefused("NOT_ALLOWED")
        changes["status"] = to_status
    claimed = TimetableRequest.objects.filter(
        pk=case.pk,
        version=case.version,
        status=case.status,
        pk__in=scoped.values("pk"),
    ).update(version=F("version") + 1, updated_at=now, **changes)
    if claimed != 1:
        raise RequestRefused("CASE_CHANGED")


def _event(case: TimetableRequest, kind: str, **fields: Any) -> None:
    TimetableRequestEvent.objects.create(case=case, kind=kind, **fields)


# ---------------------------------------------------------------------------
# Sending
# ---------------------------------------------------------------------------


def _spend(budget: str, student_id: int, now: datetime) -> None:
    decision = rate_limit.consume(budget, student_id, now=now)
    if not decision.allowed:
        raise RequestRefused("RATE_LIMITED", status=429, retry_after=decision.retry_after)


def names_of(codes: Iterable[str], programme: str) -> tuple[dict[str, str], dict[str, str]]:
    """The courses' names in English and in Arabic, from the planner's own two sources.

    Both are kept: the student and the advisor may read the request in different languages.
    """
    from core.services.student_sections import arabic_term_section_course_names
    from core.services.virtual_advisor import _course_names

    wanted = {code for code in codes if code}
    return (
        _course_names(wanted, program=programme),
        arabic_term_section_course_names(wanted, program=programme),
    )


def _times(meetings: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Class times as a request keeps them."""
    return [
        {
            "day": str(m["day"]),
            "start": str(m["start"]),
            "end": str(m["end"]),
            "online": bool(m["online"]),
        }
        for m in meetings
    ]


def _identity(section: TermSection | None, code: str) -> str:
    """The physical course as CODE::NAME, or the code alone."""
    from core.services.timetable_feedback import section_course_identity

    return section_course_identity(code, section.course_name) if section is not None else code


def _still_as_shown(
    change: Mapping[str, Any], sections: Mapping[int, TermSection], student_id: int
) -> bool:
    """Whether the sections a change asks for are still that course's, open to the student, with
    the label and at the times the student saw.

    Sections are read again from the university while a student compares timetables. One that
    has moved would have the advisor register a week the student never chose.
    """
    from core.services.student_plan import joined_labels
    from core.services.student_sections import section_course_key, section_is_available_to_student
    from core.services.timetable_request_checks import slots, times_of

    asked = [sections[sid] for sid in change["to_section_ids"] if sid in sections]
    return (
        bool(asked)
        and len(asked) == len(change["to_section_ids"])
        and joined_labels(section.section for section in asked) == change["to_section"]
        # A course with a time that cannot be read was shown without times.
        and slots(times_of(asked)) == slots(change["to_meetings"])
        and all(
            section_course_key(section) == change["course_code"]
            and section_is_available_to_student(section, student_id=student_id)
            for section in asked
        )
    )


def _refuse_what_moved(
    plan: Any,
    changes: Iterable[Mapping[str, Any]],
    sections: Mapping[int, TermSection],
    year: str,
    term: str,
) -> None:
    """Refuse a change the student could not make now, naming its course.

    The planner asks what a student may take only of the courses they add. An expected course is
    to be registered as well, so the same is asked of it here.
    """
    from core.services.student_plan import missing_prerequisites

    asked = [change for change in changes if change["kind"] != Change.Kind.DROP]
    expected = {
        change["course_code"]
        for change in asked
        if change["kind"] == Change.Kind.ADD and change["course_code"] in plan.held
    }
    passed = {normalize_code(code) for code in get_student_passed_and_studying(plan.student_id)[0]}
    gaps = missing_prerequisites(
        plan.student_id, plan.program, expected, academic_year=year, term=term
    )
    for change in asked:
        code = change["course_code"]
        # A section with no label is nothing an advisor could look up in the portal.
        if not change["to_section"] or (code in expected and (code in passed or gaps[code])):
            raise RequestRefused("COURSE_NOT_OPEN", course=code)
        if not _still_as_shown(change, sections, plan.student_id):
            raise RequestRefused("SECTION_CHANGED", course=code)


def _sent_changes(
    plan: Any, chosen: Mapping[str, Any], ids: Mapping[str, tuple[int, ...]]
) -> list[dict[str, Any]]:
    """The changes to make in the portal, in the order they are listed: courses to register,
    sections to change, courses to drop. A seat is given up last."""
    from core.services.student_plan_page import held_meetings

    held_times = held_meetings(plan)
    times: dict[str, list[dict[str, Any]]] = {}
    for meeting in chosen["meetings"]:
        times.setdefault(meeting["course_code"], []).append(meeting)

    def registered(code: str) -> bool:
        # Course by course: one the registrar has can stand beside a forecast.
        return code in plan.held and plan.held[code].registered

    adds, moves = [], []
    for course in chosen["courses"]:
        code = course["course_code"]
        entry = {
            "course_code": code,
            "credits": course["credits"],
            "to_section": course["section"].strip(),
            "to_section_ids": list(ids.get(code, ())),
            "to_meetings": _times(times.get(code, [])),
        }
        if registered(code) and course["change"] == "same":
            continue
        if registered(code):
            moves.append(
                {
                    **entry,
                    "kind": Change.Kind.CHANGE,
                    "from_section": plan.held[code].section,
                    "from_meetings": _times(held_times.get(code, [])),
                }
            )
        else:
            # A forecast is not a registration, so its courses are registered like any other.
            adds.append({**entry, "kind": Change.Kind.ADD})
    drops = [
        {
            "kind": Change.Kind.DROP,
            "course_code": code,
            "credits": plan.held[code].credits,
            "from_section": plan.held[code].section,
            "from_meetings": _times(held_times.get(code, [])),
        }
        for code in chosen["dropped"]
        if registered(code)
    ]
    return [*adds, *moves, *drops]


def _facts(plan: Any, draft: Any, option: Mapping[str, Any]) -> dict[str, Any]:
    from core.services.credit_policy import MAIN_TERMS
    from core.services.student_plan_page import graduation

    outlook = graduation(plan, draft, [option], [])

    def short(forecast: Mapping[str, Any] | None) -> dict[str, Any] | None:
        if not forecast:
            return None
        return {name: forecast[name] for name in ("academic_year", "term", "terms")}

    return {
        "hours": int(option.get("credit_hours") or 0),
        "held_hours": plan.held_hours,
        # Quoted only where it is the student's limit: not in summer, and not to one whose
        # registered hours are already past it.
        "limit": plan.limit if int(draft.term) in MAIN_TERMS and plan.cap == plan.limit else None,
        "graduation": {
            "now": short(outlook["held"]),
            "with": short(outlook["options"].get(str(option.get("key") or ""))),
        },
    }


def _own(student_id: int) -> QuerySet[TimetableRequest]:
    return TimetableRequest.objects.filter(student_id=student_id)


def open_request(student_id: int, academic_year: str, term: str) -> TimetableRequest | None:
    return _own(student_id).filter(OPEN, academic_year=academic_year, term=term).first()


def latest_request(student_id: int, academic_year: str, term: str) -> TimetableRequest | None:
    """The request the planner speaks of: the open one, or else the last one sent."""
    return open_request(student_id, academic_year, term) or (
        _own(student_id)
        .filter(academic_year=academic_year, term=term)
        .order_by("-created_at")
        .first()
    )


def send(
    *,
    student_id: int,
    draft_id: object,
    option_key: object,
    draft_version: object,
    note: object = "",
    language: str = "en",
    now: datetime | None = None,
) -> TimetableRequest:
    """Send one of the timetables the student is looking at to their advisor.

    The browser names a timetable; it never describes one. The courses, the sections and what
    they change are read from the draft's stored result and compared again here, against the
    registration as it is now. Anything that moved since the page was drawn is refused, so the
    advisor is never handed a week the student did not see. Raises Http404 for a draft that is
    not the student's.
    """
    from core.services.planner_drafts import (
        forget_generation,
        generation_is_stale,
        owned_draft,
        planning_term,
    )
    from core.services.student_plan import held_rows, read_plan
    from core.services.student_plan_page import compare_options, held_meetings

    now = now or timezone.now()
    text = clean_student_text(note) if visible(str(note or "")) else ""
    draft = owned_draft(student_id, draft_id)
    year, term = str(draft.academic_year), str(draft.term)
    try:
        with transaction.atomic():
            draft = owned_draft(student_id, draft_id, lock=True)
            student = Student.objects.filter(student_id=student_id).first()
            programme = str(getattr(student, "program", "") or "").strip()
            if student is None or not switched_on_for(programme):
                raise RequestRefused("NOT_ACCEPTING")
            if registration_is_over():
                raise RequestRefused("REGISTRATION_OVER")
            already = open_request(student_id, year, term)
            if already is not None:
                raise RequestRefused("ALREADY_OPEN", reference=already.reference)
            if not draft.is_live or (year, term) != planning_term():
                # A plan of a term that is no longer planned asks for nothing any more.
                raise RequestRefused("PLAN_EXPIRED", status=410)
            if draft_version != draft.version or not draft.has_current_generation:
                raise RequestRefused("PLAN_CHANGED")
            rows = held_rows(student_id, year, term)
            if generation_is_stale(draft, baseline=rows):
                raise RequestRefused("REGISTRATION_CHANGED")
            plan = read_plan(draft, rows=rows)
            option = next(
                (o for o in draft.alternatives or [] if str(o.get("key") or "") == str(option_key)),
                None,
            )
            if option is None:
                raise RequestRefused("PLAN_CHANGED")
            compared = compare_options(plan, [option], {}, {"options": {}})
            if not compared:
                raise RequestRefused("NOTHING_CHANGES")
            chosen = compared[0]
            placed = {course["course_code"] for course in chosen["courses"]}
            for refusal in plan.refused:
                if refusal.code in placed:
                    raise RequestRefused("COURSE_NOT_OPEN", course=refusal.code)

            # The sections of a course that stays are the ones it is held in now.
            ids = {code: plan.held[code].section_ids for code in placed if code in plan.held}
            for course in option.get("courses") or []:
                if course.get("source") != "current" and course.get("term_section_id") is not None:
                    code = normalize_code(course.get("course_code") or "")
                    ids[code] = (int(course["term_section_id"]),)
            changes = _sent_changes(plan, chosen, ids)
            if not changes:
                # Only forecast courses were taken out, and there is nothing to undo in the portal.
                raise RequestRefused("NOTHING_CHANGES")
            dropped_ids = {
                sid
                for change in changes
                if change["kind"] == Change.Kind.DROP
                for sid in plan.held[change["course_code"]].section_ids
            }
            sections = {
                section.pk: section
                for section in real_sections.of_term(year, term)
                .filter(pk__in={sid for own in ids.values() for sid in own} | dropped_ids)
                .prefetch_related("meetings")
            }
            _refuse_what_moved(plan, changes, sections, year, term)

            _spend(rate_limit.TIMETABLE_REQUEST, student_id, now)
            _spend(rate_limit.TIMETABLE_REQUEST_DAILY, student_id, now)
            _replace_finished(student_id, year, term, now)
            names, names_ar = names_of(placed | set(plan.held), programme)
            held_times = held_meetings(plan)
            case = TimetableRequest.objects.create(
                student_id=student_id,
                academic_year=year,
                term=term,
                routed_advisor_id=str(student.advisor_id or "").strip(),
                program_at_submission=programme,
                submitted_language=language,
                held_kind=plan.held_kind,
                asked={
                    "courses": [
                        {
                            "code": course["course_code"],
                            "name": names.get(course["course_code"], ""),
                            "name_ar": names_ar.get(course["course_code"], ""),
                            "credits": course["credits"],
                            "section": course["section"],
                            "change": course["change"],
                        }
                        for course in chosen["courses"]
                    ],
                    "meetings": [
                        {"code": m["course_code"], **_times([m])[0]} for m in chosen["meetings"]
                    ],
                },
                held={
                    "courses": [
                        {
                            "code": code,
                            "name": names.get(code) or course.name,
                            "name_ar": names_ar.get(code, ""),
                            "credits": course.credits,
                            "section": course.section,
                            "registered": course.registered,
                        }
                        for code, course in plan.held.items()
                    ],
                    "meetings": [
                        {"code": code, **time}
                        for code, own in held_times.items()
                        for time in _times(own)
                    ],
                },
                facts=_facts(plan, draft, option),
                last_student_activity_at=now,
            )
            TimetableRequestChange.objects.bulk_create(
                [
                    TimetableRequestChange(
                        case=case,
                        position=position,
                        course_name=names.get(change["course_code"])
                        or (
                            plan.held[change["course_code"]].name
                            if change["course_code"] in plan.held
                            else ""
                        ),
                        course_name_ar=names_ar.get(change["course_code"], ""),
                        course_identity=_identity(
                            next(
                                (
                                    sections[sid]
                                    for sid in change.get("to_section_ids")
                                    or plan.held[change["course_code"]].section_ids
                                    if sid in sections
                                ),
                                None,
                            ),
                            change["course_code"],
                        ),
                        **change,
                    )
                    for position, change in enumerate(changes, start=1)
                ]
            )
            if text:
                _student_message(case, text)
            _event(case, Event.SUBMITTED, to_value=S.SUBMITTED)
            return case
    except RequestRefused as refused:
        if refused.code in _OUTDATED:
            # The planner shows a stored result until a choice or the registration changes.
            forget_generation(draft)
        raise
    except IntegrityError:
        # Two presses at once: the constraint lets one in. The other is told so.
        already = open_request(student_id, year, term)
        if already is None:
            raise
        raise RequestRefused("ALREADY_OPEN", reference=already.reference) from None


def _replace_finished(student_id: int, year: str, term: str, now: datetime) -> None:
    """Close what this timetable takes the place of: finished requests nobody confirmed."""
    for case in _own(student_id).filter(academic_year=year, term=term, status=S.FINISHED):
        claim(
            _own(student_id),
            case,
            actor=STUDENT,
            now=now,
            to_status=S.CLOSED,
            close_reason=TimetableRequest.CloseReason.REPLACED,
            closed_at=now,
        )
        _event(case, Event.REPLACED, from_value=S.FINISHED, to_value=S.CLOSED)


# ---------------------------------------------------------------------------
# The two weeks of a request
# ---------------------------------------------------------------------------


def week_after(
    case: TimetableRequest, changes: Iterable[TimetableRequestChange]
) -> dict[str, list[dict[str, Any]]]:
    """The student's week with the changes that were made, and without the others.

    The week asked for, except that a course that could not be registered is not in it, one
    whose section could not be changed is in the section it had, and one that could not be
    dropped is still there.
    """
    refused = {
        change.course_code: change
        for change in changes
        if change.told_answer == Change.Answer.NOT_POSSIBLE
    }
    held = {course["code"]: course for course in (case.held or {}).get("courses", [])}
    back = {
        code for code, change in refused.items() if change.kind != Change.Kind.ADD and code in held
    }
    asked = case.asked or {}
    return {
        "courses": [
            *(c for c in asked.get("courses", []) if c["code"] not in refused),
            *({**held[code], "change": "same"} for code in held if code in back),
        ],
        "meetings": [
            *(m for m in asked.get("meetings", []) if m["code"] not in refused),
            *(m for m in (case.held or {}).get("meetings", []) if m["code"] in back),
        ],
    }


# ---------------------------------------------------------------------------
# The student's side of a request that was sent
# ---------------------------------------------------------------------------


def _own_case(student_id: int, reference: object) -> TimetableRequest:
    """The student's request by its reference, under its row lock."""
    wanted = request_reference(reference)
    case = _own(student_id).select_for_update().filter(reference=wanted).first() if wanted else None
    if case is None:
        raise RequestRefused("CASE_NOT_FOUND", status=404)
    return case


def _student_message(case: TimetableRequest, body: str) -> uuid.UUID:
    return TimetableRequestMessage.objects.create(
        case=case,
        audience=TimetableRequestMessage.Audience.STUDENT_VISIBLE,
        author_kind=TimetableRequestMessage.AuthorKind.STUDENT,
        body=body,
    ).pk


def reopen_until(case: TimetableRequest) -> datetime:
    """The last moment a finished request can still be said to be wrong."""
    return (case.finished_at or case.updated_at) + timedelta(
        days=settings.TIMETABLE_REQUESTS_REOPEN_DAYS
    )


def _check_withdraw(case: TimetableRequest, now: datetime) -> None:
    if not may_move(STUDENT, case.status, S.WITHDRAWN):
        raise RequestRefused("ALREADY_STARTED" if is_open(case) else "NOT_ALLOWED")
    # Asked a question after some changes were made: those are in the portal already.
    if case.changes.filter(answer=Change.Answer.DONE).exists():
        raise RequestRefused("ALREADY_STARTED")


def _check_reply(case: TimetableRequest, now: datetime) -> None:
    if case.status != S.NEEDS_INFORMATION:
        raise RequestRefused("NOT_ALLOWED")


def _check_follow_up(case: TimetableRequest, now: datetime) -> None:
    if case.status not in FOLLOW_UP_STATUSES:
        raise RequestRefused("NOT_ALLOWED")
    if case.events.filter(kind=Event.STUDENT_FOLLOWUP).count() >= MAX_FOLLOW_UPS:
        raise RequestRefused("TOO_MANY_FOLLOW_UPS")


def _check_confirm(case: TimetableRequest, now: datetime) -> None:
    if case.status != S.FINISHED:
        raise RequestRefused("NOT_ALLOWED")


def _check_reopen(case: TimetableRequest, now: datetime) -> None:
    if case.status != S.FINISHED:
        raise RequestRefused("NOT_ALLOWED")
    if now > reopen_until(case):
        raise RequestRefused("REOPEN_WINDOW_PASSED")
    # Another request of the term is being worked on; two open ones are not possible.
    if open_request(case.student_id, case.academic_year, case.term) is not None:
        raise RequestRefused("NOT_ALLOWED")


_CHECKS: Mapping[str, Callable[[TimetableRequest, datetime], None]] = {
    "withdraw": _check_withdraw,
    "reply": _check_reply,
    "follow_up": _check_follow_up,
    "confirm": _check_confirm,
    "reopen": _check_reopen,
}


def student_refusal(
    case: TimetableRequest, action: str, *, now: datetime | None = None
) -> RequestRefused | None:
    """Why the student's ``action`` would be refused now, or None: the very check the action
    makes under its lock, so a page offers only what would be taken."""
    try:
        _CHECKS[action](case, now or timezone.now())
    except RequestRefused as refused:
        return refused
    return None


def _taken_already(case: TimetableRequest, kind: str, text: str, now: datetime) -> bool:
    """Whether this press was taken a moment ago. A double click posts a form twice, and the
    student reads only what the second is answered with: it must not say that nothing was done,
    or put their words down again."""
    if kind == Event.WITHDRAWN:
        return case.status == S.WITHDRAWN
    if kind == Event.CONFIRMED:
        return case.close_reason == TimetableRequest.CloseReason.CONFIRMED
    # The same words are meant anew once staff have asked or answered something since.
    last = case.events.filter(kind__in=_SAID).order_by("-created_at", "-id").first()
    if last is None or last.kind != kind:
        return False
    if kind == Event.STUDENT_FOLLOWUP and now - last.created_at > SAME_PRESS:
        return False
    return case.messages.filter(pk=last.message_id, body=text).exists()


def _act(
    student_id: int,
    reference: object,
    action: str,
    now: datetime,
    *,
    kind: str,
    to_status: str | Callable[[TimetableRequest], str] | None = None,
    text: str = "",
    version: object = None,
    also: Callable[[TimetableRequest], dict[str, Any]] | None = None,
    **changes: Any,
) -> TimetableRequest:
    """One write by the student: spend, lock, check, claim, record. ``version`` is the one the
    page showed, for what is said of the answers. ``also`` gives the changes that depend on the
    request as it is under its lock."""
    _spend(rate_limit.TIMETABLE_REQUEST_REPLY, student_id, now)
    with transaction.atomic():
        case = _own_case(student_id, reference)
        if _taken_already(case, kind, text, now):
            return case
        _CHECKS[action](case, now)
        if action in _OF_THE_ANSWERS and not as_shown(case, version):
            raise RequestRefused("ANSWERS_CHANGED")
        before = case.status
        if callable(to_status):
            to_status = to_status(case)
        if also is not None:
            changes.update(also(case))
        claim(
            _own(student_id),
            case,
            actor=STUDENT,
            now=now,
            to_status=to_status,
            last_student_activity_at=now,
            **changes,
        )
        message_id = _student_message(case, text) if text else None
        _event(
            case,
            kind,
            message_id=message_id,
            from_value=before if to_status else "",
            to_value=to_status or "",
        )
    return case


def withdraw(
    *, student_id: int, reference: object, now: datetime | None = None
) -> TimetableRequest:
    """Take the request back before the advisor has begun."""
    now = now or timezone.now()
    return _act(
        student_id,
        reference,
        "withdraw",
        now,
        kind=Event.WITHDRAWN,
        to_status=S.WITHDRAWN,
        closed_at=now,
    )


def reply(
    *, student_id: int, reference: object, body: object, now: datetime | None = None
) -> TimetableRequest:
    """Answer a question. The request goes on where it was: at the department when it is with
    them, and otherwise with the advisor."""
    text = clean_student_text(body)
    return _act(
        student_id,
        reference,
        "reply",
        now or timezone.now(),
        kind=Event.STUDENT_REPLY,
        to_status=lambda case: S.FORWARDED if case.forwarded_at else S.IN_REVIEW,
        text=text,
    )


def follow_up(
    *, student_id: int, reference: object, body: object, now: datetime | None = None
) -> TimetableRequest:
    """Tell the advisor something while they work on it, without being asked."""
    text = clean_student_text(body)
    return _act(
        student_id,
        reference,
        "follow_up",
        now or timezone.now(),
        kind=Event.STUDENT_FOLLOWUP,
        text=text,
    )


def confirm(
    *, student_id: int, reference: object, version: object, now: datetime | None = None
) -> TimetableRequest:
    """The student looked in the portal and the changes are there: the ones of the page they
    pressed, which showed the request at ``version``."""
    now = now or timezone.now()
    return _act(
        student_id,
        reference,
        "confirm",
        now,
        version=version,
        kind=Event.CONFIRMED,
        to_status=S.CLOSED,
        close_reason=TimetableRequest.CloseReason.CONFIRMED,
        closed_at=now,
    )


def reopen(
    *,
    student_id: int,
    reference: object,
    version: object,
    body: object,
    now: datetime | None = None,
) -> TimetableRequest:
    """The student looked in the portal and something is not as they were told by the page at
    ``version``. The same request, under the same number, goes to the top of the advisor's
    list."""
    now = now or timezone.now()
    text = clean_student_text(body)
    return _act(
        student_id,
        reference,
        "reopen",
        now,
        version=version,
        kind=Event.REOPENED,
        to_status=S.IN_REVIEW,
        text=text,
        reopened_at=now,
        # The advisor is who the student deals with, whoever finished it: one the department
        # took up by itself is nobody's now, and so the advisor's.
        forwarded_at=None,
        also=lambda case: (
            {} if case.handled_advisor_id else {"handled_by": None, "handled_by_username": ""}
        ),
    )


# ---------------------------------------------------------------------------
# What the student has not seen
# ---------------------------------------------------------------------------


def unread_q() -> Q:
    """Requests where something the student may read appeared after they last looked."""
    return Q(last_student_visible_at__isnull=False) & (
        Q(student_seen_at__isnull=True) | Q(last_student_visible_at__gt=F("student_seen_at"))
    )


def has_unread(case: TimetableRequest) -> bool:
    """`unread_q` for a request already read."""
    shown, seen = case.last_student_visible_at, case.student_seen_at
    return shown is not None and (seen is None or shown > seen)


def mark_seen(case: TimetableRequest) -> None:
    """Record that the student saw ``case`` as it was read: the moment it shows, never the
    clock, so a write that lands while the page renders stays unread. Not a claim."""
    shown = case.last_student_visible_at
    if shown is None:
        return
    TimetableRequest.objects.filter(pk=case.pk).filter(
        Q(student_seen_at__isnull=True) | Q(student_seen_at__lt=shown)
    ).update(student_seen_at=shown)


def unread_count(student_id: object) -> int:
    if student_id is None:
        return 0
    return TimetableRequest.objects.filter(student_id=student_id).filter(unread_q()).count()


__all__ = [
    "FOLLOW_UP_STATUSES",
    "MAX_FOLLOW_UPS",
    "OPEN",
    "RequestRefused",
    "SAME_PRESS",
    "STAFF",
    "STUDENT",
    "STUDENT_TEXT_MAX_CHARS",
    "WorkflowRefused",
    "accepting_for",
    "accepting_from",
    "as_shown",
    "claim",
    "confirm",
    "enabled",
    "follow_up",
    "has_unread",
    "is_open",
    "latest_request",
    "mark_seen",
    "may_move",
    "open_request",
    "reopen",
    "reopen_until",
    "reply",
    "request_reference",
    "send",
    "student_refusal",
    "student_visible_at",
    "unread_count",
    "unread_q",
    "week_after",
    "withdraw",
]
