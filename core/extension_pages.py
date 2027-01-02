"""What the pages of every extension share: their frame, a notice shown once, and the parts of a
settings page that belong to the department, which are its signature and its paper.

The words come from the deck of the extension, the look from ``static/css/extensions.css``.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from typing import Any

from django.conf import settings
from django.contrib import messages
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.utils.safestring import SafeString

from core.models import Department, ServiceRequest
from core.services.access import guards
from core.services.access.catalogue import LETTERS_SIGN
from core.services.audit import log_audit_event
from core.services.extensions import notices, signatures
from core.services.extensions.base import Refused
from core.services.extensions.dates import told
from core.services.extensions.people import Actor, covers_department
from core.services.extensions.pictures import MAX_BYTES
from core.services.extensions.words import Deck
from core.services.timetable_feedback_copy import language_of
from core.sidebar_context import get_sidebar_context

#: The marker on our own notices, so that no other page shows them.
NOTICE_TAG = "ext"


def language(request: HttpRequest) -> str:
    return language_of(getattr(request, "LANGUAGE_CODE", ""))


def context(request: HttpRequest, words: Deck, **extra: Any) -> dict[str, Any]:
    spoken = language(request)
    return {
        **get_sidebar_context(request),
        "language": spoken,
        "t": words.strings(spoken),
        "mails": notices.on(),
        **_notice(request),
        **extra,
    }


def unavailable(
    request: HttpRequest, words: Deck, *, status: int = 404, message: object = ""
) -> HttpResponse:
    """A page in the reader's own frame and language, for what is not there."""
    said = message or words.text("nothing_there", language(request))
    return render(
        request,
        "core/extension_unavailable.html",
        context(request, words, message=said),
        status=status,
    )


def leave(request: HttpRequest, text: str, *, at: str = "") -> None:
    """What was just done, for the next page this person opens here: at its top, or above the part
    of it that is named."""
    messages.add_message(request, messages.SUCCESS, text, extra_tags=f"{NOTICE_TAG} {at}")


def _notice(request: HttpRequest) -> dict[str, Any]:
    found = {"notice": "", "notice_at": ""}
    for message in messages.get_messages(request):
        mark, _, at = (message.extra_tags or "").partition(" ")
        if mark == NOTICE_TAG:
            found = {"notice": message.message, "notice_at": at}
    return found


def marked(request: HttpRequest, words: Deck, refused: Refused | None) -> dict[str, SafeString]:
    """What is wrong with each field of a form that was refused. A browser forgets the files of a
    form that is shown again, so it is said at each of them."""
    spoken = language(request)
    wrong = words.fields(refused, spoken) if refused else {}
    again = dict.fromkeys(request.FILES, words.text("field_FILE_AGAIN", spoken))
    return again | wrong if wrong else {}


def version_of(request: HttpRequest) -> int:
    """The version the page showed; -1, which no row has, where it is not a number."""
    typed = str(request.POST.get("version") or "")
    return int(typed) if typed.isascii() and typed.isdigit() and len(typed) < 10 else -1


def upload(request: HttpRequest, name: str) -> bytes | None:
    """A file of the form, or None where none was chosen. One byte over the limit is enough to
    refuse it, so no more is read."""
    found = request.FILES.get(name)
    return None if found is None else found.read(MAX_BYTES + 1)


def public_site(request: HttpRequest) -> str:
    """The address of the site as a letter prints it."""
    return settings.PUBLIC_SITE_URL or request.build_absolute_uri("/").rstrip("/")


def department_of(code: str) -> Department | None:
    return Department.objects.filter(code__iexact=code, is_active=True).first()


def name_of(department: Department, spoken: str) -> str:
    return department.name_ar if spoken == "ar" else department.name


# ── The signature and the paper on a settings page ──────────────


def _day_typed(value: object) -> date | None:
    try:
        return date.fromisoformat(str(value or ""))
    except ValueError:
        return None


def signature_shown(
    request: HttpRequest,
    where: Department,
    words: Deck,
    typed: Mapping[str, Any] | None = None,
    *,
    until: str = "",
) -> dict[str, Any]:
    """What ``ext_signature.html`` draws. ``typed``: the form that was refused. ``until``: a last
    day to start from, for somebody who did not sign here before."""
    spoken = language(request)
    found, why = signatures.state_of(where)
    mine = found is not None and found.owner_id == request.user.pk
    today = timezone.localdate().isoformat()
    values = {"name": "", "title": "رئيس القسم", "starts_on": today}
    values["ends_on"] = until if until > today else ""
    if found is not None and mine:
        values = {
            "name": found.name,
            "title": found.title,
            "starts_on": found.starts_on.isoformat(),
            "ends_on": found.ends_on.isoformat(),
        }
    if typed is not None:
        values = {name: str(typed.get(name) or "") for name in values}
    now: object = ""
    if found is not None:
        days = {"start": told(found.starts_on, spoken), "end": told(found.ends_on, spoken)}
        now = words.text("sign_now", spoken, name=found.name, **days)
    return {
        "values": values,
        "now": now,
        "works": not why,
        "is_there": found is not None,
        "mine": mine,
        "may": covers_department(guards.access(request), LETTERS_SIGN, where),
        "id": found.pk if found else 0,
    }


def save_signature(request: HttpRequest, actor: Actor, where: Department) -> None:
    post = request.POST
    signatures.save(
        actor,
        where,
        name=str(post.get("name") or ""),
        title=str(post.get("title") or ""),
        starts_on=_day_typed(post.get("starts_on")),
        ends_on=_day_typed(post.get("ends_on")),
        signature=upload(request, "signature"),
        stamp=upload(request, "stamp"),
    )


def paper_shown(where: Department, typed: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """What ``ext_paper.html`` draws."""
    found = signatures.paper_of(where)
    shown: dict[str, Any] = {
        "is_there": found is not None,
        "top": found.top_mm if found else "",
        "bottom": found.bottom_mm if found else "",
        "id": found.pk if found else 0,
    }
    if typed is not None:
        shown |= {name: str(typed.get(name) or "") for name in ("top", "bottom")}
    return shown


def save_paper(request: HttpRequest, actor: Actor, where: Department) -> None:
    """A new paper, or the edges of the one that is there."""
    content = upload(request, "paper")
    try:
        if content is not None:
            signatures.save_paper(actor, where, content)
            return
        if signatures.paper_of(where) is None:
            raise Refused("FILE_NEEDED", status=400)
        edges = [str(request.POST.get(name) or "") for name in ("top", "bottom")]
        if not all(one.isascii() and one.isdigit() and len(one) < 4 for one in edges):
            raise Refused("ROOM_OUT_OF_RANGE", status=400)
        signatures.set_room(actor, where, int(edges[0]), int(edges[1]))
    except Refused as refused:
        field = "paper" if content is not None or refused.code == "FILE_NEEDED" else "top"
        raise Refused("CHECK_FIELDS", status=400, fields={field: refused.code}) from refused


def audit(
    request: HttpRequest,
    what: str,
    case: ServiceRequest | None = None,
    *,
    refused: Refused | None = None,
    **more: Any,
) -> None:
    """One line in the audit log: who opened or changed what. Never what was typed."""
    details: dict[str, Any] = dict(more)
    if case is not None:
        details |= {"reference": case.reference, "student_id": case.student_id}
    if refused is not None:
        details["reason_code"] = refused.code
    log_audit_event(request, action=what, status="deny" if refused else "success", details=details)


__all__ = [
    "audit",
    "context",
    "department_of",
    "language",
    "leave",
    "marked",
    "name_of",
    "paper_shown",
    "public_site",
    "save_paper",
    "save_signature",
    "signature_shown",
    "unavailable",
    "upload",
    "version_of",
]
