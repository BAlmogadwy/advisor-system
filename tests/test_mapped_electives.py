"""An elective of the plan is shown as the courses mapped to it for the term, on every screen."""

from __future__ import annotations

import csv
import json
from io import StringIO

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client

from core.models import (
    Course,
    ElectiveCourse,
    ElectiveTermMapping,
    ProgrammeRequirement,
    Student,
    StudentCourse,
    TermSection,
    TermSectionProgram,
)
from core.services.academic_settings import save_defaults
from core.services.mapped_electives import (
    elective_codes,
    electives_for_student,
    mapped_electives,
)
from core.services.rbac import ROLE_SUPER_ADMIN, ensure_role_groups

pytestmark = pytest.mark.django_db

SID = 4_612_701


@pytest.fixture(autouse=True)
def plan() -> None:
    """MAP2, a newer plan of MAP. M1 is Q7 or Q8 in 1448/1, and Q9 in 1448/2; M2 is nothing."""
    save_defaults(1448, 1, 1448, 1)
    for code, kind in (
        ("CORE1", "Mandatory"),
        ("M1", "Program Elective"),
        ("M2", "Program Elective"),
        ("FE1", "Free Elective"),
    ):
        ProgrammeRequirement.objects.create(
            program="MAP2", course_code=code, course_name=code, programme_term=1,
            credit_hours=3, type=kind,
        )  # fmt: skip
        Course.objects.create(course_code=code, description=code, credit_hours=3)
    for code, needs, term in (("Q7", "", 1), ("Q8", "CORE1", 1), ("Q9", "", 2)):
        ElectiveTermMapping.objects.create(
            academic_year="1448", term=term, programme="MAP", placeholder_code="M1",
            elective=ElectiveCourse.objects.create(
                programme="MAP", course_code=code, course_name=f"{code} name", credit_hours=3,
                prerequisites_csv=needs,
            ),
        )  # fmt: skip
    Student.objects.create(
        student_id=SID, name="One", program="MAP2", section="M", status="ACTIVE",
        total_earned_credits=30,
    )  # fmt: skip


@pytest.fixture
def staff() -> Client:
    ensure_role_groups()
    user = User.objects.create_user(username="mapped-electives-staff")
    user.groups.add(Group.objects.get(name=ROLE_SUPER_ADMIN))
    client = Client(SERVER_NAME="localhost")
    client.force_login(user)
    return client


def _take(code: str, status: str) -> None:
    course, _ = Course.objects.get_or_create(
        course_code=code, defaults={"description": code, "credit_hours": 3}
    )
    StudentCourse.objects.create(student_id=SID, course=course, status=status)


def _rows(client: Client, **query: object) -> dict[str, dict]:
    response = client.get("/report/student-plan/", {"student_id": SID, **query})
    assert response.status_code == 200, response.content
    return {c["course_code"]: c for t in response.json()["terms"] for c in t["courses"]}


def _codes(row: dict) -> list[str]:
    return [one["course_code"] for one in row["electives"]]


def test_a_term_has_its_own_mapping() -> None:
    first = mapped_electives("MAP2", 1448, 1)
    assert {slot: [o["course_code"] for o in found] for slot, found in first.items()} == {
        "M1": ["Q7", "Q8"],
        "M2": [],
    }
    assert first["M1"][1] == {
        "course_code": "Q8", "course_name": "Q8 name", "credit_hours": 3, "prerequisites": ["CORE1"]
    }  # fmt: skip
    assert [o["course_code"] for o in mapped_electives("MAP2", "1448", "2")["M1"]] == ["Q9"]
    assert mapped_electives("MAP2", 1448, 9) == mapped_electives("", 1448, 1) == {}


@pytest.mark.parametrize(
    ("passed", "studying", "strict", "expected"),
    [
        (set(), set(), True, [("not_taken", [], True), ("not_taken", ["CORE1"], False)]),
        (set(), {"CORE1"}, True, [("not_taken", [], True), ("not_taken", ["CORE1"], False)]),
        (set(), {"CORE1"}, False, [("not_taken", [], True), ("not_taken", [], True)]),
        ({"CORE1", "Q7"}, {"Q8"}, True, [("passed", [], False), ("studying", [], False)]),
    ],
)
def test_where_the_student_stands_in_each(
    passed: set, studying: set, strict: bool, expected: list
) -> None:
    found = electives_for_student(
        mapped_electives("MAP2", 1448, 1)["M1"],
        passed=passed,
        studying=studying,
        strict_passed_only=strict,
    )
    assert [(o["status"], o["missing_prereqs"], o["can_register"]) for o in found] == expected


def test_the_study_plan_names_the_mapped_courses(staff: Client) -> None:
    rows = _rows(staff)
    assert _codes(rows["M1"]) == ["Q7", "Q8"]
    assert [one["can_register"] for one in rows["M1"]["electives"]] == [True, False]
    assert rows["M2"]["electives"] == []
    assert "electives" not in rows["CORE1"] and "electives" not in rows["FE1"]

    assert _codes(_rows(staff, year=1448, term=2)["M1"]) == ["Q9"]
    assert rows["M1"] | {"electives": 0} == _rows(staff, year=1448, term=2)["M1"] | {"electives": 0}


def test_an_elective_being_studied_is_the_course_it_is(staff: Client) -> None:
    _take("M1", "studying")
    assert _codes(_rows(staff)["M1"]) == ["Q7", "Q8"]
    _take("Q8", "studying")
    assert _codes(_rows(staff)["M1"]) == ["Q8"]


def test_a_passed_elective_is_no_question(staff: Client) -> None:
    _take("M1", "passed")
    assert "electives" not in _rows(staff)["M1"]


@pytest.mark.parametrize("query", [{"year": 1448}, {"term": 1}, {"year": "x", "term": 1}])
@pytest.mark.parametrize("path", ["/report/student-plan/", "/export/student-plan.csv"])
def test_half_a_term_is_refused(staff: Client, path: str, query: dict) -> None:
    assert staff.get(path, {"student_id": SID, **query}).status_code == 400


def test_the_plan_as_a_file_names_them(staff: Client) -> None:
    body = staff.get("/export/student-plan.csv", {"student_id": SID}).content.decode("utf-8-sig")
    rows = {row["course_code"]: row for row in csv.DictReader(StringIO(body))}
    assert rows["M1"]["elective_courses"] == "Q7,Q8"
    assert rows["CORE1"]["elective_courses"] == rows["M2"]["elective_courses"] == ""


def test_a_code_that_is_a_course_in_another_plan_is_a_course() -> None:
    assert elective_codes() == {"M1", "M2"}
    ProgrammeRequirement.objects.create(
        program="OTHER", course_code="M2", course_name="A course", programme_term=1,
        credit_hours=3, type="Mandatory",
    )  # fmt: skip
    assert elective_codes() == {"M1"}


def test_the_whole_catalogue_does_not_offer_the_code_of_an_elective(staff: Client) -> None:
    for code in ("M1", "Q7"):
        section = TermSection.objects.create(
            course_code=code, course_number=code, course_key=code, section="M1"
        )
        TermSectionProgram.objects.create(term_section=section, program="MAP2")

    def listed(**body: object) -> list[str]:
        response = staff.post(
            "/ops/planner/sections-catalog/",
            json.dumps({"student_id": SID, "academic_year": "1448", "term": "1", **body}),
            content_type="application/json",
        )
        assert response.status_code == 200, response.content
        return [one["course_key"] for one in response.json()["sections"]]

    assert listed() == listed(program_sections_only=False) == ["Q7"]
    # Asked for by name, it is there: a student can be registered in one.
    assert listed(course_codes=["M1", "Q7"]) == ["M1", "Q7"]
