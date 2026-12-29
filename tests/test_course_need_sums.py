"""Who needs a course and finds no seat in it, added up (`course_need_sums`, and what
`timetable_request_demand` makes of it).

A made-up college counted by hand; and who gets one of the free seats, beside every way in which
they could be given out."""

from __future__ import annotations

import random
from collections import Counter
from datetime import timedelta
from itertools import product

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from core.models import AuditLog, Course, CourseNeed, StudentCourse, TermSection
from core.services import course_need_sums as sums
from core.services import timetable_request_demand as demand
from core.services.course_need_sums import Needing
from core.services.open_sections import (
    ALL_FULL,
    NO_SECTION,
    SEAT,
    SEATS_FRESH_DAYS,
    SEATS_UNKNOWN,
    Wall,
)
from core.services.timetable_request_demand import Seatless
from tests.request_demand_support import (
    PLANNED,
    RUNNING,
    add,
    college,
    drop,
    in_plan,
    move,
    need,
    section,
    send,
    student,
    uploaded,
)
from tests.timetable_request_support import THURSDAY, moving_clock

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _here(settings, monkeypatch):
    settings.TIME_ZONE = "Asia/Riyadh"
    settings.TIMETABLE_REQUESTS_ENABLED = True
    moving_clock(monkeypatch, at=THURSDAY)
    college()
    for side in "MF":
        uploaded(side, THURSDAY.isoformat())


def counted() -> dict[str, tuple[int, int]]:
    """Each course: for how many no seat is left, and for how many one is."""
    found = demand.read()
    return {
        one.key: (one.needing, one.served)
        for one in demand.courses(found, found.requests, found.needs)
    }


def the_course(key: str) -> demand.Course:
    found = demand.read()
    courses = demand.courses(found, found.requests, found.needs)
    return next(one for one in courses if one.key == key)


def women(first: int, many: int, programme: str = "CS", *, code: str = "CS340") -> None:
    """``many`` of them, the first of whom has needed the course longest."""
    for n in range(many):
        student(first + n, programme, "F")
        need(first + n, code, days=9 - n)


# ── who, and what they meet ──────────────────────────────────────


def test_the_students_of_a_course_by_programme_and_side_and_what_they_meet():
    section("CS340", "F1", 25, 25, programmes=("CS",))
    section("CS340", "M1", 30, 30, programmes=("CS", "IS"))
    section("CS340", "M2", 30, None, programmes=("IS",))
    women(1, 3)
    student(4, "IS", "F", final=True)
    student(5, "CS", "M", final=True)
    student(6, "CS", "M")
    student(7, "IS", "M")
    for sid in range(4, 8):
        need(sid, "CS340", name="OPERATING SYSTEMS")

    course = the_course("CS340")

    assert course.seatless == (
        Seatless("CS", "F", ALL_FULL, 3, 0),
        Seatless("CS", "M", ALL_FULL, 2, 1),
        # Of women there is no section for this programme.
        Seatless("IS", "F", NO_SECTION, 1, 1),
        Seatless("IS", "M", SEATS_UNKNOWN, 1, 0),
    )
    assert (course.needing, course.served) == (7, 0)
    # Nobody asks for it in a request, and its name is the one most of them know it by.
    assert (course.students, course.sections, course.swaps, course.short) == (0, (), (), None)
    assert (course.code, course.name, course.department) == ("CS340", "OPERATING SYSTEMS", "CS")
    assert (course.asked_by, course.final) == ({}, 0)


def test_what_is_known_of_one_student():
    section("CS340", "F1", 25, 25, programmes=("CS",))
    student(1, "cs ", "F", final=True)
    need(1, "CS340")
    assert demand.read().needs == (
        Needing(1, "CS340", "CS340", "CS340 IN THE PLAN", "", "CS", "F", True, ALL_FULL, False),
    )


def test_whoever_asks_for_it_in_an_open_request_is_counted_there_alone():
    section("CS340", "M1", 30, 30, programmes=("CS",))
    for sid in (1, 2, 3, 4):
        student(sid)
        need(sid, "CS340", days=3)
    send(1, add("CS340", "M1"))
    # Taken back it asks for nothing, and answered so it leaves the student without a seat.
    send(2, add("CS340", "M1"), status="WITHDRAWN")
    refused = {"answer": "NOT_POSSIBLE:FULL", "told": "NOT_POSSIBLE:FULL"}
    send(3, add("CS340", "M1", **refused), status="FINISHED")

    course = the_course("CS340")
    assert (course.students, course.needing) == (1, 3)
    # Without their own word too: the answer says it.
    CourseNeed.objects.all().delete()
    course = the_course("CS340")
    assert (course.students, course.needing) == (1, 1)


def test_what_was_passed_since_is_not_counted():
    section("CS340", "M1", 30, 30, programmes=("CS",))
    student(1)
    need(1, "CS340")
    course, _made = Course.objects.get_or_create(course_code="CS340")
    assert counted() == {"CS340": (1, 0)}
    StudentCourse.objects.create(student_id=1, course=course, status=StudentCourse.Status.PASSED)
    assert counted() == {}


def test_a_student_whose_record_does_not_say_enough_is_not_counted():
    """Nobody can say then which sections are open to them."""
    section("CS340", "M1", 30, 30, programmes=("CS",))
    student(1, "")
    student(2, "CS", "")
    for sid in (1, 2, 3):
        need(sid, "CS340")
    assert demand.read().needs == ()


def test_before_the_sections_of_the_term_are_here_nobody_is_without_one():
    section("CS340", "M1", 30, 30, term=RUNNING, programmes=("CS",))
    student(1)
    student(2, side="F")
    need(1, "CS340")
    need(2, "CS340")
    assert demand.read().needs == ()
    # Those of the men came first.
    section("CS211", "M1", programmes=("CS",))
    assert counted() == {"CS340": (1, 0)}


# ── who gets a free seat ─────────────────────────────────────────


def test_a_free_seat_does_not_hide_the_others():
    section("CS340", "F1", 25, 25, programmes=("CS",))
    free = section("CS340", "F2", 25, 23, programmes=("CS",))
    women(1, 5)
    assert counted() == {"CS340": (3, 2)}
    # For those who needed it longest.
    assert {one.student_id for one in demand.read().needs if one.seat} == {1, 2}
    # The others meet a section with a free seat and not enough of them.
    assert the_course("CS340").seatless == (Seatless("CS", "F", SEAT, 3, 0),)

    TermSection.objects.filter(pk=free.pk).update(registered_count=20)
    # Enough for everybody: nobody is without a seat, and the course is not there at all.
    assert counted() == {}
    assert len(demand.read().needs) == 5


def test_who_needed_a_course_longest_is_asked_course_by_course():
    section("CS211", "M1", 30, 30, programmes=("CS",))
    section("CS340", "M1", 30, 29, programmes=("CS",))
    student(1)
    student(2)
    need(1, "CS211", days=9)
    need(2, "CS340", days=5)
    need(1, "CS340", days=2)
    assert [one.student_id for one in demand.read().needs if one.seat] == [2]


def test_whoever_was_told_that_it_is_full_keeps_their_place():
    section("CS340", "M1", 30, 29, programmes=("CS",))
    for sid in (1, 2, 3):
        student(sid)
    need(1, "CS340", days=9)
    need(2, "CS340", days=5)
    refused = {"answer": "NOT_POSSIBLE:FULL", "told": "NOT_POSSIBLE:FULL"}
    for sid, days in ((3, 7), (1, 2)):
        send(sid, add("CS340", "M1", **refused), status="FINISHED", days=days)
    found = demand.read().needs
    assert [(one.student_id, one.seat) for one in found] == [(1, True), (3, False), (2, False)]


def test_whoever_asks_in_a_request_has_the_seat_first():
    section("CS340", "F1", 25, 25, programmes=("CS",))
    section("CS340", "F2", 25, 23, programmes=("CS",))
    women(1, 3)
    for sid in (11, 12, 13):
        student(sid, side="F")
    send(11, add("CS340", "F2"))
    assert counted() == {"CS340": (2, 1)}
    send(12, add("CS340", "F2"))
    send(13, add("CS340", "F2"))
    assert counted() == {"CS340": (3, 0)}


def test_a_seat_that_somebody_wants_to_leave_is_not_free_yet():
    section("CS340", "F1", 25, 25, programmes=("CS",))
    section("CS340", "F2", 25, 24, programmes=("CS",))
    women(1, 3)
    for sid in (11, 12, 13):
        student(sid, side="F")
    # Nobody has left it so far, and those who are told so find it full.
    send(11, drop("CS340", "F1"))
    assert counted() == {"CS340": (2, 1)}
    # More of them leave the other one than come: there is the one seat all the same.
    send(12, drop("CS340", "F2"))
    assert counted() == {"CS340": (2, 1)}
    # Whoever would enter it has the free seat first. The one that is left is not free before.
    send(13, move("CS340", "F1", "F2"))
    assert counted() == {"CS340": (3, 0)}


def test_the_seats_are_those_that_count_for_the_students():
    """The numbers on file are read by staff at any age, and by students for a few days."""
    section("CS340", "F1", 25, 20, programmes=("CS",))
    section("CS340", "M1", 25, 20, programmes=("CS",))
    student(1, side="F")
    student(2)
    need(1, "CS340")
    need(2, "CS340")
    assert counted() == {}
    AuditLog.objects.all().delete()
    uploaded("M", THURSDAY.isoformat())
    uploaded("F", (THURSDAY - timedelta(days=SEATS_FRESH_DAYS + 1)).isoformat())
    assert the_course("CS340").seatless == (Seatless("CS", "F", SEATS_UNKNOWN, 1, 0),)


@pytest.mark.parametrize("seed", range(60))
def test_as_many_get_a_seat_as_can_and_the_first_of_them_first(seed):
    """Beside every way to give the seats out: of the first one, two, three … who need the course
    never could more have one."""
    dice = random.Random(seed)
    labels = ("F1", "F2", "F3")[: dice.randint(1, 3)]
    free = {label: dice.randint(1, 2) for label in labels}
    entering = {("CS340", label): dice.randint(0, 2) for label in labels}
    looking = [
        Wall(SEAT, tuple((label, free[label]) for label in labels if dice.random() < 0.6))
        for _ in range(dice.randint(1, 5))
    ]

    served = sums._first_served(looking, "CS340", entering)

    left = {label: n - entering["CS340", label] for label, n in free.items()}

    def most(among: int) -> int:
        ways = product(*([None, *(label for label, _n in one.free)] for one in looking[:among]))
        return max(
            sum(label is not None for label in way)
            for way in ways
            if all(n <= left[label] for label, n in Counter(way).items() if label is not None)
        )

    for among in range(1, len(looking) + 1):
        assert len([who for who in served if who < among]) == most(among), (among, looking, left)


# ── course by course ─────────────────────────────────────────────


def test_the_most_wanted_is_first_by_who_asks_and_who_finds_no_seat():
    for code in ("CS201", "CS202", "CS203", "CS204"):
        section(code, "M1", 30, 30, programmes=("CS",))
    for sid in range(1, 13):
        student(sid, final=sid > 9)
    for sid in (1, 2, 3):
        send(sid, add("CS201", "M1"))
    for sid in (4, 5, 6, 7):
        need(sid, "CS202")
    send(8, add("CS203", "M1"))
    for sid in (9, 10):
        need(sid, "CS203")
    # As many as the others, and one of them in their final term.
    for sid in (1, 2, 11):
        need(sid, "CS204")
    found = demand.read()
    ranked = demand.courses(found, found.requests, found.needs)
    assert [(one.key, one.students, one.needing) for one in ranked] == [
        ("CS202", 0, 4),
        ("CS203", 1, 2),
        ("CS204", 0, 3),
        ("CS201", 3, 0),
    ]
    # Without them it is what the requests ask for alone.
    alone = demand.courses(found, found.requests)
    assert [one.key for one in alone] == ["CS201", "CS203"]


def test_a_course_that_others_only_want_to_drop_is_there_for_whoever_needs_it():
    section("CS340", "M1", 30, 30, programmes=("CS",))
    student(1)
    student(2)
    send(1, drop("CS340", "M1", course_name="CALLED OTHERWISE"))
    assert counted() == {}
    need(2, "CS340")
    course = the_course("CS340")
    assert (course.students, course.needing, course.name) == (0, 1, "CS340 IN THE PLAN")
    assert [(one.label, one.entering, one.leaving) for one in course.sections] == [("M1", 0, 1)]


def test_two_courses_of_one_code_are_two():
    in_plan("CS111", "PROGRAMMING I", "CS")
    in_plan("CS111", "FUNDAMENTALS OF PROGRAMMING", "IS")
    section("CS111", "M1", 30, 30, programmes=("CS", "IS"))
    for sid, programme, name in (
        (1, "CS", "PROGRAMMING I"),
        (2, "IS", "FUNDAMENTALS OF PROGRAMMING"),
        (3, "CS", "Programming I"),
    ):
        student(sid, programme)
        need(sid, "CS111", name=name)
    send(1, drop("CS211", "M1"))
    assert counted() == {
        "CS111::PROGRAMMING_I": (2, 0),
        "CS111::FUNDAMENTALS_OF_PROGRAMMING": (1, 0),
    }


def test_the_seats_of_a_needed_course_are_read_too():
    """So the page says from which day they are, also where nobody has sent a request."""
    section("CS340", "M1", 30, 30, programmes=("CS",))
    student(1)
    need(1, "CS340")
    found = demand.read()
    assert found.requests == () and found.seats == {("CS340", "M1"): demand.Seats(30, 30)}
    assert found.seats_known(["M"]) and not found.seats_known(["F"])


def test_reading_costs_the_same_for_one_who_needs_a_course_and_for_many():
    def questions() -> int:
        with CaptureQueriesContext(connection) as asked:
            demand.read()
        return len(asked)

    codes = ("CS340", "CS341", "CS111", "IS301", "MATH101")
    in_plan("CS111", "PROGRAMMING I", "CS")
    in_plan("CS111", "FUNDAMENTALS OF PROGRAMMING", "IS")
    for code in codes[:-1]:
        section(code, "M1", 30, 30, programmes=("CS", "IS"))
        section(code, "F1", 30, 29, programmes=("CS", "IS"))
    student(1)
    need(1, "MATH101")
    need(1, "CS111")
    one = questions()
    for sid in range(2, 42):
        student(sid, "CS" if sid % 3 else "IS", "M" if sid % 2 else "F")
        need(sid, codes[sid % 5])
    assert len(demand.read().needs) == 42
    assert questions() <= one + 1 and one <= 26


def test_a_need_of_another_term_is_not_of_this_one():
    section("CS340", "M1", 30, 30, programmes=("CS",))
    student(1)
    need(1, "CS340")
    CourseNeed.objects.update(academic_year=RUNNING[0], term=RUNNING[1])
    assert demand.read().needs == ()
    CourseNeed.objects.update(academic_year=PLANNED[0], term=PLANNED[1])
    assert len(demand.read().needs) == 1
