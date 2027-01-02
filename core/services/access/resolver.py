"""What one account may do, and where: read once per request, never changed after.

Two rules carry the whole design:

* Abilities add up, areas do not mix. A question is always "is there ONE role with
  this ability that covers this thing?", so "timetables of CS" plus "students of AI"
  never becomes "timetables of AI".
* Programme and side are one pair. "CS men" plus "IS women" does not hold CS women.

An unknown programme is covered by a whole-college role only, an unknown side by a
role for both sides only.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass
from datetime import date
from functools import reduce
from operator import or_
from typing import Any

from django.conf import settings
from django.db.models import Func, Q, QuerySet
from django.db.models.functions import Trim, Upper
from django.db.models.lookups import Exact, In
from django.utils import timezone

from core.models import RoleArea, RoleAssignment, UserScope
from core.services.access import catalogue

Pair = tuple[str, str]
Spelling = Callable[[str], Func]
MEN, WOMEN = "M", "F"
SIDES = frozenset({MEN, WOMEN})
ANY_PROGRAMME = "*"


def enabled() -> bool:
    """Whether the roles decide. Off: the older single role does, as before."""
    return bool(getattr(settings, "ACCESS_ROLES_ENABLED", False))


def today() -> date:
    """The day end dates are read against: Asia/Riyadh, the site's time zone."""
    return timezone.localdate()


def pairs_of(programmes: Iterable[object], side: object = "") -> frozenset[Pair]:
    """The pairs of ``programmes`` on one side, or on both when the side is unknown."""
    wanted = str(side or "").strip().upper()
    sides = {wanted} if wanted in SIDES else SIDES
    return frozenset((str(code or "").strip().upper(), one) for code in programmes for one in sides)


@dataclass(frozen=True)
class Grant:
    """One role a person holds today, with the places it works."""

    role: str
    abilities: frozenset[str]
    everything: bool = False
    #: The sides held for the whole college.
    college_sides: frozenset[str] = frozenset()
    pairs: frozenset[Pair] = frozenset()
    #: The advisor id whose students it covers, for a role without an area.
    advisor_id: str = ""

    def covers(self, wanted: frozenset[Pair]) -> bool:
        if self.everything:
            return True
        return bool(wanted) and all(
            side in self.college_sides or (code, side) in self.pairs for code, side in wanted
        )

    def touches(self, wanted: frozenset[Pair]) -> bool:
        if self.everything:
            return True
        if any(code == ANY_PROGRAMME for code, _ in wanted):
            sides = {side for code, side in wanted if code == ANY_PROGRAMME}
            if self.college_sides & sides or any(side in sides for _, side in self.pairs):
                return True
        return any(
            side in self.college_sides or (code, side) in self.pairs for code, side in wanted
        )

    @property
    def has_area(self) -> bool:
        return self.everything or bool(self.college_sides or self.pairs)

    def students(self, spelt: Spelling = Trim) -> Q | None:
        """The students it covers, as a filter on ``Student``; None is nobody."""
        if self.everything or self.college_sides == SIDES:
            return Q()
        programme, section = Upper(spelt("program")), Upper(spelt("section"))
        parts: list[Q] = []
        if self.advisor_id:
            parts.append(Q(Exact(spelt("advisor_id"), self.advisor_id)))
        if self.college_sides:
            parts.append(Q(In(section, sorted(self.college_sides))))
        by_code: dict[str, set[str]] = {}
        for code, side in self.pairs:
            by_code.setdefault(code, set()).add(side)
        both = sorted(code for code, sides in by_code.items() if sides == SIDES)
        if both:
            parts.append(Q(In(programme, both)))
        for side in sorted(SIDES):
            one = sorted(code for code, sides in by_code.items() if sides == {side})
            if one:
                parts.append(Q(In(programme, one)) & Q(Exact(section, side)))
        return reduce(or_, parts) if parts else None


@dataclass(frozen=True)
class Access:
    """The answer to every "may this person ...?" of one request."""

    user_id: int | None = None
    #: "staff", "student" or "" for an account that may do nothing.
    kind: str = ""
    grants: tuple[Grant, ...] = ()
    #: The advisor id, only while the person holds the Advisor role.
    advisor_id: str = ""
    student_id: int | None = None
    version: int = 0

    @property
    def is_superuser(self) -> bool:
        return any(grant.everything for grant in self.grants)

    @property
    def roles(self) -> tuple[str, ...]:
        return tuple(grant.role for grant in self.grants)

    def with_ability(self, ability: str) -> tuple[Grant, ...]:
        return tuple(grant for grant in self.grants if ability in grant.abilities)

    def has(self, ability: str) -> bool:
        return bool(self.with_ability(ability))

    def has_area(self, ability: str) -> bool:
        """Has it for programmes, not only for the person's own students."""
        return any(grant.has_area for grant in self.with_ability(ability))

    def covers(self, ability: str, wanted: Iterable[Pair]) -> bool:
        pairs = frozenset(wanted)
        return any(grant.covers(pairs) for grant in self.with_ability(ability))

    def covers_one(self, ability: str, areas: Iterable[Iterable[Pair]]) -> bool:
        """One of these areas whole."""
        return any(self.covers(ability, area) for area in areas)

    def covers_each(self, ability: str, wanted: Iterable[Pair]) -> bool:
        """Every pair by some role: enough to read a sum over them, never to change one
        thing that spans them (``covers``)."""
        pairs = frozenset(wanted)
        return bool(pairs) and all(self.covers(ability, {pair}) for pair in pairs)

    def touches(self, ability: str, wanted: Iterable[Pair]) -> bool:
        pairs = frozenset(wanted)
        return any(grant.touches(pairs) for grant in self.with_ability(ability))

    def programmes(self, ability: str, *, both_sides: bool = False) -> frozenset[str] | None:
        """The programmes it covers for this ability; None is every programme.

        ``both_sides``: only those one role covers for men and women.
        """
        found: set[str] = set()
        for grant in self.with_ability(ability):
            if grant.everything or grant.college_sides == SIDES:
                return None
            if grant.college_sides and not both_sides:
                return None
            codes = {code for code, _ in grant.pairs}
            if both_sides:
                codes = {
                    code
                    for code in codes
                    if all((code, s) in grant.pairs or s in grant.college_sides for s in SIDES)
                }
            found |= codes
        return frozenset(found)

    def sides(self, ability: str, programme: str) -> frozenset[str]:
        code = str(programme or "").strip().upper()
        return frozenset(side for side in SIDES if self.touches(ability, {(code, side)}))

    def part_of(self, ability: str, wanted: Iterable[Pair]) -> frozenset[Pair]:
        """The pairs of ``wanted`` this person holds; of the whole college, their own."""
        pairs = frozenset(wanted)
        whole = {side for code, side in pairs if code == ANY_PROGRAMME}
        held = {pair for pair in pairs if self.covers(ability, {pair})}
        for code, side in self.area(ability):
            if side in whole and (ANY_PROGRAMME, side) not in held:
                held.add((code, side))
        return frozenset(held)

    def area(self, ability: str) -> frozenset[Pair]:
        """The pairs held for this ability, for telling the person where they work."""
        found: set[Pair] = set()
        for grant in self.with_ability(ability):
            sides = SIDES if grant.everything else grant.college_sides
            found |= {(ANY_PROGRAMME, side) for side in sides} | grant.pairs
        return frozenset(found)

    def students(self, ability: str, *, in_area: bool = False, spelt: Spelling = Trim) -> Q:
        """The students this ability covers, as a filter on ``Student``. ``in_area``:
        only through programmes, not as somebody's advisor. ``spelt``: how a column is
        read, where a list must agree with ``covers_student`` to the letter."""
        found: Q | None = None
        for grant in self.with_ability(ability):
            if in_area and not grant.has_area:
                continue
            part = grant.students(spelt)
            if part is None:
                continue
            if part == Q():
                return Q()
            found = part if found is None else found | part
        return Q(pk__in=[]) if found is None else found

    def covers_student(self, ability: str, student: Any, *, in_area: bool = False) -> bool:
        """``student``: a mapping with program, section and advisor_id."""
        pairs = pairs_of([student.get("program")], student.get("section"))
        return any(grant.covers(pairs) for grant in self.with_ability(ability)) or (
            not in_area and self.advises(ability, student)
        )

    def advises(self, ability: str, student: Any) -> bool:
        """Whether the student is one of the person's own."""
        advisor = str(student.get("advisor_id") or "").strip()
        return any(
            bool(grant.advisor_id) and grant.advisor_id == advisor
            for grant in self.with_ability(ability)
        )


NOBODY = Access()


#: One role with one of its areas, departments spelt out, as ``_grants_of`` reads it.
_ROLE = (
    "role",
    "ends_on",
    "ended_at",
    "areas__kind",
    "areas__side",
    "areas__programme__code",
    "areas__department__programmes__code",
)
#: The account and its roles with their areas: one query.
_ACCOUNT = (
    "advisor_id",
    "access_version",
    "student_id",
    "staff_account",
    *(f"user__role_assignments__{field}" for field in _ROLE),
)


def _grants_of(rows: Iterable[tuple], advisor_id: str, day: date) -> tuple[Grant, ...]:
    held: dict[str, dict[str, set]] = {}
    for role, ends_on, ended_at, kind, side, programme, of_department in rows:
        if role not in catalogue.BUNDLES or ended_at is not None:
            continue
        if ends_on is not None and ends_on < day:
            continue
        places = held.setdefault(role, {"sides": set(), "pairs": set()})
        if kind is None:
            continue
        sides = SIDES if side == RoleArea.Side.BOTH else {side} & SIDES
        if kind == RoleArea.Kind.COLLEGE:
            places["sides"] |= sides
        else:
            code = programme if kind == RoleArea.Kind.PROGRAMME else of_department
            if code:
                places["pairs"] |= {(code.strip().upper(), one) for one in sides}
    grants = []
    for role in catalogue.BUNDLES:
        if role not in held:
            continue
        places = held[role]
        own = role in catalogue.OWN_STUDENTS_ROLES
        grants.append(
            Grant(
                role=str(role),
                abilities=catalogue.BUNDLES[role],
                everything=role in catalogue.COLLEGE_ROLES,
                college_sides=frozenset() if own else frozenset(places["sides"]),
                pairs=frozenset() if own else frozenset(places["pairs"]),
                advisor_id=advisor_id if own else "",
            )
        )
    return tuple(grants)


def resolve(user: Any) -> Access:
    """What ``user`` may do now, read from the database."""
    if not getattr(user, "is_authenticated", False) or not getattr(user, "is_active", False):
        return NOBODY
    rows = list(UserScope.objects.filter(user_id=user.pk).values_list(*_ACCOUNT))
    advisor, version, student_id, staff = rows[0][:4] if rows else ("", 0, None, False)
    if user.is_superuser:
        # The emergency account: Django lets it do everything, so nothing here
        # may claim otherwise.
        emergency = Grant(str(catalogue.Role.SUPERUSER), catalogue.ABILITIES, everything=True)
        return Access(user.pk, "staff", (emergency,), "", None, version)
    if student_id is not None:
        return Access(user.pk, "student", (), "", int(student_id), version)
    if not staff:
        return NOBODY
    grants = _grants_of([row[4:] for row in rows], str(advisor or "").strip(), today())
    own = next((grant.advisor_id for grant in grants if grant.advisor_id), "")
    return Access(user.pk, "staff" if grants else "", grants, own, None, version)


def access_with(rows: Iterable[tuple], advisor_id: str = "") -> Access:
    """The access somebody would have. ``rows``: role, end date, ``None``, then the
    kind, side, programme and department programme of one area, as ``_ACCOUNT`` reads
    them."""
    link = advisor_id.strip()
    grants = _grants_of(rows, link, today())
    own = next((grant.advisor_id for grant in grants if grant.advisor_id), "")
    return Access(None, "staff" if grants else "", grants, own)


def advisor_accounts() -> QuerySet[UserScope]:
    """The accounts that hold the Advisor role now, with or without an advisor id."""
    held = RoleAssignment.objects.filter(
        Q(ends_on__isnull=True) | Q(ends_on__gte=today()),
        role__in=catalogue.OWN_STUDENTS_ROLES,
        ended_at__isnull=True,
    )
    return UserScope.objects.filter(
        user__is_active=True,
        user__is_superuser=False,
        staff_account=True,
        user_id__in=held.values("user_id"),
    )


def in_charge(ability: str, student: Any) -> bool:
    """Whether anybody has ``ability`` for this student through a department or programme they
    are in charge of. Not their advisor, and not a superuser, who has everything. ``student``: a
    mapping with program and section. One query."""
    roles = [role for role in catalogue.AREA_ROLES if ability in catalogue.BUNDLES[role]]
    held = RoleAssignment.objects.filter(
        role__in=roles,
        user__is_active=True,
        user__is_superuser=False,
        user__userscope__staff_account=True,
    )
    people: dict[int, list[tuple]] = {}
    for user_id, *row in held.values_list("user_id", *_ROLE):
        people.setdefault(user_id, []).append(tuple(row))
    return any(
        access_with(rows).covers_student(ability, student, in_area=True) for rows in people.values()
    )


def access_of(user: Any) -> Access:
    """``resolve``, once per user object: a request loads its user anew."""
    if not getattr(user, "is_authenticated", False):
        return NOBODY
    held = getattr(user, "_access", None)
    if held is None:
        held = resolve(user)
        user._access = held
    return held


def is_named_superuser(user: Any, names: Collection[str]) -> bool:
    """Whether a setting names this account, and it is an active superuser besides.

    For a page that only some superusers may use. Nothing is asked while the setting is empty, and
    there is no query for anybody it does not name.
    """
    if not names or not user.is_active or user.get_username() not in names:
        return False
    return access_of(user).is_superuser if enabled() else bool(user.is_superuser)
