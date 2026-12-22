"""Two server rules behind the advisor portfolio.

1. "High risk" is ONE rule. The portfolio's High Risk tile counted
   ``risk_score >= 8`` while the chip beside it, labelled "At Risk", filtered
   ``GPA < 2.0`` — so "3 high risk" opened an empty list. The chip's ``risk``
   focus keeps its published meaning (low GPA; the virtual advisor documents
   it) and ``highrisk`` is the tile's rule, shared with the summary count.

2. A placeholder is not a name. An import stored advisor 40's missing name as
   the text "null", and the picker printed "40 — null (CS2,IS2)".

3. The directory's caseload counts obey the roster's scope: a department head is
   never given a count that includes a student whose row they may not see.
"""

from __future__ import annotations

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client

from core.models import AcademicAdvisor, Student
from core.services.advisors import (
    HIGH_RISK_SCORE,
    _apply_advisor_filters,
    _summarize_advisor_items,
    advisor_display_name,
    list_academic_advisors,
)
from core.services.rbac import (
    ROLE_GENERAL_ADVISOR,
    ROLE_SUPER_ADMIN,
    ensure_role_groups,
    set_user_scope,
)

ROWS = [
    {"student_id": 1, "name": "A", "risk_score": 9.0, "gpa": 3.2},  # high risk only
    {"student_id": 2, "name": "B", "risk_score": 2.0, "gpa": 1.4},  # low GPA only
    {"student_id": 3, "name": "C", "risk_score": HIGH_RISK_SCORE, "gpa": None},  # boundary
    {"student_id": 4, "name": "D", "risk_score": 7.99, "gpa": 2.5},  # neither
]


def _ids(rows):
    return [r["student_id"] for r in rows]


def test_highrisk_focus_is_the_risk_score_rule_the_summary_counts():
    picked = _apply_advisor_filters(ROWS, focus="highrisk")
    assert _ids(picked) == [1, 3]
    assert _summarize_advisor_items(ROWS)["very_high_risk_count"] == len(picked)


def test_risk_focus_keeps_its_published_low_gpa_meaning():
    assert _ids(_apply_advisor_filters(ROWS, focus="risk")) == [2]


@pytest.mark.parametrize("raw", [None, "", "  ", "null", "NULL", " None ", "nan", "N/A"])
def test_placeholders_are_not_names(raw):
    assert advisor_display_name(raw) == ""


def test_a_real_name_is_kept_as_written():
    assert advisor_display_name("  أحمد رضا  ") == "أحمد رضا"
    assert advisor_display_name("Nullah Smith") == "Nullah Smith"


@pytest.mark.django_db
def test_the_picker_list_never_carries_the_text_null():
    AcademicAdvisor.objects.create(
        advisor_id="40", full_name="null", email="a40@example.edu", department="CS2"
    )
    AcademicAdvisor.objects.create(
        advisor_id="41", full_name="Real Name", email="a41@example.edu", department="AI"
    )
    names = {a["advisor_id"]: a["full_name"] for a in list_academic_advisors()["items"]}
    assert names == {"40": "", "41": "Real Name"}


def _advisers_as(role: str, departments: str = "") -> dict[str, dict]:
    ensure_role_groups()
    user = User.objects.create_user(username=f"u-{role}-{departments}", password="x", is_staff=True)
    user.groups.add(Group.objects.get(name=role))
    set_user_scope(user.id, departments=departments)
    client = Client()
    client.force_login(user)
    response = client.get("/report/advisors/")
    assert response.status_code == 200, response.content
    return {a["advisor_id"]: a for a in response.json()["items"]}


@pytest.mark.django_db
def test_the_directory_counts_only_the_students_the_caller_may_see():
    for advisor_id, department in (("1", "AI,CS"), ("2", "CS"), ("3", "AI")):
        AcademicAdvisor.objects.create(
            advisor_id=advisor_id,
            full_name=f"Adviser {advisor_id}",
            email=f"a{advisor_id}@example.edu",
            department=department,
        )
    for sid, advisor_id, program, gpa, status in (
        (1, "1", "AI", 1.5, "ACTIVE WITH ACADEMIC WARNING 1"),
        (2, "1", "ai", 3.0, "ACTIVE"),
        (3, "1", "CS", 1.0, "ACTIVE-LAST WARNING EXCEPTION"),
        (4, "1", "CS", 2.0, "ACTIVE"),
        (5, "2", "CS", 4.0, "ACTIVE"),
        (6, "", "AI", 1.0, "ACTIVE"),
    ):
        Student.objects.create(
            student_id=sid,
            name=f"S{sid}",
            advisor_id=advisor_id,
            program=program,
            gpa=gpa,
            status=status,
        )

    def numbers(adviser):
        keys = ("student_count", "avg_gpa", "low_gpa_count", "academic_warning_count")
        return tuple(adviser[k] for k in keys)

    everyone = _advisers_as(ROLE_SUPER_ADMIN)
    assert numbers(everyone["1"]) == (4, 1.88, 2, 2)
    assert numbers(everyone["2"]) == (1, 4.0, 0, 0)
    assert numbers(everyone["3"]) == (0, None, 0, 0)

    ai_head = _advisers_as(ROLE_GENERAL_ADVISOR, "AI")
    assert set(ai_head) == {"1", "3"}
    assert numbers(ai_head["1"]) == (2, 2.25, 1, 1)
