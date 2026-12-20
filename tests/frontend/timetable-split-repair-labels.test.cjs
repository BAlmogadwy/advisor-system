'use strict';
/* The split page's repair panel names a candidate the run's time budget skipped
   "Not tested", never "Not feasible" (2026-12-20: on a production board every
   such candidate read as infeasible, and the headline said 0 feasible). */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const { JSDOM } = require('jsdom');

const root = path.resolve(__dirname, '..', '..');
const read = file => fs.readFileSync(path.join(root, file), 'utf8');

function load() {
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
  w.eval(source.slice(0, source.lastIndexOf('(function init() {')));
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
