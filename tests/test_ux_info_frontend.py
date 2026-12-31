"""What a name means stands behind a sign beside it (ux-controls.js, "Info"), under jsdom:
the words come with the mouse, a tap or the keyboard, and Escape puts only them away."""

import shutil
import subprocess
from pathlib import Path

import pytest


def test_the_words_behind_a_sign_come_and_go() -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("Frontend regressions require Node.js")
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [node, "--test", "tests/frontend/ux-info.test.cjs"],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
