"""Every report reads the year of joining alike: as 45 or as 1445, one or several, and it refuses
what is no year. A word that is passed over would give a report on everybody."""

from __future__ import annotations

import inspect
import json
from io import BytesIO
from typing import Any

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse
from openpyxl import load_workbook

from core.models import Prerequisite, ProgrammeRequirement, Student
from core.urls import urlpatterns

pytestmark = pytest.mark.django_db


def _reports() -> list[str]:
    """The name of every address whose view reads the year."""
    views = ((one.name, inspect.unwrap(one.callback)) for one in urlpatterns)
    return [name for name, view in views if '"join_years"' in inspect.getsource(view)]


REPORTS = _reports()
ASKED = {"year": "1448", "semester": "1", "program": "CS", "course_code": "CS101"}


@pytest.fixture
def boss() -> Client:
    """One course that opens three, for two students of 1445, one of 1446 and one of 1447."""
    for code, term in (("CS101", 1), ("CS201", 2), ("CS202", 2), ("CS203", 2)):
        ProgrammeRequirement.objects.create(
            program="CS", course_code=code, course_name=code, programme_term=term, credit_hours=3
        )
        if term == 2:
            Prerequisite.objects.create(
                program="CS", course_code=code, prerequisite_course_code="CS101"
            )
    for student_id in (4500001, 4500002, 4600001, 4700001):
        Student.objects.create(student_id=student_id, name="One", program="CS", section="M")
    client = Client()
    client.force_login(User.objects.create_superuser("years-reader", password="x"))
    return client


def _told(client: Client, name: str, years: str = "") -> Any:
    """What the answer says of the students: the report or its file, without the question in it."""
    answer = client.get(reverse(name), {**ASKED, "join_years": years})
    assert answer.status_code == 200, (name, years)
    body = b"".join(answer.streaming_content) if answer.streaming else answer.content
    if body.startswith(b"PK"):
        return [list(sheet.iter_rows(values_only=True)) for sheet in load_workbook(BytesIO(body))]
    if answer["Content-Type"] == "application/json":
        return {k: v for k, v in json.loads(body).items() if k not in ("filters", "params")}
    return body


def test_the_reports_are_all_here() -> None:
    assert len(REPORTS) >= 9, REPORTS


@pytest.mark.parametrize("name", REPORTS)
def test_a_year_is_the_same_year_however_it_is_written(boss: Client, name: str) -> None:
    everybody, first, two = (_told(boss, name, years) for years in ("", "45", "45,46"))
    assert first != everybody and two not in (first, everybody)
    for years in ("1445", " 1445 ", "\u0661\u0664\u0664\u0665", "45,1445"):
        assert _told(boss, name, years) == first, years
    for years in ("1445, 1446", "45 46", "1445\u060c46"):
        assert _told(boss, name, years) == two, years


@pytest.mark.parametrize("name", REPORTS)
def test_what_is_no_year_is_refused_and_gives_no_report_on_everybody(
    boss: Client, name: str
) -> None:
    for years in ("abc", "45,x", "2024", "14.45", "-45"):
        answer = boss.get(reverse(name), {**ASKED, "join_years": years})
        assert answer.status_code == 400, years
        assert "45 or 1445" in answer.json()["error"], years
