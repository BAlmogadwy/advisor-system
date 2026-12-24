"""Every answer of the site carries the Content-Security-Policy headers."""

from __future__ import annotations

import pytest
from django.contrib.auth.models import Group, User
from django.http import HttpResponse
from django.test import Client, RequestFactory, override_settings

from core.content_security_policy import ContentSecurityPolicyMiddleware
from core.services.rbac import ROLE_SUPER_ADMIN, ensure_role_groups

pytestmark = pytest.mark.django_db

ENFORCED = "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
FULL = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline'; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' data: https://fonts.gstatic.com; "
    "img-src 'self' data: blob:; "
    "connect-src 'self'; " + ENFORCED
)


def _admin_client() -> Client:
    ensure_role_groups()
    user = User.objects.create_user(username="csp-admin", is_staff=True, is_superuser=True)
    user.groups.add(Group.objects.get(name=ROLE_SUPER_ADMIN))
    client = Client()
    client.force_login(user)
    return client


def _assert_both_rules(response: HttpResponse) -> None:
    assert response["Content-Security-Policy"] == ENFORCED
    assert response["Content-Security-Policy-Report-Only"] == FULL


def test_a_page() -> None:
    response = Client().get("/login/")
    assert response.status_code == 200
    _assert_both_rules(response)


def test_a_json_answer() -> None:
    response = _admin_client().get("/ops/users/list/")
    assert response.status_code == 200
    assert response["Content-Type"] == "application/json"
    _assert_both_rules(response)


@override_settings(DEBUG=False, ALLOWED_HOSTS=["testserver"])
def test_an_error_page() -> None:
    response = Client().get("/no-such-page/")
    assert response.status_code == 404
    _assert_both_rules(response)


def test_the_admin_sign_in_page() -> None:
    """The admin's sign-in address hands over to the site's own sign-in page."""
    client = Client()
    handed_over = client.get("/admin/login/")
    assert handed_over.status_code == 302
    _assert_both_rules(handed_over)
    page = client.get(handed_over["Location"])
    assert page.status_code == 200
    _assert_both_rules(page)


def test_an_admin_page() -> None:
    response = _admin_client().get("/admin/")
    assert response.status_code == 200
    _assert_both_rules(response)


def test_a_view_with_its_own_policy_keeps_it() -> None:
    def view(request):
        response = HttpResponse("card")
        response["Content-Security-Policy"] = "default-src 'none'"
        return response

    response = ContentSecurityPolicyMiddleware(view)(RequestFactory().get("/"))
    assert response["Content-Security-Policy"] == "default-src 'none'"
    assert not response.has_header("Content-Security-Policy-Report-Only")
