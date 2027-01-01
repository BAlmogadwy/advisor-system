/*
 * One person's names: joining another entry into this one, and taking this one apart.
 * Run through tests/test_people_names_frontend.py on the page its real view renders, in
 * English and Arabic. The page scripts run unmodified; only the answers of the server are
 * written here, and a request the test does not expect fails it.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const vm = require('node:vm');
const { JSDOM, VirtualConsole } = require('jsdom');

assert.ok(process.env.NAMES_TEST_PAGES, 'Run through pytest tests/test_people_names_frontend.py');
const AR = process.env.NAMES_TEST_LANGUAGE === 'ar';
const say = (en, ar) => (AR ? ar : en);
const script = name => fs.readFileSync(path.join(__dirname, '../../static/js', name), 'utf8');
const settle = async () => { for (let i = 0; i < 12; i++) await new Promise(resolve => setImmediate(resolve)); };
const MARKUP = '<img src=x onerror=alert(1)>';

/* `answer(route, body)` is the server: [data, status], or a promise of it. */
async function open(t, answer) {
  const errors = [];
  const sent = [];
  const told = [];
  const went = [];
  const virtualConsole = new VirtualConsole();
  virtualConsole.on('jsdomError', error => {
    if (/navigation/.test(error.message)) went.push(true);
    else errors.push(error);
  });
  const html = fs.readFileSync(path.join(process.env.NAMES_TEST_PAGES, 'person-names.html'), 'utf8');
  const dom = new JSDOM(html, { url: 'http://admin.test/names/1/?made=2', runScripts: 'outside-only', virtualConsole });
  const { window } = dom;
  t.after(() => { window.close(); assert.deepEqual(errors.map(error => error.message), []); });
  const $ = id => window.document.getElementById(id);
  const data = JSON.parse($('pnData').textContent);
  window.HTMLDialogElement.prototype.showModal = function () { this.open = true; };
  window.HTMLDialogElement.prototype.close = function () { this.open = false; this.dispatchEvent(new window.Event('close')); };
  window.notify = { success() {}, info() {}, error: text => told.push(text) };
  window.fetch = async (url, options = {}) => {
    const route = Object.keys(data.urls).find(name => data.urls[name] === url);
    const body = JSON.parse(options.body);
    sent.push([route, body]);
    const [found, status = 200] = await answer(route, body);
    return { ok: status < 300, status, headers: { get: () => 'application/json' }, json: async () => found };
  };
  for (const one of ['shared-utils.js', 'icons.js', 'ux-controls.js', 'people-forms.js', 'page-person-names.js']) {
    vm.runInContext(script(one), dom.getInternalVMContext(), { filename: one });
  }
  const submit = async form => {
    form.dispatchEvent(new window.Event('submit', { cancelable: true, bubbles: true }));
    await settle();
  };
  const choose = async (field, value) => {
    field.value = value;
    field.dispatchEvent(new window.Event('change', { bubbles: true }));
    await settle();
  };
  const type = text => {
    $('pnSearch').value = text;
    $('pnSearch').dispatchEvent(new window.Event('input', { bubbles: true }));
  };
  const found = () => [...$('pnFound').querySelectorAll('li')].map(one => one.querySelector('bdi').textContent);
  return { window, $, data, sent, told, went, submit, choose, type, found };
}

const preview = extra => ({
  ok: true, lines: ['One.', MARKUP], warnings: [], accounts: [], account: null, needs_password: false, seen: 'first', ...extra,
});
const BOTH = [{ id: 5, username: 'five', is: ['Advisor'] }, { id: 6, username: 'six', is: [] }];

/* A search waits a quarter of a second for the next letter. */
const pause = () => new Promise(resolve => { setTimeout(resolve, 300); });

test('the nearly equal name is there at once, and a yes sends what was seen', async t => {
  const ui = await open(t, (route, body) => [body.seen ? { ok: true, url: '/there/' } : preview()]);
  assert.deepEqual(ui.found(), [process.env.NAMES_TEST_ALIKE]);
  assert.equal(ui.$('pnFoundNote').textContent, say('Nearly the same name:', 'أسماء قريبة جدًا من هذا الاسم:'));
  assert.equal(ui.window.location.search, '', 'a reload does not tell the result again');
  const button = ui.$('pnFound').querySelector('button');
  const other = Number(button.dataset.person);
  button.click();
  await settle();
  assert.equal(ui.$('pnDialog').open, true);
  assert.equal(ui.$('pnTitle').textContent, say('Join the two entries?', 'دمج السجلين؟'));
  assert.deepEqual([...ui.$('pnLines').children].map(one => one.textContent), ['One.', MARKUP]);
  assert.equal(ui.$('pnDialog').querySelector('img'), null, 'a name is text, never markup');
  for (const hidden of ['pnWarnings', 'pnAccountField', 'pnPasswordField', 'pnError']) assert.equal(ui.$(hidden).hidden, true, hidden);
  await ui.submit(ui.$('pnForm'));
  assert.deepEqual(ui.sent, [['same', { other }], ['same', { other, seen: 'first', password: '' }]]);
  assert.equal(ui.went.length, 1);
  assert.equal(ui.$('pnYes').disabled, true, 'no second yes while the page goes on');
  await ui.submit(ui.$('pnForm'));
  assert.equal(ui.sent.length, 2);
});

test('a refusal before the dialog is told and opens nothing', async t => {
  const ui = await open(t, () => [{ error: 'Not now.', code: 'PLANNER_BUSY' }, 409]);
  ui.$('pnFound').querySelector('button').click();
  await settle();
  assert.deepEqual(ui.told, ['Not now.']);
  assert.notEqual(ui.$('pnDialog').open, true);
  assert.equal(ui.$('pnFound').querySelector('button').disabled, false);
});

test('another account that stays is a new preview, and a refused one is not kept', async t => {
  const ui = await open(t, (route, body) => {
    if (body.seen) return [{ ok: true, url: '/there/' }];
    if (body.account === 6) return [preview({ accounts: BOTH, account: 6, needs_password: true, seen: 'six', warnings: ['Look.'] })];
    return [preview({ accounts: BOTH, account: 5 })];
  });
  ui.$('pnFound').querySelector('button').click();
  await settle();
  assert.deepEqual([...ui.$('pnAccount').options].map(one => [one.value, one.textContent]), [['5', 'five · Advisor'], ['6', 'six']]);
  assert.equal(ui.$('pnAccount').value, '5');
  assert.equal(ui.$('pnAccountField').hidden, false);
  assert.equal(ui.$('pnWarnings').hidden, true);
  await ui.choose(ui.$('pnAccount'), '6');
  assert.equal(ui.$('pnAccount').value, '6');
  assert.equal(ui.$('pnPasswordField').hidden, false);
  assert.equal(ui.$('pnWarnings').hidden, false);
  assert.equal(ui.$('pnWarnings').textContent, 'Look.');
  ui.$('pnPassword').value = 'mine';
  await ui.submit(ui.$('pnForm'));
  const { other } = ui.sent[0][1];
  assert.deepEqual(ui.sent.at(-1), ['same', { other, account: 6, seen: 'six', password: 'mine' }]);
});

test('an account that cannot go leaves the choice as it was', async t => {
  const ui = await open(t, (route, body) => (
    body.account ? [{ error: 'Not your own.', code: 'OWN_ACCOUNT' }, 409] : [preview({ accounts: BOTH, account: 5 })]));
  ui.$('pnFound').querySelector('button').click();
  await settle();
  await ui.choose(ui.$('pnAccount'), '6');
  assert.equal(ui.$('pnError').textContent, 'Not your own.');
  assert.equal(ui.$('pnAccount').value, '5');
  assert.equal(ui.$('pnYes').disabled, false);
  await ui.submit(ui.$('pnForm'));
  assert.equal(ui.sent.at(-1)[1].account, undefined, 'the yes is to what was shown');
});

test('when something changed meanwhile the new preview is shown with the reason', async t => {
  let previews = 0;
  const ui = await open(t, (route, body) => {
    if (body.seen === 'first') return [{ error: 'Changed.', code: 'CHANGED_MEANWHILE' }, 409];
    if (body.seen) return [{ ok: true, url: '/there/' }];
    previews += 1;
    return [previews === 1 ? preview() : preview({ lines: ['Two.'], seen: 'second' })];
  });
  ui.$('pnFound').querySelector('button').click();
  await settle();
  await ui.submit(ui.$('pnForm'));
  assert.equal(ui.$('pnLines').textContent, 'Two.');
  assert.equal(ui.$('pnError').textContent, 'Changed.');
  await ui.submit(ui.$('pnForm'));
  assert.equal(ui.sent.at(-1)[1].seen, 'second');
  assert.equal(ui.went.length, 1);
});

test('the search asks the server, says what it found, and an empty one offers the near names', async t => {
  const person = (id, name) => ({ id, name, is: ['Teacher', MARKUP] });
  const answers = {
    many: { ok: true, people: [person(7, 'Omar')], more: true },
    one: { ok: true, people: [person(8, MARKUP)], more: false },
    none: { ok: true, people: [], more: false },
  };
  const ui = await open(t, (route, body) => (answers[body.text] ? [answers[body.text]] : [{ error: 'No.' }, 400]));
  const search = async text => { ui.type(text); await pause(); await settle(); return ui.$('pnFoundNote').textContent; };
  assert.equal(await search('  many '), say('There are more. Type a little more.', 'النتائج أكثر من ذلك. اكتب المزيد.'));
  assert.deepEqual(ui.found(), ['Omar']);
  ui.type('on'); // and one more letter at once: one question, not two
  assert.equal(await search('one'), '');
  assert.deepEqual(ui.found(), [MARKUP]);
  assert.equal(ui.$('pnFound').querySelector('img'), null);
  assert.match(ui.$('pnFound').querySelector('button').getAttribute('aria-label'), /img/, 'the button says for whom it is');
  assert.equal(await search('none'), say('No other entry matches.', 'لا يوجد سجل آخر بهذا النص.'));
  assert.equal(await search('broken'), 'No.');
  assert.deepEqual(ui.found(), []);
  assert.equal(await search(' '), say('Nearly the same name:', 'أسماء قريبة جدًا من هذا الاسم:'));
  assert.deepEqual(ui.found(), [process.env.NAMES_TEST_ALIKE]);
  assert.deepEqual(ui.sent.map(([route, body]) => [route, body.text]), ['many', 'one', 'none', 'broken'].map(text => ['search', text]));
});

test('a slow answer to an older search does not replace a newer one', async t => {
  const waiting = {};
  const ui = await open(t, (route, body) => new Promise(resolve => { waiting[body.text] = resolve; }));
  ui.type('old');
  await pause();
  ui.type('new');
  await pause();
  waiting.new([{ ok: true, people: [{ id: 2, name: 'New', is: [] }], more: false }]);
  await settle();
  waiting.old([{ ok: true, people: [{ id: 1, name: 'Old', is: [] }], more: false }]);
  await settle();
  assert.deepEqual(ui.found(), ['New']);
});

test('two people: each name starts where it belongs and goes where it is put', async t => {
  const ui = await open(t, (route, body) => [body.seen ? { ok: true, url: '/there/' } : preview()]);
  const names = [...ui.$('pnApart').querySelectorAll('[data-key]')];
  const now = () => Object.fromEntries(names.map(one => [one.dataset.key, one.value]));
  assert.ok(names.length > 1);
  const parts = Object.keys(ui.data.begins);
  assert.deepEqual([...ui.$('pnPart').options].map(one => one.value), parts);
  assert.equal(parts.length, 3);
  assert.deepEqual(now(), ui.data.begins[parts[0]]);
  for (const part of parts.reverse()) {
    await ui.choose(ui.$('pnPart'), part);
    assert.deepEqual(now(), ui.data.begins[part], part);
  }
  names[0].value = 'both';
  await ui.submit(ui.$('pnApart'));
  assert.equal(ui.$('pnTitle').textContent, say('Take this entry apart?', 'فصل هذا السجل؟'));
  assert.equal(ui.$('pnYes').textContent, say('Yes, two people', 'نعم، شخصان'));
  await ui.submit(ui.$('pnForm'));
  const body = { part: parts.at(-1), names: { ...ui.data.begins[parts.at(-1)], [names[0].dataset.key]: 'both' } };
  assert.deepEqual(ui.sent, [['apart', body], ['apart', { ...body, seen: 'first', password: '' }]]);
});
