/* The design system's overflow strip (static/js/ux-controls.js, `.ux-overflow`;
 * stage 3, C2): a `.ux-seg` or `.ux-tabs` whose items may not fit gets a
 * scroll button at each inline end, flags for the ends with more to see, and
 * the item the keyboard is on, else its active item, kept in view clear of
 * the cue — by moving the strip only.
 * jsdom has no layout, so the strip's geometry is a model: N items of fixed
 * widths in a 300px strip, scrollLeft clamped as a browser clamps it (0..max
 * left to right, -max..0 right to left). The real layout is pinned in
 * tests/test_ux_layout_primitives_browser.py. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const { JSDOM } = require('jsdom');

const root = path.join(__dirname, '../..');
const source = fs.readFileSync(path.join(root, 'static/js/ux-controls.js'), 'utf8');
const VIEW = 300;
const CUE = 52;
const wait = (ms = 40) => new Promise(resolve => setTimeout(resolve, ms));

/* A strip of `widths.length` items; `active` marks one item the way `mark`
   says (aria-current, aria-selected, .active or a checked radio). jsdom
   never matches `:focus-visible`; `model.modality` stands in for the
   browser's rule: the focused element shows focus after a key
   ('keyboard'), not after a pointer press ('pointer'). */
function harness({ lang = 'en', dir = 'ltr', widths = [100, 100, 100, 100, 100, 100, 100, 100], active = -1, kind = 'seg', mark = 'current' } = {}) {
  const items = widths.map((_, i) => (kind === 'tabs'
    ? `<button type="button" role="tab" class="ux-tab" id="t${i}">Tab ${i}</button>`
    : mark === 'radio'
      ? `<label class="ux-seg-item"><input type="radio" name="r" value="${i}">Item ${i}</label>`
      : `<button type="button" class="ux-seg-item" data-i="${i}">Item ${i}</button>`)).join('');
  const scroller = kind === 'tabs' ? `<div class="ux-tabs" role="tablist" id="s">${items}</div>` : `<nav class="ux-seg" id="s">${items}</nav>`;
  const dom = new JSDOM(`<!doctype html><html lang="${lang}" dir="${dir}"><body><input id="field"><div class="ux-overflow" id="w">${scroller}</div></body></html>`,
    { runScripts: 'outside-only', pretendToBeVisual: true });
  const { window } = dom;
  const doc = window.document;
  const strip = doc.getElementById('s');
  const wrapper = doc.getElementById('w');
  // Direction as the browser computes it (jsdom does not).
  const real = window.getComputedStyle.bind(window);
  window.getComputedStyle = (element, pseudo) => {
    const style = real(element, pseudo);
    const direction = (element.closest && element.closest('[dir]') && element.closest('[dir]').getAttribute('dir')) || 'ltr';
    return new Proxy(style, { get: (target, key) => (key === 'direction' ? direction : typeof target[key] === 'function' ? target[key].bind(target) : target[key]) });
  };
  const model = { widths: [...widths], left: 0, view: VIEW, modality: 'keyboard' };
  const matches = window.Element.prototype.matches;
  window.Element.prototype.matches = function (selector) {
    if (selector === ':focus-visible') return this === doc.activeElement && model.modality === 'keyboard';
    return matches.call(this, selector);
  };
  const total = () => model.widths.reduce((sum, w) => sum + w, 0);
  const max = () => Math.max(0, total() - model.view);
  Object.defineProperty(strip, 'clientWidth', { get: () => model.view });
  Object.defineProperty(strip, 'scrollWidth', { get: () => Math.max(model.view, total()) });
  Object.defineProperty(strip, 'scrollLeft', {
    get: () => model.left,
    set: value => { model.left = dir === 'rtl' ? Math.min(0, Math.max(-max(), value)) : Math.max(0, Math.min(max(), value)); },
  });
  const rect = (left, width) => ({ left, right: left + width, width, top: 0, bottom: 30, height: 30, x: left, y: 0 });
  strip.getBoundingClientRect = () => rect(0, model.view);
  const itemsOf = () => [...strip.children];
  const boxOf = item => {
    const i = itemsOf().indexOf(item);
    const before = model.widths.slice(0, i).reduce((sum, w) => sum + w, 0);
    const width = model.widths[i];
    // Content moves against the view: left to right from the strip's left
    // edge, right to left from its right edge.
    return dir === 'rtl' ? rect(model.view - before - width - model.left, width) : rect(before - model.left, width);
  };
  const stub = () => itemsOf().forEach(item => {
    item.getBoundingClientRect = () => boxOf(item);
    item.getClientRects = () => [boxOf(item)];
  });
  stub();
  if (active >= 0) {
    const item = itemsOf()[active];
    if (mark === 'current') item.setAttribute('aria-current', 'true');
    else if (mark === 'selected') item.setAttribute('aria-selected', 'true');
    else if (mark === 'checked') item.setAttribute('aria-checked', 'true');
    else if (mark === 'class') item.classList.add('active');
    else if (mark === 'radio') item.querySelector('input').checked = true;
  }
  window.eval(source);
  const buttons = () => [...wrapper.querySelectorAll(':scope > .ux-overflow-btn')];
  const button = which => wrapper.querySelector(`:scope > .ux-overflow-btn[data-ux-overflow-dir="${which}"]`);
  const flags = () => ['start', 'end'].filter(end => wrapper.hasAttribute(`data-overflow-${end}`));
  return { dom, window, doc, strip, wrapper, model, stub, buttons, button, flags, boxOf, itemsOf };
}

test('O1 wiring adds one button at each inline end, outside the scroller, for a pointer only; twice is once', async () => {
  for (const [lang, start, end] of [['en', 'Show previous', 'Show next'], ['ar', 'عرض السابق', 'عرض التالي']]) {
    const h = harness({ lang });
    const children = [...h.wrapper.children];
    assert.deepEqual(children.map(child => child.dataset.uxOverflowDir || child.id), ['start', 's', 'end']);
    for (const b of h.buttons()) {
      assert.equal(b.tagName, 'BUTTON');
      assert.equal(b.type, 'button');
      assert.equal(b.tabIndex, -1, 'no Tab stop');
      assert.equal(b.getAttribute('aria-hidden'), 'true', 'hidden from assistive technology');
      assert.ok(b.querySelector('svg.i-flip-rtl polyline'), 'a chevron that mirrors in Arabic');
    }
    assert.deepEqual([h.button('start').title, h.button('end').title], [start, end]);
    h.window.UXControls.wire();
    h.window.UXControls.overflow.wire(h.wrapper);
    assert.equal(h.buttons().length, 2);
    // A press never takes focus from wherever it is.
    const down = new h.window.MouseEvent('mousedown', { bubbles: true, cancelable: true });
    h.button('end').dispatchEvent(down);
    assert.equal(down.defaultPrevented, true);
    h.dom.window.close();
  }
});

test('O2 the wrapper says which ends have more to see, in either direction, and nothing when the items fit', async () => {
  const ltr = harness();
  await wait();
  assert.deepEqual(ltr.flags(), ['end']);
  ltr.strip.scrollLeft = 200;
  ltr.strip.dispatchEvent(new ltr.window.Event('scroll'));
  await wait();
  assert.deepEqual(ltr.flags(), ['start', 'end']);
  ltr.strip.scrollLeft = 500;
  ltr.strip.dispatchEvent(new ltr.window.Event('scroll'));
  await wait();
  assert.deepEqual(ltr.flags(), ['start']);
  ltr.dom.window.close();

  const rtl = harness({ dir: 'rtl', lang: 'ar' });
  await wait();
  assert.deepEqual(rtl.flags(), ['end']);
  rtl.strip.scrollLeft = -500;
  rtl.strip.dispatchEvent(new rtl.window.Event('scroll'));
  await wait();
  assert.deepEqual(rtl.flags(), ['start']);
  rtl.dom.window.close();

  const fits = harness({ widths: [100, 100] });
  await wait();
  assert.deepEqual(fits.flags(), []);
  fits.dom.window.close();
});

test('O3 a button pages the strip by its width less the two cues, toward its own end in either direction', async () => {
  const page = VIEW - 2 * CUE;
  const ltr = harness();
  await wait();
  ltr.button('end').click();
  assert.equal(ltr.strip.scrollLeft, page);
  ltr.button('start').click();
  assert.equal(ltr.strip.scrollLeft, 0);
  ltr.dom.window.close();

  const rtl = harness({ dir: 'rtl' });
  await wait();
  rtl.button('end').click();
  assert.equal(rtl.strip.scrollLeft, -page);
  rtl.button('start').click();
  assert.equal(rtl.strip.scrollLeft, 0);
  rtl.dom.window.close();
});

test('O4 the active item is brought into view clear of the cue at wiring, in either direction', async () => {
  const ltr = harness({ active: 5 });
  await wait();
  // Item 5 is at 500..600: it ends one cue in from the strip's right edge.
  assert.equal(ltr.strip.scrollLeft, 600 - (VIEW - CUE));
  assert.deepEqual([ltr.boxOf(ltr.itemsOf()[5]).left, ltr.boxOf(ltr.itemsOf()[5]).right], [VIEW - CUE - 100, VIEW - CUE]);
  ltr.dom.window.close();

  const rtl = harness({ active: 5, dir: 'rtl' });
  await wait();
  assert.equal(rtl.strip.scrollLeft, -(600 - (VIEW - CUE)));
  assert.deepEqual([rtl.boxOf(rtl.itemsOf()[5]).left, rtl.boxOf(rtl.itemsOf()[5]).right], [CUE, CUE + 100]);
  rtl.dom.window.close();

  // Already clear of the cues: the strip does not move.
  const still = harness({ active: 1 });
  await wait();
  assert.equal(still.strip.scrollLeft, 0);
  still.dom.window.close();
});

test('O5 every way of marking the active item counts: a tab’s .active, aria-selected, aria-checked, a checked radio', async () => {
  // (A tablist's tabs are marked by .active; the tabs controller writes aria-selected from it.)
  for (const [kind, mark] of [['tabs', 'class'], ['seg', 'selected'], ['seg', 'checked'], ['seg', 'radio']]) {
    const h = harness({ active: 6, kind, mark });
    await wait();
    assert.equal(h.strip.scrollLeft, 700 - (VIEW - CUE), `${kind} ${mark}`);
    h.dom.window.close();
  }
});

test('O6 a new active item, or the items drawn again, is revealed again; scrolling by hand is not undone', async () => {
  const h = harness({ active: 0 });
  await wait();
  assert.equal(h.strip.scrollLeft, 0);
  h.strip.scrollLeft = 300;
  h.strip.dispatchEvent(new h.window.Event('scroll'));
  await wait();
  assert.equal(h.strip.scrollLeft, 300, 'a scroll alone never reveals');
  // The page marks another item (at 400..500, past the cue): it is revealed.
  h.itemsOf()[0].removeAttribute('aria-current');
  h.itemsOf()[7].setAttribute('aria-current', 'true');
  await wait();
  assert.equal(h.strip.scrollLeft, 500, 'item 7 at the end: the strip moves as far as it goes');
  // The page draws the items again (a board renders), the first one current.
  h.strip.innerHTML = h.model.widths.map((_, i) => `<button type="button" class="ux-seg-item"${i === 1 ? ' aria-current="true"' : ''}>Item ${i}</button>`).join('');
  h.stub();
  await wait();
  // Item 1 (100..200 along the strip) now starts one cue in from its left edge.
  assert.equal(h.strip.scrollLeft, 100 - CUE);
  h.dom.window.close();
});

test('O7 an item too wide for the room between the cues is centred; one wider than the strip shows its start clear of the start cue', async () => {
  const tight = harness({ widths: [100, 100, 250, 100, 100], active: 2 });
  await wait();
  // 250 in 300: 25px each side.
  assert.deepEqual([tight.boxOf(tight.itemsOf()[2]).left, tight.boxOf(tight.itemsOf()[2]).right], [25, 275]);
  tight.dom.window.close();

  for (const dir of ['ltr', 'rtl']) {
    // There is more to see before it: its start sits one cue in, so the
    // start's button and fade do not cover it.
    const wide = harness({ widths: [100, 100, 420, 100], active: 2, dir });
    await wait();
    const box = wide.boxOf(wide.itemsOf()[2]);
    if (dir === 'ltr') assert.equal(box.left, CUE);
    else assert.equal(box.right, VIEW - CUE);
    assert.deepEqual(wide.flags(), ['start', 'end'], dir);
    wide.dom.window.close();
    // The first item: the strip cannot move before it, and that end has no button.
    const first = harness({ widths: [420, 100, 100], active: 0, dir });
    await wait();
    const start = first.boxOf(first.itemsOf()[0]);
    if (dir === 'ltr') assert.equal(start.left, 0);
    else assert.equal(start.right, VIEW);
    assert.deepEqual(first.flags(), ['end'], dir);
    first.dom.window.close();
  }
});

test('O8 refresh() measures again at once; a strip that fits keeps no flags and never moves', async () => {
  const h = harness({ widths: [100, 100], active: 1 });
  await wait();
  assert.deepEqual(h.flags(), []);
  // The items grow (a font arrived, a label changed) with no node changed.
  h.model.widths = [200, 200];
  h.window.UXControls.overflow.refresh(h.wrapper);
  // Item 1 (200..400) wants 152px; the strip goes as far as it can, 100px.
  assert.equal(h.strip.scrollLeft, 100);
  assert.deepEqual(h.flags(), ['start']);
  h.dom.window.close();
});

test('O9 an item the keyboard focuses is revealed clear of the cue at once; a redraw keeps it; away from the strip, the active item again', async () => {
  for (const dir of ['ltr', 'rtl']) {
    const sign = dir === 'rtl' ? -1 : 1;
    const h = harness({ active: 0, dir });
    await wait();
    assert.equal(h.strip.scrollLeft, 0);
    // Item 3 (300..400 along the strip) is past the end: Tab lands on it.
    h.itemsOf()[3].focus();
    assert.equal(h.strip.scrollLeft, sign * (400 - (VIEW - CUE)), `${dir}: revealed inside the focus change`);
    // Moved by hand to 90, the strip holds item 1 (100..200) wholly, 10px
    // from its start: under the start button (the review's case).
    h.strip.scrollLeft = sign * 90;
    h.strip.dispatchEvent(new h.window.Event('scroll'));
    await wait();
    assert.deepEqual(h.flags(), ['start', 'end']);
    h.itemsOf()[1].focus();
    assert.equal(h.strip.scrollLeft, sign * (100 - CUE), `${dir}: clear of the start cue`);
    await wait();
    assert.equal(h.strip.scrollLeft, sign * (100 - CUE), `${dir}: the frame keeps it`);
    // The page draws the items again and puts the keyboard back on item 5;
    // the active item is still item 0, at the strip's start.
    h.itemsOf()[5].focus();
    const along = h.strip.scrollLeft;
    h.strip.innerHTML = h.model.widths.map((_, i) => `<button type="button" class="ux-seg-item"${i === 0 ? ' aria-current="true"' : ''}>Item ${i}</button>`).join('');
    h.stub();
    h.itemsOf()[5].focus({ preventScroll: true });
    await wait();
    assert.equal(h.strip.scrollLeft, along, `${dir}: a redraw keeps the keyboard's item in view, not the active one`);
    // The keyboard leaves the strip: the next redraw shows the active item.
    h.doc.getElementById('field').focus();
    h.itemsOf()[0].textContent = 'Item 0 (2)';
    await wait();
    assert.equal(h.strip.scrollLeft, 0, `${dir}: the active item once focus is elsewhere`);
    h.dom.window.close();
  }
});

test('O10 a pointer press that focuses an item half under the cue moves nothing until its click marks it active', async () => {
  const h = harness({ active: 0 });
  await wait();
  h.model.modality = 'pointer';
  // Item 2 (200..300) runs under the end cue: a press focuses it.
  h.itemsOf()[2].focus();
  assert.equal(h.strip.scrollLeft, 0, 'the strip stays under the pointer');
  await wait();
  assert.equal(h.strip.scrollLeft, 0, 'and in the next frame');
  // The click lands and the page marks the item active: it is revealed.
  h.itemsOf()[0].removeAttribute('aria-current');
  h.itemsOf()[2].setAttribute('aria-current', 'true');
  await wait();
  assert.equal(h.strip.scrollLeft, 300 - (VIEW - CUE));
  h.dom.window.close();
});

test('the strip is no Tab stop of its own, and a page that gave it a tabindex keeps it', async () => {
  // Firefox makes a scroller with no tabindex one, before its items.
  const { strip } = harness();
  assert.equal(strip.getAttribute('tabindex'), '-1');
  const dom = new JSDOM('<!doctype html><html lang="en"><body><div class="ux-overflow"><nav class="ux-seg" id="s" tabindex="0"><button type="button">A</button></nav></div></body></html>',
    { runScripts: 'outside-only', pretendToBeVisual: true });
  dom.window.eval(source);
  assert.equal(dom.window.document.getElementById('s').getAttribute('tabindex'), '0');
});
