/* A timetable the person may open and not change (can_edit: false), on the workspace and
 * on the split view: nothing is offered that the server would refuse, nothing is sent, and
 * the page says why. The same steps on one they may change do send, so the test sees both. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const { JSDOM } = require('jsdom');
const root = path.join(__dirname, '../..');
const read = file => fs.readFileSync(path.join(root, file), 'utf8');
const strip = html => html.replace(/<script[\s\S]*?<\/script>/g, '').replace(/{%[\s\S]*?%}/g, '').replace(/{{[\s\S]*?}}/g, '');
const settle = async () => { for (let i = 0; i < 6; i++) await new Promise(resolve => setImmediate(resolve)); };
const wait = async condition => { for (let i = 0; i < 100; i++) { if (condition()) return; await settle(); } assert.fail('The page did not settle'); };
const WHY = 'You can view this timetable. Your roles do not include changing it.';
const board = { id: 2, label: 'Term 1', nominal_term: 1, primary_count: 1, placement_count: 1 };
const placement = { id: 10, term_section_id: 110, course_code: 'IS201', course_key: 'IS201', course_name: 'Data', section: 'S1', day: 'SUN', start_time: '09:00', end_time: '10:15', room: 'R1', meetings: [], is_locked: false };
const slots = [{ label: '09:00', start: '09:00', end: '10:15' }];

function open(t, template, canEdit, extra) {
  const dom = new JSDOM(strip(read(`core/templates/core/${template}.html`)), { runScripts: 'outside-only', url: 'http://timetable.test/', pretendToBeVisual: true });
  const w = dom.window, d = w.document, requests = [], notices = [], errors = [];
  w.addEventListener('error', event => errors.push(event.error));
  t.after(() => { w.close(); assert.deepEqual(errors, []); });
  d.documentElement.lang = 'en';
  const scenario = { id: 1, name: 'IS men', status: 'draft', slot_config: slots, can_edit: canEdit };
  Object.assign(w, { LANGUAGE_CODE: 'en', djCsrfToken: 'x', INITIAL_SCENARIO: '', INITIAL_BOARD: '', DEFAULT_YEAR: '1448', DEFAULT_TERM: '1', debounce: callback => callback, _injectCsrf: value => value, confirm: () => true, matchMedia: () => ({ matches: false }), dlg: { confirm: async () => true } }, extra);
  w.HTMLElement.prototype.scrollIntoView = () => {};
  w.HTMLDialogElement.prototype.showModal = function showModal() { this.open = true; };
  w.HTMLDialogElement.prototype.close = function close() { this.open = false; };
  w.notify = Object.fromEntries(['success', 'warning', 'error', 'info'].map(kind => [kind, text => notices.push(text)]));
  w.console.error = () => {};
  w.fetch = async (url, options = {}) => {
    requests.push({ url, method: options.method || 'GET' });
    let body = { ok: true, candidates: [], instructors: [], summary: {}, budget: [], unplaced: [], courses: [], totals: {}, overlaps: [], instructor_clashes: [], room_clashes: [] };
    if (url.startsWith('/ops/tw/scenarios/?')) body = { scenarios: [scenario] };
    else if (url === '/ops/tw/scenarios/1/') body = { scenario, active_job: null };
    else if (url.startsWith('/ops/tw/boards/?')) body = { boards: [board] };
    else if (url === '/ops/tw/boards/2/') body = { board, placements: [{ ...placement }], slot_config: slots };
    else if (url.includes('/plan-lens/')) body = { plan_lens: { plans: [], courses: {}, sections: {} } };
    return { ok: true, status: 200, json: async () => body };
  };
  for (const file of ['shared-utils', 'icons', 'timetable-access', 'timetable-meeting-policy', 'timetable-slot-config', 'timetable-section-teacher', 'timetable-programme-mark', 'timetable-said', 'timetable-course-editor']) w.eval(read(`static/js/${file}.js`));
  return { w, d, notices, scenario, saves: () => requests.filter(one => one.method !== 'GET').map(one => one.url) };
}

async function split(t, canEdit) {
  const h = open(t, 'timetable_workspace_split', canEdit);
  h.w.eval(`${read('static/js/page-timetable-workspace-split.js')}\n;globalThis.__view = { S, RP };`);
  await settle();
  const { S, RP } = h.w.__view;
  Object.assign(S, { scenarioId: 1, scenarioMeta: h.scenario, boards: [board], cols: 1, rows: 1, selectedPlacementId: 10, selectedPaneIdx: 0 });
  Object.assign(S.panes[0], { boardId: 2, boardData: { board, placements: [{ ...placement }], slot_config: slots } });
  Object.assign(RP, { open: true, tab: 'selection' });
  h.w.renderPane(0); h.w.renderRpanel(); h.w.openDrawer(0, 10);
  await settle();
  return h;
}

const SPLIT_STEPS = {
  'the L key': h => h.d.dispatchEvent(new h.w.KeyboardEvent('keydown', { bubbles: true, key: 'l' })),
  'the Delete key': h => h.d.dispatchEvent(new h.w.KeyboardEvent('keydown', { bubbles: true, key: 'Delete' })),
  'a drop on another time': h => h.w.movePlacementToSlot({ placementId: 10, targetPaneIdx: 0, sourcePaneIdx: 0, day: 'MON', start: '09:00', end: '10:15' }),
  'the repair analysis': h => h.w.runRepairAnalysisFromPanel(),
  'a course from the list': h => h.w.doCreatePlanned(2, 'IS201', 'MON', '09:00', '10:15'),
};
for (const [name, step] of Object.entries(SPLIT_STEPS)) {
  test(`split view: ${name} sends nothing and says why`, async t => {
    const h = await split(t, false);
    await step(h); await settle();
    assert.deepEqual(h.saves(), []);
    assert.ok(h.notices.includes(WHY), JSON.stringify(h.notices));
  });
  test(`split view: ${name} is sent by whoever may change it`, async t => {
    const h = await split(t, true);
    await step(h);
    await wait(() => h.saves().length > 0);
    for (let i = 0; i < 5; i++) await settle(); // the reload that follows a save
    assert.ok(!h.notices.includes(WHY));
  });
}

test('split view: what would be refused is not offered', async t => {
  const offered = async canEdit => {
    const h = await split(t, canEdit);
    h.w.syncSplitScenarioActions();
    const off = selector => h.d.querySelector(selector).disabled;
    return [h.d.querySelector('.cell[data-placement-id="10"]').getAttribute('draggable') === 'false',
      off('#twsDrawerLock'), off('#twsDrawerRemove'), off('[data-protect="section"]'),
      !h.d.getElementById('twsSelRepair'), h.d.querySelector('#twsGridKeys [data-changes]').hidden];
  };
  assert.deepEqual(await offered(false), Array(6).fill(true));
  assert.deepEqual(await offered(true), Array(6).fill(false));
});

test('split view: a click on a lesson shows it without the times it could move to', async t => {
  for (const canEdit of [false, true]) {
    const h = await split(t, canEdit);
    h.d.querySelector('.cell[data-placement-id="10"]').dispatchEvent(new h.w.MouseEvent('click', { bubbles: true, detail: 1 }));
    await settle();
    assert.equal(h.w.__view.S.slotAssist.active, canEdit);
    assert.match(h.d.getElementById('twsStatusHover').textContent, /IS201/);
  }
});

test('split view: the empty timetable dialog has a place for programmes only when roles ask for it', async t => {
  const h = await split(t, true);
  await h.w.openNewScenarioModal();
  assert.equal(h.d.getElementById('twsSNArea'), null);
});

async function workspace(t, canEdit) {
  const h = open(t, 'timetable_workspace', canEdit);
  h.d.getElementById('twYear').value = '1448'; h.d.getElementById('twTerm').value = '1';
  h.w.eval(`${read('static/js/page-timetable-workspace.js')}\n;globalThis.__view = { twFetch, cardActionRefusal, activateListRow, blockTogglesDrawn, openCourseEditor };`);
  h.w.eval(read('static/js/ux-controls.js'));
  await wait(() => h.d.getElementById('twScenario').options.length === 2);
  h.d.getElementById('twScenario').value = '1';
  await h.w.onScenarioChange();
  await settle();
  return Object.assign(h, h.w.__view);
}

test('workspace: every card action is refused in the same words, and none for whoever may change it', async t => {
  for (const [canEdit, expected] of [[false, WHY], [true, undefined]]) {
    const h = await workspace(t, canEdit);
    for (const kind of ['move', 'room', 'capacity', 'place']) {
      assert.equal(h.cardActionRefusal(kind, h.w.TW.placements[0]).text, expected, kind);
    }
    assert.equal(h.blockTogglesDrawn(), canEdit);
  }
});

test('workspace: a change is not sent, a new timetable and an export are', async t => {
  const h = await workspace(t, false);
  const heard = [];
  for (const url of ['/ops/tw/placements/10/move/', '/ops/tw/boards/create/', '/ops/tw/section-capacity/', '/ops/tw/section-group/', '/ops/tw/section-lane/', '/ops/tw/scenarios/1/blocked-slots/', '/ops/tw/repair/analyse/']) {
    assert.equal(await h.twFetch(url, { method: 'POST' }), null);
    await h.twFetch(url, { method: 'POST', _onError: body => { heard.push(body.error.message); return true; } });
  }
  assert.deepEqual(h.saves(), []);
  assert.deepEqual([...new Set(h.notices)], [WHY]);
  assert.deepEqual(heard, Array(7).fill(WHY));
  await h.twFetch('/ops/tw/scenarios/create/', { method: 'POST' });
  await h.twFetch('/ops/tw/scenarios/1/export-per-plan/', { method: 'POST' });
  assert.equal(h.saves().length, 2);
});

test('workspace: the course dialog and the English row say the true reason', async t => {
  const h = await workspace(t, false);
  h.openCourseEditor();
  const dialog = h.d.querySelector('dialog[aria-label="Add course / section"]');
  assert.ok(dialog.textContent.includes(WHY));
  assert.ok(!dialog.textContent.includes('published'));
  assert.ok([...dialog.querySelectorAll('button[type="submit"]')].every(button => button.disabled));
  const row = h.d.createElement('div');
  row._twEnglish = () => assert.fail('the pattern chooser opened');
  h.activateListRow(row);
  await wait(() => h.d.body.textContent.includes(WHY));
});
