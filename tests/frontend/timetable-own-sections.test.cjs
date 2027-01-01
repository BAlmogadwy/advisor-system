'use strict';
/* A timetable of several departments, open to somebody of one of them (`can_edit: false`,
   `edit_departments`): both workspace pages let a head of department change the sections of
   their own department, and nothing else; what is held back says why, in both languages.
   The server's side: tests/test_access_departments.py. A timetable that is only for
   viewing: timetable-view-only.test.cjs. */
const assert = require('node:assert/strict');
const { test } = require('node:test');
const { JSDOM } = require('jsdom');
const classic = require('./timetable-classic-harness.cjs');
const split = require('./split-page-harness.cjs');
const { read } = require('./student-groups-harness.cjs');
const { BUDGET, SCENARIO } = require('./split-page-server.cjs');

const plain = text => text.replace(/[\u2066-\u2069]/g, '').replace(/\s+/g, ' ').trim();
const MINE = { code: 'CS', short: 'CS', name: 'Computer Science', name_ar: 'علوم الحاسب', programmes: ['CS'] };
const THEIRS = { code: 'AIDS', short: 'AI/DS', name: 'Artificial Intelligence and Data Science', name_ar: 'الذكاء الاصطناعي وعلوم البيانات', programmes: ['AI', 'DS'] };
const WHY = ['In this timetable you can change the sections of your own department only.', 'يمكنك في هذا الجدول تعديل شعب قسمك فقط.'];
const VIEW = ['You can view this timetable. Your roles do not include changing it.', 'يمكنك عرض هذا الجدول، ولا تشمل أدوارك تعديله.'];
const LANGUAGES = [['en', 0], ['ar', 1]];
const PAGES = [['classic', classic, 'tw'], ['split', split, 'tws']];
const [OWN, OTHER] = [10, 13];
const COURSES = BUDGET.map(row => (row.course_code === 'CS163'
  ? { ...row, next_section_labels: ['S2', 'S3'], next_section_departments: [THEIRS, MINE] }
  : { ...row, next_section_departments: (row.next_section_labels || []).map(() => THEIRS) }));
/* The English class of Term 2 meets four times: 15 to 18. */
const ENGLISH = [15, 16, 17, 18];
/* CS112 S2, on the board of S1 (class 10) where a test asks for it (`second`). */
const SECOND = 22;

/* The page as a head of `departments` has it: the classes in `mine` (CS112 S1) are of CS and
   every other of AI/DS; of the sections of CS163 still to place S2 is of AI/DS and S3 of CS. */
async function page(t, kind, language, { departments = ['CS'], mine = [10, 11], budget = COURSES, second = false } = {}) {
  const h = await kind.open(language);
  t.after(() => { h.w.close(); assert.deepEqual(h.errors, []); });
  if (second) h.placements[2].push({ ...h.placements[2][0], id: SECOND, term_section_id: 122, section: 'S2', day: 'WED', start_time: '10:30', end_time: '11:45', meetings: [] });
  Object.values(h.placements).flat().forEach(row => Object.assign(row, { department: mine.includes(row.id) ? MINE : THEIRS, preferred_programme: '', preferred_programme_editable: true }));
  h.on(/\/budget\/$/, (_h, _found, body) => ({ ok: true, budget, departments: [THEIRS, MINE], sent: body }));
  h.on(/\/boards\/\d+\/unplaced\/$/, { ok: true, count: 2, unplaced: [['CS240', MINE], ['AI240', THEIRS]].map(([code, department], i) => (
    { term_section_id: 190 + i, course_code: code, course_name: code, course_key: `${code}::X`, section: 'S1', meetings: [], programs: [], department })) });
  h.on(/^\/ops\/tw\/scenarios\/1\/$/, { scenario: { ...SCENARIO, can_edit: false, edit_departments: departments }, active_job: null });
  await h.w.onScenarioChange(...(kind === classic ? ['2'] : []));
  await h.rest();
  if (kind === split) { h.w.toggleSidebar(true); await h.rest(); }
  Object.assign(h, { off: selector => h.$(selector).disabled, moves: id => h.card(id).getAttribute('draggable') === 'true',
    look: async id => { if (kind === classic) await h.pick(id); else { await h.click(h.card(id)); await h.tab('selection'); } } });
  h.sent.length = h.notices.length = 0;
  return h;
}
const sentTo = (h, address) => h.sent.filter(([url]) => address.test(url)).map(([url, body]) => [url, body]);
/* A drag event of the page, with what is carried. */
function drag(h, node, kind, carried = {}) {
  const held = { 'text/plain': JSON.stringify(carried) };
  const event = Object.assign(new h.w.Event(kind, { bubbles: true, cancelable: true }), { clientX: 0, clientY: 0,
    dataTransfer: { getData: type => held[type], setData: (type, value) => { held[type] = value; } } });
  node.dispatchEvent(event);
  return event.defaultPrevented;
}

for (const [language, at] of LANGUAGES) {
  for (const [name, kind, prefix] of PAGES) {
    test(`${name}: the mark beside the name says what may be changed (${language})`, async t => {
      for (const [departments, said] of [[['CS'], ['Your sections only', 'شعب قسمك فقط']], [[], ['View only', 'عرض فقط']]]) {
        const h = await page(t, kind, language, { departments });
        const chip = h.$(`#${prefix}ViewOnly`);
        assert.deepEqual([chip.hidden, chip.textContent], [false, said[at]]);
        h.on(/^\/ops\/tw\/scenarios\/1\/$/, { scenario: SCENARIO, active_job: null });
        await h.w.onScenarioChange();
        await h.rest();
        assert.equal(chip.hidden, true);
      }
    });

    test(`${name}: a class of the own department moves, any other stays (${language})`, async t => {
      const h = await page(t, kind, language);
      assert.deepEqual([OWN, 11, 12, OTHER].map(h.moves), [true, true, false, false]);
      const viewer = await page(t, kind, language, { departments: [] });
      assert.deepEqual([OWN, OTHER].map(viewer.moves), [false, false]);
    });

    test(`${name}: lock and remove are for the own classes, and say why for the others (${language})`, async t => {
      const h = await page(t, kind, language);
      const buttons = kind === classic ? ['[data-focus-key="lock"]', '[data-focus-key="remove"]'] : ['[data-protect="section"]'];
      await h.look(OTHER);
      assert.deepEqual(buttons.map(h.off), buttons.map(() => true));
      assert.ok(plain(h.d.body.textContent).includes(WHY[at]));
      await (kind === classic ? h.w.toggleLock(OTHER) : h.w.doToggleLock(OTHER, 0));
      // Not waited for: a removal that is not refused asks first.
      void (kind === classic ? h.w.removePlacement(OTHER) : h.w.doRemove(OTHER, 0));
      await h.rest();
      assert.deepEqual(sentTo(h, /\/(?:lock|remove)\/$/), []);

      await h.look(OWN);
      assert.deepEqual(buttons.map(h.off), buttons.map(() => false));
      // An `onclick` of the page's HTML is not run here.
      await (kind === classic ? h.w.toggleLock(OWN) : h.click(buttons[0]));
      await h.rest();
      assert.deepEqual(sentTo(h, /\/lock\/$/).map(([url]) => url), [`/ops/tw/placements/${OWN}/lock/`]);
    });

    test(`${name}: the own department's section is the one to place (${language})`, async t => {
      const h = await page(t, kind, language);
      const rows = [...h.d.querySelectorAll(kind === classic ? '#twSectionList [data-course="CS163"]' : '.tws-sec-item[data-code="CS163"]')];
      assert.deepEqual(rows.map(row => row.draggable), kind === classic ? [false, true] : [true]);
      const other = h.$(kind === classic ? '#twSectionList [data-course="GS104"]' : '.tws-sec-item[data-code="GS104"]');
      assert.equal(other.draggable, false);
      if (kind === split) {
        const course = h.SB.budget.find(row => row.course_code === 'CS163');
        const planned = h.w.createPayloadFromBudgetRow(course);
        assert.deepEqual([planned.section_label, planned.department.code, plain(rows[0].querySelector('.meta span').textContent).split(' ')[0]], ['S3', 'CS', 'CS']);
        h.S.scenarioMeta = SCENARIO;
        assert.equal(h.w.createPayloadFromBudgetRow(course).section_label, 'S2', 'the first one for whoever may place them all');
      }
    });

    test(`${name}: what is for the whole timetable stays off (${language})`, async t => {
      const h = await page(t, kind, language);
      const whole = kind === classic ? ['#twNewBoard', '#twSlotEdit', '#twPublish', '#twCopyScenario', '.tw-opt-item', '#twSlotSave']
        : ['#twsPublish', '#twsGlobalRepairPlan', '#twsNewBoard', '#twsSlots', '#twsBlockMode', '#twsOptimise', '#twsCopyScenario'];
      assert.deepEqual(whole.map(h.off), whole.map(() => true));
      assert.equal(h.off(`#${prefix}AddCourse`), false);
      assert.equal(h.$(kind === classic ? '.tw-block-toggle' : '.tws-block-toggle'), null);
    });

    test(`${name}: a head adds sections for the own department, and leaves the weekly meetings (${language})`, async t => {
      const h = await page(t, kind, language);
      await h.click(`#${prefix}AddCourse`);
      const form = h.d.querySelector('dialog[open] form');
      assert.ok(plain(form.textContent).includes(WHY[at]));
      const [course, department] = form.querySelectorAll('select');
      assert.deepEqual([...department.options].map(one => one.value), ['', 'CS']);
      const choice = BUDGET.find(row => row.meeting_pattern_choices?.length > 1) || BUDGET[1];
      course.value = choice.course_key;
      course.onchange();
      const words = [['Save weekly meetings', 'Use programme default'], ['حفظ اللقاءات الأسبوعية', 'استخدام افتراضي البرامج']][at];
      const saves = [...form.querySelectorAll('button')].filter(button => words.includes(button.textContent));
      assert.deepEqual(saves.map(button => button.hidden), [true, true]);
      department.value = 'CS';
      await form.onsubmit({ preventDefault() {} });
      await h.rest();
      const [[, body]] = sentTo(h, /\/budget\/$/);
      assert.deepEqual([body.course_key, body.department], [choice.course_key, 'CS']);
    });
  }

  test(`classic: every action on a class is refused for the others only (${language})`, async t => {
    const h = await page(t, classic, language);
    h.own('globalThis.__own = { cardActionRefusal, writeHold, viewOnlyScenario };');
    const { cardActionRefusal, writeHold, viewOnlyScenario } = h.w.__own;
    const [own, other] = [OWN, OTHER].map(id => h.w.TW.placements.find(row => row.id === id));
    for (const action of ['move', 'time', 'room', 'capacity', 'place']) {
      assert.equal(cardActionRefusal(action, own), '', action);
      assert.equal(cardActionRefusal(action, other).text, WHY[at], action);
    }
    assert.equal(writeHold(), '', 'a window of an own class saves');
    assert.deepEqual([viewOnlyScenario(), viewOnlyScenario({ department: null }), viewOnlyScenario(own)], [true, true, false]);
    const viewer = await page(t, classic, language, { departments: [] });
    viewer.own('globalThis.__own = { cardActionRefusal, writeHold };');
    assert.equal(viewer.w.__own.cardActionRefusal('move', own).text, VIEW[at]);
    assert.equal(viewer.w.__own.writeHold(), 'viewOnly');
  });

  test(`classic: an own class is dragged, dropped, and the move undone and done again (${language})`, async t => {
    const h = await page(t, classic, language);
    await h.click('#twLaneBar input[value="programme"]');
    assert.deepEqual([OWN, OTHER].map(id => drag(h, h.card(id), 'dragstart')), [false, true], 'picked up or held');
    const cell = h.$('#twGrid [data-day="THU"][data-start="14:30"]');
    const carried = { type: 'move', placement_id: OWN };
    assert.equal(drag(h, cell, 'dragover', carried), true);
    drag(h, cell, 'drop', carried);
    await h.rest();
    const moves = () => sentTo(h, /\/move\/$/).map(([url, body]) => [url, body.day, body.start_time]);
    assert.deepEqual(moves(), [[`/ops/tw/placements/${OWN}/move/`, 'THU', '14:30']]);
    assert.deepEqual(['#twUndo', '#twRedo'].map(h.off), [false, true]);
    await h.click('#twUndo');
    assert.deepEqual(moves()[1], [`/ops/tw/placements/${OWN}/move/`, 'SUN', '09:00']);
    assert.deepEqual(['#twUndo', '#twRedo'].map(h.off), [true, false]);
    await h.click('#twRedo');
    assert.deepEqual(moves()[2], moves()[0]);
  });

  test(`classic: the windows of an own class and of an own section save (${language})`, async t => {
    // The rooms the test's server knows are those of class 13.
    const h = await page(t, classic, language, { mine: [OWN, OTHER] });
    await h.click('#twLaneBar input[value="programme"]');
    const action = name => async () => { await h.pick(OWN); await h.click(`[data-tw-action="${name}"]`); };
    const windows = [['#twMoveCommit', 'twMoveChoice', () => h.key(OWN, 'M')], ['#twRoomAssign', 'twRoomChoice', () => h.key(OTHER, 'R')],
      ['#twGroupCommit', 'twGroupChoice', action('group')], ['#twLaneCommit', 'twLaneChoice', action('lane')],
      ['#twPlaceCommit', 'twPlaceChoice', () => h.click(h.d.querySelectorAll('#twSectionList [data-course="CS163"]')[1].querySelector('.tw-place-hint'))]];
    for (const [commit, choice, open] of windows) {
      await open();
      const free = [...h.d.querySelectorAll(`dialog[open] input[name="${choice}"]`)].filter(one => !one.checked && !one.disabled);
      await h.click(free.at(-1));
      assert.equal(h.off(commit), false, commit);
      await h.leave();
    }
  });

  test(`classic: an own class is removed; for one of the others nothing is asked (${language})`, async t => {
    const h = await page(t, classic, language);
    h.w.removePlacement(OTHER);
    await h.rest();
    assert.equal(h.said(), undefined);
    h.w.removePlacement(OWN);
    await h.rest();
    await h.agree();
    assert.deepEqual(sentTo(h, /\/remove\/$/).map(([url]) => url), [`/ops/tw/placements/${OWN}/remove/`]);
  });

  test(`classic: a board drawn again keeps the own classes movable (${language})`, async t => {
    const h = await page(t, classic, language);
    h.w.renderGrid();
    assert.deepEqual([OWN, 11, 12, OTHER].map(h.moves), [true, true, false, false]);
  });

  test(`classic: the programme mark of an own class only (${language})`, async t => {
    const h = await page(t, classic, language);
    for (const [id, off] of [[OTHER, true], [OWN, false]]) {
      await h.pick(id);
      assert.deepEqual([h.off('#twSelProgramme'), h.$('#twSelProgramme').hasAttribute('data-tw-hold')], [off, off], String(id));
      await h.w.saveWorkspaceProgrammeMark(id, 'AI');
      await h.rest();
      assert.deepEqual(sentTo(h, /\/programme-preference\/$/).map(([url]) => url), off ? [] : [`/ops/tw/placements/${OWN}/programme-preference/`]);
    }
  });

  test(`classic: the English class of the own department changes its pattern (${language})`, async t => {
    for (const [mine, own] of [[[10], false], [ENGLISH, true]]) {
      const h = await page(t, classic, language, { mine });
      const { patterns, identify } = h.w.TimetableMeetingPolicy;
      const now = identify(h.placements[2].filter(row => ENGLISH.includes(row.id)));
      const next = patterns.map(one => one.pattern_id).find(id => id !== now);
      h.on(/\/placements\/15\/slot-candidates\//, { ok: true, section_policy: { current_pattern_id: now }, candidates: patterns.map(({ pattern_id }) => ({ pattern_id })) });
      await h.pick(15);
      const button = h.$('[data-focus-key="pattern"]');
      assert.equal(button.disabled, !own);
      const why = h.d.getElementById(button.getAttribute('aria-describedby'));
      assert.equal(plain(why?.textContent || ''), own ? '' : WHY[at]);
      await h.key(15, 'M');
      const choice = h.$(`.tw-pattern-choice[data-pattern-id="${next}"]`);
      assert.equal(Boolean(choice), own);
      if (own) await h.click(choice);
      assert.deepEqual(sentTo(h, /\/switch-pattern\/$/).map(([, body]) => body.pattern_id), own ? [next] : []);
      assert.equal(h.notices.includes(WHY[at]), !own);
    }
  });

  test(`classic: an English section still to place is chosen by its own department (${language})`, async t => {
    for (const department of [THEIRS, MINE]) {
      const budget = COURSES.map(row => (row.course_code === 'ENG102' ? { ...row, next_section_labels: ['S2'], next_section_departments: [department] } : row));
      const h = await page(t, classic, language, { budget });
      const row = h.$('#twSectionList [data-course="ENG102"]');
      assert.equal(row.draggable, department === MINE);
      row.focus();
      row.dispatchEvent(new h.w.KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }));
      await h.rest();
      assert.equal(Boolean(h.$('.tw-pattern-dialog')), department === MINE);
      if (department === MINE) await h.click('.tw-pattern-cancel');
      else assert.ok([...h.d.querySelectorAll('[aria-live], [role="status"]')].some(one => plain(one.textContent) === WHY[at]));
    }
  });

  test(`classic: a row of the lists is dragged when it is of the own department (${language})`, async t => {
    const h = await page(t, classic, language);
    const rows = [...h.d.querySelectorAll('#twSectionList [data-course="CS163"]')];
    assert.deepEqual(rows.map(row => drag(h, row, 'dragstart')), [true, false]);
    // Without a plan of its sections a timetable lists the sections of the college.
    const bare = await page(t, classic, language, { budget: [] });
    bare.on(/\/boards\/\d+\/unplaced\/$/, { ok: true, count: 2, unplaced: [THEIRS, MINE].map((department, i) => ({ term_section_id: 190 + i, course_code: 'ENG102', course_name: 'ENGLISH', course_key: 'ENG102::X',
      section: `S${i + 2}`, meetings: [], programs: [], department })) });
    await bare.w.selectBoard(2);
    await bare.rest();
    const listed = () => [...bare.d.querySelectorAll('#twSectionList .tw-section-item')].map(row => [row.draggable, drag(bare, row, 'dragstart'), row.querySelector('.tw-pattern-action').disabled]);
    assert.deepEqual(listed(), [[false, true, true], [true, false, false]]);
    bare.w.syncWorkspaceControls();
    assert.deepEqual(listed(), [[false, true, true], [true, false, false]]);
    bare.w.renderUnplacedList(); // as each letter of the search does
    assert.deepEqual(listed(), [[false, true, true], [true, false, false]]);
  });

  test(`classic: the groups made by hand are taken back when each of their sections is an own one (${language})`, async t => {
    for (const [mine, offered] of [[[OWN, 11], false], [ENGLISH, true]]) { // the English class is the one put in a group
      const h = await page(t, classic, language, { mine });
      await h.click('#twLaneBar input[value="programme"]');
      await h.click('#twLaneBar [data-lane-focus="AI2"]');
      assert.ok(h.$('#twLaneBar .tw-group-pick'));
      assert.equal(Boolean(h.$('#twLaneBar .tw-group-reset')), offered);
      if (offered) await h.click('#twLaneBar .tw-group-reset');
      assert.deepEqual(sentTo(h, /section-group/).map(([, body]) => body.assignments), offered ? [[{ term_section_id: 115, group: null }]] : []);
    }
  });

  test(`classic: the page with the students' names is not offered to a head (${language})`, async t => {
    const h = await page(t, classic, language);
    assert.equal(h.$('#twGraphPage').hidden, true);
    h.on(/^\/ops\/tw\/scenarios\/1\/$/, { scenario: { ...SCENARIO, can_edit: false }, active_job: null });
    await h.w.onScenarioChange();
    await h.rest();
    assert.equal(h.$('#twGraphPage').hidden, false, 'a viewer of the whole timetable');
  });

  test(`classic: the programmes' weekly meetings are not set by a head (${language})`, async t => {
    const block = { programme_meeting_pattern: { status: 'agree', meeting_pattern: '2x100', programmes: [] }, meeting_pattern_drift: true, meeting_pattern_choices: [{ value: '' }, { value: '2x100' }] };
    const h = await page(t, classic, language, { budget: COURSES.map(row => (row.course_code === 'CS112' ? { ...row, ...block } : row)) });
    assert.equal(h.off('#twMeetingSummary [data-summary-apply]'), true);
  });

  test(`classic: a suggested move is offered for an own class, and shown for the others (${language})`, async t => {
    const h = await page(t, classic, language);
    const row = (id, code, department) => ({ placement_id: id, term_section_id: 100 + id, board_id: 2, board_label: 'Term 2', course_code: code, course_key: `${code}::X`, section: 'S1',
      from: { day: 'SUN', start: '09:00', end: '10:15' }, to: { day: 'MON', start: '16:00', end: '17:15' }, room: '', locked: false, department,
      after: { required: 1 }, change: { required: -1 }, goals: {}, verdict: { severity: 'ok', counts: {}, items: [] } });
    const best = [row(OWN, 'CS112', MINE), row(OTHER, 'CS163', THEIRS)];
    h.on(/\/move-suggestions\/$/, { ok: true, scenario_id: 1, available: true, layout: 'tiered', before: { required: 2 }, goals: {}, groups: { required: { best, unlocked: best } } });
    await h.click('#twSuggestMoves');
    const said = [...h.d.querySelectorAll('#twSuggestDialog .ux-choice')].map(one => plain(one.querySelector('button').textContent));
    assert.equal(said.length, 2);
    assert.notEqual(said[0], said[1]);
    // The class of the others is shown on its board, and no window opens on it.
    await h.click(h.d.querySelectorAll('#twSuggestDialog .ux-choice button')[1]);
    assert.deepEqual([h.said(), h.card(OTHER).classList.contains('is-selected'), h.notices], [undefined, true, []]);
    await h.click('#twSuggestMoves');
    await h.click(h.d.querySelectorAll('#twSuggestDialog .ux-choice button')[0]);
    assert.equal(h.said().id, 'twMoveDialog');
    await h.leave();
  });

  test(`split: a class of the others shows no other time, is not picked up, and names no student (${language})`, async t => {
    const h = await page(t, split, language);
    const asked = [];
    h.on(/student-evidence/, (_h, [url]) => { asked.push(url); return { ok: true, conflicts: [] }; });
    for (const [id, active] of [[OTHER, false], [OWN, true]]) {
      await h.look(id);
      assert.equal(h.S.slotAssist.active, active, String(id));
      assert.equal(h.$('#twsStudentEvidence'), null);
      assert.ok(h.$('#twsRoomCandidates'));
      assert.equal(plain(h.$('.tws-sel-action').textContent).includes(WHY[at]), !active);
      h.w.openDrawer(0, id);
      await h.rest();
      assert.deepEqual([h.off('#twsDrawerLock'), h.off('#twsDrawerRemove')], [!active, !active]);
      h.notices.length = 0;
      // Enter selects a class from the keyboard, and once more picks it up.
      const cell = h.card(id);
      cell.focus();
      for (let i = 0; i < 2; i++) cell.dispatchEvent(new h.w.KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }));
      await h.rest();
      assert.equal(h.notices.includes(WHY[at]), !active, `${id} ${h.notices}`);
    }
    assert.deepEqual(asked, []);
  });

  test(`split: a class picked shows what each time does to the students, not the analysis of the whole timetable (${language})`, async t => {
    const h = await page(t, split, language);
    await h.look(OWN);
    assert.deepEqual([h.S.slotAssist.active, h.S.slotAssist.deepRepairLoading, h.notices], [true, false, []]);
    assert.deepEqual(h.sent.map(([url]) => url), [`/ops/tw/placements/${OWN}/student-outcome-candidates/`]);
    h.S.scenarioMeta = SCENARIO;
    h.sent.length = 0;
    await h.look(OWN);
    assert.deepEqual(h.sent.map(([url]) => url), ['/ops/tw/repair/analyse/']);
  });

  test(`split: the times a move could offer are read for an own class only (${language})`, async t => {
    const h = await page(t, split, language);
    for (const id of [OTHER, OWN]) {
      const { candidates } = await h.w.readMovesToOffer({ paneIdx: 0, placement: h.placements[2].find(row => row.id === id) });
      assert.equal(candidates.length > 0, id === OWN, String(id));
      assert.equal(sentTo(h, /student-outcome-candidates/).length, Number(id === OWN));
    }
  });

  test(`split: an own class is removed, gets a time and a programme of its own (${language})`, async t => {
    const h = await page(t, split, language);
    for (const id of [OTHER, OWN]) {
      const row = h.placements[2].find(one => one.id === id), own = id === OWN;
      await h.look(id);
      assert.equal(h.off('.tws-programme-select'), !own);
      assert.equal(h.w.splitTimeRefusal(row), own ? '' : WHY[at]);
      assert.equal(String(h.w.splitTimeButtonHtml(row, 'x')).includes('id="x"'), own);
      h.w.doRemove(id, 0);
      await h.rest();
      assert.deepEqual(sentTo(h, /\/remove\/$/).map(([url]) => url), own ? [`/ops/tw/placements/${OWN}/remove/`] : []);
    }
  });

  test(`split: the English class of the own department changes its pattern (${language})`, async t => {
    for (const [mine, own] of [[[10], false], [ENGLISH, true]]) {
      const h = await page(t, split, language, { mine });
      const ids = h.w.TimetableMeetingPolicy.patterns.map(one => one.pattern_id);
      h.on(/\/placements\/15\/slot-candidates\//, { ok: true, section_policy: { current_pattern_id: ids[0] }, candidates: ids.map(pattern_id => ({ pattern_id })) });
      h.on(/\/planned-slot-candidates\//, { ok: true, status: 'ready', board: { id: 2, label: 'Term 2' }, candidates: ids.map(pattern_id => ({ pattern_id })) });
      h.w.openDrawer(0, 15);
      await h.rest();
      assert.equal(Boolean(h.$('#twsDrawer .tw-pattern-action')), own);
      const planned = { ...h.w.createPayloadFromBudgetRow(h.SB.budget.find(row => row.course_code === 'ENG102')), department: own ? MINE : THEIRS };
      for (const ask of [() => h.w.switchEnglishSplitPattern(15), () => h.w.chooseEnglishSplitCreate(planned, 0)]) {
        h.notices.length = 0;
        const asked = ask();
        await h.rest();
        assert.deepEqual([Boolean(h.$('.tw-pattern-dialog')), h.notices.includes(WHY[at])], [own, !own]);
        if (own) await h.click('.tw-pattern-cancel');
        assert.equal(await asked, null);
      }
    }
  });

  test(`split: the keys that change a class are named to a head, not to a viewer (${language})`, async t => {
    const h = await page(t, split, language);
    const named = one => [...one.d.querySelectorAll('[data-changes]')].map(key => key.hidden);
    assert.ok(named(h).length && named(h).every(hidden => !hidden));
    const viewer = await page(t, split, language, { departments: [] });
    assert.ok(named(viewer).every(Boolean));
    // Enter on a class of the others selects it; once more, the page says why it stays.
    const cell = h.card(OTHER);
    cell.focus();
    for (let i = 0; i < 2; i++) cell.dispatchEvent(new h.w.KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }));
    await h.rest();
    assert.equal(plain(h.$('#twsGridSaid').textContent), WHY[at]);
  });

  test(`split: an own class takes along the one it stays beside when that is an own one too (${language})`, async t => {
    for (const [mine, moved] of [[[OWN, 11], [OWN]], [[OWN, 11, SECOND], [OWN, SECOND]]]) {
      for (const dragged of [false, true]) {
        const h = await page(t, split, language, { mine, second: true });
        await h.look(OWN);
        const there = () => h.$('.tws-pane .cell[data-day="MON"][data-start="10:30"]');
        if (dragged) drag(h, there(), 'drop', { type: 'move', placement_id: OWN });
        else for (let i = 0; i < 2; i++) await h.click(there());
        await h.rest();
        assert.deepEqual(sentTo(h, /\/move\/$/).map(([url]) => Number(url.split('/')[4])), moved, `dragged: ${dragged}`);
      }
    }
  });

  test(`split: a room is given to an own class only (${language})`, async t => {
    const h = await page(t, split, language);
    const slot = { day: 'TUE', start: '10:30', end: '11:45' };
    const room = { room_code: 'R9', available: true, assignable: true, compatible: true, tone: 'clean', reasons: [], validation: {} };
    assert.equal(await h.w.applyRoomCandidate(OTHER, room, slot), null);
    assert.deepEqual([sentTo(h, /placements/), h.notices], [[], [WHY[at]]]);
  });
}

/* ── The shared script ── */

function access(t, arabic = false) {
  const dom = new JSDOM(`<!doctype html><html lang="${arabic ? 'ar' : 'en'}"><body><span hidden></span></body></html>`, { runScripts: 'outside-only' });
  t.after(() => dom.window.close());
  dom.window.eval(read('static/js/timetable-access.js'));
  return dom.window;
}

test('a change of single sections is sent, one of the whole timetable is not', t => {
  const { holdsBack } = access(t).TimetableAccess;
  const [head, viewer, editor] = [{ can_edit: false, edit_departments: ['CS'] }, { can_edit: false }, { can_edit: true }];
  const single = ['placements/10/move/', 'placements/create/', 'placements/create-planned/', 'placements/10/own-time/preview/', 'section-capacity/', 'section-group/', 'section-lane/', 'scenarios/1/budget/'];
  const whole = ['boards/create/', 'repair/analyse/', 'scenarios/1/budget/meeting-pattern/', 'scenarios/1/publish/', 'scenarios/1/copy/', 'scenarios/1/optimise-v2/', 'scenarios/1/blocked-slots/',
    'scenarios/1/slots/update/', 'scenarios/1/clean-room-assignments/apply/', 'scenarios/1/safe-time-moves/apply/', 'sections/110/instructors/'];
  for (const path of single) assert.deepEqual([head, viewer, editor].map(one => Boolean(holdsBack(one, `/ops/tw/${path}`))), [false, true, false], path);
  for (const path of whole) assert.deepEqual([head, viewer, editor].map(one => Boolean(holdsBack(one, `/ops/tw/${path}`))), [true, true, false], path);
  for (const path of ['scenarios/1/export-per-plan/', 'scenarios/create/']) assert.equal(holdsBack(head, `/ops/tw/${path}`), '', path);
  assert.equal(holdsBack(head, '/ops/tw/boards/create/'), WHY[0]);
});

test('whose sections may be changed, and whether students are named', t => {
  const { viewOnly, namesStudents, OWN: any } = access(t).TimetableAccess;
  const head = { can_edit: false, edit_departments: ['CS'] };
  assert.deepEqual([undefined, null, {}, { department: null }, { department: 'CS' }, { department: THEIRS }].map(section => viewOnly(head, section)), Array(6).fill(true));
  assert.deepEqual([{ department: MINE }, any].map(section => viewOnly(head, section)), [false, false]);
  const advisor = { can_edit: false, edit_departments: [] };
  assert.deepEqual([undefined, any, { department: MINE }].map(section => viewOnly(advisor, section)), [true, true, true]);
  assert.deepEqual([null, undefined, {}, { can_edit: true }].map(one => viewOnly(one, any)), Array(4).fill(false));
  assert.deepEqual([head, advisor, { can_edit: false }, { can_edit: true }, null].map(namesStudents), [false, false, true, true, true]);
});
