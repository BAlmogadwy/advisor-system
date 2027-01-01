/* Student groups in the split view (owner 2026-12-22; display only).
 * A pane shows one group of regular students at a time: its whole week, with
 * lectures, English and labs in one table (docs/STUDENT-GROUPS.md). The split
 * page with its full script and template, on the timetable the main page's
 * suite draws (student-groups-harness.cjs); controlled HTTP; no server.
 * The rules both pages share are tested in timetable-student-groups.test.cjs,
 * the drawn page in tests/test_timetable_split_groups_browser.py. */
const assert = require('node:assert/strict');
const vm = require('node:vm');
const { test } = require('node:test');
const { JSDOM } = require('jsdom');
const { read, settle, plain, LECTURES, LABS, scenario, BOARDS, at, PLACEMENTS, GROUPS, LANES } = require('./student-groups-harness.cjs');
const { loadSharedUtils } = require('./shared-utils-harness.cjs');

// (The pause between two reads of one kind is shortened.)
const split = read('static/js/page-timetable-workspace-split.js').replace('PREVIEW_DEBOUNCE_MS = 280', 'PREVIEW_DEBOUNCE_MS = 10');
assert.match(split, /PREVIEW_DEBOUNCE_MS = 10;/);
const main = read('static/js/page-timetable-workspace.js');
// Waits on a timer too: a second lens read, or a selection's analysis, waits out the page's debounce.
const wait = async condition => { for (let i = 0; i < 1500; i++) { if (condition()) return; await settle(); await new Promise(resolve => setTimeout(resolve, 2)); } assert.fail('Split UI did not settle'); };
// The analyses the page asks for by POST; they save nothing.
const ANALYSES = /\/repair\/analyse\/$|\/student-outcome-candidates\//;

/* The page opens timetable 1: Term 2 in pane A, Term 8 in pane B. `groups()`
   answers each read of the student groups; `fast` runs every timer at once;
   `open` false leaves the page opening for the test to follow; `change(boards)`
   edits the classes first. */
async function splitView(t, { groups = null, lanes = () => LANES(), lens = null, conflicts = null, planned = [], stored = {}, arabic = false, fast = false, open = true, change = () => {} } = {}) {
  const html = read('core/templates/core/timetable_workspace_split.html')
    .replace(/<script[\s\S]*?<\/script>/g, '').replace(/{%[\s\S]*?%}/g, '').replace(/{{[\s\S]*?}}/g, '');
  const dom = new JSDOM(html, { runScripts: 'outside-only', url: 'http://localhost/timetable-workspace/split/', pretendToBeVisual: true });
  const w = dom.window, d = w.document, requests = [], writes = [], toasts = [], errors = [];
  const boards = PLACEMENTS();
  change(boards);
  const answered = groups || (() => GROUPS({ boards }));
  let busy = 0;
  w.addEventListener('error', event => errors.push(event.error));
  t.after(() => { w.close(); assert.deepEqual(errors, []); });
  Object.entries(stored).forEach(([key, value]) => w.localStorage.setItem(key, value));
  if (fast) {
    const timeout = w.setTimeout.bind(w);
    w.setTimeout = (fn, _ms, ...args) => timeout(fn, 0, ...args);
  }
  Object.assign(w, { LANGUAGE_CODE: arabic ? 'ar' : 'en', djCsrfToken: 'audit', INITIAL_SCENARIO: '1', INITIAL_BOARD: '', DEFAULT_YEAR: '1448', DEFAULT_TERM: '2' });
  w.notify = Object.fromEntries(['success', 'warning', 'error', 'info'].map(kind => [kind, text => toasts.push([kind, plain(text)])]));
  w.console.error = () => {};
  w.matchMedia = () => ({ matches: false });
  w.HTMLElement.prototype.scrollIntoView = () => {};
  w.fetch = async (url, options = {}) => {
    requests.push(url);
    let answer;
    if (url === '/ops/tw/scenarios/1/student-groups/') {
      answer = { ok: true, student_groups: await answered() };
    } else {
      busy += 1;
      if (options.method === 'POST' && !ANALYSES.test(url)) {
        const body = JSON.parse(options.body || '{}');
        writes.push([url, body]);
        const placement = Object.values(boards).flat().find(p => p.id === Number(/placements\/(\d+)\/move\/$/.exec(url)?.[1]));
        if (placement) Object.assign(placement, { day: body.day, start_time: body.start_time, end_time: body.end_time });
        if (url.endsWith('/create-planned/')) {
          const [{ day, start_time, end_time }] = body.meetings;
          const section = at(99, 199, body.course_code, body.section_label, day, start_time, 75, { end_time, board_id: body.board_id });
          boards[body.board_id].push(section);
          answer = { ok: true, placement: section, placements: [section] };
        } else answer = { ok: true, placement: { ...placement } };
      } else if (url.startsWith('/ops/tw/scenarios/?')) answer = { scenarios: [scenario] };
      else if (url === '/ops/tw/scenarios/1/') answer = { scenario };
      else if (url.startsWith('/ops/tw/boards/?')) answer = { boards: BOARDS };
      else if (/\/boards\/\d+\/$/.test(url)) {
        const id = Number(/(\d+)\/$/.exec(url)[1]);
        answer = { board: BOARDS.find(board => board.id === id), placements: boards[id].map(p => ({ ...p })), slot_config: LECTURES, lab_slot_config: LABS };
      } else if (url.endsWith('/conflicts/')) answer = conflicts || { overlaps: [], instructor_clashes: [], room_clashes: [] };
      else if (url.includes('/plan-lens/')) answer = { plan_lens: lens || { plans: ['AI2', 'DS2'], courses: {}, sections: {} }, ...(url.includes('lanes=1') ? { board_lanes: await lanes() } : {}) };
      else if (url.includes('/planned-slot-candidates/')) answer = { ok: true, status: 'ready', board: { label: 'Term 2' }, candidates: url.includes('/boards/2/') ? planned : [] };
      else answer = { ok: true, candidates: [], instructors: [], budget: [], summary: {} };
      busy -= 1;
    }
    const sent = JSON.stringify(answer);
    return { ok: true, status: 200, headers: { get: () => null }, json: async () => JSON.parse(sent) };
  };
  for (const file of ['shared-utils', 'timetable-meeting-policy', 'timetable-slot-config', 'timetable-section-teacher', 'timetable-programme-mark', 'timetable-said', 'timetable-lane-groups', 'timetable-group-week']) w.eval(read(`static/js/${file}.js`));
  w.eval(`${split}\n;globalThis.__splitAudit = { S, RP, reading: () => splitGroupsRead.promise };`);
  const { S: state, RP: panel, reading } = w.__splitAudit;
  const h = { w, d, state, panel, reading, requests, writes, toasts, boards, busy: () => busy };
  if (open) {
    await wait(() => state.panes[1].boardData && state.planLens.loaded);
    await idle(h);
  }
  return h;
}
const idle = async h => { await settle(); await wait(() => !h.busy() && !h.state.slotAssist.deepRepairLoading && !h.state.planLens.loading); await settle(); };

const pane = (h, idx = 0) => h.d.querySelector(`.tws-pane[data-idx="${idx}"]`);
const tabs = (h, idx = 0) => [...pane(h, idx).querySelectorAll('.gtabs .gtab')].map(tab => plain(tab.getAttribute('aria-label') || tab.textContent));
const openTab = (h, idx = 0) => { const on = pane(h, idx).querySelector('.gtabs .gtab.on'); return plain((on.querySelector('bdi') || on.firstChild).textContent); };
const choose = (h, number, idx = 0) => pane(h, idx).querySelectorAll('.gtabs .gtab')[number].click();
const notes = (h, idx = 0) => [...pane(h, idx).querySelectorAll('.pane-note')].map(note => plain(note.textContent));
const week = (h, idx = 0) => pane(h, idx).querySelector('.week-grid');
const card = (h, id, idx = 0) => week(h, idx).querySelector(`.cell[data-placement-id="${id}"]`);
const cards = (h, idx = 0) => [...week(h, idx).querySelectorAll('.cell.filled')].map(cell => `${plain(cell.querySelector('.cid').textContent)} ${cell.dataset.day} ${cell.dataset.start}`).sort();
const free = (h, day, start, idx = 0) => week(h, idx).querySelector(`.cell:not(.filled)[data-day="${day}"][data-start="${start}"]`);
// What a pane says of the group it shows: whose it is, in its head how many sections and
// whether they clash, and behind that number the classes and the board's students.
const about = (h, idx = 0) => plain(pane(h, idx).dataset.about);
const facts = (h, idx = 0) => plain(pane(h, idx).querySelector('.pane-facts').textContent);
const counted = (h, idx = 0) => plain(pane(h, idx).querySelector('.pane-count').title);
const clashes = (h, idx = 0) => pane(h, idx).querySelectorAll('.pane-facts .pill-status[data-tone="critical"]').length;
const choosing = (h, idx = 0) => plain(pane(h, idx).querySelector('.pane-groups')?.textContent);
const reads = h => h.requests.filter(url => url.endsWith('/student-groups/')).length;
const viewButton = (h, value) => h.d.querySelector(`#twsGroupByToggle [data-group-by="${value}"]`);
const pressed = h => [...h.d.querySelectorAll('#twsGroupByToggle [aria-pressed="true"]')].map(button => button.dataset.groupBy).join();
const click = (h, target, detail = 1) => target.dispatchEvent(new h.w.MouseEvent('click', { bubbles: true, cancelable: true, detail }));
const said = async (h, act) => { const before = h.toasts.length; await act(); await idle(h); return h.toasts.slice(before); };
const wrote = async (h, act) => {
  const before = h.writes.length;
  await act();
  await idle(h);
  return h.writes.slice(before).map(([url, body]) => [url.replace('/ops/tw/', ''), ...Object.values(body).map(value => (typeof value === 'object' ? JSON.stringify(value) : value))].join(' '));
};
const move = (h, id, day, start, end) => h.w.movePlacementToSlot({ placementId: id, targetPaneIdx: 0, sourcePaneIdx: 0, day, start, end });
const tick = h => new Promise(done => h.w.setTimeout(done));
const dragEvent = (h, type) => Object.assign(new h.w.MouseEvent(type, { bubbles: true }), { dataTransfer: { setData() {} } });
/* The class dragged from its cell to another, let go over the row of `start`.
   jsdom draws nothing: every row is 30 pixels here, and the line of the
   suggestions, which show once the drag is on, moves them all down. */
async function drag(h, payload, target, start = target.dataset.start, { atOnce = false } = {}) {
  const rows = [...target.closest('.week-rows, .block-grid').querySelectorAll('.slbl')];
  const suggested = () => Boolean(target.closest('.tws-pane').querySelector('.tws-assist-summary'));
  const top = i => i * 30 + (suggested() ? 34 : 0);
  rows.forEach((label, i) => { label.getBoundingClientRect = () => ({ top: top(i), bottom: top(i) + 30, height: 30 }); });
  const data = {};
  const event = (type, on) => {
    const e = new h.w.MouseEvent(type, { bubbles: true, cancelable: true, clientY: top(rows.findIndex(label => label.dataset.blockStart === start)) + 15 });
    e.dataTransfer = { setData: (_type, value) => { data.value = value; }, getData: () => data.value || JSON.stringify(payload), effectAllowed: '' };
    on.dispatchEvent(e);
  };
  const source = typeof payload === 'number' ? pane(h).querySelector(`.lect-grid .cell[data-placement-id="${payload}"]`) : null;
  if (source) {
    event('dragstart', source);
    if (!atOnce) await tick(h);
    assert.ok(suggested());
  }
  event('drop', target);
  if (source?.isConnected) event('dragend', source);
}
const dropped = (h, payload, target, start) => wrote(h, () => drag(h, payload, target, start));
const deferred = () => { let resolve; const promise = new Promise(done => { resolve = done; }); return { promise, resolve }; };
const G1 = 'AI2 2-1 · 14 regular students · 1 clash';
const CLASH = 'Two classes at the same time: GS104 S1 and AI201 S1, Wed 16:00–16:25';

test('a pane opens on its board’s first group: one whole week, with lectures, English and labs together', async t => {
  const h = await splitView(t);
  assert.equal(pressed(h), 'groups');
  assert.deepEqual(tabs(h), [G1, 'AI2 2-2 · 13 regular students', 'DS2 2-1 · 1 regular student', 'Other sections · 1']);
  assert.deepEqual([...pane(h).querySelectorAll('.gtab')].map(tab => tab.getAttribute('aria-pressed')), ['true', 'false', 'false', 'false']);
  assert.deepEqual([...pane(h).querySelectorAll('.gtab')].map(tab => plain(tab.title)), [
    'AI2 · Term 2 · 2 groups for 27 regular students · Counted on CS112: 20 students a section',
    'AI2 · Term 2 · 2 groups for 27 regular students · Counted on CS112: 20 students a section',
    'DS2 · Term 2 · 1 group for 1 regular student · Counted on CS112: 20 students a section, together with AI2 · Term 2',
    'In none of this board’s groups',
  ]);
  assert.deepEqual(cards(h), ['AI201 S1 WED 16:00', 'CS112 S1 SUN 09:00', 'CS112 S1 TUE 09:00', 'ENG102 S1 MON 13:00', 'GS104 S1 WED 14:45']);
  // A lab says its own time, a lecture in its own row does not; the English
  // class is one cell over the rows of its three hours.
  assert.deepEqual([10, 14, 15].map(id => plain(card(h, id).querySelector('.ctime')?.textContent)), ['', '14:45–16:25', '']);
  const english = card(h, 15).parentElement;
  assert.deepEqual([english.className, english.dataset.covers, english.style.gridArea.replace(/ *\/ */g, '/')], ['week-slot', '13:00 14:30 14:45', '4/3/span 3/auto']);
  assert.equal(week(h).querySelectorAll('[data-day="MON"].cell, [data-day="MON"].week-slot').length, LECTURES.length - 2 + 1, 'one cell for each row but those it covers');
  // No table of English apart; the lab times stay folded below, the group's lab at its own.
  assert.equal(pane(h).querySelectorAll('.english-grid').length, 0);
  const labs = pane(h).querySelector('.lab-block');
  assert.deepEqual([labs.classList.contains('collapsed'), plain(labs.querySelector('.lab-tag').textContent)], [true, 'Lab times']);
  assert.deepEqual([...labs.querySelectorAll('.filled')].map(cell => `${cell.dataset.placementId} ${cell.dataset.day} ${cell.dataset.start}`), ['14 WED 14:45']);
  assert.deepEqual([about(h), facts(h), counted(h)], ['Term 2 · AI2 2-1', '4 sections1 clash', '5 classes · 30 students']);
  assert.equal(choosing(h), '');
  choose(h, 1);
  assert.deepEqual(cards(h), ['CS112 S2 MON 10:30', 'ENG102 S1 MON 13:00', 'GS104 S1 WED 14:45']);
  choose(h, 3);
  assert.deepEqual([cards(h), about(h), facts(h)], [['STAT103 S3 THU 09:00'], 'Term 2 · Other sections', '1 sectionNo clash'], 'every section of the board is somewhere');
  assert.equal(reads(h), 1);
  assert.deepEqual(h.writes, [], 'looking writes nothing');
});

test('two classes of a group at the same time, and a course without a time, are said above its week', async t => {
  const h = await splitView(t);
  assert.deepEqual(notes(h), [CLASH, 'Not placed yet: STAT101']);
  assert.deepEqual([...week(h).querySelectorAll('.week-clash')].map(cell => cell.dataset.placementId), ['14', '80']);
  assert.match(plain(card(h, 14).title), /^GS104 S1 · Room R1 · 30 seats · 14:45–16:25 · At the same time as another class of this group$/);
  assert.deepEqual([facts(h), clashes(h)], ['4 sections1 clash', 1]);
  assert.deepEqual([...pane(h).querySelectorAll('.gtab')].map(tab => tab.querySelectorAll('.clash-dot').length), [1, 0, 0, 0]);
  // Only in that group: the lab is in the second one too.
  choose(h, 1);
  assert.deepEqual([notes(h), week(h).querySelectorAll('.week-clash').length], [[], 0]);
  assert.equal(clashes(h), 0);
  choose(h, 3);
  assert.deepEqual(notes(h), []);
  // Moved apart, the words and the marks go; two clashes are said one after the other.
  choose(h, 0);
  await wrote(h, () => move(h, 11, 'MON', '13:00', '14:15'));
  assert.equal(notes(h)[0], 'Two classes at the same time: CS112 S1 and ENG102 S1, Mon 13:00–14:15; GS104 S1 and AI201 S1, Wed 16:00–16:25');
  assert.equal(tabs(h)[0], 'AI2 2-1 · 14 regular students · 2 clashes');
  await wrote(h, () => move(h, 11, 'TUE', '09:00', '10:15'));
  await wrote(h, () => move(h, 14, 'TUE', '14:45', '16:25'));
  assert.deepEqual([notes(h), week(h).querySelectorAll('.week-clash').length], [['Not placed yet: STAT101'], 0]);
});

test('a class the table has no cell for is named, never dropped in silence', async t => {
  const h = await splitView(t, { change: boards => { boards[2][0].day = 'SAT'; } });
  assert.deepEqual(notes(h).slice(1), ['Not placed yet: STAT101', 'No cell in these tables: CS112 S1 SAT 09:00–10:15']);
  assert.deepEqual(cards(h).filter(line => line.startsWith('CS112')), ['CS112 S1 TUE 09:00']);
});

test('classes of one time stand in one cell, each with its own time', async t => {
  const h = await splitView(t, { change: boards => {
    Object.assign(boards[8][0], { day: 'MON', start_time: '14:45', end_time: '16:00' });
    Object.assign(boards[2][1], { day: 'MON', start_time: '13:00', end_time: '14:15' });
    Object.assign(boards[2][3], { day: 'SUN', start_time: '09:00', end_time: '10:40' });
  } });
  const inCell = id => [...card(h, id).parentElement.querySelectorAll('.cell')].map(cell => `${plain(cell.querySelector('.cid').textContent)} ${plain(cell.querySelector('.ctime')?.textContent)}`.trim());
  assert.deepEqual(inCell(15), ['CS112 S1 13:00–14:15', 'ENG102 S1', 'AI201 S1 14:45–16:00'], 'over three rows each class but the English one says its time');
  assert.deepEqual(inCell(14), ['CS112 S1', 'GS104 S1 09:00–10:40'], 'in one row the one of another time does');
  assert.equal(card(h, 15).parentElement.querySelectorAll(':scope > .tws-block-toggle').length, 3, 'a toggle for each row covered');
  assert.equal(notes(h)[0], 'Two classes at the same time: CS112 S1 and GS104 S1, Sun 09:00–10:15; CS112 S1 and ENG102 S1, Mon 13:00–14:15; ENG102 S1 and AI201 S1, Mon 14:45–16:00');
});

test('a class taught on another board is drawn dashed and changed on its own board', async t => {
  let h = null, late = null;
  h = await splitView(t, {
    conflicts: { overlaps: [{ ids: [80, 81], sections: ['AI201 S1', 'AI201 S2'] }], instructor_clashes: [], room_clashes: [] },
    groups: () => (late ? late.promise : GROUPS({ boards: h?.boards || PLACEMENTS() })),
  });
  const away = card(h, 80);
  assert.deepEqual([away.classList.contains('away'), away.draggable, plain(away.querySelector('.cboard').textContent), away.classList.contains('clash')], [true, false, 'on Term 8', false]);
  assert.match(plain(away.title), /^AI201 S1 · Room R1 · 30 seats · 16:00–17:15 · on Term 8 · At the same time as another class of this group$/);
  assert.equal(week(h).querySelectorAll('.away').length, 1);
  assert.deepEqual(await said(h, () => click(h, away)), [['info', 'This class is on Term 8; change it on that board.']]);
  // It lights up there too, and is not selected here: no suggestions, no drawer.
  assert.deepEqual([...h.d.querySelectorAll('.tws-pane .cell.highlight')].map(cell => cell.closest('.tws-pane').dataset.idx), ['0', '1']);
  assert.deepEqual([h.state.selectedPlacementId, h.state.slotAssist.active, week(h).querySelectorAll('.selected').length], [null, false, 0]);
  away.dispatchEvent(new h.w.MouseEvent('dblclick', { bubbles: true, cancelable: true, detail: 2 }));
  assert.equal(h.d.getElementById('twsDrawer')?.classList.contains('open') || false, false);
  // Changed on its board, it is drawn where it is now as soon as that is read,
  // and the groups stay.
  late = deferred();
  await wrote(h, () => h.w.movePlacementToSlot({ placementId: 80, targetPaneIdx: 1, sourcePaneIdx: 1, day: 'THU', start: '13:00', end: '14:15' }));
  assert.equal(card(h, 80).dataset.day, 'WED');
  const read = h.reading();
  late.resolve(GROUPS({ boards: h.boards }));
  await read;
  assert.equal(card(h, 80).dataset.day, 'THU');
  assert.deepEqual([openTab(h), notes(h)], ['AI2 2-1', ['Not placed yet: STAT101']]);
  assert.equal(choosing(h), '');
});

test('the chosen group keeps its pane through a redraw, and the keyboard its place on the tab', async t => {
  const h = await splitView(t);
  const second = pane(h).querySelectorAll('.gtab')[1];
  second.focus();
  click(h, second);
  assert.equal(h.d.activeElement.getAttribute('aria-pressed'), 'true');
  assert.equal(openTab(h), 'AI2 2-2');
  // An answer that changes the panes draws them all again.
  await h.w.readSplitGroups({ renew: true });
  assert.deepEqual([openTab(h), openTab(h, 1)], ['AI2 2-2', 'AI2']);
  assert.ok(h.d.activeElement !== second && h.d.activeElement.matches('.tws-pane[data-idx="0"] .gtab.on'), 'the new button of the same tab');
  // Another board in the pane starts on its own first group.
  await h.w.setPaneBoard(0, 8);
  await h.w.setPaneBoard(0, 2);
  assert.equal(openTab(h), 'AI2 2-1');
});

test('the groups stay while the user edits; the pane says how many would change, and Refresh takes them', async t => {
  let swap = false;
  let h = null;
  h = await splitView(t, { groups: () => GROUPS({ swap, boards: h?.boards || PLACEMENTS() }) });
  swap = true;
  assert.deepEqual(await wrote(h, () => move(h, 12, 'TUE', '13:00', '14:15')), ['placements/12/move/ TUE 13:00 14:15']);
  await wait(() => choosing(h) !== '');
  assert.equal(reads(h), 2, 'an edit asks once');
  assert.equal(choosing(h), '2 groups would change Refresh groups');
  assert.equal(choosing(h, 1), '', 'the other board’s groups would not');
  assert.ok(card(h, 10) && !card(h, 12), 'the groups drawn are the same');
  choose(h, 1);
  assert.equal(card(h, 12).dataset.day, 'TUE', 'each class is where it is now');
  // From the keyboard: it stays on the button while its line is written again,
  // and in its pane, on the open group, when the button goes.
  const refresh = () => pane(h).querySelector('[data-action="refresh-groups"]');
  refresh().focus();
  h.w.syncSplitGroupsStatus();
  assert.equal(h.d.activeElement, refresh());
  click(h, refresh());
  assert.equal(choosing(h), 'Choosing the student groups…');
  assert.ok(h.d.activeElement.matches('.tws-pane[data-idx="0"] .gtab.on'));
  await wait(() => choosing(h) === '');
  assert.ok(h.d.activeElement.matches('.tws-pane[data-idx="0"] .gtab.on'));
  assert.deepEqual([reads(h), openTab(h), Boolean(card(h, 10)), card(h, 12)], [3, 'AI2 2-2', true, null]);
});

test('new groups at once when the old ones could not hold the sections', async t => {
  let placed = [110, 112, 114, 115, 116, 180, 181], swap = false;
  const h = await splitView(t, { groups: () => GROUPS({ placed, swap }) });
  placed = placed.slice(1);
  swap = true;
  await wrote(h, () => move(h, 16, 'TUE', '13:00', '14:15'));
  await wait(() => card(h, 12));
  assert.deepEqual([card(h, 10), choosing(h)], [null, '']);
});

test('one read at a time: what the user edits during it is read once, when it ends', async t => {
  const answers = [];
  let first = true;
  const h = await splitView(t, { groups: () => { if (first) { first = false; return GROUPS(); } const one = deferred(); answers.push(one); return one.promise; } });
  await wrote(h, () => move(h, 11, 'TUE', '10:30', '11:45'));
  await wrote(h, () => move(h, 11, 'TUE', '13:00', '14:15'));
  await wrote(h, () => move(h, 11, 'TUE', '09:00', '10:15'));
  assert.equal(answers.length, 1, 'the edits wait for the read in flight');
  answers[0].resolve(GROUPS({ swap: true }));
  await wait(() => answers.length === 2);
  assert.equal(choosing(h), '', 'an overtaken answer is not taken');
  answers[1].resolve(GROUPS());
  await idle(h);
  assert.deepEqual([reads(h), choosing(h)], [3, '']);
});

test('an answer for a timetable opened before is never drawn', async t => {
  const answers = [];
  const h = await splitView(t, { groups: () => { const one = deferred(); answers.push(one); return one.promise; }, fast: true });
  await h.w.onScenarioChange();
  assert.equal(answers.length, 2, 'the timetable opened now has its own read');
  answers[1].resolve(GROUPS());
  await wait(() => openTab(h) === 'AI2 2-1');
  answers[0].resolve(GROUPS({ swap: true }));
  await idle(h);
  assert.deepEqual([Boolean(card(h, 10)), card(h, 12), choosing(h)], [true, null, '']);
  // Nor kept for the timetable opened next, under a view that asks for no groups.
  h.w.readSplitGroups({ renew: true });
  click(h, viewButton(h, 'section'));
  await h.w.onScenarioChange();
  answers[2].resolve(GROUPS({ swap: true }));
  await idle(h);
  assert.deepEqual([h.state.studentGroups.held, h.state.studentGroups.latest], [null, null]);
  click(h, viewButton(h, 'groups'));
  await wait(() => answers.length === 4);
  answers[3].resolve(GROUPS());
  await wait(() => openTab(h) === 'AI2 2-1' && card(h, 10));
});

test('an answer never redraws the panes under a card being dragged', async t => {
  let held = null;
  const h = await splitView(t, { groups: () => (held ? held.promise : GROUPS()) });
  held = deferred();
  h.w.readSplitGroups({ renew: true });
  const dragged = card(h, 10);
  dragged.dispatchEvent(dragEvent(h, 'dragstart'));
  held.resolve(GROUPS({ swap: true }));
  await idle(h);
  assert.ok(dragged.isConnected);
  dragged.dispatchEvent(dragEvent(h, 'dragend'));
  await wait(() => card(h, 12));
  assert.equal(h.state.dragSource, null);
  // A drag given up leaves nothing to wait for either.
  card(h, 12).dispatchEvent(dragEvent(h, 'dragstart'));
  assert.ok(h.state.dragSource);
  card(h, 12).dispatchEvent(dragEvent(h, 'dragend'));
  assert.equal(h.state.dragSource, null);
});

test('the suggestions of a drag begin once it is on: Safari gives up one whose class moves from under the pointer', async t => {
  const h = await splitView(t);
  for (const view of ['groups', 'programme']) {
    click(h, viewButton(h, view));
    const dragged = pane(h).querySelector('.lect-grid .cell[data-placement-id="12"]') || (choose(h, 1), card(h, 12));
    dragged.dispatchEvent(dragEvent(h, 'dragstart'));
    assert.deepEqual([h.state.slotAssist.active, pane(h).querySelector('.tws-assist-summary')], [false, null], view);
    await tick(h);
    assert.deepEqual([h.state.slotAssist.active, h.state.slotAssist.placementId, Boolean(pane(h).querySelector('.tws-assist-summary'))], [true, 12, true], view);
    dragged.dispatchEvent(dragEvent(h, 'dragend'));
    assert.equal(h.state.slotAssist.active, false);
    // One given up at once has none.
    dragged.dispatchEvent(dragEvent(h, 'dragstart'));
    dragged.dispatchEvent(dragEvent(h, 'dragend'));
    await tick(h);
    assert.equal(h.state.slotAssist.active, false, view);
  }
});

test('the panes wait a moment for their first groups, then show the section numbers until they come', async t => {
  const answer = deferred();
  const h = await splitView(t, { groups: () => answer.promise, open: false });
  await wait(() => h.requests.includes('/ops/tw/boards/2/conflicts/') && !h.busy());
  await settle();
  assert.equal(h.state.panes[0].boardData, null, 'no other grouping flashes by');
  answer.resolve(GROUPS());
  await wait(() => h.state.panes[0].boardData);
  assert.equal(openTab(h), 'AI2 2-1');

  const slow = deferred();
  const late = await splitView(t, { groups: () => slow.promise, fast: true });
  assert.deepEqual([tabs(late).map(label => label.slice(0, 2)), choosing(late), notes(late)], [['G1', 'G2', 'G3'], 'Choosing the student groups…', []]);
  slow.resolve(GROUPS());
  await wait(() => choosing(late) === '');
  assert.deepEqual([openTab(late), reads(late)], ['AI2 2-1', 1]);
});

test('the first groups are drawn even when an edit overtook them, and read once more', async t => {
  const answers = [];
  const h = await splitView(t, { groups: () => { const one = deferred(); answers.push(one); return one.promise; }, fast: true });
  await wrote(h, () => move(h, 11, 'TUE', '10:30', '11:45'));
  answers[0].resolve(GROUPS());
  await wait(() => answers.length === 2);
  assert.equal(openTab(h), 'AI2 2-1');
  answers[1].resolve(GROUPS({ swap: true }));
  await wait(() => choosing(h) !== '');
  assert.equal(choosing(h), '2 groups would change Refresh groups');
});

test('groups that cannot be shown say why and leave the programme lanes', async t => {
  const LANE = 'Showing the programme lanes instead.';
  const none = await splitView(t, { lanes: () => ({ ...LANES(), 8: { ...LANES()[8], health: { AI2: { students: 3 } } } }) });
  assert.deepEqual([notes(none, 1), tabs(none, 1)], [[`No groups of regular students on this board. ${LANE}`], ["AI2 2Can't register: 3"]], 'the lanes with their own warnings');
  const unknown = await splitView(t, { groups: () => ({ known: false, programmes: [], placed: [], boards: {} }) });
  assert.deepEqual([notes(unknown), tabs(unknown), choosing(unknown)], [[`This timetable holds no student numbers, so it has no student groups. ${LANE}`], ['AI2 5'], '']);
  let answer = null;
  const failed = await splitView(t, { groups: () => answer });
  assert.deepEqual([notes(failed), tabs(failed), choosing(failed)], [[`The student groups could not be chosen. ${LANE}`], ['AI2 5'], 'Refresh groups']);
  assert.equal(reads(failed), 1, 'it does not ask again by itself');
  answer = GROUPS();
  pane(failed).querySelector('[data-action="refresh-groups"]').focus();
  click(failed, failed.d.activeElement);
  assert.ok(failed.d.activeElement.matches('.tws-pane[data-idx="0"] .gtab-lane.on'), 'the open tab, a lane’s');
  await wait(() => choosing(failed) === '');
  assert.deepEqual([openTab(failed), reads(failed)], ['AI2 2-1', 2]);
  assert.ok(failed.d.activeElement.matches('.tws-pane[data-idx="0"] .gtab.on'));
  // Failed later, the groups drawn stay.
  answer = null;
  await wrote(failed, () => move(failed, 11, 'TUE', '10:30', '11:45'));
  await wait(() => choosing(failed) !== '');
  assert.deepEqual([choosing(failed), openTab(failed)], ['The groups could not be chosen again; the last ones stay. Refresh groups', 'AI2 2-1']);
  const drawn = card(failed, 10);
  await failed.w.readSplitGroups({ renew: true });
  assert.ok(drawn.isConnected, 'nothing new is no reason to draw the panes again');
  // The user’s own request, and one that brings nothing new, end as well.
  answer = GROUPS({ boards: failed.boards });
  click(failed, pane(failed).querySelector('[data-action="refresh-groups"]'));
  await wait(() => choosing(failed) === '');
});

test('the pane’s Reload reads its board and the newest groups', async t => {
  let swap = false;
  const h = await splitView(t, { groups: () => GROUPS({ swap }) });
  swap = true;
  const before = h.requests.length;
  click(h, pane(h).querySelector('[data-action="reload"]'));
  await wait(() => card(h, 12));
  assert.deepEqual(h.requests.slice(before).sort(), ['/ops/tw/boards/2/', '/ops/tw/boards/2/conflicts/', '/ops/tw/scenarios/1/student-groups/']);
  assert.equal(card(h, 10), null);
});

test('the view is one choice with the main workspace, kept in this browser', async t => {
  const h = await splitView(t);
  const tones = () => Object.fromEntries([...pane(h).querySelectorAll('.tws-lane-chip')].map(chip => [plain(chip.textContent).slice(0, 3), chip.dataset.laneTone]));
  const groupTones = tones();
  assert.equal(new Set(Object.values(groupTones)).size, 2, 'a colour for each programme');
  const lensReads = () => h.requests.filter(url => url.includes('/plan-lens/')).length;
  const before = [reads(h), lensReads()];
  click(h, viewButton(h, 'programme'));
  await idle(h);
  assert.deepEqual([pressed(h), h.w.localStorage.getItem('tw.boardGrouping'), tabs(h), week(h), notes(h)], ['programme', 'programme', ['AI2 5'], null, []]);
  assert.equal(pane(h).querySelector('.pane-groups'), null);
  assert.equal(tones().AI2, groupTones.AI2, 'the same colour in both views');
  assert.ok(pane(h).querySelector('.english-grid .filled') && pane(h).querySelector('.lab-grid .filled'), 'the lanes as before');
  click(h, viewButton(h, 'section'));
  await idle(h);
  assert.deepEqual([pressed(h), h.w.localStorage.getItem('tw.boardGrouping'), tabs(h).map(label => label.slice(0, 2))], ['section', 'section', ['G1', 'G2', 'G3']]);
  click(h, viewButton(h, 'groups'));
  await idle(h);
  assert.deepEqual([pressed(h), h.w.localStorage.getItem('tw.boardGrouping'), openTab(h)], ['groups', 'groups', 'AI2 2-1']);
  assert.deepEqual([reads(h), lensReads()], before, 'nothing was edited: nothing is read again');
  assert.equal(h.w.localStorage.getItem('tw.groupBy'), null, 'the older key is only read');
});

for (const [name, stored, expected] of [
  ['the groups are the first view', {}, 'groups'],
  ['someone who grouped by section number still does', { 'tw.groupBy': 'section' }, 'section'],
  ['someone who had the lanes, the older default, opens on the groups', { 'tw.groupBy': 'programme' }, 'groups'],
  ['the lanes chosen since stay', { 'tw.boardGrouping': 'programme', 'tw.groupBy': 'section' }, 'programme'],
  ['the groups chosen since stay', { 'tw.boardGrouping': 'groups', 'tw.groupBy': 'section' }, 'groups'],
  ['a value no page wrote is no choice', { 'tw.boardGrouping': 'week' }, 'groups'],
]) {
  test(`the saved view: ${name}`, async t => {
    const h = await splitView(t, { stored });
    assert.equal(pressed(h), expected);
    assert.equal(Boolean(week(h)), expected === 'groups');
    assert.equal(reads(h), expected === 'groups' ? 1 : 0, 'the groups are read only for their own view');
    assert.equal(h.requests.some(url => url.endsWith('/plan-lens/?lanes=1')), expected !== 'section');
  });
}

test('chosen later, the view takes the newest groups and asks again for ones that failed', async t => {
  let answer = null;
  const late = deferred();
  const h = await splitView(t, { groups: () => answer, lanes: () => late.promise, stored: { 'tw.boardGrouping': 'section' } });
  assert.equal(reads(h), 0);
  click(h, viewButton(h, 'groups'));
  await wait(() => notes(h).length > 0);
  assert.deepEqual([notes(h), h.state.lanes], [['The student groups could not be chosen.'], null], 'the section numbers until the lanes are in');
  late.resolve(LANES());
  await wait(() => h.state.lanes);
  await idle(h);
  assert.deepEqual([reads(h), tabs(h), notes(h)], [1, ['AI2 5'], ['The student groups could not be chosen. Showing the programme lanes instead.']]);
  answer = GROUPS();
  click(h, viewButton(h, 'groups'));
  await wait(() => openTab(h) === 'AI2 2-1');
  // Edited under another view, the groups are chosen anew when it is opened again.
  click(h, viewButton(h, 'section'));
  await wrote(h, () => move(h, 11, 'TUE', '10:30', '11:45'));
  assert.equal(reads(h), 2);
  answer = GROUPS({ swap: true });
  click(h, viewButton(h, 'groups'));
  await wait(() => reads(h) === 3 && choosing(h) === '');
  assert.deepEqual([card(h, 10), Boolean(card(h, 12))], [null, true]);
  // The ones that would have changed too, already read.
  answer = GROUPS();
  await wrote(h, () => move(h, 11, 'TUE', '09:00', '10:15'));
  await wait(() => choosing(h) !== '');
  assert.equal(choosing(h), '2 groups would change Refresh groups');
  click(h, viewButton(h, 'programme'));
  click(h, viewButton(h, 'groups'));
  assert.deepEqual([Boolean(card(h, 10)), card(h, 12), choosing(h), reads(h)], [true, null, '', 4]);
});

test('a drop on a week gives a class the time drawn there: a lecture its row, a lab a lab time of the row', async t => {
  const h = await splitView(t);
  assert.deepEqual(await dropped(h, 11, free(h, 'THU', '10:50')), ['placements/11/move/ THU 10:50 12:05']);
  // The lab: the row of 16:00 means the lab time drawn in it, that of 10:30 the nearest one.
  assert.deepEqual(await dropped(h, 14, free(h, 'TUE', '16:00')), ['placements/14/move/ TUE 16:30 18:10']);
  assert.deepEqual(await dropped(h, 14, free(h, 'SUN', '10:30')), ['placements/14/move/ SUN 10:45 12:25']);
  assert.deepEqual(await dropped(h, 14, card(h, 14)), [], 'its own row is no move');
  assert.deepEqual(await dropped(h, 14, free(h, 'TUE', '10:50')), ['placements/14/move/ TUE 10:45 12:25'], 'that row on another day is');
  // Over the English class, the row under the pointer counts, with its own suggestion.
  assert.deepEqual(await dropped(h, 11, card(h, 15), '14:45'), ['placements/11/move/ MON 14:45 16:00']);
  assert.equal(h.state.undoStack.length, 5, 'each move can be undone');
  // Let go where it is drawn, a class at a time of its own keeps it; an English
  // one asks for no pattern, over any of its rows.
  await wrote(h, () => move(h, 11, 'TUE', '09:10', '10:25'));
  assert.deepEqual(await dropped(h, 11, card(h, 11)), []);
  assert.deepEqual(await dropped(h, 11, free(h, 'THU', '10:50')), ['placements/11/move/ THU 10:50 12:05']);
  const asked = [];
  h.w.switchEnglishSplitPattern = id => { asked.push(id); };
  assert.deepEqual([await dropped(h, 15, card(h, 15), '14:30'), asked], [[], []]);
  assert.deepEqual([await dropped(h, 15, free(h, 'TUE', '10:30')), asked], [[], [15]]);
  // A time no class may take is not the nearest one either.
  h.state.panes[0].boardData.lab_slot_config = [...LABS, { start: '10:30', end: '12:10', policy_only: true }];
  h.w.renderPane(0);
  assert.deepEqual(await dropped(h, 14, free(h, 'MON', '10:30')), ['placements/14/move/ MON 10:45 12:25']);
  // Of two lab times in a row, the suggested one.
  h.state.panes[0].boardData.lab_slot_config = [...LABS, { start: '15:00', end: '16:40' }];
  h.w.renderPane(0);
  const order = h.w.compareOutcomeCandidates;
  h.w.compareOutcomeCandidates = (a, b) => b.start.localeCompare(a.start);
  assert.deepEqual(await dropped(h, 14, free(h, 'THU', '14:45')), ['placements/14/move/ THU 15:00 16:40']);
  h.w.compareOutcomeCandidates = order;
  h.state.panes[0].boardData.lab_slot_config = [...LABS, { start: '15:00', end: '16:40' }];
  assert.deepEqual(await dropped(h, 14, card(h, 14)), [], 'nor is its own row, whichever of the two it has');
  // The evening times are for online classes only: a row with nothing else says so.
  const evening = await splitView(t, { change: () => {}, groups: () => GROUPS() });
  evening.state.panes[0].boardData.lab_slot_config = LABS.filter(slot => slot.online_only || slot.start === '09:00');
  evening.w.renderPane(0);
  let writes = null;
  const toasts = await said(evening, async () => { writes = await dropped(evening, 14, free(evening, 'TUE', '16:00')); });
  assert.deepEqual([writes, toasts], [[], [['warning', 'The evening times in this row are for online classes only. Drop the class on another row.']]]);
});

test('a drop uses the suggestion of the time it means, never the first row’s', async t => {
  const h = await splitView(t);
  const taken = [];
  const apply = h.w.applyCandidateMove;
  h.w.applyCandidateMove = args => { taken.push([args.day, args.start, args.end, args.candidate?.start ?? null]); };
  await drag(h, 11, card(h, 15), '14:45');
  await drag(h, 11, card(h, 15), '13:00');
  await drag(h, 14, free(h, 'TUE', '16:00'));
  h.w.applyCandidateMove = apply;
  assert.deepEqual(taken, [['MON', '14:45', '16:00', '14:45'], ['MON', '13:00', '14:15', '13:00'], ['TUE', '16:30', '18:10', '16:30']]);
});

test('a drop before the drag’s own suggestions takes none of the class selected before', async t => {
  const h = await splitView(t);
  const taken = [];
  const apply = h.w.applyCandidateMove;
  h.w.applyCandidateMove = args => { taken.push([args.placementId, args.day, args.start, args.candidate?.start ?? null]); };
  for (const view of ['groups', 'programme']) {
    click(h, viewButton(h, view));
    const lectures = pane(h).querySelector('.lect-grid');
    for (const atOnce of [true, false]) {
      click(h, lectures.querySelector('[data-placement-id="11"]'));
      await idle(h);
      const target = lectures.querySelector('.cell:not(.filled)[data-day="THU"][data-start="10:50"]');
      assert.deepEqual([h.state.slotAssist.placementId, Boolean(target.dataset.slotAssistKey)], [11, true], view);
      await drag(h, 10, target, '10:50', { atOnce });
    }
  }
  h.w.applyCandidateMove = apply;
  assert.deepEqual(taken, [[10, 'THU', '10:50', null], [10, 'THU', '10:50', '10:50'], [10, 'THU', '10:50', null], [10, 'THU', '10:50', '10:50']]);
});

test('a selected lab’s suggestions stand in the rows of the week; the second click moves it to the lab’s own time', async t => {
  const h = await splitView(t);
  click(h, card(h, 14));
  await idle(h);
  assert.equal(h.state.slotAssist.kind, 'lab');
  assert.deepEqual([...h.d.querySelectorAll('.cell.selected')].map(cell => cell.closest('.week-labs, .week-grid').classList.contains('week-grid')), [true, false], 'here and at its lab time');
  const row = free(h, 'TUE', '16:00');
  assert.equal(row.dataset.slotAssistKey, h.w.slotAssistKey('lab', 'TUE', '16:30'));
  assert.match(row.title, /^TUE 16:30-18:10 \| /);
  assert.equal(free(h, 'TUE', '10:50').dataset.slotAssistKey, h.w.slotAssistKey('lab', 'TUE', '10:45'), 'the row the lab time is drawn in');
  assert.equal(free(h, 'TUE', '10:30').dataset.slotAssistKey, undefined, 'one row for each lab time');
  assert.deepEqual(await wrote(h, () => click(h, row)), [], 'the first click shows it');
  assert.ok(row.classList.contains('assist-preview') && h.state.slotAssist.pendingMove.start === '16:30');
  // The groups arriving meanwhile draw the panes again and keep all of it.
  await h.w.readSplitGroups({ renew: true });
  const again = free(h, 'TUE', '16:00');
  assert.ok(again !== row && again.classList.contains('assist-preview') && again.querySelector('.slot-assist-badge') && card(h, 14).classList.contains('selected'));
  assert.deepEqual(await wrote(h, () => click(h, again)), ['placements/14/move/ TUE 16:30 18:10']);
});

test('the lens, read again after an edit, draws the panes anew and keeps the class selected, its suggestions and the keyboard', async t => {
  const h = await splitView(t);
  const drawn = () => pane(h).querySelector('.lect-grid [data-placement-id="11"]');
  for (const [view, button] of [['groups', '.gtab.on'], ['programme', '.gtab-lane.on']]) {
    click(h, viewButton(h, view));
    click(h, drawn());
    await idle(h);
    pane(h).querySelector(button).focus();
    const before = drawn();
    await h.w.loadPlanLens({ rerender: true });
    assert.notEqual(drawn(), before);
    assert.deepEqual([drawn().classList.contains('selected'), Boolean(pane(h).querySelector('.tws-assist-summary')), pane(h).querySelectorAll('.lect-grid .slot-assist-badge').length > 5], [true, true, true], view);
    assert.ok(h.d.activeElement.isConnected && h.d.activeElement.matches(`.tws-pane[data-idx="0"] ${button}`), view);
    // A drag goes on: its own suggestions, and nothing selected.
    h.w.clearSlotAssist();
    const dragged = drawn();
    dragged.dispatchEvent(dragEvent(h, 'dragstart'));
    await tick(h);
    await h.w.loadPlanLens({ rerender: true });
    assert.deepEqual([drawn() === dragged, drawn().classList.contains('selected'), Boolean(pane(h).querySelector('.tws-assist-summary'))], [false, false, true], view);
    assert.match(h.d.getElementById('twsStatusHover').textContent, /^Dragging CS112 S1/);
    dragged.dispatchEvent(dragEvent(h, 'dragend'));
  }
});

test('suggestions from before an Undo stay off the screen when the lens draws the panes anew', async t => {
  const h = await splitView(t);
  const lectures = () => pane(h).querySelector('.lect-grid');
  const drawn = () => h.d.querySelectorAll('.tws-assist-summary, .slot-assist-badge, .cell.selected').length;
  for (const view of ['groups', 'programme']) {
    click(h, viewButton(h, view));
    await dropped(h, 11, lectures().querySelector('.cell:not(.filled)[data-day="THU"][data-start="10:50"]'));
    click(h, lectures().querySelector('[data-placement-id="10"]'));
    await idle(h);
    assert.ok(drawn() > 5, view);
    const before = lectures();
    await h.w.doUndo();
    await idle(h);
    assert.deepEqual([lectures() === before, drawn(), h.state.undoStack.length], [false, 0, 0], view);
  }
});

test('a selected lecture’s suggestions skip the rows an English class covers', async t => {
  const h = await splitView(t);
  click(h, card(h, 11));
  await idle(h);
  assert.equal(free(h, 'MON', '10:30').dataset.slotAssistKey, h.w.slotAssistKey('lect', 'MON', '10:30'));
  assert.equal(card(h, 15).dataset.slotAssistKey, h.w.slotAssistKey('lect', 'MON', '13:00'));
  assert.equal(card(h, 15).querySelector('.slot-assist-badge'), null, 'a cell that holds a class is no empty target');
  const covered = h.state.slotAssist.candidates.get(h.w.slotAssistKey('lect', 'MON', '14:30'));
  assert.equal(h.w.slotCellForCandidate(0, covered), card(h, 15), 'the class over the row stands for it');
  assert.deepEqual(await wrote(h, () => click(h, free(h, 'MON', '10:50'))), []);
  assert.deepEqual(await wrote(h, () => click(h, free(h, 'MON', '10:50'))), ['placements/11/move/ MON 10:50 12:05']);
});

test('a planned section dropped on a week shows its own targets; on the lanes it is placed there as before', async t => {
  const payload = { type: 'create_planned', course_code: 'AI301', course_key: 'AI301', course_name: 'AI301', section_label: 'S1', max_per_section: 30 };
  const meeting = { day: 'TUE', start: '16:30', end: '18:10', kind: 'lab' };
  const h = await splitView(t, { planned: [{ ...meeting, meetings: [meeting], rank: 1, critical_count: 0, warning_count: 0 }] });
  assert.deepEqual(await dropped(h, payload, free(h, 'TUE', '10:30')), []);
  assert.equal(h.state.createAssist.active, true);
  const labs = pane(h).querySelector('.week-labs');
  assert.equal(labs.classList.contains('collapsed'), false, 'a lab’s target opens the lab times');
  const target = labs.querySelector('[data-create-assist-key]');
  assert.deepEqual([target.dataset.day, target.dataset.start], ['TUE', '16:30']);
  // Kept when an answer draws the panes again.
  await h.w.readSplitGroups({ renew: true });
  assert.ok(pane(h).querySelector('.week-labs:not(.collapsed) [data-create-assist-key]'));
  assert.deepEqual(await wrote(h, () => click(h, pane(h).querySelector('.week-labs [data-create-assist-key]'))),
    ['placements/create-planned/ 2 AI301 AI301 AI301 S1 [{"day":"TUE","start_time":"16:30","end_time":"18:10"}] 30']);
  const lanes = await splitView(t, { stored: { 'tw.boardGrouping': 'programme' } });
  const cell = pane(lanes).querySelector('.lect-grid .cell[data-day="TUE"][data-start="10:30"]');
  assert.deepEqual(await dropped(lanes, payload, cell), ['placements/create-planned/ 2 AI301 AI301 AI301 S1 [{"day":"TUE","start_time":"10:30","end_time":"11:45"}] 30']);
  // English opens its own choice of patterns on a week too.
  const english = await splitView(t);
  const asked = [];
  english.w.chooseEnglishSplitCreate = (chosen, idx) => asked.push([chosen.course_code, idx]);
  assert.deepEqual(await dropped(english, { ...payload, course_code: 'ENG101', course_key: 'ENG101' }, free(english, 'TUE', '10:30')), []);
  assert.deepEqual([asked, english.state.createAssist.active], [[['ENG101', 0]], false]);
});

test('block mode opens the lab times beside the week, and each row an English class covers has its toggle', async t => {
  const h = await splitView(t);
  const labs = () => pane(h).querySelector('.week-labs');
  const toggles = [...card(h, 15).parentElement.querySelectorAll('.tws-block-toggle')];
  assert.deepEqual(toggles.map(toggle => toggle.dataset.start), ['13:00', '14:30', '14:45']);
  assert.deepEqual(toggles.map(toggle => toggle.style.insetBlockStart), ['', 'calc(33.3333% + 1px)', 'calc(66.6667% + 1px)'], 'each at its own row');
  assert.equal(labs().classList.contains('collapsed'), true);
  h.w.setBlockMode(true);
  assert.equal(labs().classList.contains('collapsed'), false);
  h.w.renderPane(0);
  assert.equal(labs().classList.contains('collapsed'), false, 'also when the pane is drawn again');
  h.w.setBlockMode(false);
  assert.equal(labs().classList.contains('collapsed'), true);
  // Opened by the user, they stay open.
  click(h, labs().querySelector('.block-head'));
  h.w.setBlockMode(true);
  h.w.setBlockMode(false);
  assert.equal(labs().classList.contains('collapsed'), false);
  h.w.renderPane(0);
  assert.equal(labs().classList.contains('collapsed'), false);
  // On a short screen as well, where the older views only made the table taller.
  h.w.matchMedia = () => ({ matches: true });
  click(h, labs().querySelector('.block-head'));
  assert.equal(labs().classList.contains('collapsed'), true);
  click(h, labs().querySelector('.block-head'));
  assert.equal(labs().classList.contains('collapsed'), false);
  // A blocked time is marked in the row, with its words.
  h.state.scenarioMeta.blocked_slots = [{ day: 'SUN', start: '10:30' }];
  h.w.renderPane(0);
  assert.deepEqual([free(h, 'SUN', '10:30').classList.contains('blocked'), free(h, 'SUN', '10:30').title, free(h, 'SUN', '10:50').title], [true, 'Blocked slot', '10:50–12:05']);
});

test('Selection names the groups that use the section', async t => {
  let h = await splitView(t);
  const line = async id => {
    h.w.openSelectionInspector();
    click(h, h.d.querySelector(`.tws-pane .cell[data-placement-id="${id}"]:not(.away)`));
    await idle(h);
    const field = [...h.d.querySelectorAll('.tws-sel-field')].find(row => plain(row.querySelector('.label')?.textContent) === 'Student groups');
    return plain(field?.querySelector('.value').textContent);
  };
  assert.equal(await line(14), 'AI2 2-1 · AI2 2-2');
  assert.equal(await line(80), 'AI2 2-1', 'a group of another board');
  choose(h, 3);
  assert.equal(await line(16), 'In no group');
  click(h, viewButton(h, 'programme'));
  assert.equal(await line(14), '', 'only in this view');
  h = await splitView(t, { groups: () => ({ known: false, programmes: [], placed: [], boards: {} }) });
  assert.equal(await line(14), '', 'nothing is known of a timetable without student numbers');
});

test('what a panel points at opens the group that has it', async t => {
  const h = await splitView(t);
  const lit = () => [...h.d.querySelectorAll('.tws-pane .week-grid .cell.highlight')].map(cell => cell.dataset.placementId).join();
  h.w.highlightPlacements([12]);
  assert.deepEqual([openTab(h), lit()], ['AI2 2-2', '12']);
  h.w.highlightPlacements([14]);
  assert.deepEqual([openTab(h), lit()], ['AI2 2-2', '14'], 'a group that has it stays open');
  h.w.highlightCoursePlacements('STAT103');
  assert.deepEqual([openTab(h), lit()], ['Other sections', '16']);
  h.w.highlightCoursePlacements('CS112', [10]);
  assert.deepEqual([openTab(h), lit()], ['AI2 2-1', '10']);
  h.w.selectPlacementForGuidance(12, 0);
  assert.equal(openTab(h), 'AI2 2-2');
  assert.ok(card(h, 12).classList.contains('selected'));
});

test('a fix the panel shows is marked where the user sees it: its row of the week, or the lab times unfolded', async t => {
  const h = await splitView(t);
  const labs = () => pane(h).querySelector('.week-labs');
  const show = async (row, day, start, end, by = 'fix') => {
    const candidate = { kind: h.w.slotKindForPlacement(row), day, start, end };
    if (by === 'fix') {
      h.panel.fixQueue.items = [{ placementId: row.id, paneIdx: 0, placement: row, candidate }];
      h.w.previewFixQueueItem(0);
    } else h.w.paintGuidedResolverTarget({ mode: 'time', placementId: row.id, candidate });
    await idle(h);
    const cells = [...h.d.querySelectorAll('.cell.assist-preview')].map(cell => `${cell.closest('.week-labs') ? 'lab times' : 'week'} ${cell.dataset.day} ${cell.dataset.start}`);
    return [openTab(h), ...cells, labs().classList.contains('collapsed')];
  };
  const [lecture, lab] = [h.boards[2][5], h.boards[2][3]];
  assert.deepEqual(await show(lecture, 'THU', '13:00', '14:15'), ['Other sections', 'week THU 13:00', true]);
  assert.ok(card(h, 16).classList.contains('selected'));
  assert.deepEqual(await show(lab, 'TUE', '16:30', '18:10'), ['AI2 2-1', 'week TUE 16:00', true]);
  assert.deepEqual(await show(lab, 'SUN', '10:45', '12:25', 'guide'), ['AI2 2-1', 'week SUN 10:50', true]);
  assert.equal(h.state.slotAssist.pendingMove.start, '10:45');
  // Two lab times in one row: the row shows the better one, the other is in its own table.
  h.state.panes[0].boardData.lab_slot_config = [...LABS, { start: '15:00', end: '16:40' }];
  h.w.renderPane(0);
  h.w.beginSlotAssist(0, 14, { sticky: true });
  const inRow = free(h, 'TUE', '14:45').dataset.slotAssistKey;
  assert.equal(inRow, h.w.slotAssistKey('lab', 'TUE', '14:45'));
  assert.deepEqual(await show(lab, 'TUE', '15:00', '16:40'), ['AI2 2-1', 'lab times TUE 15:00', false]);
});

test('the plan lens and the search leave the groups that have a match, and count their classes', async t => {
  const lens = { plans: ['AI2', 'DS2'], sections: { 110: { filter_plans: ['AI2'] }, 112: { filter_plans: ['DS2'] } },
    courses: Object.fromEntries(['GS104', 'ENG102', 'AI201', 'STAT103'].map(code => [code, { plans: { AI2: 14 } }])) };
  const h = await splitView(t, { lens });
  const search = async text => {
    const box = h.d.getElementById('twsSearch');
    box.value = text;
    box.dispatchEvent(new h.w.Event('input', { bubbles: true }));
    await wait(() => h.w.activeSplitSearch() === text.toLowerCase() || h.w.activeSplitSearch() === text);
    await idle(h);
  };
  await search('STAT103');
  assert.deepEqual([tabs(h), cards(h)], [['Other sections · 1'], ['STAT103 S3 THU 09:00']]);
  await search('GS104');
  assert.deepEqual([tabs(h).map(label => label.slice(0, 7)), cards(h)], [['AI2 2-1', 'AI2 2-2'], ['GS104 S1 WED 14:45']]);
  assert.deepEqual(notes(h), [CLASH, 'Not placed yet: STAT101'], 'the week’s own notes do not depend on the search');
  await search('');
  assert.equal(tabs(h).length, 4);
  h.state.planLens.active = 'DS2';
  h.w.renderPane(0);
  assert.deepEqual([tabs(h), cards(h)], [['AI2 2-2 · 13 regular students', 'DS2 2-1 · 1 regular student'], ['CS112 S2 MON 10:30']]);
  assert.equal(plain(pane(h).querySelector('.pane-hidden').textContent), '5 hidden by the plan');
});

test('a programme has its colour before the lanes are in, and one the lanes do not hold', async t => {
  const h = await splitView(t, { lanes: () => ({ 2: { ...LANES()[2], programmes: ['AI2'] } }) });
  const tones = [...pane(h).querySelectorAll('.tws-lane-chip')].map(chip => chip.dataset.laneTone);
  assert.deepEqual([tones[0], tones[1] === tones[0], tones[2] === tones[0]], [h.w.splitLaneTone('AI2'), true, false]);
  assert.notEqual(tones[2], 'other');
  h.state.lanes = null;
  assert.equal(h.w.splitLaneTone('DS2'), tones[2]);
});

test('in Arabic the panes speak Arabic, with the numbers in their own forms', async t => {
  const h = await splitView(t, { arabic: true });
  assert.deepEqual(tabs(h), ['AI2 2-1 · 14 طالباً منتظماً · تعارض واحد', 'AI2 2-2 · 13 طالباً منتظماً', 'DS2 2-1 · طالب منتظم واحد', 'شعب أخرى · 1']);
  assert.deepEqual(notes(h), ['لقاءان في الوقت نفسه: GS104 S1 وAI201 S1، الأربعاء 16:00–16:25', 'غير موضوعة بعد: STAT101']);
  assert.equal(plain(card(h, 80).querySelector('.cboard').textContent), 'على المستوى 8');
  assert.deepEqual(notes(h, 1), ['لا مجموعات لطلاب منتظمين في هذه اللوحة. تُعرض مسارات البرامج بدلاً منها.']);
  assert.doesNotMatch(plain(`${pane(h).querySelector('.week-tabs').textContent} ${[...pane(h).querySelectorAll('.gtab')].map(tab => tab.title).join(' ')}`).replace(/AI2|DS2|CS112/g, ''), /[A-Za-z]{3,}/, 'no English word is left');
});

test('both pages say the same words for the same thing, in English and in Arabic', () => {
  const { safeHtml, pluralAr } = loadSharedUtils();
  const wordsOf = (source, name, arabic) => {
    const from = source.indexOf(`const ${name} = IS_AR ? {`);
    assert.ok(from >= 0, name);
    const context = vm.createContext({ IS_AR: arabic, safeHtml, pluralAr, isolatedText: String, ltrIsolate: String });
    return vm.runInContext(`${source.slice(from, source.indexOf('\n};', from) + 3)}\n${name}`, context);
  };
  const samples = { countedOn: [['CS112', 20]], countedWith: [[['AI2 · Term 2', 'DS2 · Term 2']]], clash: [['x']], clashPair: [['a', 'b', 'c']], term: [['AI2', 2]], made: [[1, 'x'], [2, 'x'], [3, 'x'], [12, 'x'], [100, 'x']] };
  for (const arabic of [false, true]) {
    const [there, here] = [wordsOf(main, 'GROUP_WORDS', arabic), wordsOf(split, 'SPLIT_GROUP_WORDS', arabic)];
    for (const [key, value] of Object.entries(here)) {
      assert.equal(typeof there[key], typeof value, `${key} is on both pages`);
      if (typeof value !== 'function') assert.equal(value, there[key], key);
      else for (const args of samples[key] || [[1], [2], [3], [12], [100]]) assert.equal(String(value(...args)), String(there[key](...args)), `${key}(${args})`);
    }
    const own = wordsOf(split, 'SPLIT_WEEK_WORDS', arabic);
    assert.deepEqual(Object.keys(own).filter(key => key in here), [], 'a word has one name');
    assert.deepEqual(Object.keys(own), Object.keys(wordsOf(split, 'SPLIT_WEEK_WORDS', !arabic)));
    assert.deepEqual(Object.keys(here), Object.keys(wordsOf(split, 'SPLIT_GROUP_WORDS', !arabic)));
  }
});
