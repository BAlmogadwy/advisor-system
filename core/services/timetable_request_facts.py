"""What a student is told of a request that is not over: who has it, what comes next, until when.

Three facts, each one line and a few short sentences. What stands here is said nowhere else on
the page. `timetable_request_where` found out how things are; this module decides what of it is
said, in which order, and `timetable_request_copy` has the words.

ONLY WHAT IS SO. A sentence that offers something (write a message, report a problem, send
another timetable) stands here only while the service would take it. That the department can answer
as well is told only where somebody in charge there could. Of a term that is no longer planned
nothing is said of being late, or of the last day to change registration: both are past.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from django.utils import timezone
from django.utils.html import format_html
from django.utils.safestring import SafeString

from core.models import TimetableRequest, TimetableRequestChange
from core.services import timetable_request as requests
from core.services import timetable_request_copy as copy
from core.services import timetable_request_wait as wait
from core.services.timetable_request_where import WITH_STAFF, Stand, State

S = TimetableRequest.Status

_SINCE: Mapping[State, str] = {
    State.PASSED_ON: "since_passed_on",
    State.GIVEN_BACK: "since_given_back",
    State.REPLIED: "since_replied",
    State.SENT_BACK: "since_sent_back",
    State.WORKING: "since_working",
    State.CORRECTING: "since_correcting",
    State.ASKED: "since_asked",
    State.ANSWERED: "since_answered",
    State.SETTLED: "since_settled",
}
#: Where it is the student's turn.
_WITH_STUDENT = frozenset({State.ASKED, State.ANSWERED})


@dataclass(frozen=True)
class Fact:
    key: str
    label: str
    #: The line itself, and the sentences below it.
    main: SafeString | str
    lines: tuple[SafeString, ...]


@dataclass(frozen=True)
class Offered:
    """What the student can do now, by the service's own checks."""

    write: bool = False
    report: bool = False
    send: bool = False


def _department(stand: Stand, language: str) -> dict[str, object]:
    """What fills «{department}», and «{Department}» where it opens a sentence."""
    name = stand.place.department[language == "ar"]
    if not name:
        plain = copy.who(True, language)
        return {"department": plain["who"], "Department": plain["Who"]}
    named = {"name": copy.name_html(name)}
    return {
        "department": copy.text("department_named", language, **named),
        "Department": copy.text("department_named_first", language, **named),
    }


def _day(moment: object, language: str) -> SafeString:
    return copy.day_html(timezone.localdate(moment), language)  # type: ignore[arg-type]


def place(stand: Stand, language: str, *, after_is: bool = False) -> SafeString | str:
    """Who has it: a line of its own, or what stands after "is" in a sentence. '' where nobody
    has it any more."""
    form = "with" if after_is else "has"
    if stand.state in _WITH_STUDENT:
        return copy.text(f"{form}_you", language)
    if stand.state not in WITH_STAFF:
        return ""
    if stand.department:
        return copy.text(f"{form}_department", language, **_department(stand, language))
    name = stand.place.advisor
    if not name:
        return copy.text(f"{form}_advisor", language)
    return copy.text(f"{form}_advisor_named", language, name=copy.name_html(name))


def since(stand: Stand, language: str) -> list[SafeString]:
    """How far they are, and since when."""
    said = []
    key = _SINCE.get(stand.state)
    if stand.state == State.PASSED_ON and not stand.passed_by_advisor:
        key = "since_with_them"
    if key:
        said.append(copy.text(key, language, day=_day(stand.since, language)))
    # Of the department nobody can say that "it" has opened something.
    waits = stand.state in WITH_STAFF and not stand.begun and not stand.department
    if waits and stand.state != State.CORRECTING:
        again = "_again" if key else ""
        if stand.opened:
            day = _day(stand.opened, language)
            said.append(copy.text(f"since_opened{again}", language, day=day))
        else:
            said.append(copy.text(f"since_unopened{again}", language))
    return said


def _next(
    case: TimetableRequest,
    changes: Sequence[TimetableRequestChange],
    stand: Stand,
    language: str,
    *,
    this_term: bool,
    can: Offered,
) -> list[SafeString]:
    who = copy.who(stand.department, language)
    said: list[SafeString] = []

    def say(key: str, **params: object) -> None:
        said.append(copy.text(key, language, **params))

    if stand.state == State.ASKED:
        say("next_answer_it", **who)
    elif stand.state not in WITH_STAFF:
        if copy.outcome(changes) == "NONE":
            say("next_reasons")
            if can.report:
                say("next_report")
                if can.send:
                    said.append(format_html("{}", copy.pick(copy.SEND_ANOTHER, language)))
        else:
            say("next_check" if stand.state == State.ANSWERED else "next_confirm")
    elif stand.state == State.WAITING:
        say("next_checked")
        if case.status == S.SUBMITTED:
            say("next_not_yet")
    elif stand.state == State.PASSED_ON:
        say("next_department")
    elif stand.state == State.SENT_BACK:
        say("next_again", **who)
    elif stand.state == State.WORKING:
        say("next_together")
    elif stand.state != State.CORRECTING:
        say("next_goes_on", **who)
    if stand.state in WITH_STAFF:
        if any(change.told_answer for change in changes):
            say("next_earlier")
        if this_term and stand.department_helps:
            say("next_department_too", **_department(stand, language))
    return said


def _dates(
    case: TimetableRequest,
    stand: Stand,
    language: str,
    *,
    this_term: bool,
    last_day: date | None,
    can: Offered,
) -> list[SafeString]:
    said: list[SafeString] = []

    def say(key: str, **params: object) -> None:
        said.append(copy.text(key, language, **params))

    waits = stand.state in WITH_STAFF
    if waits and this_term:
        came = timezone.localdate(stand.came)
        if stand.late:
            say("by_late_since", day=copy.day_html(wait.late_from(came), language))
            if can.write:
                say("by_write")
        else:
            say(
                "by_late_department" if stand.department_would_help else "by_late",
                day=copy.day_html(wait.late_from(came), language),
                **_department(stand, language),
            )
    if can.report:
        say("by_report", day=_day(requests.reopen_until(case), language))
    # That no day is on file helps only somebody who waits.
    if this_term and (waits or last_day is not None):
        said.append(copy.last_day_text(last_day, language))
    if stand.state == State.ASKED and not said:
        say("by_you")
    return said


def facts(
    case: TimetableRequest,
    changes: Sequence[TimetableRequestChange],
    stand: Stand,
    language: str,
    *,
    this_term: bool,
    last_day: date | None,
    can: Offered,
) -> list[Fact]:
    """The three facts at the top of a request's page. None of one that is over."""
    if stand.state == State.OVER:
        return []
    who_has_it = place(stand, language) or copy.text("has_nobody", language)
    dates = _dates(case, stand, language, this_term=this_term, last_day=last_day, can=can)
    found = [
        ("who", who_has_it, since(stand, language)),
        ("next", "", _next(case, changes, stand, language, this_term=this_term, can=can)),
        ("dates", "", dates),
    ]
    return [
        Fact(key, copy.strings(language)[f"fact_{key}"], main, tuple(lines))
        for key, main, lines in found
        if main or lines
    ]


__all__ = ["Fact", "Offered", "facts", "place", "since"]
