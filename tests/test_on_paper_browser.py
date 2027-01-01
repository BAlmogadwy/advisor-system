"""What comes out of a printer: the whole page, without the menus, in light colours."""

from __future__ import annotations

from playwright.sync_api import expect

from tests import student_planner_support as sp
from tests.test_timetable_request_browser import _Browsers

#: Every part that keeps something back, and what sticks out of the sheet.
LOST = r"""() => {
  const lost = [];
  for (const el of [document.body, ...document.body.querySelectorAll('*')]) {
    if (!el.checkVisibility() || el.matches('.sr-only, .visually-hidden, select, input, textarea')) continue;
    const style = getComputedStyle(el), box = el.getBoundingClientRect();
    if (box.width <= 2 || box.height <= 2 || style.webkitLineClamp !== 'none') continue;
    const name = `${el.tagName.toLowerCase()}#${el.id}.${el.className}`;
    if (style.overflowY !== 'visible' && el.scrollHeight > el.clientHeight + 2) lost.push(`cut below: ${name}`);
    if (['fixed', 'sticky'].includes(style.position)) lost.push(`on every sheet: ${name}`);
  }
  const wider = document.documentElement.scrollWidth - document.documentElement.clientWidth;
  return wider > 1 ? [...lost, `${wider}px wider than the sheet`] : lost;
}"""
THEME = "document.documentElement.dataset.theme"


class OnPaperTests(_Browsers):
    def test_a_dark_page_is_printed_whole_in_light_colours_without_the_menus(self) -> None:
        for language in ("en", "ar"):
            for who, path in (
                (sp.SID, "/student/"),
                (sp.SID, "/student/courses/"),
                (sp.SID, "/student/graduation/"),
                (self.people.advisor, "/ops/timetable-requests/"),
                (self.people.admin, "/"),
            ):
                page = self._page(who, language, theme="dark")
                self._go(page, path)
                self.assertEqual(page.evaluate(THEME), "dark")
                page.evaluate("dispatchEvent(new Event('beforeprint'))")
                self.assertEqual(page.evaluate(THEME), "light")
                page.emulate_media(media="print")
                # Lower than a sheet, so that every page is longer than one.
                for width, height in ((718, 400), (1047, 700)):
                    page.set_viewport_size({"width": width, "height": height})
                    with self.subTest(f"{language}, {path}, {width} px"):
                        for gone in ("#appSidebar", ".sidebar-toggle", ".page-header-right"):
                            expect(page.locator(gone).first).to_be_hidden()
                        expect(page.locator("h1").first).to_be_visible()
                        self.assertEqual(page.evaluate(LOST), [])
                page.evaluate("dispatchEvent(new Event('afterprint'))")
                self.assertEqual(page.evaluate(THEME), "dark")
                page.context.close()
        self.assertEqual(self.trouble, [])
