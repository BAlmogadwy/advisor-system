"""The settings of training letters for one department, and what they look like.

Each part is saved by itself, and every field holds something before anybody types. The signature
and the paper belong to the department and serve every extension (``extension_pages``).

The page as a student sees it, and the letter beside the settings, are drawn for an invented
student by the same code that serves the real ones.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from core import extension_pages as pages
from core.models import Department
from core.services.access import catalogue as can
from core.services.access import guards
from core.services.access import people as accounts
from core.services.extensions import files, letters, signatures, switches
from core.services.extensions.base import Refused
from core.services.extensions.people import (
    actor_of,
    covers_department,
    departments,
    pairs_of_department,
)
from core.services.training import page as drawing
from core.services.training import service, setup
from core.services.training.extension import TRAINING
from core.services.training.words import WORDS

#: The four parts that have to be done before it can be on, in their order on the page.
NEEDED = ("dates", "rules", "text", "signature")
#: The parts that change what stands on the page, or how much room it has.
_ON_PAPER = ("rules", "text", "signature", "paper", "paper-end")


def _begin(
    request: HttpRequest, department: str, ability: str = TRAINING.manage
) -> Department | HttpResponse:
    where = pages.department_of(department)
    if where is None or not switches.enabled():
        return pages.unavailable(request, WORDS)
    denied = guards.check_pairs(request, ability, pairs_of_department(where))
    return denied if denied is not None else where


def _look(request: HttpRequest, department: str) -> tuple[Department, str] | HttpResponse:
    """For the pictures of a department: its services show them to whoever sees one side of it
    too. With the side of the invented student, which is one that this person sees."""
    where = pages.department_of(department)
    if where is None or not switches.enabled():
        return pages.unavailable(request, WORDS)
    mine, pairs = guards.access(request), pairs_of_department(where)
    if where not in departments(mine, [can.EXTENSIONS_VIEW]):
        denied = guards.check_pairs(request, can.EXTENSIONS_VIEW, pairs)
        return denied if denied is not None else pages.unavailable(request, WORDS)
    women = any(
        side == "F" and mine.touches(can.EXTENSIONS_VIEW, {(code, side)}) for code, side in pairs
    )
    return where, "F" if women else "M"


def _values(values: setup.Setup) -> dict[str, Any]:
    """What the fields hold before anybody types: the saved values, or something to start from."""
    begun = setup.filled_in(values)
    found = {name: str(getattr(begun, name)) for name in ("opens_on", "closes_on", "valid_until")}
    found |= {
        "period": values.period,
        "department_line": values.department_line,
        "before": values.before,
        "after": values.after,
        "note": values.note,
        "at_once": "1" if values.at_once else "",
    }
    return found


#: The fields of one programme's conditions beside each other, and how they are typed.
_CELLS = (
    ("course", "", 20),
    ("hours", "number", 0),
    ("needed", "", 80),
    ("training_hours", "number", 0),
    ("weeks", "number", 0),
)


def _rules(
    values: setup.Setup, typed: Mapping[str, Any] | None, wrong: Mapping[str, Any], language: str
) -> list[dict[str, Any]]:
    """The conditions of each programme: as they are kept, or as they were typed."""
    rows = []
    for code, rule in values.rules.items():
        kept = {
            "offered": "1" if rule.offered else "",
            "course": rule.course,
            "hours": str(rule.hours),
            "needed": ", ".join(rule.needed),
            "training_hours": str(rule.training_hours),
            "weeks": str(rule.weeks),
            "fields": rule.fields,
        }
        if typed is not None:
            kept = {name: str(typed.get(f"{code}-{name}") or "") for name in kept}
        rows.append(
            {
                "code": code,
                "offered": kept["offered"],
                "fields": kept["fields"],
                "fields_name": f"{code}-fields",
                "fields_wrong": wrong.get(f"{code}-fields", ""),
                "cells": [
                    {
                        "name": f"{code}-{name}",
                        "label": WORDS.text(f"set_{name}", language),
                        "value": kept[name],
                        "wrong": wrong.get(f"{code}-{name}", ""),
                        "kind": kind,
                        "most": most,
                    }
                    for name, kind, most in _CELLS
                ],
            }
        )
    return rows


def _committee(department: Department, language: str) -> list[str]:
    """The people who hold the committee's role here, by their names."""
    wanted = accounts.Filters(
        role=str(can.Role.TRAINING_COMMITTEE), department=department.code, state="on"
    )
    found = accounts.lines(list(accounts.accounts(wanted)[:40]), arabic=language == "ar")
    return [str(one["name"] or one["username"]) for one in found]


def _draw(
    request: HttpRequest, where: Department, *, part: str = "", refused: Refused | None = None
) -> HttpResponse:
    language = pages.language(request)
    row = switches.row_of(setup.KEY, where)
    values = setup.read(where, row)
    typed = request.POST if refused is not None else None
    wrong = pages.marked(request, WORDS, refused)
    shown = _values(values)
    until = shown["valid_until"]
    if typed is not None and part in ("dates", "text", "work"):
        shown |= {name: str(typed.get(name) or "") for name in shown if name in typed}
        if part == "work":
            shown["at_once"] = str(typed.get("at_once") or "")
    left = {one.part: one.words[language == "ar"] for one in TRAINING.missing(where)}
    sign = pages.signature_shown(
        request, where, WORDS, typed if part == "signature" else None, until=until
    )
    paper = pages.paper_shown(where, typed if part == "paper" else None)
    code = where.code.lower()
    # The picture is fetched again only when something on it has changed.
    state = "-".join(
        str(one) for one in (row.version, sign["id"], paper["id"], paper["top"], paper["bottom"])
    )
    return render(
        request,
        "core/training_settings.html",
        pages.context(
            request,
            WORDS,
            department=pages.name_of(where, language),
            code=code,
            version=row.version,
            is_on=row.is_on,
            v=shown,
            rules=_rules(values, typed if part == "rules" else None, wrong, language),
            summers=[
                {"value": one, "text": drawing.summer_said(one, language)}
                for one in sorted({*setup.next_summers(), values.period})
            ],
            steps=[
                {
                    "part": one,
                    "name": WORDS.text(
                        "sign_title" if one == "signature" else f"set_{one}", language
                    ),
                    "done": one not in left,
                }
                for one in NEEDED
            ],
            left=left,
            part=part,
            wrong=wrong,
            problem=WORDS.refusal(refused, language) if refused else "",
            sign=sign,
            paper=paper,
            people=_committee(where, language),
            letter_url=f"{reverse('training_settings_letter', args=[code])}?v={state}",
        ),
        status=refused.status if refused else 200,
    )


@never_cache
@require_GET
def settings_view(request: HttpRequest, department: str) -> HttpResponse:
    where = _begin(request, department)
    return where if isinstance(where, HttpResponse) else _draw(request, where)


@never_cache
@require_POST
def save_view(request: HttpRequest, department: str, part: str) -> HttpResponse:
    """Save one part, and go on to the next one that is not done. After the last of them that is the
    top of the page, where the way to the switch stands."""
    signs = part in ("signature", "signature-end")
    where = _begin(request, department, can.LETTERS_SIGN if signs else TRAINING.manage)
    if isinstance(where, HttpResponse):
        return where
    actor, post = actor_of(request), request.POST
    version, was_ready = pages.version_of(request), not TRAINING.missing(where)

    def keep(read: Callable[[], dict[str, Any]]) -> Callable[[], object]:
        return lambda: switches.save_part(setup.KEY, where, part, lambda _: read(), version=version)

    doing: dict[str, Callable[[], object]] = {
        "dates": keep(lambda: setup.read_dates(post)),
        "rules": keep(lambda: setup.read_rules(where, post)),
        "text": keep(lambda: setup.read_text(post)),
        "work": keep(lambda: setup.read_work(post)),
        "signature": lambda: pages.save_signature(request, actor, where),
        "signature-end": lambda: signatures.end(actor, where),
        "paper": lambda: pages.save_paper(request, actor, where),
        "paper-end": lambda: signatures.end_paper(actor, where),
    }
    if part not in doing:
        return pages.unavailable(request, WORDS)
    try:
        with transaction.atomic():
            doing[part]()
            if part in _ON_PAPER:
                _fits(where, setup.read(where))
    except Refused as refused:
        pages.audit(request, f"training.settings.{part}", refused=refused, department=where.code)
        return _draw(request, where, part=part, refused=refused)
    pages.audit(request, f"training.settings.{part}", department=where.code)
    left = [one.part for one in TRAINING.missing(where)]
    after = next((one for one in NEEDED if one in left), part.partition("-")[0])
    if not left and not was_ready:
        after = ""
    pages.leave(request, WORDS.text("set_saved", pages.language(request)), at=after)
    address = reverse("training_settings", args=[where.code.lower()])
    return redirect(f"{address}#extNotice" if after else address)


def _fits(where: Department, values: setup.Setup) -> None:
    """A text that has no room on the page would stop a letter: it is refused, not kept. Every
    letter has to fit, so the longest names are tried."""
    for code in values.offered:
        place, typed = drawing.longest_example(where, values, code)
        try:
            letters.preview(service.draft_body(place, typed), where)
        except letters.LetterFailed as error:
            raise Refused("LETTER_FAILED", status=500) from error


def _picture(
    request: HttpRequest, where: Department, side: str, values: setup.Setup, programme: object
) -> HttpResponse:
    """The letter for an invented student. The signature is on it only for the person it belongs
    to."""
    place = drawing.example_place(where, values, str(programme or ""), side)
    signature = signatures.current(where)
    signed = (
        signature is not None
        and signature.owner_id == request.user.pk
        and covers_department(guards.access(request), can.LETTERS_SIGN, where)
    )
    try:
        body = service.draft_body(place, drawing.example_typed())
        picture = letters.preview(body, where, signed=signed)
    except Refused as refused:
        message = WORDS.refusal(refused, pages.language(request))
        return pages.unavailable(request, WORDS, status=refused.status, message=message)
    except letters.LetterFailed:
        message = WORDS.text("refused_LETTER_FAILED", pages.language(request))
        return pages.unavailable(request, WORDS, status=503, message=message)
    return files.answer(picture, files.PNG)


@never_cache
@require_GET
def letter_view(request: HttpRequest, department: str) -> HttpResponse:
    """The letter with these settings."""
    found = _look(request, department)
    if isinstance(found, HttpResponse):
        return found
    where, side = found
    return _picture(request, where, side, setup.read(where), request.GET.get("programme"))


@never_cache
@require_POST
def draft_view(request: HttpRequest, department: str) -> HttpResponse:
    """The letter with what is typed now and not saved yet. It is refused where saving would be."""
    begun = _begin(request, department)
    found = begun if isinstance(begun, HttpResponse) else _look(request, department)
    if isinstance(found, HttpResponse):
        return found
    where, side = found
    try:
        values = setup.typed_over(where, request.POST)
        _fits(where, values)
    except Refused as refused:
        message = WORDS.refusal(refused, pages.language(request))
        return pages.unavailable(request, WORDS, status=refused.status, message=message)
    return _picture(request, where, side, values, request.POST.get("programme"))


@never_cache
@require_GET
def example_view(request: HttpRequest, department: str) -> HttpResponse:
    """The student's page of this department, for an invented student."""
    found = _look(request, department)
    if isinstance(found, HttpResponse):
        return found
    where, side = found
    language, values = pages.language(request), setup.read(where)
    place = drawing.example_place(where, values, str(request.GET.get("programme") or ""), side)
    if place.rule is None:
        return pages.unavailable(request, WORDS)
    code = where.code.lower()
    picture = reverse("training_settings_letter", args=[code]) + f"?programme={place.programme}"
    return render(
        request,
        "core/training_example.html",
        pages.context(
            request,
            WORDS,
            page=drawing.example_page(place, language),
            example=picture,
            department=pages.name_of(where, language),
            programmes=sorted(values.offered),
            programme=place.programme,
        ),
    )


__all__ = ["draft_view", "example_view", "letter_view", "save_view", "settings_view"]
