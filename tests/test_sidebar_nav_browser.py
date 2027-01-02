"""The sidebar's command palette, icon rail and section groups, in a browser.

Thirty-three links in one flat scrolling list got three affordances
(static/js/sidebar-nav.js, the SIDEBAR section of static/css/global.css, and
core/templates/core/partials/sidebar.html):

- a command palette on Ctrl/Cmd+K and on the nav's search row, which
  fuzzy-matches every destination the server drew for this person, moves with
  the arrow keys, opens with Enter, closes with Escape and gives focus back;
- an optional 52px icon rail: one icon for a group, whose pages open beside it by
  name, and a tooltip for a page that stands on its own;
- desktop staff sections folded at page load except for the current screen;
  the mobile drawer retains group preferences and reveals the current page.

And the two contrast fixes: an inactive nav icon clears 3:1 (WCAG 1.4.11)
against the sidebar it sits on, in light and in dark, where it measured 1.84
and 2.21.

The palette's words come from the template in both languages, so the Arabic
run asserts against a page the SERVER rendered in Arabic (`advisor_language`,
checked by `document.documentElement.lang`), never a translated one.

Focus is asserted with `expect(...).to_be_focused()`, which retries, not with
one `document.activeElement` read. Nothing leaves the machine
(tests/browser_isolation.py).
"""

from __future__ import annotations

import os
from itertools import pairwise
from unittest import mock

# Playwright's synchronous API runs through a greenlet; fixture creation is
# synchronous ORM work while Django serves the page on its own thread.
os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "1")

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import Client, override_settings

from core import sidebar_context
from tests.test_student_planner_browser import LETTERS_CAME, WIDE_FONTS

playwright_api = pytest.importorskip("playwright.sync_api")
sync_playwright = playwright_api.sync_playwright
expect = playwright_api.expect

#: WCAG 1.4.11 for a non-text graphic. Asserted a little over 3 so that alpha
#: rounding and a slightly different composited backdrop cannot sit the result
#: on the threshold; it is the THRESHOLD that is pinned here, never the alpha
#: the stylesheet happens to use.
MIN_ICON = 3.05

#: Recorded the moment `<body>` is inserted — before a single byte of the body
#: is parsed, so before any script at the end of it. Whatever is on <html> at
#: that point was put there by the anti-flash block in base.html's <head>.
#: An element's painted colour against everything composited behind it, as a
#: WCAG contrast ratio. `opacity` is folded in: that is what the fix moved.
CONTRAST = """(selector) => {
  const el = document.querySelector(selector);
  if (!el) return null;
  const cv = document.createElement('canvas'); cv.width = cv.height = 1;
  const cx = cv.getContext('2d', { willReadFrequently: true });
  const rgba = (v) => { cx.clearRect(0, 0, 1, 1); cx.fillStyle = 'rgba(0,0,0,0)'; cx.fillStyle = v;
    cx.fillRect(0, 0, 1, 1); const d = cx.getImageData(0, 0, 1, 1).data; return [d[0], d[1], d[2], d[3] / 255]; };
  const over = (top, under) => top.slice(0, 3).map((c, i) => c * top[3] + under[i] * (1 - top[3])).concat(1);
  const behind = (node) => { const chain = [];
    for (let e = node; e; e = e.parentElement) chain.push(rgba(getComputedStyle(e).backgroundColor));
    return chain.reverse().reduce((under, c) => c[3] > 0 ? over(c, under) : under, [255, 255, 255, 1]); };
  const lum = (c) => c.slice(0, 3).map(x => { x /= 255; return x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4; })
    .reduce((s, x, i) => s + x * [0.2126, 0.7152, 0.0722][i], 0);
  const bg = behind(el.parentElement);
  const style = getComputedStyle(el);
  const ink = rgba(style.color);
  ink[3] = ink[3] * parseFloat(style.opacity);
  const a = lum(over(ink, bg)), b = lum(bg);
  return +(((Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05)).toFixed(2));
}"""


#: The same arithmetic as CONTRAST, for a colour that is painted ON an element
#: rather than taken from it — a scrollbar thumb has no element of its own.
CONTRAST_ON = """({ selector, colour }) => {
  const el = document.querySelector(selector);
  if (!el) return null;
  const cv = document.createElement('canvas'); cv.width = cv.height = 1;
  const cx = cv.getContext('2d', { willReadFrequently: true });
  const rgba = (v) => { cx.clearRect(0, 0, 1, 1); cx.fillStyle = 'rgba(0,0,0,0)'; cx.fillStyle = v;
    cx.fillRect(0, 0, 1, 1); const d = cx.getImageData(0, 0, 1, 1).data; return [d[0], d[1], d[2], d[3] / 255]; };
  const over = (top, under) => top.slice(0, 3).map((c, i) => c * top[3] + under[i] * (1 - top[3])).concat(1);
  const behind = (node) => { const chain = [];
    for (let e = node; e; e = e.parentElement) chain.push(rgba(getComputedStyle(e).backgroundColor));
    return chain.reverse().reduce((under, c) => c[3] > 0 ? over(c, under) : under, [255, 255, 255, 1]); };
  const lum = (c) => c.slice(0, 3).map(x => { x /= 255; return x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4; })
    .reduce((s, x, i) => s + x * [0.2126, 0.7152, 0.0722][i], 0);
  const bg = behind(el);
  const a = lum(over(rgba(colour), bg)), b = lum(bg);
  return +(((Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05)).toFixed(2));
}"""


REQUESTS = "/ops/timetable-requests/"

#: The "Advising" section's numbers: the one on its closed heading, or, once it is open, those of
#: its links. For each: its box, the room its digits have inside the border, how far it is from
#: the middle of its row, and the row along the reading direction: where the words end, where the
#: number starts and ends, where the arrow starts (a link has none) and where the row ends.
NUMBERS = """() => {
  const rtl = document.documentElement.dir === 'rtl';
  const extent = (box) => rtl ? [-box.right, -box.left] : [box.left, box.right];
  const inside = (el) => { const r = document.createRange(); r.selectNodeContents(el); return r.getBoundingClientRect(); };
  return [...document.querySelectorAll('[data-group="advising"] .nav-badge:not(.sidebar-badge)')]
    .filter((number) => number.getClientRects().length).map((number) => {
      const row = number.closest('.nav-lbl, .nav-a'), all = row.getBoundingClientRect(), arrow = row.querySelector('.nav-lbl-chev');
      const box = number.getBoundingClientRect();
      return {
        places: [extent(inside(row.querySelector('.nav-lbl-t, .nav-t')))[1], ...extent(box),
          ...(arrow ? [extent(arrow.getBoundingClientRect())[0]] : []), extent(all)[1]],
        size: [box.width, box.height], room: box.width - 2 - inside(number).width,
        off: (box.top + box.bottom - all.top - all.bottom) / 2,
      };
    });
}"""

#: The person at the foot of the menu: the lines of the name, as drawn, and the boxes beside it
#: (the sign of the account menu; on a phone, where there is none, the end of the row).
#: `broken`: the parts (first_ father_ family) that stand on two lines and would fit on one.
PERSON = """() => {
  const row = document.querySelector('.s-usr'), name = row.querySelector('.u-nm');
  const rtl = document.documentElement.dir === 'rtl';
  const extent = (box) => rtl ? [-box.right, -box.left] : [box.left, box.right];
  const lines = new Map(), broken = []; let start = Infinity, end = -Infinity;
  const parts = [...name.childNodes].filter((node) => node.nodeType === 3);
  for (const part of parts) {
    const own = new Set();
    for (let i = 0; i < part.length; i += 1) {
      const letter = document.createRange(); letter.setStart(part, i); letter.setEnd(part, i + 1);
      const box = letter.getBoundingClientRect(), line = Math.round(box.top);
      own.add(line); lines.set(line, (lines.get(line) || '') + part.data[i]);
      start = Math.min(start, extent(box)[0]); end = Math.max(end, extent(box)[1]);
    }
    const whole = document.createElement('span'); whole.textContent = part.data;
    whole.style.cssText = 'position: absolute; visibility: hidden; white-space: nowrap';
    name.append(whole); const needs = whole.getBoundingClientRect().width; whole.remove();
    if (own.size > 1 && needs <= name.clientWidth) broken.push(part.data);
  }
  const initials = row.querySelector('.avatar').getBoundingClientRect();
  const sign = row.querySelector(':scope > .ic').getBoundingClientRect();
  const last = sign.width ? extent(sign)[0] : extent(row.getBoundingClientRect())[1];
  return {
    lines: [...lines.values()], broken, places: [extent(initials)[1], start, end, last],
    initials: [initials.width, initials.height],
    tall: name.getBoundingClientRect().height / parseFloat(getComputedStyle(name).fontSize),
  };
}"""


class SidebarNavBrowserTests(StaticLiveServerTestCase):
    maxDiff = None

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
        user = get_user_model().objects.create_superuser(
            username="sidebar-nav", email="sidebar-nav@example.test", password="unused"
        )
        client = Client()
        client.force_login(user)
        self.session = client.cookies[settings.SESSION_COOKIE_NAME].value

    # ── Harness ──────────────────────────────────────────────────────────
    def _context(
        self,
        language: str = "en",
        theme: str = "light",
        height: int = 820,
        width: int = 1440,
        *,
        touch: bool = False,
    ):
        context = self.browser.new_context(
            locale="ar" if language == "ar" else "en-US",
            is_mobile=width <= 768,
            has_touch=touch or width <= 768,
            extra_http_headers={"Accept-Language": language},
            viewport={"width": width, "height": height},
        )
        self.addCleanup(context.close)
        context.add_cookies(
            [
                {
                    "name": settings.SESSION_COOKIE_NAME,
                    "value": self.session,
                    "url": self.live_server_url,
                },
                {
                    "name": settings.LANGUAGE_COOKIE_NAME,
                    "value": language,
                    "url": self.live_server_url,
                },
            ]
        )
        context.add_init_script(
            f"try {{ localStorage.setItem('theme', '{theme}'); }} catch (e) {{}}"
        )
        return context

    def _open(self, context, path: str = "/planner/", language: str = "en", still: bool = True):
        page = context.new_page()
        page.goto(f"{self.live_server_url}{path}")
        # The language has to be the SERVER's, or an Arabic assertion asserts
        # nothing (and a translated page would read Arabic while declaring en).
        self.assertEqual(page.evaluate("document.documentElement.lang"), language)
        if still:
            # `animation: none` also resets animation-timeline, which is what
            # drives the nav's scroll fade — so the test for that one asks for
            # a page that still moves.
            page.add_style_tag(
                content="*, *::before, *::after { transition: none !important; animation: none !important; }"
            )
        return page

    # ── The command palette ──────────────────────────────────────────────
    def test_the_shortcut_opens_the_palette_and_the_keyboard_drives_it(self) -> None:
        page = self._open(self._context())
        page.keyboard.press("Control+k")

        dialog = page.locator("#sbp .sbp-panel")
        expect(dialog).to_be_visible()
        self.assertEqual(dialog.get_attribute("aria-modal"), "true")
        # The page behind it is out of the tab order and out of the a11y tree.
        self.assertTrue(page.locator(".shell").get_attribute("inert") is not None)

        field = page.locator("#sbpInput")
        expect(field).to_be_focused()

        # A fuzzy, out-of-order query, and the characters it matched are marked.
        field.type("secpl")
        options = page.locator("#sbpList .sbp-opt")
        expect(options).to_have_count(1)
        expect(options.first.locator(".sbp-opt-t")).to_have_text("Section Planning")
        self.assertEqual(options.first.locator("mark").all_text_contents(), ["Sec", "Pl"])
        self.assertEqual(options.first.get_attribute("aria-selected"), "true")
        self.assertEqual(
            field.get_attribute("aria-activedescendant"), options.first.get_attribute("id")
        )

        # Enter opens what is chosen.
        page.keyboard.press("Enter")
        page.wait_for_url(f"{self.live_server_url}/section-planning/")
        expect(page.locator('.sidebar .nav-a.active[href="/section-planning/"]')).to_have_count(1)

    def test_the_arrow_keys_move_the_choice_and_wrap(self) -> None:
        page = self._open(self._context())
        page.keyboard.press("Control+k")
        page.locator("#sbpInput").type("exp")

        options = page.locator("#sbpList .sbp-opt")
        expect(options).to_have_count(2)
        chosen = lambda: [o.get_attribute("aria-selected") for o in options.all()]  # noqa: E731
        self.assertEqual(chosen(), ["true", "false"])
        page.keyboard.press("ArrowDown")
        self.assertEqual(chosen(), ["false", "true"])
        # Past the end it comes back to the top.
        page.keyboard.press("ArrowDown")
        self.assertEqual(chosen(), ["true", "false"])
        page.keyboard.press("ArrowUp")
        self.assertEqual(chosen(), ["false", "true"])
        page.keyboard.press("Home")
        self.assertEqual(chosen(), ["true", "false"])
        page.keyboard.press("End")
        self.assertEqual(chosen(), ["false", "true"])

    def test_escape_closes_the_palette_and_hands_focus_back(self) -> None:
        page = self._open(self._context())
        row = page.locator("#navFind")
        row.focus()
        expect(row).to_be_focused()
        page.keyboard.press("Enter")

        expect(page.locator("#sbpInput")).to_be_focused()
        page.keyboard.press("Escape")

        expect(page.locator("#sbp .sbp-panel")).not_to_be_visible()
        expect(row).to_be_focused()
        # Nothing is left inert behind a closed dialog.
        self.assertIsNone(page.locator(".shell").get_attribute("inert"))

    def test_tab_stays_inside_the_open_palette(self) -> None:
        page = self._open(self._context())
        page.keyboard.press("Control+k")
        field = page.locator("#sbpInput")
        expect(field).to_be_focused()
        page.keyboard.press("Tab")
        expect(field).to_be_focused()
        page.keyboard.press("Shift+Tab")
        expect(field).to_be_focused()

    def test_a_query_that_matches_nothing_says_so(self) -> None:
        page = self._open(self._context())
        page.keyboard.press("Control+k")
        page.locator("#sbpInput").type("zzzz")
        expect(page.locator("#sbpList .sbp-opt")).to_have_count(0)
        expect(page.locator("#sbpEmpty")).to_be_visible()
        expect(page.locator("#sbpEmpty")).to_have_text("No page matches that.")

    def test_the_palette_searches_the_arabic_labels_on_an_arabic_page(self) -> None:
        context = self._context(language="ar")
        page = self._open(context, language="ar")
        # The words are the template's Arabic, not a string this script built.
        expect(page.locator("#navFind .nav-find-t")).to_have_text("انتقل لصفحة…")

        page.keyboard.press("Control+k")
        field = page.locator("#sbpInput")
        expect(field).to_be_focused()
        # "تخطيط" — the Arabic for Section Planning is "تخطيط الشعب", and
        # Graduation Planning is "تخطيط التخرج".
        # Every destination, before a key is typed: the number the filtered
        # list has to be SMALLER than. Without this the assertions below hold
        # just as well on a palette that filtered nothing at all, because
        # `ranked('')` returns the lot.
        everything = page.locator("#sbpList .sbp-opt").count()
        self.assertGreater(everything, 10)

        field.type("تخطيط")
        options = page.locator("#sbpList .sbp-opt")
        matched = options.count()
        self.assertGreater(matched, 0)
        self.assertLess(matched, everything, "the Arabic query filtered nothing")

        labels = page.locator("#sbpList .sbp-opt .sbp-opt-t").all_text_contents()
        self.assertIn("تخطيط الشعب", labels)
        self.assertIn("تخطيط التخرج", labels)
        # Nothing got in that does not hold the needle, and the characters it
        # matched are the ones marked.
        for label in labels:
            self.assertIn("تخطيط", label, f"{label} does not contain the query")
        self.assertEqual(
            options.first.locator("mark").all_text_contents(),
            ["تخطيط"],
            "the Arabic highlight is not over the matched characters",
        )
        # An English name is not what an Arabic page offers.
        self.assertNotIn("Section Planning", labels)

    def test_the_palette_folds_a_shadda_and_maps_the_highlight_back(self) -> None:
        """Batch Recommender is «الاقتراحات المجمّعة» — with a shadda (U+0651).

        Typing the plain letters has to find it, which is `fold()` stripping
        the mark, and the highlight has to land on the characters the reader
        sees, which is `foldWithMap()` mapping folded indices back. Folding
        SHORTENS this label, so an identity map would mark the wrong run.
        """
        page = self._open(self._context(language="ar"), language="ar")
        page.keyboard.press("Control+k")
        page.locator("#sbpInput").type("المجمعة")

        option = page.locator("#sbpList .sbp-opt").first
        expect(option.locator(".sbp-opt-t")).to_have_text("الاقتراحات المجمّعة")
        # The match is a subsequence, so it marks runs. Joined, they are
        # exactly the letters typed — the shadda sits BETWEEN two runs and is
        # left unmarked, which is only possible if the folded indices were
        # mapped back onto the characters the reader sees.
        marks = option.locator("mark").all_text_contents()
        self.assertEqual("".join(marks), "المجمعة")
        self.assertNotIn("ّ", "".join(marks))

    def test_the_palette_folds_the_alef_forms(self) -> None:
        """Timetable Builder is «إنشاء الجداول», with an alef-hamza-below.

        Nobody types the hamza, so a plain alef has to reach it.

        Asserted on the MARKS, not on the label's presence: the group's own
        name is searched too, so an unfolded query can still drag this page in
        through its section and look like a match. Only a hit on the label
        itself marks characters, and only folding can produce one here.
        """
        page = self._open(self._context(language="ar"), language="ar")
        page.keyboard.press("Control+k")
        page.locator("#sbpInput").type("انشاء")

        options = page.locator("#sbpList .sbp-opt")
        labels = [t.strip() for t in options.locator(".sbp-opt-t").all_text_contents()]
        self.assertIn("إنشاء الجداول", labels)

        marks = options.nth(labels.index("إنشاء الجداول")).locator("mark").all_text_contents()
        self.assertEqual("".join(marks), "إنشاء", "the plain alef did not match the hamza form")

    def test_a_section_name_finds_the_pages_under_it(self) -> None:
        """A page is reachable by the name of the group it sits in.

        "timetabling" is no label's subsequence — after `timetabl` neither
        "Timetable Builder" nor "Timetable Workspace" can supply the `i` and
        then the `n` — so every one of these matches through the section
        fallback, and nothing else.
        """
        page = self._open(self._context())
        page.keyboard.press("Control+k")
        page.locator("#sbpInput").type("timetabling")

        options = page.locator("#sbpList .sbp-opt")
        self.assertGreater(options.count(), 0, "a section name finds nothing")
        sections = set(page.locator("#sbpList .sbp-opt .sbp-opt-sec").all_text_contents())
        self.assertEqual(sections, {"Timetabling"})

    def test_a_label_hit_outranks_a_section_hit(self) -> None:
        """ "adv" is in several labels AND in the Advising section's name.

        The pages that say it themselves come first; the rest of Advising
        follows. That ordering is the `+ 1000` in `ranked()`, and without it
        the two kinds interleave by raw score.
        """
        page = self._open(self._context())
        page.keyboard.press("Control+k")
        page.locator("#sbpInput").type("adv")

        labels = page.locator("#sbpList .sbp-opt .sbp-opt-t").all_text_contents()
        self.assertGreater(len(labels), 1)
        direct = [i for i, t in enumerate(labels) if "adv" in t.lower()]
        indirect = [i for i, t in enumerate(labels) if "adv" not in t.lower()]
        self.assertTrue(direct, "no label matched directly")
        self.assertTrue(indirect, "nothing matched through its section")
        self.assertLess(max(direct), min(indirect), "a section hit was ranked above a label hit")

    def test_the_shortcut_stands_down_where_the_dashboard_already_owns_it(self) -> None:
        # The dashboard's own Ctrl/Cmd+K jumps to a student, course or advisor
        # by id, and has no other way in. The row still opens the palette.
        page = self._open(self._context(), path="/")
        row = page.locator("#navFind")
        self.assertIsNone(row.get_attribute("aria-keyshortcuts"))
        expect(page.locator("#navFind .nav-find-kbd")).to_have_count(0)

        page.keyboard.press("Control+k")
        expect(page.locator("#cmdPalette")).to_be_visible()
        expect(page.locator("#cmdInput")).to_be_focused()
        expect(page.locator("#sbp")).to_have_count(0)

        page.keyboard.press("Escape")
        row.click()
        expect(page.locator("#sbp .sbp-panel")).to_be_visible()

    def test_the_search_row_says_the_shortcut_where_it_is_bound(self) -> None:
        page = self._open(self._context())
        row = page.locator("#navFind")
        self.assertEqual(row.get_attribute("aria-keyshortcuts"), "Control+K Meta+K")
        expect(page.locator("#navFind .nav-find-kbd")).to_have_text("Ctrl K")

    def test_the_search_rows_label_is_never_cut_short(self) -> None:
        """In a narrow sidebar, or in fonts as wide as CI's, the label and the
        shortcut badge do not both fit, and the label was cut to an ellipsis
        ("Go t…"). The badge yields: it shows where the label fits beside it,
        and only there."""
        clipped = (
            "() => { const t = document.querySelector('#navFind .nav-find-t');"
            " return t.scrollWidth > t.clientWidth; }"
        )
        settle = (
            "() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))"
        )
        badge_shown_at_full_width = {}
        for language in ("en", "ar"):
            page = self._open(self._context(language=language), language=language)
            badge = page.locator("#navFind .nav-find-kbd")
            for width in (1440, 1100, 900):
                page.set_viewport_size({"width": width, "height": 820})
                page.evaluate(settle)
                self.assertFalse(
                    page.evaluate(clipped),
                    f"the search row's label is cut short at {width}px ({language})",
                )
                if width == 1440:
                    badge_shown_at_full_width[language] = badge.is_visible()
            # In a sidebar too narrow for both, the badge goes, and it comes back
            # when there is room again.
            if language == "en":
                root = "document.documentElement.style"
                page.evaluate(f"{root}.setProperty('--sb-w', '150px')")
                page.evaluate("window.dispatchEvent(new Event('resize'))")
                page.evaluate(settle)
                expect(badge).to_be_hidden()
                self.assertFalse(page.evaluate(clipped))
                page.evaluate(f"{root}.removeProperty('--sb-w')")
                page.set_viewport_size({"width": 1440, "height": 820})
                page.evaluate(settle)
                expect(badge).to_be_visible()
                # Wider letters that come after the page.
                page.add_style_tag(content="#navFind * { letter-spacing: 4px !important; }")
                page.evaluate(LETTERS_CAME)
                expect(badge).to_be_hidden()
        # A badge that simply never showed would pass everything above.
        self.assertTrue(badge_shown_at_full_width["en"], "the badge never shows")

    def test_the_arabic_sidebar_reads_at_the_pages_scale(self) -> None:
        """Arabic draws smaller than Inter at the same size, so a page has an Arabic
        type scale, and the menu reads at it whatever its width. The product's
        name is Latin in both languages: Inter, as all Latin is."""
        probe = """() => {
          const style = selector => getComputedStyle(document.querySelector(selector));
          const title = style('.logo-title');
          return {
            link: style('.nav-a').fontSize,
            search: style('#navFind .nav-find-t').fontSize,
            role: [style('.u-rl').fontSize, style('.u-rl').fontFamily.split(',')[0].trim()],
            title: [title.fontWeight, title.fontFamily.split(',')[0].replace(/["']/g, '').trim()],
          };
        }"""
        for language, width, link, search, role in (
            ("ar", 1440, "15px", "13.5px", "12.5px"),
            ("ar", 1100, "15px", "13.5px", "12.5px"),
            ("en", 1440, "13px", "12px", "11px"),
        ):
            with self.subTest(language=language, width=width):
                page = self._open(self._context(language=language, width=width), language=language)
                seen = page.evaluate(probe)
                self.assertEqual((seen["link"], seen["search"]), (link, search), seen)
                self.assertEqual(seen["role"], [role, "Inter"], seen)
                self.assertEqual(seen["title"], ["600", "Inter"], seen)
                page.context.close()

    # ── The icon rail ────────────────────────────────────────────────────
    def test_staff_can_use_the_rail_until_the_next_page_load(self) -> None:
        context = self._context()
        page = self._open(context)
        sidebar = page.locator("#appSidebar")
        self.assertGreater(sidebar.bounding_box()["width"], 200)

        toggle = page.locator("#sbRailToggle")
        self.assertEqual(toggle.get_attribute("aria-expanded"), "true")
        toggle.click()
        self.assertEqual(toggle.get_attribute("aria-expanded"), "false")
        self.assertAlmostEqual(sidebar.bounding_box()["width"], 52, delta=2)
        # Its name says what pressing it does now, in the page's language.
        expect(toggle).to_have_accessible_name("Expand the menu")

        again = self._open(context, path="/section-planning/")
        self.assertGreater(again.locator("#appSidebar").bounding_box()["width"], 200)
        expect(again.locator("#sbRailToggle")).to_have_attribute("aria-expanded", "true")
        expect(again.locator("#nav-lbl-timetabling")).to_have_attribute("aria-expanded", "true")
        expect(again.locator("#menu .nav-lbl[aria-expanded=false]")).to_have_count(4)

    def test_a_tool_that_uses_the_whole_window_starts_with_the_rail(self) -> None:
        """The pages of a large grid give it the room. Whoever opens the menu on one of them has it
        open on the others, and the rest of the site starts with the whole menu as ever."""
        workspace, exams = "/timetable-workspace/", "/exam-timetable/"
        # Before any script of the page has run, in both languages.
        for language in ("en", "ar"):
            first = self._before_the_module("", path=workspace, language=language)
            expect(first.locator("#appSidebar")).to_have_css("width", "52px")
            first.context.close()

        context = self._context()
        width = lambda page: page.locator("#appSidebar").bounding_box()["width"]  # noqa: E731
        page = self._open(context, path=workspace)
        toggle = page.locator("#sbRailToggle")
        expect(toggle).to_have_attribute("aria-expanded", "false")
        expect(toggle).to_have_accessible_name("Expand the menu")
        self.assertGreater(width(self._open(context)), 200)
        toggle.click()
        self.assertGreater(width(page), 200)
        other = self._open(context, path=exams)
        self.assertGreater(width(other), 200)
        expect(other.locator("#sbRailToggle")).to_have_attribute("aria-expanded", "true")
        other.locator("#sbRailToggle").click()
        self.assertAlmostEqual(width(self._open(context, path=workspace)), 52, delta=2)
        self.assertGreater(width(self._open(context)), 200)

    def test_on_a_phone_a_tool_has_the_whole_menu_in_its_drawer(self) -> None:
        page = self._open(self._context(width=390), path="/timetable-workspace/")
        page.locator(".sidebar-toggle").click()
        expect(page.locator("#appSidebar .logo-words")).to_be_visible()
        self.assertGreater(page.locator("#appSidebar").bounding_box()["width"], 200)

    def test_the_rail_has_one_icon_for_each_group_and_its_pages_open_beside_it(self) -> None:
        """Forty pages have no forty icons anybody knows. The rail shows the groups; the pages of
        one open beside its icon, by name, under the pointer and for the keyboard."""
        page = self._open(self._context())
        page.locator("#sbRailToggle").click()

        heading, pages = page.locator("#nav-lbl-admin"), page.locator("#nav-grp-admin")
        # The words are clipped, not removed: they are still the button's name.
        expect(heading).to_have_accessible_name("Administration")
        self.assertLess(heading.locator(".nav-lbl-t").bounding_box()["width"], 4)
        expect(page.locator("#menu .nav-lbl:visible")).to_have_count(5)
        expect(page.locator("#menu .nav-grp-items:visible")).to_have_count(0)

        link = page.locator('.sidebar .nav-a[href="/db-admin/"]')
        heading.hover()
        expect(link).to_be_visible()
        expect(link).to_have_accessible_name("DB Admin Panel")
        # Nothing cuts the names off at the rail's edge, and the pointer can go to them.
        self.assertGreater(
            link.bounding_box()["x"], page.locator("#appSidebar").bounding_box()["width"]
        )
        link.hover()
        expect(link).to_be_visible()

        # Escape puts them away (WCAG 1.4.13), and they come back on another visit.
        page.keyboard.press("Escape")
        expect(pages).to_be_hidden()
        page.mouse.move(900, 500)
        heading.hover()
        expect(pages).to_be_visible()
        page.mouse.move(900, 500)
        expect(pages).to_be_hidden()

        # With the keyboard: on the icon, then into the names, and back out with Escape.
        heading.focus()
        expect(pages).to_be_visible()
        page.keyboard.press("Enter")
        first = pages.locator(".nav-a").first
        expect(first).to_be_focused()
        page.keyboard.press("Escape")
        expect(pages).to_be_hidden()
        expect(heading).to_be_focused()

    def test_a_page_of_its_own_has_its_name_beside_the_rail(self) -> None:
        page = self._open(self._context())
        page.locator("#sbRailToggle").click()
        link, tip = page.locator('.sidebar .nav-a[href="/#overview"]'), page.locator(".sb-tip")
        expect(link).to_have_accessible_name("Dashboard")
        link.hover()
        expect(tip).to_be_visible()
        expect(tip).to_have_text("Dashboard")
        page.keyboard.press("Escape")
        expect(tip).not_to_be_visible()
        # And it comes up on keyboard focus too, not only under a pointer.
        page.locator("#navFind").focus()
        expect(tip).to_be_visible()
        expect(tip).to_have_text("Go to page…")

    def test_the_rail_centres_its_icons_and_never_scrolls(self) -> None:
        for language in ("en", "ar"):
            page = self._open(
                self._context(language=language, height=620), path="/planner/", language=language
            )
            page.locator("#sbRailToggle").click()
            rail = page.locator("#appSidebar").bounding_box()
            icons = page.locator("#menu .nav-section-icon, #menu .nav-own > .i, #navFind .i")
            self.assertGreaterEqual(icons.count(), 7)
            for icon in icons.all():
                box = icon.bounding_box()
                self.assertAlmostEqual(
                    box["x"] + box["width"] / 2, rail["x"] + rail["width"] / 2, delta=2
                )
            foot = page.locator(".s-foot").bounding_box()
            last = page.locator("#menu .nav-lbl").last.bounding_box()
            self.assertLessEqual(last["y"] + last["height"], foot["y"])
            self.assertLessEqual(foot["y"] + foot["height"], 620)

    def test_the_rail_has_no_toggle_on_a_phone(self) -> None:
        # There the sidebar is already a drawer the hamburger opens, and there
        # is no rail to collapse to. Asserted with the DRAWER OPEN: with it
        # shut the whole sidebar is hidden, and the assertion would hold
        # whatever the rule said.
        context = self._context()
        page = self._open(context)
        page.set_viewport_size({"width": 390, "height": 760})
        page.locator(".sidebar-toggle").click()
        expect(page.locator("#navFind")).to_be_visible()
        expect(page.locator("#sbRailToggle")).not_to_be_visible()

    def test_the_rails_controls_stay_big_enough_to_hit(self) -> None:
        """The search row stacks into a column on the rail.

        A column sizes its children to their content, and the button's
        `flex: 1` buys height there, not width — so the button has to be told
        to stretch or it collapses to its icon. Both controls owe the 24px of
        WCAG 2.5.8, and the button should fill the rail as the nav links do.
        """
        page = self._open(self._context())
        page.locator("#sbRailToggle").click()
        rail = page.locator("#appSidebar")
        self.assertAlmostEqual(rail.bounding_box()["width"], 52, delta=2)

        button = page.locator("#navFind").bounding_box()
        toggle = page.locator("#sbRailToggle").bounding_box()
        self.assertGreaterEqual(button["width"], 24, "the rail's search button is too small")
        self.assertGreaterEqual(button["height"], 24, "the rail's search button is too short")
        self.assertGreaterEqual(toggle["width"], 24)
        self.assertGreaterEqual(toggle["height"], 24)

        # It spans its row — the rail less that row's own 8px gutters — rather
        # than sitting as a lone icon-sized box. (The nav links below sit in
        # `.nav-sec`, which keeps a different gutter, so they are not the
        # yardstick.)
        row = page.locator(".nav-find").bounding_box()
        self.assertAlmostEqual(
            button["width"], row["width"] - 16, delta=2, msg="the button did not stretch"
        )
        # And both are still centred on the rail.
        centre = rail.bounding_box()["x"] + rail.bounding_box()["width"] / 2
        for name, box in (("button", button), ("toggle", toggle)):
            self.assertAlmostEqual(box["x"] + box["width"] / 2, centre, delta=2, msg=name)

    # ── Applied before the first paint ───────────────────────────────────
    def _before_the_module(
        self, stored: str, width: int = 1440, *, path: str = "/planner/", language: str = "en"
    ):
        """Pause the script request and inspect the sidebar drawn by the head and CSS."""
        context = self._context(language=language, width=width)
        context.add_init_script(f"try {{ {stored} }} catch (e) {{}}")
        context.route("**/sidebar-nav.js*", lambda route: None)
        page = context.new_page()
        page.goto(f"{self.live_server_url}{path}", wait_until="commit")
        page.locator("#sbRailToggle").wait_for(state="attached")
        return page

    def test_staff_first_paint_is_full_width_even_with_an_old_saved_rail(self) -> None:
        page = self._before_the_module("localStorage.setItem('sidebar-rail', '1');")
        self.assertGreater(page.locator("#appSidebar").bounding_box()["width"], 200)
        expect(page.locator("#menu .nav-grp-items:visible")).to_have_count(1)

    def test_the_head_script_alone_draws_a_collapsed_group(self) -> None:
        page = self._before_the_module(
            "localStorage.setItem('sidebar-nav-collapsed', JSON.stringify(['advising']));"
        )
        expect(page.locator("#nav-grp-advising")).not_to_be_visible()
        expect(page.locator('#nav-grp-timetabling a[href="/planner/"]')).to_be_visible()

    def test_navigation_links_are_available_if_the_sidebar_script_fails(self) -> None:
        context = self._context()
        context.route("**/sidebar-nav.js*", lambda route: route.abort())
        page = self._open(context, path="/planner/")
        expect(page.locator("#menu .nav-grp-items:visible")).to_have_count(5)
        expect(page.locator('.sidebar .nav-a[href="/planner/"]')).to_be_visible()

    def test_a_tampered_store_cannot_put_anything_into_the_attribute(self) -> None:
        # Without the module, so this is the <head> block's own filter.
        page = self._before_the_module(
            "localStorage.setItem('sidebar-nav-collapsed',"
            " JSON.stringify(['advising', 'x\" onload=\"1', 42, 'Insights']));",
            width=390,
        )
        self.assertEqual(
            page.evaluate("document.documentElement.getAttribute('data-sidebar-collapsed')"),
            "advising",
        )

    def test_a_store_that_is_not_a_list_is_simply_ignored(self) -> None:
        context = self._context(width=390)
        context.add_init_script(
            "try { localStorage.setItem('sidebar-nav-collapsed', 'not json at all'); } catch (e) {}"
        )
        page = self._open(context, path="/planner/")
        page.locator(".sidebar-toggle").click()
        self.assertIsNone(
            page.evaluate("document.documentElement.getAttribute('data-sidebar-collapsed')")
        )
        expect(page.locator("#nav-grp-advising")).to_be_visible()

    # ── Section groups ───────────────────────────────────────────────────
    def test_arabic_sidebar_lines_start_at_the_right(self) -> None:
        """Every line of every name hugs the right edge, in Arabic too. At a desk the Arabic menu is
        wide enough for a name to stand in one line; a name that is longer than it wraps."""
        for width, more in ((1440, ""), (900, " لكل قسم من أقسام الكلية")):
            with self.subTest(width=width):
                context = self._context(language="ar", width=width)
                page = self._open(context, path="/", language="ar")
                page.evaluate(
                    """more => {
                      document.querySelectorAll('#menu .nav-lbl[aria-expanded=false]').forEach(b => b.click());
                      document.querySelectorAll('#menu .nav-t').forEach(t => { t.textContent += more; });
                    }""",
                    more,
                )
                names = page.evaluate(
                    """() => [...document.querySelectorAll('#menu .nav-t, #menu .nav-lbl-t')]
                      .filter(t => t.getClientRects().length)
                      .map(t => { const r = document.createRange(); r.selectNodeContents(t);
                        const right = t.getBoundingClientRect().right;
                        const number = t.parentElement.querySelector('.nav-badge, .nav-soon');
                        return [t.textContent.trim(), Boolean(number),
                          [...r.getClientRects()].map(x => Math.round(right - x.right))]; })"""
                )
                self.assertGreater(len(names), 10, names)
                in_two = [name for name, number, lines in names if len(lines) > 1 and not number]
                self.assertEqual(bool(in_two), bool(more), in_two)
                strays = [name for name, _, lines in names if max(lines) > 1]
                self.assertEqual(strays, [], names)

    def test_staff_heading_density_on_desktop_and_large_touchscreens(self) -> None:
        for language, width, touch, height, letters in (
            ("en", 1440, False, 30, "13px"),
            ("ar", 1440, False, 30, "15px"),
            ("en", 1440, True, 44, "13px"),  # a finger on a wide screen
        ):
            with self.subTest(language=language, width=width, touch=touch):
                context = self._context(language=language, width=width, touch=touch)
                page = self._open(context, path="/", language=language)
                headings = page.locator("#menu .nav-lbl[aria-expanded=false]")
                expect(headings).to_have_count(5)
                rows = [heading.bounding_box() for heading in headings.all()]
                self.assertEqual([row["height"] for row in rows], [height] * 5)
                for above, below in pairwise(rows):
                    self.assertEqual(below["y"] - above["y"] - above["height"], 1)
                first = headings.first
                icon = first.locator(".nav-section-icon").bounding_box()
                self.assertEqual((icon["width"], icon["height"]), (16, 16))
                expect(first.locator(".nav-lbl-t")).to_have_css("font-size", letters)

                page.locator("#menu .nav-own").last.focus()
                page.keyboard.press("Tab")
                expect(first).to_be_focused()
                expect(first).to_have_css("outline-width", "2px")
                expect(first).to_have_css("outline-offset", "2px")

    def test_staff_desktop_opens_the_current_dashboard_section_on_load_and_reload(self) -> None:
        for lang in ("en", "ar"):
            page = self._open(self._context(language=lang), path="/#batch", language=lang)
            headers = page.locator("#menu .nav-lbl")
            expect(headers).to_have_count(5)
            expect(headers.locator('.nav-section-icon[aria-hidden="true"]:visible')).to_have_count(
                5
            )
            expect(page.locator("#menu .nav-lbl[aria-expanded=false]")).to_have_count(4)
            expect(page.locator("#menu .nav-grp-items:visible")).to_have_count(1)
            self.assertGreater(page.locator("#appSidebar").bounding_box()["width"], 200)

            current = page.locator("#menu .nav-grp.is-current-section")
            expect(current).to_have_count(1)
            expect(current).to_have_attribute("data-group", "advising")
            advising = page.locator("#nav-lbl-advising")
            expect(advising).to_have_attribute("aria-current", "location")
            expect(advising).to_have_attribute("aria-expanded", "true")
            advising.focus()
            page.keyboard.press("Enter")
            expect(advising).to_have_attribute("aria-expanded", "false")
            expect(page.locator("#menu .nav-grp-items:visible")).to_have_count(0)
            page.reload()
            expect(advising).to_have_attribute("aria-expanded", "true")
            expect(page.locator("#menu .nav-a.active")).to_be_visible()
            expect(advising).to_have_attribute("aria-current", "location")

    def test_navigation_between_standalone_pages_and_dashboard_panels_opens_the_group(self) -> None:
        page = self._open(self._context(), path="/")
        expect(page.locator("#menu .nav-lbl[aria-expanded=false]")).to_have_count(5)
        page.locator("#nav-lbl-timetabling").click()
        planner = page.locator('#menu a[href="/planner/"]')
        planner.click()
        expect(page).to_have_url(f"{self.live_server_url}/planner/")
        expect(planner).to_be_visible()
        expect(page.locator("#nav-lbl-timetabling")).to_have_attribute("aria-expanded", "true")
        page.reload()
        expect(planner).to_be_visible()

        page.locator("#nav-lbl-timetabling").click()
        expect(planner).to_be_hidden()
        page.locator("#nav-lbl-curriculum").click()
        plan = page.locator('#menu a[href="/#plan"]')
        plan.click()
        expect(page).to_have_url(f"{self.live_server_url}/#plan")
        expect(plan).to_be_visible()
        prereq = page.locator('#menu a[href="/#prereq"]')
        prereq.click()
        expect(page).to_have_url(f"{self.live_server_url}/#prereq")
        expect(prereq).to_be_visible()
        page.go_back()
        expect(page).to_have_url(f"{self.live_server_url}/#plan")
        expect(plan).to_be_visible()
        page.go_back()
        expect(page).to_have_url(f"{self.live_server_url}/planner/")
        expect(planner).to_be_visible()

    def test_current_section_stays_highlighted_when_other_sections_open(self) -> None:
        for theme in ("light", "dark"):
            page = self._open(self._context(theme=theme))
            current = page.locator("#nav-lbl-timetabling")
            other = page.locator("#nav-lbl-insights")
            expect(current).to_have_attribute("aria-expanded", "true")
            expect(current).to_have_attribute("aria-current", "location")
            # Its name is the strong one; the green belongs to the page itself.
            weight = "(button) => +getComputedStyle(button).fontWeight"
            self.assertGreater(current.evaluate(weight), other.evaluate(weight), theme)
            ink = "(button) => getComputedStyle(button).color"
            self.assertNotEqual(current.evaluate(ink), other.evaluate(ink), theme)
            other.click()
            expect(other).to_have_attribute("aria-expanded", "true")
            expect(current).to_have_attribute("aria-expanded", "true")
            expect(current).to_have_attribute("aria-current", "location")
            expect(page.locator("#menu .nav-lbl[aria-current]")).to_have_count(1)

    def test_nested_staff_routes_highlight_the_closest_navigation_link(self) -> None:
        context = self._context()
        # These are tools, which start with the rail: here somebody has opened the menu.
        context.add_init_script("localStorage.setItem('sidebar-tool-open', '1')")
        for route, href in (
            ("/exam-timetable/rosters/", "/exam-timetable/"),
            ("/timetable-workspace/graph/", "/timetable-workspace/graph/"),
        ):
            page = self._open(context, path=route)
            active = page.locator("#menu .nav-a.active")
            expect(active).to_have_count(1)
            expect(active).to_have_attribute("href", href)
            expect(active).to_be_visible()
            expect(page.locator("#nav-lbl-timetabling")).to_have_attribute(
                "aria-current", "location"
            )
            expect(page.locator("#menu .nav-grp-items:visible")).to_have_count(1)

    def test_the_drawer_remembers_a_collapsed_group(self) -> None:
        context = self._context(width=390)
        page = self._open(context, path="/planner/")
        page.locator(".sidebar-toggle").click()
        header = page.locator('.nav-grp[data-group="advising"] .nav-lbl')
        self.assertEqual(header.get_attribute("aria-expanded"), "true")

        header.click()
        self.assertEqual(header.get_attribute("aria-expanded"), "false")
        expect(page.locator("#nav-grp-advising")).not_to_be_visible()
        self.assertEqual(
            page.evaluate("localStorage.getItem('sidebar-nav-collapsed')"), '["advising"]'
        )

        again = self._open(context, path="/planner/")
        again.locator(".sidebar-toggle").click()
        expect(again.locator("#nav-grp-advising")).not_to_be_visible()
        self.assertEqual(
            again.locator('.nav-grp[data-group="advising"] .nav-lbl').get_attribute(
                "aria-expanded"
            ),
            "false",
        )

    def test_the_drawer_opens_the_current_pages_group_on_arrival(self) -> None:
        context = self._context(width=390)
        page = self._open(context, path="/planner/")
        page.locator(".sidebar-toggle").click()
        # Two groups away from this page, and one that holds it.
        page.locator('.nav-grp[data-group="advising"] .nav-lbl').click()
        page.locator('.nav-grp[data-group="timetabling"] .nav-lbl').click()
        self.assertEqual(
            page.evaluate("localStorage.getItem('sidebar-nav-collapsed')"),
            '["advising","timetabling"]',
        )

        # /planner/ is in Timetabling: that group comes back, and stops being
        # remembered as collapsed, so the two never disagree.
        again = self._open(context, path="/planner/")
        again.locator(".sidebar-toggle").click()
        expect(again.locator("#nav-grp-timetabling")).to_be_visible()
        expect(again.locator('.sidebar .nav-a.active[href="/planner/"]')).to_be_visible()
        expect(again.locator("#nav-grp-advising")).not_to_be_visible()
        self.assertEqual(
            again.evaluate("localStorage.getItem('sidebar-nav-collapsed')"), '["advising"]'
        )

    def test_the_phone_drawer_is_a_touch_surface(self) -> None:
        """Every control of the drawer is a 44px target, the account's own among them; its rows
        and its search row read at 16px or more, which also stops iOS zooming into a field; and it
        is 320px wide, so a page's name stands on one line (measured with the real fonts: these
        tests load none). The whole drawer scrolls as one and opens at its top: the person's menu
        stands after the pages and takes no room from them."""
        probe = """() => {
          const sb = document.getElementById('appSidebar');
          const nav = sb.querySelector('.nav-sec');
          const style = (el) => getComputedStyle(el);
          const size = (selector) => parseFloat(style(sb.querySelector(selector)).fontSize);
          const height = (selector) => sb.querySelector(selector).getBoundingClientRect().height;
          const drawn = [...sb.querySelectorAll('a[href], button, summary')]
            .filter((el) => el.checkVisibility({ checkVisibilityCSS: true }));
          const small = drawn
            .map((el) => { const r = el.getBoundingClientRect();
              return [el.id || el.className, +r.width.toFixed(2), +r.height.toFixed(2)]; })
            .filter(([, w, h]) => w < 44 - 0.01 || h < 44 - 0.01);
          const heading = style(sb.querySelector('.nav-lbl'));
          return {
            width: sb.getBoundingClientRect().width, controls: drawn.length, small,
            rows: [height('.nav-lbl'), height('.nav-a:not(.nav-own)')],
            words: [size('.nav-a'), size('.nav-lbl-t'), size('#navFind'), size('.acct-t')],
            quiet: [size('.u-rl'), size('.logo-sub'), size('.acct-credit')],
            headingSet: [heading.fontWeight, heading.textTransform],
            sideways: Math.max(sb.scrollWidth - sb.clientWidth, nav.scrollWidth - nav.clientWidth),
            listScrolls: nav.scrollHeight - nav.clientHeight, top: sb.scrollTop,
          };
        }"""
        for language, least in (("en", 11), ("ar", 12.5)):
            with self.subTest(language=language):
                page = self._open(
                    self._context(language=language, width=390, height=844), language=language
                )
                page.locator(".sidebar-toggle").click()
                expect(page.locator("#appSidebar")).to_be_visible()
                self.assertEqual(
                    page.evaluate("document.getElementById('appSidebar').scrollTop"), 0
                )
                # The person's menu stands open in the drawer.
                expect(page.locator("#themeToggle")).to_be_visible()
                for width, height, drawer in ((390, 844, 320), (360, 740, 304), (667, 375, 320)):
                    # A narrow phone keeps 56px of the page beside the drawer to close it with.
                    page.set_viewport_size({"width": width, "height": height})
                    seen = page.evaluate(probe)
                    self.assertEqual(seen["width"], drawer, seen)
                    self.assertGreaterEqual(seen["controls"], 30, seen)
                    self.assertEqual(seen["small"], [], seen)
                    self.assertGreaterEqual(min(seen["rows"]), 44, seen)
                    self.assertGreaterEqual(min(seen["words"]), 16, seen)
                    self.assertGreaterEqual(min(seen["quiet"]), least, seen)
                    self.assertEqual(seen["headingSet"], ["500", "none"], seen)
                    self.assertLessEqual(seen["sideways"], 1, seen)
                    self.assertLessEqual(seen["listScrolls"], 1, seen)
                page.context.close()

    # ── What waits behind the closed "Advising" section ──────────────────
    def _waiting(
        self, requests: int, feedback: int = 0, cases: int = 0, letters: int | None = None
    ) -> None:
        """So many wait on this person from now on. The counts themselves are tested with
        their features; here the page is what matters."""
        switches = override_settings(
            TIMETABLE_REQUESTS_ENABLED=True,
            TIMETABLE_FEEDBACK_ENABLED=True,
            STUDENT_ADVISOR_V2_ENABLED=True,
            EXTENSIONS_ENABLED=letters is not None,
        )
        switches.enable()
        self.addCleanup(switches.disable)
        for name, count in (
            ("_requests_waiting_on", requests),
            ("_feedback_waiting_on", feedback),
            ("_escalations_waiting", cases),
        ):
            counted = mock.patch.object(sidebar_context, name, return_value=count)
            counted.start()
            self.addCleanup(counted.stop)
        waits = mock.patch(
            "core.services.extensions.requests.waiting_for", return_value=letters or 0
        )
        waits.start()
        self.addCleanup(waits.stop)

    def test_a_second_section_with_a_number_folds_and_counts_like_the_first(self) -> None:
        """The student services have their own section and their own number. On a phone the
        button of the closed menu names the sum of both, so nothing that waits is missed."""
        self._waiting(2, 1, letters=4)
        for language, closed, all_closed in (
            ("en", "Services (Waiting: 4)", "Open navigation (Waiting: 7)"),
            ("ar", "الخدمات (بانتظار الإجراء: 4)", "فتح قائمة التنقل (بانتظار الإجراء: 7)"),
        ):
            with self.subTest(language=language):
                page = self._open(self._context(language=language), path="/", language=language)
                heading = page.locator("#nav-lbl-services")
                number = heading.locator(".nav-badge")
                expect(page.locator("#nav-grp-services")).to_be_hidden()
                expect(heading).to_have_accessible_name(closed)
                expect(number).to_be_visible()
                heading.click()
                expect(number).to_be_hidden()
                link = page.locator('#nav-grp-services a[href="/ops/training/"]')
                expect(link.locator(".nav-badge")).to_have_text("4")
                expect(link.locator(".nav-badge")).to_be_visible()

                page.set_viewport_size({"width": 390, "height": 844})
                page.reload()
                button = page.locator(".sidebar-toggle")
                expect(button).to_have_accessible_name(all_closed)
                expect(button.locator(".sidebar-toggle-dot")).to_be_visible()
                page.context.close()

    def test_the_closed_advising_heading_shows_how_many_wait_behind_it(self) -> None:
        """On a computer a page unfolds its own section alone, so the numbers beside the
        Advising links were hidden on every other page, the first one among them: nobody was
        told that a student had sent a timetable. The closed heading has their sum, beside its
        arrow. Unfolded, the links say it themselves."""
        self._waiting(2, 1)
        for language, closed, opened in (
            ("en", "Advising (Waiting: 3)", "Advising"),
            ("ar", "الإرشاد (بانتظار الإجراء: 3)", "الإرشاد"),
        ):
            with self.subTest(language=language):
                page = self._open(self._context(language=language), path="/", language=language)
                heading = page.locator("#nav-lbl-advising")
                number = heading.locator(".nav-badge")
                expect(heading).to_have_attribute("aria-expanded", "false")
                expect(number).to_be_visible()
                expect(number).to_have_text("3")
                expect(heading).to_have_accessible_name(closed)

                heading.click()
                expect(number).to_be_hidden()
                expect(heading).to_have_accessible_name(opened)
                links = page.locator("#nav-grp-advising .nav-badge:not(.sidebar-badge):visible")
                expect(links).to_have_text(["2", "1"])

                # The next page folds the section again, and one of its own unfolds it.
                page.goto(f"{self.live_server_url}/planner/")
                expect(number).to_be_visible()
                page.goto(f"{self.live_server_url}{REQUESTS}")
                expect(links).to_have_text(["2", "1"])
                expect(number).to_be_hidden()
                page.context.close()

    def test_every_number_stands_whole_after_its_words_and_the_headings_beside_its_arrow(
        self,
    ) -> None:
        rows = (
            "[...document.querySelectorAll('#menu .nav-lbl')]"
            ".map((row) => row.getBoundingClientRect().height)"
        )
        for waiting in (3, 128):
            self._waiting(waiting, waiting, waiting)
            for language in ("en", "ar"):
                page = self._open(self._context(language=language), path="/", language=language)
                for width, wide in ((1440, False), (1100, False), (900, False), (900, True)):
                    with self.subTest(
                        waiting=waiting, language=language, width=width, wide_fonts=wide
                    ):
                        page.set_viewport_size({"width": width, "height": 820})
                        if wide:
                            page.evaluate(WIDE_FONTS)
                        heading = page.locator("#nav-lbl-advising")
                        (closed,) = page.evaluate(NUMBERS)
                        beside = closed["places"][3] - closed["places"][2]
                        self.assertLessEqual(beside, 12, closed)
                        # The row is no taller for its number than the others are.
                        heights = page.evaluate(rows)
                        self.assertEqual(heights[0], min(heights))
                        heading.click()
                        links = page.evaluate(NUMBERS)
                        self.assertEqual(len(links), 3)
                        for seen in (closed, *links):
                            self.assertEqual(seen["places"], sorted(seen["places"]), seen)
                            across, tall = seen["size"]
                            self.assertAlmostEqual(tall, 18, delta=0.5, msg=seen)
                            self.assertAlmostEqual(seen["off"], 0, delta=1, msg=seen)
                            if waiting == 3:
                                self.assertAlmostEqual(across, 20, delta=0.5, msg=seen)
                            # No digit touches the border.
                            self.assertGreaterEqual(seen["room"], 6, seen)
                        heading.click()
                page.context.close()

    def test_the_number_is_drawn_before_the_sidebar_script_and_never_beside_open_links(
        self,
    ) -> None:
        self._waiting(3)
        # The script is still on its way: the <head> has folded every section but the page's.
        page = self._before_the_module("")
        number = page.locator("#nav-lbl-advising .nav-badge")
        expect(page.locator("#nav-grp-advising")).to_be_hidden()
        expect(number).to_be_visible()

        # It never comes: every link is shown, with its own number.
        context = self._context()
        context.route("**/sidebar-nav.js*", lambda route: route.abort())
        page = self._open(context, path="/planner/")
        number = page.locator("#nav-lbl-advising .nav-badge")
        link = page.locator(f'#nav-grp-advising a[href="{REQUESTS}"] .nav-badge')
        expect(link).to_be_visible()
        expect(number).to_be_hidden()

        # Opened narrow, a window keeps what was folded by hand earlier. Then it is widened, and
        # the script is still on its way.
        page = self._before_the_module(
            "localStorage.setItem('sidebar-nav-collapsed', JSON.stringify(['advising']));",
            width=760,
        )
        page.set_viewport_size({"width": 1440, "height": 820})
        expect(page.locator("#nav-grp-timetabling")).to_be_visible()
        expect(page.locator("#nav-grp-advising")).to_be_hidden()
        expect(page.locator("#nav-lbl-advising .nav-badge")).to_be_visible()

        # The rail has no room for a number: its icon takes a dot, and the pages beside it
        # say how many.
        page = self._open(self._context(), path="/planner/")
        number = page.locator("#nav-lbl-advising .nav-badge")
        link = page.locator(f'#nav-grp-advising a[href="{REQUESTS}"] .nav-badge')
        page.locator("#sbRailToggle").click()
        expect(number).to_be_visible()
        self.assertEqual(number.bounding_box()["width"], 8)
        expect(page.locator("#nav-lbl-advising")).to_have_accessible_name("Advising (Waiting: 3)")
        page.locator("#nav-lbl-advising").hover()
        expect(link).to_be_visible()
        expect(link).to_have_text("3")

    def test_a_phones_menu_button_says_that_something_waits_while_the_menu_is_closed(self) -> None:
        """On a phone the whole menu is closed, and every number is inside it: the button has a dot,
        and its name says how many."""
        self._waiting(9, 2, 1)
        for language, closed, opened in (
            ("en", "Open navigation (Waiting: 12)", "Close navigation"),
            ("ar", "فتح قائمة التنقل (بانتظار الإجراء: 12)", "إغلاق قائمة التنقل"),
        ):
            with self.subTest(language=language):
                page = self._open(
                    self._context(language=language, width=390, height=844), language=language
                )
                button = page.locator(".sidebar-toggle")
                dot = button.locator(".sidebar-toggle-dot")
                expect(button).to_have_accessible_name(closed)
                expect(dot).to_be_in_viewport(ratio=1)
                # On the corner: it hides none of the three lines that say "menu".
                lines = button.locator(".sidebar-toggle-icon").bounding_box()
                mark = dot.bounding_box()
                self.assertLessEqual(mark["y"] + mark["height"], lines["y"] + 1, (mark, lines))

                button.click()
                expect(button).to_have_accessible_name(opened)
                expect(dot).to_be_hidden()
                heading = page.locator("#nav-lbl-advising")
                expect(heading.locator(".nav-badge")).to_be_hidden()
                expect(
                    page.locator("#nav-grp-advising .nav-badge:not(.sidebar-badge):visible")
                ).to_have_text(["9", "2", "1"])
                # A section folded by hand says it on its heading, as on a computer.
                heading.click()
                expect(heading.locator(".nav-badge")).to_be_visible()
                expect(heading.locator(".nav-badge")).to_have_text("12")

                page.keyboard.press("Escape")
                expect(button).to_have_accessible_name(closed)
                expect(dot).to_be_visible()
                page.context.close()

    def test_nothing_waiting_puts_no_number_on_the_heading_or_the_button(self) -> None:
        self._waiting(0)
        page = self._open(self._context(), path="/")
        expect(page.locator("#nav-lbl-advising")).to_have_accessible_name("Advising")
        expect(page.locator("#nav-lbl-advising .nav-badge")).to_have_count(0)
        page.set_viewport_size({"width": 390, "height": 844})
        button = page.locator(".sidebar-toggle")
        expect(button).to_be_visible()
        expect(button).to_have_accessible_name("Open navigation")
        expect(button.locator(".sidebar-toggle-dot")).to_have_count(0)

    def test_the_number_can_be_read_in_light_and_dark(self) -> None:
        """Also on the tinted heading of the page's own section. On the phone's button it is a dot."""
        self._waiting(3)
        # A figure stands on its own background, an icon on its parent's.
        contrast = CONTRAST.replace("behind(el.parentElement)", "behind(el)")
        self.assertNotEqual(contrast, CONTRAST)
        for theme in ("light", "dark"):
            page = self._open(self._context(theme=theme), path=REQUESTS)
            heading = page.locator("#nav-lbl-advising")
            expect(heading).to_have_attribute("aria-current", "location")
            heading.click()
            expect(heading.locator(".nav-badge")).to_be_visible()
            seen = {"own section": page.evaluate(contrast, "#nav-lbl-advising .nav-badge")}
            page.set_viewport_size({"width": 390, "height": 844})
            expect(page.locator(".sidebar-toggle-dot")).to_be_visible()
            page.set_viewport_size({"width": 1440, "height": 820})
            page.goto(f"{self.live_server_url}/planner/")
            expect(heading.locator(".nav-badge")).to_be_visible()
            seen["another section"] = page.evaluate(contrast, "#nav-lbl-advising .nav-badge")
            for place, ratio in seen.items():
                with self.subTest(theme=theme, place=place):
                    self.assertGreaterEqual(ratio, 4.5, seen)
            page.context.close()

    # ── The person at the foot of the menu ───────────────────────────────
    def test_a_long_username_is_whole_and_leaves_its_neighbours_alone(self) -> None:
        """The advisors sign in as first_father_family: one word of up to 26 letters. It could
        not wrap, so it squeezed the initials beside it and ran over the sign of the menu. It
        goes on to the next line after an underscore."""
        people = get_user_model().objects.filter(username="sidebar-nav")
        person = people.get().pk
        for username, short in (
            ("ali_omar", True),
            ("mohammed_abdullah_alharbi", False),
            # No sign to break after: anywhere is better than over the menu's sign.
            ("mohammedabdulrahmanalharbi", False),
        ):
            get_user_model().objects.filter(pk=person).update(username=username)
            for language in ("en", "ar"):
                page = self._open(self._context(language=language), language=language)
                for width, wide in (
                    (1440, False),
                    (1100, False),
                    (900, False),
                    (900, True),
                    (390, True),
                ):
                    with self.subTest(
                        username=username, language=language, width=width, wide_fonts=wide
                    ):
                        page.set_viewport_size({"width": width, "height": 820})
                        if wide:
                            page.evaluate(WIDE_FONTS)
                        if width == 390:
                            page.locator(".sidebar-toggle").click()
                        seen = page.evaluate(PERSON)
                        self.assertEqual("".join(seen["lines"]), username, seen)
                        self.assertEqual(seen["places"], sorted(seen["places"]), seen)
                        across, tall = seen["initials"]
                        self.assertAlmostEqual(across, tall, delta=0.5, msg=seen)
                        self.assertGreaterEqual(across, 28 - 0.5, seen)
                        self.assertEqual(seen["broken"], [], seen)
                        if short:
                            self.assertEqual(len(seen["lines"]), 1, seen)
                            self.assertAlmostEqual(seen["tall"], 1.3, delta=0.05, msg=seen)
                        elif width == 900:
                            self.assertGreater(len(seen["lines"]), 1, seen)
                page.context.close()

    def test_a_new_username_stands_in_the_menu_as_the_next_page_will_write_it(self) -> None:
        """The profile page puts it there itself, with the same places for a line to end."""
        page = self._open(self._context(), path="/profile/")
        page.locator("#pfNewUsername").fill("mohammed_abd.al-harbi@dept")
        page.locator("#pfSaveUsername").click()
        name = page.locator(".s-usr .u-nm")
        expect(name).to_have_text("mohammed_abd.al-harbi@dept")
        pieces = "(name) => [...name.childNodes].map((node) => node.nodeValue || node.nodeName)"
        written = name.evaluate(pieces)
        page.reload()
        self.assertEqual(name.evaluate(pieces), written)
        self.assertEqual(
            written, ["mohammed_", "WBR", "abd.", "WBR", "al-", "WBR", "harbi@", "WBR", "dept"]
        )

    def test_the_foot_of_a_phones_menu_does_not_jump_while_the_menu_slides_open(self) -> None:
        """The drawer grows from nothing to its width: a name that may wrap would stand letter
        under letter in the first frames, and push the language and theme buttons about."""
        get_user_model().objects.filter(username="sidebar-nav").update(
            username="mohammed_abdullah_alharbi"
        )
        tall = "() => document.querySelector('.s-foot').getBoundingClientRect().height"
        for language in ("en", "ar"):
            with self.subTest(language=language):
                page = self._open(
                    self._context(language=language, width=390, height=844), language=language
                )
                closed = page.evaluate(tall)
                page.locator(".sidebar-toggle").click()
                expect(page.locator("#appSidebar")).to_be_visible()
                self.assertAlmostEqual(closed, page.evaluate(tall), delta=0.5)
                # The wider foot of the closed drawer does not make the page any wider.
                page.keyboard.press("Escape")
                spill = (
                    "document.documentElement.scrollWidth - document.documentElement.clientWidth"
                )
                self.assertLessEqual(page.evaluate(spill), 0)
                page.context.close()

    # ── The scroll affordance that was already there ───────────────
    def test_the_list_still_fades_at_whichever_edge_has_more_to_scroll(self) -> None:
        """`.nav-sec` carries a scroll-driven mask that fades the edge the list
        continues past (global.css, "G16"). It is pure CSS and it was already
        there; wrapping or re-parenting the scroller would have killed it
        silently, and a second, scripted shadow would have doubled it."""
        page = self._open(self._context(height=620), path="/planner/", still=False)
        for button in page.locator(".nav-lbl").all():
            if button.get_attribute("aria-expanded") == "false":
                button.click()
        nav = page.locator("#menu")
        # The module brings the current page into view, which can leave the
        # list part-scrolled: settle that, then drive the scroller from the top.
        page.wait_for_function(
            "const n = document.getElementById('menu'); n.scrollHeight - n.clientHeight > 2"
        )
        page.evaluate("document.getElementById('menu').scrollTop = 0")
        page.wait_for_function(
            "getComputedStyle(document.getElementById('menu'))"
            ".getPropertyValue('--nav-fade-t').trim() === '0px'"
        )
        # At the top: the bottom edge fades, the top edge does not.
        self.assertEqual(
            nav.evaluate("el => getComputedStyle(el).animationTimeline"), "scroll(self)"
        )
        self.assertEqual(
            nav.evaluate("el => getComputedStyle(el).getPropertyValue('--nav-fade-t').trim()"),
            "0px",
        )
        self.assertNotEqual(
            nav.evaluate("el => getComputedStyle(el).getPropertyValue('--nav-fade-b').trim()"),
            "0px",
        )

        page.evaluate(
            "const n = document.getElementById('menu'); n.scrollTop = n.scrollHeight - n.clientHeight;"
        )
        page.wait_for_function(
            "getComputedStyle(document.getElementById('menu'))"
            ".getPropertyValue('--nav-fade-t').trim() !== '0px'"
        )
        # At the bottom the two have swapped.
        self.assertEqual(
            nav.evaluate("el => getComputedStyle(el).getPropertyValue('--nav-fade-b').trim()"),
            "0px",
        )

    def test_the_nav_scrollbar_is_the_design_system_s_and_not_the_browser_s(self) -> None:
        """A 3px brand pill, not the platform's bar.

        `scrollbar-width: thin` cannot set a width, a radius or a track, so the
        scrollbar is drawn by the ::-webkit-scrollbar pseudo-elements — which a
        browser only honours while `scrollbar-width` and `scrollbar-color` are
        `auto` on that scroller, and `*` sets `scrollbar-width: thin` on
        everything near the top of the sheet. If that reset is ever lost, the
        pseudo-elements stop applying and the platform bar comes back, which is
        what the first two assertions are for. (Firefox has no pseudo-elements
        and keeps the standard properties, under `@supports not selector(...)`.)
        """
        for theme in ("light", "dark"):
            with self.subTest(theme=theme):
                page = self._open(self._context(theme=theme), path="/planner/")
                nav = page.locator("#menu")
                # The reset that hands this scroller to the pseudo-elements.
                self.assertEqual(nav.evaluate("el => getComputedStyle(el).scrollbarWidth"), "auto")
                self.assertEqual(nav.evaluate("el => getComputedStyle(el).scrollbarColor"), "auto")

                drawn = nav.evaluate(
                    "el => {"
                    " const bar = getComputedStyle(el, '::-webkit-scrollbar');"
                    " const thumb = getComputedStyle(el, '::-webkit-scrollbar-thumb');"
                    " const track = getComputedStyle(el, '::-webkit-scrollbar-track');"
                    " return { width: bar.width, radius: thumb.borderRadius,"
                    "   pad: thumb.borderTopWidth, thumb: thumb.backgroundColor,"
                    "   track: track.backgroundColor,"
                    "   gutter: el.offsetWidth - el.clientWidth }; }"
                )
                # Thin: a 7px gutter with 2px of transparent inset each side, so
                # the pill is 3px, and round rather than square. (A browser
                # snaps a scrollbar border to whole pixels, so 2.5px in 8px
                # would give 4px, not 3.)
                self.assertEqual(drawn["width"], "7px", drawn)
                self.assertEqual(drawn["pad"], "2px", drawn)
                self.assertEqual(drawn["radius"], "999px", drawn)
                self.assertEqual(drawn["track"], "rgba(0, 0, 0, 0)", drawn)
                self.assertLessEqual(drawn["gutter"], 7, drawn)

                # At rest it is a WASH of the brand teal, deliberately quiet —
                # under 3:1, which it may be because it is not what says the
                # list runs on. That is the fade on `.nav-sec` ("G16"), which
                # test_the_list_still_fades_at_whichever_edge_has_more_to_scroll
                # keeps honest.
                resting = page.evaluate(
                    CONTRAST_ON, {"selector": "#menu", "colour": drawn["thumb"]}
                )
                self.assertLess(resting, MIN_ICON, f"{theme}: the resting thumb is {resting}:1")
                # And it is OUR wash, not whatever else paints a quiet thumb:
                # the sheet's global dark ::-webkit-scrollbar rules draw white
                # at 8%, which is just as quiet and just as wrong.
                self.assertEqual(
                    drawn["thumb"],
                    page.evaluate(
                        "(v) => { const d = document.createElement('div');"
                        " d.style.backgroundColor = v; document.body.append(d);"
                        " const c = getComputedStyle(d).backgroundColor; d.remove(); return c; }",
                        page.evaluate(
                            "getComputedStyle(document.documentElement)"
                            ".getPropertyValue('--sb-thumb').trim()"
                        ),
                    ),
                    "the resting thumb is not --sb-thumb",
                )

                # Reach for it and it is the full teal, clear of 3:1, so the
                # control itself is never faint even though its resting state
                # is. `getComputedStyle` on a pseudo-element does NOT follow
                # the host's :hover — it returns the resting value whatever the
                # pointer is doing — so the rule is read from the stylesheet
                # and its token resolved against the page.
                rule = page.evaluate(
                    "() => { for (const sheet of document.styleSheets) {"
                    "   let rules; try { rules = sheet.cssRules; } catch (e) { continue; }"
                    "   for (const r of rules || []) {"
                    "     if (r.selectorText && r.selectorText.includes("
                    "         '.nav-sec:hover::-webkit-scrollbar-thumb'))"
                    "       return r.style.getPropertyValue('background-color');"
                    "   } } return null; }"
                )
                self.assertEqual(rule, "var(--sb-thumb-strong)", "no hover rule for the thumb")

                resolve = (
                    "(name) => { const d = document.createElement('div');"
                    " d.style.color = getComputedStyle(document.documentElement)"
                    "   .getPropertyValue(name).trim();"
                    " document.body.append(d);"
                    " const v = getComputedStyle(d).color; d.remove(); return v; }"
                )
                hovered = page.evaluate(resolve, "--sb-thumb-strong")
                self.assertEqual(
                    hovered, page.evaluate(resolve, "--teal"), "the hover thumb is not the teal"
                )
                ratio = page.evaluate(CONTRAST_ON, {"selector": "#menu", "colour": hovered})
                self.assertGreaterEqual(ratio, MIN_ICON, f"{theme}: the hovered thumb is {ratio}:1")

    # ── What the review of #233 found unpinned ───────────────────────────
    def test_a_save_keeps_the_groups_this_role_does_not_draw(self) -> None:
        """One store serves every role, and a sidebar only draws its own groups.

        Saving from here must not erase the rest. "exams" is drawn for the exam
        committee alone, so a super admin's save is exactly the case that used
        to be able to lose it — and every other test in this file runs as that
        super admin, so nothing else can see this.
        """
        context = self._context(width=390)
        context.add_init_script(
            "try { localStorage.setItem('sidebar-nav-collapsed',"
            " JSON.stringify(['exams'])); } catch (e) {}"
        )
        page = self._open(context, path="/planner/")
        page.locator(".sidebar-toggle").click()
        expect(page.locator('.nav-grp[data-group="exams"]')).to_have_count(0)

        page.locator('.nav-grp[data-group="advising"] .nav-lbl').click()
        expect(page.locator("#nav-grp-advising")).not_to_be_visible()

        stored = page.evaluate("JSON.parse(localStorage.getItem('sidebar-nav-collapsed') || '[]')")
        self.assertEqual(
            sorted(stored),
            ["advising", "exams"],
            "a save dropped a group this role never drew",
        )

    def test_moving_between_dashboard_panels_reopens_the_group_that_holds_one(self) -> None:
        """The dashboard changes page without changing document.

        Its panels are hash routes, and the sidebar marks the matching link
        active as they switch. Arriving at one has to count as arriving at a
        page, or the link you just landed on stays hidden under a collapsed
        header.
        """
        page = self._open(self._context(), path="/")
        current = page.locator("#menu .nav-grp.is-current-section")
        expect(current).to_have_count(0)
        header = page.locator('.nav-grp[data-group="advising"] .nav-lbl')
        self.assertEqual(header.get_attribute("aria-expanded"), "false")
        expect(page.locator("#nav-grp-advising")).not_to_be_visible()

        page.evaluate("location.hash = '#batch'")
        expect(page.locator("#nav-grp-advising")).to_be_visible()
        self.assertEqual(header.get_attribute("aria-expanded"), "true")
        expect(current).to_have_attribute("data-group", "advising")
        page.evaluate("location.hash = '#prereq'")
        expect(current).to_have_attribute("data-group", "curriculum")
        expect(page.locator("#menu .nav-lbl[aria-current=location]")).to_have_count(1)
        page.go_back()
        expect(current).to_have_attribute("data-group", "advising")
        page.evaluate("location.hash = '#overview'")
        expect(current).to_have_count(0)
        expect(page.locator("#menu .nav-lbl[aria-current=location]")).to_have_count(0)

    def test_back_to_the_bare_dashboard_restores_overview_and_clears_the_section(self) -> None:
        page = self._open(self._context(), path="/")
        expect(page.locator("#overview.active")).to_be_visible()
        page.locator("#nav-lbl-advising").click()
        page.locator('#menu a[href="/#batch"]').click()
        expect(page).to_have_url(f"{self.live_server_url}/#batch")
        expect(page.locator("#batch.active")).to_be_visible()
        expect(page.locator("#nav-lbl-advising")).to_have_attribute("aria-current", "location")

        page.go_back()
        expect(page).to_have_url(f"{self.live_server_url}/")
        expect(page.locator("#overview.active")).to_be_visible()
        expect(page.locator("#menu .nav-grp.is-current-section")).to_have_count(0)
        expect(page.locator("#menu .nav-lbl[aria-current=location]")).to_have_count(0)

    def test_a_badge_repaint_does_not_reopen_a_collapsed_group(self) -> None:
        """The dashboard rewrites its sidebar badges' className after a fetch.

        A badge repaint must leave the current section folded after the user
        closes it. A real navigation would reopen that section.
        """
        page = self._open(self._context(), path="/")
        page.evaluate("location.hash = '#batch'")
        expect(page.locator('.sidebar .nav-a.active[data-target="batch"]')).to_have_count(1)

        header = page.locator('.nav-grp[data-group="advising"] .nav-lbl')
        header.click()
        expect(page.locator("#nav-grp-advising")).not_to_be_visible()

        changed = page.evaluate(
            "() => { const b = document.querySelector('#menu .nav-badge');"
            " if (!b) return false; b.className = b.className + ' sb-badge-repaint';"
            " return true; }"
        )
        self.assertTrue(changed, "no sidebar badge to repaint")
        # This asserts that nothing happens, so it has to give "something"
        # room to happen first. Two animation frames outlast the observer's
        # microtask and would outlast a rAF-deferred one too — a wall-clock
        # wait would quietly start passing if the handling were ever deferred.
        page.evaluate(
            "() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))"
        )

        expect(page.locator("#nav-grp-advising")).not_to_be_visible()
        self.assertEqual(header.get_attribute("aria-expanded"), "false")
        self.assertIsNone(page.evaluate("localStorage.getItem('sidebar-nav-collapsed')"))

    def test_the_drawer_moves_focus_to_something_the_layout_renders(self) -> None:
        """The drawer calls itself a modal dialog, so it owes focus to its own
        contents. The first candidate in document order is not always one the
        layout draws — the rail toggle is display:none at this width, and
        focus() on a hidden element goes nowhere at all."""
        page = self._open(self._context())
        page.set_viewport_size({"width": 390, "height": 760})
        page.locator(".sidebar-toggle").click()

        focused = page.locator("#appSidebar :focus")
        expect(focused).to_have_count(1)
        self.assertTrue(
            page.evaluate("document.activeElement.offsetParent !== null"),
            "the drawer gave focus to an element it does not draw",
        )

    def test_the_drawer_passes_over_controls_it_does_not_show(self) -> None:
        """The test above holds today whatever the drawer does, because its
        first candidate in document order happens to be drawn. Here the first
        two are not: one has no box (display:none), the other has a box it
        does not show (visibility:hidden), and neither can take focus."""
        page = self._open(self._context())
        page.set_viewport_size({"width": 390, "height": 760})
        page.evaluate(
            "() => { const s = document.getElementById('appSidebar');"
            " for (const [id, css] of [['sbGhostB', 'visibility:hidden'], ['sbGhostA', 'display:none']]) {"
            " const b = document.createElement('button'); b.type = 'button'; b.id = id;"
            " b.textContent = id; b.style.cssText = css; s.prepend(b); } }"
        )
        page.locator(".sidebar-toggle").click()

        focused = page.locator("#appSidebar :focus")
        expect(focused).to_have_count(1)
        self.assertNotIn(focused.get_attribute("id"), ("sbGhostA", "sbGhostB"))

    def test_the_palettes_status_region_lives_inside_the_dialog(self) -> None:
        """`aria-modal="true"` tells assistive technology to ignore everything
        outside the dialog, which included the live region reporting how many
        pages matched."""
        page = self._open(self._context())
        page.keyboard.press("Control+k")
        expect(page.locator("#sbp .sbp-panel #sbpCount")).to_have_count(1)

        page.locator("#sbpInput").type("secpl")
        expect(page.locator("#sbpCount")).to_have_text("1 page matches")

    def test_the_chosen_row_does_not_resize_the_list_in_forced_colours(self) -> None:
        """In forced colours the chosen row is marked with an outline, not a
        border: a border is laid out, so every arrow key grew the row by 2px
        and shunted the rows under the pointer."""
        context = self.browser.new_context(
            viewport={"width": 1440, "height": 820}, forced_colors="active"
        )
        self.addCleanup(context.close)
        context.add_cookies(
            [
                {
                    "name": settings.SESSION_COOKIE_NAME,
                    "value": self.session,
                    "url": self.live_server_url,
                }
            ]
        )
        page = context.new_page()
        page.goto(f"{self.live_server_url}/planner/")
        page.add_style_tag(
            content="*, *::before, *::after { transition: none !important; animation: none !important; }"
        )
        page.keyboard.press("Control+k")
        rows = page.locator("#sbpList .sbp-opt")
        expect(rows.first).to_be_visible()
        self.assertGreater(rows.count(), 2)

        first = rows.nth(0).bounding_box()["height"]
        page.keyboard.press("ArrowDown")
        self.assertEqual(rows.nth(1).get_attribute("aria-selected"), "true")
        after = rows.nth(0).bounding_box()["height"]
        self.assertAlmostEqual(
            first, after, delta=0.5, msg="the row changed height when it lost the selection"
        )

    # ── The contrast fix ─────────────────────────────────────────────────
    def test_an_inactive_nav_icon_clears_three_to_one_in_both_themes(self) -> None:
        for theme in ("light", "dark"):
            with self.subTest(theme=theme):
                page = self._open(self._context(theme=theme))
                self.assertEqual(page.evaluate("document.documentElement.dataset.theme"), theme)
                ratio = page.evaluate(CONTRAST, ".sidebar .nav-a:not(.active) .i")
                self.assertIsNotNone(ratio)
                self.assertGreaterEqual(
                    ratio, MIN_ICON, f"{theme}: an inactive nav icon is {ratio}:1"
                )
