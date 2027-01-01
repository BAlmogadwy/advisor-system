/*
 * The exam side panel (docs/EXAM-TIMETABLE-UI.md section 11): one
 * exam beside the board - where it sits and what holds it there, its students,
 * seats, rooms and sections, the exams that share its students, and its other
 * times ranked as the Move dialog ranks them. Executed through
 * tests/test_exam_frontend_interactions.py in English and in Arabic; the
 * unmodified page scripts run against fake HTTP answers only. Focus is kept as
 * a browser keeps it: a hidden, inert or disabled element cannot take it.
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
const say = (en, ar) => (AR ? ar : en);
const read = name => fs.readFileSync(path.join(__dirname, '../../static/js', name), 'utf8');
// In the page's order: base.html's shared scripts and menus, then the page's own.
const SOURCES = ['shared-utils.js', 'icons.js', 'ux-controls.js', 'exam-review.js'].map(name => [name, read(name)]);
const PAGE = read('page-exam-timetable.js');
const AFTER = ['exam-student-export.js', 'exam-roster.js', 'exam-roster-drawer.js'].map(name => [name, read(name)]);
const settle = () => new Promise(resolve => setImmediate(resolve));
const settled = async (times = 6) => { for (let i = 0; i < times; i++) await settle(); };
const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
// A state the page reaches on a timer: waited for, up to two seconds, so a
// slow machine does not fail what a fast one passes.
const waitFor = async (check, ms = 2000) => {
  const end = Date.now() + ms;
  while (!check() && Date.now() < end) await pause(20);
  return check();
};
const text = node => (node?.textContent || '').replace(/\s+/g, ' ').trim();
// Codes, days and periods sit in left-to-right isolates inside Arabic text.
const ISOLATES = new RegExp(`[${String.fromCharCode(0x2066)}-${String.fromCharCode(0x2069)}]`, 'g');
const plain = value => String(value ?? '').replace(ISOLATES, '').replace(/\s+/g, ' ').trim();

const DAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu'];
const [P1, P2, P3] = ['08:00-10:00', '10:30-12:30', '13:00-15:00'];
const PERIODS = [P1, P2, P3];
const BASE = [
  { course_code: 'AI212', source_course_code: 'AI212', course_name: 'MACHINE LEARNING', course_identity: 'ai212-ml', enrolled_count: 40, credit_hours: 3, programs: ['AI', 'CS'], term: 1 },
  { course_code: 'CS111', source_course_code: 'CS111', course_name: 'Fundamentals of Programming', course_identity: 'cs111-fundamentals', enrolled_count: 31, credit_hours: 3, programs: ['CS'], term: 2 },
  { course_code: 'IS201', source_course_code: 'IS201', course_name: 'Databases', course_identity: 'is201-db', enrolled_count: 22, credit_hours: 3, programs: ['IS'], term: 3 },
  { course_code: 'MATH101', source_course_code: 'MATH101', course_name: 'Calculus I', course_identity: 'math101-calc', enrolled_count: 27, credit_hours: 4, programs: ['AI', 'CS'], term: 1 },
];
// Seven more exams, each sharing students with AI212 (the shared-student tests).
const PEER_COUNTS = [9, 8, 7, 6, 5, 4, 4];
const PEERS = PEER_COUNTS.map((shared, index) => ({
  course_code: `XA10${index + 1}`, source_course_code: `XA10${index + 1}`, course_name: `Peer ${['One', 'Two', 'Three', 'Four', 'Five', 'Six', 'Seven'][index]}`,
  course_identity: `xa10${index + 1}-peer`, enrolled_count: 20, credit_hours: 3, programs: ['AI'], term: 1, shared,
}));
const PLACES = {
  AI212: ['Sun', P1], CS111: ['Mon', P2], IS201: ['Tue', P3], MATH101: ['Wed', P1],
  // Same time, the same day, a day apart, then two further off.
  XA101: ['Sun', P1], XA102: ['Sun', P2], XA103: ['Mon', P3], XA104: ['Wed', P2], XA105: ['Thu', P1], XA106: ['Thu', P2], XA107: ['Thu', P3],
};
const RUN_ID = 23;

const AI_ROOMS = [
  { room_code: 'B2-201', building: 'B2', section: 'M1', student_count: 10, room_capacity: 20 },
  { room_code: 'B1-101', building: 'B1', section: 'F1', student_count: 30, room_capacity: 40 },
];
// 25 women and 15 men in three sections, one of them not matched to a record.
const AI_SECTIONS = [
  { section: 'F1', gender: 'F', student_count: 25, mapping_status: 'mapped' },
  { section: 'M1', gender: 'M', student_count: 10, mapping_status: 'mapped' },
  { section: 'M2', gender: 'M', student_count: 5, mapping_status: 'unmapped' },
];

// A saved run: `extra` exams are added to the base four, `edit(run)` changes it.
function savedRun({ peers = false, overlaps = null, edit = null } = {}) {
  const slots = DAYS.flatMap(day => PERIODS.map(period => ({ day, period })));
  slots.forEach((slot, index) => { slot.index = index; });
  const list = [...BASE, ...(peers ? PEERS : [])];
  const schedule = list.map(course => {
    const [day, period] = PLACES[course.course_code];
    const { shared, ...entry } = course;
    return { ...entry, day, period, slot_index: slots.findIndex(slot => slot.day === day && slot.period === period), rooms: course.course_code === 'AI212' ? AI_ROOMS.map(room => ({ ...room })) : [] };
  });
  const run = {
    ok: true, run_id: RUN_ID, run_revision: 0, label: 'Spring finals', primary_status: 'clean', status_flags: [],
    input_fingerprint: 'inspector-inputs', enrollment_source: 'scraper_timetable', exam_term: '1448/1', running_term: '1448/1', assign_rooms: true,
    created_at: '2026-11-29T08:00:00', saved_at: '2026-11-30T09:05:00',
    courses: schedule.map(entry => entry.course_code), courses_count: schedule.length, students_count: 120,
    schedule, slots, enrollment_scope: { programs: ['AI', 'CS', 'IS'], sections: ['F', 'M'] },
    credit_map: Object.fromEntries(schedule.map(entry => [entry.course_code, entry.credit_hours])),
    pinned: [], linked_exams: [],
    section_enrollment: { AI212: AI_SECTIONS.map(group => ({ ...group })) },
    exam_review: {
      version: 1, enrollment_source: 'scraper_timetable',
      student_overlaps: overlaps || (peers ? PEERS.map(peer => ({ course_a: 'AI212', course_b: peer.course_code, shared_students: peer.shared })) : []),
    },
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
  if (edit) edit(run);
  return run;
}

const reply = (data, status = 200) => ({
  ok: status < 400, status, redirected: false, url: '',
  headers: { get: name => (name.toLowerCase() === 'content-type' ? 'application/json' : null) },
  json: async () => JSON.parse(JSON.stringify(data)),
});
function hold() {
  let release;
  const promise = new Promise(resolve => { release = resolve; });
  return { promise, release };
}
const LEVELS = ['rule_breaks', 'unseated', 'seats_short', 'over_limit', 'heavy_day', 'multi_exam_day', 'spacing'];
const option = (day, period, verdict, changes = {}, extra = {}) => ({
  day, period, slot_index: 0, verdict, levels: {},
  changes: { ...Object.fromEntries(LEVELS.map(level => [level, 0])), ...changes },
  clashes_with: [], same_day_with: [], ...extra,
});
const rankedAnswer = (body, options) => ({
  ok: true, course_code: body.course_code, course_identity: body.course_identity, editor_revision: body.editor_revision,
  members: [body.course_code], current: { day: 'Sun', period: P1, levels: {} }, options, seats_counted: false,
});
// Better, unchanged and worse; Fri has no cell on the board.
const RANKED = [
  option('Mon', P1, 'better', { multi_exam_day: -4, spacing: 100 }),
  option('Tue', P2, 'same'),
  option('Thu', P3, 'worse', { rule_breaks: 1 }, { clashes_with: [{ courses: ['CS111'], students: 12 }] }),
];
const answering = options => (url, request) => (url === '/ops/exam-timetable/move-options/'
  ? reply(rankedAnswer(JSON.parse(request.body), options)) : undefined);

// The page, courses loaded and a timetable open on request.
async function page(t, { run = savedRun(), courses = null, onRequest = null, delay = 0, other = null } = {}) {
  const errors = [];
  const virtualConsole = new VirtualConsole();
  virtualConsole.on('jsdomError', error => errors.push(error));
  const dom = new JSDOM(template, { url: 'http://exam.test/exam-timetable/', runScripts: 'outside-only', virtualConsole });
  const { window } = dom;
  t.after(() => { window.close(); assert.deepEqual(errors.map(error => error.message), []); });
  window.localStorage.setItem('exam-timetable-live-update', 'off');
  window.notify = { error() {}, success() {} };
  window.dlg = { confirm: async () => true, prompt: async () => false };
  window.HTMLElement.prototype.scrollIntoView = function () {};
  // Focus as a browser keeps it: not on a hidden, inert or disabled element,
  // nor in a closed dialog; a focused element that becomes so drops it.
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
  const catalog = courses || run.schedule.map(({ day, period, slot_index, rooms, ...course }) => course);
  const requests = [];
  window.fetch = async (url, options = {}) => {
    requests.push({ url, ...options });
    if (onRequest) {
      const answered = await onRequest(url, options);
      if (answered !== undefined) return answered;
    }
    if (url === '/ops/exam-timetable/filters/') return reply({ ok: true, programs: run.enrollment_scope.programs, sections: run.enrollment_scope.sections });
    if (url.startsWith('/ops/exam-timetable/list/')) {
      return reply({ ok: true, runs: [{ id: RUN_ID, label: run.label }, { id: RUN_ID + 1, label: 'Autumn finals' }], total: 2, total_pages: 1, page: 1 });
    }
    if (url === `/ops/exam-timetable/${RUN_ID}/`) return reply(run);
    if (other && url === `/ops/exam-timetable/${other.run_id}/`) return reply(other);
    if (url === '/ops/exam-timetable/preview-courses/') return reply({ ok: true, term: '1448/1', courses: catalog });
    if (String(url).split('?')[0] === '/ops/exam-timetable/jobs/active/') return reply({ ok: true, job: null });
    if (url === '/ops/exam-timetable/move-options/') return reply(rankedAnswer(JSON.parse(options.body), []));
    // The student list and the setup's other courses are not under test: refused.
    if (/\/(rosters|scope-courses)\//.test(String(url))) return reply({ ok: false, error: 'Not under test' }, 503);
    const error = new Error(`Unexpected HTTP request: ${url}`);
    errors.push(error);
    throw error;
  };
  window.__examJobPoll = { first: 0, quick: 0, steady: 0, slow: 0, slowAfter: 0, announce: 0, reveal: 0, stall: 0, minShown: 0, backoff: [0, 0, 0, 0], timeout: 2000, checkRetry: 30 };
  window.__examCardClickDelay = delay;
  window.__examStudentExportTiming = { debounce: 0, revoke: 0, busy: [0, 0] };
  const context = dom.getInternalVMContext();
  SOURCES.forEach(([filename, code]) => vm.runInContext(code, context, { filename }));
  vm.runInContext(`const LANGUAGE_CODE = ${JSON.stringify(language)};\n${PAGE}`, context, { filename: 'page-exam-timetable.js' });
  AFTER.forEach(([filename, code]) => vm.runInContext(code, context, { filename }));
  const $ = id => window.document.getElementById(id);
  await settle();
  $('loadCoursesBtn').click();
  await settled();
  const ui = {
    window, $, requests, run,
    doc: window.document,
    open: async () => {
      $('historyList').querySelector('.et-run-info').click();
      await settled(10);
    },
    card: code => [...$('schedGrid').querySelectorAll('.et-course')].find(item => item.dataset.course === code),
    details: code => ui.card(code).querySelector('[data-exam-details]'),
    cell: (day, period) => [...$('schedGrid').querySelectorAll('td[data-day]')].find(item => item.dataset.day === day && item.dataset.period === period),
    place: code => {
      const home = ui.card(code)?.closest('td[data-day]');
      return home ? [home.dataset.day, home.dataset.period] : null;
    },
    drop: (code, day, period) => {
      const target = ui.cell(day, period);
      assert.ok(target, `no cell ${day} ${period}`);
      for (const type of ['dragover', 'drop']) {
        const event = new window.Event(type, { bubbles: true, cancelable: true });
        Object.defineProperty(event, 'dataTransfer', { value: { dropEffect: 'none', effectAllowed: 'move', setData() {}, getData: () => code } });
        target.dispatchEvent(event);
      }
    },
    // A click on the card itself (not a button): the panel opens after the card-click wait.
    click: (code, detail = 1) => ui.card(code).querySelector('.et-course-code').dispatchEvent(new window.MouseEvent('click', { bubbles: true, detail })),
    key: (element, name) => {
      const event = new window.KeyboardEvent('keydown', { key: name, bubbles: true, cancelable: true });
      element.dispatchEvent(event);
      return event;
    },
    // The panel for `code`, opened with its Details button and its first answer in.
    inspect: async code => {
      ui.details(code).click();
      await settled();
    },
    moveRequests: () => requests.filter(request => request.url === '/ops/exam-timetable/move-options/'),
    shown: () => $('examInspector').hidden === false,
    times: (id = 'examInspectorTimes') => [...$(id).querySelectorAll('li.et-time')],
    // Two clicks on a card pin it, or take its pin off; a pinned card carries a pin.
    pin: code => ui.card(code).querySelector('.et-course-code').dispatchEvent(new window.MouseEvent('dblclick', { bubbles: true, detail: 2 })),
    pinned: code => Boolean(ui.card(code).querySelector('.et-pin-mark')),
  };
  return ui;
}
async function opened(t, options = {}) {
  const ui = await page(t, options);
  await ui.open();
  return ui;
}

const when = row => row.querySelector('.et-time-when').textContent;
// A place is said as its day and the time it begins.
const DAY_SAID = AR ? { Sun: 'الأحد', Mon: 'الاثنين', Tue: 'الثلاثاء', Wed: 'الأربعاء', Thu: 'الخميس' } : Object.fromEntries(DAYS.map(day => [day, day]));
const at = (day, period) => `${DAY_SAID[day]} ${period.split('-')[0]}`;
const TEXT = {
  loading: say('Ranking the other times for this exam…', 'جارٍ ترتيب الأوقات الأخرى لهذا الاختبار…'),
  summary: say('Better: 1, no change: 1, worse: 1', 'أفضل: 1، دون تغيير: 1، أسوأ: 1'),
  pinned: say('This exam is pinned. Unpin it to see other times for it and move it.', 'هذا الاختبار مثبت. ألغِ تثبيته لعرض أوقات أخرى له ونقله.'),
  lockedOut: (code, day, period) => (AR ? `${code} في فترة مقفلة (${at(day, period)}). ألغِ قفلها أولاً.` : `${code} is in a locked period (${at(day, period)}). Unlock it first.`),
  moved: say('Moved since the last save', 'نُقل منذ آخر حفظ'),
  pinnedState: say('Pinned', 'مثبت'),
  lockedState: say('In a locked period', 'في فترة مقفلة'),
  notPlaced: say('Not placed (Overflow slot)', 'لم يُوزَّع (فترة إضافية (تجاوز))'),
  notPinnable: say('An exam that is not placed cannot be pinned: move it to a time first.', 'اختبار لم يُوزَّع لا يُثبَّت: انقله إلى وقت أولاً.'),
  meta: say('Term 1, AI, CS', 'الفصل 1، AI، CS'),
  sharedUnavailable: say('Shared-student data is unavailable. Check changes to refresh it.', 'بيانات الطلاب المشتركين غير متاحة. تحقق من التغييرات لتحديثها.'),
  noShared: say('No other selected exam shares its students.', 'لا يشترك أي اختبار آخر محدد في طلابه.'),
  sourceReview: say('Review the course source first; then the other times can be ranked.', 'راجِع مصدر المقررات أولاً، ثم تُرتَّب الأوقات الأخرى.'),
  worse: n => say(`${n} that ${n === 1 ? 'makes' : 'make'} the timetable worse`, `مواعيد تجعل الجدول أسوأ: ${n}`),
  noOther: say('There is no other open time for this exam.', 'لا يوجد وقت آخر مفتوح لهذا الاختبار.'),
  rooms: {
    unplaced: say('Not placed, so it has no room.', 'لم يُوزَّع، فلا قاعة له.'),
    without: say('This timetable was built without rooms.', 'بُني هذا الجدول دون قاعات.'),
    none: say('No room yet: the next check assigns one.', 'لم تُخصَّص له قاعة بعد: يُخصِّصها الفحص التالي.'),
    stale: say('Rooms from the last check: check the changes to assign rooms to the board as it is now.', 'قاعات آخر فحص: افحص التغييرات لتخصيص القاعات للجدول كما هو الآن.'),
  },
  relation: { 'same-period': say('Same time', 'في الوقت نفسه'), 'same-day': say('Same day', 'في اليوم نفسه'), 'adjacent-day': say('A day apart', 'بفارق يوم') },
  showAll: say('Show all', 'عرض الكل'),
  showFewer: say('Fewer', 'عرض أقل'),
  sharedStatus: say('1 at the same time, 1 on the same day', '1 في الوقت نفسه، 1 في اليوم نفسه'),
  gender: say('25 women, 15 men', 'طالبات 25، طلاب 15'),
  sectionsMissing: say('1 not recorded', '1 غير مسجلة'),
  buildings: say('in 2 buildings', 'في مبنيين'),
  notCalculated: say('Not calculated', 'لم يُحسب'),
  noRooms: say('Rooms not assigned', 'دون قاعات'),
  roomSeats: (a, b) => say(`${a} of ${b}`, `${a} من ${b}`),
};

// ── Opening and closing ──────────────────────────────────────

test('a click on a card opens its panel after the card-click wait, marks the card and its Details button, and leaves the others', async t => {
  const ui = await opened(t, { delay: 20 });
  assert.equal(ui.shown(), false, 'closed until asked');
  ui.click('CS111');
  assert.equal(ui.shown(), false, 'it waits for a possible second click');
  await pause(60);
  assert.equal(ui.shown(), true);
  assert.equal(text(ui.$('examInspectorCode')), 'CS111');
  assert.equal(ui.card('CS111').classList.contains('et-inspected'), true);
  assert.equal(ui.details('CS111').getAttribute('aria-expanded'), 'true');
  for (const code of ['AI212', 'IS201', 'MATH101']) {
    assert.equal(ui.card(code).classList.contains('et-inspected'), false, code);
    assert.equal(ui.details(code).getAttribute('aria-expanded'), 'false', code);
  }
  assert.equal(ui.$('examInspector').closest('.et-schedule-layout').classList.contains('et-has-inspector'), true);
  // A card click on another exam moves the panel there.
  ui.click('IS201');
  await pause(60);
  assert.equal(text(ui.$('examInspectorCode')), 'IS201');
  assert.equal(ui.card('CS111').classList.contains('et-inspected'), false);
  assert.equal(ui.details('CS111').getAttribute('aria-expanded'), 'false');
  assert.equal(ui.card('IS201').classList.contains('et-inspected'), true);
});

test('a double-click on a card pins it and opens no panel', async t => {
  const ui = await opened(t, { delay: 20 });
  ui.click('CS111', 1);
  ui.click('CS111', 2);
  ui.card('CS111').querySelector('.et-course-code').dispatchEvent(new ui.window.MouseEvent('dblclick', { bubbles: true, detail: 2 }));
  await pause(60);
  assert.equal(ui.shown(), false);
  assert.equal(ui.pinned('CS111'), true);
  assert.equal(ui.moveRequests().length, 0);
});

test('Details opens the panel at once and takes the keyboard to its title; pressed again for the same exam it closes', async t => {
  const ui = await opened(t, { delay: 5000 });
  ui.details('AI212').click();
  assert.equal(ui.shown(), true, 'no wait for the button');
  assert.equal(ui.$('examInspectorTitle').getAttribute('tabindex'), '-1');
  assert.equal(ui.doc.activeElement, ui.$('examInspectorTitle'));
  ui.details('AI212').click();
  assert.equal(ui.shown(), false);
  assert.equal(ui.details('AI212').getAttribute('aria-expanded'), 'false');
  assert.equal(ui.card('AI212').classList.contains('et-inspected'), false);
  assert.equal(ui.$('examInspector').closest('.et-schedule-layout').classList.contains('et-has-inspector'), false);
});

test('the Close button and Escape close the panel and return the keyboard to the card\'s Details button', async t => {
  const ui = await opened(t);
  await ui.inspect('MATH101');
  ui.$('examInspectorClose').focus();
  ui.$('examInspectorClose').click();
  assert.equal(ui.shown(), false);
  assert.equal(ui.doc.activeElement, ui.details('MATH101'));
  // Escape from inside the panel does the same; from elsewhere it does nothing.
  await ui.inspect('MATH101');
  const outside = ui.key(ui.$('loadCoursesBtn'), 'Escape');
  assert.equal(outside.defaultPrevented, false);
  assert.equal(ui.shown(), true);
  ui.$('examInspectorTitle').focus();
  const escape = ui.key(ui.$('examInspectorTitle'), 'Escape');
  assert.equal(escape.defaultPrevented, true);
  assert.equal(ui.shown(), false);
  assert.equal(ui.doc.activeElement, ui.details('MATH101'));
});

test('a tap on a card opens its panel onto its title, and closing gives the keyboard to the card\'s button', async t => {
  const ui = await opened(t);
  ui.click('CS111');
  await pause(20);
  assert.equal(ui.doc.activeElement, ui.$('examInspectorTitle'));
  ui.key(ui.$('examInspectorTitle'), 'Escape');
  assert.equal(ui.shown(), false);
  assert.equal(ui.doc.activeElement, ui.details('CS111'));
});

test('a board drawn again under the keyboard gives it back to the same card\'s Details button', async t => {
  const ui = await opened(t);
  ui.drop('CS111', 'Thu', P1);
  await settled();
  const before = ui.details('MATH101');
  before.focus();
  before.dispatchEvent(new ui.window.KeyboardEvent('keydown', { key: 'z', ctrlKey: true, bubbles: true, cancelable: true }));
  assert.deepEqual(ui.place('CS111'), ['Mon', P2], 'Ctrl+Z undid the move');
  assert.notEqual(ui.details('MATH101'), before, 'the board was drawn again');
  assert.equal(ui.doc.activeElement, ui.details('MATH101'));
});

test('the panel closes by itself when its course is unticked, and the keyboard goes to the board', async t => {
  const ui = await opened(t);
  await ui.inspect('IS201');
  assert.equal(ui.doc.activeElement, ui.$('examInspectorTitle'));
  const box = ui.$('courseList').querySelector('input[value="IS201"]');
  assert.ok(box, 'the course is listed');
  box.checked = false;
  box.dispatchEvent(new ui.window.Event('change', { bubbles: true }));
  await settled();
  assert.equal(ui.shown(), false);
  assert.equal(ui.card('IS201')?.classList.contains('et-inspected') ?? false, false);
  assert.equal(ui.doc.activeElement, ui.card('IS201') ? ui.details('IS201') : ui.$('schedGrid'));
});

test('the panel closes by itself when another timetable is opened', async t => {
  const other = savedRun({ edit: run => { run.run_id = RUN_ID + 1; run.label = 'Autumn finals'; run.schedule = run.schedule.slice(1); run.courses = run.courses.slice(1); run.courses_count = 3; } });
  const ui = await opened(t, { other, courses: savedRun().schedule.map(({ day, period, slot_index, rooms, ...course }) => course) });
  await ui.inspect('AI212');
  assert.equal(ui.shown(), true);
  ui.$('historyList').querySelectorAll('.et-run-info')[1].click();
  await settled(10);
  assert.equal(ui.card('AI212'), undefined);
  assert.equal(ui.shown(), false);
  assert.equal(ui.card('CS111').classList.contains('et-inspected'), false);
});

test('while the builder is busy the panel is inert and busy like the board', async t => {
  const draft = hold();
  const ui = await opened(t, { onRequest: url => (url === '/ops/exam-timetable/draft-impact/' ? draft.promise : undefined) });
  await ui.inspect('AI212');
  assert.equal(ui.$('examInspector').inert, false);
  ui.drop('CS111', 'Thu', P1);
  await settled();
  ui.$('saveLoadedBtn').click();
  await settled();
  assert.equal(ui.$('schedGrid').inert, true, 'the board is busy: the request is in flight');
  assert.equal(ui.$('examInspector').inert, true);
  assert.equal(ui.$('examInspector').getAttribute('aria-busy'), 'true');
  draft.release(reply({ ok: false, error: 'Fixture ends here' }, 409));
  await settled(10);
  assert.equal(ui.$('examInspector').inert, false);
  assert.equal(ui.$('examInspector').getAttribute('aria-busy'), 'false');
});

test('while the builder works the panel waits to ask, and asks once it is done', async t => {
  const draft = hold();
  const ranked = answering(RANKED);
  const ui = await opened(t, { onRequest: (url, request) => (url === '/ops/exam-timetable/draft-impact/' ? draft.promise : ranked(url, request)) });
  await ui.inspect('AI212');
  assert.equal(ui.moveRequests().length, 1);
  // The board changes, then a Save keeps the builder at work past the wait.
  ui.drop('CS111', 'Thu', P1);
  await settled();
  ui.$('saveLoadedBtn').click();
  await settled();
  assert.equal(ui.$('examInspector').inert, true, 'the builder is at work');
  await pause(900);
  assert.equal(ui.moveRequests().length, 1, 'nothing is asked while it works');
  draft.release(reply({ ok: false, error: 'Fixture ends here' }, 409));
  await settled(10);
  assert.equal(ui.$('examInspector').inert, false);
  assert.ok(await waitFor(() => ui.times().length === 2), 'asked once it is done');
  assert.equal(ui.moveRequests().length, 2);
});

// ── What the panel says about the exam ───────────────────────

test('the header gives code, name in title case, term and programmes, and the day and the time it begins', async t => {
  const ui = await opened(t);
  await ui.inspect('AI212');
  assert.equal(text(ui.$('examInspectorCode')), 'AI212');
  assert.equal(text(ui.$('examInspectorName')), 'Machine Learning', 'MACHINE LEARNING shown as a name');
  assert.equal(plain(ui.$('examInspectorMeta').textContent), TEXT.meta);
  const bdi = ui.$('examInspectorWhen').querySelector('bdi');
  assert.equal(bdi.textContent, at('Sun', P1));
  assert.equal(ui.$('examInspectorWhen').title, P1, 'the whole period on a hover');
  assert.equal(ui.$('examInspectorWhen').classList.contains('is-unplaced'), false);
  assert.equal(ui.$('examInspectorState').hidden, true, 'nothing holds it');
  assert.equal(ui.$('examInspectorState').children.length, 0);
});

test('an exam in the Overflow slot says it is not placed, cannot be pinned, and has no room', async t => {
  const run = savedRun({ edit: saved => {
    const exam = saved.schedule.find(entry => entry.course_code === 'MATH101');
    Object.assign(exam, { day: 'OVERFLOW', period: null, slot_index: null });
  } });
  const second = await opened(t, { run });
  await second.inspect('MATH101');
  assert.equal(plain(second.$('examInspectorWhen').textContent), TEXT.notPlaced);
  assert.equal(second.$('examInspectorWhen').classList.contains('is-unplaced'), true);
  assert.equal(second.$('examInspectorWhen').querySelector('bdi'), null);
  assert.equal(second.$('examInspectorPin').getAttribute('aria-disabled'), 'true');
  assert.equal(second.$('examInspectorActionNote').textContent, TEXT.notPinnable);
  assert.equal(second.$('examInspectorRoomsStatus').textContent, TEXT.rooms.unplaced);
  assert.equal(second.$('examInspectorRoomList').hidden, true);
  second.$('examInspectorPin').click();
  assert.equal(second.$('examInspectorPin').getAttribute('aria-pressed'), 'false', 'an aria-disabled button does nothing');
});

test('the state list names what holds the exam: moved since the save, pinned, linked, in a locked period', async t => {
  const ui = await opened(t);
  await ui.inspect('CS111');
  assert.equal(ui.$('examInspectorState').hidden, true);
  ui.drop('CS111', 'Thu', P2);
  await settled();
  assert.deepEqual([...ui.$('examInspectorState').children].map(item => [item.className, item.textContent]), [['is-moved', TEXT.moved]]);
  assert.equal(ui.$('examInspectorState').hidden, false);
  ui.$('examInspectorPin').click();
  await settled();
  assert.deepEqual([...ui.$('examInspectorState').children].map(item => item.className), ['is-pinned', 'is-moved']);
  assert.equal(ui.$('examInspectorState').children[0].textContent, TEXT.pinnedState);
  // Back where the save had it, and unpinned: nothing holds it.
  ui.$('undoExamBtn').click();
  ui.$('undoExamBtn').click();
  await settled();
  assert.deepEqual(ui.place('CS111'), ['Mon', P2]);
  assert.equal(ui.$('examInspectorState').hidden, true);
});

test('a linked exam names its partners, and a locked period says so', async t => {
  const linked = await opened(t, { run: savedRun({ edit: run => {
    run.linked_exams = [{ members: [
      { course_code: 'CS111', course_identity: 'cs111-fundamentals' },
      { course_code: 'IS201', course_identity: 'is201-db' },
    ] }];
    // Linked exams sit as one.
    run.schedule.find(entry => entry.course_code === 'IS201').day = 'Mon';
    run.schedule.find(entry => entry.course_code === 'IS201').period = P2;
    run.schedule.find(entry => entry.course_code === 'IS201').slot_index = 4;
  } }) });
  await linked.inspect('CS111');
  const item = linked.$('examInspectorState').querySelector('li.is-linked');
  assert.ok(item, 'a linked state');
  assert.equal(item.textContent, say('Linked with IS201', 'مرتبط مع IS201'));
  const ui = await opened(t);
  const lock = [...ui.$('schedGrid').querySelectorAll('[data-lock-day]')].find(button => button.dataset.lockDay === 'Sun' && !button.dataset.lockPeriod);
  lock.click();
  await settled();
  await ui.inspect('AI212');
  assert.equal(ui.$('examInspectorState').querySelector('li.is-locked').textContent, TEXT.lockedState);
});

// ── Actions ──────────────────────────────────────────────────

test('Move opens the Move dialog for the exam, and closing the dialog returns the keyboard to Move', async t => {
  const ui = await opened(t, { onRequest: answering(RANKED) });
  await ui.inspect('CS111');
  ui.$('examInspectorMove').focus();
  ui.$('examInspectorMove').click();
  assert.equal(ui.$('examMoveDialog').open, true);
  assert.match(ui.$('examMoveTitle').textContent, /CS111/);
  ui.$('cancelExamMove').click();
  assert.equal(ui.$('examMoveDialog').open, false);
  assert.equal(ui.doc.activeElement, ui.$('examInspectorMove'));
  assert.equal(ui.shown(), true, 'the panel stays');
});

test('Pin pins the exam as a double-click on its card does, aria-pressed follows, and Undo restores', async t => {
  const ui = await opened(t);
  await ui.inspect('CS111');
  assert.equal(ui.$('examInspectorPin').getAttribute('aria-pressed'), 'false');
  ui.$('examInspectorPin').click();
  await settled();
  assert.equal(ui.$('examInspectorPin').getAttribute('aria-pressed'), 'true');
  assert.equal(ui.pinned('CS111'), true);
  ui.$('undoExamBtn').click();
  await settled();
  assert.equal(ui.$('examInspectorPin').getAttribute('aria-pressed'), 'false');
  assert.equal(ui.pinned('CS111'), false);
  ui.$('examInspectorPin').click();
  ui.$('examInspectorPin').click();
  assert.equal(ui.$('examInspectorPin').getAttribute('aria-pressed'), 'false', 'pressed twice: unpinned');
  // The re-rank the last edit owes is sent before the page is closed.
  await pause(450);
  await settled();
});

test('a pinned exam: Move stays reachable but refuses and says why, and no other times are asked for', async t => {
  const ui = await opened(t, { run: savedRun({ edit: run => { run.pinned = [{ course_code: 'CS111', course_identity: 'cs111-fundamentals', day: 'Mon', period: P2 }]; } }) });
  const before = ui.requests.length;
  await ui.inspect('CS111');
  assert.equal(ui.$('examInspectorMove').getAttribute('aria-disabled'), 'true');
  assert.equal(ui.$('examInspectorMove').getAttribute('aria-describedby'), 'examInspectorActionNote');
  assert.equal(ui.$('examInspectorMove').disabled, false);
  assert.equal(ui.$('examInspectorActionNote').hidden, false);
  assert.equal(ui.$('examInspectorActionNote').textContent, TEXT.pinned);
  assert.equal(ui.$('examInspectorPin').hasAttribute('aria-disabled'), false, 'unpinning is allowed');
  assert.equal(ui.$('examInspectorPin').getAttribute('aria-pressed'), 'true');
  assert.equal(ui.$('examInspectorTimesHeading').closest('section').hidden, true, 'the reason is said once, under the buttons');
  assert.equal(ui.requests.length, before, 'no request for a pinned exam');
  ui.$('examInspectorMove').click();
  assert.equal(ui.$('examMoveDialog').open, false, 'an aria-disabled button does nothing');
  // Unpinned, it asks.
  ui.$('examInspectorPin').click();
  await settled();
  assert.equal(ui.$('examInspectorMove').hasAttribute('aria-disabled'), false);
  assert.equal(ui.$('examInspectorActionNote').hidden, true);
  assert.equal(ui.$('examInspectorTimesHeading').closest('section').hidden, false);
});

test('a locked period: Move and Pin both refuse with the lock as the reason, and nothing is asked for', async t => {
  const ui = await opened(t);
  const lock = [...ui.$('schedGrid').querySelectorAll('[data-lock-day]')].find(button => button.dataset.lockDay === 'Sun' && !button.dataset.lockPeriod);
  lock.click();
  await settled();
  const before = ui.requests.length;
  await ui.inspect('AI212');
  const reason = TEXT.lockedOut('AI212', 'Sun', P1);
  assert.equal(plain(ui.$('examInspectorActionNote').textContent), reason);
  for (const id of ['examInspectorMove', 'examInspectorPin']) {
    assert.equal(ui.$(id).getAttribute('aria-disabled'), 'true', id);
    assert.equal(ui.$(id).getAttribute('aria-describedby'), 'examInspectorActionNote', id);
  }
  assert.equal(ui.$('examInspectorTimesHeading').closest('section').hidden, true, 'said once');
  assert.equal(ui.requests.length, before);
  const status = ui.$('etStatus').textContent;
  assert.equal(ui.$('examLockRefusal').hidden, true);
  ui.$('examInspectorPin').click();
  ui.$('examInspectorMove').click();
  assert.equal(ui.$('examMoveDialog').open, false);
  assert.equal(ui.$('examInspectorPin').getAttribute('aria-pressed'), 'false');
  // The panel already says why: a press on a refused button says nothing more.
  assert.equal(ui.$('examLockRefusal').hidden, true);
  assert.equal(ui.$('etStatus').textContent, status);
});

// ── Other times ──────────────────────────────────────────────

test('opening sends one request with the Move dialog\'s payload and lists the better and the equal times, the worse ones folded', async t => {
  const ui = await opened(t, { onRequest: answering([...RANKED, option('Fri', P1, 'better')]) });
  await ui.inspect('AI212');
  assert.equal(ui.moveRequests().length, 1);
  const [request] = ui.moveRequests();
  assert.equal(request.method, 'POST');
  const body = JSON.parse(request.body);
  assert.equal(body.mode, 'move_options');
  assert.equal(body.course_code, 'AI212');
  assert.equal(body.course_identity, 'ai212-ml');
  assert.equal(body.previous_run_id, RUN_ID);
  assert.equal(typeof body.editor_revision, 'number');
  assert.deepEqual(body.base_schedule.map(entry => [entry.course_code, entry.day, entry.period]).slice(0, 2), [['AI212', 'Sun', P1], ['CS111', 'Mon', P2]]);
  assert.equal(ui.$('examInspectorTimesStatus').textContent, '', 'the list speaks for itself');
  assert.equal(ui.$('examInspectorTimesStatus').classList.contains('is-error'), false);
  const rows = ui.times();
  assert.deepEqual(rows.map(when), [at('Mon', P1), at('Tue', P2)], 'Fri has no cell on the board');
  assert.deepEqual(rows.map(row => row.className), ['et-time is-better', 'et-time is-same']);
  assert.deepEqual(rows.map(row => row.querySelector('.et-time-word').textContent), say(['Better', 'No clash'], ['أفضل', 'لا تعارض']));
  assert.deepEqual(rows.map(row => plain(row.querySelector('button[data-inspector-option]').getAttribute('aria-label'))),
    say([`Move AI212 to ${at('Mon', P1)}: Better`, `Move AI212 to ${at('Tue', P2)}: No clash`], [`نقل AI212 إلى ${at('Mon', P1)}: أفضل`, `نقل AI212 إلى ${at('Tue', P2)}: لا تعارض`]));
  assert.deepEqual([...rows[0].querySelectorAll('.et-move-change')].map(change => text(change)),
    say(['Students with 2+ exams in a day −4', 'Exams of one program and term closer together'],
      ['طلاب لديهم اختباران أو أكثر في يوم واحد −4', 'اختبارات البرنامج والفصل الدراسي نفسه أكثر تقارباً']),
    'what the move changes, each number after its word');
  assert.equal(rows[1].querySelector('.et-move-changes'), null, 'nothing changes, so nothing is listed');
  // Worse times wait, closed, in their own list.
  assert.equal(ui.$('examInspectorWorse').hidden, false);
  assert.equal(ui.$('examInspectorWorse').open, false);
  assert.equal(ui.$('examInspectorWorseSummary').textContent, TEXT.worse(1));
  const [worse] = ui.times('examInspectorWorseList');
  assert.equal(when(worse), at('Thu', P3));
  assert.equal(worse.className, 'et-time is-worse is-clash');
  assert.equal(worse.querySelector('.et-time-word').textContent, say('Clash', 'تعارض'));
  assert.match(worse.querySelector('.et-move-detail').textContent, /CS111/);
});

test('with no time as good the worse times are open; with no open time at all it says so', async t => {
  const ui = await opened(t, { onRequest: answering([RANKED[2]]) });
  await ui.inspect('AI212');
  assert.equal(ui.$('examInspectorTimes').hidden, true);
  assert.equal(ui.$('examInspectorWorse').open, true);
  assert.equal(ui.times('examInspectorWorseList').length, 1);
  assert.match(ui.$('examInspectorTimesStatus').textContent, say(/No other time keeps the timetable as good/, /لا يوجد وقت آخر يُبقي الجدول بالجودة نفسها/));
  const empty = await opened(t, { onRequest: answering([]) });
  await empty.inspect('AI212');
  assert.equal(empty.$('examInspectorTimesStatus').textContent, TEXT.noOther);
  assert.equal(empty.$('examInspectorTimes').hidden, true);
  assert.equal(empty.$('examInspectorWorse').hidden, true);
});

test('a refused or failed request is said as the dialog says it, in an error status', async t => {
  const ui = await opened(t, { onRequest: url => (url === '/ops/exam-timetable/move-options/' ? reply({ ok: false, error: 'The board changed.' }, 409) : undefined) });
  await ui.inspect('AI212');
  assert.equal(ui.$('examInspectorTimesStatus').textContent, say('Other times could not be ranked: The board changed.',
    'تعذّر ترتيب الأوقات الأخرى: لم يقبل الخادم الجدول المعروض كما هو. أعد تحميل الجدول ثم حاول مرة أخرى.'));
  assert.equal(ui.$('examInspectorTimesStatus').classList.contains('is-error'), true);
  assert.equal(ui.times().length, 0);
  // A later good answer clears the error.
  const good = await opened(t, { onRequest: answering(RANKED) });
  await good.inspect('AI212');
  assert.equal(good.$('examInspectorTimesStatus').classList.contains('is-error'), false);
});

test('a setup the request cannot be built from is said in the panel: the setup keeps its status and stays closed, and the keyboard stays', async t => {
  const ui = await opened(t, { onRequest: answering(RANKED) });
  await ui.inspect('AI212');
  assert.equal(ui.moveRequests().length, 1);
  const status = ui.$('etStatus').textContent;
  const setup = ui.$('examSetupDetails');
  assert.equal(setup.hidden, true);
  // A threshold out of range: the Move dialog's request cannot be built.
  ui.$('etRelaxThin').click();
  ui.$('etThinThreshold').value = '0';
  ui.$('etThinThreshold').dispatchEvent(new ui.window.Event('input', { bubbles: true }));
  ui.$('examInspectorTitle').focus();
  assert.ok(await waitFor(() => ui.$('examInspectorTimesStatus').classList.contains('is-error')), 'the panel says why');
  const problem = say('Enter a whole-number enrollment threshold from 1 to 10.', 'أدخل عتبة صحيحة من 1 إلى 10 طلاب.');
  assert.equal(ui.moveRequests().length, 1, 'nothing to send');
  assert.equal(ui.$('examInspectorTimesStatus').textContent, say(`Other times could not be ranked: ${problem}`, `تعذّر ترتيب الأوقات الأخرى: ${problem}`));
  assert.equal(ui.$('examInspectorTimesStatus').classList.contains('is-error'), true);
  assert.equal(ui.$('etStatus').textContent, status, 'the setup\'s status is left as it was');
  assert.equal(setup.hidden, true, 'the setup stays closed');
  assert.equal(ui.doc.activeElement, ui.$('examInspectorTitle'), 'the keyboard stays in the panel');
  // Asked for in person, the Move dialog still says it at the setup.
  ui.$('examInspectorMove').click();
  assert.equal(ui.$('etStatus').textContent, problem);
});

// Focus on a control inside the setup, as a person tabbing there leaves it.
const focusInSetup = (ui, control) => {
  ui.$('examSetupTab').click();
  for (let node = control.parentElement; node; node = node.parentElement) if (node.tagName === 'DETAILS') node.open = true;
  control.focus();
  assert.equal(ui.doc.activeElement, control);
};

test('a pin that needs review is said in the panel, and the pin editor is not drawn again under the keyboard', async t => {
  const ui = await opened(t, { onRequest: answering(RANKED) });
  await ui.inspect('AI212');
  // MATH101 pinned, then unticked: its pin needs review.
  ui.pin('MATH101');
  const box = ui.$('courseList').querySelector('input[value="MATH101"]');
  box.checked = false;
  box.dispatchEvent(new ui.window.Event('change', { bubbles: true }));
  await settled();
  const remove = ui.$('examPinRows').querySelector('.et-pin-invalid [data-pin-remove]');
  assert.ok(remove, 'the pin is marked for review');
  focusInSetup(ui, remove);
  const status = ui.$('etStatus').textContent;
  assert.ok(await waitFor(() => ui.$('examInspectorTimesStatus').classList.contains('is-error')), 'the panel says why');
  assert.equal(ui.doc.activeElement, remove, 'the keyboard stays on the pin');
  assert.equal(ui.$('etStatus').textContent, status);
});

test('a link that needs review is said in the panel, and the link editor is not drawn again under the keyboard', async t => {
  const ui = await opened(t, { run: savedRun({ edit: run => {
    run.linked_exams = [{ members: [
      { course_code: 'CS111', course_identity: 'cs111-fundamentals' },
      { course_code: 'IS201', course_identity: 'is201-db' },
    ] }];
    run.schedule.find(entry => entry.course_code === 'IS201').day = 'Mon';
    run.schedule.find(entry => entry.course_code === 'IS201').period = P2;
    run.schedule.find(entry => entry.course_code === 'IS201').slot_index = 4;
  } }), onRequest: answering(RANKED) });
  await ui.inspect('AI212');
  // IS201 unticked: the link has one member left and needs review.
  const box = ui.$('courseList').querySelector('input[value="IS201"]');
  box.checked = false;
  box.dispatchEvent(new ui.window.Event('change', { bubbles: true }));
  await settled();
  const remove = ui.$('examLinkRows').querySelector('.et-link-invalid [data-link-remove]');
  assert.ok(remove, 'the link is marked for review');
  focusInSetup(ui, remove);
  const status = ui.$('etStatus').textContent;
  assert.ok(await waitFor(() => ui.$('examInspectorTimesStatus').classList.contains('is-error')), 'the panel says why');
  assert.equal(ui.doc.activeElement, remove, 'the keyboard stays on the link');
  assert.equal(ui.$('etStatus').textContent, status);
});

test('a lock the timetable no longer has room for is said in the panel, not at the board', async t => {
  const ui = await opened(t, { onRequest: answering(RANKED) });
  const lock = [...ui.$('schedGrid').querySelectorAll('[data-lock-day]')].find(button => button.dataset.lockDay === 'Thu' && !button.dataset.lockPeriod);
  lock.click();
  await settled();
  await ui.inspect('AI212');
  const requests = ui.moveRequests().length;
  const status = ui.$('etStatus').textContent;
  // Four days: locked Thursday, with no exam in it, leaves the timetable.
  ui.$('etNumDays').value = '4';
  ui.$('etNumDays').dispatchEvent(new ui.window.Event('input', { bubbles: true }));
  ui.$('examInspectorTitle').focus();
  assert.ok(await waitFor(() => ui.$('examInspectorTimesStatus').classList.contains('is-error')), 'the panel says why');
  assert.equal(ui.moveRequests().length, requests, 'nothing to send');
  assert.ok(plain(ui.$('examInspectorTimesStatus').textContent).includes(DAY_SAID.Thu));
  assert.equal(ui.$('examLockRefusal').hidden, true, 'the board says nothing');
  assert.equal(ui.$('etStatus').textContent, status);
  assert.equal(ui.doc.activeElement, ui.$('examInspectorTitle'));
});

test('a timetable whose course source needs review asks for nothing and says so', async t => {
  const ui = await opened(t, { run: savedRun({ edit: run => { run.enrollment_source = 'registered'; } }) });
  const before = ui.requests.length;
  await ui.inspect('AI212');
  assert.equal(ui.$('examInspectorTimesStatus').textContent, TEXT.sourceReview);
  assert.equal(ui.requests.length, before);
});

test('choosing a time moves the exam there in one Undo step, takes the keyboard to its time, and asks again for the new board after the wait', async t => {
  const ui = await opened(t, { onRequest: answering(RANKED) });
  await ui.inspect('AI212');
  assert.equal(ui.moveRequests().length, 1);
  const pressed = Date.now();
  ui.times()[0].querySelector('button').click();
  assert.deepEqual(ui.place('AI212'), ['Mon', P1]);
  assert.equal(ui.doc.activeElement, ui.$('examInspectorWhen'));
  assert.equal(ui.$('examInspectorWhen').textContent, at('Mon', P1));
  assert.equal(ui.$('examInspectorTimesStatus').textContent, TEXT.loading);
  assert.equal(ui.times().length, 0, 'the old list is dropped at once');
  assert.equal(ui.moveRequests().length, 1, 'not yet: a moment to wait');
  assert.ok(await waitFor(() => ui.moveRequests().length === 2), 'then it asks');
  assert.ok(Date.now() - pressed >= 380, 'never sooner than the wait');
  await waitFor(() => ui.times().length);
  const body = JSON.parse(ui.moveRequests()[1].request?.body ?? ui.moveRequests()[1].body);
  assert.deepEqual(body.base_schedule.find(entry => entry.course_code === 'AI212') && [body.base_schedule.find(entry => entry.course_code === 'AI212').day, body.base_schedule.find(entry => entry.course_code === 'AI212').period], ['Mon', P1], 'for the board as it is now');
  assert.deepEqual(ui.times().map(when), [at('Mon', P1), at('Tue', P2)]);
  // One Undo puts it back, and the panel follows.
  ui.$('undoExamBtn').click();
  assert.deepEqual(ui.place('AI212'), ['Sun', P1]);
  assert.equal(ui.$('examInspectorWhen').textContent, at('Sun', P1));
  ui.$('redoExamBtn').click();
  assert.deepEqual(ui.place('AI212'), ['Mon', P1]);
});

test('edits to the board re-rank after the wait: several edits inside it send one request', async t => {
  const ui = await opened(t, { onRequest: answering(RANKED) });
  await ui.inspect('AI212');
  assert.equal(ui.moveRequests().length, 1);
  ui.drop('CS111', 'Thu', P1);
  await pause(100);
  ui.drop('IS201', 'Thu', P2);
  await pause(100);
  ui.$('undoExamBtn').click();
  assert.equal(ui.$('examInspectorTimesStatus').textContent, TEXT.loading);
  assert.equal(ui.moveRequests().length, 1, 'still waiting');
  await pause(550);
  assert.equal(ui.moveRequests().length, 2, 'one request for the whole run of edits');
  assert.equal(ui.times().length, 2);
  // A pin changes the board's inputs too.
  ui.pin('MATH101');
  await pause(550);
  assert.equal(ui.moveRequests().length, 3);
});

test('the panel drawn again for the same board asks nothing more and keeps its times', async t => {
  const ui = await opened(t, { run: savedRun({ peers: true }), onRequest: answering(RANKED) });
  await ui.inspect('AI212');
  assert.equal(ui.moveRequests().length, 1);
  // Show all draws the panel again; the board is as it was.
  ui.$('examInspectorSharedMore').click();
  assert.equal(ui.times().length, 2, 'the times stay');
  await pause(450);
  assert.equal(ui.moveRequests().length, 1);
  assert.equal(ui.times().length, 2);
});

test('an answer for an older board, or for another exam, is dropped', async t => {
  const first = hold();
  const second = hold();
  const waiting = [first, second];
  const ui = await opened(t, { onRequest: (url, request) => {
    if (url !== '/ops/exam-timetable/move-options/') return undefined;
    const body = JSON.parse(request.body);
    return waiting.shift().promise.then(options => reply(rankedAnswer(body, options)));
  } });
  await ui.inspect('AI212');
  // The board changes while the answer is on its way.
  ui.drop('CS111', 'Thu', P1);
  first.release([option('Tue', P3, 'better')]);
  await settled();
  assert.equal(ui.times().length, 0, 'the answer for the older board is not shown');
  assert.equal(ui.$('examInspectorTimesStatus').textContent, TEXT.loading);
  await pause(450);
  second.release([option('Tue', P2, 'same')]);
  await settled();
  assert.deepEqual(ui.times().map(when), [at('Tue', P2)]);
  // Another exam opened while the first one's answer is on its way.
  const slow = hold();
  const queue = [slow];
  const other = await opened(t, { onRequest: (url, request) => {
    if (url !== '/ops/exam-timetable/move-options/') return undefined;
    const body = JSON.parse(request.body);
    const next = queue.shift();
    return next ? next.promise.then(options => reply(rankedAnswer(body, options))) : reply(rankedAnswer(body, [option('Mon', P3, 'same')]));
  } });
  await other.inspect('AI212');
  await other.inspect('CS111');
  await settled();
  assert.deepEqual(other.times().map(when), [at('Mon', P3)]);
  slow.release([option('Tue', P1, 'better')]);
  await settled();
  assert.deepEqual(other.times().map(when), [at('Mon', P3)], 'AI212\'s late answer is not CS111\'s');
});

test('the Move dialog lists the panel\'s times without a second request, and asks again once the board has changed', async t => {
  const ui = await opened(t, { onRequest: answering(RANKED) });
  await ui.inspect('AI212');
  assert.equal(ui.moveRequests().length, 1);
  ui.$('examInspectorMove').click();
  await settled();
  assert.equal(ui.$('examMoveDialog').open, true);
  assert.deepEqual([...ui.$('examMoveSuggestList').querySelectorAll('.et-move-option-when')].map(item => item.textContent), [at('Mon', P1), at('Tue', P2)]);
  assert.equal(ui.$('examMoveSuggestStatus').textContent, TEXT.summary);
  assert.equal(ui.moveRequests().length, 1, 'no second request for the same board');
  ui.$('cancelExamMove').click();
  // The board changed: the panel's answer is stale, so the dialog asks for itself.
  ui.drop('CS111', 'Thu', P1);
  await settled();
  ui.$('examInspectorMove').click();
  await settled();
  assert.equal(ui.moveRequests().length, 2);
});

test('the Move dialog takes the panel\'s times only for the board they were ranked for', async t => {
  const ui = await opened(t, { onRequest: answering(RANKED) });
  await ui.inspect('AI212');
  assert.equal(ui.moveRequests().length, 1);
  // A setup value the panel has not been told of yet (no event has run): the
  // board the dialog would rank is no longer the one the panel ranked.
  ui.$('etLabel').value = 'Spring finals, second sitting';
  ui.$('examInspectorMove').click();
  await settled();
  assert.equal(ui.$('examMoveDialog').open, true);
  assert.equal(ui.moveRequests().length, 2, 'the dialog asks for itself');
});

// ── Shared students ──────────────────────────────────────────

const peerButtons = ui => [...ui.$('examInspectorShared').querySelectorAll('button.et-peer')];

test('shared students: a count of exams, the top five by shared students, and Show all / Show fewer for the rest', async t => {
  const ui = await opened(t, { run: savedRun({ peers: true }), onRequest: answering(RANKED) });
  await ui.inspect('AI212');
  assert.equal(ui.$('examInspectorSharedStatus').textContent, TEXT.sharedStatus);
  assert.equal(ui.$('examInspectorSharedCount').textContent, '7');
  const peers = peerButtons(ui);
  assert.deepEqual(peers.map(button => button.dataset.inspectorPeer), ['XA101', 'XA102', 'XA103', 'XA104', 'XA105']);
  assert.deepEqual(peers.map(button => button.className.replace('et-peer ', '')), ['is-same-period', 'is-same-day', 'is-adjacent-day', 'is-separated', 'is-separated']);
  // Each button names the exam, what it shares, when it sits and how it relates.
  const label = plain(peers[0].getAttribute('aria-label'));
  for (const part of ['XA101', 'Peer One', '9', at('Sun', P1), TEXT.relation['same-period']]) assert.ok(label.includes(part), `${part} in ${label}`);
  assert.ok(plain(peers[2].getAttribute('aria-label')).includes(TEXT.relation['adjacent-day']));
  // In Arabic the code and the time sit in isolates, as the lock labels' do.
  if (AR) {
    const [ltr, own, close] = [0x2066, 0x2068, 0x2069].map(code => String.fromCharCode(code));
    for (const part of [`${ltr}XA101${close}`, `${own}${at('Sun', P1)}${close}`]) assert.ok(peers[0].getAttribute('aria-label').includes(part), part);
  }
  const more = ui.$('examInspectorSharedMore');
  assert.equal(more.hidden, false);
  assert.equal(more.textContent, TEXT.showAll);
  assert.equal(more.getAttribute('aria-expanded'), 'false');
  more.click();
  assert.deepEqual(peerButtons(ui).map(button => button.dataset.inspectorPeer), ['XA101', 'XA102', 'XA103', 'XA104', 'XA105', 'XA106', 'XA107'], 'a tie is ordered by code');
  assert.equal(more.textContent, TEXT.showFewer);
  assert.equal(more.getAttribute('aria-expanded'), 'true');
  more.click();
  assert.equal(peerButtons(ui).length, 5);
  assert.equal(more.getAttribute('aria-expanded'), 'false');
});

test('with five peers or fewer there is nothing more to show', async t => {
  const ui = await opened(t, { run: savedRun({ peers: true, overlaps: [
    { course_a: 'AI212', course_b: 'XA101', shared_students: 9 },
    { course_a: 'XA102', course_b: 'AI212', shared_students: 3 },
  ] }), onRequest: answering(RANKED) });
  await ui.inspect('AI212');
  assert.deepEqual(peerButtons(ui).map(button => button.dataset.inspectorPeer), ['XA101', 'XA102']);
  assert.equal(ui.$('examInspectorSharedMore').hidden, true);
  assert.equal(ui.$('examInspectorSharedStatus').textContent, TEXT.sharedStatus);
});

test('exams that share as many students are listed by code, in whatever order the run gives them', async t => {
  const overlaps = [...PEERS].reverse().map(peer => ({ course_a: peer.course_code, course_b: 'AI212', shared_students: 4 }));
  const ui = await opened(t, { run: savedRun({ peers: true, overlaps, edit: run => { run.schedule.reverse(); } }), onRequest: answering(RANKED) });
  await ui.inspect('AI212');
  ui.$('examInspectorSharedMore').click();
  assert.deepEqual(peerButtons(ui).map(button => button.dataset.inspectorPeer), ['XA101', 'XA102', 'XA103', 'XA104', 'XA105', 'XA106', 'XA107']);
});

test('a shared-student button opens that exam in the panel, and Show on the board colours the board by its students', async t => {
  const ui = await opened(t, { run: savedRun({ peers: true }), onRequest: answering(RANKED) });
  await ui.inspect('AI212');
  peerButtons(ui)[1].click();
  await settled();
  assert.equal(text(ui.$('examInspectorCode')), 'XA102');
  assert.equal(ui.doc.activeElement, ui.$('examInspectorTitle'));
  assert.equal(ui.card('XA102').classList.contains('et-inspected'), true);
  assert.equal(ui.card('AI212').classList.contains('et-inspected'), false);
  assert.equal(ui.moveRequests().at(-1) && JSON.parse(ui.moveRequests().at(-1).body).course_code, 'XA102', 'its own other times are asked for');
  // XA102 shares with AI212 only: one exam.
  assert.equal(ui.$('examInspectorSharedStatus').textContent, say('1 on the same day', '1 في اليوم نفسه'));
  assert.equal(ui.$('examInspectorSharedCount').textContent, '1');
  assert.equal(ui.$('examReviewMode').value, 'size', 'not yet');
  ui.$('examInspectorSharedBoard').click();
  await settled();
  assert.equal(ui.$('examReviewMode').value, 'students');
  assert.match(ui.$('examRelatedSummary').textContent, /XA102/);
  assert.equal(ui.$('examRelatedSummary').hidden, false);
});

test('without measured shared students the panel says so and lists nothing; with no peers it says that', async t => {
  const unavailable = await opened(t, { run: savedRun({ peers: true, edit: run => { delete run.exam_review; } }), onRequest: answering(RANKED) });
  await unavailable.inspect('AI212');
  assert.equal(unavailable.$('examInspectorSharedStatus').textContent, TEXT.sharedUnavailable);
  assert.equal(unavailable.$('examInspectorShared').hidden, true);
  assert.equal(peerButtons(unavailable).length, 0);
  assert.equal(unavailable.$('examInspectorSharedMore').hidden, true);
  assert.equal(unavailable.$('examInspectorSharedBoard').hidden, true);
  const none = await opened(t, { onRequest: answering(RANKED) });
  await none.inspect('AI212');
  assert.equal(none.$('examInspectorSharedStatus').textContent, TEXT.noShared);
  assert.equal(peerButtons(none).length, 0);
  assert.equal(none.$('examInspectorSharedBoard').hidden, true);
});

// ── Facts and rooms ──────────────────────────────────────────

const figure = (ui, id) => ui.$(id).querySelector('.et-inspector-figure')?.textContent;
const detail = (ui, id) => ui.$(id).querySelector('.et-inspector-figure-detail')?.textContent;

test('the facts: students with the women and men, seats used, rooms and buildings, and sections', async t => {
  const ui = await opened(t, { onRequest: answering(RANKED) });
  await ui.inspect('AI212');
  assert.equal(figure(ui, 'examInspectorStudents'), '40');
  assert.equal(plain(detail(ui, 'examInspectorStudents')), TEXT.gender);
  assert.equal(figure(ui, 'examInspectorSeats'), TEXT.roomSeats(40, 60));
  assert.equal(detail(ui, 'examInspectorSeats'), '67%');
  assert.equal(figure(ui, 'examInspectorRoomCount'), '2');
  assert.equal(detail(ui, 'examInspectorRoomCount'), TEXT.buildings);
  assert.equal(figure(ui, 'examInspectorSections'), '3');
  assert.equal(detail(ui, 'examInspectorSections'), TEXT.sectionsMissing);
});

test('sections that are all recorded need no word, and a split that does not add up to the students is not shown', async t => {
  const ui = await opened(t, { run: savedRun({ edit: run => {
    run.section_enrollment.AI212[2].mapping_status = 'mapped';
    run.section_enrollment.AI212[0].student_count = 20;
  } }) });
  await ui.inspect('AI212');
  assert.equal(figure(ui, 'examInspectorSections'), '3');
  assert.equal(detail(ui, 'examInspectorSections'), undefined);
  assert.equal(figure(ui, 'examInspectorStudents'), '40');
  assert.equal(detail(ui, 'examInspectorStudents'), undefined, '20 + 15 is not 40');
});

test('a figure the run never measured is a dash for the eye and its reason for a screen reader', async t => {
  const ui = await opened(t, { run: savedRun({ edit: run => { delete run.section_enrollment; } }) });
  await ui.inspect('CS111');
  for (const id of ['examInspectorSeats', 'examInspectorRoomCount', 'examInspectorSections']) {
    const dash = ui.$(id).querySelector('.et-inspector-figure');
    assert.equal(dash.textContent, '—', id);
    assert.equal(dash.getAttribute('aria-hidden'), 'true', id);
    assert.equal(ui.$(id).querySelector('.visually-hidden').textContent, TEXT.notCalculated, id);
  }
  assert.equal(figure(ui, 'examInspectorStudents'), '31');
  assert.equal(detail(ui, 'examInspectorStudents'), undefined, 'no split without its sections');
  // Built without rooms, the reason is that.
  const without = await opened(t, { run: savedRun({ edit: run => { run.assign_rooms = false; run.schedule.forEach(entry => { entry.rooms = []; }); } }) });
  await without.inspect('AI212');
  assert.equal(without.$('examInspectorSeats').querySelector('.visually-hidden').textContent, TEXT.noRooms);
  assert.equal(without.$('examInspectorRoomCount').querySelector('.visually-hidden').textContent, TEXT.noRooms);
  assert.equal(without.$('examInspectorRoomsStatus').textContent, TEXT.rooms.without);
});

test('the rooms: each room with its sections and seats, in building order, and what the status says of them', async t => {
  const ui = await opened(t, { onRequest: answering(RANKED) });
  await ui.inspect('AI212');
  const rows = [...ui.$('examInspectorRoomList').children];
  assert.deepEqual(rows.map(row => [...row.children].map(part => plain(part.textContent))), [['B1-101', 'F1', TEXT.roomSeats(30, 40)], ['B2-201', 'M1', TEXT.roomSeats(10, 20)]]);
  assert.equal(ui.$('examInspectorRoomList').hidden, false);
  assert.equal(ui.$('examInspectorRoomsStatus').hidden, true, 'rooms as checked: nothing to add');
  // Moved and not checked yet: the rooms are the last check's.
  ui.drop('AI212', 'Thu', P2);
  await settled();
  assert.equal(ui.$('examInspectorRoomsStatus').hidden, false);
  assert.equal(ui.$('examInspectorRoomsStatus').textContent, TEXT.rooms.stale);
  assert.equal(ui.$('examInspectorRoomList').children.length, 2);
  // Placed with none: the next check assigns one.
  await ui.inspect('CS111');
  assert.equal(ui.$('examInspectorRoomsStatus').textContent, TEXT.rooms.none);
  assert.equal(ui.$('examInspectorRoomList').hidden, true);
});

test('a room that holds merged sections names them all', async t => {
  const run = savedRun({ edit: saved => { saved.schedule.find(entry => entry.course_code === 'AI212').rooms[0].merged_from = ['M1', 'M2']; } });
  const ui = await opened(t, { run, onRequest: answering(RANKED) });
  await ui.inspect('AI212');
  const rows = [...ui.$('examInspectorRoomList').children].map(row => [...row.children].map(part => plain(part.textContent)));
  assert.deepEqual(rows, [['B1-101', 'F1', TEXT.roomSeats(30, 40)], ['B2-201', 'M1 + M2', TEXT.roomSeats(10, 20)]]);
});

// ── The student list ─────────────────────────────────────────

test('the Student list button shows only for an exam the saved run has a list for, counts it, and opens the drawer; closing the drawer returns the keyboard to it', async t => {
  const ui = await opened(t, { onRequest: answering(RANKED) });
  await ui.inspect('CS111');
  assert.equal(ui.$('examInspectorRoster').hidden, true, 'the saved run holds no list for CS111');
  await ui.inspect('AI212');
  assert.equal(ui.$('examInspectorRoster').hidden, false);
  assert.equal(text(ui.$('examInspectorRosterCount')), '40');
  ui.$('examInspectorRoster').focus();
  ui.$('examInspectorRoster').click();
  await settled();
  assert.equal(ui.$('examRosterDrawer').open, true);
  assert.equal(plain(ui.$('examRosterDrawerTitle').textContent).startsWith('AI212'), true);
  ui.window.ExamRosterDrawer.close();
  await settled();
  assert.equal(ui.$('examRosterDrawer').open, false);
  assert.equal(ui.doc.activeElement, ui.$('examInspectorRoster'));
});
