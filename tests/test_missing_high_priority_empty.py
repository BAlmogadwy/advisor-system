"""The report on missing high-priority courses: nobody in it, and equal scores."""

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client

from core.models import Prerequisite, ProgrammeRequirement, Student
from core.services.high_priority_missing import run_missing_high_priority_report
from core.services.rbac import (
    ROLE_ADVISOR,
    ROLE_GENERAL_ADVISOR,
    ensure_role_groups,
    set_user_scope,
)

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize(
    ("role", "scope"),
    [(ROLE_GENERAL_ADVISOR, {"departments": "AI"}), (ROLE_ADVISOR, {"advisor_id": "A1"})],
)
def test_nobody_fitting_the_filters_is_an_empty_report(role: str, scope: dict) -> None:
    ensure_role_groups()
    user = User.objects.create(username="nobody-fits")
    user.groups.add(Group.objects.get(name=role))
    set_user_scope(user.id, **scope)
    client = Client()
    client.force_login(user)
    # The advisor's programmes come from their students.
    Student.objects.create(
        student_id=4450001, name="One", program="AI", section="M", advisor_id="A1"
    )

    response = client.get(
        "/report/missing-high-priority/",
        {"year": 1448, "semester": 1, "program": "AI", "section": "F"},
    )

    assert response.status_code == 200
    # ``items`` is what the page reads; without it it says the report failed.
    assert response.json()["items"] == []
    assert response.json()["count"] == 0


def test_equal_scores_are_listed_by_code() -> None:
    # Eight courses of term 1 that each open one course of term 2.
    due = [f"CS{number}" for number in range(101, 109)]
    for code in reversed(due):
        ProgrammeRequirement.objects.create(
            program="CS", course_code=code, course_name=code, programme_term=1, credit_hours=3
        )
        ProgrammeRequirement.objects.create(
            program="CS",
            course_code=f"{code}X",
            course_name="Next",
            programme_term=2,
            credit_hours=3,
        )
        Prerequisite.objects.create(
            program="CS", course_code=f"{code}X", prerequisite_course_code=code
        )
    Student.objects.create(student_id=4480001, name="One", program="CS", section="M")

    report = run_missing_high_priority_report(
        year=1448,
        semester=1,
        section=None,
        program="CS",
        join_year_prefixes=None,
        term_parity=0,
        discount="1_over_d",
        min_score=0.5,
        top_k_per_student=5,
        studying_counts_as_passed=True,
    )

    # The first five, so the cut falls inside the equal ones too.
    [row] = report["items"]
    assert [course["course_code"] for course in row["missing_this_parity"]] == due[:5]
