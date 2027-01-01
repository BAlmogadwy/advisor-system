"""The panels of the dashboard (`/` and `/#<panel>`), in a real browser.

Each in English and Arabic: nothing cut, off the page, scrolling sideways or printed over other
text, at every width, with the normal and with wide fonts; every control big enough for a finger
on a phone; every text readable in light and dark; and what each panel does when it is used. The
people are made up, and their names are as long as real ones get. How it is measured is told in
`test_timetable_request_browser`.
"""

from __future__ import annotations

from django.test import override_settings

from tests import test_timetable_request_demand_browser as sums
from tests.live_server_idle import live_server_paused
from tests.test_timetable_request_browser import (
    DESK,
    PHONE,
    STILL,
    UNREADABLE,
    _Browsers,
    expect,
)

LANGUAGES = ("en", "ar")


class _Panels(_Browsers):
    def _ready(self, page, path: str) -> None:
        self._go(page, path)
        page.add_style_tag(content=STILL)

    def _fits(self, looks) -> None:
        """``looks``: who opens what, and what happens there before it is measured."""
        wrong: list[str] = []
        for who, path, before in looks:
            for language in LANGUAGES:
                page = self._page(self.people[who], language)
                self._ready(page, path)
                if before:
                    before(page)
                wrong += self._misfits(page, f"{language}, {who}, {path}")
                self._close()
        self.assertEqual(self.trouble, [])
        self.assertEqual(wrong, [], "\n".join(["", *wrong[:60]]))

    def _reads(self, looks) -> None:
        weak: list[str] = []
        for who, path, before in looks:
            for theme in ("light", "dark"):
                page = self._page(self.people[who], theme=theme)
                self._ready(page, path)
                if before:
                    before(page)
                seen = page.evaluate(UNREADABLE)
                self.assertGreater(seen["checked"], 20, path)
                weak += [f"{theme}, {who}, {path}: {one}" for one in seen["weak"]]
                self._close()
        self.assertEqual(weak, [], "\n".join(["", *weak]))


@override_settings(ACCESS_ROLES_ENABLED=True)
class TheFirstPageTests(_Panels):
    """What waits today, of whoever is in charge of programmes and of an advisor."""

    _college = sums.ThePagesOfTheSumsTests._college
    LOOKS = (("head", "/", None), ("admin", "/", None), ("advisor", "/", None))

    def setUp(self) -> None:
        self.contexts, self.trouble = [], []
        self.addCleanup(self._close)
        with live_server_paused(self.server_thread):
            self.people = self._college()

    def test_everything_fits_and_a_finger_can_hit_it(self):
        self._fits(self.LOOKS)

    def test_every_text_can_be_read(self):
        self._reads(self.LOOKS)

    def test_a_press_anywhere_on_a_row_opens_what_it_is_about(self):
        page = self._page(self.people["head"])
        self._ready(page, "/")
        row = page.locator('.ov-needs tr[data-key="requests"]')
        number = row.locator(".ov-all").inner_text()
        self.assertGreater(int(number), 9)
        row.locator(".ov-note").click()
        page.wait_for_url("**/ops/timetable-requests/**")
        self.assertEqual(self.trouble, [])

    def test_an_advisor_reads_who_waits_and_can_look_at_one_kind(self):
        for viewport in (DESK, PHONE):
            page = self._page(self.people["advisor"], viewport=viewport)
            self._ready(page, "/")
            rows = page.locator("#ovQueue tbody tr:visible")
            # Ten of the list, the longest first, and the way to all of it.
            self.assertEqual(rows.count(), 10)
            waited = rows.locator(".ov-since").all_inner_texts()
            days = [int(one.split()[0]) if one != "Today" else 0 for one in waited]
            self.assertEqual(days, sorted(days, reverse=True))
            self.assertGreater(days[0], 2)
            expect(rows.first.locator(".ov-since")).to_have_class("ov-since is-late")
            expect(page.locator(".ov-more a")).to_contain_text("timetable requests")
            page.locator("#ovTab-questions").click()
            self.assertEqual(rows.count(), 0)
            expect(page.locator("#ovClear")).to_be_visible()
            expect(page.locator("#ovQueue")).to_have_attribute("aria-labelledby", "ovTab-questions")
            page.locator("#ovTab-requests").click()
            expect(page.locator("#ovClear")).to_be_hidden()
            self.assertEqual(rows.count(), 10)
            self._close()
        self.assertEqual(self.trouble, [])
