/*
 * What DB Admin and the section import say about the backup: why the server
 * refused, which backup there is to go back to, and no promise that a copy is
 * made on the spot. Run through tests/test_backup_before_delete.py on the pages
 * their real views render, in English and Arabic. The page scripts run
 * unmodified; HTTP answers and the confirmation dialog are scripted, and any
 * request the suite does not expect fails it.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const vm = require('node:vm');
const { JSDOM, VirtualConsole } = require('jsdom');

assert.ok(process.env.BACKUP_TEST_PAGES, 'Run through pytest tests/test_backup_before_delete.py');
const AR = process.env.BACKUP_TEST_LANGUAGE === 'ar';
const say = (en, ar) => (AR ? ar : en);
const script = name => fs.readFileSync(path.join(__dirname, '../../static/js', name), 'utf8');
const template = name => fs.readFileSync(path.join(process.env.BACKUP_TEST_PAGES, `${name}.html`), 'utf8');

const settle = async () => { for (let i = 0; i < 10; i++) await new Promise(resolve => setImmediate(resolve)); };

const WHY = say('There is no fresh backup.', 'لا توجد نسخة احتياطية حديثة.');
const REFUSED = [{ ok: false, error: WHY, code: 'backup_missing' }, 409];
const MADE = { ok: true, backup_made: { en: '25 December, 02:00', ar: '25 ديسمبر، 02:00' } };

function answer(data, status = 200) {
  return {
    ok: status < 300, status, statusText: '',
    headers: { get: () => 'application/json' },
    json: async () => data,
    text: async () => JSON.stringify(data),
  };
}

/* `routes` maps "METHOD path" to the [data, status] it answers. Every dialog is confirmed. */
async function page(t, name, file, routes) {
  const errors = [];
  const virtualConsole = new VirtualConsole();
  virtualConsole.on('jsdomError', error => errors.push(error));
  const dom = new JSDOM(template(name), { url: 'http://admin.test/', runScripts: 'outside-only', virtualConsole });
  const { window } = dom;
  t.after(() => { window.close(); assert.deepEqual(errors.map(error => error.message), []); });
  const dialogs = [];
  window.notify = { success() {}, error() {}, warning() {} };
  window.dlg = { confirm: async options => { dialogs.push(options.body); return options.typed; } };
  window.fetch = async (url, options = {}) => {
    const route = `${options.method || 'GET'} ${url}`;
    if (routes[route]) return answer(...routes[route]);
    const error = new Error(`Unexpected HTTP request: ${route}`);
    errors.push(error);
    throw error;
  };
  for (const source of ['shared-utils.js', file]) {
    vm.runInContext(script(source), dom.getInternalVMContext(), { filename: source });
  }
  const $ = id => window.document.getElementById(id);
  const press = async id => { $(id).click(); await settle(); };
  return { window, $, press, dialogs };
}

async function clearSections(t, answered) {
  const ui = await page(t, 'db-admin', 'page-db-admin.js', {
    'POST /ops/db/section-snapshot/preview/': [{
      ok: true, sections_count: 1, physical_sections_count: 1, meetings_count: 2, student_links_count: 3,
      preview_token: 'signed', confirmation_phrase: 'CLEAR 1',
    }],
    'POST /ops/db/section-snapshot/clear/': answered,
  });
  await ui.press('ssPreview');
  await ui.press('ssClear');
  return ui.$('ssStatus');
}

test('clearing the sections: the refusal says why', async t => {
  const status = await clearSections(t, REFUSED);
  assert.equal(status.textContent, WHY);
  assert.ok(status.classList.contains('is-error'));
});

test('clearing the sections: the answer names the backup of the night, or the file made here', async t => {
  const cleared = backup => [{ ok: true, deleted: { sections: 1, meetings: 2, student_links: 3 }, backup }];
  const nightly = await clearSections(t, cleared(MADE));
  assert.equal(nightly.textContent, say(
    'Snapshot cleared: 1 section(s), 2 meeting(s), and 3 timetable link(s). Last backup: 25 December, 02:00.',
    'تم المسح بنجاح: 1 شعبة، 2 موعد، 3 رابط جدول. آخر نسخة احتياطية: 25 ديسمبر، 02:00.',
  ));
  const here = await clearSections(t, cleared({ ok: true, backup_file: 'db_1.sqlite3' }));
  assert.ok(here.textContent.endsWith(say(' Backup created: db_1.sqlite3', ' تم إنشاء نسخة احتياطية: db_1.sqlite3')));
});

test('a refused merge says why, and not that the preview expired', async t => {
  const merge = async answered => {
    const ui = await page(t, 'db-admin', 'page-db-admin.js', {
      'POST /ops/db/preview-term-sections/': [{
        can_import: true, preview_rows: [], default_programs: ['AI'], confirmation_phrase: 'IMPORT 1',
        preview_fingerprint: 'a'.repeat(64), impact: { sections_unique: 1, meeting_rows_unique: 1 },
      }],
      'POST /ops/db/import-term-sections/': answered,
    });
    await ui.press('tPreview');
    await ui.press('tImport');
    const badge = ui.$('tCanImportBadge');
    assert.ok(badge.classList.contains('is-blocked'));
    return [ui.$('tPreviewStatus').textContent, badge.textContent];
  };
  assert.deepEqual(await merge(REFUSED), [WHY, say('No fresh backup', 'لا توجد نسخة حديثة')]);
  assert.deepEqual(await merge([{ error: 'Something else.' }, 500]), [
    say('The preview expired or the merge failed. Run a new preview.', 'انتهت صلاحية المعاينة أو فشل الدمج. شغّل معاينة جديدة.'),
    say('Preview expired', 'المعاينة منتهية'),
  ]);
});

test('importing the elective courses: the refusal says why', async t => {
  const ui = await page(t, 'db-admin', 'page-db-admin.js', {
    'POST /ops/electives/catalogue/import/': REFUSED,
  });
  ui.$('elecProgramme').value = 'AI';
  ui.$('elecContent').value = 'CS481\tNew name';
  await ui.press('elecImportBtn');
  assert.ok(ui.$('elecImportResult').textContent.includes(WHY));
});

test('deleting all external courses: the question promises no copy, the refusal is shown', async t => {
  const ui = await page(t, 'db-admin', 'page-db-admin.js', {
    'GET /ops/db/external-courses/': [{ ok: true, count: 1, items: [{ course_id: 7, course_code: 'HIS101' }] }],
    'POST /ops/db/delete-external-courses/': REFUSED,
  });
  await ui.press('extLoad');
  await ui.press('extDeleteAll');
  assert.equal(ui.dialogs.length, 1);
  assert.ok(ui.dialogs[0].includes(say('Nothing is deleted without a fresh backup.', 'لا يُحذف شيء دون نسخة احتياطية حديثة.')));
  assert.ok(ui.$('extOut').textContent.includes(WHY));
  assert.ok(ui.$('extOut').classList.contains('has-error'));
  assert.equal(ui.$('extBody').rows.length, 1, 'the list stays');
});

async function importFile(t, answered) {
  const ui = await page(t, 'sections-import', 'page-sections-import.js', {
    'POST /ops/sections-import/preview/': [{
      token: 'ab'.repeat(16), can_import: true, default_programs: ['AI'], total_rows: 1, confirmation_phrase: 'IMPORT 1',
      preview_rows: [{ course_key: 'CS112', section: 'M1' }], impact: { sections_unique: 1, meeting_rows_unique: 1 },
    }],
    'POST /ops/sections-import/insert/': answered,
  });
  ui.window.document.querySelector('.si-program-checkbox[value="AI"]').checked = true;
  const file = new ui.window.File(['<table></table>'], 'sections.html', { type: 'text/html' });
  Object.defineProperty(ui.$('oracleFile'), 'files', { configurable: true, value: [file] });
  await ui.press('parseBtn');
  await ui.press('insertBtn');
  return ui;
}

test('the section import: the refusal says why, and the preview stays for another try', async t => {
  const ui = await importFile(t, REFUSED);
  assert.ok(ui.dialogs[0].includes(say('so nothing is merged without a fresh backup.', 'لذلك لا يُدمج شيء دون نسخة احتياطية حديثة.')));
  assert.equal(ui.$('status').textContent, WHY);
  assert.ok(ui.$('status').classList.contains('alert-danger'));
  assert.equal(ui.$('insertBtn').disabled, false);
});

test('the section import: the answer names the backup of the night', async t => {
  const ui = await importFile(t, [{ ok: true, rows_total: 1, meetings_total: 1, backup: MADE }]);
  assert.equal(ui.$('status').textContent, say(
    'Merge completed: 1 sections and 1 meetings. Backup: 25 December, 02:00.',
    'تم الدمج بنجاح: 1 شعبة و1 لقاء. النسخة الاحتياطية: 25 ديسمبر، 02:00.',
  ));
});
