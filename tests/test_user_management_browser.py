"""The accounts page of the older roles in a real browser: what stands at /user-management/ while the
access roles are switched off.

Nothing is cut, runs off the page or is printed over other text at any width, in English and Arabic
and in fonts as wide as CI's; on a phone a finger can hit every control and the list keeps what an
administrator acts on; every text can be read in light and dark. An account is made, given another
role, switched off, switched on with others and deleted, each after the same question as before.
Everybody here is made up.
"""

from __future__ import annotations

from django.contrib.auth.models import Group, User
from django.test import override_settings
from django.urls import reverse

from core.services.rbac import (
    ROLE_ADVISOR,
    ROLE_EXAM_COMMITTEE,
    ROLE_GENERAL_ADVISOR,
    ensure_role_groups,
    get_user_scope,
    set_user_scope,
)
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

LIST = reverse("user_management_page")
WIDTHS = (1440, 1100, 820, 390, 360, 320)
LONG = "a.very_long_username.with.many_parts"
ALL = (
    (LONG, ROLE_GENERAL_ADVISOR, {"departments": "AI, AI2, COE, COE2, CS, CS2, CYP, CYP2, DS, IS"}),
    ("exams.one", ROLE_EXAM_COMMITTEE, {}),
    ("left.us", ROLE_ADVISOR, {"advisor_id": "9002"}),
    ("numbered.one", ROLE_ADVISOR, {"advisor_id": "9001"}),
)
SHOWN = """() => {
  const shown = (row) => [...row.cells].filter((cell) => getComputedStyle(cell).display !== 'none').map((cell) => cell.cellIndex);
  return [document.querySelector('#umTable thead tr'), document.querySelector('#umTable tbody tr')].map(shown);
}"""


@override_settings(
    ACCESS_ROLES_ENABLED=False,
    PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"],
)
class TheOlderAccountsPageTests(_Browsers):
    def _invent(self) -> None:
        ensure_role_groups()
        self.boss = User.objects.create_superuser("the.boss", password=None)
        for username, role, scope in ALL:
            user = User.objects.create_user(username, is_active=username != "left.us")
            user.groups.add(Group.objects.get(name=role))
            set_user_scope(user.pk, **scope)

    def _list(self, language: str = "en", **more):
        page = self._page(self.boss, language, **more)
        self._go(page, LIST)
        expect(page.locator("#umTable tbody tr")).to_have_count(len(ALL) + 1)
        return page

    def _row(self, page, username: str):
        return page.locator(f'#umTable tbody tr[data-username="{username}"]')

    def _states(self, page):
        """The page as it is opened, with all it can hold, and with nobody in its list."""
        yield "as it is opened"
        page.locator("#umNew").click()
        self._row(page, LONG).locator('[data-user-action="edit"]').click()
        self._row(page, "left.us").locator(".um-check").check()
        yield "with all it can hold"
        page.locator("#eClose").click()
        page.locator("#umSearch").fill("nobody has this name")
        expect(page.locator("#umEmpty")).to_be_visible()
        yield "with nobody"

    def _fits(self, language: str) -> None:
        wrong: list[str] = []
        for fonts in ("", WIDE_FONTS):
            page = self._list(language)
            page.add_style_tag(content=STILL)
            page.evaluate(fonts)
            for state in self._states(page):
                for width in WIDTHS:
                    page.set_viewport_size({"width": width, "height": 900})
                    page.wait_for_function(SETTLED, arg=width)
                    where = f"{state}, {width} px, {'wide' if fonts else 'own'} fonts"
                    seen = page.evaluate(LAYOUT)
                    self.assertGreater(seen["lines"], 15, where)
                    wrong += [f"{where}: {one}" for one in seen["problems"]]
                    if width < 400:
                        small = page.evaluate(SMALL_TARGETS)
                        wrong += [f"{where}: too small: {one}" for one in small]
                page.set_viewport_size({"width": 1440, "height": 900})
            self._close()
        self.assertEqual(self.trouble, [])
        self.assertEqual(wrong, [], "\n".join(["", *wrong]))

    def test_in_english_nothing_is_cut_at_any_width(self) -> None:
        self._fits("en")

    def test_in_arabic_nothing_is_cut_at_any_width(self) -> None:
        self._fits("ar")

    def test_every_text_can_be_read_in_light_and_dark(self) -> None:
        for theme in ("light", "dark"):
            page = self._list(theme=theme)
            page.add_style_tag(content=STILL)
            for state in self._states(page):
                seen = page.evaluate(UNREADABLE)
                self.assertGreater(seen["checked"], 15, state)
                self.assertEqual(seen["weak"], [], f"{theme}, {state}")
            self._close()

    def test_a_phone_keeps_the_columns_an_administrator_acts_on(self) -> None:
        """The tick, who it is, the role, whether it is on, and what can be done with it. And what can
        be done with the ticked ones is in sight, however long the list."""
        self.assertEqual(self._list().evaluate(SHOWN), [[*range(9)], [*range(9)]])
        kept = [0, 1, 2, 5, 8]
        page = self._list(viewport=PHONE, touch=True)
        self.assertEqual(page.evaluate(SHOWN), [kept, kept])
        page.locator("#umTable tbody .um-check").first.check()
        expect(page.locator("#umTable tbody tr").last).not_to_be_in_viewport()
        for button in ("#bulkDisable", "#bulkEnable", "#bulkCancel"):
            expect(page.locator(button)).to_be_in_viewport(ratio=1)

    def test_an_account_is_made_changed_and_deleted(self) -> None:
        page = self._list()
        said = page.get_by_role("status")
        page.get_by_role("button", name="New user").click()
        page.get_by_label("Username", exact=True).fill("new.one")
        page.get_by_role("button", name="Generate").click()
        password = page.get_by_label("Password", exact=True).input_value()
        self.assertEqual(len(password), 16)
        page.locator("#cAdvisorId").fill("9003")
        page.get_by_role("button", name="Create", exact=True).click()
        expect(said.filter(has_text="User created")).to_be_visible()
        expect(self._row(page, "new.one")).to_contain_text("9003")
        made = self._db(lambda: User.objects.get(username="new.one"))
        self.assertTrue(made.check_password(password))

        # Another role, beside the list.
        self._row(page, "new.one").locator(".um-role").click()
        expect(page.get_by_role("heading", name="new.one")).to_be_visible()
        page.locator("#eRole").select_option(ROLE_GENERAL_ADVISOR)
        page.locator("#eDepartments").fill("IS, IS2")
        page.get_by_role("button", name="Save", exact=True).click()
        expect(self._row(page, "new.one").locator(".um-role")).to_have_text("General Advisor")
        scope = self._db(lambda: get_user_scope(made))
        self.assertEqual(
            (scope["role"], set(scope["departments"])), (ROLE_GENERAL_ADVISOR, {"IS", "IS2"})
        )

        # Switched off only after the word has been typed.
        self._row(page, "new.one").get_by_role("button", name="Active").click()
        window = page.get_by_role("dialog")
        go = window.get_by_role("button", name="Disable account")
        expect(go).to_be_disabled()
        window.get_by_role("textbox").fill("DISABLE")
        go.click()
        expect(self._row(page, "new.one").locator(".pill-status")).to_have_text("Disabled")
        self.assertFalse(self._db(lambda: User.objects.get(pk=made.pk).is_active))

        # And on again, with another one.
        for username in ("new.one", "left.us"):
            self._row(page, username).locator(".um-check").check()
        expect(page.locator("#bulkCount")).to_have_text("2 selected")
        page.get_by_role("button", name="Enable", exact=True).click()
        window.get_by_role("button", name="Enable all").click()
        expect(said.filter(has_text="Done: 2")).to_be_visible()
        expect(page.locator("#bulkBar")).to_be_hidden()
        self.assertFalse(self._db(lambda: User.objects.filter(is_active=False).exists()))

        # Deleted only after its name has been typed; what was open of it is put away.
        page.locator("#eDelete").click()
        gone = window.get_by_role("button", name="Delete user")
        expect(gone).to_be_disabled()
        window.get_by_role("textbox").fill("new.one")
        gone.click()
        expect(self._row(page, "new.one")).to_have_count(0)
        expect(page.locator("#editPanel")).to_be_hidden()
        self.assertFalse(self._db(lambda: User.objects.filter(username="new.one").exists()))
        self.assertEqual(self.trouble, [])

    def test_the_list_is_narrowed_and_says_when_it_cannot_be_loaded(self) -> None:
        page = self._list()
        rows = page.locator("#umTable tbody tr")
        page.locator("#umRoleFilter").select_option(ROLE_ADVISOR)
        expect(rows).to_have_count(2)
        page.locator("#umStatusFilter").select_option("disabled")
        expect(rows.locator(".um-name")).to_have_text(["left.us"])
        page.locator("#umStatusFilter").select_option("")
        page.locator("#umSearch").fill("9001")
        expect(rows.locator(".um-name")).to_have_text(["numbered.one"])
        # Who is ticked stays ticked while others are looked at.
        rows.locator(".um-check").check()
        page.locator("#umSearch").fill("left")
        expect(rows.locator(".um-name")).to_have_text(["left.us"])
        expect(page.locator("#bulkCount")).to_have_text("1 selected")
        self.assertEqual(self.trouble, [])

        page = self._page(self.boss, "ar")
        page.route("**/ops/users/list/", lambda route: route.fulfill(status=500, body="{}"))
        self._go(page, LIST)
        expect(page.locator("#umEmpty")).to_have_text("تعذّر تحميل المستخدمين")
