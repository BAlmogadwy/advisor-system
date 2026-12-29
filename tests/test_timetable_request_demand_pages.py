"""The page that adds the timetable requests up, at its real address (`/ops/timetable-demand/`).

Who may open it, and which part of the college each person reads; the page of a department and
of the college, number by number as they were counted by hand; what is said where a number is not
known or a table has no room; and that each number with a link opens the requests it counted.

What is counted is tested in `test_timetable_request_demand`, the list that the links open in
`test_timetable_request_by_course`, and the words in `test_timetable_request_demand_words`.
"""

from __future__ import annotations

import re

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from core.models import (
    AcademicAdvisor,
    CourseNeed,
    Department,
    Student,
    TermSection,
    TimetableRequest,
    TimetableRequestChange,
    UserScope,
)
from core.services import timetable_request_demand as demand
from core.services import timetable_request_demand_page as pages
from core.services import timetable_request_staff_copy as scopy
from core.services.rbac import (
    ROLE_EXAM_COMMITTEE,
    ROLE_GENERAL_ADVISOR,
    ROLE_SUPER_ADMIN,
)
from tests import student_planner_support as sp
from tests import timetable_request_support as tr
from tests.access_kit import college as whole
from tests.access_kit import department as of
from tests.access_kit import person, role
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
    need,
    random_college,
    read_page,
    section,
    send,
    somebody,
    student,
    ten_students,
    uploaded,
    vice_dean,
)

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _here(settings, monkeypatch):
    tr.switch_on(settings)
    settings.TIME_ZONE = "Asia/Riyadh"
    settings.ACCESS_ROLES_ENABLED = True
    tr.moving_clock(monkeypatch, at=tr.THURSDAY)
    college()


def older_roles(settings) -> None:
    settings.ACCESS_ROLES_ENABLED = False


@pytest.fixture(name="advisors")
def _advisors():
    return advisors()


@pytest.fixture(name="sent")
def _sent(advisors):
    ten_students()


def read(client: Client, language: str = "en", url: str = SUMS, **query: str) -> Page:
    return read_page(client, url, language, **query)


# ── who may open it ──────────────────────────────────────────────


@pytest.mark.parametrize("roles", [False, True], ids=["older-roles", "roles"])
def test_who_may_open_it(settings, sent, advisors, roles):
    settings.ACCESS_ROLES_ENABLED = roles
    if roles:
        read_it = [
            person("a.head", role("head", of("CS"))),
            person("a.general", role("general_advisor", of("IS"))),
            person("a.vice.dean", role("vice_dean", whole())),
            User.objects.get(username="the-superuser"),
        ]
        kept_out = [
            person("exams", role("exam_committee", whole())),
            person("tables", role("timetable_committee", of("CS"))),
        ]
    else:
        read_it = [
            tr.staff_user("a.general", ROLE_GENERAL_ADVISOR, departments="CS,CS2"),
            tr.staff_user("an.admin", ROLE_SUPER_ADMIN),
        ]
        kept_out = [tr.staff_user("exams", ROLE_EXAM_COMMITTEE, departments="CS")]

    for user in read_it:
        answer = tr.client_of(user).get(SUMS)
        assert answer.status_code == 200 and "no-store" in answer["Cache-Control"], user
        assert tr.client_of(user).post(SUMS).status_code == 405
    # An advisor is in charge of students, not of programmes: their sums are on their list.
    for query in ({}, {"department": "CS"}, {"department": "CS", "course": "CS323"}):
        answer = tr.client_of(advisors.omar).get(SUMS, query)
        assert (answer.status_code, answer["Location"]) == (302, f"{LIST}?view=course")
    for client in [tr.client_of(user) for user in kept_out] + [sp.student_client(NO + 1)]:
        answer = client.get(SUMS)
        assert answer.status_code == 403 and b"CS323" not in answer.content
    anonymous = Client().get(SUMS)
    assert anonymous.status_code == 302 and anonymous["Location"].startswith(reverse("login"))


@pytest.mark.parametrize("language", ["en", "ar"])
def test_switched_off_it_is_not_there(settings, sent, language):
    clients = [vice_dean(), head()]
    settings.TIMETABLE_REQUESTS_ENABLED = False
    for client in clients:
        answer = client.get(SUMS, headers={"accept-language": language})
        html = answer.content.decode()
        assert answer.status_code == 404
        assert 'id="appSidebar"' in html and f'href="{SUMS}' not in html
        assert scopy.strings(language)["unavailable_body"] in html


def test_opening_it_changes_nothing(sent):
    def everything() -> list:
        return [
            list(model.objects.order_by("pk").values())
            for model in (TimetableRequest, TimetableRequestChange, TermSection)
        ]

    before = everything()
    client = head()
    read(client)
    read(client, course="CS211", all="1")
    read(vice_dean())
    assert everything() == before


# ── a department ─────────────────────────────────────────────────


def test_the_page_of_a_head_as_somebody_counted_it(sent):
    page = read(head())

    assert page.figures == {
        # Students 1, 2, 3, 4, 5 and 10; student 6 has an answer and student 7 took it back.
        "waiting": ("6", "of 8 requests this term, 1 withdrawn"),
        "final": ("1", "among those waiting"),
        "long": ("2", "the oldest came 5 days ago"),
        # M1: 1, 2 and 8 want in, 3 leaves, none is free. F1: 4 and 9 want in, none is free.
        "short": ("4", "in 2 sections, for open requests, where the numbers are known"),
        # Student 6 was told that the section of CS211 is full.
        "needing": ("1", "in 1 course, without an open request"),
    }
    assert page.cells("rqdCourses") == [
        [
            "CS323 ALGORITHMS",
            "6 (Not in the course yet: 5, Want another section: 1)",
            "2",
            "4",
            "0",
        ],
        # Nobody in their final term is a number; the seats of a section without any are not known.
        ["CS211 CS211 IN THE PLAN", "1 (Not in the course yet: 1)", "0", "–", "1"],
    ]
    assert "Most in open requests: CS323, 6 students from 3 departments." in page.root.words
    # Somebody with one department has nowhere to go back to.
    assert "All departments" not in page.root.links
    # The most wanted course is the one that stands open.
    assert [row.attributes.get("aria-current") for row in page.table("rqdCourses")] == [
        "true",
        None,
    ]
    assert page.says("rqdCourseName") == "CS323 ALGORITHMS"
    assert page.cells("rqdCourseName") == [
        ["M1 Sun 08:00–08:50", "3", "1", "25 of 25", "2"],
        ["F1 Sun 10:00–10:50", "2", "0", "25 of 25", "2"],
        ["M2 Mon 08:00–08:50", "1", "0", "23 of 25", "0"],
    ]
    pane = page.part("rqdCourse")
    assert (
        "Asked for by 6 students. 4 more seats would give everybody the section they want."
        in pane.words
    )
    assert [one.words for one in pane.all("li")] == [
        "Computer Science 4",
        "AI and Data Science 1",
        "Information Systems 1",
    ]
    assert ["data-ours" in one.attributes for one in pane.all("li")] == [True, False, False]
    assert pane.links == {
        "Open our 4 requests for CS323": f"{LIST}?tab=open&department=CS&course=CS323"
    }
    assert page.cells("rqdAdvisors") == [
        ["Omar Sami", "3", "1", "5 days ago", "1 of 4 1 withdrawn"],
        ["Amina Salem Has not signed in yet", "2", "0", "3 days ago", "0 of 2"],
        [
            "Their advisor has no account Their requests wait on the department",
            "1",
            "0",
            # Nobody there keeps this one waiting: a question waits for the student.
            "–",
            "0 of 1",
        ],
    ]
    assert (
        "Omar Sami has the most waiting: 3 students, the oldest came 5 days ago." in page.root.words
    )
    assert page.says("rqdNever") == (
        "Waiting for advisors who have not signed in yet: 2 students. The department can answer"
        " them."
    )
    # 3 and 10 could be registered now, 1, 2 and 4 find a full section, 5 owes an answer.
    assert [one.words for one in page.section_of("rqdWay").all("li")] == [
        "Nothing: ready to register 2",
        "The section is full 3",
        "Waiting for the student's reply 1",
        "The section is full 1",
    ]


def test_each_part_of_a_page_says_how_it_is_counted(sent):
    everybody = "Students of every department are counted here, because they share the seats."
    short = (
        "Seats short in a section: those who want in, less those who want out, less the free seats."
    )
    once = "Each request is counted once. A clash or a prerequisite is told before a full section."
    two = somebody("two", role("general_advisor", of("CS"), of("IS")))
    for client, query, others in (
        (head(), {}, True),
        (vice_dean(), {"department": "CS"}, True),
        (two, {}, True),
        # The whole college has no other students.
        (vice_dean(), {}, False),
    ):
        page = read(client, **query)
        assert short in page.root.words and once in page.section_of("rqdWay").words
        assert (everybody in page.section_of("rqdCourses").words) is others
    # Without a number of seats there is nothing to count them from.
    TermSection.objects.update(available_capacity=None)
    assert short not in read(head()).root.words


def test_a_head_reads_no_student_and_no_other_departments_advisor(sent):
    for client in (head(), vice_dean()):
        for query in ({}, {"course": "CS211"}, {"all": "1"}):
            page = read(client, **query)
            assert SECRET_NAME not in page.whole
            assert str(NO)[:4] not in page.html
            assert "TTR-" not in page.html and "Faris" not in page.whole
    # Who answers a department's own students is told to whoever is in charge of it.
    assert "Faris Saad" in read(vice_dean(), department="AIDS").whole


def test_the_older_role_reads_the_same_page(settings, sent):
    now = read(head()).html
    older_roles(settings)
    general = tr.staff_user("general", ROLE_GENERAL_ADVISOR, departments="CS,CS2")
    assert read(tr.client_of(general)).html == now


def test_somebody_with_one_programme_of_a_department_reads_its_students_alone(settings, sent):
    older_roles(settings)
    one = tr.staff_user("one-programme", ROLE_GENERAL_ADVISOR, departments="CS2")
    page = read(tr.client_of(one))
    assert page.figures["waiting"] == ("1", "of 1 request this term")
    assert [row[0] for row in page.cells("rqdAdvisors")] == ["Amina Salem Has not signed in yet"]
    # The seats of a course are everybody's, whoever asks for them.
    assert page.cells("rqdCourses")[0][0] == "CS323 ALGORITHMS"
    assert page.figures["short"][0] == "4"
    assert "Open our 1 request for CS323" in page.part("rqdCourse").links


def test_whoever_has_one_side_of_the_college_reads_that_side_alone(sent):
    page = read(head("F"))
    assert "Computer Science (women) ·" in page.root.words
    # Of the college, student 4 is theirs and student 9 asks for their course.
    assert page.figures["waiting"] == ("1", "of 1 request this term")
    assert page.figures["short"] == ("2", "in 1 section, for open requests")
    assert [row[0] for row in page.cells("rqdCourses")] == ["CS323 ALGORITHMS"]
    assert page.cells("rqdCourseName") == [["F1 Sun 10:00–10:50", "2", "0", "25 of 25", "2"]]
    assert [one.words for one in page.part("rqdCourse").all("li")] == [
        "Computer Science 1",
        "Information Systems 1",
    ]


def test_an_address_opens_only_a_department_of_the_reader(sent):
    client = head()
    own = read(client).html
    for spelt in ("CS", "cs", " CS "):
        assert read(client, department=spelt).html == own
    for language in ("en", "ar"):
        for other in ("IS", "AIDS", "ZZZ", "'\"<b>", "x" * 5000, "CS\x00"):
            answer = client.get(SUMS, {"department": other}, headers={"accept-language": language})
            html = answer.content.decode()
            assert answer.status_code == 404, other
            assert 'id="appSidebar"' in html and "CS323" not in html
            assert "Information Systems" not in html
            assert str(scopy.refusal("CASE_NOT_FOUND", language)) in html


@pytest.mark.parametrize(
    ("asked", "shown"),
    [
        ("CS211", "CS211"),
        (" cs 211 ", "CS211"),
        ("", "CS323"),
        # Not asked for, another department's, no course at all: the first one.
        ("CS999", "CS323"),
        ("IS301", "CS323"),
        ("MATH101", "CS323"),
        ("<b>", "CS323"),
        ("x" * 5000, "CS323"),
        ("CS211\x00", "CS211"),
    ],
)
def test_the_course_that_stands_open(sent, asked, shown):
    page = read(head(), course=asked)
    assert page.says("rqdCourseName").split()[0] == shown
    current = [
        row.words.split()[0]
        for row in page.table("rqdCourses")
        if row.attributes.get("aria-current") == "true"
    ]
    assert current == [shown]


def test_two_courses_of_one_code_are_two_rows(advisors):
    in_plan("CS111", "PROGRAMMING I", "CS")
    in_plan("CS111", "FUNDAMENTALS OF PROGRAMMING", "IS")
    section("CS111", "M1")
    for number in (10, 11, 12):
        student(NO + number, advisor="9001")
        send(NO + number, add("CS211", "M1"))
    for number, name in enumerate(
        ("PROGRAMMING I", "PROGRAMMING I", "FUNDAMENTALS OF PROGRAMMING")
    ):
        student(NO + number, advisor="9001")
        send(NO + number, add("CS111", "M1", course_name=name))
    client = head()
    page = read(client)
    assert [row[0] for row in page.cells("rqdCourses")] == [
        "CS211 CS211 IN THE PLAN",
        "CS111 PROGRAMMING I",
        "CS111 FUNDAMENTALS OF PROGRAMMING",
    ]
    _most, first, second = [row.all("a")[0].attributes["href"] for row in page.table("rqdCourses")]
    assert read(client, url=first).says("rqdCourseName") == "CS111 PROGRAMMING I"
    other = read(client, url=second)
    assert other.says("rqdCourseName") == "CS111 FUNDAMENTALS OF PROGRAMMING"
    ((label, link),) = other.part("rqdCourse").links.items()
    assert label == "Open our 1 request for CS111"
    assert tab_count(read(client, url=link)) == 1
    # The code alone is the one that more ask for; the list by course shows both.
    assert read(client, course="CS111").says("rqdCourseName") == "CS111 PROGRAMMING I"
    both = read(client, url=LIST, tab="open", view="course", course="CS111")
    assert [row.words for row in both.table("ttrByCourse") if "class" in row.attributes] == [
        "2 CS111 PROGRAMMING I",
        "1 CS111 FUNDAMENTALS OF PROGRAMMING",
    ]
    one = read(client, url=LIST, tab="open", view="course", course="CS111::PROGRAMMING_I")
    assert tab_count(one) == 2 and "FUNDAMENTALS" not in one.html


# ── the college ──────────────────────────────────────────────────


def test_the_page_of_the_college_as_somebody_counted_it(sent):
    page = read(vice_dean())

    assert "Whole college ·" in page.root.words
    assert page.figures == {
        "waiting": ("8", "of 10 requests this term, 1 withdrawn"),
        "final": ("2", "among those waiting"),
        "long": ("3", "the oldest came 5 days ago"),
        "short": ("4", "in 2 sections, for open requests, where the numbers are known"),
        "needing": ("1", "in 1 course, without an open request"),
    }
    assert page.cells("rqdDepartments") == [
        [
            "Computer Science Find no seat in its courses: 1",
            "6",
            "1",
            "2",
            "4",
            "1 of 7 1 withdrawn",
        ],
        # None of its courses is asked for, so no seat of them is short.
        ["AI and Data Science", "1", "1", "1", "0", "0 of 1"],
        ["Information Systems", "1", "0", "0", "0", "0 of 1"],
        # Nobody there has sent a request: there is nothing of which some were answered.
        ["Computer Engineering", "0", "0", "0", "0", "–"],
        ["Cybersecurity", "0", "0", "0", "0", "–"],
    ]
    assert page.section_of("rqdDepartments").links == {
        "Computer Science": f"{SUMS}?department=CS",
        "AI and Data Science": f"{SUMS}?department=AIDS",
        "Information Systems": f"{SUMS}?department=IS",
        "Computer Engineering": f"{SUMS}?department=COE",
        "Cybersecurity": f"{SUMS}?department=CYP",
    }
    assert "Computer Science has the most waiting: 6 students." in page.root.words
    assert [row[:2] for row in page.cells("rqdCourses")] == [
        ["CS323 ALGORITHMS", "6 (Not in the course yet: 5, Want another section: 1)"],
        ["CS211 CS211 IN THE PLAN", "1 (Not in the course yet: 1)"],
        ["IS301 IS301 IN THE PLAN", "1 (Not in the course yet: 1)"],
    ]
    assert (
        "Most in open requests: CS323, 6 students, 2 of them in their final term."
        in page.root.words
    )
    outside = page.section_of("rqdOutside")
    assert [one.words for one in outside.all("li")] == ["MATH101 MATH101 IN THE PLAN 1"]
    assert outside.links == {"MATH101": f"{LIST}?tab=open&course=MATH101"}
    assert [one.words for one in page.section_of("rqdWay").all("li")] == [
        "Nothing: ready to register 2",
        "The section is full 5",
        "Waiting for the student's reply 1",
        "The section is full 1",
    ]
    # A department of it reads "the department", and leads back.
    one = read(vice_dean(), department="IS")
    assert "Information Systems ·" in one.root.words
    assert one.root.links["All departments"] == SUMS
    assert "Courses of the department" in one.root.words
    assert "Open the department's 1 request for IS301" in one.part("rqdCourse").links


def test_where_nobody_waits_there_is_a_number_and_no_bar(sent):
    """The shortest bar has a length that can be seen, and looks like somebody."""
    drawn = {}
    for row in read(vice_dean()).table("rqdDepartments"):
        waiting = row.all("td")[0]
        drawn[row.all("th")[0].words] = (waiting.words, len(waiting.all("i")))
    assert drawn["Information Systems"] == ("1", 1)
    assert drawn["Cybersecurity"] == ("0", 0)
    # Nor is there one for a course that nobody asks for and somebody needs.
    TimetableRequest.objects.filter(student_id=NO + 5).delete()
    for row in read(head()).table("rqdCourses"):
        asking = row.all("td")[0]
        drawn[row.all("th")[0].words.split()[0]] = (asking.words, len(asking.all("i")))
    assert drawn["CS323"] == ("6 (Not in the course yet: 5, Want another section: 1)", 2)
    assert drawn["CS211"] == ("0", 0)


def test_a_course_of_another_college_says_how_many_seats_are_short(sent):
    """The students are the reader's own, and the seats everybody's, on the sides they have."""

    def rows(client: Client) -> list[str]:
        return [one.words for one in read(client).section_of("rqdOutside").all("li")]

    two = somebody("two", role("general_advisor", of("CS"), of("IS")))
    college = "MATH101 MATH101 IN THE PLAN"
    assert rows(two) == rows(vice_dean()) == [f"{college} 1"]
    TermSection.objects.filter(course_key="MATH101").update(registered_count=40)
    section("MATH101", "F1", 40, 40)
    for number, side in ((21, "M"), (22, "F")):
        student(NO + number, "AI", side=side)
        send(NO + number, add("MATH101", f"{side}1"))
    assert rows(two) == [f"{college} Seats short: 3 1"]
    assert rows(vice_dean()) == [f"{college} Seats short: 3 3"]
    assert rows(vice_dean("M")) == [f"{college} Seats short: 2 2"]
    # Where the numbers are not known nothing is said.
    TermSection.objects.filter(course_key="MATH101").update(registered_count=None)
    assert rows(vice_dean()) == [f"{college} 3"]


def the_others(page: Page) -> list[str]:
    return [one.words for one in page.section_of("rqdOutside").all("li")]


def test_a_department_reads_which_courses_of_others_its_students_want(sent):
    """They wait for them as for its own courses. Without them a page would say that students wait
    and that no course is asked for."""
    page = read(head())
    others = page.section_of("rqdOutside")
    assert others.words == (
        "Other courses our students ask for Taught by another department or college. Only the"
        " department's own students are counted. MATH101 MATH101 IN THE PLAN 1"
    )
    assert others.links == {"MATH101": f"{LIST}?tab=open&department=CS&course=MATH101"}

    page = read(somebody("aids", role("head", of("AIDS"))))
    assert "None of these courses is asked for now." in page.root.words
    # Student 8 alone is counted, and the seats are short for all who want in.
    assert the_others(page) == ["CS323 ALGORITHMS Seats short: 4 1"]
    assert page.section_of("rqdOutside").links == {
        "CS323": f"{LIST}?tab=open&department=AIDS&course=CS323"
    }

    # A course of its own is in its own list, and a reader from elsewhere has other words.
    page = read(vice_dean(), department="IS")
    assert [row[0] for row in page.cells("rqdCourses")] == ["IS301 IS301 IN THE PLAN"]
    assert the_others(page) == ["CS323 ALGORITHMS Seats short: 4 1"]
    assert page.section_of("rqdOutside").words.startswith("Other courses its students ask for ")
    # Whoever has the women alone reads the seats of the women.
    page = read(somebody("women", role("head", of("IS", "F"))))
    assert the_others(page) == ["CS323 ALGORITHMS Seats short: 2 1"]


def test_the_seats_are_explained_once_wherever_their_number_stands(sent):
    readers = [head(), somebody("aids", role("head", of("AIDS"))), vice_dean()]
    for page in map(read, readers):
        assert page.root.words.count("Seats: the numbers on file here.") == 1
        assert page.root.words.count("Seats short in a section: those who want in") == 1
    # Who finds no seat is explained where somebody does: 6, in a course of Computer Science.
    said = "Find no seat: students who said that they need the course"
    for department, times in (("CS", 1), ("IS", 0)):
        assert read(vice_dean(), department=department).root.words.count(said) == times


def test_without_a_course_of_others_there_is_no_heading_for_them(sent):
    TimetableRequest.objects.filter(student_id=NO + 5).delete()
    page = read(head())
    assert page.part("rqdOutside") is None and page.part("rqdCourse") is not None


# ── who finds no seat ────────────────────────────────────────────


@pytest.fixture
def seatless(sent):
    """Beside the ten, students who need a course and have no request for it."""
    section("CS340", "F1", 25, 25, programmes=("CS",))
    section("CS340", "F2", 25, 24, programmes=("CS",))
    section("CS340", "M1", 25, 25, programmes=("CS",))
    for side in "MF":
        uploaded(side, timezone.now().isoformat())
    for number, programme, side, codes in (
        (20, "CS", "F", ("CS340",)),
        (21, "CS", "F", ("CS340", "CS323")),
        (22, "CS", "F", ("CS340",)),
        (23, "CS", "F", ("CS340",)),
        (24, "IS", "F", ("CS340",)),
        (25, "CS", "M", ("CS340", "MATH999")),
        (26, "AI", "M", ("MATH101", "MATH999")),
        (27, "AI", "M", ("IS301",)),
    ):
        student(NO + number, programme, side, final=number in (23, 26))
        need(NO + number, *codes, days=30 - number)


def test_a_head_reads_who_finds_no_seat(seatless):
    page = read(head(), course="CS340")

    # In CS340 there is a seat for 20, and for 21 to 25 none; in CS323 none for 21, who is one
    # student all the same; and 6 was told that the section of CS211 is full.
    assert page.figures["needing"] == ("6", "in 3 courses, without an open request")
    # They are not among those who ask.
    assert page.figures["waiting"] == ("6", "of 8 requests this term, 1 withdrawn")
    rows = {row[0].split()[0]: [row[1][0], *row[2:]] for row in page.cells("rqdCourses")}
    assert rows == {
        "CS323": ["6", "2", "4", "1"],
        "CS340": ["0", "0", "–", "5"],
        "CS211": ["1", "0", "–", "1"],
    }
    # The one with the most who ask or find no seat stands first.
    assert list(rows) == ["CS323", "CS340", "CS211"]
    assert "Most in open requests: CS323, 6 students from 3 departments." in page.root.words
    assert page.says("rqdNeeded") == "Most without a seat: CS340, 5 students."
    assert page.part("rqdNeeded").links == {"CS340": f"{SUMS}?department=CS&course=CS340#rqdCourse"}
    assert page.root.words.count("Find no seat: students who said that they need the course") == 1

    pane = page.part("rqdCourse")
    assert "Without a seat in it: 5 students. No open request asks for it." in pane.words
    assert page.cells("rqdSeatless") == [
        ["CS (women)", "3", "1", "More students than free seats"],
        ["CS (men)", "1", "0", "Every section open to them is full"],
        ["IS (women)", "1", "0", "No section is open to them"],
    ]
    assert page.says("rqdServed") == (
        "Not counted: students who needed it and have a free seat now, 1 in all."
    )
    # Nobody asks for it, so nobody is counted who does, and there is no request to open.
    assert "Who asks" not in pane.words and not pane.links

    page = read(head())
    assert "Asked for by 6 students." in page.part("rqdCourse").words
    assert page.cells("rqdSeatless") == [
        ["CS (women)", "1", "0", "Every section open to them is full"]
    ]
    assert page.part("rqdServed") is None and "Who asks" in page.part("rqdCourse").words
    page = read(head(), course="CS211")
    assert page.cells("rqdSeatless") == [
        ["CS (men)", "1", "0", "The free seats are not known here"]
    ]


def test_the_college_reads_it_department_by_department(seatless):
    page = read(vice_dean())
    # Of MATH101 and MATH999 more would find no seat, where another college teaches.
    assert page.figures["needing"] == ("7", "in 4 courses, without an open request")
    assert page.part("rqdFigures").all("dt")[-1].words == "Find no seat in our courses"
    names = [row[0] for row in page.cells("rqdDepartments")]
    assert names[:3] == [
        "Computer Science Find no seat in its courses: 6",
        "AI and Data Science",
        "Information Systems Find no seat in its courses: 1",
    ]
    assert {row[0].split()[0]: row[-1] for row in page.cells("rqdCourses")} == {
        "CS323": "1",
        "CS340": "5",
        "CS211": "1",
        "IS301": "1",
    }
    assert page.says("rqdNeeded") == "Most without a seat: CS340, 5 students."
    outside = page.section_of("rqdOutside")
    assert the_others(page) == [
        "MATH101 MATH101 IN THE PLAN Find no seat: 1 1",
        "MATH999 MATH999 IN THE PLAN Find no seat: 2 0",
    ]
    # There is a request for the first of them alone.
    assert outside.links == {"MATH101": f"{LIST}?tab=open&course=MATH101"}

    one = read(vice_dean(), department="CS")
    assert one.figures["needing"] == ("6", "in 3 courses, without an open request")
    assert one.part("rqdFigures").all("dt")[-1].words == "Find no seat in its courses"


def test_a_department_reads_what_its_own_students_need_elsewhere(seatless):
    page = read(somebody("aids", role("head", of("AIDS"))))
    assert page.figures["needing"] == ("0", "")
    assert the_others(page) == [
        "CS323 ALGORITHMS Seats short: 4 1",
        "MATH101 MATH101 IN THE PLAN Find no seat: 1 0",
        "MATH999 MATH999 IN THE PLAN Find no seat: 1 0",
        "IS301 IS301 IN THE PLAN Find no seat: 1 0",
    ]
    assert list(page.section_of("rqdOutside").links) == ["CS323"]
    # Said once, where the number stands.
    assert page.root.words.count("Find no seat: students who said that they need the course") == 1


def test_whoever_has_one_side_reads_who_finds_no_seat_there(seatless):
    page = read(head("F"))
    assert page.figures["needing"] == ("4", "in 2 courses, without an open request")
    assert page.says("rqdNeeded") == "Most without a seat: CS340 (women), 4 students."
    page = read(vice_dean("M"))
    assert page.figures["needing"] == ("3", "in 3 courses, without an open request")
    assert page.part("rqdNeeded") is None
    assert the_others(page) == [
        "MATH101 MATH101 IN THE PLAN Find no seat: 1 1",
        "MATH999 MATH999 IN THE PLAN Find no seat: 2 0",
    ]
    # Their own students of one programme, and everybody who needs a course of the department.
    one = somebody("both", role("general_advisor", of("IS"), of("CS", "M")))
    assert read(one, department="CS").figures["needing"] == (
        "2",
        "in 2 courses, without an open request",
    )
    assert the_others(read(one)) == [
        "MATH101 MATH101 IN THE PLAN 1",
        "MATH999 MATH999 IN THE PLAN Find no seat: 1 0",
    ]


def test_with_no_request_at_all_the_page_still_says_who_finds_no_seat(seatless):
    TimetableRequest.objects.all().delete()
    page = read(head())
    assert page.part("rqdNothing") is None
    assert page.figures["waiting"][0] == "0" and page.figures["needing"] == (
        "5",
        "in 2 courses, without an open request",
    )
    assert page.says("rqdCourseName") == "CS340 CS340 IN THE PLAN"
    assert (
        "Most in open requests" not in page.root.words and "No request is open." in page.root.words
    )
    # A department whose own courses nobody needs, and whose students need others.
    page = read(somebody("aids", role("head", of("AIDS"))))
    assert page.part("rqdNothing") is None and len(the_others(page)) == 3
    # And one of which nobody needs anything.
    assert read(somebody("coe", role("head", of("COE")))).says("rqdNothing")


def test_the_course_asked_for_most_is_named_where_more_find_no_seat_in_another(sent):
    section("CS340", "F1", 25, 25, programmes=("CS",))
    for number in range(20, 28):
        student(NO + number, side="F")
        need(NO + number, "CS340")
    page = read(head())
    assert [row[0].split()[0] for row in page.cells("rqdCourses")] == ["CS340", "CS323", "CS211"]
    assert "Most in open requests: CS323, 6 students from 3 departments." in page.root.words
    assert page.says("rqdNeeded") == "Most without a seat: CS340 (women), 8 students."


def test_more_groups_than_there_is_room_for(advisors):
    section("CS340", "F1", 25, 25, programmes=("CS",))
    programmes = ("CS", "CS2", "IS", "IS2", "AI", "AI2", "DS", "DS2", "COE")
    for number, programme in enumerate(programmes):
        student(NO + number, programme, "F")
        need(NO + number, "CS340")
    page = read(head())
    assert len(page.table("rqdSeatless")) == pages.MOST_GROUPS == 7
    assert page.root.links["2 more groups"] == f"{SUMS}?all=1#rqdCourse"
    assert len(read(head(), all="1").table("rqdSeatless")) == 9


def test_who_finds_no_seat_in_arabic(seatless):
    page = read(head(), "ar", course="CS340")
    assert page.figures["needing"] == ("6", "في 3 مقررات، دون طلب مفتوح")
    assert page.cells("rqdSeatless") == [
        ["CS (الطالبات)", "3", "1", "المقاعد الشاغرة أقل من عددهم"],
        ["CS (الطلاب)", "1", "0", "كل الشعب المتاحة لهم ممتلئة"],
        ["IS (الطالبات)", "1", "0", "لا توجد شعبة متاحة لهم"],
    ]
    assert page.says("rqdNeeded") == "أكبر عدد لم يجدوا مقعدًا: CS340، 5 طلاب."
    for client, query in ((head(), {"course": "CS340"}), (vice_dean(), {})):
        words = read(client, "ar", **query).root.words
        left = re.sub(r"\b(?:CS|IS|MATH)(?:\d{3})?\b|\b[MF]\d\b", "", words)
        for name in ("IN THE PLAN", "Omar Sami", "Amina Salem", "Faris Saad"):
            left = left.replace(name, "")
        assert not re.search("[A-Za-z]{2}", left), re.findall("[A-Za-z]{2,}", left)


def test_a_department_of_the_college_counts_its_own_requests_alone(sent):
    """Student 7 of Computer Science took a request back."""
    client = vice_dean()
    page = read(client, department="IS")
    assert page.figures["waiting"] == ("1", "of 1 request this term")
    page = read(client, department="CS")
    assert page.figures["waiting"] == ("6", "of 8 requests this term, 1 withdrawn")


def test_the_numbers_say_whose_they_are(sent):
    def called(client: Client, **query: str) -> list[str]:
        figures = read(client, **query).part("rqdFigures")
        return [one.words for one in figures.all("dt")][:4:3]

    ours = ["Our students waiting", "Seats short in our courses"]
    assert called(head()) == called(head(), department="CS") == ours
    assert called(vice_dean()) == ["Students waiting", "Seats short in our courses"]
    # A department of the college is not the reader's own.
    theirs = ["Students waiting", "Seats short in its courses"]
    assert called(vice_dean(), department="CS") == theirs


def test_a_course_opened_from_the_college_is_the_one_of_its_department(sent):
    page = read(vice_dean())
    links = page.section_of("rqdCourses").links
    assert links == {
        "CS323": f"{SUMS}?department=CS&course=CS323#rqdCourse",
        "CS211": f"{SUMS}?department=CS&course=CS211#rqdCourse",
        "IS301": f"{SUMS}?department=IS&course=IS301#rqdCourse",
    }
    for code, link in links.items():
        opened = read(vice_dean(), url=link)
        assert opened.says("rqdCourseName").split()[0] == code


def test_a_vice_dean_of_the_men_reads_the_men(sent):
    page = read(vice_dean("M"))
    assert "Whole college (men) ·" in page.root.words
    assert page.figures["waiting"] == ("6", "of 8 requests this term, 1 withdrawn")
    assert page.figures["short"] == (
        "2",
        "in 1 section, for open requests, where the numbers are known",
    )
    assert page.cells("rqdCourses")[0][1].startswith("4 ")
    sections = read(vice_dean("M"), department="CS").cells("rqdCourseName")
    assert [row[0].split()[0] for row in sections] == ["M1", "M2"]


def test_somebody_with_two_departments_reads_the_two(sent):
    # Of a department they do not have, whatever became of it.
    student(NO + 21, "AI")
    send(NO + 21, add("CS323", "M1", **ALGORITHMS), status="WITHDRAWN")
    client = somebody("two", role("general_advisor", of("CS"), of("IS", "F")))
    page = read(client)
    assert "Computer Science, Information Systems (women) ·" in page.root.words
    assert [row[:2] for row in page.cells("rqdDepartments")] == [
        ["Computer Science Find no seat in its courses: 1", "6"],
        ["Information Systems", "1"],
    ]
    assert page.figures["waiting"] == ("7", "of 9 requests this term, 1 withdrawn")
    assert page.says("rqdCourses") == "Asked for most in these departments"
    assert client.get(SUMS, {"department": "AIDS"}).status_code == 404


def test_the_whole_college_on_one_side_and_a_department_on_both(sent):
    """What the page is about is said department by department where the sides differ."""
    client = somebody("both", role("vice_dean", whole("F")), role("head", of("CS")))
    page = read(client)
    kicker = page.root_of("plb-kicker")
    assert kicker == (
        "AI and Data Science (women), Computer Engineering (women), Computer Science,"
        " Cybersecurity (women), Information Systems (women) · Term 2, 1448"
    )
    # The students of Computer Science, and of the others the women.
    assert page.figures["waiting"][0] == "7"


def test_nobody_stands_first_among_equals(sent):
    """What is said of the first row holds only where it has more than every other."""
    TimetableRequest.objects.exclude(student_id__in=(NO + 1, NO + 3, NO + 8)).delete()
    page = read(head())
    assert [row[:2] for row in page.cells("rqdAdvisors")] == [
        ["Amina Salem Has not signed in yet", "1"],
        ["Omar Sami", "1"],
    ]
    assert "has the most waiting" not in page.root.words
    TimetableRequest.objects.exclude(student_id__in=(NO + 1, NO + 8)).delete()
    page = read(vice_dean())
    assert [row[1] for row in page.cells("rqdDepartments")] == ["1", "1", "0", "0", "0"]
    assert "has the most waiting" not in page.root.words
    TimetableRequest.objects.all().delete()
    for number, code in ((1, "CS211"), (2, "CS323")):
        send(NO + number, add(code, "M1"))
    page = read(head())
    assert [row[0].split()[0] for row in page.cells("rqdCourses")] == ["CS211", "CS323"]
    assert "Most in open requests" not in page.root.words


def test_a_department_that_is_no_more_is_shown_only_while_somebody_waits_there(sent):
    Department.objects.filter(code__in=("CYP", "IS")).update(is_active=False)
    names = [row[0] for row in read(vice_dean()).cells("rqdDepartments")]
    assert "Cybersecurity" not in names and "Information Systems" in names
    assert vice_dean().get(SUMS, {"department": "CYP"}).status_code == 404


def test_two_accounts_of_one_advisor_are_one_row(sent):
    """The name the college has for the advisor; signed in when either account has."""
    second = person("amina.too", role("advisor"), advisor_id="9002")
    User.objects.filter(pk=second.pk).update(last_login=timezone.now(), first_name="Other")
    person("omar.too", role("advisor"), advisor_id="9001")
    rows = [row[0] for row in read(head()).cells("rqdAdvisors")]
    assert rows[:2] == ["Omar Sami", "Amina Salem"]


def test_how_many_wait_for_somebody_who_never_signed_in(sent):
    """One sentence for all of them, whose rows may stand far apart or not be shown."""
    person("new", role("advisor"), advisor_id="9004")
    for number in (31, 32):
        student(NO + number, advisor="9004")
        send(NO + number, add("CS323", "M1"))
    client = head()
    told = "Waiting for advisors who have not signed in yet: {}. The department can answer them."
    assert read(client).says("rqdNever") == told.format("4 students")
    # A request that was answered waits for nobody.
    TimetableRequest.objects.filter(student_id__in=(NO + 3, NO + 4, NO + 31)).update(
        status="FINISHED"
    )
    page = read(client)
    assert page.says("rqdNever") == told.format("1 student")
    assert sum("Has not signed in yet" in row[0] for row in page.cells("rqdAdvisors")) == 2
    User.objects.filter(username="new").update(last_login=timezone.now())
    assert read(client).part("rqdNever") is None


def test_the_requests_taken_back_are_told_where_they_are_missing(sent):
    """All that were sent are more than those waiting and those answered."""
    student(NO + 21, "XYZ")
    student(NO + 22, "XYZ")
    send(NO + 21, add("CS323", "M1"), status="WITHDRAWN")
    send(NO + 22, add("CS323", "M1"))
    student(NO + 23, advisor="9999")
    send(NO + 23, add("CS323", "M1"), status="WITHDRAWN")
    page = read(vice_dean())
    assert page.figures["waiting"] == ("9", "of 13 requests this term, 3 withdrawn")
    rows = page.cells("rqdDepartments")
    answered = {row[0].partition(" Find no seat")[0]: row[-1] for row in rows}
    assert answered["Computer Science"] == "1 of 7 2 withdrawn"
    assert answered["No department on file"] == "0 of 1 1 withdrawn"
    assert answered["Information Systems"] == "0 of 1"
    answered = {row[0].split()[0]: row[-1] for row in read(head()).cells("rqdAdvisors")}
    assert answered == {
        "Omar": "1 of 4 1 withdrawn",
        "Amina": "0 of 2",
        "Their": "0 of 1 1 withdrawn",
    }


def test_an_advisor_is_called_as_the_college_calls_them(sent):
    User.objects.filter(username="omar").update(first_name="Another", last_name="Name")

    def called() -> str:
        return read(head()).cells("rqdAdvisors")[0][0]

    assert called() == "Omar Sami"
    AcademicAdvisor.objects.filter(advisor_id="9001").delete()
    assert called() == "Another Name"
    User.objects.filter(username="omar").update(first_name="", last_name="")
    assert called() == "9001"
    # However the number was typed into the account.
    UserScope.objects.filter(user__username="omar").update(advisor_id=" 9001 ")
    assert called() == "9001"


def test_students_whose_advisor_has_no_account_are_not_called_somebody(sent):
    """Most of those waiting may be theirs: then there is nobody to name."""
    for number in range(30, 34):
        student(NO + number, advisor="9999")
        send(NO + number, add("CS323", "M1", **ALGORITHMS))
    page = read(head())
    assert page.cells("rqdAdvisors")[0][:2] == [
        "Their advisor has no account Their requests wait on the department",
        "5",
    ]
    assert "has the most waiting" not in page.root.words


def test_students_of_no_department_have_a_row_of_their_own(sent):
    student(NO + 20, "XYZ")
    send(NO + 20, add("CS323", "M1", **ALGORITHMS))
    page = read(vice_dean())
    rows = page.cells("rqdDepartments")
    # It has no courses whose seats could be counted.
    assert ["No department on file", "1", "0", "0", "–", "0 of 1"] in rows
    assert "No department on file" not in page.section_of("rqdDepartments").links
    assert sum(int(row[1]) for row in rows) == int(page.figures["waiting"][0]) == 9
    assert "Computer Science has the most waiting: 6 students." in page.root.words
    # It is no department to be named among those that ask, or as the one with the most.
    assert "Most in open requests: CS323, 7 students from 3 departments." in read(head()).root.words
    for number in range(40, 46):
        student(NO + number, "XYZ")
        send(NO + number, add("CS323", "M1", **ALGORITHMS))
    page = read(vice_dean())
    assert page.cells("rqdDepartments")[0][:2] == ["No department on file", "7"]
    assert "has the most waiting" not in page.root.words


# ── nothing, and what is not known ───────────────────────────────


@pytest.mark.parametrize("language", ["en", "ar"])
def test_before_anything_is_sent(language):
    words = {"en": "No student has sent a timetable request", "ar": "لم يُرسل أي طلب جدول"}
    clients = [head(), vice_dean()]
    for client in clients:
        page = read(client, language)
        assert words[language] in page.says("rqdNothing")
        assert not page.figures and not page.root.all("table")
    # One for another term is counted nowhere here, and told.
    student(NO + 1)
    section("CS323", "M1", term=RUNNING)
    send(NO + 1, add("CS323", "M1"), term=RUNNING)
    for client in clients:
        page = read(client, language)
        assert page.says("rqdNothing") and page.says("rqdElsewhere")
    if language == "en":
        assert page.says("rqdElsewhere") == (
            "Still open for another term, and not counted here: 1 request."
        )


def test_what_is_open_for_another_term_is_told_to_whom_it_concerns(sent):
    section("CS323", "M9", term=RUNNING)
    student(NO + 30)
    send(NO + 30, add("CS323", "M9"), term=RUNNING)
    client = vice_dean()
    note = "Still open for another term, and not counted here: 1 request."
    assert read(client).says("rqdElsewhere") == note
    assert read(client).figures["waiting"][0] == "8"
    assert read(client, department="CS").says("rqdElsewhere") == note
    assert read(client, department="IS").part("rqdElsewhere") is None
    assert read(head()).says("rqdElsewhere") == note
    assert read(head("F")).part("rqdElsewhere") is None


def test_when_every_request_was_taken_back(advisors):
    student(NO + 1, advisor="9001")
    section("CS323", "M1")
    send(NO + 1, add("CS323", "M1"), status="WITHDRAWN")
    page = read(head())
    assert page.figures == {
        "waiting": ("0", "of 1 request this term, 1 withdrawn"),
        "final": ("0", ""),
        "long": ("0", ""),
        "short": ("0", "for open requests"),
        "needing": ("0", ""),
    }
    assert "None of these courses is asked for now." in page.root.words
    assert "No request is open." in page.root.words
    assert "No change was answered like that." in page.root.words
    assert not page.root.all("table")


def test_without_the_colleges_page_no_seat_number_is_made_up(sent):
    TermSection.objects.update(available_capacity=None, registered_count=None)
    page = read(head())
    assert page.figures["short"] == ("–", "no seat numbers yet")
    assert {row[3] for row in page.cells("rqdCourses")} == {"–"}
    assert {tuple(row[-2:]) for row in page.cells("rqdCourseName")} == {("–", "–")}
    pane = page.part("rqdCourse").words
    assert "Asked for by 6 students." in pane
    assert "No seat numbers yet. They come from the portal's page of sections" in pane
    way = page.section_of("rqdWay").words
    assert "A section whose free seats are not known is not counted as full." in way
    assert "The section is full 3" not in way
    # With one number of the two there is still nothing to say.
    TermSection.objects.update(available_capacity=25)
    assert read(vice_dean()).figures["short"] == ("–", "no seat numbers yet")


@pytest.mark.parametrize(
    ("second", "says", "short"),
    [
        (
            (25, 24),
            "Asked for by 3 students. 1 more seat would give everybody the section they want.",
            ("1", "in 1 section, for open requests"),
        ),
        (
            (None, None),
            "Asked for by 3 students. Seats short where the numbers are known: 1.",
            ("1", "in 1 section, for open requests, where the numbers are known"),
        ),
    ],
)
def test_a_course_says_whether_the_seats_are_enough(advisors, second, says, short):
    first = section("CS323", "M1", 25, 24)
    section("CS323", "M2", *second)
    for number, label in enumerate(("M1", "M1", "M2")):
        student(NO + number, advisor="9001")
        send(NO + number, add("CS323", label))
    page = read(head())
    assert page.part("rqdCourse").all("p")[0].words == says
    assert page.figures["short"] == short

    first.registered_count = 23
    first.save()
    page = read(head())
    assert page.part("rqdCourse").all("p")[0].words == (
        "Asked for by 3 students, and the seats there are enough."
        if second[0]
        else "Asked for by 3 students. The seats are enough where the numbers are known."
    )
    assert page.figures["short"] == (
        "0",
        "for open requests" if second[0] else "for open requests, where the numbers are known",
    )


def test_a_section_that_students_only_leave_is_not_asked_for(advisors):
    section("CS323", "M1", 25, 20)
    section("CS323", "M2", None, None)
    student(NO + 1, advisor="9001")
    send(NO + 1, move("CS323", "M2", "M1"))
    page = read(head())
    assert [row[0].split()[0] for row in page.cells("rqdCourseName")] == ["M1"]
    # That its numbers are not known takes nothing from what is said of the others.
    assert page.figures["short"] == ("0", "for open requests")
    assert "Asked for by 1 student, and the seats there are enough." in page.root.words
    assert "Sections that students only want to leave: M2 (1)" in page.root.words


def test_sections_that_students_only_want_to_leave_are_named_with_how_many(sent):
    """The table has those that somebody wants. Without the others more students want another
    section than the table has wanting out."""
    only = "Sections that students only want to leave"
    assert only not in read(head()).root.words
    for label in ("M3", "M10", "M20"):
        section("CS323", label, 25, 20)
    changes = [move("CS323", held, "M2") for held in ("M20", "M3", "M10", "M20")]
    for number, change in enumerate([*changes, drop("CS323", "M10"), drop("CS211", "M1")]):
        student(NO + 30 + number, advisor="9001")
        send(NO + 30 + number, change)
    page = read(head())
    (told,) = [one for one in page.part("rqdCourse").all("p") if one.words.startswith(only)]
    assert [one.words for one in told.all("span")] == ["M10 (2)", "M20 (2)", "M3 (1)"]
    # M1 is wanted too, so it stands in the table: student 3 leaves it.
    wanting_out = {row[0].split()[0]: row[2] for row in page.cells("rqdCourseName")}
    assert wanting_out == {"M1": "1", "M2": "0", "F1": "0"}
    # So does the section of the other course, which two students drop.
    page = read(head(), course="CS211")
    assert only not in page.root.words
    assert [row[:3] for row in page.cells("rqdCourseName")] == [["M1 Tue 08:00–08:50", "1", "2"]]


def test_a_section_without_a_seat_and_one_that_is_closed(sent):
    TermSection.objects.filter(course_key="CS323", section="M2").update(
        available_capacity=0, registered_count=0
    )
    TermSection.objects.filter(course_key="CS323", section="F1").update(closed=True)
    page = read(head())
    assert page.cells("rqdCourseName") == [
        ["M1 Sun 08:00–08:50", "3", "1", "25 of 25", "2"],
        ["M2 Mon 08:00–08:50", "1", "0", "0 of 0", "1"],
        ["F1 Sun 10:00–10:50", "2", "0", "No longer offered"],
    ]
    # A section with no seat at all is a full one.
    assert lengths(page.part("rqdCourse")) == ["100.0", "100.0", "100.0", "25.0", "25.0"]
    # No seat can be added to a section that is gone.
    assert page.figures["short"] == (
        "3",
        "in 2 sections, for open requests, where the numbers are known",
    )
    TermSection.objects.filter(course_key="CS211").update(available_capacity=5, registered_count=1)
    assert read(head()).figures["short"] == ("3", "in 2 sections, for open requests")
    # More than its limit are in it: the bar ends where it ends.
    TermSection.objects.filter(course_key="CS323", section="M1").update(registered_count=30)
    page = read(head())
    assert page.cells("rqdCourseName")[0][3] == "30 of 25"
    assert lengths(page.part("rqdCourse"))[0] == "100.0"


def lengths(part: Part) -> list[str]:
    """How long each bar is, in hundredths."""
    styles = [one.attributes.get("style", "") for one in part.all("i")]
    return [style.removeprefix("--w: ") for style in styles if style.startswith("--w: ")]


def test_only_the_requests_that_wait_longest_are_checked_and_it_is_said(sent, monkeypatch):
    way = read(head()).section_of("rqdWay")
    assert way.all("h3")[0].words == "Of the open requests"
    monkeypatch.setattr(demand, "MOST_CHECKED", 2)
    way = read(head()).section_of("rqdWay")
    assert way.all("h3")[0].words == "Of the open requests, the 2 that have waited longest"
    assert sum(int(one.words.split()[-1]) for one in way.all("ul")[0].all("li")) == 2


def test_only_the_largest_swaps_are_told(advisors):
    for n in range(1, 9):
        section("CS323", f"M{n}", 25, 25)
    number = 0
    for n in (1, 3, 5, 7):
        for held, wanted in ((n, n + 1), (n + 1, n)):
            number += 1
            student(NO + number, advisor="9001")
            send(NO + number, move("CS323", f"M{held}", f"M{wanted}"))
    page = read(head())

    def told(page: Page) -> list[str]:
        tips = page.root.all("ul", _class="rqd-tips")[0].all("li")
        return [one.words.split(":")[0] for one in tips]

    swaps = [f"A swap is possible between M{n} and M{n + 1}" for n in (1, 3, 5, 7)]
    assert told(page) == swaps[:3]
    # The course says how many there are, and a link shows the others.
    assert page.cells("rqdCourses")[0][0].endswith("Swaps possible: 4")
    link = page.part("rqdCourse").links["1 more possible swap"]
    assert link == f"{SUMS}?all=1#rqdCourse"
    all_of_them = read(head(), url=link)
    assert told(all_of_them) == swaps
    assert not [one for one in all_of_them.root.links if "possible swap" in one]


def test_students_who_could_swap_are_told(advisors):
    section("CS323", "M1", 25, 25)
    section("CS323", "M2", 25, 25)
    for number, (held, wanted) in enumerate((("M1", "M2"), ("M2", "M1"), ("M2", "M1"))):
        student(NO + number, advisor="9001")
        send(NO + number, move("CS323", held, wanted))
    page = read(head())
    assert [one.words for one in page.root.all("ul", _class="rqd-tips")[0].all("li")] == [
        "A swap is possible between M1 and M2: 1 student on each side."
    ]
    assert page.cells("rqdCourses")[0][0] == "CS323 CS323 IN THE PLAN Swaps possible: 1"
    # The vice dean reads it beside the course too, and nothing where there is none.
    assert read(vice_dean()).cells("rqdCourses")[0][0].endswith("Swaps possible: 1")
    TimetableRequest.objects.filter(student_id=NO).delete()
    assert read(head()).cells("rqdCourses")[0][0] == "CS323 CS323 IN THE PLAN"


def test_what_is_answered_and_not_finished_has_a_line_of_its_own(sent):
    """Nothing of it is left to register, so it is not ready, whatever the checks say."""
    for number, more in enumerate(
        ({}, {"reopened_at": timezone.now()}, {"reopened_at": timezone.now()}), start=31
    ):
        student(NO + number, advisor="9001")
        send(NO + number, add("CS323", "M2", answer="DONE"), status="IN_REVIEW", **more)
    lines = [one.words for one in read(head()).section_of("rqdWay").all("ul")[0].all("li")]
    assert lines == [
        "Nothing: ready to register 2",
        "The section is full 3",
        "Sent back by the student 2",
        "Marked, not finished yet 1",
        "Waiting for the student's reply 1",
    ]


def test_the_day_of_the_seats_is_told(sent):
    def line(client: Client, **query: str) -> str:
        found = [one.words for one in read(client, **query).root.all("p", _class="rqd-from")]
        return next((one for one in found if one.startswith("Seats:")), "")

    both, women = head(), head("F")
    # Numbers that came with the sections from elsewhere have no day of their own.
    undated = (
        "Seats: the numbers on file here. The day they were read is not recorded, so the portal"
        " may differ."
    )
    assert line(both) == line(women) == undated
    uploaded("M", "2026-12-20T22:30:00+00:00")
    # Midnight in Madinah comes three hours before midnight of the clock of the log.
    assert line(both) == "Seats: the college page uploaded on 2026-12-21 (men)."
    assert line(women) == undated
    # The men's page says nothing of the women's sections.
    TermSection.objects.filter(section="F1").update(registered_count=None)
    assert line(women) == ""
    assert (
        "No seat numbers yet. They come from the portal's page of sections, once it is uploaded."
        in [one.words for one in read(women).root.all("p", _class="rqd-from")]
    )
    TermSection.objects.filter(section="F1").update(registered_count=20)
    uploaded("F", "2026-12-24T09:00:00+00:00")
    assert line(both) == (
        "Seats: the college pages uploaded on 2026-12-21 (men) and 2026-12-24 (women)."
    )
    assert line(women) == "Seats: the college page uploaded on 2026-12-24."
    uploaded("M", "2026-12-24T10:00:00+00:00")
    assert line(both) == "Seats: the college page uploaded on 2026-12-24."
    assert line(vice_dean()) == "Seats: the college page uploaded on 2026-12-24."


@pytest.mark.parametrize("language", ["en", "ar"])
def test_an_account_without_a_programme_is_told_so(settings, sent, language):
    older_roles(settings)
    user = tr.staff_user("no-programme", ROLE_GENERAL_ADVISOR)
    page = read(tr.client_of(user), language)
    assert page.says("rqdUnreachable") == scopy.strings(language)["empty_NO_DEPARTMENTS"]
    assert not page.figures and not page.root.all("table") and "CS323" not in page.html


# ── more rows than there is room for ─────────────────────────────


@pytest.fixture
def many(advisors):
    """Twelve courses of the department and eight of other colleges, nine sections of the first
    course and eleven advisors."""
    for n in range(1, 13):
        section(f"CS{300 + n}", "M1")
    for n in range(1, 9):
        section(f"MATH{100 + n}", "M1")
    for n in range(2, 10):
        section("CS301", f"M{n}")
    for n in range(1, 13):
        advisor = f"80{n:02d}"
        if n < 12:
            person(f"advisor{n:02d}", role("advisor"), advisor_id=advisor)
        student(NO + n, advisor=advisor)
        asked = [add("CS301", f"M{min(n, 9)}"), add(f"MATH{100 + min(n, 8)}", "M1")]
        send(NO + n, *asked, *([add(f"CS{300 + n}", "M1")] if n > 1 else []))


def test_a_long_table_says_how_many_rows_more_there_are(many):
    client = head()
    page = read(client)
    assert len(page.table("rqdCourses")) == pages.MOST_COURSES == 9
    assert len(page.table("rqdCourseName")) == pages.MOST_SECTIONS == 7
    assert len(page.table("rqdAdvisors")) == pages.MOST_ADVISORS == 10
    more = {
        "3 more courses": f"{SUMS}?all=1#rqdCourses",
        "2 more sections": f"{SUMS}?all=1#rqdCourse",
        "2 more advisors": f"{SUMS}?all=1#rqdAdvisors",
        "2 more courses": f"{SUMS}?all=1#rqdOutside",
    }
    assert len(the_others(page)) == pages.MOST_OUTSIDE == 6
    assert more.items() <= page.root.links.items()

    whole_page = read(client, all="1")
    assert len(whole_page.table("rqdCourses")) == 12
    assert len(whole_page.table("rqdCourseName")) == 9
    assert len(whole_page.table("rqdAdvisors")) == 12
    assert len(the_others(whole_page)) == 8
    assert not [words for words in whole_page.root.links if " more " in words]
    # The same numbers, and the other rows open with all of them still there.
    assert whole_page.figures == page.figures
    links = whole_page.section_of("rqdCourses").links
    assert links["CS302"] == f"{SUMS}?course=CS302&all=1#rqdCourse"
    # Each of the links keeps the course that stands open.
    other = read(client, course="CS305")
    assert other.root.links["3 more courses"] == f"{SUMS}?course=CS305&all=1#rqdCourses"
    assert other.root.links["2 more courses"] == f"{SUMS}?course=CS305&all=1#rqdOutside"
    assert other.says("rqdCourseName").startswith("CS305")


def test_the_college_too_says_how_many_rows_more_there_are(many):
    client = vice_dean()
    page = read(client)
    assert len(page.table("rqdCourses")) == pages.MOST_COURSES_OF_ALL == 6
    assert len(page.section_of("rqdOutside").all("li")) == pages.MOST_OUTSIDE == 6
    links = page.root.links
    assert links["6 more courses"] == f"{SUMS}?all=1#rqdCourses"
    assert links["2 more courses"] == f"{SUMS}?all=1#rqdOutside"
    whole_page = read(client, all="1")
    assert len(whole_page.table("rqdCourses")) == 12
    assert len(whole_page.section_of("rqdOutside").all("li")) == 8


# ── every number agrees ──────────────────────────────────────────


def tab_count(page: Page, tab: str = "open") -> int:
    return int(page.says(f"ttrTab-{tab}").split()[-1])


def requests_opened(client: Client, address: str) -> tuple[int, int]:
    """How many requests an address opens: by the number of its tab, and by the list by course,
    whose rows are those of the same requests."""
    page = read(client, url=address)
    current = [
        one.attributes["id"].partition("-")[2] for one in page.root.all("a", aria_current="page")
    ]
    assert current == ["open"] and page.part("ttrFilters") is not None
    shown: set[str] = set()
    link = page.part("ttrView-course").attributes["href"]
    while link:
        by_course = read(client, url=LIST + link)
        shown |= set(re.findall(rf'href="{LIST}(TTR-[\d-]+)/"', by_course.html))
        following = by_course.root.all("a", rel="next")
        link = following[0].attributes["href"] if following else ""
    return tab_count(page), len(shown)


def the_way(page: Page) -> dict[str, int]:
    """The lines of "What stands in the way" of the open requests: where each leads, and its
    number. Each request is counted on one of them."""
    lines = {
        one.all("a")[0].attributes["href"]: int(one.words.split()[-1])
        for one in page.section_of("rqdWay").all("ul")[0].all("li")
    }
    assert sum(lines.values()) == int(page.figures["waiting"][0])
    return lines


def the_others_opened(page: Page) -> dict[str, int]:
    """The courses that others teach: where each leads, and how many ask for it. One that students
    only need leads nowhere."""
    if page.part("rqdOutside") is None:
        return {}
    asking = [
        (row.all("a"), int(row.words.split()[-1]))
        for row in page.section_of("rqdOutside").all("li")
    ]
    assert all(bool(links) is bool(n) for links, n in asking)
    return {links[0].attributes["href"]: n for links, n in asking if links}


READERS = {
    "the-superuser": (),
    "vice-dean": (role("vice_dean", whole()),),
    "vice-dean-men": (role("vice_dean", whole("M")),),
    "head": (role("head", of("CS")),),
    "head-women": (role("head", of("AIDS", "F")),),
    "two-departments": (role("general_advisor", of("IS"), of("CS", "M")),),
}


@pytest.mark.parametrize("who", [*READERS, "older-general-advisor"])
def test_each_number_opens_the_requests_it_counted(settings, advisors, who):
    random_college(len(who), 45, ("9001", "9002", "9003", "9999", ""))
    # What is open for another term is in no number, so it is behind no link either.
    section("CS211", "M9", term=RUNNING, programmes=("CS",))
    for number in range(101, 104):
        student(number, advisor="9001")
        send(number, add("CS211", "M9"), term=RUNNING)
    if who in READERS:
        client = somebody(who, *READERS[who])
    else:
        older_roles(settings)
        client = tr.client_of(tr.staff_user(who, ROLE_GENERAL_ADVISOR, departments="CS,CS2,IS"))
    numbers: dict[str, int] = {}
    first = read(client, all="1")
    departments = first.cells("rqdDepartments")
    if departments:
        assert sum(int(row[1]) for row in departments) == int(first.figures["waiting"][0])
        numbers |= the_others_opened(first)
        numbers |= the_way(first)
    waiting = {row[0]: row[1] for row in departments}
    links = first.section_of("rqdDepartments").links if departments else {"": f"{SUMS}?"}
    for name, address in links.items():
        page = read(client, url=f"{address}&all=1")
        assert page.figures["waiting"][0] == waiting.get(name, page.figures["waiting"][0])
        numbers |= the_way(page)
        numbers |= the_others_opened(page)
        advised = page.table("rqdAdvisors")
        on_them = [int(row.all("td")[0].words) for row in advised]
        assert sum(on_them) == int(page.figures["waiting"][0])
        for row, number in zip(advised, on_them, strict=True):
            # Somebody on whom nothing waits is not a link to an empty list.
            assert bool(row.all("a")) is bool(number)
            numbers.update(dict.fromkeys((one.attributes["href"] for one in row.all("a")), number))
        for row in page.table("rqdCourses"):
            pane = read(client, url=row.all("a")[0].attributes["href"]).part("rqdCourse")
            for label, address_of_list in pane.links.items():
                if label.startswith("Open"):
                    numbers[address_of_list] = int(re.search(r"(\d+) request", label)[1])
    kinds = ["advisor=900", f"advisor={pages.NO_ADVISOR}", "course=", "way=CLEAR"]
    for kind in [*kinds, "way=MARKED"] if departments else kinds:
        assert any(kind in address for address in numbers), kind
    for address, number in numbers.items():
        assert requests_opened(client, address) == (number, number), address


def test_a_page_costs_the_same_for_a_few_requests_and_for_many(advisors):
    """Once the checks are kept: they read each request that changed."""
    readers = [(head(), {}), (vice_dean(), {}), (vice_dean(), {"department": "CS"})]
    asked = []
    for students in (12, 60):
        TimetableRequest.objects.all().delete()
        TermSection.objects.all().delete()
        Student.objects.all().delete()
        CourseNeed.objects.all().delete()
        random_college(7, students, ("9001", "9002", "9003"))
        for client, query in readers:
            read(client, **query)
        for client, query in readers:
            with CaptureQueriesContext(connection) as captured:
                read(client, **query)
            asked.append(len(captured))
    few, many = asked[:3], asked[3:]
    # Two are asked only where somebody finds no section of a course.
    assert max(many) <= 40 and all(b <= a + 2 for a, b in zip(few, many, strict=True)), asked


# ── the two languages ────────────────────────────────────────────


def test_in_arabic_the_whole_page_is_arabic(sent):
    # Every sentence of its own: swaps, a section that is only left, seats short of another
    # college, a request taken back in each row, and answers that wait to be finished.
    TermSection.objects.filter(course_key="MATH101").update(registered_count=40)
    section("CS323", "M3", 25, 25)
    student(NO + 20, "XYZ")
    send(NO + 20, add("CS323", "M1"), status="WITHDRAWN")
    for number, change, more in (
        (31, move("CS323", "M2", "M1"), {}),
        (32, move("CS323", "M3", "M1"), {}),
        (33, add("CS211", "M1", answer="DONE"), {"reopened_at": timezone.now()}),
        (34, add("CS211", "M1", answer="DONE"), {"status": "IN_REVIEW"}),
        (35, move("CS999", "M1", "M2"), {}),
    ):
        student(NO + number, advisor="9002")
        send(NO + number, change, **more)
    for client, query in ((head(), {}), (vice_dean(), {}), (vice_dean(), {"department": "IS"})):
        page = read(client, "ar", **query)
        left = re.sub(r"\b(?:CS|IS|MATH)\d{3}\b|\b[MF]\d\b", "", page.root.words)
        # A course that the plan has no Arabic name for keeps the one it has, and so do people.
        for name in ("IN THE PLAN", "Omar Sami", "Amina Salem", "Faris Saad"):
            left = left.replace(name, "")
        assert not re.search("[A-Za-z]{2}", left), re.findall("[A-Za-z]{2,}", left)
    assert "الخوارزميات" in read(head(), "ar").says("rqdCourseName")
    assert "علوم الحاسب" in read(vice_dean(), "ar").cells("rqdDepartments")[0][0]
    # The same numbers in both languages.
    english, arabic = read(vice_dean()), read(vice_dean(), "ar")
    assert [value for value, _note in english.figures.values()] == [
        value for value, _note in arabic.figures.values()
    ]


@pytest.mark.parametrize("language", ["en", "ar"])
def test_the_length_of_a_bar_is_written_as_a_style_sheet_reads_it(sent, language):
    """Django writes 66.7 as 66,7 on an Arabic page, and a style sheet refuses that."""
    lengths = []
    for client in (head(), vice_dean()):
        found = re.findall(r'style="--w: ?([^";]*)"', read(client, language).html)
        assert found and all(re.fullmatch(r"\d{1,3}(\.\d)?", one) for one in found), found
        assert all(0 <= float(one) <= 100 for one in found)
        lengths += found
    assert "16.7" in lengths and "92.0" in lengths and "100.0" in lengths


@pytest.mark.parametrize("address", [f"{SUMS}?course=CS323", f"{LIST}?tab=open&view=course"])
def test_a_class_time_looks_as_it_does_everywhere(sent, address):
    """One style says where a line of class times may end, and the page loads it."""
    page = read(head(), url=address)
    assert page.root.all("span", class_="wk-nb")
    assert "css/plan-week.css" in page.whole


def test_what_people_and_plans_are_called_is_only_text(advisors):
    AcademicAdvisor.objects.filter(advisor_id="9001").update(full_name="<b>Omar</b> & Sons")
    student(NO + 1, advisor="9001")
    section("CS323", "M1")
    send(NO + 1, add("CS323", "M1", course_name="<script>alert(1)</script>"))
    page = read(head())
    assert "<script>alert" not in page.html and "<b>Omar" not in page.html
    assert page.says("rqdCourseName") == "CS323 <script>alert(1)</script>"
    assert page.cells("rqdAdvisors")[0][0] == "<b>Omar</b> & Sons"


# ── the menu ─────────────────────────────────────────────────────


def menu(client: Client, address: str) -> dict[str, bool]:
    """The lines about requests in the menu beside a page, and whether each is lit."""
    html = client.get(address).content.decode()
    found = re.findall(r'<a class="nav-a nav-link( active)?" href="([^"]+)"', html)
    return {href: bool(lit) for lit, href in found if href in (SUMS, LIST)}


@pytest.mark.parametrize("roles", [False, True], ids=["older-roles", "roles"])
def test_the_menu_leads_whoever_is_in_charge_of_programmes_there(settings, sent, advisors, roles):
    settings.ACCESS_ROLES_ENABLED = roles
    if roles:
        in_charge = head()
        # Somebody who reads and answers nobody has the sums in the place of the list.
        assert menu(vice_dean(), "/profile/") == {SUMS: False}
        assert menu(vice_dean(), SUMS) == menu(vice_dean(), LIST) == {SUMS: True}
        committee = somebody("exams", role("exam_committee", whole()))
    else:
        in_charge = tr.client_of(tr.staff_user("g", ROLE_GENERAL_ADVISOR, departments="CS"))
        committee = tr.client_of(tr.staff_user("e", ROLE_EXAM_COMMITTEE, departments="CS"))
    assert menu(in_charge, "/profile/") == {LIST: False, SUMS: False}
    assert menu(in_charge, SUMS) == {LIST: False, SUMS: True}
    assert menu(in_charge, LIST) == {LIST: True, SUMS: False}
    assert menu(tr.client_of(advisors.omar), "/profile/") == {LIST: False}
    assert menu(committee, "/profile/") == {}
    settings.TIMETABLE_REQUESTS_ENABLED = False
    assert menu(in_charge, "/profile/") == menu(vice_dean(), "/profile/") == {}
