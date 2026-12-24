"""A role that sees only some students is told the same for a number that is not
theirs and for a number that nobody has."""

import json

import pytest
from django.contrib.auth.models import Group, User
from django.test import RequestFactory

from core.models import Student
from core.services.policy import require_student_scope
from core.services.rbac import (
    ROLE_ADVISOR,
    ROLE_GENERAL_ADVISOR,
    ROLE_STUDENT,
    ROLE_SUPER_ADMIN,
    ensure_role_groups,
    set_user_scope,
)

pytestmark = pytest.mark.django_db

MINE, THEIRS, NOBODY = 9001, 9002, 9999


def _request(role: str, **scope: object):
    ensure_role_groups()
    user = User.objects.create(username=f"one-answer-{role}")
    user.groups.add(Group.objects.get(name=role))
    set_user_scope(user.id, **scope)
    request = RequestFactory().get("/")
    request.user = user
    return request


def _answer(request, student_id: int) -> tuple[int, str]:
    response = require_student_scope(request, student_id)
    assert response is not None
    body = json.dumps(json.loads(response.content), sort_keys=True)
    # The number that was asked for is the one thing that may differ.
    return response.status_code, body.replace(str(student_id), "N")


@pytest.fixture(autouse=True)
def students() -> None:
    Student.objects.create(student_id=MINE, name="One", program="AI", advisor_id="A1")
    Student.objects.create(student_id=THEIRS, name="Two", program="CS", advisor_id="A2")


@pytest.mark.parametrize(
    ("role", "scope"),
    [
        (ROLE_ADVISOR, {"advisor_id": "A1"}),
        (ROLE_ADVISOR, {}),
        (ROLE_GENERAL_ADVISOR, {"departments": "AI"}),
        (ROLE_GENERAL_ADVISOR, {}),
        (ROLE_STUDENT, {"student_id": MINE}),
    ],
)
def test_another_number_and_an_unused_number_answer_alike(role: str, scope: dict) -> None:
    request = _request(role, **scope)

    theirs = _answer(request, THEIRS)

    assert theirs[0] == 403
    assert _answer(request, NOBODY) == theirs


def test_own_students_are_still_allowed_and_an_administrator_still_sees_404() -> None:
    assert require_student_scope(_request(ROLE_ADVISOR, advisor_id="A1"), MINE) is None
    assert require_student_scope(_request(ROLE_GENERAL_ADVISOR, departments="AI"), MINE) is None
    assert _answer(_request(ROLE_SUPER_ADMIN), NOBODY)[0] == 404


def test_a_student_whose_own_record_is_gone_is_told_so() -> None:
    assert _answer(_request(ROLE_STUDENT, student_id=NOBODY), NOBODY)[0] == 404
