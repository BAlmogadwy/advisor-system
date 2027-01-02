"""The sections of one course as a page without a script lists them: when each meets, whether a
seat is free, and whether it goes with the week the student has.

For the page of a course, the student's page of a request and the one staff see. `open_sections`
knows which sections there are, what is known of their seats and what meets what; here are the
words for it, in English and in Arabic.

NOTHING IS PROMISED. A number of seats is told with the day it is from and that the portal
decides, and where no number counts any more the page says who knows.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from functools import cached_property
from typing import Any

from django.utils.html import format_html, format_html_join
from django.utils.safestring import SafeString

from core.models import TimetableRequest, TimetableRequestChange
from core.services import days_said
from core.services import timetable_request as requests
from core.services import timetable_request_checks as checks
from core.services import timetable_request_copy as copy
from core.services.open_sections import (
    ALL_FULL,
    NO_SECTION,
    NOT_PUBLISHED,
    Choice,
    OpenSections,
    Wall,
    beside,
    fewest_free,
)
from core.services.real_sections import Term
from core.services.student_helpers import get_student_passed_and_studying
from core.services.student_home_cards import arabic_count
from core.services.student_plan import (
    PREREQUISITES,
    Refusal,
    held_courses,
    held_rows,
    refusals,
    split_labels,
)
from core.services.student_plan_page import class_times

Classes = Mapping[str, Sequence[Mapping[str, Any]]]
Change = TimetableRequestChange

#: The week a section is compared with: the one asked for, the one the answers to it left, or
#: else the one the student has.
ASKED, ANSWERED, REGISTERED, EXPECTED = "asked", "answered", "registered", "expected"
#: So many sections that could be taken are shown at once.
SHOWN_AT_ONCE = 8
#: And so many are named to staff in one line.
NAMED_TO_STAFF = 4
#: What a student can do with a section, by the words of its button.
BUILD, WRITE = "build_with", "write_that"
#: The problems of a request that another section of the course would solve.
WANTING = (checks.SECTION_GONE, checks.SECTION_NOT_OPEN, checks.SECTION_FULL, checks.CLASH)
#: What `of_request` gives for a request with nothing to show.
NO_SECTIONS: Mapping[str, Any] = {"by_course": {}, "note": ""}

WORDS: Mapping[str, tuple[str, str]] = {
    "title": ("Sections open to you", "الشُعب المتاحة لك"),
    "none": (
        "The data of this term has no section of this course that is open to you.",
        "لا توجد في بيانات هذا الفصل شعبة من هذا المقرر متاحة لك.",
    ),
    "none_published": (
        "The sections of this term are not on this site yet.",
        "لم تُدرج شُعب هذا الفصل في الموقع بعد.",
    ),
    "none_timed": (
        "A section of this course is open to you, but its times are not on this site yet.",
        "توجد شعبة من هذا المقرر متاحة لك، ولم تُدرج مواعيدها في الموقع بعد.",
    ),
    "others": ("Other sections: {n}", "شُعب أخرى: {n}"),
    "none_other": (
        "No other section of {course} is open to you in the data of this term.",
        "لا توجد في بيانات هذا الفصل شعبة أخرى من {course} متاحة لك.",
    ),
    "beside_asked": (
        "Compared with the timetable you asked for.",
        "قورنت بالجدول الذي طلبته.",
    ),
    "beside_answered": (
        "Compared with your timetable as the answers leave it.",
        "قورنت بجدولك بعد الردود.",
    ),
    "beside_registered": (
        "Compared with your registered timetable.",
        "قورنت بجدولك المسجّل.",
    ),
    "beside_expected": (
        "Compared with your expected timetable.",
        "قورنت بجدولك المتوقع.",
    ),
    "fits": ("No clash", "لا تعارض"),
    "clash": ("At the same time as {courses}", "تتعارض مع {courses}"),
    "own_asked": ("The one you asked for", "الشعبة التي طلبتها"),
    "own_registered": ("The one you are registered in", "الشعبة المسجّلة لك"),
    "own_expected": ("The one in your expected timetable", "الشعبة التي في جدولك المتوقع"),
    "full": ("Full", "ممتلئة"),
    "gone": ("No longer open to you", "لم تعد متاحة لك"),
    "seats_on": (
        "Free seats as the college's page showed them on {date}. The university portal decides.",
        "المقاعد الشاغرة كما ظهرت في صفحة الكلية بتاريخ {date}، والمرجع هو بوابة الجامعة.",
    ),
    "seats_unknown": (
        "Only the university portal shows whether a section has a seat.",
        "بوابة الجامعة وحدها تبيّن إن كان في الشعبة مقعد.",
    ),
    "rest": (
        "Full, or at the same time as another class: {n}",
        "ممتلئة أو متعارضة مع محاضرة أخرى: {n}",
    ),
    "more": ("More sections: {n}", "شُعب أخرى: {n}"),
    "build_with": ("Add {section}", "إضافة {section}"),
    # The one that could be taken instead of the one asked for, said by itself. ``free`` is
    # `free_text`.
    "best_with_week": (
        "{section} has {free} and fits your week",
        "{section} فيها {free} ولا تتعارض مع أسبوعك",
    ),
    "best_in_week": ("{section} fits your week", "{section} لا تتعارض مع أسبوعك"),
    "best_with": ("{section} has {free}", "{section} فيها {free}"),
    "best": ("{section} is open to you", "{section} متاحة لك"),
    "start_with": ("Build with {section}", "بناء جدول مع {section}"),
    # It writes `suits_me` into the message, which the student then sends or changes.
    "write_that": ("Write that {section} suits me too", "كتابة أن {section} تناسبني أيضًا"),
    "suits_me": (
        "Section {section} of {course} ({times}) suits me too.",
        "الشعبة {section} من {course} ({times}) مناسبة لي أيضًا.",
    ),
    # For the staff, below a problem with the section that was asked for.
    "instead": (
        "Open to this student, with no clash in this timetable: {sections}.",
        "شُعب أخرى متاحة للطالب ولا تتعارض مع هذا الجدول: {sections}.",
    ),
    "instead_more": ("{sections} and {n} more", "{sections} و{n} غيرها"),
    "instead_none": (
        "No other section that is open to this student goes with this timetable.",
        "لا توجد شعبة أخرى متاحة للطالب تتوافق مع هذا الجدول.",
    ),
    "after_passing": (
        "It can be planned for this term once you have passed {courses}.",
        "يمكن إدراجه في جدول هذا الفصل بعد اجتياز {courses}.",
    ),
    "request_open": (
        "Your request {reference} is open. No other timetable can be sent until it is answered.",
        "طلبك {reference} ما زال مفتوحًا، ولا يمكن إرسال جدول آخر قبل الرد عليه.",
    ),
    "see_request": ("See the request", "عرض الطلب"),
    # In a list of courses, where each has a few words.
    "in_registered": ("Registered", "مسجّل لك"),
    "in_expected": ("In your expected timetable", "في جدولك المتوقع"),
    "once_passed": ("After you pass {courses}", "بعد اجتياز {courses}"),
    "count_full": ("{sections}, full", "{sections}، ممتلئة"),
    "count_none": ("No section this term", "لا شعبة هذا الفصل"),
    "count_none_published": ("Sections not listed yet", "لم تُدرج الشُعب بعد"),
    "count_none_timed": ("Times not listed yet", "لم تُدرج المواعيد بعد"),
}
_SECTIONS = {
    "zero": "شُعب",
    "one": "شعبة واحدة",
    "two": "شعبتان",
    "few": "شُعب",
    "many": "شعبة",
    "other": "شعبة",
}
_FREE_SEATS = {
    "zero": "مقاعد شاغرة",
    "one": "مقعد شاغر واحد",
    "two": "مقعدان شاغران",
    "few": "مقاعد شاغرة",
    "many": "مقعدًا شاغرًا",
    "other": "مقعد شاغر",
}


def text(key: str, language: str, **params: object) -> SafeString:
    return copy.render_pair(WORDS[key], language, **params)


def count_text(n: int, language: str) -> str:
    """So many sections."""
    if language == "ar":
        return arabic_count(n, _SECTIONS)
    return f"{n} section{'' if n == 1 else 's'}"


def free_text(free: int, language: str) -> str:
    if language == "ar":
        return arabic_count(free, _FREE_SEATS)
    return f"{free} free {'seat' if free == 1 else 'seats'}"


def seats_text(free: int | None, full: bool, language: str) -> str:
    """What is known of the seats: that there is none, how many are free, or '' for nothing."""
    if full:
        return str(text("full", language))
    return "" if free is None else free_text(free, language)


def _together(*sentences: SafeString | str) -> SafeString:
    """Those that are there, one after the other."""
    return format_html_join(" ", "{}", ((one,) for one in sentences if one))


def seats_line(seats_on: date | None, language: str) -> SafeString:
    """From which day the seat numbers are, or who knows of them."""
    if seats_on is None:
        return text("seats_unknown", language)
    return text("seats_on", language, date=days_said.day(seats_on, language))


@dataclass(frozen=True)
class OwnWeek:
    """The week a student has in a term. Nothing of it is known where ``kind`` is ''."""

    kind: str = ""
    #: The classes of each course, as far as they are on file.
    classes: Classes = field(default_factory=dict)
    #: The labels of the sections of each course.
    labels: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    #: The courses of it in which the student has a seat. A forecast is no seat.
    registered: frozenset[str] = frozenset()

    def without(self, code: str) -> Classes:
        return {other: classes for other, classes in self.classes.items() if other != code}


def asked_week(week: Mapping[str, Any] | None, *, answered: bool = False) -> OwnWeek:
    """The week of a request, as it was sent or as its answers left it."""
    kind = ANSWERED if answered else ASKED
    classes: dict[str, list[Mapping[str, Any]]] = {}
    for meeting in (week or {}).get("meetings") or ():
        classes.setdefault(meeting["code"], []).append(meeting)
    courses = (week or {}).get("courses") or ()
    return OwnWeek(
        kind if courses else "",
        classes,
        {course["code"]: split_labels(course.get("section")) for course in courses},
    )


def held_week(student_id: int, program: str, term: Term) -> OwnWeek:
    """The timetable the student is registered in for that term, or else the one expected."""
    rows = held_rows(student_id, *term)
    held = held_courses(program, rows)
    kind = REGISTERED if any(course.registered for course in held.values()) else EXPECTED
    return OwnWeek(
        kind if held else "",
        class_times(held, rows),
        {code: split_labels(course.section) for code, course in held.items()},
        frozenset(code for code, course in held.items() if course.registered),
    )


@dataclass(frozen=True)
class Look:
    """One course before one student, read once: what the page of the course shows and what the
    student can do there are judged by the same facts."""

    student_id: int
    program: str
    code: str
    term: Term
    #: The request that is open. No other timetable can be sent before it is answered.
    case: TimetableRequest | None
    #: The timetable they are registered in, or else the one expected.
    held: OwnWeek
    open_to: OpenSections
    #: Why it cannot be planned now. Not asked of a course of that timetable.
    refused: tuple[Refusal, ...]
    #: Whether they are taking it now.
    studying: bool

    @property
    def can_plan(self) -> bool:
        """Whether they can plan it for this term, as far as their record goes."""
        return self.code in self.held.labels or not (self.refused or self.studying)

    @property
    def can_add(self) -> bool:
        """The same where the planner can do something with it, which needs a section."""
        return self.can_plan and (self.wall is None or self.wall.kind != NO_SECTION)

    @property
    def missing(self) -> tuple[str, ...]:
        """What they still have to pass before it can be planned for this term."""
        return next((one.missing for one in self.refused if one.reason_code == PREREQUISITES), ())

    @property
    def asked_for(self) -> bool:
        """Whether the open request asks for it. What staff marked there is not told yet, so it
        changes nothing here."""
        return self.case is not None and any(
            change.course_code == self.code and change.kind != Change.Kind.DROP
            for change in self.case.changes.all()
        )

    @cached_property
    def wall(self) -> Wall | None:
        """What they meet who look for a seat in it."""
        return self.open_to.wall(self.code)


def look_at(student_id: int, program: str, code: str, term: Term) -> Look:
    return look_at_all(student_id, program, [code], term)[code]


def look_at_all(
    student_id: int, program: str, codes: Collection[str], term: Term
) -> dict[str, Look]:
    """The same of several courses of one student, whose facts are read once for all of them."""
    held = held_week(student_id, program, term)
    _passed, studying = get_student_passed_and_studying(student_id)
    case = requests.open_request(student_id, *term) if requests.enabled() else None
    open_to = OpenSections(student_id, term)
    others = [code for code in codes if code not in held.labels]
    refused: dict[str, list[Refusal]] = {}
    for one in refusals(student_id, program, others, academic_year=term.year, term=term.term):
        refused.setdefault(one.code, []).append(one)
    return {
        code: Look(
            student_id=student_id,
            program=program,
            code=code,
            term=term,
            case=case,
            held=held,
            open_to=open_to,
            refused=tuple(refused.get(code, ())),
            studying=code in studying,
        )
        for code in codes
    }


@dataclass(frozen=True)
class Glance:
    """What a list of courses says of one that can be taken as far as its prerequisites go."""

    said: str = ""
    #: Every section that is open to the student is full.
    full: bool = False
    can_add: bool = False


def at_a_glance(looks: Mapping[str, Look], language: str) -> dict[str, Glance]:
    """For each course: how many sections are open to the student, or what they meet instead; and
    whether they can plan it now, as its own page decides it."""
    if not looks:
        return {}
    open_to = next(iter(looks.values())).open_to
    open_to.walls(looks.keys())
    sections = open_to.of(looks.keys())
    return {
        code: Glance(
            said=_said(look, len(sections.get(code, ())), language),
            full=code not in look.held.labels
            and not look.missing
            and look.wall is not None
            and look.wall.kind == ALL_FULL,
            can_add=look.can_add,
        )
        for code, look in looks.items()
    }


def _said(look: Look, sections: int, language: str) -> str:
    if look.code in look.held.labels:
        return text(
            "in_registered" if look.code in look.held.registered else "in_expected", language
        )
    if look.missing:
        return text("once_passed", language, courses=copy.still_to_pass(look.missing, language))
    if look.wall is None:
        return ""
    if not sections:
        return text(f"count_{_NONE.get(look.wall.kind, 'none_timed')}", language)
    count = count_text(sections, language)
    return text("count_full", language, sections=count) if look.wall.kind == ALL_FULL else count


def rows(
    choices: Sequence[Choice], week: OwnWeek, code: str, language: str, *, act: str = ""
) -> list[dict[str, Any]]:
    """A line for each section, those of the student's own week first. ``act`` is what the student
    can do with one."""
    own = week.labels.get(code, ())
    lines = [
        {
            "id": one.id,
            "label": one.label,
            "times": copy.times_html(one.meetings, language),
            "own": one.label in own,
            "usable": one.fits,
            "full": one.full,
            "clash": bool(one.clashes) and one.label not in own,
            "seats": seats_text(one.free, one.full, language),
            "beside": (
                text(f"own_{week.kind}", language)
                if one.label in own
                else text("clash", language, courses=copy.listed(one.clashes, language))
                if one.clashes
                else text("fits", language)
                if week.without(code)
                else ""
            ),
            "act": _act(act, one.label, language) if act else "",
            "says": _suits_me(code, one, language) if act == WRITE and one.fits else "",
        }
        for one in choices
    ]
    return sorted(lines, key=lambda line: not line["own"])


def _act(act: str, label: str, language: str) -> SafeString:
    """The words of its button. Its line opens with the name of the section, which "Add" says again
    only to who hears the page."""
    section = copy.bdi(label)
    if act == BUILD:
        section = format_html('<span class="visually-hidden">{}</span>', section)
    return text(act, language, section=section)


def _suits_me(code: str, one: Choice, language: str) -> str:
    """The sentence for the student's message, as plain text."""
    return WORDS["suits_me"][language == "ar"].format(
        section=one.label, course=code, times=copy.times_text(one.meetings, language)
    )


def folded(lines: Sequence[dict[str, Any]], language: str) -> dict[str, Any]:
    """The lines to show at once, the student's own first and then what fits their week. Of more
    than a few, what is full or meets another class stands behind a line of its own, and so does
    all beyond the first few."""
    own = [line for line in lines if line["own"]]
    usable = [line for line in lines if line["usable"] and not line["own"]]
    others = [line for line in lines if not (line["usable"] or line["own"])]
    if len(lines) <= SHOWN_AT_ONCE:
        return {"lines": [*own, *usable, *others], "rest": [], "rest_title": ""}
    at_once = [*own, *(usable or others)[:SHOWN_AT_ONCE]]
    rest = [line for line in lines if line not in at_once]
    title = "rest" if usable and len(usable) <= SHOWN_AT_ONCE else "more"
    return {
        "lines": at_once,
        "rest": rest,
        "rest_title": text(title, language, n=copy.bdi(len(rest))) if rest else "",
    }


#: What is said where no section is listed, by what the student meets.
_NONE = {NO_SECTION: "none", NOT_PUBLISHED: "none_published"}


def of_course(look: Look, *, language: str, status: str) -> dict[str, Any]:
    """What the page of a course says of its sections, and whether the student can plan it now.

    ``status`` is where they stand in the course by `course_detail`. A request that is open is
    the week they are waiting for, and no other can be sent before it is answered: its page is
    where they write which other section suits them.
    """
    code, case, open_to = look.code, look.case, look.open_to
    week = asked_week(case.asked) if case is not None else look.held
    choices = beside(open_to.of({code}).get(code, ()), week.without(code))
    return {
        # Without a programme or a side on file nobody can say which sections are open to them.
        "known": open_to.known,
        "title": text("title", language),
        "count": len(choices),
        **folded(rows(choices, week, code, language, act=BUILD), language),
        "none": ""
        if choices or look.wall is None
        else text(_NONE.get(look.wall.kind, "none_timed"), language),
        # With numbers goes the day they are from, in sight; who knows of the seats where there are
        # none, and the week they are compared with, stand behind the sign.
        "seats": seats_line(open_to.seats_on, language) if choices and open_to.seats_on else "",
        "about": _together(
            text(f"beside_{week.kind}", language) if week.without(code) else "",
            "" if open_to.seats_on else seats_line(None, language),
        )
        if choices
        else "",
        "can_plan": look.can_plan,
        "can_add": look.can_add,
        # Its prerequisites are being taken now, which "My courses" counts and a plan for the
        # running term does not.
        "after_passing": text(
            "after_passing", language, courses=copy.still_to_pass(look.missing, language)
        )
        if look.missing and status == "open_now"
        else "",
        "open_request": {
            "text": text("request_open", language, reference=copy.bdi(case.reference)),
            "reference": case.reference,
            "link": text("see_request", language),
        }
        if case is not None and look.can_plan
        else None,
    }


def _best(one: Choice, week: OwnWeek, code: str, language: str, *, act: str) -> dict[str, Any]:
    """The section that could be taken instead of one that is full or gone, said by itself, and
    its classes for the week beside it."""
    label = copy.bdi(one.label)
    in_week = bool(week.without(code))
    if one.free is None:
        key = "best_in_week" if in_week else "best"
    else:
        key = "best_with_week" if in_week else "best_with"
    free = "" if one.free is None else free_text(one.free, language)
    button = {BUILD: "start_with", WRITE: WRITE}.get(act, "")
    return {
        "id": one.id,
        "label": one.label,
        "said": text(key, language, section=format_html("<b>{}</b>", label), free=free),
        "times": copy.times_html(one.meetings, language),
        "meetings": one.meetings,
        "act": text(button, language, section=label) if button else "",
        "says": _suits_me(code, one, language) if act == WRITE else "",
    }


def of_request(
    case: TimetableRequest,
    changes: Sequence[TimetableRequestChange],
    week: Mapping[str, Any],
    *,
    answered: bool,
    act: str,
    language: str,
) -> dict[str, Any]:
    """For the student's page of a request: what is known today of each section they asked for and
    did not get, and which others of that course are open to them.

    ``week`` is the one the page draws. ``act`` is what they can do with a section now, '' for
    nothing. A change that the registration on file already shows is not looked at. Where the one
    asked for is full or gone, the first that could be taken instead is told by itself (``best``),
    and the others wait behind a line.
    """
    term = Term(str(case.academic_year), str(case.term))
    open_to = OpenSections(int(case.student_id), term)
    held = held_courses(
        open_to.program, held_rows(int(case.student_id), *term, registered_only=True)
    )
    missing = [
        change
        for change in changes
        if change.kind != Change.Kind.DROP
        and change.told_answer != Change.Answer.DONE
        and not checks.is_there(change, held)
    ]
    if not (missing and open_to.known):
        return {**NO_SECTIONS}
    own_week = asked_week(week, answered=answered)
    sections = open_to.of({change.course_code for change in missing})
    found: dict[str, dict[str, Any]] = {}
    for change in missing:
        code = change.course_code
        labels = split_labels(change.to_section)
        now = [one for one in sections.get(code, ()) if one["label"] in labels]
        gone = len(now) < len(labels)
        full = any(one["full"] for one in now)
        others = [
            one
            for one in sections.get(code, ())
            if one["label"] not in (*labels, *split_labels(change.from_section))
        ]
        choices = beside(others, own_week.without(code))
        wanted = gone or full or change.told_reason == Change.Reason.FULL
        best = choices[0] if wanted and choices and choices[0].fits else None
        lines = rows(choices[1:] if best else choices, own_week, code, language, act=act)
        found[code] = {
            "code": code,
            "title": text("others", language, n=copy.bdi(len(lines))),
            "seats": text("gone", language)
            if gone
            else seats_text(fewest_free(now), full, language),
            "wanting": gone or full,
            "full": full and not gone,
            "best": _best(best, own_week, code, language, act=act) if best else None,
            "open": wanted and best is None,
            **folded(lines, language),
            "none": "" if others else text("none_other", language, course=copy.bdi(code)),
        }
    compared = own_week.kind and any(one["best"] or one["lines"] for one in found.values())
    return {
        "by_course": found,
        "note": _together(
            text(f"beside_{own_week.kind}", language) if compared else "",
            seats_line(open_to.seats_on, language),
        ),
    }


def with_section(typed: str, others: Mapping[str, Mapping[str, Any]], pressed: str) -> str:
    """What the student typed, and below it the sentence of the section they pressed."""
    says = next(
        (
            line["says"]
            for one in others.values()
            for line in (*([one["best"]] if one["best"] else []), *one["lines"], *one["rest"])
            if str(line["id"]) == pressed
        ),
        "",
    )
    if not says or says in typed:
        return typed
    return f"{typed.rstrip()}\n{says}" if typed.strip() else says


@dataclass(frozen=True)
class Others:
    """The other sections of a course in one sentence for staff."""

    text: SafeString
    #: It tells how many seats are free in one of them, so the page says from which day.
    seats: bool


def instead(
    case: TimetableRequest,
    report: checks.Report,
    language: str,
    *,
    full: Collection[str] = (),
) -> dict[str, Others]:
    """For staff, by course: the other sections that are open to the student, are not full and
    meet nothing in the week that was checked, where the one asked for cannot be had or meets
    another class; and for the courses whose section they have found ``full`` themselves."""
    wanting = {problem.course for problem in report.problems if problem.code in WANTING}
    wanting.update(full)
    open_to = OpenSections(
        int(case.student_id), Term(str(case.academic_year), str(case.term)), any_age=True
    )
    if not (wanting and open_to.known):
        return {}
    sections = open_to.of(wanting)
    found: dict[str, Others] = {}
    for change in case.changes.all():
        code = change.course_code
        if code not in wanting:
            continue
        others = {other: classes for other, classes in report.times.items() if other != code}
        known = (*split_labels(change.to_section), *split_labels(change.from_section))
        found[code] = _named(
            [
                one
                for one in beside(sections.get(code, ()), others)
                if one.fits and one.label not in known
            ],
            language,
        )
    return found


def _times_and_seats(one: Choice, language: str) -> SafeString:
    times = copy.times_html(one.meetings, language)
    if one.free is None:
        return times
    comma = copy.strings(language)["list_separator"]
    return format_html("{}{}{}", times, comma, free_text(one.free, language))


def _named(choices: Sequence[Choice], language: str) -> Others:
    if not choices:
        return Others(text("instead_none", language), seats=False)
    told = choices[:NAMED_TO_STAFF]
    named = copy.listed(
        [
            format_html("{} ({})", copy.bdi(one.label), _times_and_seats(one, language))
            for one in told
        ],
        language,
    )
    more = len(choices) - len(told)
    if more > 0:
        named = text("instead_more", language, sections=named, n=copy.bdi(more))
    return Others(
        text("instead", language, sections=named), seats=any(one.free is not None for one in told)
    )


__all__ = [
    "ANSWERED",
    "ASKED",
    "BUILD",
    "EXPECTED",
    "Look",
    "NO_SECTIONS",
    "Others",
    "OwnWeek",
    "REGISTERED",
    "WANTING",
    "WORDS",
    "WRITE",
    "asked_week",
    "folded",
    "free_text",
    "held_week",
    "instead",
    "look_at",
    "of_course",
    "of_request",
    "rows",
    "seats_line",
    "seats_text",
    "text",
    "with_section",
]
