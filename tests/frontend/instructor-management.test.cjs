/* Instructors (static/js/page-instructor-management.js) on the page its real view renders, in
 * English and in Arabic: run through tests/test_instructor_management_frontend.py. Only the
 * answers of the server and the question before something is taken away are scripted.
 *
 * A course has one list of instructors for the men and one for the women. The department that
 * teaches it chooses them, and the others see whom it has chosen.
 *
 * Who teaches a course is saved as it is chosen, one save after another: each list of
 * instructors is built from what the server held after the save before it. */
const assert = require('./page-assert.cjs');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const { JSDOM } = require('jsdom');

assert.ok(process.env.IM_TEST_HTML, 'Run through pytest tests/test_instructor_management_frontend.py');
/* As somebody who may do everything here sees it, and as somebody who may only look. */
const PAGES = { all: fs.readFileSync(process.env.IM_TEST_HTML, 'utf8'), looks: fs.readFileSync(process.env.IM_TEST_LOOKS_HTML, 'utf8') };
const AR = process.env.IM_TEST_LANGUAGE === 'ar';
const say = (en, ar) => (AR ? ar : en);
const SCRIPTS = ['shared-utils', 'icons', 'shared-ux', 'ux-controls', 'instructor-time-rules', 'name-question', 'page-instructor-management']
  .map(name => fs.readFileSync(path.join(__dirname, '../../static/js', `${name}.js`), 'utf8'));

const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
const settle = async () => { for (let i = 0; i < 8; i++) await pause(0); };
const copy = value => JSON.parse(JSON.stringify(value));

const LIST = '/ops/instructors/list/';
const COURSES_OF = '/ops/instructors/course-assignments/?';
const SET = '/ops/instructors/course-assignments/set/';
const LOAD = '/ops/instructors/load-report/';

const FREE = { count: 0, state: 'any', open: { lecture: 35, lab: 25 }, total: { lecture: 35, lab: 25 } };
const INSTRUCTORS = [
  { id: 1, full_name: 'Dr Hala Omar', full_name_ar: 'د. هالة عمر', email: 'hala@example.edu', employee_no: 'E-1', department: 'CS,CS2', max_weekly_hours: 12, is_active: true, can_manage: true, time_rules: FREE },
  { id: 2, full_name: 'ابراهيم فتحي', full_name_ar: 'ابراهيم فتحي', email: '', employee_no: 'None', department: '', max_weekly_hours: null, is_active: true, can_manage: true, time_rules: FREE },
  { id: 3, full_name: 'Dr Old Name', full_name_ar: '', email: '', employee_no: '', department: '', max_weekly_hours: null, is_active: false, can_manage: true, time_rules: FREE },
];
const NAMES = Object.fromEntries(INSTRUCTORS.map(one => [one.id, one.full_name]));
/* What a save says of a course beside the instructors. */
const its = (code, students_of = '') => ({ course: `${code}::IT`, students_of });
/* A course as the server sends it, one of the department's own. */
const course = (code, name, more = {}) => ({ ...its(code), course_code: code, course_name: name, credit_hours: 3, terms: { AI: [1] }, version: 'v-none', instructors: [], ...more });
const COURSES = [
  course('CS101', 'INTRODUCTION TO COMPUTER SCIENCE II'),
  course("X'1", 'Already Mixed Case', { terms: { AI: [2] }, credit_hours: 2, version: 'v-hala', instructors: [{ id: 1, full_name: 'Dr Hala Omar' }] }),
];
const CS = { name: 'Computer Science', name_ar: 'علوم الحاسب' }, IS = { name: 'Information Systems', name_ar: 'نظم المعلومات' };
/* One that another department teaches: the names alone, and who chose them. */
const theirs = (code, name, by, names, terms = { AI: [1] }) => ({ course: `${code}::IT`, course_code: code, course_name: name, credit_hours: 3, terms, chosen_by: by, instructors: names.map(full_name => ({ full_name, full_name_ar: '' })) });

/* `answer` gives the server's answer to a request, or undefined for the usual one; `sides`: the sides
 * whose instructors the roles show, by department; `may`: whether they choose who teaches its
 * courses; `screen`: what a phone shows of the page. */
async function page(t, { who = 'all', courses = COURSES, people = INSTRUCTORS, load = [], sides = {}, may = true, screen, answer = () => undefined } = {}) {
  const dom = new JSDOM(PAGES[who], { runScripts: 'outside-only', url: 'http://localhost/instructor-management/' });
  t.after(() => dom.window.close());
  const w = dom.window, d = w.document, posts = [], gets = [], notices = [], confirms = [];
  w.Element.prototype.scrollIntoView = () => {};   // a DOM without a layout has none
  w.visualViewport = screen;
  const seen = d.getElementById('imDepartments');
  seen.textContent = JSON.stringify(JSON.parse(seen.textContent).map(one => ({ ...one, sides: sides[one.code] || one.sides })));
  for (const script of SCRIPTS.slice(0, 4)) w.eval(script);
  w.notify = Object.fromEntries(['success', 'error', 'warning', 'info'].map(type => [type, text => notices.push({ type, text })]));
  w.dlg = { confirm: async options => { confirms.push(options); return w.confirmAnswer ?? true; } };
  w.fetch = async (url, opts = {}) => {
    const method = (opts.method || 'GET').toUpperCase();
    if (method === 'POST') posts.push({ url, body: JSON.parse(opts.body || '{}') }); else gets.push(url);
    let body = await answer(url, opts);
    if (body === undefined) {
      if (url.startsWith(LIST)) {
        const { searchParams } = new URL(url, 'http://localhost'), typed = (searchParams.get('q') || '').toLowerCase();
        body = { ok: true, instructors: people.filter(one => one.full_name.toLowerCase().includes(typed)) };
      } else if (url.startsWith(COURSES_OF)) body = { ok: true, may_change: may, courses };
      else if (url.startsWith(LOAD)) body = { ok: true, rows: copy(load), totals: { course_count: load.length, total_credit_hours: 0 } };
      else body = { ok: true, instructor: { id: 9 } };
    }
    return { ok: !body.httpError, status: body.httpError || 200, json: async () => body };
  };
  for (const script of SCRIPTS.slice(4)) w.eval(script);
  await settle();
  const $ = id => d.getElementById(id);
  return {
    w, d, $, posts, gets, notices, confirms,
    reads: start => gets.filter(url => url.startsWith(start)),
    shown: table => [...$(table).tBodies[0].rows].filter(row => !row.hidden && !row.matches('.table-group-row')),
    codes: () => [...$('caTable').tBodies[0].rows].filter(row => !row.hidden && row.dataset.course).map(codeOf),
    row: code => [...$('caTable').tBodies[0].rows].find(row => codeOf(row) === code),
    ticked: () => [...d.querySelectorAll('#caTable tbody input:checked')].map(box => codeOf(box.closest('tr'))),
    press: async node => { node.click(); await settle(); },
    type: async (field, value, event = 'input') => { field.value = value; field.dispatchEvent(new w.Event(event, { bubbles: true })); await settle(); },
    tick: async (box, on = true) => { box.checked = on; box.dispatchEvent(new w.Event('change', { bubbles: true })); await settle(); },
    choose: async department => { $('caDepartment').value = department; $('caDepartment').dispatchEvent(new w.Event('change', { bubbles: true })); await settle(); },
    program: async code => { $('caProgram').value = code; $('caProgram').dispatchEvent(new w.Event('change', { bubbles: true })); await settle(); },
    key: (node, name) => node.dispatchEvent(new w.KeyboardEvent('keydown', { key: name, bubbles: true, cancelable: true })),
  };
}
const codeOf = row => row.dataset.course?.split('::')[0];
const words = node => node.textContent.replace(/\s+/g, ' ').trim();
const people = h => h.shown('imInstructorTable').map(row => row.querySelector('.im-name').textContent);
const options = h => [...h.d.querySelectorAll('#caPopResults .ca-pop-opt')];
/* Looks for somebody in the open search; what is typed there waits a moment before it is sent. */
async function find(h, typed) {
  await h.type(h.$('caPopSearch'), typed);
  await pause(350);
  await settle();
}
const pick = (h, id) => h.press(options(h).find(one => one.dataset.id === String(id)));

// ── The three lists ──
test('the tabs are the shared ones: one list shows, the roster is read once and Refresh reads it again', async t => {
  const h = await page(t), panes = () => ['imTabAssignments', 'imTabRoster', 'imTabReport'].map(id => h.$(id).hidden);
  assert.deepEqual(panes(), [false, true, true]);
  await h.press(h.$('imTabBtnRoster'));
  assert.deepEqual(panes(), [true, false, true]);
  assert.equal(h.$('imTabBtnRoster').getAttribute('aria-selected'), 'true');
  assert.equal(h.reads(LIST).length, 1, 'no second read for the tab');
  await h.press(h.$('imRefresh'));
  assert.equal(h.reads(LIST).length, 2);
});

test('the roster is counted by its active people, and everybody is read once', async t => {
  const h = await page(t);
  assert.equal(h.$('imInstructorCount').textContent, '2');
  assert.deepEqual(h.reads(LIST), ['/ops/instructors/list/?include_inactive=1']);
  assert.equal(h.$('caCount').textContent, '2', 'and the courses of the department that is open');
});

test('what belongs to another list is away with it, its search too', async t => {
  const h = await page(t), seen = () => ['caSearch', 'caProgram', 'imInstructorSearch', 'imIncludeInactive'].map(id => !h.$(id).closest('[hidden]'));
  assert.deepEqual(seen(), [true, true, false, false]);
  await h.press(h.$('imTabBtnRoster'));
  assert.deepEqual(seen(), [false, false, true, true]);
  await h.press(h.$('imTabBtnReport'));
  assert.deepEqual(seen(), [false, false, true, false]);
});

test('"/" goes to the search of the list that is shown, and not while somebody writes', async t => {
  const h = await page(t);
  h.key(h.d.body, '/');
  assert.equal(h.d.activeElement, h.$('caSearch'));
  await h.press(h.$('imTabBtnRoster'));
  h.$('imTabBtnRoster').focus();
  h.key(h.$('imTabBtnRoster'), '/');
  assert.equal(h.d.activeElement, h.$('imInstructorSearch'));
  const press = new h.w.KeyboardEvent('keydown', { key: '/', bubbles: true, cancelable: true });
  h.$('imInstructorSearch').dispatchEvent(press);
  assert.equal(press.defaultPrevented, false, 'a slash can be typed');
});

test('a list that could not be read says so, and can be read again', async t => {
  let down = true;
  const h = await page(t, { answer: () => (down ? { httpError: 500, ok: false } : undefined) });
  const place = pane => h.$(pane).querySelector('.empty-state');
  const lists = [['imTabBtnAssignments', 'imTabAssignments', say('The courses could not be loaded', 'تعذّر تحميل المقررات')],
    ['imTabBtnRoster', 'imTabRoster', say('The roster could not be loaded', 'تعذّر تحميل قائمة هيئة التدريس')],
    ['imTabBtnReport', 'imTabReport', say('The teaching load could not be read', 'تعذّر تحميل العبء التدريسي')]];
  for (const [tab, pane, said] of lists) {
    await h.press(h.$(tab));
    assert.equal(place(pane).hidden, false);
    assert.equal(words(place(pane).querySelector('.empty-title')), said);
    assert.equal(h.$(pane).querySelector('.table-wrap').hidden, true, 'no head over nothing');
  }
  down = false;
  for (const [tab, pane] of lists.slice(0, 2)) {
    await h.press(h.$(tab));
    await h.press(place(pane).querySelector('[data-im-again]'));
    assert.equal(place(pane).hidden, true);
    assert.equal(h.$(pane).querySelectorAll('tbody tr').length, 2);
  }
  await h.press(h.$('imTabBtnReport'));
  assert.equal(words(place('imTabReport').querySelector('.empty-title')), say('Nobody has a course yet', 'لم يُسند مقرر إلى أحد بعد'));
  assert.equal(place('imTabReport').querySelector('[data-im-again]').hidden, true, 'nothing to try again');
});

// ── The roster ──
test('the roster: the second name only when it is another one, a stored "None" is no value, a status is no button', async t => {
  const h = await page(t);
  await h.press(h.$('imTabBtnRoster'));
  const rows = h.shown('imInstructorTable');
  assert.equal(rows.length, 2, 'the inactive ones are away at first');
  assert.equal(rows[0].querySelector('.im-name-other')?.textContent, 'د. هالة عمر');
  assert.equal(rows[1].querySelector('.im-name-other'), null, 'the same name is not repeated');
  assert.equal(words(rows[0].querySelector('.im-c-dept')), 'CS, CS2');
  assert.equal(words(rows[1].querySelector('.im-c-dept')), '—');
  assert.deepEqual(rows.map(row => words(row.querySelector('.im-c-limit'))), ['12', '—']);
  assert.equal(rows[0].querySelector('.im-c-name .pill-status'), null, 'everybody here is active');
  assert.equal(words(h.$('imInactiveCount')), '1');
  await h.tick(h.$('imIncludeInactive'));
  assert.equal(people(h).length, 3, 'shown without another read');
  assert.equal(h.reads(LIST).length, 1);
  const state = h.shown('imInstructorTable')[2].querySelector('.im-c-name .pill-status');
  assert.deepEqual([state.tagName, state.textContent], ['SPAN', say('Inactive', 'غير نشط')]);
  for (const typed of ['hala', 'هالة', 'HALA@example', 'e-1', 'cs2']) {
    await h.type(h.$('imInstructorSearch'), typed);
    assert.deepEqual(people(h), ['Dr Hala Omar'], typed);
  }
  await h.type(h.$('imInstructorSearch'), 'nobody of this name');
  assert.equal(words(h.$('imTabRoster').querySelector('.empty-title')), say('No instructor matches', 'لا مدرس مطابق'));
});

test('a person opens beside the list with what belongs to them, and goes away with the keyboard back on the name', async t => {
  const h = await page(t, { load: [{ instructor_id: 1, full_name: 'Dr Hala Omar', course_count: 2, distinct_courses: 2, total_credit_hours: 7, load_status: 'under', max_weekly_hours: 12,
    courses: [{ course_code: 'CS112', section: 'M', students_of: null, credit_hours: 4 }, { course_code: 'MATH101', section: 'F', students_of: CS, credit_hours: null }] }] });
  await h.press(h.$('imTabBtnRoster'));
  assert.equal(h.$('imSide').hidden, true);
  const name = h.d.querySelector('[data-im-open="1"]');
  assert.deepEqual([name.getAttribute('aria-controls'), name.getAttribute('aria-expanded')], ['imSide', 'false']);
  await h.press(name);
  assert.equal(h.$('imSide').hidden, false);
  assert.equal(name.getAttribute('aria-expanded'), 'true');
  assert.ok(name.closest('tr').classList.contains('selected'));
  assert.equal(h.d.activeElement, h.$('imSideName'), 'pressed from the keyboard: it goes on to the panel');
  assert.deepEqual([words(h.$('imSideName')), words(h.$('imSideOther')), words(h.$('imSideDept'))], ['Dr Hala Omar', 'د. هالة عمر', 'CS, CS2']);
  assert.deepEqual([...h.$('imSideFacts').querySelectorAll('dd')].map(words), ['hala@example.edu', 'E-1']);
  assert.equal(words(h.$('imSideSum')), say('7 of 12', '7 من 12'));
  assert.deepEqual([...h.d.querySelectorAll('.im-side-courses li')].map(line => [words(line.querySelector('.cr-id')), words(line.children[1]), words(line.querySelector('.num'))]),
    [['CS112', say('men', 'طلاب'), '4'], ['MATH101', say('Computer Science, women', 'علوم الحاسب، طالبات'), '—']]);
  assert.equal(words(h.$('imSideWeek')), say('Any time', 'أي وقت'));
  h.key(h.$('imSideName'), 'Escape');
  await settle();
  assert.equal(h.$('imSide').hidden, true);
  assert.equal(h.d.activeElement, name);
  assert.equal(h.d.querySelectorAll('.im-work tr.selected').length, 0);
  // Somebody without a number, an address, a limit or a course.
  await h.press(h.d.querySelector('[data-im-open="2"]'));
  assert.equal(h.$('imSideFacts').hidden, true, 'a stored "None" is not a fact');
  assert.equal(h.$('imSideDept').hidden, true);
  assert.equal(words(h.$('imSideSum')), '0');
  assert.equal(words(h.$('imSideLoad')), say('No courses', 'لا مقررات'));
  await h.press(h.$('imTabBtnReport'));
  assert.equal(h.$('imSide').hidden, true, 'another list, and nobody is open');
});

test('deactivating asks first and sends nothing when declined; activating does not ask', async t => {
  const h = await page(t);
  await h.press(h.$('imTabBtnRoster'));
  await h.press(h.d.querySelector('[data-im-open="1"]'));
  assert.equal(words(h.$('imSideActive')), say('Deactivate', 'تعطيل'));
  h.w.confirmAnswer = false;
  await h.press(h.$('imSideActive'));
  assert.equal(h.confirms.length, 1);
  assert.match(h.confirms[0].body, say(/Dr Hala Omar<\/bdi> will no longer appear when courses are assigned/, /لن يظهر اسم <bdi>Dr Hala Omar<\/bdi> عند تكليف المدرسين/));
  assert.equal(h.posts.length, 0, 'declined: nothing sent');
  h.w.confirmAnswer = true;
  await h.press(h.$('imSideActive'));
  assert.deepEqual(h.posts.at(-1), { url: '/ops/instructors/set-active/', body: { id: 1, is_active: false } });
  await h.tick(h.$('imIncludeInactive'));
  await h.press(h.d.querySelector('[data-im-open="3"]'));
  assert.equal(h.$('imSideInactive').hidden, false);
  assert.equal(words(h.$('imSideActive')), say('Activate', 'تفعيل'));
  await h.press(h.$('imSideActive'));
  assert.equal(h.confirms.length, 2, 'activating asks nothing');
  assert.deepEqual(h.posts.at(-1).body, { id: 3, is_active: true });
});

test('somebody of another department is shown, and nothing of them can be changed here', async t => {
  const other = course('GS111', 'Arabic', { students_of: 'AIDS', instructors: [{ id: 8, full_name: 'Dr Other College', max_sections: null }] });
  const h = await page(t, { courses: [other], people: [...INSTRUCTORS, { id: 7, full_name: 'Dr Also Elsewhere', is_active: true, can_manage: false }] });
  await h.press(h.d.querySelector('[data-ca-who="8"]'));
  await h.press(h.$('caPopDetails'));
  assert.equal(words(h.$('imSideName')), 'Dr Other College');
  const closed = () => ['imSideEdit', 'imSideTimes', 'imSideFoot'].map(id => h.$(id).hidden);
  assert.deepEqual(closed(), [true, true, true]);
  await h.press(h.$('imTabBtnRoster'));
  assert.equal(h.d.querySelector('[data-im-rules="7"]'), null);
  await h.press(h.d.querySelector('[data-im-open="7"]'));
  assert.deepEqual(closed(), [true, true, true]);
});

// ── One person's record ──
const save = async h => { h.$('imInstructorForm').requestSubmit(h.$('imInstructorSave')); await settle(); await settle(); };
/* The form of somebody, by way of the panel. */
async function edit(h, id) {
  await h.press(h.$('imTabBtnRoster'));
  await h.press(h.d.querySelector(`[data-im-open="${id}"]`));
  await h.press(h.$('imSideEdit'));
}

test('the form is the shared window: mistakes are said inside it, the Active box is sent, the keyboard goes back to Add', async t => {
  let refuse = false;
  const h = await page(t, { answer: url => (url === '/ops/instructors/create/' && refuse ? { ok: false, error: { message: 'An instructor with this name or email already exists' } } : undefined) });
  h.$('imCreateInstructor').focus();
  await h.press(h.$('imCreateInstructor'));
  const dialog = h.$('imInstructorDialog');
  assert.equal(h.w.UXControls.dialog.isOpen(dialog), true);
  // No name: said in the window, nothing sent, and no message behind it.
  await save(h);
  assert.equal(h.$('imInstructorError').hidden, false);
  assert.equal(h.$('imInstructorError').textContent, say('Name is required', 'الاسم مطلوب'));
  assert.equal(h.$('imInstructorName').getAttribute('aria-invalid'), 'true');
  assert.deepEqual([h.posts.length, h.notices.length], [0, 0]);
  // A refusal of the server: still inside the window.
  h.$('imInstructorName').value = 'Dr New';
  h.$('imInstructorActive').checked = false;
  refuse = true;
  await save(h);
  assert.equal(h.$('imInstructorError').textContent, 'An instructor with this name or email already exists');
  assert.equal(h.notices.length, 0);
  assert.equal(h.w.UXControls.dialog.isOpen(dialog), true);
  refuse = false;
  await save(h);
  const sent = h.posts.at(-1);
  assert.equal(sent.url, '/ops/instructors/create/');
  assert.deepEqual([sent.body.is_active, sent.body.full_name], [false, 'Dr New']);
  assert.equal(h.w.UXControls.dialog.isOpen(dialog), false);
  assert.equal(h.d.activeElement, h.$('imCreateInstructor'));
  assert.deepEqual(h.notices.map(one => one.type), ['success']);
});

test('a new person can begin as an advisor; the advisors are read when the form opens, and only for a new one', async t => {
  const advisors = [{ full_name: 'Dr Sami Noor', full_name_ar: 'د. سامي نور', email: 'sami@example.edu', department: 'IS', already_instructor: false }];
  const h = await page(t, { answer: url => (url.startsWith('/ops/instructors/advisors/') ? { ok: true, advisors } : undefined) });
  await edit(h, 1);
  assert.equal(h.$('imAdvisorSeedGroup').hidden, true);
  assert.equal(h.reads('/ops/instructors/advisors/').length, 0);
  h.w.UXControls.dialog.close(h.$('imInstructorDialog'));
  await h.press(h.$('imCreateInstructor'));
  assert.equal(h.reads('/ops/instructors/advisors/').length, 1);
  assert.equal(h.$('imInstructorName').value, '', 'nothing of the one before');
  h.$('imAdvisorPicker').focus();
  await h.type(h.$('imAdvisorPicker'), 'sami@');
  h.key(h.$('imAdvisorPicker'), 'ArrowDown');
  h.key(h.$('imAdvisorPicker'), 'Enter');
  await settle();
  assert.deepEqual(['imInstructorName', 'imInstructorNameAr', 'imInstructorEmail', 'imInstructorDepartment'].map(id => h.$(id).value),
    ['Dr Sami Noor', 'د. سامي نور', 'sami@example.edu', 'IS']);
  assert.equal(h.posts.length, 0, 'nothing is saved before Save');
});

test('a saved edit gives the keyboard back to the person who was edited', async t => {
  const h = await page(t);
  await edit(h, 1);
  h.$('imInstructorDepartment').value = 'AI';
  await save(h);
  assert.equal(h.posts.at(-1).url, '/ops/instructors/update/');
  assert.deepEqual([h.posts.at(-1).body.id, h.posts.at(-1).body.department], [1, 'AI']);
  assert.equal(h.$('imSide').hidden, false);
  assert.equal(h.d.activeElement, h.$('imSideEdit'));
});

test('the weekly limit: a whole number from 1 to 40 is sent, a blank is no limit, anything else is refused in the form', async t => {
  const h = await page(t);
  await edit(h, 1);
  const hours = h.$('imInstructorMaxHours');
  assert.equal(hours.value, '12');
  const refused = () => {
    assert.match(h.$('imInstructorError').textContent, say(/whole number from 1 to 40/, /عددًا صحيحًا من 1 إلى 40/));
    assert.equal(hours.getAttribute('aria-invalid'), 'true');
    assert.equal(h.posts.length, 0);
  };
  for (const bad of ['0', '41', '12.5', '-3']) {
    hours.value = bad;
    await save(h);
    refused();
  }
  // Letters: the browser gives '' and says so; the saved limit is not cleared.
  hours.value = '';
  Object.defineProperty(hours, 'validity', { configurable: true, value: { badInput: true } });
  await save(h);
  refused();
  delete hours.validity;
  hours.value = '16';
  await save(h);
  assert.equal(h.posts.at(-1).body.max_weekly_hours, 16);
  await h.press(h.$('imSideEdit'));
  assert.equal(hours.hasAttribute('aria-invalid'), false);
  hours.value = '';
  await save(h);
  assert.equal(h.posts.at(-1).body.max_weekly_hours, null);
});

test('a refusal is said in the server’s words; a stored "None" never returns to the form', async t => {
  const h = await page(t, { answer: url => (url === '/ops/instructors/update/'
    ? { httpError: 409, ok: false, error: { message: 'Another instructor already has this name or email' } } : undefined) });
  await edit(h, 2);
  assert.equal(h.$('imInstructorEmployeeNo').value, '', 'a stored "None" is not put back');
  await save(h);
  assert.equal(h.$('imInstructorError').textContent, 'Another instructor already has this name or email');
});

test('a name somebody has is asked about in the form; the answer goes with the next save, and a new name forgets it', async t => {
  const person = { id: 9, name: 'Sam Lee', teaches: false, advises: true, signs_in: true, sides: ['M'], programmes: ['CS'], same_allowed: true };
  let asked = 0;
  const h = await page(t, { answer: url => (url === '/ops/instructors/create/' && asked++ < 2 ? {
    httpError: 409, ok: false,
    error: { code: 'NAME_QUESTION', message: 'Say who it is', details: { question: { key: 'sam lee', name: 'Sam Lee', why: 'department', people: [person] } } },
  } : undefined) });
  await h.press(h.$('imCreateInstructor'));
  h.$('imInstructorName').value = 'Sam Lee';
  await save(h);
  assert.equal(h.$('imInstructorError').textContent, 'Say who it is');
  const choice = () => h.d.querySelector('#imNameQuestion .nq-answer');
  assert.deepEqual([...choice().options].map(one => one.value), ['', '9', 'another']);
  if (!AR) assert.deepEqual([...choice().options].map(one => one.textContent), ['Choose', 'The same person: Sam Lee (advises men · CS · has an account)', 'Another person with the same name']);
  assert.equal(h.d.activeElement, choice());
  choice().value = '9';
  await save(h);
  assert.equal(h.posts.at(-1).body.person, '9', 'the answer goes with the save');
  choice().value = '9';
  await h.type(h.$('imInstructorName'), 'Sam Leo');
  assert.equal(h.$('imNameQuestion').hidden, true, 'another name, another question');
  await save(h);
  assert.equal(h.posts.at(-1).body.person, '', 'the answer was about the name before');
});

// ── The load ──
test('the load: its numbers, the highest first, and no state where no limit is set', async t => {
  const rows = [
    { instructor_id: 4, full_name: 'Light', course_count: 1, distinct_courses: 1, total_credit_hours: 3, load_status: 'na' },
    { instructor_id: 5, full_name: 'Heavy', course_count: 6, distinct_courses: 5, total_credit_hours: 21, max_weekly_hours: 18, load_status: 'over' },
    { instructor_id: 6, full_name: 'None yet', course_count: 0, distinct_courses: 0, total_credit_hours: 0, load_status: 'na' },
  ];
  const h = await page(t, { answer: url => (url.startsWith(LOAD) ? { ok: true, rows: copy(rows), totals: { course_count: 7, total_credit_hours: 24 } } : undefined) });
  await h.press(h.$('imTabBtnReport'));
  const lines = h.shown('imLoadTable');
  assert.deepEqual(lines.map(row => row.querySelector('.im-name').textContent), ['Heavy', 'Light', 'None yet']);
  const figures = Object.fromEntries([...h.d.querySelectorAll('#imReportFigures > div')].map(one => [one.querySelector('dt').firstChild.textContent.trim(), one.querySelector('dd').textContent]));
  assert.deepEqual(figures, { [say('With courses', 'لديهم مقررات')]: '2', [say('Assignments', 'التكليفات')]: '7', [say('Credit hours', 'الساعات المعتمدة')]: '24', [say('Over the limit', 'فوق الحد')]: '1', [say('No limit', 'بلا حد')]: '2' });
  assert.equal(h.d.querySelector('#imReportFigures > [data-tone="warning"]').id, 'imFigOverBox');
  const cell = (row, name) => words(row.querySelector(`.${name}`));
  assert.equal(cell(lines[0], 'im-c-courses'), say('6 · 5 different', '6 · المختلفة: 5'));
  assert.equal(cell(lines[0], 'im-c-of'), say('18 Over the limit', '18 فوق الحد').replace(' ', ''));
  assert.equal(lines[0].querySelector('.bar-of rect').getAttribute('width'), '100');
  assert.equal(lines[1].querySelector('.im-c-of .pill-status'), null);
  assert.equal(cell(lines[1], 'im-c-of'), say('None', 'بلا حد'));
});

test('the load is read again when somebody looks at it after a save, and while a person stands open', async t => {
  const h = await page(t);
  await h.press(h.$('imTabBtnReport'));
  assert.equal(h.reads(LOAD).length, 1);
  await h.press(h.$('imTabBtnAssignments'));
  await h.press(h.d.querySelector('[data-ca-who="1"]'));
  await h.press(h.$('caPopDetails'));
  const before = h.reads(LOAD).length;
  await h.press(h.d.querySelector('[data-ca-who="1"]'));
  await h.press(h.$('caPopRemove'));
  assert.equal(h.reads(LOAD).length, before + 1, 'the hours beside the list are those after the save');
  await h.press(h.$('imTabBtnReport'));
  assert.equal(h.reads(LOAD).length, before + 2);
});

// ── Who teaches the courses ──
test('the first department is there at once; a department and its men or its women are one list each', async t => {
  const h = await page(t), asked = () => h.reads(COURSES_OF).map(url => url.split('?')[1]);
  const names = [...h.$('caDepartment').options].map(one => one.textContent);
  assert.deepEqual([names.length, names.includes(say(CS.name, CS.name_ar))], [5, true]);
  assert.deepEqual([h.$('caDepartment').value, asked()], ['AIDS', ['department=AIDS&section=M']]);
  await h.choose('CS');
  assert.equal(asked().at(-1), 'department=CS&section=M');
  await h.press(h.d.querySelector('#caSection input[value="F"]').closest('label'));
  assert.equal(asked().at(-1), 'department=CS&section=F');
  assert.equal(asked().length, 3);
});

/* The parts of the list as the eye has them: the head, what stands over the names, the courses. */
function partsOf(h) {
  const parts = [];
  for (const row of h.$('caTable').tBodies[0].rows) {
    if (row.hidden) continue;
    if (row.matches('.table-group-row')) parts.push([plain(row.cells[0]), words(row.querySelector('.ca-c-who')), []]);
    else parts.at(-1)[2].push(codeOf(row));
  }
  return parts;
}
/* Without what the sign says when it is pressed. */
const plain = cell => [...cell.childNodes].filter(node => !node.hidden).map(node => node.textContent).join('').trim();
const OWN = say('Taught by this department', 'يدرّسها هذا القسم'), COLLEGES = say('Taught by other colleges', 'تدرّسها كليات أخرى');
const MANY = [
  course('AI101', 'Own', { terms: { AI: [3], DS: [1] }, instructors: [{ id: 1, full_name: 'Dr Hala Omar', max_sections: 2 }] }),
  course('AI102', 'Without anybody', { terms: { DS: [2, 4] } }),
  theirs('IS201', 'Of IS', IS, []), theirs('CS111', 'Of CS', CS, ['Dr Sami Noor', 'Dr Rana Saad'], { AI: [1], DS: [1] }), theirs('CS112', 'Also of CS', CS, ['Dr Rana Saad']),
  course('MATH101', 'Calculus', { students_of: 'AIDS', terms: { AI: [1] } }),
  course('AI900', 'For other departments alone', { terms: {} }),
];

test('the courses of a department, of other colleges and of each other department stand apart, and who chooses is said', async t => {
  const h = await page(t, { courses: MANY }), by = say('Chosen by that department', 'يختارهم ذلك القسم');
  const of = department => say(`Taught by ${department.name}`, `يدرّسها قسم ${department.name_ar}`);
  const all = [[OWN, '', ['AI101', 'AI102', 'AI900']], [COLLEGES, '', ['MATH101']], [of(CS), by, ['CS111', 'CS112']], [of(IS), by, ['IS201']]];
  assert.deepEqual(partsOf(h), AR ? [all[0], all[1], all[2], all[3]] : all);
  assert.equal(h.$('caCount').textContent, '7');
  const signs = [...h.d.querySelectorAll('#caTable tbody .ux-info')].map(one => words(h.$(one.getAttribute('aria-describedby'))));
  assert.deepEqual([signs.length, signs[0]], [2, say('These instructors teach the students of every department. A timetable shares the sections of a course out among them.',
    'يدرّس هؤلاء طلاب الأقسام كلها، ويوزّع الجدول شعب المقرر عليهم.')]);

  // Whom another department has chosen can be read, and nothing of it can be pressed or ticked.
  const names = code => words(h.row(code).querySelector('.ca-c-who'));
  assert.deepEqual(['CS111', 'IS201'].map(names), [`Dr Sami Noor${say(', ', '، ')}Dr Rana Saad`, say('Nobody yet', 'لا أحد بعد')]);
  for (const code of ['CS111', 'CS112', 'IS201']) assert.equal(h.row(code).querySelector('button, input'), null, code);
  await h.tick(h.$('caSelectAll'));
  assert.deepEqual(h.ticked(), ['AI101', 'AI102', 'AI900', 'MATH101']);

  // What nobody here has to fill is not missed: another college's course, or another department's.
  assert.equal(h.$('caNobodyCount').textContent, '2');
  const open = [...h.d.querySelectorAll('#caTable .ca-nobody')].map(one => [codeOf(one.closest('tr')), one.matches('.ca-wanted')]);
  assert.deepEqual(open, [['AI102', true], ['AI900', true], ['MATH101', false]]);
  await h.tick(h.$('caOnlyNobody'));
  assert.deepEqual(partsOf(h), [[OWN, '', ['AI102', 'AI900']]], 'no head stands over nothing');
  await h.tick(h.$('caOnlyNobody'), false);
  await h.type(h.$('caSearch'), 'rana');
  assert.deepEqual(partsOf(h), [[of(CS), by, ['CS111', 'CS112']]]);
});

test('one program shows its own courses, by its plan and without another read', async t => {
  const h = await page(t, { courses: MANY }), term = code => words(h.row(code).querySelector('.ca-c-term'));
  const choice = [...h.$('caProgram').options].map(one => one.textContent);
  assert.deepEqual(choice, [say('All programs', 'كل البرامج'), 'AI', 'AI2', 'DS', 'DS2']);
  assert.deepEqual(['AI101', 'AI102', 'AI900'].map(term), [say('1, 3', '1، 3'), say('2, 4', '2، 4'), '—']);
  await h.tick(h.$('caSelectAll'));
  await h.program('DS');
  assert.deepEqual(h.codes(), ['AI101', 'AI102', 'CS111']);
  assert.deepEqual([term('AI101'), h.$('caCount').textContent, h.ticked()], ['1', '3', []], 'the ticks were set in another list');
  await h.program('AI');
  assert.deepEqual([h.codes(), term('AI101')], [['AI101', 'MATH101', 'CS111', 'CS112', 'IS201'], '3']);
  await h.program('AI2');
  assert.equal(words(h.$('imTabAssignments').querySelector('.empty-title')), say('No courses', 'لا مقررات'));
  assert.equal(h.reads(COURSES_OF).length, 1);
  // The women of the same programme; another department has programmes of its own.
  await h.press(h.d.querySelector('#caSection input[value="F"]').closest('label'));
  assert.equal(h.$('caProgram').value, 'AI2');
  await h.choose('COE');
  assert.deepEqual([h.$('caProgram').value, h.codes().length], ['', 7]);
});

test('two courses by one code have their own instructors', async t => {
  const second = { ...course('CS111', 'Programming'), course: 'CS111::PROGRAMMING', version: 'v-second' };
  const h = await page(t, { courses: [course('CS111', 'Computer Skills', { instructors: [{ id: 1, full_name: 'Dr Hala Omar' }] }), second] });
  const rows = h.shown('caTable');
  assert.deepEqual(rows.map(row => row.querySelectorAll('[data-ca-who]').length), [1, 0]);
  await h.press(rows[1].querySelector('[data-ca-assign]'));
  await pick(h, 2);
  assert.deepEqual(h.posts.at(-1).body.lists, [{ course: 'CS111::PROGRAMMING', students_of: '', seen: 'v-second', instructors: [{ id: 2, max_sections: null }] }]);
});

test('the instructors of another college’s course are those for the students of this department', async t => {
  const h = await page(t, { courses: MANY });
  await h.press(h.row('MATH101').querySelector('[data-ca-assign]'));
  await pick(h, 1);
  assert.deepEqual(h.posts.at(-1).body.lists, [{ ...its('MATH101', 'AIDS'), seen: 'v-none', instructors: [{ id: 1, max_sections: null }] }]);
});

test('only a side that the roles show can be chosen, and the page begins with one', async t => {
  const h = await page(t, { sides: { AIDS: ['F'], CS: ['M'], IS: ['M', 'F'] } });
  const asked = () => h.reads(COURSES_OF).map(url => url.split('?')[1]);
  const open = () => [...h.d.querySelectorAll('#caSection input')].map(one => `${one.value}${one.disabled ? ' off' : ''}${one.checked ? ' chosen' : ''}`);
  assert.equal(h.$('caDepartment').value, 'AIDS');
  assert.deepEqual(asked(), ['department=AIDS&section=F'], 'the men are not asked for');
  assert.deepEqual(open(), ['M off', 'F chosen']);
  await h.choose('CS');
  assert.equal(asked().at(-1), 'department=CS&section=M');
  assert.deepEqual(open(), ['M chosen', 'F off']);
  // Where both are seen the side stays as it was.
  await h.choose('IS');
  assert.equal(asked().at(-1), 'department=IS&section=M');
  assert.deepEqual(open(), ['M chosen', 'F']);
  await h.press(h.d.querySelector('#caSection input[value="F"]').closest('label'));
  assert.equal(asked().at(-1), 'department=IS&section=F');
  await h.choose('CS');
  assert.equal(asked().at(-1), 'department=CS&section=M');
  assert.equal(asked().length, 5);
});

test('course names in capitals read in title case; Roman numerals, short words and mixed names stay', async t => {
  const names = ['INTRODUCTION TO COMPUTER SCIENCE II', 'ISLAMIC STUDIES: BELIEF AND WORSHIP', 'FUNDAMENTALS OF AI AND IOT', 'THE ART OF DATA', 'Already Mixed Case', 'مقدمة في الحوسبة'];
  const h = await page(t, { courses: names.map((name, i) => course(`CS10${i}`, name)) });
  assert.deepEqual(h.shown('caTable').map(row => row.querySelector('.ca-c-name > bdi').textContent),
    ['Introduction to Computer Science II', 'Islamic Studies: Belief and Worship', 'Fundamentals of AI and IOT', 'The Art of Data', 'Already Mixed Case', 'مقدمة في الحوسبة']);
});

test('a code with a quote stays data, and reaches the server as written', async t => {
  const h = await page(t);
  assert.equal(h.d.querySelector('#caTable [onclick]'), null);
  assert.ok(h.row("X'1"));
  await h.press(h.row("X'1").querySelector('[data-ca-who]'));
  await h.press(h.$('caPopRemove'));
  assert.deepEqual(h.posts.at(-1), { url: SET, body: { section: 'M', lists: [{ ...its("X'1"), seen: 'v-hala', instructors: [] }] } });
});

test('a course is found by its code, its name and any of its instructors; only those without one can be asked for', async t => {
  const h = await page(t, { courses: [...COURSES, TWO_TEACHERS[0], course('CS1', 'Elective 1', { is_placeholder: true })] }), { codes } = h;
  for (const [typed, found] of [['cs101', ['CS101']], ['mixed', ["X'1"]], ['hala', ["X'1", 'CS112']], ['ابراهيم', ['CS112']]]) {
    await h.type(h.$('caSearch'), typed);
    assert.deepEqual(codes(), found, typed);
  }
  await h.type(h.$('caSearch'), 'zzz');
  assert.equal(words(h.$('imTabAssignments').querySelector('.empty-title')), say('No course matches', 'لا مقرر مطابق'));
  await h.type(h.$('caSearch'), '');
  assert.equal(h.$('caNobodyCount').textContent, '1', 'a slot without a course wants nobody');
  await h.tick(h.$('caOnlyNobody'));
  assert.deepEqual(codes(), ['CS101']);
});

test('the answer for a list somebody has left, or its failure, never takes the place of the next one', async t => {
  const slow = deferred(), side = value => h.press(h.d.querySelector(`#caSection input[value="${value}"]`).closest('label'));
  const h = await page(t, { answer: url => {
    if (url.endsWith('department=CS&section=M')) return slow.promise.then(() => ({ ok: true, courses: [course('SLOW1', 'Late')] }));
    if (url.endsWith('department=CS&section=F')) return slow.promise.then(() => ({ ok: false, httpError: 500, error: { message: 'Boom' } }));
    return url.includes('department=IS&') ? { ok: true, courses: [course(`IS-${url.at(-1)}`, 'Now')] } : undefined;
  } });
  await h.choose('CS');
  await side('F');
  await h.choose('IS');
  slow.release();
  await settle();
  assert.deepEqual(h.codes(), ['IS-F']);
  assert.equal(h.$('imTabAssignments').querySelector('.table-wrap').hidden, false, 'the list that is there is no failed one');
});

test('a slot without a course takes nobody; a course that no timetable has any more only loses who it has', async t => {
  const h = await page(t, { courses: [
    course('CS1', 'Elective 1', { is_placeholder: true }),
    course('CS300', 'Gone', { is_orphan: true, terms: {}, version: 'v-gone', instructors: [{ id: 1, full_name: 'Dr Hala Omar' }, { id: 2, full_name: 'ابراهيم فتحي' }] }),
  ] });
  assert.match(words(h.row('CS1')), say(/Elective slot/, /خانة اختيارية/));
  assert.match(words(h.row('CS1')), say(/Map a course to this slot first/, /اربط مقررًا بهذه الخانة أولًا/));
  assert.match(words(h.row('CS300')), say(/No longer scheduled/, /لم يعد يُجدول/));
  assert.equal(h.d.querySelector('#caTable [data-ca-assign], #caTable [data-ca-who]'), null);
  assert.deepEqual([...h.d.querySelectorAll('#caTable tbody input[name="pick"]')].map(box => box.disabled), [true, true]);
  assert.equal(h.$('caSelectAll').disabled, true);
  await h.press(h.row('CS300').querySelector('[data-ca-clear]'));
  assert.deepEqual(h.posts.at(-1), { url: SET, body: { section: 'M', lists: [{ ...its('CS300'), seen: 'v-gone', instructors: [] }] } });
});

test('a name with quotes stays text: nothing it holds becomes an attribute', async t => {
  const evil = 'Ali " autofocus onfocus="alert(1)';
  const h = await page(t, { people: [{ id: 7, full_name: evil, full_name_ar: '', is_active: true, time_rules: FREE }], courses: [course('C"1', 'X', { instructors: [{ id: 7, full_name: evil }] })] });
  const chip = h.d.querySelector('.ca-teacher-name');
  assert.equal(chip.textContent, evil);
  assert.equal(h.d.querySelector('.ca-limit-input').getAttribute('aria-label'), `${say('Max sections', 'حد الشعب')} — ${evil} — C"1`);
  assert.equal(chip.closest('tr').dataset.course, 'C"1::IT|');
  await h.press(chip);
  assert.ok(words(h.$('caPopTitle')).endsWith(evil));
  await h.press(h.$('imTabBtnRoster'));
  assert.equal(h.d.querySelector('[data-im-open="7"]').textContent, evil);
  await h.press(h.d.querySelector('[data-im-open="7"]'));
  assert.equal(h.$('imSideName').textContent, evil);
  assert.equal(h.d.querySelectorAll('[onfocus], [autofocus]').length, 0);
});

test('a name with HTML is text in the row, the labels, the search and the question', async t => {
  const evil = '<img src=x onerror=alert(1)> "q"';
  const h = await page(t, { courses: [{ ...TWO_TEACHERS[0], instructors: [{ id: 1, full_name: evil, max_sections: 1 }] }], people: [{ id: 1, full_name: evil, is_active: true, can_manage: true }] });
  assert.equal(h.d.querySelector('#caTable .ca-teacher-name').textContent, evil);
  assert.equal(h.d.querySelector('#caTable .ca-limit-input').getAttribute('aria-label'), `${say('Max sections', 'حد الشعب')} — ${evil} — CS112`);
  await h.press(h.d.querySelector('#caTable [data-ca-assign]'));
  assert.equal(options(h)[0].querySelector('bdi').textContent, evil);
  await h.press(h.$('imTabBtnRoster'));
  await h.press(h.d.querySelector('[data-im-open="1"]'));
  await h.press(h.$('imSideActive'));
  assert.ok(h.confirms[0].body.includes('&lt;img'));
  assert.equal(h.d.querySelector('img'), null);
});

test('the ticks: every course shown at once, kept through a search, and gone with the list they were set in', async t => {
  const h = await page(t, { courses: [...COURSES, TWO_TEACHERS[0]] });
  const all = h.$('caSelectAll'), { ticked } = h;
  assert.equal(h.$('caPicked').querySelector('button').id, 'caBulkAssign');
  await h.type(h.$('caSearch'), 'cs1');
  await h.tick(all);
  assert.deepEqual(ticked(), ['CS101', 'CS112'], 'only what is shown');
  await h.type(h.$('caSearch'), '');
  assert.equal(h.$('caPickedCount').textContent, '2');
  assert.deepEqual([all.checked, all.indeterminate], [false, true]);
  await h.tick(h.row("X'1").querySelector('input[name="pick"]'));
  assert.deepEqual([all.checked, all.indeterminate], [true, false]);
  await h.choose('CS');
  assert.deepEqual(ticked(), [], 'another department: the ticks do not go with it');
});

test('the instructor of several courses is never the first of several names', async t => {
  const h = await page(t);
  await h.tick(h.row('CS101').querySelector('input[name="pick"]'));
  await h.press(h.$('caBulkAssign'));
  assert.equal(words(h.$('caPopTitle')), say('Add an instructor to 1 course', 'إضافة مدرس إلى المقررات المحددة: 1'));
  assert.equal(options(h).length, 2, 'the active ones of the roster');
  h.key(h.$('caPopSearch'), 'Enter');
  await settle();
  assert.equal(h.posts.length, 0, 'several names: none is taken');
  await find(h, 'hala');
  assert.equal(options(h).length, 1);
  h.key(h.$('caPopSearch'), 'Enter');
  await settle();
  assert.deepEqual(h.posts.at(-1), { url: SET, body: { section: 'M', lists: [
    { ...its('CS101'), seen: 'v-none', instructors: [{ id: 1, max_sections: null }] },
  ] } });
  assert.equal(h.$('caPop').hidden, true);
  assert.equal(h.d.querySelectorAll('#caTable tbody input:checked').length, 0, 'what was done is not ticked any more');
});

/* Ticks these courses, opens the search of the ticked ones and chooses somebody. */
async function giveTicked(h, codes, id) {
  for (const code of codes) await h.tick(h.row(code).querySelector('input[name="pick"]'));
  await h.press(h.$('caBulkAssign'));
  await pick(h, id);
  await settle();
}
const SEVERAL = [...COURSES, course('CS301', 'Databases', { version: 'v-two',
  instructors: [{ id: 3, full_name: 'Dr Old Name', max_sections: 2 }, { id: 1, full_name: 'Dr Hala Omar', max_sections: null }] })];

test('the instructor of several courses joins those who teach them already, all in one save', async t => {
  const h = await page(t, { courses: SEVERAL });
  await giveTicked(h, ['CS101', "X'1", 'CS301'], 2);
  assert.equal(h.posts.length, 1, 'all of them or none');
  assert.deepEqual(h.posts[0].body, { section: 'M', lists: [
    { ...its('CS101'), seen: 'v-none', instructors: [{ id: 2, max_sections: null }] },
    { ...its("X'1"), seen: 'v-hala', instructors: [{ id: 1, max_sections: null }, { id: 2, max_sections: null }] },
    { ...its('CS301'), seen: 'v-two', instructors: [{ id: 3, max_sections: 2 }, { id: 1, max_sections: null }, { id: 2, max_sections: null }] },
  ] });
  assert.deepEqual(h.notices.at(-1), { type: 'success', text: say('Added to 3 courses', 'أُضيف إلى المقررات: 3') });
  assert.equal(h.$('caPickedCount').textContent, '0');
});

test('courses that somebody teaches already stay as they are, and who teaches all of them cannot be chosen', async t => {
  const h = await page(t, { courses: SEVERAL });
  await giveTicked(h, ['CS101', 'CS301'], 1);
  assert.deepEqual(h.posts.map(post => post.body.lists.map(one => one.course)), [[its('CS101').course]]);
  assert.equal(h.notices.at(-1).text, say('Added to 1 course', 'أُضيف إلى المقررات: 1'));
  await giveTicked(h, ["X'1", 'CS301'], 1);
  const [hala, other] = [1, 2].map(id => options(h).find(one => one.dataset.id === String(id)));
  assert.deepEqual([hala, other].map(one => one.getAttribute('aria-disabled')), ['true', 'false']);
  assert.equal(words(hala.querySelector('span')), say('Has these courses', 'لديه هذه المقررات'));
  assert.equal(h.posts.length, 1, 'nothing to save');
});

test('when one of the lists is another by now, none is saved, the lists are read again and the ticks stay', async t => {
  const server = liveServer(SEVERAL), h = await livePage(t, server), read = h.reads(COURSES_OF).length;
  server.courses[0].version = 'v-theirs';
  await giveTicked(h, ['CS101', "X'1"], 2);
  assert.deepEqual(h.notices.at(-1), { type: 'error', text: 'Changed meanwhile.' });
  assert.equal(h.reads(COURSES_OF).length, read + 1);
  assert.deepEqual(h.ticked(), ['CS101', "X'1"]);
  await h.press(h.$('caBulkAssign'));
  await pick(h, 2);
  await settle();
  assert.equal(h.notices.at(-1).type, 'success', 'the second try is of the lists as they are now');
});

test('the ticked courses are given to somebody: nothing takes away whom they have', async t => {
  const h = await page(t, { courses: [...COURSES, TWO_TEACHERS[0]] });
  await h.tick(h.$('caSelectAll'));
  assert.deepEqual([...h.$('caPicked').querySelectorAll('button, a')].map(one => one.id), ['caBulkAssign']);
  await h.press(h.$('caBulkAssign'));
  assert.equal(h.$('caPopFoot').hidden, true, 'nor in the search');
  assert.equal(h.posts.length, 0);
});

// ── The instructors of one course, and how many sections each takes ──
const TWO_TEACHERS = [course('CS112', 'Programming', { terms: { AI: [2] }, version: 'v-1',
  instructors: [{ id: 1, full_name: 'Dr Hala Omar', max_sections: 2 }, { id: 2, full_name: 'ابراهيم فتحي', max_sections: null }] })];
/* The same with the first of them alone, or with other ones after the first. */
const first = (...others) => ({ ...TWO_TEACHERS[0], instructors: [TWO_TEACHERS[0].instructors[0], ...others] });
const limitsPage = (t, courses = TWO_TEACHERS) => page(t, { courses });
const posted = (h, url) => h.posts.filter(post => post.url === url);
const lastSet = h => posted(h, SET).at(-1);
/* The instructors of the one list that a save has. */
const teachersIn = post => {
  assert.equal(post.body.lists.length, 1);
  return post.body.lists[0].instructors;
};
const limitBox = (h, id) => h.d.querySelector(`#caTable [data-ca-limit="${id}"]`);
const change = (h, field, value) => {
  field.value = value;
  field.dispatchEvent(new h.w.Event('change', { bubbles: true }));
};

test('a course shows every instructor with their limit, labelled by name and course', async t => {
  const h = await limitsPage(t), lines = [...h.d.querySelectorAll('#caTable tbody .ca-teacher')];
  assert.deepEqual(lines.map(line => line.querySelector('.ca-teacher-name').textContent), ['Dr Hala Omar', 'ابراهيم فتحي']);
  const limits = lines.map(line => line.querySelector('.ca-limit-input'));
  assert.deepEqual(limits.map(field => field.value), ['2', '']);
  assert.equal(limits[0].getAttribute('aria-label'), `${say('Max sections', 'حد الشعب')} — Dr Hala Omar — CS112`);
  assert.equal(limits[1].placeholder, say('Default', 'افتراضي'));
  assert.ok(words(h.$('caLimitsHelp')), 'the words about the limits are on the page');
  for (const field of limits) assert.equal(field.getAttribute('aria-describedby'), 'caLimitsHelp');
  assert.equal(h.d.querySelectorAll('#caTable tbody [data-ca-assign]').length, 1, 'one way to add another');
  assert.equal(words(h.d.querySelector('#caTable tbody [data-ca-assign]')), `${say('Add an instructor', 'إضافة مدرس')} — CS112`);
});

test('one more instructor: the whole list is sent, the new one last, the limits kept', async t => {
  const h = await limitsPage(t);
  await h.press(h.d.querySelector('#caTable [data-ca-assign]'));
  assert.equal(words(h.$('caPopTitle')), say('CS112: one more instructor', 'CS112: مدرس إضافي'));
  assert.equal(h.d.activeElement, h.$('caPopSearch'));
  await find(h, 'old');
  assert.equal(h.reads(LIST).at(-1), '/ops/instructors/list/?q=old&picker=1', 'the server looks among everybody');
  await pick(h, 3);
  assert.deepEqual(lastSet(h).body, { section: 'M', lists: [{
    ...its('CS112'), seen: 'v-1',
    instructors: [{ id: 1, max_sections: 2 }, { id: 2, max_sections: null }, { id: 3, max_sections: null }],
  }] });
});

test('whoever has the course already cannot be chosen for it again', async t => {
  const h = await limitsPage(t);
  await h.press(h.d.querySelector('#caTable [data-ca-assign]'));
  await find(h, 'hala');
  const [option] = options(h);
  assert.equal(option.getAttribute('aria-disabled'), 'true');
  assert.equal(words(option.querySelector('span')), say('Has this course', 'لديه هذا المقرر'));
  await pick(h, 1);
  h.key(h.$('caPopSearch'), 'Enter');
  await settle();
  assert.equal(lastSet(h), undefined);
});

test('another instructor in the place of one: the line keeps its place and its limit', async t => {
  const h = await limitsPage(t);
  await h.press(h.d.querySelector('[data-ca-who="1"]'));
  assert.equal(words(h.$('caPopTitle')), say('CS112, instead of Dr Hala Omar', 'CS112، بدلًا من Dr Hala Omar'));
  await find(h, 'old');
  await pick(h, 3);
  assert.deepEqual(teachersIn(lastSet(h)), [{ id: 3, max_sections: 2 }, { id: 2, max_sections: null }]);
});

test('the search goes away with Escape, a second press and a press elsewhere, and the keyboard goes back', async t => {
  const h = await limitsPage(t), name = h.d.querySelector('[data-ca-who="1"]'), pop = h.$('caPop');
  await h.press(name);
  assert.deepEqual([pop.hidden, name.getAttribute('aria-expanded')], [false, 'true']);
  h.key(h.$('caPopSearch'), 'Escape');
  assert.deepEqual([pop.hidden, name.getAttribute('aria-expanded'), h.d.activeElement === name], [true, 'false', true]);
  await h.press(name);
  await h.press(name);
  assert.equal(pop.hidden, true);
  await h.press(name);
  h.$('caPopResults').dispatchEvent(new h.w.Event('scroll'));
  assert.equal(pop.hidden, false, 'its own list may scroll');
  h.$('caSearch').dispatchEvent(new h.w.Event('pointerdown', { bubbles: true }));
  assert.equal(pop.hidden, true);
  assert.equal(h.posts.length, 0);
});

test('on a phone the search ends where the keyboard begins, also when the page is enlarged', async t => {
  const screen = Object.assign(new EventTarget(), { height: 844, scale: 1 });
  const h = await page(t, { screen });
  const ends = () => h.$('caPop').style.getPropertyValue('--seen');
  assert.equal(ends(), '', 'no keyboard yet');
  Object.assign(screen, { height: 420 });
  screen.dispatchEvent(new Event('resize'));
  assert.equal(ends(), '420px');
  Object.assign(screen, { height: 422, scale: 2 });
  screen.dispatchEvent(new Event('resize'));
  assert.equal(ends(), '844px', 'two fingers enlarge the page, and take nothing of the screen');
});

test('a limit that is changed is sent with the whole list; an empty one is no limit', async t => {
  const h = await limitsPage(t);
  change(h, limitBox(h, 2), '3');
  await settle();
  assert.deepEqual(teachersIn(lastSet(h)), [{ id: 1, max_sections: 2 }, { id: 2, max_sections: 3 }]);
  change(h, limitBox(h, 1), '');
  await settle();
  assert.deepEqual(teachersIn(lastSet(h)), [{ id: 1, max_sections: null }, { id: 2, max_sections: null }]);
});

test('a limit that is not a whole number from 1 to 99 is refused in the page and nothing is sent', async t => {
  const h = await limitsPage(t);
  for (const bad of ['0', '100', '-1', '2.5']) {
    change(h, limitBox(h, 2), bad);
    await settle();
  }
  assert.equal(lastSet(h), undefined);
  assert.equal(h.notices.filter(one => one.type === 'error').length, 4);
  assert.equal(limitBox(h, 2).value, '', 'the field shows what is stored again');
});

test('text a number field cannot read ("2e") is a mistake: the saved limit is kept and nothing is sent', async t => {
  const h = await limitsPage(t), first = limitBox(h, 1);
  // A browser reports '' as the value of a number field that holds unreadable text.
  Object.defineProperty(first, 'validity', { value: { badInput: true } });
  change(h, first, '');
  await settle();
  assert.equal(lastSet(h), undefined, 'the limit of 2 is not cleared');
  assert.equal(h.notices.filter(one => one.type === 'error').length, 1);
  assert.equal(limitBox(h, 1).value, '2', 'the field shows what is stored again');
});

test('without its first instructor a course keeps the rest in order, so the next is the first', async t => {
  const h = await limitsPage(t, [first({ id: 2, full_name: 'ابراهيم فتحي', max_sections: 3 }, { id: 3, full_name: 'Dr Old Name', max_sections: null })]);
  await h.press(h.d.querySelector('[data-ca-who="1"]'));
  await h.press(h.$('caPopRemove'));
  assert.deepEqual(teachersIn(lastSet(h)), [{ id: 2, max_sections: 3 }, { id: 3, max_sections: null }]);
});

test('the last instructor who is removed leaves the course without one', async t => {
  const h = await limitsPage(t, [first()]);
  await h.press(h.d.querySelector('[data-ca-who="1"]'));
  await h.press(h.$('caPopRemove'));
  assert.equal(h.posts.length, 1);
  assert.deepEqual(teachersIn(lastSet(h)), []);
});

test('Remove all leaves a course without anybody, at once; one instructor needs no such button', async t => {
  const h = await livePage(t, liveServer([TWO_TEACHERS[0], { ...first(), ...its('CS113'), course_code: 'CS113' }]));
  await h.press(h.row('CS113').querySelector('[data-ca-who="1"]'));
  assert.equal(h.$('caPopRemoveAll').hidden, true);
  await h.press(h.row('CS112').querySelector('[data-ca-who="2"]'));
  assert.equal(h.$('caPopRemoveAll').hidden, false);
  await h.press(h.$('caPopRemoveAll'));
  await settle();
  assert.equal(h.posts.length, 1);
  assert.deepEqual([lastSet(h).body.lists[0].course, teachersIn(lastSet(h))], [its('CS112').course, []]);
  assert.equal(h.confirms.length, 0);
  assert.deepEqual(['CS112', 'CS113'].map(code => h.row(code).querySelectorAll('[data-ca-who]').length), [0, 1]);
  assert.equal(h.d.activeElement, h.row('CS112').querySelector('[data-ca-assign]'), 'the keyboard goes on to who comes next');
});

test('who may only look sees the instructors, opens them, and can change nothing', async t => {
  const h = await page(t, { who: 'looks', may: false, courses: [...TWO_TEACHERS, ...MANY] });
  for (const gone of ['imCreateInstructor', 'caSelectAll']) assert.equal(h.$(gone), null, gone);
  assert.deepEqual([h.$('caPop').hidden, h.d.querySelector('.ca-head-limit').hidden], [true, true]);
  assert.equal(h.d.querySelector('#caTable :is(input, [data-ca-who], [data-ca-assign])'), null);
  assert.equal(h.d.querySelector('#caTable .table-group-row > th').colSpan, 2);
  await h.press(h.d.querySelector('#caTable [data-im-open="1"]'));
  assert.equal(words(h.$('imSideName')), 'Dr Hala Omar');
  assert.deepEqual(['imSideEdit', 'imSideRules', 'imSideFoot'].map(id => h.$(id).hidden), [true, true, true]);
  await h.press(h.$('imTabBtnRoster'));
  assert.equal(h.d.querySelector('#imInstructorTable [data-im-rules]'), null);
});

test('who chooses for one department and only looks at another has the ticks and the limits in the first alone', async t => {
  const h = await page(t, { who: 'looks', answer: url => (url.startsWith(COURSES_OF) ? { ok: true, may_change: url.includes('department=CS&'), courses: copy(TWO_TEACHERS) } : undefined) });
  const heads = () => [...h.$('caTable').tHead.rows[0].cells].map(one => one.className.split(' ').at(-1));
  const controls = () => h.d.querySelectorAll('#caTable tbody :is(input, [data-ca-who], [data-ca-assign])').length;
  assert.deepEqual([heads(), controls()], [['ca-c-code', 'ca-c-name', 'ca-c-term', 'ca-c-hours', 'ca-c-who'], 0]);
  await h.choose('CS');
  assert.deepEqual([heads(), controls()], [['pick', 'ca-c-code', 'ca-c-name', 'ca-c-term', 'ca-c-hours', 'ca-c-who'], 6]);
  await h.tick(h.$('caSelectAll'));
  assert.deepEqual(h.ticked(), ['CS112']);
  await h.choose('AIDS');
  assert.deepEqual([heads().length, controls()], [5, 0]);
});

// ── Saves run one at a time, and the list is drawn again in its place ──
function deferred() {
  let release;
  const promise = new Promise(resolve => { release = resolve; });
  return { promise, release };
}
/* A server that keeps what it is sent, and refuses a save when one of its lists is another by now.
 * `gates` holds the next saves until they are released, one promise each; `getGate` holds the reads
 * of the courses the same way. */
function liveServer(courses = [TWO_TEACHERS[0]]) {
  const server = { courses: copy(courses), gates: [], getGate: null, fail: false, getFail: false, saves: 1 };
  const courseOf = list => server.courses.find(one => one.course === list.course && one.students_of === list.students_of);
  const store = list => {
    const instructors = list.instructors.map(one => ({ id: one.id, full_name: NAMES[one.id], max_sections: one.max_sections }));
    Object.assign(courseOf(list), { instructors, version: `v-${++server.saves}` });
  };
  server.answer = async (url, opts) => {
    if (url.startsWith(COURSES_OF)) {
      if (server.getGate) await server.getGate.promise;
      return server.getFail ? { ok: false, error: { message: 'Down' } } : { ok: true, may_change: true, courses: copy(server.courses) };
    }
    if (url !== SET) return undefined;
    const gate = server.gates.shift();
    if (gate) await gate;
    if (server.fail) return { httpError: 503, ok: false, error: { message: 'Boom' } };
    const { lists } = JSON.parse(opts.body);
    if (lists.some(list => list.seen !== courseOf(list).version)) return { httpError: 409, ok: false, error: { code: 'STALE', message: 'Changed meanwhile.' } };
    lists.forEach(store);
    return { ok: true };
  };
  return server;
}
const livePage = (t, server) => page(t, { answer: server.answer });
const setPosts = h => posted(h, SET);

test('two limits changed before the first save is back are sent in order, the second with the first', async t => {
  const server = liveServer(), h = await livePage(t, server), gate = deferred();
  server.gates.push(gate.promise);
  change(h, limitBox(h, 1), '3');
  await settle();
  assert.equal(setPosts(h).length, 1);
  change(h, limitBox(h, 2), '4');   // the first save has not answered yet
  await settle();
  assert.equal(setPosts(h).length, 1, 'the second waits for the first');
  gate.release();
  await settle();
  await settle();
  const posts = setPosts(h);
  assert.equal(posts.length, 2);
  assert.deepEqual(teachersIn(posts[0]), [{ id: 1, max_sections: 3 }, { id: 2, max_sections: null }]);
  assert.deepEqual(teachersIn(posts[1]), [{ id: 1, max_sections: 3 }, { id: 2, max_sections: 4 }], 'built after the first save, not before it');
  assert.deepEqual([limitBox(h, 1).value, limitBox(h, 2).value], ['3', '4']);
});

test('the list that comes after a save keeps the field somebody types in, with its text', async t => {
  const server = liveServer(), h = await livePage(t, server);
  server.getGate = deferred();
  const other = limitBox(h, 2);
  change(h, limitBox(h, 1), '4');
  await settle();            // saved; the new list is still on its way
  other.focus();
  other.value = '5';         // typed, and not finished
  server.getGate.release();
  await settle();
  const now = limitBox(h, 2);
  assert.ok(now !== other, 'the table was drawn again');
  assert.equal(h.d.activeElement, now);
  assert.equal(now.value, '5');
  assert.equal(limitBox(h, 1).value, '4');
});

test('after a save the keyboard returns to the field only when nothing else has it', async t => {
  const h = await livePage(t, liveServer());
  change(h, limitBox(h, 1), '3');
  await settle();
  assert.equal(h.d.activeElement, limitBox(h, 1), 'nothing had the keyboard');
  h.$('caSearch').focus();
  change(h, limitBox(h, 2), '4');
  await settle();
  assert.equal(h.d.activeElement, h.$('caSearch'), 'the search keeps it');
});

test('after somebody is chosen the keyboard goes on to the new name, and after a removal to what is left', async t => {
  const h = await livePage(t, liveServer([TWO_TEACHERS[0], COURSES[0]]));
  await h.press(h.row('CS101').querySelector('[data-ca-assign]'));
  await pick(h, 1);
  await settle();
  assert.equal(h.d.activeElement, h.row('CS101').querySelector('[data-ca-who="1"]'));
  await h.press(h.row('CS112').querySelector('[data-ca-who="1"]'));
  await h.press(h.$('caPopRemove'));
  await settle();
  assert.equal(h.d.activeElement, h.row('CS112').querySelector('[data-ca-who="2"]'));
});

test('a course that was just given somebody stays in sight among those without an instructor', async t => {
  const h = await livePage(t, liveServer([TWO_TEACHERS[0], COURSES[0]]));
  await h.tick(h.$('caOnlyNobody'));
  await h.press(h.row('CS101').querySelector('[data-ca-assign]'));
  await pick(h, 1);
  await settle();
  assert.deepEqual(h.codes(), ['CS101']);
  assert.equal(h.$('caNobodyCount').textContent, '0');
  await h.type(h.$('caSearch'), '');
  assert.deepEqual(h.shown('caTable'), [], 'the next question is asked afresh');
  assert.equal(words(h.$('imTabAssignments').querySelector('.empty-title')), say('Every course has an instructor', 'لكل مقرر مدرس'));
});

test('the list stays on the screen while the new one is on its way', async t => {
  const server = liveServer(), h = await livePage(t, server);
  server.getGate = deferred();
  change(h, limitBox(h, 1), '3');
  await settle();            // the save is done, the read is not
  assert.equal(h.$('imTabAssignments').querySelector('.empty-state').hidden, true);
  assert.equal(h.d.querySelectorAll('#caTable tbody .ca-teacher').length, 2);
  server.getGate.release();
  await settle();
  assert.equal(limitBox(h, 1).value, '3');
});

test('a save that fails is said, and the field shows what is stored', async t => {
  const server = liveServer(), h = await livePage(t, server);
  server.fail = true;
  limitBox(h, 2).focus();
  change(h, limitBox(h, 2), '4');
  await settle();
  assert.equal(h.notices.filter(one => one.type === 'error').at(-1).text, 'Boom');
  assert.equal(limitBox(h, 2).value, '', 'the typed 4 is gone: the server holds none');
  assert.equal(limitBox(h, 1).value, '2');
  server.fail = false;
  change(h, limitBox(h, 1), '3');   // the next save still runs
  await settle();
  assert.deepEqual(teachersIn(setPosts(h).at(-1)), [{ id: 1, max_sections: 3 }, { id: 2, max_sections: null }]);
});

test('a list that somebody else has changed is not saved over: theirs is shown, and the next change works', async t => {
  const server = liveServer(), h = await livePage(t, server);
  Object.assign(server.courses[0], first({ id: 3, full_name: 'Dr Old Name', max_sections: null }), { version: 'v-theirs' });
  change(h, limitBox(h, 1), '5');
  await settle();
  await settle();
  assert.equal(h.notices.filter(one => one.type === 'error').at(-1).text, 'Changed meanwhile.');
  assert.equal(limitBox(h, 2), null, 'whom they took off is gone');
  assert.deepEqual([limitBox(h, 1).value, limitBox(h, 3).value], ['2', ''], 'and nothing was saved over');
  change(h, limitBox(h, 1), '5');
  await settle();
  await settle();
  assert.deepEqual(teachersIn(setPosts(h).at(-1)), [{ id: 1, max_sections: 5 }, { id: 3, max_sections: null }]);
  assert.equal(limitBox(h, 1).value, '5');
});

test('the instructor of several courses joins the lists as they are by now, also after a read that failed', async t => {
  const server = liveServer([first()]), h = await livePage(t, server);
  server.getFail = true;
  change(h, limitBox(h, 1), '3');   // saved; the list on the screen still holds 2
  await settle();
  await giveTicked(h, ['CS112'], 2);
  assert.equal(setPosts(h).length, 1, 'nothing is added to lists that may be out of date');
  server.getFail = false;
  await giveTicked(h, ['CS112'], 2);
  await settle();
  assert.deepEqual(teachersIn(setPosts(h).at(-1)), [{ id: 1, max_sections: 3 }, { id: 2, max_sections: null }]);
});

test('when the new list does not come, the next save reads it first and does not undo the save before', async t => {
  const server = liveServer(), h = await livePage(t, server);
  server.getFail = true;
  change(h, limitBox(h, 1), '3');   // saved; the list on the screen still holds 2
  await settle();
  assert.equal(setPosts(h).length, 1);
  server.getFail = false;
  change(h, limitBox(h, 2), '4');
  await settle();
  await settle();
  assert.deepEqual(teachersIn(setPosts(h).at(-1)), [{ id: 1, max_sections: 3 }, { id: 2, max_sections: 4 }], 'the first save is kept');
  assert.deepEqual([limitBox(h, 1).value, limitBox(h, 2).value], ['3', '4']);
});

test('while the list cannot be read a change is not sent, and the field shows what is stored', async t => {
  const server = liveServer(), h = await livePage(t, server);
  server.getFail = true;
  change(h, limitBox(h, 1), '3');
  await settle();
  limitBox(h, 2).focus();
  change(h, limitBox(h, 2), '4');   // the read before this save fails again
  await settle();
  assert.equal(setPosts(h).length, 1, 'no list is built from one that may be out of date');
  assert.equal(limitBox(h, 2).value, '', 'the typed 4 is gone: it was not saved');
  assert.equal(h.notices.filter(one => one.type === 'error').length, 2, 'each failed read is said once');
});

test('a field with the keyboard that nobody typed in takes the new value', async t => {
  const server = liveServer([TWO_TEACHERS[0], course('CS113', 'Programming II', { version: 'v-old', instructors: [{ id: 3, full_name: 'Dr Old Name', max_sections: null }] })]);
  const h = await livePage(t, server);
  server.courses[1].instructors[0].max_sections = 5;   // changed elsewhere since the page came
  limitBox(h, 3).focus();
  change(h, limitBox(h, 1), '3');
  await settle();
  assert.equal(h.d.activeElement, limitBox(h, 3), 'the keyboard stays where it was');
  assert.equal(limitBox(h, 3).value, '5', 'not the blank from before');
});

test('a choice that waits is dropped when another department is opened, and its search goes away', async t => {
  const server = liveServer(), h = await livePage(t, server), gate = deferred();
  server.gates.push(gate.promise);
  change(h, limitBox(h, 1), '3');   // held by the server
  await settle();
  await h.press(h.d.querySelector('#caTable [data-ca-assign]'));
  await find(h, 'old');
  await pick(h, 3);                 // waits for the save before it
  await h.press(h.d.querySelector('#caTable [data-ca-assign]'));
  await h.choose('CS');
  assert.equal(h.$('caPop').hidden, true);
  gate.release();
  await settle();
  await settle();
  assert.equal(setPosts(h).length, 1, 'what was meant for the first list is not sent for the other one');
});

test('the instructor of several courses is dropped when another department is opened before its turn', async t => {
  const server = liveServer([first()]), h = await livePage(t, server), gate = deferred();
  server.gates.push(gate.promise);
  change(h, limitBox(h, 1), '3');   // held by the server
  await settle();
  await giveTicked(h, ['CS112'], 2);   // waits for it
  await h.choose('CS');
  gate.release();
  await settle();
  await settle();
  assert.equal(setPosts(h).length, 1);
  assert.equal(h.notices.some(one => one.type === 'warning'), false, 'nor is anything said of the other department');
});
