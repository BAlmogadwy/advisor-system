"""What a student asks a department for: the life of a request, the same for every extension.

    sent ──► WAITING ──► APPROVED
               │  ▲  └──► REFUSED
     sent back ▼  │ corrected and sent again
             SENT_BACK
    The student can cancel as long as it is not decided.

WHO HAS IT. A waiting request is at one of two desks. The committee has every request that meets
the conditions and every one that says our copy of the record is older. The head of department has
those that ask for an exception. Whoever may decide on an exception may do the committee's work
too, so a department without a committee is not stuck.

EVERY WRITE locks the request through the scope of the person, refuses one that changed since the
page showed it, and then checks its rule. Two people who press at once cannot both succeed.

The student reads the state, the reason and the note of the last answer, and never a name of the
staff. The history keeps who did what for the department.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from datetime import date, datetime
from typing import Any

from django.db.models import Count, F, Q, QuerySet
from django.utils import timezone

from core.models import (
    Department,
    ServiceRequest,
    ServiceRequestEvent,
    allocate_service_reference,
)
from core.services.access.resolver import Access
from core.services.extensions.base import Extension, Refused
from core.services.extensions.people import Actor, in_area, place_of

S = ServiceRequest.Status
Desk = ServiceRequest.Desk
Asks = ServiceRequest.Asks
Event = ServiceRequestEvent.Kind

#: Not decided yet: the student can still cancel.
OPEN = (S.WAITING, S.SENT_BACK)
#: The student has something new to read.
UNSEEN = Q(told_at__isnull=False) & (Q(seen_at__isnull=True) | Q(seen_at__lt=F("told_at")))

#: The tabs of a department's list, in order. The first one that has something opens.
TABS = ("approve", "decide", "student", "done", "all")

_REFERENCE = re.compile(r"([A-Z]{2,8})[\s-]*(\d{4})[\s-]*(\d{1,9})")


def reference_of(value: object, prefix: str) -> str:
    """A number as people type it ("trn 2027 12") the way it is kept, or ''."""
    found = _REFERENCE.fullmatch(str(value or "").strip().upper())
    if found is None or found[1] != prefix or not str(value).isascii():
        return ""
    return f"{prefix}-{found[2]}-{int(found[3]):05d}"


# ── Reading ─────────────────────────────────────────────────────


def own(student_id: int, extension: str) -> QuerySet[ServiceRequest]:
    """What one student asked for, the newest first."""
    return ServiceRequest.objects.filter(student_id=student_id, extension=extension).order_by(
        "-created_at", "-reference"
    )


def visible_to(access: Access, extension: Extension) -> QuerySet[ServiceRequest]:
    """The requests of a person's area."""
    return ServiceRequest.objects.filter(in_area(access, extension.view), extension=extension.key)


def in_tab(cases: QuerySet[ServiceRequest], tab: str) -> QuerySet[ServiceRequest]:
    """The requests of one tab. What closes first stands on top, then what waits longest."""
    if tab == "all":
        return cases.order_by("-created_at", "-reference")
    if tab == "done":
        return cases.filter(status=S.APPROVED).order_by("-updated_at", "-reference")
    if tab == "student":
        found = cases.filter(status=S.SENT_BACK)
    elif tab == "decide":
        found = cases.filter(status=S.WAITING).exclude(asks=Asks.NOTHING)
    else:
        found = cases.filter(status=S.WAITING, asks=Asks.NOTHING)
    return found.order_by(F("due_on").asc(nulls_last=True), "waiting_since", "reference")


def may_answer(access: Access, extension: Extension, case: ServiceRequest) -> bool:
    """Whether the next step of this request is one this person may take."""
    ability = extension.decide if case.waits_on == Desk.HEAD else extension.handle
    return access.covers(ability, place_of(case))


def waiting_for(access: Access, extension: Extension) -> int:
    """How many requests a person could answer now: the number in the menu, one COUNT."""
    return (
        ServiceRequest.objects.filter(extension=extension.key, status=S.WAITING)
        .filter(
            (Q(waits_on=Desk.COMMITTEE) & in_area(access, extension.handle))
            | (Q(waits_on=Desk.HEAD) & in_area(access, extension.decide))
        )
        .count()
    )


def waiting_in(access: Access, extension: Extension) -> dict[int, int]:
    """How many requests of each department wait for an answer, whoever gives it: one query."""
    waiting = visible_to(access, extension).filter(status=S.WAITING).order_by()
    found = waiting.values_list("department_id").annotate(number=Count("pk"))
    return {department: number for department, number in found if department is not None}


def unseen(student_id: int) -> QuerySet[ServiceRequest]:
    """The requests with something new for this student, the newest answer first."""
    return ServiceRequest.objects.filter(UNSEEN, student_id=student_id).order_by("-told_at")


def mark_seen(student_id: int, extension: str) -> None:
    """The student opened their page and has read every answer on it."""
    ServiceRequest.objects.filter(UNSEEN, student_id=student_id, extension=extension).update(
        seen_at=timezone.now()
    )


# ── Writing ─────────────────────────────────────────────────────


def _event(
    case: ServiceRequest,
    kind: str,
    actor: Actor | None,
    *,
    data: Mapping[str, Any] | None = None,
    note: str = "",
) -> None:
    ServiceRequestEvent.objects.create(
        request=case,
        kind=kind,
        actor_id=actor.user_id if actor else None,
        actor_username=actor.username if actor else "",
        data=dict(data or {}),
        note=note,
    )


def take(scoped: QuerySet[ServiceRequest], reference: str, version: int) -> ServiceRequest:
    """The request under its row lock, as its page showed it. Inside a transaction only."""
    case = scoped.select_for_update().filter(reference=reference).first() if reference else None
    if case is None:
        raise Refused("NOT_FOUND", status=404)
    if case.version != version:
        raise Refused("CHANGED")
    return case


def take_to_answer(
    actor: Actor, extension: Extension, reference: str, version: int
) -> ServiceRequest:
    """The same for the department, where the person may take the next step."""
    case = take(visible_to(actor.access, extension), reference, version)
    if case.status != S.WAITING:
        raise Refused("NOT_WAITING")
    if not may_answer(actor.access, extension, case):
        raise Refused("HEAD_DECIDES" if case.waits_on == Desk.HEAD else "NOT_YOURS", status=403)
    return case


def _save(case: ServiceRequest, **changes: Any) -> None:
    for name, value in changes.items():
        setattr(case, name, value)
    case.version += 1
    case.save()


def send(
    extension: Extension,
    *,
    student_id: int,
    department: Department,
    programme: str,
    side: str,
    period: str,
    subject: str,
    asked: Mapping[str, Any],
    facts: Mapping[str, Any],
    asks: str = "",
    reason: str = "",
    due_on: date | None = None,
    language: str = "",
) -> ServiceRequest:
    """A new request, at the desk it belongs to. The extension has checked everything before."""
    case = ServiceRequest.objects.create(
        reference=allocate_service_reference(extension.prefix),
        extension=extension.key,
        student_id=student_id,
        department=department,
        programme=programme,
        side=side,
        period=period,
        subject=subject,
        asked=dict(asked),
        facts=dict(facts),
        asks=asks,
        reason=reason,
        due_on=due_on,
        waits_on=_desk_for(asks),
        submitted_language=language,
    )
    _event(case, Event.SENT, None, data={"asks": asks} if asks else None, note=reason)
    return case


def _desk_for(asks: str) -> str:
    return Desk.HEAD if asks == Asks.EXCEPTION else Desk.COMMITTEE


def send_again(
    case: ServiceRequest,
    *,
    period: str,
    subject: str,
    asked: Mapping[str, Any],
    facts: Mapping[str, Any],
    asks: str = "",
    reason: str = "",
    due_on: date | None = None,
) -> None:
    """The student corrected what came back. It keeps its number and begins to wait anew. The
    period can be a new one: the history says so."""
    if case.status != S.SENT_BACK:
        raise Refused("NOT_SENT_BACK")
    data = {"asks": asks} if asks else {}
    if period != case.period:
        data["period"] = period
    _save(
        case,
        status=S.WAITING,
        waits_on=_desk_for(asks),
        period=period,
        subject=subject,
        asked=dict(asked),
        facts=dict(facts),
        asks=asks,
        reason=reason,
        due_on=due_on,
        answer_code="",
        answer_note="",
        waiting_since=timezone.now(),
    )
    _event(case, Event.SENT_AGAIN, None, data=data, note=reason)


def cancel(case: ServiceRequest) -> None:
    if case.status not in OPEN:
        raise Refused("ALREADY_DECIDED")
    _save(case, status=S.CANCELLED, waits_on="")
    _event(case, Event.CANCELLED, None)


def correct(
    actor: Actor,
    case: ServiceRequest,
    *,
    subject: str,
    asked: Mapping[str, Any],
    changed: Mapping[str, tuple[str, str]],
) -> None:
    """The department puts a word right itself. The request stays where it is, and the history
    keeps each value before and after."""
    if not changed:
        return
    _save(case, subject=subject, asked=dict(asked))
    _event(
        case,
        Event.CORRECTED,
        actor,
        data={"changed": {name: list(pair) for name, pair in changed.items()}},
    )


def answer(
    actor: Actor, case: ServiceRequest, status: str, *, code: str, note: str, now: datetime
) -> None:
    """Send it back to the student, or refuse it: each with a reason of the extension's list."""
    if status not in (S.SENT_BACK, S.REFUSED):
        raise ValueError(status)
    _save(
        case,
        status=status,
        waits_on="",
        answer_code=code,
        answer_note=note,
        told_at=now,
        emailed_at=None,
        handled_by_id=actor.user_id,
        handled_by_username=actor.username,
    )
    kind = Event.SENT_BACK if status == S.SENT_BACK else Event.REFUSED
    _event(case, kind, actor, data={"reason": code}, note=note)
    _tell_the_student()


def approve(actor: Actor | None, case: ServiceRequest, *, now: datetime, data: Any = None) -> None:
    """It is decided. Without an actor it was approved by itself, as the department set it."""
    _save(
        case,
        status=S.APPROVED,
        waits_on="",
        answer_code="",
        answer_note="",
        told_at=now,
        emailed_at=None,
        handled_by_id=actor.user_id if actor else None,
        handled_by_username=actor.username if actor else "",
    )
    _event(case, Event.APPROVED, actor, data=data)
    if actor is not None:  # otherwise the student is at the page now
        _tell_the_student()


def letter_withdrawn(actor: Actor, case: ServiceRequest, *, now: datetime, reason: str) -> None:
    """The letter of an approved request does not count any more: the student is told."""
    _save(case, told_at=now, emailed_at=None)
    _event(case, Event.WITHDRAWN, actor, note=reason)
    _tell_the_student()


def _tell_the_student() -> None:
    # Imported here: the notices read the requests.
    from core.services.extensions import notices

    notices.announce()


def counts(cases: QuerySet[ServiceRequest], tabs: Iterable[str]) -> dict[str, int]:
    """How many requests each of these tabs holds."""
    return {tab: in_tab(cases, tab).order_by().count() for tab in tabs}


__all__ = [
    "OPEN",
    "TABS",
    "answer",
    "approve",
    "cancel",
    "correct",
    "counts",
    "in_tab",
    "letter_withdrawn",
    "mark_seen",
    "may_answer",
    "own",
    "reference_of",
    "send",
    "send_again",
    "take",
    "take_to_answer",
    "unseen",
    "visible_to",
    "waiting_for",
]
