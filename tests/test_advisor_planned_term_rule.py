"""The advisor chat and the student planner read prerequisites by one rule.

OWNER, 2026-12-26: a plan of the term that is running rests on PASSED courses alone. For a later
term the courses being studied will be over by then, and they count.
"""

from __future__ import annotations

import contextlib

import pytest

from core.models import (
    AcademicSettings,
    Course,
    Prerequisite,
    ProgrammeRequirement,
    Student,
    StudentCourse,
)
from core.services.rbac import ROLE_STUDENT
from core.services.student_plan_page import recommended_codes
from core.services.student_unlock import build_unlock_report

pytestmark = pytest.mark.django_db

SID = 4460077
PROG = "PLANNEDTERM"

#: Course -> what it needs. PT100 is being studied, although PT050 was never passed.
PLAN = {"PT050": "", "PT100": "PT050", "PT200": "PT100", "PT300": "PT200", "PT400": ""}


@pytest.fixture(autouse=True)
def student() -> None:
    AcademicSettings.objects.update_or_create(
        pk=1, defaults={"academic_year": 1448, "term": 1, "current_year": 1448, "current_term": 1}
    )
    Student.objects.create(
        student_id=SID, name="Planned term", program=PROG, section="M", total_earned_credits=60
    )
    for code, needs in PLAN.items():
        course = Course.objects.create(course_code=code, description=code, credit_hours=3)
        # One is due in either half of the year.
        for_term = 2 if code == "PT300" else 1
        ProgrammeRequirement.objects.create(
            program=PROG,
            course_code=code,
            course_name=code,
            type="Mandatory",
            programme_term=for_term,
            credit_hours=3,
        )
        if needs:
            Prerequisite.objects.create(
                program=PROG, course_code=code, prerequisite_course_code=needs
            )
        StudentCourse.objects.create(
            student_id=SID, course=course, status="studying" if code == "PT100" else "not_taken"
        )


def _run(tool: str, year: int, **args):
    from core.services import virtual_advisor_capabilities as chat

    scope = {"role": ROLE_STUDENT, "student_id": SID}
    return getattr(chat, tool)(args, scope, {"academic_year": year, "term": 1})


def _ask(tool: str, year: int, **args):
    result = _run(tool, year, **args)
    assert result.get("ok", True), result
    return result


@pytest.mark.parametrize(("year", "counts"), [(1448, False), (1449, True)])
def test_every_answer_of_the_chat_follows_the_planner(year, counts):
    offered = {
        row["course_code"] for row in _ask("_exec_recommend_courses", year)["recommendations"]
    }
    assert offered == set(recommended_codes(SID, str(year), "1"))
    assert "PT400" in offered and ("PT200" in offered) is counts

    progress = _ask("_exec_my_progress", year)
    ready = {row["code"]: row for row in progress["prerequisites_satisfied"]}
    assert "PT400" in ready and ("PT200" in ready) is counts
    assert ready["PT400"]["fits_this_term"]
    if counts:
        assert ready["PT200"]["fits_this_term"]
    assert ("does not satisfy a prerequisite until it is passed" in progress["note"]) is not counts

    one = _ask("_exec_why_course_locked", year, course_code="PT200")
    assert one["prerequisites_satisfied"] is counts

    plan = {
        row["course_code"]: row
        for level in _ask("_exec_my_plan_by_term", year)["terms"]
        for row in level["courses"]
    }
    assert plan["PT200"]["prerequisites_satisfied"] is counts
    assert plan["PT400"]["prerequisites_satisfied"] is True

    compared = _ask("_exec_course_choice_comparison", year, course_codes=["PT200", "PT400"])
    status = {row["course_code"]: row["academic_status"] for row in compared["candidates"]}
    assert status == {"PT200": "open_now" if counts else "blocked", "PT400": "open_now"}


def test_what_the_chat_builds_from_follows_it_too(monkeypatch):
    """The general picture of the student, and all three ways to a timetable."""
    from core.services import recommender, student_planner, virtual_advisor

    asked: list[bool] = []

    def spy(*_args, strict_passed_only=False, **_kwargs):
        asked.append(strict_passed_only)
        return []

    for module in (recommender, student_planner, virtual_advisor):
        monkeypatch.setattr(module, "recommend_next_courses", spy)
    for year, strict in ((1448, True), (1449, False)):
        request = student_planner.PlannerRequest(student_id=SID, year=year, term=1)
        for ask in (
            lambda y=year: virtual_advisor.build_verified_student_context(
                student_id=SID, academic_year=y, term=1
            ),
            lambda r=request: student_planner.build_student_options(r),
            lambda y=year: _run("_exec_build_my_timetable", y),
            lambda y=year: _run("_exec_build_timetable_proposal", y, mode="from_scratch"),
        ):
            asked.clear()
            with contextlib.suppress(student_planner.PlannerUnavailable):
                ask()
            assert asked and set(asked) == {strict}


def test_the_way_to_a_course_goes_through_the_one_being_studied_and_no_further():
    """PT100 was let in without PT050. PT050 is still owed to the plan, not to PT200."""
    report = build_unlock_report(SID, 1448, 1, strict_passed_only=True)
    locked = {row["code"]: row for row in report["locked_courses"]}
    assert locked["PT200"]["steps"] == 2, "pass PT100, then take it"
    assert locked["PT300"]["steps"] == 3
    assert locked["PT200"]["reasons"] == [
        {"kind": "MISSING_COURSE", "code": "PT100", "name": "PT100", "own_status": "studying"}
    ]
    assert report["dependents"]["PT050"]["on_chain_of_count"] == 0


@pytest.mark.parametrize(
    ("language", "said"),
    [
        ("Arabic", "قيد الدراسة الآن ولم تُجتز بعد: PT100."),
        ("English", "Being studied now and not passed yet: PT100."),
    ],
)
def test_a_blocked_course_says_that_the_missing_one_is_being_studied(language, said):
    from core.services.student_advisor_v2 import _safe_course_lock_answer

    row = _ask("_exec_why_course_locked", 1448, course_code="PT200") | {"ok": True}
    assert said in _safe_course_lock_answer(language, row, "")
