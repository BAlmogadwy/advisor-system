"""The classic workspace's window with the result of a run, in Chromium: the made-up results
of the split view (tests/frontend/split-page-server.cjs), so both pages show the same runs.

In the wide font, in both languages and themes, on three widths of the window, and in Arabic
in the page's own letters, too: no text over another, no code or time in two pieces and no
text cut off. That Arabic words are never drawn by the font for codes is asked of the whole
page. What the windows say is in tests/frontend/timetable-classic-arabic.test.cjs.
"""

from __future__ import annotations

import os

os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "1")

import pytest
from django.contrib.staticfiles.testing import StaticLiveServerTestCase

from tests.test_timetable_split_page_browser import FAULTS, LOOKS, NOT_NASKH, SERVER, WIDTHS
from tests.timetable_workspace_browser_support import WorkspaceBrowserMixin

pytest.importorskip("playwright.sync_api")

#: Answers for a run, which ends at once; every other question goes to the server.
A_RUN = (
    """(() => {
  const module = {};
  ((module) => {"""
    + SERVER.read_text(encoding="utf-8")
    + """})(module);
  const made = module.exports, real = window.fetch, id = '00000000-0000-0000-0000-000000000001';
  let result = null;
  const ANSWERS = [
    [/\\/optimise-v2\\/$/, () => ({ ok: true, job_id: id, status: 'queued', seed: 7 })],
    [/\\/planner-jobs\\/[\\w-]+\\/result\\/$/, () => ({ ok: true, result })],
    [/\\/planner-jobs\\/[\\w-]+\\/$/, () => ({ job_id: id, status: 'succeeded', last_stage_seen: 'chain' })],
  ];
  window.fetch = async (url, options = {}) => {
    const [, answer] = ANSWERS.find(([address]) => address.test(url)) || [];
    return answer ? new Response(JSON.stringify(answer()), { headers: { 'Content-Type': 'application/json' } }) : real(url, options);
  };
  const until = async condition => {
    for (let tries = 0; !condition(); tries += 1) {
      if (tries > 400) throw new Error(`waited too long: ${condition}`);
      await new Promise(done => setTimeout(done, 25));
    }
  };
  const windows = () => document.querySelectorAll('.dlg-backdrop');
  window.leave = async () => { windows().forEach(one => one.querySelector('.btn-cancel').click()); await until(() => !windows().length); };
  window.ended = async (mode, name) => {
    await leave();
    await until(() => !workspaceBusy());
    result = made[name];
    document.querySelector(`#twOptimiseDropdown [data-mode="${mode}"]`).click();
    if (mode === 'full') { await until(() => windows().length); document.querySelector('.dlg-backdrop .btn-confirm').click(); }
    await until(() => windows().length === 1 && document.querySelector('.dlg-backdrop.open')?.textContent.includes('7'));
    // Until it stands still.
    await Promise.all(document.getAnimations().map(one => one.finished.catch(() => null)));
  };
})()"""
)

RUNS = {
    "rebuilt": ("full", "FULL"),
    "better": ("current", "RESULT"),
    "held back": ("current", "BLOCKED_RUN"),
    "worse": ("current", "WORSE_RUN"),
    "an old run": ("current", "OLD_RUN"),
}


class ClassicResultsBrowserTests(WorkspaceBrowserMixin, StaticLiveServerTestCase):
    maxDiff = None

    def _open(self, language: str, theme: str, font: str):
        page, _sent, errors = self._load(language, theme, WIDTHS[0], 900, font=f"{font};{A_RUN}")
        page.evaluate("window.SEEN = new Map()")
        return page, errors

    def test_nothing_overlaps_or_is_cut(self) -> None:
        problems: dict[str, list[str]] = {}
        for language, theme, font in LOOKS:
            letters = "wide" if font else "own"
            page, errors = self._open(language, theme, font)
            for name, (mode, result) in RUNS.items():
                page.evaluate(f"ended('{mode}', '{result}')")
                for width in WIDTHS:
                    page.set_viewport_size({"width": width, "height": 900})
                    page.evaluate("SEEN.clear()")
                    if found := page.evaluate(FAULTS, name):
                        problems[f"{name}, {language} {theme} {width}, {letters} letters"] = found
            self.assertEqual(errors, [], f"{language} {theme}, {letters} letters")
            page.context.close()
        self.assertEqual(problems, {})

    def test_arabic_words_are_in_naskh(self) -> None:
        page, _errors = self._open("ar", "light", "")
        found = {"the page": page.evaluate(NOT_NASKH)}
        for name, (mode, result) in RUNS.items():
            page.evaluate(f"ended('{mode}', '{result}')")
            found[name] = page.evaluate(NOT_NASKH)
        self.assertEqual({name: words for name, words in found.items() if words}, {})
