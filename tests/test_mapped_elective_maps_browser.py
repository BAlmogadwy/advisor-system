"""The maps and the dashboard's plan tracker draw an elective as the courses mapped to it."""

from __future__ import annotations

import os

os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "1")

import pytest
from django.conf import settings
from django.contrib.auth.models import Group, User
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import Client

from core.models import Course, Prerequisite, UserScope
from core.services.academic_settings import save_defaults
from core.services.rbac import ROLE_STUDENT, ROLE_SUPER_ADMIN, ensure_role_groups
from tests.test_mapped_electives import SID, _take, make_plan

playwright = pytest.importorskip("playwright.sync_api")

DRAWN = "()=>[...document.querySelectorAll('.pg-node .pg-code')].map(t=>t.textContent)"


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
        page.wait_for_selector(".pg-node .pg-code")
        return page.evaluate(DRAWN)

    def test_the_plan_map(self) -> None:
        drawn = self._drawn(self._open(ROLE_STUDENT, "/student/plan-map/"))
        assert "Q7 +1" in drawn and "M2" in drawn and "M1" not in drawn

    def test_the_plan_map_on_a_phone(self) -> None:
        drawn = self._drawn(self._open(ROLE_STUDENT, "/student/plan-map/", width=390))
        assert "Q7 +1" in drawn and "M2" in drawn and "M1" not in drawn

    def test_the_graduation_map_of_the_staff(self) -> None:
        path = f"/graduation-planning/students/{SID}/?baseline=recommended_current_term"
        drawn = self._drawn(self._open(ROLE_SUPER_ADMIN, path))
        assert "Q7 +1" in drawn and "M2" in drawn and "M1" not in drawn

    def _plan_tracker(self) -> tuple[object, list[list[str]], list[str]]:
        """The page, the rows of the plan (code, name, state), and what is to be taken next."""
        page = self._open(ROLE_SUPER_ADMIN, "/#student")
        page.wait_for_function("()=>document.getElementById('loadStudentPlan')?.offsetParent")
        page.fill("#studentIdInput", str(SID))
        page.click("#loadStudentPlan")
        page.click("#sdTab-all")
        rows = page.evaluate(
            "()=>[...document.querySelectorAll('#sdRows tr')]"
            ".map(r=>['.sd-code','.sd-name','.sd-state'].map(c=>r.querySelector(c).textContent))"
        )
        page.select_option("#spTargetStrategy", "max")
        return page, rows, page.locator("#sdNext .row-code").all_text_contents()

    def test_the_plan_tracker_of_the_dashboard(self) -> None:
        page, rows, picked = self._plan_tracker()
        assert ["Q7 / Q8 M1", "Q7 name / Q8 name"] in [row[:2] for row in rows]
        assert ["M2", "M2 not named by the department yet"] in [row[:2] for row in rows]
        # Not an elective of the programme: the registrar names it.
        assert ["FE1", "FE1"] in [row[:2] for row in rows]
        assert set(picked) == {"CORE1", "Q7 / Q8", "M2"}
        map_says = page.evaluate(
            "()=>[...document.querySelectorAll('#sdMap .sd-chip')].map(e=>e.textContent)"
        )
        assert "Q7 +1" in map_says and "M2" in map_says and "M1" not in map_says

    def test_the_dashboard_plans_no_elective_that_is_being_taken(self) -> None:
        """Q7 counts for M1 now, and the next term is being planned."""
        save_defaults(1448, 2, 1448, 1)
        _take("Q7", "studying")
        Course.objects.filter(course_code="Q7").update(description="COMPILER DESIGN")
        _page, rows, picked = self._plan_tracker()
        assert ["Q7 M1", "Compiler Design", "Studying"] in rows
        assert next(row[2] for row in rows if row[0] == "CORE1") == "Can register"
        assert set(picked) == {"CORE1", "M2"}
