/* Split view from the keyboard (timetable-split-keys.js).
 *
 * A pane's timetables are one Tab stop: the arrow keys go through the days and
 * the times, Enter selects a class as a click does, and Enter on the selected
 * one picks it up: Enter on another time sends the request a drag sends, Escape
 * sends nothing. L and Delete act on the class that has the keyboard, which
 * stays on it through a redraw. With the mouse nothing is different.
 *
 * The real page, its template, the shared controls and the timetable of the
 * student groups' suites (student-groups-harness.cjs); controlled HTTP. The
 * drawn page: tests/test_timetable_split_keyboard_browser.py. */
const assert = require('node:assert/strict');
const { test } = require('node:test');
const { JSDOM } = require('jsdom');
const { read, settle, plain, LECTURES, LABS, scenario, BOARDS, PLACEMENTS, GROUPS, LANES } = require('./student-groups-harness.cjs');

const wait = async (condition, what = 'the page') => { for (let i = 0; i < 1500; i++) { if (condition()) return; await settle(); await new Promise(resolve => setTimeout(resolve, 2)); } assert.fail(`Did not settle: ${what}`); };
// What the page asks for by POST to show it; nothing is saved by these.
const ANALYSES = /\/repair\/analyse\/$|\/student-outcome-candidates\//;
const NAMES = ['shared-utils', 'ux-controls', 'timetable-request-failure', 'timetable-meeting-policy', 'timetable-slot-config', 'timetable-section-teacher',
  'timetable-programme-mark', 'timetable-lane-groups', 'timetable-group-week', 'timetable-split-keys'];

/* Timetable 1 is open: Term 2 in pane A, by student groups, Term 8 in pane B,
   by programme lanes. `change(boards)` edits the classes first. */
async function splitView(t, { arabic = false, change = () => {} } = {}) {
  const html = read('core/templates/core/timetable_workspace_split.html')
    .replace(/<script[\s\S]*?<\/script>/g, '').replace(/{%[\s\S]*?%}/g, '').replace(/{{[\s\S]*?}}/g, '');
  const dom = new JSDOM(html, { runScripts: 'outside-only', url: 'http://tw.test/timetable-workspace/split/', pretendToBeVisual: true });
  const w = dom.window, d = w.document, writes = [], toasts = [], errors = [], asked = [];
  const boards = PLACEMENTS();
  change(boards);
  let busy = 0;
  w.addEventListener('error', event => errors.push(event.error));
  t.after(async () => { await settle(); w.close(); assert.deepEqual(errors, []); });
  d.documentElement.lang = arabic ? 'ar' : 'en';
  // (jsdom inherits no direction.)
  d.querySelectorAll('.tws-pane').forEach(node => { node.style.direction = arabic ? 'rtl' : 'ltr'; });
  Object.assign(w, { LANGUAGE_CODE: arabic ? 'ar' : 'en', djCsrfToken: 'token', INITIAL_SCENARIO: '1', INITIAL_BOARD: '', DEFAULT_YEAR: '1448', DEFAULT_TERM: '2' });
  w.notify = Object.fromEntries(['success', 'warning', 'error', 'info'].map(kind => [kind, text => toasts.push([kind, plain(text)])]));
  w.confirm = text => { asked.push(plain(text)); return h.agrees; };
  w.matchMedia = () => ({ matches: false });
  w.HTMLElement.prototype.scrollIntoView = () => {};
  // jsdom draws nothing: here every row of a table is 30 pixels high.
  w.HTMLElement.prototype.getBoundingClientRect = function rect() {
    const row = this.closest('.slot-row');
    const top = row ? [...row.closest('.block-grid').querySelectorAll('.slot-row')].indexOf(row) * 30 : 0;
    return { top, bottom: top + (row ? 30 : 0), height: row ? 30 : 0, left: 0, right: 0, width: 0 };
  };
  w.fetch = async (url, options = {}) => {
    let answer;
    busy += 1;
    const [, id, action] = /\/placements\/(\d+)\/([\w-]+)\/$/.exec(url) || [];
    if (options.method === 'POST' && !ANALYSES.test(url)) {
      const body = JSON.parse(options.body || '{}');
      writes.push([url, options.method, body]);
      const held = Object.values(boards).find(rows => rows.some(row => row.id === Number(id)));
      const row = held?.find(one => one.id === Number(id));
      if (action === 'move') Object.assign(row, { day: body.day, start_time: body.start_time, end_time: body.end_time });
      if (action === 'lock') row.is_locked = !row.is_locked;
      if (action === 'remove') held.splice(held.indexOf(row), 1);
      answer = h.refusal || { ok: true, placement: { ...row }, is_locked: row?.is_locked, removed_placements: [row] };
    } else if (url === '/ops/tw/scenarios/1/student-groups/') answer = { ok: true, student_groups: GROUPS({ boards }) };
    else if (url.startsWith('/ops/tw/scenarios/?')) answer = { scenarios: [scenario] };
    else if (url === '/ops/tw/scenarios/1/') answer = { scenario };
    else if (url.startsWith('/ops/tw/boards/?')) answer = { boards: BOARDS };
    else if (/\/boards\/\d+\/$/.test(url)) {
      const board = Number(/(\d+)\/$/.exec(url)[1]);
      answer = { board: BOARDS.find(one => one.id === board), placements: boards[board], slot_config: LECTURES, lab_slot_config: LABS };
    } else if (url.endsWith('/conflicts/')) answer = { overlaps: [], instructor_clashes: [], room_clashes: [] };
    else if (url.includes('/plan-lens/')) answer = { plan_lens: { plans: ['AI2', 'DS2'], courses: {}, sections: {} }, ...(url.includes('lanes=1') ? { board_lanes: LANES() } : {}) };
    else answer = { ok: true, candidates: [], instructors: [], budget: [], summary: {} };
    const sent = JSON.stringify(answer);
    busy -= 1;
    return { ok: !answer.httpError, status: answer.httpError || 200, redirected: false, headers: { get: () => null }, json: async () => JSON.parse(sent) };
  };
  for (const name of NAMES) w.eval(read(`static/js/${name}.js`));
  const h = { w, d, writes, toasts, asked, agrees: true, refusal: null, busy: () => busy };
  w.eval(`${read('static/js/page-timetable-workspace-split.js').replace('PREVIEW_DEBOUNCE_MS = 280', 'PREVIEW_DEBOUNCE_MS = 10')}\n;globalThis.__split = { S, DRAWER };`);
  h.state = w.__split.S;
  await wait(() => h.state.panes[1].boardData && h.state.planLens.loaded && h.state.studentGroups.held, 'both boards are drawn');
  await idle(h);
  return h;
}
const idle = async h => { await settle(); await wait(() => !h.busy() && !h.state.slotAssist.deepRepairLoading, 'the page rests'); await settle(); };

const pane = (h, idx = 0) => h.d.querySelector(`.tws-pane[data-idx="${idx}"]`);
const week = h => pane(h).querySelector('.week-grid');
const card = (h, id) => week(h).querySelector(`.cell[data-placement-id="${id}"]`);
const cellAt = (h, day, start) => week(h).querySelector(`.cell[data-day="${day}"][data-start="${start}"]`);
const press = (h, key, extra = {}) => h.d.activeElement.dispatchEvent(new h.w.KeyboardEvent('keydown', { key, bubbles: true, cancelable: true, ...extra }));
const keys = async (h, ...names) => { for (const name of names) { press(h, name); await settle(); } };
/* What Tab does: a key, then the focus on that stop. */
const tabTo = (h, target) => { press(h, 'Tab'); target.focus(); assert.equal(h.d.activeElement, target); };
const click = (h, target) => {
  target.dispatchEvent(new h.w.MouseEvent('pointerdown', { bubbles: true }));
  if (target.tabIndex >= -1 && target.hasAttribute('tabindex')) target.focus(); else h.d.activeElement.blur?.();
  target.dispatchEvent(new h.w.MouseEvent('click', { bubbles: true, cancelable: true, detail: 1 }));
};
const said = h => plain(h.d.getElementById('twsGridSaid').textContent);
const here = h => plain(h.d.activeElement.getAttribute('aria-label') || h.d.activeElement.textContent);
const chosen = h => [...h.d.querySelectorAll('.tws-pane .cell.selected')].map(cell => [cell.dataset.placementId, cell.getAttribute('aria-current')].join());
const sent = async (h, act) => { const before = h.writes.length; await act(); await idle(h); return h.writes.slice(before).map(([url, method, body]) => `${method} ${url.replace('/ops/tw/', '')} ${JSON.stringify(body)}`); };
/* The class dragged by the mouse onto a cell, let go over that cell's row, or
   over a later one of a long class. */
async function drag(h, id, target, row = target.dataset.start) {
  const data = {};
  const fire = (type, on) => {
    const event = new h.w.MouseEvent(type, { bubbles: true, cancelable: true, clientY: week(h).querySelector(`.slbl[data-block-start="${row}"]`).getBoundingClientRect().top + 15 });
    event.dataTransfer = { setData: (_type, value) => { data.value = value; }, getData: () => data.value, effectAllowed: '' };
    on.dispatchEvent(event);
  };
  const source = card(h, id);
  fire('dragstart', source);
  await new Promise(done => h.w.setTimeout(done));
  fire('drop', target);
  if (source.isConnected) fire('dragend', source);
}

test('each pane’s timetables are one Tab stop, and every class and time has a name', async t => {
  const h = await splitView(t, { change: boards => { boards[2][0].is_locked = true; } });
  const grids = [...h.d.querySelectorAll('.tws-pane:not([hidden]) [role="grid"]')].map(grid => plain(grid.getAttribute('aria-label')));
  assert.deepEqual(grids, ['Term 2 · AI2 2-1 · Week', 'Term 2 · AI2 2-1 · Labs', 'Term 8 · AI2 · Lectures', 'Term 8 · AI2 · Labs']);
  for (const idx of [0, 1]) {
    const stops = [...pane(h, idx).querySelectorAll('.block-grid [tabindex="0"]')];
    assert.equal(stops.length, 1, `pane ${idx}: one stop`);
    assert.ok(stops[0].classList.contains('filled'), 'its first class');
  }
  // A cell of the week for each day of each row, named with its own time, room and marks.
  assert.deepEqual([10, 11, 14, 15, 80].map(id => plain(card(h, id).getAttribute('aria-label'))), [
    'CS112 S1, Sunday 09:00–10:15, room R1, locked',
    'CS112 S1, Tuesday 09:00–10:15, room R1',
    'GS104 S1, Wednesday 14:45–16:25, room R1, clash',
    'ENG102 S1, Monday 13:00–16:00, No room required',
    'AI201 S1, Wednesday 16:00–17:15, room R1, on Term 8, clash',
  ]);
  assert.equal(cellAt(h, 'THU', '10:30').getAttribute('aria-label'), 'Thursday 10:30–11:45, free');
  // Grid > row > heading or cell; a class that shares its place is a button in the cell.
  const headed = () => {
    const roles = [...week(h).querySelectorAll('[role="row"]')].map(row => [...row.children].map(node => node.getAttribute('role')).join());
    assert.equal(roles[0], Array(6).fill('columnheader').join());
    assert.deepEqual([...new Set(roles.slice(1).map(row => row.split(',')[0]))], ['rowheader']);
    assert.deepEqual([...new Set(roles.slice(1).flatMap(row => row.split(',').slice(1)))], ['gridcell']);
  };
  headed();
  assert.deepEqual([card(h, 15).getAttribute('role'), card(h, 15).parentElement.getAttribute('role'), card(h, 10).getAttribute('role')], ['button', 'gridcell', 'gridcell']);
  // Block mode makes buttons of the days and the periods, inside their headings, and leaves them headings again.
  const heads = () => [...week(h).querySelectorAll('.dh, .slbl')].map(head => head.getAttribute('role'));
  const before = heads();
  for (const time of ['first', 'second']) {
    h.d.getElementById('twsBlockMode').click();
    assert.deepEqual([...new Set(heads())], ['button'], time);
    headed();
    h.w.renderPane(0);
    headed();
    h.d.getElementById('twsBlockMode').click();
    assert.deepEqual([heads(), week(h).querySelectorAll('[role="columnheader"]').length], [before, 6], time);
  }
});

test('in Arabic the names are Arabic, with codes and times isolated, and the arrows are mirrored', async t => {
  const h = await splitView(t, { arabic: true, change: boards => { boards[2][0].is_locked = true; } });
  const isolated = text => text.replace(/\u2066/g, '<').replace(/\u2069/g, '>');
  assert.equal(isolated(card(h, 10).getAttribute('aria-label')), '<CS112 S1>، الأحد <09:00–10:15>، قاعة <R1>، مقفلة');
  assert.equal(plain(card(h, 80).getAttribute('aria-label')), 'AI201 S1، الأربعاء 16:00–17:15، قاعة R1، على Term 8، فيها تعارض');
  assert.equal(plain(card(h, 15).getAttribute('aria-label')), 'ENG102 S1، الاثنين 13:00–16:00، لا يحتاج إلى قاعة');
  assert.equal(plain(cellAt(h, 'THU', '10:30').getAttribute('aria-label')), 'الخميس 10:30–11:45، وقت خالٍ');
  tabTo(h, card(h, 10));
  press(h, 'ArrowLeft');
  assert.equal(h.d.activeElement.dataset.day, 'MON');
  press(h, 'ArrowRight');
  assert.equal(h.d.activeElement, card(h, 10));
  press(h, 'Enter');
  assert.equal(said(h), 'CS112 S1 مقفلة. اضغط L لفتح القفل، ثم انقلها.');
});

test('the arrow keys go through days and times, and Enter selects a class as a click does', async t => {
  const byKeys = await splitView(t), byMouse = await splitView(t);
  const h = byKeys;
  tabTo(h, card(h, 10));
  assert.equal(h.d.getElementById('twsGridKeys').hidden, false, 'the keys are shown while the keyboard is there');
  press(h, 'ArrowRight');
  assert.equal(here(h), 'Monday 09:00–10:15, free');
  press(h, 'ArrowRight');
  assert.equal(h.d.activeElement, card(h, 11));
  // Down Tuesday, back along the row of 13:00 to the English class, and to the end of its row.
  await keys(h, 'ArrowDown', 'ArrowDown', 'ArrowDown', 'ArrowLeft');
  assert.equal(h.d.activeElement, card(h, 15));
  press(h, 'End');
  assert.equal(here(h), 'Thursday 13:00–14:15, free');
  press(h, 'Enter');
  assert.deepEqual([chosen(h), h.state.selectedPlacementId], [[], null], 'nothing is selected by a free time');
  await keys(h, 'Home', 'ArrowRight', 'Enter');
  assert.equal(said(h), 'ENG102 S1 is selected. Enter again: move it.');
  click(byMouse, card(byMouse, 15));
  for (const view of [byKeys, byMouse]) await idle(view);
  const shown = view => [chosen(view), view.state.selectedPlacementId, view.state.selectedPaneIdx, view.state.slotAssist.active, view.state.slotAssist.placementId,
    plain(pane(view).querySelector('.tws-assist-summary').textContent), view.d.getElementById('twsStatusHover').textContent, view.writes];
  assert.deepEqual(shown(byKeys), shown(byMouse));
  assert.deepEqual(chosen(h), ['15,true'], 'a screen reader hears which class is selected');
  assert.equal(h.d.activeElement, card(h, 15), 'the keyboard stays on the class');
  // The time the keyboard goes on to is explained below, as one under the mouse is.
  press(h, 'ArrowRight');
  assert.match(h.d.getElementById('twsStatusHover').textContent, / TUE 13:00-14:15: /);
  press(h, 'ArrowLeft');
  // Escape ends it, as before, and nothing says it is selected any more.
  press(h, 'Escape');
  assert.deepEqual([chosen(h), h.state.selectedPlacementId, said(h), card(h, 15).hasAttribute('aria-current')], [[], null, '', false]);
  assert.equal(h.d.activeElement, card(h, 15));
});

test('L locks and Delete removes the class that has the keyboard, and the keyboard keeps its place', async t => {
  const h = await splitView(t);
  click(h, card(h, 11));
  tabTo(h, card(h, 10));
  assert.deepEqual(await sent(h, () => press(h, 'l')), ['POST placements/10/lock/ {}'], 'not the one selected');
  assert.equal(here(h), 'CS112 S1, Sunday 09:00–10:15, room R1, locked', 'the new drawing of the same class');
  assert.equal(h.d.activeElement, card(h, 10));
  assert.deepEqual(await sent(h, () => press(h, 'l')), ['POST placements/10/lock/ {}']);
  assert.equal(here(h), 'CS112 S1, Sunday 09:00–10:15, room R1');
  // On an Arabic layout the key types another letter; Shift+L still changes the layout.
  assert.deepEqual(await sent(h, () => press(h, 'م', { code: 'KeyL' })), ['POST placements/10/lock/ {}']);
  assert.deepEqual(await sent(h, () => press(h, 'م', { code: 'KeyL' })), ['POST placements/10/lock/ {}']);
  assert.deepEqual(await sent(h, () => press(h, 'م', { code: 'KeyL', ctrlKey: true })), []);
  const layout = h.d.getElementById('twsStatusLayout').textContent;
  assert.deepEqual(await sent(h, () => press(h, 'L', { code: 'KeyL', shiftKey: true })), []);
  assert.notEqual(h.d.getElementById('twsStatusLayout').textContent, layout);
  h.agrees = false;
  assert.deepEqual(await sent(h, () => press(h, 'Delete')), []);
  assert.equal(h.d.activeElement, card(h, 10));
  h.agrees = true;
  assert.deepEqual(await sent(h, () => press(h, 'Delete')), ['POST placements/10/remove/ {}']);
  assert.deepEqual(h.asked, ['Remove CS112 S1?', 'Remove CS112 S1?']);
  assert.equal(here(h), 'Sunday 09:00–10:15, free', 'the time that class had');
});

test('on a time without a class L and Delete do nothing and say so, whatever is selected', async t => {
  const h = await splitView(t);
  h.state.scenarioMeta.blocked_slots = [{ day: 'MON', start: '10:30' }];
  h.w.renderPane(0);
  tabTo(h, card(h, 10));
  await keys(h, 'Enter', 'ArrowRight');
  for (const time of ['Monday 09:00–10:15, free', 'Monday 10:30–11:45, blocked']) {
    assert.deepEqual([here(h), chosen(h)], [time, ['10,true']]);
    for (const key of ['l', 'Delete', 'Backspace']) {
      let used = null;
      assert.deepEqual(await sent(h, () => { used = !press(h, key); }), [], key);
      assert.deepEqual([used, said(h)], [true, 'No class at this time.'], `${key}: ${time}`);
    }
    // (The browser's own Ctrl+L is left to it.)
    assert.deepEqual([press(h, 'l', { ctrlKey: true }), h.asked, h.toasts], [true, [], []]);
    press(h, 'ArrowDown');
    assert.equal(said(h), '', 'said only there');
  }
  await idle(h);
  assert.deepEqual(h.writes, []);
});

test('a class removed while another is selected leaves the keyboard at its time, and a second Delete does nothing', async t => {
  const h = await splitView(t);
  click(h, card(h, 11));
  tabTo(h, card(h, 10));
  assert.deepEqual(await sent(h, () => press(h, 'Delete')), ['POST placements/10/remove/ {}']);
  assert.deepEqual([here(h), h.state.selectedPlacementId], ['Sunday 09:00–10:15, free', 11]);
  assert.deepEqual(await sent(h, () => keys(h, 'Delete', 'l')), []);
  assert.deepEqual([h.asked, said(h)], [['Remove CS112 S1?'], 'No class at this time.']);
});

test('a class that is carried is neither locked nor removed on the way, and is still carried', async t => {
  const h = await splitView(t);
  tabTo(h, card(h, 10));
  await keys(h, 'Enter', 'Enter');
  for (const step of ['', 'ArrowRight', 'ArrowRight']) {
    if (step) press(h, step);
    assert.deepEqual(await sent(h, () => keys(h, 'l', 'Delete')), [], here(h));
    assert.match(said(h), /^Moving CS112 S1/);
  }
  assert.deepEqual([h.d.activeElement, h.asked, h.toasts], [card(h, 11), [], []]);
  press(h, 'ArrowDown');
  assert.deepEqual((await sent(h, () => press(h, 'Enter')))[0], 'POST placements/10/move/ {"day":"TUE","start_time":"10:30","end_time":"11:45"}');
});

test('the keys mean the class at the keyboard’s time also while the details of another are open', async t => {
  const h = await splitView(t);
  h.w.openDrawer(0, 10);
  tabTo(h, card(h, 11));
  assert.deepEqual(await sent(h, () => press(h, 'l')), ['POST placements/11/lock/ {}']);
  h.d.activeElement.blur();
  assert.deepEqual(await sent(h, () => press(h, 'l')), ['POST placements/10/lock/ {}'], 'away from the grids: the one with its details open');
});

test('with the mouse the keys act on the class selected, as before', async t => {
  const h = await splitView(t);
  click(h, card(h, 10));
  assert.equal(h.d.getElementById('twsGridKeys').hidden, true, 'no keys are shown to the mouse');
  // A class of another board only says where to change it; the selection stays.
  click(h, card(h, 80));
  assert.deepEqual(h.toasts.at(-1), ['info', 'This class is on Term 8; change it on that board.']);
  assert.deepEqual(await sent(h, () => press(h, 'l')), ['POST placements/10/lock/ {}']);
  // So after a click on a free time, and still after the redraw the first key brings.
  click(h, cellAt(h, 'THU', '10:30'));
  for (const time of ['first', 'second']) assert.deepEqual(await sent(h, () => press(h, 'l')), ['POST placements/10/lock/ {}'], time);
  // Once the selection is gone the keys do nothing for a class that was only clicked.
  const again = await splitView(t);
  click(again, card(again, 10));
  press(again, 'Escape');
  assert.deepEqual(await sent(again, () => keys(again, 'l', 'Delete')), []);
  assert.deepEqual(again.asked, []);
});

test('a class of another board is reached and named, and its keys say where to change it', async t => {
  const h = await splitView(t);
  tabTo(h, card(h, 80));
  for (const key of ['Enter', 'l', 'Delete']) {
    h.toasts.length = 0;
    assert.deepEqual(await sent(h, () => press(h, key)), [], key);
    assert.deepEqual(h.toasts, [['info', 'This class is on Term 8; change it on that board.']], key);
  }
  assert.deepEqual([h.asked, h.state.selectedPlacementId], [[], null]);
});

for (const [what, id, to, arrows, expected, word] of [
  ['a lecture and the one it is suggested with', 10, ['WED', '09:00'], ['ArrowRight', 'ArrowRight', 'ArrowRight'],
    ['POST placements/10/move/ {"day":"WED","start_time":"09:00","end_time":"10:15"}', 'POST placements/12/move/ {"day":"WED","start_time":"10:30","end_time":"11:45"}'],
    'Bundled back-to-back move: CS112 S1 + CS112 S2'],
  ['a lecture onto another class', 11, ['MON', '13:00'], ['ArrowDown', 'ArrowDown', 'ArrowDown', 'ArrowLeft'],
    ['POST placements/11/move/ {"day":"MON","start_time":"13:00","end_time":"14:15"}'], 'Moved'],
  ['a lab, which takes the lab time of the row', 14, ['THU', '14:45'], ['ArrowRight'],
    ['POST placements/14/move/ {"day":"THU","start_time":"14:45","end_time":"16:25"}'], 'Moved'],
]) test(`the keyboard moves ${what}, with the requests a drag sends`, async t => {
  const byDrag = await splitView(t), h = await splitView(t);
  const dragged = await sent(byDrag, () => drag(byDrag, id, week(byDrag).querySelector(`[data-day="${to[0]}"][data-start="${to[1]}"]`)));
  tabTo(h, card(h, id));
  await keys(h, 'Enter', 'Enter');
  assert.match(said(h), /^Moving \w+ S1: choose a time with the arrow keys\. Enter: put it there\. Esc: leave it where it is\.$/);
  assert.deepEqual(await sent(h, () => keys(h, ...arrows)), [], 'nothing is sent on the way');
  assert.deepEqual([h.d.activeElement.dataset.day, h.d.activeElement.dataset.start], to);
  const moved = await sent(h, () => press(h, 'Enter'));
  assert.deepEqual([moved, dragged], [expected, expected]);
  assert.deepEqual([h.toasts, byDrag.toasts], [[['success', word]], [['success', word]]]);
  assert.equal(h.d.activeElement, card(h, id), 'the keyboard is on the class at its new time');
  assert.equal(card(h, id).dataset.day, to[0]);
  assert.equal(said(h), '');
});

test('a carried class goes through every row of a longer class, and drops at that row as a drag does', async t => {
  const h = await splitView(t);
  const english = () => card(h, 15); // Monday 13:00–16:00: the rows of 13:00, 14:30 and 14:45
  const spot = () => week(h).querySelector('.carry-row')?.style.gridArea.replace(/\s/g, '');
  const at = () => [h.d.activeElement === english() ? 'ENG102' : here(h), said(h).replace(/^Moving CS112 S1 to (.*)\. Enter: put it there\.$/, '$1'), spot()];
  // Not carried, a long class is one step, as before.
  tabTo(h, english());
  press(h, 'ArrowDown');
  assert.notEqual(h.d.activeElement, english());
  assert.equal(spot(), undefined);

  tabTo(h, card(h, 11));
  await keys(h, 'Enter', 'Enter', 'ArrowDown', 'ArrowDown', 'ArrowDown', 'ArrowLeft');
  const way = [at()];
  for (const key of ['ArrowDown', 'ArrowDown', 'ArrowDown', 'ArrowUp', 'ArrowRight', 'ArrowLeft', 'ArrowUp']) { press(h, key); way.push(at()); }
  assert.deepEqual(way, [
    ['ENG102', 'Monday 13:00–14:15', '4/3'],
    ['ENG102', 'Monday 14:30–15:45', '5/3'],
    ['ENG102', 'Monday 14:45–16:00', '6/3'],
    ['Monday 16:00–17:15, free', 'Monday 16:00–17:15', undefined],
    ['ENG102', 'Monday 14:45–16:00', '6/3'],
    ['Tuesday 14:45–16:00, free', 'Tuesday 14:45–16:00', undefined],
    ['ENG102', 'Monday 14:45–16:00', '6/3'],
    ['ENG102', 'Monday 14:30–15:45', '5/3'],
  ]);
  assert.equal(week(h).querySelector('.carry-row').getAttribute('aria-hidden'), 'true');
  const typed = await sent(h, () => press(h, 'Enter'));
  assert.deepEqual([h.d.activeElement, said(h), spot()], [card(h, 11), '', undefined]);

  const byDrag = await splitView(t);
  const dragged = await sent(byDrag, () => drag(byDrag, 11, card(byDrag, 15), '14:30'));
  assert.deepEqual([typed, dragged], Array(2).fill(['POST placements/11/move/ {"day":"MON","start_time":"14:30","end_time":"15:45"}']));
});

test('the sentence says the time the drop uses: a lab’s own in that row, none where the class stands', async t => {
  const h = await splitView(t);
  tabTo(h, card(h, 14));
  await keys(h, 'Enter', 'Enter');
  const own = /^Moving GS104 S1: choose a time/;
  assert.match(said(h), own);
  // Its row, 14:45, on Tuesday and inside Monday's English class; the rows of 14:30 and 13:00 there.
  const way = [];
  for (const key of ['ArrowLeft', 'ArrowLeft', 'ArrowUp', 'ArrowUp']) { press(h, key); way.push(said(h)); }
  assert.deepEqual(way, ['Tuesday 14:45–16:25', 'Monday 14:45–16:25', 'Monday 14:45–16:25', 'Monday 13:00–14:40'].map(time => `Moving GS104 S1 to ${time}. Enter: put it there.`));
  await keys(h, 'ArrowDown', 'ArrowDown', 'ArrowRight', 'ArrowRight');
  assert.deepEqual([h.d.activeElement, own.test(said(h))], [card(h, 14), true]);
  await keys(h, 'ArrowLeft', 'ArrowLeft', 'ArrowUp', 'ArrowUp');
  const typed = await sent(h, () => press(h, 'Enter'));
  const byDrag = await splitView(t);
  const dragged = await sent(byDrag, () => drag(byDrag, 14, card(byDrag, 15)));
  assert.deepEqual([typed, dragged], Array(2).fill(['POST placements/14/move/ {"day":"MON","start_time":"13:00","end_time":"14:40"}']));
  // An English class is asked for its pattern after the drop: no time is promised.
  tabTo(h, card(h, 15));
  await keys(h, 'Enter', 'Enter', 'ArrowDown');
  assert.match(said(h), /^Moving ENG102 S1: choose a time/);
});

test('Escape puts a carried class back and sends nothing; so does Enter on its own place', async t => {
  const h = await splitView(t);
  tabTo(h, card(h, 10));
  await keys(h, 'Enter', 'Enter', 'ArrowRight', 'ArrowDown', 'Escape');
  assert.deepEqual([h.d.activeElement, said(h)], [card(h, 10), 'CS112 S1 stays where it is.']);
  assert.deepEqual([chosen(h), h.state.selectedPlacementId], [['10,true'], 10], 'it is still selected');
  await keys(h, 'Enter');
  assert.match(said(h), /^Moving CS112 S1/);
  await keys(h, 'Enter');
  assert.equal(said(h), 'CS112 S1 stays where it is.');
  await keys(h, 'Escape');
  assert.deepEqual([chosen(h), said(h)], [[], '']);
  await idle(h);
  assert.deepEqual([h.writes, h.toasts], [[], []]);
});

test('a class is carried only as long as the keyboard is in the timetables', async t => {
  const h = await splitView(t);
  const carry = async () => { tabTo(h, card(h, 10)); await keys(h, 'Enter'); if (!said(h).startsWith('Moving')) await keys(h, 'Enter'); assert.match(said(h), /^Moving/); };
  // On to a button of the pane, and back: Enter on a class selects it.
  await carry();
  tabTo(h, pane(h).querySelector('.tws-assist-clear'));
  assert.equal(said(h), '');
  tabTo(h, card(h, 11));
  assert.deepEqual(await sent(h, () => press(h, 'Enter')), []);
  assert.deepEqual(chosen(h), ['11,true']);
  // A click ends it too.
  await carry();
  click(h, card(h, 11));
  assert.equal(said(h), '');
  assert.deepEqual(await sent(h, () => keys(h, 'ArrowDown', 'Enter')), []);
  assert.equal(h.state.selectedPlacementId, 11);
});

test('a locked class is not picked up, and a refused move leaves the keyboard on the class', async t => {
  const h = await splitView(t, { change: boards => { boards[2][0].is_locked = true; } });
  tabTo(h, card(h, 10));
  await keys(h, 'Enter', 'Enter');
  assert.deepEqual(h.toasts, [['warning', 'CS112 S1 is locked. Press L to unlock it, then move it.']]);
  assert.deepEqual(await sent(h, () => keys(h, 'ArrowRight', 'ArrowRight')), []);
  h.toasts.length = 0;
  h.refusal = { httpError: 409, ok: false, error: { code: 'OTHER', message: 'Not now.' } };
  await keys(h, 'Enter', 'Enter', 'ArrowDown');
  assert.equal((await sent(h, () => press(h, 'Enter'))).length, 1);
  assert.equal(h.d.activeElement, card(h, 11));
  assert.equal(card(h, 11).dataset.day, 'TUE');
});

test('a redraw gives the keyboard back to what had it: a class, a time, a tab, a button', async t => {
  const h = await splitView(t);
  const places = [
    ['a class', () => card(h, 14)],
    ['a time', () => cellAt(h, 'THU', '10:30')],
    ['a tab', () => pane(h).querySelector('.gtab.on')],
    ['a button', () => pane(h).querySelector('[data-action="maximise"]')],
    ['the labs’ heading', () => pane(h).querySelector('[data-action="toggle-lab"]')],
  ];
  for (const [what, find] of places) for (const [how, draw] of [['one pane', () => h.w.renderPane(0)], ['every pane', () => h.w.drawSplitPanes()]]) {
    tabTo(h, find());
    const old = h.d.activeElement;
    draw();
    await settle();
    assert.ok(!old.isConnected);
    assert.equal(h.d.activeElement, find(), `${what}, ${how}`);
  }
  // A lab is drawn among the week's lab times too: the keyboard stays on that one.
  press(h, 'Enter');
  const twin = () => pane(h).querySelector('.week-labs .cell.filled');
  tabTo(h, twin());
  h.w.renderPane(0);
  assert.equal(h.d.activeElement, twin());
  // Whoever clicked elsewhere is not brought back.
  tabTo(h, card(h, 10));
  click(h, h.d.querySelector('.tws-topbar h1'));
  h.w.renderPane(0);
  await settle();
  assert.equal(h.d.activeElement, h.d.body);
});

test('the labs’ heading and a lane’s tab are pressed from the keyboard', async t => {
  const h = await splitView(t, { change: boards => { boards[8].push({ ...boards[8][1], id: 82, term_section_id: 182, course_code: 'DS300', course_key: 'DS300' }); } });
  const labs = () => pane(h).querySelector('[data-action="toggle-lab"]');
  assert.deepEqual([labs().getAttribute('role'), labs().tabIndex, labs().getAttribute('aria-expanded')], ['button', 0, 'false']);
  tabTo(h, labs());
  press(h, 'Enter');
  assert.equal(labs().getAttribute('aria-expanded'), 'true');
  press(h, ' ');
  assert.equal(labs().getAttribute('aria-expanded'), 'false');
  const tabs = () => [...pane(h, 1).querySelectorAll('.gtab')];
  assert.deepEqual(tabs().map(tab => [tab.getAttribute('role'), tab.getAttribute('aria-pressed')].join()), ['button,true', 'button,false']);
  tabTo(h, tabs()[1]);
  press(h, 'Enter');
  assert.deepEqual([tabs().map(tab => tab.getAttribute('aria-pressed')), h.d.activeElement === tabs()[1]], [['false', 'true'], true]);
});
