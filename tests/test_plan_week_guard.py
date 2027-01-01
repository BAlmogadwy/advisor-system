"""One drawing of a student's week, so that a change to it is made in one place.

static/js/plan-week.js draws it, static/css/plan-week.css says what it looks like, and
partials/week_files.html puts the two in a page. A page may place the week, its key and the notes
under it. It has no drawing of its own, and no rule of its own for how a class looks. The same holds
for the picture that Telegram sends, whose page names its files itself.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STYLES = ROOT / "static/css"
SCRIPTS = ROOT / "static/js"
TEMPLATES = ROOT / "core/templates/core"
FILES = "partials/week_files.html"
PICTURE = ROOT / "telegram_gateway/templates/telegram_gateway/card.html"

NAME = re.compile(r"\bwk(?:-[a-z0-9]+)*\b")
#: The frame, its key, the notes under it, the lines in its place, the colour beside a name, the
#: list beside a week, the days of a week in words (partials/week_days.html), and a sentence with
#: class times in it: what a page writes itself. Everything else of a week is the drawing.
OF_A_PAGE = {
    "wk",
    "wk-lg",
    "wk-note",
    "wk-lines",
    "wk-sw",
    "wk-pair",
    "wk-list",
    "wk-said",
    "wk-both",
    "wk-week",
    "wk-days",
    "wk-daybar",
    "wk-days-foot",
    "wk-day",
    "wk-day-b",
    "wk-day-w",
    "wk-day-all",
    "wk-dc",
    "wk-dt",
    "wk-dw",
    "wk-ds",
    "wk-dn",
    "wk-off",
}


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _markup(path: Path) -> str:
    """A template without what it says about itself."""
    return re.sub(
        r"{%\s*comment\s*%}.*?{%\s*endcomment\s*%}|{#.*?#}", "", _read(path), flags=re.DOTALL
    )


def _drawing() -> set[str]:
    style = re.sub(r"/\*.*?\*/", "", _read(STYLES / "plan-week.css"), flags=re.DOTALL)
    return {name.split("--")[0] for name in re.findall(r"\.(wk[\w-]*)", style)} - OF_A_PAGE


def test_the_names_of_the_drawing_are_known():
    drawing = _drawing()
    assert {"wk-grid", "wk-b", "wk-cd", "wk-nm", "wk-df"} <= drawing
    script = _read(SCRIPTS / "plan-week.js")
    assert not {name for name in drawing if name not in script}
    # And the other way round: a name or a value that the script gives, the style has a use for.
    style = _read(STYLES / "plan-week.css")
    given = set(NAME.findall(script))
    assert {n for n in given if not re.search(rf"(?:\.|var\(--){n}\b", style)} == set()


def test_no_other_style_says_what_a_week_looks_like():
    found = {}
    for sheet in STYLES.rglob("*.css"):
        if sheet.name == "plan-week.css":
            continue
        style = re.sub(r"/\*.*?\*/", "", _read(sheet), flags=re.DOTALL)
        found[sheet.name] = {
            name
            for name in re.findall(r"\.(wk[\w-]*)", style)
            # The key, the colour beside a name, and where a page puts a week and its days.
            if name not in {"wk-lg", "wk-sw", "wk-both", "wk-days"}
        }
    for page in (*TEMPLATES.rglob("*.html"), PICTURE):
        inside = " ".join(re.findall(r"<style.*?</style>", _markup(page), flags=re.DOTALL))
        found[page.name] = set(re.findall(r"\.(wk[\w-]*)", inside))
    assert {name: names for name, names in found.items() if names} == {}


def test_no_page_draws_a_week_itself():
    """Not in its template, and not in its script."""
    drawing = _drawing()
    found = {}
    for path in (*TEMPLATES.rglob("*.html"), PICTURE, *SCRIPTS.rglob("*.js")):
        if path.name != "plan-week.js":
            said = _markup(path) if path.suffix == ".html" else _read(path)
            found[path.name] = drawing & set(NAME.findall(said))
    assert {name: names for name, names in found.items() if names} == {}


#: What list-page.js fills beside a list. Without it that script draws nothing.
PANEL = "partials/beside.html"
#: A page with list-page.js, and what that script works on there: the panel it fills beside a list,
#: or the settings it puts away. These hold no week.
PANELS_WITHOUT_A_WEEK = {
    "advisor_inbox.html": "partials/adv_case_beside.html",
    "audit_explorer.html": "partials/audit_record.html",
    "dashboard.html": "partials/dashboard/_panel_highpriority.html",
    "people.html": "partials/person_beside.html",
    "training_letters.html": "partials/training_beside.html",
}


def test_every_page_with_a_week_loads_the_two_files_together_and_before_its_own_script():
    pages = {
        path.relative_to(TEMPLATES).as_posix(): _markup(path) for path in TEMPLATES.rglob("*.html")
    }
    # Nobody names the two files but the one part that loads them.
    assert [name for name, markup in pages.items() if "plan-week." in markup] == [FILES]
    script = {path.name for path in SCRIPTS.glob("*.js") if "PlanWeek" in _read(path)}
    script.remove("plan-week.js")
    assert len(script) >= 3

    def holds_a_week(name: str) -> bool:
        markup = pages[name]
        parts = re.findall(r'{%\s*include\s+"core/([^"]+)"', markup)
        draws = script if PANEL in parts else script - {"list-page.js"}
        return (
            "partials/week.html" in parts
            or any(f"js/{page_script}" in markup for page_script in draws)
            or any(holds_a_week(part) for part in parts)
        )

    def styles_of(name: str) -> str:
        """What the page says there itself, or the page it is made from."""
        block = re.search(r"{% block extra_css %}(.*?){% endblock", pages[name], flags=re.DOTALL)
        made_from = re.search(r'{%\s*extends\s+"core/([^"]+)"', pages[name])
        if block:
            own = block[1]
            return own.replace("{{ block.super }}", styles_of(made_from[1])) if made_from else own
        return styles_of(made_from[1]) if made_from else ""

    whole = {name for name in pages if "{% extends" in pages[name] and holds_a_week(name)}
    assert not any(map(holds_a_week, PANELS_WITHOUT_A_WEEK.values()))
    whole -= set(PANELS_WITHOUT_A_WEEK)
    assert len(whole) >= 6
    for name in sorted(whole):
        assert FILES in styles_of(name), f"{name} has a week and does not load its files"
        for tag in re.findall(r"<script\b[^>]*>", pages[name]):
            if any(f"js/{page_script}" in tag for page_script in script):
                assert re.search(r"\bdefer\b", tag), f"{name}: {tag} runs before the week's script"


def test_the_picture_loads_the_same_two_files_and_draws_with_the_chats_script():
    named = re.findall(r'(?:href|src)="/telegram/card-assets/([^"?]+)', _markup(PICTURE))
    assert {"css/plan-week.css", "js/plan-week.js"} <= set(named)
    assert named.index("css/global.css") < named.index("css/plan-week.css")
    assert named.index("js/plan-week.js") < named.index("js/page-student-advisor.js")
