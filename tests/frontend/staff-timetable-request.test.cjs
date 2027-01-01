/*
 * static/js/page-staff-timetable-request.js and plan-week.js on the
 * request pages their real views render, with replies the real action endpoint gave, in English
 * and Arabic: run through tests/test_timetable_request_frontend.py. The scripts run unmodified.
 * Time, the clock of a press, the connection and what a browser does with a submitted form are
 * played here, so nothing waits and nothing depends on how fast the machine is.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const vm = require('node:vm');
const { JSDOM, VirtualConsole } = require('jsdom');

assert.ok(process.env.TTR_DIR, 'Run through pytest tests/test_timetable_request_frontend.py');
const DIR = process.env.TTR_DIR;
const R = JSON.parse(fs.readFileSync(path.join(DIR, 'replies.json'), 'utf8'));
const AR = R.language === 'ar';
// A checkout on Windows writes CRLF.
const read = (name) => fs.readFileSync(path.join(__dirname, '../../static/js', name), 'utf8').replace(/\r\n/g, '\n');
const SCRIPTS = ['plan-week.js', 'page-staff-timetable-request.js'].map((name) => [name, read(name)]);

const copy = (value) => JSON.parse(JSON.stringify(value));
const settle = async () => { for (let i = 0; i < 12; i += 1) await new Promise((resolve) => setImmediate(resolve)); };
const clean = (text) => String(text).replace(/\s+/g, ' ').trim();
const filled = (sentence, parts) => sentence.replace(/\{(\w+)\}/g, (all, name) => parts[name]);
const CHANGES = ['SP211', 'SP212', 'SP202'];

/* Open a page. `answer(request, n)` may give the reply: {status, type, body}, 'lost', a promise of
 * either, or nothing, which is the server taking a save: one version further each time. */
async function open(t, { html = R.pages.open, answer, clipboard = 'works', secure = true, before, by = 'navigate' } = {}) {
  const errors = [];
  const virtualConsole = new VirtualConsole();
  const page = { navigations: 0, requests: [], posts: [], sent: [], copied: [], timers: new Map(), clock: 10000 };
  virtualConsole.on('jsdomError', (error) => {
    if (/navigation to another Document/.test(error.message)) page.navigations += 1; else errors.push(error.message);
  });
  const dom = new JSDOM(html, { url: 'http://staff.test/ops/timetable-requests/x/', runScripts: 'outside-only', virtualConsole });
  const { window } = dom;
  const { document } = window;
  t.after(() => { window.close(); assert.deepEqual(errors, []); });

  let nextTimer = 0;
  window.setTimeout = (callback, wait) => { nextTimer += 1; page.timers.set(nextTimer, { callback, wait }); return nextTimer; };
  window.clearTimeout = (id) => { page.timers.delete(id); };
  Object.defineProperty(window, 'isSecureContext', { configurable: true, value: secure });
  // How the page was reached. A browser that does not tell gives an empty list.
  window.performance.getEntriesByType = (type) => (type === 'navigation' && by ? [{ type: by }] : []);
  const writeText = async (text) => { if (clipboard === 'refuses') throw new Error('NotAllowedError'); page.copied.push(text); };
  Object.defineProperty(window.navigator, 'clipboard', { configurable: true, value: clipboard === 'none' ? undefined : { writeText } });
  // A browser fires `formdata` whenever it reads a form's entries, for a script or to post it.
  // jsdom does not.
  window.FormData = class extends window.FormData {
    constructor(form, submitter) {
      super(form, submitter);
      const event = new window.Event('formdata', { bubbles: true });
      event.formData = this;
      form.dispatchEvent(event);
    }
  };
  // A submit the script did not stop: the browser would post the form and leave the page.
  document.addEventListener('submit', (event) => {
    if (event.defaultPrevented) return;
    event.preventDefault();
    const entries = [...new window.FormData(event.target, event.submitter)];
    page.posts.push(Object.fromEntries(entries));
    page.sent.push(entries);
  });
  window.fetch = async (url, init = {}) => {
    const entries = [...init.body];
    const request = { url, method: init.method, headers: init.headers, credentials: init.credentials, body: Object.fromEntries(entries) };
    page.requests.push(request);
    page.sent.push(entries);
    let reply = answer ? await answer(request, page.requests.length) : null;
    if (reply === 'lost') throw new TypeError('Failed to fetch');
    if (!reply) reply = { ...R.replies.saved, body: { ...R.replies.saved.body, version: Number(request.body.version) + 1 } };
    return {
      ok: reply.status < 400, status: reply.status, redirected: Boolean(reply.redirected),
      headers: { get: (name) => (name === 'Content-Type' ? reply.type : null) },
      json: async () => copy(reply.body),
    };
  };

  Object.assign(page, {
    window, document,
    $: (id) => document.getElementById(id),
    text: (id) => clean(document.getElementById(id).textContent),
    job: (code) => document.querySelector(`.rq-job[data-code="${code}"]`),
    id: (code) => page.job(code).dataset.id,
    radio: (code, value) => page.job(code).querySelector(`input[value="${value}"]`),
    label: (code, value) => page.radio(code, value).closest('label'),
    reason: (code) => page.job(code).querySelector('select'),
    marked: () => Object.fromEntries(CHANGES.map((code) => {
      const on = page.job(code).querySelector('input:checked');
      return [code, on ? on.value : ''];
    })),
    button: (value) => [...document.querySelectorAll(`#ttrForm button[value="${value}"]`)].at(-1),
    /* A press with a mouse or a finger on the mark's label, as the radio gets it: `at` in ms. */
    async mouse(node, at) {
      page.clock = at === undefined ? page.clock + 1000 : at;
      const event = new window.MouseEvent('click', { bubbles: true, cancelable: true, detail: 1 });
      Object.defineProperty(event, 'timeStamp', { value: page.clock });
      node.focus();
      node.dispatchEvent(event);
      await settle();
    },
    /* The space bar on a radio, held down for `repeats` more, as Chromium, Chrome and Edge
       have it: a press the page leaves alone fires a click when the key is let go, but only
       on a radio that is not chosen. On a chosen one nothing but the keys reach the page. */
    async space(node, repeats = 0) {
      const key = (type, repeat) => node.dispatchEvent(new window.KeyboardEvent(type, { key: ' ', code: 'Space', bubbles: true, cancelable: true, repeat }));
      node.focus();
      let down = false;
      for (let n = 0; n <= repeats; n += 1) down = key('keydown', n > 0) || down;
      if (key('keyup', false) && down && !node.checked) node.click();
      await settle();
    },
    /* An arrow key on a radio: the browser chooses it and fires a click with no `detail`. */
    async arrow(node) { node.focus(); node.click(); await settle(); },
    async choose(code, value) {
      const select = page.reason(code);
      select.value = value;
      select.dispatchEvent(new window.Event('change', { bubbles: true }));
      await settle();
    },
    async press(value) { const node = page.button(value); assert.ok(node, `no ${value} button`); node.click(); await settle(); },
  });

  // In a browser a form's control hides the form's own property of the same name, so here
  // `form.action` is the buttons named "action". jsdom keeps the property.
  const form = document.getElementById('ttrForm');
  if (form && form.elements.namedItem('action')) {
    Object.defineProperty(form, 'action', { configurable: true, get: () => form.elements.namedItem('action') });
  }

  // What a person did while the scripts were still on their way.
  if (before) before(page);
  for (const [filename, source] of SCRIPTS) vm.runInContext(source, dom.getInternalVMContext(), { filename });
  await settle();
  return page;
}

function held() {
  let release;
  const promise = new Promise((resolve) => { release = resolve; });
  return { promise, release };
}

/* A reply that waits for the first request only. */
function firstWaits() {
  const first = held();
  return { first, answer: async (request, n) => (n === 1 ? first.promise : null) };
}

// ── as the page arrives ──────────────────────────────────────────────────

test('the page counts, offers no Save of its own and sends nothing by being opened', async (t) => {
  const page = await open(t);
  assert.equal(page.$('ttrSave').hidden, true);
  assert.equal(page.text('ttrCount'), filled(R.words.some, { n: 0, all: 3 }));
  assert.equal(page.button('finish').getAttribute('aria-disabled'), 'true');
  assert.equal(page.button('finish').disabled, false, 'a disabled button could not be pressed to find what is missing');
  assert.equal(page.document.querySelectorAll('.rq-ans label[title]').length, 0);
  assert.deepEqual([page.requests.length, page.posts.length], [0, 0]);
});

test('marks made before the script was there are saved when it comes, like any other', async (t) => {
  const page = await open(t, {
    before: (early) => {
      early.radio('SP211', 'DONE').checked = true;
      early.radio('SP212', 'NOT_POSSIBLE').checked = true;
      early.reason('SP212').value = 'FULL';
    },
  });
  assert.equal(page.requests.length, 1);
  const { body } = page.requests[0];
  assert.deepEqual(CHANGES.map((code) => [body[`answer-${page.id(code)}`], body[`reason-${page.id(code)}`]]), [['DONE', ''], ['NOT_POSSIBLE', 'FULL'], ['', '']]);
  assert.equal(page.text('ttrSaved'), R.words.saved);
  await page.mouse(page.radio('SP211', 'DONE'));
  assert.equal(page.marked().SP211, '', 'and pressed again it is taken off');
});

test('marks that came with the page are not saved again, a reason changed early is', async (t) => {
  const page = await open(t, { html: R.pages.marked });
  assert.equal(page.requests.length, 0);
  const early = await open(t, { html: R.pages.marked, before: (it) => { it.reason('SP212').value = 'LATER'; } });
  assert.deepEqual(early.requests.map(({ body }) => body[`reason-${early.id('SP212')}`]), ['LATER']);
});

test('marks a refused press brought back are not stored: they are saved, once', async (t) => {
  const page = await open(t, { html: R.pages.refused });
  assert.ok(page.$('ttfErrors'), 'the press was refused');
  assert.deepEqual(page.marked(), { SP211: '', SP212: 'NOT_POSSIBLE', SP202: 'DONE' });
  assert.equal(page.requests.length, 1);
  const { body } = page.requests[0];
  assert.deepEqual(CHANGES.map((code) => body[`answer-${page.id(code)}`]), ['', 'NOT_POSSIBLE', 'DONE']);
  assert.equal(page.text('ttrSaved'), R.words.saved);
});

test('coming back, a reason the browser brought with the page gives way to the one stored', async (t) => {
  const before = (it) => { it.reason('SP212').value = 'LATER'; it.reason('SP211').value = 'FULL'; };
  const page = await open(t, { html: R.pages.marked, by: 'back_forward', before });
  assert.deepEqual([page.reason('SP212').value, page.reason('SP211').value], ['FULL', '']);
  assert.equal(page.requests.length, 0);
  await page.choose('SP212', 'LATER');
  assert.equal(page.requests.at(-1).body[`reason-${page.id('SP212')}`], 'LATER', 'chosen now, it is saved');
  const untold = await open(t, { html: R.pages.marked, by: '' });
  assert.equal(untold.requests.length, 0);
});

test('a reason left at a change that has no use for it is nothing to save', async (t) => {
  const page = await open(t, { html: R.pages.marked, before: (it) => { it.reason('SP211').value = 'FULL'; } });
  assert.equal(page.requests.length, 0);
});

// ── saving ───────────────────────────────────────────────────────────────

test('a mark is saved at the address of the form, with every mark and the version but no typed word', async (t) => {
  const page = await open(t);
  page.$('ttrMessage').value = 'not yet for the student';
  page.$('ttrNote').value = 'not yet for the department';
  const version = page.$('ttrVersion').value;
  await page.mouse(page.radio('SP211', 'DONE'));
  assert.equal(page.requests.length, 1);
  const [request] = page.requests;
  assert.equal(request.url, R.action);
  assert.deepEqual([request.method, request.headers.Accept, request.credentials], ['POST', 'application/json', 'same-origin']);
  const expected = { csrfmiddlewaretoken: page.document.querySelector('[name=csrfmiddlewaretoken]').value, version, action: 'save' };
  for (const code of CHANGES) Object.assign(expected, { [`answer-${page.id(code)}`]: code === 'SP211' ? 'DONE' : '', [`reason-${page.id(code)}`]: '' });
  assert.deepEqual(request.body, expected);
  assert.equal(page.$('ttrVersion').value, String(Number(version) + 1));
  assert.equal(page.text('ttrStatus'), R.replies.saved.body.status);
  assert.equal(page.$('ttrStatus').dataset.status, R.replies.saved.body.status_code);
  assert.equal(page.text('ttrSaved'), R.words.saved);
  assert.equal(page.$('ttrSaved').dataset.kind, 'ok');
  assert.equal(page.$('ttrMessage').value, 'not yet for the student', 'still there to be sent');
});

test('one save at a time: what is pressed during a save goes after it, with the new version', async (t) => {
  const { first, answer } = firstWaits();
  const page = await open(t, { answer });
  const version = Number(page.$('ttrVersion').value);
  await page.mouse(page.radio('SP211', 'DONE'));
  assert.equal(page.text('ttrSaved'), R.words.saving);
  await page.mouse(page.radio('SP212', 'DONE'));
  await page.mouse(page.radio('SP202', 'DONE'));
  assert.equal(page.requests.length, 1);
  first.release(null);
  await settle();
  assert.equal(page.requests.length, 2, 'two presses, one save after the first');
  const second = page.requests[1].body;
  assert.equal(second.version, String(version + 1));
  assert.deepEqual(CHANGES.map((code) => second[`answer-${page.id(code)}`]), ['DONE', 'DONE', 'DONE']);
});

for (const [name, failure, words] of [
  ['a refusal', () => R.replies.invalid, () => R.replies.invalid.body.error],
  ['a lost connection', () => 'lost', () => R.words.not_saved],
  ['a page that is not an answer', () => ({ status: 502, type: 'text/html' }), () => R.words.not_saved],
]) {
  test(`${name} is said, loses nothing and is not the end of saving`, async (t) => {
    const page = await open(t, { answer: (request, n) => (n === 1 ? failure() : null) });
    const version = page.$('ttrVersion').value;
    const label = page.text('ttrSave');
    await page.mouse(page.radio('SP211', 'DONE'));
    assert.equal(page.text('ttrSaved'), words());
    assert.equal(page.$('ttrSaved').dataset.kind, 'no');
    assert.equal(page.$('ttrVersion').value, version);
    assert.equal(page.marked().SP211, 'DONE');
    assert.equal(page.$('ttrSave').hidden, false, 'nothing else would try this mark again');
    assert.equal(page.text('ttrSave'), label, 'it saves: there is nothing new to show');
    await page.mouse(page.radio('SP212', 'DONE'));
    const again = page.requests[1].body;
    assert.deepEqual([again.version, again[`answer-${page.id('SP211')}`], again[`answer-${page.id('SP212')}`]], [version, 'DONE', 'DONE']);
    assert.equal(page.text('ttrSaved'), R.words.saved);
    assert.equal(page.$('ttrSave').hidden, true, 'marks save themselves again');
  });
}

test('the last mark, not saved, is saved by the Save button, which then stays under the keyboard', async (t) => {
  const page = await open(t, { answer: (request, n) => (n === 1 ? 'lost' : null) });
  const save = page.$('ttrSave');
  await page.mouse(page.radio('SP211', 'DONE'));
  save.focus();
  await page.press('save');
  assert.deepEqual([page.requests.length, page.posts.length], [2, 0], 'saved without leaving the page');
  assert.equal(page.requests[1].body[`answer-${page.id('SP211')}`], 'DONE');
  assert.equal(page.text('ttrSaved'), R.words.saved);
  assert.equal(page.document.activeElement, save, 'hidden, it would drop the keyboard to the top of the page');
  assert.equal(save.hidden, false);
  await page.mouse(page.radio('SP212', 'DONE'));
  assert.equal(save.hidden, true);
});

test('after "somebody else changed it" nothing more is saved, not even what was waiting', async (t) => {
  const first = held();
  const page = await open(t, { answer: () => first.promise });
  await page.mouse(page.radio('SP211', 'DONE'));
  await page.mouse(page.radio('SP212', 'DONE'));
  first.release(R.replies.changed);
  await settle();
  assert.equal(R.replies.changed.body.code, 'CASE_CHANGED');
  assert.equal(page.text('ttrSaved'), R.replies.changed.body.error);
  await page.mouse(page.radio('SP202', 'DONE'));
  assert.equal(page.requests.length, 1);
  assert.equal(page.text('ttrSaved'), R.replies.changed.body.error);
  assert.deepEqual(page.marked(), { SP211: 'DONE', SP212: 'DONE', SP202: 'DONE' });
  // What is on file now is one press away, and what was typed goes along to be drawn again.
  assert.equal(page.$('ttrSave').hidden, false);
  assert.equal(page.text('ttrSave'), R.words.show_now);
  page.$('ttrMessage').value = 'typed already';
  assert.equal(page.posts.length, 0);
  await page.press('save');
  assert.deepEqual(page.posts.map((post) => [post.action, post.message]), [['save', 'typed already']]);
  assert.equal(page.requests.length, 1);
});

for (const [name, reply, words] of [
  ['a student who is another advisor\'s now', () => R.replies.gone, () => R.replies.gone.body.error],
  ['an account that may no longer do this', () => ({ status: 403, type: 'text/html' }), () => R.words.not_here],
  ['a session that has ended', () => ({ status: 200, type: 'text/html', redirected: true }), () => R.words.not_here],
]) {
  test(`${name}: said, and nothing more is saved from this page`, async (t) => {
    const page = await open(t, { answer: reply });
    await page.mouse(page.radio('SP211', 'DONE'));
    assert.equal(page.text('ttrSaved'), words());
    assert.equal(page.$('ttrSaved').dataset.kind, 'no');
    await page.mouse(page.radio('SP212', 'DONE'));
    await page.choose('SP202', 'FULL');
    assert.equal(page.requests.length, 1);
    assert.equal(page.text('ttrSaved'), words(), 'not "it is saved when you finish"');
    assert.equal(page.$('ttrSave').hidden, true, 'there is nothing of it left to show');
  });
}

test('Save and Enter keep the marks without leaving the page', async (t) => {
  const page = await open(t);
  // The first submit button of the form, which Enter in a field presses.
  const enter = page.$('ttrForm').querySelector('button[type=submit]');
  assert.equal(enter.value, 'save');
  enter.click();
  await settle();
  assert.deepEqual([page.requests.length, page.posts.length], [1, 0]);
});

// ── marking ──────────────────────────────────────────────────────────────

test('pressing a chosen mark again takes it off and saves that, a double click does not', async (t) => {
  const page = await open(t);
  const done = page.radio('SP211', 'DONE');
  const sent = () => page.requests.at(-1).body[`answer-${page.id('SP211')}`];
  await page.mouse(done, 1000);
  await page.mouse(done, 1200);
  assert.equal(done.checked, true, 'the second half of a double click');
  assert.equal(page.requests.length, 1);
  await page.mouse(done, 1800);
  assert.equal(done.checked, false);
  assert.equal(sent(), '');
  assert.equal(page.text('ttrCount'), filled(R.words.some, { n: 0, all: 3 }));
  await page.mouse(done, 3000);
  assert.equal(sent(), 'DONE', 'and back');
});

test('one quick press on each of two courses is no double click', async (t) => {
  const page = await open(t, { html: R.pages.marked });
  await page.mouse(page.radio('SP202', 'DONE'), 5000);
  await page.mouse(page.radio('SP211', 'DONE'), 5300);
  assert.deepEqual(page.marked(), { SP211: '', SP212: 'NOT_POSSIBLE', SP202: 'DONE' });
  assert.equal(page.requests.at(-1).body[`answer-${page.id('SP211')}`], '');
});

test('the space bar chooses a mark, takes a chosen one off, and held down does it once', async (t) => {
  const page = await open(t);
  const done = page.radio('SP211', 'DONE');
  const sent = () => page.requests.at(-1).body[`answer-${page.id('SP211')}`];
  const label = page.label('SP211', 'DONE');
  await page.space(done);
  assert.deepEqual([done.checked, sent(), label.title], [true, 'DONE', R.words.clear_mark]);
  await page.space(done);
  assert.deepEqual([done.checked, sent(), label.hasAttribute('title')], [false, '', false]);
  assert.equal(page.text('ttrCount'), filled(R.words.some, { n: 0, all: 3 }));
  assert.equal(page.requests.length, 2);
  assert.equal(page.document.activeElement, done, 'the keyboard stays on it');
  await page.space(done);
  await page.space(done, 3);
  assert.deepEqual([done.checked, sent()], [false, '']);
  assert.equal(page.requests.length, 4);
  // Any other key, and the space bar anywhere else on the form, is the browser's.
  await page.space(done, 2);
  const others = [[done, 'a'], [done, 'Tab'], [page.$('ttrMessage'), ' '], [page.reason('SP211'), ' ']];
  for (const [node, key] of others) {
    assert.equal(node.dispatchEvent(new page.window.KeyboardEvent('keydown', { key, bubbles: true, cancelable: true })), true);
  }
  assert.equal(done.checked, true);
});

test('a mark that was stored when the page arrived can be taken off, and says so', async (t) => {
  const page = await open(t, { html: R.pages.marked });
  assert.deepEqual(page.marked(), { SP211: 'DONE', SP212: 'NOT_POSSIBLE', SP202: '' });
  assert.equal(page.label('SP211', 'DONE').title, R.words.clear_mark);
  assert.equal(page.label('SP211', 'NOT_POSSIBLE').hasAttribute('title'), false);
  await page.mouse(page.radio('SP211', 'DONE'));
  assert.equal(page.marked().SP211, '');
  assert.equal(page.label('SP211', 'DONE').hasAttribute('title'), false);
  assert.equal(page.requests[0].body[`answer-${page.id('SP211')}`], '');
});

test('the label of a mark is what a mouse presses, and it works through the label', async (t) => {
  const page = await open(t);
  page.label('SP211', 'NOT_POSSIBLE').dispatchEvent(new page.window.MouseEvent('click', { bubbles: true, cancelable: true, detail: 1 }));
  await settle();
  assert.equal(page.marked().SP211, 'NOT_POSSIBLE');
  assert.equal(page.requests.length, 1);
  assert.equal(page.document.activeElement, page.reason('SP211'));
});

test('choosing "not possible" with the mouse goes on to the reason, with the keyboard it does not', async (t) => {
  const page = await open(t);
  await page.arrow(page.radio('SP211', 'DONE'));
  await page.arrow(page.radio('SP211', 'NOT_POSSIBLE'));
  assert.equal(page.document.activeElement, page.radio('SP211', 'NOT_POSSIBLE'), 'arrow keys stay among the marks');
  assert.equal(page.marked().SP211, 'NOT_POSSIBLE', 'an arrow chooses, it does not take off');
  await page.arrow(page.radio('SP211', 'DONE'));
  await page.arrow(page.radio('SP211', 'NOT_POSSIBLE'));
  assert.equal(page.marked().SP211, 'NOT_POSSIBLE');
  assert.equal(page.requests.length, 4, 'every arrow is saved');
  await page.mouse(page.radio('SP212', 'NOT_POSSIBLE'));
  assert.equal(page.document.activeElement, page.reason('SP212'));
  await page.choose('SP212', 'FULL');
  await page.mouse(page.radio('SP212', 'DONE'));
  await page.mouse(page.radio('SP212', 'NOT_POSSIBLE'));
  assert.equal(page.document.activeElement, page.radio('SP212', 'NOT_POSSIBLE'), 'the reason is chosen already');
});

test('a chosen reason is saved', async (t) => {
  const page = await open(t);
  await page.mouse(page.radio('SP211', 'NOT_POSSIBLE'));
  await page.choose('SP211', 'FULL');
  assert.equal(page.requests.length, 2);
  assert.equal(page.requests[1].body[`reason-${page.id('SP211')}`], 'FULL');
});

test('the line counts the answers, and Finish is ready only when every one is complete', async (t) => {
  const page = await open(t);
  const ready = () => page.button('finish').getAttribute('aria-disabled') === 'false';
  await page.mouse(page.radio('SP211', 'DONE'));
  assert.equal(page.text('ttrCount'), filled(R.words.some, { n: 1, all: 3 }));
  await page.mouse(page.radio('SP212', 'DONE'));
  await page.mouse(page.radio('SP202', 'NOT_POSSIBLE'));
  assert.equal(page.text('ttrCount'), filled(R.words.reason, { course: 'SP202' }));
  assert.equal(ready(), false, 'not possible needs its reason');
  await page.choose('SP202', 'PORTAL_REFUSED');
  assert.equal(page.text('ttrCount'), R.words.all);
  assert.equal(ready(), true);
  await page.choose('SP202', '');
  assert.equal(page.text('ttrCount'), filled(R.words.reason, { course: 'SP202' }));
  assert.equal(ready(), false);
});

test('pressing Finish too early goes to the first answer missing and sends nothing', async (t) => {
  const page = await open(t);
  await page.press('finish');
  assert.equal(page.document.activeElement, page.radio('SP211', 'DONE'));
  await page.mouse(page.radio('SP211', 'DONE'));
  await page.mouse(page.radio('SP202', 'DONE'));
  await page.press('finish');
  assert.equal(page.document.activeElement, page.radio('SP212', 'DONE'));
  await page.mouse(page.radio('SP212', 'NOT_POSSIBLE'));
  page.button('finish').focus();
  await page.press('finish');
  assert.equal(page.document.activeElement, page.reason('SP212'));
  assert.deepEqual([page.posts.length, page.requests.length], [0, 3]);
});

// ── pressing a button ────────────────────────────────────────────────────

/* What the script posts in this test is posted by pytest to the real endpoint afterwards. */
test('what is marked, typed and finished reaches the form as the server takes it', async (t) => {
  const page = await open(t);
  await page.mouse(page.radio('SP211', 'DONE'));
  await page.mouse(page.radio('SP212', 'NOT_POSSIBLE'));
  await page.choose('SP212', 'FULL');
  await page.mouse(page.radio('SP202', 'DONE'));
  await page.mouse(page.radio('SP202', 'DONE'));
  await page.mouse(page.radio('SP202', 'DONE'));
  page.$('ttrMessage').value = 'Your changes are in the portal.';
  await page.press('finish');
  assert.equal(page.posts.length, 1);
  const [posted] = page.posts;
  assert.deepEqual([posted.action, posted.message, posted.version], ['finish', 'Your changes are in the portal.', page.$('ttrVersion').value]);
  fs.writeFileSync(path.join(DIR, 'posted.json'), JSON.stringify(page.sent));
});

test('a press waits for the save in flight and is then sent once, however often it is pressed', async (t) => {
  const { first, answer } = firstWaits();
  const page = await open(t, { answer });
  const version = Number(page.$('ttrVersion').value);
  for (const code of CHANGES) await page.mouse(page.radio(code, 'DONE'));
  await page.press('finish');
  await page.press('finish');
  assert.equal(page.posts.length, 0, 'it would name a version that is about to be gone');
  first.release(null);
  await settle();
  assert.equal(page.requests.length, 1, 'the press carries the marks that were waiting');
  assert.equal(page.posts.length, 1);
  assert.equal(page.posts[0].version, String(version + 1));
  assert.deepEqual(CHANGES.map((code) => page.posts[0][`answer-${page.id(code)}`]), ['DONE', 'DONE', 'DONE']);
});

test('a mark made while a press waits is saved first', async (t) => {
  const replies = [held(), held()];
  const page = await open(t, { answer: (request, n) => replies[n - 1].promise });
  const version = Number(page.$('ttrVersion').value);
  await page.mouse(page.radio('SP211', 'DONE'));
  await page.press('ask');
  await page.mouse(page.radio('SP212', 'DONE'));
  replies[0].release(null);
  await settle();
  assert.deepEqual([page.requests.length, page.posts.length], [2, 0]);
  replies[1].release(null);
  await settle();
  assert.deepEqual(page.posts.map((post) => [post.action, post.version]), [['ask', String(version + 2)]]);
});

for (const action of ['ask', 'forward']) {
  test(`${action}: pressed twice it is sent once, with every mark, taken off ones too`, async (t) => {
    const page = await open(t, { html: R.pages.marked });
    await page.mouse(page.radio('SP211', 'DONE'));
    await page.press(action);
    await page.press(action);
    assert.equal(page.posts.length, 1);
    assert.equal(page.posts[0].action, action);
    // A browser posts nothing for a pair with neither pressed, which would keep the old mark.
    assert.deepEqual(CHANGES.map((code) => page.posts[0][`answer-${page.id(code)}`]), ['', 'NOT_POSSIBLE', '']);
  });
}

test('coming back with the Back button reads the page again', async (t) => {
  const page = await open(t);
  const shown = async (persisted) => {
    page.window.dispatchEvent(Object.assign(new page.window.Event('pageshow'), { persisted }));
    await settle();
  };
  await shown(false);
  assert.equal(page.navigations, 0);
  await shown(true);
  assert.equal(page.navigations, 1);
});

// ── the list for the portal ──────────────────────────────────────────────

test('the list is copied as the page holds it, and the button says so for a moment', async (t) => {
  const page = await open(t);
  const button = page.$('ttrCopy');
  const resting = clean(button.textContent);
  assert.equal(button.hidden, false);
  assert.equal(button.type, 'button', 'copying posts nothing');
  button.click();
  await settle();
  assert.deepEqual(page.copied, [button.dataset.text]);
  const lines = page.copied[0].split('\n');
  assert.equal(lines[0], `${R.student.name} (${R.student.id})`);
  assert.deepEqual(lines.slice(1).map((line) => CHANGES.find((code) => line.includes(code))), CHANGES);
  assert.equal(clean(button.textContent), R.words.copied);
  const [timer] = [...page.timers.values()];
  assert.equal(timer.wait, 2000);
  timer.callback();
  assert.equal(clean(button.textContent), resting);
  assert.deepEqual([page.posts.length, page.requests.length], [0, 0]);
});

test('where the browser cannot copy there is no button to press', async (t) => {
  for (const options of [{ clipboard: 'none' }, { secure: false }]) {
    const page = await open(t, options);
    assert.equal(page.$('ttrCopy').hidden, true, JSON.stringify(options));
  }
  const refused = await open(t, { clipboard: 'refuses' });
  refused.$('ttrCopy').click();
  await settle();
  assert.equal(refused.$('ttrCopy').hidden, true);
  assert.notEqual(clean(refused.$('ttrCopy').textContent), R.words.copied);
});

test('a request that is over has nothing to mark, and its list can still be copied', async (t) => {
  const page = await open(t, { html: R.pages.finished });
  assert.equal(page.document.querySelectorAll('#ttrForm input[type=radio], #ttrSave, #ttrCount').length, 0);
  page.$('ttrCopy').click();
  await settle();
  assert.equal(page.copied.length, 1);
  await page.press('change');
  assert.deepEqual(page.posts.map((post) => post.action), ['change'], 'its one button posts as a form does');
  // An answer posted empty takes the stored one off.
  assert.deepEqual(Object.keys(page.posts[0]).filter((name) => name.startsWith('answer-')), []);
  assert.equal(page.requests.length, 0);
});

// ── the drawn week, on both sides ────────────────────────────────────────

for (const side of ['open', 'finished', 'student']) {
  test(`the drawn week stands in place of the lines (${side})`, async (t) => {
    const page = await open(t, { html: R.pages[side] });
    const classes = JSON.parse(page.$('ttrWeek').textContent);
    // The place a course leaves is drawn and is no class.
    const held = classes.filter((one) => one.kind !== 'alt');
    const week = page.document.querySelector('[data-week="ttrWeek"]');
    assert.ok(held.length >= 6, 'a week to draw');
    assert.equal(week.hidden, false);
    assert.equal(page.$('ttrWeekLines').hidden, true);
    assert.equal(week.querySelectorAll('.wk-b').length, classes.length);
    assert.equal(week.querySelectorAll('.sr-only li').length, held.length);
    assert.equal(week.querySelector('.sr-only').getAttribute('aria-label'), AR ? 'المحاضرات حسب اليوم' : 'Classes by day');
    if (AR) {
      const rest = week.querySelector('.wk-grid').cloneNode(true);
      for (const run of rest.querySelectorAll('bdi[dir=ltr]')) run.remove();
      assert.doesNotMatch(rest.textContent, /[A-Za-z]/, 'no English in an Arabic week');
    }
  });
}

test('the three weeks to compare are all drawn, and begin at one hour', async (t) => {
  const page = await open(t);
  const weeks = [...page.document.querySelectorAll('.rq-week')];
  assert.deepEqual(weeks.map((week) => week.dataset.of), ['before', 'asked', 'answers']);
  const first = weeks.map((week) => clean(week.querySelector('.wk-tm').textContent));
  assert.equal(new Set(first).size, 1, first.join());
  assert.equal(page.document.querySelector('input[name=week]:checked').value, 'answers', 'it opens with what the answers come to');
});

// ── what follows from an answer ──────────────────────────────────────────

test('after each save the checks, the words for the student and the week are those of the answers', async (t) => {
  const page = await open(t, { answer: () => R.replies.complete });
  assert.equal(page.$('ttrRead').hidden, true, 'nothing to read before every change has its answer');
  await page.mouse(page.radio('SP211', 'DONE'));
  await page.mouse(page.radio('SP212', 'DONE'));
  await page.mouse(page.radio('SP202', 'DONE'));
  const drawn = new JSDOM(R.replies.complete.body.parts).window.document;
  const part = (id) => drawn.querySelector(`[data-into="${id}"]`);
  for (const id of ['ttrFound', 'ttrRead']) assert.equal(page.text(id), clean(part(id).textContent), id);
  assert.ok(page.text('ttrRead').length > 20);
  assert.equal(page.$('ttrRead').hidden, false);
  assert.equal(page.text('ttrCount'), R.words.all);
  const week = page.$('ttrWeekOf-answers').querySelector('[data-week]');
  const classes = JSON.parse(part('ttrWeekOf-answers').querySelector('script').textContent);
  assert.equal(week.querySelectorAll('.wk-b').length, classes.length, 'the week that came is drawn, not left as lines');
  for (const id of ['ttrFound', 'ttrRead', 'ttrWeekOf-answers']) assert.equal(page.$(id).getAttribute('aria-busy'), 'false', id);
});

test('what does not follow from the answers any more is not shown as if it did', async (t) => {
  const reply = held();
  const page = await open(t, { html: R.pages.marked, answer: () => reply.promise });
  await page.mouse(page.radio('SP202', 'DONE'));
  assert.equal(page.$('ttrFound').getAttribute('aria-busy'), 'true', 'the answer to this one is on its way');
  reply.release('lost');
  await settle();
  assert.equal(page.$('ttrRead').hidden, true, 'these are not the words that would be sent');
  assert.equal(page.text('ttrCount'), '');
  assert.equal(page.$('ttrFound').getAttribute('aria-busy'), 'false');
});

test('only the last of two answers in a row draws what follows from them', async (t) => {
  const replies = [held(), held()];
  const page = await open(t, { answer: (request, n) => replies[n - 1].promise });
  const before = page.$('ttrFound').innerHTML;
  await page.mouse(page.radio('SP211', 'DONE'));
  await page.mouse(page.radio('SP212', 'DONE'));
  replies[0].release(null);
  await settle();
  assert.equal(page.$('ttrFound').innerHTML, before, 'already of the past');
  assert.equal(page.$('ttrFound').getAttribute('aria-busy'), 'true');
  replies[1].release(null);
  await settle();
  assert.equal(page.$('ttrFound').getAttribute('aria-busy'), 'false');
});

test('where two classes meet, a button refuses one of them and asks why', async (t) => {
  const page = await open(t, { html: R.pages.clash });
  const box = page.document.querySelector('#ttrFound [role=alert]');
  const ways = [...box.querySelectorAll('button[data-refuse]')];
  assert.ok(ways.length >= 1);
  assert.equal(page.document.querySelectorAll('.wk-b[data-clash="true"]').length % 2, 0);
  assert.ok(page.document.querySelector('#ttrWeekOf-answers .wk-b[data-clash="true"]'), 'and the week shows it');
  const [way] = ways;
  const job = [...page.document.querySelectorAll('.rq-job')].find((one) => one.dataset.id === way.dataset.refuse);
  way.click();
  await settle();
  assert.equal(job.querySelector('input:checked').value, 'NOT_POSSIBLE');
  assert.equal(page.document.activeElement, job.querySelector('select'));
  assert.deepEqual(page.requests.map(({ body }) => body[`answer-${way.dataset.refuse}`]), ['NOT_POSSIBLE']);
  assert.equal(page.posts.length, 0, 'it is an answer like any other, not a press of the form');
});

test('the panel to hand it over has the keyboard, closes with Escape and keeps what was written', async (t) => {
  const page = await open(t);
  const panel = page.$('ttrHandOver');
  const outside = () => page.document.body.dispatchEvent(new page.window.Event('pointerdown', { bubbles: true }));
  const toggle = async (on) => { panel.open = on; await settle(); panel.dispatchEvent(new page.window.Event('toggle')); await settle(); };
  assert.equal(panel.open, false);
  await toggle(true);
  assert.equal(page.document.activeElement, page.$('ttrNote'));
  page.$('ttrNote').dispatchEvent(new page.window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
  assert.equal(panel.open, false);
  assert.equal(page.document.activeElement, panel.querySelector('summary'));
  await toggle(true);
  outside();
  assert.equal(panel.open, false, 'a press anywhere else closes it');
  await toggle(true);
  page.$('ttrNote').value = 'Please open a seat.';
  outside();
  assert.equal(panel.open, true, 'but not over words that were written');
});

test('whoever comes back to the page starts at what the press came to', async (t) => {
  const page = await open(t, { html: R.pages.refused });
  assert.equal(page.document.activeElement, page.$('ttfErrors'));
  const quiet = await open(t);
  assert.equal(quiet.document.activeElement, quiet.document.body);
});

test('with no time on file for anything, the week stays as lines', async (t) => {
  const page = await open(t, { html: R.pages.untimed });
  const week = page.document.querySelector('[data-week="ttrWeek"]');
  assert.equal(week.hidden, true);
  assert.equal(week.children.length, 0);
  assert.equal(page.$('ttrWeekLines').hidden, false);
  assert.ok(page.$('ttrWeekLines').children.length >= 3);
});
