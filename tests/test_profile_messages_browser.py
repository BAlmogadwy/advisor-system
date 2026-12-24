"""A message on the profile page stays in its card until the next save or its close button."""

from __future__ import annotations

import os

os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "1")

import pytest  # noqa: E402
from django.conf import settings  # noqa: E402
from django.contrib.auth.models import User  # noqa: E402
from django.contrib.staticfiles.testing import StaticLiveServerTestCase  # noqa: E402
from django.test import Client  # noqa: E402
from django.urls import reverse  # noqa: E402

playwright_api = pytest.importorskip("playwright.sync_api")
sync_playwright = playwright_api.sync_playwright
expect = playwright_api.expect


class ProfileMessageBrowserTests(StaticLiveServerTestCase):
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

    def _profile(self, language: str):
        user = User.objects.create_superuser("profile-browser-admin", password="RightOne!48213")
        client = Client()
        client.force_login(user)
        context = self.browser.new_context(extra_http_headers={"Accept-Language": language})
        # Closed before the flush even when a test stops early (closing twice is harmless).
        self.addCleanup(context.close)
        cookie = client.cookies[settings.SESSION_COOKIE_NAME].value
        context.add_cookies(
            [{"name": settings.SESSION_COOKIE_NAME, "value": cookie, "url": self.live_server_url}]
        )
        page = context.new_page()
        page.clock.install()
        page.goto(self.live_server_url + reverse("profile_page"))
        page.wait_for_load_state("load")
        return page

    def test_a_refusal_stays_until_the_next_save_or_its_close_button(self) -> None:
        page = self._profile("en")
        messages = page.locator(".pf-message")
        page.fill("#pfCurrentPwd", "Wrong-One!1")
        page.fill("#pfNewPwd", "NewOne!90314xy")
        page.fill("#pfConfirmPwd", "NewOne!90314xy")
        page.click("#pfSavePassword")
        expect(messages).to_have_text("Current password is incorrect")

        page.clock.run_for(60_000)
        expect(messages).to_be_visible()

        # The next save, on either card, takes it away.
        page.fill("#pfNewUsername", "")
        page.click("#pfSaveUsername")
        expect(messages).to_have_text("Username cannot be empty.")
        expect(page.locator("#pfUsernameCard .pf-message")).to_have_count(1)

        messages.get_by_role("button", name="Close").click()
        expect(messages).to_have_count(0)

    def test_an_answer_that_is_no_json_is_told_in_the_pages_language(self) -> None:
        page = self._profile("ar")
        page.route(
            "**/ops/profile/change-password/",
            lambda route: route.fulfill(status=403, content_type="text/html", body="<p>CSRF</p>"),
        )
        page.fill("#pfCurrentPwd", "Wrong-One!1")
        page.fill("#pfNewPwd", "NewOne!90314xy")
        page.fill("#pfConfirmPwd", "NewOne!90314xy")
        page.click("#pfSavePassword")

        expect(page.locator(".pf-message")).to_contain_text("تعذّر إتمام الطلب")
        page.set_viewport_size({"width": 390, "height": 844})
        shot = os.environ.get("PROFILE_SHOT")
        if shot:
            page.locator("#pfPasswordCard").screenshot(path=shot)
