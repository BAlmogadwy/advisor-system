"""Student services: which extensions a department has, on or off.

The page has a table for each extension, with every department of a person's area: how it stands,
what is still missing, and the switch. The switch asks once, and works only when nothing is
missing.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from core import extension_pages as pages
from core.models import Department
from core.services.access import catalogue as can
from core.services.access import guards
from core.services.access.resolver import Access
from core.services.extensions import requests, switches
from core.services.extensions.base import Extension, Refused
from core.services.extensions.dates import told
from core.services.extensions.people import (
    actor_of,
    covers_department,
    departments,
    pairs_of_department,
)
from core.services.extensions.registry import EXTENSIONS
from core.services.extensions.words import SHARED, Deck
from core.services.timetable_feedback_copy import bdi

WORDS = Deck(SHARED)


def _service_row(
    extension: Extension,
    department: Department,
    access: Access,
    language: str,
    waiting: Mapping[int, int],
) -> dict[str, Any]:
    row = switches.row_of(extension.key, department)
    arabic = language == "ar"
    code = department.code.lower()
    left = [] if row.is_on else extension.missing(department)
    manages = covers_department(access, extension.manage, department)
    settings_url = reverse(extension.settings_page, args=[code]) if manages else ""
    who = ""
    if row.switched_at:
        who = WORDS.text(
            "switched_on_by" if row.is_on else "switched_off_by",
            language,
            day=told(row.switched_at, language),
            name=bdi(row.switched_by_username),
        )
    programmes = "، ".join(sorted(extension.programmes(row)))
    return {
        "id": f"{extension.key}-{code}",
        "code": code,
        "department": pages.name_of(department, language),
        "is_on": row.is_on,
        "version": row.version,
        "who": who or WORDS.text("never_on", language),
        "missing": [
            {"text": one.words[arabic], "url": f"{settings_url}#{one.part}" if settings_url else ""}
            for one in left
        ],
        "left": WORDS.text("things_left", language, count=len(left)),
        "waiting": waiting.get(department.pk, 0),
        "settings_url": settings_url,
        "requests_url": reverse(extension.staff_page) if access.has(extension.view) else "",
        "example_url": reverse(extension.example_page, args=[code]),
        "may_switch": covers_department(access, can.EXTENSIONS_SWITCH, department),
        "asks": WORDS.text(
            "switch_on_asks",
            language,
            programmes=bdi(programmes if arabic else programmes.replace("،", ",")),
        ),
    }


def _service_rows(
    extension: Extension, mine: list[Department], access: Access, language: str
) -> list[dict[str, Any]]:
    waiting = requests.waiting_in(access, extension) if access.has(extension.view) else {}
    return [_service_row(extension, one, access, language, waiting) for one in mine]


@never_cache
@require_GET
def services_view(request: HttpRequest) -> HttpResponse:
    if not switches.enabled():
        return pages.unavailable(request, WORDS)
    access, language = guards.access(request), pages.language(request)
    mine = departments(access, [can.EXTENSIONS_VIEW])
    services = [
        {
            "key": one.key,
            "name": one.name[language == "ar"],
            "about": one.about[language == "ar"],
            "rows": _service_rows(one, mine, access, language),
        }
        for one in EXTENSIONS.values()
        if mine
    ]
    return render(request, "core/extensions.html", pages.context(request, WORDS, services=services))


@never_cache
@require_POST
def switch_view(request: HttpRequest, extension: str, department: str) -> HttpResponse:
    where, what = pages.department_of(department), EXTENSIONS.get(extension)
    if where is None or what is None or not switches.enabled():
        return pages.unavailable(request, WORDS)
    denied = guards.check_pairs(request, can.EXTENSIONS_SWITCH, pairs_of_department(where))
    if denied is not None:
        return denied
    language, on = pages.language(request), request.POST.get("on") == "1"
    try:
        switches.switch(actor_of(request), what, where, on=on, version=pages.version_of(request))
    except Refused as refused:
        pages.audit(
            request, "extensions.switch", refused=refused, extension=what.key, department=where.code
        )
        pages.leave(request, WORDS.refusal(refused, language))
    else:
        pages.audit(request, "extensions.switch", extension=what.key, department=where.code, on=on)
        pages.leave(request, WORDS.text("notice_on" if on else "notice_off", language))
    return redirect(f"{reverse('extensions_page')}#{what.key}-{where.code.lower()}")


__all__ = ["services_view", "switch_view"]
