"""The Chrome helper (``chrome_helper/``) at work on one student, and on its way to the portal.

All students one after the other are in test_portal_list_browser.py.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

from core.models import Student, StudentTermSection
from tests.imitation_portal import HOME, pages_of
from tests.live_server_idle import live_server_paused
from tests.portal_helper_support import (
    HELPER,
    IN_A_HURRY,
    NEW_NAME,
    SITE,
    STUDENT,
    PortalHelperBrowser,
    changed,
    expect,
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


class PortalHelperBrowserTests(PortalHelperBrowser):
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
            page = self._open(changed(folder, "background.js", fewer))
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
            page = self._open(changed(folder, "background.js", SOON))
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
            page = self._open(changed(folder, "background.js", SOON))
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
            page = self._open(changed(folder, "background.js", SOON))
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
            page = self._open(changed(folder, "portal.js", *IN_A_HURRY))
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
            # Nor when the line is cut.
            self.portal.cut = ["GET studentStudyPlanEnquiryEng.do preEx"] * 99
            self._read(page)
            expect(said).to_contain_text("The portal could not be reached.", timeout=20_000)
            self.assertEqual(self._reports()[0]["trouble"], "no_connection")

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
        self.assertEqual(self._green(page), [])

    def test_only_what_can_be_pressed_is_green(self) -> None:
        """In the dark theme a green button that is switched off looks like one that works."""
        page = self._open()
        expect(page.locator("#phHelper")).to_contain_text("It is in this Chrome.")
        self.assertEqual(self._green(page), ["Open the portal"])
        self._sign_in(page)
        self.assertEqual(self._green(page), ["Read all students", "Read from the portal"])

    def _older(self, folder: str, *changes: tuple[str, str]) -> tuple[Path, str]:
        """A folder with an older helper in it, and the manifest of the version of today."""
        now = (HELPER / "manifest.json").read_text(encoding="utf-8")
        old = changed(folder, "background.js", *changes)
        version = json.loads(now)["version"]
        (old / "manifest.json").write_text(now.replace(f'"{version}"', '"0.0.1"'), encoding="utf-8")
        return old, now

    def test_the_page_updates_an_older_helper(self) -> None:
        for by_hand in (False, True):
            with (
                self.subTest(by_hand=by_hand),
                tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder,
            ):
                self._an_older_helper_is_updated(folder, by_hand)

    def _an_older_helper_is_updated(self, folder: str, by_hand: bool) -> None:
        old, now = self._older(folder)
        page = self._open(old)
        expect(page.locator("#phHelper")).to_contain_text("Chrome has version 0.0.1 of it")
        self.assertEqual(self._green(page), ["Update the helper"])
        # Without this switch Chrome takes no helper from a folder. A person has it on.
        chrome = page.context.new_page()
        chrome.goto("chrome://extensions/")
        chrome.locator("#devMode").click()
        (old / "manifest.json").write_text(now, encoding="utf-8")
        if by_hand:  # then the page's part of the old one has gone already
            chrome.locator("#dev-reload-button").click()
            expect(chrome.locator("#version")).to_contain_text(json.loads(now)["version"])
        page.bring_to_front()
        page.get_by_role("button", name="Update the helper").click()
        expect(page.locator("#phHelper")).to_contain_text("It is in this Chrome.", timeout=20_000)
        self._sign_in(page)
        self._close()

    def test_an_older_helper_reads_nothing_although_the_person_is_signed_in(self) -> None:
        page = self._open()
        self._sign_in(page)
        with tempfile.TemporaryDirectory() as folder:
            version = json.loads((HELPER / "manifest.json").read_text(encoding="utf-8"))["version"]
            newer = changed(folder, "manifest.json", (f'"{version}"', '"9.9.9"'))
            with self.settings(PORTAL_HELPER_FOLDER=str(newer)):
                page.reload()
                expect(page.locator("#phHelper")).to_contain_text("this page needs 9.9.9")
                # Back in front the page looks after the portal. Here no tab ever counts as hidden.
                page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
                self.assertEqual(page.evaluate(ASKS)["state"], "ready")
                expect(page.get_by_role("button", name="Read all students")).to_be_disabled()
                self.assertEqual(self._green(page), ["Update the helper"])

    def test_a_helper_that_cannot_update_itself_says_what_to_do(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            old, _ = self._older(folder, (", renew };", " };"))
            page = self._open(old)
            page.get_by_role("button", name="Update the helper").click()
            expect(page.locator("#phHelper")).to_contain_text("Close Chrome and open it again")
            self.assertEqual(self._green(page), [])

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
            page = self._open(changed(folder, "manifest.json", everywhere))
            self.assertTrue(page.evaluate(ASKS)["ok"])
            page.goto(f"{SITE}/login/")
            self.assertEqual(page.evaluate(ASKS), {"ok": False, "why": "helper"})
