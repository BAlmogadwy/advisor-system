"""Students read from the portal in the Chrome of the person who is signed in there.

Only for the accounts named in ``PORTAL_HELPER_USERS``, and only while they are superusers. For
everybody else, and while the setting is empty, the page and its addresses are not found.

The same helper brings the college's lists of sections to Sections Import
(``sections_import_views``), for the same accounts.
"""

from __future__ import annotations

import io
import json
import zipfile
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
from core.services import portal_helper, portal_list, real_sections
from core.services.access.refusals import is_arabic
from core.services.access.resolver import is_named_superuser
from core.services.audit import log_audit_event
from core.services.caretaker_marks import needs_backup
from core.services.rbac import ROLE_SUPER_ADMIN
from core.services.section_snapshot_guard import section_snapshot_operation_guard
from core.services.students_file import (
    MOST_BYTES,
    NotAStudentsFile,
    beside_the_site,
    read_students_file,
)
from core.sidebar_context import get_sidebar_context
from core.utils import parse_json_body

#: The helper itself: the files that Chrome loads.
HELPER = Path(__file__).resolve().parent / "chrome_helper"
#: What the helper says of one reading, for finding out why one failed. It is small.
_LONGEST_REPORT = 4000
#: The page's own word: students or sections are being read in just now.
_BUSY = "busy"


def _only_for_those_named(
    view: Callable[..., HttpResponseBase],
) -> Callable[..., HttpResponseBase]:
    @wraps(view)
    def wrapped(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponseBase:
        if not is_named_superuser(request.user, settings.PORTAL_HELPER_USERS):
            raise Http404
        return view(request, *args, **kwargs)

    return wrapped


def helper_version() -> str:
    """The version that the pages of this site need."""
    manifest = json.loads((HELPER / "manifest.json").read_text(encoding="utf-8"))
    return str(manifest["version"])


@login_required(login_url="login")
@role_required(ROLE_SUPER_ADMIN)
@_only_for_those_named
@require_GET
def portal_helper_view(request: HttpRequest) -> HttpResponse:
    running, following = real_sections.open_terms()
    context = {
        **get_sidebar_context(request),
        "version": helper_version(),
        "running": running,
        "following": following,
        "next_term_is_planned": portal_helper.next_term_is_planned(),
    }
    return render(request, "core/portal_helper.html", context)


@login_required(login_url="login")
@role_required(ROLE_SUPER_ADMIN)
@_only_for_those_named
@require_GET
def portal_helper_download_view(request: HttpRequest) -> HttpResponse:
    """The helper's files, to be extracted into a folder that Chrome loads them from. Every version
    has the same name: for a newer one Windows then offers the folder of the older."""
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as files:
        for one in sorted(HELPER.iterdir()):
            files.writestr(one.name, one.read_bytes())
    return HttpResponse(
        packed.getvalue(),
        content_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="chrome-helper.zip"'},
    )


@role_required(ROLE_SUPER_ADMIN)
@_only_for_those_named
@require_POST
@needs_backup("portal_helper_read")
def portal_helper_read_view(request: HttpRequest) -> JsonResponse:
    """What the pages of one student would change, or (``save``) the change itself.

    Without pages the helper could not read them: then only its report is kept. With ``list`` the
    student is one of many, and is stored at once: of all (``true``), or of a file (``"file"``). An
    ``error`` is a word that the page's script knows, or a sentence of the scrape's own.
    """
    data, refused = parse_json_body(request)
    if refused:
        return refused
    student_id = str(data.get("student") or "")
    report = json.dumps(data.get("report"), ensure_ascii=False)[:_LONGEST_REPORT]
    pages = data.get("pages") or {}
    plan, timetable = pages.get("plan"), pages.get("timetable")
    of_file = data.get("list") == "file"
    if of_file or data.get("list") is True:
        brought = (str(plan), str(timetable)) if plan and timetable else None
        why = str(data.get("why") or "")
        return _one_of_many(student_id, brought, why=why, report=report, of_file=of_file)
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
                raise ValueError(_BUSY)
            found = portal_helper.read(
                student_id, str(plan), str(timetable), save=save, arabic=is_arabic(request)
            )
            if save and not found["saved"]:
                raise ValueError(found["waits"])
    except ValueError as exc:
        note("refused", reason=str(exc))
        return JsonResponse({"ok": False, "noted": True, "error": str(exc)}, status=400)
    note("success", term=found["term"], changes=len(found["changes"]), saved=found["saved"])
    return JsonResponse({"ok": True, **found})


def _one_of_many(
    student_id: str, pages: tuple[str, str] | None, *, why: str, report: str, of_file: bool
) -> JsonResponse:
    """The student's row on the list says what became of it: thousands are not noted one by one."""
    with section_snapshot_operation_guard() as free:
        if not free:
            pages, why = None, _BUSY
        try:
            done = portal_list.hand_in(student_id, pages, why=why, report=report, of_file=of_file)
        except ValueError as exc:
            return JsonResponse({"ok": False, "error": str(exc)}, status=400)
    return JsonResponse({"ok": True, **done})


@role_required(ROLE_SUPER_ADMIN)
@_only_for_those_named
@require_http_methods(["GET", "POST"])
@needs_backup("portal_helper_list")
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


@role_required(ROLE_SUPER_ADMIN)
@_only_for_those_named
@require_http_methods(["GET", "POST"])
@needs_backup("portal_helper_file")
def portal_helper_file_view(request: HttpRequest) -> JsonResponse:
    """The same of the students of a file. A POST brings the file, and is told whom it has. With
    ``begin`` their reading begins, and the file before is forgotten."""
    if request.method == "POST":
        brought = request.FILES.get("file")
        name = str(brought.name) if brought else ""
        try:
            students = read_students_file(brought.read(MOST_BYTES + 1) if brought else b"")
            if request.POST.get("begin") != "true":
                return JsonResponse({"ok": True, **beside_the_site(students)})
            portal_list.begin_file(name, students)
        except NotAStudentsFile as exc:
            error = exc.said(arabic=is_arabic(request))
            return JsonResponse({"ok": False, "error": error}, status=400)
        except ValueError as exc:
            return JsonResponse({"ok": False, "error": str(exc)}, status=400)
        # Without the file's name: a file may be called after a student.
        details = {"students": len(students)}
        log_audit_event(request, action="portal_helper_file", status="success", details=details)
    return JsonResponse({"ok": True, **portal_list.standing(of_file=True)})
