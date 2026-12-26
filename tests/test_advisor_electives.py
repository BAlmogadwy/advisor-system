"""The AI adviser is told which courses an elective of the plan stands for."""

from __future__ import annotations

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from core.services import advisor_electives
from core.services.advisor_electives import with_elective_courses
from core.services.llm_remote_privacy import RemoteIdentityMap, project_tool_result_for_remote
from core.services.rbac import ROLE_STUDENT
from core.services.virtual_advisor_capabilities import build_default_registry
from tests.test_mapped_electives import SID, _take, make_plan

pytestmark = pytest.mark.django_db

SCOPE = {"role": ROLE_STUDENT, "student_id": SID, "advisor_id": "", "departments": []}
CONTEXT = {"academic_year": 1448, "term": 1}


@pytest.fixture(autouse=True)
def plan() -> None:
    make_plan()


def _ask(tool: str, **args: object) -> dict:
    result = build_default_registry().execute(tool, args, scope=SCOPE, ctx=CONTEXT)
    assert result["ok"], result
    return result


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
