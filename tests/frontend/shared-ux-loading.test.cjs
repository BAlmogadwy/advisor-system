/*
 * The mark of a button at work (static/js/shared-ux.js): run through
 * tests/test_shared_ux_grouped_sort_frontend.py.
 *
 * A disabled button whose words say that something is on its way gets the turning ring by itself and
 * loses it again. A page may also mark a button of its own, as the sign-in does when it sends: that
 * mark is the page's, and a change elsewhere on the page never takes it away.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const vm = require('node:vm');
const { JSDOM } = require('jsdom');

const UX = fs.readFileSync(path.join(__dirname, '../../static/js/shared-ux.js'), 'utf8');

async function page(t, body) {
  const dom = new JSDOM(`<!doctype html><html><body><main>${body}</main></body></html>`, {
    url: 'http://ux.test/', runScripts: 'outside-only',
  });
  t.after(() => dom.window.close());
  vm.runInContext(UX, dom.getInternalVMContext());
  const { document } = dom.window;
  return {
    button: document.querySelector('button'),
    line: document.getElementById('ux-loading-bar'),
    async seen() {
      await new Promise((resolve) => setTimeout(resolve, 0));
      return document.querySelector('button').classList.contains('ux-loading');
    },
    async elsewhere() {
      document.querySelector('main').append(document.createElement('p'));
      return this.seen();
    },
  };
}

test('a disabled button that says it is at work is marked, and no longer when it is done', async (t) => {
  const { button, line, seen } = await page(t, '<button>Save</button>');
  button.textContent = 'Saving...';
  button.disabled = true;
  assert.equal(await seen(), true);
  assert.ok(line.classList.contains('active'));
  button.textContent = 'Save';
  button.disabled = false;
  assert.equal(await seen(), false);
  assert.ok(!line.classList.contains('active'));
});

test('a mark the page set itself stays until the page takes it away', async (t) => {
  const one = await page(t, '<button>Sign in</button>');
  one.button.classList.add('ux-loading');
  one.button.disabled = true;
  assert.equal(await one.elsewhere(), true);
  one.button.classList.remove('ux-loading');
  one.button.disabled = false;
  assert.equal(await one.elsewhere(), false);
});
