/*
 * The setup (docs/EXAM-TIMETABLE-UI.md section 12): how each part of the form
 * stands, the list of the courses, and the summary beside them (how the form
 * stands, the first thing a Build would refuse, its calendar and its figures).
 * Executed through tests/test_exam_frontend_interactions.py in English and in
 * Arabic; the unmodified page scripts run against fake HTTP answers only, and
 * no Build ever reaches a server: one that got that far would be refused, and
 * counted.
 * Focus is kept as a browser keeps it: a hidden, inert or disabled element
 * cannot take it.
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
// Codes, days and periods sit in left-to-right isolates inside Arabic text.
const ISOLATES = new RegExp(`[${String.fromCharCode(0x2066)}-${String.fromCharCode(0x2069)}]`, 'g');
const plain = text => String(text ?? '').replace(ISOLATES, '');

const COURSES = [
  { course_code: 'AI212', source_course_code: 'AI212', course_name: 'Machine Learning', course_identity: 'ai212-ml', enrolled_count: 40, credit_hours: 3, programs: ['AI'] },
  { course_code: 'AI225', source_course_code: 'AI225', course_name: 'Machine Learning Foundations', course_identity: 'ai225-ml', enrolled_count: 6, credit_hours: 4, programs: ['AI2'] },
  { course_code: 'CS111 (1)', source_course_code: 'CS111', course_name: 'Fundamentals of Programming', course_identity: 'cs111-fundamentals', enrolled_count: 31, credit_hours: 3, programs: ['CS'] },
  { course_code: 'CS111 (2)', source_course_code: 'CS111', course_name: 'Programming I', course_identity: 'cs111-programming', enrolled_count: 14, credit_hours: 3, programs: ['CS2'], is_online: true },
  { course_code: 'IS201', source_course_code: 'IS201', course_name: 'Databases', course_identity: 'is201-db', enrolled_count: 22, credit_hours: 3, programs: ['IS'] },
  // Large enough for the seats to be written with a thousands separator.
  { course_code: 'MATH101', source_course_code: 'MATH101', course_name: 'Calculus I', course_identity: 'math101-calc', enrolled_count: 1055, credit_hours: 4, programs: ['AI', 'CS'] },
];
const SCOPE = { programs: ['AI', 'AI2', 'CS', 'CS2', 'IS'], sections: ['F', 'M'] };
const DAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu'];
const [P1, P2, P3] = ['08:00-10:00', '10:30-12:30', '13:00-15:00'];
const PERIODS = [P1, P2, P3];
const PLACES = { AI212: ['Sun', P1], AI225: ['Sun', P2], 'CS111 (1)': ['Tue', P2], 'CS111 (2)': ['Wed', P1], IS201: ['Mon', P1], MATH101: ['Thu', P3] };
// Sun is locked whole, and Tue 10:30-12:30 on its own: four periods, three exams.
const LOCKS = [{ day: 'Sun' }, { day: 'Tue', period: P2 }];
const RUN_ID = 31;

// A saved timetable as the detail view sends it.
function savedRun({ days = DAYS, places = PLACES, locks = LOCKS, pinned = [] } = {}) {
  const slots = days.flatMap(day => PERIODS.map(period => ({ day, period })));
  slots.forEach((slot, index) => { slot.index = index; });
  const schedule = COURSES.map(course => {
    const [day, period] = places[course.course_code];
    return { ...course, day, period, slot_index: slots.findIndex(slot => slot.day === day && slot.period === period), rooms: [] };
  });
  const lockedDays = new Set(locks.filter(lock => !lock.period).map(lock => lock.day));
  const lockedCells = new Set(locks.filter(lock => lock.period).map(lock => `${lock.day}|${lock.period}`));
  const cells = slots.filter(slot => lockedDays.has(slot.day) || lockedCells.has(`${slot.day}|${slot.period}`)).map(slot => ({
    day: slot.day, period: slot.period,
    courses: schedule.filter(entry => entry.day === slot.day && entry.period === slot.period)
      .map(entry => ({ course_code: entry.course_code, course_identity: entry.course_identity })),
  }));
  return {
    ok: true, run_id: RUN_ID, run_revision: 0, label: 'Spring finals', primary_status: 'clean', status_flags: [],
    input_fingerprint: 'setup-inputs', enrollment_source: 'scraper_timetable', exam_term: '1448/1', running_term: '1448/1', assign_rooms: true,
    courses: schedule.map(entry => entry.course_code), courses_count: schedule.length, students_count: 168,
    schedule, slots, enrollment_scope: SCOPE,
    credit_map: Object.fromEntries(schedule.map(entry => [entry.course_code, entry.credit_hours])),
    pinned, linked_exams: [],
    ...(locks.length ? { exam_locks: locks } : {}),
    qa: {
      max_per_day: 2,
      ...(locks.length ? { exam_locks: { cells, locked_courses: cells.reduce((sum, cell) => sum + cell.courses.length, 0), issues: [], issue_count: 0 } } : {}),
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

// The page, with no courses loaded and no timetable open. `filters` holds the
// programs and groups until it is released, `listing` the courses; `listed` is
// what these students take.
async function page(t, { run = null, filters = null, listing = null, listed = COURSES } = {}) {
  const errors = [];
  const virtualConsole = new VirtualConsole();
  virtualConsole.on('jsdomError', error => errors.push(error));
  const dom = new JSDOM(template, { url: 'http://exam.test/exam-timetable/', runScripts: 'outside-only', virtualConsole });
  const { window } = dom;
  t.after(() => { window.close(); assert.deepEqual(errors.map(error => error.message), []); });
  window.localStorage.setItem('exam-timetable-live-update', 'off');
  const dialogs = [];
  window.notify = { error() {}, success() {} };
  window.dlg = { confirm: async options => { dialogs.push(options); return true; }, prompt: async () => false };
  // Where the page scrolled, and where it put the keyboard, with the options it gave.
  const scrolled = [];
  const focused = [];
  // Copied out of the page's realm, to compare as plain objects.
  const copied = options => (options && typeof options === 'object' ? { ...options } : options);
  window.HTMLElement.prototype.scrollIntoView = function (options) { scrolled.push({ element: this, options: copied(options) }); };
  // Focus as a browser keeps it (jsdom keeps it anywhere): not on a hidden,
  // inert or disabled element, nor inside a closed disclosure (its summary
  // aside); a focused element that becomes so drops it.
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
    focused.push({ element: this, options: copied(args[0]) });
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
    if (url === '/ops/exam-timetable/filters/') {
      if (filters) await filters.promise;
      return reply({ ok: true, programs: SCOPE.programs, sections: SCOPE.sections });
    }
    if (url.startsWith('/ops/exam-timetable/list/')) {
      return reply({ ok: true, runs: run ? [{ id: run.run_id, label: run.label }] : [], total: run ? 1 : 0, total_pages: 1, page: 1 });
    }
    // A fresh copy each time: the page edits what it is given.
    if (run && url === `/ops/exam-timetable/${run.run_id}/`) return reply(JSON.parse(JSON.stringify(run)));
    if (url === '/ops/exam-timetable/preview-courses/') {
      if (listing) await listing.promise;
      return reply({ ok: true, term: '1448/1', courses: listed });
    }
    // Build never runs here. A Build request is refused, and the tests count them.
    if (url === '/ops/exam-timetable/build/') return reply({ ok: false, error: 'Fixture ends at request validation' }, 400);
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
  const emit = (element, type) => element.dispatchEvent(new window.Event(type, { bubbles: true }));
  const input = (element, value) => { element.value = value; emit(element, 'input'); };
  const select = (id, value) => { $(id).value = value; emit($(id), 'change'); };
  await settled();
  const ui = { window, $, emit, input, select, requests, dialogs, scrolled, focused };
  ui.load = async () => {
    $('loadCoursesBtn').click();
    await settled();
  };
  ui.open = async () => {
    $('historyList').querySelector('.et-run-info').click();
    await settled(10);
  };
  return ui;
}

const builds = ui => ui.requests.filter(request => request.url === '/ops/exam-timetable/build/');
const box = (ui, list, value) => Array.from(ui.$(list).querySelectorAll('input')).find(item => item.value === value);
function tick(ui, list, value, checked) {
  const input = box(ui, list, value);
  assert.ok(input, `${list} has no ${value}`);
  input.checked = checked;
  ui.emit(input, 'change');
}
const periodRows = ui => Array.from(ui.$('etPeriodsRepeater').querySelectorAll('.et-period-row'));
async function pin(ui, code, day, period) {
  ui.select('examPinCourse', code);
  ui.select('examPinDay', day);
  ui.select('examPinPeriod', period);
  ui.$('applyExamPin').click();
  await settled();
}
const linkOptions = ui => Array.from(ui.$('examLinkCourseResults').querySelectorAll('[role="option"]'));
async function link(ui, ...codes) {
  for (const code of codes) {
    ui.$('examLinkCourseSearch').focus();
    ui.$('examLinkCourseSearch').click();
    ui.input(ui.$('examLinkCourseSearch'), code);
    const option = linkOptions(ui).find(item => item.dataset.value === code);
    assert.ok(option, `No option for ${code}`);
    option.click();
  }
  ui.$('applyExamLink').click();
  await settled();
}
const lockRows = ui => Array.from(ui.$('examLockRows').querySelectorAll('li'));

// The parts of the form, in the page's order, and those on show.
const STEPS = ['calendar', 'students', 'courses', 'fixed', 'linked', 'advanced', 'locked'];
const parts = ui => Array.from(ui.$('examSettingsControls').querySelectorAll('[data-setup-step]'));
const part = (ui, key) => parts(ui).find(item => item.dataset.setupStep === key);
const waits = item => item.classList.contains('d-none');
const hiddenSteps = ui => parts(ui).filter(waits).map(item => item.dataset.setupStep);
// What a screen reader hears of a node: its text without the parts hidden from it.
const heard = node => Array.from(node.childNodes, child => {
  if (child.nodeType === child.TEXT_NODE) return child.textContent;
  if (child.nodeType !== child.ELEMENT_NODE || child.getAttribute('aria-hidden') === 'true') return '';
  return heard(child);
}).join('');
// Each part on show as its heading is heard, such as "Courses, 6 selected".
const stepHeard = (ui, key) => heard(part(ui, key).querySelector('h2'));
const allHeard = ui => parts(ui).filter(item => !waits(item)).map(item => stepHeard(ui, item.dataset.setupStep));
// Each part on show with how it stands, as `key:state`, or `key:count`.
const states = ui => parts(ui).filter(item => !waits(item))
  .map(item => `${item.dataset.setupStep}:${item.dataset.state === 'count' ? item.dataset.count : item.dataset.state}`);
const stepState = (ui, key) => states(ui).find(state => state.startsWith(`${key}:`));

const NAME = AR
  ? { calendar: 'التقويم', students: 'الطلاب', courses: 'المقررات', fixed: 'مواعيد ثابتة', linked: 'اختبارات مرتبطة', advanced: 'متقدم', locked: 'المقفل' }
  : { calendar: 'Calendar', students: 'Students', courses: 'Courses', fixed: 'Fixed times', linked: 'Linked exams', advanced: 'Advanced', locked: 'Locked' };
const STEP_SAID = AR
  ? { done: '، مكتمل', problem: '، يحتاج إلى مراجعة', todo: '، لم يكتمل', optional: '، اختياري' }
  : { done: ', done', problem: ', needs attention', todo: ', to do', optional: ', optional' };
const COUNTED = AR
  ? { courses: 'المحدد', fixed: 'الثابت', linked: 'المرتبط', locked: 'المقفل' }
  : { courses: 'selected', fixed: 'fixed', linked: 'linked', locked: 'locked' };
// What a part says: its name, then how it stands, or how many it holds.
const say = (key, state) => NAME[key] + (typeof state === 'number'
  ? (AR ? `، ${COUNTED[key]}: ${state}` : `, ${state} ${COUNTED[key]}`)
  : STEP_SAID[state]);

// What stands over Build: how the form stands, or in its place the refusal,
// and the part the line leads to.
function summary(ui) {
  const state = ui.$('examBuildState');
  const problem = ui.$('examBuildProblem');
  return {
    state: ui.$('examBuildPanel').dataset.state,
    said: state.hidden ? null : state.textContent,
    problem: problem.hidden ? null : plain(problem.textContent),
    way: (state.hidden ? problem : state).getAttribute('href'),
  };
}
const STATE = AR
  ? { saved: 'جدول محفوظ مفتوح', load: 'حمّل المقررات للمتابعة', choose: 'اختر مقرراً واحداً على الأقل', name: 'سمِّ الجدول لبنائه' }
  : { saved: 'A saved timetable is open', load: 'Load courses to continue', choose: 'Select at least one course', name: 'Name the timetable to build it' };
const WAY = { calendar: '#examConfigSection', students: '#examScopeSection', courses: '#examCoursesSection', fixed: '#examPinEditor', linked: '#examLinkEditor', advanced: '#examOptionsSection', locked: '#examLockEditor' };
// Ready, nothing is said: the button says it.
const quiet = state => ({ state, said: STATE[state] ?? null, problem: null, way: { load: WAY.courses, choose: WAY.courses, name: WAY.calendar }[state] ?? null });
const refused = (problem, key) => ({ state: 'check', said: null, problem, way: WAY[key] });

const FIGURES = {
  courses: 'examBuildCourses', seats: 'examBuildSeats', perPeriod: 'examBuildPerPeriod', target: 'examBuildTarget',
  pins: 'examBuildPins', links: 'examBuildLinks', locks: 'examBuildLocks', programs: 'examBuildPrograms', groups: 'examBuildGroups', shuffle: 'examBuildShuffle',
};
// The summary's figures; `locks` is null while its row is hidden.
function figures(ui) {
  const shown = Object.fromEntries(Object.entries(FIGURES).map(([key, id]) => [key, ui.$(id).textContent]));
  if (ui.$('examBuildLocksRow').hidden) shown.locks = null;
  return shown;
}
const pick = (object, keys) => Object.fromEntries(keys.map(key => [key, object[key]]));
const ON = AR ? 'مفعّل' : 'On';
const OFF = AR ? 'غير مفعّل' : 'Off';
const PROGRAMS = (count, total) => (AR ? (count === total ? `الكل ${total}` : `${count} من ${total}`) : (count === total ? `All ${total}` : `${count} of ${total}`));
const GROUPS = { both: AR ? 'طلاب، طالبات' : 'Men, women', female: AR ? 'طالبات' : 'Women', male: AR ? 'طلاب' : 'Men' };
const LOADED = { courses: '6', seats: '1,168', perPeriod: '0.4', target: '2', pins: '0', links: '0', locks: null, programs: PROGRAMS(5, 5), groups: GROUPS.both, shuffle: ON };

// The calendar as rows: the weekday names, then each week's days (named once
// there is more than one week), a day as its periods (- open, p a fixed exam
// time, l locked, b both) and x a day outside the run; a row the week grid
// cannot place starts "flow:".
const bar = node => {
  const locked = node.classList.contains('is-locked');
  const pinned = node.classList.contains('is-pinned');
  return locked && pinned ? 'b' : locked ? 'l' : pinned ? 'p' : '-';
};
const picture = ui => Array.from(ui.$('examBuildCalendar').children, row => {
  const week = row.querySelector('.et-cal-week');
  const cells = Array.from(row.children).filter(cell => cell !== week);
  if (row.classList.contains('et-cal-head')) return cells.map(cell => cell.textContent).join(' ');
  const days = cells.map(cell => (cell.classList.contains('is-out') ? 'x' : Array.from(cell.children, bar).join(''))).join(' ');
  return row.classList.contains('et-cal-flow') ? `flow: ${days}` : `${week ? `${week.textContent}: ` : ''}${days}`;
});
const HEAD = AR ? 'أحد اثنين ثلاثاء أربعاء خميس' : 'Sun Mon Tue Wed Thu';
const WEEK = number => (AR ? `الأسبوع ${number}` : `Week ${number}`);
const calendarLabel = ui => ui.$('examBuildCalendar').getAttribute('aria-label');
const daysLine = ui => ui.$('examBuildDays').textContent;
const calendarKeys = ui => Array.from(ui.$('examBuildKey').querySelectorAll('.et-cal-key'), key => `${key.className.replace('et-cal-key ', '')}:${key.textContent}`);
const KEY = { pinned: AR ? 'موعد ثابت' : 'Fixed exam', locked: AR ? 'مقفل' : 'Locked' };
const NO_DAYS = AR ? 'لا أيام ولا فترات بعد' : 'No days or periods yet';
const DAY_SAID = AR ? { Sun: 'الأحد', Mon: 'الاثنين' } : { Sun: 'Sun', Mon: 'Mon' };

const TEXT = {
  invalidDays: AR ? 'عدد أيام الاختبارات يجب أن يكون عدداً صحيحاً من 1 إلى 60.' : 'Exam days must be a whole number from 1 to 60.',
  invalidMax: AR ? 'الحد اليومي يجب أن يكون عدداً صحيحاً من 1 إلى 10.' : 'The daily exam target must be a whole number from 1 to 10.',
  incompletePeriod: index => (AR
    ? `الفترة ${index}: أكمل وقت البداية والنهاية لإتاحة هذه الفترة للتثبيت.`
    : `Period ${index}: Enter both start and end times to make this period available for pinning.`),
  pinNeedsReview: AR ? 'راجع التثبيتات المعلّمة قبل المتابعة.' : 'Resolve the highlighted pins before continuing.',
  linkNeedsReview: AR ? 'راجع الاختبارات المرتبطة المعلّمة قبل المتابعة.' : 'Resolve the highlighted linked exams before continuing.',
  threshold: AR ? 'أدخل عتبة صحيحة من 1 إلى 10 طلاب.' : 'Enter a whole-number enrollment threshold from 1 to 10.',
  lockNotSelected: AR
    ? 'AI212، في فترة مقفلة (الأحد 08:00)، غير محدد لهذا الجدول. أعد تحديده، أو ألغِ القفل.'
    : 'AI212, in a locked period (Sun 08:00), is not selected for this timetable. Select it again, or unlock it.',
  lockScope: AR
    ? 'حُفظت الأيام المقفلة لبرامج أو شعب أخرى. اختر البرامج والشعب المحفوظة، أو ألغِ قفل الأيام.'
    : 'The locked days were saved for other programs or sections. Choose the saved programs and sections, or unlock the days.',
  savedNote: AR
    ? 'لتعديله استخدم «حفظ التغييرات» أو «تحسين» أو «إضافة مقررات».'
    : 'Save changes, Improve and Add courses change it.',
};

// Build, pressed: what it said in the setup's status line. It must refuse
// before any request, with no question asked.
async function pressBuild(ui) {
  const before = builds(ui).length;
  const asked = ui.dialogs.length;
  ui.$('buildBtn').click();
  await settled();
  assert.equal(builds(ui).length, before, 'Build was refused before any request');
  assert.equal(ui.dialogs.length, asked, 'Build asked nothing');
  return ui.$('etStatus').textContent;
}

test('the form names its seven parts in order, each a place the keyboard can be sent to; a fresh page shows four of them, to do or optional', async t => {
  const ui = await page(t);
  assert.deepEqual(parts(ui).map(item => [item.dataset.setupStep, `#${item.id}`, item.querySelector('h2').firstChild.textContent]), STEPS.map(key => [key, WAY[key], NAME[key]]));
  for (const item of parts(ui)) {
    const heading = item.querySelector('h2');
    assert.equal(item.getAttribute('aria-labelledby'), heading.id, item.id);
    assert.equal(heading.getAttribute('tabindex'), '-1', item.id);
  }
  // Fixed times and Linked exams wait for courses; Locked for locks to keep.
  assert.deepEqual(hiddenSteps(ui), ['fixed', 'linked', 'locked']);
  assert.deepEqual(states(ui), ['calendar:todo', 'students:todo', 'courses:todo', 'advanced:optional']);
  assert.deepEqual(allHeard(ui), [say('calendar', 'todo'), say('students', 'todo'), say('courses', 'todo'), say('advanced', 'optional')]);
  assert.deepEqual(summary(ui), quiet('load'));
  assert.deepEqual(pick(figures(ui), ['courses', 'seats', 'perPeriod', 'target', 'pins', 'links', 'locks', 'shuffle']), {
    courses: '–', seats: '–', perPeriod: '–', target: '2', pins: '0', links: '0', locks: null, shuffle: ON,
  });
  assert.equal(ui.$('examBuildCalendar').getAttribute('role'), 'img');
  assert.equal(ui.$('examBuildCalendar').hidden, false);
  assert.deepEqual(picture(ui), [HEAD, '--- --- --- --- ---']);
  assert.equal(calendarLabel(ui), AR ? 'أيام الاختبارات: 5 أيام، 3 فترات في اليوم، الأسابيع: 1' : '5 exam days over 1 week, 3 periods a day');
  assert.equal(daysLine(ui), AR ? '5 أيام، 15 فترةً' : '5 days, 15 periods');
  assert.deepEqual(calendarKeys(ui), [], 'No key with nothing to mark');
});

test('Programs and Students sum up the chips as soon as the chips arrive', async t => {
  const filters = hold();
  const ui = await page(t, { filters });
  // No chips yet: nothing to sum up.
  assert.equal(ui.$('progList').querySelector('input'), null);
  assert.deepEqual(pick(figures(ui), ['programs', 'groups']), { programs: '–', groups: '–' });
  filters.release();
  await settled();
  assert.equal(ui.$('progList').querySelectorAll('input:checked').length, 5);
  // Men stand first, as on every page; what is sent stays F and M.
  assert.deepEqual(Array.from(ui.$('secList').querySelectorAll('input:checked'), input => [input.value, input.closest('label').textContent.trim()]),
    [['M', GROUPS.male], ['F', GROUPS.female]]);
  // The chips are the form as it stands: a Build would take all five programs
  // and both groups, and the summary says what a Build would make.
  assert.deepEqual(pick(figures(ui), ['programs', 'groups']), { programs: PROGRAMS(5, 5), groups: GROUPS.both });
});

test('Load courses: Students is done, Courses counts the selected, Fixed times and Linked exams appear, and the summary asks for a name', async t => {
  const ui = await page(t);
  await ui.load();
  assert.deepEqual(hiddenSteps(ui), ['locked']);
  assert.deepEqual(states(ui), ['calendar:todo', 'students:done', 'courses:6', 'fixed:optional', 'linked:optional', 'advanced:optional']);
  assert.deepEqual(allHeard(ui), [
    say('calendar', 'todo'), say('students', 'done'), say('courses', 6), say('fixed', 'optional'), say('linked', 'optional'), say('advanced', 'optional'),
  ]);
  assert.deepEqual(summary(ui), quiet('name'));
  assert.deepEqual(figures(ui), LOADED);
  assert.equal(ui.$('buildBtn').disabled, false, 'Build stays enabled: pressed, it says what is missing');
});

test('the button of the courses is the first thing to do and says when it is at work; then it is the quiet way to read them again', async t => {
  const listing = hold();
  const ui = await page(t, { listing });
  const button = ui.$('loadCoursesBtn');
  const look = () => ({ words: button.textContent.trim(), first: button.classList.contains('btn-primary'), off: button.disabled });
  assert.deepEqual(look(), { words: AR ? 'تحميل المقررات' : 'Load courses', first: true, off: false });
  button.click();
  await settled();
  assert.deepEqual(look(), { words: AR ? 'جارٍ تحميل المقررات…' : 'Loading courses…', first: true, off: true });
  listing.release();
  await settled();
  assert.deepEqual(look(), { words: AR ? 'تحميل من جديد' : 'Load again', first: false, off: false });
  // What it did is read aloud; it is seen in the list itself.
  const status = ui.$('etStatus');
  assert.equal(status.dataset.tone, 'done');
  assert.equal(status.textContent, AR ? 'حُمّل 6 مقررات. اختر المقررات ثم ابنِ الجدول.' : '6 courses loaded. Choose the courses, then build the timetable.');
  assert.ok(status.classList.contains('visually-hidden'));
});

test('no course for these students: the setup says so where it is seen, and asks to load again', async t => {
  const ui = await page(t, { listed: [] });
  await ui.load();
  const status = ui.$('etStatus');
  assert.equal(status.dataset.tone, 'warning');
  assert.equal(status.classList.contains('visually-hidden'), false);
  assert.match(status.textContent, AR ? /^لا توجد تسجيلات فعلية/ : /^No actual enrollments/);
  assert.deepEqual(summary(ui), quiet('load'));
  // Another choice of students answers it: the warning goes.
  tick(ui, 'progList', 'IS', false);
  await settled();
  assert.ok(status.classList.contains('visually-hidden'));
});

test('a name makes the setup ready: Calendar is done, and nothing more is asked over Build', async t => {
  const ui = await page(t);
  await ui.load();
  ui.input(ui.$('etLabel'), '   ');
  await settled();
  assert.deepEqual(summary(ui), quiet('name'), 'Spaces are no name');
  assert.equal(stepState(ui, 'calendar'), 'calendar:todo');
  ui.input(ui.$('etLabel'), 'Spring finals');
  await settled();
  assert.deepEqual(summary(ui), quiet('ready'));
  assert.equal(stepState(ui, 'calendar'), 'calendar:done');
  assert.equal(stepHeard(ui, 'calendar'), say('calendar', 'done'));
  ui.input(ui.$('etLabel'), '');
  await settled();
  assert.deepEqual(summary(ui), quiet('name'));
  assert.equal(stepState(ui, 'calendar'), 'calendar:todo');
});

test('with no course selected the summary asks for one and Courses needs attention; one course back counts again', async t => {
  const ui = await page(t);
  await ui.load();
  ui.input(ui.$('etLabel'), 'Spring finals');
  ui.$('toggleAllCourses').click();
  await settled();
  assert.equal(ui.$('courseList').querySelectorAll('input:checked').length, 0);
  assert.deepEqual(summary(ui), quiet('choose'));
  assert.deepEqual(states(ui), ['calendar:done', 'students:done', 'courses:problem', 'fixed:optional', 'linked:optional', 'advanced:optional']);
  assert.equal(stepHeard(ui, 'courses'), say('courses', 'problem'));
  assert.deepEqual(pick(figures(ui), ['courses', 'seats', 'perPeriod']), { courses: '0', seats: '0', perPeriod: '0' });
  tick(ui, 'courseList', 'AI225', true);
  await settled();
  assert.deepEqual(summary(ui), quiet('ready'));
  assert.equal(stepState(ui, 'courses'), 'courses:1');
  assert.equal(stepHeard(ui, 'courses'), say('courses', 1));
  // One exam over fifteen periods.
  assert.deepEqual(pick(figures(ui), ['courses', 'seats', 'perPeriod']), { courses: '1', seats: '6', perPeriod: '0.1' });
});

test('Calendar needs attention when a field would refuse a Build, and the summary says why, named or not', async t => {
  const ui = await page(t);
  await ui.load();
  // No name yet: a missing name is the next step, never the refusal shown.
  ui.input(ui.$('etNumDays'), '0');
  await settled();
  assert.deepEqual(summary(ui), refused(TEXT.invalidDays, 'calendar'));
  assert.equal(stepState(ui, 'calendar'), 'calendar:problem');
  assert.equal(stepHeard(ui, 'calendar'), say('calendar', 'problem'));
  // No exam period: no calendar to draw, and no exams a period.
  assert.equal(ui.$('examBuildCalendar').hidden, true);
  assert.equal(ui.$('examBuildCalendar').children.length, 0);
  // No day, so no week to speak of.
  assert.equal(calendarLabel(ui), AR ? 'أيام الاختبارات: 0 يوم، 3 فترات في اليوم' : '0 exam days, 3 periods a day');
  assert.equal(daysLine(ui), NO_DAYS);
  assert.equal(figures(ui).perPeriod, '–');
  ui.input(ui.$('etNumDays'), '61');
  await settled();
  assert.deepEqual(summary(ui), refused(TEXT.invalidDays, 'calendar'));
  ui.input(ui.$('etNumDays'), '5');
  ui.input(ui.$('etMaxPerDay'), '11');
  await settled();
  assert.deepEqual(summary(ui), refused(TEXT.invalidMax, 'calendar'));
  assert.equal(figures(ui).target, '–');
  assert.equal(ui.$('examBuildCalendar').hidden, false);
  assert.deepEqual(picture(ui), [HEAD, '--- --- --- --- ---']);
  ui.input(ui.$('etMaxPerDay'), '3');
  // A period without its end: the calendar keeps the periods that stand.
  ui.input(periodRows(ui)[2].querySelector('.et-period-end'), '');
  await settled();
  assert.deepEqual(summary(ui), refused(TEXT.incompletePeriod(3), 'calendar'));
  assert.equal(figures(ui).target, '3');
  assert.deepEqual(picture(ui), [HEAD, '-- -- -- -- --']);
  assert.equal(calendarLabel(ui), AR ? 'أيام الاختبارات: 5 أيام، فترتان في اليوم، الأسابيع: 1' : '5 exam days over 1 week, 2 periods a day');
  assert.equal(daysLine(ui), AR ? '5 أيام، 10 فترات' : '5 days, 10 periods');
  assert.equal(figures(ui).perPeriod, '0.6');
  ui.input(periodRows(ui)[2].querySelector('.et-period-end'), '15:00');
  await settled();
  assert.deepEqual(summary(ui), quiet('name'));
  assert.equal(stepState(ui, 'calendar'), 'calendar:todo');
});

test('a calendar refusal: Build says exactly what the summary said, which said it quietly', async t => {
  const ui = await page(t);
  await ui.load();
  ui.input(ui.$('etLabel'), 'Spring finals');
  ui.$('etLabel').focus();
  const status = ui.$('etStatus').textContent;
  ui.input(ui.$('etNumDays'), '0');
  await settled();
  assert.deepEqual(summary(ui), refused(TEXT.invalidDays, 'calendar'));
  const said = ui.$('examBuildProblem').textContent;
  // The summary only read the form: no status written, the keyboard left alone.
  assert.equal(ui.$('etStatus').textContent, status);
  assert.equal(ui.window.document.activeElement, ui.$('etLabel'));
  assert.equal(await pressBuild(ui), said);
  assert.equal(ui.window.document.activeElement, ui.$('etNumDays'), 'Build takes the keyboard to the field');
  // Read aloud above the form, and seen once: over Build.
  assert.ok(ui.$('etStatus').classList.contains('visually-hidden'));
});

test('a fixed exam time is counted and marked on the calendar; its course unselected, Build refuses in the summary\'s words', async t => {
  const ui = await page(t);
  await ui.load();
  ui.input(ui.$('etLabel'), 'Spring finals');
  await pin(ui, 'AI212', 'Mon', P2);
  assert.equal(stepState(ui, 'fixed'), 'fixed:1');
  assert.equal(stepHeard(ui, 'fixed'), say('fixed', 1));
  assert.equal(figures(ui).pins, '1');
  assert.deepEqual(summary(ui), quiet('ready'));
  assert.deepEqual(picture(ui), [HEAD, '--- -p- --- --- ---']);
  assert.equal(calendarLabel(ui), AR
    ? 'أيام الاختبارات: 5 أيام، 3 فترات في اليوم، الأسابيع: 1، فترات فيها مواعيد ثابتة: 1'
    : '5 exam days over 1 week, 3 periods a day; 1 period with a fixed exam time');
  assert.deepEqual(calendarKeys(ui), [`is-pinned:${KEY.pinned}`]);
  assert.equal(ui.$('examBuildKey').getAttribute('aria-hidden'), 'true', 'The key is said by the picture\'s own name');
  tick(ui, 'courseList', 'AI212', false);
  await settled();
  assert.equal(stepState(ui, 'fixed'), 'fixed:problem');
  assert.equal(stepHeard(ui, 'fixed'), say('fixed', 'problem'));
  assert.deepEqual(summary(ui), refused(TEXT.pinNeedsReview, 'fixed'));
  const said = ui.$('examBuildProblem').textContent;
  assert.equal(await pressBuild(ui), said);
});

test('Exams in a period counts a linked exam once, and only its selected courses; a link left half selected needs attention', async t => {
  const ui = await page(t);
  await ui.load();
  ui.input(ui.$('etLabel'), 'Spring finals');
  ui.input(ui.$('etNumDays'), '1');
  await settled();
  assert.deepEqual(picture(ui), [HEAD, '--- x x x x']);
  assert.equal(calendarLabel(ui), AR ? 'أيام الاختبارات: يوم واحد، 3 فترات في اليوم، الأسابيع: 1' : '1 exam day over 1 week, 3 periods a day');
  assert.equal(daysLine(ui), AR ? 'يوم واحد، 3 فترات' : '1 day, 3 periods');
  // Six exams in three periods.
  assert.equal(figures(ui).perPeriod, '2');
  await link(ui, 'AI212', 'AI225');
  assert.equal(figures(ui).links, '1');
  assert.equal(stepState(ui, 'linked'), 'linked:1');
  assert.equal(stepHeard(ui, 'linked'), say('linked', 1));
  assert.deepEqual(summary(ui), quiet('ready'));
  // Linked, two courses are one exam: five exams in three periods.
  assert.equal(figures(ui).perPeriod, '1.7');
  tick(ui, 'courseList', 'AI225', false);
  await settled();
  // One course of the link is left: nothing is merged. Five exams again.
  assert.equal(figures(ui).perPeriod, '1.7');
  assert.equal(stepState(ui, 'linked'), 'linked:problem');
  assert.equal(stepHeard(ui, 'linked'), say('linked', 'problem'));
  assert.deepEqual(summary(ui), refused(TEXT.linkNeedsReview, 'linked'));
  const said = ui.$('examBuildProblem').textContent;
  assert.equal(await pressBuild(ui), said);
  // Neither course of the link: four exams.
  tick(ui, 'courseList', 'AI212', false);
  await settled();
  assert.equal(figures(ui).perPeriod, '1.3');
});

test('the calendar sets week days in week rows under Sun to Thu, each week named once there are two, the days outside the run left blank', async t => {
  const ui = await page(t);
  ui.input(ui.$('etNumDays'), '7');
  await settled();
  assert.deepEqual(picture(ui), [HEAD, `${WEEK(1)}: --- --- --- --- ---`, `${WEEK(2)}: --- --- x x x`]);
  assert.equal(calendarLabel(ui), AR ? 'أيام الاختبارات: 7 أيام، 3 فترات في اليوم، الأسابيع: 2' : '7 exam days over 2 weeks, 3 periods a day');
  assert.equal(daysLine(ui), AR ? '7 أيام، 21 فترةً' : '7 days, 21 periods');
  // Five days from Tuesday cross into a second week.
  ui.input(ui.$('etNumDays'), '5');
  ui.select('etStartDay', 'Tue');
  await settled();
  assert.deepEqual(picture(ui), [HEAD, `${WEEK(1)}: x x --- --- ---`, `${WEEK(2)}: --- --- x x x`]);
  assert.equal(calendarLabel(ui), AR ? 'أيام الاختبارات: 5 أيام، 3 فترات في اليوم، الأسابيع: 2' : '5 exam days over 2 weeks, 3 periods a day');
  // One period a day.
  periodRows(ui)[2].querySelector('.et-period-remove').click();
  periodRows(ui)[1].querySelector('.et-period-remove').click();
  await settled();
  assert.deepEqual(picture(ui), [HEAD, `${WEEK(1)}: x x - - -`, `${WEEK(2)}: - - x x x`]);
  assert.equal(calendarLabel(ui), AR ? 'أيام الاختبارات: 5 أيام، فترة واحدة في اليوم، الأسابيع: 2' : '5 exam days over 2 weeks, 1 period a day');
  assert.equal(daysLine(ui), AR ? '5 أيام، 5 فترات' : '5 days, 5 periods');
  // No period at all: nothing to draw.
  periodRows(ui)[0].querySelector('.et-period-remove').click();
  await settled();
  assert.equal(ui.$('examBuildCalendar').hidden, true);
  assert.equal(ui.$('examBuildCalendar').children.length, 0);
  assert.equal(calendarLabel(ui), AR ? 'أيام الاختبارات: 5 أيام، 0 فترة في اليوم، الأسابيع: 2' : '5 exam days over 2 weeks, 0 periods a day');
  assert.equal(daysLine(ui), NO_DAYS);
});

test('a saved timetable open: the summary says so and what changes it, and draws its locked and fixed periods', async t => {
  // One exam fixed where it is locked, one fixed elsewhere.
  const pinned = [{ course_code: 'AI212', course_identity: 'ai212-ml', day: 'Sun', period: P1 }, { course_code: 'IS201', course_identity: 'is201-db', day: 'Mon', period: P1 }];
  const ui = await page(t, { run: savedRun({ pinned }) });
  await ui.open();
  assert.deepEqual(summary(ui), { state: 'saved', said: STATE.saved, problem: TEXT.savedNote, way: null });
  // Build is hidden while a saved timetable is open, and says the same.
  assert.ok(ui.$('buildBtn').classList.contains('d-none'));
  assert.equal(ui.$('buildBtn').title, ui.$('examBuildProblem').textContent);
  assert.deepEqual(hiddenSteps(ui), []);
  assert.deepEqual(states(ui), ['calendar:done', 'students:done', 'courses:6', 'fixed:2', 'linked:optional', 'advanced:optional', 'locked:2']);
  assert.equal(stepHeard(ui, 'fixed'), say('fixed', 2));
  assert.equal(stepHeard(ui, 'locked'), say('locked', 2));
  assert.deepEqual(figures(ui), { ...LOADED, pins: '2', locks: '2' });
  assert.deepEqual(picture(ui), [HEAD, 'bll p-- -l- --- ---']);
  assert.equal(calendarLabel(ui), AR
    ? 'أيام الاختبارات: 5 أيام، 3 فترات في اليوم، الأسابيع: 1، فترات فيها مواعيد ثابتة: 2، فترات مقفلة: 4'
    : '5 exam days over 1 week, 3 periods a day; 2 periods with a fixed exam time; 4 locked periods');
  assert.deepEqual(calendarKeys(ui), [`is-pinned:${KEY.pinned}`, `is-locked:${KEY.locked}`]);
  assert.equal(daysLine(ui), AR ? '5 أيام، 15 فترةً' : '5 days, 15 periods');
});

test('a saved timetable\'s own day names, which no week holds, run in one row', async t => {
  const places = { AI212: ['Sat', P1], AI225: ['Sat', P2], 'CS111 (1)': ['Sun', P1], 'CS111 (2)': ['Sun', P2], IS201: ['Mon', P1], MATH101: ['Mon', P3] };
  const ui = await page(t, { run: savedRun({ days: ['Sat', 'Sun', 'Mon'], places, locks: [], pinned: [{ course_code: 'IS201', day: 'Mon', period: P1 }] }) });
  await ui.open();
  assert.equal(summary(ui).state, 'saved');
  assert.deepEqual(picture(ui), ['flow: --- --- p--']);
  // Days no week holds make no weeks, and the label names none.
  assert.equal(calendarLabel(ui), AR
    ? 'أيام الاختبارات: 3 أيام، 3 فترات في اليوم، فترات فيها مواعيد ثابتة: 1'
    : '3 exam days, 3 periods a day; 1 period with a fixed exam time');
  assert.equal(daysLine(ui), AR ? '3 أيام، 9 فترات' : '3 days, 9 periods');
  // Six exams in nine periods; nothing locked.
  assert.deepEqual(pick(figures(ui), ['perPeriod', 'locks']), { perPeriod: '0.7', locks: null });
  assert.deepEqual(hiddenSteps(ui), ['locked']);
});

test('a saved timetable with no exam on its board is still saved: the summary says what Build says', async t => {
  // Build asks only whether a saved timetable is open, not whether its board
  // holds an exam; the summary asks the same.
  const run = savedRun({ locks: [] });
  run.schedule = [];
  const ui = await page(t, { run });
  await ui.open();
  assert.deepEqual(summary(ui), { state: 'saved', said: STATE.saved, problem: TEXT.savedNote, way: null });
  assert.equal(await pressBuild(ui), TEXT.savedNote);
});

test('Load courses from a saved timetable with locks: Locked stays a part and a figure, and the calendar keeps the locks until each is unlocked', async t => {
  const ui = await page(t, { run: savedRun() });
  await ui.open();
  await ui.load();
  assert.deepEqual(summary(ui), quiet('ready'), 'The saved name comes along');
  assert.deepEqual(states(ui), ['calendar:done', 'students:done', 'courses:6', 'fixed:optional', 'linked:optional', 'advanced:optional', 'locked:2']);
  assert.deepEqual(figures(ui), { ...LOADED, locks: '2' });
  assert.deepEqual(picture(ui), [HEAD, 'lll --- -l- --- ---']);
  assert.equal(calendarLabel(ui), AR
    ? 'أيام الاختبارات: 5 أيام، 3 فترات في اليوم، الأسابيع: 1، فترات مقفلة: 4'
    : '5 exam days over 1 week, 3 periods a day; 4 locked periods');
  assert.deepEqual(calendarKeys(ui), [`is-locked:${KEY.locked}`]);
  lockRows(ui)[1].querySelector('[data-lock-remove]').click();
  await settled();
  assert.equal(figures(ui).locks, '1');
  assert.equal(stepState(ui, 'locked'), 'locked:1');
  assert.equal(stepHeard(ui, 'locked'), say('locked', 1));
  assert.deepEqual(picture(ui), [HEAD, 'lll --- --- --- ---']);
  assert.equal(calendarLabel(ui), AR
    ? 'أيام الاختبارات: 5 أيام، 3 فترات في اليوم، الأسابيع: 1، فترات مقفلة: 3'
    : '5 exam days over 1 week, 3 periods a day; 3 locked periods');
  lockRows(ui)[0].querySelector('[data-lock-remove]').click();
  await settled();
  assert.equal(figures(ui).locks, null);
  assert.deepEqual(hiddenSteps(ui), ['locked']);
  assert.deepEqual(picture(ui), [HEAD, '--- --- --- --- ---']);
  assert.equal(calendarLabel(ui), AR ? 'أيام الاختبارات: 5 أيام، 3 فترات في اليوم، الأسابيع: 1' : '5 exam days over 1 week, 3 periods a day');
  assert.deepEqual(calendarKeys(ui), []);
});

test('a lock a Build cannot keep needs attention, and Build refuses in the summary\'s words: an unselected exam, then another scope', async t => {
  const ui = await page(t, { run: savedRun() });
  await ui.open();
  await ui.load();
  tick(ui, 'courseList', 'AI212', false);
  await settled();
  assert.deepEqual(summary(ui), refused(TEXT.lockNotSelected, 'locked'));
  assert.equal(stepState(ui, 'locked'), 'locked:problem');
  assert.equal(stepHeard(ui, 'locked'), say('locked', 'problem'));
  let said = ui.$('examBuildProblem').textContent;
  assert.equal(await pressBuild(ui), said);
  tick(ui, 'courseList', 'AI212', true);
  await settled();
  assert.deepEqual(summary(ui), quiet('ready'));
  assert.equal(stepState(ui, 'locked'), 'locked:2');
  // The locked exams were saved for these programs.
  tick(ui, 'progList', 'IS', false);
  await settled();
  await ui.load();
  assert.equal(figures(ui).programs, PROGRAMS(4, 5));
  assert.deepEqual(summary(ui), refused(TEXT.lockScope, 'locked'));
  assert.equal(stepState(ui, 'locked'), 'locked:problem');
  said = ui.$('examBuildProblem').textContent;
  assert.equal(await pressBuild(ui), said);
});

test('Programs and Students follow the chips, and Students needs attention while none is chosen', async t => {
  const ui = await page(t);
  await ui.load();
  tick(ui, 'progList', 'IS', false);
  await settled();
  // Another scope unloads the courses: back to the first step.
  assert.deepEqual(summary(ui), quiet('load'));
  assert.deepEqual(pick(figures(ui), ['courses', 'seats', 'perPeriod', 'programs', 'groups']), {
    courses: '–', seats: '–', perPeriod: '–', programs: PROGRAMS(4, 5), groups: GROUPS.both,
  });
  assert.deepEqual(hiddenSteps(ui), ['fixed', 'linked', 'locked']);
  assert.deepEqual(states(ui), ['calendar:todo', 'students:todo', 'courses:todo', 'advanced:optional']);
  tick(ui, 'secList', 'F', false);
  await settled();
  assert.equal(figures(ui).groups, GROUPS.male);
  for (const program of ['AI', 'AI2', 'CS', 'CS2']) tick(ui, 'progList', program, false);
  await settled();
  assert.equal(figures(ui).programs, PROGRAMS(0, 5));
  assert.equal(stepState(ui, 'students'), 'students:problem');
  assert.equal(stepHeard(ui, 'students'), say('students', 'problem'));
  tick(ui, 'progList', 'AI', true);
  await settled();
  assert.equal(stepState(ui, 'students'), 'students:todo');
  tick(ui, 'secList', 'M', false);
  await settled();
  assert.equal(figures(ui).groups, '–');
  assert.equal(stepState(ui, 'students'), 'students:problem');
  tick(ui, 'secList', 'F', true);
  await settled();
  assert.deepEqual(pick(figures(ui), ['programs', 'groups']), { programs: PROGRAMS(1, 5), groups: GROUPS.female });
  assert.equal(stepState(ui, 'students'), 'students:todo');
  await ui.load();
  assert.equal(stepState(ui, 'students'), 'students:done');
});

test('Advanced: Shuffle follows its box, and a threshold out of range needs attention in Build\'s words', async t => {
  const ui = await page(t);
  await ui.load();
  ui.input(ui.$('etLabel'), 'Spring finals');
  ui.$('etRandomize').click();
  await settled();
  assert.equal(figures(ui).shuffle, OFF);
  // How small a small course is: asked only while its clashes are allowed.
  assert.equal(ui.$('etThinField').hidden, true);
  ui.$('etRelaxThin').click();
  assert.equal(ui.$('etThinField').hidden, false);
  ui.input(ui.$('etThinThreshold'), '11');
  await settled();
  assert.equal(stepState(ui, 'advanced'), 'advanced:problem');
  assert.equal(stepHeard(ui, 'advanced'), say('advanced', 'problem'));
  assert.deepEqual(summary(ui), refused(TEXT.threshold, 'advanced'));
  const said = ui.$('examBuildProblem').textContent;
  assert.equal(await pressBuild(ui), said);
  assert.equal(ui.window.document.activeElement, ui.$('etThinThreshold'));
  ui.input(ui.$('etThinThreshold'), '3');
  await settled();
  assert.equal(stepState(ui, 'advanced'), 'advanced:optional');
  assert.deepEqual(summary(ui), quiet('ready'));
  ui.$('etRandomize').click();
  await settled();
  assert.equal(figures(ui).shuffle, ON);
});

test('Show is one choice of four, each with the courses it shows whatever the search; it follows the ticks and filters the list', async t => {
  const ui = await page(t);
  await ui.load();
  const show = ui.$('courseVisibility');
  assert.equal(heard(show.labels[0].querySelector('.fb-lbl')), AR ? 'عرض' : 'Show');
  const LABEL = AR ? { all: 'الكل', selected: 'المحددة', unselected: 'غير المحددة', online: 'الإلكترونية' } : { all: 'All', selected: 'Selected', unselected: 'Not selected', online: 'Online' };
  const choices = () => Array.from(show.options, option => `${option.value}${option.selected ? '*' : ''}|${option.textContent}`);
  const listed = () => Array.from(ui.$('courseList').querySelectorAll('.et-course-option')).filter(row => !row.hidden).map(row => row.querySelector('input').value);
  assert.deepEqual(choices(), [`all*|${LABEL.all} 6`, `selected|${LABEL.selected} 6`, `unselected|${LABEL.unselected} 0`, `online|${LABEL.online} 1`]);
  // The counts are of the loaded courses, whatever the search shows.
  ui.input(ui.$('courseSearch'), 'databases');
  assert.deepEqual(listed(), ['IS201']);
  assert.deepEqual(choices(), [`all*|${LABEL.all} 6`, `selected|${LABEL.selected} 6`, `unselected|${LABEL.unselected} 0`, `online|${LABEL.online} 1`]);
  ui.input(ui.$('courseSearch'), '');
  assert.equal(listed().length, 6);
  tick(ui, 'courseList', 'AI212', false);
  tick(ui, 'courseList', 'IS201', false);
  await settled();
  assert.deepEqual(choices(), [`all*|${LABEL.all} 6`, `selected|${LABEL.selected} 4`, `unselected|${LABEL.unselected} 2`, `online|${LABEL.online} 1`]);
  ui.select('courseVisibility', 'unselected');
  assert.deepEqual(listed(), ['AI212', 'IS201']);
  assert.equal(choices()[2], `unselected*|${LABEL.unselected} 2`);
  ui.select('courseVisibility', 'online');
  assert.deepEqual(listed(), ['CS111 (2)']);
  ui.select('courseVisibility', 'selected');
  assert.deepEqual(listed(), ['AI225', 'CS111 (1)', 'CS111 (2)', 'MATH101']);
  // A tick moves a course between the choices, and the list follows.
  tick(ui, 'courseList', 'CS111 (2)', false);
  await settled();
  assert.deepEqual(listed(), ['AI225', 'CS111 (1)', 'MATH101']);
  assert.deepEqual(choices(), [`all|${LABEL.all} 6`, `selected*|${LABEL.selected} 3`, `unselected|${LABEL.unselected} 3`, `online|${LABEL.online} 1`]);
  ui.select('courseVisibility', 'all');
  assert.equal(listed().length, 6);
});

test('the list says each course\'s fixed time and what it shares a time with; a press on either chooses the course in that part', async t => {
  const ui = await page(t);
  await ui.load();
  const fact = (code, kind) => box(ui, 'courseList', code).closest('tr').querySelector(`[data-course-${kind}]`);
  const facts = code => ['fix', 'link'].map(kind => plain(fact(code, kind).textContent));
  const named = (code, kind) => plain(fact(code, kind).getAttribute('aria-label'));
  const ANY = AR ? 'أي وقت' : 'Any';
  const FIXED = (code, where) => (AR ? `الموعد الثابت لـ${code}: ${where}` : `Fixed time of ${code}: ${where}`);
  const SHARED = (code, codes) => (AR ? `ما يُعقد مع ${code} في موعد واحد: ${codes}` : `At the same time as ${code}: ${codes}`);
  await settled();
  assert.deepEqual(facts('AI212'), [ANY, '–']);
  assert.equal(named('AI212', 'fix'), FIXED('AI212', ANY));
  await pin(ui, 'AI212', 'Mon', P2);
  assert.deepEqual(facts('AI212'), [`${DAY_SAID.Mon} 10:30`, '–']);
  assert.equal(named('AI212', 'fix'), FIXED('AI212', `${DAY_SAID.Mon} 10:30`));
  assert.deepEqual(facts('AI225'), [ANY, '–']);
  await link(ui, 'AI225', 'IS201');
  assert.deepEqual(facts('AI225'), [ANY, 'IS201']);
  assert.deepEqual(facts('IS201'), [ANY, 'AI225']);
  assert.equal(named('IS201', 'link'), SHARED('IS201', 'AI225'));
  // To its time: the course is chosen there, and the keyboard is in the search.
  ui.scrolled.length = 0;
  fact('MATH101', 'fix').click();
  assert.equal(ui.$('examPinCourse').value, 'MATH101');
  assert.equal(ui.scrolled.at(-1).element, ui.$('examPinEditor'));
  assert.equal(ui.window.document.activeElement, ui.$('examPinCourseSearch'));
  // To the courses it shares a time with: it is the first of a new link.
  fact('MATH101', 'link').click();
  await settled();
  assert.match(ui.$('examLinkPending').textContent, /MATH101/);
  assert.equal(ui.scrolled.at(-1).element, ui.$('examLinkEditor'));
  // Neither changed what is ticked.
  assert.equal(ui.$('courseList').querySelectorAll('input:checked').length, 6);
});

// A press on a link of the summary, as the browser sends it.
function follow(ui, link) {
  const click = new ui.window.MouseEvent('click', { bubbles: true, cancelable: true });
  link.dispatchEvent(click);
  return click;
}
const fact = (ui, id) => ui.$(id).closest('div').querySelector('dt > a');

test('a name in the summary takes its part to the top and the keyboard to its heading; one that waits for the courses takes them there', async t => {
  const ui = await page(t);
  assert.deepEqual(Array.from(ui.$('examBuildPanel').querySelectorAll('dt > a'), link => link.getAttribute('href')),
    ['courses', 'calendar', 'fixed', 'linked', 'locked', 'students', 'students', 'advanced'].map(key => WAY[key]));
  // No course yet, so no part for a fixed time.
  follow(ui, fact(ui, 'examBuildPins'));
  assert.equal(ui.scrolled.at(-1).element, ui.$('examCoursesSection'));
  assert.equal(ui.window.document.activeElement, ui.$('examCoursesHeading'));
  await ui.load();
  ui.scrolled.length = 0;
  ui.focused.length = 0;
  const click = follow(ui, fact(ui, 'examBuildPins'));
  assert.equal(click.defaultPrevented, true, 'No jump to the anchor');
  assert.equal(ui.window.location.hash, '');
  assert.deepEqual(ui.scrolled.map(({ element, options }) => [element.id, options]), [['examPinEditor', { behavior: 'smooth', block: 'start' }]]);
  assert.equal(ui.window.document.activeElement, ui.$('examPinHeading'));
  assert.deepEqual(ui.focused.map(({ element, options }) => [element.id, options]), [['examPinHeading', { preventScroll: true }]]);
});

test('the line over Build takes the keyboard to what is missing, or to the field that is wrong', async t => {
  const ui = await page(t);
  const at = () => ui.window.document.activeElement.id;
  follow(ui, ui.$('examBuildState'));
  assert.equal(at(), 'loadCoursesBtn');
  await ui.load();
  follow(ui, ui.$('examBuildState'));
  assert.equal(at(), 'etLabel');
  assert.equal(ui.scrolled.at(-1).element, ui.$('examConfigSection'));
  ui.input(ui.$('etMaxPerDay'), '11');
  await settled();
  ui.$('etLabel').focus();
  follow(ui, ui.$('examBuildProblem'));
  assert.equal(at(), 'etMaxPerDay');
  ui.input(ui.$('etMaxPerDay'), '2');
  ui.input(periodRows(ui)[2].querySelector('.et-period-end'), '');
  await settled();
  follow(ui, ui.$('examBuildProblem'));
  assert.equal(ui.window.document.activeElement, periodRows(ui)[2].querySelector('.et-period-end'));
});

test('with reduced motion asked for, a part comes to the top at once', async t => {
  const ui = await page(t);
  ui.window.matchMedia = query => ({ matches: query === '(prefers-reduced-motion: reduce)', media: query, addEventListener() {}, removeEventListener() {} });
  follow(ui, fact(ui, 'examBuildShuffle'));
  assert.deepEqual(ui.scrolled.map(({ element, options }) => [element.id, options]), [['examOptionsSection', { behavior: 'auto', block: 'start' }]]);
  assert.equal(ui.window.document.activeElement, ui.$('examOptionsHeading'));
});

test('"/" goes to the search of the courses, and is typed where something is being written', async t => {
  const ui = await page(t);
  const press = (target, more = {}) => {
    const key = new ui.window.KeyboardEvent('keydown', { key: '/', bubbles: true, cancelable: true, ...more });
    target.dispatchEvent(key);
    return key.defaultPrevented;
  };
  const body = ui.window.document.body;
  assert.equal(press(body), false, 'No list, so no search of it');
  await ui.load();
  ui.input(ui.$('courseSearch'), 'AI');
  ui.$('etLabel').focus();
  assert.equal(press(ui.$('etLabel')), false, 'A name may hold a slash');
  assert.equal(press(body, { ctrlKey: true }), false);
  assert.equal(ui.window.document.activeElement, ui.$('etLabel'));
  assert.equal(press(body), true);
  assert.equal(ui.window.document.activeElement, ui.$('courseSearch'));
  assert.deepEqual([ui.$('courseSearch').selectionStart, ui.$('courseSearch').selectionEnd], [0, 2], 'What stood there is ready to be typed over');
});

test('changes made together draw the summary once', async t => {
  const ui = await page(t);
  await ui.load();
  const writes = [];
  const watch = new ui.window.MutationObserver(records => writes.push(...records));
  watch.observe(ui.$('examBuildState'), { childList: true, characterData: true, subtree: true });
  // Alone, the name would make it ready; with the days, it needs a check.
  ui.input(ui.$('etLabel'), 'Spring finals');
  ui.input(ui.$('etNumDays'), '0');
  await settled();
  watch.disconnect();
  assert.equal(summary(ui).state, 'check');
  assert.equal(writes.length, 1, 'One drawing for both changes');
});

test('a part says anew how it stands only when that changes, and a figure or the calendar only when its own value does', async t => {
  const ui = await page(t);
  await ui.load();
  const mark = key => part(ui, key).querySelector('[data-step-state]').firstChild;
  const calendarMark = mark('calendar');
  const coursesMark = mark('courses');
  const seats = ui.$('examBuildSeats').firstChild;
  const week = ui.$('examBuildCalendar').children[1];
  ui.$('etRandomize').click();
  await settled();
  assert.equal(figures(ui).shuffle, OFF);
  assert.equal(mark('calendar'), calendarMark);
  assert.equal(mark('courses'), coursesMark);
  assert.equal(ui.$('examBuildSeats').firstChild, seats);
  assert.equal(ui.$('examBuildCalendar').children[1], week);
  tick(ui, 'courseList', 'AI212', false);
  await settled();
  assert.notEqual(mark('courses'), coursesMark);
  assert.equal(stepState(ui, 'courses'), 'courses:5');
  assert.equal(mark('calendar'), calendarMark);
  assert.equal(ui.$('examBuildSeats').textContent, '1,128');
  assert.equal(ui.$('examBuildCalendar').children[1], week, 'The calendar holds the same days and periods');
  ui.input(ui.$('etNumDays'), '4');
  await settled();
  assert.notEqual(ui.$('examBuildCalendar').children[1], week);
  assert.deepEqual(picture(ui), [HEAD, '--- --- --- --- x']);
});
