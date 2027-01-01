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
from core.services import real_sections
from core.services.academic_state import (
    AcademicStateUnavailable,
    build_student_academic_state,
    state_of_the_running_term,
)
from core.services.mapped_electives import electives_of_plan, name_electives
from core.services.student_helpers import get_student_course_status_sets, normalize_code
from core.services.student_plan import current_courses_will_be_done
from core.services.student_sections import cohort_of_student_section

NOTE = (
    "AI1, DS2 and the like are elective slots of the plan, not courses. `courses` are the ones "
    "the department has mapped to the slot for that academic_year and term and that this student "
    "has not passed: name them, with their codes, instead of the slot. With status `studying` it "
    "is the course the student takes for the slot. An empty list means that no course can be "
    "named for the slot: `reason` says why. Never guess one, and never use the list of one term "
    "for another term. A row named `X / Y (AI1)` says what the slot can be, not that the student "
    "takes X and Y."
)
#: Added when a row is of a term after the running one: nothing is being studied in that yet.
REGISTERED_NOTE = (
    " With status `registered` it is the course the student is registered in for the slot, in the "
    "term of that row."
)
_UNNAMED = "The department has not named a course for it in {term} yet."
_USED = "Every course mapped to it is already passed or being taken."
_HELD = (
    "The student is already registered in this elective slot {in_term}. The record does not say "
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

    ``year`` and ``term`` are those the answer is about. A part of it that is about another term,
    the week of the planned one beside that of the running one (``planned_term``), goes by its
    own. So do the later terms of a forecast (``term_plan``), of which only what is mapped by now
    is listed; their rows get the names too, like the graduation page.
    """
    student = (
        Student.objects.filter(student_id=student_id)
        .values_list("program", "total_earned_credits", "current_registered_credits", "section")
        .first()
    )
    if student is None:
        return result
    passed, studying, _failed = get_student_course_status_sets(student_id)
    asked, now = real_sections.as_term(year, term), real_sections.running()
    # The registrar's sections can be ahead of the course records, as in the tools themselves. By
    # their exact codes: a course mapped to two electives is a registration in one of them.
    studying = studying | _registered(student_id, now)

    def stands_for(when: real_sections.Term, **taken: Any) -> dict[str, dict[str, Any]]:
        return electives_of_plan(
            str(student[0] or ""),
            *when,
            side=cohort_of_student_section(student[3]),
            credits=(int(student[1] or 0), int(student[2] or 0)),
            strict_passed_only=strict_passed_only,
            **{"passed": passed, "studying": studying, **taken},
        )

    present = stands_for(now)
    if not present:
        return result

    def mentioned_by(part: dict[str, Any], when: real_sections.Term) -> list[dict[str, Any]]:
        if when == now:
            return _rows(part, present, now, held=studying)
        held = _registered(student_id, when)
        if not current_courses_will_be_done(*when, now):
            held |= studying
            return _rows(part, stands_for(when, studying=held), when, held=held)
        # What is being taken now is over by then, and is told as what it is in its own term.
        taken = {
            slot: row
            for slot, row in present.items()
            if slot in studying or any(one["status"] == "studying" for one in row["electives"])
        }
        then = stands_for(when, passed=passed | studying, studying=held)
        for slot in taken:
            then.pop(slot, None)
        return [
            *_rows(part, taken, now, held=studying),
            *_rows(part, then, when, held=held, taken_as="registered"),
        ]

    listed = mentioned_by(
        {key: value for key, value in result.items() if key not in ("term_plan", "planned_term")},
        asked,
    )
    planned = result.get("planned_term")
    if isinstance(planned, dict):
        listed += mentioned_by(
            planned, real_sections.as_term(planned["academic_year"], planned["term"])
        )
    forecast = result.get("term_plan")
    over = studying | (_registered(student_id, asked) if forecast and asked != now else set())
    for block in forecast if isinstance(forecast, list) else ():
        if not isinstance(block, dict) or not _mentioned(block, set(present)):
            continue
        when = real_sections.as_term(block["academic_year"], block["term"])
        later = stands_for(when, studying=over, later=True)
        mapped = {slot: row for slot, row in later.items() if row["electives"]}
        listed += _rows(block, mapped, when)
    if not listed:
        return result
    if isinstance(forecast, list):
        result = name_electives(result, student_id, year, term, also_studying=studying)
    registered = any(one["status"] == "registered" for row in listed for one in row["courses"])
    return {
        **result,
        "elective_courses": listed,
        "elective_courses_note": NOTE + (REGISTERED_NOTE if registered else ""),
    }


def _registered(student_id: int, when: real_sections.Term) -> set[str]:
    try:
        state = build_student_academic_state(student_id, *when)
    except AcademicStateUnavailable:
        return set()
    if real_sections.is_running(*when):
        state = state_of_the_running_term(state)
    return set(state.registered_course_codes)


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
    when: real_sections.Term,
    *,
    held: Collection[str] = (),
    taken_as: str = "studying",
) -> list[dict[str, Any]]:
    running = real_sections.is_running(*when)
    rows = []
    for slot in sorted(_mentioned(answer, set(electives))):
        found = electives[slot]
        options = found["electives"]
        # Registered under the elective's own code, and in no course that is mapped to it.
        unknown = slot in held and not any(one["status"] == "studying" for one in options)
        row: dict[str, Any] = {
            "elective": slot,
            "academic_year": int(when.year),
            "term": int(when.term),
            "courses": [
                {
                    "code": option["course_code"],
                    "name": option["course_name"],
                    "credits": option["credit_hours"],
                    "status": taken_as if option["status"] == "studying" else option["status"],
                    "missing_prerequisites": option["missing_prereqs"],
                }
                for option in (() if unknown else options)
            ],
        }
        if unknown:
            row["reason"] = _HELD.format(in_term="this term" if running else f"in {when}")
        elif found.get("electives_used"):
            row["reason"] = _USED
        elif not options:
            row["reason"] = _UNNAMED.format(term="this term" if running else when)
        rows.append(row)
    return rows
