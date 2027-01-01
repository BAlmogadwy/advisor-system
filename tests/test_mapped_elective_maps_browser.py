"""The maps and the dashboard's plan tracker draw an elective as the courses mapped to it."""

from __future__ import annotations

import os

os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "1")

import pytest
from django.conf import settings
from django.contrib.auth.models import Group, User
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import Client

from core.models import Prerequisite, UserScope
from core.services.academic_settings import save_defaults
from core.services.rbac import ROLE_STUDENT, ROLE_SUPER_ADMIN, ensure_role_groups
from tests.test_mapped_electives import SID, _take, make_plan

playwright = pytest.importorskip("playwright.sync_api")

DRAWN = "()=>[...document.querySelectorAll('svg.prereq-svg g[data-c] text')].map(t=>t.textContent)"


class MappedElectiveMaps(StaticLiveServerTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls.runner = playwright.sync_playwright().start()
        cls.browser = cls.runner.chromium.launch()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.browser.close()
        cls.runner.stop()
        super().tearDownClass()

    def setUp(self) -> None:
        make_plan()
        # The plan map is drawn for a plan that has a prerequisite.
        Prerequisite.objects.create(
            program="MAP2", course_code="FE1", prerequisite_course_code="CORE1"
        )
        ensure_role_groups()

    def _open(self, role: str, path: str, *, width: int = 1280):
        user = User.objects.create_user(username=f"maps-{role}")
        user.groups.add(Group.objects.get(name=role))
        if role == ROLE_STUDENT:
            UserScope.objects.create(user=user, student_id=SID)
        client = Client()
        client.force_login(user)
        context = self.browser.new_context(viewport={"width": width, "height": 900})
        self.addCleanup(context.close)
        context.add_cookies(
            [
                {"name": name, "value": value, "url": self.live_server_url}
                for name, value in (
                    (settings.SESSION_COOKIE_NAME, client.cookies["sessionid"].value),
                    ("advisor_language", "en"),
                )
            ]
        )
        page = context.new_page()
        page.set_default_timeout(20_000)
        page.goto(f"{self.live_server_url}{path}")
        return page

    def _drawn(self, page) -> list[str]:
        page.wait_for_function("()=>document.querySelector('svg.prereq-svg g[data-c]')")
        return page.evaluate(DRAWN)

    def test_the_plan_map(self) -> None:
        drawn = self._drawn(self._open(ROLE_STUDENT, "/student/plan-map/"))
        assert "Q7 +1" in drawn and "M2" in drawn and "M1" not in drawn

    def test_the_plan_as_a_list_on_a_phone(self) -> None:
        page = self._open(ROLE_STUDENT, "/student/plan-map/", width=390)
        page.wait_for_selector("#scGraph [role=listitem]")
        listed = [one.strip() for one in page.locator("#scGraph [role=listitem]").all_inner_texts()]
        assert "Q7 +1" in listed and "M2" in listed and "M1" not in listed

    def test_the_graduation_map_of_the_staff(self) -> None:
        path = f"/graduation-planning/students/{SID}/?baseline=recommended_current_term"
        drawn = self._drawn(self._open(ROLE_SUPER_ADMIN, path))
        assert "Q7 +1" in drawn and "M2" in drawn and "M1" not in drawn

    def _plan_tracker(self) -> tuple[dict[str, str], list[str]]:
        """The rows of the plan with what the dashboard says of each, and its "Action Plan"."""
        page = self._open(ROLE_SUPER_ADMIN, "/#student")
        page.wait_for_function("()=>document.getElementById('loadStudentPlan')?.offsetParent")
        page.locator("#student .fb-search input").first.fill(str(SID))
        page.click("#loadStudentPlan")
        page.wait_for_selector("#student .cr-id", state="attached")
        rows = page.evaluate(
            "()=>Object.fromEntries([...document.querySelectorAll('#student .course-row')].map("
            "r=>[r.querySelector('.cr-id').textContent, r.querySelector('.pill-status').textContent]))"
        )
        picked = page.locator("#studentPlanActionPlan .title").all_text_contents()
        return rows, picked

    def test_the_plan_tracker_of_the_dashboard(self) -> None:
        rows, picked = self._plan_tracker()
        assert "Q7 / Q8 (M1)" in rows
        assert "M2: not named by the department yet" in rows
        assert "FE1" in rows  # not an elective of the programme: the registrar names it
        assert set(picked) == {"CORE1", "Q7 / Q8 (M1)", "M2: not named by the department yet"}

    def test_the_dashboard_plans_no_elective_that_is_being_taken(self) -> None:
        """Q7 counts for M1 now, and the next term is being planned."""
        save_defaults(1448, 2, 1448, 1)
        _take("Q7", "studying")
        rows, picked = self._plan_tracker()
        assert rows["Q7 (M1)"] == "Studying"
        assert rows["CORE1"] == "Can register"
        assert set(picked) == {"CORE1", "M2: not named by the department yet"}
