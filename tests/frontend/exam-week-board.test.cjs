/*
 * The week board (stage 2, docs/EXAM-TIMETABLE-UI.md): a run of more than five
 * days whose labels are all the setup form's week days (W1-Sun ... W3-Thu) is
 * drawn one table per week, days across and periods down; any other run keeps
 * the table of day rows. Executed through tests/test_exam_frontend_interactions.py
 * in English and in Arabic; the unmodified production page script runs against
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
const iconsSource = fs.readFileSync(path.join(__dirname, '../../static/js/icons.js'), 'utf8');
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
// Fifteen days, Sunday of week 1 to Thursday of week 3, as the setup form names them.
const FIFTEEN = weekDays(3);
// Eight days from a Tuesday: Sunday and Monday of week 1 are no exam days.
const EIGHT_FROM_TUESDAY = weekDays(2, 'Tue');
const PLACES = {
  AI212: ['W1-Sun', P1], 'CS111 (1)': ['W1-Sun', P1], 'CS111 (2)': ['W2-Wed', P2],
  GS104: ['W2-Sun', P3], IS201: ['W3-Thu', P3], MATH101: ['W3-Mon', P1], STAT301: ['OVERFLOW', 'Extra-1'],
};
const PLACES_FROM_TUESDAY = {
  AI212: ['W1-Tue', P1], 'CS111 (1)': ['W1-Wed', P2], 'CS111 (2)': ['W2-Sun', P2],
  GS104: ['W2-Mon', P3], IS201: ['W2-Thu', P3], MATH101: ['W1-Thu', P1], STAT301: ['W2-Tue', P1],
};

function slotsOf(days, periods = PERIODS) {
  const slots = days.flatMap(day => periods.map(period => ({ day, period })));
  slots.forEach((slot, index) => { slot.index = index; });
  return slots;
}

function weekRun({ days = FIFTEEN, places = PLACES, counts = {}, locks = [] } = {}) {
  const slots = slotsOf(days);
  const schedule = COURSES.map(course => {
    const [day, period] = places[course.course_code];
    const index = slots.find(slot => slot.day === day && slot.period === period)?.index ?? slots.length;
    const enrolled = course.course_code in counts ? counts[course.course_code] : course.enrolled_count;
    return { ...course, enrolled_count: enrolled, day, period, slot_index: index, rooms: [] };
  });
  return {
    ok: true, run_id: 31, run_revision: 0, label: 'Week board fixture', primary_status: 'clean', status_flags: [], input_fingerprint: 'week-inputs',
    enrollment_source: 'scraper_timetable', exam_term: '1448/1', running_term: '1448/1', assign_rooms: true,
    courses: schedule.map(entry => entry.course_code), courses_count: schedule.length, students_count: 234,
    schedule, slots, enrollment_scope: { programs: ['AI', 'CS', 'CS2', 'IS'], sections: ['F', 'M'] },
    credit_map: Object.fromEntries(schedule.map(entry => [entry.course_code, entry.credit_hours])),
    pinned: [], linked_exams: [], ...(locks.length ? { exam_locks: locks } : {}), qa: { max_per_day: 2 },
  };
}

const reply = (data, status = 200) => ({ ok: status < 400, status, json: async () => data });

// The page with `run` open. `build` answers a Check (draft-impact) and a Save
// (build), given the request's payload and address.
async function loaded(t, run = weekRun(), { build = null } = {}) {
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
  window.HTMLElement.prototype.scrollIntoView = function () { scrolled.push(this); };
  Object.defineProperty(window.document, 'hidden', { configurable: true, get: () => false });
  Object.defineProperty(window.document, 'visibilityState', { configurable: true, get: () => 'visible' });
  window.fetch = async (url, options = {}) => {
    requests.push({ url, ...options });
    if (url === '/ops/exam-timetable/filters/') return reply({ ok: true, programs: run.enrollment_scope.programs, sections: run.enrollment_scope.sections });
    if (url.startsWith('/ops/exam-timetable/list/')) return reply({ ok: true, runs: [{ id: run.run_id, label: run.label }] });
    if (url === `/ops/exam-timetable/${run.run_id}/`) return reply(run);
    if (build && ['/ops/exam-timetable/draft-impact/', '/ops/exam-timetable/build/'].includes(url)) return reply(await build(JSON.parse(options.body), url));
    if (url === '/ops/exam-timetable/preview-courses/') return reply({ ok: true, term: '1448/1', courses: COURSES });
    if (String(url).split('?')[0] === '/ops/exam-timetable/jobs/active/') return reply({ ok: true, job: null });
    const error = new Error(`Unexpected HTTP request: ${url}`);
    errors.push(error);
    throw error;
  };
  vm.runInContext(sharedSource, dom.getInternalVMContext(), { filename: 'shared-utils.js' });
  vm.runInContext(iconsSource, dom.getInternalVMContext(), { filename: 'icons.js' });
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
  const all = selector => Array.from(grid.querySelectorAll(selector));
  const card = code => all('.et-course').filter(item => item.dataset.course === code);
  const cell = (day, period) => all('td[data-day]').find(item => item.dataset.day === day && item.dataset.period === period);
  const placement = code => {
    const [only] = card(code);
    const where = only.closest('td');
    return where ? [where.dataset.day, where.dataset.period] : ['unplaced', null];
  };
  const fire = (target, type, code) => {
    const event = new window.Event(type, { bubbles: true, cancelable: true });
    Object.defineProperty(event, 'dataTransfer', { value: { dropEffect: 'none', effectAllowed: 'move', setData() {}, getData: () => code } });
    target.dispatchEvent(event);
    return event;
  };
  return { window, $, grid, all, card, cell, placement, fire, requests, scrolled };
}

const TEXT = {
  week: number => (AR ? `الأسبوع ${number}` : `Week ${number}`),
  caption: number => (AR ? `الأسبوع ${number}: الأيام في الأعمدة وفترات الاختبار في الصفوف.` : `Week ${number}: days are columns and exam periods are rows.`),
  days: AR ? ['الأحد', 'الاثنين', 'الثلاثاء', 'الأربعاء', 'الخميس'] : WORK_DAYS,
  day: number => (AR ? `اليوم ${number}` : `Day ${number}`),
  noDay: AR ? 'ليس يوم اختبار' : 'Not an exam day',
  noExams: AR ? 'لا اختبارات' : 'No exams',
  notPlaced: AR ? 'لم تُوزَّع' : 'Not placed',
  moved: AR ? 'نُقل منذ آخر حفظ' : 'moved since the last save',
};

test('a run of more than five week days is one table per week: days across, periods down, every exam once', async t => {
  const ui = await loaded(t);
  assert.ok(ui.grid.classList.contains('et-board-weeks'));
  const tables = ui.all('table');
  assert.deepEqual(tables.map(table => [table.classList.contains('et-week-grid'), table.dataset.week]), [[true, '1'], [true, '2'], [true, '3']]);
  tables.forEach((table, index) => {
    const week = index + 1;
    assert.equal(text(table.querySelector('caption')), TEXT.caption(week));
    assert.equal(text(table.querySelector('thead .et-week-label')), TEXT.week(week));
    assert.deepEqual(Array.from(table.querySelectorAll('thead .et-grid-day-label'), text), TEXT.days);
    const rows = Array.from(table.querySelectorAll('tbody tr'));
    assert.deepEqual(rows.map(row => row.dataset.boardRow), PERIODS.map(period => `W${week}|${period}`));
    rows.forEach((row, rowIndex) => {
      const head = row.querySelector('th[scope="row"]');
      assert.equal(text(head.querySelector('.et-grid-period-label')), PERIODS[rowIndex]);
      assert.equal(text(head.querySelector('.et-period-start')), PERIODS[rowIndex].slice(0, 5));
      assert.equal(text(head.querySelector('.et-period-end')), PERIODS[rowIndex].slice(6));
      // Each cell is the drop target of its own day (the column's) and period (the row's).
      assert.deepEqual(Array.from(row.querySelectorAll('td'), item => [item.dataset.day, item.dataset.period]),
        WORK_DAYS.map(day => [`W${week}-${day}`, PERIODS[rowIndex]]));
    });
  });
  // Days are numbered through the timetable, not the week.
  assert.deepEqual(ui.all('thead .et-week-day-number').map(text), FIFTEEN.map((_, index) => TEXT.day(index + 1)));
  assert.equal(ui.all('td[data-day]').length, 45);
  assert.equal(ui.all('.et-no-day').length, 0);
  for (const [code, [day, period]] of Object.entries(PLACES)) {
    assert.equal(ui.card(code).length, 1, `${code} is drawn once`);
    assert.deepEqual(ui.placement(code), day === 'OVERFLOW' ? ['unplaced', null] : [day, period], code);
  }
  // The exam no time was found for waits in one strip after the last week.
  const strip = ui.grid.querySelector('.et-unplaced');
  assert.equal(strip.previousElementSibling, tables.at(-1));
  assert.ok(text(strip.querySelector('.et-unplaced-title')).startsWith(TEXT.notPlaced));
  assert.equal(text(strip.querySelector('.et-unplaced-count')), '1');
  assert.deepEqual(Array.from(strip.querySelectorAll('.et-course'), item => item.dataset.course), ['STAT301']);
  assert.equal(ui.grid.querySelector('.et-overflow-row'), null);
});

test('each day says how many exams it holds and the seats they take; an empty day says so', async t => {
  const ui = await loaded(t, weekRun({ counts: { GS104: null } }));
  const facts = day => {
    const head = ui.all('thead th').find(th => th.querySelector(`[data-lock-day="${day}"]`));
    return text(head.querySelector('.et-week-day-facts'));
  };
  assert.equal(facts('W1-Sun'), AR ? 'اختباران، 71 مقعداً' : '2 exams, 71 seats');
  assert.equal(facts('W2-Wed'), AR ? 'اختبار واحد، 14 مقعداً' : '1 exam, 14 seats');
  assert.equal(facts('W1-Mon'), TEXT.noExams);
  // A day with an exam of unknown size counts its exams only.
  assert.equal(facts('W2-Sun'), AR ? 'اختبار واحد' : '1 exam');
});

test('a run from a Tuesday leaves Sunday and Monday of its first week empty: no exam day, no drop', async t => {
  const ui = await loaded(t, weekRun({ days: EIGHT_FROM_TUESDAY, places: PLACES_FROM_TUESDAY }));
  const [first, second] = ui.all('table');
  assert.equal(ui.all('table').length, 2);
  const heads = Array.from(first.querySelectorAll('thead th:not(.et-week-corner)'));
  assert.deepEqual(heads.map(th => th.classList.contains('et-no-day')), [true, true, false, false, false]);
  assert.deepEqual(heads.slice(0, 2).map(th => text(th.querySelector('.visually-hidden'))), [TEXT.noDay, TEXT.noDay]);
  assert.equal(heads[0].querySelector('button'), null);
  // Day 1 is the Tuesday; second week's Thursday is Day 8.
  assert.deepEqual(ui.all('thead .et-week-day-number').map(text), EIGHT_FROM_TUESDAY.map((_, index) => TEXT.day(index + 1)));
  for (const row of first.querySelectorAll('tbody tr')) {
    const cells = Array.from(row.querySelectorAll('td'));
    assert.deepEqual(cells.slice(0, 2).map(item => [item.className, item.dataset.day, item.textContent]), [['et-no-day', undefined, ''], ['et-no-day', undefined, '']]);
  }
  assert.equal(second.querySelectorAll('.et-no-day').length, 0);
  assert.equal(ui.all('td[data-day]').length, EIGHT_FROM_TUESDAY.length * PERIODS.length);
  // A drag over a no exam day is not offered a drop, and a drop there does nothing.
  const noDay = first.querySelector('tbody td.et-no-day');
  assert.equal(ui.fire(noDay, 'dragover', 'AI212').defaultPrevented, false);
  ui.fire(noDay, 'drop', 'AI212');
  assert.deepEqual(ui.placement('AI212'), ['W1-Tue', P1]);
  assert.equal(ui.$('undoExamBtn').disabled, true);
});

test('five days or fewer, or day labels that are not week days, keep the table of day rows', async t => {
  for (const days of [weekDays(1), ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Day 6'], [...weekDays(1), 'W2-Fri']]) {
    const places = Object.fromEntries(COURSES.map((course, index) => [course.course_code, index === COURSES.length - 1 ? ['OVERFLOW', 'Extra-1'] : [days[index % days.length], PERIODS[index % 3]]]));
    const ui = await loaded(t, weekRun({ days, places }));
    assert.equal(ui.grid.classList.contains('et-board-weeks'), false, days.join());
    assert.equal(ui.all('table').length, 1);
    assert.equal(ui.all('.et-week-grid').length, 0);
    // Rows are the days, columns the periods; the exam no time was found for
    // waits in the same strip as under the weeks.
    assert.deepEqual(ui.all('tbody tr').map(row => row.dataset.boardRow), days);
    assert.deepEqual(ui.all('tbody tr:first-child td').map(item => item.dataset.period), PERIODS);
    assert.ok(ui.card('STAT301')[0].closest('.et-unplaced').previousElementSibling.matches('table.et-day-grid'));
  }
});

test('an exam dropped on a week-3 cell moves there with a moved dot, and Undo takes both back', async t => {
  const ui = await loaded(t);
  assert.equal(ui.all('.et-moved').length, 0);
  assert.equal(ui.fire(ui.cell('W3-Tue', P1), 'dragover', 'CS111 (2)').defaultPrevented, true);
  ui.fire(ui.cell('W3-Tue', P1), 'drop', 'CS111 (2)');
  await settled();
  assert.deepEqual(ui.placement('CS111 (2)'), ['W3-Tue', P1]);
  const [moved] = ui.card('CS111 (2)');
  assert.deepEqual(ui.all('.et-moved').map(item => item.dataset.course), ['CS111 (2)']);
  assert.ok(moved.getAttribute('aria-label').includes(TEXT.moved), moved.getAttribute('aria-label'));
  // The Not placed strip is no drop target.
  const strip = ui.grid.querySelector('.et-unplaced');
  assert.equal(ui.fire(strip, 'dragover', 'GS104').defaultPrevented, false);
  ui.fire(strip, 'drop', 'GS104');
  await settled();
  assert.deepEqual(ui.placement('GS104'), ['W2-Sun', P3]);
  // The unplaced exam leaves the strip for a week-1 cell; the strip goes with it.
  ui.fire(ui.cell('W1-Mon', P2), 'drop', 'STAT301');
  await settled();
  assert.deepEqual(ui.placement('STAT301'), ['W1-Mon', P2]);
  assert.equal(ui.grid.querySelector('.et-unplaced'), null);
  assert.deepEqual(ui.all('.et-moved').map(item => item.dataset.course).sort(), ['CS111 (2)', 'STAT301']);
  ui.$('undoExamBtn').click();
  await settled();
  ui.$('undoExamBtn').click();
  await settled();
  assert.deepEqual(ui.placement('CS111 (2)'), ['W2-Wed', P2]);
  assert.deepEqual(ui.placement('STAT301'), ['unplaced', null]);
  assert.equal(ui.all('.et-moved').length, 0);
  assert.equal(ui.card('CS111 (2)')[0].getAttribute('aria-label').includes(TEXT.moved), false);
});

// The saved timetable as it is after CS111 (2) moved to Tuesday of week 3.
const MOVED = { ...PLACES, 'CS111 (2)': ['W3-Tue', P1] };

test('Save clears the moved dots: once saved, a move is measured from the saved run', async t => {
  const modes = [];
  const ui = await loaded(t, weekRun(), {
    build: (payload, url) => {
      modes.push(url.endsWith('/draft-impact/') ? 'check' : payload.mode);
      // Saved in place, one revision on; before it, the Check of the draft.
      if (payload.mode === 'save_loaded_changes') return { ...weekRun({ places: MOVED }), run_revision: 1 };
      const { run_revision: _revision, ...draft } = weekRun({ places: MOVED });
      return { ...draft, run_id: undefined, editor_revision: payload.editor_revision };
    },
  });
  ui.fire(ui.cell('W3-Tue', P1), 'drop', 'CS111 (2)');
  await settled();
  assert.deepEqual(ui.all('.et-moved').map(item => item.dataset.course), ['CS111 (2)']);
  ui.$('saveLoadedBtn').click();
  await settled(8);
  assert.deepEqual(modes, ['check', 'save_loaded_changes']);
  assert.deepEqual(ui.placement('CS111 (2)'), ['W3-Tue', P1]);
  assert.equal(ui.all('.et-moved').length, 0);
  assert.equal(ui.card('CS111 (2)')[0].getAttribute('aria-label').includes(TEXT.moved), false);
});

test('a period lock is in every week: one press locks the period on every day, focus stays on the copy pressed', async t => {
  const ui = await loaded(t);
  const copies = () => ui.all('[data-lock-column]').filter(button => button.dataset.lockColumn === P2);
  assert.deepEqual(copies().map(button => [button.dataset.lockWeek, button.getAttribute('aria-pressed')]), [['1', 'false'], ['2', 'false'], ['3', 'false']]);
  copies()[1].focus();
  copies()[1].click();
  await settled();
  assert.deepEqual(copies().map(button => button.getAttribute('aria-pressed')), ['true', 'true', 'true']);
  assert.equal(ui.window.document.activeElement, copies()[1]);
  assert.deepEqual(ui.all('td[data-locked="true"]').map(item => item.dataset.period), FIFTEEN.map(() => P2));
  copies()[1].click();
  await settled();
  assert.deepEqual(copies().map(button => button.getAttribute('aria-pressed')), ['false', 'false', 'false']);
  assert.equal(ui.window.document.activeElement, copies()[1]);
  assert.equal(ui.all('td[data-locked="true"]').length, 0);
});

test('a day lock sits in its column head and a cell lock in its cell: each locks that day or cell only', async t => {
  const ui = await loaded(t);
  const dayLock = () => ui.all('thead [data-lock-day]').find(button => button.dataset.lockDay === 'W2-Mon' && !button.dataset.lockPeriod);
  dayLock().focus();
  dayLock().click();
  await settled();
  assert.equal(dayLock().getAttribute('aria-pressed'), 'true');
  assert.equal(ui.window.document.activeElement, dayLock());
  assert.ok(dayLock().closest('th').classList.contains('et-locked'));
  assert.deepEqual(ui.all('td[data-locked="true"]').map(item => [item.dataset.day, item.dataset.period]), PERIODS.map(period => ['W2-Mon', period]));
  const cellLock = () => ui.all('td [data-lock-day]').find(button => button.dataset.lockDay === 'W3-Tue' && button.dataset.lockPeriod === P2);
  cellLock().focus();
  cellLock().click();
  await settled();
  assert.equal(ui.window.document.activeElement, cellLock());
  assert.equal(ui.cell('W3-Tue', P2).dataset.locked, 'true');
  assert.equal(ui.cell('W3-Tue', P1).dataset.locked, 'false');
  // A locked week-3 cell takes no drop.
  ui.fire(ui.cell('W3-Tue', P2), 'drop', 'GS104');
  await settled();
  assert.deepEqual(ui.placement('GS104'), ['W2-Sun', P3]);
});

test('Find shows a week-3 exam: marked, focused and scrolled to', async t => {
  const ui = await loaded(t);
  ui.window.findExamInTimetable('is201-db');
  const [found] = ui.card('IS201');
  assert.deepEqual(ui.all('.et-found-exam'), [found]);
  assert.equal(found.closest('table').dataset.week, '3');
  assert.equal(ui.window.document.activeElement, found);
  assert.equal(ui.scrolled.at(-1), found);
});

test('a card shows its code and students; its name is said, in title case, and its data keeps the code', async t => {
  const ui = await loaded(t);
  for (const [code, name, students] of [['AI212', 'Machine Learning', '40'], ['STAT301', 'Probability and Statistics for Engineers', '60']]) {
    const [card] = ui.card(code);
    assert.equal(text(card.querySelector('.et-course-code')), code);
    assert.equal(text(card.querySelector('.et-count')), students);
    assert.ok(card.getAttribute('aria-label').startsWith(`${code} — ${name}`), card.getAttribute('aria-label'));
    assert.equal(card.title, card.getAttribute('aria-label'), 'and on a hover');
    assert.ok(card.querySelector('[data-exam-details]').getAttribute('aria-label').includes(name));
    assert.equal(card.dataset.course, code);
  }
});
