"""The week board in Chromium (docs/EXAM-TIMETABLE-UI.md, section 7).

A run of more than five days named as the setup names them (W1-Sun ... W3-Thu) is drawn a table
per week, days across and periods down. The jsdom suite (tests/frontend/exam-week-board.test.cjs)
covers what is drawn and every edit; this lays the board out for real, from 1440 to 601 px, in
English and Arabic, in the design's font and in a wide one (Verdana, as CI's Linux fonts render):
the weeks line up column for column, a card stays in its cell with its code and its number whole,
and the board never scrolls sideways. A day's head says its exams, their seats and its invigilators
in whole words, the last of them only where every day has the room. An open lock stays quiet until
the pointer is on the ground of its period, and is never in the way of a card; a touch screen always
shows it. A card dragged from week 1 to week 3 scrolls the board as it goes, and a redrawn board
keeps the row in view where it was.
"""

from __future__ import annotations

from tests.exam_page_browser_case import DAYS, P1, P2, PLACES, ExamPageBrowserCase, expect

#: How the board is laid out: per week the left and right edge of each column head; every card out
#: of its cell, and every code or number cut or out of its card; every part of a head out of it,
#: and every day whose name is cut; how far the page and the board scroll sideways.
LAYOUT = """() => {
  const grid = document.getElementById('schedGrid');
  const box = node => node.getBoundingClientRect();
  const inside = (inner, outer) => { const a = box(inner), b = box(outer);
    return a.left >= b.left - 1 && a.right <= b.right + 1 && a.top >= b.top - 1 && a.bottom <= b.bottom + 1; };
  const cut = node => node.scrollWidth > node.clientWidth + 1;
  const weeks = [...grid.querySelectorAll('table.et-week-grid')];
  const cards = [...grid.querySelectorAll('.et-week-grid .et-course')];
  return {
    weeks: weeks.map(table => table.dataset.week),
    columns: weeks.map(table => [...table.querySelectorAll('thead th')].map(th => [Math.round(box(th).left), Math.round(box(th).right)])),
    cards: cards.length,
    outside: cards.filter(card => !inside(card, card.closest('td'))).map(card => card.dataset.course),
    // A number with no room left drops under the card's line, whole: never a part of it.
    cut: cards.filter(card => [...card.querySelectorAll('.et-course-code, .et-count')].some(part => cut(part) || !inside(part, card)
      && !(part.matches('.et-count') && box(part).top >= box(card).bottom - 1))).map(card => card.dataset.course),
    dropped: cards.filter(card => box(card.querySelector('.et-count')).top >= box(card).bottom - 1).map(card => card.dataset.course),
    heads: [...grid.querySelectorAll('.et-week-grid thead th *')].filter(node => box(node).width > 1 && !inside(node, node.closest('th'))).map(node => node.className || node.tagName),
    days: [...grid.querySelectorAll('.et-week-grid thead .et-grid-day-label')].filter(cut).map(node => node.textContent),
    page: document.documentElement.scrollWidth - window.innerWidth,
    board: grid.scrollWidth - grid.clientWidth,
  };
}"""
#: Draws the board again with more seats on its first day than the department has students, and
#: then as it was: the day's name and its line, each against the column's head.
LONG_LINE = """() => {
  const grid = document.getElementById('schedGrid'), data = _currentResultData;
  renderScheduleGrid(data.schedule.map(entry => entry.course_code === 'MATH101' ? { ...entry, enrolled_count: 1234567 } : entry), data.slots);
  const head = grid.querySelector('.et-week-grid thead th[data-board-day="W1-Sun"]');
  const box = node => node.getBoundingClientRect(), own = box(head);
  const name = head.querySelector('.et-grid-day-label'), line = head.querySelector('.et-week-day-facts');
  const facts = { title: line.parentElement.title, lines: Math.round(box(line).height / parseFloat(getComputedStyle(line).lineHeight)),
    nameCut: name.scrollWidth > name.clientWidth + 1, meets: Math.min(box(name).right, box(line).right) - Math.max(box(name).left, box(line).left),
    inside: [name, line].every(node => box(node).left >= own.left - 1 && box(node).right <= own.right + 1) };
  renderScheduleGrid(data.schedule, data.slots);
  return facts;
}"""
#: Draws every day with so many exams of 127 seats, and 54 invigilators (a whole department's day has
#: twelve); the first day with so many seats more.
FULL_DAYS = """([days, exams, more]) => {
  const data = _currentResultData, [first] = data.schedule;
  data.qa.rooms.invigilators_per_day = Object.fromEntries(days.map(day => [day, { M: 24, F: 30, total: 54 }]));
  const full = days.flatMap((day, at) => Array.from({ length: exams }, (_, nth) => ({ ...first, day, course_code: `X${at}-${nth}`, course_identity: `x${at}-${nth}`, enrolled_count: 127 + (at + nth ? 0 : more) })));
  // Before its courses are loaded a board draws every exam it is given.
  _coursesLoaded = false;
  renderScheduleGrid(full, data.slots);
  _coursesLoaded = true;
}"""
#: Each part of each day's head: whole in the head's one line, cut there, or gone.
HEADS = """() => {
  const box = node => node.getBoundingClientRect();
  const stands = (node, line) => {
    const a = box(node), b = box(line);
    if (a.width <= 1 || a.top >= b.bottom - 1) return 'gone';
    return node.scrollWidth <= node.clientWidth + 1 && a.left >= b.left - 1 && a.right <= b.right + 1 ? 'whole' : 'cut';
  };
  return [...document.querySelectorAll('#schedGrid .et-week-grid thead th[data-board-day]')].map(head => {
    const part = name => head.querySelector(name), line = part('.et-week-day-line');
    return { name: stands(part('.et-grid-day-label'), head), facts: stands(part('.et-week-day-facts'), line), seats: stands(part('.et-week-day-seats'), line),
      staff: stands(part('.et-day-invigilators'), line), title: line.title, said: part('.et-day-invigilators .visually-hidden').innerText };
  });
}"""
#: Where a card is: [day, period].
PLACE = """code => {
  const card = [...document.querySelectorAll('#schedGrid .et-course')].find(item => item.dataset.course === code);
  const cell = card.closest('td');
  return [cell.dataset.day, cell.dataset.period];
}"""

#: Two frames: what a resize observer had to do has been done.
TWO_FRAMES = "() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))"


class ExamWeekBoardBrowserTests(ExamPageBrowserCase):
    def _card(self, page, code: str):
        return page.locator(f'#schedGrid .et-course[data-course="{code}"]')

    def test_weeks_line_up_and_every_card_is_whole_in_its_cell_at_every_width(self) -> None:
        # 601 px is the board's narrowest: a phone of 600 px and less reads a day at a time
        # (tests/test_exam_agenda_browser.py).
        for language in ("en", "ar"):
            for wide_font in (False, True):
                for width in (1440, 1152, 960, 768, 601):
                    where = f"{language} {width}px{' Verdana' * wide_font}"
                    page = self.open_page(language, width, wide_font=wide_font)
                    font = page.evaluate(
                        "getComputedStyle(document.querySelector('#schedGrid .et-course-code')).fontFamily"
                    )
                    self.assertEqual(font.startswith("Verdana"), wide_font, f"{where}: {font}")
                    facts = page.evaluate(LAYOUT)
                    self.assertEqual(facts["weeks"], ["1", "2", "3"], where)
                    # Each week's days stand exactly under the days of the week above.
                    self.assertEqual(facts["columns"][1], facts["columns"][0], where)
                    self.assertEqual(facts["columns"][2], facts["columns"][0], where)
                    self.assertEqual(facts["cards"], len(PLACES), where)
                    for part in ("outside", "cut", "heads", "days"):
                        self.assertEqual(facts[part], [], f"{where}: {part}")
                    if width > 601:
                        self.assertEqual(facts["dropped"], [], f"{where}: numbers not shown")
                    self.assertLessEqual(facts["page"], 0, f"{where}: the page scrolls sideways")
                    self.assertLessEqual(facts["board"], 0, f"{where}: the board scrolls sideways")
                    page.context.close()

    def test_a_days_line_too_long_for_its_column_stays_inside_and_is_whole_in_its_title(
        self,
    ) -> None:
        # The narrowest boards that count a day's seats.
        for language, width, seats in (
            ("en", 960, r"1,234,\d{3} seats"),
            ("ar", 1040, r"1,234,\d{3} مقعداً"),
        ):
            for wide_font in (False, True):
                where = f"{language}{' Verdana' * wide_font}"
                page = self.open_page(language, width, wide_font=wide_font)
                facts = page.evaluate(LONG_LINE)
                self.assertRegex(facts["title"], seats, where)
                self.assertEqual(facts["lines"], 1, f"{where}: {facts}")
                self.assertFalse(facts["nameCut"], f"{where}: {facts}")
                self.assertLessEqual(facts["meets"], 0, f"{where}: the line lies on the day")
                self.assertTrue(facts["inside"], f"{where}: {facts}")
                page.context.close()

    def test_a_days_head_says_whole_words_and_its_invigilators_leave_every_head_together(
        self,
    ) -> None:
        title = {
            "en": "12 exams, 1,524 seats: one for each student in each exam. 54 invigilators at the latest check",
            "ar": "12 اختباراً، 1,524 مقعداً: مقعد لكل طالب في كل اختبار. 54 مراقباً في آخر فحص",
        }
        for language in ("en", "ar"):
            for wide_font in (False, True):
                for width in (1440, 1366, 1280, 1100):
                    page = self.open_page(language, width, wide_font=wide_font)
                    for panel in (False, True):
                        where = f"{language} {width}px{' Verdana' * wide_font}{', an exam open' * panel}"
                        if panel:
                            page.evaluate(
                                "renderScheduleGrid(_currentResultData.schedule, _currentResultData.slots)"
                            )
                            self._card(page, "MATH101").click()
                            expect(page.locator("#examInspector")).to_be_visible()
                        page.evaluate(FULL_DAYS, [DAYS, 12, 0])
                        page.evaluate(TWO_FRAMES)
                        heads = page.evaluate(HEADS)
                        self.assertEqual(len(heads), 15, where)
                        # A name is always there; of the rest nothing is cut, and what leaves one
                        # head leaves them all, the invigilators before the seats.
                        self.assertEqual({head["name"] for head in heads}, {"whole"}, where)
                        [parts] = {
                            tuple(head[part] for part in ("facts", "seats", "staff"))
                            for head in heads
                        }
                        self.assertIn(
                            parts,
                            [
                                ("whole",) * 3,
                                ("whole", "whole", "gone"),
                                ("whole", "gone", "gone"),
                                ("gone",) * 3,
                            ],
                            where,
                        )
                        # With the board as wide as the window all of it is there.
                        if not panel and width >= 1366:
                            self.assertEqual(parts, ("whole",) * 3, where)
                        # What has left is in the line's title, and is still read.
                        self.assertEqual(
                            {head["title"] for head in heads}, {title[language]}, where
                        )
                        said = title[language].rpartition(". ")[2]
                        self.assertEqual({head["said"] for head in heads}, {said}, where)
                    page.context.close()

    def test_one_day_without_the_room_takes_the_invigilators_out_of_every_head(self) -> None:
        page = self.open_page("en", 1100)
        for more, staff in ((0, "whole"), (1_100_000, "gone"), (0, "whole")):
            page.evaluate(FULL_DAYS, [DAYS, 12, more])
            page.evaluate(TWO_FRAMES)
            heads = page.evaluate(HEADS)
            self.assertEqual({head["seats"] for head in heads}, {"whole"}, more)
            self.assertEqual({head["staff"] for head in heads}, {staff}, more)

    def test_a_board_too_narrow_for_a_days_seats_has_no_invigilators_in_their_place(self) -> None:
        for language, narrowest in (("en", 960), ("ar", 1040)):
            # One exam a day: where its seats have left, the number alone would have the room.
            for width, seats in ((narrowest, "whole"), (narrowest - 30, "gone")):
                page = self.open_page(language, width)
                page.evaluate(FULL_DAYS, [DAYS, 1, 0])
                page.evaluate(TWO_FRAMES)
                for head in page.evaluate(HEADS):
                    where = f"{language} {width}px: {head}"
                    self.assertEqual((head["facts"], head["seats"]), ("whole", seats), where)
                    if seats == "gone":
                        self.assertEqual(head["staff"], "gone", where)
                page.context.close()

    def test_on_paper_a_day_has_its_invigilators_whatever_room_the_window_had(self) -> None:
        page = self.open_page("en", 1100)
        page.evaluate(FULL_DAYS, [DAYS, 12, 0])
        page.emulate_media(media="print")
        # A lock that is not on says nothing there: its place is the day's.
        expect(page.locator("#schedGrid th .et-lock-toggle").first).to_be_hidden()
        page.evaluate("document.getElementById('schedGrid').classList.add('et-heads-brief')")
        self.assertEqual({head["staff"] for head in page.evaluate(HEADS)}, {"whole"})

    def test_an_open_lock_waits_for_the_pointer_on_its_ground_and_keeps_clear_of_a_card(
        self,
    ) -> None:
        page = self.open_page("en", 1440)
        card = self._card(page, "CS101")
        cell = card.locator("xpath=ancestor::td")
        lock = cell.locator(".et-lock-toggle")
        expect(lock).to_have_css("opacity", "0")
        # On the card it stays away, so a press there is the card's.
        card.hover()
        expect(lock).to_have_css("opacity", "0")
        expect(lock).to_have_css("pointer-events", "none")
        box = cell.bounding_box()
        page.mouse.move(box["x"] + box["width"] - 40, box["y"] + box["height"] - 8)
        expect(lock).to_have_css("opacity", "1")
        # The keyboard brings it too, wherever the pointer is.
        page.mouse.move(0, 0)
        expect(lock).to_have_css("opacity", "0")
        lock.focus()
        page.keyboard.press("Shift+Tab")
        page.keyboard.press("Tab")
        expect(lock).to_be_focused()
        expect(lock).to_have_css("opacity", "1")
        # A lock that is on is always seen, and its period is hatched.
        page.keyboard.press("Space")
        expect(lock).to_have_attribute("aria-pressed", "true")
        page.evaluate("document.activeElement.blur()")
        expect(page.locator("body")).to_be_focused()
        expect(lock).to_have_css("opacity", "1")
        expect(cell).to_have_attribute("data-locked", "true")
        self.assertIn(
            "repeating-linear-gradient",
            cell.evaluate("node => getComputedStyle(node).backgroundImage"),
        )

    def test_a_touch_screen_has_taller_cards_and_always_shows_the_locks(self) -> None:
        for width in (1024, 601):
            page = self.open_page("en", width, touch=True)
            facts = page.evaluate(LAYOUT)
            for part in ("outside", "cut", "heads", "days"):
                self.assertEqual(facts[part], [], f"{width}px: {part}")
            lock = page.locator('#schedGrid td .et-lock-toggle[aria-pressed="false"]').first
            self.assertGreater(
                float(lock.evaluate("node => getComputedStyle(node).opacity")), 0.5, width
            )
            # Big enough for a finger, and no lock under a card's or over it.
            sizes = page.evaluate(
                """() => {
                  const box = node => node.getBoundingClientRect();
                  const grid = document.getElementById('schedGrid');
                  const cards = [...grid.querySelectorAll('.et-course')], locks = [...grid.querySelectorAll('td .et-lock-toggle')];
                  return { card: Math.min(...cards.map(node => box(node).height)), lock: Math.min(...locks.map(node => Math.min(box(node).width, box(node).height))),
                    meet: cards.filter(card => { const a = box(card), b = box(card.closest('td').querySelector('.et-lock-toggle'));
                      return Math.min(a.right, b.right) - Math.max(a.left, b.left) > 1 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 1; })
                      .map(card => card.dataset.course) };
                }"""
            )
            self.assertGreaterEqual(sizes["card"], 36, width)
            self.assertGreaterEqual(sizes["lock"], 32, width)
            self.assertEqual(sizes["meet"], [], width)
            page.context.close()

    def test_a_card_dragged_from_week_one_scrolls_the_board_down_to_week_three(self) -> None:
        # A low window with the cases behind a figure open over the board: week 3 is out of sight.
        page = self.open_page("en", 1440, height=640)
        page.locator('[data-health="multi-day"]').click()
        expect(page.locator("#kpiDrill")).to_be_visible()
        board = page.locator(".et-schedule-main")
        pane = board.bounding_box()
        foot = min(pane["y"] + pane["height"], 640)
        card = self._card(page, "CS101")
        target = page.locator(f'#schedGrid td[data-day="W3-Tue"][data-period="{P1}"]')
        self.assertGreater(target.bounding_box()["y"], foot, "week 3 is already in sight")
        start = card.bounding_box()
        page.mouse.move(start["x"] + 20, start["y"] + 10)
        page.mouse.down()
        page.mouse.move(start["x"] + 30, start["y"] + 20, steps=5)
        # Held at the board's end, Chromium scrolls it until week 3 shows.
        for step in range(80):
            box = target.bounding_box()
            if pane["y"] + 30 < box["y"] and box["y"] + box["height"] < foot - 4:
                break
            page.mouse.move(start["x"] + 40 + step % 2, foot - 8, steps=2)
            page.wait_for_timeout(100)
        else:
            self.fail("the board did not scroll to week 3 during the drag")
        box = target.bounding_box()
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, steps=8)
        page.mouse.up()
        self.assertEqual(page.evaluate(PLACE, "CS101"), ["W3-Tue", P1])
        # An exam that is not where it was saved has a dot before its code.
        moved = self._card(page, "CS101")
        self.assertIn("et-moved", moved.get_attribute("class"))
        dot = moved.evaluate(
            "node => { const dot = getComputedStyle(node, '::before');"
            " return [dot.content, dot.width, dot.backgroundColor]; }"
        )
        self.assertEqual(dot[:2], ['""', "5px"])
        self.assertNotEqual(dot[2], "rgba(0, 0, 0, 0)")
        page.locator("#undoExamBtn").click()
        self.assertEqual(page.evaluate(PLACE, "CS101"), ["W1-Mon", P2])
        self.assertNotIn("et-moved", self._card(page, "CS101").get_attribute("class"))

    def test_a_redrawn_board_keeps_the_week_three_row_in_view_when_its_card_moves_up(self) -> None:
        # 820 px: the cards of a period stand under each other, so a period grows with them.
        page = self.open_page("en", 820, height=600)
        # The week-3 card at the top of the view anchors the redraw; it moves to week 2, so the
        # board keeps its row (W3, 13:00-15:00) in place, never week 1's row of the same period,
        # which does not move.
        facts = page.evaluate(
            """([p1, p2]) => {
              const grid = document.getElementById('schedGrid');
              const row = () => [...grid.querySelectorAll('tbody tr')].find(item => item.dataset.boardRow === `W3|${p2}`);
              const { scroller, top } = examWorkspaceViewport(grid);
              // Room below the board, so its last row can be scrolled to the top.
              const spacer = scroller.appendChild(document.createElement('div'));
              spacer.style.height = '3000px';
              scroller.scrollTop += row().getBoundingClientRect().top - top - 2;
              const before = row().getBoundingClientRect().top;
              const anchor = captureExamWorkspaceAnchor();
              const data = _currentResultData;
              const schedule = data.schedule.map(entry => ['PHYS103 (2)', 'CS101'].includes(entry.course_code)
                ? { ...entry, day: 'W2-Wed', period: p1 } : entry);
              renderScheduleGrid(schedule, data.slots);
              const shifted = row().getBoundingClientRect().top - before;
              restoreExamWorkspaceAnchor(anchor);
              const after = row().getBoundingClientRect().top;
              renderScheduleGrid(data.schedule, data.slots);
              spacer.remove();
              return { course: anchor.course, rowKey: anchor.rowKey, shifted, before, after };
            }""",
            [P1, P2],
        )
        self.assertEqual(facts["course"], "PHYS103 (2)", facts)
        self.assertEqual(facts["rowKey"], f"W3|{P2}")
        # The redraw alone pushed the row down by the two cards that week 2 gained.
        self.assertGreater(facts["shifted"], 10, facts)
        self.assertLess(abs(facts["after"] - facts["before"]), 1, facts)
