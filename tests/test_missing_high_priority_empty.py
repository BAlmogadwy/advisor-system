"""The report on missing high-priority courses: who is in it, and in what order."""

from io import BytesIO

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client
from openpyxl import load_workbook

from core.models import Prerequisite, ProgrammeRequirement, Student
from core.services import advisors
from core.services.high_priority_missing import run_missing_high_priority_report
from core.services.rbac import (
    ROLE_ADVISOR,
    ROLE_GENERAL_ADVISOR,
    ROLE_SUPER_ADMIN,
    ensure_role_groups,
    set_user_scope,
)

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize(
    ("role", "scope"),
    [(ROLE_GENERAL_ADVISOR, {"departments": "AI"}), (ROLE_ADVISOR, {"advisor_id": "A1"})],
)
def test_nobody_fitting_the_filters_is_an_empty_report(role: str, scope: dict) -> None:
    ensure_role_groups()
    user = User.objects.create(username="nobody-fits")
    user.groups.add(Group.objects.get(name=role))
    set_user_scope(user.id, **scope)
    client = Client()
    client.force_login(user)
    # The advisor's programmes come from their students.
    Student.objects.create(
        student_id=4450001, name="One", program="AI", section="M", advisor_id="A1"
    )

    response = client.get(
        "/report/missing-high-priority/",
        {"year": 1448, "semester": 1, "program": "AI", "section": "F"},
    )

    assert response.status_code == 200
    # ``items`` is what the page reads; without it it says the report failed.
    assert response.json()["items"] == []
    assert response.json()["count"] == 0


def test_equal_scores_are_listed_by_code() -> None:
    # Eight courses of term 1 that each open one course of term 2.
    due = [f"CS{number}" for number in range(101, 109)]
    for code in reversed(due):
        ProgrammeRequirement.objects.create(
            program="CS", course_code=code, course_name=code, programme_term=1, credit_hours=3
        )
        ProgrammeRequirement.objects.create(
            program="CS",
            course_code=f"{code}X",
            course_name="Next",
            programme_term=2,
            credit_hours=3,
        )
        Prerequisite.objects.create(
            program="CS", course_code=f"{code}X", prerequisite_course_code=code
        )
    Student.objects.create(student_id=4480001, name="One", program="CS", section="M")

    report = run_missing_high_priority_report(
        year=1448,
        semester=1,
        section=None,
        program="CS",
        join_year_prefixes=None,
        term_parity=0,
        discount="1_over_d",
        min_score=0.5,
        top_k_per_student=5,
        studying_counts_as_passed=True,
    )

    # The first five, so the cut falls inside the equal ones too.
    [row] = report["items"]
    assert [course["course_code"] for course in row["missing_this_parity"]] == due[:5]


# ── who is in the report, and which join years ───────────────────

LEFT = [
    "DISMISSED DUE TO ABSENCE",
    "DISMISSED -TIME LIMIT-",
    "FINAL WITHDRAWN",
    "cancel admission",
    "BACHELOR OF SCIENCE",
]
STAY = [
    "ACTIVE",
    "ACTIVE WITH ACADEMIC WARNING 1",
    "GRADUATION EXPECTED",
    "EXCUSED WITHDRAWN",
    "WITHDRAWN SEMESTER",
    "Visitor",
    "",
]


@pytest.fixture
def missing_cs101() -> dict[str, int]:
    """One student of 1445 for each status, and one of 1446: all miss CS101, which opens three."""
    for code, term in (("CS101", 1), ("CS201", 2), ("CS202", 2), ("CS203", 2)):
        ProgrammeRequirement.objects.create(
            program="CS", course_code=code, course_name=code, programme_term=term, credit_hours=3
        )
        if term == 2:
            Prerequisite.objects.create(
                program="CS", course_code=code, prerequisite_course_code="CS101"
            )
    ids = {status: 4500001 + n for n, status in enumerate(LEFT + STAY)}
    ids["1446"] = 4600001
    for status, student_id in ids.items():
        Student.objects.create(
            student_id=student_id,
            name="One",
            program="CS",
            section="M",
            advisor_id="A1",
            status="ACTIVE" if status == "1446" else status,
        )
    return ids


@pytest.fixture
def admin() -> Client:
    ensure_role_groups()
    user = User.objects.create(username="hp-admin")
    user.groups.add(Group.objects.get(name=ROLE_SUPER_ADMIN))
    client = Client()
    client.force_login(user)
    return client


def _on_screen(client: Client, **query: str) -> set[int]:
    response = client.get("/report/missing-high-priority/", {"year": 1448, "semester": 1, **query})
    assert response.status_code == 200
    return {item["student_id"] for item in response.json()["items"]}


def _in_excel(client: Client, **query: str) -> set[int]:
    response = client.get(
        "/export/missing-high-priority.xlsx", {"year": 1448, "semester": 1, **query}
    )
    assert response.status_code == 200
    sheet = load_workbook(BytesIO(b"".join(response.streaming_content))).active
    return {row[0] for row in sheet.iter_rows(min_row=2, values_only=True)}


def test_who_left_is_not_on_the_screen_nor_in_its_excel_file(missing_cs101, admin) -> None:
    stay = {missing_cs101[status] for status in [*STAY, "1446"]}

    assert _on_screen(admin) == stay
    assert _in_excel(admin) == stay


def test_the_advisors_portfolio_still_works_with_all_its_students(
    missing_cs101, monkeypatch
) -> None:
    monkeypatch.setattr(advisors, "_hp_missing_cache", {})
    monkeypatch.setattr(advisors, "load_defaults", lambda: {"currentYear": 1448, "currentTerm": 1})

    items = advisors.list_students_by_advisor("A1")["items"]

    assert {item["student_id"] for item in items} == set(missing_cs101.values())
    assert all(item["missing_courses_compact"] == "CS101(3.00)" for item in items)


@pytest.mark.parametrize(
    ("typed", "years"),
    [
        ("45", {45}),
        ("1445", {45}),
        (" 1445 ", {45}),
        ("1445,1446", {45, 46}),
        ("45, 1446", {45, 46}),
        ("45 46", {45, 46}),
        ("45\u060c46", {45, 46}),
        ("\u0661\u0664\u0664\u0665", {45}),
        ("\u06f1\u06f4\u06f4\u06f5", {45}),
        ("4500", {45}),
        ("4600001", {46}),
        ("", {45, 46}),
        (",", {45, 46}),
        ("1444", set()),
    ],
)
def test_a_join_year_is_read_as_people_write_it(missing_cs101, admin, typed, years) -> None:
    screen = _on_screen(admin, join_years=typed)

    assert {student_id // 100000 for student_id in screen} == years
    assert _in_excel(admin, join_years=typed) == screen


@pytest.mark.parametrize(
    "typed", ["abc", "45,x", "14.45", "-45", "\u00b2", "4" * 8, "2024", "45,1999"]
)
@pytest.mark.parametrize(
    "path", ["/report/missing-high-priority/", "/export/missing-high-priority.xlsx"]
)
def test_a_join_year_that_is_no_number_is_refused(admin, path, typed) -> None:
    response = admin.get(path, {"year": 1448, "semester": 1, "join_years": typed})

    assert response.status_code == 400
    assert "join_years" in response.json()["error"]
