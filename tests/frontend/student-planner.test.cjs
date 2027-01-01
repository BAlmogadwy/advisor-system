/*
 * static/js/page-student-planner.js on the page its real view renders, with drafts the real
 * endpoints gave, in English and Arabic: run through tests/test_student_planner_frontend.py.
 * The page script and plan-week.js run unmodified. Only the answers to a save are played by a
 * small server here (it moves codes between the lists of a real reply), and time is moved by
 * hand, so nothing waits and nothing depends on how fast the machine is.
 *
 * Two parts have tests of their own at the end, each run on its own page and replies: the "send
 * to my advisor" box, named "send: …", with the replies the send endpoint gave, and the free
 * seats, named "seats: …", with replies from a day on which the college's page counts. Above
 * them no seat is known.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const vm = require('node:vm');
const { JSDOM, VirtualConsole } = require('jsdom');

assert.ok(process.env.STP_HTML, 'Run through pytest tests/test_student_planner_frontend.py');
const HTML = fs.readFileSync(process.env.STP_HTML, 'utf8');
const REPLIES = JSON.parse(fs.readFileSync(process.env.STP_REPLIES, 'utf8'));
const AR = process.env.STP_LANGUAGE === 'ar';
const say = (en, ar) => (AR ? ar : en);
// A checkout on Windows writes CRLF; what is looked for in the source below is written with LF.
const read = (name) => fs.readFileSync(path.join(__dirname, '../../static/js', name), 'utf8').replace(/\r\n/g, '\n');
const SHARED = read('shared-utils.js');
const ICONS = read('icons.js');
const WEEK = read('plan-week.js');
const PAGE = read('page-student-planner.js');
const START = '/student/planner/';

const copy = (value) => JSON.parse(JSON.stringify(value));
const settle = async () => { for (let i = 0; i < 12; i += 1) await new Promise((resolve) => setImmediate(resolve)); };
const clean = (text) => String(text).replace(/\s+/g, ' ').trim();

/* A server that stores what the page saves, as core/services/planner_drafts.py does. */
function saved(now, body) {
  const next = copy(now);
  const plan = next.workspace.plan;
  const pin = (code) => body.fixed_sections[code] || null;
  next.draft.version += 1;
  next.draft.requested = body.course_codes.map((code) => ({ course_code: code, course_name: '', fixed_section_id: pin(code) }));
  Object.assign(next.draft, { has_current_generation: false, is_stale: false, outdated: false, needs_confirmation: false });
  plan.added = body.course_codes.map((code) => ({ course_code: code, fixed_section_id: pin(code) }));
  plan.refused = [];
  for (const row of plan.held) {
    const code = row.course_code;
    row.choice = body.dropped_courses.includes(code) ? 'drop' : pin(code) ? 'pin' : body.open_courses.includes(code) ? 'any' : 'keep';
    row.fixed_section_id = pin(code);
  }
  next.alternatives = [];
  next.unplaced = [];
  return next;
}

/* Open the page. `answers` may script a reply for a step: (request) => {status, body, wait} or a promise. */
async function open(t, { first = REPLIES.start, built = REPLIES.built, answers = {}, clipboard = true, expose = false, html = HTML, kept = {} } = {}) {
  const errors = [];
  let navigations = 0;
  const virtualConsole = new VirtualConsole();
  // jsdom goes nowhere: leaving for another page is counted.
  virtualConsole.on('jsdomError', (error) => { if (/navigation to another Document/.test(error.message)) navigations += 1; else errors.push(error); });
  const dom = new JSDOM(html, { url: 'http://student.test/student/planner/x/', runScripts: 'outside-only', virtualConsole });
  const { window } = dom;
  const { document } = window;
  t.after(() => { window.close(); assert.deepEqual(errors.map((error) => error.message), []); });
  const DRAFT = document.getElementById('stpRoot').dataset.draft;
  for (const [name, value] of Object.entries(kept)) window.sessionStorage.setItem(name, value);

  const timers = new Map();
  let nextTimer = 0;
  window.setTimeout = (callback, wait) => { nextTimer += 1; timers.set(nextTimer, { callback, wait }); return nextTimer; };
  window.clearTimeout = (id) => { timers.delete(id); };
  window.Element.prototype.scrollIntoView = function scrolled() { page.scrolled = this.dataset.key || this.id; };
  const toasts = [];
  window.notify = Object.fromEntries(['success', 'info', 'error'].map((kind) => [kind, (text) => toasts.push([kind, text])]));
  const copied = [];
  Object.defineProperty(window.navigator, 'clipboard', { configurable: true, value: clipboard ? { writeText: async (text) => { copied.push(text); } } : undefined });
  // jsdom has the <dialog> element but not what opens and closes it.
  let modals = 0;
  window.HTMLDialogElement.prototype.showModal = function showModal() { assert.equal(this.open, false); modals += 1; this.setAttribute('open', ''); };
  window.HTMLDialogElement.prototype.close = function close() {
    if (!this.open) return;
    this.removeAttribute('open');
    this.dispatchEvent(new window.Event('close'));
  };

  const page = {
    window, document, timers, toasts, copied, requests: [], now: copy(first), scrolled: '', answers,
    navigations: () => navigations,
    modals: () => modals,
    sends: () => page.requests.filter((request) => request.step === 'send'),
    $: (id) => document.getElementById(id),
    // The steps stand in the bar of the page.
    key: (key) => [...document.querySelectorAll('[data-key]')].find((node) => node.dataset.key === key) || null,
    text: (node) => (node ? clean(node.textContent) : null),
    codes: (id) => [...document.querySelectorAll(`#${id} [data-code]`)].map((node) => node.dataset.code),
    row: (id, code) => document.querySelector(`#${id} [data-code="${code}"]`),
    /* A line that is made of several. */
    parts: (id) => [...document.getElementById(id).children].map((node) => clean(node.textContent)),
    focused: () => document.activeElement.dataset.key || document.activeElement.id,
    edits: () => page.requests.filter((request) => request.step === 'edit'),
    /* The choices each save carried, without the version of the plan they were made on. */
    saves: () => page.edits().map((request) => { const { version, ...choices } = request.body; return choices; }),
    async press(key) {
      // The buttons that choose a section come with the third answer.
      if (key.startsWith('section:') && !page.key(key)) await page.press('mode:each');
      const node = page.key(key); assert.ok(node, `no ${key} on the page`); node.focus(); node.click(); await settle();
    },
    async type(key) {
      document.activeElement.dispatchEvent(new window.KeyboardEvent('keydown', { key, bubbles: true, cancelable: true }));
      await settle();
    },
    /* Let the pause before the next save, or the next retry, be over. */
    async wait() {
      assert.equal(timers.size, 1, `${timers.size} timers are waiting`);
      const [[id, { callback, wait }]] = [...timers];
      timers.delete(id);
      callback();
      await settle();
      return wait;
    },
  };

  window.fetch = async (url, init = {}) => {
    const step = { [DRAFT]: 'read', [`${DRAFT}edit/`]: 'edit', [`${DRAFT}generate/`]: 'build', [`${DRAFT}send/`]: 'send' }[url];
    if (!step) { const error = new Error(`Unexpected request: ${url}`); errors.push(error); throw error; }
    const request = { step, body: init.body ? JSON.parse(init.body) : null, keepalive: Boolean(init.keepalive), headers: init.headers || {} };
    page.requests.push(request);
    let reply = answers[step] ? await answers[step](request) : null;
    if (reply === 'lost') throw new TypeError('Failed to fetch');
    if (!reply && step === 'edit' && request.body.version !== undefined && request.body.version !== page.now.draft.version) {
      reply = { status: 409, body: {} };
    }
    if (!reply) {
      assert.notEqual(step, 'send', 'a test says what a send is answered with');
      if (step === 'edit') page.now = saved(page.now, request.body);
      if (step === 'build') page.now = copy(built);
      reply = { status: 200, body: page.now };
    }
    return {
      ok: reply.status < 400, status: reply.status, redirected: Boolean(reply.redirected),
      headers: { get: (name) => (name === 'Retry-After' ? reply.wait || null : null) },
      json: async () => { if (reply.body === undefined) throw new SyntaxError('no body'); return copy(reply.body); },
    };
  };

  const context = dom.getInternalVMContext();
  vm.runInContext(SHARED, context, { filename: 'shared-utils.js' });
  vm.runInContext(ICONS, context, { filename: 'icons.js' });
  vm.runInContext(WEEK, context, { filename: 'plan-week.js' });
  const source = expose ? PAGE.replace("  load();\n})();", '  window.words = { N, T, plain, say };\n  load();\n})();') : PAGE;
  assert.ok(!expose || source !== PAGE);
  vm.runInContext(source, context, { filename: 'page-student-planner.js' });
  await settle();
  return page;
}

/* A reply the test decides the moment of. */
function held() {
  let release;
  const promise = new Promise((resolve) => { release = resolve; });
  return { promise, release };
}

async function build(page, ...keys) {
  for (const key of keys) await page.press(key);
  await page.press('show');
}

// ── opening ──────────────────────────────────────────────────────────────

test('the page opens with the held courses, asks for nothing and saves nothing', async (t) => {
  const page = await open(t);
  assert.deepEqual(page.codes('stpPlan'), ['SP201', 'SP202', 'SP203']);
  assert.deepEqual(page.codes('stpAvailable'), ['SP211', 'SP212']);
  assert.equal(page.$('stpShow').disabled, true);
  assert.equal(page.$('stpReset').hidden, true);
  assert.equal(page.text(page.$('stpStatus')), '', 'nothing left to say to a screen reader');
  assert.deepEqual(page.requests.map((request) => request.step), ['read']);
  assert.equal(page.timers.size, 0);
  assert.equal(page.$('stpRoot').dataset.state, 'ready');
});

test('a plan for the next term says "next term": "this term" and "now" are the running one', async (t) => {
  const later = HTML.replace('id="stpRoot"', 'id="stpRoot" data-later="true"');
  assert.notEqual(later, HTML);
  const page = await open(t, { html: later, first: REPLIES.empty, expose: true });
  const every = (value) => (typeof value === 'function' ? [1, 2, 3, 11].map((n) => value(n))
    : value && typeof value === 'object' ? Object.values(value).flatMap(every) : [String(value)]);
  const { N, T } = page.window.words;
  const wrong = every([N, T]).filter((sentence) => (AR ? /هذا الفصل|المسجّل الآن/ : /this term|this one|registered now$/i).test(sentence));
  // The terms to go are counted after the running one.
  assert.deepEqual(wrong, [say('To graduation, after this term: {n}', 'المتبقي للتخرّج بعد هذا الفصل: {n}')]);
  assert.equal(T.registeredNow, say('Registered for next term', 'المسجّل للفصل القادم'));
  const holding = await open(t, { html: later });
  assert.deepEqual(holding.parts('stpLine'), [say('8 registered for next term', '8 مسجّلة للفصل القادم')]);
  assert.equal(holding.text(holding.$('stpFacts')), say('To graduation, after this term: 5 terms', 'المتبقي للتخرّج بعد هذا الفصل: 5 فصول'));
});

test('two short facts say where the student is', async (t) => {
  const where = async (change = () => {}) => {
    const first = copy(REPLIES.start);
    change(first.workspace);
    const page = await open(t, { first });
    assert.equal(page.text(page.$('stpGoFacts')), page.text(page.$('stpFacts')), 'the same in its two places: the styles show one');
    return [page.parts('stpLine'), page.text(page.$('stpFacts'))];
  };
  const FIVE = say('To graduation: 5 terms', 'المتبقي للتخرّج: 5 فصول');
  // What can still be added is not among them: every student knows the limit, and the bar shows it.
  assert.deepEqual(await where(), [[say('8 registered', '8 مسجّلة')], FIVE]);
  assert.equal((await where(({ graduation }) => { graduation.terms = 1; }))[1], say('To graduation: 1 term', 'المتبقي للتخرّج: فصل واحد'));
  // Who holds more than the limit already is told what they can do, with their courses.
  assert.deepEqual(await where(({ plan }) => { plan.held_hours = 21; plan.cap = 21; }), [[
    say('21 registered', '21 مسجّلة'),
    say('The limit is 19. You can still exchange courses within the hours you have.', 'الحد الأعلى 19 ساعة، ويمكن استبدال مقررات ضمن ساعاتك الحالية.'),
  ], FIVE]);
  assert.equal((await where((space) => { space.graduation = null; space.progress = null; }))[1],
    say('Your study plan is not on file.', 'خطتك الدراسية غير متوفرة لدينا.'));
});

const steps = (page) => ['stpStepCourses', 'stpStepTimetables'].map((id) => page.$(id).dataset.is);
const shownPart = (page) => ['stpCourses', 'stpGo', 'stpFound', 'stpTabs', 'stpBar'].filter((id) => !page.$(id).hidden);
/* What a phone shows of the steps: the name of the one on screen, where it stands, and the way back. */
const stepName = (page) => [page.text(page.$('stpStepName')), page.text(page.$('stpOf')), page.$('stpBack').hidden];

test('one step is on screen at a time, and the steps say which', async (t) => {
  const page = await open(t);
  assert.deepEqual(steps(page), ['now', 'next']);
  assert.equal(page.$('stpStepCourses').getAttribute('aria-current'), 'step');
  assert.equal(page.$('stpStepTimetables').disabled, true, 'there are none to compare yet');
  assert.deepEqual(shownPart(page), ['stpCourses', 'stpGo']);
  assert.deepEqual(stepName(page), AR ? ['اختيار المقررات', '1 من 2', true] : ['Choose courses', '1 of 2', true]);
  await build(page, 'add:SP211');
  assert.deepEqual(steps(page), ['done', 'now']);
  assert.deepEqual(stepName(page), AR ? ['مقارنة الجداول', '2 من 2', false] : ['Compare timetables', '2 of 2', false]);
  assert.equal(page.$('stpStepCourses').getAttribute('aria-current'), null);
  assert.deepEqual(shownPart(page), ['stpFound', 'stpTabs', 'stpBar']);
  await page.press('step:courses');
  assert.deepEqual(shownPart(page), ['stpCourses', 'stpGo']);
  assert.equal(page.focused(), 'stpCoursesTitle');
  assert.equal(page.$('stpStepTimetables').disabled, false, 'looking is not changing');
  await page.press('step:timetables');
  assert.deepEqual(shownPart(page), ['stpFound', 'stpTabs', 'stpBar']);
  assert.equal(page.focused(), 'stpTimetablesTitle');
  await page.press('step:timetables');
  await click(page, 'stpBack');
  assert.deepEqual(shownPart(page), ['stpCourses', 'stpGo']);
  assert.equal(page.requests.length, 3, 'to go between them asks the server for nothing');
});

/* The answers a student sees to the question, the one that is given, and the courses with a button
   that chooses their section. */
const answers = (page) => [...page.$('stpAsk').querySelectorAll('input')].filter((node) => !node.closest('.stp-way2').hidden);
const answer = (page) => answers(page).filter((node) => node.checked).map((node) => node.value);
const choosers = (page) => [...page.$('stpPlan').querySelectorAll('.stp-sec')].map((node) => node.closest('[data-code]').dataset.code);

test('one question decides for every registered course', async (t) => {
  const page = await open(t);
  assert.equal(page.$('stpAsk').hidden, false);
  assert.deepEqual(answers(page).map((node) => [node.value, node.type]), [['keep', 'radio'], ['any', 'radio'], ['each', 'radio']], 'three answers of one kind');
  assert.deepEqual(answer(page), ['keep']);
  assert.deepEqual(choosers(page), [], 'the buttons are out of the way');
  await page.press('mode:any');
  assert.deepEqual(answer(page), ['any']);
  assert.equal(page.$('stpShow').disabled, false, 'that is something to ask for');
  assert.equal(page.text(page.$('stpGoHelp')), '', 'the answer is in sight and is not said again');
  assert.equal(page.text(page.row('stpPlan', 'SP202').querySelector('.stp-m')), say('3 hours, section M1', '3 ساعات، الشعبة M1'), 'the one held now');
  await page.wait();
  assert.deepEqual(page.saves()[0].open_courses, ['SP202']);
  await page.press('mode:keep');
  await page.wait();
  assert.deepEqual(page.saves()[1].open_courses, []);
});

test('a section chosen for one course answers for that one alone, and the question can be answered anew', async (t) => {
  const page = await open(t);
  const m2 = page.now.workspace.catalog.find((row) => row.course_code === 'SP202').sections.find((section) => section.label === 'M2').id;
  await page.press('section:SP202');
  await page.press(`choice:SP202:${m2}`);
  assert.deepEqual(answer(page), ['each'], 'no other is true of all of them');
  await page.press('mode:keep');
  assert.deepEqual(answer(page), ['keep']);
  assert.deepEqual(choosers(page), []);
  await page.wait();
  assert.deepEqual(page.saves()[0].fixed_sections, {});
});

test('to choose the sections oneself brings the buttons, and changes nothing yet', async (t) => {
  const page = await open(t, { first: REPLIES.built });
  await page.press('step:courses');
  await page.press('mode:each');
  assert.deepEqual(answer(page), ['each']);
  assert.deepEqual(choosers(page), ['SP202', 'SP211'], 'where there is more than one section');
  assert.equal(page.scrolled, 'section:SP202', 'the first of them is brought into sight');
  assert.equal(page.focused(), 'mode:each', 'the keyboard stays');
  assert.equal(page.timers.size, 0, 'there is nothing to save');
  assert.equal(page.$('stpStepTimetables').disabled, false, 'and the timetables stay');
  assert.deepEqual(page.edits(), []);
});

test('a look at the sections and back asks for nothing else, and the timetables stay', async (t) => {
  const page = await open(t, { first: REPLIES.built });
  await page.press('step:courses');
  const [given] = answer(page);
  await page.press('mode:each');
  await page.press(`mode:${given}`);
  assert.deepEqual(answer(page), [given]);
  assert.deepEqual(choosers(page), [], 'the buttons are gone again');
  assert.equal(page.timers.size, 0, 'there is nothing to save');
  assert.equal(page.$('stpStepTimetables').disabled, false);
  // The other answer is another question.
  await page.press(`mode:${given === 'any' ? 'keep' : 'any'}`);
  assert.equal(page.$('stpStepTimetables').disabled, true);
  assert.equal(page.timers.size, 1);
});

test('an answer for all of them is for the courses to add too', async (t) => {
  const page = await open(t);
  const m2 = page.now.workspace.catalog.find((row) => row.course_code === 'SP211').sections.find((section) => section.label === 'M2').id;
  for (const [i, value] of ['keep', 'any'].entries()) {
    if (!i) await page.press('add:SP211');
    await page.press('section:SP211');
    await page.press(`choice:SP211:${m2}`);
    await page.wait();
    assert.deepEqual(page.saves().at(-1).fixed_sections, { SP211: m2 });
    await page.press(`mode:${value}`);
    assert.deepEqual(answer(page), [value]);
    assert.doesNotMatch(page.text(page.row('stpPlan', 'SP211')), /M2/);
    await page.wait();
    assert.deepEqual(page.saves().at(-1).fixed_sections, {});
  }
});

test('where no registered course could change, there is one box to tick, and only for a course with a choice', async (t) => {
  const page = await open(t, { first: REPLIES.empty });
  assert.equal(page.$('stpAsk').hidden, true);
  await page.press('add:SP211');
  assert.equal(page.$('stpAsk').hidden, false);
  assert.deepEqual(answers(page).map((node) => [node.value, node.type, node.checked]), [['each', 'checkbox', false]]);
  assert.equal(page.$('stpAsk').querySelector('legend').hidden, true, 'nothing is asked of sections they do not have');
  await page.press('mode:each');
  assert.deepEqual(choosers(page), ['SP211']);
  const m2 = page.now.workspace.catalog.find((row) => row.course_code === 'SP211').sections.find((section) => section.label === 'M2').id;
  await page.press('section:SP211');
  await page.press(`choice:SP211:${m2}`);
  assert.deepEqual(answer(page), ['each']);
  // To take the tick away is to take back what was chosen.
  await page.press('mode:each');
  assert.deepEqual(answer(page), []);
  assert.deepEqual(choosers(page), []);
  assert.equal(page.text(page.$('stpStatus')), say('Any section may be used.', 'يمكن استخدام أي شعبة.'));
  await page.wait();
  assert.deepEqual(page.saves().at(-1).fixed_sections, {});
});

test('a section chosen before is in sight when the page opens again', async (t) => {
  const first = copy(REPLIES.start);
  const m2 = first.workspace.catalog.find((row) => row.course_code === 'SP202').sections.find((section) => section.label === 'M2').id;
  Object.assign(first.workspace.plan.held.find((row) => row.course_code === 'SP202'), { choice: 'pin', fixed_section_id: m2 });
  const page = await open(t, { first });
  assert.equal(page.text(page.key('section:SP202')), say('Only M2', 'M2 فقط'), 'without a press');
  assert.deepEqual(answer(page), ['each']);
});

test('whoever chooses sections goes on choosing: the choosers and the keyboard stay', async (t) => {
  const first = copy(REPLIES.start);
  const m2 = first.workspace.catalog.find((row) => row.course_code === 'SP202').sections.find((section) => section.label === 'M2').id;
  Object.assign(first.workspace.plan.held.find((row) => row.course_code === 'SP202'), { choice: 'pin', fixed_section_id: m2 });
  const page = await open(t, { first });
  await page.press('section:SP202');
  await page.press('choice:SP202:keep');
  assert.equal(page.focused(), 'section:SP202');
});

test('a drop taken back leaves the course as it was, whatever the others may do', async (t) => {
  const first = copy(REPLIES.start);
  const course = (code) => first.workspace.catalog.find((row) => row.course_code === code);
  course('SP203').sections.push({ ...course('SP203').sections[0], id: 9203, label: 'M9' });
  Object.assign(first.workspace.plan.held.find((row) => row.course_code === 'SP202'), { choice: 'any' });
  const page = await open(t, { first });
  const back = async (code) => { await page.press(`drop:${code}`); await page.press(`keep:${code}`); await page.wait(); return page.saves().at(-1).open_courses; };
  assert.deepEqual(await back('SP203'), ['SP202'], 'it was to keep its section');
  assert.deepEqual(await back('SP202'), ['SP202'], 'and this one was not');
  // An answer given for all of them meanwhile is for this one too.
  await page.press('mode:any');
  await page.press('drop:SP202');
  await page.press('mode:keep');
  await page.press('keep:SP202');
  await page.wait();
  assert.deepEqual(page.saves().at(-1).open_courses, []);
});

test('an answer for all of them is also for a course whose drop was saved before', async (t) => {
  const first = copy(REPLIES.start);
  const course = (code) => first.workspace.catalog.find((row) => row.course_code === code);
  course('SP203').sections.push({ ...course('SP203').sections[0], id: 9203, label: 'M9' });
  Object.assign(first.workspace.plan.held.find((row) => row.course_code === 'SP202'), { choice: 'drop' });
  const page = await open(t, { first });
  await page.press('mode:any');
  await page.press('keep:SP202');
  await page.wait();
  assert.deepEqual(page.saves().at(-1).open_courses.sort(), ['SP202', 'SP203']);
  assert.equal(page.key('mode:any').checked, true);
});

test('what is said beside the question is true of an expected timetable too', async (t) => {
  const page = await open(t, { first: REPLIES.expected });
  assert.equal(page.$('stpAsk').hidden, false);
  assert.doesNotMatch(page.text(page.$('stpAsk')), AR ? /تسجيل|مسجّل/ : /regist/i);
});

test('nothing is asked where no registered course has another section', async (t) => {
  const page = await open(t, { first: REPLIES.empty });
  assert.equal(page.$('stpAsk').hidden, true);
  const first = copy(REPLIES.start);
  for (const course of first.workspace.catalog) course.sections = course.sections.slice(0, 1);
  const single = await open(t, { first });
  assert.equal(single.$('stpAsk').hidden, true);
  assert.equal(single.text(single.$('stpGoHelp')), say('Add a course to see timetables.', 'تظهر الجداول بعد إضافة مقرر.'));
});

test('the bar says what the timetables would be made for', async (t) => {
  const page = await open(t);
  const bar = () => [page.text(page.$('stpGoTitle')), page.text(page.$('stpGoHelp'))];
  assert.deepEqual(bar(), AR
    ? ['3 مقررات، 8 ساعات', 'تظهر الجداول بعد إضافة مقرر أو السماح بتغيير شُعبك.']
    : ['3 courses, 8 hours', 'Add a course, or let your sections change, to see timetables.']);
  await page.press('add:SP211');
  await page.press('drop:SP203');
  await page.press('mode:any');
  assert.deepEqual(bar(), [say('3 courses, 9 hours', '3 مقررات، 9 ساعات'), ''], 'the list above says which');
});

test('where the kept sections leave no room, one press lets them change and looks again', async (t) => {
  const none = copy(REPLIES.none);
  none.workspace.plan.held.find((row) => row.course_code === 'SP202').choice = 'any';
  let builds_ = 0;
  const page = await open(t, { answers: { build: () => { builds_ += 1; page.now = copy(builds_ === 1 ? REPLIES.none : none); return { status: 200, body: page.now }; } } });
  await build(page, 'add:SP212');
  await page.press('wider:none');
  assert.deepEqual(page.saves().at(-1).open_courses, ['SP202']);
  assert.equal(page.requests.at(-1).step, 'build');
  assert.equal(page.key('wider:none'), null, 'they may change already');
  // It lets the student's own sections change, and takes back nothing chosen for a course to add.
  const chosen = copy(REPLIES.none);
  chosen.workspace.plan.added[0].fixed_section_id = chosen.workspace.catalog.find((row) => row.course_code === 'SP212').sections[0].id;
  const kept = await open(t, { first: chosen });
  await kept.press('wider:none');
  assert.deepEqual(kept.saves().at(-1).fixed_sections, { SP212: chosen.workspace.plan.added[0].fixed_section_id });
  const found = copy(REPLIES.built);
  for (const row of found.workspace.plan.held) row.choice = 'keep';
  const cards = await open(t, { built: found });
  await build(cards, 'add:SP211');
  assert.ok(cards.key('wider:cards'));
  assert.equal((await open(t, { first: REPLIES.built })).key('wider:cards'), null);
});

test('a forecast is never called a registration', async (t) => {
  const page = await open(t, { first: REPLIES.expected, built: REPLIES.expected_built });
  const all = page.text(page.document.getElementById('stpRoot'));
  assert.doesNotMatch(all, AR ? /المسجّل الآن|أسبوعي المسجّل/ : /Registered now|registered week/i);
  assert.match(all, AR ? /أسبوعي المتوقع/ : /my expected week/);
  assert.deepEqual(page.parts('stpLine'), [say('8 expected, not registered', '8 متوقعة وغير مسجّلة')]);
  assert.equal(page.$('stpLine').firstChild.dataset.must, 'true', 'on a phone too');
  await build(page, 'add:SP211');
  await page.press('tab:held');
  const shown = `${page.text(page.$('stpTabs'))} ${page.text(page.$('stpPane'))}`;
  assert.doesNotMatch(shown, AR ? /المسجّل/ : /registered/i);
  assert.match(shown, AR ? /الجدول المتوقع/ : /Expected timetable/);
  // Beside a timetable its column has the same name.
  await page.press('tab:0');
  const columns = [...page.$('stpPane').querySelectorAll('.stp-cmp thead th')].map((node) => page.text(node));
  assert.deepEqual(columns, AR ? ['هذا الجدول', 'المتوقع'] : ['This timetable', 'Expected']);
});

test('a student with no courses is asked to add one', async (t) => {
  const page = await open(t, { first: REPLIES.empty });
  assert.equal(page.text(page.$('stpPlan')), say('There are no courses here yet. Add one from the list.', 'لا مقررات هنا بعد. يمكن إضافة مقرر من القائمة.'));
  assert.equal(page.$('stpPane').children.length, 0, 'there is no week to show');
  assert.equal(page.text(page.$('stpGoHelp')), say('Add a course to see timetables.', 'تظهر الجداول بعد إضافة مقرر.'), 'no course to let move');
});

test('a plan that cannot be read says so and offers nothing', async (t) => {
  const page = await open(t, { answers: { read: () => ({ status: 500 }) } });
  assert.equal(page.$('stpStatus').dataset.kind, 'error');
  assert.match(page.text(page.$('stpStatus')), AR ? /تعذّر تحميل مقرراتك/ : /could not be loaded/);
  assert.equal(page.$('stpShow').disabled, true);
});

// ── choosing and saving ──────────────────────────────────────────────────

test('a choice shows at once and is saved after the last of them', async (t) => {
  const page = await open(t);
  await page.press('add:SP211');
  assert.deepEqual(page.codes('stpPlan'), ['SP201', 'SP202', 'SP203', 'SP211'], 'after those held now');
  assert.deepEqual(page.codes('stpAvailable'), ['SP212']);
  assert.equal(page.$('stpShow').disabled, false);
  assert.equal(page.edits().length, 0, 'nothing is sent while the student is still choosing');
  await page.press('drop:SP203');
  assert.equal(page.edits().length, 0);
  assert.equal(await page.wait(), 1500);
  assert.deepEqual(page.saves(), [{
    course_codes: ['SP211'], fixed_sections: {}, open_courses: [], dropped_courses: ['SP203'], keep_current_sections: true,
  }]);
  assert.ok(page.edits()[0].headers['X-CSRFToken']);
  assert.equal(page.timers.size, 0);
});

test('what the server makes of a choice is what the page shows', async (t) => {
  const page = await open(t, { answers: { edit: (request) => {
    const body = saved(page.now, request.body);
    body.workspace.plan.added = [];
    body.workspace.plan.refused = [{ course_code: 'SP211', reason: 'ALREADY_PASSED', missing: [] }];
    return { status: 200, body };
  } } });
  await page.press('add:SP211');
  assert.equal(page.parts('stpLine').length, 2);
  await page.wait();
  assert.match(page.text(page.row('stpPlan', 'SP211')), AR ? /سبق اجتيازه/ : /passed before/);
  assert.equal(page.$('stpShow').disabled, true, 'nothing that can be placed is asked for');
  assert.deepEqual(page.parts('stpLine'), [say('8 registered', '8 مسجّلة')], 'and it takes no hours');
});

test('one save at a time: a choice made during a save follows it', async (t) => {
  const first = held();
  let saves = 0;
  const page = await open(t, { answers: { edit: async () => { saves += 1; if (saves === 1) await first.promise; return null; } } });
  await page.press('add:SP211');
  await page.wait();
  await page.press('add:SP212');
  await page.wait();
  assert.equal(page.edits().length, 1, 'the second save waits for the first');
  first.release();
  await settle();
  assert.deepEqual(page.edits().map((request) => request.body.course_codes), [['SP211'], ['SP211', 'SP212']]);
  assert.deepEqual(page.codes('stpPlan').slice(-2), ['SP211', 'SP212'], 'the first reply does not undo the second choice');
});

test('a build saves the last choice first, and one press asks once', async (t) => {
  const reply = held();
  const page = await open(t, { answers: { build: async () => { await reply.promise; return null; } } });
  const main = page.document.querySelector('main');
  main.scrollTop = 300;
  await page.press('add:SP211');
  await page.press('show');
  assert.deepEqual(page.requests.map((request) => request.step), ['read', 'edit', 'build']);
  const show = page.$('stpShow');
  assert.equal(show.getAttribute('aria-busy'), 'true');
  assert.equal(show.disabled, false, 'disabling it would take the keyboard away from it');
  assert.equal(page.focused(), 'show');
  assert.equal(page.$('stpPick').inert, true, 'nothing changes under a build');
  await page.press('show');
  assert.equal(page.requests.length, 3);
  reply.release();
  await settle();
  assert.equal(show.getAttribute('aria-busy'), 'false');
  assert.equal(page.$('stpPick').inert, false);
  assert.equal(page.focused(), 'stpTimetablesTitle', 'the keyboard goes where the answer is');
  assert.equal(main.scrollTop, 0, 'and the step begins at its top');
  assert.equal(page.timers.size, 0);
});

test('a failed save keeps the choices, says so once and tries again by itself', async (t) => {
  let down = true;
  const page = await open(t, { answers: { edit: () => (down ? 'lost' : null) } });
  await page.press('add:SP211');
  await page.wait();
  assert.equal(page.$('stpStatus').dataset.kind, 'error');
  assert.equal(page.codes('stpPlan').at(-1), 'SP211');
  assert.deepEqual([await page.wait(), await page.wait(), await page.wait(), await page.wait()], [5000, 15000, 30000, 60000]);
  assert.equal(page.toasts.length, 1, 'said once, not at every try');
  down = false;
  assert.equal(await page.wait(), 60000);
  assert.equal(page.$('stpStatus').dataset.kind, undefined);
  assert.deepEqual(page.toasts.map(([kind]) => kind), ['error', 'success']);
  assert.equal(page.timers.size, 0);
});

test('too many saves in a short time are not the student\'s problem', async (t) => {
  let full = true;
  const page = await open(t, { answers: { edit: () => (full ? { status: 429, body: {}, wait: 40 } : null) } });
  await page.press('add:SP211');
  await page.wait();
  assert.deepEqual(page.toasts, []);
  assert.equal(page.$('stpStatus').dataset.kind, undefined);
  full = false;
  assert.equal(await page.wait(), 40000, 'the server said when');
  assert.equal(page.edits().length, 2);
});

test('a plan changed in another window is shown as it is now', async (t) => {
  let conflict = true;
  const page = await open(t, { answers: { edit: () => { if (!conflict) return null; conflict = false; return { status: 409, body: {} }; } } });
  await page.press('add:SP211');
  page.now = saved(page.now, { course_codes: ['SP212'], fixed_sections: {}, open_courses: [], dropped_courses: [] });
  await page.wait();
  assert.equal(page.codes('stpPlan').at(-1), 'SP212');
  assert.equal(page.toasts.length, 1);
  assert.match(page.toasts[0][1], AR ? /نافذة أخرى/ : /another window/);
  assert.equal(page.requests.at(-1).step, 'read');
});

test('a refused save before a build reads the plan again once, and builds nothing', async (t) => {
  const page = await open(t, { answers: { edit: () => ({ status: 400, body: {} }) } });
  await page.press('add:SP211');
  await page.press('show');
  assert.deepEqual(page.requests.map((request) => request.step), ['read', 'edit', 'read']);
  assert.equal(page.toasts.length, 1);
  assert.equal(page.$('stpShow').getAttribute('aria-busy'), 'false');
});

for (const [status, words, link] of [
  [410, AR ? /انتهت صلاحية هذه الخطة/ : /This plan has expired/, AR ? 'بدء خطة جديدة' : 'Start a new one'],
  [404, AR ? /انتهت صلاحية هذه الخطة/ : /This plan has expired/, AR ? 'بدء خطة جديدة' : 'Start a new one'],
  [403, AR ? /انتهت جلستك/ : /Your session has ended/, AR ? 'تسجيل الدخول' : 'Sign in'],
]) {
  test(`a reply of ${status} ends the page and says where to go`, async (t) => {
    const page = await open(t, { answers: { edit: () => ({ status, body: {} }) } });
    await page.press('add:SP211');
    await page.wait();
    const notice = page.$('stpNotice');
    assert.equal(notice.hidden, false);
    assert.match(page.text(notice), words);
    assert.equal(notice.querySelector('a').getAttribute('href'), START);
    assert.equal(page.text(notice.querySelector('a')), link);
    assert.equal(page.$('stpShow').disabled, true);
    assert.equal(page.timers.size, 0, 'nothing is tried again');
  });
}

/* What the browser makes of a session that has ended: it follows the redirect to the sign-in page. */
const SIGN_IN_PAGE = { status: 200, redirected: true };

for (const [step, act] of [
  ['read', async () => {}],
  ['edit', async (page) => { await page.press('add:SP211'); await page.wait(); }],
  ['build', async (page) => { await page.press('add:SP211'); await page.press('show'); }],
]) {
  test(`a session that has ended is said at the ${step}, and nothing is tried again`, async (t) => {
    const page = await open(t, { answers: { [step]: () => SIGN_IN_PAGE } });
    await act(page);
    const notice = page.$('stpNotice');
    assert.equal(notice.hidden, false);
    assert.match(page.text(notice), AR ? /انتهت جلستك/ : /Your session has ended/);
    assert.equal(page.requests.at(-1).step, step);
    assert.equal(page.timers.size, 0);
  });
}

test('a course added in another window is not written over', async (t) => {
  const page = await open(t);
  const elsewhere = { course_codes: ['SP212'], fixed_sections: {}, open_courses: [], dropped_courses: [] };
  page.now = saved(page.now, elsewhere);
  await page.press('add:SP211');
  await page.wait();
  assert.equal(page.edits()[0].body.version, REPLIES.start.draft.version, 'the plan this page was showing');
  assert.deepEqual(page.now.workspace.plan.added.map((row) => row.course_code), ['SP212'], 'nothing was taken out');
  assert.equal(page.codes('stpPlan').at(-1), 'SP212');
  assert.match(page.toasts[0][1], AR ? /نافذة أخرى/ : /another window/);
  await page.press('add:SP211');
  await page.wait();
  assert.deepEqual(page.now.workspace.plan.added.map((row) => row.course_code), ['SP212', 'SP211']);
});

test('a save whose answer was lost is not taken for another window', async (t) => {
  let lost = true;
  const page = await open(t, { answers: { edit: (request) => {
    if (!lost) return null;
    lost = false;
    page.now = saved(page.now, request.body);
    return 'lost';
  } } });
  await page.press('add:SP211');
  await page.wait();
  await page.press('add:SP212');
  await page.wait();
  assert.equal('version' in page.edits()[1].body, false);
  assert.deepEqual(page.now.workspace.plan.added.map((row) => row.course_code), ['SP211', 'SP212']);
  assert.deepEqual(page.toasts.map(([kind]) => kind), ['error', 'success']);
  await page.press('drop:SP203');
  await page.wait();
  assert.equal(page.edits()[2].body.version, REPLIES.start.draft.version + 2, 'known again');
});

test('a plan read again after trouble names its version again', async (t) => {
  const replies = ['lost', { status: 400, body: {} }];
  const page = await open(t, { answers: { edit: () => replies.shift() || null } });
  await page.press('add:SP211');
  await page.wait();
  await page.wait();
  assert.deepEqual(page.requests.map((request) => request.step), ['read', 'edit', 'edit', 'read']);
  await page.press('add:SP212');
  await page.wait();
  assert.equal(page.edits()[2].body.version, REPLIES.start.draft.version);
});

test('leaving during a save sends what came after it, whichever lands first', async (t) => {
  const first = held();
  const page = await open(t, { answers: { edit: (request) => (request.keepalive ? null : first.promise) } });
  await page.press('add:SP211');
  await page.wait();
  await page.press('add:SP212');
  page.window.dispatchEvent(new page.window.Event('pagehide'));
  await settle();
  const last = page.edits().at(-1);
  assert.equal(last.keepalive, true);
  assert.deepEqual(last.body.course_codes, ['SP211', 'SP212']);
  assert.equal('version' in last.body, false);
  first.release({ status: 200, body: page.now });
  await settle();
});

test('leaving the page a moment after a choice does not lose the choice', async (t) => {
  const page = await open(t);
  page.window.dispatchEvent(new page.window.Event('pagehide'));
  assert.equal(page.edits().length, 0, 'nothing to save');
  await page.press('add:SP211');
  page.window.dispatchEvent(new page.window.Event('pagehide'));
  await settle();
  assert.equal(page.edits().length, 1);
  assert.equal(page.edits()[0].keepalive, true, 'the browser finishes it after the page is gone');
  assert.equal(page.edits()[0].body.version, REPLIES.start.draft.version, 'and takes nothing out that another window added');
  assert.deepEqual(page.edits()[0].body.course_codes, ['SP211']);
});

test('coming back with the Back button reads the plan again', async (t) => {
  const page = await open(t);
  const shown = (persisted) => page.window.dispatchEvent(Object.assign(new page.window.Event('pageshow'), { persisted }));
  shown(false);
  await settle();
  assert.equal(page.requests.length, 1);
  shown(true);
  await settle();
  assert.deepEqual(page.requests.map((request) => request.step), ['read', 'read']);
});

test('coming back to a plan that has expired saves nothing more', async (t) => {
  let expired = false;
  const page = await open(t, { answers: { read: () => (expired ? { status: 410, body: {} } : null) } });
  await page.press('add:SP211');
  expired = true;
  page.window.dispatchEvent(Object.assign(new page.window.Event('pageshow'), { persisted: true }));
  await settle();
  assert.equal(page.$('stpNotice').hidden, false);
  assert.equal(page.timers.size, 0);
  assert.equal(page.edits().length, 0);
});

test('a choice that is no longer possible is named, and left out of the next save', async (t) => {
  const first = copy(REPLIES.start);
  first.draft.outdated = true;
  first.draft.requested = ['SP211', 'SP212'].map((code) => ({ course_code: code, course_name: '', fixed_section_id: 9 }));
  first.workspace.plan.added = [{ course_code: 'SP212', fixed_section_id: null }];
  first.workspace.plan.refused = [{ course_code: 'SP211', reason: 'NOT_OFFERED', missing: [] }];
  const page = await open(t, { first });
  assert.equal(page.toasts.length, 1);
  assert.match(page.text(page.row('stpPlan', 'SP211')), AR ? /لم يعد متاحًا ضمن خطتك/ : /no longer offered for your plan/);
  assert.equal(page.edits().length, 0, 'nothing is changed behind the student\'s back');
  await page.press('show');
  assert.deepEqual(page.saves(), [{
    course_codes: ['SP212'], fixed_sections: {}, open_courses: [], dropped_courses: [], keep_current_sections: true,
  }]);
  assert.equal(page.requests.at(-1).step, 'build');
});

test('a plan made to rebuild the whole week needs no second question', async (t) => {
  const first = copy(REPLIES.start);
  first.draft.needs_confirmation = true;
  first.draft.keep_current_sections = false;
  for (const row of first.workspace.plan.held) row.choice = 'any';
  const page = await open(t, { first });
  await page.press('show');
  assert.deepEqual(page.edits()[0].body.open_courses, ['SP201', 'SP202', 'SP203']);
  assert.equal(page.edits()[0].body.keep_current_sections, true);
  assert.equal(page.requests.at(-1).step, 'build');
});

// ── the plan ─────────────────────────────────────────────────────────────

test('the hours follow every choice, and going over the limit is said', async (t) => {
  const page = await open(t);
  const line = (at = page) => [at.text(at.$('stpHours')), ...at.parts('stpLine')];
  // Each with the colour it has in the bar above, and whether a phone, which shows the bar alone, says it too.
  const colours = (at = page) => [...at.$('stpLine').children].map(({ dataset }) => [dataset.of, dataset.must]);
  assert.deepEqual(line(), AR ? ['8 من 19 ساعة', '8 مسجّلة'] : ['8 of 19 hours', '8 registered']);
  await page.press('add:SP211');
  assert.deepEqual(line(), AR ? ['11 من 19 ساعة', '8 مسجّلة', '3 مضافة'] : ['11 of 19 hours', '8 registered', '3 added']);
  await page.press('drop:SP203');
  assert.deepEqual(line(), AR ? ['9 من 19 ساعة', '8 مسجّلة', '2 محذوفة', '3 مضافة'] : ['9 of 19 hours', '8 registered', '2 dropped', '3 added']);
  assert.deepEqual(colours(), [['held', undefined], ['gone', undefined], ['added', undefined]]);
  const first = copy(REPLIES.start);
  Object.assign(first.workspace.plan, { limit: 10, cap: 10 });
  const small = await open(t, { first });
  await small.press('add:SP211');
  assert.deepEqual(line(small), AR
    ? ['11 من 10 ساعة', '8 مسجّلة', '3 مضافة', 'ساعة واحدة فوق الحد الأعلى'] : ['11 of 10 hours', '8 registered', '3 added', '1 hour over the limit']);
  assert.deepEqual(colours(small).at(-1), ['over', 'true']);
  assert.equal(small.text(small.$('stpGoHelp')), say('The timetables will leave a course out.', 'ستترك الجداول أحد المقررات.'), 'what follows from it stands beside the button');
  assert.notEqual(small.$('stpMeterOver').style.width, '0.0%');
});

test('no limit is quoted for a summer term', async (t) => {
  const first = copy(REPLIES.start);
  Object.assign(first.workspace.plan, { limit: null, cap: null });
  const page = await open(t, { first });
  await page.press('add:SP211');
  assert.equal(page.text(page.$('stpHours')), say('11 hours', '11 ساعة'));
  assert.doesNotMatch(page.text(page.$('stpRoot')), /19 (hours|ساعة)|the limit is|الحد الأعلى|null|NaN|undefined/);
  assert.equal(page.parts('stpLine').at(-1), say('No limit is set here for the hours of a summer term.', 'لا حد محدد هنا لساعات الفصل الصيفي.'));
  assert.equal(page.$('stpLine').lastChild.dataset.must, 'true', 'no bar shows that');
});

test('a course left out of a summer timetable for its hours says so without a figure', async (t) => {
  const words = async (cap) => {
    const built = copy(REPLIES.built);
    Object.assign(built.workspace.plan, { limit: cap, cap });
    built.alternatives[0].left_out = [{ course_code: 'SP212', reason: 'limit' }];
    const page = await open(t, { built });
    await build(page, 'add:SP211', 'add:SP212');
    return page.text(page.document.querySelector('.stp-left li small'));
  };
  assert.equal(await words(19), say('it would go over 19 hours', 'يتجاوز 19 ساعة'));
  assert.equal(await words(null), say('it would be more hours than the summer term has room for', 'تزيد الساعات معه على ما يتسع له الفصل الصيفي'));
});

test('a dropped course stays in sight and can be kept after all', async (t) => {
  const page = await open(t);
  await page.press('drop:SP202');
  assert.equal(page.row('stpPlan', 'SP202').dataset.gone, 'true');
  assert.equal(page.focused(), 'keep:SP202', 'the keyboard is on the way back');
  assert.equal(page.$('stpShow').disabled, false);
  await page.press('keep:SP202');
  assert.equal(page.row('stpPlan', 'SP202').dataset.gone, undefined);
  assert.equal(page.focused(), 'drop:SP202');
  assert.equal(page.$('stpShow').disabled, true, 'nothing is asked for any more');
});

test('dropping everything and adding nothing asks for no timetable', async (t) => {
  const page = await open(t);
  for (const code of ['SP201', 'SP202', 'SP203']) await page.press(`drop:${code}`);
  assert.equal(page.$('stpShow').disabled, true);
  await page.press('add:SP211');
  assert.equal(page.$('stpShow').disabled, false);
});

test('starting again puts the plan back to the courses held now', async (t) => {
  const page = await open(t);
  await page.press('add:SP211');
  await page.press('drop:SP203');
  assert.equal(page.$('stpReset').hidden, false);
  await page.press('reset');
  assert.deepEqual(page.codes('stpPlan'), ['SP201', 'SP202', 'SP203']);
  assert.equal(page.$('stpReset').hidden, true);
  assert.equal(page.focused(), 'stpCoursesTitle');
  await page.wait();
  assert.deepEqual(page.saves()[0], { course_codes: [], fixed_sections: {}, open_courses: [], dropped_courses: [], keep_current_sections: true });
});

test('a course keeps its colour while others come and go', async (t) => {
  const page = await open(t);
  const hue = (id, code) => page.row(id, code).querySelector('.wk-sw').dataset.hue;
  await page.press('add:SP212');
  await page.press('add:SP211');
  const before = hue('stpPlan', 'SP211');
  await page.press('remove:SP212');
  assert.equal(hue('stpPlan', 'SP211'), before);
  const colours = page.codes('stpPlan').map((code) => hue('stpPlan', code));
  assert.equal(new Set(colours).size, colours.length, 'one colour a course');
});

test('a row that leaves a list hands the keyboard to its neighbour', async (t) => {
  const page = await open(t);
  await page.press('add:SP211');
  assert.equal(page.focused(), 'add:SP212');
  await page.press('add:SP212');
  assert.equal(page.focused(), 'stpCoursesTitle', 'the list is empty');
  await page.press('remove:SP211');
  assert.equal(page.focused(), 'remove:SP212');
});

test('every action is spoken by a screen reader', async (t) => {
  const page = await open(t);
  const status = () => page.text(page.$('stpStatus'));
  await page.press('add:SP211');
  assert.equal(status(), say('SP211 is among your courses.', 'أُضيف SP211 إلى مقرراتك.'));
  await page.press('remove:SP211');
  assert.equal(status(), say('SP211 is no longer among your courses.', 'أُزيل SP211 من مقرراتك.'));
  await page.press('drop:SP203');
  assert.equal(status(), say('You ask to drop SP203.', 'أُضيف طلب حذف SP203.'));
  assert.equal(page.$('stpStatus').getAttribute('role'), 'status');
  for (const node of page.document.querySelectorAll('#stpRoot button:not([hidden])')) {
    assert.ok(clean(node.getAttribute('aria-label') || node.textContent), node.outerHTML);
  }
});

// ── the courses that can and cannot be added ─────────────────────────────

test('the list says what waiting costs, once, and what comes next', async (t) => {
  const page = await open(t);
  const said = (code) => [...page.row('stpAvailable', code).querySelector('.stp-m').children].map((node) => page.text(node));
  assert.deepEqual(said('SP211'), AR ? ['3 ساعات، شعبتان', 'تأجيله يؤخّر تخرجك فصلين'] : ['3 hours, 2 sections', 'Waiting adds 2 terms']);
  assert.deepEqual(said('SP212'), [say('3 hours, 1 section, next in your plan', '3 ساعات، شعبة واحدة، التالي في خطتك الدراسية')]);
  assert.equal(page.$('stpAvailable').querySelectorAll('.pill').length, 1, 'only what waiting costs is marked');
});

test('a name written all in capitals is read in normal letters, any other as it is', async (t) => {
  const names = {
    'FUNDAMENTALS OF ARTIFICIAL INTELLIGENCE': 'Fundamentals of Artificial Intelligence',
    'ISLAMIC STUDIES: THE VALUES AND ETHICS': 'Islamic Studies: The Values and Ethics',
    'THE USES OF AI IN IT': 'The Uses of AI in IT',
    'CALCULUS III & 3D SHAPES': 'Calculus III & 3D Shapes',
    'CO-OP TRAINING (IN SUMMER)': 'Co-op Training (In Summer)',
    'Introduction to macOS': 'Introduction to macOS',
    'الخوارزميات 2': 'الخوارزميات 2',
  };
  const first = copy(REPLIES.start);
  const course = first.workspace.catalog.find((row) => row.course_code === 'SP211');
  Object.keys(names).forEach((name, i) => first.workspace.catalog.push({ ...course, course_code: `ZZ${i}`, course_name: name }));
  const page = await open(t, { first });
  assert.deepEqual(Object.keys(names).map((_, i) => page.text(page.row('stpAvailable', `ZZ${i}`).querySelector('.stp-n'))), Object.values(names));
});

test('each course that cannot be added says why', async (t) => {
  const first = copy(REPLIES.start);
  first.workspace.catalog.push({ ...first.workspace.catalog.find((row) => row.course_code === 'SP212'), course_code: 'SP199', passed: true });
  first.workspace.catalog.find((row) => row.course_code === 'SP212').studying = true;
  const page = await open(t, { first });
  const fold = page.$('stpBlockedToggle');
  assert.deepEqual(page.codes('stpAvailable'), ['SP211'], 'a passed course is in neither list');
  assert.equal(fold.getAttribute('aria-expanded'), 'false');
  assert.equal(page.$('stpBlocked').hidden, true);
  await page.press('blocked');
  assert.equal(fold.getAttribute('aria-expanded'), 'true');
  const why = Object.fromEntries(page.codes('stpBlocked').map((code) => [code, page.text(page.row('stpBlocked', code).querySelector('.stp-m'))]));
  assert.deepEqual(why, AR ? {
    SP212: 'قيد الدراسة الآن', SP213: 'لا شعب هذا الفصل', SPE1: 'لم يحدد القسم المقرر بعد',
    SP301: 'يتطلب اجتياز SP201 أولًا', SP302: 'يتطلب اجتياز SP211 أولًا', SP401: 'يتطلب اجتياز 24 ساعة أولًا',
  } : {
    SP212: 'you are taking it now', SP213: 'no section this term', SPE1: 'the department has not named the course yet',
    SP301: 'needs SP201 first', SP302: 'needs SP211 first', SP401: 'needs 24 passed hours first',
  });
  assert.equal(page.$('stpBlocked').querySelector('button'), null);
  await page.press('blocked');
  assert.equal(page.$('stpBlocked').hidden, true);
});

test('an elective row a registered course already counts for says so', async (t) => {
  const first = copy(REPLIES.start);
  first.workspace.catalog = first.workspace.catalog.filter((row) => row.held || row.course_code === 'SPE1');
  first.workspace.catalog.find((row) => row.course_code === 'SPE1').counted_by = 'ZZ150';
  const page = await open(t, { first });
  assert.equal(page.text(page.$('stpBlockedToggle')), say('Cannot take yet1', 'غير متاحة بعد1'));
  await page.press('blocked');
  assert.equal(page.text(page.row('stpBlocked', 'SPE1').querySelector('.stp-m')), say('ZZ150 may count for this', 'قد يُحتسب له ZZ150'));
  assert.equal(page.text(page.$('stpAvailable')), say('There is nothing more to add this term.', 'لا مقررات أخرى يمكن إضافتها هذا الفصل.'));
});

test('several missing courses are listed as a sentence', async (t) => {
  const first = copy(REPLIES.start);
  Object.assign(first.workspace.catalog.find((row) => row.course_code === 'SP301'), { missing_prerequisites: ['AA101', 'BB202', '90(HOURS)'] });
  const page = await open(t, { first });
  await page.press('blocked');
  assert.equal(page.text(page.row('stpBlocked', 'SP301').querySelector('.stp-m')),
    say('needs AA101, BB202 and 90 passed hours first', 'يتطلب اجتياز AA101، BB202 و90 ساعة أولًا'));
});

// ── the section chooser ──────────────────────────────────────────────────

const menuOf = (page) => page.document.querySelector('.stp-pop');
const offered = (page) => [...menuOf(page).children].map((node) => node.dataset.key.split(':')[2]);

test('a held course can keep its section, take any, or take one', async (t) => {
  const page = await open(t);
  const m2 = page.now.workspace.catalog.find((row) => row.course_code === 'SP202').sections.find((section) => section.label === 'M2').id;
  await page.press('section:SP202');
  assert.deepEqual(offered(page), ['keep', 'any', String(m2)]);
  assert.equal(page.focused(), 'choice:SP202:keep', 'the keyboard starts on the choice in force');
  assert.equal(page.key('section:SP202').getAttribute('aria-expanded'), 'true');
  assert.match(page.text(menuOf(page)), AR ? /الاثنين، الأربعاء 13:00–14:15/ : /Mon, Wed 13:00–14:15/);
  await page.press(`choice:SP202:${m2}`);
  assert.equal(menuOf(page), null);
  assert.equal(page.focused(), 'section:SP202');
  assert.equal(page.text(page.key('section:SP202')), say('Only M2', 'M2 فقط'));
  await page.wait();
  assert.deepEqual(page.edits()[0].body.fixed_sections, { SP202: m2 });
  assert.deepEqual(page.edits()[0].body.open_courses, []);
  await page.press('section:SP202');
  assert.equal(page.focused(), `choice:SP202:${m2}`);
  await page.press('choice:SP202:any');
  await page.wait();
  assert.deepEqual(page.saves()[1], { course_codes: [], fixed_sections: {}, open_courses: ['SP202'], dropped_courses: [], keep_current_sections: true });
});

test('an added course takes any section until one is chosen', async (t) => {
  const page = await open(t);
  await page.press('add:SP211');
  await page.press('section:SP211');
  assert.equal(offered(page)[0], 'any');
  assert.equal(offered(page).length, 3);
  assert.equal(page.focused(), 'choice:SP211:any');
});

test('a chosen section is forgotten with its course', async (t) => {
  const page = await open(t);
  const id = (code, label) => page.now.workspace.catalog.find((row) => row.course_code === code).sections.find((section) => section.label === label).id;
  await page.press('add:SP211');
  await page.press('section:SP211');
  await page.press(`choice:SP211:${id('SP211', 'M2')}`);
  await page.press('section:SP202');
  await page.press(`choice:SP202:${id('SP202', 'M2')}`);
  await page.press('drop:SP202');
  await page.press('remove:SP211');
  await page.press('add:SP211');
  assert.equal(page.text(page.key('section:SP211')), say('Any section', 'أي شعبة'));
  await page.wait();
  assert.deepEqual(page.saves()[0], { course_codes: ['SP211'], fixed_sections: {}, open_courses: [], dropped_courses: ['SP202'], keep_current_sections: true });
  await page.press('keep:SP202');
  assert.equal(page.text(page.key('section:SP202')), say('Keep M1', 'إبقاء M1'));
});

test('a course with one section has nothing to choose', async (t) => {
  const page = await open(t);
  const said = (code) => page.text(page.row('stpPlan', code).querySelector('.stp-m').firstChild);
  await page.press('mode:each');
  assert.equal(page.key('section:SP201'), null);
  assert.equal(said('SP201'), say('3 hours, section M1', '3 ساعات، الشعبة M1'), 'as before');
  await page.press('add:SP212');
  assert.equal(page.key('section:SP212'), null);
  assert.equal(said('SP212'), say('3 hours, section M1, Mon, Wed 09:00–10:15', '3 ساعات، الشعبة M1، الاثنين، الأربعاء 09:00–10:15'));
});

test('choosing what is chosen already is no change', async (t) => {
  const page = await open(t);
  await page.press('section:SP202');
  await page.press('choice:SP202:keep');
  assert.equal(menuOf(page), null);
  assert.equal(page.timers.size, 0);
  assert.equal(page.focused(), 'section:SP202');
});

test('the section menu is worked with the keyboard', async (t) => {
  const page = await open(t);
  const at = () => page.focused().split(':')[2];
  await page.press('section:SP202');
  const [keep, any, one] = offered(page);
  await page.type('ArrowDown');
  assert.equal(at(), any);
  await page.type('End');
  assert.equal(at(), one);
  await page.type('ArrowDown');
  assert.equal(at(), keep, 'round the end');
  await page.type('ArrowUp');
  assert.equal(at(), one);
  await page.type('Home');
  assert.equal(at(), keep);
  await page.type('Escape');
  assert.equal(menuOf(page), null);
  assert.equal(page.focused(), 'section:SP202');
  await page.press('section:SP202');
  await page.type('Tab');
  assert.equal(menuOf(page), null, 'Tab leaves the menu');
  assert.deepEqual([...page.document.querySelectorAll('.stp-pop')], []);
});

test('one menu is open at a time, and a press outside closes it', async (t) => {
  const page = await open(t);
  await page.press('add:SP211');
  await page.press('section:SP211');
  await page.press('section:SP202');
  assert.equal(page.document.querySelectorAll('.stp-pop').length, 1);
  assert.equal(page.key('section:SP211').getAttribute('aria-expanded'), 'false');
  page.$('stpFacts').click();
  await settle();
  assert.equal(menuOf(page), null);
});

// ── the timetables ───────────────────────────────────────────────────────

/* A card as it reads: its name, its tags, and its facts. What is the same in all of them is on no
   card, and the hours of a class are in the week of the chosen one, and only there. */
function card(page, key) {
  const node = page.key(key);
  return [...node.querySelector('.stp-card-n').children, ...node.querySelector('.stp-card-x').children]
    .map((part) => page.text(part)).filter(Boolean).join(' | ');
}
const CARDS = AR ? [
  'SP211 M2 | المقترح | 4 أيام | تنتهي 14:15 | 3 تغييرات | 14 ساعة',
  'SP211 M1 | 4 أيام | تنتهي 14:15 | 3 تغييرات | 14 ساعة',
  'تبقى شُعبك كما هي | بدون SP212 | 4 أيام | تنتهي 11:45 | تغيير واحد | 11 ساعة | SP211 M1',
  'تبقى شُعبك كما هي | بدون SP212 | 4 أيام | تنتهي 11:45 | تغيير واحد | 11 ساعة | SP211 M2',
  'المسجّل الآن | 4 أيام | تنتهي 10:15',
] : [
  'SP211 M2 | Suggested | 4 days | ends 14:15 | 3 changes | 14 hours',
  'SP211 M1 | 4 days | ends 14:15 | 3 changes | 14 hours',
  'Your sections stay | Without SP212 | 4 days | ends 11:45 | 1 change | 11 hours | SP211 M1',
  'Your sections stay | Without SP212 | 4 days | ends 11:45 | 1 change | 11 hours | SP211 M2',
  'Registered now | 4 days | ends 10:15',
];

/* The small table beside the chosen week, line by line: a name, what it is there, and what it is now. */
const table = (page) => [...page.$('stpPane').querySelectorAll('.stp-cmp tr')].map((line) => [...line.cells].map((cell) => {
  const seen = cell.cloneNode(true);
  for (const hidden of seen.querySelectorAll('[hidden]')) hidden.remove();
  return clean(seen.textContent);
}));
const lineOf = (page, ...names) => table(page).find(([name]) => names.includes(name));

test('the timetables stand before the held week, the suggested one first', async (t) => {
  const page = await open(t);
  await build(page, 'add:SP211');
  const keys = [...page.$('stpTabs').children].map((node) => node.dataset.key);
  assert.deepEqual(keys, ['tab:0', 'tab:1', 'tab:2', 'tab:3', 'tab:held']);
  assert.deepEqual(keys.map((key) => card(page, key)), CARDS);
  assert.ok(keys.every((key) => !page.key(key).hidden), 'every one of them: the list scrolls where it has to');
  assert.equal(page.text(page.$('stpTimetablesTitle')), say('4 timetables fit your courses', '4 جداول تناسب مقرراتك'));
  // The small week has a column a day and a bar for every class on campus.
  const mini = page.key('tab:0').querySelector('.stp-mini');
  assert.equal(mini.getAttribute('aria-hidden'), 'true');
  assert.equal(mini.children.length, 5);
  const onCampus = page.now.alternatives[0].meetings.filter((meeting) => !meeting.online);
  assert.equal(mini.querySelectorAll('.wk-sw').length, onCampus.length);
});

test('no two cards read the same, and only one that is better in something is praised', async (t) => {
  const built = copy(REPLIES.built);
  const [one, two] = built.alternatives;
  built.alternatives = [one, two].map((option) => copy(option));
  const cards = async () => {
    const page = await open(t, { built });
    await build(page, 'add:SP211');
    return [0, 1].map((n) => page.text(page.key(`tab:${n}`)));
  };
  const [first, second] = await cards();
  assert.notEqual(first.replace(say('Suggested', 'المقترح'), ''), second);
  const praise = new RegExp(say('Fewest days|Fewest changes|Earliest finish', 'أقل أيام حضور|أقل تغيير|أبكر انتهاء'));
  for (const card of [first, second]) assert.doesNotMatch(card, praise, 'they are equal in all of it');
  built.alternatives[1].days_on_campus = 3;
  assert.match((await cards())[1], AR ? /أقل أيام حضور/ : /Fewest days/);
  assert.doesNotMatch((await cards())[0], praise);
  // A week is no lighter for lacking a course.
  built.alternatives[1].left_out = [{ course_code: 'SP212', reason: 'clash' }];
  assert.doesNotMatch((await cards())[1], praise);
});

/* Timetables that are all alike but for the sections of two courses. */
function alike(...pairs) {
  const built = copy(REPLIES.built);
  built.alternatives = pairs.map((sections) => {
    const option = copy(REPLIES.built.alternatives[0]);
    ['SP211', 'SP212'].forEach((code, i) => { option.courses.find((course) => course.course_code === code).section = sections[i]; });
    return option;
  });
  return built;
}

test('timetables that are alike in all else are named by as few sections as it takes to tell them apart', async (t) => {
  const page = await open(t, { built: alike(['M1', 'M1'], ['M2', 'M1'], ['M1', 'M2']) });
  await build(page, 'add:SP211');
  const names = [0, 1, 2].map((n) => page.text(page.key(`tab:${n}`).querySelector('.stp-card-n').firstChild));
  assert.deepEqual(names, [say('SP211 M1, SP212 M1', 'SP211 M1، SP212 M1'), 'SP211 M2', 'SP212 M2']);
  assert.equal(page.$('stpTabs').querySelector('.stp-card-x b'), null, 'the name says it, and nothing says it again');
});

test('a week with a class on every day is named by that only where nothing else tells it from the others', async (t) => {
  const name = async (built) => {
    const page = await open(t, { built });
    await build(page, 'add:SP211');
    return card(page, 'tab:0').split(' | ').slice(0, 2);
  };
  // One alone, and two with the very same sections: the days are its name, and not a fact as well.
  const days = [say('4 days on campus', '4 أيام حضور'), say('ends 14:15', 'تنتهي 14:15')];
  assert.deepEqual(await name(alike(['M1', 'M1'])), days);
  assert.deepEqual((await name(alike(['M1', 'M1'], ['M1', 'M1'])))[0], days[0]);
});

test('two that read the same beside a third say their sections under their facts', async (t) => {
  const built = alike(['M1', 'M1'], ['M2', 'M1'], ['M1', 'M1']);
  // The first two leave the same day free, and that is the name of both.
  for (const { meetings } of built.alternatives.slice(0, 2)) for (const meeting of meetings) if (meeting.day === 'MON') meeting.day = 'SUN';
  const page = await open(t, { built });
  await build(page, 'add:SP211');
  const named = [0, 1, 2].map((n) => page.text(page.key(`tab:${n}`).querySelector('.stp-card-x b')));
  assert.deepEqual(named, ['SP211 M1', 'SP211 M2', null]);
  const read = [0, 1, 2].map((n) => card(page, `tab:${n}`));
  assert.deepEqual(read.map((words) => words.split(' | ')[0]),
    AR ? ['الاثنين بلا محاضرات', 'الاثنين بلا محاضرات', '4 أيام حضور'] : ['Monday free', 'Monday free', '4 days on campus']);
  assert.equal(new Set(read).size, 3, read.join('\n'));
});

test('every timetable, the held week too, opens at the same hour, so no class moves with a tab', async (t) => {
  const built = copy(REPLIES.built);
  const at = (classes, start, end) => classes.forEach((item) => Object.assign(item, { start, end, online: false }));
  built.workspace.plan.held.forEach((course) => at(course.meetings, '13:00', '14:15'));
  built.alternatives.forEach((option, i) => at(option.meetings, i === 1 ? '10:30' : '12:00', '14:00'));
  const page = await open(t, { built });
  await build(page, 'add:SP211');
  for (const tab of ['tab:0', 'tab:1', 'tab:held']) {
    await page.press(tab);
    assert.equal(page.text(page.document.querySelector('#stpPane .wk-tm')), '10:00', tab);
  }
});

test('the tabs follow the reading direction on the keyboard', async (t) => {
  const page = await open(t);
  await build(page, 'add:SP211');
  const forward = AR ? 'ArrowLeft' : 'ArrowRight';
  const back = AR ? 'ArrowRight' : 'ArrowLeft';
  page.key('tab:0').focus();
  await page.type(forward);
  assert.equal(page.focused(), 'tab:1');
  assert.equal(page.key('tab:1').getAttribute('aria-selected'), 'true');
  await page.type(back);
  await page.type(back);
  assert.equal(page.focused(), 'tab:held', 'round the start');
  await page.type('Home');
  assert.equal(page.focused(), 'tab:0');
  // Beside the week they stand one under the other.
  await page.type('ArrowDown');
  assert.equal(page.focused(), 'tab:1');
  await page.type('ArrowUp');
  assert.equal(page.focused(), 'tab:0');
  await page.type('End');
  assert.equal(page.focused(), 'tab:held');
  const tabs = [...page.$('stpTabs').children];
  assert.deepEqual(tabs.map((node) => node.tabIndex), [-1, -1, -1, -1, 0], 'one stop for all of them');
  assert.equal(page.$('stpPane').getAttribute('aria-labelledby'), 'stpTab-held');
  assert.equal(page.$('stpPane').getAttribute('role'), 'tabpanel');
});

/* What a timetable changes, as it reads beside its week. */
const changesOf = (page) => [...page.$('stpPane').querySelectorAll('.stp-diff > li')].map((item) => [...item.children].map((node) => page.text(node)));

test('a timetable says what it changes and what it leaves out', async (t) => {
  const page = await open(t);
  await build(page, 'add:SP211');
  // A section that changes says where it was, and the arrow between has a word for a screen reader.
  assert.deepEqual(changesOf(page), AR ? [
    ['إضافة', 'SP211 M2', 'الاثنين، الأربعاء 10:30–11:45'],
    ['إضافة', 'SP212 M1', 'الاثنين، الأربعاء 09:00–10:15'],
    ['تغيير', 'SP202 M1 إلى M2', 'الاثنين، الأربعاء 09:00–10:15 إلى الاثنين، الأربعاء 13:00–14:15'],
  ] : [
    ['Add', 'SP211 M2', 'Mon, Wed 10:30–11:45'],
    ['Add', 'SP212 M1', 'Mon, Wed 09:00–10:15'],
    ['Change', 'SP202 M1 to M2', 'Mon, Wed 09:00–10:15 to Mon, Wed 13:00–14:15'],
  ]);
  assert.equal(page.$('stpPane').querySelector('.stp-left'), null);
  await page.press('tab:2');
  const [left] = page.$('stpPane').querySelectorAll('.stp-left > li');
  assert.deepEqual([...left.children].map((node) => page.text(node)), ['SP212', say('every section clashes with this week', 'كل شعبه تتعارض مع هذا الأسبوع')]);
  await page.press('tab:held');
  assert.deepEqual(changesOf(page), []);
  assert.equal(page.$('stpPane').querySelectorAll('.stp-cmp thead th').length, 1, 'nothing to compare it with');
  assert.equal(page.key('copy'), null, 'there is nothing to hand over');
});

test('one free day is named in full, several shortly, and none is said', async (t) => {
  const free = async (...days) => {
    const built = copy(REPLIES.built);
    const [option] = built.alternatives;
    option.meetings = days.map((day) => ({ ...option.meetings[0], day }));
    const page = await open(t, { built });
    await build(page, 'add:SP211');
    return lineOf(page, ...(AR ? ['يوم فارغ', 'أيام فارغة'] : ['Free day', 'Free days'])).slice(0, 2);
  };
  assert.deepEqual(await free('SUN', 'MON', 'TUE', 'WED'), AR ? ['يوم فارغ', 'الخميس'] : ['Free day', 'Thursday']);
  assert.deepEqual(await free('MON', 'WED'), AR ? ['أيام فارغة', 'الأحد، الثلاثاء، الخميس'] : ['Free days', 'Sun, Tue, Thu']);
  assert.deepEqual(await free('SUN', 'MON', 'TUE', 'WED', 'THU'), AR ? ['يوم فارغ', 'لا يوجد'] : ['Free day', 'None']);
});

test('a course taken out is a change too', async (t) => {
  const page = await open(t, { built: REPLIES.dropped });
  await build(page, 'add:SP212', 'drop:SP202');
  assert.deepEqual(changesOf(page).at(-1), [say('Drop', 'حذف'), 'SP202', say('Database Systems', 'نظم قواعد البيانات')]);
  assert.equal(page.text(page.$('stpBar').querySelector('strong')), say('2 changes', 'تغييران'));
  assert.equal(page.text(page.$('stpBar').querySelector('.stp-sum')), say('8 hours', '8 ساعات'));
  await page.press('copy');
  assert.match(page.copied[0].replace(/[\u2066\u2069]/g, ''), AR ? /\nحذف: SP202 نظم قواعد البيانات\n/ : /\nDrop: SP202 Database Systems\n/);
});

test('graduation is compared term by term, as an estimate', async (t) => {
  const page = await open(t);
  await build(page, 'add:SP211');
  assert.deepEqual(table(page), AR ? [
    ['', 'هذا الجدول', 'المسجّل'],
    ['أيام الحضور', '4 أيام', '4 أيام'],
    ['يوم فارغ', 'لا يوجد', 'لا يوجد'],
    ['تنتهي', '14:15', '10:15'],
    ['التخرّج', 'الفصل 1، 1449أبكر بفصلين', 'الفصل 1، 1450'],
    ['ساعات كل فصل'],
    ['الفصل 1، 1448', '14', '8'],
    ['الفصل 2، 1448', '6', '3'],
    ['الفصل 1، 1449', '8', '11'],
    ['الفصل 2، 1449', '', '3'],
    ['الفصل 1، 1450', '', '3'],
  ] : [
    ['', 'This timetable', 'Registered'],
    ['On campus', '4 days', '4 days'],
    ['Free day', 'None', 'None'],
    ['Ends', '14:15', '10:15'],
    ['Graduation', 'Term 1, 14492 terms sooner', 'Term 1, 1450'],
    ['Hours each term'],
    ['Term 1, 1448', '14', '8'],
    ['Term 2, 1448', '6', '3'],
    ['Term 1, 1449', '8', '11'],
    ['Term 2, 1449', '', '3'],
    ['Term 1, 1450', '', '3'],
  ]);
  // What it assumes stands behind the sign beside the word.
  const sign = page.key('sign:estimate');
  assert.match(page.text(page.$(sign.getAttribute('aria-describedby'))), AR ? /^تقدير يفترض/ : /^An estimate/);
});

test('a term of waiting says so, and after the last term nothing is written', async (t) => {
  const built = copy(REPLIES.built);
  const { by_term: terms } = built.alternatives[0].graduation;
  terms.splice(0, terms.length, ...Array.from({ length: 12 }, (_, i) => (
    { academic_year: 1448 + Math.floor(i / 2), term: 1 + (i % 2), credits: i === 4 ? 0 : 6 + i, waiting: i === 4 })));
  const page = await open(t, { built });
  await build(page, 'add:SP211');
  const each = table(page).slice(-12);
  assert.deepEqual(each[3].slice(0, 2), [say('Term 2, 1449', 'الفصل 2، 1449'), '9']);
  assert.equal(each[4][1], say('wait', 'انتظار'));
  assert.deepEqual(each[11], [say('Term 2, 1453', 'الفصل 2، 1453'), '17', ''], 'as registered it is over before that');
});

test('the week held now is shown and hidden by one press, and stays as the student left it', async (t) => {
  const page = await open(t);
  const seen = () => [!page.$('stpWeek').hidden, page.key('week').getAttribute('aria-expanded'), page.text(page.key('week'))];
  // Beside the courses only where the styles say there is room: nowhere, without them.
  const folded = [false, 'false', say('See my registered week', 'عرض أسبوعي المسجّل')];
  const unfolded = [true, 'true', say('Hide my registered week', 'إخفاء أسبوعي المسجّل')];
  assert.deepEqual(seen(), folded);
  assert.equal(page.key('week').getAttribute('aria-controls'), 'stpWeek');
  await page.press('week');
  assert.deepEqual(seen(), unfolded);
  assert.equal(page.focused(), 'week');
  await page.press('add:SP211');
  assert.deepEqual(seen(), unfolded, 'a choice leaves it as it was');
  await page.press('week');
  assert.deepEqual(seen(), folded);
});

test('a change ends the timetables on screen: they answered another question', async (t) => {
  const page = await open(t);
  await build(page, 'add:SP211');
  await page.press('step:courses');
  await page.press('drop:SP203');
  assert.equal(page.$('stpTabs').hidden, true);
  assert.equal(page.key('copy'), null);
  assert.equal(page.$('stpStepTimetables').disabled, true);
  assert.deepEqual(shownPart(page), ['stpCourses', 'stpGo']);
});

test('courses with no times on file, and two that overlap, are named under the week', async (t) => {
  const first = copy(REPLIES.start);
  const [one, two, three] = first.workspace.plan.held;
  one.meetings = [];
  two.meetings = [{ day: 'THU', start: '19:30', end: '20:00', online: false }];
  assert.equal(three.course_code, 'SP203');
  const page = await open(t, { first });
  const notes = [...page.$('stpPane').querySelectorAll('.wk-note')].map((node) => page.text(node));
  assert.deepEqual(notes, AR
    ? ['لا تتوفر في بياناتنا مواعيد لهذه المقررات: SP201.', 'يتعارض SP202 مع SP203 في جدولك كما هو الآن.']
    : ['No class times are on file for SP201.', 'SP202 and SP203 overlap in the timetable you have now.']);
});

// ── when there is no timetable ───────────────────────────────────────────

test('a build that finds nothing says why, and what would help', async (t) => {
  // Where the server did not look for a change of section, the advice is what there is to say.
  const built = copy(REPLIES.none);
  built.unplaced[0].ways = null;
  const page = await open(t, { built });
  await build(page, 'add:SP212');
  const box = page.$('stpOutcome');
  assert.equal(box.hidden, false);
  assert.equal(page.text(box), AR
    ? 'لا يوجد جدول يناسب هذه الاختيارات.لا يدخل SP212 في أي جدول: كل شعبه تتعارض مع مقرر يحتفظ بشعبته. يمكن السماح بأي شعبة لذلك المقرر.قد يوجد جدول مناسب إذا أمكن أن تتغيّر شُعبك.تجربة شُعب أخرى أيضًا'
    : 'No timetable fits these choices.SP212 is in no timetable: every section clashes with a course that keeps its section. Let that course take any section.A timetable may fit if your sections can change.Try other sections too');
  assert.deepEqual(shownPart(page), ['stpCourses', 'stpGo'], 'the courses stay open to be changed');
  assert.equal(page.focused(), 'stpOutcome', 'the keyboard goes where the answer is');
  assert.equal(page.text(page.$('stpStatus')), say('No timetable fits these choices.', 'لا يوجد جدول يناسب هذه الاختيارات.'));
  await page.press('drop:SP202');
  assert.equal(box.hidden, true, 'a change asks a new question');
});

test('each reason has its own words, and a section the student chose is said to be theirs', async (t) => {
  const words = async (why, fixed) => {
    const built = copy(REPLIES.none);
    built.unplaced[0].why = why;
    if (fixed) built.workspace.plan.added[0].fixed_section_id = 5;
    const page = await open(t, { built });
    await build(page, 'add:SP212');
    return page.text(page.$('stpOutcome').querySelectorAll('p')[1]);
  };
  const seen = [await words('limit'), await words('clash'), await words('clash', true), await words('no_section'), await words('together'), await words('')];
  assert.equal(seen[4], seen[5], 'a reason the page does not know is the general one');
  assert.equal(new Set(seen).size, 5);
  assert.match(seen[0], AR ? /طلب حذف مقرر/ : /Ask to drop a course/);
  assert.match(seen[2], AR ? /الشعبة المحددة له/ : /the section you chose/);
  for (const sentence of seen) assert.doesNotMatch(sentence, /undefined|null|\{|\}/);
});

test('a course refused before the build says what is missing', async (t) => {
  const built = copy(REPLIES.built);
  built.draft.requested.push({ course_code: 'SP301', course_name: '', fixed_section_id: null });
  built.workspace.plan.refused = [{ course_code: 'SP301', reason: 'PREREQUISITES', missing: ['SP201'] }];
  built.unplaced = [{ course_code: 'SP301', course_name: '', reason: '', why: 'together' }];
  const page = await open(t, { built });
  await build(page, 'add:SP211');
  assert.equal(page.text(page.$('stpOutcome')), say('SP301 is in no timetable: needs SP201 first', 'لا يدخل SP301 في أي جدول: يتطلب اجتياز SP201 أولًا'));
  assert.equal(page.$('stpTabs').hidden, false, 'the others still have their timetables');
});

test('timetables made before the registration changed are withdrawn, with the way on', async (t) => {
  const first = copy(REPLIES.built);
  first.draft.is_stale = true;
  first.alternatives = [];
  const page = await open(t, { first });
  assert.match(page.text(page.$('stpOutcome')), AR ? /تغيّر تسجيلك بعد إعداد هذه الجداول/ : /Your registration changed after these timetables were made/);
  assert.equal(page.$('stpShow').disabled, false);
  await page.press('show');
  assert.deepEqual(page.requests.map((request) => request.step), ['read', 'build']);
  assert.equal(page.$('stpOutcome').hidden, true);
});

test('a build that fails says so and can be asked again', async (t) => {
  let reply = { status: 500 };
  const page = await open(t, { answers: { build: () => reply } });
  await build(page, 'add:SP211');
  assert.deepEqual(page.toasts.map(([kind]) => kind), ['error']);
  assert.equal(page.$('stpShow').getAttribute('aria-busy'), 'false');
  assert.equal(page.focused(), 'show');
  reply = { status: 429, body: {}, wait: 61 };
  await page.press('show');
  assert.match(page.toasts[1][1], AR ? /يمكن المحاولة بعد دقيقتين/ : /try again in 2 minutes/);
  reply = null;
  await page.press('show');
  assert.equal(page.$('stpTabs').hidden, false);
});

// ── what would let a course in ───────────────────────────────────────────

const M1330 = [{ day: 'MON', start: '13:00', end: '14:15', online: false }, { day: 'WED', start: '13:00', end: '14:15', online: false }];
const TIMES = say('Mon, Wed 13:00–14:15', 'الاثنين، الأربعاء 13:00–14:15');
const SEATS = say('Only the university portal shows whether a section has a seat.', 'بوابة الجامعة وحدها تبيّن إن كان في الشعبة مقعد.');
const NO_WAY = say('No change of one or two sections makes room for it.', 'لا يكفي تغيير شعبة أو شعبتين لإفساح المجال له.');
const TRY = say('Try this change', 'تجربة هذا التغيير');

const change = (code, from, to, extra = {}) => ({
  course_code: code, from_section: from, section: to, section_id: 900, same_times: [], meetings: M1330, ...extra,
});
const WEEK_NOW = { days_on_campus: 3, earliest_start: '09:00', latest_end: '14:15', idle_minutes: 100 };
const aWay = (extra = {}) => ({ changes: [change('SP202', 'M1', 'M2')], moved: [], now: WEEK_NOW, after: WEEK_NOW, also: [], instead_of: [], ...extra });
const BEST = say(`It fits if you change SP202 from M1 to M2 (${TIMES}).`, `يمكن إدراجه إذا تغيّرت شعبة SP202 من M1 إلى M2 (${TIMES}).`);

/* The plan with SP212 in no timetable, and what the server found for it. */
function nowhere(ways, edit = () => {}) {
  const reply = copy(REPLIES.none);
  if (ways === undefined) delete reply.unplaced[0].ways; else reply.unplaced[0].ways = ways;
  edit(reply);
  return reply;
}
const box = (page) => page.$('stpOutcome');
// Each bears the name by which the week's own style lets the class times in it break like words.
const lines = (page, node = box(page)) => [...node.querySelectorAll('.stp-way > p.wk-said')].map((item) => page.text(item));
const times = (text, part) => text.split(part).length - 1;

/* Timetables that leave courses out: the side panel of the first one. */
function leftOut(courses, { unplaced = [], edit = () => {} } = {}) {
  const reply = copy(REPLIES.built);
  reply.alternatives[0].left_out = courses;
  reply.unplaced = unplaced;
  edit(reply);
  return reply;
}
const sidePanel = (page) => page.$('stpPane').querySelector('.stp-aside');
const items = (page) => [...page.$('stpPane').querySelectorAll('.stp-left > li')];

test('the way the server found is said under the reason, with a button and a word on seats', async (t) => {
  const found = REPLIES.none.unplaced[0].ways;
  assert.deepEqual(found[0].changes.map((item) => [item.course_code, item.from_section, item.section]), [['SP202', 'M1', 'M2']]);
  const page = await open(t, { first: REPLIES.none });
  const [why, line] = [...box(page).querySelectorAll('p')].slice(1);
  assert.equal(page.text(why), say('SP212 is in no timetable: every section clashes with a course that keeps its section.',
    'لا يدخل SP212 في أي جدول: كل شعبه تتعارض مع مقرر يحتفظ بشعبته.'));
  assert.ok(page.text(line).startsWith(BEST), page.text(line));
  const button = page.key('try:above:SP212:0');
  assert.equal(page.text(button), TRY);
  assert.equal(button.type, 'button');
  assert.equal(page.document.getElementById(button.getAttribute('aria-describedby')), line, 'read with the change it tries');
  assert.equal(times(page.text(box(page)), SEATS), 1);
  assert.equal(box(page).querySelector('details'), null, 'there is no other way');
});

test('one change or two, sections at the same times, and what else moves or fits', async (t) => {
  const said = async (way) => lines(await open(t, { first: nowhere([way]) }))[0];
  const two = aWay({ changes: [change('SP202', 'M1', 'M2'), change('SP201', 'M3', 'M4')] });
  assert.equal(await said(two), say(
    `It fits if you change SP202 from M1 to M2 (${TIMES}) and SP201 from M3 to M4 (${TIMES}).`,
    `يمكن إدراجه إذا تغيّرت شعبة SP202 من M1 إلى M2 (${TIMES}) وشعبة SP201 من M3 إلى M4 (${TIMES}).`));
  const same = (labels) => aWay({ changes: [change('SP202', 'M1', 'M2', { same_times: labels })] });
  for (const [labels, en, ar] of [
    [['M5'], 'M2, or M5', 'M2 أو M5'],
    [['M5', 'M6'], 'M2, or M5 or M6', 'M2 أو M5 أو M6'],
    [['M5', 'M6', 'M7'], 'M2, or M5, M6 or M7', 'M2 أو M5 أو M6 أو M7'],
  ]) {
    assert.equal(await said(same(labels)), say(
      `It fits if you change SP202 from M1 to ${en} at the same times (${TIMES}).`,
      `يمكن إدراجه إذا تغيّرت شعبة SP202 من M1 إلى ${ar} في المواعيد نفسها (${TIMES}).`));
  }
  const moved = [change('SP211', 'M1', 'M2'), change('SP203', 'M7', 'M8', { same_times: ['M9'] })];
  assert.equal(await said(aWay({ moved })), `${BEST} ${say(
    'SP211 is then in M2 instead of M1. SP203 is then in M8, or M9 at the same times, instead of M7.',
    'ويصبح SP211 حينها في الشعبة M2 بدلًا من M1. ويصبح SP203 حينها في الشعبة M8 أو M9 في المواعيد نفسها بدلًا من M7.')}`);
  for (const [also, en, ar] of [
    [['SP213'], 'SP213 fits then too.', 'SP213'],
    [['SP213', 'SP301'], 'SP213 and SP301 fit then too.', 'SP213 وSP301'],
    [['SP213', 'SP301', 'SP302'], 'SP213, SP301 and SP302 fit then too.', 'SP213، SP301 وSP302'],
  ]) {
    assert.equal(await said(aWay({ also })), `${BEST} ${say(en, `ويمكن حينها إدراج ${ar} أيضًا.`)}`);
  }
});

test('the courses that go for it are named: any one of several, or several at once', async (t) => {
  for (const [gone, en, ar] of [
    [[['SP213']], 'SP213', 'SP213'],
    [[['SP213'], ['SP301']], 'SP213 or SP301', 'SP213 أو SP301'],
    [[['SP213'], ['SP301'], ['SP302']], 'SP213, SP301 or SP302', 'SP213 أو SP301 أو SP302'],
    [[['SP213', 'SP301']], 'SP213 and SP301', 'SP213 وSP301'],
  ]) {
    const page = await open(t, { first: nowhere([aWay({ instead_of: gone })]) });
    assert.deepEqual(lines(page), [say(
      `It fits instead of ${en} if you change SP202 from M1 to M2 (${TIMES}).`,
      `يمكن إدراجه بدلًا من ${ar} إذا تغيّرت شعبة SP202 من M1 إلى M2 (${TIMES}).`)]);
  }
  // Each of several courses leaves another week, and the server says none.
  const page = await open(t, { first: nowhere([aWay({ instead_of: [['SP213'], ['SP301']], now: null, after: null, also: ['SP302'] })]) });
  assert.ok(lines(page)[0].endsWith(say('SP302 fits then too.', 'ويمكن حينها إدراج SP302 أيضًا.')), lines(page)[0]);
});

test('what the change does to the week is said only where it does something', async (t) => {
  const said = async (after) => {
    const way = aWay({ after: { ...WEEK_NOW, ...after } });
    return (lines(await open(t, { first: nowhere([way]) }))[0]).slice(BEST.length).trim();
  };
  const week = (en, ar) => say(`The week then has ${en}.`, `${ar}.`);
  assert.equal(await said({}), '');
  assert.equal(await said({ latest_end: '17:00', earliest_start: '08:00' }), '', 'only days and waiting are told');
  assert.equal(await said({ idle_minutes: 129 }), '', 'under half an hour more');
  assert.equal(await said({ idle_minutes: 71 }), '', 'under half an hour less');
  for (const [more, en, ar] of [
    [30, '30 min', '30 دقيقة'],
    [60, '1 h', 'ساعة'],
    [62, '1 h 2 min', 'ساعة ودقيقتين'],
    [120, '2 h', 'ساعتين'],
    [135, '2 h 15 min', 'ساعتين و15 دقيقة'],
    [330, '5 h 30 min', '5 ساعات و30 دقيقة'],
  ]) {
    assert.equal(await said({ idle_minutes: 100 + more }), week(`${en} more waiting between classes`, `ويزيد الانتظار بين المحاضرات بمقدار ${ar}`));
  }
  assert.equal(await said({ idle_minutes: 70 }), week('30 min less waiting between classes', 'ويقلّ الانتظار بين المحاضرات بمقدار 30 دقيقة'));
  assert.equal(await said({ days_on_campus: 2 }), week('1 day less on campus', 'وينقص من أيام الحضور يوم واحد'));
  assert.equal(await said({ days_on_campus: 5 }), week('2 days more on campus', 'ويزيد على أيام الحضور يومان'));
  assert.equal(await said({ days_on_campus: 0 }), week('3 days less on campus', 'وينقص من أيام الحضور 3 أيام'));
  assert.equal(await said({ days_on_campus: 4, idle_minutes: 55 }), week(
    '1 day more on campus and 45 min less waiting between classes',
    'ويزيد على أيام الحضور يوم واحد، ويقلّ الانتظار بين المحاضرات بمقدار 45 دقيقة'));
});

test('a way not looked for says nothing, and none found is said', async (t) => {
  for (const ways of [null, undefined]) {
    const page = await open(t, { first: nowhere(ways) });
    assert.equal(box(page).querySelector('.stp-ways'), null);
    assert.ok(!page.text(box(page)).includes(NO_WAY));
    assert.ok(!page.text(box(page)).includes(SEATS));
    const side = await open(t, { first: leftOut([{ course_code: 'SP213', reason: 'clash', ways }]) });
    assert.equal(sidePanel(side).querySelector('.stp-ways'), null);
    assert.ok(!side.text(sidePanel(side)).includes(SEATS));
  }
  const page = await open(t, { first: nowhere([]) });
  assert.equal(page.text(box(page).querySelector('.stp-ways')), NO_WAY);
  assert.equal(box(page).querySelector('[data-key^="try:"]'), null);
  assert.ok(!page.text(box(page)).includes(SEATS), 'nothing is offered, so no seat is in question');
  const side = await open(t, { first: leftOut([{ course_code: 'SP213', reason: 'clash', ways: [] }]) });
  assert.ok(side.text(items(side)[0]).endsWith(NO_WAY));
  assert.ok(!side.text(sidePanel(side)).includes(SEATS));
});

test('the advice to let a course move is for when nothing better is known', async (t) => {
  for (const [fixed, reason, advice] of [
    [false, say('every section clashes with a course that keeps its section.', 'كل شعبه تتعارض مع مقرر يحتفظ بشعبته.'),
      say('Let that course take any section.', 'يمكن السماح بأي شعبة لذلك المقرر.')],
    [true, say('the section you chose clashes with a course that keeps its section.', 'الشعبة المحددة له تتعارض مع مقرر يحتفظ بشعبته.'),
      say('Choose any section.', 'يمكن السماح بأي شعبة.')],
  ]) {
    const why = async (ways) => {
      const first = nowhere(ways, (reply) => {
        reply.unplaced[0].why = 'clash';
        if (fixed) reply.workspace.plan.added[0].fixed_section_id = 5;
      });
      const page = await open(t, { first });
      return page.text(box(page).querySelector('.stp-why'));
    };
    const start = say('SP212 is in no timetable: ', 'لا يدخل SP212 في أي جدول: ');
    assert.equal(await why(null), `${start}${reason} ${advice}`);
    assert.equal(await why(undefined), `${start}${reason} ${advice}`);
    // That no change of the others helps is said of the section that was chosen. Another may do.
    assert.equal(await why([]), `${start}${reason}${fixed ? ` ${advice}` : ''}`);
    assert.equal(await why([aWay()]), `${start}${reason}`);
  }
});

test('a course can have one way above the timetables and another beside the one that leaves it out', async (t) => {
  const beside = [aWay({ changes: [change('SP201', 'M1', 'M9')] }), aWay({ changes: [change('SP201', 'M1', 'M8')] })];
  const page = await open(t, {
    first: leftOut([
      { course_code: 'SP212', reason: 'clash', ways: beside },
      { course_code: 'SP213', reason: 'clash', ways: null },
      { course_code: 'SP301', reason: 'clash', ways: [aWay()] },
    ], {
      unplaced: [{ course_code: 'SP212', course_name: '', reason: '', why: 'clash', ways: [aWay(), aWay({ changes: [change('SP202', 'M1', 'M6')] })] }],
    }),
  });
  for (const [key, node, section] of [
    ['try:above:SP212:0', box(page), 'M2'],
    ['try:above:SP212:1', box(page), 'M6'],
    ['try:beside:SP212:0', sidePanel(page), 'M9'],
    ['try:beside:SP212:1', sidePanel(page), 'M8'],
  ]) {
    const button = page.key(key);
    assert.ok(node.contains(button), key);
    const read = page.document.getElementById(button.getAttribute('aria-describedby'));
    assert.ok(node.contains(read) && page.text(read).includes(section), `${key} is read with its own change`);
  }
  const [, second, third] = items(page);
  assert.equal(second.querySelector('.stp-ways'), null, 'the server gave it none');
  assert.equal(lines(page, third).length, 1);
  assert.equal(times(page.text(box(page)), SEATS), 1);
  assert.equal(times(page.text(sidePanel(page)), SEATS), 1, 'once for the box, not once for each course');
  // Opening the others of one leaves those of the other as they are.
  const folds = () => [box(page), sidePanel(page)].map((node) => node.querySelector('details').open);
  const heard = new Promise((resolve) => box(page).querySelector('details').addEventListener('toggle', resolve, { once: true }));
  box(page).querySelector('details').open = true;
  await heard;
  page.window.dispatchEvent(Object.assign(new page.window.Event('pageshow'), { persisted: true }));
  await settle();
  assert.deepEqual(folds(), [true, false]);
  // With nothing offered beside it, the panel has no word on seats.
  const alone = await open(t, { first: leftOut([{ course_code: 'SP213', reason: 'clash', ways: null }]) });
  assert.equal(times(alone.text(sidePanel(alone)), SEATS), 0);
});

test('each timetable says what is so beside it', async (t) => {
  const page = await open(t, {
    first: leftOut([{ course_code: 'SP213', reason: 'clash', ways: null }], {
      unplaced: [{ course_code: 'SP213', course_name: '', reason: '', why: 'clash', ways: [aWay({ instead_of: [['SP211']] })] }],
      edit: (reply) => {
        const other = copy(reply.alternatives[0]);
        Object.assign(other, { key: 'other', left_out: [{ course_code: 'SP213', reason: 'clash', ways: [aWay()] }] });
        reply.alternatives = [reply.alternatives[0], other];
      },
    }),
  });
  assert.equal(items(page)[0].querySelector('.stp-ways'), null);
  await page.press('tab:1');
  assert.ok(lines(page, items(page)[0])[0].startsWith(BEST));
  assert.equal(times(page.text(sidePanel(page)), SEATS), 1);
});

test('while no seat is known the courses say who knows, and no section says anything', async (t) => {
  const page = await open(t);
  assert.equal(page.text(page.$('stpSeats')), SEATS);
  assert.equal(page.$('stpSeatsSign').hidden, false, 'behind the sign beside the list');
  await page.press('section:SP202');
  await page.press('add:SP212');
  assert.doesNotMatch(['stpPlan', 'stpAvailable', 'stpAsk'].map((id) => page.text(page.$(id))).join(' '), AR ? /مقعد|مقاعد|ممتلئة/ : /seat|full/);
  await build(page);
  assert.equal(page.$('stpCourses').hidden, true, 'the courses are a step back');
  await page.press('tab:0');
  assert.equal(page.key('sign:seats'), null, 'nothing there speaks of seats');
  // Nothing is said of sections where there are none.
  const none = copy(REPLIES.start);
  for (const course of none.workspace.catalog) course.sections = [];
  assert.equal((await open(t, { first: none })).$('stpSeatsSign').hidden, true);
});

test('two courses in no timetable share one word on seats', async (t) => {
  const first = nowhere([aWay()], (reply) => {
    reply.unplaced.push({ course_code: 'SP213', course_name: '', reason: '', why: 'clash', ways: [aWay()] });
  });
  const page = await open(t, { first });
  assert.equal(lines(page).length, 2);
  assert.equal(times(page.text(box(page)), SEATS), 1);
});

test('a forecast is changed by nobody: the way says where the course would be', async (t) => {
  const way = aWay({
    changes: [change('SP202', 'M1', 'M2', { same_times: ['M5'] }), change('SP201', 'M3', 'M4')],
    moved: [change('SP203', 'M7', 'M8')],
  });
  const first = leftOut([{ course_code: 'SP213', reason: 'clash', ways: [way] }], {
    edit: (reply) => { reply.workspace.timetable_kind = 'EXPECTED_PLAN'; },
  });
  const page = await open(t, { first });
  const [line] = lines(page, items(page)[0]);
  assert.equal(line, say(
    `It fits if SP202 is in M2, or M5 at the same times, instead of the expected M1 (${TIMES}) and SP201 is in M4 instead of the expected M3 (${TIMES}). SP203 is then in M8 instead of M7.`,
    `يمكن إدراجه إذا كان SP202 في الشعبة M2 أو M5 في المواعيد نفسها بدلًا من M1 المتوقعة (${TIMES}) وكان SP201 في الشعبة M4 بدلًا من M3 المتوقعة (${TIMES}). ويصبح SP203 حينها في الشعبة M8 بدلًا من M7.`));
  assert.doesNotMatch(page.text(items(page)[0]), AR ? /تغيّرت|المسجّل|مسجّل|شعبتك/ : /you change|registered|your section/i);
});

const THREE = [
  aWay(),
  aWay({ changes: [change('SP202', 'M1', 'M6', { section_id: 906 })] }),
  aWay({ changes: [change('SP201', 'M1', 'M7', { section_id: 907 })] }),
];

test('the other ways are folded away, each with its line and its button', async (t) => {
  for (const [ways, summary] of [[THREE.slice(0, 2), say('1 other way', 'طريقة أخرى')], [THREE, say('2 other ways', 'طريقتان أخريان')]]) {
    const page = await open(t, { first: nowhere(ways) });
    const details = box(page).querySelector('details');
    assert.equal(details.open, false);
    assert.equal(page.text(details.querySelector('summary')), summary);
    assert.equal(details.querySelectorAll('.stp-way').length, ways.length - 1);
    assert.equal(details.contains(page.key('try:above:SP212:0')), false, 'the best way is in sight');
    ways.forEach((way, i) => {
      const button = page.key(`try:above:SP212:${i}`);
      assert.equal(details.contains(button), i > 0);
      const line = page.document.getElementById(button.getAttribute('aria-describedby'));
      assert.ok(page.text(line).includes(way.changes[0].section), `way ${i}`);
    });
    assert.equal(times(page.text(box(page)), SEATS), 1);
  }
});

test('a redraw folds nothing the student opened, and keeps the keyboard', async (t) => {
  const reply = copy(REPLIES.built);
  reply.unplaced = [{ course_code: 'SP212', course_name: '', reason: '', why: 'clash', ways: THREE }];
  const page = await open(t, { first: reply });
  const summary = () => box(page).querySelector('summary');
  // The page hears of it from the event, which the browser fires a moment later.
  const unfold = async (open) => {
    const details = summary().parentElement;
    // No event comes where nothing changes, and the wait for one would never end.
    assert.notEqual(details.open, open);
    const heard = new Promise((resolve) => details.addEventListener('toggle', resolve, { once: true }));
    details.open = open;
    await heard;
  };
  await unfold(true);
  for (const key of ['ways:above:SP212', 'try:above:SP212:1']) {
    const before = page.key(key);
    before.focus();
    // Coming back with the Back button reads the plan and draws it all again.
    page.window.dispatchEvent(Object.assign(new page.window.Event('pageshow'), { persisted: true }));
    await settle();
    assert.notEqual(page.key(key), before, 'drawn again');
    assert.equal(summary().parentElement.open, true);
    assert.equal(page.focused(), key);
  }
  await unfold(false);
  page.window.dispatchEvent(Object.assign(new page.window.Event('pageshow'), { persisted: true }));
  await settle();
  assert.equal(summary().parentElement.open, false, 'folded stays folded');
});

const builds = (page) => page.requests.filter((request) => request.step === 'build').map((request) => request.body);

test('trying a way fixes its sections, says so and makes the timetables again at once', async (t) => {
  const reply = held();
  const two = aWay({ changes: [change('SP202', 'M1', 'M2', { section_id: 902 }), change('SP201', 'M1', 'M4', { section_id: 904 })], moved: [change('SP211', 'M1', 'M2', { section_id: 911 })] });
  const page = await open(t, { first: nowhere([two]), answers: { build: async () => { await reply.promise; return null; } } });
  await page.press('try:above:SP212:0');
  assert.deepEqual(page.requests.map((request) => request.step), ['read', 'edit', 'build']);
  assert.deepEqual(page.saves(), [{
    course_codes: ['SP212'], fixed_sections: { SP202: 902, SP201: 904 }, open_courses: [], dropped_courses: [], keep_current_sections: true,
  }], 'the courses the student holds, and no other');
  assert.deepEqual(page.toasts, [['info', say('Section of SP202: Only M2. Section of SP201: Only M4.', 'شعبة SP202: M2 فقط. شعبة SP201: M4 فقط.')]]);
  assert.deepEqual(builds(page), [{ with_course: 'SP212' }], 'those with the course it was tried for first');
  assert.equal(page.focused(), 'show', 'the button has gone; the keyboard waits on the one that is at work');
  assert.equal(page.$('stpShow').getAttribute('aria-busy'), 'true');
  reply.release();
  await settle();
  assert.equal(page.$('stpTabs').hidden, false);
  assert.equal(page.focused(), 'stpTimetablesTitle');
  assert.equal(page.timers.size, 0, 'nothing is left to save');
});

test('another way tries its own sections', async (t) => {
  const page = await open(t, { first: nowhere(THREE) });
  await page.press('try:above:SP212:2');
  assert.deepEqual(page.saves()[0].fixed_sections, { SP201: 907 });
});

test('a way beside a timetable is tried the same way, over a section chosen before', async (t) => {
  const first = leftOut([{ course_code: 'SP213', reason: 'clash', ways: [aWay({ changes: [change('SP202', 'M1', 'M2', { section_id: 902 })] })] }], {
    edit: (reply) => { Object.assign(reply.workspace.plan.held.find((row) => row.course_code === 'SP202'), { choice: 'any' }); },
  });
  const page = await open(t, { first });
  await page.press('try:beside:SP213:0');
  assert.deepEqual(page.requests.map((request) => request.step), ['read', 'edit', 'build']);
  assert.deepEqual(page.saves()[0].fixed_sections, { SP202: 902 });
  assert.deepEqual(page.saves()[0].open_courses, [], 'fixed, so no longer open to any section');
  assert.deepEqual(builds(page), [{ with_course: 'SP213' }]);
});

test('the course a way was tried for is asked for until something else is chosen', async (t) => {
  let refusals = 1;
  const page = await open(t, {
    first: nowhere([aWay({ changes: [change('SP202', 'M1', 'M2', { section_id: 902 })] })]),
    answers: { build: () => { refusals -= 1; return refusals < 0 ? null : { status: 429, body: {}, wait: 60 }; } },
  });
  await page.press('try:above:SP212:0');
  await page.press('show');
  assert.deepEqual(builds(page), [{ with_course: 'SP212' }, { with_course: 'SP212' }], 'too many at once: asked again a little later');
  await page.press('step:courses');
  await page.press('drop:SP203');
  await page.press('show');
  assert.deepEqual(builds(page).at(-1), {});
});

test('a plan read again from the server asks for no course in particular', async (t) => {
  const page = await open(t, { first: nowhere([aWay()]), answers: { build: () => ({ status: 409, body: {} }) } });
  await page.press('try:above:SP212:0');
  await page.press('show');
  assert.deepEqual(builds(page), [{ with_course: 'SP212' }, {}]);
});

test('while timetables are being made a try does nothing', async (t) => {
  const reply = held();
  const first = copy(REPLIES.built);
  first.unplaced = [{ course_code: 'SP212', course_name: '', reason: '', why: 'clash', ways: [aWay()] }];
  const page = await open(t, { first, answers: { build: async () => { await reply.promise; return null; } } });
  await page.press('step:courses');
  await page.press('show');
  const asked = page.requests.length;
  await page.press('try:above:SP212:0');
  assert.equal(page.requests.length, asked);
  assert.deepEqual(page.toasts, []);
  assert.equal(box(page).hidden, false, 'nothing was changed');
  reply.release();
  await settle();
  assert.equal(page.requests.length, asked);
  assert.deepEqual(page.saves(), []);
});

test('a plan that has ended offers no try', async (t) => {
  const page = await open(t, { first: nowhere([aWay()]), answers: { build: () => ({ status: 410, body: {} }) } });
  assert.equal(page.key('try:above:SP212:0').disabled, false);
  await page.press('show');
  assert.equal(page.key('try:above:SP212:0').disabled, true);
});

// ── the list for the advisor ─────────────────────────────────────────────

test('the list is copied as plain text, and says it registers nothing', async (t) => {
  const page = await open(t);
  await build(page, 'add:SP211');
  await page.press('copy');
  assert.equal(page.toasts.at(-1)[0], 'success');
  const lines = page.copied[0].replace(/[\u2066\u2069]/g, '').split('\n');
  assert.deepEqual(lines, AR ? [
    'الجدول المقترح للفصل 1، 1448', '',
    'إضافة: SP211 الخوارزميات 2، الشعبة M2، الاثنين، الأربعاء 10:30–11:45',
    'إضافة: SP212 الإحصاء، الشعبة M1، الاثنين، الأربعاء 09:00–10:15',
    'تغيير الشعبة: SP202 نظم قواعد البيانات، من M1 إلى M2، الاثنين، الأربعاء 13:00–14:15',
    'يبقى كما هو: SP201 M1، SP203 M1', '',
    'هذه قائمة للمراجعة فقط، ولا تسجّل أي مقرر.',
  ] : [
    'Proposed timetable for Term 1, 1448', '',
    'Add: SP211 Algorithms II, section M2, Mon, Wed 10:30–11:45',
    'Add: SP212 Statistics, section M1, Mon, Wed 09:00–10:15',
    'Change section: SP202 Database Systems, from M1 to M2, Mon, Wed 13:00–14:15',
    'Stays the same: SP201 M1, SP203 M1', '',
    'This list is for checking only. It registers nothing.',
  ]);
});

test('without a clipboard the list is there to select', async (t) => {
  const page = await open(t, { clipboard: false });
  await build(page, 'add:SP211');
  await page.press('copy');
  await page.press('copy');
  const areas = page.$('stpPane').querySelectorAll('textarea');
  assert.equal(areas.length, 1);
  assert.match(areas[0].value, /SP211/);
  assert.equal(areas[0].readOnly, true);
  assert.equal(page.document.activeElement, areas[0]);
  assert.equal(areas[0].selectionEnd - areas[0].selectionStart, areas[0].value.length);
});

// ── the words ────────────────────────────────────────────────────────────

test('every count is a sentence, also for none, one, two and a hundred', async (t) => {
  const page = await open(t, { expose: true });
  const { N } = page.window.words;
  for (const [name, count] of Object.entries(N)) {
    for (const n of [0, 1, 2, 3, 9, 10, 11, 21, 100, 103]) {
      const words = count(n);
      assert.ok(words && !/undefined|NaN|null/.test(words), `${name}(${n}): ${words}`);
    }
  }
  assert.deepEqual([0, 1, 2, 3, 10, 11, 100, 103].map(N.courses), AR
    ? ['0 مقررات', 'مقرر واحد', 'مقرران', '3 مقررات', '10 مقررات', '11 مقررًا', '100 مقررًا', '103 مقررات']
    : ['0 courses', '1 course', '2 courses', '3 courses', '10 courses', '11 courses', '100 courses', '103 courses']);
  assert.deepEqual([1, 2, 3, 11, 99, 100, 102, 103].map(N.seats), AR
    ? ['مقعد شاغر واحد', 'مقعدان شاغران', '3 مقاعد شاغرة', '11 مقعدًا شاغرًا', '99 مقعدًا شاغرًا', '100 مقعد شاغر', '102 مقعد شاغر', '103 مقاعد شاغرة']
    : ['1 free seat', '2 free seats', '3 free seats', '11 free seats', '99 free seats', '100 free seats', '102 free seats', '103 free seats']);
  assert.deepEqual([1, 2, 3, 11].map(N.allFull), AR
    ? ['شعبة واحدة وهي ممتلئة', 'شعبتان وكلتاهما ممتلئة', '3 شعب وكلها ممتلئة', '11 شعبة وكلها ممتلئة']
    : ['1 section, full', '2 sections, both full', '3 sections, all full', '11 sections, all full']);
});

test('both languages say the same things, and neither speaks to a man or promises a registration', async (t) => {
  // Both tables from the source: the page builds only the one it needs.
  const [, arabic, english] = /const T = AR \? (\{[\s\S]*?\n {2}\}) : (\{[\s\S]*?\n {2}\});/.exec(PAGE);
  const flat = (table, prefix = '') => Object.entries(table).flatMap(([key, value]) => (
    typeof value === 'object' ? flat(value, `${prefix}${key}.`) : [[prefix + key, typeof value === 'function' ? value(5) : value]]));
  // What is said of the running term, then beside it what is said of the next one.
  const both = (table) => Object.fromEntries([['', (running) => running], ['later: ', (running, later) => later]]
    .flatMap(([prefix, ofTerm]) => flat(vm.runInNewContext(`(${table})`, { ofTerm }), prefix)));
  const words = { ar: both(arabic), en: both(english) };
  assert.deepEqual(Object.keys(words.ar), Object.keys(words.en));
  const slots = (text) => (text.match(/\{\w+\}/g) || []).sort();
  for (const key of Object.keys(words.en)) {
    assert.deepEqual(slots(words.ar[key]), slots(words.en[key]), key);
  }
  const page = await open(t);
  const shown = Object.values(words.ar).concat(AR ? [page.text(page.$('stpRoot'))] : []);
  // «يُرجى» or «يمكن…» speaks to everyone; a bare command speaks to a man.
  const commands = /(^|[\s«(])(اختر|أضف|اضغط|احذف|ابدأ|انسخ|حدّد|حدد|راجع|جرّب|جرب|اعرض|غيّر|حاول|سجّل|ابنِ|افتح|أرسل|اكتب|تأكد|انتظر)(?=[\s.،»):]|$)/;
  for (const text of shown) assert.doesNotMatch(text, commands);
  for (const text of Object.values(words.en)) {
    assert.doesNotMatch(text, /\b(we registered|has been registered|enrol|successfully|oops|please note)\b/i);
    assert.doesNotMatch(text, /[\u2013\u2014]/, text);
  }
});

// ── sending it to the advisor ────────────────────────────────────────────

const suite = (own) => (name, fn) => { if (process.env.STP_SUITE === own) test(`${own}: ${name}`, fn); };
const sending = suite('send');
const sendBar = (page) => page.$('stpBar');
/* Whether an expected week can be asked for as it is. */
const canAsk = (page) => !page.$('stpGo').hidden && !page.key('ask').hidden;

const ADDED = ['add:SP211', 'add:SP212'];
const dialog = (page) => page.$('stpSend');
const go = (page) => page.$('stpSendGo');
/* What the box says went wrong, without the link that may stand after it. */
function said(page) {
  if (page.$('stpSendError').hidden) return '';
  const line = page.$('stpSendError').querySelector('div').cloneNode(true);
  for (const way of line.querySelectorAll('a')) way.remove();
  return clean(line.textContent);
}
const link = (node) => node.querySelector('a');
/* Each change as it is listed: what is asked, the course with its section, its name and its times. */
const rows = (page) => [...page.$('stpSendWhat').querySelectorAll('.stp-diff > li')].map((item) => [...item.children].map((node) => page.text(node)));
const codesAsked = (page) => rows(page).map(([, course]) => course.split(' ')[0]);
/* And under them, in a line each, what is not among the changes. */
const keptLines = (page) => [...page.$('stpSendWhat').querySelectorAll('.stp-kept')].map((node) => page.text(node));
const checks = (page) => (page.$('stpSendChecks').hidden ? [] : [...page.$('stpSendChecks').children].map((node) => page.text(node)));
/* What is left of a part of the page once codes, sections, times and numbers are taken out. */
const ownWords = (node) => {
  const rest = node.cloneNode(true);
  for (const run of rest.querySelectorAll('bdi[dir=ltr]')) run.remove();
  return rest.textContent;
};
/* The page's own words, read from the script that draws them. */
const wordsOf = async (t) => (await open(t, { expose: true })).window.words;
/* What a press of Escape does to a modal dialog. */
async function escape(page) {
  const event = new page.window.Event('cancel', { cancelable: true });
  dialog(page).dispatchEvent(event);
  if (!event.defaultPrevented) dialog(page).close();
  await settle();
}
async function click(page, id) { page.$(id).click(); await settle(); }
/* The page with timetables on it and the box open on one of them. */
async function atTheBox(t, options = {}, tab = 0) {
  const page = await open(t, options);
  await build(page, ...ADDED);
  if (tab) await page.press(`tab:${tab}`);
  await page.press('send');
  return page;
}
async function pressSend(page) { go(page).focus(); go(page).click(); await settle(); }
/* A sentence about whoever answers this student, as the page they are on says it. */
const about = (page, sentence) => sentence.replace('{who}', page.$('stpRoot').dataset.who);
const WITHIN = say('14 hours, the limit is 19', '14 ساعة، والحد الأعلى 19');
const answering = (reply) => ({ send: () => copy(reply) });
const TO = (hash) => ({ status: 201, body: { reference: 'TTR-2026-00001', url: hash } });

sending('the button of a timetable opens the box, and nothing is sent until Send is pressed', async (t) => {
  const T = (await wordsOf(t)).T;
  const page = await open(t);
  await build(page, ...ADDED);
  assert.equal(dialog(page).open, false);
  await page.press('copy');
  assert.equal(dialog(page).open, false);
  assert.equal(page.text(page.key('send')), T.review);
  await page.press('send');
  assert.equal(dialog(page).open, true);
  assert.equal(page.modals(), 1, 'opened as a modal box, so the browser keeps the keyboard in it');
  assert.equal(page.sends().length, 0);
  assert.equal(said(page), '');
  assert.equal(go(page).getAttribute('aria-disabled'), 'false');
});

sending('the box lists each change with what is held now and what is asked, and what stays', async (t) => {
  const { T } = await wordsOf(t);
  const page = await atTheBox(t);
  assert.deepEqual(rows(page), AR ? [
    ['إضافة', 'SP211 M2', 'الخوارزميات 2', 'الاثنين، الأربعاء 10:30–11:45'],
    ['إضافة', 'SP212 M1', 'الإحصاء', 'الاثنين، الأربعاء 09:00–10:15'],
    ['تغيير', 'SP202 M1 إلى M2', 'نظم قواعد البيانات', 'الاثنين، الأربعاء 09:00–10:15 إلى الاثنين، الأربعاء 13:00–14:15'],
  ] : [
    ['Add', 'SP211 M2', 'Algorithms II', 'Mon, Wed 10:30–11:45'],
    ['Add', 'SP212 M1', 'Statistics', 'Mon, Wed 09:00–10:15'],
    ['Change', 'SP202 M1 to M2', 'Database Systems', 'Mon, Wed 09:00–10:15 to Mon, Wed 13:00–14:15'],
  ]);
  assert.deepEqual(keptLines(page), [say('Stays the same: SP201 M1, SP203 M1', 'يبقى كما هو: SP201 M1، SP203 M1')]);
  assert.deepEqual(checks(page), [T.passedAll, T.noClash, WITHIN]);
  if (AR) {
    assert.doesNotMatch(ownWords(dialog(page)), /[A-Za-z]/, 'no English on an Arabic box');
  }
});

sending('the box vouches only for what is so: prerequisites passed, no clash, within the limit', async (t) => {
  const { T } = await wordsOf(t);
  const lines = [T.passedAll, T.noClash, WITHIN];
  const without = async (line, change) => {
    const built = copy(REPLIES.built);
    change(built.alternatives[0], built.workspace);
    const page = await atTheBox(t, { built });
    assert.deepEqual(checks(page), lines.filter((other) => other !== line));
  };
  await without(T.passedAll, (option, space) => { space.catalog.find((row) => row.course_code === 'SP211').prerequisites_passed = false; });
  // A class with no time on file, and one laid over another: neither is free of clashes.
  await without(lines[1], (option) => { option.meetings = option.meetings.filter((meeting) => meeting.course_code !== 'SP212'); });
  await without(lines[1], (option) => {
    Object.assign(option.meetings.find((meeting) => meeting.course_code === 'SP212'), { day: 'SUN', start: '09:00', end: '10:15' });
  });
  await without(lines[2], (option) => { option.credit_hours = 22; });
});

sending('a course to drop is listed by its name', async (t) => {
  const page = await open(t, { built: REPLIES.dropped });
  await build(page, 'add:SP212', 'drop:SP202');
  await page.press('send');
  assert.deepEqual(rows(page).at(-1), [say('Drop', 'حذف'), 'SP202', say('Database Systems', 'نظم قواعد البيانات')]);
});

sending('a timetable that asks for no change in the portal has no Send', async (t) => {
  const built = copy(REPLIES.built);
  for (const option of built.alternatives) {
    option.courses = option.courses.filter((course) => ['SP201', 'SP202', 'SP203'].includes(course.course_code));
    for (const course of option.courses) course.change = 'same';
    option.dropped = [];
  }
  const page = await open(t, { built });
  await build(page, ...ADDED);
  assert.ok(page.key('copy'));
  assert.equal(page.key('send'), null);
});

sending('Cancel, the close button and Escape leave without sending or reading again', async (t) => {
  const page = await atTheBox(t);
  const before = page.requests.length;
  for (const leave of [() => click(page, 'stpSendCancel'), () => click(page, 'stpSendClose'), () => escape(page)]) {
    await leave();
    assert.equal(dialog(page).open, false);
    await page.press('send');
    assert.equal(dialog(page).open, true);
  }
  assert.equal(page.requests.length, before);
  for (const id of ['stpSendCancel', 'stpSendClose']) assert.equal(page.$(id).type, 'button', `${id} must not send`);
});

sending('one press is one request, with the timetable shown, its version and the note', async (t) => {
  const { T } = await wordsOf(t);
  const reply = held();
  const page = await atTheBox(t, { answers: { send: () => reply.promise } }, 1);
  page.$('stpSendNote').value = 'Sundays are hard for me.';
  const label = page.text(go(page));
  await pressSend(page);
  await pressSend(page);
  page.$('stpSendForm').requestSubmit();
  await settle();
  assert.equal(page.sends().length, 1);
  const [send] = page.sends();
  assert.deepEqual(send.body, { option: REPLIES.built.alternatives[1].key, version: REPLIES.built.draft.version, note: 'Sundays are hard for me.' });
  assert.notEqual(REPLIES.built.alternatives[1].key, REPLIES.built.alternatives[0].key);
  assert.ok(send.headers['X-CSRFToken']);
  assert.equal(send.headers['Content-Type'], 'application/json');
  assert.equal(go(page).getAttribute('aria-disabled'), 'true');
  assert.equal(go(page).disabled, false, 'disabling it would take the keyboard away from it');
  assert.equal(page.document.activeElement, go(page));
  assert.equal(page.text(go(page)), T.sending);
  await click(page, 'stpSendCancel');
  await click(page, 'stpSendClose');
  await escape(page);
  assert.equal(dialog(page).open, true, 'the box does not close under a send');
  reply.release(TO('#/student/timetable-requests/TTR-2026-00001/'));
  await settle();
  assert.equal(page.window.location.hash, '#/student/timetable-requests/TTR-2026-00001/', 'where the reply says');
  await pressSend(page);
  assert.equal(page.sends().length, 1, 'nothing more while the next page opens');
  assert.notEqual(label, T.sending);
});

sending('a taken request leaves for the address the server gave', async (t) => {
  const page = await atTheBox(t, { answers: answering(REPLIES.send.sent) });
  await pressSend(page);
  assert.match(REPLIES.send.sent.body.url, /^\/student\/timetable-requests\/TTR-/);
  assert.equal(page.navigations(), 1);
});

for (const [name, code] of [
  ['already_open', 'ALREADY_OPEN'], ['plan_changed', 'PLAN_CHANGED'], ['registration_changed', 'REGISTRATION_CHANGED'],
  ['section_changed', 'SECTION_CHANGED'], ['not_accepting', 'NOT_ACCEPTING'],
]) {
  sending(`${code} is said in the box, ends it, and the plan is read again when it closes`, async (t) => {
    const { T } = await wordsOf(t);
    const refusal = REPLIES.send[name];
    assert.equal(refusal.body.code, code);
    const page = await atTheBox(t, { answers: answering(refusal) });
    await pressSend(page);
    assert.equal(dialog(page).open, true);
    assert.equal(said(page), clean(refusal.body.error));
    assert.equal(page.$('stpSendError').getAttribute('role'), 'alert');
    if (code === 'ALREADY_OPEN') {
      assert.equal(link(page.$('stpSendError')).getAttribute('href'), refusal.body.url);
      assert.equal(page.text(link(page.$('stpSendError'))), T.seeRequest);
    } else assert.equal(link(page.$('stpSendError')), null);
    assert.equal(go(page).getAttribute('aria-disabled'), 'true');
    await pressSend(page);
    assert.equal(page.sends().length, 1);
    const reads = () => page.requests.filter((request) => request.step === 'read').length;
    assert.equal(reads(), 1);
    await escape(page);
    assert.equal(dialog(page).open, false);
    assert.equal(reads(), 2);
  });
}

sending('what the server said is read even when Escape has closed the box while it sent', async (t) => {
  const { T } = await wordsOf(t);
  const refusal = REPLIES.send.section_changed;
  for (const [answer, words] of [[copy(refusal), clean(refusal.body.error)], ['lost', T.sendFailed.replace('{kept}', T.keptBoth)]]) {
    const reply = held();
    const page = await atTheBox(t, { answers: { send: () => reply.promise } });
    page.$('stpSendNote').value = 'kept';
    await pressSend(page);
    // A browser lets a page refuse one Escape. A second closes the box, whatever the page says.
    dialog(page).close();
    await settle();
    assert.equal(dialog(page).open, false);
    reply.release(answer);
    await settle();
    assert.equal(dialog(page).open, true);
    assert.equal(page.modals(), 2, 'as a modal box again');
    assert.equal(said(page), words);
    assert.equal(page.$('stpSendNote').value, 'kept');
  }
});

sending('a timetable that was taken opens its page, and the box Escape closed stays closed', async (t) => {
  const reply = held();
  const page = await atTheBox(t, { answers: { send: () => reply.promise } });
  await pressSend(page);
  dialog(page).close();
  await settle();
  reply.release(TO('#sent'));
  await settle();
  assert.equal(page.window.location.hash, '#sent');
  assert.deepEqual([dialog(page).open, page.modals()], [false, 1]);
});

for (const [name, code] of [['rate_limited', 'RATE_LIMITED'], ['too_long', 'BODY_TOO_LONG']]) {
  sending(`${code} is said, and the same box can send again`, async (t) => {
    const replies = [REPLIES.send[name], TO('#sent')];
    assert.equal(replies[0].body.code, code);
    const page = await atTheBox(t, { answers: { send: () => copy(replies.shift()) } });
    page.$('stpSendNote').value = 'kept';
    await pressSend(page);
    assert.equal(said(page), clean(REPLIES.send[name].body.error));
    assert.equal(go(page).getAttribute('aria-disabled'), 'false');
    await pressSend(page);
    assert.equal(page.sends().length, 2);
    assert.equal(page.sends()[1].body.note, 'kept');
    assert.equal(said(page), '');
    assert.equal(page.window.location.hash, '#sent');
  });
}

sending('a lost connection, and a reply with no code, are said and can be tried again', async (t) => {
  const { T, N } = await wordsOf(t);
  const replies = ['lost', 'lost', { status: 500 }, { status: 429, body: {}, wait: 90 }, TO('#sent')];
  const page = await atTheBox(t, { answers: { send: () => replies.shift() } });
  // It says what is not lost, and only that: there is no note yet.
  await pressSend(page);
  assert.equal(said(page), say('It could not be sent. Your timetable is kept here. Please try again.', 'تعذّر الإرسال. جدولك محفوظ هنا. يُرجى المحاولة مرة أخرى.'));
  page.$('stpSendNote').value = 'kept';
  const failed = say('It could not be sent. Your timetable and your note are kept here. Please try again.', 'تعذّر الإرسال. جدولك ورسالتك محفوظان هنا. يُرجى المحاولة مرة أخرى.');
  for (const words of [failed, failed, T.sendTooMany.replace('{n}', N.minutes(2))]) {
    await pressSend(page);
    assert.equal(said(page), words);
    assert.equal(go(page).getAttribute('aria-disabled'), 'false');
    assert.equal(dialog(page).open, true);
    assert.equal(page.$('stpSendNote').value, 'kept');
  }
  await click(page, 'stpSendCancel');
  assert.equal(page.requests.filter((request) => request.step === 'read').length, 1);
  await page.press('send');
  assert.equal(said(page), '', 'the box opens clean');
  await pressSend(page);
  assert.equal(page.window.location.hash, '#sent');
});

/* Behind the box the page says the same, with the way to go on, and has nothing left to send. */
function ended(page, words) {
  assert.equal(page.$('stpNotice').hidden, false);
  assert.equal(page.text(page.$('stpNotice').querySelector('p')), words);
  assert.equal(link(page.$('stpNotice')).getAttribute('href'), START);
  assert.equal(page.key('send'), null);
  assert.equal(page.requests.at(-1).step, 'send', 'nothing is read again');
}

for (const [name, reply] of [
  ['a plan that is over', () => REPLIES.send.expired],
  ['a plan that is gone', () => ({ status: 404 })],
]) {
  sending(`${name} closes the box, says where to go and takes Send away`, async (t) => {
    const { T } = await wordsOf(t);
    const page = await atTheBox(t, { answers: { send: () => reply() } });
    await pressSend(page);
    assert.equal(dialog(page).open, false);
    ended(page, T.expired);
  });
}

/* All that the tab of the browser keeps, for the next page that opens in it. */
const inTheTab = ({ window: { sessionStorage: store } }) => Object.fromEntries(Array.from({ length: store.length }, (_, i) => [store.key(i), store.getItem(store.key(i))]));
const unsent = (page) => [...page.$('stpUnsent').querySelectorAll('p, li')].map((node) => page.text(node));

for (const [name, reply] of [
  ['a session that ended', () => SIGN_IN_PAGE],
  ['a 403', () => ({ status: 403, body: {} })],
]) {
  sending(`after ${name} the box says that nothing was sent and what is kept, and has it again after the sign-in`, async (t) => {
    const { T } = await wordsOf(t);
    const page = await atTheBox(t, { answers: { send: () => reply() } }, 1);
    const note = 'Sundays are hard for me.';
    page.$('stpSendNote').value = note;
    await pressSend(page);
    assert.equal(dialog(page).open, true);
    assert.equal(page.text(page.$('stpSendTitle')), say('Nothing was sent', 'لم يُرسل شيء'));
    assert.deepEqual(unsent(page), AR ? ['انتهت جلستك.', 'جدولك محفوظ', 'رسالتك محفوظة'] : ['You were signed out.', 'Your timetable is saved', 'Your note is saved']);
    assert.equal(dialog(page).dataset.face, 'unsent', 'the styles put it in the place of the rest');
    const signIn = page.$('stpSignIn');
    assert.deepEqual([signIn.hidden, signIn.getAttribute('href'), page.focused()], [false, START, 'stpSignIn']);
    await click(page, 'stpSendClose');
    assert.equal(dialog(page).open, false);
    ended(page, T.signedOut);

    // The same tab after the sign-in: the same timetable, the same note, and Send is theirs to press.
    const kept = inTheTab(page);
    const back = await open(t, { first: REPLIES.built, kept, answers: answering(TO('#sent')) });
    assert.equal(dialog(back).open, true);
    assert.equal(back.key('tab:1').getAttribute('aria-selected'), 'true');
    assert.equal(back.$('stpSendNote').value, note);
    assert.equal(back.sends().length, 0);
    assert.deepEqual(inTheTab(back), {}, 'it is for once');
    await pressSend(back);
    assert.deepEqual([back.sends()[0].body.option, back.sends()[0].body.note], [REPLIES.built.alternatives[1].key, note]);

    // Where that timetable is no longer among them, the note waits in the box that the student opens.
    const other = copy(REPLIES.built);
    other.alternatives.splice(1, 1);
    const changed = await open(t, { first: other, kept });
    assert.equal(dialog(changed).open, false);
    await changed.press('send');
    assert.equal(changed.$('stpSendNote').value, note);
  });
}

sending('without a note the box does not say that one is kept', async (t) => {
  const page = await atTheBox(t, { answers: { send: () => SIGN_IN_PAGE } });
  await pressSend(page);
  assert.deepEqual(unsent(page), AR ? ['انتهت جلستك.', 'جدولك محفوظ'] : ['You were signed out.', 'Your timetable is saved']);
});

sending('coming back with the Back button closes the box and reads the plan again', async (t) => {
  const page = await atTheBox(t, { answers: { send: () => TO('#sent') } });
  await pressSend(page);
  page.window.dispatchEvent(Object.assign(new page.window.Event('pageshow'), { persisted: true }));
  await settle();
  assert.equal(dialog(page).open, false);
  assert.equal(page.requests.at(-1).step, 'read');
  await build(page);
  await page.press('send');
  assert.equal(go(page).getAttribute('aria-disabled'), 'false');
});

/* A plan as the server answers once a request is in some state. */
const inState = (name) => ({
  first: REPLIES.reads[name],
  built: { ...REPLIES.built, request: REPLIES.reads[name].request },
});

for (const [name, open_] of [['submitted', true], ['question', true], ['finished', false]]) {
  sending(`the strip says where a ${name} request stands, and Send is offered only when it is not open`, async (t) => {
    const { T } = await wordsOf(t);
    const page = await open(t, inState(name));
    const { latest } = REPLIES.reads[name].request;
    const strip = page.$('stpRequest');
    assert.equal(latest.open, open_);
    assert.equal(strip.hidden, false);
    assert.equal(page.text(strip.querySelector('.page-note-title')), latest.title);
    assert.ok(page.text(strip).includes(latest.reference));
    assert.equal(page.text(strip).includes(T.oneAtATime), open_);
    assert.equal(link(strip).getAttribute('href'), latest.url);
    if (AR) assert.doesNotMatch(ownWords(strip), /[A-Za-z]/);
    await build(page);
    assert.ok(page.key('copy'));
    assert.equal(page.key('send') === null, open_);
    assert.equal(strip.hidden, false, 'it stays above the timetables too');
    assert.equal(link(sendBar(page)), null, 'so that the bar does not say it again');
  });
}

sending('once nothing can be sent any more, an open request does not say that another one can be', async (t) => {
  const { T } = await wordsOf(t);
  const state = copy(inState('submitted'));
  for (const reply of Object.values(state)) reply.request.accepting = false;
  const page = await open(t, state);
  const { latest } = state.first.request;
  await build(page);
  assert.equal(link(page.$('stpRequest')).getAttribute('href'), latest.url);
  for (const place of [page.$('stpRequest'), sendBar(page)]) assert.ok(!page.text(place).includes(T.oneAtATime));
});

sending('a request the student has closed and read leaves no strip', async (t) => {
  const page = await open(t, inState('closed'));
  assert.equal(REPLIES.reads.closed.request.latest.status, 'CLOSED');
  assert.equal(page.$('stpRequest').hidden, true);
  await build(page);
  assert.ok(page.key('send'));
});

sending('while sending is closed no Send is offered', async (t) => {
  assert.equal(REPLIES.reads.shut.request.accepting, false);
  const page = await open(t, inState('shut'));
  await build(page);
  assert.ok(page.key('copy'));
  assert.equal(page.key('send'), null);
  await page.press('tab:held');
  assert.equal(sendBar(page).hidden, true);
});

sending('with requests switched off there is no box, no strip and no button', async (t) => {
  const { off } = REPLIES;
  assert.equal(off.start.request, null);
  const page = await open(t, { html: off.html, first: off.start, built: off.built });
  assert.equal(page.$('stpSend'), null);
  assert.equal(page.$('stpRequest').hidden, true);
  await build(page, ...ADDED);
  assert.ok(page.key('copy'));
  assert.equal(page.key('send'), null);
});

sending('the registered week has nothing to send, and says which to pick', async (t) => {
  const { T } = await wordsOf(t);
  const page = await open(t);
  assert.equal(canAsk(page), false, 'a registered timetable is not asked for');
  await build(page, ...ADDED);
  await page.press('tab:held');
  assert.equal(page.key('send'), null);
  assert.equal(page.$('stpRoot').dataset.who, say('your advisor', 'مرشدك'));
  assert.ok(page.text(sendBar(page)).includes(about(page, T.heldBarNote)));
});

/* The student whose term holds only a forecast. */
const forecast = (name, extra = {}) => {
  const data = REPLIES[name];
  return { html: data.html, first: data.start, built: data.built, ...extra };
};

sending('an expected timetable can be sent as it is: every course is to be registered', async (t) => {
  const { T } = await wordsOf(t);
  const data = REPLIES.expected_week;
  const page = await open(t, forecast('expected_week', { answers: answering(data.sent) }));
  assert.equal(data.sent.status, 201);
  const bar = page.$('stpGo');
  assert.equal(canAsk(page), true);
  assert.equal(page.$('stpShow').hidden, true, 'one thing to do at a time');
  assert.ok(page.text(bar).includes(T.expectedBar));
  assert.equal(page.$('stpRoot').dataset.who, say('the department', 'القسم'), 'no advisor can see this student');
  assert.ok(page.text(bar).includes(about(page, T.expectedBarNote)));
  assert.equal(dialog(page).open, false);
  await page.press('ask');
  assert.deepEqual(page.requests.map((request) => request.step), ['read', 'build'], 'what is sent is a timetable the server made');
  assert.equal(dialog(page).open, true);
  assert.equal(page.sends().length, 0);
  assert.deepEqual(codesAsked(page), ['SP201', 'SP202', 'SP203']);
  assert.deepEqual(rows(page).map((row) => row[0]), [T.kindAdd, T.kindAdd, T.kindAdd]);
  assert.deepEqual(keptLines(page), [], 'nothing stays as it is: none of them is registered');
  await pressSend(page);
  assert.deepEqual(page.sends()[0].body, { option: data.option, version: data.built.draft.version, note: '' });
});

sending('the bar of an expected timetable goes once the student changes a course', async (t) => {
  const page = await open(t, forecast('expected_week'));
  assert.equal(canAsk(page), true);
  await page.press('add:SP211');
  assert.equal(canAsk(page), false);
  assert.equal(page.$('stpShow').hidden, false);
});

sending('a press that could not make the timetable opens no box', async (t) => {
  const page = await open(t, forecast('expected_week', { answers: { build: () => ({ status: 500 }) } }));
  await page.press('ask');
  assert.equal(dialog(page).open, false);
  assert.deepEqual(page.toasts.map(([kind]) => kind), ['error']);
});

sending('pressed twice it makes one timetable, and no box opens if meanwhile one was sent elsewhere', async (t) => {
  const reply = held();
  const page = await open(t, forecast('expected_week', { answers: { build: () => reply.promise } }));
  const ask = page.key('ask');
  ask.click();
  await settle();
  ask.click();
  await settle();
  assert.equal(page.requests.filter((request) => request.step === 'build').length, 1);
  // Another window has sent a timetable since the page was read.
  reply.release({ status: 200, body: { ...REPLIES.expected_week.built, request: REPLIES.reads.submitted.request } });
  await settle();
  assert.equal(dialog(page).open, false);
  assert.equal(page.$('stpRequest').hidden, false);
  assert.equal(page.key('send'), null);
});

sending('an expected course left out is said so, and is not asked to be dropped', async (t) => {
  const { T } = await wordsOf(t);
  const data = REPLIES.expected_week;
  const page = await open(t, forecast('expected_week', { built: data.without }));
  await build(page, 'drop:SP203');
  await page.press('send');
  assert.deepEqual(codesAsked(page), ['SP201', 'SP202']);
  assert.ok(rows(page).every((row) => row[0] === T.kindAdd));
  assert.deepEqual(keptLines(page), [T.expectedOut.replace('{list}', 'SP203')]);
});

sending('above the week stand the expected courses that stay: they are part of the request', async (t) => {
  const { T } = await wordsOf(t);
  const [opening] = T.expectedToo.split('{');
  const data = REPLIES.expected_week;
  const line = (page) => [...page.$('stpPane').querySelectorAll('.stp-note p')].map((node) => page.text(node)).filter((words) => words.startsWith(opening.trim()));
  const page = await open(t, forecast('expected_week', { built: data.without }));
  await build(page, 'drop:SP203');
  assert.deepEqual(line(page), [T.expectedToo.replace('{list}', say('SP201 M1, SP202 M1', 'SP201 M1، SP202 M1'))]);
  // One in another section than expected is a change, and counted as one.
  const moved = copy(data.without);
  moved.alternatives[0].courses.find((course) => course.course_code === 'SP202').change = 'moved';
  const other = await open(t, forecast('expected_week', { built: moved }));
  await build(other, 'drop:SP203');
  assert.deepEqual(line(other), [T.expectedToo.replace('{list}', 'SP201 M1')]);
  // Where nothing can be sent it would be about nothing, and what is registered is not asked for.
  const shut = copy(data.without);
  shut.request.accepting = false;
  const closed = await open(t, forecast('expected_week', { built: shut }));
  await build(closed, 'drop:SP203');
  assert.deepEqual(line(closed), []);
  const registered = await open(t);
  await build(registered, ...ADDED);
  assert.deepEqual(line(registered), []);
});

/* An expected timetable with a course the student may not take: SP302 needs SP211, never passed. */
const notWith = ({ T, say: put, plain }, why) => plain(put(T.notWith, { c: 'SP302', why }));

sending('an expected course the student may not take: the plan and the page say why, and nothing can be sent', async (t) => {
  const words = await wordsOf(t);
  const { T } = words;
  const data = REPLIES.unmet;
  assert.equal(data.sent.body.code, 'COURSE_NOT_OPEN', 'the server refuses this very timetable');
  const needs = T.needs.replace('{list}', 'SP211');
  const page = await open(t, forecast('unmet'));
  assert.ok(page.text(page.row('stpPlan', 'SP302')).includes(needs));
  assert.ok(!page.text(page.row('stpPlan', 'SP201')).includes(needs));
  const notice = (from) => from.text(from.$('stpPane').querySelector('.stp-note')) || '';
  assert.equal(canAsk(page), false);
  assert.ok(page.text(page.$('stpOutcome')).includes(notWith(words, needs)));
  assert.ok(!page.text(page.$('stpGo')).includes(about(page, T.expectedBarNote)), 'nobody could register it as it is');
  // Among timetables that hold it, it is the same; without the course there is nothing to say.
  await build(page, 'section:SP202', 'choice:SP202:any');
  assert.ok(notice(page).includes(notWith(words, needs)));
  assert.equal(page.$('stpOutcome').hidden, true, 'and in one place');
  assert.ok(page.text(sendBar(page)).includes(T.notAsItIs), 'the bar says why there is no button');
  assert.equal(page.key('send'), null);
  assert.ok(!notice(page).includes(T.expectedToo.split('{')[0].trim()), 'there is no request to be part of');
  assert.ok(page.key('copy'));
  const without = await open(t, forecast('unmet', { built: data.without }));
  await build(without, 'drop:SP302');
  assert.ok(!notice(without).includes('SP302'));
  await without.press('send');
  assert.deepEqual(codesAsked(without), ['SP201', 'SP202']);
  assert.ok(checks(without).includes(T.passedAll));
});

sending('an expected course passed since is not asked for either, and a registered one is never doubted', async (t) => {
  const words = await wordsOf(t);
  const passed = copy(REPLIES.unmet);
  const row = (data, code) => data.workspace.catalog.find((course) => course.course_code === code);
  Object.assign(row(passed.start, 'SP302'), { passed: true, missing_prerequisites: [] });
  const page = await open(t, { html: passed.html, first: passed.start, built: passed.built });
  assert.equal(canAsk(page), false);
  assert.ok(page.text(page.$('stpOutcome')).includes(notWith(words, words.T.passedBefore)));
  assert.ok(page.text(page.row('stpPlan', 'SP302')).includes(words.T.passedBefore));

  // Taken again for a better grade, or registered by the department in spite of a prerequisite.
  const registered = copy(REPLIES.start);
  for (const course of registered.workspace.catalog) Object.assign(course, { passed: true, missing_prerequisites: ['SP999'] });
  const other = await open(t, { first: registered });
  assert.ok(!other.text(other.$('stpPlan')).includes('SP999'));
  assert.ok(!other.text(other.$('stpPlan')).includes(words.T.passedBefore));
});

sending('while sending is not possible the bar does not say what keeps a course from it', async (t) => {
  const { T } = await wordsOf(t);
  const data = copy(REPLIES.unmet);
  data.built.request.accepting = false;
  const page = await open(t, { html: data.html, first: data.start, built: data.built });
  await build(page, 'section:SP202', 'choice:SP202:any');
  assert.equal(page.key('send'), null);
  assert.ok(!page.text(sendBar(page)).includes(T.needs.replace('{list}', 'SP211')));
});

sending('a prerequisite that is only being taken is not said to be passed', async (t) => {
  const { T } = await wordsOf(t);
  const page = await open(t, forecast('later'));
  await build(page, 'add:SP301');
  await page.press('send');
  assert.ok(codesAsked(page).includes('SP301'));
  assert.ok(!checks(page).includes(T.passedAll));
  assert.ok(checks(page).includes(T.noClash));
});

sending('the version sent is that of the timetable the box shows', async (t) => {
  const reply = held();
  let builds = 0;
  const build_ = () => { builds += 1; return builds === 1 ? null : reply.promise; };
  const page = await open(t, { answers: { build: build_, ...answering(REPLIES.send.plan_changed) } });
  await build(page, ...ADDED);
  // Another window changes the plan. Here the student asks for the same timetables again, and
  // while they are being made opens the box on one still on screen.
  await page.press('show');
  const read = page.now.draft.version;
  await page.press('send');
  assert.equal(dialog(page).open, true);
  reply.release({ status: 200, body: REPLIES.other_window });
  await settle();
  assert.notEqual(REPLIES.other_window.draft.version, read);
  await pressSend(page);
  assert.deepEqual(page.sends().map((send) => send.body.version), [read]);
});

// ── the free seats ───────────────────────────────────────────────────────

const seating = suite('seats');

const DAY = (page) => page.now.workspace.seats_said;
const SEATS_ON = (page) => say(`Free seats as the college's page showed them on ${DAY(page)}. The university portal decides.`,
  `المقاعد الشاغرة كما ظهرت في صفحة الكلية بتاريخ ${DAY(page)}، والمرجع هو بوابة الجامعة.`);
const AT_1030 = say('Mon, Wed 10:30–11:45', 'الاثنين، الأربعاء 10:30–11:45');
const AT_NINE = say('Mon, Wed 09:00–10:15', 'الاثنين، الأربعاء 09:00–10:15');
const SUNDAY_1030 = say('Sun, Tue 10:30–11:45', 'الأحد، الثلاثاء 10:30–11:45');
const IS_FULL = say('full', 'ممتلئة');
const ONE_SEAT = say('1 free seat', 'مقعد شاغر واحد');
const FOUR_SEATS = say('4 free seats', '4 مقاعد شاغرة');
const INEED = say('I need this course', 'أحتاج هذا المقرر');
/* What is said of a course under its name, where there is something to say. */
const meta = (page, id, code) => [...page.row(id, code).querySelectorAll('.stp-m > *')].map((node) => page.text(node));
const HELD_M1 = say('3 hours, section M1', '3 ساعات، الشعبة M1');
const COMMA = say(', ', '، ');
const menu = (page) => [...menuOf(page).children].map((node) => page.text(node.querySelector('small')));
const sectionId = (page, code, label) => page.now.workspace.catalog.find((row) => row.course_code === code).sections.find((section) => section.label === label).id;

seating('a course with no seat left leads to where the student says that they need it', async (t) => {
  const page = await open(t);
  const { needs } = page.now.workspace;
  assert.deepEqual(Object.keys(needs), ['SP212', 'SP213'], 'one is full and one has no section');
  const link = (part) => [...part.querySelectorAll('a:is(.stp-need, .stp-add)')].map((node) => [page.text(node), node.getAttribute('href'), node.getAttribute('aria-label')]);
  const to = (code, name, words = INEED) => [[words, `/student/courses/${code}/#cdNeed`, `${words}: ${code} ${name}`]];
  const STATISTICS = say('Statistics', 'الإحصاء');
  // In the list it is what the row is for; to add the course all the same is said beside it.
  assert.deepEqual(link(page.row('stpAvailable', 'SP212')), to('SP212', STATISTICS, say('Ask for a seat', 'طلب مقعد')));
  assert.equal(page.text(page.key('add:SP212')), say('Add it anyway', 'إضافته مع ذلك'));
  assert.deepEqual(page.codes('stpAvailable'), ['SP211', 'SP212'], 'what has a seat comes first');
  const other = await open(t);
  await other.press('add:SP212');
  assert.equal(other.focused(), 'add:SP211', 'the keyboard goes to what is left in the list');
  assert.deepEqual(link(page.row('stpAvailable', 'SP211')), [], 'it has a seat');
  await page.press('blocked');
  // The Arabic name comes with the sections, and there is none.
  assert.deepEqual(link(page.$('stpBlocked')), to('SP213', 'Ethics'), 'and not where something is to be passed first');
  // It stays with the course in the plan, and where no timetable can hold it.
  await build(page, 'add:SP212');
  assert.deepEqual(link(page.$('stpOutcome')), to('SP212', STATISTICS));
  await page.press('step:courses');
  assert.deepEqual(link(page.row('stpPlan', 'SP212')), to('SP212', STATISTICS));

  const first = copy(REPLIES.start);
  first.workspace.needs.SP212.said = true;
  first.workspace.needs.SP212.label = say('You said that you need it', 'وصلت إفادتك بالحاجة إليه');
  const after = await open(t, { first });
  assert.deepEqual(link(after.row('stpAvailable', 'SP212')), to('SP212', STATISTICS, first.workspace.needs.SP212.label));
  // Of an expected course too: a forecast is no seat.
  const expected = copy(REPLIES.expected);
  expected.workspace.needs.SP201 = { label: INEED, url: '/student/courses/SP201/#cdNeed' };
  assert.equal(link((await open(t, { first: expected })).row('stpPlan', 'SP201')).length, 1);
});

seating('the list says how many seats a course has, or that none is left', async (t) => {
  const page = await open(t);
  assert.equal(meta(page, 'stpAvailable', 'SP211')[0], say('3 hours, 2 sections, 1 free seat', '3 ساعات، شعبتان، مقعد شاغر واحد'));
  assert.equal(meta(page, 'stpAvailable', 'SP212')[0], say('3 hours, 1 section, full, next in your plan', '3 ساعات، شعبة واحدة وهي ممتلئة، التالي في خطتك الدراسية'));
  assert.equal(page.text(page.$('stpSeats')), SEATS_ON(page));
  await build(page, 'add:SP211');
  assert.equal(page.$('stpCourses').contains(page.$('stpSeats')), true, 'with the courses it speaks of');

  const first = copy(REPLIES.start);
  const both = first.workspace.catalog.find((row) => row.course_code === 'SP211').sections;
  Object.assign(both[1], { free: 0, full: true });
  assert.equal(meta(await open(t, { first }), 'stpAvailable', 'SP211')[0], say('3 hours, 2 sections, both full', '3 ساعات، شعبتان وكلتاهما ممتلئة'));
  // Of one of them nothing is known: then no sum is told, and not that all are full.
  Object.assign(both[1], { free: null, full: false });
  assert.equal(meta(await open(t, { first }), 'stpAvailable', 'SP211')[0], say('3 hours, 2 sections', '3 ساعات، شعبتان'));
});

seating('a section is chosen by when it meets and its seats, and of the student\'s own seat nothing is said', async (t) => {
  const page = await open(t);
  await page.press('add:SP211');
  await page.press('section:SP211');
  assert.deepEqual(menu(page), [
    say('The timetables pick the one that fits best, and none that is full', 'تُجرَّب الشعب كلها عدا الممتلئة ويُختار الأنسب'),
    `${SUNDAY_1030} · ${IS_FULL}`,
    `${AT_1030} · ${ONE_SEAT}`,
  ]);
  await page.press('section:SP202');
  // M1 is full, and they are in it.
  assert.deepEqual([menu(page)[0], menu(page)[2]], [AT_NINE, `${TIMES} · ${FOUR_SEATS}`]);
  assert.doesNotMatch(page.text(page.row('stpPlan', 'SP201')), new RegExp(IS_FULL));
});

seating('a course expected in two sections has the seats of the fuller one, if both are known', async (t) => {
  const first = copy(REPLIES.start);
  const held = first.workspace.plan.held.find((course) => course.course_code === 'SP202');
  const both = first.workspace.catalog.find((row) => row.course_code === 'SP202').sections;
  Object.assign(held, { registered: false, section_ids: both.map((section) => section.id) });
  const said = [];
  for (const free of [[1, 4], [4, 1], [null, 4], [4, null]]) {
    both.forEach((section, i) => Object.assign(section, { free: free[i], full: false }));
    said.push(meta(await open(t, { first }), 'stpPlan', 'SP202')[0].endsWith(COMMA + ONE_SEAT));
  }
  assert.deepEqual(said, [true, true, false, false]);
  // Nothing at all, and not the seats of the other; so too where one of them is not in the list.
  const SEATS = /seat|مقعد|مقاعد/;
  let page = await open(t, { first });
  assert.doesNotMatch(page.text(page.row('stpPlan', 'SP202')), SEATS);
  held.section_ids[1] = 9999;
  page = await open(t, { first });
  assert.doesNotMatch(page.text(page.row('stpPlan', 'SP202')), SEATS);
  await page.press('section:SP202');
  assert.deepEqual([both[0].free, menu(page)[0]], [4, AT_NINE]);
  // One without a seat is enough to know that there is none.
  Object.assign(both[0], { free: 0, full: true });
  assert.ok(meta(await open(t, { first }), 'stpPlan', 'SP202')[0].endsWith(COMMA + IS_FULL));
});

seating('the plan says when a course meets, and its seats, once its section is sure', async (t) => {
  const page = await open(t);
  await page.press('add:SP212');
  const NEW = say('New', 'جديد');
  assert.deepEqual(meta(page, 'stpPlan', 'SP212'), [`${HELD_M1}${COMMA}${AT_NINE} · ${IS_FULL}`, NEW, INEED], 'it has one section');
  await page.press('add:SP211');
  assert.deepEqual(meta(page, 'stpPlan', 'SP211'), [say('3 hours, any section', '3 ساعات، أي شعبة'), NEW], 'it may be in either');
  await page.press('section:SP211');
  await page.press(`choice:SP211:${sectionId(page, 'SP211', 'M2')}`);
  assert.deepEqual(meta(page, 'stpPlan', 'SP211'), [say('3 hours', '3 ساعات'), say('Only M2', 'M2 فقط'), `${AT_1030} · ${ONE_SEAT}`, NEW]);
  await page.press('section:SP202');
  await page.press(`choice:SP202:${sectionId(page, 'SP202', 'M2')}`);
  assert.equal(meta(page, 'stpPlan', 'SP202').at(-1), `${TIMES} · ${FOUR_SEATS}`);
});

/* The first course that a timetable leaves out: its code, the reason, and what can be done. */
const without = (page) => [...items(page)[0].children].map((node) => page.text(node));

seating('a course without a seat in any section is marked before timetables are made without it', async (t) => {
  const page = await open(t, { first: REPLIES.none });
  await page.press('remove:SP211');
  await page.press('add:SP211');
  const warning = () => page.text(page.row('stpPlan', 'SP211').querySelector('.stp-no'));
  assert.equal(warning(), say('every section is full', 'كل شعبه ممتلئة'));
  await page.press('section:SP211');
  await page.press(`choice:SP211:${sectionId(page, 'SP211', 'M1')}`);
  assert.equal(warning(), null, 'they chose one all the same');
  assert.match(page.text(page.row('stpPlan', 'SP211')), new RegExp(`${SUNDAY_1030} · ${IS_FULL}`));
});

seating('a course left out for want of a seat offers its full section all the same', async (t) => {
  const page = await open(t);
  await build(page, 'add:SP211', 'add:SP212');
  assert.equal(page.text(box(page).querySelector('.stp-why')), say('SP212 is in no timetable: its only section is full.', 'لا يدخل SP212 في أي جدول: شعبته الوحيدة ممتلئة.'));
  assert.deepEqual(lines(page), [say(`You can still choose M1 (${AT_NINE}).`, `يمكن مع ذلك اختيار M1 (${AT_NINE}).`)]);
  assert.equal(times(page.text(box(page)), SEATS_ON(page)), 1);
  // Beside the timetable that lacks it only the reason is said again.
  assert.deepEqual(without(page), ['SP212', say('its only section is full', 'شعبته الوحيدة ممتلئة')]);
  const button = page.key('try:above-full:SP212:0');
  assert.equal(page.text(button), say('Choose M1', 'اختيار M1'));
  const id = sectionId(page, 'SP212', 'M1');
  await page.press('try:above-full:SP212:0');
  assert.deepEqual(page.saves().at(-1).fixed_sections, { SP212: id });
  assert.deepEqual(builds(page).at(-1), { with_course: 'SP212' });
  assert.equal(page.focused(), 'stpTimetablesTitle');
});

seating('of several full sections the first is in sight and the others are folded away', async (t) => {
  const page = await open(t, { first: REPLIES.none });
  assert.match(page.text(box(page).querySelector('.stp-why')), AR ? /كل شعبه ممتلئة\.$/ : /: every section is full\.$/);
  const details = box(page).querySelector('details');
  assert.equal(page.text(details.querySelector('summary')), say('1 other section', 'شعبة أخرى'));
  assert.equal(details.contains(page.key('try:above-full:SP211:0')), false);
  assert.equal(details.contains(page.key('try:above-full:SP211:1')), true);
  await page.press('try:above-full:SP211:1');
  assert.deepEqual(page.saves()[0].fixed_sections, { SP211: sectionId(page, 'SP211', 'M2') });
});

seating('where another section has a seat and does not fit, only those that fit are called full', async (t) => {
  const some = copy(REPLIES.none);
  Object.assign(some.workspace.catalog.find((row) => row.course_code === 'SP211').sections[0], { free: 3, full: false });
  const page = await open(t, { first: some });
  assert.equal(page.text(box(page).querySelector('.stp-why')), say('SP211 is in no timetable: every section that fits your courses is full.',
    'لا يدخل SP211 في أي جدول: الشعب التي تناسب مقرراتك ممتلئة.'));
  const beside = copy(REPLIES.built);
  beside.alternatives[0].left_out = [{ course_code: 'SP211', reason: 'full', full_sections: [], ways: null }];
  const timetable = await open(t, { first: beside });
  assert.deepEqual(without(timetable), ['SP211', say('every section that fits this week is full', 'الشعب التي تناسب هذا الأسبوع ممتلئة')]);
});

seating('beside a timetable that lacks a course another one has, a full section can be chosen there', async (t) => {
  const first = copy(REPLIES.built);
  const id = first.workspace.catalog.find((row) => row.course_code === 'SP211').sections[0].id;
  first.unplaced = [];
  first.alternatives[0].left_out = [{ course_code: 'SP211', reason: 'full', full_sections: [id], ways: null }];
  const page = await open(t, { first });
  assert.deepEqual(lines(page, items(page)[0]), [say(`You can still choose M1 (${SUNDAY_1030}).`, `يمكن مع ذلك اختيار M1 (${SUNDAY_1030}).`)]);
  await page.press('try:beside-full:SP211:0');
  assert.equal(page.saves().at(-1).fixed_sections.SP211, id);
});

seating('a timetable tells the seats of what it changes, and the box before sending names what was full', async (t) => {
  const { T } = await wordsOf(t);
  const page = await open(t, { built: REPLIES.chosen });
  await build(page, ...ADDED);
  // Few seats are marked as a full section is: both may be gone when somebody gets to it.
  const seats = [...page.$('stpPane').querySelectorAll('.stp-diff > li')].map(({ lastChild: node }) => [page.text(node), node.dataset.r]);
  assert.deepEqual(seats, [[ONE_SEAT, 'few'], [IS_FULL, 'few'], [FOUR_SEATS, undefined]]);
  // SP201 stays, in a section that is full: it is theirs, and nothing is said of it.
  assert.doesNotMatch(page.text(page.$('stpPane').querySelector('.stp-diff')), /SP201/);
  // From which day the seats are stands behind the sign, once.
  assert.equal(page.text(page.$(page.key('sign:seats').getAttribute('aria-describedby'))), SEATS_ON(page));
  assert.equal(times(page.text(sidePanel(page)), SEATS_ON(page)), 1);
  await page.press('send');
  assert.deepEqual(keptLines(page), [say('Stays the same: SP201 M1, SP203 M1', 'يبقى كما هو: SP201 M1، SP203 M1')]);
  // In the box the same two follow what was checked and is in order.
  const care = [...page.$('stpSendChecks').children].filter((node) => node.dataset.r === 'care').map((node) => page.text(node));
  assert.deepEqual(care, AR
    ? [`كانت الشعبة M1 من SP212 ممتلئة بتاريخ ${DAY(page)}، ويمكن طلبها مع ذلك`, `كان في الشعبة M2 من SP211 مقعد شاغر واحد بتاريخ ${DAY(page)}`]
    : [`SP212 M1 was full on ${DAY(page)}. You can still ask for it`, `SP211 M2 had 1 free seat on ${DAY(page)}`]);
  assert.deepEqual(checks(page).slice(0, 3), [T.passedAll, T.noClash, WITHIN]);
});

seating('a seat that is free again since the timetables were made is told, with a press to make them again', async (t) => {
  // It is in no timetable, so the button stands above them all, and beside one only the reason.
  // Where another timetable has it, the button stands beside the one that does not.
  const elsewhere = copy(REPLIES.again);
  elsewhere.unplaced = [];
  for (const [first, place] of [[REPLIES.again, 'above'], [elsewhere, 'beside']]) {
    const page = await open(t, { first });
    const reason = say('one of its sections has a free seat since these timetables were made', 'أصبح في إحدى شعبه مقعد شاغر بعد إعداد هذه الجداول');
    const again = say('Show them again', 'عرض الجداول من جديد');
    assert.deepEqual(without(page), ['SP211', reason, ...(place === 'beside' ? [again] : [])]);
    assert.equal(times(page.text(sidePanel(page)), SEATS_ON(page)), 1);
    assert.equal(page.text(page.key(`again:${place}:SP211`)), again);
    await page.press(`again:${place}:SP211`);
    assert.deepEqual(builds(page), [{ with_course: 'SP211' }]);
    assert.equal(page.saves().length, 0, 'the plan is the same');
  }
});

seating('an expected section is no seat: where it is full the plan, the timetable and the box say so', async (t) => {
  const page = await open(t, { first: REPLIES.expected, built: REPLIES.expected_built });
  assert.deepEqual(meta(page, 'stpPlan', 'SP202'), [HELD_M1 + COMMA + IS_FULL]);
  assert.deepEqual(meta(page, 'stpPlan', 'SP203'), [say('2 hours, section M1', 'ساعتان، الشعبة M1') + COMMA + FOUR_SEATS]);
  await page.press('section:SP202');
  assert.equal(menu(page)[0], `${AT_NINE} · ${IS_FULL}`);
  await build(page, 'add:SP211');
  await page.press('send');
  const warned = checks(page).filter((line) => line.includes(say('was full', 'ممتلئة')));
  assert.deepEqual(warned.map((line) => /SP\d+/.exec(line)[0]), ['SP201', 'SP202'], 'they are part of the request');
});

seating('sections at a change are suggested without the full ones, and the box says from which day', async (t) => {
  const first = copy(REPLIES.start);
  first.unplaced = [{ course_code: 'SP212', course_name: '', reason: '', why: 'clash', full_sections: [], ways: [aWay()] }];
  first.draft.has_current_generation = true;
  const page = await open(t, { first });
  const day = DAY(page);
  assert.equal(page.text(box(page).querySelector('.stp-seats')),
    say(`No section that was full on ${day} is suggested. The university portal decides.`, `لا تُقترح الشعب التي كانت ممتلئة بتاريخ ${day}، والمرجع هو بوابة الجامعة.`));
});
