"""The design system must decide what a button looks like — not the browser.

`html body .btn` once shaped every button (font, radius, padding) and gave none a
background, so a `.btn` with no variant rendered the browser's own `ButtonFace`:
a flat grey slab that ignored the theme and read as disabled. A class,
`btn-neutral`, was the answer, and a list of some 130 controls in this file saw to
it that each of them carried it.

Since 2027-01-01 the base rule IS the neutral button: white, a hairline round it,
its own word inside. No control can be forgotten any more, so the list is gone;
`btn-neutral` says on purpose what `btn` is anyway. What the first attempt at such
a base rule broke is held here instead: a link and a ghost stay without a surface,
and a filled button keeps its own.

A button is known by its word, so its edge may be quiet (WCAG 1.4.11 asks 3:1 only
of what nothing else shows). It has to be there all the same: at rest, under the
pointer, with the focus, and when the button cannot be pressed.
"""

from __future__ import annotations

import os
import pathlib
import re

os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "1")

import pytest
from django.conf import settings
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import Client
from django.urls import reverse

from core.models import Student
from core.services.rbac import ensure_role_groups

playwright_api = pytest.importorskip("playwright.sync_api")
sync_playwright = playwright_api.sync_playwright

STUDENT = 7003001
ROOT = pathlib.Path(settings.BASE_DIR)

#: Chromium's `ButtonFace` in its light and dark UA themes — the exact values the
#: defect produced.
USER_AGENT_BUTTON_FACES = {"rgb(240, 240, 240)", "rgb(107, 107, 107)"}

#: The hairline round a button against what the button stands on: quiet on purpose,
#: and still to be seen.
MIN_EDGE = 1.25
#: WCAG 1.4.3 for normal text.
MIN_TEXT = 4.5
#: A button that cannot be pressed: WCAG asks nothing of its words, its readers do.
MIN_OFF = 3


def _class_attributes(path: pathlib.Path):
    """Every `class="…"` in a file, TOKENISED. Never a regex over the attribute:
    `\\bbtn\\b` matches inside `btn-circle`, which is how the original scope came
    out five times too large."""
    text = path.read_text(encoding="utf-8")
    for match in re.finditer(r"""class=(["'])(.*?)\1""", text):
        yield match, text, match.group(2).split()


#: `btn-*` tokens that shape a control without giving it a surface: a size
#: (`btn-sm`), a square icon shape (`btn-icon`) and the caret half of a split
#: button (`btn-split-caret`). They have CSS rules, so without this list a
#: `btn btn-icon` would count as a variant that brings its own fill and pass
#: while rendering the browser's ButtonFace grey.
SURFACELESS_MODIFIERS = ("btn-sm", "btn-neutral", "btn-icon", "btn-split-caret")

#: Every colour function a computed `box-shadow` can contain, with its alpha.
#: Chromium serialises this project's `color-mix` results as `color(srgb r g b / a)`
#: and everything else as `rgb()`/`rgba()`, so both forms have to be read.
_SHADOW_COLOUR = re.compile(r"(?:rgba?|color|hsla?)\(([^)]*)\)")


def _layers(box_shadow: str) -> list[dict]:
    """One entry per box-shadow layer: its colour alpha, spread, and insetness."""
    if not box_shadow or box_shadow == "none":
        return []
    out = []
    for layer in re.split(r",(?![^(]*\))", box_shadow):
        colour = _SHADOW_COLOUR.search(layer)
        alpha = 1.0
        if colour:
            numbers = [float(n) for n in re.findall(r"[\d.]+", colour.group(1))]
            # rgba(r, g, b, a) and color(srgb r g b / a) both put alpha fourth.
            alpha = numbers[3] if len(numbers) >= 4 else 1.0
        lengths = [float(n) for n in re.findall(r"(-?[\d.]+)px", layer)]
        out.append(
            {
                "alpha": alpha,
                "spread": lengths[3] if len(lengths) >= 4 else 0.0,
                "inset": "inset" in layer,
                "raw": layer.strip(),
            }
        )
    return out


def _ring_alpha(box_shadow: str) -> float:
    """The alpha of the OUTER ring — the widest-spread outset layer.

    Not the strongest alpha anywhere in the shadow: both focus levels contain an
    opaque 2px gap layer, so a `max()` over every layer reads 1.0 for both and
    cannot tell them apart. What the contract distinguishes is the ring itself.
    """
    outset = [layer for layer in _layers(box_shadow) if not layer["inset"]]
    if not outset:
        return 0.0
    return max(outset, key=lambda layer: layer["spread"])["alpha"]


#: Whether a control has an edge of its own, in the page.
EDGE = """(node) => {
  const cs = getComputedStyle(node);
  const colour = (cs.borderTopColor.match(/[\\d.]+/g) || []).map(Number);
  return cs.borderTopStyle === 'solid' && parseFloat(cs.borderTopWidth) >= 1
    && (colour.length < 4 || colour[3] > 0);
}"""


def _contrast(one: str, other: str) -> float:
    """Two opaque `rgb()` colours, as the browser writes them."""

    def luminance(colour: str) -> float:
        channels = [float(n) / 255 for n in re.findall(r"[\d.]+", colour)[:3]]
        r, g, b = (c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    light, dark = sorted((luminance(one), luminance(other)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def _stylesheet() -> str:
    return "".join(
        (ROOT / "static/css" / name).read_text(encoding="utf-8")
        for name in ("global.css", "bootstrap-compat.css")
    )


def test_an_answer_that_could_not_help_offers_the_adviser_first():
    """The button that passes a question on is the filled one only when the answer itself says
    that somebody should look at it."""
    js = (ROOT / "static/js/page-student-advisor.js").read_text(encoding="utf-8")
    assert "'btn btn-sm sa-escalate-btn' + (wanted ? ' btn-primary' : ' btn-neutral')" in js


def test_no_btn_neutral_reached_a_control_that_owns_a_surface():
    """`.btn-link`, `.btn-close` and the filled variants bring their own
    background. The neutral class must not be on them: that is the interaction the
    explicit-class design exists to make impossible."""
    css = _stylesheet()

    def has_rule(cls: str) -> bool:
        return re.search(r"\." + re.escape(cls) + r"(?![\w-])", css) is not None

    wrong = []
    for root in ("core/templates", "static/js"):
        for path in sorted((ROOT / root).rglob("*")):
            if path.suffix not in {".html", ".js"} or not path.is_file():
                continue
            for match, text, classes in _class_attributes(path):
                if "btn-neutral" not in classes:
                    continue
                clashing = [
                    c
                    for c in classes
                    if c.startswith("btn-") and c not in SURFACELESS_MODIFIERS and has_rule(c)
                ]
                if clashing:
                    wrong.append(
                        f"{path.relative_to(ROOT)}:"
                        f"{text[: match.start()].count(chr(10)) + 1} {clashing}"
                    )
    assert not wrong, f"btn-neutral on controls that already have a surface: {wrong}"


def test_the_base_button_rule_is_the_neutral_button():
    css = (ROOT / "static/css/global.css").read_text(encoding="utf-8")
    base = re.search(r"html body \.btn \{(.*?)\n\}", css, re.S)
    assert base, "the base rule moved; this guard is blind"
    body = re.sub(r"\s+", " ", base.group(1))
    assert "background: var(--btn-neutral-bg);" in body, body
    assert "color: var(--btn-neutral-text);" in body, body
    assert "border: 1px solid var(--btn-neutral-border) !important;" in body, body
    # Not `!important`: what owns a surface, or has none, says so in a rule of its own.
    assert "var(--btn-neutral-bg) !important" not in body, body


# ── the browser acceptance matrix ────────────────────────────────

#: What a button stands on: the page, an answer of the assistant, a pressed or chosen
#: part, and what floats over the page (a menu, a dialog).
SURFACES = {
    "page": "var(--bg)",
    "surface": "var(--surface)",
    "second surface": "var(--surface-2)",
    "floating": "var(--float)",
}

PROBE = """
({theme, surfaces, shapes}) => {
  document.documentElement.setAttribute('data-theme', theme);
  const parse = (s) => { const n = (s.match(/[\\d.]+/g) || [0,0,0,1]).map(Number);
                         return [n[0]||0, n[1]||0, n[2]||0, n.length > 3 ? n[3] : 1]; };
  const over = (fg, bg) => fg.slice(0,3).map((c,i) => c*fg[3] + bg[i]*(1-fg[3]));
  const lum = (c) => { const [r,g,b] = c.map(v => { v/=255;
      return v <= 0.03928 ? v/12.92 : Math.pow((v+0.055)/1.055, 2.4); });
      return 0.2126*r + 0.7152*g + 0.0722*b; };
  const ratio = (a,b) => { const l = [lum(a), lum(b)].sort((x,y) => y-x);
                           return +((l[0]+0.05)/(l[1]+0.05)).toFixed(2); };

  const host = document.querySelector('.sa-main') || document.body;
  const made = [];
  const opaque = (expr) => {
    const probe = document.createElement('div');
    probe.style.backgroundColor = expr;
    host.appendChild(probe); made.push(probe);
    const c = parse(getComputedStyle(probe).backgroundColor);
    // A translucent surface token composites over the page background.
    const page = parse(getComputedStyle(document.body).backgroundColor);
    return c[3] === 1 ? c.slice(0,3) : over(c, page[3] === 1 ? page.slice(0,3) : [255,255,255]);
  };

  const out = {theme, screenLoaded: !!document.querySelector('.sa-main .va-chat'), surfaces: {}};
  for (const [label, expr] of Object.entries(surfaces)) {
    const backdrop = opaque(expr);
    const panel = document.createElement('div');
    panel.style.backgroundColor = 'rgb(' + backdrop.map(Math.round).join(',') + ')';
    host.appendChild(panel); made.push(panel);

    out.surfaces[label] = {};
    for (const cls of shapes) {
      const b = document.createElement('button');
      b.className = cls; b.textContent = 'probe';
      panel.appendChild(b);
      const cs = getComputedStyle(b);
      const fill = over(parse(cs.backgroundColor), backdrop);
      const text = over(parse(cs.color), fill);
      const edge = parse(cs.borderTopColor);
      const drawn = cs.borderTopStyle === 'solid' && parseFloat(cs.borderTopWidth) >= 1 && edge[3] > 0;
      out.surfaces[label][cls] = {
        background: cs.backgroundColor, ink: cs.color, border: cs.borderTopColor,
        edge: drawn ? ratio(over(edge, fill), backdrop) : null,
        textOnFill: ratio(text, fill),
      };
      b.remove();
    }
  }
  made.forEach((n) => n.remove());
  return out;
}
"""


class ButtonSurfaceTests(StaticLiveServerTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls._pw = sync_playwright().start()
        cls.browser = cls._pw.chromium.launch()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.browser.close()
        cls._pw.stop()
        super().tearDownClass()

    def _page(self):
        from core.services import student_otp

        ensure_role_groups()
        Student.objects.get_or_create(
            student_id=STUDENT, defaults={"name": "S", "program": "AI", "section": "M"}
        )
        client = Client()
        client.force_login(student_otp.provision_student_user(STUDENT))
        context = self.browser.new_context()
        context.add_cookies(
            [
                {
                    "name": "sessionid",
                    "value": client.cookies["sessionid"].value,
                    "url": self.live_server_url,
                }
            ]
        )
        self.addCleanup(context.close)
        page = context.new_page()
        page.goto(f"{self.live_server_url}{reverse('student_advisor')}")
        page.wait_for_load_state("networkidle")
        return page

    def _probe(self, page, theme, shapes):
        seen = page.evaluate(PROBE, {"theme": theme, "surfaces": SURFACES, "shapes": shapes})
        # Seven of eight tests in an earlier version of this file passed on the
        # LOGIN page. A redirect to login was invisible to all of them.
        assert seen["screenLoaded"], "the adviser screen did not render; this asserts nothing"
        return seen

    def _focus_state(self, page, *, via: str) -> dict:
        """Focus a fresh probe by one modality and read what it got."""
        page.evaluate(
            """() => {
              const probe = document.createElement('button');
              probe.className = 'btn btn-neutral';
              probe.textContent = 'focus probe';
              document.body.insertBefore(probe, document.body.firstChild);
            }"""
        )
        if via == "keyboard":
            reached = False
            for _ in range(10):
                page.keyboard.press("Tab")
                if page.evaluate("() => document.activeElement.textContent === 'focus probe'"):
                    reached = True
                    break
            assert reached, "the probe was never reached by keyboard; this asserts nothing"
        else:
            page.locator("button.btn-neutral", has_text="focus probe").click()
        page.wait_for_timeout(350)  # a button's shadow and colours change over .12s
        state = page.evaluate(
            """() => {
              const el = document.activeElement;
              return {isProbe: el.textContent === 'focus probe',
                      focusVisible: el.matches(':focus-visible'),
                      shadow: getComputedStyle(el).boxShadow};
            }"""
        )
        state["edge"] = page.locator("button.btn-neutral", has_text="focus probe").evaluate(EDGE)
        assert state["isProbe"], f"the {via} did not leave focus on the probe"
        return state

    # ── the matrix: four surfaces x two themes ──────────────────
    def test_the_neutral_button_is_seen_and_read_on_every_surface(self):
        page = self._page()
        for theme in ("light", "dark"):
            seen = self._probe(page, theme, ["btn", "btn btn-neutral"])
            for surface, shapes in seen["surfaces"].items():
                plain, named = shapes["btn"], shapes["btn btn-neutral"]
                assert plain == named, f"{theme}/{surface}: btn {plain}, btn-neutral {named}"
                assert named["background"] not in USER_AGENT_BUTTON_FACES, (theme, surface, named)
                assert named["edge"] is not None, f"{theme}/{surface}: no edge {named}"
                assert named["edge"] >= MIN_EDGE, f"{theme}/{surface}: edge {named}"
                assert named["textOnFill"] >= MIN_TEXT, f"{theme}/{surface}: text {named}"

    def test_every_control_type_gets_the_same_neutral_treatment(self):
        """The older names of the neutral button (an outline, a second choice, an export)
        and its small size are drawn as it is."""
        shapes = [
            "btn btn-neutral",
            "btn btn-neutral btn-sm",
            "btn btn-neutral btn-sm sa-fb-btn",
            "btn btn-secondary",
            "btn btn-outline-primary",
            "btn btn-outline-secondary btn-sm",
            "btn btn-export",
        ]
        page = self._page()
        for theme in ("light", "dark"):
            seen = self._probe(page, theme, shapes)
            for surface, measured in seen["surfaces"].items():
                looks = {(m["background"], m["ink"], m["border"]) for m in measured.values()}
                assert len(looks) == 1, f"{theme}/{surface}: {len(looks)} looks {measured}"

    def test_the_variants_that_own_a_surface_are_untouched(self):
        """`.btn-link` and `.btn-close` are deliberately surface-less; the filled
        variants bring their own. The first base rule with a surface took the link
        variant's colour away in dark mode."""
        page = self._page()
        for theme in ("light", "dark"):
            seen = self._probe(
                page, theme, ["btn btn-primary", "btn btn-danger", "btn btn-link", "btn-close"]
            )
            for surface, measured in seen["surfaces"].items():
                assert measured["btn btn-link"]["background"] == "rgba(0, 0, 0, 0)", (
                    theme,
                    surface,
                    measured["btn btn-link"],
                )
                assert (
                    measured["btn-close"]["background"] != measured["btn btn-primary"]["background"]
                )
                for filled in ("btn btn-primary", "btn btn-danger"):
                    assert measured[filled]["background"] not in USER_AGENT_BUTTON_FACES

    def test_a_real_adviser_control_is_neutral_inside_its_own_bubble(self):
        """The measurement on the actual screen rather than on a probe: the
        feedback buttons are appended into `.va-bubble`, which is the surface that
        made the first attempt invisible."""
        page = self._page()
        measured = page.evaluate(
            """() => {
              const bubble = document.createElement('div');
              bubble.className = 'va-bubble';
              (document.querySelector('.sa-main') || document.body).appendChild(bubble);
              const b = document.createElement('button');
              b.className = 'btn btn-neutral btn-sm sa-fb-btn';
              b.textContent = 'Yes';
              bubble.appendChild(b);
              const cs = getComputedStyle(b);
              const out = {
                bubble: getComputedStyle(bubble).backgroundColor,
                button: cs.backgroundColor,
                edge: [cs.borderTopStyle, cs.borderTopWidth, cs.borderTopColor],
              };
              bubble.remove();
              return out;
            }"""
        )
        assert measured["button"] != measured["bubble"], (
            f"the control is the same colour as its bubble: {measured}"
        )
        assert measured["edge"][:2] == ["solid", "1px"], measured

    def test_the_generated_controls_still_carry_the_class_once_rendered(self):
        """The structural guard reads the CONSTRUCTOR. That is not the same claim:
        `el('button', 'btn btn-neutral …')` can be perfectly correct while a later
        `className =`, `classList.remove` or `setAttribute('class', …)` strips it
        before the student ever sees the control.

        So the four are rendered through the real code path — a stored turn, loaded
        by the real endpoint — and read off the live DOM."""
        from unittest import mock

        from core.models import AdvisorConversation, RateLimitBucket

        page = self._page()
        conversation = AdvisorConversation.objects.create(student_id=STUDENT)
        with mock.patch(
            "core.services.student_advisor_v2.answer_student_advisor",
            return_value={
                "ok": True,
                "answer": "الحد الأقصى خمسة انسحابات.",
                "model": "stub",
                "citations": [],
                "cited_policy_ids": [],
                "agent": {"loop_used": True, "policy_grounding": "retrieved"},
            },
        ):
            from django.test import Client

            from core.services import student_otp

            client = Client()
            client.force_login(student_otp.provision_student_user(STUDENT))
            response = client.post(
                reverse("advisor_conversation_send", args=[conversation.id]),
                data='{"message": "كم مرة؟"}',
                content_type="application/json",
            )
        assert response.status_code == 201, response.content
        RateLimitBucket.objects.all().delete()

        page.goto(f"{self.live_server_url}{reverse('student_advisor')}?c={conversation.id}")
        page.wait_for_selector(".sa-feedback .sa-fb-btn")

        rendered = page.evaluate(
            """() => {
              const seen = {};
              for (const name of ['sa-fb-btn', 'sa-fb-reason', 'sa-retry', 'sa-escalate-btn']) {
                const el = document.querySelector('.' + name);
                seen[name] = el ? {classes: Array.from(el.classList)} : null;
              }
              return seen;
            }"""
        )
        # `sa-fb-reason` and `sa-retry` only exist after a negative rating or a
        # failed turn, so absence is expected; presence without the class is not.
        for name, state in rendered.items():
            if state is None:
                continue
            assert "btn-neutral" in state["classes"], (
                f"{name} lost btn-neutral between its constructor and the DOM: {state}"
            )
            assert page.locator("." + name).first.evaluate(EDGE), f"{name} has no edge: {state}"
        assert rendered["sa-fb-btn"] is not None, "no rating button rendered; this asserts nothing"
        assert rendered["sa-escalate-btn"] is not None, "no escalate button rendered"

    # ── interaction ─────────────────────────────────────────────
    def test_focus_is_visible_to_the_mouse_and_stronger_to_the_keyboard(self):
        """Two levels. The old ring was 50%-alpha teal at 1.9–2.1:1; dropping
        `:focus` entirely then left `page-student-planner.js`'s deliberate focus
        moves with no indicator at all."""
        # ONE PAGE PER MODALITY. The two measurements interfere in both orders:
        # clicking moves the sequential-focus starting point onto the probe so a
        # later Tab goes past it, and Chromium keeps `:focus-visible` on after a
        # click when the previous interaction was keyboard. A fresh page for each
        # is the only way to measure what a real user of that modality gets.
        keyboard = self._focus_state(self._page(), via="keyboard")
        assert keyboard["focusVisible"], "the probe never took keyboard focus"

        mouse = self._focus_state(self._page(), via="mouse")
        assert not mouse["focusVisible"], "a mouse click set :focus-visible"
        assert mouse["shadow"] != "none", "a programmatic/mouse focus shows nothing"

        # Comparing the whole box-shadow STRING is not the contract, and a mutant
        # that gave `:focus-visible` the same 65% teal as `:focus` survived it. What
        # the contract says is that the keyboard ring is the stronger of the two, so
        # measure the ring's own alpha: `var(--teal)` is opaque, the mouse ring's
        # `color-mix(… 65%, transparent)` is not.
        for label, state in (("keyboard", keyboard), ("mouse", mouse)):
            assert state["edge"], f"{label} focus took the button's edge away: {state}"

        mouse_max, keyboard_max = (
            _ring_alpha(mouse["shadow"]),
            _ring_alpha(keyboard["shadow"]),
        )
        assert keyboard_max > mouse_max, (
            f"the keyboard ring is not stronger than the mouse ring: "
            f"{keyboard_max} vs {mouse_max} — {keyboard['shadow']!r} vs {mouse['shadow']!r}"
        )
        assert keyboard_max == 1, f"the keyboard ring is not fully opaque: {keyboard['shadow']!r}"

    def test_the_pointer_is_answered_and_the_edge_stays(self):
        page = self._page()
        page.evaluate(
            """() => {
              const b = document.createElement('button');
              b.className = 'btn btn-neutral';
              b.id = 'hover-probe';
              b.textContent = 'hover probe';
              document.body.insertBefore(b, document.body.firstChild);
            }"""
        )
        probe = page.locator("#hover-probe")
        fill = "n => getComputedStyle(n).backgroundColor"
        resting = probe.evaluate(fill)
        probe.hover()
        page.wait_for_timeout(350)
        assert probe.evaluate(fill) != resting, "the button does not answer the pointer"
        assert probe.evaluate(EDGE), "the pointer took the button's edge away"

    def test_a_control_disabled_BY_CLASS_does_not_look_focused(self):
        """The `disabled` ATTRIBUTE is not the case worth testing: HTML makes such
        an element unfocusable, so `.focus()` is a no-op and no rule can fire. An
        earlier version of this test used it and a mutant deleting the guard
        survived — the test was asserting something that cannot happen.

        `class="btn disabled"` IS focusable. That is why the stylesheet carries both
        selectors, and it is the only one a test can prove."""
        page = self._page()
        measured = page.evaluate(
            """() => {
              const b = document.createElement('button');
              b.className = 'btn btn-neutral disabled';
              b.textContent = 'off';
              document.body.insertBefore(b, document.body.firstChild);
              const look = () => { const cs = getComputedStyle(b);
                return [cs.boxShadow, cs.backgroundColor, cs.borderTopStyle, cs.borderTopColor, cs.color]; };
              const resting = look();
              b.focus();
              const focusable = document.activeElement === b;
              const focused = look();
              b.remove();
              const live = document.createElement('button');
              live.className = 'btn btn-neutral';
              document.body.insertBefore(live, document.body.firstChild);
              const on = [getComputedStyle(live).backgroundColor, getComputedStyle(live).color];
              live.remove();
              return {resting, focused, on, focusable};
            }"""
        )
        assert measured["focusable"], (
            "a .disabled control could not take focus, so this proves nothing"
        )
        _, fill, edge, _, ink = measured["resting"]
        # It is seen to be off, its words weaker than a live button's and still to be read …
        assert [fill, ink] != measured["on"] and ink != measured["on"][1], measured
        assert _contrast(ink, fill) >= MIN_OFF, measured
        # … it is still recognisably a button …
        assert edge == "solid", measured
        # … and it does not put on the keyboard-focus presentation.
        assert measured["focused"] == measured["resting"], (
            f"focusing a disabled control changed how it looks: {measured}"
        )
        assert _ring_alpha(measured["focused"][0]) == 0.0, measured

    def test_disabled_buttons_keep_their_edge_in_both_themes(self):
        # A disabled "Insert sections" was once borderless red text beside a solid
        # button (UI review 3).
        page = self._page()
        for theme in ("light", "dark"):
            states = page.evaluate(
                """([theme, edge]) => {
                  const hasEdge = eval(edge);
                  document.documentElement.setAttribute('data-theme', theme);
                  return ['btn-neutral', 'btn-outline-primary', 'btn-outline-danger'].flatMap(variant =>
                    [false, true].map(byClass => {
                      const b = document.createElement('button');
                      b.className = 'btn ' + variant + (byClass ? ' disabled' : '');
                      b.disabled = !byClass;
                      b.textContent = 'disabled';
                      document.body.appendChild(b);
                      const resting = [hasEdge(b), getComputedStyle(b).boxShadow];
                      b.focus();
                      const focused = [hasEdge(b), getComputedStyle(b).boxShadow];
                      b.remove();
                      return {variant, byClass, resting, focused};
                    }));
                }""",
                [theme, EDGE],
            )
            assert len(states) == 6, states
            for state in states:
                assert state["resting"][0], (theme, state)
                assert state["focused"] == state["resting"], (theme, state)

    def test_the_primary_button_still_shows_a_ring(self):
        """The focus gap is `--surface`, not `--card`, so the ring survives on a
        saturated fill instead of being swallowed by it."""
        page = self._page()
        measured = page.evaluate(
            """() => {
              const b = document.createElement('button');
              b.className = 'btn btn-primary';
              b.textContent = 'send';
              document.body.insertBefore(b, document.body.firstChild);
              const resting = getComputedStyle(b).boxShadow;
              b.focus();
              const focused = getComputedStyle(b).boxShadow;
              b.remove();
              return {resting, focused};
            }"""
        )
        assert measured["focused"] != measured["resting"], measured

    def test_the_second_surface_is_a_second_surface(self):
        """`--surface-2` aliased to `--surface` is the same surface-on-surface
        defect as the button had. `.sa-escalate.is-prominent` — the panel whose
        whole job is to stand out when the adviser abstains — sits inside a
        `.va-bubble` that IS `var(--surface)`, so the collapse takes it to 1.00:1
        and leaves a 1.19:1 border as the only cue."""
        page = self._page()
        measured = page.evaluate(
            """() => {
              const bubble = document.createElement('div');
              bubble.className = 'va-bubble';
              (document.querySelector('.sa-main') || document.body).appendChild(bubble);
              const read = (cls) => {
                const el = document.createElement('div');
                el.className = cls;
                bubble.appendChild(el);
                const bg = getComputedStyle(el).backgroundColor;
                el.remove();
                return bg;
              };
              const out = {
                bubble: getComputedStyle(bubble).backgroundColor,
                prominent: read('sa-escalate is-prominent'),
                caseCard: read('sa-case'),
              };
              bubble.remove();
              return out;
            }"""
        )
        assert measured["prominent"] != measured["bubble"], (
            f"the prominent panel is the same colour as its bubble: {measured}"
        )
        assert measured["caseCard"] != measured["bubble"], measured

    # ── navigation ──────────────────────────────────────────────
    def test_the_active_conversation_is_distinguishable_without_font_weight(self):
        """A grey 1.19:1 border left `font-weight: 600` as the only reliable cue.
        The app's own selected state — `.nav-a.active`, 250px away in the same
        viewport — uses a teal wash and a teal inset edge."""
        page = self._page()
        measured = page.evaluate(
            """() => {
              const host = document.querySelector('.sa-conv-list') || document.body;
              const make = (cls) => {
                const b = document.createElement('button');
                b.className = cls; b.textContent = 'conversation';
                host.appendChild(b); return b;
              };
              const plain = make('sa-conv');
              const active = make('sa-conv is-active');
              const read = (el) => { const cs = getComputedStyle(el);
                return {background: cs.backgroundImage + '|' + cs.backgroundColor,
                        shadow: cs.boxShadow, colour: cs.color}; };
              const out = {plain: read(plain), active: read(active)};
              plain.remove(); active.remove();
              return out;
            }"""
        )
        differences = sum(
            1
            for key in ("background", "shadow", "colour")
            if measured["active"][key] != measured["plain"][key]
        )
        assert differences >= 2, (
            f"the selected conversation differs on {differences} cue(s) besides weight: {measured}"
        )
