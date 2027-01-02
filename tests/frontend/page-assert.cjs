/* node:assert/strict, in which an element of a page equals only itself.

   For node's own deepEqual two different buttons are the same: what tells them apart is kept by
   jsdom where a comparison does not look. So a test of which card has the keyboard passed with
   any card. Every file here takes its assert from this one, and a test holds that.

   The name is no ordinary word on purpose: the choice of tests for GitHub knows the files of
   this folder by their names, and "assert" stands in many tests. */
const assert = require('node:assert/strict');

const isElement = value => typeof value?.nodeType === 'number' && typeof value.nodeName === 'string';

/* Made with {}, here or by a script of the page. */
function isPlain(value) {
  if (value === null || typeof value !== 'object') return false;
  const kind = Object.getPrototypeOf(value);
  return kind === null || Object.getPrototypeOf(kind) === null;
}

/* The value itself; where it has elements, a copy with a name and a number of its own for each.
   It looks into lists and plain objects, however deep, not into a Map, a Set or a class's object. */
function named(value, numbers) {
  if (isElement(value)) {
    if (!numbers.has(value)) numbers.set(value, numbers.size + 1);
    return `<${value.nodeName.toLowerCase()}${value.id ? ` id="${value.id}"` : ''}> (${numbers.get(value)})`;
  }
  const list = Array.isArray(value);
  if (!list && !isPlain(value)) return value;
  const copy = list ? new Array(value.length) : {};
  let found = false;
  for (const [key, one] of Object.entries(value)) {
    copy[key] = named(one, numbers);
    found ||= copy[key] !== one;
  }
  return found ? Object.setPrototypeOf(copy, Object.getPrototypeOf(value)) : value;
}

for (const name of ['deepEqual', 'deepStrictEqual', 'notDeepEqual', 'notDeepStrictEqual']) {
  const compare = assert[name];
  assert[name] = (actual, expected, message) => {
    const numbers = new Map();
    compare(named(actual, numbers), named(expected, numbers), message);
  };
}

module.exports = assert;
