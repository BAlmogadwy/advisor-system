"""The figures beside the page's views, and the panel that holds all of them, in Chromium.

The jsdom suite (tests/frontend/exam-health-strip.test.cjs) covers what the figures
and the overview of the periods say and do; this lays them out for real, at 1440 to
390 px, in English and Arabic, in the design's font and in a wide one (Verdana, as
CI's Linux fonts render). In the line under the page's bar a figure is whole or not
there at all: they leave in one order, none that still had its room, and come back with it; an
exam without a room never leaves. The line ends with the timetable's status, whole, which opens
the panel of all the figures. Below 1025 px the figures have a line of their own, which scrolls. In
the panel no day is cut short, no bar is too small to see, and a line breaks around a
day and its time, never inside them. Each shade of the overview is darker than the one
before (lighter in dark mode), and a day chosen there has its head brought into view,
with the keyboard on it. Nothing leaves the machine (tests/browser_isolation.py).
"""

from __future__ import annotations

import re

from tests.exam_page_browser_case import DAYS, ExamPageBrowserCase, expect
from tests.test_student_planner_browser import LETTERS_CAME

#: Each figure of the line: shown whole, dropped whole, or cut; and what stands at its end.
LINE = """() => {
  const box = node => node.getBoundingClientRect();
  const figs = document.getElementById('examHealthStrip'), line = box(figs), scrolls = getComputedStyle(figs).overflowX !== 'hidden';
  const status = document.querySelector('#examSummaryDetails > summary'), s = box(status);
  const shown = [], cut = [];
  for (const fig of figs.querySelectorAll('.et-fig')) {
    const f = box(fig);
    if (!f.width || (!scrolls && f.top >= line.bottom - 1)) continue;
    const whole = f.top >= line.top - 1 && f.bottom <= line.bottom + 1 && (scrolls || (f.left >= line.left - 1 && f.right <= line.right + 1))
      && [...fig.querySelectorAll('*')].every(part => box(part).width <= 1 || (box(part).left >= f.left - 1 && box(part).right <= f.right + 1));
    (whole ? shown : cut).push(fig.dataset.health);
  }
  const tabs = document.getElementById('examTabLine'), pads = getComputedStyle(tabs), whole = box(tabs), rtl = document.dir === 'rtl';
  const level = other => Math.min(s.bottom, other.bottom) - Math.max(s.top, other.top) > 1, beside = level(line);
  const inner = whole.width - parseFloat(pads.paddingLeft) - parseFloat(pads.paddingRight);
  return {
    shown, cut, scrolls, beside, longNames: [...figs.querySelectorAll('.et-fig-more')].filter(part => box(part).width > 1).length, meets: beside && Math.min(s.right, line.right) - Math.max(s.left, line.left) > 1,
    // A line of its own, and the room that leaves for a few figures beside it.
    alone: !beside && !level(box(document.querySelector('#examTabLine .ux-tabs'))), left: inner - s.width,
    short: !beside && innerWidth <= 768 ? 0 : Math.round(rtl ? s.left - parseFloat(pads.paddingLeft) - whole.left : whole.right - parseFloat(pads.paddingRight) - s.right),
    status: s.width > 40 && s.left >= -1 && s.right <= innerWidth + 1, one: box(status.querySelector('#kStatusPrimary')).height < 30,
    said: status.querySelector('#kStatusPrimary').scrollWidth <= status.querySelector('#kStatusPrimary').clientWidth,
    // On a phone the line under the views runs from edge to edge, above the figures and the status.
    under: innerWidth > 768 ? 0 : Math.round(whole.width - parseFloat(getComputedStyle(tabs, '::after').width)),
    page: document.documentElement.scrollWidth - innerWidth,
    main: document.getElementById('main-content').scrollWidth - document.getElementById('main-content').clientWidth,
  };
}"""
#: The same timetable with so many groups without a room, and so many rooms booked twice.
ROOMS = """([without, twice]) => {
  const rooms = _currentResultData.qa.rooms;
  rooms.unassigned_room_sections = Array(without).fill({});
  rooms.room_double_bookings = Array(twice).fill({});
  renderHealthStrip();
}"""
#: The panel of all the figures, open.
PANEL = """() => {
  const box = node => node.getBoundingClientRect();
  const inside = (inner, outer) => { const a = box(inner), b = box(outer); return a.left >= b.left - 1 && a.right <= b.right + 1; };
  // A text on two lines: a box of it starts more than half a box lower.
  const wraps = node => { const [first, ...rest] = node.getClientRects(); return rest.some(rect => rect.top - first.top > first.height / 2); };
  const panel = document.querySelector('.et-summary-panel'), overview = document.getElementById('examPeriodOverview');
  return {
    days: [...overview.querySelectorAll('button.et-overview-day')].map(node => node.dataset.overviewDay),
    cut: [...panel.querySelectorAll('.et-overview-day-name, .et-overview-day-number, .et-overview-week-label, .kpi *')]
      .filter(node => node.scrollWidth > node.clientWidth + 1 && node.clientWidth > 1 && getComputedStyle(node).display !== 'inline').map(node => node.className || node.textContent),
    outside: [...panel.querySelectorAll('*')].filter(node => box(node).width > 1 && !inside(node, panel)).map(node => node.id || node.className),
    dayParts: [...overview.querySelectorAll('.et-overview-day > *')].filter(node => !inside(node, node.parentElement)).map(node => node.textContent),
    bars: [...overview.querySelectorAll('.et-overview-day .et-heat')].filter(bar => box(bar).height < 8 || box(bar).width < 6).length,
    times: [...overview.querySelectorAll('#examPeriodBusiest b, #examPeriodQuietest b')].filter(wraps).map(node => node.textContent),
    sideways: panel.scrollWidth - panel.clientWidth, window: [box(panel).left >= 0, box(panel).right <= innerWidth],
  };
}"""
#: The overview's key: each shade's colour, lightest-meant first.
SHADES = """() => [...document.querySelectorAll('.et-overview-ramp .et-heat')]
  .map(bar => [getComputedStyle(bar).backgroundColor, getComputedStyle(bar).boxShadow])"""
#: The busiest and the quietest line squeezed to the width of their day and time, so that each must
#: break, and where it broke.
SQUEEZED = """() => ['examPeriodBusiest', 'examPeriodQuietest'].map(id => document.getElementById(id)).filter(line => !line.hidden).map(line => {
  const place = line.querySelector('b');
  line.style.cssText = `display: block; inline-size: ${Math.ceil(place.getBoundingClientRect().width)}px`;
  const [first, ...rest] = place.getClientRects();
  return { text: line.textContent, height: line.getBoundingClientRect().height, placeHeight: first.height,
           broke: rest.some(rect => rect.top - first.top > first.height / 2) };
})"""
#: Where a day's head is after the day was chosen in the overview: against what stands over the board
#: and the window's end.
REVEALED = """day => {
  const head = [...document.querySelectorAll('#schedGrid [data-board-day]')].find(node => node.dataset.boardDay === day);
  const b = head.getBoundingClientRect(), x = b.left + Math.min(20, b.width / 2), y = b.top + b.height / 2;
  const hit = document.elementFromPoint(getComputedStyle(head).direction === 'rtl' ? b.right - 12 : x, y);
  const table = head.closest('table').getBoundingClientRect();
  return {
    focused: document.activeElement === head, marked: head.classList.contains('et-day-target'), open: document.getElementById('examSummaryDetails').open,
    top: b.top, bottom: b.bottom, height: innerHeight, seen: Boolean(hit && head.contains(hit)), inBoard: b.left >= table.left - 1 && b.right <= table.right + 1,
  };
}"""
#: Where the phone agenda's day head is after a day tab is chosen, against the
#: window and the sticky strip of day tabs.
AGENDA_REVEALED = """day => {
  const grid = document.getElementById('schedGrid');
  const tab = [...grid.querySelectorAll('[data-agenda-day]')].find(node => node.dataset.agendaDay === day);
  const panel = [...grid.querySelectorAll('[data-agenda-panel]')].find(node => node.dataset.agendaPanel === day);
  const head = panel.querySelector('[data-board-day]');
  const strip = grid.querySelector('.et-agenda-days').getBoundingClientRect();
  const box = head.getBoundingClientRect();
  return {
    selected: tab.getAttribute('aria-selected'), shown: !panel.hidden,
    others: [...grid.querySelectorAll('[data-agenda-panel]')].filter(node => !node.hidden).length,
    top: box.top, bottom: box.bottom, left: box.left, right: box.right,
    strip: strip.bottom, height: innerHeight, width: innerWidth,
  };
}"""
ALL = ["courses", "clashes", "over-limit", "multi-day", "seats", "invigilators", "rooms"]
#: Who leaves a line without room for all, the first one first. Rooms stay while there are problems.
LEAVE = ["courses", "invigilators", "seats", "rooms", "multi-day", "over-limit"]
#: Is there no room for the figure that left last?
NO_ROOM_FOR = """key => {
  const line = document.getElementById('examHealthStrip'), figure = line.querySelector(`[data-health="${key}"]`);
  figure.classList.remove('is-out');
  const over = line.scrollHeight > line.clientHeight + 1;
  figure.classList.add('is-out');
  return over;
}"""
#: Two frames: what a resize observer had to do has been done.
TWO_FRAMES = "() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))"


def _luminance(colour: str) -> float:
    """WCAG relative luminance of an rgb()/rgba() colour."""
    channels = [float(part) for part in colour[colour.index("(") + 1 : -1].split(",")[:3]]

    def linear(value: float) -> float:
        value /= 255
        return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4

    red, green, blue = (linear(value) for value in channels)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


class ExamHealthStripBrowserTests(ExamPageBrowserCase):
    def _all_figures(self, page) -> None:
        page.locator("#examSummaryDetails > summary").click()
        expect(page.locator(".et-summary-panel")).to_be_visible()

    def _assert_whole_or_gone(self, page, where: str, *, problems: bool = False) -> list[str]:
        """Every figure whole or not there, gone in their order and only for want of room."""
        facts = page.evaluate(LINE)
        self.assertEqual(facts["cut"], [], where)
        self.assertTrue(facts["said"], f"{where}: the status is cut short")
        self.assertFalse(facts["meets"], f"{where}: {facts}")
        gone = [key for key in ALL if key not in facts["shown"]]
        order = [key for key in LEAVE if not (problems and key == "rooms")]
        self.assertCountEqual(gone, order[: len(gone)], where)
        if gone:
            # A long name has given its room first.
            self.assertEqual(facts["longNames"], 0, where)
            self.assertTrue(page.evaluate(NO_ROOM_FOR, order[len(gone) - 1]), f"{where}: {gone}")
        return facts["shown"]

    def test_a_figure_is_whole_or_gone_and_the_line_ends_with_the_status(self) -> None:
        for language in ("en", "ar"):
            for wide_font in (False, True):
                for width in (1440, 1152, 1025, 820, 601, 390, 320):
                    where = f"{language} {width}px{' Verdana' * wide_font}"
                    page = self.open_page(language, width, wide_font=wide_font)
                    facts = page.evaluate(LINE)
                    self.assertEqual(facts["cut"], [], where)
                    self.assertTrue(facts["status"], f"{where}: {facts}")
                    self.assertTrue(facts["one"], f"{where}: the status on two lines")
                    self.assertTrue(facts["said"], f"{where}: the status is cut short")
                    self.assertFalse(facts["meets"], f"{where}: {facts}")
                    self.assertEqual(facts["short"], 0, f"{where}: it ends before the line does")
                    self.assertEqual(facts["under"], 0, f"{where}: the line under the views")
                    # A line of its own only where it would leave no room for two figures.
                    self.assertFalse(facts["alone"] and facts["left"] >= 215, f"{where}: {facts}")
                    self.assertLessEqual(facts["page"], 0, f"{where}: the page scrolls sideways")
                    self.assertLessEqual(facts["main"], 0, f"{where}: the page scrolls sideways")
                    # A short word for it ends there too.
                    page.evaluate(
                        "() => { document.getElementById('kStatusPrimary').textContent = 'OK'; }"
                    )
                    page.evaluate(TWO_FRAMES)
                    facts = page.evaluate(LINE)
                    self.assertEqual(facts["short"], 0, f"{where}: a short status")
                    self.assertFalse(facts["alone"], f"{where}: a short status")
                    # The clashes first: they are there at every width.
                    self.assertIn("clashes", facts["shown"], where)
                    self.assertEqual(facts["scrolls"], width <= 1024, where)
                    if width <= 1024:
                        self.assertEqual(facts["shown"], ALL, where)
                    page.context.close()

    def test_figures_leave_a_full_line_in_their_order_and_an_exam_without_a_room_never(
        self,
    ) -> None:
        for language in ("en", "ar"):
            # The Arabic names are longer: there the line is full in a wider window too.
            for width in (1536,) * (language == "ar") + (1440, 1366, 1280, 1152):
                page = self.open_page(language, width)
                for without, twice in ((0, 0), (3, 0), (3, 2)):
                    where = f"{language} {width}px, {without} and {twice}"
                    page.evaluate(ROOMS, [without, twice])
                    shown = self._assert_whole_or_gone(page, where, problems=bool(without))
                    if not without and width >= 1440:
                        self.assertEqual(shown, ALL, where)
                page.context.close()

    def test_figures_leave_and_come_back_as_their_line_gets_narrower_and_wider(self) -> None:
        for language in ("en", "ar"):
            page = self.open_page(language, 1440)
            page.evaluate(ROOMS, [0, 0])
            self.assertEqual(page.evaluate(LINE)["shown"], ALL, language)
            # Wider letters that come after the page, in a line that is as wide as before.
            letters = page.add_style_tag(
                content="#examHealthStrip * { letter-spacing: 3px !important; }"
            )
            page.evaluate(LETTERS_CAME)
            fewer = self._assert_whole_or_gone(page, f"{language}, wider letters")
            self.assertLess(len(fewer), len(ALL), language)
            letters.evaluate("sheet => sheet.remove()")
            page.evaluate(LETTERS_CAME)
            self.assertEqual(page.evaluate(LINE)["shown"], ALL, language)
            # A smaller window, and a longer word for the status at the line's end.
            page.set_viewport_size({"width": 1100, "height": 900})
            page.evaluate(TWO_FRAMES)
            fewer = self._assert_whole_or_gone(page, f"{language} 1100px")
            self.assertLess(len(fewer), len(ALL), language)
            page.set_viewport_size({"width": 1440, "height": 900})
            page.evaluate(TWO_FRAMES)
            self.assertEqual(page.evaluate(LINE)["shown"], ALL, language)
            page.evaluate(
                "() => { document.getElementById('kStatusPrimary').textContent += ' and a few words more'; }"
            )
            page.evaluate(TWO_FRAMES)
            fewer = self._assert_whole_or_gone(page, f"{language}, a long status")
            self.assertLess(len(fewer), len(ALL), language)
            page.context.close()

    def test_the_panel_holds_every_day_and_cuts_nothing(self) -> None:
        for language in ("en", "ar"):
            for wide_font in (False, True):
                for width in (1440, 1025, 820, 601):
                    where = f"{language} {width}px{' Verdana' * wide_font}"
                    page = self.open_page(language, width, wide_font=wide_font)
                    self._all_figures(page)
                    facts = page.evaluate(PANEL)
                    self.assertEqual(facts["days"], DAYS, where)
                    for part in ("cut", "outside", "dayParts", "times"):
                        self.assertEqual(facts[part], [], f"{where}: {part}")
                    self.assertEqual(facts["bars"], 0, f"{where}: a bar too small to see")
                    self.assertLessEqual(facts["sideways"], 0, where)
                    self.assertEqual(facts["window"], [True, True], where)
                    page.context.close()

    def test_on_a_phone_the_panel_has_the_figures_and_no_overview(self) -> None:
        # The agenda's own strip of days shows how full each day is.
        for language in ("en", "ar"):
            page = self.open_page(language, 390, height=844, touch=True)
            self._all_figures(page)
            expect(page.locator("#examPeriodOverview")).to_be_hidden()
            expect(page.locator("#examSummaryCards .kpi").first).to_be_visible()
            facts = page.evaluate(PANEL)
            self.assertEqual([facts["cut"], facts["outside"]], [[], []], language)
            page.context.close()

    def test_each_shade_is_darker_than_the_one_before_and_lighter_in_dark_mode(self) -> None:
        for theme in ("light", "dark"):
            page = self.open_page("en", 1440, theme=theme)
            looks = page.evaluate(SHADES)
            shades = [_luminance(colour) for colour, _ in looks]
            self.assertEqual(len(shades), 6, theme)
            steps = list(zip(shades, shades[1:], strict=False))
            if theme == "light":
                self.assertTrue(all(after < before for before, after in steps), shades)
            else:
                self.assertTrue(all(after > before for before, after in steps), shades)
            # Neighbours tell apart; the first, nearly the surface itself, has an edge.
            ratios = [(max(a, b) + 0.05) / (min(a, b) + 0.05) for a, b in steps]
            self.assertTrue(all(ratio >= 1.1 for ratio in ratios), (theme, looks, ratios))
            self.assertNotEqual(looks[0][1], "none", theme)
            page.context.close()

    def test_a_busiest_or_quietest_line_breaks_before_its_period_never_inside_it(self) -> None:
        for language in ("en", "ar"):
            page = self.open_page(language, 820)
            self._all_figures(page)
            lines = page.evaluate(SQUEEZED)
            self.assertEqual(len(lines), 2, language)
            for line in lines:
                # Squeezed to the period's own width, the line has to break...
                self.assertGreater(line["height"], 1.5 * line["placeHeight"], (language, line))
                # ...and it breaks around the day and time, never inside them.
                self.assertFalse(line["broke"], (language, line))
            page.context.close()

    def test_choosing_a_day_closes_the_panel_and_brings_its_head_into_view(self) -> None:
        # Where the board scrolls by itself, where it scrolls with the page (a low window), and
        # on a tablet: a day early in the board comes back up, one of the last week comes down.
        for language in ("en", "ar"):
            for width, height in ((1440, 700), (1440, 520), (820, 700)):
                page = self.open_page(language, width, height=height)
                for day in ("W3-Tue", "W1-Mon", "W3-Sun"):
                    where = f"{language} {width}x{height} {day}"
                    self._all_figures(page)
                    page.locator(f'#examPeriodOverviewDays [data-overview-day="{day}"]').click()
                    facts = page.evaluate(REVEALED, day)
                    self.assertTrue(facts["focused"], where)
                    self.assertTrue(facts["marked"], where)
                    self.assertFalse(facts["open"], where)
                    self.assertTrue(facts["seen"], f"{where}: {facts}")
                    self.assertTrue(facts["inBoard"], f"{where}: {facts}")
                    self.assertLessEqual(facts["bottom"], facts["height"], f"{where}: {facts}")
                    # The mark is brief; focus stays.
                    head = page.locator(f'#schedGrid th[data-board-day="{day}"]')
                    expect(head).not_to_have_class(re.compile(r"\bet-day-target\b"), timeout=3000)
                    expect(head).to_be_focused()
                page.context.close()

    def test_on_a_phone_choosing_a_day_tab_shows_that_day_below_the_strip_of_days(self) -> None:
        # The agenda (600 px and less) has no period overview to select a day
        # in: its day tabs bring a day's head up under the sticky strip.
        for language in ("en", "ar"):
            page = self.open_page(language, 390, height=700)
            for day in ("W3-Tue", "W1-Mon", "W3-Sun"):
                where = f"{language} 390 {day}"
                # Scrolled down the page first, so the day has to come back up.
                page.evaluate("() => { document.getElementById('main-content').scrollTop += 300; }")
                page.locator(f'#schedGrid [data-agenda-day="{day}"]').click()
                facts = page.evaluate(AGENDA_REVEALED, day)
                self.assertEqual(facts["selected"], "true", where)
                self.assertTrue(facts["shown"], where)
                self.assertEqual(facts["others"], 1, f"{where}: one day at a time")
                self.assertGreaterEqual(facts["top"], facts["strip"] - 1, f"{where}: {facts}")
                self.assertLessEqual(facts["bottom"], facts["height"], f"{where}: {facts}")
                self.assertGreaterEqual(facts["left"], -1, f"{where}: {facts}")
                self.assertLessEqual(facts["right"], facts["width"] + 1, f"{where}: {facts}")
            page.context.close()
