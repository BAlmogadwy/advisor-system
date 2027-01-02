"""The split view's cells that hold several classes, in a real browser.

By section number and by programme the split view drew the first class of a cell
only. Term 2 here: three lectures on Sunday at 09:00, two English sections on
the same four afternoons, two labs on Thursday at 09:00, and a lab in the last
of the lab times. tests/frontend/timetable-split-cells.test.cjs has the rules.

* The tables read and fit, in both languages and themes, in the wide font, on the
  narrowest and on a short screen and beside the open side panel: every class is
  there and can be scrolled to; the classes of a cell stand one under the other
  from its top, in its row and day; no name is cut and no word over another.
* On a short screen the mouse wheel reaches the last of the lab times; under a
  group's week they stay the low box they were.
* Chromium's own drag takes a class out of a shared cell, and another one into
  one, let go on the second of its classes.
* The corner of a shared cell blocks its time, once; the marks of the class there
  give way to the button, those of the others do not.
* The class selected stays bright beside its neighbours; the padlock stays in its
  corner whatever a suggestion draws; the day names cover what scrolls under them.
"""

from __future__ import annotations

import os

os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "1")

import pytest
from django.contrib.staticfiles.testing import StaticLiveServerTestCase

from core.models import SectionPlacement, TimetableScenario
from tests.live_server_idle import live_server_paused
from tests.student_groups_support import GroupScenario
from tests.test_timetable_workspace_frame_browser import CONTRAST
from tests.test_timetable_workspace_groups_browser import ENGLISH, LABS, LECTURES, _slots
from tests.timetable_workspace_browser_support import WorkspaceBrowserMixin

pytest.importorskip("playwright.sync_api")

EVENING = [{**slot, "online_only": True} for slot in _slots("15:50", "17:40", "19:30", minutes=100)]
PANE = '.tws-pane[data-idx="0"]'
READY = """S.panes[0].boardData && S.panes[1].boardData && S.planLens.loaded && S.studentGroups.held
  && document.querySelector('.tws-pane[data-idx="1"] .cell.filled')"""
#: The classes of the sections S1: CS112, MATH101 and IS201 twice, English twice
#: on four days, three labs. By programme the two of S2 stand with them.
CLASSES = {"section": 2 + 2 + 2 + 2 * 4 + 3, "programme": 2 + 2 + 2 + 2 * 4 + 3 + 2}
#: The cells of several classes: two of lectures, four of English, one of labs.
SHARED = 7

#: What is wrong with pane A's tables, as short findings.
TABLES = r"""([classes, shared]) => {
  const bad = [], box = el => el.getBoundingClientRect(), near = (a, b) => Math.abs(a - b) <= 1;
  const pane = document.querySelector('.tws-pane[data-idx="0"]'), body = pane.querySelector('.pane-body');
  const rtl = document.documentElement.dir === 'rtl';
  const slots = [...pane.querySelectorAll('.week-slot')], cards = [...pane.querySelectorAll('.cell.filled')];
  if (cards.length !== classes || new Set(cards.map(card => card.dataset.placementId)).size !== classes) bad.push(`${cards.length} classes`);
  const several = slots.filter(slot => slot.querySelectorAll('.cell').length > 1);
  if (several.length !== shared) bad.push(`${several.length} shared cells`);
  // An English pattern is a line of its own, as in a group's week.
  slots.flatMap(slot => [...slot.querySelectorAll('.tw-pattern-label')]).forEach(line => {
    if (box(line).top < box(line.parentElement.querySelector('.cid')).bottom - 1) bad.push(`"${line.textContent}" is beside a name`);
  });
  // Two programmes in a class's badge, and every mark a class can have, on the
  // first and the last of a cell.
  pane.querySelectorAll('.week-slot .plan-badges > span').forEach(one => { one.textContent = 'AI2 DS2'; });
  const marked = slots.flatMap(slot => [slot.firstElementChild, [...slot.querySelectorAll('.cell')].at(-1)]);
  marked.forEach(card => card.classList.add('locked', 'clash', 'clash-warn'));
  const name = card => `${card.querySelector('.cid').textContent.trim()} ${card.dataset.day} ${card.dataset.start}`;
  // In sight, or scrolled to by the user: a box that only hides the rest is not.
  cards.forEach(card => {
    for (let a = card.parentElement; a !== pane.parentElement; a = a.parentElement) {
      const how = getComputedStyle(a).overflowY, at = box(card), edge = box(a);
      if (how === 'visible' || (at.top >= edge.top - 4 && at.bottom <= edge.bottom + 4)) continue;
      if (how !== 'auto' && how !== 'scroll') bad.push(`${name(card)} cannot be reached`);
      break;
    }
  });
  pane.querySelectorAll('.block-grid').forEach(grid => {
    const rows = [...grid.querySelectorAll('.slot-row')], first = [...rows[0].children].map(box);
    rows.forEach((row, r) => {
      const at = [...row.children].map(box);
      if (at.length !== 6) bad.push(`${at.length - 1} days in row ${r + 1}`);
      if (at.some((cell, day) => !near(cell.left, first[day].left) || !near(cell.right, first[day].right))) bad.push(`row ${r + 1} of ${grid.className}: a day is not under the others`);
      if (at.some(cell => !near(cell.top, at[0].top) || !near(cell.bottom, at[0].bottom))) bad.push(`row ${r + 1} of ${grid.className}: a cell is not as high as the row`);
      if (r && at[0].top < box(rows[r - 1].lastElementChild).bottom - 1) bad.push(`row ${r + 1} of ${grid.className} is over the one before`);
    });
  });
  slots.forEach(slot => {
    const at = [...slot.querySelectorAll('.cell')].map(box), edge = box(slot);
    if (at[0].top < edge.top || at[0].top > edge.top + 5 || at.at(-1).bottom > edge.bottom) bad.push('the classes do not stand at the top of their cell');
    if (at.some(one => one.left < edge.left || one.left > edge.left + 5 || one.right > edge.right || one.right < edge.right - 5)) bad.push('a class is not as wide as its cell');
    if (at.some(one => one.height < 21.5)) bad.push('a class is too low');
    if (at.slice(1).some((one, i) => one.top < at[i].bottom)) bad.push('one class over another');
  });
  slots.flatMap(slot => [...slot.querySelectorAll('.cell')]).forEach(card => {
    const edge = box(card), title = card.querySelector('.cid');
    card.querySelectorAll('.cid, .ctime, .tw-pattern-label, .plan-badges, .plan-badges > span').forEach(line => {
      const at = box(line);
      if (!at.width) return;
      if (line.scrollWidth > line.clientWidth + 1 && getComputedStyle(line).display !== 'inline') bad.push(`cut in ${name(card)}: "${line.textContent.trim()}"`);
      if (at.left < edge.left - 1 || at.right > edge.right + 1 || at.top < edge.top - 1 || at.bottom > edge.bottom + 1) bad.push(`outside ${name(card)}: "${line.textContent.trim()}"`);
    });
    const words = document.createRange();
    words.selectNodeContents(title);
    const start = words.getBoundingClientRect();
    if ((rtl ? edge.right - start.right : start.left - edge.left) > 12) bad.push(`${name(card)} does not start at its card's side`);
    if (!marked.includes(card)) return;
    // The time and the pattern are under the name; the programmes too, or beside it.
    const named = box(title);
    card.querySelectorAll('.ctime, .tw-pattern-label, .plan-badges').forEach(line => {
      const at = box(line), under = at.top >= named.bottom - 1;
      const beside = line.matches('.plan-badges') && (rtl ? at.right <= named.left + 1 : at.left >= named.right - 1);
      if (at.width && !under && !beside) bad.push(`over the name of ${name(card)}: "${line.textContent.trim()}"`);
    });
    // Both marks are drawn on the name's own line, in what it leaves of the card; a
    // code too long for that has them on a line of their own.
    const style = getComputedStyle(card), marks = ['::before', '::after'].map(mark => parseFloat(getComputedStyle(card, mark).width));
    if (marks.some(width => !(width > 5))) bad.push(`a mark of ${name(card)} is not drawn`);
    const free = rtl ? named.left - edge.left : edge.right - named.right;
    const needs = marks[0] + marks[1] + 2 * parseFloat(style.columnGap) + parseFloat(style.paddingInlineEnd) - 1;
    if (free < needs && edge.height < named.height + 9) bad.push(`${free}px beside the name of ${name(card)} for its marks`);
    if (card.scrollWidth > card.clientWidth + 1) bad.push(`a mark sticks out of ${name(card)}`);
  });
  // Labs higher than the pane are scrolled with their day names in sight.
  body.scrollTop = 99999;
  const days = box(pane.querySelector('.lab-grid .pane-ruler'));
  if (days.height && days.top < box(body).top - 6) bad.push('the day names of the labs are scrolled away');
  if (body.scrollWidth > body.clientWidth + 1) bad.push('the tables scroll sideways');
  if (document.documentElement.scrollWidth > innerWidth) bad.push('the page scrolls sideways');
  return [...new Set(bad)];
}"""

#: Whether the class of that id is what the user sees at its middle.
SEEN = """id => { const card = document.querySelector(`.tws-pane[data-idx="0"] .cell[data-placement-id="${id}"]`), at = card.getBoundingClientRect();
  return card.contains(document.elementFromPoint(at.left + at.width / 2, at.top + at.height / 2)); }"""


class SplitCellsBrowserTests(WorkspaceBrowserMixin, StaticLiveServerTestCase):
    maxDiff = None

    def setUp(self) -> None:
        super().setUp()
        fx = GroupScenario(2, 8, slot_config=LECTURES, lab_slot_config=[*LABS, *EVENING])
        twice = "SUN 09:00-10:15, TUE 09:00-10:15"
        self.made = {
            "CS112": fx.course(2, "CS112", {"S1": twice, "S2": "MON 10:50-12:05"}),
            "MATH101": fx.course(2, "MATH101", {"S1": twice}),
            # On Tuesday ten minutes off the row, so it says its time.
            "IS201": fx.course(2, "IS201", {"S1": "SUN 09:00-10:15, TUE 09:10-10:25"}),
            "ENG101": fx.course(2, "ENG101", {"S1": ENGLISH}),
            "ENG102": fx.course(2, "ENG102", {"S1": ENGLISH}),
            "GS104": fx.course(2, "GS104", {"S1": "THU 09:00-10:40"}),
            "GS112": fx.course(2, "GS112", {"S1": "THU 09:00-10:40"}),
            "CHEM101": fx.course(2, "CHEM101", {"S1": "WED 19:30-21:10", "S2": "MON 19:30-21:10"}),
        }
        fx.course(8, "AI201", {"S1": "SUN 16:00-17:15"})
        fx.plan("AI2", 2, *self.made)
        fx.students("AI2", 2, 27, *self.made)
        self.scenario_id = fx.scenario.id
        self.path = f"/timetable-workspace/split/?scenario={fx.scenario.id}"

    def _open(self, view: str, language="en", theme="light", width=1440, height=900):
        page, sent, errors = self._load(language, theme, width, height, ready=READY)
        self._show(page, view)
        return page, sent, errors

    def _show(self, page, view: str) -> None:
        page.evaluate("view => setSplitGroupBy(view)", view)
        page.wait_for_function(
            "count => document.querySelectorAll('.tws-pane[data-idx=\"0\"] .cell.filled').length === count",
            arg=CLASSES[view],
        )

    def _placement(self, code: str, day: str, section: str = "S1") -> SectionPlacement:
        with live_server_paused(self.server_thread):
            return SectionPlacement.objects.get(term_section=self.made[code][section], day=day)

    def _card(self, page, code: str, day: str, section: str = "S1"):
        placement = self._placement(code, day, section)
        return page.locator(f'{PANE} .cell[data-placement-id="{placement.id}"]')

    def test_the_tables_read_and_fit(self) -> None:
        problems: dict[str, list] = {}
        looks = [
            (lang, theme, 1440, 900, "") for lang in ("en", "ar") for theme in ("light", "dark")
        ]
        sizes = ((1120, 800, ""), (1366, 650, ""), (2560, 1300, ""), (1366, 768, "side panel"))
        looks += [(lang, "light", *size) for lang in ("en", "ar") for size in sizes]
        for language, theme, width, height, beside in looks:
            page, sent, errors = self._open("section", language, theme, width, height)
            if beside:
                page.evaluate("openSelectionInspector()")
                page.wait_for_function(
                    "document.querySelector('.tws-pane').getBoundingClientRect().width < innerWidth * 0.42"
                )
            for view in CLASSES:
                self._show(page, view)
                found = page.evaluate(TABLES, [CLASSES[view], SHARED])
                found += page.evaluate(CONTRAST, [".week-slot .cid", ".week-slot .ctime"])
                found += [*sent, *errors]
                if found:
                    problems[f"{view} {language} {theme} {width}x{height} {beside}".strip()] = found
            page.context.close()
        self.assertEqual(problems, {})

    def test_the_wheel_reaches_the_last_lab_time_on_a_short_screen(self) -> None:
        # The first tab has a shared lab cell, so its labs are as high as they
        # need; the second has none, and its labs scroll in their own box.
        for tab, section, day in ((0, "S1", "WED"), (1, "S2", "MON")):
            page, sent, errors = self._open("section", height=650, width=1366)
            page.locator(f"{PANE} .gtab").nth(tab).click()
            placement = self._placement("CHEM101", day, section)
            self.assertFalse(page.evaluate(SEEN, placement.id), "out of sight at first")
            pane = page.locator(f"{PANE} .pane-body").bounding_box()
            # In Firefox one turn scrolls a page at most.
            for up_from_the_foot in (pane["height"] - 30, *[20] * 5):
                page.mouse.move(
                    pane["x"] + pane["width"] / 2, pane["y"] + pane["height"] - up_from_the_foot
                )
                page.mouse.wheel(0, 2000)
                page.wait_for_timeout(150)
            page.wait_for_function(SEEN, arg=placement.id, timeout=5000)
            self.assertEqual((sent, errors), ([], []))
            page.context.close()

    def test_the_lab_times_under_a_week_keep_their_low_box(self) -> None:
        page, _sent, errors = self._load("en", "light", 1440, 900, ready=READY)
        page.locator(f"{PANE} .week-labs .block-head").click()
        page.wait_for_selector(f"{PANE} .week-labs .week-slot")
        labs = page.evaluate("""() => {
          const body = document.querySelector('.tws-pane[data-idx="0"] .pane-body'), box = body.querySelector('.week-labs');
          const grid = box.querySelector('.lab-grid'), most = Math.max(parseFloat(getComputedStyle(box).minHeight), body.clientHeight * 0.34);
          return [box.querySelectorAll('.week-slot .cell').length, box.offsetHeight <= most + 1,
            grid.scrollHeight > grid.clientHeight + 1 && getComputedStyle(grid).overflowY];
        }""")
        self.assertEqual(labs, [3, True, "auto"], "its labs, beside the week, scrolled there")
        self.assertEqual(errors, [])

    def test_a_class_is_dragged_out_of_a_shared_cell_and_into_one(self) -> None:
        free = f'{PANE} .cell:not(.filled)[data-day="WED"][data-start="09:00"]'
        moves = (
            # The second of three classes; then another, onto the second of two.
            ("en", "MATH101", "SUN", lambda page: page.locator(free).first, "WED"),
            ("ar", "IS201", "SUN", lambda page: self._card(page, "MATH101", "TUE"), "TUE"),
        )
        for language, code, day, target_on, to in moves:
            page, sent, errors = self._open("section", language, height=1300)
            placement = self._placement(code, day)
            source, target = self._card(page, code, day), target_on(page)
            source.hover()
            page.mouse.down()
            box = source.bounding_box()
            page.mouse.move(box["x"] + box["width"] / 2 + 8, box["y"] + box["height"] / 2, steps=2)
            page.wait_for_selector(".tws-assist-summary")
            box = target.bounding_box()
            x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
            page.mouse.move(x, y, steps=8)
            # Chromium sends dragover for a place on the next move there.
            page.mouse.move(x, y)
            page.mouse.up()
            page.wait_for_function(
                "([id, day]) => document.querySelector("
                """`.tws-pane[data-idx="0"] .cell[data-placement-id="${id}"]`)?.dataset.day === day""",
                arg=[placement.id, to],
            )
            with live_server_paused(self.server_thread):
                placement.refresh_from_db()
            self.assertEqual(
                (placement.day, str(placement.start_time)[:5], str(placement.end_time)[:5]),
                (to, "09:00", "10:15"),
                language,
            )
            # The drag's own analysis is a read by POST; the move is the one write.
            writes = [line for line in sent if "/student-outcome-candidates/" not in line]
            self.assertEqual(
                [line.rsplit("/ops/", 1)[-1] for line in writes],
                [f"tw/placements/{placement.id}/move/"],
            )
            self.assertEqual(errors, [])
            page.context.close()

    def test_the_corner_of_a_shared_cell_blocks_its_time(self) -> None:
        for language in ("en", "ar"):
            page, _sent, errors = self._open("section", language)
            cards = [self._card(page, code, "SUN") for code in ("CS112", "IS201")]
            for card in cards:
                card.evaluate("card => card.classList.add('locked', 'clash')")
            box = cards[0].bounding_box()
            x = box["x"] + (9 if language == "ar" else box["width"] - 9)
            page.mouse.move(x, box["y"] + 9)
            page.wait_for_function(
                "slot => getComputedStyle(document.querySelector(slot)).opacity === '1'",
                arg=f'{PANE} .week-slot[data-day="SUN"] > .tws-block-toggle',
                timeout=5000,
            )
            marks = """card => { const [lock, dot] = ['::before', '::after'].map(mark => getComputedStyle(card, mark));
              return [parseFloat(lock.insetInlineEnd) >= 14, dot.visibility]; }"""
            self.assertEqual(
                [card.evaluate(marks) for card in cards],
                [[True, "hidden"], [False, "visible"]],
                language,
            )
            page.mouse.click(x, box["y"] + 9)
            page.wait_for_selector(
                f'{PANE} .week-slot[data-day="SUN"][data-covers="09:00"] > .tws-block-toggle[aria-pressed="true"]'
            )
            with live_server_paused(self.server_thread):
                scenario = TimetableScenario.objects.get(id=self.scenario_id)
                self.assertEqual(
                    [(row["day"], row["start"]) for row in scenario.blocked_slots],
                    [("SUN", "09:00")],
                    language,
                )
                TimetableScenario.objects.filter(id=self.scenario_id).update(blocked_slots=[])
            self.assertEqual(errors, [])
            page.context.close()

    def test_what_is_drawn_over_a_class_does_not_hide_it(self) -> None:
        page, _sent, errors = self._open("section")
        chosen = self._card(page, "MATH101", "SUN")
        chosen.click()
        page.wait_for_selector(f"{PANE} .cell:is(.assist-clean, .assist-risky, .assist-avoid)")
        pale = [
            card.evaluate("card => getComputedStyle(card).opacity < 1")
            for card in (self._card(page, "CS112", "SUN"), chosen, self._card(page, "IS201", "SUN"))
        ]
        self.assertEqual(pale, [True, False, True], "the class selected is the bright one")
        # The padlock where a suggestion has a frame or a sweep of its own; the
        # sweep is an animation, and these tests switch them off.
        locks = chosen.evaluate("""card => ['', 'assist-loading', 'assist-best'].map(state => {
          document.querySelectorAll('style').forEach(style => { if (style.textContent.includes('animation: none')) style.remove(); });
          card.className = `cell filled locked ${state}`;
          const mark = getComputedStyle(card, '::before');
          return [mark.content, mark.width, mark.height, mark.transform, mark.animationName, mark.borderTopWidth, mark.insetInlineEnd].join(' ');
        })""")
        self.assertEqual(locks, [locks[0]] * 3)
        self.assertEqual(errors, [])
        page.context.close()

        # Scrolled up, a class goes under the day names with its marks.
        page, _sent, errors = self._open("section")
        self._card(page, "CS112", "SUN").evaluate("card => card.classList.add('clash')")
        over = page.evaluate("""() => {
          const body = document.querySelector('.tws-pane[data-idx="0"] .pane-body'), card = body.querySelector('.cell.clash');
          const head = body.querySelector('.dh[data-block-day="SUN"]');
          body.scrollTop = 30;
          const dot = card.getBoundingClientRect(), names = head.getBoundingClientRect();
          const at = [dot.right - 6, dot.top + 6];
          return [at[1] > names.top && at[1] < names.bottom, document.elementFromPoint(...at) === head || head.contains(document.elementFromPoint(...at))];
        }""")
        self.assertEqual(over, [True, True])
        self.assertEqual(errors, [])
