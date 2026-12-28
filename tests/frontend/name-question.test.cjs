/*
 * "Is it the same person?" on the upload page of the sections and on the People page.
 * Run through tests/test_people_names_frontend.py on the pages their real views render, in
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

async function page(t, name, scripts, routes) {
  const errors = [];
  const sent = [];
  const dialogs = [];
  const virtualConsole = new VirtualConsole();
  virtualConsole.on('jsdomError', error => { if (!/navigation/.test(error.message)) errors.push(error); });
  const html = fs.readFileSync(path.join(process.env.NAMES_TEST_PAGES, `${name}.html`), 'utf8');
  const dom = new JSDOM(html, { url: 'http://admin.test/', runScripts: 'outside-only', virtualConsole });
  const { window } = dom;
  t.after(() => { window.close(); assert.deepEqual(errors.map(error => error.message), []); });
  window.HTMLDialogElement.prototype.showModal = function () { this.open = true; };
  window.notify = { success() {}, error() {}, warning() {} };
  window.dlg = { confirm: async options => { dialogs.push(String(options.body)); return options.typed; } };
  window.fetch = async (url, options = {}) => {
    const route = `${options.method || 'GET'} ${url}`;
    const answered = routes[route]?.shift();
    if (!answered) { errors.push(new Error(`Unexpected request: ${route}`)); throw errors.at(-1); }
    sent.push(typeof options.body === 'string' ? JSON.parse(options.body) : options.body);
    const [data, status = 200] = answered;
    return {
      ok: status < 300, status, headers: { get: () => 'application/json' },
      json: async () => data, text: async () => JSON.stringify(data),
    };
  };
  for (const inline of window.document.querySelectorAll('script:not([src])')) {
    if (/sectionsImportConfig/.test(inline.textContent)) vm.runInContext(inline.textContent, dom.getInternalVMContext());
  }
  for (const one of ['shared-utils.js', 'ux-controls.js', 'name-question.js', ...scripts]) {
    vm.runInContext(script(one), dom.getInternalVMContext(), { filename: one });
  }
  return { window, $: id => window.document.getElementById(id), sent, dialogs };
}

const question = (key, name, why, people) => ({ key, name, why, people });
const person = (id, name, extra = {}) => (
  { id, name, teaches: false, advises: false, signs_in: false, sides: [], programmes: [], ...extra });

async function college(t, insert, said = {}) {
  const names = {
    known: 1,
    new: [{ name: MARKUP, similar: [] }, { name: 'Ahmed', similar: ['Ahmad'] }],
    questions: [
      question('sam', 'Sam', 'side', [person(4, 'Sam', { advises: true, sides: ['F'], programmes: ['CS'] })]),
      question('kim', 'Kim', 'several', [person(5, 'Kim'), person(6, 'Kim')]),
      question('lee', 'Lee', 'side', [person(7, 'Lee')]),
    ],
  };
  const preview = {
    kind: 'college_page', token: 'signed', can_import: true, confirmation_phrase: 'IMPORT 2', total_rows: 0, preview_rows: [],
    impact: { sections_unique: 2, meeting_rows_unique: 3, sections_new: 2, predicted_fully_unassigned_sections: 0 },
    page: { year: 1448, term: 1, side: 'M', empty_rows: 5, times_changed: 0, teachers_replaced: 0, without_teacher: 0, not_on_page: 4, department: '', closed: [], opened: [], ...said },
    names,
  };
  const ui = await page(t, 'sections-import', ['page-sections-import.js'], {
    'POST /ops/sections-import/preview/': [[preview]],
    'POST /ops/sections-import/insert/': [insert],
  });
  const file = new ui.window.File(['<html>'], 'page.html', { type: 'text/html' });
  Object.defineProperty(ui.$('oracleFile'), 'files', { value: [file], configurable: true });
  ui.$('parseBtn').click();
  await settle();
  return ui;
}

const DONE = [{
  ok: true, impact: { sections_new: 2, sections_existing: 0 }, backup: {},
  people: { teachers: 3, new_people: 3, waiting: ['Lee'] }, page: { closed: [], opened: [] },
}];

test('the college page needs no programme; it shows the known, the new and the questions', async t => {
  const ui = await college(t, DONE);
  assert.equal(ui.$('namesPanel').hidden, false);
  assert.equal(ui.$('namesSummary').textContent, say('Known: 1 · new: 2 · questions: 3', 'معروفون: 1 · جدد: 2 · أسئلة: 3'));
  assert.deepEqual([...ui.$('namesNew').querySelectorAll('bdi')].map(one => one.textContent), [MARKUP, 'Ahmed']);
  assert.equal(ui.$('namesPanel').querySelector('img'), null, 'a name is text, never markup');
  const [sam, kim] = ui.$('namesQuestions').querySelectorAll('.nq-row');
  const choices = [...sam.querySelectorAll('option')].map(one => [one.value, one.textContent]);
  assert.deepEqual(choices, [
    ['', say('Decide later', 'لاحقًا')],
    ['4', say('The same person: Sam (advises women · CS)', 'الشخص نفسه: Sam (يرشد الطالبات · CS)')],
    ['another', say('Another person with the same name', 'شخص آخر بالاسم نفسه')],
  ]);
  assert.equal(sam.querySelector('select').value, '', 'nothing is chosen for the reader');
  assert.equal(kim.querySelectorAll('option').length, 4);
});

test('the sections the page closed or opened again are named, with the students we still have there', async t => {
  const closed = [
    { course_key: 'CS113', course_name: MARKUP, section: 'M33', students: 0 },
    { course_key: 'DS433', course_name: 'Mining', section: 'M4', students: 12 },
  ];
  const opened = [{ course_key: 'CS111', course_name: MARKUP, section: 'M42' }];
  const done = [{ ...DONE[0], page: { closed, opened } }];
  const ui = await college(t, done, { closed, opened });
  assert.equal(ui.$('closedBox').hidden, false);
  assert.equal(ui.$('closedBox').open, true);
  assert.match(ui.$('closedTitle').textContent, say(/^Closed on the page: the planners do not show them \(2\)$/, /^شعب مغلقة في الصفحة: لا تُعرض في التخطيط \(2\)$/));
  assert.deepEqual([...ui.$('closedList').children].map(one => one.textContent), [
    `CS113 M33 ${MARKUP}`,
    say('DS433 M4 Mining · students registered here: 12', 'DS433 M4 Mining · طلاب مسجلون عندنا: 12'),
  ]);
  const again = say('Open again on the page: the planners show them again (1)', 'شعب عادت مفتوحة في الصفحة: تُعرض في التخطيط من جديد (1)');
  assert.equal(ui.$('openedTitle').textContent, again);
  assert.deepEqual([...ui.$('openedList').children].map(one => one.textContent), [`CS111 M42 ${MARKUP}`]);
  assert.deepEqual([ui.$('openedBox').hidden, ui.$('openedBox').open], [false, true]);
  for (const box of ['closedBox', 'openedBox']) assert.equal(ui.$(box).querySelector('img'), null, 'a course name is text, never markup');
  ui.$('insertBtn').click();
  await settle();
  assert.ok(ui.$('status').textContent.endsWith(` ${ui.$('closedTitle').textContent}. ${again}.`), ui.$('status').textContent);
  ui.$('oracleFile').dispatchEvent(new ui.window.Event('change', { bubbles: true }));
  assert.deepEqual([ui.$('closedBox').hidden, ui.$('openedBox').hidden], [true, true], 'another file: the old lists go');
});

test('no closed section, no list; a page of one department says so and why sections are missing', async t => {
  const whole = await college(t, DONE);
  assert.deepEqual([whole.$('closedBox').hidden, whole.$('openedBox').hidden], [true, true]);
  assert.equal(whole.$('effectivePrograms').textContent, say('College page · 1448/1 · men', 'صفحة الكلية · 1448/1 · طلاب'));
  assert.match(whole.$('impactDetails').textContent, say(/sections we have that are not on the page \(they stay\): 4/, /شعب عندنا وليست في الصفحة \(تبقى كما هي\): 4/));
  const one = await college(t, DONE, { department: MARKUP });
  assert.equal(one.$('effectivePrograms').textContent, say(`Page of one department · 1448/1 · men · ${MARKUP}`, `صفحة قسم واحد · 1448/1 · طلاب · ${MARKUP}`));
  assert.match(one.$('impactDetails').textContent, say(/it is one department's page, so they stay\): 4/, /الصفحة لقسم واحد، فتبقى كما هي\): 4/));
});

test('the page says how many sections will have no number of free seats any more', async t => {
  const told = async count => (await college(t, DONE, { seats_unknown: count })).$('impactDetails').textContent;
  const line = say('sections whose free seats will not be known any more', 'شعب لن تُعرف مقاعدها الشاغرة بعد الإدخال');
  assert.equal((await told(7)).includes(`${line}: 7`), true);
  assert.equal((await told(0)).includes(line), false);
});

test('only the answers that were given are sent, and the open names are counted', async t => {
  const ui = await college(t, DONE);
  const [sam, kim] = ui.$('namesQuestions').querySelectorAll('select');
  sam.value = '4';
  kim.value = 'another';
  ui.$('insertBtn').click();
  await settle();
  assert.deepEqual(ui.sent.at(-1), { token: 'signed', confirmation: 'IMPORT 2', answers: { sam: '4', kim: 'another' } });
  assert.match(ui.dialogs[0], say(/<strong>2<\/strong> sections and adds <strong>3<\/strong> new people\. 1 names/, /<strong>2<\/strong> شعبة ويُضاف <strong>3<\/strong> شخصًا جديدًا\. 1 اسمًا/));
  assert.match(ui.window.document.body.textContent, say(/Names still waiting for an answer: 1/, /أسماء تنتظر جوابًا: 1/));
  assert.doesNotMatch(ui.$('status').textContent, say(/on the page/, /في الصفحة/));
  assert.equal(ui.$('insertBtn').disabled, true);
});

test('a new account: whoever has one already is named, and only the others can be chosen', async t => {
  const taken = {
    error: 'taken', code: 'NAME_QUESTION',
    question: question('sam', 'Sam', '', [
      person(4, 'Sam', { signs_in: true, same_allowed: false }), person(8, 'Sam', { teaches: true, same_allowed: true }),
    ]),
  };
  const ui = await page(t, 'people', ['people-forms.js', 'page-people.js'], {
    [`POST ${process.env.NAMES_TEST_CREATE_URL}`]: [[taken, 409], [{ error: 'no' }, 400]],
  });
  ui.$('ppNew').click();
  ui.$('ppName').value = 'Sam';
  ui.$('ppUsername').value = 'sam.2';
  ui.$('ppFirstPassword').value = 'x';
  const save = async () => {
    ui.$('ppNewForm').dispatchEvent(new ui.window.Event('submit', { cancelable: true, bubbles: true }));
    await settle();
  };
  await save();
  const choice = ui.$('ppNameQuestion').querySelector('select');
  assert.deepEqual([...choice.options].map(one => one.value), ['', '8', 'another']);
  assert.match(ui.$('ppNameQuestion').textContent, say(/Sam \(has an account\)/, /Sam \(له حساب دخول\)/));
  choice.value = 'another';
  await save();
  assert.deepEqual(ui.sent.map(one => [one.name, one.person, one.username]), [['Sam', '', 'sam.2'], ['Sam', 'another', 'sam.2']]);
});
