"""What an elective of the plan is this term: the courses mapped to it, for every screen.

A plan names an elective by a code of its own, AI1 or DS2. Nobody can register in that. The
department maps the courses it can be to it, term by term (``ElectiveTermMapping``), and those
are what a person is shown (the owner, 2026-12-26). ``ElectiveSelection`` decides which mappings
are valid; here they are read once for a plan and term and put beside the plan's own rows.

An empty list says that nothing is mapped for the term, or nothing valid: the screen then says
that the department has not named the course yet. Read-only.
"""

from __future__ import annotations

from collections.abc import Collection
from copy import deepcopy
from typing import Any

from core.models import ProgrammeRequirement, Student
from core.services.elective_validation import ElectiveMappingError, ElectiveSelection
from core.services.eligibility import evaluate_prerequisites
from core.services.student_helpers import (
    get_student_course_status_sets,
    is_elective_slot,
    normalize_code,
)


def mapped_electives(program: str, year: object, term: object) -> dict[str, list[dict[str, Any]]]:
    """Every elective of the plan -> the courses mapped to it in that term, in code order."""
    try:
        selection = ElectiveSelection(program, str(year), str(term))
    except ElectiveMappingError:
        return {}
    return {
        slot: [
            {
                "course_code": option["course_code"],
                "course_name": str(option["course_name"] or "").strip(),
                "credit_hours": int(option["credit_hours"] or 0),
                "prerequisites": [
                    code
                    for part in str(option["prerequisites_csv"] or "").split(",")
                    if (code := normalize_code(part))
                ],
            }
            for option in selection.resolve(slot)[1]
        ]
        for slot, rows in selection.requirements.items()
        if any(is_elective_slot(row["type"]) for row in rows)
    }


def elective_codes() -> set[str]:
    """The codes that are an elective in every plan that has them: names of rows, not courses."""
    kinds: dict[str, set[bool]] = {}
    for code, kind in ProgrammeRequirement.objects.values_list("course_code", "type"):
        kinds.setdefault(normalize_code(code), set()).add(is_elective_slot(kind))
    return {code for code, found in kinds.items() if found == {True}}


def electives_for_student(
    options: Collection[dict[str, Any]],
    *,
    passed: set[str],
    studying: set[str],
    credits: tuple[int, int] = (0, 0),
    strict_passed_only: bool = False,
) -> list[dict[str, Any]]:
    """The mapped courses with where this student stands in each.

    ``credits`` are the hours earned and the hours registered now.
    ``can_register`` is the plan's own word for "not taken, and nothing before it is missing"
    (``report_views._build_student_plan_payload``): it says nothing about sections.
    """
    found = []
    for option in options:
        code = option["course_code"]
        status = "passed" if code in passed else "studying" if code in studying else "not_taken"
        missing = evaluate_prerequisites(
            option["prerequisites"],
            passed,
            studying,
            strict_passed_only=strict_passed_only,
            earned_credits=credits[0],
            registered_credits=credits[1],
        ).missing
        found.append(
            {
                **option,
                "status": status,
                "missing_prereqs": sorted(missing),
                "can_register": status == "not_taken" and not missing,
            }
        )
    return found


def electives_of_row(options: list[dict[str, Any]], status: str) -> list[dict[str, Any]]:
    """What an elective can still be: the one being taken, else all but those passed before."""
    if status == "studying":
        kept = [option for option in options if option["status"] == "studying"]
    else:
        kept = [option for option in options if option["status"] != "passed"]
    return kept or options


def elective_label(electives: list[dict[str, Any]]) -> str:
    """The courses of one elective in the space of a single code: "AI463", or "AI463 +1"."""
    codes = [str(option["course_code"]) for option in electives]
    return codes[0] + (f" +{len(codes) - 1}" if len(codes) > 1 else "") if codes else ""


def name_electives(
    payload: dict[str, Any], student_id: int, year: object, term: object, *, arabic: bool = False
) -> dict[str, Any]:
    """A copy of one student's report in which each elective is named by the courses mapped to it.

    Every row of an elective that is not passed gets ``electives`` (``electives_for_student``),
    and its name becomes theirs, with the elective's own code behind it. ``code`` stays as it is:
    the reports, the maps and the links go by it. A block with a year, a term and courses of its
    own (``term_plan``) is named by the mapping of that term.
    """
    found = (
        Student.objects.filter(student_id=student_id)
        .values_list("program", "total_earned_credits", "current_registered_credits")
        .first()
    )
    if not payload or not found:
        return payload
    program = str(found[0] or "")
    passed, studying, _failed = get_student_course_status_sets(student_id)
    terms: dict[tuple[str, str], dict[str, list[dict[str, Any]]]] = {}

    def mapped(when: tuple[str, str]) -> dict[str, list[dict[str, Any]]]:
        if when not in terms:
            slots = mapped_electives(program, *when)
            names: dict[str, str] = {}
            if arabic:
                from core.services.student_sections import arabic_term_section_course_names

                names = arabic_term_section_course_names(
                    {option["course_code"] for found in slots.values() for option in found},
                    program=program,
                )
            terms[when] = {
                slot: [
                    {**option, "course_name": names.get(option["course_code"], "")}
                    if names.get(option["course_code"])
                    else option
                    for option in electives_for_student(
                        options,
                        passed=passed,
                        studying=studying,
                        credits=(int(found[1] or 0), int(found[2] or 0)),
                    )
                ]
                for slot, options in slots.items()
            }
        return terms[when]

    def name_of(slot: str, electives: list[dict[str, Any]]) -> str:
        names = [option["course_name"] or option["course_code"] for option in electives]
        return f"{' / '.join(names)} ({slot})"

    def walk(value: Any, when: tuple[str, str]) -> None:
        if isinstance(value, list):
            for one in value:
                walk(one, when)
            return
        if not isinstance(value, dict):
            return
        if isinstance(value.get("courses"), list) and value.get("academic_year"):
            when = (str(value["academic_year"]), str(value.get("term")))
        slot = normalize_code(value.get("code") or value.get("course_code") or "")
        status = str(value.get("attempt_status") or value.get("status") or "")
        named = "name" if "name" in value else "course_name" if "course_name" in value else ""
        if slot and named and status != "passed" and not value.get("offered_course_code"):
            options = mapped(when).get(slot)
            if options is not None:
                value["electives"] = electives_of_row(options, status)
                if options:
                    value[named] = name_of(slot, value["electives"])
                return
        if isinstance(value.get("nameOf"), dict) and isinstance(value.get("statusOf"), dict):
            for slot, options in mapped(when).items():
                status = value["statusOf"].get(slot)
                if options and status and status != "passed":
                    electives = electives_of_row(options, status)
                    value["nameOf"][slot] = name_of(slot, electives)
                    value.setdefault("labelOf", {})[slot] = elective_label(electives)
            return
        for one in value.values():
            walk(one, when)

    copied = deepcopy(payload)
    walk(copied, (str(year), str(term)))
    return copied
