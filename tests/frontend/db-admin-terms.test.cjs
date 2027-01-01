/*
 * DB Admin's System Defaults panel (static/js/page-db-admin.js): what a change of the
 * planning or the running term does is said before it is made. Run through
 * tests/test_db_admin_frontend.py, whose page has two sections of 1448/2 on file: one
 * with a class time, in which one student is registered; and two electives for the men,
 * one for the women.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const vm = require('node:vm');
const { JSDOM, VirtualConsole } = require('jsdom');

assert.ok(process.env.DBA_TEST_HTML, 'Run through pytest tests/test_db_admin_frontend.py');
const template = fs.readFileSync(process.env.DBA_TEST_HTML, 'utf8');
const script = name => fs.readFileSync(path.join(__dirname, '../../static/js', name), 'utf8');
const settle = async () => { for (let i = 0; i < 10; i++) await new Promise(resolve => setImmediate(resolve)); };
const AR = process.env.DBA_TEST_LANGUAGE === 'ar';
const say = (en, ar) => (AR ? ar : en);

const terms = (planning, running) => {
  const [[year, term], [currentYear, currentTerm]] = [planning, running].map(one => one.split('/').map(Number));
  return { academic_year: year, term, currentYear, currentTerm };
};

/* The panel, opened. `yes` is the answer to the question; `refused` that of the server. */
async function panel(t, { yes = true, refused = null } = {}) {
  const errors = [];
  const virtualConsole = new VirtualConsole();
  virtualConsole.on('jsdomError', error => errors.push(error.message));
  const dom = new JSDOM(template, { url: 'http://admin.test/db-admin/', runScripts: 'outside-only', virtualConsole });
  const { window } = dom;
  t.after(() => { window.close(); assert.deepEqual(errors, []); });
  const $ = id => window.document.getElementById(id);
  const asked = [], sent = [];
  window.notify = { success() {}, error() {}, warning() {} };
  window.dlg = { confirm: async options => { asked.push(options); return yes; } };
  window.fetch = async (url, options = {}) => {
    assert.equal(url, '/ops/settings/defaults/');
    if (options.method === 'POST') sent.push(JSON.parse(options.body));
    const data = options.method !== 'POST' ? terms('1448/1', '1448/1') : refused || { message: 'saved', ...sent.at(-1) };
    return { ok: !data.error, status: 200, headers: { get: () => 'application/json' }, json: async () => data };
  };
  for (const name of ['shared-utils.js', 'page-db-admin.js']) {
    vm.runInContext(script(name), dom.getInternalVMContext(), { filename: name });
  }
  window.document.querySelector('a[data-panel="defaults"]').click();
  await settle();
  /* What the question says, or what the panel says where none is asked. */
  const save = async (planning, running) => {
    const wanted = terms(planning, running);
    for (const [id, name] of [['dYear', 'academic_year'], ['dTerm', 'term'], ['dCurYear', 'currentYear'], ['dCurTerm', 'currentTerm']]) {
      $(id).value = String(wanted[name]);
    }
    const before = asked.length;
    $('dSave').click();
    await settle();
    if (asked.length === before) return $('dOut').textContent;
    const box = window.document.createElement('div');
    box.innerHTML = asked.at(-1).body;
    return Array.from(box.querySelectorAll('p')).map(line => line.textContent);
  };
  return { $, save, sent };
}

test('the panel names the two terms and what is on file for each', async t => {
  const { $ } = await panel(t);
  assert.equal($('dOut').textContent,
    say('Running term: 1448/1, planning term: 1448/1.', 'الفصل الجاري: 1448/1، فصل التخطيط: 1448/1.'));
  assert.ok($('dOut').closest('.page-note').classList.contains('visually-hidden'), 'the fields say it already');
  assert.deepEqual(['dCurYear', 'dCurTerm', 'dYear', 'dTerm'].map(id => $(id).value), ['1448', '1', '1448', '1']);
  const rows = Array.from($('dHere').tBodies[0].rows).map(row => Array.from(row.cells).map(cell => cell.textContent));
  const electives = (men, women) => say(`Men: ${men}, women: ${women}`, `الطلاب: ${men}، الطالبات: ${women}`);
  assert.deepEqual(rows, [['1448/1', '0', '0', '0', electives(0, 0)], ['1448/2', '2', '1', '1', electives(2, 1)]]);
});

test('a change of the planning term is asked about with its numbers, then saved', async t => {
  const { $, save, sent } = await panel(t);
  assert.deepEqual(await save('1448/2', '1448/1'), [say(
    'The planning term changes from 1448/1 to 1448/2. On file for it: sections with class times: 1, students registered: 1, electives approved for men: 2, for women: 1.',
    'يتغير فصل التخطيط من 1448/1 إلى 1448/2. الموجود له: شعب لها مواعيد: 1، طلاب مسجلون: 1، مقررات اختيارية معتمدة للطلاب: 2، وللطالبات: 1.',
  )]);
  assert.deepEqual(sent, [terms('1448/2', '1448/1')]);
  assert.equal($('dOut').textContent, say(
    'Saved. Running term: 1448/1, planning term: 1448/2.', 'تم الحفظ. الفصل الجاري: 1448/1، فصل التخطيط: 1448/2.',
  ));
  assert.ok($('dOut').classList.contains('has-success'));
  /* From here the saved terms are the new ones. */
  assert.equal(await save('1448/2', '1448/1'),
    say('These are the saved terms: nothing changes.', 'هذه هي الفصول المحفوظة: لا تغيير.'));
  const [running, still, ...rest] = await save('1448/2', '1448/2');
  assert.ok(running.startsWith(say('The running term changes from 1448/1 to 1448/2. ', 'يتغير الفصل الجاري من 1448/1 إلى 1448/2. ')));
  assert.equal(still, say(
    'What each student is studying stays that of 1448/1 until the new data of all students arrives.',
    'ما يدرسه كل طالب يبقى لفصل 1448/1 حتى تصل بيانات جميع الطلاب الجديدة.',
  ));
  assert.deepEqual(rest, []);
  assert.equal(sent.length, 2);
});

test('a term with nothing on file is said so', async t => {
  const { save } = await panel(t, { yes: false });
  const planning = await save('1449/1', '1448/1');
  assert.equal(planning.length, 2);
  assert.equal(planning[1], say(
    'No section of 1449/1 has a class time yet: students and staff will find none to choose.',
    'لا توجد شعبة لها موعد في 1449/1 بعد: لن يجد الطلاب والموظفون شعبًا يختارونها.',
  ));
  const both = await save('1449/1', '1449/1');
  assert.equal(both.length, 5);
  assert.equal(both[3], say(
    'No student is registered in 1449/1 yet: student timetables will be empty.',
    'لا يوجد طالب مسجل في 1449/1 بعد: ستكون جداول الطلاب فارغة.',
  ));
});

test('nothing is sent when the answer is no, or when the planning term is over', async t => {
  const { save, sent } = await panel(t, { yes: false });
  await save('1448/2', '1448/1');
  assert.equal(await save('1448/1', '1448/2'),
    say('The planning term cannot be before the running term.', 'لا يمكن أن يسبق فصل التخطيط الفصل الجاري.'));
  assert.deepEqual(sent, []);
});

test('after a refusal the saved terms are still the old ones', async t => {
  const { $, save } = await panel(t, { refused: { error: 'No.' } });
  await save('1448/2', '1448/1');
  assert.equal($('dOut').textContent, 'No.');
  assert.ok($('dOut').classList.contains('has-error'));
  assert.equal((await save('1448/2', '1448/1')).length, 1);
});
