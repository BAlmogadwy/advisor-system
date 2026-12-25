"""The staff's pages about moving a student to another section: the courses, and one section.

THEY ONLY LOOK. Both are GET and change nothing. No student is moved, asked or told: the portal
is where a section is changed, by the person who read the page.

WHO. Both routes are wrapped in ``login_required(role_required(ROLE_GENERAL_ADVISOR))`` in
urls.py: a head of department and the system administrator. With the roles
(``ACCESS_ROLES_ENABLED``) it is whoever has a role over programmes that shows them students. A
course is about every programme that takes it, so a head sees all its sections with their
numbers, and the names and weeks of the students of their own programmes only. Each look at a
section goes to the audit log with whose week was on the page.
"""

from __future__ import annotations

from typing import Any

from django.http import HttpRequest, HttpResponse, QueryDict
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from core.services import section_moves_copy as copy
from core.services import section_moves_page as pages
from core.services.access.gate import refuse
from core.services.access.refusals import NO_ABILITY, in_language
from core.services.access.resolver import enabled
from core.services.audit import log_audit_event
from core.services.section_register import Register, registered_term
from core.services.timetable_feedback_staff import (
    Staff,
    staff_of,
    why_nothing_is_visible,
)
from core.sidebar_context import get_sidebar_context

#: The longest text the list searches for.
_SEARCH_MAX = 100
_SIDES = ("M", "F")


def _context(request: HttpRequest, language: str, **extra: Any) -> dict[str, Any]:
    return {
        **get_sidebar_context(request),
        "language": language,
        "t": copy.strings(language),
        **extra,
    }


def _unavailable(request: HttpRequest, language: str, *, status: int) -> HttpResponse:
    context = _context(request, language)
    return render(request, "core/section_move_unavailable.html", context, status=status)


def _not_for_them(request: HttpRequest, language: str) -> HttpResponse:
    """role_required has already let only staff through; this is its backstop. With the
    roles it turns away an advisor, who has students and no programme."""
    if enabled():
        return refuse(request, in_language(request, NO_ABILITY))
    return _unavailable(request, language, status=403)


def _query(search: str, side: str) -> str:
    query = QueryDict(mutable=True)
    if search:
        query["q"] = search
    if side:
        query["side"] = side
    return query.urlencode()


@never_cache
@require_GET
def list_view(request: HttpRequest) -> HttpResponse:
    """Every course with a choice of sections."""
    language = copy.language_of(getattr(request, "LANGUAGE_CODE", ""))
    staff = staff_of(request.user)
    if staff is None or not pages.may_look(staff):
        return _not_for_them(request, language)
    t = copy.strings(language)
    search = " ".join(str(request.GET.get("q") or "").replace("\x00", "").split())[:_SEARCH_MAX]
    side = str(request.GET.get("side") or "")
    side = side if side in _SIDES else ""
    term = registered_term()
    # A head without a programme is told why the page is empty.
    unreachable = why_nothing_is_visible(staff)
    everything = _rows(staff, term, language) if term and not unreachable else []
    found = pages.matching(everything, search, language)
    rows = [row for row in found if not side or not row.side or row.side == side]
    lists = [
        {"key": key, "title": t[f"{key}_title"], "note": note, "rows": own}
        for key, note, own in (
            ("own", "", [row for row in rows if row.of_the_college]),
            ("others", t["others_note"], [row for row in rows if not row.of_the_college]),
        )
        if own
    ]
    return render(
        request,
        "core/section_moves.html",
        _context(
            request,
            language,
            term=copy.term_text(*term, language) if term else "",
            unreachable=t.get(f"empty_{unreachable}", "") if unreachable else "",
            sides=[
                {
                    "key": key or "all",
                    "label": t[f"side_{key or 'all'}"],
                    "count": sum(1 for row in found if not key or row.side in (key, "")),
                    "current": key == side,
                    "query": _query(search, key),
                }
                for key in ("", *_SIDES)
            ],
            side=side,
            search=search,
            clear_query=_query("", side),
            lists=lists,
            empty=t["empty_filtered"] if everything else t["empty_all"],
            side_labels={key: t[f"side_{key}"] for key in _SIDES},
        ),
    )


def _rows(staff: Staff, term: tuple[str, str], language: str) -> list[pages.CourseRow]:
    register = Register(*term)
    if pages.looks_at_everybody(staff):
        return pages.course_rows(register, language)
    # A head of department: the courses their own students take.
    seen = register.students_of(pages.students_of(staff))
    return pages.course_rows(register, language, seen=seen)


@never_cache
@require_GET
def section_view(request: HttpRequest, section_id: int) -> HttpResponse:
    """One section: who could leave it, or how somebody who needs a place can have one."""
    language = copy.language_of(getattr(request, "LANGUAGE_CODE", ""))
    staff = staff_of(request.user)
    if staff is None or not pages.may_look(staff):
        return _not_for_them(request, language)
    term = registered_term()
    register = Register(*term) if term else None
    section = register.section(section_id) if register else None
    if register is None or section is None or why_nothing_is_visible(staff):
        return _unavailable(request, language, status=404)
    page = pages.Page(register, section, staff, pages.Asked.read(request.GET), language)
    view = page.view()
    log_audit_event(
        request,
        action="section_moves.section_view",
        status="allow",
        details={
            "section_id": section.id,
            "course": page.code,
            "section": section.label,
            "needs_a_place": page.needy.id if page.needy else None,
            "week_of": page.drawn.id if page.drawn else None,
        },
    )
    return render(request, "core/section_move.html", _context(request, language, page=view))
