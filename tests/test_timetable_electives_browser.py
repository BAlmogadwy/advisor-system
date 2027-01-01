"""The window "Elective courses" in a real browser, on both timetable pages
(static/js/timetable-electives.js).

The plan of AI has two electives. In 1448/2 the men have AI463 for the first one, the
women have nothing; fourteen more courses fit, one with a name as long as names are here.

* The window reads and fits, in both languages and themes, in the wide font, on a short
  screen and on a phone: as it opens, with the courses to add, when it is left with changes
  and when a save is refused. No line cut, nothing beside the screen, its buttons in sight.
* From the keyboard: a course for the women is added from the menu on, and saved. The men's
  list stays as it was.
* Escape pressed again and again (a browser may close a window at the second) never loses a
  change.
* On the split view, a list that somebody else has changed meanwhile is shown before it is
  saved, and then has the changes of both.
"""

from __future__ import annotations

import os

os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "1")

import pytest
from django.contrib.staticfiles.testing import StaticLiveServerTestCase

from core.models import ElectiveCourse, ProgrammeRequirement
from core.services.term_electives import offered
from tests.electives_support import map_elective, save_electives
from tests.live_server_idle import live_server_paused
from tests.test_timetable_workspace_frame_browser import CONTRAST
from tests.timetable_workspace_browser_support import WorkspaceBrowserMixin

pytest.importorskip("playwright.sync_api")

LONG = "SELECTED TOPICS IN NATURAL LANGUAGE PROCESSING AND SPEECH RECOGNITION FOR ARABIC"
COURSES = {
    "AI411": "EXPERT SYSTEMS",
    "AI441": "COMPUTER VISION",
    "AI463": "INFORMATION RETRIEVAL",
    "AI487": LONG,
    **{f"AI47{n}": f"ROBOTICS {n}" for n in range(10)},
}
SPLIT_READY = "S.panes[0]?.boardData && S.scenarioMeta"
TEXT = [
    "#electivesTitle",
    "#electivesBoard h3 bdi",
    "#electivesBoard .line-of",
    "#electivesBoard .el-code",
    "#electivesBoard .el-name",
    "#electivesNote",
]

#: What is wrong with the open window, as short findings.
WINDOW = r"""() => {
  const bad = [], box = el => el.getBoundingClientRect(), dialog = document.getElementById('electivesDialog'), edge = box(dialog);
  if (edge.left < -1 || edge.right > innerWidth + 1 || edge.top < -1 || edge.bottom > innerHeight + 1) bad.push('outside the screen');
  const body = dialog.querySelector('.ux-dialog-body');
  if (body.clientHeight < 120) bad.push(`no room for the list: ${body.clientHeight}`);
  if (body.scrollWidth > body.clientWidth + 1) bad.push(`slides sideways: ${body.scrollWidth} in ${body.clientWidth}`);
  const named = el => el.id || el.getAttribute('aria-label') || el.textContent.trim().slice(0, 30);
  const inSight = el => { const at = box(el), hit = document.elementFromPoint(at.left + at.width / 2, at.top + at.height / 2); return el === hit || el.contains(hit); };
  // (No click reaches Save before there is something to save.)
  dialog.querySelectorAll('.ux-dialog-head button, .ux-dialog-foot button:enabled, .el-ask:not([hidden]) button').forEach(el => { if (!inSight(el)) bad.push(`not in sight: ${named(el)}`); });
  dialog.querySelectorAll('*').forEach(el => {
    if (!el.getClientRects().length || getComputedStyle(el).display === 'inline' || el.closest('.visually-hidden, svg')) return;
    if (el.textContent.trim() && el.scrollWidth > el.clientWidth + 1) bad.push(`cut: "${el.textContent.trim().slice(0, 40)}"`);
    const holds = box(el.parentElement), at = box(el);
    if (el !== dialog && (at.left < holds.left - 1 || at.right > holds.right + 1)) bad.push(`sticks out: ${el.localName} ${named(el)}`);
  });
  if (innerWidth <= 560) dialog.querySelectorAll('button, select, input[type="search"]').forEach(el => { if (el.getClientRects().length && box(el).height < 40) bad.push(`too low for a finger: ${named(el)}`); });
  return bad;
}"""


class ElectivesBrowserTests(WorkspaceBrowserMixin, StaticLiveServerTestCase):
    maxDiff = None
    grouping = "section"

    def setUp(self) -> None:
        super().setUp()
        for code, name in (("AI1", "PROGRAM ELECTIVE I"), ("AI2", "PROGRAM ELECTIVE II")):
            ProgrammeRequirement.objects.create(
                program="AI",
                course_code=code,
                course_name=name,
                type="Program Elective",
                programme_term=9,
                credit_hours=3,
            )
        made = {
            code: ElectiveCourse.objects.create(
                programme="AI", course_code=code, course_name=name, prerequisites_csv=before
            )
            for (code, name), before in zip(
                COURSES.items(), ("AI111, AI222", "AI222", "", "80(HOURS)"), strict=False
            )
        }
        for code, name in COURSES.items():
            if code not in made:
                ElectiveCourse.objects.create(programme="AI", course_code=code, course_name=name)
        map_elective(
            sides="M",
            academic_year="1448",
            term=2,
            programme="AI",
            placeholder_code="AI1",
            elective=made["AI463"],
        )

    def _lists(self) -> dict[str, list[str]]:
        """What is stored, by side."""
        found = {}
        for side in "MF":
            rows = offered(1448, 2, side).filter(programme="AI")
            pairs = rows.values_list("placeholder_code", "elective__course_code")
            found[side] = sorted(f"{slot} {code}" for slot, code in pairs)
        return found

    def _open(self, language: str, theme: str, width: int, height: int, **more: str):
        """The workspace with the window open and the men's list in it."""
        page, sent, errors = self._load(language, theme, width, height, touch=width < 500, **more)
        page.locator("#twMoreMenu").click()
        page.locator("#twMapElectives").click()
        page.wait_for_selector("#electivesBoard .el-elective")
        return page, sent, errors

    def _look(self, *looks: tuple[str, str, int, int]) -> None:
        problems: dict[str, list] = {}
        for language, theme, width, height in looks:
            page, sent, errors = self._open(language, theme, width, height)

            def note(state: str, *texts: str, look=(language, theme, width, height), page=page):
                found = page.evaluate(WINDOW) + page.evaluate(CONTRAST, list(texts))
                if found:
                    problems[f"{state}: {look}"] = found

            note("as it opens", *TEXT[:-1], "#electivesBoard .el-none")
            page.locator('[data-elective="AI2"] [data-elective-open]').click()
            page.locator('[data-elective-add="AI487"]').click()
            note("a course added", *TEXT, ".el-option .el-note", "#electivesSave")
            page.locator("#electivesDialog .ux-dialog-foot [data-dialog-close]").click()
            note("leave?", "#electivesAskText", "#electivesAsk button")
            page.locator("#electivesStay").click()
            # The plan is another one by now: the server takes the list no more.
            with live_server_paused(self.server_thread):
                ElectiveCourse.objects.filter(course_code="AI487").update(credit_hours=2)
            page.locator("#electivesSave").click()
            page.wait_for_selector("#electivesAlert:not([hidden])")
            page.wait_for_selector("#electivesBoard .el-row .el-doubt")
            note("refused", "#electivesAlert", "#electivesBoard .el-doubt")
            self.assertEqual([one.split("/ops/")[1] for one in sent], ["electives/mapping/set/"])
            self.assertEqual(errors, [])
            page.context.close()
            ElectiveCourse.objects.filter(course_code="AI487").update(credit_hours=3)
        self.assertEqual(problems, {})

    def test_the_window_reads_and_fits(self) -> None:
        self._look(("en", "light", 1440, 900), ("ar", "dark", 1366, 650))

    def test_the_window_reads_and_fits_on_a_phone(self) -> None:
        self._look(("ar", "light", 390, 844), ("en", "dark", 320, 640))

    def test_the_search_field_is_no_wider_than_a_phone_in_the_fonts_of_the_site(self) -> None:
        """A field has a width of its own, by its font: wide in the Arabic one."""
        page, _sent, _errors = self._open("ar", "light", 390, 844, font="")
        page.locator('[data-elective="AI2"] [data-elective-open]').click()
        self.assertEqual(page.evaluate(WINDOW), [])

    def test_a_course_for_the_women_is_added_from_the_keyboard(self) -> None:
        page, _sent, errors = self._load("en", "light", 1440, 900)
        press = page.keyboard.press
        page.locator("#twMoreMenu").focus()
        press("ArrowDown")
        press("e")
        press("e")
        self.assertEqual(page.evaluate("document.activeElement.id"), "twMapElectives")
        press("Enter")
        page.wait_for_selector("#electivesBoard .el-elective")
        self.assertEqual(page.evaluate("document.activeElement.id"), "electivesProgramme")
        press("Tab")
        press("ArrowRight")
        self.assertEqual(page.evaluate("document.activeElement.value"), "F")
        while page.evaluate("!('electiveOpen' in document.activeElement.dataset)"):
            press("Tab")
        press("Enter")
        page.keyboard.type("vision")
        press("Enter")
        self.assertIn("AI441", page.locator('[data-elective="AI1"] .el-courses').inner_text())
        page.locator("#electivesSave").focus()
        press("Enter")
        page.wait_for_selector("#electivesDialog", state="hidden")
        page.wait_for_function("document.activeElement.id === 'twMoreMenu'")
        page.wait_for_function("document.body.innerText.includes('Electives saved')")
        with live_server_paused(self.server_thread):
            self.assertEqual(self._lists(), {"M": ["AI1 AI463"], "F": ["AI1 AI441"]})
        self.assertEqual(errors, [])

    def test_escape_again_and_again_never_loses_a_change(self) -> None:
        page, sent, errors = self._open("en", "light", 1440, 900)
        page.locator('[data-elective-drop="AI463"]').click()
        question = page.locator("#electivesAsk")
        for n in range(1, 7):
            page.keyboard.press("Escape")
            self.assertTrue(page.locator("#electivesDialog").is_visible(), f"Escape {n}")
            self.assertEqual(question.is_visible(), n % 2 == 1, f"Escape {n}")
        self.assertIn("Not saved yet", page.locator("#electivesNote").inner_text())
        page.keyboard.press("Escape")
        page.locator("#electivesLeave").click()
        page.wait_for_selector("#electivesDialog", state="hidden")
        with live_server_paused(self.server_thread):
            self.assertEqual(self._lists(), {"M": ["AI1 AI463"], "F": []})
        self.assertEqual((sent, errors), ([], []))

    def test_a_list_somebody_else_has_changed_is_shown_before_it_is_saved(self) -> None:
        self.path = f"/timetable-workspace/split/?scenario={self.scenario.pk}"
        page, _sent, errors = self._load("en", "light", 1440, 900, ready=SPLIT_READY)
        page.locator("#twsMoreMenu > summary").click()
        page.locator("#twsElectives").click()
        page.wait_for_selector("#electivesBoard .el-elective")
        page.locator('[data-elective="AI2"] [data-elective-open]').click()
        page.locator('[data-elective-add="AI411"]').click()
        with live_server_paused(self.server_thread):
            theirs = [{"placeholder_code": "AI1", "course_code": "AI470"}]
            save_electives("AI", theirs, year=1448, term=2)
        page.locator("#electivesSave").click()
        page.wait_for_selector("#electivesAlert:not([hidden])")
        said = page.locator("#electivesAlert").inner_text()
        self.assertIn("Somebody else has changed this list meanwhile", said)
        rows = page.locator("#electivesBoard .el-courses .el-code").all_inner_texts()
        self.assertEqual(rows, ["AI470", "AI411"])
        page.locator("#electivesSave").click()
        page.wait_for_selector("#electivesDialog", state="hidden")
        with live_server_paused(self.server_thread):
            self.assertEqual(self._lists(), {"M": ["AI1 AI470", "AI2 AI411"], "F": []})
        self.assertEqual(errors, [])
