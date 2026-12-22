"""Max students for ONE section in a real browser (owner 2026-12-02).

CS289 S1 has four AI students asking for it and the course default of 40.
Selection shows 40 "course default"; Change… opens the dialog; Enter saves 2;
seating then leaves two of them without a seat, and the AI lane's heading says
"Can't register: 2". The row, the dialog and its error line read at 4.5:1 and
sit inside the frame in English and Arabic, light and dark, at 1440x790.
Undo goes back to the default. Exactly one write is sent per change.
"""

from __future__ import annotations

import os

os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "1")

import pytest
from django.contrib.staticfiles.testing import StaticLiveServerTestCase

from core.models import (
    BoardStudentLink,
    ScenarioSectionCapacity,
    ScenarioStudentCourseRequest,
    ScenarioStudentMap,
    Student,
)
from tests import one_teacher_support as fx
from tests.live_server_idle import live_server_paused
from tests.test_timetable_workspace_frame_browser import CONTRAST, FRAME
from tests.timetable_workspace_browser_support import WorkspaceBrowserMixin

pytest.importorskip("playwright.sync_api")

AI_STUDENTS = tuple(range(990001, 990005))
ROW_TEXT = [".tw-sel-cap dt", ".tw-sel-cap-n", ".tw-sel-cap .tw-sel-hint", ".tw-sel-cap .btn"]
DIALOG_TEXT = [
    "#twCapacityTitle",
    "#twCapacitySub",
    "#twCapacityDialog .ux-field-label",
    "#twCapacityDefaultText",
    "#twCapacityDialog .btn",
]
WORDS = {
    "en": {
        "course": "course default",
        "section": "set for this section",
        "cant": "Can't register: ",
    },
    "ar": {"course": "افتراضي المقرر", "section": "محدد لهذه الشعبة", "cant": "تعذّر التسجيل: "},
}
#: Inside the dialog, a card or button off screen is a layout bug: the box must fit the window.
DIALOG_FITS = r"""() => {
  const r = document.getElementById('twCapacityDialog').getBoundingClientRect();
  return r.left >= 0 && r.top >= 0 && r.right <= innerWidth && r.bottom <= innerHeight;
}"""
LANE_SAY = (
    "() => Object.fromEntries([...document.querySelectorAll('#twGrid .tw-lane-head')]"
    ".map(h => [h.dataset.lane, h.querySelector('.tw-lane-health-say')?.textContent || '']))"
)


class WorkspaceSectionCapacityBrowserTests(WorkspaceBrowserMixin, StaticLiveServerTestCase):
    maxDiff = None
    grouping = "programme"

    def setUp(self) -> None:
        super().setUp()
        sc, board = fx.scenario("Capacity", programs=("AI", "AI2"))
        self.sc = sc
        key = self.key = fx.requirement("AI", "CS289", "Software engineering")
        other = fx.requirement("AI2", "COE226", "Architecture")
        fx.budget(sc, key, 1)
        # A second section still to place: a publish blocker (the loader waits for its count).
        fx.budget(sc, other, 2)
        self.section = fx.section(sc, key, "S1")
        fx.place(
            board, self.section, (("SUN", "09:00", "10:15"), ("TUE", "09:00", "10:15")), room="R101"
        )
        fx.place(
            board,
            fx.section(sc, other, "S1"),
            (("MON", "09:00", "10:15"), ("WED", "09:00", "10:15")),
            room="R101",
        )
        for programme, ids, code, course_key in (
            ("AI", AI_STUDENTS, "CS289", key),
            ("AI2", range(990101, 990105), "COE226", other),
        ):
            for sid in ids:
                Student.objects.create(
                    student_id=sid,
                    registration_no=str(sid),
                    name=f"Student {sid}",
                    program=programme,
                    section="M",
                    status="active",
                )
                ScenarioStudentMap.objects.create(
                    scenario=sc, student_id=sid, primary_term=2, recommended_courses=[code]
                )
                ScenarioStudentCourseRequest.objects.create(
                    scenario=sc,
                    student_id=sid,
                    course_key=course_key,
                    course_code=code,
                    primary_term=2,
                    status=ScenarioStudentCourseRequest.STATUS_REQUESTED,
                    priority=ScenarioStudentCourseRequest.PRIORITY_NORMAL,
                    source="test",
                )
                BoardStudentLink.objects.create(board=board, student_id=sid, link_type="primary")
        self.path = f"/timetable-workspace/?scenario={sc.id}"

    def _open_dialog(self, page) -> None:
        page.locator("#twGrid .tw-card", has_text="CS289").first.click()
        page.wait_for_selector('#twRightBody [data-tw-action="capacity"]:not([disabled])')
        page.click('#twRightBody [data-tw-action="capacity"]')
        page.wait_for_selector("#twCapacityDialog[open]")

    def test_the_row_and_dialog_read_and_fit_and_enter_saves_a_number_that_seating_uses(
        self,
    ) -> None:
        problems: dict[str, list] = {}
        for language in ("en", "ar"):
            for theme in ("light", "dark"):
                with live_server_paused(self.server_thread):
                    ScenarioSectionCapacity.objects.all().delete()
                page, sent, errors = self._load(language, theme, 1440, 790, cards=4)
                key = f"{language} {theme}"
                found: list = []
                page.locator("#twGrid .tw-card", has_text="CS289").first.click()
                page.wait_for_selector("#twRightBody .tw-sel-cap")
                row = page.inner_text("#twRightBody .tw-sel-cap")
                if "40" not in row or WORDS[language]["course"] not in row:
                    found.append(f"row {row!r}")
                found += page.evaluate(FRAME, 1440) + page.evaluate(CONTRAST, ROW_TEXT)
                self._open_dialog(page)
                if page.input_value("#twCapacityInput") != "40":
                    found.append("the dialog does not start on 40")
                if not page.evaluate(DIALOG_FITS):
                    found.append("the dialog is outside the window")
                found += page.evaluate(CONTRAST, DIALOG_TEXT)
                # A bad number is said inside the dialog, readable, and sends nothing.
                page.click(".tw-cap-default")
                page.fill("#twCapacityInput", "0")
                page.keyboard.press("Enter")
                page.wait_for_selector("#twCapacityAlert:not([hidden])")
                found += page.evaluate(CONTRAST, ["#twCapacityAlert"])
                if sent:
                    found.append(f"sent {sent}")
                page.fill("#twCapacityInput", "2")
                page.keyboard.press("Enter")
                page.wait_for_function("!document.getElementById('twCapacityDialog').open")
                # Seating reads it: two of the four AI students have no seat.
                page.wait_for_function(
                    "(w) => (document.querySelector('#twGrid .tw-lane-head[data-lane=\"AI\"] .tw-lane-health-say')"
                    "?.textContent || '') === w + '2'",
                    arg=WORDS[language]["cant"],
                )
                if page.evaluate(LANE_SAY).get("AI2"):
                    found.append("the other lane says something")
                row = page.inner_text("#twRightBody .tw-sel-cap")
                if "2" not in row or WORDS[language]["section"] not in row:
                    found.append(f"row after the save {row!r}")
                with live_server_paused(self.server_thread):
                    stored = list(
                        ScenarioSectionCapacity.objects.filter(
                            scenario=self.sc, course_key=self.key, section_label="S1"
                        ).values_list("max_students", flat=True)
                    )
                if stored != [2]:
                    found.append(f"stored {stored}")
                if [line.rsplit("/ops/", 1)[-1] for line in sent] != ["tw/section-capacity/"]:
                    found.append(f"sent {sent}")
                found += page.evaluate(FRAME, 1440) + page.evaluate(CONTRAST, ROW_TEXT)
                # Undo gives back the default, and the heading goes quiet again.
                page.click("#twUndo")
                page.wait_for_function(
                    "!document.querySelector('#twGrid .tw-lane-head[data-lane=\"AI\"] .tw-lane-health-say')"
                )
                with live_server_paused(self.server_thread):
                    left = ScenarioSectionCapacity.objects.filter(scenario=self.sc).count()
                if left:
                    found.append("Undo left the number stored")
                if errors:
                    found += errors
                if found:
                    problems[key] = found
                page.context.close()
        self.assertEqual(problems, {})

    def test_focus_returns_to_change_after_escape_and_cancel(self) -> None:
        page, sent, errors = self._load("en", "light", 1440, 790, cards=4)
        for close in ("Escape", "Cancel"):
            self._open_dialog(page)
            self.assertEqual(page.evaluate("document.activeElement.id"), "twCapacityDefault")
            if close == "Escape":
                page.keyboard.press("Escape")
            else:
                page.click("#twCapacityDialog .ux-dialog-foot .btn-neutral")
            page.wait_for_function("!document.getElementById('twCapacityDialog').open")
            self.assertEqual(
                page.evaluate("document.activeElement.dataset.twAction"), "capacity", close
            )
        self.assertEqual([*sent, *errors], [])
