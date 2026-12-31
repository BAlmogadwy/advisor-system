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

# Playwright's synchronous API runs through a greenlet; the fixtures are written synchronously
# while Django serves the page on its own thread.
os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "1")

import pytest
from django.conf import settings
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import override_settings
from django.urls import reverse

from core.models import PlannerDraft
from tests import student_planner_support as sp
from tests import timetable_request_support as tr
from tests.live_server_idle import live_server_paused, wait_for_live_server
from tests.sight_support import SIGHT
from tests.test_design_contrast_browser import MEASURE
from tests.week_support import WEEK_FAULTS

playwright_api = pytest.importorskip("playwright.sync_api")
expect = playwright_api.expect

# A browser that cannot load the site's fonts draws wider ones. Text gets the widest common one;
# a course code gets a fixed-width one, all of which are as wide as the site's own.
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

#: At 1280 the days of the week are the narrowest a computer has.
WIDTHS = (1440, 1280, 1152, 1024, 768, 390, 360)
PHONES = (390, 360)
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
  const root = document.getElementById('stpRoot');
  const limit = document.documentElement.clientWidth;
  const BOX = 'button, a, .stp-tag, .stp-chip, .stp-kd, .stp-notice, .plb-sf, .stp-row, .stp-side, .stp-send';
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
    if (unseen(node.parentElement)) continue;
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
TARGETS = "#stpRoot :is(button, a, summary, label), .page-header-chips button"
SMALL_TARGETS = (
    "() => [...document.querySelectorAll('"
    + TARGETS
    + """')]
  .map((node) => [node.dataset.key || node.id || node.textContent.trim() || node.getAttribute('aria-label'), node.getBoundingClientRect()])
  .filter(([, box]) => box.width && (box.width < 43.5 || box.height < 43.5))
  .map(([name, box]) => `${name}: ${box.width.toFixed(1)} x ${box.height.toFixed(1)}`)"""
)

# The terms to graduation: all of them in sight, each figure inside its cell, and the names that
# are shown apart from each other, the first and the last always among them.
STRIP = r"""() => {
  const wrap = document.querySelector('#stpPane .stp-runw');
  const problems = [];
  if (wrap.scrollWidth > wrap.clientWidth) problems.push(`${wrap.scrollWidth - wrap.clientWidth}px out of sight`);
  const drawn = (node) => { const range = document.createRange(); range.selectNodeContents(node); return range.getBoundingClientRect(); };
  for (const cell of wrap.querySelectorAll('.stp-run-c')) {
    const text = drawn(cell), box = cell.getBoundingClientRect();
    if (!text.width || text.left < box.left || text.right > box.right) problems.push(`"${cell.textContent}" is not whole`);
  }
  const names = [...wrap.querySelectorAll('.stp-run-a > span')].filter((node) => node.getClientRects().length);
  const boxes = names.map(drawn).sort((a, b) => a.left - b.left);
  if (boxes.some((box, i) => i && box.left < boxes[i - 1].right + 1)) problems.push('two names touch');
  const edge = wrap.getBoundingClientRect();
  if (boxes[0].left < edge.left - 1 || boxes.at(-1).right > edge.right + 1) problems.push('a name runs off');
  return { problems, terms: wrap.querySelectorAll('.stp-run-a').length, names: names.map((node) => node.textContent) };
}"""

UNREADABLE = (
    "() => {"
    + MEASURE
    + r"""
  const weak = []; let checked = 0;
  for (const el of document.querySelectorAll('#stpRoot *, .stp-tip')) {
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

# The classes on campus whose end is not in sight.
# Whether the word before the online classes ends where their first day begins.
ONLINE_WHOLE = """() => {
  const range = document.createRange(), day = document.querySelector('#stpRoot .wk-vl').getBoundingClientRect();
  range.selectNodeContents(document.querySelector('#stpRoot .wk-onl'));
  const word = range.getBoundingClientRect();
  return word.width > 0 && (document.documentElement.dir === 'rtl' ? word.left >= day.left : word.right <= day.right);
}"""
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

    def _ready(self, page) -> None:
        page.wait_for_selector('#stpRoot[data-state="ready"]')

    def _press(self, page, *keys: str) -> None:
        for key in keys:
            # The buttons that choose a section come with the third answer.
            if key.startswith("section:") and not page.locator(f'[data-key="{key}"]').count():
                self._press(page, "mode:each")
            page.locator(f'#stpRoot [data-key="{key}"]').click()

    def _show(self, page) -> None:
        self._press(page, "show")
        expect(page.locator("#stpTabs")).to_be_visible()
        expect(page.locator("#stpShow")).to_have_attribute("aria-busy", "false")

    def _misfits(self, page, state: str) -> list[str]:
        """What is cut, runs off the page or is too small for a finger here, at any width."""
        found = []
        for width in WIDTHS:
            page.set_viewport_size({"width": width, "height": 900})
            page.wait_for_function(SETTLED, arg=width)
            seen = page.evaluate(LAYOUT)
            self.assertGreater(seen["lines"], 30, "the page was not there to measure")
            week = page.evaluate(WEEK_FAULTS, "#stpRoot")["faults"]
            small = page.evaluate(SMALL_TARGETS) if width in PHONES else []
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
            page.locator("#stpEdit").click()
            wrong += self._misfits(page, f"{language}: the courses beside the timetables")
            self._press(page, "keep:SP203", "section:SP202", "choice:SP202:any")
            self._show(page)
            self._press(page, "more", "tab:2")
            wrong += self._misfits(page, f"{language}: a course left out, and more timetables")
            self._press(page, "tab:held")
            wrong += self._misfits(page, f"{language}: the held week")
            page.locator("#stpEdit").click()
            self._press(page, "remove:SP211", "section:SP202", "choice:SP202:keep", "show")
            expect(page.locator("#stpOutcome")).to_be_visible()
            wrong += self._misfits(page, f"{language}: no timetable fits")
        self.assertEqual(wrong, [])

    def _out_of_sight(self, page, state: str, *, unfolded: bool = False) -> list[str]:
        """What is not in sight, or not whole, in the window of any computer. A list may scroll
        alone in a small one, and in any where the student unfolded what stands at its end."""
        wrong = []
        for width, height in WINDOWS:
            page.set_viewport_size({"width": width, "height": height})
            page.wait_for_function(SETTLED, arg=width)
            seen = page.evaluate(SIGHT)
            self.assertGreater(seen["lines"], 30, "the page was not there to look at")
            at = f"{state}, {width} x {height}"
            week = page.evaluate(WEEK_FAULTS, "#stpRoot")["faults"]
            wrong += [f"{at}: {fault}" for fault in seen["faults"] + week]
            if width >= ROOMY[0] and height >= ROOMY[1] and seen["scrolls"] and not unfolded:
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
            wrong += self._out_of_sight(page, f"{language}: a menu of sections", unfolded=True)
            page.keyboard.press("Escape")
            self._press(page, "blocked")
            wrong += self._out_of_sight(page, f"{language}: all courses", unfolded=True)
            # No timetable has it as long as the sections stay, and the page says what would help.
            self._press(page, "blocked", "mode:keep", "keep:SP203", "remove:SP211", "add:SP212")
            self._press(page, "show")
            expect(page.locator("#stpOutcome")).to_be_visible()
            wrong += self._out_of_sight(page, f"{language}: no timetable fits")
            self._press(page, "add:SP220")
            expect(page.locator("#stpLine")).to_have_attribute("data-over", "true")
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
            page.locator("#stpEdit").click()
            self._press(page, "mode:keep")
            self._show(page)
            expect(page.locator("#stpOutcome")).to_be_visible()
            wrong += self._out_of_sight(page, f"{language}: a course in no timetable")
        self.assertEqual(wrong, [], "\n".join(["", *wrong]))

    def test_what_stands_above_the_work_leaves_it_room_in_a_low_window(self) -> None:
        """The courses that fit nowhere then scroll alone: where the keyboard reaches them, and
        never less than a line and a half of them in sight."""
        page = self._open()
        self._press(page, "add:SP211", "add:SP212")
        self._show(page)
        answer = page.locator("#stpOutcome")
        for width, height, scrolls in ((1440, 900, False), (1280, 500, True), (1280, 440, True)):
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
                  return { down: main.scrollTop, bar: box(bar).bottom, foot: box(document.querySelector('.system-footer')).top,
                    room: box(document.getElementById(document.getElementById('stpRoot').dataset.step === 'courses' ? 'stpLists' : 'stpPane')).height };
                }"""
            )
            with self.subTest(step=step):
                self.assertGreater(seen["down"], 0, "the page is cut")
                self.assertLessEqual(
                    seen["bar"], seen["foot"] + 0.5, "the bar lies on the last line"
                )
                self.assertGreater(seen["room"], 220, "there is no room to work in")
            page.set_viewport_size({"width": 1440, "height": 900})

    def test_every_timetable_is_in_sight_where_all_of_them_fit(self) -> None:
        """And elsewhere the first three and the held week, with the number of the others."""
        page = self._open()
        self._press(page, "add:SP211", "add:SP212", "mode:any")
        self._show(page)
        cards, more = page.locator("#stpTabs .stp-card"), page.locator("#stpMore")
        shown = (
            "(all) => all.filter((node) => node.checkVisibility()).map((node) => node.dataset.key)"
        )

        def at(width: int, height: int) -> list[str]:
            page.set_viewport_size({"width": width, "height": height})
            page.wait_for_function(SETTLED, arg=width)
            return cards.evaluate_all(shown)

        few = ["tab:0", "tab:1", "tab:2", "tab:held"]
        every = at(2560, 1300)
        self.assertGreater(len(every), len(few), "there is nothing to keep back")
        expect(more).to_be_hidden()
        self.assertEqual(at(1280, 500), few)
        self.assertEqual(page.evaluate(SIGHT)["scrolls"], {})
        expect(more).to_be_visible()
        # Under each other on a computer, side by side on a phone, and a screen reader says so.
        expect(page.locator("#stpTabs")).to_have_attribute("aria-orientation", "vertical")
        self.assertEqual(at(390, 844), few)
        expect(page.locator("#stpTabs")).to_have_attribute("aria-orientation", "horizontal")
        # One chosen where all were in sight stays in sight, in a list that moves to it.
        at(2560, 1300)
        self._press(page, every[-1])
        self.assertEqual(at(1280, 500), every)
        inside = """() => {
          const list = document.getElementById('stpTabs').getBoundingClientRect();
          const card = document.querySelector('.stp-card[aria-selected="true"]').getBoundingClientRect();
          return card.top >= list.top - 0.5 && card.bottom <= list.bottom + 0.5;
        }"""
        self.assertTrue(page.evaluate(inside))
        self.assertEqual(more.inner_text(), "Show fewer")
        more.click()
        self.assertEqual(cards.evaluate_all(shown), few)
        expect(page.locator('[data-key="tab:0"]')).to_have_attribute("aria-selected", "true")
        # The keyboard stays on the button through its own press, and is not lost with it in a
        # window that has room for all of them.
        page.keyboard.press("Enter")
        expect(more).to_be_focused()
        self.assertEqual(cards.evaluate_all(shown), every)
        at(1366, 500)
        expect(more).to_be_focused()
        at(2560, 1300)
        expect(more).to_be_hidden()
        expect(page.locator('[data-key="tab:0"]')).to_be_focused()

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
                    self.assertGreater(then["left"], first["right"] + 8)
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
            self.assertAlmostEqual(mine["y"], others["y"], delta=0.5)
            self._press(page, "add:SP211", "add:SP212", "mode:each")
            wrong += self._out_of_sight(page, f"{language}: two courses added")
        self.assertEqual(wrong, [], "\n".join(["", *wrong]))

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
        """But one of fifty minutes, where the timetables leave the week of a small window less than
        half of the page: there it says its code and its section."""
        for language in ("en", "ar"):
            page = self._open(language)
            for step in ("courses", "timetables"):
                if step == "timetables":
                    self._press(page, "add:SP211", "mode:any")
                    self._show(page)
                for width in (1093, 1152, 1206, 1280, 1320, 1440):
                    for height in (614, 860):
                        self._at(page, width, height)
                        small = step == "timetables" and width < 1280 and height < 860
                        with self.subTest(language=language, step=step, width=width, height=height):
                            self.assertEqual(page.evaluate(NO_END), ["STAT201"] if small else [])
            # The name of the week gives its line too, and has it again where there is room.
            name = page.locator("#stpPane .wk h3")
            for size, there in (((1093, 614), False), ((1440, 860), True)):
                self._at(page, *size)
                self.assertEqual(name.bounding_box()["width"] > 2, there)

    def test_what_a_name_means_shows_beside_its_sign_and_goes_away_again(self) -> None:
        whole = """(tip) => {
          const { left, right, top, bottom } = tip.getBoundingClientRect();
          return left >= 0 && top >= 0 && right <= innerWidth && bottom <= innerHeight && tip.scrollWidth <= tip.clientWidth;
        }"""
        meant = (
            "(sign) => document.getElementById(sign.getAttribute('aria-describedby')).textContent"
        )
        for language, size in (
            ("en", (1440, 900)),
            ("ar", (1093, 614)),
            ("ar", (390, 844)),
            ("en", (360, 640)),
        ):
            touch = size[0] in PHONES
            page = self._open(language, width=size[0], touch=touch)
            self._at(page, *size)
            tip = page.locator(".stp-tip")
            self._press(page, "add:SP211")
            for step, count in (("courses", 5), ("timetables", 2)):
                if step == "timetables":
                    self._show(page)
                signs = page.locator(".stp-i:visible")
                self.assertEqual(signs.count(), count, step)
                for sign in signs.all():
                    with self.subTest(
                        language=language, size=size, sign=sign.get_attribute("aria-label")
                    ):
                        sign.scroll_into_view_if_needed()
                        expect(tip).to_be_hidden()
                        sign.tap() if touch else sign.hover()
                        expect(tip).to_be_visible()
                        self.assertEqual(tip.inner_text(), sign.evaluate(meant))
                        self.assertTrue(tip.evaluate(whole))
                        covers = "(tip, sign) => { const a = tip.getBoundingClientRect(), b = sign.getBoundingClientRect(); return a.top < b.bottom && b.top < a.bottom; }"
                        self.assertFalse(tip.evaluate(covers, sign.element_handle()))
                        if touch:
                            sign.tap()
                        else:
                            # The mouse may go to the words, and they stay for it.
                            tip.hover()
                            page.wait_for_timeout(300)
                            expect(tip).to_be_visible()
                            page.mouse.move(size[0] / 2, size[1] - 3)
                        expect(tip).to_be_hidden()

    def test_no_words_come_where_the_page_moves_under_a_mouse_at_rest(self) -> None:
        """Safari then tells of a mouse that moves, at the place where it was."""
        page = self._open()
        sign, tip = page.locator("#stpAsk .stp-i").first, page.locator(".stp-tip")
        page.locator("#stpPlan .stp-x").first.hover()
        at_rest = """(sign, moved) => {
          const last = window.lastMove;
          sign.dispatchEvent(new PointerEvent('pointermove', { bubbles: true, pointerType: 'mouse', clientX: last.x + moved, clientY: last.y }));
        }"""
        page.evaluate(
            "document.addEventListener('pointermove', (e) => { window.lastMove = { x: e.clientX, y: e.clientY }; }, true)"
        )
        page.locator("#stpPlan .stp-x").last.hover()
        sign.evaluate(at_rest, 0)
        expect(tip).to_be_hidden()
        sign.evaluate(at_rest, 1)
        expect(tip).to_be_visible()

    def test_the_words_of_a_sign_stay_while_the_page_puts_the_keyboard_back(self) -> None:
        """The server answers a press a moment later: the page then draws the courses again, and
        the button the keyboard was on is a new one."""
        page = self._open()
        kept: list = []
        page.route("**/edit/", lambda route: kept.append(route))
        with page.expect_request("**/edit/"):
            self._press(page, "add:SP211")
        page.locator("#stpAsk .stp-i").first.hover()
        expect(page.locator(".stp-tip")).to_be_visible()
        page.evaluate("document.addEventListener('focusin', () => { window.givenBack = true; })")
        kept[0].continue_()
        page.wait_for_function("window.givenBack")
        page.wait_for_timeout(300)
        expect(page.locator(".stp-tip")).to_be_visible()

    def test_the_words_of_a_sign_come_and_go_with_the_keyboard(self) -> None:
        page = self._open()
        tip, sign = page.locator(".stp-tip"), page.locator(".stp-way2 > .stp-i").first
        answer = page.locator('#stpRoot [data-key="mode:keep"]')
        answer.focus()
        page.keyboard.press("Tab")
        expect(sign).to_be_focused()
        expect(tip).to_be_visible()
        page.keyboard.press("Escape")
        expect(tip).to_be_hidden()
        expect(sign).to_be_focused()
        page.keyboard.press("Enter")
        expect(tip).to_be_visible()
        # The next sign has its own words, and what is no sign has none.
        said = tip.inner_text()
        page.keyboard.press("Tab")
        expect(tip).not_to_have_text(said)
        expect(tip).to_be_visible()
        page.keyboard.press("Shift+Tab")
        expect(tip).to_have_text(said)
        page.keyboard.press("Shift+Tab")
        expect(answer).to_be_focused()
        expect(tip).to_be_hidden()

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
        self._at(page, 1441, 600)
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
                {".stp-add", ".stp-x", ".stp-sec", ".stp-fold", ".stp-i", "label", "#stpShow"},
            ),
            (("section:SP202",), {"[role=menuitemradio]"}),
            (
                ("choice:SP202:keep", "mode:keep", "add:SP212", "show"),
                {".stp-card", ".stp-step", ".stp-i", ".stp-try", "summary", "#stpEdit"},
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
                for width, height in ((1180, 820), (1366, 1024), (1536, 703)):
                    self._at(page, width, height)
                    there |= {k for k in kinds if page.locator(f"#stpRoot {k}:visible").count()}
                    with self.subTest(language=language, after=keys, width=width, height=height):
                        self.assertEqual(page.evaluate(SMALL_TARGETS), [])
                        self.assertEqual(page.evaluate(SIGHT)["faults"], [])
                self.assertEqual(there, kinds, "it was not there to be hit")
            # The button of the other timetables is there where they have no room.
            page.unroute("**/generate/")
            self._press(page, "step:courses", "mode:any", "show")
            expect(page.locator("#stpTabs .stp-card")).not_to_have_count(3)
            self._at(page, 1366, 500)
            expect(page.locator("#stpMore")).to_be_visible()
            self.assertEqual(page.evaluate(SMALL_TARGETS), [])

    def test_the_week_is_laid_out_once_for_a_window(self) -> None:
        """Not again and again to find out how high it would like to be: every class of it measures
        itself each time, and a page that takes a second to answer a press shows nothing wrong in a
        picture. The browser's own count of its work says it, whatever the speed of the machine."""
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
        self.assertLess((work() - before) / 10, 1.6 * classes)

    def test_the_arabic_title_keeps_the_dots_below_its_letters_on_a_phone(self) -> None:
        for width in PHONES:
            with self.subTest(width=width):
                page = self._open("ar", width=width)
                self.assertTrue(page.locator("h1").inner_text().endswith("ي"))
                # The last letter of the title reaches 0.43 below the line in the site's own font.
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

    def test_every_term_to_graduation_is_in_sight(self) -> None:
        """A first-year student's way is twelve terms, one who repeats courses has more."""
        wrong: list[str] = []
        for language in ("en", "ar"):
            page = self._open(language)
            self._press(page, "add:SP211")
            for length in (5, 6, 8, 12, 14):
                self._way_of(page, length)
                self._show(page)
                for width in WIDTHS:
                    page.set_viewport_size({"width": width, "height": 900})
                    page.wait_for_function(SETTLED, arg=width)
                    seen = page.evaluate(STRIP)
                    at = f"{language}, {length} terms, {width}"
                    self.assertEqual(seen["terms"], length, at)
                    wrong += [f"{at}: {problem}" for problem in seen["problems"]]
                    ends = [seen["names"][0], seen["names"][-1]]
                    last = f"{int(sp.YEAR) + (length - 1) // 2}/{1 + (length - 1) % 2}"
                    if ends != [f"{sp.YEAR}/1", last]:
                        wrong.append(f"{at}: named {seen['names']}")
                page.set_viewport_size({"width": WIDTHS[0], "height": 900})
                page.locator("#stpEdit").click()
        self.assertEqual(wrong, [])

    def test_every_text_can_be_read_in_light_and_dark(self) -> None:
        for theme in ("light", "dark"):
            page = self._open(theme=theme)
            self._press(page, "add:SP211", "add:SP212", "section:SP202", "choice:SP202:any")
            self._press(page, "blocked")
            self._show(page)
            self._press(page, "tab:2")
            page.locator("#stpEdit").click()
            for state, act in (
                ("everything open", None),
                ("a dropped course and an open menu", ("drop:SP203", "section:SP202")),
            ):
                if act:
                    self._press(page, *act)
                    page.locator(".stp-way2 > .stp-i").first.hover()
                    expect(page.locator(".stp-tip")).to_be_visible()
                seen = page.evaluate(UNREADABLE)
                with self.subTest(theme=theme, state=state):
                    self.assertGreater(seen["checked"], 60)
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
                # It brought the buttons that choose a section, to the courses above it.
                tab_to("section:SP202", "Shift+Tab")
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
        changes = page.locator("#stpPane .stp-chs li")
        expect(changes.filter(has_text="SP202").locator(".stp-to")).to_contain_text("M2")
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
            boxes = (page.locator("#stpOutcome"), page.locator("#stpPane .stp-side"))
            for box in boxes:
                summary = box.locator("summary")
                self.assertGreaterEqual(summary.bounding_box()["height"], 43.5)
                summary.click()
                expect(box.locator(".stp-try")).to_have_count(3)
                expect(box.locator(".stp-try").last).to_be_visible()
            for width in WIDTHS:
                page.set_viewport_size({"width": width, "height": 900})
                page.wait_for_function(SETTLED, arg=width)
                seen = page.evaluate(LAYOUT)
                self.assertGreater(seen["lines"], 30)
                self.assertEqual(seen["problems"], [], f"{theme}, {width}")
                if width in PHONES:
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
            expect(page.locator("#stpAvailable .stp-seat")).to_have_count(1)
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
        change = page.locator("#stpPane .stp-chs li").filter(has_text="SP212")
        expect(change).to_contain_text("full")
        with live_server_paused(self.server_thread):
            draft = PlannerDraft.objects.get()
        self.assertEqual(list(draft.fixed_sections), ["SP212"])
        placed = {c["course_code"]: c["section"] for c in draft.alternatives[0]["courses"]}
        # The other full one meets a class they keep, so it was not offered.
        self.assertEqual(placed["SP212"], "M27")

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
