"""The door of every address: ``AccessMiddleware`` decides before any page runs.

An address that ``routes`` does not list is refused. A page that checks the area
itself does it with ``guards``; a change it saves without such a check is refused by
the write guard, and a reduced view it forgot to build is refused here.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlencode

from django.db import connection
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.urls import reverse

from core.services.access import refusals
from core.services.access.resolver import Access, access_of, enabled
from core.services.access.routes import Need, need_of
from core.services.access.targets import Place
from core.services.access.write_guard import AccessRevoked, WriteGuard
from core.services.audit import log_audit_event

_READS = frozenset({"GET", "HEAD", "OPTIONS", "TRACE"})


@dataclass
class GateState:
    """What the gate decided for this request; ``guards`` reads and extends it."""

    guard: WriteGuard = field(default_factory=WriteGuard)
    need: Need | None = None
    passed: bool = False
    place: Place | None = None
    #: Not for this account: the page's own older rule words the refusal, and may
    #: say nothing else.
    turned_away: str = ""
    #: Only a part of the thing is covered: the page must build its reduced view.
    partial: bool = False
    partial_built: bool = False


def state_of(request: HttpRequest) -> GateState | None:
    return getattr(request, "access_gate", None)


def passed(request: HttpRequest) -> bool:
    """Whether the gate let this request in. The older checks ask this one question."""
    state = state_of(request)
    return state is not None and state.passed


def refuse(
    request: HttpRequest,
    message: str,
    *,
    code: str = "ACCESS_REFUSED",
    place: Place | None = None,
    status: int = 403,
) -> HttpResponse:
    """Refuse and put it on the record."""
    state = state_of(request)
    name = request.resolver_match.view_name if request.resolver_match else ""
    log_audit_event(
        request,
        action="access.refused",
        status="deny",
        details={
            "view": name,
            "code": code,
            "ability": state.need.ability if state and state.need else "",
            "covers": refusals.describe(place.pairs) if place else "",
        },
        error_text=code,
    )
    return refusals.answer(request, message, code=code, status=status)


class AccessMiddleware:
    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        if not enabled():
            return self.get_response(request)
        state = GateState()
        request.access_gate = state  # type: ignore[attr-defined]
        if request.method in _READS:
            response = self.get_response(request)
        else:
            with connection.execute_wrapper(state.guard):
                response = self.get_response(request)
        if state.guard.refused:
            text = refusals.in_language(request, refusals.CHANGED)
            return refuse(request, text, code="ACCESS_CHANGED")
        if state.turned_away and response.status_code < 300:
            return self._turned_away(request, state)
        if state.partial and not state.partial_built and response.status_code < 400:
            return self._outside(request, access_of(request.user), state)
        return response

    def process_view(
        self,
        request: HttpRequest,
        view_func: Callable[..., Any],
        view_args: tuple[Any, ...],
        view_kwargs: dict[str, Any],
    ) -> HttpResponse | None:
        state = state_of(request)
        if state is None:
            return None
        name = request.resolver_match.view_name if request.resolver_match else None
        need = state.need = need_of(name, request.method)
        if need is None:
            return refuse(
                request, refusals.in_language(request, refusals.NO_ABILITY), code="NOT_LISTED"
            )
        if need.who == "public":
            state.passed = True
            return None
        if not request.user.is_authenticated:
            if need.who != "own":  # a Telegram link opens before signing in
                self._turn_away(state, "SIGN_IN")
            return None
        access = access_of(request.user)
        if not access.kind:
            text = refusals.in_language(request, refusals.NO_ROLE)
            return refuse(request, text, code="NO_ROLE")
        if need.who:
            return self._person(request, need, access, state)
        if access.kind != "staff":
            text = refusals.in_language(request, refusals.STAFF_ONLY)
            return refuse(request, text, code="STAFF_ONLY")
        if not access.has(need.ability):
            text = refusals.in_language(request, refusals.NO_ABILITY)
            return refuse(request, text, code="NO_ABILITY")
        state.guard.user_id = access.user_id
        state.guard.active = True
        if need.at is not None:
            denied = self._place(request, need, access, state, view_kwargs)
            if denied is not None:
                return denied
        elif not need.in_view:
            state.guard.checks.append(lambda now: now.has(need.ability))
        state.passed = True
        return None

    def process_exception(self, request: HttpRequest, error: Exception) -> HttpResponse | None:
        """The write guard stopped the page; ``__call__`` answers and records it."""
        if not isinstance(error, AccessRevoked) or state_of(request) is None:
            return None
        text = refusals.in_language(request, refusals.CHANGED)
        return refusals.answer(request, text, code="ACCESS_CHANGED")

    def _sign_in(self, request: HttpRequest, need: Need) -> HttpResponse:
        if refusals.wants_page(request):
            door = "student_login" if need.who == "student" else "login"
            asked = urlencode({"next": request.get_full_path()}, safe="/")
            return redirect(f"{reverse(door)}?{asked}")
        text = refusals.in_language(request, refusals.SIGN_IN)
        return refusals.answer(request, text, code="SIGN_IN", status=401)

    def _turned_away(self, request: HttpRequest, state: GateState) -> HttpResponse:
        if state.turned_away == "SIGN_IN" and state.need is not None:
            return self._sign_in(request, state.need)
        text = refusals.in_language(request, getattr(refusals, state.turned_away))
        return refuse(request, text, code=state.turned_away)

    @staticmethod
    def _turn_away(state: GateState, code: str) -> None:
        """Nobody to check a change against: the write guard refuses every one."""
        state.turned_away = code
        state.guard.active = True

    def _person(
        self, request: HttpRequest, need: Need, access: Access, state: GateState
    ) -> HttpResponse | None:
        if need.who == "student" and access.kind != "student":
            self._turn_away(state, "STUDENTS_ONLY")
            return None
        if need.who == "staff" and access.kind != "staff":
            text = refusals.in_language(request, refusals.STAFF_ONLY)
            return refuse(request, text, code="STAFF_ONLY")
        state.passed = True
        return None

    def _place(
        self,
        request: HttpRequest,
        need: Need,
        access: Access,
        state: GateState,
        kwargs: dict[str, Any],
    ) -> HttpResponse | None:
        assert need.at is not None  # nosec B101
        find, ability = need.at, need.ability
        covers = access.covers_each if need.each else access.covers
        place = state.place = find(request, kwargs)

        def still(now: Access) -> bool:
            # A thing this request itself deleted is judged by what it covered.
            present = find(request, kwargs)
            if present.exists:
                state.place = present
            last = state.place
            if last is None or not last.exists:
                return False
            return (now.covers_each if need.each else now.covers)(ability, last.pairs)

        state.guard.checks.append(still)
        if not place.exists or covers(ability, place.pairs):
            return None  # the page answers "not found" itself, and can save nothing
        if need.partly and place.pairs and access.touches(ability, place.pairs):
            state.partial = True
            return None
        return self._outside(request, access, state)

    def _outside(self, request: HttpRequest, access: Access, state: GateState) -> HttpResponse:
        place = state.place or Place()
        ability = state.need.ability if state.need else ""
        text = refusals.why_not(access, ability, place, arabic=refusals.is_arabic(request))
        return refuse(request, text, code="OUTSIDE_AREA", place=place)
