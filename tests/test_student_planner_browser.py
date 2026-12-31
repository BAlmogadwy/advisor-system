"""The student planner in a real browser, on a computer and on a phone.

What the script tests cannot see: that nothing is cut or runs off the page at any width, in
English and Arabic and in fonts as wide as CI's; that a finger can hit every control on a phone;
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
from django.urls import reverse

from core.models import PlannerDraft
from tests import student_planner_support as sp
from tests.live_server_idle import live_server_paused, wait_for_live_server
from tests.test_design_contrast_browser import MEASURE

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

# Every line of text drawn on the page must lie on the page, inside its own box (a button, a tag,
# a class of the week) and inside whatever clips it. What scrolls by itself may be wider. A course's
# name needs room for a word.
LAYOUT = r"""() => {
  const root = document.getElementById('stpRoot');
  const limit = document.documentElement.clientWidth;
  const BOX = 'button, a, .stp-tag, .stp-chip, .wk-b, .stp-kd, .stp-notice, .plb-sf, .stp-row, .stp-side, .stp-send';
  const problems = [];
  const outside = (text, box) => text.left < box.left - 1 || text.right > box.right + 1;
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  let lines = 0;
  while (walker.nextNode()) {
    const node = walker.currentNode;
    // The status line is for a screen reader alone while nothing is wrong.
    if (!node.textContent.trim() || node.parentElement.closest('.sr-only, .stp-status:not([data-kind])')) continue;
    const range = document.createRange();
    range.selectNodeContents(node);
    for (const text of range.getClientRects()) {
      if (!text.width) continue;
      lines += 1;
      let scrolls = false;
      for (let up = node.parentElement; up && up !== root.parentElement; up = up.parentElement) {
        const style = getComputedStyle(up);
        if (['auto', 'scroll'].includes(style.overflowX)) { scrolls = true; break; }
        const box = up.getBoundingClientRect();
        const clips = ['hidden', 'clip'].includes(style.overflowX);
        if ((clips || up.matches(BOX)) && outside(text, box)) problems.push(`cut in ${up.className || up.id}: "${node.textContent.trim().slice(0, 40)}"`);
        if (clips && (text.top < box.top - 2 || text.bottom > box.bottom + 2)) problems.push(`cut off in ${up.className || up.id}: "${node.textContent.trim().slice(0, 40)}"`);
      }
      if (!scrolls && (text.left < -1 || text.right > limit + 1)) problems.push(`off the page: "${node.textContent.trim().slice(0, 40)}"`);
    }
  }
  for (const name of root.querySelectorAll('.stp-n')) {
    const room = name.getBoundingClientRect().width;
    if (room && room < 130) problems.push(`squeezed into ${Math.round(room)}px: "${name.textContent.slice(0, 40)}"`);
  }
  const spill = document.documentElement.scrollWidth - limit;
  if (spill > 0) problems.push(`the page is ${spill}px too wide`);
  return { problems: [...new Set(problems)], lines };
}"""

# A new width is drawn a frame or two after it is asked for.
SETTLED = """(width) => innerWidth === width && new Promise((done) =>
  requestAnimationFrame(() => requestAnimationFrame(() => done(true))))"""

SMALL_TARGETS = """() => [...document.querySelectorAll('#stpRoot button, #stpRoot a')]
  .map((node) => [node.dataset.key || node.id, node.getBoundingClientRect()])
  .filter(([, box]) => box.width && (box.width < 43.5 || box.height < 43.5))
  .map(([name, box]) => `${name}: ${box.width.toFixed(1)} x ${box.height.toFixed(1)}`)"""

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
  for (const el of document.querySelectorAll('#stpRoot *')) {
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

FOCUS = """() => {
  const node = document.activeElement, style = getComputedStyle(node);
  return { key: node.dataset.key || node.id,
    ring: (style.outlineStyle !== 'none' && parseFloat(style.outlineWidth) > 0) || style.boxShadow !== 'none' };
}"""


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

    def _open(self, language: str = "en", *, width: int = 1440, theme: str = "light"):
        """A new plan of the made-up student, in a browser of their own."""
        self._close()
        with live_server_paused(self.server_thread):
            PlannerDraft.objects.all().delete()
        context = self.browser.new_context(
            locale="ar" if language == "ar" else "en-US",
            extra_http_headers={"Accept-Language": language},
            viewport={"width": width, "height": 900},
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
            # The section of a single course is chosen behind a press of its own.
            if key.startswith("section:") and not page.locator(f'[data-key="{key}"]').count():
                page.locator("#stpEach").click()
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
            small = page.evaluate(SMALL_TARGETS) if width in PHONES else []
            found += [f"{state}, {width}: {problem}" for problem in seen["problems"] + small]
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

                def tab_to(key: str, page=page, at=at) -> None:
                    for _ in range(40):
                        page.keyboard.press("Tab")
                        if page.evaluate(FOCUS)["key"] == key:
                            at()
                            return
                    self.fail(f"{key} cannot be reached with Tab")

                tab_to("add:SP211")
                keys.press("Enter")
                self.assertEqual(at(), "add:SP212")
                keys.press("Enter")
                expect(page.locator("#stpAvailable .stp-add")).to_have_count(0)
                # One question for all the registered courses, answered with the arrows.
                tab_to("mode:keep")
                keys.press("ArrowDown")
                self.assertEqual(at(), "mode:any")
                keys.press("ArrowUp")
                self.assertEqual(at(), "mode:keep")
                tab_to("each")
                keys.press("Enter")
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
            self._press(page, "add:SP211", "each", "blocked")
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
        wrong: list[str] = []
        weak: list[str] = []
        m2 = self.world.id_of("SP202", "M2")
        for language, theme in (("en", "light"), ("ar", "dark")):
            page = self._open(language, theme=theme)

            def look(state: str, page=page, at=f"{language}, {theme}") -> None:
                wrong.extend(self._misfits(page, f"{at}: {state}"))
                weak.extend(f"{at}: {state}: {line}" for line in page.evaluate(UNREADABLE)["weak"])

            expect(page.locator("#stpSeats")).to_be_visible()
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
