/*
 * static/js/page-section-moves.js and plan-week.js on the page of a section that its real view
 * renders, in English and Arabic: run through tests/test_section_moves_frontend.py. The scripts
 * run unmodified. The server's answers, where things stand on the screen and what a browser
 * does with a link are played here, so nothing waits on a clock.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const vm = require('node:vm');
const { JSDOM, VirtualConsole } = require('jsdom');

assert.ok(process.env.MV_DIR, 'Run through pytest tests/test_section_moves_frontend.py');
const R = JSON.parse(fs.readFileSync(path.join(process.env.MV_DIR, 'pages.json'), 'utf8'));
const SITE = 'http://staff.test';
// A checkout on Windows writes CRLF.
const read = (name) => fs.readFileSync(path.join(__dirname, '../../static/js', name), 'utf8').replace(/\r\n/g, '\n');
const SCRIPTS = ['plan-week.js', 'page-section-moves.js'].map((name) => [name, read(name)]);

const settle = async () => { for (let i = 0; i < 12; i += 1) await new Promise((resolve) => setImmediate(resolve)); };
const clean = (text) => String(text).replace(/\s+/g, ' ').trim();
/* The page at an address: its fields in the order of the alphabet, as the server's side kept it. */
function pageAt(address) {
  const url = new URL(address, SITE);
  const key = `${url.pathname}?${[...url.searchParams].sort().map((pair) => pair.join('=')).join('&')}`;
  assert.ok(key in R.pages, `nobody rendered ${key}`);
  return R.pages[key];
}

/* Open a section. `answer(url, n)` may give the reply: {ok, redirected, html}, 'lost', a promise
 * of either, or nothing, which is the page that the server has at that address. */
async function open(t, query = '', { answer, scripts = SCRIPTS, beside = false } = {}) {
  const errors = [];
  const virtualConsole = new VirtualConsole();
  const page = { left: 0, asked: [], scrolled: [] };
  virtualConsole.on('jsdomError', (error) => {
    if (/navigation to another Document/.test(error.message)) page.left += 1; else errors.push(error.message);
  });
  const address = `${R.section}${query}`;
  const dom = new JSDOM(pageAt(address), { url: SITE + address, runScripts: 'outside-only', virtualConsole });
  const { window } = dom;
  const { document } = window;
  t.after(() => { window.close(); assert.deepEqual(errors, []); });

  window.fetch = async (url, init) => {
    page.asked.push({ url: String(url).replace(SITE, ''), ...init, headers: { ...init.headers } });
    const reply = answer ? await answer(String(url), page.asked.length) : null;
    if (reply === 'lost') throw new TypeError('Failed to fetch');
    const { ok = true, redirected = false, html } = reply || {};
    return { ok, redirected, text: async () => (html === undefined ? pageAt(url) : html) };
  };
  window.Element.prototype.scrollIntoView = function scrollIntoView() { page.scrolled.push(this.id); };
  // Nothing is laid out here: the list's own box ends below the top of the student's, or above.
  window.Element.prototype.getBoundingClientRect = function box() {
    return this.id === 'mvCard' ? { top: beside ? 0 : 500, bottom: 900 } : { top: 0, bottom: 400 };
  };

  Object.assign(page, {
    window,
    document,
    $: (selector) => document.querySelector(selector),
    all: (selector) => [...document.querySelectorAll(selector)],
    text: (selector) => clean(document.querySelector(selector).textContent),
    here: () => window.location.pathname + window.location.search,
    focused: () => document.activeElement.id,
    said: () => document.getElementById('mvStatus').textContent,
    student: (n) => document.querySelector(`.mv-list tbody tr:nth-of-type(${n}) a`),
    /* A press. True when the script left it to the browser. */
    async press(node, init = {}) {
      const event = new window.MouseEvent('click', { bubbles: true, cancelable: true, button: 0, ...init });
      const left = node.dispatchEvent(event);
      await settle();
      return left;
    },
    async typed(selector, value) {
      const field = document.querySelector(selector);
      field.focus();
      field.value = value;
      field.dispatchEvent(new window.Event('change', { bubbles: true }));
      await settle();
    },
    async travel(how) {
      const arrived = new Promise((resolve) => { window.addEventListener('popstate', resolve, { once: true }); });
      how();
      await arrived;
      await settle();
    },
  });
  for (const [filename, source] of scripts) vm.runInContext(source, dom.getInternalVMContext(), { filename });
  await settle();
  return page;
}

function held() {
  let release;
  const promise = new Promise((resolve) => { release = resolve; });
  return { promise, release };
}

/* Each week on the page is drawn from its own classes. */
function drawn(page) {
  const weeks = page.all('#mvRoot [data-week]');
  assert.ok(weeks.length, 'a week to look at');
  for (const host of weeks) {
    const classes = JSON.parse(page.document.getElementById(host.dataset.week).textContent);
    assert.equal(host.hidden, false);
    assert.equal(host.querySelectorAll('.wk-b').length, classes.length);
  }
  return weeks.map((host) => host.dataset.week);
}

/* The day that is open in the words under a week, and the button that is pressed. */
function opened(page, part) {
  const both = page.$(`${part} .wk-both`);
  const on = (selector) => [...both.querySelectorAll(selector)].map((node) => node.dataset.day);
  return [both.dataset.view, on('.wk-day[data-on]'), on('.wk-day-b[aria-pressed=true]')];
}

// ── as the page arrives ──────────────────────────────────────────────────

test('the weeks are drawn, and nothing is asked for', async (t) => {
  const page = await open(t);
  assert.deepEqual(drawn(page), ['mvNow', 'mvAfter']);
  assert.ok(page.$('#mvCard .wk-grid--mini'));
  const ways = await open(t, `?limit=2&need=${R.needs.any}`);
  assert.deepEqual(drawn(ways), ['mvWeek']);
  // The key has the title of the week, and the marks that this week has, in the page's words.
  const kinds = new Set(JSON.parse(ways.document.getElementById('mvWeek').textContent).map((item) => item.kind));
  const words = Object.entries(JSON.parse(ways.$('.wk-lg').dataset.marks)).filter(([kind]) => kinds.has(kind));
  assert.ok(words.length >= 2, 'more than one mark');
  const [title, ...entries] = ways.$('.wk-lg').children;
  assert.equal(title.tagName, 'H3');
  assert.deepEqual(entries.map((entry) => entry.lastChild.data), words.map(([, word]) => word));
  assert.deepEqual([page.asked.length, page.left, page.said()], [0, 0, '']);
});

test('a week with no time on file is not drawn, and the other one is', async (t) => {
  const page = await open(t, '', { scripts: [] });
  page.$('#mvAfter').textContent = '[]';
  page.window.eval(SCRIPTS.map(([, source]) => source).join('\n'));
  assert.equal(page.$('[data-week=mvAfter]').hidden, true);
  assert.equal(page.$('[data-week=mvNow]').hidden, false);
});

test('of the days in words the first that changes is open, and another by its button', async (t) => {
  const page = await open(t);
  const [first] = page.all('#mvCard .wk-day-b[data-changed]');
  const last = page.all('#mvCard .wk-day-b[data-changed]').pop();
  assert.ok(first && last !== first, 'more than one day changes');
  assert.deepEqual(opened(page, '#mvCard'), ['day', [first.dataset.day], [first.dataset.day]]);
  await page.press(last.querySelector('small'));
  assert.deepEqual(opened(page, '#mvCard'), ['day', [last.dataset.day], [last.dataset.day]]);
  await page.press(page.$('#mvCard .wk-day-all'));
  assert.deepEqual(opened(page, '#mvCard'), ['all', [], ['all']]);
  assert.equal(page.asked.length, 0);
  // The next student has the days of their own week.
  await page.press(page.student(2));
  const { day } = page.$('#mvCard .wk-day-b[data-changed]').dataset;
  assert.deepEqual(opened(page, '#mvCard'), ['day', [day], [day]]);
  // Of one week it is the first day with a class.
  const ways = await open(t, `?limit=2&need=${R.needs.any}`);
  const held = ways.all('#mvWays .wk-day').find((part) => part.querySelector('.wk-dc')).dataset.day;
  assert.deepEqual(opened(ways, '#mvWays'), ['day', [held], [held]]);
});

test('without the script that draws weeks every link is an ordinary one', async (t) => {
  const page = await open(t, '', { scripts: SCRIPTS.slice(1) });
  assert.equal(await page.press(page.student(2)), true);
  assert.equal(page.asked.length, 0);
});

// ── a link of the page ───────────────────────────────────────────────────

test('a student is put in place of the one before, and nothing else of the page moves', async (t) => {
  const answer = held();
  const page = await open(t, '', { answer: () => answer.promise });
  const [title, name] = [page.$('h1'), page.text('#mvCardTitle')];
  const second = page.student(2);
  const [address, chosen, id] = [second.getAttribute('href'), clean(second.textContent), second.id];
  assert.equal(await page.press(second), false);
  assert.deepEqual(page.asked, [{ url: address.split('#')[0], credentials: 'same-origin', headers: { Accept: 'text/html' } }]);
  assert.equal(page.$('#mvRoot').getAttribute('aria-busy'), 'true');
  assert.deepEqual([page.text('#mvCardTitle'), page.here()], [name, R.section], 'still the old one');
  answer.release();
  await settle();
  assert.equal(page.text('#mvCardTitle'), chosen);
  assert.notEqual(chosen, name);
  assert.equal(page.here(), address.split('#')[0]);
  assert.equal(page.$('#mvRoot').hasAttribute('aria-busy'), false);
  assert.equal(page.$('h1'), title, 'what is around it is the same');
  assert.equal(page.student(2).getAttribute('aria-current'), 'true');
  assert.equal(page.student(2).id, id);
  assert.equal(page.all('#mvRoot noscript').length, 0, 'the buttons for a page without a script stay away');
  assert.deepEqual(drawn(page), ['mvNow', 'mvAfter']);
  assert.equal(page.left, 0);
});

test('beside the list the student is said and the focus stays, under it the eye goes there', async (t) => {
  const beside = await open(t, '', { beside: true });
  const { id } = beside.student(2);
  await beside.press(beside.student(2));
  assert.deepEqual([beside.focused(), beside.said(), beside.scrolled], [id, beside.text('#mvCardTitle'), []]);
  const under = await open(t);
  await under.press(under.student(2));
  assert.deepEqual([under.focused(), under.said(), under.scrolled], ['mvCardTitle', '', ['mvCardTitle']]);
});

test('a row is pressed like the name in it, but not its number, nor while words are marked', async (t) => {
  const page = await open(t);
  const row = () => page.student(2).closest('tr');
  const chosen = clean(page.student(2).textContent);
  await page.press(row().querySelector('.mv-id bdi'));
  const selection = page.window.getSelection();
  selection.selectAllChildren(row().querySelector('.mv-what'));
  await page.press(row().querySelector('.mv-what'));
  selection.removeAllRanges();
  await page.press(page.$('.mv-list thead th'));
  assert.equal(page.asked.length, 0);
  await page.press(row().querySelector('.mv-what'));
  assert.equal(page.asked.length, 1);
  assert.equal(page.text('#mvCardTitle'), chosen);
  // The row itself cannot hold the focus, and its link does.
  const beside = await open(t, '', { beside: true });
  await beside.press(beside.student(2).closest('tr').querySelector('.mv-what'));
  assert.equal(beside.focused(), beside.student(2).id);
});

test('with a finger the number is pressed like the rest of the row', async (t) => {
  const page = await open(t);
  const press = new page.window.MouseEvent('click', { bubbles: true, cancelable: true, button: 0 });
  Object.defineProperty(press, 'pointerType', { value: 'touch' });
  page.student(2).closest('tr').querySelector('.mv-id bdi').dispatchEvent(press);
  await settle();
  assert.equal(page.asked.length, 1);
});

test('a group is said with its number, and the focus stays on its tab', async (t) => {
  const page = await open(t);
  await page.press(page.$('#mvGroup-lose .ux-tab-count bdi'));
  assert.equal(page.$('.mv-list').dataset.group, 'lose');
  assert.deepEqual([page.focused(), page.said()], ['mvGroup-lose', page.text('#mvGroup-lose')]);
  assert.match(page.said(), /\S ?\d+$/);
  await page.press(page.$('#mvGroup-cannot'));
  assert.equal(page.said(), page.text('#mvGroup-cannot'));
});

test('the rest of a list goes on where the reader was', async (t) => {
  const page = await open(t);
  assert.equal(page.all('.mv-list tbody tr').length, 8);
  await page.press(page.$('.mv-more a'));
  assert.equal(page.all('.mv-list tbody tr').length, 11);
  assert.equal(page.focused(), page.student(9).id);
});

test('another way for the student brings the eye to the student, and the ways to their title', async (t) => {
  const page = await open(t);
  await page.press(page.$('.mv-else a'));
  assert.deepEqual([page.focused(), page.scrolled], ['mvCardTitle', ['mvCardTitle']]);
  const asks = await open(t, `?limit=9&need=${R.needs.fits}`);
  await asks.press(asks.$('#mvSay > a'));
  assert.deepEqual([asks.focused(), asks.scrolled], ['mvWaysTitle', ['mvWaysTitle']]);
  assert.deepEqual(drawn(asks), ['mvWeek']);
  const ways = await open(t, `?limit=2&need=${R.needs.any}`);
  await ways.press(ways.$('#mvBar a'));
  assert.deepEqual([ways.focused(), ways.scrolled], ['mvWhoTitle', ['mvWhoTitle']]);
  const third = await open(t, `?limit=2&need=${R.needs.any}`);
  await third.press(third.$('#mvWay-3'));
  assert.deepEqual([third.focused(), third.said(), third.scrolled], ['mvWay-3', third.text('#mvWay-3'), []]);
});

test('what is to be heard is said again when it is the same as before', async (t) => {
  const page = await open(t);
  await page.press(page.$('#mvGroup-lose'));
  const said = [];
  const note = (records) => said.push(...records.map(({ addedNodes }) => [...addedNodes].map((node) => node.data).join('')));
  new page.window.MutationObserver(note).observe(page.$('#mvStatus'), { childList: true });
  await page.press(page.$('#mvGroup-lose'));
  assert.deepEqual(said, ['', page.text('#mvGroup-lose')]);
});

test('the way that is looked at is brought into sight once the page has its shape', async (t) => {
  const page = await open(t, `?limit=2&need=${R.needs.any}`);
  const strip = page.$('.mv-ways');
  const box = (left, right) => () => ({ left, right, top: 0, bottom: 90 });
  strip.getBoundingClientRect = box(14, 376);
  const way = page.$('.mv-ways a[aria-current]').closest('li');
  way.getBoundingClientRect = box(20, 246);
  page.window.dispatchEvent(new page.window.Event('load'));
  assert.equal(strip.scrollLeft, 0, 'it is in sight already');
  way.getBoundingClientRect = box(692, 918);
  page.window.dispatchEvent(new page.window.Event('load'));
  assert.equal(strip.scrollLeft, 610, 'now it stands in the middle');
});

// ── a link to anywhere else ──────────────────────────────────────────────

test('another tab, another window and another page are the browser’s own', async (t) => {
  for (const init of [{ ctrlKey: true }, { metaKey: true }, { shiftKey: true }, { altKey: true }, { button: 1 }]) {
    const page = await open(t);
    assert.equal(await page.press(page.student(2), init), true, JSON.stringify(init));
    assert.equal(page.asked.length, 0);
  }
  const page = await open(t);
  for (const link of ['.mv-secs li:nth-of-type(2) a', '#mvCardTitle a', '#mvBack']) {
    assert.equal(await page.press(page.$(link)), true, link);
  }
  assert.equal(page.asked.length, 0);
});

test('a limit typed a moment ago goes along, to the sections and nowhere else', async (t) => {
  const page = await open(t, '', { beside: true });
  const other = page.$('.mv-secs li:nth-of-type(2) a');
  const record = page.$('#mvCardTitle a').getAttribute('href');
  page.$('#mvLimit').value = ' 9 ';
  await page.press(other);
  assert.equal(new URL(other.href).searchParams.get('limit'), '9');
  await page.press(page.$('#mvCardTitle a'));
  assert.equal(page.$('#mvCardTitle a').getAttribute('href'), record);
  await page.press(page.student(2));
  assert.match(page.asked[0].url, /limit=9/);
  assert.equal(page.$('#mvLimit').value, '9');
  // Emptied again it is not carried on, although the link still has it.
  page.$('#mvLimit').value = '';
  const link = page.$('.mv-secs li:nth-of-type(2) a');
  assert.match(link.href, /limit=9/);
  await page.press(link);
  assert.doesNotMatch(link.href, /limit/);
});

// ── a field ──────────────────────────────────────────────────────────────

test('a field that is changed counts at once, with what else is on the page', async (t) => {
  const page = await open(t);
  await page.typed('#mvLimit', ' 9 ');
  assert.equal(page.asked[0].url, `${R.section}?limit=9`);
  assert.deepEqual([page.here(), page.all('.mv-bar').length], [`${R.section}?limit=9`, 4]);
  assert.deepEqual([page.focused(), page.said()], ['mvLimit', page.text('#mvGroup-gain')]);
  const to = await open(t);
  await to.typed('#mvTo', R.only);
  assert.equal(to.asked[0].url, `${R.section}?to=${R.only}`);
  assert.deepEqual([to.focused(), to.$('#mvTo').value], ['mvTo', R.only]);
  // The student number waits for its button.
  await to.typed('#mvNeedField', '12');
  assert.equal(to.asked.length, 1);
});

test('the limit stands in the bar of the page, and what is wrong with it is said there too', async (t) => {
  const page = await open(t);
  const before = page.$('#mvLimit');
  assert.equal(page.$('#mvRoot').contains(before), false);
  await page.typed('#mvLimit', 'abc');
  const field = page.$('#mvLimit');
  assert.notEqual(field, before, 'the field of the new answer');
  assert.deepEqual([field.getAttribute('aria-invalid'), field.value, page.focused()], ['true', 'abc', 'mvLimit']);
  assert.equal(page.$('#mvLimitHint').dataset.tone, 'critical');
  assert.equal(page.all('#mvTop noscript').length, 0);
  // And it is still listened to.
  await page.typed('#mvLimit', '9');
  assert.deepEqual([page.$('#mvLimit').hasAttribute('aria-invalid'), page.here()], [false, `${R.section}?limit=9`]);
});

test('what is typed while the answer is on its way is not lost', async (t) => {
  const answer = held();
  const page = await open(t, '', { answer: () => answer.promise });
  await page.typed('#mvLimit', '9');
  page.$('#mvNeedField').focus();
  page.$('#mvNeedField').value = '47';
  answer.release();
  await settle();
  assert.deepEqual([page.focused(), page.$('#mvNeedField').value, page.$('#mvLimit').value], ['mvNeedField', '47', '9']);
});

test('who needs a place is looked for afresh, and the answer is said', async (t) => {
  // The part that is shown now is that of another student.
  const page = await open(t, `?limit=2&need=${R.needs.any}&show=leave`);
  page.$('#mvLimit').value = '9';
  page.$('#mvNeedField').focus();
  page.$('#mvNeedField').value = R.needs.fits;
  await page.press(page.$('#mvNeedGo'));
  assert.equal(page.asked[0].url, `${R.section}?limit=9&need=${R.needs.fits}`);
  assert.deepEqual([page.focused(), page.said()], ['mvNeedField', page.text('#mvSay')]);
  assert.ok(page.said().length > 20);

  const wrong = await open(t);
  wrong.$('#mvNeedField').focus();
  wrong.$('#mvNeedField').value = 'x';
  wrong.$('#mvForm').requestSubmit();
  await settle();
  assert.equal(wrong.asked[0].url, `${R.section}?need=x`);
  assert.equal(wrong.said(), wrong.text('#mvNeedError'));
  await wrong.press(wrong.$('#mvNeedClear'));
  assert.deepEqual([wrong.here(), wrong.focused(), wrong.$('#mvNeedField').value], [R.section, 'mvNeedField', '']);
});

test('Enter in the limit keeps the part that is shown', async (t) => {
  const page = await open(t, `?limit=2&need=${R.needs.any}&show=leave`);
  page.$('#mvLimit').focus();
  page.$('#mvForm').requestSubmit();
  await settle();
  assert.equal(new URL(page.asked[0].url, SITE).searchParams.get('show'), 'leave');
  assert.equal(page.said(), page.text('#mvGroup-gain'));
});

// ── answers that are late, or none ───────────────────────────────────────

test('the answer to an older press is left aside', async (t) => {
  const first = held();
  const page = await open(t, '', { answer: async (_url, n) => (n === 1 ? first.promise : null) });
  await page.press(page.student(2));
  await page.press(page.$('#mvGroup-lose'));
  assert.equal(page.$('.mv-list').dataset.group, 'lose');
  first.release();
  await settle();
  assert.equal(page.$('.mv-list').dataset.group, 'lose');
  assert.match(page.here(), /group=lose/);
  // Nor does it take the page away when it was no answer at all.
  const lost = held();
  const other = await open(t, '', { answer: async (_url, n) => (n === 1 ? lost.promise : null) });
  await other.press(other.student(2));
  await other.press(other.$('#mvGroup-lose'));
  lost.release('lost');
  await settle();
  assert.equal(other.left, 0);
});

for (const [name, reply] of [
  ['a lost connection', 'lost'],
  ['a section that is gone', { ok: false }],
  ['a sign-in page in its place', { redirected: true }],
  ['a page that is not a section', { html: '<!doctype html><p>nothing here</p>' }],
]) {
  test(`${name}: the browser goes there itself`, async (t) => {
    const page = await open(t, '', { answer: () => reply });
    const name = page.text('#mvCardTitle');
    assert.equal(await page.press(page.student(2)), false);
    assert.equal(page.left, 1);
    assert.deepEqual([page.text('#mvCardTitle'), page.here()], [name, R.section]);
  });
}

// ── back and forward ─────────────────────────────────────────────────────

test('back is the page as it was, and at the place where it was left', async (t) => {
  const page = await open(t);
  const scroller = page.$('#mvRoot').closest('main');
  const { length } = page.window.history;
  scroller.scrollTop = 340;
  await page.press(page.$('#mvGroup-lose'));
  assert.equal(page.window.history.length, length + 1);
  scroller.scrollTop = 20;
  await page.travel(() => page.window.history.back());
  assert.deepEqual([page.here(), page.asked.length], [R.section, 2]);
  assert.equal(page.$('.mv-list').dataset.group, 'gain');
  assert.deepEqual([scroller.scrollTop, page.said()], [340, page.text('#mvGroup-gain')]);
  await page.travel(() => page.window.history.forward());
  assert.equal(page.$('.mv-list').dataset.group, 'lose');
  assert.equal(page.window.history.length, length + 1, 'going back and forward adds nothing');
});

test('on the way back what was typed stays behind', async (t) => {
  const page = await open(t);
  page.$('#mvNeedField').focus();
  page.$('#mvNeedField').value = 'x';
  page.$('#mvForm').requestSubmit();
  await settle();
  assert.deepEqual([page.here(), page.$('#mvNeedField').value], [`${R.section}?need=x`, 'x']);
  await page.travel(() => page.window.history.back());
  assert.deepEqual([page.here(), page.focused(), page.$('#mvNeedField').value], [R.section, 'mvNeedField', '']);
});

test('the page stays where it is, although the browser goes to the top of a short one', async (t) => {
  const page = await open(t, `?limit=2&need=${R.needs.any}`);
  const root = page.$('#mvRoot');
  const scroller = root.closest('main');
  const { replaceChildren } = root;
  // The weeks are not drawn yet, so there is nothing to scroll for a moment.
  root.replaceChildren = (...nodes) => { replaceChildren.apply(root, nodes); scroller.scrollTop = 0; };
  scroller.scrollTop = 640;
  await page.press(page.$('#mvWay-3'));
  assert.deepEqual([page.focused(), scroller.scrollTop], ['mvWay-3', 640]);
});

test('the same address twice is one step back, and a place on the page is none to load', async (t) => {
  const page = await open(t, '', { beside: true });
  const { length } = page.window.history;
  await page.press(page.student(2));
  await page.press(page.student(2));
  assert.equal(page.window.history.length, length + 1);
  await page.travel(() => { page.window.location.hash = 'mvWho'; });
  assert.equal(page.asked.length, 2);
});
