/*
 * One person's roles: whose advisor somebody is stands on the page and is not taken away there.
 * Run through tests/test_people_names_frontend.py on the pages the real view renders, in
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
const ANSWER = { ok: true, can: [], changes: [], advisor: '', needs_password: false, warnings: [] };

async function open(t, page, answer = {}, edit = () => {}) {
  const errors = [];
  const sent = [];
  const virtualConsole = new VirtualConsole();
  virtualConsole.on('jsdomError', error => errors.push(error));
  const html = fs.readFileSync(path.join(process.env.NAMES_TEST_PAGES, `${page}.html`), 'utf8');
  const dom = new JSDOM(html, { url: 'http://admin.test/people/1/', runScripts: 'outside-only', virtualConsole });
  const { window } = dom;
  t.after(() => { window.close(); assert.deepEqual(errors.map(error => error.message), []); });
  const $ = id => window.document.getElementById(id);
  const data = JSON.parse($('ppData').textContent);
  edit(data);
  $('ppData').textContent = JSON.stringify(data);
  window.CSS = { escape: text => text };
  window.HTMLDialogElement.prototype.showModal = function () { this.open = true; };
  window.HTMLDialogElement.prototype.close = function () { this.open = false; this.dispatchEvent(new window.Event('close')); };
  window.notify = { success() {}, info() {}, error: text => assert.fail(text) };
  window.fetch = async (url, options = {}) => {
    assert.equal(url, data.urls.preview, 'only the review is asked for here');
    sent.push(JSON.parse(options.body));
    return { ok: true, status: 200, headers: { get: () => 'application/json' }, json: async () => ({ ...ANSWER, ...answer }) };
  };
  for (const one of ['shared-utils.js', 'ux-controls.js', 'people-forms.js', 'page-person.js']) {
    vm.runInContext(script(one), dom.getInternalVMContext(), { filename: one });
  }
  const card = role => $('ppRoles').querySelector(`[data-role="${role}"]`);
  const mark = role => card(role).querySelector('[data-part="on"]');
  const part = (role, name) => card(role).querySelector(`[data-part="${name}"]`);
  const choose = (field, value) => {
    field.value = value;
    field.dispatchEvent(new window.Event('change', { bubbles: true }));
  };
  const review = async () => {
    $('ppReview').click();
    await settle();
    const { roles, advisor_id } = sent.at(-1);
    return [roles.map(one => one.role).sort(), advisor_id];
  };
  return { window, $, data, sent, card, mark, part, choose, review };
}

test('an advisor\'s account: the role stays, and nothing on the page takes the students away', async t => {
  const ui = await open(t, 'person-linked', { changes: [{ kind: 'ended', role: 'Head', before: '', after: '' }] });
  const card = ui.card('advisor');
  assert.deepEqual([ui.mark('advisor').checked, ui.mark('advisor').disabled], [true, true]);
  assert.deepEqual([...card.querySelectorAll('.pp-chip > *')].map(one => one.textContent), [
    say('Advisor no. 7', 'مرشد رقم 7'), say('2 students', 'الطلاب: 2'),
  ]);
  const sign = card.querySelector('.ux-info');
  assert.equal(sign.closest('label'), null, 'a press on the sign is not a press on the switch');
  assert.equal(ui.$(sign.getAttribute('aria-describedby')).textContent, say(
    'The university portal says which students an advisor has, so this role stays whatever else you give.',
    'تحدد بوابة الجامعة طلاب كل مرشد، فيبقى هذا الدور مهما أضفت من أدوار أخرى.',
  ));
  // No other advisor, no "No advisor", no last day.
  assert.deepEqual([...card.querySelectorAll('button, select, input')], [ui.mark('advisor'), sign]);
  assert.equal(ui.$('ppBar').hidden, true, 'nothing is changed yet');

  assert.deepEqual([ui.mark('head').checked, ui.mark('head').disabled], [true, false]);
  ui.mark('head').click();
  assert.equal(ui.$('ppBar').hidden, false);
  assert.deepEqual(await ui.review(), [['advisor'], '']);
  ui.$('ppUndo').click();
  assert.equal(ui.$('ppBar').hidden, true);
  assert.deepEqual([ui.mark('head').checked, ui.mark('advisor').checked], [true, true]);
  const first = [...ui.$('ppRoles').querySelectorAll('.pp-switch')].find(one => !one.disabled);
  assert.equal(ui.window.document.activeElement, first, 'the focus is not on a switch that is fixed');
});

test('an advisor\'s account from before that rule: the page shows what it holds', async t => {
  const without = await open(t, 'person-linked', {}, data => { data.held = data.held.filter(one => one.role !== 'advisor'); });
  assert.deepEqual([without.mark('advisor').checked, without.mark('advisor').disabled], [false, false]);
  assert.equal(without.$('ppBar').hidden, true, 'opening the page changes nothing');
  without.mark('advisor').click();
  assert.equal(without.$('ppBar').hidden, false, 'the role can be given back');
  assert.ok(without.card('advisor').querySelector('.pp-advises'));
  assert.equal(without.part('advisor', 'until'), null);
  assert.deepEqual(await without.review(), [['advisor', 'head'], '']);

  const changes = [{ kind: 'changed', role: 'Advisor', before: 'until 2020-01-31', after: '' }];
  const ended = await open(t, 'person-linked', { changes }, data => { data.held.find(one => one.role === 'advisor').ends_on = '2020-01-31'; });
  assert.deepEqual([ended.mark('advisor').checked, ended.mark('advisor').disabled], [true, false]);
  assert.equal(ended.part('advisor', 'until').value, '2020-01-31');
  assert.ok(ended.card('advisor').querySelector('.pp-ended'), 'that it has ended is said');
  assert.equal(ended.$('ppBar').hidden, true);
  ended.choose(ended.part('advisor', 'until'), '');
  assert.equal(ended.$('ppBar').hidden, false);
  await ended.review();
  assert.equal(ended.$('ppChanges').textContent.replace(/\s+/g, ' ').trim(), say(
    'Changed Advisor Was: until 2020-01-31 Becomes: no last day',
    'تغيّر Advisor كان: until 2020-01-31 يصبح: دون تاريخ انتهاء',
  ));
});

test('an account of nobody: the advisor is chosen from those without an account', async t => {
  const name = process.env.NAMES_TEST_ALIKE;
  const ui = await open(t, 'person-nobody', { advisor: name, warnings: ['Look.'] });
  assert.deepEqual([ui.mark('advisor').checked, ui.mark('advisor').disabled], [false, false]);
  ui.mark('advisor').click();
  const list = ui.$('ppAdvisor');
  assert.deepEqual([...list.options].map(one => [one.value, one.textContent]), [
    ['', say('Choose…', 'اختر…')], ['9', `${name} (CS)`],
  ]);
  ui.choose(ui.part('advisor', 'until'), '2099-01-31');
  assert.deepEqual(await ui.review(), [['advisor', 'head'], '']);
  assert.equal(ui.sent.at(-1).roles.find(one => one.role === 'advisor').ends_on, '2099-01-31');

  ui.choose(ui.$('ppAdvisor'), '9');
  assert.equal(ui.$('ppAdvisor').value, '9');
  assert.equal(ui.window.document.activeElement, ui.$('ppAdvisor'));
  assert.equal(ui.part('advisor', 'until'), null, 'who advises, advises without a last day');
  assert.deepEqual(await ui.review(), [['advisor', 'head'], '9']);
  assert.equal(ui.sent.at(-1).roles.find(one => one.role === 'advisor').ends_on, '');
  assert.equal(ui.$('ppReviewDialog').open, true);
  assert.deepEqual([...ui.$('ppChanges').children].map(one => one.textContent.trim()), [
    `${say('Account of the advisor', 'حساب المرشد')} ${name}`,
  ]);
  assert.deepEqual([...ui.$('ppWarnings').children].map(one => one.textContent), ['Look.']);

  // Off again: the choice goes with the role.
  ui.mark('advisor').click();
  assert.equal(ui.$('ppBar').hidden, true);
  ui.mark('advisor').click();
  assert.equal(ui.$('ppAdvisor').value, '');
});

test('where every advisor has an account there is nobody to choose', async t => {
  const ui = await open(t, 'person-nobody', {}, data => { data.advisors = []; });
  ui.mark('advisor').click();
  assert.equal(ui.$('ppAdvisor'), null);
  assert.equal(ui.card('advisor').querySelector('.ux-field-hint').textContent, say('Every advisor has an account.', 'لكل مرشد حساب.'));
});
