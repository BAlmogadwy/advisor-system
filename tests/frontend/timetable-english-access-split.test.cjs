/* English access on the split workspace's Auto-fix (docs/ENGLISH-ACCESS-DOR.md
 * H.37, R4: never refuse, always show). The server's preview holds back a
 * student-clash move that would block English access (`held`), so the confirm
 * dialog never lists it; the apply may skip one for the same reason
 * (`skipped`, reason english_access), and a move made to clear an instructor
 * clash says what it costs (`english_access_delta` on its applied row). After
 * the apply, or when nothing is ready, each is listed in English or Arabic,
 * as text only, its codes, times and cost isolated. Full split script and
 * template; controlled HTTP responses; no server. Run by
 * tests/test_english_access_workspace.py. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const { JSDOM } = require('jsdom');
const root = path.join(__dirname, '../..');
const read = file => fs.readFileSync(path.join(root, file), 'utf8');
const settle = async () => { for (let i = 0; i < 6; i++) await new Promise(resolve => setImmediate(resolve)); };
const wait = async condition => { for (let i = 0; i < 200; i++) { if (condition()) return; await settle(); } assert.fail('UI did not settle'); };
const ISO = text => `⁦${text}⁩`;

async function splitHarness(t, { preview, result = null, arabic = false }) {
  const html = read('core/templates/core/timetable_workspace_split.html')
    .replace(/<script[\s\S]*?<\/script>/g, '').replace(/{%[\s\S]*?%}/g, '').replace(/{{[\s\S]*?}}/g, '');
  const dom = new JSDOM(html, { runScripts: 'outside-only', url: 'http://split.test/', pretendToBeVisual: true });
  const w = dom.window, d = w.document, requests = [], notices = [], errors = [];
  const placement = { id: 10, board_id: 2, term_section_id: 110, course_code: 'CS101', course_key: 'CS101::PROGRAMMING', course_name: 'Course', section: 'S1', day: 'SUN', start_time: '09:00', end_time: '10:15', room: 'R1', is_locked: false, meetings: [] };
  const board = { id: 2, label: 'Term 2', nominal_term: 2, primary_count: 1, placement_count: 1 };
  const boardData = () => ({ board, placements: [placement], slot_config: [{ start: '09:00', end: '10:15' }, { start: '10:30', end: '11:45' }] });
  w.addEventListener('error', event => errors.push(event.error));
  t.after(() => { w.close(); assert.deepEqual(errors, []); });
  Object.assign(w, { LANGUAGE_CODE: arabic ? 'ar' : 'en', djCsrfToken: 'audit', INITIAL_SCENARIO: '', INITIAL_BOARD: '', DEFAULT_YEAR: '1448', DEFAULT_TERM: '2' });
  w.esc = value => String(value ?? '').replace(/[&<>"']/g, character => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[character]));
  w.notify = Object.fromEntries(['success', 'warning', 'error', 'info'].map(kind => [kind, message => notices.push({ kind, message })]));
  w.console.error = () => {};
  w.matchMedia = () => ({ matches: false });
  w.HTMLElement.prototype.scrollIntoView = () => {};
  w.fetch = async (url, options = {}) => {
    requests.push({ url, options });
    let body;
    if (url.startsWith('/ops/tw/scenarios/1/safe-time-moves/?')) body = preview;
    else if (url === '/ops/tw/scenarios/1/safe-time-moves/apply/') body = result;
    else if (url.startsWith('/ops/tw/scenarios/?')) body = { scenarios: [] };
    else if (url === '/ops/tw/boards/2/') body = boardData();
    else if (url.startsWith('/ops/tw/boards/?')) body = { boards: [board] };
    else if (url.endsWith('/conflicts/')) body = { overlaps: [], instructor_clashes: [], room_clashes: [] };
    else if (url.includes('/plan-lens/')) body = { plan_lens: { plans: [], courses: {}, sections: {} } };
    else body = { ok: true, candidates: [], instructors: [], summary: {} };
    return { ok: true, status: 200, headers: { get: () => null }, json: async () => body };
  };
  // base.html loads shared-utils.js on every page, first; then the page's modules.
  w.eval(read('static/js/shared-utils.js'));
  w.eval(read('static/js/timetable-meeting-policy.js'));
  w.eval(read('static/js/timetable-slot-config.js'));
  w.eval(read('static/js/timetable-section-teacher.js'));
  w.eval(read('static/js/timetable-programme-mark.js'));
  w.eval(read('static/js/timetable-said.js'));
  w.eval(read('static/js/page-timetable-workspace-split.js') + '\n;globalThis.__splitAudit = { S, RP };');
  await settle();
  const { S: state } = w.__splitAudit;
  state.scenarioId = 1; state.scenarioMeta = { id: 1, status: 'draft' }; state.boards = [board];
  state.cols = 1; state.rows = 1;
  state.panes[0].boardId = 2; state.panes[0].boardData = boardData();
  state.selectedPaneIdx = 0;
  w.renderPane(0);
  const modal = () => ({
    open: !d.getElementById('twsModal').hidden,
    title: d.getElementById('twsModalTitle').textContent,
    sub: d.getElementById('twsModalSub').textContent,
  });
  const lines = () => [...d.querySelectorAll('#twsModalBody p[data-english-access]')].map(p => [p.dataset.englishAccess, p.textContent]);
  const posts = () => requests.filter(row => row.url.endsWith('/safe-time-moves/apply/') && row.options.method === 'POST');
  return { w, d, state, notices, requests, modal, lines, posts };
}

const row = (id, label, day, start, end, extra = {}) => ({ placement_id: id, board_id: 2, board_label: 'Term 2', label, course_code: label.split('-')[0], section: label.split('-')[1],
  old_day: day, old_start: '09:00', old_end: '10:15', old_room: 'R1', new_day: day, new_start: start, new_end: end, new_room: 'R1',
  candidate: { day, start, end, tone: 'clean', student_improvement: 3 }, primary_reason: '', ...extra });
const CS = row(10, 'CS101-S1', 'TUE', '11:00', '12:15', { proposed_for: ['student_time_clash'] });
const HELD = row(21, 'STAT103-S2', 'MON', '14:45', '16:00', { reason: 'english_access', english_access_delta: 27 });
const SKIPPED = row(22, 'STAT103-S1', 'WED', '13:00', '14:15', { reason: 'english_access', english_access_delta: 100 });
const OTHER_SKIP = row(23, 'MATH101-S1', 'THU', '10:30', '11:45', { reason: 'candidate_no_longer_clean' });
const FORCED = row(24, 'PHYS101-S1', 'SUN', '13:00', '14:15', { proposed_for: ['instructor_clash'], english_access_delta: 5 });
const previewWith = moves => ({ scenario_id: 1, board_id: 2, limit: 3, ready_count: moves.length, skipped_count: 0, moves, skipped: [], held: [HELD] });
const applied = (rows, extra = {}) => ({ scenario_id: 1, board_id: 2, requested_count: rows.length, applied_count: rows.length, skipped_count: 0, applied: rows.map(r => ({ ...r })), skipped: [], ...extra });

async function confirmAndApply(h) {
  const done = h.w.autoFixOneBoard();
  await wait(() => h.modal().open && h.modal().title === (h.w.LANGUAGE_CODE === 'ar' ? 'إصلاح لوحة واحدة' : 'Auto-fix one board'));
  const listed = [...h.d.querySelectorAll('#twsModalBody .tws-auto-row b')].map(b => b.textContent);
  h.d.querySelector('#twsModalFooter button.primary').click();
  await done;
  return listed;
}

test('after the apply, the held, the skipped and the forced moves are listed in words; the confirm dialog never listed the held one', async t => {
  const result = applied([CS, FORCED], { skipped: [OTHER_SKIP, SKIPPED], skipped_count: 2, held: [HELD], english_access: { violations_before: 0, violations_after: 5 } });
  const h = await splitHarness(t, { preview: previewWith([CS, FORCED]), result });
  const listed = await confirmAndApply(h);
  assert.deepEqual(listed, ['CS101-S1', 'PHYS101-S1'], 'the confirm dialog lists the offered moves only');
  assert.equal(h.posts().length, 1);
  assert.deepEqual(h.notices.map(n => [n.kind, n.message]), [['success', 'Auto-fix applied 2 move(s)']]);
  assert.deepEqual(h.modal(), { open: true, title: 'English access', sub: 'Term 2' });
  assert.match(h.d.querySelector('#twsModalBody p.note').textContent, /^Auto-fix does not make a move that would block English access, except to clear an instructor clash\./);
  assert.deepEqual(h.lines(), [
    ['not_moved', `${ISO('STAT103-S2')} to ${ISO('MON 14:45-16:00')}: not moved, because it would block English access (${ISO('+27')}).`],
    ['not_moved', `${ISO('STAT103-S1')} to ${ISO('WED 13:00-14:15')}: not moved, because it would block English access (${ISO('+100')}).`],
    ['moved', `${ISO('PHYS101-S1')} to ${ISO('SUN 13:00-14:15')}: moved to clear an instructor clash; it blocks English access (${ISO('+5')}).`],
  ]);
  // Text only: the box, its note and one paragraph per row; no element is made from a row.
  assert.equal(h.d.querySelectorAll('#twsModalBody *').length, 5);
  h.d.querySelector('#twsModalFooter button').click();
  assert.equal(h.modal().open, false);
});

test('Arabic: the same rows in Arabic words, the codes, times and cost isolated', async t => {
  const result = applied([CS, FORCED], { skipped: [SKIPPED], skipped_count: 1, held: [HELD] });
  const h = await splitHarness(t, { preview: previewWith([CS, FORCED]), result, arabic: true });
  await confirmAndApply(h);
  assert.deepEqual(h.modal(), { open: true, title: 'إتاحة الإنجليزية', sub: 'المستوى 2' });
  assert.match(h.d.querySelector('#twsModalBody p.note').textContent, /^لا يُجري الإصلاح التلقائي نقلة تحجب إتاحة الإنجليزية، إلا لحل تعارض مدرّس\./);
  assert.deepEqual(h.lines(), [
    ['not_moved', `${ISO('STAT103-S2')} إلى الاثنين ${ISO('14:45–16:00')}: لم تُنقل، لأنها تحجب إتاحة الإنجليزية (${ISO('+27')}).`],
    ['not_moved', `${ISO('STAT103-S1')} إلى الأربعاء ${ISO('13:00–14:15')}: لم تُنقل، لأنها تحجب إتاحة الإنجليزية (${ISO('+100')}).`],
    ['moved', `${ISO('PHYS101-S1')} إلى الأحد ${ISO('13:00–14:15')}: نُقلت لحل تعارض مدرّس، وهي تحجب إتاحة الإنجليزية (${ISO('+5')}).`],
  ]);
  assert.equal(h.d.querySelector('#twsModalFooter button').textContent, 'حسناً');
});

test('the apply’s own held rows win over the preview’s (the board may have changed); with none, the preview’s are shown', async t => {
  const fresh = row(25, 'STAT103-S3', 'MON', '13:00', '14:15', { reason: 'english_access', english_access_delta: 9 });
  const h = await splitHarness(t, { preview: previewWith([CS]), result: applied([CS], { held: [fresh] }) });
  await confirmAndApply(h);
  assert.deepEqual(h.lines(), [['not_moved', `${ISO('STAT103-S3')} to ${ISO('MON 13:00-14:15')}: not moved, because it would block English access (${ISO('+9')}).`]]);
  const old = await splitHarness(t, { preview: previewWith([CS]), result: applied([CS]) });
  await confirmAndApply(old);
  assert.deepEqual(old.lines().map(([kind]) => kind), ['not_moved']);
  assert.match(old.lines()[0][1], /^⁦STAT103-S2⁩ to /);
});

test('nothing ready: the warning, then the held rows that explain why', async t => {
  const h = await splitHarness(t, { preview: previewWith([]) });
  await h.w.autoFixOneBoard();
  assert.equal(h.posts().length, 0);
  assert.deepEqual(h.notices.map(n => [n.kind, n.message]), [['warning', 'No clean safe moves are ready for this board.']]);
  assert.deepEqual(h.modal(), { open: true, title: 'English access', sub: 'Term 2' });
  assert.deepEqual(h.lines().map(([kind]) => kind), ['not_moved']);
});

test('no English access row: Auto-fix ends as it always did, with no dialog', async t => {
  // The rule off: no held, no english_access reason, no delta.
  const plain = { ...previewWith([CS]) };
  delete plain.held;
  const h = await splitHarness(t, { preview: plain, result: applied([CS], { skipped: [OTHER_SKIP], skipped_count: 1 }) });
  await confirmAndApply(h);
  assert.deepEqual(h.notices.map(n => [n.kind, n.message]), [['success', 'Auto-fix applied 1 move(s)']]);
  assert.equal(h.modal().open, false);
  const none = await splitHarness(t, { preview: { ...plain, moves: [] } });
  await none.w.autoFixOneBoard();
  assert.deepEqual(none.notices.map(n => n.message), ['No clean safe moves are ready for this board.']);
  assert.equal(none.modal().open, false);
});
