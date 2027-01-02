/* "Read students from the portal" (core/portal_helper_views.py): one student, or all, through the
   Chrome helper.

   The helper (core/chrome_helper/) is asked with messages in this window; only its own script in
   this page answers them. The pages it brings go to this site. Of one student the site says what is
   new in them, and keeps nothing until "Save" is pressed. When all are read, each is kept at once. */
(() => {
  'use strict';

  const q = id => document.getElementById(id);
  const root = q('phRoot');
  const AR = document.documentElement.lang === 'ar';
  const HELPER = 'student-pages-helper';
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
    unknown: 'عرضت البوابة صفحة لا يعرفها المساعد.',
    siteError: status => `ردّ هذا الموقع بخطأ (${status}).`,
    seconds: n => `${n} ث`,
    found: { courses: 'مقررات الخطة الدراسية', term: 'الفصل', sections: 'الشعب' },
    saving: 'جارٍ الحفظ…', saved: 'تم الحفظ.', notSaved: 'لم يُحفظ شيء.',
    lost: 'لم يصل رد هذا الموقع. اقرأ بيانات الطالب مرة أخرى لترى هل حُفظت.',
    readAll: 'قراءة جميع الطلاب', goOn: 'متابعة', stop: 'إيقاف', stopping: 'جارٍ الإيقاف…',
    counts: { students: 'الطلاب', read: 'قُرئ', fresh: 'لديه جديد', refused: 'رُفض', failed: 'تعذّر', minutes: 'الدقائق المتبقية' },
    of: (one, all) => `${one} من ${all}`, about: n => `نحو ${n}`,
    keepOpen: 'أبقِ هذه الصفحة وتبويب البوابة مفتوحين.',
    onceMore: 'تُعاد الآن قراءة من تعذّرت قراءتهم.',
    finished: 'اكتملت القراءة.', stopped: 'توقفت القراءة.',
    someFailed: 'سُئل عن الجميع. تعيد «متابعة» قراءة من تعذّرت قراءتهم.',
    inARow: n => `تعذّرت قراءة ${n} طلاب على التوالي. انتظر بضع دقائق قبل المتابعة.`,
    elsewhere: 'تجري قراءتهم في تبويب آخر من هذه الصفحة.',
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
    unknown: 'The portal showed a page that the helper does not know.',
    siteError: status => `This site answered with an error (${status}).`,
    seconds: n => `${n} s`,
    found: { courses: 'Courses of the study plan', term: 'Term', sections: 'Sections' },
    saving: 'Saving…', saved: 'Saved.', notSaved: 'Nothing was saved.',
    lost: 'No answer came from this site. Read the student again to see whether it was saved.',
    readAll: 'Read all students', goOn: 'Go on', stop: 'Stop', stopping: 'Stopping…',
    counts: { students: 'Students', read: 'Read', fresh: 'With something new', refused: 'Refused', failed: 'Failed', minutes: 'Minutes left' },
    of: (one, all) => `${one} of ${all}`, about: n => `about ${n}`,
    keepOpen: 'Keep this page and the portal’s tab open.',
    onceMore: 'Now once more for those who failed.',
    finished: 'Finished.', stopped: 'Stopped.',
    someFailed: 'Everybody was asked. “Go on” asks again for those who failed.',
    inARow: n => `${n} students failed one after the other. Wait a few minutes before you go on.`,
    elsewhere: 'They are being read in another tab of this page.',
    title: { waits: 'Waiting for you', stopped: 'Stopped', finished: 'Finished' },
  };

  /* How it stands in the portal's tab. */
  const PORTAL = AR ? {
    closed: 'لم تُفتح بعد.',
    elsewhere: 'سجّل الدخول في تبويب البوابة، وستلاحظ هذه الصفحة ذلك. إذا بقي التبويب فارغاً فأغلقه واضغط الزر مرة أخرى.',
    signed_out: 'سجّل الدخول في تبويب البوابة، وستلاحظ هذه الصفحة ذلك.',
    slow: 'البوابة بطيئة في الرد. ما زال الفحص جارياً…',
    portal_error: 'تعرض البوابة صفحة الخطأ الخاصة بها. انتظر دقيقة ثم اضغط الزر مرة أخرى.',
    other: 'لا تعرض البوابة الصفحة التي تطلب رقم الطالب. اضغط الزر مرة أخرى.',
    ready: 'أنت مسجّل الدخول فيها.',
  } : {
    closed: 'Not open yet.',
    elsewhere: 'Sign in there, in its own tab. This page notices it. If that tab stays empty, close it and press the button again.',
    signed_out: 'Sign in there, in its own tab. This page notices it.',
    slow: 'The portal is slow to answer. Still looking…',
    portal_error: 'The portal shows its own error page. Wait a minute, then press the button again.',
    other: 'The portal does not show the page that asks for a student number. Press the button again.',
    ready: 'You are signed in there.',
  };

  /* Why a student was not read or not kept: the words of the helper, and of the site. */
  const TROUBLE = AR ? {
    number: 'رقم الطالب من 7 أرقام.',
    closed: 'تبويب البوابة مغلق، أو يعرض موقعاً آخر. أغلقه إن كان ما زال مفتوحاً، ثم افتح البوابة من جديد.',
    signed_out: 'تطلب البوابة تسجيل الدخول من جديد. سجّل الدخول فيها، ثم ارجع إلى هذه الصفحة.',
    no_student: 'لا يوجد في البوابة طالب بهذا الرقم.',
    slow: 'لم ترد البوابة في الوقت المناسب. حاول مرة أخرى بعد دقيقة.',
    no_answer: 'ردّت البوابة بخطأ. حاول مرة أخرى بعد دقيقة.',
    no_connection: 'تعذّر الوصول إلى البوابة. هل هذا الجهاز متصل بالإنترنت؟',
    portal_error: 'عرضت البوابة صفحة الخطأ الخاصة بها. حاول مرة أخرى بعد دقيقة.',
    helper_gone: 'تغيّر المساعد أو أُزيل. أعد تحميل هذه الصفحة.',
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
    closed: 'The portal’s tab is closed, or shows another site. Close it if it is still there, then open the portal again.',
    signed_out: 'The portal wants you to sign in again. Sign in there, then come back to this page.',
    no_student: 'The portal has no student with this number.',
    slow: 'The portal did not answer in time. Try again in a minute.',
    no_answer: 'The portal answered with an error. Try again in a minute.',
    no_connection: 'The portal could not be reached. Is this computer online?',
    portal_error: 'The portal showed its own error page. Try again in a minute.',
    helper_gone: 'The helper was changed or removed. Reload this page.',
    server: 'This site did not answer. Try again in a minute.',
    site_out: 'You are signed out of this site. Reload this page and sign in.',
    busy: 'The site was busy with another import of students or sections. Try again.',
    not_stored: 'This site could not store the pages.',
    not_ours: 'This number is not among the students the site reads from the portal.',
    not_listed: 'This student is not on the list any more. Reload this page.',
    has_result: 'This student already has a result of this term, and the next term is not the planning term yet. So they are not saved.',
    results_out: 'The results of this term are out, and the next term is not the planning term yet. So nothing is saved.',
  };
  /* A word of the helper's or of the site's, or the site's own sentence. */
  const inWords = why => TROUBLE[why] || (/^\w*$/.test(why) ? WORDS.unknown : isolate(why));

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

  /* Chrome has an older helper than this page needs. */
  let old = false;
  /* What it was to become when it was last loaded again from its folder. */
  const WAS_RENEWED = 'portal-helper-renewed';

  function greet(version) {
    const wanted = root.dataset.version;
    old = version.localeCompare(wanted, 'en', { numeric: true }) < 0;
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
    mark(q('phHelper'), 'act', WORDS.none);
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

  /* Green is one button at a time, the next to press: and never one that is switched off, which in
     the dark theme would look like one that works. */
  const green = (button, next) => {
    const now = next && !button.disabled;
    button.classList.toggle('btn-primary', now);
    button.classList.toggle('btn-outline-secondary', !now);
  };

  const allow = () => {
    q('phRead').disabled = q('phAnew').disabled = !ready || reading;
    q('phAll').disabled = going ? stopping : !ready || reading || !list;
    const toSave = !q('phResult').hidden && !q('phSave').hidden;
    green(q('phOpen'), !ready && !toSave);
    green(q('phAll'), !going && !toSave);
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
    const post = {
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
      said.textContent = TROUBLE[sent.why] || `${WORDS.unknown} ${ok ? WORDS.noted : ''}`;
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

  /* ── all students ── */

  const TITLE = document.title;
  /* How many the last start has settled. One that brought nobody is not repeated by itself: it would
     end and begin for ever. */
  let settled = 0;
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
    const { counts } = WORDS;
    const over = read + refused;
    q('phBar').hidden = q('phCount').hidden = !total;
    if (!total) return;
    q('phBar').max = total;
    q('phBar').value = over;
    const named = [
      [counts.students, WORDS.of(some(over + failed), some(total))],
      [counts.read, some(read)],
      [counts.fresh, some(fresh)],
      [counts.refused, some(refused)],
      [counts.failed, some(failed)],
    ];
    if (minutes) named.push([counts.minutes, WORDS.about(some(minutes))]);
    facts(q('phCount'), named);
    if (going) document.title = `${Math.floor((100 * over) / total)}% · ${TITLE}`;
  }

  /* Asks the site how far it is, or (with a body) for a new list. What goes wrong is given back. */
  async function renew(body) {
    const found = await site(root.dataset.list, body);
    if (!found.ok) return found.error;
    list = found;
    count();
    q('phAdvisors').hidden = !list.new_advisors;
    q('phAdvisors').querySelector('strong').textContent = some(list.new_advisors);
    q('phNotRead').hidden = !list.not_read.length;
    q('phNotRead').querySelector('tbody').replaceChildren();
    for (const { id, name, program, why } of list.not_read) {
      line(q('phNotRead').querySelector('table'), { words: name, small: `${id} · ${program}` }, { words: inWords(why) });
    }
    return '';
  }

  async function handIn(sent) {
    let found = await site(root.dataset.read, { ...sent, list: true });
    for (const time of SITE_BACK_AFTER) {
      if (!found.away || stopping) break;
      await pause(time);
      found = await site(root.dataset.read, { ...sent, list: true });
    }
    return found;
  }

  /* One after the other. Gives back why it ended before the last. */
  async function through(students, most = Infinity) {
    const began = Date.now();
    let failed = 0;
    for (const [index, student] of students.entries()) {
      if (stopping) return WORDS.stopped;
      const sent = await bring(student);
      if (ENDS_IT.has(sent.why)) return sent.why;
      const found = await handIn(sent);
      if (!found.ok) return found.error;
      Object.assign(list, found);
      if (found.state !== 'failed') settled += 1;
      const each = (Date.now() - began) / (index + 1);
      count(index < 9 ? 0 : Math.ceil((each * (students.length - index - 1)) / 60000));
      failed = found.state === 'failed' ? failed + 1 : 0;
      if (failed === most) return WORDS.inARow(most);
      if (failed) await pause(Math.min(failed, IN_A_ROW) * 5000);
    }
    return '';
  }

  const begun = () => list.left.length + list.again.length > 0;

  /* The other tabs of this page are told when it begins here: none of them waits any more. Stopped
     here, it would begin there by itself. */
  const tabs = new BroadcastChannel('portal-list');
  tabs.addEventListener('message', () => {
    if (!waits) return;
    waits = false;
    document.title = TITLE;
    q('phListSaid').textContent = WORDS.elsewhere;
  });

  async function readAll(anew) {
    going = reading = true;
    stopping = false;
    settled = 0;
    tabs.postMessage('begins');
    q('phAll').textContent = WORDS.stop;
    q('phAnew').hidden = true;
    q('phListSaid').textContent = WORDS.keepOpen;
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
      q('phListSaid').textContent = WORDS.onceMore;
      why = await through(list.again);
    }
    const lost = await renew();
    why ||= lost;
    going = reading = false;
    /* Said at the very end: until here the person could press "Stop". */
    waits = settled > 0 && !stopping && Object.hasOwn(GOES_ON, why);
    const { title } = WORDS;
    document.title = `${waits ? title.waits : why ? title.stopped : title.finished} · ${TITLE}`;
    offer();
    const end = list.failed ? WORDS.someFailed : WORDS.finished;
    q('phListSaid').textContent = (waits ? GOES_ON[why] : why && inWords(why)) || end;
    allow();
    look();
  }

  function offer() {
    q('phAll').textContent = begun() ? WORDS.goOn : WORDS.readAll;
    q('phAnew').hidden = !begun();
  }

  /* One tab of this page at a time, or each student would be read twice. */
  const start = anew =>
    navigator.locks.request('portal-list', { ifAvailable: true }, lock => {
      if (lock) return readAll(anew);
      q('phListSaid').textContent = WORDS.elsewhere;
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
    q('phAll').textContent = WORDS.stopping;
    allow();
    wake?.();
  });
  q('phAnew').addEventListener('click', () => start(true));

  /* Chrome asks before the page is left. */
  window.addEventListener('beforeunload', event => {
    if (going) event.preventDefault();
  });

  renew().then(lost => {
    q('phListSaid').textContent = lost && inWords(lost);
    /* The style sheet takes it away as soon as there is something. */
    q('phNothing').hidden = Boolean(lost);
    if (!lost) offer();
    allow();
  });
})();
