"""The people pages in a real browser: the list with one account beside it, an account on its own
page, and one person's names.

Nothing is cut, runs off the page or is printed over other text at any width, in English and Arabic
and in fonts as wide as CI's; on a phone a finger can hit every control, and a whole row leads to its
account; every text can be read in light and dark; roles are changed beside the list, reviewed and
saved there; without scripts the list is still narrowed and read; and on paper nothing is missing.
Everybody here is made up.
"""

from __future__ import annotations

import re
from datetime import timedelta

from django.contrib.auth.models import User
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from core.models import Person, RoleAssignment, UserScope
from core.services import people_names
from core.services.access import writer
from core.services.access.resolver import today
from tests.access_kit import college, department, keep_superuser, person, programme, role, student
from tests.test_on_paper_browser import LOST
from tests.test_people_repair import advisor, entry, students, teacher
from tests.test_student_planner_browser import SETTLED, WIDE_FONTS
from tests.test_timetable_request_browser import (
    DESK,
    LAYOUT,
    PHONE,
    SMALL_TARGETS,
    STILL,
    UNREADABLE,
    _Browsers,
    expect,
)

LIST = "/user-management/"
WIDTHS = (1440, 1100, 820, 390, 360, 320)
OWN = "a-Password-only-for-tests-7"
TWO, LONG, ADVISES = "two.roles", "a.very_long_username.with.many_parts", "adv.and.teacher"
#: The lines that the words of a box stand on.
LINES = """(box) => {
  const lines = [], letter = document.createRange(), words = document.createTreeWalker(box, NodeFilter.SHOW_TEXT);
  let last = -Infinity;
  while (words.nextNode()) for (let i = 0; i < words.currentNode.length; i += 1) {
    letter.setStart(words.currentNode, i);
    letter.setEnd(words.currentNode, i + 1);
    const { top } = letter.getBoundingClientRect();
    if (top > last + 2) { lines.push(''); last = top; }
    lines[lines.length - 1] += letter.toString();
  }
  return lines;
}"""


def named(name: str, username: str, *roles, **values) -> User:
    """An account of somebody with this name."""
    user = person(username, *roles)
    people_names.new_person(name, source=people_names.ACCOUNT)
    Person.objects.filter(name=name).update(user=user)
    User.objects.filter(pk=user.pk).update(**values)
    return User.objects.get(pk=user.pk)


@override_settings(
    ACCESS_ROLES_ENABLED=True,
    EXTENSIONS_ENABLED=True,
    PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"],
)
class _People(_Browsers):
    def _invent(self) -> None:
        self.boss = keep_superuser()
        self.boss.set_password(OWN)
        self.boss.save()
        aids, coe = department("AIDS", "M"), department("COE", "F")
        named(
            "Dr. Tamim Al-Sample",
            TWO,
            role("timetable_committee", department("AIDS")),
            role("exam_committee", aids, coe),
            email="t.sample@example.test",
            last_login=timezone.now(),
        )
        named(
            "Dr. Abdulrahman Abdulmohsen bin Abdulaziz Al-Invented-Longname",
            LONG,
            role("general_advisor", *(programme(one) for one in ("AI", "AI2", "DS", "DS2"))),
            role(
                "timetable_committee",
                *(department(one) for one in ("AIDS", "CYP", "IS")),
                ends_on=today() + timedelta(150),
            ),
            last_login=timezone.now() - timedelta(400),
        )
        UserScope.objects.filter(user__username=LONG).update(password_change_required=True)
        # An advisor with students who teaches as well, and has no English name.
        both = advisor("9001", "عبدالرحمن فهد سليمان المثالي")
        teacher("عبدالرحمن فهد سليمان المثالي", "M1", "M2", of=both)
        students("9001", 12)
        person(ADVISES, role("advisor"), advisor_id="9001")
        Person.objects.filter(user__username=ADVISES).update(user=None)
        Person.objects.filter(pk=both.pk).update(user=User.objects.get(username=ADVISES))
        self.both = both
        # And nearly the same name once more.
        entry("عبدالرحمن فهد سليمان المثالى")
        over = named("Dr. Ziyad Al-Placeholder", "was.head", role("head", department("IS")))
        RoleAssignment.objects.filter(user=over).update(ends_on=today() - timedelta(3))
        off = named("Dr. Majid Al-Nobody", "left.us", role("vice_dean", college("M")))
        User.objects.filter(pk=off.pk).update(is_active=False)
        for number in range(26):
            person(f"z.without.a.role.{number:02d}")
        student(4400001)
        pupil = User.objects.create_user("4400001")
        UserScope.objects.create(user=pupil, student_id=4400001)
        teacher("Dr. Hanan Al-Example", "F1")
        self.at = {user.username: f"{LIST}{user.pk}/" for user in User.objects.all()}

    def _pages(self) -> tuple[tuple[str, str], ...]:
        return (
            ("the accounts", LIST),
            ("the accounts, narrowed", f"{LIST}?role=exam_committee&department=COE&side=F&q=ta"),
            ("nobody fits", f"{LIST}?q=zzz&role=vice_dean&department=AIDS"),
            ("without an account", f"{LIST}?state=person"),
            ("the students", f"{LIST}?state=students"),
            ("with two roles", self.at[TWO]),
            ("with many places", self.at[LONG]),
            ("an advisor who teaches", self.at[ADVISES]),
            ("a role that has ended", self.at["was.head"]),
            ("off", self.at["left.us"]),
            ("without a role", self.at["z.without.a.role.00"]),
            ("a student", self.at["4400001"]),
            ("one's own", self.at["the-superuser"]),
            ("names", reverse("person_names", args=[self.both.pk])),
        )

    def _open(self, path: str = LIST, language: str = "en", **more):
        page = self._page(self.boss, language, **more)
        self._go(page, path)
        return page

    def _drawn(self, page) -> None:
        """The panel has its account, and the roles are there."""
        if page.locator("#ppList[data-beside]").count() and page.viewport_size["width"] > 1024:
            expect(page.locator("#ppBeside")).to_be_visible()
        if page.locator("#ppRoles").count():
            expect(page.locator("#ppRoles > li").first).to_be_attached()


class ThePeoplePagesTests(_People):
    def _fits(self, language: str) -> None:
        wrong: list[str] = []
        for name, path in self._pages():
            for fonts in ("", WIDE_FONTS):
                page = self._open(path, language)
                page.add_style_tag(content=STILL)
                page.evaluate(fonts)
                for width in WIDTHS:
                    page.set_viewport_size({"width": width, "height": 900})
                    page.wait_for_function(SETTLED, arg=width)
                    self._drawn(page)
                    where = f"{name}, {width} px, {'wide' if fonts else 'own'} fonts"
                    seen = page.evaluate(LAYOUT)
                    self.assertGreater(seen["lines"], 4, where)
                    wrong += [f"{where}: {one}" for one in seen["problems"]]
                    if width < 400:
                        small = page.evaluate(SMALL_TARGETS)
                        wrong += [f"{where}: too small: {one}" for one in small]
                self._close()
        self.assertEqual(self.trouble, [])
        self.assertEqual(wrong, [], "\n".join(["", *wrong]))

    def test_in_english_nothing_is_cut_at_any_width(self) -> None:
        self._fits("en")

    def test_in_arabic_nothing_is_cut_at_any_width(self) -> None:
        self._fits("ar")

    def _windows(self, page):
        """Each window of these pages, opened as its reader opens it."""
        self._go(page, LIST)
        page.locator("#ppNew").click()
        yield "#ppNewDialog"
        self._go(page, self.at[LONG])
        page.locator('#ppRoles [data-role="timetable_committee"] [data-part="on"]').click()
        page.locator('#ppRoles [data-role="superuser"] [data-part="on"]').click()
        page.locator("#ppReview").click()
        yield "#ppReviewDialog"
        for doing in ("password", "off", "delete"):
            page.locator("#ppReviewDialog [data-dialog-close]").click()
            page.locator(f'[data-pp-do="{doing}"]').click()
            yield "#ppAccountDialog"
            page.locator("#ppAccountDialog [data-dialog-close]").click()
            page.locator("#ppReview").click()
        page.on("dialog", lambda dialog: dialog.accept())  # nothing of it was saved
        self._go(page, reverse("person_names", args=[self.both.pk]))
        page.locator("#pnFound button").first.click()
        yield "#pnDialog"

    def test_nothing_is_cut_in_any_window(self) -> None:
        wrong: list[str] = []
        for language in ("en", "ar"):
            page = self._open(language=language)
            for window in self._windows(page):
                expect(page.locator(window)).to_be_visible()
                page.add_style_tag(content=STILL)
                wrong += self._misfits(page, f"{language}, {window}", window)
                page.set_viewport_size(DESK)
            self._close()
        self.assertEqual(self.trouble, [])
        self.assertEqual(wrong, [], "\n".join(["", *wrong]))

    def test_on_paper_everything_is_there_and_nothing_twice(self) -> None:
        names = reverse("person_names", args=[self.both.pk])
        for language in ("en", "ar"):
            for path in (
                LIST,
                f"{LIST}?state=person",
                self.at[LONG],
                names,
                reverse("profile_page"),
            ):
                page = self._open(path, language)
                page.emulate_media(media="print")
                for width, height in ((718, 400), (1047, 700)):
                    page.set_viewport_size({"width": width, "height": height})
                    lost = page.evaluate(LOST)
                    self.assertEqual(lost, [], f"{language}, {path}, {width} px")
                self._close()
        self.assertEqual(self.trouble, [])

    def test_on_a_phone_a_pressed_sign_leaves_its_word_whole(self) -> None:
        for language in ("en", "ar"):
            page = self._open(self.at[TWO], language, viewport=PHONE, touch=True)
            page.add_style_tag(content=STILL)
            self._drawn(page)
            word, sign = page.locator("#ppRolesTitle"), page.locator("#ppRolesTitle + .ux-info")
            before = word.screenshot()
            sign.tap()
            expect(page.locator(".ux-info-words")).to_be_visible()
            sign.tap()
            expect(page.locator(".ux-info-words")).to_be_hidden()
            self.assertEqual(word.screenshot(), before, language)
            self._close()

    def test_every_text_can_be_read_in_light_and_dark(self) -> None:
        for theme in ("light", "dark"):
            page = self._open(theme=theme)
            for name, path in self._pages():
                self._go(page, path)
                page.add_style_tag(content=STILL)
                self._drawn(page)
                seen = page.evaluate(UNREADABLE)
                self.assertGreater(seen["checked"], 4, name)
                self.assertEqual(seen["weak"], [], f"{theme}, {name}")
            for window in self._windows(page):
                expect(page.locator(window)).to_be_visible()
                page.add_style_tag(content=STILL)
                self.assertEqual(page.evaluate(UNREADABLE)["weak"], [], f"{theme}, {window}")
            self._close()


class TheWorkOnAnAccountTests(_People):
    def _side(self, page):
        return page.get_by_role("complementary", name="The account")

    def _row(self, page, username: str):
        user_id = self.at[username].strip("/").split("/")[-1]
        return page.locator(f'#ppList [data-ref="{user_id}"]')

    def _beside(self, page, username: str):
        """The account, opened in the panel by a press on its row."""
        self._row(page, username).locator(".pp-state").click()
        side = self._side(page)
        expect(side.locator(".whom")).to_contain_text(username)
        return side

    def _held(self, username: str) -> list[str]:
        return self._db(
            lambda: sorted(
                one.words() for one in writer.specs_of(User.objects.get(username=username).pk)
            )
        )

    def test_roles_are_changed_beside_the_list_and_the_list_stays_as_it_was(self) -> None:
        page = self._open(f"{LIST}?role=timetable_committee")
        side = self._beside(page, TWO)
        exams = side.locator('[data-role="exam_committee"]')
        head = side.locator('[data-role="head"]')
        review = side.get_by_role("button", name="Review and save")
        expect(review).to_be_disabled()
        # One place less, another role, and what both allow is said before anything is saved.
        exams.get_by_role("button", name="Exam committee: Remove this place").last.click()
        side.get_by_text("What they can do").click()
        side.get_by_label("Head of department", exact=True).check()
        head.get_by_label("Head of department: where").select_option("department:CYP")
        head.get_by_label("Head of department: men or women").select_option("F")
        expect(side.locator("#ppCanLead")).to_have_text("Once the changes are saved")
        expect(side.locator("#ppCan")).to_contain_text("CYP and CYP2 (women)")
        expect(side.locator("#ppBarText")).to_have_text("Not saved yet")
        review.click()
        window = page.get_by_role("dialog", name="Save these changes?")
        expect(window).to_contain_text("Dr. Tamim Al-Sample")
        expect(window.locator("#ppChanges > li")).to_have_count(2)
        expect(window).to_contain_text("Cybersecurity (women)")
        before = ["exam_committee [AIDS:M, COE:F]", "timetable_committee [AIDS]"]
        self.assertEqual(self._held(TWO), before)
        window.get_by_role("button", name="Save").click()
        # The same list with the same account open, and a word that it is done.
        expect(page.get_by_role("status").filter(has_text="are saved")).to_be_visible()
        expect(page.locator("#ppList tbody tr.selected")).to_contain_text("Cybersecurity (women)")
        expect(self._side(page).locator(".whom")).to_contain_text(TWO)
        self.assertRegex(page.url, r"\?role=timetable_committee&open=\d+$")
        after = ["exam_committee [AIDS:M]", "head [CYP:F]", "timetable_committee [AIDS]"]
        self.assertEqual(self._held(TWO), after)
        self.assertEqual(self.trouble, [])

    def test_a_change_waits_while_another_account_is_looked_at(self) -> None:
        page = self._open()
        side = self._beside(page, TWO)
        side.get_by_text("What they can do").click()
        side.get_by_label("Head of department", exact=True).check()
        other = self._beside(page, LONG)
        expect(other.get_by_role("button", name="Review and save")).to_be_disabled()
        # What is unfolded for one is unfolded for the next.
        expect(other.locator("#ppCan")).to_be_visible()
        side = self._beside(page, TWO)
        expect(side.get_by_label("Head of department", exact=True)).to_be_checked()
        expect(side.get_by_role("button", name="Review and save")).to_be_enabled()
        # Who leaves is asked first, and after Cancel nobody is.
        asked: list[str] = []
        page.on("dialog", lambda dialog: (asked.append(dialog.type), dialog.dismiss()))
        page.evaluate("location.reload()")
        expect(side.get_by_role("button", name="Review and save")).to_be_enabled()
        self.assertEqual(asked, ["beforeunload"])
        side.get_by_role("button", name="Cancel").click()
        page.reload()
        self._drawn(page)
        self.assertEqual(asked, ["beforeunload"])

    def test_a_change_waits_while_another_account_is_saved(self) -> None:
        page = self._open()
        asked: list[str] = []
        page.on("dialog", lambda dialog: (asked.append(dialog.type), dialog.accept()))
        side = self._beside(page, TWO)
        side.get_by_label("Head of department", exact=True).check()
        side.get_by_label("Head of department: where").select_option("department:CYP")
        # The page has its answer on what that would allow: the save below would cut it off.
        expect(side.locator("#ppCanLead")).to_have_text("Once the changes are saved")
        other = self._beside(page, LONG)
        other.get_by_label("Timetable committee", exact=True).uncheck()
        other.get_by_role("button", name="Review and save").click()
        window = page.get_by_role("dialog", name="Save these changes?")
        with page.expect_navigation():
            window.get_by_role("button", name="Save").click()
        # Saved, and nothing of it waits any more.
        expect(page.get_by_role("status").filter(has_text="are saved")).to_be_visible()
        expect(self._side(page).locator(".whom")).to_contain_text(LONG)
        expect(self._side(page).get_by_role("button", name="Review and save")).to_be_disabled()
        before = ["exam_committee [AIDS:M, COE:F]", "timetable_committee [AIDS]"]
        self.assertEqual(self._held(TWO), before)
        side = self._beside(page, TWO)
        expect(side.get_by_label("Head of department", exact=True)).to_be_checked()
        where = side.get_by_label("Head of department: where")
        expect(where).to_have_value("department:CYP")
        expect(side.locator("#ppBarText")).to_have_text("Not saved yet")
        expect(side.get_by_role("button", name="Review and save")).to_be_enabled()
        expect(side.locator("#ppCanLead")).to_have_text("Once the changes are saved")
        self.assertEqual(asked, [])
        # Changes of an account that somebody else changed meanwhile are not put over theirs.
        self._db(lambda: UserScope.objects.filter(user__username=TWO).update(access_version=99))
        page.evaluate("location.reload()")
        page.wait_for_function("performance.getEntriesByType('navigation')[0].type === 'reload'")
        self._drawn(page)
        side = self._beside(page, TWO)
        expect(side.get_by_label("Head of department", exact=True)).not_to_be_checked()
        self.assertEqual(asked, ["beforeunload"])
        self.assertEqual(self.trouble, [])

    def test_a_long_username_goes_on_after_one_of_its_own_signs(self) -> None:
        page = self._open(viewport={"width": 1280, "height": 720})
        self._beside(page, LONG)
        seen = [self._row(page, LONG).locator("small bdi").evaluate(LINES)]
        page.set_viewport_size({"width": 320, "height": 720})
        self._go(page, self.at[LONG])
        seen.append(page.locator(".pp-username bdi").evaluate(LINES))
        for lines in seen:
            self.assertEqual("".join(lines), LONG)
            self.assertGreater(len(lines), 1)
            self.assertLessEqual({line[-1] for line in lines[:-1]}, set("_.-@"), lines)

    def test_an_account_is_turned_off_and_on_beside_the_list(self) -> None:
        page = self._open(f"{LIST}?q=two")
        for press, title, word in (
            ("Turn off", "Turn the account off?", "Off"),
            ("Turn on", "Turn the account on?", "Active"),
        ):
            side = self._beside(page, TWO)
            side.get_by_role("button", name=press).click()
            window = page.get_by_role("dialog", name=title)
            expect(window).to_contain_text("Dr. Tamim Al-Sample")
            with page.expect_navigation():
                window.get_by_role("button", name=press).click()
            expect(self._row(page, TWO).locator(".pp-state")).to_have_text(word)
            expect(self._side(page).locator(".facts")).to_contain_text(word)
            active = self._db(lambda: User.objects.get(username=TWO).is_active)
            self.assertEqual(active, word == "Active")
        self.assertEqual(self.trouble, [])

    def test_a_first_password_is_made_copied_and_set(self) -> None:
        page = self._open()
        side = self._beside(page, TWO)
        side.get_by_role("button", name="New first password").click()
        window = page.get_by_role("dialog", name="New first password")
        window.get_by_role("button", name="Make one").click()
        made = window.get_by_label("First password").input_value()
        self.assertGreater(len(made), 11)
        window.get_by_role("button", name="Copy").click()
        page.wait_for_function("navigator.clipboard.readText().then((text) => text.length > 0)")
        self.assertEqual(page.evaluate("navigator.clipboard.readText()"), made)
        window.get_by_role("button", name="Set it").click()
        expect(window).to_be_hidden()
        user = self._db(lambda: User.objects.get(username=TWO))
        self.assertTrue(user.check_password(made))
        scope = self._db(lambda: UserScope.objects.get(user=user))
        self.assertTrue(scope.password_change_required)
        self.assertEqual(self.trouble, [])

    def test_a_new_account_opens_on_its_own_page_and_can_be_deleted_there(self) -> None:
        page = self._open()
        page.get_by_role("button", name="New account").click()
        window = page.get_by_role("dialog", name="New account")
        expect(window.get_by_label("The person's name")).to_be_focused()
        window.get_by_label("The person's name").fill("Dr. Salma Al-Newcomer")
        window.get_by_label("Username").fill("salma.new")
        window.get_by_role("button", name="Make one").click()
        window.get_by_role("button", name="Create and choose roles").click()
        expect(page.get_by_role("heading", level=1)).to_have_text("Dr. Salma Al-Newcomer")
        expect(page.locator(".pp-history")).to_contain_text(
            "This account was not given a role yet."
        )
        page.get_by_role("button", name="Delete").click()
        window = page.get_by_role("dialog", name="Delete the account for good?")
        window.get_by_role("button", name="Delete").click()
        expect(window.get_by_role("alert")).not_to_be_empty()
        window.get_by_label("Type the username to confirm: salma.new").fill("salma.new")
        window.get_by_role("button", name="Delete").click()
        page.wait_for_url(f"**{LIST}*")
        self.assertFalse(self._db(lambda: User.objects.filter(username="salma.new").exists()))

    def test_the_choices_above_the_list_narrow_it_at_once(self) -> None:
        page = self._open()
        rows = page.locator("#ppList tbody tr")
        expect(rows).to_have_count(30)
        page.get_by_role("link", name="Next").click()
        expect(page.get_by_role("link", name="Previous")).to_be_visible()
        page.wait_for_load_state("load")  # a choice is the script's, on each page anew
        page.locator("#ppRole").select_option("exam_committee")
        expect(rows).to_have_count(1)
        page.wait_for_load_state("load")
        page.locator("#ppDepartment").select_option("COE")
        page.wait_for_url("**department=COE*")
        page.get_by_role("link", name="Men", exact=True).click()
        expect(page.locator("#ppEmpty")).to_contain_text("No account fits")
        page.get_by_role("link", name="Women", exact=True).click()
        expect(rows).to_have_count(1)
        page.wait_for_load_state("load")  # the key is the script's
        page.keyboard.press("/")
        expect(page.locator("#ppText")).to_be_focused()
        page.keyboard.type("zzz")
        page.keyboard.press("Enter")
        expect(page.locator("#ppEmpty")).to_be_visible()
        expect(page.locator("#ppRole")).to_have_value("exam_committee")
        page.get_by_role("link", name="Show all").click()
        expect(rows).to_have_count(30)
        page.get_by_role("link", name=re.compile("^Without an account")).click()
        expect(rows).to_have_count(2)
        expect(page.locator("#ppSide, #ppRole")).to_have_count(0)
        self.assertEqual(self.trouble, [])

    def test_on_a_phone_the_choices_are_behind_a_button_until_one_holds(self) -> None:
        page = self._open(viewport=PHONE)
        choice = page.locator("#ppRole")
        expect(choice).to_be_hidden()
        page.get_by_role("button", name="Filters").click()
        choice.select_option("exam_committee")
        expect(page.locator("#ppList tbody tr")).to_have_count(1)
        expect(choice).to_be_visible()
        # All of a row is the way to the account, which opens on its own page.
        row = self._row(page, TWO)
        box = row.bounding_box()
        row.click(position={"x": box["width"] * 0.6, "y": box["height"] - 6})
        page.wait_for_url(f"**{self.at[TWO]}")
        side = page.locator('[data-role="head"]')
        side.get_by_label("Head of department", exact=True).check()
        expect(page.get_by_role("button", name="Review and save")).to_be_in_viewport()
        side.get_by_label("Head of department: where").select_option("department:IS")
        page.get_by_role("button", name="Review and save").click()
        page.get_by_role("dialog", name="Save these changes?").get_by_role(
            "button", name="Save"
        ).click()
        expect(page.locator("#ppSaved")).to_be_visible()
        self.assertIn("head [IS]", self._held(TWO))
        self.assertTrue(page.url.endswith(self.at[TWO]), page.url)

    def test_without_scripts_the_list_is_narrowed_and_read(self) -> None:
        for viewport in (DESK, PHONE):
            page = self._open(script=False, viewport=viewport)
            expect(page.locator("#ppSide")).to_be_hidden()
            page.locator("#ppRole").select_option("exam_committee")
            page.get_by_role("button", name="Apply").click()
            expect(page.locator("#ppList tbody tr")).to_have_count(1)
            page.get_by_role("link", name="Dr. Tamim Al-Sample").click()
            expect(page.locator("noscript > p")).to_be_visible()
            expect(page.locator("#ppCan")).to_contain_text("Changes: AI, AI2, DS and DS2")
            expect(page.locator(".pp-history")).to_contain_text("Still held")
            self._close()

    def test_ones_own_account_offers_nothing_that_would_lock_its_owner_out(self) -> None:
        page = self._open()
        side = self._beside(page, "the-superuser")
        expect(side.locator(".whom")).to_contain_text("Your account")
        expect(side.locator("[data-pp-do]")).to_have_count(0)
        expect(side.locator('[data-role="superuser"] [data-part="on"]')).to_be_checked()
