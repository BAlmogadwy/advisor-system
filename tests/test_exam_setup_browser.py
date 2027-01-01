"""The exam setup in Chromium (docs/EXAM-TIMETABLE-UI.md, section 12).

The form stands on one side and what a Build would make of it on the other, with
Build itself at that panel's foot; from 1024 px down they are one column and Build
stays at the window's foot. This lays them out for real, in English and Arabic (which
mirrors them), light and dark, in the design's font and in a wide one (Verdana, as
CI's Linux fonts render): Build is in the window wherever the form is scrolled to and
covers none of it at its end; nothing scrolls the page sideways; a period's time
fields hold their times and the "HH:MM" placeholder, by mouse and by touch; what the
panel says reads at 4.5:1 whether a name is missing, something is wrong or all is
ready; a fact's name leads to the part it comes from and takes the keyboard there; and
a name and a press on Build make the timetable and open it. Courses come from the
export fixture's registrations. Nothing leaves the machine (tests/browser_isolation.py).
"""

from __future__ import annotations

from core.models import ExamTimetableRun
from tests.exam_page_browser_case import (
    FADED,
    LABEL,
    ExamPageBrowserCase,
    expect,
    playwright_api,
)
from tests.test_design_contrast_browser import MEASURE
from tests.test_timetable_request_browser import SMALL_TARGETS

#: The 4.5:1 text contrast WCAG asks of running text.
READABLE = 4.5
#: The panel beside the form, in px.
PANEL_WIDTH = 340
#: Windows checked for sideways scrolling: each side of every breakpoint.
SIDEWAYS_WIDTHS = (1440, 1280, 1100, 1025, 1024, 900, 820, 769, 768, 600, 480, 390, 360, 320)

#: The form, the panel, Build and the parts, against the window.
LAYOUT = """() => {
  const rect = node => { const r = node.getBoundingClientRect(); return { left: r.left, right: r.right, top: r.top, bottom: r.bottom, width: r.width }; };
  const form = document.querySelector('.et-setup-form'), panel = document.getElementById('examBuildPanel');
  const main = document.getElementById('main-content'), build = document.getElementById('buildBtn');
  const b = rect(build), hit = document.elementFromPoint((b.left + b.right) / 2, (b.top + b.bottom) / 2);
  const parts = [...form.querySelectorAll('.et-part')].filter(part => part.getClientRects().length);
  return {
    rtl: getComputedStyle(form).direction === 'rtl', form: rect(form), panel: rect(panel), build: b,
    foot: rect(panel.querySelector('.pane-foot')), facts: rect(panel.querySelector('.facts')), last: rect(parts.at(-1)),
    buildSeen: b.top >= 0 && b.bottom <= innerHeight && Boolean(hit && build.contains(hit)),
    formScrolls: getComputedStyle(form).overflowY === 'auto', pageScrolls: main.scrollHeight - main.clientHeight, height: innerHeight,
  };
}"""
#: Everything of the setup that scrolls, at its end (or, `false`, at its start).
SCROLL = """end => {
  for (const node of [document.getElementById('main-content'), document.querySelector('.et-setup-form'), document.getElementById('examBuildPanel')])
    node.scrollTop = end ? 999999 : 0;
}"""
#: What scrolls sideways, and every box in the setup that lies outside it:
#: only boxes drawn (a closed <details> draws nothing but its summary), as cut
#: by the boxes between it and the setup that clip it.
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
#: The periods: each row's box and its buttons, and for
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
    row: rect(row), buttons: [...row.querySelectorAll('button')].map(rect),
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
#: Every text of the panel that is shown, with its contrast.
CONTRAST = (
    "() => {"
    + MEASURE
    + """
return [...document.querySelectorAll('#examBuildPanel *, .et-part-name, .et-part-says, .et-field-error')]
  .filter(node => shown(node) && ownText(node) && !node.closest('.visually-hidden, .ux-info, :disabled')).map(node => [label(node), contrastOf(node)]);
}"""
)
#: Where the keyboard is, and whether that is in the window and not under anything.
AT = """() => {
  const node = document.activeElement, r = node.getBoundingClientRect();
  const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
  return { part: node.closest('.et-part')?.id ?? null, seen: r.top >= 0 && r.bottom <= innerHeight && Boolean(hit && (node.contains(hit) || hit.contains(node))) };
}"""

#: The page has come to rest: what has the keyboard stands at one place for six frames.
AT_REST = """() => new Promise(done => {
  let was = null, same = 0;
  const look = () => {
    const top = document.activeElement.getBoundingClientRect().top;
    same = top === was ? same + 1 : 0;
    was = top;
    same < 6 ? requestAnimationFrame(look) : done(true);
  };
  look();
})"""


class ExamSetupBrowserTests(ExamPageBrowserCase):
    without_run = True

    def _page(self, language: str, width: int = 1440, **look):
        """A fresh setup with its courses loaded; it still wants a name."""
        page = self.open_page(language, width, **look)
        page.locator("#loadCoursesBtn").click()
        expect(page.locator("#courseList .et-course-option").first).to_be_visible()
        expect(page.locator("#examBuildPanel")).to_have_attribute("data-state", "name")
        page.evaluate(SCROLL, False)
        return page

    def _add_empty_period(self, page) -> None:
        """A fourth period, left empty: its fields show their HH:MM placeholder."""
        page.locator("#etAddPeriod").click()
        expect(page.locator("#etPeriodsRepeater .et-period-row")).to_have_count(4)
        page.evaluate("() => { document.activeElement?.blur(); }")

    def test_from_1025_px_the_form_and_the_panel_stand_side_by_side_and_scroll_alone(self) -> None:
        for language in ("en", "ar"):
            for width, wide_font in ((1440, False), (1100, True), (1025, False)):
                where = f"{language} {width}px"
                page = self._page(language, width, height=800, wide_font=wide_font)
                facts = page.evaluate(LAYOUT)
                self.assertAlmostEqual(facts["panel"]["width"], PANEL_WIDTH, delta=1, msg=where)
                near, far = ("panel", "form") if facts["rtl"] else ("form", "panel")
                self.assertLessEqual(facts[near]["right"], facts[far]["left"] + 1, where)
                self.assertTrue(facts["formScrolls"], where)
                self.assertLessEqual(facts["pageScrolls"], 1, f"{where}: {facts}")
                self.assertAlmostEqual(facts["foot"]["bottom"], facts["height"], delta=1, msg=where)
                for end in (False, True):
                    page.evaluate(SCROLL, end)
                    facts = page.evaluate(LAYOUT)
                    self.assertTrue(facts["buildSeen"], f"{where} end={end}: {facts}")
                self.assertLessEqual(facts["last"]["bottom"], facts["height"] + 1, where)
                self.assertLessEqual(facts["facts"]["bottom"], facts["foot"]["top"] + 1, where)
                page.context.close()

    def test_under_1025_px_they_are_one_column_and_build_stays_at_the_windows_foot(self) -> None:
        for language in ("en", "ar"):
            for width, height in ((1024, 760), (820, 1000), (390, 844), (320, 640)):
                where = f"{language} {width}x{height}"
                page = self._page(language, width, height=height, touch=width < 1000)
                facts = page.evaluate(LAYOUT)
                self.assertGreater(facts["pageScrolls"], 50, where)
                self.assertTrue(facts["buildSeen"], f"{where}: {facts}")
                self.assertAlmostEqual(facts["foot"]["bottom"], height, delta=1, msg=where)
                # At its end the last fact is above the foot, and the form above the facts.
                page.evaluate(SCROLL, True)
                facts = page.evaluate(LAYOUT)
                self.assertTrue(facts["buildSeen"], f"{where}, at its end: {facts}")
                self.assertLessEqual(facts["facts"]["bottom"], facts["foot"]["top"] + 1, where)
                self.assertLessEqual(facts["last"]["bottom"], facts["facts"]["top"], where)
                self.assertAlmostEqual(
                    facts["foot"]["width"], facts["form"]["width"], delta=1, msg=where
                )
                page.context.close()

    def test_nothing_scrolls_sideways_at_any_width_in_either_font(self) -> None:
        for language in ("en", "ar"):
            for wide_font in (False, True):
                page = self._page(language, wide_font=wide_font)
                for width in SIDEWAYS_WIDTHS:
                    page.set_viewport_size({"width": width, "height": 900})
                    page.evaluate(SCROLL, False)
                    facts = page.evaluate(SIDEWAYS)
                    where = f"{language} {width}px{' Verdana' * wide_font}: {facts}"
                    self.assertEqual(facts["outside"], [], where)
                    for part in ("page", "main", "setup"):
                        self.assertLessEqual(facts[part], 0, where)
                page.context.close()

    def test_the_period_fields_hold_their_times_and_the_placeholder(self) -> None:
        for language in ("en", "ar"):
            for width, touch in (
                (1440, False),
                (1025, False),
                (820, True),
                (390, True),
                (320, True),
            ):
                for wide_font in (False, True):
                    where = f"{language} {width}px{' touch' * touch}{' Verdana' * wide_font}"
                    page = self._page(language, width, touch=touch, wide_font=wide_font)
                    self._add_empty_period(page)
                    facts = page.evaluate(PERIODS)
                    self.assertEqual(facts["coarse"], touch, where)
                    self.assertEqual(len(facts["rows"]), 4, where)
                    texts = [field["text"] for row in facts["rows"] for field in row["fields"]]
                    self.assertEqual(texts[-2:], ["HH:MM", "HH:MM"], where)
                    for row in facts["rows"]:
                        self.assertGreaterEqual(row["row"]["left"], -0.5, where)
                        self.assertLessEqual(
                            row["row"]["right"], facts["repeater"]["right"] + 1, where
                        )
                        for field in row["fields"]:
                            # Its text fits its room, and Chromium does not scroll it.
                            self.assertGreaterEqual(
                                field["room"], field["needs"], f"{where}: {field}"
                            )
                            self.assertLessEqual(field["cut"], 0, f"{where}: {field}")
                    page.context.close()

    def test_on_a_phone_everything_in_the_setup_takes_a_finger(self) -> None:
        for language in ("en", "ar"):
            for width in (390, 320):
                page = self._page(language, width, height=800, touch=True)
                self._add_empty_period(page)
                self.assertEqual(
                    page.evaluate(SMALL_TARGETS, "#examSettingsControls"), [], language
                )
                page.context.close()

    def test_what_the_panel_says_reads_at_4_5_to_1_in_each_state(self) -> None:
        for language, theme in (("en", "light"), ("ar", "dark"), ("en", "dark"), ("ar", "light")):
            for width in (1440, 390):
                page = self._page(language, width, theme=theme, touch=width < 600)
                panel = page.locator("#examBuildPanel")
                for state in ("name", "check", "ready"):
                    if state == "check":  # No exam days: a problem to show, and where it is.
                        page.locator("#etLabel").fill(LABEL)
                        page.locator("#etNumDays").fill("0")
                        expect(page.locator("#examConfigSection .et-part-warn")).to_be_visible()
                    elif state == "ready":
                        page.locator("#etNumDays").fill("15")
                    where = f"{language} {theme} {width}px {state}"
                    expect(panel).to_have_attribute("data-state", state)
                    expect(page.locator("#examBuildProblem")).to_be_visible(
                        visible=state == "check"
                    )
                    page.evaluate(FADED)
                    measured = page.evaluate(CONTRAST)
                    self.assertGreater(len(measured), 20, where)
                    low = [one for one in measured if one[1] is None or one[1] < READABLE]
                    self.assertEqual(low, [], where)
                page.context.close()

    def test_a_facts_name_leads_to_its_part_and_takes_the_keyboard(self) -> None:
        for language in ("en", "ar"):
            for width, height in ((1440, 800), (820, 1000), (390, 844)):
                page = self._page(language, width, height=height, touch=width < 1000)
                links = page.locator("#examBuildPanel .facts a:visible")
                self.assertGreaterEqual(links.count(), 7, language)
                for index in range(links.count()):
                    link = links.nth(index)
                    part = link.get_attribute("href").removeprefix("#")
                    where = f"{language} {width}px {part}"
                    link.click()
                    page.wait_for_function(
                        "part => document.activeElement.closest('.et-part')?.id === part", arg=part
                    )
                    # Smooth or not, it ends in the window, clear of the page's head and foot.
                    # Two names lead to one part: Chrome takes a second glide to a place for the
                    # one that still runs, so the next name is pressed when the page is at rest.
                    try:
                        page.wait_for_function(f"() => ({AT})().seen", timeout=3000)
                    except playwright_api.TimeoutError:
                        pass
                    page.evaluate(AT_REST)
                    self.assertEqual(page.evaluate(AT), {"part": part, "seen": True}, where)
                page.context.close()

    def test_a_name_and_build_make_the_timetable_and_open_it(self) -> None:
        for language, width in (("en", 1440), ("ar", 390)):
            page = self._page(language, width, height=844, touch=width < 600)
            # Without a name Build is not refused silently: the name is asked for, and has the keyboard.
            page.locator("#buildBtn").click()
            expect(page.locator("#etLabel")).to_be_focused()
            self.assertEqual(
                ExamTimetableRun.objects.filter(label=f"{LABEL} {language}").count(), 0
            )
            page.locator("#etLabel").fill(f"{LABEL} {language}")
            expect(page.locator("#examBuildPanel")).to_have_attribute("data-state", "ready")
            page.locator("#buildBtn").click()
            expect(page.locator("#examRunTitle")).to_contain_text(
                f"{LABEL} {language}", timeout=60_000
            )
            expect(page.locator("#schedGrid .et-course").first).to_be_visible()
            expect(page.locator("#examSettingsControls")).to_be_hidden()
            page.context.close()
