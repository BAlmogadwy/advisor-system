'use strict';
/* The split page's repair panel ("Analyse move"), its questions before Approve,
   Apply and Rollback, and the whole-board plan on the Arabic page (2026-12-28):
   no English sentence or label is left. Codes (an option, a section, a course, a
   room) stay in Latin letters, each set apart; a course's name is as the catalogue
   has it. What the panel sends and stores stays English. And a word fits the number
   before it (3 طلاب, 25 طالباً).
   tests/test_timetable_repair_arabic.py has every text the server can send. */
const assert = require('node:assert/strict');
const { test } = require('node:test');
const { load, run, plan, dialog, runScreens, planScreens } = require('./repair-panel-harness.cjs');
const { miscounted } = require('./split-page-harness.cjs');

const [OPEN, CLOSE] = [0x2066, 0x2069].map(code => String.fromCharCode(code));
const NAMES = new Set(['Programming I']);

/* What is English on a screen: a word that is not set apart, or a phrase that is. */
function english(w, { title = '', sub = '', html = '', buttons = [] }) {
  const left = [];
  const word = text => { if (/[A-Za-z]{2,}/.test(text) && !NAMES.has(text.trim())) left.push(text.trim()); };
  const code = text => { if (/[A-Za-z]{2,}\s+[A-Za-z]{2,}/.test(text) && !NAMES.has(text.trim())) left.push(`as a code: ${text}`); };
  const line = text => text.split(OPEN).forEach((part, i) => {
    const [apart, after] = i ? part.split(CLOSE) : ['', part];
    code(apart);
    word(after);
  });
  [title, sub, ...buttons].forEach(line);
  const holder = w.document.createElement('div');
  holder.innerHTML = html;
  const walker = w.document.createTreeWalker(holder, w.NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    const { data, parentElement } = walker.currentNode;
    if (data.includes(OPEN) || data.includes(CLOSE)) left.push(`a mark instead of <bdi>: ${data.trim()}`);
    (parentElement.closest('bdi') ? code : word)(data);
  }
  for (const name of ['title', 'placeholder', 'aria-label']) holder.querySelectorAll(`[${name}]`).forEach(el => line(el.getAttribute(name)));
  return left;
}

function wrongForms(w, { title = '', sub = '', html = '', buttons = [] }) {
  const holder = w.document.createElement('div');
  holder.innerHTML = html;
  const own = [holder, ...holder.querySelectorAll('*')].flatMap(el => [...el.childNodes].filter(one => one.nodeType === 3).map(one => one.data));
  return miscounted(null, holder, [title, sub, ...buttons, ...own]);
}

test('no English is left in the panel, its questions and the plan', async () => {
  for (const [language, expected] of [['ar', false], ['en', true]]) {
    const page = load(language);
    const screens = {};
    for (const mode of ['conservative', 'simulation']) {
      for (const state of ['', 'approved', 'applied', 'rolled_back']) {
        for (const [name, screen] of Object.entries(await runScreens(page, run({ mode, state })))) screens[`${name}, ${mode} ${state}`] = screen;
      }
    }
    Object.assign(screens, await planScreens(page));
    assert.ok(Object.keys(screens).length > 90, 'the screens were drawn');
    for (const [name, screen] of Object.entries(screens)) {
      const left = english(page.w, screen);
      // The same check finds English on every screen of the English page.
      if (expected) assert.notDeepEqual(left, [], name);
      else assert.deepEqual([...left, ...wrongForms(page.w, screen)], [], name);
    }
  }
});

test('a text without Arabic is shown as it came, set apart; a missing one leaves nothing', () => {
  const { w } = load('ar');
  assert.equal(w.TimetableSaid.repairSaid('Ask Dr. X first'), `${OPEN}Ask Dr. X first${CLOSE}`);
  assert.equal(String(w.TimetableSaid.repairHtml(w.TimetableSaid.repairSaid('<b>x</b>'))), '<bdi class="tws-one">&lt;b&gt;x&lt;/b&gt;</bdi>');
  assert.equal(w.TimetableSaid.repairSaid('راجعته مع القسم'), 'راجعته مع القسم');
  assert.equal(w.TimetableSaid.repairSaid(''), '');
  assert.equal(w.TimetableSaid.repairSaid(undefined), '');
  // A word every object knows ("constructor") is no entry of the table.
  assert.equal(w.TimetableSaid.repairSaid('constructor'), `${OPEN}constructor${CLOSE}`);
});

test('a long code may go on in the next line at its joints; a short one stays whole', () => {
  for (const [language, open, close] of [['en', '', ''], ['ar', '<bdi>', '</bdi>']]) {
    const { w } = load(language);
    const html = code => String(w.TimetableSaid.repairHtml(language === 'ar' ? `${OPEN}${code}${CLOSE}` : code));
    assert.equal(html('AI2::PROGRAM_ELECTIVE_COURSE_II'), `${open}AI2::<wbr>PROGRAM_<wbr>ELECTIVE_<wbr>COURSE_<wbr>II${close}`);
    assert.equal(html('scenario_course_demand'), `${open}scenario_<wbr>course_<wbr>demand${close}`);
    // The style sheet keeps one with this class on one line.
    const whole = open.replace('>', ' class="tws-one">');
    for (const code of ['cand_001', 'CS112 F1', '227FC003', '59a74c404642', 'LIB830 / A', '09:00–10:15']) assert.equal(html(code), `${whole}${code}${close}`);
    // What is typed stays text, also in a long code.
    assert.equal(html('<b>_a_very_long_code</b>'), `${open}&lt;b&gt;_<wbr>a_<wbr>very_<wbr>long_<wbr>code&lt;/b&gt;${close}`);
  }
});

test('what the Arabic panel sends stays English', async () => {
  const { w, S, RP } = load('ar');
  const sent = [];
  w.api = async (url, options) => { sent.push([url, JSON.parse(options.body)]); return null; };
  RP.repair.placementId = 5;
  RP.repair.run = run();
  const approve = async note => {
    const asked = w.approveRepairCandidateFromPanel('cand_001');
    const notes = w.document.getElementById('twsRepairApprovalNotes');
    assert.equal(notes.value, '');
    notes.value = note;
    [...w.document.querySelectorAll('#twsModalFooter button')].find(button => button.textContent === 'اعتماد').click();
    await asked;
    return sent.pop()[1].notes;
  };
  assert.equal(await approve(''), 'Approved from split workspace repair panel');
  assert.equal(await approve('راجعته'), 'راجعته');

  // The commas of an Arabic keyboard part the students and the courses, too.
  const panel = w.document.createElement('div');
  panel.innerHTML = '<textarea id="twsRepairBlockedIds">900001، 900002؛900003, 900004</textarea>';
  w.document.body.append(panel);
  await w.runRepairAnalysisFromPanel();
  const [, analysis] = sent.pop();
  assert.deepEqual(analysis.blocked_student_ids.map(Number), [900001, 900002, 900003, 900004]);
  assert.deepEqual(new Set(analysis.blocked_requests.map(row => `${row.source} ${row.reason}`)), new Set(['split_repair_panel manual_repair_panel']));

  w.openGlobalRepairPlanModal();
  const modal = w.document.getElementById('twsModal');
  modal.querySelector('#twsGlobalRepairCourseKeys').value = 'CS112، AI371, IS201';
  const payload = w.readGlobalRepairPlanPayload(modal);
  assert.deepEqual([...payload.course_keys], ['CS112', 'AI371', 'IS201']);
  assert.match(payload.notes, /^Created from split workspace/);
  assert.equal(S.scenarioId, payload.scenario_id);
});

test('while the plan is built its button waits; a refusal is said in Arabic', async () => {
  const { w, RP } = load('ar');
  let refuse;
  w.api = (url, options, onError) => new Promise(resolve => {
    refuse = message => { onError(message, {}, 404); resolve(null); };
  });
  const build = async message => {
    w.openGlobalRepairPlanModal();
    const modal = w.document.getElementById('twsModal');
    const built = w.createGlobalRepairPlanFromModal(modal);
    const button = [...modal.querySelectorAll('#twsModalFooter button')].find(one => one.textContent === 'بناء الخطة');
    assert.equal(button.disabled, true);
    refuse(message);
    await built;
    assert.equal(RP.globalRepair.busy, false);
    return w.document.getElementById('twsGlobalRepairStatus').textContent;
  };
  const text = await build('Scenario not found');
  assert.match(text, /السبب: السيناريو غير موجود$/);
  assert.deepEqual(english(w, { ...dialog(w), title: text }), []);
  assert.doesNotMatch(await build(''), /السبب/);
  // Approve, apply and rollback of a plan the server refuses
  w.api = async () => null;
  RP.globalRepair.plan = plan('draft');
  w.openGlobalRepairPlanModal();
  await w.approveGlobalRepairPlanFromModal(w.document.getElementById('twsModal'));
  assert.deepEqual(w.notices.flatMap(notice => english(w, { title: notice })), []);
  assert.ok(w.notices.length >= 3);
});
