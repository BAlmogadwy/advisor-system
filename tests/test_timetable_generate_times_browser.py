"""The Generate dialog's class times in a real browser (owner, 2026-12-30: make the
window premium, and let me save my custom times and load them the next time).

The dialog's logic: tests/frontend/timetable-generate-times.test.cjs; the server's side:
tests/test_timetable_saved_times.py.

GT1 (English and Arabic, light and dark, 1440, 1366 and 390 px wide, the wide font):
choosing, the question before a delete, the editor and a refused time: every text can be
read (4.5:1, nothing under 11px), nothing is cut off or sticks out, the head and the
buttons stay in view, and no two blocks of the day picture cover each other.

GT2 (the keyboard alone, against the real server): new times are named, changed and saved;
after a reload they are in the list, and choosing them draws them.

GT4 (the mouse, a finger and the keyboard): "Avoid late classes" is off, a press on its name ticks
it, the line beside the button says so, and the next draft starts without it. What it means stands
behind the sign beside it.
"""

from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")

from django.contrib.staticfiles.testing import StaticLiveServerTestCase  # noqa: E402

from core.models import TimeSlotTemplate  # noqa: E402
from tests.info_sign_support import ask_the_sign  # noqa: E402
from tests.live_server_idle import live_server_paused  # noqa: E402
from tests.test_timetable_workspace_frame_browser import CONTRAST  # noqa: E402
from tests.timetable_workspace_browser_support import WorkspaceBrowserMixin  # noqa: E402

VIEWS = ((1440, 900), (1366, 650), (390, 780))
LONG = "Ramadan 08:30 start for the women of computer science"

CHOOSING = [
    ".gen-set-name",
    ".gen-set-meta",
    ".gen-link",
    ".gen-block",
    ".gen-hint",
    ".gen-wish > label",
    "#twGenSummary",
    "#twGenDayName",
    "#twGenerateDialog .ux-dialog-sub",
    "#twGenerateDialog .ux-choice-desc",
]
EDITING = [".gen-length", "#twGenLocked", "#twGenerateDialog .btn"]

FITS = r"""() => {
  const dialog = document.getElementById('twGenerateDialog'), bad = [];
  const box = el => el.getBoundingClientRect(), shown = el => el.getClientRects().length > 0;
  const name = el => `${el.localName}#${el.id}.${el.className} "${el.textContent.trim().slice(0, 24)}"`;
  const outer = box(dialog), body = dialog.querySelector('.ux-dialog-body');
  if (outer.left < 0 || outer.top < 0 || outer.right > innerWidth + 0.5 || outer.bottom > innerHeight + 0.5) bad.push('the dialog leaves the window');
  if (body.scrollWidth > body.clientWidth + 1) bad.push(`the body scrolls sideways by ${body.scrollWidth - body.clientWidth}px`);
  for (const el of dialog.querySelectorAll('*')) {
    if (!shown(el) || el.closest('.visually-hidden, svg')) continue;
    const r = box(el), css = getComputedStyle(el);
    if (r.width > 1 && (r.left < outer.left - 1 || r.right > outer.right + 1)) bad.push(`sticks out: ${name(el)}`);
    // (A name typed in its field may be longer than the field.)
    if (!el.matches('input') && css.overflowX !== 'visible' && el.scrollWidth > el.clientWidth + 1) bad.push(`cut off by ${el.scrollWidth - el.clientWidth}px: ${name(el)}`);
    if (el.matches('.gen-time') && el.scrollWidth > el.clientWidth + 1) bad.push(`the time does not fit: ${el.value}`);
    if (el.matches('.gen-block') && el.scrollHeight > el.clientHeight + 1) bad.push(`too low by ${el.scrollHeight - el.clientHeight}px for its times: ${name(el)}`);
    if ([...el.childNodes].some(one => one.nodeType === 3 && one.data.trim()) && parseFloat(css.fontSize) < 11) bad.push(`${css.fontSize}: ${name(el)}`);
  }
  for (const part of dialog.querySelectorAll('.ux-dialog-head, .ux-dialog-foot, #twGenAsk')) {
    if (shown(part) && (box(part).top < outer.top - 1 || box(part).bottom > outer.bottom + 1)) bad.push(`not in view: ${name(part)}`);
  }
  const blocks = [...dialog.querySelectorAll('.gen-block')].filter(shown);
  if (!blocks.length) bad.push('the day picture is empty');
  blocks.forEach((one, i) => blocks.slice(i + 1).forEach(other => {
    const a = box(one), b = box(other);
    if (a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1) bad.push(`covers ${name(other)}: ${name(one)}`);
  }));
  return bad;
}"""


def _times(*spans: str) -> list[dict]:
    return [{"label": one, "start": one[:5], "end": one[6:]} for one in spans]


class GenerateTimesBrowserTests(WorkspaceBrowserMixin, StaticLiveServerTestCase):
    maxDiff = None

    def setUp(self) -> None:
        super().setUp()
        # Lectures that meet (drawn side by side), a long name, and an Arabic one.
        for name, lectures, by in (
            (LONG, ("08:30-09:45", "09:00-10:15", "13:00-14:15"), "workspace-frame"),
            ("أوقات طلاب CS", ("09:00-10:15", "14:45-16:00"), "huda"),
        ):
            TimeSlotTemplate.objects.create(name=name, slots=_times(*lectures), created_by=by)
        # As a real timetable has them: four lab times at once.
        TimeSlotTemplate.objects.create(
            name="Registrar",
            slots=_times("08:30-09:45", "09:00-10:15", "09:15-10:30"),
            lab_slots=_times("08:30-10:10", "09:55-11:35", "10:15-11:55", "10:20-12:00"),
            created_by="huda",
        )

    def _dialog(self, *view, **more):
        page, sent, errors = self._load(*view, **more)
        page.click("#twNewMenu")
        page.click("#twGenerate")
        page.wait_for_function("document.querySelectorAll('.gen-set').length === 4")
        return page, sent, errors

    def _screens(self, language: str, theme: str) -> None:
        problems: dict[str, list] = {}
        for width, height in VIEWS:
            page, sent, errors = self._dialog(language, theme, width, height)

            def look(
                screen: str, texts: list[str], page=page, view=f"{language} {theme} {width}"
            ) -> None:
                found = page.evaluate(FITS) + page.evaluate(CONTRAST, texts)
                if found:
                    problems[f"{view} {screen}"] = found

            page.click(".gen-set:has-text('Registrar')")
            look("many at once", CHOOSING)
            starts = page.evaluate(
                "[...document.querySelectorAll('.gen-block[data-kind=lab] > span:first-child')]"
                ".filter(one => one.getClientRects().length).map(one => one.textContent)"
            )
            if starts != ["08:30", "09:55", "10:15", "10:20"]:
                problems[f"{language} {theme} {width} starts"] = starts
            page.click(".gen-set:first-child")
            look("choosing", CHOOSING)
            page.click(f".gen-set:has-text('{LONG}')")
            page.click("#twGenTimesDelete")
            look("delete?", [*CHOOSING, "#twGenAskText", "#twGenAsk .btn"])
            page.keyboard.press("Escape")
            page.click("#twGenTimesEdit")
            look("editor", EDITING)
            page.fill("#twGenLectures [data-gen-field='end']", "08:00")
            page.click("#twGenTimesSave")
            look("refused", [*EDITING, ".gen-row .ux-field-error"])
            if sent or errors:
                problems[f"{language} {theme} {width}"] = [*sent, *errors]
            page.context.close()
        self.assertEqual(problems, {})

    def test_gt1_english_light(self) -> None:
        self._screens("en", "light")

    def test_gt1_english_dark(self) -> None:
        self._screens("en", "dark")

    def test_gt1_arabic_light(self) -> None:
        self._screens("ar", "light")

    def test_gt1_arabic_dark(self) -> None:
        self._screens("ar", "dark")

    def test_gt3_escape_pressed_again_and_again_never_drops_what_was_typed(self) -> None:
        # A browser may close a dialog at a later Escape whatever the page says to `cancel`.
        page, sent, errors = self._dialog("en", "light", 1440, 900)
        page.click("#twGenTimesNew")
        page.fill("#twGenTimesName", "Mine")
        for turn in range(8):
            page.keyboard.press("Escape")
            self.assertEqual(
                page.evaluate(
                    "[document.getElementById('twGenerateDialog').open,"
                    " document.getElementById('twGenAsk').hidden]"
                ),
                [True, bool(turn % 2)],
                turn,
            )
        self.assertEqual(page.input_value("#twGenTimesName"), "Mine")
        self.assertEqual([sent, errors], [[], []])
        # A save that fails: the fields come back, and the keyboard to the one it was in.
        page.route("**/slot-templates/create/", lambda route: route.fulfill(status=500, body="{}"))
        page.focus("#twGenLabs [data-gen-field='end']")
        page.evaluate("window.wasIn = document.activeElement")
        page.keyboard.press("Enter")
        page.wait_for_selector("#twGenError", state="visible")
        self.assertTrue(page.evaluate("document.activeElement === window.wasIn"))
        # Nor while a save is on its way.
        held: list = []
        page.unroute("**/slot-templates/create/")
        page.route("**/slot-templates/create/", lambda route: held.append(route))
        page.keyboard.press("Enter")
        page.wait_for_function("document.getElementById('twGenEdit').inert")
        for _ in range(5):
            page.keyboard.press("Escape")
        self.assertTrue(page.evaluate("document.getElementById('twGenerateDialog').open"))
        held[0].fulfill(status=500, body="{}")
        page.wait_for_function("!document.getElementById('twGenEdit').inert")
        self.assertEqual(page.input_value("#twGenTimesName"), "Mine")

    def test_gt4_late_classes_are_avoided_by_a_tick_and_its_sign_says_what_that_means(self) -> None:
        problems: dict[str, list] = {}
        for language, theme, view, touch in (
            ("en", "light", VIEWS[0], False),
            ("ar", "dark", VIEWS[1], False),
            ("en", "dark", VIEWS[2], True),
            ("ar", "light", VIEWS[2], True),
        ):
            page, sent, errors = self._dialog(language, theme, *view, touch=touch)
            tick, name = page.locator("#twGenAvoidLate"), page.locator("#twGenAvoidLateName")
            summary, said = page.locator("#twGenSummary"), name.inner_text()
            self.assertFalse(tick.is_checked())
            self.assertNotIn(said, summary.inner_text())
            sign = page.locator("#twGenerateDialog .ux-info")
            sign.click()
            self.assertFalse(tick.is_checked(), "the sign is no part of the tick's name")
            name.click()
            self.assertTrue(tick.is_checked())
            self.assertIn(said, summary.inner_text())
            is_open = "document.getElementById('twGenerateDialog').open"
            if found := [*ask_the_sign(page, sign, tick, is_open), *sent, *errors]:
                problems[f"{language} {theme} {view[0]}"] = found
            page.click("#twNewMenu")
            page.click("#twGenerate")
            self.assertFalse(tick.is_checked(), "off for the next draft")
            page.context.close()
        self.assertEqual(problems, {})

    def test_gt2_times_saved_by_the_keyboard_are_there_the_next_time(self) -> None:
        page, sent, errors = self._dialog("ar", "light", 1440, 900)
        keys = page.keyboard
        page.focus("#twGenTimesNew")
        keys.press("Enter")
        page.wait_for_function("document.activeElement.id === 'twGenTimesName'")
        keys.type("أوقات الصباح")
        keys.press("Tab")
        # The first lecture's start, typed in Arabic digits; its end, by the arrows.
        keys.press("Control+A")
        keys.type("٨:٠٠")
        keys.press("Tab")
        for _ in range(12):
            keys.press("ArrowDown")
        keys.press("Enter")
        page.wait_for_selector("#twGenChoose", state="visible")
        page.wait_for_function("document.activeElement.name === 'twGenTimes'")
        self.assertEqual(len(sent), 1, sent)
        self.assertTrue(sent[0].endswith("/ops/tw/slot-templates/create/"), sent)

        with live_server_paused(self.server_thread):
            kept = TimeSlotTemplate.objects.get(name="أوقات الصباح")
            self.assertEqual((kept.slots[0]["start"], kept.slots[0]["end"]), ("08:00", "09:15"))
            self.assertEqual(kept.created_by, "workspace-frame")

        page.reload()
        page.wait_for_function("document.querySelectorAll('.tw-card').length === 4")
        page.click("#twNewMenu")
        page.click("#twGenerate")
        page.wait_for_function("document.querySelectorAll('.gen-set').length === 5")
        page.click(".gen-set:has-text('أوقات الصباح')")
        self.assertIn("أوقات الصباح", page.inner_text("#twGenSummary"))
        self.assertEqual(page.inner_text(".gen-block >> nth=0").split(), ["08:00", "09:15"])
        self.assertEqual([len(sent), errors], [1, []])
