"""The split view's student groups in a real browser (owner 2026-12-22; display
only). docs/STUDENT-GROUPS.md.

The timetable of tests/test_timetable_workspace_groups_browser.py: 27 regular
students of AI2 Term 2 are two groups, with one English section over three of
the rows, one lab, and AI201 taught on the Term 8 board. Pane A holds Term 2
and shows one group's week at a time; pane B holds Term 8.

* The week reads and fits, in both languages and themes, in the wide font and
  beside the open side panel: each day under its name, the English class over
  its three rows, no line cut or under a mark, every tab in sight, text 4.5:1;
  what an edit would change is said on a short screen too.
* Twelve groups are all in sight; on a short screen the open one is, and a pane
  drawn again stays where the user scrolled it.
* Chromium's own drag gives a lecture the row under the pointer, also over the
  English class, and a lab the lab time of its row; the groups are read once
  more.
* The keyboard opens a group and stays on its tab.
* A class selected stays bright among the times without a suggestion.
* Each row the English class covers keeps its own block toggle.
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
from tests.test_timetable_workspace_groups_browser import ENGLISH, LABS, LECTURES, WOULD_CHANGE
from tests.timetable_workspace_browser_support import WorkspaceBrowserMixin

pytest.importorskip("playwright.sync_api")

#: Pane A holds the first group's week (CS112 twice, English four times, the
#: lab, AI201 twice) and pane B says why it has none.
READY = """document.querySelectorAll('.tws-pane[data-idx="0"] .week-grid .cell.filled').length === 9
  && document.querySelector('.tws-pane[data-idx="1"] .pane-note') && S.planLens.loaded"""

TEXT = [
    '.pane-note[data-tone="warning"] > span:last-child',
    '.pane-note[data-tone="info"] > span',
    ".week-tabs .gtab.on .tws-lane-chip",
    ".week-tabs .gtab.on .cx",
    ".week-tabs .gtab:not(.on) .tws-lane-chip",
    ".week-tabs .gtab:not(.on) .cx",
    ".week-grid .cell .ctime",
    ".week-grid .away .cid",
    ".week-grid .away .cboard",
    ".week-labs .lab-tag",
    ".pane-status .pane-groups",
    ".pane-status .pane-refresh",
]

#: What is wrong with pane A's week, as short findings.
WEEK = r"""() => {
  const bad = [];
  const box = el => el.getBoundingClientRect();
  const near = (a, b) => Math.abs(a - b) <= 1;
  const pane = document.querySelector('.tws-pane[data-idx="0"]');
  const grid = pane.querySelector('.week-grid');
  const rtl = document.documentElement.dir === 'rtl';
  // The lab with both marks a card can have.
  const lab = grid.querySelector('.cell:has(> .ctime):not(.away)');
  lab.classList.add('locked', 'clash', 'clash-warn');
  const heads = new Map([...grid.querySelectorAll('.dh')].map(head => [head.dataset.blockDay, box(head)]));
  const rows = new Map([...grid.querySelectorAll('.slbl')].map(label => [label.dataset.blockStart, box(label)]));
  const cells = [...grid.querySelectorAll('.slot-row > [data-day]')];
  // Seven rows of five days; the English class takes three of them on four days.
  if (cells.length !== 7 * 5 - 4 * 2) bad.push(`${cells.length} cells`);
  cells.forEach(cell => {
    const at = box(cell), day = heads.get(cell.dataset.day), times = (cell.dataset.covers || cell.dataset.start).split(' ');
    const name = `${cell.dataset.day} ${times.join('+')}`;
    if (!near(at.left, day.left) || !near(at.right, day.right)) bad.push(`${name} is not under its day`);
    if (!near(at.top, rows.get(times[0]).top) || !near(at.bottom, rows.get(times.at(-1)).bottom)) bad.push(`${name} is not in its rows`);
  });
  grid.querySelectorAll('.cell.filled').forEach(card => {
    const edge = box(card);
    card.querySelectorAll('.cid, .ctime, .cboard, .tw-pattern-label').forEach(line => {
      const at = box(line);
      if (line.scrollWidth > line.clientWidth + 1 && getComputedStyle(line).display !== 'inline') bad.push(`cut: "${line.textContent}"`);
      if (at.left < edge.left - 1 || at.right > edge.right + 1 || at.bottom > edge.bottom + 1 || at.top < edge.top - 1) bad.push(`outside its card: "${line.textContent}"`);
    });
  });
  // The English class covers its three rows: its card is as high as they are, but for a rim.
  const english = [...grid.querySelectorAll('.week-slot[data-covers*=" "]')];
  if (english.length !== 4) bad.push(`${english.length} classes of several rows`);
  english.forEach(slot => {
    if (box(slot).height - box(slot.querySelector('.cell')).height > 9) bad.push('the English class does not fill its rows');
  });
  const labs = box(pane.querySelector('.week-labs')).height;
  if (labs > 30) bad.push(`the folded lab times take ${labs}px`);
  // The marks of a card stand at the end of its name's line, and the time under it.
  const style = getComputedStyle(lab), name = box(lab.querySelector('.cid')), time = lab.querySelector('.ctime'), edges = box(lab);
  const marks = ['::before', '::after'].map(mark => parseFloat(getComputedStyle(lab, mark).width));
  if (marks.some(width => !(width > 5))) bad.push('a mark is not drawn');
  const free = rtl ? name.left - edges.left : edges.right - name.right;
  const needs = marks[0] + marks[1] + 2 * parseFloat(style.columnGap) + parseFloat(style.paddingInlineEnd) - 1;
  if (free < needs && box(time).top < name.bottom + 9) bad.push(`${free}px beside the name for the marks`);
  if (lab.scrollWidth > lab.clientWidth + 1) bad.push('a mark sticks out of its card');
  if (box(time).top < name.bottom - 1) bad.push('the time is beside the name');
  grid.querySelectorAll('.cell.filled').forEach(card => {
    const words = document.createRange();
    words.selectNodeContents(card.querySelector('.cid'));
    const line = words.getBoundingClientRect();
    if ((rtl ? box(card).right - line.right : line.left - box(card).left) > 12) bad.push(`"${words}" does not start at its card's side`);
  });
  const clash = grid.querySelector('.week-clash:not(.away)'), probe = clash.appendChild(document.createElement('i'));
  if (getComputedStyle(grid.querySelector('.away')).borderTopStyle !== 'dashed') bad.push("another board's class is not dashed");
  probe.style.cssText = 'color: var(--clash); background: var(--clash-bg)';
  const pink = getComputedStyle(probe), drawn = getComputedStyle(clash);
  if (drawn.borderInlineStartColor !== pink.color || drawn.backgroundColor !== pink.backgroundColor) bad.push('a clash is not pink');
  probe.remove();
  const tabs = pane.querySelector('.week-tabs');
  if (tabs.children.length !== 2) bad.push(`${tabs.children.length} tabs`);
  const [dot, word] = [...tabs.querySelectorAll('.gtab.on :is(.tws-lane-dot, bdi)')].map(box);
  if (rtl ? dot.left < word.right : dot.right > word.left) bad.push('the colour is not before the name');
  if (tabs.scrollHeight > tabs.clientHeight + 1 || tabs.scrollWidth > tabs.clientWidth + 1) bad.push('a tab is out of sight');
  const beside = [...pane.querySelectorAll('.pane-hd > *, .pane-hd > .pane-facts > *')].map(box);
  if (beside.length < 4) bad.push(`${beside.length} things in the head`);
  [...tabs.children].map(box).forEach((tab, i) => {
    if (beside.some(other => tab.left < other.right - 1 && other.left < tab.right - 1 && tab.top < other.bottom - 1 && other.top < tab.bottom - 1)) bad.push(`tab ${i + 1} over its neighbour`);
  });
  pane.querySelectorAll('.pane-note').forEach(note => {
    if (note.scrollWidth > note.clientWidth + 1 || !near(box(note).width, pane.querySelector('.pane-body').clientWidth)) bad.push(`a note does not fit: "${note.textContent.trim().slice(0, 30)}"`);
    if ([...note.querySelectorAll('bdi')].some(name => name.getClientRects().length > 1)) bad.push('a name or time is broken over two lines');
  });
  const body = pane.querySelector('.pane-body');
  if (body.scrollWidth > body.clientWidth + 1) bad.push('the week scrolls sideways');
  if (document.documentElement.scrollWidth > innerWidth) bad.push('the page scrolls sideways');
  return bad;
}"""

#: Pane A with two more groups of each program. On the first and then the last of them: the open
#: tab, and whether it is in sight; the same drawn again once the user has
#: scrolled down, and how far; whether the tabs had to scroll, and whether they
#: left the week its room.
AGAIN = r"""programs => {
  const id = String(S.panes[0].boardId), held = structuredClone(S.studentGroups.held);
  programs.forEach(program => held.boards[id].levels.push({ ...structuredClone(held.boards[id].levels[0]), program }));
  S.studentGroups.held = S.studentGroups.latest = held;
  renderPane(0);
  const pane = document.querySelector('.tws-pane[data-idx="0"]');
  const seen = () => { const on = pane.querySelector('.gtab.on'), at = on.getBoundingClientRect(), edge = on.parentElement.getBoundingClientRect();
    return [on.querySelector('bdi').textContent, at.top >= edge.top - 1 && at.bottom <= edge.bottom + 1]; };
  const first = seen();
  [...pane.querySelectorAll('.gtab')].at(-1).click();
  const chosen = seen();
  const down = pane.querySelector('.pane-body');
  down.scrollTop = 40;
  renderPane(0);
  const tabs = pane.querySelector('.week-tabs');
  return [first, chosen, seen(), Math.round(pane.querySelector('.pane-body').scrollTop), tabs.scrollHeight > tabs.clientHeight + 1, tabs.offsetHeight <= innerHeight / 10];
}"""

#: As after an edit that both groups would change by: what pane A says, and
#: whether its button can be seen and pressed.
SAY = r"""() => {
  const latest = structuredClone(S.studentGroups.latest);
  latest.boards[String(S.panes[0].boardId)].levels[0].groups.forEach(group => { group.courses[0].section_id = -group.number; });
  S.studentGroups.latest = latest;
  syncSplitGroupsStatus();
  const pane = document.querySelector('.tws-pane[data-idx="0"]'), button = pane.querySelector('.pane-refresh');
  const at = button.getBoundingClientRect(), edge = pane.getBoundingClientRect();
  const seen = at.width > 0 && at.bottom <= edge.bottom + 1 && document.elementFromPoint(at.left + at.width / 2, at.top + at.height / 2) === button;
  return [pane.querySelector('.pane-groups').firstChild.data.trim(), seen];
}"""

#: The block toggles of Monday's English class: the time each one names, and
#: the time of the row it is drawn in.
TOGGLES = r"""() => {
  const grid = document.querySelector('.tws-pane[data-idx="0"] .week-grid');
  const rows = [...grid.querySelectorAll('.slbl')];
  return [...grid.querySelectorAll('.week-slot[data-day="MON"] .tws-block-toggle')].map(toggle => {
    const at = toggle.getBoundingClientRect(), y = at.top + at.height / 2;
    const row = rows.find(label => y > label.getBoundingClientRect().top && y < label.getBoundingClientRect().bottom);
    return [toggle.dataset.start, row?.dataset.blockStart, at.width > 0];
  });
}"""


#: The tab the keyboard is on: its pane, its group, whether it is open, and
#: whether its ring is drawn inside it (the strip cuts the rest), on the open
#: tab 3:1 from its fill.
AT = r"""() => {
  const on = document.activeElement, ring = getComputedStyle(on), open = on.getAttribute('aria-pressed') === 'true';
  const light = colour => colour.match(/[\d.]+/g).slice(0, 3).map(x => (x / 255 <= 0.03928 ? x / 255 / 12.92 : ((x / 255 + 0.055) / 1.055) ** 2.4))
    .reduce((sum, x, i) => sum + x * [0.2126, 0.7152, 0.0722][i], 0.05);
  const [a, b] = [ring.outlineColor, ring.backgroundColor].map(light);
  const seen = on.matches(':focus-visible') && ring.outlineStyle === 'solid' && parseFloat(ring.outlineWidth) >= 2
    && parseFloat(ring.outlineOffset) <= -2 && (!open || Math.max(a, b) / Math.min(a, b) >= 3);
  return [on.closest('.tws-pane')?.dataset.idx, on.querySelector('bdi')?.textContent, open, seen];
}"""


def _drop(page, source, cell, row: str) -> None:
    """A drag as a person's: pick ``source`` up, see where ``cell`` is now (the
    line of the suggestions has moved the table) and let go on it at the lower
    edge of ``row``. Both must be in view: a drag never scrolls."""
    source.hover()
    page.mouse.down()
    box = source.bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2 + 8, box["y"] + box["height"] / 2, steps=2)
    page.wait_for_selector(".tws-assist-summary")
    box = cell.bounding_box()
    label = page.locator(f'.tws-pane[data-idx="0"] .week-grid .slbl[data-block-start="{row}"]')
    edge = label.bounding_box()
    x, y = box["x"] + box["width"] / 2, edge["y"] + edge["height"] - 3
    page.mouse.move(x, y, steps=8)
    # Chromium sends dragover for a place on the next move there.
    page.mouse.move(x, y)
    page.mouse.up()


class SplitGroupsBrowserTests(WorkspaceBrowserMixin, StaticLiveServerTestCase):
    maxDiff = None

    def setUp(self) -> None:
        super().setUp()
        fx = GroupScenario(2, 8, slot_config=LECTURES, lab_slot_config=LABS)
        lectures = {
            "S1": "SUN 09:00-10:15, TUE 09:00-10:15",
            "S2": "MON 10:50-12:05, WED 10:50-12:05",
        }
        self.cs112 = fx.course(2, "CS112", lectures, limit=20)
        self.gs104 = fx.course(2, "GS104", {"S1": "TUE 14:45-16:25"}, limit=60)
        fx.course(2, "ENG102", {"S1": ENGLISH}, limit=60)
        fx.course(2, "STAT101", {"S1": ""}, limit=60)
        fx.course(8, "AI201", {"S1": "SUN 16:00-17:15, TUE 16:00-17:15"}, limit=60)
        courses = ("CS112", "GS104", "ENG102", "STAT101", "AI201")
        fx.plan("AI2", 2, *courses)
        fx.students("AI2", 2, 27, *courses)
        self.path = f"/timetable-workspace/split/?scenario={fx.scenario.id}"

    def _open(self, language: str, theme: str = "light", width: int = 1440, height: int = 900):
        return self._load(language, theme, width, height, ready=READY)

    def test_the_week_reads_and_fits(self) -> None:
        problems: dict[str, list] = {}
        looks = [
            (lang, theme, 1440, 900, "") for lang in ("en", "ar") for theme in ("light", "dark")
        ]
        sizes = ((1366, 650, ""), (2560, 1300, ""), (1366, 768, "side panel"))
        looks += [(lang, "light", *size) for lang in ("en", "ar") for size in sizes]
        for language, theme, width, height, beside in looks:
            page, sent, errors = self._open(language, theme, width, height)
            if beside:
                page.evaluate("openSelectionInspector()")
                page.wait_for_function(
                    "document.querySelector('.tws-pane').getBoundingClientRect().width < innerWidth * 0.42"
                )
            found = page.evaluate(WEEK)
            if page.evaluate(SAY) != [WOULD_CHANGE[language], True]:
                found.append(f"what would change: {page.evaluate(SAY)}")
            found += page.evaluate(CONTRAST, TEXT)
            found += [*sent, *errors]
            if found:
                problems[f"{language} {theme} {width}x{height} {beside}".strip()] = found
            page.context.close()
        self.assertEqual(problems, {})

    def test_many_groups_are_in_sight_and_a_pane_stays_where_the_user_left_it(self) -> None:
        for width, height, scrolls in ((1440, 900, False), (1366, 650, True)):
            page, sent, errors = self._open("en", width=width, height=height)
            # On the small screen more of them than two lines hold in any letters.
            more = ["COE", "COE2", "CYP", "CYP2"] if scrolls else []
            self.assertEqual(
                page.evaluate(AGAIN, ["AI", "CS", "DS", "DS2", *more, "IS"]),
                [["AI2 2-1", True], ["IS 2-2", True], ["IS 2-2", True], 40, scrolls, True],
                f"{width}x{height}",
            )
            self.assertEqual((sent, errors), ([], []))
            page.context.close()

    def test_a_class_dropped_on_a_week_takes_the_time_under_the_pointer(self) -> None:
        english = '.week-slot[data-day="{}"][data-covers*=" "] .cell'
        moves = (
            # The last of the English class's three rows, and in Arabic its first.
            ("en", 0, self.cs112["S1"], "SUN", "THU", english.format("THU"), "14:45", "16:00"),
            ("ar", 1, self.cs112["S2"], "WED", "SUN", english.format("SUN"), "13:00", "14:15"),
            # The lab in the row of 16:00: the lab time drawn there.
            (
                "en",
                0,
                self.gs104["S1"],
                "TUE",
                "THU",
                '.cell[data-day="THU"][data-start="16:00"]',
                "16:30",
                "18:10",
            ),
        )
        for language, tab, section, day, to, target, start, end in moves:
            page, sent, errors = self._open(language, height=1300)
            pane = page.locator('.tws-pane[data-idx="0"]')
            pane.locator(".gtab").nth(tab).click()
            placement = SectionPlacement.objects.get(term_section=section, day=day)
            card = pane.locator(f'.week-grid .cell[data-placement-id="{placement.id}"]')
            row = "16:00" if start == "16:30" else start
            _drop(page, card, pane.locator(f".week-grid {target}"), row)
            page.wait_for_function(
                "([id, day]) => document.querySelector("
                '`.tws-pane[data-idx="0"] .week-grid .cell[data-placement-id="${id}"]`)?.dataset.day === day',
                arg=[placement.id, to],
            )
            page.wait_for_function("S.studentGroups.latest !== S.studentGroups.held")
            with live_server_paused(self.server_thread):
                placement.refresh_from_db()
            self.assertEqual(
                (placement.day, str(placement.start_time)[:5], str(placement.end_time)[:5]),
                (to, start, end),
                language,
            )
            # The drag's own analysis is a read by POST; the move is the one write.
            writes = [line for line in sent if "/student-outcome-candidates/" not in line]
            self.assertEqual(
                [line.rsplit("/ops/", 1)[-1] for line in writes],
                [f"tw/placements/{placement.id}/move/"],
            )
            self.assertEqual(sum(url.endswith("/student-groups/") for url in self.requested), 2)
            self.assertEqual(errors, [])
            page.context.close()

    def test_the_keyboard_opens_a_group_and_stays_on_its_tab(self) -> None:
        page, sent, errors = self._open("en")
        page.locator('.tws-pane[data-idx="0"] .gtab').first.focus()
        page.keyboard.press("Tab")
        self.assertEqual(page.evaluate(AT), ["0", "AI2 2-2", False, True])
        page.keyboard.press("Enter")
        self.assertEqual(page.evaluate(AT), ["0", "AI2 2-2", True, True])
        self.assertEqual(
            page.locator('.tws-pane[data-idx="0"] .week-grid .cid')
            .all_text_contents()
            .count("CS112 S2"),
            2,
        )
        # An answer that draws the panes again leaves the keyboard there.
        page.evaluate("readSplitGroups({ renew: true })")
        page.wait_for_function("!splitGroupsRead")
        self.assertEqual(page.evaluate(AT), ["0", "AI2 2-2", True, True])
        self.assertEqual((sent, errors), ([], []))

    def test_the_class_selected_stays_bright_among_the_times_without_a_suggestion(self) -> None:
        page, _sent, errors = self._open("en")
        week = '.tws-pane[data-idx="0"] .week-grid'
        page.locator(f"{week} .cell:has(> .ctime):not(.away)").click()
        page.wait_for_selector(f"{week} .cell:is(.assist-clean, .assist-risky, .assist-avoid)")
        faded = """week => [...document.querySelectorAll(`${week} .cell`)].filter(cell => getComputedStyle(cell).opacity < 1)
          .map(cell => cell.classList.contains('selected'))"""
        found = page.evaluate(faded, week)
        self.assertTrue(found, "the times without a suggestion are pale")
        self.assertNotIn(True, found)
        self.assertEqual(errors, [])

    def test_each_row_under_the_english_class_keeps_its_block_toggle(self) -> None:
        for language in ("en", "ar"):
            page, sent, errors = self._open(language)
            self.assertEqual(
                page.evaluate(TOGGLES),
                [["13:00", "13:00", True], ["14:30", "14:30", True], ["14:45", "14:45", True]],
                language,
            )
            # The pointer over the class shows all three.
            slot = '.tws-pane[data-idx="0"] .week-slot[data-day="MON"]'
            page.locator(f"{slot} .cell").hover()
            page.wait_for_function(
                "slot => [...document.querySelectorAll(`${slot} .tws-block-toggle`)].every(one => getComputedStyle(one).opacity === '1')",
                arg=slot,
                timeout=5000,
            )
            self.assertEqual((sent, errors), ([], []), language)
            page.context.close()
