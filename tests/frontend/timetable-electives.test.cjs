'use strict';
/* "Elective courses" (static/js/timetable-electives.js): the courses each elective of a plan
 * offers in a term, with a list for the men and one for the women.
 *
 * First the real window (core/partials/timetable_electives.html) with the shared controls;
 * the page and the server are the test's, and an answer comes when the test gives it. Then
 * the two pages whole (timetable-classic-harness.cjs, split-page-harness.cjs): where the
 * window starts from, what the page sends and says. */
const assert = require('node:assert/strict');
const { test } = require('node:test');
const { JSDOM } = require('jsdom');
const { read, settle, plain, inLanguage } = require('./student-groups-harness.cjs');
const classic = require('./timetable-classic-harness.cjs');
const split = require('./split-page-harness.cjs');
const { refusal, NO_ANSWER } = require('./split-page-server.cjs');

const copy = value => JSON.parse(JSON.stringify(value));
const DIALOG = 'core/templates/core/partials/timetable_electives.html';

/* As the server sends them (core/services/elective_lists.py). AI2 is a later version of AI.
   AI and AI2 are programmes, AI1 and AI2 electives of theirs, as they are in the real plans. */
const COURSES = {
  AI411: { name: 'EXPERT SYSTEMS', asks: ['CS112', 'AI201'] }, AI463: { name: 'INFORMATION RETRIEVAL', asks: [] },
  AI487: { name: 'SELECTED TOPICS IN AI', asks: ['80(HOURS)'] }, AI499: { name: 'OLD COURSE', asks: [] },
};
const FITS = ['AI411', 'AI463', 'AI487'];
const SLOTS = [{ code: 'AI1', name: 'PROGRAM ELECTIVE I', level: 7, credit_hours: 3, fits: FITS }, { code: 'AI2', name: 'PROGRAM ELECTIVE II', level: 8, credit_hours: 3, fits: FITS }];
const list = (version, own = [], base = []) => ({ version, own, base });
const BOTH = ['M', 'F'];
const plan = (programme, lists, extra = {}) => ({
  ok: true, programmes: { AI: BOTH, AI2: BOTH, DS: BOTH }, academic_year: '1448', term: 2, programme,
  base: programme === 'AI2' ? 'AI' : '', slots: SLOTS, courses: COURSES, lists, ...extra,
});
const AI = extra => plan('AI', { M: list('m1', [['AI1', 'AI463']]), F: list('f1') }, extra);
const AI2 = extra => plan('AI2', { M: list('v1', [['AI2', 'AI411']], [['AI1', 'AI463']]), F: list('w1') }, extra);

function page(t, { arabic = false } = {}) {
  const dom = new JSDOM(`<!doctype html><html lang="${arabic ? 'ar' : 'en'}"><body><button id="origin">menu</button>${inLanguage(read(DIALOG), arabic)}</body></html>`,
    { runScripts: 'outside-only', url: 'http://tw.test/' });
  const w = dom.window, d = w.document, errors = [];
  w.addEventListener('error', event => errors.push(event.error));
  t.after(() => { w.close(); assert.deepEqual(errors, []); });
  const h = { w, d, reads: [], writes: [], said: [], hold: '' };
  for (const name of ['shared-utils', 'ux-controls', 'timetable-electives']) w.eval(read(`static/js/${name}.js`));
  const asked = known => (url, body) => new Promise(resolve => known.push({ url, body: body && copy(body), reply: async value => { resolve(copy(value)); await settle(); await settle(); } }));
  h.api = w.TimetableElectives.start({
    read: asked(h.reads), write: asked(h.writes), hold: () => h.hold, say: (words, bad) => h.said.push([plain(words), bad]),
  });
  return h;
}
const el = (h, name) => h.d.getElementById(`electives${name}`);
const text = (h, name) => plain(el(h, name).textContent);
const START = { year: '1448', term: 2, programme: 'AI', side: 'M' };
const open = (h, from = START) => h.api.open(from, () => h.d.getElementById('origin'));
/* The window with a programme read. */
const opened = async (t, { answer = AI(), from, arabic } = {}) => { const h = page(t, { arabic }); open(h, from); await h.reads.at(-1).reply({ data: answer }); return h; };
const isOpen = h => h.w.UXControls.dialog.isOpen(el(h, 'Dialog'));
const inSight = node => !node.closest('[hidden]');

const section = (h, slot) => h.d.querySelector(`[data-elective="${slot}"]`);
/* A row as it is read: its code and name, then each of its notes. */
const row = one => [`${one.querySelector('.el-code').textContent} ${one.querySelector('.el-name').textContent}`, ...[...one.querySelectorAll('.el-note > span')].map(note => plain(note.textContent))];
const courses = (h, slot) => [...section(h, slot).querySelectorAll('.el-courses > li')].map(row);
const buttons = (h, slot) => [...section(h, slot).querySelectorAll('.el-actions > button')].map(one => plain(one.textContent));
const button = (h, slot, words) => [...section(h, slot).querySelectorAll('.el-actions > button')].find(one => plain(one.textContent) === words);
const offer = (h, slot) => [...section(h, slot).querySelectorAll('.el-options > li')].filter(inSight).map(row);
const field = (h, slot) => section(h, slot).querySelector('input[type="search"]');
const add = (h, slot, code) => section(h, slot).querySelector(`[data-elective-add="${code}"]`);
const drop = (h, slot, code) => section(h, slot).querySelector(`[data-elective-drop="${code}"]`);
const type = (h, slot, value) => { field(h, slot).value = value; field(h, slot).dispatchEvent(new h.w.Event('input', { bubbles: true })); };
const press = (h, key, at = h.d.activeElement) => at.dispatchEvent(new h.w.KeyboardEvent('keydown', { key, bubbles: true, cancelable: true }));
const choose = async (h, name, value) => {
  const one = name === 'side' ? h.d.querySelector(`input[name="electivesSide"][value="${value}"]`) : el(h, 'Programme');
  if (name === 'side') one.checked = true; else one.value = value;
  one.dispatchEvent(new h.w.Event('change', { bubbles: true }));
  await settle();
};
const side = h => h.d.querySelector('input[name="electivesSide"]:checked')?.value ?? null;
const save = async h => { el(h, 'Save').focus(); el(h, 'Save').click(); await settle(); };
const alert = h => (el(h, 'Alert').hidden ? '' : text(h, 'Alert'));
const asks = h => !el(h, 'Ask').hidden;
/* Whether an element has the keyboard. Inside deepEqual two buttons are the same. */
const on = (h, node) => h.d.activeElement === node;
const outOfReach = h => [...h.d.querySelectorAll('[data-electives-work]')].map(one => one.inert);
const sent = h => h.writes.map(({ body }) => [body.programme, body.section, body.seen, ...body.mappings.map(one => `${one.placeholder_code} ${one.course_code}`).sort()]);

test('each elective of the plan is shown with the courses it offers to the chosen side, and what each of them needs', async t => {
  const h = page(t);
  assert.equal(open(h), true);
  assert.equal(h.reads[0].url, '/ops/electives/mapping/?academic_year=1448&term=2&programme=AI');
  assert.equal(text(h, 'Title'), 'Elective courses · 1448, term 2');
  assert.deepEqual([text(h, 'State'), text(h, 'Board'), el(h, 'Programme').value, on(h, el(h, 'Programme'))], ['Reading the electives…', '', 'AI', true]);

  await h.reads[0].reply({ data: AI() });
  assert.deepEqual([...el(h, 'Programme').options].map(one => one.value), ['AI', 'AI2', 'DS']);
  assert.deepEqual([el(h, 'Programme').value, side(h), text(h, 'State')], ['AI', 'M', '']);
  assert.deepEqual([...h.d.querySelectorAll('.el-head')].map(one => plain(one.textContent)), ['AI1 Program Elective I Level 73 credit hours', 'AI2 Program Elective II Level 83 credit hours']);
  assert.deepEqual(courses(h, 'AI1'), [['AI463 Information Retrieval']]);
  assert.deepEqual([courses(h, 'AI2'), plain(section(h, 'AI2').querySelector('.el-none').textContent)], [[], 'No course chosen']);
  assert.deepEqual([buttons(h, 'AI1'), buttons(h, 'AI2')], [['Add a course'], ['Add a course']]);
  assert.deepEqual([el(h, 'Save').disabled, text(h, 'Note')], [true, '']);

  button(h, 'AI2', 'Add a course').click();
  assert.deepEqual(offer(h, 'AI2'), [['AI411 Expert Systems', 'Needs CS112, AI201'], ['AI463 Information Retrieval', 'Already in AI1'], ['AI487 Selected Topics in AI', 'Needs 80 credit hours']]);
});

test('a course is added from a list that stays open, found by its code or its name', async t => {
  const h = await opened(t);
  button(h, 'AI1', 'Add a course').click();
  const close = button(h, 'AI1', 'Close the list');
  assert.deepEqual([close.getAttribute('aria-expanded'), h.d.getElementById(close.getAttribute('aria-controls')).hidden, on(h, field(h, 'AI1'))], ['true', false, true]);
  assert.deepEqual(offer(h, 'AI1').map(([name]) => name), ['AI411 Expert Systems', 'AI487 Selected Topics in AI'], 'not the one it has');

  type(h, 'AI1', 'topics ai4');
  assert.deepEqual(offer(h, 'AI1').map(([name]) => name), ['AI487 Selected Topics in AI'], 'every word typed, in any order');
  type(h, 'AI1', 'zzz');
  assert.deepEqual([offer(h, 'AI1'), plain(section(h, 'AI1').querySelector('[data-part="no-match"]').textContent)], [[], 'No course matches.']);
  press(h, 'Enter');
  assert.deepEqual(courses(h, 'AI1').length, 1, 'nothing is left to add');
  type(h, 'AI1', 'ai4');
  press(h, 'Enter');
  assert.deepEqual(courses(h, 'AI1').length, 1, 'two are left: neither is meant');
  type(h, 'AI1', '٤٨٧');
  press(h, 'Enter');
  assert.deepEqual(courses(h, 'AI1').map(([name]) => name), ['AI463 Information Retrieval', 'AI487 Selected Topics in AI']);
  assert.deepEqual([field(h, 'AI1').value, on(h, field(h, 'AI1')), text(h, 'Status')], ['', true, 'Added to AI1: AI487']);

  add(h, 'AI1', 'AI411').focus();
  add(h, 'AI1', 'AI411').click();
  assert.deepEqual([offer(h, 'AI1'), plain(section(h, 'AI1').querySelector('[data-part="no-match"]').textContent)], [[], 'No other course of the electives catalogue fits.']);
  assert.ok(on(h, field(h, 'AI1')), 'the keyboard stays in the list');
  drop(h, 'AI1', 'AI463').click();
  drop(h, 'AI1', 'AI411').click();
  assert.deepEqual([...section(h, 'AI1').querySelector('.el-options').childNodes].map(one => one.nodeName), ['LI', 'LI'], 'rows, and nothing between them');
  add(h, 'AI1', 'AI463').click();
  add(h, 'AI1', 'AI411').click();
  assert.deepEqual([text(h, 'Note'), el(h, 'Save').disabled], ['Not saved yet: AI (M)', false]);

  await save(h);
  assert.equal(h.writes[0].url, '/ops/electives/mapping/set/');
  assert.deepEqual(h.writes[0].body, { academic_year: '1448', term: 2, programme: 'AI', section: 'M', seen: 'm1',
    mappings: [{ placeholder_code: 'AI1', course_code: 'AI487' }, { placeholder_code: 'AI1', course_code: 'AI463' }, { placeholder_code: 'AI1', course_code: 'AI411' }] });
  assert.deepEqual([text(h, 'Note'), el(h, 'Save').disabled, el(h, 'Save').getAttribute('aria-disabled'), on(h, el(h, 'Save'))], ['Saving…', false, 'true', true]);
  assert.deepEqual(outOfReach(h), [true, true]);
  await save(h);
  assert.equal(h.writes.length, 1, 'pressed again while it saves');
  await h.writes[0].reply({ data: { ok: true, version: 'm2' } });
  assert.deepEqual([isOpen(h), h.said, on(h, h.d.getElementById('origin'))], [false, [['Electives saved: AI (M)', false]], true]);
});

test('the keyboard goes on where a course was added or taken away', async t => {
  const h = await opened(t, { answer: AI({ lists: { M: list('m1', [['AI1', 'AI411'], ['AI1', 'AI463'], ['AI1', 'AI487']]), F: list('f1') } }) });
  const remove = code => { drop(h, 'AI1', code).focus(); drop(h, 'AI1', code).click(); };
  assert.equal(drop(h, 'AI1', 'AI411').getAttribute('aria-label'), 'Remove AI411');
  remove('AI411');
  assert.deepEqual([on(h, drop(h, 'AI1', 'AI463')), text(h, 'Status')], [true, 'Removed from AI1: AI411'], 'the next one');
  remove('AI487');
  assert.ok(on(h, drop(h, 'AI1', 'AI463')), 'the last one is gone: the one before it');
  remove('AI463');
  assert.ok(on(h, button(h, 'AI1', 'Add a course')), 'none is left');

  h.d.activeElement.click();
  add(h, 'AI1', 'AI411').click();
  assert.ok(on(h, add(h, 'AI1', 'AI463')), 'the next one');
  add(h, 'AI1', 'AI487').click();
  assert.ok(on(h, add(h, 'AI1', 'AI463')), 'the last one is gone: the one before it');
  button(h, 'AI1', 'Close the list').click();
  assert.deepEqual([on(h, button(h, 'AI1', 'Add a course')), offer(h, 'AI1')], [true, []]);

  button(h, 'AI1', 'Add a course').click();
  button(h, 'AI2', 'Add a course').click();
  assert.deepEqual([buttons(h, 'AI1'), buttons(h, 'AI2'), on(h, field(h, 'AI2'))], [['Add a course'], ['Close the list'], true], 'one list at a time');
  drop(h, 'AI1', 'AI411').click();
  assert.deepEqual(offer(h, 'AI2')[0], ['AI411 Expert Systems', 'Needs CS112, AI201'], 'the open list hears of a change in another elective');
});

test('men and women have lists of their own, and a side without a course can take those of the other', async t => {
  const h = await opened(t);
  await choose(h, 'side', 'F');
  assert.deepEqual([courses(h, 'AI1'), buttons(h, 'AI1'), buttons(h, 'AI2')], [[], ['Add a course', 'Copy from men'], ['Add a course']], 'nothing to copy for AI2');
  button(h, 'AI1', 'Copy from men').click();
  assert.deepEqual([courses(h, 'AI1'), buttons(h, 'AI1'), on(h, button(h, 'AI1', 'Add a course'))], [[['AI463 Information Retrieval']], ['Add a course'], true]);
  button(h, 'AI2', 'Add a course').click();
  add(h, 'AI2', 'AI411').click();
  await choose(h, 'side', 'M');
  assert.deepEqual([courses(h, 'AI1').length, buttons(h, 'AI2')], [1, ['Add a course', 'Copy from women']], 'of what is being changed too');
  drop(h, 'AI1', 'AI463').click();
  assert.equal(text(h, 'Note'), 'Not saved yet: AI (F), AI (M)');

  await save(h);
  assert.equal(h.writes.length, 1, 'one list after the other');
  await h.writes[0].reply({ data: { ok: true, version: 'f2' } });
  await h.writes[1].reply({ data: { ok: true, version: 'm2' } });
  assert.deepEqual(sent(h), [['AI', 'F', 'f1', 'AI1 AI463', 'AI2 AI411'], ['AI', 'M', 'm1']]);
  assert.deepEqual([isOpen(h), h.said], [false, [['Electives saved: AI (F), AI (M)', false]]]);
});

test('a later version of a plan shows the courses it has from the first one, which are changed there', async t => {
  const h = await opened(t, { answer: AI2(), from: { ...START, programme: 'AI2' } });
  assert.deepEqual([courses(h, 'AI1'), drop(h, 'AI1', 'AI463')], [[['AI463 Information Retrieval', 'From the list of AI']], null]);
  assert.deepEqual([courses(h, 'AI2'), Boolean(drop(h, 'AI2', 'AI411'))], [[['AI411 Expert Systems', 'Needs CS112, AI201']], true]);

  await choose(h, 'programme', 'AI');
  await h.reads[1].reply({ data: AI() });
  drop(h, 'AI1', 'AI463').click();
  button(h, 'AI2', 'Add a course').click();
  add(h, 'AI2', 'AI487').click();
  await choose(h, 'programme', 'AI2');
  assert.equal(h.reads.length, 2, 'it is known already');
  assert.deepEqual([courses(h, 'AI1'), courses(h, 'AI2').map(one => one.at(-1))], [[], ['Needs CS112, AI201', 'From the list of AI']], 'as the list of AI will be');

  await save(h);
  await h.writes[0].reply({ data: { ok: true, version: 'm2' } });
  assert.deepEqual(sent(h), [['AI', 'M', 'm1', 'AI2 AI487']], 'the list of AI2 is as it was');
});

test('the list of the first version is drawn on after it was saved beside one that was refused', async t => {
  const h = await opened(t, { answer: AI2(), from: { ...START, programme: 'AI2' } });
  drop(h, 'AI2', 'AI411').click();
  await choose(h, 'programme', 'AI');
  await h.reads[1].reply({ data: AI() });
  drop(h, 'AI1', 'AI463').click();
  await save(h);
  await h.writes[0].reply({ data: { ok: true, version: 'm2' } });
  await h.writes[1].reply({ code: 'FAILED', message: 'The server answered with error 500. Try again.' });
  assert.deepEqual([isOpen(h), el(h, 'Programme').value, side(h)], [true, 'AI2', 'M'], 'the one that was refused is shown');
  assert.equal(alert(h), 'Electives saved: AI (M). Not saved: AI2 (M). The server answered with error 500. Try again.');
  assert.deepEqual([courses(h, 'AI1'), courses(h, 'AI2'), text(h, 'Note'), h.said], [[], [], 'Not saved yet: AI2 (M)', []]);
  assert.ok(on(h, el(h, 'Save')), 'the keyboard is where it was');
  await save(h);
  assert.deepEqual(sent(h).at(-1), ['AI2', 'M', 'v1']);
  assert.equal(alert(h), '');
  await h.writes.at(-1).reply({ code: 'FAILED', message: '' });
  await choose(h, 'programme', 'AI');
  button(h, 'AI2', 'Add a course').click();
  add(h, 'AI2', 'AI487').click();
  await save(h);
  assert.deepEqual(sent(h).at(-1), ['AI', 'M', 'm2', 'AI2 AI487'], 'changed again after it was saved');
});

test('what fits no more is pointed out, and goes with the next save', async t => {
  const lists = { M: list('m1', [['AI1', 'AI463'], ['AI1', 'AI499'], ['AI9', 'AI411']]), F: list('f1') };
  const h = await opened(t, { answer: AI({ lists }) });
  assert.deepEqual(courses(h, 'AI1'), [['AI463 Information Retrieval'], ['AI499 Old Course', 'Does not fit this elective any more. It goes when you save.']]);
  assert.equal(plain(h.d.querySelector('#electivesBoard > .el-doubt').textContent), 'Not in the plan any more. They go when you save: AI9: AI411');
  assert.deepEqual([el(h, 'Save').disabled, text(h, 'Note')], [true, ''], 'nobody has changed anything');
  button(h, 'AI2', 'Add a course').click();
  add(h, 'AI2', 'AI487').click();
  await save(h);
  assert.deepEqual(sent(h), [['AI', 'M', 'm1', 'AI1 AI463', 'AI2 AI487']]);
  await h.writes[0].reply({ data: { ok: true, version: 'm2' } });

  const other = await opened(t, { answer: AI2({ lists: { M: list('v1', [], [['AI1', 'AI499']]), F: list('w1') } }), from: { ...START, programme: 'AI2' } });
  assert.deepEqual([courses(other, 'AI1'), drop(other, 'AI1', 'AI499')], [[['AI499 Old Course', 'Does not fit this elective. It is on the list of AI.']], null]);

  const alone = await opened(t, { answer: AI({ lists: { M: list('m1', [['AI1', 'AI499']]), F: list('f1') } }) });
  await choose(alone, 'side', 'F');
  assert.deepEqual(buttons(alone, 'AI1'), ['Add a course'], 'and it is not copied');
  await choose(alone, 'side', 'M');
  drop(alone, 'AI1', 'AI499').click();
  await save(alone);
  assert.deepEqual(sent(alone), [['AI', 'M', 'm1']], 'it can be taken away by itself');
});

test('a list somebody may only view has nothing to press, and says so', async t => {
  const h = await opened(t, { answer: AI({ programmes: { AI: ['F'], DS: [] } }) });
  assert.equal(text(h, 'State'), 'You can view this list. Your roles do not include changing it.');
  assert.deepEqual([courses(h, 'AI1'), h.d.querySelectorAll('#electivesBoard button').length], [[['AI463 Information Retrieval']], 0]);
  await choose(h, 'side', 'F');
  assert.deepEqual([text(h, 'State'), buttons(h, 'AI1')], ['', ['Add a course', 'Copy from men']]);

  const without = await opened(t, { answer: AI({ programmes: { AI: ['F'] } }), from: { year: '1448', term: 2 } });
  assert.deepEqual([without.reads[0].url, el(without, 'Programme').value, side(without)], ['/ops/electives/mapping/?academic_year=1448&term=2&programme=', 'AI', 'F'], 'no timetable to start from: what this person may change');
  const nobody = await opened(t, { answer: AI({ programmes: { AI: [] } }), from: { year: '1448', term: 2, side: 'X' } });
  assert.equal(side(nobody), 'M');
});

test('a list somebody else has changed meanwhile is read again, and what was changed here stands on it', async t => {
  const h = await opened(t, { answer: AI({ lists: { M: list('m1', [['AI1', 'AI463'], ['AI1', 'AI411']]), F: list('f1') } }) });
  drop(h, 'AI1', 'AI463').click();
  button(h, 'AI2', 'Add a course').click();
  add(h, 'AI2', 'AI487').click();
  await save(h);
  await h.writes[0].reply({ code: 'LIST_CHANGED', message: 'Somebody else has changed this list meanwhile.' });
  assert.equal(h.reads[1].url, h.reads[0].url);
  assert.equal(text(h, 'Note'), 'Saving…', 'not before the new list is here');
  // The other one took AI411 away and put AI463 on the second elective.
  await h.reads[1].reply({ data: AI({ lists: { M: list('m5', [['AI1', 'AI463'], ['AI2', 'AI463']]), F: list('f1') } }) });
  assert.equal(alert(h), 'Somebody else has changed this list meanwhile: AI (M). Your changes are on the new list now. Look at it, then save.');
  assert.deepEqual([courses(h, 'AI1'), courses(h, 'AI2').map(([name]) => name)], [[], ['AI463 Information Retrieval', 'AI487 Selected Topics in AI']]);
  button(h, 'AI1', 'Add a course').click();
  add(h, 'AI1', 'AI411').click();
  assert.equal(alert(h), '', 'it has been read');
  await save(h);
  assert.deepEqual(sent(h)[1], ['AI', 'M', 'm5', 'AI1 AI411', 'AI2 AI463', 'AI2 AI487']);
  await h.writes[1].reply({ code: 'LIST_CHANGED', message: 'Somebody else has changed this list meanwhile.' });
  // This time the other one made the very same changes.
  await h.reads[2].reply({ data: AI({ lists: { M: list('m6', [['AI1', 'AI411'], ['AI2', 'AI463'], ['AI2', 'AI487']]), F: list('f1') } }) });
  assert.deepEqual([isOpen(h), h.said], [false, [['Electives saved: AI (M)', false]]], 'nothing is left to save');
});

test('a save whose answer was lost is nobody else\'s', async t => {
  const h = await opened(t);
  button(h, 'AI2', 'Add a course').click();
  add(h, 'AI2', 'AI487').click();
  await save(h);
  await h.writes[0].reply({ code: 'NETWORK', message: 'The server could not be reached.' });
  assert.deepEqual([alert(h), text(h, 'Note')], ['Not saved: AI (M). The server could not be reached.', 'Not saved yet: AI (M)']);
  await save(h);
  await h.writes[1].reply({ code: 'LIST_CHANGED', message: 'Somebody else has changed this list meanwhile.' });
  await h.reads[1].reply({ data: AI({ lists: { M: list('m2', [['AI1', 'AI463'], ['AI2', 'AI487']]), F: list('f1') } }) });
  assert.deepEqual([isOpen(h), h.said], [false, [['Electives saved: AI (M)', false]]]);
});

test('a list that was read again is the one a later version of the plan draws on, and a course gone from the catalogue keeps its name', async t => {
  const h = await opened(t, { answer: AI2(), from: { ...START, programme: 'AI2' } });
  await choose(h, 'programme', 'AI');
  await h.reads[1].reply({ data: AI() });
  await choose(h, 'side', 'F');
  button(h, 'AI2', 'Add a course').click();
  add(h, 'AI2', 'AI487').click();
  await save(h);
  await h.writes[0].reply({ code: 'INVALID_MAPPING', message: 'AI2 -> AI487: course not found in catalogue' });
  const { AI487: _gone, ...left } = COURSES;
  await h.reads[2].reply({ data: AI({ courses: left, slots: SLOTS.map(slot => ({ ...slot, fits: ['AI411', 'AI463'] })), lists: { M: list('m3', [['AI1', 'AI411']]), F: list('f1') } }) });
  assert.deepEqual(courses(h, 'AI2'), [['AI487 Selected Topics in AI', 'Needs 80 credit hours', 'Does not fit this elective any more. It goes when you save.']]);
  await choose(h, 'side', 'M');
  await choose(h, 'programme', 'AI2');
  assert.deepEqual([h.reads.length, courses(h, 'AI1')], [3, [['AI411 Expert Systems', 'Needs CS112, AI201', 'From the list of AI']]]);
});

test('a list refused for another reason keeps its changes and says why', async t => {
  const h = await opened(t);
  drop(h, 'AI1', 'AI463').click();
  for (const [answer, words, reads] of [
    [{ code: 'ACCESS_REFUSED', message: 'Your roles do not include this.' }, 'Not saved: AI (M). Your roles do not include this.', 0],
    [{ code: 'FAILED', message: '' }, 'Not saved: AI (M).', 0],
    [{ code: 'INVALID_MAPPING', message: 'AI1 -> AI463: credit mismatch' }, 'The plan or the courses have changed meanwhile: AI (M). This is the list now. Look at it, then save.', 1],
  ]) {
    const before = h.reads.length;
    await save(h);
    await h.writes.at(-1).reply(answer);
    assert.equal(h.reads.length - before, reads, answer.code);
    if (reads) await h.reads.at(-1).reply({ data: AI() });
    assert.deepEqual([alert(h), text(h, 'Note'), el(h, 'Save').disabled, isOpen(h)], [words, 'Not saved yet: AI (M)', false, true], answer.code);
    assert.deepEqual([el(h, 'Save').getAttribute('aria-disabled'), ...outOfReach(h)], ['false', false, false], 'all can be changed again');
  }
  await save(h);
  await h.writes.at(-1).reply({ code: 'LIST_CHANGED', message: 'Somebody else has changed this list meanwhile.' });
  await h.reads.at(-1).reply({ code: 'NETWORK' });
  assert.equal(alert(h), 'Not saved: AI (M). Somebody else has changed this list meanwhile.', 'the new list could not be read: nothing is said of it');
});

test('changes are not lost without a question, however the window is left', async t => {
  const h = await opened(t);
  const close = () => h.d.querySelector('#electivesDialog .ux-dialog-foot [data-dialog-close]');
  close().click();
  assert.equal(isOpen(h), false, 'nothing was changed');

  open(h);
  await h.reads[1].reply({ data: AI() });
  const last = button(h, 'AI2', 'Add a course');
  drop(h, 'AI1', 'AI463').click();
  for (const leave of [() => close().click(), () => h.d.querySelector('#electivesDialog .ux-dialog-head [data-dialog-close]').click(), () => press(h, 'Escape'),
    () => el(h, 'Dialog').dispatchEvent(new h.w.Event('cancel', { cancelable: true }))]) {
    last.focus();
    leave();
    assert.deepEqual([isOpen(h), asks(h), on(h, el(h, 'Stay'))], [true, true, true]);
    press(h, 'Escape');
    assert.deepEqual([isOpen(h), asks(h), on(h, last)], [true, false, true], 'Escape is no answer to the question: back to where it was');
  }
  press(h, 'Escape');
  el(h, 'Stay').click();
  assert.deepEqual([isOpen(h), asks(h), on(h, last)], [true, false, true]);
  press(h, 'Escape');
  button(h, 'AI2', 'Add a course').click();
  add(h, 'AI2', 'AI411').click();
  assert.equal(asks(h), false, 'who goes on has answered');
  button(h, 'AI2', 'Close the list').click();
  close().click();
  el(h, 'Leave').click();
  assert.deepEqual([isOpen(h), on(h, h.d.getElementById('origin')), h.writes], [false, true, []]);

  open(h);
  await h.reads[2].reply({ data: AI() });
  assert.deepEqual([courses(h, 'AI1').length, asks(h), text(h, 'Note')], [1, false, ''], 'what was left is not there the next time');
});

test('Escape leaves one thing at a time: the words typed, the list, the window', async t => {
  const h = await opened(t);
  button(h, 'AI1', 'Add a course').click();
  type(h, 'AI1', 'expert');
  press(h, 'Escape');
  assert.deepEqual([field(h, 'AI1').value, offer(h, 'AI1').length, on(h, field(h, 'AI1'))], ['', 2, true]);
  add(h, 'AI1', 'AI411').focus();
  press(h, 'Escape');
  assert.deepEqual([isOpen(h), on(h, button(h, 'AI1', 'Add a course'))], [true, true]);
  button(h, 'AI1', 'Add a course').click();
  el(h, 'Programme').focus();
  press(h, 'Escape');
  assert.equal(isOpen(h), false, 'the keyboard was not in the list');
});

test('a window left while its save is out says later what came of it', async t => {
  for (const [answer, said] of [
    [{ data: { ok: true, version: 'm2' } }, ['Electives saved: AI (M)', false]],
    [{ code: 'LIST_CHANGED', message: 'Somebody else has changed this list meanwhile.' }, ['Not saved: AI (M). Somebody else has changed this list meanwhile.', true]],
  ]) {
    for (const another of [false, true]) {
      const h = await opened(t);
      drop(h, 'AI1', 'AI463').click();
      await save(h);
      press(h, 'Escape');
      assert.equal(isOpen(h), false);
      if (another) open(h);
      await h.writes[0].reply(answer);
      assert.deepEqual([h.said, h.reads.length, alert(h), isOpen(h)], [[said], another ? 2 : 1, '', another]);
    }
  }
});

test('electives that could not be read are asked for again; a plan chosen meanwhile is the one shown', async t => {
  const h = page(t);
  open(h);
  await h.reads[0].reply({ code: 'NETWORK' });
  assert.equal(text(h, 'State'), 'The electives could not be read. Try again');
  const retry = h.d.querySelector('[data-electives-retry]');
  retry.focus();
  retry.click();
  assert.deepEqual([text(h, 'State'), on(h, el(h, 'Programme'))], ['Reading the electives…', true]);
  await h.reads[1].reply({ data: AI() });
  assert.equal(courses(h, 'AI1').length, 1);

  await choose(h, 'programme', 'DS');
  assert.deepEqual([text(h, 'State'), text(h, 'Board'), el(h, 'Programme').value], ['Reading the electives…', '', 'DS']);
  await choose(h, 'programme', 'AI2');
  await h.reads[2].reply({ data: plan('DS', { M: list('d1'), F: list('d2') }) });
  assert.deepEqual([text(h, 'Board'), el(h, 'Programme').value], ['', 'AI2']);
  await h.reads[3].reply({ data: AI2() });
  assert.equal(courses(h, 'AI2').length, 1);
  await choose(h, 'programme', 'DS');
  assert.deepEqual([h.reads.length, courses(h, 'AI1')], [4, []], 'its answer was kept');

  const none = page(t);
  open(none);
  await none.reads[0].reply({ code: 'BAD_PROGRAMME' });
  assert.match(text(none, 'State'), /^No programme has electives in its plan\./);
});

test('nothing is saved while the page is busy, and the page says when it is over', async t => {
  const h = await opened(t);
  h.hold = 'Wait for the current operation to finish.';
  h.api.sync();
  assert.equal(text(h, 'Note'), '', 'nothing to save yet');
  drop(h, 'AI1', 'AI463').click();
  assert.deepEqual([text(h, 'Note'), el(h, 'Save').disabled], ['Wait for the current operation to finish.', true]);
  h.hold = '';
  h.api.sync();
  assert.deepEqual([text(h, 'Note'), el(h, 'Save').disabled], ['Not saved yet: AI (M)', false]);
  h.hold = 'Wait for the current operation to finish.';
  el(h, 'Save').click();
  await settle();
  assert.deepEqual([h.writes, text(h, 'Note')], [[], 'Wait for the current operation to finish.'], 'asked once more at the press');
});

test('what the catalogue says is written as text', async t => {
  const wicked = '<img src=x onerror="window.__run=1">';
  const h = await opened(t, { answer: AI({ courses: { ...COURSES, AI463: { name: wicked, asks: [wicked] } }, slots: [{ ...SLOTS[0], name: wicked }] }) });
  button(h, 'AI1', 'Add a course').click();
  assert.deepEqual([h.d.querySelectorAll('#electivesDialog img').length, h.w.__run], [0, undefined]);
  assert.deepEqual(courses(h, 'AI1'), [[`AI463 ${wicked}`, `Needs ${wicked}`]]);
});

test('in Arabic', async t => {
  const h = await opened(t, { answer: AI2({ lists: { M: list('v1', [['AI2', 'AI487'], ['AI2', 'AI411']], [['AI1', 'AI463']]), F: list('w1') } }), from: { ...START, programme: 'AI2' }, arabic: true });
  assert.equal(text(h, 'Title'), 'المقررات الاختيارية · 1448، الفصل 2');
  assert.equal(plain(section(h, 'AI1').querySelector('.ux-meta').textContent), 'المستوى 73 ساعات معتمدة');
  assert.deepEqual([courses(h, 'AI1'), courses(h, 'AI2')], [[['AI463 Information Retrieval', 'من قائمة AI']],
    [['AI411 Expert Systems', 'يتطلب CS112، AI201'], ['AI487 Selected Topics in AI', 'يتطلب 80 ساعة معتمدة']]]);
  await choose(h, 'side', 'F');
  assert.deepEqual(buttons(h, 'AI1'), ['إضافة مقرر', 'نسخ من قائمة الطلاب']);
  button(h, 'AI1', 'نسخ من قائمة الطلاب').click();
  assert.deepEqual([text(h, 'Note'), text(h, 'Status')], ['لم يُحفظ بعد: AI2 (F)', 'أُضيف إلى AI1: AI463']);
  await save(h);
  await h.writes[0].reply({ data: { ok: true, version: 'w2' } });
  assert.deepEqual(h.said, [['حُفظت المقررات الاختيارية: AI2 (F)', false]]);
});

/* ── The pages ───────────────────────────────────────────────── */

const PAGES = {
  classic: { open: classic.open, button: '#twMapElectives', back: h => h.$('#twMoreMenu'), busy: (h, on) => { h.own('TW_ACTIVITY').owner = on ? {} : null; h.w.syncWorkspaceControls(); } },
  split: { open: split.open, button: '#twsElectives', back: h => h.$('#twsMoreMenu > summary'), busy: (h, on) => { h.own('COPY_ACTIVITY').pending = on ? {} : null; h.w.syncCopyScenarioControl(); } },
};
for (const [name, at] of Object.entries(PAGES)) {
  test(`${name}: the window starts from the open timetable, saves, and the page says so`, async t => {
    const h = await at.open('en');
    t.after(() => h.w.close());
    const reads = [];
    h.on(/\/electives\/mapping\/\?.*programme=(\w*)$/, (_h, [, programme]) => { reads.push(programme); return AI(); });
    await h.click(at.button);
    assert.deepEqual([text(h, 'Title'), el(h, 'Programme').value, side(h)], ['Elective courses · 1448, term 2', 'AI', 'M']);
    assert.deepEqual(courses(h, 'AI1').map(([course]) => course), ['AI463 Information Retrieval']);
    await h.click(drop(h, 'AI1', 'AI463'));

    at.busy(h, true);
    assert.deepEqual([text(h, 'Note'), el(h, 'Save').disabled], ['Wait for the current operation to finish.', true], 'the page is busy');
    at.busy(h, false);
    assert.deepEqual([text(h, 'Note'), el(h, 'Save').disabled], ['Not saved yet: AI (M)', false]);

    for (const [answer, words] of [
      [refusal('Your roles do not include this.', 403), /^Not saved: AI \(M\)\. Your roles do not include this\.$/],
      [{ httpError: 409, ok: false, code: 'LIST_CHANGED', error: 'Somebody else has changed this list meanwhile.' }, /^Somebody else has changed this list meanwhile: AI \(M\)\. Your changes are on the new list now\./],
      [NO_ANSWER, /^Not saved: AI \(M\)\. The server answered with error 500\. Try again\.$/],
    ]) {
      h.on(/\/electives\/mapping\/set\/$/, answer);
      h.notices.length = 0;
      await h.click('#electivesSave');
      assert.match(alert(h), words);
      assert.deepEqual(h.notices, [], 'said in the window, not behind it');
    }
    h.sent.length = 0;
    h.on(/\/electives\/mapping\/set\/$/, { ok: true, version: 'm9' });
    await h.click('#electivesSave');
    assert.deepEqual(h.sent, [['/ops/electives/mapping/set/', { academic_year: '1448', term: '2', programme: 'AI', section: 'M', seen: 'm1', mappings: [] }]]);
    assert.deepEqual([el(h, 'Dialog').open, h.notices.map(plain), on(h, at.back(h))], [false, ['Electives saved: AI (M)'], true]);
    await h.click(at.button);
    assert.deepEqual([reads, courses(h, 'AI1').length], [['AI', 'AI', 'AI'], 1], 'read each time it opens, and after another person’s change');
    await h.click('#electivesDialog [data-dialog-close]');
    assert.deepEqual(h.errors, []);
  });
}
