"""What waits today: the first page of a member of staff.

Whoever is in charge of programmes reads one row for each kind of work: what waits on them, what
waits in all they are in charge of, and the way to it (``needs_action``). An advisor of their own
students reads who waits, the longest first, with what each one asks (``waiting_for_you``), and
which of their students need a look, with the reason in words (``need_attention``).

The page is a help and decides nothing. Every part stands for itself: one that fails is logged and
left out, and never takes the page down with it.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping, Sequence
from datetime import date, datetime
from typing import Any, TypeVar

from django.db.models import Count, Min, Prefetch, Q
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html, format_html_join
from django.utils.safestring import SafeString

from core.models import (
    AdvisorEscalation,
    ServiceRequest,
    Student,
    TimetableFeedback,
    TimetableFeedbackPoint,
    TimetableRequest,
    TimetableRequestChange,
)
from core.services import advisor_inbox_copy, registration_day, section_moves_copy
from core.services import timetable_feedback_staff as feedback_staff
from core.services import timetable_feedback_staff_copy as feedback_copy
from core.services import timetable_request_staff as request_staff
from core.services import timetable_request_wait as wait
from core.services.access.resolver import access_of
from core.services.advisor_inbox import visible_cases
from core.services.advisors import list_students_by_advisor
from core.services.extensions import requests as service_requests
from core.services.extensions.registry import EXTENSIONS
from core.services.readable_names import person_name
from core.services.timetable_request_copy import day_html
from core.staff_timetable_request_views import _list_rows

logger = logging.getLogger(__name__)

Row = dict[str, Any]
T = TypeVar("T")

#: How many of each kind an advisor's list shows. The checks of a request read a whole week, so
#: the rest stays on its own page, one link away.
MOST_WAITING = 10
MOST_ATTENTION = 6
MOST_MISSING = 3

#: A question waits for an advisor until one has answered it.
_QUESTION_WAITS = (AdvisorEscalation.Status.OPEN, AdvisorEscalation.Status.ASSIGNED)
_FEEDBACK_WAITS = (*feedback_staff.WAITING_ON_STAFF, TimetableFeedback.Status.FORWARDED)

#: (English, Arabic)
WORDS: dict[str, tuple[str, str]] = {
    "requests": ("Timetable requests", "طلبات الجداول"),
    "feedback": ("Timetable feedback", "ملاحظات الجداول"),
    "questions": ("Escalated cases", "الحالات المحالة"),
    "rooms": ("Meetings without a room", "لقاءات بلا قاعة"),
    "clashes": ("Students with a clash", "طلاب لديهم تعارض"),
    "hours": ("Students with no hours", "طلاب بلا ساعات"),
    "gpa": ("GPA below 2.0", "المعدل أقل من 2.0"),
    "audit": ("Audit log", "سجل التدقيق"),
    "final": ("{n} in their final term", "في الفصل الأخير: {n}"),
    "unanswered": ("{n} without a reply", "بلا رد: {n}"),
    "pairs": ("{n} clashes between boards", "تعارضات شعب بين اللوحات: {n}"),
    "chain": ("The chain is broken at entry {n}", "السلسلة معطوبة عند السجل {n}"),
    "today": ("Today", "اليوم"),
    # An advisor's list
    "tab_all": ("All", "الكل"),
    "tab_requests": ("Timetable requests", "طلبات الجداول"),
    "tab_feedback": ("Timetable feedback", "ملاحظات الجداول"),
    "tab_questions": ("Questions", "الأسئلة"),
    "kind_requests": ("Timetable change", "تعديل الجدول"),
    "kind_feedback": ("Timetable feedback", "ملاحظة على الجدول"),
    "kind_questions": ("Question", "سؤال"),
    "all_requests": ("All {n} timetable requests", "كل طلبات الجداول: {n}"),
    "all_feedback": ("All {n} feedback cases", "كل ملاحظات الجداول: {n}"),
    "all_questions": ("All {n} questions", "كل الأسئلة: {n}"),
    "and_more": ("and {n} more", "وغيرها: {n}"),
    # Why a student needs a look
    "gpa_is": ("GPA {n}", "المعدل {n}"),
    "no_hours": ("No registered hours", "بلا ساعات مسجّلة"),
    "and_no_hours": ("no registered hours", "بلا ساعات مسجّلة"),
    "missing": ("Missing {n}", "مقررات ناقصة: {n}"),
    "and_missing": ("missing {n}", "مقررات ناقصة: {n}"),
    "comma": (", ", "، "),
}


def _say(key: str, language: str, **values: object) -> str:
    text = WORDS[key][language == "ar"]
    return format_html(text, **values) if values else text


def _number(value: object) -> SafeString:
    """A number, or a code, in a sentence of either direction."""
    return format_html('<bdi dir="ltr">{}</bdi>', value)


def _join(parts: Sequence[object], language: str) -> SafeString:
    return format_html_join(WORDS["comma"][language == "ar"], "{}", ((one,) for one in parts))


def _days(came: datetime | date | None, now: datetime) -> int | None:
    if came is None:
        return None
    day = timezone.localdate(came) if isinstance(came, datetime) else came
    return max(0, (timezone.localdate(now) - day).days)


def _days_text(days: int | None, language: str) -> str:
    if days is None:
        return ""
    return section_moves_copy.days_text(days, language) if days else _say("today", language)


def _or(otherwise: T, part: Callable[..., T], *args: Any) -> T:
    try:
        return part(*args)
    except Exception:  # noqa: BLE001 - a part of this page must never take the page down
        logger.exception("the first page: %s failed", part.__name__)
        return otherwise


def _opens(sidebar: Mapping[str, Any], flag: str) -> bool:
    """Whether the menu would show the link behind ``flag``: with the older rules it always did."""
    return not sidebar.get("roles_decide") or bool(sidebar.get(flag))


# ---------------------------------------------------------------------------
# Whoever is in charge of programmes
# ---------------------------------------------------------------------------


def _row(key: str, name: object, url: str, **facts: Any) -> Row:
    """One kind of work. ``yours`` and ``everyones`` are None where there is no such number."""
    return {
        "key": key,
        "name": name,
        "url": url,
        "yours": None,
        "everyones": None,
        "note": "",
        "oldest": "",
        "tone": "",
        **facts,
    }


def _audit_row(sidebar: Mapping[str, Any], center: Mapping[str, Any], language: str) -> list[Row]:
    """Only when something is wrong with it."""
    audit = center["audit"]
    if audit["ok"] or not _opens(sidebar, "nav_audit"):
        return []
    broken = [_number(one) for one in audit["invalid_ids"][:MOST_MISSING]]
    return [
        _row(
            "audit",
            _say("audit", language),
            reverse("audit_explorer_page"),
            everyones=len(audit["invalid_ids"]),
            note=_say("chain", language, n=_join(broken, language)),
            tone="critical",
        )
    ]


def _requests_row(
    sidebar: Mapping[str, Any], asks: Mapping[str, Any] | None, language: str
) -> list[Row]:
    """The same numbers as the page that adds the requests up."""
    if not (sidebar["can_timetable_requests_staff"] or asks):
        return []
    sums = asks["sums"] if asks else None
    # Nothing waits on somebody who only reads them: the sums are their page.
    reads = bool(sidebar["only_reads_requests"])
    final = sums.final if sums else 0
    return [
        _row(
            "requests",
            _say("requests", language),
            reverse("timetable_request_demand" if reads else "staff_timetable_requests"),
            yours=None if reads else sidebar["timetable_requests_staff_count"],
            everyones=sums.waiting if sums else None,
            note=_say("final", language, n=_number(final)) if final else "",
            oldest=_days_text(sums.oldest if sums else None, language),
        )
    ]


def _service_rows(user: Any, sidebar: Mapping[str, Any], language: str, now: datetime) -> list[Row]:
    rows = []
    for link in sidebar.get("service_links") or []:
        cases = service_requests.visible_to(access_of(user), EXTENSIONS[link["key"]])
        found = cases.filter(status=ServiceRequest.Status.WAITING).aggregate(
            n=Count("pk"), came=Min("waiting_since")
        )
        rows.append(
            _row(
                link["key"],
                link["name"],
                link["url"],
                yours=link["waiting"],
                everyones=found["n"],
                oldest=_days_text(_days(found["came"], now), language),
            )
        )
    return rows


def _feedback_row(user: Any, sidebar: Mapping[str, Any], language: str, now: datetime) -> list[Row]:
    if not sidebar["can_timetable_feedback_staff"]:
        return []
    cases = feedback_staff.visible_to(feedback_staff.staff_of(user))
    found = cases.filter(status__in=_FEEDBACK_WAITS).aggregate(
        n=Count("pk"),
        silent=Count("pk", filter=Q(first_staff_action_at__isnull=True)),
        came=Min("created_at"),
    )
    silent = found["silent"]
    return [
        _row(
            "feedback",
            _say("feedback", language),
            reverse("staff_timetable_feedback_queue"),
            yours=sidebar["timetable_feedback_staff_count"],
            everyones=found["n"],
            note=_say("unanswered", language, n=_number(silent)) if silent else "",
            oldest=_days_text(_days(found["came"], now), language),
        )
    ]


def _questions_row(
    user: Any, sidebar: Mapping[str, Any], language: str, now: datetime
) -> list[Row]:
    if not sidebar["can_advisor_inbox"]:
        return []
    advisor = str(sidebar["user_advisor_id"] or "").strip()
    yours = Q(pk__in=[])
    if advisor:
        students = Student.objects.filter(advisor_id=advisor).values("student_id")
        yours = Q(assigned_adviser_id=advisor) | Q(student_id__in=students)
    found = (
        visible_cases(user)
        .filter(status__in=_QUESTION_WAITS)
        .aggregate(n=Count("pk"), yours=Count("pk", filter=yours), came=Min("created_at"))
    )
    return [
        _row(
            "questions",
            _say("questions", language),
            reverse("advisor_inbox"),
            yours=found["yours"] if advisor else None,
            everyones=found["n"],
            oldest=_days_text(_days(found["came"], now), language),
        )
    ]


def _timetable_rows(
    sidebar: Mapping[str, Any], center: Mapping[str, Any], language: str
) -> list[Row]:
    """What is still to do in the timetable somebody worked on last."""
    latest = center["timetable"]
    if not (_opens(sidebar, "nav_timetables") and latest["has_scenario"]):
        return []
    clashes = latest["cross_board_clashes"]
    rooms = _row(
        "rooms",
        _say("rooms", language),
        latest["split_url"],
        everyones=latest["unassigned_rooms"],
        note=format_html("<bdi>{}</bdi>", latest["name"]),
    )
    students = _row(
        "clashes",
        _say("clashes", language),
        latest["split_url"],
        everyones=latest["cross_board_affected_students"],
        note=_say("pairs", language, n=_number(clashes)) if clashes else "",
    )
    return [rooms, students]


def _student_rows(
    sidebar: Mapping[str, Any], center: Mapping[str, Any], language: str
) -> list[Row]:
    kpis = center["kpis"]
    rows = []
    if _opens(sidebar, "nav_batch"):
        rows.append(_row("hours", _say("hours", language), "#debug", everyones=kpis["zero_load"]))
    final = kpis["low_gpa_final"]
    rows.append(
        _row(
            "gpa",
            _say("gpa", language),
            "/advisor-portfolio/",
            everyones=kpis["low_gpa"],
            note=_say("final", language, n=_number(final)) if final else "",
        )
    )
    return rows


def needs_action(
    user: Any,
    sidebar: Mapping[str, Any],
    center: Mapping[str, Any],
    asks: Mapping[str, Any] | None,
    language: str,
    now: datetime,
) -> list[Row]:
    """The kinds of work, in an order that stays, so each one is found where it was yesterday."""
    nothing: list[Row] = []
    return [
        *_or(nothing, _audit_row, sidebar, center, language),
        *_or(nothing, _requests_row, sidebar, asks, language),
        *_or(nothing, _service_rows, user, sidebar, language, now),
        *_or(nothing, _feedback_row, user, sidebar, language, now),
        *_or(nothing, _questions_row, user, sidebar, language, now),
        *_or(nothing, _timetable_rows, sidebar, center, language),
        *_or(nothing, _student_rows, sidebar, center, language),
    ]


# ---------------------------------------------------------------------------
# An advisor of their own students
# ---------------------------------------------------------------------------


def _waiting_row(kind: str, came: datetime, language: str, now: datetime, **facts: Any) -> Row:
    day = timezone.localdate(came)
    return {
        "kind": kind,
        "kind_name": _say(f"kind_{kind}", language),
        "came": came,
        "days": _days_text(_days(came, now), language),
        # One rule for everybody who waits: the third working day.
        "late": wait.late_from(day) <= timezone.localdate(now),
        "changes": [],
        "code": "",
        "says": "",
        "check": None,
        "tags": [],
        **facts,
    }


def _names(student_ids: Sequence[int]) -> dict[int, str]:
    rows = Student.objects.filter(student_id__in=student_ids).values_list("student_id", "name")
    return {student_id: person_name(name) for student_id, name in rows}


def _sections_of(change: TimetableRequestChange) -> str:
    """The sections a change goes between, "M1 › M3", or the only one it is about."""
    return " \u203a ".join(filter(None, (change.from_section, change.to_section)))


def _requests_waiting(user: Any, language: str, now: datetime) -> list[Row]:
    staff = request_staff.staff_of(user)
    if staff is None:
        return []
    cases = list(
        request_staff.in_tab(staff, "action")
        .select_related("handled_by")
        .prefetch_related("changes")[:MOST_WAITING]
    )
    again = wait.came_again(TimetableRequest.objects.filter(pk__in=[case.pk for case in cases]))
    return [
        _waiting_row(
            "requests",
            again.get(case.pk, case.created_at),
            language,
            now,
            url=row["url"],
            name=person_name(row["name"]),
            student_id=row["student_id"],
            changes=[
                {**shown, "sections": _sections_of(change)}
                for shown, change in zip(row["changes"], case.changes.all(), strict=True)
            ],
            check=row["check"],
            tags=row["tags"],
        )
        for case, row in zip(cases, _list_rows(staff, cases, language, now), strict=True)
    ]


def _feedback_waiting(user: Any, language: str, now: datetime) -> list[Row]:
    staff = feedback_staff.staff_of(user)
    if staff is None:
        return []
    points = TimetableFeedbackPoint.objects.filter(withdrawn_at__isnull=True)
    cases = list(
        feedback_staff.visible_to(staff)
        .filter(feedback_staff.needs_action_q(staff))
        .order_by("created_at")
        .prefetch_related(Prefetch("points", points.order_by("created_at"), to_attr="live_points"))[
            :MOST_WAITING
        ]
    )
    names = _names([case.student_id for case in cases])
    rows = []
    for case in cases:
        first, *others = case.live_points or [None]
        rows.append(
            _waiting_row(
                "feedback",
                case.created_at,
                language,
                now,
                url=reverse("staff_timetable_feedback_case", args=[case.reference]),
                name=names.get(case.student_id, ""),
                student_id=case.student_id,
                code=f"{first.course_key} {first.section_label}".strip() if first else "",
                says=feedback_copy.reason_label(first.reason_code, language) if first else "",
                others=_say("and_more", language, n=_number(len(others))) if others else "",
            )
        )
    return rows


def _questions_waiting(user: Any, language: str, now: datetime) -> list[Row]:
    cases = list(
        visible_cases(user).filter(status__in=_QUESTION_WAITS).order_by("created_at")[:MOST_WAITING]
    )
    names = _names([case.student_id for case in cases])
    return [
        _waiting_row(
            "questions",
            case.created_at,
            language,
            now,
            url=reverse("advisor_inbox_case", args=[case.reference]),
            name=names.get(case.student_id, ""),
            student_id=case.student_id,
            says=str((case.evidence_snapshot or {}).get("question") or "").strip()[:140]
            or advisor_inbox_copy.reason_label(case.reason_code, language),
        )
        for case in cases
    ]


def waiting_for_you(user: Any, sidebar: Mapping[str, Any], language: str, now: datetime) -> Row:
    """Who waits on an advisor, whatever they wait for, the longest first."""
    nothing: list[Row] = []
    kinds: list[tuple[str, int, str, Callable[[Any, str, datetime], list[Row]]]] = []
    if sidebar["can_timetable_requests_staff"]:
        count = int(sidebar["timetable_requests_staff_count"])
        kinds.append(("requests", count, "staff_timetable_requests", _requests_waiting))
    if sidebar["can_timetable_feedback_staff"]:
        count = int(sidebar["timetable_feedback_staff_count"])
        kinds.append(("feedback", count, "staff_timetable_feedback_queue", _feedback_waiting))
    if sidebar["can_advisor_inbox"]:
        count = int(sidebar["advisor_inbox_waiting"])
        kinds.append(("questions", count, "advisor_inbox", _questions_waiting))
    rows, tabs, more = [], [], []
    for key, count, page, read in kinds:
        found = _or(nothing, read, user, language, now) if count else []
        rows += found
        tabs.append({"key": key, "name": _say(f"tab_{key}", language), "count": count})
        if count > len(found):
            text = _say(f"all_{key}", language, n=_number(count))
            more.append({"key": key, "text": text, "url": reverse(page)})
    rows.sort(key=lambda row: row["came"])
    total = sum(tab["count"] for tab in tabs)
    return {
        "rows": rows,
        "total": total,
        "tabs": [{"key": "all", "name": _say("tab_all", language), "count": total}, *tabs]
        if len(tabs) > 1
        else [],
        "more": more,
    }


def _why(item: Mapping[str, Any], language: str) -> tuple[SafeString, str]:
    """The reasons of `list_students_by_advisor` in words, the heaviest first, with their tone."""
    reasons = set(item["attention_reasons"])
    said: list[str] = []
    if "low_gpa" in reasons:
        said.append(_say("gpa_is", language, n=_number(f"{float(item['gpa']):.2f}")))
        if standing := section_moves_copy.standing(str(item["status"] or ""), language):
            said.append(standing[:1].lower() + standing[1:])
    if "zero_current_term_hours" in reasons:
        said.append(_say("and_no_hours" if said else "no_hours", language))
    if "high_priority_missing" in reasons:
        codes = [str(one["course_code"]) for one in item["high_priority_missing_courses"]]
        listed: list[str] = [_number(code) for code in codes[:MOST_MISSING]]
        if len(codes) > MOST_MISSING:
            rest = _number(len(codes) - MOST_MISSING)
            listed.append(_say("and_more", language, n=rest))
        courses = _join(listed, language)
        said.append(_say("and_missing" if said else "missing", language, n=courses))
    tone = (
        "critical"
        if "low_gpa" in reasons
        else "warning"
        if "zero_current_term_hours" in reasons
        else ""
    )
    return _join(said, language), tone


def need_attention(advisor_id: str, language: str) -> Row | None:
    """The students of an advisor whom the list of their own page puts first."""
    if not advisor_id:
        return None
    found = list_students_by_advisor(
        advisor_id,
        focus="attention",
        forced_advisor_id=advisor_id,
        page=1,
        page_size=MOST_ATTENTION,
    )
    rows = []
    for item in found["items"]:
        why, tone = _why(item, language)
        rows.append(
            {
                "student_id": item["student_id"],
                "name": person_name(item["name"]),
                "why": why,
                "tone": tone,
            }
        )
    return {"count": found["shown_count"], "rows": rows}


def _last_day(language: str) -> SafeString | str:
    day = registration_day.of_planned_term()
    return day_html(day, language) if day else ""


def first_page_of(
    user: Any,
    sidebar: Mapping[str, Any],
    center: Mapping[str, Any],
    asks: Mapping[str, Any] | None,
    language: str,
    now: datetime,
) -> Row:
    """What the first page of ``user`` shows of today."""
    if not sidebar["own_students_only"]:
        return {"needs": needs_action(user, sidebar, center, asks, language, now)}
    advisor = str(sidebar["user_advisor_id"] or "").strip()
    return {
        "waiting": waiting_for_you(user, sidebar, language, now),
        "attention": _or(None, need_attention, advisor, language),
        "last_day": _or("", _last_day, language),
    }


__all__ = ["first_page_of", "need_attention", "needs_action", "waiting_for_you"]
