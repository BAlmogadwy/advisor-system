"""For a page that checks the area itself: lists, students, teachers.

Each check that passes is kept, and asked again before the first write of every
transaction (``write_guard``). A page marked ``in_view`` that saves without having
called one of these is refused.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from typing import Any

from django.http import HttpRequest, HttpResponse

from core.models import Student
from core.services.access import refusals
from core.services.access.catalogue import TIMETABLE_STUDENTS
from core.services.access.gate import refuse, state_of
from core.services.access.resolver import Access, Pair, access_of, pairs_of
from core.services.access.targets import Place
from core.services.access.write_guard import AccessRevoked, Check


def access(request: HttpRequest) -> Access:
    return access_of(request.user)


def ability_of(request: HttpRequest, default: str) -> str:
    """The ability this address was opened with."""
    state = state_of(request)
    return state.need.ability if state and state.need and state.need.ability else default


def keep(request: HttpRequest, check: Check) -> None:
    """A check that passed: ask it again when the change is saved."""
    state = state_of(request)
    if state is not None:
        state.guard.checks.append(check)


def keep_same(request: HttpRequest) -> None:
    """The page's own query decides, with the roles it was opened with: save only while
    those are still exactly the person's roles, areas and dates."""
    before = access(request).grants
    keep(request, lambda now: now.grants == before)


def check_place(
    request: HttpRequest, ability: str, find: Callable[[], Place]
) -> HttpResponse | None:
    """Refuse unless one role covers the whole place; None when it may go on."""
    place = find()
    mine = access(request)
    if mine.covers(ability, place.pairs):
        last = [place]

        def still(now: Access) -> bool:
            present = find()
            if present.exists:
                last[0] = present
            return now.covers(ability, last[0].pairs)

        keep(request, still)
        return None
    text = refusals.why_not(mine, ability, place, arabic=refusals.is_arabic(request))
    return refuse(request, text, code="OUTSIDE_AREA", place=place)


def check_pairs(
    request: HttpRequest, ability: str, pairs: Iterable[Pair], *, thing: str = "thing"
) -> HttpResponse | None:
    fixed = Place(frozenset(pairs), thing=thing)
    return check_place(request, ability, lambda: fixed)


def check_programmes(
    request: HttpRequest, ability: str, codes: Iterable[object], *, thing: str = "programme"
) -> HttpResponse | None:
    """Refuse unless each programme is covered, for men and women: each holds its own
    values, so different roles may cover different ones."""
    for code in codes:
        denied = check_pairs(request, ability, pairs_of([code]), thing=thing)
        if denied is not None:
            return denied
    return None


def student_row(student_id: int) -> Mapping[str, Any] | None:
    return (
        Student.objects.filter(student_id=student_id)
        .values("program", "section", "advisor_id")
        .first()
    )


def covers_student(request: HttpRequest, ability: str, student_id: int) -> bool:
    """Whether this person covers the student now; kept for the save."""
    row = student_row(student_id)
    if row is None or not access(request).covers_student(ability, row):
        return False

    def still(now: Access) -> bool:
        present = student_row(student_id)
        return present is not None and now.covers_student(ability, present)

    keep(request, still)
    return True


def is_partial(request: HttpRequest) -> bool:
    state = state_of(request)
    return state is not None and state.partial


def check_made(request: HttpRequest, ability: str, find: Callable[[], Place]) -> None:
    """What a request asked for is not always what the page then made: call this in the
    transaction that made it. Outside the person's roles, all of it rolls back."""
    state = state_of(request)
    if state is not None and not access(request).covers(ability, find().pairs):
        state.guard.refused = True  # also for a page that catches every error
        raise AccessRevoked


def place_of(request: HttpRequest) -> Place | None:
    """What the gate followed this address to; None where the page looks for itself."""
    state = state_of(request)
    return state.place if state is not None else None


def sees_students(request: HttpRequest) -> bool:
    """Whether this timetable's answer may name its students. Somebody of one department
    of a timetable of several sees the timetable, and no other department's students."""
    place = place_of(request)
    if place is None or not place.parts:
        return True
    return access(request).covers(TIMETABLE_STUDENTS, place.pairs)


def partial_built(request: HttpRequest) -> None:
    """The page answers with its reduced view."""
    state = state_of(request)
    if state is not None:
        state.partial_built = True
