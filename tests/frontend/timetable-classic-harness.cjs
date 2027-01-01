'use strict';
/* The classic timetable workspace in jsdom, answered by the split view's pretend server
   (split-page-server.cjs) and, for what only this page asks, by the answers here. SCREENS
   opens its boards, tabs and windows and the result of each kind of run. */
const { begin, electives, leftToRight, until, rest, english, miscounted } = require('./split-page-harness.cjs');
const { read } = require('./student-groups-harness.cjs');
const { ACTIONS, BLOCKED_RUN, FULL, LANES, LENS, NO_ANSWER, OLD_RUN, placed, plus, refusal, ROOMS, SAME_RUN, SCENARIO, TIMES, WORSE_RUN } = require('./split-page-server.cjs');

const SCRIPTS = ['shared-utils', 'icons', 'ux-controls', 'dialog', 'timetable-access', 'timetable-request-failure', 'timetable-meeting-policy', 'timetable-slot-config',
  'timetable-section-teacher', 'timetable-programme-mark', 'timetable-said', 'timetable-room-choice', 'timetable-hotspots', 'timetable-course-editor', 'timetable-departments', 'timetable-lane-groups',
  'timetable-group-week', 'timetable-own-time', 'timetable-teacher-change', 'timetable-electives', 'timetable-generate-times'];
const PAGE = 'static/js/page-timetable-workspace.js';
const CARD = 'core/static/core/js/pr8_async_job_adapter.js';
const TEMPLATE = 'core/templates/core/timetable_workspace.html';
/* The parts the template takes in, each from its own file. */
const PARTS = /{% include "(core\/partials\/(?:timetable_own_time|timetable_teacher_change|timetable_electives|pr8_async_job_card)\.html)" %}/g;
const LTR = leftToRight('static/css/timetable-workspace.css');
/* Said in Latin letters on purpose: the keys of the keyboard, a kind of file, the women's side,
   the name a time was saved under, and a course's name as this page shows it (courseDisplayName). */
const KNOWN = /Programming I\b|Discrete Structures|Calculus II\b|Islamic Values|English Language Skills II\b|Principles of Statistics|AI Programming|Computer Organization|Database Systems|Page Up\/Down:|Enter:|Esc:|\b[MTRLG]:|\bXLSX\b|\(R على البطاقة\)|طالبات \(F\)|M أو F\b|(?:Lab|Online) \d(?=\u2069| \(\d\d:\d\d–\d\d:\d\d\)\u2069)/g;
const JOB = '00000000-0000-0000-0000-000000000001';

/* Why a time is not free, one of each kind. */
const other = (code, extra = {}) => ({ course_code: code, section: 'S1', board_id: 3, board_label: 'Term 4', day: 'SUN', start: '10:30', end: '11:45', ...extra });
const met = (issue_kind, severity, extra = {}) => ({ issue_kind, severity, source: issue_kind, meeting: null, other: null, room: null, teacher: null, students: null, blocked_students: null, ...extra });
const verdict = (...items) => {
  const counts = { critical: 0, warning: 0, info: 0 };
  items.forEach(one => { counts[one.severity] += 1; });
  return { severity: ['critical', 'warning', 'info'].find(one => counts[one]) || 'ok', counts, students: 9, items, more: items.length > 3 ? 2 : 0, own_section_meeting: false };
};
const VERDICTS = [
  verdict(),
  verdict(met('softOverlap', 'warning', { students: 4, blocked_students: 0, other: other('CS112', { board_id: 2, board_label: 'Term 2' }) }), met('roomElsewhere', 'warning', { room: '172FB012', other: other('CS240') })),
  verdict(met('time', 'critical', { students: 25, other: other('CS163') }), met('instructor', 'critical', { teacher: 'Dr. One', other: other('CS240') }), met('room', 'critical', { room: '172FB012', other: other('CS240') }),
    met('blocked', 'critical'), met('instructorElsewhere', 'warning', { teacher: 'Dr. One', other: other('CS240') }), met('crossBoard', 'warning', { students: 21, other: other('CS240') }),
    met('crossBoardMinor', 'info', { students: 3, other: other('CS240') })),
];
const TIMES_HERE = TIMES.map(({ student_outcome, ...row }, i) => ({ ...row, rank: i + 1, verdict_rank: i + 1, verdict: VERDICTS[i % VERDICTS.length] }));

/* The publish check: every kind of line it has. */
const line = (code, count, params = {}, board = true) => ({ code, count, board_id: board ? 2 : null, board_label: board ? 'Term 2' : null, params });
const CLASS = { course_code: 'CS163', course_key: 'CS163::DISCRETE_STRUCTURES', section: 'S1' };
const BLOCKERS = [
  line('no_boards', null, {}, false), line('board_no_placements', null), line('board_critical_conflicts', 2), line('board_blocked_slot_placements', 1, { slots: ['SUN 09:00', 'THU 16:00'] }),
  line('board_room_conflicts', 1), line('board_sections_without_rooms', 1), line('missing_required_section', 1, { ...CLASS, programme_term: 2, planned_sections: 3, used_sections: 1 }, false),
  line('incomplete_section_pattern', 1, { ...CLASS, placed_meetings: 1, expected_meetings: 2 }),
  line('invalid_section_pattern', null, { ...CLASS, detail: 'English section requires a complete weekly pattern' }),
];
const WARNINGS = [
  line('board_warnings', 3), line('cross_board_conflicts', 1, { threshold: 20 }, false),
  line('english_access_blocked', 3, { english_code: 'ENG102', english_key: 'ENG102::ENGLISH_LANGUAGE_SKILLS_II', course_code: 'CS112', course_key: 'CS112::PROGRAMMING_I', shared: 30, blocking_sections: ['CS112 S1'] }, false),
  line('online_window_room_class', 1, { ...CLASS, placement_id: 10, day: 'SUN', slot_label: 'Online 1', start: '17:40', end: '19:20' }),
  line('section_meeting_pattern_mismatch', 1, { ...CLASS, placement_ids: [10], placed_minutes: [75, 75], expected_label: '2 × 100 min', expected_durations: [100, 100] }),
  line('meeting_pattern_no_window', 1, { ...CLASS, expected_label: '2 × 100 min', expected_durations: [100, 100] }, false),
  line('cross_board_section_times', 1, { more: 2, examples: [{ course_code: 'CS163', section: 'S1', boards: [{ board_label: 'Term 2', meetings: [{ day: 'SUN', start: '09:00', end: '10:15' }] }, { board_label: 'Term 4', meetings: [{ day: 'MON', start: '09:00', end: '10:15' }] }] }] }, false),
  line('cross_board_room_conflicts', 1, { more: 0, examples: [{ room: '172FB012', day: 'SUN', start: '09:00', end: '10:15', sections: [{ course_code: 'CS163', section: 'S1', board_labels: ['Term 2'] }, { course_code: 'CS240', section: 'S1', board_labels: ['Term 4'] }] }] }, false),
  line('board_teacher_rule_violations', 1, { teachers: ['Dr. One'] }),
];
const READINESS = { ok: true, readiness: { ready: false, blocker_items: BLOCKERS, warning_items: WARNINGS,
  blockers: [...BLOCKERS.map(one => one.code), "Board 'Term 2': 2 critical conflicts"], warnings: WARNINGS.map(one => one.code) } };

const seats = (high_risk, required, flexible) => ({ assessed: true, layout: 'tiered', high_risk, required, flexible, total: high_risk + required + flexible });
const quality = lens => ({ ok: true, scenario_id: 1, ...lens,
  instructor: { assessed: true, working_days: 18, idle_minutes: 780, instructors: 4 }, soft_seats: { assessed: true, unresolved: 18 },
  rooms: { assessed: true, shortages: 3, missing: 1, undersized: 1, incompatible: 1, clashes: 1, details: ['missing', 'undersized', 'incompatible', 'clash'].map((reason, i) => (
    { course_code: 'CS163', section_id: 'CS163::DISCRETE_STRUCTURES_S1', placement_ids: [13 + i % 2], day: 'TUE', start_min: 630, end_min: 705, rooms: [i ? '172FB012' : 'UNASSIGNED'], reasons: [reason], required_capacity: 26, required_type: 'lecture' })) },
  seats: seats(2, 10, 36), best_seats: { ...seats(1, 4, 20), courses: { 'CS163::DISCRETE_STRUCTURES': 3 } }, assigned_student_clashes: { assessed: true, count: 2, students: 2 },
  registration_blockers: { assessed: true, students: 14, requests: 15, courses: [{ course_key: 'CS163::DISCRETE_STRUCTURES', course_code: 'CS163', students: 14, reasons: { all_clash: 9, all_full: 3, no_section: 1, mixed: 1 }, placements: [{ id: 13, board_id: 2 }],
    blocked_by: [{ course_key: 'CS112::PROGRAMMING_I', course_code: 'CS112', section: 'S1', students: 9, every_section: 9, placements: [{ id: 10, board_id: 2 }] }], blocked_by_more: 1 }] },
  english_access: { violations: 1, blocked_students: 3, time_unseated: 0, by_course: {}, pairs: [{ english: 'ENG102::ENGLISH_LANGUAGE_SKILLS_II', course: 'CS112::PROGRAMMING_I', shortfall: 3, binding_sections: ['CS112::PROGRAMMING_I_S1'] }], capacity_short: {}, unmeasured: {} },
});

/* One class moved to a better time, as the suggestions have it. */
const suggestion = (id, code, extra = {}) => ({ placement_id: id, term_section_id: 100 + id, board_id: 2, board_label: 'Term 2', course_code: code, course_key: `${code}::X`, section: 'S1',
  from: { day: 'SUN', start: '09:00', end: '10:15' }, to: { day: 'MON', start: '16:00', end: '17:15' }, room: 'UNASSIGNED', locked: false,
  after: { high_risk: 1, required: 9, flexible: 36, total: 46 }, change: { high_risk: -1, required: -1, flexible: 0, total: -2 }, goals: { high_risk: 1, t1: 5, t2_over: 4, total: 46 }, verdict: VERDICTS[1], ...extra });
const SUGGESTIONS = { ok: true, scenario_id: 1, available: true, layout: 'tiered', before: seats(2, 10, 36), goals: { high_risk: 2, t1: 6, t2_over: 4, total: 48 },
  groups: { high_risk: { best: [suggestion(10, 'CS112')], unlocked: [suggestion(10, 'CS112')] }, required: { best: [suggestion(13, 'CS163', { locked: true, verdict: VERDICTS[2] })], unlocked: [] }, total: { best: [], unlocked: [] } } };

/* The lanes of the first board, one for each reason, and students a lane could not seat. */
const REASONS = [['AI2', 'share'], ['SHARED', 'mixed'], ['DS2', 'mark', 'DS2'], ['AI2', 'placed'], ['SHARED', 'unseated'], ['SHARED', 'outside'], ['AI2', 'demand'], ['AI2', 'share']];
const LANES_HERE = { 2: { ...LANES[2], health: { AI2: { students: 4, courses: [{ code: 'CS163', students: 3, reasons: { full: 1, clash: 2 } }, { code: 'GS104', students: 1, reasons: { both: 1 } }, { code: 'STAT103', students: 1, reasons: { other: 1 } }] } },
  sections: Object.fromEntries(Object.entries(LANES[2].sections).map(([id, row], i) => { const [lane, reason, mark = '', chosen = ''] = REASONS[i]; return [id, { ...row, lane, reason, mark, placed: chosen, mix: i === 5 ? { UNKNOWN: 5, DS2: 1 } : row.mix, group: i === 3 ? 1 : null }]; })) } };

/* The class times saved under a name (core/timetable_workspace_views.py): kept in `h.times`. */
const SAVED = { id: 1, name: 'Old term', slots: [{ label: '10:00-10:50', start: '10:00', end: '10:50' }, { label: '11:00-11:50', start: '11:00', end: '11:50' }], lab_slots: [], is_default: false, revision: 3, created_by: 'Dr. One', can_edit: true };
const saveTimes = (h, id, body) => {
  const row = { ...SAVED, id: Number(id), name: body.name, slots: body.slots, lab_slots: body.lab_slots, revision: (body.revision || 0) + 1 };
  h.times = [...h.times.filter(one => one.id !== row.id), row];
  return { ok: true, template: row };
};
const TIMES_ANSWERS = [
  [/\/slot-templates\/$/, h => ({ ok: true, templates: h.times })],
  [/\/slot-templates\/create\/$/, (h, _found, body) => saveTimes(h, 40 + h.times.length, body)],
  [/\/slot-templates\/(\d+)\/update\/$/, (h, [, id], body) => saveTimes(h, id, body)],
  [/\/slot-templates\/(\d+)\/delete\/$/, (h, [, id]) => { h.times = h.times.filter(one => one.id !== Number(id)); return { ok: true, deleted: Number(id) }; }],
];

/* What the server answers only this page. */
const ANSWERS = [
  ...TIMES_ANSWERS,
  [/\/scenarios\/1\/quality\/\?(.*)$/, (_h, [, asked]) => quality({ ...(/lens=1/.test(asked) && { plan_lens: LENS }), ...(/lanes=1/.test(asked) && { board_lanes: LANES_HERE }) })],
  [/\/scenarios\/1\/best-seating\/$/, () => ({ ok: true, best_seats: seats(1, 4, 20) })],
  [/\/scenarios\/1\/readiness\/$/, () => READINESS],
  [/\/scenarios\/1\/move-suggestions\/$/, () => SUGGESTIONS],
  [/\/boards\/\d+\/unplaced\/$/, () => ({ ok: true, count: 1, unplaced: [{ term_section_id: 190, course_code: 'CS240', course_name: 'DISCRETE STRUCTURES', course_key: 'CS240::X', section: 'S1', available_capacity: 20, registered_count: null, programs: [],
    meetings: [{ day: 'THU', start_time: '09:00', end_time: '10:40', room: '172FB012', instructor: 'Dr. One' }] }] })],
  [/\/placements\/\d+\/slot-candidates\/\?verdict=1/, () => ({ ok: true, current_impact: { student_affected_count: 25 }, current_verdict: VERDICTS[2], hard_student_threshold: 20, candidates: TIMES_HERE })],
  [/\/placements\/\d+\/room-candidates\/\?audit=1$/, (h, [, id]) => ({ ok: true, target: { day: 'TUE', start: '10:30', end: '11:45', required_capacity: 30, required_type: 'lecture', required_gender: 'M', is_online: false,
    audit: { assessed: true, save: 'room_only', required_type: 'lecture', required_capacity: 30, capacity_source: 'budget', required_gender: 'M', boards: [{ board_id: 2, board_label: 'Term 2', programmes: ['AI2'] }], placement_ids: [13], moving_placement_ids: [13], kept: [], current: null } },
    summary: { total: ROOMS.length, available: 2, clean: 1, blocked: 1, is_online: false },
    candidates: ROOMS.map((one, i) => ({ ...one, audit: { compatible: !i, undersized: i === 1, reasons: i ? ['type', 'gender', 'programme', 'department'].slice(0, i) : [], programme_board_ids: [2], quality_reasons: i ? ['undersized'] : [] } })) })],
  [/\/placements\/(\d+)\/own-time\/preview\/$/, (h, [, id], body) => {
    const row = placed(h, id), end = plus(body.start_time, 75);
    return { ok: true, locked: [], in_break: ['11:45', '13:00'], moves: [], classes: [{ placement_id: row.id, day: row.day, start: row.start_time, end: row.end_time, new_start: body.start_time, new_end: end,
      regular_slot: { start: '09:00', end: '10:15' }, own_section_meeting: false, new: VERDICTS[2], gone: VERDICTS[1], staying: { critical: 1, warning: 0, info: 0 } }] };
  }],
  [/\/placements\/(\d+)\/own-time\/$/, (h, [, id], body) => ({ ok: true, placement: Object.assign(placed(h, id), { start_time: body.start_time }), placements: [placed(h, id)], validation: {} })],
  [/\/slots\/update\/$/, (_h, _found, body) => (body.confirm ? { ok: true, hidden_count: 1 } : refusal('8 meetings', 409, 'SLOT_EDIT_NEEDS_CONFIRMATION', {
    hidden: [{ placement_id: 10, course_code: 'CS112', section: 'S1', board_id: 2, board_label: 'Term 2', day: 'SUN', start: '09:00', end: '10:15' }], hidden_count: 1, dropped_flags: [], fingerprint: 'f' }))],
  [/\/blocked-slots\/$/, (_h, _found, body) => ({ ok: true, blocked_slots: [{ day: 'SUN', start: '09:00' }], ...body })],
  [/\/scenarios\/1\/copy\/$/, () => ({ ok: true, scenario: { ...SCENARIO, id: 12, name: 'A copy' } })],
  [/\/section-capacity\/$/, () => ({ ok: true, max_students: 20, available_capacity: 20 })],
];
/* `address` opens the page at another one, without a timetable when it names none; `before`
   changes what the server wrote, before the page's script runs. */
async function open(language = 'en', { page = read(PAGE), card = read(CARD), address = '?scenario=1&board=2', before = () => {} } = {}) {
  const template = read(TEMPLATE).replace(PARTS, (_all, part) => read(`core/templates/${part}`));
  const { h, load } = begin(language, { template, url: `/timetable-workspace/${address}`, scripts: SCRIPTS, globals: { defaultYear: '1448', defaultTerm: '2', debounce: work => work, _injectCsrf: headers => headers } });
  const { w, d } = h;
  h.ltr = LTR;
  h.known = KNOWN;
  h.times = [{ ...SAVED }];
  // This page is told how many students a section takes, whoever set the number.
  Object.values(h.placements).flat().forEach(row => { row.max_students ??= row.course_max_students; });
  ANSWERS.forEach(([address, answer]) => h.on(address, answer));
  h.jobs = [{ job_id: JOB, status: 'succeeded', last_stage_seen: 'chain', submitted_at: '2026-01-05T09:00:00Z' }];
  h.on(/\/optimise-v2\/$/, { ok: true, job_id: JOB, status: 'queued', seed: 7 });
  const put = (type, id, text) => d.body.append(Object.assign(d.createElement('script'), { type, id, textContent: text }));
  put('application/json', 'twGenDefaultSlots', JSON.stringify({ slot_config: SCENARIO.slot_config || [], lab_slot_config: SCENARIO.lab_slot_config || [] }));
  const config = d.createElement('script');
  config.type = 'application/json';
  config.setAttribute('data-pr8-config', '');
  config.textContent = JSON.stringify({ pollUrl: '/planner-jobs/{job_id}/', cancelUrl: '/planner-jobs/{job_id}/cancel/', resultUrl: '/planner-jobs/{job_id}/result/', offerRebuild: false, pollIntervalMs: 5 });
  d.querySelector('[data-pr8-card]').append(config);
  Object.assign(d.getElementById('twYear'), { value: '1448' });
  Object.assign(d.getElementById('twTerm'), { value: '2' });
  before(h);
  load(page.replace('intervalMs = 2000', 'intervalMs = 5'), 'classic-page.js');
  load(card, 'pr8_async_job_adapter.js');
  Object.assign(h, {
    card: id => d.querySelector(`#twGrid .tw-card[data-placement-id="${id}"]`),
    tab: async name => { await h.click(`#twTab${name}`); },
    pick: async id => { await h.click(h.card(id)); await h.tab('Selection'); },
    key: async (id, key) => { await h.pick(id); h.card(id).dispatchEvent(new w.KeyboardEvent('keydown', { key, code: `Key${key}`, bubbles: true, cancelable: true })); await h.rest(); },
    // The question or window on top is left as with Esc or its Cancel.
    leave: async () => {
      for (const one of d.querySelectorAll('.dlg-backdrop .btn-cancel')) await h.click(one);
      d.querySelectorAll('dialog[open]').forEach(one => { one.dispatchEvent(new w.Event('cancel', { cancelable: true })); if (one.open) one.close(); });
      await until(() => !h.said(), 'the window is closed');
      await h.rest();
    },
    agree: async () => { await h.click('.dlg-backdrop .btn-confirm'); },
    said: () => [...d.querySelectorAll('.dlg-backdrop')].pop() || [...d.querySelectorAll('dialog[open]')].pop(),
  });
  await until(() => d.getElementById('twScenario').options.length > 1, 'the list of timetables');
  if (!address.includes('scenario=')) { await rest(h); return h; }
  if (!h.card(10)) { d.getElementById('twScenario').value = '1'; await w.onScenarioChange('2'); }
  await until(() => h.card(10), 'the board is drawn');
  await rest(h);
  return h;
}

/* The screens of the page. `look(name)` at each. */
async function run(h, mode, result) {
  h.result = result;
  const told = h.notices.length;
  await h.click(`#twOptimiseDropdown [data-mode="${mode}"]`);
  const ask = h.$('.dlg-backdrop .btn-confirm');
  if (ask) await h.click(ask);
  await until(() => h.notices.length > told || (h.said() && !h.said().contains(ask)), 'the run is over');
  await h.rest();
}
const SCREENS = {
  'boards and tabs': async (h, look) => {
    look('opened');
    for (const tab of ['Issues', 'Capacity', 'Demand', 'Selection']) { await h.tab(tab); look(tab); }
    for (const by of ['groups', 'section', 'programme']) { await h.click(`#twGroupBy input[value="${by}"]`); look(`by ${by}`); }
    for (const id of [10, 12, 13, 14, 15, 19, 20]) { await h.pick(id); look(`class ${id}`); }
    for (const board of [...h.d.querySelectorAll('#twBoardTabs [data-board-id]')].map(one => one.dataset.boardId)) { await h.click(`#twBoardTabs [data-board-id="${board}"]`); look(`board ${board}`); }
  },
  'windows of a class': async (h, look) => {
    for (const id of [10, 13, 15]) for (const key of ['M', 'T', 'R']) {
      await h.key(id, key);
      look(`${key} on ${id}`);
      const step = h.$('dialog[open] [data-own-time-step="5"]');
      if (step) { await h.click(step); await new Promise(done => setTimeout(done, 30)); await h.rest(); look(`${key} on ${id}, five minutes later`); }
      const choice = [...h.d.querySelectorAll('dialog[open] input[type="radio"]')].at(-1);
      if (choice) { await h.click(choice); look(`${key} on ${id}, the last choice`); }
      await h.leave();
    }
    await h.click('#twGroupBy input[value="programme"]');
    for (const action of ['capacity', 'group', 'lane']) {
      await h.pick(10);
      await h.click(`[data-tw-action="${action}"]`);
      look(action);
      await h.leave();
    }
    const row = h.$('#twSectionList [role="gridcell"] .tw-place-hint');
    await h.click(row);
    look('place');
    await h.leave();
  },
  'windows of the timetable': async (h, look) => {
    for (const id of ['twGenerate', 'twNewScenario', 'twCopyScenario', 'twSlotEdit', 'twSuggestMoves', 'twPublish', 'twNewBoard', 'twAddCourse']) {
      await h.click(`#${id}`);
      look(id);
      await h.leave();
    }
    await h.click('#twSlotEdit');
    const label = h.$('#twSlotEditor input');
    label.value = '08:30';
    label.dispatchEvent(new h.w.Event('input', { bubbles: true }));
    await h.click('#twSlotSave');
    look('columns, asked again');
    await h.click('#twSlotSave');
    look('columns, saved');
    await h.leave();
    await electives(h, look, '#twMapElectives');
    await h.click('#twBlockMode');
    look('blocked times');
    await h.click('#twGrid td:not(:has(.tw-card)), #twGrid [role="gridcell"]:not(:has(.tw-card))');
    look('a blocked time');
    await h.click('#twBlockDone');
    look('blocked times, done');
  },
  'class times of a new draft': async (h, look) => {
    const type = async (selector, value) => { const input = h.$(selector); input.value = value; input.dispatchEvent(new h.w.Event('input', { bubbles: true })); await h.rest(); };
    await h.click('#twGenerate');
    look('opened');
    await h.click('input[name="twGenEngine"][value="scheduler"]');
    look('the new engine');
    await h.click('input[name="twGenEngine"][value="classic"]');
    await h.click('input[name="twGenTimes"][value="saved-1"]');
    look('saved times');
    await h.click('[data-gen-delete="saved-1"]');
    look('delete?');
    await h.click('#twGenAsk button:last-child');
    await h.click('[data-gen-edit="saved-1"]');
    look('edit');
    await h.click('[data-gen-add="lab_slot_config"]');
    await type('#twGenLectures [data-gen-field="end"]', '09:00');
    await h.click('#twGenTimesSave');
    look('a wrong time');
    await h.click('#twGenTimesBack');
    look('leave?');
    await h.click('#twGenAsk button:last-child');
    await type('#twGenLectures [data-gen-field="end"]', '10:55');
    for (const code of ['NAME_TAKEN', 'NAME_TOO_LONG', 'VALIDATION_NAME', 'TOO_MANY_SAVED', 'FAILED', 'TEMPLATE_CHANGED', 'TEMPLATE_NOT_FOUND', 'NOT_YOURS']) {
      const refused = [/\/slot-templates\/.*(?:create|update)\/$/, () => refusal('Not saved', 409, code)];
      h.answers.unshift(refused);
      await h.click('#twGenTimesSave');
      look(code);
      h.answers.splice(h.answers.indexOf(refused), 1);
    }
    while (h.$('#twGenLectures .gen-remove')) await h.click('#twGenLectures .gen-remove');
    await h.click('#twGenTimesOnce');
    look('no lecture');
    await h.click('[data-gen-add="slot_config"]');
    await h.click('#twGenTimesOnce');
    look('used once');
    for (const [code, details] of [['SLOTS_NEED_CLASSIC', {}], ['VALIDATION_SLOTS', { errors: [{ list: 'slot_config', index: 0, field: 'end', message: 'must be after the start' }] }],
      ['SLOT_FLAGS_DROPPED', { dropped_flags: [{ list: 'lab_slot_config', label: 'Online 1', start: '15:50', end: '17:30', flags: ['online_only'] }, { list: 'slot_config', label: 'Lab 9', start: '09:00', end: '12:00', flags: ['policy_only'] }] }]]) {
      h.on(/\/generate-workspace\/$/, refusal('Not generated', 400, code, details));
      Object.assign(h.$('input[name="twGenProgramme"]'), { value: 'AI', checked: true });
      h.$('#twGenerateForm').dispatchEvent(new h.w.Event('submit', { cancelable: true }));
      await h.rest();
      look(`Generate refused: ${code}`);
    }
    await h.leave();
  },
  'results of a run': async (h, look) => {
    for (const [name, mode, result] of [['rebuilt', 'full', FULL], ['better', 'current', FULL], ['held back', 'current', BLOCKED_RUN], ['the same', 'current', SAME_RUN], ['worse', 'current', WORSE_RUN], ['of an older kind', 'current', OLD_RUN]]) {
      await run(h, mode, result);
      look(name);
      await h.leave();
    }
    for (const job of [{ status: 'failed', error_message: 'the server restarted before the job could start; nothing was changed' }, { status: 'cancelled' }, { status: 'running', last_stage_seen: 'cpsat' }, { status: 'succeeded' }]) {
      h.jobs = [{ job_id: JOB, ...job }, { job_id: JOB, status: 'succeeded' }];
      await run(h, 'current', SAME_RUN);
      look(`a run ${job.status}`);
      await h.leave();
    }
  },
  'refusals': async (h, look) => {
    for (const [name, answer] of [['by the check', refusal('Cannot modify published scenario', 400)], ['busy', refusal('This scenario is being updated by a planner job. Wait for it to finish.', 409, 'SCENARIO_BUSY')], ['by role', refusal('Your roles do not include this.', 403)], ['no answer', NO_ANSWER]]) {
      h.answers.splice(0, h.answers.length, ...h.answers.filter(one => !one.refused));
      const refused = [/\/(?:lock|remove|move|publish|copy|create|optimise-v2|quality|readiness)\/|\/room-candidates\/|\/slot-candidates\//, () => answer];
      refused.refused = true;
      h.answers.unshift(refused);
      await h.w.toggleLock(10);
      look(`${name}: lock`);
      await h.key(10, 'M'); look(`${name}: move`); await h.leave();
      await h.key(10, 'R'); look(`${name}: room`); await h.leave();
      await run(h, 'current', SAME_RUN); look(`${name}: a run`); await h.leave();
      await h.click('#twNewBoard');
      h.$('.dlg-input').value = 'New draft';
      await h.agree(); look(`${name}: a board`); await h.leave();
    }
  },
};
async function walk(language, group, look, sources) {
  const h = await open(language, sources);
  try {
    await SCREENS[group](h, name => { look(h, name); h.notices.length = 0; h.asked.length = 0; h.passed.clear(); });
    await rest(h);
  } finally {
    h.w.close();
  }
  return h;
}
async function inArabic(group, sources, most = 40) {
  const lines = new Set(), screens = [];
  const { errors, sent } = await walk('ar', group, (h, name) => { screens.push(name); [...english(h), ...miscounted(h)].forEach(one => lines.add(`${name}: ${one}`)); }, sources);
  return { faults: [...errors.map(error => String(error?.stack || error)), ...lines].slice(0, most), sent, screens };
}

module.exports = { open, walk, run, inArabic, SCREENS, BLOCKERS, WARNINGS, ACTIONS };
