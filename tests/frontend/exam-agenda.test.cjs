/*
 * The phone's day agenda (stage 7, docs/EXAM-TIMETABLE-UI.md section 13): at
 * 600 px or narrower the exam board is one day at a time, a strip of day tabs
 * over the chosen day's periods. jsdom has no matchMedia, so each page here is
 * given a stub of the (max-width: 600px) query before the page script runs; a
 * test turns the phone by flipping the stub and calling the page's 'change'
 * listener. Executed through tests/test_exam_frontend_interactions.py in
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
const say = (en, ar) => (AR ? ar : en);
const source = fs.readFileSync(path.join(__dirname, '../../static/js/page-exam-timetable.js'), 'utf8');
const sharedSource = fs.readFileSync(path.join(__dirname, '../../static/js/shared-utils.js'), 'utf8');
const iconsSource = fs.readFileSync(path.join(__dirname, '../../static/js/icons.js'), 'utf8');
const reviewSource = fs.readFileSync(path.join(__dirname, '../../static/js/exam-review.js'), 'utf8');
const settle = () => new Promise(resolve => setImmediate(resolve));
const settled = async (times = 4) => { for (let i = 0; i < times; i++) await settle(); };
const text = node => (node?.textContent || '').replace(/\s+/g, ' ').trim();
// Codes, days and periods sit in left-to-right isolates inside Arabic text.
const ISOLATES = new RegExp(`[${String.fromCharCode(0x2066)}-${String.fromCharCode(0x2069)}]`, 'g');
const plain = value => text({ textContent: value }).replace(ISOLATES, '');

const QUERY = '(max-width: 600px)';
const WORK_DAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu'];
const [P1, P2, P3] = ['08:00-10:00', '10:30-12:30', '13:00-15:00'];
const PERIODS = [P1, P2, P3];
const FIFTEEN = [1, 2, 3].flatMap(week => WORK_DAYS.map(day => `W${week}-${day}`));
const COURSES = [
  { course_code: 'AI212', source_course_code: 'AI212', course_name: 'MACHINE LEARNING', course_identity: 'ai212-ml', enrolled_count: 40, credit_hours: 3, programs: ['AI'] },
  { course_code: 'CS111 (1)', source_course_code: 'CS111', course_name: 'Fundamentals of Programming', course_identity: 'cs111-fundamentals', enrolled_count: 31, credit_hours: 3, programs: ['CS'] },
  { course_code: 'CS111 (2)', source_course_code: 'CS111', course_name: 'Programming I', course_identity: 'cs111-programming', enrolled_count: 14, credit_hours: 3, programs: ['CS2'] },
  { course_code: 'GS104', source_course_code: 'GS104', course_name: 'General Studies', course_identity: 'gs104-general', enrolled_count: 12, credit_hours: 2, programs: ['AI'] },
  { course_code: 'IS201', source_course_code: 'IS201', course_name: 'Databases', course_identity: 'is201-db', enrolled_count: 22, credit_hours: 3, programs: ['IS'] },
  { course_code: 'MATH101', source_course_code: 'MATH101', course_name: 'Calculus I', course_identity: 'math101-calc', enrolled_count: 55, credit_hours: 4, programs: ['AI', 'CS'] },
  { course_code: 'STAT301', source_course_code: 'STAT301', course_name: 'Probability and Statistics for Engineers', course_identity: 'stat301-prob', enrolled_count: 60, credit_hours: 3, programs: ['CS'] },
];
// Nothing is examined on the first two days: the agenda opens on Tuesday of week 1 (day 3).
const PLACES = {
  AI212: ['W1-Tue', P1], 'CS111 (1)': ['W1-Tue', P1], 'CS111 (2)': ['W2-Wed', P2],
  GS104: ['W2-Sun', P3], IS201: ['W3-Thu', P3], MATH101: ['W3-Mon', P1], STAT301: ['OVERFLOW', 'Extra-1'],
};
// Another run of the same exams, whose first day with exams is Wednesday of week 1.
const OTHER_PLACES = {
  AI212: ['W1-Wed', P1], 'CS111 (1)': ['W1-Thu', P2], 'CS111 (2)': ['W2-Wed', P2],
  GS104: ['W2-Sun', P3], IS201: ['W3-Thu', P3], MATH101: ['W3-Mon', P1], STAT301: ['W3-Wed', P2],
};

function runOf({ id = 31, label = 'Agenda fixture', days = FIFTEEN, courses = COURSES, places = PLACES, conflicts = [] } = {}) {
  const slots = days.flatMap(day => PERIODS.map(period => ({ day, period })));
  slots.forEach((slot, index) => { slot.index = index; });
  const schedule = courses.map(course => {
    const [day, period] = places[course.course_code];
    const index = slots.find(slot => slot.day === day && slot.period === period)?.index ?? slots.length;
    return { ...course, day, period, slot_index: index, rooms: [] };
  });
  return {
    ok: true, run_id: id, run_revision: 0, label, primary_status: 'clean', status_flags: [], input_fingerprint: `agenda-${id}`,
    enrollment_source: 'scraper_timetable', exam_term: '1448/1', running_term: '1448/1', assign_rooms: true,
    courses: schedule.map(entry => entry.course_code), courses_count: schedule.length, students_count: 234,
    schedule, slots, enrollment_scope: { programs: ['AI', 'CS', 'CS2', 'IS'], sections: ['F', 'M'] },
    credit_map: Object.fromEntries(schedule.map(entry => [entry.course_code, entry.credit_hours])),
    pinned: [], linked_exams: [], conflicts, qa: { max_per_day: 2 },
  };
}

const reply = (data, status = 200) => ({ ok: status < 400, status, json: async () => data });

// The page with `run` open, as a phone (or not). `other` is a second saved run
// in the list; `build` answers a Check (draft-impact) and a Save (build).
async function loaded(t, { run = runOf(), other = null, phone = true, delay = 0, build = null, catalog = COURSES } = {}) {
  const errors = [];
  const virtualConsole = new VirtualConsole();
  virtualConsole.on('jsdomError', error => errors.push(error));
  const dom = new JSDOM(template, { url: 'http://exam.test/exam-timetable/', runScripts: 'outside-only', virtualConsole });
  const { window } = dom;
  window.localStorage.setItem('exam-timetable-live-update', 'off');
  t.after(() => { dom.window.close(); assert.deepEqual(errors.map(error => error.message), []); });
  const runs = [run, ...(other ? [other] : [])];
  window.notify = { error() {}, success() {} };
  window.dlg = { confirm: async () => true, prompt: async () => false };
  window.HTMLElement.prototype.scrollIntoView = function () {};
  Object.defineProperty(window.document, 'hidden', { configurable: true, get: () => false });
  Object.defineProperty(window.document, 'visibilityState', { configurable: true, get: () => 'visible' });
  // The phone query: `matches` is settable; the page's change listener is kept.
  const query = { media: QUERY, matches: phone, listeners: [], onchange: null };
  query.addEventListener = (type, listener) => { if (type === 'change') query.listeners.push(listener); };
  query.removeEventListener = () => {};
  query.addListener = query.addEventListener.bind(null, 'change');
  query.removeListener = () => {};
  window.matchMedia = media => (media === QUERY ? query : { media, matches: false, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} });
  window.fetch = async (url, options = {}) => {
    if (url === '/ops/exam-timetable/filters/') return reply({ ok: true, programs: run.enrollment_scope.programs, sections: run.enrollment_scope.sections });
    if (url.startsWith('/ops/exam-timetable/list/')) return reply({ ok: true, runs: runs.map(item => ({ id: item.run_id, label: item.label })) });
    for (const item of runs) if (url === `/ops/exam-timetable/${item.run_id}/`) return reply(item);
    if (build && ['/ops/exam-timetable/draft-impact/', '/ops/exam-timetable/build/'].includes(url)) return reply(await build(JSON.parse(options.body), url));
    if (url === '/ops/exam-timetable/preview-courses/') return reply({ ok: true, term: '1448/1', courses: catalog });
    // The side panel ranks the exam's other times: no time is offered here.
    if (url === '/ops/exam-timetable/move-options/') {
      const body = JSON.parse(options.body);
      return reply({
        ok: true, course_code: body.course_code, course_identity: body.course_identity, editor_revision: body.editor_revision,
        members: [body.course_code], current: { day: 'Sun', period: P1, levels: {} }, options: [], seats_counted: false,
      });
    }
    if (String(url).split('?')[0] === '/ops/exam-timetable/jobs/active/') return reply({ ok: true, job: null });
    const error = new Error(`Unexpected HTTP request: ${url}`);
    errors.push(error);
    throw error;
  };
  const context = dom.getInternalVMContext();
  vm.runInContext(sharedSource, context, { filename: 'shared-utils.js' });
  vm.runInContext(iconsSource, context, { filename: 'icons.js' });
  vm.runInContext(reviewSource, context, { filename: 'exam-review.js' });
  window.__examJobPoll = { first: 0, quick: 0, steady: 0, slow: 0, slowAfter: 0, announce: 0, reveal: 0, stall: 0, minShown: 0, backoff: [0, 0, 0, 0], timeout: 2000, checkRetry: 30 };
  window.__examCardClickDelay = delay;
  vm.runInContext(`const LANGUAGE_CODE = ${JSON.stringify(language)};\n${source}`, context, { filename: 'page-exam-timetable.js' });
  const $ = id => window.document.getElementById(id);
  await settle();
  $('loadCoursesBtn').click();
  await settled();
  const ui = {
    window, $, context, query,
    grid: $('schedGrid'),
    all: selector => Array.from($('schedGrid').querySelectorAll(selector)),
    tabs: () => ui.all('[data-agenda-day]'),
    panels: () => ui.all('[data-agenda-panel]'),
    tab: day => ui.tabs().find(item => item.dataset.agendaDay === day),
    panel: day => ui.panels().find(item => item.dataset.agendaPanel === day),
    period: (day, period) => ui.all('.et-agenda-period').find(item => item.dataset.day === day && item.dataset.period === period),
    card: code => ui.all('.et-course').filter(item => item.dataset.course === code)[0],
    active: () => window.document.activeElement,
    // Opens the nth saved run from the list.
    open: async (index = 0) => {
      $('historyList').querySelectorAll('.et-run-info')[index].click();
      await settled(10);
    },
    // Turns the phone: the query changes and the page's listener is told.
    turn: async on => {
      query.matches = on;
      for (const listener of query.listeners) listener({ matches: on, media: QUERY });
      await settled();
    },
    key: (element, name, extra = {}) => {
      const event = new window.KeyboardEvent('keydown', { key: name, bubbles: true, cancelable: true, ...extra });
      element.dispatchEvent(event);
      return event;
    },
    // A click on the card itself (not on a button).
    click: (code, detail = 1) => ui.card(code).querySelector('.et-course-code').dispatchEvent(new window.MouseEvent('click', { bubbles: true, detail })),
    lock: (day, period) => ui.all('[data-lock-day]').find(item => item.dataset.lockDay === day && (item.dataset.lockPeriod || undefined) === period),
    selected: () => ui.tabs().filter(item => item.getAttribute('aria-selected') === 'true').map(item => item.dataset.agendaDay),
  };
  await ui.open();
  return ui;
}

// The strip and the panels agree on one chosen day: selection, roving tabindex,
// the one panel shown, and each tab controlling the panel it labels.
function assertDay(ui, day, message = '') {
  const tabs = ui.tabs();
  assert.deepEqual(ui.selected(), [day], `selected tab ${message}`);
  assert.deepEqual(tabs.filter(item => item.getAttribute('tabindex') === '0').map(item => item.dataset.agendaDay), [day], `tabindex 0 ${message}`);
  assert.equal(tabs.filter(item => item.getAttribute('tabindex') === '-1').length, tabs.length - 1, `tabindex -1 ${message}`);
  assert.deepEqual(ui.panels().filter(item => !item.hidden).map(item => item.dataset.agendaPanel), [day], `panel shown ${message}`);
  for (const tab of tabs) {
    const panel = ui.$(tab.getAttribute('aria-controls'));
    assert.equal(panel.dataset.agendaPanel, tab.dataset.agendaDay, tab.id);
    assert.equal(panel.getAttribute('aria-labelledby'), tab.id);
    assert.equal(panel.getAttribute('role'), 'tabpanel');
  }
}

const NAMES = AR
  ? { Sun: 'الأحد', Mon: 'الاثنين', Tue: 'الثلاثاء', Wed: 'الأربعاء', Thu: 'الخميس' }
  : { Sun: 'Sunday', Mon: 'Monday', Tue: 'Tuesday', Wed: 'Wednesday', Thu: 'Thursday' };
const SHORT = AR
  ? { Sun: 'أحد', Mon: 'اثنين', Tue: 'ثلاثاء', Wed: 'أربعاء', Thu: 'خميس' }
  : { Sun: 'Sun', Mon: 'Mon', Tue: 'Tue', Wed: 'Wed', Thu: 'Thu' };
const TEXT = {
  title: (weekday, number) => say(`${NAMES[weekday]}, day ${number}`, `${NAMES[weekday]}، اليوم ${number}`),
  week: (number, total) => say(`Week ${number} of ${total}`, `الأسبوع ${number} من ${total}`),
  noExams: say('No exams', 'لا اختبارات'),
  notPlaced: say('Not placed', 'لم تُوزَّع'),
};

test('at phone width the agenda replaces the board: tabs in day order, the first day with exams chosen, one panel shown', async t => {
  const ui = await loaded(t);
  assert.ok(ui.grid.classList.contains('et-agenda'));
  assert.equal(ui.grid.classList.contains('et-board-weeks'), false);
  assert.equal(ui.all('table').length, 0);
  assert.equal(ui.all('td[data-day]').length, 0);
  assert.equal(ui.all('[data-lock-column]').length, 0);
  assert.deepEqual(ui.tabs().map(item => item.dataset.agendaDay), FIFTEEN);
  assert.equal(ui.all('.et-agenda-days[role="tablist"]').length, 1);
  assert.ok(ui.tabs().every(item => item.getAttribute('role') === 'tab'));
  assert.equal(ui.panels().length, 15);
  // Sunday and Monday of week 1 hold nothing: the agenda opens on Tuesday.
  assertDay(ui, 'W1-Tue');
  // One strip of days stands for the period overview.
  assert.equal(ui.$('examPeriodOverview').hidden, true);
});

test('when the phone query does not match the page draws the week board and no agenda', async t => {
  const ui = await loaded(t, { phone: false });
  assert.equal(ui.grid.classList.contains('et-agenda'), false);
  assert.ok(ui.grid.classList.contains('et-board-weeks'));
  assert.equal(ui.all('.et-agenda-days, [data-agenda-day], [data-agenda-panel], .et-agenda-period').length, 0);
  assert.equal(ui.all('table').length, 3);
  assert.equal(ui.all('td[data-day]').length, 45);
  assert.ok(ui.all('[data-lock-column]').length > 0);
  assert.equal(ui.$('examPeriodOverview').hidden, false);
});

test('tabs, panel title, week line and period facts say the day, its week, its exams and its invigilators', async t => {
  const run = runOf();
  run.qa.rooms = { invigilators_per_day: { 'W1-Tue': { M: 14, F: 10, total: 24 } } };
  const ui = await loaded(t, { run });
  const tuesday = ui.tab('W1-Tue');
  assert.equal(text(tuesday.querySelector('.et-agenda-tab-name')), SHORT.Tue);
  assert.equal(text(tuesday.querySelector('.et-agenda-tab-number')), '3');
  assert.equal(text(ui.tab('W3-Thu').querySelector('.et-agenda-tab-name')), SHORT.Thu);
  assert.equal(text(ui.tab('W3-Thu').querySelector('.et-agenda-tab-number')), '15');
  // The hidden load text a screen reader hears after the day.
  assert.equal(text(tuesday.querySelector('.visually-hidden')), say(': 2 exams, 71 seats', ': اختباران، 71 مقعداً'));
  assert.equal(text(ui.tab('W1-Sun').querySelector('.visually-hidden')), say(': no exams', ': لا اختبارات'));
  assert.equal(tuesday.querySelectorAll('.et-heat').length, 3);
  assert.deepEqual(ui.tabs().filter(item => item.classList.contains('et-agenda-week-start')).map(item => item.dataset.agendaDay), ['W2-Sun', 'W3-Sun']);
  const panel = ui.panel('W1-Tue');
  const title = panel.querySelector('h3.et-agenda-title');
  assert.equal(text(title), TEXT.title('Tue', 3));
  assert.equal(title.dataset.boardDay, 'W1-Tue');
  assert.equal(title.getAttribute('tabindex'), '-1');
  assert.equal(text(panel.querySelector('.et-agenda-week')), TEXT.week(1, 3));
  assert.equal(text(panel.querySelector('.et-week-day-facts')), say('2 exams, 71 seats', 'اختباران، 71 مقعداً'));
  // The invigilators in words: a finger points at no sign.
  const staff = panel.querySelector('.et-agenda-head .et-day-invigilators');
  assert.equal(text(staff.querySelector('span[aria-hidden="true"]')), say('24 invigilators', '24 مراقباً'));
  assert.equal(text(staff.querySelector('.visually-hidden')), say('24 invigilators at the latest check', '24 مراقباً في آخر فحص'));
  assert.equal(ui.panel('W2-Wed').querySelector('.et-day-invigilators'), null);
  assert.equal(text(ui.panel('W2-Wed').querySelector('h3')), TEXT.title('Wed', 9));
  assert.equal(text(ui.panel('W3-Thu').querySelector('.et-agenda-week')), TEXT.week(3, 3));
  assert.equal(text(ui.panel('W1-Sun').querySelector('.et-week-day-facts')), TEXT.noExams);
  const periods = Array.from(panel.querySelectorAll('.et-agenda-period'));
  assert.deepEqual(periods.map(item => [item.dataset.day, item.dataset.period, item.dataset.boardRow, item.dataset.locked]),
    PERIODS.map(period => ['W1-Tue', period, `W1-Tue|${period}`, 'false']));
  assert.deepEqual(periods.map(item => plain(text(item.querySelector('h4.et-agenda-period-title')))), PERIODS);
  assert.deepEqual(periods.map(item => text(item.querySelector('.et-agenda-period-facts'))), [say('2 exams, 71 seats', 'اختباران، 71 مقعداً'), TEXT.noExams, TEXT.noExams]);
  assert.equal(ui.period('W2-Wed', P2).querySelector('.et-agenda-period-facts').textContent, say('1 exam, 14 seats', 'اختبار واحد، 14 مقعداً'));
  assert.equal(ui.period('W1-Tue', P1).classList.contains('et-empty'), false);
  assert.equal(ui.period('W1-Tue', P2).classList.contains('et-empty'), true);
});

test('counts of 1, 2, 3 and 11 exams are said in the right form, and a run of plain weekdays has no week line', async t => {
  const extra = (prefix, count) => Array.from({ length: count }, (_, index) => ({
    course_code: `${prefix}${index + 1}`, source_course_code: `${prefix}${index + 1}`, course_name: `Course ${prefix}${index + 1}`,
    course_identity: `${prefix.toLowerCase()}${index + 1}`, enrolled_count: 1, credit_hours: 3, programs: ['AI'],
  }));
  const eleven = extra('AA', 11);
  const three = extra('BB', 3);
  const two = extra('CC', 2);
  const one = extra('DD', 1);
  const courses = [...eleven, ...three, ...two, ...one];
  const places = {};
  eleven.forEach(course => { places[course.course_code] = ['Sun', P1]; });
  three.forEach(course => { places[course.course_code] = ['Sun', P2]; });
  two.forEach(course => { places[course.course_code] = ['Mon', P1]; });
  one.forEach(course => { places[course.course_code] = ['Mon', P2]; });
  const ui = await loaded(t, { run: runOf({ days: WORK_DAYS, courses, places }), catalog: courses });
  assert.deepEqual(ui.tabs().map(item => item.dataset.agendaDay), WORK_DAYS);
  assert.equal(ui.all('.et-agenda-week').length, 0);
  assert.equal(ui.all('.et-agenda-week-start').length, 0);
  assertDay(ui, 'Sun');
  assert.equal(text(ui.panel('Sun').querySelector('h3')), TEXT.title('Sun', 1));
  const facts = (day, period) => text(ui.period(day, period).querySelector('.et-agenda-period-facts'));
  assert.equal(facts('Sun', P1), say('11 exams, 11 seats', '11 اختباراً، 11 مقعداً'));
  assert.equal(facts('Sun', P2), say('3 exams, 3 seats', '3 اختبارات، 3 مقاعد'));
  assert.equal(facts('Sun', P3), TEXT.noExams);
  assert.equal(facts('Mon', P1), say('2 exams, 2 seats', 'اختباران، مقعدان'));
  assert.equal(facts('Mon', P2), say('1 exam, 1 seat', 'اختبار واحد، مقعد واحد'));
  assert.equal(text(ui.panel('Sun').querySelector('.et-week-day-facts')), say('14 exams, 14 seats', '14 اختباراً، 14 مقعداً'));
  assert.equal(text(ui.tab('Mon').querySelector('.visually-hidden')), say(': 3 exams, 3 seats', ': 3 اختبارات، 3 مقاعد'));
  if (AR) {
    // The page's own forms agree with the strings above.
    const forms = vm.runInContext('AR_DAY_EXAMS', ui.context);
    const seats = vm.runInContext('AR_DAY_SEATS', ui.context);
    assert.equal(`${ui.window.arabicCount(11, forms)}، ${ui.window.arabicCount(11, seats)}`, facts('Sun', P1));
    assert.equal(`${ui.window.arabicCount(3, forms)}، ${ui.window.arabicCount(3, seats)}`, facts('Sun', P2));
    assert.equal(`${ui.window.arabicCount(2, forms)}، ${ui.window.arabicCount(2, seats)}`, facts('Mon', P1));
    assert.equal(`${ui.window.arabicCount(1, forms)}، ${ui.window.arabicCount(1, seats)}`, facts('Mon', P2));
  }
});

test('every placed exam is in exactly one period of exactly one panel; the exam with no time waits in a strip after the panels', async t => {
  const ui = await loaded(t);
  assert.equal(ui.all('.et-course').length, 7);
  for (const [code, [day, period]] of Object.entries(PLACES)) {
    const cards = ui.all('.et-course').filter(item => item.dataset.course === code);
    assert.equal(cards.length, 1, `${code} is drawn once`);
    if (day === 'OVERFLOW') continue;
    assert.deepEqual([cards[0].closest('.et-agenda-period').dataset.day, cards[0].closest('.et-agenda-period').dataset.period], [day, period], code);
    assert.equal(cards[0].closest('[data-agenda-panel]').dataset.agendaPanel, day, code);
  }
  const strip = ui.grid.querySelector('.et-unplaced');
  assert.equal(strip.previousElementSibling, ui.panels().at(-1));
  assert.equal(strip.closest('[data-agenda-panel]'), null);
  assert.ok(text(strip.querySelector('.et-unplaced-title')).startsWith(TEXT.notPlaced));
  assert.equal(text(strip.querySelector('.et-unplaced-count')), '1');
  assert.deepEqual(Array.from(strip.querySelectorAll('.et-course'), item => item.dataset.course), ['STAT301']);
  // No strip when every exam has a time.
  const placed = await loaded(t, { run: runOf({ places: OTHER_PLACES }) });
  assert.equal(placed.grid.querySelector('.et-unplaced'), null);
  assert.equal(placed.all('.et-course').length, 7);
});

test('a click on a tab chooses its day: selection, tabindex and the one shown panel follow', async t => {
  const ui = await loaded(t);
  ui.tab('W2-Mon').click();
  assertDay(ui, 'W2-Mon', 'after a click');
  ui.tab('W3-Thu').click();
  assertDay(ui, 'W3-Thu', 'after another click');
  ui.tab('W3-Thu').click();
  assertDay(ui, 'W3-Thu', 'after a click on the chosen day');
  ui.tab('W1-Sun').click();
  assertDay(ui, 'W1-Sun', 'on a day with no exams');
  assert.equal(text(ui.panel('W1-Sun').querySelector('.et-agenda-period-facts')), TEXT.noExams);
});

test('the arrow keys step through the days and wrap, Home and End go to the ends, and the keyboard goes with them', async t => {
  const ui = await loaded(t);
  // In Arabic the strip runs right to left: the arrows are mirrored.
  const forward = AR ? 'ArrowLeft' : 'ArrowRight';
  const back = AR ? 'ArrowRight' : 'ArrowLeft';
  const press = (name, extra) => {
    const event = ui.key(ui.tab(ui.selected()[0]), name, extra);
    return event;
  };
  ui.tab('W1-Tue').focus();
  assert.equal(press(forward).defaultPrevented, true);
  assertDay(ui, 'W1-Wed', 'forward');
  assert.equal(ui.active(), ui.tab('W1-Wed'));
  press(back);
  press(back);
  assertDay(ui, 'W1-Mon', 'back twice');
  assert.equal(ui.active(), ui.tab('W1-Mon'));
  press('End');
  assertDay(ui, 'W3-Thu', 'End');
  assert.equal(ui.active(), ui.tab('W3-Thu'));
  press(forward);
  assertDay(ui, 'W1-Sun', 'forward from the last day wraps to the first');
  assert.equal(ui.active(), ui.tab('W1-Sun'));
  press(back);
  assertDay(ui, 'W3-Thu', 'back from the first day wraps to the last');
  assert.equal(ui.active(), ui.tab('W3-Thu'));
  press('Home');
  assertDay(ui, 'W1-Sun', 'Home');
  assert.equal(ui.active(), ui.tab('W1-Sun'));
  // Other keys and keys with a modifier leave the day alone.
  assert.equal(press('a').defaultPrevented, false);
  press(forward, { ctrlKey: true });
  press(forward, { shiftKey: true });
  assertDay(ui, 'W1-Sun', 'a modifier key');
});

test('a card of the agenda cannot be dragged, has Details and no Pin or Move, and shows its panel at once on a click', async t => {
  // The board waits for a double click before it opens the panel; the agenda does not.
  const ui = await loaded(t, { delay: 60000 });
  const cards = ui.all('.et-course');
  assert.equal(cards.length, 7);
  for (const card of cards) {
    assert.equal(card.getAttribute('draggable'), 'false', card.dataset.course);
    assert.equal(card.querySelectorAll('[data-exam-pin], [data-exam-move]').length, 0, card.dataset.course);
    // The shared-students button stays in the markup, hidden by the stylesheet.
    const visible = Array.from(card.querySelectorAll('button')).filter(button => !button.classList.contains('et-related-action'));
    assert.deepEqual(visible.map(button => button.hasAttribute('data-exam-details')), [true], card.dataset.course);
  }
  assert.equal(ui.$('examInspector').hidden, true);
  ui.click('AI212');
  await settled();
  assert.equal(ui.$('examInspector').hidden, false);
  assert.equal(text(ui.$('examInspectorCode')), 'AI212');
  assert.equal(ui.card('AI212').classList.contains('et-inspected'), true);
  assert.equal(ui.card('AI212').querySelector('[data-exam-details]').getAttribute('aria-expanded'), 'true');
  // Details is the keyboard's way in, and closes the panel again for the same exam.
  ui.card('CS111 (1)').querySelector('[data-exam-details]').click();
  await settled();
  assert.equal(text(ui.$('examInspectorCode')), 'CS111 (1)');
  // The same card on the board is draggable.
  const board = await loaded(t, { phone: false });
  assert.equal(board.card('AI212').getAttribute('draggable'), 'true');
});

test('a double click on an agenda card pins nothing', async t => {
  const ui = await loaded(t, { delay: 60000 });
  ui.click('MATH101', 1);
  ui.click('MATH101', 2);
  ui.card('MATH101').querySelector('.et-course-code').dispatchEvent(new ui.window.MouseEvent('dblclick', { bubbles: true, detail: 2 }));
  await settled();
  assert.equal(ui.card('MATH101').classList.contains('et-pinned'), false);
  assert.equal(ui.$('undoExamBtn').disabled, true, 'no edit was made');
  assert.equal(ui.$('examInspector').hidden, false);
  assert.equal(text(ui.$('examInspectorCode')), 'MATH101');
});

// A period lock toggled on the chosen day gives Undo something to take back.
const lockAndUndo = async ui => {
  ui.tab('W3-Mon').click();
  ui.lock('W3-Mon', P1).click();
  await settled();
  assert.equal(ui.period('W3-Mon', P1).dataset.locked, 'true');
  assert.equal(ui.$('undoExamBtn').disabled, false);
};

test('the chosen day stays through Undo', async t => {
  const ui = await loaded(t);
  await lockAndUndo(ui);
  assertDay(ui, 'W3-Mon', 'after the lock');
  ui.$('undoExamBtn').click();
  await settled();
  assert.equal(ui.period('W3-Mon', P1).dataset.locked, 'false', 'the lock is undone');
  assertDay(ui, 'W3-Mon', 'after Undo');
  ui.$('redoExamBtn').click();
  await settled();
  assert.equal(ui.period('W3-Mon', P1).dataset.locked, 'true');
  assertDay(ui, 'W3-Mon', 'after Redo');
});

test('the chosen day stays through Check', async t => {
  const modes = [];
  const ui = await loaded(t, {
    build: (payload, url) => {
      modes.push(url.endsWith('/draft-impact/') ? 'check' : payload.mode);
      const { run_revision: _revision, ...draft } = runOf();
      return { ...draft, run_id: undefined, editor_revision: payload.editor_revision };
    },
  });
  await lockAndUndo(ui);
  ui.$('checkDraftBtn').click();
  await settled(10);
  assert.deepEqual(modes, ['check']);
  assert.ok(ui.grid.classList.contains('et-agenda'));
  assertDay(ui, 'W3-Mon', 'after Check');
});

test('the chosen day stays through Discard, which loads the run again', async t => {
  const ui = await loaded(t);
  await lockAndUndo(ui);
  ui.$('examDiscardBtn').click();
  await settled(10);
  assert.equal(ui.period('W3-Mon', P1).dataset.locked, 'false', 'the lock is gone');
  assert.equal(ui.$('undoExamBtn').disabled, true);
  assertDay(ui, 'W3-Mon', 'after Discard');
});

test('another run opens on its first day with exams, not on the day the last run was left on', async t => {
  const ui = await loaded(t, { other: runOf({ id: 32, label: 'Other run', places: OTHER_PLACES }) });
  assertDay(ui, 'W1-Tue', 'first run');
  ui.tab('W3-Mon').click();
  assertDay(ui, 'W3-Mon');
  await ui.open(1);
  assertDay(ui, 'W1-Wed', 'second run');
  ui.tab('W2-Sun').click();
  await ui.open(0);
  assertDay(ui, 'W1-Tue', 'first run opened again');
});

test('Find shows the exam on its own day and takes the keyboard to its card', async t => {
  const ui = await loaded(t);
  assertDay(ui, 'W1-Tue');
  ui.window.findExamInTimetable('is201-db');
  assertDay(ui, 'W3-Thu', 'after Find');
  const found = ui.card('IS201');
  assert.equal(found.closest('[data-agenda-panel]').hidden, false);
  assert.ok(found.classList.contains('et-found-exam'));
  assert.equal(ui.active(), found);
  // A second Find on an exam of another day moves the agenda there.
  ui.window.findExamInTimetable('cs111-programming');
  assertDay(ui, 'W2-Wed', 'after a second Find');
  assert.equal(ui.active(), ui.card('CS111 (2)'));
});

test('closing the side panel brings the day of its exam back, and the conflict matrix shows the day of the exam it names', async t => {
  const ui = await loaded(t, { run: runOf({ conflicts: [{ course_a: 'AI212', course_b: 'MATH101', shared: 4 }] }) });
  // The panel of an exam of another day: its close button returns to that card's day.
  ui.window.findExamInTimetable('is201-db');
  ui.card('IS201').querySelector('[data-exam-details]').click();
  await settled();
  assert.equal(ui.$('examInspector').hidden, false);
  ui.tab('W1-Sun').click();
  assertDay(ui, 'W1-Sun');
  ui.$('examInspectorClose').click();
  await settled();
  assert.equal(ui.$('examInspector').hidden, true);
  assertDay(ui, 'W3-Thu', 'after Close');
  // A header of the matrix filters to its exam and shows its day.
  ui.tab('W1-Sun').click();
  const header = Array.from(ui.$('matrixGrid').querySelectorAll('thead th[data-matrix-key]')).find(item => text(item) === 'MATH101');
  assert.ok(header, 'the matrix has a MATH101 header');
  header.click();
  await settled();
  assert.equal(ui.$('schedFilter').value, 'MATH101');
  assertDay(ui, 'W3-Mon', 'after the matrix');
  assert.equal(ui.active(), ui.card('MATH101'));
});

test('the search filter marks the days that hold a match, and clearing it clears the marks', async t => {
  const ui = await loaded(t);
  const hits = () => ui.tabs().filter(item => !item.querySelector('[data-agenda-hit]').hidden).map(item => item.dataset.agendaDay);
  const type = value => {
    ui.$('schedFilter').value = value;
    ui.$('schedFilter').dispatchEvent(new ui.window.Event('input'));
  };
  assert.deepEqual(hits(), []);
  type('MATH101');
  assert.deepEqual(hits(), ['W3-Mon']);
  // The mark is read after the day name: a screen reader hears it.
  assert.equal(text(ui.tab('W3-Mon').querySelector('[data-agenda-hit]')), say(', has a search match', '، فيه نتيجة للبحث'));
  assert.deepEqual(ui.all('.et-highlight').map(item => item.dataset.course), ['MATH101']);
  // A prefix finds both exams of CS111, on two days.
  type('cs*');
  assert.deepEqual(hits(), ['W1-Tue', 'W2-Wed']);
  // The chosen day is not changed by a search.
  assertDay(ui, 'W1-Tue');
  type('nothing-like-this');
  assert.deepEqual(hits(), []);
  type('IS201');
  assert.deepEqual(hits(), ['W3-Thu']);
  type('');
  assert.deepEqual(hits(), []);
  assert.equal(ui.all('.et-highlight, .et-dim').length, 0);
});

test('a period lock toggles its period alone and survives a redraw; a day lock locks the day; there is no column lock', async t => {
  const ui = await loaded(t);
  ui.tab('W3-Mon').click();
  assert.equal(ui.all('[data-lock-column]').length, 0);
  const periodLock = ui.lock('W3-Mon', P1);
  assert.equal(periodLock.closest('.et-agenda-period'), ui.period('W3-Mon', P1));
  assert.equal(periodLock.getAttribute('aria-pressed'), 'false');
  periodLock.focus();
  periodLock.click();
  await settled();
  assert.equal(ui.lock('W3-Mon', P1).getAttribute('aria-pressed'), 'true');
  assert.equal(ui.period('W3-Mon', P1).dataset.locked, 'true');
  assert.ok(ui.period('W3-Mon', P1).classList.contains('et-locked'));
  assert.equal(ui.period('W3-Mon', P2).dataset.locked, 'false');
  assert.equal(ui.period('W1-Tue', P1).dataset.locked, 'false');
  assert.equal(ui.active(), ui.lock('W3-Mon', P1), 'the keyboard stays on the lock pressed');
  assert.ok(ui.card('MATH101').classList.contains('et-in-locked'));
  // Another lock redraws the agenda: the first stays locked.
  ui.lock('W3-Mon', P2).click();
  await settled();
  assert.deepEqual(['W3-Mon'].flatMap(day => PERIODS.map(period => ui.period(day, period).dataset.locked)), ['true', 'true', 'false']);
  assertDay(ui, 'W3-Mon', 'after the locks');
  ui.lock('W3-Mon', P1).click();
  await settled();
  assert.equal(ui.period('W3-Mon', P1).dataset.locked, 'false');
  assert.equal(ui.lock('W3-Mon', P1).getAttribute('aria-pressed'), 'false');
  assert.equal(ui.period('W3-Mon', P2).dataset.locked, 'true');
  // The day's own lock sits in its head and locks every period of the day.
  ui.tab('W2-Wed').click();
  const dayLock = day => ui.all('.et-agenda-head [data-lock-day]').find(item => item.dataset.lockDay === day && !item.dataset.lockPeriod);
  assert.equal(dayLock('W2-Wed').getAttribute('aria-pressed'), 'false');
  dayLock('W2-Wed').click();
  await settled();
  assert.equal(dayLock('W2-Wed').getAttribute('aria-pressed'), 'true');
  assert.ok(dayLock('W2-Wed').closest('.et-agenda-head').classList.contains('et-locked'));
  assert.deepEqual(PERIODS.map(period => ui.period('W2-Wed', period).dataset.locked), ['true', 'true', 'true']);
  assert.deepEqual(PERIODS.map(period => ui.period('W2-Sun', period).dataset.locked), ['false', 'false', 'false']);
  assert.equal(ui.card('CS111 (2)').getAttribute('draggable'), 'false');
  assertDay(ui, 'W2-Wed', 'after the day lock');
  assert.equal(ui.all('[data-lock-column]').length, 0);
});

test('turning the phone draws the other layout, and turning it back brings the agenda to the day it was on', async t => {
  const ui = await loaded(t);
  ui.tab('W2-Wed').click();
  assertDay(ui, 'W2-Wed');
  await ui.turn(false);
  assert.equal(ui.grid.classList.contains('et-agenda'), false);
  assert.ok(ui.grid.classList.contains('et-board-weeks'));
  assert.equal(ui.all('table').length, 3);
  assert.equal(ui.all('.et-agenda-days, [data-agenda-panel]').length, 0);
  assert.equal(ui.all('td[data-day]').length, 45);
  assert.equal(ui.card('AI212').getAttribute('draggable'), 'true');
  assert.equal(ui.$('examPeriodOverview').hidden, false);
  await ui.turn(true);
  assert.ok(ui.grid.classList.contains('et-agenda'));
  assert.equal(ui.all('table').length, 0);
  assertDay(ui, 'W2-Wed', 'back on the phone');
  assert.equal(ui.$('examPeriodOverview').hidden, true);
  assert.equal(ui.all('.et-course').length, 7);
});

test('turning to the agenda while the button of a card has the keyboard keeps it there, on the day of that card', async t => {
  const ui = await loaded(t, { phone: false });
  const button = () => ui.card('MATH101').querySelector('[data-exam-details]');
  button().focus();
  assert.equal(ui.active(), button());
  await ui.turn(true);
  assert.equal(ui.active(), button(), 'on the agenda');
  assertDay(ui, 'W3-Mon', "the card's day");
  await ui.turn(false);
  assert.equal(ui.active(), button(), 'back on the board');
});

test('an exam moved on the board while the window was wide shows on the agenda at its new day', async t => {
  const ui = await loaded(t, { phone: false });
  const target = ui.all('td[data-day]').find(item => item.dataset.day === 'W2-Mon' && item.dataset.period === P1);
  for (const type of ['dragover', 'drop']) {
    const event = new ui.window.Event(type, { bubbles: true, cancelable: true });
    Object.defineProperty(event, 'dataTransfer', { value: { dropEffect: 'none', effectAllowed: 'move', setData() {}, getData: () => 'GS104' } });
    target.dispatchEvent(event);
  }
  await settled();
  assert.equal(ui.$('undoExamBtn').disabled, false);
  await ui.turn(true);
  const card = ui.card('GS104');
  assert.deepEqual([card.closest('.et-agenda-period').dataset.day, card.closest('.et-agenda-period').dataset.period], ['W2-Mon', P1]);
  assert.ok(card.classList.contains('et-moved'));
  assertDay(ui, 'W1-Tue');
  // Undo on the agenda takes it back to its place.
  ui.$('undoExamBtn').click();
  await settled();
  assert.deepEqual([ui.card('GS104').closest('.et-agenda-period').dataset.day, ui.card('GS104').closest('.et-agenda-period').dataset.period], ['W2-Sun', P3]);
});
