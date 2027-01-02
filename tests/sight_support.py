"""What a page that shows everything at once is asked in a browser: is it really all in sight?

A page made for one look at a computer's window can fail in ways no script test sees: it is a
line higher than the window, a list is cut at its edge, two texts lie on each other, a button is
there and something invisible lies over it.
"""

# Of the page in <main>: that it is no higher and no wider than its place; that every line of text
# is whole and inside the window, no word is broken in the middle, and no two lines lie on each
# other; that every control is inside it and is what a press at its middle meets. A list may scroll
# alone, where the keyboard can reach it and as long as it shows more than a line, and what it keeps
# back is no fault: `scrolls` names each such list and how many pixels of it are out of sight. An
# open menu is another thing: it was asked for just now, so it stands whole in the list it opens in.
SIGHT = r"""() => {
  const main = document.querySelector('main'), frame = main.getBoundingClientRect();
  const PRESSED = 'button:not(:disabled), a[href], input:not(:disabled), summary';
  const faults = new Set(), scrolls = {}, lines = [];
  const higher = main.scrollHeight - main.clientHeight, wider = main.scrollWidth - main.clientWidth;
  if (higher > 0) faults.add(`the page is ${higher}px higher than its place`);
  if (wider > 0) faults.add(`the page is ${wider}px wider than its place`);
  const shared = (one, other) => ({
    across: Math.min(one.right, other.right) - Math.max(one.left, other.left),
    down: Math.min(one.bottom, other.bottom) - Math.max(one.top, other.top),
  });
  const within = (box) => box.left >= frame.left - 1 && box.right <= frame.right + 1 && box.bottom <= frame.bottom + 1;
  const above = (node) => { const all = []; for (let up = node; up && up !== main; up = up.parentElement) all.push(up); return all; };
  const alone = (node) => ['auto', 'scroll'].includes(getComputedStyle(node).overflowY) && getComputedStyle(node).display !== 'contents' && node.scrollHeight > node.clientHeight + 1;
  // Where the head of a table ends that stays while its rows scroll: what has gone under it is out
  // of sight, like what a list keeps back.
  const under = (node) => {
    const head = node.closest('tbody')?.parentElement.tHead?.querySelector('th');
    return head && getComputedStyle(head).position === 'sticky' ? head.getBoundingClientRect().bottom : -Infinity;
  };
  // Words for a screen reader alone.
  const unseen = (node) => above(node).some((up) => getComputedStyle(up).clipPath.startsWith('inset(50%'));
  // What is drawn of a line: the box of a font is a good deal taller. On an
  // Arabic page Latin letters are drawn smaller than their size says (font-size-adjust).
  const pen = document.createElement('canvas').getContext('2d');
  const ink = (line, words, style) => {
    pen.font = `${style.fontWeight} ${style.fontSize} ${style.fontFamily}`;
    const drawn = pen.measureText(words), ascent = drawn.fontBoundingBoxAscent;
    const scale = Math.min(1, (line.bottom - line.top) / (ascent + drawn.fontBoundingBoxDescent));
    const base = line.top + ascent * scale, own = /[\u0600-\u06FF]/.test(words) ? 1 : scale;
    return { left: line.left, right: line.right, top: base - drawn.actualBoundingBoxAscent * own, bottom: base + drawn.actualBoundingBoxDescent * own };
  };

  const walker = document.createTreeWalker(main, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    const node = walker.currentNode, parent = node.parentElement, says = `"${node.textContent.trim().slice(0, 40)}"`;
    if (!node.textContent.trim() || !parent.checkVisibility({ visibilityProperty: true })) continue;
    if (parent.closest('.sr-only, .visually-hidden, dialog:not([open])') || unseen(parent)) continue;
    // A dashed class is where something was, or could be: a real one may stand in front of it.
    if (parent.closest('.wk-b[data-kind="alt"]')) continue;
    const range = document.createRange();
    // What a class of the week has no room for is a question for WEEK_FAULTS (tests/week_support.py).
    if (!parent.closest('.wk-b')) for (const word of node.textContent.matchAll(/[\p{L}\p{N}]+/gu)) {
      range.setStart(node, word.index);
      range.setEnd(node, word.index + word[0].length);
      const parts = [...range.getClientRects()].filter((part) => part.width);
      if (parts.some((part) => part.top > parts[0].bottom - 2)) faults.add(`${word[0]} is broken in two`);
    }
    range.selectNodeContents(node);
    for (const line of range.getClientRects()) {
      if (line.width < 1) continue;
      const text = ink(line, node.textContent, getComputedStyle(parent));
      let seen = text, kept = false, gone = false;
      for (const up of above(parent)) {
        const style = getComputedStyle(up);
        // What has no box of its own clips nothing.
        if (style.display === 'contents' || (style.overflowX === 'visible' && style.overflowY === 'visible')) continue;
        if (alone(up)) {
          kept = true;
          scrolls[up.id || up.className] = up.scrollHeight - up.clientHeight;
          if (up.tabIndex < 0 && !up.querySelector(PRESSED)) faults.add(`${up.id || up.className || up.tagName} scrolls, and no key reaches it`);
          if (up.clientHeight < 36) faults.add(`${up.id || up.className || up.tagName} scrolls in ${up.clientHeight}px`);
        }
        if (['auto', 'scroll'].includes(style.overflowX) && up.scrollWidth > up.clientWidth + 1) faults.add(`${up.id || up.className} scrolls sideways`);
        const box = up.getBoundingClientRect(), part = shared(seen, box);
        // A full stop alone is one pixel high.
        if (part.across <= 1 || part.down <= Math.min(1, (text.bottom - text.top) / 2)) { gone = true; break; }
        // A room may end in an ellipsis.
        const cut = part.across < text.right - text.left - 1.5 || part.down < text.bottom - text.top - 1.5;
        if (cut && !kept && !parent.closest('.wk-rm')) faults.add(`${says} is cut in ${up.id || up.className}`);
        seen = { left: Math.max(seen.left, box.left), right: Math.min(seen.right, box.right), top: Math.max(seen.top, box.top), bottom: Math.min(seen.bottom, box.bottom) };
      }
      if (gone) { if (!kept && !parent.closest('.wk-b')) faults.add(`${says} is not shown`); continue; }
      seen.top = Math.max(seen.top, under(parent));
      if (seen.top >= seen.bottom) continue;
      if (higher <= 0 && !within(seen)) faults.add(`${says} is outside the window`);
      lines.push({ parent, says, box: seen });
    }
  }
  lines.sort((one, other) => one.box.top - other.box.top);
  lines.forEach((one, i) => {
    for (const other of lines.slice(i + 1)) {
      if (other.box.top > one.box.bottom - 1.5) break;
      const { across, down } = shared(one.box, other.box);
      if (other.parent === one.parent || across <= 1.5 || down <= 1.5) continue;
      // An open menu lies over the page.
      if (one.parent.closest('[role="menu"]') !== other.parent.closest('[role="menu"]')) continue;
      faults.add(`${one.says} lies on ${other.says}`);
    }
  });

  const menu = main.querySelector('[role="menu"]');
  for (const list of menu ? above(menu.parentElement).filter(alone) : []) {
    const box = menu.getBoundingClientRect(), room = list.getBoundingClientRect();
    const out = Math.round(Math.max(room.top - box.top, box.bottom - room.bottom));
    if (out > 1) faults.add(`${out}px of the open menu are out of ${list.id || list.className}`);
  }
  for (const control of main.querySelectorAll(PRESSED)) {
    if (!control.checkVisibility({ visibilityProperty: true }) || unseen(control)) continue;
    const box = control.getBoundingClientRect(), name = control.dataset.key || control.id || control.textContent.trim();
    if (!box.width || higher > 0) continue;
    if (!above(control.parentElement).some(alone) && !within(box)) faults.add(`${name} is outside the window`);
    const [x, y] = [box.left + box.width / 2, box.top + box.height / 2];
    const list = above(control.parentElement).find(alone);
    const room = list ? list.getBoundingClientRect() : frame;
    // At the very edge of a list a press meets the edge.
    if (y < Math.max(room.top, under(control)) + 2 || y > room.bottom - 2 || (menu && !menu.contains(control))) continue;
    const met = document.elementFromPoint(x, y);
    if (!met || !(control.contains(met) || met.closest('label')?.contains(control))) faults.add(`${name} is there, and a press meets ${met ? met.id || met.className || met.tagName : 'nothing'}`);
  }
  return { faults: [...faults], scrolls, lines: lines.length };
}"""

# A box that cuts a long name must not take the dots off an Arabic letter: they hang lower than any
# Latin one, and no test of boxes sees it. Of each box that holds one text: how many pixels of a last
# yeh, jeem or ain are cut under its lowest line, how many of an alef with a hamza over its highest, and
# how many of a line that is not in sight can be seen all the same. 0 or less is good.
HANGS = r"""(selector) => [...document.querySelectorAll(selector)].filter((box) => box.checkVisibility()).map((box) => {
  const node = document.createTreeWalker(box, NodeFilter.SHOW_TEXT).nextNode(), range = document.createRange();
  range.selectNodeContents(node);
  const style = getComputedStyle(node.parentElement), frame = box.getBoundingClientRect();
  const pen = document.createElement('canvas').getContext('2d');
  pen.font = `${style.fontWeight} ${style.fontSize} ${style.fontFamily}`;
  const own = pen.measureText(node.textContent), ascent = own.fontBoundingBoxAscent;
  const bases = [...range.getClientRects()].filter((line) => line.width > 1)
    .map((line) => line.top + ascent * Math.min(1, (line.bottom - line.top) / (ascent + own.fontBoundingBoxDescent)));
  const seen = bases.filter((base) => base < frame.bottom), next = bases.filter((base) => base >= frame.bottom);
  const low = Math.max(...['\u0646\u064A', '\u0645\u062C', '\u0645\u0639'].map((word) => pen.measureText(word).actualBoundingBoxDescent));
  const alef = pen.measureText('\u0623').actualBoundingBoxAscent;
  return { lines: new Set(seen.map(Math.round)).size, under: Math.max(...seen) + low - frame.bottom,
    over: frame.top - (Math.min(...seen) - alef), next: next.length ? frame.bottom - (Math.min(...next) - alef) : 0 };
})"""
