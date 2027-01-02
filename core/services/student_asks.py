"""Everything one student asked for, in one list: "My requests".

A student asks in several ways. They send a timetable, say something about the timetable expected of
them, put a question to their advisor through the assistant, and ask a service of their department
for a letter. Each kind keeps its own page, its own states and its own words. Here is one row of each,
the newest first, and what can be asked for now.

It only reads: what is new on one of them stays new until that one is opened.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from django.conf import settings
from django.db.models import Prefetch
from django.urls import reverse
from django.utils.html import conditional_escape, format_html, format_html_join
from django.utils.safestring import SafeString

from core.models import (
    AdvisorEscalation,
    Student,
    TimetableFeedback,
    TimetableFeedbackPoint,
    TimetableRequest,
)
from core.services import course_need_page, registration_day
from core.services import timetable_feedback as feedback
from core.services import timetable_feedback_copy as feedback_words
from core.services import timetable_feedback_workflow as feedback_flow
from core.services import timetable_request as requests
from core.services import timetable_request_copy as request_words
from core.services import timetable_request_facts as told
from core.services import timetable_request_where as where
from core.services.extensions.registry import EXTENSIONS
from core.services.planner_drafts import planning_term
from core.services.timetable_feedback_copy import bdi
from core.services.timetable_feedback_next import next_point, open_case_for, why_not
from core.services.timetable_request_staff import advisor_can_see

Words = tuple[str, str]

TIMETABLE, FEEDBACK, QUESTION = "timetable", "feedback", "question"

#: Every word of the list, in English and in Arabic.
WORDS: Mapping[str, Words] = {
    "title": ("My requests", "طلباتي"),
    "new": ("New request", "طلب جديد"),
    "none": ("No requests yet", "لا توجد طلبات بعد"),
    "unread": ("New", "جديد"),
    TIMETABLE: ("Timetable change", "تعديل الجدول"),
    FEEDBACK: ("Timetable feedback", "ملاحظة على الجدول"),
    QUESTION: ("Question to my advisor", "سؤال إلى المرشد"),
    "points": ("Points: {count}", "النقاط: {count}"),
    "about_course": ("{course}: {reason}", "{course}: {reason}"),
    # Where a new one goes, and why one cannot be sent now.
    "to_advisor": ("To your advisor", "إلى مرشدك"),
    "to_department": ("To the department", "إلى القسم"),
    "by_assistant": ("Through the virtual assistant", "عن طريق المساعد الافتراضي"),
    "still_open": ("{reference} is still open", "لم ينتهِ الطلب {reference} بعد"),
    # Where a timetable that was sent stands.
    "with_advisor": ("With your advisor", "لدى مرشدك"),
    "with_department": ("With the department", "لدى القسم"),
    "asked": ("Waiting for your reply", "بانتظار ردك"),
    "answered": ("Answered, check it", "تم الرد، للمراجعة"),
    "finished": ("Finished", "انتهى"),
    "replaced": ("Replaced by a newer one", "حلّ محله طلب أحدث"),
    "withdrawn": ("Withdrawn", "مسحوب"),
    # Where a question to the advisor stands.
    "question_sent": ("Sent", "أُرسل"),
    "question_read": ("Being looked at", "قيد المراجعة"),
    "question_back": ("More information is needed", "مطلوب معلومات إضافية"),
    "question_answered": ("Answered", "تم الرد"),
    "question_closed": ("Closed", "مغلق"),
    "sent": ("Sent", "أُرسل في"),
    "messages": ("Messages", "الرسائل"),
    "open_conversation": ("Open the conversation", "فتح المحادثة"),
    # What is not there, or not open now.
    "gone": ("This page is not available", "هذه الصفحة غير متاحة"),
    "gone_body": (
        "It may be closed at the moment, or its address is not right.",
        "ربما أُغلقت حاليًا، أو أن عنوانها غير صحيح.",
    ),
    "home": ("Home page", "الصفحة الرئيسية"),
}

#: How much of a question a row has room for.
_QUESTION_LENGTH = 70

_Request, _Feedback = TimetableRequest.Status, TimetableFeedback.Status
_Question = AdvisorEscalation.Status

#: The colour of a state: what needs the student, what they can read, what is done. A state that
#: asks nothing of them has none.
_FEEDBACK_TONES: Mapping[str, str] = {
    _Feedback.NEEDS_INFORMATION: "warning",
    _Feedback.ANSWERED: "info",
    _Feedback.CLOSED: "ok",
}
QUESTION_STATES: Mapping[str, tuple[str, str]] = {
    _Question.OPEN: ("question_sent", ""),
    _Question.ASSIGNED: ("question_read", ""),
    _Question.NEEDS_INFORMATION: ("question_back", "warning"),
    _Question.RESOLVED: ("question_answered", "ok"),
    _Question.CLOSED: ("question_closed", ""),
}


@dataclass(frozen=True)
class Asked:
    """One row of the list."""

    kind: str
    #: The kind in words, and what may follow it: how many points, or the term of another year.
    name: str
    reference: str
    url: str
    #: What it is about: the courses, the issue, or the student's own words.
    title: object
    state: str
    sent: datetime
    #: "", "info", "ok", "warning" or "critical".
    tone: str = ""
    unread: bool = False
    more: Sequence[object] = ()
    #: How far those who have it are, while they have it.
    since: Sequence[object] = ()
    #: Its page is one of this list, and can stand beside it.
    beside: bool = True


@dataclass(frozen=True)
class New:
    """One kind that can be asked for. Without an address it cannot be now, and ``about`` says why."""

    kind: str
    name: str
    icon: str
    about: object
    url: str = ""


def text(key: str, language: str, **said: object) -> SafeString:
    sentence = WORDS[key][language == "ar"]
    # format_html() without a value is an error in Django 6.
    return format_html(sentence, **said) if said else conditional_escape(sentence)


def questions_on() -> bool:
    return bool(getattr(settings, "STUDENT_ADVISOR_V2_ENABLED", False))


def any_on() -> bool:
    """Whether the list can hold anything at all, the services of a department aside."""
    return requests.enabled() or bool(settings.TIMETABLE_FEEDBACK_ENABLED) or questions_on()


# ── One row of each ─────────────────────────────────────────────


def _term(case: Any, planning: tuple[str, str], language: str) -> list[object]:
    """The term it is about, said where that is not the one being planned."""
    its = (str(case.academic_year), str(case.term))
    return [] if its == planning else [request_words.term_text(*its, language)]


def _timetable_state(case: TimetableRequest, stand: where.Stand) -> tuple[str, str]:
    if case.status == _Request.NEEDS_INFORMATION:
        return "asked", "warning"
    if case.status == _Request.FINISHED:
        return "answered", "info"
    if case.status == _Request.WITHDRAWN:
        return "withdrawn", ""
    if case.status == _Request.CLOSED:
        replaced = case.close_reason == TimetableRequest.CloseReason.REPLACED
        return ("replaced", "") if replaced else ("finished", "ok")
    return ("with_department" if stand.department else "with_advisor"), ""


def _timetables(student_id: int, language: str, planning: tuple[str, str]) -> Iterator[Asked]:
    if not requests.enabled():
        return
    cases = list(
        TimetableRequest.objects.filter(student_id=student_id)
        .prefetch_related("changes")
        .order_by("-created_at")
    )
    found = where.stands(cases)
    comma = feedback_words.strings(language)["list_separator"]
    for case in cases:
        stand = found[case.pk]
        state, tone = _timetable_state(case, stand)
        codes = ((bdi(change.course_code),) for change in case.changes.all())
        yield Asked(
            kind=TIMETABLE,
            name=str(text(TIMETABLE, language)),
            reference=case.reference,
            url=reverse("student_timetable_request", args=[case.reference]),
            title=format_html_join(comma, "{}", codes),
            state=str(text(state, language)),
            tone=tone,
            sent=case.created_at,
            unread=requests.has_unread(case),
            more=_term(case, planning, language),
            since=told.since(stand, language) if requests.is_open(case) else (),
        )


def _feedback_title(points: Sequence[TimetableFeedbackPoint], language: str) -> object:
    """The issue of the first point that stands, and the course it is about."""
    if not points:
        return ""
    first = next((point for point in points if point.withdrawn_at is None), points[0])
    reason = feedback_words.reason_label(first.reason_code, language)
    code = first.course_key if first.anchor_kind == "SECTION" else first.requested_course_key
    return text("about_course", language, course=bdi(code), reason=reason) if code else reason


def _feedback(student_id: int, language: str, planning: tuple[str, str]) -> Iterator[Asked]:
    if not settings.TIMETABLE_FEEDBACK_ENABLED:
        return
    in_order = TimetableFeedbackPoint.objects.order_by("created_at")
    for case in TimetableFeedback.objects.filter(student_id=student_id).prefetch_related(
        Prefetch("points", queryset=in_order)
    ):
        points = list(case.points.all())
        live = sum(1 for point in points if point.withdrawn_at is None)
        yield Asked(
            kind=FEEDBACK,
            name=str(text(FEEDBACK, language)),
            reference=case.reference,
            url=reverse("student_timetable_feedback_detail", args=[case.reference]),
            title=_feedback_title(points, language),
            state=feedback_words.status_label(case.status, language),
            tone=_FEEDBACK_TONES.get(case.status, ""),
            sent=case.created_at,
            unread=feedback_flow.has_unread(case),
            more=[
                *([text("points", language, count=live)] if live > 1 else []),
                *_term(case, planning, language),
            ],
        )


def question_of(case: AdvisorEscalation) -> str:
    """What the student asked, in their own words: the message the assistant answered, or the note
    they sent with it."""
    asked = case.source_message.in_reply_to
    return str((asked.content if asked else "") or case.student_note).strip()


def _questions(student_id: int, language: str) -> Iterator[Asked]:
    if not questions_on():
        return
    cases = AdvisorEscalation.objects.filter(student_id=student_id)
    for case in cases.select_related("source_message__in_reply_to").defer(
        "evidence_snapshot", "generated_summary", "adviser_notes"
    ):
        state, tone = QUESTION_STATES.get(case.status, ("question_sent", ""))
        said = " ".join(question_of(case).split())
        if len(said) > _QUESTION_LENGTH:
            said = f"{said[:_QUESTION_LENGTH].rsplit(' ', 1)[0]}…"
        yield Asked(
            kind=QUESTION,
            name=str(text(QUESTION, language)),
            reference=case.reference,
            url=reverse("student_question", args=[case.reference]),
            title=said or bdi(case.reference),
            state=str(text(state, language)),
            tone=tone,
            sent=case.created_at,
        )


def _of_services(
    student_id: int, language: str, services: Sequence[Mapping[str, Any]]
) -> Iterator[Asked]:
    """What was asked of the services the student may use, or once used."""
    for link in services:
        one = EXTENSIONS[str(link["key"])]
        for row in one.asked(student_id, language):
            yield Asked(
                kind=one.key,
                name=one.single[language == "ar"],
                beside=False,
                **row,
            )


def rows_of(
    student_id: int, language: str, services: Sequence[Mapping[str, Any]] = ()
) -> list[Asked]:
    """All of it, the newest first. A fixed number of questions, however much there is."""
    planning = planning_term()
    found = [
        *_timetables(student_id, language, planning),
        *_feedback(student_id, language, planning),
        *_questions(student_id, language),
        *_of_services(student_id, language, services),
    ]
    return sorted(found, key=lambda one: one.sent, reverse=True)


# ── What can be asked for now ───────────────────────────────────


def _new_timetable(
    student_id: int, programme: str, language: str, goes_to: SafeString
) -> Iterator[New]:
    if not requests.switched_on_for(programme):
        return
    about: object = goes_to
    url = reverse("student_timetable_start")
    last_day = registration_day.of_planned_term()
    year, term = planning_term()
    still_open = (
        TimetableRequest.objects.filter(student_id=student_id, academic_year=year, term=term)
        .filter(requests.OPEN)
        .values_list("reference", flat=True)
        .first()
    )
    if still_open:
        about, url = text("still_open", language, reference=bdi(still_open)), ""
    elif registration_day.is_over(last_day):
        about, url = request_words.last_day_text(last_day, language), ""
    yield New(TIMETABLE, str(text(TIMETABLE, language)), "swap", about, url)


def _new_feedback(
    student_id: int, programme: str, language: str, goes_to: SafeString
) -> Iterator[New]:
    if not settings.TIMETABLE_FEEDBACK_ENABLED:
        return
    name = str(text(FEEDBACK, language))
    if not feedback.accepting_for(programme):
        yield New(FEEDBACK, name, "flag", why_not("NOT_ACCEPTING", language, None), "")
        return
    year, term = feedback.planning_term()
    open_case = open_case_for(student_id, year, term)
    _joins, refusal = next_point(open_case, student_id, year, term)
    about: object = why_not(refusal, language, open_case) if refusal else goes_to
    url = "" if refusal else reverse("student_timetable_feedback_new")
    yield New(FEEDBACK, name, "flag", about, url)


def new_ones(
    student_id: int, language: str, services: Sequence[Mapping[str, Any]] = ()
) -> list[New]:
    """What a student can ask for, in the order of how often it is."""
    programme = str(
        Student.objects.filter(student_id=student_id).values_list("program", flat=True).first()
        or ""
    )
    goes_to = text("to_advisor" if advisor_can_see(student_id) else "to_department", language)
    found = [
        *_new_timetable(student_id, programme, language, goes_to),
        *_new_feedback(student_id, programme, language, goes_to),
    ]
    if questions_on():
        by_assistant = text("by_assistant", language)
        found.append(
            New(
                QUESTION,
                str(text(QUESTION, language)),
                "message",
                by_assistant,
                reverse("student_advisor"),
            )
        )
    for link in services:
        name = EXTENSIONS[str(link["key"])].single[language == "ar"]
        to_department = text("to_department", language)
        found.append(New(str(link["key"]), name, "file", to_department, str(link["url"])))
    return found


# ── The page ────────────────────────────────────────────────────


def page_of(
    student_id: int,
    language: str,
    *,
    opened: str = "",
    services: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """What stands on the page "My requests" beside the one that is ``opened``."""
    last_day = registration_day.of_planned_term() if requests.enabled() else None
    return {
        "title": text("title", language),
        "opened": opened,
        "rows": rows_of(student_id, language, services),
        "new": new_ones(student_id, language, services),
        "last_day": request_words.last_day_text(last_day, language) if last_day else "",
        # Courses whose section was full, and there may be one now.
        "needs": course_need_page.among_requests(student_id, language)
        if requests.enabled()
        else None,
        "t": {key: text(key, language) for key in ("new", "none", "unread")},
    }


def beside(
    sidebar: Mapping[str, Any], student_id: int, language: str, *, opened: str = ""
) -> dict[str, Any]:
    """The context of a page that stands beside the list: what the sidebar needs, and the list."""
    services = sidebar.get("service_links") or ()
    return {
        **sidebar,
        "asks": page_of(student_id, language, opened=opened, services=services),
    }


__all__ = [
    "QUESTION_STATES",
    "WORDS",
    "Asked",
    "New",
    "any_on",
    "beside",
    "new_ones",
    "page_of",
    "question_of",
    "rows_of",
    "text",
]
