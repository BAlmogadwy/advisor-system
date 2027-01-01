/* Suggest moves (step 2 of the best seating): Optimise ▾ → Suggest moves… reads
   /scenarios/<id>/move-suggestions/ once per data version and draws its
   groups, best first, each row with the Move dialog's verdict; a row's Move…
   opens the Move dialog on that meeting with that time chosen, a locked one
   is shown on the board instead. The production template and scripts, with
   scripted HTTP; no database or server. The scenario has two boards: Term 7
   (CS323 S1 and AI11 S1, whose time is locked) and Term 4 (MATH201 S2). */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const { JSDOM } = require('jsdom');
const root = path.join(__dirname, '../..');
const read = file => fs.readFileSync(path.join(root, file), 'utf8');
const template = read('core/templates/core/timetable_workspace.html');
const settle = () => new Promise(resolve => setImmediate(resolve));
const wait = async condition => { for (let i = 0; i < 200; i++) { if (condition()) return; await settle(); } assert.fail('UI did not settle'); };
const deferred = () => { let resolve; const promise = new Promise(done => { resolve = done; }); return { promise, resolve }; };

const COLUMNS = [{ label: '09:00', start: '09:00', end: '10:15' }, { label: '10:30', start: '10:30', end: '11:45' }, { label: '13:00', start: '13:00', end: '14:15' }];
const scenario = { id: 1, name: 'Draft <one>', status: 'draft', slot_config: COLUMNS };
const BOARDS = [{ id: 2, label: 'Term 7', nominal_term: 7, primary_count: 2 }, { id: 3, label: 'Term 4', nominal_term: 4, primary_count: 1 }];
const meeting = (id, extra = {}) => ({ id, term_section_id: id + 100, course_code: `AI${id}`, section: 'S1', day: 'SUN', start_time: '09:00', end_time: '10:15',
  room: 'R1', meetings: [], available_capacity: 24, needs_room: true, room_state: 'assigned', is_online: false, shared_with_other_scenario: false, is_locked: false, ...extra });
const PLACED = {
  2: [meeting(10, { course_code: 'CS323', board_id: 2 }), meeting(11, { board_id: 2, start_time: '10:30', end_time: '11:45', is_locked: true })],
  3: [meeting(30, { course_code: 'MATH201', section: 'S2', board_id: 3, day: 'TUE' })],
};
const quality = { ok: true, scenario_id: 1, instructor: { assessed: true, working_days: 18, idle_minutes: 780 }, soft_seats: { assessed: true, unresolved: 18 },
  rooms: { assessed: true, shortages: 0, details: [] }, assigned_student_clashes: { assessed: true, count: 0 } };
const quiet = { summary: { critical: 0, warning: 0 }, overlaps: [], instructor_clashes: [], room_clashes: [], cross_board_conflicts: [], hard_overlap_threshold: 20 };

/* The Move dialog's verdicts, as the server's slot preview gives them. */
const item = (issue_kind, severity, extra = {}) => ({ issue_kind, severity, source: issue_kind, meeting: null, other: null, room: null, teacher: null, students: null, blocked_students: null, ...extra });
const verdictOf = (items = []) => {
  const counts = { critical: 0, warning: 0, info: 0 };
  items.forEach(entry => { counts[entry.severity]++; });
  return { severity: ['critical', 'warning', 'info'].find(s => counts[s]) || 'ok', counts, students: 0, items, more: 0, own_section_meeting: false };
};
const ROOM = item('room', 'critical', { room: 'R1', other: { course_code: 'AI222', section: 'S1', board_id: 3, board_label: 'Term 4', day: 'THU', start: '10:30', end: '11:45' } });
const SOFT = item('softOverlap', 'warning', { source: 'students', students: 4, other: { course_code: 'AI555', section: 'S1', board_id: 2, board_label: 'Term 7', day: 'MON', start: '09:00', end: '10:15' } });
const slot = (day, start, end, rank, verdict = verdictOf()) => ({ kind: 'lect', day, start, end, score: rank, tone: 'clean', critical_count: 0, warning_count: 0, rank, verdict, verdict_rank: rank });
// The Move dialog ranks Tuesday 09:00 first; every suggested time is lower.
const SLOTS = [slot('TUE', '09:00', '10:15', 1), slot('WED', '13:00', '14:15', 2), slot('MON', '09:00', '10:15', 3, verdictOf([SOFT])), slot('THU', '10:30', '11:45', 4, verdictOf([ROOM]))];

/* The suggestions (tiered): at-risk 2 · required 22 · flexible 140 now. */
const GOALS = { high_risk: 2, t1: 10, t2_over: 12, total: 162 };
const BEFORE = { high_risk: 2, required: 22, flexible: 140, total: 162 };
const move = (p, board, to, after, goals, verdict, extra = {}) => ({
  placement_id: p.id, term_section_id: p.term_section_id, board_id: board.id, board_label: board.label, course_code: p.course_code, course_key: p.course_code,
  section: p.section, from: { day: p.day, start: p.start_time, end: p.end_time }, to, room: p.room, locked: p.is_locked,
  after, change: Object.fromEntries(Object.keys(after).map(key => [key, after[key] - BEFORE[key]])), goals, verdict, ...extra,
});
// CS323 S1 to Wednesday 13:00: one at-risk student fewer, one more required request.
const AT_RISK = move(PLACED[2][0], BOARDS[0], { day: 'WED', start: '13:00', end: '14:15' },
  { high_risk: 1, required: 23, flexible: 140, total: 163 }, { high_risk: 1, t1: 11, t2_over: 12, total: 163 }, verdictOf());
// AI11 S1 (time locked) to Monday 09:00: two required requests fewer.
const LOCKED = move(PLACED[2][1], BOARDS[0], { day: 'MON', start: '09:00', end: '10:15' },
  { high_risk: 2, required: 20, flexible: 141, total: 161 }, { high_risk: 2, t1: 8, t2_over: 12, total: 161 }, verdictOf([SOFT]));
// MATH201 S2 (Term 4) to Thursday 10:30: a major-course request seated for a
// foundation over tolerance, so required does not fall.
const TRADE = move(PLACED[3][0], BOARDS[1], { day: 'THU', start: '10:30', end: '11:45' },
  { high_risk: 2, required: 22, flexible: 139, total: 161 }, { high_risk: 2, t1: 9, t2_over: 13, total: 161 }, verdictOf([ROOM]));
const COVERAGE = { meetings: 41, moves: 615, excluded: { policy: 4, external: 0, shared_boards: 1, parked: 3 }, may_improve: 50, checked: 30, verdicts: 12, complete: true, weeks: 120, seconds: 2.781 };
const answer = (extra = {}) => ({
  ok: true, scenario_id: 1, available: true, layout: 'tiered', before: BEFORE, goals: GOALS, keep: 3, coverage: COVERAGE,
  groups: { high_risk: { best: [AT_RISK], unlocked: [AT_RISK] }, required: { best: [LOCKED, TRADE], unlocked: [TRADE] }, flexible: { best: [], unlocked: [] } },
  ...extra,
});

async function harness(t, { suggest = () => answer(), arabic = false, extra = {}, board = () => undefined } = {}) {
  const html = template.replace(/<script[\s\S]*?<\/script>/g, '').replace(/{%[\s\S]*?%}/g, '').replace(/{{[\s\S]*?}}/g, '');
  const dom = new JSDOM(html, { runScripts: 'outside-only', url: 'http://localhost/timetable-workspace/' });
  const w = dom.window, d = w.document, requests = [], notices = [], errors = [], reads = [];
  w.addEventListener('error', event => errors.push(event.error));
  t.after(() => { dom.window.close(); assert.deepEqual(errors, []); });
  // base.html loads shared-utils (esc, safeHtml, pluralAr) on every page.
  w.eval(read('static/js/shared-utils.js'));
  w.LANGUAGE_CODE = arabic ? 'ar' : 'en';
  d.documentElement.lang = arabic ? 'ar' : 'en';
  w._injectCsrf = value => value;
  w.debounce = fn => fn;
  w.notify = Object.fromEntries(['error', 'warning', 'success'].map(type => [type, text => notices.push({ type, text })]));
  w.dlg = { confirm: async () => false };
  w.HTMLElement.prototype.scrollIntoView = () => {};
  w.fetch = async (url, opts = {}) => {
    requests.push({ url, opts });
    let body;
    if (url === '/ops/tw/scenarios/1/move-suggestions/') {
      reads.push(url);
      body = await suggest(reads.length);
      if (body instanceof Error) throw body;
    } else if (url.startsWith('/ops/tw/scenarios/?')) body = { scenarios: [scenario] };
    else if (url === '/ops/tw/scenarios/1/') body = { scenario: { ...scenario, ...extra }, active_job: null };
    else if (url.includes('/quality/')) body = quality;
    else if (url.startsWith('/ops/tw/boards/?')) body = { boards: BOARDS };
    else if (/^\/ops\/tw\/boards\/[23]\/$/.test(url)) body = board(url) || { placements: PLACED[url.split('/')[4]], slot_config: COLUMNS };
    else if (url.includes('/conflicts/')) body = quiet;
    else if (url.includes('/capacity/')) body = { courses: [], totals: {} };
    else if (url.includes('/budget/')) body = { budget: [] };
    else if (url.includes('/unplaced/')) body = { unplaced: [] };
    else if (url.includes('/readiness/')) body = { readiness: { ready: true, blockers: [], warnings: [], blocker_items: [], warning_items: [] } };
    else if (url.includes('/slot-candidates/')) {
      const id = Number(/placements\/(\d+)\//.exec(url)[1]);
      const p = [...PLACED[2], ...PLACED[3]].find(row => row.id === id);
      body = { ok: true, placement: { id, course_code: p.course_code, section: p.section, board_id: p.board_id, day: p.day, start: p.start_time, end: p.end_time },
        current_verdict: verdictOf(), hard_student_threshold: 20, candidates: SLOTS };
    } else if (url === '/ops/tw/placements/10/lock/' && opts.method === 'POST') body = await new Promise(resolve => { w.__releaseLock = () => resolve({ ok: true }); });
    else assert.fail(`Unexpected request ${url}`);
    return { ok: !body.httpError, status: body.httpError || 200, headers: { get: () => null }, json: async () => body };
  };
  d.getElementById('twYear').value = '1448'; d.getElementById('twTerm').value = '1';
  for (const file of ['timetable-meeting-policy', 'timetable-slot-config', 'timetable-section-teacher', 'timetable-programme-mark', 'timetable-said', 'timetable-room-choice', 'timetable-hotspots', 'ux-controls']) {
    w.eval(read(`static/js/${file}.js`));
  }
  w.eval(read('static/js/page-timetable-workspace.js'));
  await wait(() => d.getElementById('twScenario').options.length === 2);
  d.getElementById('twScenario').value = '1';
  await w.onScenarioChange();
  const dialog = d.getElementById('twSuggestDialog');
  const h = {
    w, d, requests, notices, reads, dialog,
    open: () => w.UXControls.dialog.isOpen(dialog),
    item: d.getElementById('twSuggestMoves'),
    status: () => d.getElementById('twSuggestStatus').textContent,
    // What was weighed: the body's last line, only while there is an answer.
    note: () => d.getElementById('twSuggestNote')?.textContent ?? '',
    body: () => d.getElementById('twSuggestBody'),
    groups: () => [...d.querySelectorAll('#twSuggestBody fieldset.ux-field')].map(group => ({
      legend: group.querySelector('legend').textContent,
      hint: [...group.querySelectorAll(':scope > p.ux-field-hint')].map(p => p.textContent),
      rows: [...group.querySelectorAll('.ux-choice')].map(row => [...row.children].map(child => child.textContent)),
    })),
    buttons: () => [...d.querySelectorAll('#twSuggestBody [data-tw-suggest-go]')],
    list: () => [...d.querySelectorAll('#twSuggestBody input[name="twSuggestList"]')],
  };
  return h;
}
// Weighing ends: rows, or the words of why there are none.
const weighing = h => /^(Weighing|جارٍ وزن)/.test(h.status());
const ready = h => wait(() => !weighing(h));

test('S1 one read; the groups in the score’s order, each row with its move, board, counts and the Move dialog’s verdict', async t => {
  const h = await harness(t);
  assert.equal(h.item.disabled, false);
  assert.equal(h.item.tagName, 'BUTTON');
  // In the Optimise menu, and no optimiser run (a tw-opt-item is one).
  assert.equal(h.item.closest('[role="menu"]').id, 'twOptimiseDropdown');
  assert.equal(h.item.classList.contains('tw-opt-item'), false);
  h.item.click();
  assert.equal(h.open(), true);
  // Weighing: said above the body, the body's list busy.
  assert.equal(h.status(), 'Weighing every move of one meeting… This can take half a minute.');
  assert.equal(h.body().querySelector('.ux-choice-list').getAttribute('aria-busy'), 'true');
  assert.equal(h.d.activeElement, h.body());
  await ready(h);
  assert.deepEqual(h.reads, ['/ops/tw/scenarios/1/move-suggestions/']);
  assert.equal(h.status(), '');
  assert.equal(h.d.getElementById('twSuggestScenario').textContent, 'Draft <one>');
  assert.equal(h.body().querySelector(':scope > p.ux-field-hint').textContent, 'Best seating now: At-risk unseated 2 · Required unseated 22 · Flexible unseated 140');
  assert.deepEqual(h.groups(), [
    { legend: 'Fewer at-risk students unseated', hint: [], rows: [[
      'CS323 S1No clash found', 'Sunday 09:00–10:15 → Wednesday 13:00–14:15 · Term 7', 'At-risk unseated 2 → 1 · Required unseated 22 → 23', 'Move…']] },
    { legend: 'Fewer required requests unseated', hint: ['Each move here leaves the counts of the groups above unchanged.'], rows: [
      ['AI11 S1Time lockedLowers quality: Overlap students can route round', 'Sunday 10:30–11:45 → Monday 09:00–10:15 · Term 7',
        'Required unseated 22 → 20 · Flexible unseated 140 → 141', 'This meeting’s time is locked: unlock it first to move it.', 'Show on the board'],
      ['MATH201 S2Blocks publishing: Room double-booked', 'Tuesday 09:00–10:15 → Thursday 10:30–11:45 · Term 4', 'Flexible unseated 140 → 139',
        'Major-course requests 10 → 9 · Shared foundations over tolerance 12 → 13', 'Move…'],
    ] },
    { legend: 'Fewer flexible requests unseated', hint: ['Each move here leaves the counts of the groups above unchanged.', 'No single move lowers this.'], rows: [] },
  ]);
  // The tone is the verdict's, on the row and in its icon; never colour alone.
  const rows = [...h.body().querySelectorAll('.ux-choice')];
  assert.deepEqual(rows.map(row => [row.dataset.tone, row.querySelector('.ux-tone-icon')?.dataset.tone]), [['ok', 'ok'], ['warning', 'warning'], ['critical', 'critical']]);
  assert.ok(rows.every(row => row.matches('.ux-choice-static') && !row.querySelector('input')));
  assert.equal(rows[1].querySelector('.pill-status').textContent, 'Time locked');
  // Each button says which move it is (its row's title, move and counts).
  const first = h.buttons()[0];
  assert.deepEqual(first.getAttribute('aria-describedby').split(' ').map(id => h.d.getElementById(id).textContent),
    ['CS323 S1No clash found', 'Sunday 09:00–10:15 → Wednesday 13:00–14:15 · Term 7', 'At-risk unseated 2 → 1 · Required unseated 22 → 23']);
  assert.deepEqual(h.buttons().map(button => button.dataset.focusKey), ['suggest-go:high_risk:best:0', 'suggest-go:required:best:0', 'suggest-go:required:best:1']);
  assert.deepEqual(h.buttons()[2].getAttribute('aria-describedby').split(' ').map(id => h.d.getElementById(id).textContent),
    ['MATH201 S2Blocks publishing: Room double-booked', 'Tuesday 09:00–10:15 → Thursday 10:30–11:45 · Term 4', 'Flexible unseated 140 → 139',
      'Major-course requests 10 → 9 · Shared foundations over tolerance 12 → 13']);
  // The times are isolated left to right; the body's last line says what was
  // weighed, and the foot holds the two buttons only (a long line there split them).
  assert.ok([...rows[0].querySelectorAll('bdi[dir="ltr"]')].map(bdi => bdi.textContent).join() === '09:00–10:15,13:00–14:15');
  assert.equal(h.note(), 'Weighed 41 meetings and 615 moves in 2.8 s. Meetings not weighed: English (moves by its patterns) 4 · on more than one board 1 · parked off the week 3.');
  assert.equal(h.body().lastElementChild.id, 'twSuggestNote');
  assert.deepEqual([...h.dialog.querySelector('.ux-dialog-foot').children].map(el => el.id || (el.matches('button[data-dialog-close]') ? 'close' : el.tagName)), ['twSuggestAgain', 'close']);
  assert.deepEqual(h.notices, []);
  h.dialog.querySelector('.ux-dialog-foot [data-dialog-close]').click();
  assert.equal(h.open(), false);
  assert.equal(h.d.activeElement, h.d.getElementById('twOptimiseMenu'));
});

const NO_LOCKS = () => answer({ groups: { high_risk: { best: [AT_RISK], unlocked: [AT_RISK] }, required: { best: [TRADE], unlocked: [TRADE] }, flexible: { best: [], unlocked: [] } } });
test('S2 a locked meeting makes the two lists differ: the switch shows them, and keeps the choice', async t => {
  const h = await harness(t, { suggest: n => (n === 1 ? answer() : NO_LOCKS()) });
  h.item.click();
  await ready(h);
  const seg = h.body().querySelector('.ux-seg[role="radiogroup"]');
  assert.equal(seg.getAttribute('aria-label'), 'Meetings');
  assert.deepEqual(h.list().map(radio => [radio.value, radio.checked, radio.closest('label').textContent]), [['best', true, 'Any meeting'], ['unlocked', false, 'Unlocked only']]);
  const unlocked = h.list()[1];
  unlocked.focus();
  unlocked.checked = true;
  unlocked.dispatchEvent(new h.w.Event('change', { bubbles: true }));
  assert.deepEqual(h.groups()[1].rows.map(row => row[0]), ['MATH201 S2Blocks publishing: Room double-booked']);
  assert.deepEqual(h.buttons().map(button => button.dataset.focusKey), ['suggest-go:high_risk:unlocked:0', 'suggest-go:required:unlocked:0']);
  assert.deepEqual(h.list().map(radio => radio.checked), [false, true]);
  // The keyboard stays on the switch through the redraw.
  assert.equal(h.d.activeElement, h.list()[1]);
  // Closed and opened again: the same answer at once, the same list.
  h.w.UXControls.dialog.close(h.dialog, 'close');
  h.item.click();
  assert.deepEqual([h.reads.length, h.list().map(radio => radio.checked), h.groups()[1].rows.length], [1, [false, true], 1]);
  // With no locked row among the best ones the lists are the same: no
  // switch, and the best rows whatever was chosen.
  h.d.getElementById('twSuggestAgain').click();
  await ready(h);
  assert.equal(h.body().querySelector('.ux-seg'), null);
  assert.deepEqual(h.buttons().map(button => button.dataset.focusKey), ['suggest-go:high_risk:best:0', 'suggest-go:required:best:0']);
});

test('S3 Move… closes the dialog and opens the Move dialog on the meeting with its time chosen, on its own board', async t => {
  const h = await harness(t);
  h.item.click();
  await ready(h);
  // Term 4's MATH201 S2 from Term 7: its board opens first.
  assert.equal(h.w.TW.boardId, 2);
  h.buttons()[2].click();
  assert.equal(h.open(), false);
  const radios = () => [...h.d.querySelectorAll('#twMoveBody input[name="twMoveChoice"]')];
  await wait(() => radios().length > 0);
  assert.equal(h.w.TW.loadedBoardId, 3);
  assert.equal(h.d.getElementById('twMoveTitle').textContent, 'Move MATH201 S2');
  // The suggestion's time is chosen (the dialog itself would choose Tuesday).
  assert.deepEqual(radios().map(radio => [radio.value, radio.checked]), [['TUE|09:00', false], ['WED|13:00', false], ['MON|09:00', false], ['THU|10:30', true]]);
  assert.equal(h.d.activeElement, radios()[3]);
  assert.equal(h.d.getElementById('twMoveNote').textContent, 'Chosen: Blocks publishing: Room double-booked');
  assert.ok(h.requests.some(r => r.url === '/ops/tw/placements/30/slot-candidates/?verdict=1&offer=manual'));
  // Closed, the keyboard goes to the meeting's card.
  h.w.UXControls.dialog.close(h.d.getElementById('twMoveDialog'), 'close');
  assert.equal(h.d.activeElement, h.d.querySelector('.tw-card[data-placement-id="30"]'));
  // Back to Term 7 for CS323 S1 (the answer is kept: no write since): its
  // board is read, and read no more while it is open.
  const boardReads = () => h.requests.filter(r => r.url === '/ops/tw/boards/2/').length;
  const before = boardReads();
  const toWednesday = async () => {
    h.item.click();
    assert.equal(h.buttons().length, 3);
    h.buttons()[0].click();
    await wait(() => radios().length > 0 && h.d.getElementById('twMoveTitle').textContent === 'Move CS323 S1');
    assert.equal(radios().find(radio => radio.checked).value, 'WED|13:00');
    h.w.UXControls.dialog.close(h.d.getElementById('twMoveDialog'), 'close');
  };
  await toWednesday();
  assert.equal(boardReads(), before + 1);
  await toWednesday();
  assert.equal(boardReads(), before + 1);
  assert.equal(h.reads.length, 1);
  // Opened by hand after it, the Move dialog chooses its own best; so it does
  // for a time it does not offer.
  for (const options of [{}, { prefer: 'FRI|09:00' }]) {
    h.w.openMoveDialog(h.w.TW.placements.find(p => p.id === 10), { origin: 'placement:10', ...options });
    await wait(() => radios().some(radio => radio.checked));
    assert.equal(radios().find(radio => radio.checked).value, 'TUE|09:00');
    h.w.UXControls.dialog.close(h.d.getElementById('twMoveDialog'), 'close');
  }
  assert.deepEqual(h.notices, []);
});

test('S4 a locked meeting is shown on the board: its card selected and given the keyboard, no Move dialog and no toast', async t => {
  const h = await harness(t);
  h.item.click();
  await ready(h);
  h.buttons()[1].click();
  assert.equal(h.open(), false);
  const cardOf = id => h.d.querySelector(`.tw-card[data-placement-id="${id}"]`);
  await wait(() => h.d.activeElement === cardOf(11));
  assert.equal(h.w.TW.selectedPlacementId, 11);
  assert.ok(cardOf(11).classList.contains('is-selected'));
  assert.ok(cardOf(11).classList.contains('highlight'));
  assert.equal(h.w.UXControls.dialog.isOpen(h.d.getElementById('twMoveDialog')), false);
  assert.ok(!h.requests.some(r => r.url.includes('/slot-candidates/')));
  assert.deepEqual(h.notices, []);
  // Published: the read is reachable (Optimise ▾ opens; its runs and the
  // Optimise button stay off), and every row shows its card; Move… would be refused.
  const published = await harness(t, { extra: { status: 'published' } });
  assert.deepEqual(['twOptimiseMenu', 'twOptimise'].map(id => published.d.getElementById(id).disabled), [false, true]);
  assert.deepEqual([...published.d.querySelectorAll('#twOptimiseDropdown .tw-opt-item')].map(item => item.disabled), [true, true]);
  assert.equal(published.item.disabled, false);
  published.item.click();
  await ready(published);
  assert.deepEqual(published.buttons().map(button => button.textContent), ['Show on the board', 'Show on the board', 'Show on the board']);
  published.buttons()[0].click();
  await wait(() => published.w.TW.selectedPlacementId === 10);
  assert.equal(published.w.UXControls.dialog.isOpen(published.d.getElementById('twMoveDialog')), false);
  assert.deepEqual(published.notices, []);
});

test('S5 a meeting the gate holds now is shown with the gate’s words; one gone is said', async t => {
  const h = await harness(t);
  h.item.click();
  await ready(h);
  // Locked since the read (the read is kept for its data version).
  h.w.TW.placements.find(p => p.id === 10).is_locked = true;
  h.buttons()[0].click();
  await wait(() => h.notices.length > 0);
  assert.deepEqual(h.notices, [{ type: 'warning', text: "This section's time is locked. Unlock its time to move it; its room can still change." }]);
  assert.equal(h.w.TW.selectedPlacementId, 10);
  assert.equal(h.w.UXControls.dialog.isOpen(h.d.getElementById('twMoveDialog')), false);
  // Gone from its board.
  const gone = await harness(t, { suggest: () => answer({ groups: { high_risk: { best: [{ ...AT_RISK, placement_id: 99 }], unlocked: [] }, required: { best: [], unlocked: [] }, flexible: { best: [], unlocked: [] } } }) });
  gone.item.click();
  await ready(gone);
  gone.buttons()[0].click();
  await wait(() => gone.notices.length > 0);
  assert.deepEqual(gone.notices, [{ type: 'warning', text: 'This meeting is no longer in the timetable.' }]);
  // Term 4 cannot be read: the board's own error, and no Move dialog.
  const broken = await harness(t, { board: url => (url === '/ops/tw/boards/3/' ? { httpError: 500, ok: false, error: { message: 'Board failed' } } : undefined) });
  broken.item.click();
  await ready(broken);
  broken.buttons()[2].click();
  await wait(() => broken.notices.length > 0);
  for (let i = 0; i < 10; i++) await settle();
  assert.deepEqual(broken.notices, [{ type: 'error', text: 'Board failed' }]);
  assert.equal(broken.w.UXControls.dialog.isOpen(broken.d.getElementById('twMoveDialog')), false);
  assert.equal(broken.w.TW.boardId, 2);
});

test('S6 kept for its data version: opened again at once, read again after a write; Check again reads afresh; a read in flight is joined', async t => {
  const first = deferred();
  const h = await harness(t, { suggest: n => (n === 1 ? first.promise : answer()) });
  h.item.click();
  // Closed while weighing, opened again: the same read, still weighing.
  h.w.UXControls.dialog.close(h.dialog, 'close');
  h.item.click();
  assert.equal(h.status(), 'Weighing every move of one meeting… This can take half a minute.');
  first.resolve(answer());
  await ready(h);
  assert.equal(h.reads.length, 1);
  assert.equal(h.buttons().length, 3);
  h.w.UXControls.dialog.close(h.dialog, 'close');
  assert.equal(h.d.activeElement, h.d.getElementById('twOptimiseMenu'));
  h.item.click();
  assert.deepEqual([h.reads.length, h.buttons().length], [1, 3]);
  // Check again: a new read even though the answer is kept.
  h.d.getElementById('twSuggestAgain').click();
  assert.equal(h.buttons().length, 0);
  await ready(h);
  assert.equal(h.reads.length, 2);
  // A write while it is open: the rows go, and the status says why.
  h.w.TW.dataVersion++;
  h.w.syncWorkspaceControls();
  assert.deepEqual([h.status(), h.buttons().length], ['The timetable changed since these moves were weighed.', 0]);
  assert.equal(h.note(), '');
  h.w.UXControls.dialog.close(h.dialog, 'close');
  h.item.click();
  await ready(h);
  assert.deepEqual([h.reads.length, h.buttons().length, h.status()], [3, 3, '']);
});

test('S7 a late answer of an older read never replaces a newer one', async t => {
  const slow = deferred();
  const h = await harness(t, { suggest: n => (n === 1 ? slow.promise : answer({ groups: { high_risk: { best: [], unlocked: [] }, required: { best: [TRADE], unlocked: [TRADE] }, flexible: { best: [], unlocked: [] } } })) });
  h.item.click();
  h.w.TW.dataVersion++;
  h.d.getElementById('twSuggestAgain').click();
  await ready(h);
  assert.deepEqual(h.buttons().map(button => button.dataset.focusKey), ['suggest-go:required:best:0']);
  slow.resolve(answer());
  for (let i = 0; i < 10; i++) await settle();
  assert.deepEqual(h.buttons().map(button => button.dataset.focusKey), ['suggest-go:required:best:0']);
  assert.equal(h.reads.length, 2);
});

test('S8 nothing to rank, and every failure, in words', async t => {
  const cases = [
    [{ ...answer(), available: false, reason: 'out_of_time', groups: null, before: null, goals: null, coverage: { meetings: 41, moves: 615, excluded: { policy: 0, external: 2, shared_boards: 0, parked: 0 } } },
      'The best seating of this timetable was not proven in the time allowed, so no move is ranked.', "Weighed 41 meetings and 615 moves. Meetings not weighed: another timetable's 2."],
    [{ ...answer(), available: false, reason: 'no_placements', coverage: null }, 'Nothing is placed in this timetable yet.', ''],
    [{ ...answer(), available: false, reason: 'too_large', coverage: { meetings: 1, moves: 1, excluded: { policy: 0, external: 0, shared_boards: 0, parked: 0 } } },
      'No move is ranked: there are too many ways to seat the students to check.', 'Weighed 1 meeting and 1 move.'],
    [{ ...answer(), available: false, reason: 'no_student_demand', coverage: null }, "No student needs a seat in this timetable's courses.", ''],
    [{ ...answer(), available: false, reason: 'not_proven', coverage: null }, 'The best seating of this timetable could not be proven, so no move is ranked.', ''],
    [{ ...answer(), available: false, reason: 'assessment_failed', coverage: null }, 'The exact count failed, so no move is ranked.', ''],
    [{ httpError: 409, ok: false, error: { code: 'INCOMPLETE_ENGLISH_PATTERN', message: 'Move suggestions need every English section on one complete weekly pattern; ENG101 S3 is not.' } },
      'Move suggestions need every English section on one complete weekly pattern; ENG101 S3 is not.', ''],
    [{ httpError: 404, ok: false, error: { code: 'NOT_FOUND', message: 'Scenario not found' } }, 'This timetable no longer exists.', ''],
    [{ httpError: 500, ok: false, error: { code: 'SERVER_ERROR', message: 'boom' } }, 'The suggestions could not be worked out.', ''],
    [{ httpError: 503, ok: false, error: { code: 'UNAVAILABLE', message: 'later' } }, 'The server is busy; try again in a moment.', ''],
    [{ httpError: 429, ok: false, error: { code: 'SERVER_BUSY', message: 'later' } }, 'The server is busy; try again in a moment.', ''],
    [new Error('offline'), 'The suggestions could not be worked out.', ''],
  ];
  // One page: each answer read afresh by Check again (a failure is never kept).
  let current = null;
  const h = await harness(t, { suggest: () => current });
  for (const [index, [body, words, note]] of cases.entries()) {
    current = body;
    if (index) h.d.getElementById('twSuggestAgain').click();
    else h.item.click();
    await ready(h);
    // Nothing ranked: the body holds what was weighed, if anything, and nothing else.
    assert.deepEqual([h.status(), h.note(), h.body().textContent, h.body().querySelectorAll('button, input').length, h.notices], [words, note, note, 0, []], words);
  }
  assert.equal(h.reads.length, cases.length);
  // The last read failed: opened again, it is read again.
  current = answer();
  h.w.UXControls.dialog.close(h.dialog, 'close');
  h.item.click();
  await ready(h);
  assert.deepEqual([h.reads.length, h.buttons().length, h.status()], [cases.length + 1, 3, '']);
  // Time ran out while weighing: the rows are proven, a better one may exist.
  const late = await harness(t, { suggest: () => answer({ coverage: { ...COVERAGE, complete: false } }) });
  late.item.click();
  await ready(late);
  assert.deepEqual([late.status(), late.buttons().length],
    ['Time ran out before every move was weighed: each move listed is proven, but a better one may exist.', 3]);
});

test('S9 off with no scenario and while the page is busy; a read, never a write', async t => {
  const h = await harness(t);
  // A write in flight: off until it ends.
  const write = h.w.twFetch('/ops/tw/placements/10/lock/', { method: 'POST' });
  assert.equal(h.item.disabled, true);
  h.w.__releaseLock();
  await write;
  assert.equal(h.item.disabled, false);
  h.item.click();
  await ready(h);
  assert.ok(h.requests.filter(r => r.url.endsWith('/move-suggestions/')).every(r => (r.opts.method || 'GET') === 'GET'));
  // The template's menu item is off until the page has a scenario.
  assert.match(template, /id="twSuggestMoves" disabled>/);
});

test('S10 legacy layout, Arabic words, and the server’s text kept as text', async t => {
  const legacy = answer({
    layout: 'legacy', before: { tier_a_students: 1, students: 30, total: 120 }, goals: { tier_a_students: 1, students: 30, total: 120 },
    groups: {
      students: { best: [{ ...AT_RISK, course_code: 'CS<b>323</b>', board_label: 'Term <7>', after: { tier_a_students: 0, students: 29, total: 121 }, change: { tier_a_students: -1, students: -1, total: 1 } }], unlocked: [] },
      total: { best: [], unlocked: [] },
    },
  });
  const h = await harness(t, { suggest: () => legacy, arabic: true });
  h.item.click();
  await ready(h);
  assert.equal(h.body().querySelector(':scope > p.ux-field-hint').textContent, 'أفضل توزيع الآن: طلاب معرضون للخطر بلا مقعد 1 · طلاب بلا مقعد 30 · بلا مقعد 120');
  assert.deepEqual(h.groups(), [
    { legend: 'عدد أقل من الطلاب بلا مقعد', hint: [], rows: [[
      'CS<b>323</b> S1لا تعارض', 'الأحد 09:00–10:15 ← الأربعاء 13:00–14:15 · Term <7>',
      'طلاب معرضون للخطر بلا مقعد 1 ← 0 · طلاب بلا مقعد 30 ← 29 · بلا مقعد 120 ← 121', 'نقل…']] },
    { legend: 'عدد أقل من الطلبات بلا مقعد', hint: ['كل نقلة هنا تترك أعداد المجموعات السابقة دون تغيير.', 'لا توجد نقلة واحدة تخفض هذا العدد.'], rows: [] },
  ]);
  // Markup in the server's text is never markup on the page.
  assert.equal(h.body().querySelector('b'), null);
  assert.equal(h.note(), 'وُزنت النقلات: اللقاءات 41 · النقلات 615 · 2.8 ث. لقاءات لم تُوزن: الإنجليزية (تُنقل بأنماطها) 4 · على أكثر من لوحة 1 · خارج أيام الأسبوع 3.');
  // No locked row among the best: no switch.
  assert.equal(h.body().querySelector('.ux-seg'), null);
  h.d.getElementById('twSuggestAgain').click();
  assert.equal(h.status(), 'جارٍ وزن كل نقلة للقاء واحد… قد يستغرق ذلك نصف دقيقة.');
  await ready(h);
  // The template's Arabic words, as the page shows them.
  assert.match(template, /id="twSuggestAgain">{% if LANGUAGE_CODE == 'ar' %}إعادة التحقق{% else %}Check again{% endif %}/);
  assert.match(template, /id="twSuggestTitle">{% if LANGUAGE_CODE == 'ar' %}نقلات مقترحة{% else %}Suggested moves{% endif %}/);
});

test('S11 a required row whose counts do not change says the trade alone', async t => {
  const even = { ...TRADE, after: { ...BEFORE }, change: { high_risk: 0, required: 0, flexible: 0, total: 0 }, goals: { high_risk: 2, t1: 9, t2_over: 13, total: 162 } };
  const h = await harness(t, { suggest: () => answer({ groups: { high_risk: { best: [], unlocked: [] }, required: { best: [even], unlocked: [even] }, flexible: { best: [], unlocked: [] } } }) });
  h.item.click();
  await ready(h);
  assert.deepEqual(h.groups()[1].rows, [['MATH201 S2Blocks publishing: Room double-booked', 'Tuesday 09:00–10:15 → Thursday 10:30–11:45 · Term 4',
    'Major-course requests 10 → 9 · Shared foundations over tolerance 12 → 13', 'Move…']]);
  assert.deepEqual(h.buttons()[0].getAttribute('aria-describedby').split(' ').map(id => h.d.getElementById(id).textContent),
    ['MATH201 S2Blocks publishing: Room double-booked', 'Tuesday 09:00–10:15 → Thursday 10:30–11:45 · Term 4', 'Major-course requests 10 → 9 · Shared foundations over tolerance 12 → 13']);
  assert.deepEqual(h.groups()[0].hint, ['No single move lowers this.']);
});

test('S12 a card the board does not draw is said; the keyboard comes back to the board when the menu button is off', async t => {
  const cardOf = (h, id) => h.d.querySelector(`.tw-card[data-placement-id="${id}"]`);
  // The locked meeting's card is not drawn (a filter of the board's own): said, never silently skipped.
  const h = await harness(t);
  h.item.click();
  await ready(h);
  cardOf(h, 11).remove();
  h.buttons()[1].click();
  await wait(() => h.notices.length > 0);
  assert.deepEqual(h.notices, [{ type: 'warning', text: 'This meeting is not drawn on the board now.' }]);
  assert.notEqual(h.w.TW.selectedPlacementId, 11);
  assert.equal(h.w.UXControls.dialog.isOpen(h.d.getElementById('twMoveDialog')), false);
  // A lane shown alone: its words say how to see it.
  const lane = await harness(t);
  lane.w.TW.laneFocus = 'AI';
  lane.item.click();
  await ready(lane);
  cardOf(lane, 11).remove();
  lane.buttons()[1].click();
  await wait(() => lane.notices.length > 0);
  assert.deepEqual(lane.notices, [{ type: 'warning', text: 'This meeting is not drawn while a lane is shown alone: choose “All lanes” to see it.' }]);
  // A write starts while the dialog is open: the Optimise menu's button is off at close, so the keyboard goes to the board's tab stop.
  const busy = await harness(t);
  busy.item.click();
  await ready(busy);
  const write = busy.w.twFetch('/ops/tw/placements/10/lock/', { method: 'POST' });
  assert.equal(busy.d.getElementById('twOptimiseMenu').disabled, true);
  busy.dialog.querySelector('.ux-dialog-foot [data-dialog-close]').click();
  assert.equal(busy.open(), false);
  assert.ok(busy.d.activeElement.classList.contains('tw-card'), busy.d.activeElement.outerHTML.slice(0, 80));
  busy.w.__releaseLock();
  await write;
});
