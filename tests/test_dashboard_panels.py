"""What the panels of the dashboard are handed by the server, beside what the reports have always
said: who a student is and how a course is called, in the reader's language. Nothing of a report
itself changes by it. How the panels look and work is tested in `test_dashboard_panels_browser`.
"""

from __future__ import annotations

import re

import pytest
from django.contrib.auth.models import Group, User
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from core.models import (
    Course,
    Department,
    ElectiveCourse,
    Prerequisite,
    Programme,
    ProgrammeRequirement,
    Student,
    StudentCourse,
)
from core.report_views import _eligible_for_a_page
from core.services.academic_settings import save_defaults
from core.services.rbac import ROLE_ADVISOR, ROLE_SUPER_ADMIN, ensure_role_groups
from tests.electives_support import map_elective
from tests.request_demand_support import section

pytestmark = pytest.mark.django_db

SID = 4_590_001
ARABIC = {"CS101": "مقدمة في الحاسب (1)", "CS468": "مقدمة في المعلوماتية الحيوية (2)"}


@pytest.fixture(autouse=True)
def _college():
    save_defaults(1448, 1, 1448, 1)
    for code, name, term, kind in (
        ("CS101", "INTRODUCTION TO COMPUTING", 1, "Mandatory"),
        ("CS102", "WEB DEVELOPMENT", 2, "Mandatory"),
        ("CS1", "PROGRAM ELECTIVE COURSE I", 3, "Program Elective"),
    ):
        ProgrammeRequirement.objects.create(
            program="CS", course_code=code, course_name=name, programme_term=term,
            credit_hours=3, type=kind,
        )  # fmt: skip
        Course.objects.create(course_code=code, description=name, credit_hours=3)
    map_elective(
        academic_year="1448", term=1, programme="CS", placeholder_code="CS1",
        elective=ElectiveCourse.objects.create(
            programme="CS", course_code="CS468", course_name="INTRODUCTION TO BIOINFORMATICS",
            credit_hours=3, prerequisites_csv="",
        ),
    )  # fmt: skip
    for code, name in ARABIC.items():
        one = section(code, "M1")
        # As the registrar writes it.
        one.course_name = name.replace("(", "( ").replace(")", " )")
        one.save()
    Student.objects.create(
        student_id=SID, name="ABDULRAHMAN ALSUBAIE", program="CS", section="M",
        status="ACTIVE WITH ACADEMIC WARNING 2", gpa=1.955, total_earned_credits=30,
        current_registered_credits=None,
    )  # fmt: skip
    StudentCourse.objects.create(
        student_id=SID, course=Course.objects.get(course_code="CS101"), status="passed"
    )


@pytest.fixture(name="staff")
def _staff() -> Client:
    ensure_role_groups()
    user = User.objects.create_user(username="panels")
    user.groups.add(Group.objects.get(name=ROLE_SUPER_ADMIN))
    client = Client(SERVER_NAME="localhost")
    client.force_login(user)
    return client


def asked(client: Client, address: str, language: str = "en", **query: object) -> dict:
    answer = client.get(address, query, headers={"accept-language": language})
    assert answer.status_code == 200, answer.content
    return answer.json()


def test_a_plan_says_who_the_student_is(staff):
    assert asked(staff, "/report/student-plan/", student_id=SID)["student"] == {
        "name": "Abdulrahman Alsubaie",
        "gpa": "1.96",
        "earned": 30,
        "registered": 0,
        "standing": "Academic warning 2",
    }
    Student.objects.filter(pk=SID).update(gpa=None, status="ACTIVE")
    arabic = asked(staff, "/report/student-plan/", "ar", student_id=SID)["student"]
    assert (arabic["gpa"], arabic["standing"]) == (None, "")


@pytest.mark.parametrize(
    ("language", "names", "elective"),
    [
        (
            "en",
            ["Introduction to Computing", "Web Development", "Program Elective Course I"],
            "Introduction to Bioinformatics",
        ),
        # A course nobody has an Arabic name for keeps the one of the plan.
        ("ar", [ARABIC["CS101"], "Web Development", "Program Elective Course I"], ARABIC["CS468"]),
    ],
)
def test_the_courses_of_a_plan_are_called_as_the_reader_reads(staff, language, names, elective):
    plan = asked(staff, "/report/student-plan/", language, student_id=SID)
    courses = [course for term in plan["terms"] for course in term["courses"]]
    assert [course["course_name"] for course in courses] == names
    assert [one["course_name"] for one in courses[2]["electives"]] == [elective]
    programme = asked(staff, "/report/program-plan/", language, program="CS")["items"]
    assert [one["name"] for one in programme] == names
    assert [one["name"] for one in programme[2]["electives"]] == [elective]
    # The plan is what it is without them.
    assert [(course["course_code"], course["status"]) for course in courses] == [
        ("CS101", "passed"),
        ("CS102", "not_taken"),
        ("CS1", "not_taken"),
    ]


# ── Who may take a course ──


@pytest.fixture(name="open_course")
def _open_course() -> None:
    """CS102 after CS101, before CS201 and after 20 hours; CS468 is an elective of no term."""
    for code, before in (("CS102", "CS101,20(HOURS)"), ("CS201", "CS102"), ("CS468", "CS102")):
        Prerequisite.objects.create(program="CS", course_code=code, prerequisite_course_code=before)
    ProgrammeRequirement.objects.create(
        program="CS", course_code="CS201", course_name="DATA STRUCTURES", programme_term=3,
        credit_hours=4, type="Mandatory",
    )  # fmt: skip


def test_who_may_take_a_course_is_named(staff, open_course):
    Student.objects.create(
        student_id=SID + 1, name="\u0646\u0648\u0631\u0629 \u0635\u0627\u0644\u062d",
        program="CS", section="F", status="ACTIVE", total_earned_credits=25,
    )  # fmt: skip
    StudentCourse.objects.create(
        student_id=SID + 1, course=Course.objects.get(course_code="CS101"), status="passed"
    )
    said = asked(staff, "/report/course-eligibility/", course_code="cs102")
    # Of everybody the report counts, and in its order.
    assert [one["student_id"] for one in said["eligible"]] == [SID, SID + 1]
    assert said["per_program"][0]["eligible_student_ids"] == [SID, SID + 1]
    assert said["eligible"] == [
        {
            "student_id": SID, "program": "CS", "name": "Abdulrahman Alsubaie", "gpa": "1.96",
            "earned": 30,
        },
        {
            "student_id": SID + 1, "program": "CS",
            "name": "\u0646\u0648\u0631\u0629 \u0635\u0627\u0644\u062d", "gpa": None,
            "earned": 25,
        },
    ]  # fmt: skip


@pytest.mark.parametrize(
    ("language", "name", "needed"),
    [
        ("en", "Web Development", "Introduction to Computing"),
        ("ar", "Web Development", ARABIC["CS101"]),
    ],
)
def test_a_course_comes_with_what_it_needs_and_opens(staff, open_course, language, name, needed):
    (one,) = asked(staff, "/report/course-eligibility/", language, course_code="CS102")[
        "per_program"
    ]
    assert one["course"] == {
        "name": name,
        "hours": 3,
        "term": 2,
        "needs": [{"course_code": "CS101", "name": needed, "term": 1}],
        "needs_hours": 20,
        "opens": [
            {"course_code": "CS201", "name": "Data Structures", "term": 3},
            # Of a term nobody has given, after those that have one.
            {
                "course_code": "CS468",
                "name": ARABIC["CS468"] if language == "ar" else "",
                "term": None,
            },
        ],
    }


def test_an_elective_is_called_as_its_list_calls_it(staff, open_course):
    (one,) = asked(staff, "/report/course-eligibility/", course_code="CS468")["per_program"]
    course = one["course"]
    assert (course["name"], course["hours"], course["term"]) == (
        "Introduction to Bioinformatics",
        3,
        None,
    )
    arabic = asked(staff, "/report/course-eligibility/", "ar", course_code="CS468")
    assert arabic["per_program"][0]["course"]["name"] == ARABIC["CS468"]


def test_one_code_of_two_plans_has_the_name_of_each(staff):
    for program, name in (("CS", "PROGRAMMING I"), ("CS2", "FUNDAMENTALS OF PROGRAMMING")):
        ProgrammeRequirement.objects.create(
            program=program, course_code="CS111", course_name=name, programme_term=1,
            credit_hours=4, type="Mandatory",
        )  # fmt: skip
    for program in ("CS", "CS2"):
        Student.objects.update_or_create(
            student_id=SID + ord(program[-1]), defaults={"name": "SALEH ALI", "program": program}
        )
    for language, names in (
        ("en", ["Programming I", "Fundamentals of Programming"]),
        ("ar", ["\u0628\u0631\u0645\u062c\u0629 (1)", "\u0623\u0633\u0627\u0633\u064a\u0627\u062a \u0627\u0644\u0628\u0631\u0645\u062c\u0629"]),
    ):  # fmt: skip
        found = asked(staff, "/report/course-eligibility/", language, course_code="CS111")
        assert [one["course"]["name"] for one in found["per_program"]] == names
        # What it needs is asked of one plan at a time.
        assert all("needs" not in one["course"] for one in found["per_program"])


def test_the_names_cost_the_same_for_one_student_and_for_many(
    open_course, django_assert_num_queries
):
    def report(count: int) -> dict:
        return {
            "course_code": "CS102",
            "per_program": [
                {
                    "program": "CS",
                    "eligible_student_ids": list(range(SID, SID + count)),
                    "prerequisites": ["CS101"],
                }
            ],
        }

    with django_assert_num_queries(5):
        _eligible_for_a_page(report(1), arabic=False)
    many = report(50)
    with django_assert_num_queries(5):
        _eligible_for_a_page(many, arabic=False)
    # Somebody who has left since the report was made keeps a place in it, without a name.
    assert (len(many["eligible"]), many["eligible"][1]["name"]) == (50, "")


# ── Who misses a course that is due ──


def test_who_misses_a_course_is_named(staff, django_assert_num_queries):
    query = {"year": 1448, "semester": 1, "min_score": 0}
    with CaptureQueriesContext(connection) as alone:
        (one,) = asked(staff, "/report/missing-high-priority/", **query)["items"]
    assert one == {
        "student_id": SID, "program": "CS", "name": "Abdulrahman Alsubaie", "gpa": "1.96",
        "earned": 30, "missing_total": 2,
        "missing_this_parity": [{"course_code": "CS1", "score": 0.0, "electives": ["CS468"]}],
        "missing_other": [{"course_code": "CS102", "score": 0.0}],
    }  # fmt: skip
    # The lists of electives are read once for each side: the others are men as well.
    for n in range(1, 30):
        Student.objects.create(
            student_id=SID + n, name="", program="CS", section="M", status="ACTIVE"
        )
    with django_assert_num_queries(len(alone)):
        many = asked(staff, "/report/missing-high-priority/", **query)["items"]
    assert len(many) == 30
    assert (many[1]["name"], many[1]["gpa"], many[1]["earned"]) == ("", None, 0)


def test_what_students_ask_for_is_offered_to_whom_the_sidebar_offers_it(staff, settings):
    settings.TIMETABLE_REQUESTS_ENABLED = True

    def offers(client: Client) -> tuple[bool, bool]:
        page = client.get("/").content.decode()
        link = f'href="{reverse("timetable_request_demand")}"'
        return link in page[: page.index("<main")], link in page[page.index('id="highpriority"') :]

    assert offers(staff) == (True, True)
    advisor = User.objects.create_user(username="advises")
    advisor.groups.add(Group.objects.get(name=ROLE_ADVISOR))
    client = Client(SERVER_NAME="localhost")
    client.force_login(advisor)
    assert offers(client) == (False, False)


# ── Which courses share students ──


def test_the_students_of_the_matrix_are_named_and_counted(staff, django_assert_num_queries):
    for n in range(1, 30):
        Student.objects.create(
            student_id=SID + n, name="NOURA SALEH", program="CS", section="F", status="ACTIVE"
        )
    query = {"year": 1448, "semester": 1, "program": "CS"}
    with CaptureQueriesContext(connection) as few:
        report = asked(staff, "/report/conflict-matrix/", limit=2, **query)
    assert (report["student_count"], report["total_students"]) == (2, 30)
    assert [(one["student_id"], one["name"]) for one in report["students"]] == [
        (SID, "Abdulrahman Alsubaie"),
        (SID + 1, "Noura Saleh"),
    ]
    # Each course of a student is one of the matrix, and every cell counts the students of two.
    with django_assert_num_queries(len(few)):
        report = asked(staff, "/report/conflict-matrix/", limit=30, **query)
    taken = [{*one["recommended_courses"]} for one in report["students"]]
    assert set().union(*taken) == set(report["courses"])
    for i, one in enumerate(report["courses"]):
        for j, other in enumerate(report["courses"]):
            assert report["matrix"][i][j] == sum({one, other} <= courses for courses in taken)


@pytest.mark.parametrize(
    ("language", "names"),
    [
        ("en", ["Introduction to Computing", "Introduction to Bioinformatics", "Programming I"]),
        ("ar", [*ARABIC.values(), "برمجة (1)"]),
    ],
)
def test_the_courses_of_a_cohort_are_called_as_the_reader_reads(staff, language, names):
    Student.objects.create(student_id=SID + 1, name="", program="CS", status="ACTIVE")
    # Two courses have this code: the plan says which of them it is, and not a section of the other.
    ProgrammeRequirement.objects.create(
        program="CS", course_code="CS111", course_name="PROGRAMMING I", programme_term=1,
        credit_hours=4, type="Mandatory",
    )  # fmt: skip
    other = section("CS111", "M1")
    other.course_name = "أساسيات البرمجة"
    other.save()
    said = asked(staff, "/report/summary/", language, year=1448, semester=1, mode="strict")
    rows = {row["course_code"]: row for row in said["top_recommended_courses"]}
    assert [rows[code]["name"] for code in ("CS101", "CS468", "CS111")] == names
    # What the plan calls them stays, for the files and for whoever else reads the report.
    assert [rows[code]["course_name"] for code in ("CS101", "CS468", "CS111")] == [
        "INTRODUCTION TO COMPUTING",
        "INTRODUCTION TO BIOINFORMATICS",
        "PROGRAMMING I",
    ]


def test_the_students_of_the_debug_report_are_named_and_counted(staff, django_assert_num_queries):
    for n in range(1, 4):
        Student.objects.create(
            student_id=SID + n, name=f"SALEH ALI {n}", program="CS", section="M", status="ACTIVE"
        )
    query = {"year": 1448, "semester": 1, "mode": "strict"}
    said = asked(staff, "/report/recommendation-debug/", **query, limit=2)
    assert (said["count"], said["total_students"]) == (2, 4)
    assert [(one["student_id"], one["name"]) for one in said["items"]] == [
        (SID, "Abdulrahman Alsubaie"),
        (SID + 1, "Saleh Ali 1"),
    ]
    # Nobody at all is none of none.
    none = asked(staff, "/report/recommendation-debug/", **query, join_years="31")
    assert (none["count"], none["total_students"], none["items"]) == (0, 0, [])
    with CaptureQueriesContext(connection) as two:
        asked(staff, "/report/recommendation-debug/", **query, limit=2)
    with django_assert_num_queries(len(two)):
        asked(staff, "/report/recommendation-debug/", **query, limit=4)


def test_a_plan_says_which_rows_are_electives_and_what_they_are_this_term(staff):
    map_elective(
        academic_year="1448", term=2, programme="CS", placeholder_code="CS1",
        elective=ElectiveCourse.objects.create(
            programme="CS", course_code="CS470", course_name="COMPILERS", credit_hours=3,
            prerequisites_csv="CS102",
        ),
    )  # fmt: skip

    def rows(**query: object) -> dict[str, tuple[bool, list[dict]]]:
        items = asked(staff, "/report/program-plan/", program="CS", **query)["items"]
        # What a reader of the plan has always been told is as it was.
        assert [(one["course_code"], one["course_name"]) for one in items] == [
            ("CS101", "INTRODUCTION TO COMPUTING"),
            ("CS102", "WEB DEVELOPMENT"),
            ("CS1", "PROGRAM ELECTIVE COURSE I"),
        ]
        return {one["course_code"]: (one["elective"], one["electives"]) for one in items}

    ProgrammeRequirement.objects.filter(course_code="CS102").update(type="Free Elective")
    named = {"CS468": ("INTRODUCTION TO BIOINFORMATICS", []), "CS470": ("COMPILERS", ["CS102"])}
    for query, code in (
        ({}, "CS468"),
        ({"year": 1448, "term": 1}, "CS468"),
        ({"term": 2}, "CS470"),
    ):
        found = rows(**query)
        assert (found["CS101"], found["CS102"]) == ((False, []), (True, []))
        name, needs = named[code]
        assert found["CS1"][0] is True
        (course,) = found["CS1"][1]
        assert set(course) == {"course_code", "course_name", "name", "prerequisites", "sides"}
        assert (course["course_code"], course["course_name"].upper()) == (code, name)
        assert course["sides"] == ["M", "F"]
        assert course["prerequisites"] == needs
    # Nobody has named any for that term: the row stays an elective.
    assert rows(year=1449)["CS1"] == (True, [])
    # Men and women have lists of their own: each course says whose it is.
    for code, sides in (("CS450", "F"), ("CS480", "M"), ("CS465", "FM")):
        map_elective(
            academic_year="1449", term=2, programme="CS", placeholder_code="CS1", sides=sides,
            elective=ElectiveCourse.objects.create(
                programme="CS", course_code=code, course_name="ROBOTICS", credit_hours=3,
                prerequisites_csv="",
            ),
        )  # fmt: skip
    _elective, each = rows(year=1449, term=2)["CS1"]
    assert [(one["course_code"], one["sides"]) for one in each] == [
        ("CS450", ["F"]),
        ("CS465", ["M", "F"]),
        ("CS480", ["M"]),
    ]
    for wrong in ({"year": "soon"}, {"term": "x"}):
        answer = staff.get("/report/program-plan/", {"program": "CS", **wrong})
        assert answer.status_code == 400, wrong


@pytest.mark.parametrize("language", ["en", "ar"])
def test_a_longer_plan_asks_the_database_no_more(staff, language):
    def questions() -> int:
        with CaptureQueriesContext(
            connection,
        ) as found:
            asked(staff, "/report/program-plan/", language, program="CS")
        return len(found)

    questions()
    few = questions()
    for n in range(20):
        ProgrammeRequirement.objects.create(
            program="CS", course_code=f"CS3{n:02}", course_name="MORE", programme_term=4,
            credit_hours=3, type="Mandatory",
        )  # fmt: skip
    assert questions() == few


@pytest.mark.parametrize(
    ("language", "said"),
    [
        ("en", ["CS, Computer Science", "CS2, Computer Science", "ZZ9"]),
        ("ar", ["CS، علوم الحاسب", "CS2، علوم الحاسب", "ZZ9"]),
    ],
)
def test_the_programmes_are_called_by_their_names(staff, language, said):
    home = Department.objects.create(code="XD", name="X", name_ar="X")
    Programme.objects.all().delete()
    for code, name, arabic in (
        ("CS", "Computer Science", "علوم الحاسب"),
        ("CS2", "Computer Science (CS2)", "علوم الحاسب (CS2)"),
    ):
        Programme.objects.create(code=code, name=name, name_ar=arabic, department=home)
    for code in ("CS2", "ZZ9"):
        ProgrammeRequirement.objects.create(
            program=code, course_code="AA101", course_name="A", programme_term=1, credit_hours=3,
            type="Mandatory",
        )  # fmt: skip
    page = staff.get("/", headers={"accept-language": language}).content.decode()
    field = page[page.index('id="planProgram"') :]
    field = field[: field.index("</select>")]
    assert re.findall(r'<option value="(\w+)">([^<]+)</option>', field) == [
        (one.split(",")[0].split("،")[0], one) for one in said
    ]
