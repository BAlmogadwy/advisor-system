"""The Chrome helper (``core/chrome_helper/``) at work on one student, and on its way to the portal.

All students one after the other are in test_portal_list_browser.py.
"""

from __future__ import annotations

import json
import re
import tempfile
from pathlib import Path
from typing import Any
from unittest.mock import patch

from django.test import override_settings

from core import portal_helper_views
from core.models import Student, StudentTermSection
from core.portal_helper_views import HELPER
from tests.imitation_portal import HOME, pages_of
from tests.live_server_idle import live_server_paused
from tests.portal_helper_support import (
    IN_A_HURRY,
    LIVE_SITE,
    NEW_NAME,
    SITE,
    STUDENT,
    PortalHelperBrowser,
    SecureFront,
    changed,
    expect,
)
from tests.test_college_page import section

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
        self._facts(page, "#phFound", Courses_of_the_study_plan="30", Term="1448/1", Sections="1")
        expect(page.locator("#phNoWeek")).to_be_hidden()
        expect(page.locator("#phWeek tbody")).to_contain_text("Sunday 09:00–10:15")
        name = page.locator("#phNew tbody tr", has_text="Name").first
        expect(name.locator("td")).to_have_text(["Name Before", NEW_NAME])
        # Shown, and not kept yet.
        self.assertEqual(self._names_of_the_student(), "Name Before")
        page.get_by_role("button", name="Save").click()
        expect(page.locator("#phKept")).to_have_text("Saved.")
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
        expect(page.locator("#phNoWeek")).to_be_visible()
        self._facts(page, "#phFound", Courses_of_the_study_plan="30")
        expect(page.locator("#phFound > div")).to_have_count(1)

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
        page.get_by_role("button", name="Save").click()
        self._until(lambda: held)
        expect(read).to_be_disabled()
        held.pop().continue_()
        expect(page.locator("#phKept")).to_have_text("Saved.")
        expect(read).to_be_enabled()

    def test_when_the_answer_to_a_save_is_lost_nobody_says_what_became_of_it(self) -> None:
        """The site may have saved it all the same."""
        page = self._open()
        self._sign_in(page)
        self._read(page)
        self._shown(page)
        kept, save = page.locator("#phKept"), page.get_by_role("button", name="Save")
        for lost in (lambda route: route.abort(), lambda route: route.fulfill(status=502)):
            page.route("**/ops/portal-helper/read/", lost, times=1)
            save.click()
            expect(kept).to_have_text(
                "No answer came from this site. Read the student again to see whether it was saved."
            )
        # An answer that says no is another matter.
        refusal = '{"ok": false, "error": "busy"}'
        page.route(
            "**/ops/portal-helper/read/",
            lambda route: route.fulfill(status=400, body=refusal),
            times=1,
        )
        save.click()
        expect(kept).to_contain_text("Nothing was saved. The site was busy")
        save.click()
        expect(kept).to_have_text("Saved.")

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
        expect(said).to_contain_text("is noted in the audit log")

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

    # ── in Arabic ──

    def test_on_the_arabic_page_every_word_is_arabic(self) -> None:
        """What comes from the portal stays as it is, and so does the name of Chrome."""
        latin = re.compile(r"[A-Za-z]{2,}")
        data = {"Chrome", "VX", "CS", "New", "Advisor", "Validation", "Course", *NEW_NAME.split()}
        data |= {"Before", "ACTIVE", "Active", "Saudi", "CSV", "students", "csv"}
        seen: set[str] = set()

        def look(page: Any, *words: str) -> None:
            for one in words:
                expect(page.locator("#phRoot")).to_contain_text(one, timeout=20_000)
            shown = page.locator("#phRoot").inner_text()
            self.assertEqual(set(latin.findall(shown)) - data, set(), shown)
            seen.update(words)

        page = self._open(language="ar")
        look(page, "موجود في متصفح Chrome هذا.", "لم تُفتح بعد.")
        tab = self._portal_tab(page, button="فتح البوابة")
        look(page, "سجّل الدخول في تبويب البوابة، وستلاحظ هذه الصفحة ذلك.")
        tab.locator("#signIn").click()
        tab.locator("#yes").click()
        look(page, "أنت مسجّل الدخول فيها.")
        number = page.get_by_label("رقم الطالب")
        one = page.get_by_role("button", name="قراءة من البوابة")
        number.fill("12")
        one.click()
        look(page, "رقم الطالب من 7 أرقام.")
        number.fill("4990999")
        one.click()
        look(page, "لا يوجد في البوابة طالب بهذا الرقم.")
        number.fill(str(STUDENT))
        one.click()
        look(
            page, "مقررات الخطة الدراسية", "الأحد", "09:00–10:15", "قيد الدراسة", "المرشد الأكاديمي"
        )
        page.get_by_role("button", name="حفظ", exact=True).click()
        look(page, "تم الحفظ.")
        page.get_by_role("button", name="قراءة جميع الطلاب", exact=True).click()
        look(page, "اكتملت القراءة.", "1 من 1", "لديه جديد")
        self.assertEqual(page.title().partition(" · ")[0], "اكتملت")
        rows = f"student_id,program,section\n{STUDENT},CS2,"
        for side, said in (
            ("", "السطر 2: يجب أن يكون الشطر M أو F."),
            ("F", "ليسوا في الموقع بعد"),
        ):
            file = {
                "name": "students.csv",
                "mimeType": "text/csv",
                "buffer": f"{rows}{side}".encode(),
            }
            page.locator("#phFile").set_input_files(file)
            look(page, said, "كيلوبايت")
        page.get_by_role("button", name="قراءة هؤلاء الطلاب", exact=True).click()
        expect(page.locator("#phFileSaid")).to_have_text("اكتملت القراءة.", timeout=20_000)
        look(page, "اختر ملفًا أو أسقطه هنا")
        self.assertEqual(self.trouble, [])

    def test_a_reason_of_the_site_keeps_its_order_on_the_arabic_page(self) -> None:
        """The scrape's own sentences are in English: each stands in an isolate of its own."""
        week = self.portal.students[STUDENT]["timetable"]
        self.portal.students[STUDENT]["timetable"] = week.replace("1448", "1447")
        page = self._open(language="ar")
        tab = self._portal_tab(page, button="فتح البوابة")
        tab.locator("#signIn").click()
        tab.locator("#yes").click()
        expect(page.locator("#phPortal")).to_contain_text("أنت مسجّل الدخول فيها.")
        page.get_by_label("رقم الطالب").fill(str(STUDENT))
        page.get_by_role("button", name="قراءة من البوابة").click()
        said = page.locator("#phSaid")
        expect(said).to_contain_text("لم يقبل الموقع هذه الصفحات:", timeout=20_000)
        self.assertRegex(said.inner_text(), "\u2068[^\u2069]*1447/1 is neither[^\u2069]*\u2069")
        expect(said).to_contain_text("سُجّل ما حدث في سجل التدقيق.")

    # ── who the helper answers ──

    def test_without_the_helper_the_page_says_how_to_add_it(self) -> None:
        page = self._open(helper=None)
        expect(page.locator("#phHelper")).to_contain_text("It is not in this Chrome yet.")
        with page.expect_download() as got:
            page.locator("#phHow").get_by_role("link", name="Download the helper").click()
        self.assertRegex(got.value.suggested_filename, "^chrome-helper.zip$")
        expect(page.get_by_role("button", name="Open the portal")).to_be_disabled()
        self.assertEqual(self._green(page), [])

    def test_green_is_the_one_button_to_press_next(self) -> None:
        """And never one that is switched off: in the dark theme it would look like one that works."""
        page = self._open()
        expect(page.locator("#phHelper")).to_contain_text("It is in this Chrome.")
        self.assertEqual(self._green(page), ["Open the portal"])
        self._sign_in(page)
        self.assertEqual(self._green(page), ["Read all students"])
        self._read(page)
        self._shown(page)
        self.assertEqual(self._green(page), ["Save"])
        page.get_by_label("Student number").fill("12")
        page.get_by_role("button", name="Read from the portal").click()
        expect(page.locator("#phSaid")).to_have_text("A student number has 7 digits.")
        self.assertEqual(self._green(page), ["Read all students"])
        self._read(page)
        self._shown(page)
        page.get_by_role("button", name="Save").click()
        expect(page.locator("#phKept")).to_have_text("Saved.")
        self.assertEqual(self._green(page), ["Read all students"])
        self.portal.late = 1
        page.get_by_role("button", name="Read all students").click()
        expect(page.get_by_role("button", name="Stop")).to_be_visible()
        self.assertEqual(self._green(page), [])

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
        page.bring_to_front()
        if not by_hand:
            # Nobody has put the new one into the folder yet: the same old one comes back, and now
            # the page says what to do.
            expect(page.locator("#phNewer")).to_be_hidden()
            page.get_by_role("button", name="Update the helper").click()
            newer = page.locator("#phNewer")
            expect(newer).to_be_visible(timeout=20_000)
            expect(newer.get_by_role("link", name="Download the helper")).to_be_visible()
            expect(page.locator("#phHelper")).to_contain_text("Chrome has version 0.0.1 of it")
        (old / "manifest.json").write_text(now, encoding="utf-8")
        if by_hand:  # then the page's part of the old one has gone already
            chrome.locator("#dev-reload-button").click()
            expect(chrome.locator("#version")).to_contain_text(json.loads(now)["version"])
        page.bring_to_front()
        page.get_by_role("button", name="Update the helper").click()
        expect(page.locator("#phHelper")).to_contain_text("It is in this Chrome.", timeout=20_000)
        expect(page.locator("#phNewer")).to_be_hidden()
        self._sign_in(page)
        self._close()

    def test_a_helper_newer_than_the_page_needs_is_good_enough(self) -> None:
        """It was loaded for a newer copy of the site. And 1.10 comes after 1.9."""
        now = (HELPER / "manifest.json").read_text(encoding="utf-8")
        version = f'"{json.loads(now)["version"]}"'
        for has, needs, good in (("1.10", "1.9", True), ("1.9", "1.10", False)):
            with (
                self.subTest(has=has, needs=needs),
                tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder,
                tempfile.TemporaryDirectory() as of_the_site,
            ):
                loaded = changed(folder, "manifest.json", (version, f'"{has}"'))
                wanted = changed(of_the_site, "manifest.json", (version, f'"{needs}"'))
                with patch.object(portal_helper_views, "HELPER", wanted):
                    page = self._open(loaded)
                    button = "Open the portal" if good else "Update the helper"
                    expect(page.locator("#phOpen")).to_have_text(button)
                self._close()

    def test_an_older_helper_reads_nothing_although_the_person_is_signed_in(self) -> None:
        page = self._open()
        self._sign_in(page)
        with tempfile.TemporaryDirectory() as folder:
            version = json.loads((HELPER / "manifest.json").read_text(encoding="utf-8"))["version"]
            newer = changed(folder, "manifest.json", (f'"{version}"', '"9.9.9"'))
            with patch.object(portal_helper_views, "HELPER", newer):
                page.reload()
                expect(page.locator("#phHelper")).to_contain_text("this page needs 9.9.9")
                # Back in front the page looks after the portal. Here no tab ever counts as hidden.
                page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
                self.assertEqual(page.evaluate(ASKS)["state"], "ready")
                expect(page.locator("#phAll")).to_be_disabled()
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
            everywhere = ("http://helper.localhost:8036/ops/portal-helper/*", "http://*/*")
            page = self._open(changed(folder, "manifest.json", everywhere))
            self.assertTrue(page.evaluate(ASKS)["ok"])
            another = "http://another.example/ops/portal-helper/"
            page.route(
                another, lambda r: r.fulfill(content_type="text/html", body="<p>Another</p>")
            )
            for address in (f"{SITE}/login/", another):
                page.goto(address)
                self.assertEqual(page.evaluate(ASKS), {"ok": False, "why": "helper"}, address)


@override_settings(
    ALLOWED_HOSTS=["smartacademicadviser.online"],
    CSRF_TRUSTED_ORIGINS=[LIVE_SITE],
    SECURE_PROXY_SSL_HEADER=("HTTP_X_FORWARDED_PROTO", "https"),
    SECURE_SSL_REDIRECT=True,
    SESSION_COOKIE_SECURE=True,
    CSRF_COOKIE_SECURE=True,
    X_FRAME_OPTIONS="DENY",
    ACCESS_ROLES_ENABLED=True,
)
class OnTheLiveSiteTests(PortalHelperBrowser):
    """The page at its address online, with what settings.py sets there. The address leads to this
    computer, as every other does in these tests."""

    site = LIVE_SITE

    def _port(self) -> int:
        front = SecureFront(self.server_thread.port)
        self.addCleanup(front.close)
        return front.port

    def test_the_same_page_and_the_same_helper_work_there(self) -> None:
        page = self._open()
        self.assertEqual(page.url, "https://smartacademicadviser.online/ops/portal-helper/")
        expect(page.locator("#phHelper")).to_contain_text("It is in this Chrome.")
        self._sign_in(page)
        self._read(page)
        self._shown(page)
        page.get_by_role("button", name="Save").click()
        expect(page.locator("#phKept")).to_have_text("Saved.")
        self.assertEqual(self._names_of_the_student(), NEW_NAME)

        page.get_by_role("button", name="Read all students", exact=True).click()
        expect(page.locator("#phListSaid")).to_have_text("Finished.", timeout=20_000)
        self._facts(page, "#phCount", Students="1 of 1", Read="1", Failed="0")
        self._what_left_the_portal_is_only_the_student()
        self.assertEqual(self.trouble, [])
        cookies = {one["name"]: one["secure"] for one in page.context.cookies(LIVE_SITE)}
        self.assertEqual(set(cookies.values()), {True}, cookies)

        other = page.context.new_page()
        other.goto(f"{LIVE_SITE}/login/")
        self.assertEqual(other.evaluate(ASKS), "no answer")

    def test_the_lists_of_sections_come_there_too(self) -> None:
        self.portal.lists = {"1448/2 M": [section("M1")], "1448/2 F": [section("F1")]}
        page = self._open(path="/ops/sections-import/")
        tab = self._portal_tab(page, "Fetch both lists")
        tab.locator("#signIn").click()
        tab.locator("#yes").click()
        expect(page.locator("#tbody")).to_contain_text("M1", timeout=20_000)
        expect(page.locator("#insertBtn")).to_be_enabled()
        page.locator("#siLists").get_by_role("button", name="Women").click()
        expect(page.locator("#tbody")).to_contain_text("F1", timeout=20_000)
        self.assertEqual(self.trouble, [])
