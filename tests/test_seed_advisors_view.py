"""The dashboard's Seed Advisors button: a preview first, then a confirm with a typed password.

Until 2026-12-04 the button ran the seed at once. There was no preview, and with
no SEED_ADVISOR_PASSWORD set (true locally and in production) the command made
up a random first password, printed into an output box that ``d-none`` kept
hidden. Now:

- the preview is the seed's dry run and writes nothing;
- the confirm sends the preview's fingerprint back, and a seed that is no longer
  the one previewed is refused, writing nothing;
- new accounts get the shared first password typed twice on the page, checked
  against the password rules before anything is written, and never a made-up one;
- that password shows up in no response, audit row, log line or error report.
"""

from __future__ import annotations

import json
import logging
import sys

import pytest
from django.contrib.auth.models import Group, User
from django.core import mail
from django.core.signals import got_request_exception
from django.test import Client
from django.views.debug import ExceptionReporter

from core.management.commands import seed_advisors as seed_command
from core.models import AcademicAdvisor, AuditLog, Student, UserScope
from core.services.rbac import (
    ROLE_ADVISOR,
    ROLE_GENERAL_ADVISOR,
    ROLE_SUPER_ADMIN,
    ensure_role_groups,
    set_user_scope,
)

pytestmark = pytest.mark.django_db

PREVIEW_URL = "/ops/advisors/seed/preview/"
SEED_URL = "/ops/advisors/seed/"
FIRST_PASSWORD = "Typed-First-9241!"
HARBI = "محمد عبدالله حمدي الحربي"
SAADI = "محمد عبدالله ضيف الله الصاعدي"


@pytest.fixture(autouse=True)
def _fast_test_passwords(settings):
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


def _student(student_id: int, advisor: str, program: str = "AI") -> Student:
    return Student.objects.create(
        student_id=student_id,
        registration_no=str(student_id),
        name="Seed Student",
        nationality="Saudi",
        status="Active",
        gpa=3.0,
        total_registered_credits=30,
        total_earned_credits=30,
        current_registered_credits=15,
        program=program,
        section="M",
        advisor_id=advisor,
    )


def _signed_in(role: str = ROLE_SUPER_ADMIN, **client_options: object) -> Client:
    ensure_role_groups()
    user = User.objects.create_user(username=f"seed-button-{role.lower()}")
    user.groups.add(Group.objects.get(name=role))
    client = Client(**client_options)
    client.force_login(user)
    return client


def _state() -> tuple:
    """Everything a seed writes: users, their groups and scopes, advisor rows, students."""
    return (
        sorted(User.objects.values_list("username", "password")),
        sorted(User.groups.through.objects.values_list("user_id", "group_id")),
        sorted(
            UserScope.objects.values_list(
                "user_id", "advisor_id", "departments", "password_change_required"
            )
        ),
        sorted(
            AcademicAdvisor.objects.values_list("advisor_id", "full_name", "email", "department")
        ),
        sorted(Student.objects.values_list("student_id", "advisor_id")),
    )


def _advisor_accounts() -> list[User]:
    return list(User.objects.filter(groups__name=ROLE_ADVISOR).order_by("username"))


def _preview(client: Client) -> dict:
    response = client.post(PREVIEW_URL)
    assert response.status_code == 200, response.content
    return response.json()


def _confirm(client: Client, fingerprint: object, password: object = "", again: object = None):
    body = {
        "fingerprint": fingerprint,
        "password": password,
        "password_again": password if again is None else again,
    }
    return client.post(SEED_URL, data=json.dumps(body), content_type="application/json")


def _two_new_advisors() -> None:
    _student(4100001, HARBI)
    _student(4100002, SAADI, program="DS")
    _student(4100003, "null")


def test_the_preview_is_a_dry_run_that_writes_nothing() -> None:
    _two_new_advisors()
    client = _signed_in()
    before = _state()

    preview = _preview(client)

    assert _state() == before
    assert preview["ok"] is True
    assert preview["new_accounts"] == 2
    assert len(preview["fingerprint"]) == 64
    assert "Dry run -- no changes made." in preview["output"]
    assert "2 new account(s)" in preview["output"]
    assert "Generated random password" not in preview["output"]


def test_the_confirm_runs_the_previewed_seed_with_the_typed_password(caplog) -> None:
    _two_new_advisors()
    client = _signed_in()
    caplog.set_level(logging.DEBUG)
    preview = _preview(client)

    response = _confirm(client, preview["fingerprint"], FIRST_PASSWORD)

    assert response.status_code == 200, response.content
    output = response.json()["output"]
    accounts = _advisor_accounts()
    assert len(accounts) == 2
    for user in accounts:
        assert user.check_password(FIRST_PASSWORD)
        assert user.username in preview["output"]  # the sign-in the preview named
        assert UserScope.objects.get(user=user).password_change_required
    harbi = AcademicAdvisor.objects.get(full_name=HARBI)
    assert Student.objects.get(student_id=4100001).advisor_id == harbi.advisor_id
    assert Student.objects.get(student_id=4100003).advisor_id == "null"
    assert "Done: 2 advisor account(s) created" in output
    assert "Generated random password" not in output
    # The typed password went into the two hashes and nowhere else.
    assert FIRST_PASSWORD not in response.content.decode("utf-8")
    for row in AuditLog.objects.values_list("details_json", "error_text"):
        assert FIRST_PASSWORD not in " ".join(row)
    assert all(FIRST_PASSWORD not in record.getMessage() for record in caplog.records)
    assert AuditLog.objects.filter(action="advisor.seed", status="ok").count() == 1


def test_the_old_buttons_empty_request_changes_nothing() -> None:
    _two_new_advisors()
    client = _signed_in()
    before = _state()

    # The old button's request: a POST with no body at all.
    empty = client.post(SEED_URL, data=b"", content_type="application/json")
    not_a_fingerprint = _confirm(client, "abc", FIRST_PASSWORD)
    upper_case = _confirm(client, "A" * 64, FIRST_PASSWORD)
    too_long = _confirm(client, "a" * 65, FIRST_PASSWORD)

    for response in (empty, not_a_fingerprint, upper_case, too_long):
        assert response.status_code == 400
        assert response.json()["error"] == "Preview the seed first. Nothing was changed."
    assert _state() == before


def test_two_different_passwords_change_nothing() -> None:
    _two_new_advisors()
    client = _signed_in()
    fingerprint = _preview(client)["fingerprint"]
    before = _state()

    response = _confirm(client, fingerprint, FIRST_PASSWORD, again=FIRST_PASSWORD + "x")

    assert response.status_code == 400
    assert response.json()["error"] == "The two passwords differ. Nothing was changed."
    assert _state() == before


def test_a_password_that_is_not_text_changes_nothing() -> None:
    _two_new_advisors()
    client = _signed_in()
    fingerprint = _preview(client)["fingerprint"]
    before = _state()

    response = _confirm(client, fingerprint, 12345678, again=12345678)

    assert response.status_code == 400
    assert response.json()["error"] == "The password must be text. Nothing was changed."
    assert _state() == before


def test_a_password_the_rules_refuse_changes_nothing() -> None:
    _two_new_advisors()
    client = _signed_in()
    fingerprint = _preview(client)["fingerprint"]
    before = _state()

    response = _confirm(client, fingerprint, "12345678")

    assert response.status_code == 400
    assert "breaks the password rules" in response.json()["error"]
    assert "12345678" not in response.content.decode("utf-8")
    assert _state() == before


def test_new_accounts_never_get_a_made_up_password(monkeypatch: pytest.MonkeyPatch) -> None:
    _two_new_advisors()
    client = _signed_in()
    fingerprint = _preview(client)["fingerprint"]
    # Not even the deployment's own first password: the page must send one.
    monkeypatch.setenv("SEED_ADVISOR_PASSWORD", FIRST_PASSWORD)
    before = _state()

    response = _confirm(client, fingerprint, "")

    assert response.status_code == 400
    assert response.json()["error"] == (
        "Type the shared first password for the new advisor accounts. Nothing was changed."
    )
    assert _state() == before


def test_a_stale_preview_is_refused_and_changes_nothing() -> None:
    _two_new_advisors()
    client = _signed_in()
    old = _preview(client)["fingerprint"]
    # A scrape lands between the preview and the confirm: a third advisor appears.
    _student(4100004, "سارة خالد محسن الجيار", program="IS")
    before = _state()

    response = _confirm(client, old, FIRST_PASSWORD)

    assert response.status_code == 409
    assert "changed after the preview" in response.json()["error"]
    assert _state() == before
    # Previewing again shows the third advisor, and that seed goes through.
    fresh = _preview(client)
    assert fresh["fingerprint"] != old and fresh["new_accounts"] == 3
    assert _confirm(client, fresh["fingerprint"], FIRST_PASSWORD).status_code == 200
    assert len(_advisor_accounts()) == 3


def test_a_preview_with_nothing_to_do_has_no_fingerprint_and_cannot_be_confirmed() -> None:
    _two_new_advisors()
    client = _signed_in()
    first = _preview(client)
    assert _confirm(client, first["fingerprint"], FIRST_PASSWORD).status_code == 200
    before = _state()

    again = _preview(client)
    response = _confirm(client, first["fingerprint"], FIRST_PASSWORD)

    assert again["fingerprint"] is None and again["new_accounts"] == 0
    assert "Nothing to do." in again["output"]
    assert response.status_code == 409
    assert _state() == before


def test_a_seed_without_new_sign_ins_needs_no_password() -> None:
    # The advisor's row and sign-in exist; the scraper stored the name on a new student.
    ensure_role_groups()
    AcademicAdvisor.objects.create(
        advisor_id="7", full_name=HARBI, email="harbi@uni.example", department="AI"
    )
    _student(4100001, "7")
    _student(4100002, HARBI)
    advisor = User.objects.create_user(username="harbi", password="Own-Password-551!")
    advisor.groups.add(Group.objects.get(name=ROLE_ADVISOR))
    set_user_scope(advisor.id, advisor_id="7", departments="AI")
    client = _signed_in()
    preview = _preview(client)
    users_before = sorted(User.objects.values_list("username", "password"))

    response = _confirm(client, preview["fingerprint"])

    assert preview["new_accounts"] == 0 and preview["fingerprint"]
    assert response.status_code == 200, response.content
    assert Student.objects.get(student_id=4100002).advisor_id == "7"
    assert sorted(User.objects.values_list("username", "password")) == users_before
    assert "Generated random password" not in response.json()["output"]


@pytest.mark.parametrize("role", [ROLE_GENERAL_ADVISOR, ROLE_ADVISOR])
def test_only_a_super_admin_can_preview_or_seed(role: str) -> None:
    _two_new_advisors()
    admin = _signed_in()
    fingerprint = _preview(admin)["fingerprint"]
    client = _signed_in(role)
    before = _state()

    assert client.post(PREVIEW_URL).status_code == 403
    assert _confirm(client, fingerprint, FIRST_PASSWORD).status_code == 403
    assert Client().post(PREVIEW_URL).status_code == 401
    assert _confirm(Client(), fingerprint, FIRST_PASSWORD).status_code == 401
    assert _state() == before


def test_both_steps_refuse_get() -> None:
    client = _signed_in()

    assert client.get(PREVIEW_URL).status_code == 405
    assert client.get(SEED_URL).status_code == 405


def test_an_error_report_never_shows_the_typed_password(monkeypatch: pytest.MonkeyPatch) -> None:
    """A failure that escapes the view is reported with every frame's variables
    (Django's HTML report, as an admin e-mail with include_html or an error
    tracker would send it). The typed password must not be among them."""
    _two_new_advisors()
    client = _signed_in(raise_request_exception=False)
    fingerprint = _preview(client)["fingerprint"]

    def broken_account(*args: object) -> None:
        raise RuntimeError("the database went away")

    def broken_audit(*args: object, **kwargs: object) -> None:
        raise RuntimeError("the audit store went away too")

    monkeypatch.setattr(seed_command.Command, "_create_account", staticmethod(broken_account))
    monkeypatch.setattr("core.advisor_views.log_audit_event", broken_audit)
    reports: list[str] = []

    def report(sender: object, request: object, **kwargs: object) -> None:
        reporter = ExceptionReporter(request, *sys.exc_info())
        reports.append(reporter.get_traceback_html() + reporter.get_traceback_text())

    got_request_exception.connect(report)
    try:
        response = _confirm(client, fingerprint, FIRST_PASSWORD)
    finally:
        got_request_exception.disconnect(report)

    assert response.status_code == 500
    assert len(reports) == 1
    # The report does cover the seed's own frames, and shows their variables.
    assert "the database went away" in reports[0]
    assert "broken_account" in reports[0] and "Local vars" in reports[0]
    assert FIRST_PASSWORD not in reports[0]
    assert all(FIRST_PASSWORD not in message.body for message in mail.outbox)
    assert not _advisor_accounts()
