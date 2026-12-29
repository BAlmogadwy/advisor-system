/* A request that fails on the timetable pages (timetable-request-failure.js).
 *
 * - The session ended (a 401, the sign-in page, a 403 page): both pages say so
 *   in one notice that stays, with a link that comes back to the page.
 * - Any other failure is said in the page's language: the server's own words,
 *   or a sentence with the status; never a bare status or a script's error.
 * - Split view's first loading (the scenarios, one scenario, a board) says a
 *   failure in the panes, with "Try again".
 *
 * The real page scripts, templates and toasts; controlled HTTP answers. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const { JSDOM } = require('jsdom');
const root = path.join(__dirname, '../..');
const read = file => fs.readFileSync(path.join(root, file), 'utf8');
const settle = async (turns = 6) => { for (let i = 0; i < turns; i++) await new Promise(resolve => setImmediate(resolve)); };
const wait = async (condition, what) => { for (let i = 0; i < 120; i++) { if (condition()) return; await settle(2); } assert.fail(`Did not settle: ${what}`); };
const strip = text => String(text || '').replace(/[\u2066\u2069]/g, '');

const WORDS = {
  en: {
    ended: 'Your session has ended. Sign in again.', signIn: 'Sign in', again: 'Try again',
    failed: status => `The server answered with error ${status}. Try again.`,
    noAnswer: 'The server could not be reached. Check your connection, then try again.',
    denied: 'You do not have permission to do this.',
    scenarios: 'The scenarios could not be loaded.', scenario: 'This scenario could not be opened.',
    requested: 'The requested scenario could not be opened.', board: 'Could not load board.', select: 'Select a board',
  },
  ar: {
    ended: 'انتهت جلستك. سجّل الدخول من جديد.', signIn: 'تسجيل الدخول', again: 'حاول مرة أخرى',
    failed: status => `ردّ الخادم بالخطأ ${status}. حاول مرة أخرى.`,
    noAnswer: 'تعذّر الوصول إلى الخادم. تحقّق من الاتصال ثم حاول مرة أخرى.',
    denied: 'ليست لديك صلاحية لهذا الإجراء.',
    scenarios: 'تعذّر تحميل السيناريوهات.', scenario: 'تعذّر فتح هذا السيناريو.',
    requested: 'تعذر فتح السيناريو المحدد.', board: 'تعذر تحميل اللوحة.', select: 'اختر لوحة',
  },
};

// Answers that are not JSON: the sign-in page a request was sent on to, a proxy's page; and no answer.
const page = (status, extra = {}) => ({ response: { ok: status < 400, status, redirected: false, headers: { get: () => 'text/html' },
  json: async () => JSON.parse('<!DOCTYPE html>'), ...extra } });
const signInPage = () => page(200, { redirected: true });
const offline = () => { throw new TypeError('Failed to fetch'); };

/* A page as base.html makes it: shared-utils.js and the real toasts. */
function open(t, template, url, arabic) {
  const html = read(template).replace(/<script[\s\S]*?<\/script>/g, '').replace(/{%[\s\S]*?%}/g, '').replace(/{{[\s\S]*?}}/g, '');
  const dom = new JSDOM(html, { runScripts: 'outside-only', url, pretendToBeVisual: true });
  const w = dom.window, d = w.document, errors = [];
  w.addEventListener('error', event => errors.push(event.error));
  // What the page still reads in the background ends before its window does.
  t.after(async () => { await settle(); w.close(); assert.deepEqual(errors, []); });
  d.documentElement.lang = arabic ? 'ar' : 'en';
  Object.assign(w, { LANGUAGE_CODE: arabic ? 'ar' : 'en', djCsrfToken: 'token' });
  w.console.error = () => {};
  w.HTMLElement.prototype.scrollIntoView = () => {};
  w.eval(read('static/js/shared-utils.js'));
  w.eval(`${read('static/js/notify.js')}\n;window.notify = notify;`);
  const modules = (...names) => names.forEach(name => w.eval(read(`static/js/${name}.js`)));
  const toasts = (kind = 'error') => [...d.querySelectorAll(`#toast-container .ux-toast.${kind}:not(#twSessionEnded) .ux-toast-title`)].map(node => node.textContent);
  const notices = () => [...d.querySelectorAll('#twSessionEnded')];
  return { w, d, modules, toasts, notices };
}
const answered = body => (body.response ? body.response
  : { ok: !body.httpError, status: body.httpError || 200, redirected: false, headers: { get: () => null }, json: async () => body });

/* Split view as the browser opens it: its own first loading runs. */
async function split(t, { arabic = false, answer = () => undefined, initial = '', at = '/timetable-workspace/split/' } = {}) {
  const h = open(t, 'core/templates/core/timetable_workspace_split.html', `http://tw.test${at}`, arabic);
  const { w, d } = h, requests = [];
  const placement = id => ({ id, term_section_id: id + 100, course_code: `AI${id}`, course_key: `AI${id}`, course_name: 'Course', section: 'S1',
    day: 'SUN', start_time: '09:00', end_time: '10:15', room: 'R1', is_locked: false, meetings: [] });
  const scenarios = [{ id: 1, name: 'One', status: 'draft' }, { id: 7, name: 'Seven', status: 'draft' }];
  const boards = [{ id: 2, label: 'Term 1', nominal_term: 1, placement_count: 1 }, { id: 3, label: 'Term 3', nominal_term: 3, placement_count: 1 }];
  Object.assign(w, { INITIAL_SCENARIO: initial, INITIAL_BOARD: '', DEFAULT_YEAR: '1448', DEFAULT_TERM: '1' });
  w.confirm = () => true;
  w.matchMedia = () => ({ matches: false });
  w.fetch = async (url, options = {}) => {
    requests.push({ url, method: options.method || 'GET', body: options.body });
    let body = await answer(url, options);
    if (body === undefined) {
      const one = url.match(/^\/ops\/tw\/scenarios\/(\d+)\/$/);
      const board = url.match(/^\/ops\/tw\/boards\/(\d+)\/$/);
      if (url.startsWith('/ops/tw/scenarios/?')) body = { scenarios };
      else if (one) body = { scenario: scenarios.find(row => row.id === Number(one[1])) || { ...scenarios[0], id: Number(one[1]), academic_year: 1447, term: 2 } };
      else if (url.startsWith('/ops/tw/boards/?')) body = { boards };
      else if (board) body = { board: boards.find(row => row.id === Number(board[1])), placements: [placement(Number(board[1]) * 10)], slot_config: [{ start: '09:00', end: '10:15' }] };
      else if (url.endsWith('/conflicts/')) body = { overlaps: [], instructor_clashes: [], room_clashes: [] };
      else if (url.includes('/plan-lens/')) body = { plan_lens: { plans: [], courses: {}, sections: {} } };
      else body = { ok: true, candidates: [], instructors: [], summary: {} };
    }
    return answered(body);
  };
  h.modules('timetable-request-failure', 'timetable-meeting-policy', 'timetable-slot-config', 'timetable-section-teacher', 'timetable-programme-mark', 'timetable-said');
  w.eval(`${read('static/js/page-timetable-workspace-split.js')}\n;globalThis.__split = { S };`);
  const state = w.__split.S;
  const pane = index => d.querySelector(`.tws-pane[data-idx="${index}"]`);
  // What a pane shows in place of a timetable: its text and its button.
  const told = index => ({ text: pane(index).querySelector('.empty-pane')?.firstChild?.textContent.trim(), button: pane(index).querySelector('.empty-pane button')?.textContent });
  const cards = () => [...d.querySelectorAll('.tws-pane .cell[data-placement-id]')].map(cell => Number(cell.dataset.placementId));
  const again = index => pane(index).querySelector('.empty-pane button');
  return { ...h, state, requests, pane, told, cards, again, picker: d.getElementById('twsScenario') };
}
const loaded = h => wait(() => h.cards().length === 2, 'both boards are drawn');

/* ── What a failed answer means ── */
test('an ended session is told from a failure, whatever the answer looks like', t => {
  const h = open(t, 'core/templates/core/timetable_workspace_split.html', 'http://tw.test/', false);
  h.modules('timetable-request-failure');
  const { read: meaning } = h.w.TimetableRequestFailure;
  const answer = (status, redirected = false) => ({ ok: status < 400, status, redirected });
  const notJson = Object.assign(new Error('Unexpected token'), { name: 'SyntaxError' });
  for (const [what, args, ended, text] of [
    ['a 401', [answer(401), { error: 'Authentication required' }], true, WORDS.en.ended],
    ['a 401 page', [answer(401), null], true, WORDS.en.ended],
    ['a page that loaded where JSON was asked', [null, null, notJson], true, WORDS.en.ended],
    ['the sign-in page refusing (too many tries)', [answer(429, true), null], true, WORDS.en.ended],
    ['a 403 page', [answer(403), null], true, WORDS.en.ended],
    ['a 403 refusal in JSON', [answer(403), { error: {} }], false, WORDS.en.denied],
    ['a 404 page', [answer(404), null], false, WORDS.en.failed(404)],
    ['a 500 page', [answer(500), null], false, WORDS.en.failed(500)],
    ['a proxy’s 502 page', [answer(502), null], false, WORDS.en.failed(502)],
    ['no answer', [null, null, new TypeError('Failed to fetch')], false, WORDS.en.noAnswer],
  ]) {
    h.notices().forEach(node => node.remove());
    assert.deepEqual({ ...meaning(...args) }, { ended, text }, what);
    assert.equal(h.notices().length, ended ? 1 : 0, `${what}: the lasting notice`);
  }
});

for (const lang of ['en', 'ar']) test(`the notice says it once, stays, and leads back to the page (${lang})`, t => {
  const h = open(t, 'core/templates/core/timetable_workspace_split.html', 'http://tw.test/timetable-workspace/split/?scenario=5&board=8', lang === 'ar');
  h.modules('timetable-request-failure');
  const { read: meaning, say } = h.w.TimetableRequestFailure;
  for (let i = 0; i < 3; i++) meaning({ status: 401 }, null);
  const [notice, ...more] = h.notices();
  assert.deepEqual(more, []);
  assert.deepEqual([notice.getAttribute('role'), notice.querySelector('.ux-toast-title').textContent], ['alert', WORDS[lang].ended]);
  assert.equal(notice.querySelector('.ux-toast-close'), null, 'nothing on the page works before signing in: it cannot be closed');
  const link = notice.querySelector('a');
  assert.equal(link.textContent, WORDS[lang].signIn);
  const target = new URL(link.href);
  assert.deepEqual([target.origin, target.pathname, target.searchParams.get('next')], ['http://tw.test', '/login/', '/timetable-workspace/split/?scenario=5&board=8']);

  // Under a modal dialog the page cannot be reached: the notice goes in, and out again.
  const dialog = h.d.createElement('dialog');
  dialog.setAttribute('open', '');
  h.d.body.append(dialog);
  meaning({ status: 401 }, null);
  assert.equal(notice.parentElement, dialog);
  dialog.removeAttribute('open');
  dialog.dispatchEvent(new h.w.Event('close'));
  assert.equal(notice.parentElement.id, 'toast-container');
  assert.equal(h.notices().length, 1);

  // The reads of one page load fail together and say it once; a write is always answered.
  say(WORDS[lang].failed(500)); say(WORDS[lang].failed(500)); say(WORDS[lang].failed(502));
  say(WORDS[lang].failed(500), true); say(WORDS[lang].failed(500), true);
  assert.deepEqual(h.toasts(), [500, 502, 500, 500].map(status => WORDS[lang].failed(status)));
});

test('the server’s English words follow a sentence in Arabic on the Arabic page', t => {
  const said = arabic => {
    const h = open(t, 'core/templates/core/timetable_workspace_split.html', 'http://tw.test/', arabic);
    h.modules('timetable-request-failure');
    h.w.TimetableRequestFailure.say('Scenario is published.');
    h.w.TimetableRequestFailure.say('السيناريو منشور.');
    return h.toasts();
  };
  assert.deepEqual(said(false), ['Scenario is published.', 'السيناريو منشور.']);
  assert.deepEqual(said(true), ['تعذّر إتمام الطلب: \u2066Scenario is published.\u2069', 'السيناريو منشور.']);
});

/* ── Split view: the first loading ── */
for (const lang of ['en', 'ar']) test(`split (${lang}): the list of scenarios that failed is said in the panes, and “Try again” loads it`, async t => {
  let broken = true;
  const h = await split(t, { arabic: lang === 'ar', answer: url => (broken && url.startsWith('/ops/tw/scenarios/?') ? page(500) : undefined) });
  const words = WORDS[lang];
  const shown = { text: `${words.scenarios} ${words.failed(500)}`, button: words.again };
  await wait(() => h.again(0), 'the failure is shown');
  assert.deepEqual([0, 1, 2, 3].map(h.told), [shown, shown, shown, shown]);
  assert.deepEqual([...h.d.querySelectorAll('.tws-pane [role=alert]')].map(node => node.textContent), [shown.text], 'announced once');
  assert.deepEqual([h.toasts(), h.notices().length], [[], 0], 'said where the timetable would be, not twice');

  // Still broken: the new button has the keyboard.
  h.again(1).focus();
  h.again(1).click(); h.again(1).click();
  await wait(() => h.requests.filter(row => row.url.startsWith('/ops/tw/scenarios/?')).length === 2 && h.again(1) && h.again(1).getAttribute('aria-busy') !== 'true', 'asked again, once');
  await settle();
  assert.equal(h.d.activeElement, h.again(1));

  broken = false;
  h.again(1).click();
  await loaded(h);
  await settle();
  assert.deepEqual([h.state.scenarioId, h.picker.value], [1, '1']);
  assert.equal(h.requests.filter(row => row.url.startsWith('/ops/tw/scenarios/?')).length, 3);
  assert.equal(h.d.querySelector('.tws-pane .empty-pane button'), null);
  assert.ok(h.pane(1).contains(h.d.activeElement), 'the keyboard goes on in the pane it was in');
});

test('split: “Try again” that finds no scenario in the term leaves every pane in its empty state', async t => {
  let list = () => page(500);
  const h = await split(t, { answer: url => (url.startsWith('/ops/tw/scenarios/?') ? list() : undefined) });
  await wait(() => h.again(3), 'the failure is shown');
  list = () => ({ scenarios: [] });
  h.again(1).focus();
  h.again(1).click();
  await wait(() => !h.again(1), 'the answer is shown');
  await settle();
  assert.deepEqual([0, 1, 2, 3].map(h.told), Array(4).fill({ text: WORDS.en.select, button: undefined }));
  assert.deepEqual([h.picker.options.length, h.toasts(), h.pane(1).contains(h.d.activeElement)], [1, [], true]);
});

test('split: “Try again” pressed while a save runs waits for the next press', async t => {
  let down = false, saved = null;
  const h = await split(t, { answer: url => (url === '/ops/tw/save/' ? new Promise(done => { saved = done; }) : down && url === '/ops/tw/scenarios/7/' ? page(500) : undefined) });
  await loaded(h);
  down = true;
  h.picker.value = '7';
  await h.w.onScenarioChange();
  down = false;
  const save = h.w.api('/ops/tw/save/', { method: 'POST' });
  h.again(0).click();
  await settle();
  assert.deepEqual([h.again(0).textContent, h.again(0).getAttribute('aria-busy'), h.cards()], ['Try again', null, []]);
  saved({ ok: true });
  await save;
  h.again(0).click();
  await loaded(h);
  assert.equal(h.state.scenarioId, 7);
});

for (const [what, broken] of [['a scenario', url => url === '/ops/tw/scenarios/7/'], ['a scenario’s boards', url => url.startsWith('/ops/tw/boards/?')]]) {
  test(`split: ${what} that failed to load is said in the panes, and “Try again” opens it`, async t => {
    let down = false;
    const h = await split(t, { answer: url => (down && broken(url) ? { httpError: 503, error: { message: 'Database is restarting.' } } : undefined) });
    await loaded(h);
    down = true;
    h.picker.value = '7';
    await h.w.onScenarioChange();
    assert.deepEqual(h.told(0), { text: `${WORDS.en.scenario} Database is restarting.`, button: 'Try again' });
    assert.deepEqual([h.state.scenarioId, h.picker.value, h.toasts()], [null, '', []]);
    down = false;
    h.again(0).click();
    await loaded(h);
    assert.deepEqual([h.state.scenarioId, h.picker.value], [7, '7']);
  });
}

test('split: a scenario asked for by its address says why it did not open, and asks again unless it is gone', async t => {
  let reply = () => page(500);
  const answer = url => (url === '/ops/tw/scenarios/40/' && reply ? reply() : undefined);
  const h = await split(t, { initial: '40', answer });
  await wait(() => h.again(0), 'the failure is shown');
  assert.deepEqual(h.told(0), { text: `${WORDS.en.requested} ${WORDS.en.failed(500)}`, button: 'Try again' });
  assert.deepEqual([h.toasts('warning'), h.picker.options.length], [[WORDS.en.requested], 3], 'the others can be chosen');
  reply = null;
  h.again(0).click();
  await loaded(h);
  assert.equal(h.state.scenarioId, 40);

  reply = () => ({ httpError: 404, error: { code: 'NOT_FOUND', message: 'Scenario not found.' } });
  const gone = await split(t, { initial: '40', answer });
  await wait(() => gone.toasts('warning').length, 'the page says it');
  await settle();
  assert.deepEqual([gone.told(0), gone.toasts('warning'), gone.toasts()], [{ text: WORDS.en.select, button: undefined }, [WORDS.en.requested], []]);
});

test('split: one board that failed says so in its own pane; a board already shown stays, and a toast says it', async t => {
  let broken = url => url === '/ops/tw/boards/3/';
  const h = await split(t, { answer: url => (broken(url) ? page(502) : undefined) });
  await wait(() => h.again(1), 'the failure is shown');
  assert.deepEqual(h.told(1), { text: `${WORDS.en.board} ${WORDS.en.failed(502)}`, button: 'Try again' });
  assert.deepEqual([h.cards(), h.toasts()], [[20], []]);
  broken = () => false;
  h.again(1).click();
  await loaded(h);

  broken = url => url.startsWith('/ops/tw/boards/3/');
  assert.equal(await h.w.loadAndRenderPane(1), false);
  assert.deepEqual([h.cards(), h.toasts()], [[20, 30], [`${WORDS.en.board} ${WORDS.en.failed(502)}`]]);

  // The conflicts alone: the board is drawn, and the page says something is missing.
  broken = url => url === '/ops/tw/boards/2/conflicts/';
  await h.w.loadAndRenderPane(0);
  assert.deepEqual([h.cards(), h.toasts().slice(1)], [[20, 30], [WORDS.en.failed(502)]]);
});

/* ── Split view: any other request ── */
for (const lang of ['en', 'ar']) test(`split (${lang}): a write that fails is said in a sentence, never a bare status`, async t => {
  let reply = null;
  const h = await split(t, { arabic: lang === 'ar', answer: (url, options) => (options.method === 'POST' && reply ? reply() : undefined) });
  await loaded(h);
  const words = WORDS[lang];
  const after = async run => { const before = h.toasts().length; await run(); await settle(); return h.toasts().slice(before).map(strip); };
  const remove = () => h.w.doRemove(20, 0);
  const lock = () => h.w.doToggleLock(20, 0);
  reply = () => page(500);
  assert.deepEqual(await after(remove), [words.failed(500)], 'no handler of its own');
  assert.deepEqual(await after(lock), [words.failed(500)], 'a handler that shows what it is told');
  reply = offline;
  assert.deepEqual(await after(remove), [words.noAnswer]);
  assert.deepEqual(await after(lock), [words.noAnswer]);
  reply = () => ({ httpError: 403, error: {} });
  assert.deepEqual(await after(remove), [words.denied]);
  // The server's own words are kept.
  reply = () => ({ httpError: 409, error: { code: 'SCENARIO_PUBLISHED', message: 'Scenario is published.' } });
  assert.deepEqual(await after(remove), [lang === 'ar' ? 'تعذّر إتمام الطلب: Scenario is published.' : 'Scenario is published.']);
  assert.deepEqual([h.cards(), h.notices().length], [[20, 30], 0]);
});

test('split: a caller that says its own failure is not talked over; a preview speaks only when the server failed', async t => {
  let reply = null;
  const h = await split(t, { answer: (url, options) => ((options.method === 'POST' || url.includes('/slot-candidates/')) && reply ? reply() : undefined) });
  await loaded(h);
  reply = () => page(500);
  assert.equal(await h.w.movePlacementToSlot({ placementId: 20, targetPaneIdx: 0, sourcePaneIdx: 0, day: 'MON', start: '09:00', end: '10:15' }), null);
  assert.deepEqual(h.toasts(), ['Move failed']);
  await h.w.cancelPlannerJob('job-1');
  assert.deepEqual(h.toasts(), ['Move failed'], 'a cancel nobody waits for');

  const preview = () => h.w.api('/ops/tw/placements/20/slot-candidates/', { _preview: true });
  reply = () => ({ httpError: 409, error: { code: 'INCOMPLETE_ENGLISH_PATTERN', message: 'No complete pattern.' } });
  assert.equal(await preview(), null);
  assert.deepEqual(h.toasts(), ['Move failed'], 'a refused preview offers nothing');
  reply = () => page(500);
  assert.equal(await preview(), null);
  assert.equal(await preview(), null);
  assert.deepEqual(h.toasts(), ['Move failed', WORDS.en.failed(500)]);
});

for (const lang of ['en', 'ar']) test(`split (${lang}): after the session ended every request says so once, with the way back`, async t => {
  let out = false;
  const h = await split(t, { arabic: lang === 'ar', at: '/timetable-workspace/split/?scenario=1', initial: '1', answer: () => (out ? signInPage() : undefined) });
  await loaded(h);
  await settle();
  out = true;
  await h.w.doRemove(20, 0);
  await h.w.doToggleLock(20, 0); // toasts the words it is given
  await h.w.api('/ops/tw/placements/20/slot-candidates/', { _preview: true });
  await h.w.refreshBoardsSummary();
  assert.equal(h.notices().length, 1);
  assert.equal(h.notices()[0].querySelector('.ux-toast-title').textContent, WORDS[lang].ended);
  assert.equal(new URL(h.notices()[0].querySelector('a').href).searchParams.get('next'), '/timetable-workspace/split/?scenario=1&board=2', 'the timetable that is open');
  assert.deepEqual([h.toasts(), h.toasts('warning'), h.cards()], [[], [], [20, 30]]);
});

test('split: opened after the session ended, the panes say so too', async t => {
  const h = await split(t, { answer: signInPage });
  await wait(() => h.again(0), 'the failure is shown');
  assert.deepEqual(h.told(0), { text: `${WORDS.en.scenarios} ${WORDS.en.ended}`, button: 'Try again' });
  assert.equal(h.notices().length, 1);
});

/* ── The main workspace's own helper ── */
function classic(t, { arabic = false } = {}) {
  const h = open(t, 'core/templates/core/timetable_workspace.html', 'http://tw.test/timetable-workspace/?scenario=1', arabic);
  const { w, d } = h;
  const reply = { now: () => ({ scenarios: [] }) };
  w._injectCsrf = options => options;
  w.debounce = fn => fn;
  w.dlg = { confirm: async () => true };
  w.fetch = async (url, options) => answered(await reply.now(url, options));
  d.getElementById('twYear').value = '1448'; d.getElementById('twTerm').value = '1';
  h.modules('timetable-request-failure', 'timetable-meeting-policy', 'timetable-slot-config', 'timetable-section-teacher', 'timetable-programme-mark', 'timetable-said',
    'timetable-room-choice', 'timetable-hotspots', 'ux-controls', 'page-timetable-workspace');
  return { ...h, reply };
}

for (const lang of ['en', 'ar']) test(`main workspace (${lang}): an ended session and a failure are said in sentences`, async t => {
  const h = classic(t, { arabic: lang === 'ar' });
  await settle();
  const words = WORDS[lang];
  const ask = (options = {}) => h.w.twFetch('/ops/tw/boards/2/', options);
  h.reply.now = () => page(502);
  assert.equal(await ask(), null);
  h.reply.now = offline;
  assert.equal(await ask(), null);
  assert.deepEqual(h.toasts(), [words.failed(502), words.noAnswer]);
  h.reply.now = () => ({ httpError: 409, error: { code: 'X', message: 'Refused by the server' } });
  assert.equal(await ask(), null);
  // A text with no Arabic is set apart among Arabic words (serverSaid).
  assert.deepEqual(h.toasts().slice(2), [lang === 'ar' ? '\u2066Refused by the server\u2069' : 'Refused by the server']);
  assert.equal(h.notices().length, 0);

  h.reply.now = signInPage;
  const heard = [];
  assert.equal(await ask(), null);
  assert.equal(await ask({ _quiet: true }), null);
  assert.equal(await ask({ _onError: (body, status) => { heard.push([body, status]); return false; } }), null);
  h.reply.now = () => ({ httpError: 401, error: 'Authentication required' });
  assert.equal(await ask({ _onError: (body, status) => { heard.push([body?.error, status]); return false; } }), null);
  assert.deepEqual(heard, [[null, 0], ['Authentication required', 401]], 'a handler hears what it always heard');
  assert.equal(h.toasts().length, 3, 'the notice says it: no toast beside it');
  assert.equal(h.notices().length, 1);
  const link = h.notices()[0].querySelector('a');
  assert.deepEqual([h.notices()[0].querySelector('.ux-toast-title').textContent, link.textContent], [words.ended, words.signIn]);
  assert.equal(new URL(link.href).searchParams.get('next'), '/timetable-workspace/?scenario=1');
});
