"""The panel of one exam in Chromium (docs/EXAM-TIMETABLE-UI.md, section 11).

What the panel says and does is the jsdom suite's (tests/frontend/exam-inspector.test.cjs); this
lays it out for real, in English and Arabic (which mirrors it), light and dark, in the design's font
and in a wide one (Verdana, as CI's Linux fonts render). On a wide window it stands beside the
board, whose exams stay whole; in a low one, where the board scrolls with the page, it stays in the
window and nothing of it hides under the bar. A narrower window has it over its end at its full
height, the board keeps its width and "Back to top" steps aside; on a phone it spans the window and
a tap opens it. A press on an exam opens it, a double press pins the exam and opens nothing. The
keyboard opens it onto its title, and Escape or the close button hands the focus back to the exam.
Its text reads at 4.5:1 and nothing in it scrolls sideways. The server's ranking of other times is
answered from here. Nothing leaves the machine (tests/browser_isolation.py).
"""

from __future__ import annotations

import json

from tests.exam_page_browser_case import DAYS, P1, P2, ExamPageBrowserCase, expect
from tests.test_design_contrast_browser import MEASURE

EXAM = "MATH101"
LEVELS = [
    "rule_breaks",
    "unseated",
    "seats_short",
    "over_limit",
    "heavy_day",
    "multi_exam_day",
    "spacing",
]
#: The 4.5:1 text contrast WCAG asks of running text.
READABLE = 4.5


def _option(day: str, period: str, verdict: str, changes: dict | None = None, **extra) -> dict:
    return {
        "day": day,
        "period": period,
        "slot_index": 0,
        "verdict": verdict,
        "levels": {},
        "changes": {**{name: 0 for name in LEVELS}, **(changes or {})},
        "clashes_with": [],
        "same_day_with": [],
        **extra,
    }


#: The server's other times for an exam: two as good or better, one worse.
OPTIONS = [
    _option("W1-Tue", P1, "better", {"multi_exam_day": -4, "spacing": 100}),
    _option("W1-Wed", P2, "same"),
    _option(
        "W2-Mon",
        P1,
        "worse",
        {"rule_breaks": 1, "multi_exam_day": 2},
        clashes_with=[{"courses": ["CS101"], "students": 12}],
    ),
]


def _rank(route) -> None:
    body = json.loads(route.request.post_data or "{}")
    route.fulfill(
        json={
            "ok": True,
            "course_code": body.get("course_code"),
            "course_identity": body.get("course_identity"),
            "editor_revision": body.get("editor_revision"),
            "members": [body.get("course_code")],
            "current": {"day": "W1-Sun", "period": P1, "levels": {}},
            "options": OPTIONS,
            "seats_counted": False,
        }
    )


#: The panel against the window, the bar and the board; what of the board or the panel is cut, lies
#: on something else or scrolls sideways.
PANEL = """() => {
  const box = node => node.getBoundingClientRect();
  const panel = document.getElementById('examInspector'), p = box(panel);
  const main = document.querySelector('.et-schedule-main'), m = box(main);
  const grid = document.getElementById('schedGrid'), scroller = document.getElementById('main-content');
  const bar = box(document.querySelector('.page-header'));
  const cards = [...grid.querySelectorAll('td .et-course')];
  const out = (inner, outer) => { const a = box(inner), b = box(outer); return a.left < b.left - 1 || a.right > b.right + 1; };
  const inWindow = node => { const one = box(node), x = one.left + one.width / 2, y = one.top + one.height / 2;
    const hit = document.elementFromPoint(x, y); return one.top >= 0 && one.bottom <= innerHeight && Boolean(hit && node.contains(hit)); };
  return {
    open: !panel.hidden, position: getComputedStyle(panel).position, rtl: getComputedStyle(panel).direction === 'rtl',
    left: p.left, right: p.right, top: p.top, bottom: p.bottom, width: p.width, height: p.height,
    barBottom: Math.max(0, bar.bottom), window: [innerWidth, innerHeight],
    main: [m.left, m.right], mainWidth: m.width,
    cutCards: cards.filter(card => out(card, card.closest('td')) || [...card.children].some(part => box(part).width > 1 && out(part, card))).map(card => card.dataset.course),
    cards: cards.length,
    title: !panel.hidden && inWindow(document.getElementById('examInspectorTitle')),
    close: !panel.hidden && inWindow(document.getElementById('examInspectorClose')),
    sideways: [document.documentElement.scrollWidth - innerWidth, scroller.scrollWidth - scroller.clientWidth, grid.scrollWidth - grid.clientWidth, panel.scrollWidth - panel.clientWidth],
    spills: [...panel.querySelectorAll('*')].filter(node => box(node).width > 1 && out(node, panel)).map(node => node.id || node.className),
    covers: document.body.classList.contains('et-inspector-covers'),
    toTop: getComputedStyle(document.getElementById('backToTop')).display,
  };
}"""
#: Every text in the panel that is shown, with its contrast; not the name of a button that waits, whose
#: reason stands under it.
CONTRAST = (
    "() => {"
    + MEASURE
    + """
return [...document.querySelectorAll('#examInspector *')].filter(node => shown(node) && ownText(node)
  && !node.closest('.visually-hidden, [aria-disabled="true"]')).map(node => [label(node), contrastOf(node)]);
}"""
)


class ExamInspectorBrowserTests(ExamPageBrowserCase):
    def _page(self, language: str, width: int, **look):
        return self.open_page(
            language,
            width,
            before=lambda context: context.route("**/ops/exam-timetable/move-options/", _rank),
            **look,
        )

    def _card(self, page, code: str = EXAM):
        return page.locator(f'#schedGrid .et-course[data-course="{code}"]')

    def _open(self, page, code: str = EXAM) -> None:
        """Opens the panel with the keyboard, and waits for the ranking."""
        self._card(page, code).locator("[data-exam-details]").focus()
        page.keyboard.press("Enter")
        self._opened(page, code)

    def _opened(self, page, code: str) -> None:
        expect(page.locator("#examInspector")).to_be_visible()
        expect(page.locator("#examInspectorCode")).to_have_text(code)
        expect(page.locator("#examInspectorTimes .et-time").first).to_be_visible()

    def _assert_whole(self, facts: dict, where: str) -> None:
        """The board and the panel show all they hold: nothing cut, nothing sideways."""
        self.assertLessEqual(max(facts["sideways"]), 0, f"{where}: {facts}")
        self.assertEqual(facts["spills"], [], where)
        self.assertEqual(facts["cutCards"], [], where)
        self.assertTrue(facts["title"], f"{where}: {facts}")
        self.assertTrue(facts["close"], f"{where}: {facts}")

    def test_on_a_wide_window_it_stands_beside_a_board_whose_exams_stay_whole(self) -> None:
        for language in ("en", "ar"):
            for width, wide_font in ((1440, False), (1100, True), (1025, False), (1025, True)):
                where = f"{language} {width}px{' Verdana' * wide_font}"
                page = self._page(language, width, wide_font=wide_font)
                closed = page.evaluate(PANEL)
                self._open(page)
                facts = page.evaluate(PANEL)
                self.assertEqual(facts["cards"], 5, where)
                self._assert_whole(facts, where)
                self.assertAlmostEqual(facts["width"], 296, delta=1, msg=f"{where}: {facts}")
                # At the window's end, from the board's top to the window's foot, and the board
                # ends where it begins: to its right in English, its left in Arabic.
                self.assertEqual(facts["rtl"], language == "ar", where)
                if language == "ar":
                    self.assertAlmostEqual(facts["left"], 0, delta=1, msg=f"{where}: {facts}")
                    self.assertAlmostEqual(
                        facts["right"], facts["main"][0], delta=1, msg=f"{where}: {facts}"
                    )
                else:
                    self.assertAlmostEqual(facts["right"], width, delta=1, msg=f"{where}: {facts}")
                    self.assertAlmostEqual(
                        facts["left"], facts["main"][1], delta=1, msg=f"{where}: {facts}"
                    )
                self.assertGreater(facts["top"], facts["barBottom"], f"{where}: {facts}")
                self.assertAlmostEqual(facts["bottom"], 900, delta=1, msg=f"{where}: {facts}")
                self.assertAlmostEqual(
                    facts["mainWidth"], closed["mainWidth"] - 296, delta=1, msg=f"{where}: {facts}"
                )
                self.assertFalse(facts["covers"], where)
                page.context.close()

    def test_in_a_low_window_it_stays_in_sight_while_the_board_scrolls_with_the_page(self) -> None:
        for language in ("en", "ar"):
            for width, height in ((1440, 560), (1100, 480)):
                where = f"{language} {width}x{height}"
                page = self._page(language, width, height=height)
                # Opened from the board's last week, where the page's top has scrolled away.
                page.evaluate("document.getElementById('main-content').scrollTop = 99999")
                self._open(page, "PHYS103 (2)")
                for place in (99999, 0):
                    page.evaluate(
                        "top => { document.getElementById('main-content').scrollTop = top; }", place
                    )
                    facts = page.evaluate(PANEL)
                    at = f"{where}, {'at the end' if place else 'at the top'}"
                    self._assert_whole(facts, at)
                    self.assertGreaterEqual(facts["top"], facts["barBottom"] - 1, f"{at}: {facts}")
                # All of it is reached: it scrolls by itself.
                page.evaluate("document.getElementById('main-content').scrollTop = 99999")
                end = page.evaluate(
                    """() => { const panel = document.getElementById('examInspector'); panel.scrollTop = panel.scrollHeight;
                      const last = [...panel.querySelectorAll('#examInspectorRoomList > li')].at(-1).getBoundingClientRect();
                      return [panel.scrollTop, last.bottom, innerHeight]; }"""
                )
                self.assertGreater(end[0], 0, f"{where}: {end}")
                self.assertLessEqual(end[1], end[2], f"{where}: {end}")
                page.context.close()

    def test_on_a_narrower_window_it_lies_over_its_end_and_the_board_keeps_its_width(self) -> None:
        for language in ("en", "ar"):
            for width, height in ((1024, 768), (820, 1180), (620, 900)):
                where = f"{language} {width}x{height}"
                page = self._page(language, width, height=height)
                closed = page.evaluate(PANEL)
                self._open(page)
                facts = page.evaluate(PANEL)
                self._assert_whole(facts, where)
                self.assertEqual(facts["position"], "fixed", f"{where}: {facts}")
                self.assertEqual([facts["top"], facts["bottom"]], [0, height], where)
                self.assertAlmostEqual(facts["width"], 340, delta=1, msg=f"{where}: {facts}")
                self.assertAlmostEqual(
                    facts["left"] if language == "ar" else facts["right"],
                    0 if language == "ar" else width,
                    delta=1,
                    msg=f"{where}: {facts}",
                )
                self.assertEqual(facts["main"], closed["main"], where)
                self.assertEqual([facts["covers"], facts["toTop"]], [True, "none"], where)
                # Closed, what stood aside is back.
                page.locator("#examInspectorClose").click()
                expect(page.locator("#examInspector")).to_be_hidden()
                facts = page.evaluate(PANEL)
                self.assertFalse(facts["covers"], where)
                self.assertNotEqual(facts["toTop"], "none", where)
                page.context.close()

    def test_a_window_made_narrower_and_wider_takes_the_open_panel_along(self) -> None:
        for language in ("en", "ar"):
            page = self._page(language, 1440)
            self._open(page)
            self.assertFalse(page.evaluate(PANEL)["covers"], language)
            page.set_viewport_size({"width": 1000, "height": 900})
            page.wait_for_function("document.body.classList.contains('et-inspector-covers')")
            facts = page.evaluate(PANEL)
            self.assertEqual(facts["position"], "fixed", f"{language}: {facts}")
            self._assert_whole(facts, language)
            page.set_viewport_size({"width": 1440, "height": 900})
            page.wait_for_function("!document.body.classList.contains('et-inspector-covers')")
            facts = page.evaluate(PANEL)
            self.assertNotEqual(facts["position"], "fixed", f"{language}: {facts}")
            self._assert_whole(facts, language)
            page.context.close()

    def test_on_a_phone_a_tap_opens_it_across_the_window(self) -> None:
        for language in ("en", "ar"):
            for width, height in ((390, 844), (320, 640)):
                where = f"{language} {width}x{height}"
                page = self._page(language, width, height=height, touch=True)
                card = self._card(page)
                card.scroll_into_view_if_needed()
                card.tap()
                self._opened(page, EXAM)
                facts = page.evaluate(PANEL)
                self._assert_whole(facts, where)
                self.assertEqual(facts["position"], "fixed", f"{where}: {facts}")
                self.assertEqual([facts["top"], facts["bottom"]], [0, height], where)
                self.assertAlmostEqual(facts["width"], width, delta=1, msg=f"{where}: {facts}")
                self.assertTrue(facts["covers"], where)
                # Scrolled to its end, its name and the way out of it stay at its top.
                page.evaluate("document.getElementById('examInspector').scrollTop = 99999")
                self._assert_whole(page.evaluate(PANEL), f"{where}, scrolled")
                # Closed, the keyboard is back on the exam.
                expect(page.locator("#examInspectorTitle")).to_be_focused()
                page.keyboard.press("Escape")
                expect(page.locator("#examInspector")).to_be_hidden()
                expect(card.locator("[data-exam-details]")).to_be_focused()
                page.context.close()

    def test_a_press_on_an_exam_opens_it_and_a_double_press_pins_it(self) -> None:
        for language in ("en", "ar"):
            page = self._page(language, 1440)
            card = self._card(page)
            # Anywhere on it: the count at its end as well as its code.
            box = card.bounding_box()
            page.mouse.click(box["x"] + box["width"] - 4, box["y"] + box["height"] / 2)
            self._opened(page, EXAM)
            page.mouse.click(box["x"] + 6, box["y"] + 4)
            other = self._card(page, "CS101")
            other.dblclick()
            expect(other).to_contain_class("et-pinned")
            expect(page.locator("#pinBar")).to_be_visible()
            # Longer than a double press takes: the panel stays with the exam it shows.
            page.wait_for_timeout(700)
            expect(page.locator("#examInspectorCode")).to_have_text(EXAM)
            page.context.close()

    def test_the_numbers_of_shared_students_fit_on_the_board(self) -> None:
        for language in ("en", "ar"):
            for width, touch in ((1440, False), (1025, False), (820, True)):
                where = f"{language} {width}px"
                page = self._page(language, width, touch=touch)
                self._open(page)
                page.locator("#examInspectorSharedBoard").click()
                expect(page.locator("#examReviewMode")).to_have_value("students")
                expect(self._card(page)).to_contain_class("et-related-focus")
                shared = page.locator("#schedGrid .et-related-match")
                self.assertGreater(shared.count(), 0, where)
                facts = page.evaluate(PANEL)
                self.assertEqual(facts["cutCards"], [], where)
                self.assertLessEqual(max(facts["sideways"]), 0, f"{where}: {facts}")
                page.context.close()

    def test_the_keyboard_opens_it_onto_its_title_and_gets_its_exam_back(self) -> None:
        for language in ("en", "ar"):
            page = self._page(language, 1440)
            details = self._card(page).locator("[data-exam-details]")
            title = page.locator("#examInspectorTitle")
            self._open(page)
            expect(title).to_be_focused()
            expect(details).to_have_attribute("aria-expanded", "true")
            # Escape from inside it closes it, and the exam has the focus.
            page.keyboard.press("Escape")
            expect(page.locator("#examInspector")).to_be_hidden()
            expect(details).to_be_focused()
            expect(details).to_have_attribute("aria-expanded", "false")
            # Opened again, the close button does the same.
            page.keyboard.press("Enter")
            expect(title).to_be_focused()
            page.locator("#examInspectorClose").focus()
            page.keyboard.press("Enter")
            expect(page.locator("#examInspector")).to_be_hidden()
            expect(details).to_be_focused()
            page.context.close()

    def test_its_text_reads_at_4_5_to_1_in_light_and_dark(self) -> None:
        for theme in ("light", "dark"):
            for language in ("en", "ar"):
                where = f"{language} {theme}"
                page = self._page(language, 1440, theme=theme)
                self.move_through_the_panel(page, EXAM, DAYS[1], P2)
                self._open(page)
                # Everything it can say: the worse times, what holds the exam, why Move waits.
                page.locator("#examInspectorWorseSummary").click()
                expect(
                    page.locator("#examInspectorWorseList .et-time.is-clash").first
                ).to_be_visible()
                page.locator("#examInspectorPin").click()
                for part in (
                    "#examInspectorState",
                    "#examInspectorActionNote",
                    "#examInspectorShared .et-peer",
                    "#examInspectorRoomList > li",
                ):
                    expect(page.locator(part).first).to_be_visible()
                measured = page.evaluate(CONTRAST)
                self.assertGreater(len(measured), 40, f"{where}: {measured}")
                low = [
                    (name, ratio) for name, ratio in measured if ratio is None or ratio < READABLE
                ]
                self.assertEqual(low, [], where)
                page.context.close()
