"""Locked days and periods on the exam page in Chromium, against the real endpoints.

The jsdom suite (tests/frontend/exam-locks.test.cjs) covers every state with fake
answers. This lays out what locks add - a lock on every day and period, the
hatching of what is locked, the line that counts it and the setup's list - at
1440px and at phone width (390px), in English and in Arabic, light and dark, in
the design's font and in a wide one (Verdana), and in forced colours (High
Contrast), so a layout that only fits one machine's fonts fails anywhere. It then
works the locks with the keyboard alone and saves them through the real Check and
Save. Nothing leaves the machine (tests/browser_isolation.py).
"""

from __future__ import annotations

import json

from django.contrib.auth import get_user_model
from django.test import Client, override_settings
from django.urls import reverse

from core import models
from tests import exam_linked_parity_corpus as corpus
from tests.exam_page_browser_case import ExamPageBrowserCase, expect

DAYS = corpus.POPULATION_DAYS
PERIODS = corpus.POPULATION_PERIODS
SCOPE = {"programs": ["AI", "CS"], "sections": ["F", "M"]}
LOCKS = [{"day": "Sun"}, {"day": "Tue", "period": PERIODS[1]}]

ARABIC_DAYS = {"Sun": "الأحد", "Mon": "الاثنين", "Tue": "الثلاثاء", "Wed": "الأربعاء"}

# Every lock inside its own cell, big enough to hit (24px, WCAG 2.5.8; 44px on
# the phone's agenda), a pressed one clear of the exams, and how far the page
# scrolls sideways.
LAYOUT = """() => {
  const grid = document.getElementById('schedGrid');
  const box = node => node.getBoundingClientRect();
  const inside = (inner, outer) => { const a = box(inner), b = box(outer);
    return a.left >= b.left - 1 && a.right <= b.right + 1 && a.top >= b.top - 1 && a.bottom <= b.bottom + 1; };
  // The phone's day agenda draws one day at a time: what is not shown has no
  // box, so only what is shown is measured (a day at a time, see _layout).
  const agenda = grid.classList.contains('et-agenda');
  const shown = node => !agenda || box(node).width > 0;
  const cellOf = node => node.closest('td, th, .et-agenda-period, .et-agenda-head');
  const toggles = [...grid.querySelectorAll('.et-lock-toggle')];
  const seen = toggles.filter(shown);
  return {
    toggles: toggles.length,
    seen: seen.length,
    outside: seen.filter(toggle => !inside(toggle, cellOf(toggle))).map(toggle => toggle.getAttribute('aria-label')),
    small: seen.filter(toggle => Math.min(box(toggle).width, box(toggle).height) < (agenda ? 44 : 24) - 0.5).map(toggle => toggle.getAttribute('aria-label')),
    onCards: seen.filter(toggle => toggle.getAttribute('aria-pressed') === 'true' && [...cellOf(toggle).querySelectorAll('.et-course')].some(card => {
      const a = box(toggle), b = box(card); return Math.min(a.right, b.right) - Math.max(a.left, b.left) > 0.5 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 0.5; }))
      .map(toggle => toggle.getAttribute('aria-label')),
    said: [...grid.querySelectorAll('.et-lock-badge')].map(badge => badge.textContent),
    locked: grid.querySelectorAll('td[data-locked="true"], .et-agenda-period[data-locked="true"]').length,
    page: document.documentElement.scrollWidth - window.innerWidth,
  };
}"""
# The words of what is locked and the pressed locks, each with the contrast it
# needs (4.5 for words, 3 for a sign) and the one it has against the surface.
CONTRAST = """() => {
  const rgb = value => (value.match(/[\\d.]+/g) || []).map(Number);
  const channel = c => { c /= 255; return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4; };
  const luminance = ([r, g, b]) => 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b);
  const backdrop = node => {
    for (let at = node; at; at = at.parentElement) {
      const c = rgb(getComputedStyle(at).backgroundColor);
      if (c.length === 3 || c[3] === 1) return c;
    }
    return [255, 255, 255];
  };
  return [...document.querySelectorAll('#schedGrid .et-lock-toggle[aria-pressed="true"], #lockBar, #examLockLine:not([hidden])')].map(node => {
    const a = luminance(rgb(getComputedStyle(node).color)), b = luminance(backdrop(node));
    return [node.id || node.className, node.id ? 4.5 : 3, (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05)];
  });
}"""
# Everything in a section that spills out of it, and every left-to-right label broken over two lines.
FITS = """(id) => {
  const element = document.getElementById(id);
  const box = element.getBoundingClientRect();
  const shown = node => { const r = node.getBoundingClientRect(); return r.width > 1 && r.height > 1; };
  return {
    outside: [...element.querySelectorAll('*')].filter(shown).filter(node => {
      const r = node.getBoundingClientRect(); return r.left < box.left - 1 || r.right > box.right + 1; })
      .map(node => node.id || node.className || node.tagName),
    broken: [...element.querySelectorAll('bdi[dir=ltr]')].filter(shown).filter(node => {
      const range = document.createRange(); range.selectNodeContents(node); return range.getClientRects().length > 1; })
      .map(node => node.textContent),
  };
}"""
# The refusal alert on screen, and its Close button not under anything (the
# page's back-to-top button sits in the same corner on a phone).
REFUSAL_SEEN = """() => {
  const alert = document.getElementById('examLockRefusal');
  const r = alert.getBoundingClientRect();
  const close = document.getElementById('examLockRefusalClose').getBoundingClientRect();
  const hit = document.elementFromPoint(close.left + close.width / 2, close.top + close.height / 2);
  return {
    shown: !alert.hidden && r.height > 0,
    inView: r.bottom > 0 && r.top < innerHeight && r.left >= 0 && r.right <= innerWidth,
    closeFree: Boolean(hit && hit.closest('#examLockRefusalClose')),
  };
}"""
# Where a card is on the board: [day, period].
PLACE = """code => {
  const card = [...document.querySelectorAll('#schedGrid .et-course')].find(item => item.dataset.course === code);
  const cell = card.closest('td, .et-agenda-period');
  return [cell.dataset.day, cell.dataset.period];
}"""
# Resolves once the page has stopped moving for ten frames: the editor scrolls
# itself into view after a load, and a drag measured before that lands elsewhere.
SETTLED = """async () => {
  const at = () => JSON.stringify([scrollX, scrollY, document.documentElement.scrollHeight]);
  let last = at();
  for (let still = 0; still < 10;) {
    await new Promise(resolve => requestAnimationFrame(resolve));
    const now = at();
    still = now === last ? still + 1 : 0;
    last = now;
  }
  return true;
}"""
# Words the page wraps in left-to-right isolates inside Arabic, without them.
ISOLATES = {code: None for code in range(0x2066, 0x206A)}


def _plain(text: str | None) -> str:
    return (text or "").translate(ISOLATES).strip()


@override_settings(EXAM_JOBS_ENABLED=False)
class ExamLocksBrowserTests(ExamPageBrowserCase):
    label = "Locks browser"

    def populate(self) -> None:
        corpus.create_population(models)

    def saved_run(self) -> int:
        """The open run; `locked_run` is the same board with LOCKS, saved as the page saves it."""
        client = Client()
        client.force_login(get_user_model().objects.create_superuser(username="locks-admin"))
        self.client_ = client
        built = self._post(
            "exam_timetable_build",
            {
                "label": self.label,
                "days": DAYS,
                "periods": PERIODS,
                "max_per_day": 2,
                **SCOPE,
                "assign_rooms": True,
                "pinned": [],
                "seed": 7,
            },
        )
        self.open_run = built["run_id"]
        # Save changes rewrites the run it was made on, so the locks are saved
        # on a copy of it: the open run stays unlocked.
        response = client.post(
            reverse("exam_timetable_copy", args=[built["run_id"]]),
            {},
            content_type="application/json",
        )
        assert response.status_code == 201, response.content
        copied = response.json()
        # The same board with a day and a period locked, saved as the page saves it.
        loaded = {
            "label": self.label,
            "days": DAYS,
            "periods": PERIODS,
            "max_per_day": 2,
            **SCOPE,
            "previous_run_id": copied["run_id"],
            "run_revision": copied["run_revision"],
            "base_schedule": built["schedule"],
            "pinned": [],
            "exam_locks": LOCKS,
        }
        checked = self._post("exam_timetable_draft_impact", loaded)
        saved = self._post(
            "exam_timetable_build",
            {
                **loaded,
                "mode": "save_loaded_changes",
                "expected_input_fingerprint": checked["input_fingerprint"],
            },
        )
        assert saved["exam_locks"] == LOCKS, saved.get("exam_locks")
        assert saved["run_id"] == copied["run_id"] != self.open_run
        self.locked_run = saved["run_id"]
        return self.open_run

    def _post(self, url: str, payload: dict) -> dict:
        response = self.client_.post(reverse(url), payload, content_type="application/json")
        assert response.status_code == 200, response.content
        return response.json()

    def _page(self, language: str, width: int, run: int, *, forced=False, **look):
        self.run_id = run
        page = self.open_page(language, width, **look)
        if forced:
            page.emulate_media(forced_colors="active")
        # At 600 px and less the board is the phone's day agenda (no .et-grid).
        expect(
            page.locator("#schedGrid.et-agenda" if width <= 600 else "#schedGrid .et-grid")
        ).to_be_visible()
        return page

    def _layout(self, page) -> dict:
        """LAYOUT of the board; of the agenda, merged over each day's tab in turn."""
        if not page.evaluate(
            "document.getElementById('schedGrid').classList.contains('et-agenda')"
        ):
            return page.evaluate(LAYOUT)
        merged = None
        for tab in page.locator("#schedGrid [data-agenda-day]").all():
            tab.click()
            facts = page.evaluate(LAYOUT)
            if merged is None:
                merged = facts
                continue
            merged["seen"] += facts["seen"]
            for key in ("outside", "small", "onCards"):
                merged[key] += facts[key]
            merged["page"] = max(merged["page"], facts["page"])
        # Back on the first day, where the locked Sunday is.
        page.locator("#schedGrid [data-agenda-day]").first.click()
        return merged

    def _assert_layout(self, language: str, width: int, **options) -> None:
        where = f"{language} {width}px {options}"
        page = self._page(language, width, self.locked_run, **options)
        facts = self._layout(page)
        # A toggle for every day and every period cell (4 days x 2 periods), and
        # one per period column in the header (the agenda has no columns), each
        # inside its own cell.
        columns = 0 if width <= 600 else len(PERIODS)
        self.assertEqual(facts["toggles"], len(DAYS) * (len(PERIODS) + 1) + columns, where)
        # Every toggle was measured (the agenda: on the day its tab shows).
        self.assertEqual(facts["seen"], facts["toggles"], where)
        self.assertEqual(facts["outside"], [], where)
        self.assertEqual(facts["small"], [], where)
        self.assertEqual(facts["onCards"], [], where)
        self.assertEqual(facts["locked"], len(PERIODS) + 1, where)
        self.assertEqual(
            facts["said"],
            ["مقفل" if language == "ar" else "Locked"] * facts["locked"],
            where,
        )
        self.assertLessEqual(facts["page"], 0, f"{where}: the page scrolls sideways")
        if not options.get("forced"):
            for name, least, ratio in page.evaluate(CONTRAST):
                self.assertGreaterEqual(ratio, least, f"{where}: {name}")
        if options.get("forced"):
            # High Contrast drops tints: a locked cell is framed instead, and a
            # pressed toggle takes the system highlight.
            style = page.evaluate("""() => {
              const cell = document.querySelector('#schedGrid td.et-locked, #schedGrid .et-agenda-day:not([hidden]) .et-agenda-period.et-locked');
              const pressed = document.querySelector('#schedGrid .et-lock-toggle[aria-pressed="true"]:not([hidden] *)');
              const c = getComputedStyle(cell), p = getComputedStyle(pressed);
              return { outline: c.outlineStyle, width: c.outlineWidth, adjust: p.forcedColorAdjust, background: p.backgroundColor };
            }""")
            self.assertEqual(style["outline"], "dashed", where)
            self.assertEqual(style["width"], "2px", where)
            self.assertEqual(style["adjust"], "none", where)
            self.assertNotEqual(style["background"], "rgba(0, 0, 0, 0)", where)
        # The line that counts the locks and the setup's list fit, and never break a day or period.
        page.locator("#lockBar").scroll_into_view_if_needed()
        for section in ("lockBar", "examLockEditor"):
            if section == "examLockEditor":
                page.locator("#examSetupTab").click()
                page.locator("#examLockEditor").scroll_into_view_if_needed()
                expect(page.locator("#examLockRows li")).to_have_count(2)
            fits = page.evaluate(FITS, section)
            self.assertEqual(fits["outside"], [], f"{where}: {section} spills")
            self.assertEqual(fits["broken"], [], f"{where}: {section} breaks a label")

    def test_locks_fit_a_laptop_in_english_and_arabic_light_and_dark(self) -> None:
        for language in ("en", "ar"):
            for theme in ("light", "dark"):
                self._assert_layout(language, 1440, theme=theme)

    def test_locks_fit_a_phone_in_english_and_arabic_light_and_dark(self) -> None:
        for language in ("en", "ar"):
            for theme in ("light", "dark"):
                self._assert_layout(language, 390, theme=theme)

    def test_locks_fit_in_a_wide_font_and_in_forced_colours(self) -> None:
        for language in ("en", "ar"):
            for width in (1440, 390):
                self._assert_layout(language, width, wide_font=True)
        self._assert_layout("en", 1440, forced=True)
        self._assert_layout("ar", 390, forced=True)

    def test_a_locked_column_header_looks_locked_like_its_cells(self) -> None:
        # Its header is hatched, and in High Contrast framed, as a locked cell is.
        look = """(period) => {
          const header = [...document.querySelectorAll('#schedGrid thead th')].find(th => th.textContent.includes(period));
          const c = getComputedStyle(header);
          return { locked: header.classList.contains('et-locked'), stripes: c.backgroundImage, outline: c.outlineStyle };
        }"""
        for forced in (False, True):
            page = self._page("en", 1440, self.open_run, forced=forced)
            page.locator(f'[data-lock-column="{PERIODS[0]}"]').click()
            expect(page.locator(f'[data-lock-column="{PERIODS[0]}"]')).to_have_attribute(
                "aria-pressed", "true"
            )
            header = page.evaluate(look, PERIODS[0])
            self.assertTrue(header["locked"], forced)
            if forced:
                self.assertEqual(header["outline"], "dashed")
            else:
                self.assertIn("repeating-linear-gradient", header["stripes"])
            other = page.evaluate(look, PERIODS[1])
            self.assertFalse(other["locked"])
            self.assertEqual(other["stripes"], "none")

    def test_locks_work_from_the_keyboard_and_save_through_check_and_save(self) -> None:
        page = self._page("en", 1440, self.open_run)
        # The grid region, then Tab: the header's column locks come first, one per
        # period, each with a visible ring; then Sun's day lock.
        page.locator("#schedGrid").focus()
        state = "() => [document.activeElement.getAttribute('aria-label'), document.activeElement.getAttribute('aria-pressed'), getComputedStyle(document.activeElement).outlineStyle]"
        for period in PERIODS:
            page.keyboard.press("Tab")
            self.assertEqual(
                page.evaluate(state), [f"Lock period {period} on every day", "false", "solid"]
            )
        page.keyboard.press("Tab")
        focused = page.evaluate(state)
        self.assertEqual(focused, ["Lock the day: Sun", "false", "solid"])
        page.keyboard.press("Space")
        # Drawn again, the toggle keeps the keyboard, pressed now.
        now = "() => [document.activeElement.getAttribute('aria-label'), document.activeElement.getAttribute('aria-pressed')]"
        self.assertEqual(page.evaluate(now), ["Lock the day: Sun", "true"])
        expect(page.locator("#examLockLine")).to_have_text(
            "1 lock change not saved. Check changes, then Save changes."
        )
        page.keyboard.press("Tab")
        first = f"Lock the period: Sun {PERIODS[0][:5]}"
        self.assertEqual(page.evaluate(now)[0], first)
        # A period of a locked day: Enter unlocks just that period.
        page.keyboard.press("Enter")
        self.assertEqual(page.evaluate(now), [first, "false"])
        expect(page.locator('[data-lock-day="Sun"]:not([data-lock-period])')).to_have_attribute(
            "aria-pressed", "false"
        )
        expect(
            page.locator(f'[data-lock-day="Sun"][data-lock-period="{PERIODS[1]}"]')
        ).to_have_attribute("aria-pressed", "true")
        # Check, then Save, by keyboard; the saved run holds the lock.
        page.locator("#checkDraftBtn").focus()
        page.keyboard.press("Enter")
        expect(page.locator("#examCheckStatus")).to_contain_text("Checked")
        page.locator("#saveLoadedBtn").focus()
        page.keyboard.press("Enter")
        expect(page.locator("#examLockLine")).to_be_hidden()
        expect(page.locator("#saveLoadedBtn")).to_be_disabled()
        # Saved in place: the run that was open now holds the lock.
        run = models.ExamTimetableRun.objects.get(pk=self.open_run)
        self.assertEqual(run.revision, 1)
        self.assertEqual(
            json.loads(run.result_json)["exam_locks"], [{"day": "Sun", "period": PERIODS[1]}]
        )
        page.goto(f"{self.live_server_url}/exam-timetable/?run={run.pk}")
        expect(
            page.locator(f'[data-lock-day="Sun"][data-lock-period="{PERIODS[1]}"]')
        ).to_have_attribute("aria-pressed", "true")
        expect(
            page.locator(f'[data-lock-day="Sun"][data-lock-period="{PERIODS[0]}"]')
        ).to_have_attribute("aria-pressed", "false")

    def test_a_drag_onto_a_locked_cell_is_refused_there_in_words(self) -> None:
        # A browser fires no drop on a cell that refused the drag: the page says
        # why when the drag ends over it, in the page's language.
        for language in ("en", "ar"):
            page = self._page(language, 1440, self.locked_run)
            source = page.locator(
                '#schedGrid td[data-day]:not([data-locked="true"]) .et-course[draggable="true"]'
            ).first
            code = source.get_attribute("data-course")
            home = page.evaluate(PLACE, code)
            source.scroll_into_view_if_needed()
            page.evaluate(SETTLED)
            source.drag_to(
                page.locator(f'#schedGrid td[data-day="Sun"][data-period="{PERIODS[1]}"]')
            )
            self.assertEqual(page.evaluate(PLACE, code), home, language)
            expect(page.locator("#examLockRefusal")).to_be_visible()
            self.assertEqual(
                _plain(page.locator("#examLockRefusalText").text_content()),
                f"{ARABIC_DAYS['Sun']} {PERIODS[1][:5]} مقفلة. ألغِ قفلها أولاً."
                if language == "ar"
                else f"Sun {PERIODS[1][:5]} is locked. Unlock it first.",
            )
            seen = page.evaluate(REFUSAL_SEEN)
            self.assertEqual(seen, {"shown": True, "inView": True, "closeFree": True}, language)

    def test_a_refusal_is_said_in_view_wherever_on_the_board_it_happened(self) -> None:
        # A short window, which the board is taller than: far up and far down on it.
        # (601 px is the board's narrowest; the phone agenda has its own test below.)
        for language, width, wide_font in (("en", 1440, False), ("ar", 601, True)):
            page = self._page(language, width, self.locked_run, height=380, wide_font=wide_font)
            self.assertGreater(
                page.evaluate(
                    "() => { const main = document.getElementById('main-content'); return main.scrollHeight - main.clientHeight; }"
                ),
                60,
                f"{language} {width}px: the page scrolls, so the checks below mean something",
            )
            for day in (DAYS[-1], DAYS[1]):
                where = f"{language} {width}px {day}"
                said = ARABIC_DAYS[day] if language == "ar" else day
                code = page.locator(
                    f'#schedGrid td[data-day]:not([data-day="{day}"]):not([data-locked="true"]) '
                    '.et-course[draggable="true"]'
                ).first.get_attribute("data-course")
                # An exam moved there, a cell no longer matches the saved run:
                # its lock is refused, and the reason is on screen.
                self.move_through_the_panel(page, code, day, PERIODS[1])
                self.assertEqual(page.evaluate(PLACE, code), [day, PERIODS[1]], where)
                lock = page.locator(
                    f'#schedGrid [data-lock-day="{day}"][data-lock-period="{PERIODS[1]}"]'
                )
                lock.focus()
                page.keyboard.press("Enter")
                expect(lock).to_have_attribute("aria-pressed", "false")
                refusal = page.locator("#examLockRefusal")
                expect(refusal).to_be_visible()
                text = _plain(page.locator("#examLockRefusalText").text_content())
                self.assertIn(said, text, where)
                seen = {"shown": True, "inView": True, "closeFree": True}
                self.assertEqual(page.evaluate(REFUSAL_SEEN), seen, where)
                # Closed from the keyboard: gone, and focus is back on the refused lock.
                page.locator("#examLockRefusalClose").focus()
                page.keyboard.press("Enter")
                expect(refusal).to_be_hidden()
                self.assertEqual(
                    page.evaluate("() => document.activeElement.dataset.lockPeriod"),
                    PERIODS[1],
                    where,
                )
                page.locator("#undoExamBtn").click()
            # Undone, the day matches the saved run and locks; Move in the panel of one of its
            # exams waits then, and says why where it stands.
            self._lock_the_day_and_try_to_move(page, DAYS[-1], language)

    def _lock_the_day_and_try_to_move(self, page, day: str, language: str) -> None:
        lock = page.locator(f'#schedGrid [data-lock-day="{day}"]:not([data-lock-period])')
        lock.focus()
        page.keyboard.press("Enter")
        expect(lock).to_have_attribute("aria-pressed", "true")
        card = page.locator(
            f'#schedGrid :is(td[data-day="{day}"], .et-agenda-period[data-day="{day}"]) .et-course'
        ).last
        card.locator("[data-exam-details]").focus()
        page.keyboard.press("Enter")
        expect(page.locator("#examInspector")).to_be_visible()
        move = page.locator("#examInspectorMove")
        expect(move).to_have_attribute("aria-disabled", "true")
        move.focus()
        page.keyboard.press("Enter")
        expect(page.locator("#examMoveDialog")).not_to_have_attribute("open", "")
        note = page.locator("#examInspectorActionNote")
        expect(note).to_be_visible()
        self.assertIn(
            ARABIC_DAYS[day] if language == "ar" else day, _plain(note.text_content()), language
        )
        expect(note).to_be_in_viewport()

    def _tap_card(self, page, code: str) -> None:
        """Opens the panel on an exam of the phone agenda: its day's tab, then a tap."""
        card = page.locator(f'#schedGrid .et-course[data-course="{code}"]')
        day = card.evaluate("node => node.closest('[data-agenda-panel]').dataset.agendaPanel")
        page.locator(f'#schedGrid [data-agenda-day="{day}"]').click()
        card.click()
        expect(page.locator("#examInspector")).to_be_visible()

    def test_a_refusal_is_said_in_view_on_the_phone_agenda(self) -> None:
        # The same short-window check at phone width: the agenda has no Move
        # button on a card, so Move is the panel's, and the panel is a sheet that
        # must not hide the refusal or its Close button.
        for language, wide_font in (("en", False), ("ar", True)):
            where = f"{language} 390px"
            page = self._page(language, 390, self.locked_run, height=560, wide_font=wide_font)
            last = DAYS[-1]
            code = page.evaluate(
                """last => [...document.querySelectorAll('#schedGrid .et-agenda-period[data-locked="false"]')]
                  .filter(period => period.dataset.day !== last)
                  .flatMap(period => [...period.querySelectorAll('.et-course')])[0].dataset.course""",
                last,
            )
            # Moved into the last day, a cell no longer matches the saved run:
            # its lock is refused, and the reason is on screen.
            self._tap_card(page, code)
            page.locator("#examInspectorMove").click()
            page.locator("#examMoveDay").select_option(last)
            page.locator("#examMovePeriod").select_option(PERIODS[1])
            page.locator("#confirmExamMove").click()
            self.assertEqual(page.evaluate(PLACE, code), [last, PERIODS[1]], where)
            page.locator("#examInspectorClose").click()
            expect(page.locator("#examInspector")).to_be_hidden()
            lock = page.locator(
                f'#schedGrid [data-lock-day="{last}"][data-lock-period="{PERIODS[1]}"]'
            )
            lock.scroll_into_view_if_needed()
            lock.click()
            expect(lock).to_have_attribute("aria-pressed", "false")
            expect(page.locator("#examLockRefusal")).to_be_visible()
            self.assertIn(
                ARABIC_DAYS[last] if language == "ar" else last,
                _plain(page.locator("#examLockRefusalText").text_content()),
                where,
            )
            self.assertEqual(
                page.evaluate(REFUSAL_SEEN),
                {"shown": True, "inView": True, "closeFree": True},
                where,
            )
            # Closed from the keyboard: gone, and focus is back on the refused lock.
            page.locator("#examLockRefusalClose").focus()
            page.keyboard.press("Enter")
            expect(page.locator("#examLockRefusal")).to_be_hidden()
            self.assertEqual(
                page.evaluate("() => document.activeElement.dataset.lockPeriod"), PERIODS[1], where
            )
            page.locator("#undoExamBtn").click()
            page.locator(f'#schedGrid [data-agenda-day="{last}"]').click()
            self._lock_the_day_and_try_to_move(page, last, language)
