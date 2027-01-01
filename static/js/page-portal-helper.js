/* The trial page that reads one student from the portal through the Chrome helper.

   The helper (chrome_helper/) is asked with messages in this window; only its own script in this
   page answers them. The pages it brings go to this site, which says what is new in them, and
   keeps nothing until "Save" is pressed. */
(() => {
  'use strict';

  const q = id => document.getElementById(id);
  const root = q('phRoot');
  const HELPER = 'student-pages-helper';
  const LOOK_EVERY = 2000;
  /* Ten minutes to sign in. After that the portal is not asked any more until the next press. */
  const LOOKS = 300;

  const PORTAL = {
    closed: 'Not open yet.',
    elsewhere: 'Sign in there, in its own tab. This page notices it. If that tab stays empty, close it and press the button again.',
    signed_out: 'Sign in there, in its own tab. This page notices it.',
    slow: 'The portal is slow to answer. Still looking…',
    portal_error: 'The portal shows its own error page. Wait a minute, then press the button again.',
    other: 'The portal does not show the page that asks for a student number. Press the button again.',
    ready: 'You are signed in there.',
  };
  const NOTED = 'What happened is noted on this computer, so that it can be looked into.';
  const TROUBLE = {
    number: 'A student number has 7 digits.',
    closed: 'The portal’s tab is closed, or shows another site. Close it if it is still there, then open the portal again.',
    signed_out: 'The portal wants you to sign in again. Sign in there, then read again.',
    no_student: 'The portal has no student with this number.',
    slow: 'The portal did not answer in time. Try again in a minute.',
    no_answer: 'The portal answered with an error. Try again in a minute.',
    portal_error: 'The portal showed its own error page. Try again in a minute.',
    helper_gone: 'The helper was changed or removed. Reload this page.',
    server: 'This site did not answer. Is it still running on this computer?',
    site_out: 'You are signed out of this site. Reload this page and sign in.',
  };
  const PAGES = { plan: 'the study plan', timetable: 'the timetable' };

  /* ── the helper ── */

  const waiting = new Map();
  let asked = 0;

  const ask = (what, more) =>
    new Promise(done => {
      asked += 1;
      waiting.set(asked, done);
      window.postMessage({ to: HELPER, id: asked, ask: what, ...more }, location.origin);
    });

  function mark(row, state, words) {
    row.dataset.state = state;
    row.querySelector('[role="status"]').textContent = words;
  }

  function greet(version) {
    const wanted = root.dataset.version;
    const good = version === wanted;
    const old = `Chrome has version ${version} and this page needs ${wanted}. Press the round arrow on its card in chrome://extensions, then reload this page.`;
    mark(q('phHelper'), good ? 'ok' : 'act', good ? 'It is in this Chrome.' : old);
    q('phHow').hidden = true;
    q('phOpen').disabled = !good;
    if (good) look();
  }

  window.addEventListener('message', event => {
    if (event.source !== window || event.origin !== location.origin) return;
    const { from, hello, id, answer } = event.data || {};
    if (from !== HELPER) return;
    if (hello) greet(hello);
    waiting.get(id)?.(answer);
    waiting.delete(id);
  });

  setTimeout(() => {
    if (q('phHelper').dataset.state) return;
    mark(q('phHelper'), 'act', 'It is not in this Chrome yet.');
    q('phHow').hidden = false;
  }, 1500);

  /* ── the portal ── */

  let timer;
  let left = 0;
  let turn = 0;
  let ready = false;
  let reading = false;

  const allow = () => {
    q('phRead').disabled = !ready || reading;
  };

  async function look() {
    clearTimeout(timer);
    turn += 1;
    const mine = turn;
    const { state, why } = await ask('state');
    if (mine !== turn) return; /* It was asked again meanwhile. */
    ready = state === 'ready';
    mark(q('phPortal'), ready ? 'ok' : 'act', PORTAL[state] || TROUBLE[why] || PORTAL.other);
    allow();
    /* One main button at a time. */
    q('phOpen').className = ready ? 'btn btn-outline-secondary' : 'btn btn-primary';
    if (state && !ready && state !== 'closed' && left > 0) {
      left -= 1;
      timer = setTimeout(look, LOOK_EVERY);
    }
  }

  q('phOpen').addEventListener('click', async () => {
    await ask('open');
    left = LOOKS;
    look();
  });

  /* Back from the portal's tab, however long it took there. */
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden && !q('phOpen').disabled && !reading) look();
  });

  /* ── one student ── */

  const said = q('phSaid');
  let clock;

  /* What is being done, with the seconds beside it, which are not read out. */
  function busy(words) {
    clearInterval(clock);
    said.textContent = words;
    reading = Boolean(words);
    allow();
    if (!words) return;
    const began = Date.now();
    const seconds = document.createElement('span');
    seconds.setAttribute('aria-hidden', 'true');
    said.append(' ', seconds);
    clock = setInterval(() => {
      seconds.textContent = `${Math.round((Date.now() - began) / 1000)} s`;
    }, 1000);
  }

  async function send(body) {
    let response;
    try {
      response = await fetch(
        root.dataset.read,
        _injectCsrf({
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
        }),
      );
    } catch {
      return { error: TROUBLE.server };
    }
    const found = await response.json().catch(() => ({}));
    /* The page's own answers: what was found, or a refusal that is noted with its reason. */
    if (found.ok || found.noted) return found;
    if (response.status === 401) return { error: TROUBLE.site_out };
    return { error: `This site answered with an error (${response.status}).` };
  }

  const line = (table, ...cells) => {
    const row = table.tBodies[0].insertRow();
    cells.forEach(({ words, small }, index) => {
      const cell = document.createElement(index ? 'td' : 'th');
      if (!index) cell.scope = 'row';
      cell.dir = 'auto';
      cell.textContent = words;
      if (small) {
        const more = document.createElement('small');
        more.textContent = small;
        cell.append(more);
      }
      row.append(cell);
    });
  };

  /* What is on the screen, as it was sent: "Save" sends the same, and nothing else. */
  let shown;

  function show(found, sent) {
    shown = sent;
    const { student, week, changes } = found;
    /* An Arabic name would take the number to its other side. */
    const name = document.createElement('bdi');
    name.textContent = student.name;
    q('phWho').replaceChildren(name, ` · ${student.id} · ${student.program}`);
    q('phFound').textContent = found.complete
      ? `Read: ${found.courses} courses of the study plan, and ${week.length} ${week.length === 1 ? 'section' : 'sections'} in the timetable of ${found.term}.`
      : `Read: ${found.courses} courses of the study plan. The portal shows no timetable for this student and does not say of which term, so this page does not save it.`;
    q('phWeek').hidden = !week.length;
    q('phWeek').tBodies[0].replaceChildren();
    for (const one of week) {
      line(
        q('phWeek'),
        { words: one.course, small: one.name },
        { words: one.section },
        { words: one.times || 'No time yet' },
      );
    }
    q('phSame').hidden = changes.length > 0;
    q('phNew').hidden = !changes.length;
    q('phNew').tBodies[0].replaceChildren();
    for (const { part, what, before, after } of changes) {
      line(q('phNew'), { words: what, small: part }, { words: before || '—' }, { words: after || '—' });
    }
    q('phKeep').hidden = !found.complete;
    q('phSave').hidden = false;
    q('phKept').textContent = '';
    q('phResult').hidden = false;
    q('phWho').focus();
  }

  q('phForm').addEventListener('submit', async event => {
    event.preventDefault();
    if (q('phRead').disabled) return;
    const student = q('phNumber').value.trim();
    const valid = /^[0-9]{7}$/.test(student);
    q('phNumber').setAttribute('aria-invalid', String(!valid));
    q('phResult').hidden = true;
    if (!valid) {
      said.textContent = TROUBLE.number;
      q('phNumber').focus();
      return;
    }
    const pages = {};
    const report = [];
    for (const [kind, name] of Object.entries(PAGES)) {
      busy(`Reading ${name}…`);
      const got = await ask('read', { kind, student });
      report.push(got.report || { kind, trouble: got.why });
      if (!got.ok) {
        const { ok } = await send({ student, report });
        busy('');
        const unknown = `The portal showed a page that the helper does not know. ${ok ? NOTED : ''}`;
        said.textContent = TROUBLE[got.why] || unknown;
        if (got.why === 'closed' || got.why === 'signed_out') look();
        return;
      }
      pages[kind] = got.html;
    }
    busy('Comparing it with the site…');
    const sent = { student, pages, report };
    const found = await send(sent);
    busy('');
    if (found.ok) show(found, sent);
    else said.textContent = `The site did not take these pages: ${found.error} ${found.noted ? NOTED : ''}`;
  });

  q('phSave').addEventListener('click', async () => {
    q('phSave').hidden = true;
    q('phKept').textContent = 'Saving…';
    reading = true;
    allow();
    const found = await send({ ...shown, save: true });
    reading = false;
    allow();
    q('phKept').textContent = found.saved
      ? 'Saved on this computer. The site has what the portal shows.'
      : `Not saved. ${found.error || ''}`;
    q('phSave').hidden = Boolean(found.saved);
  });
})();
