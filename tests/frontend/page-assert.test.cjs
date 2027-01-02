/* The assert that every page test uses: node's own, and an element equals only itself. */
const assert = require('./page-assert.cjs');
const { test } = require('node:test');
const { JSDOM } = require('jsdom');

const page = new JSDOM(
  '<button id="save">Save</button><button>Save</button><input><p class="a">1</p><p class="b">1</p>',
  { runScripts: 'outside-only' },
).window;
const { document } = page;
const [one, two] = document.querySelectorAll('button');
const field = document.querySelector('input');
const all = selector => document.querySelectorAll(selector);
const EQUAL = ['deepEqual', 'deepStrictEqual'];
const OTHER = ['notDeepEqual', 'notDeepStrictEqual'];

/* Both ways round, for each of the four comparisons. */
function same(actual, expected) {
  for (const name of EQUAL) assert[name](actual, expected);
  for (const name of OTHER) assert.throws(() => assert[name](actual, expected), { code: 'ERR_ASSERTION' });
}
function differ(actual, expected, says = /./) {
  for (const name of EQUAL) {
    assert.throws(() => assert[name](actual, expected), error => {
      assert.equal(error.code, 'ERR_ASSERTION');
      assert.match(error.message, says);
      return true;
    });
  }
  for (const name of OTHER) assert[name](actual, expected);
}
class Card { constructor(button) { this.button = button; } }
/* A list that holds itself. */
function round(button) {
  const list = [button];
  list.push(list, { list });
  return list;
}

test('an element equals only itself, wherever it stands', () => {
  for (const hold of [
    button => button,
    button => [button],
    button => [1, { at: [button] }],
    button => ({ [Symbol.for('at')]: button }),
    button => new Map([['a', 1], ['at', { button }]]),
    button => new Map([[button, 1]]),
    button => new Set([1, button]),
    button => new Set([[button], [button, 1]]),
    button => new Card(button),
    button => Object.assign(Object.create(null), { button }),
    button => page.eval('button => [button]')(button),
    round,
  ]) {
    same(hold(one), hold(one));
    differ(hold(one), hold(two));
  }
  differ([one, two], [two, one]);
  differ([one], [field]);
  differ([one], [null]);
  differ([one], [one, two]);
  same(new Set([one, two]), new Set([two, one]));
  differ(new Set([[one], [one]]), new Set([[one], [two]]));
  same([document.activeElement], [document.body]);
  differ([document.activeElement], [document.documentElement]);
});

test('the lists that a page gives are held by their elements', () => {
  same(all('p'), all('p'));
  differ(all('.a'), all('.b'));
  differ(document.getElementsByClassName('a'), document.getElementsByClassName('b'));
  differ([...all('.a')], [...all('.b')]);
  differ(all('.a')[0].childNodes, all('.b')[0].childNodes);
});

test('what node refuses is refused, with an element in it or without', () => {
  const mark = Symbol('mark');
  differ({ at: one, [mark]: 1 }, { at: one, [mark]: 2 });
  differ([one], [one.outerHTML]);
  differ([, one], [undefined, one]);
  differ({ at: one, n: 0 }, { at: one, n: -0 });
  differ([one, '1'], [one, 1]);
  differ({ at: one }, Object.assign(Object.create(null), { at: one }));
  differ((function () { return arguments; })(one), { 0: one });
  differ(page.eval('[document.querySelector("button")]'), [one]);
  differ(page.eval('[1]'), [1]);
  for (const name of [...EQUAL, ...OTHER]) {
    for (const given of [[], [undefined], [one]]) {
      assert.throws(() => assert[name](...given), { code: 'ERR_MISSING_ARGS' }, `${name} of ${given.length}`);
    }
  }
});

test('all else is equal as in node', () => {
  same({ a: [1, 'x', null, undefined, NaN], b: new Map([[1, new Set([2])]]) }, { a: [1, 'x', null, undefined, NaN], b: new Map([[1, new Set([2])]]) });
  same(round(1), round(1));
  // A record of a test, not an element.
  same({ nodeType: 1, nodeName: 'P' }, { nodeType: 1, nodeName: 'P' });
  assert.throws(() => assert(0), { code: 'ERR_ASSERTION' });
});

test('a failure says which elements, in the words of the test', () => {
  differ([1, { at: one }], [1, { at: two }], /two different elements at \[1\]\[at\]: <button id="save">Save<\/button> and <button>Save<\/button>/);
  assert.throws(() => assert.deepEqual([one], [two], 'the card has the keyboard'), error => {
    assert.match(error.message, /^the card has the keyboard \(two different elements at \[0\]: /);
    assert.match(error.stack.split('\n').find(line => /^\s+at /.test(line)), /page-assert\.test\.cjs/);
    return true;
  });
  const own = new TypeError('mine');
  assert.throws(() => assert.deepEqual(one, two, own), error => error === own);
  assert.throws(() => assert.notDeepEqual(one, one, own), error => error === own);
  assert.notDeepEqual(one, two, own);
});
