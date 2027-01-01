/* The timetable the split page's tests look at, and the pretend server that has it:
 * for split-page-harness.cjs (jsdom) and, as a script of the page itself, for
 * tests/test_timetable_split_page_browser.py. It is made up and holds one of each
 * problem the page can show; the server's sentences are as core/services writes them
 * (tests/test_timetable_split_page_arabic.py has all of them). */
const clock = minutes => `${String(Math.floor(minutes / 60)).padStart(2, '0')}:${String(minutes % 60).padStart(2, '0')}`;
const plus = (start, minutes) => clock(Number(start.slice(0, 2)) * 60 + Number(start.slice(3)) + minutes);
const LECTURES = ['09:00', '10:30', '13:00', '14:30', '16:00'].map(start => ({ label: `${start}-${plus(start, 75)}`, start, end: plus(start, 75) }));
const LABS = [...['09:00', '10:45', '13:00', '14:45', '16:30'].map((start, i) => ({ label: `Lab ${i + 1}`, start, end: plus(start, 100) })),
  ...['17:40', '19:30'].map((start, i) => ({ label: `Online ${i + 1}`, start, end: plus(start, 100), online_only: true }))];

const SCENARIO = { id: 1, name: 'AI Draft 3', status: 'draft', academic_year: '1448', term: '2', gender: 'M', programs: ['AI', 'DS', 'AI2', 'DS2'], notes: '',
  slot_config: LECTURES, lab_slot_config: LABS, effective_slot_config: LECTURES, effective_lab_slot_config: LABS, blocked_slots: [{ day: 'THU', start: '16:00' }] };
const BOARDS = [
  { id: 2, label: 'Term 2', nominal_term: 2, board_type: 'standard', program: 'AI,DS,AI2,DS2', placement_count: 12, primary_count: 40, visitor_count: 3, critical: 2, warning: 3 },
  { id: 4, label: 'Term 4', nominal_term: 4, board_type: 'standard', program: 'AI,DS,AI2,DS2', placement_count: 3, primary_count: 25, visitor_count: 0, critical: 1, warning: 0 },
];
const KEYS = { CS112: 'PROGRAMMING_I', CS163: 'DISCRETE_STRUCTURES', MATH105: 'CALCULUS_II', GS104: 'ISLAMIC_VALUES', ENG102: 'ENGLISH_LANGUAGE_SKILLS_II',
  STAT103: 'PRINCIPLES_OF_STATISTICS', AI124: 'AI_PROGRAMMING', CS240: 'COMPUTER_ORGANIZATION', IS201: 'DATABASE_SYSTEMS', AI1: 'PROGRAM_ELECTIVE_COURSE_I' };
const keyOf = code => `${code}::${KEYS[code]}`;
const nameOf = code => KEYS[code].replace(/_/g, ' ');
const at = (id, section, code, label, day, start, minutes, extra = {}) => ({
  id, board_id: 2, term_section_id: section, course_code: code, course_key: keyOf(code), course_name: nameOf(code), section: label, day, start_time: start,
  end_time: plus(start, minutes), room: '172FB012', instructor: 'Dr. One', is_locked: false, is_online: false, needs_room: true, room_state: 'assigned',
  available_capacity: 30, registered_count: 25, max_students: null, max_students_source: 'course', course_max_students: 30, max_students_editable: true,
  meetings: [{ day, start_time: start, end_time: plus(start, minutes), building: '', room: '172FB012', instructor: 'Dr. One' }], ...extra,
});
/* A class the placer found no room for is stored with this mark; one nobody gave a room, with nothing. */
const NO_ROOM = 'UNASSIGNED';
const PLACEMENTS = () => ({
  2: [
    at(10, 110, 'CS112', 'S1', 'SUN', '09:00', 75), at(11, 110, 'CS112', 'S1', 'TUE', '09:00', 75),
    at(12, 112, 'CS163', 'S1', 'SUN', '09:00', 75), at(13, 112, 'CS163', 'S1', 'TUE', '10:30', 75, { room: NO_ROOM, room_state: 'unassigned',
      meetings: [{ day: 'TUE', start_time: '10:30', end_time: '11:45', building: '', room: NO_ROOM, instructor: 'Dr. One' }] }),
    at(14, 114, 'GS104', 'S1', 'WED', '14:45', 100, { room: '', room_state: 'unassigned' }),
    ...['SUN', 'MON', 'WED', 'THU'].map((day, i) => at(15 + i, 115, 'ENG102', 'S1', day, '13:00', 180, { room: '', needs_room: false })),
    at(19, 119, 'STAT103', 'S1', 'THU', '09:00', 75, { is_locked: true, instructor: 'Dr. Two' }),
    at(20, 120, 'AI124', 'S1', 'MON', '17:40', 100, { is_online: true, needs_room: false, room: '' }),
    at(21, 121, 'MATH105', 'S2', 'SUN', '09:00', 100),
  ],
  4: [at(40, 140, 'CS240', 'S1', 'SUN', '09:00', 75, { board_id: 4 }), at(41, 140, 'CS240', 'S1', 'TUE', '13:00', 75, { board_id: 4 }),
    at(42, 142, 'IS201', 'S1', 'MON', '09:00', 100, { board_id: 4, room: 'AIR1' })],
});

const student = (id, extra = {}) => ({ student_id: 900000 + id, program: 'AI2', section: 'M1', primary_term: 4, total_earned_credits: 37, ...extra });
const NINE = [0, 25, 1, 0, 14595, 18, 5, 10405, 60];
/* One of each kind of problem on Term 2; Term 4 has the other half of the last one. */
const CROSS = { placement_a_id: 10, placement_b_id: 40, ids: [10, 40], course_a: 'CS112', section_a: 'CS112-S1', board_a_id: 2, board_a_label: 'Term 2', time_a: 'SUN 09:00-10:15',
  course_b: 'CS240', section_b: 'CS240-S1', board_b_id: 4, board_b_label: 'Term 4', time_b: 'SUN 09:00-10:15', overlap_count: 8, affected_student_count: 8,
  affected_students: Array.from({ length: 8 }, (_, i) => student(i + 1)), time: 'SUN 09:00-10:15 vs SUN 09:00-10:15' };
const CONFLICTS = {
  2: {
    overlaps: [
      { ids: [10, 12], sections: ['CS112-S1', 'CS163-S1'], detail: 'SUN 09:00-10:15 vs SUN 09:00-10:15', severity: 'critical', shared_students: 25, blocked_students: 25 },
      { ids: [10, 21], sections: ['CS112-S1', 'MATH105-S2'], detail: 'SUN 09:00-10:15 vs SUN 09:00-10:40', severity: 'warning', shared_students: 6, blocked_students: 0 },
    ],
    instructor_clashes: [{ ids: [12, 21], instructor: 'Dr. One', sections: ['CS163-S1', 'MATH105-S2'], detail: 'SUN 09:00-10:15 vs SUN 09:00-10:40' }],
    room_clashes: [{ ids: [10, 21], room: '172FB012', sections: ['CS112-S1', 'MATH105-S2'], detail: 'SUN 09:00-10:15 vs SUN 09:00-10:40' }],
    teacher_rule_violations: [{ ids: [19], term_section_id: 119, instructor_id: 5, instructor: 'Dr. Two', section: 'STAT103-S1', day: 'THU', start: '09:00', end: '10:15', detail: 'Dr. Two: THU 09:00-10:15' }],
    cross_board_conflicts: [CROSS], student_impact: { affected_students: 25 }, summary: { critical: 2, warning: 3, info: 0 },
  },
  4: { overlaps: [], instructor_clashes: [], room_clashes: [], cross_board_conflicts: [CROSS], summary: { critical: 0, warning: 0, info: 0 } },
};

const evidence = (kind, tone, title, detail, extra = {}) => ({ kind, tone, title, detail, ...extra });
const quality = (component, label, penalty) => ({ policy: 'timetable-quality-v1', penalty, components: { [component]: penalty }, reasons: [{ component, label, penalty }] });
const outcome = (delta, extra = {}) => ({ actual_clash_delta: delta, unresolved_course_delta: 0, blocked_students_delta: delta, mixed_blockers_delta: 0, worsened_student_count: Math.max(0, delta),
  improved_student_count: Math.max(0, -delta), before: { actual_assigned_clashes: 9, blocked_students: 9, unresolved_courses: 4, mixed_blockers: 1 },
  after: { actual_assigned_clashes: 9 + delta, blocked_students: 9 + delta, unresolved_courses: 4, mixed_blockers: 1 }, ...extra });
const time = (day, start, tone, rows, extra = {}) => ({
  kind: 'lect', day, start, end: plus(start, 75), score: 100, tone, critical_count: 0, warning_count: 0, student_affected_count: 0, impact_score: 0, quality_score: 100,
  timetable_quality: quality('day_balance', 'Uneven day distribution', 84), evidence: rows, ranking_reasons: rows, primary_reason: rows.length ? `${rows[0].title}: ${rows[0].detail}` : '',
  current_student_affected_count: 25, student_improvement: 0, critical_improvement: 0, warning_improvement: 0, impact_improvement: 0, rank: 1, badge: 'Clean', student_outcome: outcome(0), ...extra });
const seated = (high_risk, required, flexible) => ({ assessed: true, layout: 'tiered', high_risk, required, flexible, total: high_risk + required + flexible });
/* The times the server offers a class: clean and better, then one held back by each kind of evidence. */
const TIMES = [
  time('MON', '10:30', 'clean', [evidence('quality', 'note', 'Uneven day distribution', 'Soft quality penalty +84.', { component: 'day_balance', penalty: 84 })],
    { badge: 'Best', student_affected_count: 2, student_improvement: 23, critical_improvement: 1, warning_improvement: 1, impact_improvement: 300,
      student_outcome: outcome(-7, { best: { before: seated(3, 4, 2), after: seated(0, 4, 1) } }) }),
  time('WED', '10:30', 'risky', [evidence('cross_board_students', 'warning', '12 students also need CS240-S1', 'Term 4 at WED 10:30-11:45', { student_count: 12 })],
    { badge: '12 students', warning_count: 1, student_affected_count: 12, student_outcome: outcome(3) }),
  time('TUE', '13:00', 'risky', [evidence('students', 'warning', '6 students also need CS163-S1', 'Same-board overlap at TUE 13:00-14:15', { student_count: 6 })],
    { badge: 'Risky', warning_count: 1, student_affected_count: 6, timetable_quality: quality('weak_slot', 'Uses weaker teaching slots', 920) }),
  time('WED', '09:00', 'avoid', [evidence('instructor', 'critical', 'Instructor clash: Dr. One', 'Term 4: CS240-S1 is at WED 09:00-10:15')], { badge: 'Avoid', critical_count: 1, critical_improvement: -1 }),
  time('THU', '10:30', 'avoid', [evidence('same_course', 'critical', 'Same course section CS112-S2', 'CS112-S2 is at THU 10:30-11:45')], { badge: 'Least bad', critical_count: 1 }),
  time('MON', '14:30', 'risky', [evidence('cross_board_room', 'warning', 'Room occupied on Term 4: 172FB012', 'CS240-S1 already uses this room')], { warning_count: 1 }),
  time('TUE', '14:30', 'risky', [evidence('room', 'warning', 'Room clash: 172FB012', 'CS163-S1 already uses this room')], { warning_count: 1 }),
  time('WED', '16:00', 'avoid', [evidence('student_pressure', 'warning', '4 affected student(s)', 'Students share another course at this time.', { student_count: 4 })], { critical_count: 2, teacher_rule_blocked: true }),
];
// The quick read of the times does not say what they do to the students.
const QUICK_TIMES = TIMES.map(({ student_outcome, ...row }) => row);
/* The other read says it of the times it is asked for: any other one changes nothing for them. */
const judged = asked => asked.map(one => ({ ...(TIMES.find(row => ['kind', 'day', 'start'].every(name => row[name] === one[name])) || time(one.day, one.start, 'risky', [])), ...one }));
const room = (room_code, tone, extra = {}) => ({ room_code, room_type: 'lecture', capacity: 40, section: 'M', available: tone !== 'block', slot_clean: tone === 'clean', tone, score: 10,
  resource_available: true, schedule_clean: tone === 'clean', policy_clean: true, fits_type: true, fits_gender: true, fits_capacity: true, occupied_by: [], reasons: [],
  validation: { critical_count: 0, warning_count: 0, room_clashes: 0 }, ...extra });
const ROOMS = [
  room('172FB012', 'clean'), room('AIR1', 'clean', { section: '' }),
  room('172FAA001', 'warn', { available: false, resource_available: false, slot_clean: false, reasons: ['room occupied at this time'],
    occupied_by: [{ placement_id: 42, board_id: 4, board_label: 'Term 4', section: 'IS201-S1', course_code: 'IS201', day: 'SUN', start: '09:00', end: '10:40' }] }),
  room('172GB3', 'block', { room_type: 'lab', section: 'F', capacity: 12, available: false, fits_type: false, fits_gender: false, fits_capacity: false,
    reasons: ['needs lecture room', 'needs M room', 'capacity 12 < 30'] }),
  room('172FC1', 'warn', { slot_clean: false, schedule_clean: false, policy_clean: false, reasons: ['outside board programme pool', '2 time/instructor issue(s)'], validation: { critical_count: 1, warning_count: 1, room_clashes: 0 } }),
];

const action = (kind, severity, title, detail, cta, extra = {}) => ({ kind, severity, title, detail, cta, score: 100, board_id: 2, board_label: 'Term 2', placement_ids: [], course_code: '', course_key: '', ...extra });
const ACTIONS = [
  action('readiness_blocker', 'block', 'Publish blocker', "Board 'Term 2': 2 critical conflicts", 'Resolve before publishing'),
  action('student_time_clash', 'block', 'Fix time clash on Term 2', 'CS112-S1 / CS163-S1', 'Move one section', { placement_ids: [10, 12] }),
  action('instructor_clash', 'block', 'Free instructor on Term 2', 'Dr. One: CS163-S1 / MATH105-S2', 'Preview candidate slots', { placement_ids: [12, 21] }),
  action('room_clash', 'warn', 'Assign another room on Term 2', '172FB012: CS112-S1 / MATH105-S2', 'Open room mode', { placement_ids: [21] }),
  action('unassigned_room', 'warn', 'Choose room for GS104-S1', 'WED 14:45-16:25', 'Open room mode', { placement_ids: [14], course_code: 'GS104' }),
  action('missing_section', 'block', 'Place 2 more section(s) of CS163', 'Demand 60; planned 3; used 1', 'Full-section wizard required',
    { course_code: 'CS163', course_key: keyOf('CS163'), programme_term: 2, requires_full_section_pattern: true, required_meetings_per_section: 2 }),
  action('missing_section', 'block', 'Place 1 more section(s) of GS104', 'Demand 80; planned 2; used 1', 'Click required section', { course_code: 'GS104', course_key: keyOf('GS104'), programme_term: 2 }),
];
const READINESS = { ready: false, blockers: ["Board 'Term 2': 2 critical conflicts", 'Missing required section: CS163 needs 2 more (planned 3, used 1)', 'English access: ENG102 × CS112: 3 students who need both cannot take both'],
  warnings: ["Board 'Term 2': 3 sections without rooms", "Board 'Term 2': AI124 S1 meets in Online 17:40 (MON 17:40-19:20), a window kept for online courses"] };

const budget = (code, term, planned, used, extra = {}) => ({ course_key: keyOf(code), course_code: code, course_name: nameOf(code), department: code.replace(/\d+/, ''), credit_hours: 3, programme_term: term,
  planned_sections: planned, max_per_section: 30, total_demand: 60, used_sections: used, used_section_labels: Array.from({ length: used }, (_, i) => `S${i + 1}`), remaining_sections: planned - used,
  boards_using: ['Term 2'], required_meetings_per_section: 1, requires_full_section_pattern: false, meeting_pattern: '', meeting_pattern_label: '', meeting_pattern_label_ar: '',
  meeting_pattern_choices: [], meeting_durations: [], programme_meeting_pattern: null, meeting_pattern_drift: null, ...extra });
const SHAPE = { required_meetings_per_section: 2, requires_full_section_pattern: true, meeting_pattern: '2x100', meeting_pattern_label: '2 × 100 min', meeting_pattern_label_ar: '٢ × ١٠٠ دقيقة',
  meeting_durations: [100, 100], meeting_pattern_choices: ['', '2x100'], meeting_pattern_drift: true, programme_meeting_pattern: { status: 'agree', meeting_pattern: 'standard', label: 'Standard (2 × 75 min)', label_ar: 'قياسي (٢ × ٧٥ دقيقة)', programmes: [] } };
const BUDGET = [budget('GS104', 2, 2, 1, { credit_hours: 2 }), budget('CS163', 2, 3, 1, { required_meetings_per_section: 2, requires_full_section_pattern: true }), budget('CS112', 2, 1, 1), budget('STAT103', 2, 1, 1, SHAPE),
  budget('ENG102', 2, 3, 1, { credit_hours: 4, required_meetings_per_section: 4, requires_full_section_pattern: true }), budget('AI1', 9, 1, 0, { credit_hours: 1, total_demand: 0 })];
const TARGETS = [
  { ...time('MON', '10:30', 'clean', []), badge: 'Best' },
  { ...time('WED', '10:30', 'risky', TIMES[1].evidence), warning_count: 1, student_affected_count: 12 },
  { ...time('THU', '10:30', 'avoid', TIMES[4].evidence), critical_count: 1 },
  { ...time('SUN', '10:45', 'clean', []), kind: 'lab', end: '12:25' },
];
const PATTERNS = [
  ['pattern-1', 'clean', 'Best pattern', [['MON', '10:30'], ['WED', '10:30']], evidence('quality', 'note', 'Consecutive-day pattern', 'The complete section uses adjacent teaching days.', { component: 'day_spacing', penalty: 40 })],
  ['pattern-2', 'avoid', 'Least bad pattern', [['TUE', '14:30'], ['THU', '10:30']], evidence('pattern_consistency', 'note', 'Mixed slot pattern', 'The complete section cannot keep the same time index for all meetings.')],
].map(([candidate_id, tone, badge, days, row]) => ({ ...time(days[0][0], days[0][1], tone, [row]), candidate_id, badge, is_pattern: true, requires_full_section_pattern: true, required_meetings: 2,
  meetings: days.map(([day, start]) => ({ kind: 'lect', day, start, end: plus(start, 75), slot_idx: 1 })) }));

const BLOCKED_COURSE = (code, students, reason_counts, extra = {}) => ({ course_key: keyOf(code), course_code: code, course_name: nameOf(code), planned_sections: 2, total_demand: 60, section_count: 2, sections: ['S1', 'S2'],
  placement_ids: [12, 13], unique_student_count: students, issue_student_count: students, unresolved_course_count: students, assigned_clash_student_count: 0, reason_counts,
  sample_students: [student(1, { risk_tier: 'A' }), student(2)], ...extra });
const BLOCKERS = { ok: true, scenario_id: 1, available: true, summary: { blocked_students: 17, blocked_course_requests: 18, actual_assigned_clashes: 3, course_count: 2, issue_students: 17 },
  courses: [BLOCKED_COURSE('CS163', 10, { all_clash: 6, mixed_blockers: 2, full: 1, reserve_only: 1 }, { assigned_clash_student_count: 3 }), BLOCKED_COURSE('AI1', 7, { all_clash: 7 }, { placement_ids: [99] })] };
const EVIDENCE = { ok: true, source: 'scenario_course_requests', affected_student_count: 25, conflicts: [
  { kind: 'students', scope: 'same_board', board_id: 2, board_label: 'Term 2', placement_id: 12, course_code: 'CS163', section: 'S1', time: 'SUN 09:00-10:15', affected_count: 25, students: [student(1), student(2, { total_earned_credits: null })] },
  { kind: 'students', scope: 'cross_board', board_id: 4, board_label: 'Term 4', placement_id: 40, course_code: 'CS240', section: 'S1', time: 'SUN 09:00-10:15', affected_count: 8, students: [student(3)] }] };
/* UNKNOWN: students whose record names no programme. */
const LENS = {
  scenario_id: 1, plans: ['AI', 'AI2', 'DS2', 'UNKNOWN'],
  courses: Object.fromEntries([['CS163', true], ['GS104', false], ['CS112', false]].map(([code, shared_overflow]) => [keyOf(code), { course_key: keyOf(code), course_code: code, plans: { AI: 0, AI2: 20, DS2: 15, UNKNOWN: 1 }, allocation: { AI2: 1, shared: 1 }, shared: shared_overflow, shared_overflow }])),
  sections: Object.fromEntries([[110, 'AI2', 'core', { AI2: 14, DS2: 2 }], [112, 'SHARED', 'shared', { AI2: 9, DS2: 8 }], [114, 'DS2', 'overflow', { DS2: 5, UNKNOWN: 1 }], [115, 'SHARED', 'extra', {}], [119, 'UNKNOWN', 'extra', {}]].map(([id, owner, role, actual_plans]) => [id,
    { term_section_id: id, owner, owner_label: owner === 'SHARED' ? 'Shared' : owner, role, filter_plans: owner === 'SHARED' ? ['AI2', 'DS2'] : [owner], actual_plans,
      actual_total: Object.values(actual_plans).reduce((a, b) => a + b, 0), shared: owner === 'SHARED', shared_contributors: [] }])),
};
const LANES = { 2: { programmes: ['AI2', 'DS2'], students: { AI2: 30, DS2: 20 }, board_scoped: true, health: {}, sections: Object.fromEntries([110, 112, 114, 115, 119, 120, 121, 122].map((id, i) => [id,
  { lane: ['AI2', 'SHARED', 'DS2', 'AI2', 'SHARED', 'DS2', 'AI2', 'AI2'][i], reason: 'share', mark: '', placed: '', group: null, mix: { AI2: 9, DS2: 8 }, total: 17 }])) } };
const GROUPS = { known: true, programmes: ['AI2', 'DS2'], placed: [110, 112, 114, 115, 119, 120, 121, 140, 142], boards: { 2: { elsewhere: PLACEMENTS()[4], levels: [{ program: 'AI2', term: 2, regular: 27, limit_course: 'CS112', limit: 20, counted_with: [['DS2', 2]],
  groups: [[1, 14], [2, 13]].map(([number, students]) => ({ number, students, courses: [['CS112', 110, 'S1'], ['CS163', 112, 'S1'], ['CS240', 140, 'S1'], ['IS201', null, null]].map(([code, section_id, section]) => (
    { key: keyOf(code), code, name: nameOf(code), section_id, section, students })) })) }] } } };
const CAPACITY = { ok: true, totals: { demand: 120, raw_capacity: 90, deficit: 30 }, courses: [
  { course_key: keyOf('CS163'), course_code: 'CS163', course_name: nameOf('CS163'), demand: 60, raw_capacity: 30, placed_sections: 1, deficit: 30 },
  { course_key: keyOf('CS112'), course_code: 'CS112', course_name: nameOf('CS112'), demand: 60, raw_capacity: 60, placed_sections: 2, deficit: 0 }] };
const MOVES = { ok: true, ready_count: 2, skipped_count: 1, moves: [
  { placement_id: 10, board_id: 2, board_label: 'Term 2', label: 'CS112-S1', course_code: 'CS112', section: 'S1', old_day: 'SUN', old_start: '09:00', old_end: '10:15', new_day: 'MON', new_start: '10:30', new_end: '11:45', candidate: TIMES[0] },
  { placement_id: 21, board_id: 2, board_label: 'Term 2', label: 'MATH105-S2', course_code: 'MATH105', section: 'S2', old_day: 'SUN', old_start: '09:00', old_end: '10:40', new_day: 'TUE', new_start: '14:45', new_end: '16:25', candidate: { ...TIMES[0], kind: 'lab', day: 'TUE', start: '14:45', end: '16:25', student_improvement: 0 } }],
  held: [{ placement_id: 12, label: 'CS163-S1', new_day: 'WED', new_start: '13:00', new_end: '14:15', reason: 'english_access', english_access_delta: 27 }], skipped: [] };
const ASSIGNMENTS = { ok: true, total_unassigned: 5, ready_count: 1, remaining: 3, skipped: [{ placement_id: 42, reason: 'no_clean_room', label: 'IS201-S1' }], assignments: [
  { placement_id: 14, board_id: 2, board_label: 'Term 2', label: 'GS104-S1', day: 'WED', start: '14:45', end: '16:25', slot: { day: 'WED', start: '14:45', end: '16:25' }, room: ROOMS[0] }] };

/* What a run answers (a "current" run); the other results in SCREENS change it. */
const RESULT = {
  seed: 7, total_students: 405, unresolved_students: 44, elapsed_seconds: 93, candidates_evaluated: 3, best_candidate_id: 'adaptive_6', local_search_applied: true,
  baseline_score: [2, 30, 3, 0, 15000, 20, 5, 10405, 0], final_score: NINE, tiered_soft_gap_budget: 10, optimisation_policy: 'student_first',
  cross_board_before: 24, cross_board_after: 20, cross_board_affected_students_before: 60, cross_board_affected_students_after: 41,
  quality_score: { penalty: 10740, components: { weak_slot: 2000, day_balance: 416, spare_capacity: 2244, section_balance: 830, room_change: 12, student_day_overload: 5250 },
    instructor_schedule: { working_days: 40, idle_minutes: 1200 } }, baseline_instructor_schedule: { working_days: 42, idle_minutes: 1500 },
  secondary_recovery: { applied: true, soft_unresolved_before: 20, soft_unresolved_after: 18, room_shortages_before: 9, room_shortages_after: 4 },
  section_teachers: { coverage: { assigned: 30, tbd: 4, tbd_d10_floor: 2 } },
  hotspot_details: [{ course_key: keyOf('CS163'), course_code: 'CS163', course_name: nameOf('CS163'), students: 12 }],
  reserve_heavy_sections: [{ section: `${keyOf('AI124')}_S1`, ratio: 1 }], persist_result: { action: 'persisted_secondary_recovery', updated: 120 }, own_times_put_back: 2,
};
const WAYS = ['compact', 'morning', 'balanced', 'load_balanced', 'optimal', 'hybrid', 'adaptive'];
const FULL = { ...RESULT, quality_score: { ...RESULT.quality_score, late_classes: 7 }, all_scores: WAYS.map((way, i) => ({ id: `${way}_${i}`, score: NINE, quality_penalty: 6726 })) };
const BLOCKED_RUN = { ...RESULT, safety_blocked: true, persist_result: { action: 'blocked_safety_regression' }, safety_regression: { regressions: [
  { metric: 'same_board_room', label: 'Same-board room clashes', before: 1, after: 3 },
  { metric: 'instructor_days', label: 'Instructor Dr. One working days', before: 3, after: 5 },
  { metric: 'required_sections', label: 'Required sections dropped', before: 0, after: 4, course_labels: ['CS112 S1', 'CS163 S1', 'GS104 S1', 'IS201 S1'] }] } };
const SAME_RUN = { ...RESULT, baseline_score: NINE, secondary_recovery: null, cross_board_after: 24, cross_board_affected_students_after: 60 };
const WORSE_RUN = { ...RESULT, cross_board_after: 30, cross_board_affected_students_after: 70, optimisation_policy: 'instructor_first' };
const OLD_RUN = { ...RESULT, baseline_score: [1, 50, 9, 2, 15000, 3], final_score: [0, 44, 8, 1, 14000, 2], cross_board_affected_students_before: null, cross_board_affected_students_after: null, quality_score: { penalty: 0, components: {} }, reserve_heavy_sections: [] };

const refusal = (message, httpError = 409, code = 'CONFLICT', details = {}) => ({ httpError, ok: false, error: { code, message, details } });
const NO_ANSWER = { httpError: 500, ok: false };
const placed = (h, id) => Object.values(h.placements).flat().find(row => row.id === Number(id));
/* The exact analysis of a class: it has judged every time the class can move to, and has
   nothing against any. Nobody loses a course there, and nobody gains one. */
const nothingAgainst = (h, _found, { placement_id: id }) => {
  const own = placed(h, id);
  const slots = plus(own.start_time, 75) === own.end_time ? LECTURES : LABS.filter(slot => own.is_online || !slot.online_only);
  const times = ['SUN', 'MON', 'TUE', 'WED', 'THU'].flatMap(day => slots.map(({ start, end }) => ({ day, start_time: start, end_time: end })));
  return { ok: true, run: { id: 1 }, candidates: times.filter(one => one.day !== own.day || one.start_time !== own.start_time).map(one => ({
    candidate_id: `${one.day} ${one.start_time}`, ...one, status: 'feasible', solver_status: 'optimal', metrics: { exact_repair: { enabled: true, existing_lost: 0, blocked_recovered: 0 } } })) };
};
/* The pretend server, first match first; h.on(address, answer) puts one before them. */
/* The electives of a term, as core/services/elective_lists.py has them: AI2 is a later
   version of AI, and the women have no course yet. */
const electives = asked => {
  const programme = asked === 'AI2' ? 'AI2' : 'AI', later = programme === 'AI2';
  const fits = ['AI411', 'AI463', 'AI487'], chosen = [['AI1', 'AI463']];
  return {
    ok: true, programmes: { AI: ['M', 'F'], AI2: ['M'] }, academic_year: '1448', term: 2, programme, base: later ? 'AI' : '',
    slots: [{ code: 'AI1', name: 'PROGRAM ELECTIVE COURSE I', level: 9, credit_hours: 3, fits }, { code: 'AI3', name: 'PROGRAM ELECTIVE COURSE III', level: 10, credit_hours: 2, fits: [] }],
    courses: { AI411: { name: 'EXPERT SYSTEMS', asks: ['CS112'] }, AI463: { name: 'INFORMATION RETRIEVAL', asks: [] },
      AI487: { name: 'SELECTED TOPICS IN NATURAL LANGUAGE PROCESSING AND SPEECH', asks: ['80(HOURS)'] } },
    lists: { M: { version: 'm1', own: later ? [] : chosen, base: later ? chosen : [] }, F: { version: 'f1', own: [], base: [] } },
  };
};
const ANSWERS = [
  [/^\/ops\/tw\/scenarios\/\?/, () => ({ scenarios: [SCENARIO, { ...SCENARIO, id: 9, name: 'Old term', status: 'published' }] })],
  [/^\/ops\/tw\/scenarios\/1\/$/, () => ({ scenario: SCENARIO, active_job: null, own_times_unlocked: 2 })],
  [/^\/ops\/tw\/boards\/\?/, () => ({ boards: BOARDS, scenario_summary: { unique_students: 65, board_student_links_total: 68, placements: 15, cross_board_conflicts: 1, cross_board_affected_students: 8, cross_board_student_conflict_incidences: 8 } })],
  [/^\/ops\/tw\/boards\/(\d+)\/$/, (h, [, id]) => ({ board: BOARDS.find(one => one.id === Number(id)), placements: h.placements[id], slot_config: LECTURES, lab_slot_config: LABS, effective_slot_config: LECTURES, effective_lab_slot_config: LABS, online_course_codes: ['AI124'], blocked_slots: SCENARIO.blocked_slots })],
  [/\/boards\/(\d+)\/conflicts\/$/, (_h, [, id]) => CONFLICTS[id] || {}],
  [/\/boards\/\d+\/capacity\/$/, () => CAPACITY],
  [/\/boards\/(\d+)\/planned-slot-candidates\/\?(.*)$/, (_h, [, id, query]) => {
    const code = new URLSearchParams(query).get('course_code');
    return { ok: true, status: 'ready', board: BOARDS.find(one => one.id === Number(id)), candidates: code === 'CS163' ? PATTERNS : TARGETS };
  }],
  [/\/plan-lens\//, () => ({ plan_lens: LENS, board_lanes: LANES })],
  [/\/student-groups\/$/, () => ({ ok: true, student_groups: GROUPS })],
  [/\/builder-actions\//, () => ({ ok: true, readiness: READINESS, actions: ACTIONS })],
  [/\/student-blockers\/$/, () => BLOCKERS],
  [/\/budget\/$/, () => ({ ok: true, budget: BUDGET })],
  [/\/clean-room-assignments\/apply\/$/, () => ({ ok: true, applied_count: 1, applied: [{ placement_id: 14, board_id: 2, day: 'WED', start: '14:45', end: '16:25', new_room: '172FB012' }] })],
  [/\/clean-room-assignments\//, () => ASSIGNMENTS],
  [/\/safe-time-moves\/apply\/$/, () => ({ ok: true, applied_count: 1, applied: [{ ...MOVES.moves[0], english_access_delta: 5 }], held: MOVES.held, skipped: [] })],
  [/\/safe-time-moves\//, () => MOVES],
  [/\/placements\/\d+\/slot-candidates\//, () => ({ ok: true, current_impact: { student_affected_count: 25 }, candidates: QUICK_TIMES })],
  [/\/placements\/\d+\/student-outcome-candidates\//, (_h, _found, { candidates }) => ({ ok: true, current_impact: { student_affected_count: 25 }, candidates: judged(candidates) })],
  [/\/repair\/analyse\/$/, nothingAgainst],
  [/\/placements\/(\d+)\/room-candidates\//, (h, [, id]) => {
    const row = placed(h, id), target = { day: row.day, start: row.start_time, end: row.end_time, required_capacity: 30, required_type: 'lecture', required_gender: 'M', is_online: row.is_online };
    return { ok: true, target, summary: { is_online: row.is_online }, candidates: row.is_online ? [] : ROOMS };
  }],
  [/\/placements\/\d+\/student-evidence\//, () => EVIDENCE],
  [/\/placements\/(\d+)\/lock\/$/, (h, [, id]) => { const row = placed(h, id); row.is_locked = !row.is_locked; return { ok: true, is_locked: row.is_locked, placement: { ...row } }; }],
  [/\/placements\/(\d+)\/move\/$/, (h, [, id], body) => {
    Object.assign(placed(h, id), { day: body.day, start_time: body.start_time, end_time: body.end_time, room: body.room ?? placed(h, id).room });
    return { ok: true, placement: { ...placed(h, id) }, placements: [{ ...placed(h, id) }], validation: h.validation };
  }],
  [/\/placements\/(\d+)\/remove\/$/, (h, [, id]) => {
    const row = placed(h, id), held = h.placements[row.board_id];
    held.splice(held.indexOf(row), 1);
    return { ok: true, removed_placements: [row], removed_ids: [row.id] };
  }],
  [/\/placements\/create(-planned)?\/$/, (h, _found, body) => {
    const rows = (body.meetings || [body]).map((one, i) => at(300 + i, 300, (body.course_code || 'GS104'), body.section_label || 'S2', one.day, one.start_time, 75, { room: '' }));
    h.placements[body.board_id].push(...rows);
    return { ok: true, placement: rows[0], placements: rows, validation: h.validation };
  }],
  [/\/optimise-v2\/$/, () => ({ ok: true, job_id: 'job-1', seed: 7 })],
  [/\/planner-jobs\/[\w-]+\/result\/$/, h => ({ ok: true, result: h.result })],
  [/\/planner-jobs\/[\w-]+\/$/, h => ({ id: 'job-1', last_stage_seen: '', ...h.jobs[h.jobs.length > 1 ? 'shift' : 'at'](0) })],
  [/^\/ops\/electives\/mapping\/\?.*programme=(\w*)$/, (_h, [, programme]) => electives(programme)],
  [/^\/ops\/electives\/mapping\/set\/$/, () => ({ ok: true, version: 'next' })],
];
/* What a page starts from; h.on(address, answer) puts an answer before the others. */
const started = () => ({ answers: [...ANSWERS], placements: PLACEMENTS(), validation: {}, result: RESULT, jobs: [{ status: 'succeeded' }] });
async function answerTo(h, url, body) {
  const [address, answer] = h.answers.find(([one]) => one.test(url)) || [];
  return address ? answer(h, address.exec(url), body) : { ok: true, candidates: [], instructors: [], items: [] };
}

module.exports = { answerTo, electives, started,
  ACTIONS, at, BLOCKED_RUN, BLOCKERS, BOARDS, BUDGET, CAPACITY, FULL, KEYS, keyOf, LABS, LANES, LECTURES, LENS, MOVES, NO_ANSWER, nothingAgainst, OLD_RUN, outcome, placed, PLACEMENTS, plus, QUICK_TIMES, refusal, RESULT, ROOMS, SAME_RUN, SCENARIO, TIMES, WORSE_RUN };
