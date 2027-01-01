"""Instructor Management in a real browser: on a phone, and the window to choose a teacher in.

jsdom knows no sizes. tests/frontend/instructor-management.test.cjs covers what the page does.

* On a phone all of a row is there, each thing large enough for a finger, and only the page
  scrolls: in both languages and themes, in the wide font. The bar for the ticked courses stays
  in sight, and the window to choose in stands at the top, where no keyboard covers it.
* On a computer that window is whole on the screen, whichever row asked for it, and its list can
  be scrolled, with the wheel and with the keys. The page ends where it is seen to end.
* The box that is ticked stays under the finger, or the pointer, though a bar comes above it.
"""

from __future__ import annotations

import itertools
import os

os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "1")

import pytest
from django.contrib.staticfiles.testing import StaticLiveServerTestCase

from core.models import Instructor, InstructorTimeRule, ProgrammeRequirement
from tests.live_server_idle import live_server_paused
from tests.one_teacher_support import instructor
from tests.sight_support import SIGHT
from tests.teachers_support import name_teachers, teachers_now
from tests.test_exam_rosters_browser import WIDE_FONT
from tests.test_timetable_workspace_frame_browser import CONTRAST
from tests.timetable_workspace_browser_support import WorkspaceBrowserMixin

expect = pytest.importorskip("playwright.sync_api").expect

LONG = "SELECTED TOPICS IN NATURAL LANGUAGE PROCESSING AND SPEECH RECOGNITION FOR ARABIC"
ROSTER = "document.querySelector('#imInstructorTable [data-im-edit]')"
OWN_FONTS = "/* the site's own */"

#: What a finger cannot do in the open tab, or in the window over it, and what stands in its way.
FINGER = r"""() => {
  const bad = [], main = document.querySelector('main');
  for (const el of document.querySelectorAll('.im-pane:not([hidden]) *, #caPop *')) {
    if (!el.getClientRects().length) continue;
    const at = el.getBoundingClientRect(), named = el.getAttribute('aria-label') || el.textContent.trim().slice(0, 30) || el.id;
    const pressed = el.matches('label.im-tick, .ux-seg, button:not(.ux-info, .ux-seg-item), input:not([type="checkbox"]), select, .ca-pop-opt');
    if (pressed && (at.height < 40 || at.width < 40)) bad.push(`too small for a finger: ${named} ${at.width}x${at.height}`);
    if (['auto', 'scroll'].includes(getComputedStyle(el).overflowY) && el.scrollHeight > el.clientHeight + 1 && el.id !== 'caPopResults') bad.push(`scrolls by itself: ${el.id || el.className}`);
  }
  if (main.scrollWidth > main.clientWidth) bad.push(`the page is ${main.scrollWidth - main.clientWidth}px wider than the screen`);
  return bad;
}"""

#: The words of a card, top to bottom and along each line.
CARD = r"""row => [...row.cells].filter(td => td.getClientRects().length)
  .map(td => [td.getBoundingClientRect(), [getComputedStyle(td, '::before').content === 'none' ? '' : td.dataset.label, td.innerText.trim().replace(/\s+/g, ' ')].filter(Boolean).join(' ')])
  .sort(([a], [b]) => a.top - b.top || (document.dir === 'rtl' ? b.right - a.right : a.left - b.left)).map(([, words]) => words).filter(Boolean)"""

#: How far the box to tick is from the upper corner at the end of its card.
CORNER = r"""rows => [...new Set(rows.map(row => {
  const card = row.getBoundingClientRect(), tick = row.querySelector('.im-tick').getBoundingClientRect();
  return [tick.top - card.top, document.dir === 'rtl' ? tick.left - card.left : card.right - tick.right].map(Math.round).join();
}))]"""

#: In how many lines each of these is written.
LINES = r"""all => all.map(el => { const words = document.createRange(); words.selectNodeContents(el); return new Set([...words.getClientRects()].map(one => Math.round(one.top))).size; })"""

#: The window to choose in, and the button that opened it.
WINDOW = r"""button => {
  const at = document.getElementById('caPop').getBoundingClientRect(), by = button.getBoundingClientRect();
  return { open: at.height > 0, whole: at.top >= 0 && at.left >= 0 && at.bottom <= innerHeight && at.right <= innerWidth,
           list: document.getElementById('caPopResults').offsetHeight,
           away: Math.round(Math.max(at.top - by.bottom, by.top - at.bottom)), top: Math.round(at.top), wide: Math.round(at.width) };
}"""


#: How much there is to scroll to under the last thing on the page.
EMPTY = r"""() => {
  const main = document.querySelector('main'), last = Math.max(...[...main.children].map(one => one.getBoundingClientRect().bottom));
  return Math.round(main.getBoundingClientRect().top - main.scrollTop + main.scrollHeight - last);
}"""


class InstructorManagementBrowserTests(WorkspaceBrowserMixin, StaticLiveServerTestCase):
    maxDiff = None

    def setUp(self) -> None:
        super().setUp()
        self.path = "/instructor-management/"
        for number in range(20):
            ProgrammeRequirement.objects.create(
                program="AI",
                course_code=f"AI{301 + number}",
                course_name=LONG if number == 1 else f"ROBOTICS {number}",
                credit_hours=3,
                type="Mandatory",
                programme_term=5,
            )
        ProgrammeRequirement.objects.create(
            program="AI2", course_code="AI302", credit_hours=3, type="Mandatory", programme_term=5
        )
        ProgrammeRequirement.objects.create(
            program="AI",
            course_code="AI1",
            course_name="PROGRAM ELECTIVE 1",
            credit_hours=3,
            type="Program Elective",
            programme_term=8,
        )
        self.staff = []
        for number in range(9):
            one = instructor(f"PROF. FIRSTNAME SECONDNAME FAMILYNAME {number}")
            Instructor.objects.filter(pk=one.pk).update(
                full_name_ar=f"أ. الاسم الأول الاسم الثاني العائلة {number}",
                department="AI, AI2, DS, DS2" if number else "",
                email=f"firstname.familyname.{number}@example.test" if number else "",
                max_weekly_hours=3 if number == 1 else None,
            )
            self.staff.append(one.pk)
        InstructorTimeRule.objects.create(
            instructor_id=self.staff[1],
            kind="unavailable",
            day_mask=3,
            start_minute=480,
            end_minute=720,
        )
        name_teachers("AI", "AI302", "M", self.staff[:2], {self.staff[0]: 2})
        name_teachers("AI2", "AI302", "M", self.staff[:1])

    def _open(self, language: str, theme: str, width: int, height: int, font: str = WIDE_FONT):
        """The page with the courses of the men of AI."""
        page, sent, errors = self._load(
            language, theme, width, height, font=font, ready=ROSTER, touch=width < 500
        )
        page.select_option("#caProgram", "AI")
        page.wait_for_selector("#caTable tr[data-course='AI302']")
        return page, sent, errors

    def _row(self, page, code: str):
        return page.locator(f"#caTable tr[data-course='{code}']")

    def _choose(self, page, code: str, words: str = "familyname"):
        """Open the window for this course and have it list whose name has these words."""
        button = self._row(page, code).locator("[data-ca-assign]")
        button.click()
        page.wait_for_function("document.activeElement.id === 'caPopSearch'")
        page.keyboard.type(words)
        page.wait_for_selector(".ca-pop-opt")
        return button

    def test_on_a_phone_a_row_is_a_card_with_everything_on_it(self) -> None:
        problems: dict[str, list[str]] = {}
        for look in (("en", "light"), ("ar", "dark"), ("ar", "light"), ("en", "dark")):
            page, sent, errors = self._open(*look, 390, 844)

            def note(state: str, *texts: str, look=look, page=page) -> None:
                found = page.evaluate(FINGER) + page.evaluate(CONTRAST, list(texts))
                found += [one for one in page.evaluate(SIGHT)["faults"] if "higher than" not in one]
                if found:
                    problems[f"{state}: {look}"] = found

            note(
                "the courses", ".im-tick span", "#caTable td", ".ca-teacher-name", ".ca-limit-label"
            )
            card = self._row(page, "AI302").evaluate(CARD)
            if look[0] == "en":
                self.assertEqual(card[0], "AI302")
                self.assertEqual(card[2:4], ["Term T5", "Credit hours 3"])
                self.assertIn("FAMILYNAME 0 Max sections × ", card[4])
                self.assertIn("FAMILYNAME 1 Max sections × ", card[4])
            self.assertEqual(len(card), 5)
            rows = page.eval_on_selector_all(
                "#caTable tr[data-course]:not([data-course='AI1'])", CORNER
            )
            self.assertEqual(rows, ["4,4"], look)
            slot = self._row(
                page, "AI1"
            )  # Nothing to tick, and nobody to name, before it is mapped.
            self.assertEqual(slot.locator("input:visible, button:enabled").count(), 0)
            page.locator("#imTabBtnRoster").click()
            note("the roster", "#imInstructorTable td", "#imInstructorTable .btn")
            addresses = page.eval_on_selector_all("#imInstructorTable td:nth-child(3) bdi", LINES)
            self.assertEqual(addresses, [1] * 8, "an address is not broken")
            page.locator("#imTabBtnReport").click()
            page.wait_for_selector("#imReportTable")
            note("the report", "#imReportTable td", ".im-report-summary dt")
            tops = page.eval_on_selector_all(
                "#imReportTable tr:first-child .cr-id",
                "all => all.map(el => Math.round(el.getBoundingClientRect().top))",
            )
            self.assertEqual((len(tops), len(set(tops))), (2, 1), "its programmes, in one line")
            self.assertEqual([*sent, *errors], [])
            page.context.close()
        self.assertEqual(problems, {})

    def test_on_a_phone_the_bar_for_the_ticked_courses_stays_in_sight(self) -> None:
        for language in ("en", "ar"):
            page, _, errors = self._open(language, "light", 390, 844)
            page.add_style_tag(content="main { overflow-anchor: none; }")  # As in Safari.
            for code in ("AI312", "AI314"):
                tick = self._row(page, code).locator(".im-tick")
                tick.scroll_into_view_if_needed()
                before = tick.bounding_box()
                page.touchscreen.tap(before["x"] + 4, before["y"] + 4)
                self.assertTrue(tick.locator("input").is_checked())
                self.assertAlmostEqual(tick.bounding_box()["y"], before["y"], delta=1)
            # The bar is over the cards, from side to side; its field comes before its button.
            self.assertEqual(page.evaluate(FINGER), [])
            bar, field, button = (
                page.locator(one).bounding_box()
                for one in ("#caBulkbar", "#caBulkTypeahead", "#caBulkAssign")
            )
            self.assertEqual((bar["x"], bar["y"], bar["width"]), (0, 0, 390))
            self.assertEqual(field["x"] < button["x"], language == "en")
            self.assertIn("2", page.inner_text("#caBulkAssign"))
            page.locator("#caBulkTypeahead").fill("familyname 4")
            page.locator("#caBulkAssign").tap()
            page.wait_for_selector("#caBulkbar", state="hidden")
            for code in ("AI312", "AI314"):
                expect(self._row(page, code).locator(".ca-teacher-name")).to_contain_text("4")
            self.assertEqual(errors, [])
            page.context.close()
            with live_server_paused(self.server_thread):
                for code in ("AI312", "AI314"):
                    self.assertEqual(teachers_now("AI", code), ((self.staff[4], None),))
                    name_teachers("AI", code, "M", [])

    def test_the_bar_fits_the_narrowest_phone(self) -> None:
        for language, font in itertools.product(("en", "ar"), (WIDE_FONT, OWN_FONTS)):
            page, _, errors = self._open(language, "light", 320, 700, font)
            page.evaluate("document.fonts.ready.then(() => 0)")
            self._row(page, "AI302").locator(".im-tick").tap()
            self.assertEqual(page.evaluate(FINGER), [])
            bar, field = (
                page.locator(one).bounding_box() for one in ("#caBulkbar", "#caBulkTypeahead")
            )
            self.assertEqual((bar["x"], bar["width"]), (0, 320))
            self.assertGreaterEqual(field["width"], 150, "there is room for a name")
            self.assertEqual(errors, [])
            page.context.close()

    def test_on_a_phone_the_window_to_choose_in_stands_at_the_top(self) -> None:
        for language in ("en", "ar"):
            page, _, errors = self._open(language, "light", 390, 844)
            self._row(page, "AI318").scroll_into_view_if_needed()
            button = self._choose(page, "AI318")
            held = {"open": True, "whole": True, "top": 8, "wide": 374}
            self.assertLessEqual(held.items(), button.evaluate(WINDOW).items())
            self.assertTrue(page.is_visible("#caPopFor"))
            self.assertIn("AI318", page.inner_text("#caPopFor"))
            self.assertEqual(page.evaluate(FINGER), [])
            page.mouse.move(200, 700)
            page.mouse.wheel(0, 300)
            page.wait_for_function("document.querySelector('main').scrollTop > 100")
            self.assertLessEqual(held.items(), button.evaluate(WINDOW).items())
            page.locator(".ca-pop-opt").nth(2).tap()
            expect(self._row(page, "AI318").locator(".ca-teacher")).to_have_count(1)
            self.assertFalse(page.is_visible("#caPop"))
            self.assertEqual(errors, [])
            page.context.close()
            with live_server_paused(self.server_thread):
                name_teachers("AI", "AI318", "M", [])

    def test_on_a_computer_a_tick_moves_nothing_and_the_page_ends_where_it_ends(self) -> None:
        for language in ("en", "ar"):
            page, _, errors = self._open(language, "light", 1280, 800)
            self.assertLessEqual(page.evaluate(EMPTY), 32)
            for box in ("tr[data-course='AI302'] .im-tick", "thead .im-tick"):  # One, and all.
                tick = page.locator(f"#caTable {box}")
                before = tick.bounding_box()["y"]
                for bar in (True, False):
                    tick.click()
                    self.assertEqual(page.is_visible("#caBulkbar"), bar)
                    self.assertAlmostEqual(tick.bounding_box()["y"], before, delta=1)
            self.assertEqual(errors, [])
            page.context.close()

    def test_on_a_computer_the_window_is_whole_and_its_list_can_be_scrolled(self) -> None:
        for language, height in (("en", 800), ("ar", 800), ("en", 560)):
            page, _, errors = self._open(language, "light", 1280, height)
            seen = page.evaluate("""() => {
              const box = document.querySelector('#imTabAssignments .table-wrap').getBoundingClientRect();
              return [...document.querySelectorAll('#caTable tr[data-course]:has([data-ca-assign])')].filter(row => {
                const at = row.querySelector('[data-ca-assign]').getBoundingClientRect();
                return at.top > box.top + 40 && at.bottom < Math.min(box.bottom, innerHeight);
              }).map(row => row.dataset.course);
            }""")
            for code in (seen[0], seen[len(seen) // 2], seen[-1]):
                button = self._choose(page, code)
                at = button.evaluate(WINDOW)
                held = (at["whole"], at["away"], at["list"])
                self.assertEqual(held, (True, 6, 200), (language, height, code, at))
                self.assertFalse(page.is_visible("#caPopFor"), "its row stands beside it")
                page.locator("#caPopResults").hover()
                page.mouse.wheel(0, 60)
                page.wait_for_function("document.getElementById('caPopResults').scrollTop > 0")
                page.locator("#caPopSearch").focus()
                for _ in range(len(self.staff)):
                    page.keyboard.press("ArrowDown")
                last = page.locator(".ca-pop-opt").last
                self.assertIn("is-active", last.get_attribute("class"))
                self.assertEqual(button.evaluate(WINDOW), at, "it is open, and where it was")
                page.keyboard.press("Escape")
                self.assertFalse(page.is_visible("#caPop"))
            self.assertEqual(errors, [])
            page.context.close()
