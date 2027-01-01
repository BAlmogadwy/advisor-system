"""The page that opens a student's pages (/ops/open-as-student/) in a real browser: for staff, and in
the student's own frame for the next student. The warning is in sight, nothing is cut at any width in
English and Arabic, a finger can hit every control, every text can be read in light and dark, and a
wrong number is said at its field. Everybody here is made up."""

from __future__ import annotations

from django.contrib.auth.models import User
from django.test import override_settings
from django.urls import reverse

from tests.access_kit import student
from tests.test_student_planner_browser import SETTLED, WIDE_FONTS
from tests.test_timetable_request_browser import (
    LAYOUT,
    PHONE,
    SMALL_TARGETS,
    STILL,
    UNREADABLE,
    _Browsers,
    expect,
)

PAGE = reverse("student_test_sign_in")
WIDTHS = (1440, 820, 390, 360, 320)
FIRST, NEXT = 4901234, 4901235


@override_settings(ACCESS_ROLES_ENABLED=True, STUDENT_TEST_SIGN_IN_USERS=frozenset({"the.tester"}))
class OpenAsAStudentTests(_Browsers):
    def _invent(self) -> None:
        self.tester = User.objects.create_superuser("the.tester", password=None)
        for number in (FIRST, NEXT):
            student(number)

    def _open(self, page, number: object) -> None:
        page.locator("#studentTestId").fill(str(number))
        page.locator("main button[type=submit]").click()

    def _fits(self, page, where: str) -> list[str]:
        wrong = []
        for fonts in ("", WIDE_FONTS):
            page.evaluate(fonts)
            for width in WIDTHS:
                page.set_viewport_size({"width": width, "height": 800})
                page.wait_for_function(SETTLED, arg=width)
                seen = page.evaluate(LAYOUT)
                self.assertGreater(seen["lines"], 2, where)
                wrong += [f"{where}, {width} px: {one}" for one in seen["problems"]]
                if width < 400:
                    small = page.evaluate(SMALL_TARGETS)
                    wrong += [f"{where}, {width} px: too small: {one}" for one in small]
        return wrong

    def test_it_fits_any_window_for_staff_and_in_the_students_frame(self) -> None:
        wrong: list[str] = []
        for language, warning, unknown in (
            ("en", "This is a real student's account", "No student has this university ID."),
            ("ar", "هذا حساب طالب حقيقي", "لا يوجد طالب بهذا الرقم."),
        ):
            page = self._page(self.tester, language)
            self._go(page, PAGE)
            for frame in ("staff", "student"):
                if frame == "student":
                    self._open(page, FIRST)
                    page.wait_for_url("**" + reverse("student_home"))
                    self._go(page, PAGE)
                expect(page.get_by_role("note")).to_contain_text(warning)
                page.add_style_tag(content=STILL)
                wrong += self._fits(page, f"{language}, {frame}")
                self._open(page, 4999999)
                expect(page.locator("#studentTestError")).to_have_text(unknown)
                field = page.locator("#studentTestId")
                expect(field).to_be_focused()
                expect(field).to_have_attribute("aria-invalid", "true")
                expect(field).to_have_accessible_description(unknown)
                page.add_style_tag(content=STILL)
                wrong += self._fits(page, f"{language}, {frame}, refused")
            self._close()
        self.assertEqual(wrong, [], "\n".join(["", *wrong]))

    def test_every_text_can_be_read_in_light_and_dark(self) -> None:
        for theme in ("light", "dark"):
            page = self._page(self.tester, theme=theme, viewport=PHONE)
            self._go(page, PAGE)
            self._open(page, "49a")
            expect(page.locator("#studentTestError")).to_be_visible()
            page.add_style_tag(content=STILL)
            seen = page.evaluate(UNREADABLE)
            self.assertGreater(seen["checked"], 3)
            self.assertEqual(seen["weak"], [], theme)
            self._close()

    def test_from_one_student_to_the_next(self) -> None:
        page = self._page(self.tester)
        self._go(page, PAGE)
        for number in (FIRST, NEXT):
            self._open(page, number)
            page.wait_for_url("**" + reverse("student_home"))
            expect(page.locator("body")).to_contain_text(str(number))
            self._go(page, PAGE)
        self.assertEqual(self.trouble, [])
