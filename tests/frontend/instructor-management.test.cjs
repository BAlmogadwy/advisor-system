/* Instructor management (core/templates/core/instructor_management.html,
 * static/js/page-instructor-management.js): the page on the design system's
 * tabs, segmented radio and dialog; a status that is only a status; a
 * deactivation that asks first; a form whose Active box and errors work. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const { JSDOM } = require('jsdom');
const root = path.join(__dirname, '../..');
const read = file => fs.readFileSync(path.join(root, file), 'utf8');
const template = read('core/templates/core/instructor_management.html');
const tick = () => new Promise(resolve => setTimeout(resolve, 0));
const settle = async () => { for (let i = 0; i < 6; i++) await tick(); };

const INSTRUCTORS = [
  { id: 1, full_name: 'Dr Hala Omar', full_name_ar: 'د. هالة عمر', email: 'hala@example.edu', employee_no: 'E-1', department: 'CS', max_weekly_hours: 12, is_active: true },
  { id: 2, full_name: 'ابراهيم فتحي', full_name_ar: 'ابراهيم فتحي', email: '', employee_no: 'None', department: '', max_weekly_hours: null, is_active: true },
  { id: 3, full_name: 'Dr Old Name', full_name_ar: '', email: '', employee_no: '', department: '', max_weekly_hours: null, is_active: false },
];
const COURSES = [
  { course_code: 'CS101', course_name: 'INTRODUCTION TO COMPUTER SCIENCE II', programme_term: 1, credit_hours: 3, version: 'v-none', instructor: null },
  { course_code: "X'1", course_name: 'Already Mixed Case', programme_term: 2, credit_hours: 2, version: 'v-hala', instructor: { id: 1, full_name: 'Dr Hala Omar' } },
];
const SET_URL = '/ops/instructors/course-assignments/set/';

async function page(t, { arabic = false, access = {}, answer = () => undefined, visual } = {}) {
  const html = template.replace(/<script[\s\S]*?<\/script>/g, '')
    .replace(/{% if LANGUAGE_CODE == 'ar' %}([\s\S]*?){% else %}([\s\S]*?){% endif %}/g, arabic ? '$1' : '$2')
    .replace(/{%[\s\S]*?%}/g, '').replace(/{{[\s\S]*?}}/g, '');
  const may = `<script type="application/json" id="imAccess">${JSON.stringify(access)}</script>`;
  const dom = new JSDOM(`<!doctype html><html lang="${arabic ? 'ar' : 'en'}" dir="${arabic ? 'rtl' : 'ltr'}"><body><main>${html}</main>${may}</body></html>`,
    { runScripts: 'outside-only', url: 'http://localhost/instructor-management/' });
  t.after(() => dom.window.close());
  const w = dom.window, d = w.document, posts = [], gets = [], notices = [], confirms = [];
  w.visualViewport = visual;
  w.eval(read('static/js/shared-utils.js'));
  w.eval(read('static/js/shared-ux.js'));
  w.eval(read('static/js/ux-controls.js'));
  w.djCsrfToken = 'x';
  w.notify = Object.fromEntries(['success', 'error', 'warning', 'info'].map(type => [type, text => notices.push({ type, text })]));
  w.dlg = { confirm: async options => { confirms.push(options); return w.confirmAnswer ?? true; } };
  w.fetch = async (url, opts = {}) => {
    const method = (opts.method || 'GET').toUpperCase();
    if (method === 'POST') posts.push({ url, body: JSON.parse(opts.body || '{}') }); else gets.push(url);
    let body = await answer(url, opts);
    if (body === undefined) {
      if (url.startsWith('/ops/instructors/list/')) body = { ok: true, instructors: INSTRUCTORS };
      else if (url.startsWith('/ops/instructors/course-assignments/?')) body = { ok: true, courses: COURSES };
      else if (url.startsWith('/ops/instructors/load-report/')) body = { ok: true, rows: [], totals: null };
      else body = { ok: true, instructor: { id: 9 } };
    }
    return { ok: !body.httpError, status: body.httpError || 200, json: async () => body };
  };
  w.eval(read('static/js/name-question.js'));
  w.eval(read('static/js/page-instructor-management.js'));
  w.UXControls.wire();
  // The page wires itself on DOMContentLoaded: the document's own, once.
  if (d.readyState === 'loading') await new Promise(resolve => d.addEventListener('DOMContentLoaded', resolve, { once: true }));
  else d.dispatchEvent(new w.Event('DOMContentLoaded'));
  await settle();
  return { w, d, posts, gets, notices, confirms, $: id => d.getElementById(id) };
}

test('course names in capitals read in title case; Roman numerals, acronyms and mixed-case names stay', async t => {
  const h = await page(t);
  const name = h.w.imCourseName;
  assert.equal(name('INTRODUCTION TO COMPUTER SCIENCE II'), 'Introduction to Computer Science II');
  assert.equal(name('ISLAMIC STUDIES: BELIEF AND WORSHIP'), 'Islamic Studies: Belief and Worship');
  assert.equal(name('FUNDAMENTALS OF AI AND IOT'), 'Fundamentals of AI and IOT');
  assert.equal(name('THE ART OF DATA'), 'The Art of Data', 'a first joining word is capitalised');
  assert.equal(name('Already Mixed Case'), 'Already Mixed Case');
  assert.equal(name('مقدمة في الحوسبة'), 'مقدمة في الحوسبة');
});

test('the page count is the active instructors, read once whichever tab is open', async t => {
  const h = await page(t);
  assert.equal(h.$('imInstructorCount').textContent, '2 active instructors');
  assert.equal(h.gets.filter(url => url.startsWith('/ops/instructors/list/')).length, 1);
  assert.ok(h.gets.includes('/ops/instructors/list/?include_inactive=1'), 'every instructor is read; the page filters');
  const ar = await page(t, { arabic: true });
  assert.equal(ar.$('imInstructorCount').textContent, 'عضوان نشطان');
});

test('the tabs are the global tabs: one pane shows, the roster is read once and Refresh reads it again', async t => {
  const h = await page(t);
  assert.deepEqual([...h.d.querySelectorAll('.im-pane')].map(p => p.hidden), [false, true, true]);
  h.$('imTabBtnRoster').click();
  await settle();
  assert.deepEqual([...h.d.querySelectorAll('.im-pane')].map(p => p.hidden), [true, false, true]);
  assert.equal(h.$('imTabBtnRoster').getAttribute('aria-selected'), 'true');
  assert.equal(h.gets.filter(url => url.startsWith('/ops/instructors/list/')).length, 1, 'no second read for the tab');
  h.$('imRefresh').click();
  await settle();
  assert.equal(h.gets.filter(url => url.startsWith('/ops/instructors/list/')).length, 2);
});

test('the roster: the second name only when it differs, empty fields as a dash, a status that is not a button', async t => {
  const h = await page(t);
  h.$('imTabBtnRoster').click();
  await settle();
  const rows = [...h.d.querySelectorAll('#imInstructorTable tbody tr')];
  assert.equal(rows.length, 2, 'inactive hidden by default');
  assert.equal(rows[0].querySelector('.im-name-other')?.textContent, 'د. هالة عمر');
  assert.equal(rows[1].querySelector('.im-name-other'), null, 'the same name is not repeated');
  assert.equal(rows[1].cells[3].textContent.trim(), '—', 'a stored "None" is no value');
  assert.equal(rows[0].querySelector('.pill-status').tagName, 'SPAN');
  assert.equal(rows[0].querySelector('button.pill-status'), null);
  assert.deepEqual([...rows[0].querySelectorAll('.im-row-actions button')].map(b => b.textContent.trim()), ['Edit', 'Times', 'Deactivate']);
  h.$('imIncludeInactive').checked = true;
  h.$('imIncludeInactive').dispatchEvent(new h.w.Event('change'));
  assert.equal(h.d.querySelectorAll('#imInstructorTable tbody tr').length, 3, 'inactive shown without another read');
  h.$('imInstructorSearch').value = 'hala';
  h.$('imInstructorSearch').dispatchEvent(new h.w.Event('input'));
  assert.equal(h.d.querySelectorAll('#imInstructorTable tbody tr').length, 1);
});

test('deactivating asks first and sends nothing when declined; activating does not ask', async t => {
  const h = await page(t);
  h.$('imTabBtnRoster').click();
  await settle();
  h.w.confirmAnswer = false;
  h.d.querySelector('[data-im-active="1"]').click();
  await settle();
  assert.equal(h.confirms.length, 1);
  assert.match(h.confirms[0].body, /Dr Hala Omar will no longer appear when assigning courses/);
  assert.equal(h.posts.length, 0, 'declined: nothing sent');
  h.w.confirmAnswer = true;
  h.d.querySelector('[data-im-active="1"]').click();
  await settle();
  assert.deepEqual(h.posts.at(-1), { url: '/ops/instructors/set-active/', body: { id: 1, is_active: false } });
  h.$('imIncludeInactive').checked = true;
  h.$('imIncludeInactive').dispatchEvent(new h.w.Event('change'));
  h.d.querySelector('[data-im-active="3"]').click();
  await settle();
  assert.equal(h.confirms.length, 2, 'activating asks nothing');
  assert.deepEqual(h.posts.at(-1).body, { id: 3, is_active: true });
});

test('the form is the design system dialog: errors inside it, the Active box sent, focus back on Add', async t => {
  let refuse = false;
  const h = await page(t, { answer: url => (url === '/ops/instructors/create/' && refuse ? { ok: false, error: { message: 'An instructor with this name or email already exists' } } : undefined) });
  h.$('imTabBtnRoster').click();
  await settle();
  h.$('imCreateInstructor').focus();
  h.$('imCreateInstructor').click();
  await settle();
  const dialog = h.$('imInstructorDialog');
  assert.equal(h.w.UXControls.dialog.isOpen(dialog), true);
  // No name: said in the dialog, nothing sent, no toast.
  h.$('imInstructorForm').requestSubmit(h.$('imInstructorSave'));
  await settle();
  assert.equal(h.$('imInstructorError').hidden, false);
  assert.equal(h.$('imInstructorError').textContent, 'Name is required');
  assert.equal(h.$('imInstructorName').getAttribute('aria-invalid'), 'true');
  assert.deepEqual([h.posts.length, h.notices.length], [0, 0]);
  // A refusal from the server: still inside the dialog.
  h.$('imInstructorName').value = 'Dr New';
  h.$('imInstructorActive').checked = false;
  refuse = true;
  h.$('imInstructorForm').requestSubmit(h.$('imInstructorSave'));
  await settle();
  assert.equal(h.$('imInstructorError').textContent, 'An instructor with this name or email already exists');
  assert.equal(h.notices.length, 0, 'no toast behind the dialog');
  assert.equal(h.w.UXControls.dialog.isOpen(dialog), true);
  // Saved: the Active box is sent; the dialog closes and Add has the keyboard.
  refuse = false;
  h.$('imInstructorForm').requestSubmit(h.$('imInstructorSave'));
  await settle();
  const sent = h.posts.at(-1);
  assert.equal(sent.url, '/ops/instructors/create/');
  assert.equal(sent.body.is_active, false);
  assert.equal(sent.body.full_name, 'Dr New');
  assert.equal(h.w.UXControls.dialog.isOpen(dialog), false);
  assert.equal(h.d.activeElement, h.$('imCreateInstructor'));
  assert.deepEqual(h.notices.map(n => n.type), ['success']);
});

test('assignments: the section is a radio group; codes travel escaped in data attributes; names in title case', async t => {
  const h = await page(t);
  h.$('caProgram').value = 'AI';
  h.$('caProgram').dispatchEvent(new h.w.Event('change'));
  await settle();
  assert.ok(h.gets.includes('/ops/instructors/course-assignments/?program=AI&section=M'));
  const female = h.d.querySelector('#caSection [data-sec="F"]');
  female.click();
  await settle();
  assert.ok(h.gets.includes('/ops/instructors/course-assignments/?program=AI&section=F'));
  assert.deepEqual([...h.d.querySelectorAll('#caSection [data-sec]')].map(b => [b.getAttribute('aria-checked'), b.tabIndex]), [['false', -1], ['true', 0]]);
  const rows = [...h.d.querySelectorAll('#caTable tbody tr[data-course]')];
  assert.equal(rows[0].cells[3].textContent, 'Introduction to Computer Science II');
  // A code with a quote stays data: no inline script, and it reaches the actions as written.
  assert.equal(h.d.querySelector('#caTable [onclick]'), null);
  assert.equal(rows[1].dataset.course, "X'1");
  rows[1].querySelector('[data-ca-clear]').click();
  await settle();
  assert.deepEqual(h.posts.at(-1), { url: SET_URL, body: { section: 'F', lists: [{ program: 'AI', course_code: "X'1", seen: 'v-hala', instructors: [] }] } });
  // The search also finds a course by its instructor.
  h.$('caSearch').value = 'hala';
  h.$('caSearch').dispatchEvent(new h.w.Event('input'));
  assert.deepEqual([...h.d.querySelectorAll('#caTable tbody tr[data-course]')].map(r => r.style.display), ['none', '']);
});

test('the load report: a summary, the highest load first, and no badge where no limit is set', async t => {
  const rows = [
    { full_name: 'Light', programs: ['AI'], course_count: 1, distinct_courses: 1, total_credit_hours: 3, load_status: 'na' },
    { full_name: 'Heavy', programs: ['CS'], course_count: 6, distinct_courses: 5, total_credit_hours: 21, load_status: 'over' },
    { full_name: 'None yet', programs: [], course_count: 0, distinct_courses: 0, total_credit_hours: 0, load_status: 'na' },
  ];
  const h = await page(t, { answer: url => (url.startsWith('/ops/instructors/load-report/') ? { ok: true, rows, totals: { course_count: 7, total_credit_hours: 24 } } : undefined) });
  h.$('imTabBtnReport').click();
  await settle();
  const names = [...h.d.querySelectorAll('.im-report-table tbody tr:not(.im-report-totals) strong')].map(e => e.textContent);
  assert.deepEqual(names, ['Heavy', 'Light', 'None yet']);
  const stats = Object.fromEntries([...h.d.querySelectorAll('.im-report-summary .ux-stat')].map(s => [s.querySelector('dt').textContent, s.querySelector('dd').textContent]));
  assert.deepEqual(stats, { 'With a load': '2', 'Courses assigned': '7', 'Credit Hours': '24', 'Over the limit': '1', 'No weekly limit': '2' });
  assert.equal(h.d.querySelector('.im-report-summary .ux-stat[data-tone="warning"] dt').textContent, 'Over the limit');
  const light = [...h.d.querySelectorAll('.im-report-table tbody tr')].find(r => r.textContent.includes('Light'));
  assert.equal(light.querySelector('.pill-status'), null);
  assert.equal(light.cells[6].textContent.trim(), 'No weekly limit');
});

// On a phone the heads of the columns are gone: each cell of a card says itself what it is.
const said = table => [...table.tBodies[0].rows[0].cells].map(td => (td.classList.contains('mc-hide') ? '-' : td.dataset.label || ''));

test('a row is a card on a phone: its facts carry the words of their column, what speaks for itself does not', async t => {
  const rows = [{ full_name: 'Light', programs: ['AI', 'CS'], course_count: 1, distinct_courses: 1, total_credit_hours: 3, load_status: 'na' }];
  const answer = url => (url.startsWith('/ops/instructors/load-report/') ? { ok: true, rows, totals: null } : undefined);
  const h = await page(t, { answer });
  h.$('caProgram').value = 'CS';
  h.$('caProgram').dispatchEvent(new h.w.Event('change'));
  h.$('imTabBtnRoster').click();
  h.$('imTabBtnReport').click();
  await settle();
  assert.deepEqual(said(h.$('caTable')), ['', '-', '', '', 'Term', 'Credit hours', '']);
  assert.deepEqual(said(h.$('imInstructorTable')), ['', 'Department', 'Email', 'Employee no', 'Weekly limit', 'Teaching times', 'Status', '']);
  assert.deepEqual(said(h.$('imReportTable')), ['', 'Department', 'Programmes', 'Courses', 'Distinct', 'Credit Hours', 'Load Status']);
  assert.equal(h.$('caSelectAll').closest('label').hidden, false);
  assert.equal(h.$('caSelectAll').labels[0].textContent, 'Select every course shown');
});

test('who may only look has no box for all the courses, and reads whose names stand on a card', async t => {
  const h = await page(t, { access: { can_assign: false } });
  h.$('caProgram').value = 'CS';
  h.$('caProgram').dispatchEvent(new h.w.Event('change'));
  await settle();
  assert.equal(h.$('caSelectAll').closest('label').hidden, true);
  assert.equal(said(h.$('caTable'))[6], 'Instructor');
  assert.equal(h.d.querySelector('#caTable tbody input[type="checkbox"]').disabled, true);
});

test('the page begins with the side of the roles, and has the sides of the programme that is chosen', async t => {
  const sides = { CS: ['F'], CS2: ['F'] };
  const h = await page(t, { access: { sides } });
  const shown = () => [...h.d.querySelectorAll('#caSection [data-sec]')].map(btn => [btn.getAttribute('aria-checked'), btn.disabled, btn.tabIndex].join());
  const choose = async program => { h.$('caProgram').value = program; h.$('caProgram').dispatchEvent(new h.w.Event('change')); await settle(); };
  const women = ['false,true,-1', 'true,false,0'];
  const asked = () => h.gets.filter(url => url.includes('course-assignments')).map(url => url.split('?')[1]);
  assert.deepEqual(shown(), women);
  await choose('CS');
  assert.deepEqual([shown(), asked()], [women, ['program=CS&section=F']]);
  h.$('caSection').dispatchEvent(new h.w.KeyboardEvent('keydown', { key: 'ArrowLeft', bubbles: true }));
  await settle();
  assert.deepEqual([shown(), asked().length], [women, 1], 'there is no other side to go to');

  // The women of one programme and the men of another: each time the side there is.
  const both = await page(t, { access: { sides: { CS: ['F'], CS2: ['M'] } } });
  assert.deepEqual([...both.d.querySelectorAll('#caSection [data-sec]:disabled')], [], 'none is chosen yet');
  for (const [program, side] of [['CS', 'F'], ['CS2', 'M'], ['CS', 'F']]) {
    both.$('caProgram').value = program;
    both.$('caProgram').dispatchEvent(new both.w.Event('change'));
    await settle();
    assert.ok(both.gets.at(-1).endsWith(`program=${program}&section=${side}`), both.gets.at(-1));
    assert.equal(both.d.querySelector('#caSection [aria-checked="true"]').dataset.sec, side);
    assert.equal(both.d.querySelector('#caSection :disabled').dataset.sec, side === 'F' ? 'M' : 'F');
  }
  // With none chosen any more nothing of the last one is left: not its side, nor what was ticked in it.
  const bar = () => !both.$('caBulkbar').classList.contains('d-none');
  both.d.querySelector('#caTable tbody input[type="checkbox"]').click();
  assert.ok(bar());
  const reads = both.gets.length;
  both.$('caProgram').value = '';
  both.$('caProgram').dispatchEvent(new both.w.Event('change'));
  await settle();
  assert.deepEqual([bar(), both.gets.length, both.$('caTable').tBodies[0].rows.length], [false, reads, 1]);
  for (const side of ['M', 'F', 'M']) {
    both.d.querySelector(`#caSection [data-sec="${side}"]`).click();
    assert.equal(both.d.querySelector('#caSection [aria-checked="true"]').dataset.sec, side);
  }
});

test('the table is of the programme and the side that are chosen now, in whatever order the answers come', async t => {
  const waiting = [];
  const h = await page(t, { answer: url => (url.startsWith('/ops/instructors/course-assignments/?')
    ? new Promise(resolve => waiting.push({ asked: url.split('?')[1], resolve })) : undefined) });
  const choose = program => { h.$('caProgram').value = program; h.$('caProgram').dispatchEvent(new h.w.Event('change')); };
  const press = side => h.d.querySelector(`#caSection [data-sec="${side}"]`).click();
  const come = async (...order) => {
    for (const at of order) { waiting[at].resolve({ ok: true, courses: [{ ...COURSES[0], course_code: waiting[at].asked }] }); await settle(); }
  };
  const shown = () => [...h.d.querySelectorAll('#caTable tbody tr')].filter(row => row.cells.length > 1).map(row => row.cells[2].textContent.trim());
  press('F');
  assert.deepEqual([h.d.querySelector('#caSection [aria-checked="true"]').dataset.sec, waiting.length], ['F', 0], 'before there is a programme');
  choose('CS');
  press('M');
  await come(1, 0);
  assert.deepEqual(shown(), ['program=CS&section=M']);
  choose('CS2');
  choose('CS');
  await come(3, 2);
  assert.deepEqual(shown(), ['program=CS&section=M']);
  // Nor does one that fails, and nobody is told of it.
  press('F');
  press('M');
  await come(5);
  waiting[4].resolve({ ok: false, httpError: 500, error: { message: 'Boom' } });
  await settle();
  assert.deepEqual([shown(), h.notices], [['program=CS&section=M'], []]);
  press('F');
  choose('');
  await come(6);
  assert.deepEqual(shown(), [], 'no programme is chosen any more');
});

test('a name with quotes stays text: nothing it holds becomes an attribute', async t => {
  const evil = 'Ali " autofocus onfocus="alert(1)';
  const h = await page(t, { answer: url => (url.startsWith('/ops/instructors/list/')
    ? { ok: true, instructors: [{ id: 7, full_name: evil, full_name_ar: '', is_active: true }] }
    : url.startsWith('/ops/instructors/course-assignments/?')
      ? { ok: true, courses: [{ course_code: 'C"1', course_name: 'X', instructor: { id: 7, full_name: evil } }] }
      : undefined) });
  h.$('imTabBtnRoster').click();
  await h.w.Promise.resolve();
  await new Promise(r => setTimeout(r, 20));
  const edit = h.d.querySelector('[data-im-edit="7"]');
  assert.equal(edit.hasAttribute('onfocus'), false);
  assert.equal(edit.hasAttribute('autofocus'), false);
  assert.equal(edit.getAttribute('aria-label'), `Edit — ${evil}`);
  h.$('imTabBtnAssignments').click();
  h.$('caProgram').value = 'AI';
  h.$('caProgram').dispatchEvent(new h.w.Event('change'));
  await new Promise(r => setTimeout(r, 20));
  const chip = h.d.querySelector('.ca-teacher-name');
  assert.equal(chip.textContent, evil);
  assert.equal(chip.hasAttribute('onfocus'), false);
  assert.equal(h.d.querySelector('.ca-limit-input').getAttribute('aria-label'), `Max sections — ${evil} — C"1`);
  assert.equal(h.d.querySelector('[data-ca-assign]').dataset.caAssign, 'C"1');
  assert.equal(h.d.querySelectorAll('[onfocus], [autofocus]').length, 0);
});

test('Add opens once and reads the advisors once; an Edit save gives the keyboard to that row', async t => {
  const h = await page(t);
  h.$('imTabBtnRoster').click();
  await new Promise(r => setTimeout(r, 20));
  h.$('imCreateInstructor').click();
  await new Promise(r => setTimeout(r, 20));
  assert.equal(h.gets.filter(url => url.startsWith('/ops/instructors/advisors/')).length, 1);
  h.w.UXControls.dialog.close(h.$('imInstructorDialog'));
  h.d.querySelector('[data-im-edit="1"]').focus();
  h.d.querySelector('[data-im-edit="1"]').click();
  await new Promise(r => setTimeout(r, 20));
  h.$('imInstructorDepartment').value = 'AI';
  h.$('imInstructorForm').requestSubmit(h.$('imInstructorSave'));
  for (let i = 0; i < 8; i++) await new Promise(r => setTimeout(r, 5));
  assert.equal(h.posts.at(-1).url, '/ops/instructors/update/');
  const edit = h.d.querySelector('[data-im-edit="1"]');
  assert.ok(edit && edit.isConnected);
  assert.equal(h.d.activeElement, edit, 'the new Edit of the saved row');
});

test('the weekly limit: a whole number from 1 to 40 is sent, a blank is no limit, anything else is refused in the form', async t => {
  const h = await page(t);
  h.$('imTabBtnRoster').click();
  await settle();
  h.d.querySelector('[data-im-edit="1"]').click();
  await settle();
  const hours = h.$('imInstructorMaxHours');
  assert.equal(hours.value, '12');
  const save = async () => { h.$('imInstructorForm').requestSubmit(h.$('imInstructorSave')); await settle(); };
  const refused = () => {
    assert.match(h.$('imInstructorError').textContent, /whole number from 1 to 40/);
    assert.equal(hours.getAttribute('aria-invalid'), 'true');
    assert.equal(h.posts.length, 0);
  };
  for (const bad of ['0', '41', '12.5', '-3']) {
    hours.value = bad;
    await save();
    refused();
  }
  // Letters: the browser gives '' and says so; the saved limit is not cleared.
  hours.value = '';
  Object.defineProperty(hours, 'validity', { configurable: true, value: { badInput: true } });
  await save();
  refused();
  delete hours.validity;
  hours.value = '16';
  await save();
  assert.equal(h.posts.at(-1).body.max_weekly_hours, 16);
  h.d.querySelector('[data-im-edit="1"]').click();
  await settle();
  assert.equal(hours.hasAttribute('aria-invalid'), false);
  hours.value = '';
  await save();
  assert.equal(h.posts.at(-1).body.max_weekly_hours, null);
});

test('a refusal is said in the server’s words; legacy "None" never returns to the form', async t => {
  const h = await page(t, { answer: url => (url === '/ops/instructors/update/'
    ? { httpError: 409, ok: false, error: { message: 'Another instructor already has this name or email' } } : undefined) });
  h.$('imTabBtnRoster').click();
  await new Promise(r => setTimeout(r, 20));
  h.d.querySelector('[data-im-edit="2"]').click();
  await new Promise(r => setTimeout(r, 20));
  assert.equal(h.$('imInstructorEmployeeNo').value, '', 'a stored "None" is not put back');
  h.$('imInstructorForm').requestSubmit(h.$('imInstructorSave'));
  for (let i = 0; i < 8; i++) await new Promise(r => setTimeout(r, 5));
  assert.equal(h.$('imInstructorError').textContent, 'Another instructor already has this name or email');
});

test('a name somebody has is asked about in the form; the answer goes with the next save, and a new name forgets it', async t => {
  const person = { id: 9, name: 'Sam Lee', teaches: false, advises: true, signs_in: true, sides: ['M'], programmes: ['CS'], same_allowed: true };
  let asked = 0;
  const h = await page(t, { answer: url => (url === '/ops/instructors/create/' && asked++ === 0 ? {
    httpError: 409, ok: false,
    error: { code: 'NAME_QUESTION', message: 'Say who it is', details: { question: { key: 'sam lee', name: 'Sam Lee', why: 'department', people: [person] } } },
  } : undefined) });
  const save = async () => {
    h.$('imInstructorForm').requestSubmit(h.$('imInstructorSave'));
    for (let i = 0; i < 8; i++) await new Promise(r => setTimeout(r, 5));
  };
  h.$('imTabBtnRoster').click();
  await settle();
  h.$('imCreateInstructor').click();
  await settle();
  h.$('imInstructorName').value = 'Sam Lee';
  await save();
  assert.equal(h.$('imInstructorError').textContent, 'Say who it is');
  const choice = h.d.querySelector('#imNameQuestion .nq-answer');
  assert.deepEqual([...choice.options].map(one => [one.value, one.textContent]), [
    ['', 'Choose'],
    ['9', 'The same person: Sam Lee (advises men · CS · has an account)'],
    ['another', 'Another person with the same name'],
  ]);
  assert.equal(h.d.activeElement, choice);
  choice.value = '9';
  h.$('imInstructorName').value = 'Sam Leo';
  h.$('imInstructorName').dispatchEvent(new h.w.Event('input', { bubbles: true }));
  assert.equal(h.$('imNameQuestion').hidden, true, 'another name, another question');
  await save();
  assert.equal(h.posts.at(-1).body.person, '', 'the answer was about the name before');
});

test('badges use the design system tones; a name for several courses is never the first of several that match', async t => {
  const h = await page(t);
  h.$('imTabBtnRoster').click();
  await new Promise(r => setTimeout(r, 20));
  assert.ok(h.d.querySelector('#imInstructorTable .pill-status').classList.contains('pill-g'));
  h.$('imTabBtnAssignments').click();
  h.$('caProgram').value = 'AI';
  h.$('caProgram').dispatchEvent(new h.w.Event('change'));
  await new Promise(r => setTimeout(r, 20));
  const box = h.d.querySelector('[data-ca-course="CS101"]');
  box.checked = true;
  box.dispatchEvent(new h.w.Event('change', { bubbles: true }));
  const before = h.posts.length;
  // Both active instructors' names contain the letter ا.
  h.$('caBulkTypeahead').value = 'ا';
  h.$('caBulkAssign').click();
  await new Promise(r => setTimeout(r, 20));
  assert.equal(h.posts.length, before, 'several match: nothing assigned');
  assert.match(h.notices.at(-1).text, /instructors match; type the full name/);
  h.$('caBulkTypeahead').value = 'dr hala omar';
  h.$('caBulkAssign').click();
  await new Promise(r => setTimeout(r, 20));
  assert.deepEqual(h.posts.at(-1), { url: SET_URL, body: { section: 'M', lists: [
    { program: 'AI', course_code: 'CS101', seen: 'v-none', instructors: [{ id: 1, max_sections: null }] },
  ] } });
  // Another programme: the ticks do not carry over.
  await new Promise(r => setTimeout(r, 20));
  const again = h.d.querySelector('[data-ca-course="CS101"]');
  again.checked = true;
  again.dispatchEvent(new h.w.Event('change', { bubbles: true }));
  assert.equal(h.$('caBulkbar').classList.contains('d-none'), false);
  h.$('caProgram').value = 'CS';
  h.$('caProgram').dispatchEvent(new h.w.Event('change'));
  await new Promise(r => setTimeout(r, 20));
  assert.equal(h.$('caBulkbar').classList.contains('d-none'), true);
});

// Tick these courses, type the name, press "Assign to N courses".
async function nameForSeveral(h, codes, name) {
  for (const code of codes) {
    const box = [...h.d.querySelectorAll('[data-ca-course]')].find(one => one.dataset.caCourse === code);
    box.checked = true;
    box.dispatchEvent(new h.w.Event('change', { bubbles: true }));
  }
  h.$('caBulkTypeahead').value = name;
  h.$('caBulkAssign').click();
  await settle();
}
const SEVERAL = [
  ...COURSES,
  { course_code: 'CS301', course_name: 'Databases', programme_term: 3, credit_hours: 3, version: 'v-two',
    instructor: { id: 3, full_name: 'Dr Old Name', max_sections: 2 }, co_instructors: [{ id: 1, full_name: 'Dr Hala Omar', max_sections: null }] },
];
const coursesOf = (h, program) => {
  h.$('caProgram').value = program;
  h.$('caProgram').dispatchEvent(new h.w.Event('change'));
  return settle();
};

test('a name for several courses joins those who teach them already, all in one save', async t => {
  const h = await page(t, { answer: url => (url.startsWith('/ops/instructors/course-assignments/?') ? { ok: true, courses: SEVERAL } : undefined) });
  await coursesOf(h, 'AI');
  await nameForSeveral(h, ['CS101', "X'1", 'CS301'], 'ابراهيم فتحي');
  assert.equal(h.posts.length, 1, 'all of them or none');
  assert.deepEqual(h.posts[0].body, { section: 'M', lists: [
    { program: 'AI', course_code: 'CS101', seen: 'v-none', instructors: [{ id: 2, max_sections: null }] },
    { program: 'AI', course_code: "X'1", seen: 'v-hala', instructors: [{ id: 1, max_sections: null }, { id: 2, max_sections: null }] },
    { program: 'AI', course_code: 'CS301', seen: 'v-two', instructors: [{ id: 3, max_sections: 2 }, { id: 1, max_sections: null }, { id: 2, max_sections: null }] },
  ] });
  assert.equal(h.notices.at(-1).text, 'Bulk assignment completed: 3 assigned');
  assert.equal(h.$('caBulkbar').classList.contains('d-none'), true, 'the ticks are gone');
});

test('a name for several courses leaves alone those the instructor teaches already', async t => {
  const h = await page(t, { answer: url => (url.startsWith('/ops/instructors/course-assignments/?') ? { ok: true, courses: SEVERAL } : undefined) });
  await coursesOf(h, 'AI');
  await nameForSeveral(h, ['CS101', 'CS301'], 'Dr Hala Omar');
  assert.deepEqual(h.posts.at(-1).body.lists.map(one => one.course_code), ['CS101']);
  assert.equal(h.notices.at(-1).text, 'Bulk assignment completed: 1 assigned');
  await nameForSeveral(h, ['CS301'], 'Dr Hala Omar');
  assert.equal(h.posts.length, 1, 'nothing to save');
  assert.deepEqual(h.notices.at(-1), { type: 'warning', text: 'This instructor already teaches these courses' });
});

test('a name for several courses is refused as a whole when one list was changed by somebody else', async t => {
  const h = await page(t, { answer: url => {
    if (url === SET_URL) return { httpError: 409, ok: false, error: { code: 'STALE', message: 'Changed meanwhile.', details: { lists: [] } } };
    return undefined;
  } });
  await coursesOf(h, 'AI');
  const reads = () => h.gets.filter(url => url.startsWith('/ops/instructors/course-assignments/?')).length;
  const before = reads();
  await nameForSeveral(h, ['CS101'], 'Dr Hala Omar');
  assert.deepEqual(h.notices.at(-1), { type: 'error', text: 'Changed meanwhile.' });
  assert.equal(reads(), before + 1, 'the lists are read again');
  assert.equal(h.d.querySelector('[data-ca-course="CS101"]').checked, true, 'the ticks stay, for another try');
  assert.equal(h.$('caBulkTypeahead').value, 'Dr Hala Omar');
});

// ── Per-teacher section limits (the course row lists every teacher) ──
const TWO_TEACHERS = [{
  course_code: 'CS112', course_name: 'Programming', programme_term: 2, credit_hours: 3, version: 'v-1',
  instructor: { id: 1, full_name: 'Dr Hala Omar', role: 'primary', max_sections: 2 },
  co_instructors: [{ id: 2, full_name: 'ابراهيم فتحي', role: 'co', max_sections: null }],
}];

async function limitsPage(t, courses = TWO_TEACHERS) {
  const h = await page(t, { answer: url => (url.startsWith('/ops/instructors/course-assignments/?') ? { ok: true, courses } : undefined) });
  h.$('caProgram').value = 'CS';
  h.$('caProgram').dispatchEvent(new h.w.Event('change'));
  await settle();
  return h;
}
const lastSet = h => h.posts.filter(p => p.url === SET_URL).at(-1);
// The teachers of the one list in a save.
const teachersIn = post => {
  assert.equal(post.body.lists.length, 1);
  return post.body.lists[0].instructors;
};

test('a course row shows every teacher with their limit, labelled by name and course', async t => {
  const h = await limitsPage(t);
  const teachers = [...h.d.querySelectorAll('#caTable .ca-teacher')];
  assert.equal(teachers.length, 2);
  assert.deepEqual(teachers.map(x => x.querySelector('.ca-teacher-name').textContent), ['Dr Hala Omar', 'ابراهيم فتحي']);
  assert.deepEqual(teachers.map(x => x.querySelector('.ca-limit-input').value), ['2', '']);
  assert.equal(teachers[0].querySelector('.ca-limit-input').getAttribute('aria-label'), 'Max sections — Dr Hala Omar — CS112');
  assert.equal(teachers[1].querySelector('.ca-limit-input').placeholder, 'Default');
  const help = h.$('caLimitsHelp');
  assert.ok(help, 'the help line exists');
  for (const x of teachers) assert.equal(x.querySelector('.ca-limit-input').getAttribute('aria-describedby'), 'caLimitsHelp');
  assert.equal(h.d.querySelectorAll('#caTable [data-ca-remove]').length, 2, 'with several teachers each has its own remove');
  assert.equal(h.d.querySelector('#caTable [data-ca-assign]').textContent.trim(), '+ Add instructor');
});

test('adding a teacher posts the whole list, appended, keeping the limits', async t => {
  const h = await limitsPage(t);
  h.d.querySelector('#caTable [data-ca-assign]').click();
  const search = h.$('caPopSearch');
  search.value = 'old';
  search.dispatchEvent(new h.w.Event('input'));
  await new Promise(r => setTimeout(r, 400));
  const option = [...h.d.querySelectorAll('#caPopResults .ca-pop-opt')].find(o => o.dataset.id === '3');
  option.click();
  await settle();
  assert.deepEqual(lastSet(h).body, { section: 'M', lists: [{
    program: 'CS', course_code: 'CS112', seen: 'v-1',
    instructors: [{ id: 1, max_sections: 2 }, { id: 2, max_sections: null }, { id: 3, max_sections: null }],
  }] });
});

test('picking a teacher who is already linked adds nothing', async t => {
  const h = await limitsPage(t);
  h.d.querySelector('#caTable [data-ca-assign]').click();
  h.$('caPopSearch').value = 'hala';
  h.$('caPopSearch').dispatchEvent(new h.w.Event('input'));
  await new Promise(r => setTimeout(r, 400));
  [...h.d.querySelectorAll('#caPopResults .ca-pop-opt')].find(o => o.dataset.id === '1').click();
  await settle();
  assert.equal(lastSet(h), undefined);
});

test('editing a limit posts the list with that number; clearing it posts null', async t => {
  const h = await limitsPage(t);
  const second = h.d.querySelectorAll('#caTable .ca-limit-input')[1];
  second.value = '3';
  second.dispatchEvent(new h.w.Event('change', { bubbles: true }));
  await settle();
  assert.deepEqual(teachersIn(lastSet(h)), [{ id: 1, max_sections: 2 }, { id: 2, max_sections: 3 }]);
  const first = h.d.querySelectorAll('#caTable .ca-limit-input')[0];
  first.value = '';
  first.dispatchEvent(new h.w.Event('change', { bubbles: true }));
  await settle();
  assert.deepEqual(teachersIn(lastSet(h)), [{ id: 1, max_sections: null }, { id: 2, max_sections: null }]);
});

test('a limit that is not a whole number from 1 to 99 is refused in the page and nothing is sent', async t => {
  const h = await limitsPage(t);
  for (const bad of ['0', '100', '-1', '2.5']) {
    const input = h.d.querySelectorAll('#caTable .ca-limit-input')[1];
    input.value = bad;
    input.dispatchEvent(new h.w.Event('change', { bubbles: true }));
    await settle();
  }
  assert.equal(lastSet(h), undefined);
  assert.equal(h.notices.filter(n => n.type === 'error').length, 4);
  assert.equal(h.d.querySelectorAll('#caTable .ca-limit-input')[1].value, '', 'the field shows what is stored again');
});

test('text a number box cannot read ("2e") is a mistake: the saved limit is kept and nothing is sent', async t => {
  const h = await limitsPage(t);
  const first = h.d.querySelectorAll('#caTable .ca-limit-input')[0];
  // A browser reports '' as the value of a number box holding unreadable text.
  first.value = '';
  Object.defineProperty(first, 'validity', { value: { badInput: true } });
  first.dispatchEvent(new h.w.Event('change', { bubbles: true }));
  await settle();
  assert.equal(lastSet(h), undefined, 'the limit of 2 is not cleared');
  assert.equal(h.notices.filter(n => n.type === 'error').length, 1);
  assert.equal(h.d.querySelectorAll('#caTable .ca-limit-input')[0].value, '2', 'the field shows what is stored again');
});

test('removing the primary posts the rest in order, so the next becomes primary', async t => {
  const three = [{ ...TWO_TEACHERS[0], co_instructors: [
    { id: 2, full_name: 'ابراهيم فتحي', max_sections: 3 }, { id: 3, full_name: 'Dr Old Name', max_sections: null }] }];
  const h = await limitsPage(t, three);
  h.d.querySelector('#caTable [data-ca-remove="1"]').click();
  await settle();
  assert.deepEqual(teachersIn(lastSet(h)), [{ id: 2, max_sections: 3 }, { id: 3, max_sections: null }]);
});

test('Remove all clears the course; a single teacher’s × does too', async t => {
  const h = await limitsPage(t);
  h.d.querySelector('#caTable [data-ca-clear]').click();
  await settle();
  assert.deepEqual(teachersIn(lastSet(h)), []);
  const one = await limitsPage(t, [{ ...TWO_TEACHERS[0], co_instructors: [] }]);
  assert.equal(one.d.querySelectorAll('#caTable [data-ca-remove]').length, 0);
  one.d.querySelector('#caTable .ca-teacher-x').click();
  await settle();
  assert.deepEqual(teachersIn(lastSet(one)), []);
});

test('Remove all on a course that has nobody left saves nothing', async t => {
  const server = liveServer();
  const h = await livePage(t, server);
  const gate = deferred();
  server.gates.push(gate.promise);
  const all = h.d.querySelector('#caTable [data-ca-clear]');
  all.click();
  all.click();                       // pressed twice, before the first is through
  await settle();
  gate.release();
  await settle();
  assert.equal(setPosts(h).length, 1);
});

test('a teacher name with HTML is text in the row, the labels and the search', async t => {
  const evil = '<img src=x onerror=alert(1)> "q"';
  const h = await limitsPage(t, [{ ...TWO_TEACHERS[0], instructor: { id: 1, full_name: evil, max_sections: 1 } }]);
  assert.equal(h.d.querySelector('#caTable img'), null);
  assert.equal(h.d.querySelector('#caTable .ca-teacher-name').textContent, evil);
  assert.equal(h.d.querySelector('#caTable .ca-limit-input').getAttribute('aria-label'), `Max sections — ${evil} — CS112`);
  h.$('caSearch').value = 'ابراهيم';
  h.$('caSearch').dispatchEvent(new h.w.Event('input'));
  assert.equal(h.d.querySelector('#caTable tbody tr[data-course]').style.display, '', 'a co-teacher is found by the search');
});

// ── Saves of the course table run one at a time; the refresh is in place ──
const TEACHER_NAMES = { 1: 'Dr Hala Omar', 2: 'ابراهيم فتحي', 3: 'Dr Old Name' };

// A server that keeps what it is sent and refuses a list it did not show last. `gates` holds
// the next saves until released (one promise each); `getGate` holds the course reads (the
// refresh) the same way.
function liveServer() {
  const server = { courses: [JSON.parse(JSON.stringify(TWO_TEACHERS[0]))], gates: [], getGate: null, fail: false, saves: 1 };
  server.answer = async (url, opts) => {
    if (url.startsWith('/ops/instructors/course-assignments/?')) {
      if (server.getGate) await server.getGate.promise;
      if (server.getFail) return { ok: false, error: { message: 'Down' } };
      return { ok: true, courses: JSON.parse(JSON.stringify(server.courses)) };
    }
    if (url === SET_URL) {
      const gate = server.gates.shift();
      if (gate) await gate;
      if (server.fail) return { httpError: 503, ok: false, error: { message: 'Boom' } };
      const [list] = JSON.parse(opts.body).lists;
      const course = server.courses.find(c => c.course_code === list.course_code);
      if (list.seen !== course.version) return { httpError: 409, ok: false, error: { code: 'STALE', message: 'Changed meanwhile.' } };
      const [first, ...rest] = list.instructors.map(i => ({ id: i.id, full_name: TEACHER_NAMES[i.id], max_sections: i.max_sections }));
      course.instructor = first || null;
      course.co_instructors = rest;
      course.version = `v-${++server.saves}`;
      return { ok: true };
    }
    return undefined;
  };
  return server;
}
function deferred() {
  let release;
  const promise = new Promise(resolve => { release = resolve; });
  return { promise, release };
}
async function livePage(t, server) {
  const h = await page(t, { answer: server.answer });
  h.$('caProgram').value = 'CS';
  h.$('caProgram').dispatchEvent(new h.w.Event('change'));
  await settle();
  return h;
}
const limitBox = (h, id) => h.d.querySelector(`#caTable [data-ca-limit="${id}"]`);
const change = (h, input, value) => {
  input.value = value;
  input.dispatchEvent(new h.w.Event('change', { bubbles: true }));
};
const setPosts = h => h.posts.filter(p => p.url === SET_URL);

test('two limit changes made before the first save is back post in order, the second carrying the first', async t => {
  const server = liveServer();
  const h = await livePage(t, server);
  const gate = deferred();
  server.gates.push(gate.promise);
  change(h, limitBox(h, 1), '3');
  await settle();
  assert.equal(setPosts(h).length, 1);
  change(h, limitBox(h, 2), '4');   // the first save has not answered yet
  await settle();
  assert.equal(setPosts(h).length, 1, 'the second waits for the first');
  gate.release();
  await settle();
  const posts = setPosts(h);
  assert.equal(posts.length, 2);
  assert.deepEqual(teachersIn(posts[0]), [{ id: 1, max_sections: 3 }, { id: 2, max_sections: null }]);
  assert.deepEqual(teachersIn(posts[1]), [{ id: 1, max_sections: 3 }, { id: 2, max_sections: 4 }], 'built after the first save, not before it');
  assert.deepEqual([limitBox(h, 1).value, limitBox(h, 2).value], ['3', '4']);
});

test('the refresh after a save keeps the box being typed in, with its text', async t => {
  const server = liveServer();
  const h = await livePage(t, server);
  server.getGate = deferred();
  const other = limitBox(h, 2);
  change(h, limitBox(h, 1), '4');
  await settle();            // saved; the refresh is waiting on the server
  other.focus();
  other.value = '5';         // typed, not yet changed
  server.getGate.release();
  await settle();
  const now = limitBox(h, 2);
  assert.ok(now !== other, 'the table was drawn again');
  assert.equal(h.d.activeElement, now);
  assert.equal(now.value, '5');
  assert.equal(limitBox(h, 1).value, '4');
});

test('after a save the keyboard returns to the edited box only when nothing else has it', async t => {
  const server = liveServer();
  const h = await livePage(t, server);
  change(h, limitBox(h, 1), '3');
  await settle();
  assert.equal(h.d.activeElement, limitBox(h, 1), 'nothing had the keyboard');
  h.$('caSearch').focus();
  change(h, limitBox(h, 2), '4');
  await settle();
  assert.equal(h.d.activeElement, h.$('caSearch'), 'the search box keeps it');
});

test('the refresh after a save never shows the Loading row', async t => {
  const server = liveServer();
  const h = await livePage(t, server);
  server.getGate = deferred();
  change(h, limitBox(h, 1), '3');
  await settle();            // the save is done, the read is pending
  assert.equal(h.d.querySelectorAll('#caTable .empty-note').length, 0);
  assert.equal(h.d.querySelectorAll('#caTable .ca-teacher').length, 2);
  server.getGate.release();
  await settle();
  assert.equal(limitBox(h, 1).value, '3');
});

test('a failed save reports the error and the box shows what is stored', async t => {
  const server = liveServer();
  const h = await livePage(t, server);
  server.fail = true;
  const box = limitBox(h, 2);
  box.focus();
  change(h, box, '4');
  await settle();
  assert.equal(h.notices.filter(n => n.type === 'error').at(-1).text, 'Boom');
  assert.equal(limitBox(h, 2).value, '', 'the typed 4 is gone: the server holds none');
  assert.equal(limitBox(h, 1).value, '2');
  server.fail = false;
  change(h, limitBox(h, 1), '3');   // the queue still works after a failure
  await settle();
  assert.deepEqual(teachersIn(setPosts(h).at(-1)), [{ id: 1, max_sections: 3 }, { id: 2, max_sections: null }]);
});

test('the courses of a programme that is no longer chosen do not come back when a save fails then', async t => {
  const server = liveServer();
  const h = await livePage(t, server);
  const gate = deferred();
  server.gates.push(gate.promise);
  server.fail = true;
  change(h, limitBox(h, 2), '4');
  await settle();
  h.$('caProgram').value = '';
  h.$('caProgram').dispatchEvent(new h.w.Event('change'));
  const rows = () => [...h.$('caTable').tBodies[0].rows].map(row => row.textContent);
  const none = rows();
  assert.equal(none.length, 1);
  gate.release();
  await settle();
  assert.equal(h.notices.at(-1).text, 'Boom');
  assert.deepEqual(rows(), none);
  h.$('caSearch').value = 'nobody';
  h.$('caSearch').dispatchEvent(new h.w.Event('input'));
  assert.deepEqual(rows(), none, 'there is nothing to search in');
});

test('a list somebody else has changed is not saved over: the table shows theirs, and the next change works', async t => {
  const server = liveServer();
  const h = await livePage(t, server);
  server.courses[0].co_instructors = [{ id: 3, full_name: 'Dr Old Name', max_sections: null }];
  server.courses[0].version = 'v-theirs';
  change(h, limitBox(h, 1), '5');
  await settle();
  assert.equal(h.notices.filter(n => n.type === 'error').at(-1).text, 'Changed meanwhile.');
  assert.equal(limitBox(h, 2), null, 'the teacher they took out is gone');
  assert.deepEqual([limitBox(h, 1).value, limitBox(h, 3).value], ['2', ''], 'and nothing was saved over');
  change(h, limitBox(h, 1), '5');
  await settle();
  assert.deepEqual(teachersIn(setPosts(h).at(-1)), [{ id: 1, max_sections: 5 }, { id: 3, max_sections: null }]);
  assert.equal(limitBox(h, 1).value, '5');
});

test('after a refresh fails, the next save reloads first and does not undo the earlier save', async t => {
  const server = liveServer();
  const h = await livePage(t, server);
  server.getFail = true;
  change(h, limitBox(h, 1), '3');   // saved; its refresh fails, so the table still holds 2
  await settle();
  assert.equal(setPosts(h).length, 1);
  server.getFail = false;
  change(h, limitBox(h, 2), '4');
  await settle();
  assert.deepEqual(teachersIn(setPosts(h).at(-1)), [{ id: 1, max_sections: 3 }, { id: 2, max_sections: 4 }], 'the first save is kept');
  assert.deepEqual([limitBox(h, 1).value, limitBox(h, 2).value], ['3', '4']);
});

test('while the table cannot be refreshed a change is not posted and the box shows what is stored', async t => {
  const server = liveServer();
  const h = await livePage(t, server);
  server.getFail = true;
  change(h, limitBox(h, 1), '3');
  await settle();
  const box = limitBox(h, 2);
  box.focus();
  change(h, box, '4');              // the reload before this save fails again
  await settle();
  assert.equal(setPosts(h).length, 1, 'no list is built from a table that may be out of date');
  assert.equal(limitBox(h, 2).value, '', 'the typed 4 is gone: it was not saved');
  assert.equal(h.notices.filter(n => n.type === 'error').length, 2, 'each failed refresh is reported once');
});

test('a name for several courses joins the lists as they are by now, also after a refresh that failed', async t => {
  const server = liveServer();
  server.courses[0].co_instructors = [];
  const h = await livePage(t, server);
  server.getFail = true;
  change(h, limitBox(h, 1), '3');   // saved; its refresh fails, so the table still holds 2
  await settle();
  await nameForSeveral(h, ['CS112'], 'ابراهيم فتحي');
  assert.equal(setPosts(h).length, 1, 'nothing is added to lists that may be out of date');
  server.getFail = false;
  await nameForSeveral(h, ['CS112'], 'ابراهيم فتحي');
  assert.deepEqual(teachersIn(setPosts(h).at(-1)), [{ id: 1, max_sections: 3 }, { id: 2, max_sections: null }]);
});

test('a name for several courses is dropped when the programme is switched before its turn', async t => {
  const server = liveServer();
  server.courses[0].co_instructors = [];
  const h = await livePage(t, server);
  const gate = deferred();
  server.gates.push(gate.promise);
  change(h, limitBox(h, 1), '3');   // held by the server
  await settle();
  await nameForSeveral(h, ['CS112'], 'ابراهيم فتحي');   // queued
  h.$('caProgram').value = 'AI';
  h.$('caProgram').dispatchEvent(new h.w.Event('change'));
  await settle();
  gate.release();
  await settle();
  assert.equal(setPosts(h).length, 1);
  assert.equal(h.notices.some(one => one.type === 'warning'), false, 'nor is anything said of the other programme’s courses');
});

test('a focused box the user did not edit takes the refreshed value', async t => {
  const server = liveServer();
  server.courses.push({
    course_code: 'CS113', course_name: 'Programming II', programme_term: 3, credit_hours: 3,
    instructor: { id: 3, full_name: 'Dr Old Name', role: 'primary', max_sections: null }, co_instructors: [],
  });
  const h = await livePage(t, server);
  server.courses[1].instructor.max_sections = 5;   // changed elsewhere since the page loaded
  limitBox(h, 3).focus();           // focused, nothing typed
  const first = limitBox(h, 1);
  first.value = '3';
  first.dispatchEvent(new h.w.Event('change', { bubbles: true }));
  await settle();
  assert.equal(h.d.activeElement, limitBox(h, 3), 'the keyboard stays where it was');
  assert.equal(limitBox(h, 3).value, '5', 'not the old blank');
});

test('a queued add is dropped when the programme is switched, and its picker closes', async t => {
  const server = liveServer();
  const h = await livePage(t, server);
  const gate = deferred();
  server.gates.push(gate.promise);
  change(h, limitBox(h, 1), '3');   // held by the server
  await settle();
  h.d.querySelector('#caTable [data-ca-assign]').click();
  const search = h.$('caPopSearch');
  search.value = 'old';
  search.dispatchEvent(new h.w.Event('input'));
  await new Promise(r => setTimeout(r, 400));
  [...h.d.querySelectorAll('#caPopResults .ca-pop-opt')].find(o => o.dataset.id === '3').click();   // queued
  await settle();
  h.$('caProgram').value = 'AI';                 // the user moves to another programme
  h.$('caProgram').dispatchEvent(new h.w.Event('change'));
  await settle();
  assert.equal(h.$('caProgram').value, 'AI');
  gate.release();
  await settle();
  assert.equal(setPosts(h).length, 1, 'the add meant for the first list is not posted to the other one');
  assert.equal(h.$('caPop').style.display, 'none');
});

// ── The window to choose a teacher in ──

const isOpen = h => h.$('caPop').style.display !== 'none' && h.$('caPop').getAttribute('aria-hidden') === 'false';
const scrolled = (h, what) => what.dispatchEvent(new h.w.Event('scroll'));

test('the window names the course it is for, each time it opens', async t => {
  const h = await livePage(t, liveServer());
  const ar = await page(t, { arabic: true });
  ar.$('caProgram').value = 'CS';
  ar.$('caProgram').dispatchEvent(new ar.w.Event('change'));
  await settle();
  const named = one => one.$(one.$('caPop').getAttribute('aria-labelledby')).textContent;
  h.d.querySelector('#caTable [data-ca-assign]').click();
  assert.equal(named(h), 'Assign an instructor to CS112');
  ar.d.querySelectorAll('#caTable [data-ca-assign]')[0].click();
  assert.equal(named(ar), 'إسناد مدرس إلى \u2066CS101\u2069');
  ar.d.querySelectorAll('#caTable [data-ca-assign]')[1].click();
  assert.equal(named(ar), 'إسناد مدرس إلى \u2066X\'1\u2069', 'and not the one before');
});

test('its list is scrolled without closing it; the page that is scrolled under it closes it, but not on a phone', async t => {
  const h = await livePage(t, liveServer());
  const add = h.d.querySelector('#caTable [data-ca-assign]');
  add.click();
  scrolled(h, h.$('caPopResults'));
  assert.ok(isOpen(h), 'the list in it was scrolled');
  scrolled(h, h.d.querySelector('.table-wrap'));
  assert.ok(!isOpen(h), 'its row has moved away');
  h.w.matchMedia = query => ({ matches: query === '(max-width: 768px)' });
  add.click();
  scrolled(h, h.d.querySelector('main'));
  assert.ok(isOpen(h), 'on a phone it stands beside no row');
});

test('the window knows how much of the screen the keyboard leaves', async t => {
  const visual = Object.assign(new EventTarget(), { height: 800, scale: 1 });
  const h = await page(t, { visual });
  const seen = () => h.$('caPop').style.getPropertyValue('--seen');
  assert.equal(seen(), '', 'all of it, until something changes');
  for (const [height, scale] of [[420, 1], [210, 2]]) {
    Object.assign(visual, { height, scale });
    visual.dispatchEvent(new Event('resize'));
    assert.equal(seen(), '420px', `enlarged ${scale} times`);
  }
});

test('the window is held by the edge beside its button: under it, or over it where there is more room', async t => {
  const h = await livePage(t, liveServer());
  const add = h.d.querySelector('#caTable [data-ca-assign]');
  Object.defineProperty(h.$('caPop'), 'offsetWidth', { value: 280 });
  Object.assign(h.w, { innerWidth: 1000, innerHeight: 800 });
  const at = (top, left = 600) => {
    add.getBoundingClientRect = () => ({ top, bottom: top + 30, left, right: left + 70 });
    add.click();
    const { left: x, top: y, bottom, maxHeight } = h.$('caPop').style;
    return [x, y, bottom, maxHeight];
  };
  assert.deepEqual(at(100), ['600px', '136px', 'auto', '656px']);
  assert.deepEqual(at(506), ['600px', '542px', 'auto', '250px'], 'the whole list still fits below');
  assert.deepEqual(at(507), ['600px', 'auto', '299px', '493px'], 'a pixel less: over it');
  assert.deepEqual(at(700, 900), ['712px', 'auto', '106px', '686px'], 'not beyond the side of the screen');
  h.w.innerHeight = 300;
  assert.deepEqual(at(40), ['600px', '76px', 'auto', '216px'], 'a low window: where there is more room');
  h.d.documentElement.dir = 'rtl';
  assert.deepEqual(at(40), ['390px', '76px', 'auto', '216px'], 'from the right edge in Arabic');
  assert.equal(at(40, 100)[0], '8px');
});
