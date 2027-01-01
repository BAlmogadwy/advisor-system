"""The student's "My requests": the one list of everything they asked for, and the page of a question
they put to their advisor.

The list is `student_asks`: a row of each, whatever its kind, the newest first. A row leads to its own
page, which is drawn beside the same list (my_requests.html). Opening the list marks nothing as read;
opening one of them does.

There used to be a list of the timetables they sent and another of their feedback. Their addresses lead
here, each while its own kind is switched on.

A QUESTION has no other page of its own: the assistant's page shows where it stands inside the
conversation it came from. Here it reads like every other request. What a student may see of it is
what the assistant shows them too: their question and note, its state, and what the advisor wrote to
them; never the advisor's working notes or who it is with.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from django.conf import settings
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from core.models import AdvisorEscalation
from core.services import student_asks
from core.services import timetable_feedback_copy as feedback_words
from core.services import timetable_request as requests
from core.sidebar_context import get_sidebar_context
from core.student_pages import not_there, student_of


def _language(request: HttpRequest) -> str:
    return feedback_words.language_of(getattr(request, "LANGUAGE_CODE", ""))


@never_cache
@require_GET
def requests_view(request: HttpRequest) -> HttpResponse:
    """All of it. This only looks: what is new on a request stays new until that one is opened."""
    student_id = student_of(request)
    if isinstance(student_id, HttpResponse):
        return student_id
    language = _language(request)
    side = get_sidebar_context(request)
    if not side["can_my_requests"]:
        return not_there(request, student_id, language)
    return render(request, "core/my_requests.html", student_asks.beside(side, student_id, language))


def _moved(on: Callable[[], bool]) -> Callable[[HttpRequest], HttpResponse]:
    @never_cache
    @require_GET
    def moved_view(request: HttpRequest) -> HttpResponse:
        student_id = student_of(request)
        if isinstance(student_id, HttpResponse):
            return student_id
        if not on():
            return not_there(request, student_id, _language(request))
        return redirect("student_requests")

    return moved_view


#: The lists there used to be.
timetables_moved_view = _moved(requests.enabled)
feedback_moved_view = _moved(lambda: bool(settings.TIMETABLE_FEEDBACK_ENABLED))


@never_cache
@require_GET
def question_view(request: HttpRequest, reference: str) -> HttpResponse:
    """One question to the advisor. It is found by the student's number and its own in one query, so
    another student's is not there."""
    student_id = student_of(request)
    if isinstance(student_id, HttpResponse):
        return student_id
    language = _language(request)
    case = (
        AdvisorEscalation.objects.filter(student_id=student_id, reference=reference)
        .select_related("source_message__in_reply_to")
        .only(
            "reference",
            "status",
            "student_note",
            "resolution_message",
            "created_at",
            "updated_at",
            "resolved_at",
            "conversation_id",
            "source_message__in_reply_to__content",
        )
        .first()
        if student_asks.questions_on()
        else None
    )
    if case is None:
        return not_there(request, student_id, language)
    state, tone = student_asks.QUESTION_STATES[case.status]
    asked = student_asks.question_of(case)
    talk: list[dict[str, Any]] = [{"mine": True, "words": asked, "when": case.created_at}]
    if case.student_note.strip() and case.student_note.strip() != asked:
        talk.append({"mine": True, "words": case.student_note.strip(), "when": case.created_at})
    if case.resolution_message.strip():
        talk.append(
            {
                "mine": False,
                "words": case.resolution_message.strip(),
                "when": case.resolved_at or case.updated_at,
            }
        )
    for one in talk:
        one["who"] = feedback_words.author_label("STUDENT" if one["mine"] else "ADVISOR", language)
    words = {
        key: student_asks.text(key, language)
        for key in ("messages", "sent", "open_conversation", student_asks.QUESTION)
    }
    return render(
        request,
        "core/student_question.html",
        {
            **student_asks.beside(
                get_sidebar_context(request), student_id, language, opened=case.reference
            ),
            "case": {
                "reference": case.reference,
                "headline": student_asks.text(state, language),
                "tone": tone,
                "sent": case.created_at,
                "conversation": f"{reverse('student_advisor')}?c={case.conversation_id}",
            },
            "talk": talk,
            "w": words,
        },
    )


__all__ = [
    "feedback_moved_view",
    "question_view",
    "requests_view",
    "timetables_moved_view",
]
