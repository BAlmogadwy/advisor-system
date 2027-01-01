"""The planner board against the REAL endpoints: no route is faked.

The test database is seeded with the curriculum of tests/test_planner_graduation.py (one
registered course, two suggestions with sections); the page loads the student, builds with the
real solver, shows the real graduation projection, lets the adviser pick a section, rebuilds,
saves through the real endpoint and reads the student back; and uses a suggested swap. Every
earlier board test answers its requests from a fake: here the screen and the server have to agree.
"""

from __future__ import annotations

import os

os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "1")

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import Client

from core.models import StudentTermSection, TermSection, TermSectionMeeting, TermSectionProgram
from tests.test_planner_graduation import STUDENT_ID, TERM, YEAR, _seed_curriculum

playwright_api = pytest.importorskip("playwright.sync_api")
expect = playwright_api.expect


class PlannerBoardEndToEndTests(StaticLiveServerTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls._pw = playwright_api.sync_playwright().start()
        cls.browser = cls._pw.chromium.launch()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.browser.close()
        cls._pw.stop()
        super().tearDownClass()

    def _page(self, language="en"):
        user = get_user_model().objects.create_superuser(
            username="planner-e2e", email="planner-e2e@example.test", password="unused"
        )
        client = Client()
        client.force_login(user)
        context = self.browser.new_context(
            locale="ar" if language == "ar" else "en-US",
            extra_http_headers={"Accept-Language": language},
            viewport={"width": 1440, "height": 900},
        )
        self.addCleanup(context.close)
        context.add_cookies(
            [
                {
                    "name": settings.SESSION_COOKIE_NAME,
                    "value": client.cookies[settings.SESSION_COOKIE_NAME].value,
                    "url": self.live_server_url,
                },
                {
                    "name": settings.LANGUAGE_COOKIE_NAME,
                    "value": language,
                    "url": self.live_server_url,
                },
            ]
        )
        page = context.new_page()
        self.errors: list[str] = []
        page.on("pageerror", lambda error: self.errors.append(str(error)))
        self.addCleanup(lambda: self.assertEqual(self.errors, [], "the page threw"))
        return page

    def _saved(self) -> set[tuple[str, str]]:
        """The (course, section) pairs saved as this student's planned timetable."""
        rows = StudentTermSection.objects.filter(
            student_id=STUDENT_ID, academic_year=str(YEAR), term=str(TERM), source="planner"
        ).select_related("term_section")
        return {(r.term_section.course_key, r.term_section.section) for r in rows}

    @staticmethod
    def _week(page) -> list[str]:
        return page.eval_on_selector_all(
            "#plbWeek .wk-b:not([data-kind='alt'])",
            "bs => bs.map(b => [...b.children].filter(c => !c.matches('.wk-nm'))"
            ".map(c => c.textContent.trim()).join(' ')).sort()",
        )

    def _week_after_reload(self, page) -> list[str]:
        page.reload()
        expect(page.locator("#plbRoot")).to_have_attribute("data-loaded", "true")
        expect(page.locator("#plbWeek .wk-b:not([data-kind='alt'])").first).to_be_visible()
        return self._week(page)

    def test_load_build_pick_a_section_rebuild_apply_and_read_back(self) -> None:
        sections = _seed_curriculum()
        # AI331 has two sections (M1 Monday, M2 Wednesday): give them different times so that
        # the section the adviser picks shows in the saved rows and in the week.
        TermSectionMeeting.objects.filter(term_section=sections["AI331", "M2"]).update(
            start_time="11:00", end_time="12:15"
        )
        # No registrar timetable: the saved sections are then what the page reads back as the week
        # (a registrar row outranks them, which the page says and tests/test_planner_board_build_browser.py covers).
        StudentTermSection.objects.filter(student_id=STUDENT_ID).delete()
        page = self._page()
        page.goto(f"{self.live_server_url}/planner/?student={STUDENT_ID}&year={YEAR}&term={TERM}")
        expect(page.locator("#plbRoot")).to_have_attribute("data-loaded", "true")
        expect(page.locator("#plbContext")).to_have_text(f"{STUDENT_ID} · {YEAR}/{TERM}")
        expect(page.locator("#plbWho")).to_have_text("Planner Sample Student")
        new_rows = "#plbPlanList .plb-prow:not(.plb-prow--kept)"
        # Fetch adds no course: Your plan starts empty, and the adviser moves the recommended
        # courses across (the "Recommended" source and "Add all").
        expect(page.locator("#plbSource")).to_be_enabled()
        self.assertEqual(page.locator(new_rows).count(), 0)
        page.select_option("#plbSource", "recommended")
        expect(page.locator("#plbAvailList .plb-arow[data-code='AI331']")).to_be_visible()
        page.click("#plbXAddAll")
        expect(page.locator(new_rows)).not_to_have_count(0)
        planned = page.eval_on_selector_all(new_rows, "rows => rows.map(r => r.dataset.code)")
        self.assertIn("AI331", planned)
        # The sections of the course were read from the server (the catalogue).
        expect(
            page.locator("#plbPlanList .plb-prow[data-code='AI331'] .plb-secbtn")
        ).not_to_have_text("—")

        # Build: the real endpoint and the real solver.
        page.click("#plbBuild")
        expect(page.locator("#plbBuild")).to_have_text("Rebuild options", timeout=45000)
        expect(page.locator("#plbTabs [role='tab']")).not_to_have_count(1)
        # The real projection arrives: the band leaves its loading and its empty states.
        expect(page.locator("#plbGrad")).to_have_attribute("data-state", "ready", timeout=45000)
        expect(page.locator("#plbReview")).to_be_enabled()

        # Open a planned course and tick the section that is NOT the one the build chose.
        page.click("#plbPlanList button[data-act='detail'][data-code='AI331']")
        expect(page.locator("#plbPop")).to_be_visible()
        boxes = page.locator("#plbPop input[name='plbOnly']")
        self.assertEqual(boxes.count(), 2)
        page.locator("#plbPop [data-tsid] >> text=M2").first.click()
        expect(page.locator("#plbPop input[name='plbOnly']:checked")).to_have_count(1)
        self.assertEqual(
            page.locator("#plbPop input[name='plbOnly']:checked").get_attribute("value"),
            str(sections["AI331", "M2"].pk),
        )
        # The tick changed the plan: the build on screen is out of date and cannot be applied.
        expect(page.locator("#plbReview")).to_be_disabled()

        # Rebuild with the pinned section, then review and apply.
        page.click("#plbBuild")
        expect(page.locator("#plbBuild")).to_have_text("Rebuild options", timeout=45000)
        expect(page.locator("#plbBuild")).to_be_enabled(timeout=45000)
        expect(page.locator("#plbGrad")).to_have_attribute("data-state", "ready", timeout=45000)
        expect(page.locator("#plbReview")).to_be_enabled()
        page.click("#plbReview")
        expect(page.locator("#plbApplyDialog")).to_be_visible()
        listed = page.locator("#plbApplyList li").all_inner_texts()
        applied = page.eval_on_selector_all(
            "#plbApplyList li", "ls => ls.map(l => l.querySelector('bdi').textContent.trim())"
        )
        self.assertTrue(any("AI331" in line and "M2" in line for line in listed), listed)
        page.click("#plbApplyGo")
        expect(page.locator("#plbApplyDialog")).to_be_hidden(timeout=30000)
        expect(page.locator("#plbStatus")).to_have_text("Saved", timeout=30000)

        # The database holds exactly the sections of the option applied, as its review listed them:
        # AI331 as M2 (the pinned one) among them. Nothing else was written for the term.
        saved = self._saved()
        self.assertIn(("AI331", "M2"), saved)
        self.assertNotIn(("AI331", "M1"), saved)
        self.assertEqual({course for course, _ in saved}, set(applied))
        self.assertEqual(
            StudentTermSection.objects.filter(student_id=STUDENT_ID).count(), len(saved)
        )

        # The page reloaded the student: the saved line is on screen, and so is the saved section
        # when the page is opened afresh.
        expect(page.locator("#plbBuildLine")).to_contain_text(f"Saved {len(saved)} sections")
        before = self._week(page)
        week = self._week_after_reload(page)
        self.assertEqual(week, before)
        self.assertIn("AI331 M2 11:00–12:15", week)
        self.assertNotIn("AI331 M1 09:00–10:15", week)

    def test_a_suggested_swap_lets_the_course_in(self) -> None:
        sections = _seed_curriculum()
        # STAT305 has one section, held when the registered CS301 M1 is (Sunday); CS301 has
        # another section on Thursday. AI331 fits either way.
        TermSectionMeeting.objects.filter(term_section=sections["STAT305", "M1"]).update(day="SUN")
        other = TermSection.objects.create(
            academic_year="1448",
            term="1",
            course_key="CS301",
            course_code="CS",
            course_number="301",
            course_name="Algorithms",
            section="M2",
            available_capacity=30,
            registered_count=3,
        )
        TermSectionProgram.objects.create(term_section=other, program="PLN")
        TermSectionMeeting.objects.create(
            term_section=other, day="THU", start_time="11:00", end_time="12:15"
        )
        page = self._page()
        page.goto(f"{self.live_server_url}/planner/?student={STUDENT_ID}&year={YEAR}&term={TERM}")
        expect(page.locator("#plbRoot")).to_have_attribute("data-loaded", "true")
        expect(page.locator("#plbSource")).to_be_enabled()
        page.select_option("#plbSource", "eligible")
        for code in ("AI331", "STAT305"):
            page.check(f"#plbAvailList .plb-arow[data-code='{code}'] input[data-act='tick']")
        page.click("#plbXAdd")

        page.click("#plbBuild")
        expect(page.locator("#plbBuild")).to_have_text("Rebuild options", timeout=45000)
        expect(page.locator("#plbSwaps .plb-sw-l")).to_have_text(
            "STAT305 fits if CS301 moves from M1 to M2 (Thu 11:00–12:15)."
        )
        expect(page.locator("#plbSwaps .plb-sw-x")).to_contain_text("STAT305 in M1 (Sun")
        self.assertIn("CS301 M1 09:00–10:15", self._week(page))
        page.click("#plbSwaps .plb-sw-way button")

        # Built again by the real solver: the course is in, beside the one that fitted before.
        expect(page.locator("#plbSwaps")).to_be_hidden(timeout=45000)
        expect(page.locator("#plbReview")).to_be_enabled(timeout=45000)
        week = [block for block in self._week(page) if not block.startswith("AI331")]
        self.assertEqual(week, ["CS301 M2 11:00–12:15", "STAT305 M1 09:00–10:15"])
        # Each class is marked for what it is: added, or moved to another section.
        self.assertEqual(
            page.eval_on_selector_all(
                "#plbWeek .wk-b:not([data-kind='alt'])",
                "bs => bs.map(b => `${b.dataset.code} ${b.dataset.kind}`).sort()",
            ),
            ["AI331 new", "CS301 chg", "STAT305 new"],
        )
        expect(page.locator("#plbTabs [aria-selected='true']")).to_contain_text("CS301 M1 › M2")
        # Nothing is saved by a swap.
        self.assertEqual(self._saved(), set())
