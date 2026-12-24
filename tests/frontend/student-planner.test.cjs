/*
 * static/js/page-student-planner.js on the page its real view renders, with drafts the real
 * endpoints gave, in English and Arabic: run through tests/test_student_planner_frontend.py.
 * The page script and plan-week.js run unmodified. Only the answers to a save are played by a
 * small server here (it moves codes between the lists of a real reply), and time is moved by
 * hand, so nothing waits and nothing depends on how fast the machine is.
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
async function open(t, { first = REPLIES.start, built = REPLIES.built, answers = {}, clipboard = true, expose = false } = {}) {
  const errors = [];
  const virtualConsole = new VirtualConsole();
  virtualConsole.on('jsdomError', (error) => errors.push(error));
  const dom = new JSDOM(HTML, { url: 'http://student.test/student/planner/x/', runScripts: 'outside-only', virtualConsole });
  const { window } = dom;
  const { document } = window;
  t.after(() => { window.close(); assert.deepEqual(errors.map((error) => error.message), []); });
  const DRAFT = document.getElementById('stpRoot').dataset.draft;

  const timers = new Map();
  let nextTimer = 0;
  window.setTimeout = (callback, wait) => { nextTimer += 1; timers.set(nextTimer, { callback, wait }); return nextTimer; };
  window.clearTimeout = (id) => { timers.delete(id); };
  window.Element.prototype.scrollIntoView = function scrolled() { page.scrolled = this.id; };
  const toasts = [];
  window.notify = Object.fromEntries(['success', 'info', 'error'].map((kind) => [kind, (text) => toasts.push([kind, text])]));
  const copied = [];
  Object.defineProperty(window.navigator, 'clipboard', { configurable: true, value: clipboard ? { writeText: async (text) => { copied.push(text); } } : undefined });

  const page = {
    window, document, timers, toasts, copied, requests: [], now: copy(first), scrolled: '', answers,
    $: (id) => document.getElementById(id),
    key: (key) => [...document.querySelectorAll('#stpRoot [data-key]')].find((node) => node.dataset.key === key) || null,
    text: (node) => (node ? clean(node.textContent) : null),
    codes: (id) => [...document.querySelectorAll(`#${id} [data-code]`)].map((node) => node.dataset.code),
    row: (id, code) => document.querySelector(`#${id} [data-code="${code}"]`),
    focused: () => document.activeElement.dataset.key || document.activeElement.id,
    edits: () => page.requests.filter((request) => request.step === 'edit'),
    /* The choices each save carried, without the version of the plan they were made on. */
    saves: () => page.edits().map((request) => { const { version, ...choices } = request.body; return choices; }),
    async press(key) { const node = page.key(key); assert.ok(node, `no ${key} on the page`); node.focus(); node.click(); await settle(); },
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
    const step = { [DRAFT]: 'read', [`${DRAFT}edit/`]: 'edit', [`${DRAFT}generate/`]: 'build' }[url];
    if (!step) { const error = new Error(`Unexpected request: ${url}`); errors.push(error); throw error; }
    const request = { step, body: init.body ? JSON.parse(init.body) : null, keepalive: Boolean(init.keepalive), headers: init.headers || {} };
    page.requests.push(request);
    let reply = answers[step] ? await answers[step](request) : null;
    if (reply === 'lost') throw new TypeError('Failed to fetch');
    if (!reply && step === 'edit' && request.body.version !== undefined && request.body.version !== page.now.draft.version) {
      reply = { status: 409, body: {} };
    }
    if (!reply) {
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

test('the band says where the student is', async (t) => {
  const page = await open(t);
  const facts = [...page.$('stpFacts').children].map((node) => page.text(node));
  assert.deepEqual(facts, AR
    ? ['التقدّم7 من 35 ساعةالمعدل التراكمي 3.42', 'المسجّل الآن8 ساعات3 مقررات', 'يمكنك إضافة11 ساعةالحد الأعلى 19 ساعة', 'التخرّج حسب المسجّلالفصل 1، 14505 فصول مع هذا الفصل']
    : ['Progress7 / 35 hoursGPA 3.42', 'Registered now8 hours3 courses', 'You can still add11 hoursthe limit is 19', 'You graduate, as registeredTerm 1, 14505 terms, this one included']);
});

test('a forecast is never called a registration', async (t) => {
  const page = await open(t, { first: REPLIES.expected, built: REPLIES.expected_built });
  const all = page.text(page.document.getElementById('stpRoot'));
  assert.doesNotMatch(all, AR ? /المسجّل الآن|مسجّل في|كما هو مسجّل|أسبوعك المسجّل/ : /Registered now|Registered in|as registered|your registered/i);
  assert.match(all, AR ? /وهي ليست تسجيلًا/ : /They are not a registration/);
  await build(page, 'add:SP211');
  await page.press('tab:held');
  const shown = `${page.text(page.$('stpTabs'))} ${page.text(page.$('stpPane'))}`;
  assert.doesNotMatch(shown, AR ? /المسجّل|كما هو مسجّل|هذا تسجيلك/ : /Registered now|as registered|you are registered/i);
  assert.match(shown, AR ? /الجدول المتوقع/ : /Expected timetable/);
});

test('a student with no courses is asked to add one', async (t) => {
  const page = await open(t, { first: REPLIES.empty });
  assert.equal(page.text(page.$('stpPlan')), say('Your plan has no courses. Add one from the list.', 'خطتك بلا مقررات. يمكن إضافة مقرر من القائمة.'));
  assert.equal(page.$('stpPane').children.length, 0, 'there is no week to show');
  assert.equal(page.$('stpGoHelp').hidden, true, 'no course to let move');
});

test('a plan that cannot be read says so and offers nothing', async (t) => {
  const page = await open(t, { answers: { read: () => ({ status: 500 }) } });
  assert.equal(page.$('stpStatus').dataset.kind, 'error');
  assert.match(page.text(page.$('stpStatus')), AR ? /تعذّر تحميل خطتك/ : /could not be loaded/);
  assert.equal(page.$('stpShow').disabled, true);
});

// ── choosing and saving ──────────────────────────────────────────────────

test('a choice shows at once and is saved after the last of them', async (t) => {
  const page = await open(t);
  await page.press('add:SP211');
  assert.deepEqual(page.codes('stpPlan'), ['SP211', 'SP201', 'SP202', 'SP203']);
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
  assert.match(page.text(page.$('stpLine')), /3/);
  await page.wait();
  assert.match(page.text(page.row('stpPlan', 'SP211')), AR ? /سبق اجتيازه/ : /passed before/);
  assert.equal(page.$('stpShow').disabled, true, 'nothing that can be placed is asked for');
  assert.equal(page.text(page.$('stpLine')), say('8 registered · 11 hours left', '8 مسجّلة · بقيت 11 ساعة'), 'and it takes no hours');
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
  assert.deepEqual(page.codes('stpPlan').slice(0, 2), ['SP211', 'SP212'], 'the first reply does not undo the second choice');
});

test('a build saves the last choice first, and one press asks once', async (t) => {
  const reply = held();
  const page = await open(t, { answers: { build: async () => { await reply.promise; return null; } } });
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
  assert.equal(page.scrolled, 'stpTimetablesTitle');
  assert.equal(page.timers.size, 0);
});

test('a failed save keeps the choices, says so once and tries again by itself', async (t) => {
  let down = true;
  const page = await open(t, { answers: { edit: () => (down ? 'lost' : null) } });
  await page.press('add:SP211');
  await page.wait();
  assert.equal(page.$('stpStatus').dataset.kind, 'error');
  assert.deepEqual(page.codes('stpPlan')[0], 'SP211');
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
  assert.deepEqual(page.codes('stpPlan')[0], 'SP212');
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
  assert.equal(page.codes('stpPlan')[0], 'SP212');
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
  const line = () => page.text(page.$('stpLine'));
  assert.equal(line(), say('8 registered · 11 hours left', '8 مسجّلة · بقيت 11 ساعة'));
  await page.press('add:SP211');
  assert.equal(line(), say('8 registered + 3 added · 8 hours left', '8 مسجّلة + 3 مضافة · بقيت 8 ساعات'));
  await page.press('drop:SP203');
  assert.equal(line(), say('8 registered − 2 dropped + 3 added · 10 hours left', '8 مسجّلة − 2 محذوفة + 3 مضافة · بقيت 10 ساعات'));
  assert.equal(page.$('stpLine').dataset.over, 'false');
  const first = copy(REPLIES.start);
  Object.assign(first.workspace.plan, { limit: 10, cap: 10 });
  const small = await open(t, { first });
  await small.press('add:SP211');
  assert.equal(small.$('stpLine').dataset.over, 'true');
  assert.match(small.text(small.$('stpLine')), AR ? /ساعة واحدة فوق الحد الأعلى\. ستترك الجداول أحد المقررات/ : /1 hour over the limit\. The timetables will leave a course out/);
  assert.notEqual(small.$('stpMeterOver').style.width, '0.0%');
});

test('no limit is quoted for a summer term', async (t) => {
  const first = copy(REPLIES.start);
  Object.assign(first.workspace.plan, { limit: null, cap: null });
  const page = await open(t, { first });
  await page.press('add:SP211');
  assert.equal(page.text(page.$('stpHours')), say('11 hours', '11 ساعة'));
  assert.doesNotMatch(page.text(page.$('stpRoot')), /19 (hours|ساعة)|the limit is|الحد الأعلى|null|NaN|undefined/);
  assert.match(page.text(page.$('stpFacts')), AR ? /لا حد محدد هنا للفصل الصيفي/ : /no summer limit is set here/);
});

test('a course left out of a summer timetable for its hours says so without a figure', async (t) => {
  const words = async (cap) => {
    const built = copy(REPLIES.built);
    Object.assign(built.workspace.plan, { limit: cap, cap });
    built.alternatives[0].left_out = [{ course_code: 'SP212', reason: 'limit' }];
    const page = await open(t, { built });
    await build(page, 'add:SP211', 'add:SP212');
    return page.text(page.document.querySelector('.stp-out li'));
  };
  assert.equal(await words(19), say('SP212: it would go over 19 hours', 'SP212: يتجاوز 19 ساعة'));
  assert.equal(await words(null), say('SP212: it would be more hours than the summer term has room for', 'SP212: تزيد الساعات معه على ما يتسع له الفصل الصيفي'));
});

test('a dropped course stays in sight and can be kept after all', async (t) => {
  const page = await open(t);
  await page.press('drop:SP202');
  assert.equal(page.row('stpPlan', 'SP202').dataset.dropped, 'true');
  assert.equal(page.focused(), 'keep:SP202', 'the keyboard is on the way back');
  assert.equal(page.$('stpShow').disabled, false);
  await page.press('keep:SP202');
  assert.equal(page.row('stpPlan', 'SP202').dataset.dropped, undefined);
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
  const hue = (id, code) => page.row(id, code).querySelector('.plb-sw').dataset.hue;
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
  assert.equal(status(), say('SP211 is in your plan.', 'أُضيف SP211 إلى خطتك.'));
  await page.press('remove:SP211');
  assert.equal(status(), say('SP211 is no longer in your plan.', 'أُزيل SP211 من خطتك.'));
  await page.press('drop:SP203');
  assert.equal(status(), say('You ask to drop SP203.', 'أُضيف طلب حذف SP203 إلى خطتك.'));
  assert.equal(page.$('stpStatus').getAttribute('role'), 'status');
  for (const node of page.document.querySelectorAll('#stpRoot button:not([hidden])')) {
    assert.ok(clean(node.getAttribute('aria-label') || node.textContent), node.outerHTML);
  }
});

// ── the courses that can and cannot be added ─────────────────────────────

test('the list says what waiting costs, once, and what comes next', async (t) => {
  const page = await open(t);
  const tags = (code) => [...page.row('stpAvailable', code).querySelectorAll('.stp-tag')].map((node) => page.text(node));
  assert.deepEqual(tags('SP211'), [say('Waiting adds 2 terms', 'تأجيله يؤخّر تخرجك فصلين')]);
  assert.deepEqual(tags('SP212'), [say('Next in your plan', 'التالي في خطتك الدراسية')]);
  assert.match(page.text(page.row('stpAvailable', 'SP211')), AR ? /3 ساعات · شعبتان/ : /3 hours · 2 sections/);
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
  assert.match(page.text(page.$('stpBlockedToggle')), AR ? /مقرر واحد لا يمكن إضافته الآنSPE1 · قد يُحتسب له ZZ150/ : /1 can't be added nowSPE1 · ZZ150 may count for this/, 'one course needs no opening');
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
  assert.equal(page.key('section:SP201'), null);
  assert.equal(page.text(page.row('stpPlan', 'SP201').querySelector('.stp-one')), say('The only section', 'الشعبة الوحيدة'));
  await page.press('add:SP212');
  assert.equal(page.text(page.row('stpPlan', 'SP212').querySelector('.stp-one')), say('Section M1', 'شعبة M1'));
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
  page.$('stpCoursesNote').click();
  await settle();
  assert.equal(menuOf(page), null);
});

// ── the timetables ───────────────────────────────────────────────────────

test('the timetables stand beside the held week, the suggested one first', async (t) => {
  const page = await open(t);
  await build(page, 'add:SP211');
  const tabs = [...page.$('stpTabs').children];
  assert.deepEqual(tabs.map((node) => node.dataset.key), ['tab:0', 'tab:1', 'tab:2', 'tab:held', 'tab:3']);
  const names = tabs.map((node) => page.text(node.querySelector('.stp-opt-n')));
  assert.deepEqual(names, AR
    ? ['المقررات الخمسة كلهاالمقترح', 'المقررات الخمسة كلها (2)', 'بدون SP212', 'المسجّل الآن', 'بدون SP212 (2)']
    : ['All 5 coursesSuggested', 'All 5 courses (2)', 'Without SP212', 'Registered now', 'Without SP212 (2)']);
  assert.deepEqual(tabs.map((node) => node.hidden), [false, false, false, false, true], 'three, and the held week');
  assert.equal(page.$('stpMore').hidden, false);
  assert.match(page.text(tabs[0]), AR ? /14 ساعة · 4 أيام · ينتهي 14:15التخرّج: الفصل 1، 1449 · أبكر بفصلين/ : /14 hours · 4 days · done by 14:15Graduate Term 1, 1449 · 2 terms sooner/);
  assert.equal(page.text(page.$('stpTimetablesNote')), say('4 timetables fit your courses. Pick one to see its week.', '4 جداول تناسب مقرراتك. الضغط على أي جدول يعرض أسبوعه.'));
});

test('more timetables open and close, and a closed one is not left on screen', async (t) => {
  const page = await open(t);
  await build(page, 'add:SP211');
  await page.press('more');
  assert.equal(page.$('stpMore').getAttribute('aria-expanded'), 'true');
  assert.equal(page.key('tab:3').hidden, false);
  await page.press('tab:3');
  assert.equal(page.key('tab:3').getAttribute('aria-selected'), 'true');
  await page.press('more');
  assert.equal(page.key('tab:3').hidden, true);
  assert.equal(page.key('tab:0').getAttribute('aria-selected'), 'true');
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
  assert.equal(page.focused(), 'tab:held', 'round the start, past what is hidden');
  await page.type('Home');
  assert.equal(page.focused(), 'tab:0');
  await page.type('End');
  assert.equal(page.focused(), 'tab:held');
  const tabs = [...page.$('stpTabs').children];
  assert.deepEqual(tabs.map((node) => node.tabIndex), [-1, -1, -1, 0, -1], 'one stop for the whole row');
  assert.equal(page.$('stpPane').getAttribute('aria-labelledby'), 'stpTab-held');
  assert.equal(page.$('stpPane').getAttribute('role'), 'tabpanel');
});

test('a timetable says what it changes, what stays and what it leaves out', async (t) => {
  const page = await open(t);
  await build(page, 'add:SP211');
  const changes = () => [...page.$('stpPane').querySelectorAll('.stp-chs li')].map((node) => page.text(node));
  assert.deepEqual(changes(), AR ? [
    'إضافةSP211M2الخوارزميات 2الاثنين، الأربعاء 10:30–11:45',
    'إضافةSP212M1الإحصاءالاثنين، الأربعاء 09:00–10:15',
    'تغيير الشعبةSP202M1M2نظم قواعد البياناتالاثنين، الأربعاء 13:00–14:15',
  ] : [
    'AddSP211M2ALGORITHMS IIMon, Wed 10:30–11:45',
    'AddSP212M1STATISTICSMon, Wed 09:00–10:15',
    'Change sectionSP202M1M2DATABASE SYSTEMSMon, Wed 13:00–14:15',
  ]);
  assert.equal(page.text(page.$('stpPane').querySelector('.stp-same')), say('Stays the same: SP201 M1 · SP203 M1', 'يبقى كما هو: SP201 M1 · SP203 M1'));
  assert.equal(page.$('stpPane').querySelector('.stp-out'), null);
  await page.press('tab:2');
  assert.equal(page.text(page.$('stpPane').querySelector('.stp-out')), say('SP212: every section clashes with this week', 'SP212: كل شعبه تتعارض مع هذا الأسبوع'));
  await page.press('tab:held');
  assert.deepEqual(changes(), []);
  assert.match(page.text(page.$('stpPane')), AR ? /لا شيء\. هذا تسجيلك الآن\./ : /Nothing\. This is what you are registered in now\./);
  assert.equal(page.key('copy'), null, 'there is nothing to hand over');
});

test('a course taken out is a change too', async (t) => {
  const page = await open(t, { built: REPLIES.dropped });
  await build(page, 'add:SP212', 'drop:SP202');
  assert.match(page.text(page.$('stpPane').querySelector('.stp-chs')), AR ? /حذفSP202نظم قواعد البيانات/ : /DropSP202DATABASE SYSTEMS/);
  assert.match(page.text(page.$('stpPane').querySelector('.stp-send')), AR ? /إضافة مقرر واحد · حذف مقرر واحد · 8 من 19 ساعة/ : /1 course to add · 1 course to drop · 8 of 19 hours/);
  await page.press('copy');
  assert.match(page.copied[0].replace(/[\u2066\u2069]/g, ''), AR ? /\nحذف: SP202 نظم قواعد البيانات\n/ : /\nDrop: SP202 DATABASE SYSTEMS\n/);
});

test('graduation is compared term by term, as an estimate', async (t) => {
  const page = await open(t);
  await build(page, 'add:SP211');
  const grad = page.$('stpPane').querySelector('.stp-grad');
  assert.equal(page.text(grad.querySelector('.stp-grad-v')), say('Term 1, 1449', 'الفصل 1، 1449'));
  assert.equal(page.text(grad.querySelector('.stp-tag')), say('2 terms sooner', 'أبكر بفصلين'));
  assert.equal(grad.querySelectorAll('.stp-run-a').length, 5, 'as many terms as the longer of the two');
  assert.equal(grad.querySelectorAll('.stp-run-l').length, 2);
  assert.match(grad.querySelector('[role="img"]').getAttribute('aria-label'), AR ? /كما هو مسجّل: 8، 3، 11، 3، 3/ : /as registered now: 8, 3, 11, 3, 3 hours/);
  assert.match(page.text(grad), AR ? /تقدير يفترض/ : /An estimate/);
});

test('after a build the courses take one line, and one press opens them again', async (t) => {
  const page = await open(t);
  await build(page, 'add:SP211');
  assert.equal(page.$('stpPick').hidden, true);
  assert.deepEqual([...page.$('stpSummary').children].map((node) => page.text(node)), AR
    ? ['SP211أي شعبة', 'SP212أي شعبة', 'SP201إبقاء M1', 'SP202أي شعبة', 'SP203إبقاء M1']
    : ['SP211Any section', 'SP212Any section', 'SP201Keep M1', 'SP202Any section', 'SP203Keep M1']);
  page.$('stpEdit').click();
  await settle();
  assert.equal(page.$('stpPick').hidden, false);
  assert.equal(page.focused(), 'stpCoursesTitle');
  assert.equal(page.$('stpTabs').hidden, false, 'looking is not changing');
});

test('a change ends the timetables on screen: they answered another question', async (t) => {
  const page = await open(t);
  await build(page, 'add:SP211');
  page.$('stpEdit').click();
  await page.press('drop:SP203');
  assert.equal(page.$('stpTabs').hidden, true);
  assert.equal(page.key('copy'), null);
  assert.equal(page.$('stpMore').hidden, true);
  assert.equal(page.text(page.$('stpTimetablesNote')), say('Press Show timetables to see the weeks that fit your courses.', 'يعرض زر «عرض الجداول» الجداول المناسبة لمقرراتك.'));
});

test('no clash is promised only when it is known', async (t) => {
  const claim = async (change) => {
    const built = copy(REPLIES.built);
    change(built.alternatives[0], built);
    const page = await open(t, { built });
    await build(page, 'add:SP211');
    return page.text(page.$('stpPane').querySelector('.stp-send strong'));
  };
  const holds = say('5 courses in this timetable', 'في هذا الجدول 5 مقررات');
  assert.equal(await claim(() => {}), say('All 5 courses fit, with no clash', 'المقررات الخمسة كلها بلا تعارض'));
  assert.equal(await claim((option) => { option.meetings = option.meetings.filter((row) => row.course_code !== 'SP201'); }), holds, 'a course with no times on file');
  assert.equal(await claim((option) => { for (const row of option.meetings) if (row.course_code === 'SP201') Object.assign(row, { day: 'MON', start: '09:00', end: '10:00' }); }), holds, 'an overlap');
  assert.equal(await claim((option) => { option.left_out = [{ course_code: 'SP213', reason: 'no_section' }]; }), say('5 courses fit, with no clash', '5 مقررات بلا تعارض'), 'not all of them');
});

test('courses with no times on file, and two that overlap, are named under the week', async (t) => {
  const first = copy(REPLIES.start);
  const [one, two, three] = first.workspace.plan.held;
  one.meetings = [];
  two.meetings = [{ day: 'THU', start: '19:30', end: '20:00', online: false }];
  assert.equal(three.course_code, 'SP203');
  const page = await open(t, { first });
  const notes = [...page.$('stpPane').querySelectorAll('.stp-wnote')].map((node) => page.text(node));
  assert.deepEqual(notes, AR
    ? ['لا تتوفر في بياناتنا مواعيد لهذه المقررات: SP201.', 'يتعارض SP202 مع SP203 في جدولك كما هو الآن.']
    : ['No class times are on file for SP201.', 'SP202 and SP203 overlap in the timetable you have now.']);
});

// ── when there is no timetable ───────────────────────────────────────────

test('a build that finds nothing says why, and what would help', async (t) => {
  const page = await open(t, { built: REPLIES.none });
  await build(page, 'add:SP212');
  const box = page.$('stpOutcome');
  assert.equal(box.hidden, false);
  assert.equal(page.text(box), AR
    ? 'لا يوجد جدول يناسب هذه الاختيارات.لا يدخل SP212 في أي جدول: كل شعبه تتعارض مع مقرر يحتفظ بشعبته. يمكن السماح بأي شعبة لذلك المقرر.'
    : 'No timetable fits these choices.SP212 is in no timetable: every section clashes with a course that keeps its section. Let that course take any section.');
  assert.equal(page.$('stpPick').hidden, false, 'the courses stay open to be changed');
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
    'يبقى كما هو: SP201 M1 · SP203 M1', '',
    'هذه قائمة للمراجعة فقط، ولا تسجّل أي مقرر.',
  ] : [
    'Proposed timetable for Term 1, 1448', '',
    'Add: SP211 ALGORITHMS II, section M2, Mon, Wed 10:30–11:45',
    'Add: SP212 STATISTICS, section M1, Mon, Wed 09:00–10:15',
    'Change section: SP202 DATABASE SYSTEMS, from M1 to M2, Mon, Wed 13:00–14:15',
    'Stays the same: SP201 M1 · SP203 M1', '',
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
});

test('both languages say the same things, and neither speaks to a man or promises a registration', async (t) => {
  // Both tables from the source: the page builds only the one it needs.
  const [, arabic, english] = /const T = AR \? (\{[\s\S]*?\n {2}\}) : (\{[\s\S]*?\n {2}\});/.exec(PAGE);
  const [ar, en] = [arabic, english].map((table) => vm.runInNewContext(`(${table})`));
  const flat = (table, prefix = '') => Object.entries(table).flatMap(([key, value]) => (
    typeof value === 'object' ? flat(value, `${prefix}${key}.`) : [[prefix + key, typeof value === 'function' ? value(5) : value]]));
  const words = { ar: Object.fromEntries(flat(ar)), en: Object.fromEntries(flat(en)) };
  assert.deepEqual(Object.keys(words.ar), Object.keys(words.en));
  const slots = (text) => (text.match(/\{\w+\}/g) || []).sort();
  for (const key of Object.keys(words.en)) {
    if (key === 'limitPassed') continue;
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
