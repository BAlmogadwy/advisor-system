/* The split page's Fix queue (Issues tab) ranks moves for the visible clashes
 * with seconds of reads, one at a time. Meanwhile the panel can move on: to
 * Selection, to a newer queue, or past a write that drops the queue's cache.
 * The older refresh then writes nothing: no error, and no items, count or
 * cards. Its late answer still counts for a newer queue, unless it is from
 * before a write. Full split script and template, controlled HTTP responses,
 * no database. */
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const { JSDOM } = require('jsdom');
const root = path.join(__dirname, '../..');
const read = file => fs.readFileSync(path.join(root, file), 'utf8');
// A copy of the split script to load instead (the guards' mutation tests).
const source = process.env.TIMETABLE_SPLIT_FIX_QUEUE_SOURCE
  ? fs.readFileSync(process.env.TIMETABLE_SPLIT_FIX_QUEUE_SOURCE, 'utf8')
  : read('static/js/page-timetable-workspace-split.js');
const settle = async () => { for (let i = 0; i < 6; i++) await new Promise(resolve => setImmediate(resolve)); };
const wait = async condition => { for (let i = 0; i < 1000; i++) { if (condition()) return; await settle(); await new Promise(resolve => setTimeout(resolve, 5)); } assert.fail('Split UI did not settle'); };
// The page's objects are another realm's: compared as JSON.
const plain = value => JSON.parse(JSON.stringify(value));
const deferred = () => { let resolve; const promise = new Promise(done => { resolve = done; }); return { promise, resolve }; };

// The queue's read: what moving a meeting to each of its empty times does.
const FIX_READ = /^\/ops\/tw\/placements\/(\d+)\/student-outcome-candidates\/$/;
// The answer: on `day` `saved` students fewer in a clash (validated safe, and useful), on the others a clash.
const outcome = (asked, day, saved) => ({
  ok: true,
  student_outcome_available: true,
  candidates: asked.map(time => (time.day !== day ? { ...time, critical_count: 1 } : {
    ...time, critical_count: 0, warning_count: 0, current_student_affected_count: saved + 1, student_affected_count: 1, student_improvement: saved,
    student_outcome: { actual_clash_delta: -saved, unresolved_course_delta: 0, blocked_students_delta: 0, worsened_student_count: 0, improved_student_count: saved },
    student_outcome_tone: 'improves',
  })),
});
// The exact analysis of a class that is pressed: it has nothing against any other day.
const ANALYSIS = { ok: true, candidates: ['MON', 'TUE', 'WED', 'THU'].map(day => ({
  day, start_time: '09:00', end_time: '10:15', status: 'feasible', solver_status: 'optimal', metrics: { exact_repair: { enabled: true, existing_lost: 0 } },
})) };
const USUAL = { 10: ['MON', 2], 11: ['WED', 2] };
const USUAL_CARDS = ['Save 2 AI10 S1 MON 09:00-10:15', 'Save 2 AI11 S1 WED 09:00-10:15'];

/* `answer(id)`: the day and the number saved that the read for placement `id`
   answers, a promise of them, or undefined for the usual answer: AI10 to MON,
   AI11 to WED, two students saved each. */
async function harness(t, answer = () => undefined) {
  const html = read('core/templates/core/timetable_workspace_split.html')
    .replace(/<script[\s\S]*?<\/script>/g, '').replace(/{%[\s\S]*?%}/g, '').replace(/{{[\s\S]*?}}/g, '');
  const dom = new JSDOM(html, { runScripts: 'outside-only', url: 'http://split.test/', pretendToBeVisual: true });
  const w = dom.window, d = w.document, requests = [], errors = [], runs = [];
  const placement = id => ({ id, term_section_id: id + 100, course_code: `AI${id}`, course_key: `AI${id}::C${id}`, course_name: 'Course', section: 'S1', day: 'SUN', start_time: '09:00', end_time: '10:15', room: `R${id}`, is_locked: false, meetings: [] });
  const board = { id: 2, label: 'Board', nominal_term: 1, primary_count: 1, placement_count: 2 };
  // AI10 and AI11 meet at once: a same-board time clash, two meetings to move.
  const conflicts = () => ({ overlaps: [{ ids: [10, 11], sections: ['AI10 S1', 'AI11 S1'], severity: 'critical' }], instructor_clashes: [], room_clashes: [], cross_board: [] });
  const boardData = () => ({ board, placements: [placement(10), placement(11)], slot_config: [{ start: '09:00', end: '10:15' }], conflicts: conflicts() });
  w.addEventListener('error', event => errors.push(event.error));
  t.after(() => { w.close(); assert.deepEqual(errors, []); });
  Object.assign(w, { LANGUAGE_CODE: 'en', djCsrfToken: 'audit', INITIAL_SCENARIO: '', INITIAL_BOARD: '', DEFAULT_YEAR: '1448', DEFAULT_TERM: '1' });
  w.notify = Object.fromEntries(['success', 'warning', 'error', 'info'].map(kind => [kind, () => {}]));
  w.console.error = () => {};
  w.matchMedia = () => ({ matches: false });
  w.HTMLElement.prototype.scrollIntoView = () => {};
  w.fetch = async (url, options = {}) => {
    requests.push({ url, options });
    const fix = url.match(FIX_READ);
    let body;
    if (fix) body = outcome(JSON.parse(options.body).candidates, ...(await answer(Number(fix[1])) ?? USUAL[fix[1]]));
    else if (url === '/ops/tw/repair/analyse/') body = ANALYSIS;
    else if (url.startsWith('/ops/tw/scenarios/?')) body = { scenarios: [] };
    else if (url === '/ops/tw/boards/2/') body = boardData();
    else if (url.startsWith('/ops/tw/boards/?')) body = { boards: [board] };
    else if (url.endsWith('/conflicts/')) body = conflicts();
    else if (url.includes('/plan-lens/')) body = { plan_lens: { plans: [], courses: {}, sections: {} } };
    else body = { ok: true, candidates: [], instructors: [], summary: {} };
    return { ok: true, status: 200, headers: { get: () => null }, json: async () => body };
  };
  // base.html loads shared-utils.js (esc, safeHtml, pluralAr) on every page, first.
  w.eval(read('static/js/shared-utils.js'));
  w.eval(read('static/js/timetable-meeting-policy.js'));
  w.eval(read('static/js/timetable-slot-config.js'));
  w.eval(read('static/js/timetable-section-teacher.js'));
  w.eval(read('static/js/timetable-programme-mark.js'));
  w.eval(read('static/js/timetable-said.js'));
  w.eval(source + '\n;globalThis.__splitAudit = { S, RP };');
  await settle();
  // Each refresh's own promise, settled: null, or the error it threw (the
  // browser's "Uncaught (in promise)"). The Issues tab calls the page's global.
  const refresh = w.refreshFixQueue;
  w.refreshFixQueue = boards => {
    const run = refresh(boards);
    runs.push(run.then(() => null, error => error));
    return run;
  };
  const { S: state, RP: panel } = w.__splitAudit;
  state.scenarioId = 1; state.scenarioMeta = { id: 1, status: 'draft' }; state.boards = [board];
  state.cols = 1; state.rows = 1;
  state.panes[0].boardId = 2; state.panes[0].boardData = boardData();
  w.renderPane(0);
  await settle();
  const fixReads = () => requests.flatMap(({ url }) => url.match(FIX_READ)?.slice(1).map(Number) ?? []);
  const queue = () => d.getElementById('twsFixQueueBody');
  const count = () => d.getElementById('twsFixQueueCount')?.textContent;
  const cards = (box = queue()) => [...box.querySelectorAll('.tws-fix-card .tws-fix-main')].map(main => main.textContent.trim().replace(/\s+/g, ' '));
  const saved = () => plain(panel.fixQueue.items.map(item => [item.placementId, item.candidate.day, item.candidate.student_improvement]));
  const settled = () => Promise.all(runs);
  return { w, d, state, panel, fixReads, queue, count, cards, saved, settled };
}

test('FQ1 a refresh left to finish fills the count and the cards', async t => {
  const h = await harness(t);
  h.w.toggleRpanel(true);
  assert.equal(h.panel.tab, 'issues');
  assert.equal(h.count(), '...');
  assert.equal(h.queue().textContent.trim(), 'Calculating best moves...');
  await wait(() => h.count() === '2');
  assert.deepEqual(h.cards(), USUAL_CARDS);
  assert.deepEqual(h.saved(), [[10, 'MON', 2], [11, 'WED', 2]]);
  assert.deepEqual(h.fixReads(), [10, 11]);
  assert.deepEqual(await h.settled(), [null]);
});

// The reported race (2026-12-07): select a section before the queue is done.
test('FQ2 selecting a clashing meeting while a read is out: its late answer draws nothing, and is kept for the queue', async t => {
  const late = deferred();
  const h = await harness(t, id => (id === 10 ? late.promise : undefined));
  h.w.toggleRpanel(true);
  await wait(() => h.fixReads().length);
  assert.deepEqual(h.fixReads(), [10]);
  const queue = h.queue();
  const cell = h.d.querySelector('.tws-pane[data-idx="0"] .lect-grid .cell[data-day="SUN"][data-start="09:00"]');
  assert.ok(cell.classList.contains('clash'), 'the clashing meeting opens its evidence');
  cell.dispatchEvent(new h.w.MouseEvent('click', { bubbles: true, detail: 1 }));
  assert.equal(h.panel.tab, 'selection');
  assert.equal(h.state.selectedPlacementId, 10);
  assert.equal(queue.isConnected, false);
  assert.equal(h.count(), undefined);

  late.resolve(['MON', 9]);
  assert.deepEqual(await h.settled(), [null]);
  // The refresh stopped at its answer: no read after it, and no items, count
  // or cards from it.
  assert.deepEqual(h.fixReads(), [10]);
  assert.deepEqual(h.saved(), []);
  assert.equal(h.count(), undefined);
  assert.equal(queue.textContent.trim(), 'Calculating best moves...');
  assert.equal(h.d.querySelector('#twsRpanelBody .tws-fix-card'), null);
  assert.equal(h.panel.tab, 'selection');

  // Nothing has changed since: opened again, the queue asks for the other meeting only.
  h.w.setRpanelTab('issues');
  await wait(() => h.count() === '2');
  assert.deepEqual(h.saved(), [[10, 'MON', 9], [11, 'WED', 2]]);
  assert.deepEqual(h.fixReads(), [10, 11]);
});

// A write (here the boards summary every write refreshes) drops the queue's
// cache and items. The closed panel is not drawn again, so the older refresh's
// queue is still on the page: only the token tells it that it is stale.
test("FQ3 a write while the panel is closed: the older refresh's late answer is not kept", async t => {
  const late = deferred();
  let asked = 0;
  // The queue's last read, from before the write.
  const h = await harness(t, id => (id === 11 && asked++ === 0 ? late.promise : undefined));
  h.w.toggleRpanel(true);
  await wait(() => h.fixReads().length === 2);
  const queue = h.queue();
  h.w.toggleRpanel(false);
  assert.equal(await h.w.refreshBoardsSummary(), true);
  assert.equal(queue.isConnected, true);
  assert.deepEqual(plain(h.panel.fixQueue.cache), {});

  // Its answer from before the write: AI11 to THU, nine students saved.
  late.resolve(['THU', 9]);
  assert.deepEqual(await h.settled(), [null]);
  assert.deepEqual(h.fixReads(), [10, 11]);
  assert.deepEqual(plain(h.panel.fixQueue.cache), {});
  assert.deepEqual(h.saved(), []);
  assert.equal(h.count(), '...');
  assert.equal(queue.textContent.trim(), 'Calculating best moves...');

  // Opened again, the queue reads afresh.
  h.w.toggleRpanel(true);
  await wait(() => h.count() === '2');
  assert.deepEqual(h.cards(), USUAL_CARDS);
  assert.deepEqual(h.saved(), [[10, 'MON', 2], [11, 'WED', 2]]);
  assert.deepEqual(h.fixReads().slice(2), [10, 11]);
  assert.deepEqual(await h.settled(), [null, null]);
});

test('FQ4 back on Issues before the late answer: the newer queue waits for the same read, and is drawn once', async t => {
  const late = deferred();
  const h = await harness(t, id => (id === 11 ? late.promise : undefined));
  h.w.toggleRpanel(true);
  await wait(() => h.fixReads().length === 2);
  // The panel moves to Selection (as selecting a clashing meeting does), then back.
  h.state.selectedPlacementId = 10; h.state.selectedPaneIdx = 0;
  h.w.openSelectionInspector();
  assert.equal(h.panel.tab, 'selection');
  h.w.setRpanelTab('issues');
  await settle();
  assert.equal(h.count(), '...');
  const queue = h.queue();
  let drawn = 0;
  const watch = new h.w.MutationObserver(() => { drawn += 1; });
  watch.observe(queue, { childList: true });

  late.resolve(['WED', 9]);
  assert.deepEqual(await h.settled(), [null, null]);
  await settle();
  assert.deepEqual(h.fixReads(), [10, 11]);
  assert.equal(h.count(), '2');
  assert.equal(drawn, 1);
  // The cards' Preview and Apply pick their move from these items by index.
  assert.deepEqual(h.saved(), [[11, 'WED', 9], [10, 'MON', 2]]);
  assert.deepEqual(h.cards(), ['Save 9 AI11 S1 WED 09:00-10:15', USUAL_CARDS[0]]);
});
