"""One type scale, one control ladder, and a ratchet so the sprawl cannot regrow.

The premium UI review (2026-11) measured 759 font-size declarations with 115
distinct values in global.css alone (167 distinct sizes rendered across 403
Chrome captures), weights 650/750/850 that no loaded face has, and literal
radii from 2px to 24px beside the radius tokens. On a phone the fluid 14px root
shrank every raw rem size under its own design size: body copy rendered at
11.4px and labels at 9.8-10.9px. A codemod moved the literals onto the tokens;
these tests keep them there:

- every step of the type scale carries a px floor, so no phone renders it smaller;
- the control ladder exists, and touch redefines it once (no per-component
  media-query heights);
- raw font sizes, off-scale weights and literal radii may only become fewer;
- the global resets added with it never reach split view (owner: out of scope),
  nor the classic Timetable Workspace's measured board geometry.
"""

from __future__ import annotations

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
CSS_DIR = ROOT / "static/css"
GLOBAL = (CSS_DIR / "global.css").read_text(encoding="utf-8")

# The sheets the scale governs. Not split view's (owner: out of scope), and not
# timetable-meeting-policy.css, which split view also loads.
SHEETS = (
    "global.css",
    "bootstrap-compat.css",
    "page-exam-timetable.css",
    "page-exam-rosters.css",
    "page-sections-import.css",
    "group-availability.css",
    "timetable-graph.css",
    "page-student-feedback.css",
    "page-staff-feedback.css",
    "page-student-planner.css",
    "plan-week.css",
    "page-timetable-request.css",
    "page-section-moves.css",
    "timetable-workspace.css",
    "timetable-generate-times.css",
    "page-read-timetable.css",
    "page-people.css",
)
# Rules for split view are not counted. (The sidebar's were not either, until it took
# the steps of every other part, 2027-01-01.)
EXEMPT = re.compile(r"\.tws-")


def _root_block() -> str:
    start = GLOBAL.index("\n:root {")
    return GLOBAL[start : GLOBAL.index("\n}", start)]


def _declarations(css: str):
    """(selector, at-rules, property, value) for every declaration in a sheet."""
    css = re.sub(r"/\*.*?\*/", " ", css, flags=re.S)
    stack: list[str] = []
    buf = ""
    for ch in css:
        if ch == "{":
            stack.append(" ".join(buf.split()))
            buf = ""
        elif ch in ";}":
            decl = buf.strip()
            buf = ""
            selectors = [s for s in stack if not s.startswith("@")]
            if selectors and ":" in decl and not decl.startswith("--"):
                prop, value = decl.split(":", 1)
                yield (
                    selectors[-1],
                    [s for s in stack if s.startswith("@")],
                    prop.strip(),
                    value.strip(),
                )
            if ch == "}" and stack:
                stack.pop()
        else:
            buf += ch


def _counted():
    for name in SHEETS:
        for selector, at_rules, prop, value in _declarations(
            (CSS_DIR / name).read_text(encoding="utf-8")
        ):
            # Exempt only when EVERY selector in the list is.
            exempt = all(EXEMPT.search(s) for s in _top_level(selector))
            if exempt or any("print" in a for a in at_rules):
                continue
            yield name, selector, prop, value.replace("!important", "").strip()


def _top_level(selector_list: str) -> list[str]:
    """Split a selector list on its own commas, not those inside :where(…)."""
    parts, depth, current = [], 0, ""
    for ch in selector_list:
        depth += {"(": 1, ")": -1}.get(ch, 0)
        if ch == "," and depth == 0:
            parts.append(current)
            current = ""
        else:
            current += ch
    parts.append(current)
    return [p.strip() for p in parts if p.strip()]


def _raw_size(value: str) -> bool:
    """A literal rem/px size (or a clamp/max of them) rather than a token."""
    if "var(--text-" in value or "var(--control-fs" in value or "var(--field-fs" in value:
        return False
    return bool(re.search(r"\d(\.\d+)?(rem|px)\b", value))


def test_every_step_of_the_type_scale_has_a_px_floor() -> None:
    root = _root_block()
    floors = {
        "--text-micro": 11,
        "--text-xs": 12,
        "--text-sm": 13,
        "--text-base": 14,
        "--text-md": 16,
        "--text-lg": 18,
        "--text-xl": 20,
        "--text-display": 24,
        "--text-body": 13,
    }
    for token, px in floors.items():
        value = re.search(rf"{re.escape(token)}:\s*([^;]+);", root)
        assert value, f"{token} is missing from the first :root block"
        assert value.group(1).replace(" ", "").startswith(f"max({px}px,"), (
            f"{token} must be max({px}px, …rem): a bare rem renders under its own "
            f"size on a phone's 14px root (it is {value.group(1)!r})"
        )


def test_the_control_ladder_exists_and_touch_redefines_it_once() -> None:
    root = _root_block()
    for token, value in {
        "--control-h-sm": "28px",
        "--control-h": "32px",
        "--control-h-lg": "44px",
        "--control-fs": "var(--text-sm)",
        "--field-fs": "var(--text-sm)",
    }.items():
        assert re.search(rf"{re.escape(token)}:\s*{re.escape(value)};", root), token
    touch = re.search(
        r"@media \(max-width: 768px\), \(pointer: coarse\) \{\s*:root \{([^}]*)\}", GLOBAL
    )
    assert touch, "touch devices redefine the control ladder in one :root block"
    assert "--control-h:    44px" in touch.group(1)
    assert "--field-fs:     var(--text-md)" in touch.group(1), "16px field text: no iOS zoom"
    # The buttons and fields read the ladder; no per-component phone heights.
    assert re.search(r"html body \.btn \{[^}]*min-height:\s*var\(--control-h\);", GLOBAL)
    assert re.search(r"\.form-select \{[^}]*min-height:\s*var\(--control-h\);", GLOBAL)


def test_raw_font_sizes_only_ever_get_fewer() -> None:
    raw = [
        f"{n}: {s} {{font-size: {v}}}"
        for n, s, p, v in _counted()
        if p == "font-size" and _raw_size(v)
    ]
    # Display numerals, hero headings and glyph sizes stay fluid on purpose.
    assert len(raw) <= 9, "a new raw font-size: use a --text-* token\n" + "\n".join(raw)


def test_no_off_scale_font_weights() -> None:
    allowed = {"400", "500", "600", "700", "normal", "bold", "inherit", "bolder", "lighter"}
    found = [
        f"{n}: {s} {{font-weight: {v}}}"
        for n, s, p, v in _counted()
        if p == "font-weight" and v not in allowed
    ]
    # The shorthand too: `font: 750 .88rem/1.2 …` slipped past the weight sweep once.
    found += [
        f"{n}: {s} {{font: {v}}}"
        for n, s, p, v in _counted()
        if p == "font"
        and re.match(r"(italic\s+)?(\d{3})\b", v)
        and re.match(r"(italic\s+)?(\d{3})\b", v).group(2) not in allowed
    ]
    assert found == [], "weights are 400/500/600/700 (Inter has no 650/750/850):\n" + "\n".join(
        found
    )


def test_literal_radii_only_ever_get_fewer() -> None:
    literal = [
        f"{n}: {s} {{{p}: {v}}}"
        for n, s, p, v in _counted()
        if p.endswith("radius")
        and "var(" not in v
        and "calc(" not in v
        # in px: a 0.5rem radius is 8px, not 0.5
        and any(
            float(x) * (16 if unit == "rem" else 1) > 3.5
            for x, unit in re.findall(r"(\d+(?:\.\d+)?)(px|rem)", v)
        )
    ]
    assert len(literal) == 0, "a new literal radius: use a --radius-* token\n" + "\n".join(literal)


def test_the_global_resets_never_reach_split_or_the_workspace_board() -> None:
    reset = re.search(
        r"([^{}]*)\{\s*box-sizing: border-box;\s*\}", GLOBAL[GLOBAL.index("/* Box model:") :]
    )
    assert reset, "the box-sizing reset is where its comment says"
    selectors = _top_level(re.sub(r"/\*.*?\*/", "", reset.group(1), flags=re.S))
    assert len(selectors) == 3, f"the element, ::before and ::after: {selectors}"
    for selector in selectors:  # every one of them, not just the first
        for excluded in (":not(.tws-root)", ":not(#twWorkspace, #twWorkspace *)"):
            assert excluded in selector, f"{selector!r} must exclude {excluded}"
        assert selector.count(":where(") >= 2, (
            "zero specificity: any component's own box-sizing wins"
        )
    # The control font, link, checkbox and strong defaults are zero-specificity
    # and skip split view.
    for marker in (
        ":where(input, select, textarea)",
        ":where(a:not([class]))",
        ':where(input[type="checkbox"], input[type="radio"])',
        ":where(b, strong)",
    ):
        line = next(text for text in GLOBAL.splitlines() if marker in text)
        assert ":where(body:not(.tws-root))" in line, line
    # Split view keeps the old fluid clamp: the page's own size is scoped away from it.
    assert "body.tws-root { font-size: clamp(0.8125rem, 0.742rem + 0.19vw, 0.9375rem); }" in GLOBAL


def _rule(selector: str) -> str:
    """The declarations of the first rule written as `<selector> {`."""
    at = GLOBAL.index(selector + " {")
    return GLOBAL[at : GLOBAL.index("}", at)]


def _tokens(declarations: str) -> dict[str, str]:
    return dict(re.findall(r"(--[\w-]+):\s*([^;]+);", declarations))


ARABIC = 'html[dir="rtl"]:not(:has(> body.tws-root))'
HELD = 'html[dir="rtl"] :where(.tw-header, .tw-cmd-bar, .tw-stats, .tw-panel-tabs, .tw-grid-table,'
TOUCH = "@media (max-width: 768px), (pointer: coarse) {\n  "


def test_the_root_is_the_fluid_clamp_and_not_a_step_of_the_scale() -> None:
    """html's own size is what every rem multiplies: 14px at 375px wide to 16px
    at 1440px. The premium review's codemod (#250) rewrote the clamp as
    var(--text-md), which fixed the root at 16px and moved split view (owner:
    unchanged) at every width under 1440px -- and an Arabic --text-md would have
    grown every rem on the page."""
    assert re.search(
        r"--text-root:\s*clamp\(0\.875rem, 0\.831rem \+ 0\.19vw, 1rem\);", _root_block()
    )
    html = re.search(r"\nhtml \{([^}]*)\}", GLOBAL)
    assert html, "the html rule"
    assert re.search(r"font-size:\s*var\(--text-root\);", html.group(1)), html.group(1)
    assert GLOBAL.count("--text-root:") == 1, "no language or page redefines the root"


def test_arabic_has_its_own_steps_on_every_page_but_split() -> None:
    """Noto Naskh Arabic draws its letters smaller than Inter at the same size (a letter
    body of 48px at 100px where Inter's x-height is 55px), so every step is about 15%
    larger in Arabic. They are set on <html>, the element the aliases are computed on,
    and kept off split view by that page's body class."""
    tokens = _tokens(_rule(ARABIC))
    steps = {
        "--fs-floor": "12.5px",
        "--text-micro": "max(12.5px,",
        "--text-xs": "max(13.5px,",
        "--text-sm": "max(15px,",
        "--text-base": "max(16px,",
        "--text-md": "max(18px,",
        "--text-lg": "max(20px,",
        "--text-xl": "max(22px,",
        "--text-body": "max(15px,",
        "--control-fs-sm": "var(--text-xs)",
        "--control-fs": "var(--text-sm)",
        "--field-fs-sm": "var(--text-xs)",
        "--field-fs": "var(--text-sm)",
    }
    for token, start in steps.items():
        assert tokens.get(token, "").startswith(start), (token, tokens.get(token))
    assert set(tokens) == set(steps), set(tokens) ^ set(steps)
    # The one large answer of a page and the root are the same in both languages.
    for token in ("--text-display", "--text-root"):
        assert token not in tokens, token
    # Each step is larger than the Latin one it stands for.
    root = _tokens(_root_block())
    for token in (name for name in steps if name.startswith("--text-")):
        latin, arabic = (
            float(re.match(r"max\(([\d.]+)px", v)[1]) for v in (root[token], tokens[token])
        )
        assert 1.09 <= arabic / latin <= 1.16, (token, latin, arabic)
    # A phone or tablet keeps 16px field text (no iOS zoom): the :root touch
    # block is less specific than the Arabic one, so it is restated.
    touch = _tokens(GLOBAL[GLOBAL.index(TOUCH + ARABIC) :].split("}", 1)[0])
    assert touch == {
        "--field-fs": "max(16px, 1rem)",
        "--field-fs-sm": "max(16px, 1rem)",
        "--text-body": "max(16px, 1rem)",
    }, touch


def test_the_held_zones_keep_todays_arabic_sizes() -> None:
    """The workspace's chrome (a 170px budget, already 170px in Arabic) and board
    grid, and the exam builder's grid, toolbar and fixed-height chips keep their
    sizes until those pages are drawn again. A token computed on <html> arrives as
    a finished value, so every one the Arabic scale moves is restated."""
    held_at = GLOBAL.index(HELD)
    selectors = GLOBAL[held_at : GLOBAL.index("{", held_at)]
    for zone in (
        ".tw-header", ".tw-cmd-bar", ".tw-stats", ".tw-panel-tabs", ".tw-grid-table", "#twWorkspace",
        "#schedGrid", ".et-edit-controls", "#progList", "#secList",
        ".audit-table", ".tg-shell",
    ):  # fmt: skip
        assert zone in selectors, zone
    held = _tokens(GLOBAL[held_at : GLOBAL.index("}", held_at)])
    assert set(_tokens(_rule(ARABIC))) <= set(held), "every Arabic step is restated"
    assert held == {
        "--fs-floor": "12px",
        "--text-micro": "max(12px, 0.75rem)",
        "--text-2xs": "var(--text-micro)",
        "--fs-sm": "var(--text-micro)",
        "--text-xs": "max(12px, 0.75rem)",
        "--text-sm": "max(13px, 0.8125rem)",
        "--text-base": "max(14px, 0.875rem)",
        "--text-md": "max(16px, 1rem)",
        "--text-lg": "max(18px, 1.125rem)",
        "--text-xl": "max(20px, 1.25rem)",
        "--text-body": "max(14px, 0.9375rem)",
        "--control-fs-sm": "var(--text-sm)",
        "--control-fs": "var(--text-base)",
        "--field-fs-sm": "var(--text-sm)",
        "--field-fs": "var(--text-base)",
    }
    touch = _tokens(GLOBAL[GLOBAL.index(TOUCH + HELD) :].split("}", 1)[0])
    assert touch == {"--field-fs": "var(--text-md)", "--field-fs-sm": "var(--text-md)"}, touch
    # A size inherited from outside a zone arrives finished, so each zone that
    # inherits its text gets the size it inherited before, at zero specificity
    # (any size a component gives the zone itself still wins).
    inherited = {
        "var(--text-body)": (".tw-header", ".tw-stats", ".tw-grid-table", ".tg-shell"),
        "var(--text-base)": ("#schedGrid", ".et-edit-controls", "#progList", "#secList"),
    }
    for size, zones in inherited.items():
        rule = re.search(
            r':where\(html\[dir="rtl"\]\) :where\(([^{]*)\) \{\s*font-size: '
            + re.escape(size)
            + r";\s*\}",
            GLOBAL,
        )
        assert rule, f"the zones that inherit {size}"
        for zone in zones:
            assert zone in rule.group(1), (size, zone)


def test_the_phone_drawer_sizes_name_the_menu_and_no_other_part() -> None:
    """Every selector in the phone drawer's section, from its heading to the next
    section's, is a part of the menu: its touch sizes are for the drawer only."""
    start = GLOBAL.index("/* ── The phone: a drawer, opened from the bar")
    end = GLOBAL.rindex("/*", start, GLOBAL.index("GO TO A PAGE", start))
    section = re.sub(r"/\*.*?\*/", " ", GLOBAL[start:end], flags=re.S)
    selectors = {
        part for selector, _, _, _ in _declarations(section) for part in _top_level(selector)
    }
    assert len(selectors) >= 40, sorted(selectors)
    scope = re.compile(
        r"(:root$|\.sidebar(-toggle|-backdrop)?(?![\w-])|\.sidebar-toggle-(icon|dot)|\.sb-|"
        r"\.nav-find-kbd|\.more-title|\.has-tabbar |:is\(\.logo-title)"
    )
    strays = [
        s
        for s in selectors
        if s not in ("from", "to") and not scope.match(s.removeprefix('html[dir="rtl"] '))
    ]
    assert strays == [], strays
    # A browser cannot tell 100dvh from 100vh without a phone's toolbar, so
    # the visible-height rule is held here: without it a phone's toolbar
    # covers the drawer's foot.
    drawer = re.search(r"\n  \.sidebar \{([^}]*)\}", section)
    assert drawer and re.search(r"height:\s*100dvh;", drawer[1]), "the drawer is 100dvh"


def test_the_naskh_face_is_every_pages_and_the_control_ladder_is_one() -> None:
    """Owner, 2026-12-09: Arabic is set in Noto Naskh Arabic on every page. Latin is Inter
    (2027-01-01: the serif of the page titles and the mono of the codes are gone)."""
    root = _tokens(_root_block())
    for face in ("--font-body", "--font-mono"):
        assert "'Noto Naskh Arabic'" in root[face], face
        assert GLOBAL.count(f"{face}:") == 1, f"no page or language redefines {face}"
    assert root["--font-body"].startswith("'Inter', 'Inter Stand-in', "), root["--font-body"]
    assert "--font-serif" not in GLOBAL
    # Naskh draws Latin letters too: a code must reach a monospace first.
    assert root["--font-mono"].endswith("monospace, 'Noto Naskh Arabic'"), root["--font-mono"]
    code = re.sub(r"/\*.*?\*/", "", GLOBAL, flags=re.S)
    for gone in ("Kufi", "JetBrains", "DM Serif"):
        assert gone not in code, f"{gone} is neither loaded nor named"
    # One height of a control on a desktop and one under a finger, on every page.
    assert GLOBAL.count("--control-h:") == 2, "the ladder, and its touch sizes"
