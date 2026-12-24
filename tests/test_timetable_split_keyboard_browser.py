"""The split view from the keyboard, and what the timetable pages say when a
request fails, in a real browser.

The timetable of tests/test_timetable_split_groups_browser.py: pane A holds
Term 2 and shows one student group's week, pane B holds Term 8.

* Tab reaches a pane's timetable once, on its first class; the arrow keys follow
  the days as they are drawn, in both languages; Tab leaves it and Shift+Tab
  comes back to the same class. Chrome exposes the tables, with a name for each
  class.
* Whatever has the keyboard is seen: a solid ring, 3:1 from the cards and the
  pane, on a cell that is bright, in sight and under nothing, on every cell of
  the week while a class is selected, in both themes and on a short screen.
* A class moved from the keyboard sends the requests Chromium's own drag sends,
  and saves the same: a lecture, and a lab that takes the lab time of its row.
* L locks and Delete removes the class that has the keyboard; the keyboard stays
  on it, or at the time it left. A class that was only clicked has no ring, and
  the keys act on the one selected.
* The list of timetables answered with an error: the panes say so, and "Try
  again" loads it. After the end of the session both pages say so once, with a
  link that comes back to the page.
"""

from __future__ import annotations

import os

os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "1")

from unittest import mock
from urllib.parse import parse_qs, urlsplit

import pytest
from django.conf import settings
from django.contrib.staticfiles.testing import StaticLiveServerTestCase

from core.models import SectionPlacement
from tests.live_server_idle import live_server_paused
from tests.student_groups_support import GroupScenario
from tests.test_timetable_split_groups_browser import READY, _drop
from tests.test_timetable_workspace_groups_browser import ENGLISH, LABS, LECTURES
from tests.timetable_workspace_browser_support import WorkspaceBrowserMixin

pytest.importorskip("playwright.sync_api")

PANE = '.tws-pane[data-idx="0"]'

#: What has the keyboard: its name, its pane, its day and time, and whether the
#: browser draws its ring.
AT = r"""() => {
  const at = document.activeElement, box = at.getBoundingClientRect();
  return { name: (at.getAttribute('aria-label') || at.textContent).replace(/[\u2066-\u2069]/g, '').trim(), pane: at.closest('.tws-pane')?.dataset.idx,
           time: at.closest('.block-grid') ? `${at.dataset.day} ${at.dataset.start}` : '', stop: at.dataset.focusKey,
           x: box.left, ring: at.matches(':focus-visible') };
}"""

#: Why the cell that has the keyboard cannot be seen well, as short findings.
SEEN = r"""() => {
  const bad = [], at = document.activeElement, style = getComputedStyle(at), box = at.getBoundingClientRect();
  if (!at.matches('.cell')) return [`the keyboard is on ${at.tagName}`];
  const rgb = colour => colour.match(/[\d.]+/g).slice(0, 3).map(Number);
  const light = colour => rgb(colour).map(x => (x / 255 <= 0.03928 ? x / 255 / 12.92 : ((x / 255 + 0.055) / 1.055) ** 2.4))
    .reduce((sum, x, i) => sum + x * [0.2126, 0.7152, 0.0722][i], 0.05);
  const ratio = (one, two) => { const [a, b] = [one, two].map(light); return Math.max(a, b) / Math.min(a, b); };
  if (style.outlineStyle !== 'solid' || parseFloat(style.outlineWidth) < 2 || parseFloat(style.outlineOffset) > -2) bad.push('no ring inside the cell');
  // The ring's inner line, and what lies between the cells.
  const inner = /rgba?\([^)]*\)/.exec(style.boxShadow)?.[0];
  const probe = document.createElement('span');
  probe.style.color = 'var(--card)';
  at.closest('.tws-pane').append(probe);
  const card = getComputedStyle(probe).color;
  probe.remove();
  for (const [what, colour] of [['its inner line', inner], ['the pane', card]]) {
    if (!colour || ratio(style.outlineColor, colour) < 3) bad.push(`the ring on ${what}: ${colour && ratio(style.outlineColor, colour).toFixed(1)}`);
  }
  if (style.opacity !== '1') bad.push(`opacity ${style.opacity}`);
  const body = at.closest('.pane-body').getBoundingClientRect(), days = at.closest('.block-grid').querySelector('.pane-ruler').getBoundingClientRect();
  const tall = box.height > body.height - days.height;
  if (box.left < body.left - 1 || box.right > body.right + 1 || (!tall && (box.top < body.top - 1 || box.bottom > body.bottom + 1))) bad.push('out of sight');
  if (!tall && box.top < days.bottom - 1) bad.push('under the names of the days');
  const inside = y => document.elementFromPoint(box.left + box.width / 2, y);
  if (!tall && [box.top + 3, box.bottom - 3].some(y => !at.contains(inside(y)))) bad.push('under something');
  return bad.map(one => `${at.dataset.day} ${at.dataset.start}: ${one}`);
}"""

WORDS = {
    "en": {
        "failed": "The scenarios could not be loaded. The server answered with error 500. Try again.",
        "again": "Try again",
        "ended": "Your session has ended. Sign in again.",
        "sign in": "Sign in",
    },
    "ar": {
        "failed": "تعذّر تحميل السيناريوهات. ردّ الخادم بالخطأ 500. حاول مرة أخرى.",
        "again": "حاول مرة أخرى",
        "ended": "انتهت جلستك. سجّل الدخول من جديد.",
        "sign in": "تسجيل الدخول",
    },
}


class SplitKeyboardBrowserTests(WorkspaceBrowserMixin, StaticLiveServerTestCase):
    maxDiff = None

    def setUp(self) -> None:
        super().setUp()
        self.workspace_path = self.path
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
        SectionPlacement.objects.filter(term_section=self.cs112["S1"]).update(room="B12")
        self.path = f"/timetable-workspace/split/?scenario={fx.scenario.id}"

    def _open(self, language: str = "en", theme: str = "light", width: int = 1440, height=900):
        page, sent, errors = self._load(language, theme, width, height, ready=READY)
        # The saves, with what they send.
        page.saves = []
        page.on(
            "request",
            lambda r: (
                page.saves.append((r.url.rsplit("/ops/tw/", 1)[-1], r.post_data))
                if "/placements/" in r.url and r.method == "POST"
                else None
            ),
        )
        return page, sent, errors

    def _into_the_timetable(self, page) -> dict:
        page.locator(f"{PANE} .pane-hd button").last.focus()
        page.keyboard.press("Tab")
        return page.evaluate(AT)

    def _rest(self, page) -> None:
        """Every read an edit or a selection asked for is answered."""
        page.wait_for_load_state("networkidle")

    def _card(self, placement) -> str:
        return f'{PANE} .week-grid .cell[data-placement-id="{placement.id}"]'

    def test_tab_reaches_the_timetable_once_and_the_arrows_follow_the_days(self) -> None:
        first = {
            "en": "CS112 S1, Sunday 09:00–10:15, room B12",
            "ar": "CS112 S1، الأحد 09:00–10:15، قاعة B12",
        }
        for language in ("en", "ar"):
            page, sent, errors = self._open(language)
            at = self._into_the_timetable(page)
            self.assertEqual((at["name"], at["ring"]), (first[language], True))
            self.assertTrue(page.locator("#twsGridKeys").is_visible(), "the keys are named")
            page.keyboard.press("ArrowLeft" if language == "ar" else "ArrowRight")
            beside = page.evaluate(AT)
            self.assertEqual(beside["time"], "MON 09:00", language)
            self.assertEqual(beside["x"] < at["x"], language == "ar", "as the days are drawn")
            page.keyboard.press("ArrowDown")
            self.assertEqual(page.evaluate(AT)["time"], "MON 10:30")
            # One stop: Tab goes on to the lab times below, and back.
            page.keyboard.press("Tab")
            self.assertEqual(page.evaluate(AT)["time"], "", f"{language}: Tab leaves")
            page.keyboard.press("Shift+Tab")
            self.assertEqual(page.evaluate(AT)["time"], "MON 10:30", language)
            page.keyboard.press("Tab")
            page.keyboard.press("Enter")
            self.assertTrue(page.locator(f"{PANE} .week-labs .lab-grid").is_visible())
            page.keyboard.press("Tab")
            self.assertEqual(page.evaluate(AT)["pane"], "1", "on to the next pane")
            page.focus("#twsScenario")
            self.assertFalse(page.locator("#twsGridKeys").is_visible(), "gone with the keyboard")
            self.assertEqual((sent, errors), ([], []))
            page.context.close()

    def test_chrome_exposes_the_timetables_and_names_their_classes(self) -> None:
        page, sent, errors = self._open()
        cdp = page.context.new_cdp_session(page)
        cdp.send("Accessibility.enable")
        nodes = [
            (node.get("role", {}).get("value", ""), str(node.get("name", {}).get("value", "")))
            for node in cdp.send("Accessibility.getFullAXTree")["nodes"]
            if not node.get("ignored")
        ]
        self.assertEqual(
            [name for role, name in nodes if role == "grid"],
            ["Term 2 · AI2 2-1 · Week", "Term 8 · AI2 · Lectures"],
        )
        for role, name in (
            ("gridcell", "CS112 S1, Sunday 09:00–10:15, room B12"),
            ("gridcell", "Thursday 09:00–10:15, free"),
            ("button", "ENG102 S1, Monday 13:00–16:00, No room required"),
            ("gridcell", "AI201 S1, Sunday 16:00–17:15, on Term 8"),
        ):
            self.assertIn((role, name), nodes)
        self.assertEqual((sent, errors), ([], []))

    def test_what_has_the_keyboard_is_seen_on_every_cell(self) -> None:
        problems: dict[str, list] = {}
        for language, theme, width, height in (
            ("en", "light", 1440, 900),
            ("en", "dark", 1440, 900),
            ("ar", "light", 1366, 650),
            ("ar", "dark", 1366, 650),
        ):
            page, _sent, errors = self._open(language, theme, width, height)
            page.evaluate(
                "document.querySelector('.tws-pane .cell.filled').classList.add('locked')"
            )
            self._into_the_timetable(page)
            found = page.evaluate(SEEN)
            page.keyboard.press("Enter")
            self._rest(page)
            on = "ArrowLeft" if language == "ar" else "ArrowRight"
            back = "ArrowRight" if language == "ar" else "ArrowLeft"
            # Every class and every time of the week.
            left = set(
                page.evaluate(
                    f"[...document.querySelectorAll('{PANE} .week-grid .cell')].map(cell => cell.dataset.focusKey)"
                )
            )
            # There and back, row by row, then up again.
            for row in range(8):
                for _ in range(7):
                    found += page.evaluate(SEEN)
                    left.discard(page.evaluate(AT)["stop"])
                    page.keyboard.press(on if row % 2 == 0 else back)
                page.keyboard.press("ArrowDown")
            for _ in range(8):
                page.keyboard.press("ArrowUp")
                found += page.evaluate(SEEN)
            found += [f"{stop} was not reached" for stop in sorted(left)]
            if found or errors:
                problems[f"{language} {theme} {width}x{height}"] = [*found, *errors]
            page.context.close()
        self.assertEqual(problems, {})

    def test_a_class_moved_from_the_keyboard_sends_what_a_drag_sends(self) -> None:
        lecture = SectionPlacement.objects.get(term_section=self.cs112["S1"], day="SUN")
        lab = SectionPlacement.objects.get(term_section=self.gs104["S1"])
        before = list(SectionPlacement.objects.values("id", "day", "start_time", "end_time"))

        def saved(placement):
            with live_server_paused(self.server_thread):
                placement.refresh_from_db()
                state = (placement.day, f"{placement.start_time}"[:5], f"{placement.end_time}"[:5])
                for row in before:
                    SectionPlacement.objects.filter(id=row["id"]).update(**row)
            return state

        moves = (
            # To another day, and down one row; the lab's row of 16:00 is its lab time 16:30.
            ("en", lecture, ("WED", "10:30"), ["ArrowRight"] * 3 + ["ArrowDown"], "10:30 11:45"),
            ("ar", lab, ("THU", "16:00"), ["ArrowDown"] + ["ArrowLeft"] * 2, "16:30 18:10"),
        )
        for language, placement, (day, row), arrows, time in moves:
            moved = "([css, day]) => document.querySelector(css)?.dataset.day === day"
            page, _sent, errors = self._open(language, height=1300)
            target = page.locator(
                f'{PANE} .week-grid .cell[data-day="{day}"][data-start="{row}"]'
            ).first
            _drop(page, page.locator(self._card(placement)), target, row)
            page.wait_for_function(moved, arg=[self._card(placement), day])
            self._rest(page)
            dragged = (page.saves, saved(placement), errors)
            page.context.close()

            page, _sent, errors = self._open(language, height=1300)
            self._into_the_timetable(page)
            page.evaluate("css => document.querySelector(css).focus()", self._card(placement))
            for key in ["Enter", "Enter", *arrows]:
                page.keyboard.press(key)
            self.assertEqual(page.evaluate(AT)["time"], f"{day} {row}", language)
            page.keyboard.press("Enter")
            page.wait_for_function(moved, arg=[self._card(placement), day])
            self._rest(page)
            at = page.evaluate(AT)
            self.assertEqual((at["time"], at["ring"]), (f"{day} {row}", True))
            self.assertIn(placement.term_section.course_code, at["name"])
            typed = (page.saves, saved(placement), errors)
            page.context.close()

            self.assertEqual(typed, dragged, language)
            start, end = time.split()
            self.assertEqual(typed[1:], ((day, start, end), []))
            self.assertEqual(typed[0][0][0], f"placements/{placement.id}/move/")

    def test_the_keys_act_on_the_class_that_has_the_keyboard(self) -> None:
        first, second = SectionPlacement.objects.filter(term_section=self.cs112["S1"]).order_by(
            "id"
        )
        page, _sent, errors = self._open()
        page.on("dialog", lambda dialog: dialog.accept())

        def locked() -> list[bool]:
            self._rest(page)
            with live_server_paused(self.server_thread):
                return [
                    SectionPlacement.objects.get(id=one.id).is_locked for one in (first, second)
                ]

        # Clicked: no ring, and the keys act on the class selected.
        page.locator(self._card(second)).click()
        self.assertEqual(
            (page.evaluate(AT)["ring"], page.locator("#twsGridKeys").is_visible()), (False, False)
        )
        page.locator(f"{PANE} .week-grid .away").first.click()
        page.keyboard.press("l")
        page.wait_for_selector(f"{self._card(second)}.locked")
        self.assertEqual(locked(), [False, True])
        # Reached by the keyboard: the keys act on it, not on the one selected.
        self._into_the_timetable(page)
        page.evaluate("css => document.querySelector(css).focus()", self._card(first))
        page.keyboard.press("l")
        page.wait_for_selector(f"{self._card(first)}.locked")
        self.assertEqual(locked(), [True, True])
        at = page.evaluate(AT)
        self.assertEqual(
            (at["name"], at["ring"]), ("CS112 S1, Sunday 09:00–10:15, room B12, locked", True)
        )
        page.keyboard.press("l")
        page.wait_for_selector(f"{self._card(first)}:not(.locked)")
        self.assertEqual(locked(), [False, True])
        page.keyboard.press("Delete")
        page.wait_for_selector(self._card(first), state="detached")
        self._rest(page)
        at = page.evaluate(AT)
        self.assertEqual((at["name"], at["ring"]), ("Sunday 09:00–10:15, free", True))
        with live_server_paused(self.server_thread):
            self.assertFalse(SectionPlacement.objects.filter(id=first.id).exists())
        self.assertEqual(errors, [])

    def test_a_list_of_timetables_that_failed_is_said_and_asked_for_again(self) -> None:
        for language in ("en", "ar"):
            with mock.patch(
                "core.timetable_workspace_views._scenario_to_dict", side_effect=RuntimeError
            ):
                page, sent, errors = self._load(
                    language,
                    "light",
                    1440,
                    900,
                    ready="document.querySelector('.tws-pane .empty-pane button')",
                )
            panes = page.locator(".tws-pane:not([hidden]) .empty-pane")
            self.assertEqual(
                [" ".join(text.split()) for text in panes.all_inner_texts()],
                [f"{WORDS[language]['failed']} {WORDS[language]['again']}"] * 4,
            )
            # (Four panes fail as one: a screen reader hears it once.)
            self.assertEqual(page.locator(".tws-pane [role=alert]").count(), 1)
            panes.locator("button").first.focus()
            page.keyboard.press("Enter")
            page.wait_for_function(READY)
            self.assertEqual(page.evaluate(AT)["pane"], "0", "the keyboard stays in the pane")
            self.assertEqual((sent, errors), ([], []))
            page.context.close()

    def test_after_the_session_ended_both_pages_say_so_and_lead_back(self) -> None:
        split, workspace = self.path, self.workspace_path
        for language in ("en", "ar"):
            # What the user does next: opens a term again, or locks a class.
            for path, ready, target, key in (
                (split, READY, f"{PANE} .cell.filled", "l"),
                (workspace, "", "#twBoardTabs button", "Enter"),
            ):
                self.path = path
                page, _sent, errors = self._load(language, "light", 1440, 900, ready=ready)
                page.wait_for_load_state("networkidle")
                page.context.clear_cookies()
                page.keyboard.press("Tab")
                page.evaluate("css => document.querySelector(css).focus()", target)
                page.keyboard.press(key)
                notice = page.locator("#twSessionEnded")
                notice.wait_for()
                page.wait_for_load_state("networkidle")
                self.assertEqual(notice.count(), 1, path)
                self.assertEqual(
                    notice.locator(".ux-toast-title").inner_text(), WORDS[language]["ended"]
                )
                self.assertEqual(notice.get_attribute("role"), "alert")
                link = notice.locator("a")
                self.assertEqual(link.inner_text(), WORDS[language]["sign in"])
                # Once: no number, no words about JSON, nor the same words again.
                said = page.locator("#toast-container .ux-toast-title").all_inner_texts()
                self.assertEqual(said, [WORDS[language]["ended"]], path)
                here = page.evaluate("location.pathname + location.search")
                self.assertTrue(here.startswith(path), here)
                link.click()
                page.wait_for_url("**/login/**")
                self.assertEqual(parse_qs(urlsplit(page.url).query)["next"], [here])
                # Signed in again, the way on is the page.
                page.context.add_cookies(
                    [
                        {
                            "name": settings.SESSION_COOKIE_NAME,
                            "value": self.session,
                            "url": self.live_server_url,
                        }
                    ]
                )
                page.reload()
                self.assertEqual(page.url, f"{self.live_server_url}{here}")
                self.assertEqual(errors, [])
                page.context.close()
