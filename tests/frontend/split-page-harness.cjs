/* The whole split page for the two suites that look at every screen of it
 * (timetable-split-boards-arabic, timetable-split-panels-arabic): the template, every
 * script it loads and the page's own start, in one language, against the pretend server
 * of split-page-server.cjs. `BOARD_SCREENS` and `PANEL_SCREENS` open the page's tabs,
 * cards, windows and notices, `english` finds what the Arabic page should not say. */
const vm = require('node:vm');
const { JSDOM } = require('jsdom');
const { read, settle, inLanguage } = require('./student-groups-harness.cjs');
const { loadSharedUtils } = require('./shared-utils-harness.cjs');
const { run, option, LONG_KEY } = require('./repair-panel-harness.cjs');
const { answerTo, electives: listsOf, started, ACTIONS, at, BLOCKED_RUN, BLOCKERS, BOARDS, BUDGET, CAPACITY, FULL, KEYS, keyOf, LABS, LECTURES, MOVES, NO_ANSWER, nothingAgainst, OLD_RUN, outcome, placed,
  PLACEMENTS, plus, refusal, RESULT, ROOMS, SAME_RUN, SCENARIO, TIMES, WORSE_RUN } = require('./split-page-server.cjs');

const SCRIPTS = ['shared-utils', 'icons', 'ux-controls', 'dialog', 'timetable-access', 'timetable-request-failure', 'timetable-meeting-policy', 'timetable-slot-config',
  'timetable-section-teacher', 'timetable-programme-mark', 'timetable-said', 'timetable-hotspots', 'timetable-course-editor', 'timetable-departments', 'timetable-lane-groups', 'timetable-group-week',
  'timetable-split-keys', 'timetable-own-time', 'timetable-electives'];
const PAGE = 'static/js/page-timetable-workspace-split.js';
const TEMPLATE = 'core/templates/core/timetable_workspace_split.html';
const STYLE = 'static/css/timetable-workspace-split.css';

/* Where a text is, besides the text nodes. */
const TEXTS = ['title', 'placeholder', 'aria-label', 'data-slot-assist-title', 'data-drop-hint'];

/* What stays in Latin letters: names a person or the catalogue wrote. */
const NAMES = ['AI Draft 3', 'Old term', 'New draft', 'A copy', 'Dr. One', 'Dr. Two', 'PROGRAMMING I', 'DISCRETE STRUCTURES', 'CALCULUS II', 'ISLAMIC VALUES', 'ENGLISH LANGUAGE SKILLS II',
  'PRINCIPLES OF STATISTICS', 'AI PROGRAMMING', 'COMPUTER ORGANIZATION', 'DATABASE SYSTEMS', 'PROGRAM ELECTIVE COURSE I', 'Expert Systems', 'Information Retrieval',
  'Selected Topics in Natural Language Processing and Speech', 'Program Elective Course III', 'Program Elective Course I']
  // A name in capitals is shown in a reader's letters (courseDisplayName).
  .flatMap(name => [name, loadSharedUtils().courseDisplayName(name)])
  // The longest first: one may be the beginning of another.
  .sort((a, b) => b.length - a.length);

/* The exact repair of CS112 S1's Sunday class: one of each mark a time can have. */
const mended = (n, day, start, exact, extra = {}) => {
  const { metrics } = option('');
  const none = { existing_lost: 0, blocked_recovered: 0, requested_courses_recovered: 0, unresolved_blocked: 0, students_moved: 0 };
  return option(`cand_00${n}`, { day, start_time: start, end_time: plus(start, 75), room: '172FB012', score_rank: n, metrics: { ...metrics, exact_repair: { ...metrics.exact_repair, ...none, ...exact } }, ...extra });
};
const ANALYSIS = { ...run({ target: 10 }), candidates: [
  mended(1, 'MON', '10:30', { blocked_recovered: 7, unresolved_blocked: 2, students_moved: 3 }), mended(2, 'WED', '10:30', { existing_lost: 2 }), mended(3, 'TUE', '13:00', { unresolved_blocked: 4 }),
  mended(4, 'WED', '09:00', { students_moved: 3 }), mended(5, 'THU', '10:30', {}), mended(6, 'MON', '14:30', { requested_courses_recovered: 2 }),
  mended(7, 'TUE', '14:30', {}, { status: 'not_solved', solver_status: 'infeasible' }), mended(8, 'WED', '16:00', { enabled: false }, { status: 'rejected_before_solver', solver_status: 'not_run' })] };

/* The texts among some nodes, each in one piece: a long code has a <wbr> at its joints. */
function textsAmong(nodes) {
  const texts = [''];
  nodes.forEach(one => {
    if (one.nodeType === 3) texts[texts.length - 1] += one.data;
    else if (one.localName !== 'wbr') texts.push('');
  });
  return texts.filter(text => text.trim());
}

/* The page in one language, drawn and at rest. `page` and `template` are its source
   (an older one, to compare). */
/* A workspace page in jsdom, with its scripts loaded: `h`, and `load` for one more script.
   timetable-classic-harness.cjs opens the classic page with it. */
function begin(language, { template, url, globals, scripts }) {
  const arabic = language === 'ar';
  const html = inLanguage(template.replace(/{% include "(core\/partials\/timetable_(?:own_time|electives)\.html)" %}/g, (_all, part) => read(`core/templates/${part}`)), arabic).replace(/{% block (?:title|main_padding|content_width|content_fill|page_h1_attrs) %}[\s\S]*?{% endblock %}/g, '')
    // The name of the page, as base.html has it.
    .replace(/{% block page_heading %}([\s\S]*?){% endblock %}/, '<h1 class="page-header-module">$1</h1>').replace(/<script[\s\S]*?<\/script>/g, '').replace(/{%[\s\S]*?%}/g, '').replace(/{{[\s\S]*?}}/g, '');
  const dom = new JSDOM(html, { runScripts: 'outside-only', url: `http://split.test${url}`, pretendToBeVisual: true });
  const w = dom.window, d = w.document;
  const h = { w, d, arabic, notices: [], told: [], asked: [], passed: new Map(), errors: [], sent: [], agrees: true, busy: 0, held: 0, ...started(),
    on: (address, answer) => h.answers.unshift([address, typeof answer === 'function' ? answer : () => answer]),
    // Keeps back the answers of an address: each question it was asked, to be answered by
    // `give`, with an answer or, as with `on`, what makes one of the question.
    hold: address => {
      const asked = [];
      h.on(address, (_h, found, body) => new Promise(done => {
        h.held += 1;
        asked.push({ found, body, give: answer => { h.held -= 1; done(typeof answer === 'function' ? answer(h, found, body) : answer); } });
      }));
      return asked;
    } };
  w.addEventListener('error', event => h.errors.push(event.error));
  Object.assign(d.documentElement, { lang: language, dir: arabic ? 'rtl' : 'ltr' });
  Object.assign(w, { LANGUAGE_CODE: language, djCsrfToken: 'token', ...globals });
  // `notices` has each line of a notice, `told` its kind and its lines.
  w.notify = Object.fromEntries(['success', 'warning', 'error', 'info'].map(kind => [kind, (text, more) => {
    const lines = [text, ...(more ? [more] : [])].map(String);
    h.notices.push(...lines);
    h.told.push([kind, ...lines]);
  }]));
  // What was on the page between two looks counts too, such as "Loading…".
  const passed = (el, holder, text) => { if (text?.trim() && !['script', 'style'].includes(el.localName)) h.passed.set(`${holder} ${text}`, [el, holder, text]); };
  const added = (nodes, parent) => {
    textsAmong(nodes).forEach(text => passed(parent, 'text', text));
    nodes.forEach(one => {
      if (one.nodeType !== 1) return;
      TEXTS.forEach(name => passed(one, name, one.getAttribute(name)));
      added(one.childNodes, one);
    });
  };
  new w.MutationObserver(records => records.forEach(({ type, target, addedNodes, attributeName }) => {
    if (type === 'attributes') passed(target, attributeName, target.getAttribute(attributeName));
    else added(addedNodes, target);
  })).observe(d.body, { subtree: true, childList: true, attributes: true, attributeFilter: TEXTS });
  w.confirm = text => { h.asked.push(text); return h.agrees; };
  w.matchMedia = () => ({ matches: false, addEventListener() {}, removeEventListener() {} });
  w.HTMLElement.prototype.scrollIntoView = () => {};
  w.HTMLDialogElement.prototype.showModal ??= function showModal() { this.open = true; };
  w.HTMLDialogElement.prototype.close ??= function close() { this.open = false; this.dispatchEvent(new w.Event('close')); };
  w.fetch = async (url, options = {}) => {
    h.busy += 1;
    const body = options.body ? JSON.parse(options.body) : {};
    if (options.body) h.sent.push([url, body]);
    const said = JSON.stringify(await answerTo(h, url, body));
    h.busy -= 1;
    const { httpError } = JSON.parse(said);
    return { ok: !httpError, status: httpError || 200, redirected: false, headers: { get: () => null }, json: async () => JSON.parse(said) };
  };
  // As scripts of one page, so each sees what the ones before it declared. Their waits are
  // shorter here: after a key, before a preview is asked for, and between two looks at a run.
  const load = (source, filename) => new vm.Script(source, { filename }).runInContext(dom.getInternalVMContext());
  for (const name of scripts) load(read(`static/js/${name}.js`).replace('PAUSE = 350', 'PAUSE = 5'), `${name}.js`);
  Object.assign(h, {
    own: name => load(name),
    rest: () => rest(h),
    $: selector => d.querySelector(selector),
    click: async target => {
      const node = typeof target === 'string' ? d.querySelector(target) : target;
      if (!node) throw new Error(`nothing to click: ${target}`);
      node.dispatchEvent(new w.MouseEvent('pointerdown', { bubbles: true }));
      node.dispatchEvent(new w.MouseEvent('click', { bubbles: true, cancelable: true, detail: 1 }));
      await rest(h);
    },
  });
  return { h, load };
}
async function open(language = 'en', { page = read(PAGE), template = read(TEMPLATE) } = {}) {
  const { h, load } = begin(language, { template, url: '/timetable-workspace/split/', scripts: SCRIPTS,
    globals: { INITIAL_SCENARIO: '1', INITIAL_BOARD: '', DEFAULT_YEAR: '1448', DEFAULT_TERM: '2' } });
  const { w, d } = h;
  load(page.replace('PREVIEW_DEBOUNCE_MS = 280', 'PREVIEW_DEBOUNCE_MS = 5').replace('intervalMs = 2000', 'intervalMs = 5'), 'split-page.js');
  Object.assign(h, load('({ S, RP, SB, BP, DRAWER })'), {
    card: id => d.querySelector(`.tws-pane .cell[data-placement-id="${id}"]`),
    tab: async name => { if (!h.RP.open) w.toggleRpanel(true); w.setRpanelTab(name); await rest(h); },
    window: async button => {
      const found = [...d.querySelectorAll('#twsModalFooter button')].find(one => one.classList.contains('primary') === (button === 'primary'));
      await h.click(found);
    },
  });
  await until(() => h.S.panes[1].boardData && h.S.planLens.loaded && h.S.studentGroups.held, 'both boards are drawn');
  await rest(h);
  return h;
}
async function until(condition, what) {
  const end = Date.now() + 20000;
  while (!condition()) {
    if (Date.now() > end) throw new Error(`waited too long: ${what}`);
    await new Promise(resolve => setTimeout(resolve, 2));
  }
}
async function rest(h) {
  await settle();
  // An answer is read, drawn, and may ask for the next: twice without one is at rest,
  // but for those a test keeps back.
  for (let quiet = 0; quiet < 2;) {
    await until(() => h.busy <= h.held, 'the page rests');
    await new Promise(resolve => setTimeout(resolve, 8));
    await settle();
    quiet = h.busy > h.held ? 0 : quiet + 1;
  }
}

/* The exact analysis of a class could not judge any of its times, and why. */
const notJudged = why => (...asked) => {
  const answer = nothingAgainst(...asked);
  return { ...answer, candidates: answer.candidates.map(row => ({ ...row, metrics: {}, ...why })) };
};
/* Every screen: `look(name)` is called with the page as it then stands. */
const RP_TABS = ['issues', 'students', 'capacity', 'selection'];
const field = (h, id, value) => { h.$(`#${id}`).value = value; };
const point = (h, cell) => ['pointerover', 'mouseover', 'mouseenter'].forEach(type => cell.dispatchEvent(new h.w.MouseEvent(type, { bubbles: type !== 'mouseenter' })));
const marked = h => [...h.d.querySelectorAll('.tws-pane .cell[data-slot-assist-key]')];
const close = async h => { h.w.closeModal(); await rest(h); };
const cellOf = (h, day, start) => h.$(`.tws-pane .cell[data-day="${day}"][data-start="${start}"]`);
const pointAtAll = (h, look, what) => { for (const cell of marked(h)) { point(h, cell); look(`${what} ${cell.dataset.day} ${cell.dataset.start}`); } };
/* The window "Elective courses", which both workspace pages have. */
async function electives(h, look, button) {
  const type = async words => { const input = h.$('#electivesBoard input[type="search"]'); input.value = words; input.dispatchEvent(new h.w.Event('input', { bubbles: true })); await rest(h); };
  const choose = async (selector, value) => { const one = h.$(selector); if (value) one.value = value; else one.checked = true; one.dispatchEvent(new h.w.Event('change', { bubbles: true })); await rest(h); };
  const save = async (name, answer) => { h.on(/\/electives\/mapping\/set\/$/, answer); await h.click('#electivesSave'); look(name); };
  const lists = h.answers.length;
  await h.click(button);
  look('the electives');
  await h.click('[data-elective="AI1"] [data-elective-open]');
  look('a course to add');
  await type('zzz');
  look('no such course');
  await type('');
  await h.click('[data-elective-add="AI411"]');
  look('a course added');
  await h.click('[data-elective="AI3"] [data-elective-open]');
  look('no course fits');
  await h.click('#electivesDialog .ux-dialog-foot [data-dialog-close]');
  look('leave?');
  await h.click('#electivesStay');
  for (const [name, answer] of [['refused', refusal('Your roles do not include this.', 403)], ['changed by somebody else', { httpError: 409, ok: false, code: 'LIST_CHANGED', error: 'Somebody else has changed this list meanwhile.' }],
    ['the plan is another one', { httpError: 400, ok: false, code: 'INVALID_MAPPING', error: 'AI1 -> AI411: course not found in catalogue' }], ['not valid', { httpError: 400, ok: false, code: 'DUPLICATE', error: 'duplicate normalized mapping' }], ['no answer', NO_ANSWER]]) await save(`the electives, ${name}`, answer);
  await choose('input[name="electivesSide"][value="F"]');
  look('the electives of the women');
  await h.click('[data-elective-copy]');
  look('copied');
  await choose('#electivesProgramme', 'AI2');
  look('the electives of a later version');
  await choose('input[name="electivesSide"][value="F"]');
  look('to be viewed only');
  await save('the electives, saved', { ok: true, version: 'm2' });
  const misfit = { code: 'AI1', name: 'PROGRAM ELECTIVE COURSE I', level: 9, credit_hours: 3, fits: [] };
  for (const [name, answer] of [['fit no more', { ...listsOf('AI'), slots: [misfit] }], ['of a later version fit no more', { ...listsOf('AI2'), slots: [misfit] }], ['stand for an elective that is gone', { ...listsOf('AI'), slots: [] }],
    ['cannot be read', NO_ANSWER], ['no plan has', { httpError: 400, ok: false, code: 'BAD_PROGRAMME', error: 'programme is required' }]]) {
    h.on(/\/electives\/mapping\/\?/, answer);
    await h.click(button);
    look(`electives that ${name}`);
    await h.click('#electivesDialog [data-dialog-close]');
  }
  h.answers.splice(0, h.answers.length - lists);
}
const BOARD_SCREENS = {
  async boards(h, look) {
    for (const view of ['groups', 'programme', 'section']) { await h.click(`#twsGroupByToggle [data-group-by="${view}"]`); look(`by ${view}`); }
    for (const chip of [...h.d.querySelectorAll('#twsPlanLens button')].map((_b, i) => i)) { await h.click([...h.d.querySelectorAll('#twsPlanLens button')][chip]); look(`plan ${chip}`); }
    field(h, 'twsSearch', 'CS163');
    h.$('#twsSearch').dispatchEvent(new h.w.Event('input'));
    await rest(h);
    look('a search');
    await h.click('#twsBlockMode');
    look('times to block');
    await h.click('#twsBlockMode');
    field(h, 'twsSearch', '');
    h.$('#twsSearch').dispatchEvent(new h.w.Event('input'));
    placed(h, 12).day = 'FRI';
    h.placements[2].push(at(22, 122, 'CS112', 'S2', 'MON', '13:00', 75));
    await h.w.loadAndRenderPane(0);
    for (const view of ['programme', 'section']) {
      await h.click(`#twsGroupByToggle [data-group-by="${view}"]`);
      look(`a class with no cell, by ${view}`);
      const group = h.$('.gsubtab[data-lane-group="1"]');
      if (group) { await h.click(group); look('one group of the lane'); }
    }
    await h.click('#twsGroupByToggle [data-group-by="groups"]');
    const away = h.$('.cell.away');
    point(h, away);
    look('a class of another board, pointed at');
    await h.click(away);
    look('a class of another board');
  },
  async 'a class and its times'(h, look) {
    await h.click(h.card(10));
    look('selected');
    await h.tab('selection');
    pointAtAll(h, look, 'pointed at');
    const cellAt = (day, start) => cellOf(h, day, start);
    for (const [day, start] of [['WED', '09:00'], ['WED', '10:30'], ['MON', '10:30']]) { await h.click(cellAt(day, start)); look(`preview ${day} ${start}`); }
    h.validation = { critical_count: 1, summary: { critical: 1, warning: 0 }, overlaps: [{ ids: [10, 13] }] };
    await h.click(cellAt('MON', '10:30'));
    look('moved');
    await h.click('#twsUndo');
    look('undone');
    await h.click('#twsRedo');
    look('done again');
    await h.click(h.card(10));
    h.on(/\/move\/$/, refusal('Duplicate placement at new position'));
    await h.click(cellAt('MON', '14:30'));
    await h.click(cellAt('MON', '14:30'));
    look('a move refused');
  },
  async 'two classes together'(h, look) {
    // The course's second section, taught beside the first: the two can move as one.
    h.placements[2].push(at(22, 122, 'CS112', 'S2', 'MON', '13:00', 75));
    const draw = () => h.w.loadAndRenderPane(0);
    const dragged = async name => { h.w.beginSlotAssist(0, 10); await rest(h); look(name); };
    const moved = async name => { await h.click(h.card(10)); await h.click(cellOf(h, 'MON', '10:30')); look(`${name}, previewed`); await h.click(cellOf(h, 'MON', '10:30')); look(name); };
    await draw();
    await dragged('dragged');
    pointAtAll(h, look, 'dragged to');
    h.on(/student-outcome-candidates/, { ok: true, candidates: TIMES.map(row => ({ ...row, student_outcome: null })) });
    await dragged('dragged, by its clashes');
    pointAtAll(h, look, 'dragged by its clashes to');
    placed(h, 22).is_locked = true;
    await draw();
    await dragged('dragged, the other one locked');
    pointAtAll(h, look, 'dragged, the other one locked, to');
    placed(h, 22).is_locked = false;
    await draw();
    await moved('both moved');
    await h.click('#twsUndo');
    look('both back');
    await h.click('#twsRedo');
    look('both moved again');
    await h.click('#twsUndo');
    h.on(/\/placements\/22\/move\/$/, refusal('Duplicate placement at new position'));
    await moved('the second refused');
  },
  async 'exact repair'(h, look) {
    const pick = async (day, start) => { await h.click(h.card(10)); await h.click(cellOf(h, day, start)); };
    const answers = { approve: { ...run({ state: 'approved', target: 10 }), candidates: ANALYSIS.candidates }, apply: { ...run({ state: 'applied', target: 10 }), candidates: ANALYSIS.candidates } };
    let analysed;
    h.on(/\/repair\/analyse\/$/, () => new Promise(resolve => { analysed = resolve; }));
    h.card(10).click();
    await until(() => analysed, 'the class is analysed');
    look('its times, being worked out');
    analysed(ANALYSIS);
    await rest(h);
    look('its marks');
    pointAtAll(h, look, 'pointed at');
    h.on(/\/repair\/analyse\/$/, ANALYSIS);
    await pick('MON', '10:30');
    look('asked');
    await h.window('other');
    for (const step of ['approve', 'apply']) {
      h.on(/\/approve\/$/, step === 'approve' ? NO_ANSWER : answers.approve);
      h.on(/\/apply\/$/, step === 'apply' ? NO_ANSWER : answers.apply);
      await pick('MON', '10:30');
      await h.window('primary');
      look(`${step} failed`);
    }
    h.on(/\/apply\/$/, answers.apply);
    await pick('MON', '10:30');
    await h.window('primary');
    look('applied');
    await h.click(h.card(10));
    const times = [...h.S.slotAssist.candidates.values()];
    await h.w.applyDeepRepairCandidateFromSlot(times.find(one => one.deepRepairCandidateId === 'cand_002'), 10);
    look('one that loses a course');
    h.S.slotAssist.deepRepairRun = { ...ANALYSIS, run: {} };
    const asked = h.w.applyDeepRepairCandidateFromSlot(times.find(one => one.deepRepairCandidateId === 'cand_001'), 10);
    await h.window('primary');
    await asked;
    look('no run');
  },
  async 'an English class'(h, look) {
    const ids = h.w.TimetableMeetingPolicy.patterns.map(one => one.pattern_id);
    const rows = [{ reason: '' }, { critical_count: 2, reason: 'Instructor clash: Dr. One' }, { status: 'blocked', detail: 'Same course section CS112-S2' }, { primary_reason: 'Consecutive-day pattern: The complete section uses adjacent teaching days.' }];
    h.on(/\/placements\/15\/slot-candidates\//, { ok: true, section_policy: { current_pattern_id: ids[0] }, candidates: ids.map((pattern_id, i) => ({ pattern_id, ...rows[i % rows.length] })) });
    h.on(/\/switch-pattern\/$/, (_h, _found, { pattern_id }) => ({ ok: true, before_section_policy: { current_pattern_id: ids[0] }, section_policy: { current_pattern_id: pattern_id }, placements: h.placements[2].filter(row => row.term_section_id === 115), validation: {} }));
    const press = async pattern => { const button = h.$(pattern ? `.tw-pattern-choice[data-pattern-id="${pattern}"]` : '.tw-pattern-cancel'); await h.click(button); };
    const asked = h.w.switchEnglishSplitPattern(15);
    await rest(h);
    look('its patterns');
    await press(ids[1]);
    await asked;
    await rest(h);
    look('moved');
    for (const button of ['#twsUndo', '#twsRedo']) { await h.click(button); look(button); }
    h.on(/\/placements\/15\/slot-candidates\//, { ok: true, candidates: [] });
    h.placements[2].find(row => row.id === 15).start_time = '09:05';
    await h.w.loadAndRenderPane(0);
    await h.w.switchEnglishSplitPattern(15);
    look('no pattern of ours');
    h.placements[2].filter(row => row.term_section_id === 115).forEach(row => { row.is_locked = true; });
    await h.w.loadAndRenderPane(0);
    await h.w.switchEnglishSplitPattern(15);
    look('locked');
    h.SB.budget = BUDGET;
    const chosen = h.w.chooseEnglishSplitCreate({ ...h.w.createPayloadFromBudgetRow(BUDGET.find(row => row.course_code === 'ENG102')), programme_term: null });
    await rest(h);
    look('a new one, for either board');
    await press();
    await chosen;
    for (const pane of h.S.panes) pane.boardId = null;
    await h.w.chooseEnglishSplitCreate(h.w.createPayloadFromBudgetRow(BUDGET.find(row => row.course_code === 'ENG102')));
    look('no board to choose');
  },
  async 'a time of its own'(h, look) {
    const side = (items = []) => ({ counts: { critical: items.filter(one => one.severity === 'critical').length, warning: items.filter(one => one.severity === 'warning').length, info: 0 }, items });
    const other = { id: 40, board_id: 4, board_label: 'Term 4', course_code: 'CS240', section: 'S1', day: 'SUN', start: '09:00', end: '10:15' };
    const classes = ['SUN', 'TUE'].map((day, i) => ({ placement_id: 10 + i, day, new_start: '09:05', new_end: '10:20', regular_slot: { start: '09:00', end: '10:15' }, own_section_meeting: false,
      new: side(i ? [] : [{ issue_kind: 'instructorElsewhere', severity: 'critical', teacher: 'Dr. One', other }, { issue_kind: 'crossBoard', severity: 'warning', students: 8, other }]), gone: side(), staying: { critical: 0, warning: 1, info: 0 } }));
    h.on(/\/own-time\/preview\/$/, { ok: true, classes, locked: [], in_break: null, moves: [] });
    h.on(/\/own-time\/$/, () => {
      const before = h.placements[2].slice(0, 2).map(row => ({ ...row }));
      h.placements[2].slice(0, 2).forEach(row => Object.assign(row, { start_time: '09:05', end_time: '10:20', regular_slot: { start: '09:00', end: '10:15', goes_back: true } }));
      const after = h.placements[2].slice(0, 2).map(row => ({ ...row }));
      return { ok: true, placement: after[0], placements: after, before, after, validation: {} };
    });
    h.w.openSplitTimeDialog(10, () => null);
    look('the window');
    field(h, 'ownTimeStart', '09:05');
    h.$('#ownTimeStart').dispatchEvent(new h.w.Event('input', { bubbles: true }));
    await until(() => h.$('#ownTimeClashes ul'), 'its clashes are said');
    await rest(h);
    look('its clashes');
    h.$('#ownTimeForm').dispatchEvent(new h.w.Event('submit', { cancelable: true }));
    await rest(h);
    look('saved');
    await h.click(h.card(10));
    await h.tab('selection');
    look('the class');
    for (const button of ['#twsUndo', '#twsRedo']) { await h.click(button); look(button); }
    for (const id of [15, 19]) { h.w.openSplitTimeDialog(id, () => null); look(`class ${id}`); }
  },
  async 'blocked times'(h, look) {
    const every = { day: LECTURES.concat(LABS).map(({ start }) => ({ day: 'MON', start })), period: ['SUN', 'MON', 'TUE', 'WED', 'THU'].map(day => ({ day, start: '10:30' })) };
    h.on(/\/blocked-slots\/$/, (_h, _found, body) => ({ ok: true, blocked: body.blocked ?? true, occupied: 2, changed: true, blocked_slots: body.blocked === false ? [] : every[body.scope] || [{ day: body.day, start: body.start }] }));
    const toggles = kind => [...h.d.querySelectorAll(`.tws-block-toggle[data-block-toggle="${kind}"]`)];
    await h.click(toggles('cell')[7]);
    look('a cell');
    for (const kind of ['day', 'period']) {
      const which = () => toggles(kind).find(one => one.dataset.day === 'MON' || one.dataset.start === '10:30');
      await h.click(which());
      look(`a ${kind}`);
      await h.click('#twsBlockMode');
      look(`a ${kind}, in block mode`);
      await h.click('#twsBlockMode');
      await h.click(which());
      look(`a ${kind}, open again`);
    }
  },
  async 'cannot be changed'(h, look) {
    const tries = {
      move: () => h.w.movePlacementToSlot({ placementId: 10, targetPaneIdx: 0, sourcePaneIdx: 0, day: 'WED', start: '16:00', end: '17:15' }), pattern: () => h.w.switchEnglishSplitPattern(15),
      time: () => h.w.openSplitTimeDialog(10, () => null), block: () => h.w.toggleBlockMode(), cell: () => h.w.doToggleBlockedSlot('MON', '09:00'), slots: () => h.w.openSlotEditorModal(), lock: () => h.w.doToggleLock(10, 0),
      remove: () => h.w.doRemove(10, 0), optimise: () => h.w.doOptimise('current'), publish: () => h.w.doPublish(), copy: () => h.w.openCopyScenarioModal(), rooms: () => h.w.bulkAssignCleanRooms(), moves: () => h.w.autoFixOneBoard(),
    };
    h.agrees = false;
    for (const [name, answer] of [['published', { scenario: { ...SCENARIO, status: 'published' } }], ['for reading', { scenario: { ...SCENARIO, can_edit: false } }]]) {
      h.on(/^\/ops\/tw\/scenarios\/1\/$/, { ...answer, active_job: null });
      await h.w.onScenarioChange();
      look(name);
      await h.click(h.card(10));
      for (const tab of RP_TABS) { await h.tab(tab); look(`${name}, ${tab}`); }
      h.w.openDrawer(0, 10);
      await rest(h);
      look(`${name}, a class`);
      h.w.toggleSidebar(true);
      await rest(h);
      look(`${name}, the courses`);
      for (const [one, attempt] of Object.entries(tries)) { h.S.selectedPaneIdx = 0; attempt(); await rest(h); look(`${name}, ${one}`); await close(h); h.$('dialog[open]')?.close(); }
    }
  },
  async 'no answer'(h, look) {
    h.on(/\/repair\/analyse\/$/, refusal('Placement not found', 404, 'NOT_FOUND'));
    h.on(/student-outcome-candidates|slot-candidates|room-candidates|student-evidence/, NO_ANSWER);
    await h.click(h.card(10));
    await h.tab('selection');
    await h.click(cellOf(h, 'MON', '10:30'));
    look('a class');
    h.on(/\/builder-actions\/|\/budget\/$|\/capacity\/$|\/conflicts\/$|\/student-groups\/$|\/plan-lens\//, NO_ANSWER);
    h.RP.capacity = {};
    h.w.toggleSidebar(true);
    for (const tab of RP_TABS) { await h.tab(tab); look(tab); }
    h.w.readSplitGroups();
    await h.w.loadPlanLens({ rerender: true });
    await rest(h);
    look('the groups');
    h.on(/\/boards\/2\/$/, NO_ANSWER);
    await h.w.loadAndRenderPane(0);
    await rest(h);
    look('a board');
    const again = async (name, address, answer, ask) => { h.on(address, answer); h.S.scenarioId = null; await ask(); await rest(h); look(name); };
    await again('a timetable', /^\/ops\/tw\/scenarios\/1\/$/, refusal('General Advisor access required', 403, 'ROLE_REQUIRED'), () => h.w.onScenarioChange());
    await again('a timetable that is gone', /^\/ops\/tw\/scenarios\/77\/$/, refusal('Scenario not found', 404, 'NOT_FOUND'), () => h.w.loadScenarios('77'));
    await again('a timetable, the server at fault', /^\/ops\/tw\/scenarios\/77\/$/, NO_ANSWER, () => h.w.loadScenarios('77'));
    await again('no timetable', /^\/ops\/tw\/scenarios\/\?/, { scenarios: [] }, () => { h.$('#twsScenario').value = ''; return h.w.loadScenarios(); });
    await again('the list', /^\/ops\/tw\/scenarios\/\?/, NO_ANSWER, () => h.w.loadScenarios());
  },
  async refusals(h, look) {
    const move = (id, extra = {}) => h.w.movePlacementToSlot({ placementId: id, targetPaneIdx: 0, sourcePaneIdx: 0, day: 'WED', start: '16:00', end: '17:15', ...extra });
    const place = code => h.w.createPlannedPlacementFromCell(0, cellOf(h, 'MON', '10:30'), h.w.createPayloadFromBudgetRow(BUDGET.find(row => row.course_code === code)));
    await move(999);
    look('a class that is gone');
    for (const [name, answer] of [['another timetable has it', refusal("Section is placed by another scenario; edit it from 'Old term'.", 409, 'PLACEMENT_EXTERNALLY_OWNED')], ['not a rule', refusal('Duplicate placement at new position')], ['no answer', NO_ANSWER]]) {
      h.on(/\/move\/$/, answer);
      await move(10);
      look(`a move: ${name}`);
    }
    for (const [name, answer] of [['its name is taken', refusal('GS104 S2 is already placed', 409, 'SECTION_LABEL_IN_USE', { course_code: 'GS104', label: 'S2', next_free: 'S3' })], ['its name is taken, all are', refusal('GS104 S2 is already placed', 409, 'SECTION_LABEL_IN_USE', { label: 'S2' })],
      ['it meets twice now', refusal('GS104 meets 2 × 100 min a week in this scenario; 75 min was refused.', 400, 'FULL_SECTION_PATTERN_REQUIRED', { course_code: 'GS104', expected_durations: [100, 100] })],
      ['it meets another way now', refusal('GS104 meets another way.', 400, 'FULL_SECTION_PATTERN_REQUIRED')]]) {
      h.on(/\/create-planned\/$/, answer);
      await place('GS104');
      await rest(h);
      look(`a new class: ${name}`);
    }
    h.answers = started().answers;
    await place('GS104');
    await rest(h);
    look('a new class');
    h.on(/\/planned-slot-candidates\//, { ok: true, status: 'none', message: 'No candidates generated', candidates: [] });
    h.w.beginCreateSectionAssist(h.w.createPayloadFromBudgetRow(BUDGET[0]));
    await rest(h);
    look('no time for a new class');
    await h.w.applyCreateAssistCandidate({ paneIdx: 0, boardId: 2, day: 'MON', start: '03:00', end: '04:15', kind: 'lect' });
    await h.w.createPlannedPlacementFromCandidate({ paneIdx: 0, boardId: 2 }, {});
    look('no such time');
    const boards = h.S.panes.map(pane => pane.boardId);
    h.S.panes.forEach(pane => { pane.boardId = null; });
    await place('GS104');
    h.S.selectedPaneIdx = null;
    h.RP.fixQueue.items = [];
    await h.w.autoFixOneBoard();
    look('no board');
    await h.w.handleCrossBoardClick({ a: 2, b: 4, ids: [10, 40] });
    await rest(h);
    look('both boards opened');
    h.S.panes.forEach((pane, i) => { pane.boardId = boards[i]; });
    for (const id of [999, 19, 10]) { await h.w.beginCrossBoardStudentFix({ a: 2, b: 4, board_id: 2, placement_id: id, placement_ids: [id] }); await rest(h); await h.tab('selection'); look(`overlap of class ${id}`); }
    h.on(/\/move\/$/, (one, [, id], body) => ({ ok: true, placement: { ...placed(one, id), ...body }, validation: {}, instructor_clash_backstop: { checked: true, count: 1, involving_this_section: [{ sections: [`${keyOf('CS112')}_S1`, `${keyOf('CS240')}_S1`] }] } }));
    await move(10);
    look('a move that gives a teacher two classes');
  },
};
const PANEL_SCREENS = {
  async selection(h, look) {
    await h.click('#twsGroupByToggle [data-group-by="section"]');
    for (const id of [10, 14, 15, 19, 20, 42]) { await h.click(h.card(id)); await h.tab('selection'); look(`class ${id}`); }
    for (const id of [10, 19]) {
      await h.click(h.card(id));
      for (const kind of ['instructor', 'room', 'time', 'section']) await h.click(`.tws-protect-btn[data-protect="${kind}"]`);
      look(`class ${id}, protected`);
      await h.w.movePlacementToSlot({ placementId: id, targetPaneIdx: 0, sourcePaneIdx: 0, day: 'WED', start: '16:00', end: '17:15' });
      look(`class ${id}, protected, dragged`);
    }
    await h.tab('issues');
    await h.click('#twsClearProtections');
    look('protections cleared');
    await h.click(h.card(14));
    await h.tab('selection');
    for (const n of [0, 2]) { await h.click(h.d.querySelectorAll('.tws-room-apply:not([disabled])')[n]); look(`room ${n} given`); await h.tab('selection'); }
    h.on(/\/move\/$/, refusal('This section is also placed by another scenario, which owns its time and room.'));
    await h.click(h.d.querySelectorAll('.tws-room-apply:not([disabled])')[1]);
    look('a room refused');
    h.answers.shift();
    const bare = { ...ROOMS[4], reasons: [], schedule_clean: false, slot_clean: false };
    h.on(/\/room-candidates\//, { summary: {}, target: {}, candidates: [{ ...ROOMS[3], reasons: [] }, { ...bare, validation: { critical_count: 1 } }, { ...bare, validation: { warning_count: 1 } }, { ...bare, validation: {} }] });
    h.RP.builder.roomCache = {};
    await h.tab('selection');
    look('rooms without their reasons');
    h.answers.shift();
    const slot = { day: placed(h, 14).day, start: placed(h, 14).start_time, end: placed(h, 14).end_time };
    const give = async (name, room, options) => { await h.w.applyRoomCandidate(14, room, slot, options); await rest(h); look(`a room: ${name}`); };
    await give('not for a batch', ROOMS[2], { requireScheduleClean: true });
    await give('does not fit', ROOMS[3]);
    await give('given already', { ...ROOMS[0], room_code: placed(h, 14).room });
    h.validation = { summary: { critical: 2, warning: 0 }, critical_count: 2 };
    await give('with a clash', ROOMS[4]);
    h.validation = {};
    for (const [name, answer] of [['none', { candidates: [], target: { required_type: 'lab', required_gender: 'F', required_capacity: 12 }, summary: {} }], ['not needed', { candidates: [], summary: { room_required: false } }]]) {
      h.on(/\/room-candidates\//, answer);
      h.on(/\/student-evidence\//, { ok: true, conflicts: [] });
      h.RP.builder.roomCache = {}; h.RP.builder.studentCache = {};
      await h.tab('selection');
      look(`rooms: ${name}`);
    }
  },
  async issues(h, look) {
    await h.tab('issues');
    look('the list');
    for (const row of h.d.querySelectorAll('.tws-issue')) { row.dispatchEvent(new h.w.MouseEvent('click', { bubbles: true })); }
    await rest(h);
    look('its rows pointed at');
    const count = h.d.querySelectorAll('.tws-builder-action').length;
    for (let i = 0; i < count; i += 1) {
      await h.tab('issues');
      await h.click(h.d.querySelectorAll('.tws-builder-action')[i]);
      look(`next action ${i}`);
      await h.tab('issues');
      look(`next action ${i}, on the list`);
      h.w.clearCreateSectionAssist();
    }
    for (const button of [0, 1]) { await h.tab('issues'); await h.click(h.d.querySelectorAll('.tws-cross-fix')[button]); look(`review move ${button}`); }
    h.on(/\/builder-actions\//, { ok: true, readiness: { ready: true, blockers: [], warnings: [] }, actions: [] });
    h.on(/\/conflicts\/$/, { overlaps: [], instructor_clashes: [], room_clashes: [], cross_board_conflicts: [] });
    for (const i of [0, 1]) await h.w.loadAndRenderPane(i);
    await h.tab('issues');
    look('no problem');
  },
  async 'guided fix'(h, look) {
    const guide = async (name, action, before = () => {}) => { before(); h.w.beginGuidedAction(action); await rest(h); await h.tab('selection'); look(name); };
    const state = async (name, resolver) => { h.RP.builder.resolver = resolver; await h.tab('selection'); look(name); };
    const analyses = h.hold(/\/repair\/analyse\/$/);
    await guide('a time, its class not analysed yet', ACTIONS[1]);
    h.answers.shift();
    analyses.forEach(one => one.give(ANALYSIS));
    for (const n of [0, 1]) { await h.tab('issues'); await h.click(h.d.querySelectorAll('.tws-cross-fix')[n]); look(`a time for an overlap of two boards, ${n}`); }
    await guide('a time', ACTIONS[1]);
    const ready = { ...h.RP.builder.resolver };
    const again = async (name, change = {}, press = true) => {
      Object.assign(h.RP.builder, { activeAction: ACTIONS[1], resolver: { ...ready, ...change, candidate: { ...ready.candidate, ...change.candidate } } });
      h.w.renderRpanel();
      if (press) { await h.w.applyGuidedResolver(); await rest(h); }
      look(name);
    };
    await again('a time, being applied', { applying: true }, false);
    await again('a time and a room that only fits', { room: { ...ROOMS[1], schedule_clean: false, slot_clean: false } }, false);
    await again('a time and no room', { room: null }, false);
    await again('a time, paused', { candidate: { student_outcome: outcome(4) } });
    await again('a time, not proven', { candidate: { student_outcome: null, critical_improvement: 0 } });
    h.RP.fixQueue.exact = {};
    h.on(/\/repair\/analyse\/$/, NO_ANSWER);
    await again('a time, its analysis without an answer');
    h.answers.shift();
    h.on(/\/move\/$/, NO_ANSWER);
    await again('a time, not saved');
    h.answers.shift();
    await guide('a time that could not be judged', ACTIONS[1], () => h.on(/\/repair\/analyse\/$/, notJudged({ solver_status: 'too_large' })));
    await h.click('#twsApplyGuidedFix');
    look('a time that could not be judged, applied');
    h.answers.shift();
    await h.click('#twsUndo');
    await again('a time, applied');
    h.S.selectedPlacementId = 14;
    await guide('a room', ACTIONS[4]);
    await h.click('#twsApplyGuidedFix');
    look('a room, applied');
    h.S.selectedPlacementId = 10;
    h.RP.builder.activeAction = { ...ACTIONS[1], title: '', detail: '' };
    await state('nothing to apply', { status: 'empty', action: ACTIONS[1] });
    await guide('no room', ACTIONS[4], () => { h.on(/\/room-candidates\//, { candidates: [] }); h.RP.builder.roomCache = {}; });
    for (const [name, answer] of [['no time', { candidates: [] }], ['no answer about the times', NO_ANSWER]]) await guide(name, ACTIONS[1], () => { h.on(/student-outcome-candidates/, answer); h.RP.fixQueue.cache = {}; });
    await guide('a class that is not shown', { ...ACTIONS[1], placement_ids: [999] });
    await guide('done by hand', ACTIONS[0]);
    await guide('no section left', { ...ACTIONS[5], course_code: 'CS112', course_key: keyOf('CS112') });
    await guide('no section left of one meeting', { ...ACTIONS[6], course_code: 'CS112', course_key: keyOf('CS112') });
  },
  async 'fix queue'(h, look) {
    await h.tab('issues');
    look('its cards');
    await h.click('.tws-fix-preview');
    look('a move previewed');
    await h.tab('issues');
    const items = [['critical', { student_improvement: 0, current_student_affected_count: 0, student_affected_count: 0 }], ['warning', { student_improvement: 0, current_student_affected_count: 0, student_affected_count: 0, critical_improvement: 0 }],
      ['improve', { student_improvement: -2, current_student_affected_count: 1, student_affected_count: 3, critical_improvement: 0, warning_improvement: 0 }]];
    h.$('#twsFixQueueBody').innerHTML = items.map(([, extra], i) => h.w.fixQueueCardHtml({ placementId: 10, paneIdx: 0, label: 'CS112 S1', placement: PLACEMENTS()[2][0], candidate: { ...h.w.normaliseStudentAwareCandidate(TIMES[0]), ...extra } }, i)).join('');
    look('every kind of card');
    // The move is made only once the exact analysis has answered.
    const ANALYSE = /\/repair\/analyse\/$/, analyses = h.hold(ANALYSE);
    h.RP.fixQueue.exact = {};
    await h.tab('issues');
    await h.click('.tws-fix-apply');
    look('a move being checked');
    h.answers.shift();
    analyses[0].give(NO_ANSWER);
    await rest(h);
    look('a move without an answer');
    for (const why of [{ solver_status: 'unknown' }, { rejection_reasons: [{ code: 'NO_POLICY_CLEAN_ROOM' }] }, { solver_status: 'data_unavailable' }, { solver_status: 'too_large' }]) {
      h.on(ANALYSE, notJudged(why));
      await h.click('.tws-fix-preview');
      look(`a move that could not be judged: ${JSON.stringify(why)}`);
      h.answers.shift();
    }
    await h.click('.tws-fix-apply');
    look('a move that could not be judged, made');
    await h.click('#twsUndo');
    const loses = answer => ({ ...answer, candidates: answer.candidates.map(row => ({ ...row, metrics: { exact_repair: { enabled: true, existing_lost: 2 } } })) });
    for (const [name, extra, answer] of [['worse', { student_outcome: outcome(4) }], ['not proven', { student_outcome: null }], ['its time is blocked', { day: 'THU', start: '16:00', end: '17:15' }],
      ['refused by its analysis', {}, (...asked) => loses(nothingAgainst(...asked))],
      ['another timetable meanwhile', {}, (...asked) => { h.RP.fixQueue.exact = {}; return nothingAgainst(...asked); }], ['made', {}], ['gone', {}]]) {
      h.RP.fixQueue.exact = {};
      h.on(ANALYSE, answer || nothingAgainst);
      h.RP.fixQueue.items = [{ placementId: name === 'gone' ? 999 : 10, paneIdx: 0, label: 'CS112 S1', placement: PLACEMENTS()[2][0], candidate: { ...h.w.normaliseStudentAwareCandidate(TIMES[0]), ...extra } }];
      await h.w.applyFixQueueItem(0);
      await rest(h);
      look(`applied: ${name}`);
      h.answers.shift();
    }
    const worse = [{}, { teacher_rule_blocked: true }, { student_outcome: outcome(0, { unresolved_course_delta: 2 }) }, { student_outcome: outcome(0, { blocked_students_delta: 2 }) }, { student_outcome: outcome(0, { worsened_student_count: 2 }) },
      { student_outcome: null, critical_improvement: -2 }, { student_outcome: null, critical_improvement: 0, student_outcome_tone: 'worsens' }, { student_outcome: null, critical_improvement: 0, evidence: TIMES[3].evidence },
      { student_outcome: null, critical_improvement: 0, critical_count: 1, tone: 'avoid' }, { pair: { critical: 2 } }, { exact_repair: { enabled: true, existing_lost: 2 } }, { exact_repair: { enabled: true, existing_lost: 0, solver_status: 'unknown' } }, { deepRepair: true }];
    h.notices.push(...[null, ...worse.map(extra => ({ ...TIMES[0], ...extra }))].map(one => h.w.candidateRegressionReason(one)).filter(Boolean));
    look('why a move is not made');
    for (const [name, answer] of [['no move to make', { candidates: [] }], ['no answer about the moves', NO_ANSWER], ['no student numbers', { student_outcome_available: false, candidates: [] }]]) {
      h.on(/student-outcome-candidates/, answer);
      h.RP.fixQueue.cache = {};
      await h.tab('issues');
      look(name);
    }
  },
  async 'fix windows'(h, look) {
    await h.tab('issues');
    const pressed = async (id, button) => { const asked = h.w[id](); await rest(h); look(`${id}, asked`); await h.window(button); await asked; await rest(h); look(`${id}, ${button}`); await close(h); };
    await pressed('autoFixOneBoard', 'primary');
    await pressed('bulkAssignCleanRooms', 'primary');
    h.on(/\/safe-time-moves\//, { ok: true, moves: [], held: MOVES.held });
    await h.w.autoFixOneBoard();
    await rest(h);
    look('no safe move');
    await close(h);
    h.on(/\/safe-time-moves\/apply\/$/, { ok: true, applied: [] });
    h.on(/\/safe-time-moves\/\?/, { ...MOVES, moves: [MOVES.moves[0]].map(move => ({ ...move, label: '', course_code: '', candidate: { ...move.candidate, pair: { companion: PLACEMENTS()[2][1], relation: 'before', start: '09:00', end: '10:15', critical: 0 } } })) });
    await pressed('autoFixOneBoard', 'primary');
    h.on(/\/clean-room-assignments\/apply\/$/, { ok: true, applied: [] });
    await pressed('bulkAssignCleanRooms', 'primary');
    h.on(/\/clean-room-assignments\/\?/, { ok: true, assignments: [] });
    await h.w.bulkAssignCleanRooms();
    look('no room ready');
  },
  async students(h, look) {
    await h.tab('students');
    look('the courses');
    for (const i of [0, 1]) { await h.click(h.d.querySelectorAll('.tws-blocker-course')[i]); look(`course ${i}`); }
    for (const [name, answer] of [['many', { ...BLOCKERS, courses: Array.from({ length: 63 }, () => BLOCKERS.courses[1]) }], ['none', { ...BLOCKERS, courses: [] }], ['no data', { ok: true, available: false }],
      ['English class', refusal(h.arabic ? 'تحتاج حسابات الطلاب إلى نمط أسبوعي كامل واحد لكل شعبة إنجليزية، والشعبة ENG102\u00a0S1 ليست كذلك.' : 'Student blockers need every English section on one complete weekly pattern; ENG102\u00a0S1 is not.', 409, 'INCOMPLETE_ENGLISH_PATTERN')],
      ['of a timetable that is gone', refusal('Scenario not found', 404, 'NOT_FOUND')], ['refused', { httpError: 500, ok: false }]]) {
      h.on(/\/student-blockers\/$/, answer);
      h.RP.studentBlockers.data = null;
      await h.tab('students');
      look(name);
    }
  },
  async 'capacity and the bottom panel'(h, look) {
    await h.tab('capacity');
    look('capacity');
    h.w.toggleBpanel(true);
    for (const tab of ['demand', 'resources']) { h.w.setBpanelTab(tab); await rest(h); look(tab); }
    h.RP.capacity = { 2: { ...CAPACITY, courses: Array.from({ length: 33 }, (_, i) => ({ ...CAPACITY.courses[0], course_key: `CS${300 + i}`, course_code: `CS${300 + i}`, course_name: '' })) }, 4: { courses: [], totals: {} } };
    await h.tab('capacity');
    h.w.setBpanelTab('demand');
    await rest(h);
    look('many courses');
    h.RP.capacity = { 2: { courses: [], totals: {} }, 4: { courses: [], totals: {} } };
    await h.tab('capacity');
    h.S.panes[0].boardData.conflicts = {};
    for (const tab of ['demand', 'resources']) { h.w.setBpanelTab(tab); await rest(h); look(`no ${tab}`); }
    h.S.panes.forEach(pane => { pane.boardData = null; });
    for (const tab of ['demand', 'resources']) { h.w.setBpanelTab(tab); await rest(h); look(`no board, ${tab}`); }
    for (const tab of RP_TABS) { await h.tab(tab); look(`no board, ${tab}`); }
    h.S.scenarioId = null;
    for (const tab of RP_TABS) { await h.tab(tab); look(`no timetable, ${tab}`); }
  },
  async drawer(h, look) {
    for (const [pane, id] of [[0, 10], [0, 13], [0, 14], [0, 15], [0, 19], [0, 20], [1, 42]]) { h.w.openDrawer(pane, id); await rest(h); look(`class ${id}`); }
    await h.click('#twsDrawerLock');
    look('locked');
    await h.click('#twsDrawerLock');
    look('open again');
    await h.click('#twsDrawerRemove');
    look('removed');
    await h.click('#twsUndo');
    look('put back');
    // With one teacher per section: a name, to be decided, nobody, and not shown.
    for (const [status, teacher] of Object.entries({ engine: { name: 'Dr. Two' }, tbd: { reason: 'clash' }, no_links: {}, unknown: { reason: 'incomplete_english_pattern' } })) {
      placed(h, 14).teacher = { id: null, name: null, source: null, reason: null, status, ...teacher };
      await h.w.loadAndRenderPane(0);
      h.w.openDrawer(0, 999);
      h.w.openDrawer(0, 14);
      await rest(h);
      look(`its teacher, ${status}`);
    }
    delete placed(h, 14).teacher;
    h.on(/\/lock\/$/, refusal('Cannot modify published scenario'));
    await h.click('#twsDrawerLock');
    look('a lock refused');
    h.on(/\/lock\/$/, { ok: true });
    await h.click('#twsDrawerLock');
    look('a lock that was not confirmed');
    h.on(/\/lock\/$/, { ok: true, is_locked: true });
    h.on(/\/boards\/2\/$/, NO_ANSWER);
    await h.click('#twsDrawerLock');
    look('a lock saved, the board not read');
    await h.w.doToggleLock(999, 0);
    look('a lock of a class that is gone');
  },
  async 'new section'(h, look) {
    h.w.toggleSidebar(true);
    await rest(h);
    look('the courses');
    const place = async code => { await h.click(h.$(`.tws-sec-item[data-code="${code}"]`)); };
    await place('GS104');
    look('its times');
    for (const cell of [...h.d.querySelectorAll('.tws-pane .cell.create-target, .tws-pane .cell[title]')].slice(0, 12)) point(h, cell);
    look('a time pointed at');
    await h.click('.tws-create-target');
    look('placed');
    await h.click('#twsUndo');
    look('undone');
    await h.click('#twsRedo');
    look('done again');
    await place('CS163');
    look('its weekly patterns');
    await h.click('.tws-create-target');
    look('a pattern placed');
    for (const button of ['#twsUndo', '#twsRedo']) { await h.click(button); look(`a pattern, ${button}`); }
    await place('CS163');
    h.validation = { summary: { critical: 1, warning: 0 }, critical_count: 1 };
    await h.click('.tws-create-target');
    look('a pattern placed with a clash');
    let answer;
    h.on(/\/planned-slot-candidates\//, () => new Promise(resolve => { answer = resolve; }));
    h.w.beginCreateSectionAssist(h.w.createPayloadFromBudgetRow(h.SB.budget.find(row => row.course_code === 'GS104')));
    await until(() => answer, 'the times are asked for');
    look('its times, being read');
    answer({ ok: true, candidates: [] });
    await rest(h);
    look('no time ranked');
    h.w.clearCreateSectionAssist({ announce: true });
    look('left');
    h.answers.shift();
    const chosen = h.w.chooseEnglishSplitCreate(h.w.createPayloadFromBudgetRow(h.SB.budget.find(row => row.course_code === 'ENG102')));
    await rest(h);
    look('an English section');
    h.$('dialog[open]').dispatchEvent(new h.w.Event('cancel', { cancelable: true }));
    await chosen;
    h.on(/\/create-planned\/$/, refusal('CS163 needs a complete 2-meeting section pattern.', 400, 'FULL_SECTION_PATTERN_REQUIRED'));
    await place('CS163');
    await h.click('.tws-create-target');
    look('refused');
    h.w.clearCreateSectionAssist();
    field(h, 'twsSectionSearch', 'nothing');
    h.$('#twsSectionSearch').dispatchEvent(new h.w.Event('input'));
    if (h.arabic) field(h, 'twsSectionSearch', '');
    look('no course');
  },
  async 'courses of the plan'(h, look) {
    const refused = refusal('Cannot modify published scenario.'), saved = { ok: true, changed: true, budget: BUDGET, mismatched_sections: [] };
    // The page has a second dialog, "Change time", which stays shut here.
    const answered = async (name, press) => {
      const before = h.sent.length;
      await press();
      await rest(h);
      if (h.sent.length === before) throw new Error(`${name}: nothing was sent`);
      look(name);
    };
    const press = name => answered(name, () => h.click([...h.d.querySelectorAll('dialog[open] button')].find(one => one.type === 'button' && !one.closest('[hidden], .ux-dialog-head'))));
    const add = async (name, answer) => {
      h.on(/\/budget\/$/, (_h, _found, body) => (body.course_key ? answer : { ok: true, budget: BUDGET }));
      const [code] = h.d.querySelectorAll('dialog[open] input');
      code.value = 'STAT103';
      await answered(name, () => h.$('dialog[open] form').dispatchEvent(new h.w.Event('submit', { cancelable: true })));
    };
    h.w.toggleSidebar(true);
    await rest(h);
    for (const [name, answer] of [['refused', refused], ['set', saved]]) {
      h.on(/\/budget\/meeting-pattern\/$/, answer);
      await h.click('[data-summary-apply]');
      look(`the defaults of the programmes, ${name}`);
    }
    h.on(/\/budget\/meeting-pattern\/$/, refused);
    await h.click('[data-summary-key]');
    look('a course of the plan');
    await press('its weekly meetings, refused');
    h.on(/\/budget\/meeting-pattern\/$/, saved);
    await press('its weekly meetings, saved');
    h.$('dialog[open]').close();
    await h.click('#twsAddCourse');
    look('a new course');
    await add('a new course, refused', refusal('Sections must be between 1 and 100.', 400));
    await add('a new course, added', saved);
  },
  async optimiser(h, look) {
    const results = async (name, result, mode) => { h.w.showOptimiseResults(result, mode); look(name); await close(h); };
    const clock = h.w.Date.now, words = new Set(), runs = h.$('#twsOptimiseLbl');
    let later = 0;
    h.w.Date.now = () => clock.call(h.w.Date) + (later += 4000);
    h.jobs = [{ status: 'running' }, { status: 'running' }, { status: 'succeeded' }];
    new h.w.MutationObserver(() => words.add(runs.textContent)).observe(runs, { childList: true, characterData: true, subtree: true });
    await h.w.doOptimise('current');
    await rest(h);
    h.w.Date.now = clock;
    h.notices.push(...words);
    look('a run of the timetable');
    await close(h);
    await results('rebuilt', FULL, 'full');
    await results('not applied', BLOCKED_RUN, 'current');
    await results('no better', SAME_RUN, 'current');
    await results('a tradeoff', WORSE_RUN, 'current');
    await results('a tradeoff in overlaps', { ...WORSE_RUN, cross_board_affected_students_before: null, optimisation_policy: 'student_first' }, 'current');
    await results('no better, overlaps left', { ...SAME_RUN, cross_board_affected_students_before: null }, 'current');
    await results('an older score', OLD_RUN, 'current');
    const refused = 'ValueError: Cannot rebuild a scenario with physical section copies on another scenario; resolve shared section ownership first.\n...\n    raise ValueError(';
    for (const [name, jobs] of [['failed', [{ status: 'running' }, { status: 'running', last_stage_seen: 'greedy' }, { status: 'failed', error_message: 'No placements found — nothing to optimise' }]],
      ['refused by a rule', [{ status: 'failed', error_message: refused }]], ['stopped', [{ status: 'cancelled' }]]]) {
      h.jobs = jobs;
      const texts = new Set(), button = h.$('#twsOptimiseLbl');
      new h.w.MutationObserver(() => texts.add(button.textContent)).observe(button, { childList: true, characterData: true, subtree: true });
      await h.w.doOptimise('full');
      await rest(h);
      h.notices.push(...texts);
      look(name);
    }
    h.notices.push((await h.w.pollPlannerJob('job-1', null, { maxMs: 0 })).error_message);
    look('too long');
    h.on(/\/planner-jobs\/[^/]+\/$/, NO_ANSWER);
    await h.w.doOptimise('current');
    await rest(h);
    look('contact lost');
    h.on(/\/optimise-v2\/$/, refusal('This scenario is being updated by a planner job. Wait for it to finish.'));
    await h.w.doOptimise('current');
    look('refused');
    h.agrees = false;
    await h.click('#twsPublish');
    look('publish, asked');
    h.agrees = true;
    h.on(/\/publish\/$/, refusal('Cannot publish: 3 blockers'));
    await h.click('#twsPublish');
    look('publish, refused');
  },
  async 'windows that save'(h, look) {
    const window = async (id, name) => { await h.click(`#${id}`); look(name); };
    const save = async name => { await h.window('primary'); await rest(h); look(name); };
    const made = { ...SCENARIO, id: 5, name: 'New draft' };
    h.on(/^\/ops\/tw\/scenarios\/5\/$/, { scenario: made, active_job: null });

    await h.click('#twsViewMenu > summary');
    for (const [columns, rows] of [[2, 1], [4, 4]]) {
      h.$(`.tws-layout-cell[data-c="${columns}"][data-r="${rows}"]`).dispatchEvent(new h.w.MouseEvent('mousemove', { bubbles: true }));
      look(`panes ${columns} by ${rows}`);
    }
    await h.click('#twsViewMenu > summary');
    h.w.confirmCloseSplitWorkspace();
    look('leaving');
    await close(h);

    h.on(/\/scenarios\/create\/$/, { ok: true, scenario: made });
    await window('twsNewScenario', 'an empty timetable');
    field(h, 'twsSNYear', '');
    await save('an empty timetable, no year');
    field(h, 'twsSNYear', '1448');
    await save('an empty timetable, made');
    h.on(/\/boards\/create\/$/, { ok: true, board: BOARDS[0] });
    await window('twsNewBoard', 'a board');
    field(h, 'twsBLabel', 'Term 6');
    field(h, 'twsBTerm', '6');
    field(h, 'twsBNotes', 'Morning');
    await save('a board, added');

    const slots = [/\/slots\/update\/$/];
    await window('twsSlots', 'the columns');
    field(h, 'twsSlotLect', '');
    await save('no column');
    field(h, 'twsSlotLect', '09:00-10:15\t09:00\t10:15');
    field(h, 'twsSlotLab', '09:00');
    await save('a column that cannot be read');
    field(h, 'twsSlotLab', '09:00-10:40\t09:00\t10:40');
    h.on(slots[0], refusal('Some time slots are not valid', 400, 'VALIDATION_SLOTS', { errors: [{ list: 'slot_config', index: 0, field: 'end', message: 'must be after the start' }] }));
    await save('a column that is wrong');
    h.on(slots[0], refusal('Cannot modify published scenario', 409, 'PUBLISHED'));
    await save('the columns, refused');
    h.on(slots[0], (_h, _found, body) => (body.confirm ? { ok: true, scenario: made } : refusal('This change would leave 2 meeting(s) off the grid and remove 1 flagged column(s)', 409, 'SLOT_EDIT_NEEDS_CONFIRMATION', {
      hidden: [{ board_label: 'Term 2', course_code: 'CS112', section: 'S1', day: 'SUN', start_time: '09:00', end_time: '10:15', is_locked: true }], hidden_count: 2,
      dropped_flags: [{ list: 'lab_slot_config', label: 'Online 1', start: '17:40', end: '19:20', flags: ['online_only'] }], fingerprint: 'f' })));
    const saving = h.window('primary');
    await until(() => h.$('.dlg-box .btn-confirm'), 'the lost columns are asked about');
    look('the columns, asked');
    h.$('.dlg-box .btn-confirm').click();
    await saving;
    await rest(h);
    look('the columns, saved');

    await electives(h, look, '#twsElectives');

    const copy = { ...SCENARIO, id: 6, name: 'A copy' };
    h.on(/\/copy\/$/, { ok: true, scenario: copy, boards: [{ id: 62 }] });
    await window('twsCopyScenario', 'a copy');
    await save('a copy that was not opened');
    h.$('#twsScenario').value = '1';
    await h.w.onScenarioChange();
    const boards = BOARDS.map(board => ({ ...board, id: board.id + 60, scenario_id: 6 }));
    h.placements[62] = h.placements[2];
    h.placements[64] = h.placements[4];
    h.on(/^\/ops\/tw\/scenarios\/6\/$/, { scenario: copy, active_job: null });
    const read = h.answers.find(([address]) => address.test('/ops/tw/boards/?scenario_id=1'))[1];
    h.on(/\/boards\/\?scenario_id=6/, (...asked) => ({ ...read(...asked), boards }));
    h.on(/\/copy\/$/, { ok: true, scenario: copy, boards });
    await window('twsCopyScenario', 'a copy again');
    await save('a copy, opened');

    const build = { ok: true, build_job_id: 'job-3', boards: BOARDS, scenario: made, student_summary: { classified: 65 } };
    const generate = async (name, answer, engine, result) => {
      h.on(/\/generate-workspace\/$/, answer);
      h.on(/\/planner-jobs\/[^/]+\/result\/$/, { ok: true, result });
      h.jobs = [{ status: 'running', last_stage_seen: 'solve' }, { status: 'succeeded' }];
      await h.click('#twsGenerate');
      field(h, 'twsGenProgram', 'AI');
      field(h, 'twsGenEngine', engine);
      await save(name);
      await close(h);
    };
    await generate('generated', build, 'classic', FULL);
    await generate('generated by the new engine', build, 'scheduler', { seed: 7, instructor_days: 40, instructor_idle_minutes: 300, unroomed: 2, unroomed_floor: 1, sections_on_the_same_hour_percent: 90, expected_clashes: 5,
      warnings: ['student seating could not be confirmed within the time budget', '2 meeting(s) have no legal slot and were not placed; the figures below cover only what was placed'] });
    await generate('generated, not built', { ...build, build_job_id: null }, 'classic');
    await generate('generated, built at once', { ...build, build_job_id: null, build_summary: { placed: 3 } }, 'classic');
  },
  async windows(h, look) {
    for (const [id, name] of [['twsGenerate', 'generate'], ['twsNewScenario', 'empty timetable'], ['twsNewBoard', 'new board'], ['twsSlots', 'time slots'], ['twsCopyScenario', 'copy']]) {
      await h.click(`#${id}`);
      look(name);
      if (id === 'twsGenerate') {
        await h.window('primary');
        look('generate, nothing written');
        field(h, 'twsGenProgram', 'AI');
        h.jobs = [{ status: 'running', last_stage_seen: 'solve' }, { status: 'failed', error_message: 'No candidates generated' }];
        h.on(/\/generate-workspace\/$/, { ok: true, build_job_id: 'job-2', boards: BOARDS, scenario: SCENARIO, student_summary: { classified: 65 } });
        await h.window('primary');
        look('generate, failed');
        h.on(/\/generate-workspace\/$/, refusal('Unknown timetable engine', 400));
        await h.window('primary');
        look('generate, refused');
      }
      if (id === 'twsNewBoard') {
        await h.window('primary');
        look('new board, no name');
        field(h, 'twsBLabel', 'Term 2');
        h.on(/\/boards\/create\/$/, refusal("Board 'Term 2' already exists in this scenario"));
        await h.window('primary');
        look('new board, refused');
      }
      if (id === 'twsCopyScenario') {
        h.on(/\/copy\/$/, refusal('A scenario with this name already exists for this year and term.'));
        await h.window('primary');
        look('copy, refused');
      }
      await close(h);
    }
  },
};

const SCREENS = { ...BOARD_SCREENS, ...PANEL_SCREENS };
/* One group of screens, from the page's start to its end: `look(h, name)` at each. The
   notices and the questions at a look are those since the one before it. */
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

/* Every text of the page as it stands and since the last look: the element (none for a
   notice), what holds the text, and the text. */
function shown(h) {
  const texts = [...[...h.notices, ...h.asked].map(text => [null, 'notice', text]), ...h.passed.values()];
  for (const el of [h.d.body, ...h.d.body.querySelectorAll(':not(script):not(style)')]) {
    textsAmong(el.childNodes).forEach(text => texts.push([el, 'text', text]));
  }
  for (const name of TEXTS) {
    h.d.querySelectorAll(`[${name}]`).forEach(el => texts.push([el, name, el.getAttribute(name)]));
  }
  return texts;
}

/* Codes: courses, departments and programmes; sections, groups, panes and lab periods;
   risk letters; rooms; an option of a run. */
const CODE = new RegExp(`^(?:${[...Object.keys(KEYS), ...Object.values(KEYS), 'AI2E', 'AI371', 'AI411', 'AI463', 'AI487', 'CS3\\d\\d', 'PROGRAM_ELECTIVE_COURSE_II', ...LONG_KEY.split('::'),
  'CS', 'ENG', 'GS', 'MATH', 'STAT', 'AI[23]?', 'DS2?', 'COE', 'S[123]', 'M1?', 'F', 'G\\d', 'P\\d', 'L\\d', '[ABCD]', 'D10', ...ROOMS.map(one => one.room_code), 'cand_00\\d'].join('|')})$`);
/* Keys of the keyboard and the names of the solvers; and in a place of their own the name a
   column was saved under. */
const NAMED = /\((?:Ctrl\+(?:Shift\+)?Z|[SI])\)|\[Tab\]|\bCP-SAT\b|\bLNS\b/g;
const OWN_PLACE = /^(?:Page Up\/Down|Enter|Esc|Delete|Del|Ctrl|Shift|Shift\+L|[LTISZ])$|^ESC$|\b(?:Lab|Online) \d/g;
const LATIN = /[0-9A-Za-z_]*[A-Za-z][0-9A-Za-z_]*/g;
/* In an Arabic line the parts of a time range, a size, a sum, a signed number or a room change
   places unless they are set apart: by marks, by <bdi>, or by the style sheet. Those of a
   room do so only beside Arabic letters. */
// (Opened by U+2066 when it is Latin, by U+2068 when a person wrote it, in either language.)
const [OPEN, CLOSE] = [[0x2066, 0x2068], [0x2069]].map(codes => String.fromCharCode(...codes));
const APART = new RegExp(`[${OPEN}][^${OPEN}${CLOSE}]*${CLOSE}`, 'g');
const leftToRight = style => ['bdi', '[dir="ltr"]', ...[...read(style).replace(/\/\*[\s\S]*?\*\//g, '').matchAll(/([^{}]+)\{[^{}]*direction: ltr[^{}]*\}/g)].map(rule => rule[1].trim())].join(', ');
const LTR = leftToRight(STYLE);
// A name that begins in Arabic runs from right to left: what is loose in it is loose.
const setApart = part => (OPEN.indexOf(part[0]) === 1 && /^[^A-Za-z\u0600-\u06FF]*[\u0600-\u06FF]/.test(part) ? ` ${part.slice(1, -1)} ` : ' ');
const LOOSE = new RegExp(`\\d\\d:\\d\\d\\s*[–-]\\s*\\d\\d:\\d\\d|\\d×\\d|\\d+ ?\\+ ?\\d+|(?<![\\w\\u0600-\\u06FF-])[-+]\\d+|[${OPEN}${CLOSE}]`, 'g');
const ROOM = /\b\d+[A-Za-z][\w-]*/g;
const judged = new Map();
function faultsIn(text, inOrder) {
  const key = `${inOrder} ${text}`;
  if (!judged.has(key)) {
    const beside = /[\u0600-\u06FF]/.test(text), open = text.replace(APART, setApart);
    const loose = [...(beside || !inOrder ? open.match(LOOSE) || [] : []), ...(beside ? open.match(ROOM) || [] : [])];
    const named = NAMES.reduce((left, name) => left.split(name).join(' '), text.replace(NAMED, ' '));
    const words = (named.match(LATIN) || []).filter(word => !CODE.test(word));
    judged.set(key, [...words, ...loose.map(part => `not set apart: ${part}`)]);
  }
  return judged.get(key);
}
/* What is not Arabic on the Arabic page as it stands, one line each. */
function english(h) {
  const lines = [], ltr = h.ltr || LTR;
  for (const [el, holder, text] of shown(h)) {
    // (Of what is gone from the page nobody can tell where it stood.)
    const inOrder = holder === 'text' && (!el.isConnected || Boolean(el.closest(ltr)));
    // (`known`: what one page says in Latin letters on purpose.)
    const said = el?.matches('bdi, kbd, .kbd, textarea') ? text.replace(OWN_PLACE, ' ') : text;
    const faults = faultsIn(h.known ? said.replace(h.known, ' ') : said, inOrder);
    // What is set apart takes its direction from its first letter: an element in there is
    // passed over, marks are not.
    if (h.known && holder === 'text' && el.closest('bdi:not([dir]), [dir="auto"]') && /[\u0600-\u06FF]/.test(text)
      && /^[^A-Za-z\u0600-\u06FF]*[A-Za-z]/.test(text)) lines.push(`laid out from left to right: ${el.outerHTML.slice(0, 200)}`);
    // (What only a screen reader says has no order to lose.)
    const heard = Boolean(h.known && el?.closest('.visually-hidden'));
    if (heard ? faults.some(one => !one.startsWith('not set apart')) : faults.length) lines.push(`${el ? `<${[el.localName + (el.id && `#${el.id}`), ...el.classList].join('.')}> ` : ''}${holder} «${text.replace(/\s+/g, ' ').trim()}»: ${faults.join(', ')}`);
  }
  return lines;
}
/* The form of a word fits the number before it: «3 طلاب», «25 طالباً», «100 طالب», and no number
   before «طالب واحد» and «طالبان»; also where the two are separate pieces, «<b>25</b> طالباً». */
const FORMS = new Map(['طلاب طالباً طالب', 'لقاءات لقاءً لقاء', 'شعب شعبةً شعبة', 'مقررات مقرراً مقرر', 'لوحات لوحةً لوحة', 'تعارضات تعارضاً تعارض', 'تداخلات تداخلاً تداخل',
  'تحذيرات تحذيراً تحذير', 'موانع مانعاً مانع', 'قاعات قاعةً قاعة', 'مقاعد مقعداً مقعد', 'مجموعات مجموعةً مجموعة', 'مسارات مساراً مسار', 'خيارات خياراً خيار', 'طلبات طلباً طلب',
  'نقلات نقلةً نقلة', 'حزم حزمةً حزمة', 'حصص حصةً حصة', 'ساعات ساعةً ساعة', 'دقائق دقيقةً دقيقة'].flatMap(forms => forms.split(' ').map((word, form) => [word, form])));
function miscounted(h, root = h.d.body, texts = shown(h).map(([, , text]) => text)) {
  // (Not the first piece of its line, a number belongs to the word before it; the first cell of a row to none.)
  root.querySelectorAll(':not([role="row"], tr)').forEach(el => {
    const [first, word] = [...el.childNodes].map(one => one.textContent.trim()).filter(Boolean);
    if (word && /^\d[\d,]*$/.test(first)) texts.push(`${first} ${word}`);
  });
  return [...new Set(texts)].flatMap(text => [...text.matchAll(/(?<![\w:.,–×-]|المستوى )(\d[\d,]*)\s+([\u0621-\u0652]+)/g)]).filter(([, number, word]) => {
    const n = Number(number.replaceAll(',', '')), last = n % 100, form = FORMS.get(word);
    if (last > 10) return form === 0 || (form === 2 && !word.endsWith('ة'));
    return last > 2 ? form > 0 : form < 2 || (form === 2 && (n === 1 || n === 2));
  }).map(([said]) => `the wrong form: «${said.replace(/\s+/g, ' ')}»`);
}
/* The Arabic screens of one group: the page's own errors, what is not Arabic and what is
   counted in a wrong form (the first forty of them), and what the page sent. */
async function inArabic(group, sources) {
  const lines = new Set();
  let screens = 0;
  const { errors, sent } = await walk('ar', group, (h, name) => { screens += 1; [...english(h), ...miscounted(h)].forEach(line => lines.add(`${name}: ${line}`)); }, sources);
  if (!screens) lines.add('no screen was drawn');
  return { faults: [...errors.map(error => String(error?.stack || error)), ...lines].slice(0, 40), sent };
}

module.exports = { electives, begin, leftToRight, rest, until, open, walk, shown, english, miscounted, inArabic, BOARD_SCREENS, PANEL_SCREENS, SCREENS };
