"""Programme lanes in a real browser (owner 2026-12-01; display only).

A draft scenario with four programmes on one board, real students, demand
and seating: the board opens in its lanes (each programme's own course in its
lane, the course all four take in Shared), the lane bar is one row at 1440px
and 1366px, nothing scrolls the page, no text is under 11px, and the lane
words read at 4.5:1 in English and Arabic, light and dark. The lane bar is two Tab stops
(Group by, then the lanes toolbar, whose arrows are mirrored in Arabic) and
keeps the keyboard through a redraw and a Re-sort. Group by Section number
brings the section groups back and is kept by the browser; Programme brings
the lanes back. Nothing is sent but reads. A card is moved with Chromium's
own drag (a drop lands only where dragover accepts it, which synthetic
DragEvents never check): onto a lane heading and onto a group chip.
"""

from __future__ import annotations

import os

os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "1")

import pytest
from django.contrib.staticfiles.testing import StaticLiveServerTestCase

from core.models import (
    BoardSectionArrangement,
    BoardStudentLink,
    ScenarioSectionBudget,
    ScenarioStudentCourseRequest,
    ScenarioStudentMap,
    Student,
)
from tests import one_teacher_support as fx
from tests.live_server_idle import live_server_paused
from tests.test_timetable_workspace_frame_browser import CONTRAST, FRAME
from tests.timetable_workspace_browser_support import WorkspaceBrowserMixin

pytest.importorskip("playwright.sync_api")

#: Four programmes on one board, four students each: each takes its own
#: course, and all of them take ENGL214 (a Shared section).
STUDENTS = {
    "AI": tuple(range(990001, 990005)),
    "AI2": tuple(range(990101, 990105)),
    "DS": tuple(range(990201, 990205)),
    "DS2": tuple(range(990301, 990305)),
}
COURSES = (
    ("AI", "CS289", "Software engineering", (("SUN", "09:00", "10:15"), ("TUE", "09:00", "10:15"))),
    ("AI2", "COE226", "Architecture", (("MON", "09:00", "10:15"), ("WED", "09:00", "10:15"))),
    ("DS", "DS331", "Data mining", (("SUN", "10:30", "11:45"), ("TUE", "10:30", "11:45"))),
    ("DS2", "CYB215", "Operating systems", (("MON", "10:30", "11:45"), ("WED", "10:30", "11:45"))),
    (None, "ENGL214", "Technical writing", (("SUN", "13:00", "14:15"), ("TUE", "13:00", "14:15"))),
)
LANE_TEXT = [".tw-lane-head .tw-lane-chip", ".tw-lane-note", ".tw-lane-pick", ".tw-group-meta"]
HEALTH_TEXT = [*LANE_TEXT, ".tw-lane-health", ".tw-lane-health-list"]
OVERLAY_TEXT = [*LANE_TEXT, ".tw-card-overlay"]

LANES = r"""() => ({
  heads: [...document.querySelectorAll('#twGrid .tw-lane-head')].map(h => h.dataset.lane),
  laneOf: Object.fromEntries([...document.querySelectorAll('#twGrid .tw-card')].map(card =>
    [card.querySelector('.tw-card-code').textContent + ' ' + (card.querySelector('.tw-card-section')?.textContent || ''),
     card.closest('[role="grid"]').dataset.group])),
  barHeight: Math.round(document.getElementById('twLaneBar').getBoundingClientRect().height),
  chips: document.querySelectorAll('#twLaneChips .tw-lane-pick').length,
  sectionHeads: [...document.querySelectorAll('#twGrid .tw-group-name')].map(n => n.textContent.replace(/\s+/g, ' ').trim()),
})"""
#: Where the keyboard is: the board, a Group by choice, a lane chip, Re-sort.
STOP = r"""() => {
  const a = document.activeElement;
  if (document.getElementById('twGrid').contains(a)) return 'grid';
  if (a.name === 'twGroupBy') return `radio:${a.value}`;
  if (a.matches('.tw-lane-pick')) return `lane:${a.dataset.laneFocus}`;
  if (a.id === 'twLaneResort') return 'resort';
  return `${a.tagName}#${a.id}`;
}"""


#: The distinct course codes on the board's cards, sorted, joined.
CODES = (
    "[...new Set([...document.querySelectorAll('#twGrid .tw-card .tw-card-code')]"
    ".map(c => c.textContent))].sort().join()"
)


def drag(page, source, target) -> dict:
    """Drag ``source`` onto ``target`` with Chromium's own drag, in steps: it
    drops only where dragover accepts the card. Returns what the target showed
    while the card was over it. Both must be in view: a drag never scrolls (a
    target below the fold never sees the drag start)."""
    source.hover()
    page.mouse.down()
    box = target.bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(x, y, steps=8)
    # The first move starts the drag; Chromium sends dragover on the next one.
    page.mouse.move(x, y)
    shown = target.evaluate(
        "t => ({ hint: t.dataset.dropHint || '',"
        " marked: t.classList.contains('is-lane-drop') || t.classList.contains('is-group-drop') })"
    )
    page.mouse.up()
    return shown


class WorkspaceLanesBrowserTests(WorkspaceBrowserMixin, StaticLiveServerTestCase):
    maxDiff = None
    grouping = "programme"

    def setUp(self) -> None:
        super().setUp()
        sc, board = fx.scenario("Lanes", programs=tuple(STUDENTS))
        self.board = board
        keys = self.keys = {}
        for programme, code, name, meetings in COURSES:
            keys[code] = fx.requirement(programme or "AI", code, name)
            # CYB215 wants a second section still to place: a publish blocker,
            # as the shared fixture has (the loader waits for its count).
            fx.budget(sc, keys[code], 2 if code == "CYB215" else 1)
            fx.place(board, fx.section(sc, keys[code], "S1"), meetings, room="R101")
        own = {programme: code for programme, code, _name, _meetings in COURSES if programme}
        for programme, ids in STUDENTS.items():
            for sid in ids:
                Student.objects.create(
                    student_id=sid,
                    registration_no=str(sid),
                    name=f"Student {sid}",
                    program=programme,
                    section="M",
                    status="active",
                )
                wants = [own[programme], "ENGL214"]
                ScenarioStudentMap.objects.create(
                    scenario=sc, student_id=sid, primary_term=2, recommended_courses=wants
                )
                for code in wants:
                    ScenarioStudentCourseRequest.objects.create(
                        scenario=sc,
                        student_id=sid,
                        course_key=keys[code],
                        course_code=code,
                        primary_term=2,
                        status=ScenarioStudentCourseRequest.STATUS_REQUESTED,
                        priority=ScenarioStudentCourseRequest.PRIORITY_NORMAL,
                        source="test",
                    )
                BoardStudentLink.objects.create(board=board, student_id=sid, link_type="primary")
        self.path = f"/timetable-workspace/?scenario={sc.id}"

    def _lanes_drawn(self, page) -> None:
        page.wait_for_function("document.querySelectorAll('#twGrid .tw-lane-head').length > 0")

    def test_the_board_opens_in_its_programme_lanes_and_reads(self) -> None:
        problems: dict[str, list] = {}
        expected = {
            "CS289 S1": "lane:AI",
            "COE226 S1": "lane:AI2",
            "DS331 S1": "lane:DS",
            "CYB215 S1": "lane:DS2",
            "ENGL214 S1": "lane:SHARED",
        }
        for language in ("en", "ar"):
            for theme in ("light", "dark"):
                for width, height in ((1440, 790), (1366, 650)):
                    page, sent, errors = self._load(language, theme, width, height, cards=10)
                    self._lanes_drawn(page)
                    state = page.evaluate(LANES)
                    found = []
                    if state["heads"] != ["AI", "AI2", "DS", "DS2", "SHARED"]:
                        found.append(f"heads {state['heads']}")
                    if state["laneOf"] != expected:
                        found.append(f"cards {state['laneOf']}")
                    if state["barHeight"] > 60:
                        found.append(f"lane bar {state['barHeight']}px: more than one row")
                    if state["chips"] != 6:
                        found.append(f"{state['chips']} chips")
                    found += page.evaluate(FRAME, 1440) + page.evaluate(CONTRAST, LANE_TEXT)
                    if sent or errors:
                        found += [*sent, *errors]
                    if found:
                        problems[f"{language} {theme} {width}x{height}"] = found
                    page.context.close()
        self.assertEqual(problems, {})

    def test_the_lane_bar_is_two_tab_stops_and_arrows_walk_the_lanes_mirrored_in_arabic(
        self,
    ) -> None:
        for language in ("en", "ar"):
            page, sent, errors = self._load(language, "light", 1440, 790, cards=10)
            self._lanes_drawn(page)
            # From the list's rail: Group by, the lanes toolbar, the board.
            page.focus("#twLeft .tw-rail")
            path = []
            for _ in range(3):
                page.keyboard.press("Tab")
                path.append(page.evaluate(STOP))
            self.assertEqual(path, ["radio:programme", "lane:", "grid"], language)
            page.keyboard.press("Shift+Tab")
            self.assertEqual(page.evaluate(STOP), "lane:", language)
            forward = "ArrowLeft" if language == "ar" else "ArrowRight"
            page.keyboard.press(forward)
            self.assertEqual(page.evaluate(STOP), "lane:AI", f"{language}: the next lane")
            page.keyboard.press("Enter")
            page.wait_for_function(
                "[...document.querySelectorAll('#twGrid .tw-lane-head')].map(h => h.dataset.lane).join() === 'AI'"
            )
            self.assertEqual(page.evaluate(STOP), "lane:AI", f"{language}: kept on its chip")
            page.keyboard.press("End")
            self.assertEqual(page.evaluate(STOP), "resort", language)
            reads = len([url for url in self.requested if "lanes=1" in url])
            page.keyboard.press("Enter")
            page.wait_for_function(
                "!document.getElementById('twLaneResort').hasAttribute('aria-disabled')"
                f" && performance.getEntriesByType('resource').filter(e => e.name.includes('lanes=1')).length > {reads}"
            )
            self.assertEqual(page.evaluate(STOP), "resort", f"{language}: kept while it sorts")
            page.keyboard.press("Home")
            self.assertEqual(page.evaluate(STOP), "lane:", language)
            page.keyboard.press("Enter")
            self._lanes_drawn(page)
            self.assertEqual(page.evaluate(LANES)["heads"], ["AI", "AI2", "DS", "DS2", "SHARED"])
            self.assertEqual([*sent, *errors], [], language)
            page.context.close()

    def test_a_section_goes_into_a_lane_by_hand_by_l_and_by_a_drop_and_nothing_is_read_again(
        self,
    ) -> None:
        for language in ("en", "ar"):
            # Each language starts from the rule's lanes.
            with live_server_paused(self.server_thread):
                BoardSectionArrangement.objects.all().delete()
            # Tall enough for the CS289 card and the AI2 heading to be in
            # view together, as they are for a person dragging.
            page, sent, errors = self._load(language, "light", 1440, 1400, cards=10)
            self._lanes_drawn(page)
            reads = len([url for url in self.requested if "/quality/" in url])
            # The keyboard: ENGL214 S1 (Shared) into DS2.
            page.locator("#twGrid .tw-card", has_text="ENGL214").first.focus()
            page.keyboard.press("l")
            page.wait_for_selector("#twLaneDialog[open]")
            page.locator("#twLaneBody label", has=page.locator('input[value="DS2"]')).click()
            page.click("#twLaneCommit")
            page.wait_for_function("!document.getElementById('twLaneDialog').open")
            self.assertEqual(page.evaluate(LANES)["laneOf"]["ENGL214 S1"], "lane:DS2", language)
            self.assertEqual(
                page.evaluate(
                    "document.activeElement.closest('.tw-card')?.textContent.includes('ENGL214')"
                ),
                True,
                f"{language}: the keyboard is back on the card",
            )
            # A real drag: CS289 S1's card onto the AI2 heading, which names
            # where the card goes while it is over it.
            shown = drag(
                page,
                page.locator("#twGrid .tw-card", has_text="CS289").first,
                page.locator('#twGrid .tw-lane-head[data-lane="AI2"]'),
            )
            self.assertEqual(
                shown,
                {"hint": "Move to AI2" if language == "en" else "انقل إلى AI2", "marked": True},
                language,
            )
            page.wait_for_function(
                "[...document.querySelectorAll('#twGrid .tw-card')]"
                ".some(c => c.closest('[role=grid]').dataset.group === 'lane:AI2' && c.textContent.includes('CS289') && c.querySelector('.tw-card-hand'))"
            )
            self.assertEqual(page.evaluate(LANES)["laneOf"]["CS289 S1"], "lane:AI2", language)
            self.assertEqual(
                len([u for u in self.requested if "/quality/" in u]), reads, "display only"
            )
            self.assertEqual(
                [line.split(" ", 1)[0] + " " + line.rsplit("/ops/", 1)[-1] for line in sent],
                ["POST tw/section-lane/", "POST tw/section-lane/"],
                language,
            )
            self.assertEqual(errors, [], language)
            page.context.close()

    def test_g_puts_a_section_in_a_new_group_and_its_lane_offers_its_groups(self) -> None:
        for language in ("en", "ar"):
            with live_server_paused(self.server_thread):
                BoardSectionArrangement.objects.all().delete()
            page, sent, errors = self._load(language, "light", 1440, 790, cards=10)
            self._lanes_drawn(page)
            page.locator("#twGrid .tw-card", has_text="CS289").first.focus()
            page.keyboard.press("g")
            page.wait_for_selector("#twGroupDialog[open]")
            page.locator("#twGroupBody label", has=page.locator('input[value="2"]')).click()
            page.click("#twGroupCommit")
            page.wait_for_function("!document.getElementById('twGroupDialog').open")
            page.locator('#twLaneChips [data-lane-focus="AI"]').click()
            page.wait_for_selector('#twLaneChips [data-group-pick="2"]')
            self.assertEqual(page.locator("#twLaneChips .tw-group-pick").count(), 3, language)
            page.locator('#twLaneChips [data-group-pick="2"]').click()
            page.wait_for_function(
                "document.querySelector('#twLaneChips [data-group-pick=\"2\"]').getAttribute('aria-pressed') === 'true'"
            )
            codes = page.evaluate(
                "[...new Set([...document.querySelectorAll('#twGrid .tw-card .tw-card-code')].map(c => c.textContent))]"
            )
            self.assertEqual(codes, ["CS289"], language)
            self.assertEqual(
                [line.split(" ", 1)[0] + " " + line.rsplit("/ops/", 1)[-1] for line in sent],
                ["POST tw/section-group/"],
                language,
            )
            self.assertEqual(errors, [], language)
            page.context.close()

    def test_a_real_drag_onto_a_group_chip_puts_the_card_in_that_group(self) -> None:
        for language in ("en", "ar"):
            with live_server_paused(self.server_thread):
                BoardSectionArrangement.objects.all().delete()
                # CS289 S1 sits in AI2 by hand, beside COE226 S1.
                BoardSectionArrangement.objects.create(
                    board=self.board, course_key=self.keys["CS289"], section_label="S1", lane="AI2"
                )
            page, sent, errors = self._load(language, "light", 1440, 790, cards=10)
            self._lanes_drawn(page)
            page.locator('#twLaneChips [data-lane-focus="AI2"]').click()
            page.wait_for_function(
                "[...document.querySelectorAll('#twGrid .tw-lane-head')].map(h => h.dataset.lane).join() === 'AI2'"
            )
            # COE226 S1 into a new group 2 by G; then CS289 S1 dragged onto G2.
            page.locator("#twGrid .tw-card", has_text="COE226").first.focus()
            page.keyboard.press("g")
            page.wait_for_selector("#twGroupDialog[open]")
            page.locator("#twGroupBody label", has=page.locator('input[value="2"]')).click()
            page.click("#twGroupCommit")
            page.wait_for_function("!document.getElementById('twGroupDialog').open")
            chip = page.locator('#twLaneChips [data-group-pick="2"]')
            chip.wait_for()
            shown = drag(page, page.locator("#twGrid .tw-card", has_text="CS289").first, chip)
            self.assertEqual(shown, {"hint": "", "marked": True}, language)
            page.wait_for_function(
                "(() => { const cs = [...document.querySelectorAll('#twGrid .tw-card')].filter(c => c.textContent.includes('CS289'));"
                " return cs.length > 0 && cs.every(c => c.querySelector('[data-pinned=\"true\"]')); })()"
            )
            chip.click()
            page.wait_for_function(
                "document.querySelector('#twLaneChips [data-group-pick=\"2\"]').getAttribute('aria-pressed') === 'true'"
            )
            self.assertEqual(page.evaluate(CODES), "COE226,CS289", language)
            self.assertEqual(
                [line.split(" ", 1)[0] + " " + line.rsplit("/ops/", 1)[-1] for line in sent],
                ["POST tw/section-group/", "POST tw/section-group/"],
                language,
            )
            self.assertEqual(errors, [], language)
            page.context.close()

    def test_group_by_section_number_is_kept_and_programme_brings_the_lanes_back(self) -> None:
        page, sent, errors = self._load("en", "light", 1440, 790, cards=10)
        self._lanes_drawn(page)
        page.locator("#twLaneBar label.ux-seg-item", has_text="Section number").click()
        page.wait_for_function("document.querySelectorAll('#twGrid .tw-lane-head').length === 0")
        self.assertEqual(page.evaluate("localStorage.getItem('tw.boardGrouping')"), "section")
        page.reload()
        page.wait_for_function("document.querySelectorAll('#twGrid .tw-card').length === 10")
        self.assertEqual(page.evaluate(LANES)["heads"], [], "kept by the browser")
        self.assertTrue(page.get_by_label("Section number").is_checked())
        page.locator("#twLaneBar label.ux-seg-item", has_text="Programme").click()
        self._lanes_drawn(page)
        self.assertEqual(page.evaluate(LANES)["heads"], ["AI", "AI2", "DS", "DS2", "SHARED"])
        self.assertEqual(sent, [])
        self.assertEqual(errors, [])

    def test_a_lane_whose_students_cannot_register_says_so_in_its_heading(self) -> None:
        """A real seating: CS289 (AI) has too few seats for its four AI students,
        so the AI heading reads "Can't register: N"; the other lanes say nothing."""
        with live_server_paused(self.server_thread):
            ScenarioSectionBudget.objects.filter(course_key=self.keys["CS289"]).update(
                max_per_section=2
            )
        words = {"en": "Can't register: ", "ar": "تعذّر التسجيل: "}
        problems: dict[str, list] = {}
        for language in ("en", "ar"):
            for theme in ("light", "dark"):
                for width, height in ((1440, 790), (1366, 650)):
                    page, sent, errors = self._load(language, theme, width, height, cards=10)
                    self._lanes_drawn(page)
                    page.wait_for_selector("#twGrid .tw-lane-health")
                    shown = page.evaluate(
                        "() => [...document.querySelectorAll('#twGrid .tw-lane-head')]"
                        ".map(h => [h.dataset.lane, h.querySelector('.tw-lane-health-say')?.textContent || ''])"
                    )
                    found = []
                    ai = dict(shown)["AI"]
                    # Four AI students, two seats: two cannot register.
                    if ai != f"{words[language]}2":
                        found.append(f"AI heading {ai!r}")
                    others = [lane for lane, text in shown if lane != "AI" and text]
                    if others:
                        found.append(f"health on {others}")
                    if not page.evaluate(
                        "document.querySelector('.tw-lane-health-list bdi').textContent === 'CS289'"
                    ):
                        found.append("the course is not named")
                    found += page.evaluate(FRAME, 1440)
                    found += page.evaluate(CONTRAST, HEALTH_TEXT)
                    if sent or errors:
                        found += [*sent, *errors]
                    if found:
                        problems[f"{language} {theme} {width}x{height}"] = found
                    page.context.close()
        self.assertEqual(problems, {})

    def test_with_shared_draws_the_shared_section_in_the_lane_for_reference(self) -> None:
        """Focus AI, With Shared on: ENGL214 (Shared; all four programmes take it)
        is drawn in the AI lane, dashed and tagged "Shared", and the toggle writes
        nothing. Readable and inside the frame in every language and theme."""
        words = {"en": "Shared", "ar": "مشتركة"}
        problems: dict[str, list] = {}
        for language in ("en", "ar"):
            for theme in ("light", "dark"):
                page, sent, errors = self._load(language, theme, 1440, 790, cards=10)
                self._lanes_drawn(page)
                found = []
                page.click('#twLaneChips [data-lane-focus="AI"]')
                page.wait_for_selector("#twLaneChips [data-with-shared]")
                if page.query_selector("#twGrid .tw-card[data-overlay]"):
                    found.append("drawn before the toggle")
                page.click("#twLaneChips [data-with-shared]")
                page.wait_for_selector("#twGrid .tw-card[data-overlay='shared']")
                state = page.evaluate(
                    """() => {
                      const cards = [...document.querySelectorAll('#twGrid .tw-card[data-overlay="shared"]')];
                      return {
                        codes: cards.map(c => c.querySelector('.tw-card-code').textContent),
                        lanes: cards.map(c => c.closest('[role="grid"]').dataset.group),
                        border: cards.map(c => getComputedStyle(c).borderTopStyle),
                        tag: cards.map(c => c.querySelector('.tw-card-overlay')?.textContent),
                        draggable: cards.map(c => c.draggable),
                        pressed: document.querySelector('[data-with-shared]').getAttribute('aria-pressed'),
                        heads: [...document.querySelectorAll('#twGrid .tw-lane-head')].map(h => h.dataset.lane),
                      };
                    }"""
                )
                if state["codes"] != ["ENGL214", "ENGL214"]:
                    found.append(f"overlay cards {state['codes']}")
                if set(state["lanes"]) != {"lane:AI"}:
                    found.append(f"drawn in {state['lanes']}")
                if set(state["border"]) != {"dashed"}:
                    found.append(f"border {state['border']}")
                if set(state["tag"]) != {words[language]}:
                    found.append(f"tag {state['tag']}")
                if any(state["draggable"]):
                    found.append("an overlay card can be dragged")
                if state["pressed"] != "true" or state["heads"] != ["AI"]:
                    found.append(f"toggle {state['pressed']}, heads {state['heads']}")
                found += page.evaluate(FRAME, 1440) + page.evaluate(CONTRAST, OVERLAY_TEXT)
                bar = page.evaluate(
                    """() => {
                      const box = el => el.getBoundingClientRect();
                      const chip = box(document.querySelector('#twLaneChips .tw-lane-pick'));
                      const seg = box(document.querySelector('#twLaneBar .tw-group-by'));
                      return { chipTop: chip.top, chipMid: chip.top + chip.height / 2,
                               segMid: seg.top + seg.height / 2, resortTop: box(document.getElementById('twLaneResort')).top };
                    }"""
                )
                if abs(bar["resortTop"] - bar["chipTop"]) > 20:
                    found.append(f"Re-sort is not in the first row: {bar}")
                if abs(bar["segMid"] - bar["chipMid"]) > 6:
                    found.append(f"Group by is not on the first row: {bar}")
                page.click("#twLaneChips [data-with-shared]")
                page.wait_for_function("!document.querySelector('#twGrid .tw-card[data-overlay]')")
                if sent or errors:
                    found += [*sent, *errors]
                if found:
                    problems[f"{language} {theme}"] = found
                page.context.close()
        self.assertEqual(problems, {})
