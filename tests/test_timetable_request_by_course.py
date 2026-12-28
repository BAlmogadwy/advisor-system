"""The list of timetable requests turned round, course by course (`?view=course`), and what the
links of the page of sums narrow it to.

The switch and where it stands; the sections with who asks, who else wants them and what is
free, as they were counted by hand for each reader; what is told where a number is not known;
the pages of a long list; the four numbers over an advisor's list; and the filters, which open
the requests a number counted and nobody else's.

The sums themselves are tested in `test_timetable_request_demand`, the page that adds them up in
`test_timetable_request_demand_pages`, and the list by student in
`test_timetable_request_staff_list`.
"""

from __future__ import annotations

import re

import pytest
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from core.models import AcademicAdvisor, Student, TermSection, TimetableRequest
from core.services import timetable_request_demand as demand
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
    move,
    random_college,
    read_page,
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
    tr.moving_clock(monkeypatch)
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
    """Who stands in a cell: the last of their number, and what is said about them."""
    found = []
    for one in cell.all("li"):
        name, number, rest = re.fullmatch(rf"({SECRET_NAME} \d+) (\d+) ?(.*)", one.words).groups()
        assert name.endswith(number)
        found.append((int(number) - NO, rest))
    return found


def groups(page: Page) -> dict[str, list[tuple]]:
    """Each group with its rows: the section, who asks, how many others want it, what is free."""
    found: dict[str, list[tuple]] = {}
    for row in page.table("ttrByCourse"):
        cells = [one for one in row.children if isinstance(one, Part)]
        if row.attributes.get("class") == "rqd-grp":
            found[cells[0].words] = rows = []
        else:
            rest = [one.words for one in cells[2:]]
            rows.append((cells[0].words, people(cells[1]), *rest))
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
        "2 CS323 ALGORITHMS": [
            (
                "M1 Sun 08:00–08:50",
                # In their final term first, then whoever has waited longest.
                [(1, "Add Final term 5 days ago"), (2, "Add yesterday")],
                # Student 8, of another department.
                "1",
                FULL,
            )
        ],
        "1 One student each": [
            ("CS211 CS211 IN THE PLAN Drop the course", [(10, "Drop yesterday")], "–", UNKNOWN)
        ],
    }
    assert page.says("ttrTogether") == (
        "CS323 is in the requests of 2 students of yours. Open it in the portal once and answer"
        " them together."
    )
    head_row = page.root.all("table")[0].all("thead")[0].all("th")
    assert [one.words for one in head_row] == [
        "Section they want",
        "Your students",
        "Others want it",
        "Free seats",
    ]
    assert page.says("ttrFoot").startswith("A request stands under each course it names.")
    # Each name opens the request.
    references = dict(TimetableRequest.objects.values_list("student_id", "reference"))
    assert {one.words: one.attributes["href"] for one in page.part("ttrByCourse").all("a")} == {
        f"{SECRET_NAME} {NO + n}": f"{LIST}{references[NO + n]}/" for n in (1, 2, 10)
    }


def test_the_list_of_another_advisor_holds_none_of_them(sent, advisors):
    page = by_course(tr.client_of(advisors.amina))
    assert groups(page) == {
        "2 CS323 ALGORITHMS": [
            # Student 9 wants it too. As many ask for each section, so F1 comes first.
            ("F1 Sun 10:00–10:50", [(4, "Add today")], "1", FULL),
            ("M2 Mon 08:00–08:50", [(3, "from M1 3 days ago")], "–", "2"),
        ]
    }
    for number in (1, 2, 5, 8, 9, 10):
        assert str(NO + number) not in page.html


def test_the_list_of_a_head_is_that_of_the_department(sent):
    page = by_course(head(), tab="open")
    assert groups(page) == {
        "4 CS323 ALGORITHMS": [
            (
                "M1 Sun 08:00–08:50",
                [(1, "Add Final term 5 days ago"), (2, "Add yesterday")],
                "1",
                FULL,
            ),
            ("F1 Sun 10:00–10:50", [(4, "Add today")], "1", FULL),
            ("M2 Mon 08:00–08:50", [(3, "from M1 3 days ago")], "–", "2"),
        ],
        "2 CS211 CS211 IN THE PLAN": [
            ("M1 Tue 08:00–08:50", [(5, "Add 2 days ago")], "–", UNKNOWN),
            ("Drop the course", [(10, "Drop yesterday")], "–", UNKNOWN),
        ],
        "1 One student each": [
            ("MATH101 MATH101 IN THE PLAN M1 Thu 08:00–08:50", [(5, "Add 2 days ago")], "–", "28")
        ],
    }
    # They are not the head's own students.
    assert page.says("ttrTogether") == (
        "CS323 is in the requests of 4 students. Open it in the portal once and answer them"
        " together."
    )
    assert "Your students" not in page.root.words


def test_somebody_who_only_reads_is_not_told_to_answer(sent):
    client = vice_dean()
    page = by_course(client, tab="open")
    assert names(page) == {1, 2, 3, 4, 5, 8, 9, 10}
    assert page.part("ttrTogether") is None
    # Everybody who wants a section is on this list, so nobody else does.
    assert "Others want it" not in page.root.words
    assert {len(row) for rows in groups(page).values() for row in rows} == {3}
    assert client.get(page.part("ttrByCourse").all("a")[0].attributes["href"]).status_code == 200


def test_a_lecture_with_its_lab_is_one_row_with_the_seats_of_both(advisors, omar):
    section("CS323", "M1", 25, 20, at=("SUN", "08:00", "08:50"))
    section("CS323", "M21", 25, 22, at=("MON", "10:00", "11:50"))
    section("CS323", "M22", 25, 25, at=("TUE", "10:00", "11:50"))
    for number in range(1, 5):
        student(NO + number, advisor="9001" if number < 4 else "9002")
    send(NO + 1, add("CS323", "M1 + M21"))
    send(NO + 2, add("CS323", "M21 + M1"), days=1)
    # Keeps the lecture: a seat in the other lab is all it needs.
    send(NO + 3, move("CS323", "M1 + M22", "M1 + M21"), days=2)
    send(NO + 4, add("CS323", "M1 + M22"))
    page = by_course(omar)
    (rows,) = groups(page).values()
    assert rows == [
        (
            "M1 + M21 Sun 08:00–08:50 · Mon 10:00–11:50",
            [(3, "from M1 + M22 2 days ago"), (2, "Add yesterday"), (1, "Add today")],
            # Student 4 wants the lecture too.
            "1",
            "3",
        )
    ]
    # For whoever only changes the lab, neither the lecture's seats nor who wants it count.
    TimetableRequest.objects.exclude(student_id__in=(NO + 3, NO + 4)).delete()
    TermSection.objects.filter(section="M1").update(registered_count=25)
    (rows,) = groups(by_course(omar)).values()
    assert rows[0][2:] == ("3",)


def test_a_change_from_a_section_that_is_not_on_file_says_no_section(advisors, omar):
    section("CS323", "M1", 25, 20)
    student(NO + 1, advisor="9001")
    send(NO + 1, move("CS323", "", "M1"))
    (rows,) = groups(by_course(omar)).values()
    assert rows[0][1] == [(1, "Change section today")]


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
        "CS307": FULL,
        "CS308": UNKNOWN,
        # It is not on file at all.
        "CS309": "No longer offered",
    }


def test_both_ways_of_looking_at_the_list_say_the_same_of_the_seats(sent, omar):
    page = listed(omar)
    assert rows_by_student(page) == {
        1: ("Section M1 of CS323 is full", "New"),
        2: ("Section M1 of CS323 is full", "New"),
        10: ("All clear", "New"),
    }
    assert page.figures["ready"][0] == "1"
    # A seat was given back: the two ask again for one that is there.
    TermSection.objects.filter(course_key="CS323", section="M1").update(registered_count=24)
    page = listed(omar)
    assert {check for check, _state in rows_by_student(page).values()} == {"All clear"}
    assert page.figures["ready"][0] == "3"
    assert groups(by_course(omar))["2 CS323 ALGORITHMS"][0][3] == "1"


def test_as_many_rows_are_clear_as_the_figure_over_them_says(advisors, omar):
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
    assert len(checked) == waiting == int(first.figures["waiting"][0])
    assert checked.count("All clear") == int(first.figures["ready"][0]) > 0
    assert sum("is full" in one for one in checked) > 3


@pytest.mark.parametrize("view", ["", "course"])
def test_the_day_of_the_seats_is_told_below_a_list_that_speaks_of_them(advisors, omar, view):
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
    assert told() == "Seats: the college page uploaded on 2026-12-21."
    student(NO + 3, side="F", advisor="9001")
    send(NO + 3, add("CS211", "F1"))
    assert told() == (
        "Seats: the college pages uploaded on 2026-12-21 (men) and 2026-12-20 (women)."
    )
    # Where no record says on which side somebody is, both are told.
    TimetableRequest.objects.exclude(student_id=NO + 2).delete()
    Student.objects.filter(student_id=NO + 2).update(section="")
    assert "2026-12-21 (men) and 2026-12-20 (women)" in told()
    # Only a course to drop: nobody needs a seat.
    TimetableRequest.objects.all().delete()
    send(NO + 1, drop("CS211", "M1"))
    assert told() == ""


def test_the_day_of_the_seats_is_that_of_the_term_of_the_section(advisors, omar):
    section("CS323", "M1", 25, 25, term=RUNNING, programmes=("CS",))
    student(NO + 1, advisor="9001")
    send(NO + 1, add("CS323", "M1"), term=RUNNING)
    uploaded("M", "2026-12-21T09:00:00+00:00")
    assert "2026-12-21" not in listed(omar).says("ttrSeats")
    uploaded("M", "2026-08-30T09:00:00+00:00", term=RUNNING)
    assert listed(omar).says("ttrSeats") == "Seats: the college page uploaded on 2026-08-30."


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
        "3 CS303 CS303 IN THE PLAN",
        "2 CS302 CS302 IN THE PLAN",
        "2 CS301 CS301 IN THE PLAN",
        "1 One student each",
    ]
    of_first = [
        (row[0].split()[0], [n for n, _said in row[1]])
        for row in shown["3 CS303 CS303 IN THE PLAN"]
    ]
    assert of_first == [("M2", [2, 1]), ("M1", [3])]
    assert [n for n, _said in shown["2 CS302 CS302 IN THE PLAN"][0][1]] == [4, 3]
    # M2 before M10, as people count.
    assert [row[0].split()[0] for row in shown["2 CS301 CS301 IN THE PLAN"]] == ["M2", "M10"]
    assert "CS303 is in the requests of 3 students" in page.says("ttrTogether")


def test_a_request_whose_changes_are_all_marked_is_not_forgotten(advisors, omar):
    section("CS301", "M1")
    for number in (1, 2, 3):
        student(NO + number, advisor="9001")
    send(NO + 1, add("CS301", "M1", answer="DONE"), days=4, status="IN_REVIEW")
    send(NO + 2, add("CS301", "M1", answer="NOT_POSSIBLE:FULL"), status="IN_REVIEW")
    page = by_course(omar)
    marked = page.part("ttrMarked")
    assert marked.all("tr")[0].words == "1 Marked done, not finished yet"
    assert people(marked) == [(1, "4 days ago")]
    # What was marked not possible is still asked for, and says so.
    assert groups(page)["1 One student each"][0][1] == [(2, "Add Not possible today")]
    # The last page holds them, whatever else there is; and they are a list of their own too.
    TimetableRequest.objects.filter(student_id=NO + 2).delete()
    page = by_course(omar)
    assert people(page.part("ttrMarked")) == [(1, "4 days ago")]
    assert page.part("ttrEmpty") is None and page.part("ttrTogether") is None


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
        assert page.part("ttrFoot") is None and not page.figures
    assert by_course(omar, language, course="CS323").says("ttrEmpty") == t["empty_filtered"]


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

    pages = [by_course(omar, page=str(n)) for n in (1, 2, 3)]
    held = [
        [
            (row[0].split()[0], sorted(n for n, _said in row[1]))
            for rows in groups(one).values()
            for row in rows
        ]
        for one in pages
    ]
    assert held == [
        [("M1", [1, 2, 3, 4, 5, 6])],
        [("M2", [7, 8]), ("M3", [9, 13])],
        [("M1", [10, 11]), ("The", [12])],
    ]
    # Each page says how many ask for the course in all of them.
    assert [list(groups(one))[0] for one in pages[:2]] == ["10 CS301 CS301 IN THE PLAN"] * 2
    # Whose changes are all marked stands once, at the end.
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


# ── the numbers over an advisor's list ───────────────────────────


def test_the_numbers_over_the_list_of_an_advisor(sent, omar, advisors):
    expected = {
        # Students 1, 2 and 10; student 6 has an answer and student 7 took it back.
        "waiting": ("3", "of 5 requests this term, 1 withdrawn"),
        "final": ("1", "among those waiting"),
        "long": ("1", "the oldest sent 5 days ago"),
        # Only to drop CS211: CS323 is full.
        "ready": ("1", "nothing stands in the way"),
    }
    for query in ({}, {"view": "course"}, {"tab": "others"}, {"tab": "all"}, {"q": "nobody"}):
        assert listed(omar, **query).figures == expected, query
    amina = listed(tr.client_of(advisors.amina)).figures
    assert amina["waiting"] == ("2", "of 2 requests this term")
    assert amina["ready"] == ("1", "nothing stands in the way")
    # Whoever is in charge of programmes has them on the page that adds the requests up,
    # whatever waits on them.
    TimetableRequest.objects.filter(student_id=NO + 1).update(
        status="FORWARDED", forwarded_at=timezone.now()
    )
    page = listed(head())
    assert page.says("ttrTab-action") == "Waiting on you 1" and not page.figures
    assert not listed(vice_dean()).figures


def test_ready_does_not_promise_what_is_not_known(sent, omar):
    TermSection.objects.update(available_capacity=None, registered_count=None)
    figures = listed(omar).figures
    assert figures["ready"] == ("3", "not all free seats are known")


def test_the_numbers_count_an_advisors_requests_for_another_term_too(sent, omar):
    student(NO + 20, advisor="9001")
    section("CS323", "M9", term=RUNNING)
    send(NO + 20, add("CS323", "M9"), term=RUNNING, days=30)
    figures = listed(omar).figures
    assert figures["waiting"] == ("4", "1 of them for another term")
    assert figures["long"] == ("2", "the oldest sent 30 days ago")


def test_with_nothing_waiting_there_are_no_numbers(sent, advisors, omar, monkeypatch):
    TimetableRequest.objects.filter(student_id__in=(NO + 1, NO + 2, NO + 10)).update(
        status="NEEDS_INFORMATION"
    )
    read, times = demand.read, []
    monkeypatch.setattr(demand, "read", lambda now=None: times.append(now) or read(now))
    page = listed(omar)
    assert not page.figures and page.says("ttrEmpty") == T["empty_action"]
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
    assert list(groups(page)) == ["1 One student each"]
    assert names(page) == {5} and "MATH101" not in page.html
    assert page.part("ttrTogether") is None
    assert chips(page) == {"Asks for CS211": "?tab=open&view=course"}
    assert page.root.links[T["filter_clear"]] == "?tab=open&view=course"
    # As people type it, too.
    assert by_course(client, tab="open", course=" cs 211").html == page.html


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
        assert references(page) == set() and page.says("ttrEmpty") == T["empty_filtered"], query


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
                    assert page.says("ttrEmpty") == T["empty_filtered"], (name, view)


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
        for model in (TimetableRequest, TermSection, Student):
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


# ── the two languages ────────────────────────────────────────────


def test_in_arabic_the_whole_list_is_arabic(sent, omar):
    AcademicAdvisor.objects.update(full_name="عمر سامي")
    Student.objects.update(name="طالب")
    section("CS323", "M9", term=RUNNING)
    send(NO + 1, add("CS323", "M9"), term=RUNNING)
    for client, query in (
        (omar, {"view": "course"}),
        (omar, {}),
        (head(), {"view": "course", "tab": "open", "course": "CS323", "advisor": "9001"}),
        (vice_dean(), {"view": "course", "tab": "open", "department": "CS"}),
    ):
        page = listed(client, "ar", **query)
        left = re.sub(r"\b(?:CS|IS|MATH)\d{3}\b|\b[MF]\d\b|\bCS2?\b", "", page.root.words)
        left = left.replace("IN THE PLAN", "")
        assert not re.search("[A-Za-z]{2}", left), re.findall("[A-Za-z]{2,}", left)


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
