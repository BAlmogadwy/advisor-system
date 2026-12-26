"""The filters of the Missing High Priority screen, in a real page."""

from __future__ import annotations

import os
from urllib.parse import parse_qs, urlsplit

# Playwright's synchronous API uses a greenlet loop; the ORM work here is only setup.
os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "1")

import pytest  # noqa: E402
from django.conf import settings  # noqa: E402
from django.contrib.auth.models import User  # noqa: E402
from django.contrib.staticfiles.testing import StaticLiveServerTestCase  # noqa: E402
from django.test import Client  # noqa: E402
from django.urls import reverse  # noqa: E402

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import sync_playwright  # noqa: E402

pytestmark = pytest.mark.django_db(transaction=True)


class MissingHighPriorityScreenTests(StaticLiveServerTestCase):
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

    def _open(self, language: str = "en"):
        user = User.objects.create_superuser("hp-browser", "hp@example.test", "unused")
        client = Client()
        client.force_login(user)
        context = self.browser.new_context()
        self.addCleanup(context.close)
        cookies = {
            settings.SESSION_COOKIE_NAME: client.cookies[settings.SESSION_COOKIE_NAME].value,
            settings.LANGUAGE_COOKIE_NAME: language,
        }
        context.add_cookies(
            [{"name": n, "value": v, "url": self.live_server_url} for n, v in cookies.items()]
        )
        page = context.new_page()
        page.goto(f"{self.live_server_url}{reverse('dashboard')}#highpriority")
        # The last thing the script does to this panel when it loads.
        page.wait_for_function(
            "() => document.getElementById('hpXlsx').getAttribute('href') !== '#'"
        )
        page.locator("#hpRun").wait_for(state="visible")
        page.fill("#hpYear", "1448")
        page.fill("#hpSemester", "1")
        return page

    def _asked(self, page, button: str) -> dict[str, list[str]]:
        href = page.locator(button).get_attribute("href")
        assert urlsplit(href).path == "/export/missing-high-priority.xlsx"
        return parse_qs(urlsplit(href).query)

    def test_excel_asks_for_what_the_filters_say_without_running_the_report(self) -> None:
        page = self._open()
        page.fill("#hpProgram", "CS")
        page.fill("#hpJoin", "1445")
        page.fill("#hpSemester", "2")

        for button in ("#hpXlsx", "#exHighPriorityXlsx"):
            asked = self._asked(page, button)
            assert asked["program"] == ["CS"], button
            assert asked["join_years"] == ["1445"], button
            assert (asked["semester"], asked["term_parity"]) == (["2"], ["1"]), button

        # A value set with no event, as a browser does that brings a form back. The field
        # left first: leaving it in the click below would send one.
        page.locator("#hpSemester").blur()
        page.evaluate("() => { document.getElementById('hpProgram').value = 'IS'; }")
        with page.expect_request("**/export/missing-high-priority.xlsx?*") as sent:
            page.click("#hpXlsx")
        assert parse_qs(urlsplit(sent.value.url).query)["program"] == ["IS"]

    def test_the_badge_says_when_an_advanced_setting_is_changed(self) -> None:
        page = self._open()
        badge = page.locator(".hp-adv-defaults-badge")
        assert badge.text_content() == "Using defaults"

        page.click(".hp-advanced-toggle")
        changes = {
            "#hpDiscount": ("half_power_d", "1_over_d"),
            "#hpStudying": ("true", "false"),
            "#hpMinScore": ("3", "2"),
            "#hpTopK": ("5", "10"),
        }
        for field, (changed, back) in changes.items():
            put = page.select_option if field in ("#hpDiscount", "#hpStudying") else page.fill
            put(field, changed)
            assert badge.text_content() == "Changed", field
            put(field, back)
            assert badge.text_content() == "Using defaults", field

    def _a_wrong_join_year_is_explained(self, language: str, words: str) -> None:
        page = self._open(language)
        asked: list[str] = []
        page.on("request", lambda r: "missing-high-priority" in r.url and asked.append(r.url))
        for typed in ("abc", "2024", "45, \u0662\u0660\u0662\u0664"):
            page.evaluate("() => { document.getElementById('hpMeta').textContent = ''; }")
            page.fill("#hpJoin", typed)
            page.click("#hpRun")
            assert words in page.locator("#hpMeta").text_content(), typed
        page.click("#hpXlsx")
        page.wait_for_timeout(200)
        assert asked == []

        # Digits of any keyboard are digits, as they are for the server.
        page.fill("#hpJoin", "\u06f1\u06f4\u06f4\u06f5")
        with page.expect_response("**/report/missing-high-priority/?*") as answer:
            page.click("#hpRun")
        assert answer.value.status == 200

    def test_a_wrong_join_year_is_explained_and_nothing_is_asked(self) -> None:
        self._a_wrong_join_year_is_explained("en", "like 45 or 1445")

    def test_a_wrong_join_year_is_explained_in_arabic(self) -> None:
        self._a_wrong_join_year_is_explained("ar", "45 أو 1445")

    def test_the_faster_decay_is_called_faster(self) -> None:
        page = self._open()
        name = page.locator("#hpDiscount option[value=half_power_d]").text_content()
        assert name == "Faster decay"
