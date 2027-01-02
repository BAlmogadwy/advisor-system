"""A class that starts a few minutes off its slot, in a real browser (owner,
2026-12-27): "Change time" on the timetable workspace and in its split view.

27 regular students of AI2 Term 2. CS112 S2 is taught at 10:50: ten minutes
earlier it shares as many minutes with the column of 10:30. PHYS101 starts
fifteen minutes after CS112 S1 ends. AI201, on the Term 8 board, already has a
time of its own.

* The window reads and fits, in both languages and themes, in the wide font, on
  a short screen and on a phone: no line cut, no time broken over two lines, its
  buttons in sight, its tick box drawn, the steps in the direction of the page,
  text 4.5:1; a start that brings a clash moves neither the time nor the buttons.
* From the keyboard: T opens it, the start is typed, the end moves with it, and
  Enter saves. Both classes of the section have the new time and their length;
  each stays in its column with its time whole, in a group's week and in the plain
  tables; the keyboard is back on the class. The page's Undo puts them back.
"""

from __future__ import annotations

import os

os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "1")

import pytest
from django.contrib.staticfiles.testing import StaticLiveServerTestCase

from core.models import SectionPlacement
from tests.live_server_idle import live_server_paused
from tests.student_groups_support import GroupScenario
from tests.test_timetable_workspace_frame_browser import CONTRAST
from tests.test_timetable_workspace_groups_browser import ENGLISH, LABS, LECTURES
from tests.timetable_workspace_browser_support import WorkspaceBrowserMixin

pytest.importorskip("playwright.sync_api")

#: Each week draws CS112, PHYS101 and AI201 twice, English four times, the lab once.
WEEK = 2 + 2 + 2 + 4 + 1
SPLIT_READY = f"""document.querySelectorAll('.tws-pane[data-idx="0"] .week-grid .cell.filled').length === {WEEK}
  && document.querySelectorAll('.tws-pane[data-idx="1"] .cell.filled').length === 2 && S.planLens.loaded"""

#: What the window has to show before it is looked at: a start with its answer.
ANSWERED = """() => document.querySelector('#ownTimeClashes .own-time-head')
  && document.querySelector('#ownTimeSeats .own-time-head')"""

PRESSED = "#ownTimeSteps .chip-toggle.is-active"
TEXT = [
    "#ownTimeTitle",
    "#ownTimeTitle bdi",
    "#ownTimeSub",
    "#ownTimeDialog .ux-field-label",
    "#ownTimeEnd",
    "#ownTimeSteps .chip-toggle:not(.is-active)",
    "#ownTimeChoices .ux-seg-item",
    ".own-time-lock .ux-choice-title",
    ".own-time-lock .ux-choice-desc",
    "#ownTimeClashes .own-time-head",
    "#ownTimeClashes .own-time-lines li > span:last-child",
    "#ownTimeSeats .own-time-head span:last-child",
    "#ownTimeSeats .own-time-note",
]

#: What is wrong with the open window, as short findings.
WINDOW = r"""() => {
  const bad = [], box = el => el.getBoundingClientRect(), near = (a, b) => Math.abs(a - b) <= 1;
  const dialog = document.getElementById('ownTimeDialog'), edge = box(dialog), rtl = document.documentElement.dir === 'rtl';
  if (edge.left < -1 || edge.right > innerWidth + 1 || edge.top < -1 || edge.bottom > innerHeight + 1) bad.push('outside the screen');
  const inSight = el => { const at = box(el), hit = document.elementFromPoint(at.left + at.width / 2, at.top + at.height / 2); return el === hit || el.contains(hit); };
  dialog.querySelectorAll('#ownTimeStart, .ux-dialog-head button, .ux-dialog-foot button').forEach(el => { if (!inSight(el)) bad.push(`not in sight: ${el.id || el.textContent.trim() || 'close'}`); });
  dialog.querySelectorAll('*').forEach(el => {
    if (!el.getClientRects().length || !el.textContent.trim() || getComputedStyle(el).display === 'inline' || el.closest('.visually-hidden')) return;
    if (el.scrollWidth > el.clientWidth + 1) bad.push(`cut: "${el.textContent.trim().slice(0, 40)}"`);
  });
  dialog.querySelectorAll('bdi[dir="ltr"]').forEach(time => { if (time.getClientRects().length > 1) bad.push(`over two lines: ${time.textContent}`); });
  const lock = document.getElementById('ownTimeLock'), tick = box(lock);
  if (tick.width < 16 || tick.height < 16 || getComputedStyle(lock).clipPath !== 'none' || getComputedStyle(lock).opacity !== '1') bad.push('no tick box');
  const words = box(dialog.querySelector('.own-time-lock .ux-choice-title'));
  if (rtl ? words.right > tick.left : words.left < tick.right) bad.push('the tick box is not before its words');
  // The steps go on from line to line, the earliest first, none over another.
  const steps = [...dialog.querySelectorAll('[data-own-time-step]')].map(box);
  if (steps.length !== 7) bad.push(`${steps.length} steps`);
  steps.slice(1).forEach((step, i) => {
    const last = steps[i], sameLine = near(step.top, last.top);
    if (sameLine ? (rtl ? step.right > last.left : step.left < last.right) : step.top < last.bottom) bad.push(`step ${i + 2} is not after step ${i + 1}`);
  });
  if (innerWidth <= 560 && [...steps, box(document.getElementById('ownTimeStart'))].some(one => one.height < 44)) bad.push('too small for a finger');
  return bad;
}"""

#: Where the time and the buttons are: a start's answer must not move them.
PLACE = """() => ['ownTimeStart', 'ownTimeSave'].map(id => Math.round(document.getElementById(id).getBoundingClientRect().top))"""

#: How a class is drawn on the workspace: for each of its cards the day and the
#: row it stands in, its time line, and what is wrong with it.
DRAWN = r"""id => [...document.querySelectorAll(`#twGrid .tw-card[data-placement-id="${id}"]`)].filter(card => card.getClientRects().length).map(card => {
  const at = card.getBoundingClientRect(), line = card.querySelector('.tw-card-when'), text = line?.getBoundingClientRect(), bad = [];
  const middle = at.top + at.height / 2;
  const beside = [...card.closest('[role="grid"]').querySelectorAll('.tw-grid-slot-label')]
    .find(label => { const edge = label.getBoundingClientRect(); return middle > edge.top && middle < edge.bottom; });
  if (line && line.scrollWidth > line.clientWidth + 1) bad.push('its time is cut');
  if (line && (text.left < at.left - 1 || text.right > at.right + 1 || text.bottom > at.bottom + 1)) bad.push('its time is outside the card');
  return [card.closest('.tw-cell').dataset.day, /\d\d:\d\d/.exec(beside?.textContent || '')?.[0], line?.textContent.trim() || '', ...bad];
})"""

#: The same in split view.
DRAWN_SPLIT = r"""id => [...document.querySelectorAll(`.tws-pane .cell.filled[data-placement-id="${id}"]`)].map(card => {
  const at = card.getBoundingClientRect(), line = card.querySelector('.ctime'), text = line?.getBoundingClientRect(), bad = [];
  const beside = [...card.closest('.block-grid').querySelectorAll('.slbl')]
    .find(label => { const edge = label.getBoundingClientRect(); return at.top + at.height / 2 > edge.top && at.top + at.height / 2 < edge.bottom; });
  if (line && line.scrollWidth > line.clientWidth + 1 && getComputedStyle(line).display !== 'inline') bad.push('its time is cut');
  if (line && (text.left < at.left - 1 || text.right > at.right + 1 || text.bottom > at.bottom + 1)) bad.push('its time is outside the card');
  return [card.dataset.day, beside?.dataset.blockStart, line?.textContent.trim() || '', ...bad];
})"""

WORDS = {
    "en": {"later": "15 minutes later", "none": "No new clash", "slot": "Regular slot 10:50–12:05"},
    "ar": {
        "later": "متأخر بـ 15 دقيقة",
        "none": "لا تعارض جديد",
        "slot": "الفترة الأصلية 10:50–12:05",
    },
}


class OwnTimeBrowserTests(WorkspaceBrowserMixin, StaticLiveServerTestCase):
    maxDiff = None

    def setUp(self) -> None:
        super().setUp()
        fx = GroupScenario(2, 8, slot_config=LECTURES, lab_slot_config=LABS)
        lectures = {
            "S1": "SUN 09:00-10:15, TUE 09:00-10:15",
            "S2": "MON 10:50-12:05, WED 10:50-12:05",
        }
        self.cs112 = fx.course(2, "CS112", lectures, limit=20)
        fx.course(2, "PHYS101", {"S1": "SUN 10:30-11:45, THU 10:30-11:45"}, limit=60)
        fx.course(2, "GS104", {"S1": "TUE 14:45-16:25"}, limit=60)
        fx.course(2, "ENG102", {"S1": ENGLISH}, limit=60)
        # Still to place: a publish blocker (the workspace's loader waits for its count).
        fx.course(2, "STAT101", {"S1": ""}, limit=60)
        ai201 = fx.course(8, "AI201", {"S1": "SUN 16:10-17:25, TUE 16:10-17:25"}, limit=60)
        SectionPlacement.objects.filter(term_section=ai201["S1"]).update(
            own_start="16:10", regular_start="16:00"
        )
        self.ai201 = ai201["S1"]
        courses = ("CS112", "PHYS101", "GS104", "ENG102", "STAT101", "AI201")
        fx.plan("AI2", 2, *courses)
        fx.students("AI2", 2, 27, *courses)
        self.scenario_id, self.boards = fx.scenario.id, fx.boards

    def _open(self, where: str, language: str, theme: str, width: int, height: int):
        if where == "split":
            self.path = f"/timetable-workspace/split/?scenario={self.scenario_id}"
            return self._load(language, theme, width, height, ready=SPLIT_READY)
        self.path = f"/timetable-workspace/?scenario={self.scenario_id}&board={self.boards[2].id}"
        return self._load(language, theme, width, height, cards=2 * WEEK)

    def _times(self, section) -> list[tuple[str, ...]]:
        with live_server_paused(self.server_thread):
            rows = SectionPlacement.objects.filter(term_section=section).order_by("day")
            return [
                (row.day, row.start_time, row.end_time, row.own_start, row.regular_start)
                for row in rows
            ]

    def _card(self, page, where: str, section, day: str):
        """The class's card, brought into sight, with the keyboard on it."""
        with live_server_paused(self.server_thread):
            placement = SectionPlacement.objects.get(term_section=section, day=day)
        css = (
            '.tws-pane .cell.filled[data-placement-id="{}"]'
            if where == "split"
            else '#twGrid .tw-card[data-placement-id="{}"]'
        )
        card = page.locator(css.format(placement.id)).first
        card.scroll_into_view_if_needed()
        card.focus()
        return placement.id

    def _look(self, where: str, *looks: tuple[str, str, int, int]) -> None:
        """The window with a start that brings a clash, as each of ``looks``."""
        problems: dict[str, list] = {}
        for language, theme, width, height in looks:
            page, sent, errors = self._open(where, language, theme, width, height)
            self._card(page, where, self.cs112["S1"], "SUN")
            page.keyboard.press("Enter")
            page.keyboard.press("t")
            page.wait_for_selector("#ownTimeDialog[open]", timeout=10_000)
            before = page.evaluate(PLACE)
            page.get_by_role("button", name=WORDS[language]["later"]).click()
            page.wait_for_function(ANSWERED)
            found = page.evaluate(WINDOW) + page.evaluate(CONTRAST, [PRESSED])
            if page.locator("#ownTimeStart").input_value() != "09:15":
                found.append(page.locator("#ownTimeStart").input_value())
            # Five more minutes, with the keyboard: into PHYS101's time.
            page.locator("#ownTimeStart").press("ArrowUp")
            page.wait_for_function(
                "() => /PHYS101/.test(document.getElementById('ownTimeClashes').textContent)"
                " && document.querySelector('#ownTimeSeats .own-time-head')"
            )
            found += page.evaluate(WINDOW) + page.evaluate(CONTRAST, TEXT)
            # The lines of Arabic have parts of a pixel: one is a rounding, not a move.
            after = page.evaluate(PLACE)
            if height > 800 and any(abs(a - b) > 1 for a, b in zip(before, after, strict=True)):
                found.append(f"moved from {before} to {after}")
            # What the window and a selected class ask for by POST; nothing is saved.
            reads = ("/own-time/preview/", "/student-outcome-candidates/", "/repair/analyse/")
            found += [line for line in sent if not any(read in line for read in reads)]
            found += errors
            if found:
                problems[f"{language} {theme} {width}x{height}"] = found
            page.context.close()
        self.assertEqual(problems, {})

    def test_the_window_reads_and_fits_on_the_workspace(self) -> None:
        self._look("workspace", ("en", "light", 1440, 900), ("ar", "dark", 1366, 650))

    def test_the_window_reads_and_fits_on_a_phone(self) -> None:
        self._look("workspace", ("ar", "light", 390, 844), ("en", "dark", 390, 700))

    def test_the_window_reads_and_fits_in_split_view(self) -> None:
        self._look("split", ("en", "dark", 1366, 650), ("ar", "light", 1440, 900))

    def _type_save_undo(self, where: str, language: str) -> None:
        page, _sent, errors = self._open(where, language, "light", 1440, 900)
        slot, none = WORDS[language]["slot"], WORDS[language]["none"]
        drawn, panel = DRAWN, "twRightBody"
        if where == "split":
            drawn, panel = DRAWN_SPLIT, "twsRpanelBody"
            page.locator('.tws-pane[data-idx="0"] .gtab').nth(1).click()
            page.evaluate("openSelectionInspector()")
        monday = self._card(page, where, self.cs112["S2"], "MON")
        page.keyboard.press("Enter")
        page.keyboard.press("t")
        page.wait_for_selector("#ownTimeDialog[open]")
        page.keyboard.type("1040")
        page.wait_for_function(
            "none => document.getElementById('ownTimeClashes').textContent.includes(none)", arg=none
        )
        self.assertIn("11:55", page.locator("#ownTimeEnd").text_content())
        page.keyboard.press("Enter")
        page.wait_for_selector("#ownTimeDialog", state="hidden")
        moved = f"id => ({drawn})(id).some(one => one[2].includes('10:40'))"
        page.wait_for_function(moved, arg=monday)
        self.assertEqual(
            self._times(self.cs112["S2"]),
            [(day, "10:40", "11:55", "10:40", "10:50") for day in ("MON", "WED")],
        )
        self.assertEqual(page.evaluate(drawn, monday), [["MON", "10:50", "10:40–11:55"]])
        page.wait_for_function(
            "([id, slot]) => ['10:40', slot].every(one => document.getElementById(id).textContent.includes(one))",
            arg=[panel, slot],
        )
        # The keyboard is where it was: on the class, drawn again.
        page.wait_for_function(
            "id => document.activeElement.dataset.placementId === String(id)", arg=monday
        )
        if where == "split":
            page.keyboard.press("Control+z")
        else:
            page.locator("#twUndo").click()
        page.wait_for_function(f"id => !({moved})(id)", arg=monday)
        self.assertEqual(
            self._times(self.cs112["S2"]),
            [(day, "10:50", "12:05", "", "") for day in ("MON", "WED")],
        )
        self.assertEqual(errors, [])

    def test_a_start_typed_saved_and_undone_on_the_workspace(self) -> None:
        self._type_save_undo("workspace", "en")

    def test_a_start_typed_saved_and_undone_in_split_view(self) -> None:
        self._type_save_undo("split", "ar")

    def test_its_time_is_whole_in_the_plain_tables_too(self) -> None:
        """AI201 has its own time from the start: on its own board, whose plain
        tables have narrower columns and rows than a group's week."""
        with live_server_paused(self.server_thread):
            sunday = SectionPlacement.objects.get(term_section=self.ai201, day="SUN").id
        own = "16:10–17:25"
        for language, theme, width in (("en", "light", 1440), ("ar", "dark", 1366)):
            page, sent, errors = self._open("split", language, theme, width, 768)
            self.assertEqual(
                page.evaluate(DRAWN_SPLIT, sunday), [["SUN", "16:00", own], ["SUN", "16:00", own]]
            )
            self.assertEqual((sent, errors), ([], []))
            page.context.close()
            page, sent, errors = self._open("workspace", language, theme, width, 768)
            page.evaluate("id => selectBoard(id)", self.boards[8].id)
            for view in ("programme", "section"):
                page.locator(f'input[name="twGroupBy"][value="{view}"]').check(force=True)
                page.wait_for_function(
                    "([id, board]) => TW.loadedBoardId === board && document.querySelector(`#twGrid .tw-card[data-placement-id='${id}']`)",
                    arg=[sunday, self.boards[8].id],
                )
                self.assertEqual(page.evaluate(DRAWN, sunday), [["SUN", "16:00", own]], view)
            self.assertEqual((sent, errors), ([], []))
            page.context.close()
