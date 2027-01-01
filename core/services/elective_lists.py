"""What the window that maps electives shows (``static/js/timetable-electives.js``): the
elective slots of one plan, the courses that fit each, and the lists of both sides."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from core.services.elective_validation import (
    ElectiveSelection,
    asked_before,
    list_version,
    option_problems,
    pairs_in,
)
from core.services.student_helpers import normalize_code
from core.services.term_electives import SIDES


def lists_to_edit(program: Any, year: Any, term: Any) -> dict[str, Any]:
    """The lists are pairs of a slot and a course. ``own`` are those of this very plan, which a
    save replaces; ``base`` those it has from the plan it is a later version of (AI2 from AI),
    which are changed there. A pair that fits no more is among them too, so that the window can
    say so.
    """
    plan = ElectiveSelection(program, year, term, side=SIDES[0])
    base = "".join(plan.variants[1:])
    courses = {
        code: option
        for code in sorted({code for owner, code in plan.catalogue if owner in plan.variants})
        if (option := plan.catalogue_option(code)[0]) is not None
    }
    slots = [
        {
            "code": code,
            "name": slot["course_name"],
            "level": slot["programme_term"],
            "credit_hours": slot["credit_hours"],
            "fits": [
                course
                for course, option in courses.items()
                if not option_problems(plan.program, slot["credit_hours"], [option])
            ],
        }
        for code in plan.requirements
        if (slot := plan.requirement(code)[0]) is not None
    ]
    lists: dict[str, dict[str, Any]] = {}
    for side in SIDES:
        of_side = plan.for_side(side)
        own, inherited = (pairs_in(of_side.rows_under(owner)) for owner in (plan.program, base))
        lists[side] = {"version": list_version(own)}
        for name, pairs in (("own", own), ("base", inherited)):
            lists[side][name] = [[slot, _code(plan.by_id[entry])] for slot, entry in pairs]
            for _slot, entry in pairs:
                courses.setdefault(_code(plan.by_id[entry]), plan.by_id[entry])
    return {
        "academic_year": plan.year,
        "term": plan.term,
        "programme": plan.program,
        "base": base,
        "slots": sorted(slots, key=lambda slot: (slot["level"] or 0, slot["code"])),
        "courses": {
            code: {"name": option["course_name"], "asks": asked_before(option["prerequisites_csv"])}
            for code, option in courses.items()
        },
        "lists": lists,
    }


def _code(option: Mapping[str, Any]) -> str:
    return normalize_code(option["course_code"])
