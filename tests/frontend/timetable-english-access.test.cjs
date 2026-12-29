// English access on the classic workspace page (docs/ENGLISH-ACCESS-DOR.md H.37):
// the publish check's english_access_blocked warning in English and Arabic, and
// the Issues row built from the quality check's english_access.pairs, beside the
// "Can't register" rows. Run by tests/test_english_access_workspace.py.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const { JSDOM } = require('jsdom');
const root = path.join(__dirname, '../..');
const source = fs.readFileSync(path.join(root, 'static/js/page-timetable-workspace.js'), 'utf8');
const template = fs.readFileSync(path.join(root, 'core/templates/core/timetable_workspace.html'), 'utf8');
const settle = () => new Promise(resolve => setImmediate(resolve));
const wait = async condition => { for (let i = 0; i < 80; i++) { if (condition()) return; await settle(); } assert.fail('UI did not settle'); };
const scenario = { id: 1, name: 'Real scenario copy', status: 'draft', slot_config: [
  { label: '09:00', start: '09:00', end: '10:15' }, { label: '14:45', start: '14:45', end: '16:00' }, { label: '16:00', start: '16:00', end: '17:15' }] };
const board = { id: 2, label: 'Term 2', nominal_term: 2, primary_count: 1 };
const quality = { ok: true, scenario_id: 1, instructor: { assessed: true, working_days: 18, idle_minutes: 780 }, soft_seats: { assessed: true, unresolved: 0 },
  rooms: { assessed: true, shortages: 0, details: [] }, assigned_student_clashes: { assessed: true, count: 0 } };
const quiet = { summary: { critical: 0, warning: 0 }, overlaps: [], instructor_clashes: [], room_clashes: [], cross_board_conflicts: [], hard_overlap_threshold: 20 };
const ISO = text => `⁦${text}⁩`;
const CODES = ['ENG101', 'ENG102'];
const STAT = 'STAT103::STATISTICS';
const eng = code => `${code}::ENGLISH_LANGUAGE_SKILLS`;

// The page as timetable-workspace.test.cjs loads it: the template without its
// scripts, the shared modules, then the page's own script.
async function harness(t, { placements, q = quality, readiness = null, arabic = false, dialogs = [], hang = () => false }) {
  const html = template.replace(/<script[\s\S]*?<\/script>/g, '').replace(/{%[\s\S]*?%}/g, '').replace(/{{[\s\S]*?}}/g, '');
  const dom = new JSDOM(html, { runScripts: 'outside-only', url: 'http://localhost/timetable-workspace/' });
  t.after(() => dom.window.close());
  const w = dom.window, d = w.document, errors = [];
  w.addEventListener('error', e => errors.push(e.error));
  w.eval(fs.readFileSync(path.join(root, 'static/js/shared-utils.js'), 'utf8'));
  w.LANGUAGE_CODE = arabic ? 'ar' : 'en';
  d.documentElement.lang = arabic ? 'ar' : 'en';
  w._injectCsrf = x => x;
  w.esc = x => String(x ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  w.debounce = fn => fn;
  w.notify = Object.fromEntries(['error', 'warning', 'success'].map(type => [type, () => {}]));
  w.dlg = { confirm: async options => { dialogs.push(options); return false; } };
  w.fetch = async url => {
    if (hang(url)) await new Promise(() => {});  // a request still in flight
    let answer;
    if (url.startsWith('/ops/tw/scenarios/?')) answer = { scenarios: [scenario] };
    else if (url === '/ops/tw/scenarios/1/') answer = { scenario, active_job: null };
    else if (url.includes('/quality/')) answer = q;
    else if (url.startsWith('/ops/tw/boards/?')) answer = { boards: [board] };
    else if (url === '/ops/tw/boards/2/') answer = { placements, slot_config: scenario.slot_config };
    else if (url.includes('/conflicts/')) answer = quiet;
    else if (url.includes('/readiness/')) answer = { readiness: readiness || { ready: true, blockers: [], warnings: [], blocker_items: [], warning_items: [] } };
    else if (url.includes('/capacity/')) answer = { courses: [], totals: {} };
    else if (url.includes('/budget/')) answer = { budget: [] };
    else if (url.includes('/unplaced/')) answer = { unplaced: [] };
    else assert.fail(`Unexpected request ${url}`);
    return { ok: true, status: 200, json: async () => answer };
  };
  d.getElementById('twYear').value = '1448'; d.getElementById('twTerm').value = '1';
  for (const name of ['timetable-meeting-policy.js', 'timetable-slot-config.js', 'timetable-section-teacher.js', 'timetable-programme-mark.js', 'timetable-said.js',
    'timetable-room-choice.js', 'timetable-hotspots.js', 'ux-controls.js']) {
    w.eval(fs.readFileSync(path.join(root, 'static/js', name), 'utf8'));
  }
  w.eval(source);
  await wait(() => d.getElementById('twScenario').options.length === 2);
  d.getElementById('twScenario').value = '1';
  await w.onScenarioChange();
  return { w, d, errors, dialogs };
}

const placed = (id, extra) => ({ id, board_id: 2, term_section_id: id + 100, section: 'S1', day: 'MON', start_time: '16:00', end_time: '17:15', room: 'R1',
  meetings: [], available_capacity: 50, needs_room: true, room_state: 'assigned', is_online: false, shared_with_other_scenario: false, ...extra });
const stat = (id, section, start, end) => placed(id, { course_code: 'STAT103', course_key: STAT, section, start_time: start, end_time: end });
const english = (id, code) => placed(id, { course_code: code, course_key: eng(code), day: 'SUN', start_time: '13:00', end_time: '16:00', room: '', needs_room: false });
const other = id => placed(id, { course_code: 'AI10', course_key: 'AI10::NETS', day: 'TUE', start_time: '09:00', end_time: '10:15' });
// The incident's band: both English sections PM, STAT103 S2 in the English hours.
const pairOf = code => ({ english: eng(code), course: STAT, co_course: STAT, shared: 77, need: 77, flow: 50, shortfall: 27,
  classes: { N: 50, A: 50, P: 0, X: 0 }, students: { AM: 0, PM: 77, both: 0, blocked: 0 }, binding_sections: [`${STAT}_S2`] });
const bandOf = (pairs, code = 'ENG102') => ({ violations: pairs.reduce((n, p) => n + p.shortfall, 0), blocked_students: 0, time_unseated: 0,
  by_course: { [eng(code)]: { demand: 77 } }, pairs, capacity_short: { [eng(code)]: 0 } });
const board2 = code => [stat(20, 'S1', '16:00', '17:15'), stat(21, 'S2', '14:45', '16:00'), english(22, code), other(23)];

const englishRows = h => { h.w.renderRightPanel('issues'); return [...h.d.querySelectorAll('#twRightBody .tw-issue-group[data-group="registration"] .tw-issue-row')]; };
const rowText = row => [...row.children].map(c => c.textContent);
const card = (h, id) => h.d.querySelector(`.tw-card[data-placement-id="${id}"]`);
const tone = (h, id) => ['critical', 'warning'].find(name => card(h, id)?.classList.contains(name)) || '';
const item = (code, count, blocking = ['STAT103 S2']) => ({ code: 'english_access_blocked', board_id: null, board_label: null, count,
  params: { english_code: code, english_key: eng(code), course_code: 'STAT103', course_key: STAT, shared: 77, blocking_sections: blocking } });

test('the publish check’s English access warning is worded in English and Arabic, its codes isolated', async t => {
  for (const code of CODES) {
    const en = await harness(t, { placements: [other(23)] });
    assert.equal(en.w.readinessItemText(item(code, 27)),
      `English access: ${ISO(code)} × ${ISO('STAT103')}: 27 students who need both cannot take both (in the English hours: ${ISO('STAT103 S2')}).`);
    assert.equal(en.w.readinessItemText(item(code, 1, [])),
      `English access: ${ISO(code)} × ${ISO('STAT103')}: 1 student who needs both cannot take both.`);
    assert.equal(en.w.readinessItemText(item(code, 2, ['STAT103 S2', 'STAT103 S3'])),
      `English access: ${ISO(code)} × ${ISO('STAT103')}: 2 students who need both cannot take both (in the English hours: ${ISO('STAT103 S2')}, ${ISO('STAT103 S3')}).`);
    const ar = await harness(t, { placements: [other(23)], arabic: true });
    assert.equal(ar.w.readinessItemText(item(code, 27)),
      `إتاحة الإنجليزية: ${ISO(code)} × ${ISO('STAT103')}: 27 طالباً يحتاجون المقررين ولا يستطيعون أخذهما معاً (في ساعات الإنجليزية: ${ISO('STAT103 S2')}).`);
    assert.equal(ar.w.readinessItemText(item(code, 2, [])),
      `إتاحة الإنجليزية: ${ISO(code)} × ${ISO('STAT103')}: طالبان يحتاجان المقررين ولا يستطيعان أخذهما معاً.`);
    assert.equal(ar.w.readinessItemText(item(code, 1, [])),
      `إتاحة الإنجليزية: ${ISO(code)} × ${ISO('STAT103')}: طالب واحد يحتاج المقررين ولا يستطيع أخذهما معاً.`);
    assert.equal(ar.w.readinessItemText(item(code, 5, ['STAT103 S2', 'STAT103 S3'])),
      `إتاحة الإنجليزية: ${ISO(code)} × ${ISO('STAT103')}: 5 طلاب يحتاجون المقررين ولا يستطيعون أخذهما معاً (في ساعات الإنجليزية: ${ISO('STAT103 S2')}، ${ISO('STAT103 S3')}).`);
    assert.deepEqual([...en.errors, ...ar.errors], []);
  }
});

test('the warning never blocks Publish: the confirmation lists it, in words, among the warnings', async t => {
  for (const code of CODES) {
    for (const arabic of [false, true]) {
      const warning = item(code, 27);
      const readiness = { ready: true, blockers: [], warnings: ['English access: ...'], blocker_items: [], warning_items: [warning] };
      const dialogs = [];
      const h = await harness(t, { placements: [other(23)], readiness, arabic, dialogs });
      await h.w.refreshPublishReadiness(true);
      assert.doesNotMatch(h.d.getElementById('twPublish').textContent, /blocker|موانع/);
      await h.w.publishScenario();
      const box = h.d.createElement('div');
      box.innerHTML = String(dialogs.at(-1).body);
      const lines = [...box.querySelectorAll('.tw-readiness-list[data-tone="warning"] li')].map(li => li.querySelector('span:not(.ux-tone-icon)').textContent);
      assert.deepEqual(lines, [h.w.readinessItemText(warning)]);
      assert.equal(h.w.buildBoardIssues().rows.some(r => r.kind === 'server'), false, 'a warning item is never an Issues row');
    }
  }
});

test('Issues lists each English access pair beside who cannot register, and a click shows the English course and what holds its hours', async t => {
  for (const code of CODES) {
    const h = await harness(t, { placements: board2(code), q: { ...quality, english_access: bandOf([pairOf(code)], code) } });
    const rows = englishRows(h);
    assert.deepEqual(rows.map(rowText), [['English access', `${code} × STAT103 · 27 students`, 'In the English hours: STAT103 S2']]);
    // Counted with what blocks publishing; it names a pair, not a fault of a card.
    assert.deepEqual([h.d.getElementById('twIssuesCount').textContent, h.d.getElementById('twIssuesCount').dataset.tone], ['1', 'critical']);
    assert.deepEqual([20, 21, 22, 23].map(id => tone(h, id)), ['', '', '', '']);
    assert.equal(h.w.buildBoardIssues().byPlacement.size, 0);
    rows[0].click();
    await settle();
    assert.deepEqual([...h.d.querySelectorAll('.tw-card.highlight')].map(c => c.dataset.placementId).sort(), ['21', '22']);
    assert.deepEqual(h.errors, []);
    // Beside who cannot register: after its rows, in the same group.
    const blockers = { assessed: true, students: 3, requests: 3, courses: [{ course_key: 'AI10::NETS', course_code: 'AI10', students: 3,
      reasons: { full: 3 }, placements: [{ id: 23, board_id: 2 }], blocked_by: [], blocked_by_more: 0 }] };
    const both = await harness(t, { placements: board2(code), q: { ...quality, registration_blockers: blockers, english_access: bandOf([pairOf(code)], code) } });
    assert.deepEqual(englishRows(both).map(rowText), [
      ['Sections full', 'AI10 · 3 students', 'needs 3 seats'],
      ['English access', `${code} × STAT103 · 27 students`, 'In the English hours: STAT103 S2'],
    ]);
    assert.equal(both.d.getElementById('twIssuesCount').textContent, '2');
  }
});

test('Arabic: the row is worded, counted by the plural; a check older than the data marks it', async t => {
  for (const code of CODES) {
    const two = { ...pairOf(code), shortfall: 2 };
    const h = await harness(t, { placements: board2(code), q: { ...quality, english_access: bandOf([pairOf(code), two], code) }, arabic: true });
    assert.deepEqual(englishRows(h).map(rowText), [
      ['إتاحة الإنجليزية', `${code} × STAT103 · 27 طالباً`, 'في ساعات الإنجليزية: STAT103 S2'],
      ['إتاحة الإنجليزية', `${code} × STAT103 · طالبان`, 'في ساعات الإنجليزية: STAT103 S2'],
    ]);
    h.w.TW.dataVersion++;  // an edit: the check now describes older data
    assert.match(englishRows(h)[0].querySelector('.tw-issue-kind').textContent, /^إتاحة الإنجليزية · ./);
  }
});

test('the English pair is listed once, and a board drawing neither course or a band with no pair lists none', async t => {
  // The two English courses: one pair, under the smaller key, its binding sections named by their own course.
  // Its numbers here are the reverse orientation's (ENG102's bundles), so
  // co_course, whose sections binding_sections lists, is the row's english.
  const both = { english: eng('ENG101'), course: eng('ENG102'), co_course: eng('ENG101'), shared: 10, need: 10, flow: 0, shortfall: 10, orientation: eng('ENG102'),
    classes: { N: 0, A: 0, P: 0, X: 0 }, students: { AM: 0, PM: 0, both: 0, blocked: 10 }, binding_sections: [`${eng('ENG101')}_S1`] };
  const h = await harness(t, { placements: [english(30, 'ENG101'), english(31, 'ENG102')], q: { ...quality, english_access: bandOf([both]) } });
  assert.deepEqual(englishRows(h).map(rowText), [['English access', 'ENG101 × ENG102 · 10 students', 'In the English hours: ENG101 S1']]);
  for (const code of CODES) {
    const model = async q => {
      const view = await harness(t, { placements: [other(23)], q });
      const { rows, counts, shown } = view.w.buildBoardIssues();
      return JSON.stringify({ rows, counts, shown });
    };
    const without = await model(quality);
    assert.equal(await model({ ...quality, english_access: bandOf([pairOf(code)], code) }), without, 'drawn elsewhere: that board’s');
    assert.equal(await model({ ...quality, english_access: bandOf([], code) }), without, 'no pair: nothing');
    assert.equal(await model({ ...quality, english_access: null }), without);
  }
});

test('a pair with no binding section has no detail; an Arabic row names two sections with the Arabic comma', async t => {
  for (const code of CODES) {
    const bare = { ...pairOf(code), binding_sections: [] };
    const en = await harness(t, { placements: board2(code), q: { ...quality, english_access: bandOf([bare], code) } });
    assert.deepEqual(englishRows(en).map(rowText), [['English access', `${code} × STAT103 · 27 students`]]);
    const ar = await harness(t, { placements: board2(code), q: { ...quality, english_access: bandOf([bare], code) }, arabic: true });
    assert.deepEqual(englishRows(ar).map(rowText), [['إتاحة الإنجليزية', `${code} × STAT103 · 27 طالباً`]]);
    const two = { ...pairOf(code), binding_sections: [`${STAT}_S2`, `${STAT}_S3`] };
    const pair = await harness(t, { placements: board2(code), q: { ...quality, english_access: bandOf([two], code) }, arabic: true });
    assert.deepEqual(englishRows(pair).map(rowText), [['إتاحة الإنجليزية', `${code} × STAT103 · 27 طالباً`, 'في ساعات الإنجليزية: STAT103 S2، STAT103 S3']]);
    const enTwo = await harness(t, { placements: board2(code), q: { ...quality, english_access: bandOf([two], code) } });
    assert.deepEqual(englishRows(enTwo).map(rowText)[0][2], 'In the English hours: STAT103 S2, STAT103 S3');
  }
});

test('a board switch before its placements load lists no row from the board left behind', async t => {
  for (const code of CODES) {
    const h = await harness(t, { placements: board2(code), q: { ...quality, english_access: bandOf([pairOf(code)], code) }, hang: url => url === '/ops/tw/boards/3/' });
    assert.equal(englishRows(h).length, 1);
    h.w.selectBoard(3);  // its placements never arrive
    await settle();
    assert.deepEqual([h.w.TW.boardId, h.w.TW.loadedBoardId], [3, 2]);
    assert.equal(h.w.englishAccessRows(true).length, 0);
    assert.deepEqual(englishRows(h), []);
    assert.deepEqual(h.errors, []);
  }
});

test('a pair that names an unmeasured English course is not listed; the measured pair beside it is', async t => {
  const e1 = eng('ENG101'), e2 = eng('ENG102');
  // ENG102 has a seated section off its patterns: the measure makes no claim
  // about it, so ENG101 × ENG102 (ENG102 counted forward only) shows nothing.
  const forward = { english: e1, course: e2, co_course: e2, shared: 30, need: 30, flow: 0, shortfall: 30,
    classes: { N: 0, A: 50, P: 0, X: 0 }, students: { AM: 0, PM: 0, both: 0, blocked: 30 }, binding_sections: [`${e2}_S1`] };
  const band = { ...bandOf([forward, pairOf('ENG101')], 'ENG101'), unmeasured: { [e2]: { reason: 'off_pattern', sections: [`${e2}_S1`], seats: 50 } } };
  const placements = [...board2('ENG101'), english(31, 'ENG102')];
  const h = await harness(t, { placements, q: { ...quality, english_access: band } });
  assert.deepEqual(englishRows(h).map(rowText), [['English access', 'ENG101 × STAT103 · 27 students', 'In the English hours: STAT103 S2']]);
  const measured = await harness(t, { placements, q: { ...quality, english_access: { ...band, unmeasured: {} } } });
  assert.equal(englishRows(measured).length, 2);
});
