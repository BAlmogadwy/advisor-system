"""The users list costs the same queries for any number of accounts, and no role
change can leave the site without an administrator."""

import json

import pytest
from django.contrib.auth.models import Group, User
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext

from core.services.rbac import (
    ROLE_ADVISOR,
    ROLE_EXAM_COMMITTEE,
    ROLE_GENERAL_ADVISOR,
    ROLE_SUPER_ADMIN,
    ensure_role_groups,
    get_user_role,
    set_user_scope,
)

pytestmark = pytest.mark.django_db


def _account(username: str, role: str, **extra: object) -> User:
    ensure_role_groups()
    user = User.objects.create(username=username, **extra)
    user.groups.add(Group.objects.get(name=role))
    return user


def _signed_in(user: User) -> Client:
    client = Client()
    client.force_login(user)
    return client


def _listing(client: Client) -> tuple[int, list[dict]]:
    with CaptureQueriesContext(connection) as queries:
        response = client.get("/ops/users/list/")
    assert response.status_code == 200
    return len(queries), response.json()["items"]


def test_users_list_queries_do_not_grow_with_the_accounts() -> None:
    client = _signed_in(_account("boss", ROLE_SUPER_ADMIN))
    first = _account("advisor-0", ROLE_ADVISOR)
    set_user_scope(first.id, advisor_id="A0")
    few, _ = _listing(client)

    for n in range(1, 6):
        user = _account(f"advisor-{n}", ROLE_GENERAL_ADVISOR)
        set_user_scope(user.id, advisor_id=f"A{n}", departments="ai; cs")
    User.objects.create(username="nothing-set")
    many, items = _listing(client)

    assert many == few
    rows = {item["username"]: item for item in items}
    assert rows["advisor-0"]["advisor_id"] == "A0"
    assert rows["advisor-3"]["role"] == ROLE_GENERAL_ADVISOR
    assert rows["advisor-3"]["departments"] == ["AI", "CS"]
    assert rows["nothing-set"]["role"] == ROLE_ADVISOR
    assert rows["nothing-set"]["departments"] == []


def _change(client: Client, username: str, role: str):
    return client.post(
        "/ops/users/update-role/",
        data=json.dumps({"username": username, "role": role}),
        content_type="application/json",
    )


OTHER_ROLES = [ROLE_GENERAL_ADVISOR, ROLE_ADVISOR, ROLE_EXAM_COMMITTEE]


@pytest.mark.parametrize("role", OTHER_ROLES)
def test_the_last_active_administrator_keeps_the_role(role: str) -> None:
    boss = _account("boss", ROLE_SUPER_ADMIN)
    _account("retired", ROLE_SUPER_ADMIN, is_active=False)

    response = _change(_signed_in(boss), "boss", role)

    assert response.status_code == 409
    assert "last active SUPER_ADMIN" in response.json()["error"]
    assert get_user_role(User.objects.get(pk=boss.pk)) == ROLE_SUPER_ADMIN


@pytest.mark.parametrize("role", OTHER_ROLES)
def test_a_django_superuser_is_not_given_a_role_that_would_not_hold(role: str) -> None:
    boss = _account("boss", ROLE_SUPER_ADMIN)
    owner = User.objects.create(username="owner", is_superuser=True)

    response = _change(_signed_in(boss), "owner", role)

    assert response.status_code == 409
    assert response.json()["error"] == (
        "Remove Django superuser privileges before changing the role."
    )
    assert list(owner.groups.all()) == []


def test_an_administrator_can_be_set_to_administrator_again_and_one_of_two_changed() -> None:
    boss = _account("boss", ROLE_SUPER_ADMIN)
    client = _signed_in(boss)
    assert _change(client, "boss", ROLE_SUPER_ADMIN).status_code == 200

    other = _account("second", ROLE_SUPER_ADMIN)
    assert _change(client, "second", ROLE_ADVISOR).status_code == 200
    assert get_user_role(User.objects.get(pk=other.pk)) == ROLE_ADVISOR


def test_a_role_change_locks_the_active_accounts_in_one_order_first() -> None:
    boss = _account("boss", ROLE_SUPER_ADMIN)
    _account("second", ROLE_SUPER_ADMIN)
    client = _signed_in(boss)

    with CaptureQueriesContext(connection) as queries:
        assert _change(client, "second", ROLE_ADVISOR).status_code == 200

    statements = [query["sql"] for query in queries]
    begun = next(n for n, sql in enumerate(statements) if sql.startswith("SAVEPOINT"))
    # SQLite says no FOR UPDATE; the first read under the transaction is the locking one.
    assert 'ORDER BY "auth_user"."id" ASC' in statements[begun + 1]
    assert '"auth_user"."is_active"' in statements[begun + 1].split("WHERE")[1]


@pytest.mark.parametrize("role", OTHER_ROLES)
def test_a_role_below_administrator_takes_the_staff_mark_away(role: str) -> None:
    boss = _account("boss", ROLE_SUPER_ADMIN)
    marked = _account("marked", ROLE_SUPER_ADMIN, is_staff=True)
    theirs = _signed_in(marked)
    assert theirs.get("/admin/").status_code == 200

    assert _change(_signed_in(boss), "marked", role).status_code == 200

    assert not User.objects.get(pk=marked.pk).is_staff
    # Django's admin sends anyone without the mark to its own sign-in page.
    response = theirs.get("/admin/")
    assert response.status_code in (302, 403)


def test_becoming_an_administrator_leaves_the_staff_mark_as_it_is() -> None:
    client = _signed_in(_account("boss", ROLE_SUPER_ADMIN))
    for username, mark in (("marked", True), ("unmarked", False)):
        _account(username, ROLE_ADVISOR, is_staff=mark)

        assert _change(client, username, ROLE_SUPER_ADMIN).status_code == 200
        assert User.objects.get(username=username).is_staff is mark
