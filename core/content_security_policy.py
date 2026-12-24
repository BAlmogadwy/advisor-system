"""Puts the site's Content-Security-Policy headers on its responses.

The two rules are ``settings.CONTENT_SECURITY_POLICY`` (enforced) and
``settings.CONTENT_SECURITY_POLICY_REPORT_ONLY`` (the browser only notes what it
would block). A view that sets a policy of its own keeps it, and gets neither.
"""

from collections.abc import Callable

from django.conf import settings
from django.http import HttpRequest, HttpResponse


class ContentSecurityPolicyMiddleware:
    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        response = self.get_response(request)
        if not response.has_header("Content-Security-Policy"):
            response["Content-Security-Policy"] = settings.CONTENT_SECURITY_POLICY
            response["Content-Security-Policy-Report-Only"] = (
                settings.CONTENT_SECURITY_POLICY_REPORT_ONLY
            )
        return response
