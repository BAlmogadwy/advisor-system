'use strict';
/* The two panels of the split view while answers are on their way. A tab never shows the
   list of another one. The guided fix and the queue of moves have no answer while the
   selected class is being analysed, for no time counts as safe then: they wait for it.
   They ask what each time does to the students: without that none counts as safe either.
   On the whole page, against the pretend server (split-page-server.cjs). */
const assert = require('node:assert/strict');
const { test } = require('node:test');
const { open } = require('./split-page-harness.cjs');
const { ACTIONS, CAPACITY, NO_ANSWER, outcome, plus, QUICK_TIMES, refusal, ROOMS, TIMES } = require('./split-page-server.cjs');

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
/* The exact analysis of a class, with what it says of some times. */
const ANALYSED = { ok: true, candidates: [] };
const analysis = times => ({ ok: true, run: { id: 1 }, candidates: Object.entries(times).map(([time, { exact, ...found }]) => {
  const [day, start] = time.split(' ');
  return { candidate_id: time, day, start_time: start, end_time: plus(start, 75), status: 'feasible', solver_status: 'optimal', metrics: exact ? { exact_repair: { enabled: true, ...exact } } : {}, ...found };
}) });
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

for (const [how, answer] of [['is back', ANALYSED], ['has failed', NO_ANSWER]]) {
  test(`guided fix: the time is offered once the analysis of its class ${how}, and can be applied at once`, async t => {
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
    await h.click('#twsApplyGuidedFix');
    assert.deepEqual([moves(h), h.notices.at(-1)], [[[10, 'MON', '10:30']], 'Guided fix applied']);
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
  assert.deepEqual([offer(h), Object.keys(h.RP.fixQueue.against)], [OFFERED, []]);

  await h.tab('issues');
  await h.click('.tws-fix-preview');
  assert.deepEqual(scopes(), ['single_session']);
  await giveAll(h, analyses, analysis({ 'MON 10:30': LOSES }));
  await h.tab('selection');
  assert.deepEqual([offer(h), Object.keys(h.RP.fixQueue.against)], [['ready', 'CS112 S1', 'TUE 14:30-15:45'], ['10|lect:MON:10:30']]);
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
  h.w.loadSplitScenario();
  await h.rest();
  assert.deepEqual(Object.keys(h.RP.fixQueue.against), []);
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
  await giveAll(h, asked, helping({ 'MON 10:30': 9 })(h, null, asked[0].body));
  assert.deepEqual([box(h)[0], analysed(analyses)], ['warn', [13]]);
  await giveAll(h, analyses, ANALYSED);
  assert.deepEqual(judgedFor(h), [10, 13]);
  // Left while that class is analysed: a change of the timetable ends every guided fix.
  await guide(10, 12);
  assert.deepEqual([box(h), analysed(analyses)], [BUILDING, [10]]);
  await h.w.refreshBoardsSummary();
  await giveAll(h, analyses, analysis({ 'MON 10:30': LOSES }));
  assert.deepEqual([box(h)[0], h.S.selectedPlacementId, analyses.length], [undefined, 10, 0]);
  // Left while it looks for a room.
  const rooms = h.hold(/\/room-candidates\//);
  await guide(12);
  await giveAll(h, analyses, ANALYSED);
  assert.deepEqual(box(h), BUILDING);
  await guide(13);
  await giveAll(h, rooms, { ok: true, candidates: ROOMS });
  assert.deepEqual([box(h)[0], h.S.selectedPlacementId, target(h)], ['warn', 13, []]);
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
  await giveAll(h, asked, helping({ 'MON 10:30': 9, 'TUE 14:30': 5 })(h, null, asked.at(-1).body));
  assert.deepEqual([box(h), analysed(analyses)], [BUILDING, [12]]);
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
  const h = await page(t);
  const analyses = h.hold(ANALYSE);
  await fix(h);
  await h.click(h.card(12));
  assert.deepEqual([box(h), analysed(analyses)], [BUILDING, [10, 12]]);
  // The first analysis was given up for the second.
  analyses[0].give(ANALYSED);
  await h.rest();
  assert.deepEqual(box(h), BUILDING);
  analyses[1].give(ANALYSED);
  await h.rest();
  assert.deepEqual([offer(h), h.S.selectedPlacementId, target(h)], [OFFERED, 12, []]);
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

test('guided fix: of all empty times the one that helps most is offered, but no blocked one, none with a clash and none that is on no table', async t => {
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
  await fix(h);
  const [asked] = h.sent.filter(([url]) => outcomesOf(10).test(url)).map(([, body]) => body.candidates.map(when));
  assert.deepEqual([asked.includes('THU 16:00'), asked.includes('SUN 09:00'), asked.includes('TUE 09:00'), asked.length], [true, false, false, 21]);
  await giveAll(h, analyses, ANALYSED);
  assert.deepEqual(offer(h), ['ready', 'CS112 S1', 'MON 14:30-15:45']);
});

test('guided fix: the class that moves along is never put on a blocked time either', async t => {
  const h = await page(t);
  const guide = async () => { h.w.beginGuidedAction({ ...ACTIONS[1], placement_ids: [10] }); await h.rest(); return offer(h); };
  h.on(outcomesOf(10), helping({ 'MON 10:30': 9, 'WED 10:30': 5 }));
  // A second section of the course moves along, beside the first.
  Object.assign(h.w.findPlacement(13).placement, { course_code: 'CS112', section: 'S2' });
  h.RP.open = true;
  assert.deepEqual(await guide(), OFFERED);
  const { candidates } = h.sent.find(([url]) => outcomesOf(10).test(url))[1];
  assert.deepEqual(candidates.filter(one => one.pair).map(one => [when(one), when(one.pair)]).slice(0, 4), [['MON 09:00', 'MON 10:30'], ['WED 09:00', 'WED 10:30'], ['MON 10:30', 'MON 09:00'], ['WED 10:30', 'WED 09:00']]);
  h.S.scenarioMeta.blocked_slots = [{ day: 'MON', start: '09:00' }];
  assert.deepEqual(await guide(), ['ready', 'CS112 S1', 'WED 10:30-11:45']);
});

test('guided fix: at the press its time is judged once more', async t => {
  const h = await page(t);
  await fix(h);
  const { resolver } = h.RP.builder, { candidate } = resolver;
  const pressed = async (now, why) => {
    resolver.candidate = { ...candidate, ...now };
    h.notices.length = 0;
    await h.click('#twsApplyGuidedFix');
    assert.deepEqual([moves(h), h.notices, box(h)[0]], [[], [`Guided fix paused: ${why}. Review manually.`], 'ready']);
  };
  await pressed({ student_outcome: outcome(2) }, 'adds 2 real student clashes');
  await pressed({ student_outcome: null }, 'not validated safe');
  h.S.scenarioMeta.blocked_slots = [{ day: 'MON', start: '10:30' }];
  await pressed({}, 'the target slot is no longer empty');
  h.S.scenarioMeta.blocked_slots = [];
  const cell = h.$('.tws-pane .cell.assist-preview');
  cell.classList.add('filled');
  await pressed({}, 'the target slot is no longer empty');
  cell.classList.remove('filled');
  h.RP.fixQueue.against[h.w.moveKey(resolver.placement, candidate)] = 'would lose 3 existing courses';
  await pressed({}, 'would lose 3 existing courses');
});

test('guided fix: no move for a protected class, nor for an English one, which moves as a whole week', async t => {
  const h = await page(t);
  const guide = async (...ids) => { h.w.beginGuidedAction({ ...ACTIONS[1], placement_ids: ids }); await h.rest(); return offer(h).slice(0, 2); };
  h.w.toggleRpanel(true);
  h.w.findPlacement(10).placement.is_locked = true;
  assert.deepEqual(await guide(10, 12), ['ready', 'CS163 S1']);
  assert.deepEqual(await guide(10), ['warn']);
  assert.deepEqual(await guide(15), ['warn']);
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

test('fix queue: at the press a blocked time is not taken', async t => {
  const h = await page(t);
  await h.tab('issues');
  h.S.scenarioMeta.blocked_slots = [{ day: 'MON', start: '10:30' }];
  await h.click('.tws-fix-apply');
  assert.deepEqual([moves(h), h.notices], [[], ['Target slot is no longer empty. Recalculate the queue.']]);
});

test('fix queue: a time that the analysis after its preview turns down is not applied, and the class has its next one', async t => {
  const h = await page(t);
  h.on(outcomesOf(10), helping({ 'MON 10:30': 9, 'TUE 14:30': 5 }));
  h.on(outcomesOf(12), NOTHING);
  h.on(outcomesOf(40), NOTHING);
  h.on(ANALYSE, analysis({ 'MON 10:30': LOSES }));
  await h.tab('issues');
  await h.click('.tws-fix-preview');
  // Another class pressed since: what was found is not forgotten.
  await h.click(h.card(11));
  await h.click('.tws-fix-apply');
  const next = ['CS112 S1 TUE 14:30-15:45'];
  assert.deepEqual([moves(h), h.notices, cards(h)], [[], ['Move paused: would lose 3 existing courses.'], next]);
  // The last analysis that has judged it counts, as with another plan lens on.
  for (const [found, shown] of [[notSolved('unknown'), next], [NOBODY_GAINS, ['CS112 S1 MON 10:30-11:45']], [LOSES, next]]) {
    h.on(ANALYSE, analysis({ 'MON 10:30': found }));
    await h.click('.tws-fix-preview');
    await h.tab('issues');
    assert.deepEqual(cards(h), shown);
  }
  await h.click('.tws-fix-apply');
  assert.deepEqual(moves(h), [[10, 'TUE', '14:30']]);
  // The timetable has changed: what was found before it holds no more.
  assert.deepEqual(Object.keys(h.RP.fixQueue.against), []);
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
