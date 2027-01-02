"""What the browser tests of the Chrome helper (``core/chrome_helper/``) start with: the real helper
in a real Chromium, this site, and an imitation of the portal on this computer
(``imitation_portal.py``).

The browser finds no other address than these three: every name is looked up in a list of its own.
"""

from __future__ import annotations

import http.client
import json
import os
import re
import shutil
import tempfile
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from unittest.mock import patch
from urllib.parse import urlsplit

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
from tests.imitation_portal import (
    PORTAL_HOST,
    SIGN_IN_HOST,
    STAFF,
    ImitationPortal,
    own_certificate,
    pages_of,
)
from tests.live_server_idle import live_server_paused, wait_for_live_server

# Playwright leaves an event loop marked as running in the thread of a test.
os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "1")

playwright_api = pytest.importorskip("playwright.sync_api")
expect = playwright_api.expect

#: The two addresses that the helper answers: a copy on one's own computer, and the live site.
SITE = "http://helper.localhost:8036"
LIVE_SITE = "https://smartacademicadviser.online"
PAGE = "/ops/portal-helper/"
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

#: A file carried over this point, and dropped there: does the page keep the browser from opening it?
DROPS = """([x, y]) => ['dragover', 'drop'].map(kind => {
  const dataTransfer = new DataTransfer();
  dataTransfer.items.add(new File(['<html></html>'], 'dropped.html'));
  const one = new DragEvent(kind, { dataTransfer, bubbles: true, cancelable: true });
  document.elementFromPoint(x, y).dispatchEvent(one);
  return one.defaultPrevented;
})"""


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


class SecureFront:
    """What stands before the live site (Caddy there): it takes the secure connection, and hands
    everything on to the site with the word that it came by one."""

    def __init__(self, site_port: int) -> None:
        class Handler(BaseHTTPRequestHandler):
            def _hand_on(self) -> None:
                sent = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                head = {**dict(self.headers.items()), "X-Forwarded-Proto": "https"}
                site = http.client.HTTPConnection("127.0.0.1", site_port, timeout=60)
                site.request(self.command, self.path, sent, {**head, "Connection": "close"})
                answer = site.getresponse()
                body = answer.read()
                site.close()
                self.send_response_only(answer.status)
                for name, value in answer.getheaders():
                    if name.lower() not in {"connection", "content-length", "transfer-encoding"}:
                        self.send_header(name, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_GET = do_POST = _hand_on

            def log_message(self, *args: object) -> None:
                """Quiet."""

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.socket = own_certificate().wrap_socket(self._server.socket, server_side=True)
        self.port: int = self._server.server_address[1]
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


@override_settings(ALLOWED_HOSTS=["*"], PORTAL_HELPER_USERS=frozenset({"owner"}))
class PortalHelperBrowser(StaticLiveServerTestCase):
    site = SITE
    #: What is said under the button of a list, and how far the list is: of all students.
    list_said, list_count = "#phListSaid", "#phCount"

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

    def _port(self) -> int:
        """Where the site is on this computer."""
        return self.server_thread.port

    def _open(self, helper: Path | None = HELPER, language: str = "en", path: str = PAGE) -> Any:
        """A browser of its own with the helper in it, and the site's page in the first tab."""
        site = urlsplit(self.site)
        names = ", ".join(
            (
                f"MAP {PORTAL_HOST}:443 127.0.0.1:{self.portal.port}",
                f"MAP {SIGN_IN_HOST}:443 127.0.0.1:{self.portal.port}",
                f"MAP {site.hostname}:{site.port or 443} 127.0.0.1:{self._port()}",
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
        where = {"domain": site.hostname, "path": "/", "secure": site.scheme == "https"}
        context.add_cookies(
            [{"name": settings.SESSION_COOKIE_NAME, "value": self.session, **where}]
        )
        page = context.pages[0]
        page.on("pageerror", lambda error: self.trouble.append(str(error)))
        page.on("request", self._note)
        page.goto(f"{self.site}{path}")
        return page

    def _note(self, request: Any) -> None:
        """Of a file that is handed in nothing is noted."""
        if request.method == "POST" and "json" in request.headers.get("content-type", ""):
            self.sent.append(json.loads(request.post_data))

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
        # And back to the page, as a person would: behind another tab each press takes a second or two.
        page.bring_to_front()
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

    def _add(self, *numbers: int) -> None:
        for number in numbers:
            Student.objects.create(
                student_id=number, name="Name Before", status="ACTIVE", program="CS2", section="F"
            )
            self.portal.students[number] = pages_of(number, f"Name {number}")

    def _press(self, page: Any, name: str) -> None:
        page.get_by_role("button", name=name, exact=True).click()

    def _ends(self, page: Any, words: str) -> None:
        expect(page.locator(self.list_said)).to_have_text(words, timeout=40_000)

    def _count(self, page: Any, asked: str, *, within: float = 20_000, **became: int) -> None:
        """So many were asked, and what became of them, all at the same moment: ``read``, ``fresh``,
        ``refused`` and ``failed``."""
        names = {"Read": "read", "With something new": "fresh", "Refused": "refused"}
        names["Failed"] = "failed"
        facts = "".join(f"{name}{became.get(key, '[0-9]+')}" for name, key in names.items())
        said = re.compile(f"^Students{asked}{facts}(Minutes left.*)?$")
        expect(page.locator(self.list_count)).to_have_text(said, timeout=within)

    @contextmanager
    def _in_the_middle_of(self, student: int) -> Iterator[None]:
        """The portal answers for this student only after the block. So "Stop" is pressed in time, also
        on a slow computer: nobody after this student is asked for meanwhile."""
        self.portal.holds_up = student
        yield
        self.portal.holds_up = None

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
