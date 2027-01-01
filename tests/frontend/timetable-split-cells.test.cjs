/* Split view: a cell that holds several classes.
 *
 * By section number and by programme the tables drew the first class of a cell
 * only: the others stood nowhere, and nothing said so. Every class is drawn, in
 * each of the three views and in each table (lectures, English, labs), or named
 * above them where no table has a cell for it. In a shared cell each class is
 * selected, opened, locked, dragged and reached from the keyboard as one that
 * stands alone, and the cell stays one place to block and one to drop on.
 *
 * The real page, its template, the shared controls and the timetable of the
 * student groups' suites (student-groups-harness.cjs), with more classes at its
 * times; controlled HTTP. The drawn page: tests/test_timetable_split_cells_browser.py. */
const assert = require('node:assert/strict');
const { test } = require('node:test');
const { JSDOM } = require('jsdom');
const { read, settle, plain, LECTURES, LABS, scenario, BOARDS, at, PLACEMENTS, GROUPS, LANES } = require('./student-groups-harness.cjs');

const wait = async (condition, what) => { const end = Date.now() + 10000; while (!condition()) { if (Date.now() > end) assert.fail(`Did not settle: ${what}`); await settle(); await new Promise(resolve => setTimeout(resolve, 2)); } };
const ANALYSES = /\/repair\/analyse\/$|\/student-outcome-candidates\//; // asked by POST; they save nothing
const NAMES = ['shared-utils', 'ux-controls', 'timetable-access', 'timetable-request-failure', 'timetable-meeting-policy', 'timetable-slot-config', 'timetable-section-teacher',
  'timetable-programme-mark', 'timetable-said', 'timetable-lane-groups', 'timetable-group-week', 'timetable-split-keys'];
const VIEWS = ['section', 'programme', 'groups'];

/* Term 2 with a second, and a third, class at the time of one it had; and a
   lecture and a lab that start with no row of their table, two classes off their
   slots, a short one, one with other hours than its English neighbour, and one on
   a day the tables do not have. */
const CROWD = () => {
  const boards = PLACEMENTS();
  boards[2].push(
    at(20, 120, 'MATH101', 'S1', 'SUN', '09:00', 75),
    at(21, 121, 'PHYS103', 'S1', 'SUN', '09:00', 75),
    at(22, 122, 'CHEM101', 'S1', 'WED', '14:45', 100),
    at(23, 123, 'ENG101', 'S1', 'MON', '13:00', 180),
    at(24, 124, 'IS201', 'S1', 'TUE', '08:50', 75, { regular_slot: { start: '09:00', end: '10:15' } }),
    at(25, 125, 'STAT201', 'S1', 'THU', '11:00', 75),
    at(26, 126, 'HIST101', 'S1', 'FRI', '09:00', 75),
    at(27, 127, 'ENG101', 'S1', 'SUN', '13:00', 150),
    at(28, 128, 'AI310', 'S1', 'MON', '10:30', 75, { regular_slot: { start: '10:50', end: '12:05' } }),
    at(29, 129, 'IS482', 'S1', 'WED', '10:50', 50),
    at(30, 130, 'GS113', 'S1', 'MON', '15:00', 100),
  );
  return boards;
};
const HIDDEN = 26; // the one without a cell
const crowdLanes = () => {
  const lanes = LANES();
  CROWD()[2].forEach(p => { lanes[2].sections[p.term_section_id] = lanes[2].sections[110]; });
  return lanes;
};

/* Timetable 1 is open in the view `by`: Term 2 in pane A, Term 8 in pane B. */
async function splitView(t, by) {
  const html = read('core/templates/core/timetable_workspace_split.html')
    .replace(/<script[\s\S]*?<\/script>/g, '').replace(/{%[\s\S]*?%}/g, '').replace(/{{[\s\S]*?}}/g, '');
  const dom = new JSDOM(html, { runScripts: 'outside-only', url: 'http://tw.test/timetable-workspace/split/', pretendToBeVisual: true });
  const w = dom.window, d = w.document, writes = [], errors = [], boards = CROWD();
  let busy = 0, blocked = [];
  w.addEventListener('error', event => errors.push(event.error));
  t.after(async () => { await settle(); w.close(); assert.deepEqual(errors, []); });
  Object.assign(w, { LANGUAGE_CODE: 'en', djCsrfToken: 'token', INITIAL_SCENARIO: '1', INITIAL_BOARD: '', DEFAULT_YEAR: '1448', DEFAULT_TERM: '2' });
  w.notify = Object.fromEntries(['success', 'warning', 'error', 'info'].map(kind => [kind, () => {}]));
  w.matchMedia = () => ({ matches: false });
  w.HTMLElement.prototype.scrollIntoView = () => {};
  w.fetch = async (url, options = {}) => {
    let answer;
    busy += 1;
    const [, id, action] = /\/placements\/(\d+)\/([\w-]+)\/$/.exec(url) || [];
    if (options.method === 'POST' && !ANALYSES.test(url)) {
      const body = JSON.parse(options.body || '{}');
      writes.push(`${url.replace('/ops/tw/', '')} ${Object.values(body).filter(value => typeof value === 'string').join(' ')}`.trim());
      const row = Object.values(boards).flat().find(one => one.id === Number(id));
      if (action === 'move') Object.assign(row, { day: body.day, start_time: body.start_time, end_time: body.end_time, regular_slot: null });
      if (action === 'lock') row.is_locked = !row.is_locked;
      if (url.endsWith('/blocked-slots/')) blocked = [{ day: body.day, start: body.start }];
      answer = { ok: true, placement: { ...row }, is_locked: row?.is_locked, blocked_slots: blocked, blocked: true };
    } else if (url === '/ops/tw/scenarios/1/student-groups/') answer = { ok: true, student_groups: GROUPS({ boards }) };
    else if (url.startsWith('/ops/tw/scenarios/?')) answer = { scenarios: [scenario] };
    else if (url === '/ops/tw/scenarios/1/') answer = { scenario };
    else if (url.startsWith('/ops/tw/boards/?')) answer = { boards: BOARDS };
    else if (/\/boards\/\d+\/$/.test(url)) {
      const board = Number(/(\d+)\/$/.exec(url)[1]);
      answer = { board: BOARDS.find(one => one.id === board), placements: boards[board], slot_config: LECTURES, lab_slot_config: LABS };
    } else if (url.endsWith('/conflicts/')) answer = { overlaps: [], instructor_clashes: [], room_clashes: [] };
    else if (url.includes('/plan-lens/')) answer = { plan_lens: { plans: ['AI2', 'DS2'], courses: {}, sections: {} }, ...(url.includes('lanes=1') ? { board_lanes: crowdLanes() } : {}) };
    else answer = { ok: true, candidates: [], instructors: [], budget: [], summary: {} };
    const sent = JSON.stringify(answer);
    busy -= 1;
    return { ok: true, status: 200, redirected: false, headers: { get: () => null }, json: async () => JSON.parse(sent) };
  };
  for (const name of NAMES) w.eval(read(`static/js/${name}.js`));
  w.eval(`${read('static/js/page-timetable-workspace-split.js').replace('PREVIEW_DEBOUNCE_MS = 280', 'PREVIEW_DEBOUNCE_MS = 10')}\n;globalThis.__state = S;`);
  const h = { w, d, writes, boards, state: w.__state, busy: () => busy };
  await wait(() => h.state.panes[1].boardData && h.state.planLens.loaded && h.state.studentGroups.held, 'both boards are drawn');
  d.querySelector(`#twsGroupByToggle [data-group-by="${by}"]`).click();
  await rest(h);
  return h;
}
const rest = async h => { await settle(); await wait(() => !h.busy() && !h.state.slotAssist.deepRepairLoading && !h.state.planLens.loading, 'the page rests'); await settle(); };

const pane = h => h.d.querySelector('.tws-pane[data-idx="0"]');
const tabs = h => [...pane(h).querySelectorAll('.gtabs .gtab')];
const idOf = cell => Number(cell.dataset.placementId) || 0;
const card = (h, id) => pane(h).querySelector(`.cell[data-placement-id="${id}"]`);
const free = (h, table, day, start) => pane(h).querySelector(`.${table}-grid .cell:not(.filled)[data-day="${day}"][data-start="${start}"]`);
const words = cell => [plain(cell.querySelector('.cid').textContent), plain(cell.querySelector('.ctime')?.textContent)].filter(Boolean).join(' ');
const notes = h => [...pane(h).querySelectorAll('.pane-note')].map(note => plain(note.textContent));
const placed = h => Number(pane(h).querySelector('.pane-count').title.match(/\d+/)[0]);
const toggleOf = cell => [...cell.children].filter(node => node.matches('.tws-block-toggle'));
const wrote = async (h, act) => { const before = h.writes.length; await act(); await rest(h); return h.writes.slice(before); };
const fire = (h, on, type, extra = {}) => { const event = Object.assign(new h.w.MouseEvent(type, { bubbles: true, cancelable: true, ...extra }), extra.data ? { dataTransfer: extra.data } : {}); on.dispatchEvent(event); return event; };
const press = async (h, ...names) => { for (const key of names) { h.d.activeElement.dispatchEvent(new h.w.KeyboardEvent('keydown', { key, bubbles: true, cancelable: true })); await settle(); } };
/* The class dragged by the mouse and let go on `target`. */
async function drag(h, id, target) {
  const held = {};
  const data = { setData: (_type, value) => { held.value = value; }, getData: () => held.value, effectAllowed: '' };
  const source = card(h, id);
  fire(h, source, 'dragstart', { data });
  await new Promise(done => h.w.setTimeout(done));
  const over = fire(h, target, 'dragover', { data });
  assert.equal(over.defaultPrevented, true, 'the browser lets the class go there');
  fire(h, target, 'drop', { data });
  if (source.isConnected) fire(h, source, 'dragend', { data });
}

for (const view of VIEWS) {
  test(`${view}: every class of a board is drawn, or named where no table has a cell for it`, async t => {
    const h = await splitView(t, view);
    const seen = [];
    for (let number = 0; number < tabs(h).length; number++) {
      tabs(h)[number].click();
      const grids = view === 'groups' ? '.week-grid' : '.block-grid';
      const drawn = [...pane(h).querySelectorAll(`${grids} .cell.filled:not(.away)`)].map(idOf);
      assert.deepEqual(drawn, [...new Set(drawn)], `tab ${number + 1}: no class is drawn twice`);
      const lost = notes(h).filter(note => note.startsWith('No cell in these tables')).join();
      const away = pane(h).querySelectorAll('.week-grid .cell.away').length;
      assert.equal(drawn.length + away + (lost ? 1 : 0), placed(h), `tab ${number + 1}: as many as it counts`);
      seen.push([drawn, lost]);
    }
    const every = h.boards[2].map(p => p.id).filter(id => id !== HIDDEN);
    const drawn = seen.flatMap(([ids]) => ids);
    assert.deepEqual([...new Set(drawn)].sort((a, b) => a - b), every);
    if (view !== 'groups') assert.equal(drawn.length, every.length, 'and in one tab only');
    assert.deepEqual(seen.map(([, lost]) => lost).filter(Boolean), ['No cell in these tables: HIST101 S1 FRI 09:00–10:15'], 'the one on a day without a column is named, once');
  });
}

for (const view of ['section', 'programme']) {
  test(`${view}: the classes of one time stand in one cell, each with its name, and the cell has one block toggle`, async t => {
    const h = await splitView(t, view);
    const kind = cell => ['english', 'lab', 'lect'].find(name => cell.closest(`.${name}-grid`));
    const shared = [...pane(h).querySelectorAll('.week-slot')].filter(cell => cell.querySelectorAll('.cell').length > 1);
    assert.deepEqual(shared.map(cell => [kind(cell), cell.dataset.day, cell.dataset.covers, ...[...cell.querySelectorAll('.cell')].map(words)]), [
      ['lect', 'SUN', '09:00', 'CS112 S1', 'MATH101 S1', 'PHYS103 S1'],
      ['lect', 'TUE', '09:00', 'CS112 S1', 'IS201 S1 08:50–10:05'],
      ['english', 'MON', '13:00', 'ENG102 S1', 'ENG101 S1'],
      ['lab', 'WED', '14:45', 'GS104 S1', 'CHEM101 S1'],
    ]);
    shared.forEach(cell => {
      assert.equal(toggleOf(cell).length, 1);
      assert.equal(cell.querySelectorAll('.cell .tws-block-toggle').length, 0, 'none in a class of its own');
      assert.deepEqual([...cell.querySelectorAll('.cell')].map(one => `${one.dataset.day} ${one.dataset.start}`), Array(cell.querySelectorAll('.cell').length).fill(`${cell.dataset.day} ${cell.dataset.covers}`));
    });
    // The table stays a table: a heading and a cell for each day in every row.
    pane(h).querySelectorAll('.slot-row').forEach(row => assert.equal(row.children.length, 6));
    // A class alone in its cell has the toggle beside it too.
    assert.deepEqual([toggleOf(card(h, 25)).length, toggleOf(card(h, 25).parentElement).length, card(h, 25).parentElement.className], [0, 1, 'week-slot']);
    // The toggle blocks that time, once, and selects no class.
    assert.deepEqual(await wrote(h, () => toggleOf(shared[0])[0].click()), ['scenarios/1/blocked-slots/ SUN 09:00']);
    assert.equal(h.state.selectedPlacementId, null);
    assert.equal(toggleOf(pane(h).querySelector('.week-slot'))[0].getAttribute('aria-pressed'), 'true');
  });
}

test('a class stands in the row of its time, else in the one it shares most minutes with, and says its time', async t => {
  const h = await splitView(t, 'programme');
  const place = id => [card(h, id).dataset.start, card(h, id).dataset.end, words(card(h, id))].join(' ');
  assert.equal(place(25), '10:50 12:05 STAT201 S1 11:00–12:15');
  assert.equal(place(30), '14:45 16:25 GS113 S1 15:00–16:40');
  assert.equal(place(24), '09:00 10:15 IS201 S1 08:50–10:05', 'a class off its slot stays in the slot’s row');
  assert.equal(place(28), '10:50 12:05 AI310 S1 10:30–11:45', 'also where another row starts at its own time');
  assert.equal(place(29), '10:50 12:05 IS482 S1', 'a short one in the row it starts with, though the row before holds it too');
  // Two rows of the English table start at 13:00: each class is in the row of its own hours.
  assert.deepEqual([...pane(h).querySelectorAll('.english-grid .slot-row')].map(row => [row.title, ...[...row.querySelectorAll('.filled')].map(idOf)].join(' ')),
    ['09:00–12:00', '13:00–16:00 15 23', '13:00–15:30 27']);
  // One time, two tables: a lab is not in the lectures' row of the same start.
  assert.equal(free(h, 'lect', 'WED', '14:45').dataset.end, '16:00');
  assert.deepEqual(await wrote(h, () => drag(h, 25, card(h, 25))), [], 'let go where it stands, it keeps its time');
});

test('any class of a shared cell is selected, opened and locked as one that stands alone', async t => {
  const h = await splitView(t, 'section');
  const chosen = () => [...h.d.querySelectorAll('.tws-pane .cell.selected')].map(idOf);
  const locked = [];
  for (const id of [20, 21, 22, 23]) {
    fire(h, card(h, id), 'click', { detail: 1 });
    await rest(h);
    assert.deepEqual([chosen(), h.state.selectedPlacementId], [[id], id]);
    fire(h, card(h, id), 'click', { detail: 2 });
    fire(h, card(h, id), 'dblclick', { detail: 2 });
    await rest(h);
    assert.match(plain(h.d.getElementById('twsDrawerTitle').textContent), new RegExp(h.boards[2].find(p => p.id === id).course_code));
    h.w.closeDrawer();
    card(h, id).focus();
    assert.deepEqual(await wrote(h, () => press(h, 'l')), [`placements/${id}/lock/`]);
    locked.push(id);
    assert.deepEqual([...pane(h).querySelectorAll('.cell.locked')].map(idOf).sort(), locked, 'and no class beside it');
  }
});

test('a class is dragged out of a shared cell, and the cell is drawn for those that stay', async t => {
  const h = await splitView(t, 'section');
  assert.deepEqual(await wrote(h, () => drag(h, 20, free(h, 'lect', 'WED', '09:00'))), ['placements/20/move/ WED 09:00 10:15']);
  assert.deepEqual([...card(h, 10).parentElement.querySelectorAll('.cell')].map(idOf), [10, 21]);
  assert.deepEqual(await wrote(h, () => drag(h, 21, free(h, 'lect', 'THU', '09:00'))), ['placements/21/move/ THU 09:00 10:15']);
  assert.deepEqual([card(h, 10).parentElement.querySelectorAll('.cell').length, toggleOf(card(h, 10).parentElement).length], [1, 1], 'the last one stands alone again');
  assert.deepEqual(await wrote(h, () => drag(h, 22, free(h, 'lab', 'WED', '09:00'))), ['placements/22/move/ WED 09:00 10:40']);
});

test('groups: the lab times under a week hold the labs at those times, and a lab at another can be let go on one', async t => {
  const h = await splitView(t, 'groups');
  tabs(h).find(tab => { tab.click(); return card(h, 30); });
  const labs = () => [...pane(h).querySelectorAll('.week-labs .cell.filled')].map(idOf);
  assert.equal(words(card(h, 30)), 'GS113 S1 15:00–16:40');
  assert.deepEqual([labs().includes(22), labs().includes(30)], [true, false], 'it is in the week alone');
  assert.deepEqual(await wrote(h, () => drag(h, 30, free(h, 'lab', 'MON', '14:45'))), ['placements/30/move/ MON 14:45 16:25']);
  assert.ok(labs().includes(30), 'and now at that lab time too');
});

test('a shared cell is one place to drop on: on any of its classes, between them, on its block toggle', async t => {
  const places = {
    'its first class': h => card(h, 10),
    'its last class': h => card(h, 21),
    'the line between them': h => card(h, 10).parentElement,
    'its block toggle': h => toggleOf(card(h, 10).parentElement)[0],
  };
  for (const [what, target] of Object.entries(places)) {
    const h = await splitView(t, 'programme');
    assert.deepEqual(await wrote(h, () => drag(h, 12, target(h))), ['placements/12/move/ SUN 09:00 10:15'], what);
    assert.deepEqual([...card(h, 12).parentElement.querySelectorAll('.cell')].map(idOf), [10, 12, 20, 21]);
    assert.deepEqual(await wrote(h, () => drag(h, 20, target(h))), [], `${what}: a class of that cell stays where it is`);
  }
});

test('from the keyboard every class of a shared cell is a stop, and a class beside the carried one is no new time', async t => {
  const h = await splitView(t, 'section');
  const here = () => plain(h.d.activeElement.getAttribute('aria-label'));
  const said = () => plain(h.d.getElementById('twsGridSaid').textContent);
  assert.deepEqual([card(h, 20).getAttribute('role'), card(h, 20).parentElement.getAttribute('role')], ['button', 'gridcell']);
  card(h, 10).focus();
  const walked = [here()];
  for (let i = 0; i < 3; i++) { await press(h, 'ArrowDown'); walked.push(here()); }
  assert.deepEqual(walked, ['CS112 S1, Sunday 09:00–10:15, room R1', 'MATH101 S1, Sunday 09:00–10:15, room R1', 'PHYS103 S1, Sunday 09:00–10:15, room R1', 'Sunday 10:30–11:45, free']);
  await press(h, 'ArrowUp', 'ArrowUp', 'Enter', 'Enter');
  assert.equal(h.state.selectedPlacementId, 20);
  // Carried onto its neighbour: its own time, so none is offered and none is sent.
  const own = said();
  assert.doesNotMatch(own, /\d\d:\d\d/);
  await press(h, 'ArrowDown');
  assert.deepEqual([here().slice(0, 10), said()], ['PHYS103 S1', own]);
  assert.deepEqual(await wrote(h, () => press(h, 'Enter')), []);
  // Carried to another shared cell: that cell's time, whichever class it is over.
  await press(h, 'Enter', 'ArrowRight', 'ArrowRight');
  assert.match(here(), /^CS112 S1, Tuesday/);
  const there = said();
  assert.match(there, /Tuesday 09:00–10:15/);
  await press(h, 'ArrowDown');
  assert.deepEqual([here().slice(0, 8), said()], ['IS201 S1', there]);
  assert.deepEqual(await wrote(h, () => press(h, 'Enter')), ['placements/20/move/ TUE 09:00 10:15']);
});

test('a suggested time is shown on every class of its cell, in the table of its kind', async t => {
  const h = await splitView(t, 'programme');
  const cell = (day, start, kind) => h.w.slotCellForCandidate(0, { day, start, end: '' }, kind);
  assert.equal(cell('WED', '14:45', 'lect'), free(h, 'lect', 'WED', '14:45'), 'a lecture’s time is not on the labs that start with it');
  assert.equal(cell('WED', '14:45', 'lab'), card(h, 14));
  fire(h, card(h, 12), 'click', { detail: 1 });
  await rest(h);
  const key = one => one.dataset.slotAssistKey;
  const shared = [10, 20, 21].map(id => card(h, id));
  assert.ok(key(shared[0]), 'the suggestions are shown');
  assert.deepEqual(shared.map(key), Array(3).fill(key(shared[0])));
});

test('a redraw leaves the tables where they were scrolled to', async t => {
  const h = await splitView(t, 'section');
  const at = () => ['.pane-body', '.lab-grid'].map(part => pane(h).querySelector(part).scrollTop);
  pane(h).querySelector('.pane-body').scrollTop = 120;
  pane(h).querySelector('.lab-grid').scrollTop = 40;
  const before = pane(h).querySelector('.pane-body');
  await wrote(h, () => drag(h, 22, free(h, 'lab', 'WED', '09:00')));
  assert.notEqual(pane(h).querySelector('.pane-body'), before, 'the pane was drawn again');
  assert.deepEqual(at(), [120, 40]);
});
