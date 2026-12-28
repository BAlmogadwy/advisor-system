"""The split page's repair panel for the Python tests: a script run in Node with the
harness of the DOM tests (tests/frontend/repair-panel-harness.cjs) as `panel`."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]


def in_node(script: str, given: Any = None) -> Any:
    """What `script`, the body of a function (panel, given), returns."""
    node = shutil.which("node")
    if not node:
        pytest.skip("The repair panel's tests require Node.js")
    result = subprocess.run(
        [
            node,
            "-e",
            "const panel = require('./tests/frontend/repair-panel-harness.cjs');"
            "const given = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));"
            f"process.stdout.write(JSON.stringify(((panel, given) => {{ {script} }})(panel, given)));",
        ],
        input=json.dumps(given),
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )
    if "Cannot find module 'jsdom'" in result.stderr:
        pytest.skip("The repair panel's tests require the locked npm ci dependencies")
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)
