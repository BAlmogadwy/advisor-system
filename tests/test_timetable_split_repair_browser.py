"""The split view's repair panel ("Analyse move") in a real browser (2026-12-28).

The panel is 300px wide whatever the window. Its number boxes stood four in a row, and
"RECOVERED" ran into "MOVED"; a long course key or a raw code made everything wider than
the panel. Here every screen of it is drawn with a made-up run and a made-up plan that hold
every part (tests/frontend/repair-panel-harness.cjs): the panel, an option's details, the
questions before Approve, Apply and Rollback, and the whole-board plan. In the wide font,
in both languages and themes, on three widths of the window: no text over another or out of
its box, no word of a number box, a chip or a row in two lines (a long code breaks at its
joints), two or four boxes in a row and never three.
"""

from __future__ import annotations

import os

os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "1")

import pytest
from django.contrib.staticfiles.testing import StaticLiveServerTestCase

from tests.repair_panel_support import in_node
from tests.timetable_workspace_browser_support import WorkspaceBrowserMixin

pytest.importorskip("playwright.sync_api")

READY = "S.panes[0].boardData && S.planLens.loaded"
WIDTHS = (1280, 1500, 1920)

#: The screens, each drawn by the page itself.
SCREENS = {
    "panel": "draw('')",
    "panel, applied": "draw('applied')",
    "details": "repairCandidateDetailModal(draw('').candidates[0], RP.repair.run)",
    "approve": "draw(''); approveRepairCandidateFromPanel('cand_001')",
    "apply": "draw('approved'); applyRepairCandidateFromPanel('cand_001')",
    "rollback": "draw('applied'); rollbackRepairFromPanel()",
    "plan": "openGlobalRepairPlanModal(RP.globalRepair.plan = DATA.plan)",
    "plan form": "RP.globalRepair.plan = null; openGlobalRepairPlanModal()",
    "plan, building": """RP.globalRepair.busy = true; openGlobalRepairPlanModal(DATA.building);
      RP.globalRepair.busy = false""",
    "apply plan": """RP.globalRepair.plan = DATA.plan;
      applyGlobalRepairPlanFromModal(document.getElementById('twsModal'))""",
}
#: The made-up answers, and the panel open on the first class of the board.
START = """data => {
  window.DATA = data;
  S.selectedPlacementId = S.panes[0].boardData.placements[0].id;
  window.draw = state => {
    RP.repair.placementId = S.selectedPlacementId;
    RP.repair.run = DATA.runs[state];
    toggleRpanel(true);
    setRpanelTab('repair');
    return RP.repair.run;
  };
}"""
#: What is folded away is measured as well.
UNFOLD = """() => document.querySelectorAll('#twsRpanelBody details, #twsModalBody details')
  .forEach(part => { part.open = true; })"""
#: What is wrong with the open dialog, or with the panel when none is open.
FAULTS = r"""() => {
  const modal = document.getElementById('twsModal');
  const root = document.getElementById(modal.classList.contains('open') ? 'twsModalBody' : 'twsRpanelBody');
  const bad = [], lines = [], box = el => el.getBoundingClientRect(), say = text => `"${text.trim().replace(/\s+/g, ' ').slice(0, 40)}"`;
  const inside = '.tws-repair-metric, .tws-repair-chip, button, .badge, .tws-repair-explain, .tws-repair-summary, .tws-repair-candidate, .tws-repair-target, .tws-fix-empty';
  const range = document.createRange(), texts = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  while (texts.nextNode()) {
    const node = texts.currentNode, owner = node.parentElement;
    if (!node.data.trim() || owner.closest('select, textarea')) continue;
    range.selectNodeContents(node);
    for (const at of range.getClientRects()) if (at.width > 1) lines.push({ text: node.data, owner, at });
    if (!owner.closest('.tws-repair-metric, .tws-repair-chip, .tws-repair-change-row')) continue;
    for (const word of node.data.matchAll(/[^\s-]+/g)) {
      range.setStart(node, word.index);
      range.setEnd(node, word.index + word[0].length);
      if (new Set([...range.getClientRects()].map(at => Math.round(at.top))).size > 1) bad.push(`${say(word[0])} is broken`);
    }
  }
  if (lines.length < 3) bad.push('nothing is drawn');
  const out = (at, edge) => at.left < edge.left - 1 || at.right > edge.right + 1 || at.top < edge.top - 2 || at.bottom > edge.bottom + 2;
  for (const { text, owner, at } of lines) {
    for (let a = owner.closest(inside); a && root.contains(a); a = a.parentElement.closest(inside)) {
      if (out(at, box(a))) bad.push(`${say(text)} runs out of ${a.className || a.tagName}`);
    }
  }
  root.querySelectorAll(inside).forEach(el => {
    const card = el.parentElement.closest(inside);
    if (card && root.contains(card) && out(box(el), box(card))) bad.push(`${say(el.textContent)} sticks out of ${card.className}`);
  });
  lines.sort((a, b) => a.at.top - b.at.top).forEach((one, i) => {
    for (let j = i + 1; j < lines.length && lines[j].at.top < one.at.bottom; j += 1) {
      const two = lines[j].at, across = Math.min(one.at.right, two.right) - Math.max(one.at.left, two.left);
      const down = Math.min(one.at.bottom, two.bottom) - Math.max(one.at.top, two.top);
      if (one.owner !== lines[j].owner && across > 1 && down > .4 * Math.min(one.at.height, two.height)) bad.push(`${say(one.text)} over ${say(lines[j].text)}`);
    }
  });
  root.querySelectorAll('.tws-repair-metrics').forEach(row => {
    const lefts = new Set([...row.children].map(one => Math.round(box(one).left))).size;
    if (row.children.length > 3 && lefts !== 2 && lefts !== 4) bad.push(`${lefts} boxes in a row`);
  });
  // The four actions of an option are one row, and a time is one line.
  root.querySelectorAll('.tws-repair-candidate .acts').forEach(row => {
    if (new Set([...row.children].map(one => Math.round(box(one).top))).size > 1) bad.push('the actions take two rows');
  });
  root.querySelectorAll('.tws-repair-candidate .when bdi').forEach(time => {
    if (time.getClientRects().length > 1) bad.push(`the time ${say(time.textContent)} is broken`);
  });
  // A flex box sets the parts of a code side by side, each in its own column.
  root.querySelectorAll('wbr').forEach(joint => {
    if (/flex|grid/.test(getComputedStyle(joint.parentElement).display)) bad.push(`${say(joint.parentElement.textContent)} stands in pieces`);
  });
  // A flex box drops the spaces between its words and a code.
  root.querySelectorAll('bdi').forEach(code => {
    if (!/flex|grid/.test(getComputedStyle(code.parentElement).display)) return;
    if (/\s$/.test(code.previousSibling?.data || '') || /^\s/.test(code.nextSibling?.data || '')) bad.push(`${say(code.parentElement.textContent)} loses its spaces`);
  });
  if (root.scrollWidth > root.clientWidth + 1) bad.push(`${root.scrollWidth}px in ${root.clientWidth}px`);
  return [...new Set(bad)];
}"""
DATA = """
const runs = Object.fromEntries(['', 'approved', 'applied'].map(state => [state, panel.run({ state })]));
const building = panel.building(2, 12, { course_key: 'CS112', section: 'F1', move_scope: 'lectures_only' });
return { runs, plan: panel.plan('approved'), building };
"""


class SplitRepairPanelBrowserTests(WorkspaceBrowserMixin, StaticLiveServerTestCase):
    maxDiff = None

    def setUp(self) -> None:
        super().setUp()
        self.path = f"/timetable-workspace/split/?scenario={self.scenario.id}"
        self.data = in_node(DATA)

    def _open(self, language: str, theme: str = "light"):
        page, sent, errors = self._load(language, theme, WIDTHS[0], 900, ready=READY)
        page.evaluate(START, self.data)
        return page, [*sent], errors

    def test_nothing_overlaps_or_is_cut(self) -> None:
        problems: dict[str, list[str]] = {}
        for language in ("en", "ar"):
            for theme in ("light", "dark"):
                page, _sent, errors = self._open(language, theme)
                for width in WIDTHS:
                    page.set_viewport_size({"width": width, "height": 900})
                    for name, script in SCREENS.items():
                        page.evaluate(f"() => {{ closeModal(); {script}; }}")
                        page.evaluate(UNFOLD)
                        found = [*page.evaluate(FAULTS), *errors]
                        if found:
                            problems[f"{name}, {language} {theme} {width}"] = found
                page.context.close()
        self.assertEqual(problems, {})

    def test_labels_and_codes_are_in_the_page_s_own_face(self) -> None:
        fonts = """() => { draw('');
          return getComputedStyle(document.querySelector('#twsRpanelBody .tws-repair-chip')).fontFamily; }"""
        for language in ("ar", "en"):
            page, _sent, _errors = self._load(language, "light", 1500, 900, font="", ready=READY)
            page.evaluate(START, self.data)
            stack = [name.strip(' "') for name in page.evaluate(fonts).split(",")]
            # Inter draws the codes, and every Arabic word comes to Naskh before a generic face.
            self.assertEqual(stack[:3], ["Inter", "Inter Stand-in", "Noto Naskh Arabic"], language)
            self.assertNotIn("monospace", stack)
            page.context.close()
