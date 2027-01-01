'use strict';
/* Two sections of one course at one time (TIMETABLE_SAME_TIME_TEACHERS): what both
   workspace pages say of it, in English and Arabic. An alarm about two sections says
   which teacher, known or supposed, has both; a section without a teacher says which
   sections the same person has; the publish check says how many more people a course
   needs; and the generator that does not know the rule is not offered. The server's
   side: tests/test_same_time_teachers_pages.py. */
const assert = require('node:assert/strict');
const { test } = require('node:test');
const classic = require('./timetable-classic-harness.cjs');
const split = require('./split-page-harness.cjs');
const { refusal } = require('./split-page-server.cjs');

const LRI = String.fromCharCode(0x2066), PDI = String.fromCharCode(0x2069);
const apart = text => `${LRI}${text}${PDI}`;
const plain = text => text.replace(new RegExp(`[${LRI}${PDI}\u2068]`, 'g'), '').replace(/\s+/g, ' ').trim();

/* Why two sections may not be at one time, as the server sends it. */
const WHY = {
  one_teacher: ['One teacher has both sections', 'مدرّس واحد للشعبتين'],
  supposed_teacher: ['No teacher yet: one is supposed for the two', 'لا مدرّس بعد، والمفترض مدرّس واحد للشعبتين'],
  no_teacher: ['One of them has no teacher yet: it may be the same one', 'إحداهما بلا مدرّس بعد، وقد يكون المدرّس نفسه'],
  teacher_not_known: ['The teacher of one of them is not known', 'مدرّس إحداهما غير معروف'],
};
const LANGUAGES = [['en', 0], ['ar', 1]];
const TIME = 'SUN 09:00-10:15 vs SUN 09:00-10:15';
const pair = same_time => ({ ids: [10, 12], sections: ['CS112-S1', 'CS112-S2'], detail: TIME, severity: 'critical', same_course: true,
  shared_students: null, blocked_students: null, ...(same_time && { same_time }) });
const across = same_time => ({ placement_a_id: 10, placement_b_id: 40, ids: [10, 40], course_a: 'CS163', section_a: 'CS163-S1', board_a_id: 2, board_a_label: 'Term 2',
  time_a: 'SUN 09:00-10:15', course_b: 'CS163', section_b: 'CS163-S2', board_b_id: 4, board_b_label: 'Term 4', time_b: 'SUN 09:00-10:15', overlap_count: 30, affected_student_count: 30,
  affected_students: [{ student_id: 900001, program: 'AI2', section: 'M1', primary_term: 4, total_earned_credits: 37 }], time: TIME, ...(same_time && { same_time }) });
const alarms = (overlaps, cross = []) => ({ overlaps, instructor_clashes: [], room_clashes: [], teacher_rule_violations: [], cross_board_conflicts: cross,
  summary: { critical: overlaps.length, warning: 0, info: 0 } });

/* A page with the first class's teacher and the board's alarms as given. */
async function page(t, kind, language, { teacher, conflicts } = {}) {
  const h = await kind.open(language);
  t.after(() => { h.w.close(); assert.deepEqual(h.errors, []); });
  if (teacher) h.placements[2].filter(row => row.term_section_id === 110).forEach(row => { row.teacher = teacher; });
  if (conflicts) h.on(/\/conflicts\/$/, conflicts);
  await (kind === split ? h.w.loadAndRenderPane(0) : h.w.selectBoard(2));
  await h.rest();
  h.passed.clear();
  return h;
}

for (const [language, at] of LANGUAGES) {
  test(`split says why two sections of a course may not be at one time (${language})`, async t => {
    for (const [why, words] of Object.entries(WHY)) {
      const h = await page(t, split, language, { conflicts: alarms([pair(why)], [across(why)]) });
      await h.tab('issues');
      const rows = [...h.d.querySelectorAll('.tws-issue')].map(row => plain(row.textContent));
      const [here, elsewhere] = ['CS112', 'CS163'].map(code => rows.find(row => row.includes(code)));
      assert.ok(here.includes(words[at]), here);
      // What is wrong is their teacher: no student needs two sections of one course.
      assert.ok(elsewhere.includes(words[at]), elsewhere);
      assert.doesNotMatch(elsewhere, /30|900001/);
      // The card of a class: one line for the alarm on its board, one for the other board's.
      const card = h.w.placementIssueMap({ ...alarms([pair(why)]), cross_board: [across(why)] }, 2);
      const said = [...card.values()].flat().map(one => plain(one.detail));
      assert.equal(said.length, 4, said.join(' / ')); // on classes 10 and 12, and on 10 and 40
      assert.ok(said.every(text => text.includes(words[at])), said.join(' / '));
      if (at) assert.deepEqual(split.english(h), []);
    }
  });

  test(`the classic page says why two sections of a course may not be at one time (${language})`, async t => {
    for (const [why, words] of Object.entries(WHY)) {
      const h = await page(t, classic, language, { conflicts: alarms([pair(why)]) });
      await h.tab('Issues');
      const [row] = h.w.computeBoardIssues().rows.filter(one => one.kind === 'time');
      assert.ok(row.detail.endsWith(` · ${words[at]}`), row.detail);
      assert.ok(plain(h.d.body.textContent).includes(words[at]));
      if (at) assert.deepEqual(split.english(h), []);
    }
  });

  test(`the Move dialog says why two sections of a course may not be at one time (${language})`, async t => {
    const h = await page(t, classic, language);
    const line = (same_time, [board_id, board_label]) => {
      const box = h.d.createElement('p');
      box.innerHTML = h.w.moveDetailHtml({ issue_kind: 'time', severity: 'critical', source: 'same_course', ...(same_time && { same_time }),
        other: { course_code: 'CS163', section: 'S4 / S1', board_id, board_label, day: 'TUE', start: '09:00', end: '10:15' } }, 2);
      return plain(box.textContent);
    };
    const here = [2, 'Term 2'], there = [4, 'Term 4'];
    for (const [why, words] of Object.entries(WHY)) assert.equal(line(why, here), `${line(null, here)} · ${words[at]}`);
    // Two others that the move leaves with one teacher can stand on another board: it is named.
    assert.doesNotMatch(line('supposed_teacher', here), /\(/);
    assert.match(line('supposed_teacher', there), at ? /\(.*4.*\)/ : /\(Term 4\)/);
  });

  test(`a section without a teacher says which sections the same person has (${language})`, async t => {
    const said = names => (at ? `يُحدَّد المدرس لاحقاً، وهو نفسه مدرّس ${names}` : `Teacher to be decided, the same as ${names}`);
    for (const [status, reason, others] of [['tbd', 'd10', ['S2']], ['no_links', null, ['S2']], ['tbd', null, ['S2', 'S1']]]) {
      const teacher = { id: null, name: null, status, source: null, reason, with: others };
      const words = said(others.map(apart).join(at ? '، ' : ', '));
      const one = await page(t, split, language, { teacher });
      one.w.openDrawer(0, 10);
      await one.rest();
      assert.equal(one.$('#twsDrawerInstrChips .tws-instr-tbd').textContent, words);
      one.S.selectedPlacementId = 10;
      one.w.openSelectionInspector();
      await one.rest();
      assert.ok(one.$('#twsSelInstructor').textContent.includes(words));
      const two = await page(t, classic, language, { teacher });
      await two.pick(10);
      assert.ok(two.d.body.textContent.includes(words));
      if (at) assert.deepEqual([split.english(one), split.english(two)], [[], []]);
    }
  });

  test(`the reason same_time reads as a sentence, and without the rule nothing is added (${language})`, async t => {
    const teacher = { id: null, name: null, status: 'tbd', source: null, reason: 'same_time' };
    const h = await page(t, split, language, { teacher, conflicts: alarms([pair()], [across()]) });
    h.w.openDrawer(0, 10);
    await h.rest();
    assert.equal(h.$('#twsDrawerInstrChips .tws-instr-tbd').textContent, at ? 'يُحدَّد المدرس لاحقاً' : 'Teacher to be decided');
    assert.equal(h.$('#twsDrawerInstrChips .tws-instr-hint').textContent, at
      ? 'لو أُسند لها مدرّس، لبقيت شعبتان من المقرر بلا مدرّس في وقت واحد.'
      : 'With a teacher here, two other sections of the course without one would be at the same time.');
    await h.tab('issues');
    const text = plain(h.$('#twsRpanelBody').textContent);
    for (const words of Object.values(WHY)) assert.ok(!text.includes(words[at]));
    assert.match(text, /30/);
  });

  test(`the publish check says how many more people a course needs (${language})`, async t => {
    const h = await page(t, classic, language);
    for (const [count, words] of [
      [1, ['CS163: 1 more teacher needed than one for each two sections without a teacher.', 'CS163، مدرّسون مطلوبون أكثر من مدرّس لكل شعبتين بلا مدرّس: 1.']],
      [2, ['CS163: 2 more teachers needed than one for each two sections without a teacher.', 'CS163، مدرّسون مطلوبون أكثر من مدرّس لكل شعبتين بلا مدرّس: 2.']],
    ]) {
      const item = { code: 'too_few_teachers', count, board_id: null, board_label: null, params: { course_code: 'CS163', course_key: 'CS163::DISCRETE_STRUCTURES' } };
      assert.equal(plain(h.w.readinessItemText({ ...item, message: 'the server' })), words[at]);
    }
    // Split shows the server's own sentence, in the page's words.
    const own = await page(t, split, language);
    const sentence = 'CS163: 2 more teacher(s) needed than one for each two sections without a teacher';
    assert.equal(plain(own.own('serverSaid')(sentence)), at ? 'CS163، مدرّسون مطلوبون أكثر من مدرّس لكل شعبتين بلا مدرّس: 2' : 'CS163: 2 more teachers needed than one for each two sections without a teacher');
  });

  test(`the generator that does not know the rule is not offered, and its refusal is said (${language})`, async t => {
    const REFUSED = 'The new scheduler engine does not know which sections of a course may be at the same time: use the current generator.';
    const h = await page(t, split, language);
    const offered = async () => {
      await h.click('#twsGenerate');
      const engines = [...h.d.querySelectorAll('#twsGenEngine option')].map(one => one.value);
      h.d.querySelectorAll('dialog[open]').forEach(one => one.close());
      return engines;
    };
    assert.deepEqual(await offered(), ['classic', 'scheduler']);
    h.w.TWS_CLASSIC_ONLY = true;
    assert.deepEqual(await offered(), ['classic']);

    const own = await page(t, classic, language);
    await own.click('#twGenerate');
    own.$('input[name="twGenEngine"]').closest('.gen-method').remove(); // as the template leaves it out
    own.on(/\/generate-workspace\/$/, refusal(REFUSED, 400, 'SAME_TIME_NEEDS_CLASSIC'));
    Object.assign(own.$('input[name="twGenProgramme"]'), { value: 'AI', checked: true });
    own.$('#twGenerateForm').dispatchEvent(new own.w.Event('submit', { cancelable: true }));
    await own.rest();
    assert.equal(own.sent.find(([url]) => /generate-workspace/.test(url))[1].engine, 'classic');
    const words = at ? 'لا يعرف المحرك الجديد أي شعب المقرر يجوز أن تكون في وقت واحد: استخدم المولّد الحالي.' : REFUSED;
    assert.ok([plain(own.d.body.textContent), ...own.notices.map(plain)].some(text => text.includes(words)));
  });
}
