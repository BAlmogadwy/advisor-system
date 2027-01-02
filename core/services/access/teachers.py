"""Who sees and who names the teachers of a department's courses (ADR-042).

A course has one list of teachers for the students of every programme. So to name them takes one
role over all programmes of the department, and not over one of them. Whoever has a role for a
part of the department sees them.
"""

from __future__ import annotations

from collections.abc import Collection

from django.http import HttpRequest

from core.services.access.catalogue import TEACHERS_ASSIGN, TEACHERS_VIEW
from core.services.access.resolver import access_of, enabled, pairs_of
from core.services.policy import allowed_programs_for_request


def sees_teachers(request: HttpRequest, programmes: Collection[str], side: str) -> bool:
    """``programmes``: all those of the department."""
    if enabled():
        return access_of(request.user).touches(TEACHERS_VIEW, pairs_of(programmes, side))
    allowed = allowed_programs_for_request(request)
    return allowed is None or not allowed.isdisjoint(programmes)


def names_teachers(request: HttpRequest, programmes: Collection[str], side: str) -> bool:
    """``programmes``: all those of the department."""
    if enabled():
        return access_of(request.user).covers(TEACHERS_ASSIGN, pairs_of(programmes, side))
    allowed = allowed_programs_for_request(request)
    return allowed is None or (bool(programmes) and allowed.issuperset(programmes))
