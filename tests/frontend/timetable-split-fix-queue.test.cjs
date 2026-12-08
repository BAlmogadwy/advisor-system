/* The split page's Fix queue (Issues tab) ranks moves for the visible clashes
 * with seconds of reads, one at a time. Meanwhile the panel can move on: to
 * Selection, to a newer queue, or past a write that drops the queue's cache.
 * The older refresh's late answers then write nothing: no error, and no cache
 * entry, items, count or cards. Full split script and template, controlled
 * HTTP responses, no database. */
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

// The queue's two reads: a meeting's slot candidates, then one move's outcome.
const FIX_READ = /^\/ops\/tw\/placements\/(\d+)\/(slot-candidates|student-outcome-candidates)\/$/;
// A move that clears a real student clash: validated safe, and useful.
const SAFE = { actual_clash_delta: -1, unresolved_course_delta: 0, blocked_students_delta: 0, worsened_student_count: 0, improved_student_count: 1 };
const move = day => ({ kind: 'lect', day, start: '09:00', end: '10:15' });
// The slot candidates of a meeting: one empty slot, `day` at 09:00.
const slots = day => ({ ok: true, candidates: [{ ...move(day), critical_count: 0, warning_count: 0, student_affected_count: 0, student_outcome: SAFE, student_outcome_tone: 'improves' }] });
// The outcome of the move asked about: `saved` students fewer in a clash.
const outcome = (asked, saved) => ({
  ok: true,
  student_outcome_available: true,
  candidates: [{
    ...asked, critical_count: 0, warning_count: 0, current_student_affected_count: saved + 1, student_affected_count: 1,
    student_improvement: saved, student_outcome: { ...SAFE, actual_clash_delta: -saved, improved_student_count: saved }, student_outcome_tone: 'improves',
  }],
});
const USUAL_SLOT = { 10: 'MON', 11: 'WED' };
const USUAL_CARDS = ['Save 2 AI10 S1 MON 09:00-10:15', 'Save 2 AI11 S1 WED 09:00-10:15'];

/* `answer(kind, id)`: the body of a queue read (`slots` or `outcome`, for
   placement `id`), a promise of one, or undefined for the usual answer: AI10
   to MON, AI11 to WED, two students saved each. */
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
    if (fix) {
      const id = Number(fix[1]);
      const kind = fix[2] === 'slot-candidates' ? 'slots' : 'outcome';
      body = await answer(kind, id);
      if (body === undefined) body = kind === 'slots' ? slots(USUAL_SLOT[id]) : outcome(JSON.parse(options.body).candidates[0], 2);
    }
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
  const fixReads = () => requests.filter(request => FIX_READ.test(request.url)).map(request => {
    const [, id, kind] = request.url.match(FIX_READ);
    return `${kind === 'slot-candidates' ? 'slots' : 'outcome'} ${id}`;
  });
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
  assert.deepEqual(h.fixReads(), ['slots 10', 'slots 11', 'outcome 10', 'outcome 11']);
  assert.deepEqual(await h.settled(), [null]);
});

// The reported race (2026-12-07): select a section before the queue is done.
for (const [held, words] of [['slots', 'a slot-candidates read'], ['outcome', 'an outcome read']]) {
  test(`FQ2 selecting a clashing meeting while ${words} is out: its late answer writes nothing`, async t => {
    const late = deferred();
    const h = await harness(t, (kind, id) => (kind === held && id === 10 ? late.promise : undefined));
    h.w.toggleRpanel(true);
    await wait(() => h.fixReads().includes(`${held} 10`));
    const reads = h.fixReads();
    assert.deepEqual(reads, held === 'slots' ? ['slots 10'] : ['slots 10', 'slots 11', 'outcome 10']);
    const cache = Object.keys(h.panel.fixQueue.cache);
    const queue = h.queue();
    const cell = h.d.querySelector('.tws-pane[data-idx="0"] .lect-grid .cell[data-day="SUN"][data-start="09:00"]');
    assert.ok(cell.classList.contains('clash'), 'the clashing meeting opens its evidence');
    cell.dispatchEvent(new h.w.MouseEvent('click', { bubbles: true, detail: 1 }));
    assert.equal(h.panel.tab, 'selection');
    assert.equal(h.state.selectedPlacementId, 10);
    assert.equal(queue.isConnected, false);
    assert.equal(h.count(), undefined);

    late.resolve(held === 'slots' ? slots('MON') : outcome(move('MON'), 2));
    assert.deepEqual(await h.settled(), [null]);
    // The refresh stopped at its answer: no read after it, and no cache entry,
    // items, count or cards from it.
    assert.deepEqual(h.fixReads(), reads);
    assert.deepEqual(Object.keys(h.panel.fixQueue.cache), cache);
    assert.deepEqual(h.saved(), []);
    assert.equal(h.count(), undefined);
    assert.equal(queue.textContent.trim(), 'Calculating best moves...');
    assert.equal(h.d.querySelector('#twsRpanelBody .tws-fix-card'), null);
    assert.equal(h.panel.tab, 'selection');
  });
}

// A write (here the boards summary every write refreshes) drops the queue's
// cache and items. The closed panel is not drawn again, so the older refresh's
// queue is still on the page: only the token tells it that it is stale.
for (const [held, words] of [['slots', 'slot-candidates'], ['outcome', 'outcome']]) {
  test(`FQ3 a write while the panel is closed: the older refresh's late ${words} answer is not kept`, async t => {
    const late = deferred();
    let asked = 0;
    // The queue's last read of that kind, from before the write.
    const h = await harness(t, (kind, id) => (kind === held && id === 11 && asked++ === 0 ? late.promise : undefined));
    h.w.toggleRpanel(true);
    await wait(() => h.fixReads().includes(`${held} 11`));
    const queue = h.queue();
    h.w.toggleRpanel(false);
    assert.equal(await h.w.refreshBoardsSummary(), true);
    assert.equal(queue.isConnected, true);
    assert.deepEqual(plain(h.panel.fixQueue.cache), {});
    const reads = h.fixReads();

    // Its answer from before the write: AI11 to THU, or nine students saved.
    late.resolve(held === 'slots' ? slots('THU') : outcome(move('WED'), 9));
    assert.deepEqual(await h.settled(), [null]);
    assert.deepEqual(h.fixReads(), reads);
    assert.deepEqual(plain(h.panel.fixQueue.cache), {});
    assert.deepEqual(h.saved(), []);
    assert.equal(h.count(), '...');
    assert.equal(queue.textContent.trim(), 'Calculating best moves...');

    // Opened again, the queue reads afresh.
    h.w.toggleRpanel(true);
    await wait(() => h.count() === '2');
    assert.deepEqual(h.cards(), USUAL_CARDS);
    assert.deepEqual(h.saved(), [[10, 'MON', 2], [11, 'WED', 2]]);
    assert.deepEqual(h.fixReads().slice(reads.length), ['slots 10', 'slots 11', 'outcome 10', 'outcome 11']);
    assert.deepEqual(await h.settled(), [null, null]);
  });
}

test('FQ4 back on Issues before the late answer: the newer queue keeps its own count, cards and items', async t => {
  const late = deferred();
  let asked = 0;
  const h = await harness(t, (kind, id) => (kind === 'outcome' && id === 11 && asked++ === 0 ? late.promise : undefined));
  h.w.toggleRpanel(true);
  await wait(() => h.fixReads().includes('outcome 11'));
  // The panel moves to Selection (as selecting a clashing meeting does), then back.
  h.state.selectedPlacementId = 10; h.state.selectedPaneIdx = 0;
  h.w.openSelectionInspector();
  assert.equal(h.panel.tab, 'selection');
  h.w.setRpanelTab('issues');
  await wait(() => h.count() === '2');
  assert.deepEqual(h.cards(), USUAL_CARDS);
  assert.deepEqual(h.saved(), [[10, 'MON', 2], [11, 'WED', 2]]);
  const reads = h.fixReads();

  // The older refresh's last answer: nine students saved by moving AI11.
  late.resolve(outcome(move('WED'), 9));
  assert.deepEqual(await h.settled(), [null, null]);
  assert.deepEqual(h.fixReads(), reads);
  assert.equal(h.count(), '2');
  assert.deepEqual(h.cards(), USUAL_CARDS);
  // The cards' Preview and Apply pick their move from these items by index.
  assert.deepEqual(h.saved(), [[10, 'MON', 2], [11, 'WED', 2]]);
});
