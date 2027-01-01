"""The department's side of training letters: the list, one request, and what is done to it.

THE LIST. On a computer a request opens beside the list, from its own page (``?beside=1``), and is
answered there: the answer leads back to the list, narrowed as it was.

WHO. The roles decide, by the programme and the side the request keeps. A request outside a
person's area is not found, in the words for one that does not exist.

APPROVING. One press on the page of a request issues its letter and opens the next one that waits.
From the list several are ticked, one page names them all and asks once, and then each letter is
issued by itself: one that cannot be issued stays, and the report says why.

Every opening of a request or a letter, and every action, is one line in the audit log.
"""

from __future__ import annotations

from collections.abc import Callable
from urllib.parse import urlencode

from django.core.paginator import Paginator
from django.db.models import Q, QuerySet
from django.http import HttpRequest, HttpResponse, QueryDict
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from core import extension_pages as pages
from core.models import OfficialLetter, ServiceRequest, Student
from core.services.access import guards
from core.services.access.resolver import SIDES
from core.services.extensions import files, letters, notices, requests, switches
from core.services.extensions.base import Refused
from core.services.extensions.people import Actor, actor_of
from core.services.extensions.texts import mixed
from core.services.timetable_feedback_copy import bdi
from core.services.training import page as drawing
from core.services.training import service
from core.services.training.extension import TRAINING
from core.services.training.words import WORDS, letters_said
from core.training_student_views import site_of

S = ServiceRequest.Status
Asks = ServiceRequest.Asks

PAGE_SIZE = 40
#: What the list is narrowed by, as its address says it.
_NARROWED = ("tab", "q", "programme", "side", "page")
#: Tabs in which something waits for the department, in the order they are looked at.
_WORK = ("approve", "decide")


def _begin(request: HttpRequest) -> Actor | HttpResponse:
    if not switches.enabled():
        return pages.unavailable(request, WORDS)
    return actor_of(request)


def _not_found(request: HttpRequest) -> HttpResponse:
    message = WORDS.text("refused_NOT_FOUND", pages.language(request))
    return pages.unavailable(request, WORDS, message=message)


# ── The list ────────────────────────────────────────────────────


def _found(cases: QuerySet[ServiceRequest], typed: str) -> QuerySet[ServiceRequest]:
    """The requests that a name, a number or a company leads to."""
    reference = requests.reference_of(typed, TRAINING.prefix)
    if reference:
        return cases.filter(reference=reference)
    wanted = Q(subject__icontains=typed) | Q(asked__name_ar__icontains=typed)
    if typed.isascii() and typed.isdigit() and len(typed) <= 9:
        wanted |= Q(student_id=int(typed)) | Q(reference__endswith=typed)
    else:
        named = Student.objects.filter(name__icontains=typed).values("student_id")
        wanted |= Q(student_id__in=named)
    return cases.filter(wanted)


@never_cache
@require_GET
def list_view(request: HttpRequest) -> HttpResponse:
    actor = _begin(request)
    if isinstance(actor, HttpResponse):
        return actor
    language = pages.language(request)
    area = requests.visible_to(actor.access, TRAINING)
    programmes = sorted(set(area.order_by().values_list("programme", flat=True)))
    sides = set(area.order_by().values_list("side", flat=True)) & SIDES
    typed = " ".join(str(request.GET.get("q") or "").replace("\x00", "").split())[:100]
    programme = str(request.GET.get("programme") or "")
    side = str(request.GET.get("side") or "")
    cases = area
    if programme in programmes:
        cases = cases.filter(programme=programme)
    if side in sides:
        cases = cases.filter(side=side)
    if typed:
        cases = _found(cases, typed)
    counts = requests.counts(cases, requests.TABS)
    tab = str(request.GET.get("tab") or "")
    if tab not in requests.TABS:
        tab = next((one for one in requests.TABS if counts[one]), requests.TABS[0])
    kept = {
        "q": typed,
        "programme": programme if programme in programmes else "",
        "side": side if side in sides else "",
    }
    kept = {name: value for name, value in kept.items() if value}
    paged = Paginator(requests.in_tab(cases, tab), PAGE_SIZE).get_page(request.GET.get("page"))
    rows = drawing.staff_rows(list(paged), language)
    may_answer = actor.access.has(TRAINING.handle)
    notices.announce()  # what could not leave before

    def query(**changes: object) -> str:
        return urlencode({**kept, "tab": tab, **changes})

    def without(name: str) -> str:
        return urlencode({**{one: kept[one] for one in kept if one != name}, "tab": tab})

    chips = []
    if "programme" in kept:
        chips.append({"label": kept["programme"], "query": without("programme")})
    if "side" in kept:
        said = WORDS.text("men" if kept["side"] == "M" else "women", language)
        chips.append({"label": said, "query": without("side")})

    return render(
        request,
        "core/training_letters.html",
        pages.context(
            request,
            WORDS,
            tab=tab,
            tabs=[
                {
                    "key": one,
                    "label": WORDS.text(f"tab_{one}", language),
                    "count": counts[one],
                    "query": urlencode({**kept, "tab": one}),
                }
                for one in requests.TABS
            ],
            rows=rows,
            picks=tab == "approve" and may_answer and bool(rows),
            typed=typed,
            programmes=programmes if len(programmes) > 1 else [],
            programme=kept.get("programme", ""),
            sides=len(sides) > 1,
            side=kept.get("side", ""),
            chips=chips,
            narrowed=bool(kept),
            clear=urlencode({"tab": tab}),
            empty=WORDS.text("empty_found" if kept else f"empty_{tab}", language),
            unsigned=drawing.no_signature(actor.access, language),
            page_said=WORDS.text(
                "page_of", language, page=paged.number, pages=paged.paginator.num_pages
            )
            if paged.paginator.num_pages > 1
            else "",
            previous=query(page=paged.previous_page_number()) if paged.has_previous() else "",
            following=query(page=paged.next_page_number()) if paged.has_next() else "",
        ),
    )


def _picked(request: HttpRequest) -> list[tuple[str, int]]:
    """The ticked letters, each as the list showed it: its number and its version."""
    found: dict[str, int] = {}
    for one in request.POST.getlist("pick")[:PAGE_SIZE]:
        typed, _, version = one.rpartition(".")
        reference = requests.reference_of(typed, TRAINING.prefix)
        if reference and version.isascii() and version.isdigit() and len(version) < 10:
            found[reference] = int(version)
    return list(found.items())


@never_cache
@require_POST
def approve_view(request: HttpRequest) -> HttpResponse:
    """Several letters: first the page that names them, then the letters."""
    actor = _begin(request)
    if isinstance(actor, HttpResponse):
        return actor
    guards.keep_same(request)
    language = pages.language(request)
    picked = _picked(request)
    back = reverse("training_letters") + "?tab=approve"
    by_reference = {
        one.reference: one
        for one in requests.visible_to(actor.access, TRAINING).filter(
            reference__in=[reference for reference, _ in picked]
        )
    }
    if not by_reference:
        pages.leave(request, WORDS.text("refused_NOTHING_PICKED", language))
        return redirect(back)
    if not request.POST.get("sure"):
        cases = [by_reference[one] for one, _ in picked if one in by_reference]
        versions = dict(picked)
        rows = drawing.staff_rows(cases, language)
        for row in rows:  # what the list showed is approved, not what it became since
            row["pick"] = f"{row['reference']}.{versions[row['reference']]}"
        return render(
            request,
            "core/training_sure.html",
            pages.context(
                request,
                WORDS,
                rows=rows,
                back=back,
                sure_title=WORDS.text(
                    "sure_title", language, letters=letters_said(len(rows), language, after=True)
                ),
            ),
        )
    site, done, left = site_of(request), 0, []
    with notices.held():
        for reference, version in picked:
            case = by_reference.get(reference)
            try:
                service.approve(actor, reference, version, looked_up=False, site=site)
            except Refused as refused:
                pages.audit(request, "training.approve", case, refused=refused, asked=reference)
                left.append(
                    {
                        "reference": reference,
                        "subject": mixed(case.subject) if case else "",
                        "url": reverse("training_request", args=[reference]) if case else "",
                        "why": WORDS.refusal(refused, language),
                    }
                )
                continue
            done += 1
            pages.audit(request, "training.approve", case)
    said = WORDS.text("report_done", language, letters=letters_said(done, language)) if done else ""
    if left:
        return render(
            request,
            "core/training_sure.html",
            pages.context(request, WORDS, left=left, notice=said, back=back),
        )
    pages.leave(request, said)
    return redirect(back)


# ── One request ─────────────────────────────────────────────────


def _case_of(actor: Actor, reference: str) -> ServiceRequest | None:
    return (
        requests.visible_to(actor.access, TRAINING)
        .filter(reference=reference)
        .select_related("department")
        .first()
    )


def _next_after(actor: Actor, case: ServiceRequest) -> ServiceRequest | None:
    """The next request this person can answer: of the same tab first."""
    waiting = requests.visible_to(actor.access, TRAINING).exclude(pk=case.pk)
    first = "decide" if case.asks else "approve"
    for tab in sorted(_WORK, key=lambda one: one != first):
        for found in requests.in_tab(waiting, tab)[:20]:
            if requests.may_answer(actor.access, TRAINING, found):
                return found
    return None


def _draw_case(
    request: HttpRequest,
    actor: Actor,
    case: ServiceRequest,
    *,
    refused: Refused | None = None,
    action: str = "",
    beside: bool = False,
) -> HttpResponse:
    """The page of a request, or the part of it that stands beside the list."""
    language = pages.language(request)
    shown = drawing.staff_case(case, actor.access, language)
    values = {
        "name_ar": shown["name_ar"],
        "organisation": shown["organisation"],
        "code": "",
        "note": "",
        "withdraw_reason": "",
    }
    if refused:
        values |= {name: str(request.POST[name]) for name in values if name in request.POST}
    return render(
        request,
        "core/partials/training_beside.html" if beside else "core/training_request.html",
        pages.context(
            request,
            WORDS,
            case=shown,
            open=action,
            values=values,
            wrong=WORDS.fields(refused, language) if refused else {},
            problem=WORDS.refusal(refused, language) if refused else "",
            back_reasons=drawing.reasons("back", language, other_summer=shown["other_summer"]),
            refuse_reasons=drawing.reasons("refuse", language),
        ),
        status=refused.status if refused else 200,
    )


@never_cache
@require_GET
def case_view(request: HttpRequest, reference: str) -> HttpResponse:
    actor = _begin(request)
    if isinstance(actor, HttpResponse):
        return actor
    case = _case_of(actor, reference)
    if case is None:
        return _not_found(request)
    pages.audit(request, "training.view", case)
    return _draw_case(request, actor, case, beside=request.GET.get("beside") in ("1", "first"))


def _back_to_list(typed: str, **more: str) -> HttpResponse:
    """The list that somebody answered beside, narrowed as it was: by what the list itself is
    narrowed by, and nothing else."""
    asked = QueryDict(typed.lstrip("?")[:1000])
    kept = {name: asked[name] for name in _NARROWED if asked.get(name)}
    return redirect(f"{reverse('training_letters')}?{urlencode(kept | more)}")


@never_cache
@require_POST
def action_view(request: HttpRequest, reference: str) -> HttpResponse:
    """Approve, correct, send back, refuse or withdraw: by the button that was pressed."""
    actor = _begin(request)
    if isinstance(actor, HttpResponse):
        return actor
    case = _case_of(actor, reference)
    if case is None:
        return _not_found(request)
    guards.keep_same(request)
    language, version = pages.language(request), pages.version_of(request)
    post = request.POST

    def answer(status: str) -> object:
        return service.answer(
            actor,
            reference,
            version,
            status=status,
            code=str(post.get("code") or ""),
            note=str(post.get("note") or ""),
        )

    doing: dict[str, tuple[Callable[[], object], str]] = {
        "approve": (
            lambda: service.approve(
                actor,
                reference,
                version,
                looked_up=bool(post.get("looked_up")),
                site=site_of(request),
            ),
            "staff_ISSUED",
        ),
        "correct": (lambda: service.correct(actor, reference, version, post), "staff_CORRECTED"),
        "send_back": (lambda: answer(S.SENT_BACK), "staff_SENT_BACK"),
        "refuse": (lambda: answer(S.REFUSED), "staff_REFUSED"),
        "withdraw": (
            lambda: service.withdraw(
                actor, reference, version, reason=str(post.get("withdraw_reason") or "")
            ),
            "staff_WITHDRAWN",
        ),
    }
    action = str(post.get("action") or "")
    if action not in doing:
        return _not_found(request)
    act, said = doing[action]
    try:
        act()
    except Refused as refused:
        pages.audit(request, f"training.{action}", case, refused=refused)
        case = _case_of(actor, reference)
        if case is None:
            return _not_found(request)
        return _draw_case(request, actor, case, refused=refused, action=action)
    pages.audit(request, f"training.{action}", case)
    text = (
        WORDS.text(said, language, reference=bdi(reference))
        if "{reference}" in WORDS.words[said][0]
        else WORDS.text(said, language)
    )
    pages.leave(request, text)
    stays = action in ("correct", "withdraw")
    if "list" in post:
        return _back_to_list(str(post["list"]), **({"open": reference} if stays else {}))
    if stays:
        return redirect("training_request", reference=reference)
    following = _next_after(actor, case)
    if following is None:
        return redirect("training_letters")
    return redirect("training_request", reference=following.reference)


def _letter_of(actor: Actor, reference: str) -> OfficialLetter | None:
    case = _case_of(actor, reference)
    if case is None:
        return None
    return OfficialLetter.objects.filter(request=case).select_related("file").first()


@never_cache
@require_GET
def file_view(request: HttpRequest, reference: str) -> HttpResponse:
    """An issued letter, as the file it is; a withdrawn one too, for whoever has to look."""
    actor = _begin(request)
    if isinstance(actor, HttpResponse):
        return actor
    letter = _letter_of(actor, reference)
    if letter is None:
        return _not_found(request)
    pages.audit(request, "training.letter_open", letter.request)
    return files.answer(files.bytes_of(letter.file), files.PDF, f"{letter.number}.pdf")


@never_cache
@require_GET
def picture_view(request: HttpRequest, reference: str) -> HttpResponse:
    """The letter as a picture: the issued one, or how it will look."""
    actor = _begin(request)
    if isinstance(actor, HttpResponse):
        return actor
    case = _case_of(actor, reference)
    if case is None:
        return _not_found(request)
    letter = _letter_of(actor, reference)
    language = pages.language(request)
    try:
        if letter is not None:
            picture = letters.picture_of(letter)
        else:
            place = service.place_of_case(case)
            picture = letters.preview(service.body_of(case, place), case.department)
    except Refused as refused:
        message = WORDS.refusal(refused, language)
        return pages.unavailable(request, WORDS, status=refused.status, message=message)
    except letters.LetterFailed:
        message = WORDS.text("refused_LETTER_FAILED", language)
        return pages.unavailable(request, WORDS, status=503, message=message)
    return files.answer(picture, files.PNG)


__all__ = [
    "action_view",
    "approve_view",
    "case_view",
    "file_view",
    "list_view",
    "picture_view",
]
