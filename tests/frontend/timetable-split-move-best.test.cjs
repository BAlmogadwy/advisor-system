/* The split page's Move preview: the best seating before and after the
 * previewed move (?best=1 on the student-outcome read, for that one move).
 * Full split script and template, controlled HTTP responses, no database. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const { JSDOM } = require('jsdom');
const root = path.join(__dirname, '../..');
const read = file => fs.readFileSync(path.join(root, file), 'utf8');
const source = process.env.TIMETABLE_SPLIT_MOVE_BEST_SOURCE
  ? fs.readFileSync(process.env.TIMETABLE_SPLIT_MOVE_BEST_SOURCE, 'utf8')
  : read('static/js/page-timetable-workspace-split.js');
const settle = async () => { for (let i = 0; i < 6; i++) await new Promise(resolve => setImmediate(resolve)); };
// Polls on a timer as well: a burst of previews waits out the page's debounce (280 ms).
const wait = async condition => { for (let i = 0; i < 1000; i++) { if (condition()) return; await settle(); await new Promise(resolve => setTimeout(resolve, 5)); } assert.fail('Split UI did not settle'); };
// The page's objects are another realm's: compared as JSON.
const plain = value => JSON.parse(JSON.stringify(value));
const deferred = () => { let resolve; const promise = new Promise(done => { resolve = done; }); return { promise, resolve }; };

const TIERED = { assessed: true, layout: 'tiered', high_risk: 0, required: 24, flexible: 3, total: 27 };
const UNKNOWN = { assessed: false, layout: null, high_risk: null, required: null, flexible: null, total: null };
const ORDER = ' (at-risk first, then required, then flexible)';
const TIP = order => `The best seating of the students into these sections and times, proven by an exact count${order}: what it leaves unseated now, then after this move.`;
const AR_ORDER = ' (المعرضون للخطر أولاً، ثم الأساسية، ثم المرنة)';
const AR_TIP = order => `أفضل توزيع للطلاب على هذه الشعب والأوقات، مُثبت بحساب دقيق${order}: ما يتركه بلا مقعد الآن، ثم بعد هذا النقل.`;

/* `best(move)`: the `best` of the move's outcome, a promise of it, or
   undefined for an outcome without one; `{ httpError }` fails the read;
   `{ busy }` answers 503 SERVER_BUSY (Retry-After 1 s); `{ otherRow, best }`
   adds another move's row first; `{ noRow }` leaves out the asked move's row;
   `{ noCandidates }` the whole list. */
async function harness(t, best = () => ({ before: TIERED, after: TIERED }), { arabic = false, bundle = false } = {}) {
  const html = read('core/templates/core/timetable_workspace_split.html')
    .replace(/<script[\s\S]*?<\/script>/g, '').replace(/{%[\s\S]*?%}/g, '').replace(/{{[\s\S]*?}}/g, '');
  const dom = new JSDOM(html, { runScripts: 'outside-only', url: 'http://split.test/', pretendToBeVisual: true });
  const w = dom.window, d = w.document, requests = [], errors = [];
  const placement = (id, day) => ({ id, term_section_id: id + 100, course_code: `AI${id}`, course_key: `AI${id}::C${id}`, course_name: 'Course', section: 'S1', day, start_time: '09:00', end_time: '10:15', room: 'R1', is_locked: false, meetings: [] });
  const board = { id: 2, label: 'Board', nominal_term: 1, primary_count: 1, placement_count: 2 };
  // `bundle`: AI10 S2 too, one slot later on THU, so a move of AI10 S1 takes it along.
  const sibling = { ...placement(12, 'THU'), course_code: 'AI10', course_key: 'AI10::C10', section: 'S2', start_time: '10:30', end_time: '11:45' };
  const boardData = () => ({ board, placements: [placement(10, 'SUN'), placement(11, 'TUE'), ...(bundle ? [sibling] : [])],
    slot_config: [{ start: '09:00', end: '10:15' }, ...(bundle ? [{ start: '10:30', end: '11:45' }] : [])] });
  w.addEventListener('error', event => errors.push(event.error));
  t.after(() => { w.close(); assert.deepEqual(errors, []); });
  Object.assign(w, { LANGUAGE_CODE: arabic ? 'ar' : 'en', djCsrfToken: 'audit', INITIAL_SCENARIO: '', INITIAL_BOARD: '', DEFAULT_YEAR: '1448', DEFAULT_TERM: '1' });
  w.notify = Object.fromEntries(['success', 'warning', 'error'].map(kind => [kind, () => {}]));
  w.console.error = () => {};
  w.matchMedia = () => ({ matches: false });
  w.HTMLElement.prototype.scrollIntoView = () => {};
  w.fetch = async (url, options = {}) => {
    requests.push({ url, options });
    let body;
    if (url.includes('/student-outcome-candidates/')) {
      const move = JSON.parse(options.body).candidates[0];
      // As the server: the best seating only for ?best=1.
      const answer = url.endsWith('?best=1') ? await best(move, url) : undefined;
      if (answer?.busy) return { ok: false, status: 503, headers: { get: name => (name === 'Retry-After' ? '1' : null) }, json: async () => ({ ok: false, code: 'SERVER_BUSY' }) };
      const own = { ...move, student_outcome: { before: {}, after: {}, ...(answer ? { best: answer.otherRow ? answer.best : answer } : {}) }, student_outcome_tone: 'stable' };
      body = answer?.httpError ? answer : {
        ok: true,
        student_outcome_available: true,
        ...(answer?.noCandidates ? {} : { candidates: [...(answer?.otherRow ? [answer.otherRow] : []), ...(answer?.noRow ? [] : [own])] }),
      };
    }
    else if (url.startsWith('/ops/tw/scenarios/?')) body = { scenarios: [] };
    else if (url === '/ops/tw/boards/2/') body = boardData();
    else if (url.startsWith('/ops/tw/boards/?')) body = { boards: [board] };
    else if (url.endsWith('/conflicts/')) body = { overlaps: [], instructor_clashes: [], room_clashes: [] };
    else if (url.includes('/plan-lens/')) body = { plan_lens: { plans: [], courses: {}, sections: {} } };
    else body = { ok: true, candidates: [], instructors: [], summary: {} };
    return { ok: !body.httpError, status: body.httpError || 200, headers: { get: () => null }, json: async () => body };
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
  const { S: state, RP: panel } = w.__splitAudit;
  state.scenarioId = 1; state.scenarioMeta = { id: 1, status: 'draft' }; state.boards = [board];
  state.cols = 2; state.rows = 1;
  for (const pane of state.panes.slice(0, 2)) { pane.boardId = 2; pane.boardData = boardData(); }
  state.selectedPlacementId = 10; state.selectedPaneIdx = 0;
  panel.open = true; panel.tab = 'selection';
  w.renderPane(0); w.renderPane(1); w.renderRpanel();
  await settle();
  const click = node => node.dispatchEvent(new w.MouseEvent('click', { bubbles: true, detail: 1 }));
  const cell = day => d.querySelector(`.tws-pane[data-idx="0"] .lect-grid .cell[data-day="${day}"][data-start="09:00"]`);
  // Select meeting 10 (its slot assist reads the exact repair), then preview a move.
  const select = async () => { w.beginSlotAssist(0, 10, { sticky: true }); await settle(); await settle(); };
  const preview = async day => { click(cell(day)); await settle(); };
  const line = () => d.querySelector('.tws-sel-action .tws-move-best');
  const bestReads = () => requests.filter(request => request.url.includes('/student-outcome-candidates/'));
  return { w, d, state, panel, requests, select, preview, cell, line, bestReads, click };
}

test('MB1 a previewed move reads its best seating once, counting first, then each count now -> after', async t => {
  const answer = deferred();
  const h = await harness(t, () => answer.promise);
  await h.select();
  assert.equal(h.bestReads().length, 0, 'selecting reads no best seating');
  await h.preview('MON');
  assert.equal(h.state.slotAssist.pendingMove.day, 'MON');
  assert.equal(h.line().textContent, 'Best seating: counting…');
  const [read] = h.bestReads();
  assert.equal(read.url, '/ops/tw/placements/10/student-outcome-candidates/?best=1');
  assert.equal(read.options.method, 'POST');
  const located = h.w.findPlacement(10);
  const candidate = h.state.slotAssist.candidates.get(h.w.slotAssistKey('lect', 'MON', '09:00'));
  // The move applying it would make: the same payload as the outcome read's.
  assert.deepEqual(JSON.parse(read.options.body), { candidates: [plain(h.w.moveOutcomeCandidatePayload(candidate, located.placement))] });
  assert.deepEqual(JSON.parse(read.options.body).candidates[0], { kind: 'lect', day: 'MON', start: '09:00', end: '10:15' });
  const candidatesBefore = JSON.stringify([...h.state.slotAssist.candidates]);
  answer.resolve({ before: TIERED, after: { ...TIERED, required: 20, total: 23 } });
  await wait(() => h.line()?.textContent !== 'Best seating: counting…');
  assert.equal(h.line().textContent, 'Unseated in the best seating: required 24 → 20 · flexible 3 → 3');
  assert.equal(h.line().title, TIP(ORDER));
  assert.equal(h.bestReads().length, 1);
  // Shown only: the candidates (their tones, order and badges) are as they were.
  assert.equal(JSON.stringify([...h.state.slotAssist.candidates]), candidatesBefore);
  assert.match(h.d.querySelector('.tws-sel-action').textContent.trim(), /3 → 3Click the same highlighted slot again to apply\.$/);
});

test('MB2 the rows above 0 in either seating: a count the move raises, at-risk, and none at all', async t => {
  const cases = [
    [{ before: { ...TIERED, high_risk: 2 }, after: { ...TIERED, high_risk: 0, flexible: 5 } }, 'Unseated in the best seating: at-risk 2 → 0 · required 24 → 24 · flexible 3 → 5'],
    [{ before: { ...TIERED, required: 0, flexible: 0, total: 0 }, after: { ...TIERED, required: 1, flexible: 0, total: 1 } }, 'Unseated in the best seating: required 0 → 1'],
    [{ before: { ...TIERED, required: 0, flexible: 0, total: 0 }, after: { ...TIERED, required: 0, flexible: 0, total: 0 } }, 'Best seating: every request seated, now and after this move'],
    [{ before: { ...TIERED, required: 1200, total: 1203 }, after: { ...TIERED, required: 1199, total: 1202 } }, 'Unseated in the best seating: required 1,200 → 1,199 · flexible 3 → 3'],
  ];
  for (const [best, text] of cases) {
    const h = await harness(t, () => best);
    await h.select();
    await h.preview('WED');
    await wait(() => h.line()?.textContent !== 'Best seating: counting…');
    assert.equal(h.line().textContent, text);
    assert.equal(h.line().title, TIP(ORDER));
  }
});

test('MB3 under the legacy objective, the one total and no order', async t => {
  const legacy = { assessed: true, layout: 'legacy', total: 27 };
  for (const [after, text] of [[0, 'Unseated in the best seating: 27 → 0'], [27, 'Unseated in the best seating: 27 → 27']]) {
    const h = await harness(t, () => ({ before: legacy, after: { ...legacy, total: after } }));
    await h.select();
    await h.preview('THU');
    await wait(() => h.line()?.textContent !== 'Best seating: counting…');
    assert.equal(h.line().textContent, text);
    assert.equal(h.line().title, TIP(''));
  }
  const h = await harness(t, () => ({ before: { ...legacy, total: 0 }, after: { ...legacy, total: 0 } }));
  await h.select();
  await h.preview('THU');
  await wait(() => h.line()?.textContent !== 'Best seating: counting…');
  assert.equal(h.line().textContent, 'Best seating: every request seated, now and after this move');
});

test('MB4 an unknown best seating says why: the count after the move first, then the one now', async t => {
  const cases = [
    [{ before: TIERED, after: { ...UNKNOWN, reason: 'out_of_time' } }, 'not proven in the time allowed'],
    [{ before: { ...UNKNOWN, reason: 'too_large' }, after: { ...UNKNOWN, reason: 'out_of_time' } }, 'not proven in the time allowed'],
    [{ before: { ...UNKNOWN, reason: 'too_large' }, after: TIERED }, 'too many ways to seat the students to check'],
    [{ before: TIERED, after: { ...UNKNOWN, reason: 'assessment_failed' } }, 'the exact count failed'],
    [{ before: TIERED, after: { ...UNKNOWN, reason: 'not_proven' } }, 'not proven'],
  ];
  for (const [best, why] of cases) {
    const h = await harness(t, () => best);
    await h.select();
    await h.preview('MON');
    await wait(() => h.line()?.textContent !== 'Best seating: counting…');
    assert.equal(h.line().textContent, `Best seating: unknown (${why})`);
    assert.equal(h.line().title, '');
  }
});

test('MB5 no answer, or one without the best, takes the line away', async t => {
  for (const best of [() => ({ httpError: 500 }), () => undefined]) {
    const h = await harness(t, best);
    await h.select();
    await h.preview('MON');
    await wait(() => !h.line());
    assert.equal(h.bestReads().length, 1);
    assert.match(h.d.querySelector('.tws-sel-action').textContent.trim(), /^Move preview: MON 09:00-10:15 · .*Click the same highlighted slot again to apply\.$/);
  }
});

test('MB6 an answer for a move no longer previewed is dropped', async t => {
  const answers = { MON: deferred(), WED: deferred() };
  const h = await harness(t, move => answers[move.day].promise);
  await h.select();
  await h.preview('MON');
  await h.preview('WED');
  assert.equal(h.state.slotAssist.pendingMove.day, 'WED');
  // The newer read aborts the older (one kind): the page stops waiting for it.
  assert.equal(h.bestReads()[0].options.signal.aborted, true);
  answers.WED.resolve({ before: TIERED, after: { ...TIERED, required: 10, total: 13 } });
  await wait(() => h.line()?.textContent !== 'Best seating: counting…');
  assert.equal(h.line().textContent, 'Unseated in the best seating: required 24 → 10 · flexible 3 → 3');
  // The first read is superseded (aborted) by the second; its answer, if it came, is not this move's.
  answers.MON.resolve({ before: TIERED, after: { ...TIERED, required: 1, total: 4 } });
  await settle(); await settle();
  assert.equal(h.line().textContent, 'Unseated in the best seating: required 24 → 10 · flexible 3 → 3');
  assert.equal(h.state.slotAssist.pendingMove.best.after.required, 10);

  // Ending the selection drops the answer too.
  const late = deferred();
  const h2 = await harness(t, () => late.promise);
  await h2.select();
  await h2.preview('MON');
  const pending = h2.state.slotAssist.pendingMove;
  h2.w.clearSlotAssist();
  assert.equal(h2.bestReads()[0].options.signal.aborted, true);
  late.resolve({ before: TIERED, after: TIERED });
  await settle(); await settle();
  assert.equal(h2.state.slotAssist.pendingMove, null);
  assert.deepEqual(plain(pending.best), { state: 'loading' });
});

test('MB7 Arabic: every state in Arabic, the arrow pointing from now to after', async t => {
  const cases = [
    [{ before: TIERED, after: { ...TIERED, required: 20, total: 23 } }, 'بلا مقعد في أفضل توزيع: الأساسية 24 ← 20 · المرنة 3 ← 3', AR_TIP(AR_ORDER)],
    [{ before: { ...TIERED, high_risk: 1 }, after: TIERED }, 'بلا مقعد في أفضل توزيع: المعرضون للخطر 1 ← 0 · الأساسية 24 ← 24 · المرنة 3 ← 3', AR_TIP(AR_ORDER)],
    [{ before: { assessed: true, layout: 'legacy', total: 27 }, after: { assessed: true, layout: 'legacy', total: 0 } }, 'بلا مقعد في أفضل توزيع: 27 ← 0', AR_TIP('')],
    [{ before: { ...TIERED, required: 0, flexible: 0, total: 0 }, after: { ...TIERED, required: 0, flexible: 0, total: 0 } }, 'أفضل توزيع: كل الطلبات لها مقاعد، الآن وبعد هذا النقل', AR_TIP(AR_ORDER)],
    [{ before: TIERED, after: { ...UNKNOWN, reason: 'out_of_time' } }, 'أفضل توزيع: غير معروف (لم يُثبت في الوقت المتاح)', ''],
    [{ before: { ...UNKNOWN, reason: 'too_large' }, after: TIERED }, 'أفضل توزيع: غير معروف (طرق التوزيع أكثر من أن تُفحص)', ''],
    [{ before: TIERED, after: { ...UNKNOWN, reason: 'assessment_failed' } }, 'أفضل توزيع: غير معروف (تعذّر الحساب الدقيق)', ''],
    [{ before: TIERED, after: { ...UNKNOWN, reason: 'not_proven' } }, 'أفضل توزيع: غير معروف (لم يُثبت)', ''],
  ];
  for (const [best, text, title] of cases) {
    const answer = deferred();
    const h = await harness(t, () => answer.promise, { arabic: true });
    await h.select();
    await h.preview('MON');
    assert.equal(h.line().textContent, 'أفضل توزيع: جارٍ الحساب…');
    answer.resolve(best);
    await wait(() => h.line()?.textContent !== 'أفضل توزيع: جارٍ الحساب…');
    assert.equal(h.line().textContent, text);
    assert.equal(h.line().title, title);
  }
});

test('MB8 the guided fix preview reads its best seating too, and the drag never asks', async t => {
  const h = await harness(t, () => ({ before: TIERED, after: { ...TIERED, flexible: 0, total: 24 } }));
  const located = h.w.findPlacement(10);
  await h.select();
  h.w.paintGuidedResolverTarget({ mode: 'time', placementId: 10, candidate: { kind: 'lect', day: 'WED', start: '09:00', end: '10:15' } });
  await settle();
  assert.equal(h.state.slotAssist.pendingMove.day, 'WED');
  const [read] = h.bestReads();
  assert.equal(read.url, '/ops/tw/placements/10/student-outcome-candidates/?best=1');
  assert.deepEqual(JSON.parse(read.options.body).candidates, [plain(h.w.moveOutcomeCandidatePayload({ kind: 'lect', day: 'WED', start: '09:00', end: '10:15' }, located.placement))]);
  h.w.renderRpanel();
  await wait(() => h.line()?.textContent === 'Unseated in the best seating: required 24 → 24 · flexible 3 → 0');

  // A drag's slot assist reads every candidate's outcome, never the best seating.
  const drag = await harness(t);
  drag.w.beginSlotAssist(0, 10);
  await wait(() => drag.bestReads().length === 1);
  await settle();
  assert.equal(drag.bestReads().length, 1);
  assert.equal(drag.bestReads()[0].url, '/ops/tw/placements/10/student-outcome-candidates/');
  assert.equal(drag.line(), null);
  // Nor does any other read on the page: the Move preview's is the one that asks.
  assert.equal(source.split('student-outcome-candidates/?best=1').length - 1, 1);
});

test('MB9 a bundled move counts with its other meeting, as applying it moves both', async t => {
  const h = await harness(t, () => ({ before: TIERED, after: TIERED }), { bundle: true });
  await h.select();
  await h.preview('MON');
  const candidate = h.state.slotAssist.candidates.get(h.w.slotAssistKey('lect', 'MON', '09:00'));
  assert.equal(h.w.canBundleCandidate(candidate), true);
  const [read] = h.bestReads();
  assert.deepEqual(JSON.parse(read.options.body).candidates, [{
    kind: 'lect', day: 'MON', start: '09:00', end: '10:15',
    pair: { placement_id: 12, day: 'MON', start: '10:30', end: '11:45' },
  }]);
  await wait(() => h.line()?.textContent === 'Unseated in the best seating: required 24 → 24 · flexible 3 → 3');
});

test('MB10 the line is for the move asked about, whatever other rows the answer holds', async t => {
  const other = { kind: 'lect', day: 'WED', start: '09:00', end: '10:15', student_outcome: { best: { before: TIERED, after: { ...TIERED, required: 1, total: 4 } } } };
  const h = await harness(t, () => ({ otherRow: other, best: { before: TIERED, after: { ...TIERED, required: 7, total: 10 } } }));
  await h.select();
  await h.preview('MON');
  await wait(() => h.line()?.textContent !== 'Best seating: counting…');
  assert.equal(h.line().textContent, 'Unseated in the best seating: required 24 → 7 · flexible 3 → 3');
});

test('MB11 a busy server: the line keeps counting while the read waits to ask again, then shows the answer or goes', async t => {
  const second = [
    [{ before: TIERED, after: { ...TIERED, required: 5, total: 8 } }, 'Unseated in the best seating: required 24 → 5 · flexible 3 → 3'],
    [{ httpError: 500 }, null],
  ];
  for (const [answer, text] of second) {
    const asked = [];
    const h = await harness(t, () => { asked.push(Date.now()); return asked.length === 1 ? { busy: true } : answer; });
    await h.select();
    await h.preview('MON');
    await wait(() => asked.length === 1);
    await settle(); await settle();
    assert.equal(h.line().textContent, 'Best seating: counting…');
    if (text) await wait(() => h.line()?.textContent === text);
    else await wait(() => !h.line());
    // The same read, asked again once Retry-After (1 s) has passed.
    assert.equal(asked.length, 2);
    assert.ok(asked[1] - asked[0] >= 900, `asked again after ${asked[1] - asked[0]} ms`);
    assert.deepEqual(h.bestReads().map(read => read.options.body), Array(2).fill(h.bestReads()[0].options.body));
  }
});

test('MB12 an answer with no row for the move asked takes the line away', async t => {
  const other = { kind: 'lect', day: 'WED', start: '09:00', end: '10:15', student_outcome: { best: { before: TIERED, after: TIERED } } };
  for (const answer of [{ otherRow: other, noRow: true }, { noRow: true }, { noCandidates: true }]) {
    const h = await harness(t, () => answer);
    await h.select();
    await h.preview('MON');
    await wait(() => !h.line());
    assert.equal(h.bestReads().length, 1);
    assert.deepEqual(plain(h.state.slotAssist.pendingMove.best), { state: 'failed' });
  }
});

test('MB13 a new slot assist (another section selected or dragged) stops the read and drops its answer', async t => {
  for (const opts of [{ sticky: true }, {}]) {
    const late = deferred();
    const h = await harness(t, () => late.promise);
    await h.select();
    await h.preview('MON');
    const pending = h.state.slotAssist.pendingMove;
    assert.equal(h.line().textContent, 'Best seating: counting…');
    h.w.beginSlotAssist(0, 11, opts);
    assert.equal(h.state.slotAssist.pendingMove, null);
    assert.equal(h.bestReads()[0].options.signal.aborted, true);
    late.resolve({ before: TIERED, after: TIERED });
    await settle(); await settle();
    h.w.renderRpanel();
    assert.equal(h.line(), null);
    assert.deepEqual(plain(pending.best), { state: 'loading' });
  }
});

test('MB14 a read waiting out a busy server is never sent again once a new slot assist begins', async t => {
  const h = await harness(t, () => ({ busy: true }));
  await h.select();
  await h.preview('MON');
  await wait(() => h.bestReads().length === 1);
  await settle(); await settle();
  h.w.beginSlotAssist(0, 11, { sticky: true });
  // Well past Retry-After (1 s): the lane is not asked again for a move no longer previewed.
  await new Promise(resolve => setTimeout(resolve, 2000));
  await settle();
  assert.equal(h.bestReads().length, 1);
});
