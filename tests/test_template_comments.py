"""Django's ``{# #}`` comment is one line only.

A ``{#`` left open at the end of its line is not a comment: Django prints it,
and every line up to the ``#}``, as text on the page. Stage 4 of the exam
timetable briefly had two above its run header and the board's foot
(docs/EXAM-TIMETABLE-UI.md, section 10). A note longer than a line goes in
``{% comment %}``.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
#: Templates with an open comment from before this check, each to be fixed in
#: its own change. The set only shrinks. It is empty now: the two graduation
#: pages were the last, and both close their notes with ``{% comment %}``.
KNOWN: set[str] = set()


def _templates() -> list[Path]:
    return sorted(ROOT.glob("*/templates/**/*.html"))


def _open_comments(path: Path) -> list[int]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [number for number, line in enumerate(lines, 1) if line.count("{#") > line.count("#}")]


def test_every_template_comment_closes_on_its_own_line() -> None:
    templates = _templates()
    assert len(templates) > 50, "the templates were not found"
    found = {
        path.relative_to(ROOT).as_posix(): lines
        for path in templates
        if (lines := _open_comments(path)) and path.relative_to(ROOT).as_posix() not in KNOWN
    }
    assert found == {}, (
        f"A {{# #}} comment must close on its own line; use {{% comment %}}: {found}"
    )


def test_a_fixed_template_leaves_the_known_list() -> None:
    assert {name for name in KNOWN if _open_comments(ROOT / name)} == KNOWN
