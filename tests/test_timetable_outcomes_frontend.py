"""Exercise production timetable result renderers and deferred Generate handlers."""

import shutil
import subprocess
from pathlib import Path

import pytest


def test_timetable_outcome_frontend_regressions() -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("Timetable frontend regressions require Node.js")
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [
            node,
            "--test",
            "tests/frontend/timetable-outcomes.test.cjs",
            "tests/frontend/timetable-workspace.test.cjs",
            "tests/frontend/timetable-workspace-integration.test.cjs",
            "tests/frontend/timetable-accessibility.test.cjs",
            "tests/frontend/timetable-split-lock.test.cjs",
            "tests/frontend/timetable-split-locked-room.test.cjs",
            "tests/frontend/timetable-split-fix-queue.test.cjs",
            "tests/frontend/timetable-split-panels.test.cjs",
            "tests/frontend/timetable-split-unjudged.test.cjs",
            "tests/frontend/timetable-copy.test.cjs",
            "tests/frontend/timetable-course-editor.test.cjs",
            "tests/frontend/timetable-meeting-pattern.test.cjs",
            "tests/frontend/timetable-programme-meeting-pattern.test.cjs",
            "tests/frontend/timetable-one-teacher.test.cjs",
            "tests/frontend/timetable-same-time.test.cjs",
            "tests/frontend/timetable-departments.test.cjs",
            "tests/frontend/timetable-preview-lane.test.cjs",
            "tests/frontend/timetable-manual-clash-ruling.test.cjs",
            "tests/frontend/timetable-programme-preference.test.cjs",
            "tests/frontend/timetable-slot-config.test.cjs",
            "tests/frontend/timetable-room-choice.test.cjs",
            "tests/frontend/timetable-hotspots.test.cjs",
            "tests/frontend/timetable-board-lanes.test.cjs",
            "tests/frontend/timetable-student-groups.test.cjs",
            "tests/frontend/timetable-split-groups.test.cjs",
            "tests/frontend/timetable-split-cells.test.cjs",
            "tests/frontend/timetable-block-slots.test.cjs",
            "tests/frontend/timetable-split-move-best.test.cjs",
            "tests/frontend/timetable-move-suggestions.test.cjs",
            "tests/frontend/timetable-split-repair-labels.test.cjs",
            "tests/frontend/timetable-split-repair-arabic.test.cjs",
            "tests/frontend/timetable-split-global-repair.test.cjs",
            "tests/frontend/timetable-view-only.test.cjs",
            "tests/frontend/timetable-own-sections.test.cjs",
            "tests/frontend/timetable-request-failure.test.cjs",
            "tests/frontend/timetable-split-keys.test.cjs",
            "tests/frontend/timetable-own-time.test.cjs",
            "tests/frontend/timetable-own-time-pages.test.cjs",
            "tests/frontend/timetable-generate-times.test.cjs",
        ],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        # A guard against a hung run, not a budget: the suites' own failures fail
        # the test. On a CI runner, three files at a time, they took 166 s before
        # the last file came (2026-12-28); here, also three at a time, 113 s now.
        timeout=360,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
