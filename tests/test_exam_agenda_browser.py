"""The phone's day agenda in Chromium (docs/EXAM-TIMETABLE-UI.md, section 13).

At 600 px and narrower the board is one exam day at a time: a strip of day tabs (sticky at the top
of the scroller), then the chosen day's periods with their exams. The jsdom suite
(tests/frontend/exam-agenda.test.cjs) covers what is drawn; this lays it out for real: at 390 and
360 px, in English and Arabic, light and dark, in the design's font and in a wide one (Verdana, as
CI's Linux fonts render), on a touch screen. The page never scrolls sideways (the strip does, and
only it), no text spills out of its exam's row, the last day's tab comes fully into the strip, the
strip sticks, every touch target is 44 px, texts read at 4.5:1, a tap opens the panel at once as a
sheet, a move made in the panel shows its destination day, turning the phone keeps the day, a mouse
at 560 px opens an exam at a press and drags nothing, the arrow keys step through the tabs (mirrored
in Arabic), what the keyboard brings into view (in the day or among the exams not placed, and a row
given the focus) stops below the strip, a taller strip too, and Find gives the keyboard to an exam
of another day.
"""

from __future__ import annotations

from core.models import ExamTimetableRun
from tests.exam_page_browser_case import DAYS, P1, ExamPageBrowserCase, expect
from tests.exam_student_export_fixture import save_payload, saved_payload
from tests.test_design_contrast_browser import MEASURE

#: The agenda against the window: what is drawn, what scrolls sideways (the
#: strip, and anything else that is an overflow container), every text of a
#: shown card that is not inside it, and every code cut short.
LAYOUT = """() => {
  const grid = document.getElementById('schedGrid');
  const main = document.getElementById('main-content');
  const box = node => node.getBoundingClientRect();
  const strip = grid.querySelector('.et-agenda-days');
  const panel = grid.querySelector('.et-agenda-day:not([hidden])');
  const cards = [...panel.querySelectorAll('.et-course')];
  const scrollers = [...grid.querySelectorAll('*')].filter(node => {
    const overflow = getComputedStyle(node).overflowX;
    return (overflow === 'auto' || overflow === 'scroll') && node.scrollWidth > node.clientWidth + 1;
  }).map(node => node.className || node.id || node.tagName);
  return {
    agenda: grid.classList.contains('et-agenda'),
    tables: grid.querySelectorAll('table').length,
    tabs: grid.querySelectorAll('.et-agenda-tab').length,
    panels: grid.querySelectorAll('.et-agenda-day:not([hidden])').length,
    cards: cards.length,
    page: document.documentElement.scrollWidth - window.innerWidth,
    main: main.scrollWidth - main.clientWidth,
    grid: grid.scrollWidth - grid.clientWidth,
    scrollers,
    stripOverflow: strip.scrollWidth - strip.clientWidth,
    rtl: getComputedStyle(strip).direction === 'rtl',
    spills: cards.flatMap(card => [...card.querySelectorAll('*')]
      .filter(node => box(node).width > 0 && getComputedStyle(node).position !== 'absolute'
        && (box(node).left < box(card).left - 1 || box(node).right > box(card).right + 1
            || box(node).top < box(card).top - 1 || box(node).bottom > box(card).bottom + 1))
      .map(node => `${card.dataset.course}: ${node.className || node.tagName}`)),
    codeSpills: cards.flatMap(card => [...card.querySelectorAll('.et-course-code')]
      .filter(code => code.scrollWidth > code.clientWidth + 1).map(code => code.textContent)),
    cardsOutside: cards.filter(card => box(card).left < -1 || box(card).right > innerWidth + 1).map(card => card.dataset.course),
  };
}"""
#: Chooses the last day and says where its tab sits against the strip's box.
LAST_TAB = """() => {
  const grid = document.getElementById('schedGrid');
  const tabs = [...grid.querySelectorAll('.et-agenda-tab')];
  tabs[tabs.length - 1].click();
  const strip = grid.querySelector('.et-agenda-days');
  const tab = grid.querySelector('.et-agenda-tab[aria-selected="true"]');
  const a = tab.getBoundingClientRect(), b = strip.getBoundingClientRect();
  return { day: tab.dataset.agendaDay, last: tab === tabs[tabs.length - 1],
           left: a.left - b.left, right: b.right - a.right, scrollLeft: strip.scrollLeft,
           panel: grid.querySelector('.et-agenda-day:not([hidden])').dataset.agendaPanel };
}"""
#: The sizes a thumb needs: the tabs, the period locks and the cards of the shown day.
TARGETS = """() => {
  const grid = document.getElementById('schedGrid');
  const size = node => { const r = node.getBoundingClientRect(); return [Math.round(r.width), Math.round(r.height)]; };
  const panel = grid.querySelector('.et-agenda-day:not([hidden])');
  return {
    tabs: [...grid.querySelectorAll('.et-agenda-tab')].map(size),
    locks: [...panel.querySelectorAll('.et-agenda-period .et-lock-period')].map(size),
    cards: [...panel.querySelectorAll('.et-course')].map(size),
    coarse: matchMedia('(pointer: coarse)').matches,
  };
}"""
#: Pads the shown day so it is taller than the window, scrolls <main> into
#: the day, and says where the strip is against the scroller's top and
#: what is on top at the strip's centre.
STICKY = """() => {
  const main = document.getElementById('main-content');
  const grid = document.getElementById('schedGrid');
  const panel = grid.querySelector('.et-agenda-day:not([hidden])');
  const filler = panel.appendChild(document.createElement('div'));
  filler.style.height = '2400px';
  const strip = grid.querySelector('.et-agenda-days');
  // Scrolled so the day's first card is passing under the strip.
  const card = panel.querySelector('.et-course');
  main.scrollTop += card.getBoundingClientRect().top - main.getBoundingClientRect().top - 20;
  const box = strip.getBoundingClientRect();
  const hit = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2);
  const out = { scrolled: main.scrollTop, offset: box.top - main.getBoundingClientRect().top,
                onTop: Boolean(hit && strip.contains(hit)), hit: hit && (hit.className || hit.tagName) };
  filler.remove();
  return out;
}"""
#: Where a card is: [day, period], and the day the agenda shows.
PLACE = """code => {
  const card = [...document.querySelectorAll('#schedGrid .et-course')].find(item => item.dataset.course === code);
  const section = card.closest('.et-agenda-period');
  return [section.dataset.day, section.dataset.period];
}"""
SELECTED = """() => {
  const tab = document.querySelector('#schedGrid .et-agenda-tab[aria-selected="true"]');
  const panel = document.querySelector('#schedGrid .et-agenda-day:not([hidden])');
  return [tab && tab.dataset.agendaDay, panel && panel.dataset.agendaPanel];
}"""
#: Where the sheet is, against the window.
SHEET = """() => {
  const panel = document.getElementById('examInspector');
  const box = panel.getBoundingClientRect();
  const hit = document.elementFromPoint(box.left + box.width / 2, box.top + 40);
  return { shown: !panel.hidden && box.width > 0, left: box.left, right: box.right, top: box.top,
           bottom: box.bottom, window: [innerWidth, innerHeight], onTop: Boolean(hit && panel.contains(hit)) };
}"""
#: How far over the window's end the shown day's last period ends once the page is scrolled out.
END = """() => {
  const main = document.getElementById('main-content');
  main.scrollTop = main.scrollHeight;
  const periods = [...document.querySelectorAll('#schedGrid .et-agenda-day:not([hidden]) .et-agenda-period')];
  return { scrollable: main.scrollHeight > main.clientHeight, room: innerHeight - periods.at(-1).getBoundingClientRect().bottom };
}"""
#: Where the strip's selected tab sits against its box.
TAB_IN_STRIP = """() => {
  const strip = document.querySelector('#schedGrid .et-agenda-days');
  const tab = strip.querySelector('[aria-selected="true"]');
  const a = tab.getBoundingClientRect(), b = strip.getBoundingClientRect();
  return { day: tab.dataset.agendaDay, left: a.left - b.left, right: b.right - a.right,
           focused: document.activeElement === tab };
}"""
#: Where the keyboard's focus is against the strip: inside the shown day, below
#: the strip, and on top at its centre.
FOCUS_BELOW_STRIP = """() => {
  const focused = document.activeElement;
  const strip = document.querySelector('#schedGrid .et-agenda-days').getBoundingClientRect();
  const box = focused.getBoundingClientRect();
  const hit = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2);
  return { inDay: Boolean(focused.closest('.et-agenda-day:not([hidden])')),
           notPlaced: Boolean(focused.closest('.et-unplaced')),
           what: focused.className || focused.tagName, course: focused.dataset.course || null,
           top: box.top, bottom: box.bottom, stripBottom: strip.bottom, window: innerHeight,
           onTop: Boolean(hit && focused.contains(hit)), hit: hit && (hit.className || hit.tagName) };
}"""
#: Scrolls <main> so that what `selector` names sits 35 px from the window's top,
#: under the stuck strip (the page is made long enough to scroll that far). With
#: `focusNext`, gives the keyboard (without a scroll) to what the keyboard reaches
#: after it, so that Shift+Tab goes back to it.
UNDER_THE_STRIP = """({ selector, focusNext }) => {
  const main = document.getElementById('main-content');
  const grid = document.getElementById('schedGrid');
  const target = grid.querySelector(selector);
  grid.appendChild(document.createElement('div')).style.height = '900px';
  main.scrollTop += target.getBoundingClientRect().top - main.getBoundingClientRect().top - 35;
  if (focusNext) {
    const tabbable = [...grid.querySelectorAll('button, a[href], [tabindex]')]
      .filter(node => node.tabIndex >= 0 && !node.disabled && node.getClientRects().length);
    tabbable[tabbable.indexOf(target) + 1].focus({ preventScroll: true });
  }
  const strip = grid.querySelector('.et-agenda-days').getBoundingClientRect();
  return { targetTop: target.getBoundingClientRect().top, stripTop: strip.top, stripBottom: strip.bottom };
}"""
#: The shown day's lock, in its head.
DAY_LOCK = "#schedGrid .et-agenda-day:not([hidden]) .et-agenda-head [data-lock-day]"
#: The shown day with 54 invigilators, and each part of its head: its words, and whether they are
#: whole, in the head and clear of its lock.
DAY_HEAD = """() => {
  const data = _currentResultData;
  data.qa.rooms.invigilators_per_day['W1-Sun'] = { M: 24, F: 30, total: 54 };
  renderScheduleGrid(data.schedule, data.slots);
  const box = node => node.getBoundingClientRect();
  const head = document.querySelector('#schedGrid .et-agenda-day:not([hidden]) .et-agenda-head');
  const own = box(head), lock = box(head.querySelector('[data-lock-day]'));
  return ['.et-agenda-title', '.et-agenda-week', '.et-week-day-facts', '.et-day-invigilators > span[aria-hidden]'].map(name => {
    const part = head.querySelector(name), a = box(part);
    return { said: part.innerText.trim(), whole: part.scrollWidth <= part.clientWidth + 1 && a.width > 1 && a.left >= own.left - 1 && a.right <= own.right + 1 && a.top >= own.top - 1 && a.bottom <= own.bottom + 1,
      clear: Math.min(a.right, lock.right) - Math.max(a.left, lock.left) <= 1 || Math.min(a.bottom, lock.bottom) - Math.max(a.top, lock.top) <= 1 };
  });
}"""
#: Two frames: what a resize observer had to do has been done.
TWO_FRAMES = "() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))"
#: The texts of the agenda, by kind, each with how many of it there should be
#: (None: at least one), measured at its worst contrast.
TEXTS = {
    ".et-agenda-tab-name": None,
    ".et-agenda-tab-number": None,
    ".et-agenda-day:not([hidden]) .et-agenda-title": 1,
    ".et-agenda-day:not([hidden]) .et-agenda-week": 1,
    ".et-agenda-day:not([hidden]) .et-agenda-head .et-week-day-facts": 1,
    ".et-agenda-day:not([hidden]) .et-agenda-head .et-day-invigilators > [aria-hidden]": 1,
    ".et-agenda-day:not([hidden]) .et-agenda-period-title .et-period-start": 2,
    ".et-agenda-day:not([hidden]) .et-agenda-period-title .et-period-end": 2,
    ".et-agenda-day:not([hidden]) .et-agenda-period-facts": 2,
    ".et-agenda-day:not([hidden]) .et-course-code": None,
    ".et-agenda-day:not([hidden]) .et-course-name": None,
    ".et-agenda-day:not([hidden]) .et-roster-link > span": None,
}
CONTRAST = (
    "(selectors) => {"
    + MEASURE
    + """
return Object.fromEntries(selectors.map(selector => [selector,
  [...document.querySelectorAll('#schedGrid ' + selector)].filter(node => shown(node) && ownText(node))
    .map(node => [label(node), contrastOf(node)])]));
}"""
)


class ExamAgendaBrowserTests(ExamPageBrowserCase):
    def _page(self, language: str, width: int, *, touch: bool = True, height: int = 844, **look):
        page = self.open_page(language, width, touch=touch, height=height, **look)
        expect(
            page.locator("#schedGrid .et-agenda-day:not([hidden]) .et-course").first
        ).to_be_visible()
        return page

    def _tab(self, page, day: str):
        return page.locator(f'#schedGrid .et-agenda-tab[data-agenda-day="{day}"]')

    def _tap_card(self, page, code: str) -> None:
        """A tap on an exam's row, as a thumb does it."""
        card = page.locator(
            f'#schedGrid .et-agenda-day:not([hidden]) .et-course[data-course="{code}"]'
        )
        card.scroll_into_view_if_needed()
        box = card.bounding_box()
        page.touchscreen.tap(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)

    def test_the_agenda_fits_the_window_and_only_the_strip_scrolls_sideways(self) -> None:
        # Both themes in the design's font; the wide font once (a theme moves no box).
        looks = [("light", False), ("dark", False), ("light", True)]
        for language in ("en", "ar"):
            for theme, wide_font in looks:
                for width in (390, 360):
                    where = f"{language} {theme} {width}px{' wide font' if wide_font else ''}"
                    page = self._page(language, width, theme=theme, wide_font=wide_font)
                    font = page.evaluate(
                        "getComputedStyle(document.querySelector('#schedGrid .et-course-code')).fontFamily"
                    )
                    self.assertEqual(font.startswith("Verdana"), wide_font, f"{where}: {font}")
                    facts = page.evaluate(LAYOUT)
                    self.assertTrue(facts["agenda"], where)
                    self.assertEqual(facts["tables"], 0, where)
                    self.assertEqual(facts["tabs"], len(DAYS), where)
                    self.assertEqual(facts["panels"], 1, where)
                    self.assertGreaterEqual(facts["cards"], 1, where)
                    self.assertEqual(facts["rtl"], language == "ar", where)
                    # The page, <main> and the board stay put; the strip (15 tabs) is the one scroller.
                    self.assertLessEqual(facts["page"], 0, f"{where}: the page scrolls sideways")
                    self.assertLessEqual(facts["main"], 0, f"{where}: main scrolls sideways")
                    self.assertLessEqual(facts["grid"], 0, f"{where}: the board scrolls sideways")
                    self.assertGreater(facts["stripOverflow"], 0, f"{where}: the strip fits")
                    self.assertEqual(
                        facts["scrollers"], ["et-agenda-days"], f"{where}: {facts['scrollers']}"
                    )
                    self.assertEqual(facts["spills"], [], where)
                    self.assertEqual(facts["codeSpills"], [], where)
                    self.assertEqual(facts["cardsOutside"], [], where)
                    # The last day, chosen: its tab comes fully into the strip, its panel shows.
                    last = page.evaluate(LAST_TAB)
                    self.assertTrue(last["last"], where)
                    self.assertEqual(last["panel"], DAYS[-1], where)
                    self.assertGreaterEqual(last["left"], -1, f"{where}: {last}")
                    self.assertGreaterEqual(last["right"], -1, f"{where}: {last}")
                    # The strip moved: in Arabic its scrollLeft runs negative.
                    self.assertNotEqual(last["scrollLeft"], 0, where)
                    self.assertEqual(last["scrollLeft"] < 0, language == "ar", f"{where}: {last}")
                    after = page.evaluate(LAYOUT)
                    self.assertLessEqual(after["page"], 0, where)
                    self.assertEqual(after["spills"], [], where)
                    page.context.close()

    def test_the_days_head_says_its_exams_seats_and_invigilators_in_whole_words(self) -> None:
        for language, staff in (("en", "54 invigilators"), ("ar", "54 مراقباً")):
            for wide_font in (False, True):
                for width in (390, 320):
                    where = f"{language} {width}px{' Verdana' * wide_font}"
                    page = self._page(language, width, wide_font=wide_font)
                    parts = page.evaluate(DAY_HEAD)
                    self.assertEqual(parts[-1]["said"], staff, where)
                    for part in parts:
                        self.assertTrue(part["whole"] and part["clear"], f"{where}: {part}")
                    page.context.close()

    def test_the_strip_sticks_to_the_top_of_the_scroller_and_stays_on_top(self) -> None:
        for language in ("en", "ar"):
            for height in (844, 520):
                where = f"{language} {height}px high"
                page = self._page(language, 390, height=height)
                facts = page.evaluate(STICKY)
                self.assertGreater(facts["scrolled"], 100, f"{where}: {facts}")
                self.assertLess(abs(facts["offset"]), 1, f"{where}: not at the top: {facts}")
                self.assertTrue(facts["onTop"], f"{where}: {facts}")
                page.context.close()

    def test_touch_targets_are_44_px(self) -> None:
        for language in ("en", "ar"):
            page = self._page(language, 360)
            facts = page.evaluate(TARGETS)
            self.assertTrue(facts["coarse"], language)
            self.assertEqual(len(facts["tabs"]), len(DAYS), language)
            self.assertEqual(len(facts["locks"]), 2, language)
            for name, sizes in (("tabs", facts["tabs"]), ("locks", facts["locks"])):
                for width, height in sizes:
                    self.assertGreaterEqual(width, 44, f"{language} {name}: {sizes}")
                    self.assertGreaterEqual(height, 44, f"{language} {name}: {sizes}")
            self.assertGreaterEqual(len(facts["cards"]), 2, language)
            for _width, height in facts["cards"]:
                self.assertGreaterEqual(height, 44, f"{language} cards: {facts['cards']}")
            page.context.close()

    def test_the_agenda_reads_at_4_5_to_1_in_light_and_dark(self) -> None:
        for theme in ("light", "dark"):
            for language in ("en", "ar"):
                where = f"{language} {theme}"
                page = self._page(language, 390, theme=theme)
                measured = page.evaluate(CONTRAST, list(TEXTS))
                for selector, count in TEXTS.items():
                    found = measured[selector]
                    if count is None:
                        self.assertGreater(len(found), 0, f"{where}: {selector}")
                    else:
                        self.assertEqual(len(found), count, f"{where}: {selector} {found}")
                    low = [(name, ratio) for name, ratio in found if ratio is None or ratio < 4.5]
                    self.assertEqual(low, [], f"{where}: {selector}")
                page.context.close()

    def test_a_tap_opens_the_panel_at_once_as_a_sheet_and_closing_returns_to_its_exam(self) -> None:
        for language in ("en", "ar"):
            for close_with in ("Escape", "Close"):
                where = f"{language} {close_with}"
                page = self._page(language, 390)
                self._tap_card(page, "MATH101")
                # No 500 ms wait for a second tap: it is there well before that.
                page.wait_for_function(
                    "() => !document.getElementById('examInspector').hidden", timeout=250
                )
                page.wait_for_function(
                    "() => document.getElementById('examInspector').getAnimations().length === 0"
                )
                sheet = page.evaluate(SHEET)
                self.assertTrue(sheet["shown"], where)
                self.assertLessEqual(sheet["left"], 1, f"{where}: {sheet}")
                self.assertGreaterEqual(sheet["right"], sheet["window"][0] - 1, f"{where}: {sheet}")
                self.assertTrue(sheet["onTop"], f"{where}: {sheet}")
                expect(page.locator("#examInspectorCode")).to_have_text("MATH101")
                self.assertEqual(page.evaluate(SELECTED), ["W1-Sun", "W1-Sun"], where)
                if close_with == "Escape":
                    page.keyboard.press("Escape")
                else:
                    page.locator("#examInspectorClose").click()
                expect(page.locator("#examInspector")).to_be_hidden()
                focused = page.evaluate(
                    """() => { const node = document.activeElement;
                      return [node.matches('[data-exam-details]'), node.closest('.et-course') && node.closest('.et-course').dataset.course]; }"""
                )
                self.assertEqual(
                    focused, [True, "MATH101"], f"{where}: focus did not return to the exam"
                )
                page.context.close()

    def test_a_move_through_the_panel_shows_its_destination_day(self) -> None:
        for language in ("en", "ar"):
            page = self._page(language, 390, height=640)
            # CS101 sits on W1-Mon: choose that day first.
            self._tab(page, "W1-Mon").click()
            self.assertEqual(page.evaluate(SELECTED), ["W1-Mon", "W1-Mon"], language)
            self._tap_card(page, "CS101")
            expect(page.locator("#examInspector")).to_be_visible()
            page.locator("#examInspectorMove").click()
            expect(page.locator("#examMoveDialog")).to_be_visible()
            page.locator("#examMoveDay").select_option("W2-Tue")
            page.locator("#examMovePeriod").select_option(P1)
            page.locator("#confirmExamMove").click()
            expect(page.locator("#examChangesTray")).to_be_visible()
            # The agenda follows the card to its day, in the period chosen.
            self.assertEqual(page.evaluate(SELECTED), ["W2-Tue", "W2-Tue"], language)
            self.assertEqual(page.evaluate(PLACE, "CS101"), ["W2-Tue", P1], language)
            expect(
                page.locator(
                    '#schedGrid .et-agenda-day:not([hidden]) .et-course[data-course="CS101"]'
                )
            ).to_be_visible()
            # At the page's end the day's last period is clear of "Back to top".
            expect(page.locator("#examInspector")).to_be_visible()
            page.locator("#examInspectorClose").click()
            end = page.evaluate(END)
            self.assertTrue(end["scrollable"], f"{language}: {end}")
            self.assertGreaterEqual(end["room"], 60, f"{language}: {end}")
            page.context.close()

    def test_turning_the_phone_keeps_the_day(self) -> None:
        for language in ("en", "ar"):
            page = self._page(language, 390, height=844)
            # The agenda's day, chosen: the board it turns into opens there.
            self._tab(page, "W3-Wed").click()
            self.assertEqual(page.evaluate(SELECTED), ["W3-Wed", "W3-Wed"], language)
            # The page has seen the day in the window (it reads it from an observer).
            page.wait_for_function(
                "() => [..._boardCellsInView].some(cell => cell.dataset.day === 'W3-Wed')"
            )
            page.set_viewport_size({"width": 844, "height": 390})
            expect(page.locator("#schedGrid .et-week-grid").first).to_be_visible()
            self.assertEqual(page.locator("#schedGrid.et-agenda").count(), 0, language)
            self.assertEqual(page.locator("#schedGrid .et-agenda-days").count(), 0, language)
            page.wait_for_function(
                """() => { const box = document.querySelector('#schedGrid td[data-day="W3-Wed"]')?.getBoundingClientRect();
                  return Boolean(box) && box.bottom > 0 && box.top < innerHeight && box.right > 0 && box.left < innerWidth; }""",
                timeout=3000,
            )
            # The board is scrolled up to week 1: turned back, the agenda shows the first day then
            # in the window, not the old one.
            page.evaluate(
                "document.querySelector('#schedGrid [data-week=\"1\"]').scrollIntoView({ block: 'start' })"
            )
            page.wait_for_function(
                "() => [..._boardCellsInView].some(cell => cell.dataset.day === 'W1-Sun')"
            )
            page.set_viewport_size({"width": 390, "height": 844})
            expect(page.locator("#schedGrid.et-agenda")).to_have_count(1)
            self.assertEqual(page.evaluate(SELECTED), ["W1-Sun", "W1-Sun"], language)
            self.assertEqual(page.locator("#schedGrid table").count(), 0, language)
            page.context.close()

    def test_a_mouse_at_560_px_opens_an_exam_at_a_press_and_drags_nothing(self) -> None:
        for language in ("en", "ar"):
            page = self._page(language, 560, touch=False, height=800)
            self.assertTrue(
                page.evaluate("matchMedia('(hover: hover) and (pointer: fine)').matches")
            )
            cards = page.locator("#schedGrid .et-agenda-day:not([hidden]) .et-course")
            self.assertGreaterEqual(cards.count(), 2, language)
            for index in range(cards.count()):
                self.assertEqual(cards.nth(index).get_attribute("draggable"), "false", language)
            code = cards.first.get_attribute("data-course")
            # A press opens the panel; no wait for a double click.
            cards.first.click(position={"x": 30, "y": 14})
            page.wait_for_function(
                "() => !document.getElementById('examInspector').hidden", timeout=250
            )
            expect(page.locator("#examInspectorCode")).to_have_text(code)
            page.context.close()

    def test_what_the_keyboard_reaches_in_the_day_stops_below_the_strip(self) -> None:
        # Scrolled into the day, its lock lies under the stuck strip. Shift+Tab
        # back to it brings it into view below the strip, not under it (WCAG
        # 2.4.11): a browser scrolls only what it finds out of view.
        for language in ("en", "ar"):
            # A short window: a phone with its keyboard up.
            page = self._page(language, 390, touch=False, height=480)
            before = page.evaluate(UNDER_THE_STRIP, {"selector": DAY_LOCK, "focusNext": True})
            # The lock starts under the strip, which is stuck at the window's top.
            self.assertLess(abs(before["stripTop"]), 1, f"{language}: {before}")
            self.assertLess(before["targetTop"], before["stripBottom"], f"{language}: {before}")
            page.keyboard.press("Shift+Tab")
            facts = page.evaluate(FOCUS_BELOW_STRIP)
            self.assertEqual(facts["what"].split()[0], "et-lock-toggle", f"{language}: {facts}")
            self.assertTrue(facts["inDay"], f"{language}: {facts}")
            self.assertGreaterEqual(facts["top"], facts["stripBottom"], f"{language}: {facts}")
            self.assertLessEqual(facts["bottom"], facts["window"], f"{language}: {facts}")
            self.assertTrue(facts["onTop"], f"{language}: {facts}")
            page.context.close()

    def test_a_taller_strip_still_has_the_keyboard_stop_below_it(self) -> None:
        # Larger text makes the strip taller (here, padding does): its height is
        # measured again, so what the keyboard brings into view clears it still.
        for language in ("en", "ar"):
            page = self._page(language, 390, touch=False, height=480)
            height = page.evaluate(
                "() => document.querySelector('#schedGrid .et-agenda-days').offsetHeight"
            )
            page.add_style_tag(
                content="main.exam-builder-page .et-agenda-days { padding-block-end: 64px; }"
            )
            page.evaluate(TWO_FRAMES)
            before = page.evaluate(UNDER_THE_STRIP, {"selector": DAY_LOCK, "focusNext": True})
            self.assertGreaterEqual(
                before["stripBottom"] - before["stripTop"], height + 40, f"{language}: {before}"
            )
            self.assertLess(before["targetTop"], before["stripBottom"], f"{language}: {before}")
            page.keyboard.press("Shift+Tab")
            facts = page.evaluate(FOCUS_BELOW_STRIP)
            self.assertEqual(facts["what"].split()[0], "et-lock-toggle", f"{language}: {facts}")
            self.assertGreaterEqual(facts["top"], facts["stripBottom"], f"{language}: {facts}")
            self.assertTrue(facts["onTop"], f"{language}: {facts}")
            page.context.close()

    def test_a_card_given_the_focus_comes_into_view_below_the_strip(self) -> None:
        # A card takes the focus from the page's script or from a screen reader,
        # never from Tab: brought into view by it, it stops below the strip too.
        card = "#schedGrid .et-agenda-day:not([hidden]) .et-course"
        for language in ("en", "ar"):
            page = self._page(language, 390, touch=False, height=480)
            code = page.evaluate(
                "selector => document.querySelector(selector).dataset.course", card
            )
            before = page.evaluate(UNDER_THE_STRIP, {"selector": card, "focusNext": False})
            self.assertLess(abs(before["stripTop"]), 1, f"{language}: {before}")
            self.assertLess(before["targetTop"], before["stripBottom"], f"{language}: {before}")
            page.evaluate("selector => document.querySelector(selector).focus()", card)
            facts = page.evaluate(FOCUS_BELOW_STRIP)
            self.assertEqual(facts["course"], code, f"{language}: {facts}")
            self.assertTrue(facts["inDay"], f"{language}: {facts}")
            self.assertGreaterEqual(facts["top"], facts["stripBottom"], f"{language}: {facts}")
            self.assertTrue(facts["onTop"], f"{language}: {facts}")
            page.context.close()

    def _not_placed(self, *codes: str) -> None:
        """Saves the run with `codes` among the exams the build could not place."""
        run = ExamTimetableRun.objects.get(pk=self.run_id)
        payload = saved_payload(run)
        slot = len(payload["slots"])
        for entry in payload["schedule"]:
            if entry["course_code"] in codes:
                entry.update(day="OVERFLOW", period=f"Extra-{slot}", slot_index=slot, rooms=[])
                slot += 1
        save_payload(run, payload)

    def test_what_the_keyboard_reaches_among_exams_not_placed_stops_below_the_strip(
        self,
    ) -> None:
        # Exams the build could not place wait after the day, where the strip
        # still sticks: Shift+Tab back to the first one brings it in below the
        # strip.
        self._not_placed("IS201", "CS101", "PHYS103 (1)", "PHYS103 (2)")
        details = "#schedGrid .et-unplaced .et-course [data-exam-details]"
        for language in ("en", "ar"):
            page = self._page(language, 390, touch=False, height=480)
            before = page.evaluate(UNDER_THE_STRIP, {"selector": details, "focusNext": True})
            self.assertLess(abs(before["stripTop"]), 1, f"{language}: {before}")
            self.assertLess(before["targetTop"], before["stripBottom"], f"{language}: {before}")
            page.keyboard.press("Shift+Tab")
            facts = page.evaluate(FOCUS_BELOW_STRIP)
            self.assertEqual(facts["what"].split()[0], "et-open", f"{language}: {facts}")
            self.assertTrue(facts["notPlaced"], f"{language}: {facts}")
            self.assertGreaterEqual(facts["top"], facts["stripBottom"], f"{language}: {facts}")
            self.assertLessEqual(facts["bottom"], facts["window"], f"{language}: {facts}")
            self.assertTrue(facts["onTop"], f"{language}: {facts}")
            page.context.close()

    def test_find_shows_an_exam_of_another_day_and_gives_it_the_keyboard(self) -> None:
        # The day comes first: an exam in a hidden day cannot take the keyboard.
        for language in ("en", "ar"):
            page = self._page(language, 390)
            self.assertEqual(page.evaluate(SELECTED), ["W1-Sun", "W1-Sun"], language)
            identity = page.evaluate(
                "() => _currentResultData.schedule"
                ".find(entry => entry.course_code === 'PHYS103 (1)').course_identity"
            )
            page.evaluate("identity => findExamInTimetable(identity)", identity)
            self.assertEqual(page.evaluate(SELECTED), ["W2-Wed", "W2-Wed"], language)
            facts = page.evaluate(FOCUS_BELOW_STRIP)
            self.assertEqual(facts["course"], "PHYS103 (1)", f"{language}: {facts}")
            self.assertTrue(facts["inDay"], f"{language}: {facts}")
            self.assertGreaterEqual(facts["top"], facts["stripBottom"], f"{language}: {facts}")
            self.assertTrue(facts["onTop"], f"{language}: {facts}")
            page.context.close()

    def test_the_arrows_home_and_end_step_through_the_tabs_mirrored_in_arabic(self) -> None:
        for language in ("en", "ar"):
            page = self._page(language, 390)
            # From the middle, so no step wraps.
            self._tab(page, DAYS[5]).click()
            self._tab(page, DAYS[5]).focus()
            forward = "ArrowLeft" if language == "ar" else "ArrowRight"
            back = "ArrowRight" if language == "ar" else "ArrowLeft"
            page.keyboard.press(forward)
            self.assertEqual(page.evaluate(SELECTED), [DAYS[6], DAYS[6]], language)
            self.assertTrue(page.evaluate(TAB_IN_STRIP)["focused"], language)
            page.keyboard.press(forward)
            self.assertEqual(page.evaluate(SELECTED)[0], DAYS[7], language)
            page.keyboard.press(back)
            page.keyboard.press(back)
            self.assertEqual(page.evaluate(SELECTED)[0], DAYS[5], language)
            page.keyboard.press("End")
            end = page.evaluate(TAB_IN_STRIP)
            self.assertEqual(end["day"], DAYS[-1], language)
            self.assertTrue(end["focused"], language)
            self.assertGreaterEqual(end["left"], -1, f"{language}: {end}")
            self.assertGreaterEqual(end["right"], -1, f"{language}: {end}")
            self.assertEqual(page.evaluate(SELECTED), [DAYS[-1], DAYS[-1]], language)
            page.keyboard.press("Home")
            home = page.evaluate(TAB_IN_STRIP)
            self.assertEqual(home["day"], DAYS[0], language)
            self.assertGreaterEqual(home["left"], -1, f"{language}: {home}")
            self.assertGreaterEqual(home["right"], -1, f"{language}: {home}")
            self.assertEqual(page.evaluate(SELECTED), [DAYS[0], DAYS[0]], language)
            page.context.close()
