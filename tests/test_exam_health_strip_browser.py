"""The health strip and the period overview in Chromium (docs/EXAM-TIMETABLE-UI.md, stage 3).

The jsdom suite (tests/frontend/exam-health-strip.test.cjs) covers what the
strip and the overview say and do; this lays them out for real. At 1440, 1152,
768 and 390 px, in English and Arabic, light and dark, in the design's font and
in a wide one (Verdana, as CI's Linux fonts render): the strip is one row of
eight cells while it has the room and folds to four columns, then two, by its
own width (Arabic, set larger, folds sooner); nothing spills out of a cell; no
day name or number in the overview is cut short; the page never scrolls
sideways; and the day heads' invigilator counts stay inside their heads. Each
shade of the overview is darker than the one before (lighter in dark mode),
and selecting a day brings its head into view below the sticky toolbar, clear
of the period column. Nothing leaves the machine (tests/browser_isolation.py).
"""

from __future__ import annotations

import os
import re

# Playwright's synchronous API runs through a greenlet; fixture creation is
# synchronous ORM work while Django serves the page on its own thread.
os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "1")

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.core.cache import cache
from django.test import Client, override_settings

from core import authz
from core.models import ExamTimetableRun
from core.services.exam_timetable import build_exam_timetable
from core.services.rbac import ROLE_EXAM_COMMITTEE, ensure_role_groups
from tests.exam_source_factory import EXAM_TERM
from tests.exam_student_export_fixture import build_population, save_payload, saved_payload
from tests.live_server_idle import live_server_paused
from tests.test_exam_rosters_browser import WIDE_FONT

playwright_api = pytest.importorskip("playwright.sync_api")
expect = playwright_api.expect
sync_playwright = playwright_api.sync_playwright

WORK_DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu"]
#: Fifteen days, Sunday of week 1 to Thursday of week 3: the week grids.
DAYS = [f"W{week}-{day}" for week in (1, 2, 3) for day in WORK_DAYS]
P1, P2 = "08:00-10:00", "13:00-15:00"
PLACES = [
    {"course_code": "MATH101", "day": "W1-Sun", "period": P1},
    {"course_code": "IS201", "day": "W1-Sun", "period": P1},
    {"course_code": "CS101", "day": "W1-Mon", "period": P2},
    {"course_code": "PHYS103 (1)", "day": "W2-Wed", "period": P1},
    {"course_code": "PHYS103 (2)", "day": "W3-Thu", "period": P2},
]

#: How the strip and the overview are laid out: the glance's width and text
#: size, the strip's columns and rows of cells, every part of a cell outside
#: it, every day name or number in the overview cut short, and the rest.
LAYOUT = """() => {
  const box = node => node.getBoundingClientRect();
  const inside = (inner, outer) => { const a = box(inner), b = box(outer);
    return a.left >= b.left - 1 && a.right <= b.right + 1 && a.top >= b.top - 1 && a.bottom <= b.bottom + 1; };
  // A text on two lines: a box of it starts more than half a box lower.
  const wraps = node => { const [first, ...rest] = node.getClientRects(); return rest.some(rect => rect.top - first.top > first.height / 2); };
  const glance = document.querySelector('.et-glance');
  const strip = document.getElementById('examHealthStrip');
  const cells = [...strip.children].filter(cell => box(cell).width > 0);
  const overview = document.getElementById('examPeriodOverview');
  const staff = [...document.querySelectorAll('#schedGrid .et-day-invigilators')];
  return {
    glance: box(glance).width,
    em: parseFloat(getComputedStyle(glance).fontSize),
    columns: getComputedStyle(strip).gridTemplateColumns.split(' ').length,
    rows: new Set(cells.map(cell => Math.round(box(cell).top))).size,
    cells: cells.length,
    spills: cells.flatMap(cell => [...cell.querySelectorAll('*')]
      .filter(node => box(node).width > 0 && !inside(node, cell))
      .map(node => `${cell.dataset.health}: ${node.className || node.tagName}`)),
    cut: [...overview.querySelectorAll('.et-overview-day-name, .et-overview-day-number, .et-overview-week-label')]
      .filter(node => node.scrollWidth > node.clientWidth + 0.5).map(node => node.textContent),
    days: overview.querySelectorAll('button.et-overview-day').length,
    outside: [...overview.querySelectorAll('.et-overview-day, .et-overview-extreme, .et-overview-ramp, .et-overview-intro')]
      .filter(node => box(node).width > 0 && !inside(node, overview)).map(node => node.className),
    bars: [...overview.querySelectorAll('.et-overview-day .et-heat')].filter(bar => box(bar).height < 10 || box(bar).width < 16).length,
    times: [...overview.querySelectorAll('.et-overview-extreme b')].filter(wraps).map(node => node.textContent),
    // The key's shades and its busiest line side by side (a row), not one under the other.
    keyRow: box(document.getElementById('examPeriodBusiest')).top < box(overview.querySelector('.et-overview-ramp')).bottom,
    staff: staff.length,
    staffOutside: staff.filter(node => !inside(node, node.closest('th, .et-agenda-head'))).length,
    staffWraps: staff.filter(wraps).length,
    page: document.documentElement.scrollWidth - window.innerWidth,
  };
}"""
#: The overview's key: each shade's colour, lightest-meant first.
SHADES = """() => [...document.querySelectorAll('.et-overview-ramp .et-heat')]
  .map(bar => getComputedStyle(bar).backgroundColor)"""
#: Where a day's head is after selecting it in the overview, against the
#: window, the sticky toolbar, the board and the period column.
REVEALED = """day => {
  const head = [...document.querySelectorAll('#schedGrid [data-board-day]')].find(node => node.dataset.boardDay === day);
  const toolbar = document.getElementById('examEditToolbar');
  const sticky = toolbar.classList.contains('et-toolbar-sticky') ? toolbar.getBoundingClientRect().bottom : 0;
  const box = head.getBoundingClientRect();
  const grid = document.getElementById('schedGrid').getBoundingClientRect();
  const period = head.closest('table').querySelector('tbody th[scope="row"]').getBoundingClientRect();
  return {
    focused: document.activeElement === head, marked: head.classList.contains('et-day-target'),
    top: box.top, bottom: box.bottom, left: box.left, right: box.right, sticky, height: innerHeight,
    gridLeft: grid.left, gridRight: grid.right, periodLeft: period.left, periodRight: period.right,
    rtl: getComputedStyle(head).direction === 'rtl',
  };
}"""
#: Squeezes the busiest and quietest lines to the width of their period's
#: place and time, so each line must break, and says where it broke.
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
SQUEEZED = """() => [...document.querySelectorAll('.et-overview-extreme')].filter(line => !line.hidden).map(line => {
  const place = line.querySelector('b');
  line.style.width = `${Math.ceil(place.getBoundingClientRect().width)}px`;
  const [first, ...rest] = place.getClientRects();
  return { text: line.textContent, height: line.getBoundingClientRect().height, placeHeight: first.height,
           broke: rest.some(rect => rect.top - first.top > first.height / 2) };
})"""
#: Scrolls the board sideways to its far end (Thursday's side); true when it
#: is wider than its window, so there is somewhere to scroll.
SCROLL_TO_END = """() => {
  const grid = document.getElementById('schedGrid');
  grid.scrollLeft = getComputedStyle(grid).direction === 'rtl' ? -grid.scrollWidth : grid.scrollWidth;
  return grid.scrollWidth > grid.clientWidth + 1;
}"""


def _luminance(colour: str) -> float:
    """WCAG relative luminance of an rgb()/rgba() colour."""
    channels = [float(part) for part in colour[colour.index("(") + 1 : -1].split(",")[:3]]

    def linear(value: float) -> float:
        value /= 255
        return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4

    red, green, blue = (linear(value) for value in channels)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


@override_settings(EXAM_JOBS_ENABLED=False)
class ExamHealthStripBrowserTests(StaticLiveServerTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls._pw = sync_playwright().start()
        cls.browser = cls._pw.chromium.launch()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.browser.close()
        cls._pw.stop()
        super().tearDownClass()

    def setUp(self) -> None:
        cache.clear()
        authz._rate_buckets.clear()
        build_population()
        ensure_role_groups()
        result = build_exam_timetable(
            label="Health strip",
            days=DAYS,
            periods=[P1, P2],
            pinned=PLACES,
            seed=7,
            assign_rooms=True,
            rebalance_invigilators=False,
            of=EXAM_TERM,
        )
        assert result.get("status") == "ok", result
        run = ExamTimetableRun.objects.get(pk=result["run_id"])
        payload = saved_payload(run)
        # The rooms counted invigilators for the days with exams.
        assert payload["qa"]["rooms"]["invigilators_per_day"]["W1-Sun"]["total"] > 0
        payload["pinned"] = []
        save_payload(run, payload)
        self.run_id = run.pk

    def _page(
        self,
        language: str,
        width: int,
        *,
        theme: str = "light",
        height: int = 900,
        wide_font: bool = False,
    ):
        # Pages opened before stay open, and may still be asking for the run list.
        with live_server_paused(self.server_thread):
            user = get_user_model().objects.create_user(
                username=f"glance-{language}-{get_user_model().objects.count()}"
            )
            user.groups.add(Group.objects.get(name=ROLE_EXAM_COMMITTEE))
            client = Client()
            client.force_login(user)
        context = self.browser.new_context(
            locale="ar" if language == "ar" else "en-US",
            extra_http_headers={"Accept-Language": language},
            viewport={"width": width, "height": height},
        )
        context.add_cookies(
            [
                {
                    "name": settings.SESSION_COOKIE_NAME,
                    "value": client.cookies[settings.SESSION_COOKIE_NAME].value,
                    "url": self.live_server_url,
                },
                {
                    "name": settings.LANGUAGE_COOKIE_NAME,
                    "value": language,
                    "url": self.live_server_url,
                },
            ]
        )
        self.addCleanup(context.close)
        context.add_init_script(
            f"try {{ localStorage.setItem('theme', {theme!r}); "
            "localStorage.setItem('exam-timetable-live-update', 'off'); } catch (error) {}"
        )
        if wide_font:
            context.add_init_script(WIDE_FONT)
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        self.addCleanup(lambda: self.assertEqual(errors, []))
        page.goto(f"{self.live_server_url}/exam-timetable/?run={self.run_id}")
        if width <= 600:
            # The phone's day agenda: the period overview is not drawn there.
            expect(page.locator("#schedGrid.et-agenda")).to_be_visible()
            expect(page.locator("#examHealthStrip")).to_be_visible()
        else:
            expect(page.locator("#examPeriodOverviewDays .et-overview-day").first).to_be_visible()
        page.evaluate("async () => { await document.fonts.ready; return true; }")
        return page

    def test_the_strip_folds_by_its_width_and_nothing_spills_at_four_widths(self) -> None:
        looks = [("light", False), ("dark", False), ("light", True)]
        for language in ("en", "ar"):
            for theme, wide_font in looks:
                for width in (1440, 1152, 768, 601, 390):
                    where = f"{language} {theme} {width}px{' wide font' if wide_font else ''}"
                    page = self._page(language, width, theme=theme, wide_font=wide_font)
                    facts = page.evaluate(LAYOUT)
                    # One row of eight above 74 em of its own width, four columns
                    # above 40 em, else two; the Status cell spans a folded row.
                    wide = facts["glance"] > 74 * facts["em"]
                    columns = 8 if wide else 4 if facts["glance"] > 40 * facts["em"] else 2
                    self.assertEqual(facts["columns"], columns, f"{where}: {facts}")
                    self.assertEqual(facts["cells"], 8, where)
                    self.assertEqual(facts["rows"], {8: 1, 4: 3, 2: 5}[columns], where)
                    self.assertEqual(facts["spills"], [], where)
                    if width <= 600:
                        # The phone's day agenda draws no period overview or week
                        # columns: the strip is all that is left to lay out.
                        expect(page.locator("#examPeriodOverview")).to_be_hidden()
                        # The day shown keeps its invigilators line inside its head.
                        self.assertEqual(facts["staffOutside"], 0, where)
                        self.assertEqual(facts["staffWraps"], 0, where)
                        self.assertLessEqual(
                            facts["page"], 0, f"{where}: the page scrolls sideways"
                        )
                        page.context.close()
                        continue
                    self.assertEqual(facts["days"], len(DAYS), where)
                    self.assertEqual(facts["cut"], [], f"{where}: a day name is cut short")
                    self.assertEqual(facts["outside"], [], where)
                    self.assertEqual(facts["bars"], 0, f"{where}: a bar too small to see")
                    self.assertEqual(facts["times"], [], f"{where}: a time broke in two")
                    if width >= 768:
                        # Beside the days, the key is a column; folded under them, a row.
                        self.assertEqual(facts["keyRow"], columns != 8, where)
                    self.assertGreater(facts["staff"], 0, where)
                    self.assertEqual(facts["staffOutside"], 0, where)
                    self.assertEqual(facts["staffWraps"], 0, where)
                    self.assertLessEqual(facts["page"], 0, f"{where}: the page scrolls sideways")
                    if width == 1440:
                        # One row of eight in both languages: the compact Naskh scale
                        # (owner, 2026-12-09) sets Arabic one pixel larger, not two.
                        self.assertEqual(columns, 8, where)
                    page.context.close()

    def test_each_shade_is_darker_than_the_one_before_and_lighter_in_dark_mode(self) -> None:
        for theme in ("light", "dark"):
            page = self._page("en", 1440, theme=theme)
            colours = page.evaluate(SHADES)
            shades = [_luminance(colour) for colour in colours]
            self.assertEqual(len(shades), 6, theme)
            steps = list(zip(shades, shades[1:], strict=False))
            if theme == "light":
                self.assertTrue(all(after < before for before, after in steps), shades)
            else:
                self.assertTrue(all(after > before for before, after in steps), shades)
            # Neighbours tell apart: each step at least 1.3 times the light of the next.
            ratios = [(max(a, b) + 0.05) / (min(a, b) + 0.05) for a, b in steps]
            self.assertTrue(all(ratio >= 1.3 for ratio in ratios), (theme, colours, ratios))
            page.context.close()

    def test_a_busiest_or_quietest_line_breaks_before_its_period_never_inside_it(self) -> None:
        for language in ("en", "ar"):
            # 601 px: the board's narrowest, where the overview is still drawn
            # (the agenda covers 600 px and less and has none).
            page = self._page(language, 601)
            lines = page.evaluate(SQUEEZED)
            self.assertEqual(len(lines), 2, language)
            for line in lines:
                # Squeezed to the period's own width, the line has to break...
                self.assertGreater(line["height"], 1.5 * line["placeHeight"], (language, line))
                # ...and it breaks around the day and time, never inside them.
                self.assertFalse(line["broke"], (language, line))
            page.context.close()

    def test_selecting_a_day_brings_its_head_into_view_below_the_toolbar(self) -> None:
        # A day early in the board scrolls up to the top of the window, where
        # the toolbar sticks (600 px high is room for it to stick), so it must
        # stop just below the toolbar; a day in the last week; and, on a phone,
        # with the board scrolled sideways to its far end, a day that the board
        # scrolls back to past the period column.
        cases = (
            (1440, 600, (("W1-Mon", False), ("W3-Tue", False))),
            # 601 px, the board's narrowest: the phone agenda (600 and less) has its own case.
            (601, 900, (("W3-Tue", False), ("W3-Sun", True))),
        )
        for language in ("en", "ar"):
            for width, height, days in cases:
                page = self._page(language, width, height=height)
                for day, far_end in days:
                    where = f"{language} {width}x{height} {day}"
                    if far_end:
                        self.assertTrue(page.evaluate(SCROLL_TO_END), where)
                    page.locator(f'#examPeriodOverviewDays [data-overview-day="{day}"]').click()
                    facts = page.evaluate(REVEALED, day)
                    self.assertTrue(facts["focused"], where)
                    self.assertTrue(facts["marked"], where)
                    self.assertGreaterEqual(facts["top"], facts["sticky"] - 1, f"{where}: {facts}")
                    if day == "W1-Mon":
                        # The toolbar sticks here, and the head stops just below it.
                        self.assertGreater(facts["sticky"], 0, where)
                        self.assertLessEqual(
                            facts["top"], facts["sticky"] + 12, f"{where}: {facts}"
                        )
                    self.assertLessEqual(facts["bottom"], facts["height"], f"{where}: {facts}")
                    self.assertGreaterEqual(
                        facts["left"], facts["gridLeft"] - 1, f"{where}: {facts}"
                    )
                    self.assertLessEqual(
                        facts["right"], facts["gridRight"] + 1, f"{where}: {facts}"
                    )
                    # Clear of the period column, which stays put when the board scrolls sideways.
                    if facts["rtl"]:
                        self.assertLessEqual(
                            facts["right"], facts["periodLeft"] + 1, f"{where}: {facts}"
                        )
                    else:
                        self.assertGreaterEqual(
                            facts["left"], facts["periodRight"] - 1, f"{where}: {facts}"
                        )
                    # The mark is brief; focus stays.
                    head = page.locator(f'#schedGrid th[data-board-day="{day}"]')
                    expect(head).not_to_have_class(re.compile(r"\bet-day-target\b"), timeout=3000)
                    expect(head).to_be_focused()
                page.context.close()

    def test_on_a_phone_choosing_a_day_tab_shows_that_day_below_the_strip_of_days(self) -> None:
        # The agenda (600 px and less) has no period overview to select a day
        # in: its day tabs bring a day's head up under the sticky strip.
        for language in ("en", "ar"):
            page = self._page(language, 390, height=700)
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
