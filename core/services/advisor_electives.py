"""What the electives of the plan are, in an answer of the AI adviser about one student.

A tool's answer names the rows of the plan: AI1, DS2. Whoever writes the reply from it needs the
courses the department has mapped to them, or the student is told to take "AI1". Every answer that
mentions such a row therefore carries ``elective_courses``, by the rule all the pages have
(``mapped_electives``).
"""

from __future__ import annotations

from collections.abc import Collection
from typing import Any

from core.models import Student
from core.services.academic_state import AcademicStateUnavailable, build_student_academic_state
from core.services.mapped_electives import electives_of_plan, name_electives
from core.services.student_helpers import get_student_course_status_sets, normalize_code

NOTE = (
    "AI1, DS2 and the like are elective slots of the plan, not courses. `courses` are the ones "
    "the department has mapped to the slot for that academic_year and term and that this student "
    "has not passed: name them, with their codes, instead of the slot. With status `studying` it "
    "is the course the student takes for the slot. An empty list means that no course can be "
    "named for the slot: `reason` says why. Never guess one, and never use the list of one term "
    "for another term. A row named `X / Y (AI1)` says what the slot can be, not that the student "
    "takes X and Y."
)
_UNNAMED = "The department has not named a course for it in this term yet."
_USED = "Every course mapped to it is already passed or being taken."
_HELD = (
    "The student is already registered in this elective slot this term. The record does not say "
    "in which of its courses, so none is offered for it."
)


def with_elective_courses(
    result: dict[str, Any],
    student_id: int,
    year: int,
    term: int,
    *,
    strict_passed_only: bool,
) -> dict[str, Any]:
    """``result`` with ``elective_courses``: a row for every elective it mentions.

    The later terms of a forecast (``term_plan``) are asked for by their own mapping, and only
    what is mapped by now is listed; their rows get the names too, like the graduation page.
    """
    student = (
        Student.objects.filter(student_id=student_id)
        .values_list("program", "total_earned_credits", "current_registered_credits")
        .first()
    )
    if student is None:
        return result
    passed, studying, _failed = get_student_course_status_sets(student_id)
    # The registrar's sections can be ahead of the course records, as in the tools themselves. By
    # their exact codes: a course mapped to two electives is a registration in one of them.
    try:
        registered = set(
            build_student_academic_state(student_id, str(year), str(term)).registered_course_codes
        )
    except AcademicStateUnavailable:
        registered = set()
    studying = studying | registered

    def stands_for(when: tuple[int, int], *, later: bool) -> dict[str, dict[str, Any]]:
        return electives_of_plan(
            str(student[0] or ""),
            *when,
            passed=passed,
            studying=studying,
            credits=(int(student[1] or 0), int(student[2] or 0)),
            strict_passed_only=strict_passed_only,
            later=later,
        )

    now = stands_for((year, term), later=False)
    if not now:
        return result
    listed = _rows(result, now, (year, term), but="term_plan", held=studying)
    forecast = result.get("term_plan")
    for block in forecast if isinstance(forecast, list) else ():
        if not isinstance(block, dict) or not _mentioned(block, set(now)):
            continue
        when = (int(block["academic_year"]), int(block["term"]))
        mapped = {
            slot: row for slot, row in stands_for(when, later=True).items() if row["electives"]
        }
        listed += _rows(block, mapped, when)
    if not listed:
        return result
    if isinstance(forecast, list):
        result = name_electives(result, student_id, year, term, also_studying=registered)
    return {**result, "elective_courses": listed, "elective_courses_note": NOTE}


def _mentioned(value: Any, slots: set[str]) -> set[str]:
    if isinstance(value, dict):
        return {slot for one in value.values() for slot in _mentioned(one, slots)}
    if isinstance(value, list | tuple):
        return {slot for one in value for slot in _mentioned(one, slots)}
    code = normalize_code(value) if isinstance(value, str) else ""
    return {code} if code in slots else set()


def _rows(
    answer: dict[str, Any],
    electives: dict[str, dict[str, Any]],
    when: tuple[int, int],
    *,
    but: str = "",
    held: Collection[str] = (),
) -> list[dict[str, Any]]:
    looked_at = {key: value for key, value in answer.items() if key != but}
    rows = []
    for slot in sorted(_mentioned(looked_at, set(electives))):
        found = electives[slot]
        options = found["electives"]
        # Registered under the elective's own code, and in no course that is mapped to it.
        unknown = slot in held and not any(one["status"] == "studying" for one in options)
        row: dict[str, Any] = {
            "elective": slot,
            "academic_year": when[0],
            "term": when[1],
            "courses": [
                {
                    "code": option["course_code"],
                    "name": option["course_name"],
                    "credits": option["credit_hours"],
                    "status": option["status"],
                    "missing_prerequisites": option["missing_prereqs"],
                }
                for option in (() if unknown else options)
            ],
        }
        if unknown:
            row["reason"] = _HELD
        elif not options:
            row["reason"] = _USED if found.get("electives_used") else _UNNAMED
        rows.append(row)
    return rows
