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
    TermSection,
    TermSectionMeeting,
    TermSectionProgram,
)
from core.services.rbac import ROLE_STUDENT
from core.services.student_plan_page import recommended_codes
from core.services.student_unlock import build_unlock_report
from tests.section_terms import in_term

pytestmark = pytest.mark.django_db

SID = 4460077
PROG = "PLANNEDTERM"

#: Course -> what it needs. PT100 is being studied, although PT050 was never passed.
#: PT500 needs 70 hours: 60 are earned, and 12 more are being studied.
PLAN = {
    "PT050": "",
    "PT100": "PT050",
    "PT200": "PT100",
    "PT300": "PT200",
    "PT400": "",
    "PT500": "70(HOURS)",
}


@pytest.fixture(autouse=True)
def student() -> None:
    AcademicSettings.objects.update_or_create(
        pk=1, defaults={"academic_year": 1448, "term": 1, "current_year": 1448, "current_term": 1}
    )
    Student.objects.create(
        student_id=SID,
        name="Planned term",
        program=PROG,
        section="M",
        total_earned_credits=60,
        current_registered_credits=12,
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
    assert "PT400" in offered and ("PT200" in offered) is ("PT500" in offered) is counts

    progress = _ask("_exec_my_progress", year)
    ready = {row["code"]: row for row in progress["prerequisites_satisfied"]}
    assert "PT400" in ready and ("PT200" in ready) is ("PT500" in ready) is counts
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
    advised = {row["course_code"]: row["recommendation"]["state"] for row in compared["candidates"]}
    assert advised["PT400"] == "RECOMMENDED"
    assert (advised["PT200"] == "RECOMMENDED") is counts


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


@pytest.fixture
def sections() -> None:
    """The same two classes in both terms that are asked about."""
    for code, day in (("PT200", "SUN"), ("PT400", "MON")):
        section = TermSection.objects.create(
            academic_year="1448",
            term="1",
            course_code=code[:2],
            course_number=code[2:],
            course_key=code,
            section="M1",
        )
        TermSectionProgram.objects.create(term_section=section, program=PROG)
        TermSectionMeeting.objects.create(
            term_section=section, day=day, start_time="09:00", end_time="10:15"
        )
        in_term(section, "1449", "1")


@pytest.mark.parametrize("named", [["PT200"], ["PT200", "PT400"]])
@pytest.mark.parametrize(("year", "counts"), [(1448, False), (1449, True)])
def test_a_course_the_student_names_is_held_to_it(sections, year, counts, named):
    """Naming a course is not a way round the rule: the planner refuses it too."""
    simple = _ask("_exec_build_my_timetable", year, must_include=named)
    options = _ask("_exec_build_timetable_proposal", year, course_codes=named)
    placed = [
        {row["course_code"] for row in simple["new_sections"]},
        *({row["course_code"] for row in option["courses"]} for option in options["alternatives"]),
    ]
    left_out = [simple["unplaced_courses"], options["unplaced_courses"]]
    left_out += [option["unplaced_courses"] for option in options["alternatives"]]
    # The planner offers lighter timetables too, so the full ones are the first of each tool.
    assert len(placed) > 1
    assert all("PT400" in codes and ("PT200" in codes) is counts for codes in placed[:2])
    assert counts or not any("PT200" in codes for codes in placed)
    for rows in left_out:
        why = [row for row in rows if row["course_code"] == "PT200"]
        if counts:
            assert "PREREQUISITES" not in [row["reason_code"] for row in why]
            continue
        assert [row["reason_code"] for row in why] == ["PREREQUISITES"]
        assert why[0]["reason"] == "Its prerequisites are not passed yet: PT100."


@pytest.mark.parametrize("mode", ["around_current", "from_scratch"])
def test_a_must_take_course_that_is_blocked_is_no_timetable(sections, mode):
    from core.services.student_advisor_v2 import _safe_timetable_proposal_fact_fragment

    asked = {"mode": mode, "must_take_courses": ["PT200"]}
    asked["pinned_sections"] = [{"course_code": "PT200", "section_label": "M1"}]
    result = _ask("_exec_build_timetable_proposal", 1448, **asked)
    assert result["constraints_satisfied"] is False and result["alternatives"] == []
    assert [(row["course_code"], row["reason"]) for row in result["constraint_failures"]] == [
        ("PT200", "Its prerequisites are not passed yet: PT100.")
    ]
    said = _safe_timetable_proposal_fact_fragment("Arabic", result)
    assert "المتطلبات السابقة المسجلة لهذا المقرر غير مستوفاة" in said


def test_nothing_is_built_when_the_only_course_named_is_blocked(sections, monkeypatch):
    from core.services import recommender
    from core.services.student_advisor_v2 import _safe_timetable_proposal_fact_fragment

    monkeypatch.setattr(recommender, "recommend_next_courses", lambda *_a, **_k: [])
    result = _ask("_exec_build_my_timetable", 1448, must_include=["PT200"])
    assert result["new_sections"] == []
    assert [row["reason_code"] for row in result["unplaced_courses"]] == ["PREREQUISITES"]
    pin = [{"course_code": "PT200", "section_label": "M1"}]
    for mode in ("around_current", "from_scratch"):
        result = _ask(
            "_exec_build_timetable_proposal",
            1448,
            mode=mode,
            course_codes=["PT200", "PT500"],
            pinned_sections=pin,
        )
        assert result["alternatives"] == [] and result["pinned_sections"] == []
        assert {row["course_code"]: row["reason"] for row in result["unplaced_courses"]} == {
            "PT200": "Its prerequisites are not passed yet: PT100.",
            "PT500": "It needs 70 credit hours, which are not reached yet.",
        }
        said = _safe_timetable_proposal_fact_fragment("English", result)
        assert "- PT200 — Its prerequisites are not passed yet: PT100." in said
        assert "- PT500 — It needs 70 credit hours, which are not reached yet." in said
        assert "Verified" not in said
        said = _safe_timetable_proposal_fact_fragment("Arabic", result)
        for code in ("PT200", "PT500"):
            assert f"- {code} — المتطلبات السابقة المسجلة لهذا المقرر غير مستوفاة." in said
        assert "القيود المثبتة" not in said


def test_a_course_being_studied_is_not_refused_for_what_it_needed_once(sections):
    """PT100 was let in without PT050, and no section of it is on file."""
    for tool, named in (
        ("_exec_build_my_timetable", {"must_include": ["PT100"]}),
        ("_exec_build_timetable_proposal", {"course_codes": ["PT100"]}),
    ):
        rows = _ask(tool, 1448, **named)["unplaced_courses"]
        assert "PREREQUISITES" not in [row["reason_code"] for row in rows]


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
