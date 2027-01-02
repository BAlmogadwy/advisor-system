/* Instructors (core/templates/core/instructor_management.html). Three lists: who teaches the courses
   of a department, to the men or to the women; the people who teach; and what each of them has been
   given. One of these people can stand open beside any of the lists (#imSide).

   A course has its instructors once, for the students of every department, and the department that
   teaches it chooses them (ADR-042). So the other departments see their names here, and nothing to
   press. Of a course of another college each department has a list for its own students.

   Who teaches a course is saved the moment it is chosen, one save after another (ca.enqueue): each
   list of instructors is built from what the server held after the save before it. The times a
   person can teach at are edited by instructor-time-rules.js; "is it the same person?" is asked by
   name-question.js. */
'use strict';

const IS_AR = document.documentElement.lang === 'ar';
const say = (en, ar) => (IS_AR ? ar : en);
const $ = id => document.getElementById(id);

const T = {
  loading: say('Loading…', 'جارٍ التحميل…'),
  saved: say('Saved', 'تم الحفظ'),
  noAnswer: say('The server did not answer. Check the connection and try again.', 'لم يستجب الخادم. تحقق من الاتصال وحاول مرة أخرى.'),
  noMatch: say('No instructor matches', 'لا مدرس مطابق'),
  rosterFailed: say('The roster could not be loaded', 'تعذّر تحميل قائمة هيئة التدريس'),
  coursesFailed: say('The courses could not be loaded', 'تعذّر تحميل المقررات'),
  loadFailed: say('The teaching load could not be read', 'تعذّر تحميل العبء التدريسي'),
  limit: say('Weekly limit', 'الحد الأسبوعي'),
  times: say('Teaching times', 'أوقات التدريس'),
  inactive: say('Inactive', 'غير نشط'),
  sides: { M: say('men', 'طلاب'), F: say('women', 'طالبات') },
  limitOf: say('Max sections', 'حد الشعب'),
  addOne: say('Add an instructor', 'إضافة مدرس'),
  remove: say('Remove', 'إزالة'),
  comma: say(', ', '، '),
};
const DASH = '—';

/* The departments whose instructors the person's roles show, each with its programs and the sides
   they see. Whether they choose them comes with each list; the server checks every save again. */
const IM_DEPARTMENTS = JSON.parse($('imDepartments').textContent);
const IM_MAY_EDIT = $('imWork').dataset.mayEdit === '1';
/* Somebody of another department is shown, and changed only there. */
const imMayChange = person => IM_MAY_EDIT && person.can_manage !== false;
/* The name of a department, which has one in each language. */
const imTitle = department => (IS_AR && department.name_ar) || department.name;

/* A value as people read it: imports have stored the words "None" and "null" where there was none. */
function imField(value) {
  const text = String(value ?? '').trim();
  return /^(none|null)$/i.test(text) ? '' : text;
}
/* The name in the other language, where it is another name (many are stored twice, the same). */
function imOtherName(person) {
  const other = imField(person.full_name_ar);
  return other === String(person.full_name || '').trim() ? '' : other;
}

/* The answer of the server, or an Error in its own words; `question` is "is it the same person?". */
async function imApi(url, body) {
  let response = null, data = null;
  try {
    response = await fetch(url, body === undefined ? {} : {
      method: 'POST', headers: csrfHeaders({ 'Content-Type': 'application/json' }), body: JSON.stringify(body),
    });
    data = await response.json().catch(() => null);
  } catch (error) {
    console.error(error);
  }
  if (response?.ok && data?.ok) return data;
  const refusal = new Error(data?.error?.message || T.noAnswer);
  refusal.question = data?.error?.details?.question;
  refusal.code = data?.error?.code;
  throw refusal;
}

/* What stands in the place of a list: that it is being read, that it could not be (and a way to try
   again), or that it has nothing to show. Without words the list itself is there. */
function imInPlace(pane, words, state = '') {
  const place = $(pane).querySelector('.empty-state'), title = place.querySelector('.empty-title');
  place.hidden = !words;
  place.dataset.state = state;
  title.innerHTML = state === 'reading' ? safeHtml`<span class="ux-loading">${words}</span>` : safeHtml`${words}`;
  place.querySelector('[data-im-again]').hidden = state !== 'failed';
  $(pane).querySelector('.table-wrap').hidden = Boolean(words);
}

/* Nothing has the keyboard: what had it was drawn again, or is gone. */
const imKeyboardFree = () => !document.activeElement || document.activeElement === document.body || !document.activeElement.isConnected;
/* Without room for a panel beside the list, the panel stands in the list's place. */
const imNarrow = () => Boolean(window.matchMedia?.('(max-width: 1024px)').matches);

// ── The three lists ───────────────────────────────────────────
const IM_PANES = { assignments: 'imTabAssignments', roster: 'imTabRoster', report: 'imTabReport' };
let imTab = 'assignments';

function imSwitchTab(tab) {
  ca.closePicker();
  imCloseSide({ focus: false });
  imTab = tab;
  for (const button of document.querySelectorAll('#imTabs [data-im-tab]')) button.classList.toggle('active', button.dataset.imTab === tab);
  for (const [name, pane] of Object.entries(IM_PANES)) $(pane).hidden = name !== tab;
  for (const part of document.querySelectorAll('[data-im-for]')) part.hidden = !part.dataset.imFor.split(' ').includes(tab);
  if (tab === 'roster') imDrawRoster();
  // The load adds up what the other list changes: it is read each time it is looked at.
  if (tab === 'report') { imDrawLoad(); imReadLoad(); }
}

/* The roster and the load share one search: a name, an address, a number or a department. */
const imSearched = () => foldSearch($('imInstructorSearch').value);
const imMatches = (person, words) => !words
  || [person.full_name, person.full_name_ar, person.email, person.department, person.employee_no].some(text => foldSearch(imField(text)).includes(words));

/* The name opens the person beside the list; so does a press anywhere on the row. */
function imNameCell(id, person) {
  const other = imOtherName(person);
  return safeHtml`<td role="cell" class="mc-primary im-c-name"><button type="button" class="im-name" data-im-open="${id}" aria-controls="imSide" aria-expanded="${String(id === imSide.id)}"><bdi>${person.full_name}</bdi></button>${other && safeHtml`<bdi class="im-name-other">${other}</bdi>`}${person.is_active === false && safeHtml`<span class="pill-status pill-muted">${T.inactive}</span>`}</td>`;
}

/* Several departments are stored as one word, AI,DS,CS. */
const imDept = person => imField(person.department).split(/\s*,\s*/).join(', ');
const imNamesOf = people => safeHtml`${people.map((one, i) => safeHtml`${i ? T.comma : ''}<bdi>${one.full_name}</bdi>`)}`;
const imDeptCell = person => safeHtml`<td role="cell" class="im-c-dept" data-none="${String(!imDept(person))}">${imDept(person) ? safeHtml`<bdi>${imDept(person)}</bdi>` : DASH}</td>`;

/* A limit as a bar: how much of it is taken. */
const imBar = (taken, limit) => safeHtml`<svg class="bar-of" data-tone="${taken >= limit ? 'warning' : ''}" viewBox="0 0 100 10" preserveAspectRatio="none" aria-hidden="true" focusable="false"><rect width="${Math.min(100, Math.round((100 * taken) / limit))}" height="10"></rect></svg>`;

// ── The roster ────────────────────────────────────────────────
let imPeople = [];          // everyone, active or not
let imRoster = 'reading';   // then 'ready' or 'failed'

/* `focus`: what gets the keyboard once the list is drawn again, if nothing has it by then. */
async function imReadRoster({ focus = null } = {}) {
  if (imRoster !== 'ready') { imRoster = 'reading'; imDrawRoster(); }
  try {
    imPeople = (await imApi('/ops/instructors/list/?include_inactive=1')).instructors || [];
    imRoster = 'ready';
  } catch (error) {
    // The list that is already there stays.
    if (imRoster === 'ready') notify.error(`${T.rosterFailed}. ${error.message}`); else imRoster = 'failed';
  }
  imDrawRoster();
  imDrawSide();
  if (focus && imKeyboardFree()) focus()?.focus();
}

function imRosterRow(person) {
  const times = window.InstructorTimeRules.pill(person.time_rules);
  return safeHtml`<tr role="row" data-im-person="${person.id}" class="${person.id === imSide.id ? 'selected' : ''}">
    ${imNameCell(person.id, person)}
    ${imDeptCell(person)}
    <td role="cell" class="num im-c-limit" data-label="${T.limit}" data-none="${String(!person.max_weekly_hours)}">${person.max_weekly_hours || DASH}</td>
    <td role="cell" class="im-c-times">${imMayChange(person)
      ? safeHtml`<button type="button" class="im-times" data-im-rules="${person.id}" aria-haspopup="dialog"><span class="visually-hidden">${T.times} — ${person.full_name}. </span>${times}</button>` : times}</td>
  </tr>`;
}

function imDrawRoster() {
  const inactive = imPeople.filter(person => !person.is_active).length, words = imSearched();
  const people = imPeople.filter(person => (person.is_active || $('imIncludeInactive').checked) && imMatches(person, words));
  $('imInstructorCount').textContent = imRoster === 'ready' ? imPeople.length - inactive : '';
  $('imInactiveCount').textContent = inactive;
  $('imIncludeInactive').closest('label').hidden = !inactive;
  $('imInstructorTable').tBodies[0].innerHTML = safeHtml`${people.map(imRosterRow)}`;
  if (imRoster === 'reading') imInPlace('imTabRoster', T.loading, 'reading');
  else if (imRoster === 'failed') imInPlace('imTabRoster', T.rosterFailed, 'failed');
  else if (people.length) imInPlace('imTabRoster', '');
  else if (words) imInPlace('imTabRoster', T.noMatch);
  else imInPlace('imTabRoster', imPeople.length ? say('No active instructor', 'لا مدرس نشط') : say('No instructors yet', 'لا يوجد مدرسون بعد'));
}

/* Who an id is: somebody of the roster; else as the load or a course names them, and then nothing of
   them can be changed here. */
function imPersonOf(id) {
  const own = imPeople.find(person => person.id === id);
  if (own) return own;
  const named = imLoad?.rows.find(row => row.instructor_id === id) || ca.courses.flatMap(ca.teachersOf).find(teacher => teacher.id === id);
  return named && { ...named, id, can_manage: false };
}

// ── The load ──────────────────────────────────────────────────
let imLoad = null;          // as last read: {rows, totals}
let imLoadState = '';       // 'reading', 'ready' or 'failed'
let imChanges = 0;          // what was saved on this page so far; the load is of one of these moments
let imLoadOf = -1;

async function imReadLoad() {
  const of = imChanges;
  if (!imLoad) { imLoadState = 'reading'; imDrawLoad(); imDrawSide(); }
  try {
    const { rows = [], totals } = await imApi('/ops/instructors/load-report/');
    const number = value => Number(value) || 0;
    rows.sort((a, b) => number(b.total_credit_hours) - number(a.total_credit_hours) || number(b.course_count) - number(a.course_count)
      || String(a.full_name).localeCompare(String(b.full_name), say('en', 'ar')));
    imLoad = { rows, totals: totals || {} };
    imLoadOf = of;
    imLoadState = 'ready';
  } catch (error) {
    if (imLoad) notify.error(`${T.loadFailed}. ${error.message}`); else imLoadState = 'failed';
  }
  imDrawLoad();
  imDrawSide();
}

function imLoadRow(row) {
  const limit = Number(row.max_weekly_hours) || 0, hours = Number(row.total_credit_hours) || 0;
  const word = { over: say('Over the limit', 'فوق الحد'), at: say('At the limit', 'عند الحد') }[row.load_status];
  const different = row.distinct_courses !== row.course_count && say(`${row.distinct_courses} different`, `المختلفة: ${row.distinct_courses}`);
  return safeHtml`<tr role="row" data-im-person="${row.instructor_id}" class="${row.instructor_id === imSide.id ? 'selected' : ''}">
    ${imNameCell(row.instructor_id, row)}
    ${imDeptCell(row)}
    <td role="cell" class="num im-c-courses" data-label="${say('Courses', 'المقررات')}">${row.course_count}${different && safeHtml` <small>· ${different}</small>`}</td>
    <td role="cell" class="num im-c-hours" data-label="${say('Hours', 'الساعات')}">${hours}</td>
    <td role="cell" class="im-c-of" data-label="${T.limit}">${limit
      ? safeHtml`<div class="im-of">${imBar(hours, limit)}<span class="im-of-n">${limit}</span>${word && safeHtml`<span class="pill-status ${row.load_status === 'over' ? 'pill-a' : ''}">${word}</span>`}</div>`
      : safeHtml`<span class="quiet">${say('None', 'بلا حد')}</span>`}</td>
  </tr>`;
}

function imDrawLoad() {
  const rows = imLoad?.rows || [], words = imSearched();
  const shown = rows.filter(row => imMatches(row, words));
  const having = status => rows.filter(row => row.load_status === status).length;
  $('imFigPeople').textContent = rows.filter(row => row.course_count > 0).length;
  $('imFigCourses').textContent = imLoad?.totals.course_count ?? DASH;
  $('imFigHours').textContent = imLoad?.totals.total_credit_hours ?? DASH;
  $('imFigOver').textContent = having('over');
  $('imFigOverBox').dataset.tone = having('over') ? 'warning' : '';
  $('imFigNone').textContent = having('na');
  $('imReportFigures').hidden = !rows.length;
  $('imLoadTable').tBodies[0].innerHTML = safeHtml`${shown.map(imLoadRow)}`;
  if (imLoadState === 'reading') imInPlace('imTabReport', T.loading, 'reading');
  else if (imLoadState === 'failed') imInPlace('imTabReport', T.loadFailed, 'failed');
  else if (shown.length) imInPlace('imTabReport', '');
  else imInPlace('imTabReport', rows.length ? T.noMatch : say('Nobody has a course yet', 'لم يُسند مقرر إلى أحد بعد'));
}

/* A save that the load adds up in another way. */
function imChanged() {
  imChanges += 1;
  if (imTab === 'report' || imSide.id) imReadLoad();
}

// ── One of them, beside the list ──────────────────────────────
/* `back`: the control that gets the keyboard back; `course`: the one it was opened from; `week`: the
   periods that the person's rules leave, once the server has said them. */
const imSide = { id: 0, back: null, course: '', week: null };

function imOpenSide(id, { back, course = '', keyboard = false }) {
  if (!imPersonOf(id)) return;
  Object.assign(imSide, { id, back, course, week: null });
  imDrawSide();
  imMarkOpen();
  $('imSide').scrollTop = 0;
  // The panel takes its width from the list, whose rows may move.
  document.querySelector('.im-work tbody tr.selected')?.scrollIntoView?.({ block: 'nearest' });
  imReadWeek();
  if (imLoadOf !== imChanges) imReadLoad();
  if (imNarrow()) $('imSide').scrollIntoView({ block: 'start' });
  if (keyboard || imNarrow()) $('imSideName').focus({ preventScroll: true });
}

function imCloseSide({ focus = true } = {}) {
  if (!imSide.id) return;
  const { back } = imSide;
  Object.assign(imSide, { id: 0, back: null, course: '', week: null });
  imDrawSide();
  imMarkOpen();
  if (focus) back?.()?.focus();
}

/* The row it belongs to, in the list that is shown. */
/* On a narrow window a person stands in the place of the list: who searches wants the list. */
function imShowList() {
  if (imNarrow()) imCloseSide({ focus: false });
}

function imMarkOpen() {
  for (const row of document.querySelectorAll('.im-work tbody tr')) {
    row.classList.toggle('selected', Boolean(imSide.id) && (row.dataset.imPerson === String(imSide.id) || (Boolean(imSide.course) && row.dataset.course === imSide.course)));
  }
  for (const name of document.querySelectorAll('.im-work [data-im-open]')) name.setAttribute('aria-expanded', String(name.dataset.imOpen === String(imSide.id)));
}

function imDrawSide() {
  const person = imSide.id ? imPersonOf(imSide.id) : null;
  $('imSide').hidden = !person;
  if (!person) return;
  const own = imPeople.includes(person), other = imOtherName(person);
  $('imSideName').innerHTML = safeHtml`<bdi>${person.full_name}</bdi>`;
  $('imSideOther').textContent = other;
  $('imSideOther').hidden = !other;
  $('imSideDept').innerHTML = safeHtml`<bdi>${imDept(person)}</bdi>`;
  $('imSideDept').hidden = !imDept(person);
  $('imSideInactive').hidden = person.is_active !== false;
  $('imSideEdit').hidden = !(own && imMayChange(person));
  const facts = [[say('Email', 'البريد الإلكتروني'), imField(person.email)], [say('Employee number', 'رقم الموظف'), imField(person.employee_no)]]
    .filter(([, value]) => value);
  $('imSideFacts').innerHTML = safeHtml`${facts.map(([name, value]) => safeHtml`<div><dt>${name}</dt><dd><bdi dir="ltr">${value}</bdi></dd></div>`)}`;
  $('imSideFacts').hidden = !facts.length;
  imDrawSideLoad(person);
  $('imSideTimes').hidden = !(own && person.time_rules);
  if (own && person.time_rules) {
    const held = person.time_rules.count > 0;
    $('imSideRules').hidden = !imMayChange(person);
    $('imSideWeek').innerHTML = held
      ? safeHtml`<p class="im-side-pill">${window.InstructorTimeRules.pill(person.time_rules)}</p>${imSide.week}`
      : safeHtml`<p class="quiet">${say('Any time', 'أي وقت')}</p>`;
  }
  $('imSideFoot').hidden = !(own && imMayChange(person));
  $('imSideActive').textContent = person.is_active ? say('Deactivate', 'تعطيل') : say('Activate', 'تفعيل');
}

/* The credit hours of what they have been given, and the courses these come from. */
function imDrawSideLoad(person) {
  const place = $('imSideLoad');
  if (!imLoad) {
    $('imSideSum').textContent = '';
    place.innerHTML = imLoadState === 'failed'
      ? safeHtml`<p class="quiet">${T.loadFailed}</p>` : safeHtml`<p class="quiet"><span class="ux-loading">${T.loading}</span></p>`;
    return;
  }
  const row = imLoad.rows.find(one => one.instructor_id === person.id);
  const hours = Number(row?.total_credit_hours) || 0, limit = Number(person.max_weekly_hours) || 0;
  $('imSideSum').textContent = limit ? say(`${hours} of ${limit}`, `${hours} من ${limit}`) : hours;
  const courses = row?.courses || [];
  place.innerHTML = safeHtml`${limit > 0 && imBar(hours, limit)}${courses.length
    ? safeHtml`<ul class="im-side-courses">${courses.map(one => safeHtml`<li><bdi class="cr-id" dir="ltr">${one.course_code}</bdi><span>${one.students_of && safeHtml`<bdi>${imTitle(one.students_of)}</bdi>${T.comma}`}${T.sides[one.section] || one.section}</span><span class="num">${one.credit_hours ?? DASH}</span></li>`)}</ul>`
    : safeHtml`<p class="quiet">${say('No courses', 'لا مقررات')}</p>`}`;
}

/* The word beside it says enough if this does not come. */
async function imReadWeek() {
  const { id } = imSide, person = imPeople.find(one => one.id === id);
  if (!person?.time_rules?.count || person.can_manage === false) return;
  try {
    const { rules, grid } = await imApi(`/ops/instructors/time-rules/?${new URLSearchParams({ instructor_id: id })}`);
    if (imSide.id !== id) return;
    imSide.week = window.InstructorTimeRules.week(rules, grid.lecture);
    imDrawSide();
  } catch (error) {
    console.error(error);
  }
}

function imOpenTimeRules(id, back) {
  const person = imPeople.find(one => one.id === id);
  if (!person) return;
  window.InstructorTimeRules.open(person, {
    returnFocus: back,
    onSaved: (saved, timeRules) => {
      const row = imPeople.find(one => one.id === saved);
      if (row) row.time_rules = timeRules;
      imDrawRoster();
      imDrawSide();
      if (imSide.id === saved) imReadWeek();
    },
  });
}

/* Nobody is given a course after that, and what they have stays: so it is asked first. */
async function imSetActive(person) {
  const off = person.is_active;
  if (off) {
    const sure = await dlg.confirm({
      title: say('Deactivate this instructor?', 'تعطيل هذا المدرس؟'),
      body: String(safeHtml`<p>${say(
        safeHtml`<bdi>${person.full_name}</bdi> will no longer appear when courses are assigned. Courses already assigned stay. You can activate them again later.`,
        safeHtml`لن يظهر اسم <bdi>${person.full_name}</bdi> عند تكليف المدرسين، وتبقى التكليفات الحالية. يمكن التفعيل لاحقًا.`)}</p>`),
      kind: 'warning',
      confirmText: say('Deactivate', 'تعطيل'),
    });
    if (!sure) return;
  }
  try {
    await imApi('/ops/instructors/set-active/', { id: person.id, is_active: !off });
    notify.success(off ? say('Instructor deactivated', 'تم تعطيل المدرس') : say('Instructor activated', 'تم تفعيل المدرس'));
    imReadRoster({ focus: () => (imSide.id === person.id ? $('imSideActive') : null) });
  } catch (error) {
    notify.error(error.message);
  }
}

// ── One person's record ───────────────────────────────────────
const IM_FIELDS = {
  imInstructorName: 'full_name', imInstructorNameAr: 'full_name_ar', imInstructorEmail: 'email',
  imInstructorEmployeeNo: 'employee_no', imInstructorDepartment: 'department', imInstructorMaxHours: 'max_weekly_hours',
};
let imAdvisors = [];
let imNamesAsked = null;
/* "Is it the same person?", asked inside the form. */
const imNames = () => (imNamesAsked ||= window.NameQuestion.forInput($('imInstructorName'), $('imNameQuestion')));

/* The form of a person, or an empty one: only a new one can begin as an advisor. */
function imOpenForm(person, back) {
  $('imInstructorModalLabel').textContent = person ? say('Edit instructor', 'تعديل بيانات المدرس') : say('Add instructor', 'إضافة مدرس');
  $('imInstructorId').value = person ? person.id : '';
  for (const [field, name] of Object.entries(IM_FIELDS)) {
    $(field).value = person ? imField(person[name]) : '';
    $(field).removeAttribute('aria-invalid');
  }
  $('imInstructorActive').checked = person ? person.is_active : true;
  $('imAdvisorPicker').value = '';
  $('imAdvisorSeedGroup').hidden = Boolean(person);
  imNames().clear();
  imSayInForm('');
  if (!person) imReadAdvisors();
  window.UXControls.dialog.open($('imInstructorDialog'), {
    initialFocus: () => $(person ? 'imInstructorName' : 'imAdvisorPicker'),
    returnFocus: back,
  });
}

/* The form's own line: what is said behind an open window is never seen. */
function imSayInForm(words) {
  $('imInstructorError').textContent = words;
  $('imInstructorError').hidden = !words;
}

async function imReadAdvisors() {
  try {
    imAdvisors = (await imApi('/ops/instructors/advisors/')).advisors || [];
  } catch (error) {
    console.error(error);   // a name can be typed just as well
  }
  // The list may be open already, with what was known before.
  if (!$('imAdvisorResults').hidden) $('imAdvisorPicker').dispatchEvent(new Event('input'));
}

wireSearchPicker($('imAdvisorPicker'), $('imAdvisorResults'), {
  find: typed => {
    const words = foldSearch(typed);
    return imAdvisors.filter(one => imField(one.full_name) && (!words || [one.full_name, one.full_name_ar, one.email].some(text => foldSearch(text).includes(words)))).slice(0, 50);
  },
  render: one => safeHtml`<div class="im-ac-main"><strong>${one.full_name}</strong>${one.already_instructor && safeHtml`<span class="im-ac-badge">${say('added', 'مُضاف')}</span>`}</div><div class="im-ac-sub">${imField(one.department) || imField(one.email)}</div>`,
  pick: one => {
    $('imInstructorName').value = one.full_name;
    for (const [field, name] of [['imInstructorEmail', 'email'], ['imInstructorDepartment', 'department'], ['imInstructorNameAr', 'full_name_ar']]) {
      if (imField(one[name])) $(field).value = one[name];
    }
    imNames().clear();
    // The list leaves the keyboard in its own field; the form goes on with the name.
    setTimeout(() => $('imInstructorName').focus());
  },
  current: () => '',
  isCurrent: () => false,
  empty: say('No advisor matches', 'لا يوجد مرشد مطابق'),
});

async function imSaveForm() {
  const refuse = (field, words) => {
    imSayInForm(words);
    field.setAttribute('aria-invalid', 'true');
    field.focus();
  };
  const name = $('imInstructorName'), hours = $('imInstructorMaxHours'), typed = hours.value.trim();
  name.removeAttribute('aria-invalid');
  hours.removeAttribute('aria-invalid');
  if (!name.value.trim()) return refuse(name, say('Name is required', 'الاسم مطلوب'));
  // A browser gives '' for letters in a number field: a mistake, and not "no limit".
  if (hours.validity?.badInput || (typed && !(/^\d+$/.test(typed) && typed >= 1 && typed <= 40))) {
    return refuse(hours, say('Weekly limit: enter a whole number from 1 to 40, or leave it blank', 'الحد الأسبوعي: أدخل عددًا صحيحًا من 1 إلى 40، أو اتركه فارغًا'));
  }
  imSayInForm('');
  const id = Number($('imInstructorId').value), record = {};
  for (const [field, part] of Object.entries(IM_FIELDS)) record[part] = $(field).value.trim() || null;
  record.max_weekly_hours = typed ? Number(typed) : null;
  record.is_active = $('imInstructorActive').checked;
  record.person = imNames().answer();
  if (id) record.id = id;
  try {
    await imApi(id ? '/ops/instructors/update/' : '/ops/instructors/create/', record);
    window.UXControls.dialog.close($('imInstructorDialog'));
    notify.success(T.saved);
    await imReadRoster();
    imChanged();
    // The courses name their instructors.
    if (id) ca.enqueue(() => ca.loadCourses({ quiet: true }));
  } catch (error) {
    imSayInForm(error.message);
    if (error.question) imNames().ask(error.question);
  }
}

// ── Who teaches the courses ───────────────────────────────────
/* The box that ticks every course shown. Its column is there where something can be changed. */
const CA_ALL = $('caSelectAll'), CA_PICK = CA_ALL.closest('th'), CA_HEADS = CA_PICK.parentElement;

/* A course is known by its `key` here (CS111 is the code of two). */
const ca = {
  department: '', side: '',
  program: '',                       // the one whose courses alone are shown; '' for all
  courses: [], state: 'reading',     // then 'ready' or 'failed'
  mayChange: false,                  // whether the person chooses who teaches the courses of this list
  ticked: new Set(),
  kept: new Set(),                   // given an instructor while only the courses without one are shown
  picker: null, people: [], marked: -1, asked: 0,
  typing: 0,
  reads: 0,
  queue: Promise.resolve(),
  stale: false,                      // the refresh after a save failed: reload before the next save
  pendingFocus: null,                // {key, selector, from}: what gets the keyboard after a save

  /* Runs `task` after every one before it; one that fails never stops the next. */
  enqueue(task) {
    const run = this.queue.then(task);
    this.queue = run.catch(() => {});
    return run;
  },

  rows: () => [...$('caTable').tBodies[0].querySelectorAll('tr[data-course]')],
  courseOf(key) { return this.courses.find(course => course.key === key); },
  /* The instructors of a course; the first one is its primary. */
  teachersOf: course => course?.instructors || [],
  /* Another department's course. Or an elective slot without a course, or a code that no timetable
     has any more: nobody is given to these, and who was can be removed. */
  closed: course => Boolean(course.chosen_by || course.is_placeholder || course.is_orphan),
  /* For other colleges' courses nobody here may be known. */
  wantsOne(course) { return !this.closed(course) && !course.students_of && !this.teachersOf(course).length; },

  // ── read and drawn ──
  showList(department, side) {
    if (department === this.department && side === this.side) return;
    Object.assign(this, { department, side, program: $('caProgram').value });
    this.leave();
    this.loadCourses();
  },
  showProgram(program) {
    this.program = program;
    this.leave();
    this.renderTable();
  },
  /* Ticks, the search and the person beside the list belong to what was shown. */
  leave() {
    this.ticked.clear();
    this.kept.clear();
    this.closePicker();
    imCloseSide({ focus: false });
  },

  /* `quiet`: after a save, the list stays as it is until the new one is there. */
  async loadCourses({ quiet = false } = {}) {
    const read = ++this.reads, { department, side } = this;
    if (!quiet) {
      Object.assign(this, { courses: [], state: department ? 'reading' : 'ready', stale: false });
      this.renderTable();
      if (!department) return;   // none is in this person's hands
    }
    try {
      const data = await imApi(`/ops/instructors/course-assignments/?${new URLSearchParams({ department, section: side })}`);
      if (read !== this.reads) return;   // another list was asked for since
      const courses = (data.courses || []).map(one => ({ ...one, key: `${one.course}|${one.students_of || ''}` }));
      Object.assign(this, { courses, mayChange: data.may_change === true, state: 'ready', stale: false });
      this.renderTable();
      imDrawSide();
    } catch (error) {
      if (read !== this.reads) return;
      if (quiet) {
        // The list on screen may lack the save that asked for this.
        notify.error(`${T.coursesFailed}. ${error.message}`);
        this.stale = true;
      } else {
        this.state = 'failed';
      }
      this.renderTable();
    }
  },

  /* The terms of a course in the plans of the department, or in the one that is shown. */
  termsOf(course) {
    const terms = this.program ? course.terms[this.program] : Object.values(course.terms).flat();
    return [...new Set(terms)].sort((a, b) => a - b);
  },

  /* What is shown, in its parts: the courses the department teaches, those of other colleges, and
     those of each other department. */
  parts() {
    const shown = this.courses.filter(course => !this.program || course.terms[this.program]);
    if (this.program) {
      // In the order of that plan: they came in the order of all plans.
      const place = course => [this.termsOf(course)[0] ?? 99, course.is_elective ? 1 : 0, course.course_code];
      shown.sort((a, b) => {
        const one = place(a), other = place(b), at = one.findIndex((part, i) => part !== other[i]);
        return at < 0 ? 0 : one[at] < other[at] ? -1 : 1;
      });
    }
    const by = new Map();
    for (const course of shown.filter(one => one.chosen_by)) {
      const name = imTitle(course.chosen_by);
      by.set(name, [...(by.get(name) || []), course]);
    }
    return [
      { title: say('Taught by this department', 'يدرّسها هذا القسم'), courses: shown.filter(one => !one.chosen_by && !one.students_of),
        about: say('These instructors teach the students of every department. A timetable shares the sections of a course out among them.',
          'يدرّس هؤلاء طلاب الأقسام كلها، ويوزّع الجدول شعب المقرر عليهم.') },
      { title: say('Taught by other colleges', 'تدرّسها كليات أخرى'), courses: shown.filter(one => one.students_of),
        about: say('Each department chooses the instructors of its own students.', 'يختار كل قسم مدرسي طلابه.') },
      ...[...by].sort(([a], [b]) => a.localeCompare(b)).map(([name, courses]) => ({ title: say(`Taught by ${name}`, `يدرّسها قسم ${name}`), courses,
        whose: say('Chosen by that department', 'يختارهم ذلك القسم') })),
    ].filter(part => part.courses.length);
  },

  /* `discardTyped` {key, selector}: that field shows what is stored, not what was typed in it. */
  renderTable({ discardTyped = null } = {}) {
    const body = $('caTable').tBodies[0], held = this.captureFocus(body, discardTyped), ready = this.state === 'ready';
    const parts = this.parts(), shown = parts.flatMap(part => part.courses);
    if (CA_PICK.isConnected !== this.mayChange) {
      if (this.mayChange) CA_HEADS.prepend(CA_PICK); else CA_PICK.remove();
    }
    CA_HEADS.querySelector('.ca-head-limit').hidden = !this.mayChange;
    body.innerHTML = safeHtml`${parts.map((part, i) => safeHtml`${parts.length > 1 && this.headHtml(part, i)}${part.courses.map(course => this.rowHtml(course))}`)}`;
    $('caCount').textContent = ready ? shown.length : '';
    $('caNobodyCount').textContent = ready ? shown.filter(course => this.wantsOne(course)).length : '';
    this.filterCourses();
    const want = this.pendingFocus;
    this.pendingFocus = null;
    // The keyboard goes on to what was just chosen, unless the reader has taken it elsewhere.
    const goesOn = held ? held.selector !== want?.selector && held.selector === want?.from && held.key === want?.key : this.keyboardFree();
    if (want && goesOn) (this.controlOf(want.key, want.selector) || document.querySelector('#imTabs .active')).focus();
    else if (held) this.restoreFocus(held);
  },
  /* The line of the ticked courses is gone with the last tick, and what had the keyboard in it. */
  keyboardFree() {
    return imKeyboardFree() || (!this.ticked.size && $('caPicked').contains(document.activeElement));
  },

  headHtml({ title, about, whose }, i) {
    return safeHtml`<tr role="row" class="table-group-row"><th role="rowheader" scope="rowgroup" colspan="${this.mayChange ? 3 : 2}">${title}${about && safeHtml`<button type="button" class="ux-info" aria-label="${say('Explanation', 'توضيح')}" aria-describedby="caPart${i}">${uiIcon('info', 16)}</button><span id="caPart${i}" hidden>${about}</span>`}</th><td role="cell" class="ca-c-term"></td><td role="cell" class="ca-c-hours"></td><td role="cell" class="ca-c-who">${whose}</td></tr>`;
  },

  rowHtml(course) {
    const code = course.course_code, terms = this.termsOf(course).join(T.comma);
    const kind = course.is_orphan ? say('No longer scheduled', 'لم يعد يُجدول')
      : course.is_placeholder ? say('Elective slot', 'خانة اختيارية')
        : course.is_elective ? (course.offered_this_term ? say('Elective', 'اختياري') : say('Elective, not this term', 'اختياري، غير مطروح هذا الفصل')) : '';
    const names = { term: say('Plan term', 'فصل الخطة'), hours: say('Hours', 'الساعات') };
    // Under the name where the list has no room for their columns.
    const facts = [[names.term, terms || null], [names.hours, course.credit_hours]].filter(([, value]) => value != null);
    const plain = !this.mayChange || course.chosen_by ? 'ca-plain' : '', open = imSide.course === course.key ? 'selected' : '';
    return safeHtml`<tr role="row" data-course="${course.key}" class="${plain} ${open}">
      ${this.mayChange && this.tickHtml(course)}
      <td role="cell" class="ca-c-code"><bdi class="cr-id" dir="ltr">${code}</bdi></td>
      <td role="cell" class="ca-c-name"><bdi>${courseDisplayName(course.course_name)}</bdi>${kind && safeHtml` <span class="ca-kind">${kind}</span>`}${facts.length > 0 && safeHtml`<small class="ca-facts">${facts.map(([name, value]) => safeHtml`<span>${name}: ${value}</span>`)}</small>`}</td>
      <td role="cell" class="num ca-c-term">${terms || DASH}</td>
      <td role="cell" class="num ca-c-hours">${course.credit_hours ?? DASH}</td>
      <td role="cell" class="ca-c-who">${this.teachersHtml(course)}</td>
    </tr>`;
  },

  tickHtml(course) {
    const code = course.course_code, off = this.closed(course);
    if (course.chosen_by) return safeHtml`<td role="cell" class="pick"></td>`;
    return safeHtml`<td role="cell" class="pick"><label class="tick"><input type="checkbox" name="pick" data-ca-tick autocomplete="off"><span>${off ? say(`${code}, cannot be assigned`, `${code}، لا يمكن تكليف مدرس به`) : code}</span></label></td>`;
  },

  teachersHtml(course) {
    const code = course.course_code, teachers = this.teachersOf(course);
    if (course.chosen_by) return teachers.length ? imNamesOf(teachers) : safeHtml`<span class="quiet">${say('Nobody yet', 'لا أحد بعد')}</span>`;
    if (!this.mayChange) {
      return teachers.length ? safeHtml`<div class="ca-teachers">${teachers.map(one => safeHtml`<div class="ca-teacher"><button type="button" class="im-name" data-im-open="${one.id}" aria-controls="imSide" aria-expanded="false"><bdi>${one.full_name}</bdi></button></div>`)}</div>` : DASH;
    }
    if (this.closed(course)) {
      if (!teachers.length) return safeHtml`<span class="quiet">${say('Map a course to this slot first', 'اربط مقررًا بهذه الخانة أولًا')}</span>`;
      return safeHtml`<div class="ca-teachers"><div class="ca-gone"><span>${imNamesOf(teachers)}</span><button type="button" class="btn btn-sm btn-ghost" data-ca-clear>${T.remove}<span class="visually-hidden"> — ${code}</span></button></div></div>`;
    }
    if (!teachers.length) {
      return safeHtml`<div class="ca-teacher"><button type="button" class="ca-teacher-name ca-nobody${this.wantsOne(course) ? ' ca-wanted' : ''}" data-ca-assign aria-haspopup="dialog"><span>${say('Nobody yet', 'لا أحد بعد')}</span><span class="visually-hidden"> — ${code}. ${T.addOne}</span>${uiIcon('chevron-down', 14)}</button></div>`;
    }
    return safeHtml`<div class="ca-teachers">${teachers.map((one, i) => safeHtml`<div class="ca-teacher">
        <button type="button" class="ca-teacher-name" data-ca-who="${one.id}" aria-haspopup="dialog"><bdi>${one.full_name}</bdi>${uiIcon('chevron-down', 14)}</button>
        <label class="ca-limit"><span>${T.limitOf}</span><input type="number" class="form-control form-control-sm ca-limit-input" min="1" max="99" step="1" inputmode="numeric" autocomplete="off" placeholder="${say('Default', 'افتراضي')}"
          value="${Number.isInteger(one.max_sections) ? one.max_sections : ''}" data-ca-limit="${one.id}" aria-describedby="caLimitsHelp" aria-label="${T.limitOf} — ${one.full_name} — ${code}"></label>
        ${i === 0 && safeHtml`<button type="button" class="btn-circle" data-ca-assign aria-haspopup="dialog" title="${T.addOne}">${uiIcon('plus', 16)}<span class="visually-hidden">${T.addOne} — ${code}</span></button>`}
      </div>`)}</div>`;
  },

  /* Which rows are shown: of the words typed, and of the courses that still want somebody. */
  filterCourses() {
    const words = foldSearch($('caSearch').value), onlyNobody = $('caOnlyNobody').checked;
    let shown = 0, head = null;
    for (const row of $('caTable').tBodies[0].rows) {
      const course = this.courseOf(row.dataset.course);
      if (!course) { head = row; row.hidden = true; continue; }
      const named = [course.course_code, course.course_name, ...this.teachersOf(course).flatMap(one => [one.full_name, one.full_name_ar])];
      const here = (!onlyNobody || this.wantsOne(course) || this.kept.has(course.key)) && (!words || named.some(text => foldSearch(text).includes(words)));
      row.hidden = !here;
      // A head stands over its courses, and over nothing it does not stand.
      if (here && head) head.hidden = false;
      shown += here;
    }
    if (this.state === 'reading') imInPlace('imTabAssignments', T.loading, 'reading');
    else if (this.state === 'failed') imInPlace('imTabAssignments', T.coursesFailed, 'failed');
    else if (shown) imInPlace('imTabAssignments', '');
    else if (!this.department) imInPlace('imTabAssignments', say('No department is open to you', 'لا يوجد قسم متاح لك'));
    else if (!this.rows().length) imInPlace('imTabAssignments', say('No courses', 'لا مقررات'));
    else imInPlace('imTabAssignments', words ? say('No course matches', 'لا مقرر مطابق') : say('Every course has an instructor', 'لكل مقرر مدرس'));
    this.drawTicks();
  },

  // ── the ticks ──
  drawTicks() {
    const boxes = this.rows().map(row => [row, row.querySelector('input[name="pick"]')]).filter(([, box]) => box);
    for (const [row, box] of boxes) {
      box.disabled = this.closed(this.courseOf(row.dataset.course));
      box.checked = this.ticked.has(row.dataset.course);
    }
    const shown = boxes.filter(([row, box]) => !row.hidden && !box.disabled).map(([, box]) => box);
    const ticked = shown.filter(box => box.checked).length;
    CA_ALL.checked = ticked > 0 && ticked === shown.length;
    CA_ALL.indeterminate = ticked > 0 && ticked < shown.length;
    CA_ALL.disabled = !shown.length;
    $('caPickedCount').textContent = this.ticked.size;
  },
  tick(key, on) {
    if (on) this.ticked.add(key); else this.ticked.delete(key);
    this.drawTicks();
  },
  /* Of the rows that are shown. */
  tickAll(on) {
    for (const row of this.rows()) {
      if (row.hidden || this.closed(this.courseOf(row.dataset.course))) continue;
      if (on) this.ticked.add(row.dataset.course); else this.ticked.delete(row.dataset.course);
    }
    this.drawTicks();
  },

  // ── the keyboard, when the rows are drawn again ──
  controlOf(key, selector) {
    return this.rows().find(row => row.dataset.course === key)?.querySelector(selector) || null;
  },

  /* What has the keyboard, and what is typed in it and not saved yet. */
  captureFocus(body, discardTyped) {
    const at = document.activeElement, row = body.contains(at) && at.closest('tr[data-course]');
    if (!row) return null;
    const of = ['data-ca-limit', 'data-ca-who'].find(name => at.hasAttribute(name));
    const plain = ['data-ca-assign', 'data-ca-clear', 'data-ca-tick', 'data-im-open'].find(name => at.hasAttribute(name));
    if (!of && !plain) return null;
    const selector = of ? `[${of}="${Number(at.getAttribute(of))}"]` : `[${plain}]`, key = row.dataset.course;
    // A field that nobody typed in takes the new value.
    const typed = of === 'data-ca-limit' && at.value !== at.defaultValue && !(discardTyped?.key === key && discardTyped.selector === selector);
    return { key, selector, text: typed ? at.value : null };
  },

  restoreFocus({ key, selector, text }) {
    const control = this.controlOf(key, selector);
    if (!control) return;
    if (text !== null) control.value = text;
    control.focus();
  },

  // ── the search for an instructor ──
  /* A press on what opened it puts it away again. */
  pressed(control, how, of) {
    if (this.picker && this.trigger() === control) this.closePicker(); else this.openPicker(how, of);
  },

  /* `how`: 'add' one more, 'replace' the one called `old`, or 'bulk', for all that are ticked. */
  openPicker(how, { key = '', old = 0 } = {}) {
    this.closePicker({ focus: false });
    this.picker = { how, key, old, selector: old ? `[data-ca-who="${old}"]` : '[data-ca-assign]' };
    const pop = $('caPop'), course = this.courseOf(key);
    // Over the page, not inside a list that scrolls in its own box.
    if (pop.parentElement !== document.body) document.body.append(pop);
    const isle = safeHtml`<bdi dir="ltr">${course?.course_code}</bdi>`;
    const now = this.teachersOf(course).find(one => one.id === old);
    $('caPopTitle').innerHTML = how === 'bulk'
      ? safeHtml`${say(this.ticked.size === 1 ? 'Add an instructor to 1 course' : `Add an instructor to ${this.ticked.size} courses`, `إضافة مدرس إلى المقررات المحددة: ${this.ticked.size}`)}`
      : how === 'replace' ? safeHtml`${isle}${say(', instead of ', '، بدلًا من ')}<bdi>${now?.full_name}</bdi>`
        : this.teachersOf(course).length ? safeHtml`${isle}${say(': one more instructor', ': مدرس إضافي')}` : safeHtml`${isle}${say(': instructor', ': المدرس')}`;
    $('caPopFoot').hidden = how !== 'replace';
    $('caPopRemoveAll').hidden = this.teachersOf(course).length < 2;
    $('caPopSearch').value = '';
    pop.hidden = false;
    this.search('');
    this.placePicker();
    this.trigger()?.setAttribute('aria-expanded', 'true');
    $('caPopSearch').focus({ preventScroll: true });
  },
  trigger() {
    return this.picker.how === 'bulk' ? $('caBulkAssign') : this.controlOf(this.picker.key, this.picker.selector);
  },

  /* Under what opened it, or over it where that has more room: never on top of it, so its list is
     lower in a low window. Where a finger types, the style sheet puts it at the top, clear of the
     keyboard. */
  placePicker() {
    const pop = $('caPop'), at = this.trigger()?.getBoundingClientRect(), edge = 8, gap = 6;
    if (!at) return;
    this.picker.stood = at;
    const { clientWidth: width, clientHeight: height } = document.documentElement;
    const start = document.documentElement.dir === 'rtl' ? width - at.right : at.left;
    const x = Math.max(edge, Math.min(start, width - pop.offsetWidth - edge));
    const under = height - edge - at.bottom - gap, over = at.top - gap - edge;
    pop.style.setProperty('--ca-room', `${Math.round(Math.max(under, over))}px`);
    const own = pop.offsetHeight, below = own <= under || under >= over;
    const y = Math.max(edge, Math.min(below ? at.bottom + gap : at.top - gap - own, height - own - edge));
    pop.style.setProperty('--ca-x', `${Math.round(x)}px`);
    pop.style.setProperty('--ca-y', `${Math.round(y)}px`);
  },

  /* A list says one picture late that it was scrolled, also before the press that opened the search:
     what counts is whether the row has left the place it had then. */
  hasMoved() {
    const at = this.trigger()?.getBoundingClientRect(), { stood } = this.picker;
    return !at || !stood || Math.abs(at.top - stood.top) > 1 || Math.abs(at.left - stood.left) > 1;
  },

  closePicker({ focus = true } = {}) {
    if (!this.picker) return;
    const pop = $('caPop'), trigger = this.trigger(), had = pop.contains(document.activeElement) || imKeyboardFree();
    clearTimeout(this.typing);
    this.asked += 1;   // an answer on its way is for nobody
    this.picker = null;
    pop.hidden = true;
    trigger?.setAttribute('aria-expanded', 'false');
    if (focus && had) trigger?.focus({ preventScroll: true });
  },

  /* Without words, the active ones of the roster. With some, the server looks: also among the people
     of other departments, for a course can be taught by any of them. */
  async search(typed) {
    const words = typed.trim(), asked = ++this.asked;
    if (!words) {
      this.showPeople(imPeople.filter(person => person.is_active), say('Type a name', 'اكتب الاسم'));
      return;
    }
    $('caPopSaid').innerHTML = safeHtml`<span class="ux-loading">${T.loading}</span>`;
    try {
      const { instructors = [] } = await imApi(`/ops/instructors/list/?${new URLSearchParams({ q: words, picker: '1' })}`);
      if (asked === this.asked) this.showPeople(instructors, T.noMatch);
    } catch (error) {
      if (asked === this.asked) this.showPeople([], error.message);
    }
  },

  showPeople(people, none) {
    const keys = this.picker.how === 'bulk' ? [...this.ticked] : [this.picker.key];
    const has = keys.length > 1 ? say('Has these courses', 'لديه هذه المقررات') : say('Has this course', 'لديه هذا المقرر');
    const lists = keys.map(key => this.teachersOf(this.courseOf(key)).map(one => one.id));
    $('caPopSaid').textContent = people.length ? '' : none;
    $('caPopResults').innerHTML = safeHtml`${people.map((person, i) => {
      const here = lists.every(ids => ids.includes(person.id));
      return safeHtml`<div class="ca-pop-opt" role="option" id="caPopOpt${i}" data-id="${person.id}" aria-selected="false" aria-disabled="${String(here)}"><bdi>${person.full_name}</bdi><span>${here ? has : imDept(person)}</span></div>`;
    })}`;
    $('caPopResults').scrollTop = 0;
    this.mark(null);
  },

  options: () => [...document.querySelectorAll('#caPopResults .ca-pop-opt[aria-disabled="false"]')],
  mark(option) {
    for (const one of document.querySelectorAll('#caPopResults .ca-pop-opt')) one.setAttribute('aria-selected', String(one === option));
    if (option) $('caPopSearch').setAttribute('aria-activedescendant', option.id);
    else $('caPopSearch').removeAttribute('aria-activedescendant');
    option?.scrollIntoView?.({ block: 'nearest' });
  },

  keyInPicker(event) {
    const options = this.options(), marked = options.findIndex(one => one.getAttribute('aria-selected') === 'true');
    const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
    if (step && options.length) {
      event.preventDefault();
      this.mark(options[marked === -1 ? (step === 1 ? 0 : options.length - 1) : (marked + step + options.length) % options.length]);
    } else if (event.key === 'Enter') {
      event.preventDefault();
      // The one that is marked, or the only one there is: never the first of several.
      const chosen = options[marked] || (options.length === 1 && options[0]);
      if (chosen) this.choose(Number(chosen.dataset.id));
    }
  },

  choose(id) {
    const { how, key, old, selector } = this.picker;
    if (how === 'bulk') return this.assignTicked(id);
    this.closePicker();
    return this.saveTeachers(key, list => {
      if (list.some(one => one.id === id)) return null;   // chosen already: nothing to add
      if (how === 'add') return [...list, { id, max_sections: null }];
      // The line keeps its limit, as it stands on the screen.
      return list.some(one => one.id === old) ? list.map(one => (one.id === old ? { ...one, id } : one)) : null;
    }, { selector: `[data-ca-who="${id}"]`, from: selector });
  },

  // ── saved as it is chosen ──
  /* The instructors of a course, as a save takes them. */
  listOf(course) {
    return this.teachersOf(course).map(one => ({ id: one.id, max_sections: Number.isInteger(one.max_sections) ? one.max_sections : null }));
  },
  /* Saves the instructors of some courses ([course, its list]), all of them or none. `seen` says which
     list was changed here: nothing is saved when somebody else has saved another one meanwhile. */
  postLists(lists) {
    return imApi('/ops/instructors/course-assignments/set/', {
      section: this.side,
      lists: lists.map(([course, instructors]) => ({ course: course.course, students_of: course.students_of, seen: course.version, instructors })),
    });
  },

  /* Changes the whole list of a course's instructors (its order stays: the first is the primary).
     `build` gets the list as it stands WHEN THIS RUNS, after every earlier save and its refresh, and
     returns the one to save, or null for no change. An empty one is the course without anybody. */
  saveTeachers(key, build, { selector, from = selector }) {
    const { department, side } = this, stored = { discardTyped: { key, selector } };
    return this.enqueue(async () => {
      if (department !== this.department || side !== this.side) return;
      // Never from a list that failed to refresh: it may lack an earlier save, and saving it would
      // undo that save.
      if (this.stale) {
        await this.loadCourses({ quiet: true });   // says itself that it failed
        if (this.stale) { this.renderTable(stored); return; }
      }
      const course = this.courseOf(key);
      const list = course && build(this.listOf(course));
      if (!list) return;
      try {
        await this.postLists([[course, list]]);
      } catch (error) {
        notify.error(error.message);
        this.renderTable(stored);   // what the server still holds
        if (error.code === 'STALE') await this.loadCourses({ quiet: true });   // the list of somebody else
        return;
      }
      notify.success(T.saved);
      this.kept.add(key);
      this.pendingFocus = { key, selector, from };
      imChanged();
      await this.loadCourses({ quiet: true });   // before the next save
    });
  },

  saveLimit(field) {
    const { course: key } = field.closest('tr').dataset, id = Number(field.dataset.caLimit), typed = field.value.trim();
    const selector = `[data-ca-limit="${id}"]`;
    // A number field gives '' for what it cannot read ("2e", "-"): a mistake, and never "no limit".
    const unread = Boolean(field.validity?.badInput), limit = typed ? Number(typed) : null;
    if (unread || (typed && !(/^\d+$/.test(typed) && limit >= 1 && limit <= 99))) {
      notify.error(say('Max sections: enter a whole number from 1 to 99, or leave it blank', 'حد الشعب: أدخل عددًا صحيحًا من 1 إلى 99، أو اتركه فارغًا'));
      this.renderTable({ discardTyped: { key, selector } });
      return null;
    }
    return this.saveTeachers(key, list => {
      const now = list.find(one => one.id === id);
      return !now || now.max_sections === limit ? null : list.map(one => (one.id === id ? { ...one, max_sections: limit } : one));
    }, { selector });
  },

  removeTeacher(key, id) {
    return this.saveTeachers(key, list => (list.some(one => one.id === id) ? list.filter(one => one.id !== id) : null),
      { selector: '[data-ca-who], [data-ca-assign]', from: `[data-ca-who="${id}"]` });
  },
  /* `from`: what was pressed for it in the row. */
  removeAll(key, from) {
    return this.saveTeachers(key, list => (list.length ? [] : null), { selector: '[data-ca-assign]', from });
  },

  /* One more instructor for all that are ticked, in one save. Who teaches them already stays. */
  assignTicked(id) {
    const { department, side } = this, keys = [...this.ticked];
    this.closePicker();
    return this.enqueue(async () => {
      // From the lists as they are by now, as any other save.
      if (this.stale) await this.loadCourses({ quiet: true });
      if (this.stale || department !== this.department || side !== this.side) return;
      const lists = this.courses.filter(course => keys.includes(course.key)).map(course => [course, this.listOf(course)])
        .filter(([, list]) => !list.some(one => one.id === id)).map(([course, list]) => [course, [...list, { id, max_sections: null }]]);
      try {
        if (lists.length) await this.postLists(lists);
      } catch (error) {
        notify.error(error.message);
        if (error.code === 'STALE') await this.loadCourses({ quiet: true });
        return;
      }
      if (lists.length) notify.success(say(`Added to ${lists.length} course${lists.length === 1 ? '' : 's'}`, `أُضيف إلى المقررات: ${lists.length}`));
      else notify.warning(say('Has these courses already', 'لديه هذه المقررات من قبل'));
      // What was done is seen in their rows; they are not ticked any more.
      for (const key of keys) { this.ticked.delete(key); this.kept.add(key); }
      this.pendingFocus = { key: keys[0], selector: `[data-ca-who="${id}"]`, from: '' };
      if (lists.length) imChanged();
      await this.loadCourses({ quiet: true });
    });
  },
};

// ── What is pressed and typed ─────────────────────────────────
for (const button of document.querySelectorAll('#imTabs [data-im-tab]')) button.addEventListener('click', () => imSwitchTab(button.dataset.imTab));
for (const button of document.querySelectorAll('[data-im-again]')) {
  button.addEventListener('click', () => {
    if (button.dataset.imAgain === 'assignments') ca.loadCourses();
    else if (button.dataset.imAgain === 'roster') imReadRoster();
    else imReadLoad();
  });
}

/* The department that is chosen; with one there is nothing to choose. */
const caDepartment = () => IM_DEPARTMENTS.find(one => one.code === $('caDepartment')?.value) || IM_DEPARTMENTS[0];
/* Its programs: with one of them chosen its courses alone are shown. */
function caDrawPrograms() {
  const { programmes = [] } = caDepartment() || {};
  $('caProgram').innerHTML = safeHtml`<option value="">${say('All programs', 'كل البرامج')}</option>${programmes.map(code => safeHtml`<option value="${code}">${code}</option>`)}`;
  $('caProgram').hidden = programmes.length < 2;
}
/* The side that is chosen. One whose instructors the roles do not show in this department cannot be:
   the other one is then. */
function caSideChosen() {
  const seen = caDepartment()?.sides || ['M', 'F'];
  const sides = [...document.querySelectorAll('input[name="caSection"]')];
  for (const one of sides) one.disabled = !seen.includes(one.value);
  const open = sides.filter(one => !one.disabled);
  if (open.length && !open.some(one => one.checked)) open[0].checked = true;
  return sides.find(one => one.checked).value;
}
const caShowChosen = () => ca.showList(caDepartment()?.code || '', caSideChosen());
$('caDepartment')?.addEventListener('change', () => { caDrawPrograms(); caShowChosen(); });
$('caSection').addEventListener('change', caShowChosen);
$('caProgram').addEventListener('change', () => ca.showProgram($('caProgram').value));
$('caSearch').addEventListener('input', () => { imShowList(); ca.kept.clear(); ca.filterCourses(); });
$('caOnlyNobody').addEventListener('change', () => { ca.kept.clear(); ca.filterCourses(); });

$('imInstructorSearch').addEventListener('input', () => { imShowList(); if (imTab === 'roster') imDrawRoster(); else imDrawLoad(); });
$('imIncludeInactive').addEventListener('change', imDrawRoster);
$('imRefresh').addEventListener('click', () => imReadRoster());
$('imCreateInstructor')?.addEventListener('click', () => imOpenForm(null, () => $('imCreateInstructor')));

/* A row opens its person; what stands in the row does its own work. */
for (const table of [$('imInstructorTable'), $('imLoadTable'), $('caTable')]) {
  table.tBodies[0].addEventListener('click', event => {
    const rules = event.target.closest('[data-im-rules]');
    if (rules) {
      const id = Number(rules.dataset.imRules);
      imOpenTimeRules(id, () => document.querySelector(`[data-im-rules="${id}"]`));
      return;
    }
    const name = event.target.closest('[data-im-open]');
    if (!name && (event.target.closest('button, input, label') || String(window.getSelection?.() || ''))) return;
    const row = event.target.closest('tr'), id = Number(name ? name.dataset.imOpen : row?.dataset.imPerson);
    if (!id) return;
    const { course } = row.dataset;
    const back = () => [...document.querySelectorAll(`#${table.id} [data-im-open="${id}"]`)].find(one => !course || one.closest('tr').dataset.course === course);
    // A press that no pointer made: the name was opened from the keyboard.
    imOpenSide(id, { back, course, keyboard: Boolean(name) && event.detail === 0 });
  });
}

$('imSideClose').addEventListener('click', () => imCloseSide());
$('imSideBack').addEventListener('click', () => imCloseSide());
$('imSide').addEventListener('keydown', event => { if (event.key === 'Escape' && !event.defaultPrevented) imCloseSide(); });
$('imSideEdit').addEventListener('click', () => imOpenForm(imPersonOf(imSide.id), () => $('imSideEdit')));
$('imSideRules').addEventListener('click', () => imOpenTimeRules(imSide.id, () => $('imSideRules')));
$('imSideActive').addEventListener('click', () => imSetActive(imPersonOf(imSide.id)));

// The form of a person is sent by its button, or by Enter in a field.
$('imInstructorForm').addEventListener('submit', event => {
  event.preventDefault();
  imSaveForm();
});

$('caTable').tBodies[0].addEventListener('click', event => {
  const control = event.target.closest('[data-ca-who], [data-ca-assign], [data-ca-clear]');
  if (!control) return;
  const { course: key } = control.closest('tr').dataset, old = Number(control.dataset.caWho);
  if (control.matches('[data-ca-clear]')) ca.removeAll(key, '[data-ca-clear]');
  else if (old) ca.pressed(control, 'replace', { key, old });
  else ca.pressed(control, 'add', { key });
});
$('caTable').tBodies[0].addEventListener('change', event => {
  if (event.target.matches('[data-ca-limit]')) ca.saveLimit(event.target);
  else if (event.target.matches('[data-ca-tick]')) ca.tick(event.target.closest('tr').dataset.course, event.target.checked);
});
CA_ALL.addEventListener('change', event => ca.tickAll(event.target.checked));
$('caBulkAssign').addEventListener('click', event => ca.pressed(event.currentTarget, 'bulk'));

const pop = $('caPop'), search = $('caPopSearch');
search.addEventListener('input', () => {
  clearTimeout(ca.typing);
  ca.typing = setTimeout(() => ca.search(search.value), search.value.trim() ? 300 : 0);
});
search.addEventListener('keydown', event => ca.keyInPicker(event));
// A press on the list leaves the keyboard in the field.
$('caPopResults').addEventListener('mousedown', event => event.preventDefault());
$('caPopResults').addEventListener('click', event => {
  const option = event.target.closest('.ca-pop-opt[aria-disabled="false"]');
  if (option) ca.choose(Number(option.dataset.id));
});
$('caPopClose').addEventListener('click', () => ca.closePicker());
$('caPopRemove').addEventListener('click', () => {
  const { key, old } = ca.picker;
  ca.closePicker();
  ca.removeTeacher(key, old);
});
$('caPopRemoveAll').addEventListener('click', () => {
  const { key, selector } = ca.picker;
  ca.closePicker();
  ca.removeAll(key, selector);
});
$('caPopDetails').addEventListener('click', () => {
  const { key, old, selector } = ca.picker;
  ca.closePicker({ focus: false });
  imOpenSide(old, { back: () => ca.controlOf(key, selector), course: key, keyboard: true });
});
pop.addEventListener('keydown', event => {
  if (event.key !== 'Escape') return;
  event.preventDefault();
  ca.closePicker();
});
// It goes with the keyboard, a press elsewhere, and the row it stands beside.
const elsewhere = to => ca.picker && to && !pop.contains(to) && !ca.trigger()?.contains(to);
pop.addEventListener('focusout', event => { if (elsewhere(event.relatedTarget)) ca.closePicker({ focus: false }); });
document.addEventListener('pointerdown', event => { if (elsewhere(event.target)) ca.closePicker({ focus: false }); });
// Where a finger types, it stands beside no row, and the keyboard that opens for it can move the page.
const atTheTop = () => Boolean(window.matchMedia?.('(max-width: 768px), (pointer: coarse)').matches);
window.addEventListener('scroll', () => { if (ca.picker && !atTheTop() && ca.hasMoved()) ca.closePicker(); }, true);
let width = window.innerWidth;
window.addEventListener('resize', () => {
  // The keyboard of a phone changes the height alone.
  if (ca.picker && window.innerWidth !== width) ca.closePicker();
  width = window.innerWidth;
});
/* How much of the screen that keyboard leaves. Two fingers that enlarge the page leave as much as before. */
window.visualViewport?.addEventListener('resize', () => {
  const { height, scale } = window.visualViewport;
  pop.style.setProperty('--seen', `${Math.round(height * scale)}px`);
});

/* "/" goes to the search of the list that is shown. */
document.addEventListener('keydown', event => {
  if (event.key !== '/' || event.ctrlKey || event.metaKey || event.altKey || event.defaultPrevented) return;
  if (event.target.closest('input, textarea, select, [contenteditable], dialog, .ca-pop')) return;
  event.preventDefault();
  const field = imTab === 'assignments' ? $('caSearch') : $('imInstructorSearch');
  field.focus();
  field.select();
});

caDrawPrograms();
Object.assign(ca, { department: caDepartment()?.code || '', side: caSideChosen() });
ca.loadCourses();
imReadRoster();
