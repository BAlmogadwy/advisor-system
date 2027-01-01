"""From the older single role to the new roles, account by account.

Nothing is guessed: an account whose old role or departments cannot be carried over
exactly is reported, and holds no role until the superuser gives one. An account that
already has a role here, now or before, is left alone, so the command can run again.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from django.contrib.auth.models import User

from core.models import Programme, RoleAssignment, UserScope
from core.services.access import writer
from core.services.access.targets import codes_of
from core.services.access.writer import AreaSpec, RoleSpec
from core.services.rbac import (
    ROLE_ADVISOR,
    ROLE_EXAM_COMMITTEE,
    ROLE_GENERAL_ADVISOR,
    ROLE_STUDENT,
    ROLE_SUPER_ADMIN,
)

Role = RoleAssignment.Role
WHOLE_COLLEGE = AreaSpec("college")


@dataclass(frozen=True)
class Line:
    username: str
    active: bool
    old: str
    new: RoleSpec | None
    #: "same", "gains", "loses", "asks" (needs a decision), "skip"
    change: str
    note: str = ""


def _old_role(user: User, groups: set[str]) -> str:
    """The old role, by the old rules' own order of priority."""
    if user.is_superuser or ROLE_SUPER_ADMIN in groups:
        return ROLE_SUPER_ADMIN
    if ROLE_STUDENT in groups:
        return ROLE_STUDENT
    for role in (ROLE_EXAM_COMMITTEE, ROLE_GENERAL_ADVISOR, ROLE_ADVISOR):
        if role in groups:
            return role
    return ""


def plan(roles: Mapping[str, str] | None = None) -> list[Line]:
    """What each account would hold. ``roles``: a department role to give a former
    General advisor instead, by username (``{"someone": "head"}``)."""
    chosen = dict(roles or {})
    known = set(Programme.objects.values_list("code", flat=True))
    done = set(RoleAssignment.objects.values_list("user_id", flat=True))
    scopes = {row.user_id: row for row in UserScope.objects.all()}
    lines = []
    for user in User.objects.prefetch_related("groups").order_by("username"):
        groups = {group.name for group in user.groups.all()}
        old, scope = _old_role(user, groups), scopes.get(user.pk)
        linked = bool(scope and str(scope.advisor_id or "").strip())

        def line(
            new: RoleSpec | None,
            change: str,
            note: str = "",
            *,
            _user: User = user,
            _old: str = old,
            _linked: bool = linked,
        ) -> Line:
            if _linked and new is not None and new.role != Role.ADVISOR:
                note = "; ".join(filter(None, [note, "an advisor's account: also Advisor"]))
            return Line(_user.username, _user.is_active, _old, new, change, note)

        if user.pk in done:
            lines.append(line(None, "skip", "already has new roles"))
        elif old == ROLE_STUDENT or (scope is not None and scope.student_id is not None):
            lines.append(line(None, "skip", "student"))
        elif old == ROLE_SUPER_ADMIN:
            lines.append(line(RoleSpec(Role.SUPERUSER), "same"))
        elif old == ROLE_ADVISOR:
            note = "" if linked else "no advisor link: sees no student, as before"
            lines.append(line(RoleSpec(Role.ADVISOR), "same", note))
        elif old == ROLE_EXAM_COMMITTEE:
            lines.append(line(RoleSpec(Role.EXAM_COMMITTEE, (WHOLE_COLLEGE,)), "same"))
        elif old == ROLE_GENERAL_ADVISOR:
            lines.append(line(*_general(user.username, scope, known, chosen)))
        else:
            lines.append(line(None, "skip", "no role"))
    return lines


def _general(
    username: str, scope: UserScope | None, known: set[str], chosen: Mapping[str, str]
) -> tuple[RoleSpec | None, str, str]:
    text = str(scope.departments or "") if scope else ""
    codes = codes_of(text.replace(";", ","))
    if not codes:
        return None, "asks", "no programmes on the account"
    if codes - known:
        return None, "asks", f"unknown programmes: {', '.join(sorted(codes - known))}"
    role = chosen.get(username, Role.GENERAL_ADVISOR.value)
    if role not in (Role.GENERAL_ADVISOR, Role.HEAD, Role.TIMETABLE_COMMITTEE, Role.VICE_DEAN):
        return None, "asks", f"not a department role: {role}"
    areas = tuple(sorted(AreaSpec("programme", code) for code in codes))
    note = "works in these programmes only; before, timetables of every department"
    if role == Role.GENERAL_ADVISOR:
        note += "; views timetables, no longer edits them"
    return RoleSpec(role, areas), "loses", note


def apply(lines: list[Line], actor: writer.Actor = writer.SERVER) -> int:
    """Give the planned roles; each account in its own transaction. The old groups are
    not touched, so the old rules go on deciding until the switch."""
    ids = dict(User.objects.values_list("username", "pk"))
    given = 0
    for line in lines:
        if line.new is None:
            continue
        writer.set_roles(actor, ids[line.username], [line.new])
        given += 1
    return given
