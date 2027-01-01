"""The map of a student's plan (student_plan_map.html): every course of the plan in the column of
its term, its state, and which course leads to which.

It is the report the list of the courses has (`student_unlock`), its electives named
(`mapped_electives.name_electives`). static/js/prereq-graph.js draws it.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from typing import Any

from core.services.readable_names import course_name

#: The states of a course, in the order they are told.
STATES = ("passed", "studying", "open", "locked")


def states(report: Mapping[str, Any]) -> dict[str, str]:
    """The state of every row of the plan.

    The report calls an elective open, for the plan asks nothing of it. Here it is as the list of
    the courses tells it: by the courses the department named for it.
    """
    found = dict((report.get("graph") or {}).get("statusOf") or {})
    for slot in report.get("elective_slots") or ():
        named = slot.get("electives") or ()
        if any(course["status"] == "studying" for course in named):
            found[slot["code"]] = "studying"
        elif named and not any(course["can_register"] for course in named):
            found[slot["code"]] = "locked"
    return found


#: So many names of an elective's courses have room on its card.
_NAMED = 2


def _names(report: Mapping[str, Any]) -> dict[str, str]:
    """The names as the cards have them. An elective has those of the courses it can be."""
    names = {code: course_name(name) for code, name in report["graph"]["nameOf"].items()}
    for slot in report.get("elective_slots") or ():
        named = [course_name(one["course_name"]) for one in slot.get("electives") or ()]
        if len(named) > _NAMED:
            named = [*named[: _NAMED - 1], "\u2026"]
        if any(named):
            names[slot["code"]] = " / ".join(name for name in named if name)
    return names


def map_of(report: Mapping[str, Any]) -> dict[str, Any] | None:
    """What the map draws, and how many courses are in each state; None for a plan without a
    requirement."""
    graph = report.get("graph") or {}
    if not graph.get("items"):
        return None
    state_of = states(report)
    hours = {
        row["code"]: row["credits"]
        for group in ("open_courses", "locked_courses", "elective_slots", "in_progress", "done")
        for row in report.get(group) or ()
        if row.get("credits")
    }
    counted = Counter(state_of.values())
    return {
        "counts": {state: counted[state] for state in STATES},
        "drawn": {
            "items": graph["items"],
            "termOf": graph["termOf"],
            "nameOf": _names(report),
            "labelOf": graph.get("labelOf") or {},
            "statusOf": state_of,
            "hoursOf": hours,
            "gateOf": report.get("hours_required") or {},
            "extraNodes": graph["extraNodes"],
        },
    }
