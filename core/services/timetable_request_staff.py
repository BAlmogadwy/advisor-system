"""The staff side of timetable requests: who sees one, and what they do with it.

WHO SEES A REQUEST. Whoever may open the student's record, read live as for feedback
(`timetable_feedback_staff`): an ADVISOR the students whose advisor id is theirs, a
GENERAL_ACADEMIC_ADVISOR (the head of a department) the students of their programmes, a
SUPER_ADMIN everyone's. A student who moves to another advisor takes their request along. A
student whose advisor id no account holds has nobody to answer them, so theirs is the
department's from the start. Reading and acting are one scope: a request outside it is not
found.

WORKING ON ONE. The changes are made in the university portal, by hand, and marked here one by
one. The marks are saved as they are made, so a page left half way is not lost, and the first
one begins the request. The student is told nothing by a mark: only finishing copies the
answers to where their page reads them (``told_answer``), all at once. Finished answers can be
opened again and changed until the student has closed the request.

The advisor stays the person the student deals with. Passing a request to the department does
not change who handles it, and it comes back with the department's words, or when the advisor
asks the student something about it.

NO REQUEST WAITS ON NOBODY. Whoever acts first on a request handles it, and it waits on them. An
advisor who can no longer open it has let it go: it then stands where a new one would. What the
department took up waits on the department, on every account in charge of the student's programme,
so a change of head loses nothing. Given back by the department, or sent back by the student, it
is the advisor's again.

EVERY WRITE locks the request through the scope, refuses one that changed since the page showed
it (the version the page posted) before it looks at anything else, checks its rule, and claims
it. Each rule is one function, which the page asks too, so a page offers only what would be
taken. Nothing here writes a registration, a section or a timetable.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from datetime import datetime
from typing import Any

from django.db import transaction
from django.db.models import Case, Exists, IntegerField, OuterRef, Q, QuerySet, Value, When
from django.utils import timezone

from core.models import (
    TIMETABLE_REQUEST_DONE_STATUSES,
    Student,
    TimetableRequest,
    TimetableRequestChange,
    TimetableRequestEvent,
    TimetableRequestMessage,
)
from core.services import timetable_request as requests
from core.services.access.catalogue import REQUESTS_ANSWER, REQUESTS_VIEW
from core.services.rbac import ROLE_ADVISOR
from core.services.timetable_feedback_staff import (
    STAFF_TEXT_MAX_CHARS,
    VIEW_EVENT_EVERY,
    Staff,
    active_advisor_ids,
    bare,
    check_may_act,
    clean_staff_text,
    of_students,
    staff_of,
    students_advised_by,
    students_in,
    why_nothing_is_visible,
)
from core.services.timetable_feedback_workflow import WorkflowRefused, student_visible_at, visible
from core.services.timetable_request import RequestRefused

S = TimetableRequest.Status
Change = TimetableRequestChange
Answer = TimetableRequestChange.Answer
Reason = TimetableRequestChange.Reason
Event = TimetableRequestEvent.Kind
Message = TimetableRequestMessage

#: The answers a page posts: a change's id, its answer and its reason. '' is not marked yet.
Marks = Mapping[str, tuple[str, str]]

#: Statuses in which the next step is the advisor's.
WAITING_ON_STAFF = (S.SUBMITTED, S.IN_REVIEW)
#: What puts a request into other hands than before, or into the same ones afresh.
CAME_OVER = (
    Event.SUBMITTED,
    Event.FORWARDED,
    Event.GIVEN_BACK,
    Event.STUDENT_REPLY,
    Event.REOPENED,
)


# ---------------------------------------------------------------------------
# Who sees what
# ---------------------------------------------------------------------------


def visible_to(staff: Staff | None) -> QuerySet[TimetableRequest]:
    """The requests ``staff`` may open and act on, as a queryset, never a filter applied to
    rows already fetched."""
    cases = TimetableRequest.objects.all()
    if staff is None:
        return cases.none()
    if staff.access is not None:
        return cases.filter(of_students(staff.access.students(REQUESTS_VIEW, spelt=bare)))
    if staff.programmes is None:
        return cases
    if staff.is_department:
        return cases.filter(student_id__in=students_in(staff.programmes).values("student_id"))
    if staff.role == ROLE_ADVISOR and staff.advisor_id:
        return cases.filter(
            student_id__in=students_advised_by(staff.advisor_id).values("student_id")
        )
    return cases.none()


def in_area(staff: Staff) -> QuerySet[TimetableRequest]:
    """The requests ``staff`` sees through the programmes they are in charge of, and not as
    somebody's advisor."""
    if staff.access is None:
        return visible_to(staff) if staff.is_department else TimetableRequest.objects.none()
    students = staff.access.students(REQUESTS_VIEW, in_area=True, spelt=bare)
    return TimetableRequest.objects.filter(of_students(students))


def _routed_students() -> QuerySet[Student]:
    """Students some active advisor account can see."""
    return Student.objects.annotate(live_advisor=bare("advisor_id")).filter(
        live_advisor__in=active_advisor_ids()
    )


def advisor_can_see(student_id: object) -> bool:
    """Whether what this student sends reaches an advisor. If not, the department answers."""
    return _routed_students().filter(student_id=student_id).exists()


def unrouted_q() -> Q:
    """Requests no advisor account can see: the student's advisor id is held by no active
    account (a raw name, a blank, or no student row at all)."""
    return ~Q(student_id__in=_routed_students().values("student_id"))


def handler_gone_q() -> Q:
    """Requests whose handler can no longer act on them: the account is switched off, or it was
    the advisor's and its id is no longer the student's advisor, or no longer that of any
    advisor account. They count as nobody's, or they would wait on nobody."""
    still_theirs = Exists(
        Student.objects.annotate(live_advisor=bare("advisor_id")).filter(
            student_id=OuterRef("student_id"), live_advisor=OuterRef("handled_advisor_id")
        )
    )
    return Q(handled_by__is_active=False) | (
        ~Q(handled_advisor_id="")
        & (~Q(still_theirs) | ~Q(handled_advisor_id__in=active_advisor_ids()))
    )


#: Requests the department took up itself. Only an advisor's handling carries an advisor id.
TAKEN_UP_BY_DEPARTMENT = Q(handled_by__isnull=False, handled_advisor_id="")


def _free_q() -> Q:
    """Requests nobody handles, or nobody who still can."""
    return Q(handled_by__isnull=True) | handler_gone_q()


def _departments_own_q() -> Q:
    """Requests that are the department's without having been passed to it: those one of its
    accounts took up, and the free ones no advisor can see."""
    return (TAKEN_UP_BY_DEPARTMENT & Q(handled_by__is_active=True)) | (_free_q() & unrouted_q())


def with_department(cases: Iterable[TimetableRequest]) -> set[Any]:
    """The ids of those of ``cases`` the department works on, for the words that say who has a
    request. One that waits on the student counts by where their reply goes."""
    return set(
        TimetableRequest.objects.filter(pk__in=[case.pk for case in cases])
        .filter(Q(forwarded_at__isnull=False) | _departments_own_q())
        .values_list("pk", flat=True)
    )


def needs_action_q(staff: Staff) -> Q:
    """The requests waiting on ``staff``: the list's first tab and the sidebar's count.

    An advisor: their students' requests, unless the department took one up itself. The
    department: those passed to it, those it took up, whichever of its accounts did, and those
    with no advisor to see them. One person in both places: either.
    """
    waiting = Q(status__in=WAITING_ON_STAFF)
    for_department = Q(status=S.FORWARDED) | (waiting & _departments_own_q())
    for_advisor = waiting & (_free_q() | Q(handled_advisor_id=staff.advisor_id))
    if staff.access is None:
        return for_department if staff.is_department else for_advisor
    in_area = staff.access.students(REQUESTS_ANSWER, in_area=True)
    found = of_students(in_area) & for_department
    if staff.advisor_id:
        found |= of_students(Q(advisor_id=staff.advisor_id)) & for_advisor
    return found


def waits_on(staff: Staff, case: TimetableRequest) -> bool:
    """Whether the next step of ``case`` is ``staff``'s."""
    return TimetableRequest.objects.filter(pk=case.pk).filter(needs_action_q(staff)).exists()


#: The tabs of an advisor's list, in order.
TABS = ("action", "others", "finished", "all")
#: Of somebody in charge of programmes, "open" is the first two together: what the page that adds
#: the requests up counts, and what its links open.
DEPARTMENT_TABS = ("action", "others", "open", "finished", "all")
#: Nothing ever waits on somebody who only reads.
READER_TABS = ("open", "finished", "all")
#: Of requests that are not finished.
OPEN_TABS = frozenset({"action", "others", "open"})


def tabs_of(staff: Staff) -> tuple[str, ...]:
    """The tabs of ``staff``'s list. It opens on the first."""
    if not staff.may_act:
        return READER_TABS
    return DEPARTMENT_TABS if staff.sees_department else TABS


def in_tab(staff: Staff, tab: str) -> QuerySet[TimetableRequest]:
    """The requests of one tab, in its order; an unknown tab is what waits on ``staff``."""
    cases = visible_to(staff)
    if tab == "all":
        return cases.order_by("-created_at", "-reference")
    if tab == "finished":
        return cases.filter(status__in=TIMETABLE_REQUEST_DONE_STATUSES).order_by(
            "-updated_at", "-reference"
        )
    mine = cases.filter(needs_action_q(staff))
    if tab == "open":
        cases = cases.filter(requests.OPEN)
    elif tab == "others":
        # Through the ids: a NOT over conditions with empty columns would lose rows.
        cases = cases.filter(requests.OPEN).exclude(pk__in=mine.values("pk"))
    else:
        cases = mine
    # What a student sent back comes first, then whoever has waited longest.
    sent_back = Case(
        When(reopened_at__isnull=False, then=Value(0)),
        default=Value(1),
        output_field=IntegerField(),
    )
    return cases.annotate(sent_back=sent_back).order_by("sent_back", "created_at", "reference")


def action_count(staff: Staff | None) -> int:
    """How many requests wait on ``staff``: one COUNT."""
    if staff is None:
        return 0
    return visible_to(staff).filter(needs_action_q(staff)).count()


def next_waiting(staff: Staff, but: TimetableRequest) -> str:
    """The reference of the next request waiting on ``staff``, other than ``but``, or ''."""
    return (
        in_tab(staff, "action").exclude(pk=but.pk).values_list("reference", flat=True).first() or ""
    )


# ---------------------------------------------------------------------------
# The rules, each one function
# ---------------------------------------------------------------------------


def _check_mark(staff: Staff, case: TimetableRequest) -> None:
    if not requests.is_open(case):
        raise RequestRefused("NOT_ALLOWED")


def _check_move(to_status: str) -> Callable[[Staff, TimetableRequest], None]:
    def check(staff: Staff, case: TimetableRequest) -> None:
        if not requests.may_move(requests.STAFF, case.status, to_status):
            raise RequestRefused("NOT_ALLOWED")

    return check


def _check_forward(staff: Staff, case: TimetableRequest) -> None:
    if staff.has_department_powers(case):
        # It is already with them.
        raise RequestRefused("NOT_ALLOWED")
    _check_move(S.FORWARDED)(staff, case)


def _check_give_back(staff: Staff, case: TimetableRequest) -> None:
    if not staff.has_department_powers(case) or case.status != S.FORWARDED:
        raise RequestRefused("NOT_ALLOWED")


def _check_change(staff: Staff, case: TimetableRequest) -> None:
    if case.status != S.FINISHED:
        raise RequestRefused("NOT_ALLOWED")


_CHECKS: Mapping[str, Callable[[Staff, TimetableRequest], None]] = {
    "save": _check_mark,
    "ask": _check_move(S.NEEDS_INFORMATION),
    "finish": _check_move(S.FINISHED),
    "forward": _check_forward,
    "give_back": _check_give_back,
    "change": _check_change,
}
#: Every action a request page may offer, by name.
STAFF_ACTIONS = tuple(_CHECKS)


def offered(staff: Staff, case: TimetableRequest) -> dict[str, bool]:
    """Which actions would be taken now: the very checks the actions make under their lock."""
    found = {}
    for action, check in _CHECKS.items():
        try:
            check_may_act(staff, case)
            check(staff, case)
        except WorkflowRefused:
            found[action] = False
        else:
            found[action] = True
    return found


# ---------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------


def _locked(
    staff: Staff, reference: object, version: object, action: str
) -> tuple[TimetableRequest, Staff]:
    """The request by its reference, under its row lock, through ``staff``'s scope, as the
    page that sent this showed it; and ``staff`` in the capacity they act in on it."""
    wanted = requests.request_reference(reference)
    case = (
        visible_to(staff).select_for_update(of=("self",)).filter(reference=wanted).first()
        if wanted
        else None
    )
    if case is None:
        raise RequestRefused("CASE_NOT_FOUND", status=404)
    if not requests.as_shown(case, version):
        raise RequestRefused("CASE_CHANGED")
    check_may_act(staff, case)
    _CHECKS[action](staff, case)
    return case, staff.on(case)


def _handled_by(staff: Staff | None) -> dict[str, Any]:
    """The columns that say who handles a request; None is nobody."""
    return {
        "handled_by": staff.user if staff else None,
        "handled_by_username": staff.username if staff else "",
        "handled_advisor_id": staff.advisor_id if staff and staff.role == ROLE_ADVISOR else "",
    }


def _has_advisor(case: TimetableRequest) -> bool:
    """Whether an advisor handles the request, and can still open it."""
    return (
        case.handled_by_id is not None
        and case.handled_advisor_id != ""
        and not TimetableRequest.objects.filter(pk=case.pk).filter(handler_gone_q()).exists()
    )


def reply_goes_to_advisor(staff: Staff, case: TimetableRequest) -> bool:
    """Whether a question ``staff`` asks now is answered to the advisor: the department's, about
    a request an advisor has. They are told, because it will not wait on them."""
    return staff.is_department and case.forwarded_at is None and _has_advisor(case)


def _claim(
    staff: Staff,
    case: TimetableRequest,
    now: datetime,
    *,
    to_status: str | None = None,
    handler: Mapping[str, Any] | None = None,
    **changes: Any,
) -> None:
    """Claim the request for a staff write.

    Whoever acts on one that is nobody's becomes its handler. An advisor's stays theirs, and one
    the department took up stays the department's, in the name of the one there who acted last,
    until the advisor asks the student about it. ``handler`` is for a write that decides this
    itself.
    """
    if handler is None and not _has_advisor(case):
        taken_up = (
            TimetableRequest.objects.filter(pk=case.pk)
            .filter(TAKEN_UP_BY_DEPARTMENT, handled_by__is_active=True)
            .exists()
        )
        if staff.is_department or not taken_up:
            handler = _handled_by(staff)
    changes.update(handler or {})
    requests.claim(
        visible_to(staff),
        case,
        actor=requests.STAFF,
        now=now,
        to_status=to_status,
        first_staff_action_at=case.first_staff_action_at or now,
        last_staff_action_at=now,
        **changes,
    )


def _event(case: TimetableRequest, staff: Staff, kind: str, **fields: Any) -> None:
    TimetableRequestEvent.objects.create(
        case=case,
        kind=kind,
        actor=staff.user,
        actor_username=staff.username,
        actor_label=staff.label,
        **fields,
    )


def _message(
    case: TimetableRequest, staff: Staff, *, audience: str, body: str
) -> TimetableRequestMessage:
    advisor_id = (
        Student.objects.filter(student_id=case.student_id)
        .values_list("advisor_id", flat=True)
        .first()
    )
    is_theirs = bool(staff.advisor_id) and staff.advisor_id == str(advisor_id or "").strip()
    return TimetableRequestMessage.objects.create(
        case=case,
        audience=audience,
        # The student reads "your academic advisor" only from the advisor they have now.
        author_kind=Message.AuthorKind.ADVISOR if is_theirs else Message.AuthorKind.DEPARTMENT,
        author=staff.user,
        author_username=staff.username,
        author_label=staff.label,
        body=body,
    )


def _wanted(change: TimetableRequestChange, marks: Marks) -> tuple[str, str]:
    """The mark the page posted for a change, or the one it has when it posted none."""
    answer, reason = marks.get(str(change.pk), (change.answer, change.answer_reason))
    if answer not in {"", *Answer.values}:
        raise RequestRefused("ANSWER_UNKNOWN", status=400, course=change.course_code)
    if answer != Answer.NOT_POSSIBLE:
        return answer, ""
    if reason not in {"", *Reason.values}:
        raise RequestRefused("ANSWER_UNKNOWN", status=400, course=change.course_code)
    return answer, reason


def _mark(
    case: TimetableRequest,
    staff: Staff,
    changes: Iterable[TimetableRequestChange],
    marks: Marks,
    now: datetime,
) -> None:
    """Write the marks that differ, each with its line in the history."""
    for change in changes:
        wanted = _wanted(change, marks)
        before = (change.answer, change.answer_reason)
        if wanted == before:
            continue
        change.answer, change.answer_reason = wanted
        change.answered_at = now if change.answer else None
        change.answered_by_username = staff.username if change.answer else ""
        change.save(
            update_fields=["answer", "answer_reason", "answered_at", "answered_by_username"]
        )
        _event(
            case,
            staff,
            Event.ANSWERED,
            change_id=change.pk,
            from_value=":".join(filter(None, before)),
            to_value=":".join(filter(None, wanted)),
        )


def save(
    staff: Staff,
    reference: object,
    *,
    version: object,
    marks: Marks,
    now: datetime | None = None,
) -> TimetableRequest:
    """Keep the marks as they are now. The first one begins the request."""
    now = now or timezone.now()
    with transaction.atomic():
        case, staff = _locked(staff, reference, version, "save")
        changes = list(case.changes.all())
        if all(_wanted(c, marks) == (c.answer, c.answer_reason) for c in changes):
            return case
        before = case.status
        _claim(staff, case, now, to_status=S.IN_REVIEW if before == S.SUBMITTED else None)
        _mark(case, staff, changes, marks, now)
    case.refresh_from_db()
    return case


def ask(
    staff: Staff,
    reference: object,
    *,
    version: object,
    marks: Marks,
    message: object,
    now: datetime | None = None,
) -> TimetableRequest:
    """Ask the student something. The reply goes to the department while the request is with
    them, and otherwise to the advisor. An advisor who asks about one they passed on, or one the
    department took up, has it from then on: or the answer would go to somebody who did not
    ask."""
    now = now or timezone.now()
    with transaction.atomic():
        case, staff = _locked(staff, reference, version, "ask")
        text = clean_staff_text(message)
        before = case.status
        _claim(
            staff,
            case,
            now,
            to_status=S.NEEDS_INFORMATION,
            last_student_visible_at=student_visible_at(now),
            **(
                {} if staff.is_department else {"forwarded_at": None, "handler": _handled_by(staff)}
            ),
        )
        _mark(case, staff, case.changes.all(), marks, now)
        sent = _message(case, staff, audience=Message.Audience.STUDENT_VISIBLE, body=text)
        _event(
            case,
            staff,
            Event.STAFF_MESSAGE,
            message_id=sent.pk,
            from_value=before,
            to_value=S.NEEDS_INFORMATION,
        )
    case.refresh_from_db()
    return case


def finish(
    staff: Staff,
    reference: object,
    *,
    version: object,
    marks: Marks,
    message: object = "",
    now: datetime | None = None,
) -> TimetableRequest:
    """Tell the student the answer to every change, all at once."""
    now = now or timezone.now()
    with transaction.atomic():
        case, staff = _locked(staff, reference, version, "finish")
        text = clean_staff_text(message) if visible(str(message or "")) else ""
        changes = list(case.changes.all())
        for change in changes:
            answer, reason = _wanted(change, marks)
            if not answer:
                raise RequestRefused("NOT_ALL_MARKED", status=400, course=change.course_code)
            if answer == Answer.NOT_POSSIBLE and not reason:
                raise RequestRefused("REASON_REQUIRED", status=400, course=change.course_code)
            if reason == Reason.OTHER and not text:
                # The student is told to look for the reason in the message.
                raise RequestRefused("MESSAGE_REQUIRED", status=400, course=change.course_code)
        before = case.status
        _claim(
            staff,
            case,
            now,
            to_status=S.FINISHED,
            finished_at=now,
            forwarded_at=None,
            reopened_at=None,
            last_student_visible_at=student_visible_at(now),
        )
        _mark(case, staff, changes, marks, now)
        for change in changes:
            change.told_answer, change.told_reason = change.answer, change.answer_reason
            change.save(update_fields=["told_answer", "told_reason"])
        sent = (
            _message(case, staff, audience=Message.Audience.STUDENT_VISIBLE, body=text)
            if text
            else None
        )
        _event(
            case,
            staff,
            Event.FINISHED,
            message_id=sent.pk if sent else None,
            from_value=before,
            to_value=S.FINISHED,
        )
    case.refresh_from_db()
    return case


def _hand_over(
    staff: Staff,
    reference: object,
    action: str,
    *,
    version: object,
    marks: Marks,
    note: object,
    now: datetime,
    to_status: str,
    kind: str,
    forwarded_at: datetime | None,
) -> TimetableRequest:
    """Move the request between the advisor and the department, with a note only staff read."""
    with transaction.atomic():
        case, staff = _locked(staff, reference, version, action)
        text = clean_staff_text(note)
        before = case.status
        # Given back, it is the advisor's who passed it on, or else that of whoever advises the
        # student now: never the department's own.
        nobody = kind == Event.GIVEN_BACK and not _has_advisor(case)
        _claim(
            staff,
            case,
            now,
            to_status=to_status,
            handler=_handled_by(None) if nobody else None,
            forwarded_at=forwarded_at,
        )
        _mark(case, staff, case.changes.all(), marks, now)
        written = _message(case, staff, audience=Message.Audience.INTERNAL, body=text)
        _event(case, staff, kind, message_id=written.pk, from_value=before, to_value=to_status)
    case.refresh_from_db()
    return case


def forward(
    staff: Staff,
    reference: object,
    *,
    version: object,
    marks: Marks,
    note: object,
    now: datetime | None = None,
) -> TimetableRequest:
    """Pass the request to the department: a section that is full, say, and should not be."""
    now = now or timezone.now()
    return _hand_over(
        staff,
        reference,
        "forward",
        version=version,
        marks=marks,
        note=note,
        now=now,
        to_status=S.FORWARDED,
        kind=Event.FORWARDED,
        forwarded_at=now,
    )


def give_back(
    staff: Staff,
    reference: object,
    *,
    version: object,
    marks: Marks,
    note: object,
    now: datetime | None = None,
) -> TimetableRequest:
    """The department has done its part, and says what: the advisor goes on."""
    return _hand_over(
        staff,
        reference,
        "give_back",
        version=version,
        marks=marks,
        note=note,
        now=now or timezone.now(),
        to_status=S.IN_REVIEW,
        kind=Event.GIVEN_BACK,
        forwarded_at=None,
    )


def change_answers(
    staff: Staff, reference: object, *, version: object, now: datetime | None = None
) -> TimetableRequest:
    """Open a finished request again to correct its answers. The student keeps reading the
    ones they were told until it is finished again."""
    now = now or timezone.now()
    with transaction.atomic():
        case, staff = _locked(staff, reference, version, "change")
        # It waits on whoever opened it again, not on whoever finished it.
        _claim(staff, case, now, to_status=S.IN_REVIEW, handler=_handled_by(staff))
        _event(case, staff, Event.CHANGED_ANSWERS, from_value=S.FINISHED, to_value=S.IN_REVIEW)
    case.refresh_from_db()
    return case


def record_view(staff: Staff, case: TimetableRequest, *, now: datetime | None = None) -> None:
    """Note in the history that ``staff`` opened it, at most once an hour each. Not a claim:
    opening a request changes nothing about it.

    One that came to them again within the hour is noted again: the student reads whether it has
    been opened since (`timetable_request_where`)."""
    now = now or timezone.now()
    seen = case.events.filter(
        kind=Event.VIEWED, actor=staff.user, created_at__gte=now - VIEW_EVENT_EVERY
    )
    last = seen.order_by("-created_at").values_list("created_at", flat=True).first()
    if last is None or case.events.filter(kind__in=CAME_OVER, created_at__gt=last).exists():
        _event(case, staff, Event.VIEWED)


def student_wrote_since(
    wrote: datetime | None, acted: datetime | None, sent_back: datetime | None
) -> bool:
    """Whether the student wrote after staff last did something. Sending a request back is
    itself writing, so only what came after that is said."""
    return wrote is not None and acted is not None and wrote > acted and wrote != sent_back


__all__ = [
    "CAME_OVER",
    "Marks",
    "STAFF_ACTIONS",
    "STAFF_TEXT_MAX_CHARS",
    "Staff",
    "DEPARTMENT_TABS",
    "OPEN_TABS",
    "READER_TABS",
    "TABS",
    "WAITING_ON_STAFF",
    "action_count",
    "advisor_can_see",
    "ask",
    "change_answers",
    "finish",
    "forward",
    "give_back",
    "in_area",
    "in_tab",
    "needs_action_q",
    "next_waiting",
    "offered",
    "record_view",
    "reply_goes_to_advisor",
    "save",
    "staff_of",
    "student_wrote_since",
    "waits_on",
    "unrouted_q",
    "visible_to",
    "why_nothing_is_visible",
    "with_department",
]
