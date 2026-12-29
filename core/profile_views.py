"""Self-service profile endpoints for authenticated users.

Allows any logged-in user to view their profile and change
their own username or password.
"""

import json

from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.core.exceptions import ValidationError
from django.db.models import Q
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
from core.services.sign_in_records import password_was_wrong
from core.sidebar_context import get_sidebar_context


def _text(request: HttpRequest, english: str, arabic: str) -> str:
    """The sentence in the language of the page that asked."""
    language = str(getattr(request, "LANGUAGE_CODE", "") or "").lower()
    return arabic if language.startswith("ar") else english


def _error(request: HttpRequest, english: str, arabic: str, status: int = 400) -> JsonResponse:
    return JsonResponse({"error": _text(request, english, arabic)}, status=status)


def _password_reason(request: HttpRequest, reason: ValidationError) -> str:
    """Django's own sentence, which follows the page's language except for one."""
    english = " ".join(reason.messages)
    if reason.code != "password_too_short":
        return english
    # Django ships no Arabic for this one.
    least = (reason.params or {}).get("min_length", 8)
    return _text(request, english, f"كلمة المرور قصيرة جدًا: يجب ألا تقل عن {least} خانات.")


def _fields(request: HttpRequest, *names: str) -> list[str] | None:
    """These texts of the JSON body, "" for one that is not there.

    None if the body is not an object or one of them is not text.
    """
    try:
        payload = json.loads(request.body.decode("utf-8")) if request.body else {}
    except (ValueError, RecursionError):
        # RecursionError: brackets nested too deeply to read.
        return None
    if not isinstance(payload, dict):
        return None
    values = [payload.get(name, "") for name in names]
    return values if all(isinstance(value, str) for value in values) else None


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
    fields = _fields(request, "new_username")
    if fields is None:
        return _error(request, "Invalid JSON", "تعذّرت قراءة الطلب.")

    new_username = fields[0].strip()
    if not new_username:
        return _error(request, "Username cannot be empty", "لا يمكن ترك اسم المستخدم فارغًا.")

    # Defence-in-depth for student identity: students cannot rename themselves, and
    # no one may claim a username that is a real Student ID (identity is bound to the
    # immutable UserScope.student_id, but this removes any confusion/pre-claim vector).
    if get_user_scope(request.user).get("role") == ROLE_STUDENT:
        return _error(
            request,
            "Students cannot change their username.",
            "لا يمكن للطلاب تغيير اسم المستخدم.",
            status=403,
        )

    user = request.user
    assert isinstance(user, User)
    # Only a new name must follow the rule: an account keeps the one it has.
    if new_username != user.username:
        most = User._meta.get_field("username").max_length or 150
        try:
            UnicodeUsernameValidator()(new_username)
            allowed = len(new_username) <= most
        except ValidationError:
            allowed = False
        if not allowed:
            return _error(
                request,
                f"A username may have up to {most} letters, numbers and the signs @ . + - _ "
                "(no spaces).",
                f"يمكن أن يتكون اسم المستخدم من {most} خانة على الأكثر: حروف وأرقام "
                "والرموز @ . + - _ فقط، دون مسافات.",
            )
    # isdecimal, not isdigit: int() refuses characters such as a superscript two.
    if new_username.isdecimal() and Student.objects.filter(student_id=int(new_username)).exists():
        return _error(request, "This username is reserved.", "اسم المستخدم هذا محجوز.")

    # Nor somebody else's email: at the sign-in page that leads to their account.
    taken = Q(username=new_username) | Q(email__iexact=new_username)
    if User.objects.filter(taken).exclude(id=user.id).exists():
        return _error(request, "Username already taken", "اسم المستخدم مستخدم لحساب آخر.")

    old_username = user.username
    user.username = new_username
    user.save(update_fields=["username"])

    log_audit_event(
        request,
        action="profile.change_username",
        status="success",
        # "user_id" too: the row is about the account itself.
        details={"user_id": user.pk, "old": old_username, "new": new_username},
    )

    return JsonResponse({"ok": True, "username": new_username})


@login_required(login_url="login")
@require_POST
def profile_change_password_view(request: HttpRequest) -> JsonResponse:
    """Change own password (requires current password)."""
    fields = _fields(request, "current_password", "new_password")
    if fields is None:
        return _error(request, "Invalid JSON", "تعذّرت قراءة الطلب.")
    current_password, new_password = fields

    if not current_password or not new_password:
        return _error(
            request,
            "Both current_password and new_password are required",
            "أدخل كلمة المرور الحالية وكلمة المرور الجديدة.",
        )

    try:
        # JSON can carry half of a character pair, which no password can be stored with.
        (current_password + new_password).encode("utf-8")
    except UnicodeEncodeError:
        return _error(
            request,
            "A password holds a character that cannot be used.",
            "في كلمة المرور رمز لا يمكن استخدامه.",
        )

    user = request.user
    assert isinstance(user, User)
    admission = admit(request, user.get_username())
    if admission.wait:
        return JsonResponse({"error": refusal_text(request, admission)}, status=429)
    if not (admission.is_for(user) and user.check_password(current_password)):
        password_was_wrong(request, admission, user.get_username())
        return _error(request, "Current password is incorrect", "كلمة المرور الحالية غير صحيحة.")
    # Now, not after the change: a new password that the rules refuse is no wrong try.
    password_was_right(admission)
    if new_password == current_password:
        # A shared first password "changed" to itself is still shared.
        return _error(
            request,
            "The new password must differ from the current one",
            "يجب أن تختلف كلمة المرور الجديدة عن الحالية.",
        )

    try:
        validate_password(new_password, user)
    except ValidationError as exc:
        reasons = [_password_reason(request, reason) for reason in exc.error_list]
        return JsonResponse({"error": " ".join(reasons)}, status=400)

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
