"""Browser-level checks for the admin graduation-planning workflow."""

import os
import re
from contextlib import contextmanager
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

# Playwright's sync greenlet otherwise looks like an async ORM context to Django.
os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "1")

import pytest
from django.contrib.auth.models import Group, User
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import Client
from django.urls import reverse

from core.models import ProgrammeRequirement, Student
from core.services.academic_settings import save_defaults
from core.services.rbac import ROLE_SUPER_ADMIN
from core.services.student_graduation import REGISTERED_TIMETABLE

playwright = pytest.importorskip("playwright.sync_api")
sync_playwright = playwright.sync_playwright
# Focus is checked with the retrying assertion, never with one read of
# document.activeElement: `autofocus` and the page's own focus calls both land a
# rendering step or an animation frame after the element is drawn.
expect = playwright.expect


STUDENT_ID = 4_881_765


def _report() -> dict:
    return {
        "program": "DS2",
        "plan_courses_total": 3,
        "plan_courses_passed": 1,
        "percent_courses": 33,
        "remaining_courses": 2,
        "remaining_credits": 6,
        "simulation_completed": True,
        "estimated_terms_including_planning_baseline": 2,
        "lower_bound_terms_including_planning_baseline": 2,
        "planning_baseline_kind": REGISTERED_TIMETABLE,
        "planning_baseline_academic_year": 1448,
        "planning_baseline_term": 2,
        "planning_baseline_credits": 3,
        "planning_baseline_courses_assumed_passed": [
            {"code": "DS201", "name": "Registered course", "credits": 3}
        ],
        "term_plan": [
            {
                "sequence": 1,
                "academic_year": 1449,
                "term": 1,
                "waiting_term": False,
                "credits": 6,
                "courses": [
                    {"code": "DS301", "name": "Future course", "credits": 3},
                    {"code": "DS302", "name": "Another course", "credits": 3},
                ],
            }
        ],
        "unresolved_requirements": [],
    }


def _scenario_report() -> dict:
    """DS301 in the first term, and DS302, which it needs, beside it: no other term is left."""
    report = _report()
    [registered] = report["planning_baseline_courses_assumed_passed"]
    added, needed = (
        {**course, "scenario_role": role}
        for course, role in zip(
            report["term_plan"][0]["courses"], ("must_have", "auto_prerequisite"), strict=True
        )
    )
    return {
        **report,
        "planning_baseline_courses_assumed_passed": [registered, added, needed],
        "planning_baseline_credits": 9,
        "term_plan": [],
        "estimated_terms_including_planning_baseline": 1,
        "what_if": {
            "mode": "must_have_current_term",
            "valid": True,
            "must_have_courses": [added],
            "already_in_baseline_courses": [],
            "auto_added_prerequisites": [needed],
            "displaced_baseline_courses": [],
            "same_term_direct_prerequisite_edges": [
                {"course_code": "DS301", "prerequisite_code": "DS302"}
            ],
            "validation_errors": [],
            "comparison": {"timing_effect": "EARLIER", "terms_saved": 1, "term_difference": -1},
        },
    }


class AdminGraduationPlanningBrowserTests(StaticLiveServerTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls._playwright = sync_playwright().start()
        cls.browser = cls._playwright.chromium.launch()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.browser.close()
        cls._playwright.stop()
        super().tearDownClass()

    def setUp(self) -> None:
        Student.objects.create(
            student_id=STUDENT_ID,
            registration_no=str(STUDENT_ID),
            name="Admin Browser Student",
            program="DS2",
            section="F",
            status="ACTIVE",
        )
        ProgrammeRequirement.objects.create(
            program="DS2",
            course_code="DS301",
            course_name="Scenario course",
            programme_term=3,
            credit_hours=3,
            type="Mandatory",
        )
        user = User.objects.create_user(username="admin-graduation-browser", password="x")
        user.groups.add(Group.objects.get_or_create(name=ROLE_SUPER_ADMIN)[0])
        client = Client()
        client.force_login(user)
        self.context = self.browser.new_context(viewport={"width": 390, "height": 844})
        self.context.add_cookies(
            [
                {
                    "name": "sessionid",
                    "value": client.cookies["sessionid"].value,
                    "url": self.live_server_url,
                }
            ]
        )
        self.page = self.context.new_page()

    def tearDown(self) -> None:
        self.context.close()
        super().tearDown()

    @contextmanager
    def _graduation_services(self):
        save_defaults(1448, 2, 1448, 2)
        with (
            patch("core.portfolio_views.build_graduation_report", return_value=_report()),
            patch(
                "core.portfolio_views.graduation_presentation_from_tool_results",
                return_value={"graph": {"extraNodes": []}},
            ),
        ):
            yield

    def test_search_opens_admin_result_with_responsive_layout_and_active_navigation(self):
        landing_path = reverse("admin_graduation_planning_page")
        result_path = reverse(
            "admin_graduation_student_page",
            kwargs={"student_id": STUDENT_ID},
        )

        with self._graduation_services():
            self.page.goto(f"{self.live_server_url}{landing_path}")
            student_input = self.page.locator("#adminGraduationStudentId")
            expect(student_input).to_be_focused()
            student_input.fill(str(STUDENT_ID))
            student_input.press("Enter")
            self.page.wait_for_url(f"**{result_path}")
            self.page.wait_for_selector(".ag-terms")

        assert self.page.locator("#adminGraduationStudentId").input_value() == str(STUDENT_ID)
        assert (
            self.page.locator('.sidebar .nav-link.active[href="/graduation-planning/"]').count()
            == 1
        )
        assert (
            self.page.locator('.sidebar .nav-link.active[href="/advisor-portfolio/"]').count() == 0
        )
        assert self.page.locator("#agRecommendedTab").get_attribute("href") == (
            f"{result_path}?baseline=recommended_current_term"
        )
        assert self.page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")

    def test_invalid_search_is_inline_and_returns_focus_to_the_input(self):
        landing_path = reverse("admin_graduation_planning_page")
        self.page.goto(f"{self.live_server_url}{landing_path}")
        student_input = self.page.locator("#adminGraduationStudentId")
        student_input.fill("not-a-student")
        with self.page.expect_response(lambda response: "student_id=" in response.url) as pending:
            self.page.get_by_role("button", name="Show the forecast", exact=True).click()

        assert pending.value.status == 400
        assert self.page.locator("#adminGraduationSearchError").get_attribute("role") == "alert"
        assert student_input.get_attribute("aria-invalid") == "true"
        # The outcome, whichever puts it there: the re-rendered input's `autofocus`
        # or the page script's focus on an invalid ID. It fails only with neither.
        expect(student_input).to_be_focused()
        assert self.page.locator("#advisorGraduationResults").count() == 0

    def test_admin_can_build_a_shareable_must_have_scenario_with_keyboard_controls(self):
        result_path = reverse(
            "admin_graduation_student_page",
            kwargs={"student_id": STUDENT_ID},
        )

        with (
            self._graduation_services(),
            patch(
                "core.portfolio_views.build_graduation_must_have_scenario",
                return_value=_scenario_report(),
            ),
        ):
            self.page.goto(f"{self.live_server_url}{result_path}")
            field = self.page.get_by_role("combobox", name="Course code or name")
            field.press_sequentially("scenario c")
            expect(self.page.get_by_role("option")).to_have_text(re.compile("DS301.*Scenario"))
            field.press("Enter")
            expect(field).to_have_value("")
            expect(self.page.locator("#adminGradSelectionStatus li")).to_have_count(1)
            assert self.page.locator('[data-course-code="DS301"]').count() == 1
            self.page.locator("#adminGradSameTermPrerequisites").check()
            self.page.get_by_role("button", name="Run", exact=True).click()
            self.page.wait_for_url("**?*must_have=DS301*")
            self.page.wait_for_selector("#agResult")

        query = parse_qs(urlparse(self.page.url).query)
        assert query == {
            "baseline": ["registered_timetable"],
            "must_have": ["DS301"],
            "allow_same_term_prerequisites": ["1"],
        }
        cells = self.page.locator("#agResult tbody :is(th, td)").all_inner_texts()
        assert cells == [
            *("Graduation", "Term 1, 1449", "Term 2, 1448"),
            *("Terms", "2", "1"),
            *("Term 2, 1448", "3 hours", "9 hours"),
            *("Busiest term", "6 hours", "9 hours"),
        ]
        assert self.page.locator("#agResult dl").inner_text().split("\n") == [
            "Prerequisites added",
            "DS302",
        ]
        start = self.page.locator("#agStart .ag-course")
        assert [one.split("\n")[0] for one in start.all_inner_texts()] == [
            "DS201",
            "DS301",
            "DS302",
        ]
        assert start.locator(".ag-role").all_inner_texts() == [
            "Must be taken",
            "Prerequisite added",
        ]
        assert "assumes special approval" in self.page.locator(".ag-side .page-note").inner_text()
        assert self.page.locator("#agRecommendedTab").get_attribute("href") == (
            f"{result_path}?baseline=recommended_current_term&must_have=DS301&"
            "allow_same_term_prerequisites=1"
        )
        assert "must_have=DS301" in self.page.locator(".advisor-grad-export").get_attribute("href")
        assert self.page.locator("#adminGradMustHave").get_attribute("aria-invalid") is None
        assert self.page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")

    def test_invalid_manual_course_keeps_the_forecast_and_focuses_the_error(self):
        result_path = reverse(
            "admin_graduation_student_page",
            kwargs={"student_id": STUDENT_ID},
        )
        with self._graduation_services():
            self.page.goto(f"{self.live_server_url}{result_path}")
            self.page.locator("#adminGradMustHave").fill("NOTINPLAN")
            expect(self.page.locator("#adminGradFound")).to_have_text(
                "No course of the plan matches"
            )
            with self.page.expect_response(
                lambda response: "must_have=NOTINPLAN" in response.url
            ) as pending:
                self.page.get_by_role("button", name="Run", exact=True).click()
            self.page.wait_for_selector("#adminGradScenarioErrors")

        assert pending.value.status == 400
        assert self.page.locator(".ag-terms").count() == 1
        assert self.page.locator(".advisor-grad-export").count() == 0
        expect(self.page.locator("#adminGradScenarioErrors")).to_be_focused()
        assert self.page.locator("#adminGradMustHave").get_attribute("aria-invalid") == "true"
        assert self.page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
