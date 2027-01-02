/* page-sections-import.js: a file of sections, what reading it would change, and writing it
   (sections_import.html).

   The server tells two kinds of file apart. The college's page (`kind: 'college_page'`) says its own
   term and side, and its teachers are matched with the people who are known here. The Oracle report
   takes the term and the programs that are chosen beside the file.
   Nothing is written without a preview, and another file or another choice takes the preview back.
   The server compares once more before it writes, and refuses what has changed since. */
(function () {
  'use strict';

  const IS_AR = document.documentElement.lang === 'ar';
  const CONFIG = window.sectionsImportConfig || {};
  const MAX_UPLOAD_BYTES = 10 * 1024 * 1024;
  const ALLOWED_SUFFIXES = ['.html', '.htm', '.mhtml', '.mht'];
  const COMMA = IS_AR ? '، ' : ', ';
  const WEEK = ['SUN', 'MON', 'TUE', 'WED', 'THU', 'FRI', 'SAT'];
  const DAYS = IS_AR
    ? ['الأحد', 'الاثنين', 'الثلاثاء', 'الأربعاء', 'الخميس', 'الجمعة', 'السبت']
    : ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];

  const figure = (value) => number(value).toLocaleString('en');
  const sections = (count) => `${figure(count)} ${count === 1 ? 'section' : 'sections'}`;

  const T = {
    requestFailed: IS_AR ? 'تعذر الاتصال بالخادم. حاول مرة أخرى.' : 'Could not reach the server. Please try again.',
    chooseFileFirst: IS_AR ? 'اختر ملفًا أولًا.' : 'Choose a file first.',
    invalidFileType: IS_AR ? 'يجب أن يكون الملف صفحة محفوظة: HTML أو HTM أو MHTML.' : 'The file must be a saved page: HTML, HTM or MHTML.',
    emptyFile: IS_AR ? 'الملف المحدد فارغ.' : 'The selected file is empty.',
    fileTooLarge: IS_AR ? 'حجم الملف أكبر من الحد المسموح (10 ميجابايت).' : 'The file exceeds the 10 MB upload limit.',
    noFile: IS_AR ? 'اختر ملفًا أو أسقطه هنا' : 'Choose a file or drop it here',
    size: (bytes) => (bytes >= 1024 * 1024
      ? `${(bytes / 1024 / 1024).toFixed(1)} ${IS_AR ? 'ميجابايت' : 'MB'}`
      : `${Math.max(1, Math.round(bytes / 1024))} ${IS_AR ? 'كيلوبايت' : 'KB'}`),
    noPreview: IS_AR ? 'لا توجد معاينة بعد' : 'No preview yet',
    reading: IS_AR ? 'جارٍ قراءة الملف…' : 'Reading the file…',
    // Words by which shared-ux.js knows a button at work.
    loading: IS_AR ? 'جارٍ القراءة...' : 'Loading...',
    inserting: IS_AR ? 'جارٍ الإدخال...' : 'Inserting...',
    preview: IS_AR ? 'معاينة' : 'Preview',
    previewAgain: IS_AR ? 'معاينة من جديد' : 'Preview again',
    previewReady: (count) => (IS_AR ? `المعاينة جاهزة. الشعب: ${figure(count)}` : `The preview is ready: ${sections(count)}`),
    previewFailed: IS_AR ? 'تعذر إنشاء المعاينة.' : 'Could not create the preview.',
    stalePreview: IS_AR ? 'تغيّر أحد الاختيارات. أعد المعاينة.' : 'A choice has changed. Preview again.',
    chooseProgram: IS_AR ? 'لا يمكن الإدخال: اختر برنامجًا واحدًا على الأقل، ثم أعد المعاينة.' : 'Nothing can be inserted yet: choose at least one program, then preview again.',
    unassignedBlocked: (count) => (IS_AR
      ? `لا يمكن الإدخال: ستبقى شعب بلا برنامج، وعددها ${figure(count)}. اختر برامجها ثم أعد المعاينة.`
      : `Nothing can be inserted: ${sections(count)} would be left without a program. Choose the programs, then preview again.`),
    cannotImport: IS_AR ? 'لا يمكن إدخال هذه المعاينة بأمان. غيّر الاختيارات ثم أعد المعاينة.' : 'This preview cannot be inserted safely. Change the choices, then preview again.',

    // what the file holds
    oracleReport: IS_AR ? 'تقرير Oracle' : 'Oracle report',
    collegePage: IS_AR ? 'صفحة الكلية' : 'College page',
    departmentPage: IS_AR ? 'صفحة قسم واحد' : 'Page of one department',
    term: IS_AR ? 'الفصل' : 'Term',
    termName: (year, term) => (IS_AR ? `الفصل ${term}، ${year}` : `Term ${term}, ${year}`),
    side: IS_AR ? 'الشطر' : 'Students',
    men: IS_AR ? 'طلاب' : 'Men',
    women: IS_AR ? 'طالبات' : 'Women',
    department: IS_AR ? 'القسم' : 'Department',
    meetings: IS_AR ? 'اللقاءات' : 'Meetings',
    linksAdded: IS_AR ? 'ارتباطات برامج تُضاف' : 'Program links added',
    linksRemoved: IS_AR ? 'ارتباطات برامج تُزال' : 'Program links removed',
    linksPromoted: IS_AR ? 'ارتباطات تُثبت من الملف' : 'Links now from the file',
    linksAfter: IS_AR ? 'ارتباطات البرامج بعد الإدخال' : 'Program links afterwards',
    withoutTeacher: IS_AR ? 'شعب بلا أستاذ في الصفحة' : 'Sections without a teacher',
    emptyRows: IS_AR ? 'صفوف فارغة تُركت' : 'Empty rows, left out',
    otherSide: IS_AR ? 'صفوف الشطر الآخر تُركت' : 'Rows of the other side, left out',
    unreadable: IS_AR ? 'صفوف لم تُقرأ' : 'Rows that could not be read',
    contradictions: IS_AR ? 'شعب طُبعت مرتين باختلاف، تُؤخذ الأولى' : 'Printed twice in two ways, the first is taken',
    seatsUnknown: IS_AR ? 'شعب لن تُعرف مقاعدها الشاغرة بعد الإدخال' : 'Sections whose free seats will not be known any more',
    noPlan: IS_AR ? 'مقررها ليس في أي خطة' : 'In no study plan',
    noProgram: IS_AR ? 'بلا برنامج' : 'Without a program',
    stays: (count, oneDepartment) => (IS_AR
      ? `شعب موجودة وليست في الصفحة${oneDepartment ? ' لأنها لقسم واحد' : ''}، تبقى كما هي: ${figure(count)}`
      : `${sections(count)} here ${count === 1 ? 'is' : 'are'} not on the page${oneDepartment ? ' of this one department' : ''} and stay${count === 1 ? 's as it is' : ' as they are'}.`),

    // the sections
    section: IS_AR ? 'الشعبة' : 'Section',
    times: IS_AR ? 'الأوقات' : 'Times',
    room: IS_AR ? 'القاعة' : 'Room',
    registered: IS_AR ? 'المسجلون' : 'Registered',
    teacher: IS_AR ? 'الأستاذ' : 'Teacher',
    programs: IS_AR ? 'البرامج' : 'Programs',
    result: IS_AR ? 'النتيجة' : 'Result',
    of: (limit) => (IS_AR ? `من ${limit}` : `of ${limit}`),
    was: IS_AR ? 'كان' : 'was',
    isNew: IS_AR ? 'جديدة' : 'New',
    isChanged: IS_AR ? 'متغيرة' : 'Changed',
    allPrograms: IS_AR ? 'كل البرامج' : 'All programs',
    none: IS_AR ? 'لا شيء' : 'None',
    found: (shown, all) => (IS_AR ? `الشعب: ${figure(shown)} من ${figure(all)}` : `${figure(shown)} of ${sections(all)}`),
    firstRows: (shown, all) => (IS_AR ? `تُعرض أول اللقاءات: ${figure(shown)} من ${figure(all)}` : `The first ${figure(shown)} of ${figure(all)} meetings are shown`),

    // the lists of the college's page
    closedTitle: (count) => (IS_AR ? `شعب مغلقة في الصفحة: لا تُعرض في التخطيط (${count})` : `Closed on the page: the planners do not show them (${count})`),
    openedTitle: (count) => (IS_AR ? `شعب عادت مفتوحة في الصفحة: تُعرض في التخطيط من جديد (${count})` : `Open again on the page: the planners show them again (${count})`),
    studentsHere: (count) => (IS_AR ? `طلاب مسجلون عندنا: ${count}` : `students registered here: ${count}`),
    namesSummary: (known, fresh, questions) => (IS_AR
      ? `معروفون: ${known} · جدد: ${fresh} · أسئلة: ${questions}`
      : `Known: ${known} · new: ${fresh} · questions: ${questions}`),
    namesNew: (count) => (IS_AR ? `أسماء جديدة تُضاف عند التأكيد (${count})` : `New names, added when you confirm (${count})`),
    similarTo: (names) => (IS_AR ? `قريب من: ${names}` : `close to: ${names}`),
    waiting: (count) => (IS_AR ? `أسماء بلا جواب: ${count}` : `${count} ${count === 1 ? 'name' : 'names'} without an answer`),

    // writing it
    insert: (count) => (IS_AR ? `إدخال الشعب: ${figure(count)}` : `Insert ${sections(count)}`),
    insertFailed: IS_AR ? 'تعذر إدخال الشعب.' : 'Could not insert the sections.',
    cancel: IS_AR ? 'إلغاء' : 'Cancel',
    exactConfirmation: (phrase) => (IS_AR ? `اكتب ${phrase} بالحروف والمسافات نفسها.` : `Type ${phrase} with the exact letters and spacing.`),
    confirmTitle: IS_AR ? 'إدخال الشعب' : 'Insert sections',
    confirmReport: (term, count, programs) => String(IS_AR
      ? safeHtml`سيتم دمج <strong>${count}</strong> شعبة في الفصل <strong dir="ltr">${term}</strong> وربطها بالبرامج <strong>${programs}</strong>. ستُستبدل لقاءات الشعب المطابقة، لذلك لا يُدمج شيء دون نسخة احتياطية حديثة.`
      : safeHtml`This will merge <strong>${count}</strong> sections of term <strong>${term}</strong> for <strong>${programs}</strong>. Meetings on matching sections will be replaced, so nothing is merged without a fresh backup.`),
    confirmCollege: (count, people, waiting) => {
      const wait = !waiting ? '' : IS_AR
        ? ` أسماء بلا جواب: ${waiting}. تبقى شعبهم بلا تغيير في الأستاذ.`
        : waiting === 1 ? ' 1 name has no answer: its sections keep the teacher they have.' : ` ${waiting} names have no answer: their sections keep the teacher they have.`;
      return String(IS_AR
        ? safeHtml`سيُدخل <strong>${count}</strong> شعبة ويُضاف <strong>${people}</strong> شخصًا جديدًا.${wait}`
        : safeHtml`This writes <strong>${count}</strong> sections and adds <strong>${people}</strong> new people.${wait}`);
    },
    insertedReport: (count, meetings, backup) => (IS_AR
      ? `تم الدمج بنجاح: ${count} شعبة و${meetings} لقاء.${backup ? ` النسخة الاحتياطية: ${backup}.` : ''}`
      : `Merge completed: ${count} sections and ${meetings} meetings.${backup ? ` Backup: ${backup}.` : ''}`),
    insertedCollege: (impact, people, page) => (IS_AR
      ? `تم: ${impact.sections_new} شعبة جديدة و${impact.sections_existing} موجودة، و${people.teachers} أستاذًا، منهم ${people.new_people} أشخاص جدد.${people.waiting.length ? ` أسماء تنتظر جوابًا: ${people.waiting.length}.` : ''}`
      : `Done: ${impact.sections_new} new sections and ${impact.sections_existing} existing ones, ${people.teachers} teachers, ${people.new_people} of them new people.${people.waiting.length ? ` Names still waiting for an answer: ${people.waiting.length}.` : ''}`)
      + (page.closed.length ? ` ${T.closedTitle(page.closed.length)}.` : '')
      + (page.opened.length ? ` ${T.openedTitle(page.opened.length)}.` : ''),

    unexpectedHtml: IS_AR
      ? 'أعاد الخادم صفحة HTML بدلاً من البيانات المطلوبة. قد تكون الجلسة منتهية؛ حدّث الصفحة وسجّل الدخول مجددًا.'
      : 'The server returned an HTML page instead of the requested data. Your session may have expired; refresh and sign in again.',
    unexpectedResponse: (status, statusText, details) => {
      const suffix = details ? `: ${details}` : '';
      return IS_AR
        ? `استجابة غير متوقعة من الخادم (HTTP ${status}${statusText ? ` ${statusText}` : ''})${suffix}`
        : `Unexpected server response (HTTP ${status}${statusText ? ` ${statusText}` : ''})${suffix}`;
    },
  };

  const NOTHING = {
    token: null,
    shown: false,
    done: false,
    kind: '',
    term: '',
    defaultPrograms: [],
    isDepartment: false,
    canImport: false,
    confirmationPhrase: '',
    impact: {},
    newPeople: 0,
    sections: [],
    sentRows: 0,
    totalRows: 0,
  };
  const state = { ...NOTHING, requestVersion: 0, isParsing: false };

  const tabs = Array.from(document.querySelectorAll('#previewTabs [data-show]'));
  const checkboxes = Array.from(document.querySelectorAll('.si-program-checkbox'));
  const isDepartment = () => q('dept').getAttribute('aria-checked') === 'true';

  function number(value) {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : 0;
  }

  async function readApiResponse(response) {
    const contentType = String(response.headers.get('content-type') || '').toLowerCase();
    const body = await response.text();
    if (contentType.includes('application/json') || contentType.includes('text/json')) {
      try {
        const data = JSON.parse(body);
        if (data && typeof data === 'object') return data;
      } catch (_error) {
        // Fall through to the safe diagnostic response below.
      }
    }

    const looksLikeHtml = contentType.includes('text/html') || /^\s*</.test(body);
    if (looksLikeHtml) {
      return {
        error: T.unexpectedHtml,
        code: 'unexpected_html_response',
        http_status: response.status,
      };
    }
    const details = body.replace(/\s+/g, ' ').trim().slice(0, 240);
    return {
      error: T.unexpectedResponse(response.status, response.statusText, details),
      code: 'unexpected_response',
      http_status: response.status,
    };
  }

  /* What happened: 'critical', 'warning' or 'done' in a line over the preview. 'quiet' is for a
     screen reader only, where the page shows the same. */
  function say(tone, text) {
    q('status').textContent = text;
    q('statusNote').dataset.tone = tone;
    q('statusNote').classList.toggle('visually-hidden', tone === 'quiet');
  }

  function answered(data) {
    q('out').textContent = JSON.stringify(data, null, 2);
    q('toggleTech').hidden = false;
  }

  function selectedPrograms() {
    return checkboxes.filter((checkbox) => checkbox.checked)
      .map((checkbox) => String(checkbox.value || '').trim().toUpperCase())
      .filter(Boolean)
      .sort();
  }

  function samePrograms(left, right) {
    return left.length === right.length && left.every((value, index) => value === right[index]);
  }

  // ── what is on the screen ──

  /* The parts of a preview, or the word that there is none. */
  function showPreview() {
    const { shown, kind } = state;
    q('noPreview').hidden = shown;
    q('noPreviewSaid').textContent = state.isParsing ? T.reading : T.noPreview;
    q('figures').hidden = !shown;
    q('fileFacts').hidden = !shown;
    q('oracleOptions').hidden = shown && kind === 'college_page';
    q('parseBtn').textContent = state.isParsing ? T.loading : shown ? T.previewAgain : T.preview;
    // Who can fetch the lists from the portal presses that first, as long as there is no file.
    const first = !shown && (file.files.length > 0 || !q('siPortal'));
    q('parseBtn').classList.toggle('btn-primary', first);
    q('parseBtn').classList.toggle('btn-outline-secondary', !first);
    const open = tabs.filter((tab) => !tab.hidden);
    q('previewTabs').hidden = !shown || open.length < 2;
    openTab('all');
  }

  function openTab(name) {
    const chosen = tabs.find((tab) => tab.dataset.show === name);
    for (const tab of tabs) tab.classList.toggle('active', tab === chosen);
    for (const id of ['rowsBox', 'closedBox', 'openedBox', 'namesPanel']) {
      q(id).hidden = !state.shown || id !== chosen.getAttribute('aria-controls');
    }
    q('rowsBox').scrollTop = 0;
    showRows();
  }

  /* The sections of the open tab that the field finds: every word of it, anywhere in the row. */
  function showRows() {
    const open = tabs.find((tab) => tab.classList.contains('active')).dataset.show;
    const words = foldSearch(q('rowFind').value).split(' ').filter(Boolean);
    let count = 0;
    for (const one of state.sections) {
      const inTab = open === 'new' ? one.change?.new : open === 'changed' ? one.change && !one.change.new : true;
      const found = Boolean(inTab) && words.every((word) => one.said.includes(word));
      one.row.hidden = !found;
      count += found;
    }
    q('noRows').hidden = count > 0;
    const all = number(state.impact.sections_unique);
    q('rowSummary').textContent = words.length ? T.found(count, all)
      : state.totalRows > state.sentRows ? T.firstRows(state.sentRows, state.totalRows) : '';
    showFoot();
  }

  function unanswered() {
    return Array.from(q('namesQuestions').querySelectorAll('.nq-answer')).filter((field) => !field.value).length;
  }

  function showFoot() {
    const waiting = state.shown && !state.done ? unanswered() : 0;
    q('namesWaiting').hidden = waiting === 0;
    q('namesWaiting').textContent = T.waiting(waiting);
    q('insertBtn').hidden = state.done;
    // The other list from the portal, once this one is written (sections-from-portal.js names it).
    const next = q('siNext');
    if (next) next.hidden = !state.done || !next.textContent;
    const more = q('rowSummary').textContent || next?.textContent;
    q('insertRow').hidden = !state.shown || (state.done && !more);
  }

  function setInsertEnabled(enabled) {
    q('insertBtn').disabled = !enabled;
    q('insertBtn').textContent = T.insert(number(state.impact.sections_unique));
  }

  function invalidatePreview(announce) {
    const hadPreview = state.shown || state.isParsing;
    Object.assign(state, NOTHING, { requestVersion: state.requestVersion + 1, isParsing: false });
    q('tbody').replaceChildren();
    q('rowFind').value = '';
    window.NameQuestion?.show(q('namesQuestions'), []);
    setInsertEnabled(false);
    showPreview();
    if (announce && hadPreview) say('warning', T.stalePreview);
  }

  // ── the sections ──

  /* [[day, start, end], …]: each time with its days, "Sun, Tue 09:00–10:15". */
  function timesOf(meetings) {
    const place = (one) => WEEK.indexOf(one[0]);
    const groups = new Map();
    [...meetings].sort((a, b) => place(a) - place(b) || String(a[1]).localeCompare(String(b[1]))).forEach(([day, start, end]) => {
      if (!day && !start) return;
      const time = start ? `${start}–${end}` : '';
      const name = DAYS[WEEK.indexOf(day)] || day;
      const days = groups.get(time) || [];
      if (!days.includes(name)) days.push(name);
      groups.set(time, days);
    });
    return [...groups].map(([time, days]) => safeHtml`<span class="si-time">${days.join(COMMA)} <bdi dir="ltr">${time}</bdi></span>`);
  }

  /* One of each section: the server sends a row for each of its meetings. */
  function sectionsOf(rows, changes) {
    const found = new Map();
    for (const row of rows) {
      const course = String(row.course_key || `${row.course_code || ''}${row.course_number || ''}`);
      const key = `${course} ${row.section || ''}`;
      if (!found.has(key)) found.set(key, { course, sent: row, change: changes[key] || null, meetings: [], rooms: new Set(), teachers: new Set() });
      const one = found.get(key);
      one.meetings.push([String(row.day || '').toUpperCase(), row.start_time || '', row.end_time || '']);
      if (row.room) one.rooms.add(String(row.room));
      if (row.instructor) one.teachers.add(String(row.instructor));
    }
    return [...found.values()];
  }

  function programsSaid(programs) {
    if (!programs.length) return safeHtml`<span class="pill-status pill-r">${T.none}</span>`;
    if (programs.length > 1 && programs.length === checkboxes.length) return T.allPrograms;
    return safeHtml`<bdi dir="ltr">${programs.join(', ')}</bdi>`;
  }

  function seatsSaid({ registered_count: taken, available_capacity: limit }) {
    const known = (value) => value !== null && value !== undefined && String(value).trim() !== '';
    return safeHtml`${known(taken) ? taken : '–'}${known(limit) ? safeHtml` <small>${T.of(limit)}</small>` : ''}`;
  }

  function rowOf(one) {
    const { sent, change } = one;
    const programs = Array.isArray(sent.effective_programs) ? sent.effective_programs : state.defaultPrograms;
    const times = timesOf(one.meetings);
    const served = programsSaid(programs);
    const seats = seatsSaid(sent);
    // `.si-more` is for a narrow window, whose table has no room for the columns of their own.
    return safeHtml`<tr role="row">
      <th scope="row" role="rowheader" class="si-course"><bdi dir="ltr">${one.course}</bdi>${sent.course_name ? safeHtml`<small><bdi>${courseDisplayName(sent.course_name)}</bdi></small>` : ''}<small class="si-more">${served}</small></th>
      <td role="cell" class="si-section" data-label="${T.section}"><bdi dir="ltr">${sent.section || '–'}</bdi><small class="si-more">${seats}</small></td>
      <td role="cell" class="si-times" data-label="${T.times}">${times.length ? times : '–'}${change?.times_were ? safeHtml`<small>${T.was} ${timesOf(change.times_were).map((time, index) => safeHtml`${index ? COMMA : ''}${time}`)}</small>` : ''}</td>
      <td role="cell" class="si-room" data-label="${T.room}"><bdi dir="ltr">${[...one.rooms].join(', ') || '–'}</bdi></td>
      <td role="cell" class="si-seats" data-label="${T.registered}"><span>${seats}</span></td>
      <td role="cell" class="si-teacher" data-label="${T.teacher}"><bdi>${[...one.teachers].join(COMMA) || '–'}</bdi>${change?.teacher_was ? safeHtml`<small>${T.was} <bdi>${change.teacher_was}</bdi></small>` : ''}</td>
      <td role="cell" class="si-for" data-label="${T.programs}">${served}</td>
      <td role="cell" class="si-result${change ? '' : ' mc-hide'}" data-label="${T.result}">${change ? safeHtml`<span class="pill-status ${change.new ? 'pill-g' : 'pill-b'}">${change.new ? T.isNew : T.isChanged}</span>` : ''}</td>
    </tr>`;
  }

  function renderRows(data) {
    const rows = Array.isArray(data.preview_rows) ? data.preview_rows : [];
    state.sentRows = rows.length;
    state.totalRows = number(data.total_rows);
    state.sections = sectionsOf(rows, data.changes || {});
    q('tbody').innerHTML = String(safeHtml`${state.sections.map(rowOf)}`);
    state.sections.forEach((one, index) => {
      one.row = q('tbody').rows[index];
      const days = one.meetings.map(([day]) => `${day} ${DAYS[WEEK.indexOf(day)] || ''}`).join(' ');
      one.said = foldSearch(`${one.course} ${one.sent.course_name || ''} ${one.sent.section || ''} ${[...one.rooms].join(' ')} ${[...one.teachers].join(' ')} ${days}`);
    });
    const table = q('tbody').closest('table');
    table.classList.toggle('no-result', !state.sections.some((one) => one.change));
    table.classList.toggle('no-room', !state.sections.some((one) => one.rooms.size));
  }

  function countTabs(counts) {
    for (const tab of tabs) {
      const count = number(counts[tab.dataset.show]);
      tab.hidden = tab.dataset.show !== 'all' && count === 0;
      tab.querySelector('.ux-tab-count').textContent = figure(count);
    }
  }

  // ── the figures, and what the file holds ──

  function renderFigures(impact, kind, more) {
    q('kSections').textContent = figure(impact.sections_unique);
    q('kNew').textContent = figure(impact.sections_new);
    q('kExisting').textContent = figure(impact.sections_existing);
    for (const [id, value] of Object.entries(more)) q(id).textContent = figure(value);
    for (const one of document.querySelectorAll('#figures [data-of]')) one.hidden = one.dataset.of !== kind;
    const unassigned = number(impact.predicted_fully_unassigned_sections);
    q('unassigned').hidden = unassigned === 0;
    q('unassigned').dataset.tone = kind === 'college_page' ? 'warning' : 'critical';
    q('unassignedName').textContent = kind === 'college_page' ? T.noPlan : T.noProgram;
    q('kUnassigned').textContent = figure(unassigned);
  }

  /* A name and its value; a number only where there is something to count. */
  function renderFacts(name, facts) {
    q('effectivePrograms').textContent = name;
    q('impactDetails').replaceChildren(...facts.filter(([, value]) => value).map(([label, value]) => {
      const line = document.createElement('div');
      const what = document.createElement('dt');
      const said = document.createElement('dd');
      what.textContent = label;
      said.dir = 'auto';
      said.textContent = typeof value === 'number' ? figure(value) : value;
      line.append(what, said);
      return line;
    }));
  }

  /* A named list of sections: the `closed` ones of the page, or the ones `opened` again. */
  function renderSections(kind, title, list) {
    q(`${kind}Title`).textContent = title(list.length);
    q(`${kind}List`).replaceChildren(...list.map((one) => lineOf(`${one.course_key} ${one.section}`, one.course_name, one.students ? T.studentsHere(one.students) : '')));
  }

  function lineOf(code, name, end) {
    const item = document.createElement('li');
    item.className = 'row-in';
    for (const [className, text, tag] of [['row-code', code, 'bdi'], ['row-name', name, 'bdi'], ['row-end', end, 'span']]) {
      if (!text) continue;
      const part = document.createElement('span');
      const words = document.createElement(tag);
      part.className = className;
      words.textContent = text;
      part.append(words);
      item.append(part, ' ');
    }
    return item;
  }

  /* The teachers of the college's page: how many we know, the new names, the questions. */
  function renderNames(names) {
    const fresh = Array.isArray(names.new) ? names.new : [];
    const questions = Array.isArray(names.questions) ? names.questions : [];
    q('namesSummary').textContent = T.namesSummary(number(names.known), fresh.length, questions.length);
    window.NameQuestion.show(q('namesQuestions'), questions, { later: true });
    q('namesQuestionsBox').hidden = questions.length === 0;
    q('namesNewTitle').textContent = T.namesNew(fresh.length);
    q('namesNew').replaceChildren(...fresh.map((one) => lineOf('', one.name, one.similar.length ? T.similarTo(one.similar.join(COMMA)) : '')));
    q('namesNewBox').hidden = fresh.length === 0;
  }

  // ── the preview ──

  function applyCollegePreview(data) {
    const { page, names, impact = {} } = data;
    Object.assign(state, {
      kind: 'college_page',
      token: data.token || null,
      shown: true,
      canImport: data.can_import === true,
      confirmationPhrase: String(data.confirmation_phrase || ''),
      impact,
      newPeople: names.new.length,
    });
    renderRows(data);
    renderFigures(impact, 'college_page', { kTimes: page.times_changed, kTeachers: page.teachers_replaced });
    renderFacts(page.department ? T.departmentPage : T.collegePage, [
      [T.department, page.department],
      [T.term, T.termName(page.year, page.term)],
      [T.side, page.side === 'M' ? T.men : T.women],
      [T.meetings, number(impact.meeting_rows_unique)],
      [T.linksAdded, number(impact.membership_adds)],
      [T.withoutTeacher, number(page.without_teacher)],
      [T.emptyRows, number(page.empty_rows)],
      [T.otherSide, number(page.other_side_rows)],
      [T.unreadable, number(page.unreadable_rows)],
      [T.contradictions, number(page.contradictions)],
      [T.seatsUnknown, number(page.seats_unknown)],
    ]);
    q('mergeOnly').textContent = page.not_on_page ? T.stays(page.not_on_page, Boolean(page.department)) : MERGE_ONLY;
    renderSections('closed', T.closedTitle, page.closed);
    renderSections('opened', T.openedTitle, page.opened);
    renderNames(names);
    countTabs({
      all: impact.sections_unique,
      new: state.sections.filter((one) => one.change?.new).length,
      changed: state.sections.filter((one) => one.change && !one.change.new).length,
      closed: page.closed.length,
      opened: page.opened.length,
      names: names.new.length + names.questions.length,
    });
    showPreview();
    const canInsert = Boolean(state.token && state.canImport);
    setInsertEnabled(canInsert);
    if (canInsert) say('quiet', T.previewReady(number(impact.sections_unique)));
    else say('critical', T.cannotImport);
  }

  function applyPreview(data, captured) {
    if (data.kind === 'college_page') {
      applyCollegePreview(data);
      return;
    }
    const programs = Array.isArray(data.default_programs)
      ? data.default_programs.map((value) => String(value).trim().toUpperCase()).filter(Boolean).sort()
      : captured.programs;
    const impact = data.impact || {};
    Object.assign(state, {
      kind: 'oracle',
      token: data.token || null,
      shown: true,
      term: String(data.term || ''),
      defaultPrograms: programs,
      isDepartment: captured.isDepartment,
      canImport: data.can_import === true,
      confirmationPhrase: String(data.confirmation_phrase || data.expected_confirmation || ''),
      impact,
    });
    const added = number(impact.membership_adds);
    const removed = number(impact.membership_removes);
    const moved = number(impact.membership_source_changes || impact.membership_promotions);
    renderRows(data);
    renderFigures(impact, 'oracle', { kMembership: added + removed + moved });
    renderFacts(T.oracleReport, [
      [T.meetings, number(impact.meeting_rows_unique)],
      [T.linksAdded, removed + moved ? added : 0],
      [T.linksRemoved, removed],
      [T.linksPromoted, number(impact.membership_promotions)],
      [T.linksAfter, number(impact.programme_assignments_effective)],
    ]);
    q('mergeOnly').textContent = MERGE_ONLY;
    countTabs({ all: impact.sections_unique });
    showPreview();

    const unassigned = number(impact.predicted_fully_unassigned_sections);
    const count = number(impact.sections_unique);
    const canInsert = Boolean(state.token && state.canImport && programs.length && count > 0);
    setInsertEnabled(canInsert);
    if (!programs.length || data.program_selection_required) say('warning', T.chooseProgram);
    else if (unassigned > 0) say('critical', T.unassignedBlocked(unassigned));
    else if (!canInsert) say('critical', T.cannotImport);
    else say('quiet', T.previewReady(count));
  }

  function validateFile(file) {
    if (!file) return T.chooseFileFirst;
    const lowerName = String(file.name || '').toLowerCase();
    if (!ALLOWED_SUFFIXES.some((suffix) => lowerName.endsWith(suffix))) return T.invalidFileType;
    if (!file.size) return T.emptyFile;
    if (file.size > MAX_UPLOAD_BYTES) return T.fileTooLarge;
    return '';
  }

  async function parsePreview() {
    const file = q('oracleFile').files[0];
    const validationError = validateFile(file);
    if (validationError) {
      say('warning', validationError);
      return;
    }

    invalidatePreview(false);
    const requestVersion = ++state.requestVersion;
    state.isParsing = true;
    const captured = { programs: selectedPrograms(), isDepartment: isDepartment() };
    showPreview();
    q('parseBtn').disabled = true;
    say('quiet', T.reading);

    const form = new FormData();
    form.append('oracle_file', file);
    form.append('is_department', captured.isDepartment ? '1' : '0');
    form.append('term', q('fileTerm').value);
    captured.programs.forEach((program) => form.append('default_programs', program));

    try {
      const response = await fetch(CONFIG.previewUrl || '/ops/sections-import/preview/', {
        method: 'POST',
        headers: { 'X-CSRFToken': getCsrfToken() },
        body: form,
      });
      const data = await readApiResponse(response);
      if (requestVersion !== state.requestVersion) return;
      state.isParsing = false;
      answered(data);
      if (!response.ok || data.error || !Array.isArray(data.preview_rows)) {
        showPreview();
        say('critical', data.error || T.previewFailed);
        return;
      }
      applyPreview(data, captured);
      // On a narrow window the preview stands under the file.
      if (window.matchMedia?.('(max-width: 1024px)').matches) q('previewPanel').scrollIntoView({ block: 'start' });
    } catch (_error) {
      if (requestVersion === state.requestVersion) {
        // Also what was drawn of it until then: half a preview says something wrong.
        invalidatePreview(false);
        say('critical', T.requestFailed);
      }
    } finally {
      q('parseBtn').disabled = false;
    }
  }

  // ── writing it ──

  function backupLabel(backup) {
    if (!backup || typeof backup !== 'object') return '';
    return String(backup.backup_file || backup.backup_made?.[IS_AR ? 'ar' : 'en'] || '');
  }

  /* The phrase as it was typed, or nothing: the dialog forgives capitals, the server does not. */
  async function confirmed(body, phrase) {
    const typed = await dlg.confirm({
      title: T.confirmTitle,
      body,
      kind: 'warning',
      confirmText: T.insert(number(state.impact.sections_unique)),
      cancelText: T.cancel,
      typed: phrase,
    });
    if (!typed) return '';
    if (typed !== phrase) {
      notify.warning(T.exactConfirmation(phrase));
      return '';
    }
    return typed;
  }

  async function insertCollegePage() {
    const answers = window.NameQuestion.answers(q('namesQuestions'));
    const another = Object.values(answers).filter((value) => value === 'another').length;
    const body = T.confirmCollege(number(state.impact.sections_unique), state.newPeople + another, unanswered());
    const confirmation = await confirmed(body, state.confirmationPhrase);
    if (!confirmation) return;
    await sendInsert({ token: state.token, confirmation, answers }, (data) => T.insertedCollege(data.impact, data.people, data.page));
  }

  async function insertPreview() {
    if (state.kind === 'college_page') {
      if (state.token && state.canImport) await insertCollegePage();
      return;
    }
    if (!state.token || !state.canImport) {
      notify.warning(T.chooseProgram);
      return;
    }
    if (!samePrograms(selectedPrograms(), state.defaultPrograms) || isDepartment() !== state.isDepartment) {
      invalidatePreview(true);
      return;
    }

    const count = number(state.impact.sections_unique);
    const body = T.confirmReport(state.term, count, state.defaultPrograms.join(COMMA));
    const confirmation = await confirmed(body, state.confirmationPhrase || `IMPORT ${count}`);
    if (!confirmation) return;

    await sendInsert({
      token: state.token,
      is_department: state.isDepartment,
      default_programs: state.defaultPrograms,
      confirmation,
    }, (data) => {
      const impact = data.impact || state.impact;
      return T.insertedReport(
        number(impact.sections_unique || data.rows_total),
        number(impact.meeting_rows_unique || data.meetings_total),
        backupLabel(data.backup),
      );
    });
  }

  async function sendInsert(payload, doneText) {
    q('insertBtn').disabled = true;
    q('parseBtn').disabled = true;
    // The file stays the one that is written.
    pane.inert = true;
    q('insertBtn').textContent = T.inserting;
    say('quiet', T.inserting);
    try {
      const response = await fetch(CONFIG.insertUrl || '/ops/sections-import/insert/', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-CSRFToken': getCsrfToken(),
        },
        body: JSON.stringify(payload),
      });
      const data = await readApiResponse(response);
      answered(data);
      if (!response.ok || data.error) {
        if (['preview_changed', 'preview_stale', 'preview_expired'].includes(data.code)) invalidatePreview(false);
        else setInsertEnabled(state.canImport);
        say('critical', data.error || T.insertFailed);
        return;
      }

      state.token = null;
      state.canImport = false;
      state.done = true;
      setInsertEnabled(false);
      document.dispatchEvent(new Event('sections-written'));
      showFoot();
      say('done', doneText(data));
    } catch (_error) {
      say('critical', T.requestFailed);
      setInsertEnabled(state.canImport);
    } finally {
      q('parseBtn').disabled = false;
      pane.inert = false;
    }
  }

  // ── the file and the choices ──

  const MERGE_ONLY = q('mergeOnly').textContent;
  const pane = document.querySelector('.si-form');
  const box = q('siDropzone');
  const file = q('oracleFile');
  box.addEventListener('dragover', (event) => {
    event.preventDefault();
    box.classList.add('dragover');
  });
  box.addEventListener('dragleave', () => box.classList.remove('dragover'));
  box.addEventListener('drop', (event) => {
    event.preventDefault();
    box.classList.remove('dragover');
    if (!event.dataTransfer.files.length) return;
    file.files = event.dataTransfer.files;
    file.dispatchEvent(new Event('change'));
  });
  file.addEventListener('change', () => {
    const chosen = file.files[0];
    q('oracleFileName').textContent = chosen ? chosen.name : T.noFile;
    q('oracleFileSize').textContent = chosen ? T.size(chosen.size) : '';
    q('oracleFileSize').hidden = !chosen;
    q('oracleFileHint').hidden = Boolean(chosen);
    q('oracleFileClear').hidden = !chosen;
    box.classList.toggle('has-file', Boolean(chosen));
    invalidatePreview(false);
    const error = chosen ? validateFile(chosen) : '';
    say(error ? 'warning' : 'quiet', error);
  });
  /* While a file is written, its place takes no other one. Nor does the browser open it instead,
     which would leave this page. */
  for (const kind of ['dragover', 'drop']) {
    window.addEventListener(kind, (event) => { if (pane.inert) event.preventDefault(); });
  }
  /* For sections-from-portal.js: a list that it fetched takes the place of a file and is previewed.
     Without one the place is empty again. */
  window.SectionsImport = {
    take(list) {
      const carried = new DataTransfer();
      if (list) carried.items.add(list);
      file.files = carried.files;
      file.dispatchEvent(new Event('change'));
      if (list) parsePreview();
    },
  };
  q('oracleFileClear').addEventListener('click', () => {
    file.value = '';
    file.dispatchEvent(new Event('change'));
    file.focus();
  });

  const tickAll = (on) => {
    checkboxes.forEach((checkbox) => { checkbox.checked = on; });
    invalidatePreview(true);
  };
  checkboxes.forEach((checkbox) => checkbox.addEventListener('change', () => invalidatePreview(true)));
  q('selectAllPrograms').disabled = checkboxes.length === 0;
  q('clearPrograms').disabled = checkboxes.length === 0;
  q('selectAllPrograms').addEventListener('click', () => tickAll(true));
  q('clearPrograms').addEventListener('click', () => tickAll(false));
  q('dept').addEventListener('click', () => {
    q('dept').setAttribute('aria-checked', String(!isDepartment()));
    invalidatePreview(true);
  });
  q('fileTerm').addEventListener('change', () => invalidatePreview(true));

  q('parseBtn').addEventListener('click', parsePreview);
  q('insertBtn').addEventListener('click', insertPreview);
  for (const tab of tabs) tab.addEventListener('click', () => openTab(tab.dataset.show));
  q('namesWaiting').addEventListener('click', () => {
    openTab('names');
    q('namesQuestions').querySelector('.nq-answer')?.focus();
  });
  q('namesQuestions').addEventListener('change', showFoot);
  q('rowFind').addEventListener('input', () => {
    if (q('rowsBox').hidden) openTab('all');
    showRows();
  });
  q('toggleTech').addEventListener('click', () => {
    UXControls.dialog.open(q('techWrap'), { returnFocus: () => q('toggleTech') });
  });

  invalidatePreview(false);
})();
