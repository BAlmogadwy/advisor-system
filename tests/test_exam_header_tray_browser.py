"""The run header and the changes tray in Chromium (docs/EXAM-TIMETABLE-UI.md, stage 4).

The jsdom suite (tests/frontend/exam-header-tray.test.cjs) covers what the
header, its menus and the tray say and do; this lays them out for real. At
1440, 1152, 768 and 390 px, in English and Arabic, light and dark, in the
design's font and in a wide one (Verdana, as CI's Linux fonts render): the
header keeps the timetable's name, its saved timetables and its actions apart,
folding the actions under the name on a phone, and nothing scrolls sideways.
The menus and the saved timetables open inside the window, over what is under
them, and answer the keyboard; on a phone a menu is a sheet across the header.
The tray sticks to the foot of the window while the board runs on under it,
stops above the board's end so the last row is never under it, and holds the
one filled button; what scrolls into view stops clear of it, and what the
keyboard brings into view from above stops below the board's stuck toolbar
(stage 8). What waits says
why in text that reads at 4.5:1, light and dark. Nothing leaves the machine
(tests/browser_isolation.py).
"""

from __future__ import annotations

import math
import os
import re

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
from tests.test_design_contrast_browser import MEASURE
from tests.test_exam_rosters_browser import WIDE_FONT

playwright_api = pytest.importorskip("playwright.sync_api")
expect = playwright_api.expect
sync_playwright = playwright_api.sync_playwright

WORK_DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu"]
#: Fifteen days in three week grids: a board taller than any window here.
DAYS = [f"W{week}-{day}" for week in (1, 2, 3) for day in WORK_DAYS]
P1, P2 = "08:00-10:00", "13:00-15:00"
PLACES = [
    {"course_code": "MATH101", "day": "W1-Sun", "period": P1},
    {"course_code": "IS201", "day": "W1-Sun", "period": P1},
    {"course_code": "CS101", "day": "W1-Mon", "period": P2},
    {"course_code": "PHYS103 (1)", "day": "W2-Wed", "period": P1},
    {"course_code": "PHYS103 (2)", "day": "W3-Thu", "period": P2},
]
LABEL = "Spring finals"
SAVED_AT = re.compile(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}")

#: How the header is laid out: its texts cut short, its controls overlapping,
#: outside it or broken over two lines, their heights, whether the actions sit
#: under the name, and how far anything scrolls sideways.
HEAD = """() => {
  const box = node => node.getBoundingClientRect();
  const apart = (a, b) => { const x = box(a), y = box(b);
    return x.right <= y.left + 1 || y.right <= x.left + 1 || x.bottom <= y.top + 1 || y.bottom <= x.top + 1; };
  const inside = (inner, outer) => { const a = box(inner), b = box(outer);
    return a.left >= b.left - 1 && a.right <= b.right + 1 && a.top >= b.top - 1 && a.bottom <= b.bottom + 1; };
  const wraps = node => { const [first, ...rest] = node.getClientRects(); return rest.some(rect => rect.top - first.top > first.height / 2); };
  const head = document.getElementById('examRunHeader');
  const name = head.querySelector('.et-run-id');
  const title = document.getElementById('examRunTitle');
  const meta = document.getElementById('examRunSummary');
  const switcher = document.getElementById('examHistorySummary');
  const actions = document.getElementById('examRunActions');
  const controls = [...actions.querySelectorAll('.btn')].filter(node => box(node).width > 0);
  const main = document.getElementById('main-content');
  return {
    title: title.textContent.trim(), meta: meta.textContent.trim(),
    cut: [title, meta, switcher].filter(node => node.scrollWidth > node.clientWidth + 1).map(node => node.id),
    switcherWraps: wraps(switcher.firstElementChild),
    controls: controls.map(node => node.id),
    overlap: controls.flatMap((a, i) => controls.slice(i + 1).filter(b => !apart(a, b)).map(b => `${a.id}/${b.id}`)),
    spills: [switcher, ...controls].filter(node => !inside(node, head)).map(node => node.id),
    wrapped: controls.filter(wraps).map(node => node.id),
    heights: controls.map(node => box(node).height),
    folded: box(actions).top >= box(name).bottom - 1,
    apart: apart(name, actions),
    page: document.documentElement.scrollWidth - innerWidth,
    main: main.scrollWidth - main.clientWidth,
  };
}"""
#: Where an open menu or panel is: inside the window, below what opened it,
#: on top of what is under it, and (a menu) across its bar on a phone.
OPENED = """([selector, opener]) => {
  const panel = document.querySelector(selector);
  const box = panel.getBoundingClientRect();
  const from = document.querySelector(opener).getBoundingClientRect();
  const bar = document.getElementById('examRunActions').getBoundingClientRect();
  const head = document.getElementById('examRunHeader').getBoundingClientRect();
  const hit = document.elementFromPoint(box.left + box.width / 2, box.top + Math.min(box.height / 2, 24));
  return { shown: box.width > 0 && box.height > 0, left: box.left, right: box.right, top: box.top,
           width: box.width, openerBottom: from.bottom, barLeft: bar.left, barRight: bar.right,
           headLeft: head.left, headRight: head.right, headBottom: head.bottom,
           onTop: Boolean(hit && panel.contains(hit)), window: innerWidth,
           focused: document.activeElement && document.activeElement.id };
}"""
#: The tray against the window and the board: where it is, the board's last
#: row, what spills out of it, the filled buttons in the header and tray, and
#: whether the page's back-to-top button (fixed in the window's corner) is up
#: and on the tray.
TRAY = """() => {
  const box = node => node.getBoundingClientRect();
  const inside = (inner, outer) => { const a = box(inner), b = box(outer);
    return a.left >= b.left - 1 && a.right <= b.right + 1 && a.top >= b.top - 1 && a.bottom <= b.bottom + 1; };
  const tray = document.getElementById('examChangesTray');
  const grid = document.getElementById('schedGrid');
  // The board's last row; the phone agenda's last period of the day it shows.
  const rows = grid.classList.contains('et-agenda')
    ? [...grid.querySelectorAll('.et-agenda-day:not([hidden]) .et-agenda-period')]
    : [...grid.querySelectorAll('tbody tr')].filter(row => box(row).height > 0);
  const main = document.getElementById('main-content');
  const shownButtons = selector => [...document.querySelectorAll(selector)].filter(node => box(node).width > 0);
  const meet = (a, b) => a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;
  const corner = document.getElementById('backToTop');
  return {
    top: box(tray).top, bottom: box(tray).bottom, height: innerHeight,
    cornerUp: corner.classList.contains('visible'), onCorner: meet(box(corner), box(tray)),
    mainBottom: box(main).bottom,
    gridTop: box(grid).top, gridBottom: box(grid).bottom, lastRowBottom: box(rows[rows.length - 1]).bottom,
    spills: shownButtons('#examChangesTray .btn').filter(node => !inside(node, tray)).map(node => node.id),
    overflow: tray.scrollWidth - tray.clientWidth,
    filled: shownButtons('#examRunHeader .btn-primary, #examChangesTray .btn-primary').map(node => node.id),
    page: document.documentElement.scrollWidth - innerWidth,
  };
}"""
#: Scrolls <main> so the board's top is at the window's top.
BOARD_TOP = """() => {
  const main = document.getElementById('main-content');
  main.scrollTop += document.getElementById('schedGrid').getBoundingClientRect().top - main.getBoundingClientRect().top;
}"""
#: Scrolls <main> so that the shown day's last exam starts just below the
#: window: the phone's agenda is one day, which may end inside the window.
LAST_EXAM_BELOW = """() => {
  const main = document.getElementById('main-content');
  const last = [...document.querySelectorAll('#schedGrid .et-agenda-day:not([hidden]) .et-course')].at(-1);
  main.scrollTop += last.getBoundingClientRect().top - innerHeight - 20;
}"""
#: The page's back-to-top button has come up (it does on scrolling past
#: 400 px) and stopped sliding.
CORNER_UP = """() => {
  const corner = document.getElementById('backToTop');
  return corner.classList.contains('visible') && corner.getAnimations().length === 0;
}"""
#: Scrolls <main> to its end.
PAGE_END = "() => { const main = document.getElementById('main-content'); main.scrollTop = main.scrollHeight; }"
#: The first course below the window, brought into view the shortest way
#: (as a browser does for the keyboard's focus), against the tray.
NEAREST = """() => {
  const chip = [...document.querySelectorAll('#schedGrid .et-course')]
    .find(node => node.getBoundingClientRect().top > innerHeight);
  if (!chip) return null;
  chip.scrollIntoView({ block: 'nearest', inline: 'nearest', behavior: 'instant' });
  const tray = document.getElementById('examChangesTray').getBoundingClientRect();
  const box = chip.getBoundingClientRect();
  const foot = document.getElementById('examBoardFoot');
  return { chipTop: box.top, chipBottom: box.bottom, trayTop: tray.top, trayBottom: tray.bottom,
           block: getComputedStyle(document.getElementById('main-content')).getPropertyValue('--et-foot-block').trim(),
           foot: foot.getBoundingClientRect().height, offset: parseFloat(getComputedStyle(foot).bottom),
           padding: parseFloat(getComputedStyle(document.getElementById('main-content')).paddingBottom) };
}"""
#: Puts the board's top at the window's top (the toolbar sticks there from 768
#: px), then a card's button some way down the board, or its card, 20 px up
#: under the toolbar's bottom edge. With `card`, the card takes the focus as
#: the page's script gives it; else what follows the button takes it, without
#: a scroll, so that Shift+Tab goes back to the button.
UNDER_THE_TOOLBAR = """({ card }) => {
  const main = document.getElementById('main-content');
  const toolbar = document.getElementById('examEditToolbar');
  const grid = document.getElementById('schedGrid');
  main.scrollTop += grid.getBoundingClientRect().top - main.getBoundingClientRect().top;
  const tabbable = [...grid.querySelectorAll('button, a[href], [tabindex]')]
    .filter(node => node.tabIndex >= 0 && !node.disabled && node.getClientRects().length);
  const button = tabbable.find(node => node.closest('.et-course')
    && node.getBoundingClientRect().top > toolbar.getBoundingClientRect().bottom + 100);
  const target = card ? button.closest('.et-course') : button;
  main.scrollTop += target.getBoundingClientRect().top - (toolbar.getBoundingClientRect().bottom - 20);
  const bar = toolbar.getBoundingClientRect();
  const before = {
    sticky: toolbar.classList.contains('et-toolbar-sticky'), barTop: bar.top, barBottom: bar.bottom,
    targetTop: target.getBoundingClientRect().top, course: target.closest('.et-course').dataset.course,
    what: `${target.tagName} ${target.getAttribute('aria-label') || target.className}`,
  };
  if (card) target.focus();
  else tabbable[tabbable.indexOf(button) + 1].focus({ preventScroll: true });
  return before;
}"""
#: What has the keyboard's focus against the toolbar, and whether it is on top
#: at its middle (nothing covers it there).
FOCUS_BELOW_TOOLBAR = """() => {
  const focused = document.activeElement;
  const bar = document.getElementById('examEditToolbar').getBoundingClientRect();
  const box = focused.getBoundingClientRect();
  const hit = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2);
  return { course: focused.closest('.et-course')?.dataset.course ?? null,
           what: `${focused.tagName} ${focused.getAttribute('aria-label') || focused.className}`,
           top: box.top, bottom: box.bottom, barBottom: bar.bottom, window: innerHeight,
           onTop: Boolean(hit && focused.contains(hit)) };
}"""
#: The texts stage 4 shows, by kind, each kind with how many of it there
#: should be (None: at least one), measured at its worst contrast.
TEXTS = {
    "#examRunTitle": 1,
    "#examRunSummary": 1,
    "#examHistorySummary > span:first-child": 1,
    "#examSavedCount": 1,
    # With a move unsaved every export waits: its name muted, its reason said.
    "#examExportMenu [data-menu-reason]": 3,
    "#examExportMenu .ux-menu-item .ux-menu-title": 3,
    "#examTrayTitle": 1,
    "#examChangeCount": 1,
    "#examQuickMetrics *": None,
}
CONTRAST = (
    "(selectors) => {"
    + MEASURE
    + """
return Object.fromEntries(selectors.map(selector => [selector,
  [...document.querySelectorAll(selector)].filter(node => shown(node) && ownText(node))
    .map(node => [label(node), contrastOf(node)])]));
}"""
)


@override_settings(EXAM_JOBS_ENABLED=False)
class ExamHeaderTrayBrowserTests(StaticLiveServerTestCase):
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
            label=LABEL,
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
        # Nothing pinned, so any exam may be moved.
        payload["pinned"] = []
        save_payload(run, payload)
        self.run_id = run.pk

    def _page(
        self,
        language: str,
        width: int,
        *,
        theme: str = "light",
        height: int = 900,
        wide_font: bool = False,
    ):
        # Pages opened before stay open, and may still be asking for the run list.
        with live_server_paused(self.server_thread):
            user = get_user_model().objects.create_user(
                username=f"head-{language}-{get_user_model().objects.count()}"
            )
            user.groups.add(Group.objects.get(name=ROLE_EXAM_COMMITTEE))
            client = Client()
            client.force_login(user)
        context = self.browser.new_context(
            locale="ar" if language == "ar" else "en-US",
            extra_http_headers={"Accept-Language": language},
            viewport={"width": width, "height": height},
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
        expect(page.locator("#examRunTitle")).to_have_text(LABEL)
        if width <= 600:
            # The phone's day agenda shows one day's cards.
            expect(
                page.locator("#schedGrid.et-agenda .et-agenda-day:not([hidden]) .et-course").first
            ).to_be_visible()
        else:
            expect(page.locator("#schedGrid .et-course").first).to_be_visible()
        page.evaluate("async () => { await document.fonts.ready; return true; }")
        return page

    def _agenda(self, page) -> bool:
        return page.evaluate("document.getElementById('schedGrid').classList.contains('et-agenda')")

    def _close_panel(self, page) -> None:
        # A move made from the panel leaves it open on the exam, a sheet over a phone.
        if page.locator("#examInspector").is_visible():
            page.locator("#examInspectorClose").click()
            expect(page.locator("#examInspector")).to_be_hidden()

    def _short_phone(self, page) -> None:
        """The phone agenda is one day: only a short window makes it taller than the window."""
        if self._agenda(page):
            page.set_viewport_size({"width": 390, "height": 400})

    def _move_one(self, page, *, crowd: bool = False) -> None:
        """An unsaved change: the first movable exam to the last day.

        The phone's agenda shows one day, so a board "taller than the window"
        needs a crowded day: with `crowd` it also moves every other exam to the last
        day's first period (the board does not need it, its three weeks are tall).
        """
        if self._agenda(page):
            # The agenda's cards have no Move button: a tap opens the panel,
            # and Move is there.
            page.locator("#schedGrid .et-agenda-day:not([hidden]) .et-course").first.click()
            expect(page.locator("#examInspector")).to_be_visible()
            page.locator("#examInspectorMove").click()
            expect(page.locator("#examMoveDialog")).to_be_visible()
        else:
            mover = page.locator('#schedGrid .et-course[draggable="true"]').first
            mover.locator("[data-exam-move]").click()
        page.locator("#examMoveDay").select_option(DAYS[-1])
        page.locator("#examMovePeriod").select_option(P1)
        page.locator("#confirmExamMove").click()
        expect(page.locator("#examChangesTray")).to_be_visible()
        self._close_panel(page)
        if crowd and self._agenda(page):
            codes = page.evaluate(
                "() => [...document.querySelectorAll('#schedGrid .et-course')].map(card => card.dataset.course)"
            )
            for code in codes:
                card = page.locator(f'#schedGrid .et-course[data-course="{code}"]')
                where = card.evaluate(
                    "node => [node.closest('[data-agenda-panel]').dataset.agendaPanel,"
                    " node.closest('[data-period]').dataset.period]"
                )
                if where == [DAYS[-1], P1]:
                    continue
                page.locator(f'#schedGrid [data-agenda-day="{where[0]}"]').click()
                card.click()
                expect(page.locator("#examInspector")).to_be_visible()
                page.locator("#examInspectorMove").click()
                expect(page.locator("#examMoveDialog")).to_be_visible()
                page.locator("#examMoveDay").select_option(DAYS[-1])
                page.locator("#examMovePeriod").select_option(P1)
                page.locator("#confirmExamMove").click()
                expect(page.locator("#examMoveDialog")).to_be_hidden()
                self._close_panel(page)

    def test_the_header_keeps_its_parts_apart_and_folds_at_four_widths(self) -> None:
        looks = [("light", False), ("dark", False), ("light", True)]
        for language in ("en", "ar"):
            for theme, wide_font in looks:
                for width in (1440, 1152, 768, 390):
                    where = f"{language} {theme} {width}px{' wide font' if wide_font else ''}"
                    page = self._page(language, width, theme=theme, wide_font=wide_font)
                    facts = page.evaluate(HEAD)
                    self.assertEqual(facts["title"], LABEL, where)
                    self.assertRegex(facts["meta"], SAVED_AT, where)
                    self.assertEqual(facts["cut"], [], f"{where}: {facts}")
                    self.assertFalse(facts["switcherWraps"], f"{where}: the switcher's label broke")
                    self.assertIn("examImproveBtn", facts["controls"], where)
                    self.assertIn("examExportBtn", facts["controls"], where)
                    self.assertEqual(facts["overlap"], [], where)
                    self.assertEqual(facts["spills"], [], f"{where}: {facts}")
                    self.assertTrue(facts["apart"], f"{where}: the name and the actions overlap")
                    # The app's control heights: 32 px with a mouse, 40 px from
                    # 768 px down, and a 44 px touch target on a phone.
                    least = 44 if width <= 600 else 40 if width <= 768 else 32
                    self.assertTrue(
                        all(height >= least - 0.5 for height in facts["heights"]),
                        f"{where}: {facts['heights']}",
                    )
                    if width > 600:
                        self.assertEqual(facts["wrapped"], [], where)
                    else:
                        # A phone: the actions are a row of their own under the name.
                        self.assertTrue(facts["folded"], f"{where}: {facts}")
                    if width == 1440 and not wide_font:
                        # Room to spare: the actions sit beside the name.
                        self.assertFalse(facts["folded"], f"{where}: {facts}")
                    self.assertLessEqual(facts["page"], 0, f"{where}: the page scrolls sideways")
                    self.assertLessEqual(facts["main"], 0, f"{where}: the page scrolls sideways")
                    page.context.close()

    def test_the_menus_and_the_saved_timetables_open_in_the_window_and_answer_the_keyboard(
        self,
    ) -> None:
        for language in ("en", "ar"):
            for width in (1440, 390):
                where = f"{language} {width}px"
                page = self._page(language, width)
                # Export, by the keyboard: open on its first choice.
                page.locator("#examExportBtn").focus()
                page.keyboard.press("ArrowDown")
                expect(page.locator("#examExportMenu")).to_be_visible()
                expect(page.locator("#exportXlsx")).to_be_focused()
                facts = page.evaluate(OPENED, ["#examExportMenu", "#examExportBtn"])
                self._assert_in_window(facts, where)
                self.assertGreaterEqual(
                    facts["top"], facts["openerBottom"] - 1, f"{where}: {facts}"
                )
                if width == 390:
                    # A sheet across the header's actions, 12 px in from each side.
                    self.assertGreaterEqual(
                        facts["width"],
                        facts["barRight"] - facts["barLeft"] - 26,
                        f"{where}: {facts}",
                    )
                page.keyboard.press("ArrowDown")
                expect(page.locator("#departmentFilesBtn")).to_be_focused()
                page.keyboard.press("Escape")
                expect(page.locator("#examExportMenu")).to_be_hidden()
                expect(page.locator("#examExportBtn")).to_be_focused()
                # Tab leaves a menu closed behind it.
                page.keyboard.press("ArrowDown")
                expect(page.locator("#exportXlsx")).to_be_focused()
                page.keyboard.press("Tab")
                expect(page.locator("#examExportMenu")).to_be_hidden()
                # Improve, by the pointer; a click elsewhere closes it.
                page.locator("#examImproveBtn").click()
                expect(page.locator("#examImproveMenu")).to_be_visible()
                facts = page.evaluate(OPENED, ["#examImproveMenu", "#examImproveBtn"])
                self._assert_in_window(facts, where)
                page.locator("#examRunTitle").click()
                expect(page.locator("#examImproveMenu")).to_be_hidden()
                # The saved timetables: under the header, inside it and the window.
                page.locator("#examHistorySummary").click()
                expect(page.locator("#historyList .et-run-info").first).to_be_visible()
                facts = page.evaluate(
                    OPENED, ["#examHistoryDetails .et-switcher-panel", "#examHistorySummary"]
                )
                self._assert_in_window(facts, where)
                self.assertGreaterEqual(facts["top"], facts["headBottom"], f"{where}: {facts}")
                self.assertGreaterEqual(facts["left"], facts["headLeft"] - 1, f"{where}: {facts}")
                self.assertLessEqual(facts["right"], facts["headRight"] + 1, f"{where}: {facts}")
                page.keyboard.press("Escape")
                expect(page.locator("#historyList .et-run-info").first).to_be_hidden()
                expect(page.locator("#examHistorySummary")).to_be_focused()
                page.context.close()

    def test_a_row_of_the_saved_timetables_keeps_its_date_and_term_inside_on_a_phone(self) -> None:
        def only_look(route) -> None:
            answer = route.fetch()
            data = answer.json()
            for run in data["runs"]:
                run["can_edit"] = run["can_delete"] = False
            route.fulfill(response=answer, json=data)

        for language in ("en", "ar"):
            for width in (390, 320):
                page = self._page(language, width, wide_font=True)
                expect(page.locator("#historyList .et-copy-btn")).to_have_count(1)
                # The longest line there is: after the term it says "View only".
                page.route("**/ops/exam-timetable/list/*", only_look)
                page.evaluate("loadHistory(1)")
                expect(page.locator("#historyList .et-copy-btn")).to_have_count(0)
                page.locator("#examHistorySummary").click()
                line = page.locator("#historyList .et-run-info small")
                expect(line).to_be_visible()
                expect(line).to_contain_text(str(EXAM_TERM))
                out = line.evaluate(
                    "node => { const line = node.getBoundingClientRect(),"
                    " row = node.parentElement.getBoundingClientRect();"
                    " return Math.max(row.left - line.left, line.right - row.right); }"
                )
                self.assertLessEqual(out, 1, f"{language} {width}px")
                page.context.close()

    def _assert_in_window(self, facts: dict, where: str) -> None:
        self.assertTrue(facts["shown"], where)
        self.assertGreaterEqual(facts["left"], 0, f"{where}: {facts}")
        self.assertLessEqual(facts["right"], facts["window"], f"{where}: {facts}")
        self.assertTrue(facts["onTop"], f"{where}: something covers it: {facts}")

    def test_the_tray_sticks_to_the_window_and_stops_above_the_boards_end(self) -> None:
        for language in ("en", "ar"):
            for width, height in ((1440, 640), (390, 760)):
                where = f"{language} {width}x{height}"
                page = self._page(language, width, height=height)
                self._move_one(page, crowd=True)
                self._short_phone(page)
                page.evaluate(BOARD_TOP)
                page.wait_for_function(CORNER_UP)
                facts = page.evaluate(TRAY)
                # The back-to-top button is up, and not on the tray (at 1440 px
                # it sat on its corner, beside Save).
                self.assertTrue(facts["cornerUp"], where)
                self.assertFalse(facts["onCorner"], f"{where}: {facts}")
                # The board runs on below the window, so the tray is held up
                # inside it, over the board.
                self.assertGreater(facts["gridBottom"], facts["height"], f"{where}: {facts}")
                self.assertLessEqual(facts["bottom"], facts["mainBottom"], f"{where}: {facts}")
                self.assertLess(facts["top"], facts["gridBottom"], f"{where}: {facts}")
                self.assertEqual(facts["spills"], [], f"{where}: {facts}")
                self.assertLessEqual(facts["overflow"], 0, where)
                # The one filled button on the header and the tray: Save.
                self.assertEqual(facts["filled"], ["saveLoadedBtn"], where)
                self.assertLessEqual(facts["page"], 0, f"{where}: the page scrolls sideways")
                # At the end it stops under the board: the last row is clear.
                page.evaluate(PAGE_END)
                page.wait_for_function(CORNER_UP)
                facts = page.evaluate(TRAY)
                self.assertLessEqual(
                    facts["lastRowBottom"], facts["top"] + 0.5, f"{where}: {facts}"
                )
                self.assertFalse(facts["onCorner"], f"{where}: {facts}")
                page.context.close()

    def test_what_scrolls_into_view_stops_clear_of_the_tray(self) -> None:
        # A browser brings the keyboard's focus into view the shortest way:
        # without room kept for the tray, a course below the window would stop
        # under it (WCAG 2.4.11).
        for language in ("en", "ar"):
            for width, height in ((1440, 640), (390, 760)):
                where = f"{language} {width}x{height}"
                page = self._page(language, width, height=height)
                self._move_one(page, crowd=True)
                # The board's weeks run on below the window. The phone's one day
                # is put below it instead of making the window short: the day's
                # strip keeps about 88 px at the top and the tray about 281 px at
                # the bottom, and in less than about 430 px no card fits between
                # them (the browser then keeps the card below the strip).
                page.evaluate(LAST_EXAM_BELOW if self._agenda(page) else BOARD_TOP)
                facts = page.evaluate(NEAREST)
                self.assertIsNotNone(facts, f"{where}: no course below the window")
                # The room kept: the foot's height, its gap from the window's
                # edge (<main>'s padding, then the foot's offset), 8 px of air.
                gap = facts["offset"] + facts["padding"]
                self.assertGreater(facts["padding"], 0, where)
                self.assertEqual(facts["block"], f"{math.ceil(facts['foot'] + gap + 8)}px", where)
                self.assertLessEqual(facts["chipBottom"], facts["trayTop"] - 4, f"{where}: {facts}")
                self.assertGreaterEqual(facts["chipTop"], 0, f"{where}: {facts}")
                # Saved again (undone), the tray goes and so does the room kept.
                # One Undo per move: the phone's crowded day took one for each exam.
                for _ in range(len(PLACES) if self._agenda(page) else 1):
                    page.locator("#undoExamBtn").click()
                expect(page.locator("#examChangesTray")).to_be_hidden()
                expect(page.locator("#main-content")).to_have_css("scroll-padding-bottom", "0px")
                page.context.close()

    def test_what_the_keyboard_brings_into_view_stops_below_the_stuck_toolbar(self) -> None:
        # From 768 px the board's toolbar sticks at the window's top. What the
        # keyboard brings into view from above, a card's button or a card given
        # the focus, stops below it, not under it: the board keeps a margin as
        # tall as the toolbar (WCAG 2.4.11).
        for language in ("en", "ar"):
            for width, height in ((1440, 640), (768, 720)):
                page = self._page(language, width, height=height)
                # The page's script marks the toolbar sticky once it has measured it.
                expect(page.locator("#examEditToolbar.et-toolbar-sticky")).to_be_visible()
                for card in (False, True):
                    where = f"{language} {width}x{height} {'a card' if card else 'a button'}"
                    before = page.evaluate(UNDER_THE_TOOLBAR, {"card": card})
                    self.assertTrue(before["sticky"], f"{where}: {before}")
                    self.assertLess(abs(before["barTop"]), 1, f"{where}: {before}")
                    self.assertLess(before["targetTop"], before["barBottom"], f"{where}: {before}")
                    if not card:
                        page.keyboard.press("Shift+Tab")
                    facts = page.evaluate(FOCUS_BELOW_TOOLBAR)
                    self.assertEqual(
                        (facts["course"], facts["what"]), (before["course"], before["what"]), where
                    )
                    # Clear of it by the margin's 8 px, room for the focus ring
                    # (3 px outside a button) to show whole.
                    self.assertGreaterEqual(
                        facts["top"], facts["barBottom"] + 6, f"{where}: {facts}"
                    )
                    self.assertLessEqual(facts["bottom"], facts["window"], f"{where}: {facts}")
                    self.assertTrue(facts["onTop"], f"{where}: something covers it: {facts}")
                page.context.close()

    def test_what_waits_says_why_in_text_that_reads_at_4_5_to_1(self) -> None:
        for theme in ("light", "dark"):
            for language in ("en", "ar"):
                where = f"{language} {theme}"
                page = self._page(language, 1440, theme=theme)
                self._move_one(page)
                page.locator("#examExportBtn").click()
                expect(page.locator("#examExportMenu")).to_be_visible()
                expect(page.locator("#examStudentDataBtn [data-menu-reason]")).to_be_visible()
                measured = page.evaluate(CONTRAST, list(TEXTS))
                for selector, count in TEXTS.items():
                    found = measured[selector]
                    if count is None:
                        self.assertGreater(len(found), 0, f"{where}: {selector}")
                    else:
                        self.assertEqual(len(found), count, f"{where}: {selector} {found}")
                    low = [(name, ratio) for name, ratio in found if ratio is None or ratio < 4.5]
                    self.assertEqual(low, [], f"{where}: {selector}")
                page.context.close()
