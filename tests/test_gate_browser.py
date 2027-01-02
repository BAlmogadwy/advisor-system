"""The pages before the app in a real browser (core/gate.html): signing in as a member of staff or as
a student, and what their script adds.

Nothing is cut at any width, in English and Arabic and in fonts as wide as CI's; every text reads in
light and dark; the code is one field drawn as six digits, whatever digits are typed or pasted; the
next code can be asked for when its time has come; and without scripts both ways in still work.
The student is made up (tests/student_planner_support.py) and no mail leaves the machine.
"""

from __future__ import annotations

from datetime import timedelta
from unittest import mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import override_settings
from django.utils import timezone

from core import student_auth_views
from core.models import RateLimitBucket, StudentLoginOTP
from core.services import student_otp
from tests import student_planner_support as sp
from tests.test_timetable_request_browser import PHONE, UNREADABLE, _Browsers, expect

STAFF = "/login/"
STUDENT = "/student/login/"
CODE = "408317"


def _issue(student_id, ip="", *, channel):
    """What the mail would bring: the code this file knows."""
    now = timezone.now()
    return StudentLoginOTP.objects.create(
        student_id=int(student_id),
        code_hash=student_otp._hash(CODE),
        expires_at=now + timedelta(minutes=10),
        consumed=False,
        delivery_channel=channel,
        delivery_status=StudentLoginOTP.DeliveryStatus.ACCEPTED,
        delivery_finished_at=now,
    ).pk


class TheSignInPagesTests(_Browsers):
    def setUp(self) -> None:
        super().setUp()
        issue = mock.patch.object(student_auth_views, "issue_otp", _issue)
        issue.start()
        self.addCleanup(issue.stop)

    def _visitor(self, path: str, language: str = "en", **more):
        """A browser in which nobody is signed in."""
        page = self._page(sp.SID, language, **more)
        page.context.clear_cookies(name=settings.SESSION_COOKIE_NAME)
        self._go(page, path)
        return page

    def _ask(self, page) -> None:
        page.fill("#id_student_id", str(sp.SID))
        page.click(".gate-go")
        expect(page.locator("#id_code")).to_be_attached()

    def _digits(self, page) -> str:
        return "".join(page.locator(".gate-digits span").all_inner_texts())

    def _staff_refused(self, page) -> None:
        page.fill("#id_username", "nobody@taibahu.edu.sa")
        page.fill("#id_password", "not-the-password")
        page.click(".gate-go")
        expect(page.locator("#gateError")).to_be_visible()

    def _code_refused(self, page) -> None:
        self._ask(page)
        page.fill("#id_code", "111111")
        page.click(".gate-go")
        expect(page.locator("#gateWrong")).to_be_visible()

    def _every_state(self, language: str, **more):
        """Each page of the two ways in, with its name, and its help open."""
        for path, acts in (
            (STAFF, {"staff": None, "staff refused": self._staff_refused}),
            (STUDENT, {"id": None, "code": self._ask, "code refused": self._code_refused}),
        ):
            for name, act in acts.items():
                # Each page asks for a code in a browser of its own, sooner than the limits allow.
                self._db(RateLimitBucket.objects.all().delete)
                page = self._visitor(path, language, **more)
                if act:
                    act(page)
                page.click(".gate-help summary")
                yield name, page

    def test_nothing_is_cut_at_any_width_and_a_finger_hits_every_control(self) -> None:
        for language in ("en", "ar"):
            for name, page in self._every_state(language):
                with self.subTest(page=name, language=language):
                    self.assertEqual(self._misfits(page, f"{name}, {language}"), [])
        self.assertEqual(self.trouble, [])

    def test_every_text_reads_in_light_and_dark(self) -> None:
        for theme in ("light", "dark"):
            for name, page in self._every_state("en", theme=theme):
                with self.subTest(page=name, theme=theme):
                    seen = page.evaluate(UNREADABLE)
                    self.assertEqual(seen["weak"], [])
                    self.assertGreater(seen["checked"], 6)

    def test_a_code_is_drawn_as_six_digits_whatever_is_typed_or_pasted(self) -> None:
        page = self._visitor(STUDENT)
        self._ask(page)
        field = page.locator("#id_code")
        expect(field).to_be_focused()
        page.wait_for_load_state("load")  # what is typed is looked at by the script
        page.keyboard.type("40x83")
        self.assertEqual(self._digits(page), "4083")
        page.keyboard.press("Backspace")
        self.assertEqual(self._digits(page), "408")
        expect(page.locator(".gate-digits .is-next")).to_have_count(1)
        field.fill("")
        # An Arabic keyboard, and a code copied out of a mail with a space in it.
        page.keyboard.type("٤٠٨٣١٧")
        expect(field).to_have_value(CODE)
        field.fill("")
        page.evaluate("navigator.clipboard.writeText(' 408 317 ')")
        page.keyboard.press("Control+V")
        expect(field).to_have_value(CODE)
        self.assertEqual(self._digits(page), CODE)
        page.keyboard.press("Enter")
        page.wait_for_url("**/student/")
        self.assertEqual(self.trouble, [])

    def test_a_wrong_code_is_marked_until_another_is_typed(self) -> None:
        page = self._visitor(STUDENT, viewport=PHONE)
        self._code_refused(page)
        field = page.locator("#id_code")
        expect(field).to_have_attribute("aria-invalid", "true")
        expect(field).to_have_accessible_description(
            "The code is wrong, has expired, or was requested in another browser."
        )
        last = page.locator(".gate-digits span").last
        red = last.evaluate("(box) => getComputedStyle(box).borderTopColor")
        page.keyboard.type("4")
        expect(field).not_to_have_attribute("aria-invalid", "true")
        expect(last).not_to_have_css("border-top-color", red)

    @override_settings(STUDENT_OTP_RESEND_DELAY_SECONDS=3)
    def test_another_code_can_be_asked_for_when_its_time_has_come(self) -> None:
        page = self._visitor(STUDENT)
        self._ask(page)
        again = page.locator("#otpResendBtn")
        expect(again).to_be_disabled()
        expect(again).to_have_text("New code in 0:02")
        self.assertEqual(page.locator("#otpResendStatus").inner_text(), "")
        expect(again).to_be_enabled()
        expect(again).to_have_text("Send a new code")
        expect(page.locator("#otpResendStatus")).to_have_text("You can request a new code now.")
        again.click()
        expect(page.locator(".gate-said")).to_contain_text("We received your request")
        expect(page.locator("#otpResendBtn")).to_be_disabled()
        self.assertEqual(self.trouble, [])

    def test_the_password_can_be_seen_and_hidden_again(self) -> None:
        page = self._visitor(STAFF, "ar")
        page.fill("#id_password", "a-password")
        show = page.get_by_role("button", name="إظهار كلمة المرور")
        for kind, pressed in (("text", "true"), ("password", "false")):
            show.click()
            expect(page.locator("#id_password")).to_have_attribute("type", kind)
            expect(show).to_have_attribute("aria-pressed", pressed)
            expect(page.locator("#id_password")).to_be_focused()

    def test_a_long_password_ends_before_the_button_that_shows_it(self) -> None:
        for language in ("en", "ar"):
            for more in ({}, {"viewport": PHONE, "touch": True}):
                page = self._visitor(STAFF, language, **more)
                with self.subTest(language=language, **more):
                    # How far the words of the field stay from the button, on whichever side it is.
                    apart = page.evaluate(
                        """() => {
                          const field = document.querySelector('#id_password'), look = getComputedStyle(field);
                          const box = field.getBoundingClientRect(), eye = document.querySelector('#gateShow').getBoundingClientRect();
                          return document.documentElement.dir === 'rtl'
                            ? box.left + parseFloat(look.paddingLeft) - eye.right
                            : eye.left - (box.right - parseFloat(look.paddingRight));
                        }"""
                    )
                    self.assertGreaterEqual(apart, 0)
                    self.assertLess(apart, 16)
        self.assertEqual(self.trouble, [])

    def test_the_language_and_the_theme_are_chosen_here(self) -> None:
        for path, key in ((STAFF, "theme"), (STUDENT, "student-theme")):
            page = self._visitor(path)
            page.click("#gateTheme")
            expect(page.locator("html")).to_have_attribute("data-theme", "dark")
            self.assertEqual(page.evaluate("(key) => localStorage.getItem(key)", key), "dark")
            page.get_by_role("button", name="العربية").click()
            expect(page.locator("html")).to_have_attribute("lang", "ar")
            self.assertTrue(page.url.endswith(path), page.url)
        # From a code that was refused, a page no address leads to, the other language begins
        # at the number.
        self._code_refused(page)
        page.get_by_role("button", name="English").click()
        expect(page.locator("#id_student_id")).to_be_visible()
        expect(page.locator("html")).to_have_attribute("lang", "en")
        self.assertEqual(self.trouble, [])

    def test_the_two_ways_in_lead_to_each_other(self) -> None:
        page = self._visitor(STAFF)
        tabs = page.get_by_role("navigation", name="Sign in as")
        expect(tabs.get_by_role("link", name="Staff")).to_have_attribute("aria-current", "page")
        tabs.get_by_role("link", name="Student").click()
        expect(page.locator("#id_student_id")).to_be_focused()
        expect(tabs.get_by_role("link", name="Student")).to_have_attribute("aria-current", "page")

    def test_without_scripts_both_ways_in_work(self) -> None:
        page = self._visitor(STUDENT, script=False)
        expect(page.locator("#gateTheme")).to_be_hidden()
        self._ask(page)
        expect(page.locator(".gate-digits")).to_have_count(0)
        page.fill("#id_code", CODE)
        page.click(".gate-go")
        page.wait_for_url("**/student/")
        password = "a-good-password"  # noqa: S105
        self._db(lambda: get_user_model().objects.create_superuser("gate-boss", password=password))
        page = self._visitor(STAFF, script=False)
        expect(page.locator("#gateShow")).to_be_hidden()
        page.fill("#id_username", "gate-boss")
        page.fill("#id_password", password)
        page.click(".gate-go")
        page.wait_for_url(self.live_server_url + "/")
        self.assertEqual(self.trouble, [])
