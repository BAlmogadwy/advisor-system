"""The courses a department offers for the electives of its plans: each term, and each side.

Men and women mostly have different ones, so each side has a list of its own (ADR-035). Only
this module touches the table. Whoever asks names the side, so a reader that forgets it fails
at once and never gets the two lists as one.

A side is "M", "F", or "" for a student whose side is not on file: nothing is offered to them,
as they are in no plan. Nothing else is a side, None least of all.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable

from django.db.models import Count, Max, QuerySet

from core.models import TermElective

SIDES = ("M", "F")


def sides_of(named: str | Collection[str] | None) -> tuple[str, ...]:
    """The sides a timetable, an exam timetable or a report is about: both, when it names none."""
    asked = [named] if isinstance(named, str) else named or ()
    found = {one.strip().upper() for one in asked}
    return tuple(side for side in SIDES if side in found) or SIDES


def offered(year: object, term: object, side: str) -> QuerySet[TermElective]:
    """What one side is offered in one term, for every programme."""
    try:
        number = int(str(term))
    except ValueError:
        return TermElective.objects.none()
    return offered_in_any_term(side).filter(academic_year=str(year), term=number)


def offered_in_any_term(side: str) -> QuerySet[TermElective]:
    """What one side was offered in any term on file."""
    if side not in (*SIDES, ""):
        raise ValueError(f"Name the side whose electives are wanted, M or F, not {side!r}")
    return TermElective.objects.filter(side=side)


def has_a_list(year: object, term: object, side: str, programmes: Collection[str]) -> bool:
    """Whether anything is mapped for that side in that term."""
    return offered(year, term, side).filter(programme__in=programmes).exists()


def numbers(year: object, term: object) -> dict[str, int]:
    """How many courses each side has in a term."""
    return {side: offered(year, term, side).count() for side in SIDES}


def stamp(year: object, term: object) -> tuple[int, int]:
    """Changes with every change of a term's lists. What is kept in a process's own memory goes
    by it, because the change was made in another one."""
    both = TermElective.objects.filter(academic_year=str(year), term=int(str(term)))
    found = both.aggregate(rows=Count("pk"), last=Max("pk"))
    return found["rows"], found["last"] or 0


def replace_rows(old: Iterable[int], new: Iterable[TermElective]) -> None:
    """Take rows away and put others in their place, in the caller's transaction."""
    TermElective.objects.filter(pk__in=list(old)).delete()
    TermElective.objects.bulk_create(new)
