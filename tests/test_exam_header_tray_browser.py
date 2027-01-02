"""The bar of an open exam timetable in Chromium (docs/EXAM-TIMETABLE-UI.md, section 10).

What the bar, its menus and its panels say and do is the jsdom suite's
(tests/frontend/exam-header-tray.test.cjs); this lays them out for real, from
1440 to 320 px, in English and Arabic, in the design's font and in a wide one
(Verdana, as CI's Linux fonts render). The name, what is not saved, and the
actions keep apart; a phone has Save beside the name and the other actions
under it. The menus and the panels open inside the window, over what is under
them, and Escape closes them and gives the keyboard back. A long list of saved
timetables scrolls by itself and leaves the way to a new one in view. What is
not saved stays said while the board scrolls, Save is the one filled button,
and what the keyboard brings into view stops clear of the days of its week,
which stay above it, and of the board's end. What waits says why in text that
reads at 4.5:1, light and dark.
"""

from __future__ import annotations

from core.services.academic_settings import save_defaults
from tests.exam_page_browser_case import DAYS, LABEL, P1, P2, ExamPageBrowserCase, expect
from tests.exam_source_factory import EXAM_TERM
from tests.live_server_idle import live_server_paused
from tests.sight_support import HANGS
from tests.test_design_contrast_browser import MEASURE

#: The bar: everything in it that is pressed, and the name. What is outside the bar or the window,
#: what lies on something else, what broke over two lines, and the heights.
BAR = """() => {
  const box = node => node.getBoundingClientRect();
  const bar = document.querySelector('.page-header');
  const name = bar.querySelector('.page-header-module');
  const controls = [...bar.querySelectorAll('button, summary, a[href]')]
    .filter(node => node.checkVisibility({ checkVisibilityCSS: true }) && box(node).width > 1
      && !node.closest('.et-pop-panel, .ux-menu, .page-header-module'));
  const said = node => node.id || node.className;
  const meet = (a, b) => { const x = box(a), y = box(b);
    return Math.min(x.right, y.right) - Math.max(x.left, y.left) > 1 && Math.min(x.bottom, y.bottom) - Math.max(x.top, y.top) > 1; };
  const wraps = node => { const range = document.createRange(); range.selectNodeContents(node);
    const lines = [...range.getClientRects()].filter(line => line.width > 1 && line.height > 8);
    return lines.some(line => line.top > lines[0].bottom - 2); };
  const all = [name, ...controls];
  const frame = box(bar), save = box(document.getElementById('saveLoadedBtn')), title = box(name);
  return {
    controls: controls.map(said),
    overlap: all.flatMap((a, i) => all.slice(i + 1).filter(b => meet(a, b)).map(b => `${said(a)} / ${said(b)}`)),
    outside: all.filter(node => { const one = box(node);
      return one.left < -1 || one.right > innerWidth + 1 || one.top < frame.top - 1 || one.bottom > frame.bottom + 1; }).map(said),
    wrapped: controls.filter(wraps).map(said),
    heights: controls.map(node => [said(node), Math.round(box(node).height)]),
    nameCut: [name, document.getElementById('examRunTitle')]
      .some(node => node.scrollWidth > node.clientWidth + 1 || node.scrollHeight > node.clientHeight + 1),
    saveBesideName: Math.min(save.bottom, title.bottom) - Math.max(save.top, title.top) > title.height / 2,
    actionsUnderName: box(document.getElementById('examExportBtn')).top >= title.bottom - 1,
    page: document.documentElement.scrollWidth - innerWidth,
  };
}"""
#: A name longer than any bar, in the language that the page is not in.
LONG_NAMES = {
    "en": "الاختبارات النهائية لكلية علوم وهندسة الحاسب الآلي في الفصل الأول" * 3,
    "ar": "Final examinations of the college in the first term " * 3 + "again",
}
#: Whether the first letter of a name is seen, and whether the last one is.
ENDS = """node => {
  const box = node.getBoundingClientRect(), text = document.createTreeWalker(node, NodeFilter.SHOW_TEXT).nextNode();
  return [0, text.length - 1].map(at => {
    const range = document.createRange();
    range.setStart(text, at);
    range.setEnd(text, at + 1);
    const letter = range.getBoundingClientRect();
    return letter.left >= box.left - 1 && letter.right <= box.right + 1
      && letter.top >= box.top - 1 && letter.bottom <= box.bottom + 1;
  });
}"""
#: The terms named in the bar that are seen, and what of the bar lies on them.
TERM = """node => {
  const box = one => one.getBoundingClientRect(), own = box(node);
  return { said: [...node.querySelectorAll('bdi')].filter(one => !one.closest('.et-term-running') || box(one.closest('.et-term-running')).width > 1).map(one => one.textContent),
    over: [...document.querySelectorAll('.page-header-module, .page-header summary, .page-header button')]
      .filter(one => one.checkVisibility({ checkVisibilityCSS: true }) && !one.closest('.et-pop-panel, .ux-menu'))
      .filter(one => { const its = box(one); return Math.min(its.right, own.right) - Math.max(its.left, own.left) > 1
        && Math.min(its.bottom, own.bottom) - Math.max(its.top, own.top) > 1; }).map(one => one.id || one.className) };
}"""
#: An open menu or panel against the window and what opened it, and whether it is on top at its
#: first line and its last.
OPENED = """([selector, opener]) => {
  const panel = document.querySelector(selector), box = panel.getBoundingClientRect();
  const from = document.querySelector(opener).getBoundingClientRect();
  const on = y => { const hit = document.elementFromPoint(box.left + box.width / 2, y); return Boolean(hit && panel.contains(hit)); };
  return { shown: box.width > 0 && box.height > 0, left: box.left, right: box.right, top: box.top, bottom: box.bottom,
    openerBottom: from.bottom, width: innerWidth, height: innerHeight,
    onTop: on(box.top + Math.min(box.height / 2, 24)) && on(box.bottom - Math.min(box.height / 2, 8)),
    sideways: panel.scrollWidth - panel.clientWidth };
}"""
#: The menus and the panels of the bar and of the lines under it: each with what opens it.
OPENERS = [
    ("#examExportMenu", "#examExportBtn"),
    ("#examImproveMenu", "#examImproveBtn"),
    (".et-switcher-panel", "#examHistorySummary"),
    (".et-changes-panel", "#examChangesSummary"),
    (".et-summary-panel", "#examSummaryDetails > summary"),
    (".et-help-panel", "#examEditingHelpDetails > summary"),
]
#: The list of saved timetables in its panel: what scrolls, and where the way to a new one is.
SWITCHER = """() => {
  const box = node => node.getBoundingClientRect();
  const panel = document.querySelector('.et-switcher-panel'), list = document.getElementById('historyList');
  return { listScrolls: list.scrollHeight - list.clientHeight, panelScrolls: panel.scrollHeight - panel.clientHeight,
    list: box(list).height, newBottom: box(panel.querySelector('.et-pop-foot a')).bottom,
    panelBottom: box(panel).bottom, height: innerHeight };
}"""
#: Scrolls what the board scrolls in to its end; what of the bar is then in the window, and which
#: buttons of the page are filled.
AT_THE_END = """() => {
  const { scroller } = examWorkspaceViewport(document.getElementById('schedGrid'));
  scroller.scrollTop = scroller.scrollHeight;
  const inView = id => { const one = document.getElementById(id).getBoundingClientRect(); return one.width > 0 && one.top >= 0 && one.bottom <= innerHeight; };
  return { scrolled: scroller.scrollTop, title: inView('examTrayTitle'), save: inView('saveLoadedBtn'),
    filled: [...document.querySelectorAll('main .btn-primary')].filter(node => node.checkVisibility({ checkVisibilityCSS: true })).map(node => node.id) };
}"""
#: Scrolls the board so that an exam of it ends 10 px under its first line (at the foot: begins
#: 10 px over its last), and gives the keyboard, without a scroll, to what Tab reaches just after
#: that exam's button (before it). Shift+Tab (Tab) then brings the exam into view.
OUT_OF_SIGHT = """atFoot => {
  const grid = document.getElementById('schedGrid');
  const { scroller } = examWorkspaceViewport(grid);
  const stops = [...grid.querySelectorAll('button, a[href], [tabindex]')].filter(node => node.tabIndex >= 0 && node.getClientRects().length);
  const exams = stops.filter(node => node.matches('[data-exam-details]'));
  const exam = atFoot ? exams.at(-1) : exams[1];
  const pane = scroller.getBoundingClientRect(), at = exam.getBoundingClientRect();
  const before = scroller.scrollTop;
  scroller.scrollTop += atFoot ? at.top - Math.min(innerHeight, pane.bottom) + 10 : at.bottom - Math.max(0, pane.top) - 10;
  stops[stops.indexOf(exam) + (atFoot ? -1 : 1)].focus({ preventScroll: true });
  return { course: exam.closest('.et-course').dataset.course, scrolled: scroller.scrollTop, before };
}"""
#: The exam that has the keyboard, against the days of its week (they stay at the top of the board)
#: and the board's end; and whether nothing lies over its middle.
IN_SIGHT = """() => {
  const card = document.activeElement.closest('.et-course');
  if (!card) return { course: null, focused: document.activeElement.outerHTML.slice(0, 120) };
  const box = card.getBoundingClientRect();
  const { scroller } = examWorkspaceViewport(document.getElementById('schedGrid'));
  const head = card.closest('table').querySelector('thead th:nth-child(2)').getBoundingClientRect();
  const hit = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2);
  return { course: card.dataset.course, top: box.top, bottom: box.bottom, head: head.bottom,
    end: Math.min(innerHeight, scroller.getBoundingClientRect().bottom), onTop: Boolean(hit && card.contains(hit)) };
}"""
#: The words of the bar while a move is unsaved, each kind with how many of it there are (None: at
#: least one): the exports wait, and say why under their muted names.
TEXTS = {
    "#examRunTitle": 1,
    "#examTrayTitle": 1,
    "#examExportMenu [data-menu-reason]": 3,
    ".et-changes-panel .et-change-item *": None,
    "#examQuickMetrics *": None,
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


class ExamHeaderTrayBrowserTests(ExamPageBrowserCase):
    def _move_one(self, page) -> None:
        self.move_through_the_panel(page, "MATH101", DAYS[-1], P1)

    def _parts_keep_apart(self, page, where: str, *, two_lines: bool, wide_font=False) -> dict:
        """Nothing in the bar lies on something else, leaves it, breaks over two lines or is cut."""
        facts = page.evaluate(BAR)
        for control in ("examHistorySummary", "examImproveBtn", "examExportBtn", "saveLoadedBtn"):
            self.assertIn(control, facts["controls"], where)
        self.assertEqual(facts["overlap"], [], where)
        self.assertEqual(facts["outside"], [], where)
        self.assertEqual(facts["wrapped"], [], where)
        self.assertLessEqual(facts["page"], 0, f"{where}: scrolls sideways")
        if not wide_font:
            self.assertFalse(facts["nameCut"], f"{where}: the name is cut")
        self.assertEqual(facts["actionsUnderName"], two_lines, f"{where}: {facts}")
        if two_lines:
            self.assertTrue(facts["saveBesideName"], f"{where}: {facts}")
        # A bar of two lines leaves the window with the page, one of a single line stays in it.
        stays = page.locator(".page-header").evaluate("bar => getComputedStyle(bar).position")
        self.assertEqual(stays, "relative" if two_lines else "sticky", where)
        return facts

    def test_the_bar_keeps_its_parts_apart_at_every_width(self) -> None:
        for language in ("en", "ar"):
            for wide_font in (False, True):
                for width in (1440, 1100, 940, 820, 390, 320):
                    page = self.open_page(language, width, wide_font=wide_font)
                    for unsaved in (False, True):
                        where = (
                            f"{language} {width}px{' Verdana' * wide_font}{' unsaved' * unsaved}"
                        )
                        if unsaved:
                            self._move_one(page)
                        facts = self._parts_keep_apart(
                            page, where, two_lines=width <= 912, wide_font=wide_font
                        )
                        self.assertEqual("examChangesSummary" in facts["controls"], unsaved, where)
                        # With a mouse 32 px (28 the quiet ones), 44 px for a finger.
                        least = 44 if width <= 768 else 28
                        low = [one for one in facts["heights"] if one[1] < least]
                        self.assertEqual(low, [], where)
                    page.context.close()

    def test_beside_the_whole_menu_the_bar_folds_sooner(self) -> None:
        # The menu beside the page takes some 200 px more once its reader has opened it.
        for language in ("en", "ar"):
            for width in (1280, 1024, 820):
                page = self.open_page(language, width, whole_menu=True)
                self._move_one(page)
                self._parts_keep_apart(page, f"{language} {width}px", two_lines=width <= 1024)
                page.context.close()

    def test_a_timetable_of_another_term_names_both_terms_and_keeps_its_own_name(self) -> None:
        with live_server_paused(self.server_thread):
            save_defaults(1448, 2, 1448, 2)
        for language in ("en", "ar"):
            for width in (1440, 1100, 940, 820, 390, 320):
                where = f"{language} {width}px"
                page = self.open_page(language, width)
                self._move_one(page)
                expect(page.locator("#examRunTerm")).to_be_visible()
                self._parts_keep_apart(page, where, two_lines=width <= 912)
                # Its own term always; the running one too, but where the line has no room for it.
                term = page.locator("#examRunTerm").evaluate(TERM)
                self.assertEqual(term["said"], ["1448/1"] + ["1448/2"] * (width != 940), where)
                self.assertEqual(term["over"], [], f"{where}: {term}")
                page.context.close()

    def test_the_menus_and_panels_open_in_the_window_and_give_the_keyboard_back(self) -> None:
        for language in ("en", "ar"):
            for width, height in ((1440, 900), (1100, 700), (390, 740), (320, 640)):
                page = self.open_page(language, width, height=height)
                self._move_one(page)
                for panel, opener in OPENERS:
                    where = f"{language} {width}x{height} {panel}"
                    page.locator(opener).click()
                    expect(page.locator(panel)).to_be_visible()
                    if panel.startswith(".et-"):  # Given the room there is, once it is open.
                        page.wait_for_function(
                            "panel => document.querySelector(panel).style.cssText", arg=panel
                        )
                    facts = page.evaluate(OPENED, [panel, opener])
                    self.assertTrue(facts["shown"], where)
                    self.assertGreaterEqual(facts["left"], 0, f"{where}: {facts}")
                    self.assertLessEqual(facts["right"], facts["width"], f"{where}: {facts}")
                    self.assertGreaterEqual(
                        facts["top"], facts["openerBottom"] - 1, f"{where}: {facts}"
                    )
                    self.assertLessEqual(facts["bottom"], facts["height"], f"{where}: {facts}")
                    self.assertLessEqual(facts["sideways"], 0, f"{where}: {facts}")
                    self.assertTrue(facts["onTop"], f"{where}: something covers it: {facts}")
                    page.keyboard.press("Escape")
                    expect(page.locator(panel)).to_be_hidden()
                    expect(page.locator(opener)).to_be_focused()
                # The arrows walk a menu (Department files cannot be used before Save, and is stepped
                # over), Tab leaves it closed, and a press beside an open panel closes it.
                page.locator("#examExportBtn").focus()
                page.keyboard.press("ArrowDown")
                expect(page.locator("#exportXlsx")).to_be_focused()
                page.keyboard.press("ArrowDown")
                expect(page.locator("#examStudentDataBtn")).to_be_focused()
                page.keyboard.press("Tab")
                expect(page.locator("#examExportMenu")).to_be_hidden()
                page.locator("#examHistorySummary").click()
                expect(page.locator(".et-switcher-panel")).to_be_visible()
                page.locator("#examExportBtn").click()
                expect(page.locator(".et-switcher-panel")).to_be_hidden()
                expect(page.locator("#examExportMenu")).to_be_visible()
                page.context.close()

    def _list_of(self, page, rows: int, **changes) -> None:
        """Answers the list of saved timetables with the one there is, `rows` times."""

        def answer(route) -> None:
            got = route.fetch()
            data = got.json()
            data["runs"] = [{**data["runs"][0], **changes} for _ in range(rows)]
            route.fulfill(response=got, json=data)

        page.route("**/ops/exam-timetable/list/*", answer)
        page.evaluate("loadHistory(1)")
        expect(page.locator("#historyList .et-history-item")).to_have_count(rows)

    def test_a_long_list_of_saved_timetables_scrolls_by_itself_over_the_way_to_a_new_one(
        self,
    ) -> None:
        for language in ("en", "ar"):
            for width, height in ((1280, 520), (390, 560)):
                where = f"{language} {width}x{height}"
                page = self.open_page(language, width, height=height)
                self._list_of(page, 10)
                page.locator("#examHistorySummary").click()
                expect(page.locator(".et-switcher-panel")).to_be_visible()
                facts = page.evaluate(SWITCHER)
                self.assertGreater(facts["listScrolls"], 20, f"{where}: {facts}")
                self.assertGreater(facts["list"], 180, f"{where}: {facts}")
                self.assertLessEqual(facts["panelScrolls"], 1, f"{where}: {facts}")
                self.assertLessEqual(facts["newBottom"], facts["panelBottom"], f"{where}: {facts}")
                self.assertLessEqual(facts["panelBottom"], facts["height"], f"{where}: {facts}")
                page.context.close()

    def test_a_long_name_is_cut_at_its_end_in_the_bar_and_stands_whole_in_the_list(self) -> None:
        for language, name in LONG_NAMES.items():
            for width in (1440, 1100, 390):
                where = f"{language} {width}px"
                page = self.open_page(language, width)
                title = page.locator("#examRunTitle")
                title.evaluate("(node, name) => { node.textContent = name; }", name)
                self.assertEqual(title.evaluate(ENDS), [True, False], where)
                self._list_of(page, 1, label=name)
                page.locator("#examHistorySummary").click()
                listed = page.locator("#historyList .et-run-info strong")
                expect(listed).to_have_text(name)
                expect(listed).to_be_visible()
                self.assertEqual(listed.evaluate(ENDS), [True, True], where)
                page.context.close()

    def test_the_dots_under_the_last_letter_of_an_arabic_name_are_not_cut(self) -> None:
        for language in ("en", "ar"):
            for width, lines in ((1440, 1), (390, 2)):
                page = self.open_page(language, width)
                title = page.locator("#examRunTitle")
                for name, shown in (("الاختبار النهائي", 1), (LONG_NAMES["en"], lines)):
                    title.evaluate("(node, name) => { node.textContent = name; }", name)
                    where = f"{language} {width}px, {shown} lines"
                    [facts] = page.evaluate(HANGS, "#examRunTitle")
                    self.assertEqual(facts["lines"], shown, where)
                    for side in ("under", "over", "next"):
                        self.assertLessEqual(facts[side], 0.3, f"{where}: {facts}")
                page.context.close()

    def test_with_nothing_open_the_name_is_as_high_as_the_link_before_it(self) -> None:
        # Two fixed words. Room for what may hang under a typed name would make the bar of a phone higher.
        self.run_id = None
        for language, width in (("en", 1440), ("en", 390), ("ar", 390)):
            page = self.open_page(language, width)
            expect(page.locator("main")).to_have_attribute("data-run", "none")
            name, link = (
                page.locator(one).evaluate("node => node.getBoundingClientRect().height")
                for one in ("#examRunTitle", ".et-parent")
            )
            self.assertLessEqual(name, link + 0.5, f"{language} {width}px")
            page.context.close()

    def test_a_row_of_the_saved_timetables_keeps_its_date_and_term_inside_on_a_phone(self) -> None:
        for language in ("en", "ar"):
            for width in (390, 320):
                page = self.open_page(language, width, wide_font=True)
                # The longest line there is: a day of another year, and "View only" after the term.
                said = "29 سبتمبر 2026 11:39" if language == "ar" else "29 September 2026 11:39"
                self._list_of(page, 1, can_edit=False, can_delete=False, saved_said=said)
                expect(page.locator("#historyList .et-copy-btn")).to_have_count(0)
                page.locator("#examHistorySummary").click()
                line = page.locator("#historyList .et-run-info small")
                expect(line).to_be_visible()
                expect(line.locator("time")).to_have_text(said)
                expect(line).to_contain_text(str(EXAM_TERM))
                out = line.evaluate(
                    "node => { const line = node.getBoundingClientRect(),"
                    " row = node.parentElement.getBoundingClientRect();"
                    " return Math.max(row.left - line.left, line.right - row.right); }"
                )
                self.assertLessEqual(out, 1, f"{language} {width}px")
                page.context.close()

    def test_what_is_not_saved_stays_in_sight_with_save_while_the_board_scrolls(self) -> None:
        for language in ("en", "ar"):
            page = self.open_page(language, 1440, height=640)
            expect(page.locator("#examChangesTray")).to_be_hidden()
            expect(page.locator("#saveLoadedBtn")).to_be_disabled()
            self._move_one(page)
            expect(page.locator("#checkDraftBtn")).to_be_visible()
            facts = page.evaluate(AT_THE_END)
            self.assertGreater(facts["scrolled"], 20, f"{language}: {facts}")
            self.assertTrue(facts["title"], f"{language}: {facts}")
            self.assertTrue(facts["save"], f"{language}: {facts}")
            self.assertEqual(facts["filled"], ["saveLoadedBtn"], language)
            page.locator("#undoExamBtn").click()
            expect(page.locator("#examChangesTray")).to_be_hidden()
            page.context.close()

    def test_what_the_keyboard_brings_into_view_stops_clear_of_the_days_and_the_end(self) -> None:
        # A browser brings the focus into view the shortest way: without the room kept for them,
        # an exam would stop under the days of its week, which stay at the top of the board, or
        # at the very edge of the board's end (WCAG 2.4.11).
        for language in ("en", "ar"):
            # The board scrolls by itself, then the page as a whole.
            for width, height in ((1440, 640), (820, 480)):
                page = self.open_page(language, width, height=height)
                self.move_through_the_panel(page, "PHYS103 (1)", DAYS[0], P2)
                # The cases behind a figure stand over the board, which is low then.
                page.locator('[data-health="multi-day"]').click()
                expect(page.locator("#kpiDrill")).to_be_visible()
                for at_foot in (False, True):
                    where = f"{language} {width}x{height} {'at the end' if at_foot else 'under the days'}"
                    before = page.evaluate(OUT_OF_SIGHT, at_foot)
                    self.assertNotEqual(before["scrolled"], before["before"], f"{where}: {before}")
                    page.keyboard.press("Tab" if at_foot else "Shift+Tab")
                    facts = page.evaluate(IN_SIGHT)
                    self.assertEqual(facts["course"], before["course"], f"{where}: {facts}")
                    self.assertGreaterEqual(facts["top"], facts["head"] + 1, f"{where}: {facts}")
                    self.assertLessEqual(facts["bottom"], facts["end"] - 2, f"{where}: {facts}")
                    self.assertTrue(facts["onTop"], f"{where}: {facts}")
                page.context.close()

    def test_what_waits_says_why_in_text_that_reads_at_4_5_to_1(self) -> None:
        for theme in ("light", "dark"):
            for language in ("en", "ar"):
                where = f"{language} {theme}"
                page = self.open_page(language, 1440, theme=theme)
                expect(page.locator("#examRunTitle")).to_have_text(LABEL)
                self._move_one(page)
                found: dict = {}
                for opener, shown in (
                    ("#examExportBtn", "#examStudentDataBtn [data-menu-reason]"),
                    ("#examChangesSummary", ".et-change-item"),
                ):
                    page.locator(opener).click()
                    expect(page.locator(shown).first).to_be_visible()
                    for selector, texts in page.evaluate(CONTRAST, list(TEXTS)).items():
                        found[selector] = texts or found.get(selector, [])
                    page.keyboard.press("Escape")
                for selector, count in TEXTS.items():
                    if count is None:
                        self.assertGreater(len(found[selector]), 0, f"{where}: {selector}")
                    else:
                        self.assertEqual(len(found[selector]), count, f"{where}: {selector}")
                    low = [one for one in found[selector] if one[1] is None or one[1] < 4.5]
                    self.assertEqual(low, [], f"{where}: {selector}")
                page.context.close()
