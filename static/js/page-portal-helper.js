/* "Read students from the portal" (core/portal_helper_views.py): all students, those of a file, or
   one, through the Chrome helper.

   The helper (core/chrome_helper/) is asked through portal-helper.js. The pages it brings go to
   this site. Of one student the site says what is new in them, and keeps nothing until "Save" is
   pressed. When many are read, each is kept at once. */
(() => {
  'use strict';

  const q = id => document.getElementById(id);
  const root = q('phRoot');
  const AR = document.documentElement.lang === 'ar';
  const { hello, ask, isOld, STATE, UNKNOWN } = window.PortalHelper;
  const LOOK_EVERY = 2000;
  /* Ten minutes to sign in. After that the portal is not asked any more until the next press. */
  const LOOKS = 300;
  /* So many failed one after the other, who were asked for the first time: it is not them. */
  const IN_A_ROW = 5;
  /* The line to this site breaks now and then, and the site is away for a moment while it is
     renewed. A student of the list is then handed in again after each of these. */
  const SITE_BACK_AFTER = [2000, 10000, 30000];

  /* A sentence of the scrape's own is in English also on an Arabic page, and keeps its order. */
  const isolate = text => (AR ? `\u2068${text}\u2069` : text);

  const WORDS = AR ? {
    here: 'موجود في متصفح Chrome هذا.',
    none: 'غير موجود في متصفح Chrome هذا بعد.',
    older: (version, wanted) => `إصداره في Chrome هو ${version}، وتحتاج هذه الصفحة إلى الإصدار ${wanted}.`,
    loading: 'يحمّل Chrome الإصدار الجديد…',
    cannotUpdate: 'لا يستطيع هذا الإصدار تحديث نفسه. أغلق Chrome وافتحه من جديد، ثم ارجع إلى هذه الصفحة.',
    open: 'فتح البوابة', update: 'تحديث المساعد',
    reading: { plan: 'جارٍ قراءة الخطة الدراسية…', timetable: 'جارٍ قراءة الجدول…' },
    comparing: 'جارٍ المقارنة ببيانات الموقع…',
    notTaken: 'لم يقبل الموقع هذه الصفحات:',
    noted: 'سُجّل ما حدث في سجل التدقيق.',
    siteError: status => `ردّ هذا الموقع بخطأ (${status}).`,
    seconds: n => `${n} ث`,
    found: { courses: 'مقررات الخطة الدراسية', term: 'الفصل', sections: 'الشعب' },
    saving: 'جارٍ الحفظ…', saved: 'تم الحفظ.', notSaved: 'لم يُحفظ شيء.',
    lost: 'لم يصل رد هذا الموقع. اقرأ بيانات الطالب مرة أخرى لترى هل حُفظت.',
    checking: 'جارٍ فحص الملف…',
    readAll: 'قراءة جميع الطلاب', readThese: 'قراءة هؤلاء الطلاب',
    goOn: 'متابعة', stop: 'إيقاف', stopping: 'جارٍ الإيقاف…',
    counts: { students: 'الطلاب', read: 'قُرئ', fresh: 'لديه جديد', refused: 'رُفض', failed: 'تعذّر', minutes: 'الدقائق المتبقية' },
    of: (one, all) => `${one} من ${all}`, about: n => `نحو ${n}`,
    keepOpen: 'أبقِ هذه الصفحة وتبويب البوابة مفتوحين.',
    onceMore: 'تُعاد الآن قراءة من تعذّرت قراءتهم.',
    finished: 'اكتملت القراءة.', stopped: 'توقفت القراءة.',
    someFailed: 'سُئل عن الجميع. تعيد «متابعة» قراءة من تعذّرت قراءتهم.',
    inARow: n => `تعذّرت قراءة ${n} طلاب على التوالي. انتظر بضع دقائق قبل المتابعة.`,
    elsewhere: 'تجري قراءة طلاب في تبويب آخر من هذه الصفحة.',
    title: { waits: 'بانتظارك', stopped: 'توقفت', finished: 'اكتملت' },
  } : {
    here: 'It is in this Chrome.',
    none: 'It is not in this Chrome yet.',
    older: (version, wanted) => `Chrome has version ${version} of it, and this page needs ${wanted}.`,
    loading: 'Chrome loads the new version…',
    cannotUpdate: 'This version cannot update itself. Close Chrome and open it again, then come back to this page.',
    open: 'Open the portal', update: 'Update the helper',
    reading: { plan: 'Reading the study plan…', timetable: 'Reading the timetable…' },
    comparing: 'Comparing it with the site…',
    notTaken: 'The site did not take these pages:',
    noted: 'What happened is noted in the audit log.',
    siteError: status => `This site answered with an error (${status}).`,
    seconds: n => `${n} s`,
    found: { courses: 'Courses of the study plan', term: 'Term', sections: 'Sections' },
    saving: 'Saving…', saved: 'Saved.', notSaved: 'Nothing was saved.',
    lost: 'No answer came from this site. Read the student again to see whether it was saved.',
    checking: 'Checking the file…',
    readAll: 'Read all students', readThese: 'Read these students',
    goOn: 'Go on', stop: 'Stop', stopping: 'Stopping…',
    counts: { students: 'Students', read: 'Read', fresh: 'With something new', refused: 'Refused', failed: 'Failed', minutes: 'Minutes left' },
    of: (one, all) => `${one} of ${all}`, about: n => `about ${n}`,
    keepOpen: 'Keep this page and the portal’s tab open.',
    onceMore: 'Now once more for those who failed.',
    finished: 'Finished.', stopped: 'Stopped.',
    someFailed: 'Everybody was asked. “Go on” asks again for those who failed.',
    inARow: n => `${n} students failed one after the other. Wait a few minutes before you go on.`,
    elsewhere: 'Students are being read in another tab of this page.',
    title: { waits: 'Waiting for you', stopped: 'Stopped', finished: 'Finished' },
  };

  /* How it stands in the portal's tab. */
  const PORTAL = {
    ...STATE,
    other: AR
      ? 'لا تعرض البوابة الصفحة التي تطلب رقم الطالب. اضغط الزر مرة أخرى.'
      : 'The portal does not show the page that asks for a student number. Press the button again.',
  };

  /* Why a student was not read or not kept, or a file not taken: the words of the helper, and of the
     site. */
  const TROUBLE = { ...window.PortalHelper.TROUBLE, ...(AR ? {
    number: 'رقم الطالب من 7 أرقام.',
    file: 'تعذّر على Chrome فتح هذا الملف. إن كان مفتوحاً في برنامج آخر فأغلقه فيه، ثم اختره مرة أخرى.',
    no_student: 'لا يوجد في البوابة طالب بهذا الرقم.',
    server: 'لم يرد هذا الموقع. حاول مرة أخرى بعد دقيقة.',
    site_out: 'انتهت جلستك في هذا الموقع. أعد تحميل هذه الصفحة وسجّل الدخول.',
    busy: 'كان الموقع مشغولاً باستيراد آخر للطلاب أو الشعب. حاول مرة أخرى.',
    not_stored: 'تعذّر على هذا الموقع حفظ الصفحات.',
    not_ours: 'هذا الرقم ليس ضمن الطلاب الذين يقرأ الموقع بياناتهم من البوابة.',
    not_listed: 'هذا الطالب لم يعد في القائمة. أعد تحميل هذه الصفحة.',
    has_result: 'صدرت لهذا الطالب نتيجة من هذا الفصل، ولم يصبح الفصل القادم فصل التخطيط بعد، فلا تُحفظ بياناته.',
    results_out: 'صدرت نتائج هذا الفصل، ولم يصبح الفصل القادم فصل التخطيط بعد، فلا يُحفظ شيء.',
  } : {
    number: 'A student number has 7 digits.',
    file: 'Chrome could not open this file. If it is open in another program, close it there and choose it again.',
    no_student: 'The portal has no student with this number.',
    server: 'This site did not answer. Try again in a minute.',
    site_out: 'You are signed out of this site. Reload this page and sign in.',
    busy: 'The site was busy with another import of students or sections. Try again.',
    not_stored: 'This site could not store the pages.',
    not_ours: 'This number is not among the students the site reads from the portal.',
    not_listed: 'This student is not on the list any more. Reload this page.',
    has_result: 'This student already has a result of this term, and the next term is not the planning term yet. So they are not saved.',
    results_out: 'The results of this term are out, and the next term is not the planning term yet. So nothing is saved.',
  }) };
  /* A word of the helper's or of the site's, or the site's own sentence. */
  const inWords = why => TROUBLE[why] || (/^\w*$/.test(why) ? UNKNOWN : isolate(why));

  /* Nobody after this student would be read either. The reading goes on by itself once the person
     has done what this says. */
  const GOES_ON = AR ? {
    closed: 'تبويب البوابة مغلق، أو يعرض موقعاً آخر. اضغط «فتح البوابة» وستستمر القراءة تلقائياً.',
    signed_out: 'أنهت البوابة جلستك. اضغط «فتح البوابة» وسجّل الدخول، وستستمر القراءة تلقائياً.',
  } : {
    closed: 'The portal’s tab is closed, or shows another site. Press “Open the portal”: the reading then goes on by itself.',
    signed_out: 'The portal has signed you out. Press “Open the portal” and sign in: the reading then goes on by itself.',
  };
  const ENDS_IT = new Set([...Object.keys(GOES_ON), 'helper_gone']);

  /* ── the helper ── */

  function mark(row, state, words) {
    row.dataset.state = state;
    row.querySelector('[role="status"]').textContent = words;
  }

  /* Chrome has an older helper than this page needs. */
  let old = false;
  /* What it was to become when it was last loaded again from its folder. */
  const WAS_RENEWED = 'portal-helper-renewed';

  function greet(version) {
    const wanted = root.dataset.version;
    old = isOld(version, wanted);
    mark(q('phHelper'), old ? 'act' : 'ok', old ? WORDS.older(version, wanted) : WORDS.here);
    q('phHow').hidden = true;
    q('phNewer').hidden = !old || sessionStorage.getItem(WAS_RENEWED) !== wanted;
    q('phOpen').textContent = old ? WORDS.update : WORDS.open;
    q('phOpen').disabled = false;
    allow();
    if (!old) look();
  }

  async function update() {
    q('phOpen').disabled = true;
    allow();
    mark(q('phHelper'), 'act', WORDS.loading);
    sessionStorage.setItem(WAS_RENEWED, root.dataset.version);
    const { ok, why } = await ask('renew');
    /* The old version's script in this page goes with it, or has gone already: the page needs the
       new one. */
    if (ok || why === 'helper_gone') setTimeout(() => location.reload(), 3000);
    else mark(q('phHelper'), 'act', WORDS.cannotUpdate);
  }

  hello.then(greet);

  setTimeout(() => {
    if (q('phHelper').dataset.state) return;
    mark(q('phHelper'), 'act', WORDS.none);
    q('phHow').hidden = false;
  }, 1500);

  /* ── the portal ── */

  let timer;
  let left = 0;
  let turn = 0;
  let ready = false;
  let reading = false;

  /* The lists that are read one student after the other: all students, and those of a file. Each has
     its button, what is said under it, and the names of its parts beside that (portal_list.html).
     `as` tells the site whose list a student is handed in for. `far` is how far the reading is, as
     the site says: before it has, nobody can begin, which would forget who was read already. */
  const ALL = { as: true, address: root.dataset.list, go: q('phAll'), said: q('phListSaid'), of: 'ph' };
  const FILE = { as: 'file', address: root.dataset.file, go: q('phFileRead'), said: q('phFileSaid'), of: 'phFile' };
  const begun = ({ far }) => Boolean(far) && far.left.length + far.again.length > 0;
  /* The one that is being read, and whether the person has pressed "Stop". */
  let going;
  let stopping = false;
  /* The portal has signed the person out in the middle of this one, or its tab is gone: it goes on by
     itself as soon as they are signed in there. */
  let waits;
  /* The file whose students the button would read: the site has looked at it. Until it has, the
     button does nothing: it would still be the one of the file before. */
  let chosen;
  let checking = false;

  /* Green is one button at a time, the next to press: and never one that is switched off, which in
     the dark theme would look like one that works. */
  const green = (button, next) => {
    const now = next && !button.disabled;
    button.classList.toggle('btn-primary', now);
    button.classList.toggle('btn-outline-secondary', !now);
  };

  const allow = () => {
    q('phRead').disabled = q('phAnew').disabled = !ready || reading;
    q('phFileBox').inert = going === FILE;
    const toSave = !q('phResult').hidden && !q('phSave').hidden;
    green(q('phOpen'), !ready && !toSave);
    const next = chosen || begun(FILE) ? FILE : ALL;
    for (const one of [ALL, FILE]) {
      const not = !ready || reading || !one.far || (one === FILE && checking);
      one.go.disabled = one === going ? stopping : not;
      green(one.go, one === next && !going && !toSave);
    }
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
    if (ready && waits && !reading) start(waits);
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
    for (const [kind, words] of Object.entries(WORDS.reading)) {
      say(words);
      const got = await ask('read', { kind, student });
      report.push(got.report || { kind, trouble: got.why });
      if (!got.ok) return { student, report, why: got.why };
      pages[kind] = got.html;
    }
    return { student, report, pages };
  }

  /* What the site answers: what was asked for, or an error, in a word of TROUBLE or in a sentence.
     `away`: another try in a moment may be enough. */
  async function site(address, body) {
    const post = body instanceof FormData ? { method: 'POST', body } : {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    };
    let response;
    try {
      response = await fetch(address, body && _injectCsrf(post));
    } catch {
      return { error: 'server', away: true };
    }
    const { status } = response;
    const found = await response.json().catch(() => ({}));
    /* The page's own answers: what was found, or a refusal with its reason. */
    if (found.ok || ((status === 400 || status === 409) && found.error)) return found;
    if (status === 401) return { error: 'site_out' };
    return { error: WORDS.siteError(status), away: status > 501 && status < 505 };
  }

  /* ── what was found ── */

  /* Arabic runs its own way in it, and what stands beside it stays where it is. The hours of a class
     are never parted. */
  const alone = words => {
    const own = document.createElement('bdi');
    words.split(/(\d\d:\d\d–\d\d:\d\d)/).forEach((part, index) => {
      const hours = Object.assign(document.createElement('span'), { className: 'ph-hours' });
      hours.append(part);
      own.append(index % 2 ? hours : part);
    });
    return own;
  };

  const facts = (place, named) => {
    const pairs = named.map(([name, value]) => {
      const pair = document.createElement('div');
      pair.append(document.createElement('dt'), document.createElement('dd'));
      pair.firstChild.textContent = name;
      pair.lastChild.textContent = value;
      return pair;
    });
    place.replaceChildren(...pairs);
  };

  /* On a phone a row is a card, and each value has the name of its column over it. */
  const line = (table, ...cells) => {
    const row = table.tBodies[0].insertRow();
    row.setAttribute('role', 'row');
    cells.forEach(({ words, small }, index) => {
      const cell = document.createElement(index ? 'td' : 'th');
      cell.setAttribute('role', index ? 'cell' : 'rowheader');
      if (index) cell.dataset.label = table.tHead.rows[0].cells[index].textContent;
      else cell.scope = 'row';
      cell.append(alone(words));
      if (small) {
        const more = document.createElement('small');
        more.append(alone(small));
        cell.append(more);
      }
      row.append(cell);
    });
  };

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
      seconds.textContent = WORDS.seconds(Math.round((Date.now() - began) / 1000));
    }, 1000);
  }

  /* What is on the screen, as it was sent: "Save" sends the same, and nothing else. */
  let shown;

  function show(found, sent) {
    shown = sent;
    const { student, week, changes } = found;
    q('phWho').replaceChildren(alone(student.name), ` · ${student.id} · ${student.program}`);
    const courses = [WORDS.found.courses, found.courses];
    facts(q('phFound'), found.complete ? [courses, [WORDS.found.term, found.term], [WORDS.found.sections, week.length]] : [courses]);
    q('phNoWeek').hidden = found.complete;
    q('phWeek').hidden = !week.length;
    q('phWeekTitle').hidden = found.complete && !week.length;
    q('phWeek').tBodies[0].replaceChildren();
    for (const one of week) {
      line(q('phWeek'), { words: one.course, small: one.name }, { words: one.section }, { words: one.times });
    }
    q('phSame').hidden = changes.length > 0;
    q('phNew').hidden = !changes.length;
    q('phNew').tBodies[0].replaceChildren();
    for (const { part, what, before, after } of changes) {
      line(q('phNew'), { words: what, small: part }, { words: before || '—' }, { words: after || '—' });
    }
    q('phSave').hidden = Boolean(found.waits);
    q('phKept').textContent = TROUBLE[found.waits] || '';
    q('phResult').hidden = false;
    allow();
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
      allow();
      q('phNumber').focus();
      return;
    }
    const sent = await bring(student, busy);
    if (!sent.pages) {
      const { ok } = await site(root.dataset.read, sent);
      busy('');
      said.textContent = TROUBLE[sent.why] || `${UNKNOWN} ${ok ? WORDS.noted : ''}`;
      if (Object.hasOwn(GOES_ON, sent.why)) look();
      return;
    }
    busy(WORDS.comparing);
    const found = await site(root.dataset.read, sent);
    busy('');
    if (found.ok) show(found, sent);
    else said.textContent = found.noted ? `${WORDS.notTaken} ${inWords(found.error)} ${WORDS.noted}` : inWords(found.error);
  });

  q('phSave').addEventListener('click', async () => {
    q('phSave').hidden = true;
    q('phKept').textContent = WORDS.saving;
    reading = true;
    allow();
    const found = await site(root.dataset.read, { ...shown, save: true });
    reading = false;
    /* Without an answer nobody here knows whether it was saved. */
    const not = found.away ? WORDS.lost : `${WORDS.notSaved} ${inWords(found.error)}`;
    q('phKept').textContent = found.saved ? WORDS.saved : not;
    q('phSave').hidden = Boolean(found.saved);
    allow();
  });

  /* ── many students ── */

  const TITLE = document.title;
  /* How many the last start has settled. One that brought nobody is not repeated by itself: it would
     end and begin for ever. */
  let settled = 0;
  const some = count => count.toLocaleString('en');
  const part = (one, name) => q(one.of + name);
  /* "Stop" ends it. */
  let wake;
  const pause = time =>
    new Promise(done => {
      wake = done;
      setTimeout(done, time);
    });

  /* How many were asked, and what became of them. The minutes are known after some of them only.
     The bar leaves out who failed: they are asked again. */
  function count(one, minutes) {
    const { total, read, new: fresh, refused, failed } = one.far;
    const { counts } = WORDS;
    const over = read + refused;
    part(one, 'List').hidden = !total;
    if (!total) return;
    part(one, 'Bar').max = total;
    part(one, 'Bar').value = over;
    const named = [
      [counts.students, WORDS.of(some(over + failed), some(total))],
      [counts.read, some(read)],
      [counts.fresh, some(fresh)],
      [counts.refused, some(refused)],
      [counts.failed, some(failed)],
    ];
    if (minutes) named.push([counts.minutes, WORDS.about(some(minutes))]);
    facts(part(one, 'Count'), named);
    if (one === going) document.title = `${Math.floor((100 * over) / total)}% · ${TITLE}`;
  }

  /* Asks the site how far it is, or (with a body) for a new list. What goes wrong is given back. */
  async function renew(one, body) {
    const found = await site(one.address, body);
    if (!found.ok) return found.error;
    one.far = found;
    count(one);
    if (found.file) part(one, 'ListName').replaceChildren(alone(found.file));
    q('phAdvisors').hidden = !found.new_advisors;
    q('phAdvisors').querySelector('strong').textContent = some(found.new_advisors);
    const not = part(one, 'NotRead');
    not.hidden = !found.not_read.length;
    not.querySelector('tbody').replaceChildren();
    for (const { id, name, program, why } of found.not_read) {
      /* Whoever is not on the site has no name here. */
      const who = name ? { words: name, small: `${id} · ${program}` } : { words: id, small: program };
      line(not.querySelector('table'), who, { words: inWords(why) });
    }
    return '';
  }

  async function handIn(one, pages) {
    const sent = { ...pages, list: one.as };
    let found = await site(root.dataset.read, sent);
    for (const time of SITE_BACK_AFTER) {
      if (!found.away || stopping) break;
      await pause(time);
      found = await site(root.dataset.read, sent);
    }
    return found;
  }

  /* One after the other. Gives back why it ended before the last. */
  async function through(one, students, most = Infinity) {
    const began = Date.now();
    let failed = 0;
    for (const [index, student] of students.entries()) {
      if (stopping) return WORDS.stopped;
      const pages = await bring(student);
      if (ENDS_IT.has(pages.why)) return pages.why;
      const found = await handIn(one, pages);
      if (!found.ok) return found.error;
      Object.assign(one.far, found);
      if (found.state !== 'failed') settled += 1;
      const each = (Date.now() - began) / (index + 1);
      count(one, index < 9 ? 0 : Math.ceil((each * (students.length - index - 1)) / 60000));
      failed = found.state === 'failed' ? failed + 1 : 0;
      if (failed === most) return WORDS.inARow(most);
      if (failed) await pause(Math.min(failed, IN_A_ROW) * 5000);
    }
    return '';
  }

  /* The other tabs of this page are told when it begins here: none of them waits any more. Stopped
     here, it would begin there by itself. */
  const tabs = new BroadcastChannel('portal-list');
  tabs.addEventListener('message', () => {
    if (!waits) return;
    waits.said.textContent = WORDS.elsewhere;
    waitNoMore();
  });
  const waitNoMore = () => {
    waits = null;
    document.title = TITLE;
  };

  /* `anew`: what makes its new list. */
  async function read(one, anew) {
    going = one;
    reading = true;
    stopping = false;
    settled = 0;
    tabs.postMessage('begins');
    one.go.textContent = WORDS.stop;
    if (one === ALL) q('phAnew').hidden = true;
    one.said.textContent = WORDS.keepOpen;
    /* What is shown of one student will be older than what is saved now. What comes of this list is
       in sight, over the other one. */
    q('phResult').hidden = true;
    q('phAdvisors').after(part(one, 'List'));
    part(one, 'List').parentElement.scrollTop = 0;
    allow();
    /* Asked first: in another tab it may have gone on, or come to its end, since this page was
       opened. A button that says "Go on" never begins anew. */
    const goesOn = begun(one);
    let why = await renew(one);
    if (!why && (anew || !(goesOn || begun(one)))) why = await renew(one, anew || {});
    /* The site has its list now. */
    if (!why && one === FILE) lookIntoTheBox();
    why ||= await through(one, one.far.left, IN_A_ROW);
    /* Whoever failed is asked once more, now that some time has passed. Each of them: they stood
       here and there on the list, so it says nothing that they fail one after the other now. */
    why ||= await renew(one);
    if (!why && one.far.again.length) {
      one.said.textContent = WORDS.onceMore;
      why = await through(one, one.far.again);
    }
    const lost = await renew(one);
    why ||= lost;
    going = null;
    reading = false;
    /* Said at the very end: until here the person could press "Stop". */
    waits = settled > 0 && !stopping && Object.hasOwn(GOES_ON, why) ? one : null;
    const { title } = WORDS;
    document.title = `${waits ? title.waits : why ? title.stopped : title.finished} · ${TITLE}`;
    const end = one.far.failed ? WORDS.someFailed : WORDS.finished;
    one.said.textContent = (waits ? GOES_ON[why] : why && inWords(why)) || end;
    allow();
    offer();
    look();
    /* Chosen meanwhile, in a window for files that was open before this list went on by itself. */
    if (one === FILE && q('phFile').files.length) lookIntoTheBox();
  }

  /* What the buttons would do. The list that is being read has "Stop" meanwhile. */
  function offer() {
    if (going !== ALL) {
      q('phAll').textContent = begun(ALL) ? WORDS.goOn : WORDS.readAll;
      q('phAnew').hidden = !begun(ALL);
    }
    if (going !== FILE) {
      q('phFileRead').textContent = chosen ? WORDS.readThese : WORDS.goOn;
      const nothing = !chosen && !begun(FILE);
      /* With the keyboard one goes on from the box, and not from the top of the page. */
      if (nothing && document.activeElement === q('phFileRead')) q('phFile').focus();
      q('phFileRead').hidden = nothing;
    }
  }

  /* One tab of this page at a time, or each student would be read twice. */
  const start = (one, anew) =>
    navigator.locks.request('portal-list', { ifAvailable: true }, lock => {
      if (lock) return read(one, anew);
      one.said.textContent = WORDS.elsewhere;
      return null;
    });

  for (const one of [ALL, FILE]) {
    one.go.addEventListener('click', ({ detail }) => {
      /* The second press of a double click would stop what the first has begun. */
      if (detail > 1) return;
      if (!going) {
        start(one, one === FILE && chosen && asForm(chosen, true));
        return;
      }
      stopping = true;
      one.go.textContent = WORDS.stopping;
      allow();
      wake?.();
    });
  }
  q('phAnew').addEventListener('click', () => start(ALL, {}));

  /* Chrome asks before the page is left. */
  window.addEventListener('beforeunload', event => {
    if (going) event.preventDefault();
  });

  /* ── the file ── */

  /* The site takes 5 MB. One byte more is enough for it to say so. */
  const MOST_BYTES = 5 * 1024 * 1024 + 1;
  let choices = 0;

  const asForm = (file, begin) => {
    const form = new FormData();
    form.append('file', file);
    form.append('begin', begin);
    return form;
  };

  /* The box shows what its field has, and the site looks at it. The field is emptied as soon as its
     file is copied. */
  const lookIntoTheBox = () => q('phFile').dispatchEvent(new Event('change'));

  q('phFile').addEventListener('change', async () => {
    const [file] = q('phFile').files;
    choices += 1;
    const mine = choices;
    chosen = null;
    checking = Boolean(file);
    q('phFileHolds').hidden = true;
    if (going === FILE) return;
    if (waits === FILE) waitNoMore();
    offer();
    allow();
    FILE.said.textContent = file ? WORDS.checking : whatGoesOn();
    if (!file) return;
    /* A copy: once the file is changed on the computer, Chrome gives nothing of it any more. And
       only when the field is empty again does it notice that the same file is chosen once more. */
    const inside = await file.slice(0, MOST_BYTES).arrayBuffer().catch(() => null);
    if (mine !== choices) return;
    q('phFile').value = '';
    const copy = inside && new File([inside], file.name);
    const found = copy ? await site(FILE.address, asForm(copy, false)) : { error: 'file' };
    if (mine !== choices) return;
    checking = false;
    FILE.said.textContent = found.ok ? '' : inWords(found.error);
    if (found.ok) {
      chosen = copy;
      const holds = [found.students, found.new, found.moved];
      for (const [at, place] of q('phFileHolds').querySelectorAll('dd').entries()) {
        place.textContent = some(holds[at]);
      }
      q('phFileHolds').hidden = false;
    }
    offer();
    allow();
  });

  /* Under "Go on": which file it is. */
  const whatGoesOn = () => (begun(FILE) ? isolate(FILE.far.file) : '');

  /* ── as the page is opened ── */

  (async () => {
    const lost = (await renew(ALL)) || (await renew(FILE));
    ALL.said.textContent = lost && inWords(lost);
    /* The style sheet takes it away as soon as there is something. */
    q('phNothing').hidden = Boolean(lost);
    if (!lost && !choices) FILE.said.textContent = whatGoesOn();
    if (!lost) offer();
    allow();
  })();
})();
