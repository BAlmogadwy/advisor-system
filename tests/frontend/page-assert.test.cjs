/* The assert that every page test uses: an element equals only itself, and all else is compared
 * as node:assert/strict does it. */
const assert = require('./page-assert.cjs');
const { test } = require('node:test');
const { JSDOM } = require('jsdom');

const page = new JSDOM('<button id="save">Save</button><button>Save</button><input>', { runScripts: 'outside-only' }).window;
const [one, two] = page.document.querySelectorAll('button');
const field = page.document.querySelector('input');
const differ = (actual, expected, says) => assert.throws(() => assert.deepEqual(actual, expected), error => {
  assert.equal(error.code, 'ERR_ASSERTION');
  if (says) assert.match(error.message, says);
  return true;
});

test('an element equals only itself, in lists and objects too, however deep', () => {
  assert.deepEqual(one, one);
  assert.deepEqual([one, { at: [two] }, 1], [one, { at: [two] }, 1]);
  assert.deepStrictEqual([page.document.activeElement], [page.document.body]);
  differ(one, two);
  differ([one], [two], /<button id="save"> \(1\)[^]*<button> \(2\)/);
  differ([one, two], [two, one]);
  differ({ at: { it: one } }, { at: { it: two } });
  differ([[one], 1], [[one], 2]);
  differ([one], [field]);
  differ([one], [null]);
  differ([one], [one, two]);
  assert.throws(() => assert.deepStrictEqual([one], [two]), { code: 'ERR_ASSERTION' });
});

test('not the same is said of two elements, and never of one', () => {
  for (const name of ['notDeepEqual', 'notDeepStrictEqual']) {
    assert[name]([one], [two]);
    assert.throws(() => assert[name]([one], [one]), { code: 'ERR_ASSERTION' });
  }
});

test('a list from the page is still no list of ours, with an element in it or without', () => {
  const [theirs, held] = [page.eval('[1]'), page.eval('[document.querySelector("button")]')];
  differ(theirs, [1]);
  differ(held, [one]);
  assert.deepEqual([...held], [one]);
  const both = page.eval('[{ at: document.querySelector("button") }, { at: document.querySelectorAll("button")[1] }]');
  differ(both[0], both[1]);
});

test('all else is compared as before, with the words of the test', () => {
  assert.deepEqual({ a: [1, 'x', null, undefined, NaN], b: new Map([[1, 2]]) }, { a: [1, 'x', null, undefined, NaN], b: new Map([[1, 2]]) });
  differ([1], ['1']);
  differ([, 1], [undefined, 1]);
  assert.throws(() => assert.deepEqual([one], [two], 'the card has the keyboard'), /^AssertionError.*: the card has the keyboard/);
  assert.throws(() => assert(0), { code: 'ERR_ASSERTION' });
});
