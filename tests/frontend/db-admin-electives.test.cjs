/*
 * DB Admin's Elective Catalogue table (static/js/page-db-admin.js): what was
 * imported is shown as text, never read as markup. Run through
 * tests/test_db_admin_frontend.py on the page its real view renders.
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

/* Every text column of the table, each carrying markup. */
const COURSE = {
  course_code: '<i data-probe="code">AI481</i>',
  course_name: '<img src=x data-probe="name">Data & "Mining"',
  prerequisites_csv: '<b data-probe="prereq">AI212</b>',
  category: '</td><td data-probe="category">AI',
  credit_hours: 3,
};

async function table(t, listed) {
  const errors = [];
  const virtualConsole = new VirtualConsole();
  virtualConsole.on('jsdomError', error => errors.push(error.message));
  const dom = new JSDOM(template, { url: 'http://admin.test/db-admin/', runScripts: 'outside-only', virtualConsole });
  const { window } = dom;
  t.after(() => { window.close(); assert.deepEqual(errors, []); });
  window.notify = { success() {}, error() {}, warning() {} };
  window.fetch = async url => {
    assert.ok(url.startsWith('/ops/electives/catalogue/'), url);
    return { ok: true, status: 200, json: async () => listed() };
  };
  for (const name of ['shared-utils.js', 'page-db-admin.js']) {
    vm.runInContext(script(name), dom.getInternalVMContext(), { filename: name });
  }
  window.document.getElementById('elecRefreshBtn').click();
  await settle();
  return window.document.getElementById('elecCatalogueTable');
}

test('markup in an imported course shows as text', async t => {
  const box = await table(t, () => ({ ok: true, items: [COURSE] }));
  assert.equal(box.querySelector('[data-probe]'), null);
  const cells = [...box.querySelectorAll('tbody tr td')].map(cell => cell.textContent);
  assert.deepEqual(cells, [COURSE.course_code, COURSE.course_name, COURSE.prerequisites_csv, COURSE.category, '3']);
});

test('a failure to read the list shows its message as text', async t => {
  const box = await table(t, () => { throw new Error('<img src=x data-probe="error">'); });
  assert.equal(box.querySelector('[data-probe]'), null);
  assert.equal(box.textContent, '<img src=x data-probe="error">');
});

const AR = process.env.DBA_TEST_LANGUAGE === 'ar';

test('the table headers and the empty message are in the page language', async t => {
  const box = await table(t, () => ({ ok: true, items: [COURSE] }));
  assert.deepEqual([...box.querySelectorAll('th')].map(cell => cell.textContent),
    AR ? ['الرمز', 'الاسم', 'المتطلبات السابقة', 'التصنيف', 'الساعات'] : ['Code', 'Name', 'Prerequisites', 'Category', 'Credits']);
  const empty = await table(t, () => ({ ok: true, items: [] }));
  assert.equal(empty.textContent, AR ? 'لا توجد مقررات اختيارية' : 'No elective courses found');
});

test('what an import says is in the page language', async t => {
  let answer = { ok: true, created: 2, updated: 1, total: 3 };
  const window = (await table(t, () => ({ ok: true, items: [] }))).ownerDocument.defaultView;
  const $ = id => window.document.getElementById(id);
  window.fetch = async url => ({ ok: true, status: 200, json: async () => (url.endsWith('/import/') ? answer : { ok: true, items: [] }) });
  const said = async (programme, content) => {
    $('elecProgramme').value = programme;
    $('elecContent').value = content;
    $('elecImportBtn').click();
    await settle();
    return $('elecImportResult').textContent;
  };
  const tone = () => $('elecImportResult').dataset.tone;
  assert.equal(await said('', ''), AR ? 'اختر البرنامج والصق الصفوف أولًا.' : 'Choose the program and paste the rows first.');
  assert.equal(tone(), 'critical');
  assert.equal(await said('AI', 'row'), AR ? 'أُضيف: 2، حُدّث: 1.' : 'Added: 2, updated: 1.');
  assert.equal(tone(), 'done');
  answer = { ok: true, created: 1, updated: 0, total: 1, backup: { ok: true, backup_file: 'db_1.sqlite3' } };
  assert.equal(await said('AI', 'row'),
    AR ? 'أُضيف: 1، حُدّث: 0. النسخة الاحتياطية: db_1.sqlite3.' : 'Added: 1, updated: 0. Backup: db_1.sqlite3.');
  answer = { ok: true, created: 0, updated: 0, total: 0 };
  assert.equal(await said('AI', 'AI481 Data Mining'),
    AR ? 'لم يُقرأ أي سطر: يجب أن يفصل رمز الجدولة (Tab) بين الخانات.' : 'No line was read: a tab has to stand between the cells.');
  assert.equal(tone(), 'critical');
  answer = { ok: false };
  assert.equal(await said('AI', 'row'), AR ? 'فشل الاستيراد' : 'Import failed');
  assert.equal(tone(), 'critical');
});
