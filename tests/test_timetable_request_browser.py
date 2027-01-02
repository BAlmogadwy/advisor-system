"""The pages of a timetable request in a real browser: the student's on a phone or a computer,
the staff's at a desk.

What the service tests cannot see:
* a whole round between two browsers, and what each side sees after each step;
* a page that is out of date, told so by the script and by the server;
* nothing cut, off the page, scrolling sideways or printed over other text, at five widths, in
  English and Arabic, with the normal and with wide fonts; every control big enough on a phone;
  every text readable in light and dark;
* both sides on the keyboard alone, and with JavaScript switched off;
* no console error, no failed request and nothing that leaves the machine, in any of the above.

The student and the plan are made up (tests/student_planner_support.py), the staff too
(tests/timetable_request_support.py); the replies are the real views'.
"""

from __future__ import annotations

import html
import os
import re
from datetime import timedelta

# Playwright's synchronous API runs through a greenlet; the fixtures are written synchronously
# while Django serves the page on its own thread.
os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "1")

from urllib.parse import urlsplit

import pytest
from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from django.utils.html import strip_tags

from core.models import (
    AcademicAdvisor,
    Department,
    Programme,
    Student,
    TimetableRequest,
    TimetableRequestChange,
)
from core.services import real_sections, registration_day
from core.services import timetable_request as requests
from core.services import timetable_request_copy as copy
from core.services import timetable_request_staff as staff_service
from core.services import timetable_request_staff_copy as scopy
from core.services.credit_policy import EXPECTED_GRADUATE_STATUS
from tests import student_planner_support as sp
from tests import timetable_request_support as rq
from tests.browser_isolation import GOOGLE_FONTS_CSS_HOST
from tests.live_server_idle import live_server_paused, wait_for_live_server
from tests.test_design_contrast_browser import MEASURE
from tests.test_student_planner_browser import PHONES, SETTLED, WIDE_FONTS, WIDTHS
from tests.week_support import WEEK_FAULTS

playwright_api = pytest.importorskip("playwright.sync_api")
expect = playwright_api.expect

PHONE = {"width": 390, "height": 844}
DESK = {"width": 1280, "height": 900}
Status = TimetableRequest.Status
Reason = TimetableRequestChange.Reason
#: Every text field of these pages takes a link somebody pasted: one word, wider than a phone.
LINK = "https://portal.example/" + "registration" * 9
LIST_URL = "/ops/timetable-requests/"
STUDENT_PAGES = "/student/timetable-requests/"
#: Everything a student asked for, with the one that is open beside it.
STUDENT_LIST = "/student/requests/"

STILL = (
    "*:not(#_), *:not(#_)::before, *:not(#_)::after"
    " { transition: none !important; animation: none !important; }"
)

# Every line of text in <main>, or in the part named, lies on the page, inside its own box (a button, a card, a tag, a
# cell) and inside whatever clips it; no two lines are printed over each other; nothing scrolls
# sideways; and a placeholder or a chosen option is not cut off by its field.
LAYOUT = r"""(part) => {
  const root = document.querySelector(part || 'main');
  const limit = document.documentElement.clientWidth;
  const BOX = 'button, .btn, .card, .cs-line, .ttr-card, .ttf-notice, .ttf-error-summary, .ttf-message, .ttf-tag, '
    + '.stp-tag, .stp-kd, .stp-res, .ttf-status, .wk-b, .ux-seg-item, .page-note, .alert-chip, .pill-status, '
    + '.side-sec, .talk-one, .rq-clash, td, th, '
    + '.ext-card, .ext-choice, .ext-state, .ext-notice, .ext-problem, .ext-verdict';
  const name = (el) => el.tagName.toLowerCase() + (el.id ? `#${el.id}` : '')
    + (typeof el.className === 'string' && el.className.trim()
      ? `.${el.className.trim().split(/\s+/).join('.')}` : '');
  // What stays in front while the page scrolls by behind it: the head of a page, a bar at its
  // foot; and what floats over the page with its shadow: a form that a button opened. Only where
  // its ground hides what is behind: words that show through are on each other.
  const solid = (ground) => ground.startsWith('rgb(') || (ground.startsWith('color(') && !ground.includes('/'));
  const front = (el) => {
    for (let up = el; up; up = up.parentElement) {
      const style = getComputedStyle(up);
      const floats = style.position === 'absolute' && style.zIndex !== 'auto' && style.boxShadow !== 'none';
      if ((floats || ['sticky', 'fixed'].includes(style.position)) && solid(style.backgroundColor)) return up;
    }
    return null;
  };
  // The scrollers a line stands in, and the part of it that they show: what they have scrolled away
  // is not drawn there. Lines of one scroller move together and are on each other wherever it is.
  const scrollersOf = (parent) => {
    const all = [];
    for (let up = parent; up && up !== document.body; up = up.parentElement) {
      if (['auto', 'scroll'].includes(getComputedStyle(up).overflowY)) all.push(up);
    }
    return all;
  };
  const shown = (text, scrollers) => {
    let { left, right, top, bottom } = text;
    for (const scroller of scrollers) {
      const box = scroller.getBoundingClientRect();
      left = Math.max(left, box.left);
      right = Math.min(right, box.right);
      top = Math.max(top, box.top);
      bottom = Math.min(bottom, box.bottom);
    }
    return { left, right, top, bottom, height: text.height };
  };
  const problems = [];
  const drawn = [];
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    const node = walker.currentNode, parent = node.parentElement;
    const words = node.textContent.trim().slice(0, 40);
    if (!words || parent.closest('.sr-only, .visually-hidden, option, script')) continue;
    // What a class of the week has no room for is a question for WEEK_FAULTS (tests/week_support.py).
    if (parent.closest('.wk-b') && !parent.closest('.wk-cd, .wk-sc, .wk-b--on > .wk-b3')) continue;
    if (!parent.checkVisibility({ checkVisibilityCSS: true })) continue;
    // A table's heading row that is there for a screen reader alone.
    let unseen = false;
    for (let up = parent; up; up = up.parentElement) {
      const box = up.getBoundingClientRect();
      if (box.width <= 1.5 && box.height <= 1.5 && getComputedStyle(up).position === 'absolute') unseen = true;
    }
    if (unseen) continue;
    const range = document.createRange();
    range.selectNodeContents(node);
    for (const text of range.getClientRects()) {
      if (!text.width) continue;
      let scrolls = false, scrolled = false;
      for (let up = parent; up && up !== document.body; up = up.parentElement) {
        const style = getComputedStyle(up);
        if (['auto', 'scroll'].includes(style.overflowX)) { scrolls = true; break; }
        const box = up.getBoundingClientRect();
        const clips = ['hidden', 'clip'].includes(style.overflowX);
        const wider = text.left < box.left - 1 || text.right > box.right + 1;
        if ((clips || up.matches(BOX)) && wider) problems.push(`cut in ${name(up)}: "${words}"`);
        // What is below a scroller's edge is scrolled to, not cut.
        scrolled ||= ['auto', 'scroll'].includes(style.overflowY);
        const clipsY = !scrolled && ['hidden', 'clip'].includes(style.overflowY);
        // A font's box is taller than its ink: only a third gone or more is a cut.
        const left = Math.min(text.bottom, box.bottom) - Math.max(text.top, box.top);
        if (clipsY && left < text.height * .65) problems.push(`cut off in ${name(up)}: "${words}"`);
      }
      if (!scrolls && (text.left < -1 || text.right > limit + 1)) problems.push(`off the page: ${name(parent)} "${words}"`);
      const scrollers = scrollersOf(parent);
      drawn.push({ node, text, seen: shown(text, scrollers), scroller: scrollers[0], words, parent, front: front(parent) });
    }
  }
  drawn.forEach((one, i) => {
    for (const other of drawn.slice(i + 1)) {
      if (other.node === one.node) continue;
      if (one.front !== other.front) continue;
      const [a, b] = one.scroller === other.scroller ? [one.text, other.text] : [one.seen, other.seen];
      const across = Math.min(a.right, b.right) - Math.max(a.left, b.left);
      const down = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
      if (across > 2 && down > Math.min(one.text.height, other.text.height) * .4) {
        problems.push(`text on text: ${name(one.parent)} "${one.words}" / ${name(other.parent)} "${other.words}"`);
      }
    }
  });
  // Measured as the page sets them: in Arabic the size follows the letters of the font.
  const said = document.body.appendChild(document.createElement('span'));
  for (const field of root.querySelectorAll('select, input[placeholder]')) {
    if (!field.checkVisibility() || (field.tagName === 'INPUT' && field.value)) continue;
    const style = getComputedStyle(field);
    // A field that is a sign until it is used.
    if (style.position === 'absolute' && field.getBoundingClientRect().width <= 1.5) continue;
    const shown = field.tagName === 'SELECT' ? field.options[field.selectedIndex].text : field.placeholder;
    said.textContent = shown;
    said.style.cssText = 'position: absolute; visibility: hidden; white-space: pre;';
    for (const one of ['fontFamily', 'fontSize', 'fontWeight', 'fontSizeAdjust', 'letterSpacing']) said.style[one] = style[one];
    const room = field.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
    const needs = said.getBoundingClientRect().width;
    if (needs > room + 1) problems.push(`cut in ${name(field)}: "${shown}" needs ${Math.round(needs)}px of ${Math.round(room)}px`);
  }
  said.remove();
  for (const box of [root, ...root.querySelectorAll('*')]) {
    if (box.matches('textarea, .sr-only, .visually-hidden') || !box.clientWidth) continue;
    if (!box.checkVisibility()) continue;  // folded away in a closed <details>
    // The name of a chosen file is as long as it is, and the browser itself shortens it.
    if (box.type !== 'file' && getComputedStyle(box).textOverflow === 'ellipsis' && box.scrollWidth > box.clientWidth + 1) {
      problems.push(`cut short in ${name(box)}: "${box.textContent.trim().slice(0, 40)}"`);
    }
    // A strip of tabs that says at its ends that it goes on is meant to be scrolled.
    if (box.matches('.ux-overflow > *')) continue;
    if (['auto', 'scroll'].includes(getComputedStyle(box).overflowX) && box.scrollWidth > box.clientWidth + 1) {
      problems.push(`scrolls sideways: ${name(box)}, ${box.scrollWidth - box.clientWidth}px`);
    }
  }
  const spill = Math.max(document.documentElement.scrollWidth - limit, root.scrollWidth - root.clientWidth);
  if (spill > 1) problems.push(`the page is ${spill}px too wide`);
  return { problems: [...new Set(problems)], lines: drawn.length };
}"""

# A field in its label is pressed by the label, and the one link of a row that is laid over the whole
# of it is as big as the row. The buttons at the ends of a strip of tabs are for a mouse: a finger
# moves the strip itself.
SMALL_TARGETS = """(part) => {
  const size = (node) => {
    const box = node.getBoundingClientRect(), over = getComputedStyle(node, '::after');
    const laid = over.position === 'absolute' && over.content !== 'none';
    return { width: Math.max(box.width, laid ? parseFloat(over.width) || 0 : 0),
      height: Math.max(box.height, laid ? parseFloat(over.height) || 0 : 0) };
  };
  const found = document.querySelectorAll(['a[href]', 'button', 'input', 'select', 'textarea',
    'summary', '.ux-seg-item'].map((what) => `${part || 'main'} ${what}`).join(', '));
  return [...found]
    .filter((node) => node.type !== 'hidden' && !node.closest('.sr-only, .visually-hidden, .ux-overflow-btn')
      && node.checkVisibility({ checkVisibilityCSS: true }))
    .map((node) => (node.matches('input') && node.closest('label') || node))
    .map((node) => [node, size(node)])
    .filter(([, box]) => box.width < 43.5 || box.height < 43.5)
    .map(([node, box]) => `${node.tagName.toLowerCase()}${node.id ? '#' + node.id : ''} `
      + `"${(node.textContent || node.name || '').trim().slice(0, 30)}": ${box.width.toFixed(0)} x ${box.height.toFixed(0)}`);
}"""

UNREADABLE = (
    "() => {"
    + MEASURE
    + r"""
  const weak = []; let checked = 0;
  for (const el of document.querySelectorAll('main *, .sidebar .nav-badge')) {
    if (!ownText(el) || !shown(el) || el.closest('.sr-only, .visually-hidden, svg, option, :disabled')) continue;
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

# Where the keyboard is, and whether that place looks any different for it.
FOCUS = """() => {
  const node = document.activeElement;
  const seen = (node.type === 'radio' && node.closest('label')) || node;
  const look = () => { const s = getComputedStyle(seen); return [s.outlineStyle, s.outlineWidth,
    s.outlineColor, s.boxShadow, s.borderTopColor, s.backgroundColor].join('|'); };
  const focused = look();
  node.blur();
  const resting = look();
  node.focus({ focusVisible: true, preventScroll: true });
  return { id: node.id, key: node.dataset.key || '', name: node.getAttribute('name') || '',
    value: node.getAttribute('value') || '', href: node.getAttribute('href') || '',
    ring: focused !== resting };
}"""


def words_of(value: object) -> str:
    """A sentence of a copy deck as it reads on the page."""
    return html.unescape(strip_tags(str(value)))


#: The title of the page, its words set apart just so far that they, or what stands beside them,
#: need a second line. Whether they got it.
TITLE_OF_TWO_LINES = """() => {
  const title = document.querySelector('.page-header h1'), left = title.parentElement, one = left.offsetHeight;
  title.style.setProperty('transition', 'none', 'important');
  for (let apart = 0; apart < 300 && left.offsetHeight < one * 1.5; apart += 1) title.style.setProperty('word-spacing', `${apart}px`);
  return left.offsetHeight >= one * 1.5;
}"""


@override_settings(**rq.SWITCHES)
class _Browsers(StaticLiveServerTestCase):
    """One Chromium for a class, the made-up study plan, and a watch on every page."""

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
        #: Console errors, failed requests, refusals and requests off the machine.
        self.trouble: list[str] = []
        self._invent()
        self.addCleanup(self._close)

    def _invent(self) -> None:
        """The study plan, the students and the staff of these tests."""
        self.world = sp.build_world()
        self.people = rq.make_people()

    def _close(self) -> None:
        try:
            while self.contexts:
                self.contexts.pop().close()
        finally:
            wait_for_live_server(self.server_thread)

    def _page(
        self,
        who,
        language: str = "en",
        *,
        viewport: dict = DESK,
        theme: str = "light",
        script: bool = True,
        touch: bool = False,
    ):
        """A browser of their own for a student (their number) or a member of staff (a user)."""
        with live_server_paused(self.server_thread):
            client = sp.student_client(who) if isinstance(who, int) else rq.client_of(who)
        context = self.browser.new_context(
            locale="ar" if language == "ar" else "en-US",
            extra_http_headers={"Accept-Language": language},
            viewport=viewport,
            color_scheme=theme,
            reduced_motion="reduce",
            java_script_enabled=script,
            has_touch=touch,
            permissions=["clipboard-read", "clipboard-write"],
        )
        self.contexts.append(context)
        context.add_cookies(
            [
                {"name": name, "value": value, "url": self.live_server_url}
                for name, value in (
                    (settings.SESSION_COOKIE_NAME, client.cookies["sessionid"].value),
                    (settings.LANGUAGE_COOKIE_NAME, language),
                )
            ]
        )
        context.add_init_script(
            f"try {{ localStorage.setItem('student-theme', '{theme}');"
            f" localStorage.setItem('theme', '{theme}'); }} catch (e) {{}}"
        )
        context.on("request", self._watch_request)
        context.on("requestfailed", self._watch_failure)
        context.on(
            "response",
            lambda r: r.status >= 400
            and self.trouble.append(f"{r.status}: {urlsplit(r.url).path}"),
        )
        page = context.new_page()
        self._listen(page)
        return page

    def _listen(self, page) -> None:
        page.on("pageerror", lambda error: self.trouble.append(f"script: {error}"))
        page.on(
            "console",
            lambda m: (
                m.type == "error"
                # The browser's own line for a reply with an error status, watched above.
                and not m.text.startswith("Failed to load resource")
                and self.trouble.append(f"console: {m.text}")
            ),
        )

    def _watch_failure(self, request) -> None:
        # The browser gives up what a page was still reading when it is left, or no longer wants: its
        # files, the part of a case beside a list, the figures of a panel. On a slow computer that
        # happens to any test that goes on to the next page, and nothing failed. A page or a save that
        # is cut off is another matter.
        only_read = request.method == "GET" and request.resource_type != "document"
        if request.failure != "net::ERR_ABORTED" or not only_read:
            self.trouble.append(f"failed: {request.url} {request.failure}")

    def _watch_request(self, request) -> None:
        url = urlsplit(request.url)
        # global.css asks for its fonts, which the tests answer themselves (browser_isolation).
        if url.scheme in ("http", "https") and url.hostname != GOOGLE_FONTS_CSS_HOST:
            if not request.url.startswith(self.live_server_url + "/"):
                self.trouble.append(f"left the machine: {request.url}")

    def _go(self, page, path: str) -> None:
        page.goto(self.live_server_url + path)

    def _send(self, *add: str, sid: int = sp.SID, **choices) -> TimetableRequest:
        with live_server_paused(self.server_thread):
            return rq.sent_request(*(add or ("SP211",)), sid=sid, **choices)

    def _db(self, act):
        with live_server_paused(self.server_thread):
            return act()

    def _sidebar_count(self, page, path: str):
        return page.locator(f'.sidebar a[href="{path}"] .nav-badge')

    def _mark(self, page, code: str, label: str, reason: str = "") -> None:
        """One change marked as the advisor marks it, and seen to be saved."""
        job = page.locator(f'.rq-job[data-code="{code}"]')
        job.locator(".rq-ans label", has_text=label).click()
        if reason:
            job.locator("select").select_option(reason)
        expect(page.locator("#ttrSaved")).to_have_attribute("data-kind", "ok")

    def _marked(self, page) -> dict[str, tuple[str, str]]:
        """What the staff page shows as marked: {code: (answer, reason)}."""
        found = {}
        for code in ("SP211", "SP212", "SP202", "SP203"):
            job = page.locator(f'.rq-job[data-code="{code}"]')
            checked = job.locator("input:checked")
            found[code] = (
                checked.get_attribute("value") if checked.count() else "",
                job.locator("select").input_value(),
            )
        return found

    def _answers(self, page) -> dict[str, str]:
        """What the student's page says of each change: done, no or wait."""
        return page.locator("#asked").evaluate(
            """(asked) => Object.fromEntries([...asked.querySelectorAll('[data-change]')]
              .map((row) => [row.dataset.change, row.dataset.answer]))"""
        )

    def _a_long_title_keeps_its_lines(self, page, field: str) -> None:
        """On a phone the field of the page's bar lies over the bar while it is used. The place of its
        sign stays: with it, a title that just needed a second line would be back in one."""
        self.assertTrue(page.evaluate(TITLE_OF_TWO_LINES), "the title did not get a second line")
        bar = page.locator(".page-header")
        before = bar.bounding_box()
        page.locator("label", has=page.locator(field)).click()
        expect(page.locator(field)).to_be_focused()
        self.assertEqual(bar.bounding_box(), before, "the bar moved")

    def _misfits(self, page, where: str, part: str = "main", widths=WIDTHS) -> list[str]:
        found = []
        for fonts in ("normal", "wide"):
            if fonts == "wide":
                page.evaluate(WIDE_FONTS)
                page.evaluate("document.fonts.ready")
            for width in widths:
                page.set_viewport_size({"width": width, "height": 900})
                page.wait_for_function(SETTLED, arg=width)
                seen = page.evaluate(LAYOUT, part)
                self.assertGreater(seen["lines"], 1, f"{where}: there was nothing to measure")
                small = page.evaluate(SMALL_TARGETS, part) if width <= max(PHONES) else []
                week = page.evaluate(WEEK_FAULTS, part)["faults"]
                found += [f"{where}, {fonts}, {width}: {p}" for p in seen["problems"]]
                found += [f"{where}, {fonts}, {width}: too small: {p}" for p in small]
                found += [f"{where}, {fonts}, {width}: the week: {p}" for p in week]
        return found


class TheWatchTests(_Browsers):
    """What counts as trouble when a page is left before everything it asked for has come."""

    def test_a_reading_may_be_cut_off_but_not_a_save_or_a_page(self):
        page = self._page(self.people.advisor)
        page.route("**/held/**", lambda route: None)  # an answer that never comes
        self._go(page, LIST_URL)
        asks = "(method) => { fetch('/held/', { method }).catch(() => {}); }"
        goes = "() => { location.href = '/held/'; }"
        for act, how, counted in ((asks, "GET", 0), (asks, "POST", 1), (goes, None, 2)):
            with page.expect_request("**/held/**"):
                page.evaluate(act, how)
            with page.expect_event("requestfailed", lambda one: "/held/" in one.url):
                self._go(page, LIST_URL)
            self.assertEqual(len(self.trouble), counted, f"{how or 'a page'}: {self.trouble}")


class TheWholeRoundTests(_Browsers):
    def test_a_mark_made_before_the_script_is_there_is_saved_when_it_comes(self):
        case, held = self._send(), []
        advisor = self._page(self.people.advisor)
        advisor.route("**/page-staff-timetable-request.js*", lambda route: held.append(route))
        address = f"{self.live_server_url}{LIST_URL}{case.reference}/"
        advisor.goto(address, wait_until="commit")
        advisor.locator(".rq-ans label").first.click()
        for _ in range(500):  # ten seconds, then it fails below
            if held:
                break
            advisor.wait_for_timeout(20)
        self.assertEqual(len(held), 1, "the page asks for its script")
        expect(advisor.locator('input[value="DONE"]')).to_be_checked()
        self.assertEqual(self._db(lambda: case.changes.get().answer), "")
        held[0].continue_()
        expect(advisor.locator("#ttrSaved")).to_have_attribute("data-kind", "ok")
        self.assertEqual(self._db(lambda: case.changes.get().answer), "DONE")
        self.assertEqual(self.trouble, [])

    def test_coming_back_shows_the_marks_there_are_now_and_the_words_typed_before(self):
        case = self._send()
        advisor = self._page(self.people.advisor)
        self._go(advisor, f"{LIST_URL}{case.reference}/")
        self._mark(advisor, "SP211", scopy.strings("en")["not_possible"], Reason.LATER)
        advisor.locator("#ttrMessage").fill("Half a sentence")
        self._go(advisor, LIST_URL)

        def by_the_department(**marks: str) -> None:
            case.refresh_from_db()
            staff_service.save(
                rq.staff(self.people.department),
                case.reference,
                version=case.version,
                marks=rq.marks(case, **marks),
            )

        self._db(lambda: by_the_department(SP211="NOT_POSSIBLE:FULL"))
        advisor.go_back()
        # Chromium fills a page in again last of all, so the words are waited for first.
        expect(advisor.locator("#ttrMessage")).to_have_value("Half a sentence")
        expect(advisor.locator(".rq-reason select")).to_have_value(Reason.FULL)
        self._go(advisor, LIST_URL)
        self._db(lambda: by_the_department(SP211="DONE"))
        advisor.go_back()
        expect(advisor.locator("#ttrMessage")).to_have_value("Half a sentence")
        expect(advisor.locator('input[value="DONE"]')).to_be_checked()
        self.assertEqual(self.trouble, [])

    def test_a_request_goes_round_between_a_phone_and_a_desk_and_each_sees_the_other(self):
        ar, en = copy.strings("ar"), scopy.strings("en")
        student = self._page(sp.SID, "ar", viewport=PHONE)
        advisor = self._page(self.people.advisor, "en")
        heading = student.locator("#ttrTitle")
        planner_link = reverse("student_timetable_start")

        # The student builds a timetable and sends it with a note.
        self._go(student, planner_link)
        student.wait_for_selector('#stpRoot[data-state="ready"]')
        for key in ("add:SP211", "add:SP212", "mode:any", "drop:SP203"):
            student.locator(f'#stpRoot [data-key="{key}"]').click()
        student.locator('#stpRoot [data-key="show"]').click()
        student.locator('#stpRoot [data-key="send"]').click()
        student.locator("#stpSendNote").fill("أرجو تسجيل هذه المقررات.")
        student.locator("#stpSendGo").click()
        student.wait_for_url(f"**{STUDENT_PAGES}TTR-*/")
        reference = student.url.rstrip("/").split("/")[-1]
        expect(student.locator("#ttfNotice")).to_contain_text(reference)
        expect(heading).to_have_text("بانتظار مرشدك")
        # The week is drawn, and the plain lines that stood for it give way.
        expect(student.locator("[data-week=ttrWeek] .wk-grid")).to_be_visible()
        expect(student.locator("#ttrWeekLines")).to_be_hidden()
        self.assertEqual(
            self._answers(student), dict.fromkeys(("SP211", "SP212", "SP202", "SP203"), "wait")
        )
        # While it is open the planner offers no second one, and points at this one.
        student.go_back()
        student.wait_for_selector('#stpRoot[data-state="ready"]')
        expect(student.locator("#stpRequest")).to_contain_text(reference)
        expect(student.locator("#stpSend")).to_be_hidden()
        expect(student.locator('#stpRoot [data-key="send"]')).to_have_count(0)

        # The advisor's first page says that something waits, and the menu where: an advisor's
        # menu is short enough to stand whole, so the number is beside the page itself.
        self._go(advisor, "/")
        expect(self._sidebar_count(advisor, LIST_URL)).to_have_text("1")
        expect(self._sidebar_count(advisor, LIST_URL)).to_be_in_viewport(ratio=1)
        advisor.locator(f'.sidebar a[href="{LIST_URL}"]').click()
        advisor.wait_for_url(f"**{LIST_URL}")
        expect(self._sidebar_count(advisor, LIST_URL)).to_have_text("1")
        advisor.locator("#ttrList").get_by_role("link", name=f"SAMPLE {sp.SID}").click()
        advisor.wait_for_url(f"**{LIST_URL}{reference}/")
        # Nobody has answered yet: what the student wrote is the first of the messages.
        first = advisor.locator("#ttrFirst")
        expect(first).to_have_count(0)
        expect(advisor.locator("#ttrMessages")).to_contain_text("أرجو تسجيل هذه المقررات.")
        expect(advisor.locator("#ttrStatus")).to_have_text(scopy.STATUS[Status.SUBMITTED][0])

        # Two marks, saved as they are made: the page is never loaded again.
        advisor.evaluate("window.stillHere = true")
        self._mark(advisor, "SP211", en["done"])
        self._mark(advisor, "SP212", en["not_possible"], Reason.FULL)
        self.assertTrue(advisor.evaluate("window.stillHere === true"))
        expect(advisor.locator("#ttrStatus")).to_have_text(scopy.STATUS_MINE[0])
        expect(advisor.locator("#ttrCount")).to_have_text(
            words_of(scopy.text("count_some", "en", n=2, all=4))
        )
        # A mark pressed again comes off, reason chosen or not, and stays off.
        self._mark(advisor, "SP202", en["not_possible"], Reason.LATER)
        advisor.wait_for_timeout(600)  # longer than a double click, which is one press
        self._mark(advisor, "SP202", en["not_possible"])
        expect(advisor.locator("#ttrCount")).to_have_text(
            words_of(scopy.text("count_some", "en", n=2, all=4))
        )
        advisor.reload()
        stored = {
            "SP211": ("DONE", ""),
            "SP212": ("NOT_POSSIBLE", Reason.FULL.value),
            "SP202": ("", ""),
            "SP203": ("", ""),
        }
        marked = self._marked(advisor)
        # The reason left in the hidden list of a change without a mark is not looked at.
        marked["SP202"] = (marked["SP202"][0], "")
        self.assertEqual(marked, stored)

        # The list to work from in the portal: who, then a line for each change, as plain text.
        advisor.locator("#ttrCopy").click()
        copied = advisor.evaluate("navigator.clipboard.readText()").splitlines()
        self.assertEqual(copied[0], f"SAMPLE {sp.SID} ({sp.SID})")
        self.assertEqual(len(copied), 5)
        self.assertIn(f"{copy.KIND['CHANGE'][0]}: SP202 M1 > M2", "\n".join(copied))
        self.assertNotIn("<", "".join(copied))

        # Marks still being made are not the student's to read.
        student.reload()
        student.wait_for_selector('#stpRoot[data-state="ready"]')
        self._go(student, f"{STUDENT_PAGES}{reference}/")
        expect(heading).to_have_text("يعمل مرشدك على طلبك")
        self.assertEqual(set(self._answers(student).values()), {"wait"})
        expect(self._sidebar_count(student, STUDENT_LIST)).to_have_count(0)
        expect(student.locator("main")).not_to_contain_text(ar["week_after"])
        # The home page says where it stands, without calling.
        self._go(student, reverse("student_home"))
        banner = student.locator("#student-home-request-banner")
        expect(banner).to_have_attribute("data-kind", "open")
        expect(banner).to_contain_text("لدى مرشدك الأكاديمي. العمل عليه جارٍ منذ يوم")

        # The advisor asks a question.
        advisor.locator("#ttrMessage").fill("Would an evening section do?")
        advisor.locator('button[value="ask"]').click()
        expect(advisor.locator("#ttfNotice")).to_contain_text(scopy.NOTICE["ASKED"][0])
        expect(advisor.locator("#ttrStatus")).to_have_text(
            scopy.STATUS[Status.NEEDS_INFORMATION][0]
        )

        # The student is told on the home page and by the sidebar, and replies.
        self._go(student, reverse("student_home"))
        expect(banner).to_have_attribute("data-kind", "question")
        expect(banner).to_contain_text(ar["banner_question_title"])
        expect(banner).to_contain_text(reference)
        expect(self._sidebar_count(student, STUDENT_LIST)).to_have_text("1")
        # On a phone it is at the foot, beside the page's own place there.
        at_the_foot = student.locator(f'#tabBar a[href="{STUDENT_LIST}"] .nav-badge')
        expect(at_the_foot).to_have_text("1")
        expect(at_the_foot).to_be_in_viewport(ratio=1)
        student.reload()
        banner.get_by_role("link", name=ar["see_request"]).click()
        student.wait_for_url(f"**{STUDENT_PAGES}{reference}/")
        # Opening it reads it: this very page's sidebar no longer counts it.
        expect(self._sidebar_count(student, STUDENT_LIST)).to_have_count(0)
        expect(student.locator("#ttrMessages")).to_contain_text("Would an evening section do?")
        expect(student.locator("#asked .work-main > section").first).to_have_id("ttrMessages")
        self.assertEqual(set(self._answers(student).values()), {"wait"})
        student.locator("#ttrReply").fill("نعم، تناسبني.")
        student.get_by_role("button", name=ar["reply_send"]).click()
        expect(student.locator("#ttfNotice")).to_have_text(copy.NOTICE["REPLY_SENT"][1])

        # The advisor sees that the student wrote, answers the rest and finishes.
        self._go(advisor, LIST_URL)
        row = advisor.locator("#ttrList tbody tr")
        expect(row.locator('[data-tag="wrote"]')).to_have_text(en["wrote"])
        row.get_by_role("link").click()
        # The answer stands above the changes, under the question it answers.
        expect(first.locator("li")).to_contain_text(
            ["Would an evening section do?", "نعم، تناسبني."]
        )
        first.get_by_role("link", name=en["all_messages"]).click()
        expect(advisor.locator("#ttrMessages")).to_be_in_viewport()
        self.assertEqual(
            {code: mark[0] for code, mark in self._marked(advisor).items()},
            {code: mark[0] for code, mark in stored.items()},
        )
        self._mark(advisor, "SP202", en["done"])
        self._mark(advisor, "SP203", en["done"])
        advisor.locator("#ttrFinish").click()
        expect(advisor.locator("#ttfNotice")).to_contain_text(scopy.NOTICE["FINISHED"][0])
        expect(advisor.locator("#ttfNotice")).to_contain_text(en["none_next"])
        expect(self._sidebar_count(advisor, LIST_URL)).to_have_count(0)
        self._go(advisor, "/")
        expect(self._sidebar_count(advisor, LIST_URL)).to_have_count(0)

        # The student reads the answer, and says there is still a problem.
        self._go(student, reverse("student_home"))
        expect(banner).to_have_attribute("data-kind", "answer")
        expect(self._sidebar_count(student, STUDENT_LIST)).to_have_text("1")
        banner.get_by_role("link").click()
        expect(heading).to_have_text(copy.OUTCOME["SOME"][1][1].format(done=3, all=4))
        self.assertEqual(
            self._answers(student),
            {"SP211": "done", "SP212": "no", "SP202": "done", "SP203": "done"},
        )
        expect(student.locator("#ttrNotChanged")).to_contain_text(copy.REASON[Reason.FULL][1])
        expect(student.locator("#ttrWeekTitle")).to_contain_text(ar["week_after"])
        self._go(student, reverse("student_home"))
        expect(banner).to_have_count(0)
        self._go(student, f"{STUDENT_PAGES}{reference}/")
        # The place to say it opens with a press, and then the page no longer asks for the other.
        expect(student.locator("#ttrProblem")).to_be_hidden()
        student.get_by_role("button", name=ar["check_no"]).click()
        expect(student.locator("#ttrProblem")).to_be_focused()
        expect(student.get_by_role("button", name=ar["check_yes"])).to_have_count(0)
        student.locator("#ttrProblem").fill("لم يظهر المقرر في البوابة.")
        student.get_by_role("button", name=ar["check_send"]).click()
        expect(student.locator("#ttfNotice")).to_have_text("سيراجع مرشدك الطلب من جديد.")

        # It comes back to the advisor, who corrects an answer and finishes again.
        self._go(advisor, LIST_URL)
        expect(row.locator('[data-tag="sent_back"]')).to_have_text(en["sent_back_tag"])
        expect(self._sidebar_count(advisor, LIST_URL)).to_have_text("1")
        row.get_by_role("link").click()
        expect(first.locator("li")).to_have_count(1)
        expect(first).to_contain_text("لم يظهر المقرر في البوابة.")
        expect(first).to_contain_text(en["first_sent_back"])
        self._mark(advisor, "SP203", en["not_possible"], Reason.LATER)
        student.reload()
        self.assertEqual(self._answers(student)["SP203"], "done", "the answer told stands")
        advisor.locator("#ttrFinish").click()
        expect(advisor.locator("#ttfNotice")).to_contain_text(scopy.NOTICE["FINISHED"][0])

        # The student confirms, and it is over on both sides.
        student.reload()
        expect(heading).to_have_text(copy.OUTCOME["SOME"][1][1].format(done=2, all=4))
        self.assertEqual(self._answers(student)["SP203"], "no")
        student.get_by_role("button", name=ar["check_yes"]).click()
        expect(student.locator("#ttfNotice")).to_have_text(copy.NOTICE["CONFIRMED"][1])
        expect(heading).to_have_text(copy.STATUS[Status.CLOSED][1])
        expect(student.locator("main textarea")).to_have_count(0)
        expect(student.locator("main form")).to_have_count(0)
        seen = student.content()
        for hidden in (self.people.advisor.username, self.people.advisor.first_name, "Staff"):
            self.assertNotIn(hidden, seen)
        self.assertNotIn(rq.ADVISOR, student.locator("body").inner_text().replace(reference, ""))

        self._go(advisor, f"{LIST_URL}?tab=finished")
        expect(row).to_contain_text(words_of(scopy.text("done_of", "en", done=2, all=4)))
        expect(row.locator(".pill-status[data-status]")).to_have_text(
            scopy.STATUS[Status.CLOSED][0]
        )
        row.get_by_role("link").click()
        expect(advisor.locator("#ttrChecks")).to_have_count(0)
        expect(advisor.locator("#ttrForm input[type=radio]")).to_have_count(0)
        expect(advisor.locator("#ttrJobs")).to_contain_text(scopy.REASON[Reason.LATER][0])
        self.assertEqual(self.trouble, [])

    def test_a_page_that_is_out_of_date_saves_nothing_says_so_and_keeps_the_words_typed(self):
        en = scopy.strings("en")
        case = self._send("SP211", "SP212", any_section=("SP202",))
        first = self._page(self.people.advisor, "en")
        path = f"{LIST_URL}{case.reference}/"
        self._go(first, path)
        second = first.context.new_page()
        self._listen(second)
        self._go(second, path)
        self._mark(first, "SP211", en["done"])

        second.locator("#ttrMessage").fill("Kept while the page is old.")
        job = second.locator('.rq-job[data-code="SP212"]')
        job.locator(".rq-ans label", has_text=en["done"]).click()
        refusal = words_of(scopy.refusal("CASE_CHANGED", "en"))
        expect(second.locator("#ttrSaved")).to_have_text(refusal)
        expect(second.locator("#ttrSaved")).to_have_attribute("data-kind", "no")
        second.locator('button[value="ask"]').click()

        errors = second.locator("#ttfErrors")
        expect(errors).to_be_focused()
        expect(errors).to_contain_text(refusal)
        expect(errors).to_contain_text("Ttr-Advisor Staff")
        expect(second.locator("#ttrMessage")).to_have_value("Kept while the page is old.")
        # What is stored is what is marked: the other page's mark, not this one's.
        jobs = second.locator(".rq-job")
        expect(jobs.filter(has_text="SP211").locator('input[value="DONE"]')).to_be_checked()
        expect(jobs.filter(has_text="SP212").locator("input:checked")).to_have_count(0)
        self.assertEqual(self._db(lambda: case.messages.count()), 0)
        self.assertEqual(self.trouble, [f"409: {path}action/"] * 2)

    def test_a_mark_that_could_not_be_sent_goes_with_the_next_one(self):
        en = scopy.strings("en")
        case = self._send("SP211", "SP212", any_section=("SP202",))
        advisor = self._page(self.people.advisor, "en")
        path = f"{LIST_URL}{case.reference}/"
        self._go(advisor, path)
        advisor.route("**/action/", lambda route: route.abort(), times=1)
        job = advisor.locator('.rq-job[data-code="SP211"]')
        job.locator(".rq-ans label", has_text=en["done"]).click()
        expect(advisor.locator("#ttrSaved")).to_have_text(en["not_saved"])
        expect(advisor.locator("#ttrSaved")).to_have_attribute("data-kind", "no")
        self._mark(advisor, "SP212", en["done"])
        advisor.reload()
        jobs = advisor.locator(".rq-job")
        for code in ("SP211", "SP212"):
            expect(jobs.filter(has_text=code).locator('input[value="DONE"]')).to_be_checked()
        self.assertEqual(len(self.trouble), 1, self.trouble)  # the line that was cut

    def test_finish_pressed_while_a_mark_is_still_being_saved_waits_for_it(self):
        en = scopy.strings("en")
        case = self._send("SP211", "SP212", any_section=("SP202",))
        advisor = self._page(self.people.advisor, "en")
        self._go(advisor, f"{LIST_URL}{case.reference}/")
        held: list = []
        advisor.route("**/action/", lambda route: held.append(route), times=1)  # a slow line
        for code in ("SP211", "SP212", "SP202"):
            job = advisor.locator(f'.rq-job[data-code="{code}"]')
            job.locator(".rq-ans label", has_text=en["done"]).click()
        advisor.locator("#ttrFinish").click()
        advisor.wait_for_timeout(300)  # time for a press that did not wait to arrive
        self.assertEqual(len(held), 1, "one save at a time")
        self.assertEqual(self._db(lambda: TimetableRequest.objects.get().status), Status.SUBMITTED)
        held[0].continue_()
        expect(advisor.locator("#ttfNotice")).to_contain_text(scopy.NOTICE["FINISHED"][0])
        told = self._db(lambda: [change.told_answer for change in case.changes.all()])
        self.assertEqual(told, ["DONE"] * 3)
        self.assertEqual(self.trouble, [])


class TheLayoutTests(_Browsers):
    """The pages as they stand in every state, measured. A new width or font needs no new page."""

    ADVISOR_NAME = ("Abdulrahman Abdulmohsen", "Al-Mutairi Al-Harbi Al-Shammari")

    def _who_answers(self) -> None:
        """An advisor and a department with long names, and the last day to change registration."""
        AcademicAdvisor.objects.create(
            advisor_id=rq.ADVISOR,
            full_name=" ".join(self.ADVISOR_NAME),
            email="advisor@example.invalid",
        )
        department = Department.objects.create(
            code="MADEUP",
            name="Computer Engineering and Information Networks",
            name_ar="هندسة الحاسبات وشبكات المعلومات والاتصالات",
        )
        Programme.objects.create(code=sp.PROGRAM, name="M", name_ar="M", department=department)
        in_a_week = timezone.localdate() + timedelta(days=7)
        registration_day.set_day(real_sections.planned(), in_a_week)

    def _another(self, sid: int, name: str, advisor: str = rq.ADVISOR, **fields) -> int:
        sp.add_student(sid)
        for code, label in sp.HELD:
            sp.hold(self.world.sections[code, label], sid=sid)
            sp.record(code, "studying", sid=sid)
        Student.objects.filter(student_id=sid).update(name=name, advisor_id=advisor, **fields)
        return sid

    def _states(self) -> dict[str, TimetableRequest]:
        """One request in each state the pages draw, each of its own student, with long names,
        the longest code and two-figure sections."""
        sp.add_course("STAT201", name="APPLIED STATISTICS")
        sp.hold(
            sp.add_section("STAT201", "M28", (("TUE", "08:00", "08:50"), ("THU", "09:00", "10:40")))
        )
        sp.record("STAT201", "studying")
        Student.objects.filter(student_id=sp.SID).update(
            name="SAMPLE ABDULRAHMAN ABDULMOHSEN ABDULLATIF ALMUTAIRI ALSHAMMARI"
        )
        people, advisor = self.people, rq.staff(self.people.advisor)
        people.advisor.first_name, people.advisor.last_name = self.ADVISOR_NAME
        people.advisor.save()
        self._who_answers()

        # Finished, some done: a change of section and a drop beside two additions.
        some = rq.sent_request("SP211", "SP212", any_section=("SP202",), drop=("STAT201",))
        rq.finish(
            some,
            people.advisor,
            message=f"انظر {LINK}",
            SP211="DONE",
            SP212="NOT_POSSIBLE:PORTAL_REFUSED",
            SP202="DONE",
            STAT201="NOT_POSSIBLE:LATER",
        )
        question_sid = self._another(sp.SID + 10, "عبدالرحمن عبدالمحسن عبداللطيف المطيري الشمري")
        question = rq.sent_request("SP211", sid=question_sid, note=LINK)
        staff_service.ask(
            advisor,
            question.reference,
            version=question.version,
            marks={},
            message=f"Would this section do? {LINK}",
        )
        sent_sid = self._another(sp.SID + 11, "SAMPLE FINAL", status=EXPECTED_GRADUATE_STATUS)
        sent = rq.sent_request("SP211", sid=sent_sid)
        requests.follow_up(student_id=sent_sid, reference=sent.reference, body=LINK)
        nothing = rq.sent_request("SP211", sid=self._another(sp.SID + 12, "SAMPLE NOTHING"))
        rq.finish(nothing, people.advisor, SP211="NOT_POSSIBLE:FULL")
        back_sid = self._another(sp.SID + 13, "SAMPLE SENT BACK")
        back = rq.sent_request("SP211", sid=back_sid)
        rq.finish(back, people.advisor, SP211="DONE")
        requests.reopen(
            student_id=back_sid,
            reference=back.reference,
            version=back.version,
            body="It is not there.",
        )
        # Being worked on by the advisor, whom the department sees by name.
        working = rq.sent_request(
            "SP211", "SP212", any_section=("SP202",), sid=self._another(sp.SID + 14, "SAMPLE TWO")
        )
        staff_service.save(
            advisor,
            working.reference,
            version=working.version,
            marks=rq.marks(working, SP211="DONE", SP212="NOT_POSSIBLE:PORTAL_REFUSED"),
        )
        passed = rq.sent_request("SP211", sid=self._another(sp.SID + 16, "SAMPLE PASSED ON"))
        staff_service.forward(
            advisor, passed.reference, version=passed.version, marks={}, note=f"It is full. {LINK}"
        )
        # Nobody's account: only the department answers for them.
        unrouted_sid = self._another(sp.SID + 15, "SAMPLE NO ADVISOR", advisor="0000")
        rq.sent_request("SP211", sid=unrouted_sid)
        # One that is late, beside one of another term that was answered and one withdrawn.
        late_sid = self._another(sp.SID + 17, "SAMPLE LATE")
        answered = rq.sent_request("SP211", sid=late_sid)
        rq.finish(answered, people.advisor, SP211="DONE")
        TimetableRequest.objects.filter(pk=answered.pk).update(academic_year="1447")
        withdrawn = rq.sent_request("SP211", sid=late_sid)
        requests.withdraw(student_id=late_sid, reference=withdrawn.reference)
        late = rq.sent_request("SP211", sid=late_sid)
        long_ago = timezone.now() - timedelta(days=20)
        TimetableRequest.objects.filter(pk=late.pk).update(created_at=long_ago)
        cases = {"some": some, "question": question, "sent": sent, "none": nothing}
        cases |= {"working": working, "back": back, "passed": passed, "late": late}
        for case in cases.values():
            case.refresh_from_db()
        return cases

    def _pages(self, cases) -> list[tuple[str, object, str]]:
        """(name, whose browser, path) of every page to look at."""
        student = lambda case, tail="": (case.student_id, f"{STUDENT_PAGES}{case.reference}/{tail}")  # noqa: E731
        advisor = self.people.advisor
        return [
            ("student, sent", *student(cases["sent"])),
            ("student, question", *student(cases["question"])),
            ("student, finished", *student(cases["some"])),
            ("student, nothing possible", *student(cases["none"])),
            ("student, withdraw?", *student(cases["sent"], "withdraw/")),
            ("student, late", *student(cases["late"])),
            ("student, all of theirs", cases["late"].student_id, STUDENT_LIST),
            ("the last day", self.people.admin, reverse("registration_day")),
            ("list, department", self.people.department, f"{LIST_URL}?tab=all"),
            ("list, finished", advisor, f"{LIST_URL}?tab=finished"),
            ("staff, being answered", advisor, f"{LIST_URL}{cases['working'].reference}/"),
            ("staff, sent back", advisor, f"{LIST_URL}{cases['back'].reference}/"),
            ("staff, question asked", advisor, f"{LIST_URL}{cases['question'].reference}/"),
            ("staff, passed on", advisor, f"{LIST_URL}{cases['passed'].reference}/"),
            (
                "department, passed on",
                self.people.department,
                f"{LIST_URL}{cases['passed'].reference}/",
            ),
            ("staff, finished", advisor, f"{LIST_URL}{cases['some'].reference}/"),
        ]

    def test_nothing_is_cut_overlaps_or_scrolls_and_a_finger_can_hit_every_control(self):
        with live_server_paused(self.server_thread):
            pages = self._pages(self._states())
        wrong: list[str] = []
        written = 0
        for language in ("en", "ar"):
            browsers: dict = {}
            for name, who, path in pages:
                if who not in browsers:
                    browsers[who] = self._page(who, language)
                page = browsers[who]
                page.set_viewport_size(DESK)
                self._go(page, path)
                page.add_style_tag(content=STILL)
                wrong += self._misfits(page, f"{language}: {name}")
                # And with the student's place to write open, which stands behind a button.
                opener = page.locator("#asked .fbk-foot > [aria-controls]")
                if opener.count() and opener.is_visible():
                    opener.click()
                    wrong += self._misfits(page, f"{language}: {name}, writing")
                    written += 1
        self.assertGreater(written, 5, "the places to write were not there to measure")
        self.assertEqual(self.trouble, [])
        self.assertEqual(wrong, [], "\n".join(["", *wrong]))

    def test_the_send_box_and_the_home_banner_fit_every_width(self):
        question_sid = sp.OTHER_SID
        with live_server_paused(self.server_thread):
            self._who_answers()
            open_sid = self._another(sp.SID + 18, "SAMPLE OPEN")
            rq.sent_request("SP211", sid=open_sid)
            for code, label in sp.HELD:
                sp.hold(self.world.sections[code, label], sid=question_sid)
                sp.record(code, "studying", sid=question_sid)
            case = rq.sent_request("SP211", sid=question_sid)
            staff_service.ask(
                rq.staff(self.people.other),
                case.reference,
                version=case.version,
                marks={},
                message="Which one?",
            )
        wrong: list[str] = []
        for language in ("en", "ar"):
            page = self._page(sp.SID, language)
            self._go(page, reverse("student_timetable_start"))
            page.wait_for_selector('#stpRoot[data-state="ready"]')
            page.add_style_tag(content=STILL)
            # Every kind of change, and a pasted link in the note. The draft is the student's,
            # so the second language finds it already made.
            if language == "en":
                for key in ("add:SP211", "add:SP212", "mode:any"):
                    page.locator(f'#stpRoot [data-key="{key}"]').click()
                page.locator('#stpRoot [data-key="drop:SP203"]').click()
                page.locator('#stpRoot [data-key="show"]').click()
            page.locator('#stpRoot [data-key="send"]').click()
            expect(page.locator("#stpSend")).to_be_visible()
            page.locator("#stpSendNote").fill(LINK)
            expect(page.locator("#stpLastDay")).to_be_visible()
            wrong += self._misfits(page, f"{language}: the send box", "#stpSend")
            home = self._page(open_sid, language)
            self._go(home, reverse("student_home"))
            home.add_style_tag(content=STILL)
            expect(home.locator("#student-home-request-banner")).to_contain_text("Abdulrahman")
            wrong += self._misfits(
                home, f"{language}: the banner of an open one", "#student-home-request-banner"
            )
            home = self._page(question_sid, language)
            self._go(home, reverse("student_home"))
            home.add_style_tag(content=STILL)
            banner = "#student-home-request-banner"
            wrong += self._misfits(home, f"{language}: the home banner", banner)
            number = home.locator(f"{banner} bdi")
            for width in range(320, 430, 10):
                home.set_viewport_size({"width": width, "height": 900})
                if number.evaluate("node => node.getClientRects().length") != 1:
                    wrong.append(f"{language}: the number is cut in two at {width}")
        self.assertEqual(self.trouble, [])
        self.assertEqual(wrong, [], "\n".join(["", *wrong]))

    def _open_state(self, pages, name, language, width, *, wide=False):
        who, path = pages[name]
        page = self._page(who, language, viewport={"width": width, "height": 900})
        self._go(page, path)
        page.add_style_tag(content=STILL)
        if wide:
            page.evaluate(WIDE_FONTS)
            page.evaluate("document.fonts.ready")
        return page

    def _stand(self) -> dict:
        with live_server_paused(self.server_thread):
            return {name: (who, path) for name, who, path in self._pages(self._states())}

    def test_words_scrolled_away_are_not_on_the_words_beside_them(self):
        # The measuring itself: a strip that scrolls, and words beside it, or a little over its end.
        page = self._page(self.people.advisor, "en", viewport=PHONE)
        self._go(page, "/ops/timetable-requests/")
        for over, found in ((0, 0), (24, 1)):
            page.evaluate(
                """over => { document.querySelector('main').innerHTML = `<div style="display: flex; width: 300px; font: 14px/20px sans-serif">
                  <div style="flex: none; width: 150px; overflow-x: auto; white-space: nowrap"><span>one</span> <span>two and three</span> <span>four, five, six and seven</span></div>
                  <span style="flex: none; margin-inline-start: -${over}px">beside</span></div>`; }""",
                over,
            )
            problems = page.evaluate(LAYOUT)["problems"]
            on_others = [one for one in problems if one.startswith("text on text")]
            self.assertEqual(len(on_others), found, (over, problems))
        page.context.close()

    def test_the_search_field_is_on_the_phones_page(self):
        # Short names, which push nothing aside: the field itself may be wider than a phone.
        pages = self._stand()
        self._db(lambda: Student.objects.update(name="Ali Omar"))
        self._db(lambda: User.objects.update(first_name="Sara", last_name="Ali"))
        outside = []
        for language in ("en", "ar"):
            page = self._open_state(pages, "list, finished", language, 360)
            for width in PHONES:
                page.set_viewport_size({"width": width, "height": 900})
                page.wait_for_function(SETTLED, arg=width)
                box = page.locator("#ttrFind label").bounding_box()
                if box["x"] < 0 or box["x"] + box["width"] > width:
                    outside.append(
                        f"{language} {width}: x {box['x']:.0f} to {box['x'] + box['width']:.0f}"
                    )
        self.assertEqual(outside, [])

    def test_long_names_wrap_inside_their_row(self):
        pages = self._stand()
        page = self._open_state(pages, "list, department", "en", 390)
        seen = page.evaluate(
            """() => [...document.querySelectorAll('.rq-list tbody tr')].flatMap((row) => {
              const edge = row.getBoundingClientRect().right + 1;
              return [...row.querySelectorAll('.rq-who span, .rq-state .pill-status, .rq-state .alert-chip')]
                .map((node) => [node.textContent.trim(), node.getBoundingClientRect().right > edge]); })"""
        )
        self.assertGreater(len(seen), 10, "names and states to look at")
        self.assertEqual([words for words, outside in seen if outside], [])

    def test_the_words_in_the_search_field_are_whole(self):
        pages = self._stand()
        page = self._open_state(pages, "list, finished", "ar", 768, wide=True)
        problems = page.evaluate(LAYOUT)["problems"]
        self.assertEqual([line for line in problems if "input#ttrSearch" in line], [])

    def test_a_long_name_is_whole_on_the_requests_own_page_on_a_phone(self):
        # The only place where that page names the student.
        pages = self._stand()
        page = self._open_state(pages, "staff, finished", "en", 390)
        name = page.locator("#ttrStudentTitle")
        box = name.bounding_box()
        self.assertGreater(box["height"], 30, "a name of more than one line")
        self.assertLessEqual(box["x"] + box["width"], 390, name.inner_text())

    def _week_of_the_short_class(self, width: int):
        """The finished request's drawn week: STAT201 has a 50-minute class on Tuesday."""
        pages = self._stand()
        page = self._open_state(pages, "student, finished", "en", width)
        return page.locator('[data-week=ttrWeek] .wk-b[data-code="STAT201"]').first

    def test_a_short_class_keeps_its_section_in_the_small_week(self):
        block = self._week_of_the_short_class(1440)
        outer, label = block.bounding_box(), block.locator(".wk-sc").bounding_box()
        self.assertEqual(block.locator(".wk-sc").inner_text().strip(), "M28")
        self.assertLessEqual(
            label["x"] + label["width"], outer["x"] + outer["width"] + 1, (outer, label)
        )
        self.assertLessEqual(
            label["y"] + label["height"], outer["y"] + outer["height"] + 3, (outer, label)
        )
        self.assertGreaterEqual(label["height"], 11, "the section is squeezed out of sight")

    def test_a_long_code_is_whole_in_the_small_week_of_a_narrow_phone(self):
        # The width of the letters themselves: a box says nothing of what is drawn beside it.
        shown, needed = self._week_of_the_short_class(360).evaluate(
            """block => { const letters = document.createRange(); letters.selectNodeContents(block.querySelector('.wk-cd'));
              return [block, letters].map((what) => what.getBoundingClientRect().right); }"""
        )
        self.assertGreater(needed, 20, "nothing was measured")
        self.assertLessEqual(needed, shown, "the code is not whole")

    def test_class_times_stay_in_their_column(self):
        pages = self._stand()
        page = self._open_state(pages, "student, finished", "ar", 360, wide=True)
        spilled = page.evaluate(
            """() => [...document.querySelectorAll('#asked .rq-of .wk-nb')].filter((node) => {
              const inner = node.getBoundingClientRect(), outer = node.closest('li').getBoundingClientRect();
              return inner.left < outer.left - 1 || inner.right > outer.right + 1; })
              .map((node) => node.textContent)"""
        )
        self.assertGreater(page.locator("#asked .rq-of .wk-nb").count(), 0)
        self.assertEqual(spilled, [])

    def test_a_day_goes_to_the_next_line_together_with_its_time(self):
        with live_server_paused(self.server_thread):
            times = ("SUN", "13:00", "14:40"), ("TUE", "14:00", "15:15"), ("THU", "08:45", "10:00")
            sp.add_section("SP213", "M7", times)
            sid = self._another(sp.SID + 20, "SAMPLE THREE TIMES")
            case = rq.sent_request("SP213", sid=sid)
        path = f"{STUDENT_PAGES}{case.reference}/"
        page = self._open_state({"three": (sid, path)}, "three", "en", 390)
        parted = page.evaluate(
            """() => [...document.querySelectorAll('#ttrAsked .rq-of .wk-nb')].filter((node) => {
              const line = parseFloat(getComputedStyle(node).lineHeight);
              return node.getBoundingClientRect().height > line * 1.5; }).map((node) => node.textContent)"""
        )
        self.assertEqual(page.locator("#ttrAsked .rq-of .wk-nb").count(), 3)
        self.assertEqual(parted, [])

    def test_every_control_has_a_fingers_size_on_a_phone(self):
        pages = self._stand()
        small = []
        for name in (
            "list, department",
            "staff, being answered",
            "student, sent",
            "student, all of theirs",
        ):
            page = self._open_state(pages, name, "en", 390)
            small += [f"{name}: {line}" for line in page.evaluate(SMALL_TARGETS)]
        self.assertEqual(small, [], "\n".join(["", *small]))

    def test_every_text_can_be_read_in_light_and_dark(self):
        with live_server_paused(self.server_thread):
            pages = self._pages(self._states())
        weak: list[str] = []
        for theme in ("light", "dark"):
            browsers: dict = {}
            for name, who, path in pages:
                if who not in browsers:
                    browsers[who] = self._page(who, "en", theme=theme)
                page = browsers[who]
                self._go(page, path)
                page.add_style_tag(content=STILL)
                self.assertEqual(page.evaluate("document.documentElement.dataset.theme"), theme)
                seen = page.evaluate(UNREADABLE)
                # The question whether to withdraw has no more than that.
                self.assertGreater(seen["checked"], 4, (theme, name))
                weak += [f"{theme}: {name}: {line}" for line in seen["weak"]]
        self.assertEqual(self.trouble, [])
        self.assertEqual(weak, [], "\n".join(["", *weak]))


class TheKeyboardTests(_Browsers):
    def _at(self, page) -> dict:
        here = page.evaluate(FOCUS)
        self.assertTrue(here["ring"], f"no sign of the keyboard on {here}")
        return here

    def _tab_to(self, page, **wanted: str) -> None:
        for _ in range(90):
            page.keyboard.press("Tab")
            here = page.evaluate(
                "() => ({ id: document.activeElement.id, key: document.activeElement.dataset.key,"
                " name: document.activeElement.getAttribute('name'),"
                " value: document.activeElement.getAttribute('value'),"
                " href: document.activeElement.getAttribute('href') })"
            )
            if all(here[name] == value for name, value in wanted.items()):
                self._at(page)
                return
        self.fail(f"{wanted} cannot be reached with Tab")

    def _tab_to_button(self, page, name: str) -> None:
        button = page.get_by_role("button", name=name, exact=True)
        for _ in range(90):
            page.keyboard.press("Tab")
            if button.evaluate("node => node === document.activeElement"):
                self._at(page)
                return
        self.fail(f"the button {name} cannot be reached with Tab")

    def test_a_student_sends_replies_confirms_and_withdraws_with_the_keyboard_alone(self):
        student = self._page(sp.SID, "en")
        keys = student.keyboard
        self._go(student, reverse("student_timetable_start"))
        student.wait_for_selector('#stpRoot[data-state="ready"]')
        student.add_style_tag(content=STILL)
        for key in ("add:SP211", "show"):
            self._tab_to(student, key=key)
            keys.press("Enter")
        expect(student.locator("#stpTabs")).to_be_visible()
        self._tab_to(student, key="send")
        keys.press("Enter")
        box = student.locator("#stpSend")
        expect(box).to_be_visible()
        # However the box is shut, the keyboard is back where it was.
        keys.press("Escape")
        expect(box).to_be_hidden()
        self.assertEqual(self._at(student)["key"], "send")
        keys.press("Enter")
        self._tab_to(student, id="stpSendCancel")
        keys.press("Enter")
        expect(box).to_be_hidden()
        self.assertEqual(self._at(student)["key"], "send")
        keys.press("Enter")
        self._tab_to(student, id="stpSendNote")
        keys.type("By keyboard.")
        self._tab_to(student, id="stpSendGo")
        keys.press("Enter")
        student.wait_for_url(f"**{STUDENT_PAGES}TTR-*/")
        expect(student.locator("#ttfNotice")).to_be_focused()
        case = self._db(lambda: TimetableRequest.objects.get(student_id=sp.SID))
        path = f"{STUDENT_PAGES}{case.reference}/"

        # Withdraw asks first; "Keep it" changes nothing.
        self._tab_to(student, href=f"{path}withdraw/")
        keys.press("Enter")
        student.wait_for_url(f"**{path}withdraw/")
        student.add_style_tag(content=STILL)
        self._tab_to(student, href=path)
        keys.press("Enter")
        student.wait_for_url(f"**{path}")

        self._db(
            lambda: staff_service.ask(
                rq.staff(self.people.advisor),
                case.reference,
                version=case.version,
                marks={},
                message="Which one?",
            )
        )
        self._go(student, path)
        student.add_style_tag(content=STILL)
        self._tab_to(student, id="ttrReply")
        keys.type("The first.")
        self._tab_to_button(student, copy.strings("en")["reply_send"])
        keys.press("Enter")
        expect(student.locator("#ttfNotice")).to_contain_text(copy.NOTICE["REPLY_SENT"][0])

        self._db(lambda: rq.finish(case, self.people.advisor, SP211="DONE"))
        self._go(student, path)
        student.add_style_tag(content=STILL)
        # The place for a problem opens under the keyboard, and shut again leaves it where it was.
        self._tab_to_button(student, copy.strings("en")["check_no"])
        keys.press("Enter")
        self.assertEqual(self._at(student)["id"], "ttrProblem")
        self._tab_to_button(student, copy.strings("en")["cancel"])
        keys.press("Enter")
        expect(student.locator("#ttrProblem")).to_be_hidden()
        again = student.get_by_role("button", name=copy.strings("en")["check_no"])
        expect(again).to_be_focused()
        self._tab_to_button(student, copy.strings("en")["check_yes"])
        keys.press("Enter")
        expect(student.locator("#ttfNotice")).to_contain_text(copy.NOTICE["CONFIRMED"][0])
        self.assertEqual(self._db(lambda: TimetableRequest.objects.get().status), Status.CLOSED)
        self.assertEqual(self.trouble, [])

    def test_an_advisor_marks_and_finishes_with_the_keyboard_alone_in_both_directions(self):
        # Right to left the second answer is to the left of the first.
        for language, sideways, sid in (
            ("en", "ArrowRight", sp.SID),
            ("ar", "ArrowLeft", sp.OTHER_SID),
        ):
            with self.subTest(language=language):
                if sid == sp.OTHER_SID:
                    self._db(self._hold_for_the_other)
                case = self._send("SP211", "SP212", sid=sid, any_section=("SP202",))
                who = self.people.advisor if sid == sp.SID else self.people.other
                advisor = self._page(who, language)
                keys = advisor.keyboard
                path = f"{LIST_URL}{case.reference}/"
                self._go(advisor, LIST_URL)
                advisor.add_style_tag(content=STILL)
                self._tab_to(advisor, href=path)
                keys.press("Enter")
                advisor.wait_for_url(f"**{path}")
                advisor.add_style_tag(content=STILL)
                first, second, third = self._db(
                    lambda case=case: [str(change.pk) for change in case.changes.all()]
                )

                # Finish with nothing marked goes to the first change that waits.
                self._tab_to(advisor, id="ttrFinish")
                keys.press("Enter")
                self.assertEqual(self._at(advisor)["id"], f"ttrYes-{first}")
                keys.press("Space")
                expect(advisor.locator(f"#ttrYes-{first}")).to_be_checked()
                # The same key takes the answer off, as a second press of a mouse does.
                keys.press("Space")
                expect(advisor.locator(f"#ttrYes-{first}")).not_to_be_checked()
                keys.press("Space")
                expect(advisor.locator(f"#ttrYes-{first}")).to_be_checked()
                self._tab_to(advisor, name=f"answer-{second}")
                keys.press("Space")
                keys.press(sideways)
                self.assertEqual(self._at(advisor)["id"], f"ttrNo-{second}")
                expect(advisor.locator(f"#ttrNo-{second}")).to_be_checked()
                # Finish without the reason goes to where it is chosen.
                self._tab_to(advisor, id="ttrFinish")
                keys.press("Enter")
                self.assertEqual(self._at(advisor)["id"], f"ttrWhy-{second}")
                for _ in range(2):
                    keys.press("Shift+Tab")
                self._tab_to(advisor, name=f"answer-{second}")
                keys.press("Tab")
                self.assertEqual(self._at(advisor)["id"], f"ttrWhy-{second}")
                keys.press("ArrowDown")
                expect(advisor.locator(f"#ttrWhy-{second}")).to_have_value(Reason.FULL.value)
                self._tab_to(advisor, name=f"answer-{third}")
                keys.press("Space")
                expect(advisor.locator("#ttrSaved")).to_have_attribute("data-kind", "ok")
                expect(advisor.locator("#ttrCount")).to_have_text(
                    scopy.strings(language)["will_read"]
                )
                self._tab_to(advisor, id="ttrFinish")
                keys.press("Enter")
                expect(advisor.locator("#ttfNotice")).to_be_focused()
                expect(advisor.locator("#ttfNotice")).to_contain_text(
                    scopy.NOTICE["FINISHED"][language == "ar"]
                )
                told = self._db(
                    lambda case=case: [change.told_answer for change in case.changes.all()]
                )
                self.assertEqual(told, ["DONE", "NOT_POSSIBLE", "DONE"])
        self.assertEqual(self.trouble, [])

    def _hold_for_the_other(self) -> None:
        for code, label in sp.HELD:
            sp.hold(self.world.sections[code, label], sid=sp.OTHER_SID)
            sp.record(code, "studying", sid=sp.OTHER_SID)


class WithoutJavaScriptTests(_Browsers):
    def test_a_request_is_answered_sent_back_and_confirmed_without_any_script(self):
        ar = scopy.strings("ar")
        case = self._send("SP211", "SP212", any_section=("SP202",))
        advisor = self._page(self.people.advisor, "ar", script=False)
        student = self._page(sp.SID, "en", viewport=PHONE, script=False)
        staff_path = f"{LIST_URL}{case.reference}/"
        path = f"{STUDENT_PAGES}{case.reference}/"

        def answer(code: str, label: str, reason: str = "") -> None:
            job = advisor.locator(f'.rq-job[data-code="{code}"]')
            job.locator(".rq-ans label", has_text=label).click()
            why = job.locator(".rq-reason")
            expect(why).to_be_visible(visible=bool(reason))
            if reason:
                why.locator("select").select_option(reason)

        self._go(advisor, staff_path)
        expect(advisor.locator("#ttrWeekLines")).to_be_visible()
        expect(advisor.locator("#ttrCopy")).to_be_hidden()
        answer("SP211", ar["done"])
        answer("SP212", ar["not_possible"], Reason.FULL)
        advisor.locator("#ttrSave").click()
        expect(advisor.locator("#ttfNotice")).to_contain_text(scopy.NOTICE["SAVED"][1])
        advisor.reload()
        expect(advisor.locator("#ttfNotice")).to_have_count(0)  # said once
        expect(advisor.locator(".rq-job input:checked")).to_have_count(2)
        advisor.locator("#ttrMessage").fill("هل يناسبك وقت آخر؟")
        advisor.locator('button[value="ask"]').click()
        expect(advisor.locator("#ttfNotice")).to_contain_text(scopy.NOTICE["ASKED"][1])

        self._go(student, path)
        expect(student.locator("#ttrWeekLines")).to_be_visible()
        student.locator("#ttrReply").fill("Yes.")
        student.locator("#ttrReplyForm button").click()
        expect(student.locator("#ttfNotice")).to_contain_text(copy.NOTICE["REPLY_SENT"][0])

        # Finish with a change unanswered: refused, said at the top, and the words kept.
        self._go(advisor, staff_path)
        advisor.locator("#ttrMessage").fill("انتهى.")
        advisor.locator("#ttrFinish").click()
        expect(advisor.locator("#ttfErrors")).to_contain_text(
            words_of(scopy.refusal("NOT_ALL_MARKED", "ar", course="SP202"))
        )
        expect(advisor.locator("#ttrMessage")).to_have_value("انتهى.")
        answer("SP202", ar["done"])
        advisor.locator("#ttrFinish").click()
        expect(advisor.locator("#ttfNotice")).to_contain_text(scopy.NOTICE["FINISHED"][1])

        self._go(student, path)
        self.assertEqual(self._answers(student), {"SP211": "done", "SP212": "no", "SP202": "done"})
        student.locator("#ttrProblem").fill("Not in the portal.")
        student.locator("#ttrProblemForm button").click()
        expect(student.locator("#ttfNotice")).to_contain_text("Your advisor will look at it again.")
        self._go(advisor, staff_path)
        advisor.locator("#ttrFinish").click()
        expect(advisor.locator("#ttfNotice")).to_contain_text(scopy.NOTICE["FINISHED"][1])

        self._go(student, path)
        student.locator("#ttrCheck button").click()
        expect(student.locator("#ttfNotice")).to_contain_text(copy.NOTICE["CONFIRMED"][0])
        self.assertEqual(self._db(lambda: TimetableRequest.objects.get().status), Status.CLOSED)
        refused = [line for line in self.trouble if not re.fullmatch(r"4\d\d: .*/action/", line)]
        self.assertEqual(refused, [])

    def test_a_request_is_withdrawn_without_any_script_only_after_the_question(self):
        case = self._send()
        student = self._page(sp.SID, "ar", viewport=PHONE, script=False)
        t = copy.strings("ar")
        self._go(student, f"{STUDENT_PAGES}{case.reference}/")
        student.get_by_role("link", name=t["withdraw_link"]).click()
        question = copy.text("confirm_body", "ar", **copy.who(False, "ar"))
        expect(student.locator("#ttrConfirmBody")).to_have_text(question)
        self.assertEqual(self._db(lambda: TimetableRequest.objects.get().status), Status.SUBMITTED)
        student.get_by_role("button", name=t["confirm_yes"]).click()
        expect(student.locator("#ttfNotice")).to_have_text(copy.NOTICE["WITHDRAWN"][1])
        expect(student.locator("#ttrTitle")).to_have_text(copy.STATUS[Status.WITHDRAWN][1])
        expect(student.locator("#asked .pill-status, #ttrFacts")).to_have_count(0)
        self.assertEqual(self._db(lambda: TimetableRequest.objects.get().status), Status.WITHDRAWN)
        self.assertEqual(self.trouble, [])
