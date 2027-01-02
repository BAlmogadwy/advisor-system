/* page-db-admin.js: DB Admin, a list of what can be done with the data and, in its place, the one
   that was opened (db_admin.html).

   Nothing is deleted without a preview of it and a word to type (dlg.confirm), and the server asks
   for a fresh backup. Another choice takes a preview back. */
const IS_AR = document.documentElement.lang === 'ar';
const COMMA = IS_AR ? '، ' : ', ';
const T = {
  loading:          IS_AR ? 'جارٍ التحميل...' : 'Loading...',
  running:          IS_AR ? 'جارٍ التنفيذ...' : 'Running...',
  runPreviewFirst:  IS_AR ? 'يرجى إجراء معاينة أولًا.' : 'Please preview first.',
  requestFailed:    IS_AR ? 'فشل الطلب' : 'Request failed',
  noPreview:        IS_AR ? 'لا توجد معاينة بعد' : 'No preview yet',
  previewReady:     IS_AR ? 'المعاينة جاهزة.' : 'The preview is ready.',
  forever:          IS_AR ? 'لا يمكن التراجع عن هذا.' : 'This cannot be undone.',
  freshBackup:      IS_AR ? 'لا يُحذف شيء دون نسخة احتياطية حديثة.' : 'Nothing is deleted without a fresh backup.',
  allPrograms:      IS_AR ? 'كل البرامج' : 'All programs',
  bothSides:        IS_AR ? 'طلاب وطالبات' : 'Male and female',
  program:          IS_AR ? 'البرنامج' : 'Program',
  side:             IS_AR ? 'الشطر' : 'Section',
  remove:           IS_AR ? 'حذف الصف' : 'Remove the row',
  elecNeedBoth:     IS_AR ? 'اختر البرنامج والصق الصفوف أولًا.' : 'Choose the program and paste the rows first.',
  elecNothingRead:  IS_AR ? 'لم يُقرأ أي سطر: يجب أن يفصل رمز الجدولة (Tab) بين الخانات.' : 'No line was read: a tab has to stand between the cells.',
  elecFailed:       IS_AR ? 'فشل الاستيراد' : 'Import failed',
  elecNone:         IS_AR ? 'لا توجد مقررات اختيارية' : 'No elective courses found',
  elecCode:         IS_AR ? 'الرمز' : 'Code',
  elecName:         IS_AR ? 'الاسم' : 'Name',
  elecPrereq:       IS_AR ? 'المتطلبات السابقة' : 'Prerequisites',
  elecCategory:     IS_AR ? 'التصنيف' : 'Category',
  elecCredits:      IS_AR ? 'الساعات' : 'Credits',
};

/* ── Words ── */
const figure = value => (Number(value) || 0).toLocaleString('en');
/* `3 sections`. In Arabic the word comes before its number, in one form: «الشعب: 3». */
const NOUNS = {
  section: ['section', 'sections', 'الشعب'],
  meeting: ['meeting', 'meetings', 'المواعيد'],
  link: ['timetable link', 'timetable links', 'روابط الجداول'],
  student: ['student', 'students', 'الطلاب'],
  course: ['course', 'courses', 'المقررات'],
  record: ['student record', 'student records', 'سجلات الطلاب'],
  prerequisite: ['prerequisite', 'prerequisites', 'المتطلبات السابقة'],
};
function counted(value, noun) {
  const [one, many, ar] = NOUNS[noun];
  if (IS_AR) return `${ar}: ${figure(value)}`;
  return `${figure(value)} ${Number(value) === 1 ? one : many}`;
}

/* The server speaks in English sentences. These are the known ones, in the page's own words; any
   other is shown as it came. */
const SAID = [
  [/^program is required$/, 'Choose a program first.', 'اختر برنامجًا أولًا.'],
  [/^csv_text is required$/, 'Paste the rows first.', 'الصق الصفوف أولًا.'],
  [/^file is required$/, 'Choose a file first.', 'اختر ملفًا أولًا.'],
  [/^(?:rows are required|No rows to import)$/, 'There is no row to import.', 'لا يوجد صف للاستيراد.'],
  [/^CSV must include headers: (.+)$/, 'The first line has to name these columns: $1', 'يجب أن يسمّي السطر الأول هذه الأعمدة: $1'],
  [/^CSV contains no valid rows$/, 'No line names a course.', 'لا يوجد سطر فيه مقرر.'],
  [/^requirements csv must include: (.+)$/, 'The requirements file has to name these columns: $1', 'يجب أن يسمّي ملف المتطلبات هذه الأعمدة: $1'],
  [/^prerequisites csv must include: (.+)$/, 'The prerequisites file has to name these columns: $1', 'يجب أن يسمّي ملف المتطلبات السابقة هذه الأعمدة: $1'],
  [/^(?:requirements|prerequisites)(?: csv not found|_csv_path: File not found): (.+)$/, 'This file is not on the server: $1', 'هذا الملف ليس على الخادم: $1'],
  [/^(?:requirements|prerequisites)_csv_path: Path must be inside .*$/, 'The file has to be in the data folder of the server.', 'يجب أن يكون الملف في مجلد data على الخادم.'],
  [/^Unsupported file extension .*Allowed: (.+)$/, 'The file has to be one of these: $1', 'يجب أن يكون الملف من هذه الأنواع: $1'],
  [/^File too large .*$/, 'The file is larger than 5 MB.', 'حجم الملف أكبر من 5 ميجابايت.'],
  [/^Empty file$/, 'The file is empty.', 'الملف فارغ.'],
  [/^The batch scraper is running\..*$/, 'The student scraper is running. Stop it first.', 'ماسح بيانات الطلاب يعمل الآن. أوقفه أولًا.'],
  [/^(?:Another section snapshot clear|Section data maintenance) is .*$/, 'The sections are being changed at this moment. Try again shortly.', 'تُعدَّل الشعب في هذه اللحظة. حاول بعد قليل.'],
  [/^The preview expired\..*$/, 'The preview is too old. Preview again.', 'انتهت صلاحية المعاينة. أعد المعاينة.'],
  [/^Section data changed after the preview\..*$/, 'The data has changed since the preview. Preview again.', 'تغيّرت البيانات منذ المعاينة. أعد المعاينة.'],
  [/^(\S+): prerequisite '(.+)' not found in plan$/, '$1 asks for $2, which is not in the plan.', 'يتطلب $1 المقرر $2 وهو ليس في الخطة.'],
  [/^No level markers .*$/, 'No level was found in the file.', 'لا يوجد أي مستوى في الملف.'],
  [/^Non-numeric credits '(.*)' for (\S+)$/, '$2 has hours that are not a number: $1', 'ساعات $2 ليست رقمًا: $1'],
];
function inWords(sentence) {
  const known = SAID.find(([shape]) => shape.test(sentence));
  return known ? sentence.replace(known[0], known[IS_AR ? 2 : 1]) : sentence;
}
const refusal = data => inWords(String(data?.error || data?.message || T.requestFailed));

/* What a write can be undone with: the file made for it, or the server's copy of the night. */
function backupSaid(data) {
  const { backup_file: file, backup_made: made } = data.backup || data;
  if (file) return IS_AR ? safeHtml`النسخة الاحتياطية: <bdi dir="ltr">${file}</bdi>` : safeHtml`Backup: <bdi dir="ltr">${file}</bdi>`;
  const when = made?.[IS_AR ? 'ar' : 'en'];
  return when ? (IS_AR ? `آخر نسخة احتياطية: ${when}` : `Last backup: ${when}`) : '';
}
/* What was done, and the backup it can be undone with. */
function doneSaid(said, data) {
  const backup = backupSaid(data);
  return backup ? safeHtml`${said} ${backup}.` : said;
}

/* ── What a part of the page says and shows ── */
/* One line under the bar: what was done, or why nothing was. `quiet` is for a screen reader alone,
   where the page shows it. */
function say(id, words = '', tone = 'info') {
  const line = q(id);
  line.innerHTML = safeHtml`${words}`;
  line.classList.toggle('has-error', tone === 'critical');
  line.classList.toggle('has-success', tone === 'done');
  const note = line.closest('.page-note');
  note.dataset.tone = tone;
  note.classList.toggle('visually-hidden', tone === 'quiet' || !line.textContent);
}
/* Before a preview, and where it found nothing. */
function sayNone(id, words) {
  q(id).hidden = !words;
  if (words) q(id).querySelector('.empty-title').textContent = words;
}
const factsHtml = facts => safeHtml`${facts.map(([name, value]) => safeHtml`<div><dt>${name}</dt><dd>${value}</dd></div>`)}`;
/* The question before a deletion: that there is no way back, then what goes. */
const deletionBody = (facts, more = '', first = '') => String(safeHtml`<p class="dba-forever">${first}<strong>${T.forever}</strong> ${T.freshBackup}</p><dl class="facts at-end">${factsHtml(facts)}</dl>${more}`);

async function callJson(url, options = {}, btn = null) {
  const words = btn && (btn.querySelector('span') || btn);
  const before = words && words.textContent;
  const method = (options.method || 'GET').toUpperCase();
  if (btn) { btn.disabled = true; words.textContent = method === 'GET' ? T.loading : T.running; }
  if (['POST', 'PUT', 'PATCH', 'DELETE'].includes(method)) {
    options.headers = Object.assign({ 'X-CSRFToken': getCsrfToken() }, options.headers || {});
  }
  try {
    const r = await fetch(url, options);
    const ct = r.headers.get('content-type') || '';
    if (ct.includes('application/json') || ct.includes('text/json')) return await r.json();
    const body = await r.text();
    const looksLikeHtml = ct.includes('text/html') || /^\s*</.test(body);
    const snippet = looksLikeHtml ? '' : body.replace(/\s+/g, ' ').trim().slice(0, 300);
    return { error: `HTTP ${r.status} ${r.statusText}${snippet ? ': ' + snippet : ''}` };
  } catch (err) {
    return { error: `${T.requestFailed}: ${err && err.message ? err.message : err}` };
  } finally {
    if (btn) { btn.disabled = false; words.textContent = before; }
  }
}
const postJson = (url, body, btn) => callJson(url, {
  method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
}, btn);
/* What is on file has changed: the list is read again when the reader comes back to it. */
let listIsOld = false;
/* An answer without an error, of a request that writes. */
function wrote(data) {
  if (data.error || data.ok === false) return false;
  listIsOld = true;
  return true;
}

function enableDeleteBtn(btn, words) {
  btn.disabled = false;
  btn.removeAttribute('aria-disabled');
  btn.textContent = words;
}
function disableDeleteBtn(btn) {
  btn.disabled = true;
  btn.setAttribute('aria-disabled', 'true');
}

/* Enter in a field of a bar presses the bar's own button, which only reads. */
document.querySelectorAll('[data-enter]').forEach(bar => bar.addEventListener('keydown', event => {
  if (event.key !== 'Enter' || !event.target.matches('input:not([type="checkbox"], [type="file"])')) return;
  event.preventDefault();
  q(bar.dataset.enter).click();
}));

/* ── What an import kept, dropped or changed beside its rows, course by course ── */
const PATTERNS = IS_AR
  ? { standard: 'قياسي (2 × 75 دقيقة)', '2x100': '2 × 100 دقيقة' }
  : { standard: 'Standard (2 × 75 min)', '2x100': '2 × 100 min' };
const DROPPED = IS_AR ? {
  row_gone: 'خرج المقرر من الخطة',
  credits_changed: 'تغيّرت ساعاته',
  identity_changed: 'صار الرمز لمقرر آخر',
  not_eligible: 'لم يعد المقرر يقبلها',
} : {
  row_gone: 'the course left the plan',
  credits_changed: 'its hours changed',
  identity_changed: 'the code names another course now',
  not_eligible: 'the course can no longer take them',
};
const SIDES = IS_AR ? { M: 'طلاب (M)', F: 'طالبات (F)' } : { M: 'Male (M)', F: 'Female (F)' };
const courseOf = key => { const [code, ...name] = String(key || '').split('::'); return { code, name: courseDisplayName(name.join('::')) }; };
function showMore(id, groups) {
  const shown = groups.filter(group => group.rows.length);
  q(id).hidden = !shown.length;
  q(id).innerHTML = safeHtml`${shown.map(({ title, rows }) => safeHtml`
    <h2 class="side-h">${title} <span class="n">${rows.length}</span></h2>
    <ul class="rows" role="list">${rows.map(({ code, name, said }) => safeHtml`<li><div class="row-in"><bdi class="row-code" dir="ltr">${code}</bdi>${name ? safeHtml`<bdi>${name}</bdi>` : ''}<span>${said}</span></div></li>`)}</ul>`)}`;
}
/* `{kept, dropped}` of one program, or the same under the name of each. */
function importedMore(data) {
  const votes = data.meeting_patterns || {};
  const all = votes.kept || votes.dropped ? [votes] : Object.values(votes);
  const several = all.length > 1;
  const row = (one, said) => ({ ...courseOf(one.course_key || one.course_code), said: several ? `${one.program}${COMMA}${said}` : said });
  const limit = value => value ?? (IS_AR ? 'بلا حد' : 'none');
  return [
    {
      title: IS_AR ? 'لقاءات أسبوعية سقطت، تُحدد من جديد في تخطيط الشعب' : 'Weekly meetings that were dropped, to set again in Section Planning',
      rows: all.flatMap(one => one.dropped || []).map(one => {
        const now = one.new_course_key ? ` (${courseOf(one.new_course_key).name})` : '';
        return row(one, `${PATTERNS[one.old] || one.old}: ${DROPPED[one.reason] || one.reason}${now}`);
      }),
    },
    {
      title: IS_AR ? 'لقاءات أسبوعية بقيت' : 'Weekly meetings that stay',
      rows: all.flatMap(one => one.kept || []).map(one => row(one, PATTERNS[one.meeting_pattern] || one.meeting_pattern)),
    },
    {
      title: IS_AR ? 'حدود شعب تغيّرت' : 'Section limits that changed',
      rows: (data.limits || []).map(one => ({ code: one.course_code, name: SIDES[one.side] || one.side, said: IS_AR ? `من ${limit(one.old)} إلى ${limit(one.new)}` : `${limit(one.old)} to ${limit(one.new)}` })),
    },
  ];
}

/* ── Section: Clear current sections ── */
const ssClearBtn = q('ssClear');
let ssPreviewState = null;

const setSnapshotStatus = (kind, message) => {
  say('ssStatus', message, { error: 'critical', success: 'done' }[kind] || kind);
  ['error', 'success', 'info'].forEach(name => q('ssStatus').classList.toggle(`is-${name}`, name === kind));
};
function showSnapshotPreview(on) {
  document.querySelectorAll('#panel-section-snapshot > [data-preview]').forEach(part => { part.hidden = !on; });
  if (!on) q('ssSharedNote').hidden = true;
  sayNone('ssNone', on ? '' : T.noPreview);
}
function invalidateSnapshotPreview({ announce = false } = {}) {
  const hadPreview = Boolean(ssPreviewState);
  ssPreviewState = null;
  disableDeleteBtn(ssClearBtn);
  showSnapshotPreview(false);
  if (announce && hadPreview) {
    setSnapshotStatus('info', IS_AR ? 'تغيّر اختيار. أعد المعاينة.' : 'A choice has changed. Preview again.');
  } else if (announce) say('ssStatus');
}
function snapshotFilters() {
  const program = q('ssProgram').value.trim().toUpperCase();
  return { term: q('ssTerm').value, program, gender: q('ssGender').value, all_programs: !program };
}
const sideSaid = id => q(id).value ? q(id).selectedOptions[0].textContent.trim() : T.bothSides;

function snapshotRowHtml(row) {
  const { code, name } = courseOf(row.course_key);
  const programs = row.programs || [];
  const stays = row.action === 'retain';
  return safeHtml`<tr role="row"${stays ? ' data-stays' : ''}>
    <th role="rowheader" scope="row" class="s-course"><bdi dir="ltr">${code || '—'}</bdi>${name || row.course_name ? safeHtml`<small><bdi>${name || courseDisplayName(row.course_name)}</bdi></small>` : ''}</th>
    <td role="cell" data-label="${IS_AR ? 'الشعبة' : 'Section'}"><bdi dir="ltr">${row.section || '—'}</bdi></td>
    <td role="cell" data-label="${IS_AR ? 'البرامج' : 'Programs'}">${programs.length ? safeHtml`<bdi dir="ltr">${programs.join(', ')}</bdi>` : (IS_AR ? 'بلا برنامج' : 'None')}</td>
    <td role="cell" class="num" data-label="${IS_AR ? 'المواعيد' : 'Meetings'}">${figure(row.meetings_count)}</td>
    <td role="cell" class="s-from" data-label="${IS_AR ? 'المصدر' : 'Source'}"><bdi dir="ltr">${row.source_tag || '—'}</bdi></td>
    <td role="cell" class="s-goes">${stays ? (IS_AR ? 'تبقى' : 'Keep') : (IS_AR ? 'تُحذف' : 'Delete')}</td>
  </tr>`;
}

/* What stays, and what is in the way: the server's counts, said in the page's words. */
function snapshotNotes(payload) {
  const notes = [];
  const shared = Number(payload.shared_sections_count) || 0;
  const retained = Number(payload.retained_sections_count) || 0;
  const held = Number(payload.protected_sections_count) || 0;
  if (retained > 0) {
    notes.push(IS_AR
      ? `شعب تبقى لأن برنامجًا آخر أو جدولًا محفوظًا يستخدمها: ${figure(retained)}.`
      : `${counted(retained, 'section')} ${retained === 1 ? 'stays' : 'stay'}: another program or a saved timetable uses ${retained === 1 ? 'it' : 'them'}.`);
  } else if (shared > 0) {
    notes.push(IS_AR
      ? `شعب مشتركة بين برامج في هذا الاختيار: ${figure(shared)}.`
      : `${counted(shared, 'section')} here ${shared === 1 ? 'is' : 'are'} shared by several programs.`);
  }
  if (held > 0) {
    notes.push(IS_AR
      ? `منها شعب يستخدمها جدول محفوظ: ${figure(held)}.`
      : `A saved timetable uses ${figure(held)} of them.`);
  }
  for (const warning of (payload.warnings || []).filter(Boolean)) {
    if (warning.code === 'shared_sections_retained' || warning.code === 'planner_sections_retained') continue;
    const count = Number(warning.count) || 0;
    if (warning.code !== 'unassigned_sections') notes.push(String(warning.message || warning));
    else if (warning.included) {
      notes.push(IS_AR
        ? `من بينها شعب بلا برنامج: ${figure(count)}.`
        : `${counted(count, 'section')} without a program ${count === 1 ? 'is' : 'are'} among them.`);
    } else {
      notes.push(IS_AR
        ? `شعب بلا برنامج تبقى لأنها لا تخص هذا البرنامج: ${figure(count)}.`
        : `${counted(count, 'section')} without a program ${count === 1 ? 'stays' : 'stay'}, as ${count === 1 ? 'it belongs' : 'they belong'} to no program.`);
    }
  }
  return notes;
}

function renderSnapshotPreview(payload, filters) {
  const number = key => Number(payload[key]) || 0;
  const matched = number('sections_count');
  const counts = {
    sections: payload.physical_sections_count == null ? matched : number('physical_sections_count'),
    meetings: number('meetings_count'),
    links: number('student_links_count'),
    students: number('students_count'),
    memberships: number('memberships_count'),
  };
  const token = String(payload.preview_token || '');
  if (!matched || !token) {
    setSnapshotStatus('quiet', '');
    if (matched) setSnapshotStatus('error', IS_AR ? 'لم يسمح الخادم بالمسح. أعد المعاينة.' : 'The server did not allow the clearing. Preview again.');
    else sayNone('ssNone', IS_AR ? 'لا توجد شعب مطابقة' : 'No section matches');
    return;
  }
  ssPreviewState = {
    token, counts, filters,
    phrase: String(payload.confirmation_phrase || `CLEAR ${matched}`),
    term: q('ssTerm').selectedOptions[0].textContent.trim(),
    program: filters.program || T.allPrograms,
    side: sideSaid('ssGender'),
  };
  for (const [id, key] of [['ssSectionsCount', 'sections'], ['ssMeetingsCount', 'meetings'], ['ssLinksCount', 'links'], ['ssStudentsCount', 'students']]) {
    q(id).textContent = figure(counts[key]);
  }
  showSnapshotPreview(true);
  const rows = payload.samples || [];
  q('ssSampleBody').innerHTML = safeHtml`${rows.map(snapshotRowHtml)}`;
  q('ssSampleCaption').textContent = IS_AR
    ? `الشعب المعروضة: ${figure(rows.length)} من ${figure(matched)}`
    : `${figure(rows.length)} of ${counted(matched, 'section')} shown`;
  const minutes = Math.ceil(number('preview_expires_in_seconds') / 60);
  q('ssPreviewReady').textContent = minutes ? (IS_AR ? `${COMMA}صلاحية المعاينة بالدقائق: ${minutes}` : `${COMMA}valid for ${minutes} min`) : '';
  const notes = snapshotNotes(payload);
  q('ssSharedNote').hidden = !notes.length;
  q('ssSharedNote').querySelector('.page-note-words').innerHTML = safeHtml`${notes.map(note => safeHtml`<p>${note}</p>`)}`;
  enableDeleteBtn(ssClearBtn, IS_AR ? `مسح الشعب: ${figure(counts.sections)}` : `Clear ${counted(counts.sections, 'section')}`);
  setSnapshotStatus('quiet', `${T.previewReady} ${counted(counts.sections, 'section')}`);
}

q('ssPreview').addEventListener('click', async () => {
  invalidateSnapshotPreview();
  setSnapshotStatus('info', '');
  const filters = snapshotFilters();
  if (!filters.term) {
    setSnapshotStatus('error', IS_AR ? 'اختر الفصل أولًا.' : 'Choose the term first.');
    return;
  }
  const data = await postJson('/ops/db/section-snapshot/preview/', filters, q('ssPreview'));
  /* Another choice was made while the server counted. */
  if (JSON.stringify(filters) !== JSON.stringify(snapshotFilters())) return;
  if (data.error || data.ok === false || data.scraper_running) setSnapshotStatus('error', refusal(data));
  else renderSnapshotPreview(data, filters);
});
['ssTerm', 'ssProgram', 'ssGender'].forEach(id => {
  q(id).addEventListener('change', () => invalidateSnapshotPreview({ announce: true }));
});

ssClearBtn.addEventListener('click', async () => {
  const state = ssPreviewState;
  if (!state) {
    invalidateSnapshotPreview();
    setSnapshotStatus('info', T.runPreviewFirst);
    return;
  }
  const { counts } = state;
  const ok = await dlg.confirm({
    title: IS_AR ? `مسح شعب ${state.term}؟` : `Clear the sections of ${state.term}?`,
    body: deletionBody([
      [T.program, state.program],
      [T.side, state.side],
      [IS_AR ? 'الشعب' : 'Sections', figure(counts.sections)],
      [IS_AR ? 'المواعيد' : 'Meetings', figure(counts.meetings)],
      [IS_AR ? 'روابط جداول الطلاب' : 'Timetable links of students', figure(counts.links)],
      [IS_AR ? 'ارتباطات البرامج' : 'Links to programs', figure(counts.memberships)],
    ]),
    typed: state.phrase,
    confirmText: ssClearBtn.textContent,
    kind: 'danger',
  });
  if (!ok || ssPreviewState !== state) return;

  const data = await postJson('/ops/db/section-snapshot/clear/', { preview_token: state.token, confirm: state.phrase }, ssClearBtn);
  invalidateSnapshotPreview();
  if (!wrote(data)) {
    setSnapshotStatus('error', refusal(data));
    return;
  }
  const deleted = data.deleted || {};
  const gone = [[deleted.sections ?? counts.sections, 'section'], [deleted.meetings ?? counts.meetings, 'meeting'], [deleted.student_links ?? counts.links, 'link']]
    .map(([value, noun]) => counted(value, noun)).join(COMMA);
  setSnapshotStatus('success', doneSaid(IS_AR ? `تم المسح. ${gone}.` : `Cleared: ${gone}.`, data));
});

/* ── Section: Delete students ── */
/* What the preview counted, and for which choice: the only thing the red button deletes. */
let studentsPreviewed = null;
const studentChoice = () => ({ program: q('sProgram').value.trim(), section: q('sSection').value });

function forgetStudents() {
  studentsPreviewed = null;
  disableDeleteBtn(q('sDelete'));
  q('sResult').hidden = true;
  sayNone('sNone', T.noPreview);
  say('sOut');
}
['input', 'change'].forEach(type => ['sProgram', 'sSection'].forEach(id => q(id).addEventListener(type, forgetStudents)));

q('sPreview').onclick = async () => {
  forgetStudents();
  const choice = studentChoice();
  const data = await callJson(`/ops/db/preview-delete-students/?${new URLSearchParams(choice)}`, {}, q('sPreview'));
  /* Another choice was made while the server counted. */
  if (JSON.stringify(choice) !== JSON.stringify(studentChoice())) return;
  if (data.error) { say('sOut', refusal(data), 'critical'); return; }
  const count = Number(data.students_count) || 0;
  if (!count) { sayNone('sNone', IS_AR ? 'لا يوجد طالب مطابق' : 'No student matches'); return; }
  studentsPreviewed = { ...choice, count, side: sideSaid('sSection'), facts: [
    [IS_AR ? 'سجلات المقررات' : 'Course records', figure(data.student_courses_count)],
    [IS_AR ? 'روابط الجداول' : 'Timetable links', figure(data.student_term_sections_count)],
  ] };
  q('sFacts').innerHTML = factsHtml([
    [IS_AR ? 'الطلاب' : 'Students', figure(count)],
    ...studentsPreviewed.facts,
    [IS_AR ? 'الشعب المسجلون فيها' : 'Sections they are registered in', figure(data.affected_term_sections_count)],
  ]);
  enableDeleteBtn(q('sDelete'), IS_AR ? `حذف الطلاب: ${figure(count)}` : `Delete ${counted(count, 'student')}`);
  q('sDelete').hidden = false;
  q('sResult').hidden = false;
  sayNone('sNone', '');
  say('sOut', `${T.previewReady} ${counted(count, 'student')}`, 'quiet');
};

q('sDelete').onclick = async () => {
  const wanted = studentsPreviewed;
  if (!wanted) return;
  const everyone = !wanted.program && !wanted.section;
  const ok = await dlg.confirm({
    title: IS_AR ? `حذف الطلاب، وعددهم ${figure(wanted.count)}؟` : `Delete ${counted(wanted.count, 'student')}?`,
    body: deletionBody(
      [[T.program, wanted.program || T.allPrograms], [T.side, wanted.side], ...wanted.facts], '',
      everyone ? safeHtml`<strong>${IS_AR ? 'هؤلاء جميع طلاب النظام.' : 'These are all the students of the system.'}</strong> ` : '',
    ),
    typed: 'DELETE',
    confirmText: q('sDelete').textContent,
    kind: 'danger',
  });
  if (!ok || studentsPreviewed !== wanted) return;
  const data = await postJson('/ops/db/delete-students/', { program: wanted.program, section: wanted.section, confirm: 'DELETE' }, q('sDelete'));
  forgetStudents();
  if (!wrote(data)) { say('sOut', refusal(data), 'critical'); return; }
  const gone = [
    [IS_AR ? 'الطلاب' : 'Students', data.deleted_students],
    [IS_AR ? 'سجلات المقررات' : 'Course records', data.deleted_student_courses],
    [IS_AR ? 'روابط الجداول' : 'Timetable links', data.deleted_student_term_sections],
    [IS_AR ? 'طلبات مقررات في جداول محفوظة' : 'Course requests in saved timetables', data.deleted_scenario_course_requests],
    [IS_AR ? 'أماكن في جداول محفوظة' : 'Places in saved timetables', data.deleted_scenario_student_maps],
    [IS_AR ? 'روابط على لوحات الجداول' : 'Links on timetable boards', data.deleted_board_student_links],
    [IS_AR ? 'مقررات قالوا إنهم يحتاجونها' : 'Courses they said they need', data.deleted_course_needs],
  ];
  q('sFacts').innerHTML = factsHtml(gone.filter(([, value], place) => place < 3 || value).map(([name, value]) => [name, figure(value)]));
  q('sDelete').hidden = true;
  q('sResult').hidden = false;
  sayNone('sNone', '');
  say('sOut', doneSaid(IS_AR ? 'تم الحذف.' : 'Deleted.', data), 'done');
};

/* ── Section: Delete catalog ── */
/* The program whose catalog the preview counted. Its `held`: how many of its courses have weekly
   meetings set in Section Planning (the server says so only when there are any). */
let catalogPreviewed = null;

function forgetCatalog() {
  catalogPreviewed = null;
  disableDeleteBtn(q('pDelete'));
  q('pResult').hidden = true;
  q('pMore').hidden = true;
  sayNone('pNone', T.noPreview);
  say('pOut');
}
q('pProgram').addEventListener('input', forgetCatalog);

q('pPreview').onclick = async () => {
  forgetCatalog();
  const program = q('pProgram').value.trim();
  const data = await callJson(`/ops/db/preview-delete-program-catalog/?program=${encodeURIComponent(program)}`, {}, q('pPreview'));
  if (program !== q('pProgram').value.trim()) return;
  if (data.error) { say('pOut', refusal(data), 'critical'); return; }
  const courses = Number(data.requirements_count) || 0;
  const prerequisites = Number(data.prerequisites_count) || 0;
  if (!courses && !prerequisites) { sayNone('pNone', IS_AR ? 'لا توجد خطة بهذا الرمز' : 'No plan has this code'); return; }
  catalogPreviewed = { program, held: Number(data.meeting_patterns_count) || 0, facts: [
    [IS_AR ? 'مقررات الخطة' : 'Courses of the plan', figure(courses)],
    [IS_AR ? 'المتطلبات السابقة' : 'Prerequisites', figure(prerequisites)],
  ] };
  q('pFacts').innerHTML = factsHtml(catalogPreviewed.facts);
  enableDeleteBtn(q('pDelete'), IS_AR ? `حذف كتالوج ${program}` : `Delete the catalog of ${program}`);
  q('pDelete').hidden = false;
  q('pResult').hidden = false;
  sayNone('pNone', '');
  say('pOut', T.previewReady, 'quiet');
};

/* The weekly meetings a delete or an import may lose, said before it runs. */
function heldPatternsNote(count, { replace = false, deleting = false } = {}) {
  if (!(count > 0)) return '';
  if (deleting) {
    return IS_AR
      ? safeHtml`<p>لدى <strong>${count}</strong> من مقرراته لقاءات أسبوعية محددة في تخطيط الشعب، وتُحذف معه؛ وتُدرج النتيجة كل واحد منها لإعادة تحديده.</p>`
      : safeHtml`<p><strong>${count}</strong> of its courses have weekly meetings set in Section Planning. They are deleted with it; the result lists each one so it can be set again.</p>`;
  }
  return IS_AR
    ? safeHtml`<p>لدى <strong>${count}</strong> من مقرراته لقاءات أسبوعية محددة في تخطيط الشعب. يحتفظ المقرر بها فقط إذا بقي اسمه وساعاته المعتمدة الثلاث${replace ? ' وبقي في هذا الملف' : ''}؛ وتُدرج النتيجة كل ما يُسقطه الاستيراد.</p>`
    : safeHtml`<p><strong>${count}</strong> of its courses have weekly meetings set in Section Planning. A course keeps them only if it keeps its name and 3 credit hours${replace ? ' and is still in this file' : ''}; the result lists every one the import drops.</p>`;
}

q('pDelete').onclick = async () => {
  const wanted = catalogPreviewed;
  if (!wanted) return;
  const named = wanted.program.toUpperCase();
  const ok = await dlg.confirm({
    title: IS_AR ? `حذف كتالوج ${named}؟` : `Delete the catalog of ${named}?`,
    body: deletionBody(wanted.facts, heldPatternsNote(wanted.held, { deleting: true })),
    typed: `DELETE ${named}`,
    confirmText: q('pDelete').textContent,
    kind: 'danger',
  });
  if (!ok || catalogPreviewed !== wanted) return;
  const data = await postJson('/ops/db/delete-program-catalog/', { program: wanted.program, confirm: 'DELETE' }, q('pDelete'));
  forgetCatalog();
  if (!wrote(data)) { say('pOut', refusal(data), 'critical'); return; }
  q('pFacts').innerHTML = factsHtml(wanted.facts);
  q('pDelete').hidden = true;
  q('pResult').hidden = false;
  sayNone('pNone', '');
  say('pOut', doneSaid(IS_AR ? `تم حذف كتالوج ${named}.` : `The catalog of ${named} is deleted.`, data), 'done');
  showMore('pMore', [{
    title: IS_AR ? 'لقاءات أسبوعية كانت محددة، تُحدد من جديد في تخطيط الشعب' : 'Weekly meetings that were set, to set again in Section Planning',
    rows: (data.deleted_meeting_patterns || []).map(one => ({ ...courseOf(one.course_key || one.course_code), said: PATTERNS[one.meeting_pattern] || one.meeting_pattern })),
  }]);
};

/* ── Section: Import program plan ── */
q('iImport').onclick = async () => {
  say('iOut');
  showMore('iMore', []);
  const data = await postJson('/ops/db/import-program-plan/', {
    program: q('iProgram').value, csv_text: q('iCsv').value, replace_existing: q('iReplace').checked,
  }, q('iImport'));
  if (!wrote(data)) { say('iOut', refusal(data), 'critical'); return; }
  const many = counted(data.rows_upserted, 'course');
  let said = IS_AR ? `كُتبت خطة ${data.program}. ${many}.` : `Written into the plan of ${data.program}: ${many}.`;
  if (data.replace_existing) said += IS_AR ? ' استُبدلت الخطة السابقة.' : ' The plan that was there is replaced.';
  say('iOut', doneSaid(said, data), 'done');
  showMore('iMore', importedMore(data));
};

/* ── Section: Oracle plan import ── */
let oraclePreviewReady = false;
/* The programme the last preview read, as the server stores it (trimmed): the
   count below and the existing rows on screen are that programme's. */
let oraclePreviewProgram = '';
/* The programme's courses with weekly meetings set, from the last preview. */
let oracleHeldPatterns = 0;

/* An import may run only for the programme the preview read, so its
   confirmation never shows another programme's weekly meetings. Another
   programme needs a new preview, as the catalogue delete does. */
function oraclePreviewIsFor(program) {
  return oraclePreviewReady && String(program || '').trim() === oraclePreviewProgram;
}

const ORACLE_TYPES = [
  ['Mandatory', 'إجباري'], ['Free Elective', 'اختياري حر'], ['Program Elective', 'اختياري البرنامج'],
  ['University Elective', 'اختياري الجامعة'], ['Elective', 'اختياري'],
];
const oracleBody = q('oTableBody');
const ORACLE = IS_AR
  ? { level: 'المستوى', code: 'الرمز', name: 'اسم المقرر', credits: 'الساعات', type: 'النوع', online: 'عن بُعد', prereqs: 'المتطلبات السابقة' }
  : { level: 'Level', code: 'Code', name: 'Course name', credits: 'Credits', type: 'Type', online: 'Online', prereqs: 'Prerequisites' };

function oracleRowHtml(row) {
  const field = (key, name, value) => safeHtml`<td data-label="${ORACLE[key]}"><input class="form-control form-control-sm ${name}"${key === 'name' || key === 'prereqs' ? ' dir=auto' : ''} autocomplete="off" aria-label="${ORACLE[key]}" value="${value}"></td>`;
  return safeHtml`<tr>
    <td class="o-no"></td>
    ${field('level', 'o-level', row.level_number || '')}
    ${field('code', 'o-code', row.code || '')}
    ${field('name', 'o-name', row.en_name || '')}
    ${field('credits', 'o-credits', row.credits || '')}
    <td class="o-type-cell" data-label="${ORACLE.type}"><select class="form-select form-select-sm" aria-label="${ORACLE.type}">${ORACLE_TYPES.map(([value, ar]) => safeHtml`<option value="${value}"${value === (row.type || 'Mandatory') ? ' selected' : ''}>${IS_AR ? ar : value}</option>`)}</select></td>
    <td data-label="${ORACLE.online}"><label class="dba-online"><input class="o-online" type="checkbox" aria-label="${ORACLE.online}"${parseInt(row.is_online || 0, 10) ? ' checked' : ''}></label></td>
    ${field('prereqs', 'o-prereqs', row.prereqs_str || '')}
    <td class="o-end"><button type="button" class="btn-circle o-del-row" aria-label="${T.remove}">${uiIcon('close', 16)}</button></td>
  </tr>`;
}
/* The rows are numbered, and the button says how many it writes. */
function countOracleRows() {
  [...oracleBody.rows].forEach((row, place) => { row.cells[0].textContent = place + 1; });
  q('oImport').textContent = IS_AR ? `استيراد المقررات: ${figure(oracleBody.rows.length)}` : `Import ${counted(oracleBody.rows.length, 'course')}`;
}

function collectOracleRows() {
  return [...oracleBody.rows].map(row => {
    const value = name => row.querySelector(name).value;
    return {
      level_number: value('.o-level'),
      code:         value('.o-code'),
      en_name:      value('.o-name'),
      credits:      value('.o-credits'),
      type:         value('.o-type-cell select') || 'Mandatory',
      is_online:    row.querySelector('.o-online').checked ? 1 : 0,
      prereqs_str:  value('.o-prereqs'),
    };
  });
}

function showOraclePreview(on) {
  ['oSummary', 'oTableWrap', 'oFoot'].forEach(id => { q(id).hidden = !on; });
  if (!on) q('oWarnings').hidden = true;
  sayNone('oNone', on ? '' : T.noPreview);
}
function forgetOracle() {
  oraclePreviewReady = false;
  oracleHeldPatterns = 0;
  oracleBody.replaceChildren();
  q('oImport').disabled = true;
  showOraclePreview(false);
  showMore('oMore', []);
  say('oOut');
}

function renderOracleSummary(data) {
  const s = data.summary || {};
  const db = data.existing_db || {};
  const figures = [
    [IS_AR ? 'المقررات' : 'Courses', figure(s.total_courses)],
    [IS_AR ? 'الساعات' : 'Credits', figure(s.total_credits)],
    [IS_AR ? 'المستويات' : 'Levels', figure(s.total_levels)],
    [IS_AR ? 'مقررات الخطة الموجودة' : 'Courses on file', figure(db.requirements)],
    [IS_AR ? 'متطلباتها السابقة' : 'Prerequisites on file', figure(db.prerequisites)],
  ];
  const major = (data.metadata || {}).major_ar;
  q('oSummary').innerHTML = safeHtml`${factsHtml(figures)}${major ? safeHtml`<div class="dba-major"><dt>${IS_AR ? 'التخصص في الملف' : 'Major in the file'}</dt><dd><bdi>${major}</bdi></dd></div>` : ''}`;
  const warnings = data.warnings || [];
  q('oWarnings').hidden = !warnings.length;
  q('oWarnings').querySelector('.page-note-words').innerHTML = safeHtml`${warnings.map(one => safeHtml`<p>${inWords(String(one))}</p>`)}`;
}

q('oFile').addEventListener('change', () => {
  const [file] = q('oFile').files;
  q('oFileName').textContent = file ? file.name : q('oFileName').dataset.none;
  forgetOracle();
});

q('oPreview').onclick = async () => {
  const [file] = q('oFile').files;
  if (!file) { notify.warning(IS_AR ? 'اختر ملفًا أولًا.' : 'Choose a file first.'); return; }
  forgetOracle();
  const program = q('oProgram').value;
  const fd = new FormData();
  fd.append('file', file);
  fd.append('program', program);
  fd.append('encoding', q('oEncoding').value);
  const data = await callJson('/ops/db/preview-oracle-plan/', { method: 'POST', body: fd }, q('oPreview'));
  if (data.error || !Array.isArray(data.preview_rows)) { say('oOut', refusal(data), 'critical'); return; }
  oracleHeldPatterns = Number(data.existing_db?.meeting_patterns) || 0;
  renderOracleSummary(data);
  oracleBody.innerHTML = safeHtml`${data.preview_rows.map(oracleRowHtml)}`;
  countOracleRows();
  showOraclePreview(true);
  oraclePreviewReady = true;
  oraclePreviewProgram = program.trim();
  q('oImport').disabled = !oraclePreviewIsFor(q('oProgram').value);
  say('oOut', `${T.previewReady} ${counted(data.preview_rows.length, 'course')}`, 'quiet');
};

/* A change of programme after a preview disables the import until the
   programme is back to the one previewed, or a new preview reads it. */
q('oProgram').addEventListener('input', () => {
  const mine = oraclePreviewIsFor(q('oProgram').value);
  q('oImport').disabled = !mine;
  if (!oraclePreviewReady) return;
  if (mine) say('oOut');
  else say('oOut', IS_AR ? `المعاينة لبرنامج ${oraclePreviewProgram}. أعد المعاينة لبرنامج آخر.` : `The preview is of ${oraclePreviewProgram}. Preview again for another program.`);
});

oracleBody.addEventListener('click', event => {
  const button = event.target.closest('.o-del-row');
  if (!button) return;
  const row = button.closest('tr');
  const next = row.nextElementSibling || row.previousElementSibling;
  row.remove();
  countOracleRows();
  if (next) next.querySelector('.o-del-row').focus();
});

q('oAddRow').onclick = () => {
  const made = document.createElement('tbody');
  made.innerHTML = safeHtml`${oracleRowHtml({})}`;
  const [row] = made.rows;
  oracleBody.append(row);
  countOracleRows();
  row.querySelector('.o-level').focus();
};

q('oImport').onclick = async () => {
  if (!oraclePreviewIsFor(q('oProgram').value)) { notify.warning(T.runPreviewFirst); return; }
  const rows = collectOracleRows();
  if (rows.length === 0) { notify.warning(IS_AR ? 'لا يوجد صف للاستيراد.' : 'There is no row to import.'); return; }
  const program = q('oProgram').value;
  const replace = q('oReplace').checked;
  const many = counted(rows.length, 'course');
  const ok = await dlg.confirm({
    title: IS_AR ? `استيراد خطة ${program.trim()}؟` : `Import the plan of ${program.trim()}?`,
    body: String(safeHtml`<p>${IS_AR ? `${many}.` : `${many} will be written into the plan.`}${replace ? (IS_AR ? ' وتُستبدل الخطة الموجودة.' : ' The plan on file is replaced.') : ''}</p>${heldPatternsNote(oracleHeldPatterns, { replace })}`),
    confirmText: q('oImport').textContent,
    kind: 'info',
  });
  if (!ok) return;
  showMore('oMore', []);
  const data = await postJson('/ops/db/import-oracle-plan/', { program, rows, replace_existing: replace }, q('oImport'));
  if (!wrote(data)) { say('oOut', refusal(data), 'critical'); return; }
  const written = [counted(data.requirements_upserted, 'course'), counted(data.prerequisites_inserted, 'prerequisite')].join(COMMA);
  say('oOut', doneSaid(IS_AR ? `كُتبت خطة ${data.program}. ${written}.` : `Written into the plan of ${data.program}: ${written}.`, data), 'done');
  showMore('oMore', importedMore(data));
};

/* ── Section: Legacy import ── */
q('lImport').onclick = async () => {
  const ok = await dlg.confirm({
    title: IS_AR ? 'تشغيل الاستيراد القديم؟' : 'Run the legacy import?',
    body: IS_AR
      ? '<p>تُستبدل صفوف الخطط الموجودة في الملف، <strong>وقد تُضاف صفوف متطلبات سابقة مكررة</strong>.</p>'
      : '<p>The rows of the plans that are in the file are replaced, and this <strong>may add duplicate prerequisite rows</strong>.</p>',
    confirmText: IS_AR ? 'تشغيل الاستيراد' : 'Run import',
    kind: 'warning',
  });
  if (!ok) return;
  say('lOut');
  showMore('lMore', []);
  const data = await postJson('/ops/db/import-legacy-exact/', { requirements_csv_path: q('lReqPath').value, prerequisites_csv_path: q('lPrePath').value }, q('lImport'));
  if (!wrote(data)) { say('lOut', refusal(data), 'critical'); return; }
  const read = [counted(data.requirements_loaded, 'course'), counted(data.prerequisites_loaded, 'prerequisite')].join(COMMA);
  say('lOut', doneSaid(IS_AR ? `تمت قراءة الملفين. ${read}.` : `The two files are read: ${read}.`, data), 'done');
  showMore('lMore', importedMore(data));
};

/* ── Section: System defaults ── */
let savedTerms = null;

/* What a change of the terms does, said before it is made. Each is "1448/2". */
function termChangeLines(from, to) {
  const lines = [];
  const here = term => {
    const row = Array.from(q('dHere').tBodies[0].rows).find(one => one.dataset.term === term);
    return row ? row.dataset : { timed: '0', students: '0', electivesM: '0', electivesF: '0' };
  };
  const onFile = one => IS_AR
    ? `الموجود له: شعب لها مواعيد: ${figure(one.timed)}، طلاب مسجلون: ${figure(one.students)}، مقررات اختيارية معتمدة للطلاب: ${one.electivesM}، وللطالبات: ${one.electivesF}.`
    : `On file for it: sections with class times: ${figure(one.timed)}, students registered: ${figure(one.students)}, electives approved for men: ${one.electivesM}, for women: ${one.electivesF}.`;
  if (from.planning !== to.planning) {
    const there = here(to.planning);
    lines.push((IS_AR
      ? `يتغير فصل التخطيط من ${from.planning} إلى ${to.planning}. `
      : `The planning term changes from ${from.planning} to ${to.planning}. `) + onFile(there));
    if (there.timed === '0') {
      lines.push(IS_AR
        ? `لا توجد شعبة لها موعد في ${to.planning} بعد: لن يجد الطلاب والموظفون شعبًا يختارونها.`
        : `No section of ${to.planning} has a class time yet: students and staff will find none to choose.`);
    }
  }
  if (from.running !== to.running) {
    const there = here(to.running);
    lines.push((IS_AR
      ? `يتغير الفصل الجاري من ${from.running} إلى ${to.running}. `
      : `The running term changes from ${from.running} to ${to.running}. `) + onFile(there));
    if (there.students === '0') {
      lines.push(IS_AR
        ? `لا يوجد طالب مسجل في ${to.running} بعد: ستكون جداول الطلاب فارغة.`
        : `No student is registered in ${to.running} yet: student timetables will be empty.`);
    }
    lines.push(IS_AR
      ? `ما يدرسه كل طالب يبقى لفصل ${from.running} حتى تصل بيانات جميع الطلاب الجديدة.`
      : `What each student is studying stays that of ${from.running} until the new data of all students arrives.`);
  }
  return lines;
}

const termsSaid = terms => IS_AR
  ? `الفصل الجاري: ${terms.running}، فصل التخطيط: ${terms.planning}.`
  : `Running term: ${terms.running}, planning term: ${terms.planning}.`;

async function loadDefaults() {
  const data = await callJson('/ops/settings/defaults/');
  if (data.error) { say('dOut', refusal(data), 'critical'); return false; }
  q('dYear').value = data.academic_year || '';
  q('dTerm').value = String(data.term || 1);
  q('dCurYear').value = data.currentYear || '';
  q('dCurTerm').value = String(data.currentTerm || 1);
  savedTerms = { planning: `${data.academic_year}/${data.term}`, running: `${data.currentYear}/${data.currentTerm}` };
  say('dOut', termsSaid(savedTerms), 'quiet');
  return true;
}

q('dSave').onclick = async () => {
  const yr = parseInt(q('dYear').value, 10);
  const tm = parseInt(q('dTerm').value, 10);
  const cYr = parseInt(q('dCurYear').value, 10);
  const cTm = parseInt(q('dCurTerm').value, 10);
  if (!cYr || cYr < 1400 || cYr > 1600) {
    say('dOut', IS_AR ? 'سنة الفصل الجاري يجب أن تكون بين 1400 و 1600.' : 'The year of the running term must be between 1400 and 1600.', 'critical');
    return;
  }
  if (!yr || yr < 1400 || yr > 1600) {
    say('dOut', IS_AR ? 'سنة فصل التخطيط يجب أن تكون بين 1400 و 1600.' : 'The year of the planning term must be between 1400 and 1600.', 'critical');
    return;
  }
  if (yr < cYr || (yr === cYr && tm < cTm)) {
    say('dOut', IS_AR ? 'لا يمكن أن يسبق فصل التخطيط الفصل الجاري.' : 'The planning term cannot be before the running term.', 'critical');
    return;
  }
  const wanted = { planning: `${yr}/${tm}`, running: `${cYr}/${cTm}` };
  const lines = termChangeLines(savedTerms || { planning: '-', running: '-' }, wanted);
  if (!lines.length) {
    say('dOut', IS_AR ? 'هذه هي الفصول المحفوظة: لا تغيير.' : 'These are the saved terms: nothing changes.');
    return;
  }
  const ok = await dlg.confirm({
    title: IS_AR ? 'تغيير الفصل؟' : 'Change the term?',
    body: lines.map(line => `<p>${esc(line)}</p>`).join(''),
    confirmText: IS_AR ? 'تغيير الفصل' : 'Change the term',
    kind: 'warning',
    initialFocus: 'cancel',
  });
  if (!ok) return;
  const data = await postJson('/ops/settings/defaults/', { academic_year: yr, term: tm, currentYear: cYr, currentTerm: cTm }, q('dSave'));
  if (!wrote(data)) { say('dOut', refusal(data), 'critical'); return; }
  savedTerms = wanted;
  say('dOut', `${IS_AR ? 'تم الحفظ.' : 'Saved.'} ${termsSaid(wanted)}`, 'done');
};

/* ── Section: Backup and integrity ── */
function backupMade(data) {
  if (data.message) return data.message;
  const megabytes = figure(Math.max(1, Math.round(data.size_bytes / 1024 ** 2)));
  return IS_AR
    ? safeHtml`تم إنشاء النسخة: <bdi dir="ltr">${data.backup_file}</bdi>، ${megabytes} ميجابايت.`
    : safeHtml`Backup made: <bdi dir="ltr">${data.backup_file}</bdi>, ${megabytes} MB.`;
}
q('bSnapshot').onclick = async () => {
  say('bOut');
  const data = await callJson('/ops/db/backup-snapshot/', { method: 'POST' }, q('bSnapshot'));
  if (wrote(data)) say('bOut', backupMade(data), 'done');
  else say('bOut', refusal(data), 'critical');
};

/* What the report looks at: what it is called here, and what to do where it finds something. */
const CHECKS = IS_AR ? {
  orphan_student_courses: ['سجلات مقررات بلا طالب', 'احذفها، أو أعد الطلاب الناقصين.'],
  duplicate_prerequisite_triplets: ['متطلبات سابقة مكتوبة مرتين', 'أبقِ واحدًا من كل منها.'],
  invalid_credit_rows: ['مقررات في الخطط بلا ساعات معتمدة', 'صحّح الساعات في الخطة.'],
  invalid_programme_term_rows: ['مقررات في الخطط خارج الفصول 1 إلى 10', 'صحّح الفصل في الخطة.'],
  orphan_prerequisites: ['متطلبات سابقة ليست في الخطة', 'لا يستطيع أي طالب استيفاءها. ضع مكانها المقرر الموجود في الخطة، أو احذفها.'],
  meeting_patterns_not_eligible: ['لقاءات أسبوعية لم يعد المقرر يقبلها', 'امسحها في تخطيط الشعب، إعدادات متقدمة: اللقاءات الأسبوعية.'],
} : {
  orphan_student_courses: ['Course records without a student', 'Delete them, or bring the missing students back.'],
  duplicate_prerequisite_triplets: ['Prerequisites written twice', 'Keep one of each.'],
  invalid_credit_rows: ['Plan courses without credit hours', 'Correct the hours in the plan.'],
  invalid_programme_term_rows: ['Plan courses outside terms 1 to 10', 'Correct the term in the plan.'],
  orphan_prerequisites: ['Prerequisites that are not in the plan', 'No student can meet them. Name the course that the plan has instead, or remove them.'],
  meeting_patterns_not_eligible: ['Weekly meetings that a course can no longer take', 'Clear them in Section Planning, Advanced: Weekly meetings.'],
};
/* The database itself. On the server the backup of the night is the check: it read every row. */
function databaseSaid(said) {
  if (said === 'ok') return [IS_AR ? 'سليمة' : 'Sound', false];
  const read = said.match(/^every row was read and restored by the backup of (.+)$/);
  if (read) return [IS_AR ? 'سليمة: قرأت آخر نسخة احتياطية كل صف واستعادته' : `Sound: the backup of ${read[1]} read and restored every row`, false];
  if (said.startsWith('not checked')) return [IS_AR ? 'لم تُفحص: لا توجد نسخة احتياطية مُتحقق منها بعد' : 'Not checked: there is no proven backup yet', true];
  return [said, true];
}
function checkRowHtml([name, todo, found, details = []]) {
  const bad = typeof found === 'number' && found > 0;
  const [said, wrong] = typeof found === 'number' ? [figure(found), bad] : databaseSaid(String(found));
  return safeHtml`<tr${wrong ? ' data-bad' : ''}>
    <td>${name}${bad && todo ? safeHtml`<small>${todo}</small>` : ''}${details.length ? safeHtml`<details><summary>${IS_AR ? 'عرضها' : 'Show them'}</summary><ul>${details.map(one => safeHtml`<li><bdi dir="ltr">${one}</bdi></li>`)}</ul></details>` : ''}</td>
    <td class="b-found">${said}</td>
  </tr>`;
}
q('bIntegrity').onclick = async () => {
  say('bOut');
  const data = await callJson('/ops/db/integrity-report/', {}, q('bIntegrity'));
  if (data.error || data.ok === false) { say('bOut', refusal(data), 'critical'); return; }
  const { ok, integrity_check: database, advice = {}, ...found } = data;
  const rows = [[IS_AR ? 'قاعدة البيانات' : 'The database', '', database ?? '']];
  for (const [key, value] of Object.entries(found)) {
    if (Array.isArray(value)) continue;
    const [name, todo] = CHECKS[key] || [key, advice[key]];
    rows.push([name, todo, value, found[`${key}_details`] || found[`${key.replace(/s$/, '')}_details`]]);
  }
  q('bBody').innerHTML = safeHtml`${rows.map(checkRowHtml)}`;
  q('bChecks').hidden = false;
  sayNone('bNone', '');
  say('bOut', IS_AR ? 'التقرير جاهز.' : 'The report is ready.', 'quiet');
};

/* ── Section: Courses of other colleges ── */
let extData = [];

const extTicked = () => [...q('extBody').querySelectorAll('.ext-chk:checked')].map(box => Number(box.dataset.id));
function extCountTicked() {
  const many = extTicked().length;
  q('extCheckAll').checked = many > 0 && many === extData.length;
  q('extCheckAll').indeterminate = many > 0 && many < extData.length;
  q('extPicked').textContent = IS_AR ? `المحدد: ${figure(many)}` : `${figure(many)} selected`;
  q('extDeleteSel').textContent = IS_AR ? `حذف المقررات: ${figure(many)}` : `Delete ${counted(many, 'course')}`;
}

/* The department is the letters of the code, unless someone wrote another one. */
const saysMore = one => one.department && !String(one.course_code).toUpperCase().startsWith(one.department.toUpperCase());
function extRender() {
  q('extBody').innerHTML = safeHtml`${extData.map(one => safeHtml`<tr role="row">
    <td role="cell" class="pick"><label><input type="checkbox" class="ext-chk" name="pick" data-id="${one.course_id}" aria-label="${one.course_code}" autocomplete="off"></label></td>
    <th role="rowheader" scope="row" class="x-code"><bdi dir="ltr">${one.course_code || '—'}</bdi>${saysMore(one) ? safeHtml`<small><bdi>${one.department}</bdi></small>` : ''}</th>
    <td role="cell" class="x-name"><bdi>${courseDisplayName(one.description) || '—'}</bdi></td>
    <td role="cell" class="num x-credits" data-label="${IS_AR ? 'الساعات' : 'Credits'}">${figure(one.credit_hours)}</td>
    <td role="cell" class="num x-now" data-label="${IS_AR ? 'يدرسونه الآن' : 'Taking it now'}">${figure(one.student_count)}</td>
  </tr>`)}`;
  q('extTableWrap').hidden = !extData.length;
  q('extDeleteAll').hidden = !extData.length;
  sayNone('extNone', extData.length ? '' : (IS_AR ? 'لا توجد مقررات' : 'No courses'));
  q('extCount').textContent = extData.length ? counted(extData.length, 'course') : '';
  extCountTicked();
}

q('extBody').addEventListener('change', extCountTicked);
q('extCheckAll').addEventListener('change', () => {
  const on = q('extCheckAll').checked;
  q('extBody').querySelectorAll('.ext-chk').forEach(box => { box.checked = on; });
  extCountTicked();
});

async function loadExternal() {
  say('extOut');
  const data = await callJson('/ops/db/external-courses/', {}, q('extLoad'));
  if (!Array.isArray(data.items)) { say('extOut', refusal(data), 'critical'); return false; }
  extData = data.items;
  extRender();
  return true;
}
q('extLoad').onclick = loadExternal;

/* `ids`: the ticked ones; without them, all. */
async function extDelete(ids, btn) {
  const these = ids ? extData.filter(one => ids.includes(one.course_id)) : extData;
  const many = counted(these.length, 'course');
  const ok = await dlg.confirm({
    title: ids
      ? (IS_AR ? `حذف المقررات المحددة، وعددها ${figure(these.length)}؟` : `Delete ${many}?`)
      : (IS_AR ? 'حذف كل مقررات الكليات الأخرى؟' : 'Delete all courses of other colleges?'),
    body: deletionBody([
      [IS_AR ? 'المقررات' : 'Courses', figure(these.length)],
      [IS_AR ? 'طلاب يدرسونها الآن' : 'Students taking them now', figure(these.reduce((sum, one) => sum + (Number(one.student_count) || 0), 0))],
    ], safeHtml`<p>${IS_AR ? 'وتُحذف معها كل سجلات الطلاب فيها.' : 'Every student’s record of these courses goes too.'}</p>`),
    typed: 'DELETE',
    confirmText: IS_AR ? `حذف المقررات: ${figure(these.length)}` : `Delete ${many}`,
    kind: 'danger',
  });
  if (!ok) return;
  const data = await postJson('/ops/db/delete-external-courses/', ids ? { confirm: 'DELETE', course_ids: ids } : { confirm: 'DELETE' }, btn);
  if (!wrote(data)) { say('extOut', refusal(data), 'critical'); return; }
  extData = ids ? extData.filter(one => !ids.includes(one.course_id)) : [];
  extRender();
  const gone = [
    [data.courses_deleted, 'course'], [data.student_courses_deleted, 'record'],
    [data.term_sections_deleted, 'section'], [data.student_term_sections_deleted, 'link'],
  ].filter(([value], place) => !place || value).map(([value, noun]) => counted(value, noun)).join(COMMA);
  say('extOut', doneSaid(IS_AR ? `تم الحذف. ${gone}.` : `Deleted: ${gone}.`, data), 'done');
}
q('extDeleteAll').onclick = () => extDelete(null, q('extDeleteAll'));
q('extDeleteSel').onclick = () => {
  const ids = extTicked();
  if (ids.length) extDelete(ids, q('extDeleteSel'));
};

/* ── Section: Program capacities ──
 * The seat limits of ONE programme, saved through Section Planning's write
 * path (section_limits), never written on input or blur. Each course has two,
 * for the men (M) and for the women (F), each in a field of its own.
 * An edit is a draft, marked "Modified"; an emptied saved limit is a removal.
 * Save sends only the edited limits, for the programme the rows were LOADED
 * for: typing another programme in the box blocks Save until that programme is
 * loaded. The server previews the exact limits (course · name · section ·
 * old → new), the user confirms them, and the commit carries the preview's
 * token.
 * While a save runs (review, commit, reload) the fields are read-only, so
 * nothing typed can be lost to the reload; a reload keeps only the real drafts,
 * so a limit someone else saved meanwhile is never turned into an edit that
 * would undo it. */
const CAP_MIN = 1, CAP_MAX = 500;
const CAP_LIMITS_URL = '/ops/db/programme-capacities/limits/';
const CAP_SIDES = ['M', 'F'];
let capRows = [];
let capProgram = '';   // the programme whose rows are on screen
let capBusy = false;   // a review, commit or reload in flight: one at a time

/* Counts in words: the noun agrees with its number through the CLDR plural
 * rules (English one/other; Arabic zero/one/two/few/many/other), as Section
 * Planning's counts do: مقرر واحد, مقرران, 3 مقررات, 11 مقرراً, 100 مقرر.
 * A form is the words after the number, in the case its sentence needs; the
 * Arabic words for one and two say the number themselves. */
const CAP_PLURAL = new Intl.PluralRules(IS_AR ? 'ar' : 'en');
function capCount(n, forms) {
  const words = forms[CAP_PLURAL.select(n)] || forms.other;
  return IS_AR && (n === 1 || n === 2) ? words : `${n} ${words}`;
}
const CAP_NOUNS = IS_AR ? {
  unsaved:    { one: 'تعديل واحد غير محفوظ', two: 'تعديلان غير محفوظين', few: 'تعديلات غير محفوظة', many: 'تعديلاً غير محفوظ', other: 'تعديل غير محفوظ' },
  unsavedObj: { one: 'تعديل واحد غير محفوظ', two: 'تعديلين غير محفوظين', few: 'تعديلات غير محفوظة', many: 'تعديلاً غير محفوظ', other: 'تعديل غير محفوظ' },
  toFix:      { one: 'قيمة واحدة تحتاج تصحيحاً قبل الحفظ', two: 'قيمتان تحتاجان تصحيحاً قبل الحفظ', few: 'قيم تحتاج تصحيحاً قبل الحفظ', many: 'قيمةً تحتاج تصحيحاً قبل الحفظ', other: 'قيمة تحتاج تصحيحاً قبل الحفظ' },
  change:     { one: 'تغيير واحد', two: 'تغييرين', few: 'تغييرات', many: 'تغييراً', other: 'تغيير' },
  limit:      { one: 'حد واحد', two: 'حدّان', few: 'حدود', many: 'حداً', other: 'حد' },
  course:     { one: 'مقرر واحد', two: 'مقرران', few: 'مقررات', many: 'مقرراً', other: 'مقرر' },
  courseObj:  { one: 'مقرر واحد', two: 'مقررين', few: 'مقررات', many: 'مقرراً', other: 'مقرر' },
  unchanged:  { one: 'صف واحد مطابق أصلاً ولن يتغيّر.', two: 'صفان مطابقان أصلاً ولن يتغيّرا.', few: 'صفوف مطابقة أصلاً ولن تتغيّر.', many: 'صفاً مطابقاً أصلاً ولن تتغيّر.', other: 'صف مطابق أصلاً ولن تتغيّر.' },
} : {
  unsaved:    { one: 'unsaved change', other: 'unsaved changes' },
  toFix:      { one: 'value to fix before saving', other: 'values to fix before saving' },
  change:     { one: 'change', other: 'changes' },
  limit:      { one: 'seat limit', other: 'seat limits' },
  course:     { one: 'course', other: 'courses' },
  unchanged:  { one: 'row already matches and will not change.', other: 'rows already match and will not change.' },
};
if (!IS_AR) {
  CAP_NOUNS.unsavedObj = CAP_NOUNS.unsaved;
  CAP_NOUNS.courseObj = CAP_NOUNS.course;
}

const TC = {
  side:         { M: IS_AR ? 'طلاب (M)' : 'Male (M)', F: IS_AR ? 'طالبات (F)' : 'Female (F)' },
  modified:     saved => IS_AR ? `معدَّل، المحفوظ: ${saved}` : `Modified, saved: ${saved}`,
  removing:     saved => IS_AR ? `يُزال الحد، المحفوظ: ${saved}` : `Limit removed, saved: ${saved}`,
  invalid:      IS_AR ? `رقم صحيح من ${CAP_MIN} إلى ${CAP_MAX}` : `Whole number ${CAP_MIN}–${CAP_MAX}`,
  limitAria:    (code, name, side) => `${IS_AR ? 'حد الشعبة لـ' : 'Seat limit for'} ${[code, name].filter(Boolean).join(' ')}${IS_AR ? '،' : ','} ${TC.side[side]}`,
  saveBtn:      n => IS_AR ? (n ? `حفظ التغييرات (${n})` : 'حفظ التغييرات') : (n ? `Save changes (${n})` : 'Save changes'),
  drafts:       n => capCount(n, CAP_NOUNS.unsaved),
  toFix:        n => capCount(n, CAP_NOUNS.toFix),
  noDrafts:     IS_AR ? 'لا توجد تعديلات غير محفوظة' : 'No unsaved changes',
  fixInvalid:   IS_AR ? 'صحّح القيم غير الصالحة قبل الحفظ.' : 'Fix the invalid values before saving.',
  otherProgram: (loaded, typed) => IS_AR
    ? `الصفوف المعروضة لبرنامج ${loaded}، والمكتوب في الحقل ${typed || '—'}. حمّل ذلك البرنامج أو أعد كتابة ${loaded} لتتمكن من الحفظ.`
    : `The rows on screen are for ${loaded}, but the box says ${typed || '—'}. Load that program, or type ${loaded} again, to save.`,
  needProgram:  IS_AR ? 'رمز البرنامج مطلوب.' : 'Program code is required.',
  nothing:      IS_AR ? 'لا شيء يتغيّر: الحدود المحفوظة مطابقة.' : 'Nothing to change: the saved limits already match.',
  saveTitle:    (n, p) => IS_AR ? `حفظ ${n} من حدود الشعب لبرنامج ${p}؟` : `Save ${capCount(n, CAP_NOUNS.limit)} for ${p}?`,
  saveIntro:    p => IS_AR ? `تتغيّر هذه الحدود فقط، لبرنامج ${p} وحده، ويُسجَّل كل تغيير في سجل التدقيق.` : `Only these limits change, for ${p} only. Each change is recorded in the audit log.`,
  unchanged:    n => capCount(n, CAP_NOUNS.unchanged),
  thCourse:     IS_AR ? 'المقرر' : 'Course',
  thSide:       IS_AR ? 'الشطر' : 'Section',
  thOld:        IS_AR ? 'المحفوظ الآن' : 'Saved now',
  thNew:        IS_AR ? 'الجديد' : 'New',
  none:         IS_AR ? '— (الافتراضي)' : '— (default)',
  removed:      IS_AR ? 'يُزال (الافتراضي)' : 'removed (default)',
  confirmSave:  n => IS_AR ? `حفظ ${capCount(n, CAP_NOUNS.change)}` : `Save ${capCount(n, CAP_NOUNS.change)}`,
  keepEditing:  IS_AR ? 'متابعة التعديل' : 'Keep editing',
  checking:     IS_AR ? 'جارٍ التحقق…' : 'Checking…',
  saving:       IS_AR ? 'جارٍ الحفظ...' : 'Saving...',
  saved:        (n, p) => IS_AR
    ? `حُفظ ${capCount(n, CAP_NOUNS.limit)} لبرنامج ${p} وسُجّل كل تغيير في سجل التدقيق.`
    : `Saved ${capCount(n, CAP_NOUNS.limit)} for ${p}; each change is in the audit log.`,
  discardTitle: n => IS_AR ? `تجاهل ${capCount(n, CAP_NOUNS.unsavedObj)}؟` : `Discard ${capCount(n, CAP_NOUNS.unsavedObj)}?`,
  discardBody:  (loaded, next) => IS_AR ? `تحميل ${next} يستبدل صفوف ${loaded} وتعديلاتها غير المحفوظة.` : `Loading ${next} replaces ${loaded}'s rows and their unsaved changes.`,
  discard:      IS_AR ? 'تجاهل وتحميل' : 'Discard and load',
  loaded:       (n, p) => IS_AR ? `تم تحميل ${capCount(n, CAP_NOUNS.courseObj)} للبرنامج "${p}".` : `Loaded ${capCount(n, CAP_NOUNS.courseObj)} for program "${p}".`,
  noRows:       p => IS_AR ? `لا توجد مقررات للبرنامج "${p}".` : `No courses found for program "${p}".`,
  count:        (n, p) => `${capCount(n, CAP_NOUNS.course)} · ${p}`,
  listFailed:   IS_AR ? 'تعذّر تحميل القائمة. حاول مرة أخرى.' : 'The list could not be loaded. Try again.',
  refreshFailed: IS_AR
    ? 'تعذّر تحديث القائمة المعروضة وقد لا تكون محدَّثة: اضغط "تحميل" لتحديثها.'
    : 'The list on screen could not be refreshed and may be out of date: press Load to refresh it.',
  leave:        IS_AR ? 'لديك حدود غير محفوظة.' : 'You have unsaved seat limits.',
};

/* Server refusals carry a stable code; the words are the page's. */
const CAP_ERRORS = {
  invalid_json:             () => IS_AR ? 'تعذّر قراءة الطلب.' : 'The request could not be read.',
  programs_required:        () => IS_AR ? 'حمّل برنامجاً واحداً أولاً: الحدود تُحفظ لكل برنامج.' : 'Load one program first: limits are saved per program.',
  unknown_program:          d => IS_AR ? `برنامج غير معروف: ${d.program || ''}` : `Unknown program: ${d.program || ''}`,
  changes_required:         () => TC.nothing,
  too_many_changes:         d => IS_AR ? `احفظ ${d.max || ''} مقرراً كحد أقصى في المرة الواحدة.` : `Save at most ${d.max || ''} courses at a time.`,
  invalid_course:           () => IS_AR ? 'تغيير بلا رمز مقرر.' : 'A change is missing its course code.',
  duplicate_course:         d => IS_AR ? `${d.course_code || ''} مكرر في الحفظ نفسه.` : `${d.course_code || ''} appears twice in one save.`,
  invalid_limit:            d => IS_AR ? `حد ${d.course_code || ''} يجب أن يكون رقماً صحيحاً من ${CAP_MIN} إلى ${CAP_MAX}.` : `The limit for ${d.course_code || ''} must be a whole number from ${CAP_MIN} to ${CAP_MAX}.`,
  invalid_scope:            d => IS_AR ? `${d.course_code || ''} يُحفظ للبرنامج المحمَّل فقط.` : `${d.course_code || ''} can only be saved for the program that was loaded.`,
  course_not_in_programmes: d => IS_AR ? `${d.course_code || ''} لا يُدرَّس في ${capProgram}.` : `${d.course_code || ''} is not taught by ${capProgram}.`,
  preview_stale:            () => IS_AR ? 'تغيّرت الحدود المحفوظة منذ المراجعة. اضغط حفظ التغييرات مرة أخرى لمراجعة القائمة الجديدة.' : 'The saved limits changed since you reviewed them. Press Save changes again to review the new list.',
  limit_changed:            () => IS_AR ? 'تغيّر حد أثناء الحفظ فلم يُحفظ شيء. اضغط حفظ التغييرات مرة أخرى.' : 'A limit changed while saving, so nothing was saved. Press Save changes again.',
  audit_unavailable:        () => IS_AR ? 'تعذّر تسجيل التغيير في سجل التدقيق، لذلك لم يُحفظ شيء. حاول مرة أخرى.' : "Couldn't record the change in the audit log, so nothing was saved. Try again.",
};
/* The saved limits moved under the panel: reload them, keeping the drafts. */
const CAP_STALE_CODES = new Set(['preview_stale', 'limit_changed']);
function capError(data, status) {
  const make = data && CAP_ERRORS[data.code];
  if (make) return make(data);
  if (status === 429) return IS_AR ? 'طلبات كثيرة. انتظر قليلاً ثم حاول.' : 'Too many requests. Wait a moment and try again.';
  if (status === 401 || status === 403) return IS_AR ? 'لا تملك صلاحية حفظ الحدود.' : 'You are not allowed to save limits.';
  return T.requestFailed;
}

/* A programme code as the server reads it: case and spaces aside. */
function capProgramOf(value) {
  return String(value || '').replace(/\s+/g, '').toUpperCase();
}

/* Latin digits whatever the keyboard: Arabic-Indic and Persian 30 are 30. */
function capLatinDigits(text) {
  return String(text).replace(/[٠-٩]/g, d => String(d.charCodeAt(0) - 0x0660))
                     .replace(/[۰-۹]/g, d => String(d.charCodeAt(0) - 0x06F0));
}

/* The panel's outcome, in words: 'err', 'ok' or neutral ('quiet' where the page shows it). */
function capSay(text, kind = '') {
  say('capOut', text, { err: 'critical', ok: 'done', '': 'info' }[kind] || kind);
}

/* A field is one limit: of one course, for the men or for the women. */
function capFields() { return [...q('capBody').querySelectorAll('.cap-input')]; }
const capKey = ({ code, side }) => `${side} ${code}`;

/* What one field asks for. Still holding its saved text it is untouched, never
 * a draft. */
function capDraftOf(field) {
  const { code, side } = field.dataset;
  const raw = capLatinDigits(field.value.trim());
  const saved = field.dataset.saved === '' ? null : Number(field.dataset.saved);
  const base = { code, side, saved, value: null, draft: false, invalid: false };
  if (!raw) return { ...base, draft: saved !== null };   // an emptied saved limit: remove it
  const value = /^\d+$/.test(raw) ? Number(raw) : NaN;
  if (!Number.isInteger(value) || value < CAP_MIN || value > CAP_MAX) return { ...base, invalid: true };
  return { ...base, value, draft: value !== saved };
}
function capDrafts() { return capFields().map(capDraftOf).filter(d => d.draft); }
function capInvalid() { return capFields().map(capDraftOf).filter(d => d.invalid); }

/* The fields a reload puts back as typed: the real drafts and the values still
 * to fix. An untouched one is not among them: it takes the newly saved value. */
function capKeptDrafts() {
  const keep = new Map();
  capFields().forEach(field => {
    const d = capDraftOf(field);
    if (d.draft || d.invalid) keep.set(capKey(d), field.value);
  });
  return keep;
}

/* Why Save cannot run now ('' when it can, given drafts). */
function capBlockReason() {
  if (!capProgram) return TC.needProgram;
  const typed = capProgramOf(q('capProgram').value);
  if (typed !== capProgram) return TC.otherProgram(capProgram, typed);
  if (capInvalid().length) return TC.fixInvalid;
  return '';
}

function capRefresh(field) {
  const d = capDraftOf(field);
  const cell = field.closest('td');
  cell.classList.toggle('cap-draft', d.draft);
  cell.classList.toggle('cap-invalid', d.invalid);
  field.setAttribute('aria-invalid', d.invalid ? 'true' : 'false');
  const draft = d.value === null ? TC.removing : TC.modified;
  cell.querySelector('.cap-state').textContent = d.invalid ? TC.invalid : d.draft ? draft(d.saved ?? '—') : '';
}

/* Save is on only with edits it can send; when it is off, the status line
 * (its description) says why. It stays focusable (aria-disabled). While a
 * save runs, the fields are read-only. */
function capUpdate() {
  const drafts = capDrafts();
  const invalid = capInvalid();
  const reason = capRows.length ? capBlockReason() : '';
  const parts = [];
  if (drafts.length) parts.push(TC.drafts(drafts.length));
  if (invalid.length) parts.push(TC.toFix(invalid.length));
  if (reason && reason !== TC.fixInvalid) parts.push(reason);
  q('capStatus').textContent = capRows.length ? (parts.join(' · ') || TC.noDrafts) : '';
  capFields().forEach(field => { field.readOnly = capBusy; });
  const btn = q('capSave');
  btn.setAttribute('aria-disabled', capBusy || reason || !drafts.length ? 'true' : 'false');
  if (!capBusy) btn.textContent = TC.saveBtn(drafts.length);
}

function capRowHtml(row, i) {
  const name = courseDisplayName(row.course_name);
  return safeHtml`<tr data-code="${row.course_code}">
    <td class="mc-primary c-code"><bdi dir="ltr">${row.course_code}</bdi></td>
    <td class="c-name"><bdi>${name || '—'}</bdi></td>
    <td class="num c-hours" data-label="${IS_AR ? 'الساعات' : 'Credit hours'}">${row.credit_hours ?? '--'}</td>${CAP_SIDES.map(side => safeHtml`
    <td class="c-limit" data-label="${TC.side[side]}"><input class="form-control form-control-sm cap-input" type="text" inputmode="numeric" autocomplete="off"
      value="${row.limits[side]}" placeholder="--" data-code="${row.course_code}" data-side="${side}" data-saved="${row.limits[side]}"
      aria-describedby="capState${side}${i}" aria-label="${TC.limitAria(row.course_code, name, side)}"><span class="cap-state" id="capState${side}${i}"></span></td>`)}
  </tr>`;
}

/* `keep`: a field's course and side -> its raw text, put back after a reload. */
function capRender(keep = new Map()) {
  q('capBody').innerHTML = safeHtml`${capRows.map(capRowHtml)}`;
  capFields().forEach(field => {
    field.value = keep.get(capKey(field.dataset)) ?? field.value;
    field.addEventListener('input', () => { capRefresh(field); capUpdate(); });
    capRefresh(field);
  });
  q('capTableWrap').hidden = !capRows.length;
  q('capFoot').hidden = !capRows.length;
  sayNone('capNone', capRows.length ? '' : TC.noRows(capProgram));
  q('capCount').textContent = capRows.length ? TC.count(capRows.length, capProgram) : '';
  capUpdate();
}

/* Load a programme's rows; they become the programme Save writes to. A failed
 * load returns false and leaves the rows (and their programme) as they were;
 * the caller says so, in the page's words. */
async function capLoadRows(program, keep = new Map()) {
  const data = await callJson(`/ops/db/programme-capacities/?program=${encodeURIComponent(program)}`, {}, q('capLoad'));
  if (!data || data.error || !Array.isArray(data.rows)) return false;
  capRows = data.rows;
  capProgram = capProgramOf(data.program || program);
  capRender(keep);
  return true;
}

q('capProgram').addEventListener('input', capUpdate);

q('capLoad').onclick = async () => {
  if (capBusy) return;
  const program = capProgramOf(q('capProgram').value);
  if (!program) {
    capSay(TC.needProgram, 'err');
    return;
  }
  const pending = capDrafts().length + capInvalid().length;
  if (pending) {
    const ok = await dlg.confirm({
      title: TC.discardTitle(pending),
      body: `<p>${esc(TC.discardBody(capProgram, program))}</p>`,
      kind: 'warning',
      confirmText: TC.discard,
      cancelText: TC.keepEditing,
      initialFocus: 'cancel',
      waitForClose: true,
    });
    if (!ok) return;
  }
  if (!await capLoadRows(program)) capSay(TC.listFailed, 'err');
  else capSay(capRows.length ? TC.loaded(capRows.length, capProgram) : TC.noRows(capProgram), 'quiet');
};

async function postCapLimits(body) {
  const res = await fetch(CAP_LIMITS_URL, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCsrfToken() },
    body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  return { ok: res.ok && data.ok === true, status: res.status, data };
}

function capReviewHtml(changes) {
  const val = (v, isNew) => v == null ? (isNew ? TC.removed : TC.none) : String(v);
  const rows = changes.map(c => `<tr>
      <td><bdi class="cr-id">${esc(c.course_code)}</bdi>${c.course_name ? `<div class="sp-cell-sub"><bdi>${esc(courseDisplayName(c.course_name))}</bdi></div>` : ''}</td>
      <td>${esc(TC.side[c.side])}</td>
      <td class="text-center">${esc(val(c.old, false))}</td>
      <td class="text-center"><strong>${esc(val(c.new, true))}</strong></td>
    </tr>`).join('');
  return `<table class="sp-adv-table sp-limit-review">
      <thead><tr><th>${esc(TC.thCourse)}</th><th>${esc(TC.thSide)}</th><th>${esc(TC.thOld)}</th><th>${esc(TC.thNew)}</th></tr></thead>
      <tbody>${rows}</tbody></table>`;
}

/* A refused preview or commit. When the saved limits moved, the rows are
 * reloaded (drafts kept) and the refusal is said after; any other refusal is
 * said now and nothing is reloaded over the drafts. */
function capRefusal(res) {
  const text = capError(res.data, res.status);
  if (CAP_STALE_CODES.has(res.data.code)) return { text, kind: 'err' };
  capSay(text, 'err');
  return null;
}

/* Preview, confirm, commit. Returns what to say once the rows are reloaded
 * ({ text, kind, committed }: `committed` is what the commit wrote), or null
 * when nothing is reloaded (kept editing, or a refusal to fix). */
async function capReviewAndSave(program, changes, btn) {
  const preview = await postCapLimits({ programs: [program], changes, dry_run: true });
  if (!preview.ok) return capRefusal(preview);
  const planned = preview.data.changes || [];
  if (!planned.length) return { text: TC.nothing, kind: '' };
  const unchangedNote = preview.data.unchanged
    ? `<p class="fs-sm text-t3">${esc(TC.unchanged(preview.data.unchanged))}</p>` : '';
  const ok = await dlg.confirm({
    title: TC.saveTitle(planned.length, program),
    body: `<p>${esc(TC.saveIntro(program))}</p>${capReviewHtml(planned)}${unchangedNote}`,
    kind: 'warning',
    confirmText: TC.confirmSave(planned.length),
    cancelText: TC.keepEditing,
    /* A review: the keyboard starts on "Keep editing", never on the write. */
    initialFocus: 'cancel',
    waitForClose: true,
  });
  if (!ok) return null;
  btn.textContent = TC.saving;
  const commit = await postCapLimits({
    programs: [program], changes, dry_run: false, preview_token: preview.data.preview_token,
  });
  if (!commit.ok) return capRefusal(commit);
  listIsOld = true;
  return { text: TC.saved(commit.data.changed_count, program), kind: 'ok', committed: commit.data.changed || [] };
}

/* After a save or a stale refusal: the rows the commit wrote read as saved at
 * once, then the saved limits are reloaded, keeping only the real drafts. If
 * the reload fails, the message says the list may be out of date. */
async function capReload(program, { text, kind, committed = [] }) {
  if (committed.length) {
    const keep = capKeptDrafts();
    committed.forEach(c => {
      const row = capRows.find(r => r.course_code === c.course_code);
      if (row) row.limits[c.side] = c.new;
    });
    capRender(keep);
  }
  if (await capLoadRows(program, capKeptDrafts())) capSay(text, kind);
  else capSay(`${text} ${TC.refreshFailed}`, kind === 'ok' ? '' : kind);
}

/* Save: only the edited limits, for the programme the rows were loaded for. */
q('capSave').onclick = async () => {
  if (capBusy) return;
  const reason = capBlockReason();
  if (reason) { capSay(reason, 'err'); return; }
  const drafts = capDrafts();
  if (!drafts.length) { capSay(TC.nothing); return; }
  const program = capProgram;
  const changes = drafts.map(d => ({ course_code: d.code, side: d.side, max_capacity: d.value }));
  const btn = q('capSave');
  /* Not `disabled`: the focused button would drop the keyboard to the page. */
  capBusy = true;
  btn.setAttribute('aria-busy', 'true');
  btn.textContent = TC.checking;
  capUpdate();
  capSay('');   // an earlier message is not about this save
  try {
    const outcome = await capReviewAndSave(program, changes, btn);
    if (outcome) await capReload(program, outcome);
  } catch (e) {
    capSay(`${T.requestFailed}: ${e && e.message ? e.message : e}`, 'err');
  } finally {
    capBusy = false;
    btn.removeAttribute('aria-busy');
    capUpdate();
  }
};

window.addEventListener('beforeunload', e => {
  if (!capDrafts().length && !capInvalid().length) return;
  e.preventDefault();
  e.returnValue = TC.leave;
});

/* ── Section: Elective catalogue ── */
const elecImport = q('elecImportBtn');
const elecRefresh = q('elecRefreshBtn');

function elecSay(words, tone = 'done') {
  q('elecImportResult').dataset.tone = tone;
  q('elecImportResult').innerHTML = safeHtml`${words}`;
}
elecImport.onclick = async () => {
  const programme = q('elecProgramme').value.trim().toUpperCase();
  const content = q('elecContent').value.trim();
  if (!programme || !content) { elecSay(T.elecNeedBoth, 'critical'); return; }

  elecSay('');
  elecImport.disabled = true;
  try {
    const res = await fetch('/ops/electives/catalogue/import/', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken },
      body: JSON.stringify({ programme, content }),
    });
    const data = await res.json();
    if (!data.ok || !wrote(data)) elecSay(data.error || T.elecFailed, 'critical');
    else if (!data.total) elecSay(T.elecNothingRead, 'critical');
    else {
      elecSay(doneSaid(IS_AR ? `أُضيف: ${figure(data.created)}، حُدّث: ${figure(data.updated)}.` : `Added: ${figure(data.created)}, updated: ${figure(data.updated)}.`, data));
      elecRefresh.click();
    }
  } catch (e) {
    elecSay(e.message, 'critical');
  }
  elecImport.disabled = false;
};

const elecNone = words => safeHtml`<div class="empty-state"><p class="empty-title">${words}</p></div>`;
async function loadElectiveCatalogue() {
  const container = q('elecCatalogueTable');
  const programme = q('elecProgramme').value.trim().toUpperCase();
  const url = programme ? `/ops/electives/catalogue/?programme=${encodeURIComponent(programme)}` : '/ops/electives/catalogue/';
  try {
    const res = await fetch(url);
    const data = await res.json();
    if (!data.ok || !data.items.length) {
      container.innerHTML = elecNone(T.elecNone);
      return true;
    }
    // Imported text (names, prerequisites, categories): safeHtml shows any markup as text.
    const rows = data.items.map(c => safeHtml`<tr role="row">
      <td role="cell" class="e-code"><bdi dir="ltr">${c.course_code}</bdi></td>
      <td role="cell" class="e-name"><bdi>${c.course_name}</bdi></td>
      <td role="cell" data-label="${T.elecPrereq}"><bdi dir="ltr">${String(c.prerequisites_csv || '—').replace(/\s*,\s*/g, ', ')}</bdi></td>
      <td role="cell" data-label="${T.elecCategory}"><bdi>${c.category}</bdi></td>
      <td role="cell" class="num" data-label="${T.elecCredits}">${c.credit_hours}</td>
    </tr>`);
    container.innerHTML = safeHtml`<table class="table case-list dba-electives" role="table" aria-labelledby="dbaName"><thead role="rowgroup"><tr role="row"><th scope="col" role="columnheader" class="e-code">${T.elecCode}</th><th scope="col" role="columnheader">${T.elecName}</th><th scope="col" role="columnheader">${T.elecPrereq}</th><th scope="col" role="columnheader">${T.elecCategory}</th><th scope="col" role="columnheader" class="num">${T.elecCredits}</th></tr></thead><tbody role="rowgroup">${rows}</tbody></table>`;
    return true;
  } catch (e) {
    container.innerHTML = elecNone(e.message);
    return false;
  }
}
elecRefresh.onclick = loadElectiveCatalogue;

/* ── The list, and the one that was opened in its place ── */
const nameLine = q('dbaName');
const listAddress = q('dbaBack').getAttribute('href');
/* What is read from the server when its part is opened, until it was read once. */
const readOnOpening = { defaults: loadDefaults, externalcourses: loadExternal, electives: loadElectiveCatalogue };
/* A press with the keys that open a link elsewhere is the browser's. */
const isPlain = event => !(event.ctrlKey || event.metaKey || event.shiftKey || event.altKey);
function keyOfAddress() {
  const key = new URLSearchParams(window.location.search).get('open') || '';
  return document.getElementById(`panel-${key}`) ? key : '';
}
let shownKey = keyOfAddress();

async function readPart(key) {
  const read = readOnOpening[key];
  if (read && await read()) delete readOnOpening[key];
}

/* The list as the server has it now, after something was written. Without an answer the one on the
   screen stays. */
async function readListAgain() {
  listIsOld = false;
  const focused = document.activeElement?.closest('#dbaList') ? document.activeElement.id : '';
  try {
    const answer = await fetch(listAddress);
    const page = new DOMParser().parseFromString(await answer.text(), 'text/html');
    for (const id of ['dbaList', 'dHere', 'dLastDay', 'dbaPrograms']) {
      const [here, fresh] = [document.getElementById(id), page.getElementById(id)];
      if (here && fresh) here.replaceChildren(...fresh.childNodes);
    }
    if (focused) document.getElementById(focused)?.focus();
  } catch { /* the list on the screen stays */ }
}

/* `key`: what to show, or '' for the list. The heading takes the focus, and on the way back the row
   that was opened. */
function showPart(key) {
  const before = shownKey;
  shownKey = key;
  q('dbaList').hidden = Boolean(key);
  document.querySelectorAll('[data-dba-op]').forEach(part => { part.hidden = part.id !== `panel-${key}`; });
  document.querySelectorAll('.dba-about').forEach(one => { one.hidden = one.dataset.on !== key; });
  q('dbaBack').hidden = !key;
  if (q('bNow')) q('bNow').hidden = Boolean(key);
  nameLine.textContent = key ? q(`dbaRow-${key}`).textContent.trim() : nameLine.dataset.list;
  document.title = nameLine.textContent;
  if (key) document.querySelector('main').scrollTop = 0;
  (key || !before ? nameLine : q(`dbaGo-${before}`)).focus();
  if (key) readPart(key);
  else if (listIsOld) readListAgain();
}

q('dbaList').addEventListener('click', event => {
  const row = event.target.closest('tr[data-op]');
  if (!row || !isPlain(event)) return;
  const way = row.querySelector('a');
  if (!event.target.closest('a')) {
    /* All of the row is the way, unless its words were marked. */
    if (!String(window.getSelection())) way.click();
    return;
  }
  if (!way.dataset.panel) return;
  event.preventDefault();
  window.history.pushState({ fromList: true }, '', way.getAttribute('href'));
  showPart(way.dataset.panel);
});
q('dbaBack').addEventListener('click', event => {
  if (!isPlain(event)) return;
  event.preventDefault();
  if (window.history.state?.fromList) window.history.back();
  else {
    window.history.pushState(null, '', listAddress);
    showPart('');
  }
});
window.addEventListener('popstate', () => { if (keyOfAddress() !== shownKey) showPart(keyOfAddress()); });

q('bNow')?.addEventListener('click', async () => {
  const data = await callJson('/ops/db/backup-snapshot/', { method: 'POST' }, q('bNow'));
  if (!wrote(data)) { notify.error(refusal(data)); return; }
  notify.success(IS_AR ? 'تم إنشاء نسخة احتياطية.' : 'The backup is made.');
  readListAgain();
});
readPart(shownKey);
