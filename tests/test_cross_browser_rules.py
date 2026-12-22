"""Rules that keep the pages the same in every browser, read from the files:
CI's browser is Chromium, where breaking any of them shows nothing."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CSS = sorted((ROOT / "static" / "css").glob("*.css"))
#: The MRI page is out of scope (owner).
JS = sorted(p for p in (ROOT / "static" / "js").glob("*.js") if p.name != "page-timetable-mri.js")


def _where(path: Path, text: str, at: int) -> str:
    return f"{path.name}:{text.count(chr(10), 0, at) + 1}"


def test_every_user_select_none_has_safaris_prefixed_name_before_it() -> None:
    # Safari knows only `-webkit-user-select`: without it a click or a drag on
    # a heading or a toggle selects its text.
    plain = re.compile(r"(?<![-\w])user-select:\s*none")
    paired = re.compile(r"-webkit-user-select:\s*none;\s*$")
    missing, found = [], 0
    for path in CSS:
        text = path.read_text(encoding="utf-8")
        for match in plain.finditer(text):
            found += 1
            if not paired.search(text[: match.start()]):
                missing.append(_where(path, text, match.start()))
    assert missing == []
    assert found >= 14


def test_numbers_and_times_name_their_locale() -> None:
    # With no locale each browser takes its own: on an Arabic computer Chrome,
    # Firefox and Safari wrote the workspace's counts in Arabic-Indic digits and
    # Edge in Latin ones, beside numbers the page always writes in Latin.
    bare = re.compile(r"\.toLocale(?:Date|Time)?String\(\s*\)")
    found = [
        _where(path, text, match.start())
        for path in JS
        for text in [path.read_text(encoding="utf-8")]
        for match in bare.finditer(text)
    ]
    assert found == []


def test_the_boards_scroller_is_no_tab_stop_in_firefox() -> None:
    # Firefox makes a scroller with no tabindex a Tab stop of its own, one press
    # before the board's (ux-overflow.test.cjs pins the strips' scrollers).
    page = (ROOT / "core/templates/core/timetable_workspace.html").read_text(encoding="utf-8")
    assert re.findall(r'<div id="twGridWrap"[^>]*>', page) == [
        '<div id="twGridWrap" tabindex="-1">'
    ]
