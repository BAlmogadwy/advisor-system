/* "Change time" on the two timetable pages (owner, 2026-12-27): the workspace
 * and its split view. A class that starts a few minutes off its regular slot is
 * drawn in that slot's column with its real time. The window that changes it
 * (timetable-own-time.test.cjs) opens from the selection and by T; a saved change
 * is one undo entry; an Optimise says first how many it would put back.
 *
 * Both pages whole, with their templates and the student groups' timetable
 * (student-groups-harness.cjs), over one server stub: it changes times as
 * core/services/timetable_own_times.py does. The drawn pages:
 * tests/test_timetable_own_time_browser.py. */
const assert = require('node:assert/strict');
const { test } = require('node:test');
const { JSDOM } = require('jsdom');
const { read, settle, plain, inLanguage, LECTURES, LABS, scenario, BOARDS, PLACEMENTS, GROUPS, LANES } = require('./student-groups-harness.cjs');

const wait = async (condition, what) => { for (let i = 0; i < 1500; i++) { if (condition()) return; await settle(); await new Promise(resolve => setTimeout(resolve, 2)); } assert.fail(`Did not settle: ${what}`); };
const DIALOG = '{% include "core/partials/timetable_own_time.html" %}';
const SHARED = ['timetable-meeting-policy', 'timetable-slot-config', 'timetable-section-teacher', 'timetable-programme-mark', 'timetable-said', 'timetable-lane-groups', 'timetable-group-week'];
const PAGES = {
  workspace: { template: 'timetable_workspace', url: 'http://tw.test/timetable-workspace/', card: '.tw-card', cell: '.tw-cell', time: '.tw-card-time, .ct', undo: 'twUndo', redo: 'twRedo',
    scripts: ['shared-utils', ...SHARED, 'timetable-room-choice', 'timetable-hotspots', 'ux-controls', 'timetable-own-time', 'page-timetable-workspace'] },
  split: { template: 'timetable_workspace_split', url: 'http://tw.test/timetable-workspace/split/', card: '.cell.filled', cell: '.cell', undo: 'twsUndo', redo: 'twsRedo',
    scripts: ['shared-utils', 'ux-controls', 'timetable-access', 'timetable-request-failure', ...SHARED, 'timetable-split-keys', 'timetable-own-time', 'page-timetable-workspace-split'] },
};
const minutes = time => Number(time.slice(0, 2)) * 60 + Number(time.slice(3));
const clock = total => `${String(Math.floor(total / 60)).padStart(2, '0')}:${String(total % 60).padStart(2, '0')}`;

/* A class with its own time, as the server sends it. */
function own(row, start) {
  const length = minutes(row.end_time) - minutes(row.start_time);
  const regular = row.regular_slot || { start: row.start_time, end: row.end_time };
  Object.assign(row, { start_time: start, end_time: clock(minutes(start) + length), own_start: start, regular_start: regular.start, regular_slot: regular });
  if (start !== regular.start) return row;
  Object.assign(row, { own_start: '', regular_start: '' });
  delete row.regular_slot;
  return row;
}
const NONE = { severity: 'ok', counts: { critical: 0, warning: 0, info: 0 }, items: [], more: 0 };

/* The page `name` with timetable 1 open: Term 2 (board 2) and, in split view's
   second pane, Term 8. `change(boards)` edits the classes first. `goingBack`:
   what the server says an Optimise would put back; `blocked`: its blocked times. */
async function openPage(t, name, { change = () => {}, goingBack = 0, blocked = [], arabic = false } = {}) {
  const side = PAGES[name], split = name === 'split';
  const template = read(`core/templates/core/${side.template}.html`);
  assert.equal(template.split(DIALOG).length, 2, 'the page has the window once');
  const html = template.replace(DIALOG, inLanguage(read('core/templates/core/partials/timetable_own_time.html'), arabic))
    .replace(/<script[\s\S]*?<\/script>/g, '').replace(/{%[\s\S]*?%}/g, '').replace(/{{[\s\S]*?}}/g, '');
  const dom = new JSDOM(html, { runScripts: 'outside-only', url: side.url, pretendToBeVisual: true });
  const w = dom.window, d = w.document, errors = [], boards = PLACEMENTS();
  change(boards);
  // `late`: a request whose answer waits until the test calls `arrive()`.
  const h = { w, d, side, split, boards, sent: [], toasts: [], asked: [], agrees: false, busy: 0, goingBack, late: null, arrive: null };
  const shown = { ...scenario, blocked_slots: blocked };
  w.addEventListener('error', event => errors.push(event.error));
  t.after(async () => { await settle(); w.close(); assert.deepEqual(errors, []); });
  d.documentElement.lang = arabic ? 'ar' : 'en';
  Object.assign(w, { LANGUAGE_CODE: arabic ? 'ar' : 'en', djCsrfToken: 'token', INITIAL_SCENARIO: split ? '1' : '', INITIAL_BOARD: '', DEFAULT_YEAR: '1448', DEFAULT_TERM: '2' });
  w.matchMedia = () => ({ matches: false, addEventListener() {} });
  w.HTMLElement.prototype.scrollIntoView = () => {};
  w._injectCsrf = value => value;
  w.debounce = fn => fn;
  const timeout = w.setTimeout.bind(w);
  w.setTimeout = (run, _ms, ...args) => timeout(run, 0, ...args);

  const all = () => Object.values(boards).flat();
  // An Optimise puts a class back unless one of its section is locked: the server says it.
  const goesBack = p => !all().some(one => one.term_section_id === p.term_section_id && one.is_locked);
  const told = p => (p.regular_slot ? { ...p, regular_slot: { ...p.regular_slot, goes_back: goesBack(p) } } : p);
  const answer = (url, options) => {
    const [, id, action] = /\/placements\/(\d+)\/([\w-]+(?:\/preview)?)\/(?:\?.*)?$/.exec(url) || [];
    const row = all().find(one => one.id === Number(id));
    if (options.method === 'POST') {
      const body = JSON.parse(options.body || '{}');
      const reads = /\/own-time\/preview\/|\/student-outcome-candidates\/|\/repair\/analyse\/|\/validate\//.test(url);
      if (!reads) h.sent.push([url.replace('/ops/tw/', ''), body]);
      const alike = row && all().filter(one => one.term_section_id === row.term_section_id && one.start_time === row.start_time && (body.whole_section || one === row));
      if (action === 'own-time/preview') {
        const end = p => clock(minutes(body.start_time) + minutes(p.end_time) - minutes(p.start_time));
        const classes = alike.map(p => ({ placement_id: p.id, day: p.day, start: p.start_time, end: p.end_time, new_start: body.start_time, new_end: end(p),
          regular_slot: p.regular_slot || { start: p.start_time, end: p.end_time }, own_section_meeting: false, new: NONE, gone: NONE, staying: NONE.counts }));
        return { ok: true, classes, locked: [], in_break: null, moves: classes.map(one => ({ placement_id: one.placement_id, day: one.day, start: one.new_start, end: one.new_end })) };
      }
      if (action === 'own-time') {
        const state = p => ({ placement_id: p.id, start_time: p.start_time, end_time: p.end_time, own_start: p.own_start || '', regular_start: p.regular_start || '', is_locked: Boolean(p.is_locked) });
        const rows = body.restore ? body.restore.map(was => all().find(p => p.id === was.placement_id)) : alike;
        const before = rows.map(state);
        rows.forEach((p, i) => { own(p, body.restore ? body.restore[i].start_time : body.start_time); p.is_locked = body.restore ? body.restore[i].is_locked : p.is_locked || body.lock; });
        return { ok: true, placement: { ...row }, placements: rows.map(p => ({ ...p })), before, after: rows.map(state), locked: [] };
      }
      if (action === 'student-outcome-candidates') return { ok: true, baseline_outcome: { unresolved_courses: 5 }, candidates: (body.candidates || []).map(one => ({ ...one, student_outcome: { unresolved_course_delta: 0 } })) };
      if (action === 'remove') { Object.values(boards).forEach(rows => { if (rows.includes(row)) rows.splice(rows.indexOf(row), 1); }); return { ok: true, removed_placements: [{ ...row }] }; }
      if (url.endsWith('/placements/create/')) {
        const made = { ...PLACEMENTS()[2][0], ...body, id: 99 };
        if (body.own_start) made.regular_slot = { start: body.regular_start, end: clock(minutes(body.end_time) - minutes(body.start_time) + minutes(body.regular_start)) };
        boards[body.board_id].push(made);
        return { ok: true, placement: { ...made }, placements: [{ ...made }] };
      }
      if (url.endsWith('/optimise-v2/')) return { ok: true, optimisation: { ok: true, own_times_put_back: h.goingBack, best_candidate_id: 'test', elapsed_seconds: 2, baseline_score: [0, 0, 0, 0, 0, 0], final_score: [0, 0, 0, 0, 0, 0], total_students: 20, unresolved_students: 0 } };
      return { ok: true, candidates: [] };
    }
    if (url === '/ops/tw/scenarios/1/student-groups/') return { ok: true, student_groups: GROUPS({ boards }) };
    if (url.startsWith('/ops/tw/scenarios/?')) return { scenarios: [shown] };
    if (url === '/ops/tw/scenarios/1/') return { ok: true, scenario: shown, active_job: null, own_times_unlocked: h.goingBack };
    if (url.startsWith('/ops/tw/boards/?')) return { boards: BOARDS };
    if (/\/boards\/\d+\/$/.test(url)) {
      const board = Number(/(\d+)\/$/.exec(url)[1]);
      return { board: BOARDS.find(one => one.id === board), placements: boards[board].map(told), slot_config: LECTURES, lab_slot_config: LABS };
    }
    if (url.includes('/quality/')) return { ok: true, scenario_id: 1, instructor: { assessed: true }, soft_seats: { assessed: true, unresolved: 0 }, rooms: { assessed: true, shortages: 0, details: [] },
      assigned_student_clashes: { assessed: true, count: 0 }, plan_lens: { plans: ['AI2', 'DS2'], courses: {}, sections: {} }, board_lanes: LANES() };
    if (url.includes('/plan-lens/')) return { plan_lens: { plans: ['AI2', 'DS2'], courses: {}, sections: {} }, ...(url.includes('lanes=1') ? { board_lanes: LANES() } : {}) };
    if (url.includes('/conflicts/')) return { summary: { critical: 0 }, overlaps: [], instructor_clashes: [], room_clashes: [] };
    if (url.includes('/readiness/')) return { ok: true, ready: true, blockers: [], warnings: [], blocker_items: [], warning_items: [] };
    return { ok: true, courses: [], totals: {}, budget: [], unplaced: [], candidates: [], instructors: [], summary: {} };
  };
  w.fetch = async (url, options = {}) => {
    const text = JSON.stringify(answer(url, options));
    if (h.late?.test(url)) await new Promise(resolve => { h.arrive = resolve; });
    else { h.busy += 1; await settle(); h.busy -= 1; }
    return { ok: true, status: 200, redirected: false, headers: { get: () => null }, json: async () => JSON.parse(text) };
  };
  for (const id of ['twYear', 'twTerm']) if (d.getElementById(id)) d.getElementById(id).value = id === 'twYear' ? '1448' : '2';
  for (const file of side.scripts) {
    const own = split ? '\n;globalThis.__page = { S, TIME_WORDS, SPLIT_MOVE_WORDS };' : '\n;globalThis.__page = { S: TW, REFUSAL, ISSUE_KINDS, TONE_LEAD, moveDetailHtml, computeBoardIssues };';
    w.eval(read(`static/js/${file}.js`) + (file === side.scripts.at(-1) ? own : ''));
    if (file === 'shared-utils') {
      w.notify = Object.fromEntries(['success', 'warning', 'error', 'info'].map(kind => [kind, said => h.toasts.push(plain(said))]));
      w.dlg = { confirm: async ({ title = '', body = '' }) => { h.asked.push(`${plain(title)} | ${plain(body.replace(/<[^>]*>/g, ' '))}`); return h.agrees; } };
      w.confirm = said => { h.asked.push(plain(said)); return h.agrees; };
    }
  }
  h.page = w.__page;
  if (split) await wait(() => h.page.S.panes[1].boardData && h.page.S.planLens.loaded && h.page.S.studentGroups.held, 'both panes are drawn');
  else {
    await wait(() => d.getElementById('twScenario').options.length === 2, 'the timetables are listed');
    d.getElementById('twScenario').value = '1';
    await w.onScenarioChange();
  }
  await idle(h);
  return h;
}
const idle = async h => {
  await wait(() => !h.busy && (h.split ? !h.page.S.slotAssist.deepRepairLoading : !h.page.S.qualityLoading && h.page.S.loadedBoardId != null && !h.page.S.busy), 'the page rests');
  await settle();
};
const forBoth = (name, run) => { for (const page of Object.keys(PAGES)) test(`${page}: ${name}`, t => run(t, page)); };

const cards = (h, id) => [...h.d.querySelectorAll(`${h.side.card}[data-placement-id="${id}"]`)];
/* Where a class is drawn: each of its cards' column, with the time the card says. */
const drawn = (h, id) => cards(h, id).map(card => {
  const said = /\d\d:\d\d–\d\d:\d\d/.exec(plain(h.split ? card.querySelector('.ctime')?.textContent : [...card.querySelectorAll('bdi')].map(node => node.textContent).join(' ')));
  return `${card.closest(h.side.cell).dataset.day} ${card.closest(h.side.cell).dataset.start}${said ? ` (${said[0]})` : ''}`;
});
const only = list => [...new Set(list)].join(' + ');
const panel = h => h.d.getElementById(h.split ? 'twsRpanelBody' : 'twRightBody');
const opener = h => (h.split ? h.d.getElementById('twsSelTime') : h.d.querySelector('#twRightBody [data-tw-action="time"]'));
/* A click on the class; split view shows it in the inspector's Selection tab. */
const select = async (h, id) => {
  cards(h, id)[0].click();
  if (h.split) {
    if (!h.d.getElementById('twsRpanel').classList.contains('open')) h.d.getElementById('twsRpanelToggle').click();
    h.d.querySelector('.tws-rpanel-tab[data-tab="selection"]').click();
  }
  await idle(h);
};
const time = (h, name) => h.d.getElementById(`ownTime${name}`);
const isOpen = h => h.w.UXControls.dialog.isOpen(time(h, 'Dialog'));
/* A new start in the open window, saved. */
async function give(h, start, { lock = false } = {}) {
  const field = time(h, 'Start');
  field.value = start;
  field.dispatchEvent(new h.w.Event('input', { bubbles: true }));
  if (lock) time(h, 'Lock').click();
  await wait(() => !time(h, 'Save').disabled, 'the start is checked');
  time(h, 'Form').dispatchEvent(new h.w.Event('submit', { bubbles: true, cancelable: true }));
  await wait(() => !isOpen(h), 'it is saved');
  await idle(h);
}
const history = async (h, which) => { h.d.getElementById(h.side[which]).click(); await wait(() => !h.busy, which); await idle(h); };
const sent = h => h.sent.splice(0);

forBoth('a class with its own time stands in the column of its regular slot and says its time, in a group’s week and in the other tables', async (t, page) => {
  const h = await openPage(t, page, { change: boards => {
    // CS112 S1 on Sunday; S2, which would share as much with the 10:30 column; a
    // lab; and a class of the other board, which the groups draw too.
    own(boards[2][0], '08:50');
    Object.assign(boards[2][2], { start_time: '10:50', end_time: '12:05' });
    own(boards[2][2], '10:40');
    own(boards[2][3], '15:00');
    own(boards[8][0], '16:10');
  } });
  if (h.split) {
    assert.deepEqual([10, 11, 14].map(id => only(drawn(h, id))), ['SUN 09:00 (08:50–10:05)', 'TUE 09:00', 'WED 14:45 (15:00–16:40)']);
    // In the first pane's week, and in the second pane's plain table.
    assert.deepEqual(drawn(h, 80), Array(2).fill('WED 16:00 (16:10–17:25)'));
    // The second group's week.
    h.d.querySelector('.tws-pane[data-idx="0"] .gtab[data-group="1"]').click();
    await idle(h);
    assert.equal(only(drawn(h, 12)), 'MON 10:50 (10:40–11:55)');
    return;
  }
  const inWeeks = [10, 11, 12, 14, 80].map(id => only(drawn(h, id)));
  assert.deepEqual(inWeeks, ['SUN 09:00 (08:50–10:05)', 'TUE 09:00', 'MON 10:50 (10:40–11:55)', 'WED 14:45 (15:00–16:40)', 'WED 16:00 (16:10–17:25)']);
  for (const view of ['programme', 'section']) {
    const radio = h.d.querySelector(`input[name="twGroupBy"][value="${view}"]`) || h.d.querySelectorAll('input[name="twGroupBy"]')[view === 'programme' ? 1 : 2];
    radio.checked = true;
    radio.dispatchEvent(new h.w.Event('change', { bubbles: true }));
    await idle(h);
    assert.deepEqual([10, 11, 12, 14].map(id => only(drawn(h, id))), inWeeks.slice(0, 4), view);
  }
});

forBoth('a lab that starts after every lecture column stays in the row of its regular slot', async (t, page) => {
  const h = await openPage(t, page, { change: boards => {
    Object.assign(boards[2][3], { start_time: '16:30', end_time: '18:10' });
    own(boards[2][3], '17:20');
  } });
  // Split view lists a week's labs under it as well, by their own times.
  assert.equal(only(drawn(h, 14)), `WED 16:00 (17:20–19:00)${h.split ? ' + WED 16:30 (17:20–19:00)' : ''}`);
  assert.doesNotMatch([...h.d.querySelectorAll('.pane-note')].map(note => plain(note.textContent)).join(), /GS104/);
});

forBoth('the selection says the time and the regular slot; its button opens the window, and a saved change is one undo entry', async (t, page) => {
  const h = await openPage(t, page);
  await select(h, 10);
  assert.doesNotMatch(plain(panel(h).textContent), /Regular slot/);
  opener(h).click();
  assert.equal(plain(time(h, 'Title').textContent), 'Change time CS112 S1');
  await give(h, '09:10');
  assert.deepEqual(sent(h), [['placements/10/own-time/', { start_time: '09:10', whole_section: true, lock: false }]]);
  assert.ok(h.toasts.some(said => said.includes('New time: Sunday, Tuesday 09:10–10:25.')), h.toasts.join());
  assert.deepEqual([10, 11].map(id => only(drawn(h, id))), ['SUN 09:00 (09:10–10:25)', 'TUE 09:00 (09:10–10:25)']);
  assert.match(plain(panel(h).textContent), /09:10 ?– ?10:25.*Regular slot 09:00–10:15 · Not locked: the next Optimise puts it back in its regular slot\./);
  // Undo and Redo send back what the server said the classes had.
  const state = (id, start, end, ownStart, regular) => ({ placement_id: id, start_time: start, end_time: end, own_start: ownStart, regular_start: regular, is_locked: false });
  await history(h, 'undo');
  assert.deepEqual(sent(h), [['placements/10/own-time/', { restore: [state(10, '09:00', '10:15', '', ''), state(11, '09:00', '10:15', '', '')], override: false }]]);
  assert.deepEqual([10, 11].map(id => only(drawn(h, id))), ['SUN 09:00', 'TUE 09:00']);
  await history(h, 'redo');
  assert.deepEqual(sent(h), [['placements/10/own-time/', { restore: [state(10, '09:10', '10:25', '09:10', '09:00'), state(11, '09:10', '10:25', '09:10', '09:00')], override: false }]]);
  assert.deepEqual([10, 11].map(id => only(drawn(h, id))), ['SUN 09:00 (09:10–10:25)', 'TUE 09:00 (09:10–10:25)']);
  assert.deepEqual(h.asked, []);
  // Another change after an undo: what was undone is not there to redo any more.
  await history(h, 'undo');
  assert.equal(h.d.getElementById(h.side.redo).disabled, false);
  await select(h, 10);
  opener(h).click();
  await give(h, '09:05');
  assert.equal(h.d.getElementById(h.side.redo).disabled, true);
});

forBoth('the seats take long to count: the change can be saved before, and nothing of the page waits for them', async (t, page) => {
  const h = await openPage(t, page);
  await select(h, 10);
  h.late = /student-outcome-candidates/;
  opener(h).click();
  const field = time(h, 'Start');
  field.value = '09:10';
  field.dispatchEvent(new h.w.Event('input', { bubbles: true }));
  await wait(() => h.arrive, 'the seats are asked for');
  await settle();
  assert.match(plain(time(h, 'Seats').textContent), /counting/);
  assert.deepEqual([time(h, 'Save').disabled, time(h, 'Note').textContent], [false, '']);
  time(h, 'Form').dispatchEvent(new h.w.Event('submit', { bubbles: true, cancelable: true }));
  await wait(() => !isOpen(h), 'it is saved');
  h.arrive();
  await idle(h);
  assert.deepEqual(sent(h).map(([url]) => url), ['placements/10/own-time/']);
  assert.deepEqual([10, 11].map(id => only(drawn(h, id))), ['SUN 09:00 (09:10–10:25)', 'TUE 09:00 (09:10–10:25)']);
});

forBoth('all the meetings of the section are listed as the board has them', async (t, page) => {
  // The section's own list, as the last optimiser run left it.
  const listed = ['SUN', 'TUE'].map(day => ({ day, start_time: '09:00', end_time: '10:15', room: 'R1', instructor: 'Dr A' }));
  const h = await openPage(t, page, { change: boards => boards[2].slice(0, 2).forEach(row => { row.meetings = listed; }) });
  const meetings = () => (h.split ? [...h.d.querySelectorAll('#twsDrawerBody .meeting-row .t')] : [...panel(h).querySelectorAll('.tw-sel-meetings li bdi[dir="ltr"]')]).map(line => plain(line.textContent));
  await select(h, 10);
  if (h.split) h.w.openDrawer(0, 10);
  assert.deepEqual(meetings(), Array(2).fill('09:00–10:15'));
  (h.split ? h.d.getElementById('twsDrawerTime') : opener(h)).click();
  await give(h, '09:10');
  assert.deepEqual(meetings(), Array(2).fill('09:10–10:25'));
  if (!h.split) return;
  assert.match(plain(h.d.getElementById('twsDrawerSub').textContent), /09:10–10:25/);
  assert.equal(h.d.activeElement?.id, 'twsDrawerTime', 'drawn again, with the keyboard still on its button');
});

forBoth('a change that locked the class is undone over its own lock, and the slot’s note then says no more than the slot', async (t, page) => {
  const h = await openPage(t, page);
  await select(h, 10);
  opener(h).click();
  await give(h, '08:55', { lock: true });
  assert.equal(sent(h)[0][1].lock, true);
  assert.match(plain(panel(h).textContent), /Regular slot 09:00–10:15/);
  assert.doesNotMatch(plain(panel(h).textContent), /Not locked/);
  await history(h, 'undo');
  assert.deepEqual(sent(h).map(([, body]) => [body.override, body.restore.map(was => was.is_locked)]), [[true, [false, false]]]);
  await history(h, 'redo');
  assert.deepEqual(sent(h).map(([, body]) => [body.override, body.restore.map(was => was.is_locked)]), [[false, [true, true]]]);
});

forBoth('T opens it for the class that has the keyboard; one whose time cannot change says why instead', async (t, page) => {
  const h = await openPage(t, page, { change: boards => { boards[2][0].is_locked = true; boards[2][1].shared_with_other_scenario = true; } });
  const key = init => h.d.activeElement.dispatchEvent(new h.w.KeyboardEvent('keydown', { bubbles: true, cancelable: true, ...init }));
  const press = async id => {
    const card = cards(h, id)[0];
    key({ key: 'Tab' }); // what Tab does: a key, then the focus on that stop
    card.focus();
    assert.equal(h.d.activeElement, card);
    key({ key: 't', code: 'KeyT' });
    await settle();
  };
  await press(14);
  assert.equal(isOpen(h), true);
  assert.equal(plain(time(h, 'Title').textContent), 'Change time GS104 S1');
  h.w.UXControls.dialog.close(time(h, 'Dialog'));
  await idle(h);
  // The keys of the page do nothing to the class selected behind the window.
  await select(h, 14);
  opener(h).click();
  time(h, 'Steps').firstElementChild.focus();
  for (const pressed of [{ key: 'Delete' }, { key: 'l', code: 'KeyL' }, { key: 't', code: 'KeyT' }]) key(pressed);
  await settle();
  assert.deepEqual([isOpen(h), sent(h), h.asked], [true, [], []]);
  // Closed, the keyboard is on the button it was opened with, drawn again meanwhile.
  if (h.split) h.w.renderRpanel(); else h.w.renderRightPanel();
  h.w.UXControls.dialog.close(time(h, 'Dialog'));
  assert.equal(h.d.activeElement, opener(h));
  await idle(h);
  h.toasts.length = 0;
  await press(10);
  await press(15);
  await press(11);
  assert.equal(isOpen(h), false);
  assert.equal(h.toasts.length, 3, h.toasts.join());
  assert.match(h.toasts[0], /locked/);
  assert.equal(h.toasts[1], 'An English section moves only by its weekly patterns.');
  assert.match(h.toasts[2], h.split ? /^Another (?:scenario|timetable) owns/ : /^Another timetable owns/);
  // An English class has no button for it at all.
  await select(h, 15);
  assert.equal(opener(h), null);
  assert.deepEqual(sent(h), []);
});

forBoth('a removed class comes back with its own time', async (t, page) => {
  const h = await openPage(t, page, { change: boards => { own(boards[2][5], '08:50'); boards[2].splice(0, 5); boards[2][0].term_section_id = 110; } });
  h.agrees = true;
  if (h.split) await h.w.doRemove(16, 0); else await h.w.removePlacement(16);
  await idle(h);
  assert.deepEqual([sent(h).map(([url]) => url), cards(h, 16).length], [['placements/16/remove/'], 0]);
  await history(h, 'undo');
  const [[url, body]] = sent(h);
  assert.deepEqual([url, body.day, body.start_time, body.end_time, body.own_start, body.regular_start], ['placements/create/', 'THU', '08:50', '10:05', '08:50', '09:00']);
  assert.equal(only(drawn(h, 99)), 'THU 09:00 (08:50–10:05)');
});

forBoth('an Optimise says first how many classes it would put back, and afterwards how many it did', async (t, page) => {
  const h = await openPage(t, page, { goingBack: 2 });
  const run = async () => { if (h.split) await h.w.doOptimise('current'); else await h.w.runOptimiseMode('current'); await idle(h); };
  await run();
  assert.equal(h.asked.length, 1);
  assert.match(h.asked[0], /2 classes have a changed time and are not locked\. Optimise puts them back in their regular slots\. To keep a new time, lock the class first\./);
  assert.deepEqual(sent(h), [], 'not agreed: nothing runs');
  h.agrees = true;
  await run();
  assert.deepEqual(sent(h).map(([url]) => url), ['scenarios/1/optimise-v2/']);
  // The workspace reports a run in a dialog of its own, split view on the page.
  const report = () => (h.split ? plain(h.d.body.textContent) : h.asked.pop());
  assert.match(report(), /2 classes with a changed time were not locked: they went back to their regular slots before the run\./);
  // None to put back: nothing is said about it, and the workspace asks nothing.
  h.goingBack = 0;
  h.asked.length = 0;
  await run();
  assert.doesNotMatch(report(), /changed time were? not locked/);
  assert.deepEqual(h.asked, h.split ? ['Run Optimise Current (no regenerate)? This can take several minutes.'] : []);
  assert.equal(sent(h).length, 1);
});

test('workspace: a class with its own time is on the grid, and blocked with the slot it is drawn in', async t => {
  const h = await openPage(t, 'workspace', { change: boards => { own(boards[2][0], '08:50'); own(boards[2][3], '15:00'); }, blocked: [{ day: 'SUN', start: '09:00', end: '10:15' }] });
  const issues = h.page.computeBoardIssues().rows.filter(row => ['offGrid', 'blocked'].includes(row.kind)).map(row => [row.kind, ...(row.ids || [])].join(' '));
  assert.deepEqual([...issues], ['blocked 10']);
});

test('split: the other pane that shows the class is drawn again too', async t => {
  const h = await openPage(t, 'split');
  h.page.S.panes[1].boardId = 2;
  await h.w.loadAndRenderPane(1);
  await select(h, 10);
  opener(h).click();
  await give(h, '09:10');
  assert.deepEqual(drawn(h, 10), Array(2).fill('SUN 09:00 (09:10–10:25)'));
});

test('split: T where no class is says so, also while one is selected', async t => {
  const h = await openPage(t, 'split');
  const key = init => h.d.activeElement.dispatchEvent(new h.w.KeyboardEvent('keydown', { bubbles: true, cancelable: true, ...init }));
  await select(h, 10);
  key({ key: 'Tab' });
  h.d.querySelector('.tws-pane[data-idx="0"] .week-grid .cell[data-day="THU"][data-start="10:30"]').focus();
  key({ key: 't', code: 'KeyT' });
  assert.deepEqual([isOpen(h), plain(h.d.getElementById('twsGridSaid').textContent)], [false, 'No class at this time.']);
});

test('split: a class with its own time is suggested, protected, dragged and carried by its slot', async t => {
  const h = await openPage(t, 'split', { change: boards => { own(boards[2][0], '08:50'); own(boards[2][3], '15:00'); own(boards[8][0], '16:10'); } });
  const { S } = h.page;
  const row = S.panes[0].boardData.placements.find(p => p.id === 10);
  const offered = h.w.buildSplitSlotCandidates(0, row).filter(one => one.day === 'SUN').map(one => one.start).sort();
  assert.deepEqual([...offered], LECTURES.map(slot => slot.start).filter(start => start !== '09:00'));
  await select(h, 10);
  const protect = () => panel(h).querySelector('.tws-protect-btn[data-protect="time"]');
  protect().click();
  await idle(h);
  assert.deepEqual([protect().classList.contains('on'), plain(panel(h).querySelector('.tws-protect-panel .tws-protect-note').textContent)], [true, 'protected time SUN 09:00']);
  protect().click();
  await idle(h);
  // Let go in the slot it is drawn in, in a week and in a plain table: it stays.
  const drop = async (id, idx, day, start) => {
    const pane = h.d.querySelector(`.tws-pane[data-idx="${idx}"]`), data = {};
    const fire = (type, on) => {
      const event = new h.w.MouseEvent(type, { bubbles: true, cancelable: true });
      event.dataTransfer = { setData: (_type, value) => { data.value = value; }, getData: () => data.value, effectAllowed: '' };
      on.dispatchEvent(event);
    };
    fire('dragstart', pane.querySelector(`.cell.filled[data-placement-id="${id}"]`));
    fire('drop', pane.querySelector(`.cell[data-day="${day}"][data-start="${start}"]`));
    await idle(h);
    return sent(h);
  };
  assert.deepEqual(await drop(10, 0, 'SUN', '09:00'), []);
  assert.deepEqual(await drop(80, 1, 'WED', '16:00'), []);
  // The row beside a lab's own gives it the lab time it has: nothing is said to move there.
  const key = name => h.d.activeElement.dispatchEvent(new h.w.KeyboardEvent('keydown', { key: name, bubbles: true, cancelable: true }));
  key('Tab');
  h.d.querySelector('.tws-pane[data-idx="0"] .cell[data-placement-id="14"]').focus();
  key('Enter');
  await idle(h);
  key('Enter');
  key('ArrowUp');
  assert.match(plain(h.d.getElementById('twsGridSaid').textContent), /^Moving GS104 S1: choose a time/);
  key('Enter');
  await idle(h);
  assert.deepEqual(sent(h), []);
});

test('workspace: a class dropped where it is drawn stays as it is; elsewhere it is an ordinary move', async t => {
  const h = await openPage(t, 'workspace', { change: boards => {
    own(boards[2][0], '08:50');
    Object.assign(boards[2][2], { start_time: '10:50', end_time: '12:05' });
    own(boards[2][2], '10:40');
    own(boards[2][3], '15:00');
  } });
  // Onto a cell of the table the class is drawn in now: what that sends.
  const drop = async (id, day, start) => {
    const before = sent(h).length;
    const cell = cards(h, id)[0].closest('[role="grid"]').querySelector(`.tw-cell[data-day="${day}"][data-start="${start}"]`);
    cell.getBoundingClientRect = () => ({ left: 0, right: 100, width: 100, top: 0, bottom: 50, height: 50 });
    const event = new h.w.MouseEvent('drop', { bubbles: true, cancelable: true, clientX: 50 });
    event.dataTransfer = { getData: () => JSON.stringify({ type: 'move', placement_id: id }), setData() {} };
    cell.dispatchEvent(event);
    await idle(h);
    return sent(h).slice(before).map(([url, body]) => [url, ...Object.values(body)].join(' '));
  };
  assert.deepEqual(await drop(10, 'SUN', '09:00'), []);
  assert.deepEqual(await drop(12, 'MON', '10:50'), []);
  assert.deepEqual(await drop(12, 'MON', '10:30'), ['placements/12/move/ MON 10:30 11:45'], 'it shares as much with this column, and is not in it');
  assert.deepEqual(await drop(14, 'WED', '14:45'), [], 'a lab, in the column its slot is drawn in');
  assert.deepEqual(await drop(14, 'WED', '14:30'), [], 'the column beside it gives a lab the time it has');
  h.d.querySelectorAll('input[name="twGroupBy"]')[1].checked = true;
  h.d.querySelectorAll('input[name="twGroupBy"]')[1].dispatchEvent(new h.w.Event('change', { bubbles: true }));
  await idle(h);
  assert.deepEqual(await drop(10, 'SUN', '09:00'), []);
  assert.deepEqual(await drop(14, 'WED', '14:45'), []);
  assert.deepEqual(await drop(10, 'SUN', '10:30'), ['placements/10/move/ SUN 10:30 11:45']);
});

test('the window says a clash as the workspace’s Move window does, and split view refuses in the workspace’s words', async t => {
  // The kinds a verdict has, less the one that only counts (`crossBoardMinor`).
  const kinds = /_VERDICT_KINDS = \(([\s\S]*?)\n\)/.exec(read('core/services/timetable_workspace.py'))[1].match(/\w+/g).filter(kind => kind !== 'crossBoardMinor');
  for (const arabic of [false, true]) {
    const h = await openPage(t, 'workspace', { arabic });
    const { KINDS, TONE_LEAD, clashLine } = h.w.TimetableOwnTime;
    assert.deepEqual(Object.keys(KINDS), kinds);
    for (const kind of kinds) assert.equal(KINDS[kind], h.page.ISSUE_KINDS[kind][arabic ? 'ar' : 'en'], kind);
    for (const tone of Object.keys(TONE_LEAD)) assert.equal(TONE_LEAD[tone], h.page.TONE_LEAD[tone], tone);
    const other = { course_code: 'CS<1>', section: 'S&1', board_id: 2, board_label: 'Term 2', day: 'MON', start: '09:00', end: '10:15' };
    let compared = 0;
    for (const issue_kind of kinds) {
      for (const [students, blocked_students] of [[null, null], [1, 1], [2, 2], [7, 3], [11, 25], [100, 100]]) {
        for (const met of [other, { ...other, board_id: 8, board_label: 'Term "8"' }, { ...other, day: '', section: '' }]) {
          for (const source of ['students', 'h15_effect']) {
            if (source === 'h15_effect' && issue_kind !== 'time') continue; // the server’s effects are time clashes
            const item = { issue_kind, source, severity: 'critical', other: met, students, blocked_students, teacher: students === 1 ? '' : 'Dr <A>', room: students === 2 ? '' : 'R1' };
            if (issue_kind === 'blocked' || issue_kind === 'teacherRule') item.other = null;
            // Both pages hand the window the server's answer with its boards named (`withBoardNames`).
            assert.equal(String(clashLine(h.w.TimetableSaid.withBoardNames(item), 2)), h.page.moveDetailHtml(item, 2), JSON.stringify(item));
            compared += 1;
          }
        }
      }
    }
    assert.equal(compared, 9 * 18 + 18);
    const view = await openPage(t, 'split', { arabic });
    assert.equal(view.page.TIME_WORDS.busy, h.page.REFUSAL.busy);
    assert.equal(view.page.TIME_WORDS.english, h.page.REFUSAL.english);
  }
});

test('in Arabic both pages open the same window in Arabic', async t => {
  for (const page of Object.keys(PAGES)) {
    const h = await openPage(t, page, { arabic: true, change: boards => own(boards[2][0], '08:50') });
    await select(h, 10);
    assert.match(plain(panel(h).textContent), /الفترة الأصلية 09:00–10:15 · غير مقفل: يعيده التحسين التالي إلى فترته الأصلية\./);
    opener(h).click();
    assert.equal(plain(time(h, 'Title').textContent), 'تغيير الوقت CS112 S1');
    await give(h, '09:05');
    assert.ok(h.toasts.some(said => said.includes('الوقت الجديد: الأحد 09:05–10:20.')), h.toasts.join());
  }
});
