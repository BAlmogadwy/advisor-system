"""A forecast that starts in the term being planned, while the one before it is still running.

What is studied now is done by then: it opens courses, its hours count, and it fills the rows it
is taken for. Nothing of it is taken twice, and the date is that of a forecast that starts now.
"""

from __future__ import annotations

import re

import pytest
from bs4 import BeautifulSoup
from django.contrib.auth.models import Group, User
from django.test import Client

from core.models import (
    Course,
    ElectiveCourse,
    Prerequisite,
    ProgrammeRequirement,
    Student,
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
    build_graduation_must_have_scenario,
    build_graduation_report,
    build_graduation_what_if,
)
from tests import test_elective_row_filling as plan
from tests.electives_support import map_elective
from tests.student_planner_support import student_client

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


def _follow(code: str, before: str) -> None:
    """A course of the plan that asks for another."""
    plan._plan(code, f"Course {code}", 3, 7)
    Prerequisite.objects.create(
        program=plan.PROG, course_code=code, prerequisite_course_code=before
    )


def test_a_change_is_judged_by_the_record_the_term_starts_with() -> None:
    _follow("ER301", "ER201")
    _follow("ER302", "ER301")

    def refused(code: str, term: int) -> list[str]:
        report = build_graduation_what_if(
            SID,
            YEAR,
            term,
            planning_baseline_kind=REGISTERED_TIMETABLE,
            add_current_courses=[code],
        )
        return [error["kind"] for error in report["what_if"]["validation_errors"]]

    # ER201 is done by then, and so are the hours of the training.
    assert (refused("ER301", NEXT), refused("ER490", NEXT)) == ([], [])
    assert refused("ER302", NEXT) == ["ADDED_COURSE_PREREQUISITES_UNMET"]
    # What is studied now is counted already: a course of the plan, one outside it, and the row
    # that one is taken for.
    for code in ("ER201", "GS303", "ERFE1"):
        assert refused(code, NEXT) == ["ALREADY_STUDYING"]
    # In this term it is only being studied.
    assert "ADDED_COURSE_PREREQUISITES_UNMET" in refused("ER301", NOW)
    assert "ALREADY_STUDYING" not in refused("ER201", NOW)


@pytest.mark.parametrize("together", [False, True])
def test_a_course_that_must_be_taken_is_judged_by_it_too(together: bool) -> None:
    _follow("ER301", "ER201")
    # Passed long ago, and left out of the registrar's total. The plan has its three hours.
    plan._plan("ER101", "Course ER101", 3, 1)
    long_ago = Course.objects.create(course_code="ER101", description="ER101", credit_hours=3)
    StudentCourse.objects.create(student_id=SID, course=long_ago, status="passed")
    Prerequisite.objects.filter(course_code="ER490").update(prerequisite_course_code="21(HOURS)")
    baseline = _forecast(NEXT, REGISTERED_TIMETABLE)

    def require(code: str) -> dict:
        report = build_graduation_must_have_scenario(
            SID,
            YEAR,
            NEXT,
            baseline_report=baseline,
            must_have_courses=[code],
            allow_same_term_direct_prerequisites=together,
        )
        return report["what_if"]

    for code in ("ER301", "ER490"):
        what_if = require(code)
        assert what_if["validation_errors"] == []
        assert [course["code"] for course in what_if["added_must_have_courses"]] == [code]
        # ER201 is not taken again beside it, though the two may stand in one term.
        assert what_if["auto_added_prerequisites"] == []
    assert require("ER201")["validation_errors"] == [
        {"kind": "ALREADY_STUDYING", "course_code": "ER201"}
    ]
    # Hours that are in no row of the plan count too: the registrar's total alone has them.
    Student.objects.filter(student_id=SID).update(total_earned_credits=10)
    Prerequisite.objects.filter(course_code="ER490").update(prerequisite_course_code="28(HOURS)")
    assert require("ER490")["validation_errors"] == []


def test_an_elective_taken_now_keeps_the_name_it_has_now() -> None:
    """ER1 is ER463 this term, and another course in the next."""
    other = ElectiveCourse.objects.create(
        programme=plan.PROG, course_code="ER470", course_name="Vision", credit_hours=3
    )
    for term, elective in (
        (NOW, ElectiveCourse.objects.get(course_code="ER463")),
        (NEXT, other),
    ):
        map_elective(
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


def _staff_page(language: str, **asked: str) -> str:
    ensure_role_groups()
    user, _ = User.objects.get_or_create(username="next-term-staff")
    user.groups.add(Group.objects.get(name=ROLE_SUPER_ADMIN))
    client = Client(SERVER_NAME="localhost", headers={"accept-language": language})
    client.force_login(user)
    page = client.get(f"/graduation-planning/students/{SID}/", asked).content.decode()
    assert f'<html lang="{language}"' in page
    return page


@pytest.mark.parametrize(
    ("language", "sentence"),
    [
        ("en", "At the end of this term"),
        ("ar", "بنهاية هذا الفصل"),
    ],
)
def test_a_plan_that_ends_with_this_term_says_so(language: str, sentence: str) -> None:
    client = student_client(SID, SERVER_NAME="localhost", headers={"accept-language": language})

    def says_so() -> bool:
        page = client.get("/student/graduation/").content.decode()
        assert f'<html lang="{language}"' in page
        return sentence in page

    assert not says_so()  # The training is left.
    ProgrammeRequirement.objects.filter(program=plan.PROG, course_code="ER490").delete()
    assert _forecast(NEXT)["remaining_courses"] > 0
    assert says_so()


@pytest.mark.parametrize("language", ["en", "ar"])
def test_the_staff_page_names_the_courses_it_counts_on(language: str) -> None:
    def counted_on(baseline: str) -> set[str] | None:
        page = BeautifulSoup(_staff_page(language, baseline=baseline), "html.parser")
        term = page.select_one("#agStudiedNow")
        if term is None:
            return None
        name = f"الفصل {NOW}، {YEAR}" if language == "ar" else f"Term {NOW}, {YEAR}"
        assert term.h3.get_text(strip=True) == name
        # It stands before the term the forecast starts in, and is the one that runs.
        assert term.find_next_sibling("li")["id"] == "agStart"
        assert term.select_one(".ag-now")
        return {code.get_text() for code in term.select(".ag-code")}

    assert counted_on("recommended_current_term") == TAKEN_NOW
    # What the student is registered in now starts now.
    assert counted_on("registered_timetable") is None


@pytest.mark.parametrize(
    ("language", "taken", "refused"),
    [
        (
            "en",
            "Being taken now",
            "ER201 is being taken now, and is assumed passed before the starting term.",
        ),
        (
            "ar",
            "يدرسه الآن",
            "يدرس الطالب ER201 الآن، وهو مفترض الاجتياز قبل فصل البداية.",
        ),
    ],
)
def test_the_staff_page_offers_no_course_that_is_taken_now(
    language: str, taken: str, refused: str
) -> None:
    def offered(page: str) -> tuple[bool, bool]:
        """Whether ER201 can be picked, and whether the page says that it is taken now."""
        option = re.search(r'<option value="ER201"([^>]*)>(.*?)</option>', page, re.S)
        return "disabled" not in option[1], taken in option[2]

    def says(page: str) -> bool:
        return refused in " ".join(BeautifulSoup(page, "html.parser").get_text().split())

    page = _staff_page(language, baseline="recommended_current_term", must_have="ER201")
    assert (offered(page), says(page)) == ((False, True), True)
    # In this term's own forecast it is among the courses the forecast starts with.
    page = _staff_page(language, baseline="registered_timetable")
    assert (offered(page), says(page)) == ((False, False), False)
