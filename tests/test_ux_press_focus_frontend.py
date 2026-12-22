"""A pressed control takes the focus in Safari as in every other browser
(ux-controls.js, "Press"), under jsdom: Escape closes the menu a press opened."""

import shutil
import subprocess
from pathlib import Path

import pytest


def test_a_pressed_control_takes_the_focus_in_safari() -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("Frontend regressions require Node.js")
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [node, "--test", "tests/frontend/ux-press-focus.test.cjs"],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
