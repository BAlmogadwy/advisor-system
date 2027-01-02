"""Training letters in a real browser: the student on a phone, the department at a desk, and the
company with the paper in its hand.

What the tests of the pages cannot see:
* a whole letter by presses alone, from the student to the company, with JavaScript and without;
* the picture of the letter that follows the form, "choose all", and a double press that sends once;
* nothing cut, off the page or too small for a finger, at seven widths, in English and Arabic, with
  the normal and with wide fonts, and every text readable in light and dark;
* the keyboard alone;
* no console error, no failed request and nothing that leaves the machine, in any of the above.

Every person and every company here is invented (tests/training_kit.py).
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from contextlib import contextmanager
from unittest import mock

# Playwright's synchronous API runs through a greenlet; the fixtures are written synchronously
# while Django serves the page on its own thread.
os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "1")

import pytest
from django.contrib.sessions.models import Session
from django.test import override_settings
from django.utils import timezone

from core.models import DepartmentExtension, OfficialLetter, ServiceRequest
from core.services.extensions import letters, signatures, switches
from core.services.training import rules, service, setup
from core.services.training.extension import TRAINING
from tests import access_kit
from tests import training_kit as kit
from tests.info_sign_support import ask_the_sign
from tests.test_student_planner_browser import SETTLED, WIDE_FONTS, WIDTHS
from tests.test_timetable_request_browser import (
    DESK,
    FOCUS,
    PHONE,
    STILL,
    UNREADABLE,
    _Browsers,
)

playwright_api = pytest.importorskip("playwright.sync_api")
expect = playwright_api.expect

MINE = "/student/training/"
PICTURE = f"{MINE}letter/"
DRAFT = "/ops/extensions/training/aids/draft/"
#: The controls that the keyboard passes on its way to one.
BEFORE = (
    "xpath=preceding::*[self::a[@href] or self::button or self::input or self::select"
    " or self::summary]"
)
#: How Chromium, Firefox and Safari's engine call a request that the page gave up.
GIVEN_UP = ("net::ERR_ABORTED", "NS_BINDING_ABORTED", "Load request cancelled")
LIST = "/ops/training/"
SERVICES = "/ops/extensions/"
SETTINGS = "/ops/extensions/training/aids/"
#: What is not seen whole of a department in the table of the services, and of the question
#: whether to switch there. Where a row is a block, its name has no ground of its own.
CUT = """() => {
  const row = document.querySelector('#training-aids'), cut = [], block = getComputedStyle(row).display === 'grid';
  if (block && getComputedStyle(row.querySelector('th')).backgroundColor !== 'rgba(0, 0, 0, 0)') cut.push('the name alone is grey');
  for (const [name, one] of [['the department', row], ['the question', row.querySelector('.ext-float')]]) {
    const { top, bottom } = one.getBoundingClientRect();
    for (let box = one.parentElement; box; box = box.parentElement) {
      const edge = box.getBoundingClientRect();
      if (getComputedStyle(box).overflowY !== 'visible' && (top < edge.top - 1 || bottom > edge.bottom + 1)) {
        cut.push(`${name} is cut by ${box.className || box.tagName}`);
      }
    }
  }
  return cut;
}"""
#: Is the middle of something seen? It stands in the window, and nothing lies over it.
SEEN = """(one) => {
  const { left, top, width, height } = one.getBoundingClientRect();
  return one.contains(document.elementFromPoint(left + width / 2, top + height / 2));
}"""
#: The fields of one row that do not stand on one line with the others of it.
UNEVEN = """() => [...document.querySelectorAll('.ext-pair')].flatMap((pair) => {
  const all = [...pair.querySelectorAll('.form-control')].map((one) => ({
    name: one.name,
    row: one.closest('.ux-field').getBoundingClientRect().top,
    top: one.getBoundingClientRect().top,
  }));
  return all
    .filter((one) => all.some((other) => other.row === one.row && Math.abs(other.top - one.top) > 0.6))
    .map((one) => one.name);
})"""
#: The longest names there are: an English one of the record, and what a form takes.
LONG_EN = "ABDULRAHMAN MOHAMMED ABDULAZIZ BIN ABDULLAH ALMUTAIRIX"
LONG_AR = "عبدالرحمن محمد عبدالعزيز بن عبدالله بن عبدالمحسن المثال الطويل"
LONG_TO = (
    "الشركة السعودية لتقنية المعلومات والحلول الرقمية المتقدمة المحدودة (Example Digital Ltd.)"
)


class _Department(_Browsers):
    """The department of AI and data science, ready and switched on."""

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls.enterClassContext(
            override_settings(
                EXTENSIONS_ENABLED=True,
                ACCESS_ROLES_ENABLED=True,
                PUBLIC_SITE_URL="",
                STUDENT_ADVISOR_V2_ENABLED=False,
            )
        )

    def _invent(self) -> None:
        Session.objects.all().delete()
        self.head = kit.ready()
        self.member = kit.member("committee", side="F")
        kit.student()

    def _watch_failure(self, request) -> None:
        # So is the picture of a letter when the form is sent, or when something newer is typed.
        if request.url.endswith((PICTURE, DRAFT)) and request.failure in GIVEN_UP:
            return
        super()._watch_failure(request)

    def _in_sight(self, page, *what) -> None:
        """Each of these is seen where the page has come to rest."""
        page.wait_for_load_state()
        page.wait_for_function(SETTLED, arg=page.viewport_size["width"])
        for one in what:
            self.assertTrue(one.evaluate(SEEN), str(one))

    def _case(self, page, case) -> None:
        self._go(page, f"{LIST}{case.reference}/")

    def _anybody(self, language: str = "en", **how):
        """A browser that nobody signed in with."""
        page = self._page(self.member, language, **how)
        page.context.clear_cookies()
        return page


class TheWholeWayTests(_Department):
    def test_a_letter_by_presses_alone_from_the_student_to_the_company(self) -> None:
        for script in (True, False):
            with self.subTest(script=script):
                # The student, on a phone.
                student = self._page(4400001, viewport=PHONE, script=script)
                self._go(student, MINE)
                form = student.locator("#trainingForm-new")
                form.get_by_label("Full name in Arabic").fill("سارة أحمد المثال")
                company = form.get_by_label("Name of the company")
                expect(company).to_be_hidden()
                form.get_by_text("One company by name").click()
                expect(company).to_be_visible()
                company.fill("شركة المثال")
                if script:
                    picture = form.locator(".ext-letter img")
                    expect(picture).to_have_attribute("src", re.compile("^blob:"))
                form.get_by_role("button", name="Send the request").click()
                expect(student.locator("#extNotice")).to_contain_text("Sent. Its number is TRN-")
                case = self._db(ServiceRequest.objects.get)
                card = student.locator(f"#{case.reference}")
                expect(card).to_have_attribute("data-state", "COMMITTEE")
                expect(card).to_contain_text("With the training committee")

                # The committee, at a desk: the number in the menu leads to the letter.
                desk = self._page(self.member, script=script)
                self._go(desk, LIST)
                expect(self._sidebar_count(desk, LIST)).to_have_text("1")
                desk.get_by_role("link", name=case.reference).click()
                expect(desk.locator("#trainingCase")).to_contain_text("108 of 100 hours")
                desk.locator("#caseApprove").click()
                expect(desk.locator("#extNotice")).to_have_text(f"{case.reference} is issued.")
                expect(desk.locator("#tab-approve")).to_have_text("To approve 0")
                expect(self._sidebar_count(desk, LIST)).to_have_count(0)

                # The student is told on the home page, and opens it.
                self._go(student, "/student/")
                student.get_by_role("link", name="Open training letters").click()
                expect(card).to_have_attribute("data-state", "READY")
                expect(card.locator(".ext-new")).to_be_visible()
                link = card.get_by_role("link", name="Open the letter (PDF)")
                answer = student.request.get(self.live_server_url + link.get_attribute("href"))
                self.assertEqual(answer.headers["content-type"], "application/pdf")
                self.assertTrue(answer.body().startswith(b"%PDF-"))

                # The company types the code that stands on the paper.
                letter = self._db(OfficialLetter.objects.get)
                company_page = self._anybody("ar", viewport=PHONE, script=script)
                self._go(company_page, "/check/")
                typed = letters.dashed(letter.check_code).lower().replace("-", " ")
                company_page.locator("#checkCode").fill(typed)
                company_page.get_by_role("button", name="التحقق").click()
                verdict = company_page.locator("#checkResult")
                expect(verdict).to_have_attribute("data-state", "GENUINE")
                expect(company_page.locator("[data-row=name]")).to_contain_text("سارة أحمد المثال")
                expect(company_page.locator("[data-row=to]")).to_contain_text("شركة المثال")
                # The English name begins under the Arabic one, at the right. The words are there before
                # the stylesheet of the page is, and without it both names stand on one line.
                company_page.wait_for_load_state()
                begin = company_page.locator("[data-row=name] dd").evaluate(
                    """dd => [...dd.children].map(one => {
                        const words = document.createRange(); words.selectNodeContents(one);
                        return words.getBoundingClientRect().right; })"""
                )
                self.assertAlmostEqual(*begin, delta=1)

                # The head withdraws it, and the same page says so at once.
                head = self._page(self.head, script=script)
                self._case(head, case)
                head.locator("#do-withdraw > summary").click()
                head.locator("#do-withdraw textarea").fill("The company closed.")
                head.get_by_role("button", name="Withdraw it").click()
                expect(head.locator("#extNotice")).to_have_text("The letter is withdrawn.")
                company_page.reload()
                expect(verdict).to_have_attribute("data-state", "WITHDRAWN")
                self._go(student, MINE)
                expect(card).to_have_attribute("data-state", "WITHDRAWN")
                expect(card).to_contain_text("The company closed.")
                expect(card.get_by_role("link")).to_have_count(0)

                self._close()
                self._db(lambda: (OfficialLetter.objects.all().delete(), self._forget()))
        self.assertEqual(self.trouble, [])

    def _forget(self) -> None:
        ServiceRequest.objects.all().delete()

    def test_a_letter_comes_back_and_is_sent_again(self) -> None:
        case = self._db(kit.send)
        desk = self._page(self.member)
        self._case(desk, case)
        desk.locator("#do-send_back > summary").click()
        # One question at a time: opening another closes the first.
        desk.locator("#do-refuse > summary").click()
        expect(desk.locator("#do-send_back")).not_to_have_attribute("open", "")
        desk.locator("#do-send_back > summary").click()
        back = desk.locator("#do-send_back")
        back.get_by_role("button", name="Send it back").click()
        # Without a reason it stands open again, and whoever answers is at the reason.
        expect(back.locator("[aria-invalid=true]")).to_be_focused()
        self._in_sight(desk, back.locator("select"), back.locator(".ux-field-error"))
        back.locator("select").select_option("name")
        back.locator("textarea").fill("Please add the family name.")
        back.get_by_role("button", name="Send it back").click()
        expect(desk.locator("#extNotice")).to_contain_text("went back to the student")

        student = self._page(4400001, viewport=PHONE)
        self._go(student, "/student/")
        expect(student.locator("main")).to_contain_text("Your training letter needs a correction")
        self._go(student, MINE)
        card = student.locator(f"#{case.reference}")
        expect(card).to_contain_text("Please add the family name.")
        name = card.get_by_label("Full name in Arabic")
        expect(name).to_have_value(kit.NAME_AR)
        name.fill("سارة")
        card.get_by_role("button", name="Send it again").click()
        # What is wrong stands at the field, what was typed is still there, and it can be changed.
        wrong = card.locator("[aria-invalid=true]")
        expect(wrong).to_be_focused()
        expect(wrong).to_have_value("سارة")
        self._in_sight(student, wrong, card.get_by_text("Please write the full name."))
        name.fill("سارة أحمد علي المثال")
        card.get_by_role("button", name="Send it again").click()
        expect(card).to_have_attribute("data-state", "COMMITTEE")
        self.trouble = [one for one in self.trouble if not one.startswith("400: ")]
        self.assertEqual(self.trouble, [])

    def test_a_request_is_answered_beside_the_list(self) -> None:
        """A large screen has room for both. What narrows the list stays."""

        def two() -> list[ServiceRequest]:
            kit.student(4400002, name="SECOND SAMPLE")
            return [kit.send(4400001), kit.send(4400002)]

        first, second = self._db(two)
        desk = self._page(self.member, viewport={"width": 1440, "height": 900})
        self._go(desk, f"{LIST}?tab=approve&programme=AI")
        panel = desk.locator("#trainingSide")
        # The one on top stands there by itself, its letter with it.
        expect(panel.locator("h2").first).to_have_text("Sara Ahmed Example")
        desk.wait_for_function(
            "document.querySelector('#trainingSide .ext-letter img').naturalWidth > 800"
        )
        desk.locator(f"#{second.reference} .ext-to").click()
        expect(panel.locator("h2").first).to_have_text("Second Sample")

        # A form that floats: its first field is the next thing, and Escape puts it away alone.
        back = panel.locator("#do-send_back")
        back.locator("summary").click()
        expect(back.locator("select")).to_be_focused()
        desk.keyboard.press("Escape")
        expect(back).not_to_have_attribute("open", "")
        expect(back.locator("summary")).to_be_focused()
        expect(panel).to_be_visible()
        back.locator("summary").click()
        back.locator("select").select_option("name")
        back.get_by_role("button", name="Send it back").click()
        expect(desk.locator("#extNotice")).to_contain_text("went back to the student")
        # The address names the one that stands open, for whoever loads the page again.
        narrowed = f"?tab=approve&programme=AI&open={first.reference}"
        expect(desk).to_have_url(f"{self.live_server_url}{LIST}{narrowed}")
        expect(desk.locator("#trainingList tbody tr")).to_have_count(1)
        # The next one stands beside the list at once.
        expect(panel.locator("h2").first).to_have_text("Sara Ahmed Example")
        panel.locator("#caseApprove").click()
        expect(desk.locator("#extNotice")).to_have_text(f"{first.reference} is issued.")
        expect(desk.locator("#trainingEmpty")).to_be_visible()
        self.assertEqual(self.trouble, [])

    def test_words_begun_on_one_request_are_there_after_another_is_answered(self) -> None:
        def three() -> list[ServiceRequest]:
            kit.student(4400002, name="SECOND SAMPLE")
            kit.student(4400003, name="THIRD SAMPLE")
            return [kit.send(sid) for sid in (4400001, 4400002, 4400003)]

        first, second, _third = self._db(three)
        desk = self._page(self.member, viewport={"width": 1440, "height": 900})
        self._go(desk, f"{LIST}?tab=approve&programme=AI")
        panel = desk.locator("#trainingSide")
        back = panel.locator("#do-send_back")

        def write(case: ServiceRequest, who: str, words: str) -> None:
            desk.locator(f"#{case.reference} .ext-to").click()
            expect(panel.locator("h2").first).to_have_text(who)
            back.locator("summary").click()
            back.locator("select").select_option("name")
            back.locator("textarea").fill(words)

        write(second, "Second Sample", "The name on the passport")
        write(first, "Sara Ahmed Example", "Two names are missing.")
        back.get_by_role("button", name="Send it back").click()
        expect(desk.locator("#extNotice")).to_contain_text("went back to the student")
        desk.locator(f"#{second.reference} .ext-to").click()
        expect(panel.locator("h2").first).to_have_text("Second Sample")
        expect(back).to_have_attribute("open", "")
        expect(back.locator("select")).to_have_value("name")
        expect(back.locator("textarea")).to_have_value("The name on the passport")
        now = self._db(lambda: ServiceRequest.objects.get(pk=second.pk).status)
        self.assertEqual(now, second.status)
        self.assertEqual(self.trouble, [])

    def test_words_begun_on_a_request_that_changed_meanwhile_are_not_sent_over_it(self) -> None:
        case = self._db(lambda: kit.send(4400001))

        def status() -> str:
            return self._db(lambda: ServiceRequest.objects.get(pk=case.pk).status)

        desk = self._page(self.member, viewport={"width": 1440, "height": 900})
        self._go(desk, f"{LIST}?tab=approve&programme=AI")
        back = desk.locator("#trainingSide #do-send_back")
        back.locator("summary").click()
        back.locator("select").select_option("name")
        back.locator("textarea").fill("Two names are missing.")
        self._db(lambda: ServiceRequest.objects.filter(pk=case.pk).update(version=case.version + 1))
        desk.reload()
        expect(back.locator("textarea")).to_have_value("Two names are missing.")
        # The server hears which version they were written on, and refuses; the words stay.
        back.get_by_role("button", name="Send it back").click()
        expect(desk.locator("h1")).to_contain_text(case.reference)
        expect(desk.get_by_role("alert")).to_contain_text("changed")
        words = desk.locator("#do-send_back textarea")
        expect(words).to_have_value("Two names are missing.")
        self.assertEqual(status(), case.status)
        # There they have read it again: now it is sent.
        desk.locator("#do-send_back").get_by_role("button", name="Send it back").click()
        expect(desk.locator("#extNotice")).to_contain_text("went back to the student")
        self.assertEqual(status(), ServiceRequest.Status.SENT_BACK)
        self.trouble = [one for one in self.trouble if not one.startswith("409: ")]
        self.assertEqual(self.trouble, [])

    def test_all_that_waits_is_chosen_with_one_press_and_issued_after_a_look(self) -> None:
        def three() -> None:
            for number in (4400002, 4400003):
                kit.student(number, name=f"STUDENT {number}")
            for number in (4400001, 4400002, 4400003):
                kit.send(number)

        self._db(three)
        desk = self._page(self.member)
        self._go(desk, LIST)
        go = desk.get_by_role("button", name="Approve the chosen")
        expect(go).to_be_hidden()
        desk.locator("input[name=pick]").first.check()
        chosen, every = desk.locator("[data-selected-count]"), desk.locator("[data-pick-all]")
        expect(chosen).to_have_text("1")
        expect(every).to_have_js_property("indeterminate", True)
        every.check()
        expect(chosen).to_have_text("3")
        go.click()
        expect(desk.locator("h1")).to_have_text("Issue 3 letters?")
        self.assertEqual(self._db(OfficialLetter.objects.count), 0)
        # Back keeps the ticks, and the button knows of them.
        desk.go_back()
        expect(chosen).to_have_text("3")
        expect(every).to_be_checked()
        go.click()
        desk.get_by_role("button", name="Issue them").click()
        expect(desk.locator("#extNotice")).to_have_text("3 letters issued.")
        self.assertEqual(self._db(OfficialLetter.objects.count), 3)
        self.assertEqual(self.trouble, [])

    def test_a_double_press_sends_one_request(self) -> None:
        page = self._page(4400001, viewport=PHONE)
        self._go(page, MINE)
        page.get_by_label("Full name in Arabic").fill(kit.NAME_AR)
        page.get_by_role("button", name="Send the request").dblclick()
        expect(page.locator("#extNotice")).to_contain_text("Sent.")
        self.assertEqual(self._db(ServiceRequest.objects.count), 1)
        self.assertEqual(self.trouble, [])

    def test_a_second_press_while_the_first_is_on_its_way_is_not_sent(self) -> None:
        """On a slow line there is time for one: a browser would take the second for the first."""
        page = self._page(4400001, viewport=PHONE)
        self._go(page, MINE)
        page.get_by_label("Full name in Arabic").fill(kit.NAME_AR)
        went = page.evaluate(
            """() => {
              const form = document.getElementById('trainingForm-new');
              const button = form.querySelector('button[type=submit]:not([formtarget])');
              let went = 0;
              form.addEventListener('submit', (event) => { if (!event.defaultPrevented) went += 1; });
              form.requestSubmit(button);
              form.requestSubmit(button);
              return [went, button.getAttribute('aria-disabled')];
            }"""
        )
        self.assertEqual(went, [1, "true"])
        expect(page.locator("#extNotice")).to_contain_text("Sent.")
        self.assertEqual(self._db(ServiceRequest.objects.count), 1)
        self.assertEqual(self.trouble, [])

    def test_the_picture_follows_the_form_and_a_failure_stops_nothing(self) -> None:
        page = self._page(4400001)
        asked: list[str] = []
        page.on("request", lambda one: one.url.endswith("/letter/") and asked.append(one.url))
        self._go(page, MINE)
        picture = page.locator(".ext-letter img")
        expect(picture).to_have_attribute("src", re.compile("^blob:"))
        first = picture.get_attribute("src")
        # Typed letter by letter, it is drawn once, after the last one.
        before = len(asked)
        page.get_by_label("Full name in Arabic").press_sequentially("سارة أحمد", delay=15)
        expect(picture).not_to_have_attribute("src", str(first))
        self.assertEqual(len(asked), before + 1)
        # A new tab with the letter does not stop the picture that is due here.
        first = picture.get_attribute("src")
        page.get_by_label("Full name in Arabic").fill(kit.NAME_AR)
        with page.expect_popup():
            page.get_by_role("button", name="Open it larger").click()
        expect(picture).not_to_have_attribute("src", str(first))

        page.route("**/student/training/letter/", lambda route: route.abort())
        page.get_by_text("One company by name").click()
        expect(page.locator("[data-ext-failed]")).to_be_visible()
        page.get_by_label("Name of the company").fill("شركة المثال")
        page.get_by_role("button", name="Send the request").click()
        expect(page.locator("#extNotice")).to_contain_text("Sent.")
        self.trouble = [one for one in self.trouble if "/student/training/letter/" not in one]
        self.assertEqual(self.trouble, [])

    def test_a_picture_on_its_way_is_given_up_when_the_form_is_sent(self) -> None:
        """A browser that gives it up by itself tells the page, which would say for a moment that
        the letter cannot be drawn."""
        page = self._page(4400001)
        held: list = []
        page.route(f"**{PICTURE}", lambda route: held.append(route))
        self._go(page, MINE)
        with page.expect_request(f"**{PICTURE}"):
            page.get_by_label("Full name in Arabic").fill(kit.NAME_AR)
        page.evaluate(
            """() => new MutationObserver(() => console.error('it says that the picture failed'))
                .observe(document.querySelector('[data-ext-failed]'), {attributes: true})"""
        )
        page.route(f"**{MINE}", lambda route: held.append(route))
        with page.expect_event("requestfailed", lambda one: one.url.endswith(PICTURE)):
            page.get_by_role("button", name="Send the request").click(no_wait_after=True)
        page.wait_for_timeout(800)  # a new picture is asked for 600 ms after the last key
        # The first one of the page, the one with the name, and the form itself.
        self.assertEqual(
            [one.request.url.removeprefix(self.live_server_url) for one in held],
            [PICTURE, PICTURE, MINE],
        )
        # Whoever comes back with the browser's own button finds the page as it was, and it asks
        # for the picture that was given up. An answer without a page leaves this one where it is.
        held.pop().fulfill(status=204)
        with page.expect_request(f"**{PICTURE}"):
            page.evaluate("dispatchEvent(new PageTransitionEvent('pageshow', {persisted: true}))")
        gone = f"failed: {self.live_server_url}{MINE} "
        self.assertEqual([one for one in self.trouble if not one.startswith(gone)], [])

    def test_the_whole_form_with_the_keyboard_alone(self) -> None:
        page = self._page(4400001)
        self._go(page, MINE)
        page.get_by_label("Full name in Arabic").focus()
        page.keyboard.type(kit.NAME_AR)
        page.keyboard.press("Tab")
        place = page.evaluate(FOCUS)
        self.assertEqual((place["name"], place["value"]), ("to", "anybody"))
        page.keyboard.press("ArrowDown")
        expect(page.get_by_label("One company by name")).to_be_checked()
        seen = []
        for typed in ("شركة المثال", "", "", ""):
            page.keyboard.press("Tab")
            seen.append(page.evaluate(FOCUS))
            if typed:
                page.keyboard.type(typed)
        self.assertEqual(seen[0]["name"], "organisation")
        self.assertEqual(seen[1]["name"], "due_on")
        self.assertTrue(all(one["ring"] for one in seen), seen)
        page.get_by_role("button", name="Send the request").focus()
        page.keyboard.press("Enter")
        expect(page.locator("#extNotice")).to_be_focused()
        self.assertEqual(self._db(ServiceRequest.objects.get).subject, "شركة المثال")
        self.assertEqual(self.trouble, [])

    def test_enter_in_a_field_sends_the_form_that_it_stands_in(self) -> None:
        """The button that opens the picture stands before the one that sends."""
        page = self._page(4400001)
        self._go(page, MINE)
        page.get_by_label("Full name in Arabic").fill(kit.NAME_AR)
        page.keyboard.press("Enter")
        expect(page.locator("#extNotice")).to_contain_text("Sent.")
        case = self._db(ServiceRequest.objects.get)
        back = {"status": "SENT_BACK", "code": "name", "note": ""}
        actor = kit.actor(self.head)
        self._db(lambda: service.answer(actor, case.reference, case.version, **back))
        self._go(page, MINE)
        page.locator(f"#{case.reference}-name_ar").fill("سارة أحمد عمر المثال")
        page.keyboard.press("Enter")
        expect(page.locator("#extNotice")).to_contain_text("Sent again.")
        self.assertEqual(len(page.context.pages), 1)
        self.assertEqual(self.trouble, [])


class HowItLooksTests(_Department):
    """Every page with the longest names there are, in each state it can be in."""

    def _invent(self) -> None:
        super()._invent()
        self.dean = access_kit.person("dean", access_kit.role("vice_dean", access_kit.college()))
        for number in range(4400002, 4400008):
            kit.student(number, name=LONG_EN)
        # 4400001 asks for the first time. 4400002 has a letter of every kind.
        soon = kit.day(3).isoformat()

        def send(number: int, **typed: str) -> ServiceRequest:
            return kit.send(number, **kit.named(name_ar=LONG_AR, **typed))

        waiting = send(4400002, organisation=LONG_TO, due_on=soon)
        back, refused, gone, ready = (
            send(4400002, organisation=f"{n} {LONG_TO}") for n in ("أ", "ب", "ج", "د")
        )
        head = kit.actor(self.head)
        self._answer(head, back, "SENT_BACK", "organisation")
        self._answer(head, refused, "REFUSED", "other")
        for case in (gone, ready):
            service.approve(head, case.reference, case.version, looked_up=False, site=kit.SITE)
        gone.refresh_from_db()
        service.withdraw(head, gone.reference, gone.version, reason="نص " * 60)
        # That one was read: it is among the earlier ones. The others are still new.
        ServiceRequest.objects.filter(pk=gone.pk).update(seen_at=timezone.now())
        # 4400003 lacks a condition and asked for an exception; 4400004 lacks one and did not ask.
        self.enterContext(pytest.MonkeyPatch.context()).setattr(
            rules, "terms_left", lambda period: 0
        )
        for number in (4400003, 4400004):
            kit.Student.objects.filter(student_id=number).update(total_earned_credits=50)
        exception = send(4400003, organisation=LONG_TO, asks="EXCEPTION", reason="سبب " * 100)
        kit.save("work", {"note": "ملاحظة من القسم للطلاب. " * 12})
        self.cases = {
            "waiting": waiting,
            "back": back,
            "ready": ready,
            "gone": gone,
            "exception": exception,
        }
        self.code = OfficialLetter.objects.get(request=ready).check_code
        self.gone_code = OfficialLetter.objects.get(request=gone).check_code

    @staticmethod
    def _answer(head, case, status: str, code: str) -> None:
        service.answer(
            head, case.reference, case.version, status=status, code=code, note="نص الرد " * 40
        )

    def _unread(self) -> None:
        """Every answer is new again: the page before this one may have shown it."""
        gone = self.cases["gone"].pk
        ServiceRequest.objects.exclude(pk=gone).update(seen_at=None)

    def _pages(self, which: str) -> list[tuple[str, object, str, list[str]]]:
        """(name, whose browser, path, what is pressed first)."""
        case = {name: f"{LIST}{one.reference}/" for name, one in self.cases.items()}
        return {
            "student": [
                ("asking", 4400001, MINE, []),
                (
                    "every kind",
                    4400002,
                    MINE,
                    ["#trainingEarlier > summary", "#trainingLetters .ext-ask > summary"],
                ),
                ("a new one", 4400002, MINE, ["#trainingAsk > summary"]),
                ("a condition is missing", 4400004, MINE, ["#trainingAnyway > summary"]),
                ("nothing typed", 4400001, MINE, ["#trainingForm-new .ext-sends button"]),
                ("home", 4400002, "/student/", []),
            ],
            "desk": [
                ("to approve", self.head, LIST, []),
                ("to decide", self.head, f"{LIST}?tab=decide", []),
                ("with the student", self.head, f"{LIST}?tab=student", []),
                ("issued", self.head, f"{LIST}?tab=done", []),
                ("all", self.head, f"{LIST}?tab=all", []),
                ("nothing found", self.member, f"{LIST}?q=nobody", []),
                ("answered beside", self.head, LIST, ["#trainingSide #do-refuse > summary"]),
                ("sure", self.head, LIST, ["[data-pick-all]", ".picked .btn-primary"]),
                ("sending back", self.head, case["waiting"], ["#do-send_back > summary"]),
                ("correcting", self.head, case["waiting"], ["#do-correct > summary"]),
                ("an exception", self.head, case["exception"], ["#caseHistory > summary"]),
                ("not ours", self.member, case["exception"], []),
                ("withdrawing", self.head, case["ready"], ["#do-withdraw > summary"]),
                ("withdrawn", self.head, case["gone"], ["#caseHistory > summary"]),
            ],
            "settings": [
                ("services", self.dean, "/ops/extensions/", ["#training-aids .ext-ask > summary"]),
                (
                    "settings",
                    self.head,
                    SETTINGS,
                    ["#paper > summary", "#signature .ext-ask summary"],
                ),
                ("example", self.dean, f"{SETTINGS}as-student/", []),
                ("not there", self.head, f"{LIST}TRN-2020-00001/", []),
                ("genuine", None, f"/check/{self.code}/", []),
                ("withdrawn", None, f"/check/{self.gone_code}/", []),
                ("unknown", None, "/check/0000-0000-0000-0000/", []),
                ("the code", None, "/check/", []),
            ],
        }[which]

    def _each(self, which: str, languages=("en", "ar"), themes=("light",)):
        for theme in themes:
            for language in languages:
                for name, who, path, press in self._pages(which):
                    self._db(self._unread)
                    page = (
                        self._anybody(language, theme=theme)
                        if who is None
                        else self._page(who, language, theme=theme)
                    )
                    self._go(page, path)
                    page.add_style_tag(content=STILL)
                    for one in press:
                        page.locator(one).first.click()
                        page.wait_for_load_state()
                    if press:
                        page.add_style_tag(content=STILL)
                    # The rest of the home page is measured by tests of its own.
                    part = "#student-home-training-banner" if name == "home" else "main"
                    yield f"{theme}, {language}, {name}", page, part
                    self._close()
        # A page that says 400 or 404 is meant to.
        self.trouble = [one for one in self.trouble if not re.match("40[04]: ", one)]
        self.assertEqual(self.trouble, [])

    def _fits(self, which: str) -> None:
        wrong: list[str] = []
        for name, page, part in self._each(which):
            wrong += self._misfits(page, name, part)
        self.assertEqual(wrong, [], "\n".join(["", *wrong]))

    def test_nothing_is_cut_on_the_students_pages_and_a_finger_hits_every_control(self) -> None:
        self._fits("student")

    def test_nothing_is_cut_on_the_departments_pages_and_a_finger_hits_every_control(self) -> None:
        self._fits("desk")

    def test_nothing_is_cut_on_the_settings_and_the_check_page(self) -> None:
        self._fits("settings")

    def test_the_question_of_the_switch_is_seen_whole_with_one_department(self) -> None:
        """A head has one row in the table, and the question hangs under it."""
        wrong: list[str] = []
        for language in ("en", "ar"):
            page = self._page(self.head, language)
            self._go(page, SERVICES)
            asks = page.locator("#training-aids .ext-ask")
            for fonts in ("normal", "wide"):
                if fonts == "wide":
                    page.evaluate(WIDE_FONTS)
                for width in WIDTHS:
                    page.set_viewport_size({"width": width, "height": 900})
                    page.wait_for_function(SETTLED, arg=width)
                    asks.locator("summary").click()
                    expect(asks.locator("button")).to_be_focused()
                    wrong += [f"{language}, {fonts}, {width}: {one}" for one in page.evaluate(CUT)]
                    page.keyboard.press("Escape")
            self._close()
        self.assertEqual(wrong, [], "\n".join(["", *wrong]))
        self.assertEqual(self.trouble, [])

    def test_the_sign_beside_the_hours_says_which_hours_count(self) -> None:
        """The sign that all pages share, by mouse, finger and keyboard. Without JavaScript its
        words stand in the line."""
        exception = f"{LIST}{self.cases['exception'].reference}/"
        wrong: dict[str, list[str]] = {}
        for who, path in ((4400004, MINE), (self.head, exception)):
            for language, theme, touch in (
                ("en", "light", False),
                ("ar", "dark", False),
                ("en", "dark", True),
                ("ar", "light", True),
            ):
                size = {"viewport": PHONE} if touch else {}
                page = self._page(who, language, theme=theme, touch=touch, **size)
                self._go(page, path)
                page.add_style_tag(content=STILL)
                line = page.locator(".ext-conditions > li", has=page.locator(".ux-info"))
                sign, text = line.locator(".ux-info"), line.locator("> span").first
                before = sign.locator(BEFORE).locator("visible=true").last
                found = ask_the_sign(page, sign, before)
                if line.bounding_box()["height"] > text.bounding_box()["height"] + 1:
                    found.append("the sign makes its line higher")
                if found:
                    wrong[f"{path} {language} {theme} {touch}"] = found
                self._close()
        self.assertEqual(wrong, {})
        plain = self._page(4400004, script=False)
        self._go(plain, MINE)
        expect(plain.locator(".ux-info")).to_be_hidden()
        expect(plain.locator(".ext-conditions noscript")).to_be_visible()
        self.assertEqual(self.trouble, [])

    def test_every_text_can_be_read_in_light_and_dark(self) -> None:
        weak: list[str] = []
        for which in ("student", "desk", "settings"):
            for name, page, _part in self._each(which, ("en",), ("light", "dark")):
                seen = page.evaluate(UNREADABLE)
                self.assertGreater(seen["checked"], 2, name)
                weak += [f"{name}: {line}" for line in seen["weak"]]
        self.assertEqual(weak, [], "\n".join(["", *weak]))


class TheSettingsByPressesTests(_Department):
    def _invent(self) -> None:
        kit.plans()
        self.head = kit.head()
        self.member = self.head

    def test_a_head_goes_from_nothing_to_on_by_pressing(self) -> None:
        self._from_nothing_to_on(DESK)

    def test_and_so_does_a_head_on_a_phone(self) -> None:
        """The whole page scrolls there, and its bar lies over what stands at the top."""
        self._from_nothing_to_on(PHONE)

    def test_the_bar_of_the_page_hides_no_part_that_it_goes_to(self) -> None:
        """On the smallest phone the bar has four lines, in Arabic."""
        for language in ("en", "ar"):
            for width in (1024, 768, 390, 320):
                page = self._page(self.head, language, viewport={"width": width, "height": 700})
                for part in ("rules", "signature", "work"):
                    self._go(page, f"{SETTINGS}#{part}")
                    self._in_sight(page, page.locator(f"#{part}Title"))
                self._close()
        self.assertEqual(self.trouble, [])

    def _from_nothing_to_on(self, viewport: dict[str, int]) -> None:
        page = self._page(self.head, viewport=viewport)
        self._go(page, "/ops/extensions/")
        aids, said = page.locator("#training-aids"), page.locator("#extNotice")
        expect(aids.locator(".ext-steps li")).to_have_count(4)
        aids.get_by_role("link", name="Confirm the text of the letter").click()
        expect(page).to_have_url(re.compile("#text$"))
        self._in_sight(page, page.locator("#textTitle"))
        # What was saved is said right above the part that comes next.
        for part, then in (("dates", "rules"), ("rules", "text"), ("text", "signature")):
            page.locator(f"#{part}").get_by_role("button", name="Save").click()
            expect(page.locator(f"#extNotice + #{then}")).to_be_attached()
            expect(said).to_be_focused()
            self._in_sight(page, said, page.locator(f"#{then}Title"))
        # What is missing is marked, and the first of it waits to be typed.
        sign = page.locator("#signature")
        sign.get_by_role("button", name="Save").click()
        name = sign.get_by_label("Name under the signature")
        expect(name).to_be_focused()
        self._in_sight(page, name, sign.locator(".ux-field-error").first)
        # The browser forgets a picture that was chosen beside it, so the page asks for it again.
        for typed in ("", "د. مثال المثال"):
            name.fill(typed)
            for label, content in (
                ("Picture of the signature", kit.picture(shadow=True)),
                ("Picture of the stamp", kit.picture(500, 500, ink="#7a1b2f")),
            ):
                sign.get_by_label(label).set_input_files(
                    {"name": "photo.png", "mimeType": "image/png", "buffer": content}
                )
            sign.get_by_role("button", name="Save").click()
            if not typed:
                expect(name).to_be_focused()
                expect(sign.get_by_text("Choose this file again.")).to_have_count(2)
                self.assertEqual(page.evaluate(UNEVEN), [])
        # After the last one the way to the switch is in sight.
        switch = page.get_by_role("link", name="Switch it on")
        expect(switch).to_be_visible()
        expect(said).to_be_focused()
        self._in_sight(page, said, switch)
        switch.click()
        # A switch to look at; a screen reader hears the words that stand in it.
        expect(aids.locator("summary.ext-switch")).to_have_text(re.compile(r"Off\s*Switch on"))
        aids.locator("summary.ext-switch").click()
        aids.get_by_role("button", name="Yes, switch it on").click()
        expect(aids).to_have_attribute("data-on", "true")
        expect(page.locator("#extNotice")).to_have_text("It is on now.")

        def on() -> bool:
            where = kit.department()
            return (
                switches.row_of(setup.KEY, where).is_on
                and not TRAINING.missing(where)
                and signatures.state_of(where)[1] == ""
            )

        self.assertTrue(self._db(on))
        self.trouble = [one for one in self.trouble if not one.startswith("400: ")]
        self.assertEqual(self.trouble, [])

    @contextmanager
    def _new_letter(self, letter, drawn: mock.Mock, words: str) -> Iterator[None]:
        """What is done inside brings a new picture, of a letter with these words. "Open it larger"
        opens the same one."""
        picture = letter.locator("img")
        last = str(picture.get_attribute("src"))
        yield
        expect(picture).not_to_have_attribute("src", last)
        larger = letter.get_by_role("link", name="Open it larger")
        expect(larger).to_have_attribute("href", str(picture.get_attribute("src")))
        expect(letter.locator("[data-ext-failed]")).to_be_hidden()
        self.assertIn(words, str(drawn.call_args.args[0]))

    def test_the_letter_follows_the_settings_before_they_are_saved(self) -> None:
        page = self._page(self.head)
        asked: list[str] = []
        page.on("request", lambda one: one.url.endswith(DRAFT) and asked.append(one.url))
        self._go(page, SETTINGS)
        letter = page.locator(".ext-letter")
        before = page.get_by_label("Before the student's details")
        with mock.patch.object(letters, "preview", wraps=letters.preview) as drawn:
            # The page brings the first picture, and the note for the students is not printed on
            # it. A picture is asked for 600 ms after the last key.
            page.get_by_label("Note on the student's page").fill("A note")
            page.wait_for_timeout(800)
            self.assertEqual(asked, [])
            with self._new_letter(letter, drawn, "كلمات جديدة"):
                before.fill("")
                before.press_sequentially("كلمات جديدة", delay=15)
            self.assertEqual(len(asked), 1)
            # The conditions of a programme are seen on the letter of its own student.
            with self._new_letter(letter, drawn, "(DS490)"):
                page.locator("#rule-DS").get_by_label("Weeks, at least").fill("11")
            self.assertIn("11 أسبوعًا", str(drawn.call_args.args[0]))
            # A text that is too long is told of at once, and the last letter stays in its place.
            stays = str(letter.locator("img").get_attribute("src"))
            before.fill("\n".join(["سطر"] * 90))
            expect(letter.locator("[data-ext-failed]")).to_be_visible()
            expect(letter.locator("img")).to_have_attribute("src", stays)
            with self._new_letter(letter, drawn, "كلمات أخرى"):
                before.fill("كلمات أخرى")
            # Leaving the field tells once more of the same change: nothing is asked for.
            before.blur()
            page.wait_for_timeout(400)
            self.assertEqual(len(asked), 4)
            # Where the line was cut for a moment, it is asked for once more.
            page.route(f"**{DRAFT}", lambda route: route.abort())
            before.fill("كلمات أخيرة")
            expect(letter.locator("[data-ext-failed]")).to_be_visible()
            page.unroute(f"**{DRAFT}")
            with self._new_letter(letter, drawn, "كلمات أخيرة"):
                before.blur()
        with page.expect_popup() as opened:
            letter.get_by_role("link", name="Open it larger").click()
        opened.value.wait_for_function("document.images[0]?.naturalWidth > 800")
        self.assertFalse(self._db(DepartmentExtension.objects.exists))
        # The browser itself notes the letter that was refused, and the line that was cut.
        meant = re.compile(f"400: |failed: .*{DRAFT} ")
        self.trouble = [one for one in self.trouble if not meant.match(one)]
        self.assertEqual(self.trouble, [])
