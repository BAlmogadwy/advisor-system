'use strict';
/* The two panels of the split view while answers are on their way. A tab never shows the
   list of another one. The guided fix and the queue of moves have no answer while the
   selected class is being analysed, for no time counts as safe then: they wait for it.
   They ask what each time does to the students: without that none counts as safe either.
   And before one press makes a move the exact analysis is asked about that very move.
   On the whole page, against the pretend server (split-page-server.cjs). */
const assert = require('node:assert/strict');
const { test } = require('node:test');
const { open } = require('./split-page-harness.cjs');
const { ACTIONS, answerTo, CAPACITY, NO_ANSWER, nothingAgainst, outcome, QUICK_TIMES, refusal, ROOMS, TIMES } = require('./split-page-server.cjs');

const page = async t => {
  const h = await open();
  t.after(() => { h.w.close(); assert.deepEqual(h.errors, []); });
  return h;
};
const texts = (h, selector) => [...h.d.querySelectorAll(selector)].map(one => one.textContent.replace(/\s+/g, ' ').trim());

/* What only one tab draws. A panel reads as its open tab and whose lists it shows. */
const SIDE = { issues: '.tws-issue', students: '.tws-blocker-course', capacity: '.tws-cap-row', selection: '.tws-sel-field' };
const LOW = { demand: 'tfoot', resources: '.section-head' };
const reads = (h, bar, body, own) => [h.$(`${bar}.active`).dataset.tab, ...Object.keys(own).filter(tab => h.$(`${body} ${own[tab]}`))];
const side = h => reads(h, '.tws-rpanel-tab', '#twsRpanelBody', SIDE);
const low = h => [...reads(h, '.tws-bpanel-tab', '#twsBpanelBody', LOW), h.$('#twsBpanelMeta').textContent];
const lower = async (h, tab) => { h.w.setBpanelTab(tab); await h.rest(); };
const giveAll = async (h, asked, answer) => { asked.splice(0).forEach(one => one.give(answer)); await h.rest(); };

test('a class pressed while the side panel is closed on Capacity: it opens with the class', async t => {
  const h = await page(t);
  await h.tab('capacity');
  assert.deepEqual(side(h), ['capacity', 'capacity']);
  h.w.toggleRpanel(false);
  await h.click(h.card(10));
  assert.deepEqual(side(h), ['selection', 'selection']);
});

test('the side panel opens on its tab at once: nothing is asked for the tab it was on', async t => {
  const h = await page(t);
  const asked = () => h.sent.splice(0).map(([url]) => url.replace(/\?.*$/, '').split('/').at(-2)).filter(name => ['student-outcome-candidates', 'builder-actions', 'capacity'].includes(name));
  asked();
  await h.click(h.card(10));
  assert.deepEqual([side(h), asked()], [['selection', 'selection'], []]);
  // Then with a repair of that class that is not ready to be applied.
  h.w.toggleRpanel(false);
  h.RP.tab = 'issues';
  h.w.openDeepRepairCandidateFromSlot({ deepRepairCandidateId: 'cand_001' }, 10);
  await h.rest();
  assert.deepEqual([side(h), h.RP.open, asked()], [['repair'], true, []]);
});

test('side panel: a late list is drawn under its own tab only', async t => {
  const h = await page(t);
  const lists = h.hold(/\/capacity\/$/);
  await h.tab('issues');
  await h.tab('capacity');
  assert.deepEqual([side(h), texts(h, '#twsRpanelBody')], [['capacity'], ['◌Loading…']]);
  await h.tab('issues');
  await giveAll(h, lists, CAPACITY);
  assert.deepEqual(side(h), ['issues', 'issues']);

  // Nor in a panel closed meanwhile; it is there when that opens again.
  h.RP.capacity = {};
  await h.tab('capacity');
  h.w.toggleRpanel(false);
  await giveAll(h, lists, CAPACITY);
  assert.deepEqual(side(h), ['capacity']);
  await h.tab('capacity');
  assert.deepEqual([side(h), lists.length], [['capacity', 'capacity'], 0]);

  // Read again, as after a move, the open list stays until the new one is there.
  h.RP.capacity = {};
  h.w.renderRpanel();
  await h.rest();
  assert.deepEqual(side(h), ['capacity', 'capacity']);
  await giveAll(h, lists, { ...CAPACITY, courses: CAPACITY.courses.slice(1) });
  assert.equal(texts(h, '.tws-cap-row').length, CAPACITY.courses.length - 1);
});

test('bottom panel: a late table is drawn under its own tab only, and so is the line beside the tabs', async t => {
  const h = await page(t);
  const lists = h.hold(/\/capacity\/$/);
  await lower(h, 'resources');
  const resources = low(h);
  assert.deepEqual(resources.slice(0, 2), ['resources', 'resources']);
  assert.ok(resources[2]);
  await lower(h, 'demand');
  assert.deepEqual([low(h), texts(h, '#twsBpanelBody')], [['demand', ''], ['◌Loading…']]);
  await lower(h, 'resources');
  await giveAll(h, lists, CAPACITY);
  assert.deepEqual(low(h), resources);

  h.RP.capacity = {};
  await lower(h, 'demand');
  h.w.toggleBpanel(false);
  await giveAll(h, lists, CAPACITY);
  assert.deepEqual(low(h), ['demand', '']);
  await lower(h, 'demand');
  assert.deepEqual(low(h), ['demand', 'demand', '2 courses · 2 boards']);
});

/* The guided fix. The first of the two classes of ACTIONS[1] is CS112 S1 (10), the
   second CS163 S1 (12). One read has what each time of a class does to the students. */
const OUTCOMES = /\/placements\/(\d+)\/student-outcome-candidates\/$/, ANALYSE = /\/repair\/analyse\/$/;
const outcomesOf = id => new RegExp(`/placements/${id}/student-outcome-candidates/$`);
const when = one => `${one.day} ${one.start}`;
const NOTHING = { ok: true, candidates: [] };
// As many students as said are better off at these times, and nobody at the others.
const helping = times => (_h, _found, { candidates }) => ({ ok: true, candidates: candidates.map(one => ({ ...one, critical_count: 0, student_outcome: outcome(-(times[when(one)] || 0)) })) });
/* The exact analysis of a class: it judges every time, and has nothing against any but what
   is said here of some. `null`: nothing at all about that time. */
const ANALYSED = nothingAgainst;
const analysis = times => (h, found, body) => {
  const answer = nothingAgainst(h, found, body);
  const rows = answer.candidates.map(row => {
    const said = times[row.candidate_id];
    if (!said) return said === null ? null : row;
    const { exact, ...others } = said;
    return { ...row, metrics: exact ? { exact_repair: { enabled: true, ...exact } } : {}, ...others };
  });
  return { ...answer, candidates: rows.filter(Boolean) };
};
const LOSES = { exact: { existing_lost: 3 } }, NOBODY_GAINS = { exact: { existing_lost: 0, blocked_recovered: 0 } };
const notSolved = solver_status => ({ exact: { solver_status }, status: 'not_solved', solver_status });
const rejected = code => ({ status: 'rejected_before_solver', solver_status: 'not_run_readonly_phase', rejection_reasons: [{ code, message: 'Why' }] });
const BY_A_RULE = rejected('TIME_OR_INSTRUCTOR_CONFLICT'), NO_ROOM = rejected('NO_POLICY_CLEAN_ROOM'), ROOM_TAKEN = rejected('LOCK_RESPECT');

const FIX = 'Fix time clash on Term 2', NO_TIME = /^No automatically applicable improving empty slot is visible/;
const analysed = asked => asked.map(one => one.body.placement_id);
const judgedFor = h => h.sent.flatMap(([url]) => OUTCOMES.exec(url)?.slice(1).map(Number) ?? []);
const box = h => [h.$('.tws-guided-resolver')?.classList[1], h.$('.tws-guided-detail')?.textContent];
const BUILDING = ['loading', 'Building a guided fix...'];
const offer = h => [box(h)[0], ...texts(h, '.tws-guided-steps span').slice(0, 2).map(text => text.replace(/^1Select |^2.*?(?=[A-Z]{3} \d)/, ''))];
const OFFERED = ['ready', 'CS112 S1', 'MON 10:30-11:45'];
const marks = h => h.d.querySelectorAll('.tws-pane .cell[data-slot-assist-key]').length;
const target = h => [...h.d.querySelectorAll('.tws-pane .cell.assist-preview')].map(cell => when(cell.dataset));
const moves = h => h.sent.filter(([url]) => url.endsWith('/move/')).map(([url, body]) => [Number(url.match(/\d+/)[0]), body.day, body.start_time]);
const fix = async (h, action = FIX) => {
  await h.tab('issues');
  await h.click([...h.d.querySelectorAll('.tws-builder-action')].find(one => one.textContent.includes(action)));
};

for (const [how, answer, asked] of [['is back', ANALYSED, []], ['has failed', NO_ANSWER, [10]]]) {
  test(`guided fix: the time is offered once the analysis of its class ${how}`, async t => {
    const h = await page(t);
    const analyses = h.hold(ANALYSE);
    await fix(h);
    assert.deepEqual([box(h), analysed(analyses), target(h)], [BUILDING, [10], []]);
    // The check stays strict: nothing is safe during an analysis.
    assert.equal(h.w.candidateIsValidatedSafe(TIMES[0]), false);

    analyses[0].give(answer);
    await h.rest();
    assert.equal(h.w.candidateIsValidatedSafe(TIMES[0]), true);
    assert.deepEqual([offer(h), target(h), analyses.length], [OFFERED, ['MON 10:30'], 1]);
    // At the press it is there, or asked for again.
    await h.click('#twsApplyGuidedFix');
    assert.deepEqual(analysed(analyses.splice(1)), asked);
    if (!asked.length) assert.deepEqual([moves(h), h.notices.at(-1)], [[[10, 'MON', '10:30']], 'Guided fix applied']);
  });
}

test('guided fix: with no time to offer it says so, and the table shows the times of the class', async t => {
  const h = await page(t);
  h.on(OUTCOMES, NOTHING);
  const analyses = h.hold(ANALYSE);
  await fix(h);
  assert.equal(box(h)[0], 'warn');
  assert.match(box(h)[1], NO_TIME);
  assert.deepEqual([h.S.selectedPlacementId, analysed(analyses), marks(h) > 10], [10, [10], true]);
});

test('guided fix: the second class of the clash moves when only that one has a time', async t => {
  const h = await page(t);
  h.on(outcomesOf(10), NOTHING);
  const analyses = h.hold(ANALYSE);
  await fix(h);
  assert.deepEqual([h.S.selectedPlacementId, texts(h, '.tws-sel-field .value')[0], analysed(analyses), box(h)], [12, 'CS163', [12], BUILDING]);
  await giveAll(h, analyses, ANALYSED);
  assert.deepEqual(offer(h), ['ready', 'CS163 S1', 'MON 10:30-11:45']);
});

test('guided fix: a time where the exact analysis finds a loss is not offered, but the next best one', async t => {
  const h = await page(t);
  h.on(outcomesOf(10), helping({ 'MON 10:30': 9, 'TUE 14:30': 5, 'WED 14:30': 4, 'MON 14:30': 2, 'THU 14:30': 1 }));
  h.on(ANALYSE, analysis({ 'MON 10:30': LOSES, 'TUE 14:30': BY_A_RULE, 'WED 14:30': notSolved('infeasible'), 'MON 14:30': NOBODY_GAINS }));
  await fix(h);
  assert.deepEqual([offer(h), target(h)], [['ready', 'CS112 S1', 'MON 14:30-15:45'], ['MON 14:30']]);
  await h.click('#twsApplyGuidedFix');
  assert.deepEqual(moves(h), [[10, 'MON', '14:30']]);
});

test('guided fix: a time the exact analysis could not judge is offered for what it does to the students, and marked so', async t => {
  for (const [why, found, said = 'No solve'] of [...['budget_exhausted', 'too_large', 'unknown'].map(status => [status, notSolved(status)]), ['no room', NO_ROOM, 'Reject'], ['the room taken', ROOM_TAKEN, 'Reject']]) {
    const h = await page(t);
    h.on(ANALYSE, analysis({ 'MON 10:30': found, 'TUE 14:30': found }));
    await fix(h);
    const mark = selector => { const cell = h.$(`.tws-pane .cell${selector}`); return [cell.classList.contains('assist-clean'), cell.querySelector('.slot-assist-badge').textContent]; };
    assert.deepEqual([offer(h), target(h), mark('.assist-preview')], [OFFERED, ['MON 10:30'], [true, 'Ready']], why);
    assert.deepEqual(mark('[data-day="TUE"][data-start="14:30"]'), [false, said], why);
  }
});

test('guided fix: the offered time is marked with what the exact analysis found there', async t => {
  const h = await page(t);
  h.on(ANALYSE, analysis({ 'MON 10:30': { exact: { blocked_recovered: 4 } } }));
  await fix(h);
  assert.deepEqual([offer(h), target(h), texts(h, '.assist-preview .slot-assist-badge')], [OFFERED, ['MON 10:30'], ['Repair 4']]);
});

test('the analysis judges the one meeting that is offered, whatever move the tab Repair is set to', async t => {
  const h = await page(t);
  h.RP.repair.moveScope = 'all_sessions';
  h.on(outcomesOf(10), helping({ 'MON 10:30': 9, 'TUE 14:30': 5 }));
  h.on(outcomesOf(12), NOTHING);
  h.on(outcomesOf(40), NOTHING);
  const analyses = h.hold(ANALYSE);
  const scopes = () => analyses.map(one => one.body.move_scope);
  await fix(h);
  assert.deepEqual(scopes(), ['single_session']);
  await giveAll(h, analyses, ANALYSED);
  // Pressed on the table, the class is judged as the tab Repair says: that is another move.
  await h.click(h.card(10));
  assert.deepEqual(scopes(), ['all_sessions']);
  await giveAll(h, analyses, analysis({ 'MON 10:30': LOSES }));
  assert.deepEqual(offer(h), OFFERED);

  await h.tab('issues');
  await h.click('.tws-fix-preview');
  assert.deepEqual(scopes(), ['single_session']);
  await giveAll(h, analyses, analysis({ 'MON 10:30': LOSES }));
  await h.tab('selection');
  assert.deepEqual(offer(h), ['ready', 'CS112 S1', 'TUE 14:30-15:45']);
  // Nor what is asked at the press of "Apply".
  await h.w.refreshBoardsSummary();
  await h.tab('issues');
  await h.click('.tws-fix-apply');
  assert.deepEqual(scopes(), ['single_session']);
});

test('guided fix: with every time of a class refused the next class has its turn, and then nothing is offered', async t => {
  const h = await page(t);
  h.on(outcomesOf(10), helping({ 'MON 10:30': 9, 'TUE 14:30': 5 }));
  h.on(outcomesOf(12), helping({ 'MON 10:30': 1 }));
  const analyses = h.hold(ANALYSE);
  await fix(h);
  assert.deepEqual(analysed(analyses), [10]);
  await giveAll(h, analyses, analysis({ 'MON 10:30': LOSES, 'TUE 14:30': LOSES }));
  assert.deepEqual([box(h), h.S.selectedPlacementId, analysed(analyses)], [BUILDING, 12, [12]]);
  await giveAll(h, analyses, analysis({ 'MON 10:30': LOSES }));
  assert.match(box(h)[1], NO_TIME);
  // The class analysed last stays, with what was found; it is not analysed again.
  assert.deepEqual([h.S.selectedPlacementId, target(h), analyses.length, marks(h) > 10], [12, [], 0, true]);
  h.w.clearPlacementSelection();
  h.w.beginGuidedAction({ ...ACTIONS[1], placement_ids: [40] });
  await h.rest();
  assert.deepEqual([box(h), analysed(analyses)], [BUILDING, [40]]);
  await giveAll(h, analyses, analysis({ 'MON 10:30': LOSES }));
  assert.match(box(h)[1], NO_TIME);
  assert.deepEqual([h.S.selectedPlacementId, analyses.length, marks(h) > 10], [40, 0, true]);
});

test('guided fix: one that was left asks no more and changes nothing', async t => {
  const h = await page(t);
  const guide = async (...ids) => { h.w.beginGuidedAction({ ...ACTIONS[1], placement_ids: ids }); await h.rest(); };
  h.on(outcomesOf(10), helping({ 'MON 10:30': 9 }));
  h.on(outcomesOf(12), helping({ 'MON 10:30': 1 }));
  h.on(outcomesOf(13), NOTHING);
  h.RP.open = true;
  // Left for another action while the times of its first class are read.
  const asked = h.hold(outcomesOf(10)), analyses = h.hold(ANALYSE);
  await guide(10, 12);
  await guide(13);
  await giveAll(h, asked, helping({ 'MON 10:30': 9 }));
  assert.deepEqual([box(h)[0], analysed(analyses)], ['warn', [13]]);
  await giveAll(h, analyses, ANALYSED);
  assert.deepEqual(judgedFor(h), [10, 13]);
  // Left while that class is analysed: a change of the timetable ends every guided fix.
  await guide(10, 12);
  assert.deepEqual([box(h), analysed(analyses)], [BUILDING, [10]]);
  await h.w.refreshBoardsSummary();
  await giveAll(h, analyses, analysis({ 'MON 10:30': LOSES }));
  assert.deepEqual([box(h)[0], h.S.selectedPlacementId, analyses.length], [undefined, 10, 0]);
  // Left while the class that was pressed meanwhile is analysed: its own is not asked about any more.
  await guide(10, 12);
  await giveAll(h, asked, helping({ 'MON 10:30': 9 }));
  await h.click(h.card(12));
  assert.deepEqual(analysed(analyses), [10, 12]);
  await guide(13);
  await giveAll(h, analyses, ANALYSED);
  assert.deepEqual([box(h)[0], analysed(analyses)], ['warn', [13]]);
  await giveAll(h, analyses, ANALYSED);
  assert.equal(analyses.length, 0);
  // Left while it looks for a room.
  const rooms = h.hold(/\/room-candidates\//);
  await guide(12);
  await giveAll(h, analyses, ANALYSED);
  assert.deepEqual(box(h), BUILDING);
  await guide(13);
  await giveAll(h, rooms, { ok: true, candidates: ROOMS });
  assert.deepEqual([box(h)[0], h.S.selectedPlacementId, target(h)], ['warn', 13, []]);
});

test('guided fix: begun anew while its class is asked about, only the new one goes on to the next class', async t => {
  const h = await page(t);
  h.on(outcomesOf(10), helping({ 'MON 10:30': 9 }));
  h.on(outcomesOf(12), helping({ 'MON 10:30': 1 }));
  const analyses = h.hold(ANALYSE);
  await fix(h);
  await h.click(h.card(12));
  await giveAll(h, analyses, ANALYSED);
  assert.deepEqual([h.S.selectedPlacementId, analysed(analyses)], [12, [10]]);
  await fix(h);
  assert.deepEqual([h.S.selectedPlacementId, analysed(analyses)], [10, [10, 10]]);
  analyses.shift().give(analysis({ 'MON 10:30': LOSES }));
  await h.rest();
  assert.deepEqual([box(h), h.S.selectedPlacementId, analysed(analyses)], [BUILDING, 10, [10]]);
  await giveAll(h, analyses, analysis({ 'MON 10:30': LOSES }));
  assert.deepEqual([box(h), h.S.selectedPlacementId, analysed(analyses)], [BUILDING, 12, [12]]);
  await giveAll(h, analyses, ANALYSED);
  assert.deepEqual(offer(h), ['ready', 'CS163 S1', 'MON 10:30-11:45']);
});

test('guided fix: with the selection taken back meanwhile nothing is shown on the table', async t => {
  for (const [answer, status] of [[NOTHING, 'empty'], [{ ok: true, candidates: TIMES }, 'ready']]) {
    const h = await page(t);
    const asked = h.hold(OUTCOMES);
    await fix(h);
    h.w.clearPlacementSelection();
    while (asked.length) await giveAll(h, asked, answer);
    assert.deepEqual([h.RP.builder.resolver.status, h.S.selectedPlacementId, marks(h), box(h)[0]], [status, null, 0, undefined]);
  }
});

test('guided fix: a class pressed while the times are read stays the selected one, and its analysis counts', async t => {
  const h = await page(t);
  h.on(outcomesOf(12), helping({ 'MON 10:30': 7 }));
  const asked = h.hold(outcomesOf(10)), analyses = h.hold(ANALYSE);
  h.w.toggleRpanel(true);
  h.w.beginGuidedAction(ACTIONS[1]);
  await h.rest();
  assert.deepEqual([box(h), h.S.selectedPlacementId, analyses.length], [BUILDING, 10, 0]);
  await h.click(h.card(12));
  await giveAll(h, asked, helping({ 'MON 10:30': 9, 'TUE 14:30': 5 }));
  assert.deepEqual([box(h), analysed(analyses)], [BUILDING, [12]]);
  await giveAll(h, analyses, ANALYSED);
  // The one with the best time is not on the screen: it is asked about all the same.
  assert.deepEqual([box(h), analysed(analyses)], [BUILDING, [10]]);
  await giveAll(h, analyses, ANALYSED);
  const held = () => [h.S.selectedPlacementId, ...texts(h, '.tws-assist-main b')];
  assert.deepEqual([offer(h), held(), target(h), h.S.slotAssist.pendingMove], [OFFERED, [12, 'CS163 S1'], [], null]);

  // The class of the offer pressed: now it is analysed too, and a time it refuses makes way
  // for the next one. The class that was pressed stays, and none is analysed again.
  for (const [id, next, marked] of [[10, ['ready', 'CS163 S1', 'MON 10:30-11:45'], []], [12, ['ready', 'CS112 S1', 'TUE 14:30-15:45'], []]]) {
    await h.click(h.card(id));
    assert.deepEqual([box(h), analysed(analyses)], [BUILDING, [id]]);
    await giveAll(h, analyses, analysis({ 'MON 10:30': LOSES }));
    assert.deepEqual([offer(h), h.S.selectedPlacementId, target(h), analyses.length], [next, id, marked, 0]);
  }
  await h.click('#twsApplyGuidedFix');
  assert.deepEqual(moves(h), [[10, 'TUE', '14:30']]);
});

test('guided fix: a time that a second analysis of its class turns down makes way for the next one of the same class', async t => {
  const h = await page(t);
  h.on(outcomesOf(10), helping({ 'MON 10:30': 9, 'TUE 14:30': 5 }));
  h.on(outcomesOf(12), helping({ 'MON 10:30': 1 }));
  await fix(h);
  assert.deepEqual([offer(h), target(h)], [OFFERED, ['MON 10:30']]);
  h.on(ANALYSE, analysis({ 'MON 10:30': LOSES }));
  await h.click(h.card(11));
  h.RP.builder.roomCache = {};
  const rooms = h.hold(/\/room-candidates\//);
  await h.click(h.card(10));
  h.w.renderRpanel();
  assert.deepEqual(box(h), BUILDING);
  await giveAll(h, rooms, { ok: true, candidates: ROOMS });
  assert.deepEqual([offer(h), target(h)], [['ready', 'CS112 S1', 'TUE 14:30-15:45'], ['TUE 14:30']]);
});

test('guided fix: a class pressed while the first one is analysed stays the selected one, and the time is offered all the same', async t => {
  for (const answer of [ANALYSED, NO_ANSWER]) {
    const h = await page(t);
    const analyses = h.hold(ANALYSE);
    await fix(h);
    await h.click(h.card(12));
    assert.deepEqual([box(h), analysed(analyses)], [BUILDING, [10, 12]]);
    // The first analysis was given up for the second: it is asked for again, once.
    analyses[0].give(ANALYSED);
    await h.rest();
    assert.deepEqual([box(h), analyses.length], [BUILDING, 2]);
    analyses[1].give(ANALYSED);
    await h.rest();
    const table = marks(h);
    assert.deepEqual([box(h), analysed(analyses), table > 10], [BUILDING, [10, 12, 10], true]);
    analyses[2].give(answer);
    await h.rest();
    assert.deepEqual([offer(h), h.S.selectedPlacementId, target(h), marks(h), analyses.length], [OFFERED, 12, [], table, 3]);
  }
});

test('guided fix: with every time of the offered class turned down later, the next class is asked about before it is offered', async t => {
  const h = await page(t);
  h.on(outcomesOf(10), helping({ 'MON 10:30': 9 }));
  h.on(outcomesOf(12), helping({ 'MON 10:30': 1, 'TUE 14:30': 1 }));
  const analyses = h.hold(ANALYSE);
  await fix(h);
  await giveAll(h, analyses, ANALYSED);
  assert.deepEqual(offer(h), OFFERED);
  await h.click(h.card(10));
  await giveAll(h, analyses, analysis({ 'MON 10:30': LOSES }));
  assert.deepEqual([box(h), h.S.selectedPlacementId, analysed(analyses)], [BUILDING, 10, [12]]);
  assert.deepEqual([analyses[0].body.move_scope, analyses[0].body.selected_moves], ['single_session', true]);
  await giveAll(h, analyses, analysis({ 'MON 10:30': LOSES }));
  assert.deepEqual([offer(h), h.S.selectedPlacementId, target(h)], [['ready', 'CS163 S1', 'TUE 14:30-15:45'], 10, []]);
  await h.click('#twsApplyGuidedFix');
  assert.deepEqual([moves(h), analyses.length], [[[12, 'TUE', '14:30']], 0]);
});

/* The reads and the page judge the move of one class, and so does the exact analysis. */
test('a suggested move takes one class only, and an answer about two is none about it', async t => {
  const h = await page(t);
  // A second section of the course stands beside the first: by hand they move together.
  Object.assign(h.w.findPlacement(13).placement, { course_code: 'CS112', section: 'S2' });
  h.on(outcomesOf(10), helping({ 'MON 10:30': 9, 'WED 10:30': 5, 'MON 09:00': 4, 'TUE 14:30': 2 }));
  h.on(outcomesOf(12), NOTHING);
  h.on(outcomesOf(40), NOTHING);
  // Two classes would fit on Monday, where this one alone does not.
  const both = { ...LOSES, exact: { blocked_recovered: 9 }, metrics: { exact_repair: { enabled: true, blocked_recovered: 9 }, generation: { partner: { term_section_id: 9 } } } };
  h.on(ANALYSE, (...asked) => {
    const answer = analysis({ 'MON 10:30': BY_A_RULE, 'WED 10:30': both })(...asked), [alone] = analysis({ 'MON 10:30': both })(...asked).candidates.filter(row => row.candidate_id === 'MON 10:30');
    return { ...answer, candidates: [alone, ...answer.candidates] };
  });
  await h.tab('issues');
  assert.deepEqual([cards(h), h.$('#twsFixQueueBody').textContent.includes('Bundle')], [['CS112 S1 MON 10:30-11:45'], false]);
  const { candidates } = h.sent.find(([url]) => outcomesOf(10).test(url))[1];
  assert.deepEqual(candidates.filter(one => 'pair' in one), []);
  await fix(h);
  assert.deepEqual([offer(h), target(h), h.$('.tws-guided-resolver').textContent.includes('Bundle')], [['ready', 'CS112 S1', 'MON 09:00-10:15'], ['MON 09:00'], false]);
  // Nor does the line about it name a second section at the end.
  assert.match(h.$('#twsStatusHover').textContent, /^Guided fix preview CS112 S1 -> MON 09:00-10:15: .* signals: Exact repair: no change$/);
  await h.click('#twsApplyGuidedFix');
  assert.deepEqual(moves(h), [[10, 'MON', '09:00']]);
});

test('the queue and the guided fix ask for each class once, one after the other', async t => {
  const h = await page(t);
  const analyses = h.hold(ANALYSE), asked = h.hold(OUTCOMES);
  await h.tab('issues');
  assert.deepEqual(judgedFor(h), [10]);
  // Left while that answer is on its way: the queue asks no more, the guided fix waits for the same one.
  await fix(h);
  assert.deepEqual([box(h), judgedFor(h)], [BUILDING, [10]]);
  // Sent by POST, and still no change of the timetable.
  assert.equal(h.own('COPY_ACTIVITY.writes'), 0);
  const field = h.$('.tws-sel-field');
  await giveAll(h, asked, { ok: true, candidates: TIMES });
  assert.deepEqual([box(h), judgedFor(h)], [BUILDING, [10, 12]]);
  h.answers.shift();
  await giveAll(h, asked, NOTHING);
  // The class on the screen is the one that is analysed: the panel is not drawn anew for that.
  assert.deepEqual([box(h), analysed(analyses), h.$('.tws-sel-field') === field], [BUILDING, [10], true]);
  await giveAll(h, analyses, ANALYSED);
  assert.deepEqual(offer(h), OFFERED);
  await h.tab('issues');
  assert.deepEqual([queue(h)[0], judgedFor(h)], ['2', [10, 12, 21, 40]]);
  // After a move everything is asked for again.
  await h.click('.tws-fix-apply');
  assert.deepEqual([moves(h).length, judgedFor(h).slice(4)[0]], [1, 10]);
});

test('of all empty times the one that helps most is offered, but no blocked one, none with a clash and none that is on no table', async t => {
  const h = await page(t);
  // Thursday at 16:00 is blocked on this timetable. The server offers no evening window by itself.
  const best = helping({ 'THU 16:00': 9, 'MON 10:30': 8, 'WED 14:30': 7, 'MON 14:30': 6, 'TUE 14:30': 2 });
  h.on(outcomesOf(10), (_h, _found, body) => {
    const { candidates: [first, ...others] } = best(_h, _found, body);
    const said = { 'MON 10:30': { critical_count: 1 }, 'WED 14:30': { critical_count: undefined } };
    const elsewhere = { ...first, day: 'SUN', start: '19:00', end: '20:15', student_outcome: outcome(-10) };
    return { ok: true, candidates: [elsewhere, first, ...others].map(row => ({ ...row, ...said[when(row)] })) };
  });
  h.on(outcomesOf(12), helping({ 'MON 10:30': 1 }));
  const analyses = h.hold(ANALYSE);
  await h.tab('issues');
  assert.deepEqual(cards(h).filter(one => one.startsWith('CS112')), ['CS112 S1 MON 14:30-15:45']);
  await fix(h);
  const [asked] = h.sent.filter(([url]) => outcomesOf(10).test(url)).map(([, body]) => body.candidates.map(when));
  assert.deepEqual([asked.includes('THU 16:00'), asked.includes('SUN 09:00'), asked.includes('TUE 09:00'), asked.length], [true, false, false, 21]);
  await giveAll(h, analyses, ANALYSED);
  assert.deepEqual(offer(h), ['ready', 'CS112 S1', 'MON 14:30-15:45']);
});

test('guided fix: a time the exact analysis says nothing of is not offered', async t => {
  const h = await page(t);
  h.on(outcomesOf(10), helping({ 'MON 10:30': 9, 'TUE 14:30': 5 }));
  h.on(ANALYSE, analysis({ 'MON 10:30': null }));
  await fix(h);
  assert.deepEqual(offer(h), ['ready', 'CS112 S1', 'TUE 14:30-15:45']);
});

test('guided fix: at the press its time is judged once more', async t => {
  const h = await page(t);
  h.on(outcomesOf(10), helping({ 'MON 10:30': 9, 'TUE 14:30': 5, 'WED 14:30': 4 }));
  h.on(outcomesOf(12), NOTHING);
  const FIRST = 'MON 10:30-11:45', SECOND = 'TUE 14:30-15:45';
  await fix(h);
  // What is wrong with it, what is said then, and what is offered instead.
  const pressed = async (now, why, next) => {
    const { resolver } = h.RP.builder;
    resolver.candidate = { ...resolver.candidate, ...now };
    h.notices.length = 0;
    await h.click('#twsApplyGuidedFix');
    assert.deepEqual([moves(h), h.notices, offer(h)], [[], [why], ['ready', 'CS112 S1', next]]);
  };
  const paused = why => `Guided fix paused: ${why}. Review manually.`, taken = paused('the target slot is no longer empty');
  await pressed({ student_outcome: outcome(2) }, paused('adds 2 real student clashes'), FIRST);
  await pressed({ student_outcome: null }, paused('not validated safe'), FIRST);
  h.S.scenarioMeta.blocked_slots = [{ day: 'MON', start: '10:30' }];
  await pressed({}, taken, SECOND);
  const cell = h.$('.tws-pane .cell.assist-preview');
  assert.equal(when(cell.dataset), 'TUE 14:30');
  cell.classList.add('filled');
  await pressed({}, taken, 'WED 14:30-15:45');
  cell.classList.remove('filled');
  // Protected since it was offered: nothing of it moves, and there is no other class.
  h.w.findPlacement(10).placement.is_locked = true;
  h.notices.length = 0;
  await h.click('#twsApplyGuidedFix');
  assert.deepEqual([moves(h), h.notices, box(h)[0]], [[], ['This section is no longer available for quick apply.'], 'warn']);
});

/* A move whose class has no exact analysis, for that failed: Apply asks for it first. */
const UNCHECKED = 'The move could not be checked, so it was not made. The server answered with error 500. Try again.';
const CHANGED = 'the timetable on the screen has changed meanwhile';
const pressApply = async (h, button, press = () => h.$(button).click()) => {
  const analyses = h.hold(ANALYSE);
  await h.click(button);
  assert.deepEqual([analysed(analyses), moves(h), h.notices], [[10], [], []]);
  // (A question, though it is sent by POST: it changes nothing.)
  assert.deepEqual([analyses[0].body.move_scope, h.$(button).disabled, h.own('COPY_ACTIVITY.writes')], ['single_session', true, 0]);
  // Pressed twice, it is still one question and one move.
  press();
  await h.rest();
  assert.equal(analyses.length, 1);
  return analyses;
};
const asked = h => h.sent.filter(([url]) => ANALYSE.test(url)).length;

test('guided fix: Apply asks for the analysis that has failed before, and makes the move only once it is there', async t => {
  const h = await page(t);
  h.on(outcomesOf(10), helping({ 'MON 10:30': 9, 'TUE 14:30': 5 }));
  h.on(outcomesOf(12), NOTHING);
  h.on(ANALYSE, NO_ANSWER);
  const press = async () => { await fix(h); assert.deepEqual(offer(h), OFFERED); h.notices.length = 0; return pressApply(h, '#twsApplyGuidedFix', h.w.applyGuidedResolver); };
  const said = () => [moves(h), h.notices, offer(h)];

  // It fails again: the offer stays, to be pressed once more.
  let analyses = await press();
  assert.equal(h.$('#twsApplyGuidedFix').textContent, 'Applying...');
  await giveAll(h, analyses, NO_ANSWER);
  assert.deepEqual([said(), h.$('#twsApplyGuidedFix').disabled], [[[], [UNCHECKED], OFFERED], false]);
  h.answers.shift();

  // The timetable is changed meanwhile. That ends every guided fix.
  analyses = await press();
  await h.w.refreshBoardsSummary();
  await giveAll(h, analyses, ANALYSED);
  assert.deepEqual([moves(h), h.notices, box(h)[0]], [[], [`Guided fix paused: ${CHANGED}. Review manually.`], undefined]);
  h.answers.shift();

  // Another fix is begun meanwhile: that one stays.
  analyses = await press();
  h.w.beginGuidedAction({ ...ACTIONS[1], placement_ids: [13] });
  await h.rest();
  await giveAll(h, analyses, ANALYSED);
  assert.deepEqual([moves(h), h.notices, offer(h)], [[], [], ['ready', 'CS163 S1', 'MON 10:30-11:45']]);
  h.answers.shift();

  // The class is protected before the press: nothing is asked for, and nothing else is offered.
  await h.w.refreshBoardsSummary();
  await fix(h);
  h.w.findPlacement(10).placement.is_locked = true;
  h.notices.length = 0;
  const before = asked(h);
  await h.click('#twsApplyGuidedFix');
  assert.deepEqual([moves(h), h.notices, box(h)[0], asked(h)], [[], ['This section is no longer available for quick apply.'], 'warn', before]);
  h.w.findPlacement(10).placement.is_locked = false;

  // It speaks against the time: the next one is offered.
  await h.w.refreshBoardsSummary();
  analyses = await press();
  await giveAll(h, analyses, analysis({ 'MON 10:30': LOSES }));
  const LOST = [[], ['Guided fix paused: would lose 3 existing courses. Review manually.'], ['ready', 'CS112 S1', 'TUE 14:30-15:45']];
  assert.deepEqual(said(), LOST);
  h.answers.shift();

  // The class is pressed meanwhile, and that analysis is back first: the next time is offered at
  // once, and the press is answered as soon as its own is back, whatever that one found.
  await h.w.refreshBoardsSummary();
  analyses = await press();
  await h.click(h.card(10));
  assert.deepEqual(analysed(analyses), [10, 10]);
  await giveAll(h, analyses.splice(1), analysis({ 'MON 10:30': LOSES }));
  assert.deepEqual(said(), [[], [], LOST[2]]);
  await giveAll(h, analyses, analysis({ 'MON 10:30': notSolved('unknown') }));
  assert.deepEqual(said(), LOST);
  h.answers.shift();

  // It has nothing against it.
  await h.w.refreshBoardsSummary();
  analyses = await press();
  await giveAll(h, analyses, ANALYSED);
  assert.deepEqual([moves(h), h.notices.at(-1)], [[[10, 'MON', '10:30']], 'Guided fix applied']);
});

test('guided fix: no move for a protected class, nor for an English one, which moves as a whole week', async t => {
  const h = await page(t);
  const guide = async (...ids) => { h.w.beginGuidedAction({ ...ACTIONS[1], placement_ids: ids }); await h.rest(); return offer(h).slice(0, 2); };
  h.RP.open = true;
  h.w.findPlacement(10).placement.is_locked = true;
  assert.deepEqual(await guide(10, 12), ['ready', 'CS163 S1']);
  assert.deepEqual(await guide(10), ['warn']);
  assert.deepEqual(await guide(15), ['warn']);
  assert.deepEqual(judgedFor(h), [12]);
});

for (const [how, meta] of [['published', { status: 'published' }], ['open to view only', { can_edit: false }]]) {
  test(`a timetable that is ${how}: no move is offered, and nobody is told so for each class`, async t => {
    const h = await page(t);
    Object.assign(h.S.scenarioMeta, meta);
    await h.tab('issues');
    assert.deepEqual([queue(h), judgedFor(h)], [NO_MOVE, []]);
    await fix(h);
    assert.deepEqual([box(h)[0], h.notices], ['warn', []]);
  });
}

test('guided fix: what was offered on the table before goes at the press', async t => {
  const h = await page(t);
  const asked = h.hold(OUTCOMES);
  const offered = () => [marks(h) > 0, h.S.createAssist.active];
  await h.click(h.card(11));
  assert.deepEqual(offered(), [true, false]);
  await fix(h);
  assert.deepEqual([box(h), offered()], [BUILDING, [false, false]]);
  await giveAll(h, asked, NOTHING);

  h.w.toggleSidebar(true);
  await h.rest();
  await h.click('.tws-sec-item[data-code="GS104"]');
  assert.deepEqual(offered(), [false, true]);
  await fix(h);
  assert.deepEqual([box(h), offered()], [BUILDING, [false, false]]);
});

test('guided fix: a room waits for no analysis and asks for none', async t => {
  const h = await page(t);
  const analyses = h.hold(ANALYSE);
  await h.click('#twsGroupByToggle [data-group-by="section"]');
  await fix(h, 'Choose room for GS104-S1');
  assert.deepEqual([box(h)[0], analyses.length], ['ready', 0]);
  await h.click(h.card(14));
  await h.tab('selection');
  assert.deepEqual([box(h)[0], analysed(analyses)], ['ready', [14]]);
  await giveAll(h, analyses, ANALYSED);
  h.on(/\/room-candidates\//, { candidates: [] });
  h.RP.builder.roomCache = {};
  await fix(h, 'Choose room for GS104-S1');
  assert.deepEqual([box(h)[0], analyses.length, marks(h) > 0], ['warn', 0, true]);
  const rooms = h.hold(/\/room-candidates\//);
  h.RP.builder.roomCache = {};
  await fix(h, 'Choose room for GS104-S1');
  await h.click(h.card(11));
  await giveAll(h, rooms, { ok: true, candidates: ROOMS });
  assert.deepEqual([h.RP.builder.resolver.status, h.S.selectedPlacementId, h.card(11).classList.contains('selected')], ['ready', 11, true]);
});

test('an analysis that comes back leaves the open tab alone where no guided fix waits for it', async t => {
  const h = await page(t);
  const analyses = h.hold(ANALYSE);
  await fix(h);
  await giveAll(h, analyses, ANALYSED);
  // Not a class of the action.
  await h.click(h.card(11));
  const field = h.$('.tws-sel-field');
  assert.deepEqual([box(h)[0], analysed(analyses)], [undefined, [11]]);
  await giveAll(h, analyses, ANALYSED);
  assert.deepEqual([side(h), h.$('.tws-sel-field') === field], [['selection', 'selection'], true]);
});

/* The queue of moves on the tab Issues: CS112 S1 (10), CS163 S1 (12) and CS240 S1 (40) have
   one, MATH105 S2 (21) has none. */
const cards = h => texts(h, '.tws-fix-main').map(text => text.replace(/^.*?(?=[A-Z]+\d+ S\d)/, ''));
const queue = h => [h.$('#twsFixQueueCount').textContent, cards(h).length, h.$('#twsFixQueueBody .tws-fix-empty')?.textContent ?? ''];
const WORKING = ['...', 0, 'Calculating best moves...'], NO_MOVE = ['0', 0, 'No improving move to an empty visible slot right now.'], ALL = ['3', 3, ''];
const UNREAD = 'Some moves could not be checked. The server answered with error 500. Try again.';

for (const [how, answer] of [['is back', ANALYSED], ['has failed', NO_ANSWER]]) {
  test(`fix queue: it answers once the analysis of the selected class ${how}`, async t => {
    const h = await page(t);
    const analyses = h.hold(ANALYSE);
    await h.click(h.card(10));
    await h.tab('issues');
    assert.deepEqual([queue(h), analysed(analyses)], [WORKING, [10]]);
    // Another class (without a clash: the panel stays on this tab). The first analysis
    // is given up for its own, and says nothing of it.
    await h.click(h.card(11));
    analyses[0].give(answer);
    await h.rest();
    assert.deepEqual([side(h), queue(h), analysed(analyses), h.S.slotAssist.deepRepairLoading], [['issues', 'issues'], WORKING, [10, 11], true]);
    analyses[1].give(answer);
    await h.rest();
    assert.deepEqual(queue(h), ALL);
  });
}

test('fix queue: a class without an answer is named as unchecked and asked for again, and the others are offered', async t => {
  const h = await page(t);
  h.on(outcomesOf(12), NO_ANSWER);
  await h.tab('issues');
  assert.deepEqual([queue(h), judgedFor(h), h.notices], [['2', 2, UNREAD], [10, 12, 21, 40], []]);
  h.answers.shift();
  await h.tab('capacity');
  await h.tab('issues');
  assert.deepEqual([queue(h), judgedFor(h).slice(4)], [ALL, [12]]);
});

test('fix queue: two classes that never get an answer do not keep the others from theirs', async t => {
  const h = await page(t);
  h.on(outcomesOf(10), NO_ANSWER);
  h.on(outcomesOf(12), NO_ANSWER);
  // Two in a row: then it may be the server, and the others are not asked, until the queue is drawn anew.
  await h.tab('issues');
  assert.deepEqual([queue(h), judgedFor(h)], [['0', 0, UNREAD], [10, 12]]);
  for (const asked of [[21, 40, 10, 12], [10, 12]]) {
    const before = judgedFor(h).length;
    await h.tab('issues');
    assert.deepEqual([cards(h), queue(h)[2], judgedFor(h).slice(before)], [['CS240 S1 MON 10:30-11:45'], UNREAD, asked]);
  }
  // Two that are not in a row are two classes.
  h.on(outcomesOf(12), NOTHING);
  h.on(outcomesOf(21), NO_ANSWER);
  h.sent.length = 0;
  await h.w.refreshBoardsSummary();
  await h.rest();
  assert.deepEqual([queue(h), judgedFor(h)], [['1', 1, UNREAD], [10, 12, 21, 40]]);
});

test('no answer for any class: the queue asks twice, and it and the guided fix say why', async t => {
  const h = await page(t);
  const why = 'Student outcomes need every English section on one complete weekly pattern; ENG102 S1 is not. Remove it and place it again.';
  h.on(OUTCOMES, refusal(why, 409, 'INCOMPLETE_ENGLISH_PATTERN'));
  await h.tab('issues');
  assert.deepEqual([queue(h), judgedFor(h)], [['0', 0, `Some moves could not be checked. ${why}`], [10, 12]]);
  await fix(h);
  assert.deepEqual([box(h), h.notices], [['warn', `Some moves could not be checked. ${why}`], []]);
  // One class has no move, the other still no answer; then that one has a move.
  h.on(outcomesOf(12), NOTHING);
  await fix(h);
  assert.deepEqual(box(h), ['warn', `Some moves could not be checked. ${why}`]);
  h.on(outcomesOf(10), helping({ 'MON 10:30': 4 }));
  await fix(h);
  assert.deepEqual(offer(h), OFFERED);
});

test('a timetable without student numbers: that is why no move is offered', async t => {
  const h = await page(t);
  const why = 'Some moves could not be checked. This timetable holds no student numbers.';
  h.on(OUTCOMES, { ok: true, student_outcome_available: false, candidates: QUICK_TIMES });
  await h.tab('issues');
  assert.deepEqual([queue(h), judgedFor(h)], [['0', 0, why], [10, 12]]);
  await fix(h);
  assert.deepEqual(box(h), ['warn', why]);
});

test('fix queue: a time blocked by hand goes, and one opened again comes, without asking again', async t => {
  const h = await page(t);
  const toggle = async (blocked, change) => {
    h.on(/\/blocked-slots\/$/, { ok: true, blocked, occupied: 0, changed: true, blocked_slots: blocked ? [{ day: 'MON', start: '10:30' }] : [] });
    await change();
    await h.rest();
  };
  h.on(outcomesOf(10), helping({ 'MON 10:30': 9, 'TUE 14:30': 5 }));
  h.on(outcomesOf(12), NOTHING);
  h.on(outcomesOf(40), NOTHING);
  await h.tab('issues');
  assert.deepEqual(cards(h), ['CS112 S1 MON 10:30-11:45']);
  const read = judgedFor(h).length;
  for (const [change, back] of [
    [() => h.w.doToggleBlockedSlot('MON', '10:30'), () => h.w.doToggleBlockedSlot('MON', '10:30')],
    [() => h.w.doBlockScope(h.$('[data-block-day="MON"]')), () => h.w.doBlockScope(h.$('[data-block-start="10:30"]'))],
  ]) {
    await toggle(true, change);
    assert.deepEqual(cards(h), ['CS112 S1 TUE 14:30-15:45']);
    await toggle(false, back);
    assert.deepEqual(cards(h), ['CS112 S1 MON 10:30-11:45']);
  }
  // Nor does a closed panel ask.
  h.w.toggleRpanel(false);
  h.RP.fixQueue.cache = {};
  await toggle(true, () => h.w.doToggleBlockedSlot('MON', '10:30'));
  assert.equal(judgedFor(h).length, read);
});

// One class with two times to offer.
const only10 = h => { h.on(outcomesOf(10), helping({ 'MON 10:30': 9, 'TUE 14:30': 5 })); h.on(outcomesOf(12), NOTHING); h.on(outcomesOf(40), NOTHING); };
const FIRST = ['CS112 S1 MON 10:30-11:45'], SECOND = ['CS112 S1 TUE 14:30-15:45'];

const applyButton = h => [h.$('.tws-fix-apply').textContent, h.$('.tws-fix-apply').disabled], READY = ['Apply', false];

test('fix queue: at the press a move that is not safe any more is not made', async t => {
  const h = await page(t);
  await h.tab('issues');
  const [{ candidate }] = h.RP.fixQueue.items;
  for (const [now, why] of [[outcome(2), 'adds 2 real student clashes'], [null, 'not validated safe']]) {
    candidate.student_outcome = now;
    h.notices.length = 0;
    await h.click('.tws-fix-apply');
    assert.deepEqual([moves(h), h.notices, applyButton(h)], [[], [`Move paused: ${why}. Preview it manually first.`], READY]);
  }
});

test('fix queue: at the press a blocked time is not taken, nor a protected class', async t => {
  const h = await page(t);
  only10(h);
  await h.tab('issues');
  h.S.scenarioMeta.blocked_slots = [{ day: 'MON', start: '10:30' }];
  await h.click('.tws-fix-apply');
  assert.deepEqual([moves(h), h.notices, cards(h)], [[], ['Move paused: the target slot is no longer empty.'], SECOND]);
  h.w.findPlacement(10).placement.is_locked = true;
  await h.click('.tws-fix-apply');
  assert.deepEqual([moves(h), h.notices.slice(1), queue(h)], [[], ['This section is no longer available for quick apply.'], NO_MOVE]);
});

test('fix queue: a class that was never analysed is analysed at the press, and moves only then', async t => {
  const h = await page(t);
  only10(h);
  await h.tab('issues');
  const table = marks(h);
  const press = async () => { h.notices.length = 0; const analyses = await pressApply(h, '.tws-fix-apply'); assert.deepEqual([applyButton(h), marks(h), h.S.selectedPlacementId], [['Checking...', true], table, null]); return analyses; };

  // No answer: the move stays on the list, to be pressed once more.
  let analyses = await press();
  await giveAll(h, analyses, NO_ANSWER);
  assert.deepEqual([moves(h), h.notices, cards(h), applyButton(h)], [[], [UNCHECKED], FIRST, READY]);
  h.answers.shift();

  // The timetable is changed meanwhile, or the class protected.
  analyses = await press();
  await h.w.refreshBoardsSummary();
  await giveAll(h, analyses, ANALYSED);
  assert.deepEqual([moves(h), h.notices, cards(h), applyButton(h)], [[], [`Move paused: ${CHANGED}.`], FIRST, READY]);
  h.answers.shift();
  analyses = await press();
  h.w.findPlacement(10).placement.is_locked = true;
  await giveAll(h, analyses, ANALYSED);
  assert.deepEqual([moves(h), h.notices, queue(h)], [[], ['This section is no longer available for quick apply.'], NO_MOVE]);
  h.w.findPlacement(10).placement.is_locked = false;
  h.answers.shift();

  // It speaks against the time: the class has its next one, and that is known then.
  await h.w.refreshBoardsSummary();
  await h.tab('issues');
  analyses = await press();
  await giveAll(h, analyses, analysis({ 'MON 10:30': LOSES }));
  assert.deepEqual([moves(h), h.notices, cards(h), applyButton(h)], [[], ['Move paused: would lose 3 existing courses.'], SECOND, READY]);
  await h.click('.tws-fix-apply');
  assert.deepEqual([moves(h), analyses.length], [[[10, 'TUE', '14:30']], 0]);
});

/* Presses Apply, answers the analysis it asks for, if any, and tells what it asked and how many
   moves there were so far. The move itself fails, so its button can be pressed again. */
const pressing = h => {
  const analyses = h.hold(ANALYSE);
  h.on(/\/move\/$/, NO_ANSWER);
  const answered = async () => {
    const questions = analyses.map(one => [one.body.placement_id, one.body.active_plan_filter]);
    await giveAll(h, analyses, ANALYSED);
    return questions;
  };
  return {
    // Its class is analysed before, by a look at the move.
    look: async () => { await h.click('.tws-fix-preview'); assert.equal((await answered()).length, 1); },
    press: async () => { await h.click('.tws-fix-apply'); const questions = await answered(); assert.deepEqual(applyButton(h), READY); return [questions, moves(h).length]; },
  };
};

test('fix queue: an analysis that has nothing against the move makes it, and it counts until the timetable or the plan lens changes', async t => {
  const h = await page(t);
  only10(h);
  await h.tab('issues');
  const { look, press } = pressing(h);
  // Any write may have changed the timetable, also one that failed: then the class is analysed anew.
  assert.deepEqual(await press(), [[[10, 'ALL']], 1]);
  assert.deepEqual(await press(), [[[10, 'ALL']], 2]);
  await look();
  assert.deepEqual(await press(), [[], 3]);
  let made = 3;
  for (const [plan, change] of [
    ['AI', () => h.click('#twsPlanLens [data-plan="AI"]')],
    // That plan is gone when the lens is read again: it shows all of them.
    ['ALL', async () => { h.on(/\/plan-lens\//, { plan_lens: { plans: ['AI2'], courses: {}, sections: {} } }); await h.w.loadPlanLens(); h.answers.shift(); }],
    ['ALL', () => h.w.api('/ops/electives/mapping/set/', { method: 'POST', body: '{}' })],
    ['ALL', () => h.w.refreshBoardsSummary()],
    ['ALL', async () => { h.w.loadSplitScenario(); await h.rest(); await h.tab('issues'); }],
  ]) {
    await look();
    await change();
    await h.rest();
    assert.deepEqual(await press(), [[[10, plan]], made += 1]);
  }
});

test('fix queue: a change that is on its way while a move is checked counts as one', async t => {
  const h = await page(t);
  only10(h);
  await h.tab('issues');
  const byHand = () => { h.w.movePlacementToSlot({ placementId: 13, targetPaneIdx: 0, sourcePaneIdx: 0, day: 'THU', start: '14:30', end: '15:45' }); return h.rest(); };
  const back = one => { one.give({ ok: true, placement: {}, validation: {} }); return h.rest(); };
  const paused = () => { assert.deepEqual([moves(h).map(([id]) => id), h.notices.filter(text => /paused/.test(text))], [[13], [`Move paused: ${CHANGED}.`]]); };
  // The class dropped by hand, the press and the analysis, in three orders. The page has read
  // nothing anew in any of them: its reads are held back.
  for (const order of [['press', 'hand', 'analysis', 'back'], ['hand', 'press', 'analysis', 'back'], ['hand', 'press', 'back', 'analysis']]) {
    h.sent.length = h.notices.length = 0;
    const analyses = h.hold(ANALYSE), written = h.hold(/\/placements\/13\/move\/$/), reads = h.hold(/\/boards\/\d+\/$/);
    for (const step of order) {
      if (step === 'press') await h.click('.tws-fix-apply');
      if (step === 'hand') await byHand();
      if (step === 'analysis') { await giveAll(h, analyses, ANALYSED); paused(); }
      if (step === 'back') await back(written[0]);
    }
    assert.equal(reads.length, 1, order.join(', '));
    h.answers.splice(0, 3);
    reads[0].give(answerTo(h, reads[0].found.input, {}));
    await h.rest();
    paused();
  }
});

test('fix queue: the search for a repair plan takes minutes and changes nothing', async t => {
  const h = await page(t);
  only10(h);
  await h.tab('issues');
  const { look, press } = pressing(h);
  const plan = building => ({ plan: { id: 'p1' }, build: { building, finished: 0, total: 2 } });
  const searches = [h.hold(/\/global-plans\/$/), h.hold(/\/global-plans\/p1\/advance\/$/)];
  await look();
  const built = h.w.buildGlobalRepairPlan(null, {});
  await h.rest();
  // The move goes ahead while the plan is started, and while each of its searches runs.
  assert.deepEqual(await press(), [[], 1]);
  for (const [asked, building, made] of [[searches[0], true, 2], [searches[1], true, 3]]) {
    await look();
    await giveAll(h, asked, plan(building));
    assert.deepEqual([searches.map(one => one.length), await press()], [[0, 1], [[], made]]);
  }
  await giveAll(h, searches[1], plan(false));
  assert.equal((await built).error, '');
});

test('fix queue: drawn anew while a move is checked, it takes no second press, and the move is made', async t => {
  const h = await page(t);
  only10(h);
  await h.tab('issues');
  const analyses = await pressApply(h, '.tws-fix-apply');
  await h.tab('capacity');
  await h.tab('issues');
  assert.deepEqual([cards(h), applyButton(h)], [FIRST, ['Apply', true]]);
  await giveAll(h, analyses, ANALYSED);
  assert.deepEqual(moves(h), [[10, 'MON', '10:30']]);
});

test('fix queue: a time that the analysis after its preview turns down is not applied, and the class has its next one', async t => {
  const h = await page(t);
  only10(h);
  h.on(ANALYSE, analysis({ 'MON 10:30': LOSES }));
  await h.tab('issues');
  await h.click('.tws-fix-preview');
  // Another class pressed since: what was found is not forgotten.
  await h.click(h.card(11));
  await h.click('.tws-fix-apply');
  assert.deepEqual([moves(h), h.notices, cards(h)], [[], ['Move paused: would lose 3 existing courses.'], SECOND]);
  // The last analysis that has judged the time counts.
  for (const [found, shown] of [[notSolved('unknown'), SECOND], [NOBODY_GAINS, FIRST], [notSolved('unknown'), FIRST], [LOSES, SECOND]]) {
    h.on(ANALYSE, analysis({ 'MON 10:30': found }));
    await h.click('.tws-fix-preview');
    await h.tab('issues');
    assert.deepEqual(cards(h), shown);
  }
  await h.click('.tws-fix-apply');
  assert.deepEqual(moves(h), [[10, 'TUE', '14:30']]);
});

test('fix queue: a class no longer on the tables is passed over', async t => {
  const h = await page(t);
  const first = h.hold(outcomesOf(10));
  await h.tab('issues');
  h.w.setPaneBoard(0, 4);
  await h.rest();
  await giveAll(h, first, NOTHING);
  assert.deepEqual([queue(h), judgedFor(h)], [['1', 1, ''], [10, 40]]);
});

test('fix queue: left while it waits, it writes nothing', async t => {
  const h = await page(t);
  h.on(OUTCOMES, NOTHING);
  const analyses = h.hold(ANALYSE);
  await h.click(h.card(10));
  await h.tab('issues');
  assert.deepEqual(queue(h), WORKING);
  const items = h.RP.fixQueue.items;
  await h.tab('capacity');
  await giveAll(h, analyses, ANALYSED);
  assert.deepEqual([side(h), h.RP.fixQueue.items === items], [['capacity', 'capacity'], true]);
});

test('fix queue: a class selected while the moves are judged does not empty it', async t => {
  const h = await page(t);
  const analyses = h.hold(ANALYSE), asked = h.hold(outcomesOf(10));
  await h.tab('issues');
  assert.deepEqual([queue(h), asked.length], [WORKING, 1]);
  await h.click(h.card(11));
  await giveAll(h, asked, { ok: true, candidates: TIMES });
  assert.deepEqual([side(h), queue(h), analysed(analyses)], [['issues', 'issues'], WORKING, [11]]);
  await giveAll(h, analyses, ANALYSED);
  assert.deepEqual(queue(h), ALL);
});

test('fix queue: Apply waits while the class just previewed is being analysed', async t => {
  const h = await page(t);
  const analyses = h.hold(ANALYSE);
  await h.tab('issues');
  const apply = () => [...h.d.querySelectorAll('.tws-fix-apply')].map(one => [one.disabled, one.getAttribute('title')]);
  assert.deepEqual(apply(), Array(3).fill([false, null]));
  await h.click('.tws-fix-preview');
  assert.deepEqual(apply(), Array(3).fill([true, 'Exact student repair is running']));
  await giveAll(h, analyses, ANALYSED);
  assert.deepEqual(apply(), Array(3).fill([false, null]));
  await h.click('.tws-fix-apply');
  assert.equal(moves(h).length, 1);
});

test('students: a course name that is cut has it whole in its tooltip', async t => {
  const h = await page(t);
  await h.tab('students');
  const names = [...h.d.querySelectorAll('.tws-blocker-title span')].map(one => [one.title, one.textContent]);
  assert.deepEqual(names, [['DISCRETE STRUCTURES', 'DISCRETE STRUCTURES'], ['PROGRAM ELECTIVE COURSE I', 'PROGRAM ELECTIVE COURSE I']]);
});
