/*
 * static/js/plan-week.js: the week, its key, the words for a class time and the clashes, as every
 * page that shows a student's week draws them. Runs through tests/test_student_planner_frontend.py.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const vm = require('node:vm');
const { JSDOM, VirtualConsole } = require('jsdom');

const SOURCE = fs.readFileSync(path.join(__dirname, '../../static/js/plan-week.js'), 'utf8');

function load(t, body = '<div id="host"></div>', language = 'en') {
  const errors = [];
  const virtualConsole = new VirtualConsole();
  virtualConsole.on('error', (error) => errors.push(error));
  const dom = new JSDOM(`<!doctype html><html lang="${language}"><body>${body}</body></html>`, { runScripts: 'outside-only', virtualConsole });
  t.after(() => dom.window.close());
  vm.runInContext(SOURCE, dom.getInternalVMContext(), { filename: 'plan-week.js' });
  return { window: dom.window, PlanWeek: dom.window.PlanWeek, host: dom.window.document.getElementById('host'), errors };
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
  assert.equal(host.querySelectorAll('.wk-b').length, 0);
  assert.equal(host.querySelectorAll('.sr-only li').length, 0);
});

test('a time stands as one left-to-right run, so Arabic cannot turn it round', (t) => {
  const { PlanWeek, host } = load(t);
  PlanWeek.render(host, [klass('A', 'SUN', '08:40', '10:20')], { language: 'ar' });
  const time = host.querySelector('.wk-b3');
  assert.equal(time.children.length, 1);
  assert.equal(time.firstChild.dir, 'ltr');
  assert.equal(time.textContent, '08:40–10:20');
  for (const node of host.querySelectorAll('.wk-tm, .wk-cd, .wk-sc')) assert.equal(node.firstChild.dir, 'ltr', node.textContent);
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
  const box = (code) => host.querySelector(`.wk-b[data-code="${code}"]`);
  assert.deepEqual(['A', 'B'].map((code) => [box(code).style.getPropertyValue('--wk-lane'), box(code).style.getPropertyValue('--wk-lanes'), box(code).dataset.clash]),
    [['0', '2', 'true'], ['1', '2', 'true']]);
  assert.equal(box('C').dataset.clash, undefined);
});

test('a section in two rooms at one hour has one class, and no clash with itself', (t) => {
  const { PlanWeek, host } = load(t);
  const classes = ['A1', 'B2', 'A1'].map((room) => klass('A', 'SUN', '09:00', '10:15', { room }));
  classes[2].section = 'M2';
  assert.equal(words(PlanWeek.when(classes.slice(0, 2), 'en')), 'Sun 09:00–10:15');
  PlanWeek.render(host, classes.slice(0, 2), { language: 'en' });
  assert.deepEqual([...host.querySelectorAll('.wk-b')].map((box) => [box.querySelector('.wk-rm').textContent, box.dataset.clash]), [['A1 / B2', undefined]]);
  assert.equal(host.querySelector('.wk-df').textContent, 'ends 10:15');
  // Two sections at one hour are two classes, and so are two courses of one code.
  for (const other of [classes[2], { ...classes[0], name: 'ANOTHER' }]) {
    PlanWeek.render(host, [classes[0], other], { language: 'en' });
    assert.deepEqual([...host.querySelectorAll('.wk-b')].map((box) => box.dataset.clash), ['true', 'true']);
  }
  // A room is said once, and what is held online is not held in it.
  PlanWeek.render(host, [classes[0], classes[1], classes[0], { ...classes[0], online: true }], { language: 'en' });
  assert.deepEqual([...host.querySelectorAll('.wk-b')].map((box) => [box.querySelector('.wk-rm')?.textContent, box.classList.contains('wk-b--on')]), [['A1 / B2', false], [undefined, true]]);
});

test('a class stands in its day, from its start to its end, five minutes a row', (t) => {
  const { PlanWeek, host } = load(t);
  const week = PlanWeek.render(host, [klass('A', 'TUE', '08:40', '10:20')], { language: 'en' });
  const box = host.querySelector('.wk-b');
  assert.equal(box.style.gridColumn, '4');
  assert.equal(box.style.gridRow, '10 / 30');
  assert.equal(week.style.getPropertyValue('--wk-rows'), '84', '08:00 to 15:00');
});

test('the week opens at the hour of its first class, and closes later or gains a day only when a class needs it', (t) => {
  const { PlanWeek, host } = load(t);
  const heads = () => [...host.querySelectorAll('.wk-dh')].map((node) => node.textContent);
  const hours = () => [...host.querySelectorAll('.wk-tm')].map((node) => node.textContent);
  PlanWeek.render(host, [klass('A', 'SUN', '09:00', '10:00')], { language: 'en' });
  assert.deepEqual(heads(), ['Sun', 'Mon', 'Tue', 'Wed', 'Thu']);
  assert.deepEqual([hours()[0], hours().at(-1)], ['09:00', '14:00']);
  PlanWeek.render(host, [klass('A', 'SUN', '11:50', '12:40')], { language: 'en' });
  assert.equal(hours()[0], '11:00', 'the hour it is in, whole');
  assert.equal(host.querySelector('.wk-b').style.gridRow, '12 / 22');
  PlanWeek.render(host, [klass('A', 'SAT', '07:30', '08:20'), klass('B', 'SUN', '15:10', '16:50')], { language: 'en' });
  assert.deepEqual(heads(), ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Sat']);
  assert.deepEqual([hours()[0], hours().at(-1)], ['07:00', '16:00']);
});

test('weeks that are compared open together, at the earliest class on campus of them all', (t) => {
  const { PlanWeek, host } = load(t);
  const early = [klass('A', 'MON', '09:30', '10:20')];
  const late = [klass('B', 'SUN', '13:00', '14:15'), klass('C', 'MON', '07:00', '07:50', { online: true })];
  assert.equal(PlanWeek.opens([...late, ...early]), 9 * 60 + 30);
  assert.equal(PlanWeek.opens(late.slice(1)), null, 'nothing on campus');
  const opened = (classes, opens) => {
    const week = PlanWeek.render(host, classes, { language: 'en', opens });
    return [host.querySelector('.wk-tm').textContent, week.style.getPropertyValue('--wk-rows')];
  };
  assert.deepEqual(opened(late, PlanWeek.opens([...late, ...early])), ['09:00', '72']);
  assert.deepEqual(opened(late, PlanWeek.opens(late)), ['13:00', '24']);
  assert.deepEqual(opened(early, 13 * 60), ['09:00', '72'], 'no class of its own is left out');
  assert.deepEqual(opened(late.slice(1), null), ['08:00', '84'], 'nothing on campus and nothing beside it');
  assert.deepEqual(opened(late.slice(1), 17 * 60), ['17:00', '12'], 'beside a week of evenings');
});

test('an online class has a row of its own and never stretches the campus day', (t) => {
  const { PlanWeek, host } = load(t);
  PlanWeek.render(host, [klass('A', 'SUN', '09:00', '10:00'), klass('B', 'MON', '19:00', '20:40', { online: true })], { language: 'en' });
  assert.equal([...host.querySelectorAll('.wk-tm')].at(-1).textContent, '14:00');
  assert.equal(host.querySelector('.wk-onl').textContent, 'Online');
  assert.ok(host.querySelector('.wk-onc .wk-b--on[data-code="B"]'));
  PlanWeek.render(host, [klass('A', 'SUN', '19:00', '20:40')], { language: 'en' });
  assert.equal(host.querySelector('.wk-onl'), null, 'an evening class on campus is drawn at its hour');
  assert.equal([...host.querySelectorAll('.wk-tm')].at(-1).textContent, '20:00');
});

test('an online class at the hour of another one clashes with it, though they are drawn apart', (t) => {
  const { PlanWeek, host } = load(t);
  const marked = (...classes) => {
    PlanWeek.render(host, classes, { language: 'en' });
    return [...host.querySelectorAll('.wk-b')].filter((box) => box.dataset.clash).map((box) => {
      assert.ok(box.title.endsWith('overlaps another class'), box.title);
      return box.dataset.code;
    }).sort();
  };
  const online = (code, day, start, end, more) => klass(code, day, start, end, { online: true, ...more });
  const campus = klass('A', 'SUN', '18:00', '19:15');
  assert.deepEqual(marked(campus, online('B', 'SUN', '19:00', '20:40')), ['A', 'B']);
  assert.deepEqual(marked(online('B', 'SUN', '19:00', '20:40'), online('C', 'SUN', '20:00', '21:00')), ['B', 'C']);
  assert.deepEqual(marked(campus, online('B', 'SUN', '19:15', '20:40')), [], 'one ends as the other starts');
  assert.deepEqual(marked(campus, online('B', 'MON', '18:00', '19:00')), [], 'another day');
  assert.deepEqual(marked(campus, online('A', 'SUN', '18:00', '19:00')), [], 'one course');
  assert.deepEqual(marked(campus, online('B', 'SUN', '18:00', '19:00', { kind: 'alt' })), [], 'a section it could have is no class');
});

test('under each day: when its last class ends, or that there is none', (t) => {
  const { PlanWeek, host } = load(t);
  const classes = [klass('A', 'SUN', '09:00', '12:00'), klass('B', 'SUN', '10:00', '11:00'), klass('C', 'MON', '19:00', '20:40', { online: true })];
  PlanWeek.render(host, classes, { language: 'en' });
  const feet = () => [...host.querySelectorAll('.wk-df')].map((node) => node.textContent);
  assert.deepEqual(feet(), ['ends 12:00', 'Online only', 'Free', 'Free', 'Free']);
  PlanWeek.render(host, classes, { language: 'en', size: 'mini' });
  assert.deepEqual(feet(), [], 'a small week has no such line');
});

test('the name of the course is in its class, in its own direction, where the page gives one', (t) => {
  const { PlanWeek, host } = load(t);
  PlanWeek.render(host, [klass('A', 'SUN', '09:00', '10:15'), klass('B', 'MON', '09:00', '10:15', { name: '' })], { language: 'ar' });
  const name = host.querySelector('[data-code="A"] .wk-nm');
  assert.deepEqual([name.tagName, name.textContent], ['BDI', 'A NAME']);
  assert.equal(host.querySelector('[data-code="B"] .wk-nm'), null);
});

test('an Arabic name says so, for the higher line its letters want, on an English page too', (t) => {
  const { PlanWeek, host } = load(t);
  PlanWeek.render(host, [klass('A', 'SUN', '09:00', '10:15', { name: 'تعلم الآلة' }), klass('B', 'MON', '09:00', '10:15')], { language: 'en' });
  assert.deepEqual([...host.querySelectorAll('.wk-nm')].map((node) => node.lang), ['ar', '']);
});

test('the type size of the codes is made for the longest code of the week', (t) => {
  const { PlanWeek, host } = load(t);
  const letters = (...codes) => PlanWeek.render(host, codes.map((code) => klass(code, 'SUN', '09:00', '10:15')), { language: 'en' }).style.getPropertyValue('--wk-n');
  assert.deepEqual([letters('CS301', 'MATH204'), letters('AI331'), letters('A')], ['7', '5', '5']);
});

test('what a timetable does to a course is a sign, and words for a screen reader, not only a colour', (t) => {
  const { PlanWeek, host } = load(t);
  PlanWeek.render(host, [klass('A', 'SUN', '09:00', '10:15', { kind: 'new' }), klass('B', 'MON', '09:00', '10:15', { kind: 'chg' }), klass('C', 'TUE', '09:00', '10:15')], { language: 'en' });
  const box = (code) => host.querySelector(`.wk-b[data-code="${code}"]`);
  const signs = ['A', 'B', 'C'].map((code) => box(code).querySelector('.wk-b1 > svg').innerHTML);
  assert.equal(new Set(signs).size, 3, 'each its own sign');
  assert.deepEqual(['A', 'B', 'C'].map((code) => box(code).title.split(', ').at(-1)), ['new', 'another section', 'registered']);
});

const MARKS = { new: 'added', chg: 'changed here', own: 'as it was', alt: 'another section' };

test('the key says what each mark means, with the marks the week has', (t) => {
  const { PlanWeek, host } = load(t);
  const classes = [klass('B', 'MON', '09:00', '10:15'), klass('A', 'SUN', '09:00', '10:15', { kind: 'new' }), klass('A', 'TUE', '09:00', '10:15', { kind: 'alt' })];
  host.append(...PlanWeek.key(MARKS, 'en', classes));
  const entries = [...host.children];
  assert.deepEqual(entries.map((node) => node.textContent), ['added', 'as it was', 'another section'], 'in the order of the words, without the one no class has');
  assert.deepEqual(entries.map((node) => [...node.children].map((child) => child.getAttribute('class') || child.tagName)), [['svg'], ['svg'], ['wk-dash']]);
  assert.equal(PlanWeek.key(MARKS, 'en', [klass('C', 'SUN', '09:00', '10:15', { kind: undefined })]).length, 0);
  PlanWeek.render(host, classes, { language: 'en' });
  const [added, own] = PlanWeek.key(MARKS, 'en', classes);
  const drawn = (node) => node.querySelector('path').getAttribute('d');
  assert.deepEqual([added, own].map(drawn), ['A', 'B'].map((code) => drawn(host.querySelector(`[data-code="${code}"]`))), 'the same signs as in the week');
});

test('a course that could change and did not has its own sign, and one of which nothing is to be said has none', (t) => {
  const { PlanWeek, host } = load(t);
  PlanWeek.render(host, [klass('A', 'SUN', '09:00', '10:15', { kind: 'same' }), klass('B', 'MON', '09:00', '10:15', { kind: undefined })], { language: 'en' });
  const box = (code) => host.querySelector(`[data-code="${code}"]`);
  assert.equal(box('A').querySelectorAll('svg').length, 1);
  assert.equal(box('B').querySelectorAll('svg').length, 0);
  assert.equal(box('B').dataset.kind, undefined);
  assert.equal(box('A').title, 'Sunday 09:00–10:15: A A NAME, section M1, registered section');
  assert.equal(box('B').title, 'Monday 09:00–10:15: B B NAME, section M1');
});

test('the colour of a course is the same in the week and beside its name', (t) => {
  const { PlanWeek, host } = load(t);
  PlanWeek.render(host, [klass('A', 'SUN', '09:00', '10:15', { hue: 7 }), klass('B', 'MON', '09:00', '10:15', { hue: null })], { language: 'en' });
  assert.equal(host.querySelector('[data-code="A"]').dataset.hue, PlanWeek.swatch(7).dataset.hue);
  assert.equal(host.querySelector('[data-code="B"]').dataset.hue, undefined);
  assert.equal(PlanWeek.swatch(null).dataset.hue, undefined);
  assert.equal(PlanWeek.swatch(7).getAttribute('aria-hidden'), 'true');
});

test('the room is shown where the page gives it, and an online class has none', (t) => {
  const { PlanWeek, host } = load(t);
  PlanWeek.render(host, [klass('A', 'SUN', '09:00', '10:15', { room: 'B12' }), klass('B', 'MON', '19:00', '20:40', { online: true, room: 'Blackboard' }), klass('C', 'TUE', '09:00', '10:15')], { language: 'en' });
  const box = (code) => host.querySelector(`[data-code="${code}"]`);
  assert.equal(box('A').querySelector('.wk-rm').textContent, 'B12');
  assert.match(box('A').title, /, room B12, /);
  for (const code of ['B', 'C']) {
    assert.equal(box(code).querySelector('.wk-rm'), null, code);
    assert.doesNotMatch(box(code).title, /room|Blackboard/, code);
  }
});

test('two courses of one code are told apart by their key', (t) => {
  const { PlanWeek, host } = load(t);
  PlanWeek.render(host, [klass('CS111', 'SUN', '09:00', '10:15', { key: 'CS111::ONE' }), klass('CS111', 'MON', '09:00', '10:15')], { language: 'en' });
  assert.deepEqual([...host.querySelectorAll('.wk-b')].map((node) => node.dataset.code), ['CS111::ONE', 'CS111']);
  assert.deepEqual([...host.querySelectorAll('.wk-cd')].map((node) => node.textContent), ['CS111', 'CS111']);
});

test('a section the course could have is drawn dashed and is no class: not counted, not said, no clash', (t) => {
  const { PlanWeek, host } = load(t);
  const could = klass('A', 'MON', '15:10', '16:50', { kind: 'alt', section: 'M2' });
  const beside = klass('A', 'SUN', '09:30', '10:45', { kind: 'alt', section: 'M2' });
  PlanWeek.render(host, [klass('A', 'SUN', '09:00', '10:15', { kind: 'new' }), beside, could, { ...beside, section: 'M3', start: '10:00', end: '11:15' }], { language: 'en' });
  const boxes = [...host.querySelectorAll('.wk-b')];
  assert.deepEqual(boxes.map((node) => [node.dataset.kind, node.querySelector('.wk-b2').textContent]), [['alt', 'M2'], ['alt', 'M3'], ['new', 'M1'], ['alt', 'M2']], 'behind the classes of its day');
  assert.deepEqual(boxes.map((node) => [node.style.getPropertyValue('--wk-lanes'), node.dataset.clash]), [['2', undefined], ['2', undefined], ['', undefined], ['', undefined]], 'lanes of its own');
  assert.equal([...host.querySelectorAll('.wk-tm')].at(-1).textContent, '16:00', 'the hours reach to its end');
  assert.deepEqual([...host.querySelectorAll('.wk-df')].map((node) => node.textContent).slice(0, 2), ['ends 10:15', 'Free']);
  assert.equal(host.querySelectorAll('.sr-only li').length, 1);
  assert.equal(host.querySelectorAll('.wk-b[data-kind="alt"] svg').length, 0, 'no sign: its edge says it');
});

test('a dashed one is drawn where no class stands in front of it, and says its whole time there', (t) => {
  const { PlanWeek, host } = load(t);
  const rows = (...times) => {
    const [could, ...held] = times.map(([start, end], i) => klass(i ? 'B' : 'A', 'SUN', start, end, i ? {} : { kind: 'alt' }));
    PlanWeek.render(host, [klass('C', 'SUN', '08:00', '08:50'), klass('D', 'MON', '09:00', '12:00'), could, ...held], { language: 'en' });
    const box = host.querySelector('[data-kind="alt"]');
    assert.equal(box.querySelector('.wk-b3').textContent, `${could.start}–${could.end}`);
    return box.style.gridRow;
  };
  const from = (hour, minute) => 2 + ((hour - 8) * 60 + minute) / 5;
  const drawn = (...at) => `${from(...at.slice(0, 2))} / ${from(...at.slice(2))}`;
  assert.equal(rows(['09:00', '10:40']), drawn(9, 0, 10, 40), 'alone it has all its time');
  assert.equal(rows(['09:00', '10:40'], ['10:40', '11:30']), drawn(9, 0, 10, 40), 'a class right after it covers nothing');
  assert.equal(rows(['09:00', '10:40'], ['08:50', '09:30']), drawn(9, 30, 10, 40), 'its beginning is covered');
  assert.equal(rows(['09:00', '10:40'], ['10:00', '11:30']), drawn(9, 0, 10, 0), 'its end is covered');
  assert.equal(rows(['09:00', '10:40'], ['09:10', '09:50']), drawn(9, 50, 10, 40), 'of two parts the longer one');
  assert.equal(rows(['09:00', '10:40'], ['08:50', '09:30'], ['10:20', '11:10']), drawn(9, 30, 10, 20), 'between two classes');
  const behind = () => host.querySelector('[data-kind="alt"]').dataset.behind;
  assert.equal(behind(), undefined);
  assert.equal(rows(['09:00', '10:40'], ['09:00', '10:40']), drawn(9, 0, 10, 40), 'behind a class altogether it stays where it is');
  assert.equal(behind(), 'true', 'and no letter of it looks out between two classes');
  rows(['09:00', '10:40'], ['08:50', '09:30'], ['09:30', '10:40']);
  assert.equal(behind(), 'true');
});

test('where a class can be pressed it is a button that says what it does and when the class is', (t) => {
  const { PlanWeek, host } = load(t);
  const classes = [klass('A', 'SUN', '09:00', '10:15', { kind: 'new', key: 'A::1' }), klass('B', 'MON', '09:00', '10:15'), klass('A', 'TUE', '09:00', '10:15', { kind: 'alt', section: 'M2' })];
  const asked = [];
  const press = (item) => {
    asked.push(item.code + item.kind);
    return item.kind === 'new' ? { label: 'A A NAME, details', 'data-act': 'open', 'aria-expanded': false } : null;
  };
  const week = PlanWeek.render(host, classes, { language: 'en', press });
  const [one, other, dashed] = host.querySelectorAll('.wk-b');
  assert.equal(one.tagName, 'BUTTON');
  assert.equal(one.type, 'button');
  assert.deepEqual([one.dataset.act, one.dataset.code, one.getAttribute('aria-expanded')], ['open', 'A::1', 'false']);
  assert.equal(one.getAttribute('aria-label'), 'A A NAME, details. Sunday 09:00–10:15: A, section M1, new');
  assert.deepEqual([other.tagName, other.getAttribute('role'), other.getAttribute('aria-label')], ['DIV', 'img', 'Monday 09:00–10:15: B B NAME, section M1, registered']);
  assert.deepEqual([dashed.tagName, dashed.getAttribute('aria-hidden')], ['DIV', 'true']);
  assert.deepEqual(asked, ['Anew', 'Bown'], 'a dashed one is never pressed');
  // The boxes are then what a screen reader reads: the week is not hidden and there is no list beside it.
  assert.deepEqual([week.getAttribute('role'), week.getAttribute('aria-label'), week.getAttribute('aria-hidden')], ['group', 'Classes by day', null]);
  assert.equal(host.querySelector('.sr-only'), null);
  assert.equal(host.querySelector('.wk-paper').getAttribute('aria-hidden'), 'true', 'the lines and the hours are for the eye');
});

test('the frame is the host, or the one of the page that the host stands in with its key', (t) => {
  const { PlanWeek, host } = load(t, '<div id="host"></div><section class="wk"><div class="wk-lg"></div><div id="inner"></div></section>');
  PlanWeek.render(host, [klass('A', 'SUN', '09:00', '10:15')], { language: 'en' });
  assert.ok(host.classList.contains('wk'));
  const inner = host.ownerDocument.getElementById('inner');
  PlanWeek.render(inner, [klass('A', 'SUN', '09:00', '10:15')], { language: 'en' });
  assert.equal(inner.className, '');
});

test('a screen reader gets the classes as a list, in the order of the week, and not the drawing', (t) => {
  const { PlanWeek, host } = load(t);
  PlanWeek.render(host, [klass('B', 'MON', '19:00', '20:40', { online: true, kind: 'new' }), klass('A', 'SUN', '09:00', '10:15')], { language: 'en', own: 'as registered now' });
  assert.equal(host.querySelector('.wk-grid').getAttribute('aria-hidden'), 'true');
  assert.deepEqual([...host.querySelectorAll('.sr-only li')].map((node) => node.textContent), [
    'Sunday 09:00–10:15: A A NAME, section M1, as registered now',
    'Monday 19:00–20:40: B B NAME, section M1, Online, new',
  ]);
});

test('drawing again replaces the week', (t) => {
  const { PlanWeek, host } = load(t);
  PlanWeek.render(host, [klass('A', 'SUN', '09:00', '10:15')], { language: 'en' });
  PlanWeek.render(host, [klass('B', 'SUN', '09:00', '10:15')], { language: 'en' });
  assert.equal(host.querySelectorAll('.wk-grid').length, 1);
  assert.deepEqual([...host.querySelectorAll('.wk-b')].map((node) => node.dataset.code), ['B']);
});

test('a name with markup in it is text', (t) => {
  const { PlanWeek, host } = load(t);
  PlanWeek.render(host, [klass('A', 'SUN', '09:00', '10:15', { name: '<img src=x>', section: '<b>M1</b>' })], { language: 'en' });
  assert.equal(host.querySelector('img, .wk-b2 b'), null);
  assert.equal(host.querySelector('.wk-b2').textContent, '<b>M1</b>');
});

const placed = (key, classes, more = '') => `<div data-week="${key}"${more} hidden></div><ul id="${key}Lines"><li>as lines</li></ul>
  <script id="${key}" type="application/json">${JSON.stringify(classes)}</script>`;

test('the weeks the server put in a page are drawn in place of their lines', (t) => {
  const { host, errors } = load(t, `<div id="host">${placed('one', [klass('A', 'SUN', '09:00', '10:15')])}${placed('two', [klass('B', 'MON', '09:00', '10:15')], ' data-size="mini"')}</div>`, 'ar');
  const [one, two] = host.querySelectorAll('[data-week]');
  for (const [week, code] of [[one, 'A'], [two, 'B']]) {
    assert.equal(week.hidden, false);
    assert.equal(week.querySelector('.wk-b').dataset.code, code);
    assert.equal(host.querySelector(`#${week.dataset.week}Lines`).hidden, true);
  }
  assert.deepEqual([one, two].map((week) => Boolean(week.querySelector('.wk-grid--mini'))), [false, true]);
  assert.equal(one.querySelector('.wk-dh').textContent, 'الأحد', "in the page's language");
  assert.deepEqual(errors, []);
});

test("a server's week has its key drawn with it, once, and says a kept class in the key's words", (t) => {
  const classes = [klass('A', 'SUN', '09:00', '10:15', { kind: 'new' }), klass('B', 'MON', '09:00', '10:15')];
  const framed = `<div class="wk"><div class="wk-lg" data-marks='${JSON.stringify(MARKS)}'><h3>The week</h3></div>${placed('one', classes)}</div>`;
  const { PlanWeek, host, errors } = load(t, `<div id="host">${framed}${placed('two', classes)}</div>`);
  const look = () => {
    assert.deepEqual([...host.querySelector('.wk-lg').children].map((node) => node.textContent), ['The week', 'added', 'as it was']);
    assert.match(host.querySelector('[data-week="one"] .sr-only').textContent, /B B NAME, section M1, as it was$/);
    assert.match(host.querySelector('[data-week="two"] .sr-only').textContent, /B B NAME, section M1, registered$/, 'one without a key');
  };
  look();
  PlanWeek.draw(host);
  look();
  assert.deepEqual(errors, []);
});

test("a server's week opens where the page says the weeks beside it do", (t) => {
  const classes = [klass('A', 'SUN', '13:00', '14:15')];
  const { host } = load(t, `<div id="host">${placed('one', classes, ' data-opens="550"')}${placed('two', classes)}</div>`);
  assert.deepEqual([...host.querySelectorAll('[data-week]')].map((week) => week.querySelector('.wk-tm').textContent), ['09:00', '13:00']);
});

test('a week with no class to draw stays its lines, and one that cannot be read keeps no other from being drawn', (t) => {
  const dom = `<div id="host">${placed('empty', [])}${placed('broken', []).replace('[]', '{not json')}
    <div data-week="missing" hidden></div>${placed('good', [klass('A', 'SUN', '09:00', '10:15')])}</div>`;
  const { host, errors } = load(t, dom);
  assert.equal(errors.length, 2, 'the two that cannot be read are told of in the console');
  for (const name of ['empty', 'broken']) {
    assert.equal(host.querySelector(`[data-week="${name}"]`).hidden, true, name);
    assert.equal(host.querySelector(`#${name}Lines`).hidden, false, name);
  }
  assert.equal(host.querySelector('[data-week="missing"]').hidden, true);
  assert.equal(host.querySelector('[data-week="good"]').hidden, false);
});

test('a part put in the page later is drawn on request, with or without lines', (t) => {
  const { PlanWeek, host } = load(t);
  host.innerHTML = placed('late', [klass('A', 'SUN', '09:00', '10:15')]).replace(/<ul.*<\/ul>/, '');
  PlanWeek.draw(host);
  assert.equal(host.querySelector('[data-week="late"]').hidden, false);
  assert.equal(host.querySelectorAll('.wk-b').length, 1);
});
