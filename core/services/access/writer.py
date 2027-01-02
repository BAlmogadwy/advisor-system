"""The only place that gives, changes or ends a staff role.

Every change of privilege, switching an account off or on and deleting one take the
same lock, so two superusers cannot take each other out, and one active superuser
without an end date always remains.

Locks: the audit log's lock of this process first, then the rows without waiting. A
save that holds the account's row may itself be waiting for the audit log, so waiting
here for its row would stop both for ever; instead everything is let go and tried
again. Work that also changes rows which are written without this lock (``alone`` with
``names``) waits for each of them a second at most, for the same reason.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Any, TypeVar

from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import Group, User
from django.db import OperationalError, connection
from django.db.models import Q, QuerySet
from django.utils import timezone

from core.models import (
    AcademicAdvisor,
    AccessLock,
    Department,
    Programme,
    RoleArea,
    RoleAssignment,
    UserScope,
)
from core.services import people_names
from core.services.access import catalogue
from core.services.access.resolver import today
from core.services.audit import AuditUnavailable, audited_transaction, record_audit_event

Role = RoleAssignment.Role
T = TypeVar("T")
_PATIENCE_S, _PAUSE_S = 10, 0.05
_inside = threading.local()

_NOTE_LENGTH = 200


class RoleChangeRefused(Exception):
    """A change that must not happen, with the words for the person who asked."""

    def __init__(
        self, code: str, text: str, text_ar: str, *, status: int = 409, role: str = ""
    ) -> None:
        super().__init__(text)
        self.code, self.text, self.text_ar, self.status = code, text, text_ar, status
        #: The role the words are about, "" for the whole change.
        self.role = role


def _refused(
    code: str, text: str, text_ar: str, *, status: int = 409, role: str = ""
) -> RoleChangeRefused:
    return RoleChangeRefused(code, text, text_ar, status=status, role=role)


@dataclass(frozen=True, order=True)
class AreaSpec:
    """``code``: a department's or a programme's code; empty for the whole college."""

    kind: str
    code: str = ""
    side: str = "B"

    def words(self) -> str:
        where = "college" if self.kind == RoleArea.Kind.COLLEGE else self.code
        return where if self.side == "B" else f"{where}:{self.side}"


@dataclass(frozen=True)
class RoleSpec:
    role: str
    areas: tuple[AreaSpec, ...] = ()
    ends_on: date | None = None
    note: str = ""

    def words(self) -> str:
        where = ", ".join(area.words() for area in sorted(self.areas))
        until = f" until {self.ends_on.isoformat()}" if self.ends_on else ""
        return f"{self.role}{f' [{where}]' if where else ''}{until}"


@dataclass(frozen=True)
class Actor:
    """Who makes the change, and through which address."""

    user_id: int | None
    username: str
    role: str = ""
    endpoint: str = ""
    method: str = ""


SERVER = Actor(None, "server command", "SYSTEM", "manage.py", "COMMAND")


@dataclass(frozen=True)
class Review:
    """What a change would do, told before it is made."""

    before: tuple[RoleSpec, ...]
    after: tuple[RoleSpec, ...]
    #: It gives, changes or ends the superuser role: the password is asked again.
    needs_password: bool
    #: The number of the advisor whose account it is, before and after; "" for nobody's.
    advisor: tuple[str, str]


@dataclass(frozen=True)
class RoleChange:
    before: tuple[str, ...]
    after: tuple[str, ...]
    version: int
    details: dict[str, Any] = field(default_factory=dict)

    @property
    def changed(self) -> bool:
        return self.before != self.after


def alone(work: Callable[[], T], *, names: bool = False) -> T:
    """Run ``work`` in one transaction that holds the lock of all access changes, and with
    ``names`` the lock of the list of people too.

    Called inside another ``alone`` it is a part of that one, which holds the locks and which
    alone may let them go to try again.
    """
    if getattr(_inside, "alone", False):
        return work()
    until = time.monotonic() + _PATIENCE_S
    while True:
        try:
            with audited_transaction():
                if names:
                    _wait_a_second_at_most()
                    people_names.hold_the_list()
                AccessLock.objects.select_for_update(nowait=True).get(pk=AccessLock.ADMIN)
                _inside.alone = True
                try:
                    return work()
                finally:
                    _inside.alone = False
        except (OperationalError, AuditUnavailable) as exc:
            if not _is_busy(exc):
                raise
        if time.monotonic() > until:
            raise _refused(
                "BUSY",
                "Other work is changing the same records. Try again in a moment.",
                "عمل آخر يغيّر السجلات نفسها الآن. حاول مرة أخرى بعد قليل.",
            )
        time.sleep(_PAUSE_S)


def _wait_a_second_at_most() -> None:
    """From here to the end of the transaction no lock is waited for longer."""
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SET LOCAL lock_timeout = '1s'")


def _is_busy(exc: BaseException) -> bool:
    if isinstance(exc, AuditUnavailable):
        exc = exc.__cause__ or exc
    # Each PostgreSQL driver has a name of its own for the code.
    state = getattr(exc.__cause__, "sqlstate", "") or getattr(exc.__cause__, "pgcode", "")
    return state in {"55P03", "40P01"} or "locked" in str(exc).lower()


def _hold(user_id: int) -> tuple[User, UserScope]:
    """The account and its scope row, locked; the row is made when it is missing."""
    user = User.objects.filter(pk=user_id).first()
    if user is None:
        raise _refused("NOT_FOUND", "Account not found.", "الحساب غير موجود.", status=404)
    UserScope.objects.get_or_create(user_id=user_id)
    scope = UserScope.objects.select_for_update(nowait=True).get(user_id=user_id)
    return user, scope


def is_student(user: User, scope: UserScope | None = None) -> bool:
    """A student's account: it never holds a staff role."""
    from core.services.rbac import ROLE_STUDENT

    if scope is not None and scope.student_id is not None:
        return True
    return user.groups.filter(name=ROLE_STUDENT).exists()


def _no_student(user: User, scope: UserScope) -> None:
    if is_student(user, scope):
        raise _refused(
            "STUDENT_ACCOUNT",
            "This is a student's account. It signs in by e-mail and cannot hold a staff role.",
            "هذا حساب طالب، يدخل برمز البريد ولا يمكن أن يحمل دورًا وظيفيًا.",
        )


def permanent_superusers() -> set[int]:
    """The active accounts that stay superuser without an end date."""
    held = Q(
        role_assignments__role=Role.SUPERUSER,
        role_assignments__ended_at__isnull=True,
        role_assignments__ends_on__isnull=True,
    )
    return set(
        User.objects.filter(is_active=True)
        .filter(Q(is_superuser=True) | held)
        .values_list("pk", flat=True)
    )


def _last_superuser() -> RoleChangeRefused:
    return _refused(
        "LAST_SUPERUSER",
        "One active superuser without an end date must remain.",
        "يجب أن يبقى مدير نظام واحد نشط على الأقل دون تاريخ انتهاء.",
    )


def _one_superuser_stays(before: set[int]) -> None:
    """Refuse the change that took the last one away. Where there was none ``before``
    (a new site), nothing is lost: other people's roles do not wait for one."""
    if before and not permanent_superusers():
        raise _last_superuser()


def specs_of(user_id: int, *, every: bool = False) -> tuple[RoleSpec, ...]:
    """The roles this account holds now (an expired one too, until it is ended).

    Without one that this version does not know, as after a way back to it: that one gives
    nothing here, and it stays as it is whatever is changed beside it. ``every``: with it, for
    whoever writes down what an account holds."""
    rows = (
        RoleAssignment.objects.filter(user_id=user_id, ended_at__isnull=True)
        .prefetch_related("areas__department", "areas__programme")
        .order_by("role")
    )
    return tuple(_spec(row) for row in rows if every or row.role in catalogue.BUNDLES)


def held_by(user: User, *, every: bool = False) -> tuple[RoleSpec, ...]:
    """``specs_of``, and the superuser role of an account that Django itself lets do
    everything, whether or not it was given here."""
    specs = specs_of(user.pk, every=every)
    if user.is_superuser and all(spec.role != Role.SUPERUSER for spec in specs):
        specs = (*specs, RoleSpec(Role.SUPERUSER.value))
    return specs


def _superuser_part(specs: Iterable[RoleSpec]) -> RoleSpec | None:
    return next((spec for spec in specs if spec.role == Role.SUPERUSER), None)


def _needs_password(actor: Actor, confirmed: bool) -> None:
    """Whoever touches a superuser shows again that it is them, not an open computer."""
    if actor.user_id is not None and not confirmed:
        raise _refused(
            "PASSWORD_NEEDED",
            "Enter your own password to change a superuser.",
            "أدخل كلمة مرورك لتغيير حساب مدير نظام.",
            status=403,
        )


def _not_oneself(actor: Actor, user_id: int) -> None:
    if actor.user_id == user_id:
        raise _refused(
            "OWN_ACCOUNT",
            "You cannot do this to your own account.",
            "لا يمكنك تنفيذ هذا على حسابك أنت.",
        )


def _spec(row: RoleAssignment) -> RoleSpec:
    areas = []
    for area in row.areas.all():
        place = area.department or area.programme
        areas.append(AreaSpec(area.kind, place.code if place else "", area.side))
    return RoleSpec(row.role, tuple(sorted(areas)), row.ends_on, row.note)


def _checked(specs: Iterable[RoleSpec], held: dict[str, RoleSpec]) -> dict[str, RoleSpec]:
    wanted: dict[str, RoleSpec] = {}
    for spec in specs:
        if spec.role not in catalogue.BUNDLES:
            raise _refused("ROLE_UNKNOWN", "Unknown role.", "دور غير معروف.", status=400)
        if spec.role in wanted:
            raise _refused(
                "ROLE_TWICE", "Each role may be given once.", "يُعطى كل دور مرة واحدة.", status=400
            )
        areas = tuple(sorted(set(spec.areas)))
        if spec.role in catalogue.AREA_ROLES and not areas:
            name, name_ar = (
                catalogue.ROLE_TEXT[spec.role].name,
                catalogue.ROLE_TEXT[spec.role].name_ar,
            )
            raise _refused(
                "AREA_MISSING",
                f"Choose where the role “{name}” works.",
                f"اختر نطاق عمل دور «{name_ar}».",
                status=400,
                role=spec.role,
            )
        if spec.role not in catalogue.AREA_ROLES:
            areas = ()
        clean = RoleSpec(spec.role, areas, spec.ends_on, spec.note.strip()[:_NOTE_LENGTH])
        # A role that already ended keeps its past date until it is changed.
        if clean.ends_on and clean.ends_on < today() and held.get(spec.role) != clean:
            raise _refused(
                "ENDS_IN_PAST",
                "The end date is in the past.",
                "تاريخ الانتهاء في الماضي.",
                status=400,
                role=spec.role,
            )
        wanted[spec.role] = clean
    return wanted


def _link(scope: UserScope) -> str:
    """The number of the advisor whose account this is, "" for nobody's."""
    return (scope.advisor_id or "").strip()


def _stays(link: str, chosen: str | None) -> str:
    """The link after a change of roles: an advisor's account stays theirs. Who advises whom is
    what the university's portal says, so ``chosen`` counts only for an account of nobody."""
    return link or (chosen or "").strip()


def _wanted(
    specs: Iterable[RoleSpec], held: dict[str, RoleSpec], linked: str
) -> dict[str, RoleSpec]:
    """``specs``, checked. An advisor's account has the role Advisor whatever else it is given,
    and without a last day: without that role their students would have no advisor here."""
    wanted = _checked(specs, held)
    if linked:
        advises = wanted.get(Role.ADVISOR) or held.get(Role.ADVISOR)
        wanted[Role.ADVISOR.value] = replace(advises or RoleSpec(Role.ADVISOR.value), ends_on=None)
    return wanted


def _places(specs: Iterable[RoleSpec]) -> tuple[dict[str, Department], dict[str, Programme]]:
    departments = {row.code: row for row in Department.objects.filter(is_active=True)}
    programmes = {row.code: row for row in Programme.objects.filter(is_active=True)}
    for spec in specs:
        for area in spec.areas:
            known = {
                RoleArea.Kind.COLLEGE.value: area.code == "",
                RoleArea.Kind.DEPARTMENT.value: area.code in departments,
                RoleArea.Kind.PROGRAMME.value: area.code in programmes,
            }.get(area.kind, False)
            if not known or area.side not in RoleArea.Side.values:
                raise _refused(
                    "AREA_UNKNOWN",
                    "Unknown department, programme or side.",
                    "قسم أو برنامج أو فئة غير معروفة.",
                    status=400,
                    role=spec.role,
                )
    return departments, programmes


def _end(rows: Iterable[RoleAssignment], actor: Actor) -> None:
    for row in rows:
        row.ended_at = timezone.now()
        row.ended_by_id = actor.user_id
        row.ended_by_username = actor.username
        row.save(update_fields=["ended_at", "ended_by", "ended_by_username"])


def _give(
    user_id: int,
    spec: RoleSpec,
    actor: Actor,
    departments: dict[str, Department],
    programmes: dict[str, Programme],
) -> None:
    row = RoleAssignment.objects.create(
        user_id=user_id,
        role=spec.role,
        ends_on=spec.ends_on,
        note=spec.note,
        granted_by_id=actor.user_id,
        granted_by_username=actor.username,
    )
    RoleArea.objects.bulk_create(
        RoleArea(
            assignment=row,
            kind=area.kind,
            department=departments.get(area.code) if area.kind == "department" else None,
            programme=programmes.get(area.code) if area.kind == "programme" else None,
            side=area.side,
        )
        for area in spec.areas
    )


def audit(actor: Actor, action: str, details: dict[str, Any]) -> None:
    record_audit_event(
        actor_username=actor.username,
        actor_role=actor.role,
        action=action,
        endpoint=actor.endpoint,
        method=actor.method,
        status="success",
        details=details,
    )


def _apply(
    user: User,
    scope: UserScope,
    specs: Sequence[RoleSpec],
    actor: Actor,
    *,
    linked: str,
) -> RoleChange:
    """Make the account hold ``specs`` and be that of the advisor ``linked``. Inside ``alone``,
    the row held."""
    held = {spec.role: spec for spec in specs_of(user.pk)}
    wanted = _wanted(specs, held, linked)
    departments, programmes = _places(
        spec for role, spec in wanted.items() if held.get(role) != spec
    )
    gone = [role for role in held if held[role] != wanted.get(role)]
    new = [spec for role, spec in wanted.items() if held.get(role) != spec]
    before = [spec.words() for spec in held_by(user)]
    link = _link(scope)
    if gone or new or linked != link:
        current = RoleAssignment.objects.filter(user_id=user.pk, ended_at__isnull=True)
        _end(current.filter(role__in=gone), actor)
        for spec in new:
            _give(user.pk, spec, actor, departments, programmes)
        scope.access_version += 1
    scope.staff_account = scope.staff_account or bool(wanted)
    scope.advisor_id = linked
    scope.save(update_fields=["access_version", "staff_account", "advisor_id"])
    if linked != link:
        people_names.link_account(user.pk, linked)
    if Role.SUPERUSER not in wanted and user.is_superuser:
        user.is_superuser = False
        user.save(update_fields=["is_superuser"])
    mirror_old_group(user)
    after = [spec.words() for spec in wanted.values()]
    return RoleChange(
        tuple(sorted(before)),
        tuple(sorted(after)),
        scope.access_version,
        {"advisor_link": [link, linked]} if linked != link else {},
    )


def _expect(scope: UserScope, version: int | None) -> None:
    if version is not None and scope.access_version != version:
        raise _refused(
            "CHANGED_MEANWHILE",
            "Somebody else changed this person's roles after you opened them. "
            "Open the person again and repeat your change.",
            "غيّر شخص آخر أدوار هذا الحساب بعد أن فتحته. افتحه من جديد ثم كرّر التغيير.",
        )


def review(user_id: int, specs: Sequence[RoleSpec], *, advisor_id: str | None = None) -> Review:
    """Check ``specs`` as ``set_roles`` would, and change nothing."""
    user = User.objects.filter(pk=user_id).first()
    if user is None:
        raise _refused("NOT_FOUND", "Account not found.", "الحساب غير موجود.", status=404)
    scope = UserScope.objects.filter(user_id=user_id).first() or UserScope()
    _no_student(user, scope)
    before = held_by(user)
    held = {spec.role: spec for spec in before}
    linked = _stays(_link(scope), advisor_id)
    wanted = _wanted(specs, held, linked)
    _places(spec for role, spec in wanted.items() if held.get(role) != spec)
    was, will = held.get(Role.SUPERUSER), wanted.get(Role.SUPERUSER)
    if was != will and not (user.is_active and will and will.ends_on is None):
        _others_stay(user_id)
    return Review(before, tuple(wanted.values()), was != will, (_link(scope), linked))


def _others_stay(user_id: int) -> None:
    superusers = permanent_superusers()
    if superusers and not superusers - {user_id}:
        raise _last_superuser()


def set_roles(
    actor: Actor,
    user_id: int,
    specs: Sequence[RoleSpec],
    *,
    expected_version: int | None = None,
    advisor_id: str | None = None,
    confirmed: bool = False,
) -> RoleChange:
    """Make this account hold exactly these roles, from its next click on.

    ``advisor_id``: the advisor whose account it is, where it is nobody's yet. An advisor's
    account stays theirs and keeps the role Advisor, whatever ``specs`` say.
    ``confirmed``: the actor has just entered their own password.
    """
    return _set(
        actor,
        user_id,
        specs,
        lambda link: _stays(link, advisor_id),
        expected_version=expected_version,
        confirmed=confirmed,
    )


def _set(
    actor: Actor,
    user_id: int,
    specs: Sequence[RoleSpec] | None,
    whose: Callable[[str], str],
    *,
    expected_version: int | None = None,
    confirmed: bool = False,
) -> RoleChange:
    """``specs``: None for the roles it has. ``whose``: the advisor number it gets, from the
    one it has."""

    def work() -> RoleChange:
        user, scope = _hold(user_id)
        superusers = permanent_superusers()
        _no_student(user, scope)
        _expect(scope, expected_version)
        held = held_by(user)
        roles = held if specs is None else specs
        if _superuser_part(held) != _superuser_part(roles):
            _needs_password(actor, confirmed)
        change = _apply(user, scope, roles, actor, linked=whose(_link(scope)))
        _one_superuser_stays(superusers)
        if change.changed or change.details:
            audit(
                actor,
                "access.roles",
                {
                    "username": user.username,
                    "before": list(change.before),
                    "after": list(change.after),
                    **change.details,
                },
            )
        return change

    return alone(work)


def link_advisor(actor: Actor, user_id: int, advisor_id: str) -> RoleChange:
    """This is the account of that advisor ("": of none), and was of another or of none.

    The portal's data and the repairs of the list of people say that. No change of roles does.
    """
    return _set(actor, user_id, None, lambda _link: advisor_id.strip())


def renumber_advisor(actor: Actor, user_id: int, advisor_id: str) -> None:
    """The advisor this account is linked to has another number now. Unlike a new link
    (``people_names.link_account``) this says nothing about whose account it is."""

    def work() -> None:
        user, scope = _hold(user_id)
        link, scope.advisor_id = scope.advisor_id, advisor_id
        scope.access_version += 1
        scope.save(update_fields=["access_version", "advisor_id"])
        details = {"username": user.username, "advisor_link": [link, advisor_id]}
        audit(actor, "access.roles", details)

    alone(work)


def holding(role: str) -> QuerySet[RoleAssignment, Any]:
    """The ids of the accounts that hold ``role`` today, for an ``__in``."""
    rows = RoleAssignment.objects.filter(role=role, ended_at__isnull=True)
    return rows.filter(Q(ends_on__isnull=True) | Q(ends_on__gte=today())).values("user_id")


def create_account(actor: Actor, username: str, password: str) -> int:
    """A staff account without a role. Its owner replaces the password at the first
    sign-in."""
    return create_account_with(actor, username, make_password(password))


def create_account_with(actor: Actor, username: str, secret: str) -> int:
    """``create_account`` with the password as it is stored: a run that gives one first
    password to many accounts hashes it once, before it takes a lock."""

    def work() -> int:
        if User.objects.filter(username__iexact=username).exists():
            raise _refused(
                "USERNAME_TAKEN",
                "Another account already has this username.",
                "اسم المستخدم مستعمل في حساب آخر.",
            )
        user = User.objects.create(username=username, password=secret)
        UserScope.objects.create(user_id=user.pk, staff_account=True, password_change_required=True)
        audit(actor, "user.create", {"username": username})
        return user.pk

    return alone(work)


def set_first_password(
    actor: Actor, user_id: int, password: str, *, confirmed: bool = False
) -> None:
    """A new password for somebody else, who replaces it at the next sign-in."""
    secret = make_password(password)

    def work() -> None:
        user, scope = _hold(user_id)
        _no_student(user, scope)
        _not_oneself(actor, user_id)
        if _superuser_part(held_by(user)):
            _needs_password(actor, confirmed)
        user.password = secret
        user.save(update_fields=["password"])
        scope.password_change_required = True
        scope.save(update_fields=["password_change_required"])
        audit(actor, "user.set_password", {"username": user.username})

    alone(work)


def set_active(actor: Actor, user_id: int, active: bool, *, confirmed: bool = False) -> None:
    """Switch an account on or off."""

    def work() -> None:
        user, scope = _hold(user_id)
        superusers = permanent_superusers()
        _not_oneself(actor, user_id)
        if _superuser_part(held_by(user)):
            _needs_password(actor, confirmed)
        user.is_active = active
        user.save(update_fields=["is_active"])
        scope.access_version += 1
        scope.save(update_fields=["access_version"])
        _one_superuser_stays(superusers)
        audit(actor, "user.set_active", {"username": user.username, "is_active": active})

    alone(work)


def delete_account(actor: Actor, user_id: int, *, confirmed: bool = False) -> None:
    def work() -> None:
        user, _scope = _hold(user_id)
        superusers = permanent_superusers()
        _not_oneself(actor, user_id)
        roles = held_by(user, every=True)
        if _superuser_part(roles):
            _needs_password(actor, confirmed)
        details = {"username": user.username, "roles": [spec.words() for spec in roles]}
        advisor = AcademicAdvisor.objects.filter(person__user=user).first()
        user.delete()
        if advisor is not None:
            people_names.next_account(advisor.advisor_id)
        _one_superuser_stays(superusers)
        audit(actor, "user.delete", details)

    alone(work, names=True)


def restore_superuser(user_id: int, *, actor: Actor = SERVER) -> RoleChange:
    """The way back in, from the server: this account is a superuser again."""

    def work() -> RoleChange:
        user, scope = _hold(user_id)
        _no_student(user, scope)
        kept = [spec for spec in specs_of(user_id) if spec.role != Role.SUPERUSER]
        kept = [spec for spec in kept if spec.ends_on is None or spec.ends_on >= today()]
        user.is_active = True
        user.save(update_fields=["is_active"])
        superuser = RoleSpec(Role.SUPERUSER)
        change = _apply(user, scope, [*kept, superuser], actor, linked=_link(scope))
        audit(
            actor,
            "access.superuser_restored",
            {"username": user.username, "before": list(change.before)},
        )
        return change

    return alone(work)


def move_programme(actor: Actor, programme_code: str, department_code: str) -> list[str]:
    """Move a programme to another department; the usernames whose access changes.

    Access follows the programme, its past timetables too. The structure row is
    locked by every save, so none is decided on the old department. Its students have
    the new department's teachers from then on, but not in a finished timetable.
    """
    from core.services.timetable_kept_teachers import keep_due

    def work() -> list[str]:
        structure = AccessLock.objects.select_for_update(nowait=True).get(pk=AccessLock.STRUCTURE)
        programme = (
            Programme.objects.select_related("department").filter(code=programme_code).first()
        )
        department = Department.objects.filter(code=department_code, is_active=True).first()
        if programme is None or department is None:
            raise _refused(
                "AREA_UNKNOWN",
                "Unknown programme or department.",
                "برنامج أو قسم غير معروف.",
                status=400,
            )
        if programme.department_id == department.pk:
            return []
        affected = whose_access_moves(programme.department, department)
        before = programme.department.code
        programme.department = department
        programme.save(update_fields=["department"])
        structure.version += 1
        structure.save(update_fields=["version"])
        audit(
            actor,
            "access.programme_moved",
            {
                "programme": programme.code,
                "from": before,
                "to": department.code,
                "accounts": affected,
            },
        )
        return affected

    keep_due()  # It takes locks of its own, so before ours.
    return alone(work)


def whose_access_moves(*departments: Department) -> list[str]:
    """The accounts with a current role on one of these departments."""
    rows = RoleArea.objects.filter(
        department__in=departments, assignment__ended_at__isnull=True
    ).filter(Q(assignment__ends_on__isnull=True) | Q(assignment__ends_on__gte=today()))
    names = rows.values_list("assignment__user__username", flat=True)
    return sorted(set(names))


# ── The way back to the old single role ──────────────────────────


def old_group_for(user: User, specs: Iterable[RoleSpec]) -> str | None:
    """The old role this account may hold if the old rules decide again, or None.

    Only one that allows nothing beyond the person's present roles. The old General
    advisor and the old Exam committee worked in every department, so a department
    role never becomes one of them; the superuser decides then.
    """
    from core.services.rbac import ROLE_ADVISOR, ROLE_EXAM_COMMITTEE, ROLE_SUPER_ADMIN

    lasting = {spec.role: spec for spec in specs if spec.ends_on is None}
    if user.is_superuser or Role.SUPERUSER in lasting:
        return ROLE_SUPER_ADMIN
    exams = lasting.get(Role.EXAM_COMMITTEE)
    if exams and AreaSpec("college", "", "B") in exams.areas:
        return ROLE_EXAM_COMMITTEE
    return ROLE_ADVISOR if Role.ADVISOR in lasting else None


def mirror_old_group(user: User, *, using_roles_now: bool | None = None) -> str | None:
    """Keep the old group, and the door to Django's own admin pages, no wider than the
    present roles, while the roles decide."""
    from core.services.access.resolver import enabled
    from core.services.rbac import ROLE_SUPER_ADMIN, ensure_role_groups

    if not (enabled() if using_roles_now is None else using_roles_now):
        return None  # the old rules decide: their groups are theirs
    wanted = old_group_for(user, specs_of(user.pk))
    held = set(user.groups.values_list("name", flat=True))
    if held != ({wanted} if wanted else set()):
        ensure_role_groups()
        user.groups.set(Group.objects.filter(name=wanted) if wanted else [])
    if user.is_staff and wanted != ROLE_SUPER_ADMIN:
        user.is_staff = False
        user.save(update_fields=["is_staff"])
    return wanted


__all__ = [
    "SERVER",
    "Actor",
    "AreaSpec",
    "Review",
    "RoleChange",
    "RoleChangeRefused",
    "RoleSpec",
    "alone",
    "audit",
    "create_account",
    "delete_account",
    "held_by",
    "holding",
    "is_student",
    "link_advisor",
    "mirror_old_group",
    "move_programme",
    "old_group_for",
    "permanent_superusers",
    "renumber_advisor",
    "restore_superuser",
    "review",
    "set_active",
    "set_first_password",
    "set_roles",
    "specs_of",
    "whose_access_moves",
]
