/* The part of the helper that stands between the site's pages and the portal's tab.

   A page of the site can ask five things: open the portal, say how it stands there, read one page of
   one student, read the college's list of sections, and bring this helper up to date. It names no
   address: what is opened and read is written here and in portal.js. The person signs in to the
   portal themselves; nothing here types, reads or keeps a password or a cookie. One cookie is taken
   away, in `state`: the one of a session that is stuck on the portal's error page. */
'use strict';

/* The site, and a copy of it on one's own computer. manifest.json names the same two. */
const SITES = new Set(['https://smartacademicadviser.online', 'http://helper.localhost:8036']);
const SITE_PAGES = ['/ops/portal-helper/', '/ops/sections-import/'];
const PORTAL = 'https://eas.taibahu.edu.sa/TaibahReg/';
const SIGN_IN = `${PORTAL}staffLogin.do?ex=preLogin`;
const KINDS = new Set(['plan', 'timetable']);
/* About one new session in four gets the portal's error page, and keeps it. Now and then the
   sign-in page never comes. In both cases it is opened again, so many times at most. */
const NEW_SESSIONS = 6;
const SIGN_IN_WITHIN = 12000;
const PAGE_WITHIN = 5000;
const FORM_WITHIN = 30000;
const RESULT_WITHIN = 45000;
const LOOK_EVERY = 400;

const pause = time => new Promise(done => setTimeout(done, time));

class Trouble extends Error {
  constructor(why) {
    super(why);
    this.why = why;
  }
}

/* ── the portal's tab ── */

async function portalTab() {
  const { tab } = await chrome.storage.session.get('tab');
  if (tab === undefined) return null;
  try {
    return await chrome.tabs.get(tab);
  } catch {
    return null;
  }
}

/* What the page in the tab says; null while it loads, or is not the portal's. */
async function ask(tab, message) {
  try {
    return (await chrome.tabs.sendMessage(tab.id, message, { frameId: 0 })) || null;
  } catch {
    return null;
  }
}

/* When the computer is short of memory, Chrome takes the pages of tabs in the background away. Not
   of these two, please: the portal's tab would get another number, and the site's page would forget
   what it was doing. */
const keep = tab => chrome.tabs.update(tab.id, { autoDiscardable: false }).catch(() => {});

/* The tab, and what its page says: "ready", "signed_out", "slow", "portal_error" or "other". The
   answer can take a while, and the person may have gone on in the tab meanwhile. So the tab is
   looked up again after it. */
async function portalNow(asked) {
  const kind = asked === 'sections' ? asked : 'plan';
  const before = await portalTab();
  const said = before && (await ask(before, { ask: 'state', kind }));
  return { tab: before && (await portalTab()), said };
}

/* Said of a tab that gives no answer: the sign-in page is still on its way, or Chrome shows an
   error in its place. Anything else may be the person signing in, and is left alone. Also where
   the address is still that of the sign-in page while something loads: Chrome does not tell the
   helper that Microsoft's page is on its way. */
const neverCame = tab =>
  tab.pendingUrl === SIGN_IN || (tab.status === 'complete' && tab.url === SIGN_IN);

async function open({ kind }) {
  await chrome.storage.session.set({ sessions: 0, left: '', since: Date.now() });
  const opened = await portalTab();
  if (!opened) {
    const made = await chrome.tabs.create({ url: SIGN_IN });
    await chrome.storage.session.set({ tab: made.id });
    return { ok: true };
  }
  /* To the front at once: the answer of its page can take a while. */
  await chrome.tabs.update(opened.id, { active: true });
  await chrome.windows.update(opened.windowId, { focused: true });
  const { tab, said } = await portalNow(kind);
  if (!tab) return { ok: true };
  /* To the sign-in page, unless it is there, or the person is just leaving the page. */
  const signsIn = tab.url === SIGN_IN && said?.here === 'signed_out';
  const away = said?.state !== 'ready' && tab.status === 'complete' && !signsIn;
  if (said ? away : neverCame(tab)) await chrome.tabs.update(tab.id, { url: SIGN_IN });
  return { ok: true };
}

/* "closed", "elsewhere" (loading, or signing in), or what the page in the tab says. "ready" is said
   of the form of this kind: the page that asks has to get that one. */
async function state({ kind }, sitesTab) {
  const { tab, said } = await portalNow(kind);
  if (!tab) return { ok: true, state: 'closed' };
  await Promise.all([tab, sitesTab].map(keep));
  const { sessions = 0, left, since } = await chrome.storage.session.get(['sessions', 'left', 'since']);
  const there = said?.ok && said.me !== left;
  const again = there ? said.stuck : neverCame(tab) && Date.now() - since > SIGN_IN_WITHIN;
  if (!again || sessions >= NEW_SESSIONS) {
    return { ok: true, state: there ? said.state : 'elsewhere' };
  }
  await chrome.storage.session.set({ sessions: sessions + 1, left: said?.me || left, since: Date.now() });
  /* Nobody can sign in with this session, and portal.js has just seen that nobody is. */
  if (there) await chrome.cookies.remove({ url: PORTAL, name: 'JSESSIONID' });
  await chrome.tabs.update(tab.id, { url: SIGN_IN });
  return { ok: true, state: 'elsewhere' };
}

/* ── reading one page of one student ── */

async function until(limit, look, why = 'slow') {
  const end = Date.now() + limit;
  while (Date.now() < end) {
    const seen = await look();
    if (seen) return seen;
    await pause(LOOK_EVERY);
  }
  throw new Trouble(why);
}

/* The tab leaves for the form. The person may just have gone to another page in it: that one is
   given a moment. When it is the portal's and still says nothing, it has crashed, or Chrome shows
   an error in its place. Then it is loaded again. */
async function leave(tab, kind) {
  const go = () => ask(tab, { ask: 'go', kind });
  const left = await until(PAGE_WITHIN, go).catch(() => null);
  if (left) return left;
  const there = await chrome.tabs.get(tab.id).catch(() => null);
  if (!there?.url?.startsWith(PORTAL)) throw new Trouble('closed');
  await chrome.tabs.reload(tab.id);
  return until(FORM_WITHIN, go, 'closed');
}

/* The tab opens the form, sends the number and shows the result, as a person would do it. */
async function ordinary(tab, kind, student) {
  const began = Date.now();
  const before = await leave(tab, kind);
  const form = await until(FORM_WITHIN, async () => {
    const here = await ask(tab, { ask: 'where', kind });
    return here?.ok && here.me !== before.me ? here : null;
  });
  if (form.what !== 'form') throw new Trouble(form.what);
  const sent = await ask(tab, { ask: 'send', kind, student });
  if (!sent?.ok) throw new Trouble(sent?.why || 'no_form');
  const result = await until(RESULT_WITHIN, async () => {
    const here = await ask(tab, { ask: 'take', kind, student });
    return here?.ok && here.me !== form.me ? here : null;
  });
  if (!result.html) throw new Trouble(result.what === 'form' ? 'form_again' : result.what);
  return { html: result.html, form: sent.form, ms: Date.now() - began };
}

/* The quick way, then the ordinary one. Not where that would only say the same, much later, and
   without a connection lose the portal's page in the tab as well. */
const FINAL = new Set(['no_student', 'slow', 'no_connection']);

async function read({ kind, student }) {
  const report = { kind };
  try {
    if (!KINDS.has(kind) || !/^[0-9]{7}$/.test(student)) throw new Trouble('number');
    const tab = await portalTab();
    if (!tab) throw new Trouble('closed');
    let way = 'quick';
    let got = await ask(tab, { ask: 'quick', kind, student });
    if (!got?.ok) {
      Object.assign(report, { quick: got?.why || 'closed', detail: got?.detail });
      if (got?.form) report.form = got.form;
      if (FINAL.has(report.quick)) throw new Trouble(report.quick);
      way = 'ordinary';
      got = await ordinary(tab, kind, student);
    }
    Object.assign(report, { way, form: got.form, ms: got.ms, size: got.html.length });
    return { ok: true, html: got.html, report };
  } catch (error) {
    report.trouble = error.why || String(error).slice(0, 200);
    return { ok: false, why: error.why || 'helper', report };
  }
}

/* ── reading the college's list of sections ── */

async function sections({ year, term, side }) {
  const one = /^1[45][0-9]{2}$/.test(year) && /^[123]$/.test(term) && /^[MF]$/.test(side);
  if (!one) return { ok: false, why: 'helper' };
  const tab = await portalTab();
  const got = tab && (await ask(tab, { ask: 'sections', year, term, side }));
  return got || { ok: false, why: 'closed' };
}

/* ── what the site's pages may ask ── */

/* Chrome loads the helper again from its folder, where a newer version lies. */
async function renew() {
  setTimeout(() => chrome.runtime.reload(), 300); /* The answer goes first. */
  return { ok: true };
}

const DOES = { open, state, read, sections, renew };

function fromTheSite({ frameId, url }) {
  if (frameId !== 0 || !url) return false;
  const { origin, pathname } = new URL(url);
  return SITES.has(origin) && SITE_PAGES.some(page => pathname.startsWith(page));
}

chrome.runtime.onMessage.addListener((message, sender, answer) => {
  if (!fromTheSite(sender) || !Object.hasOwn(DOES, message?.ask)) return false;
  DOES[message.ask](message, sender.tab).then(answer, error =>
    answer({ ok: false, why: 'helper', report: { trouble: String(error).slice(0, 200) } }),
  );
  return true;
});
