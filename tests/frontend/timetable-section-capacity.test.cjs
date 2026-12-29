/* Max students for ONE section (owner 2026-12-02): Selection's row, the
 * dialog, the save, Undo and Redo, the refusals, and Arabic. The main
 * workspace with its full script and template; controlled HTTP; no server. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const { JSDOM } = require('jsdom');
const root = path.join(__dirname, '../..');
const read = file => fs.readFileSync(path.join(root, file), 'utf8');
const settle = async () => { for (let i = 0; i < 6; i++) await new Promise(resolve => setImmediate(resolve)); };
const wait = async condition => { for (let i = 0; i < 200; i++) { if (condition()) return; await settle(); } assert.fail('UI did not settle'); };

const scenario = { id: 1, name: 'Cap', status: 'draft', slot_config: [{ label: '09:00', start: '09:00', end: '10:15' }] };
const board = { id: 2, label: 'Term 6', nominal_term: 6, primary_count: 40 };
const quality = { ok: true, scenario_id: 1, instructor: { assessed: true }, soft_seats: { assessed: true, unresolved: 0 }, rooms: { assessed: true, shortages: 0, details: [] }, assigned_student_clashes: { assessed: true, count: 0 } };
const at = (id, code, section, day, extra = {}) => ({
  id, course_code: code, course_key: code, section, term_section_id: id + 100, day, start_time: '09:00',
  end_time: '10:15', room: 'R1', meetings: [], available_capacity: 30, ...extra,
});

async function classic(t, { arabic = false, refuse = null, extra = {} } = {}) {
  const template = read('core/templates/core/timetable_workspace.html');
  const html = template.replace(/<script[\s\S]*?<\/script>/g, '').replace(/{%[\s\S]*?%}/g, '').replace(/{{[\s\S]*?}}/g, '');
  const dom = new JSDOM(html, { runScripts: 'outside-only', url: 'http://localhost/timetable-workspace/' });
  t.after(() => dom.window.close());
  const w = dom.window, d = w.document, requests = [], errors = [], posts = [], notes = [];
  const caps = {};
  const COURSE = { CS289: 40, COE226: 45 };
  w.addEventListener('error', e => errors.push(e.error));
  w.eval(read('static/js/shared-utils.js'));
  w.LANGUAGE_CODE = arabic ? 'ar' : 'en';
  d.documentElement.lang = arabic ? 'ar' : 'en';
  w._injectCsrf = x => x;
  w.esc = x => String(x ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  w.debounce = fn => fn;
  w.notify = Object.fromEntries(['error', 'warning', 'success'].map(type => [type, text => notes.push([type, text])]));
  w.dlg = { confirm: async () => false };
  const placements = () => [at(10, 'CS289', 'S1', 'SUN'), at(11, 'COE226', 'S1', 'MON'), at(12, 'CS289', 'S2', 'TUE', { shared_with_other_scenario: true })].map(p => {
    const own = caps[p.term_section_id];
    return { ...p, max_students: own ?? COURSE[p.course_code], max_students_source: own === undefined ? 'course' : 'section', course_max_students: COURSE[p.course_code], ...extra };
  });
  w.fetch = async (url, options = {}) => {
    requests.push(url);
    let answer, status = 200;
    if (url === '/ops/tw/section-capacity/') {
      const body = JSON.parse(options.body);
      posts.push(body);
      if (refuse) { answer = { ok: false, error: { code: refuse, message: 'no' } }; status = 409; }
      else {
        const course = body.term_section_id === 111 ? 45 : 40;
        const before = caps[body.term_section_id] ?? null;
        if (body.max_students === null) delete caps[body.term_section_id]; else caps[body.term_section_id] = body.max_students;
        answer = { ok: true, term_section_id: body.term_section_id, max_students: body.max_students ?? course, max_students_source: body.max_students === null ? 'course' : 'section', course_max_students: course, changed: before !== body.max_students };
      }
    } else if (url.startsWith('/ops/tw/scenarios/?')) answer = { scenarios: [scenario] };
    else if (url === '/ops/tw/scenarios/1/') answer = { scenario, active_job: null };
    else if (url.includes('/quality/')) answer = { ...quality };
    else if (url.startsWith('/ops/tw/boards/?')) answer = { boards: [board] };
    else if (/\/boards\/\d+\/$/.test(url)) answer = { placements: placements(), slot_config: scenario.slot_config };
    else if (url.includes('/conflicts/')) answer = { summary: { critical: 0 }, overlaps: [] };
    else if (url.includes('/capacity/')) answer = { courses: [], totals: {} };
    else if (url.includes('/budget/')) answer = { budget: [] };
    else if (url.includes('/unplaced/')) answer = { unplaced: [] };
    else if (url.includes('/readiness/')) answer = { ok: true, ready: true, blockers: [], warnings: [], blocker_items: [], warning_items: [] };
    else answer = { ok: true };
    return { ok: status < 400, status, json: async () => answer };
  };
  d.getElementById('twYear').value = '1448'; d.getElementById('twTerm').value = '1';
  for (const file of ['timetable-meeting-policy.js', 'timetable-slot-config.js', 'timetable-section-teacher.js', 'timetable-programme-mark.js', 'timetable-said.js', 'timetable-room-choice.js', 'timetable-hotspots.js', 'ux-controls.js', 'timetable-lane-groups.js', 'page-timetable-workspace.js']) {
    w.eval(read(`static/js/${file}`));
  }
  await wait(() => d.getElementById('twScenario').options.length === 2);
  d.getElementById('twScenario').value = '1';
  await w.onScenarioChange();
  await wait(() => !w.TW.qualityLoading && w.TW.loadedBoardId === 2);
  await settle();
  t.after(() => assert.deepEqual(errors, []));
  return { w, d, requests, posts, notes, caps };
}
const pick = async (h, id) => { h.d.querySelector(`#twGrid .tw-card[data-placement-id="${id}"]`).click(); await settle(); };
const row = h => h.d.querySelector('#twRightBody [data-tw-capacity]');
const button = h => h.d.querySelector('#twRightBody [data-tw-action="capacity"]');
const dialog = h => h.d.getElementById('twCapacityDialog');
const isOpen = h => dialog(h).open || dialog(h).hasAttribute('open');
const input = h => h.d.getElementById('twCapacityInput');
const submit = async h => { h.d.getElementById('twCapacityForm').dispatchEvent(new h.w.Event('submit', { bubbles: true, cancelable: true })); await settle(); };
const reads = (h, part) => h.requests.filter(url => url.includes(part)).length;

test('Selection shows the number seating uses and where it comes from, with Change…', async t => {
  const h = await classic(t);
  await pick(h, 10);
  assert.equal(row(h).querySelector('dt').textContent, 'Max students');
  assert.equal(row(h).querySelector('.tw-sel-cap-n').textContent, '40');
  assert.equal(row(h).querySelector('.tw-sel-hint').textContent, 'course default');
  assert.equal(button(h).textContent, 'Change…');
  assert.match(button(h).className, /btn btn-sm btn-neutral/);
  h.caps[110] = 30;
  await h.w.selectBoard(2);
  await settle();
  assert.equal(row(h).querySelector('.tw-sel-cap-n').textContent, '30');
  assert.equal(row(h).querySelector('.tw-sel-hint').textContent, 'set for this section');
});

test('a payload without the fields draws no row', async t => {
  const h = await classic(t, { extra: { max_students: undefined, course_max_students: undefined } });
  await pick(h, 10);
  assert.equal(row(h), null);
});

test('the dialog opens on the number, names the section, offers the course default, and Escape or Cancel writes nothing', async t => {
  const h = await classic(t);
  await pick(h, 10);
  button(h).focus();
  button(h).click();
  assert.ok(isOpen(h));
  assert.match(h.d.getElementById('twCapacityTitle').textContent, /^Max students · .*CS289 S1/);
  assert.equal(input(h).value, '40');
  assert.equal(h.d.getElementById('twCapacityDefaultText').textContent, 'Use the course default (40)');
  assert.equal(h.d.getElementById('twCapacityDefault').checked, true, 'no own number: the default is on');
  assert.equal(input(h).disabled, true);
  h.d.getElementById('twCapacityDefault').click();
  assert.equal(input(h).disabled, false);
  h.d.querySelector('#twCapacityDialog [data-dialog-close].btn-neutral:not(.btn-icon)').click();
  await settle();
  assert.equal(isOpen(h), false);
  assert.deepEqual(h.posts, []);
  assert.equal(h.d.activeElement, button(h), 'the keyboard comes back to Change…');
  button(h).click();
  // Escape is the browser's own close: it never reaches the page's save.
  h.w.UXControls.dialog.close(dialog(h), 'cancel');
  await settle();
  assert.equal(isOpen(h), false);
  assert.deepEqual(h.posts, []);
  assert.equal(h.d.activeElement, button(h));
});

test('a number outside 1 to 500 is said inside the dialog and never sent; a good one saves once, says so, and reads the board and its quality again', async t => {
  const h = await classic(t);
  await pick(h, 10);
  button(h).click();
  h.d.getElementById('twCapacityDefault').click();
  for (const bad of ['0', '501', 'abc', '', '3.5', '-2']) {
    input(h).value = bad;
    await submit(h);
    assert.equal(h.d.getElementById('twCapacityAlert').hidden, false, `"${bad}" is refused`);
    assert.equal(h.d.getElementById('twCapacityAlert').textContent, 'Enter a whole number from 1 to 500.');
    assert.ok(isOpen(h));
  }
  assert.deepEqual(h.posts, []);
  input(h).dispatchEvent(new h.w.Event('input', { bubbles: true }));
  assert.equal(h.d.getElementById('twCapacityAlert').hidden, true, 'typing again clears the line');
  const boards = reads(h, '/boards/2/'), qualities = reads(h, '/quality/');
  input(h).value = '30';
  await submit(h);
  assert.deepEqual(h.posts, [{ term_section_id: 110, max_students: 30 }]);
  assert.equal(isOpen(h), false);
  assert.ok(h.notes.some(([type, text]) => type === 'success' && /CS289 S1\u2069? *: max 30 students/.test(text)), JSON.stringify(h.notes));
  assert.ok(reads(h, '/boards/2/') > boards, 'the board is read again');
  assert.ok(reads(h, '/quality/') > qualities, 'the quality is read again, like any real edit');
  assert.match(h.requests.filter(url => url.includes('/quality/')).at(-1), /lens=1/, 'with the programme mix: seating changed');
  assert.equal(h.posts.length, 1, 'one write');
  assert.equal(row(h).querySelector('.tw-sel-cap-n').textContent, '30');
  assert.equal(row(h).querySelector('.tw-sel-hint').textContent, 'set for this section');
});

test('Enter saves, Arabic-Indic digits count, and the number it already has writes nothing', async t => {
  const h = await classic(t);
  await pick(h, 10);
  button(h).click();
  h.d.getElementById('twCapacityDefault').click();
  input(h).value = '\u0663\u0665';
  assert.ok(input(h).form.requestSubmit, 'a real form: Enter in the box submits it');
  input(h).form.requestSubmit();
  await settle();
  assert.deepEqual(h.posts, [{ term_section_id: 110, max_students: 35 }]);
  button(h).click();
  input(h).value = '35';
  await submit(h);
  assert.equal(h.posts.length, 1, 'the same number again is no write');
  assert.equal(isOpen(h), false);
});

test('"Use the course default" saves null, says so, and Undo and Redo go back and forth through the same endpoint', async t => {
  const h = await classic(t);
  await pick(h, 10);
  button(h).click();
  h.d.getElementById('twCapacityDefault').click();
  input(h).value = '30';
  await submit(h);
  button(h).click();
  assert.equal(h.d.getElementById('twCapacityDefault').checked, false);
  assert.equal(input(h).value, '30');
  h.d.getElementById('twCapacityDefault').click();
  assert.equal(input(h).value, '40', 'the default shows its number');
  await submit(h);
  assert.deepEqual(h.posts.at(-1), { term_section_id: 110, max_students: null });
  assert.ok(h.notes.some(([, text]) => /back to the course default \(40\)/.test(text)));
  assert.equal(row(h).querySelector('.tw-sel-hint').textContent, 'course default');
  const qualities = reads(h, '/quality/');
  h.d.getElementById('twUndo').click();
  await settle();
  assert.deepEqual(h.posts.at(-1), { term_section_id: 110, max_students: 30 });
  assert.equal(row(h).querySelector('.tw-sel-cap-n').textContent, '30');
  assert.ok(reads(h, '/quality/') > qualities, 'Undo reads the quality again');
  assert.match(h.requests.filter(url => url.includes('/quality/')).at(-1), /lens=1/, 'and the programme mix');
  h.d.getElementById('twUndo').click();
  await settle();
  assert.deepEqual(h.posts.at(-1), { term_section_id: 110, max_students: null }, 'the first Undo goes back to the default');
  assert.equal(row(h).querySelector('.tw-sel-hint').textContent, 'course default');
  h.d.getElementById('twRedo').click();
  await settle();
  assert.deepEqual(h.posts.at(-1), { term_section_id: 110, max_students: 30 });
  assert.equal(row(h).querySelector('.tw-sel-cap-n').textContent, '30');
});

test('refusals: published, loading, a planner job, a section another scenario owns and a Shared card shown for reference hold Change… with the page\u2019s words', async t => {
  const h = await classic(t);
  await pick(h, 10);
  const refusal = () => h.w.cardActionRefusal('capacity', h.w.TW.placements.find(p => p.id === 10));
  assert.equal(refusal(), '');
  h.w.TW.scenario.status = 'published';
  assert.equal(refusal().code, 'published');
  h.w.TW.scenario.status = 'draft';
  h.w.TW.plannerJob = { status: 'running' };
  assert.equal(refusal().code, 'job');
  h.w.TW.plannerJob = null;
  h.w.TW.loadedBoardId = null;
  assert.equal(refusal().code, 'loading');
  h.w.TW.loadedBoardId = 2;
  h.w.TW.overlayIds = new Set([110]);
  assert.equal(refusal().code, 'overlay');
  h.w.TW.overlayIds = new Set();
  // The held button does nothing, and says why.
  h.w.TW.scenario.status = 'published';
  h.w.redrawSelection();
  assert.equal(button(h).disabled, true);
  assert.match(h.d.getElementById('twSelActionNote').textContent, /published and read-only/);
  button(h).click();
  assert.equal(isOpen(h), false);
  h.w.TW.scenario.status = 'draft';
  await pick(h, 12);
  assert.equal(h.w.cardActionRefusal('capacity', h.w.TW.placements.find(p => p.id === 12)).code, 'external');
  assert.equal(button(h).disabled, true);
});

test('a refusal from the server stays inside the dialog and changes nothing', async t => {
  const h = await classic(t, { refuse: 'PLACEMENT_EXTERNALLY_OWNED' });
  await pick(h, 10);
  button(h).click();
  h.d.getElementById('twCapacityDefault').click();
  input(h).value = '30';
  await submit(h);
  assert.ok(isOpen(h));
  assert.match(h.d.getElementById('twCapacityAlert').textContent, /Another scenario owns/);
  assert.equal(h.w.TW.undoStack.length, 0);
  assert.equal(row(h).querySelector('.tw-sel-cap-n').textContent, '40');
});

test('Arabic: the row, its source, the dialog and the saved words, with the codes isolated', async t => {
  const h = await classic(t, { arabic: true });
  await pick(h, 10);
  assert.equal(row(h).querySelector('dt').textContent, 'الحد الأقصى للطلاب');
  assert.equal(row(h).querySelector('.tw-sel-hint').textContent, 'افتراضي المقرر');
  assert.equal(button(h).textContent, 'تغيير…');
  button(h).click();
  assert.match(h.d.getElementById('twCapacityTitle').textContent, /^الحد الأقصى للطلاب · \u2066CS289 S1\u2069$/);
  assert.equal(h.d.getElementById('twCapacityDefaultText').textContent, 'استخدم افتراضي المقرر (40)');
  h.d.getElementById('twCapacityDefault').click();
  input(h).value = 'x';
  await submit(h);
  assert.equal(h.d.getElementById('twCapacityAlert').textContent, 'أدخل عدداً صحيحاً من 1 إلى 500.');
  input(h).value = '30';
  await submit(h);
  assert.ok(h.notes.some(([, text]) => /^\u2066CS289 S1\u2069: الحد الأقصى 30 طالباً$/.test(text)), JSON.stringify(h.notes));
  assert.equal(row(h).querySelector('.tw-sel-hint').textContent, 'محدد لهذه الشعبة');
});

const labels = h => [...h.d.querySelectorAll('#twRightBody dt')].map(el => el.textContent);

test('one seat limit: an editable section draws "Max students" and never the budget "Capacity" row', async t => {
  const h = await classic(t, { extra: { max_students_editable: true } });
  h.caps[110] = 30;
  await h.w.selectBoard(2);
  await pick(h, 10);
  assert.ok(labels(h).includes('Max students'));
  assert.ok(!labels(h).some(text => /capacity/i.test(text)), labels(h).join('|'));
  assert.equal(row(h).querySelector('.tw-sel-cap-n').textContent, '30');
  assert.ok(button(h));
});

test('a registrar-owned section keeps "Registrar capacity", and Max students has no Change… but a muted note', async t => {
  const h = await classic(t, { extra: { max_students_editable: false, max_students_lock: 'registrar' } });
  await pick(h, 10);
  assert.ok(labels(h).includes('Registrar capacity'));
  const field = [...h.d.querySelectorAll('#twRightBody .tw-sel-field')].find(el => el.querySelector('dt').textContent === 'Registrar capacity');
  assert.equal(field.querySelector('dd').textContent.trim(), '30');
  assert.equal(button(h), null);
  assert.equal(row(h).querySelector('dt').textContent, 'Max students');
  assert.equal(row(h).querySelector('[data-tw-capacity-note]').textContent, "Registrar's section: its limit is not set here");
  assert.match(row(h).querySelector('[data-tw-capacity-note]').className, /tw-sel-hint/);
});

test('Arabic: the non-editable section says so in Arabic', async t => {
  const h = await classic(t, { arabic: true, extra: { max_students_editable: false } });
  await pick(h, 10);
  assert.ok(labels(h).includes('سعة التسجيل'));
  assert.equal(button(h), null);
  assert.equal(row(h).querySelector('[data-tw-capacity-note]').textContent, 'شعبة من جدول المسجّل: لا يُضبط حدها هنا');
});

test('a section another timetable also uses says so, not "Registrar’s section", and draws no "Registrar capacity" row', async t => {
  for (const [arabic, note, registrar] of [
    [false, "Another timetable also uses this section: its limit can't be set", 'Registrar capacity'],
    [true, 'شعبة يستخدمها جدول آخر أيضاً: لا يُضبط حدها', 'سعة التسجيل'],
  ]) {
    const h = await classic(t, { arabic, extra: { max_students_editable: false, max_students_lock: 'shared' } });
    await pick(h, 10);
    assert.ok(!labels(h).includes(registrar), labels(h).join('|'));
    assert.equal(button(h), null);
    assert.equal(row(h).querySelector('.tw-sel-cap-n').textContent, '40', 'the number seating applies');
    assert.equal(row(h).querySelector('[data-tw-capacity-note]').textContent, note);
  }
});

test('a 409 SECTION_NOT_SCENARIO_OWNED shows the same note in the dialog, not the generic error', async t => {
  const h = await classic(t, { refuse: 'SECTION_NOT_SCENARIO_OWNED' });
  await pick(h, 10);
  button(h).click();
  h.d.getElementById('twCapacityDefault').click();
  input(h).value = '30';
  await submit(h);
  assert.equal(h.d.getElementById('twCapacityAlert').textContent, "Registrar's section: its limit is not set here");
});

test('Change… waits with the other writes (data-tw-mutation)', async t => {
  const h = await classic(t);
  await pick(h, 10);
  assert.ok(button(h).hasAttribute('data-tw-mutation'));
});

test('ticking "Use the course default" keeps the typed number, and unticking brings it back', async t => {
  const h = await classic(t);
  await pick(h, 10);
  button(h).click();
  const tick = h.d.getElementById('twCapacityDefault');
  tick.click();
  input(h).value = '25';
  assert.equal(input(h).value, '25');
  tick.click();
  assert.equal(tick.checked, true);
  assert.equal(input(h).value, '40', 'the default shows while ticked');
  tick.click();
  assert.equal(tick.checked, false);
  assert.equal(input(h).value, '25', 'the typed number is back');
  assert.equal(input(h).disabled, false);
});

test('the split page shows the seat limit seating applies; only a registrar section keeps the registrar capacity', () => {
  const split = read('static/js/page-timetable-workspace-split.js');
  const start = split.indexOf('function splitSeatLimit(');
  const context = require('node:vm').createContext({});
  require('node:vm').runInContext(split.slice(start, split.indexOf('\nfunction ', start + 1)), context);
  const limit = pl => context.splitSeatLimit(pl);
  assert.equal(limit({ available_capacity: 25, max_students: 40, max_students_editable: true, max_students_lock: null }), 40);
  assert.equal(limit({ available_capacity: 25, max_students: 30, max_students_editable: false, max_students_lock: 'shared' }), 30, 'shared: the cap seating applies');
  assert.equal(limit({ available_capacity: 25, max_students: 40, max_students_editable: false, max_students_lock: 'registrar' }), 25);
  assert.equal(limit({ available_capacity: 25, max_students: 40, max_students_editable: false }), 25, 'a payload without the reason reads as before');
  assert.equal(limit({ available_capacity: 25 }), 25, 'no capacity fields: the registrar number');
});
