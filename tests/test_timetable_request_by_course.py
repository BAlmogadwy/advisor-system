"""The list of timetable requests turned round, course by course (`?view=course`), and what the
links of the page of sums narrow it to.

The switch and where it stands; the sections with who asks, who else wants them and what is
free, as they were counted by hand for each reader; what the checks found about each student;
what is told where a number is not known; the pages of a long list; what an advisor ticks to see
only some of it, with the number each opens; and the filters, which open the requests a number
counted and nobody else's.

The sums themselves are tested in `test_timetable_request_demand`, the page that adds them up in
`test_timetable_request_demand_pages`, and the list by student in
`test_timetable_request_staff_list`.
"""

from __future__ import annotations

import re
from collections import Counter
from datetime import timedelta

import pytest
from django.core.cache import cache
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from core.models import (
    AcademicAdvisor,
    CourseNeed,
    Prerequisite,
    Student,
    StudentTermSection,
    TermSection,
    TimetableRequest,
)
from core.services import timetable_request as requests
from core.services import timetable_request_checks as checks
from core.services import timetable_request_demand as demand
from core.services import timetable_request_demand_copy as copy
from core.services import timetable_request_demand_page as sums
from core.services import timetable_request_staff as service
from core.services import timetable_request_staff_copy as scopy
from core.services.rbac import ROLE_ADVISOR, ROLE_GENERAL_ADVISOR
from tests import timetable_request_support as tr
from tests.access_kit import department, person, role
from tests.request_demand_support import (
    ALGORITHMS,
    LIST,
    NO,
    RUNNING,
    SECRET_NAME,
    SUMS,
    Page,
    Part,
    add,
    advisors,
    college,
    drop,
    head,
    in_plan,
    move,
    random_college,
    read_page,
    registered,
    section,
    send,
    student,
    ten_students,
    uploaded,
    vice_dean,
)

pytestmark = pytest.mark.django_db

T = scopy.strings("en")
FULL, UNKNOWN = "Full", "–"


@pytest.fixture(autouse=True)
def _here(settings, monkeypatch):
    tr.switch_on(settings)
    settings.TIME_ZONE = "Asia/Riyadh"
    settings.ACCESS_ROLES_ENABLED = True
    tr.moving_clock(monkeypatch, at=tr.THURSDAY)
    college()


@pytest.fixture(name="advisors")
def _advisors():
    return advisors()


@pytest.fixture(name="sent")
def _sent(advisors):
    ten_students()


@pytest.fixture
def omar(advisors) -> Client:
    return tr.client_of(advisors.omar)


def listed(client: Client, language: str = "en", url: str = LIST, **query: str) -> Page:
    return read_page(client, url, language, **query)


def by_course(client: Client, language: str = "en", **query: str) -> Page:
    page = listed(client, language, **{"view": "course", **query})
    assert page.part("ttrList") is None
    return page


def people(cell: Part) -> list[tuple[int, str]]:
    """Who stands in a cell: the last of their number, and what is said about them. What the
    checks found is read by `found_about`."""
    found = []
    for one in cell.all("li"):
        told = [each for each in one.children if each not in one.all("span", class_="rq-why")]
        words = Part("", {}, told).words
        name, number, rest = re.fullmatch(rf"({SECRET_NAME} \d+) (\d+) ?(.*)", words).groups()
        assert name.endswith(number)
        found.append((int(number) - NO, rest))
    return found


def found_about(page: Page) -> dict[str, dict[int, list[str]]]:
    """What the checks found, under the name of each student in each row, by what the row is
    called. A row about nobody with something in their way is left out."""
    found: dict[str, dict[int, list[str]]] = {}
    course = ""
    for row in page.table("ttrByCourse"):
        cells = [one for one in row.children if isinstance(one, Part)]
        if row.attributes.get("class") == "table-group-row":
            course = cells[0].words.split()[0]
            continue
        # Where courses share a heading, a row begins with its own.
        said = cells[0].words
        label = said.split()[0]
        key = label if re.match("[A-Z]+[0-9]{3}", label) else f"{course} {label}"
        for one in cells[1].all("li"):
            told = [each.words for each in one.all("span", class_="rq-why")]
            number = int(re.search(r"\b449\d{4}\b", one.words)[0]) - NO
            if told:
                found.setdefault(key, {})[number] = told
    return found


def groups(page: Page) -> dict[str, list[tuple]]:
    """Each group with its rows: the section, who asks, how many others want it, what is free."""
    found: dict[str, list[tuple]] = {}
    for row in page.table("ttrByCourse"):
        cells = [one for one in row.children if isinstance(one, Part)]
        if row.attributes.get("class") == "table-group-row":
            found[cells[0].words] = rows = []
        else:
            # Requests under no course have the students alone.
            place = cells.pop(0).words if len(cells) > 1 else ""
            rest = [one.words for one in cells[1:]]
            rows.append((place, people(cells[0]), *rest))
    return found


def names(page: Page) -> set[int]:
    return {number for rows in groups(page).values() for row in rows for number, _said in row[1]}


def rows_by_student(page: Page) -> dict[int, tuple[str, str]]:
    """The checks and the state of each request, by the last of the student's number."""
    found = {}
    for row in page.table("ttrList"):
        cells = [one for one in row.children if isinstance(one, Part)]
        number = re.search(r"\d+(?= ·)", cells[0].words)[0]
        found[int(number) - NO] = (cells[3].words, cells[5].words)
    return found


def why_empty(page: Page) -> str:
    """What an empty list says, without the way back to the whole of it."""
    found = page.part("ttrEmpty")
    return found.all("p")[0].words if found else ""


def ticks(page: Page) -> dict[str, tuple[str, str, bool]]:
    """What can be ticked over the list, by its key: its words, how many requests it says it opens,
    '' where it says none, and whether it is on."""
    found = {}
    for one in page.root.all("label"):
        if "data-tick" in one.attributes:
            (box,), name, *count = one.all("input"), *one.all("span")
            number = count[0].words if count else ""
            found[one.attributes["data-tick"]] = (name.words, number, "checked" in box.attributes)
    return found


def press(client: Client, page: Page, key: str = "", language: str = "en") -> Page:
    """The list after a tick was put on or taken off: what the form sends, as a browser sends it."""
    form = page.part("ttrFind")
    boxes = [one.all("input")[0] for one in page.root.all("label") if "data-tick" in one.attributes]
    assert all(one.attributes["form"] == form.attributes["id"] for one in boxes)
    sent = {one.attributes["name"]: one.attributes["value"] for one in form.all("input")}
    for box in boxes:
        (label,) = [one for one in page.root.all("label") if box in one.children]
        if ("checked" in box.attributes) != (label.attributes["data-tick"] == key):
            sent[box.attributes["name"]] = box.attributes["value"]
    return listed(client, language, **sent)


# ── the switch ───────────────────────────────────────────────────


def test_the_list_opens_by_student_and_turns_round(sent, omar):
    page = listed(omar)
    assert page.part("ttrList") is not None and page.part("ttrByCourse") is None
    student_link, course_link = page.part("ttrView-student"), page.part("ttrView-course")
    assert (student_link.words, course_link.words) == ("By student", "By course")
    assert student_link.attributes.get("aria-current") == "true"
    assert "aria-current" not in course_link.attributes

    turned = listed(omar, url=LIST + course_link.attributes["href"])
    assert turned.part("ttrList") is None and turned.part("ttrByCourse") is not None
    assert turned.part("ttrView-course").attributes.get("aria-current") == "true"
    assert "aria-current" not in turned.part("ttrView-student").attributes
    # And back again.
    back = listed(omar, url=LIST + turned.part("ttrView-student").attributes["href"])
    assert back.html == page.html
    # Another tab keeps the way of looking at it; a search does too.
    assert "view=course" in turned.part("ttrTab-others").attributes["href"]
    kept = {
        one.attributes["name"]: one.attributes["value"]
        for one in turned.root.all("input", type="hidden")
    }
    assert kept == {"tab": "action", "view": "course"}


def test_each_reader_has_the_tabs_that_concern_them_and_starts_on_the_first(sent, omar):
    def tabs(client: Client) -> list[tuple[str, bool]]:
        found = listed(client).root.all("a")
        return [
            (one.words, one.attributes.get("aria-current") == "page")
            for one in found
            if one.attributes.get("id", "").startswith("ttrTab-")
        ]

    assert tabs(omar) == [
        ("Waiting on you 3", True),
        ("Waiting for others 0", False),
        ("Finished 2", False),
        ("All 5", False),
    ]
    # Student 5 waits on the head: nobody's account advises them.
    assert tabs(head()) == [
        ("Waiting on you 0", True),
        ("Waiting for others 6", False),
        ("Not finished 6", False),
        ("Finished 2", False),
        ("All 8", False),
    ]
    # Nothing waits on somebody who answers nobody.
    assert tabs(vice_dean()) == [("Not finished 8", True), ("Finished 2", False), ("All 10", False)]


@pytest.mark.parametrize("tab", ["finished", "all"])
def test_what_is_over_is_shown_by_student_alone(sent, omar, tab):
    page = listed(omar, tab=tab, view="course")
    assert page.part("ttrList") is not None and page.part("ttrByCourse") is None
    assert page.part("ttrView-course") is None
    # The way of looking at it is not forgotten for the tabs that have it.
    assert "view=course" in page.part("ttrTab-action").attributes["href"]


@pytest.mark.parametrize("view", ["", "COURSE", "student", "courses", "\x00", "x" * 500])
def test_another_word_for_the_view_is_the_usual_list(sent, omar, view):
    assert listed(omar, view=view).part("ttrList") is not None


# ── course by course ─────────────────────────────────────────────


@pytest.mark.parametrize("roles", [True, False], ids=["roles", "older-roles"])
def test_the_list_of_an_advisor_as_somebody_counted_it(settings, sent, omar, roles):
    settings.ACCESS_ROLES_ENABLED = roles
    if not roles:
        omar = tr.client_of(tr.staff_user("omar.before", ROLE_ADVISOR, advisor_id="9001"))
    page = by_course(omar)
    assert groups(page) == {
        "CS323 Algorithms 2": [
            (
                "M1 Sun 08:00–08:50",
                # In their final term first, then whoever has waited longest.
                [(1, "Add Final term 5 days ago"), (2, "Add Yesterday")],
                # Student 8, of another department.
                "1",
                FULL,
            )
        ],
        # Whoever drops a course needs no seat: neither who wants one nor how many are free counts.
        "CS211 CS211 in the Plan 1": [
            ("Drop the course", [(10, "Drop Yesterday")], UNKNOWN, UNKNOWN)
        ],
    }
    assert page.says("ttrTogether") == (
        "CS323 is in the requests of 2 students of yours. Open it in the portal once, then answer"
        " each request on its page."
    )
    head_row = page.root.all("table")[0].all("thead")[0].all("th")
    assert [one.words for one in head_row] == [
        "Section they want",
        "Your students",
        "Other advisors' students",
        "Free seats",
    ]
    assert "A request stands under each course it names." in listed(omar, view="course").whole
    # Each name opens the request.
    references = dict(TimetableRequest.objects.values_list("student_id", "reference"))
    assert {one.words: one.attributes["href"] for one in page.part("ttrByCourse").all("a")} == {
        f"{SECRET_NAME} {NO + n}": f"{LIST}{references[NO + n]}/" for n in (1, 2, 10)
    }


def test_the_list_of_another_advisor_holds_none_of_them(sent, advisors):
    page = by_course(tr.client_of(advisors.amina))
    assert groups(page) == {
        "CS323 Algorithms 2": [
            # Student 9 wants it too. As many ask for each section, so F1 comes first.
            ("F1 Sun 10:00–10:50", [(4, "Add Today")], "1", FULL),
            ("M2 Mon 08:00–08:50", [(3, "from M1 3 days ago")], "0", "2"),
        ]
    }
    for number in (1, 2, 5, 8, 9, 10):
        assert str(NO + number) not in page.html


def test_the_list_of_a_head_is_that_of_the_department(sent):
    page = by_course(head(), tab="open")
    assert groups(page) == {
        "CS323 Algorithms 4": [
            (
                "M1 Sun 08:00–08:50",
                [(1, "Add Final term 5 days ago"), (2, "Add Yesterday")],
                "1",
                FULL,
            ),
            ("F1 Sun 10:00–10:50", [(4, "Add Today")], "1", FULL),
            ("M2 Mon 08:00–08:50", [(3, "from M1 3 days ago")], "0", "2"),
        ],
        "CS211 CS211 in the Plan 2": [
            # Student 5 has been asked something: nobody waits for the head to register this one.
            ("M1 Tue 08:00–08:50", [(5, "Add Waiting for the student 2 days ago")], "0", UNKNOWN),
            ("Drop the course", [(10, "Drop Yesterday")], UNKNOWN, UNKNOWN),
        ],
        "MATH101 MATH101 in the Plan 1": [
            ("M1 Thu 08:00–08:50", [(5, "Add Waiting for the student 2 days ago")], "0", "28")
        ],
    }
    # They are not the head's own students.
    assert page.says("ttrTogether") == (
        "CS323 is in the requests of 4 students. Open it in the portal once, then answer each"
        " request on its page."
    )
    assert "Your students" not in page.root.words
    assert "Students of other programmes" in page.root.words


def test_somebody_who_only_reads_is_not_told_to_answer(sent):
    client = vice_dean()
    page = by_course(client, tab="open")
    assert names(page) == {1, 2, 3, 4, 5, 8, 9, 10}
    assert page.part("ttrTogether") is None
    # Everybody who wants a section is on this list, so nobody else does.
    assert "Students of other programmes" not in page.root.words
    assert {len(row) for rows in groups(page).values() for row in rows} == {3}
    assert client.get(page.part("ttrByCourse").all("a")[0].attributes["href"]).status_code == 200


def test_whoever_needs_the_lab_alone_stands_apart_from_whoever_needs_both(advisors, omar):
    kept = section("CS323", "M1", 25, 20, at=("SUN", "08:00", "08:50"), programmes=("CS",))
    section("CS323", "M21", 25, 22, at=("MON", "10:00", "11:50"), programmes=("CS",))
    left = section("CS323", "M22", 25, 25, at=("TUE", "10:00", "11:50"), programmes=("CS",))
    for number in range(1, 5):
        student(NO + number, advisor="9001" if number < 4 else "9002")
    registered(NO + 3, kept, left)
    send(NO + 1, add("CS323", "M1 + M21"))
    send(NO + 2, add("CS323", "M21 + M1"), days=1)
    # Keeps the lecture: a seat in the other lab is all it needs.
    send(NO + 3, move("CS323", "M1 + M22", "M1 + M21"), days=2)
    send(NO + 4, add("CS323", "M1 + M22"))
    page = by_course(omar)
    # One course, one heading: three students, whatever each needs of it.
    assert groups(page) == {
        "CS323 CS323 in the Plan 3": [
            (
                "M1 + M21 Sun 08:00–08:50 · Mon 10:00–11:50",
                [(2, "Add Yesterday"), (1, "Add Today")],
                # Student 4 wants the lecture too.
                "1",
                "3",
            ),
            ("M21 Mon 10:00–11:50", [(3, "from M22 2 days ago")], "0", "3"),
        ]
    }
    # The lecture fills up. Whoever is in it already still has a place in the lab.
    TermSection.objects.filter(section="M1").update(registered_count=25)
    page = by_course(omar)
    (rows,) = groups(page).values()
    assert [row[3] for row in rows] == [f"{FULL} M1", "3"] and not found_about(page)


def test_a_change_from_a_section_that_is_not_on_file_says_no_section(advisors, omar):
    section("CS323", "M1", 25, 20)
    student(NO + 1, advisor="9001")
    send(NO + 1, move("CS323", "", "M1"))
    (rows,) = groups(by_course(omar)).values()
    assert rows[0][1] == [(1, "Change section Today")]


def test_what_is_free_is_said_only_where_it_is_known(advisors, omar):
    section("CS301", "M1", None, 3)
    section("CS302", "M1", 25, None)
    section("CS303", "M1", 25, 26)
    section("CS304", "M1", 0, 0)
    section("CS305", "M1", 25, 3, closed=True)
    section("CS306", "M1", 25, 3)
    section("CS307", "M1", 25, 25)
    section("CS307", "M21", None, None)
    section("CS308", "M1", 25, 3)
    section("CS308", "M21", None, None)
    student(NO + 1, advisor="9001")
    whole = {"CS307": "M1 + M21", "CS308": "M1 + M21"}
    codes = [f"CS30{n}" for n in range(1, 10)]
    send(NO + 1, *(add(code, whole.get(code, "M1")) for code in codes))
    (heading,) = groups(by_course(omar))
    assert heading == "9 courses with one student each"
    (rows,) = groups(by_course(omar)).values()
    assert {row[0].split()[0]: row[2] for row in rows} == {
        "CS301": UNKNOWN,
        "CS302": UNKNOWN,
        # More are in it than its limit.
        "CS303": FULL,
        "CS304": FULL,
        "CS305": "No longer offered",
        "CS306": "22",
        # One of the two is enough to know that there is no place; not to know that there is.
        "CS307": f"{FULL} M1",
        "CS308": UNKNOWN,
        # It is not on file at all.
        "CS309": "No longer offered",
    }


def test_both_ways_of_looking_at_the_list_say_the_same_of_the_seats(sent, omar):
    page = listed(omar)
    assert rows_by_student(page) == {
        1: ("1 seat short", "New Final term"),
        2: ("1 seat short", "New"),
        10: ("All clear", "New"),
    }
    assert ticks(page)["ready"][1] == "1"
    # A seat was given back: the two ask again for one that is there.
    TermSection.objects.filter(course_key="CS323", section="M1").update(registered_count=24)
    page = listed(omar)
    assert {check for check, _state in rows_by_student(page).values()} == {"All clear"}
    assert ticks(page)["ready"][1] == "3"
    assert groups(by_course(omar))["CS323 Algorithms 2"][0][3] == "1"


def test_as_many_rows_are_clear_as_the_number_over_them_says(advisors, omar):
    """Over requests of every kind, page by page."""
    random_college(11, 90, advisors=("9001",))
    Student.objects.update(section="M")
    waiting = service.in_tab(service.staff_of(advisors.omar), "action").count()
    first = listed(omar)
    checked = [
        check
        for number in range(1, waiting // 20 + 2)
        for check, _state in rows_by_student(listed(omar, page=str(number))).values()
    ]
    assert len(checked) == waiting and first.says("ttrTab-action") == f"Waiting on you {waiting}"
    assert checked.count("All clear") == int(ticks(first)["ready"][1]) > 0
    assert sum("short" in one for one in checked) > 3


@pytest.mark.parametrize("view", ["", "course"])
def test_the_day_of_the_seats_is_told_over_a_list_that_speaks_of_them(advisors, omar, view):
    undated = "Seats: the numbers on file here. The day they were read is not recorded, so"
    section("CS323", "M1", 25, 25, programmes=("CS",))
    section("CS211", "M1", 25, 20, programmes=("CS",))
    section("CS211", "F1", 25, 25, programmes=("CS",))
    student(NO + 1, advisor="9001")
    student(NO + 2, advisor="9001")
    send(NO + 1, add("CS211", "M1"))

    def told() -> str:
        return listed(omar, view=view).says("ttrSeats")

    # By student, the seats are spoken of where a section is full; by course they have a column.
    assert told().startswith(undated) if view else told() == ""
    send(NO + 2, add("CS323", "M1"))
    assert told().startswith(undated)
    uploaded("F", "2026-12-20T09:00:00+00:00")
    # That is the other side's page.
    assert told().startswith(undated)
    uploaded("M", "2026-12-21T09:00:00+00:00")
    assert told() == "Seats: the college page uploaded on 21 December."
    page = listed(omar, view=view).html
    assert page.index('id="ttrSeats"') < page.index("<table")
    student(NO + 3, side="F", advisor="9001")
    send(NO + 3, add("CS211", "F1"))
    assert told() == (
        "Seats: the college pages uploaded on 21 December (men) and 20 December (women)."
    )
    # Where no record says on which side somebody is, both are told.
    TimetableRequest.objects.exclude(student_id=NO + 2).delete()
    Student.objects.filter(student_id=NO + 2).update(section="")
    assert "21 December (men) and 20 December (women)" in told()
    # Only a course to drop: nobody needs a seat.
    TimetableRequest.objects.all().delete()
    send(NO + 1, drop("CS211", "M1"))
    assert told() == ""


def test_the_day_of_the_seats_is_that_of_the_term_of_the_section(advisors, omar):
    section("CS323", "M1", 25, 25, term=RUNNING, programmes=("CS",))
    student(NO + 1, advisor="9001")
    send(NO + 1, add("CS323", "M1"), term=RUNNING)
    uploaded("M", "2026-12-21T09:00:00+00:00")
    assert "21 December" not in listed(omar).says("ttrSeats")
    uploaded("M", "2026-08-30T09:00:00+00:00", term=RUNNING)
    assert listed(omar).says("ttrSeats") == "Seats: the college page uploaded on 30 August."


def test_the_course_that_most_ask_for_comes_first(advisors, omar):
    for code in ("CS301", "CS302", "CS303", "CS304"):
        for label in ("M1", "M2", "M10"):
            section(code, label)
    for number in range(1, 5):
        student(NO + number, advisor="9001", final=number == 4)
    send(NO + 1, add("CS301", "M10"), add("CS303", "M2"), days=1)
    send(NO + 2, add("CS301", "M2"), add("CS303", "M2"), add("CS304", "M1"), days=2)
    send(NO + 3, add("CS303", "M1"), add("CS302", "M1"), days=9)
    send(NO + 4, add("CS302", "M1"), days=0)
    page = by_course(omar)
    shown = groups(page)
    # Three, then two with somebody in their final term among them, then two.
    assert list(shown) == [
        "CS303 CS303 in the Plan 3",
        "CS302 CS302 in the Plan 2",
        "CS301 CS301 in the Plan 2",
        "CS304 CS304 in the Plan 1",
    ]
    of_first = [
        (row[0].split()[0], [n for n, _said in row[1]])
        for row in shown["CS303 CS303 in the Plan 3"]
    ]
    assert of_first == [("M2", [2, 1]), ("M1", [3])]
    assert [n for n, _said in shown["CS302 CS302 in the Plan 2"][0][1]] == [4, 3]
    # M2 before M10, as people count.
    assert [row[0].split()[0] for row in shown["CS301 CS301 in the Plan 2"]] == ["M2", "M10"]
    assert "CS303 is in the requests of 3 students" in page.says("ttrTogether")


def test_a_request_whose_changes_are_all_marked_is_not_forgotten(advisors, omar):
    section("CS301", "M1")
    for number in (1, 2, 3):
        student(NO + number, advisor="9001")
    send(NO + 1, add("CS301", "M1", answer="DONE"), days=4, status="IN_REVIEW")
    send(NO + 2, add("CS301", "M1", answer="NOT_POSSIBLE:FULL"), status="IN_REVIEW")
    page = by_course(omar)
    marked = page.part("ttrMarked")
    assert marked.all("tr")[0].words == "Marked done, not finished yet 1"
    assert people(marked) == [(1, "4 days ago")]
    # What was marked not possible is still asked for, and says so.
    assert groups(page)["CS301 CS301 in the Plan 1"][0][1] == [(2, "Add Not possible Today")]
    # The last page holds them, whatever else there is; and they are a list of their own too.
    TimetableRequest.objects.filter(student_id=NO + 2).delete()
    page = by_course(omar)
    assert people(page.part("ttrMarked")) == [(1, "4 days ago")]
    assert page.part("ttrEmpty") is None and page.part("ttrTogether") is None


def test_a_request_the_student_sent_back_stands_first(advisors, omar):
    """As in the list by student. All of it is in the portal already: what is wrong is told by
    the student's words, and it stands under no course."""
    section("CS301", "M1")
    for number in (1, 2, 3, 4):
        student(NO + number, advisor="9001", final=number == 2)
    back = {"status": "IN_REVIEW", "reopened_at": timezone.now()}
    send(NO + 1, add("CS301", "M1", answer="DONE"), days=4, **back)
    send(NO + 2, add("CS301", "M1"))
    # What was not possible is still asked for, so this one stands under its course and says both.
    send(NO + 3, add("CS301", "M1", answer="NOT_POSSIBLE:FULL"), days=1, **back)
    send(NO + 4, add("CS301", "M1", answer="DONE"), days=9, status="IN_REVIEW")
    page = by_course(omar)
    apart = page.part("ttrSentBack")
    assert apart.all("tr")[0].words == "Sent back by the student 1"
    assert people(apart) == [(1, "4 days ago")]
    assert groups(page)["CS301 CS301 in the Plan 2"][0][1] == [
        (2, "Add Final term Today"),
        (3, "Add Not possible Sent back Yesterday"),
    ]
    assert people(page.part("ttrMarked")) == [(4, "9 days ago")]
    headings = [row.words for row in page.table("ttrByCourse") if "class" in row.attributes]
    assert headings == [
        "Sent back by the student 1",
        "CS301 CS301 in the Plan 2",
        "Marked done, not finished yet 1",
    ]
    # Alone, too.
    TimetableRequest.objects.exclude(student_id=NO + 1).delete()
    page = by_course(omar)
    assert names(page) == {1} and page.part("ttrEmpty") is None and "CS301" not in page.html


def test_a_student_who_wrote_since_is_told_in_both_ways_of_looking(sent, omar):
    """Somebody who works from the courses would otherwise register what is no longer wanted."""
    now = timezone.now()
    hour = timedelta(hours=1)
    for number, acted, wrote in ((1, now - hour, now), (2, now, now - hour), (10, None, now)):
        TimetableRequest.objects.filter(student_id=NO + number).update(
            last_staff_action_at=acted, last_student_activity_at=wrote
        )
    told = re.compile(r'data-tag="wrote">The student wrote<')
    assert len(told.findall(listed(omar).html)) == 1
    page = by_course(omar)
    assert len(told.findall(page.html)) == 1
    assert groups(page)["CS323 Algorithms 2"][0][1] == [
        (1, "Add The student wrote Final term 5 days ago"),
        (2, "Add Yesterday"),
    ]


@pytest.mark.parametrize("alone", [3, 4])
def test_many_courses_with_one_student_each_share_a_heading(advisors, omar, alone):
    """A heading for each of a few; for many of them there would be more headings than rows."""
    codes = [f"CS30{n}" for n in range(1, alone + 1)]
    section("CS309", "M1")
    for number, code in enumerate(codes, start=1):
        section(code, "M1")
        student(NO + number, advisor="9001")
        send(NO + number, add(code, "M1"), add("CS309", "M1"))
    page = by_course(omar)
    headings = list(groups(page))
    assert headings[0] == f"CS309 CS309 in the Plan {alone}"
    if alone == 3:
        assert headings[1:] == [f"{code} {code} in the Plan 1" for code in codes]
    else:
        assert headings[1:] == ["4 courses with one student each"]
        rows = groups(page)["4 courses with one student each"]
        assert [row[0].split()[:5] for row in rows] == [
            [code, code, "in", "the", "Plan"] for code in codes
        ]


# ── what the checks found ────────────────────────────────────────


def test_what_stands_in_the_way_is_told_under_the_name_where_it_belongs(advisors, omar):
    in_plan("CS301", "SOFTWARE")
    Prerequisite.objects.create(program="CS", course_code="CS301", prerequisite_course_code="CS211")
    section("CS301", "M1", at=("MON", "12:00", "12:50"), programmes=("CS",))
    section("CS212", "M1", at=("SUN", "08:10", "09:00"), programmes=("CS",))
    section("CS213", "M1", at=("SUN", "08:30", "09:20"), programmes=("CS",))
    section("CS285", "M1", at=None, programmes=("CS",))
    section("CS323", "M1", 25, 25, programmes=("CS",))
    section("CS324", "M1", closed=True, programmes=("CS",))
    section("CS325", "M1", programmes=("IS",))
    held = section("CS222", "M1", programmes=("CS",))
    for number in range(1, 7):
        student(NO + number, advisor="9001")
    registered(NO + 5, held)
    send(NO + 1, add("CS301", "M1"), add("CS212", "M1"))
    # A clash is of two courses, whichever of them the check names first.
    send(NO + 2, add("CS212", "M1"), add("CS213", "M1"))
    send(NO + 3, add("CS285", "M1"), drop("CS324", "M1"))
    # What the seats of the row say already is not said again beside each student.
    send(NO + 4, add("CS323", "M1"), add("CS324", "M1"), add("CS325", "M1"))
    # About the request as a whole, but nothing keeps anybody from dropping a course.
    send(NO + 5, add("CS212", "M1"), drop("CS213", "M1"))
    # What was refused is left out of the week that is checked.
    send(NO + 6, add("CS301", "M1", answer="NOT_POSSIBLE:FULL"), add("CS212", "M1"))
    page = by_course(omar)
    clash = ["CS212 clashes with CS213 on Sunday"]
    assert found_about(page) == {
        "CS301 M1": {1: ["CS301 needs CS211 passed first"]},
        "CS212 M1": {2: clash, 5: ["CS222 M1 was registered after this was sent"]},
        "CS213 M1": {2: clash},
        "CS285 M1": {3: ["No times on file, so a clash cannot be seen here: CS285"]},
        "CS325 M1": {4: ["Section M1 of CS325 is not open to this student's programme now"]},
    }
    free = {title.split()[0]: rows[0][2] for title, rows in groups(page).items()}
    assert [free[code] for code in ("CS323", "CS324", "CS325")] == [FULL, "No longer offered", "10"]


def test_what_is_wrong_with_the_whole_request_is_told_in_each_of_its_rows(advisors, omar):
    codes = [f"CS30{n}" for n in range(1, 8)]
    student(NO + 1, advisor="9001")
    for code in codes:
        section(code, "M1", programmes=("CS",))
    send(NO + 1, *(add(code, "M1") for code in codes), drop("CS211", "M1"))
    told = {1: ["21 hours, over the limit of 19"]}
    assert found_about(by_course(omar)) == dict.fromkeys(codes, told)


def test_a_request_that_only_drops_courses_tells_what_was_found_too(advisors, omar):
    """By student it is not called clear, so by course it is not left without a word."""
    since = section("CS222", "M1", programmes=("CS",))
    changed = section("CS211", "M2", programmes=("CS",))
    section("CS212", "M1", programmes=("CS",))
    for number in (1, 2):
        student(NO + number, advisor="9001")
        registered(NO + number, since, changed)
    send(NO + 1, drop("CS211", "M1"), drop("CS999", "M1"))
    # Marked not possible: only what is about that course is told beside it.
    send(NO + 2, add("CS212", "M1"), move("CS211", "M1", "M3", answer="NOT_POSSIBLE:FULL"))
    whole, own = (
        "CS222 M1 was registered after this was sent",
        "CS211 is now registered in section M2",
    )
    assert found_about(by_course(omar)) == {
        "CS211 Drop": {1: [whole, own]},
        "CS999 Drop": {1: [whole]},
        "CS212 M1": {2: [whole]},
        "CS211 M3": {2: [own]},
    }
    # Once every change has its answer there is nothing left to check.
    TimetableRequest.objects.get(student_id=NO + 2).changes.update(answer="NOT_POSSIBLE")
    TimetableRequest.objects.filter(student_id=NO + 2).update(version=9)
    assert {number for told in found_about(by_course(omar)).values() for number in told} == {1}


def test_the_full_one_of_a_lecture_and_its_lab_is_named(advisors, omar):
    section("CS323", "M1", 25, 20, programmes=("CS",))
    lab = section("CS323", "M21", 25, 25, programmes=("CS",))
    student(NO + 1, advisor="9001")
    send(NO + 1, add("CS323", "M1 + M21"))

    def seats() -> tuple[str, dict]:
        page = by_course(omar)
        ((row,),) = groups(page).values()
        return row[2], found_about(page)

    assert seats() == ("Full M21", {})
    TermSection.objects.filter(section="M1").update(registered_count=25)
    assert seats() == ("Full", {})
    lab.closed = True
    lab.save()
    # There is no lab to go to: that comes first, and the lecture's seats are told by the check.
    told = {"CS323 M1": {1: ["Section M1 of CS323 is full"]}}
    assert seats() == ("No longer offered M21", told)
    TermSection.objects.all().delete()
    assert seats() == ("No longer offered", {})


def test_a_full_section_that_the_row_does_not_name_is_told(advisors, omar):
    """The row is about the lab they asked for. Whoever left the lecture since needs a seat there
    too, which nothing in the row would say."""
    lecture = section("CS211", "M1", taken=30, programmes=("CS",))
    old = section("CS211", "M21", programmes=("CS",))
    section("CS211", "M22", taken=30, programmes=("CS",))
    student(NO + 1, advisor="9001")
    registered(NO + 1, lecture, old)
    send(NO + 1, move("CS211", "M1 + M21", "M1 + M22"))
    page = by_course(omar)
    assert [row[-1] for row in groups(page)["CS211 CS211 in the Plan 1"]] == ["Full"]
    assert found_about(page) == {}
    StudentTermSection.objects.all().delete()
    cache.clear()
    told = [
        "Section M1 + M22 of CS211 is full",
        "CS211 is no longer in the registration on file",
    ]
    assert found_about(by_course(omar)) == {"CS211 M22": {1: told}}


def test_somebody_who_was_not_checked_is_not_said_to_be_clear(advisors, omar, monkeypatch):
    monkeypatch.setattr(demand, "MOST_CHECKED", 2)
    section("CS323", "M1", programmes=("CS",))
    for number in (1, 2, 3):
        student(NO + number, advisor="9001")
        send(NO + number, add("CS323", "M1"), drop("CS211", "M1"), days=number)
    # Nothing keeps the drop.
    unchecked = ["Not checked here. The request's own page has the checks."]
    assert found_about(by_course(omar)) == {"CS323 M1": {1: unchecked}}


def test_both_ways_of_looking_at_the_list_say_the_same_of_every_request(advisors, omar):
    """Whatever the checks find in a request is told in one of its rows by course: under the name,
    or where the row says that the section is full or gone."""
    random_college(23, 40, advisors=("9001",), first=NO + 1)
    Student.objects.update(section="M")
    page = by_course(omar)
    under: dict[int, list[str]] = {}
    for rows in found_about(page).values():
        for number, told in rows.items():
            under.setdefault(number, []).extend(told)
    seats: dict[int, set[str]] = {}
    for rows in groups(page).values():
        for row in rows:
            for number, _said in row[1]:
                seats.setdefault(number, set()).add(row[-1])
    cases = TimetableRequest.objects.filter(
        student_id__in=[NO + number for number in names(page)]
    ).filter(requests.OPEN)
    counted = Counter()
    for case, report in ((case, checks.check(case)) for case in cases):
        number = case.student_id - NO
        if all(change.answer for change in case.changes.all()):
            assert number not in under
            continue
        for problem in report.problems:
            sentence = Page(f"<main>{scopy.problem_text(problem, 'en')}</main>").root.words
            counted[problem.code] += 1
            if sentence in under.get(number, []):
                continue
            said = {checks.SECTION_FULL: FULL, checks.SECTION_GONE: "No longer offered"}
            assert problem.code in said, (sentence, under.get(number))
            assert any(one.startswith(said[problem.code]) for one in seats[number]), sentence
    assert counted[checks.SECTION_FULL] > 5 and len(counted) > 3, counted


def test_who_else_wants_a_section_is_the_same_whatever_is_listed(sent, omar):
    """A search or a filter hides some of the reader's own students. They are not others."""

    def others(client: Client, **query: str) -> str:
        rows = [row for rows in groups(by_course(client, **query)).values() for row in rows]
        return next(row[2] for row in rows if row[0].startswith("M1 Sun"))

    for query in ({}, {"final": "1"}, {"q": str(NO + 2)}, {"long": "1"}, {"course": "CS323"}):
        assert others(omar, **query) == "1", query
        assert others(head(), tab="open", **query) == "1", query
    # Nor is somebody who waits in the other tab.
    TimetableRequest.objects.filter(student_id=NO + 2).update(status="NEEDS_INFORMATION")
    assert others(omar) == "1"


def test_the_page_says_what_its_reader_can_do_on_it(sent, omar):
    answers, reads = T["list_intro"], T["list_intro_reader"]
    for client, says, not_said in (
        (omar, answers, reads),
        (head(), answers, reads),
        (vice_dean(), reads, answers),
    ):
        whole = listed(client).whole
        assert says in whole and not_said not in whole


def test_requests_for_another_term_are_named_and_not_mixed_in(sent, omar):
    section("CS323", "M9", 25, 1, term=RUNNING)
    student(NO + 20, advisor="9001")
    send(NO + 20, add("CS323", "M9"), term=RUNNING, days=30)
    page = by_course(omar)
    assert names(page) == {1, 2, 10}
    assert page.says("ttrElsewhere") == (
        "Still open for another term, and shown only by student: 1 request."
    )
    # The tab counts what the other view shows.
    assert page.says("ttrTab-action") == "Waiting on you 4"
    assert listed(omar).part("ttrElsewhere") is None
    # A number of the sums was of the planned term, and so is the list that it opens.
    assert references(listed(omar, course="CS323")) == {1, 2}
    assert references(listed(omar)) == {1, 2, 10, 20}
    # Nothing else is open: the note is the reason why the list is empty.
    TimetableRequest.objects.exclude(student_id=NO + 20).delete()
    page = by_course(omar)
    assert page.says("ttrElsewhere") and page.part("ttrEmpty") is None


@pytest.mark.parametrize("language", ["en", "ar"])
def test_an_empty_list_by_course_says_why(advisors, omar, language):
    t = scopy.strings(language)
    for tab in ("action", "others"):
        page = by_course(omar, language, tab=tab)
        assert page.says("ttrEmpty") == t[f"empty_{tab}"]
        assert not ticks(page)["final"][1] and len(ticks(page)) == 1
    page = by_course(omar, language, course="CS323")
    assert why_empty(page) == t["empty_filtered"]
    assert page.part("ttrEmpty").links == {t["filter_clear"]: "?tab=action&view=course"}


# ── a long list ──────────────────────────────────────────────────


def test_a_section_is_never_cut_by_the_end_of_a_page(advisors, omar, monkeypatch):
    monkeypatch.setattr(sums, "STUDENTS_ON_A_PAGE", 4)
    for code in ("CS301", "CS302"):
        for label in ("M1", "M2", "M3"):
            section(code, label)
    for number in range(1, 14):
        student(NO + number, advisor="9001")
    for number in range(1, 7):  # six for one section: more than a page
        send(NO + number, add("CS301", "M1"), days=number)
    # Two sections that fill the next one.
    for number, label in ((7, "M2"), (8, "M2"), (9, "M3"), (13, "M3")):
        send(NO + number, add("CS301", label))
    send(NO + 10, add("CS302", "M1"))
    send(NO + 11, add("CS302", "M1"))
    send(NO + 12, add("CS301", "M1", answer="DONE"), status="IN_REVIEW")
    student(NO + 14, advisor="9001")
    send(NO + 14, add("CS301", "M1", answer="DONE"), status="IN_REVIEW", reopened_at=timezone.now())

    pages = [by_course(omar, page=str(n)) for n in (1, 2, 3)]
    held = [
        [
            ((row[0].split() or [""])[0], sorted(n for n, _said in row[1]))
            for rows in groups(one).values()
            for row in rows
        ]
        for one in pages
    ]
    assert held == [
        [("", [14]), ("M1", [1, 2, 3, 4, 5, 6])],
        [("M2", [7, 8]), ("M3", [9, 13])],
        [("M1", [10, 11]), ("", [12])],
    ]
    # Each page says how many ask for the course in all of them.
    assert ["CS301 CS301 in the Plan 10" in groups(one) for one in pages] == [True, True, False]
    # Who sent it back stands once, at the beginning, and whose changes are all marked at the end.
    assert [one.part("ttrSentBack") is None for one in pages] == [False, True, True]
    assert [one.part("ttrMarked") is None for one in pages] == [True, True, False]
    assert [one.root.links.get("Next page") for one in pages] == [
        "?tab=action&view=course&page=2",
        "?tab=action&view=course&page=3",
        None,
    ]
    assert "Page 2 of 3" in pages[1].root.words
    # The nearest page there is, and the first for what is no number.
    for odd in ("", "0", "-1", "1.5", "abc", "\x00", chr(0x661), "9" * 5000):
        assert by_course(omar, page=odd).html == pages[0].html, odd[:9]
    for past in ("4", "999999999"):
        assert by_course(omar, page=past).html == pages[2].html, past


# ── what an advisor ticks over the list ──────────────────────────


def test_the_ticks_over_the_list_of_an_advisor(sent, omar, advisors):
    expected = {
        "final": ("Final term", "1", False),
        "long": ("Late", "1", False),
        # Only to drop CS211: CS323 is full.
        "ready": ("Ready to register", "1", False),
    }
    for query in ({}, {"view": "course"}):
        page = listed(omar, **query)
        # Students 1, 2 and 10; student 6 has an answer and student 7 took it back.
        assert page.says("ttrTab-action") == "Waiting on you 3"
        assert ticks(page) == expected, query
    alone = {"final": ("Final term only", "", False)}
    # Of what waits on others, or is over, nobody is told that it is late or ready. Beside what
    # somebody looks for the numbers would only be other numbers.
    for query in (
        {"tab": "others"},
        {"tab": "all"},
        {"q": "nobody"},
        {"course": "CS323"},
    ):
        assert ticks(listed(omar, **query)) == alone, query
    amina = listed(tr.client_of(advisors.amina))
    assert amina.says("ttrTab-action") == "Waiting on you 2"
    assert ticks(amina)["ready"] == ("Ready to register", "1", False)
    # Whoever is in charge of programmes has them on the page that adds the requests up,
    # whatever waits on them.
    TimetableRequest.objects.filter(student_id=NO + 1).update(
        status="FORWARDED", forwarded_at=timezone.now()
    )
    page = listed(head())
    assert page.says("ttrTab-action") == "Waiting on you 1" and ticks(page) == alone
    assert ticks(listed(vice_dean())) == alone


@pytest.mark.parametrize("view", ["", "course"])
def test_a_tick_opens_the_requests_it_counts(sent, omar, view):
    page = listed(omar, view=view)
    shown = names if view else references
    whole = "?tab=action" + (f"&view={view}" if view else "")
    for key, whom in (("final", {1}), ("long", {1}), ("ready", {10})):
        narrowed = press(omar, page, key)
        assert shown(narrowed) == whom and narrowed.says("ttrTab-action") == "Waiting on you 1"
        # It is on, and says the same number as before; the others would open fewer now.
        before, now = ticks(page), ticks(narrowed)
        assert now[key] == (*before[key][:2], True)
        assert {one for one, (_name, number, on) in now.items() if number or on} == {key}
        # What a tick says already is not said again beside it.
        assert not chips(narrowed)
        # Taken off again, or all at once.
        assert press(omar, narrowed, key).html == page.html
        assert narrowed.root.links[T["filter_clear"]] == whole
    both = press(omar, press(omar, page, "final"), "long")
    assert shown(both) == {1} and not any(number for _name, number, _on in ticks(both).values())
    # A search keeps the ticks, and a tick keeps the search.
    searched = listed(omar, view=view, q=str(NO + 1))
    found = press(omar, searched, "final")
    assert shown(found) == {1} and found.part("ttrSearch").attributes["value"] == str(NO + 1)
    assert ticks(found) == {"final": ("Final term only", "", True)}
    # And of nobody there is nothing to tick.
    TimetableRequest.objects.filter(student_id=NO + 1).delete()
    left = ticks(listed(omar, view=view))
    assert left == {
        "final": ("Final term", "", False),
        "ready": ("Ready to register", "1", False),
    }


@pytest.mark.parametrize("roles", [True, False], ids=["roles", "older-roles"])
def test_each_number_over_a_list_is_that_of_the_list_it_opens(settings, advisors, roles):
    random_college(17, 60, ("9001", "9002"))
    section("CS211", "M9", term=RUNNING, programmes=("CS",))
    for number in range(101, 105):
        student(number, advisor="9001", final=number % 2 == 0)
        send(number, add("CS211", "M9"), term=RUNNING, days=number - 100)
    Student.objects.update(section="M")
    settings.ACCESS_ROLES_ENABLED = roles
    for held in ("9001", "9002"):
        user = {"9001": advisors.omar, "9002": advisors.amina}[held]
        if not roles:
            user = tr.staff_user(f"older.{held}", ROLE_ADVISOR, advisor_id=held)
        client = tr.client_of(user)
        page = listed(client)
        for key in ("final", "long", "ready"):
            number = int(ticks(page)[key][1])
            assert number > 1, key
            shown: set[str] = set()
            narrowed = press(client, page, key)
            assert narrowed.says("ttrTab-action") == f"Waiting on you {number}"
            while narrowed:
                shown |= set(re.findall(rf'href="{LIST}(TTR-[\d-]+)/"', narrowed.html))
                more = narrowed.root.all("a", rel="next")
                narrowed = listed(client, url=LIST + more[0].attributes["href"]) if more else None
            assert len(shown) == number, key


def test_ready_does_not_promise_what_is_not_known(sent, omar):
    assert listed(omar).part("ttrReadyAbout") is None
    TermSection.objects.update(available_capacity=None, registered_count=None)
    page = listed(omar)
    assert ticks(page)["ready"][1] == "3"
    assert page.says("ttrReadyAbout") == (
        "Nothing stands in the way, but not all free seats are known."
    )


def test_the_numbers_count_an_advisors_requests_for_another_term_too(sent, omar):
    student(NO + 20, advisor="9001")
    section("CS323", "M9", term=RUNNING)
    send(NO + 20, add("CS323", "M9"), term=RUNNING, days=30)
    page = listed(omar)
    assert page.says("ttrTab-action") == "Waiting on you 4"
    assert ticks(page)["long"] == ("Late", "2", False)
    assert references(press(omar, page, "long")) == {1, 20}


def test_with_nothing_waiting_there_are_no_numbers(sent, advisors, omar, monkeypatch):
    TimetableRequest.objects.filter(student_id__in=(NO + 1, NO + 2, NO + 10)).update(
        status="NEEDS_INFORMATION"
    )
    read, times = demand.read, []
    monkeypatch.setattr(
        demand, "read", lambda now=None, **more: times.append(now) or read(now, **more)
    )
    page = listed(omar)
    assert ticks(page) == {"final": ("Final term only", "", False)}
    assert page.says("ttrEmpty") == T["empty_action"]
    # Nor is anything added up for them.
    assert times == []
    assert names(by_course(omar, tab="others")) == {1, 2, 10}


# ── what the list is narrowed to ─────────────────────────────────


def references(page: Page) -> set[int]:
    """The students on the list by student."""
    return {int(one) - NO for one in re.findall(r'<bdi dir="ltr">(449\d{4})</bdi>', page.html)}


def chips(page: Page) -> dict[str, str]:
    found = page.part("ttrFilters")
    return (
        {one.all("span")[0].words: one.all("a")[0].attributes["href"] for one in found.all("li")}
        if found
        else {}
    )


def test_a_link_narrows_the_list_and_says_to_what(sent):
    client = head()
    page = listed(client, tab="open", department="CS", course="CS323", advisor="9001")
    assert references(page) == {1, 2}
    assert chips(page) == {
        "Asks for CS323": "?tab=open&department=CS&advisor=9001",
        "Students of Computer Science": "?tab=open&course=CS323&advisor=9001",
        "Advisor: Omar Sami": "?tab=open&course=CS323&department=CS",
    }
    # Each is taken off by itself, and all of them at once.
    found = [references(listed(client, url=LIST + link)) for link in chips(page).values()]
    assert found == [{1, 2, 10}, {1, 2}, {1, 2, 3, 4}]
    assert page.root.links[T["filter_clear"]] == "?tab=open"
    assert references(listed(client, tab="open")) == {1, 2, 3, 4, 5, 10}
    # Back to the sums, at the course they came from.
    assert page.part("ttrBack").attributes["href"] == f"{SUMS}?department=CS&course=CS323"
    assert listed(client, tab="open").part("ttrBack") is None
    # A search narrows it further, and keeps what it was narrowed to.
    kept = {
        one.attributes["name"]: one.attributes["value"]
        for one in page.root.all("input", type="hidden")
    }
    assert kept == {"tab": "open", "course": "CS323", "department": "CS", "advisor": "9001"}
    assert references(listed(client, **kept, final="1")) == {1}
    assert references(listed(client, **kept, q=str(NO + 2))) == {2}
    assert references(listed(client, **kept, q=str(NO + 3))) == set()
    # Every tab is counted by the same filters.
    assert page.says("ttrTab-all") == "All 3" and page.says("ttrTab-finished") == "Finished 1"


def test_a_line_of_what_stands_in_the_way_opens_its_requests(sent):
    """Three findings of the checks are one line there: the registration has changed."""
    registered(NO + 1, TermSection.objects.get(course_key="MATH101"))
    student(NO + 21, advisor="9001")
    send(NO + 21, move("CS323", "M1", "M2"))
    client = head()
    links = read_page(client, SUMS).section_of("rqdWay").links
    for label, whom, chip in (
        ("Nothing: ready to register", {3, 10}, "Ready to register"),
        ("The section is full", {1, 2, 4}, "The section is full"),
        ("Waiting for the student's reply", {5}, "Waiting for the student's reply"),
        ("The registration has changed since", {21}, "The registration has changed since"),
    ):
        assert links[label].startswith(f"{LIST}?tab=open&department=CS&way=")
        page = listed(client, url=links[label])
        assert references(page) == whom, label
        assert names(listed(client, url=links[label] + "&view=course")) == whom
        assert list(chips(page)) == ["Students of Computer Science", chip]
        assert page.part("ttrBack").attributes["href"] == f"{SUMS}?department=CS"
    # Typed by hand, in any case; and what is no line of it narrows nothing.
    assert references(listed(client, tab="open", way=" section_full ")) == {1, 2, 4}
    whole = listed(client, tab="open").html
    for odd in ("", "ZZZ", "NOT_REGISTERED_NOW", "'\"<b>", "x" * 5000, "\x00"):
        assert listed(client, tab="open", way=odd).html == whole, odd[:9]
    for odd in ("", "0", "true", "11", "\x00"):
        assert listed(client, tab="open", long=odd).html == whole, odd
    # What is over meets nothing any more.
    assert references(listed(client, tab="finished", way="CLEAR")) == set()
    # Within a course as well, for whoever comes from there.
    page = listed(client, tab="open", way="CLEAR", course="CS323")
    assert references(page) == {3}


def test_a_department_is_found_as_people_type_it(sent):
    client = head()
    typed = listed(client, tab="open", department=" cs ")
    assert references(typed) == {1, 2, 3, 4, 5, 10}
    assert typed.html == listed(client, tab="open", department="CS").html


def test_only_somebody_in_charge_of_programmes_has_an_area(settings, sent, advisors):
    def area(user) -> set[int]:
        cases = service.in_area(tr.staff(user))
        return {number - NO for number in cases.values_list("student_id", flat=True)}

    a_head = person("a.head", role("head", department("CS")))
    older = tr.staff_user("older.head", ROLE_GENERAL_ADVISOR, departments="CS,CS2")
    assert area(a_head) == {1, 2, 3, 4, 5, 6, 7, 10}
    assert area(advisors.omar) == set()
    settings.ACCESS_ROLES_ENABLED = False
    assert area(older) == {1, 2, 3, 4, 5, 6, 7, 10}
    assert area(advisors.omar) == set()


def test_a_list_narrowed_to_a_course_shows_that_course_alone(sent):
    client = head()
    page = by_course(client, tab="open", course="CS211")
    # Student 5 asks for MATH101 too. Student 10 only drops CS211, and is not asking for it.
    assert list(groups(page)) == ["CS211 CS211 in the Plan 1"]
    assert names(page) == {5} and "MATH101" not in page.html
    assert page.part("ttrTogether") is None
    assert chips(page) == {"Asks for CS211": "?tab=open&view=course"}
    assert page.root.links[T["filter_clear"]] == "?tab=open&view=course"
    # As people type it, too.
    assert by_course(client, tab="open", course=" cs 211").html == page.html


def test_an_advisor_in_a_filter_is_called_as_on_the_page_of_sums(sent):
    """By the name on the account, where the college has none; by the number, where neither does."""
    client = head()

    def called(advisor: str) -> list[str]:
        (row,) = [
            one
            for one in read_page(client, SUMS).table("rqdAdvisors")
            if any(link.endswith(f"advisor={advisor}") for link in one.links.values())
        ]
        page = listed(client, tab="open", advisor=advisor)
        return [*row.links, *chips(page)]

    assert called("9002") == ["Amina Salem", "Advisor: Amina Salem"]
    tr.User.objects.filter(username="amina").update(first_name="", last_name="")
    assert called("9002") == ["9002", "Advisor: 9002"]


def test_students_whose_advisor_has_no_account_can_be_listed(sent):
    page = listed(head(), tab="open", department="CS", advisor=sums.NO_ADVISOR)
    assert references(page) == {5}
    assert list(chips(page)) == ["Students of Computer Science", "Their advisor has no account"]


def test_an_advisor_narrows_the_list_to_a_course_of_their_own_students_alone(sent, omar):
    page = listed(omar, course="CS323")
    assert references(page) == {1, 2} and list(chips(page)) == ["Asks for CS323"]
    assert page.part("ttrBack") is None
    # Departments and other advisors are not theirs to ask about: it changes nothing.
    for query in (
        {"department": "IS"},
        {"advisor": "9003"},
        {"department": "AIDS", "advisor": "9002"},
    ):
        page = listed(omar, **query)
        assert references(page) == {1, 2, 10} and not chips(page), query
        assert "Amina" not in page.whole and "Faris" not in page.whole


def test_what_an_address_names_tells_nobody_who_advises_whom(sent, advisors):
    client = head()
    # Somebody else's advisor is not named to a head who has none of their students.
    page = listed(client, tab="open", advisor="9003")
    assert references(page) == set() and list(chips(page)) == ["Advisor: 9003"]
    assert "Faris" not in page.whole
    assert list(chips(listed(vice_dean(), advisor="9003"))) == ["Advisor: Faris Saad"]
    # Nor another department's students.
    for query in ({"department": "IS"}, {"department": "ZZZ"}, {"course": "IS301"}):
        page = listed(client, tab="open", **query)
        assert references(page) == set() and why_empty(page) == T["empty_filtered"], query


@pytest.mark.parametrize(
    "typed", ["'\"<b>&", "%", "_", "\\", "x" * 5000, "\x00", "CS323::", "::", chr(0x660 + 9) * 40]
)
def test_odd_words_in_an_address_break_nothing(sent, typed):
    clients = [head(), vice_dean()]
    for client in clients:
        for name in ("course", "department", "advisor"):
            for view in ("", "course"):
                page = listed(client, tab="open", view=view, **{name: typed})
                assert "<b>&" not in page.html
                asked = typed.replace("\x00", "").strip(": ")
                if asked not in ("", "CS323"):
                    assert why_empty(page) == T["empty_filtered"], (name, view)


def test_a_head_who_also_advises_reads_the_sums_without_those_students(sent):
    """The sums are about the programmes somebody is in charge of. A head who also advises a
    student of another department finds that one on the list, and in no number of the sums."""
    both = person("both", role("head", department("CS")), role("advisor"), advisor_id="9003")
    client = tr.client_of(both)
    assert references(listed(client, tab="open")) == {1, 2, 3, 4, 5, 8, 9, 10}
    assert references(listed(client, tab="open", course="CS323")) == {1, 2, 3, 4}
    assert read_page(client, SUMS).figures["waiting"][0] == "6"


# ── nobody else's students, and what it costs ────────────────────


@pytest.mark.parametrize("roles", [True, False], ids=["roles", "older-roles"])
def test_by_course_shows_the_same_people_as_by_student(settings, advisors, roles):
    random_college(1448, 40, ("9001", "9002", "9003", ""))
    Student.objects.update(name="")
    settings.ACCESS_ROLES_ENABLED = roles
    if roles:
        readers = [tr.client_of(advisors.omar), head(), head("F"), vice_dean("M")]
    else:
        readers = [
            tr.client_of(tr.staff_user("o", ROLE_ADVISOR, advisor_id="9001")),
            tr.client_of(tr.staff_user("g", ROLE_GENERAL_ADVISOR, departments="IS,AI")),
        ]
    for client in readers:
        first = listed(client)
        for tab in [one for one in ("action", "others", "open") if first.part(f"ttrTab-{one}")]:
            shown = []
            for view in ("", "course"):
                found, number = set(), 1
                while number:
                    page = listed(client, tab=tab, view=view, page=str(number))
                    found |= set(re.findall(rf'href="{LIST}(TTR-[\d-]+)/"', page.html))
                    more = page.root.all("a", rel="next")
                    number = number + 1 if more else 0
                shown.append(found)
            assert shown[0] == shown[1]
            assert page.says(f"ttrTab-{tab}").endswith(f" {len(shown[0])}")


def test_by_course_costs_the_same_for_a_few_and_for_many(advisors, omar):
    readers = [(omar, "action"), (head(), "open")]
    asked = []
    for students in (12, 60):
        for model in (TimetableRequest, TermSection, Student, CourseNeed):
            model.objects.all().delete()
        random_college(7, students, ("9001",))
        for client, tab in readers:
            by_course(client, tab=tab)
            with CaptureQueriesContext(connection) as captured:
                by_course(client, tab=tab)
            asked.append(len(captured))
    assert max(asked) <= 45, asked
    assert asked[2] <= asked[0] + 1 and asked[3] <= asked[1] + 1, asked


def test_the_sums_are_read_only_where_they_are_shown(sent, omar, monkeypatch):
    clients = [head(), vice_dean()]

    def refuse(*_args, **_more):
        raise AssertionError("the sums were read")

    monkeypatch.setattr(demand, "read", refuse)
    for client in clients:
        for tab in ("open", "finished", "all"):
            listed(client, tab=tab)
        listed(client, tab="open", course="CS323")


def test_who_finds_no_seat_is_not_read_for_a_list_of_requests(sent, omar, monkeypatch):
    """It is not told there, and an advisor opens the list more often than any other page."""
    times: list[int] = []
    monkeypatch.setattr(demand.course_need_sums, "read", lambda *_args: times.append(1) or ())
    assert ticks(listed(omar))["ready"][1]
    for client in (omar, head()):
        by_course(client, tab="open")
        listed(client, tab="open", way="SECTION_FULL")
    assert times == []
    assert head().get(SUMS).status_code == 200 and times == [1]


# ── the two languages ────────────────────────────────────────────


def test_in_arabic_the_whole_list_is_arabic(sent, omar, monkeypatch):
    section("CS323", "M9", term=RUNNING)
    send(NO + 1, add("CS323", "M9"), term=RUNNING)
    # Every sentence of its own: sent back, marked, refused, a message since, and what was found.
    now = timezone.now()
    back = {"status": "IN_REVIEW", "reopened_at": now}
    since = {"last_staff_action_at": now, "last_student_activity_at": now + timedelta(hours=1)}
    section("CS324", "M1", at=("SUN", "08:10", "09:00"), programmes=("CS",))
    section("CS325", "M1", at=None, programmes=("CS",))
    section("CS326", "M1", closed=True, programmes=("CS",))
    section("CS326", "M21", programmes=("CS",))
    for number, changes, more in (
        (31, [add("CS323", "M1", answer="DONE")], back),
        (32, [add("CS323", "M1", answer="DONE")], {"status": "IN_REVIEW"}),
        (33, [add("CS323", "M1", answer="NOT_POSSIBLE:FULL"), add("CS324", "M1")], since),
        (34, [add("CS323", "M1"), add("CS324", "M1"), add("CS325", "M1")], {}),
        (35, [add("CS326", "M1 + M21"), move("CS211", "M1", "M2")], {}),
    ):
        student(NO + number, advisor="9001")
        send(NO + number, *changes, **more)
    AcademicAdvisor.objects.update(full_name="عمر سامي")
    Student.objects.update(name="طالب")
    for client, query in (
        (omar, {"view": "course"}),
        (omar, {}),
        (omar, {"long": "1"}),
        (head(), {"tab": "open", "way": "SECTION_FULL"}),
        (head(), {"view": "course", "tab": "open", "course": "CS323", "advisor": "9001"}),
        (vice_dean(), {"view": "course", "tab": "open", "department": "CS"}),
    ):
        page = listed(client, "ar", **query)
        left = re.sub(r"\b(?:CS|IS|MATH)\d{3}\b|\b[MF]\d+\b|\bCS2?\b", "", page.root.words)
        left = left.replace("in the Plan", "")
        assert not re.search("[A-Za-z]{2}", left), re.findall("[A-Za-z]{2,}", left)
    # A list that is not checked to its end says so.
    monkeypatch.setattr(demand, "MOST_CHECKED", 1)
    page = by_course(omar, "ar")
    assert copy.strings("ar")["unchecked"] in page.root.words


def test_what_a_student_or_a_plan_is_called_is_only_text(advisors, omar):
    section("CS323", "M1")
    student(NO + 1, advisor="9001", name="<b>NOUR</b> & Co")
    student(NO + 2, advisor="9001")
    Student.objects.filter(student_id=NO + 2).update(name="")
    send(NO + 1, add("CS323", "M1", **{**ALGORITHMS, "course_name": "<i>A</i>"}))
    send(NO + 2, drop("CS211", "M1<br>", **{"course_name": "<i>B</i>"}))
    page = by_course(omar)
    links = page.part("ttrByCourse").links
    assert set(links) == {"<b>NOUR</b> & Co", T["unknown_student"]}
    assert "CS323 <i>A</i>" in page.root.words and "CS211 <i>B</i>" in page.root.words
