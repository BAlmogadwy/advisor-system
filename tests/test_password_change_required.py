"""A seeded advisor account must set its own password at first sign-in (owner 2026-12-03)."""

from __future__ import annotations

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client
from django.urls import reverse

from core.models import UserScope
from core.services.password_change import SESSION_KEY
from core.services.rbac import ROLE_ADVISOR, ensure_role_groups, set_user_scope

pytestmark = pytest.mark.django_db

FIRST_PASSWORD = "SharedFirst!48213"
OWN_PASSWORD = "MyOwnAdvisor!90314"
PAGE = {"HTTP_ACCEPT": "text/html,application/xhtml+xml"}


@pytest.fixture(autouse=True)
def _fast_test_passwords(settings):
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


def _advisor(username: str, *, flagged: bool) -> User:
    ensure_role_groups()
    user = User.objects.create_user(username=username, password=FIRST_PASSWORD)
    user.groups.add(Group.objects.get(name=ROLE_ADVISOR))
    set_user_scope(user.id, advisor_id="7", departments="AI")
    UserScope.objects.filter(user=user).update(password_change_required=flagged)
    return user


def test_a_refused_call_says_why_in_the_readers_language(client: Client) -> None:
    client.force_login(_advisor("first_day", flagged=True))
    for language, said in (
        ("en", "Set your own password on your profile page first."),
        ("ar", "عيّن أولًا كلمة مرور خاصة بك من صفحة حسابك."),
    ):
        answer = client.get(reverse("dashboard"), headers={"accept-language": language})
        assert (answer.status_code, answer.json()["error"]) == (403, said)


def _rename(client: Client, new_username: str):
    return client.post(
        reverse("profile_change_username"),
        {"new_username": new_username},
        content_type="application/json",
    )


def _change_password(client: Client, current: str, new: str):
    return client.post(
        reverse("profile_change_password"),
        {"current_password": current, "new_password": new},
        content_type="application/json",
    )


def test_flagged_account_is_held_on_its_profile_page_until_it_sets_its_own_password(
    client: Client,
) -> None:
    user = _advisor("held_advisor", flagged=True)
    client.force_login(user)
    assert client.session.get(SESSION_KEY) is True

    page = client.get(reverse("dashboard"), **PAGE)
    assert page.status_code == 302
    assert page["Location"] == reverse("profile_page")
    blocked = _rename(client, "renamed_advisor")
    assert blocked.status_code == 403
    assert blocked.json()["code"] == "password_change_required"

    profile = client.get(reverse("profile_page"), **PAGE)
    assert profile.status_code == 200
    assert b'id="pfPasswordRequired"' in profile.content
    assert client.get(reverse("profile_me")).status_code == 200

    # Keeping the shared password is not setting one's own.
    assert _change_password(client, FIRST_PASSWORD, FIRST_PASSWORD).status_code == 400
    assert UserScope.objects.get(user=user).password_change_required is True

    assert _change_password(client, FIRST_PASSWORD, OWN_PASSWORD).status_code == 200
    assert UserScope.objects.get(user=user).password_change_required is False
    assert SESSION_KEY not in client.session
    assert _rename(client, "renamed_advisor").status_code == 200
    assert b'id="pfPasswordRequired"' not in client.get(reverse("profile_page"), **PAGE).content


def test_unflagged_account_is_never_held(client: Client) -> None:
    client.force_login(_advisor("free_advisor", flagged=False))

    assert SESSION_KEY not in client.session
    assert _rename(client, "still_free_advisor").status_code == 200
