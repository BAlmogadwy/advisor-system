"""The exam timetable page opened in Chromium, for the tests that lay it out for real.

One browser for a class, the department that tests/exam_student_export_fixture.py makes up, and a
saved timetable of it: fifteen days, Sunday of week 1 to Thursday of week 3, its five exams where
PLACES says and none of them pinned. `open_page` opens it as a member of the exam committee sees it,
at one size, in one language and one theme. The live check is off there: a move stays an unsaved
change until a check is asked for. A script error on any page fails its test. Nothing leaves the
machine (tests/browser_isolation.py).
"""

from __future__ import annotations

import os

# Playwright's synchronous API runs through a greenlet; fixture creation is
# synchronous ORM work while Django serves the page on its own thread.
os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "1")

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.core.cache import cache
from django.test import Client, override_settings

from core import authz
from core.models import ExamTimetableRun
from core.services.exam_timetable import build_exam_timetable
from core.services.rbac import ROLE_EXAM_COMMITTEE, ensure_role_groups
from tests.exam_source_factory import EXAM_TERM
from tests.exam_student_export_fixture import build_population, save_payload, saved_payload
from tests.live_server_idle import live_server_paused
from tests.test_exam_rosters_browser import WIDE_FONT

playwright_api = pytest.importorskip("playwright.sync_api")
expect = playwright_api.expect
sync_playwright = playwright_api.sync_playwright

LABEL = "Spring finals"
DAYS = [f"W{week}-{day}" for week in (1, 2, 3) for day in ("Sun", "Mon", "Tue", "Wed", "Thu")]
P1, P2 = "08:00-10:00", "13:00-15:00"
#: Two exams share a period of week 1, and every week holds at least one.
PLACES = [
    {"course_code": "MATH101", "day": "W1-Sun", "period": P1},
    {"course_code": "IS201", "day": "W1-Sun", "period": P1},
    {"course_code": "CS101", "day": "W1-Mon", "period": P2},
    {"course_code": "PHYS103 (1)", "day": "W2-Wed", "period": P1},
    {"course_code": "PHYS103 (2)", "day": "W3-Thu", "period": P2},
]
#: Resolved once every colour and place that was changing has arrived. What a part inherits sets out
#: when its parent has arrived, so it asks until nothing moves (a job's wheel turns for ever).
FADED = """async () => {
  const going = () => document.getAnimations().some(one =>
    one.playState === 'running' && one.effect.getComputedTiming().iterations !== Infinity);
  for (let tick = 0; tick < 200 && going(); tick++) await new Promise(done => setTimeout(done, 16));
}"""


@override_settings(EXAM_JOBS_ENABLED=False)
class ExamPageBrowserCase(StaticLiveServerTestCase):
    #: No saved timetable: the page opens on the setup.
    without_run = False
    #: The name of the saved timetable, as the page's bar says it.
    label = LABEL

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls._pw = sync_playwright().start()
        cls.browser = cls._pw.chromium.launch()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.browser.close()
        cls._pw.stop()
        super().tearDownClass()

    def setUp(self) -> None:
        cache.clear()
        authz._rate_buckets.clear()
        self.populate()
        ensure_role_groups()
        self.run_id = None if self.without_run else self.saved_run()

    def populate(self) -> None:
        """The students and the courses they are registered in."""
        build_population()

    def saved_run(self) -> int:
        """The timetable of PLACES, made by the real build; the pins that placed it are taken off."""
        result = build_exam_timetable(
            label=LABEL,
            days=DAYS,
            periods=[P1, P2],
            pinned=PLACES,
            seed=7,
            assign_rooms=True,
            rebalance_invigilators=False,
            of=EXAM_TERM,
        )
        assert result.get("status") == "ok", result
        run = ExamTimetableRun.objects.get(pk=result["run_id"])
        payload = saved_payload(run)
        assert {
            (entry["course_code"], entry["day"], entry["period"]) for entry in payload["schedule"]
        } == {(place["course_code"], place["day"], place["period"]) for place in PLACES}
        payload["pinned"] = []
        save_payload(run, payload)
        return run.pk

    def open_page(
        self,
        language: str,
        width: int,
        *,
        height: int = 900,
        theme: str = "light",
        touch: bool = False,
        wide_font: bool = False,
        whole_menu: bool = False,
        view: str = "",
        before=None,
    ):
        """The page on the saved timetable (on the setup without one), its fonts and exams there.

        The side menu is narrow on this page until its reader opens it: `whole_menu`.
        `before` is called with the browser's context before the page is asked for."""
        # Pages opened before stay open, and may still be asking for the run list.
        with live_server_paused(self.server_thread):
            users = get_user_model().objects
            user = users.create_user(username=f"exam-page-{users.count()}")
            user.groups.add(Group.objects.get(name=ROLE_EXAM_COMMITTEE))
            client = Client()
            client.force_login(user)
        context = self.browser.new_context(
            locale="ar" if language == "ar" else "en-US",
            extra_http_headers={"Accept-Language": language},
            viewport={"width": width, "height": height},
            has_touch=touch,
            is_mobile=touch,
        )
        cookies = {
            settings.SESSION_COOKIE_NAME: client.cookies[settings.SESSION_COOKIE_NAME].value,
            settings.LANGUAGE_COOKIE_NAME: language,
        }
        context.add_cookies(
            [
                {"name": name, "value": value, "url": self.live_server_url}
                for name, value in cookies.items()
            ]
        )
        self.addCleanup(context.close)
        context.add_init_script(
            f"try {{ localStorage.setItem('theme', {theme!r}); "
            "localStorage.setItem('exam-timetable-live-update', 'off'); } catch (error) {}"
        )
        if whole_menu:
            context.add_init_script(
                "try { localStorage.setItem('sidebar-tool-open', '1'); } catch (error) {}"
            )
        if wide_font:
            context.add_init_script(WIDE_FONT)
        if before:
            before(context)
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        self.addCleanup(lambda: self.assertEqual(errors, []))
        address = f"{self.live_server_url}/exam-timetable/"
        if self.run_id:
            page.goto(f"{address}?run={self.run_id}" + (f"&view={view}" if view else ""))
            expect(page.locator("#examRunTitle")).to_contain_text(self.label)
            expect(page.locator("#schedGrid .et-course").first).to_be_attached()
        else:
            page.goto(address)
            expect(page.locator("#progList input").first).to_be_attached()
        page.evaluate("async () => { await document.fonts.ready; return true; }")
        return page

    def move_through_the_panel(self, page, code: str, day: str, period: str) -> None:
        """An unsaved change, as it is made on every size of screen: the exam's panel, then Move….
        A phone shows one day at a time: there the exam is one of the day shown."""
        page.locator(f'#schedGrid .et-course[data-course="{code}"] [data-exam-details]').focus()
        page.keyboard.press("Enter")
        expect(page.locator("#examInspector")).to_be_visible()
        page.locator("#examInspectorMove").click()
        expect(page.locator("#examMoveDialog")).to_be_visible()
        page.locator("#examMoveDay").select_option(day)
        page.locator("#examMovePeriod").select_option(period)
        page.locator("#confirmExamMove").click()
        expect(page.locator("#examMoveDialog")).to_be_hidden()
        expect(page.locator("#examChangesTray")).to_be_visible()
        page.locator("#examInspectorClose").click()
        expect(page.locator("#examInspector")).to_be_hidden()
