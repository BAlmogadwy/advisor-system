/* Block slots on both timetable pages (scenario.blocked_slots): one cell, a
 * whole day and a whole period. The real page scripts and templates run in
 * jsdom; the blocked-slots answers block as the server does
 * (tw_blocked_slots_view), and nothing reaches an application database. */
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const { JSDOM } = require('jsdom');

const root = path.join(__dirname, '../..');
const read = file => fs.readFileSync(path.join(root, file), 'utf8');
const settle = async () => { for (let i = 0; i < 6; i++) await new Promise(resolve => setImmediate(resolve)); };
const wait = async condition => { for (let i = 0; i < 300; i++) { if (condition()) return; await settle(); } assert.fail('UI did not settle'); };
// The page keeps reading after its last visible change: let it finish before the window closes.
const quiesce = async requests => {
  for (let i = 0; i < 100; i++) {
    const seen = requests.length;
    await settle(); await settle();
    if (requests.length === seen) return;
  }
};
const deferred = () => { let resolve; const promise = new Promise(done => { resolve = done; }); return { promise, resolve }; };
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const strip = html => html.replace(/<script[\s\S]*?<\/script>/g, '').replace(/{%[\s\S]*?%}/g, '').replace(/{{[\s\S]*?}}/g, '');

const DAYS = ['SUN', 'MON', 'TUE', 'WED', 'THU'];
const LECTURES = [{ label: '09:00-10:15', start: '09:00', end: '10:15' }, { label: '10:30-11:45', start: '10:30', end: '11:45' }];
// A lab column shares 09:00 with a lecture; the evening window is online only.
const LABS = [{ label: 'Lab 1', start: '09:00', end: '10:40' }, { label: 'Online 1', start: '15:50', end: '17:30', online_only: true }];
const STARTS = ['09:00', '10:30', '15:50'];

/* The server's answer to a write: a cell toggles; a scope blocks or unblocks
   its cells (every column start of the day, or the start on every day), as
   `blocked` says, else by whether it is blocked in full. `occupied` (a count,
   or a count by write) is the scenario's meetings in the written cells. */
function serverWrite(state, body, occupied) {
  const has = (day, start) => state.blocked.some(row => row.day === day && row.start === start);
  const meetings = typeof occupied === 'function' ? occupied(body) : occupied;
  if (!body.scope) {
    const now = !has(body.day, body.start);
    state.blocked = now
      ? [...state.blocked, { day: body.day, start: body.start }]
      : state.blocked.filter(row => !(row.day === body.day && row.start === body.start));
    return { ok: true, day: body.day, start: body.start, blocked: now, occupied: meetings, blocked_slots: state.blocked };
  }
  const cells = body.scope === 'day' ? STARTS.map(start => [body.day, start]) : DAYS.map(day => [day, body.start]);
  const want = typeof body.blocked === 'boolean' ? body.blocked : !cells.every(([day, start]) => has(day, start));
  const before = state.blocked.length;
  if (want) state.blocked = [...state.blocked, ...cells.filter(([day, start]) => !has(day, start)).map(([day, start]) => ({ day, start }))];
  else state.blocked = state.blocked.filter(row => !cells.some(([day, start]) => row.day === day && row.start === start));
  return {
    ok: true, scope: body.scope, blocked: want, changed: Math.abs(state.blocked.length - before), occupied: meetings,
    cells: cells.map(([day, start]) => ({ day, start })), blocked_slots: state.blocked,
  };
}

/* ── Split view ── */

async function splitPage(t, { blocked = [], hold = null, occupied = 0, arabic = false } = {}) {
  const dom = new JSDOM(strip(read('core/templates/core/timetable_workspace_split.html')),
    { runScripts: 'outside-only', url: 'http://split.test/', pretendToBeVisual: true });
  const w = dom.window, d = w.document, requests = [], notices = [], errors = [];
  const state = { blocked: [...blocked] };
  const board = { id: 2, label: 'Board', nominal_term: 1, primary_count: 1, placement_count: 1 };
  const placement = { id: 10, board_id: 2, term_section_id: 110, course_code: 'AI10', course_key: 'AI10', course_name: 'Course',
    section: 'S1', day: 'SUN', start_time: '10:30', end_time: '11:45', room: 'R1', is_locked: false };
  const boardData = () => ({ board, placements: [placement], effective_slot_config: LECTURES, effective_lab_slot_config: LABS });
  w.addEventListener('error', event => errors.push(event.error));
  t.after(async () => { await quiesce(requests); w.close(); assert.deepEqual(errors, []); });
  Object.assign(w, { LANGUAGE_CODE: arabic ? 'ar' : 'en', djCsrfToken: 'audit', INITIAL_SCENARIO: '', INITIAL_BOARD: '', DEFAULT_YEAR: '1448', DEFAULT_TERM: '1' });
  w.esc = esc;
  w.notify = Object.fromEntries(['success', 'warning', 'error', 'info'].map(kind => [kind, message => notices.push({ kind, message })]));
  w.console.error = () => {};
  w.matchMedia = () => ({ matches: false });
  w.HTMLElement.prototype.scrollIntoView = () => {};
  w.fetch = async (url, options = {}) => {
    requests.push({ url, options });
    let body;
    if (url.endsWith('/blocked-slots/')) {
      const sent = JSON.parse(options.body);
      if (hold) await hold(sent);
      body = serverWrite(state, sent, occupied);
    } else if (url.startsWith('/ops/tw/scenarios/?')) body = { scenarios: [] };
    else if (url === '/ops/tw/boards/2/') body = boardData();
    else if (url.startsWith('/ops/tw/boards/?')) body = { boards: [board] };
    else if (url.endsWith('/conflicts/')) body = { overlaps: [], instructor_clashes: [], room_clashes: [] };
    else if (url.includes('/plan-lens/')) body = { plan_lens: { plans: [], courses: {}, sections: {} } };
    else body = { ok: true, candidates: [], instructors: [], summary: {} };
    return { ok: true, status: 200, headers: { get: () => null }, json: async () => body };
  };
  // base.html loads shared-utils.js first; the page loads its modules before its own script.
  for (const file of ['shared-utils.js', 'timetable-meeting-policy.js', 'timetable-slot-config.js', 'timetable-section-teacher.js', 'timetable-programme-mark.js', 'timetable-said.js']) {
    w.eval(read(`static/js/${file}`));
  }
  w.eval(read('static/js/page-timetable-workspace-split.js') + '\n;globalThis.__blockAudit = { S, DRAWER };');
  await settle();
  const { S, DRAWER } = w.__blockAudit;
  S.scenarioId = 1;
  S.scenarioMeta = { id: 1, status: 'draft', blocked_slots: state.blocked, effective_slot_config: LECTURES, effective_lab_slot_config: LABS };
  S.boards = [board];
  S.cols = 1; S.rows = 1;
  S.panes[0].boardId = 2; S.panes[0].boardData = boardData();
  w.renderPane(0);
  const pane = () => d.querySelector('.tws-pane[data-idx="0"]');
  const day = (name, grid = '.lect-grid') => pane().querySelector(`${grid} [data-block-day="${name}"]`);
  const period = (start, grid = '.lect-grid') => pane().querySelector(`${grid} [data-block-start="${start}"]`);
  const cell = (dayName, start, grid = '.lect-grid') => pane().querySelector(`${grid} .cell[data-day="${dayName}"][data-start="${start}"]`);
  const writes = () => requests.filter(row => row.url.endsWith('/blocked-slots/')).map(row => JSON.parse(row.options.body));
  return { w, d, S, DRAWER, state, notices, requests, pane, day, period, cell, writes };
}

test('split: outside block mode the day names and period numbers are plain labels that write nothing', async t => {
  const h = await splitPage(t);
  for (const head of [h.day('SUN'), h.period('09:00')]) {
    assert.equal(head.getAttribute('role'), null);
    assert.equal(head.hasAttribute('tabindex'), false);
    head.click();
    head.dispatchEvent(new h.w.KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }));
  }
  await settle();
  assert.deepEqual(h.writes(), []);
  // Block mode on, then off: toggle buttons, then plain labels again.
  h.w.toggleBlockMode();
  assert.equal(h.day('SUN').getAttribute('role'), 'button');
  assert.equal(h.day('SUN').tabIndex, 0);
  assert.equal(h.day('SUN').getAttribute('aria-pressed'), 'false');
  assert.equal(h.day('SUN').getAttribute('aria-label'), 'Whole day: Sun');
  assert.equal(h.period('10:30').getAttribute('aria-label'), 'Whole period: 10:30–11:45');
  assert.equal(h.period('10:30').title, 'Block 10:30–11:45 on every day');
  h.w.toggleBlockMode();
  assert.equal(h.day('SUN').getAttribute('role'), null);
  assert.equal(h.day('SUN').hasAttribute('tabindex'), false);
  assert.equal(h.period('10:30').hasAttribute('title'), false);
});

test('split: a day name blocks the whole day in every grid, and a second click unblocks it', async t => {
  const h = await splitPage(t);
  h.w.toggleBlockMode();
  h.day('SUN').click();
  await wait(() => h.day('SUN')?.classList.contains('blocked-all'));
  assert.deepEqual(h.writes(), [{ scope: 'day', day: 'SUN', blocked: true }]);
  assert.equal(h.day('SUN').getAttribute('aria-pressed'), 'true');
  assert.equal(h.day('SUN').title, 'Unblock all of Sun');
  assert.equal(h.day('SUN', '.lab-grid').classList.contains('blocked-all'), true);
  // Every empty cell of the day is drawn blocked, the lab grid's and its evening window included.
  assert.equal(h.cell('SUN', '09:00').classList.contains('blocked'), true);
  assert.equal(h.cell('SUN', '15:50', '.lab-grid').classList.contains('blocked'), true);
  assert.equal(h.cell('MON', '09:00').classList.contains('blocked'), false);
  assert.equal(h.period('09:00').classList.contains('blocked-all'), false);
  assert.equal(h.notices.at(-1).message, 'Sun blocked — the planner will not use it.');
  h.day('SUN').click();
  await wait(() => !h.day('SUN').classList.contains('blocked-all'));
  assert.deepEqual(h.writes()[1], { scope: 'day', day: 'SUN', blocked: false });
  assert.deepEqual(h.state.blocked, []);
  assert.equal(h.notices.at(-1).message, 'Sun unblocked.');
});

test('split: a period number blocks its start on every day, and the lab row with that start follows', async t => {
  const h = await splitPage(t);
  h.w.toggleBlockMode();
  h.period('09:00').click();
  await wait(() => h.period('09:00')?.classList.contains('blocked-all'));
  assert.deepEqual(h.writes(), [{ scope: 'period', start: '09:00', blocked: true }]);
  assert.deepEqual(h.state.blocked.map(row => row.day), DAYS);
  assert.equal(h.period('09:00', '.lab-grid').classList.contains('blocked-all'), true);
  assert.equal(h.period('10:30').classList.contains('blocked-all'), false);
  assert.equal(h.day('SUN').classList.contains('blocked-all'), false);
  assert.equal(h.notices.at(-1).message, '09:00–10:15 blocked on every day.');
});

test('split: a day blocked in full is hatched and says so outside block mode', async t => {
  // Tuesday has its lecture periods blocked, not its evening window: it is not blocked in full.
  const h = await splitPage(t, { blocked: [...STARTS.map(start => ({ day: 'THU', start })), { day: 'TUE', start: '09:00' }, { day: 'TUE', start: '10:30' }] });
  assert.equal(h.day('THU').classList.contains('blocked-all'), true);
  assert.equal(h.day('TUE').classList.contains('blocked-all'), false);
  assert.equal(h.day('TUE', '.lab-grid').classList.contains('blocked-all'), false);
  assert.equal(h.day('THU').title, 'Thu is blocked');
  assert.equal(h.day('THU').getAttribute('role'), null);
  assert.equal(h.day('WED').classList.contains('blocked-all'), false);
  assert.equal(h.day('WED').hasAttribute('title'), false);
  // In block mode it is a pressed toggle that unblocks.
  h.w.toggleBlockMode();
  assert.equal(h.day('THU').getAttribute('aria-pressed'), 'true');
  h.day('THU').click();
  await wait(() => h.day('THU') && !h.day('THU').classList.contains('blocked-all'));
  assert.deepEqual(h.writes(), [{ scope: 'day', day: 'THU', blocked: false }]);
  assert.equal(h.notices.at(-1).message, 'Thu unblocked.');
});

test('split: Enter or Space on a day name or period number blocks it, and presses while it saves send nothing more', async t => {
  const gate = deferred();
  let first = true;
  const h = await splitPage(t, { hold: () => { if (first) { first = false; return gate.promise; } return null; } });
  h.w.toggleBlockMode();
  const press = (head, key) => head.dispatchEvent(new h.w.KeyboardEvent('keydown', { key, bubbles: true, cancelable: true }));
  const mon = h.day('MON');
  press(mon, 'Enter');
  await settle();
  assert.deepEqual(h.writes(), [{ scope: 'day', day: 'MON', blocked: true }]);
  press(mon, 'Enter'); press(mon, ' '); mon.click();
  await settle();
  assert.equal(h.writes().length, 1);
  gate.resolve();
  await wait(() => h.day('MON')?.classList.contains('blocked-all'));
  await quiesce(h.requests);
  assert.deepEqual(h.writes(), [{ scope: 'day', day: 'MON', blocked: true }]);
  assert.equal(h.notices.filter(row => row.kind === 'success').length, 1);
  press(h.period('10:30'), ' ');
  await wait(() => h.period('10:30')?.classList.contains('blocked-all'));
  assert.deepEqual(h.writes().at(-1), { scope: 'period', start: '10:30', blocked: true });
});

test('split: a day name or period number pressed from the keyboard keeps the focus when the panes are drawn again', async t => {
  const h = await splitPage(t);
  h.w.toggleBlockMode();
  // The lab table's Tuesday: the focus comes back there, not to the lecture table's.
  h.day('TUE', '.lab-grid').focus();
  h.day('TUE', '.lab-grid').dispatchEvent(new h.w.KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }));
  await wait(() => h.day('TUE', '.lab-grid')?.classList.contains('blocked-all'));
  await quiesce(h.requests);
  assert.equal(h.d.activeElement, h.day('TUE', '.lab-grid'));
  h.period('10:30').focus();
  h.period('10:30').dispatchEvent(new h.w.KeyboardEvent('keydown', { key: ' ', bubbles: true, cancelable: true }));
  await wait(() => h.period('10:30')?.classList.contains('blocked-all'));
  await quiesce(h.requests);
  assert.equal(h.d.activeElement, h.period('10:30'));
  // A mouse click leaves the focus where the page puts it.
  h.d.activeElement.blur();
  h.day('WED').click();
  await wait(() => h.day('WED')?.classList.contains('blocked-all'));
  await quiesce(h.requests);
  assert.notEqual(h.d.activeElement, h.day('WED'));
});

test('split: cell and whole-day writes run one at a time, in click order', async t => {
  const gate = deferred();
  let first = true;
  const h = await splitPage(t, { hold: () => { if (first) { first = false; return gate.promise; } return null; } });
  h.w.toggleBlockMode();
  h.cell('TUE', '09:00').click();
  h.day('WED').click();
  await settle();
  assert.deepEqual(h.writes(), [{ day: 'TUE', start: '09:00' }]);
  gate.resolve();
  await wait(() => h.day('WED')?.classList.contains('blocked-all'));
  assert.deepEqual(h.writes(), [{ day: 'TUE', start: '09:00' }, { scope: 'day', day: 'WED', blocked: true }]);
  // The page keeps the last answer, which holds both.
  const kept = h.S.scenarioMeta.blocked_slots.map(row => `${row.day}|${row.start}`);
  assert.ok(kept.includes('TUE|09:00'));
  assert.ok(STARTS.every(start => kept.includes(`WED|${start}`)));
});

test('split: blocking a day with meetings in it says how many stay flagged, and reads the boards again', async t => {
  const h = await splitPage(t, { occupied: 2 });
  const boardLists = () => h.requests.filter(row => row.url.startsWith('/ops/tw/boards/?')).length;
  const listsBefore = boardLists();
  h.w.toggleBlockMode();
  h.day('SUN').click();
  await wait(() => h.notices.some(row => row.kind === 'success'));
  assert.equal(h.notices.at(-1).message,
    'Sun blocked — the planner will not use it. 2 meetings already there show “On a blocked time” until they are moved.');
  await wait(() => boardLists() > listsBefore);
  await quiesce(h.requests);
  h.day('SUN').click();
  await wait(() => h.notices.filter(row => row.kind === 'success').length === 2);
  assert.equal(h.notices.at(-1).message, 'Sun unblocked.');
});

test('split: in Arabic the words are Arabic and the times stay in order', async t => {
  const h = await splitPage(t, { arabic: true });
  h.w.toggleBlockMode();
  assert.equal(h.day('SUN').getAttribute('aria-label'), 'اليوم كاملاً: الأحد');
  h.day('SUN').click();
  await wait(() => h.notices.some(row => row.kind === 'success'));
  assert.equal(h.notices.at(-1).message, 'تم حجب يوم الأحد — لن يستخدمه المخطِّط.');
});

test('split: the English table has day names to block but no periods of its own', async t => {
  const h = await splitPage(t);
  const english = { id: 20, board_id: 2, term_section_id: 120, course_code: 'ENG101', course_key: 'ENG101', course_name: 'English',
    section: 'S1', day: 'MON', start_time: '09:00', end_time: '12:00', room: '', is_locked: false };
  h.S.panes[0].boardData = { ...h.S.panes[0].boardData, placements: [...h.S.panes[0].boardData.placements, english] };
  h.w.renderPane(0);
  const grid = h.pane().querySelector('.english-grid');
  assert.ok(grid, 'the English table is drawn');
  assert.equal(grid.querySelectorAll('[data-block-day]').length, 5);
  assert.equal(grid.querySelectorAll('[data-block-start]').length, 0);
  // Its day names hold hover toggles; it has no period numbers to hold one.
  assert.equal(grid.querySelectorAll('.tws-block-toggle[data-block-toggle="day"]').length, 5);
  assert.equal(grid.querySelectorAll('.tws-block-toggle[data-block-toggle="period"]').length, 0);
});

/* Hover block toggles (owner, 2026-12-06): a no-entry toggle on every cell,
   day name and period number, as on the exam timetable. The stylesheet shows
   them under a fine pointer only; jsdom draws every one. */
// (Of a class it is beside the class, in the box of its time.)
const splitToggle = host => (host.closest('.week-slot') || host).querySelector(':scope > .tws-block-toggle');
const kindsOf = toggles => toggles.reduce((acc, toggle) => {
  const kind = toggle.dataset.blockToggle || toggle.dataset.blockScope;
  return { ...acc, [kind]: (acc[kind] || 0) + 1 };
}, {});

test('split: every cell, day name and period number holds a hover block toggle, for the pointer only', async t => {
  const h = await splitPage(t);
  const toggles = grid => [...h.pane().querySelectorAll(`${grid} .tws-block-toggle`)];
  // Five days by two periods in each table, the meeting's cell included.
  assert.deepEqual(kindsOf(toggles('.lect-grid')), { day: 5, period: 2, cell: 10 });
  assert.deepEqual(kindsOf(toggles('.lab-grid')), { day: 5, period: 2, cell: 10 });
  assert.ok(h.cell('SUN', '10:30').classList.contains('filled'));
  assert.ok(splitToggle(h.cell('SUN', '10:30')));
  // Never a Tab stop, nothing pressed yet, and words that say what a click does.
  assert.ok(toggles('').every(toggle => toggle.getAttribute('tabindex') === '-1' && toggle.type === 'button'));
  assert.ok(toggles('').every(toggle => toggle.getAttribute('aria-pressed') === 'false'));
  const cell = splitToggle(h.cell('MON', '09:00'));
  assert.equal(cell.getAttribute('aria-label'), 'Block Mon 09:00–10:15');
  assert.equal(cell.title, 'Block this slot — the planner will not use it');
  assert.equal(splitToggle(h.day('SUN')).getAttribute('aria-label'), 'Block all of Sun');
  assert.equal(splitToggle(h.day('SUN')).title, 'Block all of Sun — the planner will not use it');
  assert.equal(splitToggle(h.period('10:30')).getAttribute('aria-label'), 'Block 10:30–11:45 on every day');
  assert.ok(splitToggle(h.period('15:50', '.lab-grid')));
  // Pressing one with the mouse moves no focus (and starts no drag).
  const down = new h.w.MouseEvent('mousedown', { bubbles: true, cancelable: true });
  splitToggle(h.cell('SUN', '10:30')).dispatchEvent(down);
  assert.equal(down.defaultPrevented, true);
});

test("split: a cell's toggle blocks it in any mode, a meeting's cell too, and says how many meetings stay flagged", async t => {
  const h = await splitPage(t, { occupied: body => (body.day === 'SUN' && body.start === '10:30' ? 1 : 0) });
  const boardLists = () => h.requests.filter(row => row.url.startsWith('/ops/tw/boards/?')).length;
  assert.equal(h.S.blockMode, false);
  const listsBefore = boardLists();
  splitToggle(h.cell('MON', '09:00')).click();
  await wait(() => h.cell('MON', '09:00')?.classList.contains('blocked'));
  await quiesce(h.requests);
  assert.deepEqual(h.writes(), [{ day: 'MON', start: '09:00' }]);
  assert.equal(h.notices.at(-1).message, 'Slot blocked.');
  assert.equal(splitToggle(h.cell('MON', '09:00')).getAttribute('aria-pressed'), 'true');
  assert.equal(splitToggle(h.cell('MON', '09:00')).title, 'Unblock this slot');
  // No meeting there: the boards' counts stand.
  assert.equal(boardLists(), listsBefore);
  // The meeting's cell: blocked under it, the meeting stays, and the boards are read again.
  splitToggle(h.cell('SUN', '10:30')).click();
  await wait(() => h.notices.length === 2);
  assert.deepEqual(h.writes()[1], { day: 'SUN', start: '10:30' });
  assert.equal(h.notices.at(-1).message,
    'Slot blocked. 1 meeting already there shows “On a blocked time” until it is moved.');
  await wait(() => boardLists() > listsBefore);
  await quiesce(h.requests);
  assert.ok(h.cell('SUN', '10:30').classList.contains('filled'));
  assert.equal(splitToggle(h.cell('SUN', '10:30')).getAttribute('aria-pressed'), 'true');
  // A second click unblocks it, and a count is said only for a block.
  splitToggle(h.cell('SUN', '10:30')).click();
  await wait(() => h.notices.length === 3);
  assert.equal(h.notices.at(-1).message, 'Slot unblocked.');
  assert.deepEqual(h.state.blocked, [{ day: 'MON', start: '09:00' }]);
});

test("split: a toggle's click never selects or opens the meeting under it, and a double-click blocks once", async t => {
  const h = await splitPage(t);
  const toggle = splitToggle(h.cell('SUN', '10:30'));
  const fire = (type, detail) => toggle.dispatchEvent(new h.w.MouseEvent(type, { bubbles: true, cancelable: true, detail }));
  fire('click', 1);
  fire('click', 2);
  fire('dblclick', 2);
  await wait(() => h.notices.some(row => row.kind === 'success'));
  await quiesce(h.requests);
  assert.deepEqual(h.writes(), [{ day: 'SUN', start: '10:30' }]);
  assert.equal(h.S.selectedPlacementId, null);
  assert.equal(h.pane().querySelector('.cell.selected'), null);
  assert.equal(h.DRAWER.placementId, null);
  // The meeting's own click still selects it.
  h.cell('SUN', '10:30').querySelector('.cid').click();
  assert.equal(h.S.selectedPlacementId, 10);
});

test("split: a day name's or period number's toggle blocks all of it; in block mode the label is the toggle", async t => {
  const h = await splitPage(t);
  splitToggle(h.day('SUN')).click();
  await wait(() => h.day('SUN')?.classList.contains('blocked-all'));
  assert.deepEqual(h.writes(), [{ scope: 'day', day: 'SUN', blocked: true }]);
  assert.equal(splitToggle(h.day('SUN')).getAttribute('aria-pressed'), 'true');
  assert.equal(splitToggle(h.day('SUN')).title, 'Unblock all of Sun');
  assert.equal(splitToggle(h.cell('SUN', '09:00')).getAttribute('aria-pressed'), 'true');
  assert.equal(h.notices.at(-1).message, 'Sun blocked — the planner will not use it.');
  splitToggle(h.period('10:30')).click();
  await wait(() => h.period('10:30')?.classList.contains('blocked-all'));
  await quiesce(h.requests);
  assert.deepEqual(h.writes()[1], { scope: 'period', start: '10:30', blocked: true });
  // Block mode: the day names and period numbers are the toggles, so their
  // own are hidden; a cell keeps its own, and a click on it writes once (the
  // cell's own click, which blocks an empty cell in block mode, stays out).
  h.w.toggleBlockMode();
  assert.equal(splitToggle(h.day('MON')).hidden, true);
  assert.equal(splitToggle(h.period('09:00')).hidden, true);
  assert.equal(splitToggle(h.cell('TUE', '09:00')).hidden, false);
  splitToggle(h.cell('TUE', '09:00')).click();
  await wait(() => h.cell('TUE', '09:00')?.classList.contains('blocked'));
  await quiesce(h.requests);
  assert.deepEqual(h.writes().slice(2), [{ day: 'TUE', start: '09:00' }]);
  assert.deepEqual(h.notices.map(row => row.kind), ['success', 'success', 'success']);
  // Drawn again in block mode, the labels' toggles stay hidden.
  assert.equal(splitToggle(h.day('MON')).hidden, true);
  h.w.toggleBlockMode();
  assert.equal(splitToggle(h.day('MON')).hidden, false);
});

test('split: a published scenario draws no toggles, and publishing takes them away', async t => {
  const h = await splitPage(t);
  assert.ok(h.pane().querySelector('.tws-block-toggle'));
  h.S.scenarioMeta.status = 'published';
  h.w.syncSplitScenarioActions();
  assert.equal(h.d.querySelector('.tws-block-toggle'), null);
  h.w.renderPane(0);
  assert.equal(h.d.querySelector('.tws-block-toggle'), null);
  assert.ok(h.day('SUN'));
});

test('split: in Arabic the toggles are in Arabic and keep the times in order', async t => {
  const h = await splitPage(t, { arabic: true });
  const cell = splitToggle(h.cell('SUN', '09:00'));
  assert.equal(cell.getAttribute('aria-label'), 'احجب الأحد ⁦09:00–10:15⁩');
  assert.equal(cell.title, 'احجب هذه الخانة — لن يستخدمها المخطِّط');
  assert.equal(splitToggle(h.day('SUN')).getAttribute('aria-label'), 'احجب يوم الأحد كاملاً');
  assert.equal(splitToggle(h.period('10:30')).title, 'احجب الفترة ⁦10:30–11:45⁩ في كل الأيام');
  cell.click();
  await wait(() => h.notices.some(row => row.kind === 'success'));
  assert.equal(h.notices.at(-1).message, 'تم حجب الخانة.');
});

/* ── Classic workspace ── */

const QUALITY = { ok: true, scenario_id: 1, instructor: { assessed: true, working_days: 18, idle_minutes: 780 },
  soft_seats: { assessed: true, unresolved: 0 }, rooms: { assessed: true, shortages: 0, details: [] }, assigned_student_clashes: { assessed: true, count: 0 } };

async function classicPage(t, { blocked = [], status = 'draft', occupied = 0, hold = null, arabic = false, english = false } = {}) {
  const dom = new JSDOM(strip(read('core/templates/core/timetable_workspace.html')),
    { runScripts: 'outside-only', url: 'http://localhost/timetable-workspace/' });
  const w = dom.window, d = w.document, requests = [], notices = [], errors = [];
  const state = { blocked: [...blocked] };
  const scenario = () => ({ id: 1, name: 'Draft', status, effective_slot_config: LECTURES, effective_lab_slot_config: LABS, blocked_slots: state.blocked });
  const board = { id: 2, label: 'Term 1', nominal_term: 1, primary_count: 1 };
  const placement = { id: 10, course_code: 'CS323', course_key: 'CS323', section: 'S1', term_section_id: 5, day: 'SUN',
    start_time: '10:30', end_time: '11:45', room: 'R1', meetings: [], available_capacity: 24 };
  const englishMeeting = { id: 11, course_code: 'ENG101', course_key: 'ENG101', section: 'S1', term_section_id: 6, day: 'MON',
    start_time: '09:00', end_time: '12:00', room: '', meetings: [], available_capacity: 24 };
  const placements = english ? [placement, englishMeeting] : [placement];
  w.addEventListener('error', event => errors.push(event.error));
  t.after(async () => { await quiesce(requests); w.close(); assert.deepEqual(errors, []); });
  w.eval(read('static/js/shared-utils.js'));
  w.LANGUAGE_CODE = arabic ? 'ar' : 'en';
  d.documentElement.lang = arabic ? 'ar' : 'en';
  w._injectCsrf = x => x;
  w.esc = esc;
  w.debounce = fn => fn;
  w.notify = Object.fromEntries(['error', 'warning', 'success', 'info'].map(type => [type, text => notices.push({ type, text })]));
  w.dlg = { confirm: async () => false };
  w.fetch = async (url, opts = {}) => {
    requests.push({ url, opts });
    let answer;
    if (url.endsWith('/blocked-slots/')) {
      const sent = JSON.parse(opts.body);
      if (hold) await hold(sent);
      answer = serverWrite(state, sent, occupied);
    } else if (url.startsWith('/ops/tw/scenarios/?')) answer = { scenarios: [scenario()] };
    else if (url === '/ops/tw/scenarios/1/') answer = { scenario: scenario(), active_job: null };
    else if (url.includes('/quality/')) answer = QUALITY;
    else if (url.includes('/readiness/')) answer = { readiness: { ready: true, blockers: [], blocker_items: [], warnings: [], warning_items: [] } };
    else if (url.startsWith('/ops/tw/boards/?')) answer = { boards: [board] };
    else if (/\/boards\/\d+\/$/.test(url)) answer = { placements, effective_slot_config: LECTURES, effective_lab_slot_config: LABS };
    else if (url.includes('/conflicts/')) answer = { summary: { critical: 0 } };
    else if (url.includes('/capacity/')) answer = { courses: [], totals: {} };
    else if (url.includes('/budget/')) answer = { budget: [] };
    else if (url.includes('/unplaced/')) answer = { unplaced: [] };
    else assert.fail(`Unexpected request ${url}`);
    return { ok: true, status: 200, json: async () => answer };
  };
  d.getElementById('twYear').value = '1448';
  d.getElementById('twTerm').value = '1';
  for (const file of ['timetable-meeting-policy.js', 'timetable-slot-config.js', 'timetable-section-teacher.js', 'timetable-programme-mark.js', 'timetable-said.js',
    'timetable-room-choice.js', 'timetable-hotspots.js', 'ux-controls.js', 'page-timetable-workspace.js']) {
    w.eval(read(`static/js/${file}`));
  }
  await wait(() => d.getElementById('twScenario').options.length === 2);
  d.getElementById('twScenario').value = '1';
  await w.onScenarioChange();
  await wait(() => d.querySelector('#twGrid .tw-cell'));
  const lecture = '.tw-grid-table:not(.tw-lab-grid)';
  const cell = (day, start, table = lecture) => d.querySelector(`#twGrid ${table} .tw-cell[data-day="${day}"][data-start="${start}"]`);
  const label = (day, table = lecture) => [...d.querySelectorAll(`#twGrid ${table} .tw-grid-header:not(.tw-grid-corner)`)][DAYS.indexOf(day)];
  const head = key => d.querySelector(`#twGrid .tw-block-head[data-block-${key.includes(':') ? 'start' : 'day'}="${key}"]`);
  const writes = () => requests.filter(row => row.url.endsWith('/blocked-slots/')).map(row => JSON.parse(row.opts.body));
  // The scenario menu's Block slots item, and the banner the mode shows.
  const toggle = d.getElementById('twBlockMode');
  const banner = d.getElementById('twBlockBanner');
  const boardStatus = () => d.getElementById('twBoardStatus').textContent;
  const menuWords = () => [d.getElementById('twBlockModeTitle').textContent, d.getElementById('twBlockModeDesc').textContent];
  return { w, d, state, notices, requests, cell, label, head, writes, toggle, banner, boardStatus, menuWords };
}

test('classic: Block slots draws the day names and period headers as buttons, one Tab stop each', async t => {
  const h = await classicPage(t);
  assert.equal(h.toggle.disabled, false);
  assert.equal(h.toggle.getAttribute('role'), 'menuitem');
  assert.equal(h.banner.hidden, true);
  assert.equal(h.d.querySelector('#twGrid .tw-block-head'), null);
  h.toggle.click();
  // On: the banner says what a click does, the item now ends the mode, and the board's status says so.
  assert.equal(h.banner.hidden, false);
  assert.deepEqual(h.menuWords(), ['Stop blocking slots', 'Blocked cells stay blocked']);
  assert.equal(h.d.body.classList.contains('tw-block-mode'), true);
  assert.match(h.boardStatus(), /^Block mode on/);
  const heads = [...h.d.querySelectorAll('#twGrid .tw-block-head')];
  // Two tables (lectures, labs), each with its five days and its two periods.
  assert.equal(heads.length, 14);
  // The lab table's days and its 09:00 repeat the lecture table's: for the mouse only.
  const stops = heads.filter(button => button.tabIndex === 0).map(button => button.dataset.blockDay || button.dataset.blockStart);
  assert.deepEqual(stops, ['SUN', 'MON', 'TUE', 'WED', 'THU', '09:00', '10:30', '15:50']);
  assert.equal(h.head('09:00').getAttribute('aria-label'), 'Whole period: 09:00–10:15');
  assert.equal(h.head('SUN').getAttribute('aria-label'), 'Whole day: Sunday');
  assert.equal(h.head('SUN').getAttribute('aria-pressed'), 'false');
  // The day name and the period's times are still what the label shows.
  assert.equal(h.head('SUN').textContent, 'Sun');
  assert.equal(h.head('10:30').textContent, '10:30–11:45');
  h.toggle.click();
  assert.equal(h.d.querySelector('#twGrid .tw-block-head'), null);
  assert.equal(h.d.body.classList.contains('tw-block-mode'), false);
  assert.equal(h.banner.hidden, true);
  assert.deepEqual(h.menuWords(), ['Block slots', 'Cells the planner leaves free']);
  assert.equal(h.boardStatus(), 'Block mode off.');
});

test("classic: the banner's Done ends block mode and gives the keyboard to the scenario menu", async t => {
  const h = await classicPage(t);
  h.toggle.click();
  assert.equal(h.banner.hidden, false);
  h.d.getElementById('twBlockDone').click();
  assert.equal(h.w.TW.blockMode, false);
  assert.equal(h.banner.hidden, true);
  assert.equal(h.d.querySelector('#twGrid .tw-block-head'), null);
  assert.equal(h.d.activeElement, h.d.getElementById('twMoreMenu'));
  assert.equal(h.boardStatus(), 'Block mode off.');
  // Done once more (as from a stale click) never turns the mode back on.
  h.d.getElementById('twBlockDone').click();
  assert.equal(h.w.TW.blockMode, false);
  assert.equal(h.banner.hidden, true);
});

test('classic: blocked cells are hatched, and a day blocked in full says so on its label', async t => {
  // Tuesday has its lecture periods blocked, not its evening window: it is not blocked in full.
  const h = await classicPage(t, { blocked: [...STARTS.map(start => ({ day: 'THU', start })), { day: 'MON', start: '10:30' },
    { day: 'TUE', start: '09:00' }, { day: 'TUE', start: '10:30' }] });
  assert.equal(h.label('TUE').classList.contains('tw-blocked-all'), false);
  assert.equal(h.cell('MON', '10:30').classList.contains('tw-cell-blocked'), true);
  assert.equal(h.cell('MON', '10:30').title, 'Blocked slot');
  assert.equal(h.cell('MON', '09:00').classList.contains('tw-cell-blocked'), false);
  assert.equal(h.cell('THU', '15:50', '.tw-lab-grid').classList.contains('tw-cell-blocked'), true);
  assert.equal(h.label('THU').classList.contains('tw-blocked-all'), true);
  assert.equal(h.label('THU').title, 'Thursday is blocked');
  assert.equal(h.label('MON').classList.contains('tw-blocked-all'), false);
  assert.equal(h.d.querySelector('#twGrid .tw-grid-slot-label.tw-blocked-all'), null);
});

test('classic: a day button blocks the whole day, reads the board again, flags its meeting and keeps the keyboard', async t => {
  const h = await classicPage(t, { occupied: 1 });
  h.toggle.click();
  const boardReads = () => h.requests.filter(row => row.url === '/ops/tw/boards/2/').length;
  const readsBefore = boardReads();
  h.head('SUN').focus();
  h.head('SUN').click();
  await wait(() => h.head('SUN')?.getAttribute('aria-pressed') === 'true');
  assert.deepEqual(h.writes(), [{ scope: 'day', day: 'SUN', blocked: true }]);
  assert.ok(boardReads() > readsBefore);
  assert.equal(h.d.activeElement, h.head('SUN'));
  assert.equal(h.notices.at(-1).text,
    'Sunday blocked — the planner will not use it. 1 meeting already there shows “On a blocked time” until it is moved.');
  // Every cell of the day, the lab table's included; its meeting is flagged.
  assert.ok([...h.d.querySelectorAll('#twGrid .tw-cell[data-day="SUN"]')].every(cell => cell.classList.contains('tw-cell-blocked')));
  await wait(() => h.d.querySelector('#twGrid .tw-card[data-placement-id="10"]')?.classList.contains('critical'));
  h.head('SUN').click();
  await wait(() => h.head('SUN')?.getAttribute('aria-pressed') === 'false');
  assert.deepEqual(h.writes()[1], { scope: 'day', day: 'SUN', blocked: false });
  assert.deepEqual(h.state.blocked, []);
  assert.equal(h.notices.at(-1).text, 'Sunday unblocked.');
});

test('classic: a period header blocks its start on every day', async t => {
  const h = await classicPage(t);
  h.toggle.click();
  h.head('10:30').click();
  await wait(() => h.head('10:30')?.getAttribute('aria-pressed') === 'true');
  assert.deepEqual(h.writes(), [{ scope: 'period', start: '10:30', blocked: true }]);
  assert.deepEqual(h.state.blocked.map(row => row.day), DAYS);
  assert.ok(DAYS.every(day => h.cell(day, '10:30').classList.contains('tw-cell-blocked')));
  assert.equal(h.head('09:00').getAttribute('aria-pressed'), 'false');
  assert.equal(h.notices.at(-1).text, '10:30–11:45 blocked on every day.');
});

test('classic: in block mode a click or Enter on an empty cell blocks it; a cell with a meeting is left alone', async t => {
  const h = await classicPage(t);
  // Outside block mode a click writes nothing.
  h.cell('TUE', '09:00').click();
  await settle();
  assert.deepEqual(h.writes(), []);
  h.toggle.click();
  h.cell('TUE', '09:00').click();
  await wait(() => h.cell('TUE', '09:00')?.classList.contains('tw-cell-blocked'));
  assert.deepEqual(h.writes(), [{ day: 'TUE', start: '09:00' }]);
  assert.equal(h.notices.at(-1).text, 'Slot blocked.');
  h.cell('SUN', '10:30').click();
  await settle();
  assert.equal(h.writes().length, 1);
  // Enter on an empty cell, a stop of the board's keyboard.
  const wed = h.cell('WED', '09:00');
  wed.dispatchEvent(new h.w.KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }));
  await wait(() => h.writes().length === 2);
  assert.deepEqual(h.writes()[1], { day: 'WED', start: '09:00' });
  await wait(() => h.cell('WED', '09:00')?.classList.contains('tw-cell-blocked'));
});

test('classic: a block another tab already made changes nothing: the board is drawn again, not read again', async t => {
  const h = await classicPage(t);
  h.toggle.click();
  h.state.blocked = STARTS.map(start => ({ day: 'SUN', start }));
  const boardReads = () => h.requests.filter(row => row.url === '/ops/tw/boards/2/').length;
  const readsBefore = boardReads();
  const version = h.w.TW.dataVersion;
  h.head('SUN').click();
  await wait(() => h.head('SUN')?.getAttribute('aria-pressed') === 'true');
  assert.deepEqual(h.writes(), [{ scope: 'day', day: 'SUN', blocked: true }]);
  assert.equal(boardReads(), readsBefore);
  assert.equal(h.w.TW.dataVersion, version);
  assert.equal(h.notices.at(-1).text, 'Sunday blocked — the planner will not use it.');
});

test('classic: a second block while one is saving is refused, not sent', async t => {
  const gate = deferred();
  const h = await classicPage(t, { hold: () => gate.promise });
  h.toggle.click();
  h.head('MON').click();
  await settle();
  h.head('TUE').click();
  await settle();
  assert.equal(h.writes().length, 1);
  assert.match(h.notices.at(-1).text, /being updated/);
  gate.resolve();
  await wait(() => h.head('MON')?.getAttribute('aria-pressed') === 'true');
  assert.equal(h.writes().length, 1);
});

test('classic: a published scenario has no block mode, and publishing ends it', async t => {
  const published = await classicPage(t, { status: 'published' });
  assert.equal(published.toggle.disabled, true);
  const h = await classicPage(t);
  h.toggle.click();
  assert.equal(h.w.TW.blockMode, true);
  assert.ok(h.head('SUN'));
  h.w.TW.scenario = { ...h.w.TW.scenario, status: 'published' };
  h.w.syncWorkspaceControls();
  assert.equal(h.w.TW.blockMode, false);
  assert.equal(h.banner.hidden, true);
  assert.equal(h.toggle.disabled, true);
  // Not drawn again: its buttons are plain labels again, where they were.
  assert.equal(h.d.querySelector('#twGrid .tw-block-head'), null);
  assert.equal(h.label('SUN').textContent, 'Sun');
  assert.equal(h.d.body.classList.contains('tw-block-mode'), false);
});

test('classic: the English table has day buttons but no periods of its own, and adds no Tab stop', async t => {
  const h = await classicPage(t, { english: true });
  h.toggle.click();
  const grid = h.d.querySelector('#twGrid .tw-english-grid');
  assert.ok(grid, 'the English table is drawn');
  assert.equal(grid.querySelectorAll('.tw-block-head[data-block-day]').length, 5);
  assert.equal(grid.querySelectorAll('.tw-block-head[data-block-start]').length, 0);
  assert.ok([...grid.querySelectorAll('.tw-block-head')].every(button => button.tabIndex === -1));
  const stops = [...h.d.querySelectorAll('#twGrid .tw-block-head')].filter(button => button.tabIndex === 0)
    .map(button => button.dataset.blockDay || button.dataset.blockStart);
  assert.deepEqual(stops, ['SUN', 'MON', 'TUE', 'WED', 'THU', '09:00', '10:30', '15:50']);
  // Its day button blocks the whole day, as the lecture table's does.
  grid.querySelector('.tw-block-head[data-block-day="TUE"]').click();
  await wait(() => h.head('TUE')?.getAttribute('aria-pressed') === 'true');
  assert.deepEqual(h.writes(), [{ scope: 'day', day: 'TUE', blocked: true }]);
});

test('classic: in Arabic the words are Arabic and the times are isolated', async t => {
  const h = await classicPage(t, { arabic: true });
  h.toggle.click();
  assert.deepEqual(h.menuWords(), ['إنهاء حجب الخانات', 'تبقى الخانات المحجوبة محجوبة']);
  assert.equal(h.head('SUN').getAttribute('aria-label'), 'اليوم كاملاً: الأحد');
  assert.equal(h.head('09:00').getAttribute('aria-label'), 'الفترة كاملة: ⁦09:00–10:15⁩');
  h.head('09:00').click();
  await wait(() => h.head('09:00')?.getAttribute('aria-pressed') === 'true');
  assert.equal(h.notices.at(-1).text, 'تم حجب الفترة ⁦09:00–10:15⁩ في كل الأيام.');
  h.toggle.click();
  assert.deepEqual(h.menuWords(), ['حجب الخانات', 'خانات يتركها المخطِّط فارغة']);
});

/* Hover block toggles on the classic board (owner, 2026-12-06). */
const classicToggle = host => host?.querySelector(':scope > .tw-block-toggle') || null;

test('classic: every cell, day name and period header holds a hover block toggle, and none is a Tab stop', async t => {
  const h = await classicPage(t);
  const lecture = '.tw-grid-table:not(.tw-lab-grid)';
  const toggles = (table = '') => [...h.d.querySelectorAll(`#twGrid ${table} .tw-block-toggle`)];
  // Five days by two periods in each table, the meeting's cell included.
  assert.deepEqual(kindsOf(toggles(lecture)), { period: 2, day: 5, cell: 10 });
  assert.deepEqual(kindsOf(toggles('.tw-lab-grid')), { period: 2, day: 5, cell: 10 });
  assert.ok(h.cell('SUN', '10:30').querySelector('.tw-card'));
  assert.ok(classicToggle(h.cell('SUN', '10:30')));
  // The board stays one Tab stop; each toggle is off while the workspace is busy, as every write is.
  assert.ok(toggles().every(toggle => toggle.tabIndex === -1 && toggle.type === 'button'));
  assert.ok(toggles().every(toggle => toggle.hasAttribute('data-tw-mutation') && !toggle.disabled));
  assert.ok(toggles().every(toggle => toggle.getAttribute('aria-pressed') === 'false'));
  const cell = classicToggle(h.cell('TUE', '09:00'));
  assert.equal(cell.getAttribute('aria-label'), 'Block Tuesday 09:00–10:15');
  assert.equal(cell.title, 'Block this slot — the planner will not use it');
  assert.equal(classicToggle(h.label('SUN')).getAttribute('aria-label'), 'Block all of Sunday');
  assert.equal(classicToggle(h.label('SUN')).title, 'Block all of Sunday — the planner will not use it');
  const period = h.d.querySelector(`#twGrid ${lecture} .tw-grid-slot-label > .tw-block-toggle[data-block-start="10:30"]`);
  assert.equal(period.getAttribute('aria-label'), 'Block 10:30–11:45 on every day');
  // Pressing one with the mouse moves no focus.
  const down = new h.w.MouseEvent('mousedown', { bubbles: true, cancelable: true });
  cell.dispatchEvent(down);
  assert.equal(down.defaultPrevented, true);
});

test("classic: a cell's toggle blocks it outside block mode, a meeting's cell too, and the keyboard stays on its card", async t => {
  const h = await classicPage(t, { occupied: body => (body.day === 'SUN' && body.start === '10:30' ? 1 : 0) });
  assert.equal(h.w.TW.blockMode, false);
  const card = () => h.d.querySelector('#twGrid .tw-card[data-placement-id="10"]');
  card().focus();
  classicToggle(h.cell('TUE', '09:00')).click();
  await wait(() => classicToggle(h.cell('TUE', '09:00'))?.getAttribute('aria-pressed') === 'true');
  assert.deepEqual(h.writes(), [{ day: 'TUE', start: '09:00' }]);
  assert.equal(h.cell('TUE', '09:00').classList.contains('tw-cell-blocked'), true);
  assert.equal(classicToggle(h.cell('TUE', '09:00')).title, 'Unblock this slot');
  assert.equal(h.notices.at(-1).text, 'Slot blocked.');
  // The meeting's cell: blocked under it; the meeting stays, is flagged, and is not selected.
  classicToggle(h.cell('SUN', '10:30')).click();
  await wait(() => classicToggle(h.cell('SUN', '10:30'))?.getAttribute('aria-pressed') === 'true');
  assert.deepEqual(h.writes()[1], { day: 'SUN', start: '10:30' });
  assert.equal(h.notices.at(-1).text, 'Slot blocked. 1 meeting already there shows “On a blocked time” until it is moved.');
  await wait(() => card()?.classList.contains('critical'));
  await quiesce(h.requests);
  assert.equal(h.w.TW.selectedPlacementId ?? null, null);
  assert.equal(h.d.activeElement, card());
  // A second click unblocks it, and a count is said only for a block.
  classicToggle(h.cell('SUN', '10:30')).click();
  await wait(() => classicToggle(h.cell('SUN', '10:30'))?.getAttribute('aria-pressed') === 'false');
  assert.equal(h.notices.at(-1).text, 'Slot unblocked.');
  assert.deepEqual(h.state.blocked, [{ day: 'TUE', start: '09:00' }]);
});

test("classic: a day name's or period header's toggle blocks all of it; in block mode the label is the button instead", async t => {
  const h = await classicPage(t);
  classicToggle(h.label('SUN')).click();
  await wait(() => classicToggle(h.label('SUN'))?.getAttribute('aria-pressed') === 'true');
  assert.deepEqual(h.writes(), [{ scope: 'day', day: 'SUN', blocked: true }]);
  assert.equal(h.label('SUN').classList.contains('tw-blocked-all'), true);
  assert.equal(classicToggle(h.label('SUN')).title, 'Unblock all of Sunday');
  assert.equal(classicToggle(h.cell('SUN', '09:00')).getAttribute('aria-pressed'), 'true');
  assert.equal(h.notices.at(-1).text, 'Sunday blocked — the planner will not use it.');
  const period = () => h.d.querySelector('#twGrid .tw-grid-slot-label > .tw-block-toggle[data-block-start="10:30"]');
  period().click();
  await wait(() => period()?.getAttribute('aria-pressed') === 'true');
  assert.deepEqual(h.writes()[1], { scope: 'period', start: '10:30', blocked: true });
  await quiesce(h.requests);
  // Block mode: the labels are the buttons and hold no toggle; a cell keeps
  // its own, and a click on it writes once (the cell's own click stays out).
  h.toggle.click();
  assert.equal(h.d.querySelector('#twGrid :is(.tw-grid-slot-label, .tw-grid-header) .tw-block-toggle'), null);
  assert.ok(h.head('SUN'));
  classicToggle(h.cell('TUE', '09:00')).click();
  await wait(() => h.cell('TUE', '09:00')?.classList.contains('tw-cell-blocked'));
  await quiesce(h.requests);
  assert.deepEqual(h.writes().slice(2), [{ day: 'TUE', start: '09:00' }]);
  // Nothing was refused on the way (a second write would be, with a warning).
  assert.deepEqual(h.notices.map(row => row.type), ['success', 'success', 'success']);
  h.toggle.click();
  assert.ok(classicToggle(h.label('MON')));
});

test('classic: while a block saves every toggle is off, and a double-click blocks once', async t => {
  const gate = deferred();
  let first = true;
  const h = await classicPage(t, { hold: () => { if (first) { first = false; return gate.promise; } return null; } });
  classicToggle(h.cell('TUE', '09:00')).click();
  await settle();
  assert.ok([...h.d.querySelectorAll('#twGrid .tw-block-toggle')].every(button => button.disabled));
  classicToggle(h.cell('WED', '09:00')).click();
  await settle();
  assert.equal(h.writes().length, 1);
  gate.resolve();
  await wait(() => h.cell('TUE', '09:00')?.classList.contains('tw-cell-blocked'));
  await quiesce(h.requests);
  assert.ok([...h.d.querySelectorAll('#twGrid .tw-block-toggle')].every(button => !button.disabled));
  // A double-click's second click lands on the toggle drawn again: it unblocks nothing.
  classicToggle(h.cell('TUE', '09:00')).dispatchEvent(new h.w.MouseEvent('click', { bubbles: true, cancelable: true, detail: 2 }));
  await settle();
  await quiesce(h.requests);
  assert.deepEqual(h.writes(), [{ day: 'TUE', start: '09:00' }]);
  assert.deepEqual(h.notices.map(row => row.type), ['success']);
});

test('classic: a published scenario draws no toggles, and publishing takes them away', async t => {
  const published = await classicPage(t, { status: 'published' });
  assert.equal(published.d.querySelector('#twGrid .tw-block-toggle'), null);
  assert.ok(published.cell('TUE', '09:00'));
  const h = await classicPage(t);
  assert.ok(h.d.querySelector('#twGrid .tw-block-toggle'));
  h.w.TW.scenario = { ...h.w.TW.scenario, status: 'published' };
  h.w.syncWorkspaceControls();
  assert.equal(h.d.querySelector('#twGrid .tw-block-toggle'), null);
});

test('classic: in Arabic the toggles are in Arabic and keep the times in order', async t => {
  const h = await classicPage(t, { arabic: true });
  const cell = classicToggle(h.cell('SUN', '09:00'));
  assert.equal(cell.getAttribute('aria-label'), 'احجب الأحد ⁦09:00–10:15⁩');
  assert.equal(cell.title, 'احجب هذه الخانة — لن يستخدمها المخطِّط');
  assert.equal(classicToggle(h.label('SUN')).getAttribute('aria-label'), 'احجب يوم الأحد كاملاً');
  cell.click();
  await wait(() => h.notices.some(row => row.type === 'success'));
  assert.equal(h.notices.at(-1).text, 'تم حجب الخانة.');
});
