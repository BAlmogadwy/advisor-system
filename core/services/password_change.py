"""A shared first password must be replaced at first sign-in (owner 2026-12-03).

``seed_advisors`` gives every advisor account it creates the same first password
and sets ``UserScope.password_change_required``. Signing in copies the flag into
the session, so ``PasswordChangeRequiredMiddleware`` reads no extra row per
request; setting a new password on the profile page clears both.
"""

from typing import Any

from django.http import HttpRequest

from core.models import UserScope

SESSION_KEY = "password_change_required"


def mark_session_on_login(
    sender: Any, request: HttpRequest | None = None, user: Any = None, **kwargs: Any
) -> None:
    """``user_logged_in`` receiver: carry the account's flag into its new session."""
    if request is None or user is None or not hasattr(request, "session"):
        return
    if UserScope.objects.filter(user_id=user.pk, password_change_required=True).exists():
        request.session[SESSION_KEY] = True
    else:
        request.session.pop(SESSION_KEY, None)


def clear_password_change_required(request: HttpRequest, user: Any) -> None:
    """The account has set its own password: release it."""
    UserScope.objects.filter(user_id=user.pk, password_change_required=True).update(
        password_change_required=False
    )
    request.session.pop(SESSION_KEY, None)
