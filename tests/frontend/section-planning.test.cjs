/*
 * Section Planning (static/js/page-section-planning.js) on the page its real
 * view renders, in English and Arabic: run through
 * tests/test_section_planning_frontend.py. The page script runs unmodified;
 * only HTTP answers and (unless a test asks for the real static/js/dialog.js)
 * the shared confirmation dialog are scripted. Any request the suite does not
 * expect fails the test.
 *
 * Seat limits are data-safe: an edit is a draft (no request on input, change
 * or blur), Generate sends only edited values, Discard and Reset never write,
 * and a save is previewed, confirmed row by row, then committed with the
 * preview's token for the programmes on screen.
 *
 * A plan is for ONE section, Male (M) or Female (F): Generate asks nothing
 * of the server until one is chosen, the result says which it is for, and
 * nothing on the page shows M, F or a Total of the two. The seat limits are
 * that section's too: what is typed for the men is never shown, used or saved
 * for the women.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const vm = require('node:vm');
const { JSDOM, VirtualConsole } = require('jsdom');

assert.ok(process.env.SP_TEST_HTML, 'Run through pytest tests/test_section_planning_frontend.py');
const template = fs.readFileSync(process.env.SP_TEST_HTML, 'utf8');
const AR = process.env.SP_TEST_LANGUAGE === 'ar';
const say = (en, ar) => (AR ? ar : en);
/* A code as the page isolates it inside Arabic plain text (FSI ... PDI). */
const isle = code => String.fromCharCode(0x2068) + code + String.fromCharCode(0x2069);
const read = name => fs.readFileSync(path.join(__dirname, '../../static/js', name), 'utf8');
const SHARED = read('shared-utils.js');
const UX = read('shared-ux.js');   // wireSortableTable, as base.html loads it
const DIALOG = read('dialog.js');
const PAGE = read('page-section-planning.js');

const settle = async () => { for (let i = 0; i < 10; i++) await new Promise(resolve => setImmediate(resolve)); };
const pause = ms => new Promise(resolve => setTimeout(resolve, ms));

const LIMITS = '/ops/section-planning/limits/';
const COURSES = '/ops/section-planning/courses/';
const GENERATE = '/ops/section-planning/generate/';
const EXPORT = '/ops/section-planning/export/';
const ROSTERS = '/ops/section-planning/export-rosters/';
const SECTION_KEY = 'sectionPlanning.section';

/* What AI saved for its men and for its women. */
const SAVED = { M: { AI491: 5, CS211: 30, AI1: 30 }, F: { AI491: 8, CS211: 35, AI1: 25 } };

/* As the server answers for one section: with programmes, each one's saved
 * limit; with none, the lowest limit any programme declares (what Generate
 * applies), read-only. AI1 is an elective slot, and AI463 fills it this term. */
function coursesFor(program, section = 'M') {
  const programmes = program ? program.split(',').map(code => code.trim()) : [];
  const row = (course_code, extra) => {
    const saved = SAVED[section][course_code];
    return {
      course_code, department: course_code.replace(/\d.*/, ''), credit_hours: 3, is_external: false, default_max: 40,
      programmes, programme_limits: program && saved ? { AI: saved } : {}, slot_electives: [], fills: [],
      ...(program ? {} : { limit_scope: 'lowest_declared', programme_max: saved ?? null }), ...extra,
    };
  };
  const elective = row('AI463', { default_max: SAVED[section].AI1, fills: [{ program: 'AI', slot: 'AI1' }] });
  return [
    row('AI491', { credit_hours: 2 }),
    row('CS211'),
    row('MATH203', { is_external: true, default_max: 50 }),
    row('AI1', { slot_electives: program ? [{ program: 'AI', status: 'ready', courses: ['AI463'] }] : [] }),
    ...(program ? [elective] : []),
  ];
}

function planRow(code, extra = {}) {
  return {
    department: code.replace(/\d.*/, ''), course_key: code, course_code: code, course_name: `${code} name`,
    credit_hours: 3, is_external: false, total_students: 30, num_sections: 1, max_per_section: 40,
    avg_per_section: 30, fill_percent: 75, status: '', ...extra,
  };
}

function generated(plan = [planRow('AI491')], section = 'M') {
  const sections = plan.reduce((sum, row) => sum + row.num_sections, 0);
  return {
    ok: true, mode: 'single', year: 1448, semester: 1, section, student_count: 324, no_section: 0, plan,
    summary: { total_courses: plan.length, total_sections: sections, total_students: 30, avg_fill_percent: 75,
      departments: [{ department: 'AI', courses: plan.length, sections, students: 30, total_credits: 3 }] },
  };
}

function answer(data, status = 200) {
  return { ok: status >= 200 && status < 300, status, json: async () => data };
}

/* An .xlsx download as the server sends it: the file name in Content-Disposition. */
function fileAnswer(disposition) {
  return {
    ok: true, status: 200, json: async () => ({}), blob: async () => ({ size: 1 }),
    headers: { get: name => (name.toLowerCase() === 'content-disposition' ? disposition : null) },
  };
}

/* The server: scripted answers for the limits endpoint, recorded requests. */
function limitsServer({ preview, commit } = {}) {
  return (body) => {
    if (body.dry_run === true) {
      return preview ? preview(body) : answer({
        ok: true, dry_run: true, programs: body.programs, unchanged: 0, preview_token: 'token-1',
        changes: body.changes.map(change => ({
          course_code: change.course_code, program: body.programs[0], side: change.side, old: 5, new: change.max_capacity,
          scope: change.all_programmes ? 'all_programmes' : 'programmes',
        })),
      });
    }
    return commit ? commit(body) : answer({ ok: true, dry_run: false, changed: [], changed_count: body.changes.length, unchanged: 0 });
  };
}

/* `program`: what the user types (null: nothing). `own`: the person's own programmes by section.
 * `section`: the radio the user picks once the page is up (null: none).
 * `open`: the tab of the limits is opened, which reads them.
 * `stored`: what this browser remembered from an earlier visit.
 * `storage`: 'throws' when reading localStorage itself throws (blocked site
 * data), 'fails' when its reads and writes throw. */
async function page(t, { program = 'AI', section = 'M', open = true, stored = null, storage = 'ok', limits = limitsServer(), confirm = async () => true, generate = body => answer(generated(undefined, body.section)), exportFile = () => fileAnswer(''), rosterFile = () => fileAnswer(''), localDepartments = null, own = null, courses = (prog, side) => answer({ ok: true, courses: coursesFor(prog, side) }), realDialogs = false } = {}) {
  const errors = [];
  const virtualConsole = new VirtualConsole();
  virtualConsole.on('jsdomError', error => errors.push(error));
  const dom = new JSDOM(template, { url: 'http://planning.test/section-planning/', runScripts: 'outside-only', virtualConsole });
  const { window } = dom;
  t.after(() => { window.close(); assert.deepEqual(errors.map(error => error.message), []); });
  const toasts = [];
  const dialogs = [];
  window.notify = { success: message => toasts.push(['success', message]), error: message => toasts.push(['error', message]) };
  if (!realDialogs) window.dlg = { confirm: async options => { dialogs.push(options); return confirm(options); } };
  const requests = [];
  window.fetch = async (url, options = {}) => {
    const method = options.method || 'GET';
    const body = options.body ? JSON.parse(options.body) : null;
    const asked = new URL(url, 'http://planning.test').searchParams;
    requests.push({ url, method, body, asked });
    /* The server refuses a list, and a limit, that does not say whose it is. */
    const named = side => ['M', 'F'].includes(side);
    if (method === 'GET' && url.startsWith(COURSES) && named(asked.get('section'))) {
      return courses(asked.get('program') || '', asked.get('section'));
    }
    if (method === 'POST' && url === LIMITS && body.changes.every(change => named(change.side))) return limits(body);
    if (method === 'POST' && url === GENERATE) return generate(body);
    if (method === 'POST' && url === EXPORT) return exportFile(body);
    if (method === 'POST' && url === ROSTERS) return rosterFile(body);
    const error = new Error(`Unexpected HTTP request: ${method} ${url}`);
    errors.push(error);
    throw error;
  };
  /* A download: the object URL and the link's click, recorded (jsdom has neither). */
  const downloads = [];
  window.URL.createObjectURL = () => 'blob:section-plan';
  window.URL.revokeObjectURL = () => {};
  window.HTMLAnchorElement.prototype.click = function click() { downloads.push(this.download); };
  if (localDepartments) window.document.getElementById('spLocalDepartments').textContent = JSON.stringify(localDepartments);
  if (own) window.document.getElementById('spAccess').textContent = JSON.stringify({ programmes: own });
  if (stored) window.localStorage.setItem(SECTION_KEY, stored);
  const context = dom.getInternalVMContext();
  vm.runInContext(SHARED, context, { filename: 'shared-utils.js' });
  vm.runInContext(UX, context, { filename: 'shared-ux.js' });
  if (realDialogs) {
    window.requestAnimationFrame = callback => window.setTimeout(callback, 0);
    vm.runInContext(DIALOG, context, { filename: 'dialog.js' });
  }
  const refuse = () => { throw new window.DOMException('The operation is insecure.', 'SecurityError'); };
  if (storage === 'throws') Object.defineProperty(window, 'localStorage', { configurable: true, get: refuse });
  if (storage === 'fails') Object.assign(window.Storage.prototype, { getItem: refuse, setItem: refuse });
  vm.runInContext(PAGE, context, { filename: 'page-section-planning.js' });
  const $ = id => window.document.getElementById(id);
  const emit = (element, type) => element.dispatchEvent(new window.Event(type, { bubbles: true }));
  if (section) $(`spSection${section}`).click();
  if (program !== null) { $('spProgram').value = program; emit($('spProgram'), 'change'); }
  if (open) $('spToggleAdv').click();
  await settle();
  const row = code => window.document.querySelector(`#spAdvBody tr[data-code="${code}"]`);
  const input = code => row(code).querySelector('.adv-input');
  const type = async (code, value) => {
    const field = input(code);
    field.focus();
    field.value = value;
    emit(field, 'input');
    emit(field, 'change');
    field.blur();
    emit(field, 'blur');
    await settle();
  };
  const writes = () => requests.filter(request => request.method !== 'GET');
  const text = id => $(id).textContent.replace(/\s+/g, ' ').trim();
  const saveOff = () => $('spAdvSaveDb').getAttribute('aria-disabled') === 'true';
  /* A key as a browser delivers it: keydown, then (unless prevented) a
   * focused button's own activation. jsdom does not activate on its own. */
  const key = (element, value) => {
    const event = new window.KeyboardEvent('keydown', { key: value, bubbles: true, cancelable: true });
    element.dispatchEvent(event);
    if (!event.defaultPrevented && value === 'Enter' && element.tagName === 'BUTTON') element.click();
    return event;
  };
  const setProgram = async value => { $('spProgram').value = value; emit($('spProgram'), 'change'); await settle(); };
  const choose = async code => { $(`spSection${code}`).click(); await settle(); };
  const lists = () => requests.filter(request => request.url.startsWith(COURSES)).map(request => request.asked);
  const generates = () => requests.filter(request => request.url === GENERATE);
  return { window, $, emit, row, input, type, requests, writes, dialogs, toasts, text, saveOff, key, setProgram, choose, lists, generates, downloads };
}

test('editing a limit and leaving the field writes nothing; the row is a draft', async t => {
  const ui = await page(t);
  assert.equal(ui.input('AI491').value, '5', 'the saved limit is shown');

  await ui.type('AI491', '6');

  assert.deepEqual(ui.writes(), []);
  assert.ok(ui.row('AI491').classList.contains('sp-adv-draft'));
  assert.equal(ui.row('AI491').querySelector('.sp-adv-state').textContent, say('Modified', 'معدَّل'));
  assert.equal(ui.text('spAdvBadge'), '1');
  assert.equal(ui.text('spAdvDrafts'), say('1 unsaved change', 'تعديلات غير محفوظة: 1'));
  assert.equal(ui.saveOff(), false);
  assert.ok(!ui.row('CS211').classList.contains('sp-adv-draft'), 'an untouched saved limit is not a draft');
});

test('an emptied saved limit is restored on blur, never removed', async t => {
  const ui = await page(t);
  await ui.type('AI491', '');
  assert.equal(ui.input('AI491').value, '5');
  assert.deepEqual(ui.writes(), []);
  assert.ok(!ui.row('AI491').classList.contains('sp-adv-draft'));
});

test('Generate sends only edited limits as what-if, never the pre-filled saved ones', async t => {
  const ui = await page(t);
  ui.$('spGenerate').click();
  await settle();
  let sent = ui.requests.filter(r => r.url === GENERATE);
  assert.equal(sent.length, 1);
  assert.equal('course_overrides' in sent[0].body, false, 'saved limits are the server\'s to load');

  await ui.type('CS211', '28');
  ui.$('spGenerate').click();
  await settle();
  sent = ui.requests.filter(r => r.url === GENERATE);
  assert.deepEqual(sent[1].body.course_overrides, { CS211: 28 });
  assert.equal(ui.requests.filter(r => r.url === LIMITS).length, 0, 'Generate never saves');
});

test('Discard drops drafts and makes no request', async t => {
  const ui = await page(t);
  await ui.type('AI491', '7');
  ui.row('CS211').querySelector('.adv-all').click();
  await settle();
  assert.equal(ui.text('spAdvBadge'), '2');

  ui.$('spAdvReset').click();
  await settle();

  assert.equal(ui.input('AI491').value, '5');
  assert.equal(ui.row('CS211').querySelector('.adv-all').checked, false);
  assert.equal(ui.text('spAdvBadge'), '');
  assert.equal(ui.saveOff(), true);
  assert.deepEqual(ui.writes(), []);
});

test('Reset clears the scope and the drafts without touching saved limits', async t => {
  const ui = await page(t);
  await ui.type('AI491', '9');

  ui.$('spReset').click();
  await settle();

  assert.deepEqual(ui.writes(), [], 'Reset never writes');
  assert.equal(ui.$('spProgram').value, '');
  assert.equal(ui.window.document.querySelectorAll('#spAdvBody tr.sp-adv-draft').length, 0);
  assert.equal(ui.saveOff(), true, 'no programme on screen: nothing can be saved');
});

test('Save previews, confirms course · programme · old → new, then commits with the preview token', async t => {
  const ui = await page(t, {
    limits: limitsServer({
      preview: body => answer({
        ok: true, dry_run: true, programs: body.programs, unchanged: 1, preview_token: 'token-7',
        changes: [
          { course_code: 'AI491', program: 'AI', side: 'M', old: 5, new: 6, scope: 'programmes' },
          { course_code: 'CS211', program: 'AI', side: 'M', old: 30, new: 28, scope: 'all_programmes' },
          { course_code: 'CS211', program: 'DS', side: 'M', old: null, new: 28, scope: 'all_programmes' },
        ],
      }),
      commit: body => answer({ ok: true, dry_run: false, programs: body.programs, changed: [], changed_count: 3, unchanged: 1 }),
    }),
  });
  await ui.type('AI491', '6');
  await ui.type('CS211', '28');
  ui.row('CS211').querySelector('.adv-all').click();
  await settle();

  ui.$('spAdvSaveDb').click();
  await settle();

  const posts = ui.writes();
  assert.equal(posts.length, 2);
  assert.deepEqual(posts[0].body, {
    programs: ['AI'],
    changes: [
      { course_code: 'AI491', side: 'M', max_capacity: 6, all_programmes: false },
      { course_code: 'CS211', side: 'M', max_capacity: 28, all_programmes: true },
    ],
    dry_run: true,
  });
  assert.deepEqual(posts[1].body, { ...posts[0].body, dry_run: false, preview_token: 'token-7' });

  assert.equal(ui.dialogs.length, 1);
  const shown = new JSDOM(`<table>${ui.dialogs[0].body}</table>`).window.document;
  const rows = [...shown.querySelectorAll('.sp-limit-review tbody tr')].map(tr =>
    [...tr.querySelectorAll('td')].map(td => td.textContent.trim()));
  assert.deepEqual(rows, [
    ['AI491', 'AI', '5', '6'],
    ['CS211', say('AI All programs', 'AI كل البرامج'), '30', '28'],
    ['CS211', say('DS All programs', 'DS كل البرامج'), say('— (default)', '— (الافتراضي)'), '28'],
  ]);
  assert.match(ui.dialogs[0].body, AR ? /صفوف مطابقة أصلاً ولن تتغيّر: 1\./ : /1 row already matches/);
  assert.equal(ui.dialogs[0].title, say('Save 3 seat limits for men?', 'حفظ 3 من حدود الشعب للطلاب؟'));
  assert.equal(ui.text('spStatus'), say('Saved 3 seat limits for men; each change is in the audit log.', 'حُفظت حدود للطلاب: 3، وسُجّل كل تغيير في سجل التدقيق.'));
  // The panel is reloaded from the server: the drafts are gone.
  assert.equal(ui.requests.filter(r => r.method === 'GET').length, 2);
  assert.equal(ui.text('spAdvBadge'), '');
});

test('cancelling the confirmation writes nothing and keeps the drafts', async t => {
  const ui = await page(t, { confirm: async () => false });
  await ui.type('AI491', '6');

  ui.$('spAdvSaveDb').click();
  await settle();

  assert.deepEqual(ui.writes().map(w => w.body.dry_run), [true], 'only the preview was asked for');
  assert.ok(ui.row('AI491').classList.contains('sp-adv-draft'));
  assert.equal(ui.input('AI491').value, '6');
});

test('Save is unavailable with no programme on screen', async t => {
  const ui = await page(t, { program: '' });
  await ui.type('AI491', '6');

  assert.equal(ui.saveOff(), true);
  assert.equal(ui.$('spAdvSaveDb').disabled, false, 'still focusable');
  assert.equal(ui.$('spAdvSaveDb').title, say('Choose a program first: limits are saved per program.', 'اختر برنامجاً أولاً: الحدود تُحفظ لكل برنامج.'));
  assert.equal(ui.$('spAdvSaveDb').getAttribute('aria-describedby'), 'spAdvDrafts');
  assert.equal(ui.text('spAdvDrafts'), say(
    '1 what-if change for Generate — choose a program to save',
    'تعديلات للتوليد فقط: 1 — اختر برنامجاً لحفظها',
  ));
  ui.$('spAdvSaveDb').click();
  await settle();
  assert.deepEqual(ui.writes(), []);
  assert.equal(ui.text('spStatus'), say('Choose a program first: limits are saved per program.', 'اختر برنامجاً أولاً: الحدود تُحفظ لكل برنامج.'));
});

test('an invalid value blocks Save and is marked on its field', async t => {
  const ui = await page(t);
  await ui.type('AI491', '0');

  assert.ok(ui.row('AI491').classList.contains('sp-adv-invalid'));
  assert.equal(ui.input('AI491').getAttribute('aria-invalid'), 'true');
  assert.equal(ui.row('AI491').querySelector('.sp-adv-state').textContent, say('Whole number 1–500', 'رقم صحيح من 1 إلى 500'));
  assert.equal(ui.saveOff(), true);
  assert.equal(ui.$('spAdvSaveDb').title, say('Fix the invalid values before saving.', 'صحّح القيم غير الصالحة قبل الحفظ.'));
  assert.equal(ui.text('spAdvDrafts'), say('1 value to fix before saving', 'قيم تحتاج إلى تصحيح قبل الحفظ: 1'));
  assert.equal(ui.$('spAdvReset').disabled, false);
  ui.$('spGenerate').click();
  await settle();
  assert.equal('course_overrides' in ui.requests.find(r => r.url === GENERATE).body, false, 'an invalid draft is no what-if');
});

test('Arabic-Indic digits are read as the number they show', async t => {
  const ui = await page(t);
  await ui.type('AI491', '٣٠');

  ui.$('spAdvSaveDb').click();
  await settle();

  assert.deepEqual(ui.writes()[0].body.changes, [{ course_code: 'AI491', side: 'M', max_capacity: 30, all_programmes: false }]);
});

test('removing a saved limit is its own confirmed action and keeps other drafts', async t => {
  let answers = [false, true];
  const ui = await page(t, { confirm: async () => answers.shift() });
  await ui.type('CS211', '33');

  ui.row('AI491').querySelector('.adv-remove').click();
  await settle();
  assert.deepEqual(ui.writes().map(w => w.body.dry_run), [true], 'cancelled: no commit');
  assert.deepEqual(ui.writes()[0].body.changes, [{ course_code: 'AI491', side: 'M', max_capacity: null, all_programmes: false }]);
  assert.equal(ui.dialogs[0].title, say('Remove the saved limit of AI491 for men?', 'إزالة الحد المحفوظ لـ AI491 للطلاب؟'));
  const shown = new JSDOM(ui.dialogs[0].body).window.document;
  assert.equal(shown.querySelector('p').textContent, say('After removal the default applies to this course.', 'بعد الإزالة يُطبَّق الحد الافتراضي على هذا المقرر.'));
  assert.equal(shown.querySelector('td strong').textContent, say('removed (default)', 'يُزال (الافتراضي)'));

  ui.row('AI491').querySelector('.adv-remove').click();
  await settle();
  const commit = ui.writes().at(-1).body;
  assert.equal(commit.dry_run, false);
  assert.deepEqual(commit.changes, [{ course_code: 'AI491', side: 'M', max_capacity: null, all_programmes: false }]);
  // The reload keeps the other row's draft.
  assert.equal(ui.input('CS211').value, '33');
  assert.ok(ui.row('CS211').classList.contains('sp-adv-draft'));
});

test('a removal takes the number typed in that row with it, and leaves the other section its own', async t => {
  const ui = await page(t);
  await ui.type('AI491', '6');
  await ui.choose('F');
  await ui.type('AI491', '9');
  ui.row('AI491').querySelector('.adv-remove').click();
  await settle();
  assert.equal(ui.input('AI491').value, '8', 'read again from the server');
  assert.ok(!ui.row('AI491').classList.contains('sp-adv-draft'));
  await ui.choose('M');
  assert.equal(ui.input('AI491').value, '6');
});

test('a refused save is explained in the page\'s words and keeps the drafts', async t => {
  const ui = await page(t, {
    limits: limitsServer({ commit: () => answer({ ok: false, code: 'audit_unavailable', error: 'server words' }, 503) }),
  });
  await ui.type('AI491', '6');

  ui.$('spAdvSaveDb').click();
  await settle();

  assert.equal(ui.text('spStatus'), say(
    "Couldn't record the change in the audit log, so nothing was saved. Try again.",
    'تعذّر تسجيل التغيير في سجل التدقيق، لذلك لم يُحفظ شيء. حاول مرة أخرى.',
  ));
  assert.equal(ui.$('spStatus').getAttribute('role'), 'alert');
  assert.ok(ui.row('AI491').classList.contains('sp-adv-draft'));
});

/* ── "Our" departments come from the server ── */

function summaryPlan() {
  const plan = [planRow('AI491'), planRow('COE211'), planRow('MATH203')];
  const data = generated(plan);
  data.summary.departments = ['AI', 'COE', 'MATH'].map(department => ({ department, courses: 1, sections: 1, students: 30, total_credits: 3 }));
  return data;
}

/* The summary's groups in order, each with its departments. */
const summaryGroups = (ui, root = ui.$('spDeptSummary')) => [...root.querySelectorAll('tbody[data-group]')]
  .map(group => [group.dataset.group, [...group.querySelectorAll('tr[data-dept]')].map(tr => tr.dataset.dept)]);

test('the Department Summary lists every department: ours (the server\'s list, COE included), then the service departments', async t => {
  const ui = await page(t, { generate: () => answer(summaryPlan()) });
  assert.deepEqual(JSON.parse(ui.$('spLocalDepartments').textContent), ['AI', 'COE', 'CS', 'CYB', 'DS', 'IS']);

  ui.$('spGenerate').click();
  await settle();

  assert.deepEqual(summaryGroups(ui), [['ours', ['AI', 'COE']], ['service', ['MATH']]]);
  assert.deepEqual([...ui.window.document.querySelectorAll('#spDeptSummary .table-group-row th')].map(th => th.textContent),
    say(['Our departments', 'Service departments (sections to request)'], ['أقسامنا', 'الأقسام الخدمية (شعب تُطلب منها)']));
});

test('the page keeps no department list of its own', async t => {
  const ui = await page(t, { generate: () => answer(summaryPlan()), localDepartments: ['MATH'] });

  ui.$('spGenerate').click();
  await settle();

  assert.deepEqual(summaryGroups(ui), [['ours', ['MATH']], ['service', ['AI', 'COE']]]);
});

/* ── One section per plan: Male (M) or Female (F) ── */

const radios = ui => ['M', 'F'].map(code => ui.$(`spSection${code}`));
const choose = say('Choose Male or Female.', 'اختر الطلاب أو الطالبات.');

test('the Section control is a required radio group, named in the page\'s language, inside the scope form', async t => {
  const ui = await page(t, { section: null });
  const group = ui.$('spSectionGroup');
  assert.equal(group.getAttribute('role'), 'radiogroup');
  assert.equal(group.getAttribute('aria-required'), 'true');
  assert.equal(ui.$(group.getAttribute('aria-labelledby')).textContent.trim(), say('Students', 'الطلاب'));
  assert.equal(group.getAttribute('aria-describedby'), 'spSectionMsg');
  assert.deepEqual(radios(ui).map(r => [r.type, r.name, r.value, r.form === ui.$('spScopeForm')]),
    [['radio', 'spSection', 'M', true], ['radio', 'spSection', 'F', true]]);
  assert.deepEqual(radios(ui).map(r => r.labels[0].textContent.replace(/\s+/g, ' ').trim()),
    say(['Male', 'Female'], ['طلاب', 'طالبات']));
});

test('a first visit chooses nothing, and Generate then asks nothing of the server: an alert at the control takes the keyboard', async t => {
  const ui = await page(t, { section: null });
  assert.deepEqual(radios(ui).map(r => [r.checked, r.hasAttribute('checked')]), [[false, false], [false, false]]);

  ui.$('spGenerate').click();
  await settle();
  ui.$('spScopeForm').requestSubmit();   // Enter in a field
  await settle();

  assert.deepEqual(ui.generates(), [], 'no request without a section');
  assert.equal(ui.$('spSectionMsg').getAttribute('role'), 'alert');
  assert.equal(ui.text('spSectionMsg'), choose);
  assert.equal(ui.$('spSectionGroup').getAttribute('aria-invalid'), 'true');
  assert.equal(ui.window.document.activeElement, ui.$('spSectionM'), 'focus moves to the group');
  assert.equal(ui.text('spStatus'), '', 'one message, at the control');

  ui.$('spSectionF').click();
  assert.equal(ui.text('spSectionMsg'), '', 'choosing answers it');
  assert.equal(ui.$('spSectionGroup').hasAttribute('aria-invalid'), false);
  ui.$('spGenerate').click();
  await settle();
  assert.deepEqual(ui.generates().map(r => r.body.section), ['F']);
});

test('the choice is remembered in this browser, and a remembered choice is sent', async t => {
  const first = await page(t, { section: 'F' });
  assert.equal(first.window.localStorage.getItem(SECTION_KEY), 'F');

  const again = await page(t, { section: null, stored: 'F' });
  assert.deepEqual(radios(again).map(r => r.checked), [false, true]);
  again.$('spGenerate').click();
  await settle();
  assert.equal(again.generates()[0].body.section, 'F');

  const odd = await page(t, { section: null, stored: 'X' });
  assert.deepEqual(radios(odd).map(r => r.checked), [false, false], 'only M or F is ever restored');
});

for (const storage of ['throws', 'fails']) {
  test(`with browser storage that ${storage === 'throws' ? 'cannot be reached' : 'refuses reads and writes'}, the page still plans`, async t => {
    const ui = await page(t, { section: null, stored: 'F', storage });
    assert.deepEqual(radios(ui).map(r => r.checked), [false, false], 'nothing could be read');

    ui.$('spSectionM').click();
    ui.$('spGenerate').click();
    await settle();

    assert.deepEqual(ui.generates().map(r => r.body.section), ['M']);
    assert.equal(ui.text('spStatus'), say('Section plan generated successfully.', 'تم حساب خطة الشعب بنجاح.'));
  });
}

test('Reset clears the scope and keeps the chosen section: a preference, not a draft', async t => {
  const ui = await page(t, { section: 'F' });
  ui.$('spGenerate').click();
  await settle();

  ui.$('spReset').click();
  await settle();

  assert.deepEqual(radios(ui).map(r => r.checked), [false, true]);
  assert.equal(ui.window.localStorage.getItem(SECTION_KEY), 'F');
  assert.ok(ui.$('spResults').classList.contains('d-none'));
});

for (const [code, words] of [
  ['section_required', choose],
  ['section_invalid', say('That choice is not valid: choose Male or Female.', 'اختيار غير صالح: اختر الطلاب أو الطالبات.')],
]) {
  test(`a Generate refused as ${code} is said at the Section control, in the page's words`, async t => {
    const ui = await page(t, { section: 'F', generate: () => answer({ ok: false, code, error: 'server words' }, 400) });
    ui.$('spGenerate').click();
    await settle();

    assert.equal(ui.text('spSectionMsg'), words);
    assert.equal(ui.window.document.activeElement, ui.$('spSectionF'), 'the chosen radio takes the keyboard');
    assert.equal(ui.text('spStatus'), '');
  });
}

/* A plan as the server answers it for one section (section_plan_pipeline). */
function sectionPlan(section = 'F', { noSection = 0, left = 0 } = {}) {
  const plan = [
    planRow('AI331', { total_students: 30, num_sections: 2, max_per_section: 25, credit_hours: 4 }),
    planRow('MATH203', { total_students: 12, num_sections: 1, max_per_section: 50 }),
  ];
  const data = generated(plan, section);
  data.student_count = 42;
  data.no_section = noSection;
  data.left_students = left;
  data.summary = summaryOf(plan);
  return data;
}

const scopeLine = ui => (ui.$('spResultsScope').hidden ? '' : ui.text('spResultsScope'));

test('the plan says what it is for once the fields name another one: programs, term and side', async t => {
  for (const [program, section, line] of [
    ['AI', 'F', say('Plan: AI · Term 1, 1448 · Female', 'الخطة: AI · الفصل 1، 1448 · طالبات')],
    ['', 'M', say('Plan: All programs · Term 1, 1448 · Male', 'الخطة: كل البرامج · الفصل 1، 1448 · طلاب')],
    ['DS, AI', 'M', say('Plan: AI, DS · Term 1, 1448 · Male', 'الخطة: AI، DS · الفصل 1، 1448 · طلاب')],
  ]) {
    const ui = await page(t, { program, section, generate: body => answer(sectionPlan(body.section)) });
    ui.$('spSemester').value = '1';
    ui.$('spYear').value = '1448';
    ui.$('spGenerate').click();
    await settle();
    assert.equal(scopeLine(ui), '', 'the fields at the side say it');
    await ui.setProgram(program.toLowerCase().split(', ').reverse().join(','));
    assert.equal(scopeLine(ui), '', 'the same programs, typed another way');

    await ui.choose(section === 'M' ? 'F' : 'M');
    assert.equal(scopeLine(ui), line);
    const codes = [...ui.$('spResultsScope').querySelectorAll('bdi')].map(b => b.textContent);
    assert.deepEqual(codes, program ? program.split(', ').sort() : []);
    await ui.choose(section);
    assert.equal(scopeLine(ui), '');
    ui.$('spYear').value = '1449';
    ui.emit(ui.$('spYear'), 'change');
    assert.equal(scopeLine(ui), line, 'another year is another plan');
  }
});

test('Export sends the section the result on screen is for, even after the radio changed, and saves under the server\'s name', async t => {
  let disposition = 'attachment; filename="section_plan_1448_1_AI_F.xlsx"';
  const ui = await page(t, { section: 'F', generate: body => answer(sectionPlan(body.section)), exportFile: () => fileAnswer(disposition) });
  ui.$('spGenerate').click();
  await settle();

  ui.$('spSectionM').click();   // changed since: the result is still the women's
  ui.$('spExport').click();
  await settle();
  disposition = '';             // no name from the server: one made the same way
  ui.$('spExport').click();
  await settle();

  const sent = ui.requests.filter(r => r.url === EXPORT).map(r => r.body.section);
  assert.deepEqual(sent, ['F', 'F']);
  assert.deepEqual(ui.downloads, ['section_plan_1448_1_AI_F.xlsx', 'section_plan_1448_1_F.xlsx']);
  assert.equal(scopeLine(ui), say('Plan: AI · Term 1, 1448 · Female', 'الخطة: AI · الفصل 1، 1448 · طالبات'));
});

test('a result that arrives after the radio changed is named, and exported, for the section it was generated for', async t => {
  let release;
  const gate = new Promise(resolve => { release = resolve; });
  const ui = await page(t, {
    section: 'F',
    generate: async body => { await gate; return answer(sectionPlan(body.section)); },
    exportFile: () => fileAnswer('attachment; filename="section_plan_1448_1_AI_F.xlsx"'),
  });
  ui.$('spGenerate').click();
  await settle();
  ui.$('spSectionM').click();   // while the women's plan is being computed
  release();
  await settle();

  assert.equal(scopeLine(ui), say('Plan: AI · Term 1, 1448 · Female', 'الخطة: AI · الفصل 1، 1448 · طالبات'));
  ui.$('spExport').click();
  await settle();
  assert.equal(ui.requests.find(r => r.url === EXPORT).body.section, 'F');
});

test('a result shows its one section: no M, F or Total in the table, the phone cards, the KPIs or the summary', async t => {
  const ui = await page(t, { generate: body => answer(sectionPlan(body.section)) });
  ui.$('spGenerate').click();
  await settle();
  const doc = ui.window.document;

  assert.deepEqual([...doc.querySelectorAll('#spTable thead th')].map(th => th.textContent.trim()), say(
    ['Course', 'Name', 'Hours', 'Students', 'Limit', 'Sections', 'Per section', 'Fill'],
    ['المقرر', 'الاسم', 'الساعات', 'الطلاب', 'الحد', 'الشعب', 'في الشعبة', 'الإشغال'],
  ));
  const tr = doc.querySelector('#spTable tbody tr[data-code="AI331"]');
  assert.equal(tr.querySelector('.sp-c-demand').textContent, '30');
  assert.equal(tr.querySelector('.sp-c-sections').textContent, '2');
  assert.equal(tr.querySelector('.sp-cell-sub'), null, 'no M · F line under the students');
  assert.equal(doc.querySelectorAll('.sp-sec-m, .sp-sec-f, .sp-sec-total, #spKpiStudentsSplit, #spKpiSectionsSplit, #spGenderNote').length, 0);
  assert.deepEqual([...doc.querySelectorAll('#spDeptSummary thead th')].map(th => th.textContent), say(
    ['Department', 'Sections', 'Courses', 'Places needed', 'Teaching hours'],
    ['القسم', 'الشعب', 'المقررات', 'المقاعد المطلوبة', 'ساعات التدريس'],
  ));
  const text = doc.querySelector('.sp-page').textContent;
  assert.doesNotMatch(text, /\bM \d|\bF \d|M \+ F|Total sections|ذكور|إناث|مجموع الشعب/);
  assert.equal(ui.text('spKpiStudents'), '42');
  assert.equal(ui.text('spKpiSections'), '3');
});

for (const [n, en, ar] of [
  [1, '1 student has no recorded section and is not in this plan.', 'طلاب بلا شطر مسجَّل وليسوا في هذه الخطة: 1'],
  [2, '2 students have no recorded section and are not in this plan.', 'طلاب بلا شطر مسجَّل وليسوا في هذه الخطة: 2'],
  [3, '3 students have no recorded section and are not in this plan.', 'طلاب بلا شطر مسجَّل وليسوا في هذه الخطة: 3'],
]) {
  test(`${n} student(s) with no recorded section are said to be in neither plan`, async t => {
    const ui = await page(t, { generate: body => answer(sectionPlan(body.section, { noSection: n })) });
    ui.$('spGenerate').click();
    await settle();
    assert.ok(!ui.$('spNoSectionNote').classList.contains('d-none'));
    assert.equal(ui.text('spNoSectionNote'), say(en, ar));
    assert.equal(ui.text('spKpiSections'), '3', 'and in no count');
  });
}

for (const [n, en, ar] of [
  [1, '1 student has left the university and is not in this plan.', 'طلاب غادروا الجامعة وليسوا في هذه الخطة: 1'],
  [2, '2 students have left the university and are not in this plan.', 'طلاب غادروا الجامعة وليسوا في هذه الخطة: 2'],
  [3, '3 students have left the university and are not in this plan.', 'طلاب غادروا الجامعة وليسوا في هذه الخطة: 3'],
  [41, '41 students have left the university and are not in this plan.', 'طلاب غادروا الجامعة وليسوا في هذه الخطة: 41'],
]) {
  test(`${n} student(s) who left are said to be in no plan, in the same place`, async t => {
    const ui = await page(t, { generate: body => answer(sectionPlan(body.section, { left: n })) });
    ui.$('spGenerate').click();
    await settle();
    assert.ok(!ui.$('spNoSectionNote').classList.contains('d-none'));
    assert.equal(ui.text('spNoSectionNote'), say(en, ar));
    assert.equal(ui.text('spKpiStudents'), '42', 'and in no count');
  });
}

test('students with no recorded section and students who left are said one after the other', async t => {
  const ui = await page(t, { generate: body => answer(sectionPlan(body.section, { noSection: 3, left: 1 })) });
  ui.$('spGenerate').click();
  await settle();
  assert.equal(ui.text('spNoSectionNote'), say(
    '3 students have no recorded section and are not in this plan. 1 student has left the university and is not in this plan.',
    'طلاب بلا شطر مسجَّل وليسوا في هذه الخطة: 3. طلاب غادروا الجامعة وليسوا في هذه الخطة: 1',
  ));
});

test('with every student\'s section recorded there is no note', async t => {
  const ui = await page(t, { generate: body => answer(sectionPlan(body.section)) });
  ui.$('spGenerate').click();
  await settle();
  assert.ok(ui.$('spNoSectionNote').classList.contains('d-none'));
  assert.equal(ui.text('spNoSectionNote'), '');
});
/* ── A mapped elective is a course like any other ── */

const text = element => element.textContent.replace(/\s+/g, ' ').trim();
const shownCodes = ui => [...ui.window.document.querySelectorAll('#spAdvBody tr[data-code]')]
  .filter(tr => !tr.hidden).map(tr => tr.dataset.code);

test('a mapped elective has a row of its own after its slot: the slot\'s limit is its default, and it can have one itself', async t => {
  const ui = await page(t);
  assert.deepEqual(shownCodes(ui), ['AI491', 'CS211', 'MATH203', 'AI1', 'AI463']);
  const name = ui.row('AI463').cells[0];
  assert.equal(text(name), say('AI463 ← AI1', 'AI463 → AI1'));
  assert.deepEqual(shownCodes(ui).filter(code => ui.row(code).classList.contains('sp-adv-sub')), ['AI463'], 'set in under its slot');
  assert.equal(name.querySelector('.sp-slot').title, say('Fills elective slot AI1', 'يملأ الخانة الاختيارية AI1'));
  assert.equal(text(ui.row('AI1').cells[0]), 'AI1', 'a slot with a course says nothing more');
  assert.equal(ui.row('AI463').querySelector('.adv-default').textContent, '30');
  assert.deepEqual([ui.input('AI463').value, ui.input('AI463').placeholder], ['', '30']);

  await ui.type('AI463', '20');
  ui.$('spGenerate').click();
  await settle();
  assert.deepEqual(ui.generates()[0].body.course_overrides, { AI463: 20 });
  ui.$('spAdvSaveDb').click();
  await settle();
  assert.deepEqual(ui.writes().at(-1).body.changes, [{ course_code: 'AI463', side: 'M', max_capacity: 20, all_programmes: false }]);
});

test('Search finds a slot with its electives, and an elective by its own code', async t => {
  const ui = await page(t);
  const search = word => {
    ui.$('spAdvSearch').value = word;
    ui.emit(ui.$('spAdvSearch'), 'input');
    return shownCodes(ui);
  };
  assert.deepEqual(search('ai1'), ['AI1', 'AI463']);
  assert.deepEqual(search('ai463'), ['AI463']);
  assert.equal(search('').length, 5);
});

test('a search counts for the rows that come after it', async t => {
  const ui = await page(t);
  ui.$('spAdvSearch').value = 'ai1';
  ui.emit(ui.$('spAdvSearch'), 'input');
  ui.$('spYear').value = '1449';
  ui.emit(ui.$('spYear'), 'change');
  await settle();
  assert.equal(ui.lists().length, 2, 'the list was read again');
  assert.deepEqual(shownCodes(ui), ['AI1', 'AI463']);
});

const ready = program => ({ program, status: 'ready', courses: ['AI463'] });
const none = program => ({ program, status: 'not_published', courses: [] });
const bad = program => ({ program, status: 'invalid_mapping', courses: [] });
const EMPTY = say('No course chosen', 'لم يُختر مقرر');
const USELESS = say('The chosen courses cannot be used', 'لا يمكن استخدام المقررات المختارة');

for (const [name, slot_electives, lines] of [
  ['one programme', [none('AI')], [EMPTY]],
  ['every programme alike', [none('AI'), none('AI2')], [EMPTY]],
  ['courses nobody can take', [bad('AI')], [USELESS]],
  ['one of two', [ready('AI'), none('AI2')], [`AI2: ${EMPTY}`]],
  ['two, each for its own reason', [none('AI'), bad('AI2')], [`AI: ${EMPTY}`, `AI2: ${USELESS}`]],
  ['a term that is not typed yet', [], []],
]) {
  test(`a slot says that it has no elective to plan (${name})`, async t => {
    const ui = await page(t, { courses: prog => answer({ ok: true, courses: coursesFor(prog).map(c => (c.course_code === 'AI1' ? { ...c, slot_electives } : c)) }) });
    assert.deepEqual([...ui.row('AI1').querySelectorAll('.sp-cell-sub')].map(text), lines);
  });
}

test('another year or semester has electives of its own: the list is read again, and drafts stay', async t => {
  const ui = await page(t);
  const term = () => ui.lists().map(asked => [asked.get('year'), asked.get('semester')]);
  const [year, semester] = [ui.$('spYear').value, ui.$('spSemester').value];
  assert.deepEqual(term(), [[year, semester]]);
  await ui.type('AI491', '6');

  ui.$('spSemester').value = '3';
  ui.emit(ui.$('spSemester'), 'change');
  await settle();
  ui.$('spYear').value = '1449';
  ui.emit(ui.$('spYear'), 'change');
  await settle();
  assert.deepEqual(term().slice(1), [[year, '3'], ['1449', '3']]);
  assert.equal(ui.input('AI491').value, '6');
});

/* ── Men and women have limits of their own ── */

test('the list shows the limits of the chosen section, and says whose they are', async t => {
  const ui = await page(t);
  const shown = () => [ui.text('spAdvSide'), ...['AI491', 'CS211', 'AI463'].map(code => ui.input(code).value || ui.input(code).placeholder)];
  assert.deepEqual(shown(), [say('for men', 'للطلاب'), '5', '30', '30']);
  assert.equal(ui.input('AI491').getAttribute('aria-label'), say('Seat limit of AI491 for men', 'الحد الأقصى لشعبة AI491 للطلاب'));

  await ui.choose('F');

  assert.deepEqual(shown(), [say('for women', 'للطالبات'), '8', '35', '25']);
  assert.equal(ui.input('AI491').getAttribute('aria-label'), say('Seat limit of AI491 for women', 'الحد الأقصى لشعبة AI491 للطالبات'));
  assert.deepEqual(ui.lists().map(asked => asked.get('section')), ['M', 'F']);
});

test('what is typed for the men is never shown, used or saved for the women', async t => {
  const ui = await page(t);
  await ui.type('AI491', '6');
  await ui.choose('F');

  assert.equal(ui.input('AI491').value, '8', 'the limit the women have');
  assert.ok(!ui.row('AI491').classList.contains('sp-adv-draft'));
  assert.equal(ui.text('spAdvDrafts'), say('1 unsaved change for men', 'تعديلات غير محفوظة للطلاب: 1'));
  assert.equal(ui.text('spAdvBadge'), '1', 'it is still to be saved');
  assert.equal(ui.saveOff(), true, 'the women have nothing to save');
  ui.$('spGenerate').click();
  await settle();
  assert.equal('course_overrides' in ui.generates()[0].body, false);

  await ui.type('CS211', '33');
  assert.equal(ui.text('spAdvDrafts'), say('1 unsaved change · 1 unsaved change for men', 'تعديلات غير محفوظة: 1 · تعديلات غير محفوظة للطلاب: 1'));
  ui.$('spGenerate').click();
  await settle();
  assert.deepEqual(ui.generates()[1].body.course_overrides, { CS211: 33 });
  ui.$('spAdvSaveDb').click();
  await settle();
  assert.deepEqual(ui.writes().at(-1).body.changes, [{ course_code: 'CS211', side: 'F', max_capacity: 33, all_programmes: false }]);
  assert.equal(ui.dialogs[0].title, say('Save 1 seat limit for women?', 'حفظ 1 من حدود الشعب للطالبات؟'));

  await ui.choose('M');
  assert.deepEqual([ui.input('AI491').value, ui.input('CS211').value], ['6', '30'], 'the men\'s own draft and limit');
  assert.equal(ui.text('spAdvDrafts'), say('1 unsaved change', 'تعديلات غير محفوظة: 1'), 'the women\'s is saved');
});

test('Discard drops the drafts of both', async t => {
  const ui = await page(t);
  await ui.type('AI491', '6');
  await ui.choose('F');
  assert.equal(ui.$('spAdvReset').disabled, false);
  ui.$('spAdvReset').click();
  await ui.choose('M');
  assert.equal(ui.input('AI491').value, '5');
  assert.deepEqual(ui.writes(), []);
});

test('while the other section\'s list is on its way, Generate takes that section\'s drafts and Save takes none', async t => {
  let release;
  const gate = new Promise(resolve => { release = resolve; });
  let slow = false;
  const ui = await page(t, { courses: async (prog, side) => { if (slow) await gate; return answer({ ok: true, courses: coursesFor(prog, side) }); } });
  await ui.choose('F');
  await ui.type('CS211', '33');
  await ui.choose('M');
  await ui.type('AI491', '6');

  slow = true;
  await ui.choose('F');
  assert.deepEqual([ui.text('spAdvSide'), ui.input('AI491').value], [say('for men', 'للطلاب'), '6'], 'the rows on screen are still the men\'s, and say so');
  ui.$('spGenerate').click();
  await settle();
  const { section, course_overrides } = ui.generates()[0].body;
  assert.deepEqual([section, course_overrides], ['F', { CS211: 33 }]);
  ui.$('spAdvSaveDb').click();
  await settle();
  assert.equal(ui.writes().filter(r => r.url === LIMITS).length, 0);

  release();
  await settle();
  assert.deepEqual([ui.text('spAdvSide'), ui.input('CS211').value], [say('for women', 'للطالبات'), '33']);
});

/* One person for the men of IS and the women of CS, as the server names them ('' before a choice). */
const OWN = { '': ['CS', 'IS'], M: ['IS'], F: ['CS'] };
const askedLists = ui => ui.lists().map(one => `${one.get('section')} ${one.get('program')}`);

test('the own programmes go with the section, until others are typed', async t => {
  const ui = await page(t, { own: OWN, program: null, section: null });
  const box = ui.$('spProgram');
  assert.equal(box.value, 'CS,IS', 'no section chosen yet');
  await ui.choose('M');
  assert.equal(box.value, 'IS');
  await ui.choose('F');
  assert.equal(box.value, 'CS');
  ui.$('spGenerate').click();
  await settle();
  assert.deepEqual(askedLists(ui), ['M IS', 'F CS']);
  assert.deepEqual(ui.generates().map(({ body }) => [body.section, body.program]), [['F', 'CS']]);

  await ui.setProgram('CS2');
  await ui.choose('M');
  assert.equal(box.value, 'CS2', 'what was typed stays');
  ui.$('spReset').click();
  await settle();
  assert.equal(box.value, 'IS', 'Reset goes back to the own ones of the section');

  await ui.setProgram('');
  assert.equal(askedLists(ui).at(-1), 'M IS', 'an emptied box still works on them');
  await ui.choose('F');
  assert.equal(box.value, 'CS');
});

test('the own programmes are those of the section this browser remembers', async t => {
  const ui = await page(t, { own: OWN, program: null, section: null, stored: 'F' });
  assert.equal(ui.$('spProgram').value, 'CS');
  assert.deepEqual(askedLists(ui), ['F CS']);
});

test('with no section chosen there are no limits to show: the list asks for one, the server is not asked', async t => {
  const ui = await page(t, { section: null });
  assert.equal(ui.text('spAdvBody'), choose);
  ui.$('spAdvSaveDb').click();
  await settle();
  assert.equal(ui.text('spStatus'), choose);
  assert.deepEqual(ui.requests, []);

  await ui.choose('F');
  assert.equal(ui.input('AI491').value, '8');
});

/* What a person's roles cover the server says itself, in the page's language. */
const OUTSIDE = [{ ok: false, code: 'OUTSIDE_AREA', error: say('Your role is for the men of AI.', 'دورك لطلاب AI فقط.') }, 403];

test('a refusal over rights is said in the server\'s words: the list, a save and a plan', async t => {
  const ui = await page(t, {
    courses: (prog, side) => (side === 'F' ? answer(...OUTSIDE) : answer({ ok: true, courses: coursesFor(prog, side) })),
    limits: limitsServer({ preview: () => answer(...OUTSIDE) }),
    generate: () => answer(...OUTSIDE),
  });
  const said = () => { const words = ui.text('spStatus'); ui.$('spStatus').textContent = ''; return words; };
  await ui.type('AI491', '6');
  ui.$('spAdvSaveDb').click();
  await settle();
  assert.equal(said(), OUTSIDE[0].error, 'save');
  ui.$('spGenerate').click();
  await settle();
  assert.equal(said(), OUTSIDE[0].error, 'plan');
  await ui.choose('F');
  assert.equal(said(), OUTSIDE[0].error, 'list');
  assert.equal(ui.$('spAdvSaveDb').title, OUTSIDE[0].error, 'and why nothing can be saved');
});

test('a resolved elective names its slot and where its limit comes from', async t => {
  const data = generated([planRow('AI463', {
    num_sections: 3, total_students: 70, max_per_section: 30, limit_source: 'slot', slots: ['AI1'], is_external: true,
  })]);
  data.electives = { dropped_total: 5, dropped: [
    { program: 'AI', slot: 'AI3', reason: 'no_eligible_course', students: 3 },
    { program: 'AI', slot: 'AI4', reason: 'courses_exhausted', students: 2 },
  ] };
  const ui = await page(t, { generate: () => answer(data) });
  ui.$('spGenerate').click();
  await settle();

  const tr = ui.window.document.querySelector('#spTable tbody tr[data-code="AI463"]');
  const slot = tr.querySelector('.sp-slot');
  assert.equal(slot.textContent.trim(), say('← AI1', '→ AI1'));
  assert.equal(slot.title, say('Fills elective slot AI1', 'يملأ الخانة الاختيارية AI1'));
  assert.equal(tr.querySelector('.sp-limit-src').textContent, say('AI1 limit', 'حد AI1'));
  assert.ok(!ui.$('spElectiveNote').classList.contains('d-none'));
  assert.equal(ui.text('spElectiveSaid'), say('5 elective-slot requests became no course and are not in the plan', 'طلبات لخانات اختيارية لم تصبح مقررات وليست في الخطة: 5'));
  assert.deepEqual([...ui.$('spElectiveList').children].map(text), say(
    ['AI AI3: no course the student is eligible for (3)', "AI AI4: its courses already fill the student's other slots (2)"],
    ['AI AI3: لا مقرر مؤهَّل له الطالب (3)', 'AI AI4: مقرراتها تملأ خانات الطالب الأخرى (2)'],
  ));
});

test('each department\'s own sections and limit are said in the row, and the limits it stands between', async t => {
  const its = (short, sections, max_per_section) => ({ department: short.replace('/', ''), short, sections, max_per_section, regular: 30, irregular: 0, away: 0, free: 0 });
  const plan = [
    planRow('GS112', { num_sections: 4, max_per_section: 20, limit_source: 'department', departments: [its('AI/DS', 0, 30), its('CS', 2, 20), its('IS', 2, 25)] }),
    planRow('CS112', { num_sections: 2, max_per_section: 25, limit_source: 'draft', departments: [its('CS', 1, 25), its('IS', 1, 25)] }),
    planRow('AI491', { limit_source: 'programme' }),
  ];
  const ui = await page(t, { program: 'AI', generate: () => answer(generated(plan)) });
  ui.$('spGenerate').click();
  await settle();
  const said = [...ui.window.document.querySelectorAll('#spTable tbody tr')].map(row => {
    const limit = row.querySelector('.sp-limit');
    return [[...row.querySelector('.sp-c-sections').childNodes].map(node => node.textContent),
      [limit.value, limit.placeholder, ui.$(limit.getAttribute('aria-describedby')).textContent]];
  });
  assert.deepEqual(said, [
    // A department that opens none is not named, and its limit is no section's.
    [['4', 'CS 2 × 20', 'IS 2 × 25'], ['', '20–25', '']],
    [['2', 'CS 1 × 25', 'IS 1 × 25'], ['', '25', say('draft', 'مسودة')]],
    [['1'], ['5', '40', say('saved', 'محفوظ')]],   // what is saved for it is in the list
  ]);
  // The codes and numbers read from left to right on the Arabic page too.
  const lines = [...ui.window.document.querySelectorAll('#spTable .sp-c-sections .sp-cell-sub')];
  assert.ok(lines.length === 4 && lines.every(line => line.children.length === 1 && line.firstChild.localName === 'bdi'));
});

/* ── The real confirmation dialog: Enter on "Keep editing" never writes ── */

test('Enter on "Keep editing" cancels a save: only the preview is sent, focus returns to Save', async t => {
  const ui = await page(t, { realDialogs: true });
  await ui.type('AI491', '6');
  const save = ui.$('spAdvSaveDb');
  save.focus();
  save.click();
  await settle();
  await pause(80);

  const dialog = ui.window.document.querySelector('.dlg-backdrop');
  assert.ok(dialog, 'the review is open');
  const cancel = dialog.querySelector('.btn-cancel');
  assert.equal(cancel.textContent, say('Keep editing', 'متابعة التعديل'));
  assert.equal(ui.window.document.activeElement, cancel, 'a review starts on "Keep editing"');
  const body = ui.window.document.getElementById(dialog.getAttribute('aria-describedby'));
  assert.ok(body && body.querySelector('.sp-limit-review'), 'the rows are the dialog\'s description');

  ui.key(cancel, 'Enter');
  await pause(260);
  await settle();

  assert.equal(ui.window.document.querySelector('.dlg-backdrop'), null);
  assert.deepEqual(ui.writes().map(w => w.body.dry_run), [true], 'Enter on Cancel never commits');
  assert.ok(ui.row('AI491').classList.contains('sp-adv-draft'), 'the draft is kept');
  assert.equal(ui.window.document.activeElement, save);
});

test('Enter on "Keep editing" cancels a removal', async t => {
  const ui = await page(t, { realDialogs: true });
  const remove = ui.row('AI491').querySelector('.adv-remove');
  remove.focus();
  remove.click();
  await settle();
  await pause(80);

  const cancel = ui.window.document.querySelector('.dlg-backdrop .btn-cancel');
  assert.equal(ui.window.document.activeElement, cancel);
  ui.key(cancel, 'Enter');
  await pause(260);
  await settle();

  assert.deepEqual(ui.writes().map(w => [w.body.dry_run, w.body.changes[0].max_capacity]), [[true, null]]);
  assert.equal(ui.window.document.activeElement, remove);
});

test('a confirmed save and a confirmed removal put the keyboard back in the panel', async t => {
  const ui = await page(t, { realDialogs: true });
  await ui.type('AI491', '6');
  ui.$('spAdvSaveDb').focus();
  ui.$('spAdvSaveDb').click();
  await settle();
  assert.equal(ui.$('spAdvSaveDb').textContent, say('Checking…', 'جارٍ التحقق…'), 'reviewing is not saving');
  await pause(80);
  ui.window.document.querySelector('.dlg-backdrop .btn-confirm').click();
  await pause(260);
  await settle();

  assert.deepEqual(ui.writes().map(w => w.body.dry_run), [true, false]);
  assert.equal(ui.$('spAdvSaveDb').textContent, say('Save limits…', 'حفظ الحدود…'));
  assert.equal(ui.window.document.activeElement, ui.$('spAdvSearch'), 'nothing left to save: back to Search');

  ui.row('CS211').querySelector('.adv-remove').click();
  await settle();
  await pause(80);
  ui.window.document.querySelector('.dlg-backdrop .btn-confirm').click();
  await pause(260);
  await settle();
  assert.equal(ui.writes().at(-1).body.dry_run, false);
  assert.equal(ui.window.document.activeElement, ui.input('CS211'), 'the removed row\'s field, re-rendered');
});

test('Discard puts the keyboard on Search, not on the page', async t => {
  const ui = await page(t);
  await ui.type('AI491', '6');
  ui.$('spAdvReset').focus();
  ui.$('spAdvReset').click();
  assert.equal(ui.window.document.activeElement, ui.$('spAdvSearch'));
});

/* ── several programmes on screen ── */

for (const typed of ['AI,DS', 'AI, DS']) {
  test(`with "${typed}" on screen a save names both, and a limit only AI saved shows as mixed`, async t => {
    const ui = await page(t, { program: typed });
    assert.equal(ui.input('AI491').value, '', 'AI saved 5, DS nothing: no single value');
    assert.equal(ui.input('AI491').placeholder, say('mixed', 'مختلف'));
    assert.equal(ui.row('AI491').querySelector('.sp-adv-src').innerHTML, '<bdi>AI&nbsp;5 · DS&nbsp;—</bdi>', 'what each has');
    assert.equal(ui.row('MATH203').querySelector('.sp-adv-src'), null, 'nobody saved one');
    assert.ok(!ui.row('AI491').classList.contains('sp-adv-draft'));

    await ui.type('AI491', '7');
    ui.$('spAdvSaveDb').click();
    await settle();
    assert.deepEqual(ui.writes()[0].body.programs, ['AI', 'DS']);
    assert.deepEqual(ui.writes()[0].body.changes, [{ course_code: 'AI491', side: 'M', max_capacity: 7, all_programmes: false }]);

    ui.row('CS211').querySelector('.adv-remove').click();
    await settle();
    const removal = ui.writes().filter(w => w.body.changes[0].course_code === 'CS211');
    assert.deepEqual(removal[0].body.programs, ['AI', 'DS']);
    assert.deepEqual(removal[0].body.changes, [{ course_code: 'CS211', side: 'M', max_capacity: null, all_programmes: false }]);
  });
}

/* ── refusals, repeats, leaving ── */

for (const [status, data, words] of [
  [400, { ok: false, code: 'course_not_in_programmes', course_code: 'AI491', error: 'server words' },
    ['AI491 is not taught by the programs on screen.', 'AI491 لا يُدرَّس في البرامج المعروضة.']],
  [403, { error: 'Insufficient role' }, ['You are not allowed to save limits.', 'لا تملك صلاحية حفظ الحدود.']],
]) {
  test(`a refused preview (${status}) is explained, commits nothing and keeps the drafts`, async t => {
    const ui = await page(t, { limits: limitsServer({ preview: () => answer(data, status) }) });
    await ui.type('AI491', '6');
    ui.$('spAdvSaveDb').click();
    await settle();

    assert.equal(ui.text('spStatus'), say(...words));
    assert.deepEqual(ui.writes().map(w => w.body.dry_run), [true]);
    assert.equal(ui.dialogs.length, 0);
    assert.ok(ui.row('AI491').classList.contains('sp-adv-draft'));
  });
}

test('a second press of Save while the review is loading sends nothing more', async t => {
  let release;
  const gate = new Promise(resolve => { release = resolve; });
  const ui = await page(t, { limits: limitsServer({ preview: async body => { await gate; return limitsServer()(body); } }) });
  await ui.type('AI491', '6');

  ui.$('spAdvSaveDb').click();
  ui.$('spAdvSaveDb').click();
  await settle();
  assert.equal(ui.saveOff(), true, 'busy');
  release();
  await settle();

  assert.deepEqual(ui.writes().map(w => w.body.dry_run), [true, false]);
  assert.equal(ui.dialogs.length, 1);
});

test('leaving the page warns while a draft is unsaved, and not after Discard', async t => {
  const ui = await page(t);
  const leave = () => {
    const event = new ui.window.Event('beforeunload', { cancelable: true });
    ui.window.dispatchEvent(event);
    return event.defaultPrevented;
  };
  assert.equal(leave(), false);
  await ui.type('AI491', '6');
  assert.equal(leave(), true);
  ui.$('spAdvReset').click();
  assert.equal(leave(), false);
});

test('a preview with nothing to change drops those drafts and reloads the saved limits', async t => {
  const ui = await page(t, { limits: limitsServer({ preview: body => answer({ ok: true, dry_run: true, programs: body.programs, unchanged: 1, preview_token: 't', changes: [] }) }) });
  ui.row('AI491').querySelector('.adv-all').click();
  await settle();
  assert.equal(ui.text('spAdvBadge'), '1');

  ui.$('spAdvSaveDb').click();
  await settle();

  assert.equal(ui.text('spStatus'), say('Nothing to change: the saved limits already match.', 'لا شيء يتغيّر: الحدود المحفوظة مطابقة.'));
  assert.equal(ui.requests.filter(r => r.method === 'GET').length, 2, 'the panel was reloaded');
  assert.ok(!ui.row('AI491').classList.contains('sp-adv-draft'));
  assert.equal(ui.text('spAdvBadge'), '');
  assert.equal(ui.dialogs.length, 0);
});

test('a save refused because the limits moved reloads them and keeps the drafts', async t => {
  const ui = await page(t, { limits: limitsServer({ commit: () => answer({ ok: false, code: 'preview_stale', error: 'x' }, 409) }) });
  await ui.type('AI491', '6');
  ui.$('spAdvSaveDb').click();
  await settle();

  assert.equal(ui.requests.filter(r => r.method === 'GET').length, 2, 'reloaded');
  assert.equal(ui.input('AI491').value, '6');
  assert.ok(ui.row('AI491').classList.contains('sp-adv-draft'));
  assert.match(ui.text('spStatus'), AR ? /تغيّرت الحدود المحفوظة/ : /The saved limits changed since you reviewed them/);
});

test('a reload after a refused save keeps what the user typed, never turns back a limit someone else saved', async t => {
  /* Meanwhile another user saved AI491 = 8 and CS211 = 25 for AI. */
  let movedOn = false;
  const moved = { AI491: 8, CS211: 25 };
  const ui = await page(t, {
    courses: prog => answer({ ok: true, courses: coursesFor(prog).map(c => (movedOn && moved[c.course_code]
      ? { ...c, programme_max: moved[c.course_code], programme_limits: { AI: moved[c.course_code] } } : c)) }),
    limits: limitsServer({ commit: () => { movedOn = true; return answer({ ok: false, code: 'preview_stale', error: 'x' }, 409); } }),
  });
  ui.row('CS211').querySelector('.adv-all').click();   // scope only: its value is the pre-filled 30
  await ui.type('MATH203', '45');                      // a value the user typed
  await settle();

  ui.$('spAdvSaveDb').click();
  await settle();
  assert.equal(ui.requests.filter(r => r.method === 'GET').length, 2, 'reloaded after the 409');

  assert.equal(ui.input('AI491').value, '8', 'a row nobody here edited shows the new saved limit');
  assert.ok(!ui.row('AI491').classList.contains('sp-adv-draft'));
  assert.equal(ui.input('CS211').value, '25', 'the scope-only draft shows the limit saved now, not the old 30');
  /* It was ticked on 30: applying 25 everywhere is not what the user chose. */
  assert.equal(ui.row('CS211').querySelector('.adv-all').checked, false, 'its All programmes is cleared');
  assert.ok(!ui.row('CS211').classList.contains('sp-adv-draft'));
  assert.equal(ui.input('MATH203').value, '45', 'a typed value is kept');
  assert.equal(ui.text('spAdvDrafts'), say(
    '1 unsaved change · CS211: the limit shown changed, so All programs was cleared; tick it again to apply the limit shown now',
    `تعديلات غير محفوظة: 1 · ${isle('CS211')}: تغيّر الحد المعروض فأُلغي تحديد «كل البرامج»؛ حدّده مرة أخرى لتطبيق الحد المعروض الآن`,
  ));

  ui.$('spAdvSaveDb').click();
  await settle();
  assert.deepEqual(ui.writes()[2].body.changes, [
    { course_code: 'MATH203', side: 'M', max_capacity: 45, all_programmes: false },
  ], 'the next save never writes 30 over the other user\'s 25, nor 25 everywhere unasked');
});

/* A row changed only in scope ("All programmes" ticked on the limit it showed). */
const tickAll = async (ui, code) => { ui.row(code).querySelector('.adv-all').click(); await settle(); };

test('a scope-only draft survives a reload that still shows the limit it was ticked on', async t => {
  const ui = await page(t, { limits: limitsServer({ commit: () => answer({ ok: false, code: 'preview_stale', error: 'x' }, 409) }) });
  await tickAll(ui, 'CS211');
  ui.$('spAdvSaveDb').click();
  await settle();
  assert.equal(ui.requests.filter(r => r.method === 'GET').length, 2, 'reloaded after the 409');

  assert.equal(ui.input('CS211').value, '30');
  assert.equal(ui.row('CS211').querySelector('.adv-all').checked, true, 'still 30: the choice stands');
  assert.ok(ui.row('CS211').classList.contains('sp-adv-draft'));
  assert.equal(ui.text('spAdvDrafts'), say('1 unsaved change', 'تعديلات غير محفوظة: 1'));
});

for (const [name, moved] of [
  ['becomes mixed', { programmes: ['AI', 'DS'], programme_limits: { AI: 30, DS: 35 } }],
  ['loses its limit', { programme_max: null, programme_limits: {} }],
]) {
  test(`a scope-only draft whose row ${name} on a reload is cleared, and the panel says so`, async t => {
    let movedOn = false;
    const ui = await page(t, {
      courses: prog => answer({ ok: true, courses: coursesFor(prog).map(c => (movedOn && c.course_code === 'CS211' ? { ...c, ...moved } : c)) }),
      limits: limitsServer({ commit: () => { movedOn = true; return answer({ ok: false, code: 'limit_changed', error: 'x' }, 409); } }),
    });
    await tickAll(ui, 'CS211');
    ui.$('spAdvSaveDb').click();
    await settle();

    assert.equal(ui.input('CS211').value, '');
    assert.equal(ui.row('CS211').querySelector('.adv-all').checked, false, 'a ticked box would claim a change nobody can save');
    assert.equal(ui.text('spAdvBadge'), '');
    assert.match(ui.text('spAdvDrafts'), AR ? /فأُلغي تحديد «كل البرامج»/ : /^CS211: the limit shown changed, so All programs was cleared/);
    ui.$('spAdvSaveDb').click();
    await settle();
    assert.equal(ui.writes().length, 2, 'nothing more is sent: only the refused preview and commit');
  });
}

test('a programme change keeps a scope-only draft only while its row shows the same limit', async t => {
  const ui = await page(t);
  await tickAll(ui, 'CS211');
  assert.equal(ui.text('spAdvDrafts'), say('1 unsaved change', 'تعديلات غير محفوظة: 1'));

  await ui.setProgram('AI,DS');   // AI saved 30, DS nothing: mixed
  assert.equal(ui.input('CS211').placeholder, say('mixed', 'مختلف'));
  assert.equal(ui.row('CS211').querySelector('.adv-all').checked, false);
  assert.match(ui.text('spAdvDrafts'), AR ? /تغيّر الحد المعروض/ : /^CS211: the limit shown changed/);
  ui.$('spAdvSaveDb').click();
  await settle();
  assert.deepEqual(ui.writes(), [], 'no limit the user never saw is saved');

  /* Acting on the row again: the note has been read. */
  await ui.type('CS211', '28');
  assert.equal(ui.text('spAdvDrafts'), say('1 unsaved change', 'تعديلات غير محفوظة: 1'));
});

/* ── the rows on screen are the programme a save names ── */

test('while a new programme\'s list loads, or after it failed, Save sends nothing', async t => {
  let answerDs;
  const pending = new Promise(resolve => { answerDs = resolve; });
  const ui = await page(t, { courses: prog => (prog === 'DS' ? pending : answer({ ok: true, courses: coursesFor(prog) })) });
  await ui.type('CS211', '45');

  await ui.setProgram('DS');
  assert.equal(ui.saveOff(), true);
  ui.$('spAdvSaveDb').click();
  await settle();
  assert.deepEqual(ui.writes(), [], 'loading: the table on screen is still AI\'s');
  assert.equal(ui.text('spStatus'), say('The course list is loading…', 'جارٍ تحميل قائمة المقررات…'));

  answerDs(answer({ ok: false, error: 'boom' }, 500));
  await settle();
  assert.equal(ui.saveOff(), true);
  ui.$('spAdvSaveDb').click();
  await settle();
  assert.deepEqual(ui.writes(), [], 'failed: nothing is saved for DS with AI\'s rows');
  assert.match(ui.text('spStatus'), AR ? /لم تُحمَّل قائمة المقررات/ : /The course list didn't load/);
  assert.equal(ui.input('CS211').value, '45', 'the draft is still there');
});

test('an older list answering late does not replace the newer programme\'s rows', async t => {
  let answerCs;
  const slow = new Promise(resolve => { answerCs = resolve; });
  const ui = await page(t, { courses: prog => (prog === 'CS' ? slow : answer({ ok: true, courses: coursesFor(prog).map(c => ({ ...c, programme_limits: prog === 'DS' ? {} : c.programme_limits })) })) });

  await ui.setProgram('CS');
  await ui.setProgram('DS');
  answerCs(answer({ ok: true, courses: [coursesFor('CS')[0]] }));
  await settle();

  assert.equal(ui.window.document.querySelectorAll('#spAdvBody tr[data-code]').length, 5, 'DS\'s rows stay');
  await ui.type('CS211', '31');
  ui.$('spAdvSaveDb').click();
  await settle();
  assert.deepEqual(ui.writes()[0].body.programs, ['DS']);
});

test('a draft for a course the new programme does not list comes back with the course', async t => {
  const ui = await page(t, { courses: prog => answer({ ok: true, courses: coursesFor(prog).filter(c => prog !== 'CS' || c.course_code !== 'AI491') }) });
  await ui.type('AI491', '6');

  await ui.setProgram('CS');
  assert.equal(ui.row('AI491'), null);
  assert.equal(ui.text('spAdvDrafts'), say('1 unsaved change for courses not on screen', 'تعديلات غير محفوظة لمقررات غير معروضة: 1'));
  assert.equal(ui.text('spAdvBadge'), '1');

  await ui.setProgram('AI');
  assert.equal(ui.input('AI491').value, '6');
  assert.ok(ui.row('AI491').classList.contains('sp-adv-draft'));
  assert.equal(ui.text('spAdvDrafts'), say('1 unsaved change', 'تعديلات غير محفوظة: 1'));
});

/* ── no programme on screen: the panel starts from what Generate applies ── */

test('with no programme the panel shows the lowest declared limit, and edits are only what-ifs', async t => {
  const ui = await page(t, { program: '' });
  assert.equal(ui.input('AI491').value, '5');
  assert.equal(ui.row('AI491').querySelector('.sp-adv-src').textContent, say('lowest declared', 'أدنى حد معلن'));
  assert.equal(ui.row('AI491').querySelector('.adv-remove'), null, 'nothing to remove from here');

  await ui.type('AI491', '5');
  assert.ok(!ui.row('AI491').classList.contains('sp-adv-draft'), 'the same limit Generate applies is no change');
  await ui.type('AI491', '40');
  assert.ok(ui.row('AI491').classList.contains('sp-adv-draft'));
  ui.$('spGenerate').click();
  await settle();
  assert.deepEqual(ui.requests.find(r => r.url === GENERATE).body.course_overrides, { AI491: 40 });

  const event = new ui.window.Event('beforeunload', { cancelable: true });
  ui.window.dispatchEvent(event);
  assert.equal(event.defaultPrevented, false, 'a what-if that cannot be saved is not "unsaved"');
});

test('with no programme a course whose departments differ names the limit of each and starts from none', async t => {
  const own = { limit_scope: 'by_department', programme_max: 30, department_limits: { 'AI/DS': 45, CS: 30 } };
  const courses = () => answer({ ok: true, courses: coursesFor('').map(c => (c.course_code === 'CS211' ? { ...c, ...own } : c)) });
  const ui = await page(t, { program: '', courses });
  assert.equal(ui.input('CS211').value, '');
  assert.equal(ui.input('CS211').placeholder, say('mixed', 'مختلف'));
  assert.equal(ui.row('CS211').querySelector('.sp-adv-src').innerHTML, '<bdi>AI/DS&nbsp;45 · CS&nbsp;30</bdi>');
  assert.equal(ui.row('CS211').querySelector('.adv-remove'), null, 'nothing to remove from here');
  assert.ok(!ui.row('CS211').classList.contains('sp-adv-draft'));

  await ui.type('CS211', '30');
  assert.ok(ui.row('CS211').classList.contains('sp-adv-draft'), 'one limit for all departments is a change');
  ui.$('spGenerate').click();
  await settle();
  assert.deepEqual(ui.requests.find(r => r.url === GENERATE).body.course_overrides, { CS211: 30 });
});

/* ── Generate and Export refusals in the page's words ── */

for (const [status, data, words] of [
  [500, { ok: false, code: 'generate_failed', error: 'The plan could not be computed.' }, ['The plan could not be computed.', 'تعذّر حساب الخطة.']],
  [429, { error: 'Rate limit exceeded. Please try again later.' }, ['Too many requests. Wait a moment and try again.', 'طلبات كثيرة. انتظر قليلاً ثم حاول.']],
  [400, { ok: false, code: 'invalid_term', error: 'semester must be 1, 2, or 3' }, ['The term or the year is not valid.', 'السنة أو الفصل غير صالح.']],
]) {
  test(`a refused Generate (${status}) is explained in the page's language`, async t => {
    const ui = await page(t, { generate: () => answer(data, status) });
    ui.$('spGenerate').click();
    await settle();
    assert.equal(ui.text('spStatus'), say(...words));
  });
}

/* ── The scope is a form: Enter in a field runs Generate, never Save ── */

test('the scope form submits through Generate only; Save and the limit fields are outside it', async t => {
  const ui = await page(t);
  const form = ui.$('spScopeForm');
  assert.equal(form.tagName, 'FORM');
  const submits = [...form.elements].filter(el => el.type === 'submit');
  assert.deepEqual(submits.map(el => el.id), ['spGenerate'], 'Enter clicks the first submit button: Generate');
  for (const id of ['spYear', 'spSemester', 'spProgram', 'spSectionM', 'spSectionF']) assert.equal(ui.$(id).form, form, id);
  assert.equal(ui.$('spAdvSaveDb').form, null, 'Save is never a submit of the scope form');
  assert.equal(ui.input('AI491').form, null, 'Enter in a limit field submits nothing');

  form.requestSubmit();   // what Enter in Year, Semester or Program does
  await settle();

  assert.equal(ui.requests.filter(r => r.url === GENERATE).length, 1);
  assert.deepEqual(ui.writes().filter(r => r.url !== GENERATE), [], 'Generate never saves');
  assert.equal(ui.window.location.pathname, '/section-planning/', 'no page load');
});

test('a second submit while Generate runs sends nothing more', async t => {
  let release;
  const gate = new Promise(resolve => { release = resolve; });
  const ui = await page(t, { generate: async () => { await gate; return answer(generated()); } });

  ui.$('spScopeForm').requestSubmit();
  ui.$('spScopeForm').requestSubmit();
  await settle();
  assert.equal(ui.requests.filter(r => r.url === GENERATE).length, 1);

  release();
  await settle();
  ui.$('spScopeForm').requestSubmit();
  await settle();
  assert.equal(ui.requests.filter(r => r.url === GENERATE).length, 2, 'free again once the first answered');
});

/* ── A phone shows every course's numbers ── */

/* A plan's summary as the server builds it (section_planning.compute_plan_summary). */
/* The server's totals: of what is on the timetable, and apart of what is not. */
const summaryOf = rows => ({
  ...totalsOf(rows.filter(row => !row.off_timetable)),
  off_timetable: totalsOf(rows.filter(row => row.off_timetable)),
});

function totalsOf(rows) {
  const departments = {};
  rows.forEach(row => {
    const d = departments[row.department] ||= { department: row.department, courses: 0, sections: 0, students: 0, total_credits: 0 };
    d.courses += 1; d.sections += row.num_sections;
    d.students += row.total_students; d.total_credits += 3 * row.num_sections;
  });
  return {
    total_courses: rows.length, total_sections: rows.reduce((n, r) => n + r.num_sections, 0),
    total_students: rows.reduce((n, r) => n + r.total_students, 0), avg_fill_percent: 50,
    departments: Object.values(departments).sort((a, b) => a.department.localeCompare(b.department)),
  };
}

function multiPlan() {
  const ai = [planRow('AI491', { num_sections: 7 }), planRow('MATH203', { num_sections: 1 })];
  const ds = [planRow('DS201', { num_sections: 2 }), planRow('MATH203', { num_sections: 1 })];
  const combined = [planRow('AI491', { num_sections: 7, programs: ['AI'] }),
    planRow('DS201', { num_sections: 2, programs: ['DS'] }),
    planRow('MATH203', { num_sections: 2, programs: ['AI', 'DS'] })];
  return {
    ok: true, mode: 'multi', year: 1448, semester: 1, section: 'M', student_count: 60, no_section: 0,
    combined_plan: combined, combined_summary: summaryOf(combined),
    programs: [
      { program: 'AI', student_count: 1, plan: ai, summary: summaryOf(ai) },
      { program: 'DS', student_count: 2, plan: ds, summary: summaryOf(ds) },
    ],
  };
}

const heads = (_ui, table) => [...table.querySelectorAll('thead th')].map(th => th.textContent.trim());

test('every result cell carries its column header as its phone label, and a card keeps the numbers', async t => {
  const ui = await page(t, { generate: body => answer(sectionPlan(body.section)) });
  ui.$('spGenerate').click();
  await settle();

  const table = ui.$('spTable');
  assert.ok(table.classList.contains('mobile-cards'));
  assert.ok(table.parentElement.classList.contains('table-wrap'), 'wider than the pane: it scrolls, not the page');
  const labels = heads(ui, table);
  const cells = [...table.querySelectorAll('tbody tr[data-code="AI331"] td')];
  assert.deepEqual(cells.map(td => td.dataset.label), labels);
  const hidden = cells.filter(td => td.classList.contains('mc-hide')).map(td => td.dataset.label);
  assert.deepEqual(hidden, say(['Hours', 'Per section'], ['الساعات', 'في الشعبة']));
  const card = cls => cells.find(td => td.classList.contains(cls));
  assert.equal(text(card('sp-c-demand')), '30');
  assert.equal(card('sp-c-sections').querySelector('strong').textContent, '2');
  assert.match(card('sp-c-max').textContent, /^25/, 'the number the sorter reads comes first');
  assert.equal(text(card('sp-c-fill')), '75%', 'no word where nothing asks for attention');
  assert.deepEqual(cells.filter(td => td.classList.contains('mc-primary')).map(td => td.dataset.label), labels.slice(0, 2));
});

test('each programme\'s table has the server\'s header and the same phone cards', async t => {
  const ui = await page(t, { program: 'AI,DS', generate: () => answer(multiPlan()) });
  ui.$('spGenerate').click();
  await settle();

  const tables = [...ui.window.document.querySelectorAll('#spMultiPrograms table.sp-plan-table')];
  assert.equal(tables.length, 2);
  for (const table of tables) {
    assert.deepEqual(heads(ui, table), heads(ui, ui.$('spTable')));
    assert.ok(table.classList.contains('mobile-cards') && table.classList.contains('sp-plan-table'));
    assert.ok(table.parentElement.classList.contains('table-wrap'));
    const row = table.querySelector('tbody tr[data-code]');
    assert.deepEqual([...row.children].map(td => td.dataset.label), heads(ui, table));
  }
});

/* ── Names, states and roles a screen reader and a keyboard rely on ── */

/* ── The tabs ── */

const tabs = ui => [...ui.$('spTabs').querySelectorAll('[role="tab"]')];
const openPanels = ui => tabs(ui).filter(tab => !ui.$(tab.getAttribute('aria-controls')).hidden).map(tab => tab.id);

test('a tab opens its own panel and no other, and says which is open', async t => {
  const ui = await page(t, { program: '' });
  assert.deepEqual(tabs(ui).map(tab => tab.id), ['spTabCourses', 'spToggleAdv', 'spToggleMeet'], 'without a plan there are no departments or programs');
  for (const tab of [...tabs(ui)].reverse()) {
    tab.click();
    assert.deepEqual(openPanels(ui), [tab.id]);
    assert.deepEqual(tabs(ui).filter(each => each.classList.contains('active')), [tab]);
    assert.equal(ui.$('spPane').dataset.view, tab.dataset.view);
  }
});

test('Departments and Programs are there while the plan has them, each with its number', async t => {
  let data = multiPlan();
  const ui = await page(t, { program: 'AI,DS', generate: () => answer(data) });
  const plan = async () => { ui.$('spGenerate').click(); await settle(); };
  await plan();
  assert.deepEqual(openPanels(ui), ['spTabCourses'], 'the list of limits was open: a new plan is shown');
  assert.deepEqual(tabs(ui).map(tab => [tab.id, tab.querySelector('.ux-tab-count')?.textContent]), [
    ['spTabCourses', undefined], ['spTabDepartments', '3'], ['spTabPrograms', '2'], ['spToggleAdv', ''], ['spToggleMeet', '']]);

  ui.$('spTabPrograms').click();
  await plan();
  assert.deepEqual(openPanels(ui), ['spTabPrograms'], 'the plan that is open stays open');
  const programs = ui.$('spTabPrograms');
  data = generated();                       // one program: its plan is the plan
  await plan();
  assert.equal(ui.$('spTabPrograms'), null, 'out of the page, so that the arrow keys never reach it');
  assert.deepEqual(openPanels(ui), ['spTabCourses']);
  assert.ok(ui.$('spMultiPrograms').hidden);

  data = multiPlan();
  await plan();
  assert.equal(ui.$('spTabPrograms'), programs);
  ui.$('spTabDepartments').click();
  ui.$('spReset').click();
  await settle();
  assert.deepEqual([tabs(ui).length, openPanels(ui)], [3, ['spTabCourses']]);
  assert.equal(ui.$('spNone').hidden, false);
});

/* ── The limits in the plan itself ── */

/* A plan as the server makes it with what is saved for AI's men, and with the what-ifs it was sent. */
const limitedPlan = ({ section, course_overrides: typed = {} }) => generated([
  planRow('AI491', { max_per_section: 5, limit_source: 'programme' }),
  planRow('CS211', { max_per_section: 30, limit_source: 'programme' }),
  planRow('MATH203', { max_per_section: 50, limit_source: 'rule', is_external: true }),
].map(row => (typed[row.course_code] ? { ...row, max_per_section: typed[row.course_code], limit_source: 'draft' } : row)), section);

async function planOnScreen(t, options = {}) {
  const ui = await page(t, { generate: body => answer(limitedPlan(body)), ...options });
  const generate = async () => { ui.$('spGenerate').click(); await settle(); };
  await generate();
  const field = code => ui.window.document.querySelector(`#spTable tr[data-code="${code}"] .sp-limit`);
  const steppedBack = () => [...ui.window.document.querySelectorAll('#spTable tr.sp-was')].map(tr => tr.dataset.code);
  /* As a person types: into the field, a value, and out of it again. */
  const typeIn = async (code, value) => {
    field(code).focus();
    field(code).value = value;
    ui.emit(field(code), 'input');
    await settle();
    field(code).blur();
    await settle();
  };
  return { ...ui, generate, field, steppedBack, typeIn };
}

test('a limit typed in the plan is the draft of its row in the list, and the other way round', async t => {
  const ui = await planOnScreen(t);
  const values = () => ['AI491', 'CS211', 'MATH203'].map(code => [ui.field(code).value, ui.field(code).placeholder]);
  assert.deepEqual(values(), [['5', '40'], ['30', '40'], ['', '50']], 'its own limit, and in grey what holds without one');
  assert.deepEqual(ui.steppedBack(), []);

  await ui.typeIn('AI491', '٦');
  assert.equal(ui.input('AI491').value, '٦');
  assert.ok(ui.row('AI491').classList.contains('sp-adv-draft'));
  assert.deepEqual([ui.text('spAdvBadge'), ui.field('AI491').classList.contains('is-draft')], ['1', true]);
  assert.deepEqual(ui.steppedBack(), ['AI491'], 'its sections are of the limit before');
  assert.equal(ui.writes().filter(w => w.url !== GENERATE).length, 0, 'nothing is saved from here');

  await ui.type('MATH203', '45');
  assert.deepEqual([ui.field('MATH203').value, ui.field('MATH203').classList.contains('is-draft')], ['45', true]);

  await ui.generate();
  assert.deepEqual(ui.generates().at(-1).body.course_overrides, { AI491: 6, MATH203: 45 });
  assert.deepEqual(ui.steppedBack(), [], 'the plan is of these limits now');
  assert.equal(ui.field('AI491').value, '٦', 'and they are still drafts');

  ui.$('spToggleAdv').click();
  ui.$('spAdvReset').click();
  assert.deepEqual([ui.field('AI491').value, ui.field('MATH203').value], ['5', '']);
  assert.deepEqual(ui.steppedBack(), ['AI491', 'MATH203'], 'the plan counted with the drafts');
});

test('a limit typed in the plan before the list was read waits for its row', async t => {
  let answerList;
  const slow = new Promise(resolve => { answerList = resolve; });
  const ui = await planOnScreen(t, { open: false, courses: (prog, side) => slow.then(() => answer({ ok: true, courses: coursesFor(prog, side) })) });
  assert.equal(ui.lists().length, 0, 'a plan alone asks for no list');

  await ui.typeIn('CS211', '28');
  assert.equal(ui.lists().length, 1, 'about to be changed: what is saved for it is read');
  assert.deepEqual([ui.text('spAdvBadge'), ui.text('spAdvDrafts')], ['1', say('1 unsaved change · The course list is loading…', 'تعديلات غير محفوظة: 1 · جارٍ تحميل قائمة المقررات…')]);
  assert.equal(ui.saveOff(), true);
  await ui.generate();
  assert.deepEqual(ui.generates().at(-1).body.course_overrides, { CS211: 28 });

  answerList();
  await settle();
  assert.equal(ui.input('CS211').value, '28');
  assert.ok(ui.row('CS211').classList.contains('sp-adv-draft'));
  assert.equal(ui.saveOff(), false);
  await ui.typeIn('CS211', '30');
  assert.equal(ui.text('spAdvBadge'), '', 'as saved: no change any more');
});

test('a value that is no limit is marked in the plan too, and never used', async t => {
  for (const open of [true, false]) {
    const ui = await planOnScreen(t, { open });
    await ui.typeIn('CS211', '9999');
    assert.equal(ui.field('CS211').getAttribute('aria-invalid'), 'true');
    assert.equal(ui.field('CS211').classList.contains('is-draft'), false);
    assert.equal(ui.text('spAdvDrafts'), say('1 value to fix before saving', 'قيم تحتاج إلى تصحيح قبل الحفظ: 1'));
    await ui.generate();
    assert.equal('course_overrides' in ui.generates().at(-1).body, false);
    await ui.typeIn('CS211', '');
    assert.deepEqual([ui.field('CS211').value, ui.field('CS211').getAttribute('aria-invalid')], ['30', 'false'], 'emptied: the saved limit again, never its removal');
  }
});

test('while the fields name another plan, no limit can be typed in this one', async t => {
  const ui = await planOnScreen(t, { courses: (prog, side) => answer({ ok: true, courses: coursesFor(prog, side).map(c => (prog === 'DS' ? { ...c, programme_limits: { DS: 9 } } : c)) }) });
  const state = () => [ui.field('AI491').disabled, ui.field('AI491').value, ui.steppedBack()];
  assert.deepEqual(state(), [false, '5', []]);
  await ui.choose('F');
  assert.deepEqual(state(), [true, '5', []], 'the women have a limit of their own, and this is the plan of the men');
  await ui.choose('M');
  assert.deepEqual(state(), [false, '5', []]);
  await ui.setProgram('DS');
  assert.deepEqual(state(), [true, '5', []]);
  await ui.setProgram('AI');
  assert.deepEqual(state(), [false, '5', []]);
});

test('the plan is filtered by the beginnings of codes, and the files with it', async t => {
  const ui = await planOnScreen(t, { open: false });
  const shown = typed => {
    ui.$('spDeptFilter').value = typed;
    ui.emit(ui.$('spDeptFilter'), 'input');
    return [...ui.window.document.querySelectorAll('#spTable tr[data-code]')].filter(tr => !tr.hidden).map(tr => tr.dataset.code);
  };
  assert.deepEqual(shown('cs'), ['CS211']);
  assert.deepEqual(shown('ma, ai4'), ['AI491', 'MATH203']);
  ui.$('spExport').click();
  await settle();
  assert.equal(ui.requests.at(-1).body.dept_filter, 'MA, AI4');
  assert.equal(ui.$('spNoMatch').hidden, true);
  assert.deepEqual(shown('phys'), []);
  assert.equal(ui.$('spNoMatch').hidden, false);
  assert.equal(shown(' ').length, 3);
  shown('cs');
  await ui.generate();
  assert.equal(ui.window.document.querySelectorAll('#spTable tr[data-code]:not([hidden])').length, 1, 'the next plan is filtered too');
});

test('the codes narrow the table of every program as well, and those of the next plan', async t => {
  const ui = await page(t, { program: 'AI,DS', generate: () => answer(multiPlan()) });
  const generate = async () => { ui.$('spGenerate').click(); await settle(); };
  const typed = value => { ui.$('spDeptFilter').value = value; ui.emit(ui.$('spDeptFilter'), 'input'); };
  /* Of each program: the courses that are seen, and the sentence where there is none. */
  const programs = () => [...ui.window.document.querySelectorAll('#spMultiPrograms .sp-prog')].map(block => {
    const none = block.querySelector('.sp-no-match');
    return [[...block.querySelectorAll('.sp-plan-table tr[data-code]:not([hidden])')].map(tr => tr.dataset.code).join(' '), none.hidden ? '' : text(none)];
  });
  await generate();
  assert.deepEqual(programs(), [['AI491 MATH203', ''], ['DS201 MATH203', '']]);
  typed('ds');
  const narrowed = [['', say('No course has this code.', 'لا مقرر بهذا الرمز.')], ['DS201', '']];
  assert.deepEqual(programs(), narrowed);
  await generate();
  assert.deepEqual(programs(), narrowed, 'the next plan too');
  typed('');
  assert.deepEqual(programs(), [['AI491 MATH203', ''], ['DS201 MATH203', '']]);
});

test('both files take the codes while the open tab shows their field, and hold the whole plan otherwise', async t => {
  const ui = await page(t, { program: 'AI,DS', open: false, generate: () => answer(multiPlan()) });
  const inSight = id => !ui.$(id).closest('[hidden]');
  assert.equal(inSight('spDeptFilter'), false, 'there is nothing to narrow before a plan');
  ui.$('spGenerate').click();
  await settle();
  ui.$('spDeptFilter').value = 'ds';
  ui.emit(ui.$('spDeptFilter'), 'input');
  await ui.setProgram('');
  const found = [];
  for (const tab of tabs(ui)) {
    tab.click();
    await settle();
    const taken = [];
    for (const [button, url] of [['spExport', EXPORT], ['spExportRosters', ROSTERS]]) {
      ui.$(button).click();
      await settle();
      const { body } = ui.requests.findLast(request => request.url === url);
      assert.equal(body.program, 'AI,DS', 'the files are of the plan on screen');
      taken.push(body.dept_filter ?? 'all');
    }
    found.push([tab.id, inSight('spDeptFilter'), ...taken]);
    assert.ok(inSight('spResultsScope'), `${tab.id}: which plan the files hold, now that the fields name another`);
  }
  assert.deepEqual(found, [
    ['spTabCourses', true, 'DS', 'DS'],
    ['spTabDepartments', false, 'all', 'all'],
    ['spTabPrograms', true, 'DS', 'DS'],
    ['spToggleAdv', false, 'all', 'all'],
    ['spToggleMeet', false, 'all', 'all'],
  ]);
});

test('Reset puts every field back as the page opened with it, and takes the plan away', async t => {
  const ui = await page(t, { open: false });
  const fields = ['spSemester', 'spYear', 'spCapLocal4', 'spCapLocalOther', 'spCapExternal'];
  const now = () => fields.map(id => ui.$(id).value);
  const first = now();
  for (const id of fields) ui.$(id).value = '2';
  ui.$('spGenerate').click();
  await settle();
  assert.deepEqual([ui.$('spResults').classList.contains('d-none'), ui.$('spExport').disabled, ui.$('spExportRosters').disabled], [false, false, false]);

  ui.$('spReset').click();
  await settle();
  assert.deepEqual(now(), first);
  assert.equal(ui.$('spProgram').value, '');
  assert.deepEqual([ui.$('spResults').classList.contains('d-none'), ui.$('spExport').disabled, ui.$('spExportRosters').disabled], [true, true, true]);
  assert.equal(ui.window.document.querySelectorAll('#spTable tr[data-code]').length, 0);
  assert.equal(ui.$('spPlanHead').hidden, true);
});

test('the foot under the limits is there while something waits, and Save keeps its line to a screen reader', async t => {
  const ui = await page(t);
  const idle = () => ui.$('spAdvFoot').hasAttribute('data-idle');
  assert.equal(idle(), true);
  assert.equal(ui.$('spAdvSaveDb').getAttribute('aria-describedby'), 'spAdvDrafts');
  await ui.type('AI491', '6');
  assert.equal(idle(), false);
  await ui.type('AI491', '5');
  assert.equal(idle(), true);
  await ui.type('AI491', 'x');
  assert.equal(idle(), false, 'a value to fix is something too');
});

test('every field has an accessible name in the page\'s language', async t => {
  const ui = await page(t);
  const label = id => ui.$(id).labels[0]?.textContent.trim();
  assert.deepEqual(['spProgram', 'spSemester', 'spYear', 'spDeptFilter', 'spAdvSearch'].map(label),
    say(['Program', 'Term', 'Year', 'Course code', 'Find a course'], ['البرنامج', 'الفصل', 'السنة', 'رمز المقرر', 'البحث عن مقرر']));
  assert.deepEqual(['spCapLocal4', 'spCapLocalOther', 'spCapExternal'].map(label),
    say(['College, 4 hours or more', 'College, other courses', 'University courses'], ['الكلية، 4 ساعات فأكثر', 'الكلية، مقررات أخرى', 'مقررات الجامعة']));
  for (const tr of ui.window.document.querySelectorAll('#spAdvBody tr[data-code]')) {
    const code = tr.dataset.code;
    assert.equal(tr.querySelector('.adv-input').getAttribute('aria-label'), say(`Seat limit of ${code} for men`, `الحد الأقصى لشعبة ${code} للطلاب`));
    assert.match(tr.querySelector('.adv-all').getAttribute('aria-label'), new RegExp(code));
  }
});

test('the status line is polite, an error is an alert, and a warning is amber, never the error style', async t => {
  let refuse = false;
  const ui = await page(t, { generate: () => (refuse ? answer({ ok: false, code: 'invalid_term' }, 400) : answer(generated())) });
  const status = ui.$('spStatus');
  assert.equal(status.getAttribute('role'), 'status');
  assert.equal(status.getAttribute('aria-live'), 'polite');

  ui.$('spAdvSaveDb').click();   // nothing to save: a warning
  await settle();
  assert.equal(ui.text('spStatus'), say('Nothing to change: the saved limits already match.', 'لا شيء يتغيّر: الحدود المحفوظة مطابقة.'));
  assert.deepEqual([status.className, status.dataset.tone], ['page-note', 'warning']);
  assert.equal(status.getAttribute('role'), 'status');
  assert.equal(status.getAttribute('aria-live'), 'polite');

  refuse = true;
  ui.$('spGenerate').click();
  await settle();
  assert.deepEqual([status.className, status.dataset.tone], ['page-note', 'critical']);
  assert.equal(status.getAttribute('role'), 'alert');
  assert.equal(status.getAttribute('aria-live'), 'assertive');

  refuse = false;
  ui.$('spGenerate').click();
  await settle();
  assert.equal(status.className, 'visually-hidden', 'the plan itself is what the eye sees');
  assert.equal(status.dataset.tone, undefined);
  assert.equal(status.getAttribute('role'), 'status');
  assert.equal(status.getAttribute('aria-live'), 'polite');
});

test('each program of several is a closed row that opens its own plan', async t => {
  const ui = await page(t, { program: 'AI,DS', generate: () => answer(multiPlan()) });
  ui.$('spGenerate').click();
  await settle();

  const blocks = [...ui.$('spMultiPrograms').children];
  assert.deepEqual(blocks.map(block => [block.tagName, block.open, block.firstElementChild.tagName]), [['DETAILS', false, 'SUMMARY'], ['DETAILS', false, 'SUMMARY']], 'native: the browser gives the keys and the state');
  assert.deepEqual(blocks.map(block => block.querySelector('summary h2').textContent), ['AI', 'DS'], 'still a heading');
  assert.deepEqual(blocks.map(block => codes(block.querySelector('table.sp-plan-table'))), [['AI491', 'MATH203'], ['DS201', 'MATH203']]);
  assert.equal(ui.$('spMultiPrograms').querySelectorAll('.sp-limit').length, 0, 'a limit is changed in the plan they share, or in the list');
});

function sortPlan() {
  return generated([planRow('AI491', { total_students: 30 }), planRow('CS211', { total_students: 10 }), planRow('MATH203', { total_students: 20 })]);
}
const codes = table => [...table.querySelectorAll('tbody tr[data-code]')].map(tr => tr.dataset.code);
/* How many times one press sorted: the shared sorter sets the pressed
 * header's aria-sort twice per sort (reset, then the direction). */
function sortsPerPress(window, th) {
  const seen = new window.MutationObserver(() => {});
  seen.observe(th, { attributes: true, attributeFilter: ['aria-sort'] });
  th.click();
  const records = seen.takeRecords().length;
  seen.disconnect();
  return records / 2;
}

test('a column sorts once per press however many results came before, and a new result keeps the sort', async t => {
  const ui = await page(t, { generate: () => answer(sortPlan()) });
  for (let i = 0; i < 3; i++) { ui.$('spGenerate').click(); await settle(); }
  const table = ui.$('spTable');
  const students = table.querySelector('thead .sp-c-demand');

  assert.equal(sortsPerPress(ui.window, students), 1);
  assert.equal(students.getAttribute('aria-sort'), 'ascending');
  assert.deepEqual(codes(table), ['CS211', 'MATH203', 'AI491']);
  assert.equal(sortsPerPress(ui.window, students), 1);
  assert.equal(students.getAttribute('aria-sort'), 'descending');
  assert.deepEqual(codes(table), ['AI491', 'MATH203', 'CS211']);

  ui.$('spGenerate').click();
  await settle();
  assert.equal(students.getAttribute('aria-sort'), 'descending', 'the header still tells the truth');
  assert.deepEqual(codes(table), ['AI491', 'MATH203', 'CS211']);
  students.click();
  assert.deepEqual(codes(table), ['CS211', 'MATH203', 'AI491']);
});

test('the table of a program sorts once per press after being opened and closed', async t => {
  const data = multiPlan();
  data.programs[0].plan = sortPlan().plan;
  const ui = await page(t, { program: 'AI,DS', generate: () => answer(data) });
  ui.$('spGenerate').click();
  await settle();
  const block = ui.$('spMultiPrograms').firstElementChild;
  for (let i = 0; i < 3; i++) { block.querySelector('summary').click(); await settle(); }   // open, close, open
  assert.equal(block.open, true);
  const table = block.querySelector('table.sp-plan-table');
  const students = table.querySelector('thead .sp-c-demand');

  assert.equal(sortsPerPress(ui.window, students), 1);
  assert.equal(students.getAttribute('aria-sort'), 'ascending');
  assert.deepEqual(codes(table), ['CS211', 'MATH203', 'AI491']);
});

/* ── The Department Summary adds up to the KPIs ── */

const cellsOf = tr => Object.fromEntries([...tr.querySelectorAll('[data-col]')].map(td => [td.dataset.col, Number(td.textContent)]));

test('the summary\'s total row equals the KPIs, with a subtotal per group', async t => {
  const plan = [
    planRow('AI331', { num_sections: 3 }),
    planRow('CS211', { num_sections: 2 }),
    planRow('MATH203', { num_sections: 2 }),
  ];
  const data = generated(plan);
  data.summary = summaryOf(plan);
  const ui = await page(t, { generate: () => answer(data) });
  ui.$('spGenerate').click();
  await settle();

  const doc = ui.window.document;
  assert.deepEqual(summaryGroups(ui), [['ours', ['AI', 'CS']], ['service', ['MATH']]]);
  const total = cellsOf(doc.querySelector('#spDeptSummary tr[data-sum-total]'));
  assert.equal(String(total.sections), ui.text('spKpiSections'));
  assert.equal(String(total.courses), ui.text('spKpiCourses'));
  assert.deepEqual([total.sections, total.courses], [7, 3]);
  assert.equal(cellsOf(doc.querySelector('#spDeptSummary [data-subtotal="ours"]')).sections, 5);
  assert.equal(cellsOf(doc.querySelector('#spDeptSummary [data-subtotal="service"]')).sections, 2);
  const heads = [...doc.querySelectorAll('#spDeptSummary thead th')].map(th => th.textContent);
  assert.deepEqual(heads, say(
    ['Department', 'Sections', 'Courses', 'Places needed', 'Teaching hours'],
    ['القسم', 'الشعب', 'المقررات', 'المقاعد المطلوبة', 'ساعات التدريس'],
  ));
  // Each number sits under its own header, in every row.
  for (const tr of doc.querySelectorAll('#spDeptSummary tr[data-dept], #spDeptSummary tr[data-sum-total]')) {
    assert.deepEqual([...tr.children].slice(1).map(td => td.dataset.col), ['sections', 'courses', 'students', 'total_credits']);
  }
});
test('one group needs no subtotal', async t => {
  const plan = [planRow('AI331', { num_sections: 2 })];
  const data = generated(plan);
  data.summary = summaryOf(plan);
  const ui = await page(t, { generate: () => answer(data) });
  ui.$('spGenerate').click();
  await settle();
  assert.deepEqual(summaryGroups(ui), [['ours', ['AI']]]);
  assert.equal(ui.window.document.querySelectorAll('#spDeptSummary .sp-sum-sub').length, 0);
  assert.equal(cellsOf(ui.window.document.querySelector('#spDeptSummary [data-sum-total]')).sections, 2);
});

test('several programmes: the summary totals the pooled KPIs, and each programme\'s totals its heading', async t => {
  const data = multiPlan();
  const ui = await page(t, { program: 'AI,DS', generate: () => answer(data) });
  ui.$('spGenerate').click();
  await settle();

  const doc = ui.window.document;
  const pooled = cellsOf(doc.querySelector('#spDeptSummary [data-sum-total]'));
  assert.equal(String(pooled.sections), ui.text('spKpiSections'));
  assert.equal(String(pooled.courses), ui.text('spKpiCourses'));
  assert.deepEqual(summaryGroups(ui), [['ours', ['AI', 'DS']], ['service', ['MATH']]]);

  const blocks = [...doc.querySelectorAll('#spMultiPrograms .sp-prog')];
  assert.equal(blocks.length, 2);
  blocks.forEach((block, i) => {
    const prog = data.programs[i];
    const total = cellsOf(block.querySelector('[data-sum-total]'));
    assert.deepEqual([total.courses, total.sections], [prog.summary.total_courses, prog.summary.total_sections]);
    const heading = text(block.querySelector('summary'));
    const sections = prog.summary.total_sections;
    assert.ok(heading.endsWith(say(`${sections} section${sections === 1 ? '' : 's'}`, `الشعب: ${sections}`)), heading);
  });
  assert.deepEqual(summaryGroups(ui, blocks[1]), [['ours', ['DS']], ['service', ['MATH']]]);
});

/* ── What is no course with classes: said in its row, and added up apart ── */

const OFF = say('Not on the timetable', 'خارج الجدول');
const everyKind = () => [
  planRow('AI331', { num_sections: 3, status: 'full' }),
  planRow('AI492', { num_sections: 8, status: 'full', off_timetable: true }),
  planRow('AI3', { num_sections: 2, status: 'full', no_course: 'not_published' }),
  planRow('AI4', { status: 'underfilled', no_course: 'invalid_mapping' }),
  planRow('AI5', { no_course: 'no_term_scope' }),
  planRow('CHEM101', { status: 'underfilled', off_timetable: true }),
  planRow('MATH203', { num_sections: 2, status: 'underfilled' }),
  planRow('MATH204', { num_sections: 2 }),
];
const planned = async (t, data, program = 'AI') => {
  const ui = await page(t, { program, generate: () => answer(data) });
  ui.$('spGenerate').click();
  await settle();
  return ui;
};

test('a row that is no course with classes says what it is, and not how full it is', async t => {
  const plan = everyKind();
  const ui = await planned(t, { ...generated(plan), summary: summaryOf(plan) });
  const none = say('No course chosen', 'لم يُختر مقرر');
  const [full, under] = say(['Full', 'Underfilled'], ['ممتلئ', 'ناقص']);
  const states = [...ui.window.document.querySelectorAll('#spTable tbody tr')].map(tr => [tr.dataset.code,
    ...[...tr.querySelectorAll('.pill-status')].flatMap(one => [one.closest('td').classList[0], one.className.split(' ')[1], text(one)])]);
  // What a row is stands with its name, a dot and its word; how full it is stands beside its bar.
  assert.deepEqual(states, [
    ['AI331', 'sp-c-fill', 'pill-a', full],
    ['AI492', 'sp-c-name', 'pill-muted', OFF],
    ['AI3', 'sp-c-name', 'pill-a', none],
    ['AI4', 'sp-c-name', 'pill-a', say('The chosen courses cannot be used', 'لا يمكن استخدام المقررات المختارة')],
    ['AI5', 'sp-c-name', 'pill-a', none],
    ['CHEM101', 'sp-c-name', 'pill-muted', OFF],
    ['MATH203', 'sp-c-fill', 'pill-a', under],
    ['MATH204'],
  ]);
});

test('the sections that are not on the timetable have a number of their own, with what it means', async t => {
  const plan = everyKind();
  let rows = plan;
  const ui = await page(t, { generate: () => answer({ ...generated(rows), summary: summaryOf(rows) }) });
  const tile = ui.$('spKpiOffTile');
  const shown = () => [!tile.classList.contains('d-none'), ...['spKpiCourses', 'spKpiSections', 'spKpiOff'].map(ui.text)];
  const plans = async () => { ui.$('spGenerate').click(); await settle(); };
  await plans();
  assert.deepEqual(shown(), [true, '6', '11', '9']);
  const name = tile.querySelector('dt'), sign = name.querySelector('button.ux-info');
  const words = ui.$(sign.getAttribute('aria-describedby'));
  assert.ok(name.contains(words) && words.hidden, 'behind the sign, not beside it');
  assert.equal(name.firstChild.textContent, OFF);
  assert.equal(sign.getAttribute('aria-label'), say('Explanation', 'توضيح'));
  assert.match(words.textContent, say(/^Sections of projects, training and the courses numbered 101\. .*no timetable gives them a time\.$/,
    /^شعب المشاريع والتدريب والمقررات المنتهية بالرقم 101\. .*أي جدول وقتاً\.$/));
  rows = plan.filter(row => !row.off_timetable);
  await plans();
  assert.deepEqual(shown(), [false, '6', '11', '0'], 'nothing to say: no tile');
});

test('the summary has them after its total, which leaves them out', async t => {
  const plan = everyKind();
  const ui = await planned(t, { ...generated(plan), summary: summaryOf(plan) });
  const rows = [...ui.$('spDeptSummary').querySelectorAll('tbody tr')];
  const numbers = tr => ['sections', 'courses', 'students', 'total_credits'].map(col => cellsOf(tr)[col]);
  const word = (en, ar) => say(en, ar);
  assert.deepEqual(rows.map(tr => [tr.firstElementChild.textContent, ...(tr.children.length > 1 ? numbers(tr) : [])]), [
    [word('Our departments', 'أقسامنا')],
    ['AI', 7, 4, 120, 21],
    [word('Subtotal', 'المجموع الفرعي'), 7, 4, 120, 21],
    [word('Service departments (sections to request)', 'الأقسام الخدمية (شعب تُطلب منها)')],
    ['MATH', 4, 2, 60, 12],
    [word('Subtotal', 'المجموع الفرعي'), 4, 2, 60, 12],
    [word('Total', 'المجموع'), 11, 6, 180, 33],
    [OFF],
    ['AI', 8, 1, 30, 24],
    ['CHEM', 1, 1, 30, 3],
    [word('Total', 'المجموع'), 9, 2, 60, 27],
  ]);
  assert.equal(ui.$('spDeptSummary').querySelectorAll('table').length, 1, 'one table: its columns are in line');
});

test('each programme has its own in its own summary, and one row alone is its own total', async t => {
  const ai = [planRow('AI331'), planRow('AI492', { num_sections: 8, off_timetable: true })];
  const ds = [planRow('DS492', { num_sections: 2, off_timetable: true })];
  const pooled = [...ai, ...ds].map(row => ({ ...row, programs: [row.department] }));
  const ui = await planned(t, {
    ok: true, mode: 'multi', year: 1448, semester: 1, section: 'M', student_count: 3, no_section: 0,
    combined_plan: pooled, combined_summary: summaryOf(pooled),
    programs: [
      { program: 'AI', student_count: 2, plan: ai, summary: summaryOf(ai) },
      { program: 'DS', student_count: 1, plan: ds, summary: summaryOf(ds) },
    ],
  }, 'AI,DS');
  const of = root => [...root.querySelectorAll('tbody tr')].filter(tr => tr.children.length > 1)
    .map(tr => `${tr.firstElementChild.textContent} ${cellsOf(tr).sections}`);
  const total = say('Total', 'المجموع');
  const [aiBlock, dsBlock] = ui.window.document.querySelectorAll('#spMultiPrograms .sp-prog');
  assert.equal(ui.$('spTabDepartments').querySelector('.ux-tab-count').textContent, '2', 'AI and DS, whatever they open');
  assert.deepEqual(of(ui.$('spDeptSummary')), ['AI 1', `${total} 1`, 'AI 8', 'DS 2', `${total} 10`]);
  assert.deepEqual(of(aiBlock.querySelector('section')), ['AI 1', `${total} 1`, 'AI 8']);
  assert.deepEqual(of(dsBlock.querySelector('section')), [`${total} 0`, 'DS 2'], 'nothing of it is on a timetable');
  assert.ok(aiBlock.querySelector('summary').textContent.replace(/\s+/g, ' ').includes(say('1 course · 1 section', 'المقررات: 1 · الشعب: 1')));
});

/* ── In English a word agrees with its number, in Arabic the number follows it ── */

test('programme headings count in words, numbers and codes as LTR islands', async t => {
  const ui = await page(t, { program: 'AI,DS', generate: () => answer(multiPlan()) });
  ui.$('spGenerate').click();
  await settle();

  const headings = [...ui.window.document.querySelectorAll('#spMultiPrograms summary')];
  assert.deepEqual(headings.map(h => text(h.querySelector('.sp-prog-count'))), say(
    ['1 student · 2 courses · 8 sections', '2 students · 2 courses · 3 sections'],
    ['الطلاب: 1 · المقررات: 2 · الشعب: 8', 'الطلاب: 2 · المقررات: 2 · الشعب: 3'],
  ));
  const [ai] = headings;
  assert.equal(ai.querySelector('h2').firstElementChild.tagName, 'BDI');
  assert.deepEqual([...ai.querySelectorAll('.sp-prog-count bdi')].map(b => b.textContent), ['1', '2', '8']);
  const summaryNumbers = [...ui.window.document.querySelectorAll('#spDeptSummary td[data-col]')];
  assert.ok(summaryNumbers.length && summaryNumbers.every(td => td.firstElementChild?.tagName === 'BDI'));
  assert.ok([...ui.window.document.querySelectorAll('#spDeptSummary tr[data-dept] th')].every(th => th.firstElementChild?.tagName === 'BDI'));
});

for (const [n, en, ar] of [
  [1, '1 course', 'المقررات: 1'], [2, '2 courses', 'المقررات: 2'], [3, '3 courses', 'المقررات: 3'],
  [11, '11 courses', 'المقررات: 11'], [100, '100 courses', 'المقررات: 100'],
]) {
  test(`the course list counts ${n} as "${say(en, ar)}"`, async t => {
    const course = i => ({ course_code: `X${i}`, department: 'X', credit_hours: 3, is_external: false, default_max: 40,
      programme_max: null, programmes: ['AI'], programme_limits: {} });
    const ui = await page(t, { courses: () => answer({ ok: true, courses: Array.from({ length: n }, (_, i) => course(i)) }) });
    assert.equal(ui.text('spAdvCount'), say(en, ar));
  });
}


/* ── One announcement per outcome, from a region that is always there ── */

test('a successful Generate is announced once, by a status line that never leaves the page', async t => {
  const ui = await page(t);
  const status = ui.$('spStatus');
  assert.ok(!status.classList.contains('d-none'), 'in the page before its first message');
  const seen = new ui.window.MutationObserver(() => {});
  seen.observe(status, { attributes: true, attributeFilter: ['class'], attributeOldValue: true });

  ui.$('spGenerate').click();
  await settle();
  ui.$('spReset').click();   // clears the line
  await settle();
  assert.equal(ui.text('spStatus'), '');
  ui.$('spGenerate').click();
  await settle();

  const classes = [...seen.takeRecords().map(record => record.oldValue || ''), status.className];
  seen.disconnect();
  assert.deepEqual(classes.filter(value => value.split(/\s+/).includes('d-none')), [], 'never display:none');
  const done = say('Section plan generated successfully.', 'تم حساب خطة الشعب بنجاح.');
  assert.equal(ui.text('spStatus'), done);
  assert.equal(status.getAttribute('role'), 'status');
  assert.deepEqual(ui.toasts, [], 'not a toast as well');
  const saying = [...ui.window.document.querySelectorAll('[role="status"], [role="alert"], [aria-live]')]
    .filter(region => region.textContent.includes(done));
  assert.deepEqual(saying.map(region => region.id), ['spStatus']);
});

/* ── The summary's rows are named by their headers ── */

test('each summary row is named by a row header, the total too, and each program\'s summary by its own name', async t => {
  const data = multiPlan();
  const ui = await page(t, { program: 'AI,DS', generate: () => answer(data) });
  ui.$('spGenerate').click();
  await settle();
  const doc = ui.window.document;

  function rowHeaders(root, summary) {
    const rows = [...root.querySelectorAll('tbody tr[data-dept]')];
    assert.deepEqual(rows.map(tr => tr.dataset.dept).sort(), summary.departments.map(d => d.department).sort());
    for (const tr of rows) {
      const head = tr.firstElementChild;
      assert.equal(head.tagName, 'TH', tr.dataset.dept);
      assert.equal(head.getAttribute('scope'), 'row', tr.dataset.dept);
      assert.equal(head.textContent.trim(), tr.dataset.dept);
    }
    const total = root.querySelector('tr[data-sum-total]').firstElementChild;
    assert.equal(total.tagName, 'TH');
    assert.equal(total.getAttribute('scope'), 'row');
    assert.equal(total.textContent.trim(), say('Total', 'المجموع'));
  }

  rowHeaders(ui.$('spDeptSummary'), data.combined_summary);
  const blocks = [...doc.querySelectorAll('#spMultiPrograms .sp-prog')];
  assert.equal(blocks.length, data.programs.length);
  blocks.forEach((block, i) => {
    const prog = data.programs[i];
    const region = block.querySelector('section');
    assert.equal(region.getAttribute('aria-label'), say(`Departments of ${prog.program}`, `أقسام ${prog.program}`));
    rowHeaders(region, prog.summary);
  });
});

/* ── The second export: the students behind the plan ── */

test('Export Students sends the result on screen to the roster endpoint, and saves under the server\'s name', async t => {
  let disposition = 'attachment; filename="section_rosters_1448_1_AI_F.xlsx"';
  const ui = await page(t, {
    section: 'F',
    generate: body => answer(sectionPlan(body.section)),
    rosterFile: () => fileAnswer(disposition),
  });
  ui.$('spGenerate').click();
  await settle();

  ui.$('spSectionM').click();   // changed since: the result is still the women's
  ui.$('spDeptFilter').value = 'cs';
  ui.$('spExportRosters').click();
  await settle();
  disposition = '';             // no name from the server: one made the same way
  ui.$('spExportRosters').click();
  await settle();

  const sent = ui.requests.filter(r => r.url === ROSTERS);
  assert.deepEqual(sent.map(r => r.body.section), ['F', 'F']);
  assert.deepEqual(sent.map(r => r.body.dept_filter), ['CS', 'CS']);
  assert.deepEqual(sent.map(r => r.body.program), ['AI', 'AI']);
  assert.deepEqual(ui.downloads, ['section_rosters_1448_1_AI_F.xlsx', 'section_rosters_1448_1_F.xlsx']);
  assert.deepEqual(ui.requests.filter(r => r.url === EXPORT), []);   // never the plan endpoint
});

test('each export button asks only its own endpoint, and gets its own label back', async t => {
  const ui = await page(t, {
    generate: body => answer(sectionPlan(body.section)),
    exportFile: () => fileAnswer('attachment; filename="section_plan_1448_1_AI_M.xlsx"'),
    rosterFile: () => fileAnswer('attachment; filename="section_rosters_1448_1_AI_M.xlsx"'),
  });
  const labels = () => [ui.$('spExport').textContent, ui.$('spExportRosters').textContent];
  const idle = labels();
  ui.$('spGenerate').click();
  await settle();

  ui.$('spExport').click();
  await settle();
  ui.$('spExportRosters').click();
  await settle();

  assert.deepEqual(ui.requests.filter(r => r.url === EXPORT).length, 1);
  assert.deepEqual(ui.requests.filter(r => r.url === ROSTERS).length, 1);
  assert.deepEqual(ui.downloads, ['section_plan_1448_1_AI_M.xlsx', 'section_rosters_1448_1_AI_M.xlsx']);
  assert.deepEqual(labels(), idle);                       // each button says what it said
  assert.notEqual(idle[0], idle[1]);                      // and they are not the same words
  assert.equal(ui.$('spExport').disabled, false);
  assert.equal(ui.$('spExportRosters').disabled, false);
});

test('Export Students before a result asks nothing', async t => {
  const ui = await page(t, { rosterFile: () => fileAnswer('') });
  ui.$('spExportRosters').click();
  await settle();
  assert.deepEqual(ui.requests.filter(r => r.url === ROSTERS), []);
  assert.deepEqual(ui.downloads, []);
});

test('a refused roster export is reported and leaves the button usable', async t => {
  const ui = await page(t, {
    generate: body => answer(sectionPlan(body.section)),
    rosterFile: () => answer({ ok: false, code: 'export_failed', error: 'The file could not be made.' }, 500),
  });
  ui.$('spGenerate').click();
  await settle();
  ui.$('spExportRosters').click();
  await settle();

  assert.deepEqual(ui.downloads, []);
  assert.match(ui.text('spStatus'), /could not be made|لم/);
  assert.equal(ui.$('spExportRosters').disabled, false);
});
