'use strict';
/* The whole-board repair plan is built one search per request (2026-12-21):
   Build plan starts it, each advance runs one search and the last finishes the
   plan. The modal names the section being checked; a busy solver is asked
   again after a pause; a refusal stops at once; a scenario switch stops the
   loop. A finished plan's cards name every new time, and a two-section item
   says both sections move together. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const { JSDOM } = require('jsdom');

const root = path.resolve(__dirname, '..', '..');
const read = file => fs.readFileSync(path.join(root, file), 'utf8');

function load(extra = '') {
  const html = read('core/templates/core/timetable_workspace_split.html')
    .replace(/<script[\s\S]*?<\/script>/g, '').replace(/{%[\s\S]*?%}/g, '').replace(/{{[\s\S]*?}}/g, '');
  const dom = new JSDOM(html, { runScripts: 'outside-only', url: 'http://split.test/' });
  const w = dom.window;
  Object.assign(w, { LANGUAGE_CODE: 'en', djCsrfToken: 'audit', INITIAL_SCENARIO: '', INITIAL_BOARD: '', DEFAULT_YEAR: '1448', DEFAULT_TERM: '1' });
  w.notices = [];
  w.notify = Object.fromEntries(['success', 'warning', 'error', 'info'].map(kind => [kind, message => w.notices.push([kind, message])]));
  for (const file of ['shared-utils', 'timetable-meeting-policy', 'timetable-slot-config', 'timetable-section-teacher', 'timetable-programme-mark', 'timetable-said']) {
    w.eval(read(`static/js/${file}.js`));
  }
  const source = read('static/js/page-timetable-workspace-split.js');
  // The declarations only: the closing init() boots the whole page.
  w.eval(source.slice(0, source.lastIndexOf('(function init() {')) + extra);
  return w;
}

const PAGE_HOOKS = '\n;globalThis.__rp = () => RP; globalThis.__setScenario = id => { S.scenarioId = id; };';

function building(finished, total, current) {
  return { ok: true, plan: { id: 'plan-1', status: 'draft' }, summary: { status: 'building' }, items: [], build: { building: true, total, finished, errors: 0, untested_candidates: 0, current } };
}

const DONE = {
  ok: true,
  plan: { id: 'plan-1', status: 'draft' },
  summary: { status: 'draft', active_item_count: 1, searches: { total: 2, finished: 2, errors: 1, untested_candidates: 1, two_section_items: 1 } },
  items: [],
  build: { building: false, total: 2, finished: 2, errors: 0, untested_candidates: 1, current: null },
  advance: { did: 'finish' },
};

/* fetch answers in order; each answer is [status, body]. */
function stubFetch(w, answers) {
  const calls = [];
  w.fetch = async (url, options) => {
    calls.push({ url, method: options?.method });
    const [status, body] = answers.shift();
    return { ok: status < 400, status, json: async () => body, headers: { get: () => null } };
  };
  return calls;
}

test('the progress line names the section and the way it is moved', () => {
  const w = load();
  const plan = building(2, 12, { course_key: 'AI352', section: 'S1', move_scope: 'lectures_only' });
  assert.equal(w.globalRepairPlanProgressText(plan), 'Checking AI352 S1, all lectures together (3 of 12)…');
  plan.build.current = { course_key: 'ENGL104::ENGLISH_FOR_WORK', section: 'S3', move_scope: 'single_session' };
  assert.equal(w.globalRepairPlanProgressText(plan), 'Checking ENGL104 S3, the meeting alone (3 of 12)…');
  assert.equal(w.globalRepairPlanProgressText(building(12, 12, null)), 'Checking the chosen repairs together…');
  assert.equal(w.globalRepairPlanProgressText(null), 'Choosing the sections to check…');
  const html = String(w.globalRepairPlanProgressHtml(plan));
  assert.match(html, /<b>2 of 12<\/b><span>Searches checked<\/span>/);
  assert.match(html, /Checking ENGL104 S3, the meeting alone \(3 of 12\)/);
});

test('the build advances until the plan is finished, waiting when the solver is busy', async () => {
  const w = load(PAGE_HOOKS);
  const waits = [];
  w.globalRepairWait = ms => { waits.push(ms); return Promise.resolve(); };
  const current = { course_key: 'AI352', section: 'S1', move_scope: 'single_session' };
  const calls = stubFetch(w, [
    [201, building(0, 2, current)],
    [503, { ok: false, code: 'SERVER_BUSY', error: { code: 'SERVER_BUSY', message: 'busy' } }],
    [200, { ...building(1, 2, current), advance: { did: 'search' } }],
    [200, { ...building(1, 2, current), advance: { did: 'wait' } }],
    [200, { ...building(2, 2, null), advance: { did: 'search' } }],
    [200, DONE],
  ]);

  const result = await w.buildGlobalRepairPlan(w.document.getElementById('twsModal'), { scenario_id: 7 });

  assert.equal(result.error, '');
  assert.equal(result.plan, w.__rp().globalRepair.plan);
  assert.equal(result.plan.advance.did, 'finish');
  assert.deepEqual(calls.map(call => call.url), [
    '/ops/tw/repair/global-plans/',
    ...Array(5).fill('/ops/tw/repair/global-plans/plan-1/advance/'),
  ]);
  assert.ok(calls.every(call => call.method === 'POST'));
  assert.deepEqual(waits, [5000, 3000]); // busy solver, then a search another page holds
});

test('a refusal stops the build at once, and lost contact after three tries', async () => {
  const w = load(PAGE_HOOKS);
  w.globalRepairWait = () => Promise.resolve();
  const current = { course_key: 'AI352', section: 'S1', move_scope: 'single_session' };
  let calls = stubFetch(w, [
    [201, building(0, 2, current)],
    [404, { ok: false, error: { code: 'NOT_FOUND', message: 'Global repair plan not found' } }],
  ]);
  let result = await w.buildGlobalRepairPlan(w.document.getElementById('twsModal'), {});
  assert.equal(result.error, 'Global repair plan not found');
  assert.equal(calls.length, 2);

  calls = stubFetch(w, [
    [201, building(0, 2, current)],
    [500, { ok: false, error: { message: 'boom' } }],
    [500, { ok: false, error: { message: 'boom' } }],
    [500, { ok: false, error: { message: 'boom' } }],
  ]);
  result = await w.buildGlobalRepairPlan(w.document.getElementById('twsModal'), {});
  assert.equal(result.error, 'boom');
  assert.equal(calls.length, 4);
});

test('a scenario switch stops the build and keeps nothing of it', async () => {
  const w = load(PAGE_HOOKS);
  w.globalRepairWait = () => Promise.resolve();
  const current = { course_key: 'AI352', section: 'S1', move_scope: 'single_session' };
  const answers = [
    [201, building(0, 3, current)],
    [200, { ...building(1, 3, current), advance: { did: 'search' } }],
  ];
  const calls = [];
  w.fetch = async url => {
    calls.push(url);
    const [status, body] = answers.shift();
    if (calls.length === 2) w.__rp().globalRepair.token += 1; // the user picked another scenario
    return { ok: status < 400, status, json: async () => body, headers: { get: () => null } };
  };

  const result = await w.buildGlobalRepairPlan(w.document.getElementById('twsModal'), {});

  assert.equal(result.stale, true);
  assert.equal(result.plan, null);
  assert.equal(calls.length, 2);
});

test('Build plan shows the progress, then the finished plan', async () => {
  const w = load(PAGE_HOOKS);
  w.__setScenario(7);
  w.globalRepairWait = () => Promise.resolve();
  const current = { course_key: 'AI352', section: 'S1', move_scope: 'lectures_only' };
  const seen = [];
  const answers = [
    [201, building(0, 1, current)],
    [200, { ...building(1, 1, null), advance: { did: 'search' } }],
    [200, DONE],
  ];
  const sent = [];
  w.fetch = async (url, options) => {
    sent.push(JSON.parse(options.body));
    seen.push(w.document.getElementById('twsModalBody').textContent.replace(/\s+/g, ' '));
    const [status, body] = answers.shift();
    return { ok: status < 400, status, json: async () => body, headers: { get: () => null } };
  };
  w.openGlobalRepairPlanModal();
  const modal = w.document.getElementById('twsModal');

  await w.createGlobalRepairPlanFromModal(modal);

  // Each section is searched as deeply as the panel's own analysis.
  assert.deepEqual(sent[0].limits, { max_candidates: 80, max_solver_seconds: 5, max_total_solver_seconds: 45 });
  assert.equal(sent[0].scenario_id, 7);
  assert.match(seen[0], /Choosing the sections to check…/);
  assert.match(seen[1], /Checking AI352 S1, all lectures together \(1 of 1\)…/);
  assert.match(seen[2], /Checking the chosen repairs together…/);
  const body = modal.querySelector('#twsModalBody').textContent;
  assert.match(body, /2 of 2 searches checked/);
  assert.match(body, /1 option not tested \(time ran out\)/);
  assert.match(body, /1 search could not finish/);
  assert.match(body, /1 item moves two sections/);
  const buttons = [...modal.querySelectorAll('#twsModalFooter button')].map(btn => btn.textContent);
  assert.deepEqual(buttons, ['New plan', 'Close']);
  assert.equal(w.__rp().globalRepair.busy, false);
  assert.deepEqual(w.notices.map(([kind]) => kind), ['success']);
});

test('a course is asked for by its code: every course of the timetable that has it is meant', async () => {
  const w = load(`${PAGE_HOOKS}
    globalThis.__open = placements => { S.panes[0].boardData = { placements }; }; globalThis.__sb = () => SB;`);
  w.__setScenario(7);
  w.globalRepairWait = () => Promise.resolve();
  const sent = [];
  w.fetch = async (url, options) => {
    sent.push([url, options?.body && JSON.parse(options.body).course_keys]);
    const body = url.endsWith('/budget/') ? { ok: true, budget: [
      { course_code: 'CS112', course_key: 'CS112::PROGRAMMING_I' },
      { course_code: 'CS112', course_key: 'CS112::PROGRAMMING_II' },
      { course_code: 'AI352', course_key: 'AI352::MACHINE_LEARNING' },
    ] } : DONE;
    return { ok: true, status: 200, json: async () => body, headers: { get: () => null } };
  };
  const ask = async courses => {
    w.__rp().globalRepair.plan = null;
    w.openGlobalRepairPlanModal();
    const modal = w.document.getElementById('twsModal');
    modal.querySelector('#twsGlobalRepairCourseKeys').value = courses;
    await w.createGlobalRepairPlanFromModal(modal);
    return sent.splice(0);
  };

  // Of the open boards only one of the two is known: the list of the timetable is read first.
  w.__open([{ id: 1, course_code: 'CS112', course_key: 'CS112::PROGRAMMING_II' }]);
  const plans = '/ops/tw/repair/global-plans/';
  assert.deepEqual(await ask('cs 112، AI999,AI352::MACHINE_LEARNING'), [
    ['/ops/tw/scenarios/7/budget/', undefined],
    [plans, ['CS112::PROGRAMMING_I', 'CS112::PROGRAMMING_II', 'AI999', 'AI352::MACHINE_LEARNING']],
  ]);
  // It is there now. Without a course nothing is read for it.
  assert.deepEqual(await ask('AI352'), [[plans, ['AI352::MACHINE_LEARNING']]]);
  w.__sb().budgetFor = null;
  assert.deepEqual(await ask(''), [[plans, []]]);
});

test('a finished plan names each item\'s new times, and a two-section item says so', () => {
  const w = load();
  const moves = [
    { placement_id: 1, term_section_id: 10, section_label: 'AI352 S1', day: 'WED', start: '10:00', end: '11:15', room: 'A1' },
    { placement_id: 2, term_section_id: 10, section_label: 'AI352 S1', day: 'MON', start: '10:00', end: '11:15', room: 'A1' },
    { placement_id: 3, term_section_id: 20, section_label: 'DS201 S1', day: 'THU', start: '09:00', end: '10:15', room: 'A2' },
  ];
  const pair = {
    status: 'ready',
    candidate_id: 'cand_005',
    course_key: 'AI352',
    placement_id: 1,
    metrics: {
      section_label: 'AI352 S1',
      destination: { day: 'MON', start_time: '10:00', end_time: '11:15', room: 'A1' },
      moves,
      partner: { label: 'DS201 S1', course_key: 'DS201' },
      blocked_recovered: 14,
    },
    impact: { target_recovered_student_ids: [1, 2] },
    links: { run_report: '/ops/tw/repair/runs/r1/report/' },
  };
  const single = {
    status: 'ready',
    candidate_id: 'cand_001',
    course_key: 'ENGL104',
    placement_id: 9,
    metrics: {
      section_label: 'ENGL104::ENGLISH_FOR_WORK S3',
      destination: { day: 'SUN', start_time: '08:00', end_time: '09:15', room: 'B1' },
      moves: [{ placement_id: 9, term_section_id: 30, day: 'SUN', start: '08:00', end: '09:15', room: 'B1' }],
      partner: null,
    },
    impact: {},
    links: {},
  };
  const html = String(w.globalRepairPlanItemsHtml({ items: [pair, single] }));

  assert.match(html, /<b>AI352 S1<\/b><span>AI352 S1: Mon 10:00–11:15 · Wed 10:00–11:15; DS201 S1: Thu 09:00–10:15 · ready<\/span>/);
  assert.match(html, /Moves DS201 S1 too<\/span><span>Both sections move together, and Rollback restores both\.<\/span>/);
  assert.match(html, /<b>14<\/b><span>Recovered<\/span>/);
  assert.match(html, /data-global-repair-report="\/ops\/tw\/repair\/runs\/r1\/report\/"/);
  assert.match(html, /<b>ENGL104 S3<\/b><span>Sun 08:00–09:15 · ready<\/span>/);
  assert.equal((html.match(/Both sections move together/g) || []).length, 1);
  // An item from before 2026-12-21 carries no moves: it still reads as before.
  const old = String(w.globalRepairPlanItemsHtml({ items: [{ status: 'ready', course_key: 'AI101::INTRODUCTION_TO_AI', placement_id: 4, metrics: {}, impact: {}, links: {} }] }));
  assert.match(old, /<b>AI101<\/b><span>Placement 4 · ready<\/span>/);
});

test('a plan in flight cannot be replaced from the dialog', () => {
  const w = load(PAGE_HOOKS);
  w.__setScenario(7);
  for (const [status, replaceable] of [['draft', true], ['empty', true], ['approved', false], ['applied', false], ['rolled_back', true]]) {
    w.openGlobalRepairPlanModal({ ...DONE, plan: { id: 'plan-1', status } });
    const buttons = [...w.document.querySelectorAll('#twsModalFooter button')].map(btn => btn.textContent);
    assert.deepEqual(buttons, replaceable ? ['New plan', 'Close'] : ['Close'], status);
  }
});
