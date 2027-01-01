"""The trial page of the Chrome helper: students read from the portal in one's own browser.

Only for a site on one's own computer. The page is not there unless ``PORTAL_HELPER_FOLDER`` names
the helper's folder, the site runs with ``DEBUG``, and the browser is on the same computer. So it
cannot be on online, whatever is set there.
"""

from __future__ import annotations

import ipaddress
import json
from collections.abc import Callable
from functools import wraps
from pathlib import Path
from typing import Any

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpRequest, HttpResponse, JsonResponse
from django.http.response import HttpResponseBase
from django.shortcuts import render
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from core.authz import role_required
from core.services import portal_helper, portal_list
from core.services.audit import log_audit_event
from core.services.rbac import ROLE_SUPER_ADMIN
from core.services.section_snapshot_guard import section_snapshot_operation_guard
from core.sidebar_context import get_sidebar_context
from core.utils import parse_json_body

#: What the helper says of one reading, for finding out why one failed. It is small.
_LONGEST_REPORT = 4000


def _only_on_this_computer(
    view: Callable[..., HttpResponseBase],
) -> Callable[..., HttpResponseBase]:
    @wraps(view)
    def wrapped(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponseBase:
        # The address is the server's own word. A header that names another is not asked.
        here = ipaddress.ip_address(str(request.META["REMOTE_ADDR"])).is_loopback
        if not (settings.DEBUG and settings.PORTAL_HELPER_FOLDER and here):
            raise Http404
        return view(request, *args, **kwargs)

    return wrapped


@login_required(login_url="login")
@role_required(ROLE_SUPER_ADMIN)
@_only_on_this_computer
@require_GET
def portal_helper_view(request: HttpRequest) -> HttpResponse:
    folder = Path(settings.PORTAL_HELPER_FOLDER)
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    return render(
        request,
        "core/portal_helper.html",
        {**get_sidebar_context(request), "folder": folder, "version": manifest["version"]},
    )


@role_required(ROLE_SUPER_ADMIN)
@_only_on_this_computer
@require_POST
def portal_helper_read_view(request: HttpRequest) -> JsonResponse:
    """What the pages of one student would change, or (``save``) the change itself.

    Without pages the helper could not read them: then only its report is kept. With ``list`` the
    student is one of all, and is stored at once.
    """
    data, refused = parse_json_body(request)
    if refused:
        return refused
    student_id = str(data.get("student") or "")
    report = json.dumps(data.get("report"), ensure_ascii=False)[:_LONGEST_REPORT]
    pages = data.get("pages") or {}
    plan, timetable = pages.get("plan"), pages.get("timetable")
    if data.get("list") is True:
        brought = (str(plan), str(timetable)) if plan and timetable else None
        return _one_of_all(student_id, brought, why=str(data.get("why") or ""), report=report)
    save = data.get("save") is True

    def note(status: str, **more: object) -> None:
        details = {"student_id": student_id, "save": save, "report": report, **more}
        log_audit_event(request, action="portal_helper_read", status=status, details=details)

    if not plan or not timetable:
        note("failed")
        return JsonResponse({"ok": True})
    try:
        with section_snapshot_operation_guard() as free:
            if not free:
                raise ValueError("Students or sections are being read in just now. Try again.")
            found = portal_helper.read(student_id, str(plan), str(timetable), save=save)
    except ValueError as exc:
        note("refused", reason=str(exc))
        return JsonResponse({"ok": False, "noted": True, "error": str(exc)}, status=400)
    note("success", term=found["term"], changes=len(found["changes"]), saved=found["saved"])
    return JsonResponse({"ok": True, **found})


def _one_of_all(
    student_id: str, pages: tuple[str, str] | None, *, why: str, report: str
) -> JsonResponse:
    """The student's row on the list says what became of it: thousands are not noted one by one."""
    with section_snapshot_operation_guard() as free:
        if not free:
            pages, why = None, "busy"
        try:
            done = portal_list.hand_in(student_id, pages, why=why, report=report)
        except ValueError as exc:
            return JsonResponse({"ok": False, "error": str(exc)}, status=400)
    return JsonResponse({"ok": True, **done})


@role_required(ROLE_SUPER_ADMIN)
@_only_on_this_computer
@require_http_methods(["GET", "POST"])
def portal_helper_list_view(request: HttpRequest) -> JsonResponse:
    """How far the reading of all students is. A POST begins it anew."""
    if request.method == "POST":
        try:
            students = portal_list.begin()
        except ValueError as exc:
            return JsonResponse({"ok": False, "error": str(exc)}, status=400)
        details = {"students": students}
        log_audit_event(request, action="portal_helper_list", status="success", details=details)
    return JsonResponse({"ok": True, **portal_list.standing()})
