/* "Change time" (static/js/timetable-own-time.js): the window both timetable
 * pages open to start a class a few minutes off its regular slot (owner,
 * 2026-12-27). The user gives a start and nothing else, so the class keeps its
 * length; before a save the window says what that start would do.
 *
 * The real module in its real dialog (core/partials/timetable_own_time.html)
 * with the shared controls. The page, the server and the clock are the test's:
 * an answer comes when the test gives it, a pause ends when the test says so.
 * The pages: timetable-own-time-pages.test.cjs. */
const assert = require('node:assert/strict');
const { test } = require('node:test');
const { JSDOM } = require('jsdom');
const { read, settle, plain, inLanguage } = require('./student-groups-harness.cjs');

const copy = value => JSON.parse(JSON.stringify(value));
const row = (id, day, start, end, extra = {}) => ({
  id, board_id: 2, term_section_id: 110, course_code: 'CS112', section: 'S1', day, start_time: start, end_time: end, is_locked: false, ...extra,
});
/* A section's week: Sunday and Tuesday at one time, a lab on Thursday. */
const WEEK = () => [row(10, 'SUN', '09:00', '10:15'), row(11, 'TUE', '09:00', '10:15'), row(12, 'THU', '13:00', '14:40'), row(20, 'MON', '09:00', '10:15', { term_section_id: 120 })];
const DIALOG = 'core/templates/core/partials/timetable_own_time.html';

function page(t, { arabic = false, rows = WEEK(), ...side } = {}) {
  const dom = new JSDOM(`<!doctype html><html lang="${arabic ? 'ar' : 'en'}"><body><button id="origin">class</button>${inLanguage(read(DIALOG), arabic)}</body></html>`,
    { runScripts: 'outside-only', url: 'http://tw.test/' });
  const w = dom.window, d = w.document, errors = [];
  w.addEventListener('error', event => errors.push(event.error));
  t.after(() => { w.close(); assert.deepEqual(errors, []); });
  const h = { w, d, rows, calls: [], saved: [], toasts: [], refusal: '', hold: '', timers: new Map() };
  let last = 0;
  w.setTimeout = run => { h.timers.set(++last, run); return last; };
  w.clearTimeout = id => h.timers.delete(id);
  w.notify = { warning: text => h.toasts.push(plain(text)) };
  for (const name of ['shared-utils', 'ux-controls', 'timetable-slot-config', 'timetable-own-time']) w.eval(read(`static/js/${name}.js`));
  const request = kind => (url, body) => new Promise(resolve => h.calls.push({
    kind, url: url.replace('/ops/tw/placements/', ''), body: copy(body), reply: async value => { resolve(value); await settle(); },
  }));
  h.module = w.TimetableOwnTime;
  h.api = h.module.start({
    rows: () => h.rows,
    regular: p => p.regular_slot || { start: p.start_time, end: p.end_time },
    refusal: () => h.refusal,
    hold: () => h.hold,
    read: request('read'),
    write: request('write'),
    refusalText: code => (code === 'SCENARIO_BUSY' ? 'The page’s own words.' : ''),
    saved: change => h.saved.push({ ...copy(change), p: change.p.id }),
    ...side,
  });
  return h;
}
const el = (h, name) => h.d.getElementById(`ownTime${name}`);
const text = (h, name) => plain(el(h, name).textContent);
const open = (h, p = h.rows[0]) => h.api.open(p, () => h.d.getElementById('origin'));
/* The pause after a key is over. */
const tick = async h => { const due = [...h.timers.values()]; h.timers.clear(); due.forEach(run => run()); await settle(); };
const type = (h, value, event = 'input') => { const field = el(h, 'Start'); if (event === 'input') field.value = value; field.dispatchEvent(new h.w.Event(event, { bubbles: true })); };
const press = (h, key) => el(h, 'Start').dispatchEvent(new h.w.KeyboardEvent('keydown', { key, bubbles: true, cancelable: true }));
const steps = h => [...el(h, 'Steps').querySelectorAll('button')];
const step = (h, offset) => h.d.querySelector(`[data-own-time-step="${offset}"]`).click();
const pressed = h => steps(h).filter(button => button.getAttribute('aria-pressed') === 'true').map(button => plain(button.textContent));
const starts = h => [el(h, 'Start').value, text(h, 'End')];
const shows = (h, name) => [...el(h, name).children].map(child => (child.tagName === 'UL' ? [...child.children].map(line => {
  const icon = line.querySelector('.ux-tone-icon');
  return [icon?.dataset.tone, icon?.getAttribute('aria-label'), plain(line.textContent)].filter(Boolean).join(' | ');
}) : plain(child.textContent)));
const last = h => h.calls.at(-1);
const save = async h => { el(h, 'Form').dispatchEvent(new h.w.Event('submit', { bubbles: true, cancelable: true })); await settle(); };
const isOpen = h => h.w.UXControls.dialog.isOpen(el(h, 'Dialog'));

/* The server's answers (core/services/timetable_own_times.preview_change). */
const COUNTS = { critical: 0, warning: 0, info: 0 };
const item = (severity, issue_kind, extra = {}) => ({ severity, issue_kind, source: 'students', other: null, students: null, blocked_students: null, room: '', teacher: '', ...extra });
const met = (code, extra = {}) => ({ course_code: code, section: 'S1', board_id: 2, board_label: 'Term 2', day: 'SUN', start: '10:30', end: '11:45', ...extra });
const verdict = (items = [], extra = {}) => {
  const counts = { ...COUNTS };
  items.forEach(one => { counts[one.severity] += 1; });
  return { severity: 'ok', items, counts: { ...counts, ...extra }, more: 0 };
};
const changed = (p, start, end, extra = {}) => ({ placement_id: p.id, day: p.day, start: p.start_time, end: p.end_time, new_start: start, new_end: end,
  regular_slot: { start: '09:00', end: '10:15' }, own_section_meeting: false, new: verdict(), gone: verdict(), staying: { ...COUNTS }, ...extra });
const effect = (classes, extra = {}) => ({ ok: true, classes, locked: [], in_break: null,
  moves: classes.map(one => ({ placement_id: one.placement_id, day: one.day, start: one.new_start, end: one.new_end })), ...extra });
const both = (h, start, end, first = {}, extra = {}) => effect([changed(h.rows[0], start, end, first), changed(h.rows[1], start, end)], extra);
const seats = (start, end, outcome, quick = 40) => ({ ok: true, baseline_outcome: { unresolved_courses: quick }, candidates: [{ day: 'SUN', start, end, student_outcome: outcome }] });
const best = (total, parts = {}) => ({ assessed: true, layout: 'tiered', total, high_risk: 0, required: 0, flexible: 0, ...parts });

test('the window opens at the class’s time: its slot, its length, the steps from the slot and the section’s other class at that time', t => {
  const h = page(t);
  assert.equal(open(h), true);
  assert.equal(text(h, 'Title'), 'Change time CS112 S1');
  assert.equal(text(h, 'Sub'), 'Regular slot: Sunday, Tuesday 09:00–10:15. It stays 75 minutes long: the end moves with the start.');
  assert.deepEqual(starts(h), ['09:00', 'Ends 10:15']);
  assert.equal(h.d.activeElement, el(h, 'Start'));
  assert.equal(el(h, 'Steps').getAttribute('aria-label'), 'Minutes from the regular slot');
  assert.deepEqual(steps(h).map(button => [plain(button.textContent), plain(button.getAttribute('aria-label'))].join(' = ')), [
    '−15 = 15 minutes earlier: 08:45', '−10 = 10 minutes earlier: 08:50', '−5 = 5 minutes earlier: 08:55', 'Regular slot = Regular slot: 09:00',
    '+5 = 5 minutes later: 09:05', '+10 = 10 minutes later: 09:10', '+15 = 15 minutes later: 09:15',
  ]);
  assert.deepEqual(pressed(h), ['Regular slot']);
  // The lab on Thursday is at another time: it is no part of this change.
  assert.deepEqual([...el(h, 'Choices').querySelectorAll('label')].map(label => [plain(label.textContent), label.firstChild.checked].join(' ')), ['Sunday, Tuesday together true', 'Sunday only false']);
  assert.deepEqual([shows(h, 'Clashes'), shows(h, 'Seats')], [['This is its time now.'], []]);
  assert.deepEqual([el(h, 'Lock').checked, el(h, 'Save').disabled, h.calls.length, h.timers.size], [false, true, 0, 0]);
});

test('a class with its own time opens at it, its steps still from its regular slot; a class alone at its time has no days to choose', t => {
  const own = { regular_slot: { start: '09:00', end: '10:15' } };
  const h = page(t, { rows: [row(10, 'SUN', '09:10', '10:25', own), row(11, 'TUE', '09:10', '10:25', own), row(13, 'WED', '09:10', '10:25', { regular_slot: { start: '09:20', end: '10:35' } }),
    row(14, 'THU', '09:05', '10:25', own)] });
  open(h);
  assert.equal(text(h, 'Sub'), 'Regular slot: Sunday, Tuesday 09:00–10:15. It stays 75 minutes long: the end moves with the start.');
  assert.deepEqual([starts(h), pressed(h)], [['09:10', 'Ends 10:25'], ['+10']]);
  // Wednesday’s is at that time too, from another column, and Thursday’s starts
  // at another time: not one of them.
  assert.equal(plain(el(h, 'Choices').textContent), 'Sunday, Tuesday togetherSunday only');
  h.w.UXControls.dialog.close(el(h, 'Dialog'));
  open(h, h.rows[2]);
  assert.deepEqual([el(h, 'Scope').hidden, el(h, 'Choices').textContent, pressed(h)], [true, '', ['−10']]);
});

test('a class off the grid is changed from its time now; steps out of the day are not offered', t => {
  const h = page(t, { rows: [row(10, 'SUN', '00:10', '01:25'), row(11, 'MON', '22:35', '23:50')], regular: () => null });
  open(h);
  assert.equal(text(h, 'Sub'), 'Time now: Sunday 00:10–01:25. It stays 75 minutes long: the end moves with the start.');
  assert.equal(el(h, 'Steps').getAttribute('aria-label'), 'Minutes from its time now');
  assert.deepEqual(steps(h).map(button => plain(button.textContent)), ['−10', '−5', 'Time now', '+5', '+10', '+15']);
  h.w.UXControls.dialog.close(el(h, 'Dialog'));
  open(h, h.rows[1]);
  assert.deepEqual(steps(h).map(button => plain(button.textContent)), ['−15', '−10', '−5', 'Time now', '+5'], 'it must end before midnight');
});

test('the end moves with the start, given by a step, an arrow key or typing', t => {
  const h = page(t);
  open(h);
  step(h, -10);
  assert.deepEqual([starts(h), pressed(h)], [['08:50', 'Ends 10:05'], ['−10']]);
  press(h, 'ArrowUp');
  assert.deepEqual([starts(h), pressed(h)], [['08:55', 'Ends 10:10'], ['−5']]);
  press(h, 'ArrowDown');
  press(h, 'ArrowDown');
  press(h, 'ArrowDown');
  press(h, 'ArrowDown');
  assert.deepEqual([starts(h), pressed(h)], [['08:35', 'Ends 09:50'], []]);
  // What is typed stays as typed until the field is left.
  type(h, '9:20');
  assert.deepEqual(starts(h), ['9:20', 'Ends 10:35']);
  type(h, '', 'change');
  assert.equal(el(h, 'Start').value, '09:20');
  type(h, '٠٩٢٥');
  assert.deepEqual(starts(h), ['٠٩٢٥', 'Ends 10:40']);
  assert.equal(el(h, 'Error').hidden, true);
});

test('a time that is none has no end and cannot be saved; what is wrong is said once the field is left', async t => {
  const h = page(t);
  open(h);
  type(h, '9:2');
  await tick(h);
  assert.deepEqual([text(h, 'End'), el(h, 'Error').hidden, el(h, 'Save').disabled, h.calls.length], ['', true, true, 0]);
  type(h, '9:22');
  type(h, '', 'change');
  assert.deepEqual([text(h, 'Error'), el(h, 'Start').getAttribute('aria-invalid'), el(h, 'Start').value], ['Type a time that ends in 0 or 5, such as 09:05.', 'true', '9:22']);
  assert.deepEqual([shows(h, 'Clashes'), shows(h, 'Seats'), pressed(h)], [[], [], []]);
  // Too late in the day is said at once: nothing more to type would mend it.
  type(h, '23:00');
  assert.deepEqual([text(h, 'Error'), text(h, 'End')], ['The class must end before midnight.', '']);
  // The lock alone does not make it a time.
  el(h, 'Lock').click();
  assert.equal(el(h, 'Save').disabled, true);
  await tick(h);
  assert.equal(h.calls.length, 0);
  // An arrow key starts again from the class’s own time.
  press(h, 'ArrowUp');
  assert.deepEqual([starts(h), el(h, 'Error').hidden, el(h, 'Start').hasAttribute('aria-invalid')], [['09:05', 'Ends 10:20'], true, false]);
  // Steps and arrow keys never leave the day.
  type(h, '0:00');
  press(h, 'ArrowDown');
  assert.deepEqual(starts(h), ['0:00', 'Ends 01:15']);
});

test('a start may be typed in the ways a time is written', t => {
  const { typedStart } = page(t).module;
  const at = { '9:20': 560, '09:20': 560, ' 09:20 ': 560, '920': 560, '0920': 560, '٩:٢٠': 560, '٠٩٢٠': 560, '۰۹۲۰': 560, '00:00': 0, '23:55': 1435 };
  for (const [typed, minutes] of Object.entries(at)) assert.equal(typedStart(typed), minutes, typed);
  for (const none of ['', '9', '92', '9:2', '9:22', '0921', '24:00', '9:60', 'nine', '9:20 am', null, undefined]) assert.equal(typedStart(none), null, String(none));
});

test('only the newest start is asked about: its clashes first, then its seats', async t => {
  const h = page(t);
  open(h);
  step(h, -15);
  step(h, -10);
  assert.deepEqual([shows(h, 'Clashes'), h.calls.length], [['Checking what it changes…'], 0], 'a pause first');
  await tick(h);
  assert.deepEqual(h.calls.map(call => [call.kind, call.url, call.body]), [['read', '10/own-time/preview/', { start_time: '08:50', whole_section: true }]]);
  // Two more starts while it is out: only the last of them is asked about, after it.
  step(h, 5);
  await tick(h);
  step(h, 10);
  await tick(h);
  assert.equal(h.calls.length, 1, 'one at a time');
  await h.calls[0].reply(both(h, '08:50', '10:05'));
  assert.deepEqual(shows(h, 'Clashes'), ['Checking what it changes…'], 'the answer for another start is not shown');
  assert.deepEqual(h.calls.map(call => call.body.start_time), ['08:50', '09:10']);
  assert.equal(el(h, 'Save').disabled, true);
  await h.calls[1].reply(both(h, '09:10', '10:25'));
  assert.deepEqual([shows(h, 'Clashes'), shows(h, 'Seats')], [['No new clash'], ['Missing seats: counting…']]);
  assert.equal(el(h, 'Save').disabled, false, 'a save waits for the clashes, not for the seats');
  assert.deepEqual([h.calls.length, last(h).kind, last(h).url, last(h).body], [3, 'read', '10/student-outcome-candidates/?best=1', { candidates: [{ day: 'SUN', start: '09:10', end: '10:25', moves: [
    { placement_id: 10, day: 'SUN', start: '09:10', end: '10:25' }, { placement_id: 11, day: 'TUE', start: '09:10', end: '10:25' }] }] }]);
  await last(h).reply(seats('09:10', '10:25', { best: { before: best(28), after: best(30) }, unresolved_course_delta: 9 }));
  assert.deepEqual(shows(h, 'Seats'), ['Missing seats: 28 → 30 (best seating)']);
  // The seats of a start that is no longer the one typed are not shown either,
  // and those of one that waited for them are not asked for.
  step(h, 15);
  await tick(h);
  await last(h).reply(both(h, '09:15', '10:30'));
  const late = last(h);
  step(h, -5);
  await tick(h);
  await last(h).reply(both(h, '08:55', '10:10'));
  step(h, 5);
  const asked = h.calls.length;
  await late.reply(seats('09:15', '10:30', { best: { before: best(28), after: best(99) } }));
  assert.deepEqual([shows(h, 'Clashes'), shows(h, 'Seats'), h.calls.length], [['Checking what it changes…'], [], asked]);
  // The same for its clashes: 09:10 waits for the answer about 09:05, and is
  // not asked about once another start is typed.
  await tick(h);
  const first = last(h);
  step(h, 10);
  await tick(h);
  step(h, 15);
  await first.reply(both(h, '09:05', '10:20'));
  assert.equal(last(h), first);
  await tick(h);
  assert.equal(last(h).body.start_time, '09:15');
  // Back at its own time there is nothing to ask.
  step(h, 0);
  const before = h.calls.length;
  await tick(h);
  assert.deepEqual([shows(h, 'Clashes'), shows(h, 'Seats'), h.calls.length, el(h, 'Save').disabled], [['This is its time now.'], [], before, true]);
});

test('a choice made while an answer is out is asked about, whatever was typed just before it', async t => {
  const h = page(t);
  open(h);
  step(h, 5);
  await tick(h);
  step(h, 10);
  const typed = [...h.timers.values()];
  const one = el(h, 'Choices').querySelector('input[value="one"]');
  one.checked = true;
  one.dispatchEvent(new h.w.Event('change', { bubbles: true }));
  // The choice is asked for at once, before the pause of the start typed ends.
  const chosen = [...h.timers].filter(([, run]) => !typed.includes(run));
  chosen.forEach(([id, run]) => { h.timers.delete(id); run(); });
  await tick(h);
  await last(h).reply(both(h, '09:05', '10:20'));
  assert.deepEqual(h.calls.map(call => call.body), [{ start_time: '09:05', whole_section: true }, { start_time: '09:10', whole_section: false }]);
});

test('one day alone is asked about at once, and saved alone', async t => {
  const h = page(t);
  open(h);
  step(h, 5);
  await tick(h);
  await last(h).reply(both(h, '09:05', '10:20'));
  const one = el(h, 'Choices').querySelector('input[value="one"]');
  one.checked = true;
  one.dispatchEvent(new h.w.Event('change', { bubbles: true }));
  assert.equal(el(h, 'Save').disabled, true);
  await tick(h);
  assert.deepEqual(last(h).body, { start_time: '09:05', whole_section: false });
  await last(h).reply(effect([changed(h.rows[0], '09:05', '10:20')]));
  await save(h);
  assert.deepEqual(last(h).body, { start_time: '09:05', whole_section: false, lock: false });
});

test('the clashes it brings come first, then those it ends; those that stay are counted', async t => {
  const h = page(t);
  open(h);
  step(h, 15);
  await tick(h);
  await last(h).reply(effect([
    changed(h.rows[0], '09:15', '10:30', {
      new: verdict([item('warning', 'softOverlap', { other: met('MATH102', { day: 'SUN' }), students: 4 }), item('info', 'crossBoardMinor', { other: met('IS201') })]),
      gone: verdict([item('critical', 'time', { other: met('GS104', { start: '08:00', end: '09:15' }), students: 25 })]),
      staying: { critical: 1, warning: 2, info: 5 },
    }),
    changed(h.rows[1], '09:15', '10:30', {
      new: verdict([
        item('critical', 'blocked'),
        item('critical', 'instructor', { teacher: 'Dr A', other: met('CS211', { day: 'TUE', board_id: 8, board_label: 'Term 8' }) }),
        item('critical', 'time', { source: 'h15_effect', other: met('PHYS103', { day: 'TUE' }), students: 60, blocked_students: 31 }),
        item('warning', 'crossBoard', { other: met('AI201', { day: 'TUE', board_id: 8, board_label: 'Term 8' }), students: 1 }),
      ], { warning: 3 }),
      gone: verdict([item('info', 'crossBoardMinor', { other: met('IS201') }), item('info', 'crossBoardMinor', { other: met('IS202') })]),
      staying: { critical: 0, warning: 1, info: 1 },
    }),
  ]));
  assert.deepEqual(shows(h, 'Clashes'), [
    'New clashes: 7', [
      'critical | Blocks publishing | Tue · On a blocked time',
      'critical | Blocks publishing | Instructor clash: Dr A — CS211 S1 (Term 8) · Tue 10:30–11:45',
      'critical | Blocks publishing | Time clash: PHYS103 S1 · Tue 10:30–11:45 · leaves 31 students with no clash-free pair of sections',
      'warning | Lowers quality | Overlap students can route round: MATH102 S1 · Sun 10:30–11:45 · 4 students need both',
      'and 3 more',
    ],
    'Clashes that end: 1', ['ok | Time clash: GS104 S1 · Sun 08:00–09:15 · 25 students need both'],
    'Clashes that stay: 4', 'Possible overlaps with other boards: 1 new, 2 end',
  ]);
  assert.equal(el(h, 'Save').disabled, false, 'no clash refuses a change of time');
});

test('what else a start means: another column, a regular slot, the midday break, a locked class; a time the section already has cannot be saved', async t => {
  const h = page(t);
  open(h);
  const says = async (start, answer) => {
    type(h, start);
    await tick(h);
    await last(h).reply(answer);
    const shown = shows(h, 'Clashes');
    if (last(h).url.includes('student-outcome')) await last(h).reply(null);
    return shown;
  };
  const [sun] = h.rows;
  assert.deepEqual(await says('10:20', effect([changed(sun, '10:20', '11:35', { regular_slot: { start: '10:30', end: '11:45' } })])),
    ['No new clash', 'It is drawn in the column 10:30–11:45']);
  assert.deepEqual(await says('10:30', effect([changed(sun, '10:30', '11:45', { regular_slot: null })])),
    ['No new clash', 'This is a regular slot of the timetable: 10:30–11:45']);
  assert.deepEqual(await says('11:40', effect([changed(sun, '11:40', '12:55', { regular_slot: { start: '10:50', end: '12:05' } })], { in_break: ['11:30', '13:00'], locked: [{ day: 'TUE', start: '09:00' }] })),
    ['No new clash', 'It is drawn in the column 10:50–12:05', 'It starts in the midday break 11:30–13:00', 'Locked, so its time stays: Tuesday']);
  assert.equal(el(h, 'Save').disabled, false);
  assert.deepEqual(await says('13:05', effect([changed(sun, '13:05', '14:20', { own_section_meeting: true })])),
    ['Another meeting of this section is at this time.', 'No new clash']);
  assert.equal(el(h, 'Save').disabled, true, 'the one time the server refuses');
});

test('what a start changes is said by one line outside the part that scrolls, each result once', async t => {
  const h = page(t);
  const line = el(h, 'Status'), body = h.d.querySelector('.ux-dialog-body');
  assert.deepEqual([...h.d.querySelectorAll('[role="status"], [aria-live]')].map(node => node.id), ['ownTimeStatus']);
  assert.deepEqual([body.contains(line), line.className, body.getAttribute('tabindex')], [false, 'visually-hidden', '-1']);
  const said = [];
  new h.w.MutationObserver(() => said.push(plain(line.textContent))).observe(line, { childList: true, characterData: true, subtree: true });
  const heard = async () => { await settle(); return said.splice(0); };
  open(h);
  assert.deepEqual(await heard(), ['This is its time now']);
  step(h, -10);
  await settle();
  step(h, 10);
  assert.deepEqual(await heard(), ['Checking what it changes…'], 'another start, the same words: not said again');
  await tick(h);
  const { new: fresh, gone } = { new: verdict([item('critical', 'blocked')]), gone: verdict([item('critical', 'time', { other: met('GS104'), students: 25 })]) };
  await last(h).reply(both(h, '09:10', '10:25', { new: fresh, gone }, { in_break: ['10:15', '11:00'], locked: [{ day: 'TUE', start: '09:00' }] }));
  assert.deepEqual(await heard(), ['New clashes: 1. Clashes that end: 1. It starts in the midday break 10:15–11:00. Locked, so its time stays: Tuesday'], 'every line but the lists');
  await last(h).reply(seats('09:10', '10:25', { best: { before: best(28), after: best(30, { required: 30 }) } }));
  assert.deepEqual(await heard(), ['Missing seats: 28 → 30 (best seating). required 0 → 30']);
  type(h, 'x');
  assert.deepEqual(await heard(), ['']);
  step(h, 5);
  await tick(h);
  await last(h).reply(both(h, '09:05', '10:20', { own_section_meeting: true }));
  await last(h).reply(null);
  assert.deepEqual(await heard(), ['Checking what it changes…', 'Another meeting of this section is at this time. No new clash', 'The missing seats could not be counted']);
  step(h, 15);
  await tick(h);
  await last(h).reply(null);
  assert.deepEqual(await heard(), ['Checking what it changes…', 'What this time changes could not be checked. Try again']);
});

test('the missing seats: the best seating when it is proven, else the quick one; worse is marked, also when only the at-risk students lose', t => {
  const { seatsHtml } = page(t).module;
  const said = (outcome, quick) => {
    const html = String(seatsHtml({ student_outcome: outcome }, { unresolved_courses: quick }));
    return [/data-tone="(\w+)"/.exec(html)?.[1] || '', plain(html.replace(/<\/p>/g, ' / ').replace(/<[^>]*>/g, ''))];
  };
  assert.deepEqual(said({ best: { before: best(35, { high_risk: 4, required: 22, flexible: 9 }), after: best(28, { high_risk: 4, required: 15, flexible: 9 }) } }),
    ['ok', 'Missing seats: 35 → 28 (best seating) / at-risk 4 → 4 · required 22 → 15 · flexible 9 → 9 /']);
  assert.deepEqual(said({ best: { before: best(20, { high_risk: 1, flexible: 19 }), after: best(18, { high_risk: 2, flexible: 16 }) } }),
    ['warning', 'Missing seats: 20 → 18 (best seating) / at-risk 1 → 2 · flexible 19 → 16 /']);
  assert.deepEqual(said({ best: { before: best(5, { required: 5 }), after: best(5, { required: 5 }) } }), ['', 'Missing seats: 5 → 5 (best seating) / required 5 → 5 /']);
  // One of the two is not proven: both numbers are the quick seating’s.
  assert.deepEqual(said({ best: { before: best(5, { required: 5 }), after: { assessed: false } }, unresolved_course_delta: 3 }, 1200), ['warning', 'Missing seats: 1,200 → 1,203 (quick seating; the best is unknown) /']);
  assert.deepEqual(said({ unresolved_course_delta: -2 }, 12), ['ok', 'Missing seats: 12 → 10 (quick seating; the best is unknown) /']);
  assert.equal(plain(String(seatsHtml(undefined, null)).replace(/<[^>]*>/g, '')), 'The missing seats could not be counted.');
});

test('an answer that does not come: said, asked again on request, and the time can still be saved', async t => {
  const h = page(t);
  open(h);
  step(h, 10);
  await tick(h);
  await last(h).reply(null);
  assert.deepEqual([shows(h, 'Clashes'), shows(h, 'Seats')], [['What this time changes could not be checked. Try again'], []]);
  assert.equal(el(h, 'Save').disabled, false);
  h.d.querySelector('[data-own-time-retry]').click();
  assert.deepEqual([shows(h, 'Clashes'), el(h, 'Save').disabled, h.d.activeElement === el(h, 'Start')], [['Checking what it changes…'], true, true]);
  await tick(h);
  assert.deepEqual([h.calls.length, last(h).body], [2, { start_time: '09:10', whole_section: true }]);
  await last(h).reply(both(h, '09:10', '10:25'));
  await last(h).reply({ ok: true, candidates: [{ day: 'SUN', start: '10:30', student_outcome: { unresolved_course_delta: 0 } }] });
  assert.deepEqual(shows(h, 'Seats'), ['The missing seats could not be counted.'], 'not another time’s number');
});

test('a save sends the start alone, closes the window and tells the page', async t => {
  const h = page(t);
  open(h);
  step(h, 10);
  await tick(h);
  await last(h).reply(both(h, '09:10', '10:25'));
  await save(h);
  assert.deepEqual([last(h).kind, last(h).url, last(h).body], ['write', '10/own-time/', { start_time: '09:10', whole_section: true, lock: false }]);
  assert.deepEqual([text(h, 'Note'), el(h, 'Save').disabled, h.d.activeElement === el(h, 'Start'), isOpen(h)], ['Saving…', true, true, true]);
  // Once more while it is out: nothing is sent twice.
  await save(h);
  assert.equal(h.calls.filter(call => call.kind === 'write').length, 1);
  const placements = h.rows.slice(0, 2).map(p => ({ ...p, start_time: '09:10', end_time: '10:25' }));
  await last(h).reply({ data: { ok: true, placement: placements[0], placements, before: ['b'], after: ['a'] } });
  assert.equal(isOpen(h), false);
  assert.equal(h.d.activeElement.id, 'origin', 'the keyboard goes back to where it was');
  assert.deepEqual(h.saved.map(({ p, lock, words, data }) => [p, lock, plain(words), data.before, data.after]), [[10, false, 'New time: Sunday, Tuesday 09:10–10:25.', ['b'], ['a']]]);
});

test('the lock can be put with the new time, or alone', async t => {
  const h = page(t);
  open(h);
  el(h, 'Lock').click();
  assert.equal(el(h, 'Save').disabled, false, 'its time now, locked');
  await save(h);
  assert.deepEqual(last(h).body, { start_time: '09:00', whole_section: true, lock: true });
  await last(h).reply({ data: { placement: h.rows[0], placements: [h.rows[0]], before: [], after: [] } });
  assert.deepEqual(h.saved.map(({ lock, words }) => [lock, plain(words)]), [[true, 'New time: Sunday 09:00–10:15. Locked.']]);
  // The next class starts from the beginning: no lock, no error, nothing typed.
  open(h);
  assert.equal(el(h, 'Lock').checked, false);
  el(h, 'Lock').click();
  type(h, 'x');
  type(h, '', 'change');
  assert.equal(el(h, 'Error').hidden, false);
  h.w.UXControls.dialog.close(el(h, 'Dialog'));
  open(h, h.rows[2]);
  assert.deepEqual([el(h, 'Lock').checked, starts(h), el(h, 'Error').hidden, el(h, 'Alert').hidden], [false, ['13:00', 'Ends 14:40'], true, true]);
});

test('a refused save says why and keeps the window, or says it on the page when the window is gone', async t => {
  const h = page(t);
  open(h);
  step(h, 10);
  await tick(h);
  await last(h).reply(both(h, '09:10', '10:25'));
  const words = {
    PLACEMENT_DUPLICATE: 'Another meeting of this section is at this time.', VALIDATION_PLACEMENT: 'A class cannot start at this time.',
    NOT_FOUND: 'This class is no longer in the timetable.', SCENARIO_BUSY: 'The page’s own words.', SOMETHING_ELSE: 'The new time was not saved.', '': 'The new time was not saved.',
  };
  for (const [code, said] of Object.entries(words)) {
    await save(h);
    await last(h).reply({ code });
    assert.deepEqual([text(h, 'Alert'), el(h, 'Alert').hidden, isOpen(h), el(h, 'Save').disabled], [said, false, true, false], code);
  }
  step(h, 5);
  assert.equal(el(h, 'Alert').hidden, true, 'another start: the refusal was of the last one');
  step(h, 10);
  await tick(h);
  await last(h).reply(both(h, '09:10', '10:25'));
  await save(h);
  h.w.UXControls.dialog.close(el(h, 'Dialog'));
  await last(h).reply({ code: 'NOT_FOUND' });
  assert.deepEqual([h.toasts, h.saved], [['This class is no longer in the timetable.'], []]);
  // Saved after the window was closed: the page still hears of it.
  open(h);
  el(h, 'Lock').click();
  await save(h);
  h.w.UXControls.dialog.close(el(h, 'Dialog'));
  // By then it is open for another class: that one stays.
  open(h, h.rows[2]);
  await last(h).reply({ data: { placement: h.rows[0], placements: [h.rows[0]], before: [], after: [] } });
  assert.deepEqual([h.saved.length, isOpen(h), starts(h)], [1, true, ['13:00', 'Ends 14:40']]);
});

test('while the window is open the page’s hold, a refusal or a change of the class stops the save, in words', async t => {
  const h = page(t);
  open(h);
  step(h, 10);
  await tick(h);
  await last(h).reply(both(h, '09:10', '10:25'));
  const now = () => { h.api.sync(); return [el(h, 'Save').disabled, text(h, 'Note')]; };
  assert.deepEqual(now(), [false, '']);
  h.hold = 'Wait for the current operation to finish.';
  assert.deepEqual(now(), [true, h.hold]);
  h.hold = '';
  h.refusal = 'This section is locked.';
  assert.deepEqual(now(), [true, h.refusal]);
  h.refusal = '';
  const gone = 'This class changed while the window was open. Close it and open it again.';
  const [sun, ...others] = h.rows;
  for (const change of [{ start_time: '10:30' }, { end_time: '10:20' }, { day: 'MON' }, { is_locked: true }, { shared_with_other_scenario: true }]) {
    h.rows = [{ ...sun, ...change }, ...others];
    assert.deepEqual(now(), [true, gone], JSON.stringify(change));
  }
  h.rows = others;
  assert.deepEqual(now(), [true, gone], 'removed');
  h.rows = [{ ...sun, room: 'R9' }, ...others];
  assert.deepEqual(now(), [false, ''], 'its room is no part of this');
  await save(h);
  assert.equal(last(h).kind, 'write');
});

test('a class whose time cannot change here opens nothing; closing the window drops what was asked', async t => {
  const h = page(t);
  h.refusal = 'This section is locked.';
  assert.deepEqual([open(h), isOpen(h)], [false, false]);
  h.refusal = '';
  assert.equal(open(h, row(1, 'SUN', '', '')), false);
  assert.equal(open(h, row(1, 'SUN', '10:00', '09:00')), false);
  open(h);
  step(h, 10);
  h.w.UXControls.dialog.close(el(h, 'Dialog'));
  await tick(h);
  assert.equal(h.calls.length, 0);
  // Closed while its clashes, and then while its seats, are out: they come to nothing.
  for (const after of [0, 1]) {
    open(h);
    step(h, 10);
    await tick(h);
    if (after) await last(h).reply(both(h, '09:10', '10:25'));
    h.w.UXControls.dialog.close(el(h, 'Dialog'));
    const asked = h.calls.length;
    await last(h).reply(after ? seats('09:10', '10:25', { unresolved_course_delta: 1 }) : both(h, '09:10', '10:25'));
    assert.deepEqual([h.calls.length, isOpen(h)], [asked, false]);
  }
  h.api.sync();
  // A page without the dialog has no window to start.
  el(h, 'Dialog').remove();
  assert.equal(h.module.start({}), null);
});

test('under the time of a class with its own: its regular slot, and that an Optimise puts it back when it will', t => {
  const { slotNote } = page(t).module;
  const words = p => { const note = slotNote(p); return note && plain(String(note).replace(/<[^>]*>/g, '')); };
  const own = goes_back => row(10, 'SUN', '09:10', '10:25', { regular_slot: { start: '09:00', end: '10:15', goes_back } });
  assert.equal(words(own(true)), 'Regular slot 09:00–10:15 · Not locked: the next Optimise puts it back in its regular slot.');
  // Kept, though it is not locked itself: another class of its section is.
  assert.equal(words(own(false)), 'Regular slot 09:00–10:15');
  assert.deepEqual([words(row(10, 'SUN', '09:00', '10:15')), words(null)], [null, null]);
});

test('in Arabic the window speaks Arabic, and every time and code keeps its own direction', async t => {
  const h = page(t, { arabic: true });
  open(h);
  assert.equal(text(h, 'Title'), 'تغيير الوقت CS112 S1');
  assert.equal(el(h, 'Title').querySelector('bdi').textContent, 'CS112 S1', 'one run: never “S1 CS112”');
  assert.equal(text(h, 'Sub'), 'الفترة الأصلية: الأحد، الثلاثاء 09:00–10:15. تبقى مدته 75 دقيقة: تتحرك النهاية مع البداية.');
  assert.equal(plain(steps(h)[1].getAttribute('aria-label')), 'أبكر بـ 10 دقائق: 08:50');
  assert.equal(plain(steps(h)[6].getAttribute('aria-label')), 'متأخر بـ 15 دقيقة: 09:15');
  assert.equal(plain(el(h, 'Choices').textContent), 'الأحد، الثلاثاء معاًالأحد فقط');
  assert.equal(plain(el(h, 'Save').textContent), 'حفظ');
  step(h, -10);
  assert.equal(text(h, 'End'), 'ينتهي 10:05');
  await tick(h);
  await last(h).reply(both(h, '08:50', '10:05', {
    new: verdict([item('critical', 'time', { other: met('MATH102'), students: 25 }), item('warning', 'roomElsewhere', { room: 'R101', other: met('AI201', { board_id: 8, board_label: 'Term 8' }) })], { warning: 3 }),
  }));
  await last(h).reply(seats('08:50', '10:05', { best: { before: best(28, { high_risk: 2, flexible: 26 }), after: best(29, { high_risk: 2, flexible: 27 }) } }));
  assert.deepEqual([shows(h, 'Clashes'), shows(h, 'Seats')], [[
    'تعارضات جديدة: 4', ['critical | يمنع النشر | تعارض زمني: MATH102 S1 · الأحد 10:30–11:45 · 25 طالباً يحتاجون كليهما',
      'warning | يُضعف الجودة | القاعة محجوزة في لوحة أخرى: R101 — AI201 S1 (Term 8) · الأحد 10:30–11:45', 'وبندان آخران'],
  ], ['المقاعد الناقصة: 28 ← 29 (أفضل توزيع)', 'المعرضون للخطر 2 ← 2 · المرنة 26 ← 27']]);
  for (const time of el(h, 'Clashes').querySelectorAll('bdi[dir="ltr"]')) assert.match(time.textContent, /^\d\d:\d\d–\d\d:\d\d$/);
  await save(h);
  await last(h).reply({ data: { placement: { ...h.rows[0], start_time: '08:50', end_time: '10:05' }, placements: h.rows.slice(0, 2), before: [], after: [] } });
  assert.equal(h.saved[0].words, 'الوقت الجديد: الأحد، الثلاثاء \u206608:50–10:05\u2069.');
});

test('what the pages say before and after an Optimise counts the classes', t => {
  const en = page(t).module.WORDS;
  assert.match(en.beforeRun(1), /^1 class has a changed time and is not locked\. Optimise puts it back/);
  assert.match(en.beforeRun(3), /^3 classes have a changed time and are not locked\. Optimise puts them back/);
  assert.match(en.afterRun(1), /^1 class with a changed time was not locked: it went back/);
  assert.match(en.afterRun(2), /^2 classes with a changed time were not locked: they went back/);
  const ar = page(t, { arabic: true }).module.WORDS;
  assert.deepEqual([ar.beforeRun(3).includes(': 3.'), ar.afterRun(3).includes(': 3.')], [true, true]);
  // Both languages say the same things.
  assert.deepEqual(Object.keys(ar).sort(), Object.keys(en).sort());
});
