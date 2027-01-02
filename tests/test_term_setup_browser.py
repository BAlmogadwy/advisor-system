"""The guided page "Term setup" in a real browser (static/js/page-term-setup.js).

The department is the invented one of tests/term_setup_support.py, with names as long as names
are here and with more courses that fit its electives. Another department teaches two of its
courses.

* Every step reads and fits, in both languages and themes, in the wide font, on a short screen
  and on a phone: as it opens, with changes, with what is refused and with the summary at the
  end. No line is cut, nothing stands beside the screen or on the buttons of the bar, a step
  begins at its top, and what the keyboard reaches is never behind a bar.
* From the keyboard alone, through all steps: what is saved is saved for the women only, and the
  way ends in the Generate window, filled in.
* The browser asks before a page with unsaved changes is left.
"""

from __future__ import annotations

import os

os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "1")

import pytest
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import override_settings

from core.authz import _rate_buckets
from core.models import ElectiveCourse, Instructor, ProgrammeRequirement, TermElective
from core.services.academic_settings import save_defaults
from core.services.reporting import clear_aggregate_cache
from tests.info_sign_support import ask_the_sign
from tests.live_server_idle import live_server_paused
from tests.one_teacher_support import instructor
from tests.section_limits_support import limits_on_file, save_limit
from tests.sight_support import SIGHT
from tests.teachers_support import name_teachers, teachers_now
from tests.term_setup_support import (
    TERM,
    YEAR,
    beside_other_departments,
    build,
    with_plans,
)
from tests.test_timetable_workspace_frame_browser import CONTRAST
from tests.timetable_workspace_browser_support import WorkspaceBrowserMixin

pytest.importorskip("playwright.sync_api")

LONG = "SELECTED TOPICS IN NATURAL LANGUAGE PROCESSING AND SPEECH RECOGNITION FOR ARABIC"
MEN = f"/ops/term-setup/?year={YEAR}&term={TERM}&section=M&department=AIDS&programs=AI,AI2"
#: The numbers on the page are those of what is chosen.
COUNTED = (
    "!document.querySelector('#tsRoot').matches('[data-wait], [data-stale]')"
    " && /\\d/.test(document.querySelector('[data-step=\"3\"] small').textContent)"
)
STEPS = [".ts-step b", ".ts-step small", "#tsSideTop label", "#tsBar .btn"]
ELECTIVES = [
    ".ts-plan-head > h3",
    ".ts-can",
    ".ts-plan .el-head h3",
    ".ts-plan .ux-meta",
    ".el-need",
    ".el-code",
    ".el-name",
    ".el-can",
    ".el-state",
    ".el-idle > summary",
]
SECTIONS = [
    "#tsFacts dt",
    "#tsFacts dd",
    "#tsLimits thead th",
    ".ts-group > th",
    ".ts-group small",
    "#tsLimits tr[data-code] > *",
    ".ts-slot",
    ".ts-pill",
    ".ts-apart",
    "#tsOff summary",
]
TEACHERS = [
    "#tsGivenFacts dt",
    "#tsGivenFacts dd",
    "#tsGiven thead th",
    "#tsGivenOurs tr > *",
    ".ts-chip bdi",
    ".ts-chip small",
    ".ts-add",
    ".ts-pill",
    "#tsGiven .ts-link",
    ".ts-hours h3",
    ".ts-hours li bdi",
    ".ts-hours li > span",
    ".ts-hours .side-h > a",
    "#tsOutside summary",
    "#tsTheirs summary",
    "#tsOff summary",
]
CHOOSING = [".ts-one .el-name", ".ts-one .el-note", ".ts-free"]

#: What is wrong with the page, or with the window over it, as short findings. (SIGHT adds what is
#: wrong with its lines; the page is longer than the window on purpose, and its bar stands in it.)
PAGE = r"""(within) => {
  const bad = [], box = el => el.getBoundingClientRect();
  const named = el => el.id || el.getAttribute('aria-label') || el.textContent.trim().replace(/\s+/g, ' ').slice(0, 40) || el.className || el.localName;
  const wide = document.documentElement.scrollWidth - innerWidth;
  if (wide > 0) bad.push(`the page is ${wide}px wider than the window`);
  for (const el of document.querySelectorAll(`${within} *`)) {
    if (!el.getClientRects().length || el.closest('.visually-hidden, svg')) continue;
    const at = box(el);
    if (at.left < -1 || at.right > innerWidth + 1) bad.push(`beside the window: ${named(el)}`);
    if (innerWidth <= 500 && el.matches('button:not(.ux-info), select, input[inputmode], input[type="search"], .ts-tick, summary') && at.height < 40) bad.push(`too low for a finger: ${named(el)} ${at.height}`);
    if (el.matches('.row-code, .row-name, .el-code, .el-name, .ts-c-name')) {
      // An English name in an Arabic row begins at the row's own side too, beside its code.
      const words = document.createRange();
      words.selectNodeContents(el);
      const off = document.dir === 'rtl' ? at.right - box(words).right : box(words).left - at.left;
      if (off > parseFloat(getComputedStyle(el).paddingInlineStart) + 2) bad.push(`begins ${Math.round(off)}px from its place: ${named(el)}`);
    }
  }
  const bar = document.getElementById('tsBar'), over = document.querySelector('.dlg-backdrop');
  const here = () => {
    const at = box(bar);
    if (at.top > innerHeight - 30 || at.bottom > innerHeight + 1) bad.push(`the bar is out of sight: ${at.top}-${at.bottom}`);
    bar.querySelectorAll('button:not([hidden])').forEach(el => {
      const a = box(el), met = (x, y) => el.contains(document.elementFromPoint(a.left + x * a.width, a.top + y * a.height));
      if (!met(.5, .5) || !met(.1, .2) || !met(.9, .2) || !met(.1, .8) || !met(.9, .8)) bad.push(`a press does not meet ${named(el)}`);
    });
  };
  const scrollers = [document.scrollingElement, ...document.querySelectorAll('main, [data-panel], .table-wrap, .work, .work > *')].filter(one => one.scrollHeight > one.clientHeight + 1);
  for (const to of [0, 200, 1e6]) { scrollers.forEach(one => one.scrollTo({ top: to, behavior: 'instant' })); if (!over) here(); }
  return [...new Set(bad)];
}"""
#: The page's bar may stay while the page scrolls: what has gone under it is no fault.
BAR = "stays => { document.querySelector('.page-header').style.position = stays ? '' : 'static'; }"
#: What is not at its top. (PAGE leaves everything scrolled to its end.)
DOWN = """() => [document.scrollingElement, ...document.querySelectorAll('main, main *')]
  .filter(one => one.scrollTop > 0).map(one => `begins further down: ${one.id || one.localName}`)"""

#: Where the columns of the three tables of teachers begin.
COLUMNS = r"""[...document.querySelectorAll('.ts-give')].map(table =>
  [...table.querySelectorAll('thead th')].map(th => Math.round(th.getBoundingClientRect()[document.dir === 'rtl' ? 'right' : 'left'])))"""

#: Of where the keyboard is now: a name for it, and how it is out of sight, if it is.
HELD = r"""() => {
  const el = document.activeElement, a = el.getBoundingClientRect();
  // Nothing may lie over it: neither a bar of the page nor the head of a table, at its top or its end.
  const over = [a.top + 3, a.bottom - 3].map(y => document.elementFromPoint(a.left + a.width / 2, y)).find(one => !one || !(el.contains(one) || one.contains(el)));
  const hidden = document.getElementById('tsRoot').contains(el) && over !== undefined;
  return [el.dataset.step || el.id || el.getAttribute('aria-label') || el.textContent.trim(), hidden && `${Math.round(a.top)}-${Math.round(a.bottom)} under ${over ? over.id || over.className || over.localName : 'the edge'}`];
}"""


@override_settings(ACCESS_ROLES_ENABLED=True)
class TermSetupBrowserTests(WorkspaceBrowserMixin, StaticLiveServerTestCase):
    maxDiff = None

    def setUp(self) -> None:
        super().setUp()
        patch = pytest.MonkeyPatch()
        self.addCleanup(patch.undo)
        self.addCleanup(clear_aggregate_cache)
        _rate_buckets.clear()
        clear_aggregate_cache()
        beside_other_departments(patch, build(patch))
        with_plans("DS", "DS2", "CS")
        save_defaults(YEAR, TERM, YEAR - 1, 2)
        ElectiveCourse.objects.filter(course_code="AI474").update(course_name=LONG)
        ProgrammeRequirement.objects.filter(course_code="MATH205").update(course_name=LONG)
        save_limit("AI", "MATH205", 45)
        for number in range(480, 490):
            ElectiveCourse.objects.create(
                programme="AI",
                course_code=f"AI{number}",
                course_name=f"ROBOTICS {number}",
                credit_hours=3,
                prerequisites_csv="AI331" if number % 2 else "",
            )
        self.staff = [self._teacher(number) for number in range(12)]
        self._name_the_men()

    def _teacher(self, number: int) -> int:
        """Every other one has a limit of hours, and the second teaches no more."""
        one = instructor(f"PROF. FIRSTNAME SECONDNAME FAMILYNAME {number}", active=number != 1)
        Instructor.objects.filter(pk=one.pk).update(
            full_name_ar=f"أ. الاسم الأول الاسم الثاني العائلة {number}",
            department="AI, AI2, DS, DS2" if number < 6 else "Department of Mathematics",
            max_weekly_hours=None if number % 2 else 8 + number,
        )
        return one.pk

    def _name_the_men(self) -> None:
        name_teachers("AI", "AI331", "M", self.staff[:3])
        name_teachers("AI", "MATH205", "M", self.staff[7:8])
        name_teachers("IS", "IS201", "M", self.staff[8:10])

    def _open(self, language: str, theme: str, width: int, height: int, address: str, **more):
        """The page as it is when its numbers have come, if there is something to count."""
        self.path = address
        ready = COUNTED if "section=" in address else "document.getElementById('tsNext').innerText"
        return self._load(language, theme, width, height, ready=ready, touch=width < 500, **more)

    def _look(self, *looks: tuple[str, str, int, int]) -> None:
        problems: dict[str, list[str]] = {}
        for look in looks:
            page, sent, errors = self._open(*look, "/ops/term-setup/")

            def note(
                state: str, *texts: str, within="main", begins=False, look=look, page=page
            ) -> None:
                found = page.evaluate(DOWN) if begins else []
                found += page.evaluate(PAGE, within) + page.evaluate(CONTRAST, list(texts))
                if within == "main":
                    page.evaluate(BAR, False)
                    lines = page.evaluate(SIGHT)["faults"]
                    page.evaluate(BAR, True)
                    found += [one for one in lines if "higher than its place" not in one]
                if found:
                    problems[f"{state}: {look}"] = found

            page.locator("#tsNext").click()
            note("step 1, a side is missing", ".ux-field-label", "#tsForm .ux-seg-item", "#tsSays")
            page.locator('#tsSide label:has([value="M"])').click()
            page.locator("#tsDepartment").select_option("AIDS")
            page.wait_for_function(COUNTED)
            note("step 1, chosen", *STEPS[:2], ".ts-tick", ".ts-tick .n")

            page.locator("#tsNext").click()
            note("step 2", *STEPS, *ELECTIVES, begins=True)
            page.locator('[data-board="AI"] [data-elective="AI3"] [data-elective-open]').click()
            page.locator('[data-board="AI"] [data-elective-add="AI474"]').click()
            page.wait_for_function(COUNTED)
            note("step 2, changed", *STEPS, *ELECTIVES, ".el-option .el-name", "#tsSays")
            # Its plan is another one by now: the course cannot be taken any more.
            with live_server_paused(self.server_thread):
                ElectiveCourse.objects.filter(course_code="AI474").update(credit_hours=2)
            page.locator("#tsNext").click()
            page.wait_for_selector(".el-row .el-doubt")
            page.wait_for_function("!document.querySelector('#tsNext[aria-disabled=\"true\"]')")
            note("step 2, refused", *STEPS, ".el-doubt", "#tsSays")
            page.locator("#tsUndo").click()
            page.wait_for_function(COUNTED)

            page.locator("#tsNext").click()
            note("step 3", *STEPS, *SECTIONS, begins=True)
            page.locator('tr[data-code="AI331"] input').fill("10")
            page.locator('tr[data-code="MATH205"] input').first.fill("0")
            page.locator("#tsOff summary").click()
            note("step 3, changed", *STEPS, *SECTIONS, ".ts-max small", "#tsOff p", "#tsOff li")
            page.locator("#tsNext").click()
            note("step 3, no limit", "#tsSays")
            page.locator("#tsUndo").click()

            page.locator("#tsNext").click()
            note("step 4", *STEPS, *TEACHERS)
            page.locator('tr[data-code="AI331"] [data-open]').click()
            page.wait_for_selector(".ts-one")
            note("step 4, a list is open", *CHOOSING)
            widths = "[tsPick.offsetWidth, tsGiven.querySelector('tr[data-row]').offsetWidth]"
            its, course = page.evaluate(widths)
            # From the name of the course on, and not wider than its words need.
            self.assertGreater(its, min(course - 160, 700), look)
            page.locator("#tsPick [data-add]").first.click()
            page.locator("#tsOutside summary").click()
            page.locator("#tsTheirs summary").click()
            page.wait_for_function(COUNTED)
            others = ("#tsOutside tr > *", "#tsTheirs tr > *", "#tsTheirs .quiet", ".ts-for")
            note("step 4, changed", *STEPS, *TEACHERS, *CHOOSING, "#tsSays", *others)
            self.assertEqual(page.locator("#tsTheirs :is(button, input)").count(), 0)
            if look[2] > 500:  # Tables with the same columns. On a phone they are cards.
                ours, colleges, departments = page.evaluate(COLUMNS)
                self.assertEqual((ours[:4], ours[:4]), (colleges, departments[:4]), look)
            # Cards or not, a screen reader finds the names of the columns.
            heads = page.locator("#tsPeople").get_by_role("columnheader")
            self.assertEqual(heads.count(), 14, look)
            page.locator("#tsOutside [data-open]").first.click()
            note("step 4, a list in the second table", *CHOOSING)
            # Somebody else names another one meanwhile.
            with live_server_paused(self.server_thread):
                name_teachers("AI", "AI331", "M", self.staff[:5:2])
            page.locator("#tsNext").click()
            page.wait_for_selector("#tsSays[data-tone='warning']")
            page.wait_for_function(COUNTED)
            note("step 4, refused", *STEPS, "#tsSays")
            page.locator("#tsUndo").click()
            page.wait_for_function(COUNTED)
            # It was left at the end of its lists.
            page.locator("#tsBack").click()
            page.locator("#tsNext").click()
            note("step 4 again", begins=True)
            page.locator("#tsNext").click()
            page.wait_for_selector(".dlg-backdrop.is-open, .dlg-backdrop .ts-sum")
            note("the summary", ".ts-sum dt", ".ts-sum dd", within=".dlg-backdrop")

            saves = [one.split("/ops/")[1] for one in sent if "/state/" not in one]
            tried = ["electives/mapping/set/", "instructors/course-assignments/set/"]
            self.assertEqual((saves, errors), (tried, []))
            page.context.close()
            ElectiveCourse.objects.filter(course_code="AI474").update(credit_hours=3)
            self._name_the_men()
            _rate_buckets.clear()
        self.assertEqual(problems, {})

    def test_every_step_reads_and_fits(self) -> None:
        self._look(("en", "light", 1440, 900), ("ar", "dark", 1366, 650))

    def test_every_step_reads_and_fits_on_a_phone(self) -> None:
        self._look(("ar", "light", 390, 844), ("en", "dark", 320, 640))

    def test_every_step_reads_and_fits_on_a_tablet(self) -> None:
        self._look(("en", "dark", 820, 1180), ("ar", "light", 1024, 768))

    def test_the_keyboard_never_stops_behind_the_bar(self) -> None:
        hidden: dict[str, list[str]] = {}
        # The step scrolls by itself, and on a low window and a phone the page does.
        for width, height in ((1366, 700), (1366, 480), (390, 640)):
            for step in (2, 3, 4):
                page, _sent, errors = self._open("en", "light", width, height, f"{MEN}&step={step}")
                if step == 2:
                    page.locator('[data-board="AI"] [data-elective-open]').first.click()
                if step == 4:
                    page.locator("#tsGivenOurs [data-open]").first.click()
                    page.wait_for_selector(".ts-one")
                page.locator("#tsSteps [data-step='1']").focus()
                there: list[str] = []
                for key in ("Tab", "Shift+Tab"):
                    for _ in range(120):
                        page.keyboard.press(key)
                        name, behind = page.evaluate(HELD)
                        there.append(name)
                        if behind:
                            look = f"{width}x{height} step {step} {key}"
                            hidden.setdefault(look, []).append(f"{name}: {behind}")
                        if name == ("tsNext" if key == "Tab" else "1"):
                            break
                self.assertIn("tsNext", there)
                self.assertGreater(len(there), 20)
                self.assertEqual(errors, [])
                page.context.close()
        self.assertEqual(hidden, {})

    def test_the_signs_say_what_a_word_means(self) -> None:
        page, _sent, errors = self._open("en", "light", 1440, 900, f"{MEN}&step=1")
        bad = ask_the_sign(page, page.locator("#tsForm .ux-info"), page.locator("#tsTerm"))
        page.locator("#tsNext").click()
        bad += ask_the_sign(
            page,
            page.locator(".ts-can .ux-info").first,
            page.locator("#tsSideTop input:checked"),
        )
        self.assertEqual((bad, errors), ([], []))
        for width, height in ((1440, 900), (390, 844)):
            page, _sent, errors = self._open("ar", "dark", width, height, f"{MEN}&step=4")
            bad = ask_the_sign(
                page,
                page.locator("#tsGiven thead .ux-info"),
                page.locator("#tsSideTop input:checked"),
            )
            bad += ask_the_sign(
                page, page.locator("#tsHours .ux-info"), page.locator("#tsTheirs summary")
            )
            self.assertEqual((bad, errors), ([], []), width)

    def test_from_the_keyboard_alone_for_the_women(self) -> None:
        page, _sent, errors = self._open("en", "light", 1440, 900, "/ops/term-setup/")
        press = page.keyboard.press

        def tab_to(condition: str) -> None:
            for _ in range(80):
                press("Tab")
                if page.evaluate(f"(el => {condition})(document.activeElement)"):
                    return
            self.fail(f"the keyboard does not come to {condition}")

        page.locator("#tsTerm").focus()
        tab_to("el.type === 'radio'")
        press("ArrowRight")
        self.assertEqual(page.evaluate("document.activeElement.value"), "F")
        tab_to("el.id === 'tsDepartment'")
        page.locator("#tsDepartment").select_option("AIDS")
        tab_to("el.value === 'DS2'")
        press("Space")
        tab_to("el.id === 'tsNext'")
        press("Enter")
        page.wait_for_function(COUNTED)
        self.assertEqual(page.evaluate("document.activeElement.id"), "tsElectivesTitle")

        # An elective gets a course, found by its name, and it is saved with the way on.
        tab_to("el.dataset.electiveOpen !== undefined && el.closest('[data-elective=\"AI3\"]')")
        press("Enter")
        page.keyboard.type("robotics 480")
        press("Enter")
        press("Escape")
        tab_to("el.id === 'tsNext'")
        self.assertEqual(page.evaluate("document.activeElement.innerText"), "Save and continue")
        press("Enter")
        page.wait_for_function("document.activeElement.id === 'tsSectionsTitle'")
        page.wait_for_function(COUNTED)
        said = page.locator("#tsSays").inner_text()
        self.assertIn("saved", said)

        # A limit, and down the column to the next one.
        tab_to("el.matches('tr[data-code=\"AI331\"] input')")
        page.keyboard.type("10")
        press("ArrowDown")
        self.assertNotEqual(
            page.evaluate("document.activeElement.closest('tr').dataset.code"), "AI331"
        )
        tab_to("el.id === 'tsNext'")
        press("Enter")
        page.wait_for_function("document.activeElement.id === 'tsPeopleTitle'")
        page.wait_for_function(COUNTED)
        self.assertIn("for women only", page.locator("#tsSays").inner_text())

        # A teacher, found by their name, for everybody who takes the course.
        tab_to("el.matches('tr[data-code=\"AI331\"] [data-open]')")
        press("Enter")
        page.wait_for_selector(".ts-one")
        page.keyboard.type("familyname 4")
        press("Enter")
        press("Escape")
        self.assertEqual(page.evaluate("document.activeElement.innerText.trim()"), "Teacher")
        tab_to("el.id === 'tsNext'")
        self.assertEqual(page.evaluate("document.activeElement.innerText"), "Save")
        press("Enter")
        page.wait_for_function("document.getElementById('tsSays').innerText.includes('saved, for')")
        page.wait_for_function("document.getElementById('tsNext').innerText.startsWith('Generate')")
        page.wait_for_function(COUNTED)
        self.assertEqual(page.evaluate("document.activeElement.id"), "tsNext")

        # The summary, and the window that generates the timetable, filled in.
        press("Enter")
        page.wait_for_selector(".dlg-backdrop .ts-sum")
        page.wait_for_function("document.activeElement.matches('.btn-confirm')")
        press("Enter")
        page.wait_for_selector("#twGenerateDialog[open]")
        filled = page.evaluate(
            """() => [twGenYear.value, twGenTerm.value,
              document.querySelector('input[name=twGenSection]:checked').value,
              [...document.querySelectorAll('input[name=twGenProgramme]:checked')].map(one => one.value).join()]"""
        )
        self.assertEqual(filled, [str(YEAR), str(TERM), "F", "AI,AI2,DS"])
        self.assertEqual(page.evaluate("location.search"), "")
        with live_server_paused(self.server_thread):
            of_women = TermElective.objects.filter(side="F", programme="AI")
            pairs = of_women.values_list("placeholder_code", "elective__course_code")
            self.assertEqual(sorted(pairs), [("AI1", "AI471"), ("AI3", "AI480")])
            self.assertEqual(TermElective.objects.filter(side="M").count(), 1)
            limits = {key: limit for key, limit in limits_on_file().items() if key[1] == "AI331"}
            # Of both plans that have the course, and nothing for the men.
            self.assertEqual(limits, {(one, "AI331", "F"): 10 for one in ("AI", "AI2")})
            for program in ("AI", "AI2"):
                named = {side: teachers_now(program, "AI331", side) for side in "MF"}
                men = tuple((one, None) for one in self.staff[:3])
                self.assertEqual(named, {"M": men, "F": ((self.staff[4], None),)})
        self.assertEqual(errors, [])

    def test_the_browser_asks_before_changes_are_lost(self) -> None:
        page, _sent, errors = self._open("en", "light", 1440, 900, f"{MEN}&step=3")
        asked: list[str] = []
        answer = {"leave": False}

        def on_question(question) -> None:
            asked.append(question.type)
            if answer["leave"]:
                question.accept()
            else:
                question.dismiss()

        page.on("dialog", on_question)
        away = page.locator(
            '#sidebar a[href="/section-planning/"], a.nav-a[href="/section-planning/"]'
        )
        page.locator('tr[data-code="AI331"] input').fill("10")
        away.first.click()
        page.wait_for_function(
            "document.querySelector('tr[data-code=\"AI331\"] input').value === '10'"
        )
        self.assertEqual((asked, "/ops/term-setup/" in page.url), (["beforeunload"], True))
        answer["leave"] = True
        away.first.click()
        page.wait_for_url("**/section-planning/")
        self.assertEqual(asked, ["beforeunload", "beforeunload"])
        # Without a change nothing is asked.
        page.goto(f"{self.live_server_url}{MEN}&step=3")
        page.wait_for_function(COUNTED)
        away.first.click()
        page.wait_for_url("**/section-planning/")
        self.assertEqual((len(asked), errors), (2, []))
