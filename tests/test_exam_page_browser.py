"""The exam timetable in each of its views, laid out for real at every size of window.

The timetable, the conflict matrix, the setup, and the page while no timetable is open:
from 1440 px down to 320 px, in English and Arabic, in the design's font and in a wide
one (Verdana, as CI's Linux fonts render). No word is cut off or lies on another, nothing
scrolls the page sideways, a finger has 44 px for everything it can press, and every word
reads at 4.5:1 in light and in dark. What one part of the page does has a suite of its own
(test_exam_*_browser.py). Nothing leaves the machine (tests/browser_isolation.py).
"""

from __future__ import annotations

import re

from tests.exam_page_browser_case import FADED, P2, ExamPageBrowserCase, expect
from tests.test_timetable_request_browser import LAYOUT, SMALL_TARGETS, UNREADABLE

WINDOWS = ((1440, 900), (1100, 800), (820, 1100), (390, 844), (360, 740), (320, 640))
#: Each view: its tab, and what is there once it is drawn.
VIEWS = {
    "timetable": ("#examTimetableTab", "#schedGrid .et-course:visible"),
    "matrix": ("#examMatrixTab", "#matrixGrid table"),
    "setup": ("#examSetupTab", "#courseList .et-course-option"),
}
#: Cut short on purpose, and whole in its title: a day's line. Made to scroll by themselves: a
#: phone's figures and its days, the matrix.
SHORTENED = re.compile(r"et-week-day-facts|examHealthStrip|et-agenda-days|etMatrixViewport")
#: A figure that has no room left in its line drops under it, out of sight: no word of the page.
FIGURES = """() => { const line = document.getElementById('examHealthStrip'), end = line.getBoundingClientRect().bottom - 1;
  for (const figure of line.children) figure.style.visibility = figure.getBoundingClientRect().top >= end ? 'hidden' : ''; }"""
SIDEWAYS = """() => { const main = document.getElementById('main-content');
  return Math.max(document.documentElement.scrollWidth - innerWidth, main.scrollWidth - main.clientWidth); }"""


class _Measured(ExamPageBrowserCase):
    def _assert_laid_out(self, page, width: int, where: str) -> None:
        page.evaluate(FADED)
        page.evaluate(FIGURES)
        facts = page.evaluate(LAYOUT, "main")
        problems = [one for one in facts["problems"] if not SHORTENED.search(one)]
        self.assertEqual(problems, [], where)
        self.assertGreater(facts["lines"], 15, where)
        self.assertLessEqual(page.evaluate(SIDEWAYS), 0, f"{where}: the page scrolls sideways")
        if width < 600:
            self.assertEqual(page.evaluate(SMALL_TARGETS, "main"), [], where)

    def _assert_readable(self, page, where: str) -> None:
        page.evaluate(FADED)
        facts = page.evaluate(UNREADABLE)
        # A link that waits is as pale as any button that does; the words beside it say why.
        waits = page.locator("main a[aria-disabled=true]").evaluate_all("all => all.map(a => a.id)")
        weak = [
            one for one in facts["weak"] if not one.startswith(tuple(f"#{name}" for name in waits))
        ]
        self.assertEqual(weak, [], where)
        self.assertGreater(facts["checked"], 15, where)


class ExamPageBrowserTests(_Measured):
    def _view(self, page, name: str) -> None:
        tab, drawn = VIEWS[name]
        page.locator(tab).click()
        expect(page.locator(tab)).to_have_attribute("aria-current", "page")
        expect(page.locator(drawn).first).to_be_visible()

    def _each_view(self, page, width: int, where: str) -> None:
        for name in VIEWS:
            self._view(page, name)
            self._assert_laid_out(page, width, f"{where} {name}")

    def test_each_view_is_whole_at_every_width(self) -> None:
        for language in ("en", "ar"):
            for width, height in WINDOWS:
                page = self.open_page(language, width, height=height, touch=width < 1000)
                self._each_view(page, width, f"{language} {width}px")
                page.context.close()

    def test_each_view_is_whole_in_a_wide_font_and_beside_the_whole_menu(self) -> None:
        for language in ("en", "ar"):
            for width, height in ((1440, 900), (1100, 800), (390, 844), (320, 640)):
                page = self.open_page(
                    language,
                    width,
                    height=height,
                    touch=width < 1000,
                    wide_font=True,
                    whole_menu=True,
                )
                self._each_view(page, width, f"{language} {width}px Verdana")
                page.context.close()

    def test_every_word_reads_in_light_and_dark_with_a_change_not_saved(self) -> None:
        for language in ("en", "ar"):
            for theme in ("light", "dark"):
                for width, height in ((1440, 900), (390, 844)):
                    where = f"{language} {theme} {width}px"
                    page = self.open_page(
                        language, width, height=height, theme=theme, touch=width < 600
                    )
                    # A change that is not saved says more: in the bar, on the board and in its foot.
                    self.move_through_the_panel(page, "MATH101", "W1-Tue", P2)
                    for name in VIEWS:
                        self._view(page, name)
                        self._assert_readable(page, f"{where} {name}")
                    page.context.close()


class ExamPageWithoutATimetableBrowserTests(_Measured):
    without_run = True

    def test_the_page_opens_on_a_setup_that_is_whole_and_readable(self) -> None:
        for language in ("en", "ar"):
            for width, height in WINDOWS:
                page = self.open_page(language, width, height=height, touch=width < 1000)
                expect(page.locator("#examTabLine")).to_be_hidden()
                self._assert_laid_out(page, width, f"{language} {width}px, no courses yet")
                page.locator("#loadCoursesBtn").click()
                expect(page.locator("#courseList .et-course-option").first).to_be_visible()
                self._assert_laid_out(page, width, f"{language} {width}px")
                page.context.close()
            for theme in ("light", "dark"):
                page = self.open_page(language, 1440, theme=theme)
                page.locator("#loadCoursesBtn").click()
                expect(page.locator("#courseList .et-course-option").first).to_be_visible()
                self._assert_readable(page, f"{language} {theme}")
                page.context.close()
