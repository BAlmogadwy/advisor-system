/* The split page's repair panel for the suites that read it
 * (timetable-split-repair-arabic.test.cjs): the page in one language, with a run
 * and a whole-board plan, made up, that hold every part the panel can draw; and
 * every screen of it: the panel, each option's details, each question, the plan. */
const fs = require('node:fs');
const path = require('node:path');
const { JSDOM } = require('jsdom');
const root = path.resolve(__dirname, '..', '..');
const read = file => fs.readFileSync(path.join(root, file), 'utf8');

function load(language = 'en', page = read('static/js/page-timetable-workspace-split.js')) {
  const html = read('core/templates/core/timetable_workspace_split.html')
    .replace(/<script[\s\S]*?<\/script>/g, '')
    .replace(/{% if LANGUAGE_CODE == 'ar' %}([\s\S]*?){% else %}([\s\S]*?){% endif %}/g, (_all, ar, en) => (language === 'ar' ? ar : en))
    .replace(/{%[\s\S]*?%}/g, '').replace(/{{[\s\S]*?}}/g, '');
  const w = new JSDOM(html, { runScripts: 'outside-only', url: 'http://split.test/' }).window;
  Object.assign(w, { LANGUAGE_CODE: language, djCsrfToken: 'audit', INITIAL_SCENARIO: '', INITIAL_BOARD: '', DEFAULT_YEAR: '1448', DEFAULT_TERM: '2' });
  w.notices = [];
  w.notify = Object.fromEntries(['success', 'warning', 'error', 'info'].map(kind => [kind, message => w.notices.push(message)]));
  for (const file of ['shared-utils', 'timetable-meeting-policy', 'timetable-slot-config', 'timetable-section-teacher', 'timetable-programme-mark', 'timetable-said']) {
    w.eval(read(`static/js/${file}.js`));
  }
  // The declarations only: the closing init() boots the whole page.
  w.eval(`${page.slice(0, page.lastIndexOf('(function init() {'))}\n;globalThis.__page = { S, RP, serverSaid, badge: SPLIT_MOVE_WORDS.badge };`);
  const { S, RP, serverSaid, badge } = w.__page;
  S.scenarioId = 7;
  S.panes[0].boardData = { board: { id: 2 }, placements: [
    { id: 4, course_code: 'CS112', section: 'F1', course_name: 'Programming I', day: 'SUN', start_time: '09:00', end_time: '10:15', room: 'LIB830' },
    { id: 5, course_code: 'CS112', section: 'F1', course_name: 'Programming I', day: 'TUE', start_time: '13:00', end_time: '14:40', room: '' },
  ] };
  S.selectedPlacementId = 5;
  return { w, S, RP, serverSaid, badge };
}

/* A course's key as the server has it, of the longest: its words stand together. */
const LONG_KEY = 'MGT324::ENTREPRENEURSHIP_AND_SMALL_BUSINESS_MANAGEMENT';
const move = (id, section, label, day, start, end) => ({ placement_id: id, term_section_id: section, section_label: label, day, start, end });
const TWO_SECTIONS = [move(4, 10, 'CS112 F1', 'MON', '10:30', '11:45'), move(6, 10, 'CS112 F1', 'WED', '10:30', '11:45'), move(9, 20, 'AI371 F2', 'SUN', '09:00', '10:15')];
const check = (name, status, message) => ({ name, status, message });
const because = (code, message) => ({ code, message });

/* What the solver may say of an option: every part of the details dialog. */
const exact = (extra = {}) => ({
  enabled: true, solver_status: 'optimal', mode: 'conservative', solver_strategy: 'profile_pattern_cp_sat',
  blocked_recovered: 7, existing_lost: 0, students_moved: 3, unresolved_blocked: 2, variables: 91, student_level_variables: 370, runtime_ms: 477,
  solver_budget: { enabled: true, total_seconds: 5, stage_seconds: 1, runtime_ms: 477, proof_complete: true },
  warm_start: { enabled: true, used: true, strategy: 'profile_current_pattern_cp_sat_hint', hint_count: 91, profile_current_pattern_count: 88, current_assignment_hint_count: 12 },
  profile_solver: { enabled: true, strategy: 'profile_pattern_cp_sat', pattern_count: 91 },
  profile_compression: { enabled: true, student_count: 119, profile_count: 88, estimated_variable_reduction: 650, solver_used: true,
    sample_profiles: [{ profile_id: '59a74c404642', student_count: 5, option_variable_count: 4 }, { profile_id: '0c1d', student_count: 1, option_variable_count: 1 }] },
  min_cost_flow: { enabled: true, used: false, reason: 'not_simple_one_course_case', student_count: 119, section_count: 4, arc_count: 31 },
  large_neighbourhood: { enabled: true, used: false, reason: 'not_needed' },
  conflict_policy: { strategy: 'student_overlap_groups', logical_conflict_edges: 40, at_most_one_constraints: 9, pairwise_constraints: 4, too_large: true },
  cascade: { requires_multi_course_cascade: true, touched_course_count: 2, touched_courses: ['CS112', 'AI371'], multi_course_student_count: 1, required_change_count: 3,
    required_change_samples: [
      { student_id: 900001, course_key: 'CS112', change_type: 'newly_registered', before_section_id: '', after_section_id: 10 },
      { student_id: 900002, course_key: LONG_KEY, change_type: 'moved_section', before_section_id: 48211, after_section_id: 48190 },
      { student_id: 900003, course_key: 'AI371', change_type: 'lost_course', before_section_id: 21, after_section_id: '' },
    ] },
  unresolved_diagnostics: { reason_counts: { NO_CAPACITY_AFTER_REPAIR: 2, TIMETABLE_CLASH_WITH_PROTECTED_COURSES: 1 },
    students: [{ student_id: 900004, code: 'NO_CAPACITY_AFTER_REPAIR', message: 'All eligible target sections are full after protecting existing registrations' }] },
  eligibility_policy: { priority_group_counts: { normal: 100, graduating: 19 }, mobility_policy_counts: { priority_minimise_disruption: 19 },
    rejection_counts: { PROGRAM_MISMATCH: 12, SECTION_GENDER_MISMATCH: 1, MISSING_PREREQUISITES: 3, LOCKED_SECTION: 2, CLOSED_SECTION: 2, ROOM_TYPE_MISMATCH: 2, CAMPUS_MISMATCH: 1 },
    samples: [{ student_id: 900005, course_key: 'CS112', section: 'F2', reasons: [{ code: 'PROGRAM_MISMATCH' }, { code: 'PROGRAM_MISMATCH' }, {}] }] },
  objective: { trace: [{ stage: 1, name: 'maximize_blocked_recovery', status: 'optimal', value: 7, runtime_ms: 90, branches: 12 }, { stage: 2, name: 'minimize_moved_students', status: 'unknown' }] },
  ...extra,
});
const ranking = (score_rank, strategy, primary_reason) => ({ score_rank, strategy, primary_reason, criteria: [
  { name: 'protect_existing', sense: 'min', value: 0 }, { name: 'recover_blocked', sense: 'max', value: 7 }, { name: 'quick_critical', sense: 'min' }] });
const option = (candidate_id, extra = {}) => ({
  candidate_id, day: 'MON', start_time: '10:30', end_time: '11:45', room: '227FC003', status: 'feasible', solver_status: 'optimal', student_change_count: 6,
  metrics: { exact_repair: exact(), ranking: ranking(1, 'exact_repair_lexicographic', 'Requires no existing-student section movement.') },
  decision: { risk_level: 'safe', approve_allowed: true, blocked_reasons: [], cautions: [] },
  preflight: { status: 'fresh', current_state_valid: true, approve_ready: true, apply_ready: true, checks: [
    check('target_placement_snapshot', 'passed', 'Scoped placement snapshot still matches the analysis snapshot.'),
    check('hard_feasibility', 'passed', 'Room, instructor, lock and timetable feasibility still pass for the selected scope.'),
    check('student_assignments', 'passed', 'Current student assignments still match the audited proposal.')], blocking_reasons: [] },
  ...extra,
});

/* A run: `state` is what became of cand_001 ('', approved, applied, rolled_back). */
const run = ({ mode = 'conservative', state = '', freshness = {}, target = 4 } = {}) => ({
  run: { id: 'run-1', mode, target_placement_id: target },
  cache: { hit: true },
  summary: {
    feasible_candidate_count: 3, best_candidate_id: 'cand_001',
    student_solver: { solver_strategy_counts: { min_cost_flow: 3, profile_pattern_cp_sat: 2, large_neighbourhood_cp_sat: 1, unknown: 4 } },
    candidate_evaluation: { mode: 'in_memory_then_audited_bulk_persist', selected_candidate_count: 17, prepared_candidate_count: 79, solver_invoked_count: 31,
      total_evaluation_runtime_ms: 45100, budget: { limit_seconds: 45, budget_skipped_solver_count: 48 },
      best_candidate_reason: 'Recovers 7 blocked student(s) plus 2 additional requested course(s) with no existing registration loss.' },
    blocked_demand: { version: 'blocked-demand-v1', target_course_key: LONG_KEY, active_request_count: 9, explicit_request_count: 2, inferred_request_count: 7,
      already_registered_count: 1, ignored_request_count: 3, rows: [
        { student_id: 900001, course_key: 'CS112', source: 'scenario_course_demand', reason: 'scenario_request_rows_target_course', priority: 'normal' },
        { student_id: 900002, course_key: LONG_KEY, source: 'split_repair_panel', reason: 'manual_repair_panel', priority: 'normal' },
        { student_id: 900003, course_key: 'CS112', source: 'explicit_student_id', already_registered_target: true }] },
    ...(state === 'applied' ? { application: { status: 'applied', candidate_id: 'cand_001' } } : {}),
    ...(state === 'rolled_back' ? { rollback: { status: 'rolled_back', candidate_id: 'cand_001' } } : {}),
  },
  run_freshness: { status: 'fresh', recommendation_current: true, requires_rerun: false, fingerprint_matches_analysis: true, approval_state: state || 'none',
    message: 'This repair run still matches the current scenario inputs.', checks: [
      check('analysis_completed', 'passed', 'Repair analysis completed successfully.'),
      check('scenario_fingerprint', 'passed', 'Current timetable, assignments, rooms and eligibility inputs match the analysis snapshot.'),
      check('repair_lifecycle', 'informational', `Repair lifecycle is already ${state || 'applied'}.`)], blocking_reasons: [], ...freshness },
  rollback_preflight: state === 'applied' ? { status: 'ready', rollback_ready: true, candidate_id: 'cand_001', checks: [
    check('scenario_mutable', 'passed', 'Scenario is still mutable.'), check('target_placement_applied', 'passed', 'Scoped placements still match the applied repair candidate.'),
    check('before_snapshot_available', 'passed', 'Original placement snapshots are available for rollback.'),
    check('repair_owned_assignments', 'failed', 'Applied student assignment was modified after repair; manual review is required')],
  blocking_reasons: [because('REPAIR_ROLLBACK_STALE_STUDENT_ASSIGNMENT', 'Applied student assignment was modified after repair; manual review is required')] } : { status: 'not_applicable' },
  approvals: state ? [{ candidate_id: 'cand_001', status: state }] : [],
  audit_logs_truncated: true,
  audit_timeline: [
    { event: 'repair_analysis_started', summary: `Mode ${mode}; target placement ` },
    { event: 'repair_analysis_started', summary: `Mode ${mode}; target placement 4` },
    { event: 'repair_candidate_student_solver_completed', candidate_id: 'cand_001', summary: 'profile_pattern_cp_sat optimal; recovered 7, requested 2, moved 3' },
    { event: 'repair_candidate_student_solver_not_solved', candidate_id: 'cand_004', summary: 'Not tested: the time budget ran out first' },
    { event: 'repair_partner_moves_dropped', summary: 'repair_partner_moves_dropped' },
    { event: 'repair_analysis_completed', summary: '3 feasible / 79 candidates; 48 not tested (time ran out)' },
    { event: 'repair_approval_pending', summary: 'Read-only analysis created. Applying changes is disabled in this phase.' },
    { event: 'repair_candidate_approved', candidate_id: 'cand_001', summary: 'Approved cand_001' },
    { event: 'repair_approval_approved', candidate_id: 'cand_001', summary: 'Approved from split workspace repair panel' },
    { event: 'repair_evaluator_baseline_materialized', candidate_id: 'cand_001', summary: 'repair_evaluator_baseline_materialized' },
    { event: 'repair_candidate_applied', candidate_id: 'cand_001', summary: 'Applied cand_001; rollback available' },
  ],
  student_changes: [
    { candidate_id: 'cand_001', student_id: 900001, course_key: 'AI2::PROGRAM_ELECTIVE_COURSE_II', change_type: 'newly_registered', before_section_id: '', after_section_id: 48190 },
    { candidate_id: 'cand_001', student_id: 900002, course_key: LONG_KEY, change_type: 'moved_section', before_section_id: 48211, after_section_id: 48190 },
    { candidate_id: 'cand_001', student_id: 900004, course_key: 'CS112', change_type: 'unresolved', before_section_id: '', after_section_id: '' },
    { candidate_id: 'cand_001', student_id: 900005, course_key: 'STAT101', change_type: 'unchanged', before_section_id: 31, after_section_id: 31 },
  ],
  candidates: [
    option('cand_001', { metrics: { ...option('').metrics, move_scope: { moves: TWO_SECTIONS } },
      decision: { risk_level: 'caution', approve_allowed: true, apply_allowed: true, blocked_reasons: [], cautions: [
        because('REPAIR_MOVES_ANOTHER_SECTION', 'It also moves AI371 F2: both move together.'), because('REPAIR_MOVES_EXISTING_STUDENTS', 'Existing students will be moved between sections.'),
        because('REPAIR_MULTI_COURSE_CASCADE', 'The solution requires a multi-course cascade.')] } }),
    // Its answer would lose a course, and the timetable moved on.
    option('cand_002', { room: '', metrics: { exact_repair: exact({ existing_lost: 1, solver_strategy: 'min_cost_flow', min_cost_flow: { enabled: true, used: true, strategy: 'single_course_capacity_min_cost_flow', student_count: 9, section_count: 3, arc_count: 27 }, warm_start: { enabled: true, used: false, reason: 'hint_api_unavailable_or_rejected' }, cascade: { required_change_count: 1, touched_course_count: 1 }, solver_budget: { enabled: true, total_seconds: 5, stage_seconds: 1, proof_complete: false } }),
      ranking: ranking(2, 'exact_repair_lexicographic', 'Best lexicographic balance of protection, recovery and disruption.') },
    decision: { risk_level: 'blocked', blocked_reasons: [because('REPAIR_EXISTING_LOSS_BLOCKED', 'The candidate would lose existing registrations.')], cautions: [because('REPAIR_UNRESOLVED_REMAIN', 'Some blocked students remain unresolved.')] },
    preflight: { status: 'stale', current_state_valid: false, approve_ready: false, apply_ready: false, checks: [check('target_placement_snapshot', 'failed', 'Target placement changed after analysis; run a fresh repair analysis')],
      blocking_reasons: [because('REPAIR_STALE_PLACEMENT', 'Target placement changed after analysis; run a fresh repair analysis')] } }),
    // The bounded search, with its attempts.
    option('cand_003', { solver_status: 'feasible', metrics: { exact_repair: exact({ solver_strategy: 'large_neighbourhood_cp_sat', profile_solver: {}, large_neighbourhood: { enabled: true, used: true, neighbourhood: 'target_course_direct', relaxed_student_count: 30, fixed_student_count: 89, neighbourhood_count: 4, attempts: [
      { name: 'target_course_direct', reason: 'blocked students plus students currently occupying the target course', status: 'optimal', relaxed_student_count: 30, variables: 88, blocked_recovered: 5 },
      { name: 'capacity_pressure', reason: 'students occupying target-course sections with limited remaining capacity', failure_reason: 'variable_limit_exceeded', status: 'not_solved', relaxed_student_count: 80 },
      { name: 'adaptive_incumbent_cascade_g1', reason: 'incumbent changed students plus blocked target-course demand', status: 'feasible', relaxed_student_count: 40, variables: 120 },
      { name: 'adaptive_union_target_course_direct_capacity_pressure_g2', reason: 'hybrid of incumbent neighbourhood and capacity_pressure', relaxed_student_count: 60 }, {}] } }),
    ranking: ranking(3, 'exact_repair_lexicographic', 'Keeps existing registrations protected and leaves no blocked students unresolved.') } }),
    option('cand_004', { status: 'not_solved', solver_status: 'budget_exhausted', metrics: {}, decision: { risk_level: 'blocked', blocked_reasons: [because('REPAIR_CANDIDATE_NOT_TESTED', "The run's time budget ran out before this candidate was tested.")] }, preflight: { status: 'not_applicable', checks: [], skipped_reason: 'candidate_is_not_actionable' } }),
    option('cand_005', { status: 'not_solved', solver_status: 'infeasible', metrics: { exact_repair: exact({ solver_strategy: '', warm_start: {}, cascade: {}, eligibility_policy: {} }), ranking: ranking(0, 'preview_fallback_lexicographic', 'Ranked by preview impact because no exact solved repair metrics were available.') }, decision: { risk_level: 'blocked', blocked_reasons: [because('REPAIR_CANDIDATE_NOT_SOLVED', 'x')] } }),
    option('cand_006', { status: 'rejected_before_solver', solver_status: 'not_run', metrics: { ranking: ranking(0, 'preview_fallback_lexicographic', 'Rejected before solver by hard feasibility checks.') }, decision: { risk_level: 'blocked', blocked_reasons: [because('REPAIR_CANDIDATE_NOT_FEASIBLE', 'Only feasible candidates can be approved.')] }, preflight: {},
      rejection_reasons: [because('NO_POLICY_CLEAN_ROOM', 'No clean room is available'), because('TIME_OR_INSTRUCTOR_CONFLICT', '2 critical timetable issue(s)'), because('INSTRUCTOR_UNAVAILABLE', "The section's instructor cannot teach at this time"), { reason: 'LOCK_RESPECT' }, because('MOVE_SCOPE_SELF_OVERLAP', 'The scoped section sessions would overlap each other')] }),
  ],
});

const plan = (status = 'draft', extra = {}) => ({
  plan: { id: 'plan-1', status },
  summary: {
    active_item_count: 2, estimated_totals: { scenario_unresolved_students_before: 323, scenario_unresolved_students_after_plan: 309, distinct_target_students_recovered: 14, existing_lost: 0 },
    simulation: { selected_count: 2, scanned_run_count: 6 }, searches: { total: 12, finished: 11, errors: 1, untested_candidates: 2, two_section_items: 1 },
    governance: { approval_required: true, cross_board_is_not_primary_objective: true },
    skipped: [
      { course_key: 'CS114', code: 'REPAIR_GLOBAL_PLAN_TRIAL_TIME', message: 'Not tried with the items before it in time; build a new plan once this one is applied.' },
      { code: 'REPAIR_GLOBAL_PLAN_INVALID_OPPORTUNITY', message: 'Global plan opportunity has no repair candidate' },
      { course_key: 'AI236', message: 'Not applyable after the items before it: Candidate would lose existing registrations and cannot be applied' }, {}],
  },
  items: [
    { status: 'ready', candidate_id: 'cand_005', course_key: 'CS112', placement_id: 4, impact: { target_recovered_student_ids: [900001, 900002] }, links: { run_report: '/ops/tw/repair/runs/r1/report/' },
      metrics: { section_label: 'CS112 F1', destination: { day: 'MON', start_time: '10:30', end_time: '11:45' }, moves: TWO_SECTIONS, partner: { label: 'AI371 F2' }, blocked_recovered: 14, unresolved_blocked: 2, students_moved: 3, section_changes: 5 } },
    { status: 'applied', candidate_id: 'cand_001', course_key: 'CS114', placement_id: 8, metrics: { partner: {} } }, { status: 'skipped' },
  ],
  ...extra,
});
const building = (finished, total, current) => ({ plan: { id: 'plan-1', status: 'draft' }, build: { building: true, finished, total, current } });

/* The dialog that is open: its title, line, body and buttons, as the page set them. */
function dialog(w) {
  const at = id => w.document.getElementById(id);
  return { title: at('twsModalTitle').textContent, sub: at('twsModalSub').textContent, html: at('twsModalBody').innerHTML,
    buttons: [...w.document.querySelectorAll('#twsModalFooter button')].map(button => button.textContent) };
}

/* Every screen of the panel for one run, by name. */
async function runScreens({ w, S, RP }, data) {
  const screens = {};
  const ask = async (name, question) => {
    const asked = question();
    screens[name] = dialog(w);
    w.closeModal();
    await asked;
  };
  RP.repair.placementId = 5;
  RP.repair.run = data;
  const body = w.document.createElement('div');
  w.renderRpanelRepair(body);
  screens.panel = { html: body.innerHTML };
  for (const candidate of data.candidates) await ask(`details ${candidate.candidate_id}`, () => w.repairCandidateDetailModal(candidate, data));
  for (const { candidate_id: id } of data.candidates.slice(0, 2)) {
    await ask(`approve ${id}`, () => w.approveRepairCandidateFromPanel(id));
    await ask(`apply ${id}`, () => w.applyRepairCandidateFromPanel(id));
  }
  await ask('rollback', () => w.rollbackRepairFromPanel());
  // The same option, pressed on the board
  S.slotAssist.deepRepairRun = data;
  await ask('slot', () => w.applyDeepRepairCandidateFromSlot({ deepRepair: true, deepRepairCandidateId: 'cand_001', start: '10:30', end: '11:45' }, 5));
  w.toggleRpanel = w.setRpanelTab = () => {};
  w.openDeepRepairCandidateFromSlot({ deepRepairCandidateId: 'cand_001' }, 5);
  screens['slot loaded'] = { title: w.document.getElementById('twsStatusHover').textContent };
  return screens;
}

/* Every screen of the whole-board plan. */
async function planScreens({ w, RP }) {
  const screens = {};
  const show = (name, data) => {
    w.openGlobalRepairPlanModal(data);
    screens[name] = dialog(w);
    w.closeModal();
  };
  RP.globalRepair.plan = null;
  show('plan form', null);
  for (const status of ['draft', 'approved', 'applied', 'rolled_back', 'empty', 'failed']) {
    show(`plan ${status}`, plan(status, status === 'empty' ? { items: [], summary: { skipped: [] } } : {}));
  }
  RP.globalRepair.busy = true;
  for (const [name, data] of [['choosing', null], ['alone', building(2, 12, { course_key: 'CS112', section: 'F1', move_scope: 'single_session' })],
    ['together', building(3, 12, { course_key: 'CS112', section: 'F1', move_scope: 'lectures_only' })], ['trying', building(12, 12, null)]]) {
    show(`plan building, ${name}`, data);
  }
  RP.globalRepair.busy = false;
  RP.globalRepair.plan = plan('approved');
  for (const [name, question] of [['apply plan', w.applyGlobalRepairPlanFromModal], ['rollback plan', w.rollbackGlobalRepairPlanFromModal]]) {
    const asked = question(w.document.getElementById('twsModal'));
    screens[name] = dialog(w);
    w.closeModal();
    await asked;
  }
  w.closeModal();
  return screens;
}

module.exports = { load, read, run, plan, option, building, dialog, runScreens, planScreens, LONG_KEY };
