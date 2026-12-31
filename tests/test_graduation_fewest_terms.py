"""The graduation forecast is never longer than it has to be (ADR-028).

It plans term after term with the courses the recommender puts first, and the recommender does not
look ahead. 73 of 3,965 students were shown a finish one or two terms later than their own courses
allow (2026-12-31): two electives filled a term, and a course that runs once a year waited for the
next one. Everybody else keeps the plan of the recommender.

The student joined in 1446, so 1448/1 is plan term 5 and the first simulated term is plan term 6.
"""

from __future__ import annotations

import pytest

from core.models import (
    Course,
    Prerequisite,
    ProgrammeRequirement,
    Student,
    StudentCourse,
    StudentTermSection,
    TermSection,
)
from core.services import fewest_terms, student_graduation
from core.services.student_graduation import (
    RECOMMENDED_CURRENT_TERM,
    REGISTERED_TIMETABLE,
    build_graduation_report,
)

pytestmark = pytest.mark.django_db

PROG = "FWT"
YEAR, TERM = 1448, 1
SID = 4_690_401
UNIVERSITY, PROGRAM, MANDATORY = "University Elective", "Program Elective", "Mandatory"

#: 12 hours of plan term 6. The recommender takes them first: they open nothing, as the others, and
#: their codes come first.
FOUR = ["MA601", "MA602", "MA603", "MA604"]


def _student(student_id: int, program: str) -> None:
    Student.objects.create(
        student_id=student_id,
        registration_no=str(student_id),
        name="Fewest terms student",
        program=program,
        section="M",
        status="active",
        total_earned_credits=0,
        current_registered_credits=0,
    )


@pytest.fixture(autouse=True)
def _the_student() -> None:
    _student(SID, PROG)


def _rows(
    *codes: str,
    term: int,
    kind: str = MANDATORY,
    hours: int = 3,
    name: str = "",
    program: str = PROG,
) -> None:
    for code in codes:
        Course.objects.get_or_create(
            course_code=code, defaults={"description": code, "credit_hours": hours}
        )
        ProgrammeRequirement.objects.create(
            program=program,
            course_code=code,
            course_name=name or f"Course {code}",
            type=kind,
            programme_term=term,
            credit_hours=hours,
        )


def _needs(code: str, *needed: str) -> None:
    for need in needed:
        Prerequisite.objects.create(program=PROG, course_code=code, prerequisite_course_code=need)


def _pass(code: str) -> None:
    StudentCourse.objects.create(
        student_id=SID, course=Course.objects.get(course_code=code), status="passed"
    )


def _planned(kind: str = REGISTERED_TIMETABLE, sid: int = SID, **options) -> list[list[str]]:
    report = build_graduation_report(sid, YEAR, TERM, planning_baseline_kind=kind, **options)
    assert report["simulation_completed"] is True
    assert report["estimated_additional_terms"] == len(report["term_plan"])
    assert [term["sequence"] for term in report["term_plan"]] == [
        number for number, _ in enumerate(report["term_plan"], start=1)
    ]
    assert all(term["credits"] <= 18 for term in report["term_plan"])
    return [term["course_codes"] for term in report["term_plan"]]


def _electives(*, place_in_the_odd_half: bool) -> None:
    """Two electives of term 6, and one of term 5 that is passed: a place in the odd half."""
    _rows("PE2", "PE3", term=6, kind=PROGRAM)
    if place_in_the_odd_half:
        _rows("PE1", term=5, kind=PROGRAM)
        _pass("PE1")


def test_an_elective_that_can_wait_gives_way_to_a_course_that_runs_once_a_year() -> None:
    """The recommender takes both electives, and YY699 would be left for plan term 8."""
    _rows(*FOUR, "YY699", term=6)
    _electives(place_in_the_odd_half=True)

    assert _planned() == [[*FOUR, "PE2", "YY699"], ["PE3"]]


def test_a_course_of_one_hour_is_not_left_alone_for_a_year() -> None:
    _rows(*FOUR, term=6)
    _rows("YY682", term=6, hours=1)
    _electives(place_in_the_odd_half=True)

    assert _planned() == [[*FOUR, "PE2", "YY682"], ["PE3"]]


def test_a_university_elective_waits_in_either_half() -> None:
    _rows(*FOUR, "YY699", term=6)
    _rows("GSE1", term=6, kind=UNIVERSITY, hours=2)
    _electives(place_in_the_odd_half=True)

    assert _planned() == [[*FOUR, "PE2", "YY699"], ["PE3", "GSE1"]]


def test_the_plan_can_end_two_terms_sooner() -> None:
    """The recommender puts first what more courses ask for. CH600 has one course after it, but
    that one has another, and so on: it is the longest way to the end."""
    five = ["MA601", "MA602", "MA603", "MA604", "MA605"]
    _rows(*five, "MA606", "CH600", term=6)
    _rows("XX701", "XX702", "XX703", "XX704", "CH700", term=7)
    _rows("CH800", term=8)
    _rows("CH900", term=9)
    _needs("XX701", *five)
    _needs("XX702", *five)
    _needs("XX703", "MA606")
    _needs("XX704", "MA606")
    _needs("CH700", "CH600")
    _needs("CH800", "CH700")
    _needs("CH900", "CH800")

    # With the six courses that open two each, CH600 waits for term 8 and CH900 for term 11.
    assert _planned() == [
        [*five, "CH600"],
        ["CH700", "XX701", "XX702"],
        ["MA606", "CH800"],
        ["XX703", "XX704", "CH900"],
    ]


def test_there_is_a_plan_where_the_recommenders_comes_to_no_end() -> None:
    """The recommender takes Project I in term 6 and leaves XX699. Then Project II cannot follow at
    once, and the student would be shown no graduation at all."""
    _rows("MA601", "MA602", "XX699", term=6)
    _rows("NN701", "NN702", "NN703", "NN704", term=7)
    _needs("NN701", "MA601")
    _needs("NN702", "MA601")
    _needs("NN703", "MA602")
    _needs("NN704", "MA602")
    _rows("GP491", term=6, name="GRADUATION PROJECT I")
    _rows("GP492", term=7, name="GRADUATION PROJECT II")
    _needs("GP492", "GP491", "XX699")

    assert _planned(max_credits_per_term=9) == [
        ["MA601", "MA602", "XX699"],
        ["NN701", "NN702", "NN703"],
        ["GP491"],
        ["GP492", "NN704"],
    ]


def test_a_term_keeps_the_recommenders_choice_where_it_costs_nothing() -> None:
    """The choice that costs a term is made in term 7. Term 6 stays as it was."""
    six = ["MA601", "MA602", "MA603", "MA604", "MA605", "MA606"]
    four = ["NN701", "NN702", "NN703", "NN704"]
    _rows(*six, "MA607", term=6)
    _rows(*four, "YY799", term=7)
    _rows("PE1", term=6, kind=PROGRAM)
    _rows("PE2", "PE3", term=7, kind=PROGRAM)
    _pass("PE1")

    assert _planned() == [six, [*four, "PE2", "YY799"], ["MA607", "PE3"]]


def test_a_plan_that_cannot_end_sooner_stays_the_recommenders(monkeypatch) -> None:
    """There are other plans as short as this one. It is not exchanged for one of them."""
    seven = [*FOUR, "MA605", "MA606", "MA607"]
    _rows(*seven, term=6)
    _rows("NN701", term=7)
    _rows("GSE1", term=6, kind=UNIVERSITY)

    assert _planned() == [seven[:6], ["NN701", "GSE1"], ["MA607"]]

    report = build_graduation_report(SID, YEAR, TERM, planning_baseline_kind=REGISTERED_TIMETABLE)
    monkeypatch.setattr(fewest_terms, "MOST_WORK", 0)
    assert report == build_graduation_report(
        SID, YEAR, TERM, planning_baseline_kind=REGISTERED_TIMETABLE
    )


def test_a_search_that_gives_up_leaves_the_plan_of_the_recommender(monkeypatch) -> None:
    _rows(*FOUR, "YY699", term=6)
    _electives(place_in_the_odd_half=True)
    monkeypatch.setattr(fewest_terms, "MOST_WORK", 0)

    assert _planned() == [[*FOUR, "PE2", "PE3"], [], ["YY699"]]


def test_a_plan_is_exchanged_only_for_one_that_is_shorter(monkeypatch) -> None:
    """Whatever goes wrong on the way to the shorter plan, the student sees one that can be done."""
    _rows(*FOUR, "YY699", term=6)
    _electives(place_in_the_odd_half=True)
    monkeypatch.setattr(fewest_terms.LookAhead, "nearest", lambda _self, usual, *_rest: usual[:1])

    assert _planned() == [[*FOUR, "PE2", "PE3"], [], ["YY699"]]


# ── the rules hold in the shorter plan as well ───────────────────


def test_no_term_gets_more_than_18_hours() -> None:
    """With YY699 and one elective it would be 19."""
    _rows(*FOUR, term=6)
    _rows("YY699", term=6, hours=4)
    _electives(place_in_the_odd_half=True)

    assert _planned() == [[*FOUR, "PE2", "PE3"], [], ["YY699"]]


def test_nothing_is_taken_before_its_own_term() -> None:
    _rows("MA601", term=6)
    _rows("MA801", term=8)

    assert _planned() == [["MA601"], [], ["MA801"]]


def test_no_term_gets_an_elective_more_than_the_plan_has_there() -> None:
    """The plan has no elective in the odd half, so neither of the two can wait there."""
    _rows(*FOUR, "YY699", term=6)
    _electives(place_in_the_odd_half=False)

    assert _planned() == [[*FOUR, "PE2", "PE3"], [], ["YY699"]]


@pytest.mark.parametrize("need", ["MA601", "9(HOURS)"])
def test_nothing_is_taken_before_what_it_needs(need: str) -> None:
    """YY699 would fit into term 6 in place of an elective. What it needs is done only after it."""
    _rows(*FOUR, "YY699", term=6)
    _electives(place_in_the_odd_half=True)
    _needs("YY699", need)

    first, second, third = _planned()

    assert "YY699" not in first + second
    assert third == ["YY699"]


def test_the_hours_done_so_far_count() -> None:
    """PE1 is passed: 3 hours. YY699 needs them, and can be taken at once."""
    _rows(*FOUR, "YY699", term=6)
    _electives(place_in_the_odd_half=True)
    _needs("YY699", "3(HOURS)")

    assert _planned() == [[*FOUR, "PE2", "YY699"], ["PE3"]]


def test_what_is_needed_from_outside_the_plan_can_be_passed() -> None:
    """YY699 needs OUT101, and the student has it. PE1 is passed: what it needed is over."""
    _rows(*FOUR, "YY699", term=6)
    _electives(place_in_the_odd_half=True)
    Course.objects.create(course_code="OUT101", description="Outside the plan", credit_hours=3)
    _pass("OUT101")
    _needs("YY699", "OUT101")
    _needs("PE1", "OUT102")

    assert _planned() == [[*FOUR, "PE2", "YY699"], ["PE3"]]


def test_a_plan_that_cannot_be_finished_does_not_look_as_if_it_could() -> None:
    """YY699 needs a course that is not in the plan, and the student has not passed it."""
    _rows("MA601", "YY699", term=6)
    _needs("YY699", "OUT101")

    report = build_graduation_report(SID, YEAR, TERM, planning_baseline_kind=REGISTERED_TIMETABLE)

    assert report["simulation_completed"] is False
    assert report["estimated_additional_terms"] is None
    assert all("YY699" not in term["course_codes"] for term in report["term_plan"])


def test_project_two_still_follows_project_one_at_once() -> None:
    """Project I is taken now, long before the plan has it, so Project II is due in the next term:
    before its own term, and in the other half of the year. The electives make room for it."""
    _rows("GP491", term=8, hours=2, name="GRADUATION PROJECT I")
    _rows("GP492", term=9, name="GRADUATION PROJECT II")
    _needs("GP492", "GP491")
    _rows("MA601", "MA602", "MA603", "YY699", term=6)
    _electives(place_in_the_odd_half=True)
    section = TermSection.objects.create(
        academic_year=str(YEAR),
        term=str(TERM),
        course_code="GP491",
        course_number="GP491",
        course_key="GP491",
        course_name="GRADUATION PROJECT I",
        section="M1",
        available_capacity=30,
        registered_count=10,
    )
    StudentTermSection.objects.create(
        student_id=SID,
        academic_year=str(YEAR),
        term=str(TERM),
        term_section=section,
        source="scraper_timetable",
    )

    assert _planned() == [["GP492", "MA601", "MA602", "MA603", "PE2", "YY699"], ["PE3"]]


def test_the_hours_of_a_term_are_those_that_were_asked_for() -> None:
    _rows(*FOUR, "YY699", term=6)
    _electives(place_in_the_odd_half=True)

    # 15 hours: the four and one more now, and the last of the even half in term 8.
    assert _planned(max_credits_per_term=15) == [[*FOUR, "PE2"], ["PE3"], ["YY699"]]


def test_the_forecasts_of_one_request_are_kept_apart() -> None:
    """A list for the staff keeps what it has worked out, for hundreds of students. Another limit of
    hours is another question, and so is another plan with the same courses."""
    _rows(*FOUR, "YY699", term=6)
    _electives(place_in_the_odd_half=True)
    _student(SID + 1, "FWU")
    _rows(*FOUR, "YY699", term=6, program="FWU")
    _rows("PE2", "PE3", term=6, kind=PROGRAM, program="FWU")
    request: dict[object, object] = {}

    assert _planned(_query_cache=request) == [[*FOUR, "PE2", "YY699"], ["PE3"]]
    assert _planned(_query_cache=request, max_credits_per_term=15) == [
        [*FOUR, "PE2"],
        ["PE3"],
        ["YY699"],
    ]
    # This plan has no elective in the odd half.
    assert _planned(_query_cache=request, sid=SID + 1) == [[*FOUR, "PE2", "PE3"], [], ["YY699"]]


def test_the_forecasts_of_one_request_share_what_was_worked_out(monkeypatch) -> None:
    """The best registration for a student is the best of up to a thousand forecasts."""
    _rows(*FOUR, "YY699", term=6)
    _electives(place_in_the_odd_half=True)
    made: list[int] = []

    class Counted(fewest_terms.LookAhead):
        def __init__(self, *args, **kwargs) -> None:
            made.append(1)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(student_graduation, "LookAhead", Counted)
    request: dict[object, object] = {}

    for _ in range(3):
        assert _planned(_query_cache=request) == [[*FOUR, "PE2", "YY699"], ["PE3"]]

    assert len(made) == 1


def test_the_list_of_recommended_courses_stays_as_it_is() -> None:
    """The forecast looks ahead for the terms after the coming one. The courses it recommends for the
    coming one are the recommender's, also where others would end sooner."""
    four = ["NN501", "NN502", "NN503", "NN504"]
    _rows(*four, "YY599", term=5)
    _rows("PE1", term=6, kind=PROGRAM)
    _rows("PE2", "PE3", term=5, kind=PROGRAM)
    _pass("PE1")

    report = build_graduation_report(
        SID, YEAR, TERM, planning_baseline_kind=RECOMMENDED_CURRENT_TERM
    )

    recommended = [c["code"] for c in report["planning_baseline_courses_assumed_passed"]]
    assert recommended == [*four, "PE2", "PE3"]
    assert [term["course_codes"] for term in report["term_plan"]] == [[], ["YY599"]]
