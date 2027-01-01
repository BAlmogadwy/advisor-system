"""The profile page in a real browser, for staff and for a student.

Nothing is cut, runs off the page or is printed over other text at any width, in English and Arabic
and in fonts as wide as CI's; a finger can hit every control, and every text can be read in light and
dark. A new username stands in the page and in the menu at once. What is refused is said in its own
part and at its own field. And who still has a shared first password is asked for a new one before
anything else. Everybody here is made up (tests/test_people_browser.py).
"""

from __future__ import annotations

from django.contrib.auth.models import User
from django.urls import reverse

from core.models import UserScope
from core.services import student_otp
from tests.test_people_browser import LONG, TWO, WIDTHS, _People
from tests.test_student_planner_browser import SETTLED, WIDE_FONTS
from tests.test_timetable_request_browser import (
    LAYOUT,
    PHONE,
    SMALL_TARGETS,
    STILL,
    UNREADABLE,
    expect,
)

PROFILE = reverse("profile_page")
#: Somebody of every kind: what they see is not the same.
READERS = ("the-superuser", TWO, LONG, "adv.and.teacher", "4400001")
STUDENT = READERS[-1]


class TheProfilePageTests(_People):
    def _invent(self) -> None:
        super()._invent()
        # LONG still has a shared first password.
        self.users = {user.username: user for user in User.objects.all()}
        self.users[STUDENT] = student_otp.provision_student_user(STUDENT)

    def _profile(self, username: str, language: str = "en", **more):
        page = self._page(self.users[username], language, **more)
        self._go(page, PROFILE)
        return page

    def _with_all_it_can_say(self, page, username: str) -> None:
        """A word about a new password, and the longest refusal there is."""
        if username == STUDENT:
            return
        page.locator("#pfNewPwd").fill("Abcdefgh-12345")
        page.locator("#pfNewUsername").fill("two words")
        page.locator("#pfNewUsername").press("Enter")
        # LONG hears that their own password comes first.
        words = "." if username == LONG else "@ . + - _"
        expect(page.locator(".pf-message > span")).to_contain_text(words)

    def _fits(self, language: str) -> None:
        wrong: list[str] = []
        for username in READERS:
            for fonts in ("", WIDE_FONTS):
                page = self._profile(username, language)
                page.add_style_tag(content=STILL)
                page.evaluate(fonts)
                self._with_all_it_can_say(page, username)
                for width in WIDTHS:
                    page.set_viewport_size({"width": width, "height": 900})
                    page.wait_for_function(SETTLED, arg=width)
                    where = f"{username}, {width} px, {'wide' if fonts else 'own'} fonts"
                    seen = page.evaluate(LAYOUT)
                    self.assertGreater(seen["lines"], 4, where)
                    wrong += [f"{where}: {one}" for one in seen["problems"]]
                    if width < 400:
                        small = page.evaluate(SMALL_TARGETS)
                        wrong += [f"{where}: too small: {one}" for one in small]
                self._close()
        refused = [f"{code}: {reverse('profile_change_username')}" for code in (400, 403)]
        self.assertEqual([line for line in self.trouble if line not in refused], [])
        self.assertEqual(wrong, [], "\n".join(["", *wrong]))

    def test_in_english_nothing_is_cut_at_any_width(self) -> None:
        self._fits("en")

    def test_in_arabic_nothing_is_cut_at_any_width(self) -> None:
        self._fits("ar")

    def test_every_text_can_be_read_in_light_and_dark(self) -> None:
        for theme in ("light", "dark"):
            for username in READERS:
                page = self._profile(username, theme=theme)
                page.add_style_tag(content=STILL)
                self._with_all_it_can_say(page, username)
                seen = page.evaluate(UNREADABLE)
                self.assertGreater(seen["checked"], 4, username)
                self.assertEqual(seen["weak"], [], f"{theme}, {username}")
                self._close()

    def test_a_new_username_stands_everywhere_at_once_and_can_be_taken_back(self) -> None:
        page = self._profile(TWO)
        field = page.get_by_label("New username")
        places = page.locator("#pfDisplayName, .s-usr .u-nm")
        letters = page.locator("#pfAvatar, .s-usr .avatar")
        # Where a long one may go on to a second line: after its point.
        breaks = page.locator("#pfDisplayName > wbr, .s-usr .u-nm > wbr")
        for name, initials in (("new.name", "NE"), (TWO, "TW")):
            field.fill(name)
            field.press("Enter")
            expect(page.get_by_role("status").filter(has_text="Username updated.")).to_be_visible()
            expect(places).to_have_text([name, name])
            expect(letters).to_have_text([initials, initials])
            expect(breaks).to_have_count(2)
            self.assertTrue(self._db(lambda n=name: User.objects.filter(username=n).exists()))
        page.reload()
        expect(places).to_have_text([TWO, TWO])
        expect(breaks).to_have_count(2)
        field.press("Enter")
        expect(page.locator("#pfUsernameCard .pf-message")).to_have_text(
            "The username has not changed."
        )
        self.assertEqual(self.trouble, [])

    def test_a_refusal_is_said_in_its_part_and_marks_its_field(self) -> None:
        page = self._profile(TWO)
        said = page.locator("#pfPasswordCard .pf-message")
        marked = page.locator("[aria-invalid=true]")
        for fills, words, field in (
            ({}, "Enter your current password.", "Current password"),
            ({"Current password": "x"}, "Enter a new password.", "New password"),
            ({"New password": "short"}, "Password must be at least 8 characters.", "New password"),
            (
                {"New password": "Long-enough-1"},
                "The two passwords do not match.",
                "Confirm password",
            ),
        ):
            for name, value in fills.items():
                page.get_by_label(name, exact=True).fill(value)
            page.get_by_role("button", name="Update password").click()
            expect(said).to_have_text(words)
            expect(page.get_by_label(field, exact=True)).to_be_focused()
            expect(marked).to_have_count(1)
            expect(page.get_by_label(field, exact=True)).to_have_attribute("aria-invalid", "true")
        said.get_by_role("button", name="Close").click()
        expect(said).to_have_count(0)
        expect(marked).to_have_count(0)
        self.assertEqual(self.trouble, [])  # nothing was sent

    def test_a_password_can_be_looked_at_and_says_how_strong_it_is(self) -> None:
        for language, words in (
            ("en", ("Weak", "Fair", "Good", "Strong")),
            ("ar", ("ضعيفة", "مقبولة", "جيدة", "قوية")),
        ):
            page = self._profile(TWO, language)
            field, word = page.locator("#pfNewPwd"), page.locator("#pfPwLabel")
            expect(word).to_be_hidden()
            bar = "(box) => parseFloat(getComputedStyle(box, '::before').inlineSize)"
            page.add_style_tag(content=STILL)
            filled = []
            for typed, said in zip(
                ("abc", "abcdefgh1", "Abcdefgh1", "Abcdefgh-12345"), words, strict=True
            ):
                field.fill(typed)
                expect(word).to_have_text(said)
                filled.append(page.locator(".pf-strength-bar").evaluate(bar))
            self.assertEqual(filled, [22, 44, 66, 88])
            show = page.locator("#pfPasswordCard [data-pf-show]").nth(1)
            show.click()
            expect(field).to_have_attribute("type", "text")
            expect(show).to_have_attribute("aria-pressed", "true")
            expect(field).to_be_focused()
            # A long one runs beside the button, not under it.
            under = field.evaluate(
                "(field) => { const s = getComputedStyle(field), b = field.getBoundingClientRect(),"
                " eye = field.nextElementSibling.getBoundingClientRect();"
                " return Math.min(eye.right, b.right - parseFloat(s.paddingRight))"
                " - Math.max(eye.left, b.left + parseFloat(s.paddingLeft)); }"
            )
            self.assertLessEqual(under, 0)
            show.click()
            expect(field).to_have_attribute("type", "password")
            self._close()

    def test_a_shared_first_password_is_changed_before_anything_else(self) -> None:
        self._db(lambda: self.users[LONG].set_password("The-Shared-One-5"))
        self._db(lambda: self.users[LONG].save())
        for viewport in ({"width": 1280, "height": 720}, PHONE):
            page = self._profile(LONG, viewport=viewport)
            must = page.locator("#pfPasswordRequired")
            expect(must).to_contain_text("Your account still uses a shared first password.")
            # The note, the fields and their button are the first things, all in sight.
            button = page.get_by_role("button", name="Update password")
            expect(button).to_be_in_viewport()
            first = page.locator("main :is(input, .whom)").first
            expect(first).to_have_attribute("id", "pfCurrentPwd")
            self._close()
        # Nothing else is done before it, which is said in the reader's language.
        for language, words in (
            ("en", "Set your own password first."),
            ("ar", "عيّن كلمة مرور خاصة بك أولًا."),
        ):
            page = self._profile(LONG, language)
            page.locator("#pfNewUsername").fill("another.name")
            page.locator("#pfNewUsername").press("Enter")
            expect(page.locator("#pfUsernameCard .pf-message")).to_have_text(words)
            self._close()
        refused = f"403: {reverse('profile_change_username')}"
        self.assertEqual(self.trouble, [refused, refused])
        self.trouble.clear()
        page = self._profile(LONG)
        page.get_by_label("Current password", exact=True).fill("The-Shared-One-5")
        page.get_by_label("New password", exact=True).fill("My-Own-Word-83")
        page.get_by_label("Confirm password", exact=True).fill("My-Own-Word-83")
        page.get_by_role("button", name="Update password").click()
        expect(page.get_by_role("status").filter(has_text="Password updated.")).to_be_visible()
        expect(page.locator("#pfPasswordRequired")).to_have_count(0)
        expect(page.locator("#pfPwLabel")).to_be_hidden()
        for name in ("Current password", "New password", "Confirm password"):
            expect(page.get_by_label(name, exact=True)).to_have_value("")
        scope = self._db(lambda: UserScope.objects.get(user=self.users[LONG]))
        self.assertFalse(scope.password_change_required)
        self.assertTrue(
            self._db(lambda: User.objects.get(username=LONG)).check_password("My-Own-Word-83")
        )
        self.assertEqual(self.trouble, [])

    def test_a_student_reads_how_they_sign_in_and_changes_nothing(self) -> None:
        page = self._profile(STUDENT, viewport=PHONE)
        about = page.get_by_role("region", name="Student-portal sign-in")
        expect(about).to_contain_text("a temporary verification code")
        expect(about).to_contain_text("never asks you to enter or save it here")
        expect(page.locator("main .whom")).to_contain_text(STUDENT)
        expect(page.locator("main :is(input, form)")).to_have_count(0)
        self.assertEqual(self.trouble, [])
