"""The student's side of a timetable request: sending one from the planner, and its pages.

SENDING is done by the planner's own script, so it speaks JSON, in that page's shapes: 403 is a
session that ended, 404 and 410 a plan that is gone. Every other refusal carries its sentence
and its code. The browser names a timetable and never describes one
(`timetable_request.send` reads it from the student's draft).

THE PAGES stand beside the list of everything the student asked for (`student_asks`), and work
without JavaScript. Each action is a form that posts, calls the service and, when it is taken,
comes back to the request with a one-time notice. A refusal draws the request again as it is now,
with its sentence at the top and at the field, and the text the student typed. A withdrawal asks
first, on a page of its own.

WHO. The student is the session's and nobody else, and a request is found by their id and its
number in one query, so another student's is not found. Messages are filtered to the ones for
the student in the query itself, and only their safe fields are read: a staff name or a staff
note cannot reach a template.

SWITCHES. With TIMETABLE_REQUESTS_ENABLED off nothing here exists for students. With ACCEPTING
off, or a programme outside the pilot, nothing can be sent, and what was sent goes on.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from functools import wraps
from typing import Any

from django.contrib import messages
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html, format_html_join
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from core.advisor_http import forbidden, json_body, over_budget, student_principal
from core.models import TimetableRequest, TimetableRequestChange, TimetableRequestMessage
from core.services import course_need_page, course_sections, registration_day, student_asks
from core.services import timetable_request as requests
from core.services import timetable_request_copy as copy
from core.services import timetable_request_facts as told
from core.services import timetable_request_page as drawing
from core.services import timetable_request_where as where
from core.services.planner_drafts import planning_term
from core.services.rate_limit import PLANNER_EDIT
from core.services.timetable_request_staff import with_department
from core.sidebar_context import get_sidebar_context
from core.student_pages import not_there, student_of, typed_text

S = TimetableRequest.Status
Answer = TimetableRequestChange.Answer

#: The marker on our own one-time notices, so a notice is read only by this page.
NOTICE_TAG = "ttr"
#: What a student may do to a request, by the service's names.
ACTIONS = ("reply", "follow_up", "withdraw", "confirm", "reopen")
#: Refusals about the text the student wrote, which are said at its field too.
_TEXT_CODES = frozenset({"BODY_REQUIRED", "BODY_TOO_LONG", "BODY_INVALID"})
#: The text field a message is written in, by what the student can do: its form, the address of
#: that, and the field itself.
_FIELDS = {
    "reply": ("ttrReplyForm", "student_timetable_request_reply", "ttrReply"),
    "follow_up": ("ttrMessageForm", "student_timetable_request_message", "ttrMessage"),
}
#: Actions no longer offered whose reason the page says in their place.
_SAID_WHERE_WITHHELD = frozenset({"TOO_MANY_FOLLOW_UPS", "REOPEN_WINDOW_PASSED"})


# ---------------------------------------------------------------------------
# Sending, from the planner
# ---------------------------------------------------------------------------


@never_cache
@require_POST
def request_send_view(request: HttpRequest, draft_id: str) -> JsonResponse:
    """Send one of the timetables the planner is showing to the student's advisor."""
    principal = student_principal(request)
    if principal is None:
        return forbidden()
    payload, unreadable = json_body(request)
    if unreadable is not None:
        return unreadable
    option, version, note = (payload.get(name) for name in ("option", "version", "note"))
    if type(version) is not int or not isinstance(option, str):
        return JsonResponse({"error": "option and version are required."}, status=400)
    if note is not None and not isinstance(note, str):
        return JsonResponse({"error": "note must be text."}, status=400)
    # The planner's own budget, for a page that posts without end. The service spends the
    # request's budget itself, and only for a request it takes.
    limited = over_budget(PLANNER_EDIT, principal.student_id)
    if limited is not None:
        return limited

    language = copy.language_of(getattr(request, "LANGUAGE_CODE", ""))
    try:
        case = requests.send(
            student_id=principal.student_id,
            draft_id=draft_id,
            option_key=option,
            draft_version=version,
            note=typed_text(note),
            language=language,
        )
    except requests.WorkflowRefused as refused:
        reference = getattr(refused, "reference", "")
        reply = {
            "error": copy.refusal_text(
                refused.code,
                language,
                retry_after=refused.retry_after,
                course=getattr(refused, "course", ""),
                reference=reference,
            ),
            "code": refused.code,
        }
        if reference:
            reply["url"] = _url(reference)
        response = JsonResponse(reply, status=refused.status)
        if refused.status == 429:
            response["Retry-After"] = str(refused.retry_after)
        return response
    _leave_notice(request, case, "SENT")
    return JsonResponse({"reference": case.reference, "url": _url(case.reference)}, status=201)


# ---------------------------------------------------------------------------
# Shared by the pages
# ---------------------------------------------------------------------------


def _url(reference: str) -> str:
    return reverse("student_timetable_request", args=[reference])


def _context(
    request: HttpRequest, student_id: int, language: str, *, opened: str, **extra: Any
) -> dict[str, Any]:
    """What both pages take: the sidebar, the list they stand beside, and the words."""
    return {
        **student_asks.beside(get_sidebar_context(request), student_id, language, opened=opened),
        "language": language,
        "kind": student_asks.text(student_asks.TIMETABLE, language),
        "t": copy.strings(language),
        **extra,
    }


def _unavailable(
    request: HttpRequest, student_id: int, language: str, *, message: object = ""
) -> HttpResponse:
    """What is not there, or not open now, and why."""
    words = copy.strings(language)
    return not_there(
        request,
        student_id,
        language,
        title=words["unavailable_title"],
        message=message or words["unavailable_body"],
    )


def _begin(request: HttpRequest) -> tuple[str, int] | HttpResponse:
    """The language and the session's student, or the response that ends the request."""
    language = copy.language_of(getattr(request, "LANGUAGE_CODE", ""))
    student_id = student_of(request)
    if isinstance(student_id, HttpResponse):
        return student_id
    if not requests.enabled():
        return _unavailable(request, student_id, language)
    return language, student_id


def _begin_case(
    request: HttpRequest, reference: str
) -> tuple[str, int, TimetableRequest] | HttpResponse:
    begun = _begin(request)
    if isinstance(begun, HttpResponse):
        return begun
    language, student_id = begun
    wanted = requests.request_reference(reference)
    case = (
        TimetableRequest.objects.filter(student_id=student_id, reference=wanted).first()
        if wanted
        else None
    )
    if case is None:
        return _unavailable(
            request, student_id, language, message=copy.refusal("CASE_NOT_FOUND", language)
        )
    return language, student_id, case


def _leave_notice(request: HttpRequest, case: TimetableRequest, code: str) -> None:
    """What just happened, for the next page of this very request."""
    tags = f"{NOTICE_TAG} {case.reference}"
    messages.add_message(request, messages.SUCCESS, code, extra_tags=tags)


def _notice(request: HttpRequest, case: TimetableRequest) -> str:
    """The code of what just happened, to be said once. If the page that was to say it never
    opened, another request's page says nothing about it."""
    code = ""
    for message in messages.get_messages(request):
        ours = {NOTICE_TAG, case.reference} <= set(message.tags.split())
        if ours and message.message in copy.NOTICE:
            code = str(message.message)
    return code


# ---------------------------------------------------------------------------
# One request
# ---------------------------------------------------------------------------


def _is_planned(case: TimetableRequest, planning: tuple[str, str]) -> bool:
    """Whether the request is about the term that is being planned."""
    return (str(case.academic_year), str(case.term)) == planning


@never_cache
@require_GET
def request_view(request: HttpRequest, reference: str) -> HttpResponse:
    begun = _begin_case(request, reference)
    if isinstance(begun, HttpResponse):
        return begun
    language, student_id, case = begun
    notice = ""
    # The newest request stands beside the list before anybody opened it (page-my-requests.js): what
    # is new on it stays new, and a notice waits for the page that is opened.
    if request.GET.get("beside") != "first":
        notice = _notice(request, case)
        # Before the page is drawn, so the sidebar beside it no longer counts this one.
        requests.mark_seen(case)
    return request_page(request, case, student_id=student_id, language=language, notice=notice)


#: The parts a page shows the changes in, by what came of them: the place of each and its title.
_PARTS = (
    ("wait", "ttrAsked", "asked_title"),
    ("done", "ttrChanged", "made_title"),
    ("no", "ttrNotChanged", "not_made_title"),
)


def _parts(
    case: TimetableRequest,
    changes: Sequence[TimetableRequestChange],
    colours: Mapping[str, int],
    language: str,
    *,
    sections: Mapping[str, Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """The changes as they were asked for or, once they are answered, what was made and what was
    not. Each with what the student was told of it, never with a mark still being made, and with
    what is known today of the section of one that was not made."""
    found: dict[str, list[dict[str, Any]]] = {state: [] for state, _place, _title in _PARTS}
    rows = drawing.change_rows(case, changes, colours, language)
    told = drawing.told_rows(changes, language)
    for change, row, answer in zip(changes, rows, told, strict=True):
        # A withdrawn request shows no answers, though one that was opened again can have some.
        state = "wait" if case.status == S.WITHDRAWN else answer["state"]
        others = sections.get(change.course_code) or {}
        # That it is full stands there already.
        said = others.get("full") and change.told_reason == TimetableRequestChange.Reason.FULL
        found[state].append(
            {
                **row,
                "state": state,
                "said": "" if state == "wait" else answer["said"],
                "others": others,
                "seats": "" if said else others.get("seats", ""),
                "wanting": others.get("wanting", False),
            }
        )
    words = copy.strings(language)
    return [
        {"id": place, "title": words[title], "rows": found[state]}
        for state, place, title in _PARTS
        if found[state]
    ]


def _thread(case: TimetableRequest, language: str) -> list[dict[str, Any]]:
    rows = TimetableRequestMessage.objects.filter(
        case=case, audience=TimetableRequestMessage.Audience.STUDENT_VISIBLE
    ).order_by("created_at", "id")
    return [
        {
            "author": copy.author_label(row["author_kind"], language),
            "mine": row["author_kind"] == TimetableRequestMessage.AuthorKind.STUDENT,
            "sent": row["created_at"],
            "body": row["body"],
        }
        for row in rows.values("author_kind", "body", "created_at")
    ]


def _graduation(
    case: TimetableRequest, changes: Sequence[TimetableRequestChange], language: str
) -> dict[str, str] | None:
    """When the student graduates with this timetable, while it can still be the one they get."""
    if case.status == S.WITHDRAWN:
        return None
    if any(change.told_answer for change in changes) and copy.outcome(changes) != "ALL":
        return None
    return drawing.graduation(case, language)


def _last_day(case: TimetableRequest, stand: where.Stand, language: str) -> object:
    """Until when the registration can be changed: it decides about a request, whatever is done with
    it. That no day is on file is said to whoever waits for an answer."""
    day = registration_day.of_planned_term()
    concerns = (
        case.status not in {S.CLOSED, S.WITHDRAWN} if day else stand.state in where.WITH_STAFF
    )
    return copy.last_day_text(day, language) if concerns else ""


def _week_now(
    case: TimetableRequest, changes: Sequence[TimetableRequestChange]
) -> tuple[Mapping[str, Any], bool]:
    """The week asked for or, once the answers are in, the one they left, and which of the two it
    is. A withdrawn request shows no answers, though one that was opened again can have some."""
    if case.status != S.WITHDRAWN and any(change.told_answer for change in changes):
        return requests.week_after(case, changes), True
    return case.asked or {}, False


def _week(
    case: TimetableRequest,
    changes: Sequence[TimetableRequestChange],
    colours: Mapping[str, int],
    language: str,
    *,
    sections: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    """The week to draw, with the classes of a section that could be taken instead dashed in it,
    and where the answers leave two classes at one time."""
    shown, answered = _week_now(case, changes)
    words = copy.strings(language)
    view = drawing.week_view(changes, shown, colours, language, answered=answered)
    instead = [
        {
            **meeting,
            "code": code,
            "section": one["best"]["label"],
            "kind": "alt",
            "hue": colours[code],
        }
        for code, one in sections.items()
        if one["best"]
        for meeting in one["best"]["meetings"]
    ]
    return {
        **view,
        "classes": [*view["classes"], *instead],
        "title": words["week_after" if answered else "week_asked"],
        "answered": answered,
        # What a dashed class is, for the key beside the title.
        "marks": json.dumps({"alt": words["week_other"]}, ensure_ascii=False) if instead else "",
        "same_time": drawing.same_time(changes, shown, language) if answered else [],
    }


def _sections(
    case: TimetableRequest,
    changes: Sequence[TimetableRequestChange],
    language: str,
    *,
    may: Mapping[str, bool],
    can_send: bool,
) -> dict[str, Any]:
    """The sections of what was not registered, and what the student can do with one: tell the
    advisor that it suits them too, or start a new timetable with it.

    Of the request that counts this term only, while the registration can still be changed. A
    withdrawn one, or one that another came after, is over and done with.
    """
    latest = requests.latest_request(case.student_id, *planning_term())
    is_over = registration_day.is_over(registration_day.of_planned_term())
    if case.status == S.WITHDRAWN or is_over or latest is None or latest.pk != case.pk:
        return {**course_sections.NO_SECTIONS}
    field = next((_FIELDS[action] for action in _FIELDS if may[action]), None)
    build = can_send and not requests.is_open(case)
    act = course_sections.WRITE if field else course_sections.BUILD if build else ""
    week, answered = _week_now(case, changes)
    found = course_sections.of_request(
        case, changes, week, answered=answered, act=act, language=language
    )
    if field:
        form, address, name = field
        found["write"] = {
            "form": form,
            "to": f"{reverse(address, args=[case.reference])}#{name}",
        }
    return {**found, "build": build}


def request_page(
    request: HttpRequest,
    case: TimetableRequest,
    *,
    student_id: int,
    language: str,
    notice: str = "",
    refused: requests.WorkflowRefused | None = None,
    typed: str | None = None,
    pressed: str = "",
) -> HttpResponse:
    """One request: where it stands, what came of each change, and what can be done.

    Each form is offered only where the service's own check would take it now, and the service
    still decides, because a request can change between the page and the press. A press that was
    ``refused`` comes back with its sentence and the words ``typed``, never lost: the page has one
    text field at most, so they fill the one the request takes now. A reply to a question that was
    taken back becomes a message, and where nothing can be written any more they are shown.

    The section ``pressed`` in the list of the others adds a sentence to what was typed. Nothing
    is sent by that: the student reads it in the field and sends it, or not.

    Nothing on it says that an advisor has the request when the department does, that they are on
    it before they have begun, or that another timetable can be sent when it would be refused.
    """
    changes = list(case.changes.all())
    colours = drawing.hues(case, changes)
    words = copy.strings(language)
    stand = where.stand_of(case)
    department = stand.department
    planning = planning_term()
    this_term = _is_planned(case, planning)
    open_now = requests.open_request(student_id, *planning)
    another_is_open = open_now is not None and open_now.pk != case.pk
    can_send = not another_is_open and requests.accepting_from(student_id)
    refusals = {action: requests.student_refusal(case, action) for action in ACTIONS}
    may = {action: refusal is None for action, refusal in refusals.items()}

    def said(refusal: requests.WorkflowRefused) -> object:
        return copy.refusal(
            refusal.code,
            language,
            retry_after=refusal.retry_after,
            department=department,
            can_send=can_send,
        )

    def withheld(action: str) -> object:
        refusal = refusals[action]
        return said(refusal) if refusal and refusal.code in _SAID_WHERE_WITHHELD else ""

    used = case.events.filter(kind="STUDENT_FOLLOWUP").count() if may["follow_up"] else 0
    has_field = may["reply"] or may["follow_up"] or may["reopen"]
    sections = (
        _sections(case, changes, language, may=may, can_send=can_send)
        if this_term
        else {**course_sections.NO_SECTIONS}
    )
    if pressed:
        typed = course_sections.with_section(typed or "", sections["by_course"], pressed)
    error = {"id": "ttfError-1", "html": said(refused)} if refused else None
    headline = copy.headline(case, changes, language, stand=stand)
    unchanged = drawing.unchanged(case, changes)
    # A finished request does not stand in the way of the next one.
    can_build = not requests.is_open(case) and can_send
    offered = can_build and any(one["best"] for one in sections["by_course"].values())
    check, build = None, ""
    if case.status == S.FINISHED:
        outcome = copy.outcome(changes)
        # Under what was not made, unless a section to build one with is offered there already.
        if can_build and not offered and outcome != "ALL":
            build = "first" if outcome == "NONE" else "too"
        check = {
            "question": copy.check_question(changes, language),
            "until": copy.text(
                "check_until",
                language,
                day=copy.day_html(timezone.localdate(requests.reopen_until(case)), language),
            )
            if may["reopen"]
            else "",
            "yes": words["none_yes" if outcome == "NONE" else "check_yes"],
            "withheld": withheld("reopen"),
        }
    response = render(
        request,
        "core/student_timetable_request.html",
        _context(
            request,
            student_id,
            language,
            opened=case.reference,
            case={
                "reference": case.reference,
                # Read before the answers, so it can only be older than they are.
                "version": case.version,
                "status_code": case.status,
                "headline": headline,
                "explained": copy.explained(case, language, can_send=can_send),
                "sent": case.created_at,
                # The day of an answer that stands: not of one that is being looked at again.
                "answered": case.finished_at if case.status in {S.FINISHED, S.CLOSED} else None,
                "page_title": f"{headline} · {case.reference}",
                "term": ""
                if this_term
                else copy.term_text(case.academic_year, case.term, language),
            },
            notice=copy.notice(notice, language, reference=case.reference, department=department)
            if notice
            else "",
            errors=[error] if error else [],
            text_error=error if refused and refused.code in _TEXT_CODES else None,
            typed=typed or "",
            unsent=[typed] if typed and not has_field else [],
            facts=told.facts(case, changes, stand, language, this_term=this_term),
            last_day=_last_day(case, stand, language) if this_term else "",
            parts=_parts(case, changes, colours, language, sections=sections["by_course"]),
            sections=sections,
            needed=course_need_page.after_answer(case, language) if this_term else [],
            stays=copy.text("stays", language, courses=drawing.listed_courses(unchanged))
            if unchanged
            else "",
            thread=_thread(case, language),
            text_max=requests.STUDENT_TEXT_MAX_CHARS,
            text_limit=copy.text(
                "text_limit", language, max=copy.bdi(requests.STUDENT_TEXT_MAX_CHARS)
            ),
            can_reply=may["reply"],
            can_message=may["follow_up"],
            message_left=copy.text(
                "message_left", language, left=copy.bdi(requests.MAX_FOLLOW_UPS - used)
            ),
            message_withheld=withheld("follow_up"),
            check=check,
            can_confirm=may["confirm"],
            can_report=may["reopen"],
            can_withdraw=may["withdraw"],
            withdraw_body=copy.text(
                "withdraw_instead" if case.status == S.NEEDS_INFORMATION else "withdraw_body",
                language,
                **copy.who(department, language),
            ),
            withdraw_then=words["withdraw_then"] if can_send else "",
            other_term="" if this_term else words["other_term"],
            week=_week(case, changes, colours, language, sections=sections["by_course"]),
            graduation=_graduation(case, changes, language),
            can_build=can_build,
            build=build,
        ),
        status=refused.status if refused else 200,
    )
    if refused and refused.status == 429:
        response["Retry-After"] = str(refused.retry_after)
    return response


# ---------------------------------------------------------------------------
# What the student does to a request
# ---------------------------------------------------------------------------


def _refused(
    request: HttpRequest,
    refused: requests.WorkflowRefused,
    *,
    language: str,
    student_id: int,
    case: TimetableRequest,
    typed: str | None = None,
) -> HttpResponse:
    """The request's page again, as it is now, with the refusal."""
    if refused.code == "CASE_NOT_FOUND":
        return _unavailable(
            request, student_id, language, message=copy.refusal(refused.code, language)
        )
    case.refresh_from_db()
    # The page shows the whole request again, so it is seen, as on a plain visit.
    requests.mark_seen(case)
    return request_page(
        request, case, student_id=student_id, language=language, refused=refused, typed=typed
    )


def _write(
    request: HttpRequest,
    reference: str,
    *,
    act: Callable[..., Any],
    notice: str,
    with_text: bool = False,
    of_the_answers: bool = False,
) -> HttpResponse:
    """One press of a button, of a form that has a text field or none. One that says something
    ``of_the_answers`` names the version of the request its page showed.

    The buttons beside the other sections belong to the form of the text field as well, so what is
    typed in it is not lost. They bring the page back with a sentence more in the field.
    """
    begun = _begin_case(request, reference)
    if isinstance(begun, HttpResponse):
        return begun
    language, student_id, case = begun
    body = typed_text(request.POST.get("body")) if with_text else None
    pressed = request.POST.get("section") if with_text else None
    if pressed:
        requests.mark_seen(case)
        return request_page(
            request, case, student_id=student_id, language=language, typed=body, pressed=pressed
        )
    posted = {"body": body} if with_text else {}
    if of_the_answers:
        posted["version"] = request.POST.get("version")
    try:
        act(student_id=student_id, reference=case.reference, **posted)
    except requests.WorkflowRefused as refused:
        return _refused(
            request, refused, language=language, student_id=student_id, case=case, typed=body
        )
    _leave_notice(request, case, notice)
    return redirect("student_timetable_request", reference=case.reference)


def _press(act: Callable[[HttpRequest, str], HttpResponse]) -> Callable[..., HttpResponse]:
    """An address a form posts to. Asked for by itself, as when the language is changed on the
    page a refused press came back with, it is the request."""

    @wraps(act)
    def view(request: HttpRequest, reference: str) -> HttpResponse:
        if request.method == "GET":
            return redirect("student_timetable_request", reference=reference)
        return act(request, reference)

    return never_cache(require_http_methods(["GET", "POST"])(view))


@_press
def request_reply_view(request: HttpRequest, reference: str) -> HttpResponse:
    """Answer the advisor's question."""
    return _write(request, reference, act=requests.reply, with_text=True, notice="REPLY_SENT")


@_press
def request_message_view(request: HttpRequest, reference: str) -> HttpResponse:
    """Tell the advisor something without being asked."""
    return _write(request, reference, act=requests.follow_up, with_text=True, notice="MESSAGE_SENT")


@_press
def request_confirm_view(request: HttpRequest, reference: str) -> HttpResponse:
    """The changes are on the student's timetable in the portal."""
    return _write(request, reference, act=requests.confirm, of_the_answers=True, notice="CONFIRMED")


@_press
def request_problem_view(request: HttpRequest, reference: str) -> HttpResponse:
    """Something is not as the student was told: the same request goes back to the advisor."""
    return _write(
        request,
        reference,
        act=requests.reopen,
        with_text=True,
        of_the_answers=True,
        notice="REOPENED",
    )


@never_cache
@require_http_methods(["GET", "POST"])
def request_withdraw_view(request: HttpRequest, reference: str) -> HttpResponse:
    """GET asks; POST takes the request back."""
    if request.method == "POST":
        return _write(request, reference, act=requests.withdraw, notice="WITHDRAWN")
    begun = _begin_case(request, reference)
    if isinstance(begun, HttpResponse):
        return begun
    language, student_id, case = begun
    refusal = requests.student_refusal(case, "withdraw")
    if refusal is not None:
        return _refused(request, refusal, language=language, student_id=student_id, case=case)
    return render(
        request,
        "core/student_timetable_request_confirm.html",
        _context(
            request,
            student_id,
            language,
            opened=case.reference,
            reference=case.reference,
            confirm_body=copy.text(
                "confirm_body",
                language,
                **copy.who(case.pk in with_department([case]), language),
            ),
        ),
    )


# ---------------------------------------------------------------------------
# On the home page
# ---------------------------------------------------------------------------


def home_request_entry(*, student_id: int, language: str) -> dict[str, Any] | None:
    """What the student's home page says about their requests, or None: a question that waits
    for them, or else an answer they have not opened, or else where this term's request stands."""
    if not requests.enabled():
        return None
    language = copy.language_of(language)
    own = TimetableRequest.objects.filter(student_id=student_id).order_by("-updated_at")
    kind, case = "question", own.filter(status=S.NEEDS_INFORMATION).first()
    if case is None:
        kind, case = "answer", own.filter(requests.unread_q(), status=S.FINISHED).first()
    if case is None:
        kind, case = "open", requests.open_request(student_id, *planning_term())
    if case is None:
        return None
    params = {"reference": format_html('<span class="plb-nb">{}</span>', copy.bdi(case.reference))}
    also: list[Any] = []
    if kind == "open":
        stand = where.stand_of(case)
        params["place"] = format_html("{}", told.place(stand, language, after_is=True))
        also = told.since(stand, language)
    said = [copy.text(f"banner_{kind}_body", language, **params), *also]
    return {
        "kind": kind,
        "title": copy.strings(language)[f"banner_{kind}_title"],
        "body": format_html_join(" ", "{}", ((sentence,) for sentence in said)),
        "url": _url(case.reference),
        "link": copy.strings(language)["see_request"],
    }


__all__ = [
    "home_request_entry",
    "request_confirm_view",
    "request_message_view",
    "request_page",
    "request_problem_view",
    "request_reply_view",
    "request_send_view",
    "request_view",
    "request_withdraw_view",
]
