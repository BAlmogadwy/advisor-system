"""What the profile page accepts and answers, and what the audit export writes."""

from __future__ import annotations

import csv
import io

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client
from django.urls import reverse

from core.models import AuditLog
from core.services.audit import export_audit_logs_csv, query_audit_logs, record_audit_event
from core.services.rbac import ROLE_ADVISOR, ensure_role_groups

pytestmark = pytest.mark.django_db

RIGHT = "RightOne!48213"


def _signed_in(username: str = "input-person", language: str = "en") -> tuple[Client, User]:
    ensure_role_groups()
    user = User.objects.create_user(username, password=RIGHT)
    user.groups.add(Group.objects.get(name=ROLE_ADVISOR))
    browser = Client(HTTP_ACCEPT_LANGUAGE=language)
    browser.force_login(user)
    return browser, user


def _rename(browser: Client, name: str):
    url = reverse("profile_change_username")
    return browser.post(url, {"new_username": name}, content_type="application/json")


@pytest.mark.parametrize(
    "name", ["=1+1", "two words", "a\x00b", "line\nbreak", "x" * 151, "\ud800name"]
)
def test_a_new_username_follows_djangos_rule(name) -> None:
    browser, user = _signed_in()

    response = _rename(browser, name)

    assert response.status_code == 400
    assert "@ . + - _" in response.json()["error"]
    assert User.objects.get(pk=user.pk).username == "input-person"
    assert not AuditLog.objects.exists()


def test_the_rule_is_said_in_arabic_on_the_arabic_page() -> None:
    browser, _ = _signed_in(language="ar")

    assert "اسم المستخدم" in _rename(browser, "=1+1").json()["error"]


@pytest.mark.parametrize("name", ["اسم.جديد", "new_name@dept+1", "²"])
def test_allowed_names_are_taken(name) -> None:
    browser, user = _signed_in()

    assert _rename(browser, name).status_code == 200
    assert User.objects.get(pk=user.pk).username == name


def test_an_account_keeps_a_name_the_rule_would_refuse_today() -> None:
    browser, _ = _signed_in("Dr. Old Name")

    assert _rename(browser, "Dr. Old Name").status_code == 200


def test_the_export_keeps_formulas_as_text() -> None:
    for start in ("=", "+", "-", "@", "\t", "\r"):
        record_audit_event(
            actor_username=f"{start}1+1",
            actor_role="ADVISOR",
            action="test.export",
            endpoint="/x",
            method="POST",
            status="success",
            error_text="=HYPERLINK()",
        )

    rows = list(csv.reader(io.StringIO(export_audit_logs_csv(query_audit_logs()), newline="")))[1:]

    assert sorted(row[2] for row in rows) == sorted(f"'{s}1+1" for s in "=+-@\t\r")
    assert {row[10] for row in rows} == {"'=HYPERLINK()"}
    assert all(row[0].isdigit() and row[4] == "test.export" for row in rows)


@pytest.mark.parametrize(
    ("current", "new"),
    [
        ("", ""),
        ("Wrong-One!1", "NewOne!90314xy"),
        (RIGHT, RIGHT),
        (RIGHT, "abc"),
        (RIGHT, "password123"),
        (RIGHT, "73920184650"),
        (RIGHT, "input-person"),
    ],
)
def test_every_refusal_of_a_password_change_is_in_arabic_on_the_arabic_page(current, new) -> None:
    browser, _ = _signed_in(language="ar")

    response = browser.post(
        reverse("profile_change_password"),
        {"current_password": current, "new_password": new},
        content_type="application/json",
    )

    error = response.json()["error"]
    assert response.status_code == 400
    # Arabic letters and no English word.
    assert any("؀" <= letter <= "ۿ" for letter in error)
    assert not any(letter.isascii() and letter.isalpha() for letter in error), ascii(error)


@pytest.mark.parametrize("body", ["[1]", '"x"', "5", "null", "{not json"])
@pytest.mark.parametrize("address", ["profile_change_username", "profile_change_password"])
def test_a_body_that_is_no_object_is_answered_like_unreadable_json(address, body) -> None:
    browser, _ = _signed_in()

    response = browser.post(reverse(address), body, content_type="application/json")

    assert (response.status_code, response.json()) == (400, {"error": "Invalid JSON"})


@pytest.mark.parametrize(
    ("current", "new"), [("\ud800", "NewOne!90314xy"), (RIGHT, "NewOne!\ud800314xy")]
)
def test_half_a_character_pair_in_a_password_is_refused(current, new) -> None:
    browser, user = _signed_in()

    response = browser.post(
        reverse("profile_change_password"),
        {"current_password": current, "new_password": new},
        content_type="application/json",
    )

    assert response.status_code == 400
    assert "cannot be used" in response.json()["error"]
    assert User.objects.get(pk=user.pk).check_password(RIGHT)


DEEP = "[" * 100_000


@pytest.mark.parametrize(
    ("address", "body"),
    [
        ("profile_change_username", '{"new_username": null}'),
        ("profile_change_username", '{"new_username": 12}'),
        ("profile_change_username", '{"new_username": ["a"]}'),
        ("profile_change_username", DEEP),
        ("profile_change_username", '{"new_username": ' + "1" * 5000 + "}"),
        ("profile_change_password", '{"current_password": null, "new_password": "NewOne!90314xy"}'),
        ("profile_change_password", f'{{"current_password": "{RIGHT}", "new_password": null}}'),
        ("profile_change_password", f'{{"current_password": "{RIGHT}", "new_password": 73920184}}'),
        ("profile_change_password", DEEP),
    ],
    # Short names: pytest puts a test's name into an environment variable, which has a limit.
    ids=[
        "name-null",
        "name-number",
        "name-list",
        "name-deep",
        "name-huge-number",
        "current-null",
        "new-null",
        "new-number",
        "password-deep",
    ],
)
def test_only_texts_are_taken_and_a_body_too_deep_is_unreadable(address, body) -> None:
    browser, user = _signed_in()

    response = browser.post(reverse(address), body, content_type="application/json")

    assert (response.status_code, response.json()) == (400, {"error": "Invalid JSON"})
    user.refresh_from_db()
    assert user.username == "input-person"
    assert user.check_password(RIGHT)


@pytest.mark.parametrize("language", ["en", "ar"])
def test_the_sign_at_the_name_says_which_characters_are_allowed(language) -> None:
    browser, _ = _signed_in(language=language)

    page = browser.get(reverse("profile_page")).content.decode()

    words = page.split('<span id="pfUsernameAbout" hidden>', 1)[1].split("</span>", 1)[0]
    assert "@ . + - _" in words
