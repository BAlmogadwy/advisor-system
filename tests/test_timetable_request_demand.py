"""What the timetable requests ask for, added up (`timetable_request_demand`).

Every number here is worked out by hand. The sums are also compared with the lists their links
open and with one another, on a college made up at random: two pages may never tell two numbers
for one thing.
"""

from __future__ import annotations

import json
from collections import Counter
from datetime import timedelta
from unittest import mock

import pytest
from django.core.cache import cache
from django.db import connection
from django.db.models import F
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from core.models import AuditLog, Student, TermSection, TimetableRequest, TimetableRequestChange
from core.services import timetable_request as requests
from core.services import timetable_request_checks as checks
from core.services import timetable_request_demand as demand
from core.services.academic_settings import save_defaults
from core.services.real_sections import Term
from core.services.timetable_request_checks import SECTION_FULL as FULL
from core.services.timetable_request_demand import (
    ASKED,
    CLEAR,
    MARKED,
    SENT_BACK,
    UNTIMED,
    Ask,
    Seats,
)
from tests.request_demand_support import (
    PLANNED,
    RUNNING,
    add,
    college,
    drop,
    in_plan,
    move,
    random_college,
    registered,
    section,
    send,
    student,
)

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _here(settings):
    settings.TIME_ZONE = "Asia/Riyadh"
    college()


def the_course(key: str, found: demand.Demand | None = None) -> demand.Course:
    found = found or demand.read()
    return next(one for one in demand.courses(found, found.requests) if one.key == key)


def sections_of(course: demand.Course) -> dict[str, tuple[int, int, int | None]]:
    """Each section: how many want in, how many want out, and the seats short."""
    return {one.label: (one.entering, one.leaving, one.short) for one in course.sections}


# ---------------------------------------------------------------------------
# Which requests, and how long
# ---------------------------------------------------------------------------


def test_who_waits_who_was_answered_and_who_is_kept_apart():
    statuses = ("SUBMITTED", "IN_REVIEW", "NEEDS_INFORMATION", "FORWARDED", "FINISHED", "CLOSED")
    for number, status in enumerate((*statuses, "WITHDRAWN"), start=1):
        student(number)
        send(number, status=status)
    # Of another term: an open one is kept apart, a finished one is history.
    send(1, term=RUNNING)
    send(2, term=RUNNING, status="FINISHED")
    send(3, term=RUNNING, status="WITHDRAWN")

    found = demand.read()

    assert found.term == Term(*PLANNED)
    assert {one.student_id: one.waiting for one in found.requests} == {
        1: True,
        2: True,
        3: True,
        4: True,
        5: False,
        6: False,
    }
    assert [(one.student_id, one.term) for one in found.elsewhere] == [(1, Term(*RUNNING))]
    assert [(one.student_id, one.term) for one in found.withdrawn] == [(7, Term(*PLANNED))]
    sums = demand.tally(found.requests)
    assert (sums.waiting, sums.answered, sums.sent) == (4, 2, 6)


def test_days_are_those_of_the_calendar():
    """Sent at 23:30, read at 00:30: that was yesterday."""
    student(1)
    case = send(1)
    midnight = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)
    TimetableRequest.objects.filter(pk=case.pk).update(created_at=midnight - timedelta(minutes=30))

    def days(now) -> int:
        return demand.read(now).requests[0].days

    assert days(midnight - timedelta(minutes=1)) == 0
    assert days(midnight + timedelta(minutes=30)) == 1
    assert days(midnight + timedelta(days=2, minutes=30)) == 3
    # At 00:30 in Madinah it is still the day before in London, and in the database.
    TimetableRequest.objects.filter(pk=case.pk).update(created_at=midnight + timedelta(minutes=30))
    assert days(midnight + timedelta(hours=1)) == 0
    assert days(midnight + timedelta(days=1)) == 1
    # A clock that is behind makes nobody wait less than no day.
    assert days(midnight - timedelta(minutes=1)) == 0


def test_who_has_waited_long_is_the_same_as_a_number_and_as_a_filter():
    midnight = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)
    for number in range(1, 9):
        student(number)
        case = send(number)
        # Every twelve hours from tomorrow back, a minute after noon and after midnight.
        sent = midnight + timedelta(days=1, hours=-12 * number, minutes=1)
        TimetableRequest.objects.filter(pk=case.pk).update(created_at=sent)
    for now in (midnight, midnight + timedelta(minutes=2), midnight + timedelta(hours=23)):
        counted = {one.student_id for one in demand.read(now).requests if one.days >= 3}
        found = TimetableRequest.objects.filter(demand.long_wait_q(now))
        assert set(found.values_list("student_id", flat=True)) == counted == {7, 8}


def test_final_term_long_waits_and_the_oldest_are_of_those_waiting():
    student(1, final=True)
    student(2)
    student(3, final=True)
    student(4)
    send(1, days=2)
    send(2, days=3)
    send(3, days=9, status="FINISHED")
    send(4, days=5)

    sums = demand.tally(demand.read().requests)

    assert (sums.waiting, sums.final, sums.long, sums.oldest, sums.answered) == (3, 1, 2, 5, 1)
    assert demand.tally([]) == demand.Tally()


def test_the_department_is_that_of_the_programme_and_the_advisor_as_everywhere():
    student(1, "ds2 ", advisor="\t9001 ")
    student(2, "XYZ", side="F")
    student(3, "CYP2")
    for number in (1, 2, 3, 4):  # the fourth has no student row at all
        send(number)

    found = {one.student_id: one for one in demand.read().requests}

    assert {number: one.department for number, one in found.items()} == {
        1: "AIDS",
        2: "",
        3: "CYP",
        4: "",
    }
    assert found[1].advisor_id == "9001"
    assert [found[number].side for number in (1, 2, 4)] == ["M", "F", ""]


# ---------------------------------------------------------------------------
# What is still asked for
# ---------------------------------------------------------------------------


def test_what_is_done_is_no_longer_asked_for_and_what_was_not_possible_is():
    student(1)
    send(
        1,
        add("CS323", "M1", answer="DONE"),
        add("CS211", "M1", answer="NOT_POSSIBLE:FULL"),
        move("CS301", "M1", "M2"),
        drop("CS113", "M1"),
    )

    (request,) = demand.read().requests

    assert [(ask.code, ask.kind, ask.refused) for ask in request.asks] == [
        ("CS211", "ADD", True),
        ("CS301", "CHANGE", False),
        ("CS113", "DROP", False),
    ]


def test_an_answered_request_asks_for_nothing_and_says_what_was_told():
    student(1)
    send(
        1,
        add("CS323", "M1", answer="NOT_POSSIBLE:FULL", told="NOT_POSSIBLE:FULL"),
        add("CS211", "M1", answer="DONE", told="DONE"),
        status="FINISHED",
    )

    found = demand.read()

    assert found.requests[0].asks == ()
    assert demand.courses(found, found.requests) == []
    assert demand.refusals(found.requests) == Counter({"FULL": 1})


@pytest.mark.parametrize(
    ("held", "wanted", "enters", "leaves"),
    [
        ("", "M1", ["M1"], []),
        ("M1", "M2", ["M2"], ["M1"]),
        ("", "M1 + L1", ["M1", "L1"], []),
        # The lecture stays: only the lab needs a seat, and only the old lab gets one back.
        ("M1 + L1", "M1 + L2", ["L2"], ["L1"]),
        ("M1 + L1", "M2 + L2", ["M2", "L2"], ["M1", "L1"]),
        ("M1 + L1", "", [], ["M1", "L1"]),
        # The section held is not on file.
        ("", "M2", ["M2"], []),
    ],
)
def test_a_lecture_with_its_lab_is_two_sections(held, wanted, enters, leaves):
    ask = Ask("CS323", "CS323", "", "", "CHANGE", wanted, held)

    assert ask.enters == tuple(("CS323", label) for label in enters)
    assert ask.leaves == tuple(("CS323", label) for label in leaves)


# ---------------------------------------------------------------------------
# Seats
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("limit", "taken", "entering", "leaving", "short"),
    [
        (23, 23, 5, 2, 3),
        (23, 20, 2, 0, 0),
        (23, 20, 5, 0, 2),
        (23, 20, 5, 2, 0),
        # Over its limit: who leaves first makes up for that.
        (23, 25, 1, 2, 1),
        (23, 25, 1, 3, 0),
        (23, 25, 4, 0, 4),
        (0, 0, 3, 0, 3),
        # Nobody asks to come in, so nothing is short, however full it is.
        (23, 25, 0, 0, 0),
        (None, 20, 5, 0, None),
        (23, None, 5, 0, None),
    ],
)
def test_the_seats_short_of_one_section(limit, taken, entering, leaving, short):
    assert Seats(limit, taken).short(entering, leaving) == short


def test_a_section_nobody_can_enter_is_not_short_of_seats():
    student(1)
    student(2)
    section("CS323", "M1", 20, 20, closed=True)
    send(1, add("CS323", "M1"))
    send(2, add("CS323", "M9"))  # not on file at all

    found = the_course("CS323")

    assert sections_of(found) == {"M1": (1, 0, None), "M9": (1, 0, None)}
    assert [one.seats.offered for one in found.sections] == [False, False]
    assert found.short is None


def test_a_course_is_short_of_what_its_known_sections_are_short_of():
    for number in range(1, 8):
        student(number)
    section("CS323", "M1", 20, 20)
    section("CS323", "M2", 20, 21)
    section("CS323", "M3", 20, None)
    section("CS323", "M4", 20, 5)
    for number, change in enumerate(
        (
            add("CS323", "M1"),
            add("CS323", "M1"),
            move("CS323", "M1", "M2"),
            add("CS323", "M3"),
            add("CS323", "M4"),
            drop("CS323", "M4"),
        ),
        start=1,
    ):
        send(number, change)

    found = the_course("CS323")

    # M1: two in, one out, none free. M2 is one over its limit, and one wants in.
    assert sections_of(found) == {
        "M1": (2, 1, 1),
        "M2": (1, 0, 1),
        "M3": (1, 0, None),
        "M4": (1, 1, 0),
    }
    assert found.short == 2
    assert (found.adding, found.changing, found.students) == (4, 1, 5)


def test_the_seats_are_those_of_the_planned_term_and_of_the_registrar():
    from core.models import TimetableScenario

    student(1)
    section("CS323", "M1", 20, 20, term=RUNNING)
    section("CS323", "M1", 30, 28)
    own = TimetableScenario.objects.create(
        academic_year="1448", term="2", name="A draft", programs=["CS"], gender="M"
    )
    TermSection.objects.create(
        scenario=own,
        course_code="CS",
        course_number="323",
        course_key="CS323",
        section="M1",
        available_capacity=1,
        registered_count=1,
    )
    send(1, add("CS323", "M1"))

    (wanted,) = the_course("CS323").sections

    assert (wanted.seats.limit, wanted.seats.taken) == (30, 28)


# ---------------------------------------------------------------------------
# Courses
# ---------------------------------------------------------------------------


def test_the_most_wanted_course_is_first_and_a_course_only_dropped_is_not_there():
    for number in range(1, 5):
        student(number, final=number == 4)
    send(1, add("CS211", "M1"), add("CS323", "M1"), drop("CS113", "M1"))
    send(2, add("CS323", "M1"), add("CS301", "M1"))
    send(3, add("CS99", "M1"))
    send(4, add("CS285", "M1"), drop("CS323", "M1"))

    found = demand.read()

    # Of the three asked for once, that of the student in their final term comes first.
    assert [
        (one.key, one.students, one.final) for one in demand.courses(found, found.requests)
    ] == [
        ("CS323", 2, 0),
        ("CS285", 1, 1),
        ("CS99", 1, 0),
        ("CS211", 1, 0),
        ("CS301", 1, 0),
    ]
    assert sections_of(the_course("CS323")) == {"M1": (2, 1, None)}


def test_a_course_is_called_as_most_requests_call_it():
    def called(*names: str) -> str:
        TimetableRequest.objects.all().delete()
        for number, name in enumerate(names, start=1):
            send(number, add("CS323", "M1", course_name=name))
        return the_course("CS323").name

    for number in range(1, 5):
        student(number)
    assert called("ALGORITHM DESIGN", "ALGORITHMS", "", "ALGORITHMS") == "ALGORITHMS"
    # As many for the one as for the other: whoever was first, it has the same name.
    assert called("DESIGN", "ALGORITHMS") == called("ALGORITHMS", "DESIGN") == "ALGORITHMS"
    assert called("", "") == ""


def test_who_asks_is_counted_by_department_and_only_among_the_requests_given():
    for number, programme in enumerate(("CS", "CS2", "IS", "AI2", "XYZ"), start=1):
        student(number, programme)
        send(number, add("CS323", "M1"))

    found = demand.read()
    own = [one for one in found.requests if one.department == "CS"]

    assert the_course("CS323").asked_by == {"CS": 2, "IS": 1, "AIDS": 1, "": 1}
    assert [one.students for one in demand.courses(found, own)] == [2]


def test_two_courses_of_one_code_are_two_and_two_spellings_of_one_are_one():
    in_plan("CS111", "PROGRAMMING I", "CS")
    in_plan("CS111", "FUNDAMENTALS OF PROGRAMMING", "IS")
    in_plan("CS113", "PROGRAMMING II", "CS")
    in_plan("CS113", "PROGRAMMING  2", "IS")
    for number, name in enumerate(
        ("PROGRAMMING I", "Fundamentals of Programming", "FUNDAMENTALS OF PROGRAMMING"), start=1
    ):
        student(number)
        send(number, add("CS111", "M1", course_name=name))
    for number, name in ((4, "PROGRAMMING II"), (5, "PROGRAMMING  2")):
        student(number)
        send(number, add("CS113", "M1", course_name=name))

    found = demand.read()

    assert {one.key: one.students for one in demand.courses(found, found.requests)} == {
        "CS111::FUNDAMENTALS_OF_PROGRAMMING": 2,
        "CS111::PROGRAMMING_I": 1,
        "CS113": 2,
    }


@pytest.mark.parametrize(
    ("code", "department"),
    [
        ("CS323", "CS"),
        ("AI331", "AIDS"),
        ("DS342", "AIDS"),
        ("IS482", "IS"),
        ("COE332", "COE"),
        # The programme is written CYP and its courses CYB.
        ("CYB386", "CYP"),
        ("STAT301", ""),
        ("QREX101", ""),
        ("GS111", ""),
        ("CYP101", ""),
        ("ISLM101", ""),
        ("", ""),
    ],
)
def test_which_department_teaches_a_course(code, department):
    assert demand.read().taught_by(code) == department


def test_students_who_could_swap():
    for number in range(1, 12):
        student(number)
    section("CS323", "M1", 20, 20)
    section("CS323", "M2", 20, 20)
    section("CS323", "M3", 20, 20, closed=True)
    section("CS323", "M10", 20, 20)
    moves = [("M2", "M1")] * 3 + [("M1", "M2")] * 2 + [("M10", "M2"), ("M2", "M10")]
    # M3 takes nobody any more, whoever would leave it.
    moves += [("M1", "M3"), ("M3", "M1")]
    for number, (held, wanted) in enumerate(moves, start=1):
        send(number, move("CS323", held, wanted))
    # Somebody whose section is not on file gives nobody a seat, and who is new has none.
    send(10, move("CS323", "", "M2"))
    send(11, add("CS323", "M1"))

    course = the_course("CS323")
    assert course.swaps == ((2, "M1", "M2"), (1, "M2", "M10"))
    assert course.could_swap == 3


def test_a_lecture_and_its_lab_are_the_same_two_in_either_order():
    for label in ("M1", "M2", "M21", "M22"):
        section("CS323", label, 20, 20)
    for number, (held, wanted) in enumerate(
        (("M21 + M1", "M2 + M22"), ("M22 + M2", "M1 + M21")), start=1
    ):
        student(number)
        send(number, move("CS323", held, wanted))

    assert the_course("CS323").swaps == ((1, "M1 + M21", "M2 + M22"),)


# ---------------------------------------------------------------------------
# The same number behind each link
# ---------------------------------------------------------------------------


def people_asking(key: str, *, done: bool = False) -> set[int]:
    cases = TimetableRequest.objects.filter(academic_year=PLANNED[0], term=PLANNED[1])
    cases = cases.exclude(requests.OPEN) if done else cases.filter(requests.OPEN)
    return set(cases.filter(demand.asking_for(key)).values_list("student_id", flat=True))


def test_a_link_opens_the_requests_that_were_counted():
    in_plan("CS111", "PROGRAMMING I", "CS")
    in_plan("CS111", "FUNDAMENTALS OF PROGRAMMING", "IS")
    for number in range(1, 9):
        student(number)
    send(1, add("CS111", "M1", course_name="PROGRAMMING I"))
    send(2, add("CS111", "M1", course_name="FUNDAMENTALS OF PROGRAMMING"))
    send(3, add("CS323", "M1"), add("CS211", "M1", answer="DONE"))
    send(4, move("CS211", "M1", "M2", answer="NOT_POSSIBLE:FULL"))
    send(5, drop("CS323", "M1"))
    send(6, add("CS323", "M1", answer="DONE", told="DONE"), status="FINISHED")
    send(7, drop("CS323", "M1", answer="DONE", told="DONE"), status="FINISHED")
    send(8, add("CS323", "M1"), status="WITHDRAWN")

    assert people_asking("CS323") == {3}
    # Marked done, it is no longer asked for. Marked not possible, it still is.
    assert people_asking("CS211") == {4}
    assert people_asking("CS111::PROGRAMMING_I") == {1}
    assert people_asking("CS111::FUNDAMENTALS_OF_PROGRAMMING") == {2}
    # Without its name, the code is both.
    assert people_asking("CS111") == {1, 2}
    assert people_asking("CS111::NOBODY_KNOWS_IT") == set()
    # Of those that are over, the ones that asked for it at all.
    assert people_asking("CS323", done=True) == {6, 8}


@pytest.mark.parametrize(
    ("typed", "key"),
    [
        ("CS323", "CS323"),
        (" cs 323 ", "CS323"),
        ("CS111::PROGRAMMING_I", "CS111::PROGRAMMING_I"),
        ("cs111::Programming I", "CS111::PROGRAMMING_I"),
        ("CS111::", "CS111"),
        ("", ""),
        (None, ""),
        ("CS\x00323", "CS323"),
        ("A" * 5000, "A" * 200),
    ],
)
def test_a_course_as_an_address_names_it(typed, key):
    assert demand.course_key(typed) == key


def test_every_sum_agrees_with_every_other():
    """A college made up at random, counted here once more by another way."""
    random_college(1448, 80)

    found = demand.read()
    whole = demand.tally(found.requests)
    parts = [
        demand.tally([one for one in found.requests if one.department == home])
        for home in {one.department for one in found.requests}
    ]
    for name in ("waiting", "final", "long", "answered", "sent"):
        assert getattr(whole, name) == sum(getattr(part, name) for part in parts), name
    assert whole.oldest == max(part.oldest for part in parts)
    assert whole.sent == 80

    courses = demand.courses(found, found.requests)
    assert courses
    for course in courses:
        assert course.students == len(people_asking(course.key)), course.key
        assert course.students == sum(course.asked_by.values())
        for wanted in course.sections:
            rows = TimetableRequestChange.objects.filter(
                case__in=TimetableRequest.objects.filter(requests.OPEN), course_code=course.code
            ).exclude(answer="DONE")
            into = [r for r in rows if wanted.label in r.to_section.split(" + ")]
            out = [r for r in rows if wanted.label in r.from_section.split(" + ")]
            assert wanted.entering == len([r for r in into if r not in out])
            assert wanted.leaving == len([r for r in out if r not in into])
    met = demand.in_the_way(found, found.requests)
    assert set(met) == {one.pk for one in found.requests if one.waiting}
    assert len(met) == whole.waiting


def test_the_real_planners_request_is_read_like_these(settings):
    """What `send` writes here has the shape of what a student really sends."""
    from tests import student_planner_support as sp
    from tests.timetable_request_support import sent_request, switch_on

    switch_on(settings)
    sp.build_world()
    case = sent_request("SP211")

    found = demand.read()

    assert [one.pk for one in found.requests] == [case.pk]
    (ask,) = found.requests[0].asks
    assert (ask.code, ask.kind, ask.held) == ("SP211", "ADD", "")
    assert ask.enters == (("SP211", ask.section),)
    assert found.seats_of(ask.enters[0]) == Seats(30, 17)
    assert demand.in_the_way(found, found.requests) == {case.pk: CLEAR}


# ---------------------------------------------------------------------------
# What stands in the way
# ---------------------------------------------------------------------------


def ways() -> dict[str, int]:
    found = demand.read()
    return dict(Counter(demand.in_the_way(found, found.requests).values()))


def test_each_open_request_is_counted_once_by_what_it_meets_first():
    from core.models import Prerequisite

    for number in range(1, 10):
        student(number)
    in_plan("CS301", "SOFTWARE", "CS")
    Prerequisite.objects.create(program="CS", course_code="CS301", prerequisite_course_code="CS211")
    full = section("CS323", "M1", 20, 20, programmes=("CS",))
    # One seat is enough for whoever asks: that others ask for it too is told elsewhere.
    section("CS211", "M1", 30, 29, programmes=("CS",))
    section("CS212", "M1", 30, 10, at=("SUN", "08:10", "09:00"), programmes=("CS",))
    section("CS213", "M1", 30, 10, at=("SUN", "08:30", "09:20"), programmes=("CS",))
    section("CS301", "M1", 30, 10, programmes=("CS",))
    section("CS285", "M1", 30, 10, at=None, programmes=("CS",))
    section("CS286", "M1", 30, 30, at=None, programmes=("CS",))
    assert full.registered_count == full.available_capacity
    registered(9, section("CS222", "M1", 30, 10, programmes=("CS",)))

    send(1, add("CS211", "M1"))
    send(2, add("CS323", "M1"))
    send(3, add("CS212", "M1"), add("CS213", "M1"))
    send(4, add("CS301", "M1"), add("CS323", "M1"))
    send(5, add("CS285", "M1"))
    send(6, add("CS286", "M1"))
    # Whatever else is wrong, the next step is the student's.
    send(7, add("CS323", "M1"), status="NEEDS_INFORMATION")
    send(8, add("CS211", "M1"), status="FINISHED")
    # They registered another course since. The seat they are without is told before that.
    send(9, add("CS323", "M1"))

    assert ways() == {
        CLEAR: 1,
        FULL: 3,
        checks.CLASH: 1,
        checks.PREREQUISITES: 1,
        UNTIMED: 1,
        ASKED: 1,
    }


def test_of_a_request_with_an_answer_to_every_change_nothing_is_left_to_register():
    section("CS211", "M1", 30, 10, programmes=("CS",))
    section("CS323", "M1", 30, 30, programmes=("CS",))
    done, refused = {"answer": "DONE"}, {"answer": "NOT_POSSIBLE:FULL"}
    back = {"reopened_at": timezone.now()}
    asked = {
        # What the advisor marked and has not finished yet, whatever they marked.
        MARKED: [
            ([add("CS211", "M1", **done)], {}),
            ([add("CS211", "M1", **done), add("CS323", "M1", **refused)], {}),
            ([add("CS323", "M1", **refused)], {}),
        ],
        # Its student read the answers, and says that something is not right.
        SENT_BACK: [
            ([add("CS211", "M1", **done)], back),
            ([add("CS323", "M1", **refused)], back),
        ],
        # The question comes first: until it is answered, nothing can be done.
        ASKED: [([add("CS211", "M1", **done)], {"status": "NEEDS_INFORMATION", **back})],
        # One change is left, and it is measured as in any other request.
        CLEAR: [
            ([add("CS323", "M1", **refused), add("CS211", "M1")], {}),
            ([add("CS323", "M1", **done), add("CS211", "M1")], back),
        ],
        FULL: [([add("CS211", "M1", **done), add("CS323", "M1")], back)],
    }
    expected = {}
    for way, cases in asked.items():
        for changes, more in cases:
            number = len(expected) + 1
            student(number)
            case = send(number, *changes, **{"status": "IN_REVIEW", **more})
            expected[case.pk] = way
    # Of one that is over nothing is in the way.
    student(99)
    send(99, add("CS211", "M1", **done), status="FINISHED")
    found = demand.read()

    assert demand.in_the_way(found, found.requests) == expected
    marked = {one.pk for one in found.requests if one.marked}
    assert marked == {pk for pk, way in expected.items() if way in (MARKED, SENT_BACK, ASKED)}


def test_everything_that_was_found_about_a_request_is_kept():
    student(1)
    student(2)
    section("CS323", "M1", 30, 30, at=("SUN", "08:00", "08:50"), programmes=("CS",))
    section("CS211", "M1", 30, 10, at=("SUN", "08:30", "09:20"), programmes=("CS",))
    section("CS285", "M1", 30, 10, at=None, programmes=("CS",))
    first = send(1, add("CS323", "M1"), add("CS211", "M1"), add("CS285", "M1"))
    second = send(2, add("CS285", "M1"))
    found = demand.read()

    told = demand.findings(found, found.requests)

    assert {one.code for one in told[first.pk].problems} == {checks.CLASH, FULL}
    assert told[first.pk].untimed == told[second.pk].untimed == ("CS285",)
    # What is told first is what the request is counted with.
    assert told[first.pk].first == told[first.pk].problems[0].code
    assert (told[second.pk].problems, told[second.pk].first) == ((), UNTIMED)
    assert demand.Finding().first == ""
    assert demand.in_the_way(found, found.requests) == {
        first.pk: told[first.pk].first,
        second.pk: UNTIMED,
    }


def test_a_full_section_that_was_already_refused_is_not_in_the_way():
    student(1)
    section("CS323", "M1", 20, 20, programmes=("CS",))
    section("CS211", "M1", 30, 10, programmes=("CS",))
    send(1, add("CS323", "M1", answer="NOT_POSSIBLE:FULL"), add("CS211", "M1"))

    assert ways() == {CLEAR: 1}


def test_each_request_is_in_the_way_as_the_check_of_it_alone_says():
    """Over requests of every kind, with full, closed and unknown sections among them."""
    random_college(5, 60)
    # Its lectures are the men's, and nobody is registered on the other side.
    Student.objects.update(section="M")
    for change in TimetableRequestChange.objects.exclude(from_section="").select_related("case"):
        held = TermSection.objects.filter(
            course_key=change.course_code, section__in=change.from_section.split(" + ")
        )
        registered(change.case.student_id, *held)
    found = demand.read()
    seen = Counter()
    for one in found.requests:
        if not one.waiting:
            continue
        case = TimetableRequest.objects.get(pk=one.pk)
        problems = checks.check(case).problems
        first = problems[0].code if problems else ""
        (way,) = demand.in_the_way(found, [one]).values()
        seen[way] += 1
        if one.status == "NEEDS_INFORMATION":
            assert way == ASKED
        elif all(change.answer for change in case.changes.all()):
            assert way == MARKED
        else:
            assert way == first or (not first and way in (CLEAR, UNTIMED))
        # By hand: the sections a change still asks for, less those that are left alone.
        wanted = [
            (change.course_code, label)
            for change in case.changes.all()
            if not change.answer and change.kind != "DROP"
            for label in change.to_section.split(" + ")
            if label not in change.from_section.split(" + ")
        ]
        full = {
            (code, label)
            for code, label in wanted
            for row in TermSection.objects.filter(
                course_key=code,
                section=label,
                closed=False,
                registered_count__gte=F("available_capacity"),
            )
        }
        told = {
            (problem.course, label)
            for problem in problems
            if problem.code == FULL
            for label in problem.section.split(" + ")
        }
        assert told == full
    assert seen[FULL] > 5 and seen[ASKED] and seen[MARKED]


def test_the_lab_that_stays_is_not_in_the_way_however_full():
    student(1)
    lecture, lab, _other = (
        section("CS323", label, limit, 20, programmes=("CS",))
        for label, limit in (("M1", 20), ("M21", 20), ("M22", 25))
    )
    registered(1, lecture, lab)
    send(1, move("CS323", "M1 + M21", "M1 + M22"))

    assert ways() == {CLEAR: 1}


def test_whether_the_free_seats_are_known_where_one_is_needed():
    """Then somebody may say that nothing stands in the way."""
    for code, limit in (("CS301", 25), ("CS302", None), ("CS303", None)):
        section(code, "M1", limit, 20, closed=code == "CS303")
        section(code, "M2", 25, 20)
    asked = [
        (False, add("CS301", "M1")),
        (True, add("CS302", "M1")),
        (True, add("CS302", "M1 + M2")),
        (False, add("CS302", "M2")),
        # The seat that is left, or kept, is not needed.
        (False, drop("CS302", "M1")),
        (False, move("CS302", "M1", "M2")),
        (True, move("CS302", "M2", "M1")),
        # Nobody needs a seat any more: the portal has it, or it was refused.
        (False, add("CS302", "M1", answer="DONE")),
        (False, add("CS302", "M1", answer="NOT_POSSIBLE:FULL")),
        # That one is gone is known.
        (False, add("CS303", "M1")),
        (False, add("CS309", "M1")),
    ]
    for number, (_unknown, change) in enumerate(asked, start=1):
        student(number)
        send(number, change)
    student(99)
    send(99, add("CS301", "M1"), term=RUNNING)
    found = demand.read()

    assert [demand.seats_unknown(found, [one]) for one in found.requests] == [
        unknown for unknown, _change in asked
    ]
    assert demand.seats_unknown(found, found.requests)
    assert not demand.seats_unknown(found, [])
    # Of another term's sections nothing is read here.
    assert demand.seats_unknown(found, found.elsewhere)


def test_a_request_is_checked_again_only_when_it_changed_or_after_a_while():
    section("CS211", "M1", 30, 10, programmes=("CS",))
    for number in (1, 2):
        student(number)
        send(number, add("CS211", "M1"))
    real = checks.check_many
    asked: list[int] = []

    def counted(cases):
        cases = list(cases)
        asked.append(len(cases))
        return real(cases)

    section("CS323", "M1", 30, 10, programmes=("CS",))
    student(3)
    send(3, add("CS323", "M1"))
    with mock.patch.object(demand.checks, "check_many", side_effect=counted):
        assert ways() == ways() == {CLEAR: 3}
        assert asked == [3]
        # Every write of the staff's side raises the version.
        TimetableRequest.objects.filter(student_id=1).update(version=1)
        assert ways() == {CLEAR: 3}
        assert asked == [3, 1]
        # A new page of the college is seen at once, by those who ask for one of its sections.
        for now in ({"registered_count": 30}, {"available_capacity": 29}, {"closed": True}):
            TermSection.objects.filter(course_key="CS211").update(**now)
            assert ways() == {checks.SECTION_GONE if "closed" in now else FULL: 2, CLEAR: 1}
            assert asked.pop() == 2
        assert asked == [3, 1]
        with mock.patch.object(demand, "time", return_value=demand.time() + 301):
            assert ways() == {checks.SECTION_GONE: 2, CLEAR: 1}
        assert asked == [3, 1, 3]
        cache.clear()
        assert ways() == {checks.SECTION_GONE: 2, CLEAR: 1}
        assert asked == [3, 1, 3, 3]


def test_only_so_many_are_checked_and_the_oldest_of_them(monkeypatch):
    monkeypatch.setattr(demand, "MOST_CHECKED", 2)
    section("CS211", "M1", 30, 10, programmes=("CS",))
    section("CS323", "M1", 30, 30, programmes=("CS",))
    sent = {}
    for number, (code, days) in enumerate((("CS323", 1), ("CS211", 5), ("CS211", 3)), start=1):
        student(number)
        sent[days] = send(number, add(code, "M1"), days=days).pk

    found = demand.read()

    assert demand.in_the_way(found, found.requests) == {sent[5]: CLEAR, sent[3]: CLEAR}


def test_a_request_for_another_term_is_not_measured_by_the_seats_of_this_one():
    student(1)
    student(2)
    section("CS211", "M1", 30, 30, programmes=("CS",))
    section("CS211", "M1", 30, 10, term=RUNNING, programmes=("CS",))
    other = send(1, add("CS211", "M1"), term=RUNNING).pk
    this = send(2, add("CS211", "M1")).pk

    found = demand.read()

    assert demand.in_the_way(found, found.requests) == {this: FULL}
    assert demand.in_the_way(found, found.elsewhere) == {other: CLEAR}
    # It has seats of its own.
    TermSection.objects.filter(term=RUNNING[1]).update(registered_count=30)
    cache.clear()
    assert demand.in_the_way(found, found.elsewhere) == {other: FULL}


def test_whether_free_seats_are_on_file_is_asked_for_each_side():
    student(1)
    section("CS211", "M1", 30, 30)
    section("CS211", "F1", 30, None)
    section("CS323", "1", None, 20)
    send(1, add("CS211", "M1"), add("CS323", "1"))

    def known() -> list[bool]:
        found = demand.read()
        return [found.seats_known(sides) for sides in ({"M"}, {"F"}, {"M", "F"}, ())]

    assert known() == [True, False, True, False]
    # A section without a letter is of both sides.
    TermSection.objects.filter(course_key="CS323").update(available_capacity=25)
    assert known() == [True, True, True, True]
    TermSection.objects.update(closed=True)
    assert known() == [False, False, False, False]


# ---------------------------------------------------------------------------
# What it costs, and when the seats were read
# ---------------------------------------------------------------------------


def test_reading_costs_the_same_for_one_request_and_for_forty():
    def questions() -> int:
        with CaptureQueriesContext(connection) as asked:
            found = demand.read()
            demand.courses(found, found.requests)
        return len(asked)

    student(1)
    section("CS211", "M1")
    send(1, add("CS211", "M1"))
    one = questions()
    for number in range(2, 41):
        student(number)
        send(number, add("CS211", "M1"), drop("CS323", "M1"))

    assert questions() == one <= 9


def test_nothing_is_written():
    student(1)
    section("CS211", "M1", programmes=("CS",))
    send(1, add("CS211", "M1"))

    with CaptureQueriesContext(connection) as asked:
        found = demand.read()
        demand.in_the_way(found, found.requests)
        demand.seats_uploaded(found.term)

    assert asked.captured_queries
    assert all(one["sql"].lstrip().upper().startswith("SELECT") for one in asked.captured_queries)


def log(side: str, stamp: str, *, term=PLANNED, status="success", **page) -> None:
    details = {"page": {"year": term[0], "term": term[1], "side": side, **page}}
    AuditLog.objects.create(
        ts_utc=stamp,
        action="sections_import.college_page",
        status=status,
        details_json=json.dumps(details),
    )


def test_the_day_each_side_was_uploaded_is_the_last_one_of_this_term():
    assert demand.seats_uploaded(Term(*PLANNED)) == {}

    log("F", "2026-12-20T09:00:00+00:00")
    log("M", "2026-12-20T09:00:00+00:00")
    # 21:30 in London is the next day in Madinah.
    log("M", "2026-12-26T21:30:00+00:00")
    log("M", "2026-12-28T09:00:00+00:00", status="error")
    log("M", "2026-12-28T09:00:00+00:00", term=RUNNING)
    for broken in ("", "[]", '{"page": null}', '{"page": {"year": "1448"}}'):
        AuditLog.objects.create(
            ts_utc="?", action="sections_import.college_page", status="success", details_json=broken
        )

    days = demand.seats_uploaded(Term(*PLANNED))

    assert {side: str(day) for side, day in days.items()} == {"M": "2026-12-27", "F": "2026-12-20"}


def test_the_term_that_is_planned_is_read_each_time():
    student(1)
    send(1, term=RUNNING)
    save_defaults(1448, 1, 1448, 1)
    assert len(demand.read().requests) == 1
    save_defaults(1448, 2, 1448, 1)
    assert demand.read().requests == ()
