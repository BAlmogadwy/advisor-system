"""What the browser tests of the Chrome helper (``core/chrome_helper/``) start with: the real helper
in a real Chromium, this site, and an imitation of the portal on this computer
(``imitation_portal.py``).

The browser finds no other address than these three: every name is looked up in a list of its own.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import Client, override_settings

from core.models import AuditLog, Student
from core.portal_helper_views import HELPER
from core.services import section_snapshot_guard
from core.services.academic_settings import save_defaults
from tests import browser_isolation
from tests.imitation_portal import PORTAL_HOST, SIGN_IN_HOST, STAFF, ImitationPortal, pages_of
from tests.live_server_idle import live_server_paused, wait_for_live_server

# Playwright leaves an event loop marked as running in the thread of a test.
os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "1")

playwright_api = pytest.importorskip("playwright.sync_api")
expect = playwright_api.expect

SITE = "http://helper.localhost:8036"
PAGE = f"{SITE}/ops/portal-helper/"
STUDENT = 4990101
NEW_NAME = "Name After"
#: What the helper may ask the portal for, beside what the person opens to sign in.
ENQUIRIES = re.compile(
    r"(GET|POST) (studentStudyPlanEnquiryEng|studentSchedualEnquiry)\.do (preEx|ex)"
)
SIGNING_IN = {
    "GET staffLogin.do preLogin",
    "GET staffLogin.do authLogin",
    "GET staffLogin.do authCode",
    "GET staffWelcomePage.do",
}


def changed(folder: str, file: str, *changes: tuple[str, str]) -> Path:
    """A copy of the helper, with these words of one of its files changed."""
    copy = Path(shutil.copytree(HELPER, Path(folder) / "chrome_helper"))
    text = (copy / file).read_text(encoding="utf-8")
    for old, new in changes:
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    (copy / file).write_text(text, encoding="utf-8")
    return copy


#: The same tries as the helper's own, each given up sooner.
IN_A_HURRY = (
    ("{ after: 0, within: 12000 }", "{ after: 0, within: 900 }"),
    ("{ after: 1000, within: 20000 }", "{ after: 50, within: 900 }"),
    ("{ after: 3000, within: 30000 }", "{ after: 50, within: 900 }"),
)


@override_settings(ALLOWED_HOSTS=["*"], PORTAL_HELPER_USERS=frozenset({"owner"}))
class PortalHelperBrowser(StaticLiveServerTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls._pw = playwright_api.sync_playwright().start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls._pw.stop()
        super().tearDownClass()

    def setUp(self) -> None:
        save_defaults(1448, 2, 1448, 1)
        own = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(own.cleanup)
        # A lock of its own: another run of the tests in this folder holds the usual one now and then.
        lock = patch.object(section_snapshot_guard, "_LOCK_PATH", Path(own.name) / "import.lock")
        lock.start()
        self.addCleanup(lock.stop)
        Student.objects.create(
            student_id=STUDENT,
            registration_no=str(STUDENT),
            name="Name Before",
            status="ACTIVE",
            program="CS2",
            section="M",
        )
        owner = Client()
        owner.force_login(User.objects.create_superuser("owner", password="not-used-here"))
        self.session = owner.cookies[settings.SESSION_COOKIE_NAME].value
        self.portal = ImitationPortal()
        self.portal.students[STUDENT] = pages_of(STUDENT, NEW_NAME)
        self.addCleanup(self.portal.close)
        self.contexts: list[Any] = []
        #: Script errors of the site's page, and everything it sent to the site.
        self.trouble: list[str] = []
        self.sent: list[dict[str, Any]] = []
        self.addCleanup(self._close)

    def _close(self) -> None:
        while self.contexts:
            self.contexts.pop().close()
        wait_for_live_server(self.server_thread)

    def _open(self, helper: Path | None = HELPER, language: str = "en") -> Any:
        """A browser of its own with the helper in it, and the site's page in the first tab."""
        names = ", ".join(
            (
                f"MAP {PORTAL_HOST}:443 127.0.0.1:{self.portal.port}",
                f"MAP {SIGN_IN_HOST}:443 127.0.0.1:{self.portal.port}",
                f"MAP helper.localhost:8036 127.0.0.1:{self.server_thread.port}",
                "MAP * ~NOTFOUND",
            )
        )
        flags = [f"--host-resolver-rules={names}", "--ignore-certificate-errors"]
        if helper:
            flags += [f"--disable-extensions-except={helper}", f"--load-extension={helper}"]
        profile = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(profile.cleanup)
        context = self._pw.chromium.launch_persistent_context(
            profile.name,
            channel="chromium",
            args=flags,
            reduced_motion="reduce",
            locale=language,
        )
        self.contexts.append(context)
        # The list of names above keeps this browser on the computer. This would refuse the portal.
        context.unroute(browser_isolation.OFF_SITE)
        where = {"domain": "helper.localhost", "path": "/"}
        context.add_cookies(
            [{"name": settings.SESSION_COOKIE_NAME, "value": self.session, **where}]
        )
        page = context.pages[0]
        page.on("pageerror", lambda error: self.trouble.append(str(error)))
        page.on(
            "request",
            lambda r: r.method == "POST" and self.sent.append(json.loads(r.post_data or "{}")),
        )
        page.goto(PAGE)
        return page

    def _portal_tab(self, page: Any, button: str = "Open the portal") -> Any:
        """The tab that the button opens."""
        with page.context.expect_page() as opened:
            page.get_by_role("button", name=button).click()
        return opened.value

    def _sign_in(self, page: Any) -> Any:
        tab = self._portal_tab(page)
        tab.locator("#signIn").click()
        tab.locator("#yes").click()
        expect(page.locator("#phPortal")).to_contain_text("You are signed in there.")
        return tab

    def _green(self, page: Any) -> list[str]:
        """The buttons that look like the next one to press."""
        return page.locator("#phRoot .btn-primary:visible").all_inner_texts()

    def _facts(self, page: Any, place: str, **wanted: str) -> None:
        """The facts that stand in one place: each has its name, and its value behind it. Here ``_``
        stands for a space in a name."""
        for name, value in wanted.items():
            fact = page.locator(
                f"{place} > div", has=page.get_by_text(name.replace("_", " "), exact=True)
            )
            expect(fact.locator("dd")).to_have_text(value, timeout=20_000)

    def _read(self, page: Any, student: int = STUDENT) -> None:
        page.get_by_label("Student number").fill(str(student))
        page.get_by_role("button", name="Read from the portal").click()

    def _shown(self, page: Any) -> None:
        """The reading that was asked for last is on the screen: it takes the one before away."""
        expect(page.locator("#phWho")).to_be_visible(timeout=20_000)
        expect(page.locator("#phWho")).to_contain_text(NEW_NAME)

    def _until(self, good: Any, seconds: float = 15) -> None:
        end = time.monotonic() + seconds
        while not good():
            self.assertLess(time.monotonic(), end, "it did not happen")
            self.contexts[-1].pages[0].wait_for_timeout(100)

    def _names_of_the_student(self) -> str:
        with live_server_paused(self.server_thread):
            return Student.objects.get(pk=STUDENT).name

    def _reports(self) -> list[dict[str, Any]]:
        with live_server_paused(self.server_thread):
            row = AuditLog.objects.filter(action="portal_helper_read").latest("pk")
        return json.loads(json.loads(row.details_json)["report"])

    def _what_left_the_portal_is_only_the_student(self) -> None:
        self.assertTrue(self.sent)
        sent = json.dumps(self.sent, ensure_ascii=False)
        self.assertIn(NEW_NAME, sent)
        for secret in (STAFF, *self.portal.sessions, "jsessionid", "href", "<script", "<input"):
            self.assertNotIn(secret, sent)
        asked = [one for one in self.portal.asked if one not in SIGNING_IN]
        self.assertTrue(asked)
        self.assertEqual([one for one in asked if not ENQUIRIES.fullmatch(one)], [])
