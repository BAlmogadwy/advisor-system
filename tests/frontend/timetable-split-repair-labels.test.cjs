'use strict';
/* The split page's repair panel names a candidate the run's time budget skipped
   "Not tested", never "Not feasible" (2026-12-20: on a production board every
   such candidate read as infeasible, and the headline said 0 feasible), and a
   candidate that moves two or more meetings names each one's new time, grouped
   by section when it moves another section too; approve and apply say both
   sections move together. "Lectures only" asked from a section's lab is about its
   lectures, and the panel says that the lab stays; a time on the board holds the
   best of its options, and applying it there names every class that moves
   (2026-12-27). */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const { JSDOM } = require('jsdom');

const root = path.resolve(__dirname, '..', '..');
const read = file => fs.readFileSync(path.join(root, file), 'utf8');
// A time is kept on one line (<bdi>): the words are compared.
const words = html => String(html).replace(/<\/?bdi[^>]*>/g, '');

function load(extra = '') {
  const html = read('core/templates/core/timetable_workspace_split.html')
    .replace(/<script[\s\S]*?<\/script>/g, '').replace(/{%[\s\S]*?%}/g, '').replace(/{{[\s\S]*?}}/g, '');
  const dom = new JSDOM(html, { runScripts: 'outside-only', url: 'http://split.test/' });
  const w = dom.window;
  Object.assign(w, { LANGUAGE_CODE: 'en', djCsrfToken: 'audit', INITIAL_SCENARIO: '', INITIAL_BOARD: '', DEFAULT_YEAR: '1448', DEFAULT_TERM: '1' });
  for (const file of ['shared-utils', 'timetable-meeting-policy', 'timetable-slot-config', 'timetable-section-teacher', 'timetable-programme-mark', 'timetable-said']) {
    w.eval(read(`static/js/${file}.js`));
  }
  const source = read('static/js/page-timetable-workspace-split.js');
  // The declarations only: the closing init() boots the whole page.
  w.eval(source.slice(0, source.lastIndexOf('(function init() {')) + extra);
  return w;
}

const SKIPPED = {
  status: 'not_solved',
  solver_status: 'budget_exhausted',
  decision: {
    risk_level: 'blocked',
    blocked_reasons: [{ code: 'REPAIR_SIMULATION_ONLY' }, { code: 'REPAIR_CANDIDATE_NOT_TESTED' }],
  },
};

test('a candidate the budget skipped reads Not tested, never Not feasible', () => {
  const w = load();
  assert.match(String(w.repairStatusBadge(SKIPPED, '')), />Not tested</);
  const gate = String(w.repairDecisionGateHtml(SKIPPED));
  assert.match(gate, /Not tested \(time ran out\)/);
  assert.doesNotMatch(gate, /Not feasible|Not solved/);
  assert.equal(w.repairSolverStrategyLabel('not_tested'), 'Not tested');
  // A candidate the solver did run keeps its own status.
  assert.match(String(w.repairStatusBadge({ status: 'not_solved', solver_status: 'infeasible' }, '')), />Not feasible</);
});

test('the run summary counts the candidates the budget left untested', () => {
  const w = load();
  const evaluation = { mode: 'in_memory_then_audited_bulk_persist', budget: { limit_seconds: 45, budget_skipped_solver_count: 4 } };
  const run = { run: { mode: 'simulation' }, summary: { feasible_candidate_count: 0, candidate_evaluation: evaluation } };
  assert.match(String(w.repairRunSummaryHtml(run)), /<b>4<\/b><span>Not tested<\/span>/);
  assert.match(String(w.repairCandidateEvaluationSummaryHtml(run.summary)), /4 not tested \(time ran out\)/);
  const none = { ...run, summary: { ...run.summary, candidate_evaluation: { ...evaluation, budget: { limit_seconds: 45, budget_skipped_solver_count: 0 } } } };
  assert.doesNotMatch(String(w.repairRunSummaryHtml(none)), /Not tested/);
  assert.doesNotMatch(String(w.repairCandidateEvaluationSummaryHtml(none.summary)), /not tested/);
});

test('a day-pattern candidate names every meeting it moves', () => {
  const w = load();
  const moves = [
    { placement_id: 2, day: 'MON', start: '16:00', end: '17:15' },
    { placement_id: 1, day: 'SUN', start: '16:00', end: '17:15' },
  ];
  const pattern = { candidate_id: 'cand_001', day: 'SUN', start_time: '16:00', end_time: '17:15', status: 'feasible', metrics: { move_scope: { moves } } };
  assert.equal(w.repairCandidateWhen(pattern), 'Sun 16:00–17:15 · Mon 16:00–17:15');
  assert.match(words(w.repairCandidateCardHtml(pattern, { run: { mode: 'simulation' } }, false)), /Sun 16:00–17:15 · Mon 16:00–17:15/);
  w.repairCandidateDetailModal(pattern, { run: { mode: 'simulation' }, student_changes: [] });
  assert.equal(w.document.getElementById('twsModalSub').textContent, 'Sun 16:00–17:15 · Mon 16:00–17:15');
  const single = { ...pattern, metrics: { move_scope: { moves: moves.slice(1) } } };
  assert.equal(w.repairCandidateWhen(single), 'Sun 16:00–17:15');
});

test('a two-section candidate names each section and its new times', () => {
  const w = load();
  const moves = [
    { placement_id: 1, term_section_id: 10, section_label: 'AI352 S1', day: 'WED', start: '11:00', end: '12:15' },
    { placement_id: 2, term_section_id: 10, section_label: 'AI352 S1', day: 'MON', start: '11:00', end: '12:15' },
    { placement_id: 3, term_section_id: 20, section_label: 'AI371 S1', day: 'TUE', start: '09:00', end: '10:15' },
    { placement_id: 4, term_section_id: 20, section_label: 'AI371 S1', day: 'SUN', start: '09:00', end: '10:15' },
  ];
  const pair = { candidate_id: 'cand_002', day: 'MON', start_time: '11:00', end_time: '12:15', status: 'feasible', metrics: { move_scope: { moves } } };
  assert.equal(w.repairCandidateWhen(pair), 'AI352 S1: Mon 11:00–12:15 · Wed 11:00–12:15; AI371 S1: Sun 09:00–10:15 · Tue 09:00–10:15');
  const gate = String(w.repairDecisionGateHtml({ decision: { risk_level: 'review', cautions: [{ code: 'REPAIR_MOVES_ANOTHER_SECTION' }] } }));
  assert.match(gate, /Moves another section too/);
  const unchecked = String(w.repairDecisionGateHtml({ decision: { risk_level: 'blocked', blocked_reasons: [{ code: 'REPAIR_PARTNER_NOT_FULLY_CHECKED' }] } }));
  assert.match(unchecked, /Other section not fully checked/);
  assert.equal(
    w.repairPairNote(pair),
    'Both sections move together, and Rollback restores both. AI352 S1: Mon 11:00–12:15 · Wed 11:00–12:15; AI371 S1: Sun 09:00–10:15 · Tue 09:00–10:15',
  );
  // One section, two meetings: nothing to say.
  const one = { ...pair, metrics: { move_scope: { moves: moves.slice(0, 2) } } };
  assert.equal(w.repairPairNote(one), '');
  assert.equal(w.repairPairNote({ day: 'SUN', start_time: '09:00', end_time: '10:15' }), '');
});

test('approve and apply say a two-section move moves both sections, and name them', async () => {
  // The page's own scope holds RP: a test sets the panel's run from inside it.
  const w = load('\n;globalThis.__setRepairRun = run => { RP.repair.run = run; };');
  const moves = [
    { placement_id: 1, term_section_id: 10, section_label: 'AI352 S1', day: 'MON', start: '16:00', end: '17:15' },
    { placement_id: 2, term_section_id: 20, section_label: 'AI371 S1', day: 'MON', start: '10:50', end: '12:05' },
  ];
  const pair = { candidate_id: 'cand_002', day: 'MON', start_time: '16:00', end_time: '17:15', status: 'feasible', metrics: { move_scope: { moves } }, decision: {}, preflight: {} };
  const single = { candidate_id: 'cand_001', day: 'SUN', start_time: '09:00', end_time: '10:15', status: 'feasible', metrics: {}, decision: {}, preflight: {} };
  w.__setRepairRun({ run: { id: 'run-1' }, candidates: [pair, single] });
  const bodies = [];
  w.confirmRepairAction = opts => { bodies.push(opts.body); return Promise.resolve(null); };

  await w.approveRepairCandidateFromPanel('cand_002');
  await w.applyRepairCandidateFromPanel('cand_002');
  await w.approveRepairCandidateFromPanel('cand_001');

  assert.equal(bodies.length, 3);
  const note = '<b>Two sections</b><span>Both sections move together, and Rollback restores both. AI352 S1: Mon 16:00–17:15; AI371 S1: Mon 10:50–12:05</span>';
  assert.ok(bodies[0].includes(note), 'approve names both sections');
  assert.ok(bodies[1].includes(note), 'apply names both sections');
  assert.ok(!bodies[2].includes('Two sections'), 'a one-section move says nothing more');
});

/* CS112 F1's lab (5) selected in pane A, "Lectures only" chosen in the panel, and
   every question to the server recorded; `candidates` are its answer. */
function labSelected(candidates = []) {
  const w = load('\n;globalThis.__audit = { S, RP };');
  w.notify = { success() {}, error() {} };
  const { S, RP } = w.__audit;
  const lab = { id: 5, course_code: 'CS112', section: 'F1', course_name: 'Programming I', day: 'TUE', start_time: '13:00', end_time: '14:40', room: 'LIB830' };
  S.panes[0].boardData = { board: { id: 2 }, placements: [lab] };
  S.selectedPlacementId = 5;
  RP.repair.moveScope = 'lectures_only';
  const asked = [];
  w.api = async (url, options) => { asked.push([url, JSON.parse(options.body)]); return { run: { id: 'run-1', target_placement_id: 4 }, summary: {}, candidates }; };
  const panel = () => {
    const body = w.document.createElement('div');
    w.renderRpanelRepair(body);
    return body.querySelector('.tws-repair-target').textContent.replace(/\s+/g, ' ').trim();
  };
  return { w, S, RP, asked, panel };
}

test('the panel says that the lab stays when its section’s lectures were analysed', async () => {
  const h = labSelected();
  const stays = 'The section’s lectures move; this lab stays at its time.';
  assert.ok(!h.panel().includes(stays), 'nothing analysed yet');
  await h.w.runRepairAnalysisFromPanel();
  assert.ok(h.panel().includes(stays), h.panel());
  h.RP.repair.run.run.target_placement_id = 5;
  assert.ok(!h.panel().includes(stays), 'a run about the lab itself');
});

test('the board asks for the selected class’s own times, the panel for what its choice moves', async () => {
  const { w, S, asked } = labSelected();
  Object.assign(S.slotAssist, { active: true, paneIdx: 0, placementId: 5, kind: 'lab', requestToken: 1 });
  S.slotAssist.candidates = new Map([['lab|MON|13:00', { kind: 'lab', day: 'MON', start: '13:00', end: '14:40' }]]);
  await w.refreshDeepRepairSlotAssist(5, 1);
  await w.runRepairAnalysisFromPanel();
  assert.deepEqual(
    asked.map(([url, body]) => [url, body.placement_id, body.move_scope, body.selected_moves]),
    [['/ops/tw/repair/analyse/', 5, 'lectures_only', true], ['/ops/tw/repair/analyse/', 5, 'lectures_only', undefined]],
  );
});

test('a time on the board holds the best of its options, whatever their order; the question before it is applied names every class that moves', async () => {
  const option = (id, score_rank, other, extra = {}) => ({
    candidate_id: id, day: 'SUN', start_time: '15:50', end_time: '17:05', score_rank, status: score_rank ? 'feasible' : 'rejected_before_solver', solver_status: score_rank ? 'optimal' : '',
    metrics: { exact_repair: { enabled: true, blocked_recovered: 1 }, move_scope: { moves: [{ placement_id: 5, term_section_id: 10, section_label: 'CS112 F1', day: 'SUN', start: '15:50', end: '17:05' }, { placement_id: 6, term_section_id: 10, section_label: 'CS112 F1', day: other, start: '15:50', end: '17:05', ...extra }] } },
  });
  const best = option('cand_002', 2, 'TUE'), worst = option('cand_009', 9, 'MON'), refused = option('cand_020', null, 'WED');
  const two = option('cand_001', 1, 'THU', { term_section_id: 20, section_label: 'AI371 S1' });
  for (const [rows, id, named] of [
    [[best, worst, refused], 'cand_002', ['Sun 15:50–17:05 · Tue 15:50–17:05']],
    [[refused, worst, best], 'cand_002', ['Sun 15:50–17:05 · Tue 15:50–17:05']],
    [[two, refused, worst, best], 'cand_001', ['CS112 F1: Sun 15:50–17:05; AI371 S1: Thu 15:50–17:05', 'Both sections move together, and Rollback restores both.']],
  ]) {
    const { w, S } = labSelected(rows);
    Object.assign(S.slotAssist, { active: true, paneIdx: 0, placementId: 5, kind: 'lect', requestToken: 1 });
    const key = w.slotAssistKey('lect', 'SUN', '15:50');
    S.slotAssist.candidates = new Map([[key, { kind: 'lect', day: 'SUN', start: '15:50', end: '17:05', rank: 3 }]]);
    await w.refreshDeepRepairSlotAssist(5, 1);
    const held = S.slotAssist.candidates.get(key);
    assert.deepEqual([held.deepRepairCandidateId, held.rank], [id, 3]);
    const questions = [];
    w.confirmRepairAction = opts => { questions.push(opts.body); return Promise.resolve(null); };
    await w.applyDeepRepairCandidateFromSlot(held, 5);
    assert.equal(questions.length, 1);
    for (const words of named) assert.ok(questions[0].includes(words), questions[0]);
  }
});

test('the details of an option are in words: no key of a course, no code of the server', () => {
  const w = load('\n;window.said = repairSaid;');
  const demand = { version: 1, active_request_count: 1, target_course_key: 'GS104::ETHICS', rows: [
    { student_id: 5, course_key: 'GS104::ETHICS', source: 'scenario_course_demand', reason: 'scenario_request_rows_target_course' },
  ] };
  const html = String(w.repairBlockedDemandHtml({ blocked_demand: demand }, { limit: 3 }));
  assert.match(html, />GS104<\/span>/);
  assert.match(html, /5 - GS104 - timetable course demand</);
  assert.match(html, /<em>timetable request rows target course<\/em>/);
  assert.match(String(w.repairStatusBadge({ solver_status: 'unknown' }, '')), />Unknown</);
  // A sentence stays as the server wrote it.
  assert.equal(w.said('Recovers 2 students (scenario_x)'), 'Recovers 2 students (scenario_x)');
});
