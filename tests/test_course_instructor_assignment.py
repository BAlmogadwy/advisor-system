"""The addresses of who may teach a course, the load report, and the names on the classes.

The lists themselves are in ``test_course_teachers.py``, the courses of a department in
``test_department_courses.py`` and the save in ``test_teacher_lists.py``.
"""

from __future__ import annotations

import json

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client

from core.models import (
    DeliveryBoard,
    ElectiveCourse,
    Instructor,
    ProgrammeRequirement,
    SectionPlacement,
    TermSection,
    TermSectionMeeting,
    TimetableScenario,
)
from core.services.course_instructor_assignment import reconcile_scenario_instructors
from core.services.rbac import ROLE_SUPER_ADMIN, ensure_role_groups
from core.services.timetable_pr4_instructor import build_section_instructor_ids
from tests.electives_support import map_elective
from tests.teachers_support import SET_URL, edited_list, name_teachers, teachers_now

LIST_URL = "/ops/instructors/course-assignments/"
REPORT_URL = "/ops/instructors/load-report/"


def _instructor(name: str, **kw) -> Instructor:
    from core.services.timetable_pr4_instructor import normalise_instructor

    return Instructor.objects.create(
        full_name=name, normalised_name=normalise_instructor(name), **kw
    )


def _req(program: str, code: str, term: int = 1, credit: int = 3) -> None:
    ProgrammeRequirement.objects.create(
        program=program,
        course_code=code,
        course_name=f"{code} name",
        programme_term=term,
        credit_hours=credit,
    )


def _admin_client() -> Client:
    ensure_role_groups()
    user, _ = User.objects.get_or_create(username="ci-admin")
    user.groups.clear()
    user.groups.add(Group.objects.get(name=ROLE_SUPER_ADMIN))
    http = Client()
    http.force_login(user)
    return http


def _courses(http: Client, department: str, **asked) -> dict[str, dict]:
    """What the page "Instructors" gets of a department's men, by the code of the course."""
    answer = http.get(LIST_URL, {"department": department, "section": "M", **asked})
    assert answer.status_code == 200, answer.content
    return {one["course_code"]: one for one in answer.json()["courses"]}


# ── The courses of a department ──────────────────────────────────


@pytest.mark.django_db
def test_every_course_is_there_with_its_teachers_or_without() -> None:
    http = _admin_client()
    _req("AI", "AI113")
    _req("AI", "AI212")
    a = _instructor("Dr A")
    name_teachers("AI", "AI113", "M", [a.pk])

    courses = _courses(http, "AIDS")
    assert [one["full_name"] for one in courses["AI113"]["instructors"]] == ["Dr A"]
    assert courses["AI212"]["instructors"] == []
    answer = http.get(LIST_URL, {"department": "AIDS", "section": "M"}).json()
    assert {key: answer[key] for key in ("department", "section", "may_change")} == {
        "department": "AIDS",
        "section": "M",
        "may_change": True,
    }


@pytest.mark.django_db
def test_a_teacher_of_an_elective_is_there_in_every_term() -> None:
    """Offered or not in the term that is asked for."""
    http = _admin_client()
    _req("IS", "IS1", term=8)
    elective = ElectiveCourse.objects.create(
        programme="", course_code="IS481", course_name="IS481 name", credit_hours=3
    )
    map_elective(
        academic_year="1448", term=1, programme="IS", placeholder_code="IS1", elective=elective
    )
    name_teachers("IS", "IS481", "M", [_instructor("Dr IS").pk])
    for term in (1, 2):
        row = _courses(http, "IS", year=1448, term=term)["IS481"]
        assert [one["full_name"] for one in row["instructors"]] == ["Dr IS"]
        assert row["offered_this_term"] is (term == 1)


@pytest.mark.django_db
def test_the_page_names_a_teacher_and_takes_them_out_again() -> None:
    """The whole save is in ``test_teacher_lists.py``."""
    http = _admin_client()
    _req("AI", "AI113")
    a = _instructor("Dr A")
    for entries in ([{"id": a.pk}], []):
        saved = http.post(
            SET_URL,
            data=json.dumps({"section": "M", "lists": [edited_list("AI", "AI113", entries)]}),
            content_type="application/json",
        )
        assert saved.status_code == 200
        assert len(teachers_now("AI", "AI113")) == len(entries)


@pytest.mark.django_db
def test_rbac_denies_non_advisor() -> None:
    ensure_role_groups()
    user, _ = User.objects.get_or_create(username="ci-nobody")
    user.groups.clear()
    http = Client()
    http.force_login(user)
    r = http.get(LIST_URL, {"department": "AIDS", "section": "M"})
    assert r.status_code in (403, 302)


# ── The load report ──────────────────────────────────────────────


@pytest.mark.django_db
def test_load_report_course_level() -> None:
    http = _admin_client()
    _req("AI", "AI113", credit=3)
    _req("AI", "AI212", credit=4)
    a = _instructor("Dr Load", max_weekly_hours=5)
    name_teachers("AI", "AI113", "M", [a.pk])
    name_teachers("AI", "AI212", "M", [a.pk])
    r = http.get(REPORT_URL)
    assert r.status_code == 200
    row = next(x for x in r.json()["rows"] if x["instructor_id"] == a.pk)
    assert row["course_count"] == 2
    assert row["total_credit_hours"] == 7
    assert row["load_status"] == "over"  # 7 > 5


@pytest.mark.django_db
def test_load_report_counts_a_course_once_for_each_list() -> None:
    """One for the men and one for the women, and for another college's course one for each
    department. Two plans of a department are no two lists."""
    http = _admin_client()
    for program, code in (("AI", "AI113"), ("DS", "AI113"), ("AI", "MATH101"), ("IS", "MATH101")):
        _req(program, code)
    a = _instructor("Dr Load", max_weekly_hours=12)
    for program, code, side in (
        ("AI", "AI113", "M"),
        ("AI", "AI113", "F"),
        ("AI", "MATH101", "M"),
        ("IS", "MATH101", "M"),
    ):
        name_teachers(program, code, side, [a.pk])

    (row,) = http.get(REPORT_URL).json()["rows"]
    for_whom = [
        (one["course_code"], one["section"], (one["students_of"] or {}).get("name"))
        for one in row["courses"]
    ]
    assert for_whom == [
        ("AI113", "M", None),
        ("MATH101", "M", "AI and Data Science"),
        ("MATH101", "M", "Information Systems"),
        ("AI113", "F", None),
    ]
    assert (row["course_count"], row["distinct_courses"]) == (4, 2)
    assert (row["total_credit_hours"], row["load_status"]) == (12, "at")
    (women,) = http.get(REPORT_URL, {"section": "F"}).json()["rows"]
    assert (women["course_count"], women["total_credit_hours"]) == (1, 3)


# ── Planner integration ──────────────────────────────────────────


@pytest.mark.django_db
def test_autoplace_write_through_and_links(settings) -> None:
    """generate populates scenario.gender/programs; autoplace fans the main teacher's
    name into meetings; build_section_instructor_ids resolves section→instructor from
    the lists of who may teach a course."""
    sc = TimetableScenario.objects.create(
        academic_year="1448", term="1", name="AI M T1", gender="M", programs=["AI"]
    )
    instr = _instructor("Dr Course")
    name_teachers("AI", "AI113", "M", [instr.pk])
    ts = TermSection.objects.create(
        scenario=sc, course_key="AI113", course_code="AI113", course_number="113", section="S1"
    )
    TermSectionMeeting.objects.create(
        term_section=ts, day="SUN", start_time="09:00", end_time="10:15"
    )

    # links-keyed resolution
    settings.TIMETABLE_INSTRUCTOR_LINKS_ENABLED = True
    mapping = build_section_instructor_ids(sc)
    assert mapping == {"AI113|S1": {instr.pk}}

    # reconcile fans the name into the meeting display cache
    updated = reconcile_scenario_instructors(sc)
    assert updated == 1
    assert ts.meetings.first().instructor == "Dr Course"


@pytest.mark.django_db
def test_build_section_instructor_ids_empty_without_gender() -> None:
    sc = TimetableScenario.objects.create(
        academic_year="1448", term="1", name="x", gender="", programs=["AI"]
    )
    assert build_section_instructor_ids(sc) == {}


@pytest.mark.django_db
def test_solver_persist_refans_instructor() -> None:
    """A solver persist deletes + recreates meeting rows with a blank instructor.
    It MUST re-fan the name of the course's main teacher, or a CP-SAT-backed build
    (full rebuild / optimal / V2 polish) silently drops the greedy write-through
    and the Instructors export sheet goes blank — the bug this guards against.
    """
    from core.services.timetable_solver import persist_solver_result

    sc = TimetableScenario.objects.create(
        academic_year="1448", term="1", name="AI M T1", gender="M", programs=["AI"]
    )
    board = DeliveryBoard.objects.create(scenario=sc, label="T1", nominal_term=1, program="AI")
    instr = _instructor("Dr Solver")
    name_teachers("AI", "AI113", "M", [instr.pk])

    # Greedy already placed the section and wrote the primary's name on it.
    ts = TermSection.objects.create(
        scenario=sc,
        course_key="AI113",
        course_code="AI113",
        course_number="113",
        section="S1",
        source_tag="tw_auto",
    )
    TermSectionMeeting.objects.create(
        term_section=ts, day="SUN", start_time="09:00", end_time="10:15", instructor="Dr Solver"
    )
    SectionPlacement.objects.create(
        board=board, term_section=ts, day="SUN", start_time="09:00", end_time="10:15", room="R1"
    )

    # CP-SAT relocates the section; persist wipes the old meeting and recreates it.
    persist_solver_result(
        board.id,
        {
            "status": "feasible",
            "placements": [
                {
                    "course_code": "AI113",
                    "display_code": "AI113",
                    "section": "S1",
                    "course_name": "AI113",
                    "meetings": [{"day": "MON", "start": "11:00", "end": "12:15"}],
                }
            ],
        },
    )

    meeting = TermSectionMeeting.objects.get(term_section=ts)
    assert meeting.day == "MON"  # the relocation persisted...
    assert meeting.instructor == "Dr Solver"  # ...and the write-through survived it


@pytest.mark.django_db
def test_solver_persist_leaves_unassigned_course_blank() -> None:
    """Re-fan is a no-op for a course with no active primary link — the meeting
    stays blank rather than borrowing some other course's instructor.
    """
    from core.services.timetable_solver import persist_solver_result

    sc = TimetableScenario.objects.create(
        academic_year="1448", term="1", name="AI M T1", gender="M", programs=["AI"]
    )
    board = DeliveryBoard.objects.create(scenario=sc, label="T1", nominal_term=1, program="AI")
    # AI113 has an instructor; AI999 (the one we persist) does not.
    name_teachers("AI", "AI113", "M", [_instructor("Dr Solver").pk])

    persist_solver_result(
        board.id,
        {
            "status": "feasible",
            "placements": [
                {
                    "course_code": "AI999",
                    "display_code": "AI999",
                    "section": "S1",
                    "course_name": "AI999",
                    "meetings": [{"day": "MON", "start": "11:00", "end": "12:15"}],
                }
            ],
        },
    )

    meeting = TermSectionMeeting.objects.get(term_section__course_key="AI999")
    assert meeting.instructor == ""
