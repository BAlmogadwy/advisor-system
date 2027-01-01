import re

import pytest
from django.contrib.auth.models import User
from django.test.client import Client

from core.models import Student
from core.services.academic_settings import save_defaults
from core.services.rbac import (
    ROLE_SUPER_ADMIN,
    ensure_role_groups,
    ensure_scope_schema,
    set_user_scope,
)

pytestmark = pytest.mark.django_db


def _login_as_admin(client: Client) -> None:
    """Create a SUPER_ADMIN user so scope checks pass."""
    ensure_role_groups()
    ensure_scope_schema()
    user, _ = User.objects.get_or_create(username="test-user")
    from django.contrib.auth.models import Group

    user.groups.clear()
    user.groups.add(Group.objects.get(name=ROLE_SUPER_ADMIN))
    set_user_scope(user.id, advisor_id="", departments="")
    client.force_login(user)


def _ensure_student() -> None:
    """Create a minimal Student record for the test student_id."""
    Student.objects.get_or_create(
        student_id=12345,
        defaults={"name": "Test Student", "program": "CS", "status": "active"},
    )


def test_recommend_endpoint_requires_params(client: Client) -> None:
    _login_as_admin(client)
    _ensure_student()
    response = client.get("/recommend/12345/")
    assert response.status_code == 400
    assert "error" in response.json()


def test_recommend_endpoint_valid_request_defaults_to_strict(
    client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    _login_as_admin(client)
    _ensure_student()
    received: dict[str, object] = {}

    def fake_recommend(
        student_id: int,
        current_academic_year: int,
        current_semester: int,
        *,
        strict_passed_only: bool,
    ) -> list[str]:
        received.update(
            student_id=student_id,
            year=current_academic_year,
            semester=current_semester,
            strict_passed_only=strict_passed_only,
        )
        return []

    monkeypatch.setattr("core.api_views.recommend_next_courses", fake_recommend)
    response = client.get("/recommend/12345/?year=1448&semester=0")
    assert response.status_code == 200
    body = response.json()
    assert body["student_id"] == 12345
    assert body["current_academic_year"] == 1448
    assert body["current_semester"] == 0
    assert body["mode"] == "strict"
    assert received["strict_passed_only"] is True
    assert isinstance(body["recommendations"], list)
    assert body["count"] == len(body["recommendations"])


def test_recommend_endpoint_relaxed_mode_is_explicit_opt_in(
    client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    _login_as_admin(client)
    _ensure_student()
    received: dict[str, object] = {}

    def fake_recommend(
        student_id: int,
        current_academic_year: int,
        current_semester: int,
        *,
        strict_passed_only: bool,
    ) -> list[str]:
        received["strict_passed_only"] = strict_passed_only
        return ["CS101"]

    monkeypatch.setattr("core.api_views.recommend_next_courses", fake_recommend)
    response = client.get("/recommend/12345/?year=1448&semester=1&mode=relaxed")

    assert response.status_code == 200
    assert response.json()["mode"] == "relaxed"
    assert response.json()["recommendations"] == ["CS101"]
    assert received["strict_passed_only"] is False


def _starts_with(html: str, choice: str) -> str:
    """What opens a course, as that choice of the page starts."""
    options = html.split(f'id="{choice}"')[1].split("</span>")[0]
    (chosen,) = re.findall(r'value="(\w+)"[^>]* checked', options)
    return chosen


@pytest.mark.parametrize(
    ("mode_query", "expected_mode", "expected_strict"),
    [
        ("", "strict", True),
        ("&mode=relaxed", "relaxed", False),
        ("&mode=unknown", "strict", True),
    ],
)
def test_dashboard_mode_defaults_strict_and_is_the_one_the_address_asks_for(
    client: Client,
    monkeypatch: pytest.MonkeyPatch,
    mode_query: str,
    expected_mode: str,
    expected_strict: bool,
) -> None:
    _login_as_admin(client)
    _ensure_student()
    received: dict[str, object] = {}

    def fake_recommend(
        student_id: int,
        current_academic_year: int,
        current_semester: int,
        *,
        strict_passed_only: bool,
    ) -> list[str]:
        received["strict_passed_only"] = strict_passed_only
        return ["CS101"]

    monkeypatch.setattr("core.views.recommend_next_courses", fake_recommend)
    response = client.get(f"/?student_id=12345&year=1448&semester=1{mode_query}")

    assert response.status_code == 200
    assert response.context["recommendation_mode"] == expected_mode
    assert received["strict_passed_only"] is expected_strict
    # The links to the files follow this choice (OneStudentTests, in the browser).
    assert _starts_with(response.content.decode("utf-8"), "sdMode") == expected_mode


def test_for_a_later_term_the_pages_start_with_what_is_being_studied(client: Client) -> None:
    """What is studied now is done when the next term starts. Whoever chooses, has it."""
    _login_as_admin(client)
    _ensure_student()

    def start(query: str = "") -> list[str]:
        """The mode the student's page has, and the mode the batch starts with."""
        page = client.get(f"/{query}")
        html = page.content.decode()
        assert _starts_with(html, "sdMode") == page.context["recommendation_mode"]
        return [_starts_with(html, "sdMode"), _starts_with(html, "batchMode")]

    assert start() == ["strict", "strict"]
    save_defaults(1448, 2, 1448, 1)
    assert start() == ["relaxed", "relaxed"]
    assert start("?mode=strict") == ["strict", "relaxed"]
    assert start("?mode=unknown") == ["strict", "relaxed"]
    assert start("?year=1448&semester=1") == ["strict", "strict"]
    save_defaults(1448, 2, 1448, 2)
    assert start() == ["strict", "strict"]


def test_recommend_endpoint_requires_auth(client: Client) -> None:
    """Unauthenticated requests should redirect to login."""
    response = client.get("/recommend/12345/")
    assert response.status_code == 302
