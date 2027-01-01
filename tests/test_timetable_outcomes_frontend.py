"""Exercise production timetable result renderers and deferred Generate handlers."""

import shutil
import subprocess
from pathlib import Path

import pytest

# In groups, so that each has its own time below and GitHub can give them to different
# machines. A new suite joins the group it belongs to.
SUITES = {
    "the workspace page": (
        "tests/frontend/timetable-outcomes.test.cjs",
        "tests/frontend/timetable-workspace.test.cjs",
        "tests/frontend/timetable-workspace-integration.test.cjs",
        "tests/frontend/timetable-accessibility.test.cjs",
        "tests/frontend/timetable-copy.test.cjs",
        "tests/frontend/timetable-preview-lane.test.cjs",
        "tests/frontend/timetable-manual-clash-ruling.test.cjs",
        "tests/frontend/timetable-hotspots.test.cjs",
        "tests/frontend/timetable-board-lanes.test.cjs",
        "tests/frontend/timetable-student-groups.test.cjs",
        "tests/frontend/timetable-block-slots.test.cjs",
        "tests/frontend/timetable-move-suggestions.test.cjs",
        "tests/frontend/timetable-view-only.test.cjs",
        "tests/frontend/timetable-request-failure.test.cjs",
    ),
    "courses, sections and times": (
        "tests/frontend/timetable-course-editor.test.cjs",
        "tests/frontend/timetable-meeting-pattern.test.cjs",
        "tests/frontend/timetable-programme-meeting-pattern.test.cjs",
        "tests/frontend/timetable-one-teacher.test.cjs",
        "tests/frontend/timetable-same-time.test.cjs",
        "tests/frontend/timetable-departments.test.cjs",
        "tests/frontend/timetable-programme-preference.test.cjs",
        "tests/frontend/timetable-slot-config.test.cjs",
        "tests/frontend/timetable-room-choice.test.cjs",
        "tests/frontend/timetable-own-sections.test.cjs",
        "tests/frontend/timetable-own-time.test.cjs",
        "tests/frontend/timetable-own-time-pages.test.cjs",
        "tests/frontend/timetable-teacher-change.test.cjs",
        "tests/frontend/timetable-electives.test.cjs",
        "tests/frontend/timetable-generate-times.test.cjs",
        "tests/frontend/timetable-late-classes.test.cjs",
    ),
    "split view": (
        "tests/frontend/timetable-split-lock.test.cjs",
        "tests/frontend/timetable-split-locked-room.test.cjs",
        "tests/frontend/timetable-split-fix-queue.test.cjs",
        "tests/frontend/timetable-split-panels.test.cjs",
        "tests/frontend/timetable-split-unjudged.test.cjs",
        "tests/frontend/timetable-split-groups.test.cjs",
        "tests/frontend/timetable-split-cells.test.cjs",
        "tests/frontend/timetable-split-move-best.test.cjs",
        "tests/frontend/timetable-split-repair-labels.test.cjs",
        "tests/frontend/timetable-split-repair-arabic.test.cjs",
        "tests/frontend/timetable-split-global-repair.test.cjs",
        "tests/frontend/timetable-split-keys.test.cjs",
    ),
}


@pytest.mark.parametrize("group", SUITES)
def test_timetable_outcome_frontend_regressions(group: str) -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("Timetable frontend regressions require Node.js")
    result = subprocess.run(
        [node, "--test", *SUITES[group]],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        encoding="utf-8",
        # A guard against a hung run, not a budget: the suites' own failures fail the
        # test. GitHub's machines are not equally fast: all the suites together took
        # 171 to 344 s there in two days, and once more than 360 (2026-12-31).
        timeout=360,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
