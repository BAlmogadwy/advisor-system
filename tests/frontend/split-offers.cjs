'use strict';
/* What the two tests of the split view's suggested moves share (timetable-split-panels.test.cjs
   and timetable-split-unjudged.test.cjs): the page, what the pretend server answers about the
   times of a class, and how an offered move reads on the page. */
const assert = require('node:assert/strict');
const { open } = require('./split-page-harness.cjs');
const { nothingAgainst, outcome } = require('./split-page-server.cjs');

const page = async (t, language) => {
  const h = await open(language);
  t.after(() => { h.w.close(); assert.deepEqual(h.errors, []); });
  return h;
};
const texts = (h, selector) => [...h.d.querySelectorAll(selector)].map(one => one.textContent.replace(/\s+/g, ' ').trim());
// Answers what `h.hold` keeps back.
const giveAll = async (h, asked, answer) => { asked.splice(0).forEach(one => one.give(answer)); await h.rest(); };

const OUTCOMES = /\/placements\/(\d+)\/student-outcome-candidates\/$/, ANALYSE = /\/repair\/analyse\/$/;
const outcomesOf = id => new RegExp(`/placements/${id}/student-outcome-candidates/$`);
const when = one => `${one.day} ${one.start}`;
const NOTHING = { ok: true, candidates: [] };
// As many students as said are better off at these times, and nobody at the others.
const helping = times => (_h, _found, { candidates }) => ({ ok: true, candidates: candidates.map(one => ({ ...one, critical_count: 0, student_outcome: outcome(-(times[when(one)] || 0)) })) });
/* The exact analysis of a class: it judges every time, and has nothing against any but what
   is said here of some. `null`: nothing at all about that time. */
const ANALYSED = nothingAgainst;
const analysis = times => (h, found, body) => {
  const answer = nothingAgainst(h, found, body);
  const rows = answer.candidates.map(row => {
    const said = times[row.candidate_id];
    if (!said) return said === null ? null : row;
    const { exact, ...others } = said;
    return { ...row, metrics: exact ? { exact_repair: { enabled: true, ...exact } } : {}, ...others };
  });
  return { ...answer, candidates: rows.filter(Boolean) };
};
const LOSES = { exact: { existing_lost: 3 } }, NOBODY_GAINS = { exact: { existing_lost: 0, blocked_recovered: 0 } };
const notSolved = solver_status => ({ exact: { solver_status }, status: 'not_solved', solver_status });
const rejected = code => ({ status: 'rejected_before_solver', solver_status: 'not_run_readonly_phase', rejection_reasons: [{ code, message: 'Why' }] });
const BY_A_RULE = rejected('TIME_OR_INSTRUCTOR_CONFLICT'), NO_ROOM = rejected('NO_POLICY_CLEAN_ROOM'), ROOM_TAKEN = rejected('LOCK_RESPECT');

// The queue has one class with two times to offer.
const only10 = h => { h.on(outcomesOf(10), helping({ 'MON 10:30': 9, 'TUE 14:30': 5 })); h.on(outcomesOf(12), NOTHING); h.on(outcomesOf(40), NOTHING); };

const fix = async (h, action = 'Fix time clash on Term 2') => {
  await h.tab('issues');
  await h.click([...h.d.querySelectorAll('.tws-builder-action')].find(one => one.textContent.includes(action)));
};
const analysed = asked => asked.map(one => one.body.placement_id);
const moves = h => h.sent.filter(([url]) => url.endsWith('/move/')).map(([url, body]) => [Number(url.match(/\d+/)[0]), body.day, body.start_time]);
const box = h => [h.$('.tws-guided-resolver')?.classList[1], h.$('.tws-guided-detail')?.textContent];
const BUILDING = ['loading', 'Building a guided fix...'];
const offer = h => [box(h)[0], ...texts(h, '.tws-guided-steps span').slice(0, 2).map(text => text.replace(/^1Select |^2.*?(?=[A-Z][a-z]{2} \d)/, ''))];
const OFFERED = ['ready', 'CS112 S1', 'Mon 10:30–11:45'];

module.exports = { analysed, ANALYSE, ANALYSED, analysis, box, BUILDING, BY_A_RULE, fix, giveAll, helping, LOSES, moves, NO_ROOM, NOBODY_GAINS, NOTHING, notSolved,
  offer, OFFERED, only10, OUTCOMES, outcomesOf, page, ROOM_TAKEN, texts, when };
