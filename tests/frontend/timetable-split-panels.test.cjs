'use strict';
/* The two panels of the split view while answers are on their way. A tab never shows the
   list of another one. The guided fix and the queue of moves have no answer while the
   selected class is being analysed, for no time counts as safe then: they wait for it.
   They ask what each time does to the students: without that none counts as safe either.
   On the whole page, against the pretend server (split-page-server.cjs). */
const assert = require('node:assert/strict');
const { test } = require('node:test');
const { open } = require('./split-page-harness.cjs');
const { ACTIONS, CAPACITY, NO_ANSWER, outcome, QUICK_TIMES, TIMES } = require('./split-page-server.cjs');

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
   second CS163 S1 (12). */
const ANALYSED = { ok: true, candidates: [] };
const FIX = 'Fix time clash on Term 2', NO_TIME = /^No automatically applicable improving empty slot is visible/;
const analysed = asked => asked.map(one => one.body.placement_id);
const box = h => [h.$('.tws-guided-resolver')?.classList[1], h.$('.tws-guided-detail')?.textContent];
const BUILDING = ['loading', 'Building a guided fix...'];
const steps = h => texts(h, '.tws-guided-steps span')[0];
const marks = h => h.d.querySelectorAll('.tws-pane .cell[data-slot-assist-key]').length;
const moves = h => h.sent.filter(([url]) => url.endsWith('/move/')).map(([url, body]) => [Number(url.match(/\d+/)[0]), body.day, body.start_time]);
const fix = async (h, action = FIX) => {
  await h.tab('issues');
  await h.click([...h.d.querySelectorAll('.tws-builder-action')].find(one => one.textContent.includes(action)));
};

for (const [how, answer] of [['is back', ANALYSED], ['has failed', NO_ANSWER]]) {
  test(`guided fix: the time is offered once the analysis of its class ${how}, and can be applied at once`, async t => {
    const h = await page(t);
    const analyses = h.hold(/\/repair\/analyse\/$/);
    await fix(h);
    assert.deepEqual([box(h), analysed(analyses)], [BUILDING, [10]]);
    // The check stays strict: nothing is safe during an analysis.
    const { candidate } = h.RP.builder.resolver;
    assert.equal(h.w.candidateIsValidatedSafe(candidate), false);

    analyses[0].give(answer);
    await h.rest();
    assert.equal(h.w.candidateIsValidatedSafe(candidate), true);
    assert.deepEqual([box(h)[0], steps(h), analyses.length], ['ready', '1Select CS112 S1', 1]);
    await h.click('#twsApplyGuidedFix');
    assert.deepEqual([moves(h), h.notices.at(-1)], [[[10, 'MON', '10:30']], 'Guided fix applied']);
  });
}

test('guided fix: with no time to offer it says so, and the table shows the times of the class', async t => {
  const h = await page(t);
  h.on(/\/slot-candidates\/$/, { candidates: [] });
  const analyses = h.hold(/\/repair\/analyse\/$/);
  await fix(h);
  assert.equal(box(h)[0], 'warn');
  assert.match(box(h)[1], NO_TIME);
  assert.deepEqual([h.S.selectedPlacementId, analysed(analyses), marks(h) > 10], [10, [10], true]);
});

test('guided fix: the second class of the clash moves when only that one has a time', async t => {
  const h = await page(t);
  h.on(/\/placements\/10\/slot-candidates\/$/, { candidates: [] });
  const analyses = h.hold(/\/repair\/analyse\/$/);
  await fix(h);
  assert.deepEqual([h.S.selectedPlacementId, analysed(analyses), box(h)], [12, [12], BUILDING]);
  await giveAll(h, analyses, ANALYSED);
  assert.deepEqual([box(h)[0], steps(h)], ['ready', '1Select CS163 S1']);
});

for (const [read, held, candidates] of [
  ['its times are read', /\/placements\/10\/slot-candidates\/$/, QUICK_TIMES],
  ['the best time is judged', /\/placements\/10\/student-outcome-candidates\/$/, TIMES],
]) {
  test(`guided fix: a class pressed while ${read} stays the selected one, and its analysis counts`, async t => {
    const h = await page(t);
    h.on(/\/placements\/12\/slot-candidates\/$/, { candidates: [] });
    const reads = h.hold(held), analyses = h.hold(/\/repair\/analyse\/$/);
    await fix(h);
    assert.deepEqual([box(h), h.S.selectedPlacementId, analyses.length], [BUILDING, 10, 0]);
    await h.click(h.card(12));
    await giveAll(h, reads, { ok: true, candidates });
    assert.deepEqual([box(h), analysed(analyses)], [BUILDING, [12]]);
    await giveAll(h, analyses, ANALYSED);
    assert.deepEqual([box(h)[0], h.S.selectedPlacementId, steps(h)], ['ready', 12, '1Select CS112 S1']);

    // The class pressed once more: its new analysis comes first, then the same move.
    await h.click(h.card(12));
    assert.deepEqual([box(h), analysed(analyses)], [BUILDING, [12]]);
    await giveAll(h, analyses, ANALYSED);
    await h.click('#twsApplyGuidedFix');
    assert.deepEqual(moves(h), [[10, 'MON', '10:30']]);
  });
}

/* What a time does to the students: the second read of a class says it. */
const OUTCOMES = /\/placements\/(\d+)\/student-outcome-candidates\/$/;
const judgedFor = h => h.sent.flatMap(([url]) => OUTCOMES.exec(url)?.slice(1).map(Number) ?? []);

test('guided fix: of all times not refused yet the one that helps most is offered, never a blocked one', async t => {
  const h = await page(t);
  await h.tab('issues');
  h.on(/\/placements\/12\/slot-candidates\/$/, { candidates: [] });
  // Thursday at 16:00 is blocked on this timetable, and it has no 18:30.
  h.on(/\/placements\/10\/slot-candidates\/$/, { candidates: [...QUICK_TIMES, { ...QUICK_TIMES[0], day: 'THU', start: '16:00', end: '17:15' }, { ...QUICK_TIMES[0], start: '18:30', end: '19:45' }] });
  const judged = h.hold(OUTCOMES);
  await fix(h);
  assert.deepEqual(judged.map(({ found, body }) => [found[1], body.candidates.map(one => `${one.day} ${one.start}`)]),
    [['10', ['MON 10:30', 'WED 10:30', 'MON 14:30', 'TUE 14:30']]]);
  // Sent by POST, and still no change of the timetable.
  assert.equal(h.own('COPY_ACTIVITY.writes'), 0);
  // The best one of the quick read is worse for the students.
  const helps = { 'MON 10:30': outcome(1), 'MON 14:30': outcome(-9), 'TUE 14:30': outcome(-2) };
  await giveAll(h, judged, { ok: true, candidates: TIMES.map(row => ({ ...row, student_outcome: helps[`${row.day} ${row.start}`] || outcome(0) })) });
  assert.equal(box(h)[0], 'ready');
  await h.click('#twsApplyGuidedFix');
  assert.deepEqual(moves(h), [[10, 'MON', '14:30']]);
});

test('guided fix: the class that moves along is never put on a blocked time either', async t => {
  const h = await page(t);
  const guide = async () => { h.w.beginGuidedAction({ ...ACTIONS[1], placement_ids: [10] }); await h.rest(); };
  const goes = ({ body }) => body.candidates.map(one => [one, one.pair].map(at => at && `${at.day} ${at.start}`));
  const judged = h.hold(OUTCOMES);
  h.w.toggleRpanel(true);
  // A second section of the course moves along, beside the first.
  Object.assign(h.w.findPlacement(13).placement, { course_code: 'CS112', section: 'S2' });
  await guide();
  assert.deepEqual(judged.splice(0).map(goes), [[['MON 10:30', 'MON 09:00'], ['WED 10:30', 'WED 09:00'], ['TUE 14:30', 'TUE 16:00']]]);
  h.S.scenarioMeta.blocked_slots = [{ day: 'TUE', start: '16:00' }, { day: 'MON', start: '09:00' }];
  await guide();
  assert.deepEqual(judged.map(goes), [[['WED 10:30', 'WED 09:00']]]);
});

// Monday at 10:30, the time both offer, is blocked by hand.
const block = async h => {
  h.on(/\/blocked-slots\/$/, (_h, _found, body) => ({ ok: true, blocked: true, occupied: 0, changed: true, blocked_slots: [body] }));
  await h.w.doToggleBlockedSlot('MON', '10:30');
  await h.rest();
};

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
  await block(h);
  await pressed({}, 'the target slot is no longer empty');
});

test('fix queue: a time blocked since it was offered is not taken', async t => {
  const h = await page(t);
  await h.tab('issues');
  await block(h);
  h.notices.length = 0;
  await h.click('.tws-fix-apply');
  assert.deepEqual([moves(h), h.notices], [[], ['Target slot is no longer empty. Recalculate the queue.']]);
});

test('guided fix: no move for a protected class, nor for an English one, which moves as a whole week', async t => {
  const h = await page(t);
  const guide = async (...ids) => { h.w.beginGuidedAction({ ...ACTIONS[1], placement_ids: ids }); await h.rest(); return [box(h)[0], steps(h)]; };
  h.w.toggleRpanel(true);
  h.w.findPlacement(10).placement.is_locked = true;
  assert.deepEqual(await guide(10, 12), ['ready', '1Select CS163 S1']);
  assert.deepEqual(await guide(10), ['warn', undefined]);
  assert.deepEqual(await guide(15), ['warn', undefined]);
});

for (const [how, meta] of [['published', { status: 'published' }], ['open to view only', { can_edit: false }]]) {
  test(`a timetable that is ${how}: no move is offered, and nobody is told so for each class`, async t => {
    const h = await page(t);
    Object.assign(h.S.scenarioMeta, meta);
    await h.tab('issues');
    assert.deepEqual([queue(h), judgedFor(h)], [['0', 'No improving move to an empty visible slot right now.'], []]);
    await fix(h);
    assert.deepEqual([box(h)[0], h.notices], ['warn', []]);
  });
}

test('guided fix: what was offered on the table before goes at the press', async t => {
  const h = await page(t);
  const reads = h.hold(/\/slot-candidates\/$/);
  const offered = () => [marks(h) > 0, h.S.createAssist.active];
  await h.click(h.card(11));
  assert.deepEqual(offered(), [true, false]);
  await fix(h);
  assert.deepEqual([box(h), offered()], [BUILDING, [false, false]]);
  await giveAll(h, reads, { candidates: [] });

  h.w.toggleSidebar(true);
  await h.rest();
  await h.click('.tws-sec-item[data-code="GS104"]');
  assert.deepEqual(offered(), [false, true]);
  await fix(h);
  assert.deepEqual([box(h), offered()], [BUILDING, [false, false]]);
});

test('guided fix: a room waits for no analysis and asks for none', async t => {
  const h = await page(t);
  const analyses = h.hold(/\/repair\/analyse\/$/);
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
  assert.deepEqual([box(h)[0], analyses.length], ['warn', 0]);
});

test('an analysis that comes back leaves the open tab alone where no guided fix waits for it', async t => {
  const h = await page(t);
  const analyses = h.hold(/\/repair\/analyse\/$/);
  await fix(h);
  await giveAll(h, analyses, ANALYSED);
  // Not a class of the action.
  await h.click(h.card(11));
  const field = h.$('.tws-sel-field');
  assert.deepEqual([box(h)[0], analysed(analyses)], [undefined, [11]]);
  await giveAll(h, analyses, ANALYSED);
  assert.deepEqual([side(h), h.$('.tws-sel-field') === field], [['selection', 'selection'], true]);
});

/* The queue of moves on the tab Issues. */
const queue = h => [h.$('#twsFixQueueCount').textContent, h.$('#twsFixQueueBody .tws-fix-empty')?.textContent ?? texts(h, '.tws-fix-card').length];
const WORKING = ['...', 'Calculating best moves...'];

for (const [how, answer] of [['is back', ANALYSED], ['has failed', NO_ANSWER]]) {
  test(`fix queue: it answers once the analysis of the selected class ${how}`, async t => {
    const h = await page(t);
    const analyses = h.hold(/\/repair\/analyse\/$/);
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
    assert.deepEqual(queue(h), ['4', 4]);
  });
}

test('fix queue: opened again it asks only for the class that had no answer', async t => {
  const h = await page(t);
  h.on(/\/placements\/12\/student-outcome-candidates\/$/, NO_ANSWER);
  await h.tab('issues');
  assert.deepEqual([queue(h), judgedFor(h)], [['3', 3], [10, 12, 21, 40]]);
  h.answers.shift();
  await h.tab('capacity');
  await h.tab('issues');
  assert.deepEqual([queue(h), judgedFor(h).slice(4)], [['4', 4], [12]]);
});

test('fix queue: a class no longer on the tables is passed over', async t => {
  const h = await page(t);
  const first = h.hold(/\/placements\/10\/slot-candidates\/$/);
  await h.tab('issues');
  h.w.setPaneBoard(0, 4);
  await h.rest();
  await giveAll(h, first, { candidates: [] });
  assert.deepEqual([queue(h), judgedFor(h)], [['1', 1], [40]]);
});

test('fix queue: left while it waits, it writes nothing', async t => {
  const h = await page(t);
  h.on(/\/slot-candidates\/$/, { candidates: [] });
  const analyses = h.hold(/\/repair\/analyse\/$/);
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
  const analyses = h.hold(/\/repair\/analyse\/$/), judged = h.hold(/\/student-outcome-candidates\/$/);
  await h.tab('issues');
  assert.deepEqual([queue(h), judged.length], [WORKING, 1]);
  await h.click(h.card(11));
  h.answers.shift();
  await giveAll(h, judged, { ok: true, candidates: TIMES });
  assert.deepEqual([side(h), queue(h), analysed(analyses)], [['issues', 'issues'], WORKING, [11]]);
  await giveAll(h, analyses, ANALYSED);
  assert.deepEqual(queue(h), ['4', 4]);
});

test('fix queue: Apply waits while the class just previewed is being analysed', async t => {
  const h = await page(t);
  const analyses = h.hold(/\/repair\/analyse\/$/);
  await h.tab('issues');
  const apply = () => [...h.d.querySelectorAll('.tws-fix-apply')].map(one => [one.disabled, one.getAttribute('title')]);
  assert.deepEqual(apply(), Array(4).fill([false, null]));
  await h.click('.tws-fix-preview');
  assert.deepEqual(apply(), Array(4).fill([true, 'Exact student repair is running']));
  await giveAll(h, analyses, ANALYSED);
  assert.deepEqual(apply(), Array(4).fill([false, null]));
  await h.click('.tws-fix-apply');
  assert.equal(moves(h).length, 1);
});

test('students: a course name that is cut has it whole in its tooltip', async t => {
  const h = await page(t);
  await h.tab('students');
  const names = [...h.d.querySelectorAll('.tws-blocker-title span')].map(one => [one.title, one.textContent]);
  assert.deepEqual(names, [['DISCRETE STRUCTURES', 'DISCRETE STRUCTURES'], ['PROGRAM ELECTIVE COURSE I', 'PROGRAM ELECTIVE COURSE I']]);
});
