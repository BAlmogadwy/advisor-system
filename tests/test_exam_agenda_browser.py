"""The phone's day agenda in Chromium (docs/EXAM-TIMETABLE-UI.md, stage 7).

At 600 px and narrower the board is one exam day at a time: a strip of day tabs
(sticky at the top of the scroller), then the chosen day's periods with their
exams. The jsdom suite covers what is drawn; this lays it out for real: at 390
and 360 px, in English and Arabic, light and dark, in the design's font and in
a wide one (Verdana, as CI's Linux fonts render), on a touch screen. The page
never scrolls sideways (the strip does, and only it), no card text spills out of
its card, the last day's tab comes fully into the strip, the strip sticks, every
touch target is 44 px, texts read at 4.5:1, a tap opens the panel at once as a
sheet, a move made in the panel shows its destination day above the tray, turning
the phone keeps the day, a mouse at 560 px has Details on hover and nothing
draggable, the arrow keys step through the tabs (mirrored in Arabic), what the
keyboard brings into view (in the day or among the exams not placed, and a card
given the focus) stops below the strip, a taller strip too, and Find gives the
keyboard to an exam of another day. Nothing leaves the machine
(tests/browser_isolation.py).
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
from tests.test_design_contrast_browser import MEASURE
from tests.test_exam_rosters_browser import WIDE_FONT

playwright_api = pytest.importorskip("playwright.sync_api")
expect = playwright_api.expect
sync_playwright = playwright_api.sync_playwright

WORK_DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu"]
#: Fifteen days, Sunday of week 1 to Thursday of week 3: the strip overflows a phone.
DAYS = [f"W{week}-{day}" for week in (1, 2, 3) for day in WORK_DAYS]
P1, P2 = "08:00-10:00", "13:00-15:00"
#: Where the build is told to put each exam; the pins are taken off the saved
#: run after, so every card can be moved.
PLACES = [
    {"course_code": "MATH101", "day": "W1-Sun", "period": P1},
    {"course_code": "IS201", "day": "W1-Sun", "period": P1},
    {"course_code": "CS101", "day": "W1-Mon", "period": P2},
    {"course_code": "PHYS103 (1)", "day": "W2-Wed", "period": P1},
    {"course_code": "PHYS103 (2)", "day": "W3-Thu", "period": P2},
]

#: The agenda against the window: what is drawn, what scrolls sideways (the
#: strip, and anything else that is an overflow container), every text of a
#: shown card that is not inside it, and every code cut short.
LAYOUT = """() => {
  const grid = document.getElementById('schedGrid');
  const main = document.getElementById('main-content');
  const box = node => node.getBoundingClientRect();
  const strip = grid.querySelector('.et-agenda-days');
  const panel = grid.querySelector('.et-agenda-day:not([hidden])');
  const cards = [...panel.querySelectorAll('.et-course')];
  const scrollers = [...grid.querySelectorAll('*')].filter(node => {
    const overflow = getComputedStyle(node).overflowX;
    return (overflow === 'auto' || overflow === 'scroll') && node.scrollWidth > node.clientWidth + 1;
  }).map(node => node.className || node.id || node.tagName);
  return {
    agenda: grid.classList.contains('et-agenda'),
    tables: grid.querySelectorAll('table').length,
    tabs: grid.querySelectorAll('.et-agenda-tab').length,
    panels: grid.querySelectorAll('.et-agenda-day:not([hidden])').length,
    cards: cards.length,
    page: document.documentElement.scrollWidth - window.innerWidth,
    main: main.scrollWidth - main.clientWidth,
    grid: grid.scrollWidth - grid.clientWidth,
    scrollers,
    stripOverflow: strip.scrollWidth - strip.clientWidth,
    rtl: getComputedStyle(strip).direction === 'rtl',
    spills: cards.flatMap(card => [...card.querySelectorAll('*')]
      .filter(node => box(node).width > 0 && getComputedStyle(node).position !== 'absolute'
        && (box(node).left < box(card).left - 1 || box(node).right > box(card).right + 1
            || box(node).top < box(card).top - 1 || box(node).bottom > box(card).bottom + 1))
      .map(node => `${card.dataset.course}: ${node.className || node.tagName}`)),
    codeSpills: cards.flatMap(card => [...card.querySelectorAll('.et-course-code')]
      .filter(code => code.scrollWidth > code.clientWidth + 1).map(code => code.textContent)),
    cardsOutside: cards.filter(card => box(card).left < -1 || box(card).right > innerWidth + 1).map(card => card.dataset.course),
  };
}"""
#: Chooses the last day and says where its tab sits against the strip's box.
LAST_TAB = """() => {
  const grid = document.getElementById('schedGrid');
  const tabs = [...grid.querySelectorAll('.et-agenda-tab')];
  tabs[tabs.length - 1].click();
  const strip = grid.querySelector('.et-agenda-days');
  const tab = grid.querySelector('.et-agenda-tab[aria-selected="true"]');
  const a = tab.getBoundingClientRect(), b = strip.getBoundingClientRect();
  return { day: tab.dataset.agendaDay, last: tab === tabs[tabs.length - 1],
           left: a.left - b.left, right: b.right - a.right, scrollLeft: strip.scrollLeft,
           panel: grid.querySelector('.et-agenda-day:not([hidden])').dataset.agendaPanel };
}"""
#: The sizes a thumb needs: the tabs, the period locks and the cards of the shown day.
TARGETS = """() => {
  const grid = document.getElementById('schedGrid');
  const size = node => { const r = node.getBoundingClientRect(); return [Math.round(r.width), Math.round(r.height)]; };
  const panel = grid.querySelector('.et-agenda-day:not([hidden])');
  return {
    tabs: [...grid.querySelectorAll('.et-agenda-tab')].map(size),
    locks: [...panel.querySelectorAll('.et-agenda-period .et-lock-period')].map(size),
    cards: [...panel.querySelectorAll('.et-course')].map(size),
    coarse: matchMedia('(pointer: coarse)').matches,
  };
}"""
#: Pads the shown day so it is taller than the window, scrolls <main> into
#: the day, and says where the strip is against the scroller's top and
#: what is on top at the strip's centre.
STICKY = """() => {
  const main = document.getElementById('main-content');
  const grid = document.getElementById('schedGrid');
  const panel = grid.querySelector('.et-agenda-day:not([hidden])');
  const filler = panel.appendChild(document.createElement('div'));
  filler.style.height = '2400px';
  const strip = grid.querySelector('.et-agenda-days');
  // Scrolled so the day's first card is passing under the strip.
  const card = panel.querySelector('.et-course');
  main.scrollTop += card.getBoundingClientRect().top - main.getBoundingClientRect().top - 20;
  const box = strip.getBoundingClientRect();
  const hit = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2);
  const out = { scrolled: main.scrollTop, offset: box.top - main.getBoundingClientRect().top,
                onTop: Boolean(hit && strip.contains(hit)), hit: hit && (hit.className || hit.tagName) };
  filler.remove();
  return out;
}"""
#: Where a card is: [day, period], and the day the agenda shows.
PLACE = """code => {
  const card = [...document.querySelectorAll('#schedGrid .et-course')].find(item => item.dataset.course === code);
  const section = card.closest('.et-agenda-period');
  return [section.dataset.day, section.dataset.period];
}"""
SELECTED = """() => {
  const tab = document.querySelector('#schedGrid .et-agenda-tab[aria-selected="true"]');
  const panel = document.querySelector('#schedGrid .et-agenda-day:not([hidden])');
  return [tab && tab.dataset.agendaDay, panel && panel.dataset.agendaPanel];
}"""
#: Where the sheet is, against the window.
SHEET = """() => {
  const panel = document.getElementById('examInspector');
  const box = panel.getBoundingClientRect();
  const hit = document.elementFromPoint(box.left + box.width / 2, box.top + 40);
  return { shown: !panel.hidden && box.width > 0, left: box.left, right: box.right, top: box.top,
           bottom: box.bottom, window: [innerWidth, innerHeight], onTop: Boolean(hit && panel.contains(hit)) };
}"""
#: The shown day's last period against the tray, and whether the page scrolls.
END = """() => {
  const main = document.getElementById('main-content');
  main.scrollTop = main.scrollHeight;
  const panel = document.querySelector('#schedGrid .et-agenda-day:not([hidden])');
  const periods = [...panel.querySelectorAll('.et-agenda-period')];
  const tray = document.getElementById('examChangesTray').getBoundingClientRect();
  return { last: periods[periods.length - 1].getBoundingClientRect().bottom, tray: tray.top,
           scrollable: main.scrollHeight > main.clientHeight, window: innerHeight };
}"""
#: Where the strip's selected tab sits against its box.
TAB_IN_STRIP = """() => {
  const strip = document.querySelector('#schedGrid .et-agenda-days');
  const tab = strip.querySelector('[aria-selected="true"]');
  const a = tab.getBoundingClientRect(), b = strip.getBoundingClientRect();
  return { day: tab.dataset.agendaDay, left: a.left - b.left, right: b.right - a.right,
           focused: document.activeElement === tab };
}"""
#: Where the keyboard's focus is against the strip: inside the shown day, below
#: the strip, and on top at its centre.
FOCUS_BELOW_STRIP = """() => {
  const focused = document.activeElement;
  const strip = document.querySelector('#schedGrid .et-agenda-days').getBoundingClientRect();
  const box = focused.getBoundingClientRect();
  const hit = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2);
  return { inDay: Boolean(focused.closest('.et-agenda-day:not([hidden])')),
           notPlaced: Boolean(focused.closest('.et-unplaced')),
           what: focused.className || focused.tagName, course: focused.dataset.course || null,
           top: box.top, bottom: box.bottom, stripBottom: strip.bottom, window: innerHeight,
           onTop: Boolean(hit && focused.contains(hit)), hit: hit && (hit.className || hit.tagName) };
}"""
#: Scrolls <main> so that what `selector` names sits 35 px from the window's top,
#: under the stuck strip. With `focusNext`, gives the keyboard (without a scroll)
#: to what the keyboard reaches after it, so that Shift+Tab goes back to it.
UNDER_THE_STRIP = """({ selector, focusNext }) => {
  const main = document.getElementById('main-content');
  const grid = document.getElementById('schedGrid');
  const target = grid.querySelector(selector);
  main.scrollTop += target.getBoundingClientRect().top - main.getBoundingClientRect().top - 35;
  if (focusNext) {
    const tabbable = [...grid.querySelectorAll('button, a[href], [tabindex]')]
      .filter(node => node.tabIndex >= 0 && !node.disabled && node.getClientRects().length);
    tabbable[tabbable.indexOf(target) + 1].focus({ preventScroll: true });
  }
  const strip = grid.querySelector('.et-agenda-days').getBoundingClientRect();
  return { targetTop: target.getBoundingClientRect().top, stripTop: strip.top, stripBottom: strip.bottom };
}"""
#: The shown day's lock, in its head.
DAY_LOCK = "#schedGrid .et-agenda-day:not([hidden]) .et-agenda-head [data-lock-day]"
#: Two frames: what a resize observer had to do has been done.
TWO_FRAMES = "() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))"
#: The texts of the agenda, by kind, each with how many of it there should be
#: (None: at least one), measured at its worst contrast.
TEXTS = {
    ".et-agenda-tab-name": None,
    ".et-agenda-tab-number": None,
    ".et-agenda-day:not([hidden]) .et-agenda-title": 1,
    ".et-agenda-day:not([hidden]) .et-agenda-week": 1,
    ".et-agenda-day:not([hidden]) .et-agenda-head .et-week-day-fact": None,
    ".et-agenda-day:not([hidden]) .et-agenda-period-title .et-period-start": 2,
    ".et-agenda-day:not([hidden]) .et-agenda-period-title .et-period-end": 2,
    ".et-agenda-day:not([hidden]) .et-agenda-period-facts": 2,
    ".et-agenda-day:not([hidden]) .et-course-code": None,
    ".et-agenda-day:not([hidden]) .et-course-full-name": None,
}
CONTRAST = (
    "(selectors) => {"
    + MEASURE
    + """
return Object.fromEntries(selectors.map(selector => [selector,
  [...document.querySelectorAll('#schedGrid ' + selector)].filter(node => shown(node) && ownText(node))
    .map(node => [label(node), contrastOf(node)])]));
}"""
)


@override_settings(EXAM_JOBS_ENABLED=False)
class ExamAgendaBrowserTests(StaticLiveServerTestCase):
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
            label="Agenda",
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
        touch: bool = True,
        height: int = 844,
        wide_font: bool = False,
    ):
        # Pages opened before stay open, and may still be asking for the run list.
        with live_server_paused(self.server_thread):
            user = get_user_model().objects.create_user(
                username=f"agenda-{language}-{get_user_model().objects.count()}"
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
        # The theme the page's own switch saves, and Live update off: a move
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
        expect(
            page.locator("#schedGrid .et-agenda-day:not([hidden]) .et-course").first
        ).to_be_visible()
        page.evaluate("async () => { await document.fonts.ready; return true; }")
        return page

    def _tab(self, page, day: str):
        return page.locator(f'#schedGrid .et-agenda-tab[data-agenda-day="{day}"]')

    def _tap_card(self, page, code: str) -> None:
        """A tap on the card's start edge, away from the clipped Details button."""
        card = page.locator(
            f'#schedGrid .et-agenda-day:not([hidden]) .et-course[data-course="{code}"]'
        )
        card.scroll_into_view_if_needed()
        box = card.bounding_box()
        page.touchscreen.tap(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)

    def test_the_agenda_fits_the_window_and_only_the_strip_scrolls_sideways(self) -> None:
        # Both themes in the design's font; the wide font once (a theme moves no box).
        looks = [("light", False), ("dark", False), ("light", True)]
        for language in ("en", "ar"):
            for theme, wide_font in looks:
                for width in (390, 360):
                    where = f"{language} {theme} {width}px{' wide font' if wide_font else ''}"
                    page = self._page(language, width, theme=theme, wide_font=wide_font)
                    font = page.evaluate(
                        "getComputedStyle(document.querySelector('#schedGrid .et-course-code')).fontFamily"
                    )
                    self.assertEqual(font.startswith("Verdana"), wide_font, f"{where}: {font}")
                    facts = page.evaluate(LAYOUT)
                    self.assertTrue(facts["agenda"], where)
                    self.assertEqual(facts["tables"], 0, where)
                    self.assertEqual(facts["tabs"], len(DAYS), where)
                    self.assertEqual(facts["panels"], 1, where)
                    self.assertGreaterEqual(facts["cards"], 1, where)
                    self.assertEqual(facts["rtl"], language == "ar", where)
                    # The page, <main> and the board stay put; the strip (15 tabs) is the one scroller.
                    self.assertLessEqual(facts["page"], 0, f"{where}: the page scrolls sideways")
                    self.assertLessEqual(facts["main"], 0, f"{where}: main scrolls sideways")
                    self.assertLessEqual(facts["grid"], 0, f"{where}: the board scrolls sideways")
                    self.assertGreater(facts["stripOverflow"], 0, f"{where}: the strip fits")
                    self.assertEqual(
                        facts["scrollers"], ["et-agenda-days"], f"{where}: {facts['scrollers']}"
                    )
                    self.assertEqual(facts["spills"], [], where)
                    self.assertEqual(facts["codeSpills"], [], where)
                    self.assertEqual(facts["cardsOutside"], [], where)
                    # The last day, chosen: its tab comes fully into the strip, its panel shows.
                    last = page.evaluate(LAST_TAB)
                    self.assertTrue(last["last"], where)
                    self.assertEqual(last["panel"], DAYS[-1], where)
                    self.assertGreaterEqual(last["left"], -1, f"{where}: {last}")
                    self.assertGreaterEqual(last["right"], -1, f"{where}: {last}")
                    # The strip moved: in Arabic its scrollLeft runs negative.
                    self.assertNotEqual(last["scrollLeft"], 0, where)
                    self.assertEqual(last["scrollLeft"] < 0, language == "ar", f"{where}: {last}")
                    after = page.evaluate(LAYOUT)
                    self.assertLessEqual(after["page"], 0, where)
                    self.assertEqual(after["spills"], [], where)
                    page.context.close()

    def test_the_strip_sticks_to_the_top_of_the_scroller_and_stays_on_top(self) -> None:
        for language in ("en", "ar"):
            for height in (844, 520):
                where = f"{language} {height}px high"
                page = self._page(language, 390, height=height)
                facts = page.evaluate(STICKY)
                self.assertGreater(facts["scrolled"], 100, f"{where}: {facts}")
                self.assertLess(abs(facts["offset"]), 1, f"{where}: not at the top: {facts}")
                self.assertTrue(facts["onTop"], f"{where}: {facts}")
                page.context.close()

    def test_touch_targets_are_44_px(self) -> None:
        for language in ("en", "ar"):
            page = self._page(language, 360)
            facts = page.evaluate(TARGETS)
            self.assertTrue(facts["coarse"], language)
            self.assertEqual(len(facts["tabs"]), len(DAYS), language)
            self.assertEqual(len(facts["locks"]), 2, language)
            for name, sizes in (("tabs", facts["tabs"]), ("locks", facts["locks"])):
                for width, height in sizes:
                    self.assertGreaterEqual(width, 44, f"{language} {name}: {sizes}")
                    self.assertGreaterEqual(height, 44, f"{language} {name}: {sizes}")
            self.assertGreaterEqual(len(facts["cards"]), 2, language)
            for _width, height in facts["cards"]:
                self.assertGreaterEqual(height, 44, f"{language} cards: {facts['cards']}")
            page.context.close()

    def test_the_agenda_reads_at_4_5_to_1_in_light_and_dark(self) -> None:
        for theme in ("light", "dark"):
            for language in ("en", "ar"):
                where = f"{language} {theme}"
                page = self._page(language, 390, theme=theme)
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

    def test_a_tap_opens_the_panel_at_once_as_a_sheet_and_closing_returns_to_details(self) -> None:
        for language in ("en", "ar"):
            for close_with in ("Escape", "Close"):
                where = f"{language} {close_with}"
                page = self._page(language, 390)
                self._tap_card(page, "MATH101")
                # No 500 ms wait for a second tap: it is there well before that.
                page.wait_for_function(
                    "() => !document.getElementById('examInspector').hidden", timeout=250
                )
                page.wait_for_function(
                    "() => document.getElementById('examInspector').getAnimations().length === 0"
                )
                sheet = page.evaluate(SHEET)
                self.assertTrue(sheet["shown"], where)
                self.assertLessEqual(sheet["left"], 1, f"{where}: {sheet}")
                self.assertGreaterEqual(sheet["right"], sheet["window"][0] - 1, f"{where}: {sheet}")
                self.assertTrue(sheet["onTop"], f"{where}: {sheet}")
                expect(page.locator("#examInspectorCode")).to_have_text("MATH101")
                self.assertEqual(page.evaluate(SELECTED), ["W1-Sun", "W1-Sun"], where)
                if close_with == "Escape":
                    page.keyboard.press("Escape")
                else:
                    page.locator("#examInspectorClose").click()
                expect(page.locator("#examInspector")).to_be_hidden()
                focused = page.evaluate(
                    """() => { const node = document.activeElement;
                      return [node.matches('[data-exam-details]'), node.closest('.et-course') && node.closest('.et-course').dataset.course]; }"""
                )
                self.assertEqual(
                    focused, [True, "MATH101"], f"{where}: focus did not return to Details"
                )
                page.context.close()

    def test_a_move_through_the_panel_shows_its_destination_day_above_the_tray(self) -> None:
        for language in ("en", "ar"):
            page = self._page(language, 390, height=640)
            # CS101 sits on W1-Mon: choose that day first.
            self._tab(page, "W1-Mon").click()
            self.assertEqual(page.evaluate(SELECTED), ["W1-Mon", "W1-Mon"], language)
            self._tap_card(page, "CS101")
            expect(page.locator("#examInspector")).to_be_visible()
            page.locator("#examInspectorMove").click()
            expect(page.locator("#examMoveDialog")).to_be_visible()
            page.locator("#examMoveDay").select_option("W2-Tue")
            page.locator("#examMovePeriod").select_option(P1)
            page.locator("#confirmExamMove").click()
            expect(page.locator("#examChangesTray")).to_be_visible()
            # The agenda follows the card to its day, in the period chosen.
            self.assertEqual(page.evaluate(SELECTED), ["W2-Tue", "W2-Tue"], language)
            self.assertEqual(page.evaluate(PLACE, "CS101"), ["W2-Tue", P1], language)
            expect(
                page.locator(
                    '#schedGrid .et-agenda-day:not([hidden]) .et-course[data-course="CS101"]'
                )
            ).to_be_visible()
            # At the page's end the day's last period is clear of the tray.
            end = page.evaluate(END)
            self.assertTrue(end["scrollable"], f"{language}: {end}")
            self.assertLessEqual(end["last"], end["tray"] + 0.5, f"{language}: {end}")
            page.context.close()

    def test_turning_the_phone_keeps_the_day(self) -> None:
        for language in ("en", "ar"):
            page = self._page(language, 390, height=844)
            # The agenda's day, chosen: the board it turns into opens there.
            self._tab(page, "W2-Wed").click()
            self.assertEqual(page.evaluate(SELECTED), ["W2-Wed", "W2-Wed"], language)
            # The page has seen the day in the window (it reads it from an observer).
            page.wait_for_function(
                "() => [..._boardCellsInView].some(cell => cell.dataset.day === 'W2-Wed')"
            )
            page.set_viewport_size({"width": 844, "height": 390})
            expect(page.locator("#schedGrid .et-week-grid").first).to_be_visible()
            self.assertEqual(page.locator("#schedGrid.et-agenda").count(), 0, language)
            self.assertEqual(page.locator("#schedGrid .et-agenda-days").count(), 0, language)
            page.wait_for_function(
                """() => { const head = document.querySelector('#schedGrid [data-board-day="W2-Wed"]');
                  const main = document.getElementById('main-content').getBoundingClientRect();
                  if (!head) return false; const box = head.getBoundingClientRect();
                  return box.bottom > main.top && box.top < main.bottom && box.right > 0 && box.left < innerWidth; }""",
                timeout=3000,
            )
            # The board scrolled to week 3 (and sideways, to its last day): turned
            # back, the agenda shows the first day then in the window, not the old one.
            page.evaluate(
                """() => { const grid = document.getElementById('schedGrid');
                  grid.scrollLeft = getComputedStyle(grid).direction === 'rtl' ? -grid.scrollWidth : grid.scrollWidth;
                  const head = document.querySelector('#schedGrid [data-board-day="W3-Thu"]');
                  head.scrollIntoView({ block: 'start', inline: 'nearest', behavior: 'instant' }); }"""
            )
            page.wait_for_function(
                """() => { const days = [...document.querySelectorAll('#schedGrid [data-day][data-period]')]
                    .filter(cell => _boardCellsInView.has(cell)).map(cell => cell.dataset.day);
                  return days.length > 0 && days.every(day => day.startsWith('W3-')); }"""
            )
            expected = page.evaluate(
                """() => [...document.querySelectorAll('#schedGrid [data-day][data-period]')]
                    .find(cell => _boardCellsInView.has(cell)).dataset.day"""
            )
            self.assertTrue(expected.startswith("W3-"), expected)
            page.set_viewport_size({"width": 390, "height": 844})
            expect(page.locator("#schedGrid.et-agenda")).to_have_count(1)
            self.assertEqual(page.evaluate(SELECTED), [expected, expected], language)
            self.assertEqual(page.locator("#schedGrid table").count(), 0, language)
            page.context.close()

    def test_a_mouse_at_560_px_shows_details_on_hover_and_cards_never_drag(self) -> None:
        for language in ("en", "ar"):
            page = self._page(language, 560, touch=False, height=800)
            self.assertTrue(
                page.evaluate("matchMedia('(hover: hover) and (pointer: fine)').matches")
            )
            self.assertEqual(page.locator("#schedGrid.et-agenda").count(), 1, language)
            cards = page.locator("#schedGrid .et-agenda-day:not([hidden]) .et-course")
            self.assertGreaterEqual(cards.count(), 2, language)
            for index in range(cards.count()):
                self.assertEqual(cards.nth(index).get_attribute("draggable"), "false", language)
            card = cards.first
            code = card.get_attribute("data-course")
            details = card.locator(".et-details-action")
            actions = card.locator(".et-course-card-actions")
            expect(actions).to_have_css("opacity", "0")
            card.hover()
            expect(actions).to_have_css("opacity", "1")
            box = details.bounding_box()
            self.assertEqual([round(box["width"]), round(box["height"])], [36, 36], language)
            # A click opens the panel; no wait for a double click.
            card.click(position={"x": 14, "y": 14})
            page.wait_for_function(
                "() => !document.getElementById('examInspector').hidden", timeout=250
            )
            expect(page.locator("#examInspectorCode")).to_have_text(code)
            page.context.close()

    def test_what_the_keyboard_reaches_in_the_day_stops_below_the_strip(self) -> None:
        # Scrolled into the day, its lock lies under the stuck strip. Shift+Tab
        # back to it brings it into view below the strip, not under it (WCAG
        # 2.4.11): a browser scrolls only what it finds out of view.
        for language in ("en", "ar"):
            # A short window (a phone with its keyboard up) lets the day scroll that far.
            page = self._page(language, 390, touch=False, height=480)
            before = page.evaluate(UNDER_THE_STRIP, {"selector": DAY_LOCK, "focusNext": True})
            # The lock starts under the strip, which is stuck at the window's top.
            self.assertLess(abs(before["stripTop"]), 1, f"{language}: {before}")
            self.assertLess(before["targetTop"], before["stripBottom"], f"{language}: {before}")
            page.keyboard.press("Shift+Tab")
            facts = page.evaluate(FOCUS_BELOW_STRIP)
            self.assertEqual(facts["what"].split()[0], "et-lock-toggle", f"{language}: {facts}")
            self.assertTrue(facts["inDay"], f"{language}: {facts}")
            self.assertGreaterEqual(facts["top"], facts["stripBottom"], f"{language}: {facts}")
            self.assertLessEqual(facts["bottom"], facts["window"], f"{language}: {facts}")
            self.assertTrue(facts["onTop"], f"{language}: {facts}")
            page.context.close()

    def test_a_taller_strip_still_has_the_keyboard_stop_below_it(self) -> None:
        # Larger text makes the strip taller (here, padding does): its height is
        # measured again, so what the keyboard brings into view clears it still.
        for language in ("en", "ar"):
            page = self._page(language, 390, touch=False, height=480)
            height = page.evaluate(
                "() => document.querySelector('#schedGrid .et-agenda-days').offsetHeight"
            )
            page.add_style_tag(
                content="main.exam-builder-page .et-agenda-days { padding-block-end: 64px; }"
            )
            page.evaluate(TWO_FRAMES)
            before = page.evaluate(UNDER_THE_STRIP, {"selector": DAY_LOCK, "focusNext": True})
            self.assertGreaterEqual(
                before["stripBottom"] - before["stripTop"], height + 40, f"{language}: {before}"
            )
            self.assertLess(before["targetTop"], before["stripBottom"], f"{language}: {before}")
            page.keyboard.press("Shift+Tab")
            facts = page.evaluate(FOCUS_BELOW_STRIP)
            self.assertEqual(facts["what"].split()[0], "et-lock-toggle", f"{language}: {facts}")
            self.assertGreaterEqual(facts["top"], facts["stripBottom"], f"{language}: {facts}")
            self.assertTrue(facts["onTop"], f"{language}: {facts}")
            page.context.close()

    def test_a_card_given_the_focus_comes_into_view_below_the_strip(self) -> None:
        # A card takes the focus from the page's script or from a screen reader,
        # never from Tab: brought into view by it, it stops below the strip too.
        card = "#schedGrid .et-agenda-day:not([hidden]) .et-course"
        for language in ("en", "ar"):
            # 400px tall: the compact Arabic scale (owner, 2026-12-09) left a 480px
            # page too short to scroll the first card under the strip
            page = self._page(language, 390, touch=False, height=400)
            code = page.evaluate(
                "selector => document.querySelector(selector).dataset.course", card
            )
            before = page.evaluate(UNDER_THE_STRIP, {"selector": card, "focusNext": False})
            self.assertLess(abs(before["stripTop"]), 1, f"{language}: {before}")
            self.assertLess(before["targetTop"], before["stripBottom"], f"{language}: {before}")
            page.evaluate("selector => document.querySelector(selector).focus()", card)
            facts = page.evaluate(FOCUS_BELOW_STRIP)
            self.assertEqual(facts["course"], code, f"{language}: {facts}")
            self.assertTrue(facts["inDay"], f"{language}: {facts}")
            self.assertGreaterEqual(facts["top"], facts["stripBottom"], f"{language}: {facts}")
            self.assertTrue(facts["onTop"], f"{language}: {facts}")
            page.context.close()

    def _not_placed(self, *codes: str) -> None:
        """Saves the run with `codes` among the exams the build could not place."""
        run = ExamTimetableRun.objects.get(pk=self.run_id)
        payload = saved_payload(run)
        slot = len(payload["slots"])
        for entry in payload["schedule"]:
            if entry["course_code"] in codes:
                entry.update(day="OVERFLOW", period=f"Extra-{slot}", slot_index=slot, rooms=[])
                slot += 1
        save_payload(run, payload)

    def test_what_the_keyboard_reaches_among_exams_not_placed_stops_below_the_strip(
        self,
    ) -> None:
        # Exams the build could not place wait after the day, where the strip
        # still sticks: Shift+Tab back to the first one's Details brings it in
        # below the strip. (Four of them leave the page room to scroll that far.)
        self._not_placed("IS201", "CS101", "PHYS103 (1)", "PHYS103 (2)")
        details = "#schedGrid .et-unplaced .et-course [data-exam-details]"
        for language in ("en", "ar"):
            page = self._page(language, 390, touch=False, height=480)
            before = page.evaluate(UNDER_THE_STRIP, {"selector": details, "focusNext": True})
            self.assertLess(abs(before["stripTop"]), 1, f"{language}: {before}")
            self.assertLess(before["targetTop"], before["stripBottom"], f"{language}: {before}")
            page.keyboard.press("Shift+Tab")
            facts = page.evaluate(FOCUS_BELOW_STRIP)
            self.assertEqual(facts["what"].split()[0], "et-details-action", f"{language}: {facts}")
            self.assertTrue(facts["notPlaced"], f"{language}: {facts}")
            self.assertGreaterEqual(facts["top"], facts["stripBottom"], f"{language}: {facts}")
            self.assertLessEqual(facts["bottom"], facts["window"], f"{language}: {facts}")
            self.assertTrue(facts["onTop"], f"{language}: {facts}")
            page.context.close()

    def test_find_shows_an_exam_of_another_day_and_gives_it_the_keyboard(self) -> None:
        # The day comes first: an exam in a hidden day cannot take the keyboard.
        for language in ("en", "ar"):
            page = self._page(language, 390)
            self.assertEqual(page.evaluate(SELECTED), ["W1-Sun", "W1-Sun"], language)
            identity = page.evaluate(
                "() => _currentResultData.schedule"
                ".find(entry => entry.course_code === 'PHYS103 (1)').course_identity"
            )
            page.evaluate("identity => findExamInTimetable(identity)", identity)
            self.assertEqual(page.evaluate(SELECTED), ["W2-Wed", "W2-Wed"], language)
            facts = page.evaluate(FOCUS_BELOW_STRIP)
            self.assertEqual(facts["course"], "PHYS103 (1)", f"{language}: {facts}")
            self.assertTrue(facts["inDay"], f"{language}: {facts}")
            self.assertGreaterEqual(facts["top"], facts["stripBottom"], f"{language}: {facts}")
            self.assertTrue(facts["onTop"], f"{language}: {facts}")
            page.context.close()

    def test_the_arrows_home_and_end_step_through_the_tabs_mirrored_in_arabic(self) -> None:
        for language in ("en", "ar"):
            page = self._page(language, 390)
            # From the middle, so no step wraps.
            self._tab(page, DAYS[5]).click()
            self._tab(page, DAYS[5]).focus()
            forward = "ArrowLeft" if language == "ar" else "ArrowRight"
            back = "ArrowRight" if language == "ar" else "ArrowLeft"
            page.keyboard.press(forward)
            self.assertEqual(page.evaluate(SELECTED), [DAYS[6], DAYS[6]], language)
            self.assertTrue(page.evaluate(TAB_IN_STRIP)["focused"], language)
            page.keyboard.press(forward)
            self.assertEqual(page.evaluate(SELECTED)[0], DAYS[7], language)
            page.keyboard.press(back)
            page.keyboard.press(back)
            self.assertEqual(page.evaluate(SELECTED)[0], DAYS[5], language)
            page.keyboard.press("End")
            end = page.evaluate(TAB_IN_STRIP)
            self.assertEqual(end["day"], DAYS[-1], language)
            self.assertTrue(end["focused"], language)
            self.assertGreaterEqual(end["left"], -1, f"{language}: {end}")
            self.assertGreaterEqual(end["right"], -1, f"{language}: {end}")
            self.assertEqual(page.evaluate(SELECTED), [DAYS[-1], DAYS[-1]], language)
            page.keyboard.press("Home")
            home = page.evaluate(TAB_IN_STRIP)
            self.assertEqual(home["day"], DAYS[0], language)
            self.assertGreaterEqual(home["left"], -1, f"{language}: {home}")
            self.assertGreaterEqual(home["right"], -1, f"{language}: {home}")
            self.assertEqual(page.evaluate(SELECTED), [DAYS[0], DAYS[0]], language)
            page.context.close()
