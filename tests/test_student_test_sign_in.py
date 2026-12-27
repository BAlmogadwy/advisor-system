"""A named superuser opens the student pages as any student, without an emailed code."""

from __future__ import annotations

import pytest
from django.contrib.auth.models import Group, User
from django.core import mail
from django.test import Client
from django.urls import reverse

from core.models import Student, StudentLoginOTP
from core.services.rbac import ROLE_ADVISOR, ROLE_STUDENT, ensure_role_groups, get_user_scope
from core.services.student_otp import (
    STUDENT_AUTHENTICATED_AT_SESSION_KEY,
    provision_student_user,
)
from tests.access_kit import person, role

pytestmark = pytest.mark.django_db

URL = "/ops/open-as-student/"
FIRST, SECOND = 4901234, 4901235
PASSWORD = "a-test-password-1"  # noqa: S105


@pytest.fixture(autouse=True, params=[True, False], ids=["roles-on", "roles-off"])
def _world(request, settings):
    settings.ACCESS_ROLES_ENABLED = request.param
    settings.STUDENT_TEST_SIGN_IN_USERS = frozenset({"tester"})
    for number in (FIRST, SECOND):
        Student.objects.create(student_id=number, name=f"S {number}", program="AI", section="M")


@pytest.fixture
def tester() -> User:
    return User.objects.create_superuser(username="tester", password=PASSWORD, email="")


def _signed_in(user: User) -> Client:
    client = Client()
    client.force_login(user)
    return client


def _user_of(client: Client) -> User:
    return User.objects.get(pk=client.session["_auth_user_id"])


def _open(client: Client, number: object):
    return client.post(URL, {"student_id": number})


def test_the_tester_becomes_the_student_and_no_code_is_sent(tester):
    client = _signed_in(tester)
    assert client.get(URL).status_code == 200
    answer = _open(client, FIRST)
    assert (answer.status_code, answer.url) == (302, reverse("student_home"))
    user = _user_of(client)
    scope = get_user_scope(user)
    assert (scope["role"], scope["student_id"]) == (ROLE_STUDENT, FIRST)
    assert not (user.is_staff or user.is_superuser or user.has_usable_password())
    page = client.get(answer.url)
    assert page.status_code == 200
    assert str(FIRST) in page.content.decode()
    assert not mail.outbox
    assert not StudentLoginOTP.objects.exists()


def test_from_one_student_to_the_next_without_a_password(tester):
    client = _signed_in(tester)
    _open(client, FIRST)
    assert URL in client.get(reverse("student_home")).content.decode()
    assert client.get(URL).status_code == 200
    assert _open(client, SECOND).status_code == 302
    assert get_user_scope(_user_of(client))["student_id"] == SECOND
    # And on from there.
    assert _open(client, FIRST).status_code == 302
    assert get_user_scope(_user_of(client))["student_id"] == FIRST


def test_the_students_session_opens_no_staff_page(tester):
    client = _signed_in(tester)
    assert client.get("/db-admin/").status_code == 200
    _open(client, FIRST)
    assert client.get("/db-admin/").status_code != 200
    assert client.get("/user-management/").status_code != 200


def test_a_testers_telegram_cannot_be_linked_to_the_student(tester):
    client = _signed_in(tester)
    _open(client, FIRST)
    # Linking asks for this mark of the student's own sign-in.
    assert STUDENT_AUTHENTICATED_AT_SESSION_KEY not in client.session


def test_off_unless_the_setting_names_the_account(tester, settings):
    settings.STUDENT_TEST_SIGN_IN_USERS = frozenset()
    client = _signed_in(tester)
    assert client.get(URL).status_code == 404
    assert _open(client, FIRST).status_code == 404
    assert _user_of(client) == tester
    assert URL not in client.get("/audit-explorer/").content.decode()


def test_another_superuser_and_a_visitor_find_nothing(tester):
    other = User.objects.create_superuser(username="other", password=PASSWORD, email="")
    client = _signed_in(other)
    assert client.get(URL).status_code == 404
    assert _open(client, FIRST).status_code == 404
    assert _user_of(client) == other
    assert Client().get(URL).status_code == 404
    assert _open(Client(), FIRST).status_code == 404


def test_the_name_alone_is_not_enough():
    named = person("tester", role("advisor"), advisor_id="9001")
    ensure_role_groups()
    named.groups.add(Group.objects.get(name=ROLE_ADVISOR))
    client = _signed_in(named)
    assert client.get(URL).status_code == 404
    assert _open(client, FIRST).status_code == 404
    assert _user_of(client) == named


def test_a_student_who_signed_in_themselves_finds_nothing():
    client = _signed_in(provision_student_user(FIRST))
    assert client.get(URL).status_code == 404
    assert _open(client, SECOND).status_code == 404
    assert get_user_scope(_user_of(client))["student_id"] == FIRST
    assert URL not in client.get(reverse("student_home")).content.decode()


@pytest.mark.parametrize("change", ["password", "disabled", "demoted", "unnamed", "deleted"])
def test_the_way_to_the_next_student_ends_with_the_testers_rights(tester, settings, change):
    client = _signed_in(tester)
    _open(client, FIRST)
    if change == "password":
        tester.set_password("another-password-2")
        tester.save()
    elif change == "disabled":
        User.objects.filter(pk=tester.pk).update(is_active=False)
    elif change == "demoted":
        User.objects.filter(pk=tester.pk).update(is_superuser=False)
    elif change == "unnamed":
        settings.STUDENT_TEST_SIGN_IN_USERS = frozenset({"somebody"})
    else:
        tester.delete()
    assert client.get(URL).status_code == 404
    assert _open(client, SECOND).status_code == 404
    assert URL not in client.get(reverse("student_home")).content.decode()


def test_signing_out_ends_it(tester):
    client = _signed_in(tester)
    _open(client, FIRST)
    client.post("/logout/")
    assert client.get(URL).status_code == 404
    client.force_login(provision_student_user(FIRST))
    assert client.get(URL).status_code == 404


@pytest.mark.parametrize(
    ("typed", "status", "said"),
    [
        ("", 400, "valid university ID"),
        ("49a", 400, "valid university ID"),
        ("4999999", 404, "No student has"),
        ("4901299", 409, "cannot be opened"),
        ("4901300", 409, "cannot be opened"),
    ],
)
def test_a_wrong_number_is_said_and_opens_nothing(tester, typed, status, said):
    # An account that is not a student's, under a student's number.
    Student.objects.create(student_id=4901299, name="Clash", program="AI", section="M")
    User.objects.create_user(username="4901299", password=PASSWORD)
    # And a student whose account is switched off.
    Student.objects.create(student_id=4901300, name="Off", program="AI", section="M")
    off = provision_student_user(4901300)
    User.objects.filter(pk=off.pk).update(is_active=False)
    client = _signed_in(tester)
    answer = client.post(URL, {"student_id": typed}, headers={"accept-language": "en"})
    assert answer.status_code == status
    assert said in answer.content.decode()
    assert _user_of(client) == tester


def test_the_page_in_arabic(tester):
    client = _signed_in(tester)
    page = client.get(URL, headers={"accept-language": "ar"}).content.decode()
    assert "فتح صفحات طالب" in page
    assert "Choose the student" not in page
