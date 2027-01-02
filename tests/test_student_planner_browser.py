"""The student planner in a real browser, on a computer and on a phone.

What the script tests cannot see: that nothing is cut or runs off the page at any width, in
English and Arabic and in fonts as wide as CI's; that a whole step is in sight in the window of any
computer, small or large, with nothing to scroll, also for a reader with larger letters; that what a
name means shows beside its sign and goes away again; that a finger can hit every control;
that every text can be read in light and dark; that the whole way, from adding a course to
copying the list, can be walked on the keyboard; and that a choice made a moment before leaving
the page is kept. The student and the plan are made up (tests/student_planner_support.py), the
replies are the real endpoints', and nothing leaves the machine (tests/browser_isolation.py).
"""

from __future__ import annotations

import os
from unittest.mock import patch

# Playwright's synchronous API runs through a greenlet; the fixtures are written synchronously
# while Django serves the page on its own thread.
os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "1")

import pytest
from django.conf import settings
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import override_settings
from django.urls import reverse

from core.models import PlannerDraft, TimetableRequest
from core.services.academic_settings import save_defaults
from core.services.student_planner import PlannerUnavailable
from tests import student_planner_support as sp
from tests import timetable_request_support as tr
from tests.info_sign_support import ask_the_sign
from tests.live_server_idle import live_server_paused, wait_for_live_server
from tests.sight_support import SIGHT
from tests.test_design_contrast_browser import MEASURE
from tests.week_support import WEEK_FAULTS

playwright_api = pytest.importorskip("playwright.sync_api")
expect = playwright_api.expect

# A browser that cannot load the site's fonts draws wider ones. Text gets the widest common one;
# a course code gets a fixed-width one, all of which are as wide as the site's own.
#: What a page hears when a font it waited for has come.
LETTERS_CAME = "document.fonts.dispatchEvent(new Event('loadingdone'))"
WIDE_FONTS = """(() => {
  const add = () => {
    const style = document.createElement('style');
    const text = "Verdana, 'DejaVu Sans', sans-serif !important";
    style.textContent = `:root:not(#_) { --font-body: ${text}; --font-serif: ${text}; `
      + "--font-mono: 'DejaVu Sans Mono', 'Courier New', monospace !important; }"
      + `html:not(#_) body:not(#_) { font-family: ${text}; }`;
    document.head.append(style);
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', add, { once: true });
  else add();
})()"""

#: The widths of the other pages that borrow these measures.
WIDTHS = (1440, 1280, 1152, 1024, 768, 390, 360)
PHONES = (390, 360)
#: The planner's. At 1280 the days of the week are the narrowest a computer has; at 1100 the parts
#: of a step still stand beside each other in English and no more in Arabic.
EVERY_WIDTH = (1440, 1280, 1100, 1024, 820, 390, 360, 320)
NARROW = (390, 360, 320)
#: The page's place in the window of a computer, without the browser's own bars. No size is special:
#: from a small laptop, and one whose page is drawn larger, to a wide screen and a very large one.
WINDOWS = (
    *((1093, 614), (1152, 864), (1280, 500), (1280, 585), (1280, 720), (1366, 650), (1440, 770)),
    *((1536, 500), (1536, 703), (1680, 917), (1920, 945), (2560, 1300), (3440, 1300), (3840, 2020)),
)
#: From here on not even a list scrolls, for a student with an ordinary plan.
ROOMY = (1440, 770)

# Every line of text drawn on the page must lie on the page, inside its own box (a button, a tag)
# and inside whatever clips it. What scrolls by itself may be wider, or longer, the way it scrolls.
# A course's name needs room for a word. What stands in the week is a question for WEEK_FAULTS.
LAYOUT = r"""() => {
  // An open box lies over the page, and is then all there is to look at.
  const root = document.querySelector('dialog[open]') || document.querySelector('.content-wrap');
  const limit = document.documentElement.clientWidth;
  const BOX = 'button, a, .pill, .page-note, .stp-way2, .stp-row, .stp-card, .stp-choose, .stp-aside, .stp-diff > li, .stp-left > li, .stp-cmp :is(th, td), .stp-bar, .page-header, .ux-dialog';
  const problems = [];
  const outside = (text, box) => text.left < box.left - 1 || text.right > box.right + 1;
  // Kept for a screen reader where the page has too little room (`data-tight`, `data-low`).
  const unseen = (node) => { for (let up = node; up !== root; up = up.parentElement) if (getComputedStyle(up).clipPath.startsWith('inset(50%')) return true; return false; };
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  let lines = 0;
  while (walker.nextNode()) {
    const node = walker.currentNode;
    // The status line is for a screen reader alone while nothing is wrong.
    if (!node.textContent.trim() || node.parentElement.closest('.sr-only, .wk-grid, .stp-status:not([data-kind])')) continue;
    if (!node.parentElement.checkVisibility({ visibilityProperty: true }) || unseen(node.parentElement)) continue;
    const range = document.createRange();
    range.selectNodeContents(node);
    for (const text of range.getClientRects()) {
      if (!text.width) continue;
      lines += 1;
      let scrolls = false, longer = false;
      for (let up = node.parentElement; up && up !== root.parentElement; up = up.parentElement) {
        const style = getComputedStyle(up);
        if (['auto', 'scroll'].includes(style.overflowX)) { scrolls = true; break; }
        const box = up.getBoundingClientRect();
        const clips = ['hidden', 'clip'].includes(style.overflowX);
        longer ||= ['auto', 'scroll'].includes(style.overflowY);
        if ((clips || up.matches(BOX)) && outside(text, box)) problems.push(`cut in ${up.className || up.id}: "${node.textContent.trim().slice(0, 40)}"`);
        if (clips && !longer && (text.top < box.top - 2 || text.bottom > box.bottom + 2)) problems.push(`cut off in ${up.className || up.id}: "${node.textContent.trim().slice(0, 40)}"`);
      }
      if (!scrolls && (text.left < -1 || text.right > limit + 1)) problems.push(`off the page: "${node.textContent.trim().slice(0, 40)}"`);
    }
  }
  // Larger letters want as much more.
  const least = (130 * parseFloat(getComputedStyle(document.documentElement).fontSize)) / 16;
  for (const name of root.querySelectorAll('.stp-n')) {
    const room = name.getBoundingClientRect().width;
    if (room && room < least - 1) problems.push(`squeezed into ${Math.round(room)}px: "${name.textContent.slice(0, 40)}"`);
  }
  const spill = document.documentElement.scrollWidth - limit;
  if (spill > 0) problems.push(`the page is ${spill}px too wide`);
  return { problems: [...new Set(problems)], lines };
}"""

# A new width is drawn a frame or two after it is asked for.
SETTLED = """(width) => innerWidth === width && new Promise((done) =>
  requestAnimationFrame(() => requestAnimationFrame(() => done(true))))"""

# Where everything on the page stands, once nothing has moved for some frames.
PLACES = """() => new Promise((done) => {
  let last = '', same = 0;
  const look = () => {
    const boxes = [...document.querySelectorAll('main *')].map((node) => {
      const { left, top, width, height } = node.getBoundingClientRect();
      return `${node.tagName} ${node.id || node.getAttribute('class') || ''} ${[left, top, width, height].map(Math.round)}`;
    });
    same = boxes.join() === last ? same + 1 : 0;
    last = boxes.join();
    if (same === 6) done(boxes); else requestAnimationFrame(look);
  };
  look();
})"""

# What a finger is to hit: a button, a link, a fold, and an answer with the words beside it.
TARGETS = ".content-wrap :is(button, a, summary, label:has(input)):not(dialog:not([open]) *)"
SMALL_TARGETS = (
    "() => [...document.querySelectorAll('"
    + TARGETS
    + """')]
  .map((node) => [node.dataset.key || node.id || node.textContent.trim() || node.getAttribute('aria-label'), node.getBoundingClientRect()])
  .filter(([, box]) => box.width > 1 && (box.width < 43.5 || box.height < 43.5))
  .map(([name, box]) => `${name}: ${box.width.toFixed(1)} x ${box.height.toFixed(1)}`)"""
)

# The small table beside the chosen week: every line of it in one piece. The name of a term stands on
# one line, each figure inside its own cell, and no two cells of a row lie on each other.
TABLE = r"""() => {
  const table = document.querySelector('#stpPane .stp-cmp'), problems = [];
  const drawn = (node) => {
    const words = document.createTreeWalker(node, NodeFilter.SHOW_TEXT), lines = [];
    while (words.nextNode()) {
      const range = document.createRange();
      range.selectNodeContents(words.currentNode);
      lines.push(...range.getClientRects());
    }
    return lines.filter((line) => line.width);
  };
  const edge = table.parentElement.getBoundingClientRect();
  if (table.scrollWidth > table.parentElement.clientWidth) problems.push('the table is wider than its place');
  for (const row of table.rows) {
    const cells = [...row.cells].filter((cell) => cell.textContent.trim() && cell.checkVisibility());
    for (const cell of cells) {
      const box = cell.getBoundingClientRect();
      for (const line of drawn(cell)) {
        if (line.left < box.left - 1 || line.right > box.right + 1 || line.left < edge.left - 1 || line.right > edge.right + 1) problems.push(`"${cell.textContent}" is not whole`);
      }
    }
    const name = row.cells[0];
    if (name.scope === 'row') {
      const middles = drawn(name).filter((line) => line.height > 4).map((line) => line.top + line.height / 2);
      if (Math.max(...middles) - Math.min(...middles) > 9) problems.push(`"${name.textContent}" stands on two lines`);
    }
  }
  const terms = [...table.tBodies].at(-1).querySelectorAll('tr:not(.stp-each)');
  return { problems: [...new Set(problems)], terms: [...terms].map((row) => [...row.cells].slice(0, 2).map((cell) => cell.textContent.replace(/\s+/g, ' ').trim())) };
}"""

UNREADABLE = (
    "() => {"
    + MEASURE
    + r"""
  const weak = []; let checked = 0;
  const open = document.querySelector('dialog[open]');
  for (const el of (open || document).querySelectorAll(open ? '*' : '.content-wrap *, .ux-info-words')) {
    if (!ownText(el) || !shown(el) || el.closest('.sr-only, svg, :disabled')) continue;
    const found = contrastOf(el);
    if (found === null) { weak.push(`${label(el)}: cannot be measured`); continue; }
    checked += 1;
    const style = getComputedStyle(el), size = parseFloat(style.fontSize);
    const large = size >= 24 || (size >= 18.66 && +style.fontWeight >= 700);
    if (found < (large ? 3 : 4.5)) weak.push(`${label(el)}: ${found}:1`);
  }
  return { weak: [...new Set(weak)], checked };
}"""
)

# How far below its line a letter of the page's title may hang before something cuts it, in parts of
# the letter size. Measured, not looked at: the font whose letters hang lowest is not loaded here.
ROOM_BELOW_TITLE = """() => {
  const title = document.querySelector('.page-header-module');
  const line = document.createElement('span');
  line.style.cssText = 'display: inline-block; inline-size: 0; block-size: 0;';
  title.append(line);
  const base = line.getBoundingClientRect().bottom;
  line.remove();
  const cuts = [];
  for (let up = title; up !== document.body; up = up.parentElement)
    if (getComputedStyle(up).overflowY !== 'visible') cuts.push(up.getBoundingClientRect().bottom);
  return (Math.min(...cuts) - base) / parseFloat(getComputedStyle(title).fontSize);
}"""

# Where the keyboard is, and whether that is to be seen: an answer shows it on its whole box.
FOCUS = """() => {
  const node = document.activeElement, style = getComputedStyle(node.closest('.stp-way2:has(input:focus)') || node);
  return { key: node.dataset.key || node.id, ring: style.outlineStyle !== 'none' && parseFloat(style.outlineWidth) > 0 };
}"""


# Where the parts of the first step stand.
PARTS = """() => {
  const box = (node) => { const { left, right, top, bottom, width } = node.getBoundingClientRect(); return { left, right, top, bottom, width }; };
  const one = (name) => box(document.querySelector(name));
  const [mine, others] = [...document.querySelectorAll('#stpLists > div')].map(box);
  const answers = [...document.querySelectorAll('.stp-way2')].map(box);
  return { mine, others, lists: one('#stpLists'), ask: one('#stpAsk'), week: one('#stpWeek'),
    rows: new Set(answers.map((answer) => Math.round(answer.top))).size };
}"""

# Whether a list shows the node, as far as it is higher than its place.
IN_ITS_LIST = """(node) => {
  const own = node.getBoundingClientRect(), list = document.getElementById('stpLists').getBoundingClientRect();
  return own.height > 0 && own.top >= list.top - 0.5 && own.bottom <= list.bottom + 0.5;
}"""

# Whether the word before the online classes ends where their first day begins.
ONLINE_WHOLE = """() => {
  const range = document.createRange(), day = document.querySelector('#stpRoot .wk-vl').getBoundingClientRect();
  range.selectNodeContents(document.querySelector('#stpRoot .wk-onl'));
  const word = range.getBoundingClientRect();
  return word.width > 0 && (document.documentElement.dir === 'rtl' ? word.left >= day.left : word.right <= day.right);
}"""
# A note of the page, and what a finger meets anywhere on it.
NOTE = """(name) => {
  const note = document.querySelector(name), link = note.querySelector('a.btn'), sign = link.querySelector('svg');
  const box = note.getBoundingClientRect(), own = sign.getBoundingClientRect(), style = getComputedStyle(link);
  const points = [[6, 8], [box.width / 2, box.height / 2], [box.width - 6, box.height - 8], [30, box.height / 2]];
  return {
    missed: points.filter(([x, y]) => !link.contains(document.elementFromPoint(box.left + x, box.top + y))),
    boxed: parseFloat(style.borderTopWidth) > 0 || style.backgroundColor !== 'rgba(0, 0, 0, 0)',
    // From the end of the line: the left edge where the words run from the right.
    toEnd: document.documentElement.dir === 'rtl' ? own.left : innerWidth - own.right,
    turned: getComputedStyle(sign).transform,
  };
}"""
# The classes on campus whose end is not in sight.
NO_END = """() => [...document.querySelectorAll('#stpRoot .wk-b:not(.wk-b--on)')].filter((box) => {
  const time = box.querySelector('.wk-b3'), end = time.querySelector('bdi > :last-child').getBoundingClientRect();
  return !end.width || (end.top + end.bottom) / 2 > time.getBoundingClientRect().bottom;
}).map((box) => box.dataset.code)"""


class StudentPlannerBrowserTests(StaticLiveServerTestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls._pw = playwright_api.sync_playwright().start()
        cls.browser = cls._pw.chromium.launch()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.browser.close()
        cls._pw.stop()
        super().tearDownClass()

    def setUp(self) -> None:
        self.contexts: list = []
        self.addCleanup(self._close)
        self.world = sp.build_world()
        # A code as long as the university's longest, and a section with a two-figure number.
        sp.add_course("STAT201", name="APPLIED STATISTICS")
        sp.hold(
            sp.add_section("STAT201", "M28", (("TUE", "08:00", "08:50"), ("THU", "09:00", "10:40")))
        )
        sp.record("STAT201", "studying")
        self.session = sp.student_client().cookies[settings.SESSION_COOKIE_NAME].value

    def _close(self) -> None:
        try:
            while self.contexts:
                self.contexts.pop().close()
        finally:
            wait_for_live_server(self.server_thread)

    def _open(
        self,
        language: str = "en",
        *,
        width: int = 1440,
        theme: str = "light",
        touch: bool = False,
        still: bool = True,
    ):
        """A new plan of the made-up student, in a browser of their own."""
        page = self._new_page(language, width=width, theme=theme, touch=touch)
        page.goto(self.live_server_url + reverse("student_planner_start"))
        self._ready(page)
        # A size measured halfway through its own animation is no size. The buttons' own rule is
        # `!important` too: `:not(#_)` outranks it.
        if still:
            page.add_style_tag(
                content="*:not(#_), *:not(#_)::before, *:not(#_)::after"
                " { transition: none !important; animation: none !important; }"
            )
        self.assertEqual(page.evaluate("document.documentElement.dataset.theme"), theme)
        return page

    def _new_page(
        self, language: str, *, width: int = 1440, theme: str = "light", touch: bool = False
    ):
        """A browser with the made-up student signed in, and no plan yet."""
        self._close()
        with live_server_paused(self.server_thread):
            PlannerDraft.objects.all().delete()
        context = self.browser.new_context(
            locale="ar" if language == "ar" else "en-US",
            extra_http_headers={"Accept-Language": language},
            viewport={"width": width, "height": 900},
            has_touch=touch,
            color_scheme=theme,
            reduced_motion="reduce",
            permissions=["clipboard-read", "clipboard-write"],
        )
        self.contexts.append(context)
        context.add_cookies(
            [
                {"name": name, "value": value, "url": self.live_server_url}
                for name, value in (
                    (settings.SESSION_COOKIE_NAME, self.session),
                    (settings.LANGUAGE_COOKIE_NAME, language),
                )
            ]
        )
        context.add_init_script(
            f"try {{ localStorage.setItem('student-theme', '{theme}'); }} catch (e) {{}}"
        )
        context.add_init_script(WIDE_FONTS)
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        self.addCleanup(lambda: self.assertEqual(errors, []))
        return page

    def _ready(self, page) -> None:
        page.wait_for_selector('#stpRoot[data-state="ready"]')

    def _press(self, page, *keys: str) -> None:
        for key in keys:
            # The buttons that choose a section come with the third answer.
            if key.startswith("section:") and not page.locator(f'[data-key="{key}"]').count():
                self._press(page, "mode:each")
            page.locator(f'#stpRoot [data-key="{key}"]').click()

    def _to_courses(self, page) -> None:
        """Back to the first step: by its name in the bar, or by the arrow a phone has there."""
        page.locator("#stpStepCourses:visible, #stpBack:visible").click()
        expect(page.locator("#stpCourses")).to_be_visible()

    def _show(self, page) -> None:
        self._press(page, "show")
        expect(page.locator("#stpTabs")).to_be_visible()
        expect(page.locator("#stpShow")).to_have_attribute("aria-busy", "false")

    def _misfits(self, page, state: str) -> list[str]:
        """What is cut, runs off the page or is too small for a finger here, at any width."""
        found = []
        for width in EVERY_WIDTH:
            self._at(page, width)
            seen = page.evaluate(LAYOUT)
            self.assertGreater(seen["lines"], 20, "the page was not there to measure")
            week = page.evaluate(WEEK_FAULTS, "#stpRoot")["faults"]
            small = page.evaluate(SMALL_TARGETS) if width in NARROW else []
            found += [f"{state}, {width}: {problem}" for problem in seen["problems"] + week + small]
        return found

    def test_nothing_is_cut_and_every_control_can_be_hit(self) -> None:
        wrong: list[str] = []
        for language in ("en", "ar"):
            page = self._open(language)
            m2 = self.world.id_of("SP202", "M2")
            self._press(page, "blocked")
            wrong += self._misfits(page, f"{language}: the courses that cannot be added")
            self._press(page, "add:SP211", "add:SP212", "section:SP202")
            wrong += self._misfits(page, f"{language}: choosing a section")
            self._press(page, f"choice:SP202:{m2}", "drop:SP203", "section:SP211")
            wrong += self._misfits(page, f"{language}: a plan with every kind of change")
            page.keyboard.press("Escape")
            self._show(page)
            wrong += self._misfits(page, f"{language}: a timetable")
            self._to_courses(page)
            self._press(page, "keep:SP203", "section:SP202", "choice:SP202:any")
            self._show(page)
            self._press(page, "tab:2")
            wrong += self._misfits(page, f"{language}: a course left out")
            self._press(page, "tab:held")
            wrong += self._misfits(page, f"{language}: the held week")
            self._to_courses(page)
            self._press(page, "remove:SP211", "section:SP202", "choice:SP202:keep", "show")
            expect(page.locator("#stpOutcome")).to_be_visible()
            wrong += self._misfits(page, f"{language}: no timetable fits")
        self.assertEqual(wrong, [], "\n".join(["", *wrong]))

    def _out_of_sight(self, page, state: str, *, long: str = "") -> list[str]:
        """What is not in sight, or not whole, in the window of any computer. A list may scroll
        alone in a small one, and ``long``, which has more in it here than usual, in any."""
        wrong = []
        for width, height in WINDOWS:
            page.set_viewport_size({"width": width, "height": height})
            page.wait_for_function(SETTLED, arg=width)
            seen = page.evaluate(SIGHT)
            self.assertGreater(seen["lines"], 12, "the page was not there to look at")
            at = f"{state}, {width} x {height}"
            week = page.evaluate(WEEK_FAULTS, "#stpRoot")["faults"]
            wrong += [f"{at}: {fault}" for fault in seen["faults"] + week]
            if width >= ROOMY[0] and height >= ROOMY[1] and set(seen["scrolls"]) - {long}:
                wrong.append(f"{at}: these scroll: {seen['scrolls']}")
        page.set_viewport_size({"width": 1440, "height": 900})
        page.wait_for_function(SETTLED, arg=1440)
        return wrong

    def test_the_courses_are_in_sight_as_a_whole_on_any_computer(self) -> None:
        # With its nine hours the student is over the limit.
        sp.add_course("SP220", name="FIELD PROJECT", hours=9)
        project = sp.add_section("SP220", "M1", (("THU", "11:00", "12:40"),))
        wrong: list[str] = []
        for language, theme in (("en", "light"), ("ar", "dark")):
            page = self._open(language, theme=theme)
            wrong += self._out_of_sight(page, f"{language}: the courses")
            self._press(page, "add:SP211", "drop:SP203", "section:SP202")
            wrong += self._out_of_sight(page, f"{language}: a menu of sections", long="stpLists")
            page.keyboard.press("Escape")
            self._press(page, "blocked")
            wrong += self._out_of_sight(page, f"{language}: all courses", long="stpLists")
            # No timetable has it as long as the sections stay, and the page says what would help.
            self._press(page, "blocked", "mode:keep", "keep:SP203", "remove:SP211", "add:SP212")
            self._press(page, "show")
            expect(page.locator("#stpOutcome")).to_be_visible()
            wrong += self._out_of_sight(page, f"{language}: no timetable fits")
            self._press(page, "add:SP220")
            expect(page.locator('#stpLine > [data-of="over"]')).to_be_visible()
            wrong += self._out_of_sight(page, f"{language}: over the limit of hours")
        # Registered with it: no line about the hours is longer.
        with live_server_paused(self.server_thread):
            sp.hold(project)
            sp.record("SP220", "studying")
        for language, words in (("en", "You can still exchange"), ("ar", "يمكن استبدال")):
            page = self._open(language)
            expect(page.locator("#stpLine")).to_contain_text(words)
            wrong += self._out_of_sight(page, f"{language}: registered above the limit")
        self.assertEqual(wrong, [], "\n".join(["", *wrong]))

    def test_the_measure_sees_a_full_stop_that_is_there_and_a_line_that_is_not(self) -> None:
        """A full stop with nothing beside it is less than a pixel high in small letters."""
        page = self.browser.new_page()
        self.addCleanup(page.close)
        page.set_content(
            '<main style="font: 6px sans-serif"><p style="overflow: hidden">Over the <b>limit</b>.</p>'
            '<p style="overflow: hidden; height: 0">Nobody sees this</p></main>'
        )
        self.assertEqual(page.evaluate(SIGHT)["faults"], ['"Nobody sees this" is not shown'])

    def test_the_timetables_are_in_sight_as_a_whole_on_any_computer(self) -> None:
        # As English is taught, four days a week: no other class time takes as many words.
        sp.add_course("ENGL214", hours=2)
        for label, hour in (("M28", 12), ("M29", 16)):
            days = ("SUN", "MON", "TUE", "WED")
            classes = tuple((day, f"{hour}:00", f"{hour}:50") for day in days)
            sp.add_section("ENGL214", label, classes)
        wrong: list[str] = []
        for language, theme in (("en", "dark"), ("ar", "light")):
            page = self._open(language, theme=theme)
            self._press(page, "add:SP211", "add:SP212", "add:ENGL214", "mode:any")
            self._show(page)
            wrong += self._out_of_sight(page, f"{language}: a timetable")
            self._press(page, "tab:held")
            wrong += self._out_of_sight(page, f"{language}: the held week")
            self._to_courses(page)
            self._press(page, "mode:keep")
            self._show(page)
            expect(page.locator("#stpOutcome")).to_be_visible()
            # Four timetables and the held one, under what would let the course in.
            wrong += self._out_of_sight(
                page, f"{language}: a course in no timetable", long="stpTabs"
            )
        self.assertEqual(wrong, [], "\n".join(["", *wrong]))

    def test_what_stands_above_the_work_leaves_it_room_in_a_low_window(self) -> None:
        """The courses that fit nowhere then scroll alone: where the keyboard reaches them, and
        never less than a line and a half of them in sight."""
        page = self._open()
        self._press(page, "add:SP211", "add:SP212")
        self._show(page)
        answer = page.locator("#stpOutcome")
        for width, height, scrolls in ((1440, 900, False), (1280, 500, False), (1280, 440, True)):
            page.set_viewport_size({"width": width, "height": height})
            page.wait_for_function(SETTLED, arg=width)
            with self.subTest(height=height):
                kept, high = answer.evaluate(
                    "(e) => [e.scrollHeight - e.clientHeight, e.clientHeight]"
                )
                self.assertEqual(kept > 0, scrolls)
                self.assertGreater(high, 36)
                expect(answer).to_have_attribute("tabindex", "0" if scrolls else "-1")
                self.assertGreater(page.locator("#stpPane").bounding_box()["height"], 260)

    def test_the_page_is_the_same_however_the_window_came_to_its_size(self) -> None:
        """The script measures what fits. For someone who wants no motion the site gives every change
        of every element a moment of its own, and a size measured in it is the old one."""
        for language, height, step in (
            ("en", 585, "timetables"),
            ("en", 585, "courses"),
            ("ar", 614, "courses"),
        ):
            page = self._open(language, still=False)
            self._press(page, "add:SP211", "add:SP212", "mode:any")
            if step == "timetables":
                self._show(page)
            seen = []
            for before in ((768, 1024), (2560, 1300), (1100, 500)):
                for size in (before, (1280 if language == "en" else 1093, height)):
                    self._at(page, *size)
                    boxes = page.evaluate(PLACES)
                seen.append(boxes)
            with self.subTest(language=language, step=step):
                self.assertEqual(seen[0], seen[1])
                self.assertEqual(seen[0], seen[2])

    def test_a_window_too_low_to_work_in_scrolls_as_a_page(self) -> None:
        """With the next thing to do in sight, and nothing over the last line of the page."""
        page = self._open()
        self._press(page, "add:SP211", "mode:any")
        for step in ("courses", "timetables"):
            if step == "timetables":
                self._show(page)
            self._at(page, 1280, 340)
            seen = page.evaluate(
                """() => {
                  const main = document.querySelector('main');
                  main.scrollTop = 99999;
                  const box = (node) => node.getBoundingClientRect();
                  const bar = [...document.querySelectorAll('.stp-bar')].find((node) => !node.hidden);
                  return { down: main.scrollTop, bar: box(bar).bottom, foot: box(main).bottom,
                    room: box(document.getElementById(document.getElementById('stpRoot').dataset.step === 'courses' ? 'stpLists' : 'stpPane')).height };
                }"""
            )
            with self.subTest(step=step):
                self.assertGreater(seen["down"], 0, "the page is cut")
                self.assertAlmostEqual(
                    seen["bar"], seen["foot"], delta=1, msg="the page ends with it"
                )
                self.assertGreater(seen["room"], 220, "there is no room to work in")
            page.set_viewport_size({"width": 1440, "height": 900})

    def test_the_timetables_scroll_alone_where_they_do_not_all_fit_and_the_chosen_one_is_in_sight(
        self,
    ) -> None:
        """Under each other on a computer, side by side on a phone, and a screen reader says so."""
        whole = """() => {
          const list = document.getElementById('stpTabs').getBoundingClientRect();
          const card = document.querySelector('.stp-card[aria-selected="true"]').getBoundingClientRect();
          return card.top >= list.top - 0.5 && card.bottom <= list.bottom + 0.5 && card.left >= list.left - 0.5 && card.right <= list.right + 0.5;
        }"""
        for language in ("en", "ar"):
            page = self._open(language)
            self._press(page, "add:SP211", "add:SP212", "mode:any")
            self._show(page)
            tabs, cards = page.locator("#stpTabs"), page.locator("#stpTabs .stp-card")
            self._at(page, 2560, 1300)
            self.assertGreater(cards.count(), 4, "there is nothing to scroll for")
            self.assertEqual(page.evaluate(SIGHT)["scrolls"], {})
            expect(tabs).to_have_attribute("aria-orientation", "vertical")
            first, last = cards.first, cards.last
            self.assertLess(first.bounding_box()["y"] + 40, last.bounding_box()["y"])
            # The held week stands last, and is chosen here where all of them are in sight.
            last.click()
            for width, height, way in (
                (1280, 500, "vertical"),
                (390, 844, "horizontal"),
                (320, 600, "horizontal"),
            ):
                self._at(page, width, height)
                with self.subTest(language=language, width=width):
                    expect(tabs).to_have_attribute("aria-orientation", way)
                    self.assertTrue(page.evaluate(whole), "the chosen one is out of sight")
                    self.assertFalse(
                        first.evaluate(
                            "(e) => e.contains(document.elementFromPoint("
                            "...['x', 'y'].map((p) => e.getBoundingClientRect()[p] + 9))) "
                        ),
                        "all of them fit, and nothing was asked",
                    )
                    page.keyboard.press("Home")
                    expect(cards.first).to_have_attribute("aria-selected", "true")
                    self.assertTrue(page.evaluate(whole), "the keyboard went out of sight")
                    page.keyboard.press("End")
                    self.assertTrue(page.evaluate(whole))

    def _at(self, page, width: int, height: int = 900) -> None:
        page.set_viewport_size({"width": width, "height": height})
        page.wait_for_function(SETTLED, arg=width)

    def test_the_courses_stand_in_one_column_and_the_week_has_the_rest(self) -> None:
        """The student's own on top and the others under them; the question and the week held now
        beside both, without a press."""
        for language in ("en", "ar"):
            page = self._open(language)
            for width, height in WINDOWS:
                self._at(page, width, height)
                seen = page.evaluate(PARTS)
                mine, others, lists, week = (seen[n] for n in ("mine", "others", "lists", "week"))
                with self.subTest(language=language, width=width, height=height):
                    for side in ("left", "right"):
                        self.assertAlmostEqual(mine[side], others[side], delta=0.5)
                    self.assertLessEqual(mine["bottom"], others["top"] + 0.5)
                    first, then = (lists, week) if language == "en" else (week, lists)
                    self.assertGreaterEqual(then["left"], first["right"] - 0.5)
                    self.assertLessEqual(lists["width"], 0.41 * (then["right"] - first["left"]))
                    self.assertLessEqual(seen["ask"]["bottom"], week["top"])
                    if width >= 1440:
                        self.assertEqual(seen["rows"], 1, "the three answers stand on one line")
                    expect(page.locator('#stpRoot [data-key="week"]')).to_be_hidden()

    def test_a_student_without_a_course_has_the_step_in_sight_too(self) -> None:
        """There is no week to show: the two lists stand beside each other."""
        sp.add_student(4777009)
        client = sp.student_client(4777009)
        self.session = client.cookies[settings.SESSION_COOKIE_NAME].value
        wrong: list[str] = []
        for language, theme in (("en", "dark"), ("ar", "light")):
            page = self._open(language, theme=theme)
            wrong += self._out_of_sight(page, f"{language}: no course yet")
            mine, others = (page.locator("#stpLists > div").nth(i).bounding_box() for i in (0, 1))
            first, then = (mine, others) if language == "en" else (others, mine)
            self.assertLessEqual(first["x"] + first["width"], then["x"] + 0.5)
            # Both go down to the bar at the foot, and what can be added begins at the top.
            self.assertAlmostEqual(
                mine["y"] + mine["height"], others["y"] + others["height"], delta=0.5
            )
            self.assertAlmostEqual(
                others["y"], page.locator("#stpMine").bounding_box()["y"], delta=0.5
            )
            self._press(page, "add:SP211", "add:SP212", "mode:each")
            wrong += self._out_of_sight(page, f"{language}: two courses added")
        self.assertEqual(wrong, [], "\n".join(["", *wrong]))

    def test_the_bar_stands_at_the_foot_of_a_page_shorter_than_the_window(self) -> None:
        """At the thumb, over the five places of a phone, however few the courses are."""
        sp.add_student(4777009)
        self._as(4777009)
        page = self._open()
        for width, height in ((390, 1200), (820, 1180)):
            self._at(page, width, height)
            with self.subTest(width=width):
                lists = page.locator("#stpCourses").bounding_box()
                bar, tabs = page.locator("#stpGo").bounding_box(), page.locator("#tabBar")
                foot = tabs.bounding_box()["y"] if tabs.is_visible() else height
                self.assertEqual(tabs.is_visible(), width < 769)
                self.assertAlmostEqual(bar["y"] + bar["height"], foot, delta=1)
                self.assertLess(
                    lists["y"] + lists["height"], bar["y"] - 40, "the page is not short"
                )

    def _more_courses(self) -> None:
        """Eight more that can be added, as an ordinary student has them."""
        for n in range(8):
            sp.add_course(f"SP50{n}", name="PRINCIPLES OF AN ORDINARY COURSE")
            sp.add_section(f"SP50{n}", "M1", (("SUN", "13:00", "14:15"),))

    def test_the_courses_stand_closer_only_where_they_would_not_all_be_in_sight(self) -> None:
        self._more_courses()
        for language in ("en", "ar"):
            page = self._open(language)
            lists = page.locator("#stpLists")
            tight = "(list) => list.hasAttribute('data-tight')"
            scrolls = "(list) => list.scrollHeight > list.clientHeight + 1"
            needed = """(list) => {
              const closer = list.toggleAttribute('data-tight', false) || list.scrollHeight > list.clientHeight + 1;
              list.toggleAttribute('data-tight', closer);
              return closer;
            }"""
            places = "(list) => [...list.querySelectorAll('#stpPlan > li, #stpAvailable > li')].map((row) => row.offsetTop)"
            seen = {}
            for height in range(1200, 480, -40):
                self._at(page, 1440, height)
                seen[height] = (lists.evaluate(tight), lists.evaluate(scrolls))
                with self.subTest(language=language, height=height):
                    self.assertEqual(seen[height][0], lists.evaluate(needed))
            with self.subTest(language=language):
                self.assertEqual(seen[1200], (False, False))
                self.assertIn((True, False), seen.values(), "it helps in no window")
                self.assertEqual(seen[520], (True, True))
                self.assertNotIn(
                    (False, True), seen.values(), "a list scrolls that could be closer"
                )
                self.assertEqual(
                    sorted(seen.values()), [seen[height] for height in seen], "on and off"
                )
                # What is unfolded at the end of them moves none of them, and comes into sight.
                self._at(page, 1440, min(height for height in seen if seen[height][0] is False))
                before = lists.evaluate(places)
                self._press(page, "blocked")
                self.assertTrue(page.locator("#stpBlocked > li").first.evaluate(IN_ITS_LIST))
                self._at(page, 1442, page.viewport_size["height"])
                self.assertEqual((lists.evaluate(tight), lists.evaluate(places)), (False, before))

    def test_to_choose_the_sections_oneself_shows_where(self) -> None:
        """The buttons stand in the list, which may be scrolled elsewhere, or higher on a phone."""
        self._more_courses()
        page = self._open()
        self._at(page, 1280, 500)
        lists = page.locator("#stpLists")
        self.assertGreater(lists.evaluate("(l) => (l.scrollTop = l.scrollHeight, l.scrollTop)"), 40)
        self._press(page, "mode:each")
        self.assertTrue(page.locator("#stpPlan .stp-sec").first.evaluate(IN_ITS_LIST))
        page = self._open("ar", width=390)
        page.locator("#stpAsk").scroll_into_view_if_needed()
        self._press(page, "mode:each")
        expect(page.locator("#stpPlan .stp-sec").first).to_be_in_viewport(ratio=1)

    def test_the_sections_of_a_course_are_whole_in_their_list_under_its_row_in_a_low_window(
        self,
    ) -> None:
        """A course in no timetable is named above the work, or a student without a course has the
        question over the list: it is lower than usual. The sections still end inside it, and the
        row that says whose they are stays over them."""
        for n in range(8):
            sp.add_section("SP211", f"M{n + 11}", (("THU", f"{n + 9:02}:00", f"{n + 9:02}:50"),))
        row_in_sight = """(row) => {
          const scrolls = ({ display, overflowY }) => display !== 'contents' && overflowY === 'auto';
          let list = row;
          while (!scrolls(getComputedStyle(list))) list = list.parentElement;
          return row.querySelector('bdi').getBoundingClientRect().top >= list.getBoundingClientRect().top - 1;
        }"""
        sp.add_student(4777009)
        for language, sid in (("en", sp.SID), ("ar", sp.SID), ("ar", 4777009)):
            self._as(sid)
            page = self._open(language)
            self._press(page, "add:SP211", "add:SP212")
            if sid == sp.SID:
                self._show(page)
                self._to_courses(page)
                expect(page.locator("#stpOutcome")).to_be_visible()
            self._press(page, "mode:each")
            row = page.locator('#stpPlan > li:has([data-key="section:SP211"])')
            for width, height in ((1280, 585), (1093, 614), (1280, 500)):
                self._at(page, width, height)
                with self.subTest(language=language, held=sid == sp.SID, height=height):
                    self._press(page, "section:SP211")
                    menu = page.locator('[role="menu"]')
                    self.assertGreater(
                        menu.evaluate("(e) => e.scrollHeight - e.clientHeight"), 0, "too few"
                    )
                    self.assertEqual(page.evaluate(SIGHT)["faults"], [])
                    self.assertTrue(row.evaluate(row_in_sight), "whose sections are these?")
                    page.keyboard.press("End")
                    self.assertEqual(page.evaluate(SIGHT)["faults"], [])
                    self.assertTrue(row.evaluate(row_in_sight), "gone with the last section")
                    page.keyboard.press("Escape")
                    expect(menu).to_have_count(0)

    def test_the_week_held_now_is_unfolded_by_a_press_where_it_stands_under_the_courses(
        self,
    ) -> None:
        page = self._open(width=390)
        week, fold = page.locator("#stpWeek"), page.locator('#stpRoot [data-key="week"]')
        expect(week).to_be_hidden()
        expect(fold).to_have_attribute("aria-expanded", "false")
        # On a computer it is in sight of itself, which is no word of the student's.
        self._at(page, 1440)
        expect(week).to_be_visible()
        expect(fold).to_be_hidden()
        self._at(page, 768)
        expect(week).to_be_hidden()
        fold.click()
        expect(week).to_be_visible()
        # What the student says holds in any window, and after a choice.
        self._press(page, "add:SP211")
        self._at(page, 1440)
        self._at(page, 390)
        expect(week).to_be_visible()
        expect(fold).to_have_attribute("aria-expanded", "true")
        # A computer that prints shows it without the button, in the width of a sheet.
        gap = fold.evaluate(
            """(fold) => { fold.hidden = true;
              return fold.nextElementSibling.getBoundingClientRect().top - document.querySelector('#stpAsk').getBoundingClientRect().bottom; }"""
        )
        self.assertGreater(gap, 16)

    def test_a_class_says_when_it_ends_in_the_narrowest_week_of_a_computer(self) -> None:
        """But one of fifty minutes, between the timetables and what they come to in a small window:
        there it says its code and its section."""
        for language in ("en", "ar"):
            page = self._open(language)
            for step in ("courses", "timetables"):
                if step == "timetables":
                    self._press(page, "add:SP211", "mode:any")
                    self._show(page)
                for width in (1093, 1152, 1206, 1280, 1320, 1440):
                    for height in (614, 860):
                        self._at(page, width, height)
                        small = step == "timetables" and width < 1206 and height < 860
                        with self.subTest(language=language, step=step, width=width, height=height):
                            self.assertLessEqual(
                                set(page.evaluate(NO_END)), {"STAT201"} if small else set()
                            )
            # The name of the week gives its line too, and has it again where there is room.
            name = page.locator("#stpPane .wk h3")
            for size, there in (((1093, 614), False), ((1440, 860), True)):
                self._at(page, *size)
                self.assertEqual(name.bounding_box()["width"] > 2, there)

    def test_what_a_name_means_shows_beside_its_sign_and_goes_away_again(self) -> None:
        for language, size in (
            ("en", (1440, 900)),
            ("ar", (1093, 614)),
            ("ar", (390, 844)),
            ("en", (320, 640)),
        ):
            page = self._open(language, width=size[0], touch=size[0] in NARROW)
            self._at(page, *size)
            self._press(page, "add:SP211")
            # What the page is for, the three answers and the seats; then the page and the estimate.
            # A phone has the page's own in the first step alone.
            for step, count in (("courses", 5), ("timetables", 1 if size[0] in NARROW else 2)):
                if step == "timetables":
                    self._show(page)
                signs = page.locator(".content-wrap .ux-info:visible")
                self.assertEqual(signs.count(), count, step)
                for sign in signs.all():
                    # The keyboard comes to it from what stands before it.
                    sign.focus()
                    page.keyboard.press("Shift+Tab")
                    page.evaluate(
                        """() => { document.querySelector('[data-before]')?.removeAttribute('data-before');
                          document.activeElement.setAttribute('data-before', ''); }"""
                    )
                    with self.subTest(
                        language=language, size=size, sign=sign.get_attribute("aria-label")
                    ):
                        before = page.locator("[data-before]")
                        self.assertEqual(ask_the_sign(page, sign, before), [])

    def test_the_words_of_a_sign_stay_while_the_page_puts_the_keyboard_back(self) -> None:
        """The server answers a press a moment later: the page then draws the courses again, and
        the button the keyboard was on is a new one."""
        page = self._open()
        kept: list = []
        page.route("**/edit/", lambda route: kept.append(route))
        with page.expect_request("**/edit/"):
            self._press(page, "add:SP211")
        page.locator("#stpAsk .ux-info").first.hover()
        expect(page.locator(".ux-info-words")).to_be_visible()
        page.evaluate("document.addEventListener('focusin', () => { window.givenBack = true; })")
        kept[0].continue_()
        page.wait_for_function("window.givenBack")
        page.wait_for_timeout(300)
        expect(page.locator(".ux-info-words")).to_be_visible()

    def test_a_reader_with_larger_letters_has_the_step_in_sight_or_a_page_that_runs_on(
        self,
    ) -> None:
        """Larger letters are a setting of the browser. They take room, and what the window has not
        is found by scrolling: never cut, and never one thing on another."""
        beside = "getComputedStyle(document.getElementById('stpRoot')).getPropertyValue('--stp-beside').trim() === '1'"
        wrong: list[str] = []
        for language, letters in (("en", 20), ("ar", 24)):
            page = self._open(language)
            page.add_style_tag(content=f":root:not(#_) {{ font-size: {letters}px !important; }}")
            self._press(page, "add:SP211", "add:SP212", "mode:each")
            ways = set()
            for step in ("courses", "timetables"):
                if step == "timetables":
                    self._press(page, "mode:any")
                    self._show(page)
                for size in ((1024, 768), (1093, 614), (1366, 650), (1680, 917), (2560, 1300)):
                    self._at(page, *size)
                    ways.add(page.evaluate(beside))
                    seen = page.evaluate(LAYOUT)["problems"]
                    if page.evaluate(beside):
                        seen += page.evaluate(SIGHT)["faults"]
                        lists = (
                            page.locator("#stpLists").bounding_box() if step == "courses" else None
                        )
                        if lists and lists["width"] < 340 * letters / 16 - 1:
                            seen.append(f"the courses have {lists['width']}px")
                    wrong += [f"{language}, {letters}, {step}, {size}: {fault}" for fault in seen]
                self._at(page, 1440)
            self.assertEqual(ways, {True, False})
            # The word for the online classes keeps to its column, whatever the letters.
            page.add_style_tag(content=":root:not(#_) { font-size: 32px !important; }")
            for size in ((1920, 950), (390, 844)):
                self._at(page, *size)
                self.assertTrue(page.evaluate(ONLINE_WHOLE), f"{language}, {size}")
        self.assertEqual(wrong, [], "\n".join(["", *wrong]))

    def test_letters_set_further_apart_get_the_page_that_runs_on(self) -> None:
        page = self._open()
        root = page.locator("#stpRoot")
        self.assertIsNone(root.get_attribute("data-flow"))
        page.add_style_tag(
            content="*:not(#_) { letter-spacing: .12em !important; word-spacing: .16em !important; }"
        )
        # Measured when letters come after the page, and in every window.
        page.evaluate(LETTERS_CAME)
        self.assertIsNotNone(root.get_attribute("data-flow"))
        self._at(page, 1441, 440)
        self.assertIsNotNone(root.get_attribute("data-flow"))
        self.assertGreater(
            page.evaluate(
                "(() => { const main = document.querySelector('main'); return main.scrollHeight - main.clientHeight; })()"
            ),
            0,
        )
        self.assertEqual(page.evaluate(LAYOUT)["problems"], [])

    def test_a_finger_can_hit_every_control_of_a_computer_with_a_touch_screen(self) -> None:
        steps = (
            (
                ("add:SP211", "mode:each", "blocked"),
                {".stp-add", ".stp-x", ".stp-sec", ".stp-fold", ".ux-info", "label", "#stpShow"},
            ),
            (("section:SP202",), {"[role=menuitemradio]"}),
            (
                ("choice:SP202:keep", "mode:keep", "add:SP212", "show"),
                {".stp-card", ".ux-info", ".stp-try", "summary"},
            ),
        )
        for language in ("en", "ar"):
            page = self._open(language, width=1366, touch=True)
            cdp = page.context.new_cdp_session(page)
            coarse = [
                {"name": "pointer", "value": "coarse"},
                {"name": "any-pointer", "value": "coarse"},
            ]
            cdp.send("Emulation.setEmulatedMedia", {"features": coarse})
            self.assertTrue(page.evaluate("matchMedia('(pointer: coarse)').matches"))
            self._long_ways(page)
            for keys, kinds in steps:
                self._press(page, *keys)
                expect(page.locator("#stpShow")).to_have_attribute("aria-busy", "false")
                there = set()
                # And two tablets, where the parts of a step follow one another down the page.
                for width, height in (
                    *((820, 1180), (1024, 768)),
                    *((1180, 820), (1366, 1024), (1536, 703)),
                ):
                    self._at(page, width, height)
                    there |= {k for k in kinds if page.locator(f"#stpRoot {k}:visible").count()}
                    self.assertTrue(page.locator(".stp-step:visible").count())
                    with self.subTest(language=language, after=keys, width=width, height=height):
                        self.assertEqual(page.evaluate(SMALL_TARGETS), [])
                        if width > 1100:
                            self.assertEqual(page.evaluate(SIGHT)["faults"], [])
                self.assertEqual(there, kinds, "it was not there to be hit")

    def test_the_week_is_laid_out_once_for_a_window(self) -> None:
        """Not again and again to find out how high it would like to be: every class of it measures
        itself each time, and a page that takes a second to answer a press shows nothing wrong in a
        picture. The browser's own count of its work says it, whatever the speed of the machine:
        each class twice, since the week is a column that hands the height left to its drawing. In
        a row that asks for the week's own height it is four times or more."""
        page = self._open()
        self._press(page, "add:SP211", "add:SP212", "mode:any")
        self._show(page)
        cdp = page.context.new_cdp_session(page)
        cdp.send("Performance.enable")

        def work() -> int:
            counts = cdp.send("Performance.getMetrics")["metrics"]
            return next(count["value"] for count in counts if count["name"] == "RecalcStyleCount")

        classes = page.locator("#stpPane .wk-b").count()
        self.assertGreater(classes, 6)
        before = work()
        page.evaluate(
            """() => { const main = document.querySelector('main');
              for (let i = 1; i <= 10; i += 1) { main.style.blockSize = `${880 - 20 * i}px`; main.scrollHeight; } }"""
        )
        self.assertLess((work() - before) / 10, 2.6 * classes)

    def test_the_arabic_title_keeps_the_dots_below_its_letters_on_a_phone(self) -> None:
        for width in PHONES:
            with self.subTest(width=width):
                page = self._open("ar", width=width)
                self.assertEqual(page.locator("h1").inner_text().strip(), "اختيار المقررات")
                # The letters that hang lowest reach 0.43 below the line in the site's own font.
                self.assertGreater(page.evaluate(ROOM_BELOW_TITLE), 0.4)

    def _way_of(self, page, length: int) -> None:
        """From here on every timetable of this page leads to graduation in ``length`` terms."""
        way = [
            {
                "academic_year": sp.YEAR if n < 2 else str(int(sp.YEAR) + n // 2),
                "term": 1 + n % 2,
                "credits": 0 if n == 1 else 18,
                "waiting": n == 1,
            }
            for n in range(length)
        ]

        def longer(route) -> None:
            response = route.fetch()
            reply = response.json()
            for option in reply["alternatives"]:
                option["graduation"]["by_term"] = way
            route.fulfill(response=response, json=reply)

        page.unroute("**/generate/")
        page.route("**/generate/", longer)

    def test_every_term_to_graduation_has_a_whole_line(self) -> None:
        """A first-year student's way is twelve terms, one who repeats courses has more."""
        wrong: list[str] = []
        for language, term in (("en", "Term {}, {}"), ("ar", "الفصل {}، {}")):
            page = self._open(language)
            self._press(page, "add:SP211")
            for length in (5, 14):
                self._way_of(page, length)
                self._show(page)
                named = [term.format(1 + n % 2, int(sp.YEAR) + n // 2) for n in range(length)]
                for width in EVERY_WIDTH:
                    self._at(page, width)
                    seen = page.evaluate(TABLE)
                    at = f"{language}, {length} terms, {width}"
                    wrong += [f"{at}: {problem}" for problem in seen["problems"]]
                    self.assertEqual([name for name, _ in seen["terms"]], named, at)
                    # A term in which nothing can be taken is one of waiting, and not of no hours.
                    self.assertEqual(
                        [hours for _, hours in seen["terms"]][:3],
                        ["18", "wait" if language == "en" else "انتظار", "18"],
                    )
                self._at(page, 1440)
                self._to_courses(page)
        self.assertEqual(wrong, [], "\n".join(["", *wrong]))

    def test_every_text_can_be_read_in_light_and_dark(self) -> None:
        for theme in ("light", "dark"):
            page = self._open(theme=theme)
            self._press(page, "add:SP211", "add:SP212", "section:SP202", "choice:SP202:any")
            self._press(page, "blocked")
            self._show(page)
            for state in (
                "the timetables",
                "one that leaves a course out",
                "the held week",
                "the courses",
                "a dropped course and an open menu",
            ):
                if state.startswith("one"):
                    self._press(page, "tab:2")
                elif state.startswith("the held"):
                    self._press(page, "tab:held")
                elif state == "the courses":
                    self._to_courses(page)
                elif state.startswith("a dropped"):
                    self._press(page, "drop:SP203", "section:SP202")
                    page.locator(".stp-way2 > .ux-info").first.hover()
                    expect(page.locator(".ux-info-words")).to_be_visible()
                seen = page.evaluate(UNREADABLE)
                with self.subTest(theme=theme, state=state):
                    self.assertGreater(seen["checked"], 50)
                    self.assertEqual(seen["weak"], [])

    def test_the_whole_way_on_the_keyboard(self) -> None:
        for language, forward in (("en", "ArrowRight"), ("ar", "ArrowLeft")):
            with self.subTest(language=language):
                page = self._open(language)
                keys = page.keyboard

                def at(page=page) -> str:
                    here = page.evaluate(FOCUS)
                    self.assertTrue(here["ring"], f"no sign of the keyboard on {here['key']}")
                    return here["key"]

                def tab_to(key: str, way: str = "Tab", page=page, at=at) -> None:
                    for _ in range(40):
                        page.keyboard.press(way)
                        if page.evaluate(FOCUS)["key"] == key:
                            at()
                            return
                    self.fail(f"{key} cannot be reached with Tab")

                tab_to("add:SP211")
                keys.press("Enter")
                self.assertEqual(at(), "add:SP212")
                keys.press("Enter")
                expect(page.locator("#stpAvailable .stp-add")).to_have_count(0)
                # One question for all the registered courses. The arrows go from answer to answer
                # and give none: on the way to the third the second would be given too.
                answer = page.locator("#stpAsk :checked")
                tab_to("mode:keep")
                keys.press("ArrowUp")
                self.assertEqual(at(), "mode:each")
                keys.press("ArrowDown")
                self.assertEqual(at(), "mode:keep")
                keys.press(forward)
                self.assertEqual(at(), "mode:any")
                keys.press("ArrowDown")
                self.assertEqual(at(), "mode:each")
                expect(answer).to_have_attribute("value", "keep")
                keys.press("Space" if language == "en" else "Enter")
                expect(answer).to_have_attribute("value", "each")
                # It brought the buttons that choose a section, to the courses after it.
                tab_to("section:SP202")
                keys.press("Enter")
                self.assertEqual(at(), "choice:SP202:keep")
                keys.press("ArrowDown")
                self.assertEqual(at(), "choice:SP202:any")
                keys.press("Enter")
                self.assertEqual(at(), "section:SP202")
                tab_to("show")
                keys.press("Enter")
                expect(page.locator("#stpTabs")).to_be_visible()
                expect(page.locator("#stpTimetablesTitle")).to_be_focused()
                self.assertLess(
                    abs(page.locator("#stpTimetablesTitle").bounding_box()["y"]),
                    500,
                    "the answer is in sight",
                )
                tab_to("tab:0")
                keys.press(forward)
                self.assertEqual(at(), "tab:1")
                tab_to("copy")
                keys.press("Enter")
                page.wait_for_function(
                    "navigator.clipboard.readText().then((text) => text.includes('SP212'))"
                )
                text = page.evaluate("navigator.clipboard.readText()")
                self.assertIn("SP211", text)
                self.assertIn("SP202", text)

    def test_the_next_thing_to_do_is_always_in_sight(self) -> None:
        """Wherever the page is scrolled to, on a computer and on a phone, and nothing is hidden
        behind the bar once the page is scrolled to its end."""
        in_sight = """(id) => {
          const box = document.getElementById(id).getBoundingClientRect();
          const at = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2);
          return box.top >= 0 && box.bottom <= innerHeight + 0.5
            && Boolean(at && document.getElementById(id).contains(at));
        }"""
        clear = """(id) => {
          const last = [...document.querySelectorAll('#stpRoot > section')]
            .map((node) => node.getBoundingClientRect().bottom);
          return Math.max(...last) <= document.getElementById(id).getBoundingClientRect().top + 0.5;
        }"""
        for language, size in (("en", (1440, 900)), ("ar", (390, 844)), ("en", (360, 640))):
            page = self._open(language, width=size[0])
            page.set_viewport_size({"width": size[0], "height": size[1]})

            def look(bar: str, step: str, page=page, at=f"{language}, {size}") -> None:
                for where in (0, 300, 700, 99999):
                    page.evaluate(
                        "(y) => { document.querySelector('main').scrollTop = y; scrollTo(0, y); }",
                        where,
                    )
                    self.assertTrue(page.evaluate(in_sight, bar), f"{at}, {step}, at {where}")
                self.assertTrue(page.evaluate(clear, bar), f"{at}, {step}: something is behind it")

            look("stpGo", "the courses")
            self._press(page, "add:SP211", "mode:any")
            look("stpGo", "a course added")
            self._show(page)
            look("stpBar", "the timetables")

    def test_what_the_keyboard_comes_to_is_never_behind_the_bar(self) -> None:
        behind = """() => {
          const node = document.activeElement, bar = node.closest('.stp-bar');
          if (bar || !node.closest('#stpRoot')) return '';
          const front = [...document.querySelectorAll('.stp-bar')].find((item) => !item.hidden);
          const box = node.getBoundingClientRect(), top = front.getBoundingClientRect().top;
          return box.bottom > top + 1 && box.height < 300 ? node.dataset.key || node.id : '';
        }"""
        for language, size in (
            ("en", (1280, 600)),
            ("ar", (800, 640)),
            ("ar", (390, 664)),
            ("en", (360, 640)),
        ):
            page = self._open(language, width=size[0])
            page.set_viewport_size({"width": size[0], "height": size[1]})
            self._press(page, "add:SP211", "mode:each", "blocked")
            for step in ("courses", "timetables"):
                if step == "timetables":
                    self._press(page, "mode:any")
                    self._show(page)
                page.evaluate("document.querySelector('main').scrollTop = 0; scrollTo(0, 0)")
                page.locator("#stpStepCourses").focus()
                hidden, seen = [], 0
                for _ in range(30):
                    page.keyboard.press("Tab")
                    hidden.append(page.evaluate(behind))
                    seen += page.evaluate("Boolean(document.activeElement.closest('#stpRoot'))")
                at = f"{language}, {size}, {step}"
                self.assertGreater(seen, 3, at)
                self.assertEqual([key for key in hidden if key], [], at)

    def test_a_course_in_no_timetable_is_let_in_by_the_change_the_page_offers(self) -> None:
        page = self._open()
        self._press(page, "add:SP212", "show")
        box = page.locator("#stpOutcome")
        expect(box).to_contain_text("SP212 is in no timetable")
        expect(box).to_contain_text("It fits if you change SP202 from M1 to M2")
        expect(box).to_contain_text("Mon, Wed 13:00\u201314:15")
        expect(page.locator("#stpTabs")).to_be_hidden()
        page.locator('#stpRoot [data-key="try:above:SP212:0"]').focus()
        page.keyboard.press("Enter")
        expect(page.locator("#stpTabs")).to_be_visible()
        expect(page.locator("#stpShow")).to_have_attribute("aria-busy", "false")
        expect(page.locator("#stpTimetablesTitle")).to_be_focused()
        expect(box).to_be_hidden()
        changes = page.locator("#stpPane .stp-diff > li")
        expect(changes.filter(has_text="SP202").locator(".stp-move")).to_contain_text("M2")
        expect(changes.filter(has_text="SP212")).to_have_count(1)
        with live_server_paused(self.server_thread):
            draft = PlannerDraft.objects.get()
        self.assertEqual(draft.fixed_sections, {"SP202": self.world.id_of("SP202", "M2")})
        placed = {c["course_code"]: c["section"] for c in draft.alternatives[0]["courses"]}
        self.assertEqual((placed["SP202"], placed["SP212"]), ("M2", "M1"))

    def _long_ways(self, page) -> None:
        """Every timetable reply offers the longest ways there are, above and beside."""

        def change(code: str, start: str) -> dict:
            meetings = [
                {"day": day, "start": start, "end": "14:15", "online": True}
                for day in ("SUN", "MON", "TUE", "WED", "THU")
            ]
            return {
                "course_code": code,
                "from_section": "M27",
                "section": "M28",
                "section_id": 1,
                "same_times": ["M29", "M30", "M31"],
                "meetings": meetings,
            }

        week = {
            "days_on_campus": 2,
            "earliest_start": "08:00",
            "latest_end": "17:00",
            "idle_minutes": 0,
        }
        way = {
            "changes": [change("STAT201", "13:00"), change("SP202", "13:05")],
            "moved": [change("SP211", "13:10")],
            "now": week,
            "after": {**week, "days_on_campus": 5, "idle_minutes": 345},
            "also": ["STAT301", "STAT302", "STAT303"],
            "instead_of": [["STAT304", "STAT305", "STAT306"]],
        }
        ways = [way, way, way]

        def longer(route) -> None:
            response = route.fetch()
            reply = response.json()
            reply["unplaced"][0]["ways"] = ways
            for option in reply["alternatives"]:
                option["left_out"].append(
                    {"course_code": "STAT999", "reason": "clash", "ways": ways}
                )
            route.fulfill(response=response, json=reply)

        page.route("**/generate/", longer)

    def test_the_ways_fit_a_phone_in_arabic(self) -> None:
        """And beside the week on a computer, where the panel is as narrow as a phone."""
        for theme in ("light", "dark"):
            page = self._open("ar", width=390, theme=theme)
            self._long_ways(page)
            self._press(page, "add:SP211", "add:SP212")
            self._show(page)
            boxes = (page.locator("#stpOutcome"), page.locator("#stpPane .stp-aside"))
            for box in boxes:
                summary = box.locator("summary")
                self.assertGreaterEqual(summary.bounding_box()["height"], 43.5)
                summary.click()
                expect(box.locator(".stp-try")).to_have_count(3)
                expect(box.locator(".stp-try").last).to_be_visible()
            for width in EVERY_WIDTH:
                self._at(page, width)
                seen = page.evaluate(LAYOUT)
                self.assertGreater(seen["lines"], 30)
                self.assertEqual(seen["problems"], [], f"{theme}, {width}")
                if width in NARROW:
                    self.assertEqual(page.evaluate(SMALL_TARGETS), [], f"{theme}, {width}")
                for box in boxes:
                    wide = box.evaluate(
                        """(box) => [box, ...box.querySelectorAll('*')]
                          .filter((node) => node.getClientRects().length)
                          .filter((node) => { for (let up = node; up; up = up.parentElement)
                            if (getComputedStyle(up).clipPath.startsWith('inset(50%')) return false; return true; })
                          .filter((node) => node.getBoundingClientRect().left < -0.5
                            || node.getBoundingClientRect().right > innerWidth + 0.5
                            || node.scrollWidth > node.clientWidth + 1 && node.clientWidth > 0)
                          .map((node) => `${node.tagName}.${node.className}`)"""
                    )
                    self.assertEqual(wide, [], f"{theme}, {width}")
            weak = page.evaluate(UNREADABLE)
            self.assertEqual(weak["weak"], [], theme)

    def _seats(self) -> None:
        """The college's page of today: SP202 M1, where the student is, and two others are full,
        one more section of SP211 is full beside them, and the rest have many seats."""
        full = {("SP202", "M1"), ("SP211", "M1"), ("SP212", "M1")}
        for key, section in self.world.sections.items():
            sp.seats(section, 140, 140 if key in full else 27)
        three = (("SUN", "13:00", "13:50"), ("TUE", "14:00", "14:50"), ("THU", "11:00", "11:50"))
        sp.seats(sp.add_section("SP211", "M28", three), 140, 141)
        sp.seats(sp.add_section("SP212", "M27", three), 140, 140)
        sp.upload_seats()

    def test_seats_fit_every_width_and_can_be_read(self) -> None:
        self._seats()
        # The list then leads to where a seat is asked for, beside what is said of the seats.
        asking = override_settings(**tr.SWITCHES)
        asking.enable()
        self.addCleanup(asking.disable)
        wrong: list[str] = []
        weak: list[str] = []
        m2 = self.world.id_of("SP202", "M2")
        for language, theme in (("en", "light"), ("ar", "dark")):
            page = self._open(language, theme=theme)

            def look(state: str, page=page, at=f"{language}, {theme}") -> None:
                wrong.extend(self._misfits(page, f"{at}: {state}"))
                weak.extend(f"{at}: {state}: {line}" for line in page.evaluate(UNREADABLE)["weak"])

            expect(page.locator("#stpSeatsSign")).to_be_visible()
            expect(page.locator("#stpAvailable a.stp-add")).to_have_count(1)
            look("the courses that can be added")
            self._press(page, "add:SP211", "add:SP212", "section:SP211")
            look("choosing a section")
            page.keyboard.press("Escape")
            self._press(page, "section:SP202", f"choice:SP202:{m2}")
            look("a plan with a course that has no seat")
            self._show(page)
            page.locator("#stpOutcome summary").click()
            expect(page.locator("#stpOutcome .stp-try")).to_have_count(2)
            look("two full sections offered, and seats beside what changes")
        self.assertEqual(wrong, [], "\n".join(["", *wrong]))
        self.assertEqual(weak, [], "\n".join(["", *weak]))

    def test_a_course_without_a_seat_is_let_in_by_the_section_the_student_chooses(self) -> None:
        self._seats()
        page = self._open()
        self._press(page, "add:SP212", "show")
        box = page.locator("#stpOutcome")
        expect(box).to_contain_text("SP212 is in no timetable: every section is full.")
        page.locator('#stpRoot [data-key="try:above-full:SP212:0"]').focus()
        page.keyboard.press("Enter")
        expect(page.locator("#stpTabs")).to_be_visible()
        expect(page.locator("#stpShow")).to_have_attribute("aria-busy", "false")
        expect(page.locator("#stpTimetablesTitle")).to_be_focused()
        expect(box).to_be_hidden()
        change = page.locator("#stpPane .stp-diff > li").filter(has_text="SP212")
        expect(change).to_contain_text("full")
        with live_server_paused(self.server_thread):
            draft = PlannerDraft.objects.get()
        self.assertEqual(list(draft.fixed_sections), ["SP212"])
        placed = {c["course_code"]: c["section"] for c in draft.alternatives[0]["courses"]}
        # The other full one meets a class they keep, so it was not offered.
        self.assertEqual(placed["SP212"], "M27")

    def _as(self, sid: int) -> None:
        self.session = sp.student_client(sid).cookies[settings.SESSION_COOKIE_NAME].value

    def _may_send(self) -> None:
        """The student has an advisor, who takes timetables."""
        tr.make_people()
        switch = override_settings(**tr.SWITCHES)
        switch.enable()
        self.addCleanup(switch.disable)

    def _ask_to_send(self, page) -> None:
        self._press(page, "add:SP211", "add:SP212", "mode:any", "drop:SP203")
        self._show(page)
        self._press(page, "send")
        expect(page.locator("#stpSend")).to_be_visible()

    def _box(self, page, state: str) -> list[str]:
        """What is wrong with the open box at any width. On a phone it comes up from the foot, as
        wide as the window; on a computer it stands in the middle, whole."""
        wrong = []
        for width in EVERY_WIDTH:
            self._at(page, width, 844 if width in NARROW else 900)
            seen = page.evaluate(LAYOUT)
            self.assertGreater(seen["lines"], 3, "the box was not there to measure")
            small = page.evaluate(SMALL_TARGETS) if width in NARROW else []
            wrong += [f"{state}, {width}: {fault}" for fault in seen["problems"] + small]
            box = page.locator("#stpSend").bounding_box()
            left, right = box["x"], width - box["x"] - box["width"]
            if width in NARROW:
                whole = left == right == 0 and abs(box["y"] + box["height"] - 844) < 0.5
            else:
                whole = abs(left - right) < 1 and box["width"] <= 580 and box["y"] >= 16
            if not whole:
                wrong.append(f"{state}, {width}: the box stands at {box}")
        return wrong

    def test_the_box_that_sends_fits_every_width_and_can_be_read(self) -> None:
        self._may_send()
        wrong: list[str] = []
        for language, theme in (("en", "dark"), ("ar", "light")):
            page = self._open(language, theme=theme)
            self._ask_to_send(page)
            page.locator("#stpSendNote").fill("SP211 first, please.")
            wrong += self._box(page, f"{language}, {theme}")
            seen = page.evaluate(UNREADABLE)
            self.assertGreater(seen["checked"], 20)
            wrong += [f"{language}, {theme}: {weak}" for weak in seen["weak"]]
        self.assertEqual(wrong, [], "\n".join(["", *wrong]))

    def test_a_timetable_that_could_not_be_sent_is_kept_with_its_note(self) -> None:
        """The connection fails: the box stays as it is, and says so. The student was signed out:
        it says what is kept and leads to the sign-in, after which the box is there again."""
        self._may_send()
        wrong: list[str] = []
        for language, theme in (("en", "light"), ("ar", "dark")):
            page = self._open(language, theme=theme)
            self._ask_to_send(page)
            note = "SP211 أولًا، من فضلك."
            page.locator("#stpSendNote").fill(note)
            page.route("**/send/", lambda route: route.abort())
            page.locator("#stpSendGo").click()
            expect(page.locator("#stpSendError")).to_be_visible()
            expect(page.locator("#stpSendNote")).to_have_value(note)
            wrong += self._box(page, f"{language}: no connection")
            wrong += [f"{language}: {weak}" for weak in page.evaluate(UNREADABLE)["weak"]]
            page.unroute("**/send/")

            self._at(page, 390, 844)
            page.context.clear_cookies(name=settings.SESSION_COOKIE_NAME)
            page.locator("#stpSendGo").click()
            expect(page.locator("#stpUnsent")).to_be_visible()
            expect(page.locator("#stpSendBody")).to_be_hidden()
            expect(page.locator("#stpUnsent li")).to_have_count(2)
            expect(page.locator("#stpSignIn")).to_be_focused()
            wrong += self._box(page, f"{language}: signed out")
            wrong += [f"{language}: {weak}" for weak in page.evaluate(UNREADABLE)["weak"]]
            with live_server_paused(self.server_thread):
                self.assertEqual(TimetableRequest.objects.count(), 0)

            page.context.add_cookies(
                [
                    {
                        "name": settings.SESSION_COOKIE_NAME,
                        "value": self.session,
                        "url": self.live_server_url,
                    }
                ]
            )
            page.locator("#stpSignIn").click()
            expect(page.locator("#stpSend")).to_be_visible()
            expect(page.locator("#stpSendNote")).to_have_value(note)
        self.assertEqual(wrong, [], "\n".join(["", *wrong]))

    def test_a_week_of_next_term_and_an_expected_one_are_called_what_they_are(self) -> None:
        """Most students plan a term they are not in yet. What is registered is then registered for
        that term, and what the university only expects is registered nowhere."""
        sp.add_student(4777003)
        for key in sp.HELD:
            sp.hold(self.world.sections[key], sid=4777003, source=sp.FORECAST)
        wrong: list[str] = []
        for state, sid, running, words in (
            ("next term", sp.SID, (1447, 2), ("for next term", "للفصل القادم")),
            ("expected", 4777003, (1448, 1), ("not registered", "وغير مسجّلة")),
        ):
            save_defaults(1448, 1, *running)
            self._as(sid)
            for language, said in zip(("en", "ar"), words, strict=True):
                page = self._open(language, theme="dark" if language == "en" else "light")
                later = page.locator("#stpRoot").get_attribute("data-later")
                self.assertEqual(later == "true", state == "next term")
                expect(page.locator("#stpLine")).to_contain_text(said)
                wrong += self._misfits(page, f"{language}, {state}: the courses")
                self._at(page, 1440)
                self._press(page, "add:SP211", "add:SP212", "mode:any")
                self._show(page)
                wrong += self._misfits(page, f"{language}, {state}: the timetables")
                self._at(page, 1440)
                self._press(page, "tab:held")
                wrong += self._misfits(page, f"{language}, {state}: the week there is now")
                wrong += [
                    f"{language}, {state}: {weak}" for weak in page.evaluate(UNREADABLE)["weak"]
                ]
        self.assertEqual(wrong, [], "\n".join(["", *wrong]))

    def test_the_note_about_a_request_is_one_link_on_a_phone(self) -> None:
        """Here and on the home page: a finger anywhere on it opens the request, no button is drawn
        in it, and its sign points to the end of the line."""
        self._may_send()
        reference = tr.sent_request("SP211").reference
        for language in ("en", "ar"):
            page = self._open(language, width=390, touch=True)
            for name, path in (
                ("#stpRequest", None),
                ("#student-home-request-banner", reverse("student_home")),
            ):
                if path:
                    page.goto(self.live_server_url + path)
                with self.subTest(language=language, note=name):
                    expect(page.locator(name)).to_contain_text(reference)
                    self.assertIn(reference, page.locator(f"{name} a.btn").get_attribute("href"))
                    seen = page.evaluate(NOTE, name)
                    self.assertEqual(seen["missed"], [])
                    self.assertFalse(seen["boxed"])
                    self.assertTrue(8 <= seen["toEnd"] <= 24, seen["toEnd"])
                    turned = seen["turned"].startswith("matrix(-1")
                    self.assertEqual(turned, language == "ar", seen["turned"])

    def test_a_plan_that_cannot_be_opened_says_why_and_whom_to_ask(self) -> None:
        refusal = PlannerUnavailable(
            "لا يظهر برنامج دراسي في ملفك.", "Your file names no programme."
        )
        said = dict(zip(("en", "ar"), refusal.words, strict=True))
        refused = patch("core.planner_draft_views.open_draft", side_effect=refusal)
        refused.start()
        self.addCleanup(refused.stop)
        for language, theme in (("en", "dark"), ("ar", "light")):
            page = self._new_page(language, theme=theme)
            answer = page.goto(self.live_server_url + reverse("student_planner_start"))
            self.assertEqual(answer.status, 409)
            why = page.locator(".empty-state")
            expect(why.locator(".empty-title")).to_be_visible()
            expect(why.locator(".empty-hint")).to_have_text(said[language])
            expect(why.get_by_role("link")).to_have_attribute("href", reverse("student_advisor"))
            for width in EVERY_WIDTH:
                self._at(page, width)
                with self.subTest(language=language, width=width):
                    self.assertEqual(page.evaluate(LAYOUT)["problems"], [])
                    if width in NARROW:
                        self.assertEqual(page.evaluate(SMALL_TARGETS), [])
            self.assertEqual(page.evaluate(UNREADABLE)["weak"], [])

    def test_a_choice_made_just_before_leaving_is_kept(self) -> None:
        page = self._open()
        plan = page.url
        self._press(page, "add:SP211")
        # Within the pause before a save: only the leaving itself can send it.
        page.goto(self.live_server_url + reverse("student_home"))
        kept: list[str] = []
        for _ in range(100):
            with live_server_paused(self.server_thread):
                kept = PlannerDraft.objects.get().course_codes
            if kept:
                break
            page.wait_for_timeout(100)
        self.assertEqual(kept, ["SP211"])
        page.go_back()
        self._ready(page)
        self.assertEqual(page.url, plan)
        expect(page.locator('#stpPlan [data-code="SP211"]')).to_be_visible()
