"""How the page that reads students from the portal looks (portal_helper.html), in a real browser.

Here the Chrome helper and the answers of the site are imitated: what the two really do is in
test_portal_helper_browser.py and test_portal_list_browser.py. Students and courses are made up.
"""

from __future__ import annotations

from typing import Any

from django.contrib.auth.models import User
from django.test import override_settings

from core.portal_helper_views import HELPER
from core.services.academic_settings import save_defaults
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

PAGE = "/ops/portal-helper/"
WIDTHS = (1440, 1100, 1025, 820, 390, 320)
LONG_NAME = "عبدالرحمن بن عبدالعزيز بن محمد آل للتجربة"
WEEK = (
    "Monday 10:00–11:15, Wednesday 10:00–11:15, room 172FA004; lab Thursday 13:00–14:40, room 9912"
)
#: It is in this Chrome, and the person is signed in to the portal.
HELPER_SAYS = """(() => {
  const from = 'student-pages-helper';
  const say = (words) => window.postMessage({ from, ...words }, location.origin);
  window.addEventListener('message', ({ data }) => {
    if (data?.to !== from) return;
    const answers = { state: { state: 'ready' }, read: { ok: true, html: '<p>', report: {} } };
    say({ id: data.id, answer: answers[data.ask] || { ok: true } });
  });
  document.addEventListener('DOMContentLoaded', () =>
    setTimeout(() => say({ hello: document.getElementById('phRoot').dataset.version }), 50));
})()"""


def standing(*, asked: bool, refused: int = 2) -> dict[str, Any]:
    """How far the reading of all is, as the site says it."""
    people = [
        (4990100 + n, LONG_NAME if n % 2 else "Name After", "no_student", "AI2")
        for n in range(refused)
    ]
    people.append(
        (4990199, LONG_NAME, "1447/1 is neither the running term nor the planning term.", "CYP2")
    )
    return {
        "ok": True,
        "total": 3971 if asked else 0,
        "read": 1504 if asked else 0,
        "new": 311 if asked else 0,
        "refused": len(people) if asked else 0,
        "failed": 0,
        "left": ["4990201"] if asked else [],
        "again": [],
        "new_advisors": 3 if asked else 0,
        "not_read": [
            {"id": str(number), "name": name, "program": program, "why": why}
            for number, name, why, program in people
            if asked
        ],
    }


ONE = {
    "ok": True,
    "student": {"name": LONG_NAME, "id": "4990101", "program": "CYP2"},
    "courses": 52,
    "complete": True,
    "term": "1448/1",
    "waits": "",
    "saved": False,
    "week": [
        {"course": "CS301", "name": "Data Structures", "section": "F2", "times": WEEK},
        {
            "course": "MATH243",
            "name": "Linear Algebra for Everybody",
            "section": "F14",
            "times": WEEK,
        },
    ],
    "changes": [
        {"part": "The student", "what": "Advisor", "before": "", "after": LONG_NAME},
        {"part": "Timetable of 1448/1", "what": "CS301 F2", "before": WEEK[:40], "after": WEEK},
    ],
}


@override_settings(PORTAL_HELPER_USERS=frozenset({"ph-boss"}))
class HowThePageLooksTests(_Browsers):
    def _invent(self) -> None:
        # The next term is not planned yet: the page then says the most.
        save_defaults(1448, 1, 1448, 1)
        self.boss = User.objects.create_superuser("ph-boss", password="x")

    def _open(
        self,
        language: str = "en",
        *,
        standing: dict[str, Any],
        one: dict[str, Any] | None = None,
        **look: Any,
    ) -> Any:
        """The page as it stands when the site has answered, and with ``one`` when that student was read."""
        page = self._page(self.boss, language, **look)
        page.add_init_script(HELPER_SAYS)
        page.route("**/ops/portal-helper/list/", lambda route: route.fulfill(json=standing))
        page.route("**/ops/portal-helper/read/", lambda route: route.fulfill(json=one or ONE))
        self._go(page, PAGE)
        page.add_style_tag(content=STILL)
        expect(page.locator("#phRead")).to_be_enabled()
        if one:
            self._read_one(page)
        return page

    def _read_one(self, page: Any) -> None:
        page.locator("#phNumber").fill("4990101")
        page.locator("#phRead").click()
        expect(page.locator("#phWho")).to_be_focused()

    def test_nothing_is_cut_at_any_width(self) -> None:
        states = {
            "nothing read yet": {"standing": standing(asked=False)},
            "all, a part of them": {"standing": standing(asked=True)},
            "one student too": {"standing": standing(asked=True), "one": ONE},
        }
        for language in ("en", "ar"):
            for state, what in states.items():
                page = self._open(language, **what)
                # Also how to add the helper, which is said where it is missing.
                page.evaluate("document.getElementById('phHow').hidden = false")
                for fonts in ("own", "wide"):
                    if fonts == "wide":
                        page.evaluate(WIDE_FONTS)
                    for width in WIDTHS:
                        where = f"{language}, {state}, {fonts} letters, {width} px"
                        with self.subTest(where):
                            page.set_viewport_size({"width": width, "height": 900})
                            page.wait_for_function(SETTLED, arg=width)
                            seen = page.evaluate(LAYOUT, "main")
                            self.assertEqual(seen["problems"], [], where)
                            self.assertGreater(seen["lines"], 15, where)
                            if width < 400:
                                self.assertEqual(
                                    page.evaluate(SMALL_TARGETS, "main button"), [], where
                                )
        self.assertEqual(self.trouble, [])

    def test_every_text_can_be_read_in_light_and_dark(self) -> None:
        for theme in ("light", "dark"):
            page = self._open(standing=standing(asked=True), one=ONE, theme=theme)
            seen = page.evaluate(UNREADABLE)
            self.assertGreater(seen["checked"], 40, theme)
            self.assertEqual(seen["weak"], [], theme)

    def test_the_part_beside_says_that_nothing_was_read_only_while_that_is_so(self) -> None:
        nothing = "#phNothing"
        page = self._open(standing=standing(asked=False))
        expect(page.locator(nothing)).to_have_text("Nothing read yet")
        self._read_one(page)
        expect(page.locator(nothing)).to_be_hidden()
        page = self._open(standing=standing(asked=True))
        expect(page.locator("#phCount")).to_be_visible()
        expect(page.locator(nothing)).to_be_hidden()
        # Without an answer nobody knows whether it is so.
        page.unroute_all()
        page.route("**/ops/portal-helper/list/", lambda route: route.fulfill(json={"ok": False}))
        page.reload()
        expect(page.locator("#phListSaid")).not_to_be_empty()
        expect(page.locator(nothing)).to_be_hidden()

    def test_one_student_comes_into_sight_over_a_long_list_and_can_be_saved_there(self) -> None:
        page = self._open(
            standing=standing(asked=True, refused=80), one={**ONE, "changes": ONE["changes"] * 12}
        )
        last = page.locator("#phNotRead tbody tr").last
        last.scroll_into_view_if_needed()
        expect(last).to_be_in_viewport()
        self._read_one(page)
        expect(page.locator("#phWho")).to_be_in_viewport(ratio=1)
        # What is new in this student is longer than the window.
        expect(page.locator("#phWeek")).not_to_be_in_viewport()
        expect(page.get_by_role("button", name="Save")).to_be_in_viewport(ratio=1)

    def test_on_a_phone_a_value_stands_under_the_name_of_its_column(self) -> None:
        page = self._open(standing=standing(asked=True), one=ONE, viewport=PHONE)
        names = """(table) => [...table.tBodies[0].rows[0].cells].slice(1).map((cell) =>
          [getComputedStyle(cell, '::before').content, cell.dataset.label,
           cell.offsetWidth > cell.parentElement.clientWidth * .7])"""
        # What has many words has the whole line.
        for table, wanted in (
            ("#phNew", [("On the site now", False), ("On the portal", False)]),
            ("#phWeek", [("Section", False), ("Days, times and room", True)]),
            ("#phNotRead table", [("Why", True)]),
        ):
            shown = page.locator(table).evaluate(names)
            self.assertEqual(shown, [[f'"{name}"', name, line] for name, line in wanted], table)

    def test_the_timetable_has_its_heading_only_with_something_under_it(self) -> None:
        for complete, week, heading, sentence in (
            (True, ONE["week"], True, False),
            (True, [], False, False),
            (False, [], True, True),
        ):
            one = {**ONE, "complete": complete, "week": week}
            page = self._open(standing=standing(asked=False), one=one)
            shown = [page.locator(part).is_visible() for part in ("#phWeekTitle", "#phNoWeek")]
            self.assertEqual(shown, [heading, sentence], (complete, len(week)))
            self.assertEqual(page.locator("#phWeek").is_visible(), bool(week))

    def test_the_hours_of_a_class_are_never_parted(self) -> None:
        page = self._open(standing=standing(asked=False), one=ONE)
        parted = """() => { const all = [...document.querySelectorAll('.ph-hours')];
          return [all.length, all.filter((hours) => hours.getClientRects().length !== 1).length]; }"""
        for width in range(1440, 300, -60):
            page.set_viewport_size({"width": width, "height": 900})
            page.wait_for_function(SETTLED, arg=width)
            self.assertEqual(page.evaluate(parted), [10, 0], width)


def test_the_imitated_helper_speaks_as_the_real_one() -> None:
    """The name by which the page and its helper know each other."""
    assert "'student-pages-helper'" in (HELPER / "site.js").read_text(encoding="utf-8")
