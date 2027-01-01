"""Portal defaults and access boundaries for restricted roles."""

from collections.abc import Callable
from typing import Any

from django.conf import settings
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.utils import translation

from core.services.access.refusals import in_language
from core.services.access.resolver import enabled as roles_decide
from core.services.password_change import SESSION_KEY as PASSWORD_CHANGE_SESSION_KEY
from core.services.rbac import ROLE_EXAM_COMMITTEE, get_assigned_role


def _assigned_role(request: HttpRequest) -> str | None:
    """The signed-in account's role, read once for all the middleware below."""
    if not hasattr(request, "_assigned_role"):
        request._assigned_role = get_assigned_role(request.user)  # type: ignore[attr-defined]
    role: str | None = request._assigned_role  # type: ignore[attr-defined]
    return role


#: The page where anybody can check a letter. It is public, so none of the rules below about
#: a person's account closes it to somebody who happens to be signed in.
_LETTER_CHECK = ("letter_check", "letter_check_code")


class RoleRequiredMiddleware:
    """Refuse an account without a role until an administrator gives it one.

    ``get_user_role`` reads such an account as ADVISOR, and other code relies on
    that, so the refusal is made here, before any view runs. A page request gets
    a short page with a way to sign out; any other request gets a 403 JSON
    answer. As in ExamCommitteeAccessMiddleware, views are matched by resolved name.
    """

    allowed_views = frozenset({"login", "logout", "set_language", *_LETTER_CHECK})

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        return self.get_response(request)

    def process_view(
        self,
        request: HttpRequest,
        view_func: Callable[..., Any],
        view_args: tuple[Any, ...],
        view_kwargs: dict[str, Any],
    ) -> HttpResponse | None:
        if roles_decide() or not request.user.is_authenticated:
            return None  # core.services.access.gate decides
        if _assigned_role(request) is not None:
            return None
        view_name = request.resolver_match.view_name if request.resolver_match else None
        if view_name in self.allowed_views:
            return None
        if request.method in {"GET", "HEAD"} and "text/html" in request.headers.get("Accept", ""):
            return render(request, "core/no_role.html", status=403)
        return JsonResponse(
            {"error": "Your account has no role yet. Please contact the administrator."},
            status=403,
        )


class ExamCommitteeAccessMiddleware:
    """Keep committee accounts inside exams, including direct API requests.

    Match fully qualified resolved view names: e.g. ``admin:login`` must not
    inherit permission from the public ``login`` route. New routes are denied
    until explicitly included here.
    """

    allowed_views = frozenset(
        {
            "login",
            "logout",
            "set_language",
            *_LETTER_CHECK,
            "profile_page",
            "profile_me",
            "profile_change_username",
            "profile_change_password",
            "exam_timetable_page",
            "exam_timetable_filters",
            "exam_timetable_preview_courses",
            "exam_timetable_build",
            "exam_timetable_job_active",
            "exam_timetable_job",
            "exam_timetable_job_result",
            "exam_timetable_job_cancel",
            "exam_timetable_job_seen",
            "exam_timetable_draft_impact",
            "exam_timetable_move_options",
            "exam_timetable_list",
            "exam_timetable_detail",
            "exam_timetable_scope_courses",
            "exam_timetable_copy",
            "exam_timetable_export",
            "exam_department_options",
            "exam_department_export",
            "exam_student_export_preflight",
            "exam_student_export",
            "exam_rosters_page",
            "exam_roster_index",
            "exam_roster_detail",
            "exam_roster_lookup",
        }
    )

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        return self.get_response(request)

    def process_view(
        self,
        request: HttpRequest,
        view_func: Callable[..., Any],
        view_args: tuple[Any, ...],
        view_kwargs: dict[str, Any],
    ) -> HttpResponse | None:
        if roles_decide() or not request.user.is_authenticated:
            return None  # core.services.access.gate decides
        if _assigned_role(request) != ROLE_EXAM_COMMITTEE:
            return None
        view_name = request.resolver_match.view_name if request.resolver_match else None
        if view_name == "dashboard" and request.method in {"GET", "HEAD"}:
            return redirect("exam_timetable_page")
        if view_name in self.allowed_views:
            return None
        return JsonResponse(
            {"error": "Exam Committee access is limited to exam timetables and your account."},
            status=403,
        )


_PASSWORD_FIRST = (
    "Set your own password on your profile page first.",
    "عيّن أولًا كلمة مرور خاصة بك من صفحة حسابك.",
)


class PasswordChangeRequiredMiddleware:
    """Hold an account on its profile page until it replaces a shared first password.

    See ``core.services.password_change``. A page request is redirected to the
    profile page; any other request gets a 403 JSON answer. As in
    ExamCommitteeAccessMiddleware, views are matched by resolved name.
    """

    allowed_views = frozenset(
        {
            "login",
            "logout",
            "set_language",
            *_LETTER_CHECK,
            "profile_page",
            "profile_me",
            "profile_change_password",
        }
    )

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        return self.get_response(request)

    def process_view(
        self,
        request: HttpRequest,
        view_func: Callable[..., Any],
        view_args: tuple[Any, ...],
        view_kwargs: dict[str, Any],
    ) -> HttpResponse | None:
        if not request.session.get(PASSWORD_CHANGE_SESSION_KEY):
            return None
        view_name = request.resolver_match.view_name if request.resolver_match else None
        if view_name in self.allowed_views or not request.user.is_authenticated:
            return None
        if request.method in {"GET", "HEAD"} and "text/html" in request.headers.get("Accept", ""):
            return redirect("profile_page")
        return JsonResponse(
            {
                "error": in_language(request, _PASSWORD_FIRST),
                "code": "password_change_required",
            },
            status=403,
        )


class StudentPortalDefaultsMiddleware:
    """Start the student login flow in Arabic until the user chooses a language.

    ``LocaleMiddleware`` still owns explicit language selection through Django's
    language cookie.  The login entry point supplies and persists the Arabic
    default when that cookie is absent, so the choice follows the student into
    every portal page. Staff pages and locale-aware APIs retain their existing
    behaviour, and students can still deliberately switch to English.
    """

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        language_cookie = settings.LANGUAGE_COOKIE_NAME
        if not request.path.startswith("/student/login/") or language_cookie in request.COOKIES:
            return self.get_response(request)

        request.LANGUAGE_CODE = "ar"
        with translation.override("ar"):
            response = self.get_response(request)
        response.set_cookie(
            language_cookie,
            "ar",
            max_age=settings.LANGUAGE_COOKIE_AGE,
            path=settings.LANGUAGE_COOKIE_PATH,
            domain=settings.LANGUAGE_COOKIE_DOMAIN,
            secure=settings.LANGUAGE_COOKIE_SECURE,
            httponly=settings.LANGUAGE_COOKIE_HTTPONLY,
            samesite=settings.LANGUAGE_COOKIE_SAMESITE,
        )
        return response
