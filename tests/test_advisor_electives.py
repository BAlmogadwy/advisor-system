"""The AI adviser is told which courses an elective of the plan stands for."""

from __future__ import annotations

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from core.models import (
    ElectiveCourse,
    ElectiveTermMapping,
    ProgrammeRequirement,
    Student,
    StudentTermSection,
    TermSection,
)
from core.services import advisor_electives
from core.services.academic_settings import save_defaults
from core.services.advisor_electives import with_elective_courses
from core.services.answer_consistency import check_answer
from core.services.llm_remote_privacy import RemoteIdentityMap, project_tool_result_for_remote
from core.services.rbac import ROLE_STUDENT
from core.services.student_advisor_v2 import _prefer_arabic_course_names_in_payload
from core.services.virtual_advisor_capabilities import build_default_registry
from tests.test_mapped_electives import SID, _take, make_plan

pytestmark = pytest.mark.django_db

SCOPE = {"role": ROLE_STUDENT, "student_id": SID, "advisor_id": "", "departments": []}
CONTEXT = {"academic_year": 1448, "term": 1}


@pytest.fixture(autouse=True)
def plan() -> None:
    make_plan()


def _ask(tool: str, *, ctx: dict = CONTEXT, **args: object) -> dict:
    result = build_default_registry().execute(tool, args, scope=SCOPE, ctx=ctx)
    assert result["ok"], result
    return result


def _ask_for_the_next_term(tool: str, **args: object) -> dict:
    """State B: 1448/1 is running, and the chat is about 1448/2, which is being planned."""
    save_defaults(1448, 2, 1448, 1)
    return _ask(tool, ctx={"academic_year": 1448, "term": 2}, **args)


def _listed(result: dict) -> dict[tuple, list]:
    return {
        (row["elective"], row["academic_year"], row["term"]): [
            (one["code"], one["status"], one["missing_prerequisites"]) for one in row["courses"]
        ]
        for row in result["elective_courses"]
    }


@pytest.mark.parametrize("tool", ["my_progress", "my_plan_by_term", "get_student_context"])
def test_an_answer_that_names_an_elective_says_what_it_is(tool: str) -> None:
    result = _ask(tool)
    assert _listed(result) == {
        ("M1", 1448, 1): [("Q7", "not_taken", []), ("Q8", "not_taken", ["CORE1"])],
        ("M2", 1448, 1): [],
    }
    empty = result["elective_courses"][1]
    assert empty["reason"] == "The department has not named a course for it in this term yet."


def test_only_a_passed_course_opens_one_of_them() -> None:
    _take("CORE1", "studying")
    assert _listed(_ask("my_progress"))["M1", 1448, 1][1] == ("Q8", "not_taken", ["CORE1"])


def test_the_course_being_taken_is_what_the_elective_is() -> None:
    _take("Q7", "studying")
    assert _listed(_ask("my_progress"))["M1", 1448, 1] == [("Q7", "studying", [])]


def test_a_later_term_goes_by_its_own_mapping_or_is_not_listed() -> None:
    def block(year: int, term: int) -> dict:
        return {
            "academic_year": year,
            "term": term,
            "course_codes": ["M1"],
            "courses": [{"code": "M1", "name": "Elective I"}],
        }

    forecast = {"ok": True, "term_plan": [block(1448, 2), block(1449, 1)]}
    result = with_elective_courses(forecast, SID, 1448, 1, strict_passed_only=True)
    assert _listed(result) == {("M1", 1448, 2): [("Q9", "not_taken", [])]}
    names = [one["courses"][0]["name"] for one in result["term_plan"]]
    assert names == ["Q9 name (M1)", "Elective I"]


def test_state_b_an_elective_is_what_the_next_term_maps_it_to() -> None:
    result = _ask_for_the_next_term("my_progress")
    assert _listed(result) == {("M1", 1448, 2): [("Q9", "not_taken", [])], ("M2", 1448, 2): []}
    empty = result["elective_courses"][1]
    assert empty["reason"] == "The department has not named a course for it in 1448/2 yet."


@pytest.mark.parametrize("tool", ["my_progress", "my_plan_by_term", "graduation_progress"])
def test_state_b_the_elective_being_taken_is_told_in_its_own_term(tool: str) -> None:
    _take("Q7", "studying")
    # What the next term maps M1 to is not offered to somebody who has it by then.
    assert _listed(_ask_for_the_next_term(tool)) == {
        ("M1", 1448, 1): [("Q7", "studying", [])],
        ("M2", 1448, 2): [],
    }


def test_state_b_the_result_of_an_elective_ends_it() -> None:
    """It is posted under the plan's own code. The registration stays on file."""
    _real_codes()
    _register("AI463")
    listed = _listed(_ask_for_the_next_term("my_progress"))
    assert listed == {("AI1", 1448, 1): [("AI463", "studying", [])], ("M2", 1448, 2): []}
    _take("AI1", "failed")
    _take("AI463", "not_taken")
    listed = _listed(_ask_for_the_next_term("my_progress"))
    assert listed == {("AI1", 1448, 2): [("Q9", "not_taken", [])], ("M2", 1448, 2): []}


def test_state_b_a_course_of_the_next_term_is_registered_and_not_studied() -> None:
    _real_codes()
    _register("Q9", term="2")
    result = _ask_for_the_next_term("my_progress")
    assert _listed(result)["AI1", 1448, 2] == [("Q9", "registered", [])]
    note = result["elective_courses_note"]
    assert note == advisor_electives.NOTE + advisor_electives.REGISTERED_NOTE


def test_state_b_each_of_the_two_weeks_names_an_elective_in_its_own_term() -> None:
    _real_codes()
    ProgrammeRequirement.objects.filter(course_code="M2").update(course_code="AI2")
    _register("AI1")
    _register("AI2", term="2")
    now, following = _ask_for_the_next_term("my_timetable")["elective_courses"]
    assert (now["elective"], now["term"]) == ("AI1", 1)
    assert "in this elective slot this term. " in now["reason"]
    assert (following["elective"], following["term"]) == ("AI2", 2)
    assert "in this elective slot in 1448/2. " in following["reason"]


def test_state_b_a_course_registered_for_the_next_term_is_not_offered_after_it() -> None:
    ElectiveTermMapping.objects.create(
        academic_year="1449",
        term=1,
        programme="MAP",
        placeholder_code="M2",
        elective=ElectiveCourse.objects.get(course_code="Q9"),
    )
    save_defaults(1448, 2, 1448, 1)
    block = {"academic_year": 1449, "term": 1, "courses": [{"code": "M2", "name": "Elective II"}]}
    forecast = {"ok": True, "term_plan": [block]}
    later = with_elective_courses(forecast, SID, 1448, 2, strict_passed_only=False)
    assert _listed(later) == {("M2", 1449, 1): [("Q9", "not_taken", [])]}
    _register("Q9", term="2")
    assert "elective_courses" not in with_elective_courses(
        forecast, SID, 1448, 2, strict_passed_only=False
    )


def test_what_leaves_the_server_has_the_courses_and_nothing_else() -> None:
    result = _ask("my_progress")
    result["elective_courses"][0]["courses"][0]["note_of_staff"] = "private"
    sent = project_tool_result_for_remote("my_progress", result, RemoteIdentityMap())
    assert sent["elective_courses_note"] == advisor_electives.NOTE
    assert sent["elective_courses"][0] == {
        "elective": "M1",
        "academic_year": 1448,
        "term": 1,
        "courses": [
            {
                "code": code,
                "name": f"{code} name",
                "credits": 3,
                "status": "not_taken",
                "missing_prerequisites": missing,
            }
            for code, missing in (("Q7", []), ("Q8", ["CORE1"]))
        ],
    }
    del result["elective_courses"]
    assert "elective_courses" not in project_tool_result_for_remote(
        "my_progress", result, RemoteIdentityMap()
    )


def test_an_answer_without_an_elective_stays_as_it_is() -> None:
    answer = {"ok": True, "courses": [{"code": "CORE1", "name": "M1 is only a word here"}]}
    assert with_elective_courses(answer, SID, 1448, 1, strict_passed_only=True) is answer
    with CaptureQueriesContext(
        connection,
    ) as asked:
        _ask("lookup_course", query="CORE1")
    assert not any("elective_term_mapping" in one["sql"] for one in asked)


def test_a_failure_costs_the_names_and_not_the_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*_args: object, **_more: object) -> None:
        raise RuntimeError

    monkeypatch.setattr(advisor_electives, "electives_of_plan", broken)
    result = _ask("my_progress")
    assert result["elective_slots"] == ["M1", "M2"] and "elective_courses" not in result


def _real_codes() -> None:
    """The same plan with codes the answer checker reads as courses: AI1 is AI463 or AI464."""
    ProgrammeRequirement.objects.filter(course_code="CORE1").update(course_code="CS111")
    ProgrammeRequirement.objects.filter(course_code="M1").update(course_code="AI1")
    for old, new in (("Q7", "AI463"), ("Q8", "AI464")):
        ElectiveCourse.objects.filter(course_code=old).update(course_code=new)
    ElectiveCourse.objects.filter(course_code="AI464").update(prerequisites_csv="CS111")
    ElectiveTermMapping.objects.update(placeholder_code="AI1")


def _register(code: str, term: str = "1") -> None:
    """In a section of the registrar, with no course record yet."""
    letters = code.rstrip("0123456789")
    section = TermSection.objects.create(
        academic_year="1448",
        term=term,
        course_code=letters,
        course_number=code[len(letters) :],
        course_key=code,
        section="M1",
    )
    StudentTermSection.objects.create(
        student_id=SID,
        academic_year="1448",
        term=term,
        term_section=section,
        source="scraper_timetable",
    )


@pytest.mark.parametrize(
    ("answer", "holds"),
    [
        ("For your first program elective, AI463 is open to you.", True),
        ("AI464 is blocked for you.", True),
        ("For your elective AI1, AI463 is open to you.", True),
        ("For your elective AI1, AI464 is open to you.", False),
        ("Your elective AI1 is blocked.", False),
        ("Courses with prerequisites met (open):\n- CS111\n- AI463", True),
        ("AI464 is open to you.", False),
        ("AI463 is blocked for you.", False),
    ],
)
def test_the_answer_checker_knows_where_the_student_stands_in_them(
    answer: str, holds: bool
) -> None:
    _real_codes()
    problem = check_answer(
        answer,
        tool_results=[_ask("my_progress")],
        question="what can I take?",
        known_course_codes=frozenset({"CS111", "AI463", "AI464", "AI1"}),
    )
    assert (problem == []) == holds, problem


@pytest.mark.parametrize(
    "tool", ["my_progress", "my_plan_by_term", "get_student_context", "graduation_progress"]
)
def test_a_registration_without_a_course_record_counts(tool: str) -> None:
    _real_codes()
    _register("AI463")
    assert _listed(_ask(tool))["AI1", 1448, 1] == [("AI463", "studying", [])]


def test_a_course_being_taken_is_not_called_open() -> None:
    _real_codes()
    _take("AI463", "studying")
    problem = check_answer(
        "AI463 is open to you.",
        tool_results=[_ask("my_progress")],
        question="what can I take?",
        known_course_codes=frozenset({"CS111", "AI463", "AI464", "AI1"}),
    )
    assert problem == ["unsupported_academic_fact"]


def test_a_forecast_names_the_registered_course_for_its_elective() -> None:
    _real_codes()
    _register("AI463")
    result = _ask("graduation_progress", planning_baseline_kind="registered_timetable")
    named = {one["code"]: one["name"] for one in result["courses_in_progress"]}
    assert named["AI1"] == "Q7 name (AI1)"


def test_a_registration_under_the_electives_own_code_offers_nothing() -> None:
    _real_codes()
    _register("AI1")
    row = _ask("my_progress")["elective_courses"][0]
    assert (row["elective"], row["courses"]) == ("AI1", [])
    assert row["reason"].startswith("The student is already registered in this elective slot")


def test_a_registration_counts_for_one_of_two_electives() -> None:
    _real_codes()
    ElectiveTermMapping.objects.create(
        academic_year="1448",
        term=1,
        programme="MAP",
        placeholder_code="M2",
        elective=ElectiveCourse.objects.get(course_code="AI463"),
    )
    _register("AI463")
    rows = {row["elective"]: row for row in _ask("my_progress")["elective_courses"]}
    assert [one["code"] for one in rows["AI1"]["courses"]] == ["AI463"]
    assert rows["M2"]["courses"] == [] and "passed or being taken" in rows["M2"]["reason"]


def test_an_arabic_answer_keeps_the_names_of_the_courses() -> None:
    _real_codes()
    _take("AI1", "studying")
    for code, name in (
        ("AI1", "\u0645\u0642\u0631\u0631 \u0627\u062e\u062a\u064a\u0627\u0631\u064a"),
        ("AI463", "\u0627\u0633\u062a\u0631\u062c\u0627\u0639"),
    ):
        TermSection.objects.create(
            academic_year="1448",
            term="1",
            course_code="AI",
            course_number=code[2:],
            course_key=code,
            section="M1",
            course_name=name,
        )
    program = Student.objects.get(student_id=SID).program
    answer = _prefer_arabic_course_names_in_payload(_ask("graduation_progress"), program=program)
    row = next(one for one in answer["courses_in_progress"] if one["code"] == "AI1")
    assert row["name"] == "\u0627\u0633\u062a\u0631\u062c\u0627\u0639 / Q8 name (AI1)"
    assert answer["scenario_graph"]["nameOf"]["AI1"] == "Q7 name / Q8 name (AI1)"


@pytest.mark.parametrize(
    ("tool", "asked"),
    [
        ("get_student_context", {}),
        ("graduation_progress", {}),
        ("my_plan_by_term", {}),
        ("my_progress", {}),
        ("my_timetable", {}),
        ("rank_current_course_drop_impact", {}),
        ("recommend_courses", {}),
        ("why_course_locked", {"course_code": "AI1"}),
    ],
)
def test_every_answer_that_goes_by_the_plan_has_them(tool: str, asked: dict) -> None:
    _real_codes()
    _register("AI1")
    result = _ask(tool, **asked)
    assert "AI1" in {row["elective"] for row in result["elective_courses"]}
