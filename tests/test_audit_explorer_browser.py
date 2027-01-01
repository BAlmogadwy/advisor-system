"""The log of actions in a real browser (audit_explorer.html, audit_record.html).

A choice narrows the list at once, a record opens beside it and has its own page, and the page works
without scripts. Nothing is cut at any width, in English and Arabic and in fonts as wide as CI's.
The records are made up.
"""

from __future__ import annotations

import re

from django.contrib.auth.models import User

from tests.test_audit_explorer_page import PAGE, many, record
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

COMPUTER = {"width": 1440, "height": 900}
WIDTHS = (1440, 1280, 1100, 820, 390, 360, 320)


class TheLogOfActionsTests(_Browsers):
    def _invent(self) -> None:
        self.boss = User.objects.create_superuser("audit-boss", password="x")
        self.old = many(
            70, actor_username="omar.abdulrahman-the-tester", reference="TTR-2026-00001"
        )
        self.long = record(
            "2026-12-31T07:00:00+00:00",
            action="timetable_workspace.assignment_suggestions_recomputed",
            actor_role="head+timetable_committee+exam_committee",
            status="error",
            endpoint="/ops/timetable-workspace/" + "scenario" * 12 + "/",
            error_text="The section could not be placed: " + "no-room-" * 20,
            note="ملاحظة طويلة عن الشعبة " * 6,
            files={"backup_file": "db_" + "0" * 60 + ".sqlite3", "ok": True},
        )
        self.refused = record(
            "2026-12-31T22:30:00+00:00", action="access.refused", status="deny", view="dashboard"
        )
        self.last = record("2027-01-01T08:00:00+00:00", student_id=4400001)

    def _open(self, address: str = PAGE, language: str = "en", viewport: dict = COMPUTER, **more):
        opened = self._page(self.boss, language, viewport=viewport, **more)
        self._go(opened, address)
        return opened

    def _numbers(self, opened) -> list[int]:
        return opened.eval_on_selector_all(
            "[data-beside] [data-ref]", "(rows) => rows.map((row) => Number(row.dataset.ref))"
        )

    def test_nothing_is_cut_at_any_width(self) -> None:
        for language in ("en", "ar"):
            for address in (
                PAGE,
                PAGE + "?view=timeline&from=2026-12-01T00:00&to=2027-01-02T00:00",
                f"{PAGE}?record={self.long.id}",
                PAGE + "?user=nobody",
            ):
                opened = self._open(address, language)
                opened.add_style_tag(content=STILL)
                if "record=" not in address and "nobody" not in address:
                    # The longest of them stands beside the list.
                    opened.locator(f'[data-ref="{self.long.id}"] .audit-state').click()
                    expect(opened.locator("#auditSide")).to_contain_text("The section could not")
                for fonts in ("", WIDE_FONTS):
                    opened.evaluate(fonts or "0")
                    for width in WIDTHS:
                        with self.subTest(language, address=address, width=width, wide=bool(fonts)):
                            opened.set_viewport_size({"width": width, "height": 900})
                            opened.wait_for_function(SETTLED, arg=width)
                            found = opened.evaluate(LAYOUT, "main")
                            self.assertEqual(found["problems"], [])
                            self.assertGreater(found["lines"], 5)
                            if width < 400:
                                self.assertEqual(opened.evaluate(SMALL_TARGETS, "main"), [])
                opened.close()
        self.assertEqual(self.trouble, [])

    def test_everything_can_be_read_in_both_themes(self) -> None:
        for theme in ("light", "dark"):
            for address, viewport in (
                (PAGE, COMPUTER),
                (PAGE + "?view=timeline&from=2026-12-01T00:00", COMPUTER),
                (PAGE + "?status=deny", PHONE),
            ):
                with self.subTest(theme, address=address):
                    opened = self._open(address, viewport=viewport, theme=theme)
                    opened.add_style_tag(content=STILL)
                    if viewport is COMPUTER:
                        expect(opened.locator("#auditSide .audit-seals")).to_be_visible()
                    seen = opened.evaluate(UNREADABLE)
                    self.assertEqual(seen["weak"], [])
                    self.assertGreater(seen["checked"], 15)
        self.assertEqual(self.trouble, [])

    def test_a_record_opens_beside_the_list_and_has_its_own_page(self) -> None:
        opened = self._open()
        side = opened.locator("#auditSide")
        expect(side).to_contain_text("4400001")
        opened.locator(f'[data-ref="{self.refused.id}"] .audit-state').click()
        expect(side.locator(".beside-name")).to_have_text("access.refused")
        expect(side.locator(".pill-r")).to_have_text("Refused")
        expect(side).to_contain_text(self.refused.entry_hash)
        self.assertEqual(opened.locator("main h1").inner_text(), "Audit Explorer")
        side.locator(".beside-close").click()
        expect(side).to_be_hidden()
        opened.locator(f'[data-ref="{self.refused.id}"] a').click()
        expect(opened.locator("h1")).to_have_text(f"Record {self.refused.id}")
        opened.locator(".ph-back").click()
        expect(opened.locator("#auditTable")).to_be_visible()
        self.assertEqual(self.trouble, [])

    def test_a_row_that_is_a_block_opens_beside_the_list_too(self) -> None:
        opened = self._open(viewport={"width": 1100, "height": 800})
        row = opened.locator(f'[data-ref="{self.refused.id}"]')
        self.assertEqual(row.evaluate("(row) => getComputedStyle(row).display"), "grid")
        row.click()
        expect(opened.locator("#auditSide .beside-name")).to_have_text("access.refused")
        expect(opened.locator("#auditTable")).to_be_visible()
        self.assertEqual(self.trouble, [])

    def test_a_choice_narrows_the_list_and_the_panel_waits_for_its_button(self) -> None:
        opened = self._open()
        self.assertEqual(len(self._numbers(opened)), 50)
        opened.get_by_label("Status").select_option("deny")
        opened.wait_for_url(re.compile("status=deny"))
        self.assertEqual(self._numbers(opened), [self.refused.id])
        opened.get_by_role("link", name="Clear").click()
        opened.wait_for_url(lambda url: "deny" not in url)
        opened.locator("#auditMore > summary").click()
        opened.get_by_label("From (UTC)").fill("2026-12-31T00:00")
        opened.get_by_label("On a page").select_option("25")
        self.assertEqual(len(self._numbers(opened)), 50, "nothing is asked for yet")
        opened.get_by_role("button", name="Apply").click()
        opened.wait_for_url(re.compile("from=2026-12-31"))
        self.assertEqual(self._numbers(opened), [self.last.id, self.refused.id, self.long.id])
        opened.get_by_role("link", name="Remove: 31 December").click()
        opened.wait_for_url(lambda url: "from=" not in url)
        self.assertEqual(len(self._numbers(opened)), 25)
        opened.get_by_role("link", name="Next page").click()
        opened.wait_for_url(re.compile("page=2"))
        self.assertEqual(self._numbers(opened), self.old[22:47])
        opened.get_by_role("link", name="Timeline").click()
        expect(opened.locator("#auditTimeline")).to_be_visible()
        self.assertEqual(self._numbers(opened), self.old[22:47], "the same page, day by day")
        self.assertEqual(self.trouble, [])

    def test_on_a_phone_a_record_opens_on_its_page_and_one_sign_changes_the_view(self) -> None:
        opened = self._open(viewport=PHONE, touch=True)
        expect(opened.locator("#auditSide")).to_be_hidden()
        self.assertEqual(opened.locator(".audit-view > a:visible").count(), 1)
        opened.locator(".audit-view > a:visible").click()
        expect(opened.locator("#auditTimeline")).to_be_visible()
        opened.locator(f'[data-ref="{self.refused.id}"]').click(position={"x": 30, "y": 20})
        expect(opened.locator("h1")).to_have_text(f"Record {self.refused.id}")
        self.assertEqual(self.trouble, [])

    def test_without_scripts(self) -> None:
        opened = self._open(script=False)
        expect(opened.locator("#auditSide")).to_be_hidden()
        opened.get_by_label("The whole user name").fill("sara")
        opened.locator(".audit-bar > noscript button, .audit-bar > button").first.click()
        self.assertEqual(
            opened.locator("#auditTable [data-ref]").count(), 3, "the others are Omar's"
        )
        opened.locator(f'[data-ref="{self.refused.id}"] a').click()
        expect(opened.locator(".audit-one")).to_contain_text("dashboard")
        self.assertEqual(self.trouble, [])
