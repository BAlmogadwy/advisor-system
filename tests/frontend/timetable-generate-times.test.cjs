'use strict';
/* The class times of a new draft (static/js/timetable-generate-times.js), in the Generate
   dialog of the real page: the list to choose from, the editor, saving under a name, the
   tick that avoids late classes, whom the draft is for, what Generate sends, and the way into
   it from "Term setup". The Arabic of every screen: timetable-classic-arabic; how it is
   drawn: tests/test_timetable_generate_times_browser.py; the server's side:
   tests/test_timetable_saved_times.py. */
const assert = require('node:assert/strict');
const { test } = require('node:test');
const { open } = require('./timetable-classic-harness.cjs');
const split = require('./split-page-harness.cjs');
const { refusal } = require('./split-page-server.cjs');

const slots = (...times) => times.map(one => { const [start, end] = one.split('-'); return { label: one, start, end }; });
const LECTURES = slots('09:00-10:15', '10:30-11:45', '13:00-14:15', '14:30-15:45', '16:00-17:15');
const WINDOWS = [{ label: 'Online 1', start: '17:40', end: '19:20', online_only: true }, { label: 'Online 2', start: '19:30', end: '21:10', online_only: true }];
const lab = (n, times) => ({ ...slots(times)[0], label: `Lab ${n}` });
const LABS = [lab(1, '09:00-10:40'), lab(2, '10:45-12:25'), lab(3, '13:00-14:40'), lab(4, '14:45-16:25'), lab(5, '16:30-18:10'), ...WINDOWS];
const EARLY = slots('07:30-08:45');
const saved = (id, name, extra = {}) => ({ id, name, slots: EARLY, lab_slots: [], is_default: false, revision: 1, created_by: 'Dr. One', can_edit: true, ...extra });
const LRI = String.fromCharCode(0x2066), FSI = String.fromCharCode(0x2068), PDI = String.fromCharCode(0x2069);

/* The page with the dialog open: `times` saved already, and `own` columns of the open timetable. */
async function dialog(t, { times = [], own = null, language = 'en', before = () => {} } = {}) {
  const h = await open(language);
  t.after(() => h.w.close());
  h.times = times;
  if (own) Object.assign(h.w.TW.scenario, { effective_slot_config: own.slot_config || LECTURES, effective_lab_slot_config: own.lab_slot_config || LABS });
  await before(h);
  await h.click('#twGenerate');
  return Object.assign(h, {
    names: () => [...h.d.querySelectorAll('.gen-set-name')].map(one => one.textContent),
    chosen: () => h.$('input[name="twGenTimes"]:checked').value,
    choose: key => h.click(`input[name="twGenTimes"][value="${key}"]`),
    engine: name => h.click(`input[name="twGenEngine"][value="${name}"]`),
    shown: id => !h.$(`#${id}`).hidden,
    text: id => h.$(`#${id}`).textContent.trim(),
    rows: list => [...h.d.querySelectorAll(`#${list} .gen-row`)].map(row => [...row.querySelectorAll('input')].map(input => input.value)),
    type: async (field, value) => { field.value = value; field.dispatchEvent(new h.w.Event('input', { bubbles: true })); field.dispatchEvent(new h.w.Event('change', { bubbles: true })); await h.rest(); },
    time: (list, row, side) => h.d.querySelectorAll(`#${list} .gen-row`)[row].querySelector(`[data-gen-field="${side}"]`),
    escape: async () => { const event = new h.w.Event('cancel', { cancelable: true }); h.$('#twGenerateDialog').dispatchEvent(event); await h.rest(); return !event.defaultPrevented; },
    posts: address => h.sent.filter(([url]) => address.test(url)).map(([url, body]) => [url.replace(/^.*slot-templates\//, ''), body]),
    generate: async answer => {
      h.on(/\/generate-workspace\/$/, answer || refusal('stop here', 500, 'STOP'));
      Object.assign(h.$('input[name="twGenProgramme"]'), { value: 'AI', checked: true });
      h.$('#twGenerateForm').dispatchEvent(new h.w.Event('submit', { cancelable: true }));
      await h.rest();
      return h.posts(/generate-workspace/).at(-1)?.[1];
    },
  });
}
const SAVES = /slot-templates\//;
/* The Edit and the Delete of a saved list stand on its row. */
const EDIT = id => `[data-gen-edit="saved-${id}"]`, DELETE = id => `[data-gen-delete="saved-${id}"]`;
const deeds = h => [...h.d.querySelectorAll('#twGenTimesList button')].map(one => one.dataset.genEdit || one.dataset.genDelete);

test('the default times are chosen first and send nothing; the saved ones follow by name', async t => {
  const h = await dialog(t, { times: [saved(2, 'Winter'), saved(1, 'autumn 10'), saved(3, 'Autumn 9')] });
  assert.deepEqual(h.names(), ['Default times', 'Autumn 9', 'autumn 10', 'Winter']);
  assert.equal(h.chosen(), 'default');
  assert.deepEqual(deeds(h), ['saved-3', 'saved-3', 'saved-1', 'saved-1', 'saved-2', 'saved-2'], 'the default times are nobody’s to change');
  assert.equal(h.$('.gen-set-meta').textContent, '5 lectures, 5 labs');
  assert.equal(h.d.querySelectorAll('.gen-set-meta')[1].textContent, `1 lecture, 5 labs, saved by ${FSI}Dr. One${PDI}`);
  assert.deepEqual([EDIT(3), DELETE(3)].map(one => h.$(one).getAttribute('aria-label')), [`Edit the times: ${FSI}Autumn 9${PDI}`, `Delete the times: ${FSI}Autumn 9${PDI}`]);
  const body = await h.generate();
  assert.ok(body && !('slot_config' in body) && !('lab_slot_config' in body));
});

test('saved times go with the request whole: a list without labs has the default ones, the online windows keep their rule', async t => {
  const h = await dialog(t, { times: [saved(1, 'Ramadan')] });
  await h.choose('saved-1');
  assert.equal(h.text('twGenDayName'), 'Ramadan');
  assert.match(h.text('twGenDay'), /Lectures: .07:30–08:45.\. Labs: .*Online only: .17:40–19:20., .19:30–21:10.\./);
  const body = await h.generate();
  assert.deepEqual([body.slot_config, body.lab_slot_config], [EARLY, LABS]);
});

test('what is chosen is what is asked for; without a program nothing is', async t => {
  const h = await dialog(t, { times: [saved(1, 'Ramadan')] });
  await h.choose('saved-1');
  await h.click('input[name="twGenSection"][value="F"]');
  h.$('#twGenerateForm').dispatchEvent(new h.w.Event('submit', { cancelable: true }));
  assert.deepEqual([h.text('twGenError'), h.$('#twGenerateDialog').open, h.posts(/generate-workspace/)], ['Choose at least one program.', true, []]);
  const { section, slot_config: lectures } = await h.generate();
  assert.deepEqual([section, lectures], ['F', EARLY]);
});

/* ── Whom a draft is for: the men or the women, never both ── */
const PAGES = {
  'the workspace': { open, button: '#twGenerate', scenario: h => h.w.TW.scenario, sides: h => [...h.d.querySelectorAll('input[name="twGenSection"]')],
    side: h => h.$('input[name="twGenSection"]:checked').value, leave: h => h.leave() },
  'the split view': { open: split.open, button: '#twsGenerate', scenario: h => h.S.scenarioMeta, sides: h => [...h.d.querySelectorAll('#twsGenSection option')],
    side: h => h.$('#twsGenSection').value, leave: async h => { h.w.closeModal(); await h.rest(); } },
};
for (const [name, at] of Object.entries(PAGES)) {
  test(`${name}: a draft is for the men or for the women, as the open timetable is`, async t => {
    const h = await at.open('en');
    t.after(() => h.w.close());
    const asked = async gender => {
      at.scenario(h).gender = gender;
      await h.click(at.button);
      const seen = [at.sides(h).map(one => one.value), at.side(h)];
      await at.leave(h);
      return seen;
    };
    assert.deepEqual(await asked('F'), [['M', 'F'], 'F']);
    assert.deepEqual(await asked('M'), [['M', 'F'], 'M']);
    assert.deepEqual(await asked(''), [['M', 'F'], 'M'], 'an old one of both');
    // Somebody who makes timetables for the women only.
    h.d.body.append(Object.assign(h.d.createElement('script'), { id: 'timetableAccess', type: 'application/json',
      textContent: JSON.stringify({ roles_decide: true, can_make_timetables: true, programmes: ['AI'], sides: ['F'] }) }));
    h.w.TimetableAccess.applyTo({ sideRadios: 'twGenSection' });
    assert.deepEqual(await asked('M'), [['F'], 'F']);
  });
}

/* ── Avoid late classes: a wish of the draft, beside its times ── */
const late = h => h.$('#twGenAvoidLate');

test('late classes are avoided only where the tick is set: never by itself, and the request says so only then', async t => {
  const h = await dialog(t);
  assert.deepEqual([late(h).checked, late(h).disabled], [false, false]);
  assert.ok(!('avoid_late_classes' in await h.generate()));
  await h.click('#twGenerate');
  await h.click('#twGenAvoidLate');
  assert.equal((await h.generate()).avoid_late_classes, true);
  // The next draft is another one: its window starts without it.
  await h.click('#twGenerate');
  assert.equal(late(h).checked, false);
  assert.ok(!('avoid_late_classes' in await h.generate()));
});

test('the new method cannot avoid late classes: the tick goes out and waits for the current one', async t => {
  const h = await dialog(t);
  await h.click('#twGenAvoidLate');
  await h.engine('scheduler');
  assert.deepEqual([late(h).checked, late(h).disabled], [false, true]);
  const body = await h.generate();
  assert.ok(body.engine === 'scheduler' && !('avoid_late_classes' in body));
  await h.click('#twGenerate');
  await h.engine('classic');
  assert.deepEqual([late(h).checked, late(h).disabled], [false, false]);
});

test('what the tick means stands behind a sign, and is read with both', async t => {
  const h = await dialog(t);
  const sign = h.$('.gen-wish .ux-info'), words = h.$('#twGenAvoidLateMeans');
  assert.equal(words.hidden, true, 'the window shows its name only');
  assert.deepEqual([late(h).getAttribute('aria-describedby'), sign.getAttribute('aria-describedby')], [words.id, words.id]);
  assert.match(words.textContent, /^Fewer classes start at 15:45 or later\./);
  // The sign beside the name is a button of its own: it sets no tick and generates nothing.
  await h.click(sign);
  assert.deepEqual([h.$('.ux-info-words').textContent, h.$('.ux-info-words').hidden], [words.textContent, false]);
  assert.ok(h.$('#twGenerateDialog').contains(h.$('.ux-info-words')), 'inside the open window, or the window would cover it');
  assert.deepEqual([late(h).checked, h.$('#twGenerateDialog').open, h.posts(/generate-workspace/)], [false, true, []]);
});

test('the open timetable’s own times are offered and chosen, by their saved name when they have one', async t => {
  const h = await dialog(t, { times: [saved(1, 'Other', { slots: slots('08:00-09:15') })], own: { slot_config: EARLY } });
  assert.deepEqual([h.names(), h.chosen()], [['Default times', 'Times of the open timetable', 'Other'], 'open']);
  const body = await h.generate();
  assert.deepEqual([body.slot_config, body.lab_slot_config], [EARLY, LABS]);

  const named = await dialog(t, { times: [saved(1, 'Ramadan')], own: { slot_config: EARLY } });
  assert.deepEqual([named.names(), named.chosen()], [['Default times', 'Ramadan'], 'saved-1']);
});

test('a choice made while the saved times are on their way stays', async t => {
  let list;
  const h = await dialog(t, { own: { slot_config: EARLY }, before: page => { list = page.hold(/\/slot-templates\/$/); } });
  assert.deepEqual([h.text('twGenTimesNote'), h.text('twGenTimesStatus')], ['Loading the saved times…', 'Loading the saved times…']);
  assert.equal(h.chosen(), 'open');
  await h.choose('default');
  list[0].give({ ok: true, templates: [saved(1, 'Ramadan')] });
  await h.rest();
  assert.deepEqual([h.names(), h.chosen(), h.text('twGenTimesNote'), h.text('twGenTimesStatus')], [['Default times', 'Ramadan'], 'default', '', '']);
});

test('a list that comes late neither takes the editor’s picture nor loses what was saved before it came', async t => {
  let list;
  const h = await dialog(t, { before: page => { list = page.hold(/\/slot-templates\/$/); } });
  await h.click('#twGenTimesNew');
  await h.type(h.$('#twGenTimesName'), 'Mine');
  await h.type(h.time('twGenLectures', 0, 'start'), '08:40');
  list[0].give({ ok: true, templates: [saved(1, 'Ramadan')] });
  await h.rest();
  assert.equal(h.text('twGenDayName'), 'Mine');
  assert.match(h.text('twGenDay'), /08:40–10:15/);
  // Saved while the list is asked for again: the other lists are there all the same.
  await h.click('#twGenTimesBack');
  await h.click('#twGenAsk button');
  await h.leave();
  await h.click('#twGenerate');
  await h.click('#twGenTimesNew');
  await h.type(h.$('#twGenTimesName'), 'Mine');
  await h.click('#twGenTimesSave');
  const mine = h.times.find(one => one.name === 'Mine');
  list[1].give({ ok: true, templates: [saved(1, 'Ramadan')] });
  list[2].give({ ok: true, templates: [saved(1, 'Ramadan'), saved(2, 'Theirs', { slots: slots('08:00-09:00') }), mine] });
  await h.rest();
  assert.deepEqual([h.names(), h.chosen()], [['Default times', 'Mine', 'Ramadan', 'Theirs'], `saved-${mine.id}`]);
});

test('columns stored with seconds and without the online windows are made ones the server takes', async t => {
  const h = await dialog(t, { own: { slot_config: [{ label: 'Early', start: '7:30:00', end: '08:45:00' }], lab_slot_config: [LABS[0], WINDOWS[1]] } });
  const body = await h.generate();
  assert.deepEqual(body.slot_config, [{ label: 'Early', start: '07:30', end: '08:45' }]);
  // The missing window is back where the defaults have it.
  assert.deepEqual(body.lab_slot_config, [LABS[0], ...WINDOWS]);
});

test('the new engine takes the default times only, says so, and gives the choice back', async t => {
  const h = await dialog(t, { times: [saved(1, 'Ramadan')], own: { slot_config: EARLY } });
  assert.equal(h.chosen(), 'saved-1');
  await h.engine('scheduler');
  assert.equal(h.chosen(), 'default');
  assert.deepEqual([...h.d.querySelectorAll('input[name="twGenTimes"]')].map(one => one.disabled), [false, true]);
  assert.deepEqual([h.$('#twGenTimesNew').disabled, deeds(h)], [true, []]);
  assert.equal(h.text('twGenSlotsEngineNote'), h.$('#twGenSlotsEngineNote').dataset.message);
  assert.equal(h.text('twGenTimesStatus'), h.text('twGenSlotsEngineNote'), 'spoken too');
  await h.leave();
  // The engine stays as it was left; the choice is still kept for the other one.
  await h.click('#twGenerate');
  assert.equal(h.chosen(), 'default');
  await h.engine('classic');
  assert.deepEqual([h.chosen(), h.text('twGenSlotsEngineNote')], ['saved-1', '']);
  await h.choose('default');
  await h.engine('scheduler');
  await h.engine('classic');
  assert.equal(h.chosen(), 'default', 'the person chose the defaults: they stay');
  await h.engine('scheduler');
  const body = await h.generate();
  assert.ok(body.engine === 'scheduler' && !('slot_config' in body));
});

test('new times start as a copy; they are saved in the order of the day, their labs counted anew', async t => {
  const h = await dialog(t);
  await h.click('#twGenTimesNew');
  assert.equal(h.text('twGenTitle'), 'New times');
  assert.equal(h.text('twGenSub'), `Starts as a copy of: ${FSI}Default times${PDI}`);
  assert.equal(h.d.activeElement.id, 'twGenTimesName');
  assert.deepEqual(h.rows('twGenLectures'), LECTURES.map(one => [one.start, one.end]));
  assert.equal(h.rows('twGenLabs').length, 5, 'the online windows are not among the labs');
  assert.match(h.text('twGenLocked'), /online courses 17:40–19:20, 19:30–21:10\.$/);
  await h.click(h.d.querySelectorAll('#twGenLectures .gen-remove')[1]);
  await h.click('[data-gen-add="slot_config"]');
  assert.deepEqual(h.rows('twGenLectures').at(-1), ['17:30', '18:45'], 'after the last one, as long as a lecture');
  await h.type(h.time('twGenLectures', 4, 'start'), '730');
  await h.type(h.time('twGenLectures', 4, 'end'), '٨:٤٥');
  assert.deepEqual(h.rows('twGenLectures').at(-1), ['07:30', '08:45']);
  assert.equal(h.d.querySelectorAll('#twGenLectures .gen-length')[4].textContent, '75 min');
  await h.click(h.$('#twGenLabs .gen-remove'));
  await h.click('[data-gen-add="lab_slot_config"]');
  await h.type(h.time('twGenLabs', 4, 'start'), '7.30');
  await h.type(h.time('twGenLabs', 4, 'end'), '9');
  await h.type(h.$('#twGenTimesName'), '  Ramadan   times ');
  await h.click('#twGenTimesSave');
  const labs = [lab(1, '07:30-09:00'), lab(2, '10:45-12:25'), lab(3, '13:00-14:40'), lab(4, '14:45-16:25'), lab(5, '16:30-18:10'), ...WINDOWS];
  const lectures = ['07:30-08:45', '09:00-10:15', '13:00-14:15', '14:30-15:45', '16:00-17:15'].map(one => ({ ...slots(one)[0], label: '' }));
  assert.deepEqual(h.posts(SAVES), [['create/', { name: 'Ramadan times', slots: lectures, lab_slots: labs }]]);
  // Back in the dialog, on the new list.
  assert.deepEqual([h.text('twGenTitle'), h.shown('twGenChoose'), h.shown('twGenEdit')], ['Generate a timetable', true, false]);
  assert.deepEqual([h.names(), h.$('input[name="twGenTimes"]:checked') === h.d.activeElement], [['Default times', 'Ramadan times'], true]);
  assert.equal(h.text('twGenTimesStatus'), `Times saved: ${FSI}Ramadan times${PDI}`);
});

test('labs with names of their own keep them, and a new one is called by its time', async t => {
  const h = await dialog(t, { times: [saved(1, 'Ramadan', { lab_slots: [{ ...lab(1, '09:00-10:40'), label: 'Robotics' }, ...WINDOWS] })] });
  await h.choose('saved-1');
  await h.click(EDIT(1));
  await h.click('[data-gen-add="lab_slot_config"]');
  await h.type(h.time('twGenLabs', 0, 'end'), '10:30');
  await h.click('#twGenTimesSave');
  assert.deepEqual(h.posts(SAVES)[0][1].lab_slots.slice(0, 2), [{ label: 'Robotics', start: '09:00', end: '10:30' }, { label: '', start: '10:45', end: '12:25' }]);
});

test('an edit is saved over the list it was read from', async t => {
  const h = await dialog(t, { times: [saved(7, 'Ramadan', { revision: 4 })] });
  await h.choose('saved-7');
  await h.click(EDIT(7));
  assert.deepEqual([h.text('twGenTitle'), h.$('#twGenTimesName').value], ['Edit times', 'Ramadan']);
  await h.type(h.time('twGenLectures', 0, 'end'), '08:20');
  await h.click('#twGenTimesSave');
  const [[address, body]] = h.posts(SAVES);
  assert.deepEqual([address, body.revision, body.name, body.slots], ['7/update/', 4, 'Ramadan', [{ label: '', start: '07:30', end: '08:20' }]]);
  assert.equal(h.chosen(), 'saved-7');
});

test('Enter in the editor saves; it never generates', async t => {
  const h = await dialog(t);
  await h.click('#twGenTimesNew');
  await h.type(h.$('#twGenTimesName'), 'Ramadan');
  await h.generate();
  assert.deepEqual([h.posts(/generate-workspace/).length, h.posts(SAVES).length], [0, 1]);
});

test('two presses on Save send one', async t => {
  const h = await dialog(t);
  const held = h.hold(/\/slot-templates\/create\/$/);
  await h.click('#twGenTimesNew');
  await h.type(h.$('#twGenTimesName'), 'Ramadan');
  await h.click('#twGenTimesSave');
  await h.click('#twGenTimesSave');
  await h.click('#twGenTimesBack');
  assert.deepEqual([held.length, h.shown('twGenEdit'), h.$('#twGenTimesSave').getAttribute('aria-disabled')], [1, true, 'true']);
  assert.ok(h.$('#twGenEdit').hasAttribute('inert'), 'nothing is typed that would not be saved');
  h.times = [saved(1, 'Ramadan')];
  held[0].give({ ok: true, template: h.times[0] });
  await h.rest();
  assert.deepEqual([h.chosen(), h.$('#twGenTimesSave').getAttribute('aria-disabled')], ['saved-1', null]);
});

const WRONG = [['25:00', 'start', 'Start: must be a time as HH:MM'], ['', 'end', 'End: must be a time as HH:MM'], ['8:00', 'end', 'End: must be after the start']];
for (const [value, side, words] of WRONG) {
  test(`a wrong time is marked where it is, and nothing is sent: ${value || 'empty'}`, async t => {
    const h = await dialog(t);
    await h.click('#twGenTimesNew');
    await h.type(h.$('#twGenTimesName'), 'Ramadan');
    const field = h.time('twGenLectures', 1, side);
    await h.type(field, value);
    for (const button of ['twGenTimesSave', 'twGenTimesOnce']) {
      await h.click(`#${button}`);
      assert.deepEqual([field.getAttribute('aria-invalid'), h.d.activeElement === field], ['true', true], button);
      assert.equal(h.$(`#${field.getAttribute('aria-describedby')}`).textContent, words);
    }
    assert.deepEqual(h.posts(SAVES), []);
    await h.type(field, side === 'start' ? '10:30' : '11:45');
    assert.equal(field.hasAttribute('aria-invalid'), false, 'typing takes it back');
  });
}

test('the same time twice is refused, also one of the fixed windows', async t => {
  const h = await dialog(t);
  await h.click('#twGenTimesNew');
  await h.type(h.time('twGenLectures', 1, 'start'), '09:00');
  await h.type(h.time('twGenLectures', 1, 'end'), '10:15');
  await h.type(h.time('twGenLabs', 4, 'start'), '17:40');
  await h.type(h.time('twGenLabs', 4, 'end'), '19:20');
  await h.click('#twGenTimesOnce');
  assert.deepEqual([...h.d.querySelectorAll('.gen-row .ux-field-error:not([hidden])')].map(one => one.textContent), ['Start: repeats another column', 'Start: repeats another column']);
});

test('a time the server refuses is marked on its own row, wherever it was sent', async t => {
  const h = await dialog(t);
  h.on(/\/slot-templates\/create\/$/, refusal('Some', 400, 'VALIDATION_SLOTS', { errors: [{ list: 'slot_config', index: 0, field: 'end', message: 'must be after the start' }] }));
  await h.click('#twGenTimesNew');
  await h.type(h.$('#twGenTimesName'), 'Ramadan');
  await h.type(h.time('twGenLectures', 4, 'start'), '07:00');
  await h.type(h.time('twGenLectures', 4, 'end'), '08:00');
  await h.click('#twGenTimesSave');
  assert.equal(h.time('twGenLectures', 4, 'end').getAttribute('aria-invalid'), 'true', 'the last row was the first of the day');
});

test('a list needs a name, a lecture and a lab', async t => {
  const h = await dialog(t);
  await h.click('#twGenTimesNew');
  await h.click('#twGenTimesSave');
  assert.deepEqual([h.text('twGenTimesNameError'), h.d.activeElement.id], ['Give these times a name.', 'twGenTimesName']);
  await h.type(h.$('#twGenTimesName'), 'Ramadan');
  assert.equal(h.shown('twGenTimesNameError'), false);
  // (The online windows stay, but no lab is placed in them.)
  for (let i = 0; i < 5; i++) await h.click('#twGenLabs .gen-remove');
  assert.equal(h.d.activeElement.dataset.genAdd, 'lab_slot_config', 'the keyboard stays in the list');
  await h.click('#twGenTimesSave');
  assert.equal(h.text('twGenError-lab_slot_config'), 'Add at least one lab time.');
  for (let i = 0; i < 5; i++) await h.click('#twGenLectures .gen-remove');
  await h.click('#twGenTimesOnce');
  assert.equal(h.text('twGenError-slot_config'), 'Add at least one lecture time.');
  assert.deepEqual(h.posts(SAVES), []);
});

test('a name that is taken is said under the name', async t => {
  const h = await dialog(t);
  h.on(/\/slot-templates\/create\/$/, refusal('x', 409, 'NAME_TAKEN'));
  await h.click('#twGenTimesNew');
  await h.type(h.$('#twGenTimesName'), 'Ramadan');
  await h.click('#twGenTimesSave');
  assert.deepEqual([h.text('twGenTimesNameError'), h.$('#twGenTimesName').getAttribute('aria-invalid')], ['Other saved times have this name. Choose another.', 'true']);
  assert.deepEqual(h.told, [], 'said in the dialog, not behind it');
});

for (const [code, words] of [['TEMPLATE_CHANGED', /Someone else changed/], ['TEMPLATE_NOT_FOUND', /were deleted/], ['NOT_YOURS', /Only the person who saved/]]) {
  test(`an edit that came too late keeps what was typed, to be saved apart: ${code}`, async t => {
    const h = await dialog(t, { times: [saved(7, 'Ramadan')] });
    h.on(/\/7\/update\/$/, refusal('x', 409, code));
    h.times = [saved(7, 'Theirs', { revision: 2 })];
    await h.choose('saved-7');
    await h.click(EDIT(7));
    await h.type(h.time('twGenLectures', 0, 'end'), '08:20');
    await h.click('#twGenTimesSave');
    assert.match(h.text('twGenError'), words);
    assert.deepEqual([h.text('twGenTitle'), h.rows('twGenLectures')], ['New times', [['07:30', '08:20']]]);
    assert.deepEqual(h.names(), ['Default times', 'Theirs'], 'the list is read again');
    await h.type(h.$('#twGenTimesName'), 'Mine');
    await h.click('#twGenTimesSave');
    assert.deepEqual(h.posts(SAVES).map(([url, body]) => [url, body.name, body.revision]), [['7/update/', 'Ramadan', 1], ['create/', 'Mine', undefined]]);
  });
}

test('times used without saving are sent, stay in the list, and are not saved', async t => {
  const h = await dialog(t);
  await h.click('#twGenTimesNew');
  for (let i = 0; i < 4; i++) await h.click('#twGenLectures .gen-remove');
  await h.click('#twGenTimesOnce');
  assert.deepEqual([h.names(), h.chosen(), h.posts(SAVES)], [['Default times', 'Times for this draft only'], 'draft', []]);
  const body = await h.generate();
  assert.deepEqual([body.slot_config, body.lab_slot_config], [LECTURES.slice(4), LABS]);
  assert.deepEqual(h.posts(SAVES), []);
  // Unchanged, they are the list they came from.
  await h.click('#twGenerate');
  await h.choose('default');
  await h.click('#twGenTimesNew');
  await h.click('#twGenTimesOnce');
  assert.equal(h.chosen(), 'default');
});

test('a list is deleted only after the question', async t => {
  const h = await dialog(t, { times: [saved(7, 'Ramadan', { revision: 4 }), saved(8, 'Summer', { slots: slots('08:00-09:15') })] });
  await h.choose('saved-7');
  await h.click(DELETE(7));
  assert.match(h.text('twGenAsk'), new RegExp(`Delete the times ${FSI}Ramadan${PDI}\\?`));
  assert.equal(h.d.activeElement.textContent, 'Keep them');
  assert.equal(await h.escape(), false, 'Escape answers no, and the dialog stays');
  assert.deepEqual([h.shown('twGenAsk'), h.d.activeElement.dataset.genDelete, h.posts(SAVES)], [false, 'saved-7', []]);
  await h.click(DELETE(7));
  await h.choose('saved-8');
  assert.equal(h.shown('twGenAsk'), false, 'another list: the question is gone');
  await h.choose('saved-7');
  await h.click(DELETE(7));
  await h.click('#twGenAsk button');
  assert.deepEqual(h.posts(SAVES), [['7/delete/', { revision: 4 }]]);
  assert.deepEqual([h.names(), h.chosen()], [['Default times', 'Summer'], 'default']);
  assert.equal(h.d.activeElement, h.$('input[name="twGenTimes"]:checked'), 'the keyboard goes on in the list');
});

test('a choice made while a delete is on its way stays, and so does the new engine’s', async t => {
  for (const scheduler of [false, true]) {
    const h = await dialog(t, { times: [saved(7, 'Ramadan'), saved(8, 'Summer', { slots: slots('08:00-09:15') })], own: { slot_config: slots('08:00-09:15') } });
    await h.choose('saved-7');
    const held = h.hold(/\/7\/delete\/$/);
    await h.click(DELETE(7));
    await h.click('#twGenAsk button');
    await h.click(EDIT(7));
    assert.equal(h.shown('twGenChoose'), true, 'a list on its way out is not opened');
    if (scheduler) await h.engine('scheduler'); else await h.choose('default');
    h.times = h.times.slice(1);
    held[0].give({ ok: true, deleted: 7 });
    await h.rest();
    assert.deepEqual([h.names(), h.chosen()], [['Default times', 'Summer'], 'default'], String(scheduler));
  }
});

test('a save that fails gives the keyboard back, with what was typed', async t => {
  const h = await dialog(t);
  h.on(/\/slot-templates\/create\/$/, refusal('x', 500, 'X'));
  await h.click('#twGenTimesNew');
  await h.type(h.$('#twGenTimesName'), 'Ramadan');
  h.time('twGenLectures', 1, 'end').focus();
  await h.click('#twGenTimesSave');
  assert.equal(h.$('#twGenEdit').hasAttribute('inert'), false);
  assert.deepEqual([h.d.activeElement === h.time('twGenLectures', 1, 'end'), h.$('#twGenTimesName').value], [true, 'Ramadan']);
  assert.match(h.text('twGenError'), /not saved/i);
});

test('Escape by its key steps back too, however often', async t => {
  const h = await dialog(t);
  const press = async () => { const event = new h.w.KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }); h.d.activeElement.dispatchEvent(event); await h.rest(); return event.defaultPrevented; };
  await h.click('#twGenTimesNew');
  await h.type(h.$('#twGenTimesName'), 'Ramadan');
  for (const asks of [true, false, true, false]) assert.deepEqual([await press(), h.shown('twGenAsk'), h.shown('twGenEdit')], [true, asks, true]);
  await h.click('#twGenTimesBack');
  await h.click('#twGenAsk button');
  assert.equal(await press(), false, 'nothing to step back from: the browser closes the dialog');
});

test('the default times are drawn as the server has them now', async t => {
  const h = await dialog(t, { before: page => page.on(/\/slot-templates\/$/, { ok: true, templates: [], defaults: { slot_config: EARLY, lab_slot_config: LABS } }) });
  assert.match(h.text('twGenDay'), /Lectures: .07:30–08:45.\. Labs/);
});

test('a list someone changed meanwhile is not deleted: it is read again', async t => {
  const h = await dialog(t, { times: [saved(7, 'Ramadan')] });
  await h.choose('saved-7');
  h.on(/\/7\/delete\/$/, refusal('x', 409, 'TEMPLATE_CHANGED'));
  h.times = [saved(7, 'Ramadan 2', { revision: 2 })];
  await h.click(DELETE(7));
  await h.click('#twGenAsk button');
  assert.match(h.text('twGenError'), /Someone else changed these times/);
  assert.deepEqual(h.names(), ['Default times', 'Ramadan 2']);
});

test('leaving the editor asks only when something would be lost', async t => {
  const h = await dialog(t, { times: [saved(7, 'Ramadan')] });
  await h.choose('saved-7');
  await h.click(EDIT(7));
  await h.click('#twGenTimesBack');
  assert.deepEqual([h.shown('twGenAsk'), h.shown('twGenChoose'), h.chosen()], [false, true, 'saved-7']);
  await h.click(EDIT(7));
  await h.type(h.time('twGenLectures', 0, 'end'), '08:20');
  assert.equal(await h.escape(), false);
  assert.match(h.text('twGenAsk'), /Your changes are not saved\./);
  await h.click('#twGenAsk button:last-child');
  assert.deepEqual([h.shown('twGenEdit'), h.rows('twGenLectures')], [true, [['07:30', '08:20']]]);
  await h.click('.ux-dialog-head [data-dialog-close]', '×');
  assert.equal(h.$('#twGenerateDialog').open, true, '× asks too');
  await h.click('#twGenAsk button');
  assert.equal(h.$('#twGenerateDialog').open, false);
  await h.click('#twGenerate');
  assert.deepEqual([h.shown('twGenChoose'), h.text('twGenTitle')], [true, 'Generate a timetable']);
  assert.equal(await h.escape(), true, 'nothing to lose: Escape closes the dialog');
});

test('when the saved times cannot be read the default ones still work, and it can be tried again', async t => {
  const h = await dialog(t, { times: [saved(1, 'Ramadan')], before: page => page.on(/\/slot-templates\/$/, refusal('x', 500, 'X')) });
  assert.deepEqual(h.names(), ['Default times']);
  assert.match(h.text('twGenTimesNote'), /could not be loaded/);
  assert.match(h.text('twGenTimesStatus'), /could not be loaded/, 'spoken too');
  assert.deepEqual(h.told, []);
  // Spoken again when it fails again, and not at every choice: that would drown what is said next.
  const heard = [];
  new h.w.MutationObserver(() => heard.push(h.text('twGenTimesStatus').split(' ')[0])).observe(h.$('#twGenTimesStatus'), { childList: true });
  await h.click('#twGenTimesNote button');
  assert.deepEqual(heard, ['Loading', 'The']);
  h.$('#twGenTimesStatus').textContent = 'Times saved';
  await h.engine('scheduler');
  await h.engine('classic');
  assert.doesNotMatch(h.text('twGenTimesStatus'), /could not be loaded/);
  h.answers.shift();
  await h.click('#twGenTimesNote button');
  assert.deepEqual([h.names(), h.text('twGenTimesNote')], [['Default times', 'Ramadan'], '']);
});

test('another person’s list can be used and copied, not changed; its name is only text', async t => {
  const name = '<img src=x onerror=alert(1)>';
  const h = await dialog(t, { times: [saved(1, name, { can_edit: false, created_by: '<b>Huda</b>' })] });
  await h.choose('saved-1');
  assert.deepEqual([h.names()[1], h.d.querySelectorAll('#twGenerateDialog img, #twGenerateDialog b').length], [name, 0]);
  assert.deepEqual(deeds(h), []);
  await h.click('#twGenTimesNew');
  assert.deepEqual([h.$('#twGenTimesName').value, h.rows('twGenLectures')], ['', [['07:30', '08:45']]]);
});

test('a list is opened or deleted from its own row, whichever is chosen; the choice stays', async t => {
  const h = await dialog(t, { times: [saved(7, 'Ramadan'), saved(8, 'Summer', { slots: slots('08:00-09:15') })] });
  await h.choose('saved-7');
  await h.click(EDIT(8));
  assert.deepEqual([h.$('#twGenTimesName').value, h.rows('twGenLectures')], ['Summer', [['08:00', '09:15']]]);
  await h.click('#twGenTimesBack');
  assert.equal(h.chosen(), 'saved-7');
  assert.match(h.text('twGenDay'), /07:30–08:45/, 'the day is the chosen one’s again');
  await h.click(DELETE(8));
  await h.click('#twGenAsk button');
  assert.deepEqual([h.posts(SAVES).map(([address]) => address), h.names(), h.chosen()], [['8/delete/'], ['Default times', 'Ramadan'], 'saved-7']);
});

test('arrow keys move a time by five minutes, within the day', async t => {
  const h = await dialog(t);
  await h.click('#twGenTimesNew');
  const field = h.time('twGenLectures', 0, 'start');
  const press = key => field.dispatchEvent(new h.w.KeyboardEvent('keydown', { key, cancelable: true }));
  press('ArrowUp');
  assert.equal(field.value, '09:05');
  press('ArrowDown'); press('ArrowDown');
  assert.equal(field.value, '08:55');
  await h.type(field, '0:00');
  press('ArrowDown');
  assert.equal(field.value, '00:00');
});

for (const [code, details, words] of [
  ['SLOTS_NEED_CLASSIC', {}, 'The new method builds on its own fixed grid: choose the default times or the current method.'],
  ['VALIDATION_SLOTS', { errors: [{ list: 'slot_config', index: 1, field: 'end', message: 'must be after the start' }] }, 'Some times are not valid: Lectures column 2: End: must be after the start'],
  ['SLOT_FLAGS_DROPPED', { dropped_flags: [{ list: 'lab_slot_config', label: 'Online 1', start: '15:50', end: '17:30', flags: ['online_only'] }, { list: 'slot_config', label: 'English', start: '09:00', end: '12:00', flags: ['policy_only'] }] },
    `These columns must stay as they are, the online windows: ${LRI}Online 1 (15:50–17:30)${PDI}; the policy display columns: ${LRI}English (09:00–12:00)${PDI}. Choose other times.`],
]) {
  test(`Generate refused for its times brings the dialog back with the reason: ${code}`, async t => {
    const h = await dialog(t, { times: [saved(1, 'Ramadan')] });
    await h.choose('saved-1');
    await h.click('#twGenAvoidLate');
    await h.generate(refusal('x', 400, code, details));
    assert.deepEqual([h.$('#twGenerateDialog').open, h.chosen(), h.text('twGenError')], [true, 'saved-1', `Nothing was generated. ${words}`]);
    assert.equal(late(h).checked, true, 'as it was left');
    assert.deepEqual(h.told, []);
  });
}

test('times that meet are drawn side by side, and no wider than they need', async t => {
  const h = await open('en');
  t.after(() => h.w.close());
  const at = (...pairs) => h.w.TimetableGenerateTimes.lanes(pairs.map(([from, to]) => ({ from, to }))).map(one => [one.lane, one.of]);
  assert.deepEqual(JSON.parse(JSON.stringify(at([0, 10], [10, 20], [12, 22], [22, 30]))), [[0, 1], [0, 2], [1, 2], [0, 1]]);
  assert.deepEqual(JSON.parse(JSON.stringify(at([0, 10], [2, 4], [5, 12], [11, 13]))), [[0, 2], [1, 2], [1, 2], [0, 2]]);
});

/* "Term setup" ends at this window: the address says what to generate. */
const SETUP = '?generate=1&year=1449&term=1&section=F&programs=AI2,DS';
const offered = (...codes) => h => {
  const label = h.$('input[name="twGenProgramme"]').closest('label');
  codes.forEach(code => {
    const one = label.cloneNode(true);
    one.querySelector('input').value = code;
    label.before(one);
  });
  label.remove();
};
const filled = h => ({
  open: h.$('#twGenerateDialog').open === true, year: h.$('#twGenYear').value, term: h.$('#twGenTerm').value,
  side: h.$('input[name="twGenSection"]:checked').value, programmes: [...h.d.querySelectorAll('input[name="twGenProgramme"]:checked')].map(box => box.value),
});
async function arrive(t, address, before = () => {}) {
  const h = await open('en', { address, before: page => { offered('AI', 'AI2', 'DS')(page); before(page); } });
  t.after(() => { h.w.close(); assert.deepEqual(h.errors, []); });
  return h;
}

test('from "Term setup" the window opens filled in and starts nothing', async t => {
  let times;
  const h = await arrive(t, SETUP, page => { times = page.hold(/\/slot-templates\/$/); });
  assert.deepEqual(filled(h), { open: true, year: '1449', term: '1', side: 'F', programmes: ['AI2', 'DS'] });
  // Said beside the button at once, not when the saved times have come.
  assert.equal(h.$('#twGenSummary').textContent, `${LRI}AI2 + DS${PDI} · Female (F) · Default times`);
  times[0].give({ ok: true, templates: [] });
  await h.rest();
  assert.deepEqual(h.sent, []);
  // The page is read again without opening it again.
  assert.equal(h.w.location.href, 'http://split.test/timetable-workspace/');
  // It is the window of always: Generate sends what it shows.
  h.on(/\/generate-workspace\/$/, refusal('stop here', 500, 'STOP'));
  h.$('#twGenerateForm').dispatchEvent(new h.w.Event('submit', { cancelable: true }));
  await h.rest();
  const [[, body]] = h.sent;
  assert.deepEqual([body.year, body.semester, body.section, body.program].map(String), ['1449', '1', 'F', 'AI2,DS']);
});

test('what the address leaves out or this person cannot have stays as the window has it', async t => {
  const short = await arrive(t, '?generate=1&programs=XX,AI');
  assert.deepEqual(filled(short), { open: true, year: '1448', term: '2', side: 'M', programmes: ['AI'] });
  // The other side's radio is not there for who works on one side only.
  const women = await arrive(t, SETUP.replace('section=F', 'section=M'), page => {
    page.$('input[name="twGenSection"][value="M"]').closest('label').remove();
    page.$('input[name="twGenSection"]').checked = true;
  });
  assert.equal(filled(women).side, 'F');
  // Who may not make a timetable finds no window, and a clean address all the same.
  const reader = await arrive(t, SETUP, page => { page.$('#twNewGroup').hidden = true; });
  assert.deepEqual([filled(reader).open, reader.w.location.search], [false, '']);
});
