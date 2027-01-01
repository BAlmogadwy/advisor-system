"""A made-up college whose students have sent timetable requests.

Each request is written by hand, so a test says what it asks for and nothing else.
`test_timetable_request_demand` also reads one that the real planner sent, so the rows written
here are known to have the shape of real ones. Nobody and nothing in it exists.

`Page` reads a page as somebody would, piece by piece, and refuses one that is not well formed.
"""

from __future__ import annotations

import json
import random
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from datetime import timedelta
from html.parser import HTMLParser
from itertools import count
from types import SimpleNamespace
from typing import Any

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client
from django.utils import timezone
from django.utils.html import VOID_ELEMENTS

from core.models import (
    AcademicAdvisor,
    AuditLog,
    CourseNeed,
    ProgrammeRequirement,
    Student,
    StudentTermSection,
    TermSection,
    TermSectionMeeting,
    TermSectionProgram,
    TimetableRequest,
)
from core.services.academic_settings import save_defaults
from core.services.access.structure import ensure_structure
from core.services.credit_policy import EXPECTED_GRADUATE_STATUS
from core.services.rbac import ensure_role_groups
from core.services.timetable_request_checks import times_of
from tests.access_kit import college as whole
from tests.access_kit import department as of
from tests.access_kit import keep_superuser, person, role
from tests.timetable_request_support import client_of

#: The term being planned, and the one that is running.
PLANNED = ("1448", "2")
RUNNING = ("1448", "1")
#: The page of the sums, and the list of the requests.
SUMS = "/ops/timetable-demand/"
LIST = "/ops/timetable-requests/"
#: What people are not to read anywhere on a page of sums: a student's name, and the number, which
#: starts here for the students counted by hand. Not in capitals, which a page writes otherwise.
SECRET_NAME = "Nobody Should Read This"
NO = 4490000
ALGORITHMS = {"course_name": "ALGORITHMS", "course_name_ar": "الخوارزميات"}

_SLOTS = [
    (day, f"{hour:02d}:00", f"{hour:02d}:50")
    for hour in range(8, 20)
    for day in ("SUN", "MON", "TUE", "WED", "THU")
]


def college() -> None:
    """The departments as recorded, term 2 of 1448 being planned, and nothing kept from before."""
    ensure_structure()
    ensure_role_groups()
    save_defaults(int(PLANNED[0]), int(PLANNED[1]), int(RUNNING[0]), int(RUNNING[1]))
    cache.clear()


def student(
    sid: int,
    programme: str = "CS",
    side: str = "M",
    *,
    advisor: str = "",
    final: bool = False,
    name: str = "",
) -> Student:
    return Student.objects.create(
        student_id=sid,
        name=name or f"{SECRET_NAME} {sid}",
        program=programme,
        section=side,
        status=EXPECTED_GRADUATE_STATUS if final else "ACTIVE",
        advisor_id=advisor,
    )


def section(
    code: str,
    label: str,
    limit: int | None = 30,
    taken: int | None = 20,
    *,
    closed: bool = False,
    term: tuple[str, str] = PLANNED,
    at: tuple[str, str, str] | None | bool = True,
    programmes: tuple[str, ...] = (),
) -> TermSection:
    """One of the registrar's sections. Each meets at a time of its own, unless ``at`` says
    when; ``at=None`` leaves it without one."""
    letters = code.rstrip("0123456789")
    row = TermSection.objects.create(
        academic_year=term[0],
        term=term[1],
        course_code=letters,
        course_number=code[len(letters) :],
        course_key=code,
        course_name=code,
        section=label,
        available_capacity=limit,
        registered_count=taken,
        closed=closed,
    )
    if at is True:
        at = _SLOTS[TermSectionMeeting.objects.count() % len(_SLOTS)]
    if at:
        TermSectionMeeting.objects.create(
            term_section=row,
            day=at[0],
            start_time=at[1],
            end_time=at[2],
            building="B1",
            room="ROOM-77",
            instructor="TEACHER NAME",
        )
    for programme in programmes:
        TermSectionProgram.objects.create(term_section=row, program=programme)
    return row


def in_plan(code: str, name: str, programme: str = "CS", hours: int = 3) -> None:
    ProgrammeRequirement.objects.create(
        program=programme,
        course_code=code,
        course_name=name,
        type="Mandatory",
        programme_term=3,
        credit_hours=hours,
    )


def uploaded(side: str, stamp: str, term: tuple[str, str] = PLANNED) -> None:
    """What the upload of the college's page of one side leaves in the log."""
    AuditLog.objects.create(
        ts_utc=stamp,
        action="sections_import.college_page",
        status="success",
        details_json=json.dumps({"page": {"side": side, "year": term[0], "term": term[1]}}),
    )


def registered(sid: int, *rows: TermSection) -> None:
    """The registrar has the student in these sections."""
    now = timezone.now().isoformat()
    for row in rows:
        StudentTermSection.objects.create(
            student_id=sid,
            academic_year=row.academic_year,
            term=row.term,
            term_section=row,
            source="scraper_timetable",
            created_at=now,
            updated_at=now,
        )


def add(code: str, to: str, **more: Any) -> dict[str, Any]:
    return {"kind": "ADD", "course_code": code, "to_section": to, **more}


def move(code: str, held: str, to: str, **more: Any) -> dict[str, Any]:
    return {"kind": "CHANGE", "course_code": code, "from_section": held, "to_section": to, **more}


def drop(code: str, held: str, **more: Any) -> dict[str, Any]:
    return {"kind": "DROP", "course_code": code, "from_section": held, **more}


def need(sid: int, *codes: str, days: float = 0, name: str = "") -> None:
    """The student said ``days`` ago that they need these courses and find no seat in them."""
    for code in codes:
        CourseNeed.objects.create(
            student_id=sid,
            academic_year=PLANNED[0],
            term=PLANNED[1],
            course_code=code,
            course_name=name or f"{code} IN THE PLAN",
            said_at=timezone.now() - timedelta(days=days),
        )


_numbers = count(1)


def send(
    sid: int,
    *changes: dict[str, Any],
    days: float = 0,
    status: str = "SUBMITTED",
    term: tuple[str, str] = PLANNED,
    **more: Any,
) -> TimetableRequest:
    """What a student asked for ``days`` ago. A change says its ``answer`` ("DONE", or
    "NOT_POSSIBLE:FULL") and, once the student was told, ``told``."""
    if status == "CLOSED":
        more.setdefault("close_reason", "CONFIRMED")
    case = TimetableRequest.objects.create(
        student_id=sid,
        academic_year=term[0],
        term=term[1],
        status=status,
        held_kind="REGISTERED",
        held={
            "courses": [
                {
                    "code": change["course_code"],
                    "section": change["from_section"],
                    "registered": True,
                    "credits": 3,
                }
                for change in changes
                if change.get("from_section")
            ]
        },
        reference=f"TTR-2026-{next(_numbers):05d}",
        **more,
    )
    for position, given in enumerate(changes):
        change = dict(given)
        answer, _, reason = str(change.pop("answer", "")).partition(":")
        told, _, told_reason = str(change.pop("told", "")).partition(":")
        rows = _sections_of(change, term)
        change.setdefault("course_name", f"{change['course_code']} IN THE PLAN")
        case.changes.create(
            position=position,
            credits=3,
            answer=answer,
            answer_reason=reason,
            told_answer=told,
            told_reason=told_reason,
            to_section_ids=[row.pk for row in rows],
            to_meetings=times_of(rows),
            **change,
        )
    if days:
        TimetableRequest.objects.filter(pk=case.pk).update(
            created_at=timezone.now() - timedelta(days=days)
        )
        case.refresh_from_db()
    return case


def _sections_of(change: dict[str, Any], term: tuple[str, str]) -> list[TermSection]:
    labels = str(change.get("to_section") or "").split(" + ")
    return list(
        TermSection.objects.filter(
            academic_year=term[0],
            term=term[1],
            course_key=change["course_code"],
            section__in=labels,
        ).prefetch_related("meetings")
    )


def random_college(
    seed: int, students: int, advisors: Sequence[str] = ("",), first: int = 1
) -> None:
    """Requests of every kind, status and age from every department, and one of no department, and
    beside them courses that students need. ``first``: the number of the first student."""
    dice, others = random.Random(seed), random.Random(seed + 1)
    programmes = ("CS", "CS2", "IS", "AI", "DS2", "COE", "CYP", "XYZ")
    codes = ("CS323", "CS211", "IS301", "AI331", "COE332", "CYB386", "STAT301", "GS111")
    for code in codes:
        for label in ("M1", "M2", "L1", "L2"):
            limit = dice.choice((None, 0, 20, 25))
            taken = dice.choice((None, 18, 20, 26))
            closed = dice.random() < 0.1
            section(code, label, limit, taken, closed=closed, programmes=programmes[:-1])
    statuses = ("SUBMITTED",) * 4 + ("IN_REVIEW", "NEEDS_INFORMATION", "FORWARDED", "FINISHED")
    for number in range(first, first + students):
        student(
            number,
            dice.choice(programmes),
            dice.choice("MF"),
            advisor=dice.choice(advisors),
            final=dice.random() < 0.2,
        )
        changes = []
        for code in dice.sample(codes, dice.randint(1, 4)):
            answer = dice.choice(("", "", "", "DONE", "NOT_POSSIBLE:FULL"))
            changes.append(
                dice.choice(
                    (
                        add(code, dice.choice(("M1", "M2", "M1 + L1", "M2 + L2")), answer=answer),
                        move(code, "M1 + L1", dice.choice(("M2 + L1", "M1 + L2")), answer=answer),
                        drop(code, "M2", answer=answer),
                    )
                )
            )
        send(number, *changes, days=dice.randint(0, 9), status=dice.choice(statuses))
        asked = {change["course_code"] for change in changes}
        for code in others.sample([one for one in codes if one not in asked], others.randint(0, 2)):
            need(number, code, days=others.randint(0, 9))


# ── a small college, counted by hand ─────────────────────────────


def advisors() -> SimpleNamespace:
    """One the college has by name, one with a name on the account alone, who never signed in,
    and one of other students."""
    for held, name in (("9001", "Omar Sami"), ("9003", "Faris Saad")):
        AcademicAdvisor.objects.create(
            advisor_id=held, full_name=name, email=f"{held}@example.invalid"
        )
    held = {"omar": "9001", "amina": "9002", "faris": "9003"}
    made = {name: person(name, role("advisor"), advisor_id=held[name]) for name in held}
    User.objects.filter(username="amina").update(first_name="Amina", last_name="Salem")
    User.objects.filter(username__in=("omar", "faris")).update(last_login=timezone.now())
    return SimpleNamespace(**made)


def ten_students() -> None:
    """Ten students of three departments. The numbers in the tests are counted by hand."""
    first = section("CS323", "M1", 25, 25, at=("SUN", "08:00", "08:50"), programmes=("CS", "AI"))
    section("CS323", "M2", 25, 23, at=("MON", "08:00", "08:50"), programmes=("CS", "CS2"))
    section("CS323", "F1", 25, 25, at=("SUN", "10:00", "10:50"), programmes=("CS", "IS"))
    unknown = section("CS211", "M1", None, None, at=("TUE", "08:00", "08:50"), programmes=("CS",))
    section("IS301", "F1", 30, 10, at=("WED", "08:00", "08:50"), programmes=("IS",))
    section("MATH101", "M1", 40, 12, at=("THU", "08:00", "08:50"), programmes=("CS",))

    student(NO + 1, advisor="9001", final=True)
    student(NO + 2, advisor="9001")
    student(NO + 3, "CS2", advisor="9002")
    student(NO + 4, side="F", advisor="9002")
    student(NO + 5, advisor="9999")
    student(NO + 6, advisor="9001")
    student(NO + 7, advisor="9001")
    student(NO + 8, "AI", advisor="9003", final=True)
    student(NO + 9, "IS", side="F", advisor="9003")
    student(NO + 10, advisor="9001")
    registered(NO + 3, first)
    registered(NO + 10, unknown)

    send(NO + 1, add("CS323", "M1", **ALGORITHMS), days=5)
    send(NO + 2, add("CS323", "M1", **ALGORITHMS), days=1)
    send(NO + 3, move("CS323", "M1", "M2", **ALGORITHMS), days=3)
    send(NO + 4, add("CS323", "F1", **ALGORITHMS))
    send(NO + 5, add("MATH101", "M1"), add("CS211", "M1"), days=2, status="NEEDS_INFORMATION")
    refused = {"answer": "NOT_POSSIBLE:FULL", "told": "NOT_POSSIBLE:FULL"}
    send(NO + 6, add("CS211", "M1", **refused), days=8, status="FINISHED")
    send(NO + 7, add("CS323", "M1"), days=9, status="WITHDRAWN")
    send(NO + 8, add("CS323", "M1", **ALGORITHMS), days=4)
    send(NO + 9, add("CS323", "F1", **ALGORITHMS), add("IS301", "F1"))
    send(NO + 10, drop("CS211", "M1"), days=1)


def somebody(name: str, *roles) -> Client:
    """Somebody with these roles; asked for by the same name again, the same person."""
    keep_superuser()
    return client_of(User.objects.filter(username=name).first() or person(name, *roles))


def head(side: str = "B") -> Client:
    return somebody(f"head.{side}", role("head", of("CS", side)))


def vice_dean(side: str = "B") -> Client:
    return somebody(f"vice.dean.{side}", role("vice_dean", whole(side)))


# ── reading a page ───────────────────────────────────────────────


def read_page(client: Client, address: str, language: str = "en", **query: str) -> Page:
    # What follows "#" stays in the browser.
    answer = client.get(address.partition("#")[0], query, headers={"accept-language": language})
    assert answer.status_code == 200, (answer.status_code, address, query)
    html = answer.content.decode()
    assert f'<html lang="{language}"' in html
    return Page(html)


#: Written in the middle of a sentence; every other piece of a page stands apart.
_IN_A_SENTENCE = {"a", "b", "bdi", "i", "strong"}


@dataclass
class Part:
    """A piece of a page."""

    tag: str
    attributes: dict[str, str]
    children: list[Part | str] = field(default_factory=list)

    def _down(self) -> Iterator[Part]:
        for child in self.children:
            if isinstance(child, Part):
                yield child
                yield from child._down()

    def all(self, tag: str = "", **attributes: str) -> list[Part]:
        """The pieces inside it, in order. ``data_key="x"`` is the attribute ``data-key``."""
        wanted = {name.replace("_", "-").strip("-"): value for name, value in attributes.items()}
        return [
            one
            for one in self._down()
            if tag in ("", one.tag)
            and all(one.attributes.get(name) == value for name, value in wanted.items())
        ]

    @property
    def words(self) -> str:
        """What it reads as, to somebody who hears the page too; pictures left out, and the words
        behind a sign until it is opened."""

        def text(part: Part) -> str:
            inner = "".join(
                one if isinstance(one, str) else "" if one.is_unseen else text(one)
                for one in part.children
            )
            return inner if part.tag in _IN_A_SENTENCE else f" {inner} "

        return " ".join(text(self).split())

    @property
    def is_unseen(self) -> bool:
        return self.tag in ("svg", "noscript") or "hidden" in self.attributes

    @property
    def links(self) -> dict[str, str]:
        """Where each link in it leads, by its words."""
        return {one.words: one.attributes["href"] for one in self.all("a")}


class _Reader(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.open = [Part("", {})]

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        self.handle_startendtag(tag, attrs)
        if tag not in VOID_ELEMENTS:
            self.open.append(self.open[-1].children[-1])

    def handle_startendtag(self, tag: str, attrs: Any) -> None:
        names = [name for name, _value in attrs]
        assert len(names) == len(set(names)), f"<{tag}> says something twice: {names}"
        self.open[-1].children.append(Part(tag, {name: value or "" for name, value in attrs}))

    def handle_endtag(self, tag: str) -> None:
        assert self.open[-1].tag == tag, f"</{tag}> closes <{self.open[-1].tag}>"
        self.open.pop()

    def handle_data(self, data: str) -> None:
        self.open[-1].children.append(data)


class Page:
    """The middle of a page of sums or requests, without the menu and the heading."""

    def __init__(self, html: str) -> None:
        self.whole = html
        self.html = html[html.rindex("<main") : html.rindex("</main>") + len("</main>")]
        reader = _Reader()
        reader.feed(self.html)
        assert len(reader.open) == 1, f"<{reader.open[-1].tag}> is never closed"
        self.root = reader.open[0]
        ids = [one.attributes["id"] for one in self.root.all() if "id" in one.attributes]
        assert len(ids) == len(set(ids)), f"an id stands twice: {sorted(ids)}"
        for table in self.root.all("table"):
            self._has_whole_rows(table)

    @staticmethod
    def _has_whole_rows(table: Part) -> None:
        """Every row fills the columns, and as a card on a phone names each as its head does."""
        heads = [one.words for one in table.all("thead")[0].all("th")]
        for body in table.all("tbody"):
            for row in body.all("tr"):
                column = 0
                for cell in row.children:
                    if isinstance(cell, Part):
                        label = cell.attributes.get("data-label", heads[column])
                        assert label == heads[column], (label, heads)
                        column += int(cell.attributes.get("colspan", 1))
                assert column == len(heads), (row.words, column, heads)

    def part(self, name: str) -> Part | None:
        """The piece with this id."""
        return next(iter(self.root.all(id=name)), None)

    def says(self, name: str) -> str:
        """What that piece reads as, '' where there is none."""
        found = self.part(name)
        return found.words if found else ""

    @property
    def figures(self) -> dict[str, tuple[str, str]]:
        """The numbers at the top, each with its note."""
        found = {}
        for one in self.root.all("div"):
            if "data-key" in one.attributes:
                value, *note = [each.words for each in one.all("dd")]
                found[one.attributes["data-key"]] = (value, " ".join(note))
        return found

    def table(self, name: str) -> list[Part]:
        """The rows of the table with this id or under the heading with it, without its head."""
        tables = self.root.all("table", id=name) or self.root.all("table", aria_labelledby=name)
        return [row for body in tables for part in body.all("tbody") for row in part.all("tr")]

    def cells(self, name: str) -> list[list[str]]:
        """What each row of it says. A bar beside its number is left out, as it is for somebody
        who hears the page."""
        return [
            [
                cell.words
                for cell in row.children
                if isinstance(cell, Part) and cell.attributes.get("aria-hidden") != "true"
            ]
            for row in self.table(name)
        ]

    def root_of(self, name: str) -> str:
        """The words of the one element of the page that has the class ``name``."""
        (one,) = [x for x in self.root.all() if name in x.attributes.get("class", "").split()]
        return one.words

    def section_of(self, heading: str) -> Part | None:
        """The part of the page under the heading with this id."""
        return next(iter(self.root.all("section", aria_labelledby=heading)), None)
