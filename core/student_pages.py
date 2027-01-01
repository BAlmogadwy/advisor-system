"""What the student's own pages share: whose page it is, and the page for what is not there."""

from __future__ import annotations

from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render

from core.services import student_asks
from core.services.rbac import ROLE_STUDENT, get_user_scope
from core.sidebar_context import get_sidebar_context


def student_of(request: HttpRequest) -> int | HttpResponse:
    """The session's student id, or the response that ends the request. Staff are sent to the
    dashboard, and an account that is bound to no student gets the portal's own page for that, as on
    /student/."""
    scope = get_user_scope(request.user)
    if scope.get("role") != ROLE_STUDENT:
        return redirect("dashboard")
    student_id = scope.get("student_id")
    if student_id is None:
        return render(
            request,
            "core/student_home.html",
            {**get_sidebar_context(request), "unlinked": True},
            status=409,
        )
    return int(student_id)


def typed_text(value: object) -> str:
    """What was typed into a field of several lines. A browser sends each line break as CR LF, which
    the services would count as two characters against the 1,000 the field allowed as one."""
    return str(value or "").replace("\r\n", "\n").replace("\r", "\n")


def not_there(
    request: HttpRequest,
    student_id: int,
    language: str,
    *,
    status: int = 404,
    title: object = "",
    message: object = "",
) -> HttpResponse:
    """What is not there, or not open now, in the student's own shell and language, with the way to
    the list of what is: never Django's bare English error page."""
    side = get_sidebar_context(request)
    return render(
        request,
        "core/my_requests_gone.html",
        {
            **side,
            "gone": {
                "title": title or student_asks.text("gone", language),
                "message": message or student_asks.text("gone_body", language),
                "list": student_asks.text("title", language) if side["can_my_requests"] else "",
                "home": student_asks.text("home", language),
            },
        },
        status=status,
    )


__all__ = ["not_there", "student_of", "typed_text"]
