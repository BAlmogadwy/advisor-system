"""The Timetable Workspace's student groups in a real browser (owner
2026-12-22; display only). docs/STUDENT-GROUPS.md.

27 regular students of AI2 Term 2, counted on CS112 (20 a section), are two
groups. Both take the one English section, 13:00-16:00 on four days over three
of the columns, and the one lab; their AI201 is taught on the Term 8 board, on
Tuesday while the lab still runs; STAT101 has no time yet.

* The weeks read and fit, in both languages and themes and in the wide font: a
  week never runs into the list of its courses, no line is cut, text is 4.5:1,
  and what the bar says after an edit moves nothing below it, with ten groups too.
* Chromium's own drag onto the English class gives a lecture the column under
  the pointer (mirrored in Arabic), and the groups are read once more.
* The arrows cross that class as one cell, and each of its columns keeps its
  own block toggle.
* A class of another board leads to that board, selected there.
* The filter folds a week without a match together with its courses.
"""

from __future__ import annotations

import os

os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "1")

import pytest
from django.contrib.staticfiles.testing import StaticLiveServerTestCase

from core.models import SectionPlacement
from tests.live_server_idle import live_server_paused
from tests.student_groups_support import GroupScenario
from tests.test_timetable_workspace_frame_browser import CONTRAST, FRAME
from tests.timetable_workspace_browser_support import WorkspaceBrowserMixin

pytest.importorskip("playwright.sync_api")


def _slots(*starts: str, minutes: int) -> list[dict[str, str]]:
    def end(start: str) -> str:
        total = int(start[:2]) * 60 + int(start[3:]) + minutes
        return f"{total // 60:02d}:{total % 60:02d}"

    return [{"label": start, "start": start, "end": end(start)} for start in starts]


#: The owner's own columns: 10:30 and 10:50 overlap, and so do 14:30 and 14:45.
LECTURES = _slots("09:00", "10:30", "10:50", "13:00", "14:30", "14:45", "16:00", minutes=75)
LABS = _slots("09:00", "10:45", "13:00", "14:45", "16:30", minutes=100)
ENGLISH = "SUN 13:00-16:00, MON 13:00-16:00, WED 13:00-16:00, THU 13:00-16:00"
#: Each week draws CS112 and AI201 twice, English four times and the lab once.
CARDS = 2 * (2 + 2 + 4 + 1)

TEXT = [
    ".tw-groups-intro",
    ".tw-level-head .tw-lane-note",
    ".tw-week-head .tw-lane-chip",
    ".tw-week-head .tw-group-meta",
    ".tw-week-clash span:last-child",
    ".tw-card-when",
    ".tw-card-overlay",
    ".tw-week-courses thead th",
    ".tw-week-courses tbody th",
    ".tw-week-line",
    '.tw-week-courses [data-missing="true"] td:nth-child(2)',
    "#twLaneChips .tw-lane-pick",
    "#twLaneStatus",
]
WOULD_CHANGE = {"en": "2 groups would change", "ar": "مجموعتان ستتغيّران"}

#: What is wrong with the weeks' layout, as short findings.
WEEKS = r"""() => {
  const bad = [];
  const box = el => el.getBoundingClientRect();
  const weeks = [...document.querySelectorAll('#twGrid .tw-week')];
  if (weeks.length !== 2) bad.push(`${weeks.length} weeks`);
  weeks.forEach((week, i) => {
    const table = box(week.querySelector('[role="grid"]')), list = box(week.querySelector('.tw-week-courses'));
    const apart = list.top >= table.bottom - 1 || list.left >= table.right - 1 || list.right <= table.left + 1;
    if (!apart) bad.push(`week ${i + 1}: the list over the table`);
    if (list.width < 230) bad.push(`week ${i + 1}: a list ${Math.round(list.width)}px wide`);
  });
  // A line of text wider than its box is cut.
  const lines = '.tw-card-when, .tw-card-overlay, .tw-week-courses :is(th, td), .tw-week-clash, .tw-lane-pick, #twLaneStatus, .tw-group-meta, .tw-lane-note';
  document.querySelectorAll(`#twCentre :is(${lines})`).forEach(el => {
    if (el.getClientRects().length && getComputedStyle(el).display !== 'inline' && el.scrollWidth > el.clientWidth + 1) bad.push(`cut: "${el.textContent.trim().slice(0, 30)}"`);
  });
  document.querySelectorAll('#twGrid .tw-card').forEach(card => {
    const edge = box(card);
    card.querySelectorAll('.tw-card-when, .tw-card-overlay').forEach(el => {
      const line = box(el);
      if (line.left < edge.left - 1 || line.right > edge.right + 1 || line.bottom > edge.bottom + 1) bad.push(`outside its card: "${el.textContent.trim()}"`);
    });
  });
  // However narrow, a clash's names and times are never broken over two lines.
  document.querySelectorAll('#twGrid .tw-week-clash').forEach(note => {
    const names = [...note.querySelectorAll('bdi')];
    if (names.length < 3) bad.push('a clash without its names and time');
    for (let width = 160; width <= 480; width += 8) {
      note.style.width = `${width}px`;
      const broken = names.find(el => el.getClientRects().length > 1);
      if (broken) { bad.push(`broken over two lines: "${broken.textContent}"`); break; }
    }
    note.style.width = '';
  });
  // The English class covers its three columns.
  const over = box(document.querySelector('#twGrid .tw-cell[data-parts]')).width / box(document.querySelector('#twGrid .tw-cell:not([data-parts])')).width;
  if (Math.abs(over - 3) > 0.1) bad.push(`English over ${over.toFixed(2)} columns`);
  return bad;
}"""

#: The bar says that both groups would change, as after an edit: its words, and
#: how far the board moved. ``others`` are programmes with the same two groups
#: on the board: four of them make ten chips, as on a real one.
SAY = r"""others => {
  const top = () => Math.round(document.querySelector('#twGrid [role="grid"]').getBoundingClientRect().top);
  const held = structuredClone(TW.studentGroups.held);
  const levels = held.boards[String(TW.loadedBoardId)].levels;
  others.forEach(program => levels.push({ ...structuredClone(levels[0]), program }));
  TW.studentGroups.held = TW.studentGroups.latest = held;
  renderGrid();
  if (document.querySelectorAll('#twLaneChips .tw-lane-pick').length !== 1 + levels.length * 2) return ['chips missing', 0];
  const before = top();
  const latest = structuredClone(TW.studentGroups.latest);
  latest.boards[String(TW.loadedBoardId)].levels[0].groups.forEach(group => { group.courses[0].section_id = -group.number; });
  TW.studentGroups.latest = latest;
  renderLaneBar();
  return [document.getElementById('twLaneStatus').textContent, top() - before];
}"""

#: Where the keyboard is: the day, the column and the course.
FOCUSED = r"""() => {
  const at = document.activeElement, cell = at.closest('[role="gridcell"]');
  return [cell?.dataset.day, cell?.dataset.start, at.querySelector('.tw-card-code')?.textContent].filter(Boolean).join(' ');
}"""

#: The block toggles of the first English class: the time each one names, and
#: the time of the column it is drawn in.
TOGGLES = r"""() => {
  const grid = document.querySelector('#twGrid .tw-week [role="grid"]');
  const heads = [...grid.querySelectorAll('.tw-grid-header')].slice(1);
  return [...grid.querySelector('.tw-cell[data-parts]').querySelectorAll('.tw-block-toggle')].map(toggle => {
    const edge = toggle.getBoundingClientRect(), x = edge.left + edge.width / 2;
    const head = heads.find(h => x > h.getBoundingClientRect().left && x < h.getBoundingClientRect().right);
    const time = /\d\d:\d\d/;
    return [time.exec(toggle.getAttribute('aria-label'))?.[0], time.exec(head?.textContent || '')?.[0], edge.width > 0];
  });
}"""


def _drop(page, source, cell, across: float) -> None:
    """Chromium's own drag of ``source`` onto ``cell``, ``across`` it (0 its
    left edge, 1 its right). Both must be in view: a drag never scrolls."""
    source.hover()
    page.mouse.down()
    box = cell.bounding_box()
    x, y = box["x"] + box["width"] * across, box["y"] + box["height"] / 2
    page.mouse.move(x, y, steps=8)
    # The first move starts the drag; Chromium sends dragover on the next one.
    page.mouse.move(x, y)
    page.mouse.up()


class WorkspaceGroupsBrowserTests(WorkspaceBrowserMixin, StaticLiveServerTestCase):
    maxDiff = None

    def setUp(self) -> None:
        super().setUp()
        fx = GroupScenario(2, 8, slot_config=LECTURES, lab_slot_config=LABS)
        lectures = {
            "S1": "SUN 09:00-10:15, TUE 09:00-10:15",
            "S2": "MON 10:50-12:05, WED 10:50-12:05",
        }
        self.cs112 = fx.course(2, "CS112", lectures, limit=20)
        fx.course(2, "GS104", {"S1": "TUE 14:45-16:25"}, limit=60)
        fx.course(2, "ENG102", {"S1": ENGLISH}, limit=60)
        # Still to place: a publish blocker (the loader waits for its count).
        fx.course(2, "STAT101", {"S1": ""}, limit=60)
        fx.course(8, "AI201", {"S1": "SUN 16:00-17:15, TUE 16:00-17:15"}, limit=60)
        courses = ("CS112", "GS104", "ENG102", "STAT101", "AI201")
        fx.plan("AI2", 2, *courses)
        fx.students("AI2", 2, 27, *courses)
        self.boards = fx.boards
        self.path = f"/timetable-workspace/?scenario={fx.scenario.id}&board={fx.boards[2].id}"

    def _open(self, language: str, theme: str = "light", width: int = 1440, height: int = 900):
        return self._load(language, theme, width, height, cards=CARDS)

    def test_the_weeks_read_and_fit_and_what_the_bar_says_moves_nothing(self) -> None:
        problems: dict[str, list] = {}
        looks = [(lang, theme, 1440, 900) for lang in ("en", "ar") for theme in ("light", "dark")]
        looks += [
            (lang, "light", *size)
            for lang in ("en", "ar")
            for size in ((1366, 650), (1920, 1000), (390, 844))
        ]
        for language, theme, width, height in looks:
            page, sent, errors = self._open(language, theme, width, height)
            found = page.evaluate(WEEKS)
            if width > 600:
                found += page.evaluate(FRAME, 1440)
                for others in ([], ["CS", "DS", "DS2", "IS"]):
                    said, moved = page.evaluate(SAY, others)
                    if [said, moved] != [WOULD_CHANGE[language], 0]:
                        found.append(f'the bar says "{said}" and the board moves {moved}px')
                    if not others:
                        found += page.evaluate(CONTRAST, TEXT)
            elif page.evaluate("document.documentElement.scrollWidth > innerWidth"):
                found.append("the page scrolls sideways")
            if sent or errors:
                found += [*sent, *errors]
            if found:
                problems[f"{language} {theme} {width}x{height}"] = found
            page.context.close()
        self.assertEqual(problems, {})

    def test_a_lecture_dropped_on_the_english_class_takes_the_column_under_the_pointer(
        self,
    ) -> None:
        moves = (
            # The last of its three columns: at the right in English, at the left in Arabic.
            ("en", "AI2|2|1", "S1", "SUN", "THU", 5 / 6),
            ("ar", "AI2|2|2", "S2", "WED", "SUN", 1 / 6),
        )
        for language, week, section, day, to, across in moves:
            page, sent, errors = self._open(language, height=1300)
            grid = page.locator(f'[role="grid"][data-group="week:{week}"]')
            grid.scroll_into_view_if_needed()
            placement = SectionPlacement.objects.get(term_section=self.cs112[section], day=day)
            _drop(
                page,
                grid.locator(f'.tw-card[data-placement-id="{placement.id}"]'),
                grid.locator(f'.tw-cell[data-day="{to}"][data-parts]'),
                across,
            )
            page.wait_for_function(
                'id => [...document.querySelectorAll(`.tw-week .tw-card[data-placement-id="${id}"]`)]'
                f".some(card => card.closest('.tw-cell').dataset.day === '{to}')",
                arg=placement.id,
            )
            page.wait_for_function("TW.studentGroups.latest !== TW.studentGroups.held")
            with live_server_paused(self.server_thread):
                placement.refresh_from_db()
            self.assertEqual(
                (placement.day, str(placement.start_time)[:5], str(placement.end_time)[:5]),
                (to, "14:45", "16:00"),
                language,
            )
            self.assertEqual(
                [line.rsplit("/ops/", 1)[-1] for line in sent],
                [f"tw/placements/{placement.id}/move/"],
            )
            self.assertEqual(sum(url.endswith("/student-groups/") for url in self.requested), 2)
            self.assertEqual(errors, [])
            page.context.close()

    def test_the_arrows_cross_the_english_class_as_one_cell_mirrored_in_arabic(self) -> None:
        for language, on, back in (
            ("en", "ArrowRight", "ArrowLeft"),
            ("ar", "ArrowLeft", "ArrowRight"),
        ):
            page, sent, errors = self._open(language)
            page.locator("#twGrid .tw-card").first.focus()
            walked = [page.evaluate(FOCUSED)]
            for key in (on, on, on, on, back, "ArrowDown"):
                page.keyboard.press(key)
                walked.append(page.evaluate(FOCUSED))
            self.assertEqual(
                walked,
                [
                    "SUN 09:00 CS112",
                    "SUN 10:30",
                    "SUN 10:50",
                    "SUN 13:00 ENG102",
                    "SUN 16:00 AI201",
                    "SUN 13:00 ENG102",
                    "MON 13:00 ENG102",
                ],
                language,
            )
            self.assertEqual(
                page.evaluate(TOGGLES),
                [["13:00", "13:00", True], ["14:30", "14:30", True], ["14:45", "14:45", True]],
                language,
            )
            self.assertEqual((sent, errors), ([], []), language)
            page.context.close()

    def test_a_class_of_another_board_leads_to_that_board(self) -> None:
        page, sent, errors = self._open("en")
        away = page.locator('#twGrid .tw-card[data-overlay="away"]').first
        placement = away.get_attribute("data-placement-id")
        away.click()
        page.get_by_role("button", name="Open Term 8").click()
        page.wait_for_function(
            "([board, id]) => TW.loadedBoardId === board && document.activeElement.dataset.placementId === id",
            arg=[self.boards[8].id, placement],
        )
        self.assertEqual(page.evaluate("String(TW.selectedPlacementId)"), placement)
        self.assertEqual((sent, errors), ([], []))

    def test_the_filter_folds_a_week_with_its_courses(self) -> None:
        page, sent, errors = self._open("en")
        page.locator("#twSearch").fill("cs112 s2")
        # The board's nine meetings, and the two of AI201 on Term 8.
        page.wait_for_function("document.getElementById('twSearchCount').textContent === '2 of 11'")
        shown = "[...document.querySelectorAll('.tw-week')].map(week => ['.tw-fold-toggle', '.tw-week-courses', '.tw-card']"
        self.assertEqual(
            page.evaluate(
                f"{shown}.map(css => week.querySelector(css).getClientRects().length > 0))"
            ),
            [[True, False, False], [False, True, True]],
        )
        self.assertEqual((sent, errors), ([], []))
