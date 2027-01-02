"""The staff's list of timetable requests in a real browser: its tabs and ticks, the list course by
course, and the request that opens beside it.

Nothing is cut, runs off the page or is printed over other text at any width, in English and Arabic
and in fonts as wide as CI's; on a phone a finger can hit every control, and a whole row leads to its
request; every text can be read in light and dark; and without scripts the list is still worked
through. The college is the one of `test_timetable_request_demand_browser`, with names as long as
real ones.
"""

from __future__ import annotations

import re

from core.models import TimetableRequestEvent
from core.services import timetable_request_staff_copy as scopy
from tests.access_kit import person, role
from tests.live_server_idle import live_server_paused
from tests.request_demand_support import LIST
from tests.test_student_planner_browser import SETTLED, WIDE_FONTS
from tests.test_timetable_request_browser import (
    LAYOUT,
    PHONE,
    SMALL_TARGETS,
    STILL,
    UNREADABLE,
    expect,
)
from tests.test_timetable_request_demand_browser import _College

WIDTHS = (1440, 1100, 820, 390, 360, 320)
T = scopy.strings("en")


class TheListOfTheRequestsTests(_College):
    PAGES = (
        ("by student", "advisor", LIST),
        ("by course", "advisor", f"{LIST}?view=course"),
        ("by course, with a tick", "advisor", f"{LIST}?view=course&long=1"),
        ("nothing found", "advisor", f"{LIST}?q=zzz"),
        (
            "narrowed by a link",
            "head",
            f"{LIST}?tab=open&view=course&department=CS&course=CS340&advisor=9001",
        ),
        ("what is over", "head", f"{LIST}?tab=all"),
        ("only to look at", "vice", f"{LIST}?tab=open&view=course"),
        ("what stands in the way", "vice", f"{LIST}?tab=open&way=SECTION_FULL"),
        ("nobody's requests", "stranger", LIST),
    )

    def _college(self):
        made = super()._college()
        # An account that nobody gave a number: no request can reach it.
        return {**made, "stranger": person("stranger", role("advisor"))}

    def _open(self, path: str = LIST, who: str = "advisor", language: str = "en", **more):
        page = self._page(self.people[who], language, **more)
        self._go(page, path)
        return page

    def _events(self, reference: str) -> int:
        with live_server_paused(self.server_thread):
            return TimetableRequestEvent.objects.filter(
                case__reference=reference, kind=TimetableRequestEvent.Kind.VIEWED
            ).count()

    def _fits(self, language: str) -> None:
        wrong: list[str] = []
        for name, who, path in self.PAGES:
            for fonts in ("", WIDE_FONTS):
                page = self._open(path, who, language)
                page.add_style_tag(content=STILL)
                page.evaluate(fonts)
                for width in WIDTHS:
                    page.set_viewport_size({"width": width, "height": 900})
                    page.wait_for_function(SETTLED, arg=width)
                    if width > 1024 and page.locator("#ttrList").count():
                        expect(page.locator("#ttrBeside")).to_be_visible()
                    where = f"{name}, {width} px, {'wide' if fonts else 'own'} fonts"
                    seen = page.evaluate(LAYOUT)
                    self.assertGreater(seen["lines"], 3, where)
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

    def test_every_text_can_be_read_in_light_and_dark(self) -> None:
        for theme in ("light", "dark"):
            for name, who, path in self.PAGES:
                page = self._open(path, who, theme=theme)
                page.add_style_tag(content=STILL)
                if page.locator("#ttrList").count():
                    expect(page.locator("#ttrBeside")).to_be_visible()
                seen = page.evaluate(UNREADABLE)
                self.assertGreater(seen["checked"], 2 if who == "stranger" else 12, name)
                self.assertEqual(seen["weak"], [], f"{theme}, {name}")
                self._close()

    def test_a_request_opens_beside_the_list(self) -> None:
        page = self._open()
        side = page.get_by_role("complementary", name=T["beside_label"])
        rows = page.locator("#ttrList tbody tr")
        name, link = side.locator(".beside-name"), lambda row: row.locator(".rq-who > a")
        # Who waits longest is there already. That is no opening, and no student is told of one.
        first, other = rows.nth(0), rows.nth(3)
        expect(first).to_have_class(re.compile("selected"))
        expect(name).to_have_text(link(first).inner_text())
        # One that is pressed has been opened.
        reference = other.get_attribute("data-ref")
        other.locator(".rq-sent").click()
        expect(name).to_have_text(link(other).inner_text())
        expect(side).to_contain_text(reference)
        expect(page.locator("#ttrList tr.selected")).to_have_count(1)
        self.assertTrue(page.url.endswith(f"?open={reference}"), page.url)
        self.assertEqual(page.evaluate("history.length"), 2, "the way back leads out of the list")
        self.assertEqual(self._events(first.get_attribute("data-ref")), 0)
        self.assertEqual(self._events(reference), 1)
        # A sign that came with the request works like any other.
        side.locator(".ux-info").first.click()
        expect(page.locator(".ux-pop, [role=tooltip]").first).to_be_visible()
        page.keyboard.press("Escape")
        # Answered on its own page; back from there the same one is open.
        side.get_by_role("link", name=T["answer_it"]).click()
        page.wait_for_url(f"**{LIST}{reference}/")
        page.go_back()
        expect(side).to_contain_text(reference)
        self.assertEqual(self.trouble, [])

    def test_the_panel_stays_closed_once_it_is_closed(self) -> None:
        page = self._open()
        side = page.locator("#ttrSide")
        link = page.locator("#ttrList tbody tr").first.locator(".rq-who > a")
        for shut in (
            lambda: side.get_by_role("button", name=T["close"]).click(),
            lambda: (
                side.get_by_role("link", name=T["answer_it"]).focus(),
                page.keyboard.press("Escape"),
            ),
        ):
            expect(side.locator("#ttrBeside")).to_be_visible()
            shut()
            expect(side).to_be_hidden()
            expect(link).to_be_focused()
            self.assertTrue(page.url.endswith(LIST), page.url)
            page.reload()
            expect(page.locator("#ttrList")).to_be_visible()
            expect(side).to_be_hidden()
            # A row that is pressed brings it back, also for the next time.
            page.locator("#ttrList tbody tr").first.locator(".rq-sent").click()
            expect(side).to_be_visible()
            page.reload()

    def test_a_request_whose_page_cannot_be_read_opens_there(self) -> None:
        page = self._open()
        expect(page.locator("#ttrBeside")).to_be_visible()
        row = page.locator("#ttrList tbody tr").nth(2)
        address = f"{LIST}{row.get_attribute('data-ref')}/"
        page.route(f"**{address}?beside=1", lambda route: route.abort())
        row.locator(".rq-sent").click()
        page.wait_for_url(f"**{address}")
        expect(page.locator("#ttrForm")).to_be_visible()

    def test_a_tick_narrows_the_list_at_once_and_an_emptied_search_widens_it(self) -> None:
        for path in (LIST, f"{LIST}?view=course"):
            page = self._open(path)
            count = page.locator("#ttrTab-action .ux-tab-count")
            everybody = count.inner_text()
            late = page.locator('[data-tick="long"]')
            number = late.locator(".n").inner_text()
            self.assertGreater(int(number), 3)
            late.click()
            page.wait_for_url("**long=1*")
            expect(count).to_have_text(number)
            expect(late.locator("input")).to_be_checked()
            page.wait_for_load_state("load")  # a tick is the script's, on each page anew
            # Taken off again it is the whole list.
            late.click()
            expect(count).to_have_text(everybody)
            # The way back is the list with the tick, and the tick says so.
            page.go_back()
            expect(count).to_have_text(number)
            expect(late.locator("input")).to_be_checked()
            find = page.get_by_role("searchbox", name=T["filter_search"])
            find.fill("zzz")
            find.press("Enter")
            expect(page.locator("#ttrEmpty")).to_contain_text(T["empty_filtered"])
            expect(late.locator("input")).to_be_checked()
            page.wait_for_load_state("load")
            find.press("Escape")
            expect(count).to_have_text(number)
            page.get_by_role("link", name=T["filter_clear"]).click()
            expect(count).to_have_text(everybody)
        self.assertEqual(self.trouble, [])

    def test_on_a_phone_a_whole_row_leads_to_its_request(self) -> None:
        for language, path, rows in (
            ("en", LIST, "#ttrList tbody tr"),
            ("ar", LIST, "#ttrList tbody tr"),
            ("en", f"{LIST}?view=course", "#ttrByCourse .rq-people > li"),
        ):
            page = self._open(path, language=language, viewport=PHONE)
            expect(page.locator("#ttrSide")).to_be_hidden()
            row = page.locator(rows).nth(2)
            row.scroll_into_view_if_needed()
            address = row.locator("a").first.get_attribute("href")
            box = row.bounding_box()
            row.click(position={"x": box["width"] * 0.6, "y": box["height"] - 9})
            page.wait_for_url(f"**{address}")
            self.assertEqual(self._events(address.strip("/").split("/")[-1]), 1)
            self._close()

    def test_on_a_phone_the_sign_opens_the_field_over_the_bar(self) -> None:
        for language, width in (("en", 390), ("ar", 320)):
            page = self._open(language=language, viewport={"width": width, "height": 844})
            bar = page.locator(".page-header").bounding_box()
            sign, find = page.locator("label.fb-search"), page.locator("#ttrSearch")
            self.assertLessEqual(sign.bounding_box()["width"], 44)
            sign.click()
            expect(find).to_be_focused()
            self.assertGreater(sign.bounding_box()["width"], width * 0.8)
            self.assertEqual(page.locator(".page-header").bounding_box(), bar, "the bar moved")
            find.fill("zzz")
            find.press("Enter")
            expect(page.locator("#ttrEmpty")).to_be_visible()
            # What was looked for stays in sight.
            self.assertGreater(sign.bounding_box()["width"], width * 0.8)
            self.assertEqual(page.evaluate(LAYOUT)["problems"], [])
            self._close()

    def test_a_long_title_keeps_its_lines_under_the_field(self) -> None:
        page = self._open(viewport={"width": 360, "height": 800})
        self._a_long_title_keeps_its_lines(page, "#ttrSearch")

    def test_without_scripts_the_list_is_narrowed_by_its_button(self) -> None:
        page = self._open(script=False)
        expect(page.locator("#ttrSide")).to_be_hidden()
        number = page.locator('[data-tick="long"] .n').inner_text()
        page.locator('[data-tick="long"] input').check()
        page.get_by_role("button", name=T["filter_apply"]).click()
        expect(page.locator("#ttrTab-action .ux-tab-count")).to_have_text(number)
        row = page.locator("#ttrList tbody tr").nth(1)
        reference = row.get_attribute("data-ref")
        row.locator("a").click()
        page.wait_for_url(f"**{LIST}{reference}/")
