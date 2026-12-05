"""The notes in the graduation templates must never reach the page as text.

Django's ``{# #}`` comment is one line only. Two notes in these pages ran over
several lines, so Django printed them, ``{#`` and ``#}`` included, between the
blockers on every student and advisor page that listed one. They are
``{% comment %}`` tags now. This renders both pages in both languages, with a
blocker that is absent from the plan, and checks that no comment marker and none
of the notes' words comes through while the block after each note still renders.
"""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path

import pytest
from django.conf import settings
from django.contrib.auth.models import Group, User
from django.test import Client
from django.urls import reverse

from core.models import Student
from core.services.rbac import ROLE_ADVISOR, ROLE_STUDENT, set_user_scope

pytestmark = pytest.mark.django_db

STUDENT_ID = 4_801_235
ADVISOR_ID = "ADV-TEMPLATE-NOTES"
TEMPLATES = Path(__file__).resolve().parents[1] / "core" / "templates" / "core"

#: Words from each template's own note (each inside one source line, and none
#: that the page itself says), and the class of the paragraph that follows the
#: note: the part of the page the note is written about.
NOTES = {
    "student": {
        "template": "student_graduation.html",
        "words": ("because the programme does not contain it", "nobody questioned it"),
        "paragraph": "student-grad-blocker-unsatisfiable",
    },
    "advisor": {
        "template": "advisor_student_graduation.html",
        "words": ("absent from the plan entirely", "routine on this screen for all 191 students"),
        "paragraph": "ap-grad-blocker-unsatisfiable",
    },
}


def _report() -> dict:
    return {
        "program": "AI",
        "plan_courses_total": 10,
        "plan_courses_passed": 5,
        "percent_courses": 50,
        "remaining_courses": 5,
        "remaining_credits": 15,
        "earned_credits_registrar": 60,
        "planning_baseline_academic_year": 1448,
        "planning_baseline_term": 1,
        "planning_baseline_kind": "recommended_current_term",
        "planning_baseline_credits": 3,
        "planning_baseline_courses_assumed_passed": [
            {"code": "AI433", "name": "Deep Learning", "credits": 3}
        ],
        "chain_floor_terms": 1,
        "capacity_floor_terms_after_planning_baseline": 1,
        "lower_bound_additional_terms": 1,
        "lower_bound_terms_including_planning_baseline": 2,
        "estimated_additional_terms": None,
        "estimated_terms_including_planning_baseline": None,
        "simulation_completed": False,
        "max_credits_per_term": 18,
        "term_plan": [],
        "unresolved_requirements": [
            {
                "code": "AI499",
                "name": "Project",
                "missing_course_prerequisites": ["AI398"],
                "missing_prerequisites_outside_plan": ["MATH204"],
            }
        ],
        "hour_gates": [],
        "scenario_graph": {"items": [], "statusOf": {}, "nameOf": {}},
    }


def _client(role: str, *, advisor_id: str, student_id: int | None, language: str) -> Client:
    user = User.objects.create_user(username=f"notes-{role.lower()}", password="x")
    user.groups.add(Group.objects.get_or_create(name=role)[0])
    set_user_scope(user.id, advisor_id=advisor_id, student_id=student_id)
    client = Client()
    client.force_login(user)
    client.cookies[settings.LANGUAGE_COOKIE_NAME] = language
    return client


def _student_page(monkeypatch: pytest.MonkeyPatch, language: str) -> str:
    Student.objects.create(student_id=STUDENT_ID, program="AI")
    monkeypatch.setattr(
        "core.student_auth_views.load_defaults",
        lambda: {"academic_year": 1448, "term": 1, "currentYear": 1448, "currentTerm": 1},
    )
    monkeypatch.setattr(
        "core.student_auth_views.build_graduation_report",
        lambda *_args, **_kwargs: deepcopy(_report()),
    )
    client = _client(ROLE_STUDENT, advisor_id="", student_id=STUDENT_ID, language=language)
    response = client.get(reverse("student_graduation"))
    assert response.status_code == 200
    return response.content.decode("utf-8")


def _advisor_page(monkeypatch: pytest.MonkeyPatch, language: str) -> str:
    Student.objects.create(
        student_id=STUDENT_ID,
        registration_no=str(STUDENT_ID),
        name="Template Notes Student",
        program="AI",
        section="M",
        advisor_id=ADVISOR_ID,
        status="ACTIVE",
    )
    monkeypatch.setattr(
        "core.portfolio_views.load_defaults",
        lambda: {"currentYear": "1448", "currentTerm": "2"},
    )
    monkeypatch.setattr(
        "core.portfolio_views.build_graduation_report",
        lambda *_args, **_kwargs: deepcopy(_report()),
    )
    monkeypatch.setattr(
        "core.portfolio_views.graduation_presentation_from_tool_results",
        lambda *_args, **_kwargs: {"graph": {"extraNodes": []}},
    )
    client = _client(ROLE_ADVISOR, advisor_id=ADVISOR_ID, student_id=None, language=language)
    response = client.get(
        reverse(
            "advisor_portfolio_student_graduation_page",
            kwargs={"student_id": STUDENT_ID},
        )
    )
    assert response.status_code == 200
    return response.content.decode("utf-8")


PAGES = {"student": _student_page, "advisor": _advisor_page}


@pytest.mark.parametrize("language", ["en", "ar"])
@pytest.mark.parametrize("page", ["student", "advisor"])
def test_no_template_note_is_printed_into_the_page(monkeypatch, page, language):
    note = NOTES[page]
    source = (TEMPLATES / note["template"]).read_text(encoding="utf-8")
    # The words are checked against the page, so they must still be the note's.
    assert all(word in source for word in note["words"])

    html = PAGES[page](monkeypatch, language)

    # The page really is the Arabic or English one, and it listed the blocker the
    # note is written about, so an absent block cannot pass for a clean page.
    assert note["paragraph"] in html
    assert '<bdi dir="ltr">MATH204</bdi>' in html
    assert ("غير مُدرَج في خطة البرنامج" in html) is (language == "ar")
    for marker in ("{#", "#}", "{% comment", "endcomment"):
        assert marker not in html
    for word in note["words"]:
        assert word not in html
