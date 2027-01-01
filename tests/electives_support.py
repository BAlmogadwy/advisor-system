"""The electives of a term, as the tests put them on file."""

from __future__ import annotations

from typing import Any

from core.models import TermElective
from core.services.elective_lists import lists_to_edit
from core.services.elective_validation import replace_mappings


def map_elective(*, sides: str = "MF", **row: Any) -> None:
    """Put a course on the list of an elective slot: of men and women, unless one is named."""
    for side in sides:
        TermElective.objects.create(side=side, **row)


def version_now(programme: str, *, year: Any, term: Any, side: str = "M") -> str:
    """The version a window gets that reads the list at this moment."""
    return lists_to_edit(programme, year, term)["lists"][side]["version"]


def save_electives(
    programme: str, mappings: list[dict], *, year: Any, term: Any, side: str = "M"
) -> dict:
    """Save one side's list as the window does that has just read it."""
    seen = version_now(programme, year=year, term=term, side=side)
    return replace_mappings(year, term, programme, mappings, side=side, seen=seen)
