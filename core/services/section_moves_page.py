"""What the pages about moving a student to another section show, built from `section_moves`.

The views decide who may look and answer the request. This module reads what the address asks
for, and turns a section, its students and somebody who needs a place into rows for the
templates and classes for the drawn weeks (`static/js/plan-week.js`). Every sentence comes from
`section_moves_copy`. Nothing here writes.

WHO IS NAMED. A head of department reads the names of the students of their own programmes. The
others in a section are counted and nothing more. With the roles (``ACCESS_ROLES_ENABLED``) the
students are those of the programmes and the side that the person's roles cover, and somebody
who is only an advisor of single students does not come here (`may_look`).
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from functools import cached_property
from typing import Any
from urllib.parse import urlencode

from django.db.models import QuerySet
from django.http import QueryDict
from django.urls import reverse
from django.utils.html import format_html, format_html_join
from django.utils.safestring import SafeString

from core.models import Student, TimetableRequestChange
from core.services import section_moves as moves
from core.services import section_moves_copy as copy
from core.services import timetable_request_copy as requests_copy
from core.services.access.catalogue import STUDENTS_VIEW
from core.services.class_week import Facts
from core.services.course_identity import name_in_arabic
from core.services.exam_roster_view import normalise_search_text
from core.services.rbac import ROLE_GENERAL_ADVISOR
from core.services.readable_names import course_name
from core.services.section_planning import LOCAL_DEPARTMENTS
from core.services.section_register import Person, Register, Section, code_of
from core.services.section_swaps import Change, Way
from core.services.student_home_week import week_days
from core.services.timetable_feedback_staff import (
    Staff,
    bare,
    may_open_student_record,
    students_in,
)

Kind = TimetableRequestChange.Kind

#: The colours of a week (``--c1`` to ``--c10``): the course asked about has the first
#: of these. Where one student's change is shown, the other course that changes has the second
#: and the rest stays grey, so that the two stand out.
HUES = (3, 1, 2, 4, 5, 6, 7, 8, 9, 10)
#: Students of a group shown at first, and how many more than that are simply shown as well.
SHOWN, SPARE = 8, 2
#: Ways to give a place shown at first, and other ways for one student.
WAYS_SHOWN, OTHER_WAYS = 6, 4
#: From here on a course's sections are drawn small: without their times and programmes.
MANY_SECTIONS = 9
#: The largest number the student field and an id can hold: asked for more, a database refuses.
_MAX_STUDENT, _MAX_ID = 2**31 - 1, 2**63 - 1
_MAX_LIMIT = 999


def may_look(staff: Staff | None) -> bool:
    """Whether these pages are for ``staff``: somebody in charge of programmes."""
    if staff is None:
        return False
    return staff.access is None or staff.access.has_area(STUDENTS_VIEW)


def looks_at_everybody(staff: Staff) -> bool:
    if staff.access is not None:
        return staff.access.covers_student(STUDENTS_VIEW, {}, in_area=True)
    return staff.role != ROLE_GENERAL_ADVISOR


def students_of(staff: Staff) -> QuerySet[Student]:
    """The students of a ``staff`` who does not look at everybody."""
    if staff.access is not None:
        return Student.objects.filter(
            staff.access.students(STUDENTS_VIEW, in_area=True, spelt=bare)
        )
    return students_in(staff.departments)


def _typed(value: object) -> str:
    """One value of the address, without its spaces. Digits as an Arabic keyboard types them are
    the same numbers."""
    text = "".join(str(value or "").replace("\x00", "").split())[:40]
    return "".join(str(unicodedata.decimal(c)) if c.isdecimal() else c for c in text)


def _number(typed: str, most: int) -> int | None:
    """The number that was typed, from 1 to ``most``, or None."""
    if not (typed.isascii() and typed.isdigit()) or len(typed) > 19:
        return None
    return int(typed) if 1 <= int(typed) <= most else None


@dataclass(frozen=True)
class Asked:
    """What the address of a section's page asks for."""

    #: How many students a section may hold, as typed.
    limit: str = ""
    #: Who needs a place, as typed.
    need: str = ""
    #: The only section the students may go to, by its id.
    to: str = ""
    #: A group of students, or one student. The group of a student follows from the student.
    group: str = ""
    student: str = ""
    #: Which of the ways of that student, or of giving the place: the first is the best.
    way: str = ""
    #: ``leave`` or ``ways``: which of the two the page is to show, where it could show both.
    show: str = ""
    everybody: bool = False

    @classmethod
    def read(cls, query: QueryDict) -> Asked:
        named = ("limit", "need", "to", "group", "student", "way", "show")
        return cls(
            **{key: _typed(query.get(key)) for key in named}, everybody=query.get("all") == "1"
        )

    @property
    def largest(self) -> int | None:
        return _number(self.limit, _MAX_LIMIT)

    @property
    def way_number(self) -> int:
        return _number(self.way, 99) or 1

    def address(self, section: Section, at: str = "", **changes: Any) -> str:
        """The page of a section with what is asked for, changed by ``changes``."""
        asked = replace(self, **changes)
        # A limit nobody can use is not carried along.
        limit = asked.limit if asked.largest is not None else ""
        values = {
            "limit": limit,
            "need": asked.need,
            "to": asked.to,
            "show": asked.show,
            "group": asked.group,
            "student": asked.student,
            "way": asked.way if asked.way_number > 1 else "",
            "all": "1" if asked.everybody else "",
        }
        query = urlencode({key: value for key, value in values.items() if value})
        url = section_url(section)
        return f"{url}{'?' if query else ''}{query}{'#' if at else ''}{at}"


def section_url(section: Section) -> str:
    return reverse("section_move", args=[section.id])


def row_anchor(sections: Sequence[Section], side: str) -> str:
    """The id of a course's row in the list, where the pages of its sections lead back to. Two
    courses may have one code, so it is named after its first section."""
    return f"mvCourse-{side or 'all'}-{sections[0].id}"


def record_url(person: Person) -> str:
    return reverse("advisor_portfolio_student_graduation_page", args=[person.id])


def course_names(courses: Iterable[str], language: str) -> dict[str, str]:
    """What the codes of the courses are called, in the reader's language where that is on file."""
    from core.services.student_sections import arabic_term_section_course_names
    from core.services.virtual_advisor import _course_names

    codes = {code_of(course) for course in courses}
    names = _course_names(codes)
    if language == "ar":
        names.update(arabic_term_section_course_names(codes))
    return names


def called(register: Register, course: str, names: Mapping[str, str], language: str) -> str:
    """What a course is called. ``names`` is by code (`course_names`), so where a code is the
    code of two courses each is called what its own plans, or the registrar, call it. So is one
    of them that runs alone."""
    in_plans, on_record = register.names_of(course)
    if course == code_of(course) and not name_in_arabic(in_plans):
        return names.get(course) or on_record
    return (on_record or in_plans) if language == "ar" else (in_plans or on_record)


# ---------------------------------------------------------------------------
# The list of courses
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CourseRow:
    """A course with a choice of sections, for one side of the college."""

    code: str
    name: str
    #: What its plans and the registrar call it, for whoever searches in the other language.
    names: tuple[str, str]
    #: "M", "F", or "" when its sections do not say.
    side: str
    sections: tuple[Section, ...]

    @property
    def students(self) -> int:
        return sum(section.students for section in self.sections)

    @property
    def anchor(self) -> str:
        return row_anchor(self.sections, self.side)

    @property
    def of_the_college(self) -> bool:
        """Whether the college teaches it, by the letters of its code. The flags on file
        disagree with one another about this."""
        letters = re.match(r"[A-Z]+", self.code)
        return letters is not None and letters[0] in LOCAL_DEPARTMENTS

    @property
    def links(self) -> list[dict[str, Any]]:
        return [
            {"label": s.label, "students": s.students, "url": section_url(s)} for s in self.sections
        ]


def _sides(sections: Iterable[Section]) -> list[str]:
    """The sides the sections are for, the male students first."""
    return sorted({section.side for section in sections if section.side}, reverse=True) or [""]


def course_rows(
    register: Register, language: str, *, seen: Collection[int] | None = None
) -> list[CourseRow]:
    """Every course a student could change the section of, one row for each side. With ``seen``
    only those where one of these sections is among them."""
    register.load(register.courses)
    listed = [course for course in register.courses if not register.is_tied(course)]
    names = course_names(listed, language)
    rows = []
    for course in listed:
        for side in _sides(register.sections_of(course)):
            sections = register.sections_of(course, side)
            if len(sections) < 2:
                continue
            if seen is not None and not any(section.id in seen for section in sections):
                continue
            name = called(register, course, names, language)
            rows.append(CourseRow(code_of(course), name, register.names_of(course), side, sections))
    return rows


def matching(rows: Sequence[CourseRow], typed: str, language: str) -> list[CourseRow]:
    """The rows in which every word that was typed is found: in the code, in the course's name
    in either language, or in the label of a section."""
    words = normalise_search_text(typed).split()
    if not words:
        return list(rows)
    other = course_names([row.code for row in rows], "en" if language == "ar" else "ar")
    found = []
    for row in rows:
        labels = [section.label for section in row.sections]
        text = normalise_search_text(
            " ".join([row.code, row.name, *row.names, other.get(row.code, ""), *labels])
        )
        if all(word in text for word in words):
            found.append(row)
    return found


# ---------------------------------------------------------------------------
# One section
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Page:
    """The page of one section, for one person looking at it."""

    register: Register
    section: Section
    staff: Staff
    asked: Asked
    language: str

    # -- what is looked up ------------------------------------------------------

    @cached_property
    def search(self) -> moves.Search:
        return moves.Search(self.register, limit=self.asked.largest)

    @cached_property
    def code(self) -> str:
        return code_of(self.section.course)

    @cached_property
    def tied(self) -> bool:
        return self.register.is_tied(self.section.course)

    @cached_property
    def beside(self) -> tuple[Section, ...]:
        """The sections of the course on this side, this one among them."""
        return self.register.sections_of(self.section.course, self.section.side)

    def may_see(self, person: Person) -> bool:
        student = {"program": person.programme, "section": person.side}
        if self.staff.access is not None:
            return self.staff.access.covers_student(STUDENTS_VIEW, student, in_area=True)
        return may_open_student_record(self.staff, student)

    @cached_property
    def _found(self) -> dict[int, Person]:
        """The students of the section and the one who needs a place, read together."""
        typed = _number(self.asked.need, _MAX_STUDENT)
        return self.register.people(self._ids | ({typed} if typed else set()))

    @cached_property
    def _ids(self) -> set[int]:
        return set(self.register.student_ids(self.section))

    @cached_property
    def here(self) -> list[Person]:
        """The students of the section whose names this person may read."""
        return [p for p in self._found.values() if p.id in self._ids and self.may_see(p)]

    @cached_property
    def needy(self) -> Person | None:
        """Who needs the place, when the number is one of a student this person may see."""
        typed = _number(self.asked.need, _MAX_STUDENT)
        person = self._found.get(typed) if typed else None
        return person if person is not None and self.may_see(person) else None

    @cached_property
    def need(self) -> moves.Need | None:
        return self.search.need(self.needy, self.section.course) if self.needy else None

    @cached_property
    def outcome(self) -> str:
        return self.search.outcome(self.need, self.section) if self.need else ""

    @cached_property
    def record(self) -> moves.Record:
        """The course against the record of who needs it."""
        assert self.needy is not None
        return moves.record_of(
            self.needy, self.section.course, self.register.academic_year, self.register.term
        )

    @cached_property
    def only(self) -> Section | None:
        """The one section the students may go to, when one was chosen."""
        wanted = _number(self.asked.to, _MAX_ID)
        return next((s for s in self.targets if s.id == wanted), None)

    @cached_property
    def targets(self) -> list[Section]:
        return [s for s in self.beside if s.id != self.section.id and s.readable]

    @cached_property
    def verdicts(self) -> dict[str, list[moves.Verdict]]:
        """What each student could do, by group and the best first."""
        groups: dict[str, list[moves.Verdict]] = {group: [] for group in moves.GROUPS}
        for person in self.here:
            verdict = self.search.verdict(person, self.section, self.only)
            groups[verdict.group].append(verdict)
        for group, found in groups.items():
            found.sort(key=lambda v: (v.best.order if v.best else (), v.person.name, v.person.id))
            if group == moves.CANNOT:
                found.sort(key=lambda v: v.why_not == moves.CLASHES, reverse=True)
        return groups

    @cached_property
    def chosen(self) -> moves.Verdict | None:
        """The student whose week is drawn: the one asked for, else the first of the group."""
        everybody = [verdict for found in self.verdicts.values() for verdict in found]
        wanted = _number(self.asked.student, _MAX_STUDENT)
        asked_for = next((v for v in everybody if v.person.id == wanted), None)
        if asked_for is not None:
            return asked_for
        of_group = self.verdicts.get(self.asked.group)
        if of_group is not None:
            return of_group[0] if of_group else None
        return everybody[0] if everybody else None

    @cached_property
    def group(self) -> str:
        if self.chosen is not None:
            return self.chosen.group
        return self.asked.group if self.asked.group in moves.GROUPS else moves.GAIN

    @cached_property
    def shows_ways(self) -> bool:
        """Whether the page shows the ways to give the place, or who could leave the section.

        The ways come first where they help more: nobody may have to move, or only somebody in
        another section."""
        if self.need is None or not self.need.ways or self.tied:
            return False
        if self.asked.show in ("leave", "ways"):
            return self.asked.show == "ways"
        return self.outcome in (moves.FREE, moves.UNKNOWN, moves.ELSEWHERE)

    @cached_property
    def drawn(self) -> Person | None:
        """Whose week is on the page."""
        if self.tied:
            return None
        if self.shows_ways:
            return self.needy
        return self.chosen.person if self.section.readable and self.chosen else None

    @cached_property
    def names(self) -> dict[str, str]:
        """What the courses on the page are called."""
        week = self.drawn.week if self.drawn else ()
        return course_names({self.section.course, *week}, self.language)

    def name_of(self, section: Section) -> str:
        return called(self.register, section.course, self.names, self.language)

    # -- the parts of the page --------------------------------------------------

    def view(self) -> dict[str, Any]:
        """Everything the template shows."""
        t = self._text
        view: dict[str, Any] = {
            "page_title": copy.plain(
                "title", self.language, course=self.code, section=self.section.label
            ),
            "term": copy.term_text(self.register.academic_year, self.register.term, self.language),
            "code": self.code,
            "name": self.name_of(self.section),
            "times": copy.times_html(self.section.times, self.language),
            "row": row_anchor(self.beside, self.section.side),
            "asked": self.asked,
            "limit_wrong": bool(self.asked.limit) and self.asked.largest is None,
            "strip": self._strip(),
            "problem": "",
            "need": None,
            "ways": None,
            "leave": None,
        }
        if self.tied:
            view["problem"] = t("tied", course=copy.bdi(self.code))
            return view
        view["need"] = self._need_view()
        if self.shows_ways:
            view["ways"] = self._ways_view()
        else:
            view["leave"] = self._leave_view()
        return view

    def _text(self, key: str, **params: object) -> SafeString:
        return copy.text(key, self.language, **params)

    def _strip(self) -> dict[str, Any]:
        """The sections of the course beside one another."""
        largest = self.asked.largest
        nobody: dict[str, Any] = {"group": "", "student": "", "everybody": False}
        # Programmes that are the same for all of them are said once, and not in every one.
        apart = len({frozenset(section.programmes) for section in self.beside}) > 1

        def programmes(section: Section) -> SafeString | str:
            return copy.listed(section.programmes, self.language) if section.programmes else ""

        return {
            "title": self._text("sections_title", course=copy.bdi(self.code)),
            "sum": self._text(
                "sections_sum",
                students=copy.students_text(sum(s.students for s in self.beside), self.language),
                sections=copy.sections_text(len(self.beside), self.language),
            ),
            "open_to": "" if apart else programmes(self.section),
            "many": len(self.beside) >= MANY_SECTIONS,
            "sections": [
                {
                    "id": section.id,
                    "label": section.label,
                    "url": self.asked.address(section, to="", way="", show="", **nobody),
                    "current": section.id == self.section.id,
                    "full": self.search.is_full(section),
                    "count": self._text(
                        "section_count",
                        n=format_html("<strong>{}</strong>", section.students),
                        limit=largest,
                    )
                    if largest
                    else copy.students_text(section.students, self.language),
                    "share": min(100, round(section.students * 100 / largest)) if largest else None,
                    "times": copy.times_lines(section.times, self.language),
                    "programmes": programmes(section) if apart else "",
                }
                for section in self.beside
            ],
        }

    # -- somebody who needs a place

    def _need_view(self) -> dict[str, Any]:
        """The question who needs a place, and what the search says."""
        view: dict[str, Any] = {
            "title": self._text("need_title", section=copy.bdi(self.section.label)),
            "error": "",
            "record": "",
            "say": None,
            "clear": self.asked.address(self.section, "mvNeed", need="", show="", way=""),
        }
        if not self.asked.need:
            return view
        if self.needy is None:
            if not (self.asked.need.isascii() and self.asked.need.isdigit()):
                key = "need_not_number"
            elif looks_at_everybody(self.staff):
                key = "need_unknown"
            else:
                # The same words for a number nobody has and for somebody else's student.
                key = "need_not_yours" if self.staff.access is None else "need_not_covered"
            view["error"] = self._text(key)
            return view
        assert self.need is not None
        if self.outcome != moves.SEATED and self.record.problems:
            said = ((copy.problem_text(p, self.language),) for p in self.record.problems)
            view["record"] = self._text("need_record", problems=format_html_join(" · ", "{}", said))
        view["say"] = self._say(self.need)
        return view

    def _say(self, need: moves.Need) -> dict[str, Any]:
        """The answer in words: one bold sentence, what follows from it, and where to go."""
        lead, body = self._answer(need)
        good = self.outcome in (moves.FREE, moves.SEATED)
        untold = self.outcome in (moves.UNKNOWN, moves.NO_TIMES)
        return {
            "kind": "ok" if good else "info" if untold else "warn",
            "icon": "check" if good else "info" if untold else "warning",
            "tone": "done" if good else "info" if untold else "warning",
            "lead": lead,
            "body": body,
            "links": self._need_links(need),
            "blocked": [
                copy.clash_text(blocked, self.language)
                for blocked in (() if need.ways else need.blocked)
            ],
            "notes": self._need_notes(need),
        }

    def _need_notes(self, need: moves.Need) -> list[SafeString]:
        """What the answer leaves open, for whoever gives the place."""
        t, person, course = self._text, need.person, copy.bdi(self.code)
        notes = []
        if self.section.course != self.code and self.section.course not in person.week:
            title = copy.course_title(self.name_of(self.section))
            notes.append(t("need_two_courses", course=course, title=title))
        if self.outcome == moves.SEATED:
            return [*notes, copy.other_side(person, self.language)] if person.misplaced else notes
        if need.unknown:
            notes.append(copy.not_compared(need.unknown, self.language))
        notes += copy.might_do(need.blocked, self.language)
        if need.ways and self.register.is_held_twice(self.section.course, self.section.side):
            notes.append(t("need_two_sections", course=course))
        notes += copy.by_hand(person, self.language)
        if not person.week and not person.misplaced:
            notes.append(t("need_no_registration"))
        return notes

    def _answer(self, need: moves.Need) -> tuple[SafeString, list[SafeString]]:
        t = self._text
        # Their programme is said beside their name, unless it is what the answer is about.
        name = copy.linked_person(
            need.person, record_url(need.person), programme=self.outcome != moves.NOT_OPEN
        )
        course = copy.bdi(self.code)
        here = copy.bdi(self.section.label)
        ways = need.ways
        alone = [way.changes[0].new for way in ways if len(way.changes) == 1]
        moved = [way.changes[0].new for way in ways if len(way.changes) > 1]

        def either(sections: Iterable[Section], last: str = "or") -> SafeString:
            return copy.labels(sections, self.language, last=last)

        def offered(
            key_alone: str, key_with: str, first: list[Section], second: list[Section]
        ) -> list[SafeString]:
            """Where the place is: alone when that is possible, and with a change beside it."""
            key, sections = (key_alone, first) if first else (key_with, second)
            lines = [t(key, name=name, course=course, sections=either(sections))]
            if first and second:
                lines.append(t("need_also_with", sections=either(second)))
            return lines

        if self.outcome == moves.SEATED:
            held = either(need.seated, "and")
            return t("need_seated", name=name, course=course, sections=held), []
        if self.outcome == moves.NOT_OPEN:
            gaps = copy.record_gaps(need.person, self.language)
            programme = t("need_programme", programme=copy.bdi(need.person.programme))
            return t("need_not_open", name=name, course=course), gaps or [programme]
        if self.outcome == moves.NO_TIMES:
            return t("need_no_times", name=name, course=course), []
        if self.outcome == moves.NOTHING:
            return t("need_nothing", name=name, course=course), [t("need_nothing_note")]
        if self.outcome == moves.FREE:
            free = [
                [section for section in sections if not self.search.is_full(section)]
                for sections in (alone, moved)
            ]
            return t("need_free"), offered("need_free_alone", "need_free_with", *free)
        if self.outcome == moves.UNKNOWN:
            lead, *more = offered("need_fits_alone", "need_fits_with", alone, moved)
            return lead, [*more, t("need_no_limit")]
        # Only full sections would do, and some may hold more than the limit.
        even_if = [t("need_even_if")] if not alone else []
        every = [*alone, *moved]
        leaving = {self.search.must_leave(section) for section in every}
        students = copy.have_to_leave(min(leaving), self.language, at_least=len(leaving) > 1)
        compared = t("of_compared") if need.unsure else ""
        # Of this section nothing is claimed when nobody can say whether it would do.
        if self.outcome == moves.HERE or self.section in need.unsure:
            if len(every) == 1:
                note = t("need_here_full", students=students)
                lead = t("need_here", name=name, section=either(every), compared=compared)
                return lead, [note, *even_if]
            lead = t("need_all_full", name=name, sections=either(every, "and"), compared=compared)
            return lead, [t("need_all_full_note", students=students), *even_if]
        key = "need_elsewhere_full" if len(every) == 1 else "need_elsewhere_all_full"
        clashes = any(self.section == blocked.section for blocked in need.blocked)
        lead = t("need_not_here" if clashes else "need_closed_here", name=name, section=here)
        sections = either(every, "and")
        return lead, [t(key, sections=sections, students=students, compared=compared), *even_if]

    def _need_links(self, need: moves.Need) -> list[dict[str, str]]:
        t = self._text
        person = str(need.person.id)
        if self.outcome == moves.SEATED:
            here = self.section
            held = here if here in need.seated else need.seated[0]
            asked = Asked(limit=self.asked.limit, student=person)
            open_to_them = self.register.open_sections(held.course, need.person)
            if here == held or not here.readable or here not in open_to_them:
                return [{"url": asked.address(held, "mvWho"), "label": t("need_seated_here_link")}]
            label = t("need_seated_link", section=copy.bdi(here.label))
            return [{"url": asked.address(held, "mvWho", to=str(here.id)), "label": label}]
        if not need.ways:
            return []
        if not self.shows_ways:
            return [{"url": self._to_ways(), "label": t("see_ways")}]
        return []

    def _to_ways(self, way: int = 1) -> str:
        return self.asked.address(
            self.section,
            "mvWays",
            show="ways",
            way=str(way),
            student="",
            group="",
            to="",
        )

    # -- the ways to give the place

    def _ways_view(self) -> dict[str, Any]:
        """Each section that would do, and the week that comes of it."""
        need, t = self.need, self._text
        assert need is not None and need.ways
        at = min(self.asked.way_number, len(need.ways))
        everything = self.asked.everybody or len(need.ways) <= WAYS_SHOWN + 1 or at > WAYS_SHOWN
        shown = need.ways if everything else need.ways[:WAYS_SHOWN]
        way = need.ways[at - 1]
        person = need.person
        name, course = copy.person(person), copy.bdi(self.code)
        # The number and its word stay on one line.
        hours = copy.credits_text(self.record.hours, self.language).replace(
            " ", "\N{NO-BREAK SPACE}"
        )
        after = _week_after(person, way)
        # A course keeps its colour whichever way is looked at.
        hues = {
            code: HUES[position % len(HUES)]
            for position, code in enumerate((self.section.course, *person.week))
        }
        changed = {change.course for change in way.changes}
        same = [section for section in after if section.course not in changed]
        week = self._week(after, "mvWeek", hues=hues, way=way, opens=_opens(way.after, shown))
        return {
            "for": t("ways_for", name=name, course=course, hours=hours),
            "tabs": [
                {
                    "url": self._to_ways(number),
                    "current": number == at,
                    "title": t(
                        "way_in", course=course, section=copy.bdi(option.changes[0].new.label)
                    ),
                    "full": self.search.is_full(option.changes[0].new),
                    "more": self._second_change(option),
                    "waiting": t(
                        "way_waiting", time=copy.duration(option.after.waiting, self.language)
                    )
                    if option.after.waiting
                    else t("way_no_waiting"),
                }
                for number, option in enumerate(shown, 1)
            ],
            "more_url": ""
            if everything
            else self.asked.address(self.section, "mvWays", show="ways", everybody=True),
            "more": t("show_all_ways", all=len(need.ways)),
            "week_of": t("week_of", name=name),
            "week": week,
            "days": _by_day([("", week)], self.language),
            # What each mark in the drawn week means: its key.
            "marks": json.dumps(
                {"new": t("key_new"), "chg": t("key_chg"), "own": t("key_own")}, ensure_ascii=False
            ),
            "facts": [
                {
                    "label": t("fact_hours"),
                    "value": copy.credits_text(self.record.hours_after, self.language),
                },
                {
                    "label": t("cmp_days"),
                    "value": copy.days_text(len(way.after.days), self.language),
                },
                {
                    "label": t("fact_waiting"),
                    "value": copy.duration(way.after.waiting, self.language),
                },
                {"label": t("cmp_last"), "value": copy.clock_text(way.after.last)},
            ],
            "changes": [
                {
                    **self._change(change, hues[change.course]),
                    "kind": "chg" if change.old else "add",
                    "icon": "swap" if change.old else "plus",
                    "label": requests_copy.kind_label(
                        Kind.CHANGE if change.old else Kind.ADD, self.language
                    ),
                    "name": self.name_of(change.new),
                    "times": copy.times_html(change.new.times, self.language),
                }
                for change in way.changes
            ],
            "stays": t("stays", courses=_with_labels(same)) if same else "",
            "bar": self._bar(way, name),
        }

    def _second_change(self, way: Way[Section]) -> SafeString:
        if len(way.changes) == 1:
            return self._text("way_alone")
        return self._text("way_with", **self._from_to(way.changes[1]))

    @staticmethod
    def _from_to(change: Change[Section]) -> dict[str, SafeString]:
        """A course that changes its section, as the words of a sentence."""
        assert change.old is not None
        return {
            "course": copy.bdi(code_of(change.course)),
            "old": copy.bdi(change.old.label),
            "new": copy.bdi(change.new.label),
        }

    def _bar(self, way: Way[Section], name: SafeString) -> dict[str, Any]:
        """What has to happen before the student has this week."""
        t = self._text
        target = way.changes[0].new
        label = copy.bdi(target.label)
        if self.search.is_full(target):
            key, icon = "bar_full", "warning"
        elif self.asked.largest is None:
            key, icon = "bar_unknown", "info"
        else:
            key, icon = "bar_free", "check"
        leave = target if key != "bar_free" else self.section
        nobody = {"student": "", "group": "", "way": "", "to": "", "everybody": False}
        students = copy.have_to_leave(self.search.must_leave(target), self.language)
        return {
            "icon": icon,
            "title": t(key, name=name, section=label, students=students),
            "note": t(f"{key}_note"),
            "url": self.asked.address(leave, "mvWho", show="leave", **nobody),
            "label": t("see_leave", section=copy.bdi(leave.label)),
            "main": key == "bar_full",
        }

    # -- who could leave

    def _leave_view(self) -> dict[str, Any]:
        """The students of the section in their four groups, and one of them beside the list."""
        t = self._text
        label = copy.bdi(self.section.label)
        others = len(self._ids & set(self._found)) - len(self.here)
        view: dict[str, Any] = {
            "title": t("leave_title", section=label),
            "checked": t(
                "leave_checked", students=copy.students_text(len(self.here), self.language)
            )
            if self.here and self.section.readable
            else "",
            "others": t(
                "leave_others" if self.staff.access is None else "leave_not_covered",
                students=copy.students_text(others, self.language),
            )
            if others and self.here
            else "",
            "targets": [
                {
                    "id": section.id,
                    "label": t("to_one", section=section.label),
                    "chosen": self.only is not None and section.id == self.only.id,
                }
                for section in self.targets
            ],
            "problem": "",
            "groups": [],
            "card": None,
        }
        if not self.section.readable:
            view["problem"] = t("no_times_here", section=label)
            return view
        if not self.here:
            key = "none_of_yours" if self.staff.access is None else "none_covered"
            view["problem"] = t(key, section=label)
            return view
        found = self.verdicts[self.group]
        at = found.index(self.chosen) if self.chosen in found else 0
        everything = self.asked.everybody or len(found) <= SHOWN + SPARE or at >= SHOWN
        shown = found if everything else found[:SHOWN]
        view |= {
            "group": self.group,
            "groups": [
                {
                    "key": group,
                    "label": t(f"group_{group}"),
                    "count": len(self.verdicts[group]),
                    "current": group == self.group,
                    "url": self._who(group=group),
                }
                for group in moves.GROUPS
            ],
            "order": t(f"order_{self.group}"),
            "rows": [self._row(verdict) for verdict in shown],
            "shown": t(
                "shown_best" if self.group in (moves.GAIN, moves.SAME) else "shown_first",
                shown=len(shown),
                all=len(found),
            ),
            "more": "" if everything else t("show_all", all=len(found)),
            "more_url": "" if everything else self._who(group=self.group, everybody=True),
            "card": self._card(self.chosen) if self.chosen else None,
        }
        return view

    def _who(self, **changes: Any) -> str:
        """This page with somebody else, or another group, chosen."""
        settled = {"group": "", "student": "", "way": "", "everybody": False, **changes}
        show = "leave" if self.need is not None and self.need.ways else ""
        return self.asked.address(self.section, "mvWho", show=show, **settled)

    def _row(self, verdict: moves.Verdict) -> dict[str, Any]:
        person, way = verdict.person, verdict.best
        return {
            "id": person.id,
            "name": person.name,
            "programme": person.programme,
            "standing": copy.standing(person.status, self.language),
            "by_hand": person.by_hand,
            "current": self.chosen is not None and person.id == self.chosen.person.id,
            "url": self._who(student=str(person.id), everybody=self.asked.everybody),
            "changes": self._changes(way),
            "better": copy.better(way, self.language) if way else [],
            "worse": copy.worse(way, self.language) if way else [],
            "why": self._why(verdict),
        }

    def _why(self, verdict: moves.Verdict) -> list[SafeString]:
        """Why a student cannot leave."""
        return copy.why_not(verdict, self.section.course, self.only, self.language)

    def _changes(self, way: Way[Section] | None) -> list[dict[str, Any]]:
        return [
            self._change(change, hue)
            for change, hue in zip(way.changes if way else (), HUES, strict=False)
        ]

    def _change(self, change: Change[Section], hue: int) -> dict[str, Any]:
        old = change.old.label if change.old else ""
        return {
            "code": code_of(change.course),
            "old": old,
            "new": change.new.label,
            "hue": hue,
            "said": requests_copy.text(
                "from_to", self.language, old=copy.bdi(old), new=copy.bdi(change.new.label)
            )
            if old
            else "",
        }

    def _card(self, verdict: moves.Verdict) -> dict[str, Any]:
        """The chosen student: the week now, the week after, and what is in between."""
        person, t = verdict.person, self._text
        at = min(self.asked.way_number, len(verdict.ways)) if verdict.ways else 0
        way = verdict.ways[at - 1] if at else None
        why = self._why(verdict)
        card: dict[str, Any] = {
            "name": person.name,
            "id": person.id,
            "programme": person.programme,
            "standing": copy.standing(person.status, self.language),
            "url": record_url(person),
            "changes": self._changes(way),
            "notes": [line for line in copy.by_hand(person, self.language) if line not in why],
            "free_now": copy.free_days_text(verdict.now, self.language),
        }
        if way is None:
            in_the_way = {code for blocked in verdict.blocked for code in blocked.courses}
            hues = {**dict.fromkeys(in_the_way, HUES[1]), self.section.course: HUES[0]}
            now = self._week(person.sections, "mvNow", hues=hues)
            card |= {
                "now": now,
                "days": _by_day([("", now)], self.language),
                "code": self.code,
                "in_the_way": bool(in_the_way),
                "why": why,
                "note": t("nothing_fits") if verdict.why_not == moves.CLASHES else "",
            }
            return card
        hues = {change.course: hue for change, hue in zip(way.changes, HUES, strict=False)}
        opens = _opens(verdict.now, [way, *verdict.ways[: OTHER_WAYS + 1]])
        now = self._week(person.sections, "mvNow", hues=hues, opens=opens)
        after = self._week(_week_after(person, way), "mvAfter", hues=hues, way=way, opens=opens)
        card |= {
            "now": now,
            "after": after,
            "days": _by_day([(t("cmp_now"), now), (t("cmp_after"), after)], self.language),
            "free_after": copy.free_days_text(way.after, self.language),
            "compare": self._compare(way),
            "others": [
                {
                    "url": self._who(
                        student=str(person.id), way=str(number), everybody=self.asked.everybody
                    ),
                    "changes": self._changes(option),
                    "facts": [
                        requests_copy.campus_days_text(len(option.after.days), self.language),
                        t("way_waiting", time=copy.duration(option.after.waiting, self.language))
                        if option.after.waiting
                        else t("way_no_waiting"),
                    ],
                }
                for number, option in enumerate(verdict.ways, 1)
                if number != at
            ][:OTHER_WAYS],
            "steps": self._steps(way) if way.group in (moves.GAIN, moves.SAME) else [],
        }
        return card

    def _steps(self, way: Way[Section]) -> list[SafeString]:
        """What to do once the student agrees, in the order it has to happen."""
        t = self._text
        needed = self.need.ways if self.need is not None else ()
        ways_in = [way_in for way_in in needed if way_in.changes[0].new == self.section]
        # Whoever takes the place may need a seat in another course as well.
        beside = [change for way_in in ways_in for change in way_in.changes[1:]]
        seats = [
            t(
                "step_section",
                section=copy.bdi(f"{code_of(change.course)} {change.new.label}"),
                students=copy.students_text(change.new.students, self.language),
            )
            for change in (*way.changes, *beside)
        ]
        steps = [
            t("step_ask"),
            t("step_look", sections=copy.joined(seats, self.language)),
            t("step_change_two" if len(way.changes) > 1 else "step_change_one"),
        ]
        return [*steps, *(self._step_for_who_needs_it(way_in) for way_in in ways_in)]

    def _step_for_who_needs_it(self, way_in: Way[Section]) -> SafeString:
        """What the leaving was for: a place for somebody, with what has to change for them.
        A section over its limit has none yet."""
        assert self.need is not None
        t, section = self._text, copy.bdi(f"{self.code} {self.section.label}")
        name = copy.person(self.need.person)
        still = self.search.must_leave(self.section) - 1
        if still > 0:
            students = copy.students_text(still, self.language)
            return t("step_still", section=section, name=name, students=students)
        if len(way_in.changes) == 1:
            return t("step_then", name=name, section=section)
        return t("step_then_with", name=name, section=section, **self._from_to(way_in.changes[1]))

    def _compare(self, way: Way[Section]) -> list[dict[str, Any]]:
        """The two weeks in numbers. ``state`` says whether the second one is better, where the
        difference is one that somebody would notice."""
        now, after = way.now, way.after

        def line(
            key: str, before: object, then: object, gain: int, least: int = copy.HARDLY
        ) -> dict[str, Any]:
            state = "up" if gain >= least else "down" if gain <= -least else ""
            return {"label": self._text(key), "now": before, "after": then, "state": state}

        days, time = copy.days_text, copy.duration
        return [
            line(
                "cmp_days",
                days(len(now.days), self.language),
                days(len(after.days), self.language),
                way.fewer_days,
                least=1,
            ),
            line(
                "cmp_waiting",
                time(now.waiting, self.language),
                time(after.waiting, self.language),
                way.less_waiting,
            ),
            line(
                "cmp_first",
                copy.clock_text(now.first),
                copy.clock_text(after.first),
                way.later_start,
            ),
            line(
                "cmp_last", copy.clock_text(now.last), copy.clock_text(after.last), -way.later_end
            ),
        ]

    def _week(
        self,
        sections: Iterable[Section],
        key: str,
        *,
        hues: Mapping[str, int],
        way: Way[Section] | None = None,
        opens: int | None = None,
    ) -> dict[str, Any]:
        """One week to draw. What ``way`` changes is said of each class, and ``opens`` is the
        earliest start among the weeks it is compared with."""
        kinds = (
            {change.course: "chg" if change.old else "new" for change in way.changes} if way else {}
        )
        return {
            "key": key,
            "opens": opens,
            "classes": [
                {
                    **row,
                    "code": code_of(section.course),
                    "name": course_name(self.name_of(section)),
                    "section": section.label,
                    "kind": kinds.get(section.course, "own"),
                    "hue": hues.get(section.course, 0),
                }
                for section in sections
                for row in section.times
            ],
        }


def _by_day(weeks: Sequence[tuple[str, Mapping[str, Any]]], language: str) -> list[dict[str, Any]]:
    """One week day by day, or two beside each other: for a phone, and for a page without its
    script. ``weeks`` are what each is called and the week itself. A day is ``changed`` where they
    differ."""
    held = []
    for label, week in weeks:
        classes = sorted(week["classes"], key=lambda item: item["start"])
        held.append((label, {day["day"]: day for day in week_days(classes, language)}))
    days = []
    for key in dict.fromkeys(day for _label, of_week in held for day in of_week):
        found = [(label, of_week.get(key)) for label, of_week in held]
        named = next(day for _label, day in found if day is not None)
        parts: list[dict[str, Any]] = [
            {"label": label, "classes": day["classes"] if day else []} for label, day in found
        ]
        met = [[(c["code"], c["section"], c["start"]) for c in part["classes"]] for part in parts]
        days.append(
            {
                "day": key,
                "name": named["name"],
                "short": named["short"],
                "weeks": parts,
                "changed": any(one != met[0] for one in met),
            }
        )
    return days


def _opens(week: Facts, ways: Iterable[Way[Section]]) -> int | None:
    """When the first class on campus starts in ``week`` or in what any of ``ways`` makes of it:
    weeks that are compared are drawn from the same hour."""
    firsts = (facts.first for facts in (week, *(way.after for way in ways)))
    return min((first for first in firsts if first is not None), default=None)


def _week_after(person: Person, way: Way[Section]) -> list[Section]:
    """The student's sections once the changes of ``way`` are made."""
    changed = {change.course for change in way.changes}
    return [
        *(section for section in person.sections if section.course not in changed),
        *(change.new for change in way.changes),
    ]


def _with_labels(sections: Iterable[Section]) -> SafeString:
    """ "COE211 M2 · PHYS246 M1", each kept whole."""
    from core.services.timetable_request_page import listed_courses

    return listed_courses(
        [{"code": code_of(section.course), "section": section.label} for section in sections]
    )
