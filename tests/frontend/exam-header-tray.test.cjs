/*
 * The page's bar (docs/EXAM-TIMETABLE-UI.md): the open timetable's name, the
 * saved ones to switch to with its size and save time, the Improve and Export
 * menus, and what is unsaved with the way to drop it. Executed through
 * tests/test_exam_frontend_interactions.py in English and in Arabic; the
 * unmodified page scripts and the shared menus (ux-controls.js) run against
 * fake HTTP answers only. Focus is kept as a browser keeps it: a hidden,
 * inert or disabled element cannot take it, and one that becomes so drops it.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const vm = require('node:vm');
const { JSDOM, VirtualConsole } = require('jsdom');

assert.ok(process.env.EXAM_TEST_HTML, 'Run through pytest tests/test_exam_frontend_interactions.py');
const template = fs.readFileSync(process.env.EXAM_TEST_HTML, 'utf8');
const language = process.env.EXAM_TEST_LANGUAGE;
const AR = language === 'ar';
const read = name => fs.readFileSync(path.join(__dirname, '../../static/js', name), 'utf8');
// In the page's order: base.html's shared scripts and menus, then the page's own.
const SOURCES = ['shared-utils.js', 'icons.js', 'ux-controls.js', 'exam-review.js'].map(name => [name, read(name)]);
const PAGE = read('page-exam-timetable.js');
const EXPORTER = read('exam-student-export.js');
const settle = () => new Promise(resolve => setImmediate(resolve));
const settled = async (times = 6) => { for (let i = 0; i < times; i++) await settle(); };
const text = node => (node?.textContent || '').replace(/\s+/g, ' ').trim();

const DAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu'];
const PERIODS = ['08:00-10:00', '10:30-12:30', '13:00-15:00'];
const COURSES = [
  { course_code: 'AI212', source_course_code: 'AI212', course_name: 'MACHINE LEARNING', course_identity: 'ai212-ml', enrolled_count: 40, credit_hours: 3, programs: ['AI'] },
  { course_code: 'CS111', source_course_code: 'CS111', course_name: 'Fundamentals of Programming', course_identity: 'cs111-fundamentals', enrolled_count: 31, credit_hours: 3, programs: ['CS'] },
  { course_code: 'IS201', source_course_code: 'IS201', course_name: 'Databases', course_identity: 'is201-db', enrolled_count: 22, credit_hours: 3, programs: ['IS'] },
  { course_code: 'MATH101', source_course_code: 'MATH101', course_name: 'Calculus I', course_identity: 'math101-calc', enrolled_count: 27, credit_hours: 4, programs: ['AI', 'CS'] },
];
const PLACES = { AI212: ['Sun', PERIODS[0]], CS111: ['Mon', PERIODS[1]], IS201: ['Tue', PERIODS[2]], MATH101: ['Wed', PERIODS[0]] };
const RUN_ID = 23;

function savedRun() {
  const slots = DAYS.flatMap(day => PERIODS.map(period => ({ day, period })));
  slots.forEach((slot, index) => { slot.index = index; });
  const schedule = COURSES.map(course => {
    const [day, period] = PLACES[course.course_code];
    return { ...course, day, period, slot_index: slots.findIndex(slot => slot.day === day && slot.period === period), rooms: [] };
  });
  return {
    ok: true, run_id: RUN_ID, run_revision: 0, label: 'Spring finals', primary_status: 'clean', status_flags: [],
    input_fingerprint: 'header-inputs', enrollment_source: 'scraper_timetable', exam_term: '1448/1', running_term: '1448/1', assign_rooms: true,
    // No zone: read as local time, the way the page shows it.
    created_at: '2026-11-29T08:00:00', saved_at: '2026-11-30T09:05:00',
    courses: schedule.map(entry => entry.course_code), courses_count: schedule.length, students_count: 120,
    schedule, slots, enrollment_scope: { programs: ['AI', 'CS', 'IS'], sections: ['F', 'M'] },
    credit_map: Object.fromEntries(schedule.map(entry => [entry.course_code, entry.credit_hours])),
    pinned: [], linked_exams: [],
    qa: {
      max_per_day: 2, conflict_count: 0, students_over_limit_per_day: 0, multi_exam_day_students: 0,
      max_exams_per_day_per_student: 1, max_credit_load_per_day: 4, heavy_day_students: 0, slots_used: 4,
      same_slot_conflicts: [], bucket_day_violations: [], overload_details: [], heavy_day_details: [], same_day_exam_pairs: [],
      rooms: {
        rooms_used: 4, avg_utilization: 0.8, total_demand: 120, total_capacity_used: 150,
        unassigned_room_sections: [], room_double_bookings: [], invigilators_per_day: {},
        invigilators_total: 8, invigilators_total_M: 4, invigilators_total_F: 4,
      },
    },
  };
}

const reply = (data, status = 200) => ({ ok: status < 400, status, json: async () => data });
// An answer the test releases when it chooses.
function hold() {
  let release;
  const promise = new Promise(resolve => { release = resolve; });
  return { promise, release };
}

// The page, courses loaded and no timetable open yet. `total` saved timetables
// exist; `confirm` answers the page's questions in turn (yes once they run out).
async function page(t, { run = savedRun(), total = 1234, confirm = [], onRequest = null } = {}) {
  const errors = [];
  const virtualConsole = new VirtualConsole();
  virtualConsole.on('jsdomError', error => errors.push(error));
  const dom = new JSDOM(template, { url: 'http://exam.test/exam-timetable/', runScripts: 'outside-only', virtualConsole });
  const { window } = dom;
  t.after(() => { window.close(); assert.deepEqual(errors.map(error => error.message), []); });
  window.localStorage.setItem('exam-timetable-live-update', 'off');
  const asked = [];
  const answers = [...confirm];
  window.notify = { error() {}, success() {} };
  window.dlg = { confirm: async options => { asked.push(options); return answers.length ? answers.shift() : true; }, prompt: async () => false };
  window.HTMLElement.prototype.scrollIntoView = function () {};
  // Focus as a browser keeps it (jsdom keeps it anywhere): not on a hidden,
  // inert or disabled element, nor inside a closed menu or a closed
  // disclosure (its summary aside); a focused element that becomes so drops it.
  const unfocusable = element => {
    if (!element.isConnected || element.disabled === true) return true;
    if (element.closest('[hidden], .d-none, dialog:not([open]), fieldset[disabled]')) return true;
    const closed = element.closest('details:not([open])');
    if (closed && !closed.querySelector(':scope > summary')?.contains(element)) return true;
    for (let node = element; node; node = node.parentElement) {
      if (node.inert === true || node.style?.display === 'none') return true;
    }
    return false;
  };
  const focus = window.HTMLElement.prototype.focus;
  window.HTMLElement.prototype.focus = function (...args) {
    return unfocusable(this) ? undefined : focus.apply(this, args);
  };
  const active = Object.getOwnPropertyDescriptor(window.Document.prototype, 'activeElement');
  Object.defineProperty(window.document, 'activeElement', {
    configurable: true,
    get() {
      const at = active.get.call(this);
      if (at && at !== this.body && unfocusable(at)) {
        at.blur();
        return active.get.call(this);
      }
      return at;
    },
  });
  Object.defineProperty(window.document, 'hidden', { configurable: true, get: () => false });
  Object.defineProperty(window.document, 'visibilityState', { configurable: true, get: () => 'visible' });
  const requests = [];
  window.fetch = async (url, options = {}) => {
    requests.push({ url, ...options });
    if (onRequest) {
      const answered = await onRequest(url, options);
      if (answered !== undefined) return answered;
    }
    if (url === '/ops/exam-timetable/filters/') return reply({ ok: true, programs: run.enrollment_scope.programs, sections: run.enrollment_scope.sections });
    if (url.startsWith('/ops/exam-timetable/list/')) {
      const runs = total ? [{ id: RUN_ID, label: run.label }, { id: RUN_ID + 1, label: 'Autumn finals' }] : [];
      return reply({ ok: true, runs, total, total_pages: Math.max(1, Math.ceil(total / 10)), page: 1 });
    }
    // A fresh copy each time: the page edits what it is given.
    if (url === `/ops/exam-timetable/${RUN_ID}/`) return reply(JSON.parse(JSON.stringify(run)));
    if (url === '/ops/exam-timetable/preview-courses/') return reply({ ok: true, term: '1448/1', courses: COURSES });
    if (String(url).split('?')[0] === '/ops/exam-timetable/jobs/active/') return reply({ ok: true, job: null });
    const error = new Error(`Unexpected HTTP request: ${url}`);
    errors.push(error);
    throw error;
  };
  window.__examJobPoll = { first: 0, quick: 0, steady: 0, slow: 0, slowAfter: 0, announce: 0, reveal: 0, stall: 0, minShown: 0, backoff: [0, 0, 0, 0], timeout: 2000, checkRetry: 30 };
  window.__examCardClickDelay = 0;
  window.__examStudentExportTiming = { debounce: 0, revoke: 0, busy: [0, 0] };
  const context = dom.getInternalVMContext();
  SOURCES.forEach(([filename, code]) => vm.runInContext(code, context, { filename }));
  vm.runInContext(`const LANGUAGE_CODE = ${JSON.stringify(language)};\n${PAGE}`, context, { filename: 'page-exam-timetable.js' });
  vm.runInContext(EXPORTER, context, { filename: 'exam-student-export.js' });
  const $ = id => window.document.getElementById(id);
  await settle();
  $('loadCoursesBtn').click();
  await settled();
  const open = async () => {
    $('historyList').querySelector('.et-run-info').click();
    await settled(10);
  };
  const cell = (day, period) => Array.from($('schedGrid').querySelectorAll('td[data-day]'))
    .find(item => item.dataset.day === day && item.dataset.period === period);
  const drop = (code, day, period) => {
    const target = cell(day, period);
    assert.ok(target, `no cell ${day} ${period}`);
    for (const type of ['dragover', 'drop']) {
      const event = new window.Event(type, { bubbles: true, cancelable: true });
      Object.defineProperty(event, 'dataTransfer', { value: { dropEffect: 'none', effectAllowed: 'move', setData() {}, getData: () => code } });
      target.dispatchEvent(event);
    }
  };
  const place = code => {
    const home = $('schedGrid').querySelector(`.et-course[data-course="${code}"]`)?.closest('td[data-day]');
    return home ? [home.dataset.day, home.dataset.period] : null;
  };
  const key = (element, name, init = {}) => {
    const event = new window.KeyboardEvent('keydown', { key: name, bubbles: true, cancelable: true, ...init });
    element.dispatchEvent(event);
    return event;
  };
  const pointer = element => element.dispatchEvent(new window.Event('pointerdown', { bubbles: true, cancelable: true }));
  const focusOut = (from, to) => from.dispatchEvent(new window.FocusEvent('focusout', { bubbles: true, relatedTarget: to }));
  const type = (id, value) => {
    $(id).value = value;
    $(id).dispatchEvent(new window.Event('input', { bubbles: true }));
  };
  const menuOpen = id => $(id).style.display !== 'none';
  const runFetches = () => requests.filter(request => request.url === `/ops/exam-timetable/${RUN_ID}/`).length;
  return { window, $, requests, asked, open, cell, drop, place, key, pointer, focusOut, type, menuOpen, runFetches };
}

const TEXT = AR ? {
  newTitle: 'جدول جديد', saved: 'الجداول المحفوظة', meta: '4 مقررات، 120 طالباً، حُفظ في 2026-11-30 09:05',
  unsaved: ['تغيير واحد لم يُحفظ', 'تغييران لم يُحفظا', '3 تغييرات لم تُحفظ'], unsavedAny: 'تغييرات لم تُحفظ',
  term: 'الفصل 1448/1، والفصل الجاري 1448/2', discard: 'تجاهل التغييرات غير المحفوظة؟',
  saveFirst: 'توجد تغييرات غير محفوظة. احفظ التغييرات أو حسّن الجدول قبل التصدير.',
} : {
  newTitle: 'New timetable', saved: 'Saved timetables', meta: '4 courses, 120 students, saved 2026-11-30 09:05',
  unsaved: ['1 unsaved change', '2 unsaved changes', '3 unsaved changes'], unsavedAny: 'Unsaved changes',
  term: 'Term 1448/1, the running term is 1448/2', discard: 'Discard unsaved changes?',
  saveFirst: 'Unsaved changes. Save changes or Optimize before exporting.',
};

// ── The header ───────────────────────────────────────────────

test('with no timetable open, the bar names a new one and counts the saved ones', async t => {
  const ui = await page(t);
  // The page has one heading: the way to a new timetable, then the open one's name.
  assert.equal(ui.window.document.querySelectorAll('h1').length, 1);
  assert.ok(ui.$('examRunTitle').closest('h1'));
  assert.equal(ui.$('examRunTitle').closest('h1').querySelector('a').getAttribute('href'), '/exam-timetable/');
  assert.equal(text(ui.$('examRunTitle')), TEXT.newTitle);
  assert.equal(ui.$('examRunSummary').hidden, true, 'no timetable to describe');
  assert.equal(ui.$('examTabLine').hidden, true, 'nor views of one');
  assert.equal(ui.$('examRunActions').hidden, true, 'nothing to act on yet');
  assert.equal(ui.$('examSavedCount').hidden, false);
  assert.equal(text(ui.$('examSavedCount')), '1,234');
  assert.equal(text(ui.$('examHistorySummary')), `${TEXT.saved} 1,234`, 'said as two words, never run together');
});

test('with none saved, the saved timetables show no count', async t => {
  const ui = await page(t, { total: 0 });
  assert.equal(ui.$('examSavedCount').hidden, true);
});

test('an open timetable gives its name, its size and when it was saved; renamed, its new name at once', async t => {
  const ui = await page(t);
  await ui.open();
  assert.equal(text(ui.$('examRunTitle')), 'Spring finals');
  assert.equal(ui.$('examRunSummary').hidden, false);
  assert.equal(text(ui.$('examRunSummary')), TEXT.meta);
  assert.equal(ui.$('examTabLine').hidden, false);
  const when = ui.$('examRunSummary').querySelector('bdi');
  assert.equal(when.dir, 'ltr', 'the date and time read in order in Arabic too');
  assert.equal(when.textContent, '2026-11-30 09:05');
  assert.equal(ui.$('examRunActions').hidden, false);
  assert.equal(ui.$('examImproveAnchor').hidden, false);
  assert.equal(ui.$('examChangesTray').hidden, true, 'nothing unsaved');
  // Renamed in the setup: the bar follows, and says something is unsaved,
  // with no change on the board to count.
  ui.type('etLabel', 'Spring finals (draft)');
  assert.equal(text(ui.$('examRunTitle')), 'Spring finals (draft)');
  assert.equal(ui.$('examChangesTray').hidden, false);
  assert.equal(text(ui.$('examTrayTitle')), TEXT.unsavedAny);
  // Cleared, it keeps the saved name rather than none.
  ui.type('etLabel', '  ');
  assert.equal(text(ui.$('examRunTitle')), 'Spring finals');
  ui.type('etLabel', 'Spring finals');
  assert.equal(ui.$('examChangesTray').hidden, true, 'as saved again');
});

test('one course for two students: the singular, and in Arabic the dual', async t => {
  const run = savedRun();
  run.schedule = run.schedule.slice(0, 1);
  run.courses = run.courses.slice(0, 1);
  run.courses_count = 1;
  run.students_count = 2;
  const ui = await page(t, { run });
  await ui.open();
  assert.equal(text(ui.$('examRunSummary')), AR ? 'مقرر واحد، طالبان، حُفظ في 2026-11-30 09:05' : '1 course, 2 students, saved 2026-11-30 09:05');
});

test('a timetable with no exams on its board has nothing to improve', async t => {
  const run = savedRun();
  Object.assign(run, { schedule: [], courses: [], courses_count: 0, students_count: 0, credit_map: {} });
  const ui = await page(t, { run });
  await ui.open();
  assert.equal(ui.$('examRunActions').hidden, false, 'its exports are still there');
  assert.equal(ui.$('examImproveAnchor').hidden, true);
});

test('the saved timetables close on Escape, a click or focus elsewhere and on opening one, never under their own dialogs', async t => {
  const ui = await page(t);
  const doc = ui.window.document;
  const details = ui.$('examHistoryDetails');
  const summary = ui.$('examHistorySummary');
  const row = ui.$('historyList').querySelector('.et-run-info');
  // Escape, from anywhere in the list: closed, the keyboard on its button.
  details.open = true;
  row.focus();
  assert.equal(doc.activeElement, row);
  const escape = ui.key(row, 'Escape');
  assert.equal(details.open, false);
  assert.equal(escape.defaultPrevented, true);
  assert.equal(doc.activeElement, summary);
  // Closed, Escape is left to the page.
  assert.equal(ui.key(summary, 'Escape').defaultPrevented, false);
  // A pointer elsewhere closes it; in the list, it does not.
  details.open = true;
  ui.pointer(ui.$('historyList'));
  assert.equal(details.open, true);
  ui.pointer(doc.body);
  assert.equal(details.open, false);
  // Focus going out closes it; leaving the window does not.
  details.open = true;
  row.focus();
  ui.focusOut(row, null);
  assert.equal(details.open, true);
  ui.focusOut(row, ui.$('loadCoursesBtn'));
  assert.equal(details.open, false);
  // A dialog opened from it (Copy, Delete) keeps it open under the dialog.
  details.open = true;
  const dialog = doc.createElement('div');
  dialog.setAttribute('role', 'dialog');
  dialog.setAttribute('aria-modal', 'true');
  const inDialog = doc.createElement('button');
  dialog.append(inDialog);
  doc.body.append(dialog);
  ui.focusOut(row, inDialog);
  ui.pointer(inDialog);
  assert.equal(details.open, true);
  dialog.remove();
  // Opening a timetable closes it and takes the keyboard to the board.
  await ui.open();
  assert.equal(details.open, false);
  assert.equal(doc.activeElement, ui.$('examEditHeading'));
});

// ── The term ─────────────────────────────────────────────────

// The courses just loaded are of `term`: the one running by now.
const running = term => async url => (url === '/ops/exam-timetable/preview-courses/'
  ? reply({ ok: true, term, courses: COURSES }) : undefined);
const controls = ui => Array.from(ui.window.document.querySelectorAll('.page-header button, .page-header a, #examTabLine button, #examTabLine a, #etResults button, #etResults a'),
  item => [item.id || text(item), Boolean(item.closest('[hidden], .d-none')), item.disabled, item.getAttribute('aria-disabled')]);

test('an opened timetable of another term says so in one line and keeps every action; a new one is of the running term', async t => {
  const same = await page(t);
  await same.open();
  assert.equal(same.$('examRunTerm').hidden, true, 'its own term is running: nothing to say');
  assert.equal(text(same.$('examCoursesTerm')), '1448/1');
  const ui = await page(t, { run: { ...savedRun(), running_term: '1448/2' }, onRequest: running('1448/2') });
  assert.equal(text(ui.$('examCoursesTerm')), '1448/2');
  assert.equal(ui.$('examRunTerm').hidden, true, 'no timetable is open');
  await ui.open();
  assert.equal(ui.$('examRunTerm').hidden, false);
  assert.equal(text(ui.$('examRunTerm')), TEXT.term);
  assert.equal(text(ui.$('examCoursesTerm')), '1448/1', 'the setup lists the courses of this timetable');
  assert.ok(controls(same).length > 20);
  assert.deepEqual(controls(ui), controls(same), 'nothing is taken away from it');
  ui.drop('AI212', 'Thu', PERIODS[0]);
  assert.equal(text(ui.$('examRunTerm')), TEXT.term, 'edited, it is still of its term');
  // Load Courses starts a new timetable: of the running term.
  ui.$('loadCoursesBtn').click();
  await settled();
  assert.equal(text(ui.$('examRunTitle')), TEXT.newTitle);
  assert.equal(ui.$('examRunTerm').hidden, true);
  assert.equal(text(ui.$('examCoursesTerm')), '1448/2');
});

test('on a page opened before the term changed, a new timetable is of the term that runs by now', async t => {
  const ui = await page(t, { run: { ...savedRun(), running_term: '1448/2' }, onRequest: running('1448/1') });
  assert.equal(text(ui.$('examCoursesTerm')), '1448/1');
  await ui.open();
  // Other students are chosen: the timetable is put away, and no courses are loaded yet.
  const chip = ui.$('progList').querySelector('input');
  chip.checked = !chip.checked;
  chip.dispatchEvent(new ui.window.Event('change', { bubbles: true }));
  await settled();
  assert.equal(text(ui.$('examRunTitle')), TEXT.newTitle);
  assert.equal(text(ui.$('examCoursesTerm')), '1448/2');
});

test('a timetable that does not say its term is given none', async t => {
  const ui = await page(t, { run: { ...savedRun(), exam_term: '' } });
  await ui.open();
  assert.equal(ui.$('examRunTerm').hidden, true);
  assert.equal(text(ui.$('examCoursesTerm')), '—');
});

// ── The menus ────────────────────────────────────────────────

test('the Export menu: the keyboard reaches an export that waits, which says why and does nothing', async t => {
  const ui = await page(t);
  await ui.open();
  const doc = ui.window.document;
  const trigger = ui.$('examExportBtn');
  const [excel, department, student] = ['exportXlsx', 'departmentFilesBtn', 'examStudentDataBtn'].map(ui.$);
  const reason = item => item.querySelector('[data-menu-reason]');
  // Ready: nothing to say.
  for (const item of [excel, department, student]) assert.equal(reason(item).hidden, true, item.id);
  assert.equal(excel.getAttribute('aria-disabled'), 'false');
  assert.equal(excel.getAttribute('href'), `/ops/exam-timetable/${RUN_ID}/export.xlsx`);
  // A move makes every export wait, and each says why under its name - and
  // to a screen reader, as its description.
  ui.drop('AI212', 'Thu', PERIODS[0]);
  await settled();
  assert.deepEqual(ui.place('AI212'), ['Thu', PERIODS[0]]);
  assert.equal(excel.getAttribute('aria-disabled'), 'true');
  assert.equal(excel.hasAttribute('href'), false);
  assert.equal(department.disabled, true);
  assert.equal(student.getAttribute('aria-disabled'), 'true');
  for (const item of [excel, department, student]) {
    assert.equal(reason(item).hidden, false, item.id);
    assert.equal(reason(item).textContent, TEXT.saveFirst, item.id);
    assert.equal(ui.$(item.getAttribute('aria-describedby')).textContent, TEXT.saveFirst, item.id);
  }
  // The keyboard reaches the two that wait; Department files, disabled, it passes.
  trigger.focus();
  ui.key(trigger, 'ArrowDown');
  assert.equal(ui.menuOpen('examExportMenu'), true);
  assert.equal(trigger.getAttribute('aria-expanded'), 'true');
  assert.equal(doc.activeElement, excel);
  ui.key(excel, 'ArrowDown');
  assert.equal(doc.activeElement, student);
  ui.key(student, 'ArrowDown');
  assert.equal(doc.activeElement, excel, 'round again');
  // Chosen, Student data does nothing: the menu stays open with the keyboard
  // on it, and no dialog opens.
  student.focus();
  const asked = ui.requests.length;
  student.click();
  await settled();
  assert.equal(ui.menuOpen('examExportMenu'), true);
  assert.equal(doc.activeElement, student);
  assert.equal(ui.$('examStudentExportDialog').open, false);
  assert.equal(ui.requests.length, asked, 'nothing asked of the server');
  // Escape closes it, back on Export.
  ui.key(student, 'Escape');
  assert.equal(ui.menuOpen('examExportMenu'), false);
  assert.equal(doc.activeElement, trigger);
  // Chosen, Excel downloads nothing: the page says why and points to Save.
  ui.key(trigger, 'ArrowDown');
  const click = new ui.window.MouseEvent('click', { bubbles: true, cancelable: true });
  excel.dispatchEvent(click);
  assert.equal(click.defaultPrevented, true, 'no download');
  assert.equal(ui.$('etStatus').textContent, TEXT.saveFirst);
  assert.equal(doc.activeElement, ui.$('saveLoadedBtn'));
  // Undone, every export is ready again and says nothing.
  ui.$('undoExamBtn').click();
  await settled();
  assert.deepEqual(ui.place('AI212'), PLACES.AI212);
  for (const item of [excel, department, student]) {
    assert.equal(reason(item).hidden, true, `${item.id} ready again`);
    assert.equal(reason(item).textContent, '', `${item.id} ready again`);
  }
  assert.equal(excel.getAttribute('aria-disabled'), 'false');
  assert.equal(department.disabled, false);
  assert.equal(student.getAttribute('aria-disabled'), 'false');
});

test('the keyboard passes over an export the page hides', async t => {
  const ui = await page(t);
  await ui.open();
  const doc = ui.window.document;
  const trigger = ui.$('examExportBtn');
  const [department, student] = ['departmentFilesBtn', 'examStudentDataBtn'].map(ui.$);
  // The page hides Excel as it does with no saved run on the board (d-none).
  ui.$('exportXlsx').classList.add('d-none');
  trigger.focus();
  ui.key(trigger, 'ArrowDown');
  assert.equal(ui.menuOpen('examExportMenu'), true);
  assert.equal(doc.activeElement, department, 'opened on the first it can reach');
  ui.key(department, 'ArrowUp');
  assert.equal(doc.activeElement, student, 'round the other way, past it again');
  ui.key(student, 'Home');
  assert.equal(doc.activeElement, department);
  ui.key(department, 'End');
  assert.equal(doc.activeElement, student);
});

test('a choice in the Improve menu hands the keyboard back to Improve once it is done', async t => {
  const ui = await page(t, { onRequest: async url => (url === '/ops/exam-timetable/build/'
    ? reply({ ok: true, saved: false, minimum_change: { status: 'OPTIMAL', moves: [], unseated: [], violations_before: 0, violations_after: 0, linked_clash_students: 0 } })
    : undefined) });
  await ui.open();
  const doc = ui.window.document;
  const trigger = ui.$('examImproveBtn');
  trigger.focus();
  ui.key(trigger, 'ArrowDown');
  assert.equal(doc.activeElement, ui.$('minChangeBtn'));
  ui.$('minChangeBtn').click();
  // While it runs, the header waits.
  assert.equal(ui.$('examRunActions').inert, true);
  await settled(10);
  const sent = ui.requests.filter(request => request.url === '/ops/exam-timetable/build/');
  assert.equal(sent.length, 1);
  assert.equal(JSON.parse(sent[0].body).mode, 'minimum_change_repair');
  assert.equal(ui.menuOpen('examImproveMenu'), false);
  assert.equal(ui.$('examRunActions').inert, false);
  assert.equal(doc.activeElement, trigger, 'never on the body, nor on a choice in a closed menu');
});

// ── The unsaved changes ──────────────────────────────────────

test('the bar says how many changes are unsaved, and lists them', async t => {
  const ui = await page(t);
  await ui.open();
  const tray = ui.$('examChangesTray');
  assert.equal(tray.hidden, true);
  // A region named by its words, which open the list with the quick figures and
  // Discard; Save stands beside it.
  assert.equal(tray.tagName, 'SECTION');
  assert.equal(ui.$(tray.getAttribute('aria-labelledby')), ui.$('examTrayTitle'));
  assert.ok(ui.$('examChangesSummary').contains(ui.$('examTrayTitle')));
  for (const id of ['examQuickMetrics', 'examChangesContent', 'examDiscardBtn']) assert.ok(ui.$('examChangesDetails').contains(ui.$(id)), id);
  assert.equal(ui.$('saveLoadedBtn').closest('.et-run-actions'), tray.closest('.et-run-actions'));
  const moves = [['AI212', PERIODS[0]], ['CS111', PERIODS[1]], ['IS201', PERIODS[2]]];
  for (const [index, [code, period]] of moves.entries()) {
    ui.drop(code, 'Thu', period);
    await settled();
    assert.deepEqual(ui.place(code), ['Thu', period]);
    assert.equal(tray.hidden, false);
    assert.equal(text(ui.$('examTrayTitle')), TEXT.unsaved[index]);
  }
  const listed = Array.from(ui.$('examChangesContent').querySelectorAll('[data-change-group="placements"] [data-change-kind="placement"]'), item => item.dataset.changeIdentity);
  assert.deepEqual(listed.sort(), ['ai212-ml', 'cs111-fundamentals', 'is201-db']);
  assert.equal(ui.$('examChangesContent').querySelectorAll('[data-change-kind]').length, 3, 'and nothing else');
  for (let left = moves.length - 1; left >= 0; left--) {
    ui.$('undoExamBtn').click();
    await settled();
    if (left) assert.equal(text(ui.$('examTrayTitle')), TEXT.unsaved[left - 1]);
  }
  assert.equal(tray.hidden, true, 'nothing left unsaved');
});

test('the list of unsaved changes closes on Escape and gives the keyboard back to its button', async t => {
  const ui = await page(t);
  await ui.open();
  ui.drop('AI212', 'Thu', PERIODS[0]);
  await settled();
  const details = ui.$('examChangesDetails');
  assert.equal(details.open, false, 'it opens when asked for');
  details.open = true;
  ui.$('examDiscardBtn').focus();
  assert.equal(ui.key(ui.$('examDiscardBtn'), 'Escape').defaultPrevented, true);
  assert.equal(details.open, false);
  assert.equal(ui.window.document.activeElement, ui.$('examChangesSummary'));
});

test('Discard asks first: kept, the draft stays; discarded, the saved timetable opens again', async t => {
  const ui = await page(t, { confirm: [false, true] });
  await ui.open();
  ui.drop('AI212', 'Thu', PERIODS[0]);
  await settled();
  const fetched = ui.runFetches();
  ui.$('examChangesDetails').open = true;
  ui.$('examDiscardBtn').click();
  await settled();
  assert.equal(ui.asked.length, 1);
  assert.equal(ui.asked[0].title, TEXT.discard);
  assert.equal(ui.runFetches(), fetched, 'kept: nothing asked of the server');
  assert.deepEqual(ui.place('AI212'), ['Thu', PERIODS[0]]);
  assert.equal(ui.$('examChangesTray').hidden, false);
  ui.$('examDiscardBtn').click();
  await settled(10);
  assert.equal(ui.asked.length, 2);
  assert.equal(ui.runFetches(), fetched + 1);
  assert.deepEqual(ui.place('AI212'), PLACES.AI212);
  assert.equal(ui.$('examChangesTray').hidden, true);
  assert.equal(ui.window.document.activeElement, ui.$('examEditHeading'));
});

test('a list of changes that goes while it has the keyboard hands it to the board', async t => {
  const ui = await page(t);
  await ui.open();
  ui.drop('AI212', 'Thu', PERIODS[0]);
  await settled();
  const discard = ui.$('examDiscardBtn');
  ui.$('examChangesDetails').open = true;
  discard.focus();
  assert.equal(ui.window.document.activeElement, discard);
  // Ctrl+Z from the list undoes the move: nothing is unsaved, so the list goes.
  assert.equal(ui.key(discard, 'z', { ctrlKey: true }).defaultPrevented, true);
  await settled();
  assert.deepEqual(ui.place('AI212'), PLACES.AI212);
  assert.equal(ui.$('examChangesTray').hidden, true);
  assert.equal(ui.window.document.activeElement, ui.$('examEditHeading'));
});

test('while the saved timetable opens again, its actions wait', async t => {
  const held = hold();
  let opened = 0;
  const ui = await page(t, { onRequest: async url => {
    if (url !== `/ops/exam-timetable/${RUN_ID}/`) return undefined;
    opened += 1;
    if (opened === 2) await held.promise;
    return undefined;
  } });
  await ui.open();
  ui.drop('AI212', 'Thu', PERIODS[0]);
  await settled();
  assert.equal(ui.$('examDiscardBtn').disabled, false);
  ui.$('examDiscardBtn').click();
  await settled();
  assert.equal(opened, 2, 'asked for the saved timetable again');
  for (const id of ['examRunActions', 'examChangesTray']) {
    assert.equal(ui.$(id).inert, true, id);
    assert.equal(ui.$(id).getAttribute('aria-busy'), 'true', id);
  }
  assert.equal(ui.$('examDiscardBtn').disabled, true);
  held.release();
  await settled(10);
  for (const id of ['examRunActions', 'examChangesTray']) {
    assert.equal(ui.$(id).inert, false, id);
    assert.equal(ui.$(id).getAttribute('aria-busy'), 'false', id);
  }
  assert.equal(ui.$('examChangesTray').hidden, true);
  assert.equal(ui.$('examDiscardBtn').disabled, false);
});
