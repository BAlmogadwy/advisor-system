"""What the pages of a timetable request draw, the same for the student and for staff.

A request keeps its own copy of two weeks and of every change. This module turns those copies
into rows for a template and classes for the drawn week (`static/js/plan-week.js`), so the two
sides cannot show one request as two. It reads nothing but the request.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from copy import copy as shallow
from typing import Any

from django.utils.html import format_html_join
from django.utils.safestring import SafeString

from core.models import TimetableRequest, TimetableRequestChange
from core.services import timetable_request_checks as checks
from core.services import timetable_request_copy as copy
from core.services.class_week import read_rows
from core.services.readable_names import course_name
from core.services.student_plan_page import campus_facts

Kind = TimetableRequestChange.Kind
Answer = TimetableRequestChange.Answer

#: How many course colours there are (``--c1`` to ``--c10`` in global.css).
HUES = 10
#: A kind of change as the styles name it, and its sign.
KIND_KEY: Mapping[str, str] = {Kind.ADD: "add", Kind.CHANGE: "chg", Kind.DROP: "drop"}
KIND_ICON: Mapping[str, str] = {Kind.ADD: "plus", Kind.CHANGE: "swap", Kind.DROP: "minus"}


def name_of(change: TimetableRequestChange, language: str) -> str:
    return (change.course_name_ar if language == "ar" else "") or change.course_name


def _stored_name(course: Mapping[str, Any], language: str) -> str:
    return str((course.get("name_ar") if language == "ar" else "") or course.get("name") or "")


def _courses(week: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    return list((week or {}).get("courses") or [])


def _meetings(week: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    return list((week or {}).get("meetings") or [])


def hues(case: TimetableRequest, changes: Sequence[TimetableRequestChange]) -> dict[str, int]:
    """One colour per course, the same wherever the page shows it."""
    codes = dict.fromkeys(
        [
            *(change.course_code for change in changes),
            *(course["code"] for course in _courses(case.asked)),
            *(course["code"] for course in _courses(case.held)),
        ]
    )
    return {code: position % HUES + 1 for position, code in enumerate(codes)}


def _from_to(change: TimetableRequestChange, language: str) -> SafeString:
    """A change of section as a sentence, for who hears the page. '' for the other kinds."""
    if change.kind != Kind.CHANGE:
        return SafeString("")
    new = copy.bdi(change.to_section)
    if not change.from_section:
        return copy.text("from_unknown", language, new=new)
    return copy.text("from_to", language, old=copy.bdi(change.from_section), new=new)


def change_rows(
    case: TimetableRequest,
    changes: Sequence[TimetableRequestChange],
    colours: Mapping[str, int],
    language: str,
) -> list[dict[str, Any]]:
    """The changes in their own order, as a page lists them."""
    forecast = {
        course["code"]: str(course.get("section") or "")
        for course in _courses(case.held)
        if not course.get("registered")
    }
    return [
        {
            "id": str(change.pk),
            "kind": KIND_KEY[change.kind],
            "icon": KIND_ICON[change.kind],
            "label": copy.kind_label(change.kind, language),
            "word": copy.kind_word(change.kind, language),
            "code": change.course_code,
            "name": name_of(change, language),
            "hue": colours[change.course_code],
            "from": change.from_section,
            "to": change.to_section,
            "from_to": _from_to(change, language),
            # In the timetable the department prepared, which registers nothing.
            "expected": change.course_code in forecast,
            "expected_section": forecast.get(change.course_code, ""),
            # A drop has no section to go to: its times are no use to anyone.
            "times": copy.times_html(change.to_meetings, language)
            if change.kind != Kind.DROP
            else "",
        }
        for change in changes
    ]


def as_marked(
    changes: Sequence[TimetableRequestChange], marks: Mapping[str, tuple[str, str]]
) -> list[TimetableRequestChange]:
    """The changes as the student would read them if the request were finished now: with the
    ``marks`` of a page, or the ones they have. Copies, and not for saving."""
    found = []
    for change in changes:
        answer, reason = marks.get(str(change.pk), (change.answer, change.answer_reason))
        one = shallow(change)
        one.told_answer = answer
        one.told_reason = reason if answer == Answer.NOT_POSSIBLE else ""
        found.append(one)
    return found


#: What was answered, as the styles name it. Anything else waits for its answer.
STATE: Mapping[str, str] = {Answer.DONE: "done", Answer.NOT_POSSIBLE: "no"}


def told_rows(changes: Sequence[TimetableRequestChange], language: str) -> list[dict[str, str]]:
    """What the student reads of each change: its course and section, the answer, and the reason
    of one that was not possible."""
    return [
        {
            "code": change.course_code,
            "section": change.to_section or change.from_section,
            "state": STATE.get(change.told_answer, "wait"),
            "answer": copy.answer_label(change, language),
            "reason": copy.reason_label(change.told_reason, language),
        }
        for change in changes
    ]


def same_time(
    changes: Sequence[TimetableRequestChange], week: Mapping[str, Any], language: str
) -> list[SafeString]:
    """Where the changes that were made leave the student with two classes at one time, a
    sentence for each pair. ``week`` is the one the answers left."""
    section = {course["code"]: str(course.get("section") or "") for course in _courses(week)}
    times: dict[str, list[dict[str, Any]]] = {}
    for meeting in _meetings(week):
        times.setdefault(meeting["code"], []).append(meeting)
    made = [
        change.course_code
        for change in changes
        if change.kind != Kind.DROP and change.told_answer == Answer.DONE
    ]

    def named(code: str) -> SafeString:
        return copy.bdi(f"{code} {section.get(code, '')}".strip())

    return [
        copy.text(
            "same_time",
            language,
            course=named(pair.course),
            other=named(pair.others[0]),
            days=copy.days_listed(pair.days, language),
        )
        for pair in checks.clashes(made, times)
    ]


def opens_at(*weeks: Mapping[str, Any] | None) -> int | None:
    """When the first class on campus starts, in minutes, in all of ``weeks`` together: they are
    looked at one after the other, and are drawn from the same hour on."""
    classes = read_rows(meeting for week in weeks for meeting in _meetings(week))
    return min((one.start for one in classes if not one.online), default=None)


def at_times(
    week: Mapping[str, Any], times: Mapping[str, Sequence[Mapping[str, Any]]]
) -> dict[str, Any]:
    """The same ``week`` with its classes when they are held by now, as far as ``times`` says."""
    stored = _meetings(week)
    return {
        **week,
        "meetings": [
            {**meeting, "code": course["code"]}
            for course in _courses(week)
            for meeting in times.get(course["code"])
            or [one for one in stored if one["code"] == course["code"]]
        ],
    }


def listed_courses(courses: Sequence[Mapping[str, Any]]) -> SafeString:
    """ "AI331 M6 · GS104 M17", each kept whole and left to right."""
    return format_html_join(
        " · ",
        "{}",
        (
            (copy.bdi(f"{course['code']} {course.get('section') or ''}".strip()),)
            for course in courses
        ),
    )


def unchanged(
    case: TimetableRequest, changes: Sequence[TimetableRequestChange]
) -> list[dict[str, Any]]:
    """The courses of the week asked for that stay as the registrar has them."""
    changed = {change.course_code for change in changes}
    return [course for course in _courses(case.asked) if course["code"] not in changed]


def only_expected(case: TimetableRequest) -> bool:
    """Whether the timetable the student had was a forecast and nothing else. Asked of each
    course: one the registrar has can stand beside a forecast."""
    held = _courses(case.held)
    return bool(held) and not any(course.get("registered") for course in held)


def expected_left_out(case: TimetableRequest) -> list[dict[str, Any]]:
    """Courses a forecast had that the student does not ask for. There is nothing to drop."""
    asked = {course["code"] for course in _courses(case.asked)}
    return [
        course
        for course in _courses(case.held)
        if not course.get("registered") and course["code"] not in asked
    ]


def graduation(case: TimetableRequest, language: str) -> dict[str, str] | None:
    """When the student graduates with the timetable asked for, as the planner forecast it
    for them. Later is not said here: the planner said it before this was sent."""
    outlook = (case.facts or {}).get("graduation") or {}
    then, now = outlook.get("with"), outlook.get("now")
    if not then:
        return None
    sooner = int(now["terms"]) - int(then["terms"]) if now else 0
    return {
        "term": copy.term_text(then["academic_year"], then["term"], language),
        "sooner": copy.sooner_text(sooner, language) if sooner > 0 else "",
    }


def week_view(
    changes: Sequence[TimetableRequestChange],
    week: Mapping[str, Any],
    colours: Mapping[str, int],
    language: str,
    *,
    answered: bool = False,
    before: Mapping[str, Any] | None = None,
    key: str = "ttrWeek",
    opens: int | None = None,
) -> dict[str, Any]:
    """One week to draw (``partials/week.html``): its classes for the script, and its courses as
    lines for a page that has none. ``answered`` says the week is the one the answers left, in
    which a change that could not be made changed nothing. With the week ``before`` it, the old
    place of what moved or went is drawn dashed. ``opens`` is `opens_at`."""
    by_code = {
        change.course_code: change
        for change in changes
        if not (answered and change.told_answer == Answer.NOT_POSSIBLE)
    }

    def kind(code: str) -> str:
        """What the change does to the course; nothing to say of one that stays as it was."""
        change = by_code.get(code)
        if change is None or change.kind == Kind.DROP:
            return ""
        return "new" if change.kind == Kind.ADD else "chg"

    left = {course["code"]: course for course in _courses(before) if course["code"] in by_code}

    courses = _courses(week)
    meetings = _meetings(week)
    of_course = {course["code"]: course for course in courses}
    times: dict[str, list[dict[str, Any]]] = {}
    for meeting in meetings:
        times.setdefault(meeting["code"], []).append(meeting)
    facts = campus_facts(meetings)
    untimed = [course["code"] for course in courses if not times.get(course["code"])]
    hours = sum(int(course.get("credits") or 0) for course in courses)

    def drawn(
        meeting: Mapping[str, Any], course: Mapping[str, Any], of_kind: str
    ) -> dict[str, Any]:
        return {
            **meeting,
            "name": course_name(_stored_name(course, language)),
            "section": course.get("section") or "",
            "kind": of_kind,
            "hue": colours.get(meeting["code"], 1),
        }

    return {
        "key": key,
        "opens": opens,
        "classes": [
            *(
                drawn(meeting, of_course[meeting["code"]], kind(meeting["code"]))
                for meeting in meetings
                if meeting["code"] in of_course
            ),
            *(
                drawn(meeting, left[meeting["code"]], "alt")
                for meeting in _meetings(before)
                if meeting["code"] in left
            ),
        ],
        "lines": [
            {
                "code": course["code"],
                "section": course.get("section") or "",
                "name": course_name(_stored_name(course, language)),
                "times": copy.times_html(times.get(course["code"], ()), language),
            }
            for course in courses
        ],
        "facts": copy.text(
            "week_facts",
            language,
            hours=copy.credits_text(hours, language),
            days=copy.campus_days_text(int(facts["days_on_campus"]), language),
        ),
        "untimed": copy.text(
            "week_untimed",
            language,
            courses=listed_courses([{"code": code} for code in untimed]),
        )
        if untimed
        else "",
    }


__all__ = [
    "HUES",
    "KIND_ICON",
    "KIND_KEY",
    "STATE",
    "as_marked",
    "at_times",
    "change_rows",
    "expected_left_out",
    "graduation",
    "hues",
    "listed_courses",
    "name_of",
    "only_expected",
    "opens_at",
    "same_time",
    "told_rows",
    "unchanged",
    "week_view",
]
