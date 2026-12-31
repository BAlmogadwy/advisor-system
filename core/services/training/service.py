"""Asking for a training letter, and answering: what the pages do, with every rule once.

A STUDENT sends one request for each letter. It names nobody or one organisation. Where a
condition is missing, the request says why it is sent all the same: the portal shows more, which
the committee looks up, or an exception, which the head of department decides.

THE DEPARTMENT sees the letter as it will be printed. It puts a wrong name or addressee right
itself, approves, sends it back with a reason, or refuses with one. Approving checks the
conditions again: the record may have changed since the request was sent.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Any

from django.db import transaction
from django.utils import timezone

from core.models import (
    Department,
    OfficialLetter,
    Programme,
    ServiceRequest,
    Student,
    StudentArabicName,
)
from core.services import rate_limit
from core.services.access.resolver import SIDES
from core.services.extensions import letters, requests, switches, texts
from core.services.extensions.base import Refused
from core.services.extensions.letters import Body
from core.services.extensions.people import Actor, place_of
from core.services.training import paper, rules
from core.services.training.extension import TRAINING
from core.services.training.setup import KEY, Rule, Setup, is_over, read

logger = logging.getLogger(__name__)

S = ServiceRequest.Status
Asks = ServiceRequest.Asks

ANYBODY, NAMED = "anybody", "named"

#: Why a request comes back, or is refused. The words are in ``words``.
SEND_BACK_REASONS = ("name", "organisation", "record", "reason", "summer", "other")
REFUSE_REASONS = ("conditions", "organisation", "twice", "other")
#: A reason of these alone tells the student nothing: a note has to say it.
NOTE_NEEDED = frozenset({"other"})

#: Where the letters of a department stand for a student.
OPEN, NOT_YET, CLOSED, OFF = "open", "not_yet", "closed", "off"


@dataclass(frozen=True)
class Place:
    """One student, with what their department set for them."""

    student: Student
    department: Department
    programme: str
    side: str
    setup: Setup
    rule: Rule | None
    is_on: bool

    @property
    def offered(self) -> bool:
        return self.is_on and self.rule is not None and self.rule.offered

    def window(self, day: date | None = None) -> str:
        """Whether a letter can be asked for today."""
        day = day or timezone.localdate()
        if not self.offered:
            return OFF
        if self.setup.opens_on and day < self.setup.opens_on:
            return NOT_YET
        return OPEN if self.setup.open_on(day) else CLOSED


def place_of_student(student_id: int) -> Place | None:
    """None: the record is not here, or its programme belongs to no department."""
    student = Student.objects.filter(student_id=student_id).first()
    code = _programme_of(student) if student else ""
    programme = Programme.objects.filter(code=code).select_related("department").first()
    if student is None or programme is None:
        return None
    return _place(student, programme.department, code)


def _programme_of(student: Student) -> str:
    return str(student.program or "").strip().upper()


def moved_to(place: Place) -> str:
    """The programme that the record has for the student now, where it is another one, or ''."""
    now = _programme_of(place.student)
    return "" if now == place.programme else now


def _place(student: Student, department: Department, code: str) -> Place:
    row = switches.row_of(KEY, department)
    setup = read(department, row)
    side = str(student.section or "").strip().upper()
    return Place(
        student=student,
        department=department,
        programme=code,
        side=side if side in SIDES else "",
        setup=setup,
        rule=setup.rules.get(code),
        is_on=switches.enabled() and row.is_on,
    )


def english_name(student: Student) -> str:
    """The name of the record as a letter prints it: single spaces."""
    return " ".join(str(student.name or "").split())


def known_arabic_name(student_id: int) -> str:
    found = StudentArabicName.objects.filter(student_id=student_id).first()
    return found.name_ar if found else ""


def letters_in_use(student_id: int, period: str, *, but: ServiceRequest | None = None) -> int:
    """This summer's requests of a student that wait, came back, or hold a letter that counts."""
    own = requests.own(student_id, KEY).filter(period=period)
    if but is not None:
        own = own.exclude(pk=but.pk)
    waiting = own.filter(status__in=requests.OPEN).count()
    return waiting + letters.counts_now(
        list(OfficialLetter.objects.filter(request__in=own.filter(status=S.APPROVED)))
    )


def standing_of(place: Place, *, but: ServiceRequest | None = None) -> rules.Standing:
    if place.rule is None:
        return rules.Standing(())
    used = letters_in_use(place.student.student_id, place.setup.period, but=but)
    return rules.check(
        place.student.student_id,
        place.rule,
        period=place.setup.period,
        letters=used,
        moved_to=moved_to(place),
    )


# ── What the student types ──────────────────────────────────────


@dataclass(frozen=True)
class Form:
    name_ar: str
    to: str
    organisation: str
    due_on: date | None
    asks: str
    reason: str


def _checked(wrong: dict[str, str], name: str, read_one: Callable[[], str]) -> str:
    try:
        return read_one()
    except Refused as refused:
        wrong[name] = refused.code
        return ""


def _organisation(wrong: dict[str, str], typed: object) -> str:
    found = _checked(wrong, "organisation", lambda: texts.line(typed, most=120))
    if "organisation" not in wrong and not texts.says_something(found):
        wrong["organisation"] = "NEEDED"
    return found


def read_form(typed: Mapping[str, Any], standing: rules.Standing) -> Form:
    """The student's form, or a refusal that names every field that is wrong at once."""
    wrong: dict[str, str] = {}
    name_ar = _checked(wrong, "name_ar", lambda: texts.arabic_name(typed.get("name_ar")))
    to = str(typed.get("to") or "")
    organisation, due_on = "", None
    if to not in (ANYBODY, NAMED):
        wrong["to"] = "NEEDED"
    elif to == NAMED:
        organisation = _organisation(wrong, typed.get("organisation"))
        due_on = _due_day(wrong, str(typed.get("due_on") or "").strip())
    asks, reason = "", ""
    if not standing.is_met:
        asks = str(typed.get("asks") or "")
        allowed = {Asks.EXCEPTION, *([Asks.CORRECTION] if standing.record_only else [])}
        if asks not in allowed:
            wrong["asks"] = "NEEDED"
            asks = ""
        reason = _checked(wrong, "reason", lambda: texts.note(typed.get("reason"), most=600))
        if "reason" not in wrong and len(reason) < 10:
            wrong["reason"] = "SAY_MORE" if reason else "NEEDED"
    if wrong:
        raise Refused("CHECK_FIELDS", status=400, fields=wrong)
    return Form(name_ar, to, organisation, due_on, asks, reason)


def _due_day(wrong: dict[str, str], typed: str) -> date | None:
    if not typed:
        return None
    try:
        day = date.fromisoformat(typed)
    except ValueError:
        wrong["due_on"] = "NOT_A_DAY"
        return None
    today = timezone.localdate()
    if day < today:
        wrong["due_on"] = "DAY_PAST"
    elif day > today + timedelta(days=366):
        wrong["due_on"] = "DAY_TOO_FAR"
    return day


def _spend(budget: str, student_id: int) -> None:
    decision = rate_limit.consume(budget, student_id)
    if not decision.allowed:
        raise Refused("TOO_MANY_TRIES", status=429, wait=decision.retry_after)


def _same_letter(place: Place, form: Form, but: ServiceRequest | None) -> None:
    """The same letter twice is one letter: the one that is there already. One of the programme
    that the student was in before says something else."""
    subject = _subject(form.organisation).casefold()
    own = requests.own(place.student.student_id, KEY).filter(
        period=place.setup.period, programme=place.programme
    )
    for case in own.filter(status__in=(*requests.OPEN, S.APPROVED)):
        if (but is not None and case.pk == but.pk) or case.subject.casefold() != subject:
            continue
        if case.status == S.APPROVED:
            letter = OfficialLetter.objects.filter(request=case).first()
            if letter is None or letters.state_of(letter) != letters.GENUINE:
                continue
        raise Refused("SAME_LETTER", reference=case.reference)


def _subject(organisation: str) -> str:
    return organisation or paper.TO_ANYBODY


def _asked(form: Form) -> dict[str, Any]:
    return {"name_ar": form.name_ar, "to": form.to, "organisation": form.organisation}


def _facts(place: Place, standing: rules.Standing) -> dict[str, Any]:
    return {"name": english_name(place.student), "conditions": standing.kept()}


def _closed(place: Place) -> str:
    """Why a new letter cannot be asked for today, or ''."""
    if not place.offered:
        return "NOT_OFFERED"
    return "" if place.window() == OPEN else "LETTERS_CLOSED"


def _may_send(place: Place | None) -> Place:
    why = _closed(place) if place else "NOT_OFFERED"
    if place is None or why:
        raise Refused(why, status=404 if why == "NOT_OFFERED" else 409)
    return place


def stopped(case: ServiceRequest, place: Place) -> str:
    """Why no letter can come out of this request with what the department has set now, or ''."""
    if place.rule is None:
        return "NOT_OFFERED"
    if case.period != place.setup.period:
        return "OTHER_SUMMER"
    return "LETTERS_OVER" if is_over(place.setup) else ""


def too_late(case: ServiceRequest, place: Place) -> str:
    """Why a request that came back cannot be sent again today, or ''.

    It was asked for in time. So it can be corrected after the last day to ask too, and after the
    service was switched off, as long as a letter can still come out of it. Where another summer
    is set by now it is asked for anew, so that summer has to be open. And who is in another
    programme by now asks there, for a letter that says so.
    """
    if moved_to(place):
        return "OTHER_PROGRAMME"
    why = stopped(case, place)
    return _closed(place) if why == "OTHER_SUMMER" else why


def _lock_student(student_id: int) -> None:
    """Two presses at once: the second waits here, and then finds the letter of the first."""
    list(
        Student.objects.select_for_update().filter(student_id=student_id).values_list("student_id")
    )


@dataclass(frozen=True)
class Site:
    """Where the check page of a letter is found from outside."""

    base: str
    path: Callable[[str], str]


def send(student_id: int, typed: Mapping[str, Any], *, language: str, site: Site) -> ServiceRequest:
    place = _may_send(place_of_student(student_id))
    _spend(rate_limit.SERVICE_REQUEST, student_id)
    with transaction.atomic():
        _lock_student(student_id)
        standing = standing_of(place)
        form = read_form(typed, standing)
        _same_letter(place, form, None)
        case = requests.send(
            TRAINING,
            student_id=student_id,
            department=place.department,
            programme=place.programme,
            side=place.side,
            period=place.setup.period,
            subject=_subject(form.organisation),
            asked=_asked(form),
            facts=_facts(place, standing),
            asks=form.asks,
            reason=form.reason,
            due_on=form.due_on,
            language=language,
        )
    _at_once(place, case, standing, site)
    return case


def _at_once(place: Place, case: ServiceRequest, standing: rules.Standing, site: Site) -> None:
    """A letter to anybody that meets every condition today goes out without waiting, where the
    department said so and somebody has read the name before. Whatever stops it leaves the
    request waiting like any other."""
    if not (
        place.setup.at_once
        and case.asked["to"] == ANYBODY
        and case.asks == Asks.NOTHING
        and all(one.state == rules.MET for one in standing.conditions)
        and known_arabic_name(case.student_id) == case.asked["name_ar"]
        and not _was_told_no(case)
    ):
        return
    try:
        with transaction.atomic():
            locked = requests.take(requests.own(case.student_id, KEY), case.reference, case.version)
            _issue(None, locked, place, site)
    except Refused as refused:
        logger.warning("training: %s was not issued at once: %s", case.reference, refused.code)
    case.refresh_from_db()


def _was_told_no(case: ServiceRequest) -> bool:
    """Whether the department refused this student a letter for this summer, or took one back.
    The next one waits until a person has looked at it."""
    own = requests.own(case.student_id, KEY).filter(period=case.period)
    return (
        own.filter(status=S.REFUSED).exists()
        or OfficialLetter.objects.filter(request__in=own, withdrawn_at__isnull=False).exists()
    )


def send_again(
    student_id: int, reference: str, version: int, typed: Mapping[str, Any]
) -> ServiceRequest:
    """What came back, corrected. It is for the summer that is set now."""
    _spend(rate_limit.SERVICE_REQUEST, student_id)
    with transaction.atomic():
        _lock_student(student_id)
        case = requests.take(requests.own(student_id, KEY), reference, version)
        place = place_of_case(case)
        why = too_late(case, place)
        if why:
            raise Refused(why)
        standing = standing_of(place, but=case)
        form = read_form(typed, standing)
        _same_letter(place, form, case)
        requests.send_again(
            case,
            period=place.setup.period,
            subject=_subject(form.organisation),
            asked=_asked(form),
            facts=_facts(place, standing),
            asks=form.asks,
            reason=form.reason,
            due_on=form.due_on,
        )
    return case


@transaction.atomic
def cancel(student_id: int, reference: str, version: int) -> ServiceRequest:
    case = requests.take(requests.own(student_id, KEY), reference, version)
    requests.cancel(case)
    return case


# ── The letter of a request ─────────────────────────────────────


def place_of_case(case: ServiceRequest) -> Place:
    """The student's place as the request keeps it. A later change of programme moves nothing:
    ``moved_to`` tells of it."""
    student = Student.objects.filter(student_id=case.student_id).first() or Student(
        student_id=case.student_id, name=str(case.facts.get("name") or "")
    )
    return replace(_place(student, case.department, case.programme), side=case.side)


def body_of(case: ServiceRequest, place: Place) -> Body:
    if place.rule is None:
        raise Refused("NOT_OFFERED")
    return paper.body(
        case.department,
        place.setup,
        place.rule,
        student_id=case.student_id,
        side=case.side,
        name_ar=str(case.asked.get("name_ar") or ""),
        name_en=english_name(place.student) or str(case.facts.get("name") or ""),
        organisation=str(case.asked.get("organisation") or ""),
    )


def draft_body(place: Place, typed: Mapping[str, Any]) -> Body:
    """The letter while the student is still typing: what is not there yet shows its place."""

    def shown(name: str, most: int, instead: str) -> str:
        try:
            return texts.line(str(typed.get(name) or "")[: most * 2], most=most) or instead
        except Refused:
            return instead

    if place.rule is None:
        raise Refused("NOT_OFFERED", status=404)
    named = str(typed.get("to") or "") == NAMED
    return paper.body(
        place.department,
        place.setup,
        place.rule,
        student_id=place.student.student_id,
        side=place.side,
        name_ar=shown("name_ar", 80, "………………"),
        name_en=english_name(place.student),
        organisation=shown("organisation", 120, "………………") if named else "",
    )


def _issue(actor: Actor | None, case: ServiceRequest, place: Place, site: Site) -> OfficialLetter:
    now = timezone.now()
    letter = letters.issue(
        actor,
        case,
        body_of(case, place),
        addressee=case.subject,
        valid_until=_valid_until(place.setup),
        site=site.base,
        path=site.path,
    )
    requests.approve(actor, case, now=now)
    if actor is not None:
        StudentArabicName.objects.update_or_create(
            student_id=case.student_id,
            defaults={
                "name_ar": case.asked["name_ar"],
                "confirmed_at": now,
                "confirmed_by_username": actor.username,
            },
        )
    return letter


def _valid_until(setup: Setup) -> date:
    if setup.valid_until is None:
        raise Refused("LETTERS_OVER")
    return setup.valid_until


# ── What the department does ────────────────────────────────────


@transaction.atomic
def approve(
    actor: Actor, reference: str, version: int, *, looked_up: bool, site: Site
) -> OfficialLetter:
    """Sign the letter. Where a condition is missing now, the person has looked it up in the
    portal, or it is an exception that the head of department grants."""
    case = requests.take_to_answer(actor, TRAINING, reference, version)
    place = place_of_case(case)
    why = stopped(case, place)
    if why:
        raise Refused(why)
    standing = standing_of(place, but=case)
    if not standing.is_met and case.asks != Asks.EXCEPTION and not looked_up:
        raise Refused("LOOK_UP_FIRST")
    return _issue(actor, case, place, site)


@transaction.atomic
def correct(actor: Actor, reference: str, version: int, typed: Mapping[str, Any]) -> ServiceRequest:
    """Put the name or the addressee right, without sending the request back."""
    case = requests.take_to_answer(actor, TRAINING, reference, version)
    wrong: dict[str, str] = {}
    name_ar = _checked(wrong, "name_ar", lambda: texts.arabic_name(typed.get("name_ar")))
    organisation = str(case.asked.get("organisation") or "")
    if case.asked.get("to") == NAMED:
        organisation = _organisation(wrong, typed.get("organisation"))
    if wrong:
        raise Refused("CHECK_FIELDS", status=400, fields=wrong)
    before = {
        "name_ar": str(case.asked.get("name_ar") or ""),
        "organisation": str(case.asked.get("organisation") or ""),
    }
    after = {"name_ar": name_ar, "organisation": organisation}
    requests.correct(
        actor,
        case,
        subject=_subject(organisation),
        asked={**case.asked, **after},
        changed={
            name: (before[name], after[name]) for name in after if before[name] != after[name]
        },
    )
    return case


@transaction.atomic
def answer(
    actor: Actor, reference: str, version: int, *, status: str, code: str, note: str
) -> ServiceRequest:
    """Send it back, or refuse it, with a reason from the list."""
    case = requests.take_to_answer(actor, TRAINING, reference, version)
    known = SEND_BACK_REASONS if status == S.SENT_BACK else REFUSE_REASONS
    wrong: dict[str, str] = {}
    if code not in known:
        wrong["code"] = "NEEDED"
    said = _checked(wrong, "note", lambda: texts.note(note, most=400))
    if code in NOTE_NEEDED and not texts.says_something(said) and "note" not in wrong:
        wrong["note"] = "NEEDED"
    if wrong:
        raise Refused("CHECK_FIELDS", status=400, fields=wrong)
    requests.answer(actor, case, status, code=code, note=said, now=timezone.now())
    return case


@transaction.atomic
def withdraw(actor: Actor, reference: str, version: int, *, reason: str) -> ServiceRequest:
    """The letter counts no more. Whoever may answer requests of this programme may do it."""
    case = requests.take(requests.visible_to(actor.access, TRAINING), reference, version)
    if not actor.access.covers(TRAINING.handle, place_of(case)):
        raise Refused("NOT_YOURS", status=403)
    letter = OfficialLetter.objects.select_for_update().filter(request=case).first()
    if letter is None:
        raise Refused("NOT_FOUND", status=404)
    wrong: dict[str, str] = {}
    said = _checked(wrong, "withdraw_reason", lambda: texts.note(reason, most=400))
    if "withdraw_reason" not in wrong and not texts.says_something(said):
        wrong["withdraw_reason"] = "NEEDED"
    if wrong:
        raise Refused("CHECK_FIELDS", status=400, fields=wrong)
    now = timezone.now()
    letters.withdraw(actor, letter, reason=said, now=now)
    requests.letter_withdrawn(actor, case, now=now, reason=said)
    # The name can be what was wrong with it: somebody reads it again before it counts as known.
    StudentArabicName.objects.filter(student_id=case.student_id).delete()
    return case


__all__ = [
    "ANYBODY",
    "CLOSED",
    "NAMED",
    "NOT_YET",
    "NOTE_NEEDED",
    "OFF",
    "OPEN",
    "REFUSE_REASONS",
    "SEND_BACK_REASONS",
    "Place",
    "Site",
    "answer",
    "approve",
    "body_of",
    "cancel",
    "correct",
    "draft_body",
    "english_name",
    "known_arabic_name",
    "place_of_case",
    "place_of_student",
    "send",
    "send_again",
    "standing_of",
    "stopped",
    "too_late",
    "withdraw",
]
