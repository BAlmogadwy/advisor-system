"""The pages that add the timetable requests up, put into words and rows for their templates.

FOUR READERS OF ONE COUNT (`timetable_request_demand`). The college, department by department;
one department, with the sections of a course and its students by advisor; the first page of
whoever is in charge of them, with the main numbers alone; and the list of requests turned round,
course by course. Each number that has a link opens the list of exactly the requests it counted.

WHAT SOMEBODY SEES. The students waiting are those they may see through the programmes they are in
charge of. What a department's courses are asked for is counted among everybody, because their
seats are everybody's: other departments and their advisors are only numbers. No student is named
but in the list, whose students the reader may already open. Somebody in charge of the women's
side alone reads the women's numbers alone.

WHO FINDS NO SEAT in a course, and asks for it in no request, has a number of their own beside
those who ask, wherever a course is counted. It is told by programme and side alone: nobody has to
answer them.
"""

from __future__ import annotations

import uuid
from collections import Counter, defaultdict
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from typing import Any
from urllib.parse import urlencode

from django.urls import reverse
from django.utils.html import conditional_escape, format_html
from django.utils.safestring import SafeString

from core.models import Department, Student, TimetableRequest, TimetableRequestChange
from core.services import days_said, real_sections
from core.services import timetable_request_demand as counts
from core.services import timetable_request_demand_copy as copy
from core.services import timetable_request_staff as service
from core.services.access.catalogue import REQUESTS_VIEW
from core.services.access.people import advisor_names
from core.services.access.resolver import SIDES
from core.services.natural_order import natural_key
from core.services.open_sections import seats_uploaded
from core.services.real_sections import Term
from core.services.student_plan import joined_labels, split_labels
from core.services.student_sections import section_gender
from core.services.timetable_feedback_staff import advisors_with_accounts
from core.services.timetable_request_checks import CLASH, SECTION_FULL, SECTION_GONE, times_of
from core.services.timetable_request_demand import (
    Ask,
    Course,
    Demand,
    Needing,
    Sent,
    Tally,
)
from core.services.timetable_request_page import KIND_ICON, KIND_KEY
from core.services.timetable_request_staff_copy import problem_text
from core.services.timetable_request_staff_copy import text as staff_text
from core.services.timetable_request_wait import LONG_WAIT_DAYS

S = TimetableRequest.Status
Kind = TimetableRequestChange.Kind
Row = dict[str, Any]

#: The courses on the first page, before it says how many more there are.
MOST_COURSES = 9
#: Students on one page of the list by course. A section is never cut in two.
STUDENTS_ON_A_PAGE = 60
#: Courses of one student each that have a heading of their own there. More of them share one.
MOST_ALONE = 3
#: The advisor of students nobody's account advises, as an address names it.
NO_ADVISOR = "none"


# ---------------------------------------------------------------------------
# What somebody's pages are about
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Reach:
    """The part of the college that somebody's sums are about."""

    #: The departments of their programmes, by name, in the order of the codes.
    departments: Mapping[str, str]
    #: The sides of the college they have in each: men, women or both.
    sides: Mapping[str, frozenset[str]]
    #: Whether they have every programme.
    whole: bool
    #: The students they may see: the sides of each programme.
    students: Mapping[str, frozenset[str]]
    #: The requests of those students.
    seen: frozenset[uuid.UUID]

    @property
    def own(self) -> str:
        """The department of somebody who has just one: its pages say "our"."""
        return next(iter(self.departments)) if len(self.departments) == 1 else ""

    def sides_of(self, departments: Iterable[str]) -> frozenset[str]:
        return frozenset().union(*(self.sides[code] for code in departments))


def reach_of(staff: service.Staff, demand: Demand, language: str) -> Reach:
    programmes = staff.programmes
    students = {
        programme: SIDES if staff.access is None else staff.access.sides(REQUESTS_VIEW, programme)
        for programme in demand.homes
        if programmes is None or programme in programmes
    }
    sides: dict[str, set[str]] = defaultdict(set)
    for programme, theirs in students.items():
        sides[demand.homes[programme]] |= theirs
    busy = {one.department for one in demand.requests}
    named = {
        one.code: (one.name_ar if language == "ar" else one.name) or one.code
        for one in Department.objects.order_by("code")
        if one.code in sides and (one.is_active or one.code in busy)
    }
    return Reach(
        departments=named,
        sides={code: frozenset(sides[code]) for code in named},
        whole=programmes is None,
        students=students,
        seen=frozenset(service.in_area(staff).values_list("pk", flat=True)),
    )


def _with_side(name: str, sides: Collection[str], language: str) -> SafeString:
    """``name``, and the side of somebody who has one side of the college there."""
    if len(sides) != 1:
        return conditional_escape(name)
    side = copy.side_label(next(iter(sides)), language)
    return copy.text("with_side", language, place=name, side=side)


def _alike(reach: Reach) -> bool:
    """Whether somebody has the same side, or both, in each of their departments."""
    return len(set(reach.sides.values())) == 1


def place(reach: Reach, department: str, language: str) -> SafeString:
    """What the numbers are about: a department, some of them by name, or the college."""
    if reach.whole and not department and _alike(reach):
        return all_of(reach, language)
    return copy.listed(
        [
            _with_side(copy.person(name), reach.sides[code], language)
            for code, name in reach.departments.items()
            if not department or code == department
        ],
        language,
    )


def all_of(reach: Reach, language: str) -> SafeString:
    """All that somebody has, in two words. Where their sides differ each department names its
    own (`_called`)."""
    if not _alike(reach):
        return copy.text("all_departments", language)
    name = copy.text("whole_college" if reach.whole else "all_departments", language)
    return _with_side(name, reach.sides_of(reach.departments), language)


def _called(reach: Reach, code: str, language: str) -> SafeString:
    """A department beside the others."""
    return _with_side(reach.departments[code], () if _alike(reach) else reach.sides[code], language)


def choices(reach: Reach, language: str) -> list[tuple[str, SafeString]]:
    """What the page can be about, for whoever has more than one department: all of them first."""
    if len(reach.departments) < 2:
        return []
    return [
        ("", all_of(reach, language)),
        *((code, _called(reach, code, language)) for code in reach.departments),
    ]


# ---------------------------------------------------------------------------
# Small pieces
# ---------------------------------------------------------------------------


def _width(part: int, whole: int) -> str:
    """How long a bar is, in hundredths. As text: a template would write a number with the
    language's own decimal sign, which a style sheet refuses."""
    return f"{min(100.0, 100 * part / whole):.1f}" if whole > 0 else "0"


def _address(name: str, **query: str) -> str:
    given = {key: value for key, value in query.items() if value}
    return reverse(name) + (f"?{urlencode(given)}" if given else "")


def list_address(**query: str) -> str:
    """The list of the requests that are not finished, narrowed to those a number counted."""
    return _address("staff_timetable_requests", tab="open", **query)


def sums_address(**query: str) -> str:
    """The page that adds the requests up, for whoever comes back from the list."""
    return _address("timetable_request_demand", **query)


def own_list_by_course() -> str:
    """The sums of somebody who is in charge of no programme: their own students' requests."""
    return _address("staff_timetable_requests", view="course")


def _figure(key: str, label: object, value: int | None, note: object = "") -> Row:
    return {"key": key, "label": label, "value": "–" if value is None else value, "note": note}


def _waiting_figures(sums: Tally, label: str, note: object, language: str) -> list[Row]:
    """How many wait, how many of them are in their final term, and how many have waited long."""
    t = copy.strings(language)
    return [
        _figure("waiting", t[label], sums.waiting, note),
        _figure("final", t["final"], sums.final, t["final_note"] if sums.waiting else ""),
        _figure(
            "long",
            copy.text("long", language, days=LONG_WAIT_DAYS),
            sums.long,
            copy.text("long_note", language, ago=copy.ago_text(sums.oldest, language))
            if sums.oldest is not None
            else "",
        ),
    ]


def _of_sent(sums: Tally, withdrawn: int, language: str, *, short: bool = False) -> SafeString:
    """All that were sent for the term, as the list of requests counts them. Those taken back are
    in no other number here, so they are told."""
    requests = copy.of_requests(sums.sent + withdrawn, language)
    key = "sent_note" if short else "waiting_note"
    if not withdrawn:
        return copy.text(key, language, requests=requests)
    return copy.text(f"{key}_withdrawn", language, requests=requests, n=copy.bdi(withdrawn))


def _taken_back(n: int, language: str) -> SafeString | str:
    """The requests that students took back, which the row of a group counts nowhere else."""
    return copy.text("withdrawn", language, n=copy.bdi(n)) if n else ""


@dataclass(frozen=True)
class _Short:
    """The seats short in all the sections of some courses that somebody wants."""

    #: None where no number of them is known.
    seats: int | None
    sections: int
    #: Whether the numbers of some of them are missing.
    partly: bool


def _short(courses: Sequence[Course]) -> _Short:
    wanted = [one for course in courses for one in course.sections if one.entering]
    known = [one.short for one in wanted if one.short is not None]
    # Of a section that is no longer offered there is nothing to know.
    unknown = any(one.short is None and one.seats.offered for one in wanted)
    return _Short(
        seats=None if unknown and not known else sum(known),
        sections=sum(n > 0 for n in known),
        partly=unknown,
    )


def _seats_figure(courses: Sequence[Course], label: str, language: str) -> Row:
    t = copy.strings(language)
    short = _short(courses)
    if short.seats is None:
        return _figure("short", t[label], None, t["short_unknown"])
    if not short.sections:
        note = t["short_known"] if short.partly else t["short_none"]
    else:
        key = "short_note_known" if short.partly else "short_note"
        note = copy.text(key, language, sections=copy.in_sections(short.sections, language))
    return _figure("short", t[label], short.seats, note)


def _seatless_figure(
    needs: Sequence[Needing], courses: Sequence[Course], label: str, language: str
) -> Row:
    """The students, each once, who find no seat in one of ``courses``."""
    n = sum(course.needing > 0 for course in courses)
    note = copy.text("needing_note", language, courses=copy.in_courses(n, language)) if n else ""
    return _figure("needing", copy.strings(language)[label], _students(needs), note)


def _students(needs: Iterable[Needing]) -> int:
    """How many of them find no seat."""
    return len({one.student_id for one in needs if not one.seat})


@dataclass(frozen=True)
class _Part:
    """The requests and the courses that the numbers of one page are about."""

    #: What the reader's students sent, and what of it they took back.
    sent: Sequence[Sent]
    withdrawn: Sequence[Sent]
    #: The courses that are taught there, whoever asks for them.
    taught: Sequence[Course]
    #: What the reader's students need wherever it is taught, and who needs one of those courses.
    needs: Sequence[Needing]
    needed: Sequence[Needing]
    sums: Tally

    @property
    def nothing(self) -> bool:
        return not (self.sums.sent or self.withdrawn or self.taught or _students(self.needs))


def _theirs(requests: Iterable[Sent], reach: Reach, department: str) -> list[Sent]:
    return [
        one
        for one in requests
        if one.pk in reach.seen and (not department or one.department == department)
    ]


def _part(demand: Demand, reach: Reach, department: str = "") -> _Part:
    """Of one department of the reader's, or of all they have."""
    sent = _theirs(demand.requests, reach, department)
    departments = [department] if department else list(reach.departments)
    return _Part(
        sent=sent,
        withdrawn=_theirs(demand.withdrawn, reach, department),
        taught=_taught(demand, reach, departments),
        needs=[
            one
            for one in demand.needs
            if one.side in reach.students.get(one.programme, ())
            and (not department or demand.homes[one.programme] == department)
        ],
        needed=[
            one
            for one in demand.needs
            if (home := demand.taught_by(one.code)) in departments and one.side in reach.sides[home]
        ],
        sums=counts.tally(sent),
    )


def _opens(reach: Reach, department: str) -> dict[str, str]:
    """The list of exactly the requests that a number counted."""
    of = {"department": department} if department else {"counted": "1"}
    return {
        "waiting": list_address(**of),
        "final": list_address(**of, final="1"),
        "long": list_address(**of, long="1"),
        "ready": list_address(department=department, way=counts.CLEAR),
    }


def _figures(part: _Part, reach: Reach, department: str, way: Row, language: str) -> list[Row]:
    """The numbers over the page, in the words of its tables. One that counts requests opens
    them; what a number of seats means stands behind its sign."""
    t = copy.strings(language)
    sums, short, needing = part.sums, _short(part.taught), _students(part.needed)
    own = bool(department) and department == reach.own
    oldest = (
        copy.text("long_note", language, ago=copy.ago_text(sums.oldest, language))
        if sums.oldest is not None
        else ""
    )
    where: str
    if short.seats is None:
        where = t["short_unknown"]
    elif short.sections:
        where = copy.text(
            "in_sections_known" if short.partly else "in_sections",
            language,
            sections=copy.in_sections(short.sections, language),
        )
    else:
        where = t["where_known"] if short.partly else ""
    many = sum(course.needing > 0 for course in part.taught)
    looked = t["ready_unknown"] if way["ready"] and way["unknown"] else ""
    if way["looked"]:
        looked = copy.text("ready_of", language, n=copy.bdi(way["looked"]))
    rows = [
        _figure(
            "waiting",
            t["waiting_ours" if own else "waiting"],
            sums.waiting,
            _of_sent(sums, len(part.withdrawn), language, short=True),
        ),
        _figure("final", t["final"], sums.final),
        _figure("long", copy.text("long", language, days=LONG_WAIT_DAYS), sums.long, oldest),
        _figure("short", t["col_short"], short.seats, where),
        _figure(
            "needing",
            t["col_needing"],
            needing,
            copy.text("in_courses", language, courses=copy.in_courses(many, language))
            if many
            else "",
        ),
        _figure("ready", t["ready"], way["ready"], looked),
    ]
    tones = {"long": "warning", "short": "warning", "needing": "critical"}
    means = {"short": t["short_means"], "needing": t["needing_means"]}
    opens = _opens(reach, department)
    for one in rows:
        # Of nobody, and of what is not known, there is nothing to say or to open.
        some = one["value"] not in (0, "–")
        one["tone"] = tones.get(one["key"], "") if some else ""
        one["means"] = means.get(one["key"], "")
        one["sign"] = f"rqdMeans-{one['key']}"
        one["url"] = opens.get(one["key"], "") if some else ""
    return rows


def _course_rows(
    courses: Sequence[Course],
    language: str,
    address: Callable[[Course], str],
    most: int | None = None,
) -> list[Row]:
    longest = max((course.students for course in courses), default=0)
    return [
        {
            "key": course.key,
            "code": course.code,
            "name": copy.course_name(course.name, course.name_ar, language),
            "url": address(course),
            "adding": course.adding,
            "changing": course.changing,
            "students": course.students,
            "split": copy.split_text(course.adding, course.changing, language),
            "final": course.final,
            "short": course.short,
            "needing": course.needing,
            "swaps": copy.text("swaps", language, n=copy.bdi(course.could_swap))
            if course.could_swap
            else "",
            "width": _width(course.students, longest),
            "adding_width": _width(course.adding, longest),
            "changing_width": _width(course.changing, longest),
        }
        for course in courses[:most]
    ]


def _group(own: Iterable[Sent], name: object, url: str = "", **extra: Any) -> Row:
    sums = counts.tally(own)
    return {
        "name": name,
        "url": url if sums.waiting else "",
        "waiting": sums.waiting,
        "final": sums.final,
        "long": sums.long,
        "oldest": sums.oldest,
        "answered": sums.answered,
        "sent": sums.sent,
        **extra,
    }


def _ranked(groups: list[Row], language: str) -> list[Row]:
    """The one with the most waiting first, with the lengths of the bars."""
    groups.sort(key=lambda one: (-one["waiting"], str(one["name"])))
    longest = groups[0]["waiting"] if groups else 0
    for one in groups:
        one["width"] = _width(one["waiting"], longest)
        one["done_of"] = copy.of_text(one["answered"], one["sent"], language) if one["sent"] else ""
    return groups


def _stands_out(numbers: Sequence[int]) -> bool:
    """Whether the first of them, the largest, is larger than every other."""
    return bool(numbers) and numbers[0] > 0 and (len(numbers) == 1 or numbers[0] > numbers[1])


def _way(demand: Demand, requests: Sequence[Sent], language: str, *, department: str = "") -> Row:
    """What the open requests meet, and why changes were not possible. ``department``: the one
    whose requests they are, for the links."""
    t = copy.strings(language)
    found = counts.in_the_way(demand, requests)
    looked = len(found)
    lines = Counter(copy.way_line(code) for code in found.values())
    order = list(copy.WAY)
    now = sorted(
        lines.items(), key=lambda one: (one[0] != counts.CLEAR, -one[1], order.index(one[0]))
    )
    refused = sorted(counts.refusals(requests).items(), key=lambda one: (-one[1], one[0]))
    longest, most = max(lines.values(), default=0), max((n for _code, n in refused), default=0)
    limited = looked < sum(one.waiting for one in requests)
    return {
        "title": copy.text("way_oldest", language, n=copy.bdi(looked))
        if limited
        else t["way_open"],
        "ready": lines[counts.CLEAR],
        # How many were looked at, where that is not all of them.
        "looked": looked if limited else 0,
        "open": [
            {
                "code": code,
                "label": copy.way_label(code, language),
                "url": list_address(department=department, way=code),
                "n": n,
                "width": _width(n, longest),
                "clear": code == counts.CLEAR,
            }
            for code, n in now
        ],
        "unknown": counts.seats_unknown(demand, requests),
        "refused": [
            {"label": copy.reason_label(code, language), "n": n, "width": _width(n, most)}
            for code, n in refused
        ],
    }


def _seats_line(demand: Demand, sides: Collection[str], language: str) -> SafeString:
    """Where the seat numbers of ``sides`` come from, and from which day."""
    if not demand.seats_known(sides):
        return copy.text("seats_unknown", language)
    return seats_of_day(demand.term, sides, language)


def seats_of_day(term: Term, sides: Collection[str], language: str) -> SafeString:
    """From which day the seat numbers on file are, for a page that shows some."""
    days = {
        side: days_said.day(day, language)
        for side, day in seats_uploaded(term).items()
        if side in sides
    }
    if len(days) == 2 and days["M"] != days["F"]:
        return copy.text("seats_on_both", language, men=days["M"], women=days["F"])
    if days and len(days) == len(sides):
        return copy.text("seats_on", language, date=next(iter(days.values())))
    if days:
        ((side, day),) = days.items()
        return copy.text("seats_on_side", language, date=day, side=copy.side_label(side, language))
    return copy.text("seats_undated", language)


def sides_among(sides: Iterable[str]) -> frozenset[str]:
    """The sides of some students. Where no record says it, both."""
    return SIDES & frozenset(sides) or SIDES


def _of_sides(demand: Demand, sides: Collection[str]) -> list[Sent]:
    """Everybody's requests, of the sides of the college that somebody has."""
    return [one for one in demand.requests if len(sides) == 2 or one.side in sides]


def _taught(demand: Demand, reach: Reach, departments: Iterable[str]) -> list[Course]:
    """The courses of ``departments``, whoever asks for them or needs them. What somebody has on
    one side of the college alone is counted among the students of that side."""
    same: dict[frozenset[str], set[str]] = defaultdict(set)
    for code in departments:
        same[reach.sides[code]].add(code)
    return counts.ranked(
        course
        for sides, codes in same.items()
        for course in counts.courses(
            demand, _of_sides(demand, sides), [one for one in demand.needs if one.side in sides]
        )
        if course.department in codes
    )


def _open_elsewhere(demand: Demand, reach: Reach, department: str, language: str) -> object:
    """Open requests for another term, which none of the numbers holds."""
    n = len(_theirs(demand.elsewhere, reach, department))
    if not n:
        return ""
    return copy.text("elsewhere", language, requests=copy.requests_text(n, language))


# ---------------------------------------------------------------------------
# The college, or several departments
# ---------------------------------------------------------------------------


def overview(demand: Demand, reach: Reach, language: str, *, course: str = "") -> Row:
    """Every department of the reader's beside the others."""
    page = partial(_address, "timetable_request_demand")
    t = copy.strings(language)
    part = _part(demand, reach)
    taken_back = Counter(one.department for one in part.withdrawn)
    outside = [one for one in counts.courses(demand, part.sent, part.needs) if not one.department]
    groups = [
        _department_row(
            [one for one in part.sent if one.department == code],
            [one for one in part.taught if one.department == code],
            _called(reach, code, language),
            page(department=code),
            withdrawn=_taken_back(taken_back.pop(code, 0), language),
            needing=_students(one for one in part.needed if demand.taught_by(one.code) == code),
        )
        for code in reach.departments
    ]
    unnamed = [one for one in part.sent if one.department not in reach.departments]
    if unnamed:
        # What is left of those taken back is of no department either.
        left = _taken_back(sum(taken_back.values()), language)
        groups.append(_group(unnamed, t["no_department"], short=None, needing=None, withdrawn=left))
    return {
        **_shared(demand, part, reach, "", outside, course, language),
        "tabs": _tabs(
            [
                ("courses", t["tab_courses"], len(part.taught)),
                ("departments", t["tab_departments"], len(groups)),
                ("outside", t["outside"], len(outside)),
            ],
            language,
        ),
        "courses_title": t["courses_college" if reach.whole else "courses_departments"],
        "courses_note": "" if reach.whole else t["courses_note"],
        "groups": _ranked(groups, language),
        "col_long": copy.text("col_long", language, days=LONG_WAIT_DAYS),
        "outside_title": t["outside"],
        "outside_note": t["outside_note"],
    }


def _tabs(lists: Iterable[tuple[str, str, int]], language: str) -> list[Row]:
    """What the page opens with, the other lists that hold something, and what stands in the way."""
    return [
        *(
            {"key": key, "label": label, "count": n}
            for key, label, n in lists
            if n or key == "courses"
        ),
        {"key": "way", "label": copy.strings(language)["way"], "count": ""},
    ]


def _shared(
    demand: Demand,
    part: _Part,
    reach: Reach,
    department: str,
    outside: Sequence[Course],
    course: str,
    language: str,
) -> Row:
    """What the page says of one department as of all of them."""
    address = partial(
        _address,
        "timetable_request_demand",
        # Whoever has one department reads it at the address without a name.
        department="" if department == reach.own else department,
    )
    sides = reach.sides[department] if department else reach.sides_of(reach.departments)
    chosen = _named(part.taught, course)
    way = _way(demand, part.sent, language, department=department)
    return {
        "figures": _figures(part, reach, department, way, language),
        "nothing": part.nothing,
        "courses": [
            {**row, "current": chosen is not None and row["key"] == chosen.key}
            for row in _course_rows(
                part.taught, language, lambda one: address(course=one.key) + f"#{COURSE_ANCHOR}"
            )
        ],
        "chosen": _course_pane(demand, chosen, part.sent, reach, department, language)
        if chosen
        else None,
        "outside": _outside_rows(demand, outside, sides, language, department=department),
        "way": way,
        # Beside every table with a number of seats in it.
        "seats": _seats_line(demand, sides, language) if part.taught or outside else "",
        "elsewhere": _open_elsewhere(demand, reach, department, language),
    }


def _outside_rows(
    demand: Demand,
    courses: Sequence[Course],
    sides: Collection[str],
    language: str,
    *,
    department: str = "",
) -> list[Row]:
    """Courses that others teach. Of the students only the reader's are counted, whose requests
    the link opens. The seats are everybody's, so what is short is counted among all who ask."""
    short_of = {
        course.key: course.short for course in counts.courses(demand, _of_sides(demand, sides))
    }
    rows = _course_rows(
        courses,
        language,
        lambda one: list_address(department=department, course=one.key) if one.students else "",
    )
    return [{**row, "short": short_of.get(row["key"])} for row in rows]


#: Where a link to a part of the page lands.
COURSE_ANCHOR = "rqdCourse"
COURSES_ANCHOR = "rqdCourses"
DEPARTMENTS_ANCHOR = "rqdDepartments"


def _department_row(
    own: Sequence[Sent], courses: Sequence[Course], name: str, url: str, **extra: Any
) -> Row:
    """A department among others: its own students, and the seats short in its courses."""
    known = [one.short for one in courses if one.short is not None]
    # Where no course of it is wanted, no seat is short.
    row = _group(own, name, short=None if courses and not known else sum(known), **extra)
    row["url"] = url
    return row


def _most_wanted(courses: Sequence[Course], language: str, *, final: bool = False) -> object:
    """The course that is asked for more than any other, in a sentence."""
    asked = sorted(courses, key=lambda course: -course.students)
    if not _stands_out([course.students for course in asked]):
        return ""
    first = asked[0]
    given = {
        "course": copy.bdi(first.code),
        "students": copy.students_text(first.students, language),
    }
    if final:
        if not first.final:
            return copy.text("course_most", language, **given)
        given["final"] = copy.of_them(first.final, language)
        return copy.text("course_most_final", language, **given)
    departments = len([code for code in first.asked_by if code])
    if departments < 2:
        return copy.text("course_most", language, **given)
    return copy.text(
        "course_most_from",
        language,
        **given,
        departments=copy.from_departments(departments, language),
    )


# ---------------------------------------------------------------------------
# One department
# ---------------------------------------------------------------------------


def department(demand: Demand, reach: Reach, code: str, language: str, *, course: str = "") -> Row:
    """A department's own students, and its courses whoever asks for them."""
    t = copy.strings(language)
    ours = reach.own == code
    part = _part(demand, reach, code)
    # What its own students want elsewhere: without it more would wait than there are courses.
    outside = [
        one for one in counts.courses(demand, part.sent, part.needs) if one.department != code
    ]
    accounts = advisors_with_accounts()
    advisors = _advisor_rows(part.sent, part.withdrawn, code, accounts, language)
    return {
        **_shared(demand, part, reach, code, outside, course, language),
        "tabs": _tabs(
            [
                ("courses", t["tab_courses"], len(part.taught)),
                ("advisors", t["tab_advisors"], len(advisors)),
                ("outside", t["tab_outside"], len(outside)),
            ],
            language,
        ),
        "courses_title": t["courses_ours" if ours else "courses_department"],
        "courses_note": t["courses_note"],
        "advisors_title": t["advisors_ours" if ours else "advisors_department"],
        "advisors": advisors,
        "advisors_never": _never_signed_in(part.sent, accounts, language),
        "outside_title": t["others_ours" if ours else "others_department"],
        "outside_note": t["others_note"],
    }


def one_course(
    demand: Demand, reach: Reach, department: str, course: str, language: str
) -> Row | None:
    """What the page has beside its courses while one of them is open. None where nobody asks for
    it, or needs it, any more."""
    part = _part(demand, reach, department)
    chosen = _named(part.taught, course)
    if chosen is None:
        return None
    return _course_pane(demand, chosen, part.sent, reach, department, language)


def _asks_for(request: Sent, course: str) -> bool:
    return any(ask.course == course and ask.kind != Kind.DROP for ask in request.asks)


def _named(courses: Sequence[Course], key: str) -> Course | None:
    """The course an address names. The bare code of two courses is the more wanted of them."""
    same = [one for one in courses if one.key == key] or [one for one in courses if one.code == key]
    return same[0] if same else None


def _course_pane(
    demand: Demand,
    course: Course,
    sent: Iterable[Sent],
    reach: Reach,
    department: str,
    language: str,
) -> Row:
    """The sections of one course: who wants in, who wants out, and whether there is a seat.
    ``sent``: what the reader's own students sent."""
    t = copy.strings(language)
    only_left = sorted(
        (one for one in course.sections if not one.entering),
        key=lambda one: (-one.leaving, natural_key(one.label)),
    )
    times = _times_of(demand, course.code, language)
    names = _names_of_all(language)
    who = sorted(course.asked_by.items(), key=lambda one: (-one[1], one[0]))
    ours = [one for one in sent if _asks_for(one, course.key)]
    return {
        "key": course.key,
        "code": course.code,
        "name": copy.course_name(course.name, course.name_ar, language),
        "say": _enough_seats(course, language),
        "adding": course.adding,
        "changing": course.changing,
        "sections": [
            {
                "label": one.label,
                "times": times.get(one.label, ""),
                "entering": one.entering,
                "leaving": one.leaving,
                "offered": one.seats.offered,
                # Both numbers, or none.
                "taken": one.seats.taken if one.seats.left is not None else None,
                "limit": one.seats.limit,
                "short": one.short,
            }
            for one in course.sections
            if one.entering
        ],
        # Without them, more want another section than the table has wanting out.
        "only_left": copy.text(
            "only_left",
            language,
            sections=copy.listed(
                [copy.counted(one.label, one.leaving) for one in only_left], language
            ),
        )
        if only_left
        else "",
        "swaps": [
            copy.text(
                "swap",
                language,
                a=copy.bdi(a),
                b=copy.bdi(b),
                students=copy.students_text(n, language),
            )
            for n, a, b in course.swaps
        ],
        "needing": course.needing,
        "seatless": [
            {
                "name": copy.text(
                    "with_side",
                    language,
                    place=copy.bdi(one.programme),
                    side=copy.side_label(one.side, language),
                ),
                "students": one.students,
                "final": one.final,
                "meets": copy.wall_label(one.wall, language),
            }
            for one in course.seatless
        ],
        "served": copy.text("served", language, n=copy.bdi(course.served)) if course.served else "",
        "who": [
            {
                "name": names.get(home) or t["no_department"],
                "n": n,
                "ours": bool(department) and home == department,
                "width": _width(n, who[0][1]),
            }
            for home, n in who
        ],
        "seats": _seats_line(demand, reach.sides[course.department], language),
        "open": {
            "text": copy.text(
                ("open_ours" if reach.own else "open_department") if department else "open_all",
                language,
                requests=copy.of_requests(len(ours), language),
            ),
            "course": copy.text("open_for", language, course=copy.bdi(course.code)),
            "url": list_address(department=department, course=course.key),
        }
        if ours
        else None,
    }


def _names_of_all(language: str) -> dict[str, str]:
    """Every department by its code: whoever asks for a course may be of any."""
    column = "name_ar" if language == "ar" else "name"
    return dict(Department.objects.values_list("code", column))


def _times_of(demand: Demand, code: str, language: str) -> dict[str, SafeString]:
    rows = real_sections.of_term(demand.term.year, demand.term.term).filter(course_key=code)
    return {
        row.section: copy.times_html(times_of([row]), language)
        for row in rows.prefetch_related("meetings")
    }


def _enough_seats(course: Course, language: str) -> SafeString:
    """Who asks for it, and whether there are seats for them, as far as the numbers go."""
    if not course.students:
        needing = copy.students_text(course.needing, language)
        return copy.text("asked_by_nobody", language, students=needing)
    students = copy.students_text(course.students, language)
    wanted = [one for one in course.sections if one.entering]
    known = [one.short for one in wanted if one.short is not None]
    short = sum(known)
    if not known:
        return copy.text("asked", language, students=students)
    if len(known) == len(wanted):
        if short:
            return copy.text("asked_short", language, students=students, n=copy.bdi(short))
        return copy.text("asked_enough", language, students=students)
    if short:
        return copy.text("asked_short_known", language, students=students, n=copy.bdi(short))
    return copy.text("asked_enough_known", language, students=students)


def advisor_name(advisor: str) -> str:
    """As the college calls them, else as their account does, else their number."""
    name, _signed_in = advisors_with_accounts().get(advisor, ("", True))
    return advisor_names([advisor]).get(advisor) or name or advisor


def _never_signed_in(
    requests: Iterable[Sent], accounts: Mapping[str, tuple[str, bool]], language: str
) -> SafeString | str:
    """How many wait for an advisor who has an account and never used it."""
    never = sum(
        one.waiting and one.advisor_id in accounts and not accounts[one.advisor_id][1]
        for one in requests
    )
    if not never:
        return ""
    return copy.text("advisors_never", language, students=copy.students_text(never, language))


def _advisor_rows(
    mine: Iterable[Sent],
    taken_back: Iterable[Sent],
    code: str,
    accounts: Mapping[str, tuple[str, bool]],
    language: str,
) -> list[Row]:
    """The department's students by who advises them. Those nobody's account advises are one row:
    what they send waits on the department from the start."""
    t = copy.strings(language)

    def key(one: Sent) -> str:
        return one.advisor_id if one.advisor_id in accounts else ""

    own: dict[str, list[Sent]] = defaultdict(list)
    for one in mine:
        own[key(one)].append(one)
    withdrawn = Counter(map(key, taken_back))
    names = advisor_names(own)
    rows = []
    for advisor, requests in own.items():
        name, signed_in = accounts.get(advisor, ("", True))
        rows.append(
            _group(
                requests,
                # The names of `advisor_name`, read once for all of them.
                names.get(advisor) or name or advisor or t["unrouted"],
                list_address(department=code, advisor=advisor or NO_ADVISOR),
                never=not signed_in,
                unrouted=not advisor,
                withdrawn=_taken_back(withdrawn[advisor], language),
            )
        )
    for row in _ranked(rows, language):
        row["ago"] = "" if row["oldest"] is None else copy.ago_text(row["oldest"], language)
    return rows


# ---------------------------------------------------------------------------
# The first page of whoever is in charge
# ---------------------------------------------------------------------------


def first_page(staff: service.Staff, language: str, now: datetime) -> Row | None:
    """The main numbers of ``staff``'s page of sums, each with the list of the requests it counted,
    and what to look at first. None for somebody whose account has no programme.

    What stands in the way of the requests is not told here: it takes a check of each one, which
    only the page of sums itself is worth.
    """
    demand = counts.read(now)
    reach = reach_of(staff, demand, language)
    if not reach.departments:
        return None
    part = _part(demand, reach, reach.own)
    sides = reach.sides_of(reach.departments)
    opens = {
        **_opens(reach, reach.own),
        "short": sums_address() + f"#{COURSES_ANCHOR}",
        "needing": sums_address() + f"#{COURSES_ANCHOR}",
    }
    figures = [
        *_waiting_figures(
            part.sums,
            "waiting_ours" if reach.own else "waiting",
            _of_sent(part.sums, len(part.withdrawn), language),
            language,
        ),
        _seats_figure(part.taught, "short_ours", language),
        _seatless_figure(part.needed, part.taught, "needing_ours", language),
    ]
    for one in figures:
        # Of nobody, and of what is not known, there is nothing to open.
        one["url"] = opens[one["key"]] if one["value"] not in (0, "–") else ""
    return {
        "own": reach.own,
        "place": place(reach, reach.own, language),
        "term": copy.term_text(*demand.term, language),
        "url": sums_address(),
        "t": copy.strings(language),
        "nothing": part.nothing,
        "sums": part.sums,
        # And all that are open, also for another term: as many as their list has.
        "open": counts.tally([*part.sent, *_theirs(demand.elsewhere, reach, reach.own)]),
        "figures": figures,
        "courses": _course_rows(part.taught, language, _pane_of, MOST_COURSES),
        "courses_more": {
            "text": copy.more_text(len(part.taught) - MOST_COURSES, language),
            "url": sums_address() + f"#{COURSES_ANCHOR}",
        }
        if len(part.taught) > MOST_COURSES
        else None,
        "say": _most_short(part.taught, language)
        or _most_wanted(part.taught, language, final=not reach.own),
        "needed": _most_needed(part.taught, language),
        "never": _never_signed_in(part.sent, advisors_with_accounts(), language),
        "seats": _seats_line(demand, sides, language) if part.taught else "",
        "seats_missing": bool(part.taught) and not demand.seats_known(sides),
        "elsewhere": _open_elsewhere(demand, reach, reach.own, language),
    }


def _pane_of(course: Course) -> str:
    """The sections of a course and who asks for them, on the page of its department."""
    return sums_address(department=course.department, course=course.key) + f"#{COURSE_ANCHOR}"


def _most_short(courses: Sequence[Course], language: str) -> SafeString | str:
    """The course that needs seats more than any other, by the number its line on the page of sums
    has, in a sentence that opens its sections and who asks for them."""
    first = sorted(courses, key=lambda course: -(course.short or 0))[:2]
    needs = [course.short or 0 for course in first]
    if not _stands_out(needs):
        return ""
    full = [one.label for one in first[0].sections if one.short]
    return copy.text(
        "short_most",
        language,
        course=_opened(first[0], map(section_gender, full), language),
        seats=copy.seats_text(needs[0], language),
        sections=copy.in_sections(len(full), language),
    )


def _most_needed(courses: Sequence[Course], language: str) -> SafeString | str:
    """The course in which more students find no seat than in any other, in such a sentence."""
    first = sorted(courses, key=lambda course: -course.needing)[:2]
    if not _stands_out([course.needing for course in first]):
        return ""
    return copy.text(
        "needing_most",
        language,
        course=_opened(first[0], (one.side for one in first[0].seatless), language),
        students=copy.students_text(first[0].needing, language),
    )


def _opened(course: Course, sides: Iterable[str], language: str) -> SafeString:
    """The course, with the way to it on the page of its department. A new section is for one side
    of the college, so that side is named where the whole need is on it."""
    name: SafeString = format_html('<a href="{}">{}</a>', _pane_of(course), copy.bdi(course.code))
    side, *others = set(sides)
    if side not in SIDES or others:
        return name
    return copy.text("with_side", language, place=name, side=copy.side_label(side, language))


# ---------------------------------------------------------------------------
# The list of requests
# ---------------------------------------------------------------------------


def advisor_counts(
    demand: Demand, waiting: Iterable[uuid.UUID], language: str
) -> dict[str, tuple[int, str]]:
    """Of the requests that wait on an advisor: how many are of students in their final term, how
    many have waited long, and how many are ready to be registered, with a word where the free
    seats of some of these are not known."""
    on_them = set(waiting)
    requests = [one for one in (*demand.requests, *demand.elsewhere) if one.pk in on_them]
    sums = counts.tally(requests)
    ready = list(counts.in_the_way(demand, requests).values()).count(counts.CLEAR)
    unknown = ready and counts.seats_unknown(demand, requests)
    note = copy.strings(language)["ready_note_unknown"] if unknown else ""
    return {"final": (sums.final, ""), "long": (sums.long, ""), "ready": (ready, note)}


#: The sections of one course in which somebody needs a seat, and how they read. No section is a
#: drop.
_Place = tuple[str, tuple[counts.Section, ...]]


def _place(ask: Ask) -> _Place:
    """Who keeps the lecture and asks for another lab needs a seat in the lab alone, and stands
    apart from whoever needs both. Somebody who only gives a section up needs none."""
    return joined_labels(label for _code, label in ask.enters) or ask.section, ask.enters


@dataclass(frozen=True)
class _SectionAsked:
    """A course's section, or its drop, with the requests that name it."""

    course: str
    code: str
    label: str
    needs: tuple[counts.Section, ...]
    asked: tuple[tuple[Sent, Ask], ...]


def by_course(
    demand: Demand,
    requests: Iterable[Sent],
    language: str,
    *,
    own: Collection[uuid.UUID],
    reader: str,
    number: object = 1,
    only: str = "",
) -> Row:
    """``requests`` course by course: the sections each asks for, with who asks, what stands in
    the way of each and whether there is a seat. ``own``: every request the reader may see, listed
    here or not; the others are only counted. ``reader`` says whose students they are: 'yours',
    'theirs', or 'look' for somebody who answers nobody. ``only``: the one course that the list is
    narrowed to."""
    t = copy.strings(language)
    # In their final term first, then whoever has waited longest.
    in_order = sorted(requests, key=lambda one: (not one.final, one.sent_at, one.reference))
    asked: dict[str, dict[_Place, list[tuple[Sent, Ask]]]] = defaultdict(lambda: defaultdict(list))
    for request in in_order:
        for ask in request.asks:
            if only in ("", ask.course, ask.code):
                asked[ask.course][_place(ask)].append((request, ask))
    students = {key: sum(map(len, rows.values())) for key, rows in asked.items()}
    final = {
        key: sum(one.final for own_rows in rows.values() for one, _ask in own_rows)
        for key, rows in asked.items()
    }
    many = sorted(
        (key for key in asked if students[key] > 1),
        key=lambda key: (-students[key], -final[key], natural_key(key)),
    )
    single = sorted((key for key in asked if students[key] == 1), key=natural_key)
    share = len(single) > MOST_ALONE
    sections = [row for key in (*many, *single) for row in _sections_asked(key, asked[key])]
    pages = _pages(sections)
    page = pages[_page_number(number, len(pages)) - 1]
    details = _Details(demand, page, in_order, own, language)

    groups: list[Row] = []
    for one in page:
        alone = share and students[one.course] == 1
        key = "" if alone else one.course
        if not groups or groups[-1]["key"] != key:
            groups.append(
                {
                    "key": key,
                    "code": "" if alone else one.code,
                    "name": copy.text(
                        "singles", language, courses=copy.courses_text(len(single), language)
                    )
                    if alone
                    else details.name_of(one),
                    "count": "" if alone else students[one.course],
                    "rows": [],
                }
            )
        groups[-1]["rows"].append(details.row(one, alone=alone))
    # Whoever has no course to stand under is not forgotten. As in the list by student, those who
    # sent their request back come before everybody.
    made = [one for one in in_order if not one.asks]
    back = [one for one in made if one.sent_back] if page is pages[0] else []
    marked = [one for one in made if not one.sent_back] if page is pages[-1] else []
    if many and reader != "look" and groups[0]["key"] == many[0]:
        groups[0]["say"] = copy.text(
            "together_yours" if reader == "yours" else "together",
            language,
            course=copy.bdi(groups[0]["code"]),
            students=copy.of_students(students[many[0]], language),
        )
    return {
        "groups": groups,
        "back": [details.person(one) for one in back],
        "marked": [details.person(one) for one in marked],
        "others": any(row["others"] for group in groups for row in group["rows"]),
        "seats": _seats_line(demand, sides_among(one.side for one in in_order), language)
        if any(one.label for one in sections)
        else "",
        "number": _page_number(number, len(pages)),
        "pages": len(pages),
        "students_label": t["col_yours" if reader == "yours" else "col_theirs"],
        "others_label": t["col_others_yours" if reader == "yours" else "col_others"],
    }


def _sections_asked(
    course: str, rows: Mapping[_Place, list[tuple[Sent, Ask]]]
) -> list[_SectionAsked]:
    """The most wanted section first, and the drop, which is of no section, last."""
    return [
        _SectionAsked(course, asked[0][1].code, label, needs, tuple(asked))
        for (label, needs), asked in sorted(
            rows.items(),
            key=lambda one: (not one[0][0], -len(one[1]), natural_key(one[0][0]), not one[0][1]),
        )
    ]


def _pages(sections: Sequence[_SectionAsked]) -> list[list[_SectionAsked]]:
    pages: list[list[_SectionAsked]] = [[]]
    held = 0
    for one in sections:
        if pages[-1] and held + len(one.asked) > STUDENTS_ON_A_PAGE:
            pages.append([])
            held = 0
        pages[-1].append(one)
        held += len(one.asked)
    return pages


def _page_number(value: object, last: int) -> int:
    """The page an address names: the nearest there is, and the first for what is no number."""
    text = str(value)
    if not (text.isascii() and text.isdigit() and len(text) < 10):
        return 1
    return min(max(1, int(text)), last)


class _Details:
    """What the rows of one page show beside the count."""

    def __init__(
        self,
        demand: Demand,
        page: Sequence[_SectionAsked],
        requests: Sequence[Sent],
        own: Collection[uuid.UUID],
        language: str,
    ) -> None:
        self.demand, self.language = demand, language
        shown = {request.pk: request for row in page for request, _ask in row.asked}
        #: What the checks say of them. One section that very many ask for is not cut, so there
        #: is a limit to how many are checked for one page.
        self.found = counts.findings(demand, list(shown.values())[: counts.MOST_CHECKED])
        numbers = {request.student_id for request in shown.values()}
        numbers |= {request.student_id for request in requests if not request.asks}
        self.names = dict(
            Student.objects.filter(student_id__in=numbers).values_list("student_id", "name")
        )
        rows = real_sections.of_term(demand.term.year, demand.term.term).filter(
            course_key__in={row.code for row in page}
        )
        self.on_file = {
            (row.course_key, row.section): row for row in rows.prefetch_related("meetings")
        }
        #: Who wants each section, of all whom the reader does not see.
        self.others: dict[counts.Section, set[uuid.UUID]] = defaultdict(set)
        for request in demand.requests:
            if request.pk not in own:
                for ask in request.asks:
                    for section in ask.enters:
                        self.others[section].add(request.pk)

    def name_of(self, one: _SectionAsked) -> SafeString:
        ask = one.asked[0][1]
        return copy.course_name(ask.name, ask.name_ar, self.language)

    def times(self, one: _SectionAsked) -> SafeString | str:
        rows = [self.on_file.get((one.code, label)) for label in split_labels(one.label)]
        found = [row for row in rows if row is not None]
        return copy.times_html(times_of(found), self.language) if found else ""

    def row(self, one: _SectionAsked, *, alone: bool) -> Row:
        others = set().union(*(self.others[section] for section in one.needs))
        seats = self.free(one.needs)
        return {
            "code": one.code if alone else "",
            "name": self.name_of(one) if alone else "",
            "label": one.label,
            "times": self.times(one) if one.label else "",
            "students": [
                {**self.student(request, ask), "problems": self.problems(request, ask, one, seats)}
                for request, ask in one.asked
            ],
            # A drop needs no seat, so there is nobody to share one with.
            "others": len(others) if one.needs else None,
            **seats,
        }

    def free(self, needed: Sequence[counts.Section]) -> Row:
        """The seats free now for whoever comes to all of ``needed``. Where one of a lecture and
        its lab is gone or full and the other is not, it is named."""
        seats = {label: self.demand.seats_of((code, label)) for code, label in needed}
        left = {label: one.left for label, one in seats.items() if one.left is not None}
        gone = [label for label, one in seats.items() if not one.offered]
        full = [label for label, free in left.items() if free <= 0]
        named = gone or full
        return {
            "free": min(left.values()) if left and len(left) == len(seats) else None,
            "full": bool(full) and not gone,
            "gone": bool(gone),
            "which": joined_labels(named) if len(named) < len(seats) else "",
        }

    def problems(
        self, request: Sent, ask: Ask, one: _SectionAsked, seats: Mapping[str, object]
    ) -> list[SafeString]:
        """What the checks found about this change, or about the request as a whole: that is told
        where a seat is needed, and in every row of a request that needs none. What the row says of
        its seats is not said again beside each student. Of a request with an answer to every
        change nothing is left to check."""
        if request.marked:
            return []
        seeking = [each for each in request.asks if each.enters and not each.refused]
        whole = ask in seeking or not seeking
        found = self.found.get(request.pk)
        if found is None:
            return [copy.text("unchecked", self.language)] if whole else []
        changes = {each.code for each in request.asks}
        labels = {label for _code, label in one.needs}
        told = []
        for problem in found.problems:
            same = problem.course == ask.code
            if same and problem.code == SECTION_GONE and seats["gone"]:
                continue
            if same and problem.code == SECTION_FULL and seats["full"]:
                if labels.issuperset(split_labels(problem.section)):
                    continue
            here = same or (problem.code == CLASH and ask.code in problem.others)
            if here or (whole and problem.course not in changes):
                told.append(problem_text(problem, self.language))
        if found.untimed and whole:
            courses = copy.listed(found.untimed, self.language)
            told.append(staff_text("check_untimed", self.language, courses=courses))
        return told

    def person(self, request: Sent) -> Row:
        return {
            "name": self.names.get(request.student_id) or "",
            "number": request.student_id,
            "url": reverse("staff_timetable_request", args=[request.reference]),
            "final": request.final,
            "sent_back": request.sent_back,
            "wrote": request.wrote,
            # A list of all that is open holds those who have been asked something too.
            "asked": request.status == S.NEEDS_INFORMATION,
            "ago": copy.ago_text(request.days, self.language),
        }

    def student(self, request: Sent, ask: Ask) -> Row:
        """Somebody who asks for a section, with what they ask."""
        moved = ask.kind == Kind.CHANGE and ask.held
        # Of a lecture and a lab, the one that is given up for the one they need.
        given = joined_labels(label for _code, label in ask.leaves) if ask.enters else ""
        return {
            **self.person(request),
            "kind": KIND_KEY[ask.kind],
            "icon": KIND_ICON[ask.kind],
            "label": copy.text("from_section", self.language, section=copy.bdi(given or ask.held))
            if moved
            else copy.kind_label(ask.kind, self.language),
            "refused": ask.refused,
        }


__all__ = [
    "COURSES_ANCHOR",
    "DEPARTMENTS_ANCHOR",
    "NO_ADVISOR",
    "STUDENTS_ON_A_PAGE",
    "Reach",
    "advisor_counts",
    "advisor_name",
    "all_of",
    "by_course",
    "choices",
    "department",
    "first_page",
    "list_address",
    "one_course",
    "overview",
    "own_list_by_course",
    "place",
    "reach_of",
    "seats_of_day",
    "sides_among",
    "sums_address",
]
