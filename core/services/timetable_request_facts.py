"""What a student is told of a request that staff have: who has it, what comes next, until when.

Three facts, each a name and a value, with a line or two under it; what one means stands behind a
sign beside its name. What stands here is said nowhere else on the page. `timetable_request_where`
found out how things are; this module decides what of it is said, in which order, and
`timetable_request_copy` has the words.

OF ANY OTHER REQUEST NOTHING IS TOLD HERE. A question that waits for the student, an answer and a
request that is over are the heading of their page, and what the student can do stands at its foot.

ONLY WHAT IS SO. That the department can answer as well is told only where somebody in charge there
could, and of a term that is no longer planned nothing is said of being late: it is past.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from django.utils import timezone
from django.utils.safestring import SafeString

from core.models import TimetableRequest, TimetableRequestChange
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
}
#: What is done with it until the answer comes. Of a correction its history says enough.
_UNTIL_THEN: Mapping[State, str] = {
    State.WAITING: "next_checked",
    State.GIVEN_BACK: "next_checked",
    State.REPLIED: "next_checked",
    State.PASSED_ON: "next_department",
    State.SENT_BACK: "next_again",
    State.WORKING: "next_together",
}


@dataclass(frozen=True)
class Fact:
    key: str
    label: str
    main: SafeString | str
    #: The sentences under it.
    lines: tuple[SafeString, ...] = ()
    #: What it means.
    about: SafeString | str = ""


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
    """Who has it: a line of its own, or what stands after "is" in a sentence. '' where it is not
    with staff."""
    form = "with" if after_is else "has"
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


def _who(stand: Stand, language: str, *, this_term: bool) -> Fact:
    lines = since(stand, language)
    if this_term and stand.department_helps:
        lines.append(copy.text("next_department_too", language, **_department(stand, language)))
    return Fact(
        "who",
        copy.strings(language)["fact_who"],
        place(stand, language),
        tuple(lines),
    )


def _next(
    case: TimetableRequest,
    changes: Sequence[TimetableRequestChange],
    stand: Stand,
    language: str,
) -> Fact:
    lines = []
    if stand.state == State.WAITING and case.status == S.SUBMITTED:
        lines.append(copy.text("next_not_yet", language))
    if any(change.told_answer for change in changes):
        lines.append(copy.text("next_earlier", language))
    key = _UNTIL_THEN.get(stand.state)
    who = copy.who(stand.department, language)
    return Fact(
        "next",
        copy.strings(language)["fact_next"],
        copy.text("next_answers", language),
        tuple(lines),
        about=copy.text(key, language, **who) if key else "",
    )


def _late(stand: Stand, language: str) -> Fact:
    """From which day it is late, or since which."""
    day = copy.day_html(wait.late_from(timezone.localdate(stand.came)), language)
    if stand.late:
        key, about = "late_since", "by_late_since"
    else:
        key = "late_from"
        about = "by_late_department" if stand.department_would_help else "by_late"
    return Fact(
        key,
        copy.strings(language)[f"fact_{key}"],
        day,
        about=copy.text(about, language, day=day, **_department(stand, language)),
    )


def facts(
    case: TimetableRequest,
    changes: Sequence[TimetableRequestChange],
    stand: Stand,
    language: str,
    *,
    this_term: bool,
) -> list[Fact]:
    """The facts at the top of a request's page while staff have it."""
    if stand.state not in WITH_STAFF:
        return []
    return [
        _who(stand, language, this_term=this_term),
        _next(case, changes, stand, language),
        *([_late(stand, language)] if this_term else []),
    ]


__all__ = ["Fact", "facts", "place", "since"]
