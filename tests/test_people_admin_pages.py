"""Django's own admin pages show advisors and account links and change neither."""

from __future__ import annotations

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from core.models import AcademicAdvisor, UserScope
from tests.test_people_repair import account, advisor

pytestmark = pytest.mark.django_db

ROWS = {"academicadvisor": AcademicAdvisor, "userscope": UserScope}


@pytest.fixture
def boss() -> Client:
    client = Client()
    client.force_login(User.objects.create_superuser("the.boss", password="x"))
    return client


@pytest.fixture
def sami() -> User:
    return account("sami", link="7", of=advisor("7", "Sami Alpha"))


@pytest.mark.parametrize("table", ROWS)
def test_the_built_in_pages_show_and_change_nothing(boss, sami, table):
    row = "7" if table == "academicadvisor" else str(sami.pk)
    pages = {
        kind: reverse(f"admin:core_{table}_{kind}", args=() if kind == "add" else [row])
        for kind in ("add", "change", "delete")
    }
    listed = reverse(f"admin:core_{table}_changelist")
    before = list(ROWS[table].objects.order_by("pk").values())

    shown = boss.get(pages["change"], HTTP_ACCEPT_LANGUAGE="en").content.decode()
    assert "Only shown. Change it under People and Roles or Advisor Admin." in shown
    assert '<input type="submit"' not in shown
    shown = boss.get(pages["change"], HTTP_ACCEPT_LANGUAGE="ar").content.decode()
    assert "للعرض فقط. التغيير من صفحة «الحسابات والأدوار» أو «إدارة المرشدين»." in shown
    assert "delete_selected" not in boss.get(listed).content.decode()

    new = {
        "advisor_id": "8",
        "full_name": "Other",
        "email": "8@x.test",
        "user": User.objects.get(username="the.boss").pk,
        "access_version": 0,
        "post": "yes",
    }
    assert [boss.post(page, new).status_code for page in pages.values()] == [403, 403, 403]
    boss.post(listed, {"action": "delete_selected", "_selected_action": [row], "post": "yes"})
    assert list(ROWS[table].objects.order_by("pk").values()) == before


def test_an_account_is_not_deleted_past_the_people_page(boss, sami):
    page = reverse("admin:auth_user_delete", args=[sami.pk])
    assert boss.post(page, {"post": "yes"}).status_code == 403
    assert User.objects.filter(pk=sami.pk).exists()
