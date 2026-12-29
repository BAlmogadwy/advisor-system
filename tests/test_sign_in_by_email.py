"""Staff sign in with their username or with the email of their account."""

from __future__ import annotations

import html
import json
import re

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client
from django.urls import reverse

from core.models import AuditLog
from core.services.rbac import ROLE_ADVISOR, ensure_role_groups, set_user_scope

pytestmark = pytest.mark.django_db

RIGHT = "RightOne!48213"
OTHER = "OtherOne!77120"
EMAIL = "aemara@university.example"
WRONG = "Invalid username, email or password."


@pytest.fixture(autouse=True)
def quick_hashes(settings):
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


def _person(username: str, email: str = "", password: str = RIGHT, **more) -> User:
    ensure_role_groups()
    user = User.objects.create_user(username, email=email, password=password, **more)
    user.groups.add(Group.objects.get(name=ROLE_ADVISOR))
    set_user_scope(user.id, advisor_id="7", departments="AI")
    return user


def _signed_in(typed: str, password: str = RIGHT) -> str | None:
    """The username of whoever is signed in after this, None for nobody."""
    browser = Client()
    browser.post(reverse("login"), {"username": typed, "password": password})
    user_id = browser.session.get("_auth_user_id")
    return User.objects.get(pk=user_id).username if user_id else None


def _message(typed: str, password: str) -> str:
    page = Client().post(reverse("login"), {"username": typed, "password": password})
    shown = re.search(r'role="alert">(.*?)</div>', page.content.decode())
    return html.unescape(shown.group(1)) if shown else ""


@pytest.mark.parametrize("typed", ["emara", EMAIL, "AEmara@University.Example", f"  {EMAIL} "])
def test_the_username_and_the_email_lead_to_the_same_account(typed):
    _person("emara", EMAIL)
    _person("somebody-else", "other@university.example")
    assert _signed_in(typed) == "emara"
    assert _signed_in(typed, "wrong") is None


def test_an_email_that_nobody_has_reads_like_a_wrong_password():
    _person("emara", EMAIL)
    _person("without-email")
    for typed in ("nobody@university.example", "@", "%@%", "aemara", EMAIL):
        assert _message(typed, "wrong") == WRONG


def test_an_email_of_two_accounts_signs_in_to_neither():
    _person("first", EMAIL)
    _person("second", EMAIL.upper(), OTHER)
    assert _signed_in(EMAIL) is None
    assert _signed_in(EMAIL, OTHER) is None
    assert _signed_in("first") == "first"
    assert _signed_in("second", OTHER) == "second"


def test_an_account_that_is_switched_off_neither_opens_nor_stands_in_the_way():
    _person("old", EMAIL, is_active=False)
    assert _signed_in(EMAIL) is None
    _person("new", EMAIL, OTHER)
    assert _signed_in(EMAIL) is None
    assert _signed_in(EMAIL, OTHER) == "new"


def test_a_username_that_looks_like_an_email_still_works():
    _person("dean@college")
    assert _signed_in("dean@college") == "dean@college"


def test_nobody_gets_between_a_person_and_their_email_with_a_username():
    _person("emara", EMAIL)
    _person(EMAIL, password=OTHER)
    assert _signed_in(EMAIL) == "emara"
    assert _signed_in(EMAIL, OTHER) is None


def test_the_email_gives_no_tries_beyond_those_of_the_username():
    _person("emara", EMAIL)
    for typed in ("emara", EMAIL, EMAIL.upper(), "emara", EMAIL):
        assert _message(typed, "wrong") == WRONG
    for typed in ("emara", EMAIL, EMAIL.title()):
        assert _message(typed, RIGHT).startswith("Too many wrong passwords")


def test_the_limit_does_not_tell_which_emails_have_an_account():
    _person("emara", EMAIL)
    _person("first", "shared@university.example")
    _person("second", "shared@university.example")
    _person("old", "old@university.example", is_active=False)
    for name in ("aemara", "nobody", "shared", "old"):
        email = f"{name}@university.example"
        for typed in (email, email.upper(), email.title(), email, email.upper()):
            assert _message(typed, "wrong") == WRONG
        assert _message(email.title(), "wrong").startswith("Too many wrong passwords")


@pytest.mark.parametrize("letter", [0xDF, 0x17F, 0x131, 0xFB01], ids=hex)
def test_nor_does_it_with_letters_whose_capitals_are_plain_letters(letter):
    """The capitals of these are SS, S, I and FI."""
    odd = chr(letter)
    for name, first in (("real", "x"), ("nobody", "y")):
        plain = f"{first}{odd.upper().lower()}@university.example"
        if name == "real":
            _person("real", plain)
        for _ in range(5):
            assert _message(plain, "wrong") == WRONG
        assert _message(plain, "wrong").startswith("Too many wrong passwords")
        # Another spelling is another name, whether or not the plain one has an account.
        assert _message(f"{first}{odd}@university.example", RIGHT) == WRONG


def test_the_record_names_the_account_and_never_what_was_typed():
    user = _person("emara", EMAIL)
    _signed_in(EMAIL)
    _signed_in(EMAIL, "wrong")
    _signed_in("nobody@university.example", "wrong")
    rows = list(AuditLog.objects.order_by("id"))
    assert [(row.action, row.actor_username) for row in rows] == [
        ("auth.sign_in", "emara"),
        ("auth.sign_in_failed", "emara"),
        ("auth.sign_in_failed", "unknown account"),
    ]
    assert [json.loads(row.details_json).get("user_id") for row in rows] == [user.pk, user.pk, None]
    assert "university.example" not in json.dumps(list(AuditLog.objects.values()), default=str)


def test_nobody_can_take_the_email_of_somebody_else_as_their_username():
    _person("emara", EMAIL)
    _person("me", "me@university.example")
    browser = Client()
    assert browser.login(username="me", password=RIGHT)

    def rename(username: str) -> int:
        body = {"new_username": username}
        url = reverse("profile_change_username")
        return browser.post(url, body, content_type="application/json").status_code

    assert rename(EMAIL.upper()) == 400
    assert rename("emara") == 400
    assert rename("me@university.example") == 200


@pytest.mark.parametrize(
    ("language", "words"),
    [("en", "Username or email"), ("ar", "اسم المستخدم أو البريد الجامعي")],
)
def test_the_page_says_that_both_work(language, words):
    page = Client(HTTP_ACCEPT_LANGUAGE=language).get(reverse("login")).content.decode()
    assert f'placeholder="{words}"' in page
    assert f'<label for="id_username" class="sr-only">{words}</label>' in page
