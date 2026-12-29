import logging
import unicodedata

from django.contrib.auth import authenticate, get_user_model, login, logout
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from core.services.password_limits import (
    admit,
    could_be_email,
    password_was_right,
    refusal_text,
    remember_browser,
    wrong_password_text,
)
from core.services.rbac import (
    ROLE_EXAM_COMMITTEE,
    ROLE_STUDENT,
    ensure_role_groups,
    ensure_scope_schema,
    get_user_role,
)
from core.services.sign_in_records import password_was_wrong

logger = logging.getLogger(__name__)


def _safe_login_destination(request: HttpRequest) -> str:
    """Return a same-origin login destination, or an empty string.

    ``login_required`` adds ``?next=`` for protected pages such as the local
    V2.1 launcher.  Preserve that destination without permitting an external
    open redirect.
    """

    candidate = str(request.POST.get("next") or request.GET.get("next") or "").strip()
    if candidate and url_has_allowed_host_and_scheme(
        candidate,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return candidate
    return ""


def _username_of(typed: str) -> str:
    """The username of the account with this email, or else what was typed.

    Everything after it goes by the username, so an account has one count of wrong
    passwords however its owner signs in. The email comes before a username that looks
    the same: people choose their own username, while only an administrator sets an
    email. An email that two active accounts share signs in to neither.
    """
    if not could_be_email(typed):
        return typed
    accounts = get_user_model()._default_manager.filter(email__iexact=typed, is_active=True)
    names = list(accounts.values_list("username", flat=True)[:2])
    return names[0] if len(names) == 1 else typed


@never_cache
@require_http_methods(["GET", "POST"])
def login_view(request: HttpRequest) -> HttpResponse:
    # RBAC bootstrap — log failures but never block login. authenticate()
    # works even if the role groups don't exist, and subsequent requests
    # will retry the bootstrap.
    try:
        ensure_role_groups()
    except Exception:
        logger.exception("ensure_role_groups failed; continuing without RBAC bootstrap")
    try:
        ensure_scope_schema()
    except Exception:
        logger.exception("ensure_scope_schema failed; continuing")

    destination = _safe_login_destination(request)
    if request.user.is_authenticated:
        # While the roles decide, the dashboard itself sends each person to their page.
        if get_user_role(request.user) == ROLE_EXAM_COMMITTEE:
            return redirect("exam_timetable_page")
        return redirect(destination or "dashboard")

    error = ""
    if request.method == "POST":
        username = (request.POST.get("username") or "").strip()
        password = request.POST.get("password") or ""

        error = wrong_password_text(request)
        # An empty field leaves nothing to check, so it costs no try. Nor does a name
        # with a control character: no account has one, and PostgreSQL refuses a null.
        if username and password and all(unicodedata.category(c) != "Cc" for c in username):
            username = _username_of(username)
            admission = admit(request, username)
            if admission.wait:
                error = refusal_text(request, admission)
            else:
                user = authenticate(request, username=username, password=password)
                if user is not None and admission.is_for(user):
                    password_was_right(admission)
                    login(request, user)
                    if get_user_role(user) == ROLE_EXAM_COMMITTEE:
                        response = redirect("exam_timetable_page")
                    else:
                        response = redirect(destination or "dashboard")
                    remember_browser(request, response, user)
                    return response
                password_was_wrong(request, admission, username)

    return render(request, "core/login.html", {"error": error, "next": destination})


@require_POST
def logout_view(request: HttpRequest) -> HttpResponse:
    destination = "login"
    if request.user.is_authenticated:
        try:
            if get_user_role(request.user) == ROLE_STUDENT:
                destination = "student_login"
        except Exception:
            # A role lookup failure must not prevent a user from logging out.
            logger.exception("Unable to resolve logout destination; using staff login")
    logout(request)
    return redirect(destination)
