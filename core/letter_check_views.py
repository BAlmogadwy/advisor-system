"""The public page where anybody who holds a letter can check it.

It is open without an account, in both languages, and says only what stands on the letter itself.
The code is random and long, so nobody can walk through the letters of others. No search engine
keeps the page.
"""

from __future__ import annotations

from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import translation
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from core import extension_pages as pages
from core.models import OfficialLetter
from core.services import rate_limit
from core.services.client_address import client_network_key
from core.services.extensions import letters, switches
from core.services.extensions.dates import told
from core.services.extensions.registry import EXTENSIONS
from core.services.extensions.texts import mixed
from core.services.extensions.words import SHARED, Deck
from core.services.timetable_feedback_copy import bdi

WORDS = Deck(SHARED)
NONE = "NONE"


def _rows(letter: OfficialLetter, language: str) -> list[dict[str, object]]:
    """What a reader compares with the paper, in the words of the paper."""
    arabic = language == "ar"
    shown = letter.content.get("shown") or {}
    extension = EXTENSIONS.get(letter.extension)
    rows: list[tuple[str, object]] = [
        ("name", shown.get("name_ar")),
        ("name", shown.get("name_en")),
        ("to", mixed(letter.addressee)),
        ("programme", shown.get("programme_ar" if arabic else "programme")),
        ("department", shown.get("department_ar" if arabic else "department")),
        ("kind", extension.name[arabic] if extension else ""),
        ("number", bdi(letter.number)),
        ("issued", told(letter.issued_at, language, whole=True)),
        ("until", told(letter.valid_until, language, whole=True)),
    ]
    found: list[dict[str, object]] = []
    for key, value in rows:
        if not value:
            continue
        if found and found[-1]["key"] == key:
            found[-1]["more"] = value
            continue
        found.append(
            {"key": key, "label": WORDS.text(f"check_row_{key}", language), "value": value}
        )
    return found


@never_cache
@require_GET
def check_view(request: HttpRequest, code: str = "") -> HttpResponse:
    if not switches.enabled() and not OfficialLetter.objects.exists():
        return pages.unavailable(request, WORDS)
    asked = str(request.GET.get("lang") or "")
    language = asked if asked in ("ar", "en") else pages.language(request)
    typed = str(request.GET.get("code") or "")[:80]
    if typed and not code:
        found = letters.code_of(typed)
        if found:
            address = reverse("letter_check_code", args=[letters.dashed(found)])
            return redirect(f"{address}?lang={language}")
    result: dict[str, object] | None = None
    status = 200
    if code or typed:
        spent = rate_limit.consume(rate_limit.LETTER_CHECK, client_network_key(request))
        if not spent.allowed:
            minutes = max(1, -(-spent.retry_after // 60))
            result = {
                "state": NONE,
                "title": WORDS.text("refused_TOO_MANY_TRIES", language, minutes=minutes),
                "more": "",
                "rows": [],
            }
            status = 429
        else:
            letter = letters.find(code or typed)
            result = _result(letter, language)
            status = 200 if letter else 404
    with translation.override(language):
        answer = render(
            request,
            "core/letter_check.html",
            {
                "language": language,
                "other": "en" if language == "ar" else "ar",
                "t": WORDS.strings(language),
                "result": result,
                "typed": "" if result and result["rows"] else (typed or code),
            },
            status=status,
        )
    answer["X-Robots-Tag"] = "noindex, nofollow"
    return answer


def _result(letter: OfficialLetter | None, language: str) -> dict[str, object]:
    state = letters.state_of(letter) if letter else NONE
    day = None
    if letter is not None:
        day = letter.withdrawn_at if state == letters.WITHDRAWN else letter.valid_until
    key = f"check_{state}_more"
    more = (
        WORDS.text(key, language, day=told(day, language, whole=True))
        if "{day}" in WORDS.words[key][0]
        else WORDS.text(key, language)
    )
    return {
        "state": state,
        "title": WORDS.text(f"check_{state}", language),
        "more": more,
        "rows": _rows(letter, language) if letter else [],
    }


__all__ = ["check_view"]
