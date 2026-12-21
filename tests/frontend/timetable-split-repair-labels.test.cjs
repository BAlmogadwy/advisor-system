'use strict';
/* The split page's repair panel names a candidate the run's time budget skipped
   "Not tested", never "Not feasible" (2026-12-20: on a production board every
   such candidate read as infeasible, and the headline said 0 feasible), and a
   candidate that moves two or more meetings names each one's new time, grouped
   by section when it moves another section too; approve and apply say both
   sections move together. */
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
  for (const file of ['shared-utils', 'timetable-meeting-policy', 'timetable-slot-config', 'timetable-section-teacher', 'timetable-programme-mark']) {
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
  assert.match(w.repairStatusBadge(SKIPPED, ''), />Not tested</);
  const gate = w.repairDecisionGateHtml(SKIPPED);
  assert.match(gate, /Not tested \(time ran out\)/);
  assert.doesNotMatch(gate, /Not feasible|Not solved/);
  assert.equal(w.repairSolverStrategyLabel('not_tested'), 'Not tested');
  // A candidate the solver did run keeps its own status.
  assert.match(w.repairStatusBadge({ status: 'not_solved', solver_status: 'infeasible' }, ''), />infeasible</);
});

test('the run summary counts the candidates the budget left untested', () => {
  const w = load();
  const evaluation = { mode: 'in_memory_then_audited_bulk_persist', budget: { limit_seconds: 45, budget_skipped_solver_count: 4 } };
  const run = { run: { mode: 'simulation' }, summary: { feasible_candidate_count: 0, candidate_evaluation: evaluation } };
  assert.match(w.repairRunSummaryHtml(run), /<b>4<\/b><span>Not tested<\/span>/);
  assert.match(w.repairCandidateEvaluationSummaryHtml(run.summary), /4 not tested \(time ran out\)/);
  const none = { ...run, summary: { ...run.summary, candidate_evaluation: { ...evaluation, budget: { limit_seconds: 45, budget_skipped_solver_count: 0 } } } };
  assert.doesNotMatch(w.repairRunSummaryHtml(none), /Not tested/);
  assert.doesNotMatch(w.repairCandidateEvaluationSummaryHtml(none.summary), /not tested/);
});

test('a day-pattern candidate names every meeting it moves', () => {
  const w = load();
  const moves = [
    { placement_id: 2, day: 'MON', start: '16:00', end: '17:15' },
    { placement_id: 1, day: 'SUN', start: '16:00', end: '17:15' },
  ];
  const pattern = { candidate_id: 'cand_001', day: 'SUN', start_time: '16:00', end_time: '17:15', status: 'feasible', metrics: { move_scope: { moves } } };
  assert.equal(w.repairCandidateWhen(pattern), 'SUN 16:00-17:15 · MON 16:00-17:15');
  assert.match(w.repairCandidateCardHtml(pattern, { run: { mode: 'simulation' } }, false), /SUN 16:00-17:15 · MON 16:00-17:15/);
  w.repairCandidateDetailModal(pattern, { run: { mode: 'simulation' }, student_changes: [] });
  assert.equal(w.document.getElementById('twsModalSub').textContent, 'SUN 16:00-17:15 · MON 16:00-17:15');
  const single = { ...pattern, metrics: { move_scope: { moves: moves.slice(1) } } };
  assert.equal(w.repairCandidateWhen(single), 'SUN 16:00-17:15');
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
  assert.equal(w.repairCandidateWhen(pair), 'AI352 S1: MON 11:00-12:15 · WED 11:00-12:15 | AI371 S1: SUN 09:00-10:15 · TUE 09:00-10:15');
  const gate = w.repairDecisionGateHtml({ decision: { risk_level: 'review', cautions: [{ code: 'REPAIR_MOVES_ANOTHER_SECTION' }] } });
  assert.match(gate, /Moves another section too/);
  const unchecked = w.repairDecisionGateHtml({ decision: { risk_level: 'blocked', blocked_reasons: [{ code: 'REPAIR_PARTNER_NOT_FULLY_CHECKED' }] } });
  assert.match(unchecked, /Other section not fully checked/);
  assert.equal(
    w.repairPairNote(pair),
    'Both sections move together, and Rollback restores both. AI352 S1: MON 11:00-12:15 · WED 11:00-12:15 | AI371 S1: SUN 09:00-10:15 · TUE 09:00-10:15',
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
  const note = '<b>Two sections</b><span>Both sections move together, and Rollback restores both. AI352 S1: MON 16:00-17:15 | AI371 S1: MON 10:50-12:05</span>';
  assert.ok(bodies[0].includes(note), 'approve names both sections');
  assert.ok(bodies[1].includes(note), 'apply names both sections');
  assert.ok(!bodies[2].includes('Two sections'), 'a one-section move says nothing more');
});
