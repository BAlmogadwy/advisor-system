"""Self-service profile endpoints for authenticated users.

Allows any logged-in user to view their profile and change
their own username or password.
"""

import json

from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET, require_POST

from core.models import Student
from core.services.access.display import role_list
from core.services.access.refusals import is_arabic
from core.services.access.resolver import access_of, enabled
from core.services.audit import log_audit_event
from core.services.password_change import SESSION_KEY as PASSWORD_CHANGE_SESSION_KEY
from core.services.password_change import clear_password_change_required
from core.services.password_limits import admit, password_was_right, refusal_text
from core.services.rbac import ROLE_STUDENT, get_user_role, get_user_scope
from core.sidebar_context import get_sidebar_context


@login_required(login_url="login")
@require_GET
def profile_page(request: HttpRequest) -> HttpResponse:
    """Render the self-service profile settings page."""
    context = get_sidebar_context(request)
    context["password_change_required"] = bool(request.session.get(PASSWORD_CHANGE_SESSION_KEY))
    return render(request, "core/profile.html", context)


@login_required(login_url="login")
@require_GET
def profile_me_view(request: HttpRequest) -> JsonResponse:
    """Return current user info."""
    scope = get_user_scope(request.user)
    return JsonResponse(
        {
            "ok": True,
            "user": {
                "id": request.user.id,
                "username": request.user.username,
                "role": get_user_role(request.user),
                "advisor_id": scope.get("advisor_id", ""),
                "departments": scope.get("departments", []),
                **(
                    {"roles": role_list(access_of(request.user), arabic=is_arabic(request))}
                    if enabled()
                    else {}
                ),
            },
        }
    )


@login_required(login_url="login")
@require_POST
def profile_change_username_view(request: HttpRequest) -> JsonResponse:
    """Change own username."""
    try:
        payload = json.loads(request.body.decode("utf-8")) if request.body else {}
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({"error": "Invalid JSON"}, status=400)

    new_username = str(payload.get("new_username", "")).strip()
    if not new_username:
        return JsonResponse({"error": "Username cannot be empty"}, status=400)

    if len(new_username) > 150:
        return JsonResponse({"error": "Username too long (max 150)"}, status=400)

    # Defence-in-depth for student identity: students cannot rename themselves, and
    # no one may claim a username that is a real Student ID (identity is bound to the
    # immutable UserScope.student_id, but this removes any confusion/pre-claim vector).
    if get_user_scope(request.user).get("role") == ROLE_STUDENT:
        return JsonResponse({"error": "Students cannot change their username."}, status=403)
    if new_username.isdigit() and Student.objects.filter(student_id=int(new_username)).exists():
        return JsonResponse({"error": "This username is reserved."}, status=400)

    user = request.user
    assert isinstance(user, User)
    if User.objects.filter(username=new_username).exclude(id=user.id).exists():
        return JsonResponse({"error": "Username already taken"}, status=400)

    old_username = user.username
    user.username = new_username
    user.save(update_fields=["username"])

    log_audit_event(
        request,
        action="profile.change_username",
        status="success",
        details={"old": old_username, "new": new_username},
    )

    return JsonResponse({"ok": True, "username": new_username})


@login_required(login_url="login")
@require_POST
def profile_change_password_view(request: HttpRequest) -> JsonResponse:
    """Change own password (requires current password)."""
    try:
        payload = json.loads(request.body.decode("utf-8")) if request.body else {}
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({"error": "Invalid JSON"}, status=400)

    current_password = str(payload.get("current_password", ""))
    new_password = str(payload.get("new_password", ""))

    if not current_password or not new_password:
        return JsonResponse(
            {"error": "Both current_password and new_password are required"},
            status=400,
        )

    user = request.user
    assert isinstance(user, User)
    admission = admit(request, user.get_username())
    if admission.wait:
        return JsonResponse({"error": refusal_text(request, admission)}, status=429)
    if not (admission.is_for(user) and user.check_password(current_password)):
        return JsonResponse({"error": "Current password is incorrect"}, status=400)
    # Now, not after the change: a new password that the rules refuse is no wrong try.
    password_was_right(admission)
    if new_password == current_password:
        # A shared first password "changed" to itself is still shared.
        return JsonResponse(
            {"error": "The new password must differ from the current one"}, status=400
        )

    try:
        validate_password(new_password, user)
    except ValidationError as exc:
        return JsonResponse({"error": " ".join(exc.messages)}, status=400)

    user.set_password(new_password)
    user.save(update_fields=["password"])

    # Keep the session alive after password change
    update_session_auth_hash(request, user)
    clear_password_change_required(request, user)

    log_audit_event(
        request,
        action="profile.change_password",
        status="success",
    )

    return JsonResponse({"ok": True})
