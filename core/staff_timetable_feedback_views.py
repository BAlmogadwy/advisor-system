"""The staff side of timetable feedback: the queue, one case, the actions on it,
removing words, many cases at once, the guide, and the report of what students
ask (counted by `timetable_feedback_report`, over the same scope as the queue).

WHO. Every route is wrapped in ``login_required(role_required(ROLE_ADVISOR))`` in
urls.py, so students and the exam committee never reach a view. Inside, every case
comes from `timetable_feedback_staff.visible_to`: a case outside a person's scope
is not found, rather than found and refused, and the page says so in the same
words as a case that does not exist.

FLAGS. With TIMETABLE_FEEDBACK_ENABLED off nothing here exists. ACCEPTING and the
pilot programmes close the sending of new feedback, not the work on feedback
already sent, so they are not read here.

WRITING. Each action is a plain form POST that works without JavaScript and names
the version of the case the page showed. Taken, it redirects back to the case
with a one-time notice (post/redirect/get); refused, it draws the case again with
the refusal's status, its sentence at the top and at its field, who last changed
the case when that is why, and the text that was typed. Every opening of a case
and every action goes to the audit log; the case's own history keeps the actions
and, once an hour per person, the openings.
"""

from __future__ import annotations

import unicodedata
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from django.conf import settings
from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Count, Exists, OuterRef, Prefetch, Q
from django.http import HttpRequest, HttpResponse, QueryDict
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html_join
from django.utils.safestring import SafeString
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from core.models import (
    Student,
    TimetableFeedback,
    TimetableFeedbackEvent,
    TimetableFeedbackMessage,
    TimetableFeedbackPoint,
)
from core.services import timetable_feedback as feedback
from core.services import timetable_feedback_copy as copy
from core.services import timetable_feedback_report as report
from core.services import timetable_feedback_report_export as report_export
from core.services import timetable_feedback_staff as service
from core.services import timetable_feedback_staff_copy as scopy
from core.services import timetable_feedback_workflow as workflow
from core.services import timetable_request_staff_copy as request_words
from core.services.access import guards
from core.services.access.catalogue import REQUESTS_VIEW
from core.services.access.refusals import describe
from core.services.audit import log_audit_event
from core.services.credit_policy import EXPECTED_GRADUATE_STATUS
from core.services.days_said import day as day_said
from core.services.days_said import moment as moment_said
from core.services.rbac import ROLE_GENERAL_ADVISOR
from core.services.staff_names import names_of_accounts, names_of_advisors, names_of_labels
from core.services.student_home_week import home_week
from core.services.student_sections import cohort_of_student_section
from core.services.student_term_timetable import (
    TimetableUnavailable,
    read_student_term_timetable,
)
from core.sidebar_context import get_sidebar_context
from core.templatetags.terms import term_name

#: The marker on this side's one-time notices, apart from the student pages' own.
NOTICE_TAG = "ttfs"
#: Cases on one page of the queue: one bulk action's worth.
QUEUE_PAGE_SIZE = service.BULK_MAX
#: Refusals about text that was typed, which are shown at its field too.
_TEXT_CODES = frozenset({"BODY_REQUIRED", "BODY_TOO_LONG", "BODY_INVALID"})
#: The longest course identity or section label the queue's section filter reads.
_SECTION_FILTER_MAX = 200
#: Which field a refusal is about, beyond the typed text.
_FIELD_OF_CODE = {
    "CLOSE_REASON_REQUIRED": "close_reason",
    "UNKNOWN_ADVISOR": "assign_advisor",
    "ALREADY_ASSIGNED": "assign_advisor",
    "TEMPLATE_UNKNOWN": "answer_template",
}
#: History entries the student made; the rest with no person are the system's.
_STUDENT_EVENTS = frozenset(
    {
        "SUBMITTED",
        "POINT_ADDED",
        "POINT_WITHDRAWN",
        "STUDENT_REPLY",
        "STUDENT_FOLLOWUP",
        "ANSWER_CONFIRMED",
        "REOPENED",
        "WITHDRAWN",
    }
)
#: History entries whose before and after are statuses.
_STATUS_EVENTS = frozenset(
    {
        "TAKEN",
        "STATUS_CHANGED",
        "STAFF_MESSAGE",
        "FORWARDED",
        "STUDENT_REPLY",
        "ANSWER_CONFIRMED",
        "REOPENED",
        "WITHDRAWN",
        "AUTO_CLOSED",
    }
)


# ---------------------------------------------------------------------------
# Shared
# ---------------------------------------------------------------------------


def _language(request: HttpRequest) -> str:
    return copy.language_of(getattr(request, "LANGUAGE_CODE", ""))


def _context(request: HttpRequest, language: str, **extra: Any) -> dict[str, Any]:
    return {
        **get_sidebar_context(request),
        "language": language,
        "t": scopy.strings(language),
        **extra,
    }


def _unavailable(
    request: HttpRequest, language: str, *, status: int, message: object = None
) -> HttpResponse:
    context = _context(request, language)
    context["message"] = message or context["t"]["unavailable_body"]
    return render(request, "core/staff_timetable_feedback_unavailable.html", context, status=status)


def _begin(request: HttpRequest) -> tuple[str, service.Staff] | HttpResponse:
    """The page's language and the member of staff, or the response that ends the
    request."""
    language = _language(request)
    if not settings.TIMETABLE_FEEDBACK_ENABLED:
        return _unavailable(request, language, status=404)
    staff = service.staff_of(request.user)
    if staff is None:
        # role_required has already let only staff through; this is its backstop.
        return _unavailable(request, language, status=403)
    return language, staff


def _case(
    request: HttpRequest, language: str, staff: service.Staff, reference: object
) -> TimetableFeedback | HttpResponse:
    """The case by its reference within ``staff``'s scope, or the not-found page."""
    wanted = workflow.case_reference(reference)
    case = (
        service.visible_to(staff).filter(reference=wanted).select_related("handled_by").first()
        if wanted
        else None
    )
    if case is None:
        return _unavailable(
            request, language, status=404, message=scopy.refusal("CASE_NOT_FOUND", language)
        )
    return case


def _in_scope_now(staff: service.Staff, case: TimetableFeedback) -> TimetableFeedback | None:
    """``case`` read again through ``staff``'s scope: None once it has left it (the
    student moved to another advisor, say) since it was first read."""
    return service.visible_to(staff).filter(pk=case.pk).select_related("handled_by").first()


def _date(value: Any) -> str:
    """A plain ISO date: Django's Arabic formats would add marks and 12-hour times."""
    return timezone.localtime(value).strftime("%Y-%m-%d") if value else ""


def _moment(value: Any) -> str:
    return timezone.localtime(value).strftime("%Y-%m-%d %H:%M") if value else ""


def _normalise_newlines(value: object) -> str:
    """A browser sends each line break as CR LF, which would count twice."""
    return str(value or "").replace("\r\n", "\n").replace("\r", "\n")


def _language_name(code: str, language: str) -> str:
    key = "language_ar" if code == "ar" else "language_en"
    return scopy.strings(language)[key]


def _cohort(code: str, language: str) -> str:
    return scopy.strings(language).get(f"cohort_{code}", "") if code else ""


def _students(student_ids: set[int]) -> dict[int, dict[str, Any]]:
    """The students' rows as they are now, by id: the queue shows who they are today."""
    return {
        row["student_id"]: row
        for row in Student.objects.filter(student_id__in=student_ids).values(
            "student_id", "name", "program", "section", "status", "advisor_id"
        )
    }


def _identity_label(identity: str) -> str:
    """'CS113 — Programming' for 'CS113::Programming'; a bare code as it is."""
    code, _, name = str(identity or "").partition("::")
    return f"{code.strip()} — {name.strip()}" if name.strip() else code.strip()


def _point_summary(point: TimetableFeedbackPoint, language: str) -> dict[str, str]:
    """A point in the list: the issue, and under it what it is about."""
    about = ""
    if point.anchor_kind == TimetableFeedbackPoint.AnchorKind.SECTION:
        about = f"{point.course_key} {point.section_label}"
    elif point.anchor_kind == TimetableFeedbackPoint.AnchorKind.TIMETABLE:
        about = scopy.strings(language)["point_whole_short"]
    return {"reason": scopy.reason_label(point.reason_code, language), "about": about}


def _last_change(case: TimetableFeedback, language: str) -> object:
    """Who changed the case last and when, for a refusal that says it changed."""
    event = (
        case.events.exclude(kind=TimetableFeedbackEvent.Kind.VIEWED).order_by("-created_at").first()
    )
    if event is None:
        return ""
    return scopy.text(
        "changed_by",
        language,
        name=_actor(event, language),
        time=moment_said(event.created_at, language),
    )


def _actor(event: TimetableFeedbackEvent, language: str) -> str:
    if event.actor_label or event.actor_username:
        return event.actor_label or event.actor_username
    key = "history_student" if event.kind in _STUDENT_EVENTS else "history_system"
    return scopy.strings(language)[key]


#: Nobody works on a case any more in these.
_OVER = (TimetableFeedback.Status.CLOSED, TimetableFeedback.Status.WITHDRAWN)


def _open_for(days: int, language: str) -> str:
    return copy.count_text(days, "day", language) if days else scopy.strings(language)["today"]


def _sent_ago(case: TimetableFeedback, language: str) -> str:
    days = (timezone.localdate() - timezone.localdate(case.created_at)).days
    return scopy.plain("sent_ago", language, ago=request_words.ago_text(max(0, days), language))


# ---------------------------------------------------------------------------
# The queue
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Filters:
    tab: str
    search: str
    reason: str
    programme: str
    registered: str
    new: bool
    graduating: bool
    unrouted: bool
    page: str
    # What a link from the report narrows to, read with the report's own
    # conditions (`timetable_feedback_report`), so the queue lists exactly the
    # cases the report counted. None of them has a field in the filter form; the
    # page says which are on and offers to take them all off.
    #: One physical section: its course as CODE::NAME and its label. Both or
    #: neither: a label alone names a section of any course.
    course: str = ""
    section: str = ""
    #: '1448/1', or ''.
    term: str = ""
    #: A period in days, one of the report's, or ''.
    window: str = ""
    #: The programme the student wrote in, as a code, or ''.
    sent_programme: str = ""
    #: Opened from the report: like the report, the queue then sets withdrawn
    #: feedback aside, which says nothing about what students ask.
    report: bool = False

    @classmethod
    def read(cls, query: QueryDict, staff: service.Staff) -> _Filters:
        tab = str(query.get("tab") or "")
        reason = str(query.get("reason") or "").strip().upper()
        registered = str(query.get("registered") or "")
        course = str(query.get("course") or "").strip()[:_SECTION_FILTER_MAX]
        section = str(query.get("section") or "").strip()[:_SECTION_FILTER_MAX]
        window = str(query.get("window") or "").strip()
        return cls(
            tab=tab if tab in service.TABS else service.TABS[0],
            search=str(query.get("q") or "").strip(),
            reason=reason if reason in scopy.REASON else "",
            programme=str(query.get("programme") or "").strip().upper(),
            registered=registered if registered in ("yes", "no") else "",
            new=query.get("new") == "1",
            graduating=query.get("graduating") == "1",
            # The catch-all is the department's; for anyone else it filters nothing.
            unrouted=query.get("unrouted") == "1" and staff.sees_department,
            page=str(query.get("page") or "1"),
            course=course if course and section else "",
            section=section if course and section else "",
            term=report.parse_term(query.get("term")),
            window=window if window in report.WINDOWS else "",
            sent_programme=str(query.get("sent_programme") or "")
            .strip()
            .upper()[:_SECTION_FILTER_MAX],
            report=query.get("from") == "report",
        )

    @property
    def from_report(self) -> bool:
        return bool(self.report or self.course or self.term or self.window or self.sent_programme)

    def q(self) -> Q:
        """Everything but the tab."""
        q = Q()
        if self.search:
            # Digits as an Arabic keyboard types them are the same numbers.
            typed = "".join(
                str(unicodedata.decimal(c)) if c.isdecimal() else c for c in self.search
            )
            reference = workflow.case_reference(typed)
            if reference:
                q &= Q(reference=reference)
            elif typed.isascii() and typed.isdigit():
                q &= Q(student_id=int(typed))
            else:
                named = Student.objects.filter(name__icontains=self.search)
                q &= Q(student_id__in=named.values("student_id"))
        if self.reason:
            q &= Q(
                Exists(
                    TimetableFeedbackPoint.objects.filter(
                        case=OuterRef("pk"),
                        withdrawn_at__isnull=True,
                        reason_code=self.reason,
                    )
                )
            )
        if self.programme:
            q &= Q(student_id__in=service.students_in([self.programme]).values("student_id"))
        if self.registered:
            q &= Q(has_registration_at_submission=self.registered == "yes")
        if self.new:
            q &= service.student_wrote_since_staff_q()
        if self.graduating:
            q &= Q(
                student_id__in=Student.objects.filter(status=EXPECTED_GRADUATE_STATUS).values(
                    "student_id"
                )
            )
        if self.unrouted:
            q &= service.unrouted_q()
        if self.course:
            # One point must be about this section AND, when an issue is chosen,
            # raise it: a case clashing on another section is not this section's.
            about: dict[str, object] = {
                "case": OuterRef("pk"),
                "withdrawn_at__isnull": True,
                "section_course_identity": self.course,
                "section_label": self.section,
            }
            if self.reason:
                about["reason_code"] = self.reason
            q &= Q(Exists(TimetableFeedbackPoint.objects.filter(**about)))
        if self.term:
            q &= report.term_q(self.term)
        if self.window:
            q &= report.sent_since_q(self.window, timezone.now())
        if self.sent_programme:
            q &= report.sent_from_programme_q(self.sent_programme)
        if self.from_report:
            q &= ~Q(status=TimetableFeedback.Status.WITHDRAWN)
        return q

    @property
    def kept(self) -> dict[str, str]:
        """What the search and the filters leave as it is: the tab, and what a link from the
        report narrowed to."""
        values = {
            "tab": self.tab,
            "course": self.course,
            "section": self.section,
            "term": self.term,
            "window": self.window,
            "sent_programme": self.sent_programme,
            "from": "report" if self.report else "",
        }
        return {key: value for key, value in values.items() if value}

    def query_for(self, **changes: object) -> str:
        """The query string for these filters with ``changes``, for links."""
        values = {
            **self.kept,
            "q": self.search,
            "reason": self.reason,
            "programme": self.programme,
            "registered": self.registered,
            "new": "1" if self.new else "",
            "graduating": "1" if self.graduating else "",
            "unrouted": "1" if self.unrouted else "",
        }
        values.update({key: str(value) for key, value in changes.items()})
        query = QueryDict(mutable=True)
        for key, value in values.items():
            if value:
                query[key] = value
        return query.urlencode()


def _chips(filters: _Filters, language: str) -> list[dict[str, str]]:
    """The filters that are on, beside the search: each in words, with the list without it."""
    t = scopy.strings(language)
    on = {
        "reason": scopy.reason_label(filters.reason, language) if filters.reason else "",
        "programme": filters.programme,
        "registered": {"yes": t["marker_registered"], "no": t["marker_not_registered"]}.get(
            filters.registered, ""
        ),
        "new": t["filter_new"] if filters.new else "",
        "graduating": t["filter_graduating"] if filters.graduating else "",
        "unrouted": t["filter_unrouted"] if filters.unrouted else "",
    }
    return [
        {"label": label, "query": filters.query_for(**{key: ""})}
        for key, label in on.items()
        if label
    ]


def _report_filter_line(filters: _Filters, language: str) -> object:
    """What a link from the report narrowed the queue to, in words, or ''."""
    if not filters.from_report:
        return ""
    parts: list[object] = []
    if filters.term:
        parts.append(scopy.text("report_part_term", language, term=copy.bdi(filters.term)))
    if filters.window:
        parts.append(scopy.strings(language)[f"report_window_{filters.window}"])
    if filters.sent_programme:
        parts.append(
            scopy.text(
                "report_part_programme", language, programme=copy.bdi(filters.sent_programme)
            )
        )
    if filters.course:
        parts.append(
            scopy.text(
                "report_part_section",
                language,
                course=copy.bdi(_identity_label(filters.course)),
                section=copy.bdi(filters.section),
            )
        )
    if not parts:
        return scopy.strings(language)["filter_from_report_plain"]
    return scopy.text(
        "filter_from_report",
        language,
        parts=format_html_join(" · ", "{}", ((part,) for part in parts)),
    )


#: Oldest first while a case waits on someone; newest first in the record.
_ORDER = {
    "action": ("created_at",),
    "open": ("created_at",),
    "student": ("created_at",),
    "department": ("created_at",),
    "closed": ("-created_at",),
    "all": ("-created_at",),
}


def _programmes(staff: service.Staff) -> list[str]:
    """The programmes a person can filter by: their departments, or those of the
    students whose cases they can see."""
    if staff.access is None and staff.role == ROLE_GENERAL_ADVISOR:
        return list(staff.departments)
    students = service.visible_to(staff).values("student_id")
    return sorted(
        {
            str(programme).strip().upper()
            for programme in Student.objects.filter(student_id__in=students).values_list(
                "program", flat=True
            )
            if str(programme or "").strip()
        }
        # Every programme of the person's roles, also one without a case yet.
        | (set(staff.departments) if staff.access is not None else set())
    )


@never_cache
@require_GET
def queue_view(request: HttpRequest) -> HttpResponse:
    begun = _begin(request)
    if isinstance(begun, HttpResponse):
        return begun
    language, staff = begun
    t = scopy.strings(language)
    filters = _Filters.read(request.GET, staff)
    now = timezone.now()

    filtered = service.visible_to(staff).filter(filters.q())
    counts = filtered.aggregate(
        **{tab: Count("pk", filter=service.tab_q(tab, staff)) for tab in service.TABS}
    )
    live_points = TimetableFeedbackPoint.objects.filter(withdrawn_at__isnull=True).order_by(
        "created_at"
    )
    cases = (
        filtered.filter(service.tab_q(filters.tab, staff))
        .order_by(*_ORDER[filters.tab], "reference")
        .select_related("handled_by")
        .prefetch_related(Prefetch("points", queryset=live_points, to_attr="live_points"))
    )
    page = Paginator(cases, QUEUE_PAGE_SIZE).get_page(filters.page)
    rows_on_page = list(page.object_list)
    students = _students({case.student_id for case in rows_on_page})
    handlers = names_of_accounts(case.handled_by for case in rows_on_page)
    handlers[request.user.pk] = t["you"]
    routed = (
        set(service.active_advisor_ids().values_list("held", flat=True))
        if staff.sees_department
        else set()
    )
    rows = []
    for case in rows_on_page:
        student = students.get(case.student_id)
        advisor_now = str((student or {}).get("advisor_id") or "").strip()
        points = [_point_summary(point, language) for point in case.live_points]
        latest = max(
            moment
            for moment in (
                case.created_at,
                case.last_student_activity_at,
                case.last_staff_action_at,
            )
            if moment is not None
        )
        rows.append(
            {
                "reference": case.reference,
                "version": case.version,
                "select_label": scopy.plain("select_case", language, reference=case.reference),
                "status_code": case.status,
                "status": scopy.status_label(case.status, language),
                # Nobody waits for a case that is closed.
                "open_for": (
                    ""
                    if case.status in _OVER
                    else _open_for(max(0, (now - case.created_at).days), language)
                ),
                "student_id": case.student_id,
                "student_name": (student or {}).get("name") or "",
                "student_missing": student is None,
                "programme": (student or {}).get("program") or case.program_at_submission,
                "points": points[:1],
                "more": (
                    scopy.text("more_points", language, count=copy.bdi(len(points) - 1))
                    if len(points) > 1
                    else ""
                ),
                "handler": handlers.get(case.handled_by_id) or case.handled_by_username,
                "activity": latest,
                "tags": [
                    {"key": key, "label": t[f"marker_{key}"]}
                    for key, on in (
                        # A case nobody acted on is new, and its status says so.
                        (
                            "new",
                            case.last_student_activity_at
                            and case.last_staff_action_at
                            and case.last_student_activity_at > case.last_staff_action_at,
                        ),
                        (
                            "unrouted",
                            staff.sees_department
                            and advisor_now not in routed
                            and case.assigned_advisor_id not in routed,
                        ),
                    )
                    if on
                ],
                # Said of most cases at some time of the year, so they stay quiet.
                "notes": [
                    t[f"marker_{key}"]
                    for key, on in (
                        ("registered", case.has_registration_at_submission),
                        (
                            "graduating",
                            (student or {}).get("status") == EXPECTED_GRADUATE_STATUS,
                        ),
                    )
                    if on
                ],
                # The report's own rule: waiting on staff, nobody has acted, sent
                # more than two days ago.
                "untouched": case.status in service.WAITING_ON_STAFF
                and case.first_staff_action_at is None
                and case.created_at < now - report.PROMPT,
            }
        )

    tabs = [
        {
            "key": tab,
            "label": t[f"tab_{tab}"],
            "count": counts[tab],
            "current": tab == filters.tab,
            "query": filters.query_for(tab=tab),
        }
        for tab in service.TABS
    ]
    empty = service.why_nothing_is_visible(staff)
    report_filter = _report_filter_line(filters, language)
    # An empty list says what is empty: the tab, or the filters, which can be
    # cleared from there. Where no case can reach this person at all, the notice
    # above says why, and the row says no more than it ("nothing is waiting on
    # you" would be untrue).
    unreachable = empty in ("NO_ADVISOR_ID", "NO_DEPARTMENTS")
    chips = _chips(filters, language)
    narrowed = bool(filters.search or chips or report_filter) and not unreachable
    if unreachable:
        empty_list = t["empty_tab_unreachable"]
    else:
        empty_list = t["empty_filtered"] if narrowed else t[f"empty_tab_{filters.tab}"]
    return render(
        request,
        "core/staff_timetable_feedback_queue.html",
        _context(
            request,
            language,
            staff=staff,
            filters=filters,
            tabs=tabs,
            rows=rows,
            page=page,
            page_label=scopy.text(
                "page_of",
                language,
                page=copy.bdi(page.number),
                pages=copy.bdi(page.paginator.num_pages),
            ),
            previous_query=(
                filters.query_for(page=page.previous_page_number()) if page.has_previous() else ""
            ),
            next_query=(filters.query_for(page=page.next_page_number()) if page.has_next() else ""),
            empty=t[f"empty_{empty}"] if unreachable else "",
            empty_list=empty_list,
            empty_narrowed=narrowed,
            kept=filters.kept,
            chips=chips,
            clear_query=f"tab={filters.tab}",
            report_filter=report_filter,
            report_clear_query=filters.query_for(
                course="", section="", term="", window="", sent_programme="", **{"from": ""}
            ),
            reasons=[(code, scopy.reason_label(code, language)) for code in scopy.REASON],
            programmes=_programmes(staff),
            templates=[(key, scopy.template_name(key, language)) for key in copy.REPLY_TEMPLATES],
            bulk_hint=scopy.text("bulk_hint", language, max=copy.bdi(service.BULK_MAX)),
            text_max=service.STAFF_TEXT_MAX_CHARS,
            notice=_list_notice(request, language),
        ),
    )


# ---------------------------------------------------------------------------
# One case
# ---------------------------------------------------------------------------


def _current_timetable(
    case: TimetableFeedback, student: dict[str, Any] | None, language: str
) -> dict[str, Any]:
    """The student's expected timetable now, for a case about the term being
    planned only: an older case is shown as it was sent."""
    academic_year, term = feedback.planning_term()
    if (str(case.academic_year), str(case.term)) != (str(academic_year), str(term)):
        return {
            "note": scopy.text(
                "current_other_term",
                language,
                term=copy.term_html(case.academic_year, case.term),
            )
        }
    if student is None:
        return {"note": scopy.strings(language)["current_unavailable"]}
    try:
        timetable = read_student_term_timetable(case.student_id, academic_year, term)
    except TimetableUnavailable:
        return {"note": scopy.strings(language)["current_unavailable"]}
    sections = feedback.seen_sections(
        timetable, programme=str(student.get("program") or ""), language=language
    )
    shown = home_week(timetable.forecast_rows, key="ttfsWeek", hues={}, language=language)
    return {
        "fingerprint": feedback.forecast_fingerprint(
            academic_year=academic_year,
            term=term,
            forecast_class=timetable.forecast_class,
            sections=sections,
        ),
        "registered": timetable.has_registration,
        "week": {
            **shown["week"],
            "lines": [
                {
                    "code": section.course_key,
                    "section": section.section,
                    "times": _times(section.meetings, language),
                }
                for section in sections
            ],
        }
        if sections
        else None,
        # In the timetable, and on no day of its week.
        "untimed": [
            f"{section.course_key} {section.section}"
            for section in sections
            if not section.meetings
        ],
    }


def _times(meetings: Iterable[tuple[str, str, str, str]], language: str) -> SafeString:
    """'Sunday 09:00–10:15, Tuesday 09:00–10:15', each day kept together with its hours."""
    return format_html_join(
        scopy.strings(language)["list_separator"],
        '<span class="fbk-when">{} <bdi dir="ltr">{}–{}</bdi></span>',
        ((copy.day_label(day, language), start, end) for day, start, end, _room in meetings),
    )


def _point_view(point: TimetableFeedbackPoint, language: str, fingerprint: str) -> dict[str, Any]:
    t = scopy.strings(language)
    name, times = "", SafeString("")
    if point.anchor_kind == TimetableFeedbackPoint.AnchorKind.SECTION:
        seen = next(
            (
                entry
                for entry in (point.seen_snapshot or {}).get("sections", [])
                if entry.get("term_section_id") == point.term_section_id
            ),
            None,
        )
        about = scopy.text(
            "point_section",
            language,
            course=copy.bdi((seen or {}).get("course_key") or point.course_key),
            section=copy.bdi((seen or {}).get("section") or point.section_label),
        )
        name = (seen or {}).get("displayed_course_name") or ""
        times = _times((seen or {}).get("meetings") or [], language)
    elif point.anchor_kind == TimetableFeedbackPoint.AnchorKind.TIMETABLE:
        about = t["point_whole_timetable"]
    else:
        about = t["point_no_forecast"]
    withdrawn = point.withdrawn_at is not None
    return {
        "id": str(point.pk),
        "about": about,
        "name": name,
        "times": times,
        "reason": scopy.reason_label(point.reason_code, language),
        "requested_section": point.requested_section_label,
        "requested_course": point.requested_course_key,
        "note": point.note,
        "note_redacted": point.note_redacted_at is not None,
        "withdrawn": withdrawn,
        "sent": _date(point.created_at),
        "changed": bool(fingerprint) and not withdrawn and point.seen_fingerprint != fingerprint,
    }


def _thread(case: TimetableFeedback, language: str) -> list[dict[str, Any]]:
    t = scopy.strings(language)
    rows = []
    messages_sent = list(case.messages.order_by("created_at"))
    names = names_of_labels(message.author_label for message in messages_sent)
    for message in messages_sent:
        from_student = message.author_kind == TimetableFeedbackMessage.AuthorKind.STUDENT
        internal = message.audience == TimetableFeedbackMessage.Audience.INTERNAL
        rows.append(
            {
                "id": str(message.pk),
                "author": t["thread_from_student"]
                if from_student
                else (names.get(message.author_label.strip()) or message.author_username),
                "username": "" if from_student else message.author_username,
                # The part the student reads in place of the name.
                "shown_as": "" if from_student or internal else t[f"part_{message.author_kind}"],
                "internal": internal,
                "from_student": from_student,
                "body": message.body,
                "sent": message.created_at,
                "redacted": message.redacted_at is not None,
            }
        )
    return rows


def _history(case: TimetableFeedback, language: str) -> list[dict[str, Any]]:
    arrow = scopy.strings(language)["change_arrow"]
    rows = []
    events = list(case.events.order_by("created_at"))
    names = names_of_labels(event.actor_label for event in events)
    assigned = names_of_advisors(
        value
        for event in events
        if event.kind == TimetableFeedbackEvent.Kind.ASSIGNED
        for value in (event.from_value, event.to_value)
    )
    for event in events:
        change = ""
        if event.kind in _STATUS_EVENTS and event.to_value and event.from_value != event.to_value:
            change = (
                f"{scopy.status_label(event.from_value, language)} {arrow} "
                f"{scopy.status_label(event.to_value, language)}"
            )
        elif event.kind == TimetableFeedbackEvent.Kind.ASSIGNED:
            change = (
                f"{assigned.get(event.from_value.strip(), '–')} {arrow} "
                f"{assigned.get(event.to_value.strip(), event.to_value)}"
            )
        who = _actor(event, language)
        rows.append(
            {
                "what": scopy.event_label(event.kind, language),
                "who": names.get(who.strip(), who),
                "change": change,
                "when": event.created_at,
            }
        )
    return rows


def _facts(
    case: TimetableFeedback, language: str, *, now: str, then: str, assigned: str
) -> list[dict[str, str]]:
    """What else is on file about a case, each with its name. Who advised the student when they
    wrote is said where it is somebody else than now."""
    t = scopy.strings(language)
    return [
        {"key": key, "name": t[f"case_{key}"], "value": value}
        for key, value in (
            ("advisor_now", now or t["case_none"]),
            ("advisor_then", then if then != now else ""),
            ("assigned", assigned),
            ("term", term_name(case.academic_year, case.term)),
            ("sent", moment_said(case.created_at, language)),
            ("language", _language_name(case.submitted_language, language)),
            (
                "registered",
                t["filter_yes"] if case.has_registration_at_submission else t["filter_no"],
            ),
        )
        if value
    ]


def case_page(
    request: HttpRequest,
    case: TimetableFeedback,
    *,
    staff: service.Staff,
    language: str,
    notice: object = "",
    errors: list[dict[str, Any]] | None = None,
    values: dict[str, str] | None = None,
    status: int = 200,
    refused_action: str = "",
    beside: bool = False,
) -> HttpResponse:
    """One case as staff see it, with what this person can do on it now; or, ``beside`` the
    list, as much of it as they answer it by. ``refused_action`` names the action just
    refused, whose form the page opens whatever the refusal was about (a stale version as
    much as a missing word)."""
    t = scopy.strings(language)
    errors = list(errors or [])
    for index, error in enumerate(errors):
        error["id"] = f"ttfsError-{index}"
    student = (
        Student.objects.filter(student_id=case.student_id)
        .values("name", "program", "section", "status", "advisor_id")
        .first()
    )
    advisor_now = str((student or {}).get("advisor_id") or "").strip()
    accounts = service.accounts_holding(advisor_now)
    assigned_reachable = bool(case.assigned_advisor_id) and service.advisor_id_exists(
        case.assigned_advisor_id
    )
    current = _current_timetable(case, student, language)
    offered = {
        action: service.staff_action_refusal(staff, case, action) is None
        for action in service.STAFF_ACTIONS
    }
    taking_over = case.handled_by_id is not None and offered["take"]
    text_max = copy.bdi(service.STAFF_TEXT_MAX_CHARS)
    record_url = (
        reverse("advisor_portfolio_student_graduation_page", args=[case.student_id])
        if service.may_open_student_record(staff, student)
        else ""
    )
    cohort = cohort_of_student_section((student or {}).get("section")) if student else ""
    handler = names_of_accounts([case.handled_by]).get(case.handled_by_id)
    context_handler = (
        t["you"]
        if case.handled_by_id and case.handled_by_id == request.user.pk
        else handler or case.handled_by_username
    )
    advisor_then = str(case.routed_advisor_id or "").strip()
    assigned = str(case.assigned_advisor_id or "").strip()
    advisors = names_of_advisors([advisor_now, advisor_then, assigned])
    context = _context(
        request,
        language,
        staff=staff,
        case={
            "reference": case.reference,
            "version": case.version,
            "title": scopy.text("case_title", language, reference=copy.bdi(case.reference)),
            "page_title": scopy.plain("case_title", language, reference=case.reference),
            "status_code": case.status,
            "status": scopy.status_label(case.status, language),
            "close_reason": (
                scopy.close_reason_label(case.close_reason, language) if case.close_reason else ""
            ),
            "sent_ago": _sent_ago(case, language),
            "over": case.status in _OVER,
            "handler": context_handler,
        },
        facts=_facts(
            case,
            language,
            now=advisors.get(advisor_now, ""),
            then=advisors.get(advisor_then, ""),
            assigned=advisors.get(assigned, ""),
        ),
        student={
            "id": case.student_id,
            "name": (student or {}).get("name") or "",
            "missing": student is None,
            "programme": (student or {}).get("program") if student else case.program_at_submission,
            "cohort": _cohort(cohort if student else case.cohort_at_submission, language),
            "standing": (student or {}).get("status") if student else case.standing_at_submission,
            "record_url": record_url,
        },
        visible_to=(
            scopy.text(
                "case_visible_to", language, advisor=copy.bdi(advisor_now), count=copy.bdi(accounts)
            )
            if accounts
            else ""
        ),
        unrouted=not accounts and not assigned_reachable,
        current=current,
        points=[
            _point_view(point, language, current.get("fingerprint", ""))
            for point in case.points.order_by("created_at")
        ],
        thread=_thread(case, language),
        history=_history(case, language),
        offered=offered,
        view_only=(
            scopy.refusal("VIEWS_ONLY", language)
            if staff.on(case).role == service.VIEWS_ONLY
            else ""
        ),
        taking_over=taking_over,
        language_hint=scopy.text(
            "language_hint",
            language,
            name=_language_name(case.submitted_language, language),
        )
        if case.submitted_language in ("ar", "en")
        else "",
        text_hint=scopy.text("text_hint", language, max=text_max),
        text_max=service.STAFF_TEXT_MAX_CHARS,
        templates=[(key, scopy.template_name(key, language)) for key in copy.REPLY_TEMPLATES],
        advisors=_advisors_to_assign(case) if offered["assign"] else [],
        close_reasons=[
            (code, scopy.close_reason_label(code, language)) for code in service.STAFF_CLOSE_REASONS
        ],
        notice=notice,
        errors=errors,
        error_for={error["field"]: error for error in errors if error.get("field")},
        values=values or {},
        refused_action=refused_action if refused_action in _ACTIONS else "",
        empty_text=t["case_none"],
    )
    template = (
        "core/partials/ttfs_beside.html" if beside else "core/staff_timetable_feedback_case.html"
    )
    return render(request, template, context, status=status)


def _advisors_to_assign(case: TimetableFeedback) -> list[tuple[str, str]]:
    """The advisors a case can be handed to, by their names: those somebody signs in as, but the
    one it is assigned to already."""
    accounts = service.advisors_with_accounts()
    accounts.pop(str(case.assigned_advisor_id or "").strip(), None)
    names = names_of_advisors(accounts)
    found = [(one, names[one] if names[one] != one else accounts[one][0] or one) for one in names]
    return sorted(found, key=lambda pair: pair[1])


def _notice(request: HttpRequest, case: TimetableFeedback, language: str) -> object:
    for message in messages.get_messages(request):
        if NOTICE_TAG in message.tags and message.message in scopy.NOTICE:
            return scopy.notice(message.message, language, advisor=_assigned_to(case))
    return ""


def _assigned_to(case: TimetableFeedback | None) -> SafeString:
    """Whom a case is assigned to, by name."""
    advisor = str(case.assigned_advisor_id or "").strip() if case else ""
    return request_words.person(names_of_advisors([advisor]).get(advisor, ""))


def _list_notice(request: HttpRequest, language: str) -> dict[str, Any] | None:
    """What was just done to a case from beside the list, and which case it was."""
    for message in messages.get_messages(request):
        tag, _, reference = str(message.extra_tags or "").partition(" ")
        if tag != NOTICE_TAG or message.message not in scopy.NOTICE:
            continue
        case = TimetableFeedback.objects.filter(reference=reference).first()
        return {
            "reference": reference,
            "said": scopy.notice(message.message, language, advisor=_assigned_to(case)),
        }
    return None


@never_cache
@require_GET
def case_view(request: HttpRequest, reference: str) -> HttpResponse:
    begun = _begin(request)
    if isinstance(begun, HttpResponse):
        return begun
    language, staff = begun
    case = _case(request, language, staff, reference)
    if isinstance(case, HttpResponse):
        return case
    # "1" is a case somebody pressed in the list. "first" is the one the list shows by itself:
    # nobody has opened it, and its history says so.
    beside = request.GET.get("beside")
    if beside != "first":
        service.record_view(staff, case)
    log_audit_event(
        request,
        action="timetable_feedback.case_view",
        status="allow",
        details={"reference": case.reference, "student_id": case.student_id},
    )
    if beside:
        return case_page(request, case, staff=staff, language=language, beside=True)
    return case_page(
        request, case, staff=staff, language=language, notice=_notice(request, case, language)
    )


# ---------------------------------------------------------------------------
# Acting on one case
# ---------------------------------------------------------------------------

#: Each action: what it does with the POST, and the notice it leaves.
_ACTIONS: dict[str, tuple[Callable[[service.Staff, str, QueryDict, str], object], str]] = {
    "take": (lambda s, ref, post, body: service.take(s, ref, version=post.get("version")), "TAKEN"),
    "note": (
        lambda s, ref, post, body: service.add_note(s, ref, version=post.get("version"), body=body),
        "NOTE_ADDED",
    ),
    "ask": (
        lambda s, ref, post, body: service.ask(s, ref, version=post.get("version"), body=body),
        "ASKED",
    ),
    "answer": (
        lambda s, ref, post, body: service.answer(
            s,
            ref,
            version=post.get("version"),
            body=body,
            template=str(post.get("template") or ""),
        ),
        "ANSWERED",
    ),
    "forward": (
        lambda s, ref, post, body: service.forward(s, ref, version=post.get("version"), body=body),
        "FORWARDED",
    ),
    "close": (
        lambda s, ref, post, body: service.close(
            s, ref, version=post.get("version"), reason=post.get("reason"), body=body
        ),
        "CLOSED",
    ),
    "assign": (
        lambda s, ref, post, body: service.assign(
            s, ref, version=post.get("version"), advisor_id=post.get("advisor_id")
        ),
        "ASSIGNED",
    ),
}


def _refused_page(
    request: HttpRequest,
    refused: workflow.WorkflowRefused,
    *,
    case: TimetableFeedback,
    staff: service.Staff,
    language: str,
    field: str,
    values: dict[str, str],
    action: str = "",
) -> HttpResponse:
    """The case again, as it is now, with the refusal: read again through the
    person's scope, which may have changed since the case was first read."""
    fresh = _in_scope_now(staff, case) if refused.code != "CASE_NOT_FOUND" else None
    if fresh is None:
        return _unavailable(
            request, language, status=404, message=scopy.refusal("CASE_NOT_FOUND", language)
        )
    case = fresh
    errors = [
        {
            "field": field if refused.code in _TEXT_CODES else _FIELD_OF_CODE.get(refused.code, ""),
            "html": scopy.refusal(refused.code, language),
            "changed_by": _last_change(case, language) if refused.code == "CASE_CHANGED" else "",
        }
    ]
    return case_page(
        request,
        case,
        staff=staff,
        language=language,
        errors=errors,
        values=values,
        status=refused.status,
        refused_action=action,
    )


@never_cache
@require_POST
def action_view(request: HttpRequest, reference: str) -> HttpResponse:
    begun = _begin(request)
    if isinstance(begun, HttpResponse):
        return begun
    language, staff = begun
    case = _case(request, language, staff, reference)
    if isinstance(case, HttpResponse):
        return case
    guards.keep_same(request)
    action = str(request.POST.get("action") or "")
    body = _normalise_newlines(request.POST.get("body"))
    values = {f"{action}_body": body} if action in _ACTIONS else {}
    if action == "close":
        values["close_reason"] = str(request.POST.get("reason") or "")
    if action == "assign":
        values["assign_advisor"] = str(request.POST.get("advisor_id") or "")
    if action == "answer":
        values["answer_template"] = str(request.POST.get("template") or "")
    try:
        if action not in _ACTIONS:
            raise workflow.WorkflowRefused("NOT_ALLOWED", status=400)
        act, notice_code = _ACTIONS[action]
        act(staff, case.reference, request.POST, body)
    except workflow.WorkflowRefused as refused:
        log_audit_event(
            request,
            action=f"timetable_feedback.{action or 'unknown'}",
            status="deny",
            details={"reference": case.reference, "reason_code": refused.code},
        )
        return _refused_page(
            request,
            refused,
            case=case,
            staff=staff,
            language=language,
            field=f"{action}_body",
            values=values,
            action=action,
        )
    log_audit_event(
        request,
        action=f"timetable_feedback.{action}",
        status="success",
        details={"reference": case.reference},
    )
    messages.add_message(
        request, messages.SUCCESS, notice_code, extra_tags=f"{NOTICE_TAG} {case.reference}"
    )
    if "list" in request.POST:
        # Done beside the list: back to it, narrowed as it was.
        filters = _Filters.read(QueryDict(request.POST["list"].lstrip("?")), staff)
        query = filters.query_for(page=filters.page if filters.page != "1" else "")
        return redirect(f"{reverse('staff_timetable_feedback_queue')}?{query}")
    return redirect("staff_timetable_feedback_case", reference=case.reference)


# ---------------------------------------------------------------------------
# Removing words
# ---------------------------------------------------------------------------


def _uuid(value: object) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value or ""))
    except ValueError:
        return None


def _redaction_target(case: TimetableFeedback, query: QueryDict) -> tuple[str, str, str] | None:
    """(kind, id, text) for the message or point named in ``query``, within the case;
    None for anything else, text that is not an id included."""
    if query.get("message"):
        message_id = _uuid(query.get("message"))
        message = case.messages.filter(pk=message_id).first() if message_id else None
        return ("message", str(message_id), message.body) if message else None
    point_id = _uuid(query.get("point"))
    point = case.points.filter(pk=point_id).first() if point_id else None
    return ("point", str(point_id), point.note) if point and point.note else None


@never_cache
@require_http_methods(["GET", "POST"])
def redact_view(request: HttpRequest, reference: str) -> HttpResponse:
    begun = _begin(request)
    if isinstance(begun, HttpResponse):
        return begun
    language, staff = begun
    case = _case(request, language, staff, reference)
    if isinstance(case, HttpResponse):
        return case
    if not staff.has_department_powers(case):
        return _unavailable(
            request, language, status=403, message=scopy.refusal("DEPARTMENT_ONLY", language)
        )
    guards.keep_same(request)
    query = request.POST if request.method == "POST" else request.GET
    target = _redaction_target(case, query)
    if target is None:
        return _unavailable(
            request,
            language,
            status=404,
            message=scopy.refusal("REDACT_TARGET_NOT_FOUND", language),
        )
    kind, target_id, current_text = target
    remove = _normalise_newlines(request.POST.get("remove")) if request.method == "POST" else ""
    errors: list[dict[str, Any]] = []
    status = 200
    if request.method == "POST":
        try:
            service.redact(
                staff,
                case.reference,
                version=request.POST.get("version"),
                remove=remove,
                message_id=target_id if kind == "message" else None,
                point_id=target_id if kind == "point" else None,
            )
        except workflow.WorkflowRefused as refused:
            log_audit_event(
                request,
                action="timetable_feedback.redact",
                status="deny",
                details={"reference": case.reference, "reason_code": refused.code},
            )
            fresh = _in_scope_now(staff, case) if refused.code != "CASE_NOT_FOUND" else None
            if fresh is None:
                return _unavailable(
                    request,
                    language,
                    status=404,
                    message=scopy.refusal("CASE_NOT_FOUND", language),
                )
            case = fresh
            target = _redaction_target(case, query)
            current_text = target[2] if target else current_text
            errors = [
                {
                    "id": "ttfsError-0",
                    "field": "remove" if refused.code.startswith("REDACT_") else "",
                    "html": scopy.refusal(refused.code, language),
                    "changed_by": (
                        _last_change(case, language) if refused.code == "CASE_CHANGED" else ""
                    ),
                }
            ]
            status = refused.status
        else:
            log_audit_event(
                request,
                action="timetable_feedback.redact",
                status="success",
                details={"reference": case.reference, "target": kind, "target_id": target_id},
            )
            messages.add_message(request, messages.SUCCESS, "REDACTED", extra_tags=NOTICE_TAG)
            return redirect("staff_timetable_feedback_case", reference=case.reference)
    what = scopy.strings(language)["redact_message" if kind == "message" else "redact_point"]
    return render(
        request,
        "core/staff_timetable_feedback_redact.html",
        _context(
            request,
            language,
            case={"reference": case.reference, "version": case.version},
            title=scopy.text("redact_title", language, reference=copy.bdi(case.reference)),
            page_title=scopy.plain("redact_title", language, reference=case.reference),
            intro=scopy.text("redact_intro", language, marker=copy.bdi(service.REDACTION_MARKER)),
            what=what,
            kind=kind,
            target_id=target_id,
            current_text=current_text,
            remove=remove,
            errors=errors,
            error_for={error["field"]: error for error in errors if error.get("field")},
        ),
        status=status,
    )


# ---------------------------------------------------------------------------
# Many cases at once
# ---------------------------------------------------------------------------


@never_cache
@require_POST
def bulk_view(request: HttpRequest) -> HttpResponse:
    begun = _begin(request)
    if isinstance(begun, HttpResponse):
        return begun
    language, staff = begun
    guards.keep_same(request)
    picks = service.bulk_picks(request.POST.getlist("pick"))
    action = str(request.POST.get("bulk") or "")
    outcomes: list[service.BulkOutcome] = []
    error: object = ""
    status = 200
    try:
        if action == "answer":
            outcomes = service.bulk_answer(
                staff, picks, template=str(request.POST.get("template") or "")
            )
        elif action == "close":
            outcomes = service.bulk_close_duplicates(
                staff, picks, body=_normalise_newlines(request.POST.get("note"))
            )
        else:
            raise workflow.WorkflowRefused("NOT_ALLOWED", status=400)
    except workflow.WorkflowRefused as refused:
        error = scopy.refusal(refused.code, language)
        status = refused.status
    done = [outcome.reference for outcome in outcomes if not outcome.refused]
    skipped = [
        {"reference": outcome.reference, "why": scopy.refusal(outcome.refused, language)}
        for outcome in outcomes
        if outcome.refused
    ]
    log_audit_event(
        request,
        action=f"timetable_feedback.bulk_{action or 'unknown'}",
        status="success" if not error else "deny",
        details={
            "done": done,
            "skipped": [outcome.reference for outcome in outcomes if outcome.refused],
        },
    )
    return render(
        request,
        "core/staff_timetable_feedback_bulk.html",
        _context(
            request,
            language,
            error=error,
            done=done,
            skipped=skipped,
            done_count=scopy.text("bulk_done", language, count=copy.bdi(len(done))),
            skipped_count=scopy.text("bulk_skipped", language, count=copy.bdi(len(skipped))),
        ),
        status=status,
    )


# ---------------------------------------------------------------------------
# The guide
# ---------------------------------------------------------------------------


@never_cache
@require_GET
def guide_view(request: HttpRequest) -> HttpResponse:
    begun = _begin(request)
    if isinstance(begun, HttpResponse):
        return begun
    language, _staff = begun
    days = copy.count_text(int(settings.TIMETABLE_FEEDBACK_ANSWER_REOPEN_DAYS), "day", language)
    return render(
        request,
        "core/staff_timetable_feedback_guide.html",
        _context(
            request,
            language,
            steps=[
                {
                    "title": scopy.fill(title, language),
                    "body": scopy.fill(body, language, days=days),
                }
                for title, body in scopy.GUIDE_STEPS
            ],
            reasons=[
                {
                    "reason": scopy.reason_label(code, language),
                    "advice": scopy.fill(advice, language),
                }
                for code, advice in scopy.GUIDE_REASONS.items()
            ],
            rules=[scopy.fill(rule, language) for rule in scopy.GUIDE_RULES],
        ),
    )


# ---------------------------------------------------------------------------
# The report
# ---------------------------------------------------------------------------

#: The statuses in the order a case moves through them, for "where the cases are".
_STATUS_ORDER = (
    TimetableFeedback.Status.SUBMITTED,
    TimetableFeedback.Status.IN_REVIEW,
    TimetableFeedback.Status.NEEDS_INFORMATION,
    TimetableFeedback.Status.FORWARDED,
    TimetableFeedback.Status.ANSWERED,
    TimetableFeedback.Status.CLOSED,
    TimetableFeedback.Status.WITHDRAWN,
)


def _queue_link(**params: object) -> str:
    """The queue narrowed to ``params``, across every tab: the report's way in."""
    query = QueryDict(mutable=True)
    query["tab"] = "all"
    query["from"] = "report"
    for key, value in params.items():
        if value:
            query[key] = str(value)
    return f"{reverse('staff_timetable_feedback_queue')}?{query.urlencode()}"


def _export_link(filters: report.Filters) -> str:
    """The workbook of exactly what the page shows: the same narrowing, the term
    included even when it is every term, so the file never falls back to another."""
    query = QueryDict(mutable=True)
    query["term"] = filters.term_value
    for key, value in (
        ("programme", filters.programme),
        ("reason", filters.reason),
        ("window", filters.window),
    ):
        if value:
            query[key] = value
    return f"{reverse('staff_timetable_feedback_report_export')}?{query.urlencode()}"


def _share(part: int, whole: int) -> int:
    """A whole percentage; 0 when there is nothing to share."""
    return round(100 * part / whole) if whole else 0


def _bar(value: int, top: int) -> int:
    """A bar's length out of 100. Anything above nothing shows at least a sliver."""
    if value <= 0 or top <= 0:
        return 0
    return max(2, round(100 * value / top))


def _median_wait(hours: float | None, language: str) -> tuple[str, str]:
    """The median wait for a first action, as (value, unit)."""
    t = scopy.strings(language)
    if hours is None:
        return "–", ""
    if hours < 1:
        return t["kpi_less_than_one"], t["kpi_in_hours"]
    if hours <= 72:
        return str(round(hours)), t["kpi_in_hours"]
    return f"{hours / 24:.1f}", t["kpi_in_days"]


def _scope_by_roles(staff: service.Staff, language: str) -> object:
    assert staff.access is not None  # nosec B101
    area = staff.access.area(REQUESTS_VIEW)
    if not area:
        return scopy.strings(language)["report_scope_advisor"]
    if staff.access.students(REQUESTS_VIEW) == Q():
        return scopy.strings(language)["report_scope_admin"]
    key = "report_scope_both" if staff.advisor_id else "report_scope_department"
    return scopy.text(key, language, programmes=copy.bdi(describe(area, arabic=language == "ar")))


def _scope_line(staff: service.Staff, language: str) -> object:
    if staff.access is not None:
        return _scope_by_roles(staff, language)
    if staff.role == ROLE_GENERAL_ADVISOR:
        return scopy.text(
            "report_scope_department",
            language,
            programmes=copy.bdi(scopy.strings(language)["list_separator"].join(staff.departments)),
        )
    if staff.is_department:
        return scopy.strings(language)["report_scope_admin"]
    return scopy.strings(language)["report_scope_advisor"]


def _made_of(key: str, language: str, **numbers: int) -> list[SafeString]:
    """What a figure is made of, a part at a time, each with its number."""
    return [
        scopy.fill(words, language, n=copy.bdi(numbers[part]))
        for part, words in scopy.MADE_OF[key].items()
    ]


def _kpis(data: report.Report, language: str) -> list[dict[str, Any]]:
    t = scopy.strings(language)
    totals, response = data.totals, data.response
    wait, unit = _median_wait(response.median_hours, language)
    judged = response.helpful_yes + response.helpful_no
    return [
        {
            "id": "students",
            "label": t["kpi_students"],
            "value": totals.students,
            # The cases still saying what students ask, as the programme table counts them;
            # withdrawn ones show in "where the cases are".
            "more": _made_of("students", language, cases=totals.live_cases, points=totals.points),
        },
        {
            "id": "open",
            "label": t["kpi_open"],
            "value": totals.open,
            "more": _made_of(
                "open",
                language,
                staff=totals.waiting_on_staff,
                student=totals.waiting_on_student,
                department=totals.with_department,
            ),
        },
        {
            "id": "untouched",
            "label": t["kpi_untouched"],
            "value": totals.untouched,
            "tone": "warning" if totals.untouched else "",
        },
        {
            "id": "first-action",
            "label": t["kpi_first_action"],
            "value": wait,
            "unit": unit,
            "more": _made_of(
                "first_action", language, acted=response.acted_on, prompt=response.prompt
            ),
        },
        {
            "id": "helpful",
            "label": t["kpi_helpful"],
            "value": f"{_share(response.helpful_yes, judged)}%" if judged else "–",
            "more": _made_of("helpful", language, yes=response.helpful_yes, no=response.helpful_no)
            if judged
            else [t["kpi_no_data"]],
        },
        {
            "id": "registered",
            "label": t["kpi_registered"],
            "value": totals.registered_students,
        },
        {
            "id": "graduating",
            "label": t["kpi_graduating"],
            "value": totals.graduating_students,
        },
    ]


@never_cache
@require_GET
def report_export_view(request: HttpRequest) -> HttpResponse:
    """The report the page shows, narrowed the same way, as a workbook to keep.

    Over the same scope as the page, never more; every download is audited with
    what it was narrowed to."""
    begun = _begin(request)
    if isinstance(begun, HttpResponse):
        return begun
    language, staff = begun
    content, name, data = report_export.build_workbook(staff, request.GET, language=language)
    log_audit_event(
        request,
        action="timetable_feedback.report_export",
        status="success",
        details={
            "term": data.filters.term,
            "programme": data.filters.programme,
            "reason": data.filters.reason,
            "window": data.filters.window,
            "cases": data.totals.cases,
        },
    )
    response = HttpResponse(
        content,
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = f'attachment; filename="{name}"'
    return response


@never_cache
@require_GET
def report_view(request: HttpRequest) -> HttpResponse:
    begun = _begin(request)
    if isinstance(begun, HttpResponse):
        return begun
    language, staff = begun
    t = scopy.strings(language)
    data = report.build(staff, request.GET)
    narrowed = data.filters
    # Every link carries what the report is narrowed to; the queue reads it with the
    # report's own conditions, so it lists exactly the cases a row counted.
    common = {
        "term": narrowed.term,
        "window": narrowed.window,
        "sent_programme": narrowed.programme,
    }

    top_reason = max((row.students for row in data.reasons), default=0)
    reasons = [
        {
            "code": row.code,
            "label": scopy.reason_label(row.code, language),
            "students": row.students,
            "points": row.points,
            "share": _share(row.students, data.totals.students),
            "bar": _bar(row.students, top_reason),
            "url": _queue_link(reason=row.code, **common),
        }
        for row in data.reasons
    ]
    top_status = max(data.by_status.values(), default=0)
    statuses = [
        {
            "code": code,
            "label": scopy.status_label(code, language),
            "count": data.by_status.get(code, 0),
            "bar": _bar(data.by_status.get(code, 0), top_status),
        }
        for code in _STATUS_ORDER
    ]
    top_section = max((row.students for row in data.sections), default=0)
    sections = [
        {
            "course_code": row.course_code,
            "course_name": row.course_name,
            "section": row.section,
            "students": row.students,
            "points": row.points,
            "bar": _bar(row.students, top_section),
            "issues": [(scopy.reason_label(code, language), n) for code, n in row.reasons],
            "moves": row.moves,
            "registered": row.registered_students,
            "link_label": scopy.text(
                "report_see_cases_about",
                language,
                what=copy.bdi(f"{row.course_code} {row.section}"),
            ),
            "url": _queue_link(
                course=row.course_identity,
                section=row.section,
                reason=narrowed.reason,
                **common,
            ),
        }
        for row in data.sections
    ]
    top_day = max((n for _day, n in data.timeline), default=0)
    busiest = max(data.timeline, key=lambda pair: pair[1], default=None)
    timeline = []
    for day, n in data.timeline:
        height = _bar(n, top_day)
        timeline.append(
            {
                "day": day.isoformat(),
                "said": day_said(day, language),
                "count": n,
                "height": height,
                "gap": 100 - height,
            }
        )
    sent = sum(n for _day, n in data.timeline)
    period = copy.count_text(len(data.timeline), "day", language)
    return render(
        request,
        "core/staff_timetable_feedback_report.html",
        _context(
            request,
            language,
            staff=staff,
            filters=narrowed,
            narrowed=bool(request.GET.keys() & {"term", "programme", "reason", "window"}),
            scope=_scope_line(staff, language),
            export_url=_export_link(narrowed),
            terms=data.terms,
            every_term=report.EVERY_TERM,
            programmes=data.programmes,
            reason_choices=[(code, scopy.reason_label(code, language)) for code in scopy.REASON],
            windows=[("", t["report_window_all"])]
            + [(days, t[f"report_window_{days}"]) for days in report.WINDOWS],
            report_empty=data.empty,
            kpis=_kpis(data, language),
            reasons=reasons,
            statuses=statuses,
            sections=sections,
            sections_more=(
                scopy.text("report_sections_more", language, count=copy.bdi(data.sections_more))
                if data.sections_more
                else ""
            ),
            moves=[
                {
                    "course_code": row.course_code,
                    "course_name": row.course_name,
                    "from": row.section_from,
                    "to": row.section_to,
                    "students": row.students,
                    "url": _queue_link(
                        course=row.course_identity,
                        section=row.section_from,
                        reason=TimetableFeedbackPoint.Reason.PREFER_OTHER_SECTION,
                        **common,
                    ),
                }
                for row in data.moves
            ],
            missing=data.missing,
            missing_url=_queue_link(reason=TimetableFeedbackPoint.Reason.MISSING_COURSE, **common),
            by_programme=[
                {
                    "programme": row.programme,
                    "students": row.students,
                    "cases": row.cases,
                    "open": row.open,
                    "waiting": row.waiting_on_staff,
                    "answered": row.answered,
                    "top_issue": scopy.reason_label(row.top_reason, language)
                    if row.top_reason
                    else "",
                    "url": _queue_link(
                        **{**common, "sent_programme": row.programme},
                        reason=narrowed.reason,
                    ),
                }
                for row in data.by_programme
            ],
            timeline=timeline,
            timeline_summary=(
                scopy.text(
                    "report_timeline_summary",
                    language,
                    period=period,
                    total=copy.bdi(sent),
                    day=day_said(busiest[0], language),
                    count=copy.bdi(busiest[1]),
                )
                if busiest and busiest[1]
                else scopy.text("report_timeline_quiet", language, period=period)
            ),
        ),
    )
