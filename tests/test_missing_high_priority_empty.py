"""Nobody fitting the filters is an ordinary answer: an empty list."""

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client

from core.models import Student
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
