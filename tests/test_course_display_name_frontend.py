"""The name a screen shows for a catalogue course name (``courseDisplayName``).

``tests/frontend/course-display-name.test.cjs`` runs the helper from
``static/js/shared-utils.js`` against the registrar's own names: capitals
become title case, Roman numerals and acronyms stay, and anything a person
typed or written in Arabic stays as written. Without Node.js and the locked
npm dependencies it skips locally and fails in CI.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _node_with_jsdom() -> str | None:
    node = shutil.which("node")
    if not node:
        return None
    probe = subprocess.run(
        [node, "-e", "require.resolve('jsdom')"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    return node if probe.returncode == 0 else None


def test_course_names_are_shown_in_title_case() -> None:
    node = _node_with_jsdom()
    if node is None:
        message = "The course-name suite needs Node.js and the locked npm dependencies (npm ci)"
        if os.environ.get("CI"):
            pytest.fail(message)
        pytest.skip(message)
    result = subprocess.run(
        [node, "--test", "tests/frontend/course-display-name.test.cjs"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
