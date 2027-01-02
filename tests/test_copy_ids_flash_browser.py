"""Eligibility's "Copy IDs" copies every student of the list and stays itself, however often it is
clicked.

The button once saved its own markup and put a "Copied" in its place for a moment: a second click
in that moment saved the "Copied", and the button read so for good. What is copied is told beside
the page now, and nothing about the button changes.
"""

from __future__ import annotations

import os

os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "1")

import pytest  # noqa: E402
from django.conf import settings  # noqa: E402
from django.contrib.auth.models import User  # noqa: E402
from django.contrib.staticfiles.testing import StaticLiveServerTestCase  # noqa: E402
from django.test import Client  # noqa: E402
from django.urls import reverse  # noqa: E402

playwright = pytest.importorskip("playwright.sync_api")

#: More students than one page of the list shows, in the order of the report.
IDS = [4_410_001 + 7 * n for n in range(130)]
ANSWER = {
    "course_code": "CS101",
    "total_students": 200,
    "per_program": [
        {
            "program": "CS",
            "students": 200,
            "eligible_count": len(IDS),
            "course": {"name": "Programming", "hours": 3, "term": 1},
        }
    ],
    "eligible": [
        {"student_id": one, "program": "CS", "name": "Somebody", "gpa": "3.00", "earned": 30}
        for one in IDS
    ],
}


class CopyIdsFlashTests(StaticLiveServerTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls._pw = playwright.sync_playwright().start()
        cls.browser = cls._pw.chromium.launch()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.browser.close()
        cls._pw.stop()
        super().tearDownClass()

    def _copied(self, page) -> list[str]:
        # Lines, not one string: the Windows clipboard turns "\n" into "\r\n".
        return page.evaluate("() => navigator.clipboard.readText()").splitlines()

    def test_a_second_click_copies_again_and_changes_nothing(self) -> None:
        user = User.objects.create_superuser(
            username="copy-flash", email="copy-flash@example.test", password="unused"
        )
        client = Client()
        client.force_login(user)
        context = self.browser.new_context()
        self.addCleanup(context.close)
        context.grant_permissions(
            ["clipboard-read", "clipboard-write"], origin=self.live_server_url
        )
        context.add_cookies(
            [
                {
                    "name": settings.SESSION_COOKIE_NAME,
                    "value": client.cookies[settings.SESSION_COOKIE_NAME].value,
                    "url": self.live_server_url,
                }
            ]
        )
        page = context.new_page()
        page.route("**/report/course-eligibility/**", lambda route: route.fulfill(json=ANSWER))
        page.goto(f"{self.live_server_url}{reverse('dashboard')}#eligibility")
        page.fill("#elCourse", "CS101")
        page.click("#elRun")
        button = page.locator("#elCopyIds")
        playwright.expect(button).to_be_visible()
        before = button.evaluate("one => one.outerHTML")
        assert "<svg" in before and "Copy" in button.inner_text(), before

        button.click()
        button.click()  # while the first is still being told
        playwright.expect(page.locator("#toast-container")).to_contain_text("130")
        assert button.evaluate("one => one.outerHTML") == before
        assert self._copied(page) == [str(one) for one in IDS]
        page.wait_for_timeout(1_800)  # past any timer a click could have started
        assert button.evaluate("one => one.outerHTML") == before

        # The order of the table is the order of the copy.
        page.locator("#elTable thead .el-id").click()
        page.locator("#elTable thead .el-id").click()
        button.click()
        page.wait_for_function(
            "first => navigator.clipboard.readText().then((all) => all.startsWith(first))",
            arg=str(IDS[-1]),
        )
        assert self._copied(page) == [str(one) for one in reversed(IDS)]
