"""GSE and FE rows are planned in either main term, in the hours a term has left.

OWNER, 2026-12-27: "GSE and FE but not program electives". The forecast planned every
elective row only in the odd or even term of the plan. Of the 1,901 GSE and FE
registrations of 1448/1, 344 were in the other term, and 160 of 3,965 students were
shown a later finish than the rule gives.

The student joined in 1446, so 1448/1 is plan term 5 and the first simulated term is
plan term 6.
"""

from __future__ import annotations

import pytest

from core.models import Course, Prerequisite, ProgrammeRequirement, Student
from core.services.student_graduation import REGISTERED_TIMETABLE, build_graduation_report

pytestmark = pytest.mark.django_db

PROG = "ETE"
YEAR, TERM = 1448, 1
SID = 4_690_301
UNIVERSITY, FREE, PROGRAM, MANDATORY = (
    "University Elective",
    "Free Elective",
    "Program Elective",
    "Mandatory",
)


@pytest.fixture(autouse=True)
def _student() -> None:
    Student.objects.create(
        student_id=SID,
        registration_no=str(SID),
        name="Either term student",
        program=PROG,
        section="M",
        status="active",
        total_earned_credits=0,
        current_registered_credits=0,
    )


def _row(code: str, kind: str, *, term: int, hours: int = 2) -> None:
    Course.objects.create(course_code=code, description=code, credit_hours=hours)
    ProgrammeRequirement.objects.create(
        program=PROG,
        course_code=code,
        course_name=f"Course {code}",
        type=kind,
        programme_term=term,
        credit_hours=hours,
    )


def _planned() -> list[list[str]]:
    report = build_graduation_report(SID, YEAR, TERM, planning_baseline_kind=REGISTERED_TIMETABLE)
    assert report["simulation_completed"] is True
    assert report["estimated_additional_terms"] == len(report["term_plan"])
    assert all(term["credits"] <= 18 for term in report["term_plan"])
    return [term["course_codes"] for term in report["term_plan"]]


@pytest.mark.parametrize("kind", [UNIVERSITY, FREE])
def test_an_overdue_university_or_free_elective_is_planned_in_the_very_next_term(kind: str) -> None:
    """Due in plan term 5, and the next term is 6: it does not wait for term 7."""
    _row("EL1", kind, term=5)

    assert _planned() == [["EL1"]]


@pytest.mark.parametrize("kind", [PROGRAM, MANDATORY])
def test_a_programme_elective_or_required_course_keeps_the_term_of_the_plan(kind: str) -> None:
    _row("EL1", kind, term=5)

    assert _planned() == [[], ["EL1"]]


@pytest.mark.parametrize("kind", [UNIVERSITY, FREE])
def test_a_university_or_free_elective_is_never_planned_before_its_own_term(kind: str) -> None:
    _row("EL1", kind, term=7)

    assert _planned() == [[], ["EL1"]]


@pytest.mark.parametrize("due", [4, 5, 6])
def test_it_gives_way_to_a_required_course_whatever_term_it_is_due(due: int) -> None:
    """Six courses fill term 6. GSE1 waits one term; a course it pushed out would wait two."""
    courses = [f"MA60{number}" for number in range(1, 7)]
    for code in courses:
        _row(code, MANDATORY, term=6, hours=3)
    _row("GSE1", UNIVERSITY, term=due)

    assert _planned() == [courses, ["GSE1"]]


def test_the_row_due_first_takes_the_hours_that_are_left() -> None:
    """16 hours of courses leave 2: one elective now, the other in the next term."""
    for number in range(1, 5):
        _row(f"MA60{number}", MANDATORY, term=6, hours=4)
    _row("FE1", FREE, term=6)
    _row("GSE1", UNIVERSITY, term=5)

    first, second = _planned()

    assert first[-1] == "GSE1" and "FE1" not in first
    assert second == ["FE1"]


def test_a_smaller_row_takes_the_hours_a_larger_one_does_not_fit_in() -> None:
    for number in range(1, 5):
        _row(f"MA60{number}", MANDATORY, term=6, hours=4)
    _row("FE1", FREE, term=4, hours=3)
    _row("GSE1", UNIVERSITY, term=5)

    first, second = _planned()

    assert first[-1] == "GSE1"
    assert second == ["FE1"]


def test_the_hours_kept_for_project_two_are_not_left_over() -> None:
    """Project II (3) and 14 hours of courses leave 1: GSE1 waits, though it is overdue."""
    _row("GP491", MANDATORY, term=5)
    _row("GP492", MANDATORY, term=6, hours=3)
    ProgrammeRequirement.objects.filter(course_code="GP491").update(
        course_name="GRADUATION PROJECT I"
    )
    ProgrammeRequirement.objects.filter(course_code="GP492").update(
        course_name="GRADUATION PROJECT II"
    )
    Prerequisite.objects.create(program=PROG, course_code="GP492", prerequisite_course_code="GP491")
    for number, hours in enumerate((4, 4, 3, 3), start=1):
        _row(f"MA80{number}", MANDATORY, term=8, hours=hours)
    _row("GSE1", UNIVERSITY, term=8)

    planned = _planned()

    # Project I waits for plan term 7, Project II comes at once after it, in term 8.
    assert planned[1] == ["GP491"]
    assert planned[2] == ["GP492", "MA801", "MA802", "MA803", "MA804"]
    assert planned[3] == ["GSE1"]


def test_its_own_prerequisites_still_come_first() -> None:
    _row("MA601", MANDATORY, term=6, hours=3)
    _row("GSE1", UNIVERSITY, term=5)
    Prerequisite.objects.create(program=PROG, course_code="GSE1", prerequisite_course_code="MA601")

    assert _planned() == [["MA601"], ["GSE1"]]


def test_the_report_states_the_rule() -> None:
    _row("GSE1", UNIVERSITY, term=5)

    report = build_graduation_report(SID, YEAR, TERM, planning_baseline_kind=REGISTERED_TIMETABLE)

    assert [line for line in report["simulation_assumptions"] if "either main term" in line] == [
        "University and free electives can be taken in either main term; programme electives "
        "and required courses in the odd or even term of the plan."
    ]
