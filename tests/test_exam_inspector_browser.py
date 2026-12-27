"""The exam side panel in Chromium (docs/EXAM-TIMETABLE-UI.md, stage 5).

The jsdom suite (tests/frontend/exam-inspector.test.cjs) covers what the panel
says and does; this lays it out for real, in English and Arabic (which mirrors
it), light and dark, in the design's font and in a wide one (Verdana, as CI's
Linux fonts render). Where the workspace holds the board's narrowest week and
the panel's 300 px, the panel docks beside the board (sticky, clear of the
back-to-top button's band) and the board keeps its day columns at 124 px or
more; narrower it lies over the board's end at the window's full height, the
tray keeps clear of it and the back-to-top button steps aside; on a phone it
is a sheet across the window and a tap on a card opens it. The keyboard opens
it onto its title and Escape or the close button hands the focus back to the
card's Details button. Its text reads at 4.5:1, and nothing in it scrolls
sideways. The server's ranking of other times is stubbed with a canned answer.
Nothing leaves the machine (tests/browser_isolation.py).
"""

from __future__ import annotations

import json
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
EXAM = "MATH101"
LEVELS = [
    "rule_breaks",
    "unseated",
    "seats_short",
    "over_limit",
    "heavy_day",
    "multi_exam_day",
    "spacing",
]
#: The 4.5:1 text contrast WCAG asks of running text.
READABLE = 4.5
#: The window's edge, in px, the sticky panel keeps from its top.
STICKY_TOP = 12
#: Where the back-to-top button's band starts above the window's foot: 2rem
#: (32 px) up and 48 px tall, as the tray keeps clear of it.
CORNER_BAND = 32 + 48


def _option(day: str, period: str, verdict: str, changes: dict | None = None, **extra) -> dict:
    return {
        "day": day,
        "period": period,
        "slot_index": 0,
        "verdict": verdict,
        "levels": {},
        "changes": {**{name: 0 for name in LEVELS}, **(changes or {})},
        "clashes_with": [],
        "same_day_with": [],
        **extra,
    }


#: The server's other times for an exam: two as good or better, one worse.
OPTIONS = [
    _option("W1-Tue", P1, "better", {"multi_exam_day": -4, "spacing": 100}),
    _option("W1-Wed", P2, "same"),
    _option(
        "W2-Mon",
        P1,
        "worse",
        {"rule_breaks": 1, "multi_exam_day": 2},
        clashes_with=[{"courses": ["CS101"], "students": 12}],
    ),
]

#: The panel and the board: where each is, how wide the day columns are,
#: what overflows, and where the page's back-to-top button stands.
PANEL = """() => {
  const box = node => node.getBoundingClientRect();
  const panel = document.getElementById('examInspector');
  const layout = panel.closest('.et-schedule-layout');
  const main = layout.querySelector('.et-schedule-main');
  const grid = document.getElementById('schedGrid');
  const body = panel.querySelector('.et-inspector-body');
  const scroller = document.getElementById('main-content');
  const corner = document.getElementById('backToTop');
  const style = getComputedStyle(panel);
  const days = [...grid.querySelectorAll('table.et-week-grid thead th:not(:first-child)')].map(th => box(th).width);
  const heads = [...grid.querySelectorAll('.et-week-day-head')];
  const p = box(panel), m = box(main);
  return {
    open: layout.classList.contains('et-has-inspector'), hidden: panel.hidden, rtl: getComputedStyle(panel).direction === 'rtl',
    position: style.position,
    left: p.left, right: p.right, top: p.top, bottom: p.bottom, width: p.width, height: p.height,
    mainLeft: m.left, mainRight: m.right, mainWidth: m.width,
    gridWidth: grid.clientWidth, board: grid.scrollWidth - grid.clientWidth,
    days: days.length, minDay: Math.round(Math.min(...days)),
    headSpills: heads.filter(node => node.scrollWidth > node.clientWidth + 1).map(node => node.textContent.trim()),
    // A name that does not fit runs under the day's lock, inside the head.
    nameSpills: [...grid.querySelectorAll('.et-week-day-name')].filter(node => node.scrollWidth > node.clientWidth + 1).map(node => node.textContent.trim()),
    page: document.documentElement.scrollWidth - innerWidth,
    scroller: scroller.scrollWidth - scroller.clientWidth,
    panelOverflow: panel.scrollWidth - panel.clientWidth, bodyOverflow: body.scrollWidth - body.clientWidth,
    covers: document.body.classList.contains('et-inspector-covers'),
    cornerUp: corner.classList.contains('visible') && corner.getAnimations().length === 0,
    cornerVisibility: getComputedStyle(corner).visibility,
    width_: innerWidth, height_: innerHeight,
  };
}"""
#: Scrolls <main> until the layout's top is `by` px above the window's top
#: (past the panel's start), and says how far it went.
SCROLL_PAST = """by => {
  const main = document.getElementById('main-content');
  const layout = document.querySelector('.et-schedule-layout');
  main.scrollTop += layout.getBoundingClientRect().top + by;
  return main.scrollTop;
}"""
#: Scrolls <main> by a fixed distance: enough for the back-to-top button
#: to come up (it does past 400 px).
SCROLL_BY = "by => { document.getElementById('main-content').scrollTop += by; }"
#: The back-to-top button is up and has stopped sliding.
CORNER_UP = """() => {
  const corner = document.getElementById('backToTop');
  return corner.classList.contains('visible') && corner.getAnimations().length === 0;
}"""
#: The tray and the panel: every shown tray button's rect, the panel's, and the
#: board foot's padding at the inline end.
TRAY = """() => {
  const box = node => node.getBoundingClientRect();
  const tray = document.getElementById('examChangesTray');
  const foot = document.getElementById('examBoardFoot');
  const panel = document.getElementById('examInspector');
  const buttons = [...tray.querySelectorAll('.btn')].filter(node => box(node).width > 0);
  const rect = node => ({ id: node.id, left: box(node).left, right: box(node).right });
  return {
    buttons: buttons.map(rect), panel: panel.hidden ? null : rect(panel),
    trayWidth: box(tray).width, padding: getComputedStyle(foot).paddingInlineEnd,
    overflow: tray.scrollWidth - tray.clientWidth,
  };
}"""
#: The card's buttons and its code, against the card.
CARD = """code => {
  const box = node => node.getBoundingClientRect();
  const card = [...document.querySelectorAll('#schedGrid .et-course')].find(item => item.dataset.course === code);
  const actions = card.querySelector('.et-course-card-actions');
  const codeLine = card.querySelector('.et-course-code');
  const details = card.querySelector('[data-exam-details]');
  const style = getComputedStyle(card);
  const inner = box(card).width - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight) - parseFloat(style.borderLeftWidth) - parseFloat(style.borderRightWidth);
  return {
    position: getComputedStyle(actions).position, display: getComputedStyle(details).display,
    label: details.getAttribute('aria-label'), title: details.getAttribute('title'),
    cardWidth: box(card).width, innerWidth: inner, codeWidth: box(codeLine).width,
    codeCut: codeLine.scrollWidth - codeLine.clientWidth,
  };
}"""
STUDENTS_CARD = """code => {
  const box = node => { const r = node.getBoundingClientRect(); return { top: r.top, bottom: r.bottom, width: r.width }; };
  const card = [...document.querySelectorAll('#schedGrid .et-course')].find(item => item.dataset.course === code);
  const actions = card.querySelector('.et-course-card-actions');
  const related = card.querySelector('[data-exam-related]');
  const style = getComputedStyle(card);
  const inner = card.getBoundingClientRect().width - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight) - parseFloat(style.borderLeftWidth) - parseFloat(style.borderRightWidth);
  const r = related.getBoundingClientRect();
  const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
  return {
    actions: box(actions), shown: getComputedStyle(actions).opacity, related: box(related),
    count: box(card.querySelector('.et-review-badges')), countText: card.querySelector('.et-review-badges').textContent.trim(),
    nameWidth: box(card.querySelector('.et-course-full-name')).width, innerWidth: inner,
    reached: Boolean(hit && related.contains(hit)),
  };
}"""
#: The panel's texts, each kind with how many of it there should be (None: at
#: least one), measured at its worst contrast.
TEXTS = {
    ".et-inspector-kicker": 1,
    "#examInspectorCode": 1,
    "#examInspectorName": 1,
    "#examInspectorMeta": 1,
    "#examInspectorWhen, #examInspectorWhen *": None,
    ".et-inspector-facts dt": 4,
    ".et-inspector-facts dd *": None,
    "#examInspectorSharedStatus": 1,
    "#examInspectorShared .et-inspector-peer *": None,
    ".et-inspector-hint": 1,
    "#examInspectorTimesStatus": 1,
    "#examInspectorTimes .et-inspector-time *": None,
    "#examInspectorWorseSummary": 1,
    "#examInspectorWorseList .et-inspector-time *": None,
    "#examInspectorRoomList *": None,
    ".et-inspector-heading": 3,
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
class ExamInspectorBrowserTests(StaticLiveServerTestCase):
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
        touch: bool = False,
    ):
        # Pages opened before stay open, and may still be asking for the run list.
        with live_server_paused(self.server_thread):
            user = get_user_model().objects.create_user(
                username=f"panel-{language}-{get_user_model().objects.count()}"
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
        context.add_init_script(
            f"try {{ localStorage.setItem('theme', {theme!r}); "
            "localStorage.setItem('exam-timetable-live-update', 'off'); } catch (error) {}"
        )
        if wide_font:
            context.add_init_script(WIDE_FONT)

        # The server's ranking of other times, answered from here.
        def rank(route) -> None:
            body = json.loads(route.request.post_data or "{}")
            route.fulfill(
                json={
                    "ok": True,
                    "course_code": body.get("course_code"),
                    "course_identity": body.get("course_identity"),
                    "editor_revision": body.get("editor_revision"),
                    "members": [body.get("course_code")],
                    "current": {"day": "W1-Sun", "period": P1, "levels": {}},
                    "options": OPTIONS,
                    "seats_counted": False,
                }
            )

        context.route("**/ops/exam-timetable/move-options/", rank)
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        self.addCleanup(lambda: self.assertEqual(errors, []))
        page.goto(f"{self.live_server_url}/exam-timetable/?run={self.run_id}")
        expect(page.locator("#examRunTitle")).to_have_text(LABEL)
        expect(page.locator("#schedGrid .et-course").first).to_be_visible()
        page.evaluate("async () => { await document.fonts.ready; return true; }")
        return page

    def _card(self, page, code: str = EXAM):
        return page.locator(f'#schedGrid .et-course[data-course="{code}"]')

    def _open(self, page, code: str = EXAM) -> None:
        """Opens the panel with the card's Details button, and waits for the ranking."""
        card = self._card(page, code)
        card.scroll_into_view_if_needed()
        card.hover()
        card.locator("[data-exam-details]").click()
        expect(page.locator("#examInspector")).to_be_visible()
        expect(page.locator("#examInspectorTimes .et-inspector-time").first).to_be_visible()

    def _corner_up_again(self, page) -> None:
        """A resize can put the page back above the 400 px the back-to-top
        button needs: scrolled again, it comes up and can be measured."""
        page.evaluate("() => { document.getElementById('main-content').scrollTop = 0; }")
        page.evaluate(SCROLL_BY, 700)
        page.wait_for_function(CORNER_UP)

    def _assert_never_sideways(self, facts: dict, where: str) -> None:
        self.assertLessEqual(facts["page"], 0, f"{where}: the page scrolls sideways")
        self.assertLessEqual(facts["scroller"], 0, f"{where}: <main> scrolls sideways")
        self.assertLessEqual(facts["panelOverflow"], 0, f"{where}: the panel scrolls sideways")
        self.assertLessEqual(
            facts["bodyOverflow"], 0, f"{where}: the panel's body scrolls sideways"
        )

    def test_docked_beside_the_board_the_panel_leaves_the_days_wide_enough(self) -> None:
        looks = [(1440, 900, False), (1366, 768, False), (1366, 768, True)]
        for language in ("en", "ar"):
            for width, height, wide_font in looks:
                where = f"{language} {width}x{height}{' wide font' if wide_font else ''}"
                page = self._page(language, width, height=height, wide_font=wide_font)
                self._open(page)
                facts = page.evaluate(PANEL)
                self.assertTrue(facts["open"], where)
                self.assertEqual(facts["position"], "sticky", f"{where}: {facts}")
                self.assertAlmostEqual(facts["width"], 300, delta=1, msg=f"{where}: {facts}")
                # Beside the board, 16 px from it: to its right in English, its left in Arabic.
                if language == "en":
                    self.assertAlmostEqual(
                        facts["left"] - facts["mainRight"], 16, delta=1, msg=f"{where}: {facts}"
                    )
                else:
                    self.assertTrue(facts["rtl"], where)
                    self.assertAlmostEqual(
                        facts["mainLeft"] - facts["right"], 16, delta=1, msg=f"{where}: {facts}"
                    )
                self.assertFalse(facts["covers"], where)
                self.assertLessEqual(facts["board"], 0, f"{where}: the board scrolls sideways")
                self.assertEqual(facts["days"], 5 * 3, where)
                self.assertGreaterEqual(facts["minDay"], 124, f"{where}: {facts}")
                self.assertEqual(facts["headSpills"], [], f"{where}: a day head overflows")
                self.assertEqual(
                    facts["nameSpills"], [], f"{where}: a day's name runs under its lock"
                )
                self._assert_never_sideways(facts, where)
                page.context.close()

    def test_docked_it_sticks_below_the_windows_top_and_clear_of_the_back_to_top_band(
        self,
    ) -> None:
        for language in ("en", "ar"):
            for width, height in ((1440, 900), (1366, 768)):
                where = f"{language} {width}x{height}"
                page = self._page(language, width, height=height)
                self._open(page)
                page.evaluate("() => { document.getElementById('main-content').scrollTop = 0; }")
                before = page.evaluate(PANEL)
                # Well past the panel's start, the board running on below it.
                page.evaluate(SCROLL_PAST, 300)
                page.wait_for_function(CORNER_UP)
                facts = page.evaluate(PANEL)
                self.assertEqual(facts["position"], "sticky", where)
                self.assertGreater(
                    before["top"], STICKY_TOP + 100, f"{where}: it starts lower down"
                )
                self.assertAlmostEqual(facts["top"], STICKY_TOP, delta=1.5, msg=f"{where}: {facts}")
                # (half a pixel for the fractional height the panel's content gives it)
                self.assertLessEqual(
                    facts["bottom"], facts["height_"] - CORNER_BAND + 0.5, f"{where}: {facts}"
                )
                self.assertFalse(facts["covers"], where)
                # The back-to-top button stays up: the panel never lies over it.
                self.assertTrue(facts["cornerUp"], where)
                self.assertEqual(facts["cornerVisibility"], "visible", where)
                self._assert_never_sideways(facts, where)
                page.context.close()

    def test_over_the_boards_end_it_is_the_windows_full_height_and_the_tray_keeps_clear(
        self,
    ) -> None:
        for language in ("en", "ar"):
            for width, height in ((1152, 900), (768, 1024)):
                where = f"{language} {width}x{height}"
                page = self._page(language, width, height=height)
                closed = page.evaluate(PANEL)
                self._open(page)
                page.evaluate(SCROLL_BY, 600)
                page.wait_for_function(CORNER_UP)
                facts = page.evaluate(PANEL)
                self.assertTrue(facts["open"], where)
                self.assertEqual(facts["position"], "fixed", f"{where}: {facts}")
                self.assertEqual(facts["top"], 0, where)
                self.assertAlmostEqual(facts["height"], facts["height_"], delta=1, msg=where)
                self.assertAlmostEqual(facts["width"], 360, delta=1, msg=f"{where}: {facts}")
                # At the window's inline-end edge.
                if language == "en":
                    self.assertAlmostEqual(facts["right"], facts["width_"], delta=1, msg=where)
                else:
                    self.assertAlmostEqual(facts["left"], 0, delta=1, msg=where)
                # The board keeps the width it had with the panel closed.
                self.assertAlmostEqual(facts["mainWidth"], closed["mainWidth"], delta=1, msg=where)
                self.assertEqual(facts["gridWidth"], closed["gridWidth"], where)
                self.assertTrue(facts["covers"], where)
                self.assertEqual(facts["cornerVisibility"], "hidden", where)
                self._assert_never_sideways(facts, where)
                # An unsaved change (a time chosen in the panel): the tray's buttons
                # keep out from under the panel.
                page.locator("#examInspectorTimes .et-inspector-time").first.click()
                expect(page.locator("#examChangesTray")).to_be_visible()
                tray = page.evaluate(TRAY)
                self.assertGreater(len(tray["buttons"]), 0, where)
                self.assertEqual(tray["overflow"] <= 0, True, where)
                for button in tray["buttons"]:
                    if language == "en":
                        self.assertLessEqual(
                            button["right"], tray["panel"]["left"] + 0.5, f"{where}: {button}"
                        )
                    else:
                        self.assertGreaterEqual(
                            button["left"], tray["panel"]["right"] - 0.5, f"{where}: {button}"
                        )
                # Closed, the class goes, the button comes back and the tray spans the board.
                page.locator("#examInspectorClose").click()
                expect(page.locator("#examInspector")).to_be_hidden()
                after = page.evaluate(TRAY)
                self.assertEqual(after["padding"], "0px", where)
                self.assertGreater(after["trayWidth"], tray["trayWidth"] + 200, f"{where}: {after}")
                # Scrolled again, the button comes back up, and is shown.
                page.evaluate("() => { document.getElementById('main-content').scrollTop = 0; }")
                page.evaluate(SCROLL_BY, 700)
                page.wait_for_function(CORNER_UP)
                facts = page.evaluate(PANEL)
                self.assertFalse(facts["covers"], where)
                self.assertFalse(facts["open"], where)
                self.assertEqual(facts["cornerVisibility"], "visible", where)
                page.context.close()

    def test_resizing_with_the_panel_open_docks_and_undocks_it(self) -> None:
        for language in ("en", "ar"):
            where = language
            page = self._page(language, 1440)
            self._open(page)
            page.evaluate(SCROLL_BY, 600)
            page.wait_for_function(CORNER_UP)
            facts = page.evaluate(PANEL)
            self.assertEqual(facts["position"], "sticky", where)
            self.assertFalse(facts["covers"], where)
            page.set_viewport_size({"width": 1152, "height": 900})
            page.wait_for_function("() => document.body.classList.contains('et-inspector-covers')")
            self._corner_up_again(page)
            facts = page.evaluate(PANEL)
            self.assertEqual(facts["position"], "fixed", f"{where}: {facts}")
            self.assertEqual(facts["cornerVisibility"], "hidden", where)
            self._assert_never_sideways(facts, where)
            page.set_viewport_size({"width": 1440, "height": 900})
            page.wait_for_function("() => !document.body.classList.contains('et-inspector-covers')")
            self._corner_up_again(page)
            facts = page.evaluate(PANEL)
            self.assertEqual(facts["position"], "sticky", f"{where}: {facts}")
            self.assertEqual(facts["cornerVisibility"], "visible", where)
            self.assertTrue(facts["open"], where)
            self.assertGreaterEqual(facts["minDay"], 124, f"{where}: {facts}")
            self._assert_never_sideways(facts, where)
            page.context.close()

    def test_on_a_phone_a_tap_opens_a_sheet_across_the_window(self) -> None:
        for language in ("en", "ar"):
            where = f"{language} 390x844"
            page = self._page(language, 390, height=844, touch=True)
            # 390 px is the phone's day agenda: no week board, no day columns.
            self.assertTrue(
                page.evaluate(
                    "document.getElementById('schedGrid').classList.contains('et-agenda')"
                ),
                where,
            )
            card = self._card(page)
            # A card there has no Pin or Move (they live in the panel), and its
            # one button, Details, is clipped away until the keyboard has it.
            self.assertEqual(card.locator("[data-exam-pin], [data-exam-move]").count(), 0, where)
            details = card.locator("[data-exam-details]")
            self.assertEqual(details.count(), 1, where)
            expect(details).to_have_css("clip-path", "inset(50%)")
            closed = page.evaluate(PANEL)
            self.assertEqual(closed["days"], 0, f"{where}: {closed}")
            card.scroll_into_view_if_needed()
            # The card's code, away from its buttons.
            card.locator(".et-course-code").tap()
            expect(page.locator("#examInspector")).to_be_visible()
            expect(page.locator("#examInspectorTimes .et-inspector-time").first).to_be_visible()
            facts = page.evaluate(PANEL)
            self.assertEqual(facts["position"], "fixed", f"{where}: {facts}")
            self.assertAlmostEqual(
                facts["width"], facts["width_"], delta=1, msg=f"{where}: {facts}"
            )
            self.assertEqual(facts["top"], 0, where)
            self.assertAlmostEqual(facts["height"], facts["height_"], delta=1, msg=where)
            self.assertTrue(facts["covers"], where)
            self.assertEqual(facts["gridWidth"], closed["gridWidth"], where)
            self.assertEqual(facts["days"], 0, f"{where}: {facts}")
            self._assert_never_sideways(facts, where)
            tray_hidden = page.evaluate(TRAY)
            self.assertEqual(tray_hidden["padding"], "0px", where)
            # Closed, the keyboard goes back to the card's Details button (it
            # shows itself while it has focus).
            expect(page.locator("#examInspectorTitle")).to_be_focused()
            page.keyboard.press("Escape")
            expect(page.locator("#examInspector")).to_be_hidden()
            expect(details).to_be_focused()
            expect(details).not_to_have_css("clip-path", "inset(50%)")
            page.context.close()

    def test_with_a_mouse_the_students_views_button_sits_beside_the_count(self) -> None:
        for language in ("en", "ar"):
            where = language
            page = self._page(language, 1366)
            page.locator('#examReviewMode label:has(input[value="students"])').click()
            card = self._card(page)
            related = card.locator("[data-exam-related]")
            expect(related).to_be_visible()
            card.hover()
            facts = page.evaluate(STUDENTS_CARD, EXAM)
            self.assertEqual(facts["shown"], "1", f"{where}: the buttons show: {facts}")
            # Below the floating buttons, so nothing covers it.
            self.assertGreaterEqual(
                facts["related"]["top"], facts["actions"]["bottom"] - 0.5, f"{where}: {facts}"
            )
            self.assertTrue(facts["reached"], f"{where}: {facts}")
            # On the student count's line.
            self.assertTrue(facts["countText"], f"{where}: {facts}")
            self.assertLess(facts["related"]["top"], facts["count"]["bottom"], f"{where}: {facts}")
            self.assertGreater(
                facts["related"]["bottom"], facts["count"]["top"], f"{where}: {facts}"
            )
            # The name keeps the card's width, as in the other views.
            self.assertGreaterEqual(
                facts["nameWidth"], facts["innerWidth"] - 0.5, f"{where}: {facts}"
            )
            related.click()
            expect(related).to_have_attribute("aria-pressed", "true")
            page.context.close()

    def test_with_a_mouse_the_card_buttons_float_and_say_which_exam(self) -> None:
        for language in ("en", "ar"):
            where = language
            page = self._page(language, 1440)
            card = self._card(page)
            card.hover()
            facts = page.evaluate(CARD, EXAM)
            self.assertEqual(facts["position"], "absolute", f"{where}: {facts}")
            # The code line keeps the card's whole width: the buttons float over
            # its corner, and their empty column keeps no gap (they took ~100 px
            # of a column before).
            self.assertGreaterEqual(
                facts["codeWidth"], facts["innerWidth"] - 0.5, f"{where}: {facts}"
            )
            self.assertLessEqual(facts["codeCut"], 0, f"{where}: {facts}")
            word = "التفاصيل" if language == "ar" else "Details"
            self.assertRegex(facts["label"], rf"^{word}: {EXAM}\b", where)
            self.assertIn("CALCULUS", facts["label"].upper(), where)
            self.assertEqual(facts["title"], facts["label"], where)
            expect(card.locator("[data-exam-details]")).to_have_accessible_name(facts["label"])
            expect(card.locator("[data-exam-details]")).to_have_attribute("aria-expanded", "false")
            self._open(page)
            expect(card.locator("[data-exam-details]")).to_have_attribute("aria-expanded", "true")
            page.context.close()

    def test_the_keyboard_opens_it_onto_its_title_and_gets_its_card_back(self) -> None:
        for language in ("en", "ar"):
            where = language
            page = self._page(language, 1440)
            card = self._card(page)
            details = card.locator("[data-exam-details]")
            title = page.locator("#examInspectorTitle")
            # Details by the keyboard: the title takes the focus.
            details.focus()
            page.keyboard.press("Enter")
            expect(page.locator("#examInspector")).to_be_visible()
            expect(title).to_be_focused()
            expect(page.locator("#examInspectorCode")).to_have_text(EXAM)
            # Escape from inside it closes it, and the card's button has the focus.
            page.keyboard.press("Escape")
            expect(page.locator("#examInspector")).to_be_hidden()
            expect(details).to_be_focused()
            # Opened again, the close button does the same.
            page.keyboard.press("Enter")
            expect(title).to_be_focused()
            page.locator("#examInspectorClose").focus()
            page.keyboard.press("Enter")
            expect(page.locator("#examInspector")).to_be_hidden()
            expect(details).to_be_focused()
            self.assertFalse(page.evaluate(PANEL)["open"], where)
            page.context.close()

    def test_the_panels_text_reads_at_4_5_to_1_in_light_and_dark(self) -> None:
        for theme in ("light", "dark"):
            for language in ("en", "ar"):
                where = f"{language} {theme}"
                page = self._page(language, 1440, theme=theme)
                self._open(page)
                # Every list open: the times that are worse too.
                page.locator("#examInspectorWorse > summary").click()
                expect(
                    page.locator("#examInspectorWorseList .et-inspector-time").first
                ).to_be_visible()
                measured = page.evaluate(CONTRAST, list(TEXTS))
                for selector, count in TEXTS.items():
                    found = measured[selector]
                    if count is None:
                        self.assertGreater(len(found), 0, f"{where}: {selector}")
                    else:
                        self.assertEqual(len(found), count, f"{where}: {selector} {found}")
                    low = [
                        (name, ratio) for name, ratio in found if ratio is None or ratio < READABLE
                    ]
                    self.assertEqual(low, [], f"{where}: {selector}")
                self.assertRegex(page.locator("#examInspectorMeta").inner_text(), r"\S", where)
                self._assert_never_sideways(page.evaluate(PANEL), where)
                page.context.close()
