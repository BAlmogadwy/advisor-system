/* "Change teacher": another teacher for one section of a timetable that keeps its
   teachers (core/services/timetable_teacher_change.py): a published one, or one of a
   term that runs or is over. The timetable workspace loads it with its dialog
   (core/partials/timetable_teacher_change.html).

   Everybody is on the list, this course's own teachers first; but of a course that
   another department teaches, only those it has named. Somebody who has another class at
   that time, or does not teach then, is pointed out and can still be chosen: a person
   decides.

   The page starts it once and keeps the answer (null without the dialog):
     const TEACHER = window.TimetableTeacherChange?.start(page);
     TEACHER?.open(p, returnFocus)   true when the dialog opened
     TEACHER?.sync()                 after the page's hold changed
   `page` is the page's side of the work:
     read(url)          a GET: {data}, or {code} when it failed
     write(url, body)   a POST that saves: {data}, or {code} when it was refused
     hold()             why nothing can be saved now, or ''
     refusalText(code)  the page's own words for a refusal, or ''
     saved(change)      {p, data, words}: the undo entry, the redraw, the report */
(function () {
  'use strict';
  const AR = document.documentElement.lang === 'ar';
  const WORDS = AR ? {
    title: 'تغيير المدرس', choose: 'اختيار مدرس', now: 'المدرس الآن:', nobody: 'بلا مدرس الآن',
    own: n => `مدرسو هذا المقرر (${n})`, others: n => `مدرسون آخرون (${n})`, all: n => `المدرسون (${n})`,
    theirs: (department, some) => `يختار قسم ${department} مدرسي هذا المقرر${some ? '' : '، ولم يختر أحداً بعد'}.`,
    busy: 'محاضرة أخرى في هذا الوقت:', away: 'هذا الوقت خارج أوقات التدريس المتاحة.', join: '، ',
    loading: 'جارٍ قراءة المدرسين…', failed: 'تعذّرت قراءة المدرسين.', retry: 'أعد المحاولة', noMatch: 'لا يوجد مدرس يطابق التصفية.',
    saving: 'جارٍ الحفظ…',
    saved: name => `المدرس الآن: ${name}.`, savedNone: 'بلا مدرس الآن: يُحدَّد لاحقاً.',
    changed: 'غيّر شخص آخر مدرس هذه الشعبة. هذا مدرسها الآن.', gone: 'لم يعد هذا المدرس في القائمة.',
    hasRole: 'لهذا المدرس دور آخر في هذه الشعبة.', notNamed: 'لم يعد هذا المدرس من مدرسي هذا المقرر.', fromList: 'يأخذ هذا الجدول مدرسيه من صفحة هيئة التدريس.',
    missing: 'لم تعد هذه الشعبة في الجدول.', notSaved: 'لم يتغيّر المدرس.',
  } : {
    title: 'Change teacher', choose: 'Choose a teacher', now: 'Teacher now:', nobody: 'No teacher now',
    own: n => `Teachers of this course (${n})`, others: n => `Other teachers (${n})`, all: n => `Teachers (${n})`,
    theirs: (department, some) => `${department} chooses the teachers of this course${some ? '' : ', and has chosen nobody yet'}.`,
    busy: 'Another class at this time:', away: 'This time is outside their teaching times.', join: ', ',
    loading: 'Reading the teachers…', failed: 'The teachers could not be read.', retry: 'Try again', noMatch: 'No teacher matches the filter.',
    saving: 'Saving…',
    saved: name => `Teacher now: ${name}.`, savedNone: 'No teacher now: to be decided.',
    changed: 'Somebody else has changed this section’s teacher. This is who it is now.', gone: 'This teacher is not on the list any more.',
    hasRole: 'This teacher has the section already, in another role.', notNamed: 'This teacher is not one of this course’s teachers any more.', fromList: 'This timetable’s teachers come from the Instructors page.',
    missing: 'This section is no longer in the timetable.', notSaved: 'The teacher was not changed.',
  };
  const REFUSED = { TEACHER_CHANGED: WORDS.changed, TEACHER_NOT_FOUND: WORDS.gone, TEACHER_HAS_ROLE: WORDS.hasRole,
    TEACHER_NOT_NAMED: WORDS.notNamed, TEACHERS_FROM_LIST: WORDS.fromList, NOT_FOUND: WORDS.missing };
  // Refused because the list is out of date: it is read again.
  const OUTDATED = new Set(['TEACHER_CHANGED', 'TEACHER_NOT_FOUND', 'TEACHER_NOT_NAMED']);
  const BY_NAME = new Intl.Collator('ar');
  const isolate = text => `\u2066${text}\u2069`;
  const toBeDecided = () => window.TimetableSectionTeacher.words.tbd;

  function start(page) {
    const $ = name => document.getElementById(`teacherChange${name}`);
    const dialog = $('Dialog');
    const layer = window.UXControls?.dialog;
    if (!dialog || !layer) return null;
    const filter = $('Filter');
    /* The section the dialog is about while it is open. `was` and `choice` are the
       values of its rows: a teacher's id as text, '' for nobody yet, and null for no row:
       none is chosen, or somebody teaches it who is not on the list (`answer.name`).
       `failed`: why the list could not be read. */
    let session = null;

    const wordsOf = code => REFUSED[code] || page.refusalText(code);
    const nameOf = value => session.answer.teachers.find(one => String(one.id) === value)?.name || '';
    function say(text) {
      const line = $('Alert');
      line.textContent = text;
      line.hidden = !text;
    }

    /* A name, a second one that says something else, and why to think twice. */
    function teacherHtml(one) {
      const second = one.name_ar && one.name_ar.trim() !== one.name.trim() ? one.name_ar : '';
      const doubts = [one.busy.length > 0 && safeHtml`${WORDS.busy} <bdi>${one.busy.join(WORDS.join)}</bdi>`, one.away && WORDS.away].filter(Boolean);
      return rowHtml(String(one.id), one.name, `${one.name} ${second}`, safeHtml`${second && safeHtml`<span class="ux-choice-desc"><bdi>${second}</bdi></span>`}
        ${doubts.map(words => safeHtml`<span class="ux-choice-desc">${words}</span>`)}`, doubts.length > 0);
    }
    function rowHtml(value, name, found, more = null, doubt = false) {
      const radio = safeHtml`<input type="radio" name="teacherChoice" value="${value}">`;
      return doubt
        ? safeHtml`<label class="ux-choice" data-tone="warning" data-filter="${foldSearch(found)}">${radio}
        <span class="ux-choice-title"><span class="ux-tone-icon" data-tone="warning" aria-hidden="true"></span><bdi>${name}</bdi></span>${more}</label>`
        : safeHtml`<label class="ux-choice" data-filter="${foldSearch(found)}">${radio}<span class="ux-choice-title"><bdi>${name}</bdi></span>${more}</label>`;
    }
    function groupHtml(legend, rows) {
      return rows.length > 0 && safeHtml`<fieldset class="ux-choice-list tw-room-group" data-ux-submit>${legend && safeHtml`<legend class="ux-field-label">${legend(rows.length)}</legend>`}${rows}</fieldset>`;
    }
    function listHtml() {
      const { answer, failed, was } = session;
      if (failed) return safeHtml`<p class="ux-choice-status" role="status">${failed} <button type="button" class="btn btn-sm btn-neutral" data-teacher-change-retry>${WORDS.retry}</button></p>`;
      if (!answer) return safeHtml`<p class="ux-choice-status" role="status">${WORDS.loading}</p>`;
      const [own, others] = [true, false].map(named => answer.teachers.filter(one => one.named === named).map(teacherHtml));
      const by = answer.chosen_by;
      return safeHtml`${was !== '' && groupHtml(null, [rowHtml('', toBeDecided(), toBeDecided())])}${groupHtml(WORDS.own, own)}${groupHtml(own.length || by ? WORDS.others : WORDS.all, others)}
        <p class="ux-choice-status" id="teacherChangeNoMatch" role="status" hidden>${WORDS.noMatch}</p>
        ${by && safeHtml`<p class="ux-choice-status" id="teacherChangeTheirs">${WORDS.theirs((AR && by.name_ar) || by.name, own.length > 0)}</p>`}`;
    }
    function draw() {
      $('List').innerHTML = String(listHtml());
      // Until the list is here, whom the board shows.
      const now = session.answer ? nameOf(session.was) || session.answer.name : window.TimetableSectionTeacher.teacherOf(session.p).name;
      $('Now').innerHTML = String(now ? safeHtml`${WORDS.now} <bdi>${now}</bdi>` : safeHtml`${WORDS.nobody}`);
      dialog.querySelectorAll('input[name="teacherChoice"]').forEach(radio => { radio.checked = radio.value === session.choice; });
      narrow();
    }
    /* Only the rows with every word typed. A chosen row it hides is not chosen any more. */
    function narrow() {
      const typed = foldSearch(filter.value).split(' ');
      const rows = [...dialog.querySelectorAll('[data-filter]')];
      rows.forEach(row => { row.hidden = !typed.every(word => row.dataset.filter.includes(word)); });
      dialog.querySelectorAll('.tw-room-group').forEach(group => { group.hidden = !group.querySelector('.ux-choice:not([hidden])'); });
      if ($('NoMatch')) $('NoMatch').hidden = !rows.length || rows.some(row => !row.hidden);
      const chosen = dialog.querySelector('input[name="teacherChoice"]:checked');
      if (chosen?.closest('[hidden]')) {
        chosen.checked = false;
        session.choice = null;
      }
      sync();
    }

    function sync() {
      if (!session || !layer.isOpen(dialog)) return;
      const { answer, choice, was, pending } = session;
      const hold = pending ? WORDS.saving : page.hold();
      $('Save').disabled = Boolean(hold) || !answer || choice === null || choice === was;
      const note = $('Note');
      if (note.textContent !== hold) note.textContent = hold;
    }

    /* Who may teach it and who does now, always as they are at this moment. */
    async function ask() {
      const mine = session;
      Object.assign(mine, { answer: null, failed: '', choice: null });
      draw();
      const result = await page.read(`/ops/tw/placements/${mine.p.id}/teachers/`);
      if (session !== mine) return;
      if (result.data) {
        // By name as people read it: the hamza of an alef does not part two names.
        result.data.teachers.sort((a, b) => BY_NAME.compare(a.name, b.name));
        mine.answer = result.data;
        mine.was = mine.choice = result.data.teacher_id !== null ? String(result.data.teacher_id) : result.data.name ? null : '';
      } else mine.failed = wordsOf(result.code) || WORDS.failed;
      draw();
    }
    function open(p, returnFocus) {
      session = { p, was: '', choice: null, answer: null, failed: '', pending: false };
      $('Title').innerHTML = String(safeHtml`${WORDS.title} · <bdi>${p.course_code} ${p.section}</bdi>`);
      filter.value = '';
      say('');
      // What a page's own words about another change are kept apart from.
      dialog.dataset.twAbout = `placement:${p.id}`;
      const opened = layer.open(dialog, { initialFocus: () => filter, returnFocus });
      if (opened) ask(); else session = null;
      return opened;
    }

    async function save() {
      const mine = session;
      sync();
      if (!mine || $('Save').disabled) return;
      const { p, was, choice } = mine;
      const name = choice ? nameOf(choice) : '';
      const id = value => (value ? Number(value) : null);
      mine.pending = true;
      say('');
      sync();
      const result = await page.write('/ops/tw/section-teacher/', { term_section_id: p.term_section_id, teacher_id: id(choice), seen: id(was) });
      mine.pending = false;
      if (!result.data) {
        const words = wordsOf(result.code) || WORDS.notSaved;
        // Closed while the save was out: nothing of the dialog is left to say it in.
        if (session !== mine) { notify.warning(words); return; }
        say(words);
        if (OUTDATED.has(result.code)) ask(); else sync();
        return;
      }
      if (session === mine) layer.close(dialog, 'done');
      page.saved({ p, data: result.data, words: name ? WORDS.saved(isolate(name)) : WORDS.savedNone });
    }

    filter.addEventListener('input', narrow);
    // Enter takes the one teacher left (never a save), and Escape with a text in it clears it.
    filter.addEventListener('keydown', event => {
      if (event.isComposing) return;
      if (event.key === 'Enter') {
        event.preventDefault();
        const shown = [...dialog.querySelectorAll('.ux-choice:not([hidden]) input[name="teacherChoice"]')];
        if (shown.length !== 1) return;
        shown[0].checked = true;
        shown[0].dispatchEvent(new Event('change', { bubbles: true }));
        shown[0].focus();
      } else if (event.key === 'Escape' && filter.value) {
        event.preventDefault();
        event.stopPropagation();
        filter.value = '';
        narrow();
      }
    });
    dialog.addEventListener('change', event => {
      if (event.target.name !== 'teacherChoice') return;
      session.choice = event.target.value;
      say('');
      sync();
    });
    dialog.addEventListener('click', event => {
      if (event.target.closest?.('[data-teacher-change-retry]')) { filter.focus(); ask(); }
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

  window.TimetableTeacherChange = { start, WORDS };
})();
