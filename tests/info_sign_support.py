"""The words behind an information sign (ux-controls.js, "Info") in a real browser: they come with
the mouse, a finger and the keyboard, whole, readable and beside the sign, and go again. What brings
them and what puts them away, case by case: tests/frontend/ux-info.test.cjs.
"""

from __future__ import annotations

from playwright.sync_api import Locator, Page, expect

from tests.test_timetable_workspace_frame_browser import CONTRAST

#: What is wrong with the words that are in sight.
WRONG = r"""(words, sign) => {
  const a = words.getBoundingClientRect(), b = sign.getBoundingClientRect(), bad = [];
  const at = (x, y) => document.elementFromPoint(x, y), name = one => `${one?.localName}#${one?.id}.${one?.className}`;
  if (a.left < 0 || a.top < 0 || a.right > innerWidth || a.bottom > innerHeight) bad.push('they leave the window');
  if (words.scrollWidth > words.clientWidth || words.scrollHeight > words.clientHeight) bad.push('they are cut');
  if (Math.min(Math.abs(b.top - a.bottom), Math.abs(a.top - b.bottom)) > 5) bad.push('they are not beside the sign');
  for (const there of [at(a.left + 4, a.top + 4), at(a.right - 4, a.bottom - 4), at((a.left + a.right) / 2, (a.top + a.bottom) / 2)]) {
    if (!words.contains(there)) bad.push(`they are under ${name(there)}`);
  }
  const over = at((b.left + b.right) / 2, (b.top + b.bottom) / 2);
  if (over !== sign) bad.push(`the sign is under ${name(over)}`);
  const meant = document.getElementById(sign.getAttribute('aria-describedby')).textContent;
  if (words.textContent !== meant) bad.push(`they are not what the sign means: ${words.textContent}`);
  return bad;
}"""


def ask_the_sign(page: Page, sign: Locator, before: Locator, is_open: str = "") -> list[str]:
    """What is wrong with `sign`, which follows the control `before`. In an open window `before` is
    a tick with its name, and `is_open` says in JavaScript whether the window is. It is closed
    afterwards."""
    words = page.locator(".ux-info-words")
    bad: list[str] = []

    def look(how: str) -> None:
        expect(words).to_be_visible()
        wrong = words.evaluate(WRONG, sign.element_handle())
        bad.extend(f"{how}: {one}" for one in wrong + page.evaluate(CONTRAST, [".ux-info-words"]))

    # The mouse comes from elsewhere, and a sign that has the focus keeps its words in sight.
    page.mouse.move(1, 1)
    before.focus()
    sign.scroll_into_view_if_needed()
    if page.evaluate("navigator.maxTouchPoints > 0"):
        for one in (sign, page.locator("label", has=before)) if is_open else (sign,):
            if one.bounding_box()["height"] < 44:
                bad.append(f"too low for a finger: {one.bounding_box()}")
        sign.tap()
        look("a finger")
        sign.tap()
    else:
        sign.hover()
        look("the mouse")
        # It may go on to the words, and they stay for it.
        words.hover()
        page.wait_for_timeout(300)
        look("the mouse on the words")
        page.mouse.move(1, 1)
    expect(words).to_be_hidden()
    before.focus()
    page.keyboard.press("Tab")
    expect(sign).to_be_focused()
    look("the keyboard")
    page.keyboard.press("Escape")
    expect(words).to_be_hidden()
    if not is_open:
        return bad
    if not page.evaluate(is_open):
        bad.append("Escape closed the window with the words")
    page.keyboard.press("Escape")
    if page.evaluate(is_open):
        bad.append("the next Escape did not close the window")
    return bad
