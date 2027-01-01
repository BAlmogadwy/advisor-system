"""The Chrome helper (``chrome_helper/``) at work: the real helper in a real Chromium, this site, and
an imitation of the portal on this computer (``tests/imitation_portal.py``).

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

from core.models import AuditLog, Student, StudentTermSection
from core.services import section_snapshot_guard
from core.services.academic_settings import save_defaults
from tests import browser_isolation
from tests.imitation_portal import (
    HOME,
    PORTAL_HOST,
    SIGN_IN_HOST,
    STAFF,
    ImitationPortal,
    pages_of,
)
from tests.live_server_idle import live_server_paused, wait_for_live_server

# Playwright leaves an event loop marked as running in the thread of a test.
os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "1")

playwright_api = pytest.importorskip("playwright.sync_api")
expect = playwright_api.expect

HELPER = Path(settings.BASE_DIR) / "chrome_helper"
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


def _changed(folder: str, file: str, *changes: tuple[str, str]) -> Path:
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
#: A sign-in page that does not come is given up sooner.
SOON = ("SIGN_IN_WITHIN = 12000", "SIGN_IN_WITHIN = 900")
#: Any page that the helper's script is in may ask like this. Asked again and again: the script may
#: come a moment after the page.
ASKS = """() => new Promise(done => {
  window.addEventListener('message', event => event.data.answer && done(event.data.answer));
  const ask = { to: 'student-pages-helper', id: 0, ask: 'state' };
  const again = setInterval(() => window.postMessage(ask, '*'), 100);
  setTimeout(() => { clearInterval(again); done('no answer'); }, 1500);
})"""


@override_settings(DEBUG=True, ALLOWED_HOSTS=["*"], PORTAL_HELPER_FOLDER=str(HELPER))
class PortalHelperBrowserTests(StaticLiveServerTestCase):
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

    def _open(self, helper: Path | None = HELPER) -> Any:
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
            profile.name, channel="chromium", args=flags, reduced_motion="reduce"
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

    def _portal_tab(self, page: Any) -> Any:
        """The tab that the button opens."""
        with page.context.expect_page() as opened:
            page.get_by_role("button", name="Open the portal").click()
        return opened.value

    def _sign_in(self, page: Any) -> Any:
        tab = self._portal_tab(page)
        tab.locator("#signIn").click()
        tab.locator("#yes").click()
        expect(page.locator("#phPortal")).to_contain_text("You are signed in there.")
        return tab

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

    # ── the whole way ──

    def test_one_student_is_read_shown_and_saved(self) -> None:
        for self.portal.charset in ("windows-1256", "utf-8"):
            with self.subTest(charset=self.portal.charset):
                self._one_student_is_read_shown_and_saved()

    def _one_student_is_read_shown_and_saved(self) -> None:
        with live_server_paused(self.server_thread):
            Student.objects.filter(pk=STUDENT).update(name="Name Before")
        page = self._open()
        expect(page.locator("#phHelper")).to_contain_text("It is in this Chrome.")
        expect(page.locator("#phRead")).to_be_disabled()
        self._sign_in(page)
        self._read(page)
        expect(page.locator("#phWho")).to_have_text(f"{NEW_NAME} · {STUDENT} · CS2")
        expect(page.locator("#phWho bdi")).to_have_text(NEW_NAME)
        expect(page.locator("#phFound")).to_have_text(
            "Read: 30 courses of the study plan, and 1 section in the timetable of 1448/1."
        )
        expect(page.locator("#phWeek tbody")).to_contain_text("Sun 09:00–10:15")
        name = page.locator("#phNew tbody tr", has_text="Name").first
        expect(name.locator("td")).to_have_text(["Name Before", NEW_NAME])
        # Shown, and not kept yet.
        self.assertEqual(self._names_of_the_student(), "Name Before")
        page.get_by_role("button", name="Save on this computer").click()
        expect(page.locator("#phKept")).to_contain_text("Saved on this computer.")
        self.assertEqual(self._names_of_the_student(), NEW_NAME)
        self.assertEqual([one["way"] for one in self._reports()], ["quick", "quick"])
        self._what_left_the_portal_is_only_the_student()
        self.assertEqual(self.trouble, [])

    def _what_left_the_portal_is_only_the_student(self) -> None:
        self.assertTrue(self.sent)
        sent = json.dumps(self.sent, ensure_ascii=False)
        self.assertIn(NEW_NAME, sent)
        for secret in (STAFF, *self.portal.sessions, "jsessionid", "href", "<script", "<input"):
            self.assertNotIn(secret, sent)
        asked = [one for one in self.portal.asked if one not in SIGNING_IN]
        self.assertTrue(asked)
        self.assertEqual([one for one in asked if not ENQUIRIES.fullmatch(one)], [])

    def test_a_form_that_only_its_own_script_can_send_is_sent_by_the_tab(self) -> None:
        self.portal.only_by_script = True
        page = self._open()
        self._sign_in(page)
        self._read(page)
        self._shown(page)
        reports = self._reports()
        self.assertEqual([one["way"] for one in reports], ["ordinary", "ordinary"])
        self.assertEqual([one["quick"] for one in reports], ["form_again", "form_again"])
        self.assertEqual(
            reports[0]["form"],
            {
                "method": "post",
                "to": "studentStudyPlanEnquiryEng.do",
                "asks": ["ex"],
                "fields": ["token:hidden", "StudentNumber:text", "send:button"],
                "script": True,
            },
        )
        self.assertEqual(len(page.context.pages), 2, "the portal's form opened a tab of its own")
        self._what_left_the_portal_is_only_the_student()

    def test_an_answer_with_the_form_beside_it_is_known_by_the_number(self) -> None:
        self.portal.form_stays = True
        page = self._open()
        self._sign_in(page)
        for self.portal.only_by_script, way in ((False, "quick"), (True, "ordinary")):
            with self.subTest(way=way):
                self._read(page)
                self._shown(page)
                self.assertEqual([one["way"] for one in self._reports()], [way, way])
                self._read(page, 4990109)
                expect(page.locator("#phSaid")).to_contain_text("no student with this number")
        self._what_left_the_portal_is_only_the_student()

    # ── the portal's habits ──

    def test_a_session_that_is_stuck_on_the_error_page_is_replaced(self) -> None:
        self.portal.stuck = 2
        page = self._open()
        tab = self._portal_tab(page)
        tab.locator("#signIn").click(timeout=20_000)
        tab.locator("#yes").click()
        expect(page.locator("#phPortal")).to_contain_text("You are signed in there.")
        # Two were given up, and the one that the person signed in with was kept.
        self.assertEqual(
            [one["stuck"] for one in self.portal.sessions.values()], [True, True, False]
        )

    def test_new_sessions_are_not_asked_for_without_end(self) -> None:
        self.portal.stuck = 99
        with tempfile.TemporaryDirectory() as folder:
            fewer = ("NEW_SESSIONS = 6", "NEW_SESSIONS = 2")
            page = self._open(_changed(folder, "background.js", fewer))
            tab = self._portal_tab(page)
            said = page.locator("#phPortal")
            expect(said).to_contain_text("The portal shows its own error page.", timeout=20_000)
            page.wait_for_timeout(3000)
            self.assertEqual(len(self.portal.sessions), 3)
            # "Wait a minute, then press the button again."
            self.portal.stuck = 1
            page.get_by_role("button", name="Open the portal").click()
            tab.locator("#signIn").wait_for(timeout=20_000)

    def test_a_sign_in_page_that_never_comes_is_opened_again(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            page = self._open(_changed(folder, "background.js", SOON))
            # First it hangs. Then Chrome shows an error in its place. It tries again by itself, twice
            # within some seconds and then after half a minute. The helper does not wait so long.
            sign_in = "GET staffLogin.do preLogin"
            self.portal.silent = [sign_in]
            page.get_by_role("button", name="Open the portal").click()
            self._until(lambda: not self.portal.silent)
            self.portal.cut = [sign_in] * 6
            self._until(lambda: any(tab.locator("#signIn").count() for tab in page.context.pages))

    def test_a_person_who_is_signing_in_is_never_pulled_back(self) -> None:
        """Not at Microsoft, and not where they leave while the helper still waits for the portal."""
        with tempfile.TemporaryDirectory() as folder:
            page = self._open(_changed(folder, "background.js", SOON))
            self.portal.silent = ["GET studentStudyPlanEnquiryEng.do preEx"]
            tab = self._portal_tab(page)
            self._until(lambda: not self.portal.silent)
            page.wait_for_timeout(1200)
            tab.locator("#signIn").click()
            tab.locator("#yes").wait_for()
            page.get_by_role("button", name="Open the portal").click()
            page.wait_for_timeout(3000)
            self.assertEqual(tab.locator("#yes").count(), 1)
            tab.locator("#yes").click()
            expect(page.locator("#phPortal")).to_contain_text("You are signed in there.")
            self.assertEqual(self.portal.asked.count("GET staffLogin.do preLogin"), 1)

    def test_nor_from_a_page_that_is_not_there_in_full(self) -> None:
        """Its last part never comes. The person has gone on, and Microsoft takes its time."""
        with tempfile.TemporaryDirectory() as folder:
            page = self._open(_changed(folder, "background.js", SOON))
            self.portal.silent = ["GET portal.js", "GET Microsoft"]
            tab = self._portal_tab(page)
            tab.locator("#signIn").wait_for()
            # Playwright's own click would wait for Microsoft's page.
            tab.evaluate("document.getElementById('signIn').click()")
            self._until(lambda: not self.portal.silent)
            page.wait_for_timeout(4000)
            self.assertEqual(self.portal.asked.count("GET staffLogin.do preLogin"), 1)
            expect(page.locator("#phPortal")).to_contain_text("If that tab stays empty, close it")

    def test_nor_by_the_button_while_the_portal_is_slow(self) -> None:
        page = self._open()
        tab = self._portal_tab(page)
        tab.locator("#signIn").wait_for()
        self.portal.silent = ["GET studentStudyPlanEnquiryEng.do preEx", "GET Microsoft"]
        tab.goto(f"{HOME}staffWelcomePage.do")
        # Its page is asked how it stands there, and will know that after twelve seconds.
        self._until(lambda: len(self.portal.silent) == 1)
        page.bring_to_front()
        page.get_by_role("button", name="Open the portal").click()
        in_front = "async () => (await chrome.tabs.query({ active: true })).map(tab => tab.url)"
        helper = page.context.service_workers[0]
        self._until(lambda: helper.evaluate(in_front) == [f"{HOME}staffWelcomePage.do"], 6)
        # The person goes on by themselves, and Microsoft takes its time.
        tab.evaluate("location.assign('staffLogin.do?ex=authLogin')")
        self._until(lambda: not self.portal.silent)
        page.wait_for_timeout(13_000)
        self.assertEqual(self.portal.asked.count("GET staffLogin.do preLogin"), 1)

    def test_the_button_leads_to_the_sign_in_page(self) -> None:
        page = self._open()
        tab = self._portal_tab(page)
        tab.locator("#signIn").wait_for()
        press = page.get_by_role("button", name="Open the portal")
        # It is there already, and is not opened again under the person's hand.
        press.click()
        page.wait_for_timeout(2000)
        self.assertEqual(self.portal.asked.count("GET staffLogin.do preLogin"), 1)
        # Also where something else stands at its address.
        busy = {"status": 503, "body": "<h1>Service Unavailable</h1>"}
        address = f"{HOME}staffLogin.do?ex=preLogin"
        tab.route(address, lambda route: route.fulfill(**busy), times=1)
        tab.goto(address)
        press.click()
        tab.locator("#signIn").wait_for()
        # From any other page of the portal.
        tab.goto(f"{HOME}staffWelcomePage.do")
        press.click()
        tab.locator("#signIn").click()
        tab.locator("#yes").click()
        expect(page.locator("#phPortal")).to_contain_text("You are signed in there.")
        # Whoever is signed in stays where they are.
        press.click()
        page.wait_for_timeout(2000)
        self.assertEqual(tab.url, f"{HOME}staffWelcomePage.do")

    def test_pressing_again_opens_a_sign_in_page_that_did_not_come(self) -> None:
        page = self._open()
        sign_in = "GET staffLogin.do preLogin"
        self.portal.silent = [sign_in]
        press = page.get_by_role("button", name="Open the portal")
        press.click()
        self._until(lambda: not self.portal.silent)
        page.wait_for_timeout(5000)
        # A slow one is given its twelve seconds, unless the person presses again.
        self.assertEqual(self.portal.asked.count(sign_in), 1)
        press.click()
        there = "#signIn"
        self._until(lambda: any(tab.locator(there).count() for tab in page.context.pages), 6)
        self.assertEqual((self.portal.asked.count(sign_in), len(page.context.pages)), (2, 2))

    def test_an_answer_that_never_comes_is_asked_for_again(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            page = self._open(_changed(folder, "portal.js", *IN_A_HURRY))
            self._sign_in(page)
            self.portal.silent = [
                "GET studentStudyPlanEnquiryEng.do preEx",
                "POST studentSchedualEnquiry.do ex",
                "POST studentSchedualEnquiry.do ex",
            ]
            self._read(page)
            self._shown(page)
            self.assertEqual(self.portal.silent, [])
            # And not for ever.
            self.portal.silent = ["GET studentStudyPlanEnquiryEng.do preEx"] * 3
            self._read(page)
            said = page.locator("#phSaid")
            expect(said).to_contain_text("did not answer in time", timeout=20_000)
            self.assertEqual(self._reports()[0]["trouble"], "slow")

    # ── what goes wrong is said ──

    def test_what_goes_wrong_is_said_and_nothing_is_saved(self) -> None:
        page = self._open()
        said = page.locator("#phSaid")
        self._sign_in(page)

        self._read(page, 12)
        expect(said).to_have_text("A student number has 7 digits.")

        self._read(page, 4990109)
        expect(said).to_have_text("The portal has no student with this number.")

        over = self.portal.students[STUDENT]["timetable"].replace("1448", "1447")
        self.portal.students[STUDENT]["timetable"] = over
        self._read(page)
        expect(said).to_contain_text("1447/1 is neither the running term (1448/1) nor the next")
        expect(page.locator("#phResult")).to_be_hidden()

        del self.portal.students[STUDENT]["timetable"]
        self._read(page)
        expect(page.locator("#phFound")).to_contain_text("The portal shows no timetable")
        expect(page.get_by_role("button", name="Save on this computer")).to_be_hidden()

        self.portal.sign_out_everybody()
        self._read(page)
        expect(said).to_contain_text("The portal wants you to sign in again.")
        expect(page.locator("#phPortal")).to_contain_text("Sign in there")
        self.assertEqual(self._reports()[0]["trouble"], "signed_out")

        self.assertEqual(self._names_of_the_student(), "Name Before")
        with live_server_paused(self.server_thread):
            self.assertFalse(StudentTermSection.objects.exists())
        self.assertEqual(self.trouble, [])

    def test_a_second_reading_cannot_start_beside_the_first(self) -> None:
        """Or one student would be on the screen, and another one saved."""
        page = self._open()
        self._sign_in(page)
        page.evaluate("""() => { window.looked = 0; window.addEventListener('message',
          event => { if (event.data.answer?.state) window.looked += 1; }); }""")
        held: list[Any] = []
        page.route("**/ops/portal-helper/read/", lambda route: held.append(route))
        read = page.get_by_role("button", name="Read from the portal")
        self._read(page)
        self._until(lambda: held)
        # The portal is looked at again in the middle of it, and is ready.
        page.get_by_role("button", name="Open the portal").click()
        page.wait_for_function("window.looked > 0")
        expect(read).to_be_disabled()
        held.pop().continue_()
        self._shown(page)
        expect(read).to_be_enabled()
        page.get_by_role("button", name="Save on this computer").click()
        self._until(lambda: held)
        expect(read).to_be_disabled()
        held.pop().continue_()
        expect(page.locator("#phKept")).to_contain_text("Saved on this computer.")
        expect(read).to_be_enabled()

    def test_another_page_opened_in_the_tab_meanwhile_does_no_harm(self) -> None:
        page = self._open()
        tab = self._sign_in(page)
        self.portal.silent = ["GET studentStudyPlanEnquiryEng.do preEx"]
        self._read(page)
        self._until(lambda: not self.portal.silent)
        tab.reload()
        self._shown(page)
        first, second = self._reports()
        self.assertEqual((first["quick"], first["way"]), ("closed", "ordinary"))
        self.assertEqual(second["way"], "quick")

    def test_only_what_is_noted_is_called_noted(self) -> None:
        page = self._open()
        self._sign_in(page)
        said = page.locator("#phSaid")
        answers = [
            (lambda route: route.abort(), "This site did not answer."),
            (lambda route: route.fulfill(status=500, body="<h1>Error</h1>"), "an error (500)."),
            (lambda route: route.fulfill(status=401, body='{"error": "x"}'), "signed out of this"),
        ]
        for answer, words in answers:
            with self.subTest(words=words):
                page.route("**/ops/portal-helper/read/", answer, times=1)
                self._read(page)
                expect(said).to_contain_text(words)
                expect(said).not_to_contain_text("is noted")
        self.portal.students[STUDENT]["plan"] = pages_of(4990102)["plan"] + str(STUDENT)
        self._read(page)
        expect(said).to_contain_text("is noted on this computer")

    def test_coming_back_to_the_page_looks_at_the_portal_again(self) -> None:
        page = self._open()
        tab = self._portal_tab(page)
        tab.locator("#signIn").wait_for()
        page.reload()
        expect(page.locator("#phPortal")).to_contain_text("Sign in there")
        tab.locator("#signIn").click()
        tab.locator("#yes").click()
        self._until(lambda: tab.url.endswith("staffWelcomePage.do"))
        page.wait_for_timeout(2500)
        expect(page.locator("#phPortal")).to_contain_text("Sign in there")
        # What Chrome does when its tab is chosen; here every tab counts as chosen.
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        expect(page.locator("#phPortal")).to_contain_text("You are signed in there.")

    def test_a_closed_tab_is_noticed(self) -> None:
        page = self._open()
        self._sign_in(page).close()
        self._read(page)
        expect(page.locator("#phSaid")).to_contain_text("The portal’s tab is closed")
        expect(page.locator("#phPortal")).to_contain_text("Not open yet.")
        # The person is still signed in there: a new tab is enough.
        self._portal_tab(page)
        expect(page.locator("#phPortal")).to_contain_text("You are signed in there.")

    # ── who the helper answers ──

    def test_without_the_helper_the_page_says_how_to_add_it(self) -> None:
        page = self._open(helper=None)
        expect(page.locator("#phHelper")).to_contain_text("It is not in this Chrome yet.")
        expect(page.locator("#phHow")).to_contain_text(str(HELPER))
        expect(page.get_by_role("button", name="Open the portal")).to_be_disabled()

    def test_an_older_helper_is_told_to_be_renewed(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            version = json.loads((HELPER / "manifest.json").read_text(encoding="utf-8"))["version"]
            old = _changed(folder, "manifest.json", (f'"{version}"', '"0.0.1"'))
            page = self._open(old)
            expect(page.locator("#phHelper")).to_contain_text("Chrome has version 0.0.1")
            expect(page.get_by_role("button", name="Open the portal")).to_be_disabled()

    def test_no_other_page_reaches_the_helper(self) -> None:
        page = self._open()
        self._sign_in(page)
        self.assertEqual(page.evaluate(ASKS)["state"], "ready")
        other = page.context.new_page()
        other.goto(f"{SITE}/login/")
        self.assertEqual(other.evaluate(ASKS), "no answer")

    def test_a_page_that_has_the_script_is_still_refused(self) -> None:
        """The second lock: background.js looks at the address of the page that asks."""
        with tempfile.TemporaryDirectory() as folder:
            everywhere = ("8036/ops/portal-helper/*", "8036/*")
            page = self._open(_changed(folder, "manifest.json", everywhere))
            self.assertTrue(page.evaluate(ASKS)["ok"])
            page.goto(f"{SITE}/login/")
            self.assertEqual(page.evaluate(ASKS), {"ok": False, "why": "helper"})
