/*
 * The setup in steps (stage 6, docs/EXAM-TIMETABLE-UI.md section 12): the rail
 * of the setup's steps and how each stands, the build summary beside the form
 * (its state, the first thing a Build would refuse, its calendar and its
 * figures), and Show with a count on each choice. Executed through
 * tests/test_exam_frontend_interactions.py in English and in Arabic; the
 * unmodified page scripts run against fake HTTP answers only, and no Build
 * ever reaches a server: one that got that far would be refused, and counted.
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
// programs and groups until it is released.
async function page(t, { run = null, filters = null } = {}) {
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
    if (url === '/ops/exam-timetable/preview-courses/') return reply({ ok: true, term: '1448/1', courses: COURSES });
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
const lockRows = ui => Array.from(ui.$('examLockRows').querySelectorAll('tr'));

// The rail: every step, in the page's order, and those on show.
const STEPS = ['calendar', 'students', 'courses', 'fixed', 'linked', 'advanced', 'locked'];
const railItems = ui => Array.from(ui.$('examSetupRail').querySelectorAll('[data-setup-step]'));
const railItem = (ui, key) => railItems(ui).find(item => item.dataset.setupStep === key);
const railLink = (ui, key) => railItem(ui, key).querySelector('.et-rail-link');
const hiddenSteps = ui => railItems(ui).filter(item => item.hidden).map(item => item.dataset.setupStep);
// What a screen reader hears of a node: its text without the parts hidden from it.
const heard = node => Array.from(node.childNodes, child => {
  if (child.nodeType === child.TEXT_NODE) return child.textContent;
  if (child.nodeType !== child.ELEMENT_NODE || child.getAttribute('aria-hidden') === 'true') return '';
  return heard(child);
}).join('');
// Each step on show as it is heard, such as "Courses, 6 selected".
const railHeard = ui => railItems(ui).filter(item => !item.hidden).map(item => heard(railLink(ui, item.dataset.setupStep)));
// Each step on show with how it stands, as `key:state`, or `key:count` from
// its pill: a step with a count shows it, and any other shows none.
const railStates = ui => railItems(ui).filter(item => !item.hidden).map(item => {
  const [shown, said] = item.querySelector('[data-step-state]').children;
  assert.equal(shown.getAttribute('aria-hidden'), 'true');
  assert.ok(said.classList.contains('visually-hidden'));
  const key = item.dataset.setupStep;
  if (item.dataset.state !== 'count') {
    assert.equal(shown.textContent, '', `${key} shows no count`);
    return `${key}:${item.dataset.state}`;
  }
  assert.equal(shown.textContent.replace(/,/g, ''), item.dataset.count, `${key} shows its count`);
  return `${key}:${shown.textContent}`;
});
const stepState = (ui, key) => railStates(ui).find(state => state.startsWith(`${key}:`));
const stepHeard = (ui, key) => heard(railLink(ui, key));

const NAME = AR
  ? { calendar: 'التقويم', students: 'الطلاب', courses: 'المقررات', fixed: 'مواعيد اختبارات ثابتة', linked: 'اختبارات مرتبطة', advanced: 'خيارات متقدمة', locked: 'الأيام والفترات المقفلة' }
  : { calendar: 'Calendar', students: 'Students', courses: 'Courses', fixed: 'Fixed exam times', linked: 'Linked exams', advanced: 'Advanced', locked: 'Locked days and periods' };
const STEP_SAID = AR
  ? { done: '، مكتمل', problem: '، يحتاج إلى مراجعة', todo: '، لم يكتمل', optional: '، اختياري' }
  : { done: ', done', problem: ', needs attention', todo: ', to do', optional: ', optional' };
const COUNTED = AR
  ? { courses: 'المحدد', fixed: 'الثابت', linked: 'المرتبط', locked: 'المقفل' }
  : { courses: 'selected', fixed: 'fixed', linked: 'linked', locked: 'locked' };
// What a step says: its name, then how it stands, or how many it holds.
const say = (key, state) => NAME[key] + (typeof state === 'number'
  ? (AR ? `، ${COUNTED[key]}: ${state}` : `, ${state} ${COUNTED[key]}`)
  : STEP_SAID[state]);

// The build summary: its state, its pill, and the refusal or note under it.
function summary(ui) {
  const problem = ui.$('examBuildProblem');
  return {
    state: ui.$('examBuildPanel').dataset.state,
    said: ui.$('examBuildState').textContent,
    pill: ui.$('examBuildPill').hidden ? null : ui.$('examBuildPill').textContent,
    problem: problem.hidden ? null : plain(problem.textContent),
    note: problem.hidden ? null : problem.classList.contains('is-note'),
  };
}
const STATE = AR
  ? { saved: 'جدول محفوظ مفتوح', load: 'حمّل المقررات للمتابعة', choose: 'اختر مقرراً واحداً على الأقل', check: 'راجع الإعداد قبل البناء', name: 'سمِّ الجدول لبنائه', ready: 'جاهز للبناء' }
  : { saved: 'A saved timetable is open', load: 'Load courses to continue', choose: 'Select at least one course', check: 'Check the setup before building', name: 'Name the timetable to build it', ready: 'Ready to build' };
const ALL_SET = AR ? 'كل شيء جاهز' : 'All set';
const quiet = (state, extra = {}) => ({ state, said: STATE[state], pill: state === 'ready' ? ALL_SET : null, problem: null, note: null, ...extra });
const refused = problem => ({ state: 'check', said: STATE.check, pill: null, problem, note: false });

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
const PER_STUDENT = AR ? 'لكل طالب' : 'per student';
const TARGET = count => `${count} ${PER_STUDENT}`;
const ON = AR ? 'مفعّل' : 'On';
const OFF = AR ? 'غير مفعّل' : 'Off';
const PROGRAMS = (count, total) => (AR ? (count === total ? `الكل ${total}` : `${count} من ${total}`) : (count === total ? `All ${total}` : `${count} of ${total}`));
const GROUPS = { both: AR ? 'طالبات، طلاب' : 'Female, Male', female: AR ? 'طالبات' : 'Female', male: AR ? 'طلاب' : 'Male' };
const LOADED = { courses: '6', seats: '1,168', perPeriod: '0.4', target: TARGET(2), pins: '0', links: '0', locks: null, programs: PROGRAMS(5, 5), groups: GROUPS.both, shuffle: ON };

// The calendar as rows: the weekday names, then each week's days, a day as its
// periods (- open, p a fixed exam time, l locked, b both) and x a day outside
// the run; a row the week grid cannot place starts "flow:".
const bar = node => {
  const locked = node.classList.contains('is-locked');
  const pinned = node.classList.contains('is-pinned');
  return locked && pinned ? 'b' : locked ? 'l' : pinned ? 'p' : '-';
};
const picture = ui => Array.from(ui.$('examBuildCalendar').children, row => {
  if (row.classList.contains('et-cal-head')) return Array.from(row.children, cell => cell.textContent).join(' ');
  const days = Array.from(row.children, cell => (cell.classList.contains('is-out') ? 'x' : Array.from(cell.children, bar).join(''))).join(' ');
  return row.classList.contains('et-cal-flow') ? `flow: ${days}` : days;
});
const HEAD = AR ? 'أحد اثنين ثلاثاء أربعاء خميس' : 'Sun Mon Tue Wed Thu';
const calendarLabel = ui => ui.$('examBuildCalendar').getAttribute('aria-label');
// The line under the calendar, without its key.
const daysLine = ui => Array.from(ui.$('examBuildDays').childNodes).filter(node => node.nodeType === node.TEXT_NODE).map(node => node.textContent).join('');
const calendarKeys = ui => Array.from(ui.$('examBuildDays').querySelectorAll('.et-cal-key'), key => `${key.className.replace('et-cal-key ', '')}:${key.textContent}`);
const KEY = { pinned: AR ? 'موعد ثابت' : 'Fixed exam time', locked: AR ? 'مقفل' : 'Locked' };

const TEXT = {
  invalidDays: AR ? 'عدد أيام الاختبارات يجب أن يكون عدداً صحيحاً من 1 إلى 60.' : 'Exam days must be a whole number from 1 to 60.',
  invalidMax: AR ? 'الحد الأقصى للاختبارات في اليوم يجب أن يكون عدداً صحيحاً من 1 إلى 10.' : 'Max exams/day must be a whole number from 1 to 10.',
  incompletePeriod: index => (AR
    ? `الفترة ${index}: أكمل وقت البداية والنهاية لإتاحة هذه الفترة للتثبيت.`
    : `Period ${index}: Enter both start and end times to make this period available for pinning.`),
  pinNeedsReview: AR ? 'راجع التثبيتات المعلّمة قبل المتابعة.' : 'Resolve the highlighted pins before continuing.',
  linkNeedsReview: AR ? 'راجع الاختبارات المرتبطة المعلّمة قبل المتابعة.' : 'Resolve the highlighted linked exams before continuing.',
  threshold: AR ? 'أدخل عتبة صحيحة من 1 إلى 10 طلاب.' : 'Enter a whole-number enrollment threshold from 1 to 10.',
  lockNotSelected: AR
    ? 'AI212 في Sun 08:00-10:00 المقفلة غير محدد لهذا الجدول. أعد تحديده، أو ألغِ القفل.'
    : 'AI212 in locked Sun 08:00-10:00 is not selected for this timetable. Select it again, or unlock it.',
  lockScope: AR
    ? 'حُفظت الأيام المقفلة لبرامج أو شعب أخرى. اختر البرامج والشعب المحفوظة، أو ألغِ قفل الأيام.'
    : 'The locked days were saved for other programs or sections. Choose the saved programs and sections, or unlock the days.',
  savedNote: AR
    ? 'هذا الجدول محفوظ. استخدم «حفظ التغييرات» أو «إصلاح بأقل تغيير» أو «تحسين الجدول الحالي» أو «إضافة مقررات…» لتعديله. أما «تحميل المقررات» فيبدأ جدولاً جديداً.'
    : 'This timetable is saved. Use Save changes, Fix with fewest moves, Optimize or Add courses… to change it. Load Courses starts a new timetable.',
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

test('the rail names the seven steps in order, each linked to its section; a fresh page shows four of them, to do or optional', async t => {
  const ui = await page(t);
  const rail = ui.$('examSetupRail');
  assert.equal(rail.tagName, 'NAV');
  assert.equal(rail.getAttribute('aria-label'), AR ? 'خطوات الإعداد' : 'Setup steps');
  assert.deepEqual(railItems(ui).map(item => [item.dataset.setupStep, item.querySelector('.et-rail-name').textContent, railLink(ui, item.dataset.setupStep).getAttribute('href')]), [
    ['calendar', NAME.calendar, '#examConfigSection'],
    ['students', NAME.students, '#examScopeSection'],
    ['courses', NAME.courses, '#examCoursesSection'],
    ['fixed', NAME.fixed, '#examPinEditor'],
    ['linked', NAME.linked, '#examLinkEditor'],
    ['advanced', NAME.advanced, '#examOptionsSection'],
    ['locked', NAME.locked, '#examLockEditor'],
  ]);
  // A step chosen on the rail takes the keyboard to its section's heading.
  for (const key of STEPS) {
    const section = ui.$(railLink(ui, key).getAttribute('href').slice(1));
    assert.equal(section.querySelector('h2').getAttribute('tabindex'), '-1', key);
  }
  // Fixed exam times and Linked exams wait for courses; Locked for locks to keep.
  assert.deepEqual(hiddenSteps(ui), ['fixed', 'linked', 'locked']);
  assert.deepEqual(railStates(ui), ['calendar:todo', 'students:todo', 'courses:todo', 'advanced:optional']);
  assert.deepEqual(railHeard(ui), [say('calendar', 'todo'), say('students', 'todo'), say('courses', 'todo'), say('advanced', 'optional')]);
  assert.deepEqual(summary(ui), quiet('load'));
  assert.deepEqual(pick(figures(ui), ['courses', 'seats', 'perPeriod', 'target', 'pins', 'links', 'locks', 'shuffle']), {
    courses: '—', seats: '—', perPeriod: '—', target: TARGET(2), pins: '0', links: '0', locks: null, shuffle: ON,
  });
  assert.equal(ui.$('examBuildTarget').querySelector('small').textContent, PER_STUDENT, 'The unit is set small');
  assert.equal(ui.$('examBuildCalendar').getAttribute('role'), 'img');
  assert.equal(ui.$('examBuildCalendar').hidden, false);
  assert.deepEqual(picture(ui), [HEAD, '--- --- --- --- ---']);
  assert.equal(calendarLabel(ui), AR ? 'أيام الاختبارات: 5 أيام، 3 فترات في اليوم، الأسابيع: 1' : '5 exam days over 1 week, 3 periods a day');
  assert.equal(daysLine(ui), AR ? '5 أيام × 3 فترات = 15 فترةً' : '5 days × 3 periods = 15 exam periods');
  assert.deepEqual(calendarKeys(ui), []);
  assert.equal(ui.$('examBuildDays').querySelector('.et-cal-legend'), null, 'No key with nothing to mark');
});

test('Programs and Student groups sum up the chips as soon as the chips arrive', async t => {
  const filters = hold();
  const ui = await page(t, { filters });
  // No chips yet: nothing to sum up.
  assert.equal(ui.$('progList').querySelector('input'), null);
  assert.deepEqual(pick(figures(ui), ['programs', 'groups']), { programs: '—', groups: '—' });
  filters.release();
  await settled();
  assert.equal(ui.$('progList').querySelectorAll('input:checked').length, 5);
  assert.equal(ui.$('secList').querySelectorAll('input:checked').length, 2);
  // The chips are the form as it stands: a Build would take all five programs
  // and both groups, and the summary says what a Build would make.
  assert.deepEqual(pick(figures(ui), ['programs', 'groups']), { programs: PROGRAMS(5, 5), groups: GROUPS.both });
});

test('Load Courses: Students is done, Courses counts the selected, Fixed and Linked appear, and the summary asks for a name', async t => {
  const ui = await page(t);
  await ui.load();
  assert.deepEqual(hiddenSteps(ui), ['locked']);
  assert.deepEqual(railStates(ui), ['calendar:todo', 'students:done', 'courses:6', 'fixed:optional', 'linked:optional', 'advanced:optional']);
  assert.deepEqual(railHeard(ui), [
    say('calendar', 'todo'), say('students', 'done'), say('courses', 6), say('fixed', 'optional'), say('linked', 'optional'), say('advanced', 'optional'),
  ]);
  assert.deepEqual(summary(ui), quiet('name'));
  assert.deepEqual(figures(ui), LOADED);
  assert.equal(ui.$('buildBtn').disabled, false, 'Build stays enabled: pressed, it says what is missing');
});

test('a name makes the setup ready: Calendar is done, and the summary says "All set"', async t => {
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
  assert.deepEqual(railStates(ui), ['calendar:done', 'students:done', 'courses:problem', 'fixed:optional', 'linked:optional', 'advanced:optional']);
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
  assert.deepEqual(summary(ui), refused(TEXT.invalidDays));
  assert.equal(stepState(ui, 'calendar'), 'calendar:problem');
  assert.equal(stepHeard(ui, 'calendar'), say('calendar', 'problem'));
  // No exam period: no calendar to draw, no line under it, no exams a period.
  assert.equal(ui.$('examBuildCalendar').hidden, true);
  assert.equal(ui.$('examBuildCalendar').children.length, 0);
  // No day, so no week to speak of.
  assert.equal(calendarLabel(ui), AR ? 'أيام الاختبارات: 0 يوم، 3 فترات في اليوم' : '0 exam days, 3 periods a day');
  assert.equal(daysLine(ui), '');
  assert.equal(figures(ui).perPeriod, '—');
  ui.input(ui.$('etNumDays'), '61');
  await settled();
  assert.deepEqual(summary(ui), refused(TEXT.invalidDays));
  ui.input(ui.$('etNumDays'), '5');
  ui.input(ui.$('etMaxPerDay'), '11');
  await settled();
  assert.deepEqual(summary(ui), refused(TEXT.invalidMax));
  assert.equal(figures(ui).target, '—');
  assert.equal(ui.$('examBuildTarget').querySelector('small'), null, 'No unit without a target');
  assert.equal(ui.$('examBuildCalendar').hidden, false);
  assert.deepEqual(picture(ui), [HEAD, '--- --- --- --- ---']);
  ui.input(ui.$('etMaxPerDay'), '3');
  // A period without its end: the calendar keeps the periods that stand.
  ui.input(periodRows(ui)[2].querySelector('.et-period-end'), '');
  await settled();
  assert.deepEqual(summary(ui), refused(TEXT.incompletePeriod(3)));
  assert.equal(figures(ui).target, TARGET(3));
  assert.deepEqual(picture(ui), [HEAD, '-- -- -- -- --']);
  assert.equal(calendarLabel(ui), AR ? 'أيام الاختبارات: 5 أيام، فترتان في اليوم، الأسابيع: 1' : '5 exam days over 1 week, 2 periods a day');
  assert.equal(daysLine(ui), AR ? '5 أيام × فترتان = 10 فترات' : '5 days × 2 periods = 10 exam periods');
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
  assert.deepEqual(summary(ui), refused(TEXT.invalidDays));
  const said = ui.$('examBuildProblem').textContent;
  // The summary only read the form: no status written, the keyboard left alone.
  assert.equal(ui.$('etStatus').textContent, status);
  assert.equal(ui.window.document.activeElement, ui.$('etLabel'));
  assert.equal(await pressBuild(ui), said);
  assert.equal(ui.window.document.activeElement, ui.$('etNumDays'), 'Build takes the keyboard to the field');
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
  assert.equal(ui.$('examBuildDays').querySelector('.et-cal-legend').getAttribute('aria-hidden'), 'true', 'The key is said by the picture\'s own name');
  tick(ui, 'courseList', 'AI212', false);
  await settled();
  assert.equal(stepState(ui, 'fixed'), 'fixed:problem');
  assert.equal(stepHeard(ui, 'fixed'), say('fixed', 'problem'));
  assert.deepEqual(summary(ui), refused(TEXT.pinNeedsReview));
  const said = ui.$('examBuildProblem').textContent;
  assert.equal(await pressBuild(ui), said);
});

test('Exams a period counts a linked exam once, and only its selected courses; a link left half selected needs attention', async t => {
  const ui = await page(t);
  await ui.load();
  ui.input(ui.$('etLabel'), 'Spring finals');
  ui.input(ui.$('etNumDays'), '1');
  await settled();
  assert.deepEqual(picture(ui), [HEAD, '--- x x x x']);
  assert.equal(calendarLabel(ui), AR ? 'أيام الاختبارات: يوم واحد، 3 فترات في اليوم، الأسابيع: 1' : '1 exam day over 1 week, 3 periods a day');
  assert.equal(daysLine(ui), AR ? 'يوم واحد × 3 فترات = 3 فترات' : '1 day × 3 periods = 3 exam periods');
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
  assert.deepEqual(summary(ui), refused(TEXT.linkNeedsReview));
  const said = ui.$('examBuildProblem').textContent;
  assert.equal(await pressBuild(ui), said);
  // Neither course of the link: four exams.
  tick(ui, 'courseList', 'AI212', false);
  await settled();
  assert.equal(figures(ui).perPeriod, '1.3');
});

test('the calendar sets week days in week rows under Sun to Thu, the days outside the run left blank', async t => {
  const ui = await page(t);
  ui.input(ui.$('etNumDays'), '7');
  await settled();
  assert.deepEqual(picture(ui), [HEAD, '--- --- --- --- ---', '--- --- x x x']);
  assert.equal(calendarLabel(ui), AR ? 'أيام الاختبارات: 7 أيام، 3 فترات في اليوم، الأسابيع: 2' : '7 exam days over 2 weeks, 3 periods a day');
  assert.equal(daysLine(ui), AR ? '7 أيام × 3 فترات = 21 فترةً' : '7 days × 3 periods = 21 exam periods');
  // Five days from Tuesday cross into a second week.
  ui.input(ui.$('etNumDays'), '5');
  ui.select('etStartDay', 'Tue');
  await settled();
  assert.deepEqual(picture(ui), [HEAD, 'x x --- --- ---', '--- --- x x x']);
  assert.equal(calendarLabel(ui), AR ? 'أيام الاختبارات: 5 أيام، 3 فترات في اليوم، الأسابيع: 2' : '5 exam days over 2 weeks, 3 periods a day');
  // One period a day.
  periodRows(ui)[2].querySelector('.et-period-remove').click();
  periodRows(ui)[1].querySelector('.et-period-remove').click();
  await settled();
  assert.deepEqual(picture(ui), [HEAD, 'x x - - -', '- - x x x']);
  assert.equal(calendarLabel(ui), AR ? 'أيام الاختبارات: 5 أيام، فترة واحدة في اليوم، الأسابيع: 2' : '5 exam days over 2 weeks, 1 period a day');
  assert.equal(daysLine(ui), AR ? '5 أيام × فترة واحدة = 5 فترات' : '5 days × 1 period = 5 exam periods');
  // No period at all: nothing to draw.
  periodRows(ui)[0].querySelector('.et-period-remove').click();
  await settled();
  assert.equal(ui.$('examBuildCalendar').hidden, true);
  assert.equal(ui.$('examBuildCalendar').children.length, 0);
  assert.equal(calendarLabel(ui), AR ? 'أيام الاختبارات: 5 أيام، 0 فترة في اليوم، الأسابيع: 2' : '5 exam days over 2 weeks, 0 periods a day');
  assert.equal(daysLine(ui), '');
});

test('a saved timetable open: the summary says so, with the note Build gives, and draws its locked and fixed periods', async t => {
  // One exam fixed where it is locked, one fixed elsewhere.
  const pinned = [{ course_code: 'AI212', course_identity: 'ai212-ml', day: 'Sun', period: P1 }, { course_code: 'IS201', course_identity: 'is201-db', day: 'Mon', period: P1 }];
  const ui = await page(t, { run: savedRun({ pinned }) });
  await ui.open();
  assert.deepEqual(summary(ui), { state: 'saved', said: STATE.saved, pill: null, problem: TEXT.savedNote, note: true });
  // Build is hidden while a saved timetable is open, and says the same.
  assert.ok(ui.$('buildBtn').classList.contains('d-none'));
  assert.equal(ui.$('buildBtn').title, ui.$('examBuildProblem').textContent);
  assert.deepEqual(hiddenSteps(ui), []);
  assert.deepEqual(railStates(ui), ['calendar:done', 'students:done', 'courses:6', 'fixed:2', 'linked:optional', 'advanced:optional', 'locked:2']);
  assert.equal(stepHeard(ui, 'fixed'), say('fixed', 2));
  assert.equal(stepHeard(ui, 'locked'), say('locked', 2));
  assert.deepEqual(figures(ui), { ...LOADED, pins: '2', locks: '2' });
  assert.deepEqual(picture(ui), [HEAD, 'bll p-- -l- --- ---']);
  assert.equal(calendarLabel(ui), AR
    ? 'أيام الاختبارات: 5 أيام، 3 فترات في اليوم، الأسابيع: 1، فترات فيها مواعيد ثابتة: 2، فترات مقفلة: 4'
    : '5 exam days over 1 week, 3 periods a day; 2 periods with a fixed exam time; 4 locked periods');
  assert.deepEqual(calendarKeys(ui), [`is-pinned:${KEY.pinned}`, `is-locked:${KEY.locked}`]);
  assert.equal(daysLine(ui), AR ? '5 أيام × 3 فترات = 15 فترةً' : '5 days × 3 periods = 15 exam periods');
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
  assert.equal(daysLine(ui), AR ? '3 أيام × 3 فترات = 9 فترات' : '3 days × 3 periods = 9 exam periods');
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
  assert.deepEqual(summary(ui), { state: 'saved', said: STATE.saved, pill: null, problem: TEXT.savedNote, note: true });
  assert.equal(await pressBuild(ui), TEXT.savedNote);
});

test('Load Courses from a saved timetable with locks: Locked stays a step and a row, and the calendar keeps the locks until each is unlocked', async t => {
  const ui = await page(t, { run: savedRun() });
  await ui.open();
  await ui.load();
  assert.deepEqual(summary(ui), quiet('ready'), 'The saved name comes along');
  assert.deepEqual(railStates(ui), ['calendar:done', 'students:done', 'courses:6', 'fixed:optional', 'linked:optional', 'advanced:optional', 'locked:2']);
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
  assert.deepEqual(summary(ui), refused(TEXT.lockNotSelected));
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
  assert.deepEqual(summary(ui), refused(TEXT.lockScope));
  assert.equal(stepState(ui, 'locked'), 'locked:problem');
  said = ui.$('examBuildProblem').textContent;
  assert.equal(await pressBuild(ui), said);
});

test('Programs and Student groups follow the chips, and Students needs attention while none is chosen', async t => {
  const ui = await page(t);
  await ui.load();
  tick(ui, 'progList', 'IS', false);
  await settled();
  // Another scope unloads the courses: back to the first step.
  assert.deepEqual(summary(ui), quiet('load'));
  assert.deepEqual(pick(figures(ui), ['courses', 'seats', 'perPeriod', 'programs', 'groups']), {
    courses: '—', seats: '—', perPeriod: '—', programs: PROGRAMS(4, 5), groups: GROUPS.both,
  });
  assert.deepEqual(hiddenSteps(ui), ['fixed', 'linked', 'locked']);
  assert.deepEqual(railStates(ui), ['calendar:todo', 'students:todo', 'courses:todo', 'advanced:optional']);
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
  assert.equal(figures(ui).groups, '—');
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
  ui.$('etRelaxThin').click();
  ui.input(ui.$('etThinThreshold'), '11');
  await settled();
  assert.equal(stepState(ui, 'advanced'), 'advanced:problem');
  assert.equal(stepHeard(ui, 'advanced'), say('advanced', 'problem'));
  assert.deepEqual(summary(ui), refused(TEXT.threshold));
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

test('Show is a radio group whose choices count their courses whatever the search, follow the ticks, and filter the list', async t => {
  const ui = await page(t);
  await ui.load();
  const show = ui.$('courseVisibility');
  assert.equal(show.getAttribute('role'), 'radiogroup');
  assert.equal(ui.$(show.getAttribute('aria-labelledby')).textContent, AR ? 'عرض' : 'Show');
  const LABEL = AR ? { all: 'الكل', selected: 'المحددة', unselected: 'غير المحددة', online: 'الإلكترونية' } : { all: 'All', selected: 'Selected', unselected: 'Not selected', online: 'Online' };
  const choices = () => Array.from(show.querySelectorAll('label'), label => {
    const radio = label.querySelector('input[type="radio"]');
    return `${radio.value}${radio.checked ? '*' : ''}|${label.textContent.trim()}`;
  });
  const choose = value => Array.from(show.querySelectorAll('input')).find(radio => radio.value === value).click();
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
  choose('unselected');
  assert.deepEqual(listed(), ['AI212', 'IS201']);
  assert.equal(choices()[2], `unselected*|${LABEL.unselected} 2`);
  choose('online');
  assert.deepEqual(listed(), ['CS111 (2)']);
  choose('selected');
  assert.deepEqual(listed(), ['AI225', 'CS111 (1)', 'CS111 (2)', 'MATH101']);
  // A tick moves a course between the choices, and the list follows.
  tick(ui, 'courseList', 'CS111 (2)', false);
  await settled();
  assert.deepEqual(listed(), ['AI225', 'CS111 (1)', 'MATH101']);
  assert.deepEqual(choices(), [`all|${LABEL.all} 6`, `selected*|${LABEL.selected} 3`, `unselected|${LABEL.unselected} 3`, `online|${LABEL.online} 1`]);
  choose('all');
  assert.equal(listed().length, 6);
});

test('a step on the rail takes its section to the top and the keyboard to its heading, and is marked current', async t => {
  const ui = await page(t);
  await ui.load();
  const current = () => railItems(ui).filter(item => railLink(ui, item.dataset.setupStep).getAttribute('aria-current') === 'step').map(item => item.dataset.setupStep);
  // jsdom lays nothing out: no step is current until one is chosen.
  assert.deepEqual(current(), []);
  ui.scrolled.length = 0;
  ui.focused.length = 0;
  const click = new ui.window.MouseEvent('click', { bubbles: true, cancelable: true });
  railLink(ui, 'courses').querySelector('.et-rail-name').dispatchEvent(click);
  assert.equal(click.defaultPrevented, true, 'No jump to the anchor');
  assert.equal(ui.window.location.hash, '');
  assert.deepEqual(ui.scrolled.map(({ element, options }) => [element.id, options]), [['examCoursesSection', { behavior: 'smooth', block: 'start' }]]);
  assert.equal(ui.window.document.activeElement, ui.$('examCoursesHeading'));
  assert.deepEqual(ui.focused.map(({ element, options }) => [element.id, options]), [['examCoursesHeading', { preventScroll: true }]]);
  assert.deepEqual(current(), ['courses']);
  // Another step takes the mark.
  railLink(ui, 'fixed').click();
  assert.deepEqual(current(), ['fixed']);
  assert.equal(ui.scrolled.at(-1).element, ui.$('examPinEditor'));
  assert.equal(ui.window.document.activeElement, ui.$('examPinHeading'));
  // A click on the rail beside its steps does nothing.
  const scrolls = ui.scrolled.length;
  const beside = new ui.window.MouseEvent('click', { bubbles: true, cancelable: true });
  ui.$('examSetupRail').dispatchEvent(beside);
  assert.equal(beside.defaultPrevented, false);
  assert.equal(ui.scrolled.length, scrolls);
  assert.deepEqual(current(), ['fixed']);
});

test('with reduced motion asked for, a step\'s section comes to the top at once', async t => {
  const ui = await page(t);
  ui.window.matchMedia = query => ({ matches: query === '(prefers-reduced-motion: reduce)', media: query, addEventListener() {}, removeEventListener() {} });
  railLink(ui, 'advanced').click();
  assert.deepEqual(ui.scrolled.map(({ element, options }) => [element.id, options]), [['examOptionsSection', { behavior: 'auto', block: 'start' }]]);
  assert.equal(ui.window.document.activeElement, ui.$('examOptionsHeading'));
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

test('a step is drawn again only when how it stands changes, and a figure or the calendar only when its own value does', async t => {
  const ui = await page(t);
  await ui.load();
  const mark = key => railItem(ui, key).querySelector('[data-step-state]').firstChild;
  const calendarMark = mark('calendar');
  const coursesMark = mark('courses');
  const seats = ui.$('examBuildSeats').firstChild;
  const target = ui.$('examBuildTarget').querySelector('small');
  const week = ui.$('examBuildCalendar').children[1];
  ui.$('etRandomize').click();
  await settled();
  assert.equal(figures(ui).shuffle, OFF);
  assert.equal(mark('calendar'), calendarMark);
  assert.equal(mark('courses'), coursesMark);
  assert.equal(ui.$('examBuildSeats').firstChild, seats);
  assert.equal(ui.$('examBuildTarget').querySelector('small'), target);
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

test('the setup opened again draws the rail again; set open while open, it draws nothing', async t => {
  const ui = await page(t);
  await ui.load();
  const details = ui.$('examSetupDetails');
  let drawn = 0;
  const draw = ui.window.renderSetupRail;
  ui.window.renderSetupRail = (...args) => { drawn += 1; return draw(...args); };
  // A refused Build sets open on the open setup. That changes nothing, and a
  // draw answering it would answer itself, for ever, if a draw ever set it.
  details.open = true;
  await settled();
  assert.equal(drawn, 0);
  details.open = false;
  await settled();
  assert.equal(drawn, 1);
  details.open = true;
  await settled();
  assert.equal(drawn, 2, 'Opened again, the rail finds the step in view');
});
