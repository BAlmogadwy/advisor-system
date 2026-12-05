"""The exam setup in steps in Chromium (docs/EXAM-TIMETABLE-UI.md, stage 6).

The setup lays itself out by its own width: three columns where it is wide
(the rail of steps, the form, the build summary), two a little narrower (the
rail across the form's top, the summary beside them), and one below that,
where a phone's rail is a strip that scrolls inside itself. This lays it out
for real, in English and Arabic (which mirrors it), light and dark, in the
design's font and in a wide one (Verdana, as CI's Linux fonts render). The
rail and the summary stick 12 px below the window's top, the summary clear of
the back-to-top button's band; nothing scrolls the page sideways; a period's
time fields hold their times and the "HH:MM" placeholder, by mouse and by
touch; the figures in a row of tiles end on one line; the rail's and the
summary's text reads at 4.5:1; the rail follows the scroll to the last step
and a click on it takes the keyboard to the step's heading; and a finger gets
44 px rail links. Courses come from the export fixture's registrations.
Nothing leaves the machine (tests/browser_isolation.py).
"""

from __future__ import annotations

import os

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
from core.services.rbac import ROLE_EXAM_COMMITTEE, ensure_role_groups
from tests.exam_student_export_fixture import build_population
from tests.live_server_idle import live_server_paused
from tests.test_design_contrast_browser import MEASURE
from tests.test_exam_rosters_browser import WIDE_FONT

playwright_api = pytest.importorskip("playwright.sync_api")
expect = playwright_api.expect
sync_playwright = playwright_api.sync_playwright

#: The 4.5:1 text contrast WCAG asks of running text.
READABLE = 4.5
#: The window's edge, in px, the rail and the summary keep from its top.
STICKY_TOP = 12
#: Where the back-to-top button's band starts above the window's foot: 2rem
#: (32 px) up and 48 px tall.
CORNER_BAND = 32 + 48
#: A finger's target, in px.
FINGER = 44
#: Each language once, the two themes between them (the layout is the same in both).
LOOKS = (("en", "light"), ("ar", "dark"))
OTHER_LOOKS = (("en", "dark"), ("ar", "light"))
#: The setup's columns at each window width: 1,107 px of setup at 1,440 (three
#: from 1,088), 1,033 at 1,366 (two from 904), 863 at 1,152, 735 at 1,024, 707
#: at 768 and 342 at 390.
COLUMNS = {1440: 3, 1366: 2, 1152: 1, 1024: 1, 768: 1, 390: 1}
#: The summary's own columns there: two where one setup column is 640 px wide
#: or more (it lays the calendar beside what holds the timetable).
SUMMARY_COLUMNS = {1440: 1, 1366: 1, 1152: 2, 1024: 2, 768: 2, 390: 1}
#: The steps a fresh setup shows once its courses are loaded (no locks yet).
STEPS = ["calendar", "students", "courses", "fixed", "linked", "advanced"]
#: Windows checked for sideways scrolling: each side of every breakpoint.
SIDEWAYS_WIDTHS = (1440, 1366, 1280, 1152, 1024, 900, 768, 601, 600, 480, 390, 360)
LABEL = "Spring finals"

#: Two frames on, with <main> scrolled to its top (the rail's spy runs on the
#: frame after a scroll).
TOP = """async () => {
  document.getElementById('main-content').scrollTop = 0;
  for (let i = 0; i < 3; i += 1) await new Promise(resolve => requestAnimationFrame(resolve));
  return true;
}"""
#: Waits three frames, scrolling nothing.
FRAMES = """async () => {
  for (let i = 0; i < 3; i += 1) await new Promise(resolve => requestAnimationFrame(resolve));
  return true;
}"""
#: The setup, its three parts and the summary's areas, with the rail's links.
LAYOUT = """() => {
  const rect = node => { const r = node.getBoundingClientRect(); return { left: r.left, right: r.right, top: r.top, bottom: r.bottom, width: r.width, height: r.height }; };
  const tracks = value => (value === 'none' ? [] : value.split(' ').map(parseFloat));
  const setup = document.getElementById('examSettingsControls');
  const content = setup.closest('.et-setup-details-content');
  const rail = document.getElementById('examSetupRail');
  const list = rail.querySelector('.et-rail-list');
  const panel = document.getElementById('examBuildPanel');
  const main = document.getElementById('main-content');
  const style = getComputedStyle(content), grid = getComputedStyle(setup);
  return {
    rtl: grid.direction === 'rtl',
    container: content.getBoundingClientRect().width - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight)
      - parseFloat(style.borderLeftWidth) - parseFloat(style.borderRightWidth),
    columns: tracks(grid.gridTemplateColumns),
    setup: rect(setup), rail: rect(rail), form: rect(setup.querySelector('.et-setup-form')), panel: rect(panel),
    summary: tracks(getComputedStyle(panel.querySelector('.et-build-body')).gridTemplateColumns).length,
    when: rect(panel.querySelector('.et-build-when')), figures: rect(panel.querySelector('.et-build-figures')),
    holds: rect(panel.querySelector('.et-build-holds')),
    list: rect(list), listOverflow: getComputedStyle(list).overflowX, strip: list.scrollWidth - list.clientWidth,
    links: [...list.querySelectorAll('li:not([hidden]) > .et-rail-link')].map(rect),
    main: main.scrollWidth - main.clientWidth,
    page: document.documentElement.scrollWidth - innerWidth,
  };
}"""
#: The rail and the summary: where they are and how they stand.
STICK = """() => {
  const rect = node => { const r = node.getBoundingClientRect(); return { top: r.top, bottom: r.bottom, height: r.height }; };
  const rail = document.getElementById('examSetupRail');
  const panel = document.getElementById('examBuildPanel');
  return {
    rail: rect(rail), panel: rect(panel),
    railPosition: getComputedStyle(rail).position, panelPosition: getComputedStyle(panel).position,
    panelScrolls: panel.scrollHeight - panel.clientHeight,
  };
}"""
#: Scrolls <main> until the setup's top is `by` px above the window's top.
SCROLL_PAST = """by => {
  const main = document.getElementById('main-content');
  main.scrollTop += document.getElementById('examSettingsControls').getBoundingClientRect().top + by;
  return main.scrollTop;
}"""
#: What scrolls sideways, and every box in the setup that lies outside it:
#: only boxes drawn (a closed <details> draws nothing but its summary), as cut
#: by the boxes between it and the setup that clip it (the phone's rail strip).
SIDEWAYS = """() => {
  const main = document.getElementById('main-content');
  const setup = document.getElementById('examSettingsControls');
  const panel = document.getElementById('examBuildPanel');
  const edge = setup.getBoundingClientRect();
  const outside = [];
  for (const node of setup.querySelectorAll('*')) {
    if (!node.getClientRects().length) continue;
    if (node.closest('details:not([open])') && !node.closest('summary')) continue;
    const r = node.getBoundingClientRect();
    if (r.width <= 1 || r.height <= 1 || getComputedStyle(node).visibility === 'hidden') continue;
    let left = r.left, right = r.right;
    for (let box = node.parentElement; box && box !== setup; box = box.parentElement) {
      if (getComputedStyle(box).overflowX === 'visible') continue;
      const start = box.getBoundingClientRect().left + box.clientLeft;
      left = Math.max(left, start);
      right = Math.min(right, start + box.clientWidth);
    }
    if (right - left <= 0) continue;
    if (left < edge.left - 1 || right > edge.right + 1) {
      outside.push(`${node.tagName.toLowerCase()}${node.id ? '#' + node.id : ''}.${String(node.className).split(' ')[0]} `
        + `${Math.round(left - edge.left)}..${Math.round(right - edge.right)}`);
    }
  }
  return {
    page: document.documentElement.scrollWidth - innerWidth,
    main: main.scrollWidth - main.clientWidth,
    setup: setup.scrollWidth - setup.clientWidth,
    panel: panel.scrollWidth - panel.clientWidth,
    outside: outside.slice(0, 8),
  };
}"""
#: The period chips: each row's columns and box, its remove button, and for
#: each field the room inside it, how wide its text is (its value, or its
#: placeholder while empty) in its own font, and how far Chromium scrolls it
#: with that text as its value.
PERIODS = """() => {
  const rect = node => { const r = node.getBoundingClientRect(); return { left: r.left, right: r.right, top: r.top, bottom: r.bottom, width: r.width }; };
  const repeater = document.getElementById('etPeriodsRepeater');
  const probe = document.createElement('span');
  probe.style.cssText = 'position:absolute;visibility:hidden;white-space:pre;left:0;top:0;padding:0;border:0';
  document.body.append(probe);
  const FONT = ['fontFamily', 'fontSize', 'fontWeight', 'fontStyle', 'fontStretch', 'fontVariantNumeric',
    'fontFeatureSettings', 'fontKerning', 'letterSpacing', 'wordSpacing', 'textTransform'];
  const textWidth = (input, text, pseudo) => {
    const style = getComputedStyle(input, pseudo);
    for (const key of FONT) probe.style[key] = style[key];
    probe.textContent = text;
    return probe.getBoundingClientRect().width;
  };
  const rows = [...repeater.querySelectorAll('.et-period-row')].map(row => ({
    row: rect(row),
    columns: getComputedStyle(row).gridTemplateColumns.split(' ').map(parseFloat),
    remove: rect(row.querySelector('.et-period-remove')),
    fields: [...row.querySelectorAll('input')].map(input => {
      const style = getComputedStyle(input);
      const value = input.value;
      const text = value || input.placeholder;
      const room = input.getBoundingClientRect().width - parseFloat(style.borderLeftWidth) - parseFloat(style.borderRightWidth)
        - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
      const needs = textWidth(input, text, value ? null : '::placeholder');
      input.value = text;
      const cut = input.scrollWidth - input.clientWidth;
      input.value = value;
      return { text, room, needs, cut };
    }),
  }));
  probe.remove();
  return { repeater: rect(repeater), rows, coarse: matchMedia('(pointer: coarse)').matches };
}"""
#: Each figure tile: its row (its top), its label's height and where its
#: value ends. With `long`, the first label says itself over while it is
#: measured, until it runs onto more lines than its neighbour's, whatever the
#: font and the tile's width.
FIGURES = """long => {
  const tiles = [...document.querySelectorAll('#examBuildPanel .et-build-figures > div')];
  const first = tiles[0].querySelector('dt');
  const text = first.textContent;
  const height = node => node.getBoundingClientRect().height;
  for (let times = 1; long && times < 24 && height(first) <= height(tiles[1].querySelector('dt')) + 5; times += 1) {
    first.textContent = Array(times + 1).fill(text).join(' ');
  }
  const facts = tiles.map(tile => ({
    top: tile.getBoundingClientRect().top,
    label: tile.querySelector('dt').getBoundingClientRect().height,
    value: tile.querySelector('dd').getBoundingClientRect().bottom,
    text: tile.querySelector('dt').textContent.trim().slice(0, 24),
  }));
  first.textContent = text;
  return facts;
}"""
#: The heights of the rail's links.
RAIL_LINKS = """() => [...document.querySelectorAll('#examSetupRail li:not([hidden]) > .et-rail-link')]
  .map(link => link.getBoundingClientRect().height)"""
#: The rail's steps shown, and the current one.
SHOWN_STEPS = """() => [...document.querySelectorAll('#examSetupRail [data-setup-step]:not([hidden])')]
  .map(item => item.dataset.setupStep)"""
CURRENT = """() => document.querySelector('#examSetupRail .et-rail-link[aria-current="step"]')
  ?.closest('[data-setup-step]').dataset.setupStep ?? null"""
#: Scrolls a step's section to the rail's 12 px, and says where it went:
#: how far <main> could still scroll, its last screen's height, and the step
#: the rail then calls current.
STEP_TO_TOP = """async key => {
  const main = document.getElementById('main-content');
  const link = document.querySelector(`#examSetupRail [data-setup-step="${key}"] .et-rail-link`);
  const section = document.querySelector(link.getAttribute('href'));
  main.scrollTop += section.getBoundingClientRect().top - 12;
  for (let i = 0; i < 3; i += 1) await new Promise(resolve => requestAnimationFrame(resolve));
  return {
    sectionTop: section.getBoundingClientRect().top,
    left: main.scrollHeight - main.clientHeight - main.scrollTop,
    travel: Math.min(main.clientHeight, main.scrollHeight - main.clientHeight),
    current: document.querySelector('#examSetupRail .et-rail-link[aria-current="step"]')
      ?.closest('[data-setup-step]').dataset.setupStep ?? null,
  };
}"""
#: Scrolls through <main>'s last screen `step` px at a time, and says which
#: steps the rail called current on the way, in order.
SWEEP = """async step => {
  const main = document.getElementById('main-content');
  const current = () => document.querySelector('#examSetupRail .et-rail-link[aria-current="step"]')
    ?.closest('[data-setup-step]').dataset.setupStep ?? null;
  const end = main.scrollHeight - main.clientHeight;
  const travel = Math.min(main.clientHeight, end);
  const seen = [];
  for (let top = end - travel; ; top = Math.min(end, top + step)) {
    main.scrollTop = top;
    for (let i = 0; i < 3; i += 1) await new Promise(resolve => requestAnimationFrame(resolve));
    const key = current();
    if (seen[seen.length - 1] !== key) seen.push(key);
    if (top >= end) break;
  }
  return { seen, travel, left: main.scrollHeight - main.clientHeight - main.scrollTop };
}"""
#: Waits until <main> has stopped scrolling, and says where a section ended up.
SETTLE = """async selector => {
  const main = document.getElementById('main-content');
  let last = NaN, still = 0;
  for (let i = 0; i < 400 && still < 8; i += 1) {
    await new Promise(resolve => requestAnimationFrame(resolve));
    if (main.scrollTop === last) still += 1;
    else { still = 0; last = main.scrollTop; }
  }
  return {
    top: document.querySelector(selector).getBoundingClientRect().top,
    left: main.scrollHeight - main.clientHeight - main.scrollTop,
  };
}"""
#: The rail's and the summary's texts, each with how many show in each state
#: of the summary: "name" (no name yet), "check" (no exam days) and "ready".
TEXTS = {
    ".et-rail-name": {"name": 6, "check": 6, "ready": 6},
    # The Courses step's count of the courses chosen.
    "[data-state='count'] > .et-rail-link .et-rail-state > [aria-hidden='true']": {
        "name": 1,
        "check": 1,
        "ready": 1,
    },
    "#examBuildTitle": {"name": 1, "check": 1, "ready": 1},
    "#examBuildState": {"name": 1, "check": 1, "ready": 1},
    "#examBuildPill": {"name": 0, "check": 0, "ready": 1},
    "#examBuildProblem": {"name": 0, "check": 1, "ready": 0},
    "#examBuildDays": {"name": 1, "check": 0, "ready": 1},
    ".et-cal-head span": {"name": 5, "check": 0, "ready": 5},
    ".et-build-figures dt": {"name": 4, "check": 4, "ready": 4},
    ".et-build-figures dd": {"name": 4, "check": 4, "ready": 4},
    ".et-build-figures dd small": {"name": 1, "check": 1, "ready": 1},
    ".et-build-holds dt": {"name": 5, "check": 5, "ready": 5},
    ".et-build-holds dd": {"name": 5, "check": 5, "ready": 5},
    ".et-build-hint": {"name": 1, "check": 1, "ready": 1},
}
CONTRAST = (
    "(selectors) => {"
    + MEASURE
    + """
return Object.fromEntries(selectors.map(selector => [selector,
  [...document.querySelectorAll(selector)].filter(node => shown(node) && ownText(node))
    .map(node => [label(node), contrastOf(node)])]));
}"""
)
#: The rail's step numbers, which its ::before draws (a counter).
NUMBERS = (
    "() => {"
    + MEASURE
    + """
return [...document.querySelectorAll('#examSetupRail li:not([hidden]) .et-rail-number')].filter(shown)
  .map(node => [getComputedStyle(node, '::before').content, contrastOf(node, '::before')]);
}"""
)


@override_settings(EXAM_JOBS_ENABLED=False)
class ExamSetupBrowserTests(StaticLiveServerTestCase):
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

    def _page(
        self,
        language: str,
        *,
        theme: str = "light",
        width: int = 1440,
        height: int = 900,
        wide_font: bool = False,
        touch: bool = False,
        mobile: bool = False,
    ):
        """A fresh setup with its courses loaded, scrolled to its top."""
        # Pages opened before stay open, and may still be asking for chips.
        with live_server_paused(self.server_thread):
            user = get_user_model().objects.create_user(
                username=f"setup-{language}-{get_user_model().objects.count()}"
            )
            user.groups.add(Group.objects.get(name=ROLE_EXAM_COMMITTEE))
            client = Client()
            client.force_login(user)
        context = self.browser.new_context(
            locale="ar" if language == "ar" else "en-US",
            extra_http_headers={"Accept-Language": language},
            viewport={"width": width, "height": height},
            has_touch=touch,
            is_mobile=mobile,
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
        page.goto(f"{self.live_server_url}/exam-timetable/")
        expect(page.locator("#progList input").first).to_be_attached()
        page.locator("#loadCoursesBtn").click()
        expect(page.locator("#courseList .et-course-option").first).to_be_visible()
        expect(page.locator("#examBuildPanel")).to_have_attribute("data-state", "name")
        page.evaluate("async () => { await document.fonts.ready; return true; }")
        page.evaluate(TOP)
        return page

    def _resize(self, page, width: int, height: int = 900) -> None:
        page.set_viewport_size({"width": width, "height": height})
        page.evaluate(TOP)

    def _add_empty_period(self, page) -> None:
        """A fourth period, left empty: its fields show their HH:MM placeholder."""
        page.locator("#etAddPeriod").click()
        expect(page.locator("#etPeriodsRepeater .et-period-row")).to_have_count(4)
        page.evaluate("() => { document.activeElement?.blur(); }")

    def _assert_close(self, value: float, expected: float, where: str, delta: float = 1) -> None:
        self.assertAlmostEqual(value, expected, delta=delta, msg=where)

    def _inline(self, facts: dict, box: dict) -> tuple[float, float]:
        """A box's start and end along the setup's line, from the setup's start
        edge: its left in English, its right in Arabic."""
        setup = facts["setup"]
        if facts["rtl"]:
            return setup["right"] - box["right"], setup["right"] - box["left"]
        return box["left"] - setup["left"], box["right"] - setup["left"]

    def _assert_columns(self, facts: dict, count: int, where: str) -> None:
        columns, container = facts["columns"], facts["container"]
        where = f"{where}: {columns} in {container:.1f} px"
        self.assertEqual(len(columns), count, where)
        rail = self._inline(facts, facts["rail"])
        form = self._inline(facts, facts["form"])
        panel = self._inline(facts, facts["panel"])
        if count == 3:
            # The rail, the form and the summary side by side, 28 px apart.
            self._assert_close(columns[0], 184, where, 0.5)
            self._assert_close(columns[2], 288, where, 0.5)
            self._assert_close(columns[1], container - 184 - 288 - 2 * 28, where)
            self._assert_close(rail[0], 0, where)
            self._assert_close(rail[1], 184, where)
            self._assert_close(form[0], rail[1] + 28, where)
            self._assert_close(panel[0], form[1] + 28, where)
            self._assert_close(panel[1], container, where)
            self._assert_close(facts["form"]["top"], facts["rail"]["top"], where)
            self._assert_close(facts["panel"]["top"], facts["rail"]["top"], where)
        elif count == 2:
            # The rail across the form's top, the summary 280 px wide beside both.
            self._assert_close(columns[1], 280, where, 0.5)
            self._assert_close(columns[0], container - 280 - 24, where)
            for part in (rail, form):
                self._assert_close(part[0], 0, where)
                self._assert_close(part[1], columns[0], where)
            self._assert_close(panel[0], columns[0] + 24, where)
            self._assert_close(panel[1], container, where)
            self._assert_close(facts["form"]["top"], facts["rail"]["bottom"] + 16, where)
            self._assert_close(facts["panel"]["top"], facts["rail"]["top"], where)
        else:
            # The rail, the form, then the summary, each the setup's width.
            self._assert_close(columns[0], container, where)
            for part in (rail, form, panel):
                self._assert_close(part[0], 0, where)
                self._assert_close(part[1], container, where)
            self._assert_close(facts["form"]["top"], facts["rail"]["bottom"] + 16, where)
            self._assert_close(facts["panel"]["top"], facts["form"]["bottom"] + 16, where)

    def _assert_summary(self, facts: dict, count: int, where: str) -> None:
        self.assertEqual(facts["summary"], count, f"{where}: the summary's columns")
        if count != 2:
            return
        # The calendar, the figures under it, and what holds the timetable beside both.
        when = self._inline(facts, facts["when"])
        holds = self._inline(facts, facts["holds"])
        figures = self._inline(facts, facts["figures"])
        where = f"{where}: {facts['when']} {facts['figures']} {facts['holds']}"
        self.assertGreaterEqual(holds[0], when[1] + 24 - 1, where)
        self._assert_close(facts["holds"]["top"], facts["when"]["top"], where)
        self.assertGreaterEqual(facts["figures"]["top"], facts["when"]["bottom"] + 12 - 1, where)
        self._assert_close(figures[0], when[0], where)

    def _assert_rail(self, facts: dict, width: int, where: str) -> None:
        self.assertEqual(len(facts["links"]), len(STEPS), where)
        if width > 600:
            # Above a phone the steps wrap: every one inside the rail, none clipped.
            self.assertEqual(facts["listOverflow"], "visible", where)
            self.assertLessEqual(facts["strip"], 0, f"{where}: the rail scrolls")
            for link in facts["links"]:
                self.assertGreaterEqual(
                    link["left"], facts["list"]["left"] - 0.5, f"{where}: {link}"
                )
                self.assertLessEqual(
                    link["right"], facts["list"]["right"] + 0.5, f"{where}: {link}"
                )
                self.assertGreaterEqual(link["top"], facts["list"]["top"] - 0.5, f"{where}: {link}")
                self.assertLessEqual(
                    link["bottom"], facts["list"]["bottom"] + 0.5, f"{where}: {link}"
                )
        else:
            # A phone's rail is a strip that scrolls inside itself.
            self.assertEqual(facts["listOverflow"], "auto", where)
            self.assertGreater(facts["strip"], 0, f"{where}: the strip holds every step")

    def _assert_never_sideways(self, facts: dict, where: str) -> None:
        self.assertLessEqual(facts["page"], 0, f"{where}: the page scrolls sideways")
        self.assertLessEqual(facts["main"], 0, f"{where}: <main> scrolls sideways")
        self.assertLessEqual(facts["setup"], 0, f"{where}: the setup scrolls sideways")
        self.assertLessEqual(facts["panel"], 0, f"{where}: the summary scrolls sideways")
        self.assertEqual(facts["outside"], [], f"{where}: boxes outside the setup")

    def _assert_periods(
        self, facts: dict, *, language: str, width: int, touch: bool, where: str
    ) -> None:
        phone = width <= 600
        button = FINGER if touch else 32
        rows, repeater = facts["rows"], facts["repeater"]
        self.assertEqual(facts["coarse"], touch, where)
        self.assertEqual(len(rows), 4, where)
        self.assertEqual([field["text"] for field in rows[-1]["fields"]], ["HH:MM", "HH:MM"], where)
        for index, row in enumerate(rows, start=1):
            at = f"{where} period {index}: {row}"
            columns = row["columns"]
            self.assertEqual(len(columns), 5, at)
            # The number, the start, the dash, the end and the remove button.
            self.assertEqual(
                [columns[0], columns[2], columns[4]],
                [20, 12, button] if phone else [22, 10, button],
                at,
            )
            self._assert_close(columns[1], columns[3], at, 0.5)
            self._assert_close(row["remove"]["width"], button, at, 0.5)
            for side in ("left", "top"):
                self.assertGreaterEqual(row["remove"][side], row["row"][side] - 0.5, at)
            for side in ("right", "bottom"):
                self.assertLessEqual(row["remove"][side], row["row"][side] + 0.5, at)
            for field in row["fields"]:
                # Its text fits its room, and Chromium does not scroll it.
                self.assertLessEqual(field["needs"], field["room"] + 0.05, f"{at}: {field}")
                self.assertLessEqual(field["cut"], 0, f"{at}: {field}")
            if phone:
                # A phone's periods are rows across the repeater.
                self._assert_close(row["row"]["left"], repeater["left"], at, 0.5)
                self._assert_close(row["row"]["right"], repeater["right"], at, 0.5)
            else:
                self.assertGreaterEqual(row["row"]["left"], repeater["left"] - 0.5, at)
                self.assertLessEqual(row["row"]["right"], repeater["right"] + 0.5, at)
        if phone:
            return
        # Chips run from the reader's start: the left in English, the right in Arabic.
        first, second = rows[0]["row"], rows[1]["row"]
        where = f"{where}: {first} {second} in {repeater}"
        if width >= 1152:
            self._assert_close(second["top"], first["top"], where, 0.5)
        if language == "ar":
            self._assert_close(first["right"], repeater["right"], where)
            if abs(second["top"] - first["top"]) <= 0.5:
                self.assertLessEqual(second["right"], first["left"] - 8 + 0.5, where)
        else:
            self._assert_close(first["left"], repeater["left"], where)
            if abs(second["top"] - first["top"]) <= 0.5:
                self.assertGreaterEqual(second["left"], first["right"] + 8 - 0.5, where)

    def _assert_values_line_up(self, tiles: list[dict], where: str) -> None:
        rows: dict[int, list[dict]] = {}
        for tile in tiles:
            rows.setdefault(round(tile["top"]), []).append(tile)
        self.assertGreaterEqual(len(rows), 2, f"{where}: {tiles}")
        for row in rows.values():
            values = [tile["value"] for tile in row]
            self.assertLessEqual(max(values) - min(values), 0.5, f"{where}: {row}")

    def _assert_readable(self, page, state: str, where: str) -> None:
        where = f"{where} {state}"
        expect(page.locator("#examBuildPanel")).to_have_attribute("data-state", state)
        measured = page.evaluate(CONTRAST, list(TEXTS))
        for selector, counts in TEXTS.items():
            found = measured[selector]
            self.assertEqual(len(found), counts[state], f"{where}: {selector} {found}")
            low = [(name, ratio) for name, ratio in found if ratio is None or ratio < READABLE]
            self.assertEqual(low, [], f"{where}: {selector}")
        numbers = page.evaluate(NUMBERS)
        self.assertEqual(len(numbers), len(STEPS), f"{where}: {numbers}")
        low = [(name, ratio) for name, ratio in numbers if ratio is None or ratio < READABLE]
        self.assertEqual(low, [], f"{where}: the rail's numbers")

    def test_the_setup_takes_three_two_or_one_columns_by_its_own_width(self) -> None:
        for language, theme in LOOKS:
            page = self._page(language, theme=theme)
            for width, count in COLUMNS.items():
                where = f"{language} {theme} {width}"
                self._resize(page, width)
                facts = page.evaluate(LAYOUT)
                self.assertEqual(facts["rtl"], language == "ar", where)
                self._assert_columns(facts, count, where)
                self._assert_summary(facts, SUMMARY_COLUMNS[width], where)
                self._assert_rail(facts, width, where)
                self.assertLessEqual(facts["main"], 0, f"{where}: <main> scrolls sideways")
                self.assertLessEqual(facts["page"], 0, f"{where}: the page scrolls sideways")
            page.context.close()

    def test_the_rail_and_the_summary_stick_12px_down_clear_of_the_corner_band(self) -> None:
        for language, theme in OTHER_LOOKS:
            page = self._page(language, theme=theme)
            for width, height in ((1440, 900), (1440, 600), (1366, 900), (1366, 600)):
                where = f"{language} {theme} {width}x{height}"
                self._resize(page, width, height)
                before = page.evaluate(STICK)
                self.assertGreater(
                    before["panel"]["top"], STICKY_TOP + 100, f"{where}: it starts lower down"
                )
                page.evaluate(SCROLL_PAST, 400)
                facts = page.evaluate(STICK)
                where = f"{where}: {facts}"
                self.assertEqual(facts["panelPosition"], "sticky", where)
                self._assert_close(facts["panel"]["top"], STICKY_TOP, where, 1.5)
                # (half a pixel for the fractional height the summary's content gives it)
                self.assertLessEqual(facts["panel"]["bottom"], height - CORNER_BAND + 0.5, where)
                if height < 700:
                    # Taller than the window leaves it: it scrolls inside itself.
                    self.assertGreater(facts["panelScrolls"], 0, where)
                if width == 1440:
                    self.assertEqual(facts["railPosition"], "sticky", where)
                    self._assert_close(facts["rail"]["top"], STICKY_TOP, where, 1.5)
                else:
                    # Across the form's top, the rail scrolls away with it.
                    self.assertEqual(facts["railPosition"], "static", where)
                    self.assertLess(facts["rail"]["bottom"], 0, where)
            page.context.close()

    def test_nothing_scrolls_sideways_at_any_width_in_either_font(self) -> None:
        for language, theme in LOOKS:
            for wide_font in (False, True):
                page = self._page(language, theme=theme, wide_font=wide_font)
                for width in SIDEWAYS_WIDTHS:
                    where = f"{language} {width}{' wide font' if wide_font else ''}"
                    self._resize(page, width)
                    self._assert_never_sideways(page.evaluate(SIDEWAYS), where)
                page.context.close()

    def test_with_a_mouse_the_period_fields_hold_their_times_and_the_placeholder(self) -> None:
        for language, theme in LOOKS:
            for wide_font in (False, True):
                page = self._page(language, theme=theme, wide_font=wide_font)
                self._add_empty_period(page)
                for width in (1440, 1152, 768, 601, 600, 390):
                    where = f"{language} {width}{' wide font' if wide_font else ''}"
                    self._resize(page, width)
                    self._assert_periods(
                        page.evaluate(PERIODS),
                        language=language,
                        width=width,
                        touch=False,
                        where=where,
                    )
                page.context.close()

    def test_by_touch_the_period_fields_and_the_rails_links_take_a_finger(self) -> None:
        windows = (
            # A tablet, then narrower down to a phone's rules.
            (1024, 768, False, (1440, 1024, 768, 601, 600)),
            (390, 844, True, (390, 360)),
        )
        for language, theme in OTHER_LOOKS:
            for width, height, mobile, widths in windows:
                page = self._page(
                    language, theme=theme, width=width, height=height, touch=True, mobile=mobile
                )
                self._add_empty_period(page)
                for size in widths:
                    where = f"{language} touch {size}x{height}"
                    self._resize(page, size, height)
                    self._assert_periods(
                        page.evaluate(PERIODS),
                        language=language,
                        width=size,
                        touch=True,
                        where=where,
                    )
                    heights = page.evaluate(RAIL_LINKS)
                    self.assertEqual(len(heights), len(STEPS), where)
                    self.assertGreaterEqual(min(heights), FINGER - 0.5, f"{where}: {heights}")
                    self._assert_never_sideways(page.evaluate(SIDEWAYS), where)
                page.context.close()

    def test_the_figures_in_a_row_of_tiles_end_on_one_line_in_arabic(self) -> None:
        for wide_font in (False, True):
            page = self._page("ar", wide_font=wide_font)
            for width in (1440, 1366, 1152, 390):
                where = f"ar {width}{' wide font' if wide_font else ''}"
                self._resize(page, width)
                self._assert_values_line_up(page.evaluate(FIGURES, False), where)
                # A label that runs onto more lines than its neighbour's, whatever
                # the font: the values still end on one line.
                tiles = page.evaluate(FIGURES, True)
                self.assertGreater(tiles[0]["label"], tiles[1]["label"] + 5, f"{where}: {tiles}")
                self._assert_values_line_up(tiles, f"{where} long label")
            page.context.close()

    def test_the_rail_and_the_summary_read_at_4_5_to_1_in_light_and_dark(self) -> None:
        for language in ("en", "ar"):
            for theme in ("light", "dark"):
                page = self._page(language, theme=theme)
                days = page.locator("#etNumDays").input_value()
                for width in (1440, 1152):
                    where = f"{language} {theme} {width}"
                    self._resize(page, width)
                    self._assert_readable(page, "name", where)
                    # No exam days: a problem to show.
                    page.locator("#etNumDays").fill("0")
                    self._assert_readable(page, "check", where)
                    page.locator("#etNumDays").fill(days)
                    page.locator("#etLabel").fill(LABEL)
                    self._assert_readable(page, "ready", where)
                    page.locator("#etLabel").fill("")
                    expect(page.locator("#examBuildPanel")).to_have_attribute("data-state", "name")
                page.context.close()

    def test_the_rail_follows_the_scroll_to_the_last_step_and_a_click_takes_the_keyboard(
        self,
    ) -> None:
        for language, theme in LOOKS:
            where = f"{language} {theme}"
            page = self._page(language, theme=theme)
            self.assertEqual(page.evaluate(SHOWN_STEPS), STEPS, where)
            self.assertEqual(page.evaluate(CURRENT), STEPS[0], where)
            # A step whose section can rise to the top before the page's last
            # screen is current there.
            reached = []
            for key in STEPS:
                facts = page.evaluate(STEP_TO_TOP, key)
                if facts["left"] < facts["travel"] or abs(facts["sectionTop"] - STICKY_TOP) > 1.5:
                    continue
                self.assertEqual(facts["current"], key, f"{where} {key}: {facts}")
                reached.append(key)
            self.assertGreaterEqual(len(reached), 2, f"{where}: {reached}")
            self.assertEqual(reached, STEPS[: len(reached)], where)
            # Over the last screen the rest each get their turn, in order, and
            # at the end the last step is current.
            sweep = page.evaluate(SWEEP, 20)
            seen = sweep["seen"]
            self.assertIn(seen[0], STEPS, f"{where}: {sweep}")
            start = STEPS.index(seen[0])
            self.assertLessEqual(start, len(reached), f"{where}: {sweep}")
            self.assertEqual(seen, STEPS[start:], f"{where}: {sweep}")
            self.assertLessEqual(sweep["left"], 0.5, f"{where}: {sweep}")
            # A click on the rail brings the step's section up and its heading
            # takes the keyboard.
            page.evaluate(TOP)
            for key, heading, section in (
                ("courses", "#examCoursesHeading", "#examCoursesSection"),
                ("advanced", "#examOptionsHeading", "#examOptionsSection"),
            ):
                page.locator(f'#examSetupRail [data-setup-step="{key}"] .et-rail-link').click()
                expect(page.locator(heading)).to_be_focused()
                facts = page.evaluate(SETTLE, section)
                at = f"{where} {key}: {facts}"
                if key == "courses":
                    # Courses has the page's last screen still below it.
                    self.assertGreater(facts["left"], 0.5, at)
                if facts["left"] > 0.5:
                    self._assert_close(facts["top"], STICKY_TOP, at, 1.5)
                else:
                    # At the page's end, as high as it can rise.
                    self.assertGreaterEqual(facts["top"], STICKY_TOP - 1.5, at)
                self.assertEqual(page.evaluate(CURRENT), key, at)
                expect(page.locator(heading)).to_be_focused()
            page.context.close()

    def test_the_setup_opened_again_has_the_rail_find_the_step_in_view(self) -> None:
        for language, theme in LOOKS:
            where = f"{language} {theme}"
            page = self._page(language, theme=theme)
            # As a browser that lays nothing out in a closed disclosure. Chromium
            # lays a closed one's content out when asked, so its rail follows the
            # scroll even while the setup is closed.
            page.add_style_tag(
                content="#examSetupDetails:not([open]) > .et-setup-details-content"
                " { display: none !important; }"
            )
            facts = page.evaluate(STEP_TO_TOP, "students")
            self.assertEqual(facts["current"], "students", f"{where}: {facts}")
            setup = page.locator("#examSetupDetails")
            page.locator("#examSetupSummary").click()
            expect(setup).not_to_have_attribute("open", "")
            # Closed, the setup leaves a short page, seen from its top.
            page.evaluate(TOP)
            page.locator("#examSetupSummary").click()
            expect(setup).to_have_attribute("open", "")
            # Opening it scrolls nothing: the rail finds the step in view by itself.
            page.evaluate(FRAMES)
            self.assertEqual(page.evaluate(CURRENT), STEPS[0], where)
            page.context.close()
