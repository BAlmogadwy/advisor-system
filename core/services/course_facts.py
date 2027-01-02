"""Everything a page shows of one course to one student: on the page of the course, and beside the
list of their courses, where the same lines stand in a panel (core/partials/course_facts.html).

The facts are those of `course_detail`, the sections those of `course_sections`, and what the
student can say of a course without a seat is `course_need_page`.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from core.services import course_need_page, course_sections
from core.services.course_detail import KIND_COURSE, build_course_detail
from core.services.real_sections import Term


def facts_of(
    student_id: int,
    code: str,
    *,
    language: str,
    report: Mapping[str, Any] | None = None,
    look: course_sections.Look | None = None,
) -> dict[str, Any]:
    """What `course_facts.html` needs. ``report`` is that of `student_unlock`, as it was built, and
    ``look`` what has been read of this course for the planned term: both are read here without.

    Raises `CourseDetailUnavailable` where the question cannot be answered.
    """
    detail = build_course_detail(
        student_id,
        code,
        report=dict(report) if report is not None else None,
        prefer_arabic_names=language == "ar",
        named_electives=True,
    )
    # A course that is missing stands in the list of the prerequisites, with its state. Hours, and
    # what nobody here can find out, are told in a sentence.
    reasons = [one for one in detail.get("reasons") or () if one["kind"] != "MISSING_COURSE"]
    facts: dict[str, Any] = {
        "detail": detail,
        "sections": None,
        "need": None,
        "reasons_to_tell": reasons,
        "hours_told": any(one["kind"] == "MISSING_HOURS" for one in reasons),
        "start_with": _start_with(detail) if detail["kind"] == KIND_COURSE else "",
    }
    if detail["kind"] != KIND_COURSE or detail["your_status"] == "passed":
        return facts
    if look is None:
        look = course_sections.look_at(
            student_id,
            detail["program"],
            detail["course_code"],
            Term(detail["academic_year"], detail["term"]),
        )
    facts["sections"] = course_sections.of_course(
        look, language=language, status=detail["your_status"]
    )
    facts["need"] = course_need_page.on_course_page(look, language)
    return facts


def _start_with(detail: Mapping[str, Any]) -> str:
    """The open course that the way to a locked one begins with, '' where the page names it
    already: as the course itself, or among its prerequisites."""
    code = (detail.get("start_with") or {}).get("code") or ""
    named = {detail["course_code"], *(one["course_code"] for one in detail["prerequisites"])}
    return "" if code in named else code
