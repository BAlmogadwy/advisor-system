/* The timetable both pages' student group suites draw (timetable-student-groups.test.cjs,
 * timetable-split-groups.test.cjs): two boards on the owner's own lecture and lab
 * times, a lab, a three-hour English class, a class on the other board, a course not
 * placed and a section in no group, with the server's answers for its groups and lanes. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const root = path.join(__dirname, '../..');
const read = file => fs.readFileSync(path.join(root, file), 'utf8');
const settle = async () => { for (let i = 0; i < 6; i++) await new Promise(resolve => setImmediate(resolve)); };
const wait = async condition => { for (let i = 0; i < 200; i++) { if (condition()) return; await settle(); } assert.fail('UI did not settle'); };
const plain = text => String(text ?? '').replace(/[\u2066-\u2069]/g, '').replace(/\s+/g, ' ').trim();
const W = require(path.join(root, 'static/js/timetable-group-week.js'));
/* A template's own words in one language, without its comments. */
const inLanguage = (template, arabic) => template.replace(/{% comment %}[\s\S]*?{% endcomment %}|{#[\s\S]*?#}/g, '')
  .replace(/{% if LANGUAGE_CODE == 'ar' %}([\s\S]*?){% else %}([\s\S]*?){% endif %}/g, (_all, ar, en) => (arabic ? ar : en));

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

module.exports = { read, settle, wait, plain, inLanguage, W, LECTURES, LABS, scenario, BOARDS, at, PLACEMENTS, course, level, GROUPS, LANES };
