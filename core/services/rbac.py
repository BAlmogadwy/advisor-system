from datetime import UTC, datetime
from typing import Any

from django.contrib.auth.models import Group

from core.models import UserScope
from core.services.access.resolver import access_of, enabled

ROLE_SUPER_ADMIN = "SUPER_ADMIN"
ROLE_GENERAL_ADVISOR = "GENERAL_ACADEMIC_ADVISOR"
ROLE_ADVISOR = "ADVISOR"
ROLE_EXAM_COMMITTEE = "EXAM_COMMITTEE"
ROLE_STUDENT = "STUDENT"
#: While ``ACCESS_ROLES_ENABLED``: a staff account that is not a superuser. No older
#: check grants this name anything, so a check that was not moved to
#: ``core.services.access`` refuses instead of guessing which old role fits.
ROLE_STAFF = "STAFF"

ROLE_NAMES = [ROLE_SUPER_ADMIN, ROLE_GENERAL_ADVISOR, ROLE_ADVISOR, ROLE_EXAM_COMMITTEE]
# Every auth Group we seed, including the non-staff STUDENT role. STUDENT is kept
# OUT of ROLE_NAMES so the staff admin UI cannot mint students — they are provisioned
# only by the OTP login flow.
_ALL_ROLE_GROUPS = [*ROLE_NAMES, ROLE_STUDENT]

_groups_ensured = False


def ensure_role_groups() -> None:
    global _groups_ensured
    if _groups_ensured:
        return
    for name in _ALL_ROLE_GROUPS:
        Group.objects.get_or_create(name=name)
    _groups_ensured = True


_scope_schema_ensured = False


def ensure_scope_schema() -> None:
    global _scope_schema_ensured
    if _scope_schema_ensured:
        return
    # Schema is managed by Django migrations.
    # Keep this function as a compatibility no-op for existing call sites.
    _scope_schema_ensured = True
    return


def get_assigned_role(user: Any) -> str | None:
    """The role this account was given, or ``None`` when it is in no role group.

    A superuser has the highest role without a group.
    """
    if enabled():
        access = access_of(user)
        if access.is_superuser:
            return ROLE_SUPER_ADMIN
        return {"student": ROLE_STUDENT, "staff": ROLE_STAFF}.get(access.kind)
    if user.is_superuser:
        return ROLE_SUPER_ADMIN
    # ``.all()`` rather than ``values_list``, so that a list of accounts can prefetch.
    group_names = {group.name for group in user.groups.all()}
    if ROLE_SUPER_ADMIN in group_names:
        return ROLE_SUPER_ADMIN
    # Committee membership must not inherit access from leftover advisor groups.
    # A student identity must never gain committee privileges from mixed groups.
    if ROLE_EXAM_COMMITTEE in group_names:
        return ROLE_STUDENT if ROLE_STUDENT in group_names else ROLE_EXAM_COMMITTEE
    if ROLE_GENERAL_ADVISOR in group_names:
        return ROLE_GENERAL_ADVISOR
    # A student is in the STUDENT group and must NEVER fall through to the ADVISOR
    # default below — that fall-through would hand them advisor-tier access.
    if ROLE_STUDENT in group_names:
        return ROLE_STUDENT
    return ROLE_ADVISOR if ROLE_ADVISOR in group_names else None


def get_user_role(user: Any) -> str:
    """The assigned role, reading an account without one as ADVISOR.

    Such an account never reaches a view that asks: ``RoleRequiredMiddleware``
    (core/middleware.py) refuses it first.
    """
    return get_assigned_role(user) or ("" if enabled() else ROLE_ADVISOR)


_UNREAD = object()


def get_user_scope(user: Any, row: Any = _UNREAD) -> dict[str, Any]:
    """``row`` is the account's ``UserScope`` (or ``None``) when the caller has read it."""
    scope = UserScope.objects.filter(user_id=user.id).first() if row is _UNREAD else row

    advisor_id = str(scope.advisor_id).strip() if scope and scope.advisor_id else ""
    deps_text = str(scope.departments).strip() if scope and scope.departments else ""
    departments = [x.strip().upper() for x in deps_text.replace(";", ",").split(",") if x.strip()]

    role = get_user_role(user)
    if enabled():
        # The roles say where and whose, never this older text.
        departments, advisor_id = [], access_of(user).advisor_id
    # A student's identity is the IMMUTABLE student_id persisted on UserScope at
    # provisioning time — never the mutable username (which a user can self-change).
    # Read only for STUDENT-role users so an advisor scope never carries a student_id.
    student_id = scope.student_id if (role == ROLE_STUDENT and scope and scope.student_id) else None

    return {
        "role": role,
        "advisor_id": advisor_id,
        "departments": departments,
        "student_id": student_id,
    }


def kept_link(user_id: int, chosen: str) -> str:
    """The advisor number of an account after a change of its role: the one it has. Who advises
    whom is what the university's portal says, so ``chosen`` counts only where it has none."""
    links = UserScope.objects.filter(user_id=user_id).values_list("advisor_id", flat=True)
    return (links.first() or "").strip() or chosen.strip()


#: Distinguishes "leave the student identity alone" from "clear it". `None` is not
#: usable for that, because it is also the value every staff scope legitimately
#: holds.
_KEEP = object()


def set_user_scope(
    user_id: int,
    advisor_id: str = "",
    departments: str = "",
    student_id: Any = _KEEP,
) -> None:
    """Write a user's scope, preserving the student link unless asked to change it.

    `student_id` used to sit in `defaults` with a `None` default, so every staff
    path that called this to set departments — user admin, seeding, the advisor
    importer — silently NULLed it. For a student that erases the one authoritative
    copy of who they are, and the symptom is that every adviser request 403s with
    nothing to say why. Pass `student_id=None` explicitly to clear it.
    """
    link = UserScope.objects.filter(user_id=user_id).values_list("advisor_id", flat=True).first()
    defaults: dict[str, Any] = {
        "advisor_id": advisor_id.strip(),
        "departments": departments.strip(),
        "updated_at": datetime.now(UTC).isoformat(),
    }
    if student_id is not _KEEP:
        defaults["student_id"] = student_id
    UserScope.objects.update_or_create(user_id=user_id, defaults=defaults)
    if student_id is _KEEP and defaults["advisor_id"] != (link or "").strip():
        from core.services.people_names import link_account

        link_account(user_id, defaults["advisor_id"])
