'use strict';
/* A suggested move that the exact analysis could not judge is made all the same, and the page
   says so: on its offer, as soon as it knows, with the notice that the move is made, and then
   above the tabs Issues and Selection until the timetable changes. With the reason, where the
   server's answer says something to a planner; never the answer itself. One that the analysis
   has judged, now or before, has no such note.
   On the whole page, against the pretend server (split-page-server.cjs). */
const assert = require('node:assert/strict');
const { test } = require('node:test');
const { ACTIONS, answerTo, NO_ANSWER, placed } = require('./split-page-server.cjs');
const { ANALYSE, ANALYSED, analysis, box, BUILDING, fix, giveAll, helping, moves, NO_ROOM, NOTHING, notSolved, offer, OFFERED, only10, outcomesOf, page, ROOM_TAKEN, texts } = require('./split-offers.cjs');

const FULL = 'This move could not be fully checked', FULL_AR = 'تعذّر فحص هذه النقلة فحصاً كاملاً';
const SAID = {
  en: {
    moved: { 'MON 10:30': 'Applied CS112 S1 to MON 10:30-11:45', 'TUE 14:30': 'Applied CS112 S1 to TUE 14:30-15:45' }, fixed: 'Guided fix applied',
    students: `${FULL}: too many students are affected.`, time: `${FULL}: time ran out.`, room: `${FULL}: no clean room is available.`, none: `${FULL}.`,
  },
  ar: {
    moved: { 'MON 10:30': 'نُقلت CS112 S1 إلى الاثنين 10:30–11:45', 'TUE 14:30': 'نُقلت CS112 S1 إلى الثلاثاء 14:30–15:45' }, fixed: 'طُبِّق الحل الموجَّه',
    students: `${FULL_AR}: الطلاب المتأثرون أكثر من حد الحساب.`, time: `${FULL_AR}: انتهى الوقت.`, room: `${FULL_AR}: لا توجد قاعة متاحة بلا تعارض.`, none: `${FULL_AR}.`,
  },
};
// What the server may answer about a time instead of a verdict, and the reason that is said.
const NOT_JUDGED = [
  [notSolved('too_large'), 'students'], [notSolved('unknown'), 'time'], [NO_ROOM, 'room'], [notSolved('SOMETHING_NEW'), 'none'],
  [notSolved('budget_exhausted'), 'time'], [ROOM_TAKEN, 'room'], [notSolved('data_unavailable'), 'none'], [{ exact: { enabled: false }, solver_status: 'not_run' }, 'none'],
];
// About both times of the class.
const about = found => analysis({ 'MON 10:30': found, 'TUE 14:30': found });
const TOO_LATE = about(notSolved('unknown'));

const MARKS = new RegExp(`[${String.fromCharCode(0x2066, 0x2069)}]`, 'g');
const plain = text => text.replace(MARKS, '');
const lines = h => texts(h, '#twsRpanelBody .tws-unjudged').map(plain);
const strip = h => texts(h, '#twsUnjudgedMove').map(plain).join();
const told = h => h.told.at(-1).map(plain);
const guide = async (h, action = ACTIONS[1]) => { h.w.beginGuidedAction(action); await h.rest(); };
/* Presses it: the move is made, and its note is there, in the notice (which has `notice` as its
   first line) and above the tab. Moved, the class has its other time to go to. */
const press = async (h, button, why, { said = SAID.en, notice } = {}) => {
  await h.click(button);
  const [id, ...time] = moves(h).at(-1), moved = said.moved[time.join(' ')];
  assert.deepEqual([id, told(h), strip(h)], [10, ['warning', notice || moved, said[why]], `${moved} ${said[why]}`]);
};

/* On the table: pressed twice (the first press shows what the move would mean), or dragged there. The
   keyboard puts a class down as a drag does (timetable-split-keys.test.cjs). */
const cellAt = (h, day, start) => h.$(`.tws-pane .cell[data-day="${day}"][data-start="${start}"]`);
const pressed = async (h, _id, day, start) => { for (const _ of [1, 2]) await h.click(cellAt(h, day, start)); };
const dragged = async (h, id, day, start) => {
  const data = {}, dataTransfer = { setData: (type, text) => { data[type] = text; }, getData: type => data[type] };
  const fire = (type, node) => node.dispatchEvent(Object.assign(new h.w.Event(type, { bubbles: true, cancelable: true }), { dataTransfer }));
  const card = h.card(id);
  fire('dragstart', card);
  await h.rest();
  fire('drop', cellAt(h, day, start));
  fire('dragend', card);
  await h.rest();
};
// The moves that it sends, and what the page says then.
const madeBy = async (h, make) => { const before = moves(h).length; await make(); return [moves(h).slice(before), told(h), strip(h)]; };
const noteOf = time => `${SAID.en.moved[time]} ${SAID.en.time}`;

for (const [language, said] of Object.entries(SAID)) {
  test(`${language}: a move that could not be fully checked is made, and before and after it the page says so, and why`, async t => {
    const h = await page(t, language);
    only10(h);
    await h.tab('issues');
    // Every answer once, and each reason in both places and languages.
    const answers = language === 'en' ? NOT_JUDGED : NOT_JUDGED.slice(0, 4);
    for (const [found, why] of answers) {
      h.on(ANALYSE, about(found));
      // Its class has not been analysed since the last move.
      assert.deepEqual(lines(h), ['']);
      await h.click('.tws-fix-preview');
      assert.deepEqual(lines(h), [said[why]]);
      await press(h, '.tws-fix-apply', why, { said });
    }
    for (const [found, why] of NOT_JUDGED.slice(0, 4)) {
      h.on(ANALYSE, about(found));
      await guide(h);
      assert.deepEqual([lines(h), strip(h)], [[said[why]], '']);
      await press(h, '#twsApplyGuidedFix', why, { said, notice: said.fixed });
    }
    assert.equal(moves(h).length, answers.length + 4);
  });
}

test('a move that was fully checked has no note, not even when a later analysis of it could not judge it', async t => {
  const h = await page(t);
  only10(h);
  const without = notices => assert.deepEqual([lines(h), strip(h), h.told], [[''], '', notices]);
  await h.tab('issues');
  for (const answer of [ANALYSED, TOO_LATE]) {
    h.on(ANALYSE, answer);
    await h.click('.tws-fix-preview');
    without([]);
  }
  await h.click('.tws-fix-apply');
  without([['success', SAID.en.moved['MON 10:30']]]);
  h.told.length = 0;
  h.on(ANALYSE, ANALYSED);
  await guide(h);
  without([]);
  h.on(ANALYSE, TOO_LATE);
  await h.click(h.card(10));
  without([]);
  await h.click('#twsApplyGuidedFix');
  assert.deepEqual([moves(h).length, lines(h), strip(h), h.told], [2, [], '', [['success', SAID.en.fixed]]]);
});

test('each offer of the queue has a line of its own, about its class and its time', async t => {
  const h = await page(t);
  only10(h);
  h.on(outcomesOf(12), helping({ 'MON 10:30': 3 }));
  // Judged is the time that the first class is offered, but not its other one, nor the same time for the second class.
  h.on(ANALYSE, (...asked) => (asked[2].placement_id === 10 ? analysis({ 'TUE 14:30': notSolved('unknown') }) : about(notSolved('too_large')))(...asked));
  await h.tab('issues');
  for (const one of [0, 1]) await h.click(h.d.querySelectorAll('.tws-fix-preview')[one]);
  assert.deepEqual([texts(h, '.tws-fix-main b'), lines(h)], [['CS112 S1', 'CS163 S1'], ['', SAID.en.students]]);
});

test('of two analyses that could not judge a move the last one counts, and none after a change', async t => {
  const h = await page(t);
  only10(h);
  await h.tab('issues');
  const look = async found => { h.on(ANALYSE, about(found)); await h.click('.tws-fix-preview'); return lines(h); };
  assert.deepEqual([await look(notSolved('unknown')), await look(notSolved('too_large'))], [[SAID.en.time], [SAID.en.students]]);
  await h.tab('issues');
  assert.deepEqual(lines(h), [SAID.en.students]);
  // Also when the list is not drawn anew: another plan on the lens, or a write that has failed.
  await h.click('#twsPlanLens [data-plan="AI"]');
  assert.deepEqual([lines(h), await look(notSolved('unknown'))], [[''], [SAID.en.time]]);
  h.on(/\/mapping\/set\/$/, NO_ANSWER);
  await h.w.api('/ops/electives/mapping/set/', { method: 'POST', body: '{}' });
  assert.deepEqual(lines(h), ['']);
});

test('guided fix: the note is about the class that is offered, also with the other one selected, and the next one has its own', async t => {
  const h = await page(t);
  h.on(outcomesOf(10), helping({ 'MON 10:30': 9 }));
  h.on(outcomesOf(12), helping({ 'MON 10:30': 1 }));
  // Only the first class has too many students.
  h.on(ANALYSE, (...asked) => (asked[2].placement_id === 10 ? about(notSolved('too_large')) : ANALYSED)(...asked));
  await fix(h);
  assert.deepEqual([offer(h), lines(h)], [OFFERED, [SAID.en.students]]);
  await h.click(h.card(12));
  assert.deepEqual([h.S.selectedPlacementId, offer(h), lines(h)], [12, OFFERED, [SAID.en.students]]);
  // Without a time to offer it makes way for the second class, at the same time.
  h.on(outcomesOf(10), NOTHING);
  h.RP.fixQueue.cache = {};
  await fix(h);
  assert.deepEqual([offer(h), lines(h)], [['ready', 'CS163 S1', 'MON 10:30-11:45'], ['']]);
});

test('a move whose class is first analysed at the press has its note, also with another class selected', async t => {
  const h = await page(t);
  only10(h);
  h.on(ANALYSE, TOO_LATE);
  await h.tab('issues');
  await press(h, '.tws-fix-apply', 'time');
  h.on(ANALYSE, NO_ANSWER);
  await guide(h);
  assert.deepEqual([box(h)[0], lines(h)], ['ready', ['']]);
  h.answers.shift();
  h.S.selectedPlacementId = 12;
  await press(h, '#twsApplyGuidedFix', 'time', { notice: SAID.en.fixed });
  assert.equal(h.S.selectedPlacementId, 12);
});

test('a suggested move that is made on the table has its note as well, and no other one', async t => {
  const h = await page(t);
  only10(h);
  h.on(ANALYSE, TOO_LATE);
  // The time that is offered says "Confirm" there: one press is enough.
  const confirm = () => h.click('.tws-pane .cell.assist-preview');
  const back = async () => { await h.w.doUndo(); await h.rest(); };
  // Not offered, though the analysis could not judge it either. (The queue has not been drawn yet.)
  await h.tab('selection');
  for (const moved of [pressed, dragged]) {
    await guide(h);
    assert.deepEqual([offer(h), lines(h)], [OFFERED, [SAID.en.time]]);
    assert.deepEqual(await madeBy(h, () => moved(h, 10, 'TUE', '14:30')), [[[10, 'TUE', '14:30']], ['success', 'Moved'], '']);
    await back();
  }
  for (const make of [confirm, () => dragged(h, 10, 'MON', '10:30')]) {
    await guide(h);
    assert.deepEqual(await madeBy(h, make), [[[10, 'MON', '10:30']], ['warning', 'Moved', SAID.en.time], noteOf('MON 10:30')]);
    await back();
  }
  await h.tab('issues');
  await h.click('.tws-fix-preview');
  h.validation = { critical_count: 1 };
  assert.deepEqual(await madeBy(h, confirm), [[[10, 'MON', '10:30']], ['warning', 'Moved with 1 conflict(s)', SAID.en.time], noteOf('MON 10:30')]);
  // Offered to this class, but not to the other one that goes there.
  h.validation = {};
  await h.tab('issues');
  assert.match(texts(h, '.tws-fix-main').join(), /^\S+ CS112 S1 TUE 14:30-15:45$/);
  await h.click(h.card(12));
  assert.deepEqual(await madeBy(h, () => pressed(h, 12, 'TUE', '14:30')), [[[12, 'TUE', '14:30']], ['success', 'Moved'], '']);
  // A guided fix may also offer a room, and no time.
  await guide(h, ACTIONS[4]);
  await h.click(h.card(14));
  assert.equal(box(h)[0], 'ready');
  assert.deepEqual(await madeBy(h, () => pressed(h, 14, 'THU', '14:45')), [[[14, 'THU', '14:45']], ['success', 'Moved'], '']);
});

test('two sections that move together have the note of the one that is suggested', async t => {
  const h = await page(t);
  only10(h);
  h.on(ANALYSE, TOO_LATE);
  // Chosen on the table, a class takes another section of its course along, to the time beside it.
  Object.assign(placed(h, 12), { course_code: 'CS112', section: 'S2' });
  await h.w.loadAndRenderPane(0);
  const together = async () => {
    await h.tab('issues');
    assert.match(texts(h, '.tws-fix-main').join(), /^\S+ CS112 S1 MON 10:30-11:45$/);
    await h.click(h.card(10));
    return madeBy(h, () => pressed(h, 10, 'MON', '10:30'));
  };
  const BOTH = [[10, 'MON', '10:30'], [12, 'MON', '09:00']];
  // The second one is refused: the first one is taken back, and nothing is left to say of it.
  h.on(/\/placements\/12\/move\/$/, NO_ANSWER);
  assert.deepEqual(await together(), [[...BOTH, [10, 'SUN', '09:00']], ['error', 'Bundle move failed; first section was restored.'], '']);
  h.answers.shift();
  assert.deepEqual(await together(), [BOTH, ['warning', 'Bundled back-to-back move: CS112 S1 + CS112 S2', SAID.en.time], noteOf('MON 10:30')]);
});

// Moves of the queue, each with its note.
const noted = async t => {
  const h = await page(t);
  only10(h);
  h.on(ANALYSE, TOO_LATE);
  await h.tab('issues');
  return Object.assign(h, { move: () => press(h, '.tws-fix-apply', 'time') });
};
const byHand = h => h.w.movePlacementToSlot({ placementId: 13, targetPaneIdx: 0, sourcePaneIdx: 0, day: 'THU', start: '14:30', end: '15:45' });

test('the note stays on Issues and Selection, but not beside another guided fix', async t => {
  const h = await noted(t);
  await h.move();
  const note = strip(h), on = async tab => { await h.tab(tab); return strip(h); };
  for (const [tab, text] of [['students', ''], ['selection', note], ['capacity', ''], ['repair', ''], ['issues', note]]) assert.equal(await on(tab), text, tab);
  h.w.toggleRpanel(false);
  h.w.toggleRpanel(true);
  await h.click('#twsPlanLens [data-plan="AI"]');
  assert.equal(strip(h), note);
  // It gives way only to one that has a move to offer.
  h.on(ANALYSE, ANALYSED);
  const another = { ...ACTIONS[1], placement_ids: [13] };
  h.on(outcomesOf(13), NOTHING);
  await guide(h, another);
  assert.deepEqual([box(h)[0], strip(h)], ['warn', note]);
  h.RP.fixQueue.cache = {};
  const times = h.hold(outcomesOf(13));
  await guide(h, another);
  assert.deepEqual([box(h), strip(h)], [BUILDING, note]);
  await giveAll(h, times, helping({ 'WED 14:30': 3 }));
  assert.deepEqual([box(h)[0], lines(h), strip(h)], ['ready', [''], '']);
  // With the last issue the queue is gone, but not the note.
  h.on(/\/conflicts\/$/, {});
  for (const pane of [0, 1]) await h.w.loadAndRenderPane(pane);
  assert.deepEqual([await on('issues'), h.$('#twsFixQueueBody')], [note, null]);
});

test('the note goes with the next change of the timetable, and does not come back', async t => {
  const h = await noted(t);
  await h.move();
  // One that the server refuses is none, nor is a search, though that is sent by POST as well.
  h.on(/\/placements\/13\/move\/$/, NO_ANSWER);
  const note = strip(h);
  await byHand(h);
  await h.w.api('/ops/tw/repair/global-plan/', { method: 'POST', body: '{}', _search: true });
  assert.equal(strip(h), note);
  h.answers.shift();
  // At once, though the tables are still being read.
  const reads = h.hold(/\/boards\/\d+\/$/);
  byHand(h);
  await h.rest();
  assert.deepEqual([reads.length > 0, strip(h)], [true, '']);
  h.answers.shift();
  while (reads.length) { reads.splice(0).forEach(one => one.give(answerTo(h, one.found.input, {}))); await h.rest(); }
  for (const [what, change] of [
    ['undo', () => h.w.doUndo()], ['another class locked', () => h.w.doToggleLock(13, 0)],
    ['a change elsewhere', () => h.w.api('/ops/electives/mapping/set/', { method: 'POST', body: '{}' })], ['a timetable opened', () => h.w.loadSplitScenario()],
  ]) {
    await h.tab('issues');
    assert.equal(strip(h), '', `before ${what}`);
    await h.move();
    const { day } = placed(h, 10);
    await change();
    await h.rest();
    assert.equal(strip(h), '', what);
    if (what !== 'undo') continue;
    await h.w.doRedo();
    await h.rest();
    assert.deepEqual([placed(h, 10).day, strip(h)], [day, ''], 'redo');
  }
});

test('the note is there only while its class stands where it was moved to', async t => {
  const h = await noted(t);
  await h.move();
  const note = strip(h), read = async () => { await h.w.loadAndRenderPane(0); return strip(h); };
  // Changed by someone else, and seen as soon as the table is read again.
  const own = placed(h, 10), { day, start_time } = own;
  for (const other of [{ day: 'TUE' }, { start_time: '14:30' }]) {
    Object.assign(own, other);
    assert.equal(await read(), '', JSON.stringify(other));
    Object.assign(own, { day, start_time });
    assert.equal(await read(), note);
  }
  h.placements[2].splice(h.placements[2].indexOf(own), 1);
  assert.equal(await read(), '', 'taken away');
});

test('a change made while the tables are read after the move is newer than its note', async t => {
  const h = await noted(t);
  const reads = h.hold(/\/boards\/\d+\/$/);
  await h.click('.tws-fix-apply');
  byHand(h);
  await h.rest();
  assert.deepEqual(moves(h).map(([id]) => id), [10, 13]);
  h.answers.shift();
  while (reads.length) { reads.splice(0).forEach(one => one.give(answerTo(h, one.found.input, {}))); await h.rest(); }
  assert.deepEqual([placed(h, 10).day, strip(h)], ['MON', '']);
});
