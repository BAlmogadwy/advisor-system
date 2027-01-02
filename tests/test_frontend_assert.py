"""The page tests compare elements by what they are (tests/frontend/page-assert.cjs).

For node's own ``deepEqual`` two different buttons of a jsdom page are the same, so a test of
which one has the keyboard passes with any of them.
"""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_an_element_equals_only_itself() -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("Frontend regressions require Node.js")
    result = subprocess.run(
        [node, "--test", "tests/frontend/page-assert.test.cjs"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_every_page_test_takes_its_assert_from_there() -> None:
    nodes_own = re.compile(r"""['"](node:)?assert(/strict)?['"]""")
    files = sorted((ROOT / "tests" / "frontend").rglob("*.cjs"))
    assert len(files) > 90, files
    strays = [
        path.name
        for path in files
        if path.name != "page-assert.cjs" and nodes_own.search(path.read_text(encoding="utf-8"))
    ]
    assert strays == [], f"Write `const assert = require('./page-assert.cjs');` in {strays}"
