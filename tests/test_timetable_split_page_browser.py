"""The split view in Chromium: its boards, side panels, drawer and windows, on a made-up
timetable with one of each thing they show (tests/frontend/split-page-server.cjs, which
answers the page in place of the server).

In the wide font, in both languages and themes, on three widths of the window, and in Arabic
in the page's own letters, too: no text over another, no code or time in two pieces, no time
range the wrong way round, no text cut off, but on the small cards, and no field or button
beyond the box that holds it. On every screen the words are dark enough to read, and a window
too narrow for two boards leads to the workspace. The repair panel has its own test
(test_timetable_split_repair_browser.py).
"""

from __future__ import annotations

import io
import os

os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "1")

from pathlib import Path

import pytest
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from PIL import Image, ImageOps, ImageStat

from tests.info_sign_support import ask_the_sign
from tests.test_design_contrast_browser import MEASURE
from tests.test_exam_rosters_browser import WIDE_FONT
from tests.timetable_workspace_browser_support import WorkspaceBrowserMixin

pytest.importorskip("playwright.sync_api")

SERVER = Path(__file__).with_name("frontend") / "split-page-server.cjs"
WIDTHS = (1280, 1500, 1920)
#: Naskh is narrower than the wide font, but its tails reach into the next line.
LOOKS = (
    ("en", "light", WIDE_FONT),
    ("en", "dark", WIDE_FONT),
    ("ar", "light", WIDE_FONT),
    ("ar", "dark", WIDE_FONT),
    ("ar", "light", ""),
)

#: The pretend server in the page, and what opens a screen and waits for its answers.
PRETEND = (
    """(() => {
  const module = {};
  ((module) => {"""
    + SERVER.read_text(encoding="utf-8")
    + """})(module);
  const made = module.exports, held = made.started(), real = window.fetch;
  let busy = 0;
  window.MADE_UP = made;
  window.fetch = async (url, options = {}) => {
    if (!/^\\/ops\\//.test(url)) return real(url, options);
    busy += 1;
    const said = await made.answerTo(held, url, options.body ? JSON.parse(options.body) : {});
    busy -= 1;
    return new Response(JSON.stringify(said), { headers: { 'Content-Type': 'application/json' } });
  };
  const press = selector => document.querySelector(selector).click();
  // What only one tab draws.
  const OWN = { issues: '.tws-fix-card', students: '.tws-blocker-course', capacity: '.tws-cap-row', selection: '.tws-sel-field',
    demand: '#twsBpanelBody .tws-need', resources: '#twsBpanelBody .section-head' };
  Object.assign(window, {
    press,
    // At rest: twice without a question to the server.
    rested: async () => {
      for (let quiet = 0; quiet < 2; quiet = busy ? 0 : quiet + 1) await new Promise(done => setTimeout(done, 15));
    },
    fresh: async () => {
      closeModal(); closeDrawer(); clearCreateSectionAssist();
      while (held.answers.length > made.started().answers.length) held.answers.shift();
      forgetExactVerdicts(); keepUnjudgedMove(null);
      RP.builder.activeAction = RP.builder.resolver = null;
      // As with Esc, which also ends the question a window asks.
      document.querySelectorAll('dialog[open]').forEach(one => { one.dispatchEvent(new Event('cancel', { cancelable: true })); one.close(); });
      document.querySelectorAll('.tws-line details[open]').forEach(one => { one.open = false; });
      toggleRpanel(false); toggleSidebar(false); toggleBpanel(false);
      await rested();
    },
    group: by => press(`#twsGroupByToggle [data-group-by="${by}"]`),
    // At rest a tab shows what is its own: the list of another one would stay.
    tab: async (name, own = OWN[name]) => {
      if (OWN[name].startsWith('#twsBpanel')) setBpanelTab(name);
      else { toggleRpanel(true); setRpanelTab(name); }
      await rested();
      for (let tries = 0; !document.querySelector(own); tries += 1) {
        if (tries > 300) throw new Error(`no ${own} on the tab ${name}`);
        await rested();
      }
    },
    pick: async id => { press(`.tws-pane .cell[data-placement-id="${id}"]`); await tab('selection'); },
    // The exact analysis cannot judge the times of a class.
    notJudged: () => held.answers.unshift([/\\/repair\\/analyse\\/$/, (...asked) => {
      const answer = made.nothingAgainst(...asked);
      return { ...answer, candidates: answer.candidates.map(row => ({ ...row, metrics: {}, solver_status: 'too_large' })) };
    }]),
    // The class 10 stands where a move that could not be judged has put it.
    movedUnjudged: () => {
      const { day, start_time: start, end_time: end } = findPlacement(10).placement;
      keepUnjudgedMove({ placementId: 10, day, start, end, unjudged: PAGE_WORDS.unjudged('too_large') });
    },
    place: code => { toggleSidebar(true); press(`.tws-sec-item[data-code="${code}"]`); },
    patterns: () => chooseEnglishSplitCreate(
      { ...createPayloadFromBudgetRow(made.BUDGET.find(row => row.course_code === 'ENG102')), programme_term: null }),
  });
})()"""
)

#: The screens, each drawn by the page itself; the last one leaves the "by section" view.
SCREENS = {
    "student groups": "group('groups')",
    "programmes": "group('programme')",
    "sections": "group('section')",
    "a class": "await pick(10)",
    "a class without a room": "await pick(14)",
    "an English class": "await pick(15)",
    "a protected class": "await pick(19)",
    "issues": "await tab('issues')",
    "a guided fix": "await beginGuidedAction(MADE_UP.ACTIONS[1]); await tab('selection', '.tws-guided-resolver.ready')",
    "a move not judged": "notJudged(); await tab('issues'); press('.tws-fix-preview'); await tab('issues')",
    "a guided fix, not judged": """notJudged(); await beginGuidedAction(MADE_UP.ACTIONS[1]);
      await tab('selection', '.tws-guided-resolver.ready')""",
    "issues, moved unjudged": "movedUnjudged(); await tab('issues')",
    "a class moved unjudged": "movedUnjudged(); await pick(10)",
    "students": "await tab('students')",
    "capacity": "await tab('capacity')",
    "demand": "await tab('demand')",
    "resources": "await tab('resources')",
    "drawer": "openDrawer(0, 10)",
    "drawer, no room": "openDrawer(0, 14)",
    "courses": "toggleSidebar(true)",
    "a new class": "place('GS104')",
    "a new class of two days": "place('CS163')",
    "an English pattern": "patterns()",
    "a time of its own": "openSplitTimeDialog(10, () => null)",
    "result": "showOptimiseResults(MADE_UP.RESULT, 'current')",
    "result, rebuilt": "showOptimiseResults(MADE_UP.FULL, 'full')",
    "result, held back": "showOptimiseResults(MADE_UP.BLOCKED_RUN, 'current')",
    "result, an old run": "showOptimiseResults(MADE_UP.OLD_RUN, 'current')",
    "generate": "press('#twsGenerate')",
    "an empty scenario": "press('#twsNewScenario')",
    "a new board": "press('#twsNewBoard')",
    "time slots": "press('#twsSlots')",
    "electives": "press('#twsElectives')",
    "electives, a course to add": "press('#twsElectives'); await rested(); press('[data-elective-open]')",
    "electives, changed": """press('#twsElectives'); await rested(); press('[data-elective-drop]');
      press('#electivesDialog .ux-dialog-foot [data-dialog-close]')""",
    "a copy": "press('#twsCopyScenario')",
    "safe moves": "autoFixOneBoard()",
    "clean rooms": "bulkAssignCleanRooms()",
    "a course": "openSplitCourseEditor()",
    "weekly meetings": "openSplitCourseEditor(MADE_UP.keyOf('STAT103'))",
    "view": "press('#twsViewMenu > summary')",
    "keys": "press('.tws-shortcuts > summary')",
}

#: What is wrong with the open window, menu or drawer, or with the page when none is open.
#: (tests/test_timetable_classic_results_browser.py asks this of the classic page's windows, and
#: tests/test_timetable_meeting_pattern_browser.py of its Add course / section window.)
FAULTS = r"""name => {
  const modal = document.getElementById('twsModal');
  const root = document.querySelector('dialog[open], .dlg-backdrop.open') || (modal?.classList.contains('open') && modal)
    || document.querySelector('.tws-drawer.open, .tws-line details[open] > .fb-panel') || document.querySelector('main') || document.body;
  // What ends in dots where the window is narrow: on a small card the codes of
  // the class and of its programmes, which their tooltips have in full. The longest of these,
  // "UNKNOWN", does so in a wide window, too.
  const mayBeCut = (text, owner) => {
    return (innerWidth < 1900 || text.includes('UNKNOWN')) && !/[\u0621-\u064a]/.test(text) && owner.closest('.block-grid .cell > :is(.cid, .plan-badges)');
  };
  const bad = [], lines = [], range = document.createRange(), say = text => `"${text.trim().replace(/\s+/g, ' ').slice(0, 40)}"`;
  const ends = ({ left, right, top, bottom }) => ({ left, right, top, bottom });
  // What stays in front of what scrolls by behind it, and hides it: the names of the days, a group's labs.
  const front = owner => { for (let a = owner; a && a !== root; a = a.parentElement) if (/sticky|fixed/.test(getComputedStyle(a).position)) return a; return null; };
  // In two pieces, which only a small card may do that is narrower than the whole.
  const broken = (rects, owner) => {
    if (new Set(rects.map(at => Math.round(at.top))).size < 2) return false;
    const card = owner.closest('.block-grid .cell'), css = card && getComputedStyle(card);
    return !card || rects.reduce((sum, at) => sum + at.width, 0) <= card.clientWidth - parseFloat(css.paddingLeft) - parseFloat(css.paddingRight);
  };
  const texts = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  while (texts.nextNode()) {
    const node = texts.currentNode, owner = node.parentElement;
    if (!node.data.trim() || owner.closest('select, textarea, script, style, .visually-hidden') || !owner.checkVisibility({ visibilityProperty: true })) continue;
    range.selectNodeContents(node);
    for (const at of range.getClientRects()) {
      if (at.width < 2 || at.height < 2) continue;
      // Up to the box it scrolls in, and what of that box is in view.
      const whole = ends(at); let inView = whole, scroller = null, cut = false;
      for (let a = owner; a && a !== document.documentElement; a = a.parentElement) {
        const css = getComputedStyle(a), box = a.getBoundingClientRect(), scrolls = /auto|scroll/.test(css.overflowX + css.overflowY) && (a.scrollWidth > a.clientWidth || a.scrollHeight > a.clientHeight);
        if (scrolls && !scroller) { scroller = a; inView = ends(whole); }
        if (css.display !== 'inline') for (const [axis, low, high, slack] of [['overflowX', 'left', 'right', 1], ['overflowY', 'top', 'bottom', 4]]) {
          if (css[axis] === 'visible') continue;
          if (!scroller && (whole[low] < box[low] - slack || whole[high] > box[high] + slack)) cut = true;
          inView[low] = Math.max(inView[low], box[low]);
          inView[high] = Math.min(inView[high], box[high]);
        }
        if (css.position === 'fixed') break;
      }
      if (cut && !mayBeCut(node.data, owner)) bad.push(`${say(node.data)} is cut`);
      if (whole.right - whole.left > 1 && whole.bottom - whole.top > 2) lines.push({ text: node.data, owner, front: front(owner), scroller, whole, inView, tall: at.height });
    }
    // A code or a time that is set apart in a plain text; those in a <bdi> come below.
    for (const { 0: code, index } of node.data.matchAll(/(?<=\u2066)[^\u2066\u2069]{2,15}(?=\u2069)/g)) {
      range.setStart(node, index); range.setEnd(node, index + code.length);
      if (broken([...range.getClientRects()], owner)) bad.push(`${say(code)} is broken`);
    }
    for (const { 0: all, 1: from, 2: to, index } of node.data.matchAll(/(\d\d:\d\d)\s*[–-]\s*(\d\d:\d\d)/g)) {
      const [first, last] = [[index, from], [index + all.length - to.length, to]].map(([start, time]) => { range.setStart(node, start); range.setEnd(node, start + time.length); return range.getBoundingClientRect(); });
      if (Math.abs(first.top - last.top) < 3 && first.left > last.left) bad.push(`${say(all)} is the wrong way round`);
    }
  }
  // Every screen shows something of its own, or it did not open.
  const said = root.innerText;
  if (!lines.length || SEEN.has(said)) bad.push(`it looks like "${SEEN.get(said)}"`);
  lines.sort((a, b) => a.whole.top - b.whole.top).forEach((one, i) => {
    for (const two of lines.slice(i + 1)) {
      if (one.front !== two.front) continue;
      const [a, b] = one.scroller === two.scroller ? [one.whole, two.whole] : [one.inView, two.inView];
      const across = Math.min(a.right, b.right) - Math.max(a.left, b.left), down = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
      if (one.owner !== two.owner && across > 1.5 && down > .25 * Math.min(one.tall, two.tall)) bad.push(`${say(one.text)} over ${say(two.text)}`);
    }
  });
  root.querySelectorAll('bdi').forEach(code => {
    const lies = [...code.getClientRects()], beside = node => { if (!node?.data?.trim()) return false; range.selectNodeContents(node); const at = range.getBoundingClientRect(); return Math.min(Math.abs(at.left - lies[0].right), Math.abs(lies[0].left - at.right)) < 2; };
    if (!lies.length) return;
    range.selectNodeContents(code);
    if (code.textContent.length < 16 && broken([...range.getClientRects()], code)) bad.push(`${say(code.textContent)} is broken`);
    // A flex box drops the spaces between its words and a code.
    if (!/flex|grid/.test(getComputedStyle(code.parentElement).display)) return;
    if ((/\s$/.test(code.previousSibling?.data || '') && beside(code.previousSibling)) || (/^\s/.test(code.nextSibling?.data || '') && beside(code.nextSibling))) bad.push(`${say(code.parentElement.textContent)} loses its spaces`);
  });
  // What does not wrap in there is not cut, but out of sight.
  const side = document.getElementById('twsRpanelBody');
  if (side && side.scrollWidth > side.clientWidth + 1) bad.push('the side panel scrolls sideways');
  // A field or a button beyond the box that holds it, or a window beyond the screen.
  for (const one of [root, ...root.querySelectorAll('input, select, textarea, button')]) {
    let holds = one === root ? document.documentElement : one.parentElement;
    while (/^(inline|contents)$/.test(getComputedStyle(holds).display)) holds = holds.parentElement;
    const at = one.getBoundingClientRect(), box = one === root ? { left: 0, right: innerWidth } : holds.getBoundingClientRect(), css = getComputedStyle(one);
    const scrolls = one !== root && /auto|scroll/.test(getComputedStyle(holds).overflowX) && holds.scrollWidth > holds.clientWidth;
    if (at.width < 2 || scrolls || css.visibility !== 'visible' || (one !== root && /absolute|fixed/.test(css.position))) continue;
    if (at.left < box.left - 1 || at.right > box.right + 1) bad.push(`${one.localName} ${say(one.getAttribute('aria-label') || one.labels?.[0]?.textContent || one.textContent)} sticks out`);
  }
  // Stretched, a box to tick takes the room of the name beside it.
  if ([...root.querySelectorAll('input[type="checkbox"], input[type="radio"]')].some(box => box.offsetWidth > box.offsetHeight + 4)) bad.push('a wide box to tick');
  SEEN.set(said, name);
  return [...new Set(bad)];
}"""

#: Words too pale for what is behind them; what cannot be worked with is not written on.
PALE = (
    "() => {"
    + MEASURE
    + r"""
  const pale = new Set();
  for (const el of document.querySelectorAll('main *, .page-header *, #twsModal.open *, .tws-drawer.open *, dialog[open] *')) {
    if (!ownText(el) || !shown(el) || el.closest('.visually-hidden, svg, option, :disabled, [aria-disabled="true"]')) continue;
    const found = contrastOf(el);
    if (found === null || found < 4.5) pale.add(`${label(el)}: ${found}:1`);
  }
  return [...pale];
}"""
)

#: The message of a narrow window: whole, in the middle, and nothing beside the page.
NARROW = r"""() => {
  const box = document.querySelector('.tws-narrow'), room = document.querySelector('main').getBoundingClientRect();
  const bad = [...box.children].filter(one => {
    const at = one.getBoundingClientRect();
    return at.left < room.left || at.right > room.right || Math.abs((at.left + at.right - room.left - room.right) / 2) > 1;
  }).map(one => `${one.textContent.trim()} is not in the middle`);
  if (document.documentElement.scrollWidth > innerWidth) bad.push('the page scrolls sideways');
  if ([...document.querySelectorAll('.tws-body, .tws-line, .tws-bpanel')].some(one => one.checkVisibility())) bad.push('the boards are drawn');
  return bad;
}"""

#: Arabic words whose font comes after the generic one, which draws Arabic, too (on Windows
#: in the wide letters of Courier New).
NOT_NASKH = r"""() => {
  const words = /[\u0621-\u064a]{2}/, found = new Set(), texts = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (texts.nextNode()) {
    const owner = texts.currentNode.parentElement;
    if (!words.test(texts.currentNode.data) || owner.closest('script, style, option') || !owner.getClientRects().length) continue;
    if (!/Naskh/.test(getComputedStyle(owner).fontFamily.split('monospace')[0])) found.add(texts.currentNode.data.trim().slice(0, 40));
  }
  return [...found];
}"""


class SplitPageBrowserTests(WorkspaceBrowserMixin, StaticLiveServerTestCase):
    maxDiff = None

    def setUp(self) -> None:
        super().setUp()
        self.path = "/timetable-workspace/split/?scenario=1"

    def _open(self, language: str, theme: str, font: str):
        ready = "S.panes[1]?.boardData && S.planLens.loaded && S.studentGroups.held"
        page, _sent, errors = self._load(
            language, theme, WIDTHS[0], 900, font=f"{font};{PRETEND}", ready=ready
        )
        return page, errors

    def _found(self, page, look: str):
        """What `look` finds on each screen, by the name of the screen."""
        page.evaluate("window.SEEN = new Map()")
        for name, script in SCREENS.items():
            page.evaluate(f"async () => {{ await fresh(); {script}; await rested(); }}")
            if found := page.evaluate(look, name):
                yield name, found

    def test_nothing_overlaps_or_is_cut(self) -> None:
        problems: dict[str, list[str]] = {}
        for language, theme, font in LOOKS:
            letters = "wide" if font else "own"
            page, errors = self._open(language, theme, font)
            for width in WIDTHS:
                page.set_viewport_size({"width": width, "height": 900})
                for name, found in self._found(page, FAULTS):
                    problems[f"{name}, {language} {theme} {width}, {letters} letters"] = found
            self.assertEqual(errors, [], f"{language} {theme}, {letters} letters")
            page.context.close()
        self.assertEqual(problems, {})

    def test_the_words_of_a_sign_stand_above_the_window_it_is_in(self) -> None:
        for language, theme in (("en", "light"), ("ar", "dark")):
            page, errors = self._open(language, theme, WIDE_FONT)
            page.evaluate("async () => { await fresh(); press('#twsGenerate'); await rested(); }")
            tick, sign = page.locator("#twsGenAvoidLate"), page.locator("#twsModal .ux-info")
            sign.click()
            self.assertFalse(tick.is_checked(), "the sign is no part of the tick's name")
            is_open = "document.getElementById('twsModal').classList.contains('open')"
            self.assertEqual([*ask_the_sign(page, sign, tick, is_open), *errors], [], language)
            page.context.close()

    def test_a_long_name_in_the_title_is_cut_at_its_end_also_in_arabic(self) -> None:
        # What a list shows cannot be measured from outside it. Wide letters and then dots: where
        # the ink is, there the name begins.
        page, _errors = self._open("ar", "light", "")
        title = page.locator("#twsScenario")
        for name, begins_right in (
            ("W" * 8 + "." * 300, False),
            # With words of both languages it is read as the page is.
            ("W" * 8 + " \u0627" + "." * 300, True),
        ):
            page.evaluate("(name) => { S.scenarios[0].name = name; nameSplitScenario(); }", name)
            with Image.open(io.BytesIO(title.screenshot())) as picture:
                grey = ImageOps.invert(picture.convert("L"))
            # The arrow stands at the left.
            text = grey.crop((24, 0, grey.width, grey.height))
            middle = text.width // 2
            left, right = (
                sum(ImageStat.Stat(text.crop(box)).sum)
                for box in ((0, 0, middle, text.height), (middle, 0, text.width, text.height))
            )
            begins, ends = (right, left) if begins_right else (left, right)
            self.assertGreater(begins, 2 * ends, name[:12])
        # Its state and its term stand beside it on the same line, also where two boards just fit.
        for width in (WIDTHS[0], 1101):
            page.set_viewport_size({"width": width, "height": 900})
            long, state, term = (
                page.locator(one).bounding_box() for one in ("#twsScenario", "#twsState", "#twsSub")
            )
            self.assertLess(long["x"] - state["x"] - state["width"], 30, width)
            for one in (state, term):
                self.assertLess(long["y"], one["y"], width)
                self.assertLess(one["y"] + one["height"], long["y"] + long["height"], width)

    def test_arabic_words_are_in_naskh(self) -> None:
        page, _errors = self._open("ar", "light", "")
        self.assertEqual(dict(self._found(page, NOT_NASKH)), {})

    def test_every_word_can_be_read(self) -> None:
        pale: dict[str, list[str]] = {}
        for theme in ("light", "dark"):
            page, _errors = self._open("en", theme, "")
            pale |= {f"{name}, {theme}": found for name, found in self._found(page, PALE)}
            page.context.close()
        self.assertEqual(pale, {})

    def test_a_window_too_narrow_for_two_boards_leads_to_the_workspace(self) -> None:
        for language in ("en", "ar"):
            page, errors = self._open(language, "light", WIDE_FONT)
            one = page.locator("#twsNarrowOne")
            page.set_viewport_size({"width": 1101, "height": 900})
            self.assertFalse(one.is_visible(), "two boards still fit")
            for width in (1100, 820, 390, 320):
                page.set_viewport_size({"width": width, "height": 800})
                self.assertEqual(page.evaluate(NARROW), [], f"{language}, {width} wide")
                self.assertTrue(one.is_visible())
            self.assertEqual(
                one.get_attribute("href"),
                "/timetable-workspace/?scenario=1&board=2",
                "the same board",
            )
            self.assertEqual(errors, [])
            page.context.close()
