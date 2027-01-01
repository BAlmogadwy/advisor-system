"""The page that sets the last day to change registration, for whoever may change the college's
settings.

One day, for the term that is being planned. The page shows what students read because of it, and
the audit log keeps who changed it, from what and to what. A press names the term its page showed:
if the planned term has changed since, nothing is written.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date

from django.contrib import messages
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.utils.dateparse import parse_date
from django.utils.safestring import SafeString
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from core.services import days_said, real_sections, registration_day
from core.services import timetable_request_copy as copy
from core.services.audit import log_audit_event
from core.sidebar_context import get_sidebar_context

#: The marker on this page's own one-time notices.
NOTICE_TAG = "registration-day"
NOTICE: Mapping[str, tuple[str, str]] = {
    "SAVED": ("The day was saved.", "حُفظ اليوم."),
    "SAVED_OVER": (
        "The day was saved. It has passed, so timetables can no longer be sent.",
        "حُفظ اليوم. وقد مضى هذا اليوم، فلم يعد بالإمكان إرسال الجداول.",
    ),
    "TAKEN_AWAY": ("The day was taken away.", "أُزيل اليوم."),
}
REFUSAL: Mapping[str, tuple[str, str]] = {
    "DAY_REQUIRED": ("Please choose a day.", "يُرجى اختيار يوم."),
    "DAY_OUTSIDE": (
        "The day must be between {first} and {last}.",
        "يجب أن يكون اليوم بين {first} و{last}.",
    ),
    "TERM_CHANGED": (
        "The planned term is now {term}, so nothing was saved. Please look at the day again.",
        "أصبح فصل التخطيط الآن {term}، فلم يُحفظ شيء. يُرجى مراجعة اليوم من جديد.",
    ),
}


def _state() -> dict[str, str]:
    """What is on file, for the audit log."""
    found = registration_day.on_file()
    return {"term": str(found[0]), "day": found[1].isoformat()} if found else {}


def _day_of(text: object) -> date | None:
    try:
        return parse_date(str(text or "").strip())
    except ValueError:
        # Written like a day, of a month that has no such day.
        return None


def _refused(code: str, language: str, term: real_sections.Term) -> SafeString:
    first, last = registration_day.bounds()
    return copy.render_pair(
        REFUSAL[code],
        language,
        first=days_said.day(first, language),
        last=days_said.day(last, language),
        term=copy.bdi(term),
    )


def _write(request: HttpRequest, term: real_sections.Term) -> str:
    """Take the press. The code of what was done, or of why it was not."""
    if request.POST.get("term") != str(term):
        return "TERM_CHANGED"
    before = _state()
    if request.POST.get("action") == "take_away":
        registration_day.take_away()
        done = "TAKEN_AWAY"
    else:
        day = _day_of(request.POST.get("day"))
        first, last = registration_day.bounds()
        if day is None:
            return "DAY_REQUIRED"
        if not first <= day <= last:
            return "DAY_OUTSIDE"
        registration_day.set_day(term, day)
        done = "SAVED_OVER" if registration_day.is_over(day) else "SAVED"
    log_audit_event(
        request,
        action="settings.registration_day",
        status="success",
        details={"before": before, "after": _state()},
    )
    return done


@never_cache
@require_http_methods(["GET", "POST"])
def registration_day_view(request: HttpRequest) -> HttpResponse:
    language = copy.language_of(getattr(request, "LANGUAGE_CODE", ""))
    term = real_sections.planned()
    error: SafeString | str = ""
    if request.method == "POST":
        code = _write(request, term)
        if code in NOTICE:
            messages.add_message(request, messages.SUCCESS, code, extra_tags=NOTICE_TAG)
            return redirect("registration_day")
        error = _refused(code, language, term)
    notice = ""
    for message in messages.get_messages(request):
        if NOTICE_TAG in message.tags.split() and message.message in NOTICE:
            notice = copy.pick(NOTICE[str(message.message)], language)
    day = registration_day.last_day(*term)
    on_file = registration_day.on_file()
    first, last = registration_day.bounds()
    return render(
        request,
        "core/registration_day.html",
        {
            **get_sidebar_context(request),
            "term": str(term),
            "term_text": copy.term_text(*term, language),
            "day": request.POST.get("day") if error else day.isoformat() if day else "",
            "first": first.isoformat(),
            "last": last.isoformat(),
            "is_set": day is not None,
            "notice": notice,
            "error": error,
            "students_read": copy.last_day_text(day, language),
            "older": copy.day_html(on_file[1], language) if on_file and day is None else "",
            "older_term": str(on_file[0]) if on_file and day is None else "",
        },
        status=400 if error else 200,
    )


__all__ = ["registration_day_view"]
