"""What the panels of the dashboard are handed by the server, beside what the reports have always
said: who a student is and how a course is called, in the reader's language. Nothing of a report
itself changes by it. How the panels look and work is tested in `test_dashboard_panels_browser`.
"""

from __future__ import annotations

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
)
from core.services.academic_settings import save_defaults
from core.services.rbac import ROLE_SUPER_ADMIN, ensure_role_groups
from tests.request_demand_support import section

pytestmark = pytest.mark.django_db

SID = 4_590_001
ARABIC = {"CS101": "مقدمة في الحاسب", "CS468": "مقدمة في المعلوماتية الحيوية"}


@pytest.fixture(autouse=True)
def _college():
    save_defaults(1448, 1, 1448, 1)
    for code, name, term, kind in (
        ("CS101", "INTRODUCTION TO COMPUTING", 1, "Mandatory"),
        ("CS102", "PROGRAMMING II", 2, "Mandatory"),
        ("CS1", "PROGRAM ELECTIVE COURSE I", 3, "Program Elective"),
    ):
        ProgrammeRequirement.objects.create(
            program="CS", course_code=code, course_name=name, programme_term=term,
            credit_hours=3, type=kind,
        )  # fmt: skip
        Course.objects.create(course_code=code, description=name, credit_hours=3)
    ElectiveTermMapping.objects.create(
        academic_year="1448", term=1, programme="CS", placeholder_code="CS1",
        elective=ElectiveCourse.objects.create(
            programme="CS", course_code="CS468", course_name="INTRODUCTION TO BIOINFORMATICS",
            credit_hours=3, prerequisites_csv="",
        ),
    )  # fmt: skip
    for code, name in ARABIC.items():
        one = section(code, "M1")
        one.course_name = name
        one.save()
    Student.objects.create(
        student_id=SID, name="ABDULRAHMAN ALSUBAIE", program="CS", section="M",
        status="ACTIVE WITH ACADEMIC WARNING 2", gpa=1.955, total_earned_credits=30,
        current_registered_credits=None,
    )  # fmt: skip
    StudentCourse.objects.create(
        student_id=SID, course=Course.objects.get(course_code="CS101"), status="passed"
    )


@pytest.fixture(name="staff")
def _staff() -> Client:
    ensure_role_groups()
    user = User.objects.create_user(username="panels")
    user.groups.add(Group.objects.get(name=ROLE_SUPER_ADMIN))
    client = Client(SERVER_NAME="localhost")
    client.force_login(user)
    return client


def asked(client: Client, address: str, language: str = "en", **query: object) -> dict:
    answer = client.get(address, query, headers={"accept-language": language})
    assert answer.status_code == 200, answer.content
    return answer.json()


def test_a_plan_says_who_the_student_is(staff):
    assert asked(staff, "/report/student-plan/", student_id=SID)["student"] == {
        "name": "Abdulrahman Alsubaie",
        "gpa": "1.96",
        "earned": 30,
        "registered": 0,
        "standing": "Academic warning 2",
    }
    Student.objects.filter(pk=SID).update(gpa=None, status="ACTIVE")
    arabic = asked(staff, "/report/student-plan/", "ar", student_id=SID)["student"]
    assert (arabic["gpa"], arabic["standing"]) == (None, "")


@pytest.mark.parametrize(
    ("language", "names", "elective"),
    [
        (
            "en",
            ["Introduction to Computing", "Programming II", "Program Elective Course I"],
            "Introduction to Bioinformatics",
        ),
        # A course nobody has an Arabic name for keeps the one of the plan.
        ("ar", [ARABIC["CS101"], "Programming II", "Program Elective Course I"], ARABIC["CS468"]),
    ],
)
def test_the_courses_of_a_plan_are_called_as_the_reader_reads(staff, language, names, elective):
    plan = asked(staff, "/report/student-plan/", language, student_id=SID)
    courses = [course for term in plan["terms"] for course in term["courses"]]
    assert [course["course_name"] for course in courses] == names
    assert [one["course_name"] for one in courses[2]["electives"]] == [elective]
    # The plan is what it is without them.
    assert [(course["course_code"], course["status"]) for course in courses] == [
        ("CS101", "passed"),
        ("CS102", "not_taken"),
        ("CS1", "not_taken"),
    ]
