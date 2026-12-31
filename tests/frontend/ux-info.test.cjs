/* What a name means, behind a sign beside it (static/js/ux-controls.js, "Info"): the words come
 * with the mouse, a tap or the keyboard, one at a time, and go again. Where they stand on the
 * screen, and that nothing covers or cuts them: tests/test_timetable_generate_times_browser.py. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const { JSDOM } = require('jsdom');

const source = fs.readFileSync(path.join(__dirname, '../..', 'static/js/ux-controls.js'), 'utf8');
const sign = (id, words) => `<button type="button" class="ux-info" id="${id}" aria-label="What it means" aria-describedby="${words}"><svg><path d="M1 1"/></svg></button>`;
const BODY = `
  <p id="page">Page</p>
  <button id="before" type="button">Before</button>
  ${sign('one', 'oneMeans')}<span id="oneMeans" hidden>From <bdi dir="ltr">15:45</bdi> on.</span>
  ${sign('two', 'twoMeans')}<span id="twoMeans" hidden>Something else.</span>
  ${sign('lost', 'nowhere')}
  <dialog id="window"><p id="inside">Inside</p>${sign('three', 'threeMeans')}<span id="threeMeans" hidden>In a window.</span></dialog>`;

function harness() {
  const { window } = new JSDOM(`<!doctype html><html lang="en"><body>${BODY}</body></html>`, { runScripts: 'outside-only', pretendToBeVisual: true });
  // The moment the mouse has to go from the sign to its words passes when `later` says so.
  let waiting = [], number = 0;
  window.setTimeout = work => { number += 1; waiting.push([number, work]); return number; };
  window.clearTimeout = id => { waiting = waiting.filter(([one]) => one !== id); };
  window.eval(source);
  const doc = window.document, $ = id => doc.getElementById(id);
  let x = 0;
  const send = (target, type, { pointerType = 'mouse', still = false, ...more } = {}) => {
    if (!still) x += 1;
    const event = new window.MouseEvent(type, { bubbles: true, cancelable: true, clientX: x, clientY: 5, ...more });
    Object.defineProperty(event, 'pointerType', { value: pointerType });
    (typeof target === 'string' ? $(target) : target).dispatchEvent(event);
    return event;
  };
  const words = () => doc.querySelector('.ux-info-words');
  return {
    window, doc, $, send, words,
    said: () => (words() && !words().hidden ? words().textContent : null),
    later: () => { const now = waiting; waiting = []; now.forEach(([, work]) => work()); },
    move: (target, more) => send(target, 'pointermove', more),
    press: (target, pointerType) => { send(target, 'pointerdown', { pointerType }); send(target, 'click', { pointerType, still: true, detail: 1 }); },
    key: (name, target = doc.activeElement) => { const event = new window.KeyboardEvent('keydown', { key: name, bubbles: true, cancelable: true }); target.dispatchEvent(event); return event; },
  };
}
const ONE = 'From 15:45 on.', TWO = 'Something else.', THREE = 'In a window.';

test('the mouse on the sign brings its words, as they are written, and they go when it leaves', () => {
  const h = harness();
  assert.equal(h.words(), null, 'nothing is added to a page before somebody asks');
  h.move('one');
  assert.equal(h.said(), ONE);
  assert.equal(h.words().querySelector('bdi').dir, 'ltr');
  assert.equal(h.words().getAttribute('role'), 'tooltip');
  assert.equal(h.$('oneMeans').hidden, true, 'what is seen is a copy');
  h.move('page');
  assert.equal(h.said(), ONE, 'a moment to go to the words');
  h.later();
  assert.equal(h.said(), null);
});

test('the mouse may go on to the words, and from one sign to the next', () => {
  const h = harness();
  h.move('one');
  h.move('page');
  h.move(h.words().querySelector('bdi'));
  h.later();
  assert.equal(h.said(), ONE);
  h.move('two');
  assert.equal(h.said(), TWO);
  assert.equal(h.doc.querySelectorAll('.ux-info-words').length, 1);
  h.send(h.doc.documentElement, 'pointerleave');
  h.later();
  assert.equal(h.said(), null, 'the mouse left the window');
});

test('a page that moves under a mouse at rest brings no words', () => {
  const h = harness();
  h.move('page');
  h.move('one', { still: true });
  assert.equal(h.said(), null);
  h.move('one');
  assert.equal(h.said(), ONE);
});

test('a finger brings them with a tap and puts them away with the next, or with a tap elsewhere', () => {
  const h = harness();
  h.move('one', { pointerType: 'touch' });
  assert.equal(h.said(), null, 'a finger that slides over it is scrolling');
  h.press('one', 'touch');
  assert.equal(h.said(), ONE);
  h.press('one', 'touch');
  assert.equal(h.said(), null);
  h.press('one', 'touch');
  h.press('two', 'touch');
  assert.equal(h.said(), TWO);
  h.send(h.words(), 'pointerdown', { pointerType: 'touch' });
  assert.equal(h.said(), TWO, 'the words themselves can be touched');
  h.press('page', 'touch');
  assert.equal(h.said(), null);
});

test('a mouse that presses the sign keeps the words it already has', () => {
  const h = harness();
  h.move('one');
  h.press('one', 'mouse');
  h.press('one', 'mouse');
  assert.equal(h.said(), ONE);
});

test('the keyboard on the sign brings them, and keeps them while the mouse goes by', () => {
  const h = harness();
  h.key('Tab');
  h.$('one').focus();
  assert.equal(h.said(), ONE);
  h.move('two');
  h.move('one');
  h.move('page');
  h.later();
  assert.equal(h.said(), ONE);
  h.$('before').focus();
  assert.equal(h.said(), null);
});

test('Escape puts the words away and does nothing else; the next Escape is the page’s again', () => {
  const h = harness();
  const heard = [];
  h.doc.addEventListener('keydown', event => heard.push(event.key), true);
  h.move('one');
  const first = h.key('Escape', h.$('page'));
  assert.deepEqual([h.said(), first.defaultPrevented, heard], [null, true, []]);
  // The mouse is still on the sign: it must leave before it asks again.
  h.move('one');
  assert.equal(h.said(), null);
  h.move('page');
  h.move('one');
  assert.equal(h.said(), ONE);
  h.key('a', h.$('page'));
  assert.equal(h.said(), ONE, 'any other key is no Escape');
  h.key('Escape', h.$('page'));
  const next = h.key('Escape', h.$('page'));
  assert.deepEqual([next.defaultPrevented, heard], [false, ['a', 'Escape']]);
});

test('in an open window the words are part of it, and go with it', () => {
  const h = harness(), dialog = h.$('window');
  dialog.setAttribute('open', '');
  h.move('three');
  assert.deepEqual([h.said(), h.words().parentNode], [THREE, dialog]);
  dialog.removeAttribute('open');
  dialog.dispatchEvent(new h.window.Event('close'));
  assert.equal(h.said(), null);
  h.move('one');
  assert.deepEqual([h.said(), h.words().parentNode], [ONE, h.doc.body], 'back on the page');
});

test('a sign whose words are not on the page says nothing', () => {
  const h = harness();
  h.move('lost');
  h.press('lost', 'touch');
  assert.equal(h.words(), null);
});
