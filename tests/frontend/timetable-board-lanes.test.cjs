/* Programme lanes on the timetable boards (owner 2026-12-01; display only).
 * The board groups its sections by programme (the server's `board_lanes`,
 * brought by a lens read that asks with `lanes=1`), sorted once and never
 * reshuffled while the user edits; Group by Section number brings the old
 * groups back. The main workspace and the split page, each with its full
 * script and template; controlled HTTP; no server. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const { JSDOM } = require('jsdom');
const root = path.join(__dirname, '../..');
const read = file => fs.readFileSync(path.join(root, file), 'utf8');
const settle = async () => { for (let i = 0; i < 6; i++) await new Promise(resolve => setImmediate(resolve)); };
const wait = async condition => { for (let i = 0; i < 200; i++) { if (condition()) return; await settle(); } assert.fail('UI did not settle'); };

const scenario = { id: 1, name: 'Lanes', status: 'draft', slot_config: [{ label: '09:00', start: '09:00', end: '10:15' }, { label: '10:30', start: '10:30', end: '11:45' }] };
const board = { id: 2, label: 'Term 6', nominal_term: 6, primary_count: 40 };
const board3 = { id: 3, label: 'Term 8', nominal_term: 8, primary_count: 30 };
const at = (id, code, section, day, start, extra = {}) => ({
  id, course_code: code, course_key: code, section, term_section_id: id + 100, day, start_time: start,
  end_time: start === '09:00' ? '10:15' : '11:45', room: 'R1', meetings: [], available_capacity: 30, ...extra,
});
const PLACEMENTS = [
  at(10, 'CS289', 'S1', 'SUN', '09:00'),
  at(11, 'COE226', 'S1', 'MON', '09:00'),
  at(12, 'AI236', 'S2', 'TUE', '09:00'),
  at(13, 'ENGL214', 'S1', 'SUN', '10:30'),
  at(14, 'IS124', 'S1', 'MON', '10:30'),
];
const row = (lane, reason, mix, mark = '') => ({ lane, reason, mark, mix, total: Object.values(mix).reduce((a, b) => a + b, 0) });
const SECTIONS = () => ({
  110: row('AI', 'share', { AI: 15 }),
  111: row('AI2', 'share', { AI2: 27 }),
  112: row('AI2', 'share', { AI2: 12, DS2: 2 }),
  113: row('SHARED', 'mixed', { DS: 20, AI2: 14, AI: 7, DS2: 2 }),
  114: row('SHARED', 'mixed', { AI2: 12, DS2: 9 }),
});
const LANES = (sections = SECTIONS(), programmes = ['AI', 'AI2']) => ({
  2: { programmes, students: { AI: 43, AI2: 28, DS2: 15 }, board_scoped: true, sections },
});
const quality = { ok: true, scenario_id: 1, instructor: { assessed: true }, soft_seats: { assessed: true, unresolved: 0 }, rooms: { assessed: true, shortages: 0, details: [] }, assigned_student_clashes: { assessed: true, count: 0 } };

/* The main workspace. `lanes(url)` answers the lanes of a lens read that asks. */
async function classic(t, { lanes = () => LANES(), arabic = false, groupBy = null, withShared = null, placements = PLACEMENTS } = {}) {
  const template = read('core/templates/core/timetable_workspace.html');
  const html = template.replace(/<script[\s\S]*?<\/script>/g, '').replace(/{%[\s\S]*?%}/g, '').replace(/{{[\s\S]*?}}/g, '');
  const dom = new JSDOM(html, { runScripts: 'outside-only', url: 'http://localhost/timetable-workspace/' });
  t.after(() => dom.window.close());
  const w = dom.window, d = w.document, requests = [], errors = [], posts = [], notes = [], hand = {}, pins = {};
  w.addEventListener('error', e => errors.push(e.error));
  // Student groups are the board's default view: the lanes are chosen here.
  if (groupBy) w.localStorage.setItem('tw.groupBy', groupBy);
  else w.localStorage.setItem('tw.boardGrouping', 'programme');
  if (withShared) w.localStorage.setItem('tw.withShared', withShared);
  w.eval(read('static/js/shared-utils.js'));
  w.LANGUAGE_CODE = arabic ? 'ar' : 'en';
  d.documentElement.lang = arabic ? 'ar' : 'en';
  w._injectCsrf = x => x;
  w.esc = x => String(x ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  w.debounce = fn => fn;
  w.notify = Object.fromEntries(['error', 'warning', 'success'].map(type => [type, text => notes.push([type, text])]));
  w.dlg = { confirm: async () => false };
  w.fetch = async (url, options = {}) => {
    requests.push(url);
    if (options.method === 'POST') posts.push({ url, body: JSON.parse(options.body || '{}') });
    let answer;
    if (url === '/ops/tw/section-lane/') {
      const body = JSON.parse(options.body);
      const before = hand[body.term_section_id] || '';
      const groupBefore = pins[body.term_section_id] ?? null;
      hand[body.term_section_id] = body.lane;
      if (before !== body.lane) pins[body.term_section_id] = null;
      answer = { ok: true, board_id: body.board_id, term_section_id: body.term_section_id, lane: body.lane, before, changed: before !== body.lane, group_before: groupBefore };
    } else if (url === '/ops/tw/section-group/') {
      const body = JSON.parse(options.body);
      answer = { ok: true, board_id: body.board_id, changes: body.assignments.map(({ term_section_id: id, group }) => {
        const before = pins[id] ?? null;
        pins[id] = group;
        return { term_section_id: id, before, after: group, changed: before !== group };
      }) };
    } else if (url.startsWith('/ops/tw/scenarios/?')) answer = { scenarios: [scenario] };
    else if (url === '/ops/tw/scenarios/1/') answer = { scenario, active_job: null };
    else if (url.includes('/quality/')) {
      answer = { ...quality };
      if (url.endsWith('lens=1')) answer.plan_lens = { plans: ['AI', 'AI2', 'DS', 'DS2'], courses: {}, sections: {} };
      if (url.includes('lanes=1')) answer.board_lanes = lanes(url);
    } else if (url.startsWith('/ops/tw/boards/?')) answer = { boards: [board] };
    else if (/\/boards\/\d+\/$/.test(url)) answer = { placements: placements.map(p => ({ ...p })), slot_config: scenario.slot_config };
    else if (url.includes('/conflicts/')) answer = { summary: { critical: 0 }, overlaps: [] };
    else if (url.includes('/capacity/')) answer = { courses: [], totals: {} };
    else if (url.includes('/budget/')) answer = { budget: [] };
    else if (url.includes('/unplaced/')) answer = { unplaced: [] };
    else if (url.includes('/readiness/')) answer = { ok: true, ready: true, blockers: [], warnings: [], blocker_items: [], warning_items: [] };
    else answer = { ok: true };
    return { ok: true, status: 200, json: async () => answer };
  };
  d.getElementById('twYear').value = '1448'; d.getElementById('twTerm').value = '1';
  for (const file of ['timetable-meeting-policy.js', 'timetable-slot-config.js', 'timetable-section-teacher.js', 'timetable-programme-mark.js', 'timetable-said.js', 'timetable-room-choice.js', 'timetable-hotspots.js', 'ux-controls.js', 'timetable-lane-groups.js', 'timetable-group-week.js', 'page-timetable-workspace.js']) {
    w.eval(read(`static/js/${file}`));
  }
  await wait(() => d.getElementById('twScenario').options.length === 2);
  d.getElementById('twScenario').value = '1';
  await w.onScenarioChange();
  await wait(() => !w.TW.qualityLoading && w.TW.loadedBoardId === 2);
  await settle();
  t.after(() => assert.deepEqual(errors, []));
  return { w, d, requests, posts, notes };
}

const heads = h => [...h.d.querySelectorAll('#twGrid .tw-group-head')].map(head => head.dataset.lane || head.querySelector('.tw-group-name')?.textContent.replace(/\s+/g, ' ').trim());
const laneOfCard = (h, id) => h.d.querySelector(`#twGrid .tw-card[data-placement-id="${id}"]`)?.closest('[role="grid"]')?.dataset.group;
const mixOf = (h, id) => [...(h.d.querySelector(`#twGrid .tw-card[data-placement-id="${id}"] .tw-card-mix`)?.querySelectorAll('.tw-mix') || [])].map(item => item.textContent.trim());
const chips = h => [...h.d.querySelectorAll('#twLaneChips .tw-lane-pick')].map(pick => pick.textContent.replace(/\s+/g, ' ').trim());
const qualityReads = h => h.requests.filter(url => url.includes('/quality/'));

test('grouped by programme, the board opens in its lanes: programmes in order, then Shared, each card with its section and who sits there', async t => {
  const h = await classic(t);
  assert.deepEqual(qualityReads(h), ['/ops/tw/scenarios/1/quality/?blockers=1&best=1&lanes=1&lens=1'], 'one read on open, the lens and the lanes together');
  assert.deepEqual(heads(h), ['AI', 'AI2', 'SHARED']);
  const ai2 = h.d.querySelector('#twGrid .tw-lane-head[data-lane="AI2"]');
  assert.equal(ai2.querySelector('.tw-group-meta').textContent, '2 sections');
  assert.equal(ai2.querySelector('.tw-lane-note').textContent, '28 AI2 students on this board');
  assert.equal(h.d.querySelector('#twGrid .tw-lane-head[data-lane="SHARED"] .tw-lane-chip').textContent.trim(), 'Shared');
  assert.equal(h.d.querySelector('#twGrid .tw-lane-head[data-lane="SHARED"] .tw-lane-note').textContent, 'No programme holds 70% of its students');
  assert.deepEqual([10, 11, 12, 13, 14].map(id => laneOfCard(h, id)), ['lane:AI', 'lane:AI2', 'lane:AI2', 'lane:SHARED', 'lane:SHARED']);
  assert.equal(h.d.querySelector('#twGrid [role="grid"][data-group="lane:AI2"]').getAttribute('aria-label'), 'AI2 · Lectures');
  // A lane holds several section numbers: every card names its own.
  assert.equal(h.d.querySelector('#twGrid .tw-card[data-placement-id="12"] .tw-card-section').textContent, 'S2');
  // Who sits there: on Shared cards and on a programme's card that seats others, never on a pure one.
  assert.deepEqual(mixOf(h, 12), ['AI2 12', 'DS2 2']);
  assert.deepEqual(mixOf(h, 13), ['DS 20', 'AI2 14', 'AI 7', 'DS2 2']);
  assert.deepEqual(mixOf(h, 11), []);
  assert.ok(h.d.getElementById('twLegendMix'), 'the legend says what the line means');
  // The bar: Group by, the lanes with their sections, how fresh the sort is.
  assert.equal(h.d.getElementById('twLaneBar').hidden, false);
  assert.equal(h.d.querySelector('input[name="twGroupBy"][value="programme"]').checked, true);
  assert.deepEqual(chips(h), ['All lanes', 'AI 1', 'AI2 2', 'Shared 2']);
  assert.equal(h.d.querySelector('#twLaneChips [data-lane-focus="AI2"]').getAttribute('aria-label'), 'AI2 · 2 sections');
  assert.equal(h.d.getElementById('twLaneStatus').textContent, '', 'a fresh sort says nothing');
  assert.equal(h.d.getElementById('twLaneResort').hidden, false);
  assert.match(h.d.getElementById('twLaneResort').getAttribute('aria-label'), /^Re-sort lanes · Sorted \d\d:\d\d$/);
});

test('lanes never reshuffle while the user edits; a changed mark moves its section at once; Re-sort applies the rest', async t => {
  let answer = LANES();
  const h = await classic(t, { lanes: () => answer });
  // The seating moved on: AI236 S2 is now mixed, and COE226 was marked for DS2.
  const later = SECTIONS();
  later[112] = row('SHARED', 'mixed', { AI2: 7, DS2: 6 });
  later[111] = row('DS2', 'mark', { AI2: 27 }, 'DS2');
  answer = LANES(later, ['AI', 'AI2', 'DS2']);
  h.w.TW.dataVersion++;
  await h.w.refreshWorkspaceQuality(true, { lens: true });
  await settle();
  assert.equal(laneOfCard(h, 12), 'lane:AI2', 'no reshuffle while editing');
  assert.deepEqual(mixOf(h, 12), ['AI2 7', 'DS2 6'], 'who sits there is current');
  assert.equal(laneOfCard(h, 11), 'lane:DS2', 'a changed mark is the user’s choice: it moves now');
  assert.deepEqual(heads(h), ['AI', 'AI2', 'DS2', 'SHARED']);
  assert.match(h.d.getElementById('twLaneStatus').textContent, /1 section would change lane/);
  assert.equal(h.d.getElementById('twLaneBar').dataset.stale, 'true');
  const before = qualityReads(h).length;
  h.d.getElementById('twLaneResort').click();
  await wait(() => !h.w.TW.qualityLoading && !h.w.TW.lanesResort);
  await settle();
  assert.ok(qualityReads(h).slice(before).every(url => url.includes('lanes=1')), 'Re-sort reads the lanes');
  assert.equal(laneOfCard(h, 12), 'lane:SHARED', 'Re-sort applies the lanes');
  assert.doesNotMatch(h.d.getElementById('twLaneStatus').textContent, /would change/);
});

test('Group by Section number brings the section groups back and is kept; Programme again reads the lanes once', async t => {
  const h = await classic(t, { groupBy: 'section' });
  assert.deepEqual(qualityReads(h), ['/ops/tw/scenarios/1/quality/?blockers=1&best=1&lens=1'], 'by section: no lanes asked');
  assert.deepEqual(heads(h), ['Section S1', 'Section S2']);
  assert.equal(h.d.querySelector('input[name="twGroupBy"][value="section"]').checked, true);
  assert.equal(h.d.getElementById('twLaneChips').hidden, true);
  const programme = h.d.querySelector('input[name="twGroupBy"][value="programme"]');
  programme.checked = true;
  programme.dispatchEvent(new h.w.Event('change', { bubbles: true }));
  await wait(() => !h.w.TW.qualityLoading && h.w.TW.lanes);
  await settle();
  assert.equal(h.w.localStorage.getItem('tw.boardGrouping'), 'programme');
  assert.deepEqual(heads(h), ['AI', 'AI2', 'SHARED']);
  assert.equal(qualityReads(h).filter(url => url.includes('lanes=1')).length, 1);
  const section = h.d.querySelector('input[name="twGroupBy"][value="section"]');
  section.checked = true;
  section.dispatchEvent(new h.w.Event('change', { bubbles: true }));
  await settle();
  assert.equal(h.w.localStorage.getItem('tw.boardGrouping'), 'section');
  assert.deepEqual(heads(h), ['Section S1', 'Section S2']);
  assert.equal(h.d.querySelector('#twGrid .tw-card[data-placement-id="12"] .tw-card-section'), null, 'under a section heading a card names its course only, as before');
});

test('a read that brings no lanes leaves the board by section, says so, and asks no more until the user does', async t => {
  const h = await classic(t, { lanes: () => null });
  assert.deepEqual(heads(h), ['Section S1', 'Section S2']);
  assert.equal(h.d.getElementById('twLaneStatus').textContent, 'Lanes could not be sorted; showing section numbers.');
  h.w.TW.dataVersion++;
  await h.w.refreshWorkspaceQuality(true);
  assert.equal(qualityReads(h).filter(url => url.includes('lanes=1')).length, 1, 'no automatic retry');
  assert.equal(h.d.getElementById('twLaneResort').hidden, false, 'the user can ask again');
});

test('one lane shown alone from the bar; All lanes brings every lane back', async t => {
  const h = await classic(t);
  h.d.querySelector('#twLaneChips [data-lane-focus="AI2"]').click();
  await settle();
  assert.deepEqual(heads(h), ['AI2']);
  assert.deepEqual([...h.d.querySelectorAll('#twGrid [role="grid"]')].map(table => table.dataset.group).filter((v, i, a) => a.indexOf(v) === i), ['lane:AI2']);
  assert.equal(h.d.querySelector('#twLaneChips [data-lane-focus="AI2"]').getAttribute('aria-pressed'), 'true');
  h.d.querySelector('#twLaneChips [data-lane-focus=""]').click();
  await settle();
  assert.deepEqual(heads(h), ['AI', 'AI2', 'SHARED']);
});

test('Selection names the lane and why; a lane heading counts its blocking and warning cards', async t => {
  const h = await classic(t);
  h.d.querySelector('#twGrid .tw-card[data-placement-id="12"]').click();
  await settle();
  const lane = h.d.querySelector('#twRightBody .tw-sel-lane');
  assert.ok(lane, 'Selection shows the lane');
  assert.equal(lane.querySelector('.tw-lane-chip').textContent.trim(), 'AI2');
  assert.equal(lane.querySelector('.tw-sel-hint').textContent, '86% of its students on this board are AI2');
  h.w.applyGridView(new Map([['13', { tone: 'critical' }], ['14', { tone: 'warning' }], ['10', { tone: 'warning' }]]));
  const tones = laneKey => [...h.d.querySelectorAll(`#twGrid .tw-lane-head[data-lane="${laneKey}"] .tw-lane-tone`)].map(mark => [mark.dataset.tone, mark.hidden, mark.querySelector('.tw-lane-n').textContent]);
  assert.deepEqual(tones('SHARED'), [['critical', false, '1'], ['warning', false, '1']]);
  assert.deepEqual(tones('AI'), [['critical', true, '0'], ['warning', false, '1']]);
  assert.deepEqual(tones('AI2'), [['critical', true, '0'], ['warning', true, '0']]);
});

test('in Arabic the lanes speak Arabic', async t => {
  const h = await classic(t, { arabic: true });
  assert.equal(h.d.querySelector('#twGrid .tw-lane-head[data-lane="SHARED"] .tw-lane-chip').textContent.trim(), 'مشتركة');
  assert.equal(h.d.querySelector('#twGrid .tw-lane-head[data-lane="AI2"] .tw-group-meta').textContent, 'شعبتان');
  assert.equal(h.d.querySelector('#twGrid .tw-lane-head[data-lane="AI2"] .tw-lane-note').textContent, '28 طالباً من AI2 في هذه اللوحة');
  assert.equal(chips(h)[0], 'كل المسارات');
  assert.equal(h.d.querySelector('#twGrid [role="grid"][data-group="lane:SHARED"]').getAttribute('aria-label'), 'مشتركة · المحاضرات');
});

test('the lanes and Re-sort are one Tab stop: arrows walk them, Home and End go to the ends, and the stop is kept through a redraw', async t => {
  const h = await classic(t);
  const stops = () => [...h.d.querySelectorAll('#twLaneTools .tw-lane-pick, #twLaneTools #twLaneResort')];
  const name = control => (control.id === 'twLaneResort' ? 'resort' : control.dataset.laneFocus);
  const zero = () => stops().filter(control => control.tabIndex === 0).map(name);
  const key = k => h.d.activeElement.dispatchEvent(new h.w.KeyboardEvent('keydown', { key: k, bubbles: true, cancelable: true }));
  assert.equal(h.d.getElementById('twLaneTools').getAttribute('role'), 'toolbar');
  // (This harness drops the template's tags, so both languages' words are there.)
  assert.match(h.d.getElementById('twLaneTools').getAttribute('aria-label'), /Lanes/);
  assert.deepEqual(stops().map(name), ['', 'AI', 'AI2', 'SHARED', 'resort']);
  assert.deepEqual(zero(), [''], 'one stop: the lane shown (all of them)');
  assert.ok(stops().every(control => control.tabIndex === 0 || control.tabIndex === -1));
  stops()[0].focus();
  key('ArrowRight');
  assert.equal(name(h.d.activeElement), 'AI');
  assert.deepEqual(zero(), ['AI'], 'the stop follows the keyboard');
  key('End');
  assert.equal(name(h.d.activeElement), 'resort');
  key('ArrowRight');
  assert.equal(name(h.d.activeElement), '', 'past the end: the start');
  key('ArrowLeft');
  assert.equal(name(h.d.activeElement), 'resort', 'before the start: the end');
  key('Home');
  assert.equal(name(h.d.activeElement), '');
  // Enter on a chip (its click): the board is drawn again, the keyboard stays on that chip.
  key('ArrowRight'); key('ArrowRight');
  h.d.activeElement.click();
  await settle();
  assert.deepEqual(heads(h), ['AI2']);
  assert.equal(name(h.d.activeElement), 'AI2', 'the keyboard is kept through the redraw');
  assert.deepEqual(zero(), ['AI2']);
  // The keyboard left from Re-sort: Re-sort is still the stop after the bar is drawn again.
  key('End');
  h.d.activeElement.blur();
  h.w.renderGrid();
  assert.deepEqual(zero(), ['resort']);
});

test('the keyboard stays in the toolbar when a redraw takes away the lane its chip showed', async t => {
  let answer = LANES();
  const h = await classic(t, { lanes: () => answer });
  h.d.querySelector('#twLaneChips [data-lane-focus="AI"]').focus();
  // CS289 S1, the AI lane's only section, is marked for AI2: it moves at once and the AI lane is gone.
  const later = SECTIONS();
  later[110] = row('AI2', 'mark', { AI: 15 }, 'AI2');
  answer = LANES(later);
  h.w.TW.dataVersion++;
  await h.w.refreshWorkspaceQuality(true, { lens: true });
  await settle();
  assert.deepEqual(heads(h), ['AI2', 'SHARED']);
  assert.equal(h.d.querySelector('#twLaneChips [data-lane-focus="AI"]'), null);
  assert.equal(h.d.activeElement.dataset?.laneFocus, '', 'on the toolbar\u2019s stop (All lanes), not the page');
  assert.equal(h.d.activeElement.tabIndex, 0);
});

test('Re-sort keeps the keyboard while the lanes sort: shown as disabled, never a disabled button', async t => {
  const h = await classic(t);
  const resort = h.d.getElementById('twLaneResort');
  resort.focus();
  resort.click();
  assert.equal(resort.getAttribute('aria-disabled'), 'true');
  assert.equal(resort.disabled, false);
  assert.equal(h.d.activeElement, resort);
  assert.equal(h.d.getElementById('twLaneStatus').textContent, 'Sorting into programme lanes…');
  await wait(() => !h.w.TW.qualityLoading && !h.w.TW.lanesResort);
  await settle();
  assert.equal(resort.hasAttribute('aria-disabled'), false);
  assert.equal(h.d.activeElement, resort, 'still there when the sort lands');
});

test('a Re-sort that cannot bring lanes keeps the last sort and says so; the next lanes answer clears it', async t => {
  let answer = LANES();
  const h = await classic(t, { lanes: () => answer });
  answer = null;
  h.d.getElementById('twLaneResort').click();
  await wait(() => !h.w.TW.qualityLoading && !h.w.TW.lanesResort);
  await settle();
  assert.deepEqual(heads(h), ['AI', 'AI2', 'SHARED'], 'the last sort stays');
  assert.equal(h.d.getElementById('twLaneStatus').textContent, 'The lanes could not be sorted again; the last sort stays.');
  answer = LANES();
  h.w.TW.dataVersion++;
  await h.w.refreshWorkspaceQuality(true, { lens: true });
  await settle();
  assert.equal(h.d.getElementById('twLaneStatus').textContent, '');
});

test('a lane shown alone is not carried into a new sort (the scenario opened again)', async t => {
  const h = await classic(t);
  h.d.querySelector('#twLaneChips [data-lane-focus="AI2"]').click();
  await settle();
  assert.deepEqual(heads(h), ['AI2']);
  await h.w.onScenarioChange();
  await wait(() => !h.w.TW.qualityLoading && h.w.TW.lanes && h.w.TW.loadedBoardId === 2);
  await settle();
  assert.deepEqual(heads(h), ['AI', 'AI2', 'SHARED']);
  assert.equal(h.d.querySelector('#twLaneChips [data-lane-focus=""]').getAttribute('aria-pressed'), 'true');
});


/* ── Lanes by hand (PR 2; display only) ── */
const card = (h, id) => h.d.querySelector(`#twGrid .tw-card[data-placement-id="${id}"]`);
const pressL = (h, id) => card(h, id).dispatchEvent(new h.w.KeyboardEvent('keydown', { key: 'l', code: 'KeyL', bubbles: true, cancelable: true }));
const choices = h => [...h.d.querySelectorAll('#twLaneBody input[name="twLaneChoice"]')].map(input => [input.value, input.checked]);
async function choose(h, value) {
  const input = h.d.querySelector(`#twLaneBody input[name="twLaneChoice"][value="${value}"]`);
  input.checked = true;
  input.dispatchEvent(new h.w.Event('change', { bubbles: true }));
  assert.equal(h.d.getElementById('twLaneCommit').disabled, false, 'another lane chosen: Move is on');
  h.d.getElementById('twLaneForm').dispatchEvent(new h.w.Event('submit', { bubbles: true, cancelable: true }));
  await settle();
}
const lanePosts = h => h.posts.filter(post => post.url === '/ops/tw/section-lane/').map(post => post.body);

test('L on a card opens the lane dialog; a lane chosen is saved and the card moves at once, with nothing read again; Undo and Redo know it', async t => {
  const h = await classic(t);
  const reads = qualityReads(h).length;
  const version = h.w.TW.dataVersion;
  card(h, 13).focus();
  pressL(h, 13);
  const dialog = h.d.getElementById('twLaneDialog');
  assert.ok(dialog.open || dialog.hasAttribute('open'), 'the dialog is open');
  assert.match(h.d.getElementById('twLaneTitle').textContent, /ENGL214 S1/);
  assert.deepEqual(choices(h), [['AI', false], ['AI2', false], ['SHARED', false], ['', true]], 'the board\u2019s lanes, Shared, and Automatic (the rule decides now)');
  assert.match(h.d.querySelector('#twLaneBody input[value=""]').closest('label').textContent, /The rule decides: Shared \(No programme holds 70% of its students on this board\)/);
  assert.equal(h.d.getElementById('twLaneCommit').disabled, true, 'nothing chosen yet');
  await choose(h, 'AI2');
  assert.deepEqual(lanePosts(h), [{ board_id: 2, term_section_id: 113, lane: 'AI2' }]);
  assert.equal(laneOfCard(h, 13), 'lane:AI2');
  assert.ok(card(h, 13).querySelector('.tw-card-hand[data-icon="placed"]'), 'a card put by hand says so');
  assert.equal(h.d.getElementById('twLaneDialog').open || h.d.getElementById('twLaneDialog').hasAttribute('open'), false);
  assert.equal(qualityReads(h).length, reads, 'display only: no quality or lens read');
  assert.equal(h.w.TW.dataVersion, version);
  assert.ok(h.notes.some(([type, text]) => type === 'success' && /ENGL214 S1\u2069? moved to AI2 · display only/.test(text)));
  h.d.getElementById('twUndo').click();
  await settle();
  assert.deepEqual(lanePosts(h).at(-1), { board_id: 2, term_section_id: 113, lane: '' }, 'Undo: back to the rule');
  assert.equal(laneOfCard(h, 13), 'lane:SHARED');
  assert.equal(card(h, 13).querySelector('.tw-card-hand'), null);
  h.d.getElementById('twRedo').click();
  await settle();
  assert.equal(laneOfCard(h, 13), 'lane:AI2', 'Redo');
  assert.equal(qualityReads(h).length, reads);
});

test('Selection names a hand lane and opens the same dialog; Automatic gives the section back to the rule', async t => {
  const h = await classic(t);
  card(h, 12).click();
  await settle();
  h.d.querySelector('#twRightBody [data-tw-action="lane"]').click();
  await choose(h, 'SHARED');
  assert.equal(laneOfCard(h, 12), 'lane:SHARED');
  card(h, 12).click();
  await settle();
  assert.equal(h.d.querySelector('#twRightBody .tw-sel-lane .tw-sel-hint').textContent, 'Put in this lane by hand');
  h.d.querySelector('#twRightBody [data-tw-action="lane"]').click();
  assert.deepEqual(choices(h).filter(([, checked]) => checked), [['SHARED', true]]);
  assert.match(h.d.querySelector('#twLaneBody input[value=""]').closest('label').textContent, /The rule decides: AI2 \(86% of its students on this board are AI2\)/, 'where the rule puts it, kept from the sort');
  await choose(h, '');
  assert.equal(laneOfCard(h, 12), 'lane:AI2');
  assert.ok(h.notes.some(([, text]) => /back in its automatic lane: AI2/.test(text)));
});

test('a card dropped on a lane heading goes into that lane, the heading naming it while the card is over it', async t => {
  const h = await classic(t);
  const drag = (type, target) => {
    const event = new h.w.Event(type, { bubbles: true, cancelable: true });
    event.dataTransfer = { setData() {}, dropEffect: '', effectAllowed: '' };
    target.dispatchEvent(event);
    return event;
  };
  drag('dragstart', card(h, 14));
  const head = h.d.querySelector('#twGrid .tw-lane-head[data-lane="AI"]');
  assert.equal(drag('dragover', head).defaultPrevented, true, 'the heading takes the card');
  assert.equal(head.dataset.dropHint, 'Move to AI');
  assert.ok(head.classList.contains('is-lane-drop'));
  drag('drop', head);
  await settle();
  assert.deepEqual(lanePosts(h), [{ board_id: 2, term_section_id: 114, lane: 'AI' }]);
  assert.equal(laneOfCard(h, 14), 'lane:AI');
  assert.equal(h.d.querySelector('#twGrid .is-lane-drop'), null);
});

test('a drag that starts anywhere but a board card never moves a card left over from an unseen drag', async t => {
  const h = await classic(t);
  const drag = (type, target) => {
    const event = new h.w.Event(type, { bubbles: true, cancelable: true });
    event.dataTransfer = { setData() {}, dropEffect: '', effectAllowed: '' };
    target.dispatchEvent(event);
    return event;
  };
  h.w.TW.dragPlacementId = 14; // its card was drawn again mid-drag: no dragend
  drag('dragstart', h.d.getElementById('twSectionList'));
  const head = h.d.querySelector('#twGrid .tw-lane-head[data-lane="AI"]');
  assert.equal(drag('dragover', head).defaultPrevented, false);
  drag('drop', head);
  await settle();
  assert.deepEqual(lanePosts(h), []);
  assert.equal(laneOfCard(h, 14), 'lane:SHARED');
});

test('grouped by section number, L says how to put sections in lanes and opens nothing', async t => {
  const h = await classic(t, { groupBy: 'section' });
  card(h, 13).focus();
  pressL(h, 13);
  assert.equal(h.d.getElementById('twLaneDialog').hasAttribute('open'), false);
  assert.ok(h.notes.some(([type, text]) => type === 'warning' && text === 'Group the board by programme to put sections in lanes.'));
  assert.deepEqual(lanePosts(h), []);
});

test('a later answer moves a section whose hand lane changed elsewhere, as a changed mark does', async t => {
  let answer = LANES();
  const h = await classic(t, { lanes: () => answer });
  const later = SECTIONS();
  later[112] = { ...row('SHARED', 'placed', { AI2: 12, DS2: 2 }), placed: 'SHARED', auto: { lane: 'AI2', reason: 'share' } };
  answer = LANES(later);
  h.w.TW.dataVersion++;
  await h.w.refreshWorkspaceQuality(true, { lens: true });
  await settle();
  assert.equal(laneOfCard(h, 12), 'lane:SHARED');
});


/* ── Groups inside lanes (PR 3; display only) ── */
const LaneGroups = require(path.join(root, 'static/js/timetable-lane-groups.js'));
const GROUPED = [
  at(10, 'CS289', 'S1', 'SUN', '09:00'),
  at(20, 'AI236', 'S1', 'MON', '09:00'),
  at(21, 'AI236', 'S2', 'WED', '10:30'),
  at(22, 'COE226', 'S1', 'MON', '09:00'),
  at(23, 'COE226', 'S2', 'TUE', '09:00'),
];
const GROUPED_LANES = () => ({ 2: { programmes: ['AI', 'AI2'], students: { AI: 10, AI2: 40 }, board_scoped: true, sections: {
  110: row('AI', 'share', { AI: 15 }),
  120: row('AI2', 'share', { AI2: 20 }), 121: row('AI2', 'share', { AI2: 20 }),
  122: row('AI2', 'share', { AI2: 20 }), 123: row('AI2', 'share', { AI2: 20 }),
} } });
const grouped = t => classic(t, { placements: GROUPED, lanes: () => GROUPED_LANES() });
const tagOf = (h, id) => card(h, id)?.querySelector('.tw-card-groups')?.textContent || '';
const groupPicks = h => [...h.d.querySelectorAll('#twLaneChips .tw-group-pick')].map(pick => pick.textContent.trim());
const groupPosts = h => h.posts.filter(post => post.url === '/ops/tw/section-group/').map(post => post.body);
const shownCards = h => [...h.d.querySelectorAll('#twGrid .tw-card')].map(c => Number(c.dataset.placementId)).sort((a, b) => a - b);
async function chooseGroup(h, value) {
  const input = h.d.querySelector(`#twGroupBody input[name="twGroupChoice"][value="${value}"]`);
  input.checked = true;
  input.dispatchEvent(new h.w.Event('change', { bubbles: true }));
  assert.equal(h.d.getElementById('twGroupCommit').disabled, false);
  h.d.getElementById('twGroupForm').dispatchEvent(new h.w.Event('submit', { bubbles: true, cancelable: true }));
  await settle();
}

test('groups: a pin is honoured in its group only; a pin past the last group adds groups', () => {
  const course = (name, ids, pins = {}) => ({ course: name, sections: ids.map(id => ({ id, meetings: [{ day: 'SUN', start: '09:00', end: '10:15' }], pin: pins[id] })) });
  assert.deepEqual(LaneGroups.pack([course('A', [1, 2], { 1: 2 }), course('B', [3])]), [[2, 3], [1, 3]]);
  assert.deepEqual(LaneGroups.pack([course('A', [1, 2], { 2: 3 })]), [[1], [1], [2]], 'G3 made; G2 repeats the course\u2019s loose section');
  assert.deepEqual(LaneGroups.clashes([course('A', [1]), course('B', [2])], [[1, 2]]), [[{ a: 1, b: 2, day: 'SUN', start: '09:00' }]]);
  assert.deepEqual(LaneGroups.pack([course('A', [1], { 1: 2 }), course('B', [2, 3])]), [[2, 1], [3, 1]], 'a course with no other section repeats its pinned one: every group a whole week');
  assert.deepEqual(LaneGroups.pack([course('A', [1, 2], { 1: 7 })]), [[1], [2]], 'a pin left from another lane, past what pins can reach, is no pin');
});

test('a lane shown alone offers its groups; one group shows its own sections; each card names its groups', async t => {
  const h = await grouped(t);
  assert.deepEqual(groupPicks(h), [], 'all lanes shown: no groups on the bar');
  assert.deepEqual([20, 21, 22, 23].map(id => tagOf(h, id)), ['G1', 'G2', 'G2', 'G1'], 'the Excel\u2019s packing: least overlap');
  assert.equal(tagOf(h, 10), '', 'a lane of one group names none');
  h.d.querySelector('#twLaneChips [data-lane-focus="AI2"]').click();
  await settle();
  assert.deepEqual(groupPicks(h), ['All groups', 'G1', 'G2']);
  h.d.querySelector('#twLaneChips [data-group-pick="1"]').click();
  await settle();
  assert.deepEqual(shownCards(h), [20, 23]);
  assert.equal(h.d.querySelector('#twLaneChips [data-group-pick="1"]').getAttribute('aria-pressed'), 'true');
  h.d.querySelector('#twLaneChips [data-group-pick="0"]').click();
  await settle();
  assert.deepEqual(shownCards(h), [20, 21, 22, 23]);
  h.d.querySelector('#twLaneChips [data-lane-focus=""]').click();
  await settle();
  assert.deepEqual(groupPicks(h), []);
});

test('G on a card pins its section to a group, the clash it makes is marked, nothing is read again; Undo and Redo know it', async t => {
  const h = await grouped(t);
  h.d.querySelector('#twLaneChips [data-lane-focus="AI2"]').click();
  await settle();
  const reads = qualityReads(h).length;
  const version = h.w.TW.dataVersion;
  card(h, 22).focus();
  card(h, 22).dispatchEvent(new h.w.KeyboardEvent('keydown', { key: 'g', code: 'KeyG', bubbles: true, cancelable: true }));
  assert.ok(h.d.getElementById('twGroupDialog').hasAttribute('open'));
  assert.deepEqual([...h.d.querySelectorAll('#twGroupBody input')].map(i => [i.value, i.checked]), [['1', false], ['2', false], ['3', false], ['', true]]);
  assert.match(h.d.querySelector('#twGroupBody input[value=""]').closest('label').textContent, /The packing decides: G2/);
  assert.match(h.d.querySelector('#twGroupBody input[value="3"]').closest('label').textContent, /New group \(G3\)/);
  await chooseGroup(h, '1');
  assert.deepEqual(groupPosts(h), [{ board_id: 2, assignments: [{ term_section_id: 122, group: 1 }] }]);
  assert.equal(tagOf(h, 22), 'G1');
  assert.equal(card(h, 22).querySelector('.tw-card-groups').dataset.pinned, 'true');
  const g1 = h.d.querySelector('#twLaneChips [data-group-pick="1"]');
  assert.equal(g1.getAttribute('aria-label'), 'G1 · 1 clash', 'AI236 S1 and COE226 S1 meet on Monday at 09:00');
  assert.ok(g1.querySelector('.tw-group-clash'));
  assert.ok(h.d.querySelector('#twLaneChips .tw-group-reset'), 'a pin: Reset is offered');
  assert.equal(qualityReads(h).length, reads);
  assert.equal(h.w.TW.dataVersion, version);
  h.d.getElementById('twUndo').click();
  await settle();
  assert.deepEqual(groupPosts(h).at(-1), { board_id: 2, assignments: [{ term_section_id: 122, group: null }] });
  assert.equal(tagOf(h, 22), 'G2');
  assert.equal(h.d.querySelector('#twLaneChips [data-group-pick="1"]').getAttribute('aria-label'), 'G1');
  h.d.getElementById('twRedo').click();
  await settle();
  assert.equal(tagOf(h, 22), 'G1');
});

const openGroupsOf = (h, id) => {
  card(h, id).focus();
  card(h, id).dispatchEvent(new h.w.KeyboardEvent('keydown', { key: 'g', code: 'KeyG', bubbles: true, cancelable: true }));
  assert.ok(h.d.getElementById('twGroupDialog').hasAttribute('open'));
  return [...h.d.querySelectorAll('#twGroupBody input')].map(i => [i.value, i.checked]);
};

test('"New group" is never offered where the packing would drop it: the section whose own pin made the last group', async t => {
  const lanes = GROUPED_LANES();
  lanes[2].sections[122].group = 3; // COE226 S1's own pin makes G3
  const h = await classic(t, { placements: GROUPED, lanes: () => lanes });
  h.d.querySelector('#twLaneChips [data-lane-focus="AI2"]').click();
  await settle();
  assert.equal(tagOf(h, 22), 'G3');
  assert.deepEqual(openGroupsOf(h, 22), [['1', false], ['2', false], ['3', true], ['', false]],
    'no "New group (G4)": a pin reaches one group past the rest, so G4 would be saved and the card packed into G1');
});

test('"New group" past the pins is offered where the packing keeps it, and the card lands there', async t => {
  const lanes = GROUPED_LANES();
  lanes[2].sections[120].group = 3; // two pins in G3: one may go a group further
  lanes[2].sections[122].group = 3;
  const h = await classic(t, { placements: GROUPED, lanes: () => lanes });
  h.d.querySelector('#twLaneChips [data-lane-focus="AI2"]').click();
  await settle();
  assert.deepEqual(openGroupsOf(h, 22).map(([value]) => value), ['1', '2', '3', '4', '']);
  assert.match(h.d.querySelector('#twGroupBody input[value="4"]').closest('label').textContent, /New group \(G4\)/);
  await chooseGroup(h, '4');
  assert.deepEqual(groupPosts(h), [{ board_id: 2, assignments: [{ term_section_id: 122, group: 4 }] }]);
  assert.equal(tagOf(h, 22), 'G4');
});

test('Selection names a section\u2019s groups and opens the same dialog; a drop on a group chip pins; Reset gives the lane its packing back', async t => {
  const h = await grouped(t);
  h.d.querySelector('#twLaneChips [data-lane-focus="AI2"]').click();
  await settle();
  card(h, 21).click();
  await settle();
  assert.equal(h.d.querySelector('#twRightBody .tw-sel-groups').textContent, 'G2');
  h.d.querySelector('#twRightBody [data-tw-action="group"]').click();
  assert.match(h.d.getElementById('twGroupTitle').textContent, /AI236 S2/);
  await chooseGroup(h, '1');
  const drag = (type, target) => {
    const event = new h.w.Event(type, { bubbles: true, cancelable: true });
    event.dataTransfer = { setData() {}, dropEffect: '', effectAllowed: '' };
    target.dispatchEvent(event);
    return event;
  };
  drag('dragstart', card(h, 23));
  const g2 = h.d.querySelector('#twLaneChips [data-group-pick="2"]');
  assert.equal(drag('dragover', g2).defaultPrevented, true);
  drag('drop', g2);
  await settle();
  assert.deepEqual(groupPosts(h).at(-1), { board_id: 2, assignments: [{ term_section_id: 123, group: 2 }] });
  h.d.querySelector('#twLaneChips .tw-group-reset').click();
  await settle();
  assert.deepEqual(groupPosts(h).at(-1), { board_id: 2, assignments: [{ term_section_id: 121, group: null }, { term_section_id: 123, group: null }] });
  assert.equal(h.d.querySelector('#twLaneChips .tw-group-reset'), null);
  assert.deepEqual([20, 21, 22, 23].map(id => tagOf(h, id)), ['G1', 'G2', 'G2', 'G1']);
  assert.ok(h.notes.some(([, text]) => text === 'AI2: groups back to the packing'));
  // Undo of the Reset: one call gives each section its own group back.
  h.d.getElementById('twUndo').click();
  await settle();
  assert.deepEqual(groupPosts(h).at(-1), { board_id: 2, assignments: [{ term_section_id: 121, group: 1 }, { term_section_id: 123, group: 2 }] });
  assert.deepEqual([21, 23].map(id => tagOf(h, id)), ['G1', 'G2']);
});


test('a lane put by hand clears the section\u2019s group pin; Undo gives back both', async t => {
  const h = await grouped(t);
  h.d.querySelector('#twLaneChips [data-lane-focus="AI2"]').click();
  await settle();
  card(h, 22).focus();
  card(h, 22).dispatchEvent(new h.w.KeyboardEvent('keydown', { key: 'g', code: 'KeyG', bubbles: true, cancelable: true }));
  await chooseGroup(h, '1');
  assert.equal(tagOf(h, 22), 'G1');
  h.d.querySelector('#twLaneChips [data-lane-focus=""]').click();
  await settle();
  card(h, 22).focus();
  pressL(h, 22);
  await choose(h, 'SHARED');
  assert.equal(laneOfCard(h, 22), 'lane:SHARED');
  assert.equal(h.w.TW.lanes.boards[2].sections[122].group, null, 'group numbers belong to one lane');
  h.d.getElementById('twUndo').click();
  await settle();
  assert.deepEqual(lanePosts(h).at(-1), { board_id: 2, term_section_id: 122, lane: '' });
  assert.deepEqual(groupPosts(h).at(-1), { board_id: 2, assignments: [{ term_section_id: 122, group: 1 }] });
  assert.equal(laneOfCard(h, 22), 'lane:AI2');
  assert.equal(tagOf(h, 22), 'G1');
});

test('another board opens with every group of its lanes shown', async t => {
  // Board 3 has the same AI2 lane, with groups: only the switch itself shows them all.
  const h = await classic(t, { placements: GROUPED, lanes: () => ({ ...GROUPED_LANES(), 3: GROUPED_LANES()[2] }) });
  h.d.querySelector('#twLaneChips [data-lane-focus="AI2"]').click();
  await settle();
  h.d.querySelector('#twLaneChips [data-group-pick="1"]').click();
  await settle();
  assert.equal(h.w.TW.laneGroup, 1);
  await h.w.selectBoard(3);
  await settle();
  assert.equal(h.w.TW.loadedBoardId, 3);
  assert.deepEqual(groupPicks(h), ['All groups', 'G1', 'G2'], 'the same lane, shown alone, with its groups');
  assert.equal(h.w.TW.laneGroup, null);
  assert.equal(h.d.querySelector('#twLaneChips [data-group-pick="0"]').getAttribute('aria-pressed'), 'true');
});

test('a later answer takes a group pin made elsewhere at once', async t => {
  let answer = GROUPED_LANES();
  const h = await classic(t, { placements: GROUPED, lanes: () => answer });
  assert.equal(tagOf(h, 21), 'G2');
  answer = GROUPED_LANES();
  answer[2].sections[121] = { ...answer[2].sections[121], group: 1 };
  h.w.TW.dataVersion++;
  await h.w.refreshWorkspaceQuality(true, { lens: true });
  await settle();
  assert.equal(tagOf(h, 21), 'G1');
  assert.equal(card(h, 21).querySelector('.tw-card-groups').dataset.pinned, 'true');
});

/* The split page: its panes' tabs. */
async function split(t, { lanes = () => LANES(), groupBy = null, arabic = false, placements = PLACEMENTS } = {}) {
  const html = read('core/templates/core/timetable_workspace_split.html')
    .replace(/<script[\s\S]*?<\/script>/g, '').replace(/{%[\s\S]*?%}/g, '').replace(/{{[\s\S]*?}}/g, '');
  const dom = new JSDOM(html, { runScripts: 'outside-only', url: 'http://split.test/', pretendToBeVisual: true });
  const w = dom.window, d = w.document, requests = [], errors = [];
  w.addEventListener('error', event => errors.push(event.error));
  t.after(() => { w.close(); assert.deepEqual(errors, []); });
  // Student groups are the panes' default view too: the lanes are chosen here.
  if (groupBy) w.localStorage.setItem('tw.groupBy', groupBy);
  else w.localStorage.setItem('tw.boardGrouping', 'programme');
  Object.assign(w, { LANGUAGE_CODE: arabic ? 'ar' : 'en', djCsrfToken: 'audit', INITIAL_SCENARIO: '', INITIAL_BOARD: '', DEFAULT_YEAR: '1448', DEFAULT_TERM: '2' });
  w.esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  w.notify = Object.fromEntries(['success', 'warning', 'error', 'info'].map(kind => [kind, () => {}]));
  w.console.error = () => {};
  w.matchMedia = () => ({ matches: false });
  w.HTMLElement.prototype.scrollIntoView = () => {};
  const realSetTimeout = w.setTimeout.bind(w);
  w.setTimeout = (fn, ms = 0, ...args) => realSetTimeout(fn, 0, ...args);
  const boardData = (b = board) => ({ board: { ...b }, placements: placements.map(p => ({ ...p, board_id: b.id, course_name: p.course_code, is_locked: false, teacher: null })), slot_config: scenario.slot_config });
  w.fetch = async url => {
    requests.push(url);
    let body;
    if (url.startsWith('/ops/tw/scenarios/?')) body = { scenarios: [] };
    else if (url === '/ops/tw/scenarios/1/') body = { ok: true, scenario: { id: 1, name: 'Scn', status: 'draft' } };
    else if (url === '/ops/tw/boards/2/') body = boardData();
    else if (url === '/ops/tw/boards/3/') body = boardData(board3);
    else if (url.startsWith('/ops/tw/boards/?')) body = { boards: [board] };
    else if (url.endsWith('/conflicts/')) body = { overlaps: [], instructor_clashes: [], room_clashes: [] };
    else if (url.includes('/plan-lens/')) {
      body = { plan_lens: { plans: ['AI', 'AI2'], courses: {}, sections: {} } };
      if (url.includes('lanes=1')) body.board_lanes = lanes(url);
    } else body = { ok: true, candidates: [], instructors: [], summary: {} };
    return { ok: true, status: 200, headers: { get: () => null }, json: async () => body };
  };
  for (const file of ['shared-utils.js', 'timetable-meeting-policy.js', 'timetable-slot-config.js', 'timetable-section-teacher.js', 'timetable-programme-mark.js', 'timetable-said.js', 'timetable-lane-groups.js']) w.eval(read(`static/js/${file}`));
  w.eval(read('static/js/page-timetable-workspace-split.js') + '\n;globalThis.__splitAudit = { S };');
  await settle();
  const { S } = w.__splitAudit;
  S.scenarioId = 1; S.scenarioMeta = { id: 1, status: 'draft' }; S.boards = [board];
  S.cols = 1; S.rows = 1;
  S.panes[0].boardId = 2; S.panes[0].boardData = boardData();
  w.renderPane(0);
  return { w, d, S, requests };
}

const tabs = h => [...h.d.querySelectorAll('.tws-pane .gtab')].map(tab => tab.textContent.replace(/\s+/g, ' ').trim());
const cellsShown = h => [...h.d.querySelectorAll('.tws-pane .cell.filled')].map(cell => Number(cell.dataset.placementId)).sort((a, b) => a - b);
// What the pane shows, as a screen reader is told of its tables.
const status = h => `${h.d.querySelector('.tws-pane').dataset.about} `;
const health = h => h.d.querySelector('.tws-pane .pane-health')?.textContent;

test('split: a pane’s tabs are the board’s lanes, each showing its own sections; the pane names the lane', async t => {
  const h = await split(t);
  assert.deepEqual(tabs(h), ['G1 4 courses · 30 students', 'G2 1 course · 30 students'], 'before the lanes, the section groups');
  await h.w.loadPlanLens({ rerender: true });
  assert.ok(h.requests.includes('/ops/tw/scenarios/1/plan-lens/?lanes=1'));
  assert.deepEqual(tabs(h), ['AI 1', 'AI2 2', 'Shared 2']);
  assert.deepEqual(cellsShown(h), [10]);
  assert.match(status(h), /Term 6 · AI /);
  h.d.querySelectorAll('.tws-pane .gtab')[2].click();
  assert.deepEqual(cellsShown(h), [13, 14]);
  assert.match(status(h), /Term 6 · Shared /);
});

test('split: a later lens read keeps the tabs; a changed mark moves its section; Section number brings G1 and G2 back', async t => {
  let answer = LANES();
  const h = await split(t, { lanes: () => answer });
  await h.w.loadPlanLens({ rerender: true });
  const later = SECTIONS();
  later[112] = row('SHARED', 'mixed', { AI2: 7, DS2: 6 });
  later[110] = row('AI2', 'mark', { AI: 15 }, 'AI2');
  answer = LANES(later);
  await h.w.loadPlanLens({ rerender: true });
  assert.deepEqual(tabs(h), ['AI2 3', 'Shared 2'], 'CS289 S1 marked for AI2 moves; AI236 S2 stays until a re-sort');
  const section = h.d.querySelector('#twsGroupByToggle [data-group-by="section"]');
  section.click();
  assert.equal(h.w.localStorage.getItem('tw.boardGrouping'), 'section');
  assert.equal(section.getAttribute('aria-pressed'), 'true');
  assert.deepEqual(tabs(h), ['G1 4 courses · 30 students', 'G2 1 course · 30 students']);
});

test('split: a pane given another board opens on its first lane, not on the lane it showed before', async t => {
  const h = await split(t, { lanes: () => ({ ...LANES(), 3: LANES()[2] }) });
  h.S.boards.push(board3);
  await h.w.loadPlanLens({ rerender: true });
  h.d.querySelectorAll('.tws-pane .gtab')[2].click();
  assert.match(status(h), /Term 6 · Shared /);
  await h.w.setPaneBoard(0, 3);
  await settle();
  assert.match(status(h), /Term 8 · AI /, 'its first lane');
  assert.deepEqual(cellsShown(h), [10]);
});

test('split: a later lens read moves a section whose hand lane changed, as a changed mark does', async t => {
  let answer = LANES();
  const h = await split(t, { lanes: () => answer });
  await h.w.loadPlanLens({ rerender: true });
  const later = SECTIONS();
  later[110] = { ...row('SHARED', 'placed', { AI: 15 }), placed: 'SHARED', auto: { lane: 'AI', reason: 'share' } };
  answer = LANES(later);
  await h.w.loadPlanLens({ rerender: true });
  assert.deepEqual(tabs(h), ['AI2 2', 'Shared 3'], 'CS289 S1, put in Shared by hand, moves; the AI lane is empty now');
});

/* Lane health: "Can't register" per programme lane (counts only). */
const course = (code, students, reasons) => ({ key: code, code, students, reasons });
const HEALTH = () => ({ AI: { students: 4, courses: [course('CS289', 3, { full: 2, clash: 1 }), course('COE226', 1, { both: 1 })] } });
const withHealth = (health, lanes = LANES()) => ({ 2: { ...lanes[2], health } });
const healthOf = (h, lane) => h.d.querySelector(`#twGrid .tw-lane-head[data-lane="${lane}"] .tw-lane-health`);
const flat = node => node.textContent.replace(/\s+/g, ' ').trim();

test('health: a lane heading says how many cannot register and in which courses; a lane with none and Shared say nothing', async t => {
  const h = await classic(t, { lanes: () => withHealth(HEALTH()) });
  const node = healthOf(h, 'AI');
  assert.equal(node.dataset.tone, 'warning');
  assert.equal(node.querySelector('.ux-tone-icon').getAttribute('aria-hidden'), 'true');
  assert.equal(node.querySelector('.tw-lane-health-say').textContent, "Can't register: 4");
  assert.equal(flat(node.querySelector('.tw-lane-health-list')), 'CS289: full, clash (3) · COE226: full or clash (1)');
  assert.equal(node.querySelector('.tw-lane-health-list bdi').textContent, 'CS289');
  assert.match(node.title, /^AI students who can't register on this board: 4\./);
  assert.ok(h.d.querySelector('#twGrid .tw-lane-head[data-lane="AI"]').children.length, 'the heading holds it before the tone counts');
  assert.equal(node.nextElementSibling.className, 'tw-lane-tones');
  assert.equal(healthOf(h, 'AI2'), null);
  assert.equal(healthOf(h, 'SHARED'), null);
  const shared = withHealth({ SHARED: HEALTH().AI });
  const again = await classic(t, { lanes: () => shared });
  assert.equal(healthOf(again, 'SHARED'), null, 'Shared never shows health');
});

test('health: three courses are listed; the rest are "+N more" to the eye and named in hidden text', async t => {
  const many = { AI: { students: 9, courses: [course('A1', 5, { full: 5 }), course('B2', 4, { clash: 4 }), course('C3', 3, { other: 3 }), course('D4', 2, { full: 1, clash: 1 }), course('E5', 1, { both: 1 })] } };
  const h = await classic(t, { lanes: () => withHealth(many) });
  const list = healthOf(h, 'AI').querySelector('.tw-lane-health-list');
  const more = list.querySelector('.tw-lane-health-more');
  assert.equal(more.getAttribute('aria-hidden'), 'true');
  assert.match(more.textContent, /\+2 more/);
  const hidden = list.querySelector('.visually-hidden');
  assert.equal(flat(hidden).replace(/[⁦⁩]/g, ''), '· D4: full, clash (2) · E5: full or clash (1)');
  assert.equal(list.querySelectorAll('bdi').length, 3, 'only three codes are drawn');
  assert.match(healthOf(h, 'AI').title.replace(/[⁦⁩]/g, ''), /D4: full, clash \(2\) · E5: full or clash \(1\)/);
});

test('health: a later lanes answer updates the heading in place, the board is not drawn again', async t => {
  let answer = withHealth({});
  const h = await classic(t, { lanes: () => answer });
  assert.equal(healthOf(h, 'AI'), null);
  const cardNode = card(h, 10), headNode = h.d.querySelector('#twGrid .tw-lane-head[data-lane="AI"]');
  answer = withHealth(HEALTH());
  h.w.TW.dataVersion++;
  await h.w.refreshWorkspaceQuality(true, { lens: true });
  await settle();
  assert.equal(flat(healthOf(h, 'AI').querySelector('.tw-lane-health-say')), "Can't register: 4");
  assert.equal(card(h, 10), cardNode, 'same card node');
  assert.equal(h.d.querySelector('#twGrid .tw-lane-head[data-lane="AI"]'), headNode, 'same heading node');
  answer = withHealth({ AI: { students: 1, courses: [course('CS289', 1, { full: 1 })] } });
  h.w.TW.dataVersion++;
  await h.w.refreshWorkspaceQuality(true, { lens: true });
  await settle();
  assert.equal(healthOf(h, 'AI').querySelector('.tw-lane-health-say').textContent, "Can't register: 1");
  assert.equal(h.d.querySelectorAll('#twGrid .tw-lane-health').length, 1);
  answer = withHealth({});
  h.w.TW.dataVersion++;
  await h.w.refreshWorkspaceQuality(true, { lens: true });
  await settle();
  assert.equal(healthOf(h, 'AI'), null, 'a lane that recovered loses its badge');
  assert.equal(card(h, 10), cardNode);
});

test('health: in Arabic the words are Arabic and the course codes stay isolated', async t => {
  const h = await classic(t, { arabic: true, lanes: () => withHealth(HEALTH()) });
  const node = healthOf(h, 'AI');
  assert.equal(node.querySelector('.tw-lane-health-say').textContent, 'تعذّر التسجيل: 4');
  assert.equal(flat(node.querySelector('.tw-lane-health-list')), 'CS289: ممتلئة، تعارض (3) · COE226: ممتلئة أو تعارض (1)');
  assert.match(node.title, /^طلاب AI الذين تعذّر تسجيلهم في هذه اللوحة: 4\./);
  assert.match(node.title, /\u2066CS289\u2069/);
});

test('health, split: a lane tab shows a warning dot with hidden words, and the line under the table says it of the open lane', async t => {
  const h = await split(t, { lanes: () => withHealth(HEALTH()) });
  await h.w.loadPlanLens({ rerender: true });
  const [ai, ai2] = h.d.querySelectorAll('.tws-pane .gtab');
  assert.equal(ai.querySelector('.tws-lane-health').getAttribute('aria-hidden'), 'true');
  assert.equal(ai.querySelector('.visually-hidden').textContent, "Can't register: 4");
  assert.equal(ai2.querySelector('.tws-lane-health'), null);
  assert.equal(health(h), "Can't register: 4");
  ai2.click();
  assert.equal(health(h), undefined);
  assert.equal(h.d.querySelectorAll('.tws-pane .gtab')[2].querySelector('.tws-lane-health'), null, 'Shared has none');
});

test('health, split: a later read brings it; Arabic words', async t => {
  let answer = withHealth({});
  const h = await split(t, { lanes: () => answer, arabic: true });
  await h.w.loadPlanLens({ rerender: true });
  assert.equal(h.d.querySelector('.tws-pane .tws-lane-health'), null);
  answer = withHealth(HEALTH());
  await h.w.loadPlanLens({ rerender: true });
  assert.equal(h.d.querySelector('.tws-pane .gtab .visually-hidden').textContent, 'تعذّر التسجيل: 4');
  assert.equal(health(h), 'تعذّر التسجيل: 4');
});

/* ── With Shared (PR 4; display only) ── */
const focusLane = async (h, lane) => { h.d.querySelector(`#twLaneChips [data-lane-focus="${lane}"]`).click(); await settle(); };
const toggle = h => h.d.querySelector('#twLaneChips [data-with-shared]');
const overlayCards = h => [...h.d.querySelectorAll('#twGrid .tw-card[data-overlay="shared"]')].map(node => Number(node.dataset.placementId)).sort();
const key = (h, id, k, code) => card(h, id).dispatchEvent(new h.w.KeyboardEvent('keydown', { key: k, code, bubbles: true, cancelable: true }));
const OVERLAY_TEXT = 'This Shared section is shown for reference. Show the Shared lane to change it.';

test('With Shared: the toggle is only on a programme lane shown alone that has Shared sections its students take', async t => {
  const h = await classic(t);
  assert.equal(toggle(h), null, 'All lanes: none');
  await focusLane(h, 'SHARED');
  assert.equal(toggle(h), null, 'Shared itself: none');
  await focusLane(h, 'AI');
  assert.ok(toggle(h), 'AI students sit in a Shared section');
  assert.equal(toggle(h).tagName, 'BUTTON');
  assert.equal(toggle(h).type, 'button');
  assert.equal(toggle(h).getAttribute('aria-pressed'), 'false');
  assert.equal(toggle(h).textContent.trim(), 'With Shared');
  assert.equal(toggle(h).title, 'Also show the Shared sections AI students take');
  // No Shared section holds this lane's students: nothing to show.
  const none = SECTIONS();
  none[113] = row('SHARED', 'mixed', { DS: 20, AI2: 14, DS2: 2 });
  const quiet = await classic(t, { lanes: () => LANES(none) });
  await focusLane(quiet, 'AI');
  assert.equal(toggle(quiet), null, 'no Shared section with AI students: no toggle');
});

test('With Shared on: the lane draws the Shared sections its students take, as dashed reference cards that cannot be dragged; off, they are gone', async t => {
  const h = await classic(t);
  await focusLane(h, 'AI');
  assert.deepEqual(overlayCards(h), []);
  toggle(h).click();
  await settle();
  assert.deepEqual(overlayCards(h), [13], 'AI students are in ENGL214 (113), not in IS124 (114)');
  const node = card(h, 13);
  assert.ok(node.classList.contains('is-overlay'));
  assert.equal(node.draggable, false);
  assert.equal(node.dataset.twMovable, 'false');
  assert.equal(node.querySelector('.tw-card-overlay').textContent, 'Shared');
  assert.equal(node.closest('[role="grid"]').dataset.group, 'lane:AI', 'drawn in the AI lane');
  assert.ok(card(h, 10) && !card(h, 10).classList.contains('is-overlay'), 'the lane’s own card is plain');
  assert.equal(card(h, 10).draggable, true);
  assert.equal(toggle(h).getAttribute('aria-pressed'), 'true');
  assert.equal(h.w.localStorage.getItem('tw.withShared'), '1');
  assert.equal(h.d.querySelector('#twGrid .tw-lane-head[data-lane="AI"] .tw-group-meta').textContent, '1 section · with 1 Shared section');
  assert.ok(h.d.getElementById('twLegendOverlay'), 'the legend says what dashed means');
  assert.match(h.d.getElementById('twLegendOverlay').textContent, /Dashed: a Shared section this lane's students also take/);
  // A redraw keeps them; the other lane has its own.
  h.w.renderGrid();
  assert.deepEqual(overlayCards(h), [13]);
  await focusLane(h, 'AI2');
  assert.deepEqual(overlayCards(h), [13, 14], 'AI2 students are in both Shared sections');
  assert.deepEqual(h.d.querySelectorAll('#twGrid [role="grid"][data-group="lane:SHARED"]').length, 0, 'the Shared lane itself is not drawn');
  await focusLane(h, 'AI');
  toggle(h).click();
  await settle();
  assert.deepEqual(overlayCards(h), []);
  assert.equal(card(h, 13), null);
  assert.equal(h.d.getElementById('twLegendOverlay'), null);
  assert.equal(h.w.localStorage.getItem('tw.withShared'), '0');
  assert.deepEqual(h.posts, [], 'display only: nothing is written');
});

test('With Shared is kept in this browser: a board opened again starts with it on', async t => {
  const h = await classic(t, { withShared: '1' });
  assert.equal(h.w.TW.withShared, true);
  await focusLane(h, 'AI');
  assert.deepEqual(overlayCards(h), [13]);
  assert.equal(toggle(h).getAttribute('aria-pressed'), 'true');
  const off = await classic(t, { withShared: '0' });
  await focusLane(off, 'AI');
  assert.deepEqual(overlayCards(off), []);
});

test('With Shared: an overlay card refuses G, a time move and a room change in words; L still puts it in a lane, and then it is a lane card', async t => {
  const h = await classic(t, { withShared: '1' });
  await focusLane(h, 'AI');
  const refused = () => h.notes.filter(([type, text]) => type === 'warning' && text === OVERLAY_TEXT).length;
  card(h, 13).focus();
  key(h, 13, 'g', 'KeyG');
  assert.equal(refused(), 1, 'G');
  key(h, 13, 'm', 'KeyM');
  assert.equal(refused(), 2, 'a time move');
  key(h, 13, 'r', 'KeyR');
  assert.equal(refused(), 3, 'a room change');
  assert.equal(h.w.cardActionRefusal('group', h.w.TW.placements.find(p => p.id === 13)).code, 'overlay');
  assert.equal(h.w.cardActionRefusal('lane', h.w.TW.placements.find(p => p.id === 13)), '');
  assert.equal(h.w.cardActionRefusal('move', h.w.TW.placements.find(p => p.id === 10)), '', 'the lane’s own card is not refused');
  // Selection's buttons for it follow the same refusal.
  card(h, 13).click();
  await settle();
  const buttons = [...h.d.querySelectorAll('#twRightBody [data-tw-action]')];
  assert.ok(buttons.length > 0);
  buttons.forEach(button => assert.equal(button.disabled, button.dataset.twAction !== 'lane', `${button.dataset.twAction}`));
  assert.match(h.d.getElementById('twSelActionNote').textContent, /shown for reference/);
  assert.deepEqual(h.posts, []);
  // L opens the lane dialog and the section moves into AI: now a lane card.
  pressL(h, 13);
  assert.ok(h.d.getElementById('twLaneDialog').open || h.d.getElementById('twLaneDialog').hasAttribute('open'));
  await choose(h, 'AI');
  assert.deepEqual(lanePosts(h), [{ board_id: 2, term_section_id: 113, lane: 'AI' }]);
  assert.equal(card(h, 13).dataset.overlay, undefined);
  assert.equal(card(h, 13).draggable, true);
  assert.equal(card(h, 13).closest('[role="grid"]').dataset.group, 'lane:AI');
  assert.deepEqual(overlayCards(h), [], 'no longer an overlay');
});

test('With Shared: overlay cards are not counted in the lane heading’s tones (but are in its matches), and dim like any card', async t => {
  const h = await classic(t, { withShared: '1' });
  await focusLane(h, 'AI');
  h.w.applyGridView(new Map([['13', { tone: 'critical' }], ['10', { tone: 'warning' }]]));
  const tones = [...h.d.querySelectorAll('#twGrid .tw-lane-head[data-lane="AI"] .tw-lane-tone')].map(mark => [mark.dataset.tone, mark.hidden, mark.querySelector('.tw-lane-n').textContent]);
  assert.deepEqual(tones, [['critical', true, '0'], ['warning', false, '1']], 'the overlay’s critical card is not the lane’s');
  const search = h.d.getElementById('twSearch');
  search.value = 'ENGL214';
  search.dispatchEvent(new h.w.Event('input', { bubbles: true }));
  await settle();
  assert.equal(card(h, 13).hasAttribute('data-dim') && card(h, 13).dataset.dim !== '', false, 'the match is not dimmed');
  assert.notEqual(card(h, 10).dataset.dim, '', 'the lane’s own card dims');
  assert.match(h.d.querySelector('#twGrid .tw-lane-head[data-lane="AI"] .tw-group-meta').textContent, /^1 section · with 1 Shared section · 1 /, 'the match is an overlay card: a visible match, counted');
  search.value = 'CS289';
  search.dispatchEvent(new h.w.Event('input', { bubbles: true }));
  await settle();
  assert.equal(card(h, 13).dataset.dim, 'filter', 'an overlay card dims like any card');
  assert.match(h.d.querySelector('#twGrid .tw-lane-head[data-lane="AI"] .tw-group-meta').textContent, /^1 section · with 1 Shared section · 1 /);
});

test('With Shared: Selection holds Lock, Remove and the pattern button for an overlay card; a normal card is unchanged; direct calls refuse', async t => {
  const h = await classic(t, { withShared: '1' });
  await focusLane(h, 'AI');
  const held = () => ['lock', 'remove'].map(k => h.d.querySelector(`#twRightBody [data-focus-key="${k}"]`));
  card(h, 10).click();
  await settle();
  held().forEach(b => { assert.equal(b.disabled, false); assert.equal(b.hasAttribute('data-tw-hold'), false); });
  card(h, 13).click();
  await settle();
  held().forEach(b => { assert.equal(b.disabled, true); assert.equal(b.hasAttribute('data-tw-hold'), true); });
  assert.match(h.d.getElementById('twSelActionNote').textContent, /shown for reference/);
  const before = h.notes.length, requests = h.requests.length;
  await h.w.toggleLock(13);
  await h.w.removePlacement(13);
  await h.w.chooseEnglishWorkspacePattern({ type: 'move', placement_id: 13 });
  assert.equal(h.requests.length, requests, 'no request');
  assert.deepEqual(h.notes.slice(before).map(n => n[1]), [OVERLAY_TEXT, OVERLAY_TEXT, OVERLAY_TEXT]);
  // A normal card still locks.
  await h.w.toggleLock(10);
  assert.ok(h.requests.slice(requests).some(url => url.includes('/placements/10/lock/')));
});

test('With Shared off: the section’s Selection buttons are live again and the note is gone', async t => {
  const h = await classic(t, { withShared: '1' });
  await focusLane(h, 'AI');
  card(h, 13).click();
  await settle();
  const buttons = () => [...h.d.querySelectorAll('#twRightBody [data-tw-action], #twRightBody [data-focus-key="lock"], #twRightBody [data-focus-key="remove"]')];
  assert.ok(buttons().some(b => b.disabled));
  toggle(h).click();
  await settle();
  assert.equal(overlayCards(h).length, 0);
  assert.ok(h.d.getElementById('twRightBody').querySelector('[data-tw-action]'), 'Selection still shows the section');
  buttons().forEach(b => assert.equal(b.disabled, false, b.dataset.focusKey || b.dataset.twAction));
  const note = h.d.getElementById('twSelActionNote');
  assert.ok(!note || note.hidden || note.textContent === '', 'the note is gone');
});

test('With Shared: the toggle is a stop of the lanes toolbar; the keyboard stays on it after a click', async t => {
  const h = await classic(t);
  await focusLane(h, 'AI');
  const stops = () => [...h.d.querySelectorAll('#twLaneTools .tw-lane-pick, #twLaneTools #twLaneResort')];
  const name = control => (control.id === 'twLaneResort' ? 'resort' : control.dataset.focusKey);
  assert.equal(name(stops().at(-2)), 'with-shared', 'after the lanes, before Re-sort');
  assert.equal(toggle(h).tabIndex, -1, 'one Tab stop: the lane shown');
  const press = k => h.d.activeElement.dispatchEvent(new h.w.KeyboardEvent('keydown', { key: k, bubbles: true, cancelable: true }));
  stops().find(control => control.dataset.laneFocus === 'AI').focus();
  press('ArrowRight'); press('ArrowRight'); press('ArrowRight');
  assert.equal(h.d.activeElement.dataset.focusKey, 'with-shared', 'arrows reach it');
  h.d.activeElement.click();
  await settle();
  assert.equal(h.d.activeElement.dataset.focusKey, 'with-shared', 'the keyboard stays on it');
  assert.equal(toggle(h).getAttribute('aria-pressed'), 'true');
  assert.equal(toggle(h).tabIndex, 0);
  assert.deepEqual(overlayCards(h), [13]);
});

test('With Shared: in Arabic the words are Arabic', async t => {
  const h = await classic(t, { arabic: true, withShared: '1' });
  await focusLane(h, 'AI');
  assert.equal(toggle(h).textContent.trim(), 'مع المشتركة');
  assert.equal(toggle(h).title, 'اعرض أيضاً الشعب المشتركة التي يأخذها طلاب AI');
  assert.equal(card(h, 13).querySelector('.tw-card-overlay').textContent, 'مشتركة');
  assert.equal(h.d.querySelector('#twGrid .tw-lane-head[data-lane="AI"] .tw-group-meta').textContent, 'شعبة واحدة · مع شعبة مشتركة واحدة');
  assert.match(h.d.getElementById('twLegendOverlay').textContent, /مُتقطّعة: شعبة مشتركة يأخذها طلاب هذا المسار أيضاً/);
  const notes = h.notes.length;
  card(h, 13).focus();
  key(h, 13, 'g', 'KeyG');
  assert.deepEqual(h.notes.slice(notes), [['warning', 'هذه الشعبة المشتركة معروضة للاطلاع. اعرض مسار المشتركة لتعديلها.']]);
});

/* ── Groups on the split page (PR 4; display only) ── */
const subtabs = h => [...h.d.querySelectorAll('.tws-pane .gsubtab')].map(b => b.textContent.replace(/\s+/g, ' ').trim());
const subtab = (h, n) => h.d.querySelector(`.tws-pane .gsubtab[data-lane-group="${n}"]`);
const splitGrouped = (t, opts = {}) => split(t, { placements: GROUPED, lanes: () => GROUPED_LANES(), ...opts });
const openAi2 = async h => { await h.w.loadPlanLens({ rerender: true }); [...h.d.querySelectorAll('.tws-pane .gtab')].find(tab => /AI2/.test(tab.textContent)).click(); };
const packOf = h => h.w.splitPackLane(GROUPED.filter(p => [20, 21, 22, 23].includes(p.id)), 2);

test('split groups: a lane with two groups shows All groups, G1 and G2; a choice shows only its sections and the pane names it', async t => {
  const h = await splitGrouped(t);
  await openAi2(h);
  assert.deepEqual(subtabs(h), ['All groups', 'G1', 'G2']);
  assert.equal(h.d.querySelector('.tws-pane .gsubtabs').getAttribute('aria-label'), 'AI2 groups');
  assert.equal(subtab(h, 0).getAttribute('aria-pressed'), 'true');
  // Sections 20 and 22 both sit on Monday 09:00: their cell shows both.
  assert.deepEqual(cellsShown(h), [20, 21, 22, 23]);
  assert.equal(JSON.stringify(packOf(h).groups), '[[120,123],[121,122]]');
  subtab(h, 2).click();
  assert.deepEqual(cellsShown(h), [21, 22]);
  assert.match(status(h), /Term 6 · AI2 · G2/);
  assert.equal(subtab(h, 2).getAttribute('aria-pressed'), 'true');
  assert.equal(h.d.activeElement, subtab(h, 2), 'the keyboard stays on the sub-tab after the redraw');
  assert.match(h.d.querySelector('.tws-pane .pane-count').title, /^2 classes/);
});

test('split groups: a lane tab click goes back to all groups; a lane with one group and no pin shows no sub-tabs', async t => {
  const h = await splitGrouped(t);
  await openAi2(h);
  subtab(h, 1).click();
  assert.deepEqual(cellsShown(h), [20, 23]);
  const tabsNow = [...h.d.querySelectorAll('.tws-pane .gtab')];
  tabsNow.find(tab => /AI2/.test(tab.textContent)).click();
  assert.equal(h.S.panes[0].laneGroup, null);
  assert.deepEqual(cellsShown(h), [20, 21, 22, 23]);
  tabsNow.find(tab => /^AI /.test(tab.textContent.trim())).click();
  assert.equal(h.d.querySelector('.tws-pane .gsubtabs'), null, 'one section: no sub-tabs');
  assert.doesNotMatch(status(h), /G1/);
});

test('split groups: a pin in the lanes rows is honoured, and one made later takes effect', async t => {
  let answer = GROUPED_LANES();
  answer[2].sections[120] = { ...answer[2].sections[120], group: 2 };
  const h = await splitGrouped(t, { lanes: () => answer });
  await openAi2(h);
  subtab(h, 2).click();
  assert.deepEqual(cellsShown(h), [20, 23], 'AI236 S1 is pinned to G2: G2 is no longer 21 + 22');
  answer = GROUPED_LANES();
  answer[2].sections[120] = { ...answer[2].sections[120], group: 1 };
  await h.w.loadPlanLens({ rerender: true });
  assert.deepEqual(cellsShown(h), [21, 22], 'the later pin moved AI236 S1 to G1');
  assert.equal(h.S.panes[0].laneGroup, 2, 'the group stays while it exists');
});

test('split groups: a later read keeps the chosen group while it exists and drops it when it does not', async t => {
  let answer = GROUPED_LANES();
  const h = await splitGrouped(t, { lanes: () => answer });
  await openAi2(h);
  subtab(h, 2).click();
  await h.w.loadPlanLens({ rerender: true });
  assert.equal(h.S.panes[0].laneGroup, 2);
  assert.equal(subtab(h, 2).getAttribute('aria-pressed'), 'true');
  // Three sections of the lane leave: one group is left, no sub-tabs, all shown.
  answer = GROUPED_LANES();
  h.S.panes[0].boardData.placements = h.S.panes[0].boardData.placements.filter(p => ![21, 22, 23].includes(p.id));
  await h.w.loadPlanLens({ rerender: true });
  h.w.renderPane(0);
  assert.equal(h.S.panes[0].laneGroup, null);
  assert.equal(h.d.querySelector('.tws-pane .gsubtabs'), null);
  assert.deepEqual(cellsShown(h), [20]);
});

test('split groups: Arabic words, and another board starts on all groups', async t => {
  const h = await splitGrouped(t, { arabic: true, lanes: () => ({ ...GROUPED_LANES(), 3: GROUPED_LANES()[2] }) });
  h.S.boards.push(board3);
  await h.w.loadPlanLens({ rerender: true });
  [...h.d.querySelectorAll('.tws-pane .gtab')].find(tab => /AI2/.test(tab.textContent)).click();
  assert.deepEqual(subtabs(h), ['كل المجموعات', 'G1', 'G2']);
  assert.equal(h.d.querySelector('.tws-pane .gsubtabs').getAttribute('aria-label'), 'مجموعات AI2');
  subtab(h, 1).click();
  assert.match(status(h), /AI2 · G1/);
  await h.w.setPaneBoard(0, 3);
  await settle();
  assert.equal(h.S.panes[0].laneGroup, null);
});

test('split groups: a chosen group past the lane\u2019s group count, or kept across a change of lane, is dropped', async t => {
  const h = await splitGrouped(t);
  await openAi2(h);
  h.S.panes[0].laneGroup = 3;
  h.w.renderPane(0);
  assert.equal(h.S.panes[0].laneGroup, null, 'only two groups exist');
  subtab(h, 2).click();
  assert.equal(h.S.panes[0].laneGroup, 2);
  h.S.panes[0].groupKey = 'AI';
  h.w.renderPane(0);
  assert.match(status(h), /AI /, 'the pane moved to the AI lane without a tab click');
  h.S.panes[0].groupKey = 'AI2';
  h.w.renderPane(0);
  assert.equal(h.S.panes[0].laneGroup, null, 'back on AI2 it starts on all groups');
  assert.deepEqual(cellsShown(h), [20, 21, 22, 23]);
});

test('split groups: a group chosen in one lane is not carried to another lane that also has groups', async t => {
  const answer = GROUPED_LANES();
  answer[2].sections[120] = row('AI', 'share', { AI: 20 });
  answer[2].sections[121] = row('AI', 'share', { AI: 20 });
  const h = await splitGrouped(t, { lanes: () => answer });
  await h.w.loadPlanLens({ rerender: true });
  h.d.querySelectorAll('.tws-pane .gtab')[0].click();
  assert.deepEqual(subtabs(h), ['All groups', 'G1', 'G2']);
  subtab(h, 2).click();
  assert.equal(h.S.panes[0].laneGroup, 2);
  h.S.panes[0].groupKey = 'AI2';
  h.w.renderPane(0);
  assert.deepEqual(subtabs(h), ['All groups', 'G1', 'G2'], 'AI2 has groups too');
  assert.equal(h.S.panes[0].laneGroup, null);
  assert.equal(subtab(h, 0).getAttribute('aria-pressed'), 'true');
});

test('split groups: a later read that leaves the lane fewer groups (still more than one) shows every group again', async t => {
  let answer = GROUPED_LANES();
  answer[2].sections[120] = { ...answer[2].sections[120], group: 3 };
  const h = await splitGrouped(t, { lanes: () => answer });
  await openAi2(h);
  assert.deepEqual(subtabs(h), ['All groups', 'G1', 'G2', 'G3'], 'the pin past the end adds a group');
  subtab(h, 3).click();
  assert.equal(h.S.panes[0].laneGroup, 3);
  assert.match(status(h), /AI2 · G3/);
  // The pin moves to G2: the lane has two groups now, so G3 is gone.
  answer = GROUPED_LANES();
  answer[2].sections[120] = { ...answer[2].sections[120], group: 2 };
  await h.w.loadPlanLens({ rerender: true });
  assert.deepEqual(subtabs(h), ['All groups', 'G1', 'G2'], 'still more than one group');
  assert.equal(h.S.panes[0].laneGroup, null);
  assert.doesNotMatch(status(h), /G3/);
  assert.deepEqual(cellsShown(h), [20, 21, 22, 23], 'every group again, not an empty pane');
});

test('split groups: a pane that falls to another lane with groups, because its lane left, starts on all groups', async t => {
  let answer = GROUPED_LANES();
  const h = await splitGrouped(t, { lanes: () => answer });
  await openAi2(h);
  subtab(h, 2).click();
  assert.equal(h.S.panes[0].laneGroup, 2);
  assert.match(status(h), /AI2 · G2/);
  // AI2 leaves: its four sections are put in Shared by hand. The pane keeps its place (second tab) and lands on Shared,
  // which has two groups too, so G2 is a group it could keep: only the change of lane resets it.
  answer = GROUPED_LANES();
  [120, 121, 122, 123].forEach(id => { answer[2].sections[id] = { ...row('SHARED', 'placed', { AI2: 10, DS: 10 }), placed: 'SHARED', auto: { lane: 'AI2', reason: 'share' } }; });
  await h.w.loadPlanLens({ rerender: true });
  assert.deepEqual(tabs(h), ['AI 1', 'Shared 4']);
  assert.match(status(h), /Shared/);
  assert.deepEqual(subtabs(h), ['All groups', 'G1', 'G2'], 'Shared has groups of its own');
  assert.equal(h.S.panes[0].laneGroup, null);
  assert.doesNotMatch(status(h), /G2/);
  assert.deepEqual(cellsShown(h), [20, 21, 22, 23]);
});
