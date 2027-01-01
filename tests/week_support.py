"""What every check of a drawn week asks of it (static/js/plan-week.js draws it)."""

# A week shows each class whole: its code and its section always; its time and its room where there
# is space for them, and else not at all, not even an edge of them. Online, under the hours, a class
# is as high as what it says, and there its time is always in sight too. A room may end in an
# ellipsis, and no word is broken in two that its class has room for. No two classes lie on each other;
# a dashed one is a choice, and a class may stand in front of it, but not of half its letters. Nor do
# two lines of one class lie on each other, or a line and its sign.
WEEK_FAULTS = r"""(root) => {
  const faults = new Set();
  const shared = (one, other) => ({
    across: Math.min(one.right, other.right) - Math.max(one.left, other.left),
    down: Math.min(one.bottom, other.bottom) - Math.max(one.top, other.top),
  });
  // What is drawn of a line: the box of a font is a good deal taller, and how much differs. On an
  // Arabic page Latin letters are drawn smaller than their size says (font-size-adjust).
  const pen = document.createElement('canvas').getContext('2d');
  const ink = (line, words, style) => {
    pen.font = `${style.fontWeight} ${style.fontSize} ${style.fontFamily}`;
    const drawn = pen.measureText(words), ascent = drawn.fontBoundingBoxAscent;
    const scale = Math.min(1, (line.bottom - line.top) / (ascent + drawn.fontBoundingBoxDescent));
    const base = line.top + ascent * scale, own = /[\u0600-\u06FF]/.test(words) ? 1 : scale;
    return { left: line.left, right: line.right, top: base - drawn.actualBoundingBoxAscent * own, bottom: base + drawn.actualBoundingBoxDescent * own };
  };
  const grids = [...(root ? document.querySelector(root) : document).querySelectorAll('.wk-grid')]
    .filter((grid) => grid.getClientRects().length);
  for (const grid of grids) {
    const said = new Map([...grid.querySelectorAll('.wk-b')].map((box) => [box, [...box.querySelectorAll('svg')]
      .filter((sign) => sign.checkVisibility()).map((sign) => ['its sign', sign.getBoundingClientRect()])]));
    const { left, right, top, bottom, width } = grid.getBoundingClientRect(), place = grid.parentElement;
    // In a place too low for it the week scrolls, and what can be scrolled to is not cut.
    const scrolls = getComputedStyle(place).overflowY !== 'visible' && place.scrollHeight > place.clientHeight + 1;
    const frame = { left, right, top, bottom: scrolls ? top + grid.scrollHeight : bottom };
    const where = `${Math.round(width)}px`;
    const walker = document.createTreeWalker(grid, NodeFilter.SHOW_TEXT);
    while (walker.nextNode()) {
      const node = walker.currentNode, parent = node.parentElement;
      if (!node.textContent.trim() || !parent.checkVisibility({ visibilityProperty: true })) continue;
      const box = parent.closest('.wk-b'), says = `${where} ${box ? `${box.dataset.code}: ` : ''}"${node.textContent}"`;
      const must = parent.closest('.wk-cd, .wk-sc, .wk-b--on > .wk-b3');
      const range = document.createRange();
      for (const word of node.textContent.matchAll(/\S+/g)) {
        range.setStart(node, word.index);
        range.setEnd(node, word.index + word[0].length);
        const parts = [...range.getClientRects()].filter((part) => part.width);
        const long = parts.reduce((all, part) => all + part.width, 0) > parent.clientWidth - 1;
        if (!long && parts.some((part) => part.top > parts[0].bottom - 2)) faults.add(`${says} is broken in two`);
      }
      range.selectNodeContents(node);
      for (const line of range.getClientRects()) {
        if (!line.width) continue;
        const text = ink(line, node.textContent, getComputedStyle(parent));
        let seen = true;
        for (let up = parent; up !== grid.parentElement; up = up.parentElement) {
          if (up !== grid && getComputedStyle(up).overflowX === 'visible') continue;
          // The letters of a class keep a pixel from its edges.
          const { left, right, top, bottom } = up === grid ? frame : up.getBoundingClientRect(), free = up === box ? 1 : 0;
          const part = shared(text, { left: left + free, right: right - free, top, bottom });
          if (up === box) {
            const edge = getComputedStyle(box);
            const inside = { left: left + parseFloat(edge.borderLeftWidth), right: right - parseFloat(edge.borderRightWidth), top, bottom };
            const over = shared(text, inside);
            if (part.across <= 1 && over.across > .3 && over.down > 1) faults.add(`${says} looks in at the side`);
          }
          // What one box hides, no box round it can cut.
          if (part.across <= 1 || part.down <= 1) { seen = false; break; }
          const narrow = part.across < line.width - .5 && !parent.closest('.wk-rm');
          if (narrow || part.down < text.bottom - text.top - .5) faults.add(`${says} is cut`);
        }
        if (!seen && (must || !box)) faults.add(`${says} is not shown`);
        if (seen && box) {
          for (const [other, there, from] of said.get(box)) {
            const { across, down } = shared(text, there);
            if (from !== node && across > 1 && down > 1) faults.add(`${says} lies on ${other}`);
          }
          said.get(box).push([`"${node.textContent}"`, text, node]);
        }
      }
    }
    const boxes = [...grid.querySelectorAll('.wk-b:not([data-kind="alt"])')].map((box) => [box, box.getBoundingClientRect()]);
    for (const [dashed, lines] of said) {
      if (dashed.dataset.kind !== 'alt') continue;
      for (const [line, text] of lines) {
        for (const [one, box] of boxes) {
          const { across, down } = shared(text, box);
          if (across > 1 && down > 1 && down < text.bottom - text.top - 1) faults.add(`${where} ${dashed.dataset.code}: ${line} is half behind ${one.dataset.code}`);
        }
      }
    }
    boxes.forEach(([one, a], i) => {
      if (a.left < frame.left - 1 || a.right > frame.right + 1) faults.add(`${where} ${one.dataset.code} is outside the week`);
      for (const [other, b] of boxes.slice(i + 1)) {
        const { across, down } = shared(a, b);
        if (across > 1 && down > 1) faults.add(`${where} ${one.dataset.code} lies on ${other.dataset.code}`);
      }
    });
  }
  return { weeks: grids.length, faults: [...faults] };
}"""
