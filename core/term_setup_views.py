"""
core/term_setup_views.py
"Term setup": one guided page for what a department decides before a term's timetable.

Endpoints:
    GET  term_setup_page       – the page; its address says what is being set up, and the step
    POST term_setup_state_view – the numbers of all its steps, for one department and side

NOTHING IS SAVED HERE. The page saves through the addresses that the other screens save through:
the lists of electives (``elective_mapping_set``) and the seat limits (``section_plan_save_limits``).
"""

from __future__ import annotations

from django.contrib.auth.decorators import login_required
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from core.authz import role_required, throttle
from core.services import term_setup
from core.services.access.catalogue import SECTIONS_EDIT, SECTIONS_VIEW, TIMETABLE_EDIT
from core.services.access.resolver import Access, access_of, enabled, pairs_of
from core.services.access.targets import body_of, codes_of
from core.services.elective_lists import sides_to_save
from core.services.elective_validation import ElectiveMappingError
from core.services.rbac import ROLE_GENERAL_ADVISOR
from core.services.real_sections import open_terms
from core.sidebar_context import get_sidebar_context


def _access(request: HttpRequest) -> Access | None:
    """The person's roles; None while the roles are switched off and everybody here may all."""
    return access_of(request.user) if enabled() else None


@login_required(login_url="login")
@role_required(ROLE_GENERAL_ADVISOR)
@never_cache
@require_GET
def term_setup_page(request: HttpRequest) -> HttpResponse:
    access = _access(request)

    def may_see(program: str, side: str) -> bool:
        return access is None or access.covers(SECTIONS_VIEW, pairs_of([program], side))

    now, following = open_terms()
    return render(
        request,
        "core/term_setup.html",
        {
            **get_sidebar_context(request),
            # The next term first: it is the one there is something to set up for.
            "terms": [
                {"year": one.year, "term": one.term, "running": one == now}
                for one in (following, now)
            ],
            "departments": term_setup.departments(may_see),
        },
    )


@role_required(ROLE_GENERAL_ADVISOR)
@require_POST
@throttle(max_calls=120, window_seconds=120)
def term_setup_state_view(request: HttpRequest) -> JsonResponse:
    """What is saved for a setup and what it comes to.

    ``{"year", "semester", "section", "program": "IS,IS2"}``, and ``lists`` while somebody is
    choosing electives: by programme, the list of that side as the save takes it. They are
    counted in the place of the saved ones, and not saved.
    """
    body = body_of(request)
    lists = body.get("lists") or {}
    try:
        setup = term_setup.setup_of(
            body.get("year"),
            body.get("semester"),
            str(body.get("section") or "").strip().upper(),
            codes_of(body.get("program")),
        )
        if not isinstance(lists, dict):
            raise term_setup.SetupError("BAD_LISTS", "lists must be an object.")
        found = term_setup.numbers(setup, lists)
    except ElectiveMappingError as exc:
        return JsonResponse(exc.as_dict(), status=400)
    except term_setup.SetupError as exc:
        return JsonResponse({"ok": False, "code": exc.code, "error": str(exc)}, status=400)
    access = _access(request)
    pairs = pairs_of(setup.programmes, setup.side)
    return JsonResponse(
        {
            "ok": True,
            **found,
            "may": {
                "electives": sides_to_save(access),
                # A limit is saved for each programme on its own, a timetable is made for all.
                "limits": access is None or access.covers_each(SECTIONS_EDIT, pairs),
                "timetable": access is None or access.covers(TIMETABLE_EDIT, pairs),
            },
        }
    )
