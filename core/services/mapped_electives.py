"""What an elective of the plan is this term: the courses mapped to it, for every screen.

A plan names an elective by a code of its own, AI1 or DS2. Nobody can register in that. The
department maps the courses it can be to it, term by term and apart for men and women
(``term_electives``), and those are what a person is shown (the owner, 2026-12-26).
``ElectiveSelection`` decides which mappings are valid; here they are read once for a plan, a
term and a side and put beside the plan's own rows.

An empty list says that nothing is mapped for the term, or nothing valid: the screen then says
that the department has not named the course yet. Read-only.
"""

from __future__ import annotations

from collections.abc import Collection
from copy import deepcopy
from typing import Any

from core.models import ProgrammeRequirement, Student
from core.services.elective_row_filling import elective_rows_filled
from core.services.elective_validation import ElectiveMappingError, ElectiveSelection
from core.services.eligibility import evaluate_prerequisites
from core.services.real_sections import running
from core.services.student_helpers import (
    get_student_course_status_sets,
    is_elective_slot,
    normalize_code,
)
from core.services.student_plan import current_courses_will_be_done
from core.services.student_sections import cohort_of_student_section


def mapped_electives(
    program: str, year: object, term: object, *, side: str
) -> dict[str, list[dict[str, Any]]]:
    """Every elective of the plan -> the courses mapped to it in that term, in code order."""
    try:
        selection = ElectiveSelection(program, str(year), str(term), side=side)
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


def courses_of_lists(
    program: str, year: object, term: object, *, sides: Collection[str]
) -> dict[str, dict[str, Any]]:
    """Every course that is mapped to an elective of the plan on one of these sides, by its code."""
    return {
        option["course_code"]: option
        for side in sides
        for options in mapped_electives(program, year, term, side=side).values()
        for option in options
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


def electives_of_plan(
    program: str,
    year: object,
    term: object,
    *,
    side: str,
    passed: set[str],
    studying: set[str],
    credits: tuple[int, int] = (0, 0),
    strict_passed_only: bool = False,
    later: bool = False,
) -> dict[str, dict[str, Any]]:
    """Every elective of the plan that is not passed -> what it can still be, for one student.

    ``side`` is the student's, and its list is the one that counts.

    ``electives``        the courses mapped to it that the student has neither passed nor is
                         taking; when one being taken counts for this elective, that one alone
    ``other_electives``  the rest of them, when one is being taken
    ``electives_used``   True when courses are mapped to it and none of them is left

    A course being taken counts for ONE elective, by the rule the forecast has
    (``elective_row_filling``). ``later`` asks about a term after the one those are taken in:
    they are over by then and stand for nothing.
    """
    mapped = {
        slot: electives_for_student(
            options,
            passed=passed,
            studying=studying,
            credits=credits,
            strict_passed_only=strict_passed_only,
        )
        for slot, options in mapped_electives(program, year, term, side=side).items()
        if slot not in passed
    }
    taken = {
        option["course_code"]: option["credit_hours"]
        for options in mapped.values()
        for option in options
        if option["status"] == "studying"
    }
    row_of: dict[str, str] = {}
    if taken and not later:
        plan_rows = {
            normalize_code(code): {"credits": hours, "term": due, "type": kind}
            for code, hours, due, kind in ProgrammeRequirement.objects.filter(
                program=program
            ).values_list("course_code", "credit_hours", "programme_term", "type")
            if normalize_code(code) in mapped
        }
        filling = elective_rows_filled(
            program,
            year,
            term,
            side=side,
            current={**taken, **{slot: 0 for slot in mapped if slot in studying}},
            plan_rows=plan_rows,
            passed=passed,
        )
        row_of = {
            **{one.course_code: one.row_code for one in filling.filled},
            **dict(filling.carried),
        }

    found: dict[str, dict[str, Any]] = {}
    for slot, options in mapped.items():
        now = [option for option in options if row_of.get(option["course_code"]) == slot]
        left = [option for option in options if option["status"] == "not_taken"]
        found[slot] = {"electives": now or left}
        if now and left:
            found[slot]["other_electives"] = left
        if options and not now and not left:
            found[slot]["electives_used"] = True
    return found


def courses_of_electives(slots: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The electives of a named report as one list: each course once, with the ``slots`` it can be.

    An elective that has no course to show follows as itself, with an empty ``slots``.
    """
    courses: dict[str, dict[str, Any]] = {}
    for slot in slots:
        for option in slot.get("electives") or ():
            course = courses.setdefault(option["course_code"], {**option, "slots": []})
            course["slots"].append(slot["code"])
    alone = [{**slot, "slots": []} for slot in slots if not slot.get("electives")]
    return [*courses.values(), *alone]


def elective_label(electives: list[dict[str, Any]]) -> str:
    """The courses of one elective in the space of a single code: "AI463", or "AI463 +1"."""
    codes = [str(option["course_code"]) for option in electives]
    return codes[0] + (f" +{len(codes) - 1}" if len(codes) > 1 else "") if codes else ""


def elective_name(slot: str, electives: list[dict[str, Any]]) -> str:
    """The names of the courses of one elective, with its own code behind them."""
    names = [option["course_name"] or option["course_code"] for option in electives]
    return f"{' / '.join(names)} ({slot})"


def name_electives(
    payload: dict[str, Any],
    student_id: int,
    year: object,
    term: object,
    *,
    arabic: bool = False,
    also_studying: Collection[str] = (),
) -> dict[str, Any]:
    """A copy of one student's report in which each elective is named by the courses mapped to it.

    Every row of an elective that is not passed gets what ``electives_of_plan`` says of it, and
    its name becomes the names of ``electives``, with the elective's own code behind them.
    ``code`` stays as it is: the reports, the maps and the links go by it. A block with a year, a
    term and courses of its own (``term_plan``) is named by the mapping of that term, and an
    elective being taken now by that of the running one, whatever term the report is about.
    ``also_studying`` are courses the caller knows to be taken beyond the course records.
    """
    found = (
        Student.objects.filter(student_id=student_id)
        .values_list("program", "total_earned_credits", "current_registered_credits", "section")
        .first()
    )
    if not payload or not found:
        return payload
    program = str(found[0] or "")
    passed, studying, _failed = get_student_course_status_sets(student_id)
    asked = (str(year), str(term))
    now = running()
    copied = deepcopy(payload)
    studying = studying | _rows_in_progress(copied) | set(also_studying)
    terms: dict[tuple[str, str], dict[str, dict[str, Any]]] = {}

    def electives(when: tuple[str, str]) -> dict[str, dict[str, Any]]:
        if when not in terms:
            terms[when] = electives_of_plan(
                program,
                *when,
                side=cohort_of_student_section(found[3]),
                passed=passed,
                studying=studying,
                credits=(int(found[1] or 0), int(found[2] or 0)),
                later=current_courses_will_be_done(*when, now),
            )
            if arabic:
                _name_in_arabic(terms[when], program)
        return terms[when]

    def stands_for(slot: str, status: str, when: tuple[str, str]) -> dict[str, Any] | None:
        being_taken = status == "studying" and current_courses_will_be_done(*when, now)
        return electives(now if being_taken else when).get(slot)

    def walk(value: Any, when: tuple[str, str]) -> None:
        if isinstance(value, list):
            for one in value:
                walk(one, when)
            return
        if not isinstance(value, dict):
            return
        if isinstance(value.get("courses"), list) and value.get("academic_year"):
            when = (str(value["academic_year"]), str(value.get("term")))
        slot, status = _row_of(value)
        named = "name" if "name" in value else "course_name" if "course_name" in value else ""
        if slot and named and status != "passed" and not value.get("offered_course_code"):
            courses = stands_for(slot, status, when)
            if courses is not None:
                value.update(courses)
                if courses["electives"]:
                    value[named] = elective_name(slot, courses["electives"])
                return
        if isinstance(value.get("nameOf"), dict) and isinstance(value.get("statusOf"), dict):
            for slot in electives(when):
                status = value["statusOf"].get(slot)
                courses = stands_for(slot, status, when) if status and status != "passed" else None
                if courses and courses["electives"]:
                    value["nameOf"][slot] = elective_name(slot, courses["electives"])
                    value.setdefault("labelOf", {})[slot] = elective_label(courses["electives"])
            return
        for one in value.values():
            walk(one, when)

    walk(copied, asked)
    return copied


def _row_of(value: dict[str, Any]) -> tuple[str, str]:
    return (
        normalize_code(value.get("code") or value.get("course_code") or ""),
        str(value.get("attempt_status") or value.get("status") or ""),
    )


def _rows_in_progress(value: Any) -> set[str]:
    """The codes a report itself calls "studying": it can know more than the course records."""
    if isinstance(value, list):
        return {code for one in value for code in _rows_in_progress(one)}
    if not isinstance(value, dict):
        return set()
    code, status = _row_of(value)
    return ({code} if code and status == "studying" else set()) | {
        code for one in value.values() for code in _rows_in_progress(one)
    }


def _name_in_arabic(electives: dict[str, dict[str, Any]], program: str) -> None:
    from core.services.student_sections import arabic_term_section_course_names

    options = [
        option
        for row in electives.values()
        for option in (*row["electives"], *row.get("other_electives", ()))
    ]
    names = arabic_term_section_course_names(
        {option["course_code"] for option in options}, program=program
    )
    for option in options:
        option["course_name"] = names.get(option["course_code"]) or option["course_name"]
