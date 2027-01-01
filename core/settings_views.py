"""HTTP access to the shared academic year and term settings."""

import json

from django.contrib.auth.decorators import login_required
from django.http import HttpRequest, JsonResponse
from django.views.decorators.http import require_http_methods

from core.services.academic_settings import load_defaults, save_defaults
from core.services.access.gate import passed
from core.services.access.resolver import enabled
from core.services.audit import log_audit_event
from core.services.rbac import ROLE_GENERAL_ADVISOR, ROLE_SUPER_ADMIN, get_user_scope


@login_required(login_url="login")
@require_http_methods(["GET", "POST"])
def defaults_settings_view(request: HttpRequest) -> JsonResponse:
    """
    GET  /ops/settings/defaults/  → current defaults as JSON (any logged-in user)
    POST /ops/settings/defaults/  → save new defaults (SUPER_ADMIN / GENERAL_ADVISOR only)
    """
    if request.method == "GET":
        return JsonResponse(load_defaults())

    # POST — restrict to admin roles
    scope = get_user_scope(request.user)
    role = str(scope.get("role", "")).upper()
    allowed = (
        passed(request)
        if enabled()
        else role in {ROLE_SUPER_ADMIN.upper(), ROLE_GENERAL_ADVISOR.upper()}
    )
    if not allowed:
        return JsonResponse(
            {"error": "Permission denied. Super admin or general advisor required."}, status=403
        )

    try:
        body = json.loads(request.body)
        yr = int(body["academic_year"])
        tm = int(body["term"])
        # Two-field clients leave the current term as it is.
        before = load_defaults()
        c_yr = int(body.get("currentYear", before["currentYear"]))
        c_tm = int(body.get("currentTerm", before["currentTerm"]))
    except (KeyError, TypeError, ValueError) as exc:
        return JsonResponse({"error": f"Invalid payload: {exc}"}, status=400)

    if not (1400 <= yr <= 1600):
        return JsonResponse({"error": "academic_year must be between 1400 and 1600."}, status=400)
    if tm not in (1, 2, 3):
        return JsonResponse({"error": "term must be 1, 2, or 3."}, status=400)
    if not (1400 <= c_yr <= 1600):
        return JsonResponse({"error": "currentYear must be between 1400 and 1600."}, status=400)
    if c_tm not in (1, 2, 3):
        return JsonResponse({"error": "currentTerm must be 1, 2, or 3."}, status=400)
    if (yr, tm) < (c_yr, c_tm):
        # A term that is over would be planned, and read into, again.
        return JsonResponse(
            {"error": "The planning term cannot be before the running term."}, status=400
        )

    settled = save_defaults(yr, tm, c_yr, c_tm)
    details: dict[str, object] = {"before": before, "after": load_defaults()}
    if settled.kept:
        details["timetables_keep_teachers"] = settled.kept
    if settled.following:
        details["timetables_follow_teachers_again"] = settled.following
    log_audit_event(
        request,
        action="settings.academic_term",
        status="success",
        details=details,
    )
    return JsonResponse(
        {
            "message": f"Defaults saved: year={yr}, term={tm}, currentYear={c_yr}, currentTerm={c_tm}",
            "academic_year": yr,
            "term": tm,
            "currentYear": c_yr,
            "currentTerm": c_tm,
        }
    )
