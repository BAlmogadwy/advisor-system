"""The Seed Advisors button in a real browser: preview, typed password, confirm.

The server side is pinned in test_seed_advisors_view.py. This drives the page
script:
- the preview fills the output box (the old button left it hidden behind
  ``d-none``) and opens the confirm step;
- two different passwords are caught before any request;
- a preview that went stale is refused, and the confirm step closes;
- the confirmed seed clears both password fields and creates the sign-ins with
  the typed password;
- it asks whose account a name belongs to, and wants a password only for a new one.
"""

from __future__ import annotations

import os
import re

# Playwright's synchronous API uses a greenlet loop. The ORM work below is
# synchronous fixture setup; Django's live server handles requests separately.
os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "1")

import pytest  # noqa: E402
from django.conf import settings  # noqa: E402
from django.contrib.auth.models import User  # noqa: E402
from django.contrib.staticfiles.testing import StaticLiveServerTestCase  # noqa: E402
from django.test import Client, override_settings  # noqa: E402
from django.urls import reverse  # noqa: E402

from core.models import AcademicAdvisor, Person, Student  # noqa: E402
from core.services import people_names  # noqa: E402
from core.services.rbac import ROLE_ADVISOR  # noqa: E402
from tests.access_kit import department, person, role  # noqa: E402
from tests.live_server_idle import live_server_paused  # noqa: E402

playwright_api = pytest.importorskip("playwright.sync_api")
sync_playwright = playwright_api.sync_playwright
expect = playwright_api.expect

TYPED = "Typed-First-9241!"
HARBI = "محمد عبدالله حمدي الحربي"
SAADI = "محمد عبدالله ضيف الله الصاعدي"
JAYYAR = "سارة خالد محسن الجيار"


def _student(student_id: int, advisor: str, program: str) -> None:
    Student.objects.create(
        student_id=student_id,
        registration_no=str(student_id),
        name="Seed Student",
        nationality="Saudi",
        status="Active",
        gpa=3.0,
        total_registered_credits=30,
        total_earned_credits=30,
        current_registered_credits=15,
        program=program,
        section="M",
        advisor_id=advisor,
    )


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class SeedAdvisorsButtonTests(StaticLiveServerTestCase):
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
        _student(4100001, HARBI, "AI")
        _student(4100002, SAADI, "DS")

    def _panel(self, language: str = "en"):
        user = User.objects.create_superuser(
            username="seed-button-admin", email="seed-button@example.test", password="unused"
        )
        client = Client()
        client.force_login(user)
        context = self.browser.new_context(
            locale=language, extra_http_headers={"Accept-Language": language}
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
        page.goto(f"{self.live_server_url}{reverse('dashboard')}#advisoradmin")
        expect(page.locator("#advSeedBtn")).to_be_visible()
        return page

    def _advisor_accounts(self) -> list[User]:
        with live_server_paused(self.server_thread):
            return list(User.objects.filter(groups__name=ROLE_ADVISOR))

    def test_preview_then_confirm_with_the_typed_password(self) -> None:
        page = self._panel()
        confirm = page.locator("#advSeedConfirm")
        output = page.locator("#advSeedOutput")
        summary = page.locator("#advSeedSummary")
        meta = page.locator("#advMeta")
        password = page.locator("#advSeedPassword")
        again = page.locator("#advSeedPasswordAgain")
        expect(output).to_be_hidden()
        expect(confirm).to_be_hidden()

        page.click("#advSeedBtn")
        expect(confirm).to_be_visible()
        expect(output).to_be_visible()
        expect(output).to_contain_text("Dry run -- no changes made.")
        expect(summary).to_have_text(re.compile(r"^New advisor sign-ins: 2\. "))
        expect(meta).to_have_text("Check the preview, then confirm. Nothing has changed yet.")
        expect(password).to_be_focused()

        # Two different passwords are caught on the page, and both fields are cleared.
        password.fill(TYPED)
        again.fill(TYPED + "x")
        page.click("#advSeedConfirmBtn")
        expect(meta).to_have_text("The two passwords differ. Type them again.")
        expect(password).to_have_value("")
        expect(again).to_have_value("")

        # A password the rules refuse: the server says why, and the fields are
        # already empty (they are cleared once the request is built).
        password.fill("12345678")
        again.fill("12345678")
        page.click("#advSeedConfirmBtn")
        expect(meta).to_contain_text("breaks the password rules")
        expect(confirm).to_be_visible()
        expect(password).to_have_value("")
        expect(again).to_have_value("")
        expect(password).to_be_focused()  # ready to type it again
        assert self._advisor_accounts() == []

        # A scrape lands after the preview: the confirm is refused, its step closes
        # and the stale table goes with it.
        with live_server_paused(self.server_thread):
            _student(4100003, JAYYAR, "IS")
        password.fill(TYPED)
        again.fill(TYPED)
        page.click("#advSeedConfirmBtn")
        expect(meta).to_have_text(
            "The data changed after the preview, so nothing was changed. Preview again."
        )
        expect(confirm).to_be_hidden()
        expect(output).to_be_hidden()
        expect(password).to_have_value("")
        expect(page.locator("#advSeedBtn")).to_be_focused()
        assert self._advisor_accounts() == []

        # Preview again, and confirm with Enter in the second field. While the
        # seed runs, nothing on the panel can start another step or cancel it.
        page.click("#advSeedBtn")
        expect(summary).to_have_text(re.compile(r"^New advisor sign-ins: 3\. "))
        held = []
        page.route("**/ops/advisors/seed/", lambda route: held.append(route))
        password.fill(TYPED)
        again.fill(TYPED)
        again.press("Enter")
        for _ in range(100):
            if held:
                break
            page.wait_for_timeout(50)
        assert len(held) == 1
        for button in ("#advSeedBtn", "#advSeedConfirmBtn", "#advSeedCancelBtn"):
            expect(page.locator(button)).to_be_disabled()
        held[0].continue_()
        page.unroute("**/ops/advisors/seed/")
        expect(meta).to_have_text("Advisors seeded successfully")
        expect(confirm).to_be_hidden()
        expect(output).to_contain_text("Done: 3 advisor account(s) created")
        expect(password).to_have_value("")
        expect(again).to_have_value("")
        expect(page.locator("#advSeedBtn")).to_be_focused()
        accounts = self._advisor_accounts()
        assert len(accounts) == 3
        assert all(user.check_password(TYPED) for user in accounts)

    @override_settings(ACCESS_ROLES_ENABLED=True)
    def test_the_account_somebody_has_needs_no_password(self) -> None:
        head = person("the.head", role("head", department("CS")))
        names = [people_names.Incoming(HARBI)]
        settled = people_names.settle(names, people_names.TEACHER, source="tests")
        (same,) = settled.people.values()
        people_names.teacher_of(same)
        Person.objects.filter(pk=same.pk).update(user=head)
        Student.objects.filter(advisor_id=SAADI).delete()
        page = self._panel()
        answer = page.locator("#advSeedQuestions select")
        meta = page.locator("#advMeta")

        page.click("#advSeedBtn")
        expect(answer).to_be_focused()
        expect(page.locator("#advSeedPassword")).to_be_visible()

        # Somebody else needs a sign-in, and so a password.
        answer.select_option("another")
        page.click("#advSeedConfirmBtn")
        expect(meta).to_have_text("Type the shared first password twice.")

        answer.select_option(str(same.pk))
        page.click("#advSeedConfirmBtn")
        expect(meta).to_have_text("Advisors seeded successfully")
        with live_server_paused(self.server_thread):
            advisor = AcademicAdvisor.objects.get()
            assert advisor.person == same
            assert Student.objects.get().advisor_id == advisor.advisor_id
            head.userscope.refresh_from_db()
            assert head.userscope.advisor_id == advisor.advisor_id

    def test_the_arabic_page_explains_the_confirm_step_in_arabic(self) -> None:
        page = self._panel("ar")

        page.click("#advSeedBtn")

        expect(page.locator("#advSeedSummary")).to_have_text(
            re.compile(r"^حسابات دخول جديدة للمرشدين: 2\. ")
        )
        expect(page.locator("#advMeta")).to_have_text("راجع المعاينة ثم أكّد. لم يتغير شيء بعد.")
        # The command's table stays left to right inside the Arabic page.
        expect(page.locator("#advSeedOutput")).to_have_attribute("dir", "ltr")
