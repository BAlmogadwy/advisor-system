"""Open the student pages as any student, without an emailed code, to test them.

Only for the accounts named in ``STUDENT_TEST_SIGN_IN_USERS``, and only while they are
superusers. For everybody else, and while the setting is empty, the address is not found.

The session becomes an ordinary student session, so what is tested is what a student
gets, and what is saved or sent there is real. It keeps who opened it, only so that the
next student can be chosen without a password: it never leads back to the staff pages.
"""

from __future__ import annotations

from typing import Any

from django.conf import settings
from django.contrib.auth import get_user_model, login
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.utils.crypto import constant_time_compare
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from core.models import Student
from core.services.access.resolver import access_of, enabled
from core.services.student_identity import normalize_student_id
from core.services.student_otp import OTPError, provision_student_user
from core.sidebar_context import get_sidebar_context

_MODEL_BACKEND = "django.contrib.auth.backends.ModelBackend"
#: In a student session opened here: whose it is, and the mark of their password then.
OPENED_BY_SESSION_KEY = "student_test_opened_by"


def tester_of(request: HttpRequest) -> Any | None:
    """The named superuser behind this request, or None. No query while the setting is empty."""
    names = settings.STUDENT_TEST_SIGN_IN_USERS
    if not names or not request.user.is_authenticated:
        return None
    user: Any = request.user
    opened_by = request.session.get(OPENED_BY_SESSION_KEY)
    if opened_by:
        user = get_user_model().objects.filter(pk=opened_by["user_id"]).first()
        # A new password ends the account's sessions, so it ends the way to the next
        # student too. The student session already open lasts as long as any other.
        if user is None or not constant_time_compare(
            opened_by["hash"], user.get_session_auth_hash()
        ):
            return None
    if not user.is_active or user.get_username() not in names:
        return None
    superuser = access_of(user).is_superuser if enabled() else user.is_superuser
    return user if superuser else None


@never_cache
@require_http_methods(["GET", "POST"])
def student_test_sign_in_view(request: HttpRequest) -> HttpResponse:
    tester = tester_of(request)
    if tester is None:
        raise Http404
    if request.method == "GET":
        return _page(request)

    typed = str(request.POST.get("student_id") or "").strip()
    try:
        student_id = normalize_student_id(typed)
    except ValueError:
        return _page(request, typed=typed, error="number", status=400)
    if not Student.objects.filter(student_id=student_id).exists():
        return _page(request, typed=typed, error="unknown", status=404)
    try:
        student_user = provision_student_user(student_id)
    except OTPError:
        return _page(request, typed=typed, error="account", status=409)
    if not student_user.is_active:  # signed in, it would be nobody on the next page
        return _page(request, typed=typed, error="account", status=409)

    opened_by = {"user_id": tester.pk, "hash": tester.get_session_auth_hash()}
    # Not marked as the student's own sign-in (``mark_student_authentication``): a tester's
    # Telegram must not be linked to a student.
    login(request, student_user, backend=_MODEL_BACKEND)
    request.session[OPENED_BY_SESSION_KEY] = opened_by
    return redirect("student_home")


def _page(
    request: HttpRequest, *, typed: str = "", error: str = "", status: int = 200
) -> HttpResponse:
    context = {**get_sidebar_context(request), "typed": typed, "error": error}
    return render(request, "core/student_test_sign_in.html", context, status=status)
