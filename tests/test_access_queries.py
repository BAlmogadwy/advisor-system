"""What the roles cost: a page may ask the database at most two questions more than
the older single role did, and no more for a person with many roles."""

from __future__ import annotations

import pytest
from django.contrib.auth.models import Group, User
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from core import authz
from core.models import TimetableScenario, UserScope
from core.services.rbac import ensure_role_groups
from tests.access_kit import (
    college,
    department,
    exam_run,
    keep_superuser,
    lesson,
    person,
    role,
    student,
    timetable,
)

pytestmark = pytest.mark.django_db

MAN = 4490001
#: Address, its number (a timetable, a student) if it takes one, and the question.
PAGES = [
    ("dashboard", None, {}),
    ("timetable_workspace_page", None, {}),
    ("tw_scenarios_list", None, {}),
    ("tw_scenario_detail", "timetable", {}),
    ("tw_scenario_budget", "timetable", {}),
    ("term_setup_page", None, {}),
    ("section_plan_page", None, {}),
    ("instructors_list", None, {}),
    ("course_assignments", None, {"department": "IS", "section": "M"}),
    ("advisor_portfolio_page", None, {}),
    ("report_summary", None, {"year": 1448, "semester": 1, "program": "IS"}),
    ("recommend", "student", {"year": 1448, "semester": 1}),
    ("staff_timetable_requests", None, {}),
    ("staff_timetable_requests", None, {"view": "course", "tab": "open"}),
    ("timetable_request_demand", None, {}),
    ("staff_timetable_feedback_queue", None, {}),
    ("advisor_inbox", None, {}),
    ("profile_page", None, {}),
]


@pytest.fixture(autouse=True)
def is_department(settings):
    settings.TIMETABLE_FEEDBACK_ENABLED = True
    settings.TIMETABLE_REQUESTS_ENABLED = True
    settings.STUDENT_ADVISOR_V2_ENABLED = True
    keep_superuser()
    student(MAN, "IS", "M")
    lesson(timetable("IS men", ["IS"]), "IS201")
    exam_run("Final", ["IS"], ["M"])


def questions(user: User, name: str, number: str | None, asked: dict) -> int:
    client = Client()
    client.force_login(user)
    numbers = {"timetable": TimetableScenario.objects.get().pk, "student": MAN}
    url = reverse(name, args=[numbers[number]] if number else [])
    authz._rate_buckets.clear()
    client.get(url, asked)  # whatever is kept in memory is there for both
    authz._rate_buckets.clear()
    with CaptureQueriesContext(
        connection,
    ) as seen:
        answer = client.get(url, asked)
    assert answer.status_code == 200, (user.username, name, answer.content[:200])
    return len(seen)


@pytest.mark.parametrize("name, number, asked", PAGES, ids=["-".join([x[0], *x[2]]) for x in PAGES])
def test_a_page_asks_at_most_two_questions_more(settings, name, number, asked):
    ensure_role_groups()
    before = User.objects.create_user("former.head")
    before.groups.add(Group.objects.get(name="GENERAL_ACADEMIC_ADVISOR"))
    UserScope.objects.update_or_create(user=before, defaults={"departments": "IS,IS2"})
    then = questions(before, name, number, asked)

    settings.ACCESS_ROLES_ENABLED = True
    now = questions(person("head.is", role("head", department("IS"))), name, number, asked)
    many = person(
        "many",
        role("head", department("IS")),
        role("general_advisor", department("CS"), department("AIDS")),
        role("exam_committee", college()),
        role("timetable_committee", department("COE", "M")),
        role("advisor"),
        advisor_id="9001",
    )
    assert max(now, questions(many, name, number, asked)) <= then + 2
