/* "Change time": a class that starts a few minutes off its regular slot (owner,
   2026-12-27; core/services/timetable_own_times.py). The timetable workspace and
   its split view load it with the dialog they share
   (core/partials/timetable_own_time.html).

   The user gives a start and nothing else: the end moves with it, so a class
   keeps its length. Before anything is saved the dialog says what that start
   would do, as the server answers it: the clashes it brings, the ones it ends and
   how many stay, then the missing seats now and after it. No clash refuses it.

   A page starts it once and keeps the answer (null without the dialog):
     const OWN_TIME = window.TimetableOwnTime?.start(page);
     OWN_TIME?.open(p, returnFocus)   true when the dialog opened
     OWN_TIME?.sync()                 after the page's classes or its hold changed
   `page` is the page's side of the work:
     rows(p)            the classes of the board a class is on
     regular(p)         {start, end} of the column a class is in, or null
     refusal(p)         why this class's time cannot change here, or ''
     hold()             why nothing can be saved now, or ''
     read(url, body)    a POST that only reads: its answer, or null
     write(url, body)   a POST that saves: {data}, or {code} when it was refused
     refusalText(code)  the page's own words for a refusal, or ''
     saved(change)      {p, data, lock, words}: the undo entry, the redraw, the report

   The clash words are this module's own, for the page without the Move dialog;
   tests pin them to the ones that dialog says (moveDetailHtml in
   page-timetable-workspace.js). */
(function () {
  'use strict';
  const AR = document.documentElement.lang === 'ar';
  // Seating counts a week in steps of five minutes (timetable_edit_values.STEP_MINUTES).
  const STEP = 5;
  const OFFSETS = [-15, -10, -5, 0, 5, 10, 15];
  const DAY_END = 24 * 60;
  // The pause after a key before the server is asked, and the lines of one list.
  const PAUSE = 350;
  const LINES = 4;
  const SEVERITY = ['critical', 'warning', 'info'];
  const DAYS = ['SUN', 'MON', 'TUE', 'WED', 'THU'];
  const DAY_LONG = AR ? ['الأحد', 'الاثنين', 'الثلاثاء', 'الأربعاء', 'الخميس'] : ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday'];
  const DAY_SHORT = AR ? DAY_LONG : ['Sun', 'Mon', 'Tue', 'Wed', 'Thu'];

  const minutesAr = n => pluralAr(n, { few: '{n} دقائق', other: '{n} دقيقة' });
  const WORDS = AR ? {
    action: 'تغيير الوقت…', title: 'تغيير الوقت',
    regular: 'الفترة الأصلية', now: 'الوقت الآن',
    keepsLength: n => `تبقى مدته ${minutesAr(n)}: تتحرك النهاية مع البداية.`,
    ends: 'ينتهي', steps: 'الدقائق من الفترة الأصلية', stepsNow: 'الدقائق من وقته الآن',
    earlier: n => `أبكر بـ ${minutesAr(n)}`, later: n => `متأخر بـ ${minutesAr(n)}`,
    badTime: 'اكتب وقتاً ينتهي بـ 0 أو 5، مثل 09:05.', tooLate: 'يجب أن ينتهي اللقاء قبل منتصف الليل.',
    all: days => `${days} معاً`, only: day => `${day} فقط`, join: '، ',
    same: 'هذا وقته الآن.', checking: 'جارٍ فحص ما يغيّره…', failed: 'تعذّر فحص ما يغيّره هذا الوقت.', retry: 'أعد المحاولة',
    none: 'لا تعارض جديد', fresh: n => `تعارضات جديدة: ${n}`, gone: n => `تعارضات تنتهي: ${n}`, staying: n => `تعارضات تبقى كما هي: ${n}`,
    small: (more, less) => `تداخلات محتملة مع لوحات أخرى: الجديدة ${more}، والمنتهية ${less}`,
    more: n => pluralAr(n, { one: 'وبند آخر', two: 'وبندان آخران', few: 'و{n} بنود أخرى', many: 'و{n} بنداً آخر', other: 'و{n} بند آخر' }),
    ownSection: 'لقاء آخر لهذه الشعبة في هذا الوقت.',
    column: 'يُرسم في عمود', toRegular: 'هذه فترة أصلية في الجدول:', inBreak: 'يبدأ في استراحة الظهر', lockedStay: 'مقفل ويبقى في وقته:',
    seats: 'المقاعد الناقصة', counting: 'جارٍ الحساب…', best: 'أفضل توزيع', quick: 'التوزيع السريع؛ أفضل توزيع غير معروف',
    seatsFailed: 'تعذّر حساب المقاعد الناقصة.', highRisk: 'المعرضون للخطر', required: 'الأساسية', flexible: 'المرنة', arrow: '←',
    saving: 'جارٍ الحفظ…', changed: 'تغيّر هذا اللقاء والنافذة مفتوحة. أغلقها وافتحها من جديد.',
    impossible: 'لا يمكن أن يبدأ لقاء في هذا الوقت.', missing: 'لم يعد هذا اللقاء في الجدول.', notSaved: 'لم يُحفظ الوقت الجديد.',
    saved: (days, time) => `الوقت الجديد: ${days} ${time}.`, savedLocked: 'وهو مقفل.',
    notLocked: 'غير مقفل: يعيده التحسين التالي إلى فترته الأصلية.',
    beforeRun: n => `لقاءات غُيّر وقتها وهي غير مقفلة: ${n}. يعيدها التحسين إلى فتراتها الأصلية. لإبقاء الوقت الجديد أقفل اللقاء أولاً.`,
    afterRun: n => `لقاءات غُيّر وقتها ولم تكن مقفلة: ${n}. أُعيدت إلى فتراتها الأصلية قبل التحسين.`,
  } : {
    action: 'Change time…', title: 'Change time',
    regular: 'Regular slot', now: 'Time now',
    keepsLength: n => `It stays ${n} minutes long: the end moves with the start.`,
    ends: 'Ends', steps: 'Minutes from the regular slot', stepsNow: 'Minutes from its time now',
    earlier: n => `${n} minutes earlier`, later: n => `${n} minutes later`,
    badTime: 'Type a time that ends in 0 or 5, such as 09:05.', tooLate: 'The class must end before midnight.',
    all: days => `${days} together`, only: day => `${day} only`, join: ', ',
    same: 'This is its time now.', checking: 'Checking what it changes…', failed: 'What this time changes could not be checked.', retry: 'Try again',
    none: 'No new clash', fresh: n => `New clashes: ${n}`, gone: n => `Clashes that end: ${n}`, staying: n => `Clashes that stay: ${n}`,
    small: (more, less) => `Possible overlaps with other boards: ${more} new, ${less} end`,
    more: n => (n === 1 ? 'and 1 more' : `and ${n} more`),
    ownSection: 'Another meeting of this section is at this time.',
    column: 'It is drawn in the column', toRegular: 'This is a regular slot of the timetable:', inBreak: 'It starts in the midday break', lockedStay: 'Locked, so its time stays:',
    seats: 'Missing seats', counting: 'counting…', best: 'best seating', quick: 'quick seating; the best is unknown',
    seatsFailed: 'The missing seats could not be counted.', highRisk: 'at-risk', required: 'required', flexible: 'flexible', arrow: '→',
    saving: 'Saving…', changed: 'This class changed while the window was open. Close it and open it again.',
    impossible: 'A class cannot start at this time.', missing: 'This class is no longer in the timetable.', notSaved: 'The new time was not saved.',
    saved: (days, time) => `New time: ${days} ${time}.`, savedLocked: 'Locked.',
    notLocked: 'Not locked: the next Optimise puts it back in its regular slot.',
    beforeRun: n => (n === 1
      ? '1 class has a changed time and is not locked. Optimise puts it back in its regular slot. To keep its new time, lock it first.'
      : `${n} classes have a changed time and are not locked. Optimise puts them back in their regular slots. To keep a new time, lock the class first.`),
    afterRun: n => (n === 1
      ? '1 class with a changed time was not locked: it went back to its regular slot before the run.'
      : `${n} classes with a changed time were not locked: they went back to their regular slots before the run.`),
  };
  const TONE_LEAD = AR ? { critical: 'يمنع النشر', warning: 'يُضعف الجودة' } : { critical: 'Blocks publishing', warning: 'Lowers quality' };
  const KINDS = AR ? {
    time: 'تعارض زمني', instructor: 'تعارض مدرّس', room: 'القاعة محجوزة مرتين', blocked: 'في وقت محجوب',
    teacherRule: 'المدرّس غير متاح في هذا الوقت', softOverlap: 'تداخل يمكن تجاوزه', instructorElsewhere: 'المدرّس يدرّس في لوحة أخرى في الوقت نفسه',
    roomElsewhere: 'القاعة محجوزة في لوحة أخرى', crossBoard: 'تداخل مع لوحة أخرى',
  } : {
    time: 'Time clash', instructor: 'Instructor clash', room: 'Room double-booked', blocked: 'On a blocked time',
    teacherRule: 'Teacher not available at this time', softOverlap: 'Overlap students can route round', instructorElsewhere: 'Teacher also teaching on another board',
    roomElsewhere: 'Room also booked on another board', crossBoard: 'Overlap with another board',
  };
  // What a teacher's or a room's clash is over: the item's own field.
  const HOLDER = { instructor: 'teacher', instructorElsewhere: 'teacher', room: 'room', roomElsewhere: 'room' };
  const needBoth = n => (AR
    ? pluralAr(n, { zero: 'لا طلاب يحتاجون كليهما', one: 'طالب واحد يحتاج كليهما', two: 'طالبان يحتاجان كليهما', few: '{n} طلاب يحتاجون كليهما', many: '{n} طالباً يحتاجون كليهما', other: '{n} طالب يحتاجون كليهما' })
    : `${n} ${n === 1 ? 'student needs' : 'students need'} both`);
  const noPair = n => (AR
    ? pluralAr(n, { one: 'لا يجد طالب واحد شعبتين بلا تعارض', two: 'لا يجد طالبان شعبتين بلا تعارض', few: 'لا يجد {n} طلاب شعبتين بلا تعارض', many: 'لا يجد {n} طالباً شعبتين بلا تعارض', other: 'لا يجد {n} طالب شعبتين بلا تعارض' })
    : `leaves ${n === 1 ? '1 student' : `${n} students`} with no clash-free pair of sections`);

  const minutes = value => window.TimetableSlotConfig.minutes(value);
  const clock = total => `${String(Math.floor(total / 60)).padStart(2, '0')}:${String(total % 60).padStart(2, '0')}`;
  // Inside plain text: a time or a code keeps its own direction.
  const isolate = text => `\u2066${text}\u2069`;
  const span = (start, end) => safeHtml`<bdi dir="ltr">${start}–${end}</bdi>`;
  /* Between two facts of one line: a gap for the eye, the dot for a screen reader and a copy. */
  const GAP = safeHtml`<span class="tw-gap"> ·</span> `;
  const apart = facts => facts.map((fact, index) => safeHtml`${index > 0 && GAP}${fact}`);
  const dayName = (day, names = DAY_SHORT) => names[DAYS.indexOf(String(day || '').toUpperCase())] || String(day || '');
  const dayList = days => days.map(day => dayName(day, DAY_LONG)).join(WORDS.join);

  /* A start as typed, in minutes: "9:20", "0920" and Arabic digits too. Null for
     anything else, and for a time that is not on a step. */
  function typedStart(text) {
    const plain = window.TimetableSlotConfig.typedTime(text).trim().replace(/^(\d{1,2})(\d\d)$/, '$1:$2');
    const total = minutes(plain);
    return total === null || total % STEP ? null : total;
  }

  /* One clash as a line: what it is, who or what it meets, where (a board other
     than the open one named), when, and how many students it costs. */
  function clashLine(item, boardId) {
    const label = KINDS[item.issue_kind] || item.issue_kind;
    if (item.issue_kind === 'blocked') return safeHtml`${label}`;
    if (item.issue_kind === 'teacherRule') {
      const who = item.teacher && safeHtml`<bdi>${item.teacher}</bdi>`;
      if (AR) return safeHtml`${label}: هذا الوقت خارج أوقات تدريس ${who || 'المدرّس'}`;
      return safeHtml`${label}: This time is outside ${who || 'the teacher'}’s teaching times`;
    }
    const other = item.other || {};
    const board = other.board_label && safeHtml` (<bdi>${other.board_label}</bdi>)`;
    const away = item.issue_kind === 'crossBoard' || (other.board_id != null && String(other.board_id) !== String(boardId));
    const holder = HOLDER[item.issue_kind];
    const parts = [safeHtml`${holder && item[holder] && safeHtml`<bdi>${item[holder]}</bdi> — `}<bdi>${[other.course_code, other.section].filter(Boolean).join(' ')}</bdi>${away && board}`];
    if (other.day) parts.push(safeHtml`${dayName(other.day)} ${span(other.start || '', other.end || '')}`);
    const effect = item.source === 'h15_effect';
    const students = effect ? item.blocked_students : item.students;
    if (!holder && students != null) parts.push(safeHtml`${effect ? noPair(Number(students)) : needBoth(Number(students))}`);
    return safeHtml`${label}: ${apart(parts)}`;
  }

  const total = (classes, side, severities) => classes.reduce((sum, one) => sum
    + severities.reduce((n, severity) => n + (Number((side === 'staying' ? one.staying : one[side].counts)[severity]) || 0), 0), 0);

  /* The clashes one side of the change has, worst first. An item that names no
     other class (a blocked time, a teacher's hours) says which class it is about. */
  function clashList(classes, side, boardId) {
    const all = total(classes, side, ['critical', 'warning']);
    if (!all) return null;
    const rows = classes.flatMap(one => one[side].items.map(item => ({ item, one }))).filter(({ item }) => item.severity !== 'info')
      .sort((a, b) => SEVERITY.indexOf(a.item.severity) - SEVERITY.indexOf(b.item.severity)).slice(0, LINES);
    const icon = item => (side === 'gone' ? safeHtml`<span class="ux-tone-icon" data-tone="ok" aria-hidden="true"></span>`
      : safeHtml`<span class="ux-tone-icon" data-tone="${item.severity}" role="img" aria-label="${TONE_LEAD[item.severity]}"></span>`);
    const when = (item, one) => !item.other && classes.length > 1 && safeHtml`${dayName(one.day)}${GAP}`;
    return safeHtml`<ul class="own-time-lines">${rows.map(({ item, one }) => safeHtml`<li>${icon(item)}<span>${when(item, one)}${clashLine(item, boardId)}</span></li>`)}${all > rows.length && safeHtml`<li>${WORDS.more(all - rows.length)}</li>`}</ul>`;
  }

  /* What a start does to the clashes: the answer of own-time/preview/. `column`:
     the start of the column the class is in now. */
  function clashHtml(answer, { boardId, column }) {
    const { classes } = answer;
    const weighed = ['critical', 'warning'];
    const [fresh, gone, staying] = ['new', 'gone', 'staying'].map(side => total(classes, side, weighed));
    const [more, less] = ['new', 'gone'].map(side => total(classes, side, ['info']));
    const regular = classes[0]?.regular_slot;
    const start = classes[0]?.new_start;
    const notes = [];
    if (regular && regular.start !== column) notes.push(safeHtml`${WORDS.column} ${span(regular.start, regular.end)}`);
    if (!regular && start && start !== column) notes.push(safeHtml`${WORDS.toRegular} ${span(start, classes[0].new_end)}`);
    if (answer.in_break) notes.push(safeHtml`${WORDS.inBreak} ${span(...answer.in_break)}`);
    if (answer.locked?.length) notes.push(safeHtml`${WORDS.lockedStay} ${dayList(answer.locked.map(row => row.day))}`);
    return safeHtml`${classes.some(one => one.own_section_meeting) && safeHtml`<p class="own-time-head" data-tone="critical">${WORDS.ownSection}</p>`}
      <p class="own-time-head">${fresh ? WORDS.fresh(fresh) : WORDS.none}</p>${clashList(classes, 'new', boardId)}
      ${gone > 0 && safeHtml`<p class="own-time-head">${WORDS.gone(gone)}</p>${clashList(classes, 'gone', boardId)}`}
      ${staying > 0 && safeHtml`<p class="own-time-note">${WORDS.staying(staying)}</p>`}
      ${more + less > 0 && safeHtml`<p class="own-time-note">${WORDS.small(more, less)}</p>`}
      ${notes.map(note => safeHtml`<p class="own-time-note">${note}</p>`)}`;
  }

  /* The missing seats now and after it: of the best seating when both are proven,
     else of the quick one. `row` is one candidate of student-outcome-candidates. */
  function seatsHtml(row, baseline) {
    const outcome = row?.student_outcome;
    if (!outcome) return safeHtml`<p class="own-time-note">${WORDS.seatsFailed}</p>`;
    const { before, after } = outcome.best || {};
    const proven = Boolean(before?.assessed && after?.assessed);
    const quick = Number(baseline?.unresolved_courses) || 0;
    const [from, to] = proven ? [before.total, after.total] : [quick, quick + (Number(outcome.unresolved_course_delta) || 0)];
    const pair = (a, b) => `${Number(a).toLocaleString('en-US')} ${WORDS.arrow} ${Number(b).toLocaleString('en-US')}`;
    const parts = proven
      ? [['high_risk', WORDS.highRisk], ['required', WORDS.required], ['flexible', WORDS.flexible]]
        .filter(([key]) => before[key] > 0 || after[key] > 0).map(([key, label]) => `${label} ${pair(before[key], after[key])}`)
      : [];
    // Fewer missing overall can still leave more at-risk students out.
    const worse = to > from || (proven && after.high_risk > before.high_risk);
    const tone = worse ? 'warning' : to < from ? 'ok' : '';
    return safeHtml`<p class="own-time-head">${tone && safeHtml`<span class="ux-tone-icon" data-tone="${tone}" aria-hidden="true"></span>`}<span>${WORDS.seats}: ${pair(from, to)} <span class="own-time-note">(${proven ? WORDS.best : WORDS.quick})</span></span></p>${parts.length > 0 && safeHtml`<p class="own-time-note">${apart(parts)}</p>`}`;
  }

  /* "Regular slot 09:00–10:15   Not locked: …" under the time of a class with its
     own time; null for any other. One locked class keeps its whole section. */
  function slotNote(p) {
    if (!p?.regular_slot) return null;
    return safeHtml`${WORDS.regular} ${span(p.regular_slot.start, p.regular_slot.end)}${p.regular_slot.goes_back && safeHtml`${GAP}${WORDS.notLocked}`}`;
  }

  /* `run`, one at a time: while one is out, only the newest call waits for it. */
  function oneAtATime(run) {
    let out = false;
    let waiting = null;
    return async function ask(wish) {
      if (out) { waiting = wish; return; }
      out = true;
      try { await run(wish); } finally { out = false; }
      if (waiting) { const next = waiting; waiting = null; ask(next); }
    };
  }

  function start(page) {
    const $ = name => document.getElementById(`ownTime${name}`);
    const dialog = $('Dialog');
    const layer = window.UXControls?.dialog;
    if (!dialog || !layer) return null;
    const input = $('Start');
    // The class the dialog is about while it is open, and what is typed in it.
    let session = null;
    let timer = 0;

    const stateOf = p => [p.day, p.start_time, p.end_time, Boolean(p.is_locked), Boolean(p.shared_with_other_scenario)].join('|');
    const live = () => page.rows(session.p).find(row => row.id === session.p.id);
    const columnStart = p => p.regular_slot?.start || p.start_time;
    /* The section's classes that change with this one: at its time and in its
       column on another day (plan_change takes the same ones). */
    const together = p => page.rows(p).filter(row => row.term_section_id === p.term_section_id && row.start_time === p.start_time
      && row.end_time === p.end_time && columnStart(row) === columnStart(p))
      .sort((a, b) => DAYS.indexOf(String(a.day).toUpperCase()) - DAYS.indexOf(String(b.day).toUpperCase()));

    function say(text) {
      const line = $('Alert');
      line.textContent = text;
      line.hidden = !text;
    }
    function fault(text) {
      const line = $('Error');
      line.textContent = text;
      line.hidden = !text;
      if (text) input.setAttribute('aria-invalid', 'true'); else input.removeAttribute('aria-invalid');
    }

    /* The newest result, said once: every line of it but the lists of classes,
       which stay in the window to be read. */
    function tell(part) {
      const words = [...part.querySelectorAll('p')].map(line => line.textContent.trim().replace(/\.$/, '')).join('. ');
      const status = $('Status');
      if (status.textContent !== words) status.textContent = words;
    }

    /* The end, the pressed step and the effect of the start typed now. */
    function draw() {
      const { at, length, base, asked } = session;
      $('End').innerHTML = at === null ? '' : String(safeHtml`${WORDS.ends} <bdi dir="ltr">${clock(at + length)}</bdi>`);
      dialog.querySelectorAll('[data-own-time-step]').forEach(step => {
        const chosen = at === base + Number(step.dataset.ownTimeStep);
        step.classList.toggle('is-active', chosen);
        step.setAttribute('aria-pressed', String(chosen));
      });
      const clashes = at === null ? null
        : at === session.was ? safeHtml`<p class="own-time-note">${WORDS.same}</p>`
          : asked?.answer ? clashHtml(asked.answer, { boardId: session.p.board_id, column: columnStart(session.p) })
            : asked?.failed ? safeHtml`<p class="own-time-note">${WORDS.failed} <button type="button" class="btn btn-sm btn-neutral" data-own-time-retry>${WORDS.retry}</button></p>`
              : safeHtml`<p class="own-time-note">${WORDS.checking}</p>`;
      const seats = !asked?.answer || at === session.was ? null
        : asked.seats || safeHtml`<p class="own-time-note">${WORDS.seats}: ${WORDS.counting}</p>`;
      $('Clashes').innerHTML = String(clashes || '');
      $('Seats').innerHTML = String(seats || '');
      tell(asked?.seats ? $('Seats') : $('Clashes'));
      sync();
    }

    /* Save waits for the clashes of the start typed now (or for the word that they
       could not be checked), never for the seats, which take longer. */
    function sync() {
      if (!session || !layer.isOpen(dialog)) return;
      const { at, was, asked, pending } = session;
      const now = live();
      const changed = !now || stateOf(now) !== session.state;
      const hold = pending ? WORDS.saving : changed ? WORDS.changed : page.refusal(now) || page.hold();
      const checked = Boolean(asked?.failed || (asked?.answer && !asked.answer.classes.some(one => one.own_section_meeting)));
      const something = at !== null && (at === was ? $('Lock').checked : checked);
      $('Save').disabled = Boolean(hold) || !something;
      const note = $('Note');
      if (note.textContent !== hold) note.textContent = hold;
    }

    const askSeats = oneAtATime(async wish => {
      if (session?.asked !== wish) return;
      const mine = wish.answer.classes.find(one => one.placement_id === wish.id) || wish.answer.classes[0];
      const candidate = { day: mine.day, start: mine.new_start, end: mine.new_end, moves: wish.answer.moves };
      const answer = await page.read(`/ops/tw/placements/${mine.placement_id}/student-outcome-candidates/?best=1`, { candidates: [candidate] });
      if (session?.asked !== wish) return;
      // The server answers every column it has when it reads none of these.
      wish.seats = seatsHtml((answer?.candidates || []).find(row => row.day === candidate.day && row.start === candidate.start), answer?.baseline_outcome);
      draw();
    });
    const askClashes = oneAtATime(async wish => {
      if (session?.asked !== wish) return;
      const answer = await page.read(`/ops/tw/placements/${wish.id}/own-time/preview/`, { start_time: wish.start, whole_section: wish.whole });
      if (session?.asked !== wish) return;
      if (answer?.classes?.length) wish.answer = answer; else wish.failed = true;
      draw();
      if (wish.answer) askSeats(wish);
    });
    /* The start or the classes changed: their effect is asked for after a pause. */
    function ask(pause = PAUSE) {
      clearTimeout(timer);
      session.asked = null;
      if (session.at !== null && session.at !== session.was) {
        const wish = { id: session.p.id, start: clock(session.at), whole: session.whole, answer: null, failed: false, seats: null };
        session.asked = wish;
        timer = setTimeout(() => askClashes(wish), pause);
      }
      draw();
    }
    /* The start in minutes, null while what is typed is none. */
    function give(at, { typed = false } = {}) {
      const possible = at !== null && at >= 0 && at + session.length < DAY_END;
      if (!typed && !possible) return;
      session.at = possible ? at : null;
      if (!typed) input.value = clock(at);
      say('');
      fault(typed && at !== null && !possible ? WORDS.tooLate : '');
      ask();
    }

    /* A step from the regular slot ("−10"), the slot itself between them. */
    function stepHtml(offset, base, label) {
      const by = Math.abs(offset);
      const words = `${!offset ? label : (offset < 0 ? WORDS.earlier : WORDS.later)(by)}: ${isolate(clock(base + offset))}`;
      const shown = offset ? safeHtml`<bdi dir="ltr">${offset < 0 ? '−' : '+'}${by}</bdi>` : label;
      return safeHtml`<button type="button" class="chip-toggle" data-own-time-step="${offset}" aria-pressed="false" aria-label="${words}" title="${words}">${shown}</button>`;
    }
    function open(p, returnFocus) {
      const was = minutes(p.start_time);
      const length = minutes(p.end_time) - was;
      if (was === null || !(length > 0) || page.refusal(p)) return false;
      const days = together(p).map(row => row.day);
      const regular = page.regular(p);
      const base = regular ? minutes(regular.start) : was;
      const slot = regular ? WORDS.regular : WORDS.now;
      session = { p, was, length, base, at: was, whole: days.length > 1, state: stateOf(p), asked: null, pending: false };
      $('Title').innerHTML = String(safeHtml`${WORDS.title} <bdi>${p.course_code} ${p.section}</bdi>`);
      $('Sub').innerHTML = String(safeHtml`${slot}: ${dayList(days.length ? days : [p.day])} ${span(clock(base), clock(base + length))}. ${WORDS.keepsLength(length)}`);
      input.value = clock(was);
      const steps = $('Steps');
      steps.setAttribute('aria-label', regular ? WORDS.steps : WORDS.stepsNow);
      steps.innerHTML = String(safeHtml`${OFFSETS.filter(offset => base + offset >= 0 && base + offset + length < DAY_END).map(offset => stepHtml(offset, base, slot))}`);
      $('Scope').hidden = days.length < 2;
      $('Choices').innerHTML = days.length < 2 ? '' : String(safeHtml`${[['all', WORDS.all(dayList(days))], ['one', WORDS.only(dayList([p.day]))]]
        .map(([value, words]) => safeHtml`<label class="ux-seg-item"><input type="radio" name="ownTimeScope" value="${value}">${words}</label>`)}`);
      dialog.querySelectorAll('input[name="ownTimeScope"]').forEach(radio => { radio.checked = radio.value === 'all'; });
      $('Lock').checked = false;
      say('');
      fault('');
      // What a page's own words about another change are kept apart from.
      dialog.dataset.twAbout = `placement:${p.id}`;
      const opened = layer.open(dialog, { initialFocus: () => input, returnFocus });
      if (opened) { input.select(); draw(); } else session = null;
      return opened;
    }

    const refusalText = code => ({ PLACEMENT_DUPLICATE: WORDS.ownSection, VALIDATION_PLACEMENT: WORDS.impossible, NOT_FOUND: WORDS.missing }[code]
      || page.refusalText(code) || WORDS.notSaved);
    async function save() {
      const mine = session;
      sync();
      if (!mine || $('Save').disabled) return;
      const { p } = mine;
      const lock = $('Lock').checked;
      mine.pending = true;
      say('');
      sync();
      const saving = page.write(`/ops/tw/placements/${p.id}/own-time/`, { start_time: clock(mine.at), whole_section: mine.whole, lock });
      // Save is off now: the keyboard goes to the time.
      input.focus({ preventScroll: true });
      const result = await saving;
      mine.pending = false;
      if (!result.data) {
        const words = refusalText(result.code);
        // Closed while the save was out: nothing of the dialog is left to say it in.
        if (session === mine) { say(words); sync(); } else notify.warning(words);
        return;
      }
      if (session === mine) layer.close(dialog, 'done');
      const { placement, placements } = result.data;
      const days = DAYS.filter(day => placements.some(row => String(row.day).toUpperCase() === day));
      const words = WORDS.saved(dayList(days), isolate(`${placement.start_time}–${placement.end_time}`));
      page.saved({ p, data: result.data, lock, words: lock ? `${words} ${WORDS.savedLocked}` : words });
    }

    input.addEventListener('input', () => give(typedStart(input.value), { typed: true }));
    // What was typed, once the user leaves it: written as a time, or what is wrong with it.
    input.addEventListener('change', () => {
      if (!session) return;
      if (session.at !== null) input.value = clock(session.at);
      else if ($('Error').hidden) fault(WORDS.badTime);
    });
    input.addEventListener('keydown', event => {
      const by = { ArrowUp: STEP, ArrowDown: -STEP }[event.key];
      if (!by) return;
      event.preventDefault();
      give((session.at ?? session.was) + by);
    });
    dialog.addEventListener('click', event => {
      const step = event.target.closest?.('[data-own-time-step]');
      if (step) give(session.base + Number(step.dataset.ownTimeStep));
      else if (event.target.closest?.('[data-own-time-retry]')) { input.focus(); ask(0); }
    });
    dialog.addEventListener('change', event => {
      if (event.target.name === 'ownTimeScope') { session.whole = event.target.value === 'all'; ask(0); }
      else if (event.target === $('Lock')) sync();
    });
    $('Form').addEventListener('submit', event => {
      event.preventDefault();
      save();
    });
    dialog.addEventListener('ux-dialog-close', event => {
      if (event.target === dialog) session = null;
    });
    return { open, sync };
  }

  window.TimetableOwnTime = { start, typedStart, clashLine, clashHtml, seatsHtml, slotNote, KINDS, TONE_LEAD, WORDS };
})();
