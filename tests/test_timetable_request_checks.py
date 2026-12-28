"""What stands in the way of a timetable request on the day staff open it.

`timetable_request_checks.check` / `check_many`, over requests made by the real solver and
sent through the real service; what happens afterwards is done to the rows themselves, as an
import or an advisor would. Covers each problem and their order, clashes, a section that was
withdrawn, closed to the student, moved or given a new id, a course passed since, classes with
no readable time, prerequisites, the hour
limit, changes marked not possible or already made, registrations that moved, students with a
forecast only or nothing, and that the list and the request page agree.

The made-up plan and student are described at the top of `tests/student_planner_support.py`:
SP201 SUN/TUE 09:00-10:15, SP202 M1 MON/WED 09:00-10:15, SP203 THU 19:00 online are held
(8 hours); SP211 M1 is SUN/TUE 10:30-11:45 and SP212 M1 is MON/WED 09:00-10:15.
"""

from __future__ import annotations

from typing import Any

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from core.models import (
    ElectiveCourse,
    Prerequisite,
    ProgrammeRequirement,
    Student,
    StudentCourse,
    StudentTermSection,
    TermSection,
    TermSectionMeeting,
    TermSectionProgram,
    TimetableRequest,
)
from core.services import timetable_request_checks as checks
from core.services import timetable_request_staff as staff_service
from core.services.academic_settings import save_defaults
from tests import student_planner_support as sp
from tests import timetable_request_support as support
from tests.section_terms import offer_again
from tests.test_student_plan import open_page

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _switches(settings) -> None:  # noqa: PT004
    support.switch_on(settings)


@pytest.fixture
def world():
    return sp.build_world()


def ask(
    sections: dict[str, str], *, sid: int = sp.SID, drop: tuple[str, ...] = (), **choices: Any
) -> TimetableRequest:
    """Send the timetable that has each of ``sections``; '' is any section of the course."""
    add = [code for code in sections if code not in choices.get("any_section", ())]
    page, body = support.plan(*add, sid=sid, drop=drop, **choices)
    option = support.option_with(body, **sections)
    return support.send(page, body, option, sid=sid)


def add_211() -> TimetableRequest:
    return ask({"SP211": "M1"})


def add_212() -> TimetableRequest:
    """Register SP212 and move SP202 out of its way, to M2."""
    return ask({"SP212": "M1", "SP202": "M2"}, any_section=["SP202"])


def set_times(section: TermSection, *classes: tuple[str, str, str], building: str = "B1") -> None:
    TermSectionMeeting.objects.filter(term_section=section).delete()
    for day, start, end in classes:
        TermSectionMeeting.objects.create(
            term_section=section, day=day, start_time=start, end_time=end, building=building
        )


def unhold(code: str, *, sid: int = sp.SID) -> None:
    StudentTermSection.objects.filter(student_id=sid, term_section__course_key=code).delete()


def forget(code: str, *, sid: int = sp.SID) -> None:
    """Gone from the registrar's timetable and from the academic record."""
    unhold(code, sid=sid)
    StudentCourse.objects.filter(student_id=sid, course__course_code=code).delete()


def set_hours(code: str, hours: int) -> None:
    ProgrammeRequirement.objects.filter(program=sp.PROGRAM, course_code=code).update(
        credit_hours=hours
    )


def needs(course: str, prerequisite: str) -> None:
    Prerequisite.objects.create(
        program=sp.PROGRAM, course_code=course, prerequisite_course_code=prerequisite
    )


def mark(case: TimetableRequest, **answers: str) -> None:
    """The advisor saves some marks, through the service."""
    people = support.make_people()
    case.refresh_from_db()
    staff_service.save(
        support.staff(people.admin),
        case.reference,
        version=case.version,
        marks=support.marks(case, **answers),
    )


def found(report: checks.Report) -> list[tuple[str, str]]:
    return [(problem.code, problem.course) for problem in report.problems]


def the(report: checks.Report, code: str) -> checks.Problem:
    (problem,) = [p for p in report.problems if p.code == code]
    return problem


def pairs(report: checks.Report) -> list[tuple[set[str], tuple[str, ...]]]:
    return [
        ({problem.course, *problem.others}, problem.days)
        for problem in report.problems
        if problem.code == checks.CLASH
    ]


# -- a clear request ----------------------------------------------------------


def test_a_request_nothing_stands_in_the_way_of_is_clear(world):
    report = checks.check(add_211())
    assert report == checks.Report(
        problems=(),
        already=frozenset(),
        untimed=(),
        no_clash=True,
        cleared=("SP211",),
        this_term_first=(),
        sections_hold=True,
        hours_now=8,
        hours_after=11,
        limit=19,
        unmoved=True,
    )


# -- each problem on its own, and their order ---------------------------------


def _withdrawn(world) -> None:
    world.sections["SP211", "M1"].delete()


def _moved(world) -> None:
    set_times(world.sections["SP211", "M1"], ("SUN", "12:00", "13:15"))


def _passed_since(world) -> None:
    sp.record("SP211", "passed")


def _closed_to_the_programme(world) -> None:
    TermSectionProgram.objects.filter(term_section=world.sections["SP211", "M1"]).update(
        program="ZZZ"
    )


def _clashing(world) -> None:
    set_times(world.sections["SP203", "M1"], ("SUN", "10:30", "11:45"), building=sp.ONLINE)


def _unmet(world) -> None:
    needs("SP211", "SP201")


def _heavy(world) -> None:
    set_hours("SP201", 12)


def set_seats(world, code: str, label: str, limit: int | None, taken: int | None) -> None:
    row = world.sections[code, label]
    TermSection.objects.filter(pk=row.pk).update(available_capacity=limit, registered_count=taken)


def _full(world) -> None:
    set_seats(world, "SP211", "M1", 25, 25)


def _dropped_since(world) -> None:
    forget("SP203")


def _registered_since(world) -> None:
    sp.hold(world.sections["SP301", "M1"])


def _other_section(world) -> None:
    unhold("SP202")
    sp.hold(world.sections["SP202", "M2"])


@pytest.mark.parametrize(
    "happens, problem",
    [
        (_passed_since, checks.Problem(checks.PASSED_SINCE, "SP211")),
        (_withdrawn, checks.Problem(checks.SECTION_GONE, "SP211", "M1")),
        (
            _closed_to_the_programme,
            checks.Problem(checks.SECTION_NOT_OPEN, "SP211", "M1"),
        ),
        (
            _moved,
            checks.Problem(
                checks.SECTION_MOVED,
                "SP211",
                "M1",
                times=({"day": "SUN", "start": "12:00", "end": "13:15", "online": False},),
            ),
        ),
        (_clashing, checks.Problem(checks.CLASH, "SP211", others=("SP203",), days=("SUN",))),
        (_unmet, checks.Problem(checks.PREREQUISITES, "SP211", others=("SP201",))),
        (_heavy, checks.Problem(checks.HOURS, hours=20, limit=19)),
        (_full, checks.Problem(checks.SECTION_FULL, "SP211", "M1")),
        (_dropped_since, checks.Problem(checks.NOT_REGISTERED_NOW, "SP203", "M1")),
        (_registered_since, checks.Problem(checks.REGISTERED_SINCE, "SP301", "M1")),
        (_other_section, checks.Problem(checks.OTHER_SECTION_NOW, "SP202", "M2")),
    ],
    ids=lambda value: value.code if isinstance(value, checks.Problem) else "",
)
def test_each_thing_that_went_wrong_since_sending_is_told_by_itself(world, happens, problem):
    case = add_211()
    happens(world)
    assert checks.check(case).problems == (problem,)


def test_problems_of_different_kinds_are_told_most_telling_first(world):
    case = add_212()
    first, second = [c for c in case.changes.all() if c.course_code in ("SP212", "SP202")]
    world.sections[first.course_code, first.to_section].delete()
    set_times(world.sections[second.course_code, second.to_section], ("SUN", "09:30", "10:00"))
    needs("SP212", "SP201")
    set_hours("SP201", 15)
    set_seats(world, second.course_code, second.to_section, 20, 20)
    forget("SP203")
    codes = [code for code, _course in found(checks.check(case))]
    assert codes == [
        checks.SECTION_GONE,
        checks.SECTION_MOVED,
        checks.CLASH,
        checks.PREREQUISITES,
        checks.HOURS,
        checks.SECTION_FULL,
        checks.NOT_REGISTERED_NOW,
    ]
    assert codes == sorted(codes, key=checks.PROBLEMS.index)


def test_a_course_passed_since_is_told_before_anything_else(world):
    """The list has room for one problem: nothing else about that course matters then."""
    case = ask({"SP211": "M1", "SP212": "M1", "SP202": "M2"}, any_section=["SP202"])
    world.sections["SP211", "M1"].delete()
    TermSectionProgram.objects.filter(term_section=world.sections["SP212", "M1"]).delete()
    set_times(world.sections["SP202", "M2"], ("SUN", "07:00", "07:50"))
    sp.record("SP211", "passed")
    assert found(checks.check(case)) == [
        (checks.PASSED_SINCE, "SP211"),
        (checks.SECTION_GONE, "SP211"),
        (checks.SECTION_NOT_OPEN, "SP212"),
        (checks.SECTION_MOVED, "SP202"),
    ]
    assert checks.check(case).cleared == ("SP212",)


def _moved_then_withdrawn(world, case) -> None:
    """The change listed first has moved; the one listed after it is withdrawn."""
    first, second = [c for c in case.changes.all() if c.course_code in ("SP212", "SP202")]
    set_times(world.sections[first.course_code, first.to_section], ("THU", "07:00", "07:50"))
    world.sections[second.course_code, second.to_section].delete()


def _changed_and_dropped(world, case) -> None:
    """SP201 is in another section now; SP203 is not registered any more."""
    other = sp.add_section("SP201", "M2", sp.SUN_TUE_9)
    unhold("SP201")
    sp.hold(other)
    forget("SP203")


def _changed_and_added(world, case) -> None:
    other = sp.add_section("SP201", "M2", sp.SUN_TUE_9)
    unhold("SP201")
    sp.hold(other)
    sp.hold(world.sections["SP301", "M1"])


@pytest.mark.parametrize(
    "happens", [_moved_then_withdrawn, _changed_and_dropped, _changed_and_added]
)
def test_problems_come_in_their_stated_order(world, happens):
    """The list has room for the first problem only, so it must be the most telling one."""
    case = add_212()
    happens(world, case)
    report = checks.check(case)
    ranks = [checks.PROBLEMS.index(code) for code, _course in found(report)]
    assert len(ranks) >= 2
    assert ranks == sorted(ranks), found(report)


# -- free seats ----------------------------------------------------------------


@pytest.mark.parametrize(
    "limit, taken, full",
    [
        # One seat is enough for the one student who asks.
        (25, 24, False),
        (25, 25, True),
        (25, 27, True),
        (0, 0, True),
        # A number the college's page did not give says nothing.
        (None, 25, False),
        (25, None, False),
        (None, None, False),
    ],
)
def test_a_section_is_full_only_where_both_numbers_say_so(world, limit, taken, full):
    case = add_211()
    set_seats(world, "SP211", "M1", limit, taken)
    report = checks.check(case)
    assert found(report) == ([(checks.SECTION_FULL, "SP211")] if full else [])
    # It is still there, at the times the student chose.
    assert report.sections_hold and report.no_clash


def test_a_section_nobody_can_join_is_not_called_full_as_well(world):
    case = add_211()
    _full(world)
    TermSection.objects.filter(pk=world.sections["SP211", "M1"].pk).update(closed=True)
    assert found(checks.check(case)) == [(checks.SECTION_GONE, "SP211")]


def test_who_is_in_a_full_section_already_needs_no_seat_in_it(world):
    case = add_211()
    _full(world)
    _added(world)
    assert checks.check(case).problems == ()


@pytest.mark.parametrize("answer", ["DONE", "NOT_POSSIBLE:FULL"])
def test_a_full_section_an_advisor_has_answered_for_is_not_told_again(world, answer):
    """Done, the portal has given the seat; not possible, nobody looks for it any more."""
    case = add_211()
    _full(world)
    mark(case, SP211=answer)
    assert checks.SECTION_FULL not in [code for code, _course in found(checks.check(case))]


def test_only_the_section_a_course_is_moved_to_needs_a_seat(world):
    """SP202 leaves M1 for M2, and SP212 is new."""
    case = add_212()
    set_seats(world, "SP202", "M1", 20, 20)
    set_seats(world, "SP212", "M1", 20, 19)
    assert checks.check(case).problems == ()
    set_seats(world, "SP202", "M2", 20, 20)
    assert checks.check(case).problems == (checks.Problem(checks.SECTION_FULL, "SP202", "M2"),)


@pytest.mark.parametrize(
    "full, told", [("M1", ""), ("ML1", ""), ("ML2", "ML2"), ("M1 ML1 ML2", "ML2")]
)
def test_who_keeps_the_lecture_needs_a_seat_in_the_other_lab_alone(world, full, told):
    """What they are in is read from the registration on file."""
    labs = [
        sp.add_section("SP202", label, ((day, "17:00", "18:40"),))
        for label, day in (("ML1", "MON"), ("ML2", "WED"))
    ]
    sp.hold(labs[0])
    case = add_211()
    lecture = world.sections["SP202", "M1"]
    case.changes.create(
        position=9,
        kind="CHANGE",
        course_code="SP202",
        course_name="SAMPLE",
        credits=3,
        from_section="M1 + ML1",
        to_section="M1 + ML2",
        to_section_ids=[lecture.pk, labs[1].pk],
        to_meetings=checks.times_of([lecture, labs[1]]),
    )
    TermSection.objects.filter(course_key="SP202", section__in=full.split()).update(
        available_capacity=20, registered_count=20
    )
    report = checks.check(TimetableRequest.objects.get(pk=case.pk))
    assert [(p.code, p.course, p.section) for p in report.problems] == (
        [(checks.SECTION_FULL, "SP202", told)] if told else []
    )


def test_every_full_section_of_a_course_is_named(world):
    lab = sp.add_section("SP211", "ML1", (("THU", "17:00", "18:40"),))
    case = add_211()
    lecture = world.sections["SP211", "M1"]
    case.changes.filter(course_code="SP211").update(
        to_section="M1 + ML1",
        to_section_ids=[lecture.pk, lab.pk],
        to_meetings=checks.times_of([lecture, lab]),
    )
    TermSection.objects.filter(course_key="SP211").update(
        available_capacity=20, registered_count=20
    )
    report = checks.check(TimetableRequest.objects.get(pk=case.pk))
    assert report.problems == (checks.Problem(checks.SECTION_FULL, "SP211", "M1 + ML1"),)


# -- who may be in a section ---------------------------------------------------


def test_a_section_closed_to_the_student_does_not_hold(world):
    case = add_211()
    assert checks.check(case).sections_hold
    _closed_to_the_programme(world)
    assert not checks.check(case).sections_hold


def test_a_student_who_changed_programme_is_judged_by_the_one_they_are_in_now(world):
    case = add_211()
    Student.objects.filter(student_id=sp.SID).update(program="ZZZ")
    assert (checks.SECTION_NOT_OPEN, "SP211") in found(checks.check(case))


def test_a_section_the_portal_let_the_student_into_is_open_to_them(world):
    """An advisor can register a student in a section that is not their programme's."""
    case = add_211()
    _closed_to_the_programme(world)
    sp.hold(world.sections["SP211", "M1"])
    report = checks.check(case)
    assert (report.problems, report.already) == ((), {"SP211"})
    assert report.sections_hold


@pytest.mark.parametrize("unknown", [{"program": ""}, {"section": ""}], ids=["programme", "side"])
def test_a_record_that_does_not_say_who_the_student_is_says_nothing_against_a_section(
    world, unknown
):
    case = add_211()
    Student.objects.filter(student_id=sp.SID).update(**unknown)
    assert checks.SECTION_NOT_OPEN not in dict(found(checks.check(case)))


# -- clashes ------------------------------------------------------------------


@pytest.mark.parametrize(
    "held, classes, days",
    [
        ("SP203", ("SUN", "11:44", "12:30"), ("SUN",)),
        ("SP203", ("SUN", "09:30", "10:31"), ("SUN",)),
        ("SP201", ("TUE", "11:00", "11:10"), ("TUE",)),
        ("SP203", ("SUN", "11:45", "12:30"), ()),
        ("SP203", ("SUN", "09:15", "10:30"), ()),
        ("SP203", ("SUN", "13:00", "14:15"), ()),
        ("SP203", ("MON", "10:30", "11:45"), ()),
    ],
    ids=[
        "online-overlaps-the-end-by-a-minute",
        "online-overlaps-the-start-by-a-minute",
        "campus-inside",
        "starts-as-it-ends",
        "ends-as-it-starts",
        "same-day-other-hour",
        "same-hour-other-day",
    ],
)
def test_classes_clash_only_when_they_overlap_on_the_same_day(world, held, classes, days):
    case = add_211()  # SP211 SUN/TUE 10:30-11:45
    building = sp.ONLINE if held == "SP203" else "B1"
    set_times(world.sections[held, "M1"], classes, building=building)
    assert pairs(checks.check(case)) == ([({"SP211", held}, days)] if days else [])


def test_a_course_registered_after_sending_can_clash_with_the_request(world):
    case = add_211()
    set_times(world.sections["SP301", "M1"], ("TUE", "11:00", "12:40"))
    sp.hold(world.sections["SP301", "M1"])
    report = checks.check(case)
    assert [p.code for p in report.problems] == [checks.CLASH, checks.REGISTERED_SINCE]
    assert pairs(report) == [({"SP211", "SP301"}, ("TUE",))]


def test_two_asked_for_courses_that_now_overlap_are_one_clash_with_all_its_days(world):
    case = ask({"SP211": "M1", "SP212": "M1", "SP202": "M2"}, any_section=["SP202"])
    set_times(world.sections["SP212", "M1"], *sp.SUN_TUE_1030)
    report = checks.check(case)
    assert the(report, checks.SECTION_MOVED).course == "SP212"
    assert pairs(report) == [({"SP211", "SP212"}, ("SUN", "TUE"))]


@pytest.mark.parametrize("registered_after", [False, True], ids=["moved", "registered-after"])
def test_two_registered_courses_that_clash_are_not_the_requests_doing(world, registered_after):
    case = add_211()
    if registered_after:
        set_times(world.sections["SP301", "M1"], *sp.SUN_TUE_9)
        sp.hold(world.sections["SP301", "M1"])
    else:
        set_times(world.sections["SP203", "M1"], *sp.SUN_TUE_9)
    report = checks.check(case)
    assert pairs(report) == []
    assert not report.no_clash, "the week is not said to be free of clashes either"


def test_a_request_that_only_drops_is_told_nothing_of_clashes_or_sections(world):
    """It places nothing, so there is nothing to call in order."""
    report = checks.check(ask({}, drop=("SP203",)))
    assert report.problems == ()
    assert (report.no_clash, report.sections_hold, report.cleared) == (False, False, ())
    assert (report.hours_now, report.hours_after) == (8, 6)


# -- a section withdrawn, moved, re-used or given a new id --------------------


def _relabelled(section: TermSection) -> None:
    TermSection.objects.filter(pk=section.pk).update(section="M9")


def _another_course(section: TermSection) -> None:
    TermSection.objects.filter(pk=section.pk).update(course_key="SP901", course_number="901")


@pytest.mark.parametrize("reused", [_relabelled, _another_course])
def test_an_id_given_to_something_else_does_not_look_like_the_section_asked_for(world, reused):
    case = add_211()
    reused(world.sections["SP211", "M1"])
    report = checks.check(case)
    assert the(report, checks.SECTION_GONE) == checks.Problem(checks.SECTION_GONE, "SP211", "M1")
    assert report.sections_hold is False


@pytest.mark.parametrize("old_id", ["deleted", "given-to-another-course"])
@pytest.mark.parametrize(
    "classes, moved", [(sp.SUN_TUE_1030, False), ((("THU", "07:00", "08:00"),), True)]
)
def test_a_section_is_found_again_under_a_new_id(world, old_id, classes, moved):
    case = add_211()
    section = world.sections["SP211", "M1"]
    if old_id == "deleted":
        section.delete()
    else:
        _another_course(section)
    sp.add_section("SP211", "M1", classes)
    report = checks.check(case)
    assert found(report) == ([(checks.SECTION_MOVED, "SP211")] if moved else [])
    assert report.sections_hold is not moved


@pytest.mark.parametrize("gone", ["", "M1", "ML1"])
def test_a_lecture_and_its_lab_are_found_again_under_new_ids(gone):
    """They are one change of two sections, and both have to be there."""
    sp.build_world(source=sp.FORECAST)
    lab = (("THU", "13:00", "14:40"),)
    sp.hold(sp.add_section("SP201", "ML1", lab), source=sp.FORECAST)
    case = add_211()
    assert case.changes.get(course_code="SP201").to_section == "M1 + ML1"
    TermSection.objects.filter(course_key="SP201").delete()
    for label, classes in (("M1", sp.SUN_TUE_9), ("ML1", lab)):
        if label != gone:
            sp.add_section("SP201", label, classes)
    report = checks.check(case)
    assert found(report) == ([(checks.SECTION_GONE, "SP201")] if gone else [])
    assert report.sections_hold is not bool(gone)


@pytest.mark.parametrize("closed", ["M1", "ML1"])
def test_a_lecture_and_its_lab_both_have_to_be_open_to_the_student(closed):
    sp.build_world(source=sp.FORECAST)
    lab = sp.add_section("SP201", "ML1", (("THU", "13:00", "14:40"),))
    sp.hold(lab, source=sp.FORECAST)
    case = add_211()
    own = TermSectionProgram.objects.filter(term_section__course_key="SP201")
    assert own.filter(term_section__section=closed).update(program="ZZZ") == 1
    report = checks.check(case)
    assert found(report) == [(checks.SECTION_NOT_OPEN, "SP201")]
    assert not report.sections_hold


# -- classes with no readable time --------------------------------------------


@pytest.mark.parametrize(
    "classes",
    [
        (),
        (("SUN", "", ""),),
        (("SUN", "TBA", "TBA"),),
        (("SUN", "11:45", "10:30"),),
        (("SUN", "10:30", "11:45"), ("TUE", "", "")),
    ],
    ids=["no-class", "blank", "not-a-time", "ends-before-it-starts", "one-of-two-blank"],
)
def test_an_asked_for_section_without_readable_times_is_untimed_and_not_right(world, classes):
    case = add_211()
    set_times(world.sections["SP211", "M1"], *classes)
    report = checks.check(case)
    assert report.untimed == ("SP211",)
    assert report.sections_hold is False


@pytest.mark.parametrize(
    "classes",
    [(), (("SUN", "TBA", "TBA"),), (("SUN", "", ""),)],
    ids=["no-class", "not-a-time", "blank"],
)
def test_a_registered_course_without_readable_times_is_untimed(world, classes):
    case = add_211()
    set_times(world.sections["SP201", "M1"], *classes)
    assert checks.check(case).untimed == ("SP201",)


@pytest.mark.parametrize("start, end", [("", ""), ("09:00", "")], ids=["both-blank", "end-blank"])
def test_a_registered_course_with_one_class_without_times_is_untimed(world, start, end):
    """A clash on that day cannot be seen, so the week is not said to be clear."""
    case = add_211()
    set_times(world.sections["SP201", "M1"], ("SUN", "09:00", "10:15"), ("TUE", start, end))
    report = checks.check(case)
    assert (report.untimed, report.no_clash) == (("SP201",), False)


def test_a_registered_course_with_no_section_on_file_is_untimed_and_counted(world):
    sp.record("SP213", "studying")
    report = checks.check(add_211())
    assert report.untimed == ("SP213",)
    assert (report.hours_now, report.hours_after) == (10, 13)
    assert report.problems == ()


# -- prerequisites ------------------------------------------------------------


@pytest.mark.parametrize("status", ["studying", "failed"])
def test_only_a_passed_course_meets_a_prerequisite(world, status):
    case = add_211()  # SP211 needs SP101
    sp.record("SP101", status)
    report = checks.check(case)
    assert the(report, checks.PREREQUISITES).others == ("SP101",)
    assert report.cleared == ()


def test_a_prerequisite_passed_after_sending_is_seen(world):
    case = add_211()
    needs("SP211", "SP201")
    assert the(checks.check(case), checks.PREREQUISITES).others == ("SP201",)
    sp.record("SP201", "passed")
    report = checks.check(case)
    assert (report.problems, report.cleared) == ((), ("SP211",))


def test_a_course_registered_meanwhile_is_asked_no_prerequisite(world):
    """The portal let it in, whatever this record says."""
    case = add_211()
    needs("SP211", "SP301")
    assert the(checks.check(case), checks.PREREQUISITES).others == ("SP301",)
    sp.hold(world.sections["SP211", "M1"])
    report = checks.check(case)
    assert (report.problems, report.cleared) == ((), ())


def test_what_next_term_rests_on_this_one_for_is_named_and_not_called_passed(world):
    offer_again("1448", "2")
    save_defaults(1448, 2, 1448, 1)
    case = ask({"SP301": "M1"})  # needs SP201, which the student is taking now
    report = checks.check(case)
    assert report.problems == ()
    assert (report.this_term_first, report.cleared) == ((("SP301", ("SP201",)),), ())
    sp.record("SP201", "passed")
    report = checks.check(case)
    assert (report.this_term_first, report.cleared) == ((), ("SP301",))


def test_an_hours_gate_counts_passed_hours_only(world):
    Student.objects.filter(student_id=sp.SID).update(total_earned_credits=30)
    case = ask({"SP401": "M1"})
    assert checks.check(case).cleared == ("SP401",)
    Student.objects.filter(student_id=sp.SID).update(
        total_earned_credits=20, current_registered_credits=12
    )
    assert the(checks.check(case), checks.PREREQUISITES).others == ("24(HOURS)",)


def test_an_approved_electives_prerequisites_come_from_the_catalogue(world):
    case = add_212()
    ElectiveCourse.objects.create(
        programme=sp.PROGRAM, course_code="SP212", prerequisites_csv="SP301"
    )
    assert the(checks.check(case), checks.PREREQUISITES).others == ("SP301",)


def test_a_change_of_section_asks_no_prerequisite_of_a_registered_course(world):
    case = add_212()
    needs("SP202", "SP301")
    report = checks.check(case)
    assert report.problems == ()
    assert report.cleared == ("SP212",)


# -- the hour limit -----------------------------------------------------------


def as_of(term: str, case: TimetableRequest) -> None:
    """The request, the registrations and the sections are all of that term."""
    for model in (TermSection, StudentTermSection, TimetableRequest):
        model.objects.update(term=term)
    case.refresh_from_db()


@pytest.mark.parametrize("term", ["1", "2"])
@pytest.mark.parametrize("sp201, hours, told", [(11, 19, False), (12, 20, True)])
def test_the_limit_is_19_in_a_main_term(world, term, sp201, hours, told):
    case = add_211()
    as_of(term, case)
    set_hours("SP201", sp201)
    report = checks.check(case)
    assert (report.hours_after, report.limit) == (hours, 19)
    assert report.problems == (
        (checks.Problem(checks.HOURS, hours=hours, limit=19),) if told else ()
    )


def test_no_limit_is_quoted_in_summer(world):
    case = add_211()
    as_of("3", case)
    set_hours("SP201", 30)
    report = checks.check(case)
    assert (report.hours_after, report.limit, report.problems) == (38, None, ())


def test_a_swap_over_the_limit_but_not_over_what_is_registered_is_no_problem(world):
    case = ask({"SP211": "M1"}, drop=("SP202",))
    set_hours("SP201", 20)
    report = checks.check(case)
    assert (report.hours_now, report.hours_after, report.problems) == (25, 25, ())


def test_adding_on_top_of_a_registration_already_over_the_limit_is_told(world):
    case = add_211()
    set_hours("SP201", 20)
    assert checks.check(case).problems == (checks.Problem(checks.HOURS, hours=28, limit=19),)


# -- changes marked not possible ----------------------------------------------


def test_an_add_that_is_not_possible_is_left_out_of_week_hours_and_problems(world):
    case = ask({"SP211": "M1", "SP212": "M1", "SP202": "M2"}, any_section=["SP202"])
    set_times(world.sections["SP212", "M1"], *sp.SUN_TUE_1030)
    needs("SP212", "SP301")
    set_hours("SP201", 9)
    assert checks.check(case).hours_after == 20
    mark(case, SP212="NOT_POSSIBLE:FULL")
    report = checks.check(case)
    assert report.problems == ()
    assert (report.hours_after, report.cleared, report.sections_hold) == (17, ("SP211",), True)


@pytest.mark.parametrize("refused", ["drop", "change"])
def test_a_course_that_could_not_be_dropped_or_moved_stays_where_it_was(world, refused):
    if refused == "drop":
        case = ask({"SP212": "M1"}, drop=("SP202",))
    else:
        case = add_212()
    assert checks.check(case).problems == ()
    mark(case, SP202="NOT_POSSIBLE:PORTAL_REFUSED")
    report = checks.check(case)
    assert [p.code for p in report.problems] == [checks.CLASH]
    assert pairs(report) == [({"SP212", "SP202"}, ("MON", "WED"))]
    assert report.hours_after == 11


# -- changes already on file --------------------------------------------------


def _added(world) -> None:
    sp.hold(world.sections["SP211", "M1"])


def test_an_add_already_on_file_is_not_a_problem(world):
    case = add_211()
    _added(world)
    report = checks.check(case)
    assert report.already == {"SP211"}
    assert report.problems == ()
    assert (report.hours_now, report.hours_after) == (11, 11)


def test_a_change_of_section_already_on_file_is_not_a_problem(world):
    case = add_212()
    _other_section(world)
    report = checks.check(case)
    assert report.already == {"SP202"}
    assert report.problems == ()


def test_a_drop_already_on_file_is_not_a_problem(world):
    case = ask({"SP211": "M1"}, drop=("SP202",))
    forget("SP202")
    report = checks.check(case)
    assert report.already == {"SP202"}
    assert report.problems == ()
    assert (report.hours_now, report.hours_after) == (5, 8)


def test_a_section_that_moved_after_it_was_registered_is_no_problem_and_not_as_chosen(world):
    case = add_211()
    _added(world)
    _moved(world)
    report = checks.check(case)
    assert (report.problems, report.already, report.sections_hold) == ((), {"SP211"}, False)


def test_a_course_registered_in_another_section_than_asked_is_not_already_done(world):
    case = add_211()
    sp.hold(world.sections["SP211", "M2"])
    report = checks.check(case)
    assert report.already == frozenset()
    assert report.problems == (checks.Problem(checks.REGISTERED_SINCE, "SP211", "M2"),)
    assert report.hours_after == 11


@pytest.mark.parametrize("requested", ["drop", "nothing"])
def test_a_section_no_longer_on_file_is_not_another_section(world, requested):
    """The registrar's timetable no longer has the section; the record still says studying."""
    case = ask({"SP211": "M1"}, drop=("SP202",)) if requested == "drop" else add_211()
    unhold("SP202")
    report = checks.check(case)
    assert report.problems == ()
    # But the registration is not said to be as it was, for it cannot be seen.
    assert report.unmoved is False


# -- what the student had: a forecast, nothing, both --------------------------


def test_a_forecast_is_not_read_as_a_registration():
    sp.build_world(source=sp.FORECAST)
    report = checks.check(add_211())
    assert report.problems == ()
    # Nothing is registered, so nothing can be said to be as it was.
    assert report.unmoved is False
    assert (report.hours_now, report.hours_after, report.already) == (0, 11, frozenset())


def test_a_student_with_no_timetable_is_checked_on_the_request_alone():
    sp.build_world(source=None)
    report = checks.check(add_211())
    assert (report.problems, report.untimed, report.no_clash) == ((), (), True)
    assert (report.hours_now, report.hours_after, report.unmoved) == (0, 3, False)


def test_a_forecast_beside_a_registration_changes_nothing(world):
    case = add_211()
    before = checks.check(case)
    set_times(world.sections["SP301", "M1"], *sp.SUN_TUE_1030)
    sp.hold(world.sections["SP301", "M1"], source=sp.FORECAST)
    assert checks.check(case) == before


@pytest.mark.parametrize("why", ["left-out", "not-possible"])
def test_a_course_that_is_only_expected_clashes_with_nothing(why):
    """SP202 is only in the forecast (MON/WED 09:00) and the week asked for has SP212 there."""
    sp.build_world(source=sp.FORECAST)
    if why == "left-out":
        case = ask({"SP212": "M1"}, drop=("SP202",))
        assert "SP202" not in {c.course_code for c in case.changes.all()}
    else:
        case = add_212()
        mark(case, SP202="NOT_POSSIBLE:FULL")
    assert pairs(checks.check(case)) == []


# -- the student row ----------------------------------------------------------


def test_a_request_whose_student_row_is_gone_is_still_checked(world):
    case = add_211()
    Student.objects.filter(student_id=sp.SID).delete()
    report = checks.check(case)
    assert (report.hours_now, report.hours_after) == (8, 11)


def test_without_a_student_record_no_prerequisite_is_said_to_be_passed(world):
    """No record says SP101 was passed, so nothing may say the prerequisites are."""
    case = add_211()
    Student.objects.filter(student_id=sp.SID).delete()
    assert not StudentCourse.objects.filter(student_id=sp.SID).exists()
    assert checks.check(case).cleared == ()


# -- the list and the request page agree --------------------------------------


def test_check_many_says_of_each_request_what_check_says_of_it(world):
    third = 4777003
    sp.add_student(third)
    for code, label in sp.HELD:
        sp.hold(world.sections[code, label], sid=third)
        sp.record(code, "studying", sid=third)
    open_page(third)
    cases = [
        add_211(),
        ask({"SP212": "M1", "SP202": "M2"}, any_section=["SP202"], sid=third),
        ask({"SP211": "M2"}, sid=sp.OTHER_SID),
    ]
    # One asked-for section comes back under a new id, one is withdrawn, one moves.
    world.sections["SP211", "M1"].delete()
    sp.add_section("SP211", "M1", sp.SUN_TUE_1030)
    world.sections["SP212", "M1"].delete()
    set_times(world.sections["SP211", "M2"], ("THU", "07:00", "08:00"))
    # Each is judged by its own programme: this rule is SPT's, and the other student left it.
    # Its section is open to both.
    needs("SP211", "SP201")
    Student.objects.filter(student_id=sp.OTHER_SID).update(program="ZZZ")
    TermSectionProgram.objects.create(term_section=world.sections["SP211", "M2"], program="ZZZ")

    listed = TimetableRequest.objects.prefetch_related("changes").order_by("reference")
    together = checks.check_many(listed)
    assert together == {
        case.pk: checks.check(TimetableRequest.objects.get(pk=case.pk)) for case in cases
    }
    assert [found(together[case.pk]) for case in cases] == [
        [(checks.PREREQUISITES, "SP211")],
        [(checks.SECTION_GONE, "SP212")],
        [(checks.SECTION_MOVED, "SP211")],
    ]


@pytest.mark.parametrize("planning_a_later_term", [False, True])
def test_each_further_request_is_checked_with_few_reads(world, planning_a_later_term):
    """The list checks twenty at once. What they have in common is read once for all of them,
    and nothing about one student is read to answer one question and read again for the next."""
    if planning_a_later_term:
        save_defaults(1448, 1, 1447, 2)
    cases = [add_212(), ask({"SP211": "M2"}, sid=sp.OTHER_SID)]

    def reads(count: int) -> int:
        listed = TimetableRequest.objects.filter(pk__in=[c.pk for c in cases[:count]])
        with CaptureQueriesContext(connection) as asked:
            assert len(checks.check_many(listed.prefetch_related("changes"))) == count
        return len(asked)

    assert 0 < reads(2) - reads(1) <= 9


def test_check_many_of_nothing_is_nothing():
    assert checks.check_many([]) == {}
