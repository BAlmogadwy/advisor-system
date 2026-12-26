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
from typing import Any

from core.models import ProgrammeRequirement
from core.services.elective_validation import ElectiveMappingError, ElectiveSelection
from core.services.eligibility import evaluate_prerequisites
from core.services.student_helpers import is_elective_slot, normalize_code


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
