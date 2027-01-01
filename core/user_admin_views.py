from collections.abc import Callable
from functools import wraps
from typing import Any

from django.contrib.auth.models import Group, User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET, require_POST

from core.authz import role_required
from core.models import UserScope
from core.people_views import people_page
from core.services.access.resolver import enabled
from core.services.audit import log_audit_event
from core.services.rbac import (
    ROLE_EXAM_COMMITTEE,
    ROLE_NAMES,
    ROLE_STUDENT,
    ROLE_SUPER_ADMIN,
    ensure_role_groups,
    ensure_scope_schema,
    get_user_role,
    kept_link,
    set_user_scope,
)
from core.sidebar_context import get_sidebar_context
from core.utils import parse_json_body as _parse_json_body


def _is_student_account(user: User) -> bool:
    """Student accounts are owned by the OTP portal, not the staff admin UI."""
    return user.groups.filter(name=ROLE_STUDENT).exists()


def _older_roles_only(view: Callable[..., JsonResponse]) -> Callable[..., JsonResponse]:
    """These write the older single role, which nobody reads while the new roles decide."""

    @wraps(view)
    def wrapper(request: HttpRequest, *args: Any, **kwargs: Any) -> JsonResponse:
        if enabled():
            return JsonResponse(
                {"error": "Accounts are changed on the people page.", "code": "USE_PEOPLE_PAGE"},
                status=409,
            )
        return view(request, *args, **kwargs)

    return wrapper


@role_required(ROLE_SUPER_ADMIN)
@require_GET
def user_management_page(request: HttpRequest) -> HttpResponse:
    if enabled():
        return people_page(request)
    return render(request, "core/user_management.html", get_sidebar_context(request))


@role_required(ROLE_SUPER_ADMIN)
@require_GET
def users_list_view(request: HttpRequest) -> JsonResponse:
    ensure_scope_schema()
    items: list[dict[str, object]] = []
    scope_rows = {row.user_id: row for row in UserScope.objects.all()}
    for u in User.objects.all().order_by("username").prefetch_related("groups"):
        scope = {
            "advisor_id": "",
            "departments": [],
        }
        # Reuse existing scope helper via set/get table directly through service
        from core.services.rbac import get_user_scope

        scope_data = get_user_scope(u, scope_rows.get(u.id))
        scope["advisor_id"] = str(scope_data.get("advisor_id", ""))
        scope["departments"] = list(scope_data.get("departments", []))
        items.append(
            {
                "id": u.id,
                "username": u.username,
                "is_active": u.is_active,
                "is_superuser": u.is_superuser,
                "role": get_user_role(u),
                "advisor_id": scope["advisor_id"],
                "departments": scope["departments"],
                "last_login": u.last_login.isoformat() if u.last_login else None,
                "date_joined": u.date_joined.isoformat() if u.date_joined else None,
            }
        )

    return JsonResponse({"count": len(items), "items": items})


@role_required(ROLE_SUPER_ADMIN)
@require_POST
@_older_roles_only
def users_create_view(request: HttpRequest) -> JsonResponse:
    ensure_role_groups()
    ensure_scope_schema()
    payload, err = _parse_json_body(request)
    if err:
        return err

    username = str(payload.get("username", "")).strip()
    password = str(payload.get("password", "")).strip()
    role = str(payload.get("role", "")).strip()
    advisor_id = str(payload.get("advisor_id", "")).strip()
    departments = str(payload.get("departments", "")).strip()

    if not username or not password or role not in ROLE_NAMES:
        return JsonResponse(
            {"error": "username, password, and valid role are required"}, status=400
        )

    if role == ROLE_EXAM_COMMITTEE:
        advisor_id = departments = ""

    try:
        validate_password(password)
    except ValidationError as exc:
        return JsonResponse({"error": " ".join(exc.messages)}, status=400)

    if User.objects.filter(username=username).exists():
        return JsonResponse({"error": "username already exists"}, status=400)

    with transaction.atomic():
        user = User.objects.create_user(username=username, password=password, is_active=True)
        user.groups.clear()
        user.groups.add(Group.objects.get(name=role))
        set_user_scope(int(user.id), advisor_id=advisor_id, departments=departments)

    log_audit_event(
        request,
        action="user.create",
        status="success",
        details={
            "username": username,
            "role": role,
            "advisor_id": advisor_id,
            "departments": departments,
        },
    )
    return JsonResponse({"ok": True, "username": username, "role": role})


@role_required(ROLE_SUPER_ADMIN)
@require_POST
@_older_roles_only
def users_update_role_view(request: HttpRequest) -> JsonResponse:
    ensure_role_groups()
    ensure_scope_schema()
    payload, err = _parse_json_body(request)
    if err:
        return err

    username = str(payload.get("username", "")).strip()
    role = str(payload.get("role", "")).strip()
    advisor_id = str(payload.get("advisor_id", "")).strip()
    departments = str(payload.get("departments", "")).strip()

    if not username or role not in ROLE_NAMES:
        return JsonResponse({"error": "username and valid role are required"}, status=400)

    user = User.objects.filter(username=username).first()
    if user is None:
        return JsonResponse({"error": "user not found"}, status=404)
    if _is_student_account(user):
        # Promoting a student account would silently drop its student_id binding and
        # hand a staff role to an OTP-provisioned identity.
        return JsonResponse(
            {"error": "Student accounts are managed by the OTP portal."}, status=409
        )

    with transaction.atomic():
        if role != ROLE_SUPER_ADMIN:
            # A group change cannot remove Django's superuser override. Refuse
            # instead of presenting an account as restricted when it is not.
            # Everybody locks in this order, so that two administrators who change each
            # other at once wait for one another instead of deadlocking.
            active = list(User.objects.select_for_update().filter(is_active=True).order_by("pk"))
            user = next((u for u in active if u.pk == user.pk), None) or (
                User.objects.select_for_update().get(pk=user.pk)
            )
            if user.is_superuser:
                return JsonResponse(
                    {"error": "Remove Django superuser privileges before changing the role."},
                    status=409,
                )
            if user.is_active and get_user_role(user) == ROLE_SUPER_ADMIN:
                active_admins = [u for u in active if get_user_role(u) == ROLE_SUPER_ADMIN]
                if len(active_admins) <= 1:
                    return JsonResponse(
                        {"error": "Cannot change the role of the last active SUPER_ADMIN user."},
                        status=409,
                    )
            # Only an administrator keeps the mark that opens Django's own admin.
            user.is_staff = False
            user.save(update_fields=["is_staff"])
        if role == ROLE_EXAM_COMMITTEE:
            advisor_id = departments = ""
        advisor_id = kept_link(user.pk, advisor_id)
        user.groups.clear()
        user.groups.add(Group.objects.get(name=role))
        set_user_scope(int(user.id), advisor_id=advisor_id, departments=departments)

    log_audit_event(
        request,
        action="user.update_role",
        status="success",
        details={
            "username": username,
            "role": role,
            "advisor_id": advisor_id,
            "departments": departments,
        },
    )
    return JsonResponse({"ok": True, "username": username, "role": role})


@role_required(ROLE_SUPER_ADMIN)
@require_POST
@_older_roles_only
def users_set_password_view(request: HttpRequest) -> JsonResponse:
    payload, err = _parse_json_body(request)
    if err:
        return err
    username = str(payload.get("username", "")).strip()
    new_password = str(payload.get("new_password", "")).strip()

    if not username or not new_password:
        return JsonResponse({"error": "username and new_password are required"}, status=400)

    user = User.objects.filter(username=username).first()
    if user is None:
        return JsonResponse({"error": "user not found"}, status=404)
    if _is_student_account(user):
        # Giving a student account a usable password permanently blocks its OTP login
        # (provision refuses privileged accounts) and hands over that student's portal.
        return JsonResponse(
            {"error": "Student accounts are managed by the OTP portal."}, status=409
        )

    try:
        validate_password(new_password, user)
    except ValidationError as exc:
        return JsonResponse({"error": " ".join(exc.messages)}, status=400)

    user.set_password(new_password)
    user.save(update_fields=["password"])
    log_audit_event(
        request, action="user.set_password", status="success", details={"username": username}
    )
    return JsonResponse({"ok": True, "username": username})


@role_required(ROLE_SUPER_ADMIN)
@require_POST
@_older_roles_only
def users_set_active_view(request: HttpRequest) -> JsonResponse:
    payload, err = _parse_json_body(request)
    if err:
        return err
    username = str(payload.get("username", "")).strip()
    is_active = bool(payload.get("is_active", True))

    if not username:
        return JsonResponse({"error": "username is required"}, status=400)

    if request.user.username == username and not is_active:
        return JsonResponse({"error": "You cannot deactivate your own account."}, status=400)

    user = User.objects.filter(username=username).first()
    if user is None:
        return JsonResponse({"error": "user not found"}, status=404)

    if get_user_role(user) == ROLE_SUPER_ADMIN and not is_active:
        super_admin_count = sum(
            1 for u in User.objects.all() if get_user_role(u) == ROLE_SUPER_ADMIN and u.is_active
        )
        if super_admin_count <= 1:
            return JsonResponse(
                {"error": "Cannot deactivate the last active SUPER_ADMIN user."}, status=400
            )

    user.is_active = is_active
    user.save(update_fields=["is_active"])
    log_audit_event(
        request,
        action="user.set_active",
        status="success",
        details={"username": username, "is_active": is_active},
    )
    return JsonResponse({"ok": True, "username": username, "is_active": is_active})


@role_required(ROLE_SUPER_ADMIN)
@require_POST
@_older_roles_only
def users_delete_view(request: HttpRequest) -> JsonResponse:
    payload, err = _parse_json_body(request)
    if err:
        return err
    username = str(payload.get("username", "")).strip()

    if not username:
        return JsonResponse({"error": "username is required"}, status=400)

    if request.user.username == username:
        return JsonResponse({"error": "You cannot delete your own account."}, status=400)

    user = User.objects.filter(username=username).first()
    if user is None:
        return JsonResponse({"error": "user not found"}, status=404)

    if get_user_role(user) == ROLE_SUPER_ADMIN:
        super_admin_count = sum(
            1 for u in User.objects.all() if get_user_role(u) == ROLE_SUPER_ADMIN
        )
        if super_admin_count <= 1:
            return JsonResponse({"error": "Cannot delete the last SUPER_ADMIN user."}, status=400)

    user.delete()
    log_audit_event(request, action="user.delete", status="success", details={"username": username})
    return JsonResponse({"ok": True, "username": username})
