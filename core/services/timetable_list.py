"""The saved timetables, as the timetable workspace lists them while none is open.

By term, the newest first; in a term the one changed last comes first. A tab (drafts or
published), a term and words narrow the list. The words are looked for in the name, the
programmes and the person who made it. Who may see which is the caller's rule.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from itertools import groupby
from typing import Any
from urllib.parse import urlencode

from django.contrib.auth import get_user_model
from django.db.models import Count, Max, Q
from django.db.models.functions import Trim, Upper

from core.models import (
    ScenarioSectionBudget,
    ScenarioStudentMap,
    SectionPlacement,
    TimetableScenario,
)
from core.services.section_limits import known_programmes
from core.services.timetable_online import OnlineCourseLookup, normalise_course_code

Row = dict[str, Any]
#: The tabs after "All".
STATES = ("draft", "published")
_FIELDS = (
    "id",
    "academic_year",
    "term",
    "name",
    "status",
    "gender",
    "programs",
    "created_by",
    "updated_at",
)


def _figures() -> dict[int, Row]:
    """What each timetable holds: ``students``, sections ``placed`` and ``required`` (with a
    plan of them), meetings with ``no_room``, and when a class last ``changed``."""
    held: dict[int, Row] = defaultdict(dict)
    used: dict[tuple[int, str], int] = {}
    classes = SectionPlacement.objects.order_by()
    for row in classes.values(
        "board__scenario", "term_section__course_key", "term_section__course_code"
    ).annotate(sections=Count("term_section__section", distinct=True), changed=Max("updated_at")):
        one = held[row["board__scenario"]]
        key = row["term_section__course_key"] or row["term_section__course_code"]
        used[row["board__scenario"], key] = row["sections"]
        one["placed"] = one.get("placed", 0) + row["sections"]
        one["changed"] = max(one.get("changed") or row["changed"], row["changed"])
    for budget in ScenarioSectionBudget.objects.values(
        "scenario", "course_key", "course_code", "planned_sections"
    ):
        one = held[budget["scenario"]]
        placed = used.get((budget["scenario"], budget["course_key"] or budget["course_code"]), 0)
        if "required" not in one:
            one["required"] = one.get("placed", 0)
        one["required"] += max(0, budget["planned_sections"] - placed)
    online = OnlineCourseLookup()
    for roomless in (
        classes.annotate(at=Upper(Trim("room")))
        .filter(Q(room__isnull=True) | Q(at__in=("", "UNASSIGNED")))
        .values("board__scenario", "board__program", "term_section__course_code")
        .annotate(meetings=Count("id"))
    ):
        codes = online.codes_for_programmes(str(roomless["board__program"] or "").split(","))
        if normalise_course_code(roomless["term_section__course_code"]) not in codes:
            one = held[roomless["board__scenario"]]
            one["no_room"] = one.get("no_room", 0) + roomless["meetings"]
    for linked in ScenarioStudentMap.objects.order_by().values("scenario").annotate(n=Count("id")):
        held[linked["scenario"]]["students"] = linked["n"]
    return held


def every_timetable() -> list[Row]:
    """Each timetable with its figures and when it was last saved: a move changes the class,
    not the row of the timetable."""
    figures = _figures()
    rows = []
    for one in TimetableScenario.objects.values(*_FIELDS):
        mine = figures.get(one["id"], {})
        saved = one.pop("updated_at")
        rows.append(
            {
                **one,
                **mine,
                "programs": [str(code) for code in one["programs"] or []],
                "saved": max(saved, mine.get("changed") or saved),
            }
        )
    return rows


def _number(value: object) -> int:
    text = str(value or "").strip()
    return int(text) if text.isascii() and text.isdigit() else 0


def _term(row: Row) -> tuple[int, int]:
    return _number(row["academic_year"]), _number(row["term"])


def _holds(row: Row, words: str) -> bool:
    text = " ".join([row["name"], *row.get("programs", ()), row.get("made_by", "")]).casefold()
    return all(word in text for word in words.casefold().split())


def page(rows: Iterable[Row], asked: Mapping[str, str]) -> Row:
    """What the list shows of ``rows`` for the address ``asked``."""
    rows = [dict(row) for row in rows]
    names = {
        user.get_username(): user.get_full_name().strip()
        for user in get_user_model().objects.filter(
            username__in={row["created_by"] for row in rows if row.get("created_by")}
        )
    }
    every = {code.upper() for code in known_programmes()} if rows else set()
    for row in rows:
        maker = row.get("created_by") or ""
        row["made_by"] = names.get(maker) or maker
        row["every_programme"] = len(every) > 1 and every <= {
            code.upper() for code in row.get("programs", ())
        }
    terms = sorted({_term(row) for row in rows}, reverse=True)
    state = asked.get("state") if asked.get("state") in STATES else ""
    words = " ".join((asked.get("q") or "").split())[:100]
    chosen = next((one for one in terms if f"{one[0]}-{one[1]}" == asked.get("term")), None)
    term = f"{chosen[0]}-{chosen[1]}" if chosen else ""
    found = [row for row in rows if chosen in (None, _term(row)) and _holds(row, words)]

    def address(**changes: str) -> str:
        parts = {"state": state, "term": term, "q": words, **changes}
        return urlencode({name: value for name, value in parts.items() if value})

    shown = [row for row in found if state in ("", row["status"])]
    shown.sort(
        key=lambda row: (_term(row), row.get("saved") is not None, row.get("saved"), row["id"]),
        reverse=True,
    )
    return {
        "tabs": [
            {
                "key": key or "all",
                "count": sum(key in ("", row["status"]) for row in found),
                "query": address(state=key),
                "current": key == state,
            }
            for key in ("", *STATES)
        ],
        "terms": [
            {"value": f"{year}-{number}", "year": year, "term": number} for year, number in terms
        ],
        "groups": [
            {"year": year, "term": number, "rows": list(held)}
            for (year, number), held in groupby(shown, key=_term)
        ],
        "state": state,
        "term": {"value": term, "year": chosen[0], "term": chosen[1]} if chosen else None,
        "q": words,
        "any": bool(rows),
    }


__all__ = ["STATES", "every_timetable", "page"]
