"""A student says that they need a course and find no seat in it: when that is taken, what of it
stands later, and what ends it.

The made-up plan of `student_planner_support`: SP213 has no section, SP211 has M1 and M2, and the
student is registered in SP201, SP202 and SP203, whose term is running and being planned. What
the pages make of it is in `test_course_need_pages`."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from core.models import (
    CourseNeed,
    Student,
    StudentCourse,
    StudentTermSection,
    TermSection,
    TermSectionMeeting,
    TimetableRequest,
)
from core.services import course_needs, registration_day
from core.services import timetable_request as requests
from core.services import timetable_request_staff as staff_service
from core.services.course_needs import Need, NeedRefused, say, standing, take_back
from core.services.real_sections import Term
from tests import student_planner_support as sp
from tests import timetable_request_support as tr

pytestmark = pytest.mark.django_db
TERM = Term(sp.YEAR, sp.TERM)


@pytest.fixture(autouse=True)
def _switches(settings, monkeypatch):
    tr.switch_on(settings)
    tr.moving_clock(monkeypatch, at=tr.THURSDAY)


@pytest.fixture
def world():
    return sp.build_world()


@pytest.fixture
def people(world):
    return tr.make_people()


def needed(sid: int = sp.SID) -> dict[str, Need]:
    """What stands of one student, asked alone and asked with everybody: always the same."""
    alone = standing(TERM, sid).get(sid, {})
    assert standing(TERM).get(sid, {}) == alone
    return alone


def full(world, *labels: str, code: str = "SP211") -> None:
    """Those sections are full by numbers that count."""
    sp.upload_seats()
    for label in labels:
        sp.seats(world.sections[code, label], 30, 30)


def refusal(code: str, sid: int = sp.SID) -> str:
    """Why the word was not taken. Nothing is left of it."""
    before = list(CourseNeed.objects.values())
    with pytest.raises(NeedRefused) as refused:
        say(sid, code)
    assert list(CourseNeed.objects.values()) == before
    assert refused.value.status == 409
    return refused.value.code


# ── saying it ────────────────────────────────────────────────────────────────


def test_a_course_without_a_section_can_be_needed(world):
    before = timezone.now()
    say(sp.SID, "sp 213")

    need = needed()["SP213"]
    # The university writes a course's Arabic name on its sections, and it has none.
    assert (need.code, need.name, need.name_ar) == ("SP213", "ETHICS", "")
    assert (need.wall, need.reference) == ("NO_SECTION", "")
    assert before < need.since < timezone.now()
    assert needed(sp.OTHER_SID) == {}


def test_a_course_whose_sections_are_all_full_can_be_needed(world):
    full(world, "M1", "M2")
    say(sp.SID, "SP211")
    need = needed()["SP211"]
    assert (need.wall, need.name, need.name_ar) == (
        "ALL_FULL",
        *sp.COURSES["SP211"][:2],
    )


def test_a_closed_section_is_none(world):
    TermSection.objects.filter(pk=world.sections["SP212", "M1"].pk).update(closed=True)
    say(sp.SID, "SP212")
    assert needed()["SP212"].wall == "NO_SECTION"


def test_where_nobody_here_knows_of_a_seat_the_student_is_believed(world):
    say(sp.SID, "SP211")
    assert needed()["SP211"].wall == "SEATS_UNKNOWN"


def test_a_course_of_the_expected_timetable_can_be_needed():
    """Expecting it is no seat."""
    world = sp.build_world(source=sp.FORECAST)
    full(world, "M1", code="SP201")
    say(sp.SID, "SP201")
    assert list(needed()) == ["SP201"]


def test_an_elective_that_the_department_named_can_be_needed(world):
    sp.name_elective("EL900", name="LOGIC")
    say(sp.SID, "EL900")
    assert needed()["EL900"].name == "LOGIC"


def test_an_elective_that_is_one_course_can_be_needed(world):
    sp.add_course("SPU1", hours=2, kind="Elective")
    say(sp.SID, "SPU1")
    assert list(needed()) == ["SPU1"]


def test_said_twice_it_was_said_once(world):
    say(sp.SID, "SP213")
    first = needed()
    say(sp.SID, "SP213")
    assert needed() == first and CourseNeed.objects.count() == 1


# ── when it is not taken ─────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "code",
    [
        "SP201",  # registered for this term
        "SP101",  # passed
        "SP301",  # needs SP201, which is not passed yet
        "SP401",  # needs 24 hours
        "SPE1",  # an elective nobody has named: no course
        "ZZ999",  # no course of theirs
        "",
    ],
)
def test_a_course_they_could_not_plan_now_is_not_one_they_find_no_seat_in(world, code):
    full(world, "M1", code="SP201")
    assert refusal(code) == "NOT_THIS_COURSE"


def test_a_course_they_are_taking_now_is_not_needed(world):
    sp.record("SP212", "studying")
    assert refusal("SP212") == "NOT_THIS_COURSE"


@pytest.mark.parametrize("kind", ["University Elective", "Free Elective"])
def test_a_row_of_the_plan_that_any_of_several_courses_fills_is_no_course(world, kind):
    """That there is no section of GSE1 says nothing of a seat: GS303 fills it too."""
    sp.add_course("SPU1", hours=2, kind=kind)
    assert refusal("SPU1") == "ANY_OF_SEVERAL"
    section = sp.add_section("SPU1", "M1", sp.MON_WED_13)
    assert refusal("SPU1") == "ANY_OF_SEVERAL"
    sp.upload_seats()
    assert refusal("SPU1") == "SEAT_FREE"
    sp.seats(section, 30, 30)
    assert refusal("SPU1") == "ANY_OF_SEVERAL"
    registration_day.set_day(TERM, timezone.localdate() - timedelta(days=1))
    assert refusal("SPU1") == "TOO_LATE"


@pytest.mark.parametrize("missing", ["program", "section"])
def test_nothing_is_taken_from_a_student_whose_record_does_not_say_enough(world, missing):
    Student.objects.filter(student_id=sp.SID).update(**{missing: ""})
    assert refusal("SP213") == refusal("SP213", sid=4999999) == "NOT_THIS_COURSE"


def test_with_a_free_seat_there_is_nothing_to_say(world):
    full(world, "M1")
    assert refusal("SP211") == "SEAT_FREE"
    # The numbers no longer count, so nobody knows of a seat any more.
    sp.upload_seats()
    sp.seats(world.sections["SP211", "M2"], 30, 30)
    say(sp.SID, "SP211")


def test_before_the_sections_of_the_term_are_here_nobody_is_without_one(world):
    TermSectionMeeting.objects.all().delete()
    assert refusal("SP213") == "NOT_PUBLISHED"


def test_what_the_open_request_asks_for_is_asked_for_there(people):
    tr.sent_request("SP211", drop=["SP203"])
    assert refusal("SP211") == "ASKED_FOR"
    say(sp.SID, "SP213")


@pytest.mark.parametrize(
    "switches",
    [
        {"TIMETABLE_REQUESTS_ENABLED": False},
        {"TIMETABLE_REQUESTS_ACCEPTING": False},
        {"TIMETABLE_REQUESTS_PROGRAMMES": ("CS",)},
    ],
)
def test_only_where_requests_are_taken(world, settings, switches):
    tr.switch_on(settings, **switches)
    assert refusal("SP213") == "CLOSED"


def test_after_the_last_day_to_register_nothing_is_said_but_can_be_taken_back(world):
    say(sp.SID, "SP213")
    registration_day.set_day(TERM, timezone.localdate() - timedelta(days=1))
    assert refusal("SP211") == "TOO_LATE"
    assert list(needed()) == ["SP213"]
    take_back(sp.SID, "SP213")
    assert needed() == {}


def test_there_is_a_most_at_one_time(world, monkeypatch):
    monkeypatch.setattr(course_needs, "MOST_AT_ONCE", 2)
    say(sp.SID, "SP213")
    say(sp.SID, "SP211")
    assert refusal("SP212") == "TOO_MANY"
    # Said already, it is no more than before; and taken back, it leaves its place to another.
    say(sp.SID, "SP211")
    take_back(sp.SID, "SP213")
    say(sp.SID, "SP212")
    assert list(needed()) == ["SP211", "SP212"]
    # Everybody has their own.
    say(sp.OTHER_SID, "SP213")


# ── taking it back ───────────────────────────────────────────────────────────


def test_taken_back_and_said_again(world):
    say(sp.SID, "SP213")
    first = needed()["SP213"].since
    take_back(sp.SID, "SP 213")
    assert needed() == {}
    say(sp.SID, "SP213")
    assert needed()["SP213"].since > first
    assert CourseNeed.objects.count() == 1


def test_there_is_nothing_to_take_back_of_what_was_not_said(world):
    say(sp.OTHER_SID, "SP213")
    take_back(sp.SID, "SP213")
    take_back(sp.SID, "ZZ999")
    assert CourseNeed.objects.count() == 1 and list(needed(sp.OTHER_SID)) == ["SP213"]


# ── what an answer to a request says ─────────────────────────────────────────


def answered(people, answer: str, *, code: str = "SP211", **more) -> TimetableRequest:
    case = tr.sent_request(code, **more)
    tr.finish(case, people.advisor, message="See the portal.", **{code: answer})
    return case


def test_who_was_told_that_the_section_is_full_needs_the_course_still(people, monkeypatch):
    case = answered(people, "NOT_POSSIBLE:FULL")
    need = needed()["SP211"]
    assert (need.reference, need.wall, need.since) == (case.reference, "", case.finished_at)
    assert (need.name, need.name_ar) == sp.COURSES["SP211"][:2]
    assert CourseNeed.objects.count() == 0

    # Saying it once more changes nothing, and it does not count among those they said.
    say(sp.SID, "SP211")
    assert CourseNeed.objects.count() == 0
    monkeypatch.setattr(course_needs, "MOST_AT_ONCE", 1)
    say(sp.SID, "SP213")
    assert refusal("SP212") == "TOO_MANY"

    # That the answer is clear to them does not give them a seat.
    requests.confirm(student_id=sp.SID, reference=case.reference, version=case.version)
    case.refresh_from_db()
    assert case.status == "CLOSED" and list(needed()) == ["SP211", "SP213"]
    # It was about this term.
    TimetableRequest.objects.update(term="2")
    assert list(needed()) == ["SP213"]
    assert list(standing(Term(sp.YEAR, "2"))[sp.SID]) == ["SP211"]


@pytest.mark.parametrize(
    "answer", ["DONE", "NOT_POSSIBLE:PORTAL_REFUSED", "NOT_POSSIBLE:LATER", "NOT_POSSIBLE:OTHER"]
)
def test_another_answer_says_nothing_of_a_seat(people, answer):
    answered(people, answer)
    assert needed() == {}


def test_told_so_of_a_row_that_other_courses_fill_too_they_need_no_course(people):
    sp.add_course("SPU1", hours=2, kind="University Elective")
    sp.add_section("SPU1", "M1", sp.MON_WED_13)
    answered(people, "NOT_POSSIBLE:FULL", code="SPU1")
    assert needed() == {}


def test_who_may_not_change_their_section_has_a_seat_in_the_course(people):
    case = tr.sent_request("SP212", any_section=["SP202"])
    kinds = dict(case.changes.values_list("course_code", "kind"))
    assert kinds == {"SP202": "CHANGE", "SP212": "ADD"}
    tr.finish(case, people.advisor, SP202="NOT_POSSIBLE:FULL", SP212="NOT_POSSIBLE:FULL")
    assert list(needed()) == ["SP212"]
    # Having left that section since changes nothing: the answer was not about the course.
    StudentTermSection.objects.filter(term_section__course_key="SP202").delete()
    StudentCourse.objects.filter(course__course_code="SP202").delete()
    assert list(needed()) == ["SP212"]


def test_an_answer_not_finished_yet_is_told_to_nobody(people):
    case = tr.sent_request("SP211")
    staff_service.save(
        tr.staff(people.advisor),
        case.reference,
        version=case.version,
        marks=tr.marks(case, SP211="NOT_POSSIBLE:FULL"),
    )
    assert needed() == {}


def test_what_an_answer_says_can_be_taken_back_too(people):
    answered(people, "NOT_POSSIBLE:FULL")
    take_back(sp.SID, "SP211")
    assert needed() == {}
    # Told so once more, they need it once more.
    case = answered(people, "NOT_POSSIBLE:FULL")
    assert needed()["SP211"].reference == case.reference
    # And after that they can say it themselves, which is the later word.
    take_back(sp.SID, "SP211")
    say(sp.SID, "SP211")
    assert needed()["SP211"].reference == ""


def test_the_last_answer_about_a_course_decides(people):
    say(sp.SID, "SP211")
    answered(people, "NOT_POSSIBLE:LATER")
    # A refusal for another reason leaves the word of the student as it is.
    assert needed()["SP211"].reference == ""
    case = answered(people, "NOT_POSSIBLE:FULL")
    assert needed()["SP211"].reference == case.reference
    answered(people, "NOT_POSSIBLE:OTHER")
    assert needed()["SP211"].reference == ""
    answered(people, "DONE")
    assert needed() == {}
    say(sp.SID, "SP211")
    assert needed()["SP211"].reference == ""


def test_a_course_is_needed_since_the_first_of_what_was_said_of_it(people):
    """Whoever has needed it longest gets a free seat first: asking for it costs them nothing."""
    say(sp.SID, "SP211")
    first = needed()["SP211"].since
    for _ in range(2):
        case = answered(people, "NOT_POSSIBLE:FULL")
        need = needed()["SP211"]
        assert (need.since, need.reference) == (first, case.reference)
    answered(people, "NOT_POSSIBLE:OTHER")
    assert needed()["SP211"].since == first
    # Taken back, it is over.
    take_back(sp.SID, "SP211")
    again = answered(people, "NOT_POSSIBLE:FULL")
    assert needed()["SP211"].since == again.finished_at > first


@pytest.mark.parametrize("between", ["DONE", "NOT_POSSIBLE:OTHER"])
def test_answers_that_it_is_full_count_from_the_first_with_no_other_between(people, between):
    first = answered(people, "NOT_POSSIBLE:FULL")
    answered(people, "NOT_POSSIBLE:FULL")
    assert needed()["SP211"].since == first.finished_at
    answered(people, between)
    assert needed() == {}
    last = answered(people, "NOT_POSSIBLE:FULL")
    assert needed()["SP211"].since == last.finished_at > first.finished_at


def test_a_seat_ends_what_was_said_before_it(people):
    say(sp.SID, "SP211")
    first = needed()["SP211"].since
    answered(people, "DONE")
    answered(people, "NOT_POSSIBLE:OTHER")
    assert needed() == {}
    last = answered(people, "NOT_POSSIBLE:FULL")
    assert needed()["SP211"].since == last.finished_at > first


def test_while_a_request_is_answered_again_it_is_the_request_that_asks(people):
    case = answered(people, "NOT_POSSIBLE:FULL")
    staff_service.change_answers(tr.staff(people.advisor), case.reference, version=case.version)
    assert needed() == {}
    tr.finish(case, people.advisor, SP211="NOT_POSSIBLE:FULL")
    assert list(needed()) == ["SP211"]


def test_an_open_request_counts_for_the_course_alone(people):
    say(sp.SID, "SP211")
    case = tr.sent_request("SP211")
    assert needed() == {}
    requests.withdraw(student_id=sp.SID, reference=case.reference)
    assert list(needed()) == ["SP211"]
    # One that gives up a course does not ask for it. Out of it, they may need it again.
    tr.sent_request("SP212", any_section=["SP202"], drop=["SP203"])
    assert list(needed()) == ["SP211"]
    StudentTermSection.objects.filter(term_section__course_key="SP203").delete()
    StudentCourse.objects.filter(course__course_code="SP203").delete()
    say(sp.SID, "SP203")
    assert list(needed()) == ["SP211", "SP203"]


# ── what ends it ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize("status", ["passed", "studying"])
def test_a_course_that_is_passed_or_being_taken_is_not_needed(world, status):
    say(sp.SID, "SP213")
    say(sp.OTHER_SID, "SP213")
    sp.record("SP213", status)
    assert needed() == {}
    # Failed or dropped since, it is needed again: nobody took the word back.
    StudentCourse.objects.filter(student_id=sp.SID, course__course_code="SP213").update(
        status="failed"
    )
    assert list(needed()) == ["SP213"] == list(needed(sp.OTHER_SID))


def test_a_course_with_a_seat_in_it_is_not_needed(world):
    say(sp.SID, "SP211")
    # Expecting it is no seat, and neither is another student's.
    sp.hold(world.sections["SP211", "M1"], source=sp.FORECAST)
    sp.hold(world.sections["SP211", "M2"], sid=sp.OTHER_SID)
    assert list(needed()) == ["SP211"]
    sp.hold(world.sections["SP211", "M2"])
    assert needed() == {}
    StudentTermSection.objects.filter(student_id=sp.SID, source=sp.REGISTERED).delete()
    assert list(needed()) == ["SP211"]


def test_each_term_has_its_own(world):
    say(sp.SID, "SP213")
    CourseNeed.objects.update(term="2")
    assert needed() == {} and list(standing(Term(sp.YEAR, "2"))[sp.SID]) == ["SP213"]
    say(sp.SID, "SP213")
    assert CourseNeed.objects.count() == 2


# ── reading them ─────────────────────────────────────────────────────────────


def test_the_one_needed_longest_comes_first(people):
    say(sp.SID, "SP213")
    answered(people, "NOT_POSSIBLE:FULL")
    say(sp.SID, "SP212")
    assert list(needed()) == ["SP213", "SP211", "SP212"]


def test_everybodys_are_read_with_as_many_questions_as_one(people):
    def asked(*who) -> int:
        with CaptureQueriesContext(connection) as seen:
            standing(TERM, *who)
        return len(seen)

    assert asked() == asked(sp.SID) == 2
    say(sp.SID, "SP213")
    few = asked()
    answered(people, "NOT_POSSIBLE:FULL")
    say(sp.SID, "SP212")
    for sid in range(4777101, 4777109):
        sp.add_student(sid)
        say(sid, "SP213")
        say(sid, "SP211")
    assert asked() == asked(sp.SID) == few == 7
