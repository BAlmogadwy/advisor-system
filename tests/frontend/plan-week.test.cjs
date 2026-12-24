/*
 * static/js/plan-week.js: the week, the words for a class time and the clashes, as every page
 * about a student's timetable plan draws them. Runs through tests/test_student_planner_frontend.py.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const vm = require('node:vm');
const { JSDOM } = require('jsdom');

const SOURCE = fs.readFileSync(path.join(__dirname, '../../static/js/plan-week.js'), 'utf8');

function load(t) {
  const dom = new JSDOM('<!doctype html><div id="host"></div>', { runScripts: 'outside-only' });
  t.after(() => dom.window.close());
  vm.runInContext(SOURCE, dom.getInternalVMContext(), { filename: 'plan-week.js' });
  return { window: dom.window, PlanWeek: dom.window.PlanWeek, host: dom.window.document.getElementById('host') };
}

const klass = (code, day, start, end, more = {}) => ({ code, name: `${code} NAME`, section: 'M1', day, start, end, online: false, kind: 'own', hue: 1, ...more });
const words = (nodes) => [nodes].flat(Infinity).map((node) => (typeof node === 'object' ? node.textContent : String(node))).join('');

test('the same hour on several days is said once, in week order', (t) => {
  const { PlanWeek } = load(t);
  const meetings = [klass('A', 'WED', '10:30', '11:45'), klass('A', 'THU', '10:45', '12:25'), klass('A', 'MON', '10:30', '11:45')];
  assert.equal(words(PlanWeek.when(meetings, 'en')), 'Mon, Wed 10:30–11:45 · Thu 10:45–12:25');
  assert.equal(words(PlanWeek.when(meetings, 'ar')), 'الاثنين، الأربعاء 10:30–11:45 · الخميس 10:45–12:25');
});

test('an online class says so, and is not joined to a class on campus at the same hour', (t) => {
  const { PlanWeek } = load(t);
  const meetings = [klass('A', 'SUN', '19:00', '20:40', { online: true }), klass('A', 'TUE', '19:00', '20:40')];
  assert.equal(words(PlanWeek.when(meetings, 'en')), 'Sun 19:00–20:40 (Online) · Tue 19:00–20:40');
});

test('a class with no usable day or time is not drawn and not said', (t) => {
  const { PlanWeek, host } = load(t);
  const broken = [klass('A', '', '09:00', '10:00'), klass('B', 'SUN', '', '10:00'), klass('C', 'SUN', '10:00', '09:00'), klass('D', 'XYZ', '09:00', '10:00')];
  assert.equal(words(PlanWeek.when(broken, 'en')), '');
  PlanWeek.render(host, broken, { language: 'en' });
  assert.equal(host.querySelectorAll('.stp-b').length, 0);
  assert.equal(host.querySelectorAll('.sr-only li').length, 0);
});

test('a time stands as one left-to-right run, so Arabic cannot turn it round', (t) => {
  const { PlanWeek, host } = load(t);
  PlanWeek.render(host, [klass('A', 'SUN', '08:40', '10:20')], { language: 'ar' });
  const time = host.querySelector('.stp-b3');
  assert.equal(time.children.length, 1);
  assert.equal(time.firstChild.dir, 'ltr');
  assert.equal(time.textContent, '08:40–10:20');
  for (const node of host.querySelectorAll('.stp-tm, .plb-cd, .stp-b2')) assert.equal(node.firstChild.dir, 'ltr', node.textContent);
});

test('two courses clash once however often they meet, and only when they overlap', (t) => {
  const { PlanWeek } = load(t);
  const clash = (...classes) => JSON.parse(JSON.stringify(PlanWeek.clashes(classes)));
  assert.deepEqual(clash(klass('B', 'SUN', '09:00', '10:15'), klass('A', 'SUN', '10:00', '11:00'),
    klass('B', 'TUE', '09:00', '10:15'), klass('A', 'TUE', '10:00', '11:00')), [['A', 'B']]);
  assert.deepEqual(clash(klass('A', 'SUN', '09:00', '10:15'), klass('B', 'SUN', '10:15', '11:00')), [], 'one ends as the other starts');
  assert.deepEqual(clash(klass('A', 'SUN', '09:00', '10:15'), klass('B', 'MON', '09:00', '10:15')), [], 'another day');
  assert.deepEqual(clash(klass('A', 'SUN', '09:00', '10:15'), klass('A', 'SUN', '10:00', '11:00')), [], 'one course');
  // A long class hides nothing: the third one starts after the second has ended.
  assert.deepEqual(clash(klass('A', 'SUN', '08:00', '12:00'), klass('B', 'SUN', '08:30', '09:00'), klass('C', 'SUN', '11:00', '11:30')), [['A', 'B'], ['A', 'C']]);
});

test('classes that overlap stand side by side, and the rest keep the whole day', (t) => {
  const { PlanWeek, host } = load(t);
  PlanWeek.render(host, [klass('A', 'SUN', '09:00', '10:15'), klass('B', 'SUN', '10:00', '11:00'), klass('C', 'SUN', '13:00', '14:15')], { language: 'en' });
  const box = (code) => host.querySelector(`.stp-b[data-code="${code}"]`);
  assert.deepEqual(['A', 'B'].map((code) => [box(code).style.getPropertyValue('--stp-lane'), box(code).style.getPropertyValue('--stp-lanes'), box(code).dataset.clash]),
    [['0', '2', 'true'], ['1', '2', 'true']]);
  assert.equal(box('C').dataset.clash, undefined);
});

test('a class stands in its day, from its start to its end, five minutes a row', (t) => {
  const { PlanWeek, host } = load(t);
  const week = PlanWeek.render(host, [klass('A', 'TUE', '08:40', '10:20')], { language: 'en' });
  const box = host.querySelector('.stp-b');
  assert.equal(box.style.gridColumn, '4');
  assert.equal(box.style.gridRow, '10 / 30');
  assert.equal(week.style.getPropertyValue('--stp-rows'), '84', '08:00 to 15:00');
});

test('the week opens earlier, closes later and gains a day only when a class needs it', (t) => {
  const { PlanWeek, host } = load(t);
  const heads = () => [...host.querySelectorAll('.stp-dh')].map((node) => node.textContent);
  const hours = () => [...host.querySelectorAll('.stp-tm')].map((node) => node.textContent);
  PlanWeek.render(host, [klass('A', 'SUN', '09:00', '10:00')], { language: 'en' });
  assert.deepEqual(heads(), ['Sun', 'Mon', 'Tue', 'Wed', 'Thu']);
  assert.deepEqual([hours()[0], hours().at(-1)], ['08:00', '14:00']);
  PlanWeek.render(host, [klass('A', 'SAT', '07:30', '08:20'), klass('B', 'SUN', '15:10', '16:50')], { language: 'en' });
  assert.deepEqual(heads(), ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Sat']);
  assert.deepEqual([hours()[0], hours().at(-1)], ['07:00', '16:00']);
});

test('an online class has a row of its own and never stretches the campus day', (t) => {
  const { PlanWeek, host } = load(t);
  PlanWeek.render(host, [klass('A', 'SUN', '09:00', '10:00'), klass('B', 'MON', '19:00', '20:40', { online: true })], { language: 'en' });
  assert.equal([...host.querySelectorAll('.stp-tm')].at(-1).textContent, '14:00');
  assert.equal(host.querySelector('.stp-onl').textContent, 'Online');
  assert.ok(host.querySelector('.stp-onc .stp-b--on[data-code="B"]'));
  PlanWeek.render(host, [klass('A', 'SUN', '19:00', '20:40')], { language: 'en' });
  assert.equal(host.querySelector('.stp-onl'), null, 'an evening class on campus is drawn at its hour');
  assert.equal([...host.querySelectorAll('.stp-tm')].at(-1).textContent, '20:00');
});

test('under each day: how many classes and when the last one ends, or that there are none', (t) => {
  const { PlanWeek, host } = load(t);
  const classes = [klass('A', 'SUN', '09:00', '12:00'), klass('B', 'SUN', '10:00', '11:00'), klass('C', 'MON', '19:00', '20:40', { online: true })];
  PlanWeek.render(host, classes, { language: 'en' });
  const feet = () => [...host.querySelectorAll('.stp-df')].map((node) => node.textContent);
  assert.deepEqual(feet(), ['2 classesends 12:00', 'Online only', 'Free', 'Free', 'Free']);
  PlanWeek.render(host, classes, { language: 'en', foot: false });
  assert.deepEqual(feet(), []);
});

test('Arabic counts one and two classes in words', (t) => {
  const { PlanWeek } = load(t);
  const { classes } = PlanWeek.text('ar');
  assert.deepEqual([1, 2, 3, 10, 11].map(classes), ['محاضرة', 'محاضرتان', '3 محاضرات', '10 محاضرات', '11 محاضرة']);
});

test('what a timetable does to a course is a word and a sign, not only a colour', (t) => {
  const { PlanWeek, host } = load(t);
  PlanWeek.render(host, [klass('A', 'SUN', '09:00', '10:15', { kind: 'new' }), klass('B', 'MON', '09:00', '10:15', { kind: 'chg' }), klass('C', 'TUE', '09:00', '10:15')], { language: 'en' });
  const box = (code) => host.querySelector(`.stp-b[data-code="${code}"]`);
  assert.equal(box('A').querySelector('.stp-mk').textContent, 'New');
  assert.equal(box('B').querySelector('.stp-mk').textContent, 'Changed');
  assert.equal(box('C').querySelector('.stp-mk'), null);
  for (const code of ['A', 'B', 'C']) assert.ok(box(code).querySelector('.stp-b1 svg'), code);
  assert.match(box('A').title, /A NAME · M1 · 09:00–10:15 · new$/);
});

test('a screen reader gets the classes as a list, in the order of the week, and not the drawing', (t) => {
  const { PlanWeek, host } = load(t);
  PlanWeek.render(host, [klass('B', 'MON', '19:00', '20:40', { online: true, kind: 'new' }), klass('A', 'SUN', '09:00', '10:15')], { language: 'en', own: 'as registered now' });
  assert.equal(host.querySelector('.stp-wk').getAttribute('aria-hidden'), 'true');
  assert.deepEqual([...host.querySelectorAll('.sr-only li')].map((node) => node.textContent), [
    'Sunday 09:00–10:15: A A NAME, section M1, as registered now',
    'Monday 19:00–20:40: B B NAME, section M1, Online, new',
  ]);
});

test('drawing again replaces the week', (t) => {
  const { PlanWeek, host } = load(t);
  PlanWeek.render(host, [klass('A', 'SUN', '09:00', '10:15')], { language: 'en' });
  PlanWeek.render(host, [klass('B', 'SUN', '09:00', '10:15')], { language: 'en' });
  assert.equal(host.querySelectorAll('.stp-wk').length, 1);
  assert.deepEqual([...host.querySelectorAll('.stp-b')].map((node) => node.dataset.code), ['B']);
});

test('a name with markup in it is text', (t) => {
  const { PlanWeek, host } = load(t);
  PlanWeek.render(host, [klass('A', 'SUN', '09:00', '10:15', { name: '<img src=x>', section: '<b>M1</b>' })], { language: 'en' });
  assert.equal(host.querySelector('img, .stp-b2 b'), null);
  assert.equal(host.querySelector('.stp-b2').textContent, '<b>M1</b>');
});
