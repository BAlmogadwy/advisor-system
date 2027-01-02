"""What the pages of the training letters show, built for the templates.

Nothing is decided here. A page gets sentences and flags and draws them. A name of the staff goes
to the department's pages only: the functions for the student never read one.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from datetime import date, datetime
from typing import Any

from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html
from django.utils.safestring import SafeString

from core.models import (
    Department,
    OfficialLetter,
    ServiceRequest,
    ServiceRequestEvent,
    Student,
)
from core.services.access.resolver import Access
from core.services.extensions import letters, notices, requests, signatures
from core.services.extensions.base import Refused
from core.services.extensions.dates import as_day, told
from core.services.extensions.people import in_area, pairs_of_department, place_of
from core.services.extensions.texts import mixed
from core.services.readable_names import course_name, person_name
from core.services.timetable_feedback_copy import bdi
from core.services.training import paper, rules, service
from core.services.training.extension import TRAINING
from core.services.training.setup import KEY, Setup, filled_in, gregorian_year, year_of
from core.services.training.words import WORDS, days_said

S = ServiceRequest.Status
Asks = ServiceRequest.Asks
Event = ServiceRequestEvent.Kind

#: How a state is coloured: the tones of ``.pill-status``.
_TONES: Mapping[str, str] = {
    "COMMITTEE": "info",
    "HEAD": "info",
    "SENT_BACK": "warning",
    "READY": "ok",
    "REFUSED": "critical",
    "CANCELLED": "",
    "WITHDRAWN": "critical",
    "OVER": "",
}
#: The same for the conditions of a request, all of them together.
_CONDITION_TONES: Mapping[str, str] = {
    rules.MET: "ok",
    rules.SOON: "info",
    rules.MISSING: "warning",
}
#: States that need nothing more from anybody: they fold away once they were read.
_PAST = frozenset({"REFUSED", "CANCELLED", "WITHDRAWN", "OVER"})


def summer_said(period: str, language: str) -> SafeString:
    return WORDS.text("summer", language, year=year_of(period), gregorian=gregorian_year(period))


# ── Conditions ──────────────────────────────────────────────────


def _course_said(code: str, programme: str, language: str) -> SafeString:
    """Data Mining 1 (DS331)"""
    english, arabic = paper.course_name(code, programme)
    name = arabic if language == "ar" and arabic else course_name(english)
    return format_html("{} ({})", name, bdi(code)) if name else bdi(code)


def conditions_said(standing: rules.Standing, programme: str, language: str) -> dict[str, Any]:
    """The conditions as short lines, and what they come to: in a sentence, and in a word or two
    with the lines of those that are not met yet, for a row of the list."""
    rows = []
    for one in standing.conditions:
        about = ""
        if one.key == "hours":
            text = WORDS.text("cond_hours", language, have=one.have, need=one.need)
            about = WORDS.text("cond_hours_about", language) if one.state != rules.MET else ""
        elif one.key == "letters":
            text = WORDS.text("cond_letters", language, have=one.have)
        elif one.key == "programme":
            text = WORDS.text("cond_programme", language, programme=bdi(one.course))
        else:
            key = "cond_passed" if one.key == "passed" else f"cond_course_{one.state}"
            text = WORDS.text(key, language, course=_course_said(one.course, programme, language))
        rows.append({"state": one.state, "text": text, "about": about})
    state = rules.MISSING if standing.missing else rules.SOON if standing.soon else rules.MET
    return {
        "state": state,
        "tone": _CONDITION_TONES[state],
        "title": WORDS.text(state, language),
        "short": WORDS.text(f"short_{state}", language),
        "rows": rows,
        "unmet": [row["text"] for row in rows if row["state"] != rules.MET],
    }


# ── The state of a request ──────────────────────────────────────


def state_of(case: ServiceRequest, letter: OfficialLetter | None) -> str:
    if case.status == S.WAITING:
        return str(case.waits_on)
    if case.status == S.APPROVED and letter is not None:
        found = letters.state_of(letter)
        return "READY" if found == letters.GENUINE else found
    return str(case.status)


def state_said(key: str, language: str) -> dict[str, Any]:
    return {"key": key, "tone": _TONES[key], "text": WORDS.text(f"state_{key}", language)}


def reason_said(case: ServiceRequest, language: str) -> str:
    """Why it came back or was refused, by the list; '' while there is no answer."""
    if not case.answer_code:
        return ""
    kind = "back" if case.status == S.SENT_BACK else "refuse"
    return str(WORDS.text(f"{kind}_{case.answer_code}", language))


def _letters_of(cases: Iterable[ServiceRequest]) -> dict[Any, OfficialLetter]:
    found = OfficialLetter.objects.filter(request__in=[one.pk for one in cases])
    return {one.request_id: one for one in found.defer("content")}


# ── The student's page ──────────────────────────────────────────


def form_of(
    language: str,
    *,
    key: str,
    typed: Mapping[str, Any],
    standing: rules.Standing,
    english: str,
    refused: Refused | None = None,
) -> dict[str, Any]:
    """The form of one letter, with what was typed and what is wrong with it."""
    wrong = WORDS.fields(refused, language) if refused else {}
    names = ("name_ar", "to", "organisation", "due_on", "asks", "reason")
    return {
        "id": key,
        **{name: str(typed.get(name) or "") for name in names},
        "wrong": wrong,
        "asks_open": not standing.is_met,
        "asks_correction": standing.record_only,
        "name_hint": WORDS.text("name_ar_hint", language, name=bdi(english)) if english else "",
        "today": timezone.localdate().isoformat(),
    }


def student_card(
    case: ServiceRequest, letter: OfficialLetter | None, language: str
) -> dict[str, Any]:
    key = state_of(case, letter)
    lines = []
    if case.status in requests.OPEN:
        lines.append(WORDS.text("sent_on", language, day=told(case.waiting_since, language)))
    if key == "COMMITTEE":
        lines.append(WORDS.text("answers_when", language))
        if notices.on():
            lines.append(WORDS.text("mail_tells", language))
    elif key == "READY" and letter:
        lines.append(WORDS.text("valid_until", language, day=told(letter.valid_until, language)))
    elif key == "OVER" and letter:
        lines.append(WORDS.text("ended_on", language, day=told(letter.valid_until, language)))
    elif key == "WITHDRAWN" and letter:
        lines.append(WORDS.text("withdrawn_on", language, day=told(letter.withdrawn_at, language)))
    unread = _unread(case)
    return {
        "reference": case.reference,
        "version": case.version,
        "subject": mixed(case.subject),
        "state": state_said(key, language),
        "lines": lines,
        "reason": reason_said(case, language),
        "note": letter.withdraw_reason if key == "WITHDRAWN" and letter else case.answer_note,
        "unread": unread,
        "past": key in _PAST and not unread,
        "can_cancel": case.status in requests.OPEN,
        "letter_url": reverse("student_training_letter", args=[case.reference])
        if key == "READY"
        else "",
        "form": None,
        "too_late": "",
    }


def _typed_before(case: ServiceRequest) -> dict[str, str]:
    """What a request that came back was sent with, to be corrected."""
    return {
        **{name: str(value or "") for name, value in case.asked.items()},
        "due_on": case.due_on.isoformat() if case.due_on else "",
        "asks": case.asks,
        "reason": case.reason,
    }


def _to_correct(
    case: ServiceRequest,
    card: dict[str, Any],
    language: str,
    *,
    typed: Mapping[str, Any] | None,
    refused: Refused | None,
) -> None:
    """Puts the form on the card of a request that came back, filled in as it was sent, or says
    why it is too late for a correction."""
    place = service.place_of_case(case)
    why = service.too_late(case, place)
    if why:
        card["too_late"] = WORDS.text(f"refused_{why}", language)
        return
    if case.period != place.setup.period:
        summer = summer_said(place.setup.period, language)
        card["lines"].append(WORDS.text("for_summer", language, summer=summer))
    card["form"] = form_of(
        language,
        key=case.reference,
        typed=typed if typed is not None else _typed_before(case),
        standing=service.standing_of(place, but=case),
        english=service.english_name(place.student),
        refused=refused,
    )


def _window_said(place: service.Place, language: str) -> dict[str, Any]:
    state, setup = place.window(), place.setup
    key, day = {
        service.OPEN: ("open_until", setup.closes_on),
        service.NOT_YET: ("opens_on", setup.opens_on),
        service.CLOSED: ("closed_on", setup.closes_on),
        service.OFF: ("refused_NOT_OFFERED", None),
    }[state]
    text = WORDS.text(key, language, day=told(day, language)) if day else WORDS.text(key, language)
    return {"state": state, "text": text}


def student_page(
    student_id: int,
    language: str,
    *,
    typed: Mapping[str, Any] | None = None,
    refused: Refused | None = None,
    about: str = "",
) -> dict[str, Any] | None:
    """Everything on the page, or None where there is nothing for this student. ``about``: the
    number of the request whose form was refused; '' for the form of a new letter."""
    place = service.place_of_student(student_id)
    cases = list(requests.own(student_id, KEY))
    if (place is None or not place.offered) and not cases:
        return None
    kept = _letters_of(cases)
    cards = [student_card(case, kept.get(case.pk), language) for case in cases]
    # What came back can be finished whatever happened since: it hangs on neither the last day
    # to ask nor the switch of the department.
    for case, card in zip(cases, cards, strict=True):
        if case.status == S.SENT_BACK:
            mine = about == case.reference
            _to_correct(
                case,
                card,
                language,
                typed=typed if mine else None,
                refused=refused if mine else None,
            )
    page: dict[str, Any] = {
        "cards": [one for one in cards if not one["past"]],
        "earlier": [one for one in cards if one["past"]],
        "form": None,
        "window": {"state": service.OFF, "text": WORDS.text("refused_NOT_OFFERED", language)},
        "summer": "",
        "note": "",
        "conditions": None,
    }
    if place is None or not place.offered:
        return page
    english = service.english_name(place.student)
    page |= {
        "window": _window_said(place, language),
        "summer": summer_said(place.setup.period, language),
        "note": place.setup.note,
    }
    standing = service.standing_of(place)
    page["conditions"] = conditions_said(standing, place.programme, language)
    if page["window"]["state"] != service.OPEN:
        return page
    fresh = {"name_ar": service.known_arabic_name(student_id), "to": service.ANYBODY}
    if not fresh["name_ar"] and cases:
        fresh["name_ar"] = str(cases[0].asked.get("name_ar") or "")
    page["form"] = form_of(
        language,
        key="new",
        typed=typed if not about and typed is not None else fresh,
        standing=standing,
        english=english,
        refused=refused if typed is not None and not about else None,
    )
    page["form_open"] = not page["cards"] or (typed is not None and not about)
    return page


def home_entry(student_id: int, language: str) -> dict[str, Any] | None:
    """The line on the home page: the newest answer that was not read yet."""
    case = requests.unseen(student_id).filter(extension=KEY).first()
    if case is None:
        return None
    key = state_of(case, OfficialLetter.objects.filter(request=case).defer("content").first())
    if f"home_{key}" not in WORDS.words:
        return None
    return {
        "kind": "answer",
        "title": WORDS.text(f"home_{key}", language),
        "body": WORDS.text("home_to", language, to=mixed(case.subject)),
        "url": reverse("student_training"),
        "link": WORDS.text("home_open", language),
    }


def _unread(case: ServiceRequest) -> bool:
    return case.told_at is not None and (case.seen_at is None or case.seen_at < case.told_at)


def asked_rows(student_id: int, language: str) -> list[dict[str, Any]]:
    """A row for each letter a student asked for, among all they asked for."""
    cases = list(requests.own(student_id, KEY))
    kept = _letters_of(cases)
    rows = []
    for case in cases:
        state = state_said(state_of(case, kept.get(case.pk)), language)
        rows.append(
            {
                "reference": case.reference,
                "url": reverse("student_training"),
                "title": mixed(case.subject),
                "state": str(state["text"]),
                # That it waits for the department is no news among all that a student asked for.
                "tone": "" if state["tone"] == "info" else str(state["tone"]),
                "sent": case.created_at,
                "unread": _unread(case),
            }
        )
    return rows


# ── The department's list ───────────────────────────────────────


def waits_said(since: datetime | None, language: str) -> str:
    days = (timezone.localdate() - as_day(since)).days if since else 0
    return days_said(days, language) if days > 0 else str(WORDS.text("waits_today", language))


def due_said(day: date | None, language: str) -> dict[str, Any] | None:
    """The day a company stops taking letters, and how near it is."""
    if day is None:
        return None
    left = (day - timezone.localdate()).days
    if left < 0:
        more = WORDS.text("due_past", language)
    elif left == 0:
        more = WORDS.text("due_today", language)
    else:
        more = WORDS.text("due_days", language, days=days_said(left, language, after=True))
    return {"day": told(day, language), "more": more, "soon": left <= 3}


def english_names(student_ids: Iterable[int]) -> dict[int, str]:
    found = Student.objects.filter(student_id__in=set(student_ids)).values_list(
        "student_id", "name"
    )
    return {number: " ".join(str(name or "").split()) for number, name in found}


def names_said(arabic: str, english: str, language: str) -> dict[str, str]:
    """A student by the name that the page reads in, and the other one beside it. The letter has
    both, the English one as the record writes it."""
    readable = person_name(english)
    first, second = (arabic, readable) if language == "ar" else (readable, arabic)
    return {"name": first or second, "other_name": second if first else ""}


def staff_rows(cases: Sequence[ServiceRequest], language: str) -> list[dict[str, Any]]:
    """One row for each request. The conditions are the ones it was sent with: the page of the
    request, and the approval, look again."""
    names, kept = english_names(one.student_id for one in cases), _letters_of(cases)
    rows = []
    for case in cases:
        letter = kept.get(case.pk)
        standing = rules.from_kept(case.facts.get("conditions") or [])
        arabic = str(case.asked.get("name_ar") or "")
        english = names.get(case.student_id) or str(case.facts.get("name") or "")
        rows.append(
            {
                "reference": case.reference,
                "pick": f"{case.reference}.{case.version}",
                "url": reverse("training_request", args=[case.reference]),
                **names_said(arabic, english, language),
                "student_id": case.student_id,
                "programme": case.programme,
                "to": case.subject,
                "subject": mixed(case.subject),
                "due": due_said(case.due_on, language),
                "waits": waits_said(case.waiting_since, language),
                "conditions": conditions_said(standing, case.programme, language),
                "wants": WORDS.text(f"wants_{case.asks}", language) if case.asks else "",
                "asked_reason": case.reason,
                "reason": reason_said(case, language),
                "told": told(case.told_at, language),
                "state": state_said(state_of(case, letter), language),
                "file_url": reverse("training_letter_file", args=[case.reference])
                if letter
                else "",
            }
        )
    return rows


def no_signature(access: Access, language: str) -> list[dict[str, Any]]:
    """The departments of a person whose letters cannot be signed now, and why. Only where
    something waits: a department that has not begun needs no warning."""
    waiting = ServiceRequest.objects.filter(
        in_area(access, TRAINING.handle), extension=KEY, status=S.WAITING
    )
    found = []
    for department in Department.objects.filter(pk__in=waiting.order_by().values("department")):
        why = signatures.state_of(department)[1]
        if why:
            reason = WORDS.text(f"why_{why}", language)
            found.append(
                {
                    "department": department.name_ar if language == "ar" else department.name,
                    "text": WORDS.text("no_signature", language, why=reason),
                    "url": settings_url(access, department),
                }
            )
    return found


def settings_url(access: Access, department: Department) -> str:
    """The settings of a department, for whoever may open them."""
    if not access.covers(TRAINING.manage, pairs_of_department(department)):
        return ""
    return reverse(TRAINING.settings_page, args=[department.code.lower()])


# ── One request, for the department ─────────────────────────────


def _event_said(event: ServiceRequestEvent, language: str) -> dict[str, Any]:
    key = f"event_{event.kind}"
    if event.kind == Event.APPROVED and not event.actor_username:
        key = "event_APPROVED_itself"
    name = bdi(event.actor_username)
    sentence = WORDS.words[key][0]
    text = (
        WORDS.text(key, language, name=name) if "{name}" in sentence else WORDS.text(key, language)
    )
    more = []
    reason = event.data.get("reason")
    if reason:
        kind = "back" if event.kind == Event.SENT_BACK else "refuse"
        more.append(WORDS.text(f"{kind}_{reason}", language))
    if event.data.get("period"):
        more.append(summer_said(str(event.data["period"]), language))
    for field, pair in (event.data.get("changed") or {}).items():
        change = WORDS.text(
            "was_now",
            language,
            before=mixed(pair[0]),
            after=mixed(pair[1]),
        )
        more.append(format_html("{}: {}", WORDS.text(f"changed_{field}", language), change))
    return {
        "text": text,
        "day": told(event.created_at, language),
        "time": timezone.localtime(event.created_at).strftime("%H:%M"),
        "more": more,
        "note": event.note,
    }


def staff_case(case: ServiceRequest, access: Access, language: str) -> dict[str, Any]:
    """One request as the department works on it."""
    place = service.place_of_case(case)
    letter = OfficialLetter.objects.filter(request=case).defer("content").first()
    waiting = case.status == S.WAITING
    standing = (
        service.standing_of(place, but=case)
        if waiting
        else rules.from_kept(case.facts.get("conditions") or [])
    )
    may = waiting and requests.may_answer(access, TRAINING, case)
    why_not = ""
    if waiting and not may:
        head = case.waits_on == ServiceRequest.Desk.HEAD and access.covers(
            TRAINING.handle, place_of(case)
        )
        why_not = WORDS.text("head_decides" if head else "only_reads", language)
    unsigned = ""
    if may:
        why = signatures.why_not(signatures.current(case.department), place_of(case))
        if why:
            reason = WORDS.text(f"why_{why}", language)
            unsigned = WORDS.text("no_signature", language, why=reason)
    stopped = service.stopped(case, place) if may else ""
    name_ar = str(case.asked.get("name_ar") or "")
    name_en = service.english_name(place.student)
    exception = case.asks == Asks.EXCEPTION
    return {
        "reference": case.reference,
        "version": case.version,
        "subject": mixed(case.subject),
        "named": case.asked.get("to") == service.NAMED,
        "organisation": str(case.asked.get("organisation") or ""),
        "name_ar": name_ar,
        "name_en": name_en,
        **names_said(name_ar, name_en, language),
        "name_known": waiting
        and bool(name_ar)
        and service.known_arabic_name(case.student_id) == name_ar,
        "student_id": case.student_id,
        "programme": case.programme,
        "summer": summer_said(case.period, language),
        "due": due_said(case.due_on, language),
        "sent": told(case.created_at, language),
        "waits": waits_said(case.waiting_since, language) if waiting else "",
        "state": state_said(state_of(case, letter), language),
        "conditions": conditions_said(standing, case.programme, language),
        "says": WORDS.text(f"says_{case.asks}", language) if case.asks else "",
        "said": case.reason,
        "reason": reason_said(case, language),
        "note": letter.withdraw_reason
        if letter is not None and letter.withdrawn_at
        else case.answer_note,
        "may": may,
        "why_not": why_not,
        "unsigned": unsigned,
        "settings_url": settings_url(access, case.department) if unsigned else "",
        "stopped": WORDS.text(f"refused_{stopped}", language) if stopped else "",
        "other_summer": stopped == "OTHER_SUMMER",
        "look_up": may and not standing.is_met and not exception,
        "approve": WORDS.text("approve_exception" if exception else "approve", language),
        "may_withdraw": letter is not None
        and letter.withdrawn_at is None
        and access.covers(TRAINING.handle, place_of(case)),
        "picture_url": reverse("training_letter_picture", args=[case.reference])
        if waiting or letter
        else "",
        "file_url": reverse("training_letter_file", args=[case.reference]) if letter else "",
        "history": [
            _event_said(one, language) for one in case.events.order_by("-created_at", "-pk")
        ],
    }


def reasons(kind: str, language: str, *, other_summer: bool = False) -> list[dict[str, str]]:
    """The list of reasons, for sending back ("back") or refusing ("refuse"). That it was for
    another summer is the first one where it is so, and stands nowhere else."""
    codes = list(service.SEND_BACK_REASONS if kind == "back" else service.REFUSE_REASONS)
    if "summer" in codes:
        codes.remove("summer")
        codes[:0] = ["summer"] if other_summer else []
    return [{"code": one, "text": str(WORDS.text(f"{kind}_{one}", language))} for one in codes]


# ── An invented student, for the settings ───────────────────────


def example_place(
    department: Department, setup: Setup, programme: str = "", side: str = "F"
) -> service.Place:
    """A student who does not exist, in a programme that takes part. Until the department has saved
    its dates, they see the suggested ones."""
    codes = sorted(setup.offered) or sorted(setup.rules)
    code = programme if programme in codes else (codes[0] if codes else "")
    return service.Place(
        student=Student(student_id=4400000, name=WORDS.words["example_name"][0], program=code),
        department=department,
        programme=code,
        side=side,
        setup=filled_in(setup),
        rule=setup.rules.get(code),
        is_on=True,
    )


def example_standing(place: service.Place) -> rules.Standing:
    if place.rule is None:
        return rules.Standing(())
    rows = []
    if place.rule.hours:
        need = place.rule.hours
        rows.append(rules.Condition("hours", rules.MET, have=need + 8, need=need))
    rows += [rules.Condition("course", rules.MET, course=code) for code in place.rule.needed]
    return rules.Standing(tuple(rows))


def example_typed() -> dict[str, str]:
    return {"name_ar": WORDS.words["example_name_ar"][1], "to": service.ANYBODY}


def longest_example(
    department: Department, setup: Setup, programme: str
) -> tuple[service.Place, dict[str, str]]:
    """The student and the company with the longest names a letter can have. A company in Latin
    capitals takes the most room."""
    place = example_place(department, setup, programme)
    place.student.name = " ".join(["ABDULRAHMAN"] * 6)
    return place, {
        "name_ar": ("عبدالرحمن " * 8)[:79].strip(),
        "to": service.NAMED,
        "organisation": ("INTERNATIONAL " * 9)[:119].strip(),
    }


def example_page(place: service.Place, language: str) -> dict[str, Any]:
    """The student's page for the invented student."""
    return {
        "cards": [],
        "earlier": [],
        "window": _window_said(place, language),
        "summer": summer_said(place.setup.period, language),
        "note": place.setup.note,
        "conditions": conditions_said(example_standing(place), place.programme, language),
        "form": form_of(
            language,
            key="new",
            typed=example_typed(),
            standing=example_standing(place),
            english=service.english_name(place.student),
        ),
        "form_open": True,
    }


__all__ = [
    "conditions_said",
    "due_said",
    "example_page",
    "example_place",
    "example_typed",
    "home_entry",
    "longest_example",
    "names_said",
    "no_signature",
    "reasons",
    "settings_url",
    "staff_case",
    "staff_rows",
    "state_of",
    "state_said",
    "student_page",
    "summer_said",
    "waits_said",
]
