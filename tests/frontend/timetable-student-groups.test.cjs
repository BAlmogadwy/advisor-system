/* Student groups on the timetable boards (owner 2026-12-22; display only).
 * The board opens as the department's own weekly sheets: each group of
 * regular students is one whole week, lectures, English and labs in one table
 * beside its courses (docs/STUDENT-GROUPS.md). The workspace with its full
 * script and template, and the pure module; controlled HTTP; no server.
 * tests/test_timetable_group_week.py runs the module against the Excel. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const { JSDOM } = require('jsdom');
const root = path.join(__dirname, '../..');
const read = file => fs.readFileSync(path.join(root, file), 'utf8');
const settle = async () => { for (let i = 0; i < 6; i++) await new Promise(resolve => setImmediate(resolve)); };
const wait = async condition => { for (let i = 0; i < 200; i++) { if (condition()) return; await settle(); } assert.fail('UI did not settle'); };
const W = require(path.join(root, 'static/js/timetable-group-week.js'));

const plus = (start, minutes) => {
  const total = Number(start.slice(0, 2)) * 60 + Number(start.slice(3)) + minutes;
  return `${String(Math.floor(total / 60)).padStart(2, '0')}:${String(total % 60).padStart(2, '0')}`;
};
const columns = (starts, minutes) => starts.map(start => ({ label: start, start, end: plus(start, minutes) }));
// The owner's own columns: two pairs overlap.
const LECTURES = columns(['09:00', '10:30', '10:50', '13:00', '14:30', '14:45', '16:00'], 75);
// The three evening windows are for online classes only.
const LABS = [...columns(['09:00', '10:45', '13:00', '14:45', '16:30'], 100), ...columns(['15:50', '17:40', '19:30'], 100).map(slot => ({ ...slot, online_only: true }))];
const scenario = { id: 1, name: 'Groups', status: 'draft', slot_config: LECTURES, lab_slot_config: LABS };
const BOARDS = [{ id: 2, label: 'Term 2', nominal_term: 2, primary_count: 30 }, { id: 8, label: 'Term 8', nominal_term: 8, primary_count: 20 }];
const at = (id, section, code, label, day, start, minutes, extra = {}) => ({
  id, board_id: 2, term_section_id: section, course_code: code, course_key: code, course_name: `${code} NAME`, section: label,
  day, start_time: start, end_time: plus(start, minutes), room: 'R1', meetings: [], available_capacity: 30, ...extra,
});
const PLACEMENTS = () => ({
  2: [
    at(10, 110, 'CS112', 'S1', 'SUN', '09:00', 75),
    at(11, 110, 'CS112', 'S1', 'TUE', '09:00', 75),
    at(12, 112, 'CS112', 'S2', 'MON', '10:30', 75),
    at(14, 114, 'GS104', 'S1', 'WED', '14:45', 100),
    at(15, 115, 'ENG102', 'S1', 'MON', '13:00', 180),
    at(16, 116, 'STAT103', 'S3', 'THU', '09:00', 75),
  ],
  8: [at(80, 180, 'AI201', 'S1', 'WED', '16:00', 75, { board_id: 8 }), at(81, 181, 'AI201', 'S2', 'SUN', '13:00', 75, { board_id: 8 })],
});
const course = (code, section, label, students) => ({ key: code, code, name: `${code} NAME`, section_id: section, section: label, students });
const level = (program, regular, groups, extra = {}) => ({ program, term: 2, regular, limit_course: 'CS112', limit: 20, counted_with: [], groups, ...extra });
/* `swap`: the first two groups take each other's section of CS112. */
const GROUPS = ({ swap = false, placed = [110, 112, 114, 115, 116, 180, 181], boards = PLACEMENTS() } = {}) => ({
  known: true, programmes: ['AI2', 'DS2'], placed,
  boards: { 2: {
    levels: [
      level('AI2', 27, [
        { number: 1, students: 14, courses: [swap ? course('CS112', 112, 'S2', 14) : course('CS112', 110, 'S1', 14), course('GS104', 114, 'S1', 14),
          course('ENG102', 115, 'S1', 14), course('AI201', 180, 'S1', 14), course('STAT101', null, null, 14)] },
        { number: 2, students: 13, courses: [swap ? course('CS112', 110, 'S1', 13) : course('CS112', 112, 'S2', 13), course('GS104', 114, 'S1', 13),
          course('ENG102', 115, 'S1', 13)] },
      ]),
      level('DS2', 1, [{ number: 1, students: 1, courses: [course('CS112', 112, 'S2', 1)] }], { counted_with: [['AI2', 2]] }),
    ],
    elsewhere: boards[8],
  } },
});
const row = (lane, reason, mix) => ({ lane, reason, mark: '', mix, total: Object.values(mix).reduce((a, b) => a + b, 0) });
const LANES = () => ({
  2: { programmes: ['AI2', 'DS2'], students: { AI2: 27 }, board_scoped: true, sections: Object.fromEntries([110, 112, 114, 115, 116].map(id => [id, row('AI2', 'share', { AI2: 20 })])) },
  8: { programmes: ['AI2'], students: { AI2: 20 }, board_scoped: true, sections: Object.fromEntries([180, 181].map(id => [id, row('AI2', 'share', { AI2: 20 })])) },
});
const quality = { ok: true, scenario_id: 1, instructor: { assessed: true }, soft_seats: { assessed: true, unresolved: 0 }, rooms: { assessed: true, shortages: 0, details: [] }, assigned_student_clashes: { assessed: true, count: 0 } };

const VERDICT = { severity: 'ok', findings: [] };
/* `groups()` answers each read of the student groups; `times` are the ones the
   Move dialog offers ("TUE 16:30 18:10"), best first; `fast` runs every timer
   at once; `open` false leaves the board opening for the test to follow. */
async function workspace(t, { groups = () => GROUPS(), lanes = () => LANES(), times = [], stored = {}, arabic = false, fast = false, open = true } = {}) {
  const html = read('core/templates/core/timetable_workspace.html')
    .replace(/<script[\s\S]*?<\/script>/g, '').replace(/{%[\s\S]*?%}/g, '').replace(/{{[\s\S]*?}}/g, '');
  const dom = new JSDOM(html, { runScripts: 'outside-only', url: 'http://localhost/timetable-workspace/' });
  const w = dom.window, d = w.document, requests = [], writes = [], notes = [], errors = [];
  const boards = PLACEMENTS();
  w.addEventListener('error', event => errors.push(event.error));
  t.after(() => { w.close(); assert.deepEqual(errors, []); });
  Object.entries(stored).forEach(([key, value]) => w.localStorage.setItem(key, value));
  if (fast) {
    const timeout = w.setTimeout.bind(w);
    w.setTimeout = (fn, _ms, ...args) => timeout(fn, 0, ...args);
  }
  w.eval(read('static/js/shared-utils.js'));
  w.LANGUAGE_CODE = arabic ? 'ar' : 'en';
  d.documentElement.lang = arabic ? 'ar' : 'en';
  w._injectCsrf = value => value;
  w.debounce = fn => fn;
  w.notify = Object.fromEntries(['error', 'warning', 'success'].map(type => [type, text => notes.push([type, text])]));
  w.dlg = { confirm: async () => false };
  w.HTMLElement.prototype.scrollIntoView = () => {};
  w.fetch = async (url, options = {}) => {
    requests.push(url);
    let answer;
    if (options.method === 'POST') {
      const body = JSON.parse(options.body || '{}');
      writes.push([url, body]);
      const moved = /placements\/(\d+)\/move\/$/.exec(url);
      const placement = moved && Object.values(boards).flat().find(p => p.id === Number(moved[1]));
      if (placement) Object.assign(placement, { day: body.day, start_time: body.start_time, end_time: body.end_time });
      answer = { ok: true, placement: { ...(placement || { id: 99 }) } };
    } else if (url === '/ops/tw/scenarios/1/student-groups/') answer = { ok: true, student_groups: await groups() };
    else if (url.startsWith('/ops/tw/scenarios/?')) answer = { scenarios: [scenario] };
    else if (url === '/ops/tw/scenarios/1/') answer = { scenario, active_job: null };
    else if (url.includes('/quality/')) {
      answer = { ...quality };
      if (url.endsWith('lens=1')) answer.plan_lens = { plans: ['AI2', 'DS2'], courses: {}, sections: {} };
      if (url.includes('lanes=1')) answer.board_lanes = lanes();
    } else if (url.startsWith('/ops/tw/boards/?')) answer = { boards: BOARDS };
    else if (/\/boards\/\d+\/$/.test(url)) answer = { placements: boards[/(\d+)\/$/.exec(url)[1]].map(p => ({ ...p })), slot_config: LECTURES, lab_slot_config: LABS };
    else if (url.includes('/conflicts/')) answer = { summary: { critical: 0 }, overlaps: [] };
    else if (url.includes('/capacity/')) answer = { courses: [], totals: {} };
    else if (url.includes('/budget/')) answer = { budget: [] };
    else if (url.includes('/unplaced/')) answer = { unplaced: [] };
    else if (url.includes('/readiness/')) answer = { ok: true, ready: true, blockers: [], warnings: [], blocker_items: [], warning_items: [] };
    else if (url.includes('/slot-candidates/')) {
      const p = Object.values(boards).flat().find(row => row.id === Number(/placements\/(\d+)\//.exec(url)[1]));
      answer = { ok: true, placement: { id: p.id, course_code: p.course_code, section: p.section, board_id: p.board_id, day: p.day, start: p.start_time, end: p.end_time },
        current_verdict: VERDICT, hard_student_threshold: 20,
        candidates: times.map(time => time.split(' ')).map(([day, start, end], i) => ({ day, start, end, score: 90 - i, verdict: VERDICT })) };
    }
    else answer = { ok: true };
    return { ok: true, status: 200, headers: { get: () => null }, json: async () => answer };
  };
  d.getElementById('twYear').value = '1448'; d.getElementById('twTerm').value = '2';
  for (const file of ['timetable-meeting-policy', 'timetable-slot-config', 'timetable-section-teacher', 'timetable-programme-mark', 'timetable-room-choice', 'timetable-hotspots', 'ux-controls', 'timetable-lane-groups', 'timetable-group-week', 'page-timetable-workspace']) {
    w.eval(read(`static/js/${file}.js`));
  }
  await wait(() => d.getElementById('twScenario').options.length === 2);
  d.getElementById('twScenario').value = '1';
  const h = { w, d, TW: w.TW, requests, writes, notes, boards };
  h.opening = w.onScenarioChange();
  if (open) {
    await h.opening;
    await idle(h);
  }
  return h;
}
const idle = async h => { await wait(() => !h.TW.qualityLoading && h.TW.loadedBoardId != null); await settle(); };

const plain = text => String(text ?? '').replace(/[\u2066-\u2069]/g, '').replace(/\s+/g, ' ').trim();
const grid = (h, week) => h.d.querySelector(`#twGrid [role="grid"][data-group="week:${week}"]`);
const weeks = h => [...h.d.querySelectorAll('#twGrid .tw-week [role="grid"]')].map(table => table.dataset.group.replace('week:', ''));
const heads = h => [...h.d.querySelectorAll('#twGrid .tw-group-head')].map(head => `${head.tagName} ${plain(head.querySelector('.tw-lane-chip, .tw-group-name').textContent)} · ${plain(head.querySelector('.tw-group-meta').textContent)}`);
const card = (h, week, id) => grid(h, week).querySelector(`.tw-card[data-placement-id="${id}"]`);
const cards = (h, week) => [...grid(h, week).querySelectorAll('.tw-card')].map(c => {
  const cell = c.closest('.tw-cell');
  return `${plain(c.querySelector('.cc').textContent)} ${cell.dataset.day} ${cell.dataset.start}`;
}).sort();
const cellOf = (h, week, day, start) => grid(h, week).querySelector(`.tw-cell[data-day="${day}"][data-start="${start}"]`);
const courses = (h, week) => [...grid(h, week).closest('.tw-week').querySelectorAll('.tw-week-courses tbody tr')].map(tr => [...tr.children].map(cell => plain(cell.textContent)).join(' | '));
const chips = h => [...h.d.querySelectorAll('#twLaneChips .tw-lane-pick')].map(pick => plain(pick.getAttribute('aria-label')));
const chip = (h, week) => h.d.querySelector(`#twLaneChips [data-week-focus="${week}"]`);
const status = h => h.d.getElementById('twLaneStatus').textContent;
const firstLine = h => plain(h.d.querySelector('#twGrid').firstElementChild.textContent);
const announced = h => h.d.getElementById('twBoardStatus').textContent;
const reads = h => h.requests.filter(url => url.endsWith('/student-groups/')).length;
/* Selection's value for a label ("Student groups"). */
const selected = (h, label) => plain([...h.d.querySelectorAll('#twRightBody dt')].find(dt => plain(dt.textContent) === label)?.nextElementSibling.textContent);
const press = (h, target, key) => target.dispatchEvent(new h.w.KeyboardEvent('keydown', { key, bubbles: true, cancelable: true }));
const view = async (h, value) => {
  const radio = h.d.querySelector(`input[name="twGroupBy"][value="${value}"]`);
  radio.checked = true;
  radio.dispatchEvent(new h.w.Event('change', { bubbles: true }));
  await idle(h);
};
/* Drop a meeting on a cell; `across` is where on it, 0 (its left) to 1. */
async function drop(h, id, cell, across = 0.5, payload = { type: 'move', placement_id: id }) {
  cell.getBoundingClientRect = () => ({ left: 100, right: 400, width: 300, top: 0, bottom: 50, height: 50 });
  const event = new h.w.MouseEvent('drop', { bubbles: true, cancelable: true, clientX: 100 + 300 * across });
  event.dataTransfer = { getData: () => JSON.stringify(payload), setData() {}, dropEffect: '', effectAllowed: '' };
  const before = h.writes.length;
  cell.dispatchEvent(event);
  await idle(h);
  return h.writes.slice(before).map(([url, body]) => [url.replace('/ops/tw/', ''), ...Object.values(body)].join(' '));
}

test('the board opens as its student groups: each one a whole week, with lectures, English and labs together', async t => {
  const h = await workspace(t);
  assert.equal(h.d.querySelector('input[name="twGroupBy"]:checked').value, 'groups');
  assert.deepEqual(weeks(h), ['AI2|2|1', 'AI2|2|2', 'DS2|2|1', 'other']);
  assert.deepEqual(heads(h), [
    'H3 AI2 · Term 2 · 2 groups for 27 regular students', 'H4 AI2 2-1 · 14 regular students', 'H4 AI2 2-2 · 13 regular students',
    'H3 DS2 · Term 2 · 1 group for 1 regular student', 'H4 DS2 2-1 · 1 regular student', 'H3 Other sections · In none of this board’s groups',
  ]);
  assert.deepEqual([...h.d.querySelectorAll('#twGrid .tw-lane-note')].map(note => plain(note.textContent)),
    ['Counted on CS112: 20 students a section', 'Counted on CS112: 20 students a section, together with AI2 · Term 2']);
  assert.deepEqual(cards(h, 'AI2|2|1'), ['AI201S1 WED 16:00', 'CS112S1 SUN 09:00', 'CS112S1 TUE 09:00', 'ENG102S1 MON 13:00', 'GS104S1 WED 14:45']);
  assert.deepEqual(cards(h, 'AI2|2|2'), ['CS112S2 MON 10:30', 'ENG102S1 MON 13:00', 'GS104S1 WED 14:45']);
  assert.deepEqual(cards(h, 'other'), ['STAT103S3 THU 09:00'], 'every section of the board is somewhere');
  assert.equal(grid(h, 'AI2|2|1').getAttribute('aria-label'), 'AI2 2-1 · Week');
  // A lab says its own time, a lecture in its own column does not, and a
  // three-hour English class is one cell over the columns it covers.
  const when = id => card(h, 'AI2|2|1', id).querySelector('.tw-card-when')?.textContent ?? '';
  assert.deepEqual([10, 14, 15].map(when), ['', '14:45–16:25', '']);
  const english = cellOf(h, 'AI2|2|1', 'MON', '13:00');
  assert.equal(english.getAttribute('aria-colspan'), '3');
  assert.equal(grid(h, 'AI2|2|1').querySelectorAll('.tw-cell[data-day="MON"]').length, LECTURES.length - 2);
  assert.equal(h.d.querySelectorAll('#twGrid .tw-lab-grid').length, 0, 'no table of labs apart');
  assert.equal(reads(h), 1);
  assert.equal(status(h), '');
  assert.deepEqual(h.writes, [], 'looking writes nothing');
});

test('beside each week are its courses: the section, how many need it, and the groups that share it', async t => {
  const h = await workspace(t);
  assert.deepEqual(courses(h, 'AI2|2|1'), [
    'CS112 | S1 | 14', 'GS104 | S1 with AI2 2-2 | 14', 'ENG102 | S1 with AI2 2-2 | 14', 'AI201 | S1 on Term 8 | 14', 'STAT101 | not placed | 14',
  ]);
  assert.deepEqual(courses(h, 'AI2|2|2'), ['CS112 | S2 with DS2 2-1 | 13', 'GS104 | S1 with AI2 2-1 | 13', 'ENG102 | S1 with AI2 2-1 | 13']);
  assert.deepEqual([...h.d.querySelectorAll('#twGrid tr[data-missing="true"] th')].map(th => plain(th.textContent)), ['STAT101']);
  assert.equal(grid(h, 'other').closest('.tw-week').querySelector('.tw-week-courses'), null, 'the other sections are no one’s week');
});

test('two classes of a group at the same time are said in words and marked, in that group only', async t => {
  const h = await workspace(t);
  assert.deepEqual([...h.d.querySelectorAll('#twGrid .tw-week-clash')].map(note => plain(note.textContent)),
    ['Two classes at the same time: GS104 S1 and AI201 S1, Wednesday 16:00–16:25']);
  assert.deepEqual([...h.d.querySelectorAll('#twGrid .is-week-clash')].map(c => c.dataset.focusKey), ['placement:14', 'placement:80']);
  assert.equal(card(h, 'AI2|2|1', 14).querySelector('[data-icon="week-clash"]').getAttribute('aria-label'), 'At the same time as another class of this group');
  assert.equal(card(h, 'AI2|2|2', 14).querySelector('[data-icon="week-clash"]'), null);
  assert.deepEqual(chips(h), ['', 'AI2 2-1 · 14 regular students · 1 clash', 'AI2 2-2 · 13 regular students', 'DS2 2-1 · 1 regular student', 'Other sections · 1 section'].map(label => label || 'All groups'));
  assert.ok(h.d.getElementById('twLegendWeekClash') && h.d.getElementById('twLegendAway'));
  // Two of them in one group are said one after the other.
  await drop(h, 11, cellOf(h, 'AI2|2|1', 'MON', '13:00'), 0.2);
  assert.deepEqual([...h.d.querySelectorAll('#twGrid .tw-week-clash')].map(note => plain(note.textContent)),
    ['Two classes at the same time: CS112 S1 and ENG102 S1, Monday 13:00–14:15; GS104 S1 and AI201 S1, Wednesday 16:00–16:25']);
  // Moved apart, the words and the marks go at once.
  await drop(h, 11, cellOf(h, 'AI2|2|1', 'TUE', '09:00'));
  await drop(h, 14, cellOf(h, 'AI2|2|1', 'TUE', '10:30'));
  assert.equal(h.d.querySelector('#twGrid .tw-week-clash, #twGrid .is-week-clash, #twLegendWeekClash'), null);
});

test('a section of several groups is one class: every copy is selected, and each has its own keyboard stop', async t => {
  const h = await workspace(t, { times: ['THU 14:45 16:25'] });
  const copy = card(h, 'AI2|2|2', 14);
  assert.deepEqual([card(h, 'AI2|2|1', 14).dataset.focusKey, copy.dataset.focusKey], ['placement:14', 'placement:14@2']);
  copy.click();
  await settle();
  assert.deepEqual([...h.d.querySelectorAll('#twGrid .is-selected')].map(c => c.dataset.focusKey), ['placement:14', 'placement:14@2']);
  assert.equal(selected(h, 'Student groups'), 'AI2 2-1 · AI2 2-2');
  card(h, 'other', 16).click();
  await settle();
  assert.equal(selected(h, 'Student groups'), 'In no group');
  // The keyboard comes back to the copy it left, whether the class moved or not.
  const dialog = h.d.getElementById('twMoveDialog');
  const open = async () => {
    const now = card(h, 'AI2|2|2', 14);
    now.focus();
    press(h, now, 'm');
    await wait(() => dialog.querySelector('input[name="twMoveChoice"]:checked'));
  };
  await open();
  h.w.UXControls.dialog.close(dialog, 'close');
  await settle();
  assert.equal(h.d.activeElement.dataset.focusKey, 'placement:14@2');
  await open();
  dialog.querySelector('#twMoveCommit').click();
  await idle(h);
  assert.deepEqual(h.writes.map(([url, body]) => [url, body.day, body.start_time]), [['/ops/tw/placements/14/move/', 'THU', '14:45']]);
  assert.equal(h.d.activeElement.dataset.focusKey, 'placement:14@2');
});

test('a class on another board is drawn for the whole week and changed on its own board', async t => {
  const h = await workspace(t);
  const away = card(h, 'AI2|2|1', 80);
  assert.equal(plain(away.querySelector('.tw-card-overlay').textContent), 'on Term 8');
  assert.deepEqual([away.dataset.overlay, away.draggable, cards(h, 'AI2|2|1').some(text => text.startsWith('AI201S2'))], ['away', false, false]);
  away.focus();
  ['m', 'r', 'l', 'g'].forEach(key => press(h, away, key));
  assert.deepEqual(h.notes, Array(4).fill(['warning', 'This class is on another board; open that board to change it.']));
  assert.deepEqual([...h.d.querySelectorAll('dialog[open]')], []);
  away.click();
  await settle();
  assert.deepEqual(['Day', 'Time', 'Room', 'Board', 'Student groups'].map(label => selected(h, label)), ['Wed', '16:00–17:15', 'R1', 'Term 8', 'AI2 2-1']);
  h.d.querySelector('[data-tw-open-board]').click();
  await wait(() => h.TW.loadedBoardId === 8);
  await idle(h);
  assert.deepEqual([...h.d.querySelectorAll('#twGrid .is-selected')].map(c => c.dataset.placementId), ['80']);
  assert.equal(h.d.activeElement.dataset.placementId, '80');
  assert.equal(firstLine(h), 'No groups of regular students on this board. Showing the programme lanes instead.');
  assert.deepEqual(h.writes, []);
});

test('a class moved on its own board since is drawn where it is now, and the groups stay', async t => {
  let boards = PLACEMENTS();
  const h = await workspace(t, { groups: () => GROUPS({ boards }) });
  boards = PLACEMENTS();
  boards[8][0].day = 'TUE';
  await drop(h, 10, cellOf(h, 'AI2|2|1', 'WED', '09:00'));
  assert.deepEqual(cards(h, 'AI2|2|1').filter(text => text.startsWith('AI201')), ['AI201S1 TUE 16:00']);
  assert.equal(status(h), '');
});

test('a meeting another board held is drawn once when this board holds it too', async t => {
  let answer = GROUPS();
  const h = await workspace(t, { groups: () => answer });
  answer = new Promise(() => {}); // the read after the edits is still out
  const place = async placement => {
    h.boards[2].push(placement);
    h.TW.dataVersion++;
    await h.w.selectBoard(2);
    await idle(h);
    return [...grid(h, 'AI2|2|1').querySelectorAll('.tw-card')].map(c => c.dataset.placementId).filter(id => ['17', '18', '80'].includes(id)).sort();
  };
  assert.deepEqual(await place(at(17, 180, 'AI201', 'S1', 'THU', '16:00', 75)), ['17', '80'], 'a section can be on two boards');
  assert.deepEqual(await place(at(18, 180, 'AI201', 'S1', 'WED', '16:00', 75)), ['17', '18']);
});

test('the filter counts each class once, the one from another board with them, and folds the weeks without a match', async t => {
  const h = await workspace(t);
  const search = text => {
    const input = h.d.getElementById('twSearch');
    input.value = text;
    input.dispatchEvent(new h.w.Event('input', { bubbles: true }));
    const shut = weeks(h).filter(week => grid(h, week).querySelector('.tw-fold-body').hidden);
    return [h.d.getElementById('twSearchCount').textContent, ...shut];
  };
  // Six meetings of this board, and AI201 S1 on Term 8.
  assert.deepEqual(search('cs112'), ['3 of 7', 'other']);
  assert.deepEqual(search('gs104'), ['1 of 7', 'DS2|2|1', 'other']);
  assert.deepEqual(search('ai201'), ['1 of 7', 'AI2|2|2', 'DS2|2|1', 'other']);
  assert.equal(heads(h)[1], 'H4 AI2 2-1 · 14 regular students · 1 match');
  assert.deepEqual([card(h, 'AI2|2|1', 80), card(h, 'AI2|2|1', 10)].map(c => c.dataset.dim || ''), ['', 'filter']);
  assert.deepEqual(search(''), ['']);
  assert.equal(heads(h)[1], 'H4 AI2 2-1 · 14 regular students');
});

test('a drop on a week gives a class the time drawn there: a lecture its column, a lab the lab time', async t => {
  const h = await workspace(t);
  const on = (day, start) => cellOf(h, 'AI2|2|1', day, start);
  assert.deepEqual(await drop(h, 10, on('SUN', '09:00')), [], 'where it is already');
  assert.deepEqual(await drop(h, 10, on('WED', '10:50')), ['placements/10/move/ WED 10:50 12:05']);
  assert.deepEqual(await drop(h, 14, on('SUN', '10:30')), ['placements/14/move/ SUN 10:45 12:25']);
  assert.deepEqual(await drop(h, 14, on('SUN', '10:50')), [], 'the same lab time is drawn there');
  // Four lab times are drawn in the last column; three are evening windows.
  assert.deepEqual(await drop(h, 14, on('TUE', '16:00')), ['placements/14/move/ TUE 16:30 18:10']);
  // The English cell of Monday covers three columns: the one under the pointer.
  const english = across => drop(h, 11, on('MON', '13:00'), across);
  assert.deepEqual(await english(0.2), ['placements/11/move/ MON 13:00 14:15']);
  assert.deepEqual(await english(0.5), ['placements/11/move/ MON 14:30 15:45']);
  assert.deepEqual(await english(0.9), ['placements/11/move/ MON 14:45 16:00']);
  on('MON', '13:00').style.direction = 'rtl';
  assert.deepEqual(await english(0.9), ['placements/11/move/ MON 13:00 14:15'], 'from the right in Arabic');
  // An unplaced section has its default times: the same rule.
  const create = (start, extra = {}) => drop(h, 0, on('THU', start), 0.5, { type: 'create', term_section_id: 190, course_code: 'CS163', section_label: 'S1', default_start: '13:00', default_end: '14:40', ...extra });
  const sent = () => Object.values(h.writes.at(-1)[1]).filter(value => /^(THU|\d\d:\d\d)$/.test(value));
  assert.deepEqual((await create('09:00')).map(text => text.split(' ').slice(0, 1)), [['placements/create/']]);
  assert.deepEqual(sent(), ['THU', '09:00', '10:40']);
  await create('16:00');
  assert.deepEqual(sent(), ['THU', '16:30', '18:10'], 'never an evening window');
  await create('16:00', { default_start: '17:40', default_end: '19:20' });
  assert.deepEqual(sent(), ['THU', '17:40', '19:20'], 'an online section takes its own');
  // A column with nothing but evening windows takes no lab on campus, moved or new.
  h.TW.scenario.lab_slot_config = LABS.filter(slot => slot.start !== '16:30');
  assert.deepEqual([await drop(h, 14, on('MON', '16:00')), await create('16:00')], [[], []]);
  assert.deepEqual(h.notes.slice(-2), Array(2).fill(['warning', 'The evening times in this column are for online classes only. Drop the class on another column.']));
  // A policy column is no lab time: the nearest one that is.
  h.TW.scenario.lab_slot_config = LABS.slice(0, 5).map(slot => (slot.start === '16:30' ? { ...slot, policy_only: true } : slot));
  await create('16:00');
  assert.deepEqual(sent(), ['THU', '14:45', '16:25']);
});

for (const [offered, expected] of [['17:40 19:20', 'TUE|17:40'], ['19:30 21:10', 'TUE|16:30']]) {
  test(`an online class dropped on the evening column is asked which time: ${expected}`, async t => {
    const h = await workspace(t, { times: ['SUN 09:00 10:40', `TUE ${offered}`, 'TUE 16:30 18:10'] });
    // GS104 is online, in the evening window that starts 17:40. All four lab
    // times of the last column are open to it, so Move opens: on the time it
    // has now, and when that is not offered on the nearest that is.
    Object.assign(h.boards[2].find(p => p.id === 14), { start_time: '17:40', end_time: '19:20', is_online: true });
    await h.w.selectBoard(2);
    await idle(h);
    assert.deepEqual(await drop(h, 14, cellOf(h, 'AI2|2|1', 'TUE', '16:00')), []);
    const move = h.d.getElementById('twMoveDialog');
    assert.ok(h.w.UXControls.dialog.isOpen(move));
    await wait(() => move.querySelector('input[name="twMoveChoice"]:checked'));
    assert.equal(move.querySelector('input[name="twMoveChoice"]:checked').value, expected);
  });
}

test('English opens its patterns and a planned section opens Place', async t => {
  const h = await workspace(t);
  assert.deepEqual(await drop(h, 0, cellOf(h, 'AI2|2|1', 'TUE', '10:30'), 0.5, { type: 'create_planned', course_key: 'CS163', course_code: 'CS163', section_label: 'S1', required_meetings: 1 }), []);
  assert.ok(h.w.UXControls.dialog.isOpen(h.d.getElementById('twPlaceDialog')), 'its columns do not say how long the class is');
  h.w.UXControls.dialog.close(h.d.getElementById('twPlaceDialog'), 'close');
  await settle();
  const chosen = [];
  h.w.chooseEnglishWorkspacePattern = async payload => { chosen.push(payload.placement_id); };
  assert.deepEqual(await drop(h, 15, cellOf(h, 'AI2|2|1', 'TUE', '09:00')), []);
  assert.deepEqual(chosen, [15]);
});

test('the groups stay while the user edits; the bar counts those that would change, and Refresh takes them', async t => {
  let answer = GROUPS();
  const h = await workspace(t, { groups: () => answer });
  answer = GROUPS({ swap: true });
  await drop(h, 10, cellOf(h, 'AI2|2|1', 'WED', '09:00'));
  assert.equal(reads(h), 2, 'read again once, after the edit');
  assert.deepEqual(cards(h, 'AI2|2|1').filter(text => text.startsWith('CS112')), ['CS112S1 TUE 09:00', 'CS112S1 WED 09:00'], 'the class moved, the group stayed');
  assert.equal(status(h), '2 groups would change');
  assert.equal(h.d.getElementById('twLaneBar').dataset.stale, 'true');
  const refresh = h.d.getElementById('twLaneResort');
  assert.match(refresh.getAttribute('aria-label'), /^Refresh groups · Chosen \d\d:\d\d$/);
  refresh.click();
  await wait(() => status(h) === '');
  assert.deepEqual(cards(h, 'AI2|2|1').filter(text => text.startsWith('CS112')), ['CS112S2 MON 10:30']);
  assert.equal(reads(h), 3);
  // The board read again with nothing changed: the groups are not.
  await h.w.selectBoard(2);
  await idle(h);
  assert.equal(reads(h), 3);
});

test('one read at a time: what the user edits during it is read once, when it ends', async t => {
  const waiting = [];
  let answer = () => GROUPS();
  const h = await workspace(t, { groups: () => answer() });
  answer = () => new Promise(resolve => waiting.push(resolve));
  for (const day of ['WED', 'THU', 'MON']) await drop(h, 10, cellOf(h, 'AI2|2|1', day, '09:00'));
  assert.deepEqual([reads(h), waiting.length, status(h)], [2, 1, '']);
  // The answer the edits overtook says nothing about the board as it is now.
  waiting[0](GROUPS({ swap: true, placed: [110] }));
  await wait(() => waiting.length === 2);
  await settle();
  assert.deepEqual([status(h), cards(h, 'AI2|2|1').includes('CS112S1 MON 09:00')], ['', true]);
  waiting[1](GROUPS({ swap: true }));
  await wait(() => status(h) === '2 groups would change');
  assert.equal(reads(h), 3);
});

test('new groups at once when the old ones could not hold the sections, and when another board opens', async t => {
  let answer = GROUPS();
  const h = await workspace(t, { groups: () => answer });
  answer = GROUPS({ swap: true, placed: [110, 112, 114, 115, 116, 180, 181, 190] });
  await drop(h, 10, cellOf(h, 'AI2|2|1', 'WED', '09:00'));
  assert.deepEqual(cards(h, 'AI2|2|1').filter(text => text.startsWith('CS112')), ['CS112S2 MON 10:30'], 'a section was placed');
  assert.equal(status(h), '');
  answer = GROUPS({ placed: [110, 112, 114, 115, 116, 180, 181, 190] });
  await drop(h, 10, cellOf(h, 'AI2|2|2', 'WED', '10:30'));
  assert.equal(status(h), '2 groups would change');
  await h.w.selectBoard(8);
  await idle(h);
  await h.w.selectBoard(2);
  await idle(h);
  assert.equal(status(h), '');
  assert.ok(cards(h, 'AI2|2|1').includes('CS112S1 WED 10:30'));
});

test('another board opened before the answer is in takes the groups it brings', async t => {
  let release;
  let answer = GROUPS();
  const h = await workspace(t, { groups: () => answer });
  answer = new Promise(resolve => { release = resolve; });
  await drop(h, 10, cellOf(h, 'AI2|2|1', 'WED', '09:00'));
  await h.w.selectBoard(8);
  await h.w.selectBoard(2);
  assert.equal(status(h), 'Choosing the student groups…');
  release(GROUPS({ swap: true }));
  await idle(h);
  assert.equal(status(h), '');
  assert.ok(cards(h, 'AI2|2|1').includes('CS112S2 MON 10:30'));
});

test('an answer never redraws the board under a card being dragged', async t => {
  let release;
  let answer = GROUPS();
  const h = await workspace(t, { groups: () => answer });
  answer = new Promise(resolve => { release = resolve; });
  h.TW.dataVersion++;
  h.w.readStudentGroups({ renew: true });
  h.TW.dragPlacementId = 10;
  release(GROUPS({ swap: true }));
  await settle();
  assert.equal(cards(h, 'AI2|2|1').includes('CS112S1 SUN 09:00'), true, 'as it was');
  h.TW.dragPlacementId = null;
  h.d.dispatchEvent(new h.w.Event('dragend'));
  await settle();
  assert.equal(cards(h, 'AI2|2|1').includes('CS112S1 SUN 09:00'), false);
});

test('groups that come in time are the first thing drawn', async t => {
  let release;
  const h = await workspace(t, { groups: () => new Promise(resolve => { release = resolve; }), open: false });
  await wait(() => h.requests.includes('/ops/tw/boards/2/'));
  await settle();
  await settle();
  assert.equal(h.d.querySelectorAll('#twGrid .tw-card').length, 0, 'the board waits for them');
  release(GROUPS());
  await h.opening;
  await idle(h);
  assert.equal(weeks(h).length, 4);
});

test('the board does not wait long for its first groups: section numbers until they come', async t => {
  let release;
  const h = await workspace(t, { groups: () => new Promise(resolve => { release = resolve; }), fast: true, open: false });
  await wait(() => h.d.querySelector('#twGrid .tw-card'));
  assert.deepEqual([...h.d.querySelectorAll('#twGrid .tw-group-head .tw-group-name')].map(name => plain(name.textContent)), ['Section S1', 'Section S2', 'Section S3']);
  assert.equal(status(h), 'Choosing the student groups…');
  release(GROUPS());
  await wait(() => weeks(h).length === 4);
  await h.opening;
  await idle(h);
  assert.equal(status(h), '');
});

test('the first groups are drawn even when an edit overtook them, and read once more', async t => {
  const waiting = [];
  const h = await workspace(t, { groups: () => new Promise(resolve => waiting.push(resolve)), fast: true, open: false });
  await wait(() => h.d.querySelector('#twGrid .tw-card'));
  assert.equal(weeks(h).length, 0);
  h.TW.dataVersion++; // as a write does
  waiting[0](GROUPS());
  await wait(() => weeks(h).length === 4);
  await wait(() => waiting.length === 2);
  waiting[1](GROUPS({ swap: true }));
  await wait(() => status(h) === '2 groups would change');
  assert.equal(reads(h), 2);
});

test('groups that cannot be shown say why and leave the programme lanes', async t => {
  let answer = null;
  const h = await workspace(t, { groups: () => answer });
  const lanes = () => [...h.d.querySelectorAll('#twGrid .tw-lane-head')].map(head => head.dataset.lane);
  assert.deepEqual([weeks(h), lanes()], [[], ['AI2']]);
  // Said on the board and told to assistive technology; the bar stays the lanes' own.
  assert.equal(firstLine(h), 'The student groups could not be chosen. Showing the programme lanes instead.');
  assert.deepEqual([announced(h), status(h), h.d.getElementById('twLaneBar').dataset.view], [firstLine(h), '', 'lanes']);
  // Asked again by the user only.
  await h.w.selectBoard(2);
  await idle(h);
  assert.equal(reads(h), 1);
  answer = GROUPS();
  h.d.getElementById('twLaneResort').click();
  await wait(() => weeks(h).length === 4);
  assert.deepEqual([status(h), h.d.getElementById('twLaneBar').dataset.view], ['', 'groups']);
  assert.match(firstLine(h), /^Each group is one full week: .* what the students need, not who is seated\.$/);
  // Groups held already stay when a later read fails.
  answer = null;
  await drop(h, 10, cellOf(h, 'AI2|2|1', 'WED', '09:00'));
  assert.equal(weeks(h).length, 4);
  assert.equal(status(h), 'The groups could not be chosen again; the last ones stay.');
  answer = { known: false, programmes: ['AI2'], placed: [], boards: {} };
  h.d.getElementById('twLaneResort').click();
  await wait(() => !weeks(h).length);
  assert.equal(firstLine(h), 'This timetable holds no student numbers, so it has no student groups. Showing the programme lanes instead.');
  // L puts a section in a lane while the lanes are what is drawn.
  assert.equal(h.w.cardActionRefusal('lane', h.TW.placements[0]), '');
});

const laneReads = h => h.requests.filter(url => url.includes('lanes=1')).length;
test('chosen later, the view asks again for groups that failed and for the lanes it falls back to', async t => {
  let answer = null;
  const h = await workspace(t, { groups: () => answer, stored: { 'tw.boardGrouping': 'section' } });
  assert.deepEqual([reads(h), laneReads(h)], [0, 0]);
  await view(h, 'groups');
  await wait(() => h.d.querySelector('#twGrid .tw-lane-head'));
  assert.equal(firstLine(h), 'The student groups could not be chosen. Showing the programme lanes instead.');
  answer = GROUPS();
  await view(h, 'section');
  await view(h, 'groups');
  await wait(() => weeks(h).length === 4);
  assert.equal(reads(h), 2);
  // With groups to show, the lanes wait for a board that has none.
  const later = await workspace(t, { stored: { 'tw.boardGrouping': 'section' } });
  await view(later, 'groups');
  await wait(() => weeks(later).length === 4);
  assert.equal(laneReads(later), 0);
  await later.w.selectBoard(8);
  await wait(() => later.d.querySelector('#twGrid .tw-lane-head'));
  assert.equal(laneReads(later), 1);
  // Lanes the server could not sort are not asked for at every edit.
  const neither = await workspace(t, { groups: () => null, lanes: () => null });
  assert.equal(firstLine(neither), 'The student groups could not be chosen.');
  await drop(neither, 10, neither.d.querySelector('#twGrid .tw-cell[data-day="THU"][data-start="13:00"]'));
  assert.deepEqual([reads(neither), laneReads(neither)], [2, 1]);
});

test('the view is the user’s choice, kept in this browser; the lanes and the section numbers are as before', async t => {
  const h = await workspace(t);
  await view(h, 'programme');
  assert.deepEqual([...h.d.querySelectorAll('#twGrid .tw-lane-head')].map(head => head.dataset.lane), ['AI2']);
  assert.deepEqual([h.w.localStorage.getItem('tw.boardGrouping'), h.w.localStorage.getItem('tw.groupBy')], ['programme', 'programme']);
  assert.equal(h.d.querySelectorAll('#twGrid .is-week-clash, #twGrid [data-overlay="away"]').length, 0);
  await view(h, 'section');
  assert.equal(h.d.querySelector('#twGrid .tw-group-name').textContent.trim(), 'Section S1');
  await view(h, 'groups');
  assert.equal(weeks(h).length, 4);
  // Split view keeps its own two under the older name.
  assert.deepEqual([h.w.localStorage.getItem('tw.boardGrouping'), h.w.localStorage.getItem('tw.groupBy')], ['groups', 'section']);
  assert.equal(reads(h), 1, 'nothing changed, nothing read again');
  // L and G are the lanes’ own: here they say so.
  card(h, 'AI2|2|1', 10).focus();
  press(h, card(h, 'AI2|2|1', 10), 'l');
  press(h, card(h, 'AI2|2|1', 10), 'g');
  assert.equal(h.notes.length, 2);
  assert.match(h.notes[0][1], /^Student groups follow what the students need\. Group the board by programme /);
});

for (const [name, stored, expected] of [
  ['someone who grouped by section number still does', { 'tw.groupBy': 'section' }, 'section'],
  ['someone who had the lanes, the older default, opens on the groups', { 'tw.groupBy': 'programme' }, 'groups'],
  ['the lanes chosen since stay', { 'tw.boardGrouping': 'programme', 'tw.groupBy': 'programme' }, 'programme'],
]) {
  test(`opening: ${name}`, async t => {
    const h = await workspace(t, { stored });
    assert.equal(h.TW.groupBy, expected);
    assert.equal(h.d.querySelector('input[name="twGroupBy"]:checked').value, expected);
    assert.equal(reads(h), expected === 'groups' ? 1 : 0, 'the groups are read for their own view only');
  });
}

test('one group shown alone from the bar; a class only another group has brings them all back', async t => {
  const h = await workspace(t);
  chip(h, 'AI2|2|1').click();
  await settle();
  assert.deepEqual(weeks(h), ['AI2|2|1']);
  assert.deepEqual([chip(h, 'AI2|2|1').getAttribute('aria-pressed'), chip(h, '').getAttribute('aria-pressed')], ['true', 'false']);
  h.w.highlightWorkspacePlacements([14]);
  assert.deepEqual(weeks(h), ['AI2|2|1'], 'the group has it');
  h.w.highlightWorkspacePlacements([12]);
  assert.equal(weeks(h).length, 4);
  assert.ok(card(h, 'AI2|2|2', 12).classList.contains('highlight'));
  chip(h, 'other').click();
  await settle();
  assert.deepEqual(weeks(h), ['other']);
  chip(h, '').click();
  await settle();
  assert.equal(weeks(h).length, 4);
});

test('block mode: a toggle for each column the English class covers, and the lab times in their own table', async t => {
  const h = await workspace(t);
  const english = cellOf(h, 'AI2|2|1', 'MON', '13:00');
  const toggles = [...english.querySelectorAll(':scope > .tw-block-toggle')];
  assert.deepEqual(toggles.map(toggle => plain(toggle.getAttribute('aria-label'))), ['Block Monday 13:00–14:15', 'Block Monday 14:30–15:45', 'Block Monday 14:45–16:00']);
  assert.deepEqual(toggles.map(toggle => toggle.style.getPropertyValue('--tw-after')), ['2', '1', '0']);
  toggles[1].click();
  await idle(h);
  assert.deepEqual(h.writes.map(([url, body]) => [url, body.day, body.start]), [['/ops/tw/scenarios/1/blocked-slots/', 'MON', '14:30']]);
  assert.equal(h.d.querySelectorAll('#twGrid .tw-lab-grid').length, 0);
  h.TW.blockMode = true;
  h.w.renderGrid();
  assert.deepEqual([...h.d.querySelectorAll('#twGrid .tw-subhead')].map(head => plain(head.textContent)), ['Lab times']);
  assert.equal(h.d.querySelectorAll('#twGrid .tw-lab-grid').length, 1);
});

test('in Arabic the groups speak Arabic, with the numbers in their own forms', async t => {
  const h = await workspace(t, { arabic: true });
  assert.deepEqual(heads(h), [
    'H3 AI2 · المستوى 2 · مجموعتان · 27 طالباً منتظماً', 'H4 AI2 2-1 · 14 طالباً منتظماً', 'H4 AI2 2-2 · 13 طالباً منتظماً',
    'H3 DS2 · المستوى 2 · مجموعة واحدة · طالب منتظم واحد', 'H4 DS2 2-1 · طالب منتظم واحد', 'H3 شعب أخرى · ليست في أي من مجموعات هذه اللوحة',
  ]);
  assert.match(plain(h.d.querySelector('#twGrid .tw-week-clash').textContent), /^لقاءان في الوقت نفسه: GS104 S1 وAI201 S1، الأربعاء 16:00–16:25$/);
  assert.equal(courses(h, 'AI2|2|1')[4], 'STAT101 | غير موضوعة | 14');
  assert.equal(plain(card(h, 'AI2|2|1', 80).querySelector('.tw-card-overlay').textContent), 'على Term 8');
});

/* ── The module on its own ── */
test('module: the column rule, joined cells and the lab times of a column', () => {
  assert.equal(W.column(LECTURES, '14:45', '16:25'), 5);
  assert.equal(W.column([{ start: '09:00', end: '10:00' }, { start: '10:00', end: '11:00' }], '09:30', '10:30'), 0, 'the earlier on a tie');
  assert.equal(W.column(LECTURES, '20:00', '21:15'), 6, 'else the nearest');
  assert.deepEqual([W.column(LECTURES, '', '10:00'), W.column([], '09:00', '10:00'), W.column(LECTURES, '25:00', '26:00')], [-1, -1, -1]);
  assert.deepEqual([W.englishColumns(LECTURES, '13:00', '16:00'), W.englishColumns(LECTURES, '13:00', '14:15'), W.englishColumns(LECTURES, '19:00', '22:00')], [[3, 5], null, null]);
  assert.deepEqual(W.joined([[3, 5], [0, 1], [1, 2]]), [[0, 2], [3, 5]]);
  assert.deepEqual(LECTURES.map((_slot, i) => W.labTimes(LECTURES, LABS, i).map(slot => slot.start).join(' ')),
    ['09:00', '10:45', '10:45', '13:00', '14:45', '14:45', '15:50 16:30 17:40 19:30']);
  assert.deepEqual([W.labTimes(LECTURES, LABS, 9), W.labTimes(LECTURES, [], 0)], [[], []]);
});

test('module: classes clash when they meet at one time, not when one follows the other', () => {
  const at = (section, day, start, end) => ({ section, day, start, end });
  const found = list => W.clashes(list).map(({ a, b, day, start, end }) => [a.section, b.section, day, start, end].join(' '));
  assert.deepEqual(found([at(1, 'MON', '09:00', '10:15'), at(2, 'MON', '10:15', '11:30'), at(3, 'TUE', '09:00', '10:15')]), []);
  assert.deepEqual(found([at(1, 'MON', '09:00', '10:15'), at(2, 'mon', '10:00', '11:30'), at(4, 'SUN', '13:00', '16:00'), at(5, 'SUN', '14:45', '16:25')]),
    ['4 5 SUN 14:45 16:00', '1 2 MON 10:00 10:15']);
  assert.deepEqual(found([at(1, 'MON', '09:00', '10:15'), at(1, 'MON', '09:30', '10:45'), at(2, 'MON', '', '')]), [], 'a section never clashes with itself');
});

test('module: who shares a section, and what two answers differ by', () => {
  const answer = GROUPS();
  assert.deepEqual(W.sharers(answer).get(112).map(group => group.name), ['AI2 2-2', 'DS2 2-1']);
  assert.equal(W.sharers(answer).has(116), false);
  assert.deepEqual([W.sharers(null).size, W.shape(null)], [0, '[[],[]]']);
  const swapped = GROUPS({ swap: true });
  assert.equal(W.shape(answer), W.shape(swapped), 'the same sections and students');
  assert.equal(W.changes(answer.boards[2], swapped.boards[2]), 2);
  assert.equal(W.changes(answer.boards[2], answer.boards[2]), 0);
  // The same weeks under other numbers are the same groups.
  const renumbered = GROUPS();
  renumbered.boards[2].levels[0].groups.reverse().forEach((group, i) => { group.number = i + 1; });
  assert.equal(W.changes(answer.boards[2], renumbered.boards[2]), 0);
  // Two groups may have one week: a second one like it is a change.
  const board = (...groups) => ({ levels: [{ program: 'AI', term: 2, groups: groups.map((ids, i) => ({ number: i + 1, courses: ids.map(id => ({ section_id: id })) })) }] });
  assert.deepEqual([W.changes(board([1, 2], [3]), board([2, 1], [1, 2])), W.changes(board([1, 2], [2, 1]), board([1, 2], [1, 2]))], [1, 0]);
  const more = GROUPS();
  more.boards[2].levels[0].regular += 1;
  assert.notEqual(W.shape(answer), W.shape(more));
  assert.notEqual(W.shape(answer), W.shape(GROUPS({ placed: [110] })));
});
