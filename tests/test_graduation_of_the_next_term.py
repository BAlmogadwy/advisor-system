"""A forecast that starts in the term being planned, while the one before it is still running.

What is studied now is done by then: it opens courses, its hours count, and it fills the rows it
is taken for. Nothing of it is taken twice, and the date is that of a forecast that starts now.
"""

from __future__ import annotations

import re

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client

from core.models import (
    Course,
    ElectiveCourse,
    ElectiveTermMapping,
    StudentCourse,
    StudentTermSection,
    TermSection,
    TermSectionProgram,
)
from core.services.academic_settings import save_defaults
from core.services.mapped_electives import name_electives
from core.services.planner_graduation import compare_planner_graduation
from core.services.rbac import ROLE_SUPER_ADMIN, ensure_role_groups
from core.services.student_graduation import (
    RECOMMENDED_CURRENT_TERM,
    REGISTERED_TIMETABLE,
    build_graduation_report,
)
from tests import test_elective_row_filling as plan

pytestmark = pytest.mark.django_db

SID, YEAR, NOW, NEXT = plan.SID, plan.YEAR, plan.TERM, 2
#: Five courses of the plan, and two that fill its elective rows ER1 and ERFE1.
TAKEN_NOW = {"ER201", "ER202", "ER203", "ER204", "ER205", "ER463", "GS303"}


@pytest.fixture(autouse=True)
def _the_next_term_is_planned() -> None:
    """All that is left after this term is the training, ER490, which asks for its 18 hours."""
    save_defaults(YEAR, NEXT, YEAR, NOW)
    plan._zero_slack_term()


def _forecast(term: int, kind: str = RECOMMENDED_CURRENT_TERM) -> dict:
    return build_graduation_report(SID, YEAR, term, planning_baseline_kind=kind)


def _start(report: dict) -> list[str]:
    """The courses of the term the forecast starts in."""
    return [one["code"] for one in report["planning_baseline_courses_assumed_passed"]]


def _offer(code: str, term: int, label: str = "M1") -> TermSection:
    section = TermSection.objects.create(
        academic_year=str(YEAR),
        term=str(term),
        course_code=code,
        course_key=code,
        course_name="Cooperative Training" if code == "ER490" else f"Course {code}",
        section=label,
    )
    TermSectionProgram.objects.create(term_section=section, program=plan.PROG)
    return section


def _register(section: TermSection) -> None:
    StudentTermSection.objects.create(
        student_id=SID,
        academic_year=section.academic_year,
        term=section.term,
        term_section=section,
        source="scraper_timetable",
    )


def test_it_starts_from_what_is_taken_now() -> None:
    now, then = _forecast(NOW, REGISTERED_TIMETABLE), _forecast(NEXT)
    studied = then["studied_before_planning_baseline"]

    assert now["studied_before_planning_baseline"]["courses"] == []
    assert (studied["academic_year"], studied["term"]) == (str(YEAR), str(NOW))
    assert {course["code"] for course in studied["courses"]} == TAKEN_NOW
    # Both electives' rows are done by then, at the plan's hours, and only the training is left.
    assert (_start(then), then["term_plan"]) == (["ER490"], [])
    assert then["scenario_credit_seed"] == now["scenario_credit_seed"] + 6 == plan.PLAN_TOTAL
    # The same date, said from a term later.
    assert now["estimated_terms_including_planning_baseline"] == 2
    assert then["estimated_terms_including_planning_baseline"] == 1


def test_it_counts_what_is_registered_for_that_term_and_not_for_this_one() -> None:
    before = _forecast(NEXT, REGISTERED_TIMETABLE)
    _register(_offer("ER490", NEXT))
    after = _forecast(NEXT, REGISTERED_TIMETABLE)

    # The training is a course of the second term of a year: not registered, it waits a year.
    assert (_start(before), plan._planned(before)) == ([], {"ER490": 2})
    assert (_start(after), after["term_plan"]) == (["ER490"], [])


def test_the_planner_compares_options_on_the_same_record() -> None:
    offered = {term: _offer("ER490", term) for term in (NOW, NEXT)}

    def compare(term: int, section: TermSection) -> dict:
        option = {
            "name": "A",
            "mappings": [{"term_section_id": section.pk, "course_key": "ER490"}],
        }
        result = compare_planner_graduation(student_id=SID, year=YEAR, term=term, options=[option])
        return result["options"]["A"]

    then = compare(NEXT, offered[NEXT])
    assert (then["status"], then["terms_including_planning_term"]) == ("complete", 1)
    # This term its 18 hours are not there yet; and a class of this term is none of the next.
    assert compare(NOW, offered[NOW])["status"] == "unavailable"
    assert compare(NEXT, offered[NOW])["status"] == "unavailable"


def test_an_elective_taken_now_keeps_the_name_it_has_now() -> None:
    """ER1 is ER463 this term, and another course in the next."""
    other = ElectiveCourse.objects.create(
        programme=plan.PROG, course_code="ER470", course_name="Vision", credit_hours=3
    )
    for term, elective in (
        (NOW, ElectiveCourse.objects.get(course_code="ER463")),
        (NEXT, other),
    ):
        ElectiveTermMapping.objects.create(
            academic_year=str(YEAR),
            term=term,
            programme=plan.PROG,
            placeholder_code="ER1",
            elective=elective,
        )
    slot = {"code": "ER1", "name": "Program Elective I"}
    report = {
        "rows": [slot],
        "in_progress": [{**slot, "status": "studying"}],
        "studied_before_planning_baseline": {
            "academic_year": str(YEAR),
            "term": str(NOW),
            "courses": [{**slot, "status": "studying"}],
        },
    }

    def names(row: dict) -> list[str]:
        return [one["course_code"] for one in row["electives"]]

    # Its row is marked as in progress, as the resolver does it.
    row, _ = Course.objects.get_or_create(
        course_code="ER1", defaults={"description": "Program Elective I", "credit_hours": 3}
    )
    taken, _ = Course.objects.get_or_create(
        course_code="ER463", defaults={"description": "Data Mining", "credit_hours": 3}
    )
    for course in (row, taken):
        StudentCourse.objects.create(student_id=SID, course=course, status="studying")
    named = name_electives(report, SID, YEAR, NEXT)

    assert names(named["studied_before_planning_baseline"]["courses"][0]) == ["ER463"]
    assert names(named["in_progress"][0]) == ["ER463"]
    assert names(named["rows"][0]) == ["ER470"]


@pytest.mark.parametrize("language", ["en", "ar"])
def test_the_staff_page_names_the_courses_it_counts_on(language: str) -> None:
    ensure_role_groups()
    user = User.objects.create_user(username="next-term-staff")
    user.groups.add(Group.objects.get(name=ROLE_SUPER_ADMIN))
    client = Client(SERVER_NAME="localhost", headers={"accept-language": language})
    client.force_login(user)

    def counted_on(baseline: str) -> set[str] | None:
        address = f"/graduation-planning/students/{SID}/"
        page = client.get(address, {"baseline": baseline}).content.decode()
        assert f'<html lang="{language}"' in page
        said = re.search(r'<p id="agStudiedNow">(.*?)</p>', page, re.S)
        return set(re.findall(r"<bdi[^>]*>([^<]+)</bdi>", said[1])) if said else None

    assert counted_on("recommended_current_term") == {f"{YEAR}/{NOW}", *TAKEN_NOW}
    # What the student is registered in now starts now.
    assert counted_on("registered_timetable") is None
