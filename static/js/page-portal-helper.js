/* The trial page that reads students from the portal through the Chrome helper: one, or all.

   The helper (chrome_helper/) is asked with messages in this window; only its own script in this
   page answers them. The pages it brings go to this site. Of one student the site says what is new
   in them, and keeps nothing until "Save" is pressed. When all are read, each is kept at once. */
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
  const UNKNOWN = 'The portal showed a page that the helper does not know.';
  const TROUBLE = {
    number: 'A student number has 7 digits.',
    closed: 'The portal’s tab is closed, or shows another site. Close it if it is still there, then open the portal again.',
    signed_out: 'The portal wants you to sign in again. Sign in there, then come back to this page.',
    no_student: 'The portal has no student with this number.',
    slow: 'The portal did not answer in time. Try again in a minute.',
    no_answer: 'The portal answered with an error. Try again in a minute.',
    no_connection: 'The portal could not be reached. Is this computer online?',
    portal_error: 'The portal showed its own error page. Try again in a minute.',
    helper_gone: 'The helper was changed or removed. Reload this page.',
    server: 'This site did not answer. Is it still running on this computer?',
    site_out: 'You are signed out of this site. Reload this page and sign in.',
    busy: 'The site was busy with another import of students or sections.',
    not_stored: 'This site could not store the pages.',
  };
  /* A word of the helper's or of the site's, or the site's own sentence. */
  const inWords = why => TROUBLE[why] || (/^\w*$/.test(why) ? UNKNOWN : why);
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

  /* The helper that Chrome has loaded is not the version that lies in its folder now. */
  let old = false;

  function greet(version) {
    const wanted = root.dataset.version;
    old = version !== wanted;
    const both = `Chrome has version ${version} of it, and this page needs ${wanted}.`;
    mark(q('phHelper'), old ? 'act' : 'ok', old ? both : 'It is in this Chrome.');
    q('phHow').hidden = true;
    q('phOpen').textContent = old ? 'Update the helper' : 'Open the portal';
    q('phOpen').disabled = false;
    allow();
    if (!old) look();
  }

  async function update() {
    q('phOpen').disabled = true;
    allow();
    mark(q('phHelper'), 'act', 'Chrome loads the new version…');
    const { ok, why } = await ask('renew');
    /* The old version's script in this page goes with it, or has gone already: the page needs the
       new one. */
    if (ok || why === 'helper_gone') setTimeout(() => location.reload(), 3000);
    else mark(q('phHelper'), 'act', 'This version cannot update itself. Close Chrome and open it again, then come back to this page.');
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
  /* All are being read, and the person has pressed "Stop". */
  let going = false;
  let stopping = false;
  /* The portal has signed the person out in the middle of it, or its tab is gone: it goes on by
     itself as soon as they are signed in there. */
  let waits = false;
  /* How far the reading of all is, as the site says. Before it has, nobody can begin: that would
     forget who was read already. */
  let list;

  /* Green is only what can be pressed now: in the dark theme a green button that is switched off
     looks like one that works. */
  const green = (button, next = true) => {
    const now = next && !button.disabled;
    button.classList.toggle('btn-primary', now);
    button.classList.toggle('btn-outline-secondary', !now);
  };

  const allow = () => {
    q('phRead').disabled = q('phAnew').disabled = !ready || reading;
    q('phAll').disabled = going ? stopping : !ready || reading || !list;
    green(q('phOpen'), !ready);
    green(q('phAll'));
    green(q('phRead'));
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
    if (ready && waits && !reading) start(false);
    if (state && !ready && state !== 'closed' && left > 0) {
      left -= 1;
      timer = setTimeout(look, LOOK_EVERY);
    }
  }

  q('phOpen').addEventListener('click', async () => {
    if (old) {
      update();
      return;
    }
    await ask('open');
    left = LOOKS;
    look();
  });

  /* Back from the portal's tab, however long it took there. */
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden && !q('phOpen').disabled && !old && !reading) look();
  });

  /* ── the pages, and the site ── */

  /* Both pages of a student, or why there are none. */
  async function bring(student, say = () => {}) {
    const pages = {};
    const report = [];
    for (const [kind, name] of Object.entries(PAGES)) {
      say(`Reading ${name}…`);
      const got = await ask('read', { kind, student });
      report.push(got.report || { kind, trouble: got.why });
      if (!got.ok) return { student, report, why: got.why };
      pages[kind] = got.html;
    }
    return { student, report, pages };
  }

  /* What the site answers: what was asked for, or an error in words. */
  async function site(address, body) {
    const post = {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    };
    let response;
    try {
      response = await fetch(address, body && _injectCsrf(post));
    } catch {
      return { error: TROUBLE.server };
    }
    const found = await response.json().catch(() => ({}));
    /* The page's own answers: what was found, or a refusal with its reason. */
    if (found.ok || (response.status === 400 && found.error)) return found;
    if (response.status === 401) return { error: TROUBLE.site_out };
    return { error: `This site answered with an error (${response.status}).` };
  }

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

  /* Arabic runs its own way in it, and what stands beside it stays where it is. */
  const alone = words => {
    const own = document.createElement('bdi');
    own.textContent = words;
    return own;
  };

  const line = (table, ...cells) => {
    const row = table.tBodies[0].insertRow();
    cells.forEach(({ words, small }, index) => {
      const cell = document.createElement(index ? 'td' : 'th');
      if (!index) cell.scope = 'row';
      cell.append(alone(words));
      if (small) {
        const more = document.createElement('small');
        more.append(alone(small));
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
    q('phWho').replaceChildren(alone(student.name), ` · ${student.id} · ${student.program}`);
    q('phFound').textContent = found.complete
      ? `Read: ${found.courses} courses of the study plan, and ${week.length} ${week.length === 1 ? 'section' : 'sections'} in the timetable of ${found.term}.`
      : `Read: ${found.courses} courses of the study plan. The portal shows no timetable for this student.`;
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
    const sent = await bring(student, busy);
    if (!sent.pages) {
      const { ok } = await site(root.dataset.read, sent);
      busy('');
      said.textContent = TROUBLE[sent.why] || `${UNKNOWN} ${ok ? NOTED : ''}`;
      if (sent.why === 'closed' || sent.why === 'signed_out') look();
      return;
    }
    busy('Comparing it with the site…');
    const found = await site(root.dataset.read, sent);
    busy('');
    if (found.ok) show(found, sent);
    else said.textContent = `The site did not take these pages: ${found.error} ${found.noted ? NOTED : ''}`;
  });

  q('phSave').addEventListener('click', async () => {
    q('phSave').hidden = true;
    q('phKept').textContent = 'Saving…';
    reading = true;
    allow();
    const found = await site(root.dataset.read, { ...shown, save: true });
    reading = false;
    allow();
    q('phKept').textContent = found.saved
      ? 'Saved on this computer. The site has what the portal shows.'
      : `Not saved. ${found.error || ''}`;
    q('phSave').hidden = Boolean(found.saved);
  });

  /* ── all students ── */

  const TITLE = document.title;
  /* Nobody after this student would be read either. */
  const ENDS_IT = new Set(['closed', 'signed_out', 'helper_gone']);
  const GOES_ON = {
    closed: 'The portal’s tab is closed, or shows another site. Press “Open the portal”: the reading then goes on by itself.',
    signed_out: 'The portal has signed you out. Press “Open the portal” and sign in: the reading then goes on by itself.',
  };
  /* How many the last start has settled. One that brought nobody is not repeated by itself: it would
     end and begin for ever. */
  let settled = 0;
  /* So many failed one after the other, who were asked for the first time: it is not them. */
  const IN_A_ROW = 5;
  const some = count => count.toLocaleString('en');
  /* "Stop" ends it. */
  let wake;
  const pause = time =>
    new Promise(done => {
      wake = done;
      setTimeout(done, time);
    });

  /* How many were asked, and what became of them. The minutes are known after some of them only.
     The bar leaves out who failed: they are asked again. */
  function count(minutes) {
    const { total, read, new: fresh, refused, failed } = list;
    const over = read + refused;
    q('phBar').hidden = !total;
    if (!total) return;
    q('phBar').max = total;
    q('phBar').value = over;
    const parts = [
      `${some(read)} read${fresh ? ` (${some(fresh)} with something new)` : ''}`,
      refused && `${some(refused)} refused`,
      failed && `${some(failed)} failed`,
    ];
    const time = minutes ? ` About ${minutes} ${minutes === 1 ? 'minute' : 'minutes'} left.` : '';
    q('phCount').textContent = `${some(over + failed)} of ${some(total)} students: ${parts.filter(Boolean).join(', ')}.${time}`;
    if (going) document.title = `${Math.floor((100 * over) / total)}% · ${TITLE}`;
  }

  /* Asks the site how far it is, or (with a body) for a new list. What goes wrong is given back. */
  async function renew(body) {
    const found = await site(root.dataset.list, body);
    if (!found.ok) return found.error;
    list = found;
    count();
    q('phNotRead').hidden = !list.not_read.length;
    q('phNotRead').querySelector('tbody').replaceChildren();
    for (const { id, name, program, why } of list.not_read) {
      line(q('phNotRead').querySelector('table'), { words: name, small: `${id} · ${program}` }, { words: inWords(why) });
    }
    return '';
  }

  /* One after the other. Gives back why it ended before the last. */
  async function through(students, most = Infinity) {
    const began = Date.now();
    let failed = 0;
    for (const [index, student] of students.entries()) {
      if (stopping) return 'Stopped.';
      const sent = await bring(student);
      if (ENDS_IT.has(sent.why)) return sent.why;
      const found = await site(root.dataset.read, { ...sent, list: true });
      if (!found.ok) return found.error;
      Object.assign(list, found);
      if (found.state !== 'failed') settled += 1;
      const each = (Date.now() - began) / (index + 1);
      count(index < 9 ? 0 : Math.ceil((each * (students.length - index - 1)) / 60000));
      failed = found.state === 'failed' ? failed + 1 : 0;
      if (failed === most) return `${most} students failed one after the other. Wait a few minutes before you go on.`;
      if (failed) await pause(Math.min(failed, IN_A_ROW) * 5000);
    }
    return '';
  }

  const begun = () => list.left.length + list.again.length > 0;

  /* The other tabs of this page are told when it begins here: none of them waits any more. Stopped
     here, it would begin there by itself. */
  const ELSEWHERE = 'They are being read in another tab of this page.';
  const tabs = new BroadcastChannel('portal-list');
  tabs.addEventListener('message', () => {
    if (!waits) return;
    waits = false;
    document.title = TITLE;
    q('phListSaid').textContent = ELSEWHERE;
  });

  async function readAll(anew) {
    going = reading = true;
    stopping = false;
    settled = 0;
    tabs.postMessage('begins');
    q('phAll').textContent = 'Stop';
    q('phAnew').hidden = true;
    q('phListSaid').textContent = '';
    /* What is shown of one student will be older than what is saved now. */
    q('phResult').hidden = true;
    allow();
    /* Asked first: in another tab it may have gone on, or come to its end, since this page was
       opened. A button that says "Go on" never begins anew. */
    const goesOn = begun();
    let why = await renew();
    if (!why && (anew || !(goesOn || begun()))) why = await renew({});
    why ||= await through(list.left, IN_A_ROW);
    /* Whoever failed is asked once more, now that some time has passed. Each of them: they stood
       here and there on the list, so it says nothing that they fail one after the other now. */
    why ||= await renew();
    if (!why && list.again.length) {
      q('phListSaid').textContent = 'Now once more for those who failed.';
      why = await through(list.again);
    }
    const lost = await renew();
    why ||= lost;
    going = reading = false;
    /* Said at the very end: until here the person could press "Stop". */
    waits = settled > 0 && !stopping && Object.hasOwn(GOES_ON, why);
    const ended = why ? 'Stopped' : 'Finished';
    document.title = `${waits ? 'Waiting for you' : ended} · ${TITLE}`;
    offer();
    const end = list.failed ? 'Everybody was asked. “Go on” asks again for those who failed.' : 'Finished.';
    q('phListSaid').textContent = (waits ? GOES_ON[why] : TROUBLE[why] || why) || end;
    allow();
    look();
  }

  function offer() {
    q('phAll').textContent = begun() ? 'Go on' : 'Read all students';
    q('phAnew').hidden = !begun();
  }

  /* One tab of this page at a time, or each student would be read twice. */
  const start = anew =>
    navigator.locks.request('portal-list', { ifAvailable: true }, lock => {
      if (lock) return readAll(anew);
      q('phListSaid').textContent = ELSEWHERE;
      return null;
    });

  q('phAll').addEventListener('click', ({ detail }) => {
    /* The second press of a double click would stop what the first has begun. */
    if (detail > 1) return;
    if (!going) {
      start(false);
      return;
    }
    stopping = true;
    q('phAll').textContent = 'Stopping…';
    allow();
    wake?.();
  });
  q('phAnew').addEventListener('click', () => start(true));

  /* Chrome asks before the page is left. */
  window.addEventListener('beforeunload', event => {
    if (going) event.preventDefault();
  });

  renew().then(lost => {
    q('phListSaid').textContent = lost;
    if (!lost) offer();
    allow();
  });
})();
