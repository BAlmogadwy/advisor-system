"""Odd input gets an answer, not an error page."""

import json

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client

from core.models import Student
from core.services.rbac import ROLE_SUPER_ADMIN, ensure_role_groups

pytestmark = pytest.mark.django_db


@pytest.fixture
def client() -> Client:
    ensure_role_groups()
    user = User.objects.create(username="odd-input")
    user.groups.add(Group.objects.get(name=ROLE_SUPER_ADMIN))
    signed_in = Client()
    signed_in.force_login(user)
    return signed_in


@pytest.mark.parametrize(
    "path",
    [
        "/export/aggregate.xlsx",
        "/export/aggregate.csv",
        "/report/summary/",
        "/export/course-eligibility.csv",
        "/export/recommendation-debug.xlsx",
        "/export/conflict-matrix.xlsx",
        "/export/missing-high-priority.xlsx",
        "/export/prerequisites.xlsx",
    ],
)
@pytest.mark.parametrize("name", ["program", "section"])
def test_a_control_character_in_a_report_filter_is_refused(client, path, name) -> None:
    Student.objects.create(student_id=4450001, name="One", program="AI", section="M")
    for character in ("\x00", "\x07"):
        query = {"year": 1448, "semester": 1, "course_code": "CS111", name: f"AI{character}"}

        response = client.get(path, query)

        assert response.status_code == 400
        assert name in response.json()["error"]


@pytest.mark.parametrize("number", [str(2**63), "9" * 40, "7" * 5000])
def test_a_number_too_big_for_the_database_is_not_found(client, number) -> None:
    Student.objects.create(student_id=4450001, name="One", program="AI")
    body = json.dumps({"student_ids": f"4450001 {number}"})

    response = client.post(
        "/ops/group-availability/compute/", data=body, content_type="application/json"
    )

    assert response.status_code == 200
    expected = [] if len(number) > 100 else [int(number)]
    assert response.json()["not_found"] == expected
    export = client.post(
        "/ops/group-availability/export.xlsx", data=body, content_type="application/json"
    )
    assert export.status_code == 200


@pytest.mark.parametrize("value", [2**63, -(2**70), 1e999])
def test_a_huge_number_in_a_list_is_answered(client, value) -> None:
    body = json.dumps({"student_ids": [value, 4450001]})

    response = client.post(
        "/ops/group-availability/compute/", data=body, content_type="application/json"
    )

    assert response.status_code == 200


REPORT_ADDRESSES = [
    "/report/summary/",
    "/export/student.csv",
    "/export/aggregate.csv",
    "/export/aggregate.xlsx",
    "/report/student-plan/",
    "/export/student-plan.csv",
    "/report/prerequisites/",
    "/export/prerequisites.xlsx",
    "/report/program-plan/",
    "/report/recommendation-debug/",
    "/report/conflict-matrix/",
    "/export/conflict-matrix.xlsx",
    "/report/course-eligibility/",
    "/export/recommendation-debug.csv",
    "/export/recommendation-debug.xlsx",
    "/export/course-eligibility.csv",
    "/report/missing-high-priority/",
    "/export/students-by-advisor.csv",
    "/export/missing-high-priority.xlsx",
]
FILTERS = {
    "student_id": "4450001",
    "year": "1448",
    "semester": "1",
    "program": "AI",
    "section": "M",
    "course_code": "CS111",
    "join_years": "44",
    "mode": "strict",
    "eligibility_mode": "strict",
    "advisor_id": "A1",
}


@pytest.mark.parametrize("path", REPORT_ADDRESSES)
@pytest.mark.parametrize("end", ["\t", "\r\n", "\x0b"])
def test_a_pasted_tab_or_line_break_at_the_end_of_a_value_changes_nothing(
    client, path: str, end: str
) -> None:
    Student.objects.create(
        student_id=4450001, name="One", program="AI", section="M", advisor_id="A1"
    )
    plain = client.get(path, FILTERS)
    assert plain.status_code < 500

    for name, value in FILTERS.items():
        pasted = client.get(path, {**FILTERS, name: f"{end}{value}{end}"})

        assert pasted.status_code == plain.status_code, name
        assert pasted.get("Content-Disposition") == plain.get("Content-Disposition"), name
