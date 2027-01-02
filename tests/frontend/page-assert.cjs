/* node:assert/strict, in which an element of a page equals only itself.

   For node's own deepEqual two different buttons are the same: what tells them apart is kept by
   jsdom where a comparison does not look. So a test of which card has the keyboard passed with
   any card. Here node compares as ever, and where it finds two values equal, each element in them
   must be the same one too. Every file here takes its assert from this one, and a test holds that.

   The name is no ordinary word on purpose: the choice of tests for GitHub knows the files of
   this folder by their names, and "assert" stands in many tests. */
const assert = require('node:assert/strict');
const { isDeepStrictEqual, types } = require('node:util');

/* An element, a text or a document of a page; not a plain object with the same fields. */
const isNode = value => typeof value?.nodeType === 'number' && !Object.hasOwn(value, 'nodeType');
const drawn = value => (value?.outerHTML ?? value?.nodeName ?? String(value)).slice(0, 120);
const keysOf = value => [
  ...Object.keys(value),
  ...Object.getOwnPropertySymbols(value).filter(key => Object.prototype.propertyIsEnumerable.call(value, key)),
];

/* Of two values that node finds equal: the first place with two different elements, in words.
   `above` has the pairs on the way here, for a value that holds itself. */
function otherElement(one, two, at = '', above = []) {
  if (one === two || one === null || typeof one !== 'object') return '';
  if (isNode(one) || isNode(two)) return `two different elements${at && ` at ${at}`}: ${drawn(one)} and ${drawn(two)}`;
  if (above.some(pair => pair[0] === one && pair[1] === two)) return '';
  const way = [...above, [one, two]];
  if (types.isMap(one) || types.isSet(one)) {
    const left = [...two];
    for (const entry of one) {
      const same = left.findIndex(other => isDeepStrictEqual(entry, other) && !otherElement(entry, other, at, way));
      if (same < 0) return `an element${at && ` at ${at}`} that only one ${types.isMap(one) ? 'Map' : 'Set'} has`;
      left.splice(same, 1);
    }
  }
  for (const key of keysOf(one)) {
    const found = otherElement(one[key], two[key], `${at}[${String(key)}]`, way);
    if (found) return found;
  }
  return '';
}

for (const name of ['deepEqual', 'deepStrictEqual']) {
  const nodes = assert[name];
  assert[name] = function equal(...args) {
    nodes(...args);
    const [actual, expected, message] = args;
    const found = otherElement(actual, expected);
    if (!found) return;
    if (message instanceof Error) throw message;
    throw new assert.AssertionError({
      message: message ? `${message} (${found})` : `Expected the same elements, but there are ${found}`,
      actual, expected, operator: name, stackStartFn: equal,
    });
  };
}
for (const name of ['notDeepEqual', 'notDeepStrictEqual']) {
  const nodes = assert[name];
  assert[name] = (...args) => {
    try {
      nodes(...args);
    } catch (error) {
      if (args.length < 2 || !otherElement(args[0], args[1])) throw error;
    }
  };
}

module.exports = assert;
