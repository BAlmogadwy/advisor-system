"""Run the jsdom suite for a section's max students (tests/frontend/timetable-section-capacity.test.cjs).

Selection's "Max students" row and its dialog on the classic page: the
number shown, the course default, the values the dialog accepts, the save,
Undo and Redo, in English and in Arabic.
"""

import shutil
import subprocess
from pathlib import Path

import pytest


def test_timetable_section_capacity_frontend() -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("Timetable frontend regressions require Node.js")
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [node, "--test", "tests/frontend/timetable-section-capacity.test.cjs"],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        # The classic page in jsdom, a handful of tests; this only stops a hung run.
        timeout=180,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
