"""Student authentication: Uni ID -> email OTP -> lazy-provisioned session.
Separate from the advisor password login. No self-registration, no passwords.
"""

from __future__ import annotations

import logging
import math
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from functools import wraps
from typing import Any

from django.conf import settings
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from core.models import Course, Student, StudentTermSection
from core.services.academic_settings import load_defaults
from core.services.advisor_presentations import graduation_presentation_from_tool_results
from core.services.client_address import client_address
from core.services.course_identity import programme_course_names
from core.services.rbac import ROLE_STUDENT, get_user_scope
from core.services.recommender import recommend_next_courses
from core.services.strict_limit import Refusal, wait_text
from core.services.student_code_limits import give_back, reserve_code
from core.services.student_graduation import RECOMMENDED_CURRENT_TERM, build_graduation_report
from core.services.student_helpers import normalize_code
from core.services.student_home_cards import build_student_home_cards, progress_buckets
from core.services.student_identity import normalize_student_id, student_email
from core.services.student_otp import (
    CHANNEL_SENDGRID,
    CodeCheck,
    OTPError,
    issue_otp,
    mark_student_authentication,
    provision_student_user,
    verify_otp,
)
from core.services.student_sections import (
    arabic_term_section_course_names,
    prefer_arabic_course_names_in_payload,
)
from core.services.student_term_timetable import (
    StudentTermTimetable,
    TimetableUnavailable,
    read_student_term_timetable,
)
from core.services.student_unlock import build_unlock_report
from core.sidebar_context import get_sidebar_context
from core.student_timetable_feedback_views import home_feedback_entry
from core.student_timetable_request_views import home_request_entry

logger = logging.getLogger(__name__)
_MODEL_BACKEND = "django.contrib.auth.backends.ModelBackend"


def _request_prefers_arabic(request: HttpRequest) -> bool:
    return str(getattr(request, "LANGUAGE_CODE", "") or "").lower().startswith("ar")


#: Where to send the student after they sign in, when something sent them here on
#: the way to somewhere else. Held in the SESSION rather than round-tripped through
#: the two login forms: the OTP step is a separate POST that carries none of the
#: first step's fields, so a hidden input would have to be threaded through both
#: templates — and a value the browser sends back is a value the browser can
#: change, which is the whole open-redirect surface. The session cannot be edited
#: by its owner.
_NEXT_SESSION_KEY = "post_login_next"


#: How long a remembered destination stays usable. A login is a few minutes of
#: work; anything older belongs to a session somebody walked away from.
_NEXT_MAX_AGE_SECONDS = 600


# The browser never sends the student identity back during the OTP step.  The
# internal id is kept separately from the values used to render the generic
# response so known and unknown ids follow exactly the same visible flow.
_OTP_STUDENT_SESSION_KEY = "otp_student_id"
_OTP_DISPLAY_ID_SESSION_KEY = "otp_display_student_id"
_OTP_DISPLAY_EMAIL_SESSION_KEY = "otp_display_email"
_OTP_RESEND_AT_SESSION_KEY = "otp_resend_available_at"
# The codes this browser asked for, oldest first. A code works only here: a typed one is
# compared with these and with no others. Opening the page again keeps the list.
_OTP_REQUESTS_SESSION_KEY = "otp_requests"
_OTP_REQUESTS_KEPT = 10


def _otp_response_floor_seconds() -> float:
    """The floor must outlast the provider only when the request itself sends."""

    if getattr(settings, "STUDENT_OTP_BACKGROUND_DELIVERY", True):
        name, default = "STUDENT_OTP_BACKGROUND_FLOOR_SECONDS", 0.5
    else:
        name, default = "STUDENT_OTP_RESPONSE_FLOOR_SECONDS", 3.5
    try:
        configured = float(getattr(settings, name, default))
    except (TypeError, ValueError):
        configured = default
    return max(0.0, configured)


def _monotonic_now() -> float:
    return time.monotonic()


def _sleep_seconds(seconds: float) -> None:
    time.sleep(seconds)


def _with_otp_response_floor(
    view: Callable[..., HttpResponse],
) -> Callable[..., HttpResponse]:
    """Hold OTP POST responses to one minimum duration for known/unknown IDs."""

    @wraps(view)
    def wrapped(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        if request.method != "POST":
            return view(request, *args, **kwargs)
        started_at = _monotonic_now()
        floor = _otp_response_floor_seconds()
        request._otp_answered_at = _now_timestamp() + floor  # type: ignore[attr-defined]
        try:
            return view(request, *args, **kwargs)
        finally:
            remaining = floor - max(0.0, _monotonic_now() - started_at)
            if remaining > 0:
                _sleep_seconds(remaining)

    return wrapped


def _resend_delay_seconds() -> int:
    """Return the server-enforced resend delay (50 seconds by default)."""

    try:
        configured = int(getattr(settings, "STUDENT_OTP_RESEND_DELAY_SECONDS", 50))
    except (TypeError, ValueError):
        configured = 50
    return max(1, configured)


def _now_timestamp() -> float:
    """Small seam for deterministic cooldown boundary tests."""

    return timezone.now().timestamp()


def _answered_at(request: HttpRequest) -> float:
    """When the floor lets this request be answered, fixed before it does any work.

    The page prints the resend time. Read from the clock after the work, it would say
    how long that took, and so whether the student number exists.
    """

    return request._otp_answered_at  # type: ignore[attr-defined]


def _start_otp_step(
    request: HttpRequest, *, student_id: int, email: str, exists: bool, asked_at: float
) -> None:
    """Persist the OTP step without exposing whether the student exists."""

    request.session[_OTP_STUDENT_SESSION_KEY] = student_id if exists else 0
    request.session[_OTP_DISPLAY_ID_SESSION_KEY] = str(student_id)
    request.session[_OTP_DISPLAY_EMAIL_SESSION_KEY] = str(email)
    request.session[_OTP_RESEND_AT_SESSION_KEY] = asked_at + _resend_delay_seconds()


def _clear_otp_step(request: HttpRequest) -> None:
    for key in (
        _OTP_STUDENT_SESSION_KEY,
        _OTP_DISPLAY_ID_SESSION_KEY,
        _OTP_DISPLAY_EMAIL_SESSION_KEY,
        _OTP_RESEND_AT_SESSION_KEY,
        _OTP_REQUESTS_SESSION_KEY,
    ):
        request.session.pop(key, None)


def _otp_step_context(request: HttpRequest, **extra: Any) -> dict[str, Any] | None:
    """Build one enumeration-safe OTP view context from the server-owned session."""

    display_id = str(request.session.get(_OTP_DISPLAY_ID_SESSION_KEY, "") or "")
    display_email = str(request.session.get(_OTP_DISPLAY_EMAIL_SESSION_KEY, "") or "")
    if not display_id or not display_email:
        return None
    try:
        available_at = float(str(request.session.get(_OTP_RESEND_AT_SESSION_KEY)))
    except (TypeError, ValueError):
        # Sessions that began just before this feature was deployed must still
        # wait; a missing deadline must never turn into an immediate resend.
        available_at = _answered_at(request) + _resend_delay_seconds()
        request.session[_OTP_RESEND_AT_SESSION_KEY] = available_at
    remaining = max(0, math.ceil(available_at - _answered_at(request)))
    return {
        "step": "otp",
        "student_id": display_id,
        "email": display_email,
        "resend_seconds": remaining,
        "resend_deadline_ms": math.ceil(available_at * 1000),
        **extra,
    }


def _requests_for(request: HttpRequest, student_id: int) -> list[dict[str, Any]]:
    """What this browser asked for this number, oldest first."""

    return [
        asked
        for asked in request.session.get(_OTP_REQUESTS_SESSION_KEY, [])
        if asked["student_id"] == student_id
    ]


def _live_request(request: HttpRequest, student_id: int) -> dict[str, Any] | None:
    """This browser's newest request for this number, while its code can still be valid."""

    asked = _requests_for(request, student_id)
    if asked and _answered_at(request) - asked[-1]["at"] < settings.STUDENT_OTP_TTL_SECONDS:
        return asked[-1]
    return None


def _send_code(
    request: HttpRequest, *, student_id: int, email: str, exists: bool, limit_key: str
) -> None:
    """Send the code of an accepted request, and remember it as one of this browser's.

    Only a real id gets a code, while both cases remember the same things.
    """

    otp_id = 0
    if exists:
        try:
            otp_id = issue_otp(student_id, client_address(request), channel=CHANNEL_SENDGRID)
        except OTPError:
            # Swallow silently so the response is identical to the unknown-id path
            # (no enumeration branch).
            pass
    asked_at = _answered_at(request)
    asked = {
        "student_id": student_id,
        "otp_id": otp_id,
        "limit_key": limit_key,
        "at": asked_at,
    }
    # A new list, because the session does not notice a change inside the old one.
    request.session[_OTP_REQUESTS_SESSION_KEY] = [
        *request.session.get(_OTP_REQUESTS_SESSION_KEY, []),
        asked,
    ][-_OTP_REQUESTS_KEPT:]
    _start_otp_step(request, student_id=student_id, email=email, exists=exists, asked_at=asked_at)


def _refused(request: HttpRequest, student_id: int, refusal: Refusal) -> HttpResponse:
    """Say that no code was sent, and why.

    While this browser waits for a code of this number, the code form stays, so that a
    code that arrived can still be typed.
    """

    context: dict[str, Any] = {"step": "id", "student_id": str(student_id)}
    if _live_request(request, student_id):
        # Another code for this number fits after exactly this time. When the network or
        # the whole site is full, asking again after the usual delay costs nothing.
        this_number = refusal.name in ("too_soon", "number")
        delay = refusal.wait if this_number else _resend_delay_seconds()
        # For this page only. Storing it would save the whole session as it was when this
        # request began, without the code that another tab may have asked for since.
        countdown = {
            "resend_seconds": delay,
            "resend_deadline_ms": math.ceil((_answered_at(request) + delay) * 1000),
        }
        too_soon = refusal.name == "too_soon"
        context = _otp_step_context(request, resend_too_soon=too_soon, **countdown) or context
    context["refused"] = refusal.name
    context["refused_wait"] = wait_text(refusal.wait, arabic=_request_prefers_arabic(request))
    return render(request, "core/student_login.html", context)


def _remember_next(request: HttpRequest) -> None:
    """Record a validated `?next=`, and forget any earlier one.

    `login_required` already appends `?next=` to every protected student route, so
    this parameter has been arriving and being discarded since those routes
    existed. Honouring it needs the check Django's own `LoginView` does — neither
    login view here is a `LoginView`, so none of that protection is inherited.

    Clearing on a request that carries NO `next` is the other half, and it is not
    tidiness: a student who starts a redirect-carrying login on a shared lab
    machine and walks away leaves the destination in a session that outlives them,
    and the next person to sign in on that browser would be sent somewhere they
    never asked to go.
    """
    from django.utils.http import url_has_allowed_host_and_scheme

    candidate = str(request.GET.get("next") or "").strip()
    if not candidate:
        # Only a fresh GET clears. The Uni-ID POST is the second step of the SAME
        # login and carries none of the first step's query string, so clearing on
        # any request without `next` would drop the destination halfway through
        # the flow it was recorded for.
        if request.method == "GET":
            request.session.pop(_NEXT_SESSION_KEY, None)
        return
    # Same host, same scheme, and a path rather than a bare authority. The leading
    # single slash is checked explicitly because `//evil.example` is a
    # protocol-relative URL that some parsers treat as a path.
    if not candidate.startswith("/") or candidate.startswith("//"):
        request.session.pop(_NEXT_SESSION_KEY, None)
        return
    if not url_has_allowed_host_and_scheme(
        candidate, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        request.session.pop(_NEXT_SESSION_KEY, None)
        return
    request.session[_NEXT_SESSION_KEY] = {
        "url": candidate[:500],
        "at": timezone.now().isoformat(),
    }


def _post_login_redirect(request: HttpRequest) -> HttpResponse:
    """Where sign-in lands. `student_home` unless something asked for elsewhere."""
    destination = _fresh_next_destination(request, consume=True)
    return redirect(destination) if destination else redirect("student_home")


def _fresh_next_destination(request: HttpRequest, *, consume: bool = False) -> str:
    """Return the saved destination only while it belongs to this login attempt."""

    stored = (
        request.session.pop(_NEXT_SESSION_KEY, None)
        if consume
        else request.session.get(_NEXT_SESSION_KEY)
    )
    if not isinstance(stored, dict):
        return ""
    try:
        asked_at = datetime.fromisoformat(str(stored.get("at") or ""))
        age = timezone.now() - asked_at
    except (TypeError, ValueError):
        return ""
    if age < timedelta(0) or age > timedelta(seconds=_NEXT_MAX_AGE_SECONDS):
        return ""
    destination = str(stored.get("url") or "")
    return destination[:500] if destination else ""


@never_cache
@_with_otp_response_floor
@require_http_methods(["GET", "POST"])
def student_login_view(request: HttpRequest) -> HttpResponse:
    # Recorded before the already-authenticated shortcut, so a signed-in student
    # following a link that needs them somewhere specific still gets there.
    _remember_next(request)

    if request.user.is_authenticated:
        scope = get_user_scope(request.user)
        if scope.get("role") == ROLE_STUDENT:
            return _post_login_redirect(request)
        # Staff never follow a student's `next`: the destination was chosen for a
        # student session and may not be theirs to see.
        request.session.pop(_NEXT_SESSION_KEY, None)
        return redirect("dashboard")

    if request.method == "GET":
        # The code step stays, so that a code form in another tab keeps working. A new
        # number replaces it.
        return render(request, "core/student_login.html", {"step": "id"})

    raw = str(request.POST.get("student_id", "")).strip()
    try:
        student_id = normalize_student_id(raw)
        email = student_email(student_id)
    except ValueError:
        return render(
            request,
            "core/student_login.html",
            {
                "step": "id",
                "error": "يرجى إدخال رقم جامعي صحيح.",
            },
        )

    live = _live_request(request, student_id)
    if live:
        # The number was typed again, in a second tab or after a look at the mail: the
        # code asked for before still works here, and only Resend asks for another.
        _start_otp_step(
            request,
            student_id=student_id,
            email=email,
            exists=bool(live["otp_id"]),
            asked_at=live["at"],
        )
    else:
        reserved = reserve_code(request, student_id, resend_delay=_resend_delay_seconds())
        if isinstance(reserved, Refusal):
            return _refused(request, student_id, reserved)
        # Advance to OTP step regardless (enumeration-resistant).
        _send_code(
            request,
            student_id=student_id,
            email=email,
            exists=Student.objects.filter(student_id=student_id).exists(),
            limit_key=reserved,
        )
    return render(
        request,
        "core/student_login.html",
        _otp_step_context(request, sent=True),
    )


@never_cache
@_with_otp_response_floor
@require_POST
def student_otp_resend_view(request: HttpRequest) -> HttpResponse:
    """Request a fresh code after the server-owned cooldown has elapsed.

    The form intentionally carries no identity or provider fields.  Both the
    internal id and display-only values come from Django's server-owned session,
    so a browser cannot redirect a code or choose a delivery provider.
    """

    context = _otp_step_context(request)
    if context is None:
        return redirect("student_login")

    try:
        available_at = float(str(request.session.get(_OTP_RESEND_AT_SESSION_KEY)))
    except (TypeError, ValueError):
        # `_otp_step_context` repairs a missing/invalid deadline.
        available_at = _answered_at(request) + _resend_delay_seconds()
        request.session[_OTP_RESEND_AT_SESSION_KEY] = available_at

    if _now_timestamp() < available_at:
        return render(
            request,
            "core/student_login.html",
            _otp_step_context(request, resend_too_soon=True),
        )

    # The same limits as for the first send. They are asked only after the cooldown gate,
    # so early POSTs use up nothing, and with the displayed number: the internal id is 0
    # for one that does not exist, and all of those would share one limit.
    student_id = int(context["student_id"])
    reserved = reserve_code(request, student_id, resend_delay=_resend_delay_seconds())
    if isinstance(reserved, Refusal):
        return _refused(request, student_id, reserved)

    # Every accepted known/unknown request begins a new server-owned cooldown.
    _send_code(
        request,
        student_id=student_id,
        email=context["email"],
        exists=bool(request.session.get(_OTP_STUDENT_SESSION_KEY)),
        limit_key=reserved,
    )
    return render(
        request,
        "core/student_login.html",
        _otp_step_context(request, resent=True),
    )


@never_cache
@_with_otp_response_floor
@require_POST
def student_otp_verify_view(request: HttpRequest) -> HttpResponse:
    try:
        student_id = int(request.session.get(_OTP_STUDENT_SESSION_KEY, 0) or 0)
    except (TypeError, ValueError):
        student_id = 0
    code = str(request.POST.get("code", "")).strip()

    # Read before login(), which can empty the session.
    asked = _requests_for(request, student_id)
    limit_keys = [entry["limit_key"] for entry in asked]
    checked = CodeCheck.WRONG
    if student_id:
        checked = verify_otp(student_id, code, [entry["otp_id"] for entry in asked])

    if checked is CodeCheck.RIGHT:
        try:
            user = provision_student_user(student_id)
        except OTPError:
            return render(
                request,
                "core/student_login.html",
                {
                    "step": "id",
                    "error": "تعذّر تسجيل الدخول باستخدام هذا الحساب.",
                },
            )
        login(request, user, backend=_MODEL_BACKEND)
        mark_student_authentication(request)
        _clear_otp_step(request)
        give_back(student_id, limit_keys)
        return _post_login_redirect(request)

    if checked is CodeCheck.TOO_OLD:
        give_back(student_id, limit_keys)
    context = _otp_step_context(
        request,
        code_too_old=checked is CodeCheck.TOO_OLD,
        code_wrong=checked is CodeCheck.WRONG,
    )
    if context is None:
        return redirect("student_login")
    return render(
        request,
        "core/student_login.html",
        context,
    )


# The stored day labels are 3-letter upper codes (SUN, MON, ...); normalise on the
# first three characters so full names ("Sunday") sort into the same week order.
_DAY_ORDER = ["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"]


def _weekly_timetable(rows: list[dict]) -> tuple[list[dict], list[dict]]:
    """Group the student's registered meetings into week-ordered days. Rows with no
    time are returned separately (unscheduled/unmapped sections)."""
    by_day: dict[str, list[dict]] = {}
    unscheduled: list[dict] = []
    for r in rows:
        day = str(r.get("day") or "").strip()
        if day and str(r.get("start_time") or "").strip():
            by_day.setdefault(day[:3].upper(), []).append(r)
        else:
            unscheduled.append(r)

    def block(code: str) -> dict:
        return {
            "code": code,
            "meetings": sorted(by_day[code], key=lambda m: str(m.get("start_time") or "")),
        }

    ordered = [block(c) for c in _DAY_ORDER if c in by_day]
    # any unrecognised label still shows, after the known week
    ordered += [block(c) for c in sorted(by_day) if c not in _DAY_ORDER]
    return ordered, unscheduled


@never_cache
@login_required
def student_courses_view(request: HttpRequest) -> HttpResponse:
    """ "What can I take, what is locked, and why" — all from the session identity."""
    scope = get_user_scope(request.user)
    if scope.get("role") != ROLE_STUDENT:
        return redirect("dashboard")
    student_id = scope.get("student_id")
    if student_id is None:
        return render(
            request,
            "core/student_home.html",
            {**get_sidebar_context(request), "unlinked": True},
            status=409,
        )

    defaults = load_defaults()
    year, term = int(defaults["academic_year"]), int(defaults["term"])
    try:
        report = build_unlock_report(
            student_id,
            year,
            term,
            prefer_arabic_names=_request_prefers_arabic(request),
        )
    except Exception:  # noqa: BLE001 — the page must degrade, never 500
        logger.exception("unlock report failed for %s", student_id)
        report = None

    return render(
        request,
        "core/student_courses.html",
        {
            **get_sidebar_context(request),
            "student": Student.objects.filter(student_id=student_id).first(),
            "student_id": student_id,
            "academic_year": year,
            "term": term,
            "report": report or None,
            "progress": progress_buckets(report) if report else None,
            "recommended_next_term": [
                course
                for course in (report or {}).get("open_courses", [])
                if course.get("fits_this_term")
            ],
            "open_other_terms": [
                course
                for course in (report or {}).get("open_courses", [])
                if not course.get("fits_this_term")
            ],
        },
    )


@never_cache
@login_required
def student_plan_map_view(request: HttpRequest) -> HttpResponse:
    """Full-width view of the same prerequisite graph used by the unlock report."""
    scope = get_user_scope(request.user)
    if scope.get("role") != ROLE_STUDENT:
        return redirect("dashboard")
    student_id = scope.get("student_id")
    if student_id is None:
        return render(
            request,
            "core/student_home.html",
            {**get_sidebar_context(request), "unlinked": True},
            status=409,
        )

    defaults = load_defaults()
    year, term = int(defaults["academic_year"]), int(defaults["term"])
    try:
        report = build_unlock_report(
            student_id,
            year,
            term,
            prefer_arabic_names=_request_prefers_arabic(request),
        )
    except Exception:  # noqa: BLE001 — the page must degrade, never 500
        logger.exception("student plan map failed for %s", student_id)
        report = None

    return render(
        request,
        "core/student_plan_map.html",
        {
            **get_sidebar_context(request),
            "student": Student.objects.filter(student_id=student_id).first(),
            "student_id": student_id,
            "academic_year": year,
            "term": term,
            "report": report or None,
        },
    )


@never_cache
@login_required
def student_graduation_view(request: HttpRequest) -> HttpResponse:
    """How far from graduating — plan progress, and how long, honestly split."""
    scope = get_user_scope(request.user)
    if scope.get("role") != ROLE_STUDENT:
        return redirect("dashboard")
    student_id = scope.get("student_id")
    if student_id is None:
        return render(
            request,
            "core/student_home.html",
            {**get_sidebar_context(request), "unlinked": True},
            status=409,
        )

    defaults = load_defaults()
    year = int(defaults.get("currentYear") or defaults["academic_year"])
    configured_term = defaults.get("currentTerm")
    term = int(configured_term if configured_term is not None else defaults["term"])
    try:
        grad = build_graduation_report(
            student_id,
            year,
            term,
            planning_baseline_kind=RECOMMENDED_CURRENT_TERM,
        )
        if grad and _request_prefers_arabic(request):
            grad = prefer_arabic_course_names_in_payload(grad)
    except Exception:  # noqa: BLE001 — degrade, never 500
        logger.exception("graduation report failed for %s", student_id)
        grad = None

    graduation_presentation = {}
    if grad:
        graduation_presentation = graduation_presentation_from_tool_results(
            [
                {
                    **grad,
                    "tool": "graduation_progress",
                    "ok": True,
                    "scenario_academic_year": year,
                    "scenario_term": term,
                }
            ]
        )

    return render(
        request,
        "core/student_graduation.html",
        {
            **get_sidebar_context(request),
            "student": Student.objects.filter(student_id=student_id).first(),
            "student_id": student_id,
            "academic_year": year,
            "term": term,
            "grad": grad or None,
            "graduation_presentation": graduation_presentation,
        },
    )


@never_cache
@login_required
def student_advisor_view(request: HttpRequest) -> HttpResponse:
    """Student-facing AI advisor. The chat endpoint forces the session identity, so
    this page never sends (or accepts) a student id."""
    scope = get_user_scope(request.user)
    if scope.get("role") != ROLE_STUDENT:
        return redirect("virtual_advisor_page")
    student_id = scope.get("student_id")
    if student_id is None:
        return render(
            request,
            "core/student_home.html",
            {**get_sidebar_context(request), "unlinked": True},
            status=409,
        )
    from core.dev_student_advisor_lab_views import student_advisor_lab_request_allowed

    lab_mode = request.GET.get("lab") == "1" and student_advisor_lab_request_allowed(request)
    return render(
        request,
        "core/student_advisor.html",
        {
            **get_sidebar_context(request),
            "student": Student.objects.filter(student_id=student_id).first(),
            "student_id": student_id,
            "advisor_lab": (
                {
                    "v2_enabled": bool(getattr(settings, "STUDENT_ADVISOR_V2_ENABLED", False)),
                    "v21_enabled": bool(getattr(settings, "STUDENT_ADVISOR_V21_ENABLED", False)),
                    "llm_backend": str(getattr(settings, "LLM_BACKEND", "")),
                }
                if lab_mode
                else None
            ),
        },
    )


@never_cache
@login_required
def student_home_view(request: HttpRequest) -> HttpResponse:
    scope = get_user_scope(request.user)
    if scope.get("role") != ROLE_STUDENT:
        return redirect("dashboard")

    # Identity comes ONLY from the session scope — never from the request.
    student_id = scope.get("student_id")
    if student_id is None:
        # Account in the STUDENT group but never bound to a student record. Render a
        # terminal page — redirecting to the login view would bounce back here forever.
        return render(
            request,
            "core/student_home.html",
            {**get_sidebar_context(request), "unlinked": True},
            status=409,
        )

    student = Student.objects.filter(student_id=student_id).first()
    defaults = load_defaults()
    year, term = int(defaults["academic_year"]), int(defaults["term"])

    # Show the configured term. If nothing is registered there, fall back to the
    # one published timetable in the database — but ONLY when the whole database
    # holds exactly one (year, term). TermSection carries no year/term of its own,
    # so with two generations loaded its meetings could belong to either and a past
    # term would be drawn with another term's times; in that case show nothing
    # rather than something plausible and wrong. The label always names the term.
    #
    # This screen is the one surface that deliberately presents both snapshots at
    # once, each in its OWN card with its own heading, so nothing is ever merged
    # into one grid that could not say which meeting was registered and which was
    # only planned. `read_student_term_timetable` returns them already separated by
    # PROVENANCE CLASS (a staff planner mapping is a forecast, never a
    # registration), with the department's LATEST forecast (WORKING over the
    # imported EXPECTED plan) and one cohort rule applied to both.
    timetable_read_failed = False
    try:
        timetable = read_student_term_timetable(
            student_id, year, term, prefer_arabic_names=_request_prefers_arabic(request)
        )
    except TimetableUnavailable:
        # The page degrades to "no timetable", as it always has. The read itself
        # no longer pretends it succeeded, so a caller that must tell "could not
        # be read" from "nothing prepared" apart can — the feedback entry does.
        logger.exception("student timetable load failed for %s", student_id)
        timetable = StudentTermTimetable.empty(year, term)
        timetable_read_failed = True
    registered_configured_rows = timetable.registered_rows
    expected_rows = timetable.forecast_rows

    tt_year, tt_term, tt_fallback = year, term, False
    # These two are the CONFIGURED term's evidence and must stay bound to it. The
    # fallback below re-reads another term for the panels only: the hours card and
    # the recommendation filter are labelled with the configured term, so feeding
    # them 1447/2's registrations under a 1448/1 label is a false statement about
    # what the student is carrying now.
    panel_registered_rows = registered_configured_rows
    panel_expected_rows = expected_rows
    if not registered_configured_rows and not expected_rows:
        # Nothing at all in the configured term. Fall back to the one published
        # timetable in the database — but ONLY when the whole database holds exactly
        # one (year, term). TermSection carries no year/term of its own, so with two
        # generations loaded its meetings could belong to either and a past term
        # would be drawn with another term's times; in that case show nothing rather
        # than something plausible and wrong. The label always names the term.
        published = list(
            StudentTermSection.objects.filter(term_section__scenario__isnull=True)
            .values_list("academic_year", "term")
            .distinct()[:2]
        )
        if len(published) == 1:
            published_year, published_term = published[0]
            mine = StudentTermSection.objects.filter(
                student_id=student_id,
                academic_year=str(published_year),
                term=str(published_term),
                term_section__scenario__isnull=True,
            ).exists()
            is_other_term = (str(published_year), str(published_term)) != (
                str(year),
                str(term),
            )
            if mine and is_other_term:
                tt_year, tt_term, tt_fallback = published_year, published_term, True
                try:
                    fallback = read_student_term_timetable(
                        student_id,
                        tt_year,
                        tt_term,
                        prefer_arabic_names=_request_prefers_arabic(request),
                    )
                except Exception:  # noqa: BLE001
                    # Broader than the configured term's `except TimetableUnavailable`
                    # on purpose: this panel is a best-effort stand-in for another
                    # term, and nothing on the page depends on it, so ANY failure here
                    # (a broken name swap included) leaves it out instead of taking
                    # the page down. The configured term feeds every card, so a defect
                    # there must surface rather than pass as "no timetable".
                    logger.exception("student fallback timetable failed for %s", student_id)
                else:
                    panel_registered_rows = fallback.registered_rows
                    panel_expected_rows = fallback.forecast_rows

    def _panel(kind: str, panel_rows: list[dict]) -> dict:
        """One card: its own grid, its own agenda table, its own provenance.

        Each meeting carries the class of the rows it was built from. The previous
        payload stamped every meeting with the kind of the WHOLE snapshot, so in a
        term holding both, a genuinely registered lecture and a merely planned one
        were both labelled "mixed" and the grid could not tell them apart. A panel
        is built from one class, so its label is a fact about every cell in it.
        """
        panel_timetable, panel_unscheduled = _weekly_timetable(panel_rows)
        return {
            "kind": kind,
            "dom_id": f"studentHomeTimetable-{kind}",
            "data_id": f"studentHomeTimetableData-{kind}",
            "academic_year": tt_year,
            "term": tt_term,
            "is_fallback": tt_fallback,
            "timetable": panel_timetable,
            "unscheduled": panel_unscheduled,
            "meetings": [
                {
                    "course_code": meeting.get("course_code") or "",
                    "course_name": meeting.get("course_name") or "",
                    "section": meeting.get("section") or "",
                    "day": day["code"],
                    "start_time": meeting.get("start_time") or "",
                    "end_time": meeting.get("end_time") or "",
                    "room": meeting.get("room") or "",
                    "instructor": meeting.get("instructor") or "",
                    "source": "planned" if kind == "expected" else "current",
                }
                for day in panel_timetable
                for meeting in day["meetings"]
            ],
        }

    # Registered first: it is what is true. The expected plan follows as the
    # forecast it is compared against. Built from the PANEL rows, which are the
    # configured term's unless the fallback replaced them.
    timetable_panels = []
    if panel_registered_rows:
        timetable_panels.append(_panel("registered", panel_registered_rows))
    if panel_expected_rows:
        timetable_panels.append(_panel("expected", panel_expected_rows))

    # The CONFIGURED term's courses, never the fallback's: these feed the
    # recommendation filter, which is labelled with the configured term.
    registered_code_set = timetable.registered_codes
    expected_code_set = timetable.forecast_codes
    timetable_code_set = registered_code_set | expected_code_set

    try:
        all_rec_codes = list(
            dict.fromkeys(
                normalize_code(code)
                for code in recommend_next_courses(student_id, year, term)
                if normalize_code(code)
            )
        )
    except Exception:  # noqa: BLE001
        logger.exception("student recommendations failed for %s", student_id)
        all_rec_codes = []
    rec_codes = [code for code in all_rec_codes if code not in timetable_code_set]
    recommendations_already_current = [
        code for code in all_rec_codes if code in registered_code_set
    ]
    recommendations_already_expected = [code for code in all_rec_codes if code in expected_code_set]
    # ONE service for every card on this screen. `eligible_now` used to be computed
    # here — a second implementation of "what can this student take", rendered as
    # «متاحة للتسجيل هذا الفصل». Prerequisite data does not establish that a course
    # is offered this term, that a section is published, or that a seat exists; and
    # two implementations of one card eventually disagree, with the one on screen
    # being the one nobody tested.
    try:
        home_cards = build_student_home_cards(
            student_id=student_id,
            academic_year=year,
            term=term,
            # An imported next-term plan is useful timetable evidence, but it is
            # not proof that the student registered those hours or is studying
            # those courses. Academic-summary cards use registrar evidence only.
            current_term_rows=registered_configured_rows,
            prefer_arabic_names=_request_prefers_arabic(request),
        )
    except Exception:  # noqa: BLE001 — one card block degrades, the page does not
        logger.exception("student home cards failed for %s", student_id)
        home_cards = None

    course_info = {
        normalize_code(code): {"name": name or "", "credits": credits}
        for code, name, credits in Course.objects.filter(course_code__in=rec_codes).values_list(
            "course_code", "description", "credit_hours"
        )
    }
    program = student.program if student else ""
    plan_names = programme_course_names(program, rec_codes)
    arabic_recommendation_names = (
        arabic_term_section_course_names(rec_codes, program=program)
        if _request_prefers_arabic(request)
        else {}
    )
    recommendations = [
        {
            "code": code,
            "name": arabic_recommendation_names.get(code)
            or plan_names.get(code)
            or course_info.get(code, {}).get("name", ""),
            "credits": course_info.get(code, {}).get("credits"),
        }
        for code in rec_codes
    ]

    # Feedback on the CONFIGURED term's expected timetable: the button sits on that
    # card only, never on a fallback panel of another term (the template checks), and
    # nothing is offered on a failed read.
    try:
        feedback_entry = home_feedback_entry(
            student=student,
            student_id=student_id,
            academic_year=year,
            term=term,
            timetable=timetable,
            read_failed=timetable_read_failed,
            language=getattr(request, "LANGUAGE_CODE", ""),
        )
    except Exception:  # noqa: BLE001 — one card block degrades, the page does not
        logger.exception("student timetable feedback entry failed for %s", student_id)
        feedback_entry = None
    # The advisor's question about a timetable they sent, or an answer they have not read.
    try:
        request_entry = home_request_entry(
            student_id=student_id, language=getattr(request, "LANGUAGE_CODE", "")
        )
    except Exception:  # noqa: BLE001 — one card block degrades, the page does not
        logger.exception("student timetable request entry failed for %s", student_id)
        request_entry = None

    # base.html includes the shared sidebar partial, which hides its staff navigation
    # for a STUDENT role (see partials/sidebar.html) — the student gets the app shell.
    return render(
        request,
        "core/student_home.html",
        {
            **get_sidebar_context(request),
            "student": student,
            "student_id": student_id,
            "academic_year": year,
            "term": term,
            "timetable_year": tt_year,
            "timetable_term": tt_term,
            "timetable_is_fallback": tt_fallback,
            # One entry per snapshot the student actually has, already separated.
            # There is deliberately no merged `timetable`/`timetable_meetings` pair
            # any more: a single list could only be rendered under a single heading,
            # and that heading would have to lie about one of the two snapshots.
            "timetable_panels": timetable_panels,
            "has_registered_timetable": timetable.has_registration,
            "has_expected_timetable": timetable.has_forecast,
            # What the plan said and the registrar did not record, and the reverse.
            # Both empty unless BOTH snapshots exist.
            "expected_not_registered": timetable.forecast_not_registered,
            "registered_not_expected": timetable.registered_not_forecast,
            "recommendations": recommendations,
            "recommendations_already_current": recommendations_already_current,
            "recommendations_already_expected": recommendations_already_expected,
            "home_cards": home_cards,
            "feedback_entry": feedback_entry,
            "request_entry": request_entry,
        },
    )
