"""Another teacher for one section of a published timetable, in a real browser
(static/js/timetable-teacher-change.js on the timetable workspace).

AI111 S1 and AI222 S1 meet at one time. Each course has its own teacher, and the list
has sixty more, one with a name as long as names are here.

* The window reads and fits, in both languages and themes, in the wide font, on a short
  screen and on a phone: no line cut, its filter and its buttons in sight however long
  the list, each teacher a finger high on a phone, text 4.5:1, and who has another class
  then is marked. What the sign beside "Teacher" says can be read too.
* From the keyboard: from the button to the filter, a part of a name, Enter takes the one
  teacher left, Enter again saves. The timetable is still published, the section has the
  new teacher in both its classes, the other section has its own, and the keyboard is back
  on the button. Nothing else of the timetable can be changed there.
"""

from __future__ import annotations

import os

os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "1")

import pytest
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import override_settings

from core.models import (
    ScenarioSectionBudget,
    SectionInstructor,
    SectionPlacement,
    TermSection,
    TimetableScenario,
)
from core.services import section_teacher_assignment as sta
from core.services.academic_settings import save_defaults
from core.services.timetable_kept_teachers import settle
from tests import one_teacher_support as fx
from tests.live_server_idle import live_server_paused
from tests.test_timetable_workspace_frame_browser import CONTRAST
from tests.timetable_workspace_browser_support import WorkspaceBrowserMixin

pytest.importorskip("playwright.sync_api")

LONG = "أ.د. عبدالرحمن بن عبدالعزيز بن عبداللطيف الأنصاري المديني"
BOARD_READY = (
    "window.TW && TW.scenario && TW.loadedBoardId === TW.boardId && !TW.busy"
    " && document.querySelectorAll('#twGrid .tw-card').length"
)
TEXT = [
    "#teacherChangeTitle",
    "#teacherChangeTitle bdi",
    "#teacherChangeSub",
    "#teacherChangeNow",
    "#teacherChangeDialog .ux-field-label",
    "#teacherChangeList .ux-choice-title bdi",
    "#teacherChangeList .ux-choice-desc",
    "#teacherChangeSave",
]

#: What is wrong with the open window, as short findings.
WINDOW = r"""() => {
  const bad = [], box = el => el.getBoundingClientRect(), dialog = document.getElementById('teacherChangeDialog'), edge = box(dialog);
  if (edge.left < -1 || edge.right > innerWidth + 1 || edge.top < -1 || edge.bottom > innerHeight + 1) bad.push('outside the screen');
  const inSight = el => { const at = box(el), hit = document.elementFromPoint(at.left + at.width / 2, at.top + at.height / 2); return el === hit || el.contains(hit); };
  // (No click reaches Save before there is something to save.)
  dialog.querySelectorAll('#teacherChangeFilter, .ux-dialog-head button, .ux-dialog-foot button:enabled').forEach(el => { if (!inSight(el)) bad.push(`not in sight: ${el.id || el.textContent.trim() || 'close'}`); });
  dialog.querySelectorAll('*').forEach(el => {
    if (!el.getClientRects().length || !el.textContent.trim() || getComputedStyle(el).display === 'inline' || el.closest('.visually-hidden')) return;
    if (el.scrollWidth > el.clientWidth + 1) bad.push(`cut: "${el.textContent.trim().slice(0, 40)}"`);
  });
  const rows = [...dialog.querySelectorAll('.ux-choice')];
  if (rows.length !== 64) bad.push(`${rows.length} rows`);
  const lowest = Math.min(...rows.map(row => box(row).height));
  if (innerWidth <= 560 && (lowest < 44 || lowest > 48)) bad.push(`a row of one line is ${lowest} px high`);
  const marked = rows.filter(row => parseFloat(getComputedStyle(row).borderInlineStartWidth) === 3 && box(row.querySelector('.ux-tone-icon')).width > 8);
  if (marked.length !== 1 || !marked[0].textContent.includes('AI222 S1')) bad.push(`${marked.length} teachers marked`);
  return bad;
}"""


@override_settings(**fx.FLAG_ON, TIMETABLE_INSTRUCTOR_AVAILABILITY=True)
class TeacherChangeBrowserTests(WorkspaceBrowserMixin, StaticLiveServerTestCase):
    maxDiff = None
    grouping = "section"

    def setUp(self) -> None:
        super().setUp()
        save_defaults(1448, 2, 1448, 1)
        one, two = fx.instructor("Dr. One"), fx.instructor("سعيد الحربي")
        for n in range(60):
            fx.instructor(f"Teacher Number {n + 1}")
        fx.instructor(LONG)
        fx.link("AI", "AI111", one)
        fx.link("AI", "AI222", two)
        sections = TermSection.objects.filter(scenario=self.scenario)
        self.ai111, self.ai222 = (sections.get(course_code=code) for code in ("AI111", "AI222"))
        # AI222 S1 as AI111 S1: on Sunday at nine, and on a day of its own.
        fx.unplace(self.ai222)
        board = self.scenario.boards.get()
        fx.place(
            board, self.ai222, (("SUN", "09:00", "10:15"), ("WED", "13:00", "14:15")), room="R2"
        )
        ScenarioSectionBudget.objects.filter(scenario=self.scenario).update(planned_sections=1)
        sta.prepare_section_teachers(self.scenario.pk, phase="layout")
        TimetableScenario.objects.filter(pk=self.scenario.pk).update(status="published")
        settle()
        self.sunday = SectionPlacement.objects.get(term_section=self.ai111, day="SUN").id
        self.assertEqual(self._teachers(), {"AI111": "Dr. One", "AI222": "سعيد الحربي"})

    def _teachers(self) -> dict[str, str]:
        rows = SectionInstructor.objects.filter(scenario=self.scenario)
        return {row.course_key.split("::")[0]: row.instructor.full_name for row in rows}

    def _class_open(self, language: str, theme: str, width: int, height: int):
        """The workspace with AI111 S1 selected, and its panel beside it."""
        page, sent, errors = self._load(language, theme, width, height, ready=BOARD_READY)
        page.locator(f'#twGrid .tw-card[data-placement-id="{self.sunday}"]').first.click()
        page.wait_for_selector('#twRightBody [data-tw-action="teacher"]')
        return page, sent, errors

    def _look(self, *looks: tuple[str, str, int, int]) -> None:
        problems: dict[str, list] = {}
        for language, theme, width, height in looks:
            page, sent, errors = self._class_open(language, theme, width, height)
            sign = page.locator("#twRightBody .tw-sel-field .ux-info")
            sign.click()
            page.wait_for_selector(".ux-info-words:visible")
            found = page.evaluate(CONTRAST, [".ux-info-words", "#twRightBody .tw-sel-field dd"])
            at = page.locator(".ux-info-words:visible").bounding_box()
            if at["x"] < 0 or at["x"] + at["width"] > width or at["y"] + at["height"] > height:
                found.append(f"the sign's words are outside the screen: {at}")
            page.keyboard.press("Escape")
            page.locator('#twRightBody [data-tw-action="teacher"]').click()
            page.wait_for_selector("#teacherChangeList .ux-choice")
            found += page.evaluate(WINDOW) + page.evaluate(CONTRAST, TEXT)
            # The last teacher of the list, chosen: the buttons are where they were.
            page.locator("#teacherChangeList .ux-choice").last.click()
            page.evaluate("document.getAnimations().forEach((one) => one.finish())")
            found += page.evaluate(WINDOW) + page.evaluate(CONTRAST, ["#teacherChangeSave"])
            found += sent + errors
            if found:
                problems[f"{language} {theme} {width}x{height}"] = found
            page.context.close()
        self.assertEqual(problems, {})

    def test_the_window_reads_and_fits(self) -> None:
        self._look(("en", "light", 1440, 900), ("ar", "dark", 1366, 650))

    def test_the_window_reads_and_fits_on_a_phone(self) -> None:
        self._look(("ar", "light", 390, 844), ("en", "dark", 390, 700))

    def test_a_published_timetable_takes_another_teacher_from_the_keyboard(self) -> None:
        page, _sent, errors = self._class_open("en", "light", 1440, 900)
        states = """() => ['move', 'time', 'teacher'].map(kind =>
          document.querySelector(`#twRightBody [data-tw-action="${kind}"]`).disabled)"""
        self.assertEqual(page.evaluate(states), [True, True, False])
        page.locator('#twRightBody [data-tw-action="teacher"]').focus()
        page.keyboard.press("Enter")
        page.wait_for_selector("#teacherChangeList .ux-choice")
        # Without the hamza of its alef, and only a part of the name.
        page.keyboard.type("الانصاري")
        page.keyboard.press("Enter")
        self.assertTrue(page.locator("#teacherChangeSave").is_enabled())
        page.keyboard.press("Enter")
        page.wait_for_selector("#teacherChangeDialog", state="hidden")
        page.wait_for_function(
            "name => document.getElementById('twRightBody').textContent.includes(name)", arg=LONG
        )
        page.wait_for_function("() => document.activeElement.dataset.twAction === 'teacher'")
        self.assertEqual(page.evaluate(states), [True, True, False])
        self.assertTrue(page.locator("#twUndo").is_disabled())
        with live_server_paused(self.server_thread):
            self.assertEqual(self._teachers(), {"AI111": LONG, "AI222": "سعيد الحربي"})
            self.scenario.refresh_from_db()
            self.assertEqual(self.scenario.status, "published")
            names = set(self.ai111.meetings.values_list("instructor", flat=True))
            self.assertEqual(names, {LONG})
        self.assertEqual(errors, [])
