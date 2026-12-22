"""The Graph Twin page in a real browser: its scenario box stays in its field,
clear of the button beside it and inside its panel, however long a scenario's
name is; and the workspace writes its counts in the digits of the rest of the
page on an Arabic (Saudi) computer."""

from __future__ import annotations

from django.contrib.staticfiles.testing import StaticLiveServerTestCase

from tests import one_teacher_support as fx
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
