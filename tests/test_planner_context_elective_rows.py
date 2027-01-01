"""The planner says which open elective row a registered course outside the plan counts for.

The owner's case (2026-11-28): a CS2 student registered in GS311 and GS333, two 2-credit
general-studies courses in no plan, was recommended FE1 "Free Elective" and GSE1 "University
Elective". The registrar posts such a course under the row's code once the grade lands, so the
rows are being met already. The forecast has known this since #285 (``elective_row_filling``);
the planner context asks the same policy, with the arguments the graduation report builds
(``registered_elective_rows_filled``), and tags each row it fills. The page shows the tag in keep
mode (tests/test_planner_board_fetch_browser.py).

Since 2027-01-01 the recommender leaves those rows out. They stay in the list of the plan with
the tag, so an adviser can still add one.

GS courses are university electives, so GS311 meets GSE1. GS333 finds no second University
Elective row open and is counted for the free one.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client

from core.models import (
    Course,
    ProgrammeRequirement,
    Student,
    StudentCourse,
    StudentTermSection,
    TermSection,
    TermSectionMeeting,
)
from core.services import elective_rows_taken
from core.services.elective_row_filling import BASIS_HOURS
from core.services.rbac import ROLE_SUPER_ADMIN, ensure_role_groups
from core.services.student_graduation import (
    REGISTERED_TIMETABLE,
    build_graduation_report,
    registered_elective_rows_filled,
)

pytestmark = pytest.mark.django_db

SID = 4612690
PROGRAM = "PLNFILL"
YEAR, TERM = "1448", "1"


def _staff_client() -> Client:
    ensure_role_groups()
    user = User.objects.create_user(username="planner-fill-staff")
    user.groups.add(Group.objects.get(name=ROLE_SUPER_ADMIN))
    client = Client(SERVER_NAME="localhost")
    client.force_login(user)
    return client


def _plan(code: str, name: str, hours: int, term: int, kind: str) -> None:
    ProgrammeRequirement.objects.create(
        program=PROGRAM,
        course_code=code,
        course_name=name,
        programme_term=term,
        credit_hours=hours,
        type=kind,
    )
    Course.objects.create(course_code=code, description=name, credit_hours=hours)


def _register(code: str, name: str, hours: int, day: str) -> None:
    Course.objects.get_or_create(
        course_code=code, defaults={"description": name, "credit_hours": hours}
    )
    section = TermSection.objects.create(
        academic_year=YEAR,
        term=TERM,
        course_key=code,
        course_code=code,
        course_number="",
        course_name=name,
        section="M1",
    )
    TermSectionMeeting.objects.create(
        term_section=section, day=day, start_time="09:00", end_time="10:15"
    )
    StudentTermSection.objects.create(
        student_id=SID,
        academic_year=YEAR,
        term=TERM,
        term_section=section,
        source="scraper_timetable",
    )


@pytest.fixture()
def filling_student() -> Student:
    """Registered in one plan course and in GS311 and GS333, which no plan lists."""
    student = Student.objects.create(
        student_id=SID,
        registration_no=str(SID),
        name="Planner Fill Student",
        program=PROGRAM,
        section="M",
        status="ACTIVE",
        total_earned_credits=64,
        current_registered_credits=7,
    )
    _plan("PF201", "Data Structures", 3, 5, "Mandatory")
    # A Mandatory row of the very hours of the two courses: never one they fill.
    _plan("PF210", "Discrete Structures", 2, 5, "Mandatory")
    _plan("FE1", "Free Elective", 2, 5, "Free Elective")
    _plan("GSE1", "University Elective", 2, 6, "University Elective")
    _register("PF201", "Data Structures", 3, "SUN")
    _register("GS311", "مهارات التواصل", 2, "MON")
    _register("GS333", "التفكير الناقد", 2, "TUE")
    return student


def _context(client: Client, monkeypatch: pytest.MonkeyPatch, recs: list[str]) -> Any:
    monkeypatch.setattr(
        "core.planner_views.recommend_next_courses", lambda *args, **kwargs: list(recs)
    )
    response = client.post(
        "/ops/planner/context/",
        data=json.dumps({"student_id": str(SID), "academic_year": YEAR, "term": TERM}),
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    return response.json()


def test_the_context_tags_the_elective_rows_the_registered_courses_fill(
    filling_student: Student, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = _context(_staff_client(), monkeypatch, ["FE1", "GSE1", "PF210"])

    tags = {rec["course_code"]: rec.get("filled_by") for rec in payload["recommendations"]}
    assert tags == {
        "FE1": {"course_code": "GS333", "basis": BASIS_HOURS},
        "GSE1": {"course_code": "GS311", "basis": BASIS_HOURS},
        # A Mandatory row is never one a course outside the plan counts for.
        "PF210": None,
    }
    # The same answer by row code, for the plan's own rows too.
    assert payload["elective_rows_filled"] == {
        "FE1": {"course_code": "GS333", "basis": BASIS_HOURS},
        "GSE1": {"course_code": "GS311", "basis": BASIS_HOURS},
    }
    # The tag is a hint, not a removal: what is recommended is the recommender's to say.
    assert [rec["course_code"] for rec in payload["recommendations"]] == ["FE1", "GSE1", "PF210"]


@pytest.mark.parametrize(("term", "asked_for"), [(TERM, "PF210"), ("2", "PF220")])
def test_the_rows_being_taken_are_not_recommended_and_keep_their_tag(
    filling_student: Student, monkeypatch: pytest.MonkeyPatch, term: str, asked_for: str
) -> None:
    """The recommender itself, not a stand-in. In another term the courses of the running one are
    no rows of the page's timetable, so they are marked and the page says it all the same. Both
    places need to know what is being taken, and the database is asked once."""
    asked: list[Any] = []
    read = elective_rows_taken._read
    monkeypatch.setattr(
        elective_rows_taken, "_read", lambda *said: asked.append(said) or read(*said)
    )
    _plan("PF220", "Operating Systems", 3, 6, "Mandatory")
    registered = Course.objects.get(course_code="PF201")
    StudentCourse.objects.create(student_id=SID, course=registered, status="studying")

    payload = (
        _staff_client()
        .post(
            "/ops/planner/context/",
            data=json.dumps({"student_id": str(SID), "academic_year": YEAR, "term": term}),
            content_type="application/json",
        )
        .json()
    )

    assert len(asked) == 1
    assert [rec["course_code"] for rec in payload["recommendations"]] == [asked_for]
    how = {"basis": BASIS_HOURS} if term == TERM else {"taken_now": True}
    assert payload["elective_rows_filled"] == {
        "FE1": {"course_code": "GS333", **how},
        "GSE1": {"course_code": "GS311", **how},
    }


def test_next_term_counts_its_course_for_a_row_nobody_is_taking_yet(
    filling_student: Student,
) -> None:
    """GS311 is being taken for GSE1. A GS course of the next term is for GSE2, as in the
    forecast, and not for GSE1 again."""
    StudentTermSection.objects.filter(term_section__course_key="GS333").delete()
    _plan("GSE2", "University Elective", 2, 7, "University Elective")
    Course.objects.create(course_code="GS341", description="GS341 NAME", credit_hours=2)
    section = TermSection.objects.create(
        academic_year=YEAR, term="2", course_key="GS341", course_code="GS341", section="M1"
    )
    StudentTermSection.objects.create(
        student_id=SID,
        academic_year=YEAR,
        term="2",
        term_section=section,
        source="scraper_timetable",
    )

    filling = registered_elective_rows_filled(SID, int(YEAR), 2)
    report = build_graduation_report(SID, int(YEAR), 2, planning_baseline_kind=REGISTERED_TIMETABLE)

    assert [(row.course_code, row.row_code) for row in filling.filled] == [("GS341", "GSE2")]
    assert [row.as_dict() for row in filling.filled] == report["baseline_elective_rows_filled"]


def test_the_planner_and_the_forecast_name_the_same_rows(filling_student: Student) -> None:
    report = build_graduation_report(
        SID, int(YEAR), int(TERM), planning_baseline_kind=REGISTERED_TIMETABLE
    )
    filling = registered_elective_rows_filled(SID, YEAR, TERM)

    assert [row.as_dict() for row in filling.filled] == report["baseline_elective_rows_filled"]
    assert [(row.course_code, row.row_code) for row in filling.filled] == [
        ("GS311", "GSE1"),
        ("GS333", "FE1"),
    ]


def test_without_registered_courses_outside_the_plan_nothing_is_tagged(
    filling_student: Student, monkeypatch: pytest.MonkeyPatch
) -> None:
    StudentTermSection.objects.filter(term_section__course_key__in=["GS311", "GS333"]).delete()

    payload = _context(_staff_client(), monkeypatch, ["FE1", "GSE1"])

    assert payload["elective_rows_filled"] == {}
    assert all("filled_by" not in rec for rec in payload["recommendations"])


def test_a_failing_hint_never_costs_the_student(
    filling_student: Student, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*args: object, **kwargs: object) -> None:
        raise RuntimeError("no plan today")

    monkeypatch.setattr("core.planner_views.registered_elective_rows_filled", broken)

    payload = _context(_staff_client(), monkeypatch, ["FE1"])

    assert payload["elective_rows_filled"] == {}
    assert [rec["course_code"] for rec in payload["recommendations"]] == ["FE1"]
