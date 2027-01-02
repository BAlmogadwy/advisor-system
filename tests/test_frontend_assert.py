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
PAGE_TESTS = ROOT / "tests" / "frontend"
# The ways to node's own comparisons.
NODES_OWN = re.compile(
    r"""(?:require\s*\(|\bfrom|\bimport)\s*\(?\s*['"`](?:node:)?assert(?:/strict)?['"`]"""
    r"""|\{[^{}]*\bassert\b[^{}]*\}\s*(?:=\s*require\s*\(|from)\s*['"`]node:test['"`]"""
    r"""|\bassert\b[^;\n]*=\s*require\s*\(\s*['"`]node:test['"`]"""
    r"""|['"`]node:test['"`]\s*\)\s*\.\s*assert\b"""
    r"|\bt\.assert\b|isDeepStrictEqual|partialDeepStrictEqual"
)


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
    files = [path for path in PAGE_TESTS.rglob("*") if path.suffix in {".cjs", ".js", ".mjs"}]
    files.remove(PAGE_TESTS / "page-assert.cjs")
    assert len(files) > 90, files
    strays = sorted(
        path.relative_to(PAGE_TESTS).as_posix()
        for path in files
        if NODES_OWN.search(path.read_text(encoding="utf-8"))
    )
    assert strays == [], f"Write `const assert = require('./page-assert.cjs');` in {strays}"


@pytest.mark.parametrize(
    "line",
    [
        "const assert = require('node:assert/strict');",
        'const assert = require("assert");',
        "const assert = require(`node:assert`).strict;",
        "const { strict: assert } = require('node:assert');",
        "import assert from 'node:assert/strict';",
        "const assert = await import('node:assert/strict');",
        "const { test, assert } = require('node:test');",
        "const {\n  test,\n  assert,\n} = require('node:test');",
        "const { test, mock: { fn }, assert } = require('node:test');",
        "const same = require('node:test').assert;",
        "import { assert, test } from 'node:test';",
        "test('a card', t => t.assert.deepStrictEqual([one], [two]));",
        "assert.ok(util.isDeepStrictEqual(one, two));",
        "assert.partialDeepStrictEqual([one], [two]);",
    ],
)
def test_every_way_to_the_other_assert_is_known(line: str) -> None:
    assert NODES_OWN.search(line)


@pytest.mark.parametrize(
    "line",
    [
        "const assert = require('./page-assert.cjs');",
        "const { test } = require('node:test');\nassert.deepEqual([one], [two]);",
        "/* What the assert is for. */\nconst { test } = require('node:test');",
        "card.classList.add('assert');",
    ],
)
def test_nobody_else_is_told(line: str) -> None:
    assert not NODES_OWN.search(line)
