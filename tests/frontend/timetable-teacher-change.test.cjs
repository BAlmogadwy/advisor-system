'use strict';
/* "Change teacher" (static/js/timetable-teacher-change.js): another teacher for one
 * section of a timetable that keeps its teachers, a published one too.
 *
 * First the real window (core/partials/timetable_teacher_change.html) with the shared
 * controls; the page and the server are the test's, and an answer comes when the test
 * gives it. Then the workspace page whole (timetable-classic-harness.cjs): where its
 * button is, what it sends and what the page does after it. */
const assert = require('./page-assert.cjs');
const { test } = require('node:test');
const { JSDOM } = require('jsdom');
const { read, settle, plain, inLanguage } = require('./student-groups-harness.cjs');
const { open: openPage } = require('./timetable-classic-harness.cjs');

const copy = value => JSON.parse(JSON.stringify(value));
const DIALOG = 'core/templates/core/partials/timetable_teacher_change.html';
const teacher = (id, name, extra = {}) => ({ id, name, name_ar: '', named: false, busy: [], away: false, ...extra });
/* As the server sends them: this course's own first, each part in the order of the letters' codes. */
const PEOPLE = () => [
  teacher(5, 'أحمد علي', { named: true }), teacher(9, 'ابتسام سعد', { named: true, busy: ['CS112 M2', 'CS163 S1'] }),
  teacher(3, 'آمنة حسن'), teacher(8, 'Dr. Two', { name_ar: 'محمد فاطمة' }), teacher(4, 'إبراهيم بن محمد طه', { away: true }), teacher(6, 'بدر ناصر', { name_ar: 'بدر ناصر ' }),
];
const SECTION = { id: 10, board_id: 2, term_section_id: 110, course_code: 'CS112', section: 'S1', teacher: { id: 5, name: 'أحمد علي', status: 'pinned' } };

function page(t, { arabic = false } = {}) {
  const dom = new JSDOM(`<!doctype html><html lang="${arabic ? 'ar' : 'en'}"><body><button id="origin">class</button>${inLanguage(read(DIALOG), arabic)}</body></html>`,
    { runScripts: 'outside-only', url: 'http://tw.test/' });
  const w = dom.window, d = w.document, errors = [];
  w.addEventListener('error', event => errors.push(event.error));
  t.after(() => { w.close(); assert.deepEqual(errors, []); });
  const h = { w, d, reads: [], writes: [], saved: [], toasts: [], hold: '' };
  w.notify = { warning: text => h.toasts.push(plain(text)) };
  for (const name of ['shared-utils', 'ux-controls', 'timetable-section-teacher', 'timetable-teacher-change']) w.eval(read(`static/js/${name}.js`));
  const asked = list => (url, body) => new Promise(resolve => list.push({ url, body: body && copy(body), reply: async value => { resolve(value); await settle(); } }));
  h.api = w.TimetableTeacherChange.start({
    read: asked(h.reads), write: asked(h.writes), hold: () => h.hold,
    refusalText: code => (code === 'SCENARIO_BUSY' ? 'The page’s own words.' : ''),
    saved: change => h.saved.push({ ...copy(change), p: change.p.id }),
  });
  return h;
}
const el = (h, name) => h.d.getElementById(`teacherChange${name}`);
const text = (h, name) => plain(el(h, name).textContent);
const open = (h, p = SECTION) => h.api.open(p, () => h.d.getElementById('origin'));
const answer = (now = 5, teachers = PEOPLE(), name = '', by = null) => ({ data: { term_section_id: 110, teacher_id: now, name, chosen_by: by, teachers } });
const opened = async (t, { now = 5, teachers, name, by, arabic, p } = {}) => { const h = page(t, { arabic }); open(h, p); await h.reads.at(-1).reply(answer(now, teachers, name, by)); return h; };
const inSight = node => !node.closest('[hidden]');
const rows = h => [...h.d.querySelectorAll('#teacherChangeList .ux-choice')].filter(inSight);
const names = h => rows(h).map(row => plain(row.querySelector('.ux-choice-title').textContent));
/* Each list as the eye has it: its heading, its names. */
const lists = h => [...h.d.querySelectorAll('#teacherChangeList fieldset')].filter(inSight).map(list => [plain(list.querySelector('legend')?.textContent || ''),
  ...[...list.querySelectorAll('.ux-choice')].filter(inSight).map(row => plain(row.querySelector('.ux-choice-title').textContent))]);
const radio = (h, id) => h.d.querySelector(`input[name="teacherChoice"][value="${id}"]`);
const chosen = h => h.d.querySelector('input[name="teacherChoice"]:checked')?.value ?? null;
const choose = (h, id) => { const one = radio(h, id); one.checked = true; one.dispatchEvent(new h.w.Event('change', { bubbles: true })); };
const type = (h, value) => { el(h, 'Filter').value = value; el(h, 'Filter').dispatchEvent(new h.w.Event('input', { bubbles: true })); };
const press = (h, key) => el(h, 'Filter').dispatchEvent(new h.w.KeyboardEvent('keydown', { key, bubbles: true, cancelable: true }));
const save = async h => { el(h, 'Form').dispatchEvent(new h.w.Event('submit', { bubbles: true, cancelable: true })); await settle(); };
const isOpen = h => h.w.UXControls.dialog.isOpen(el(h, 'Dialog'));
const alert = h => (el(h, 'Alert').hidden ? '' : text(h, 'Alert'));

test('the window asks who may teach the section: its teacher now is chosen, this course’s own teachers come first, each list by name', async t => {
  const h = page(t);
  assert.equal(open(h), true);
  assert.equal(h.reads[0].url, '/ops/tw/placements/10/teachers/');
  assert.equal(plain(el(h, 'Title').textContent), 'Change teacher · CS112 S1');
  assert.deepEqual([text(h, 'Now'), text(h, 'List'), el(h, 'Save').disabled], ['Teacher now: أحمد علي', 'Reading the teachers…', true], 'whom the board shows, until the list is here');
  assert.equal(h.d.activeElement, el(h, 'Filter'));

  await h.reads[0].reply(answer(9));
  assert.equal(text(h, 'Now'), 'Teacher now: ابتسام سعد', 'the server knows better');
  // The alef of a name has a hamza or has none: it parts nobody from the others.
  assert.deepEqual(lists(h), [['', 'Teacher to be decided'], ['Teachers of this course (2)', 'ابتسام سعد', 'أحمد علي'],
    ['Other teachers (4)', 'آمنة حسن', 'إبراهيم بن محمد طه', 'بدر ناصر', 'Dr. Two']]);
  assert.deepEqual([chosen(h), el(h, 'Save').disabled], ['9', true], 'the teacher it has: nothing to save');
});

test('a section nobody teaches says so and offers only teachers; without any of this course’s own there is one list', async t => {
  const h = await opened(t, { now: null, teachers: PEOPLE().slice(2), p: { ...SECTION, teacher: { id: null, name: '', status: 'tbd' } } });
  assert.equal(text(h, 'Now'), 'No teacher now');
  assert.deepEqual(lists(h).map(([heading, first]) => [heading, first]), [['Teachers (4)', 'آمنة حسن']]);
  assert.deepEqual([chosen(h), el(h, 'Save').disabled], [null, true]);
});

test('a teacher who is not on the list is said, and can be replaced or taken away', async t => {
  const p = { ...SECTION, teacher: { id: null, name: null, status: 'no_links' }, meetings: [{ instructor: 'Dr. Visitor' }] };
  const h = await opened(t, { now: null, name: 'Dr. Visitor', p });
  assert.equal(text(h, 'Now'), 'Teacher now: Dr. Visitor');
  assert.deepEqual([chosen(h), el(h, 'Save').disabled, names(h)[0]], [null, true, 'Teacher to be decided']);
  for (const id of ['', 6]) {
    choose(h, id);
    assert.equal(el(h, 'Save').disabled, false, `row ${id}`);
  }
  choose(h, '');
  await save(h);
  assert.deepEqual(h.writes[0].body, { term_section_id: 110, teacher_id: null, seen: null });
});

test('somebody with another class at that time, or who does not teach then, is pointed out and can still be chosen', async t => {
  const h = await opened(t);
  const notes = id => [...radio(h, id).closest('label').querySelectorAll('.ux-choice-desc')].map(line => plain(line.textContent));
  const tone = id => [radio(h, id).closest('label').dataset.tone, Boolean(radio(h, id).closest('label').querySelector('.ux-tone-icon'))];
  assert.deepEqual([notes(9), tone(9)], [['Another class at this time: CS112 M2, CS163 S1'], ['warning', true]]);
  assert.deepEqual([notes(4), tone(4)], [['This time is outside their teaching times.'], ['warning', true]]);
  assert.deepEqual([notes(6), tone(6)], [[], [undefined, false]]);
  assert.deepEqual(notes(8), ['محمد فاطمة'], 'a second name that says something else');
  for (const id of [9, 4]) {
    choose(h, id);
    assert.equal(el(h, 'Save').disabled, false, `teacher ${id}`);
  }
});

test('of a course that another department teaches, those it has chosen are offered, and it is said whose choice it is', async t => {
  const by = { name: 'Computer Science', name_ar: 'علوم الحاسب' }, theirs = h => el(h, 'Theirs') && text(h, 'Theirs');
  for (const [arabic, some, none] of [[false, 'Computer Science chooses the teachers of this course.', 'Computer Science chooses the teachers of this course, and has chosen nobody yet.'],
    [true, 'يختار قسم علوم الحاسب مدرسي هذا المقرر.', 'يختار قسم علوم الحاسب مدرسي هذا المقرر، ولم يختر أحداً بعد.']]) {
    const h = await opened(t, { teachers: PEOPLE().slice(0, 2), by, arabic });
    assert.deepEqual([lists(h).map(([, ...its]) => its.length), theirs(h)], [[1, 2], some], 'nobody, or one of the two');
    // Nobody is chosen and nobody has the section: there is nothing to filter and nothing to save.
    const empty = await opened(t, { now: null, teachers: [], by, arabic });
    assert.deepEqual([names(empty), theirs(empty), el(empty, 'NoMatch').hidden, el(empty, 'Save').disabled], [[], none, true, true]);
  }
  // Whoever has the section now is there too, apart from those who are chosen.
  const other = await opened(t, { now: 3, teachers: PEOPLE().slice(0, 3), by });
  assert.deepEqual(lists(other).slice(1), [['Teachers of this course (2)', 'ابتسام سعد', 'أحمد علي'], ['Other teachers (1)', 'آمنة حسن']]);
  assert.equal(theirs(await opened(t)), null, 'everybody can be chosen: nothing to say');

  // Somebody is taken off the list while the window is open.
  const late = await opened(t, { teachers: PEOPLE().slice(0, 2), by });
  choose(late, 9);
  await save(late);
  await late.writes[0].reply({ code: 'TEACHER_NOT_NAMED' });
  assert.deepEqual([alert(late), late.reads.length], ['This teacher is not one of this course’s teachers any more.', 2]);
});

test('the filter takes every word typed, whatever its hamza or capitals, in either name', async t => {
  const h = await opened(t);
  for (const [typed, found] of [['احمد', ['أحمد علي']], ['طه محمد', ['إبراهيم بن محمد طه']], ['two', ['Dr. Two']], ['فاطمه', ['Dr. Two']], ['محمد', ['إبراهيم بن محمد طه', 'Dr. Two']]]) {
    type(h, typed);
    assert.deepEqual(names(h), found, typed);
    assert.equal(el(h, 'NoMatch').hidden, true);
  }
  assert.deepEqual(lists(h).map(([heading]) => heading), ['Other teachers (4)'], 'a list without a match is away with its heading');
  type(h, 'xyz');
  assert.deepEqual([names(h), el(h, 'NoMatch').hidden], [[], false]);
  type(h, ' ');
  assert.equal(names(h).length, 7);
});

test('a chosen teacher the filter hides is not chosen any more, so nobody unseen is saved', async t => {
  const h = await opened(t);
  choose(h, 6);
  type(h, 'بدر');
  assert.deepEqual([chosen(h), el(h, 'Save').disabled], ['6', false], 'still in sight');
  type(h, 'محمد');
  assert.deepEqual([chosen(h), el(h, 'Save').disabled], [null, true]);
  type(h, '');
  assert.deepEqual([chosen(h), el(h, 'Save').disabled], [null, true]);
  await save(h);
  assert.deepEqual(h.writes, []);
});

test('in the filter Enter takes the one teacher left and never saves; Escape clears it and the window stays', async t => {
  const h = await opened(t);
  type(h, 'محمد');
  press(h, 'Enter');
  assert.equal(chosen(h), null, 'two are left');
  type(h, 'two');
  press(h, 'Enter');
  assert.deepEqual([chosen(h), h.d.activeElement === radio(h, 8), el(h, 'Save').disabled, h.writes.length], ['8', true, false, 0]);
  press(h, 'Escape');
  assert.deepEqual([el(h, 'Filter').value, names(h).length, chosen(h), isOpen(h)], ['', 7, '8', true]);
});

test('a save sends whom the person saw and whom they chose, closes the window and tells the page', async t => {
  const h = await opened(t);
  choose(h, 6);
  await save(h);
  await save(h);
  assert.deepEqual(h.writes.map(({ url, body }) => [url, body]), [['/ops/tw/section-teacher/', { term_section_id: 110, teacher_id: 6, seen: 5 }]], 'once');
  assert.deepEqual([el(h, 'Save').disabled, text(h, 'Note')], [true, 'Saving…']);
  const data = { term_section_id: 110, teacher_id: 6, before: 5, back: 'signed', changed: true };
  await h.writes[0].reply({ data });
  assert.equal(isOpen(h), false);
  assert.deepEqual(h.saved.map(({ p, data: got, words }) => [p, got, plain(words)]), [[10, data, 'Teacher now: بدر ناصر.']]);

  open(h);
  await h.reads.at(-1).reply(answer(6));
  choose(h, '');
  await save(h);
  assert.deepEqual(h.writes[1].body, { term_section_id: 110, teacher_id: null, seen: 6 });
  await h.writes[1].reply({ data: { ...data, teacher_id: null, before: 6 } });
  assert.equal(plain(h.saved[1].words), 'No teacher now: to be decided.');

  open(h);
  await h.reads.at(-1).reply(answer(null));
  choose(h, 9);
  await save(h);
  assert.deepEqual(h.writes[2].body, { term_section_id: 110, teacher_id: 9, seen: null });
});

test('somebody else was first: the window says so and shows the teacher it has now', async t => {
  const h = await opened(t);
  choose(h, 6);
  await save(h);
  await h.writes[0].reply({ code: 'TEACHER_CHANGED' });
  assert.equal(h.reads.length, 2);
  await h.reads[1].reply(answer(8));
  assert.deepEqual([alert(h), text(h, 'Now'), chosen(h), el(h, 'Save').disabled], ['Somebody else has changed this section’s teacher. This is who it is now.', 'Teacher now: Dr. Two', '8', true]);
  choose(h, 6);
  assert.equal(alert(h), '', 'said until the next choice');
  await save(h);
  assert.deepEqual(h.writes[1].body, { term_section_id: 110, teacher_id: 6, seen: 8 });
});

test('a refused save keeps the window and the choice, and says why', async t => {
  const h = await opened(t);
  for (const [code, words] of [['TEACHER_HAS_ROLE', 'This teacher has the section already, in another role.'], ['SCENARIO_BUSY', 'The page’s own words.'], ['500', 'The teacher was not changed.']]) {
    choose(h, 6);
    await save(h);
    await h.writes.at(-1).reply({ code });
    assert.deepEqual([alert(h), chosen(h), el(h, 'Save').disabled, isOpen(h), h.saved.length, h.reads.length], [words, '6', false, true, 0, 1], code);
  }
  choose(h, 6);
  await save(h);
  await h.writes.at(-1).reply({ code: 'TEACHER_NOT_FOUND' });
  assert.deepEqual([alert(h), h.reads.length], ['This teacher is not on the list any more.', 2], 'the list is read again');
  await h.reads[1].reply(answer(5, PEOPLE().slice(0, 5)));
  assert.equal(radio(h, 6), null);
});

test('closed while a save is out: a refusal is a notice, and what was saved still reaches the page', async t => {
  const h = await opened(t);
  choose(h, 6);
  await save(h);
  h.w.UXControls.dialog.close(el(h, 'Dialog'));
  await h.writes[0].reply({ code: 'TEACHER_CHANGED' });
  assert.deepEqual([h.toasts, h.reads.length], [['Somebody else has changed this section’s teacher. This is who it is now.'], 1]);
  open(h);
  await h.reads.at(-1).reply(answer());
  choose(h, 6);
  await save(h);
  h.w.UXControls.dialog.close(el(h, 'Dialog'));
  await h.writes[1].reply({ data: { teacher_id: 6, before: 5 } });
  assert.equal(h.saved.length, 1);
});

test('while the page holds its writes nothing is saved, and the window says why', async t => {
  const h = await opened(t);
  choose(h, 6);
  h.hold = 'A planner job is running.';
  h.api.sync();
  assert.deepEqual([el(h, 'Save').disabled, text(h, 'Note')], [true, 'A planner job is running.']);
  await save(h);
  assert.deepEqual(h.writes, []);
  h.hold = '';
  h.api.sync();
  assert.deepEqual([el(h, 'Save').disabled, text(h, 'Note'), chosen(h)], [false, '', '6']);
});

test('a list that could not be read says why and is asked for again; a late one of another section changes nothing', async t => {
  const h = page(t);
  open(h);
  await h.reads[0].reply({ code: 'TEACHERS_FROM_LIST' });
  assert.match(text(h, 'List'), /^This timetable’s teachers come from the Instructors page\. Try again$/);
  h.d.querySelector('[data-teacher-change-retry]').click();
  await h.reads[1].reply({ code: 'NETWORK' });
  assert.match(text(h, 'List'), /^The teachers could not be read\. Try again$/);
  h.d.querySelector('[data-teacher-change-retry]').click();
  h.w.UXControls.dialog.close(el(h, 'Dialog'));
  open(h, { ...SECTION, id: 20, section: 'S2' });
  await h.reads[2].reply(answer(8));
  assert.equal(text(h, 'List'), 'Reading the teachers…');
  await h.reads[3].reply(answer(5));
  assert.equal(chosen(h), '5');
  // Closed before its list came, and no other window open.
  h.w.UXControls.dialog.close(el(h, 'Dialog'));
  open(h);
  h.w.UXControls.dialog.close(el(h, 'Dialog'));
  await h.reads[4].reply(answer());
  assert.equal(isOpen(h), false);
});

test('on the Arabic page every word of it is Arabic', async t => {
  const h = await opened(t, { arabic: true });
  const words = () => plain(`${text(h, 'Title')} ${text(h, 'Sub')} ${text(h, 'Now')} ${text(h, 'List')} ${alert(h)} ${text(h, 'Note')} ${el(h, 'Filter').placeholder}`).replace(/CS\d+ [MS]\d|Dr\. Two/g, '');
  assert.match(text(h, 'Title'), /^تغيير المدرس · CS112 S1$/);
  assert.doesNotMatch(words(), /[A-Za-z]/);
  const { WORDS } = h.w.TimetableTeacherChange;
  const said = Object.values(WORDS).map(one => (typeof one === 'function' ? one(2) : one));
  assert.ok(said.length > 20);
  said.forEach(one => assert.doesNotMatch(one, /[A-Za-z]/));
});

/* ── The workspace page ── */

/* The page with timetable 1 open, as the server would send it: `scenario` what is
   different about it, `own` what is about its class 10. Class 11 is of the same section. */
async function workspace(t, { scenario = {}, own = {}, arabic = false } = {}) {
  const h = await openPage(arabic ? 'ar' : 'en');
  t.after(() => { h.w.close(); assert.deepEqual(h.errors, []); });
  const section = h.w.TW.placements.find(p => p.id === 10).term_section_id;
  h.section = section;
  Object.values(h.placements).flat().forEach(p => {
    if (p.term_section_id === section) Object.assign(p, { teacher: { id: 5, name: 'Dr. One', status: 'pinned', source: 'kept' }, max_students_lock: null }, own);
  });
  h.on(/\/placements\/\d+\/teachers\/$/, () => ({ ok: true, term_section_id: section, teacher_id: own.teacher ? own.teacher.id : 5, teachers: [teacher(5, 'Dr. One'), teacher(8, 'Dr. Two')] }));
  // `back` is the server's own: here it says whom it gives back.
  h.on(/\/section-teacher\/$/, (_h, _found, body) => {
    const id = body.back ? Number(body.back.split(' ')[1]) : body.teacher_id;
    Object.values(h.placements).flat().forEach(p => { if (p.term_section_id === section) p.teacher = id ? { id, name: id === 8 ? 'Dr. Two' : 'Dr. One', status: 'pinned' } : { id: null, name: '', status: 'tbd' }; });
    return { ok: true, term_section_id: section, teacher_id: id, before: body.seen, back: `to ${body.seen}`, changed: true };
  });
  h.w.TW.scenario = { ...h.w.TW.scenario, ...scenario };
  await h.w.selectBoard(h.w.TW.boardId);
  await h.rest();
  await h.pick(10);
  h.sent.length = 0;
  h.told.length = 0;
  return h;
}
const KEPT = { teachers_kept: true };
const button = h => h.$('#twRightBody [data-tw-action="teacher"]');
const teacherField = h => [...h.d.querySelectorAll('#twRightBody .tw-sel-field')].find(row => /^(?:Teacher|المدرس)/.test(row.querySelector('dt').textContent.trim()));
const note = h => (h.$('#twSelActionNote')?.hidden === false ? plain(h.$('#twSelActionNote').textContent) : '');
const pickTeacher = async (h, id) => {
  await h.click(button(h));
  const one = h.$(`#teacherChangeList input[value="${id}"]`);
  one.checked = true;
  one.dispatchEvent(new h.w.Event('change', { bubbles: true }));
  h.$('#teacherChangeForm').dispatchEvent(new h.w.Event('submit', { bubbles: true, cancelable: true }));
  await h.rest();
};
const teacherWrites = h => h.sent.filter(([url]) => url.includes('/section-teacher/')).map(([, body]) => body);

test('the button stands beside the teacher only where the timetable keeps its teachers, never at a section of the registrar', async t => {
  const h = await workspace(t);
  assert.ok(teacherField(h));
  assert.deepEqual([button(h), teacherField(h).querySelector('.ux-info')], [null, null], 'this one follows the Instructors page');

  const kept = await workspace(t, { scenario: KEPT });
  assert.equal(plain(button(kept).textContent), 'Change…');
  assert.ok(teacherField(kept).contains(button(kept)));
  const sign = teacherField(kept).querySelector('.ux-info');
  assert.match(kept.d.getElementById(sign.getAttribute('aria-describedby')).textContent, /keeps its teachers/);

  const nobody = await workspace(t, { scenario: KEPT, own: { teacher: { id: null, name: '', status: 'tbd', reason: 'kept' } } });
  assert.deepEqual([plain(button(nobody).textContent), button(nobody).getAttribute('aria-label')], ['Choose…', 'Choose a teacher']);

  assert.equal(button(await workspace(t, { scenario: KEPT, own: { max_students_lock: 'registrar' } })), null);
});

test('in a published timetable the teacher is the one thing that still changes, and there is no Undo', async t => {
  const h = await workspace(t, { scenario: { ...KEPT, status: 'published' } });
  const disabled = kind => h.$(`#twRightBody [data-tw-action="${kind}"]`).disabled;
  assert.deepEqual([disabled('move'), disabled('time'), disabled('teacher')], [true, true, false]);
  assert.equal(note(h), 'This timetable is published: only its sections’ teachers can still change.');
  await pickTeacher(h, 8);
  assert.deepEqual(teacherWrites(h), [{ term_section_id: h.section, teacher_id: 8, seen: 5 }]);
  assert.match(teacherField(h).textContent, /Dr\. Two/, 'the board is read again');
  assert.deepEqual(h.told, [['success', 'Teacher now: \u2066Dr. Two\u2069.']]);
  assert.deepEqual([h.w.TW.undoStack.length, h.$('#twUndo').disabled], [0, true]);
});

test('in a draft Undo gives the section back exactly what it had, and Redo the new teacher', async t => {
  const h = await workspace(t, { scenario: KEPT });
  await pickTeacher(h, 8);
  await h.click('#twUndo');
  assert.match(teacherField(h).textContent, /Dr\. One/);
  await h.click('#twRedo');
  assert.match(teacherField(h).textContent, /Dr\. Two/);
  assert.deepEqual(teacherWrites(h), [{ term_section_id: h.section, teacher_id: 8, seen: 5 },
    { term_section_id: h.section, back: 'to 5', seen: 8 }, { term_section_id: h.section, teacher_id: 8, seen: 5 }]);
});

test('a section in another timetable too, a view-only timetable and a run hold the button, each with its reason', async t => {
  const shared = await workspace(t, { scenario: KEPT, own: { shared_with_other_scenario: true } });
  assert.equal(button(shared).disabled, true);
  assert.match(note(shared), /This section is also in another timetable, so its teacher cannot be changed here\./);
  const viewOnly = await workspace(t, { scenario: { ...KEPT, status: 'published', can_edit: false } });
  assert.equal(button(viewOnly).disabled, true);
  assert.match(note(viewOnly), /^You can view this timetable\. Your roles do not include changing it\./);
});

test('a run that starts holds the button, and Save in the open window too', async t => {
  const h = await workspace(t, { scenario: KEPT });
  const held = 'A planner job is running; edits wait until it ends.';
  await h.click(button(h));
  await h.click('#teacherChangeList input[value="8"]');
  assert.equal(h.$('#teacherChangeSave').disabled, false);
  h.w.TW.plannerJob = { status: 'running' };
  h.w.syncWorkspaceControls();
  assert.deepEqual([h.$('#teacherChangeSave').disabled, plain(h.$('#teacherChangeNote').textContent)], [true, held]);
  await h.leave();
  assert.deepEqual([button(h).disabled, note(h)], [true, held]);
});

test('an online English section, which moves and has its room elsewhere, says why its teacher is held', async t => {
  const h = await workspace(t, { scenario: KEPT, own: { course_code: 'ENG102', course_key: 'ENG102::ENGLISH_LANGUAGE_SKILLS_II', is_online: true } });
  assert.deepEqual([...h.d.querySelectorAll('#twRightBody .tw-sel-inline')].map(one => one.dataset.twAction).filter(kind => kind !== 'capacity'), ['teacher']);
  assert.ok(h.$('#twSelActionNote'));
});

test('the list is read again each time the window opens', async t => {
  const h = await workspace(t, { scenario: KEPT });
  let reads = 0;
  h.on(/\/placements\/\d+\/teachers\/$/, () => { reads += 1; return { ok: true, term_section_id: h.section, teacher_id: 5, teachers: [teacher(5, 'Dr. One')] }; });
  for (const times of [1, 2]) {
    await h.click(button(h));
    await h.leave();
    assert.equal(reads, times);
  }
});

test('somebody else was first: the board behind the window is read again too', async t => {
  const h = await workspace(t, { scenario: KEPT });
  h.on(/\/section-teacher\/$/, { httpError: 409, ok: false, error: { code: 'TEACHER_CHANGED', message: "Somebody else has changed this section's teacher." } });
  Object.values(h.placements).flat().forEach(p => { if (p.term_section_id === h.section) p.teacher = { id: 8, name: 'Dr. Two', status: 'pinned' }; });
  await pickTeacher(h, 8);
  assert.match(teacherField(h).textContent, /Dr\. Two/);
  assert.match(h.$('#teacherChangeAlert').textContent, /^Somebody else/);
  assert.deepEqual([h.told, h.w.TW.undoStack.length], [[], 0], 'said in the window, not behind it');
});

test('after a change the page names only what a teacher brings', async t => {
  const h = await workspace(t, { scenario: KEPT });
  const real = h.w.buildBoardIssues;
  const kinds = ['room', 'instructor'];
  h.w.buildBoardIssues = (...asked) => {
    const found = real(...asked);
    return { ...found, rows: kinds.map(kind => ({ kind, tone: 'critical', pending: false, ids: ['10'], subject: 'CS112', label: '' })) };
  };
  await pickTeacher(h, 8);
  const said = h.told.at(-1);
  assert.equal(said[0], 'warning');
  assert.match(said[1], /Instructor clash/);
  assert.doesNotMatch(said[1], /[Rr]oom/);
});

test('before publishing the page says that the teachers can still change', async t => {
  const h = await workspace(t);
  h.on(/\/scenarios\/1\/readiness\/$/, { ok: true, readiness: { ready: true, blocker_items: [], warning_items: [], blockers: [], warnings: [] } });
  await h.w.refreshPublishReadiness(true);
  await h.click('#twPublish');
  assert.match(h.said().textContent, /only the teachers of this timetable’s sections can still change/);
});
