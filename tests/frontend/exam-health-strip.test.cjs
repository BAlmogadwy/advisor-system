/*
 * The health strip and the period overview (stage 3, docs/EXAM-TIMETABLE-UI.md
 * section 9): the latest check's figures in one band above the board, every
 * period of the run as a bar shaded by its seats, and each day head's
 * invigilators. Executed through tests/test_exam_frontend_interactions.py in
 * English and in Arabic; the unmodified production page script runs against
 * fake HTTP answers only.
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
const source = fs.readFileSync(path.join(__dirname, '../../static/js/page-exam-timetable.js'), 'utf8');
const sharedSource = fs.readFileSync(path.join(__dirname, '../../static/js/shared-utils.js'), 'utf8');
const reviewSource = fs.readFileSync(path.join(__dirname, '../../static/js/exam-review.js'), 'utf8');
const settle = () => new Promise(resolve => setImmediate(resolve));
const settled = async (times = 4) => { for (let i = 0; i < times; i++) await settle(); };
const text = node => (node?.textContent || '').replace(/\s+/g, ' ').trim();

const COURSES = [
  { course_code: 'AI212', source_course_code: 'AI212', course_name: 'MACHINE LEARNING', course_identity: 'ai212-ml', enrolled_count: 40, credit_hours: 3, programs: ['AI'] },
  { course_code: 'CS111 (1)', source_course_code: 'CS111', course_name: 'Fundamentals of Programming', course_identity: 'cs111-fundamentals', enrolled_count: 31, credit_hours: 3, programs: ['CS'] },
  { course_code: 'CS111 (2)', source_course_code: 'CS111', course_name: 'Programming I', course_identity: 'cs111-programming', enrolled_count: 14, credit_hours: 3, programs: ['CS2'] },
  { course_code: 'GS104', source_course_code: 'GS104', course_name: 'General Studies', course_identity: 'gs104-general', enrolled_count: 12, credit_hours: 2, programs: ['AI'] },
  { course_code: 'IS201', source_course_code: 'IS201', course_name: 'Databases', course_identity: 'is201-db', enrolled_count: 22, credit_hours: 3, programs: ['IS'] },
  { course_code: 'MATH101', source_course_code: 'MATH101', course_name: 'Calculus I', course_identity: 'math101-calc', enrolled_count: 55, credit_hours: 4, programs: ['AI', 'CS'] },
  { course_code: 'STAT301', source_course_code: 'STAT301', course_name: 'Probability and Statistics for Engineers', course_identity: 'stat301-prob', enrolled_count: 60, credit_hours: 3, programs: ['CS'] },
];
const WORK_DAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu'];
const [P1, P2, P3] = ['08:00-10:00', '10:30-12:30', '13:00-15:00'];
const PERIODS = [P1, P2, P3];
const weekDays = (weeks, from = 'Sun') => {
  const days = [];
  for (let week = 1; week <= weeks; week++) {
    for (const day of WORK_DAYS) if (week > 1 || WORK_DAYS.indexOf(day) >= WORK_DAYS.indexOf(from)) days.push(`W${week}-${day}`);
  }
  return days;
};
const FIFTEEN = weekDays(3);
const EIGHT_FROM_TUESDAY = weekDays(2, 'Tue');
const PLACES = {
  AI212: ['W1-Sun', P1], 'CS111 (1)': ['W1-Sun', P1], 'CS111 (2)': ['W2-Wed', P2],
  GS104: ['W2-Sun', P3], IS201: ['W3-Thu', P3], MATH101: ['W3-Mon', P1], STAT301: ['OVERFLOW', 'Extra-1'],
};
const PLACES_FROM_TUESDAY = {
  AI212: ['W1-Tue', P1], 'CS111 (1)': ['W1-Wed', P2], 'CS111 (2)': ['W2-Sun', P2],
  GS104: ['W2-Mon', P3], IS201: ['W2-Thu', P3], MATH101: ['W1-Thu', P1], STAT301: ['W2-Tue', P1],
};

// The latest check as the server reports it; `qa` overrides parts of it.
function checkQa({ rooms = {}, ...qa } = {}) {
  return {
    max_per_day: 2, conflict_count: 3, students_over_limit_per_day: 1, multi_exam_day_students: 531,
    max_exams_per_day_per_student: 2, max_credit_load_per_day: 6, heavy_day_students: 4, slots_used: 6,
    same_slot_conflicts: [], bucket_day_violations: [], overload_details: [], heavy_day_details: [], same_day_exam_pairs: [],
    ...qa,
    rooms: {
      rooms_used: 75, avg_utilization: 0.9234, total_demand: 1526, total_capacity_used: 1660,
      unassigned_room_sections: [{ course_code: 'IS201', course_identity: 'is201-db', day: 'W3-Thu', period: P3, gender: 'M', student_count: 22 }],
      room_double_bookings: [{ room_code: 'B-101', slot_index: 0, courses: ['AI212', 'CS111 (1)'] }, { room_code: 'B-102', slot_index: 0, courses: ['AI212', 'CS111 (1)'] }],
      invigilators_per_day: { 'W1-Sun': { M: 30, F: 24, total: 54 }, 'W3-Mon': { M: 1, F: 0, total: 1 } },
      invigilators_total: 760, invigilators_total_M: 400, invigilators_total_F: 360,
      ...rooms,
    },
  };
}

function slotsOf(days, periods = PERIODS) {
  const slots = days.flatMap(day => periods.map(period => ({ day, period })));
  slots.forEach((slot, index) => { slot.index = index; });
  return slots;
}

function healthRun({ days = FIFTEEN, places = PLACES, counts = {}, qa = {}, ...extra } = {}) {
  const slots = slotsOf(days);
  const schedule = COURSES.map(course => {
    const [day, period] = places[course.course_code];
    const index = slots.find(slot => slot.day === day && slot.period === period)?.index ?? slots.length;
    const enrolled = course.course_code in counts ? counts[course.course_code] : course.enrolled_count;
    return { ...course, enrolled_count: enrolled, day, period, slot_index: index, rooms: [] };
  });
  return {
    ok: true, run_id: 41, run_revision: 0, label: 'Health strip fixture', primary_status: 'clean', status_flags: [], input_fingerprint: 'health-inputs',
    enrollment_source: 'scraper_timetable', exam_term: '1448/1', running_term: '1448/1', assign_rooms: true,
    courses: schedule.map(entry => entry.course_code), courses_count: schedule.length, students_count: 234,
    schedule, slots, enrollment_scope: { programs: ['AI', 'CS', 'CS2', 'IS'], sections: ['F', 'M'] },
    credit_map: Object.fromEntries(schedule.map(entry => [entry.course_code, entry.credit_hours])),
    pinned: [], linked_exams: [], qa: checkQa(qa), ...extra,
  };
}

const reply = (data, status = 200) => ({ ok: status < 400, status, json: async () => data });

// The page with `run` open. `check` answers a Check of the draft, given its payload.
async function loaded(t, run = healthRun(), { check = null } = {}) {
  const errors = [];
  const virtualConsole = new VirtualConsole();
  virtualConsole.on('jsdomError', error => errors.push(error));
  const dom = new JSDOM(template, { url: 'http://exam.test/exam-timetable/', runScripts: 'outside-only', virtualConsole });
  const { window } = dom;
  window.localStorage.setItem('exam-timetable-live-update', 'off');
  t.after(() => { dom.window.close(); assert.deepEqual(errors.map(error => error.message), []); });
  const requests = [];
  const scrolled = [];
  window.notify = { error() {}, success() {} };
  window.dlg = { confirm: async () => true, prompt: async () => false };
  window.HTMLElement.prototype.scrollIntoView = function (options) { scrolled.push({ element: this, options }); };
  Object.defineProperty(window.document, 'hidden', { configurable: true, get: () => false });
  Object.defineProperty(window.document, 'visibilityState', { configurable: true, get: () => 'visible' });
  window.fetch = async (url, options = {}) => {
    requests.push({ url, ...options });
    if (url === '/ops/exam-timetable/filters/') return reply({ ok: true, programs: run.enrollment_scope.programs, sections: run.enrollment_scope.sections });
    if (url.startsWith('/ops/exam-timetable/list/')) return reply({ ok: true, runs: [{ id: run.run_id, label: run.label }] });
    if (url === `/ops/exam-timetable/${run.run_id}/`) return reply(run);
    if (check && url === '/ops/exam-timetable/draft-impact/') return reply(await check(JSON.parse(options.body)));
    if (url === '/ops/exam-timetable/preview-courses/') return reply({ ok: true, term: '1448/1', courses: COURSES });
    if (String(url).split('?')[0] === '/ops/exam-timetable/jobs/active/') return reply({ ok: true, job: null });
    const error = new Error(`Unexpected HTTP request: ${url}`);
    errors.push(error);
    throw error;
  };
  vm.runInContext(sharedSource, dom.getInternalVMContext(), { filename: 'shared-utils.js' });
  vm.runInContext(reviewSource, dom.getInternalVMContext(), { filename: 'exam-review.js' });
  window.__examJobPoll = { first: 0, quick: 0, steady: 0, slow: 0, slowAfter: 0, announce: 0, reveal: 0, stall: 0, minShown: 0, backoff: [0, 0, 0, 0], timeout: 2000, checkRetry: 30 };
  window.__examCardClickDelay = 0;
  vm.runInContext(`const LANGUAGE_CODE = ${JSON.stringify(language)};\n${source}`, dom.getInternalVMContext(), { filename: 'page-exam-timetable.js' });
  const $ = id => window.document.getElementById(id);
  await settle();
  $('loadCoursesBtn').click();
  await settled();
  $('historyList').querySelector('.et-run-info').click();
  await settled();
  const grid = $('schedGrid');
  const strip = $('examHealthStrip');
  const cell = key => strip.querySelector(`[data-health="${key}"]`);
  // What a cell shows and says: its figure, change and note, and its words for a screen reader.
  const shown = key => {
    const item = cell(key);
    return {
      value: text(item.querySelector('[data-health-value]')),
      change: text(item.querySelector('[data-health-change]')),
      tone: item.querySelector('[data-health-change]').className,
      note: text(item.querySelector('[data-health-note]')),
      said: text(item.querySelector('[data-health-said]')),
      warn: item.querySelector('[data-health-value]').classList.contains('is-warn'),
    };
  };
  const tableCell = (day, period) => Array.from(grid.querySelectorAll('td[data-day]')).find(item => item.dataset.day === day && item.dataset.period === period);
  const drop = (target, code) => {
    for (const type of ['dragover', 'drop']) {
      const event = new window.Event(type, { bubbles: true, cancelable: true });
      Object.defineProperty(event, 'dataTransfer', { value: { dropEffect: 'none', effectAllowed: 'move', setData() {}, getData: () => code } });
      target.dispatchEvent(event);
    }
  };
  const days = () => Array.from($('examPeriodOverviewDays').querySelectorAll('[data-overview-day]'));
  const day = label => days().find(button => button.dataset.overviewDay === label);
  const bars = label => Array.from(day(label).querySelectorAll('.et-heat'), bar => bar.dataset.heat);
  const head = label => Array.from(grid.querySelectorAll('[data-board-day]')).find(item => item.dataset.boardDay === label);
  return { window, $, grid, strip, cell, shown, tableCell, drop, days, day, bars, head, requests, scrolled };
}

const TEXT = AR ? {
  status: 'الحالة', outdated: 'الحالة السابقة (غير محدثة)', clean: 'نظيف',
  clashes: 'اختباران في الوقت نفسه', limit: 'الحد اختباران في اليوم', students: 'طلاب', savedStudents: n => `طلاب · المحفوظ ${n}`,
  twoExams: 'اختباران', credits: '6 ساعات معتمدة كحد أقصى', seats: '1,526 من 1,660 مقعداً', noRooms: 'لم تُسند القاعات',
  unassigned: 'مجموعة واحدة دون قاعة', doubled: 'قاعتان محجوزتان مرتين', peak: 'الذروة 54 في اليوم',
  notCalculated: 'لم يُحسب', pending: 'آخر تحقق — تغييرات لم تُفحص', compared: (a, b, change) => `المحفوظ ${a} ← المتحقق ${b} (${change})`, pp: 'نقطة',
  size: '15 يوماً · 45 فترةً', week: n => `الأسبوع ${n}`, sun1: 'أحد 1',
  sunLabel: 'أحد 1: 08:00-10:00: اختباران، 301 مقعد؛ 10:30-12:30: لا اختبارات؛ 13:00-15:00: لا اختبارات',
  busiest: 'الأكثر ازدحاماً: اثنين 12 · 08:00-10:00 · 820 مقعداً', quietest: 'الأقل ازدحاماً: أربعاء 9 · 10:30-12:30 · 14 مقعداً',
  unknown: 'المقاعد غير معروفة', invigilators: n => (n === 1 ? 'مراقب واحد في آخر فحص' : `${n} مراقباً في آخر فحص`),
  flags: ['يتطلب إجراء على القاعات', 'توزيع على عدة قاعات', 'some_future_flag'], roomAction: 'يتطلب إجراء على القاعات',
} : {
  status: 'Status', outdated: 'Previous status (outdated)', clean: 'Clean',
  clashes: 'two exams at the same time', limit: 'limit 2 exams a day', students: 'students', savedStudents: n => `students · saved ${n}`,
  twoExams: '2 exams', credits: '6 credit hours at most', seats: '1,526 of 1,660 seats', noRooms: 'rooms not assigned',
  unassigned: '1 unassigned room group', doubled: '2 double-booked rooms', peak: 'peak 54 a day',
  notCalculated: 'Not calculated', pending: 'Last checked — changes pending', compared: (a, b, change) => `Saved ${a} → Checked ${b} (${change})`, pp: 'pp',
  size: '15 days · 45 periods', week: n => `Week ${n}`, sun1: 'Sun 1',
  sunLabel: 'Sun 1: 08:00-10:00: 2 exams, 301 seats; 10:30-12:30: no exams; 13:00-15:00: no exams',
  busiest: 'Busiest: Mon 12 · 08:00-10:00 · 820 seats', quietest: 'Quietest: Wed 9 · 10:30-12:30 · 14 seats',
  unknown: 'seats not known', invigilators: n => `${n} invigilator${n === 1 ? '' : 's'} at the latest check`,
  flags: ['room action required', 'split across rooms', 'some_future_flag'], roomAction: 'Requires room action',
};

test('the strip shows the latest check: each figure with its note, the warnings marked', async t => {
  const ui = await loaded(t);
  assert.ok(!ui.$('etResults').classList.contains('d-none'));
  assert.deepEqual(Array.from(ui.strip.children, item => item.dataset.health),
    ['status', 'clashes', 'over-limit', 'multi-day', 'busiest', 'seats', 'rooms', 'invigilators']);
  assert.equal(text(ui.$('kStatusLabel')), TEXT.status);
  assert.equal(text(ui.$('kStatusPrimary')), TEXT.clean);
  assert.ok(!ui.cell('status').classList.contains('d-none'));
  assert.deepEqual(ui.shown('clashes'), { value: '3', change: '', tone: 'et-health-change', note: TEXT.clashes, said: '', warn: true });
  assert.deepEqual(ui.shown('over-limit'), { value: '1', change: '', tone: 'et-health-change', note: TEXT.limit, said: '', warn: true });
  assert.deepEqual(ui.shown('multi-day'), { value: '531', change: '', tone: 'et-health-change', note: TEXT.students, said: '', warn: false });
  assert.deepEqual(ui.shown('busiest'), { value: TEXT.twoExams, change: '', tone: 'et-health-change', note: TEXT.credits, said: '', warn: false });
  assert.deepEqual(ui.shown('seats'), { value: '92%', change: '', tone: 'et-health-change', note: TEXT.seats, said: '', warn: false });
  assert.deepEqual(ui.shown('invigilators'), { value: '760', change: '', tone: 'et-health-change', note: TEXT.peak, said: '', warn: false });
  // Room problems: the two kinds, each its own way into its details.
  const rooms = ui.cell('rooms');
  assert.equal(text(rooms.querySelector('[data-health-value]')), '3');
  assert.ok(rooms.querySelector('[data-health-value]').classList.contains('is-warn'));
  assert.equal(rooms.querySelector('[data-health-note]').hidden, true);
  const links = Array.from(rooms.querySelectorAll('[data-health-links] [data-open-drill]'));
  assert.equal(rooms.querySelector('[data-health-links]').hidden, false);
  assert.deepEqual(links.map(link => [link.dataset.openDrill, text(link)]), [['room-unassigned', TEXT.unassigned], ['room-double', TEXT.doubled]]);
  // A figure with no warning is plain; a clear one is not marked.
  const clear = await loaded(t, healthRun({ qa: { conflict_count: 0, students_over_limit_per_day: 0, rooms: { unassigned_room_sections: [], room_double_bookings: [] } } }));
  assert.deepEqual([clear.shown('clashes').warn, clear.shown('over-limit').warn, clear.shown('rooms').warn], [false, false, false]);
  assert.equal(clear.shown('rooms').value, '0');
});

test('a figure a saved run never measured is a dash, read as not calculated', async t => {
  const ui = await loaded(t, healthRun({ qa: { multi_exam_day_students: undefined } }));
  const value = ui.cell('multi-day').querySelector('[data-health-value]');
  assert.equal(text(value), '—');
  assert.equal(value.getAttribute('aria-hidden'), 'true');
  assert.equal(ui.shown('multi-day').said, TEXT.notCalculated);
  assert.equal(ui.shown('multi-day').note, TEXT.students);
});

test('a cell opens its details; closing them returns to the cell or the quick metric that opened them', async t => {
  const ui = await loaded(t);
  const doc = ui.window.document;
  const clashes = ui.cell('clashes');
  assert.equal(clashes.getAttribute('aria-controls'), 'kpiDrill');
  clashes.click();
  assert.equal(ui.$('kpiDrill').classList.contains('d-none'), false);
  assert.equal(ui.$('kpiDrill').dataset.type, 'conflicts');
  assert.equal(clashes.getAttribute('aria-expanded'), 'true');
  assert.equal(doc.activeElement, ui.$('kpiDrillTitle'));
  ui.$('kpiDrillClose').click();
  assert.equal(clashes.getAttribute('aria-expanded'), 'false');
  assert.equal(doc.activeElement, clashes);
  // Each room problem opens its own details.
  for (const type of ['room-unassigned', 'room-double']) {
    const link = ui.cell('rooms').querySelector(`[data-open-drill="${type}"]`);
    link.click();
    assert.equal(ui.$('kpiDrill').dataset.type, type);
    ui.$('kpiDrillClose').click();
    assert.equal(doc.activeElement, link);
  }
  for (const [key, type] of [['over-limit', 'overload'], ['multi-day', 'same-day-pairs'], ['busiest', 'heavy']]) {
    ui.cell(key).click();
    assert.equal(ui.$('kpiDrill').dataset.type, type, key);
    ui.$('kpiDrillClose').click();
    assert.equal(doc.activeElement, ui.cell(key));
  }
  // An opener folded out of sight gives way to the first one in sight: the
  // full summary's card, its summary closed while the details were open.
  const summary = ui.$('examSummaryDetails');
  summary.open = true;
  const full = summary.querySelector('.kpi-click[data-drill="conflicts"]');
  full.click();
  assert.equal(ui.$('kpiDrill').dataset.type, 'conflicts');
  summary.open = false;
  ui.$('kpiDrillClose').click();
  assert.equal(doc.activeElement, clashes);
  // The quick metrics are in the unsaved-changes bar (stage 4), in view once
  // the board differs from its saved run. A quick metric opens the same
  // details: closing them goes back to it, not the strip.
  ui.drop(ui.tableCell('W3-Tue', P1), 'CS111 (2)');
  await settled();
  assert.equal(ui.$('examChangesTray').hidden, false);
  const quick = ui.$('examQuickMetrics').querySelector('[data-open-drill="conflicts"]');
  quick.click();
  assert.equal(clashes.getAttribute('aria-expanded'), 'true');
  ui.$('kpiDrillClose').click();
  assert.equal(doc.activeElement, quick);
  clashes.click();
  ui.$('kpiDrillClose').click();
  assert.equal(doc.activeElement, clashes);
});

test('a Check keeps the details open, and closing them still returns to the control that opened them', async t => {
  // The board each Check answers for: the move, then the move back.
  let answer = { ...PLACES, 'CS111 (2)': ['W3-Tue', P1] };
  const ui = await loaded(t, healthRun(), {
    check: payload => {
      const { run_revision: _revision, ...draft } = healthRun({ places: answer });
      return { ...draft, run_id: undefined, editor_revision: payload.editor_revision };
    },
  });
  const doc = ui.window.document;
  const quick = () => ui.$('examQuickMetrics').querySelector('[data-open-drill="conflicts"]');
  const first = quick();
  first.click();
  ui.drop(ui.tableCell('W3-Tue', P1), 'CS111 (2)');
  await settled();
  ui.$('checkDraftBtn').click();
  await settled(8);
  // The quick metrics were drawn again: focus goes to the new copy of the one pressed.
  assert.equal(ui.$('kpiDrill').classList.contains('d-none'), false);
  assert.equal(first.isConnected, false);
  ui.$('kpiDrillClose').click();
  assert.equal(doc.activeElement, quick());
  ui.cell('clashes').click();
  answer = PLACES;
  ui.drop(ui.tableCell('W2-Wed', P2), 'CS111 (2)');
  await settled();
  ui.$('checkDraftBtn').click();
  await settled(8);
  assert.equal(ui.$('kpiDrill').dataset.type, 'conflicts');
  ui.$('kpiDrillClose').click();
  assert.equal(doc.activeElement, ui.cell('clashes'));
});

test('after a Check each figure shows its change since the saved run, better or worse', async t => {
  const moved = { ...PLACES, 'CS111 (2)': ['W3-Tue', P1] };
  const ui = await loaded(t, healthRun(), {
    check: payload => {
      const { run_revision: _revision, ...draft } = healthRun({
        places: moved,
        qa: { conflict_count: 1, multi_exam_day_students: 538, rooms: { avg_utilization: 0.9534, unassigned_room_sections: [], invigilators_total: 770 } },
      });
      return { ...draft, run_id: undefined, editor_revision: payload.editor_revision };
    },
  });
  ui.drop(ui.tableCell('W3-Tue', P1), 'CS111 (2)');
  await settled();
  ui.$('checkDraftBtn').click();
  await settled(8);
  assert.ok(!ui.strip.classList.contains('et-calculation-stale'));
  assert.deepEqual(ui.shown('clashes'), { value: '1', change: '−2', tone: 'et-health-change is-better', note: TEXT.clashes, said: TEXT.compared(3, 1, '−2'), warn: true });
  assert.deepEqual(ui.shown('multi-day'), { value: '538', change: '+7', tone: 'et-health-change is-worse', note: TEXT.savedStudents(531), said: TEXT.compared(531, 538, '+7'), warn: false });
  // A figure that did not change says nothing more.
  assert.deepEqual(ui.shown('over-limit'), { value: '1', change: '', tone: 'et-health-change', note: TEXT.limit, said: '', warn: true });
  // Seats used and the invigilators are neither better nor worse; seats
  // change in percentage points.
  assert.equal(ui.shown('seats').value, '95%');
  assert.equal(ui.shown('seats').change, `+3 ${TEXT.pp}`);
  assert.equal(ui.shown('seats').tone, 'et-health-change is-neutral');
  assert.deepEqual([ui.shown('rooms').value, ui.shown('rooms').change, ui.shown('rooms').tone], ['2', '−1', 'et-health-change is-better']);
  assert.deepEqual([ui.shown('invigilators').value, ui.shown('invigilators').change, ui.shown('invigilators').tone], ['770', '+10', 'et-health-change is-neutral']);
  // The change is shown, not read twice: the cell says the comparison in words.
  for (const key of ['clashes', 'multi-day', 'seats']) assert.equal(ui.cell(key).querySelector('[data-health-change]').getAttribute('aria-hidden'), 'true');
});

test('changes not yet checked: the figures are the last check\'s, and the strip and day heads say so', async t => {
  const ui = await loaded(t);
  assert.ok(!ui.strip.classList.contains('et-calculation-stale'));
  assert.equal(ui.grid.hasAttribute('data-figures-stale'), false);
  ui.drop(ui.tableCell('W3-Tue', P1), 'CS111 (2)');
  await settled();
  assert.ok(ui.strip.classList.contains('et-calculation-stale'));
  assert.equal(ui.grid.hasAttribute('data-figures-stale'), true);
  assert.equal(text(ui.$('kStatusLabel')), TEXT.outdated);
  for (const key of ['clashes', 'over-limit', 'seats', 'invigilators']) {
    assert.equal(ui.shown(key).said, TEXT.pending, key);
    assert.equal(ui.shown(key).change, '', key);
  }
});

test('a run built without rooms: no seats, room problems or invigilators to count, and no room details offered', async t => {
  // Its report may still carry a count for a day: no day head shows it.
  const ui = await loaded(t, healthRun({ assign_rooms: false, qa: { rooms: { total_capacity_used: 0, unassigned_room_sections: [], room_double_bookings: [], invigilators_total: 0 } } }));
  for (const key of ['seats', 'rooms', 'invigilators']) {
    const value = ui.cell(key).querySelector('[data-health-value]');
    assert.equal(text(value), '—', key);
    assert.equal(value.getAttribute('aria-hidden'), 'true', key);
    assert.equal(ui.shown(key).said, '', key);
    assert.equal(ui.shown(key).change, '', key);
  }
  assert.equal(ui.shown('seats').note, TEXT.noRooms);
  assert.equal(ui.shown('invigilators').note, TEXT.noRooms);
  const rooms = ui.cell('rooms');
  assert.equal(rooms.querySelector('[data-health-links]').hidden, true);
  assert.equal(rooms.querySelector('[data-health-note]').hidden, false);
  assert.equal(text(rooms.querySelector('[data-health-note]')), TEXT.noRooms);
  assert.equal(ui.grid.querySelectorAll('.et-day-invigilators').length, 0);
});

test('a run that asked for rooms and found no seats still counts its groups without a room', async t => {
  const ui = await loaded(t, healthRun({ qa: { rooms: { total_capacity_used: 0, avg_utilization: 0, room_double_bookings: [] } } }));
  assert.deepEqual([ui.shown('rooms').value, ui.shown('rooms').warn], ['1', true]);
  assert.equal(ui.cell('rooms').querySelector('[data-health-links]').hidden, false);
  assert.equal(ui.shown('seats').value, '0%');
});

test('the Status cell is the status band: its status, and the flags as quiet text in order', async t => {
  const ui = await loaded(t, healthRun({ primary_status: 'requires_room_action', status_flags: ['multi_sitting_required', 'some_future_flag', 'room-action-required'] }));
  assert.equal(text(ui.$('kStatusPrimary')), TEXT.roomAction);
  assert.equal(ui.$('kStatusPrimary').className, 'badge bg-warning text-dark');
  const flags = ui.$('kStatusFlags');
  assert.deepEqual(Array.from(flags.querySelectorAll('.et-health-flag'), text), TEXT.flags);
  assert.equal(flags.firstElementChild.className, 'et-health-flag');
  const separators = Array.from(flags.querySelectorAll('.et-health-sep'));
  assert.equal(separators.length, 2);
  assert.ok(separators.every(item => item.getAttribute('aria-hidden') === 'true' && item.textContent === '·'));
  assert.equal(flags.querySelector('.badge'), null);
  // A run from before the status existed has no Status cell.
  const old = await loaded(t, healthRun({ primary_status: undefined }));
  assert.ok(old.cell('status').classList.contains('d-none'));
});

test('a busy builder offers no details from the strip', async t => {
  const ui = await loaded(t);
  const buttons = () => Array.from(ui.strip.querySelectorAll('[data-open-drill]'));
  assert.equal(buttons().length, 6);
  assert.ok(buttons().every(button => !button.disabled));
  ui.window.setBuilderBusy(true);
  assert.ok(buttons().every(button => button.disabled));
  ui.window.setBuilderBusy(false);
  assert.ok(buttons().every(button => !button.disabled));
});

// AI212 + CS111 (1) on day 1, STAT301 placed, and sizes for every shade.
const HEAT_PLACES = { ...PLACES, STAT301: ['W1-Tue', P2] };
const HEAT_COUNTS = { AI212: 300, 'CS111 (1)': 1, STAT301: 600, GS104: 150, IS201: 455, MATH101: 820 };

test('the overview draws every period as a bar shaded by its seats, the days in their weeks', async t => {
  const ui = await loaded(t, healthRun({ places: HEAT_PLACES, counts: HEAT_COUNTS }));
  assert.equal(ui.$('examPeriodOverview').hidden, false);
  assert.equal(text(ui.$('examPeriodOverviewSize')), TEXT.size);
  const weeks = Array.from(ui.$('examPeriodOverviewDays').querySelectorAll('.et-overview-week'));
  assert.deepEqual(weeks.map(week => text(week.querySelector('.et-overview-week-label'))), [1, 2, 3].map(TEXT.week));
  for (const week of weeks) {
    assert.equal(week.getAttribute('role'), 'group');
    assert.equal(week.ownerDocument.getElementById(week.getAttribute('aria-labelledby')), week.querySelector('.et-overview-week-label'));
  }
  assert.deepEqual(ui.days().map(button => button.dataset.overviewDay), FIFTEEN);
  assert.ok(ui.days().every(button => button.type === 'button' && button.querySelectorAll('.et-heat').length === 3));
  // 301 seats, 600, 150, 14, 820 and 455: shades 3, 5, 2, 1, 6 and 4; no exams, an outline.
  const shades = { 'W1-Sun': ['3', '0', '0'], 'W1-Tue': ['0', '5', '0'], 'W2-Sun': ['0', '0', '2'], 'W2-Wed': ['0', '1', '0'], 'W3-Mon': ['6', '0', '0'], 'W3-Thu': ['0', '0', '4'] };
  for (const label of FIFTEEN) assert.deepEqual(ui.bars(label), shades[label] || ['0', '0', '0'], label);
  // The name starts with what the button shows, then reads what its bars show.
  const sunday = ui.day('W1-Sun');
  assert.equal(`${text(sunday.querySelector('.et-overview-day-name'))} ${text(sunday.querySelector('.et-overview-day-number'))}`, TEXT.sun1);
  assert.equal(sunday.getAttribute('aria-label'), TEXT.sunLabel);
  assert.ok(sunday.querySelector('.et-heat').getAttribute('title').startsWith(`${P1} · `));
  assert.equal(text(ui.$('examPeriodBusiest')), TEXT.busiest);
  assert.equal(text(ui.$('examPeriodQuietest')), TEXT.quietest);
  assert.equal(ui.$('examPeriodBusiest').hidden, false);
});

test('a period whose seats are not all known is hatched, said so, and left out of busiest and quietest', async t => {
  const ui = await loaded(t, healthRun({
    counts: { GS104: null, 'CS111 (2)': 0 },
    qa: { rooms: { invigilators_per_day: { 'W2-Sun': { M: 7, F: 5, total: 12 } } } },
  }));
  assert.deepEqual(ui.bars('W2-Sun'), ['0', '0', 'unknown']);
  assert.ok(ui.day('W2-Sun').getAttribute('aria-label').endsWith(`${P3}: ${AR ? 'اختبار واحد، ' : '1 exam, '}${TEXT.unknown}`));
  // The day head says its exams without seats, and still its invigilators.
  const facts = ui.head('W2-Sun').querySelector('.et-week-day-facts');
  assert.equal(facts.querySelectorAll('.et-week-day-fact').length, 0);
  assert.equal(text(facts.querySelector('.et-day-invigilators .visually-hidden')), TEXT.invigilators(12));
  // An exam of no students still shows as a period with exams.
  assert.deepEqual(ui.bars('W2-Wed'), ['0', '1', '0']);
  assert.ok(!text(ui.$('examPeriodBusiest')).includes(AR ? 'أحد 6' : 'Sun 6'));
  assert.ok(!text(ui.$('examPeriodQuietest')).includes(AR ? 'أحد 6' : 'Sun 6'));
  assert.ok(!text(ui.$('examPeriodQuietest')).includes(AR ? 'أربعاء 9' : 'Wed 9'));
});

test('one period with exams is the busiest, named once', async t => {
  const places = Object.fromEntries(COURSES.map(course => [course.course_code, ['W1-Sun', P1]]));
  const ui = await loaded(t, healthRun({ places }));
  assert.equal(ui.$('examPeriodBusiest').hidden, false);
  assert.equal(ui.$('examPeriodQuietest').hidden, true);
  assert.equal(text(ui.$('examPeriodQuietest')), '');
});

test('the overview follows a move on the board', async t => {
  const ui = await loaded(t, healthRun({ places: HEAT_PLACES, counts: HEAT_COUNTS }));
  assert.deepEqual(ui.bars('W3-Tue'), ['0', '0', '0']);
  ui.drop(ui.tableCell('W3-Tue', P1), 'MATH101');
  await settled();
  assert.deepEqual(ui.bars('W3-Tue'), ['6', '0', '0']);
  assert.deepEqual(ui.bars('W3-Mon'), ['0', '0', '0']);
  assert.ok(text(ui.$('examPeriodBusiest')).includes(AR ? 'ثلاثاء 13' : 'Tue 13'));
});

test('a run from a Tuesday keeps the week\'s shape; a run of day rows is one group of days', async t => {
  const tuesday = await loaded(t, healthRun({ days: EIGHT_FROM_TUESDAY, places: PLACES_FROM_TUESDAY }));
  const [first, second] = Array.from(tuesday.$('examPeriodOverviewDays').querySelectorAll('.et-overview-week'));
  const slots = Array.from(first.querySelector('.et-overview-days').children);
  assert.deepEqual(slots.map(item => item.tagName), ['SPAN', 'SPAN', 'BUTTON', 'BUTTON', 'BUTTON']);
  assert.ok(slots.slice(0, 2).every(item => item.classList.contains('et-no-day') && item.getAttribute('aria-hidden') === 'true'));
  assert.equal(second.querySelectorAll('button').length, 5);
  assert.equal(text(tuesday.$('examPeriodOverviewSize')), AR ? '8 أيام · 24 فترةً' : '8 days · 24 periods');
  // Five days or fewer: the board is day rows, the overview one row of days.
  const short = weekDays(1);
  const places = Object.fromEntries(COURSES.map((course, index) => [course.course_code, [short[index % short.length], PERIODS[index % 3]]]));
  const rows = await loaded(t, healthRun({ days: short, places }));
  const groups = rows.$('examPeriodOverviewDays').querySelectorAll('.et-overview-week');
  assert.equal(groups.length, 1);
  assert.ok(groups[0].classList.contains('et-overview-run'));
  assert.equal(groups[0].querySelector('.et-overview-week-label'), null);
  assert.deepEqual(rows.days().map(button => button.dataset.overviewDay), short);
  // A saved run's own day label stands alone, with no number.
  const labels = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Day 6'];
  const own = await loaded(t, healthRun({ days: labels, places: Object.fromEntries(COURSES.map((course, index) => [course.course_code, [labels[index % 6], P1]])) }));
  // A bare weekday label is still a weekday, numbered in the run.
  const bareSunday = own.day('Sun');
  assert.equal(`${text(bareSunday.querySelector('.et-overview-day-name'))} ${text(bareSunday.querySelector('.et-overview-day-number'))}`, TEXT.sun1);
  const sixth = own.day('Day 6');
  assert.equal(text(sixth.querySelector('.et-overview-day-name')), 'Day 6');
  assert.equal(text(sixth.querySelector('.et-overview-day-number')), '');
  assert.ok(sixth.getAttribute('aria-label').startsWith('Day 6: '));
});

test('a run with no exams on the board has no overview', async t => {
  const ui = await loaded(t, healthRun());
  assert.equal(ui.$('examPeriodOverview').hidden, false);
  ui.window.renderScheduleGrid([], []);
  assert.equal(ui.$('examPeriodOverview').hidden, true);
});

test('selecting a day takes the board to it: its head is scrolled to, focused and marked', async t => {
  const ui = await loaded(t);
  ui.scrolled.length = 0;
  ui.day('W3-Tue').click();
  const target = ui.head('W3-Tue');
  assert.equal(target.tagName, 'TH');
  assert.equal(target.getAttribute('scope'), 'col');
  assert.equal(ui.scrolled.length, 1);
  assert.equal(ui.scrolled[0].element, target);
  assert.equal(ui.scrolled[0].options.block, 'start');
  assert.equal(ui.window.document.activeElement, target);
  assert.equal(target.getAttribute('tabindex'), '-1');
  assert.ok(target.classList.contains('et-day-target'));
  ui.day('W1-Mon').click();
  assert.equal(target.classList.contains('et-day-target'), false);
  assert.ok(ui.head('W1-Mon').classList.contains('et-day-target'));
  // In the day rows, the day's row head.
  const short = weekDays(1);
  const places = Object.fromEntries(COURSES.map((course, index) => [course.course_code, [short[index % short.length], PERIODS[index % 3]]]));
  const rows = await loaded(t, healthRun({ days: short, places }));
  rows.day('W1-Wed').click();
  const row = rows.head('W1-Wed');
  assert.equal(row.getAttribute('scope'), 'row');
  assert.equal(row.closest('tr').dataset.boardRow, 'W1-Wed');
  assert.equal(rows.window.document.activeElement, row);
});

test('each day head shows its invigilators at the latest check, in the week grids and the day rows', async t => {
  const ui = await loaded(t);
  assert.deepEqual(FIFTEEN.map(label => ui.head(label)?.tagName), FIFTEEN.map(() => 'TH'));
  const staff = label => ui.head(label).querySelector('.et-day-invigilators');
  const sunday = staff('W1-Sun');
  assert.ok(sunday.closest('.et-week-day-facts'));
  assert.equal(text(sunday.querySelector('[aria-hidden="true"]:not(.i)')), '54');
  assert.equal(text(sunday.querySelector('.visually-hidden')), TEXT.invigilators(54));
  assert.equal(sunday.getAttribute('title'), TEXT.invigilators(54));
  assert.equal(text(staff('W3-Mon').querySelector('.visually-hidden')), TEXT.invigilators(1));
  // A day the rooms did not count shows none.
  assert.equal(staff('W1-Mon'), null);
  assert.equal(staff('W2-Wed'), null);
  const short = weekDays(1);
  const places = Object.fromEntries(COURSES.map((course, index) => [course.course_code, [short[index % short.length], PERIODS[index % 3]]]));
  const rows = await loaded(t, healthRun({ days: short, places, qa: { rooms: { invigilators_per_day: { 'W1-Tue': { M: 5, F: 4, total: 9 } } } } }));
  const tuesday = rows.head('W1-Tue').querySelector('.et-day-invigilators');
  assert.equal(text(tuesday.querySelector('.visually-hidden')), AR ? '9 مراقبين في آخر فحص' : '9 invigilators at the latest check');
  assert.equal(rows.grid.querySelectorAll('.et-day-invigilators').length, 1);
});
