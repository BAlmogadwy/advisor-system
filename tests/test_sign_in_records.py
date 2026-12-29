"""Staff sign-ins and sign-outs are on the audit record; students' are not."""

from __future__ import annotations

import json
from datetime import timedelta

import pytest
from django.contrib.auth import login, logout
from django.contrib.auth.models import Group, User
from django.contrib.sessions.backends.db import SessionStore
from django.test import Client, RequestFactory
from django.urls import reverse
from django.utils import timezone

from core.models import AuditLog, RateLimitBucket
from core.services import audit, password_limits, sign_in_records, strict_limit
from core.services.rbac import (
    ROLE_ADVISOR,
    ROLE_SUPER_ADMIN,
    ensure_role_groups,
    set_user_scope,
)
from core.services.student_otp import provision_student_user

pytestmark = pytest.mark.django_db

RIGHT = "RightOne!48213"
WRONG_PASSWORD = "Nearly-RightOne!4821"
WRONG = "Invalid username, email or password."
HOME = "198.51.100.4"


@pytest.fixture(autouse=True)
def quick_hashes(settings):
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
    settings.IP_FROM_XFF = False


def _person(username: str, role: str = ROLE_ADVISOR, **more) -> User:
    ensure_role_groups()
    user = User.objects.create_user(username, password=RIGHT, **more)
    user.groups.add(Group.objects.get(name=role))
    set_user_scope(user.id, advisor_id="7", departments="AI")
    return user


def _sign_in(browser: Client, username: str, password: str = RIGHT, **more):
    form = {"username": username, "password": password, **more}
    return browser.post(reverse("login"), form, REMOTE_ADDR=HOME)


def _rows() -> list[tuple[str, str, str, str]]:
    return [
        (r.action, r.status, r.actor_username, r.actor_role)
        for r in AuditLog.objects.order_by("id")
    ]


def _everything_written() -> str:
    return json.dumps(list(AuditLog.objects.values()), default=str)


def test_sign_in_and_sign_out_each_leave_one_row() -> None:
    user = _person("record-person")
    browser = Client()
    assert _sign_in(browser, user.username).status_code == 302
    browser.post(reverse("logout"), REMOTE_ADDR=HOME)

    assert _rows() == [
        ("auth.sign_in", "success", user.username, ROLE_ADVISOR),
        ("auth.sign_out", "success", user.username, ROLE_ADVISOR),
    ]
    for row in AuditLog.objects.all():
        assert json.loads(row.details_json) == {"network_address": HOME, "user_id": user.pk}
    assert audit.validate_hash_chain()["ok"]
    assert RIGHT not in _everything_written()
    assert User.objects.get(pk=user.pk).password not in _everything_written()


def test_the_admin_door_is_recorded_once_each_way() -> None:
    """``/admin/login/`` leads to the sign-in page; ``/admin/logout/`` is Django's own."""
    user = _person("record-admin", ROLE_SUPER_ADMIN, is_staff=True, is_superuser=True)
    browser = Client()
    browser.post("/admin/login/", {"username": user.username, "password": RIGHT})
    assert _rows() == []  # that address looks at no password
    assert _sign_in(browser, user.username, next="/admin/").headers["Location"] == "/admin/"
    assert browser.post("/admin/logout/", REMOTE_ADDR=HOME).status_code == 200

    assert [row[0] for row in _rows()] == ["auth.sign_in", "auth.sign_out"]
    assert AuditLog.objects.last().endpoint == "/admin/logout/"


def test_failed_tries_name_only_accounts_that_exist() -> None:
    user = _person("record-person")
    browser = Client()
    assert WRONG in _sign_in(browser, user.username, WRONG_PASSWORD).content.decode()
    # A password typed into the name field must not reach the record.
    _sign_in(browser, "Typed-Secret!77", WRONG_PASSWORD)

    assert _rows() == [
        ("auth.sign_in_failed", "error", user.username, ROLE_ADVISOR),
        ("auth.sign_in_failed", "error", "unknown account", ""),
    ]
    known, unknown = (json.loads(r.details_json) for r in AuditLog.objects.order_by("id"))
    assert known == {"network_address": HOME, "user_id": user.pk}
    assert unknown == {"network_address": HOME}
    written = _everything_written()
    assert WRONG_PASSWORD not in written and "Typed-Secret" not in written
    assert audit.validate_hash_chain()["ok"]


def _made_up(browser: Client, first: int, many: int, network: str):
    for number in range(first, first + many):
        form = {"username": f"made-up-{number}", "password": WRONG_PASSWORD}
        response = browser.post(reverse("login"), form, REMOTE_ADDR=network)
        assert response.status_code == 200
        assert WRONG in response.content.decode()


def test_rows_for_unknown_names_are_few_per_network_and_hour(monkeypatch) -> None:
    user = _person("record-person")
    at = [timezone.now()]
    monkeypatch.setattr(strict_limit, "timezone", type("T", (), {"now": lambda self: at[0]})())
    browser = Client()

    _made_up(browser, 0, 13, HOME)
    assert len(_rows()) == 10
    _made_up(browser, 13, 1, "203.0.113.9")  # another network has its own ten
    assert len(_rows()) == 11
    # A real account is recorded as before: the sign-in limits bound those rows.
    _sign_in(browser, user.username, WRONG_PASSWORD)
    assert _rows()[-1][2] == user.username

    at[0] += timedelta(seconds=3601)
    _made_up(browser, 14, 1, HOME)
    assert len(_rows()) == 13
    assert audit.validate_hash_chain()["ok"]


def test_rows_for_unknown_names_are_few_over_all_networks(monkeypatch) -> None:
    monkeypatch.setattr(sign_in_records, "UNKNOWN_IN_ALL", 4)
    browser = Client()
    for number in range(7):
        _made_up(browser, number, 1, f"203.0.113.{number + 1}")

    assert len(_rows()) == 4


def test_the_limit_over_all_networks_is_a_hundred() -> None:
    assert (sign_in_records.UNKNOWN_PER_NETWORK, sign_in_records.UNKNOWN_IN_ALL) == (10, 100)


def test_a_count_that_cannot_be_read_writes_no_row(monkeypatch) -> None:
    def broken(*args, **kwargs):
        raise RuntimeError("no table")

    monkeypatch.setattr(sign_in_records, "take", broken)
    _made_up(Client(), 0, 1, HOME)

    assert _rows() == []


def test_students_get_no_row() -> None:
    student = provision_student_user(4400001)
    request = RequestFactory().post("/student/login/verify/")
    request.session = SessionStore()
    login(request, student, backend="django.contrib.auth.backends.ModelBackend")
    request.user = student
    logout(request)
    _sign_in(Client(), student.username, WRONG_PASSWORD)

    assert _rows() == []


@pytest.mark.parametrize("name", ["record-person", "nobody-here"])
def test_a_blocked_place_leaves_one_row_however_often_it_is_refused(name, monkeypatch) -> None:
    _person("record-person")
    at = [timezone.now()]
    for module in (strict_limit, password_limits):
        monkeypatch.setattr(module, "timezone", type("T", (), {"now": lambda self: at[0]})())
    browser = Client()

    for _ in range(8):  # five are checked, three are refused
        _sign_in(browser, name, WRONG_PASSWORD)

    actions = [row[0] for row in _rows()]
    assert actions == ["auth.sign_in_failed"] * 5 + ["auth.sign_in_blocked"]
    blocked = AuditLog.objects.last()
    assert blocked.status == "deny"
    assert blocked.actor_username == (name if name == "record-person" else "unknown account")

    # An hour later the place is open and unknown names have room again.
    at[0] += timedelta(seconds=3601)
    for _ in range(8):
        _sign_in(browser, name, WRONG_PASSWORD)
    assert [row[0] for row in _rows()].count("auth.sign_in_blocked") == 2
    assert audit.validate_hash_chain()["ok"]


def test_a_place_blocked_on_the_profile_page_is_recorded_too() -> None:
    user = _person("record-person")
    browser = Client()
    browser.force_login(user)
    for _ in range(7):
        browser.post(
            reverse("profile_change_password"),
            {"current_password": WRONG_PASSWORD, "new_password": "NewOne!90314xy"},
            content_type="application/json",
        )

    assert [row[0] for row in _rows()] == ["auth.sign_in_blocked"]


def test_a_log_that_cannot_be_written_stops_nobody(monkeypatch) -> None:
    user = _person("record-person")
    tried = []

    def broken(**row):
        tried.append(row["action"])
        raise RuntimeError("the log is full")

    monkeypatch.setattr(audit, "_append_audit_row", broken)
    browser = Client()

    assert WRONG in _sign_in(browser, user.username, WRONG_PASSWORD).content.decode()
    assert _sign_in(browser, user.username).status_code == 302
    assert browser.session["_auth_user_id"] == str(user.pk)
    assert browser.post(reverse("logout")).status_code == 302
    assert "_auth_user_id" not in browser.session
    assert tried == ["auth.sign_in_failed", "auth.sign_in", "auth.sign_out"]


@pytest.mark.parametrize("name", ["record\x00person", "record\x01person", "record\x7fperson"])
def test_a_name_with_a_control_character_is_answered_like_a_wrong_name(name) -> None:
    _person("record-person")

    response = _sign_in(Client(), name)

    assert response.status_code == 200
    assert WRONG in response.content.decode()
    # Nothing was looked up or counted: PostgreSQL refuses a null in a query.
    assert not RateLimitBucket.objects.exists()


def test_other_rows_keep_the_id_across_a_rename() -> None:
    user = _person("record-person")
    browser = Client()
    browser.force_login(user)
    browser.post(
        reverse("profile_change_username"),
        {"new_username": "record-renamed"},
        content_type="application/json",
    )

    row = AuditLog.objects.get(action="profile.change_username")
    assert json.loads(row.details_json) == {
        "actor_user_id": user.pk,
        "user_id": user.pk,
        "old": "record-person",
        "new": "record-renamed",
    }
    assert audit.validate_hash_chain()["ok"]


def test_the_dashboard_keeps_sign_ins_out_of_recent_activity() -> None:
    user = _person("record-admin", ROLE_SUPER_ADMIN)
    browser = Client()
    _sign_in(browser, user.username, WRONG_PASSWORD)
    _sign_in(browser, user.username)

    page = browser.get(reverse("dashboard"))
    assert page.context["command_center"]["recent_activity"] == []
    # The audit page still lists them, and finds one by its name.
    listed = browser.get(reverse("audit_explorer_api"), {"action": "auth.sign_in"}).json()
    assert [item["action"] for item in listed["items"]] == ["auth.sign_in"]


def test_a_row_about_another_account_names_the_actor_as_such() -> None:
    admin = _person("record-admin", ROLE_SUPER_ADMIN)
    _person("record-target")
    browser = Client()
    browser.force_login(admin)

    answer = browser.post(
        reverse("users_delete"), {"username": "record-target"}, content_type="application/json"
    )

    assert answer.status_code == 200
    row = AuditLog.objects.get(action="user.delete")
    assert json.loads(row.details_json) == {"actor_user_id": admin.pk, "username": "record-target"}


def _admitted(username: str) -> password_limits.Admission:
    request = RequestFactory().post("/login/", REMOTE_ADDR=HOME)
    return password_limits.admit(request, username)


@pytest.mark.parametrize("together", [True, False])
def test_the_try_that_fills_a_limit_writes_the_one_blocked_row(together) -> None:
    """``together``: all five are counted before any of their passwords is looked at."""
    _person("record-person")
    request = RequestFactory().post("/login/", REMOTE_ADDR=HOME)
    if together:
        for admission in [_admitted("record-person") for _ in range(5)]:
            sign_in_records.password_was_wrong(request, admission, "record-person")
    else:
        for _ in range(5):
            admission = _admitted("record-person")
            sign_in_records.password_was_wrong(request, admission, "record-person")

    assert [row[0] for row in _rows()] == ["auth.sign_in_blocked"]


def test_a_try_counted_in_between_leaves_the_row_to_itself(monkeypatch) -> None:
    """The fifth try is counted before the fourth has looked whether a limit is full."""
    _person("record-person")
    at = [timezone.now()]

    def tick(_self):
        at[0] += timedelta(seconds=1)
        return at[0]

    for module in (strict_limit, password_limits):
        monkeypatch.setattr(module, "timezone", type("T", (), {"now": tick})())
    counted = []

    def racing(key, limits, *, lock):
        answer = strict_limit.take(key, limits, lock=lock)
        counted.append(key)
        if len(counted) == 4:
            strict_limit.take(f"{lock}:the-fifth", limits, lock=lock)
        return answer

    monkeypatch.setattr(password_limits, "take", racing)

    assert [_admitted("record-person").fills_limit for _ in range(4)] == [False] * 4
