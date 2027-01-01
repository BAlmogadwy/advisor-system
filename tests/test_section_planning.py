"""
Tests for core.services.section_planning and core.section_plan_views.

Covers:
  - compute_section_plan capacity rules (local 4cr, local other, external)
  - custom limits override
  - compute_plan_summary
  - page view access control
  - generate API endpoint
  - export XLSX endpoint
"""

from __future__ import annotations

import json
from collections import Counter

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client

from core.models import (
    Course,
    ElectiveCourse,
    ProgrammeRequirement,
    Student,
    StudentCourse,
)
from core.section_plan_views import _format_export_course_name
from core.services.rbac import (
    ROLE_ADVISOR,
    ROLE_GENERAL_ADVISOR,
    ROLE_SUPER_ADMIN,
    ensure_role_groups,
    ensure_scope_schema,
    set_user_scope,
)
from core.services.reporting import resolve_elective_recommendations
from core.services.section_planning import (
    Sizes,
    compute_plan_summary,
    compute_section_plan,
    course_facts,
    get_all_courses_with_defaults,
    size_courses,
    what_if_limits,
)
from tests.electives_support import map_elective
from tests.section_limits_support import save_limit

pytestmark = pytest.mark.django_db


# ── Helpers ──────────────────────────────────────────────────────


def _login_as(client: Client, username: str, role: str) -> User:
    ensure_role_groups()
    ensure_scope_schema()
    user, _ = User.objects.get_or_create(username=username)
    user.groups.clear()
    user.groups.add(Group.objects.get(name=role))
    set_user_scope(user.id, advisor_id="", departments="")
    client.force_login(user)
    return user


def _create_course(code: str, credit_hours: int, is_external: bool = False) -> Course:
    return Course.objects.create(
        course_code=code,
        credit_hours=credit_hours,
        is_external=is_external,
        department=code[:2] if not is_external else "GS",
    )


# ── Unit tests for compute_section_plan ──────────────────────────


def test_compute_section_plan_local_4cr() -> None:
    """Local 4-credit course → 25 per section (default)."""
    _create_course("CS400", credit_hours=4, is_external=False)
    aggregate: Counter[str] = Counter({"CS400": 100})
    plan = compute_section_plan(aggregate)

    assert len(plan) == 1
    row = plan[0]
    assert row["course_code"] == "CS400"
    assert row["max_per_section"] == 25
    assert row["num_sections"] == 4  # ceil(100/25)
    assert row["total_students"] == 100
    assert row["department"] == "CS"


def test_compute_section_plan_local_3cr() -> None:
    """Local 3-credit course → 40 per section (default)."""
    _create_course("AI201", credit_hours=3, is_external=False)
    aggregate: Counter[str] = Counter({"AI201": 100})
    plan = compute_section_plan(aggregate)

    assert len(plan) == 1
    row = plan[0]
    assert row["max_per_section"] == 40
    assert row["num_sections"] == 3  # ceil(100/40)


def test_compute_section_plan_external() -> None:
    """External course → 50 per section (default)."""
    _create_course("MATH101", credit_hours=3, is_external=True)
    aggregate: Counter[str] = Counter({"MATH101": 100})
    plan = compute_section_plan(aggregate)

    assert len(plan) == 1
    row = plan[0]
    assert row["max_per_section"] == 50
    assert row["num_sections"] == 2  # ceil(100/50)
    assert row["is_external"] is True


def test_compute_section_plan_custom_limits() -> None:
    """Custom capacity limits are respected."""
    _create_course("DS300", credit_hours=4, is_external=False)
    aggregate: Counter[str] = Counter({"DS300": 60})
    plan = compute_section_plan(aggregate, max_local_4cr=20)

    assert len(plan) == 1
    row = plan[0]
    assert row["max_per_section"] == 20
    assert row["num_sections"] == 3  # ceil(60/20)


def test_compute_section_plan_underfilled() -> None:
    """Course with very few students gets 'underfilled' status."""
    _create_course("CYB100", credit_hours=3, is_external=False)
    aggregate: Counter[str] = Counter({"CYB100": 5})
    plan = compute_section_plan(aggregate)

    assert len(plan) == 1
    assert plan[0]["status"] == "underfilled"
    assert plan[0]["num_sections"] == 1


def test_compute_section_plan_full_status() -> None:
    """Course that exactly fills sections gets 'full' status."""
    _create_course("IS250", credit_hours=3, is_external=False)
    aggregate: Counter[str] = Counter({"IS250": 40})
    plan = compute_section_plan(aggregate)

    assert len(plan) == 1
    assert plan[0]["status"] == "full"
    assert plan[0]["num_sections"] == 1
    assert plan[0]["avg_per_section"] == 40


def test_section_planning_resolves_mapped_elective_placeholder() -> None:
    """Mapped elective placeholders are counted as real deliverable courses."""
    ProgrammeRequirement.objects.create(
        program="DS", course_code="DS2", type="Program Elective", credit_hours=3
    )
    student = Student.objects.create(student_id=440000001, program="DS", section="M")
    ai201 = _create_course("AI201", credit_hours=3)
    ds332 = _create_course("DS332", credit_hours=4)
    StudentCourse.objects.create(student=student, course=ai201, status="passed")
    StudentCourse.objects.create(student=student, course=ds332, status="passed")

    elective = ElectiveCourse.objects.create(
        programme="DS",
        course_code="DS485",
        course_name="Decision Support Systems",
        credit_hours=3,
        prerequisites_csv="AI201,DS332",
    )
    map_elective(
        academic_year="1448",
        term=1,
        programme="DS",
        placeholder_code="DS2",
        elective=elective,
    )

    resolved = resolve_elective_recommendations(
        {student.student_id: ["DS2", "DS321"]},
        year=1448,
        semester=1,
        program="DS",
    )

    assert resolved[student.student_id] == ["DS485", "DS321"]

    aggregate: Counter[str] = Counter()
    for recs in resolved.values():
        aggregate.update(recs)

    plan = compute_section_plan(aggregate)
    elective_row = next(row for row in plan if row["course_code"] == "DS485")
    assert elective_row["course_name"] == "Decision Support Systems"
    assert elective_row["credit_hours"] == 3


def test_compute_section_plan_prefers_course_metadata_over_elective_catalogue() -> None:
    """Official Course rows remain authoritative when an elective has the same code."""
    Course.objects.create(
        course_code="AI411",
        description="Official Expert Systems",
        credit_hours=4,
        is_external=False,
        department="AI",
    )
    ElectiveCourse.objects.create(
        programme="AI",
        course_code="AI411",
        course_name="Elective Catalogue Expert Systems",
        credit_hours=3,
    )

    plan = compute_section_plan(Counter({"AI411": 25}))

    assert len(plan) == 1
    assert plan[0]["course_name"] == "Official Expert Systems"
    assert plan[0]["credit_hours"] == 4
    assert plan[0]["max_per_section"] == 25


def test_compute_section_plan_fallback_to_programme_requirement() -> None:
    """Course not in Course table falls back to ProgrammeRequirement for credits."""
    ProgrammeRequirement.objects.create(
        program="AI",
        course_code="AI999",
        credit_hours=4,
        programme_term=1,
    )
    aggregate: Counter[str] = Counter({"AI999": 50})
    plan = compute_section_plan(aggregate)

    assert len(plan) == 1
    assert plan[0]["credit_hours"] == 4
    assert plan[0]["max_per_section"] == 25  # local 4cr rule


def test_compute_plan_summary() -> None:
    """Summary aggregates correctly across departments."""
    _create_course("CS100", credit_hours=3, is_external=False)
    _create_course("AI100", credit_hours=3, is_external=False)
    aggregate: Counter[str] = Counter({"CS100": 80, "AI100": 40})
    plan = compute_section_plan(aggregate)
    summary = compute_plan_summary(plan)

    assert summary["total_courses"] == 2
    assert summary["total_students"] == 120
    assert summary["total_sections"] == 3  # CS100: ceil(80/40)=2, AI100: ceil(40/40)=1
    assert len(summary["departments"]) == 2


def test_compute_section_plan_empty_aggregate() -> None:
    """Empty aggregate returns empty plan."""
    plan = compute_section_plan(Counter())
    assert plan == []


def test_a_course_is_what_the_students_own_plan_says_and_else_the_catalogue() -> None:
    Course.objects.create(course_code="CS111", description="PROGRAMMING I", credit_hours=4)
    Course.objects.create(course_code="QY471", description="PATTERNS", credit_hours=4)
    for program, code, name, hours in (
        ("AI", "CS111", " PROGRAMMING I ", 4),
        ("AI2", "cs 111", "FUNDAMENTALS OF PROGRAMMING", 3),
        ("AI2", "QY472", "", None),
        ("DS", "CS111", "", 2),
    ):
        ProgrammeRequirement.objects.create(
            program=program, course_code=code, course_name=name, credit_hours=hours
        )

    facts = course_facts(
        [
            ("AI", "CS111"),
            ("AI2", "CS 111"),
            ("DS", "cs111"),  # a plan row without a name
            ("AI", "QY471"),  # in no plan: an elective
            ("AI2", "QY472"),  # its row says nothing, and so does the catalogue
            (None, "QY471"),  # a student whose programme nobody knows
            ("AI", " "),
            ("AI", None),
        ]
    )

    assert {
        course: (its["course_key"], its["course_name"], its["credit_hours"], its["department"])
        for course, its in facts.items()
    } == {
        ("AI", "CS111"): ("CS111::PROGRAMMING_I", "PROGRAMMING I", 4, "CS"),
        ("AI2", "CS111"): (
            "CS111::FUNDAMENTALS_OF_PROGRAMMING",
            "FUNDAMENTALS OF PROGRAMMING",
            3,
            "CS",
        ),
        ("DS", "CS111"): ("CS111::PROGRAMMING_I", "PROGRAMMING I", 2, "CS"),
        ("AI", "QY471"): ("QY471::PATTERNS", "PATTERNS", 4, "QY"),
        ("AI2", "QY472"): ("QY472", "", 3, "QY"),
        ("", "QY471"): ("QY471::PATTERNS", "PATTERNS", 4, "QY"),
    }
    assert all(its["course_code"] == code for (_program, code), its in facts.items())


def test_two_courses_of_one_code_keep_their_own_name_and_hours() -> None:
    """A plan that gives the code no name has the catalogue's, not the other course's."""
    _create_course("CYB386", credit_hours=3, is_external=False)
    metadata = {
        "CYB386::INTERNSHIP": {
            "course_code": "CYB386",
            "course_name": "INTERNSHIP",
            "credit_hours": 1,
        },
        "CYB386": {"course_code": "CYB386"},
    }

    plan = compute_section_plan(Counter(dict.fromkeys(metadata, 50)), course_metadata=metadata)

    assert {
        row["course_key"]: (row["course_name"] == "INTERNSHIP", row["credit_hours"]) for row in plan
    } == {"CYB386::INTERNSHIP": (True, 1), "CYB386": (False, 3)}


def test_a_what_if_number_holds_however_its_code_is_typed() -> None:
    typed = {" cs 500": "15", "CS1": 900, "CS2": None, "CS3": "", "CS4": 0, "CS5": 1e999}
    assert what_if_limits(typed) == {"CS500": 15, "CS1": 500}
    assert [what_if_limits(one) for one in (None, "CS500", [1])] == [{}, {}, {}]

    _create_course("CS500", credit_hours=3, is_external=False)
    asked = size_courses(
        Counter({"CS500": 60}),
        {"CS500": {"course_code": "CS500"}},
        [],
        Sizes(course_overrides=what_if_limits(typed)),
        programs=["CS"],
        sides=("M",),
    )

    (row,) = asked.rows
    assert (row["max_per_section"], row["num_sections"]) == (15, 4)
    assert asked.sources == {"CS500": "draft"}


def test_format_export_course_name_uses_row_name_and_programs() -> None:
    """XLSX combined rows show both the program tag and plan-specific name."""
    row = {
        "course_code": "CS111",
        "course_name": "FUNDAMENTALS OF PROGRAMMING",
        "programs": ["AI2"],
    }

    result = _format_export_course_name(row, {"CS111": "PROGRAMMING I"})

    assert result == "AI2 - FUNDAMENTALS OF PROGRAMMING"


def test_format_export_course_name_falls_back_to_catalog_name() -> None:
    """Rows without plan-specific names keep the existing global fallback."""
    row = {
        "course_code": "CS111",
        "course_name": "",
    }

    result = _format_export_course_name(row, {"CS111": "PROGRAMMING I"})

    assert result == "PROGRAMMING I"


# ── Integration tests for views ──────────────────────────────────


def test_section_plan_page_requires_login(client: Client) -> None:
    """Unauthenticated → redirect to login."""
    r = client.get("/section-planning/")
    assert r.status_code == 302
    assert "/login/" in r["Location"]


def test_section_plan_page_requires_role(client: Client) -> None:
    """ADVISOR role → 403."""
    _login_as(client, "sp-advisor", ROLE_ADVISOR)
    r = client.get("/section-planning/")
    assert r.status_code == 403


def test_section_plan_page_accessible_by_general_advisor(client: Client) -> None:
    """GENERAL_ADVISOR → 200."""
    _login_as(client, "sp-general", ROLE_GENERAL_ADVISOR)
    r = client.get("/section-planning/")
    assert r.status_code == 200
    assert b"Section Planning" in r.content or "تخطيط الشعب".encode() in r.content


def test_section_plan_page_accessible_by_super_admin(client: Client) -> None:
    """SUPER_ADMIN → 200."""
    _login_as(client, "sp-super", ROLE_SUPER_ADMIN)
    r = client.get("/section-planning/")
    assert r.status_code == 200


def test_section_plan_generate_requires_auth(client: Client) -> None:
    """Unauthenticated POST → 401."""
    r = client.post(
        "/ops/section-planning/generate/",
        json.dumps({"year": 1447, "semester": 1}),
        content_type="application/json",
    )
    assert r.status_code == 401


def test_section_plan_generate_requires_role(client: Client) -> None:
    """ADVISOR → 403."""
    _login_as(client, "sp-gen-adv", ROLE_ADVISOR)
    r = client.post(
        "/ops/section-planning/generate/",
        json.dumps({"year": 1447, "semester": 1}),
        content_type="application/json",
    )
    assert r.status_code == 403


def test_section_plan_generate_returns_json(client: Client) -> None:
    """GENERAL_ADVISOR + valid input → 200 + JSON with ok: true."""
    _login_as(client, "sp-gen-ok", ROLE_GENERAL_ADVISOR)
    r = client.post(
        "/ops/section-planning/generate/",
        json.dumps({"year": 1447, "semester": 1, "section": "M"}),
        content_type="application/json",
    )
    assert r.status_code == 200
    data = r.json()
    assert data["ok"] is True
    assert data["section"] == "M"
    assert "plan" in data
    assert "summary" in data
    assert data["student_count"] >= 0


def test_section_plan_generate_validates_year(client: Client) -> None:
    """Invalid year → 400."""
    _login_as(client, "sp-gen-yr", ROLE_GENERAL_ADVISOR)
    r = client.post(
        "/ops/section-planning/generate/",
        json.dumps({"year": 999, "semester": 1, "section": "M"}),
        content_type="application/json",
    )
    assert r.status_code == 400


def test_section_plan_export_returns_xlsx(client: Client) -> None:
    """GENERAL_ADVISOR → XLSX file response."""
    _login_as(client, "sp-export", ROLE_GENERAL_ADVISOR)
    r = client.post(
        "/ops/section-planning/export/",
        json.dumps({"year": 1447, "semester": 1, "section": "F"}),
        content_type="application/json",
    )
    assert r.status_code == 200
    assert "spreadsheet" in r["Content-Type"] or "xlsx" in r.get("Content-Disposition", "")


# ── Per-course overrides unit tests ──────────────────────────────


def test_compute_section_plan_course_override() -> None:
    """Per-course override trumps global capacity rule."""
    _create_course("CS500", credit_hours=4, is_external=False)
    aggregate: Counter[str] = Counter({"CS500": 60})
    # Global rule would give 25 (local 4cr), but override says 15
    plan = compute_section_plan(aggregate, course_overrides={"CS500": 15})

    assert len(plan) == 1
    row = plan[0]
    assert row["max_per_section"] == 15
    assert row["num_sections"] == 4  # ceil(60/15)


def test_compute_section_plan_override_only_affects_target() -> None:
    """Override for one course doesn't affect another."""
    _create_course("CS600", credit_hours=3, is_external=False)
    _create_course("CS700", credit_hours=3, is_external=False)
    aggregate: Counter[str] = Counter({"CS600": 80, "CS700": 80})
    plan = compute_section_plan(aggregate, course_overrides={"CS600": 20})

    by_code = {r["course_code"]: r for r in plan}
    assert by_code["CS600"]["max_per_section"] == 20
    assert by_code["CS600"]["num_sections"] == 4  # ceil(80/20)
    assert by_code["CS700"]["max_per_section"] == 40  # default local other
    assert by_code["CS700"]["num_sections"] == 2  # ceil(80/40)


# ── Courses list endpoint ────────────────────────────────────────


def test_section_plan_courses_requires_role(client: Client) -> None:
    """ADVISOR → 403 for courses endpoint."""
    _login_as(client, "sp-courses-adv", ROLE_ADVISOR)
    r = client.get("/ops/section-planning/courses/")
    assert r.status_code == 403


def test_section_plan_courses_returns_list(client: Client) -> None:
    """GENERAL_ADVISOR → 200 with courses list."""
    _login_as(client, "sp-courses-ok", ROLE_GENERAL_ADVISOR)
    # Create a ProgrammeRequirement so there's at least one course
    ProgrammeRequirement.objects.create(
        program="AI",
        course_code="AI100",
        credit_hours=3,
        programme_term=1,
    )
    r = client.get("/ops/section-planning/courses/", {"section": "M"})
    assert r.status_code == 200
    data = r.json()
    assert data["ok"] is True
    assert isinstance(data["courses"], list)
    assert len(data["courses"]) >= 1
    # Check structure
    course = data["courses"][0]
    assert "course_code" in course
    assert "default_max" in course


@pytest.mark.parametrize(
    ("asked", "code"),
    [
        ({}, "section_required"),
        ({"section": ""}, "section_required"),
        ({"section": "X"}, "section_invalid"),
    ],
)
def test_the_courses_list_is_of_one_section(client: Client, asked: dict, code: str) -> None:
    """Men and women have limits of their own: a list of neither would show a number of nobody."""
    _login_as(client, "sp-courses-ok", ROLE_GENERAL_ADVISOR)
    r = client.get("/ops/section-planning/courses/", asked)
    assert (r.status_code, r.json()["code"]) == (400, code)


# ── Multi-program support ────────────────────────────────────────


def test_section_plan_generate_multi_program(client: Client) -> None:
    """Comma-separated programs are accepted."""
    _login_as(client, "sp-multi-prog", ROLE_GENERAL_ADVISOR)
    r = client.post(
        "/ops/section-planning/generate/",
        json.dumps({"year": 1447, "semester": 1, "program": "AI,DS", "section": "F"}),
        content_type="application/json",
    )
    assert r.status_code == 200
    data = r.json()
    assert data["ok"] is True


def test_section_plan_generate_with_overrides(client: Client) -> None:
    """Generate endpoint accepts course_overrides."""
    from core.authz import _rate_buckets

    _rate_buckets.clear()  # avoid throttle collisions from earlier tests

    _login_as(client, "sp-gen-ov", ROLE_GENERAL_ADVISOR)
    r = client.post(
        "/ops/section-planning/generate/",
        json.dumps(
            {
                "year": 1447,
                "semester": 1,
                "section": "M",
                "course_overrides": {"CS101": 15, "AI201": 30},
            }
        ),
        content_type="application/json",
    )
    assert r.status_code == 200
    data = r.json()
    assert data["ok"] is True


def test_section_plan_generate_combined_splits_same_code_different_plan_names(
    client: Client,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from core.authz import _rate_buckets

    _rate_buckets.clear()
    _login_as(client, "sp-combined-identity", ROLE_GENERAL_ADVISOR)

    Course.objects.create(course_code="CS111", description="PROGRAMMING I", credit_hours=4)
    ProgrammeRequirement.objects.create(
        program="AI",
        course_code="CS111",
        course_name="PROGRAMMING I",
        credit_hours=4,
    )
    ProgrammeRequirement.objects.create(
        program="AI2",
        course_code="CS111",
        course_name="FUNDAMENTALS OF PROGRAMMING",
        credit_hours=4,
    )
    Student.objects.create(student_id=991101, registration_no="991101", program="AI", section="F")
    Student.objects.create(student_id=992101, registration_no="992101", program="AI2", section="F")

    monkeypatch.setattr(
        "core.services.reporting.batch_recommend_multi_program",
        lambda student_ids, _year, _term: {sid: ["CS111"] for sid in student_ids},
    )

    response = client.post(
        "/ops/section-planning/generate/",
        json.dumps({"year": 1448, "semester": 1, "section": "F"}),
        content_type="application/json",
    )

    assert response.status_code == 200
    data = response.json()
    assert data["ok"] is True
    assert data["mode"] == "combined"
    rows = data["plan"]
    assert len(rows) == 2
    assert {row["course_key"] for row in rows} == {
        "CS111::PROGRAMMING_I",
        "CS111::FUNDAMENTALS_OF_PROGRAMMING",
    }
    assert {row["course_name"] for row in rows} == {
        "PROGRAMMING I",
        "FUNDAMENTALS OF PROGRAMMING",
    }


# ── Programme capacities (3-tier resolution) ──────────────────


def test_compute_section_plan_programme_capacities_middle_tier() -> None:
    """programme_capacities is used when no per-course override exists."""
    _create_course("CS810", credit_hours=3, is_external=False)
    aggregate: Counter[str] = Counter({"CS810": 60})
    # Global rule would give 40 (local other), programme says 20
    plan = compute_section_plan(
        aggregate,
        programme_capacities={"CS810": 20},
    )
    assert len(plan) == 1
    row = plan[0]
    assert row["max_per_section"] == 20
    assert row["num_sections"] == 3  # ceil(60/20)


def test_compute_section_plan_override_beats_programme() -> None:
    """Per-course override takes priority over programme_capacities."""
    _create_course("CS820", credit_hours=3, is_external=False)
    aggregate: Counter[str] = Counter({"CS820": 60})
    plan = compute_section_plan(
        aggregate,
        course_overrides={"CS820": 10},
        programme_capacities={"CS820": 20},
    )
    assert len(plan) == 1
    row = plan[0]
    assert row["max_per_section"] == 10
    assert row["num_sections"] == 6  # ceil(60/10)


def test_compute_section_plan_programme_caps_fallback_to_global() -> None:
    """Courses not in programme_capacities still use global rules."""
    _create_course("CS830", credit_hours=4, is_external=False)
    _create_course("CS840", credit_hours=3, is_external=False)
    aggregate: Counter[str] = Counter({"CS830": 50, "CS840": 80})
    # Only CS830 has a programme cap; CS840 should use global rule (40)
    plan = compute_section_plan(
        aggregate,
        programme_capacities={"CS830": 15},
    )
    by_code = {r["course_code"]: r for r in plan}
    assert by_code["CS830"]["max_per_section"] == 15
    assert by_code["CS830"]["num_sections"] == 4  # ceil(50/15)
    assert by_code["CS840"]["max_per_section"] == 40  # global local-other
    assert by_code["CS840"]["num_sections"] == 2  # ceil(80/40)


def test_get_all_courses_with_defaults_has_the_limits_of_the_side() -> None:
    """Of each programme on screen, and of no other."""
    for program, code, credits in (
        ("AI", "AI510", 3),
        ("AI", "AI520", 4),
        ("DS", "AI510", 3),
        ("CS", "AI510", 3),
    ):
        ProgrammeRequirement.objects.create(program=program, course_code=code, credit_hours=credits)
    save_limit("AI", "AI510", 18, sides="M")
    save_limit("AI", "AI510", 21, sides="F")
    save_limit("DS", "AI510", 35, sides="F")
    save_limit("CS", "AI510", 9)

    def shown(side: str) -> dict[str, tuple]:
        rows = get_all_courses_with_defaults(program=["AI", "DS"], side=side)
        return {
            r["course_code"]: (r["programmes"], r["programme_limits"], r["default_max"])
            for r in rows
        }

    assert shown("M") == {"AI510": (["AI", "DS"], {"AI": 18}, 40), "AI520": (["AI"], {}, 25)}
    assert shown("F")["AI510"] == (["AI", "DS"], {"AI": 21, "DS": 35}, 40)


def test_get_all_courses_with_defaults_names_each_course() -> None:
    """A limit is saved by code, so two courses that share one are one row, under both names."""
    for program, code, name in (
        ("AI", "CS111", "PROGRAMMING I"),
        ("DS", "CS111", " PROGRAMMING  I"),
        ("AI2", "CS111", "FUNDAMENTALS OF PROGRAMMING"),
        ("AI", "AI510", "MACHINE LEARNING"),
        ("AI", "AI520", ""),
    ):
        ProgrammeRequirement.objects.create(
            program=program, course_code=code, course_name=name, credit_hours=3
        )
    rows = get_all_courses_with_defaults(program=["AI", "AI2", "DS"], side="M")

    assert {row["course_code"]: row["course_name"] for row in rows} == {
        "AI510": "MACHINE LEARNING",
        "AI520": "",
        "CS111": "PROGRAMMING I / FUNDAMENTALS OF PROGRAMMING",
    }


def test_get_all_courses_with_defaults_no_program() -> None:
    """Without a programme only those with students say anything: here nobody."""
    ProgrammeRequirement.objects.create(program="DS", course_code="DS610", credit_hours=3)
    save_limit("DS", "DS610", 22)
    (row,) = get_all_courses_with_defaults(side="M")
    assert (row["course_code"], row["programme_max"]) == ("DS610", None)
