"""The moves that the split view offers, in a real browser, from the real server.

The other suites of the page answer it themselves. Their quick read of a class's times
said what each time does to the students, which the server's never did. So nobody saw
that on a real timetable neither the queue of moves nor the guided fix found a time.
"""

from __future__ import annotations

import os

os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "1")

import pytest
from django.contrib.staticfiles.testing import StaticLiveServerTestCase

from core.models import SectionPlacement
from tests.live_server_idle import live_server_paused
from tests.student_groups_support import GroupScenario
from tests.test_timetable_workspace_groups_browser import LABS, LECTURES
from tests.timetable_workspace_browser_support import WorkspaceBrowserMixin

pytest.importorskip("playwright.sync_api")

READY = "S.panes[0].boardData && S.panes[1].boardData && S.planLens.loaded && S.studentGroups.held"
#: The queue has answered: its number, and the times it suggests.
QUEUE = """() => { const count = document.getElementById('twsFixQueueCount')?.textContent;
  return count && count !== '...' && [count, RP.fixQueue.items.length]; }"""


class SplitMovesBrowserTests(WorkspaceBrowserMixin, StaticLiveServerTestCase):
    def setUp(self) -> None:
        super().setUp()
        fx = GroupScenario(2, 8, slot_config=LECTURES, lab_slot_config=LABS)
        # The same students need both: together on Sunday only.
        fx.course(2, "CS112", {"S1": "SUN 09:00-10:15, TUE 09:00-10:15"})
        fx.course(2, "MATH101", {"S1": "SUN 09:00-10:15, WED 09:00-10:15"})
        fx.plan("AI2", 2, "CS112", "MATH101")
        fx.students("AI2", 2, 27, "CS112", "MATH101")
        self.scenario_id = fx.scenario.id
        self.path = f"/timetable-workspace/split/?scenario={fx.scenario.id}"

    def _times(self) -> list[str]:
        with live_server_paused(self.server_thread):
            rows = SectionPlacement.objects.filter(board__scenario_id=self.scenario_id)
            return sorted(
                f"{row.term_section.course_code} {row.day} {row.start_time}"
                for row in rows.select_related("term_section")
            )

    def _solves_the_clash(self, press) -> None:
        """With the two moves on the list, `press` makes one, which the exact analysis has
        judged first."""
        page, sent, errors = self._load("en", "light", 1440, 900, ready=READY)
        page.evaluate("toggleRpanel(true); setRpanelTab('issues')")
        self.assertEqual(page.wait_for_function(QUEUE).json_value(), ["2", 2])
        before = self._times()
        press(page)
        page.wait_for_function("!document.querySelector('.tws-pane .cell.clash')")
        after = self._times()
        self.assertEqual(len(set(before) - set(after)), 1)
        self.assertEqual([time for time in after if "SUN 09:00" in time][1:], [])
        asked = [url.split("/")[-2] for url in sent]
        self.assertEqual([one for one in asked if one in ("analyse", "move")], ["analyse", "move"])
        self.assertEqual(errors, [])

    def test_the_guided_fix_solves_a_time_clash(self) -> None:
        def press(page) -> None:
            page.locator(".tws-builder-action", has_text="Fix time clash").click()
            page.click("#twsApplyGuidedFix")

        self._solves_the_clash(press)

    def test_a_move_of_the_queue_solves_a_time_clash(self) -> None:
        self._solves_the_clash(lambda page: page.locator(".tws-fix-apply").first.click())
