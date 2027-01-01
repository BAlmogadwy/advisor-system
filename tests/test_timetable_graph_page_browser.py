"""The graph of a timetable in a real browser: the list of timetables stays in its
field however long a name is; nothing on the page is cut, on other text or too small
for a finger, whatever it shows, at six widths; every word can be read, those on the
drawing too, light and dark; the drawing has the room of the window; the panel opens
at what was just done. And the workspace writes its counts in the digits of the rest
of the page on an Arabic (Saudi) computer."""

from __future__ import annotations

from django.contrib.staticfiles.testing import StaticLiveServerTestCase

from core.models import DeliveryBoard
from tests import one_teacher_support as fx
from tests.test_design_contrast_browser import MEASURE
from tests.test_timetable_request_browser import (
    LAYOUT,
    SETTLED,
    SMALL_TARGETS,
    UNREADABLE,
    WIDE_FONTS,
)
from tests.timetable_workspace_browser_support import WorkspaceBrowserMixin

LONG = "A very long scenario name that a department really typed, second draft"
#: The controls of the console: each pair that overlaps, each one outside it.
CONSOLE = """() => {
  const box = node => node.getBoundingClientRect();
  const panel = box(document.querySelector('.tg-console'));
  const all = [...document.querySelectorAll('.tg-console :is(input, select, button)')];
  const over = [];
  all.forEach((one, i) => all.slice(i + 1).forEach(two => {
    const a = box(one), b = box(two);
    const wide = Math.min(a.right, b.right) - Math.max(a.left, b.left);
    const high = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
    if (wide > 1 && high > 1) over.push(`${one.id} over ${two.id} by ${Math.round(wide)}px`);
  }));
  return {
    over,
    outside: all.filter(node => box(node).left < panel.left - 1 || box(node).right > panel.right + 1).map(node => node.id),
    names: [...document.querySelectorAll('#tgScenario option')].map(option => option.textContent.length),
  };
}"""

#: The drawing itself: the library keeps it on the element it draws in.
DRAWING = "document.querySelector('#tgGraphCanvas')?._cyreg?.cy"
WIDTHS = (1440, 1100, 820, 390, 360, 320)

#: Names on the drawing too pale for their box, and whether any was measured.
PALE_NAMES = (
    "() => {"
    + MEASURE
    + f"""
  const named = {DRAWING}.nodes().filter(node => node.data('label'));
  const pale = named.map(node => [node.data('label'), ratio(parse(node.style('color')), parse(node.style('background-color')))]);
  return {{ checked: named.length, pale: pale.filter(([, found]) => found < 4.5).map(([name, found]) => `${{name}}: ${{found.toFixed(2)}}:1`) }};
}}"""
)

#: The room of the drawing, and whether all of the page stands in the window.
ROOM = """() => {
  const stage = document.querySelector('.tg-stage').getBoundingClientRect();
  const foot = document.querySelector('.tg-foot').getBoundingClientRect();
  return { stage: Math.round(stage.height), whole: document.documentElement.scrollHeight <= innerHeight && foot.bottom <= innerHeight + 1 };
}"""


class GraphPageBrowserTests(WorkspaceBrowserMixin, StaticLiveServerTestCase):
    maxDiff = None

    def _open(self, path: str, language: str, width: int, locale: str):
        context = self.browser.new_context(
            locale=locale, viewport={"width": width, "height": 900}, reduced_motion="reduce"
        )
        self.addCleanup(context.close)
        context.add_cookies(
            [
                {"name": name, "value": value, "url": self.live_server_url}
                for name, value in (
                    ("sessionid", self.session),
                    ("advisor_language", language),
                )
            ]
        )
        page = context.new_page()
        page.goto(self.live_server_url + path)
        self.assertEqual(page.evaluate("document.documentElement.lang"), language)
        return page

    def test_a_long_scenario_name_stays_in_its_field(self) -> None:
        named, _board = fx.scenario(LONG, programs=("AI",))
        problems = {}
        for language in ("en", "ar"):
            for width in (1440, 1024, 768, 390):
                page = self._open(
                    f"/timetable-workspace/graph/?scenario={named.id}", language, width, "en-US"
                )
                page.wait_for_function(
                    "name => [...document.querySelectorAll('#tgScenario option')].some(o => o.textContent.includes(name))",
                    arg=LONG,
                )
                facts = page.evaluate(CONSOLE)
                self.assertGreaterEqual(max(facts["names"]), len(LONG))
                if facts["over"] or facts["outside"]:
                    problems[f"{language} {width}"] = (facts["over"], facts["outside"])
                page.context.close()
        self.assertEqual(problems, {})

    def test_the_workspace_counts_are_in_latin_digits_on_an_arabic_computer(self) -> None:
        # Chromium writes ar-SA numbers in Arabic-Indic digits when a script
        # names no locale; the counts below went through one.
        page = self._open(self.path, "ar", 1440, "ar-SA")
        self.assertEqual(page.evaluate("(17).toLocaleString()"), "١٧")
        page.wait_for_function("/[0-9٠-٩]/.test(document.getElementById('twLeft').textContent)")
        page.wait_for_function("document.querySelectorAll('.tw-card').length === 4")
        shown = page.evaluate("document.getElementById('main-content').innerText")
        self.assertRegex(shown, r"[0-9]")
        self.assertNotRegex(shown, r"[٠-٩]")


class GraphScreenTests(WorkspaceBrowserMixin, StaticLiveServerTestCase):
    """What the page shows, measured: a timetable of three classes, two of them at one
    time in one room."""

    maxDiff = None

    def setUp(self) -> None:
        super().setUp()
        key = fx.requirement("AI", "AI333", "Robotics and Intelligent Machines Laboratory")
        fx.budget(self.scenario, key, 1)
        board = DeliveryBoard.objects.get(scenario=self.scenario)
        fx.place(
            board, fx.section(self.scenario, key, "S1"), (("SUN", "09:00", "10:15"),), room="R101"
        )

    def _graph(self, language: str = "en", theme: str = "light", font: str = ""):
        self.path = f"/timetable-workspace/graph/?scenario={self.scenario.pk}"
        page, _sent, errors = self._load(
            language, theme, 1440, 900, font=font, ready=f"{DRAWING}?.nodes().length > 1"
        )
        return page, errors

    def _find(self, page, name: str) -> None:
        page.locator("#tgGraphSearch").fill(name)
        page.locator("#tgGraphSearch").press("Enter")

    def _screens(self, page):
        """What the page can show, one after the other, by name."""
        unfold = "pane => document.querySelectorAll(`${pane} details`).forEach(fold => { fold.open = true; })"
        yield "the tree as it begins"
        page.evaluate(f"{DRAWING}.getElementById('program:AI').emit('tap')")
        yield "a programme"
        self._find(page, "AI111 S1")
        page.locator("[data-tg-placement-slots]").click()
        page.wait_for_selector(".tg-slot")
        yield "a section with its other times"
        for pane, tab in (("#tgPaneContents", "contents"), ("#tgPaneNeo4j", "neo4j")):
            page.locator(f"[data-tg-pane={tab}]").click()
            page.evaluate(unfold, pane)
            yield tab
        page.locator("[data-tg-mode=clashes]").click()
        page.wait_for_function(f"{DRAWING}?.edges('.is-clash').length")
        self._find(page, "AI333 S1")
        page.wait_for_selector("#tgExplorerDetail [data-tg-placement-slots]")
        yield "the clashes, a section chosen"
        self._find(page, "nothing like it")
        yield "nothing found"

    def test_nothing_is_cut_or_on_other_text_and_a_finger_can_hit_every_control(self) -> None:
        problems = {}
        for language in ("en", "ar"):
            for letters, font in (("own", ""), ("wide", WIDE_FONTS)):
                page, errors = self._graph(language, font=font)
                for screen in self._screens(page):
                    for width in WIDTHS:
                        page.set_viewport_size({"width": width, "height": 900})
                        page.wait_for_function(SETTLED, arg=width)
                        found = page.evaluate(LAYOUT, None)
                        self.assertGreater(found["lines"], 20, screen)
                        small = page.evaluate(SMALL_TARGETS, None) if width < 768 else []
                        if found["problems"] or small:
                            where = f"{screen}, {language} {width}, {letters} letters"
                            problems[where] = [*found["problems"], *small]
                self.assertEqual(errors, [], language)
                page.context.close()
        self.assertEqual(problems, {})

    def test_every_word_can_be_read_on_the_page_and_on_the_drawing(self) -> None:
        pale = {}
        for theme in ("light", "dark"):
            page, _errors = self._graph(theme=theme)
            for screen in self._screens(page):
                words, names = page.evaluate(UNREADABLE), page.evaluate(PALE_NAMES)
                self.assertGreater(min(words["checked"], names["checked"]), 1, screen)
                if found := [*words["weak"], *names["pale"]]:
                    pale[f"{screen}, {theme}"] = found
            page.context.close()
        self.assertEqual(pale, {})

    def test_the_drawing_follows_the_theme_while_it_stands(self) -> None:
        page, errors = self._graph()
        before = page.evaluate(f"{DRAWING}.nodes()[0].style('color')")
        page.evaluate("document.documentElement.setAttribute('data-theme', 'dark')")
        page.wait_for_function(f"was => {DRAWING}.nodes()[0].style('color') !== was", arg=before)
        self.assertEqual(page.evaluate(PALE_NAMES)["pale"], [])
        self.assertEqual(errors, [])

    def test_the_drawing_has_the_room_of_the_window(self) -> None:
        page, _errors = self._graph()
        for width, height, room, whole in (
            (1440, 900, 600, True),
            (1100, 700, 380, True),
            (1280, 585, 300, False),
        ):
            page.set_viewport_size({"width": width, "height": height})
            page.wait_for_function(SETTLED, arg=width)
            found = page.evaluate(ROOM)
            self.assertGreaterEqual(found["stage"], room, (width, height))
            self.assertEqual(found["whole"], whole, (width, height))

    def test_the_panel_opens_at_what_was_done(self) -> None:
        page, errors = self._graph()
        why = "Set NEO4J_PASSWORD to enable graph sync."
        refusal = {"ok": False, "error": {"code": "GRAPH_SYNC_ERROR", "message": why}}
        page.route("**/sync/", lambda route: route.fulfill(status=503, json=refusal))
        panes = {
            "contents": "#tgPaneContents",
            "selection": "#tgExplorerDetail",
            "neo4j": "#tgPaneNeo4j",
        }

        def is_open(name: str) -> None:
            page.wait_for_selector(f"[data-tg-pane={name}][aria-selected=true]")
            shown = [one for one, pane in panes.items() if page.locator(pane).is_visible()]
            self.assertEqual(shown, [name])

        is_open("contents")
        page.evaluate(f"{DRAWING}.getElementById('program:AI').emit('tap')")
        is_open("selection")
        self.assertEqual(page.locator("#tgExplorerDetail h4").inner_text(), "AI")
        page.locator("[data-tg-pane=selection]").press("ArrowLeft")
        page.keyboard.press("Enter")
        is_open("contents")
        page.locator("#tgSync").click()
        is_open("neo4j")
        page.wait_for_function(
            "document.getElementById('tgScenarioStatus').textContent === 'Sync blocked'"
        )
        self.assertIn(why, page.locator("#tgPaneNeo4j").inner_text())
        self.assertEqual(errors, [])
