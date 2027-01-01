import logging
import os
from typing import Any, cast

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import Group
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.dashboard_today import first_page_of
from core.models import Programme, ProgrammeRequirement
from core.services import caretaker_marks, real_sections, registration_day
from core.services.academic_settings import load_defaults
from core.services.access.display import home_of, roles_in_words
from core.services.access.refusals import is_arabic
from core.services.access.resolver import access_of, enabled
from core.services.credit_policy import REGULATORY_MAX_CREDITS
from core.services.dashboard_command_center import build_dashboard_command_center
from core.services.policy import allowed_programs_for_request, require_student_scope
from core.services.rbac import (
    ROLE_ADVISOR,
    ROLE_EXAM_COMMITTEE,
    ROLE_GENERAL_ADVISOR,
    ROLE_STUDENT,
    ROLE_SUPER_ADMIN,
    ensure_role_groups,
    ensure_scope_schema,
    get_user_role,
    get_user_scope,
    set_user_scope,
)
from core.services.recommender import recommend_next_courses
from core.services.student_plan import current_courses_will_be_done
from core.services.timetable_request_copy import day_html
from core.services.timetable_request_demand_page import first_page
from core.services.timetable_request_staff import staff_of
from core.sidebar_context import get_sidebar_context

logger = logging.getLogger(__name__)


def health(request: HttpRequest) -> JsonResponse:
    try:
        from django.db import connection

        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except Exception:
        return JsonResponse({"status": "error", "db": "unreachable"}, status=503)
    # Read from outside: UptimeRobot looks for these exact words (RELEASE_RUNBOOK.md), and
    # GitHub reads them too (ops/site_check.py). Who else would watch the caretaker?
    return JsonResponse({"status": "ok", "caretaker": caretaker_marks.looks()})


@login_required(login_url="login")
@require_POST
def dev_role_switch_view(request: HttpRequest) -> JsonResponse:
    # Double-guard: require both DEBUG=True AND an explicit opt-in env var.
    # This prevents accidental exposure if DEBUG is ever left on in production.
    if not settings.DEBUG or os.getenv("ALLOW_DEV_ROLE_SWITCH", "").lower() != "true":
        return JsonResponse({"error": "Not available outside DEBUG mode."}, status=403)
    if enabled():
        return JsonResponse({"error": "Roles are given on the people page."}, status=403)

    # Caller-role guard: students self-provision via the OTP portal, so without this
    # a student could POST their way to SUPER_ADMIN on any DEBUG/staging instance.
    if get_user_role(request.user) in {ROLE_STUDENT, ROLE_EXAM_COMMITTEE}:
        return JsonResponse({"error": "Not available for restricted accounts."}, status=403)

    role = (request.POST.get("role") or "").strip()
    advisor_id = (request.POST.get("advisor_id") or "").strip()
    departments = (request.POST.get("departments") or "").strip()

    if role not in {ROLE_SUPER_ADMIN, ROLE_GENERAL_ADVISOR, ROLE_ADVISOR}:
        return JsonResponse({"error": "Invalid role."}, status=400)

    ensure_role_groups()
    ensure_scope_schema()
    user = request.user
    if not user.is_authenticated or user.id is None:
        return JsonResponse({"error": "Authentication required."}, status=401)
    groups_manager = cast(Any, user.groups)
    groups_manager.clear()
    groups_manager.add(Group.objects.get(name=role))
    set_user_scope(int(user.id), advisor_id=advisor_id, departments=departments)

    return JsonResponse(
        {
            "ok": True,
            "role": role,
            "advisor_id": advisor_id,
            "departments": departments,
            "message": "Role switched for current session (dev mode). Refresh dashboard.",
        }
    )


def _what_students_ask(
    request: HttpRequest, sidebar: dict[str, object]
) -> dict[str, object] | None:
    """The main numbers of the page that adds the timetable requests up, for whoever may open it.
    They are a help on this page: a count that fails is logged and left out, and never takes the
    page down with it."""
    if not sidebar["can_request_demand"]:
        return None
    try:
        staff = staff_of(request.user)
        language = "ar" if is_arabic(request) else "en"
        asks = first_page(staff, language, timezone.now()) if staff else None
        if asks:
            day = registration_day.of_planned_term()
            asks["last_day"] = day_html(day, language) if day else ""
            # Whoever can write the day is told that there is none.
            asks["last_day_missing"] = day is None and sidebar["can_set_registration_day"]
        return asks
    except Exception:  # noqa: BLE001 - a number must never break the page
        logger.exception("timetable requests: the numbers of the first page failed")
        return None


def _named_programs(programs: list[str], *, arabic: bool) -> list[tuple[str, str]]:
    """Each programme with its name. The name of a newer plan, "Data Science (DS2)", ends in the
    code, which stands before it already."""
    names = dict(Programme.objects.values_list("code", "name_ar" if arabic else "name"))
    return [(code, names.get(code, "").removesuffix(f" ({code})")) for code in programs]


@login_required(login_url="login")
def dashboard(request: HttpRequest) -> HttpResponse:
    if get_user_role(request.user) == ROLE_EXAM_COMMITTEE:
        return redirect("exam_timetable_page")
    access = access_of(request.user) if enabled() else None
    if access is not None and access.kind == "staff" and home_of(access) != "dashboard":
        return redirect(home_of(access))
    student_id_raw = request.GET.get("student_id", "").strip()
    # Fall back to saved global defaults when year/semester not in GET params
    _defaults = load_defaults()
    year_raw = request.GET.get("year", "").strip() or str(_defaults["academic_year"])
    semester_raw = request.GET.get("semester", "").strip() or str(_defaults["term"])
    # Where nobody has chosen: for the running term only what is passed opens a course, and
    # current study never counts silently. What is studied now is done when a later one starts.
    usual_mode = "relaxed" if current_courses_will_be_done(year_raw, semester_raw) else "strict"
    # An unknown value fails closed to strict.
    asked_mode = request.GET.get("mode", "").strip().lower() or usual_mode
    recommendation_mode = "relaxed" if asked_mode == "relaxed" else "strict"

    programs = list(
        ProgrammeRequirement.objects.exclude(program__isnull=True)
        .exclude(program="")
        .values_list("program", flat=True)
        .distinct()
        .order_by("program")
    )

    ensure_role_groups()
    ensure_scope_schema()
    scope = get_user_scope(request.user)
    role = str(scope.get("role", ROLE_ADVISOR))

    # Students never see the advisor dashboard (it exposes staff usernames, the
    # audit feed, and a ?student_id recommendations lookup) — send them home.
    if role == ROLE_STUDENT:
        return redirect("student_home")

    advisor_scope = str(scope.get("advisor_id", "")).strip()
    department_scope = [str(x).upper() for x in scope.get("departments", []) if str(x).strip()]
    theirs = allowed_programs_for_request(request)
    if theirs is not None:
        programs = [code for code in programs if str(code).strip().upper() in theirs]
    if access is not None:
        role_scope_hint = roles_in_words(access, arabic=is_arabic(request))
        scope = {**scope, "access": access}
    elif role == ROLE_SUPER_ADMIN:
        role_scope_hint = "Full access across all programs and advisors."
    elif role == ROLE_GENERAL_ADVISOR:
        role_scope_hint = f"Department scope: {', '.join(department_scope) if department_scope else 'none assigned'}"
    else:
        role_scope_hint = f"Advisor scope: {advisor_scope or 'none assigned'}"

    sidebar = get_sidebar_context(request)
    asks = _what_students_ask(request, sidebar)
    command_center = build_dashboard_command_center(scope, username=request.user.get_username())
    context: dict[str, object] = {
        **sidebar,
        "asks": asks,
        "today": first_page_of(
            request.user,
            sidebar,
            command_center,
            asks,
            "ar" if is_arabic(request) else "en",
            timezone.now(),
        ),
        "student_id": student_id_raw,
        "year": year_raw,
        "semester": semester_raw,
        "read_terms": [str(one) for one in real_sections.open_terms()],
        # The terms that have a timetable to compare with.
        "timetable_terms": " ".join(
            str(one) for one in dict.fromkeys((real_sections.running(), real_sections.planned()))
        ),
        "most_hours": REGULATORY_MAX_CREDITS,
        "usual_mode": usual_mode,
        "recommendation_mode": recommendation_mode,
        "recommendations": None,
        "error": "",
        "programs": programs,
        "named_programs": _named_programs(programs, arabic=is_arabic(request)),
        # A report about all of them at once is only for who may see all of them.
        "every_program": theirs is None,
        "role_scope_hint": role_scope_hint,
        "scope_departments": department_scope,
        "scope_advisor_id": advisor_scope,
        "debug_mode": bool(settings.DEBUG),
        "command_center": command_center,
    }

    if student_id_raw:
        try:
            student_id = int(student_id_raw)
            year = int(year_raw)
            semester = int(semester_raw)
        except ValueError:
            context["error"] = "student_id, year, and semester must all be integers."
            return render(request, "core/dashboard.html", context)

        # Enforce advisor/department scope before reading a student's data (IDOR guard).
        denied = require_student_scope(request, student_id)
        if denied is not None:
            context["error"] = "You are not authorized to view this student."
            return render(request, "core/dashboard.html", context)

        recommendations = recommend_next_courses(
            student_id=student_id,
            current_academic_year=year,
            current_semester=semester,
            strict_passed_only=recommendation_mode == "strict",
        )
        context["recommendations"] = recommendations

    return render(request, "core/dashboard.html", context)
