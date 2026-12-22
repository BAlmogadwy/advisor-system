/* Safari gives a pressed control the focus (static/js/ux-controls.js, "Press").
 * Every other browser focuses a button, a tick box, a radio or a <summary> a
 * pointer presses; Safari leaves the focus on the page. jsdom moves no focus on
 * a press either, so a dispatched mousedown + click here IS Safari's press.
 * jsdom also calls itself Apple's, as Safari does; `vendor` sets another. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const { JSDOM } = require('jsdom');

const root = path.join(__dirname, '../..');
const source = fs.readFileSync(path.join(root, 'static/js/ux-controls.js'), 'utf8');
const APPLE = 'Apple Computer, Inc.';

const BODY = `
  <input id="field">
  <button id="plain" type="button"><span id="inner">Close</span></button>
  <label id="tickLabel"><input id="tick" type="checkbox"> Tick</label>
  <label id="textLabel">Name <input id="text" type="text"></label>
  <label id="linkLabel"><input id="linked" type="checkbox"> <a id="link" href="#x">Terms</a></label>
  <details><summary id="summary">More</summary></details>
  <div class="tw-mri"><button id="mriTab" type="button">Hot spot</button></div>
  <div id="panel" tabindex="-1"><button id="inPanel" type="button">In a panel</button></div>
  <p id="words">Words</p>
  <div class="ux-menu-anchor">
    <button id="menuBtn" type="button" aria-haspopup="menu" aria-controls="menu" aria-expanded="false">Export</button>
    <div id="menu" class="ux-menu" role="menu" style="display:none"><button id="item" type="button" role="menuitem">Excel</button></div>
  </div>`;

function harness({ vendor = APPLE } = {}) {
  const dom = new JSDOM(`<!doctype html><html lang="en"><body>${BODY}</body></html>`,
    { runScripts: 'outside-only', pretendToBeVisual: true });
  const { window } = dom;
  Object.defineProperty(window.navigator, 'vendor', { get: () => vendor });
  window.eval(source);
  const doc = window.document;
  const $ = id => doc.getElementById(id);
  // Left button, one press: a pointer's click has detail 1, the keyboard's 0.
  const press = (id, { between } = {}) => {
    const options = { bubbles: true, cancelable: true, button: 0, detail: 1 };
    $(id).dispatchEvent(new window.MouseEvent('mousedown', options));
    if (between) between();
    $(id).dispatchEvent(new window.MouseEvent('click', options));
  };
  const key = name => doc.activeElement.dispatchEvent(new window.KeyboardEvent('keydown', { key: name, bubbles: true, cancelable: true }));
  return { window, doc, $, press, key, active: () => doc.activeElement.id || doc.activeElement.tagName };
}

test('a menu opened with a press closes on Escape, with the focus on its button', () => {
  const h = harness();
  h.press('menuBtn');
  assert.notEqual(h.$('menu').style.display, 'none', 'the press opened it');
  assert.equal(h.active(), 'menuBtn');
  h.key('Escape');
  assert.equal(h.$('menu').style.display, 'none', 'Escape closed it');
  assert.equal(h.active(), 'menuBtn');
});

test('a button, its label text, a tick box, a tick box\'s label and a summary take the focus', () => {
  for (const [pressed, focused] of [
    ['plain', 'plain'], ['inner', 'plain'], ['tick', 'tick'], ['tickLabel', 'tick'], ['summary', 'summary'],
  ]) {
    const h = harness();
    h.press(pressed);
    assert.equal(h.active(), focused, pressed);
  }
});

test('the focus is there before the page\'s own click handler runs', () => {
  const h = harness();
  let seen = null;
  h.doc.addEventListener('click', () => { seen = h.active(); }, true);
  h.press('plain');
  assert.equal(seen, 'plain');
});

test('the focus Safari left on a container moves to the control inside it', () => {
  const h = harness();
  h.press('inPanel', { between: () => h.$('panel').focus() });
  assert.equal(h.active(), 'inPanel');
});

test('left alone: text, a text field\'s label, a link inside a label', () => {
  for (const id of ['words', 'textLabel', 'link']) {
    const h = harness();
    h.press(id);
    assert.equal(h.active(), 'BODY', id);
  }
});

test('left alone: a press the page cancelled, and a focus the page moved', () => {
  const cancelled = harness();
  cancelled.$('plain').addEventListener('mousedown', event => event.preventDefault());
  cancelled.press('plain');
  assert.equal(cancelled.active(), 'BODY');
  const moved = harness();
  moved.press('plain', { between: () => moved.$('field').focus() });
  assert.equal(moved.active(), 'field');
});

test('left alone: a click with no press before it, each time', () => {
  const h = harness();
  h.$('plain').click();
  assert.equal(h.active(), 'BODY');
  h.press('tick');
  h.$('tick').blur();
  // The second click a label sends its control: detail 1, no press of its own.
  h.$('tick').dispatchEvent(new h.window.MouseEvent('click', { bubbles: true, cancelable: true, detail: 1 }));
  assert.equal(h.active(), 'BODY', 'an earlier press is not remembered');
  // A press that ended in a drag or a selection: a mousedown and no click.
  h.$('words').dispatchEvent(new h.window.MouseEvent('mousedown', { bubbles: true, cancelable: true, button: 0, detail: 1 }));
  h.$('plain').click();
  assert.equal(h.active(), 'BODY', 'nor is one that never clicked');
});

test('the other browsers keep their own behaviour', () => {
  for (const vendor of ['Google Inc.', '']) {
    const h = harness({ vendor });
    h.press('plain');
    assert.equal(h.active(), 'BODY', vendor);
  }
});

test('the MRI page and the workspace\'s MRI tab keep theirs', () => {
  // The MRI page's own script marks its <body>, after ux-controls.js has run.
  const page = harness();
  page.doc.body.classList.add('twm-root');
  page.press('plain');
  assert.equal(page.active(), 'BODY');
  const tab = harness();
  tab.press('mriTab');
  assert.equal(tab.active(), 'BODY');
  tab.press('plain');
  assert.equal(tab.active(), 'plain', 'the rest of the workspace');
});
