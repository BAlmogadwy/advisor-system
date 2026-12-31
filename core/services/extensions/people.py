"""Who may see and do what: always by the roles, for every extension the same.

A request and a letter keep the programme and the side the student had when they sent it, and
whoever covers those two sees them. The older single role decides nothing here: with the roles
switched off only the superuser gets in.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from django.db.models import Q
from django.http import HttpRequest

from core.models import Department, OfficialLetter, Programme, ServiceRequest
from core.services.access.resolver import SIDES, Access, Pair, access_of, pairs_of


@dataclass(frozen=True)
class Actor:
    """The member of staff who does something. Their name survives their account."""

    user_id: int | None
    username: str
    access: Access


def actor_of(request: HttpRequest) -> Actor:
    user = request.user
    return Actor(user.pk, user.get_username(), access_of(user))


def pairs_of_department(department: Department) -> frozenset[Pair]:
    """Every programme of a department, for men and women."""
    codes = Programme.objects.filter(department=department).values_list("code", flat=True)
    return pairs_of(codes)


def in_area(access: Access, ability: str) -> Q:
    """The requests, or the letters, of a person's area. One whose side is not on file belongs
    to whoever holds both sides."""
    found = Q(pk__in=[])
    for grant in access.with_ability(ability):
        if grant.everything or grant.college_sides == SIDES:
            return Q()
        if grant.college_sides:
            found |= Q(side__in=sorted(grant.college_sides))
        held: dict[str, set[str]] = {}
        for code, side in grant.pairs:
            held.setdefault(code, set()).add(side)
        both = sorted(code for code, sides in held.items() if sides == SIDES)
        if both:
            found |= Q(programme__in=both)
        for side in sorted(SIDES):
            one = sorted(code for code, sides in held.items() if sides == {side})
            if one:
                found |= Q(programme__in=one, side=side)
    return found


def place_of(thing: ServiceRequest | OfficialLetter) -> frozenset[Pair]:
    """What a role has to cover to touch this request or letter."""
    return pairs_of([thing.programme], thing.side)


def departments(access: Access, abilities: Iterable[str]) -> list[Department]:
    """The departments where a person has one of these abilities for at least one programme."""
    wanted = tuple(abilities)
    found = []
    for department in Department.objects.filter(is_active=True).prefetch_related("programmes"):
        pairs = pairs_of(one.code for one in department.programmes.all())
        if any(access.touches(ability, pairs) for ability in wanted):
            found.append(department)
    return found


def covers_department(access: Access, ability: str, department: Department) -> bool:
    """Whether one role covers the whole department: what is set for it is set for everybody."""
    return access.covers(ability, pairs_of_department(department))


__all__ = [
    "Actor",
    "actor_of",
    "covers_department",
    "departments",
    "in_area",
    "pairs_of_department",
    "place_of",
]
