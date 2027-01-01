/*
 * The timetable card of the student's chat (static/js/page-student-advisor.js): every timetable is
 * the week that all pages draw (static/js/plan-week.js), with the list of its courses. The cards
 * are answers of the real tool: tests/test_advisor_timetable_week.py makes them and runs this suite.
 * The student keeps SP201, SP202 and SP203, whose Thursday class is online; SP211 is added. A
 * section that is kept has the title the university gives it, which is Arabic.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const vm = require('node:vm');
const { JSDOM } = require('jsdom');

const [WEEK, WORDS, CHAT] = ['plan-week.js', 'advisor-words.js', 'page-student-advisor.js']
  .map((name) => fs.readFileSync(path.join(__dirname, '../../static/js', name), 'utf8'));
const CARDS = fs.readFileSync(process.env.SA_CARDS, 'utf8');
const card = (name) => JSON.parse(CARDS)[name];

/* What a page must hold for the script to run in it. */
const PAGE = '<form id="saForm"><textarea id="saQuestion"></textarea><button id="saSend"></button></form><div id="saMessages"></div><div id="saConvList"></div>';

function show(t, presentation, { isArabic = false, scripts = [WEEK, WORDS, CHAT] } = {}) {
  const dom = new JSDOM(PAGE, { runScripts: 'outside-only', pretendToBeVisual: true });
  t.after(() => dom.window.close());
  dom.window.__STUDENT_ADVISOR__ = { isArabic, cardOnly: true, urls: {} };
  for (const source of scripts) vm.runInContext(source, dom.getInternalVMContext());
  return dom.window.__SA_RENDER_TIMETABLE_CARD__(presentation);
}

const all = (part, selector) => [...part.querySelectorAll(selector)];
const words = (nodes) => nodes.map((node) => node.textContent);
/* "SP211 MON new": a class of the week, its day and what the timetable does to its course. */
const classes = (part) => all(part, '.wk-b').map((box) => `${box.dataset.code} ${box.dataset.kind || '-'}`);
const kinds = (part) => [...new Set(classes(part))].sort();
/* A course of the list, part by part. */
const list = (part) => all(part, '.wk-list li').map((row) => words(all(row, ':scope > strong, :scope > span')).join(' | '));

test('a timetable around what the student has: the week holds both, and the list what is added', (t) => {
  const option = show(t, card('around')).querySelector('.sa-tt-option');
  assert.deepEqual(kinds(option), ['SP201 own', 'SP202 own', 'SP203 own', 'SP211 new']);
  assert.equal(classes(option).length, 8);
  assert.deepEqual(words(all(option, '.wk-lg > span')), ['added', 'as registered now']);
  assert.equal(option.querySelector('.wk-list h5').textContent, 'Added courses');
  assert.deepEqual(list(option), ['SP211 M2 | ALGORITHMS II | Mon, Wed 10:30–11:45']);
  const said = words(all(option, '.sr-only li'));
  assert.equal(said[0], 'Sunday 09:00–10:15: SP201 الخوارزميات 1, section M1, as registered now');
  assert.ok(said.includes('Monday 10:30–11:45: SP211 ALGORITHMS II, section M2, new'), said.join('\n'));
});

test('what stays has a week and a list of its own, once for all the timetables', (t) => {
  const shown = show(t, card('around'));
  assert.equal(all(shown, '.sa-tt-current').length, 1);
  const kept = shown.querySelector('.sa-tt-current');
  assert.deepEqual(kinds(kept), ['SP201 -', 'SP202 -', 'SP203 -']);
  assert.equal(kept.querySelector('.wk-lg, h5'), null);
  assert.equal(kept.querySelector('.wk-list ul').getAttribute('role'), 'list', 'Safari forgets a list without marks');
  assert.deepEqual(list(kept), [
    'SP201 M1 | الخوارزميات 1 | Sun, Tue 09:00–10:15',
    'SP202 M1 | نظم قواعد البيانات | Mon, Wed 09:00–10:15',
    'SP203 M1 | مهارات الاتصال | Wed 17:00–18:15 · Thu 19:00–20:40 (Online)',
  ]);
});

test('only the class that the server calls online stands in the row of the online ones', (t) => {
  for (const name of ['around', 'scratch']) {
    const weeks = all(show(t, card(name)), '.wk');
    assert.ok(weeks.length >= 3, name);
    for (const week of weeks) assert.deepEqual(words(all(week, '.wk-onc .wk-cd, .wk-onc .wk-b3')), ['SP203', '19:00–20:40'], name);
  }
});

test('a course has one colour on the whole card, in its weeks and beside its name', (t) => {
  for (const name of ['around', 'scratch']) {
    const hues = new Map();
    const add = (code, hue) => hues.set(code, (hues.get(code) || new Set()).add(hue));
    const shown = show(t, card(name));
    all(shown, '.wk-b').forEach((box) => add(box.dataset.code, box.dataset.hue));
    all(shown, '.wk-list li').forEach((row) => add(row.querySelector('strong').textContent.split(' ')[0], row.querySelector('.wk-sw').dataset.hue));
    assert.ok(hues.size >= 4, name);
    for (const [code, found] of hues) assert.equal(found.size, 1, `${name} ${code}: ${[...found]}`);
    assert.equal(new Set([...hues.values()].map((found) => [...found][0])).size, hues.size, name);
  }
});

test('from scratch there is nothing to mark, and the list is the whole timetable', (t) => {
  const shown = show(t, card('scratch'));
  assert.equal(shown.querySelector('.sa-tt-current, .wk-lg'), null);
  const [first] = all(shown, '.sa-tt-option');
  assert.deepEqual(kinds(first), ['SP201 -', 'SP202 -', 'SP203 -', 'SP211 -', 'SP212 -']);
  assert.equal(first.querySelector('.wk-list h5').textContent, 'Courses');
  assert.equal(list(first).length, 5);
});

test('all the weeks of a card open at the same hour, so that they can be compared', (t) => {
  const later = JSON.parse(JSON.stringify(card('around')).replaceAll('09:00', '12:00').replaceAll('10:15', '13:15'));
  const [first] = later.alternatives;
  // One more timetable, whose own course starts before everything else on the card.
  later.alternatives.push(JSON.parse(JSON.stringify(first).replaceAll('10:30', '08:30')));
  const hours = all(show(t, later), '.wk-grid').map((week) => week.querySelector('.wk-tm').textContent);
  assert.equal(hours.length, later.alternatives.length + 1, 'what stays has a week too');
  assert.deepEqual([...new Set(hours)], ['08:00']);
});

test('a replacement marks the course that comes in, and no other', (t) => {
  const course = (code) => ({ course_code: code, credits: 3 });
  const shown = show(t, { ...card('scratch'), mode: 'certified_replacement', replacement: { remove_course: course('SP999'), add_course: course('SP212') } });
  const [first] = all(shown, '.sa-tt-option');
  assert.deepEqual(kinds(first).filter((said) => !said.endsWith(' -')), ['SP212 new']);
  assert.deepEqual(words(all(first, '.wk-lg > span')), ['added']);
  assert.equal(first.querySelector('.wk-list h5').textContent, 'Courses');
});

test('an expected timetable is not called a registered one', (t) => {
  const option = show(t, { ...card('around'), baseline_kind: 'EXPECTED_PLAN' }).querySelector('.sa-tt-option');
  assert.equal(option.querySelector('.wk-lg > span:last-child').textContent, 'as expected now');
  assert.match(option.querySelector('.sr-only li').textContent, /, as expected now$/);
});

test('an older answer: what stays is not added, and a line that is no class is kept as it is', (t) => {
  const old = card('around');
  for (const row of old.baseline_sections) delete row.online_meetings;
  for (const option of old.alternatives) for (const row of option.meetings) delete row.online;
  old.baseline_sections[1].meetings.push('Tuesday, by appointment');
  old.baseline_sections.push({ course_code: 'SP998', section: 'M1', meetings: ['by appointment'] });
  old.baseline_sections.push({ course_code: 'SP999', section: 'M1', meetings: [] });
  old.alternatives[0].courses.push({ course_code: 'SP201', course_name: 'ALGORITHMS I', section: 'M1' });
  old.alternatives[0].meetings.push({ course_code: 'SP201', section: 'M1', day: 'SUN', start: '09:00', end: '10:15' });

  const shown = show(t, old);
  const option = shown.querySelector('.sa-tt-option');
  assert.deepEqual(kinds(option), ['SP201 own', 'SP202 own', 'SP203 own', 'SP211 new']);
  assert.equal(classes(option).length, 8);
  assert.equal(list(option).length, 1);
  assert.equal(shown.querySelector('.wk-onc'), null, 'the hour does not make a class an online one');
  const kept = list(shown.querySelector('.sa-tt-current'));
  assert.equal(kept[1], 'SP202 M1 | نظم قواعد البيانات | Mon, Wed 09:00–10:15 | Tuesday, by appointment');
  assert.deepEqual(kept.slice(3), ['SP998 M1 | by appointment', 'SP999 M1 | no class times']);
});

test('a timetable without a class time is a list and no empty week', (t) => {
  const untimed = card('scratch');
  for (const option of untimed.alternatives) option.meetings = [];
  const shown = show(t, untimed);
  assert.equal(shown.querySelector('.wk'), null);
  assert.equal(list(shown)[0], 'SP201 M1 | ALGORITHMS I | no class times');
});

test('what stays is drawn around a course without a class time too', (t) => {
  const untimed = card('around');
  untimed.alternatives[0].meetings = [];
  const option = show(t, untimed).querySelector('.sa-tt-option');
  assert.deepEqual(kinds(option), ['SP201 own', 'SP202 own', 'SP203 own']);
  assert.deepEqual(list(option), ['SP211 M2 | ALGORITHMS II | no class times']);
});

test('in Arabic the card says the same, in the words of the week', (t) => {
  const shown = show(t, card('around'), { isArabic: true });
  assert.equal(shown.dir, 'rtl');
  const option = shown.querySelector('.sa-tt-option');
  assert.deepEqual(words(all(option, '.wk-lg > span')), ['مضاف', 'كما هو مسجّل']);
  assert.equal(option.querySelector('.wk-list h5').textContent, 'المقررات المضافة');
  assert.deepEqual(list(option), ['SP211 M2 | ALGORITHMS II | الاثنين، الأربعاء 10:30–11:45']);
  for (const time of all(option, '.wk-list .wk-nb bdi')) assert.equal(time.dir, 'ltr');
});

test('without the script of the week there is no card, and the answer above it stands', (t) => {
  assert.equal(show(t, card('around'), { scripts: [WORDS, CHAT] }), null);
});
