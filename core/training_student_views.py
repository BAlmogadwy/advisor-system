"""The student's page of training letters.

One page: the form, and a card for every letter that was asked for. Each action is a form that
posts, calls the service and comes back here with a notice. A refusal draws the page again with
what was typed, the sentence on top and at its field.

The student is the one of the session and nobody else. The picture of the letter is made from the
form while it is typed; it is posted, so no name stands in an address or in a log.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import timedelta
from typing import Any

from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from core import extension_pages as pages
from core.models import OfficialLetter, ServiceRequest
from core.services import rate_limit
from core.services.extensions import files, letters, requests, switches
from core.services.extensions.base import Refused
from core.services.timetable_feedback_copy import bdi
from core.services.training import page as drawing
from core.services.training import service
from core.services.training.extension import TRAINING
from core.services.training.setup import KEY
from core.services.training.words import WORDS
from core.student_timetable_feedback_views import _student

S = ServiceRequest.Status


def site_of(request: HttpRequest) -> service.Site:
    return service.Site(
        pages.public_site(request), lambda code: reverse("letter_check_code", args=[code])
    )


def _begin(request: HttpRequest) -> int | HttpResponse:
    student = _student(request)
    if isinstance(student, HttpResponse):
        return student
    return student if switches.enabled() else pages.unavailable(request, WORDS)


def _draw(
    request: HttpRequest,
    student_id: int,
    *,
    refused: Refused | None = None,
    typed: Mapping[str, Any] | None = None,
    about: str = "",
) -> HttpResponse:
    """The page. ``typed``: the form that was refused; ``about``: the request it belongs to."""
    language = pages.language(request)
    page = drawing.student_page(
        student_id,
        language,
        typed=typed,
        refused=refused,
        about=about,
    )
    if page is None:
        return pages.unavailable(
            request, WORDS, message=WORDS.text("refused_NOT_OFFERED", language)
        )
    answer = render(
        request,
        "core/student_training.html",
        pages.context(
            request,
            WORDS,
            page=page,
            problem=WORDS.refusal(refused, language) if refused else "",
        ),
        status=refused.status if refused else 200,
    )
    requests.mark_seen(student_id, KEY)
    return answer


@never_cache
@require_http_methods(["GET", "POST"])
def page_view(request: HttpRequest) -> HttpResponse:
    """The page, and a new request."""
    student = _begin(request)
    if isinstance(student, HttpResponse):
        return student
    if request.method != "POST":
        return _draw(request, student)
    language = pages.language(request)
    try:
        case = service.send(student, request.POST, language=language, site=site_of(request))
    except Refused as refused:
        if not _pressed_twice(student, refused):
            return _draw(request, student, refused=refused, typed=request.POST)
        return redirect("student_training")
    if case.status == S.APPROVED:
        pages.leave(request, WORDS.text("notice_READY", language))
    else:
        pages.leave(request, WORDS.text("notice_SENT", language, reference=bdi(case.reference)))
    return redirect("student_training")


def _pressed_twice(student_id: int, refused: Refused) -> bool:
    """The same letter a moment ago is the same press: it was sent."""
    if refused.code != "SAME_LETTER":
        return False
    since = timezone.now() - timedelta(seconds=20)
    return (
        requests.own(student_id, KEY)
        .filter(reference=refused.said["reference"], created_at__gte=since)
        .exists()
    )


@never_cache
@require_POST
def again_view(request: HttpRequest, reference: str) -> HttpResponse:
    """A request that came back, corrected."""
    student = _begin(request)
    if isinstance(student, HttpResponse):
        return student
    try:
        service.send_again(student, reference, pages.version_of(request), request.POST)
    except Refused as refused:
        return _draw(request, student, refused=refused, typed=request.POST, about=reference)
    pages.leave(request, WORDS.text("notice_AGAIN", pages.language(request)))
    return redirect("student_training")


@never_cache
@require_POST
def cancel_view(request: HttpRequest, reference: str) -> HttpResponse:
    student = _begin(request)
    if isinstance(student, HttpResponse):
        return student
    try:
        service.cancel(student, reference, pages.version_of(request))
    except Refused as refused:
        return _draw(request, student, refused=refused)
    pages.leave(request, WORDS.text("notice_CANCELLED", pages.language(request)))
    return redirect("student_training")


@never_cache
@require_POST
def preview_view(request: HttpRequest) -> HttpResponse:
    """The letter with what is typed now, as a picture."""
    student = _begin(request)
    if isinstance(student, HttpResponse):
        return student
    language = pages.language(request)
    # A request that came back has the place it was sent with, also when nothing new can be sent.
    about = requests.reference_of(request.POST.get("about"), TRAINING.prefix)
    case = requests.own(student, KEY).filter(reference=about, status=S.SENT_BACK).first()
    place = service.place_of_case(case) if case else service.place_of_student(student)
    if place is None or not (case or place.offered):
        return pages.unavailable(
            request, WORDS, message=WORDS.text("refused_NOT_OFFERED", language)
        )
    if not rate_limit.consume(rate_limit.LETTER_PREVIEW, student).allowed:
        return pages.unavailable(
            request, WORDS, status=429, message=WORDS.text("letter_failed", language)
        )
    try:
        picture = letters.preview(service.draft_body(place, request.POST), place.department)
    except Refused as refused:
        message = WORDS.refusal(refused, language)
        return pages.unavailable(request, WORDS, status=refused.status, message=message)
    except letters.LetterFailed:
        message = WORDS.text("letter_failed", language)
        return pages.unavailable(request, WORDS, status=503, message=message)
    return files.answer(picture, files.PNG)


@never_cache
@require_GET
def letter_view(request: HttpRequest, reference: str) -> HttpResponse:
    """The student's own letter. One that was withdrawn or is over is not handed out again."""
    student = _begin(request)
    if isinstance(student, HttpResponse):
        return student
    letter = (
        OfficialLetter.objects.filter(
            student_id=student, extension=KEY, request__reference=reference
        )
        .select_related("file")
        .first()
    )
    if letter is None or letters.state_of(letter) != letters.GENUINE:
        return pages.unavailable(
            request, WORDS, message=WORDS.text("refused_NOT_FOUND", pages.language(request))
        )
    return files.answer(files.bytes_of(letter.file), files.PDF, f"{letter.number}.pdf")


__all__ = [
    "again_view",
    "cancel_view",
    "letter_view",
    "page_view",
    "preview_view",
    "site_of",
]
