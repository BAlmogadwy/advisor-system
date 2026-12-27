"""The week board in Chromium (docs/EXAM-TIMETABLE-UI.md, stage 2).

A run of more than five days named as the setup form names them (W1-Sun ...
W3-Thu) is drawn one table per week, days across and periods down. The jsdom
suite (tests/frontend/exam-week-board.test.cjs) covers what is drawn and every
edit; this lays the board out for real: at 1440, 1152, 768 and 601 px, in English
and Arabic, light and dark, in the design's font and in a wide one (Verdana, as
CI's Linux fonts render), the weeks line up column for column, nothing spills
out of its cell, a card's Pin and Move and a lock that is off stay quiet until
the pointer is over them (always shown on a touch screen), and the period
column stays put when a phone scrolls the board sideways. A card dragged from
week 1 to week 3 scrolls the page as it goes, and a redrawn board keeps the
row in view where it was. Nothing leaves the machine (tests/browser_isolation.py).
"""

from __future__ import annotations

import os

# Playwright's synchronous API runs through a greenlet; fixture creation is
# synchronous ORM work while Django serves the page on its own thread.
os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "1")

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.core.cache import cache
from django.test import Client, override_settings

from core import authz
from core.models import ExamTimetableRun
from core.services.exam_timetable import build_exam_timetable
from core.services.rbac import ROLE_EXAM_COMMITTEE, ensure_role_groups
from tests.exam_source_factory import EXAM_TERM
from tests.exam_student_export_fixture import build_population, save_payload, saved_payload
from tests.live_server_idle import live_server_paused
from tests.test_exam_rosters_browser import WIDE_FONT

playwright_api = pytest.importorskip("playwright.sync_api")
expect = playwright_api.expect
sync_playwright = playwright_api.sync_playwright

WORK_DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu"]
#: Fifteen days, Sunday of week 1 to Thursday of week 3.
DAYS = [f"W{week}-{day}" for week in (1, 2, 3) for day in WORK_DAYS]
P1, P2 = "08:00-10:00", "13:00-15:00"
#: Where the build is told to put each exam: two share a week-1 cell, and
#: each week holds at least one. The pins are taken off the saved run after,
#: so every card can be dragged.
PLACES = [
    {"course_code": "MATH101", "day": "W1-Sun", "period": P1},
    {"course_code": "IS201", "day": "W1-Sun", "period": P1},
    {"course_code": "CS101", "day": "W1-Mon", "period": P2},
    {"course_code": "PHYS103 (1)", "day": "W2-Wed", "period": P1},
    {"course_code": "PHYS103 (2)", "day": "W3-Thu", "period": P2},
]

#: How the board is laid out: per week the left and right edge of each column
#: head, every card that is not inside its cell, every head whose words spill
#: out of it, and how far the page and the board scroll sideways.
LAYOUT = """() => {
  const grid = document.getElementById('schedGrid');
  const box = node => node.getBoundingClientRect();
  const inside = (inner, outer) => { const a = box(inner), b = box(outer);
    return a.left >= b.left - 1 && a.right <= b.right + 1 && a.top >= b.top - 1 && a.bottom <= b.bottom + 1; };
  const weeks = [...grid.querySelectorAll('table.et-week-grid')];
  // A text on two lines: a box of it starts more than half a box lower. (An
  // Arabic count is two boxes on one line, its digits and its word, and a
  // box is taller than the 18 px between lines.)
  const wraps = node => { const [first, ...rest] = node.getClientRects(); return rest.some(rect => rect.top - first.top > first.height / 2); };
  return {
    layout: grid.classList.contains('et-board-weeks'),
    weeks: weeks.map(table => table.dataset.week),
    columns: weeks.map(table => [...table.querySelectorAll('thead th')].map(th => [Math.round(box(th).left), Math.round(box(th).right)])),
    cards: grid.querySelectorAll('.et-week-grid .et-course').length,
    outside: [...grid.querySelectorAll('.et-week-grid .et-course')].filter(card => !inside(card, card.closest('td'))).map(card => card.dataset.course),
    codeSpills: [...grid.querySelectorAll('.et-week-grid .et-course-code')].filter(code => code.scrollWidth > code.clientWidth + 1).map(code => code.textContent),
    headSpills: [...grid.querySelectorAll('.et-week-grid thead th *')].filter(node => box(node).width > 0 && !inside(node, node.closest('th'))).map(node => node.className || node.tagName),
    // "2 exams" and "71 seats" each stay on one line; the line breaks at the dot.
    factBreaks: [...grid.querySelectorAll('.et-week-grid .et-week-day-fact')].filter(wraps).map(node => node.textContent),
    page: document.documentElement.scrollWidth - window.innerWidth,
    board: grid.scrollWidth - grid.clientWidth,
    dayWidth: Math.round(box(weeks[0].querySelector('thead th:nth-child(2)')).width),
  };
}"""
#: Scrolls the board sideways as far as it goes; where the first period head
#: and the first day cell were and are, against the board's edge.
SIDEWAYS = """() => {
  const grid = document.getElementById('schedGrid');
  const head = grid.querySelector('.et-week-grid tbody th');
  const cell = grid.querySelector('.et-week-grid tbody td');
  const at = () => [Math.round(head.getBoundingClientRect().left), Math.round(cell.getBoundingClientRect().left)];
  const before = at();
  grid.scrollLeft = getComputedStyle(grid).direction === 'rtl' ? -grid.scrollWidth : grid.scrollWidth;
  const after = at();
  grid.scrollLeft = 0;
  return { before, after };
}"""
#: Draws the board again with a day line longer than any day's (more seats
#: than the department has students), then puts the board back: whether the
#: line broke at its dot, each count on one line, inside the column head.
LONG_LINE = """() => {
  const grid = document.getElementById('schedGrid');
  const data = _currentResultData;
  renderScheduleGrid(data.schedule.map(entry => entry.course_code === 'MATH101' ? { ...entry, enrolled_count: 1234567 } : entry), data.slots);
  const head = [...grid.querySelectorAll('.et-week-grid thead th')].find(th => th.querySelector('[data-lock-day="W1-Sun"]'));
  const [exams, seats] = head.querySelectorAll('.et-week-day-fact');
  const box = node => node.getBoundingClientRect();
  const inside = node => box(node).left >= box(head).left - 1 && box(node).right <= box(head).right + 1;
  // A box that starts more than half a box lower is on a later line.
  const below = (rect, first) => rect.top - first.top > first.height / 2;
  const wraps = node => { const [first, ...rest] = node.getClientRects(); return rest.some(rect => below(rect, first)); };
  const facts = {
    text: [exams.textContent, seats.textContent],
    wraps: [wraps(exams), wraps(seats)],
    brokeAtDot: below(seats.getClientRects()[0], exams.getClientRects()[0]),
    inside: [inside(exams), inside(seats)],
  };
  renderScheduleGrid(data.schedule, data.slots);
  return facts;
}"""
#: Where a card is: [day, period].
PLACE = """code => {
  const card = [...document.querySelectorAll('#schedGrid .et-course')].find(item => item.dataset.course === code);
  const cell = card.closest('td');
  return [cell.dataset.day, cell.dataset.period];
}"""


@override_settings(EXAM_JOBS_ENABLED=False)
class ExamWeekBoardBrowserTests(StaticLiveServerTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls._pw = sync_playwright().start()
        cls.browser = cls._pw.chromium.launch()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.browser.close()
        cls._pw.stop()
        super().tearDownClass()

    def setUp(self) -> None:
        cache.clear()
        authz._rate_buckets.clear()
        build_population()
        ensure_role_groups()
        result = build_exam_timetable(
            label="Week board",
            days=DAYS,
            periods=[P1, P2],
            pinned=PLACES,
            seed=7,
            assign_rooms=True,
            rebalance_invigilators=False,
            of=EXAM_TERM,
        )
        assert result.get("status") == "ok", result
        run = ExamTimetableRun.objects.get(pk=result["run_id"])
        payload = saved_payload(run)
        assert {
            (entry["course_code"], entry["day"], entry["period"]) for entry in payload["schedule"]
        } == {(place["course_code"], place["day"], place["period"]) for place in PLACES}
        payload["pinned"] = []
        save_payload(run, payload)
        self.run_id = run.pk

    def _page(
        self,
        language: str,
        width: int,
        *,
        theme: str = "light",
        touch: bool = False,
        height: int = 900,
        wide_font: bool = False,
    ):
        # Pages opened before stay open, and may still be asking for the run list.
        with live_server_paused(self.server_thread):
            user = get_user_model().objects.create_user(
                username=f"week-{language}-{get_user_model().objects.count()}"
            )
            user.groups.add(Group.objects.get(name=ROLE_EXAM_COMMITTEE))
            client = Client()
            client.force_login(user)
        context = self.browser.new_context(
            locale="ar" if language == "ar" else "en-US",
            extra_http_headers={"Accept-Language": language},
            viewport={"width": width, "height": height},
            has_touch=touch,
            is_mobile=touch,
        )
        context.add_cookies(
            [
                {
                    "name": settings.SESSION_COOKIE_NAME,
                    "value": client.cookies[settings.SESSION_COOKIE_NAME].value,
                    "url": self.live_server_url,
                },
                {
                    "name": settings.LANGUAGE_COOKIE_NAME,
                    "value": language,
                    "url": self.live_server_url,
                },
            ]
        )
        self.addCleanup(context.close)
        # The theme the page's own switch saves, and Live update off: a drop
        # stays a local edit until Check.
        context.add_init_script(
            f"try {{ localStorage.setItem('theme', {theme!r}); "
            "localStorage.setItem('exam-timetable-live-update', 'off'); } catch (error) {}"
        )
        if wide_font:
            context.add_init_script(WIDE_FONT)
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        self.addCleanup(lambda: self.assertEqual(errors, []))
        page.goto(f"{self.live_server_url}/exam-timetable/?run={self.run_id}")
        # At 600 px and less the board is the phone's day agenda (no week grids).
        expect(
            page.locator(
                "#schedGrid.et-agenda" if width <= 600 else "#schedGrid .et-week-grid"
            ).first
        ).to_be_visible()
        page.evaluate("async () => { await document.fonts.ready; return true; }")
        return page

    def test_weeks_line_up_and_nothing_spills_at_four_widths_in_english_and_arabic_light_and_dark(
        self,
    ) -> None:
        # Both themes in the design's font; the wide font once (a theme moves no box).
        looks = [("light", False), ("dark", False), ("light", True)]
        for language in ("en", "ar"):
            for theme, wide_font in looks:
                # 601 px is the board's narrowest: at 600 px and less the phone gets
                # the day agenda instead (tests/test_exam_agenda_browser.py).
                for width in (1440, 1152, 768, 601):
                    where = f"{language} {theme} {width}px{' wide font' if wide_font else ''}"
                    page = self._page(language, width, theme=theme, wide_font=wide_font)
                    font = page.evaluate(
                        "getComputedStyle(document.querySelector('#schedGrid .et-course-code')).fontFamily"
                    )
                    self.assertEqual(font.startswith("Verdana"), wide_font, f"{where}: {font}")
                    facts = page.evaluate(LAYOUT)
                    self.assertTrue(facts["layout"], where)
                    self.assertEqual(facts["weeks"], ["1", "2", "3"], where)
                    # Each week's day columns sit exactly under the week above's.
                    self.assertEqual(facts["columns"][1], facts["columns"][0], where)
                    self.assertEqual(facts["columns"][2], facts["columns"][0], where)
                    self.assertEqual(facts["cards"], len(PLACES), where)
                    self.assertEqual(facts["outside"], [], where)
                    self.assertEqual(facts["codeSpills"], [], where)
                    self.assertEqual(facts["headSpills"], [], where)
                    self.assertEqual(facts["factBreaks"], [], where)
                    self.assertLessEqual(facts["page"], 0, f"{where}: the page scrolls sideways")
                    # A day column is never narrower than a code beside Pin and
                    # Move: 124 px (with a mouse they float over the card).
                    self.assertGreaterEqual(facts["dayWidth"], 124, where)
                    if width >= 1152:
                        self.assertLessEqual(
                            facts["board"], 0, f"{where}: the board scrolls sideways"
                        )
                    else:
                        # A tablet or phone scrolls the board, not the page; the period column stays.
                        self.assertGreater(facts["board"], 0, where)
                        moved = page.evaluate(SIDEWAYS)
                        self.assertEqual(
                            moved["after"][0],
                            moved["before"][0],
                            f"{where}: the period column moved",
                        )
                        self.assertNotEqual(
                            moved["after"][1],
                            moved["before"][1],
                            f"{where}: the days did not scroll",
                        )
                    page.context.close()

    def test_a_day_line_too_long_for_its_column_breaks_at_the_dot_and_stays_inside(self) -> None:
        # 768 px: the day columns are at their 124 px floor.
        for language, seats in (("en", r"^1,234,\d{3} seats$"), ("ar", r"^1,234,\d{3} مقعداً$")):
            for wide_font in (False, True):
                where = f"{language}{' wide font' if wide_font else ''}"
                page = self._page(language, 768, wide_font=wide_font)
                facts = page.evaluate(LONG_LINE)
                self.assertRegex(facts["text"][1], seats)
                self.assertEqual(facts["wraps"], [False, False], f"{where}: a count broke inside")
                self.assertTrue(facts["brokeAtDot"], f"{where}: the line did not break at its dot")
                self.assertEqual(
                    facts["inside"], [True, True], f"{where}: the line spilled out of its column"
                )
                page.context.close()

    def test_card_actions_and_open_locks_are_quiet_until_the_pointer_is_over_them(self) -> None:
        page = self._page("en", 1440)
        card = page.locator('#schedGrid .et-course[data-course="CS101"]')
        actions = card.locator(".et-course-card-actions")
        cell_lock = card.locator("xpath=ancestor::td").locator(".et-lock-toggle")
        expect(actions).to_have_css("opacity", "0")
        expect(cell_lock).to_have_css("opacity", "0")
        card.hover()
        expect(actions).to_have_css("opacity", "1")
        expect(cell_lock).to_have_css("opacity", "1")
        # Focus inside the card shows them too, for the keyboard.
        page.mouse.move(0, 0)
        card.locator("[data-exam-move]").focus()
        expect(actions).to_have_css("opacity", "1")
        # A lock that is on always shows, beside its badge.
        cell_lock.click()
        expect(cell_lock).to_have_attribute("aria-pressed", "true")
        page.mouse.move(0, 0)
        page.evaluate("document.activeElement.blur()")
        expect(page.locator("body")).to_be_focused()
        expect(cell_lock).to_have_css("opacity", "1")
        expect(card.locator("xpath=ancestor::td").locator(".et-lock-badge")).to_be_visible()

    def test_a_touch_screen_shows_card_actions_and_locks_without_hover(self) -> None:
        # 601 px: the board's narrowest (the agenda covers 600 px and less).
        page = self._page("en", 601, touch=True)
        facts = page.evaluate(LAYOUT)
        # 40 px touch buttons: a day column holds a code beside Pin and Move.
        self.assertGreaterEqual(facts["dayWidth"], 180)
        self.assertEqual(facts["codeSpills"], [])
        expect(
            page.locator('#schedGrid .et-course[data-course="CS101"] .et-course-card-actions')
        ).to_have_css("opacity", "1")
        expect(page.locator('#schedGrid .et-lock-toggle[aria-pressed="false"]').first).to_have_css(
            "opacity", "1"
        )

    def test_a_card_dragged_from_week_one_scrolls_the_page_down_to_week_three(self) -> None:
        page = self._page("en", 1440)
        card = page.locator('#schedGrid .et-course[data-course="CS101"]')
        card.scroll_into_view_if_needed()
        target = page.locator('#schedGrid td[data-day="W3-Tue"][data-period="08:00-10:00"]')
        start = card.bounding_box()
        page.mouse.move(start["x"] + 20, start["y"] + 10)
        page.mouse.down()
        page.mouse.move(start["x"] + 30, start["y"] + 20, steps=5)
        # Held at the bottom edge, Chromium scrolls the page until week 3 shows.
        height = page.viewport_size["height"]
        for step in range(80):
            box = target.bounding_box()
            if box and 200 < box["y"] and box["y"] + box["height"] < height - 40:
                break
            page.mouse.move(start["x"] + 40 + step % 2, height - 12, steps=2)
            page.wait_for_timeout(100)
        else:
            self.fail("the page did not scroll to week 3 during the drag")
        box = target.bounding_box()
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, steps=8)
        page.mouse.up()
        self.assertEqual(page.evaluate(PLACE, "CS101"), ["W3-Tue", P1])
        moved = page.locator('#schedGrid .et-course[data-course="CS101"]')
        self.assertIn("et-moved", moved.get_attribute("class"))
        dot = page.evaluate(
            """() => { const code = [...document.querySelectorAll('#schedGrid .et-course')].find(item => item.dataset.course === 'CS101').querySelector('.et-course-code');
              const after = getComputedStyle(code, '::after'); return [after.content, after.width, after.backgroundColor]; }"""
        )
        self.assertEqual(dot[:2], ['""', "6px"])
        self.assertNotEqual(dot[2], "rgba(0, 0, 0, 0)")
        page.locator("#undoExamBtn").click()
        self.assertEqual(page.evaluate(PLACE, "CS101"), ["W1-Mon", P2])
        self.assertNotIn(
            "et-moved",
            page.locator('#schedGrid .et-course[data-course="CS101"]').get_attribute("class"),
        )

    def test_a_redrawn_board_keeps_the_week_three_row_in_view_when_its_card_moves_up(self) -> None:
        page = self._page("en", 1440)
        # The week-3 card at the top of the view anchors the redraw; it moves
        # to week 2, so the board keeps its row (W3, 13:00-15:00) in place,
        # never week 1's row of the same period, which does not move.
        facts = page.evaluate(
            """() => {
              const grid = document.getElementById('schedGrid');
              const { scroller, top } = examWorkspaceViewport(grid);
              const row = () => [...grid.querySelectorAll('tbody tr')].find(item => item.dataset.boardRow === 'W3|13:00-15:00');
              // Room below the board, so its last row can be scrolled to the top.
              const spacer = scroller.appendChild(document.createElement('div'));
              spacer.style.height = '3000px';
              scroller.scrollTop += row().getBoundingClientRect().top - top - 2;
              const before = row().getBoundingClientRect().top;
              const anchor = captureExamWorkspaceAnchor();
              const data = _currentResultData;
              const schedule = data.schedule.map(entry => entry.course_code === 'PHYS103 (2)' ? { ...entry, day: 'W2-Wed', period: '08:00-10:00' } : entry);
              renderScheduleGrid(schedule, data.slots);
              const shifted = row().getBoundingClientRect().top - before;
              restoreExamWorkspaceAnchor(anchor);
              const after = row().getBoundingClientRect().top;
              renderScheduleGrid(data.schedule, data.slots);
              spacer.remove();
              return { course: anchor.course, rowKey: anchor.rowKey, shifted, before, after };
            }"""
        )
        self.assertEqual(facts["course"], "PHYS103 (2)", facts)
        self.assertEqual(facts["rowKey"], "W3|13:00-15:00")
        # The redraw alone pushed the row down by the card that week 2 gained.
        self.assertGreater(facts["shifted"], 20, facts)
        self.assertLess(abs(facts["after"] - facts["before"]), 1, facts)
