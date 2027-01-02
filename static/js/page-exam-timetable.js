/*
 * Exam Timetable Builder — client-side logic.
 *
 * Flow:
 *   1. Page load     → fetch filter chips (programs, sections) + history
 *   2. Load courses  → POST filters → render a searchable course selection list
 *   3. Build         → POST config → render KPI cards, schedule grid, conflict matrix
 *   4. Interact      → move exams, pin explicitly, check changes, open KPI details
 *   5. History       → load/delete saved runs
 *
 * Global state:
 *   _coursesLoaded   – whether the course preview is populated
 *   _pinnedCourses   – course identity → fixed exam time and course metadata
 *   _linkedExams     – courses examined as one exam, each member by identity
 *   _currentRunId    – ID of the currently viewed run (for export link)
 *   _drillData       – {overload: [], heavy: [], ...} detail records for KPI drilldown;
 *                      null for a detail the loaded run never recorded
 *   _programCourses  – {programName: Set(course_codes)} for filtering by program
 */
const IS_AR = LANGUAGE_CODE === 'ar';
const CAN_DELETE_EXAM_TIMETABLE = document.querySelector('[data-exam-builder]')?.dataset.canDeleteExamTimetable === 'true';
// Lock and unlock buttons are for whoever may Save a timetable; anyone else
// sees which days and periods are locked, and no buttons.
const CAN_EDIT_EXAM_TIMETABLE = document.querySelector('[data-exam-builder]')?.dataset.canEditExamTimetable === 'true';
const T = {
  building:   IS_AR ? 'جارٍ بناء الجدول...' : 'Building timetable...',
  done:       IS_AR ? 'تم بناء الجدول بنجاح.' : 'Timetable built successfully.',
  error:      IS_AR ? 'خطأ' : 'Error',
  fillAll:    IS_AR ? 'سمِّ الجدول لبنائه.' : 'Name the timetable to build it.',
  invalidDays: IS_AR ? 'عدد أيام الاختبارات يجب أن يكون عدداً صحيحاً من 1 إلى 60.' : 'Exam days must be a whole number from 1 to 60.',
  invalidMax: IS_AR ? 'الحد اليومي يجب أن يكون عدداً صحيحاً من 1 إلى 10.' : 'The daily exam target must be a whole number from 1 to 10.',
  invalidTime: IS_AR ? 'أدخل وقتاً من 00:00 إلى 23:59، مثل 16 أو 16:30.' : 'Enter a time from 00:00 to 23:59, such as 16 or 16:30.',
  incompletePeriod: IS_AR ? 'أكمل وقت البداية والنهاية لإتاحة هذه الفترة للتثبيت.' : 'Enter both start and end times to make this period available for pinning.',
  invalidRange: IS_AR ? 'يجب أن تنتهي كل فترة بعد بدايتها في اليوم نفسه.' : 'Each period must end after it starts on the same day.',
  overlapPeriods: IS_AR ? 'لا يمكن أن تتداخل فترات الاختبارات.' : 'Exam periods must not overlap.',
  noPeriods: IS_AR ? 'أضف فترة اختبار واحدة على الأقل.' : 'Add at least one exam period.',
  noPrograms: IS_AR ? 'اختر برنامجاً واحداً على الأقل.' : 'Select at least one program.',
  noSections: IS_AR ? 'اختر فئة طلاب واحدة على الأقل.' : 'Select at least one student group.',
  filtersChanged: IS_AR ? 'تغيّرت البرامج أو فئات الطلاب. حمّل المقررات لتحديث القائمة ومراجعة المواعيد الثابتة.' : 'Programs or students changed. Load courses to refresh the list and review the fixed times.',
  pinCourse: IS_AR ? 'تثبيت المقرر' : 'Pin course',
  updatePin: IS_AR ? 'تحديث التثبيت' : 'Update pin',
  choosePinCourse: IS_AR ? 'اختر مقرراً محدداً للاختبار' : 'Choose a selected course',
  chooseOne: IS_AR ? 'اختر' : 'Choose',
  choosePinDay: IS_AR ? 'اختر اليوم' : 'Choose a day',
  choosePinPeriod: IS_AR ? 'اختر الفترة' : 'Choose a period',
  pinNotSelected: IS_AR ? 'أعد تحديد هذا المقرر أو ألغِ تثبيته.' : 'Reselect this course or remove its pin.',
  pinUnavailable: IS_AR ? 'هذا المقرر غير موجود ضمن الفلاتر الحالية. أعد تحميله أو ألغِ تثبيته.' : 'This course is unavailable in the current filters. Reload it or remove its pin.',
  pinSlotUnavailable: IS_AR ? 'هذا الموعد غير موجود في إعدادات الجدول. عدّل التثبيت أو ألغِه.' : 'This time is no longer in the timetable settings. Edit or remove the pin.',
  pinNeedsReview: IS_AR ? 'راجع التثبيتات المعلّمة قبل المتابعة.' : 'Resolve the highlighted pins before continuing.',
  pinNeedsCourses: IS_AR ? 'حمّل المقررات للتحقق من المواعيد المثبتة.' : 'Load courses to check the retained pins.',
  pinSettingsChanged: IS_AR ? 'حمّل المقررات لبناء جدول جديد بهذه الإعدادات. ستبقى المواعيد المثبتة محفوظة للمراجعة.' : 'Load courses to build with these changed settings. Your pins are kept for review.',
  pinEdit: IS_AR ? 'تعديل' : 'Edit',
  pinRemove: IS_AR ? 'إلغاء التثبيت' : 'Unpin',
  pinsReady: IS_AR ? 'سيحافظ البناء على المواعيد المثبتة أدناه.' : 'The builder will keep the pinned times below.',
  pinsEmpty: IS_AR ? 'لا توجد مواعيد مثبتة. سيختار النظام المواعيد لجميع المقررات المحددة.' : 'No fixed times yet. The builder will schedule all selected courses.',
  saveBeforeExport: IS_AR ? 'توجد تغييرات غير محفوظة. احفظ التغييرات أو حسّن الجدول قبل التصدير.' : 'Unsaved changes. Save changes or Optimize before exporting.',
  exportReady: IS_AR ? 'تحميل جدول الاختبارات المحفوظ كملف إكسل' : 'Download the saved exam timetable as Excel',
  noHistory:  IS_AR ? 'لا توجد عمليات سابقة.' : 'No previous runs.',
  reqFailed:  IS_AR ? 'فشل الطلب' : 'Request failed',
  loadingRun: IS_AR ? 'جارٍ تحميل النتائج...' : 'Loading results...',
  sameSlot:   IS_AR ? 'الطالب {sid} لديه {n} اختبارات في نفس الفترة #{slot}: {courses}' : 'Student {sid} has {n} exams in same slot #{slot}: {courses}',
  overflow:   IS_AR ? 'فترة إضافية (تجاوز)' : 'Overflow slot',
  bucketViol: IS_AR ? 'مجموعة {prog}/فصل{term}: {courses} في نفس اليوم ({day})' : 'Bucket {prog}/Term{term}: {courses} on same day ({day})',
  infeasible: IS_AR ? 'الجدول غير ممكن! المجموعات التالية تحتوي مقررات أكثر من الأيام المتاحة:' : 'Infeasible schedule! The following buckets have more courses than available days:',
  infeasItem: IS_AR ? '{prog}/فصل{term}: {size} مقررات > {days} أيام ({courses})' : '{prog}/Term{term}: {size} courses > {days} days ({courses})',
  loadCourses:    IS_AR ? 'تحميل المقررات' : 'Load courses',
  loadAgain:      IS_AR ? 'تحميل من جديد' : 'Load again',
  loadingCourses: IS_AR ? 'جارٍ تحميل المقررات…' : 'Loading courses…',
  coursesLoaded:  n => (IS_AR ? `حُمّل ${arabicCount(n, AR_RUN_COURSES)}. اختر المقررات ثم ابنِ الجدول.` : `${n} ${n === 1 ? 'course' : 'courses'} loaded. Choose the courses, then build the timetable.`),
  noCourses:      IS_AR ? 'لا توجد تسجيلات فعلية في الجداول الدراسية المستوردة ضمن الفلاتر المحددة. راجع بيانات الجداول ثم أعد تحميل المقررات.' : 'No actual enrollments from imported student timetables match these filters. Review the timetable imports, then load courses again.',
  selectAll:      IS_AR ? 'تحديد الكل' : 'Select all',
  deselectAll:    IS_AR ? 'إلغاء تحديد الكل' : 'Deselect all',
  selectComputer: IS_AR ? 'الحاسوبية فقط' : 'Only computer courses',
  selectGeneral:  IS_AR ? 'العامة فقط' : 'Only general courses',
  selectOnline:   IS_AR ? 'تحديد الإلكترونية' : 'Select online',
  deselectOnline: IS_AR ? 'إلغاء تحديد الإلكترونية' : 'Deselect online',
  loadFirst:      IS_AR ? 'يرجى تحميل المقررات أولاً.' : 'Please load courses first.',
  noSelected:     IS_AR ? 'يرجى اختيار مقرر واحد على الأقل.' : 'Please select at least one course.',
  loadedRunAction: IS_AR ? 'لتعديله استخدم «حفظ التغييرات» أو «تحسين» أو «إضافة مقررات».' : 'Save changes, Improve and Add courses change it.',
  savingLoaded:   IS_AR ? 'جارٍ حفظ التغييرات...' : 'Saving loaded-run changes...',
  optimizing:     IS_AR ? 'جارٍ تحسين الجدول المحمّل...' : 'Optimizing from loaded run...',
  optimized:      IS_AR ? 'تم حفظ الجدول المحسّن.' : 'Optimized run saved.',
  timetableSaved: IS_AR ? 'تم حفظ الجدول.' : 'Timetable saved.',
  repairing:      IS_AR ? 'جارٍ إصلاح الجدول بأقل تغيير...' : 'Repairing with the fewest moves...',
  repaired:       IS_AR ? 'تم حفظ الجدول بعد الإصلاح.' : 'Repaired run saved.',
  optimizeNoBetter: IS_AR ? 'لم يُعثر على جدول أفضل، فلم يُحفظ شيء.' : 'No better timetable was found, so nothing was saved.',
  repairUnchanged: IS_AR ? 'لم يُنقل أي اختبار، فلم يُحفظ شيء.' : 'No exam was moved, so nothing was saved.',
  savedChanges:   IS_AR ? 'حُفظت التغييرات في هذا الجدول.' : 'Changes saved to this timetable.',
  addingCourses:  IS_AR ? 'جارٍ إضافة المقررات…' : 'Adding courses…',
  coursesAdded:   IS_AR ? 'أُضيفت المقررات وحُفظت النتيجة جدولاً جديداً.' : 'Courses added. Saved as a new timetable.',
  coursesSavedNotAll: IS_AR ? 'حُفظت النتيجة جدولاً جديداً، وبقي بعض المقررات المضافة دون موعد. راجع التقرير.' : 'Saved as a new timetable. Not every course could be placed: see the report.',
  students:       IS_AR ? 'طلاب' : 'students',
  noConflicts:    IS_AR ? 'لا توجد تعارضات.' : 'No conflicts.',
  pinCount:       n => (IS_AR
    ? arabicCount(n, { one: 'مقرر مثبت واحد', two: 'مقرران مثبتان', few: '{n} مقررات مثبتة', many: '{n} مقرراً مثبتاً', other: '{n} مقرر مثبت' })
    : `${n} ${n === 1 ? 'course' : 'courses'} pinned`),
  deleteRun:      IS_AR ? 'حذف هذا السجل؟' : 'Delete this run?',
  deleteRunBody:  IS_AR ? '<p>سيتم حذف هذا السجل نهائياً ولا يمكن التراجع.</p>' : '<p>This run will be permanently deleted. This cannot be undone.</p>',
  deleteConfirm:  IS_AR ? 'حذف نهائياً' : 'Delete permanently',
  deleted:        IS_AR ? 'تم حذف السجل.' : 'Run deleted.',
  deleteFailed:   IS_AR ? 'فشل حذف السجل.' : 'Failed to delete run.',
  showingRuns:    IS_AR ? '{from}-{to} من {total}' : '{from}-{to} of {total}',
};

const CSRF = document.querySelector('[name=csrfmiddlewaretoken]')?.value
  || 'djCsrfToken';

const $ = id => document.getElementById(id);

/* ── What stands under the bar ── */
// One thing at a time (main[data-view]): the setup, the board or the conflict
// matrix. With no timetable open there is only the setup, and no tabs.
const EXAM_VIEW_TABS = { board: 'examTimetableTab', matrix: 'examMatrixTab', setup: 'examSetupTab' };
const examPage = document.querySelector('[data-exam-builder]');
const examView = () => examPage.dataset.view;

function showExamView(view) {
  const open = !$('etResults').classList.contains('d-none');
  const shown = open ? view : 'setup';
  examPage.dataset.view = shown;
  examPage.dataset.run = open ? 'open' : 'none';
  $('examTabLine').hidden = !open;
  $('examSetupDetails').hidden = shown !== 'setup';
  $('etResults').hidden = shown === 'setup';
  $('examScheduleWorkspace').hidden = shown !== 'board';
  $('matrixPanel').hidden = shown !== 'matrix';
  for (const [name, id] of Object.entries(EXAM_VIEW_TABS)) {
    if (name === shown) $(id).setAttribute('aria-current', 'page');
    else $(id).removeAttribute('aria-current');
  }
  // The setup's foot goes with it: the other views end with the room for "Back to top".
  $('examBuildPanel').querySelector('.pane-foot').hidden = shown !== 'setup';
  if (shown === 'setup') scheduleSetupRender();
}

// Where the keyboard goes when what held it is gone: the open view itself.
function focusExamView() {
  const target = $(examView() === 'setup' ? 'examSetupDetails' : 'examEditHeading');
  target.setAttribute('tabindex', '-1');
  target.focus({ preventScroll: true });
}

// A tab is a link to its view of the open timetable: followed in place, unless
// it is asked for in a tab or window of its own.
document.querySelector('.et-views')?.addEventListener('click', event => {
  const view = Object.keys(EXAM_VIEW_TABS).find(name => EXAM_VIEW_TABS[name] === event.target.closest('a')?.id);
  if (!view || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
  event.preventDefault();
  showExamView(view);
  if (view === 'setup') ensureOutsideCourses();
});

// "/" goes to the search of the open view, unless something is being typed.
document.addEventListener('keydown', event => {
  if (event.key !== '/' || event.ctrlKey || event.metaKey || event.altKey || event.defaultPrevented) return;
  if (event.target.closest?.('input, textarea, select, [contenteditable]') || document.querySelector('dialog[open]')) return;
  const search = { board: $('schedFilter'), setup: $('courseSearch') }[examView()];
  if (!search || search.closest('[hidden]')) return;
  event.preventDefault();
  search.focus();
  search.select();
});

// Preserve this tab's draft when an API request reaches a login/error page.
// This page decodes responses itself, so its handlers keep the structured Save
// rejection codes.
async function readExamResponse(response) {
  const finalPath = response.url ? new URL(response.url, window.location.href).pathname : '';
  const kind = response.status === 401 || (response.redirected && /\/login\/?$/.test(finalPath)) ? 'auth' : null;
  if (kind) {
    const error = new Error(IS_AR ? 'انتهت جلسة تسجيل الدخول. سجّل الدخول في تبويب جديد ثم أعد المحاولة. تغييراتك محفوظة في هذا التبويب.' : 'Your session expired. Sign in in a new tab, then retry. Your changes remain in this tab.');
    error.examRequestKind = kind;
    throw error;
  }
  if (response.status === 429) {
    // The server sends Retry-After; without it the registrar saw an untranslated
    // "Rate limit exceeded" and no idea how long to wait.
    const wait = Math.max(0, Math.ceil(Number(response.headers?.get('Retry-After')) || 0));
    const error = new Error(IS_AR
      ? `طلبات كثيرة على الجدول في وقت قصير. ${wait ? `انتظر ${arabicCount(wait, AR_SECONDS)}` : 'انتظر قليلاً'} ثم أعد المحاولة. تغييراتك باقية في هذا التبويب.`
      : `Too many timetable actions in a short time. ${wait ? `Wait ${wait} second${wait === 1 ? '' : 's'}` : 'Wait a moment'}, then retry. Your changes remain in this tab.`);
    error.examRequestKind = 'throttled';
    throw error;
  }
  let data;
  try {
    const contentType = response.headers?.get('content-type') || '';
    if (contentType && !/\bjson\b/i.test(contentType)) throw new Error('non-json');
    data = await response.json();
    if (!data || typeof data !== 'object' || Array.isArray(data)) throw new Error('invalid-json');
  } catch (_) {
    const error = new Error(response.status === 403
      ? (IS_AR ? 'تعذر التحقق من الجلسة أو رمز الأمان. سجّل الدخول مجدداً ثم أعد المحاولة. تغييراتك باقية في هذا التبويب.' : 'Your session or security token could not be verified. Sign in again, then retry. Your changes remain in this tab.')
      : (IS_AR ? 'أعاد الخادم استجابة غير متوقعة. أعد المحاولة. لم تُستبدل مسودتك.' : 'The server returned an unexpected response. Retry the request. Your draft has not been replaced.'));
    error.examRequestKind = response.status === 403 ? 'auth' : 'server';
    throw error;
  }
  return data;
}

// The buckets that make a Build infeasible, one line each.
function infeasibleItems(violations) {
  return violations.map(v => T.infeasItem
    .replace('{prog}', v.program)
    .replace('{term}', v.programme_term)
    .replace('{size}', v.bucket_size)
    .replace('{days}', v.num_days)
    .replace('{courses}', (v.courses || []).join(', ')));
}

function examResponseError(data) {
  const code = data.code || data.error_code;
  if (code === 'run_not_copyable') return new Error(IS_AR
    ? 'لا يمكن فتح هذا الجدول المحفوظ بإصدار التطبيق الحالي، لذا لا يمكن إنشاء نسخة قابلة للتعديل منه.'
    : data.error || 'This saved timetable cannot be opened by this application version and cannot be copied for editing.');
  if (code === 'enrollment_source_changed') {
    const error = new Error(IS_AR ? 'تغيّر مصدر تسجيلات الاختبارات. حمّل المقررات من الجداول الدراسية المستوردة وأعد البناء. لم تتغير مسودتك.' : 'The exam enrollment source has changed. Load courses from imported student timetables and rebuild. Your draft is unchanged.');
    error.examRequestKind = 'enrollment-source-changed';
    return error;
  }
  if (code === 'job_in_progress') {
    const holder = data.active_job || {};
    const started = holder.status !== 'queued';
    const refused = new Error(holder.mine ? JOB_TEXT.mineRunning(started) : JOB_TEXT.othersRunning(holder.owner || '', started));
    refused.examInfo = true;
    return refused;
  }
  if (code === 'solver_busy') {
    // Not an error: the solver is someone else's for now.
    const busy = new Error(JOB_TEXT.solverBusy(data.holder));
    busy.examRequestKind = 'solver-busy';
    busy.examInfo = true;
    busy.examHolder = data.holder || null;
    return busy;
  }
  if (code === 'save_target_changed') return new Error(JOB_TEXT.saveTargetChanged);
  if (code === 'save_target_gone') return new Error(JOB_TEXT.saveTargetGone);
  if (code === 'save_term_changed') return new Error(JOB_TEXT.saveTermChanged);
  if (code === 'exam_term_unknown') {
    const unknown = new Error(JOB_TEXT.termUnknown);
    unknown.examRequestKind = 'term-unknown';
    return unknown;
  }
  if (code === 'job_not_started') return new Error(JOB_TEXT.notStarted);
  if (code === 'job_not_found') return new Error(JOB_TEXT.jobNotFound);
  if (code === 'run_deleted' || code === 'run_not_found') {
    // Worded for wherever an error is shown - beside another timetable, too;
    // JOB_TEXT.runDeleted is the panel's own sentence.
    const gone = new Error(code === 'run_not_found' ? JOB_TEXT.openedGone : JOB_TEXT.savedGone);
    gone.examRunGone = true;
    return gone;
  }
  if (typeof code === 'string' && code.startsWith('job_')) return new Error(JOB_TEXT.noResult);
  if (typeof code === 'string' && code.startsWith('linked_exams')) return linkedExamsRefusal(code, data.field);
  if (typeof code === 'string' && code.startsWith('exam_locks')) return examLocksRefusal(data);
  if (typeof code === 'string' && code.startsWith('add_courses')) return addCoursesRefusal(data);
  if (code !== 'courses_unavailable') return new Error(data.error || T.reqFailed);
  const unavailable = Array.isArray(data.unavailable_courses) ? data.unavailable_courses.map(String).join(', ') : '';
  // Load courses lists the running term's courses: no help to a timetable of another one.
  const message = ofAnotherTerm(data)
    ? (IS_AR
      ? `يتضمن هذا الجدول مقررات دون تسجيلات فعلية للفصل ${isolateLtr(data.exam_term)} في الجداول الدراسية المستوردة. لم تتغير مسودتك.`
      : `This timetable includes courses without actual enrollments of term ${data.exam_term} in imported student timetables. Your draft is unchanged.`)
    : (IS_AR
      ? 'يتضمن التحديد مقررات دون تسجيلات فعلية في الجداول الدراسية المستوردة. حمّل المقررات لمراجعة القائمة الحالية وإعادة البناء. لم تتغير مسودتك.'
      : 'This selection includes courses without actual enrollments in imported student timetables. Load courses to review the current list and rebuild. Your draft is unchanged.');
  const error = new Error(message + (unavailable ? (IS_AR ? ' المقررات غير المتاحة: ' : ' Unavailable courses: ') + unavailable : ''));
  error.examRequestKind = 'courses-unavailable';
  error.examOtherTerm = ofAnotherTerm(data);
  return error;
}

function reviewExamCourseSource() {
  if (_builderBusy) return;
  showExamView('setup');
  $('loadCoursesBtn').focus({ preventScroll: true });
  $('examEnrollmentSource').scrollIntoView({ block: 'center', behavior: 'smooth' });
}

const shownExamRequestErrors = new WeakSet();
// The way on from a note: a button after its words; on a phone the whole note is pressed.
function noteWayOn(element, words) {
  element.className = 'btn btn-sm btn-outline-secondary et-source-review-action';
  element.innerHTML = String(safeHtml`<span>${words}</span>${uiIcon('chevron-forward', 16)}`);
  return element;
}

function showExamRequestError(error, source) {
  if (error && typeof error === 'object') {
    source = error.examRequestSource || source;
    error.examRequestSource = source;
  }
  const message = error instanceof TypeError
    ? (IS_AR ? 'تعذر الاتصال بالخادم. تحقق من الاتصال ثم أعد المحاولة. تغييراتك باقية في هذا التبويب.' : 'Could not reach the server. Check your connection and retry. Your changes remain in this tab.')
    : error?.message || T.reqFailed;
  // Shown again beside the link it names, in the builder.
  if (error?.examRequestKind === 'linked-exams') recordLinkError(error);
  if (['courses-unavailable', 'enrollment-source-changed'].includes(error.examRequestKind) && _currentResultData) {
    _sourceCoursesRejected = true;
    if (error.examRequestKind === 'enrollment-source-changed') _sourceRebuildRequired = true;
    _evaluatedInputsChanged = true;
    _evaluatedEditorSignature = null;
    _checkState = 'error';
    _checkError = message;
  }
  const editorVisible = examView() !== 'setup';
  for (const id of ['examRequestError', 'examEditorRequestError']) {
    const banner = $(id);
    if (!banner) continue;
    banner.hidden = false;
    banner.setAttribute('role', (id === 'examEditorRequestError') === editorVisible ? 'alert' : 'note');
    banner.dataset.errorSource = source;
    banner.dataset.errorKind = error.examRequestKind || 'request';
    const words = document.createElement('span');
    words.className = 'page-note-words';
    words.textContent = message;
    banner.replaceChildren(words);
    if (error.examRequestKind === 'auth') {
      const link = document.createElement('a');
      const destination = new URL('/login/', window.location.origin);
      destination.searchParams.set('next', window.location.pathname + window.location.search);
      link.href = destination.href;
      link.target = '_blank';
      link.rel = 'noopener';
      banner.append(' ', noteWayOn(link, IS_AR ? 'تسجيل الدخول في تبويب جديد' : 'Sign in in a new tab'));
    } else if (['courses-unavailable', 'enrollment-source-changed'].includes(error.examRequestKind) && !error.examOtherTerm) {
      const button = document.createElement('button');
      button.type = 'button';
      button.addEventListener('click', reviewExamCourseSource);
      banner.append(' ', noteWayOn(button, IS_AR ? 'مراجعة مصدر المقررات' : 'Review course source'));
    } else if (error.examRequestKind === 'linked-exams') {
      const button = document.createElement('button');
      button.type = 'button';
      button.addEventListener('click', reviewLinkedExams);
      banner.append(' ', noteWayOn(button, IS_AR ? 'مراجعة الاختبارات المرتبطة' : 'Review linked exams'));
    }
  }
  const trackable = error && typeof error === 'object';
  if (!trackable || !shownExamRequestErrors.has(error)) {
    if (trackable) shownExamRequestErrors.add(error);
    notify.error(T.error, message);
  }
  return message;
}

function clearExamRequestError(source) {
  for (const id of ['examRequestError', 'examEditorRequestError']) {
    const banner = $(id);
    if (banner && banner.dataset.errorSource === source) {
      banner.hidden = true;
      banner.replaceChildren();
    }
  }
}

function clearExamCourseSourceError() {
  _sourceCoursesRejected = false;
  _sourceRebuildRequired = false;
  for (const id of ['examRequestError', 'examEditorRequestError']) {
    const banner = $(id);
    if (['courses-unavailable', 'enrollment-source-changed'].includes(banner?.dataset.errorKind)) {
      banner.hidden = true;
      banner.replaceChildren();
    }
  }
}

/* ── Day label generator ── */
const WORK_DAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu'];
let _loadedRunDaysOverride = null;

function positiveInteger(value, maximum) {
  const raw = String(value).trim();
  const number = /^[0-9]+$/.test(raw) ? Number(raw) : NaN;
  return Number.isInteger(number) && number >= 1 && number <= maximum ? number : null;
}

// The side panel builds the Move dialog's request in the background (section
// 11 of docs/EXAM-TIMETABLE-UI.md). While it does, a problem with the setup is
// kept for the panel to say: nothing is written to the setup's status, no
// section opens, no field takes the keyboard and no editor is drawn again under
// it (the pin editor is skipped; the link editor redraws only rows that changed
// and keeps a focused Unlink).
let _quietProblem = null;
function buildQuietly(build) {
  _quietProblem = '';
  try {
    const value = build();
    return { value, problem: _quietProblem };
  } finally {
    _quietProblem = null;
  }
}

// What a request does, or why it was refused. Always read aloud; seen when it
// asks for something (``shown``) that the summary beside the form does not say.
function setupSays(text, tone = 'info', shown = tone === 'warning') {
  const status = $('etStatus');
  status.textContent = text;
  status.dataset.tone = tone;
  status.dataset.shown = shown ? '1' : '';
  settleSetupStatus();
}

function settleSetupStatus() {
  const status = $('etStatus');
  const plain = text => text.trim().replace(/\.$/, '');
  const said = ['examBuildState', 'examBuildProblem'].some(id => !$(id).hidden && plain($(id).textContent) === plain(status.textContent));
  status.classList.toggle('visually-hidden', !status.textContent || !status.dataset.shown || said);
}

function inputError(message, field) {
  if (_quietProblem !== null) {
    _quietProblem = message;
    return null;
  }
  setupSays(message, 'warning');
  const target = field?.id === 'examPinCourse' ? $('examPinCourseSearch')
    : field?.id === 'examLinkCourse' ? $('examLinkCourseSearch') : field;
  let parent = target?.parentElement;
  while (parent) {
    if (parent.tagName === 'DETAILS') parent.open = true;
    parent = parent.parentElement;
  }
  target?.focus();
  return null;
}

function readExamScope() {
  const programs = getCheckedValues('progList');
  const sections = checkedGroups();
  if (!programs.length) return inputError(T.noPrograms);
  if (!sections.length) return inputError(T.noSections);
  return { programs, sections };
}

// ``label``: a name given elsewhere (the Add courses list names its new
// timetable itself), in place of the setup field's.
function readExamHeader({ label: named = null } = {}) {
  const label = named ?? $('etLabel').value.trim();
  if (!label) return inputError(T.fillAll, $('etLabel'));
  if (positiveInteger($('etNumDays').value, 60) === null) {
    return inputError(T.invalidDays, $('etNumDays'));
  }
  const maxPerDay = positiveInteger($('etMaxPerDay').value, 10);
  if (maxPerDay === null) return inputError(T.invalidMax, $('etMaxPerDay'));
  const days = generateDayLabels();
  if (!days.length) return inputError(T.invalidDays, $('etNumDays'));
  const { periods, errors } = readExamPeriods();
  if (errors.length) return inputError(errors[0].message, errors[0].field);
  return { label, days, periods, maxPerDay };
}

function generateDayLabels() {
  if (_loadedRunDaysOverride) return [..._loadedRunDaysOverride];

  const startDay = $('etStartDay').value;
  const count    = positiveInteger($('etNumDays').value, 60);
  const startIdx = WORK_DAYS.indexOf(startDay);
  if (startIdx === -1 || count === null) return [];

  const days = [];
  let week = 1;
  const needPrefix = count > WORK_DAYS.length;

  for (let i = 0; i < count; i++) {
    const idx = (startIdx + i) % WORK_DAYS.length;
    if (i > 0 && idx === 0) week++;
    days.push(needPrefix ? `W${week}-${WORK_DAYS[idx]}` : WORK_DAYS[idx]);
  }
  return days;
}

// Day labels gain a week prefix after five days. Keep the underlying
// weekday/week identity stable, including a short range crossing Sunday.
function examDayIdentity(day, startDay = $('etStartDay').value) {
  const label = String(day || '');
  const prefixed = /^W([1-9][0-9]*)-(Sun|Mon|Tue|Wed|Thu)$/.exec(label);
  if (prefixed) return `W${Number(prefixed[1])}-${prefixed[2]}`;
  const dayIndex = WORK_DAYS.indexOf(label);
  const startLabel = String(startDay || '');
  const startIndex = WORK_DAYS.indexOf(startLabel.split('-').at(-1));
  if (dayIndex < 0 || startIndex < 0) return `label:${label}`;
  const startWeek = Number(/^W([1-9][0-9]*)-/.exec(startLabel)?.[1] || 1);
  return `W${startWeek + (dayIndex < startIndex ? 1 : 0)}-${label}`;
}

function reconcilePinnedDayLabels() {
  const days = generateDayLabels();
  if (!days.length) return; // Typing a replacement count must not erase identity.
  const labelsByIdentity = new Map(days.map(day => [examDayIdentity(day), day]));
  for (const pin of Object.values(_pinnedCourses)) {
    const label = labelsByIdentity.get(pin.day_identity);
    if (label) pin.day = label;
  }
}

// What is wrong with a number of the calendar, under its fields.
function checkCalendarNumbers() {
  const wrong = [['etNumDays', 60, T.invalidDays], ['etMaxPerDay', 10, T.invalidMax]].filter(([id, maximum]) => {
    const invalid = positiveInteger($(id).value, maximum) === null;
    $(id).setAttribute('aria-invalid', String(invalid));
    return invalid;
  });
  $('etCalendarProblem').textContent = wrong.map(([, , problem]) => problem).join(' ');
}

for (const [id, eventName] of [['etStartDay', 'change'], ['etNumDays', 'input']]) {
  $(id).addEventListener(eventName, () => {
    _loadedRunDaysOverride = null;
    checkCalendarNumbers();
    reconcilePinnedDayLabels();
    renderPinEditor();
  });
}
$('etMaxPerDay').addEventListener('input', checkCalendarNumbers);

/* ── Structured period repeater ── */
function normalizeExamTime(value) {
  const raw = String(value).trim().replace(/[٠-٩۰-۹]/g, digit =>
    String(digit.charCodeAt(0) - (digit >= '۰' ? 0x6f0 : 0x660)));
  const match = /^(\d{1,2})(?::([0-5]\d))?$/.exec(raw);
  if (!match || Number(match[1]) > 23) return null;
  return `${match[1].padStart(2, '0')}:${match[2] || '00'}`;
}

// One parser feeds submission, fixed-time choices, and inline feedback.
function readExamPeriods() {
  const rows = [...$('etPeriodsRepeater').querySelectorAll('.et-period-row')];
  const periods = [], windows = [], errors = [];
  if (!rows.length) errors.push({ message: T.noPeriods, field: $('etAddPeriod') });
  rows.forEach((row, index) => {
    const startField = row.querySelector('.et-period-start');
    const endField = row.querySelector('.et-period-end');
    const start = normalizeExamTime(startField.value);
    const end = normalizeExamTime(endField.value);
    let message = '', field = startField;
    if (!startField.value.trim() || !endField.value.trim()) {
      message = T.incompletePeriod;
      field = !startField.value.trim() ? startField : endField;
    } else if (!start || !end) {
      message = T.invalidTime;
      field = !start ? startField : endField;
    } else if (end <= start) {
      message = T.invalidRange;
      field = endField;
    } else if (windows.some(other => start < other.end && other.start < end)) {
      message = T.overlapPeriods;
    }
    if (message) {
      errors.push({ row, field, message: `${IS_AR ? 'الفترة' : 'Period'} ${index + 1}: ${message}` });
    } else {
      windows.push({ start, end });
      periods.push(`${start}-${end}`);
    }
  });
  return { periods, errors };
}

function renderPeriodFeedback(state = readExamPeriods()) {
  $('etPeriodsRepeater').querySelectorAll('.et-period-row').forEach((row, index) => {
    const error = state.errors.find(item => item.row === row);
    row.querySelector('.et-period-number').textContent = index + 1;
    for (const [selector, name] of [
      ['.et-period-start', IS_AR ? 'البداية' : 'start'],
      ['.et-period-end', IS_AR ? 'النهاية' : 'end'],
    ]) {
      const field = row.querySelector(selector);
      field.setAttribute('aria-label', `${IS_AR ? 'الفترة' : 'Period'} ${index + 1} ${name}`);
      field.setAttribute('aria-describedby', 'etPeriodsHelp etPeriodsFeedback');
      field.setAttribute('aria-invalid', String(error?.field === field));
    }
    const remove = row.querySelector('.et-period-remove');
    const label = IS_AR ? `إزالة الفترة ${index + 1}` : `Remove period ${index + 1}`;
    remove.setAttribute('aria-label', label);
    remove.title = label;
  });
  const feedback = $('etPeriodsFeedback');
  feedback.textContent = state.errors.map(error => error.message).join(' ');
  feedback.classList.toggle('d-none', !state.errors.length);
  return state;
}

function syncPeriodsHidden() {
  $('etPeriods').value = renderPeriodFeedback().periods.join(',');
  renderPinEditor();
  updateLoadedRunActions();
}

function addPeriodRow(startVal, endVal, sync = true) {
  const row = document.createElement('div');
  row.className = 'et-period-row';
  // A time range reads from its start in both languages.
  const field = (part, value) => safeHtml`<input type="text" placeholder="HH:MM" autocomplete="off" class="form-control et-period-${part}" value="${value || ''}">`;
  row.innerHTML = String(safeHtml`<span class="et-period-number" aria-hidden="true"></span><span class="et-period-times" dir="ltr">${field('start', startVal)}<span class="et-period-sep" aria-hidden="true">–</span>${field('end', endVal)}</span><button type="button" class="btn btn-sm btn-icon btn-ghost et-period-remove">${uiIcon('close', 15)}</button>`);
  $('etPeriodsRepeater').appendChild(row);
  if (sync) syncPeriodsHidden();
  return row;
}

function setPeriodRows(periods) {
  const box = $('etPeriodsRepeater');
  box.replaceChildren();
  drawPeriodRows(periods.length ? periods : FIRST_PERIODS);
  syncPeriodsHidden();
}

// A new timetable's day, until the registrar changes it.
const FIRST_PERIODS = ['08:00-10:00', '10:30-12:30', '13:00-15:00'];
function drawPeriodRows(periods) {
  for (const period of periods) {
    const [startVal, endVal] = String(period).split('-').map(s => s.trim());
    addPeriodRow(startVal, endVal, false);
  }
}

/* Delegation keeps new and initial rows on the same interaction path. */
$('etPeriodsRepeater').addEventListener('input', syncPeriodsHidden);
function commitPeriodField(event) {
  if (!event.target.matches('.et-period-start, .et-period-end')) return;
  const normalized = normalizeExamTime(event.target.value);
  if (normalized) event.target.value = normalized;
  syncPeriodsHidden();
}
['change', 'focusout'].forEach(eventName => $('etPeriodsRepeater').addEventListener(eventName, commitPeriodField));
$('etPeriodsRepeater').addEventListener('click', event => {
  const remove = event.target.closest('.et-period-remove');
  if (!remove) return;
  const row = remove.closest('.et-period-row');
  const focusTarget = row.nextElementSibling?.querySelector('input')
    || row.previousElementSibling?.querySelector('input') || $('etAddPeriod');
  row.remove();
  syncPeriodsHidden();
  focusTarget.focus();
});

$('etAddPeriod')?.addEventListener('click', () => addPeriodRow('', '').querySelector('input').focus());
drawPeriodRows(FIRST_PERIODS);
renderPeriodFeedback();

/* ── Whom the timetable is for: a chip for each program, a tick for men and women ── */
function renderChips(containerId, items, countId) {
  const box = $(containerId);
  const people = containerId === 'secList';
  // Men stand first, as on every page.
  const order = value => ['M', 'F'].indexOf(value) + 1 || 9;
  const shown = people ? [...items].sort((a, b) => order(a) - order(b)) : items;
  box.innerHTML = String(!shown.length ? safeHtml`<span class="et-quiet">${IS_AR ? 'لا توجد بيانات' : 'None found'}</span>`
    : safeHtml`${shown.map(value => safeHtml`<label class="${people ? 'tick' : 'chip-toggle'}"><input type="checkbox" value="${value}" checked><span>${people ? SETUP_TEXT.group[value] || value : value}</span></label>`)}`);
  box.querySelectorAll('input').forEach(input => input.addEventListener('change', () => updateChipCount(containerId, countId, shown.length)));
  if (shown.length) updateChipCount(containerId, countId, shown.length);
  else $(countId).textContent = '';
}

function updateChipCount(containerId, countId, total) {
  const checked = $(containerId).querySelectorAll('input:checked').length;
  $(countId).textContent = checked === total
    ? (IS_AR ? `(الكل ${total})` : `(all ${total})`)
    : `(${checked}/${total})`;
}

function getCheckedValues(containerId) {
  return [...$(containerId).querySelectorAll('input:checked')].map(cb => cb.value);
}

// The student groups in the server's order, whatever order they are shown in.
const checkedGroups = () => getCheckedValues('secList').sort();

function escapeAttr(value) {
  return String(value ?? '').replace(/[&<>"']/g, ch => ({
    '&': '&amp;',
    '<': '&lt;',
    '>': '&gt;',
    '"': '&quot;',
    "'": '&#39;',
  }[ch]));
}

function sourceCodeFromDisplay(displayCode, explicitSource) {
  const source = String(explicitSource ?? '').trim();
  if (source) return source;
  return String(displayCode ?? '').replace(/\s+\(\d+\)$/, '');
}

function getCheckedCourseEntries() {
  return [...$('courseList').querySelectorAll('input:checked')].map(cb => ({
    course_code: cb.value,
    source_course_code: cb.dataset.sourceCode || sourceCodeFromDisplay(cb.value),
    course_name: cb.dataset.courseName || '',
    course_identity: cb.dataset.courseIdentity || '',
  }));
}

async function loadFilters() {
  try {
    const res = await fetch('/ops/exam-timetable/filters/', {
      headers: { 'X-CSRFToken': getCsrfToken() || CSRF },
    });
    const data = await readExamResponse(res);
    if (!res.ok || !data.ok) throw examResponseError(data);
    clearExamRequestError('filters');
    // A saved run opened before the chips arrived (a link straight to it)
    // was read with none. Their arrival is not an edit: they take the run's
    // scope, and an unedited run stays unedited.
    const unedited = Boolean(_currentResultData && _savedEditorSignature !== null
      && editorSignature() === _savedEditorSignature && _evaluatedEditorSignature === _savedEditorSignature);
    renderChips('progList', data.programs ?? [], 'progCount');
    renderChips('secList', data.sections ?? [], 'secCount');
    if (_currentResultData?.enrollment_scope) applyScopeChips(_currentResultData.enrollment_scope);
    // The summary was first drawn before the chips came: it sums them up now.
    scheduleSetupRender();
    if (unedited) {
      _savedEditorSignature = editorSignature();
      _observedEditorSignature = _savedEditorSignature;
      _evaluatedEditorSignature = _savedEditorSignature;
      updateLoadedRunActions();
    }
  } catch (err) {
    showExamRequestError(err, 'filters');
  }
}
loadFilters();

/* ── The courses to examine ── */
let _coursesLoaded = false;
let _coursesLoading = false;

const COMPUTER_PREFIXES = new Set(['AI', 'DS', 'CS', 'IS', 'COE', 'CYB']);

// The list and the tools over it are there once its courses are loaded.
function showCourseList(shown) {
  $('coursePreview').classList.toggle('d-none', !shown);
  $('courseTools').hidden = !shown;
  $('courseEmptyState').hidden = shown;
}

function clearCoursePreview() {
  clearOutsideCourses();
  showCourseList(false);
  $('courseSearch').value = '';
  setCourseVisibility('all');
  $('courseNoMatches').hidden = true;
  $('courseList').replaceChildren();
  sayCourseCounts('', '', false);
  $('buildBtn').disabled = true;
  _coursesLoaded = false;
  updateLoadedRunActions();
  renderPinEditor();
}

// What both lists of the setup say of a course. Programs, credits and students
// have their own columns where there is room, and stand under the name where
// there is not.
const plansSaid = plans => {
  const all = $('progList').querySelectorAll('input').length;
  return all > 1 && plans.length === all ? SETUP_TEXT.programs(all, all) : plans.join(', ');
};
function courseFactCells(course, code, { forId = null } = {}) {
  const name = courseDisplayName(course.course_name) || code;
  const plans = plansSaid(course.programs || []);
  const credits = course.credit_hours || '';
  const students = course.enrolled_count || 0;
  const joint = IS_AR ? '؛ ' : '; ';
  const more = [plans, credits && SETUP_TEXT.credits(credits)].filter(Boolean).join(joint);
  // In the list that is ticked, the code and the name are the tick's own words.
  const codeCell = forId ? safeHtml`<label class="et-course-code" dir="ltr" for="${forId}">${code}</label>` : safeHtml`<span class="et-course-code" dir="ltr">${code}</span>`;
  const nameCell = forId ? safeHtml`<label class="et-course-name" for="${forId}">${name}</label>` : safeHtml`<span class="et-course-name">${name}</span>`;
  return safeHtml`<td>${codeCell}</td>
    <td class="et-course-title">${nameCell}${course.is_online ? safeHtml` <span class="et-online">${IS_AR ? 'إلكتروني' : 'Online'}</span>` : ''}<small class="et-course-more">${more}<span class="et-narrow">${more ? joint : ''}${SETUP_TEXT.students(students)}</span></small></td>
    <td class="et-wide">${plans || '–'}</td><td class="et-wide num">${credits || '–'}</td><td class="num et-course-enrollment">${shownCount(students)}</td>`;
}

let _courseListSeq = 0;
function renderCourseList(courses) {
  clearOutsideCourses();
  _courseMetadata = Object.fromEntries(courses.map(course => [course.course_code, course]));
  reconcilePinsWithCourses();
  reconcileLinksWithCourses();
  showCourseList(courses.length > 0);
  $('courseSearch').value = '';
  setCourseVisibility('all');
  _courseListSeq += 1;
  const sorted = [...courses].sort((a, b) => a.course_code.localeCompare(b.course_code, 'en', { numeric: true }));
  $('courseList').innerHTML = String(safeHtml`${sorted.map((course, index) => {
    const code = String(course.course_code ?? '');
    const sourceCode = sourceCodeFromDisplay(code, course.source_course_code);
    const searchable = [code, sourceCode, course.course_name || '', ...(course.programs || [])].join(' ').toLocaleLowerCase();
    const id = `etCourse${index}`;
    return safeHtml`<tr class="et-course-option" data-search="${searchable}"><td class="pick"><label><input id="${id}" type="checkbox" value="${code}" checked data-online="${course.is_online ? '1' : '0'}" data-source-code="${sourceCode}" data-course-name="${course.course_name || ''}" data-course-identity="${course.course_identity || ''}"></label></td>
      ${courseFactCells(course, code, { forId: id })}
      <td class="et-course-hold"><button type="button" class="et-course-fact" tabindex="-1" data-course-fix></button></td><td class="et-course-hold"><button type="button" class="et-course-fact" tabindex="-1" data-course-link></button></td></tr>`;
  })}`);
  _coursesLoaded = courses.length > 0;
  updateCourseCount();
}
$('courseList').addEventListener('change', () => updateCourseCount());

// What the list says of each course it holds: its fixed time, and the courses it
// shares a time with. Written again only where one of them changed.
let _courseFactsKey = '';
function renderCourseFacts() {
  const comma = IS_AR ? '، ' : ', ';
  const fixed = new Map(Object.values(_pinnedCourses).map(pin => [pin.course_code, placeSaid(pin.day, pin.period)]));
  const shared = new Map(_linkedExams.flatMap(link => link.members.map(member => [member.course_code,
    link.members.filter(other => other !== member).map(other => other.course_code).join(comma)])));
  const key = JSON.stringify([_courseListSeq, [...fixed], [...shared]]);
  if (key === _courseFactsKey) return;
  _courseFactsKey = key;
  const say = (button, words, none, name, sign) => {
    if (button.dataset.said === (words || none)) return;
    button.dataset.said = words || none;
    button.classList.toggle('is-set', Boolean(words));
    button.setAttribute('aria-label', name(words || none));
    button.innerHTML = String(safeHtml`${words ? sign : ''}<bdi>${words || none}</bdi>`);
  };
  for (const row of $('courseList').rows) {
    const code = row.querySelector('input').value;
    say(row.querySelector('[data-course-fix]'), fixed.get(code), SETUP_TEXT.anyTime, words => SETUP_TEXT.fixedSaid(code, words), uiIcon('pin', 13));
    say(row.querySelector('[data-course-link]'), shared.get(code), '–', words => SETUP_TEXT.linkedSaid(code, words), '');
  }
}

// From a course in the list to its time, or to the courses it shares it with:
// the course is chosen in that part, ready to be changed.
$('courseList').addEventListener('click', event => {
  const fact = event.target.closest('.et-course-fact');
  if (!fact || _builderBusy) return;
  const code = fact.closest('tr').querySelector('input').value;
  const linking = fact.hasAttribute('data-course-link');
  const select = $(linking ? 'examLinkCourse' : 'examPinCourse');
  if ([...select.options].some(option => option.value === code)) {
    select.value = code;
    select.dispatchEvent(new Event('change', { bubbles: true }));
  }
  goToPart(linking ? 'examLinkEditor' : 'examPinEditor', $(linking ? 'examLinkCourseSearch' : 'examPinCourseSearch'));
  (linking ? linkCoursePicker : pinCoursePicker).close();
});

const courseVisibility = () => $('courseVisibility').value || 'all';

function setCourseVisibility(value) {
  $('courseVisibility').value = value;
}

// How many of the list are ticked, and how many of it a search or Show leaves:
// one of the two is seen.
function sayCourseCounts(ticked, shown, narrowed) {
  $('courseCount').replaceChildren(...[ticked].flat());
  $('courseSearchCount').textContent = shown;
  $('courseCount').hidden = narrowed;
  $('courseSearchCount').classList.toggle('visually-hidden', !narrowed);
}

// Filtering only changes visibility. Every selected identity stays in the payload.
function filterCourseList() {
  const terms = $('courseSearch').value.trim().toLocaleLowerCase().split(/\s+/).filter(Boolean);
  const visibility = courseVisibility();
  const rows = [...$('courseList').rows];
  const focusedRow = document.activeElement?.closest('.et-course-option');
  let shown = 0, selected = 0;
  rows.forEach(row => {
    const cb = row.querySelector('input');
    const matchesState = visibility === 'all' || (visibility === 'selected' && cb.checked)
      || (visibility === 'unselected' && !cb.checked) || (visibility === 'online' && cb.dataset.online === '1');
    row.hidden = !matchesState || !terms.every(term => row.dataset.search.includes(term));
    if (!row.hidden) { shown++; if (cb.checked) selected++; }
  });
  // The other courses of a saved timetable: shown for All, Not selected and
  // (when online) Online; never for Selected - they are not in it.
  const outside = [...$('courseOutsideList').rows];
  let outsideShown = 0;
  outside.forEach(row => {
    const matchesState = visibility === 'all' || visibility === 'unselected' || (visibility === 'online' && row.dataset.online === '1');
    row.hidden = !matchesState || !terms.every(term => row.dataset.search.includes(term));
    if (!row.hidden) outsideShown++;
  });
  const checkedRows = rows.filter(row => row.querySelector('input').checked).length;
  // Each choice says how many courses it shows before any search.
  const online = list => list.filter(row => (row.querySelector('input')?.dataset.online ?? row.dataset.online) === '1').length;
  const showCounts = {
    all: rows.length + outside.length,
    selected: checkedRows,
    unselected: rows.length - checkedRows + outside.length,
    online: online(rows) + online(outside),
  };
  for (const option of $('courseVisibility').options) {
    option.dataset.label ??= option.textContent;
    option.textContent = `${option.dataset.label} ${shownCount(showCounts[option.value])}`;
  }
  const ticked = Object.assign(document.createElement('b'), { textContent: shownCount(checkedRows) });
  const narrowed = Boolean(rows.length && (terms.length || visibility !== 'all'));
  sayCourseCounts(rows.length ? [ticked, SETUP_TEXT.ofCourses(rows.length)] : '', !rows.length ? '' : outside.length
    ? ADD_TEXT.setupCount(shown + outsideShown, rows.length + outside.length, checkedRows) : SETUP_TEXT.shownOf(shown, rows.length), narrowed);
  $('courseNoMatches').hidden = shown + outsideShown > 0;
  // The tick over the list: all of the courses shown, some, or none.
  const all = $('pickShownCourses');
  all.checked = shown > 0 && selected === shown;
  all.indeterminate = selected > 0 && selected < shown;
  all.disabled = !shown;
  if (focusedRow?.hidden) {
    const index = rows.indexOf(focusedRow);
    const next = rows.slice(index + 1).find(row => !row.hidden)
      || rows.slice(0, index).reverse().find(row => !row.hidden);
    (next?.querySelector('input') || $('courseVisibility')).focus();
  }
}

function setVisibleCourses(checked) {
  // Snapshot visible rows first: changing checks can change the active filter.
  const rows = [...$('courseList').rows].filter(row => !row.hidden);
  rows.forEach(row => { row.querySelector('input').checked = checked; });
  updateCourseCount();
}
$('courseSearch').addEventListener('input', filterCourseList);
$('courseVisibility').addEventListener('change', filterCourseList);
$('pickShownCourses').addEventListener('change', event => setVisibleCourses(event.target.checked));

function updateCourseCount() {
  filterCourseList();
  updateSelectMenu();
  renderPinEditor();
  updateLoadedRunActions();
}

// Ticks by rule, among all the loaded courses: a search's hidden ones too.
const courseTicks = () => [...$('courseList').querySelectorAll('input')];
function tickCourses(boxes, ticked) {
  for (const box of boxes) box.checked = typeof ticked === 'function' ? ticked(box) : ticked;
  updateCourseCount();
}
const isComputerCourse = box => COMPUTER_PREFIXES.has((box.value.match(/^[A-Za-z]+/) || [''])[0]);
const allTicked = boxes => boxes.every(box => box.checked);
const onlineTicks = () => courseTicks().filter(box => box.dataset.online === '1');

// Each of the two that turn says what a press would do next.
function updateSelectMenu() {
  const online = onlineTicks();
  $('toggleAllCourses').textContent = allTicked(courseTicks()) ? T.deselectAll : T.selectAll;
  $('selectComputerCourses').textContent = T.selectComputer;
  $('selectGeneralCourses').textContent = T.selectGeneral;
  $('toggleOnlineCourses').hidden = !online.length;
  $('toggleOnlineCourses').textContent = !online.length ? '' : allTicked(online) ? T.deselectOnline : T.selectOnline;
}
$('toggleAllCourses').addEventListener('click', () => tickCourses(courseTicks(), !allTicked(courseTicks())));
$('selectComputerCourses').addEventListener('click', () => tickCourses(courseTicks(), isComputerCourse));
$('selectGeneralCourses').addEventListener('click', () => tickCourses(courseTicks(), box => !isComputerCourse(box)));
// Online courses are added to what is ticked, or taken out of it: the rest stays.
$('toggleOnlineCourses').addEventListener('click', () => tickCourses(onlineTicks(), !allTicked(onlineTicks())));
// It acts once, then gives the keyboard back to its button.
document.querySelector('.et-selection-menu').addEventListener('click', event => {
  if (event.target.closest('button')) closePop(event.currentTarget, { focus: true });
});

// How few students a small course has: asked only while its clashes are allowed.
function showThinThreshold() {
  $('etThinThreshold').disabled = !$('etRelaxThin').checked;
  $('etThinField').hidden = !$('etRelaxThin').checked;
}
$('etRelaxThin').addEventListener('change', showThinThreshold);

// Clear course list when filters change
['progList', 'secList'].forEach(id => {
  $(id).addEventListener('change', async event => {
    if (hasUnsavedEdits()) {
      const input = event.target;
      const requested = input.checked;
      input.checked = !requested;
      updateChipCount(id, id === 'progList' ? 'progCount' : 'secCount', $(id).querySelectorAll('input').length);
      if (!await confirmDiscardDraft()) { updateLoadedRunActions(); return; }
      input.checked = requested;
      updateChipCount(id, id === 'progList' ? 'progCount' : 'secCount', $(id).querySelectorAll('input').length);
    }
    const ofLocks = enterFreshBuildMode();
    // Not inside enterFreshBuildMode: a delete has just said "deleted" there.
    settleJobPanel();
    clearCoursePreview();
    setupSays(T.filtersChanged + ofLocks, 'info', Boolean(ofLocks));
  });
});

$('loadCoursesBtn').addEventListener('click', async () => {
  if (_builderBusy) return;
  if (!await confirmDiscardDraft()) return;
  const scope = readExamScope();
  if (!scope) return;
  const { programs, sections } = scope;

  $('loadCoursesBtn').disabled = true;
  _coursesLoading = true;
  setBuilderBusy(true);
  setupSays(T.loadingCourses);

  try {
    const res = await fetch('/ops/exam-timetable/preview-courses/', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCsrfToken() || CSRF },
      body: JSON.stringify({ programs, sections }),
    });
    const data = await readExamResponse(res);
    if (!res.ok || !data.ok) throw examResponseError(data);
    clearExamRequestError('courses');

    const courses = data.courses ?? [];
    _runningTerm = data.term;
    const ofLocks = enterFreshBuildMode();
    settleJobPanel();
    _currentResultData = null;
    _loadedRunForRebuild = false;
    _scheduleHasDraftMoves = false;
    updatePinBar();
    renderCourseList(courses);

    if (courses.length > 0) {
      setupSays(T.coursesLoaded(courses.length) + ofLocks, 'done', Boolean(ofLocks));
    } else {
      setupSays(T.noCourses + ofLocks, 'warning');
    }
  } catch (err) {
    setupSays(T.error + ': ' + showExamRequestError(err, 'courses'), 'critical');
  } finally {
    $('loadCoursesBtn').disabled = false;
    _coursesLoading = false;
    setBuilderBusy(false);
  }
});

/* ── Build ── */
$('buildBtn').addEventListener('click', async () => {
  if (_builderBusy) return;
  if (_loadedRunForRebuild) {
    setupSays(T.loadedRunAction, 'warning');
    updateLoadedRunActions();
    return;
  }

  if (!_coursesLoaded) {
    setupSays(T.loadFirst, 'warning');
    return;
  }

  const selectedCourses = getCheckedValues('courseList');
  const selectedCourseEntries = getCheckedCourseEntries();
  if (!selectedCourses.length) {
    setupSays(T.noSelected, 'warning');
    return;
  }

  const scope = readExamScope();
  if (!scope) return;
  const header = readExamHeader();
  if (!header) return;
  const { label, days, periods, maxPerDay } = header;
  const { programs, sections } = scope;
  const pinned = validatedPinPayload(header);
  if (!pinned) return;
  const linkedExams = validatedLinkPayload();
  if (!linkedExams) return;
  const randomize = $('etRandomize').checked;
  const thinThreshold = readThinThresholdForPost();
  if (thinThreshold === null) return;
  // A Build from a saved run with locks keeps them, and says so first. There
  // is no Build that drops them: a lock ends only when it is unlocked.
  const locks = validatedBuildLocks(header, scope);
  if (!locks) return;
  if (locks.keep && !await dlg.confirm({
    title: LOCK_TEXT.buildTitle,
    body: `<p>${escapeAttr(LOCK_TEXT.buildKeeps(locks.cells, locks.exams))}</p><p>${escapeAttr(LOCK_TEXT.buildHow)}</p>`,
    icon: 'info',
    confirmLabel: LOCK_TEXT.buildConfirm,
    cancelLabel: LOCK_TEXT.cancel,
  })) return;
  if (_builderBusy) return;

  $('buildBtn').disabled = true;
  clearJobNotice();
  setBuilderBusy(true);
  setupSays(T.building);

  let navigateToResult = false;
  try {
    const selectedSet = new Set(selectedCourses);
    const shouldRebuildExactSchedule = false;
    const baseSchedule = shouldRebuildExactSchedule
      ? _currentResultData.schedule
        .filter(e => selectedSet.has(e.course_code))
        .map(e => ({
          course_code: e.course_code,
          source_course_code: e.source_course_code || sourceCodeFromDisplay(e.course_code),
          course_name: e.course_name || '',
          course_identity: e.course_identity || '',
          day: e.day,
          period: e.period,
          slot_index: e.slot_index,
        }))
      : undefined;
    const payload = {
      label,
      days,
      periods,
      max_per_day: maxPerDay,
      programs,
      sections,
      selected_courses: selectedCourses,
      selected_course_entries: selectedCourseEntries,
      pinned,
      linked_exams: linkedExams,
      randomize,
      thin_conflict_threshold: thinThreshold,
      // The saved run the locks are kept from, and the locks kept - always
      // named. Left to inheritance, a saved run deleted since Load courses
      // (in another tab, by a colleague) would build with no locks and no
      // word; named, it is refused (exam_locks_source_required).
      previous_run_id: locks.keep ? locks.runId : _currentResultData?.run_id,
      ...(locks.keep ? { exam_locks: locks.locks } : {}),
      base_schedule: baseSchedule && baseSchedule.length ? baseSchedule : undefined,
    };
    const { res, data, refusal } = await submitExamAction(payload, 'build', $('buildBtn'));
    if (!res.ok || !data.ok) {
      if (data.feasibility_error && data.violations) {
        throw new Error(`${T.infeasible}\n${infeasibleItems(data.violations).map(item => `\n• ${item}`).join('')}`);
      }
      throw Object.assign(examResponseError(data), { examRefusal: refusal });
    }

    clearExamRequestError('build');
    clearExamCourseSourceError();
    // The setup list becomes the timetable's own courses, exactly as for a
    // saved run: a course left out of the Build is found under "Other
    // courses", and added with Add courses - never by ticking it here, which
    // no longer matches the saved board.
    hydrateHeaderFromRun({ ...data, label });
    renderResults(data);
    navigateToResult = true;
    _loadedRunForRebuild = data.rebuild_mode === 'loaded_schedule';
    _scheduleHasDraftMoves = false;
    updatePinBar();
    setupSays(T.done, 'done');
    loadHistory();
  } catch (err) {
    if (err.examJobKind || err.examInfo) reportJobOutcome(err);
    else {
      setupSays(T.error + ': ' + showExamRequestError(err, 'build'), 'critical');
    }
  } finally {
    setBuilderBusy(false);
    updateLoadedRunActions();
    if (navigateToResult) focusExamEditor();
    else if (document.activeElement === document.body && !$('buildBtn').disabled) $('buildBtn').focus({ preventScroll: true });
  }
});

/* ── Program → courses mapping (for schedule filter) ── */
// Built from buckets_summary in each build result.  Allows the schedule
// filter to accept a program's name (e.g. "AI") and highlight all its courses.
function loadedBaseSchedule(selectedCourses) {
  if (!_currentResultData || !Array.isArray(_currentResultData.schedule)) return undefined;
  const selectedSet = new Set(selectedCourses);
  const rows = _currentResultData.schedule
    .filter(e => selectedSet.has(e.course_code))
    .map(e => ({
      course_code: e.course_code,
      source_course_code: e.source_course_code || sourceCodeFromDisplay(e.course_code),
      course_name: e.course_name || '',
      course_identity: e.course_identity || '',
      day: e.day,
      period: e.period,
      slot_index: e.slot_index,
    }));
  return rows.length ? rows : undefined;
}

function readThinThresholdForPost() {
  if (!$('etRelaxThin').checked) return 0;
  const value = positiveInteger($('etThinThreshold').value, 10);
  return value ?? inputError(IS_AR ? 'أدخل عتبة صحيحة من 1 إلى 10 طلاب.' : 'Enter a whole-number enrollment threshold from 1 to 10.', $('etThinThreshold'));
}

function collectLoadedRunPayload(mode, { label: named = null } = {}) {
  if (needsExamSourceRebuild()) return null;
  // Optimize and Fix keep the saved locks - they send none, and the server
  // keeps the loaded run's. A lock change is saved first: Check, then Save.
  if (['optimize_loaded', 'minimum_change_repair', 'add_courses'].includes(mode) && lockChangesSinceSave().length) {
    const origin = { optimize_loaded: $('optimizeLoadedBtn'), minimum_change_repair: $('minChangeBtn'), add_courses: $('addCoursesBtn') }[mode];
    return refuseLockedEdit(LOCK_TEXT.saveLocksFirst(actionLabel(origin)));
  }
  const selectedCourses = getCheckedValues('courseList');
  if (!selectedCourses.length) return inputError(T.noSelected);
  const header = readExamHeader({ label: named });
  if (!header) return null;
  const { label, days, periods, maxPerDay } = header;
  // Preserve loaded placements and their QA until a new build is requested.
  // A bare weekday may still exist but refer to a different relative week
  // after changing the start day, so compare both label and day identity.
  const loadedStartDay = _currentResultData?.slots?.[0]?.day;
  if ((_currentResultData?.schedule || []).some(entry => selectedCourses.includes(entry.course_code) && entry.day !== 'OVERFLOW' && (
    !days.includes(entry.day)
    || !periods.includes(entry.period)
    || examDayIdentity(entry.day, loadedStartDay) !== examDayIdentity(entry.day)
  ))) return inputError(T.pinSettingsChanged, $('loadCoursesBtn'));
  const lockProblem = lockHeaderProblem(header);
  if (lockProblem) return refuseLockedEdit(lockProblem);
  const pinned = validatedPinPayload(header);
  if (!pinned) return null;
  const linkedExams = validatedLinkPayload();
  if (!linkedExams) return null;
  const thinThreshold = readThinThresholdForPost();
  if (thinThreshold === null) return null;
  // Check and Save carry the page's locks whenever there are any, or were
  // ([] unlocks them all); otherwise nothing is sent, as before locks existed.
  const sendsLocks = ['check_draft', 'save_loaded_changes'].includes(mode) && (_examLocks.length > 0 || savedLocks().length > 0);
  const baseSchedule = loadedBaseSchedule(selectedCourses);
  if (!baseSchedule) return inputError(T.loadedRunAction);
  return {
    label,
    days,
    periods,
    max_per_day: maxPerDay,
    programs: getCheckedValues('progList'),
    sections: checkedGroups(),
    selected_courses: selectedCourses,
    selected_course_entries: getCheckedCourseEntries(),
    pinned,
    // Always sent: the page holds the links, and [] means "none".
    linked_exams: linkedExams,
    ...(sendsLocks ? { exam_locks: lockPayload() } : {}),
    randomize: $('etRandomize').checked,
    thin_conflict_threshold: thinThreshold,
    previous_run_id: _currentResultData?.run_id,
    // A run saved without rooms gets them once a lock is asked for.
    assign_rooms: _roomsForLocks ? true : (_currentResultData?.assign_rooms ?? true),
    // Save rewrites the opened timetable in place: the server refuses it if
    // the timetable was saved again since this version was opened.
    ...(mode === 'save_loaded_changes' ? { run_revision: _currentResultData?.run_revision } : {}),
    mode,
    base_schedule: baseSchedule,
  };
}

/* ── Background jobs: an action runs on the server and reports its stages ── */
// Build, Optimize, Fix and Save used to be one request that said nothing for a
// minute or two. With jobs on, the server answers 202 and a job to follow; any
// other answer is the action's own final answer, exactly as before - which is
// also what the page gets when jobs are off.
//
// The panel follows one job at a time. Every follow has a sequence number, and
// anything that arrives for an older follow - a poll still in flight when the
// registrar starts a new action - is dropped rather than painted over it.
//
// Once a timetable is loaded, the builder's status line is inside a closed
// section, so the panel is the one place an action's outcome is shown and
// announced; the status line is cleared rather than repeating it.

// Tests shorten the waits; the page itself never sets this.
const JOB_POLL = {
  // Until the panel is shown the page asks often, so a short job is known to
  // have ended before anything is shown; after that, every second and a half.
  first: 300, quick: 300, steady: 1500, slow: 3000, slowAfter: 30000,
  // A job still running after this is shown; one that ends sooner never is.
  // With no answer at all, it is shown after `stall` regardless.
  reveal: 1000, stall: 3000,
  // Once shown, the panel stays this long before the result replaces it, so a
  // job ending just after it appeared does not jump the page twice.
  minShown: 1500,
  announce: 1000,
  backoff: [2000, 4000, 8000, 15000],
  resultRetries: 3,
  // A poll unanswered this long counts as a lost connection.
  timeout: 20000,
  // A Check turned away because the solver is busy tries again after this,
  // unless the server said how long to wait.
  checkRetry: 5000,
  ...(window.__examJobPoll || {}),
};

// Isolates, so a Latin name or a clock time keeps its order inside Arabic text.
const isolate = text => `⁨${text}⁩`;
const isolateLtr = text => `⁦${text}⁩`;
function clockTime(iso) {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '';
  return isolateLtr(`${String(date.getHours()).padStart(2, '0')}:${String(date.getMinutes()).padStart(2, '0')}`);
}
// The day of a job's time, when it is not the day the server says it is now:
// an ending kept for this page can be shown the next morning, and "13:00"
// alone would read as today.
function jobDay(iso, nowIso) {
  const date = new Date(iso);
  const now = nowIso ? new Date(nowIso) : new Date();
  if (Number.isNaN(date.getTime()) || Number.isNaN(now.getTime())) return '';
  if (date.toDateString() === now.toDateString()) return '';
  return new Intl.DateTimeFormat(IS_AR ? 'ar-u-nu-latn' : 'en-GB', { day: 'numeric', month: 'short' }).format(date);
}
function duration(seconds) {
  const whole = Math.max(0, Math.floor(seconds));
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, '0')}`;
}

// The button says "Stop without saving", so a stop the registrar asked for is
// "stopped"; a crash is "failed"; a job the page can no longer see is "lost";
// one the action itself turned down - inputs changed, a Build that cannot fit -
// is "refused", and says nothing was made. "Waiting" is a job not started yet.
const JOB_KIND = {
  build: IS_AR
    ? { waiting: 'بناء الجدول في الانتظار', running: 'جارٍ بناء الجدول', finishing: 'انتهى البناء، جارٍ تحميل النتيجة', done: 'تم بناء الجدول', refused: 'لم يُبنَ جدول', failed: 'تعذّر بناء الجدول', cancelled: 'أُوقف بناء الجدول', lost: 'تعذّرت متابعة بناء الجدول' }
    : { waiting: 'Waiting to build the timetable', running: 'Building the timetable', finishing: 'Build finished, loading the result', done: 'Timetable built', refused: 'No timetable was built', failed: 'Build failed', cancelled: 'Build stopped', lost: 'Lost track of the build' },
  optimize_loaded: IS_AR
    ? { waiting: 'تحسين الجدول في الانتظار', running: 'جارٍ تحسين الجدول الحالي', finishing: 'انتهى تحسين الجدول، جارٍ تحميل النتيجة', done: 'اكتمل تحسين الجدول', refused: 'لم يُحسَّن الجدول', failed: 'تعذّر تحسين الجدول', cancelled: 'أُوقف تحسين الجدول', lost: 'تعذّرت متابعة تحسين الجدول' }
    : { waiting: 'Waiting to optimize the timetable', running: 'Optimizing the current timetable', finishing: 'Optimization finished, loading the result', done: 'Optimization finished', refused: 'The timetable was not optimized', failed: 'Optimization failed', cancelled: 'Optimization stopped', lost: 'Lost track of the optimization' },
  // "Finished", not "fixed": a repair can leave rule breaks it could not clear.
  minimum_change_repair: IS_AR
    ? { waiting: 'الإصلاح بأقل تغيير في الانتظار', running: 'جارٍ الإصلاح بأقل تغيير', finishing: 'انتهى الإصلاح، جارٍ تحميل النتيجة', done: 'اكتمل الإصلاح', refused: 'لم يُطبَّق الإصلاح', failed: 'تعذّر الإصلاح', cancelled: 'أُوقف الإصلاح', lost: 'تعذّرت متابعة الإصلاح' }
    : { waiting: 'Waiting to fix with the fewest moves', running: 'Fixing with the fewest moves', finishing: 'Fix finished, loading the result', done: 'Fix finished', refused: 'The fix was not applied', failed: 'Fix failed', cancelled: 'Fix stopped', lost: 'Lost track of the fix' },
  save_loaded_changes: IS_AR
    ? { waiting: 'حفظ التغييرات في الانتظار', running: 'جارٍ حفظ التغييرات', finishing: 'انتهى الحفظ، جارٍ تحميل النتيجة', done: 'تم حفظ التغييرات', refused: 'لم تُحفظ التغييرات', failed: 'تعذّر الحفظ', cancelled: 'أُوقف الحفظ', lost: 'تعذّرت متابعة الحفظ' }
    : { waiting: 'Waiting to save the changes', running: 'Saving changes', finishing: 'Save finished, loading the result', done: 'Changes saved', refused: 'The changes were not saved', failed: 'Save failed', cancelled: 'Save stopped', lost: 'Lost track of the save' },
  add_courses: IS_AR
    ? { waiting: 'إضافة المقررات في الانتظار', running: 'جارٍ إضافة المقررات إلى الجدول', finishing: 'اكتملت الإضافة، جارٍ تحميل النتيجة', done: 'أُضيفت المقررات', refused: 'لم تُضف أي مقررات', failed: 'تعذّرت إضافة المقررات', cancelled: 'أُوقفت إضافة المقررات', lost: 'تعذّرت متابعة إضافة المقررات' }
    : { waiting: 'Waiting to add courses', running: 'Adding courses to the timetable', finishing: 'Courses added, loading the result', done: 'Courses added', refused: 'No courses were added', failed: 'Adding courses failed', cancelled: 'Adding courses stopped', lost: 'Lost track of adding courses' },
};
const jobTitles = kind => JOB_KIND[kind] || JOB_KIND.build;
const JOB_STAGE = IS_AR ? {
  enrolments: 'قراءة تسجيلات الطلاب',
  conflicts: 'حصر المقررات ذات الطلاب المشتركين',
  place_exams: 'توزيع الاختبارات على الأيام والفترات',
  check_rules: 'التحقق من التعارضات والحد اليومي',
  assign_rooms: 'توزيع القاعات',
  balance_invigilators: 'موازنة أعباء المراقبة',
  save: 'حفظ الجدول',
  read_board: 'قراءة الجدول الحالي',
  fewest_moves: 'تحديد أقل عدد من الاختبارات يلزم نقلها',
} : {
  enrolments: 'Reading student enrollments',
  conflicts: 'Finding courses with shared students',
  place_exams: 'Placing exams in days and periods',
  check_rules: 'Checking clashes and daily limits',
  assign_rooms: 'Assigning rooms',
  balance_invigilators: 'Balancing invigilation duties',
  save: 'Saving the timetable',
  read_board: 'Reading the current timetable',
  fewest_moves: 'Finding the fewest exams to move',
};
const JOB_STATE = IS_AR
  ? { done: 'تمّ', running: 'قيد التنفيذ', pending: 'في الانتظار', skipped: 'لم يلزم', stopped: 'توقّف التنفيذ هنا' }
  : { done: 'done', running: 'in progress', pending: 'not started', skipped: 'not needed', stopped: 'stopped here' };
const JOB_HOLDER = IS_AR ? {
  planner: 'تستخدم عملية تخطيط الجدول الدراسي الخادم الآن',
  exam: 'تستخدم عملية أخرى على جدول الاختبارات الخادم الآن',
  other: 'تستخدم عملية أخرى الخادم الآن',
} : {
  planner: 'A timetable-planner run is using the server',
  exam: 'Another exam timetable action is using the server',
  other: 'Another timetable action is using the server',
};
// An exam job, one run inside its request, or a multistart build: all exam work.
const HOLDER_GROUP = { planner: 'planner', exam_job: 'exam', exam_sync: 'exam', multistart: 'exam' };
const holderText = holder => JOB_HOLDER[HOLDER_GROUP[holder?.kind]] || JOB_HOLDER.other;
const JOB_TEXT = {
  step: (index, count, stage) => IS_AR ? `الخطوة ${index} من ${count}: ${stage}` : `Step ${index} of ${count}: ${stage}`,
  count: current => {
    const { key, done, total } = current;
    if (key === 'place_exams') {
      return IS_AR ? `تم توزيع ${done} من ${arabicCount(total, AR_EXAMS)}` : `${done} of ${total} exam${total === 1 ? '' : 's'} placed`;
    }
    // Rooms are assigned a period at a time, so that is what is counted.
    if (key === 'assign_rooms') return IS_AR ? `القاعات للفترة ${done} من ${total}` : `Rooms for period ${done} of ${total}`;
    // A ceiling, not a target: the search can finish early, so no bar either.
    if (key === 'balance_invigilators') return IS_AR ? `المحاولة ${done} (الحد الأقصى ${total})` : `Attempt ${done} (up to ${total})`;
    return IS_AR ? `${done} من ${total}` : `${done} of ${total}`;
  },
  elapsed: IS_AR ? 'المدة المنقضية' : 'Elapsed',
  took: IS_AR ? 'استغرق' : 'Took',
  queued: (mine, waitingFor) => {
    if (waitingFor?.kind === 'planner') {
      return IS_AR
        ? `${holderText(waitingFor)}، و${mine ? 'ستبدأ عمليتك' : 'ستبدأ هذه العملية'} تلقائياً عند انتهائها.`
        : `${holderText(waitingFor)}. ${mine ? 'Yours starts' : 'It starts'} automatically when that finishes.`;
    }
    return mine
      ? (IS_AR ? 'الخادم مشغول بعملية أخرى على الجدول، وستبدأ عمليتك تلقائياً عند فراغه.' : 'The server is busy with another timetable action. Yours starts automatically when it is free.')
      : (IS_AR ? 'في انتظار الخادم؛ ستبدأ تلقائياً عند فراغه.' : 'Waiting for the server; it starts automatically when the server is free.');
  },
  leave: IS_AR ? 'يمكنك مغادرة الصفحة؛ إن عدت خلال ساعة فستظهر النتيجة هنا.' : 'You can leave this page. If you come back within an hour, the outcome will be shown here.',
  // Unsaved edits exist only in this tab: if the action fails, they are gone.
  keepOpen: IS_AR ? 'أبقِ هذه الصفحة مفتوحة؛ تغييراتك غير المحفوظة موجودة هنا فقط حتى تنتهي العملية.' : 'Keep this page open: your unsaved changes exist only here until it finishes.',
  startedBy: (owner, time) => IS_AR
    ? `بدأت هذه العملية${time ? ` الساعة ${time}` : ''}${owner ? ` بطلب من ${isolate(owner)}` : ''}. لا يمكن البناء أو التحسين أو الإصلاح أو الحفظ حتى تنتهي.`
    : `Started${owner ? ` by ${isolate(owner)}` : ''}${time ? ` at ${time}` : ''}. Build, Optimize, Fix and Save are unavailable until it finishes.`,
  // A job that has not started yet was only asked for.
  // «بطلب من», as every other owner sentence: it agrees with any name.
  requestedBy: (owner, time) => IS_AR
    ? `أُضيفت هذه العملية إلى الانتظار${time ? ` الساعة ${time}` : ''}${owner ? ` بطلب من ${isolate(owner)}` : ''}. لا يمكن البناء أو التحسين أو الإصلاح أو الحفظ حتى تنتهي.`
    : `Requested${owner ? ` by ${isolate(owner)}` : ''}${time ? ` at ${time}` : ''}. Build, Optimize, Fix and Save are unavailable until it finishes.`,
  refusedOther: (action, owner, time, started) => {
    if (!started) {
      return IS_AR
        ? `لم يبدأ «${action}». تنتظر عملية أخرى على الجدول دورها${owner ? ` بطلب من ${isolate(owner)}` : ''}؛ أعد المحاولة بعد انتهائها.`
        : `“${action}” did not start. Another timetable action is waiting its turn${owner ? `, requested by ${isolate(owner)}` : ''}; try again when it finishes.`;
    }
    return IS_AR
      ? `لم يبدأ «${action}». تجري عملية أخرى على الجدول${owner ? ` بطلب من ${isolate(owner)}` : ''}${time ? ` منذ الساعة ${time}` : ''}؛ أعد المحاولة بعد انتهائها.`
      : `“${action}” did not start. Another timetable action is running${owner ? `, started by ${isolate(owner)}` : ''}${time ? ` at ${time}` : ''}; try again when it finishes.`;
  },
  refusedMine: (action, started) => IS_AR
    ? `لم يبدأ «${action}»: ما زالت عملية بدأتها ${started ? 'قيد التنفيذ' : 'تنتظر دورها'}.`
    : `“${action}” did not start: a timetable action you started is ${started ? 'still running' : 'waiting its turn'}.`,
  // Refused while another ran, which has ended since: nothing waits now.
  refusedEnded: action => IS_AR
    ? `لم يبدأ${action ? ` «${action}»` : ''} لأن عملية أخرى كانت قيد التنفيذ، وقد انتهت. أعد المحاولة الآن.`
    : `${action ? `“${action}”` : 'It'} did not start because another action was running; it has finished. Try again now.`,
  cancelling: IS_AR ? 'جارٍ الإيقاف… قد يستغرق ذلك بضع ثوانٍ.' : 'Stopping… this can take a few seconds.',
  cancelFailed: IS_AR ? 'تعذّر الإيقاف. العملية ما زالت قيد التنفيذ.' : 'Could not stop it. It is still running.',
  cancelTooLate: IS_AR ? 'اكتملت العملية قبل إيقافها، وحُفظ الجدول الجديد.' : 'It finished before it could be stopped. The new timetable was saved.',
  cancelTooLateNoRun: IS_AR ? 'اكتملت العملية قبل إيقافها، ولم يُحفظ جدول جديد.' : 'It finished before it could be stopped, without saving a new timetable.',
  cancelled: onScreen => IS_AR
    ? `أُوقفت العملية قبل حفظ أي شيء${onScreen ? '، والجدول المعروض لم يتغيّر' : ''}.`
    : `Stopped before it saved anything.${onScreen ? ' The timetable on screen is unchanged.' : ''}`,
  cancelledBy: (name, onScreen) => IS_AR
    ? `أُوقفت العملية بطلب من ${isolate(name)} قبل حفظ أي شيء${onScreen ? '، والجدول المعروض لم يتغيّر' : ''}.`
    : `Stopped by ${isolate(name)} before it saved anything.${onScreen ? ' The timetable on screen is unchanged.' : ''}`,
  stopOther: {
    // The title is escaped by the dialog; the body is HTML and escapes its own.
    // A job whose owner's account was removed has no name to give.
    title: owner => {
      if (!owner) return IS_AR ? 'إيقاف هذه العملية؟' : 'Stop this action?';
      return IS_AR ? `إيقاف عملية ${isolate(owner)}؟` : `Stop ${isolate(owner)}’s action?`;
    },
    body: (owner, took, started) => {
      const name = escapeAttr(isolate(owner));
      const time = `<bdi dir="ltr">${took}</bdi>`;
      if (IS_AR) {
        return `${started ? `مضى على تنفيذها ${time}.` : `تنتظر منذ ${time} ولم تبدأ بعد.`} لن يُحفظ شيء منها${owner ? `، وسيظهر لـ${name} أنها أُوقفت` : ''}.`;
      }
      return `${started ? `It has run for ${time}.` : `It has waited ${time} and has not started.`} Nothing it has done will be saved${owner ? `, and ${name} will see that it was stopped` : ''}.`;
    },
    confirm: IS_AR ? 'إيقاف العملية' : 'Stop it',
    keep: IS_AR ? 'متابعة التنفيذ' : 'Keep running',
  },
  // `lost`, when given, says where the draft is - before the retry and
  // support advice, so the registrar knows what there is to try again with.
  // The advice names the action: after that sentence, "it" would not.
  failed: (stage, mine, lost = '') => IS_AR
    ? `توقفت العملية عند «${stage}». لم يُحفظ شيء.${lost}${mine ? ' أعد تنفيذ العملية، وإن أخفقت مجدداً فتواصل مع الدعم الفني واذكر المرجع أدناه.' : ''}`
    : `It stopped at “${stage}”. Nothing was saved.${lost}${mine ? ' Try the action again; if it fails again, contact support and quote the reference below.' : ''}`,
  restarted: (mine, lost = '') => IS_AR
    ? `أُعيد تشغيل الخادم أثناء التنفيذ فتوقفت العملية. لم يُحفظ شيء.${lost}${mine ? ' ابدأ العملية من جديد، وإن توقفت مجدداً فتواصل مع الدعم الفني واذكر المرجع أدناه.' : ''}`
    : `The server restarted while this was running, so it stopped. Nothing was saved.${lost}${mine ? ' Start the action again; if the server stops it again, contact support and quote the reference below.' : ''}`,
  timedOut: (mine, lost = '') => IS_AR
    ? `تجاوزت العملية الحد الأقصى لمدة التنفيذ فأوقفها الخادم. لم يُحفظ شيء.${lost}${mine ? ' إن تجاوزت العملية المدة مجدداً فتواصل مع الدعم الفني واذكر المرجع أدناه.' : ''}`
    : `It ran longer than the time limit, so the server stopped it. Nothing was saved.${lost}${mine ? ' If the action runs out of time again, contact support and quote the reference below.' : ''}`,
  accessChanged: (mine, lost = '') => IS_AR
    ? `تغيّرت أدوار من بدأ العملية أثناء تنفيذها، فلم يُحفظ شيء.${lost}${mine ? ' تعرض صفحة ملفك الشخصي أدوارك الحالية.' : ''}`
    : `The roles of the person who started it changed while it ran, so nothing was saved.${lost}${mine ? ' Your profile page shows your roles now.' : ''}`,
  neverStarted: (mine, lost = '') => IS_AR
    ? `انتظرت العملية طويلاً دون أن تبدأ فأُوقفت. لم يُحفظ شيء.${lost}${mine ? ' أعد تنفيذ العملية لاحقاً.' : ''}`
    : `It waited too long to start, so it was stopped. Nothing was saved.${lost}${mine ? ' Try the action again later.' : ''}`,
  actionsFree: IS_AR ? ' يمكنك الآن استخدام البناء والتحسين والإصلاح والحفظ.' : ' You can use Build, Optimize, Fix and Save again.',
  reference: id => IS_AR ? `المرجع: ${isolateLtr(String(id).slice(0, 8))}` : `Reference: ${String(id).slice(0, 8)}`,
  reconnecting: IS_AR ? 'انقطع الاتصال بالخادم. قد تكون العملية مستمرة؛ جارٍ إعادة الاتصال…' : 'Lost contact with the server. The action may still be running; reconnecting…',
  signedOut: IS_AR
    ? 'انتهت جلسة تسجيل الدخول. سجّل الدخول من جديد في تبويب جديد؛ العملية مستمرة، وستتابعها هذه الصفحة بعد تسجيل دخولك.'
    : 'Your session expired. Sign in again in a new tab; the action keeps running, and this page picks it up again once you have.',
  signIn: IS_AR ? 'تسجيل الدخول في تبويب جديد' : 'Sign in in a new tab',
  gone: IS_AR ? 'لم تعد هذه الصفحة قادرة على متابعة العملية. إن اكتملت فستجد الجدول في «الجداول المحفوظة».' : 'This page can no longer follow it. If it finished, it is in Saved timetables.',
  noAccess: IS_AR ? 'لم تعد لديك صلاحية متابعة هذه العملية، وقد تكون ما زالت قيد التنفيذ.' : 'You no longer have access to follow this action. It may still be running.',
  savedOwn: IS_AR ? 'حُفظ، وهو معروض أدناه وفي «الجداول المحفوظة».' : 'Saved. It is open below and listed in Saved timetables.',
  savedUnfetched: IS_AR
    ? 'حُفظ الجدول لكن تعذّر عرضه هنا. افتحه الآن، أو لاحقاً من «الجداول المحفوظة».'
    : 'Saved, but it could not be shown here. Open it now, or later from Saved timetables.',
  unfetchedNoRun: IS_AR
    ? 'اكتملت العملية دون حفظ جدول جديد، لكن تعذّر تحميل تقريرها هنا.'
    : 'It finished without saving a new timetable, but its report could not be loaded here.',
  noMoves: IS_AR
    ? 'لم يُنقل أي اختبار، فلم يُحفظ شيء. يوضّح التقرير أعلى الجدول السبب.'
    : 'No exam was moved, so nothing was saved. The report above the timetable says why.',
  // Optimize found nothing better: the same "finished, saved nothing" ending as a Fix that moved nothing.
  optimiseNoBetter: IS_AR
    ? 'لم يُعثر على جدول أفضل، فلم يُحفظ شيء. تجد التفاصيل في التقرير أعلى الجدول.'
    : 'No better timetable was found, so nothing was saved. The report above the timetable has the details.',
  // A Fix seen from elsewhere: the report belongs to the page that asked for it.
  movedNothing: IS_AR ? 'لم يُنقل أي اختبار، فلم يُحفظ شيء.' : 'No exam was moved, so nothing was saved.',
  notSaved: reason => {
    // A reason ends the sentence: it gets its full stop unless it has one.
    const end = reason && !/[.!?؟]$/.test(reason.replace(/[\u2066-\u2069]/g, '')) ? '.' : '';
    return IS_AR
      ? `لم يُحفظ جدول جديد${reason ? `: ${reason}${end}` : '.'}`
      : `No new timetable was saved${reason ? `: ${reason}${end}` : '.'}`;
  },
  // Found on returning: the page that asked may be closed, reloaded, left, or
  // still open in another tab. Which, this page cannot know - the draft lives
  // in the page, not the tab - so it says what is true in every case.
  draftGone: IS_AR
    ? ' التغييرات غير المحفوظة موجودة فقط في الصفحة التي أُجريت فيها ما دامت مفتوحة.'
    : ' Unsaved changes exist only on the page they were made on, while it stays open.',
  // What to do about a Save turned down because the changes need checking, by
  // how this page met it: found on returning, followed from another page of
  // the registrar's, or asked for here.
  recheck: {
    away: IS_AR
      ? ' فإن كانت تلك الصفحة ما تزال مفتوحة فافحص التغييرات فيها ثم احفظها، وإلا فافتح الجدول من «الجداول المحفوظة» وأعد إجراء التغييرات.'
      : ' If that page is still open, check the changes there, then save; otherwise open the timetable from Saved timetables and make them again.',
    followed: IS_AR
      ? ' إن كانت الصفحة التي حفظت منها ما تزال مفتوحة فافحص التغييرات فيها ثم احفظها، وإلا فافتح الجدول من «الجداول المحفوظة» وأعد إجراء التغييرات.'
      : ' If the page you saved from is still open, check the changes there, then save; otherwise open the timetable from Saved timetables and make them again.',
    own: IS_AR ? ' افحص التغييرات ثم احفظها.' : ' Check the changes, then save.',
  },
  finishedAway: (time, day = '') => IS_AR
    ? `اكتملت العملية التي بدأتها بينما كانت الصفحة مغلقة، وحُفظ الجدول${day ? ` يوم ${day}` : ''}${time ? ` الساعة ${time}` : ''}.`
    : `The timetable action you started finished while this page was closed; it was saved${day ? ` on ${day}` : ''}${time ? ` at ${time}` : ''}.`,
  finishedSaved: IS_AR ? 'اكتملت العملية التي بدأتها وحُفظ الجدول.' : 'The timetable action you started finished and was saved.',
  finishedNoRun: IS_AR ? 'اكتملت العملية دون حفظ جدول جديد.' : 'It finished without saving a new timetable.',
  savedByOther: owner => IS_AR
    ? `حُفظت النتيجة جدولاً جديداً${owner ? ` بطلب من ${isolate(owner)}` : ''}، ولم تُفتح في هذه الصفحة.`
    : `Saved as a new timetable${owner ? ` by ${isolate(owner)}` : ''}. It is not open on this page.`,
  // A colleague's Save rewrote a timetable in place: no new one was made.
  changesSavedByOther: (owner, here) => {
    if (here) {
      return IS_AR
        ? `حُفظت تغييرات على هذا الجدول${owner ? ` بطلب من ${isolate(owner)}` : ''}، فما يُعرض هنا أقدم منها. افتحه لترى آخر نسخة.`
        : `Changes were saved to this timetable${owner ? ` by ${isolate(owner)}` : ''}, so what is shown here is older. Open it to see the latest version.`;
    }
    return IS_AR
      ? `حُفظت تغييرات على جدول${owner ? ` بطلب من ${isolate(owner)}` : ''}، وهو غير مفتوح في هذه الصفحة.`
      : `Changes were saved to a timetable${owner ? ` by ${isolate(owner)}` : ''}. It is not open on this page.`;
  },
  // A refused Save: it never makes a new timetable, so it says nothing was saved.
  nothingSaved: reason => {
    const end = reason && !/[.!?؟]$/.test(reason.replace(/[\u2066-\u2069]/g, '')) ? '.' : '';
    return IS_AR
      ? `لم يُحفظ شيء${reason ? `: ${reason}${end}` : '.'}`
      : `Nothing was saved${reason ? `: ${reason}${end}` : '.'}`;
  },
  othersRunning: (owner, started = true) => {
    if (!started) {
      return IS_AR
        ? `تنتظر عملية أخرى على الجدول دورها${owner ? ` بطلب من ${isolate(owner)}` : ''}. انتظر حتى تنتهي ثم أعد المحاولة.`
        : `Another timetable action is waiting its turn${owner ? `, requested by ${isolate(owner)}` : ''}. Wait for it to finish, then try again.`;
    }
    return IS_AR
      ? `تجري الآن عملية أخرى على الجدول${owner ? ` بطلب من ${isolate(owner)}` : ''}. انتظر حتى تنتهي ثم أعد المحاولة.`
      : `Another timetable action is running${owner ? `, started by ${isolate(owner)}` : ''}. Wait for it to finish, then try again.`;
  },
  mineRunning: (started = true) => {
    if (!started) return IS_AR ? 'ما زالت عملية بدأتها تنتظر دورها. انتظر حتى تنتهي.' : 'A timetable action you started is waiting its turn. Wait for it to finish.';
    return IS_AR ? 'ما زالت عملية بدأتها قيد التنفيذ. انتظر حتى تنتهي.' : 'A timetable action you started is still running. Wait for it to finish.';
  },
  // Why a Save was turned down, in the page's words.
  // The check compares everything the timetable is built from: courses,
  // rooms, enrollments and policy - so the reason names the source, not a part.
  inputsChanged: IS_AR ? 'تغيّرت بيانات مصدر الجدول بعد آخر فحص' : "the timetable's source data changed after the last check",
  checkRequired: IS_AR ? 'لم تكن التغييرات قد فُحصت' : 'the changes had not been checked',
  // Listed as the live page lists them - a code may carry its own brackets,
  // "CS111 (2)" - and with the step the live page gives, which belongs to the
  // reason and so stays with it, before where the draft is.
  // Load courses lists the running term's courses: no help to a timetable of
  // another one, whose own term is named instead.
  coursesUnavailable: (list, term, running) => IS_AR
    ? `بعض المقررات المختارة ليس لها تسجيلات${running ? '' : ` للفصل ${isolateLtr(term)}`} في الجداول الدراسية المستوردة${list ? `. المقررات غير المتاحة: ${isolateLtr(list)}` : ''}${running ? '. حمّل المقررات لمراجعة القائمة الحالية' : ''}`
    : `some selected courses have no enrollments${running ? '' : ` of term ${term}`} in the imported student timetables${list ? `. Unavailable courses: ${list}` : ''}${running ? '. Load courses to review the current list' : ''}`,
  // One of the registrar's own, found on returning: said to be theirs, so it
  // is never read as the job the page was just showing.
  yoursWhileAway: (time, day = '') => IS_AR
    ? `بينما كانت الصفحة مغلقة، انتهت العملية التي بدأتها${day ? ` يوم ${day}` : ''}${time ? ` الساعة ${time}` : ''}. `
    : `While this page was closed, the action you started${day ? ` on ${day}` : ''}${time ? ` at ${time}` : ''} ended. `,
  solverBusy: holder => IS_AR ? `${holderText(holder)}. أعد المحاولة عند انتهائها.` : `${holderText(holder)}. Try again when it finishes.`,
  checkWaitLive: holder => IS_AR ? `${holderText(holder)}، وستُفحص تغييراتك عند انتهائها.` : `${holderText(holder)}. Your changes will be checked when it finishes.`,
  checkWaitManual: holder => IS_AR ? `${holderText(holder)}. أعد الفحص عند انتهائها.` : `${holderText(holder)}. Check again when it finishes.`,
  saveWait: holder => IS_AR ? `${holderText(holder)}. أعد الحفظ عند انتهائها.` : `${holderText(holder)}. Save again when it finishes.`,
  notStarted: IS_AR ? 'تعذّر على الخادم بدء هذه العملية. لم يُحفظ شيء؛ أعد المحاولة.' : 'The server could not start this action. Nothing was saved; try again.',
  jobNotFound: IS_AR ? 'لم تعد هذه العملية متاحة.' : 'That timetable action is no longer available.',
  runDeleted: IS_AR ? 'حُذف هذا الجدول من «الجداول المحفوظة».' : 'That timetable was deleted from Saved timetables.',
  // Save rewrites the opened timetable, so it is refused once that timetable
  // was saved again or deleted after this page opened it.
  saveTargetChanged: IS_AR
    ? 'حُفظ هذا الجدول مرة أخرى بعد أن فتحته، فلم تُحفظ تغييراتك فوقه. افتحه من «الجداول المحفوظة» لترى آخر نسخة، ثم أعد إجراء تغييراتك.'
    : 'This timetable was saved again after you opened it, so your changes were not saved over it. Open it from Saved timetables to see the latest version, then make your changes again.',
  saveTargetGone: IS_AR
    ? 'حُذف هذا الجدول من «الجداول المحفوظة» بعد أن فتحته، فلم يُحفظ شيء.'
    : 'This timetable was deleted from Saved timetables after you opened it, so nothing was saved.',
  // A saved timetable is of one term, and stays of it.
  saveTermChanged: IS_AR
    ? 'قُرئت قوائم الطلاب من فصل غير فصل هذا الجدول، فلم يُحفظ شيء.'
    : 'The student lists were read from another term than the one this timetable is of, so nothing was saved.',
  termUnknown: IS_AR
    ? 'لا يذكر هذا الجدول المحفوظ الفصل الذي أُعدّ له، فلا يمكن قراءة قوائم طلابه. ابنِ جدولاً جديداً.'
    : 'This saved timetable does not say which term it is of, so its student lists cannot be read. Build a new timetable.',
  // Said where any load failed - beside the timetable on the board, too - so it
  // names the one that was asked for.
  openedGone: IS_AR ? 'الجدول الذي حاولت فتحه حُذف من «الجداول المحفوظة».' : 'The timetable you tried to open has been deleted from Saved timetables.',
  savedGone: IS_AR ? 'الجدول الذي حفظته هذه العملية حُذف من «الجداول المحفوظة».' : 'The timetable this action saved has since been deleted from Saved timetables.',
  noResult: IS_AR ? 'لا توجد نتيجة لهذه العملية.' : 'That timetable action has no result to open.',
};

let _jobFollowSeq = 0;
let _jobFollow = null;       // the follow the panel belongs to
let _jobTicker = null;
let _jobAnnounceTimer = null;

function jobHeaders() {
  return { 'Content-Type': 'application/json', 'X-CSRFToken': getCsrfToken() || CSRF };
}

// One request and its body, bounded as a whole: a connection that goes quiet
// after the headers - a result is about a megabyte - would otherwise stall the
// follow with the builder locked. Resolves to { res, data } or { res, error }
// when the body is not the JSON expected; rejects when nothing usable came back
// in time, which counts as a lost connection.
async function jobRequest(url, options = {}) {
  const controller = typeof AbortController === 'function' ? new AbortController() : null;
  let timer;
  const timeout = new Promise((_, reject) => {
    timer = setTimeout(() => {
      controller?.abort();
      reject(new TypeError('The server did not answer in time.'));
    }, JOB_POLL.timeout);
  });
  const exchange = (async () => {
    const res = await fetch(url, controller ? { ...options, signal: controller.signal } : options);
    try {
      return { res, data: await readExamResponse(res) };
    } catch (error) {
      return { res, error };
    }
  })();
  try {
    return await Promise.race([exchange, timeout]);
  } finally {
    clearTimeout(timer);
  }
}

function jobError(kind, message) {
  const error = new Error(message);
  error.examJobKind = kind;
  return error;
}

const jobPause = ms => new Promise(resolve => setTimeout(resolve, ms));
const followIsCurrent = follow => Boolean(follow) && follow === _jobFollow && follow.seq === _jobFollowSeq;
const jobIsOver = job => ['succeeded', 'failed', 'cancelled'].includes(job?.status);

// Someone else's job - or one of the registrar's own from another tab - holds
// the one lane: Build, Optimize, Fix and Save would only be refused.
function jobLaneHeldByOther() {
  return Boolean(_jobFollow && !_jobFollow.own && !_jobFollow.outcome);
}

function jobLaneChanged() {
  updateLoadedRunActions();
  // A Check turned away while the job held the solver can run now.
  if (_checkState === 'waiting' && _checkWaitLive && !jobLaneHeldByOther()) scheduleDraftCheck({ delay: 0 });
}

function startFollow(job, { own = false, kind = job.kind, origin = null } = {}) {
  clearInterval(_jobTicker);
  clearTimeout(_jobAnnounceTimer);
  if (_jobFollow) clearTimeout(_jobFollow.revealTimer);
  _jobFollowSeq += 1;
  const now = Date.parse(job.now) || Date.now();
  _jobFollow = {
    seq: _jobFollowSeq,
    id: job.id,
    kind,
    own,
    origin,
    mine: own || Boolean(job.mine),
    canCancel: own || Boolean(job.can_cancel),
    owner: job.owner || '',
    job,
    // Elapsed time is measured on the server's clock, not this computer's.
    clockOffset: now - Date.now(),
    startedAt: Date.now(),
    revealedAt: 0,
    stageKey: null,
    revealed: false,
    cancelling: false,
    cancelAnswer: null,
    reconnecting: false,
    signedOut: false,
    refusal: null,
    // Unsaved edits went with the action and exist only in this tab.
    draftAtRisk: false,
    offer: false,
    outcome: null,
    message: '',
    pendingAnnounce: null,
  };
  $('examJobLive').textContent = '';
  clearJobNotice();
  if (!own) jobLaneChanged();
  return _jobFollow;
}

function revealJobPanel(follow, { focus = false } = {}) {
  if (!followIsCurrent(follow) || follow.revealed) return;
  clearTimeout(follow.revealTimer);
  follow.revealed = true;
  follow.revealedAt = Date.now();
  const panel = $('examJobPanel');
  panel.hidden = false;
  paintJobPanel(follow);
  if (!follow.outcome) {
    clearInterval(_jobTicker);
    _jobTicker = setInterval(() => paintJobClock(follow), 1000);
    if (!follow.own) {
      const title = `${jobHeadline(follow)}.`;
      announceJob(follow, follow.mine ? title : `${title} ${ownerNote(follow)}`);
    }
  }
  if (focus) focusJobPanel();
}

// A job not yet started is waiting, not running: its title, its note and its
// clock all say so.
const jobHasStarted = job => Boolean(job.started_at);
function jobHeadline(follow) {
  const titles = jobTitles(follow.kind);
  if (follow.outcome) return titles[follow.outcome] || titles.done;
  if (jobIsOver(follow.job)) return titles.finishing;
  return jobIsWaiting(follow) ? titles.waiting : titles.running;
}
// The page's own job reads 'queued' until its thread takes it; that is a wait
// only once the server says what for. Someone else's queued job has not started.
const jobIsWaiting = follow => follow.job.status === 'queued' && (!follow.own || Boolean(follow.job.waiting_for));
function ownerNote(follow) {
  const job = follow.job;
  return jobHasStarted(job)
    ? JOB_TEXT.startedBy(follow.owner, clockTime(job.started_at))
    : JOB_TEXT.requestedBy(follow.owner, clockTime(job.submitted_at));
}

// The button that started an action is inert while it runs, and focus would
// fall to the page body; the panel is where the action is.
function focusJobPanel() {
  $('examJobTitle').focus({ preventScroll: true });
  $('examJobPanel').scrollIntoView({ block: 'nearest', inline: 'nearest' });
}

function paintJobClock(follow) {
  if (!followIsCurrent(follow) || !follow.revealed) return;
  const job = follow.job;
  // The time it ran, never the time it waited for its turn.
  const started = Date.parse(job.started_at);
  const clock = $('examJobClock');
  const finished = Date.parse(job.finished_at);
  const ended = Boolean(follow.outcome) || jobIsOver(job);
  if (Number.isNaN(started) || (ended && Number.isNaN(finished))) {
    // Not started yet, or an ending the page never saw: no length to state.
    clock.textContent = '';
    return;
  }
  if (ended) {
    clock.innerHTML = `${escapeAttr(JOB_TEXT.took)} <bdi dir="ltr">${duration((finished - started) / 1000)}</bdi>`;
    return;
  }
  clock.innerHTML = `<span class="visually-hidden">${escapeAttr(JOB_TEXT.elapsed)} </span>`
    + `<bdi dir="ltr">${duration((Date.now() + follow.clockOffset - started) / 1000)}</bdi>`;
}

// While the live region cannot be heard - a dialog set aria-hidden on <main>,
// the fullscreen matrix or a menu made the rest of the page inert, a native
// modal is open - what it would say waits, and is said once it can be heard,
// if it is still true then.
function pageHiddenFromAssistiveTech() {
  for (let node = $('examJobLive'); node; node = node.parentElement) {
    if (node.inert || node.hasAttribute('inert') || node.getAttribute('aria-hidden') === 'true') return true;
  }
  // dlg.js un-hides <main> as it starts to close, and gives focus back only as
  // it removes its backdrop: until then the page is not back.
  return Boolean($('examMoveDialog')?.open) || Boolean($('examDepartmentDialog')?.open)
    || Boolean($('examStudentExportDialog')?.open) || Boolean(document.querySelector('.dlg-backdrop'));
}

// `stillTrue`: asked again before a deferred announcement is made - a lost
// connection that came back, or a stage long passed, is not news any more.
function announceJob(follow, text, stillTrue = () => true) {
  if (!followIsCurrent(follow) || !text) return;
  clearTimeout(_jobAnnounceTimer);
  if (pageHiddenFromAssistiveTech()) {
    follow.pendingAnnounce = { text, stillTrue };
    return;
  }
  follow.pendingAnnounce = null;
  $('examJobLive').textContent = text;
}

function pageExposedAgain() {
  if (pageHiddenFromAssistiveTech()) return;
  // A Saved-timetables reload a job ending owed while a dialog was open.
  if (_historyReloadOwed) {
    _historyReloadOwed = false;
    loadHistory();
  }
  const follow = _jobFollow;
  const pending = follow?.pendingAnnounce;
  if (!pending) return;
  follow.pendingAnnounce = null;
  if (!pending.stillTrue()) return;
  // Cleared first, so the same words are heard again.
  $('examJobLive').textContent = '';
  setTimeout(() => { if (followIsCurrent(follow)) $('examJobLive').textContent = pending.text; }, 0);
}

{
  const exposure = new MutationObserver(pageExposedAgain);
  exposure.observe(document.body, { attributes: true, subtree: true, attributeFilter: ['aria-hidden', 'inert', 'open'] });
  // A dlg.js backdrop is a child of <body>: its removal is when focus is back.
  // Its own observer: observing the same node again would replace the options
  // above, not add to them.
  new MutationObserver(pageExposedAgain).observe(document.body, { childList: true });
}

// Saved timetables is reloaded when a job ends, at a moment nobody chose. With
// a dialog open, a re-render would detach the button the dialog gives focus
// back to; the reload waits until the page is back.
let _historyReloadOwed = false;
function reloadHistoryForJob() {
  if (pageHiddenFromAssistiveTech()) _historyReloadOwed = true;
  else loadHistory();
}

function refusalText(follow) {
  const { action, mine } = follow.refusal;
  const job = follow.job;
  return mine
    ? JOB_TEXT.refusedMine(action, jobHasStarted(job))
    : JOB_TEXT.refusedOther(action, follow.owner, clockTime(job.started_at), jobHasStarted(job));
}

// The stored answer of an action that saved nothing, as a reason in the page's
// language: the buckets that did not fit, a known refusal, or the server's own
// words - isolated, so they keep their order inside Arabic.
function jobRefusalReason(data) {
  if (data?.feasibility_error && Array.isArray(data.violations)) {
    return `${T.infeasible} ${infeasibleItems(data.violations).join('; ')}`;
  }
  const code = data?.code || data?.error_code;
  if (code === 'inputs_changed') return JOB_TEXT.inputsChanged;
  if (code === 'check_required') return JOB_TEXT.checkRequired;
  if (code === 'save_target_changed') return JOB_TEXT.saveTargetChanged;
  if (code === 'save_target_gone') return JOB_TEXT.saveTargetGone;
  if (code === 'save_term_changed') return JOB_TEXT.saveTermChanged;
  if (code === 'exam_term_unknown') return JOB_TEXT.termUnknown;
  // Said as a reason, not as the live page's advice: the draft it would speak
  // of may be gone with the page that submitted it. (A job's result carries
  // these codes - execute_exam_action - a lock refusal, a feasibility report,
  // or an error in words.)
  if (code === 'courses_unavailable') {
    return JOB_TEXT.coursesUnavailable(Array.isArray(data.unavailable_courses) ? data.unavailable_courses.map(String).join(', ') : '', data.exam_term, !ofAnotherTerm(data));
  }
  // A lock refusal in the page's language, naming the cell and courses the
  // answer names - never the page's own locks, which may have changed since.
  if (typeof code === 'string' && code.startsWith('exam_locks')) return examLocksRefusal(data).message;
  // An Add refused while the page was closed: in the page's words, naming its
  // courses - the server's own words are English only.
  if (typeof code === 'string' && code.startsWith('add_courses')) return addCoursesRefusal(data).message;
  if (typeof data?.error === 'string' && data.error) return IS_AR ? isolate(data.error) : data.error;
  return '';
}

// Write only what changed: a screen reader's place in the list, and the title
// that has focus, must not be reset every second and a half.
function setJobText(element, text) {
  if (element.textContent !== text) element.textContent = text;
}

function paintJobPanel(follow) {
  if (!followIsCurrent(follow) || !follow.revealed) return;
  const job = follow.job;
  const outcome = follow.outcome;
  // Known to be over - its result still on its way - it is no longer running.
  const over = Boolean(outcome) || jobIsOver(job);
  const panel = $('examJobPanel');
  panel.classList.toggle('is-done', outcome === 'done');
  panel.classList.toggle('is-failed', outcome === 'failed');
  panel.classList.toggle('is-cancelled', outcome === 'cancelled');
  panel.classList.toggle('is-lost', outcome === 'lost');
  panel.classList.toggle('is-refused', outcome === 'refused');
  setJobText($('examJobTitle'), jobHeadline(follow));

  const stages = Array.isArray(job.stages) ? job.stages : [];
  const states = stages.map(stage => (JOB_STATE[stage.state] ? stage.state : 'pending'));
  const list = $('examJobStages');
  const signature = `${over}|${stages.map((stage, index) => `${stage.key}:${states[index]}`).join(',')}`;
  if (list.dataset.signature !== signature) {
    list.dataset.signature = signature;
    list.innerHTML = stages.map((stage, index) => {
      const state = states[index];
      const label = escapeAttr(JOB_STAGE[stage.key] || stage.key);
      // A job that has ended is on no step, whatever its last report said.
      const current = state === 'running' && !over ? ' aria-current="step"' : '';
      return `<li class="et-job-stage is-${state}"${current}>${label}`
        + `<span class="visually-hidden"> (${escapeAttr(JOB_STATE[state])})</span></li>`;
    }).join('');
  }

  const current = job.current && typeof job.current === 'object' ? job.current : null;
  const counted = !outcome && job.status === 'running' && current
    && Number.isFinite(current.done) && Number.isFinite(current.total) && current.total > 0;
  const bar = $('examJobBar');
  if (counted && current.key !== 'balance_invigilators') {
    // A bar only for work the server can count exactly.
    const fraction = Math.max(0, Math.min(1, current.done / current.total));
    if (bar.dataset.stage !== current.key) {
      // A new stage starts from empty; it must not animate back from full.
      const fill = bar.firstElementChild;
      fill.style.transition = 'none';
      bar.style.setProperty('--et-job-fraction', '0');
      void fill.offsetWidth;
      fill.style.transition = '';
      bar.dataset.stage = current.key;
    }
    bar.hidden = false;
    bar.style.setProperty('--et-job-fraction', String(fraction));
    bar.setAttribute('role', 'progressbar');
    bar.setAttribute('aria-label', JOB_STAGE[current.key] || current.key);
    bar.setAttribute('aria-valuemin', '0');
    bar.setAttribute('aria-valuemax', '100');
    bar.setAttribute('aria-valuenow', String(Math.round(fraction * 100)));
    bar.setAttribute('aria-valuetext', JOB_TEXT.count(current));
  } else {
    bar.hidden = true;
    delete bar.dataset.stage;
    for (const name of ['role', 'aria-label', 'aria-valuemin', 'aria-valuemax', 'aria-valuenow', 'aria-valuetext']) bar.removeAttribute(name);
  }

  let detail = '';
  if (outcome) detail = follow.message;
  else if (follow.signedOut) detail = JOB_TEXT.signedOut;
  else if (follow.cancelling) detail = JOB_TEXT.cancelling;
  else if (follow.reconnecting) detail = JOB_TEXT.reconnecting;
  else if (jobIsWaiting(follow)) detail = JOB_TEXT.queued(follow.mine, job.waiting_for);
  else if (counted) detail = JOB_TEXT.count(current);
  setJobText($('examJobDetail'), detail);

  let note = '';
  const tooLate = ['too_late', 'too_late_no_run'].includes(follow.cancelAnswer) && (!outcome || outcome === 'done' || outcome === 'refused');
  // Over, a job is not running for anyone: no refusal, owner line or promise
  // about leaving the page belongs to it.
  if (!over && follow.refusal) note = refusalText(follow);
  else if (follow.cancelAnswer === 'refused' && !over) note = JOB_TEXT.cancelFailed;
  else if (tooLate) note = follow.cancelAnswer === 'too_late' ? JOB_TEXT.cancelTooLate : JOB_TEXT.cancelTooLateNoRun;
  else if (!over && !follow.mine) note = ownerNote(follow);
  else if (!over && follow.own) note = follow.draftAtRisk ? JOB_TEXT.keepOpen : JOB_TEXT.leave;
  else if ((outcome === 'failed' || outcome === 'lost') && follow.id) note = JOB_TEXT.reference(follow.id);
  paintJobNote(follow, note);

  const cancel = $('examJobCancel');
  // Signed out, a Stop would only be refused; over, there is nothing to stop.
  const hideCancel = over || !follow.canCancel || follow.signedOut;
  // A browser drops the keyboard to the page body the moment a focused button
  // is hidden: it moves to the title first, still in the panel.
  if (hideCancel && !cancel.hidden && document.activeElement === cancel) $('examJobTitle').focus({ preventScroll: true });
  cancel.hidden = hideCancel;
  cancel.setAttribute('aria-disabled', String(follow.cancelling));
  $('examJobOpen').hidden = !follow.offer;
  $('examJobClose').hidden = !outcome;
  paintJobClock(follow);

  // Say a new stage once, after a moment, and only the latest; never every
  // tick of a count, and for someone else's job, only its start and end.
  const key = current?.key || null;
  if (!over && follow.mine && key && key !== follow.stageKey) {
    follow.stageKey = key;
    const index = stages.findIndex(stage => stage.key === key);
    clearTimeout(_jobAnnounceTimer);
    _jobAnnounceTimer = setTimeout(() => {
      if (!followIsCurrent(follow) || follow.outcome) return;
      announceJob(follow, JOB_TEXT.step(index + 1, stages.length, JOB_STAGE[key] || key),
        () => follow.stageKey === key && !follow.outcome && !jobIsOver(follow.job));
    }, JOB_POLL.announce);
  }
}

// Signed out, the note is the way back in: a link, kept while the state lasts
// rather than rebuilt on every poll.
function paintJobNote(follow, text) {
  const note = $('examJobNote');
  if (!follow.outcome && follow.signedOut) {
    if (note.dataset.kind === 'sign-in') return;
    note.dataset.kind = 'sign-in';
    const link = document.createElement('a');
    const destination = new URL('/login/', window.location.origin);
    destination.searchParams.set('next', window.location.pathname + window.location.search);
    link.href = destination.href;
    link.target = '_blank';
    link.rel = 'noopener';
    link.textContent = JOB_TEXT.signIn;
    note.replaceChildren(link);
    return;
  }
  if (note.dataset.kind === 'sign-in') {
    const hadFocus = note.contains(document.activeElement);
    delete note.dataset.kind;
    note.textContent = '';
    if (hadFocus) $('examJobTitle').focus({ preventScroll: true });
  }
  setJobText(note, text);
}

const jobEndingText = follow => [jobHeadline(follow), follow.message].filter(Boolean).join('. ');

// End a follow: 'done', 'refused', 'failed', 'cancelled' or 'lost'. The panel
// stays with what happened, announced once, until it is closed or replaced.
// `quiet`: the caller shows the result itself, so a panel never shown stays so.
function finishFollow(follow, job, outcome, message, { quiet = false } = {}) {
  if (!followIsCurrent(follow)) return;
  if (job) follow.job = job;
  follow.outcome = outcome;
  follow.message = message || '';
  follow.cancelling = false;
  follow.reconnecting = false;
  follow.signedOut = false;
  if (quiet && !follow.revealed) {
    hideJobPanel(follow);
    return;
  }
  clearInterval(_jobTicker);
  clearTimeout(_jobAnnounceTimer);
  const panel = $('examJobPanel');
  const focusInPanel = panel.contains(document.activeElement);
  const focusLost = !document.activeElement || document.activeElement === document.body;
  const wasShown = follow.revealed;
  revealJobPanel(follow);
  paintJobPanel(follow);
  announceJob(follow, jobEndingText(follow));
  // After the registrar's own result, the caller takes focus to it.
  const callerMovesFocus = follow.own && outcome === 'done' && !follow.offer;
  if (!callerMovesFocus && (focusInPanel || (focusLost && follow.own))) $('examJobTitle').focus({ preventScroll: true });
  if (!wasShown && follow.own) panel.scrollIntoView({ block: 'nearest', inline: 'nearest' });
  // Shown now, so not again when the page is next opened.
  if (follow.mine && !_jobsEndedHere.has(follow.id)) _jobsEndedHere.set(follow.id, follow.own ? 'own' : follow.metAway ? 'away' : 'followed');
  if (follow.mine && (outcome === 'failed' || outcome === 'cancelled')) markJobSeen(follow.id);
  jobLaneChanged();
}

function hideJobPanel(follow = _jobFollow) {
  if (follow && !followIsCurrent(follow)) return;
  clearInterval(_jobTicker);
  clearTimeout(_jobAnnounceTimer);
  if (follow) clearTimeout(follow.revealTimer);
  $('examJobPanel').hidden = true;
  _jobFollow = null;
  _jobFollowSeq += 1;
  jobLaneChanged();
}

// Wait, but never while the tab is hidden: a hidden tab polls nothing, and the
// moment it is shown again it polls at once.
function jobWait(ms) {
  return new Promise(resolve => {
    if (!document.hidden) {
      setTimeout(resolve, ms);
      return;
    }
    const onVisible = () => {
      if (document.hidden) return;
      document.removeEventListener('visibilitychange', onVisible);
      resolve();
    };
    document.addEventListener('visibilitychange', onVisible);
  });
}

// Resolves to the job's final state, or to null if the panel moved on to
// another job. Throws only when this page can no longer follow it.
async function pollExamJob(follow) {
  let delay = JOB_POLL.first;
  let failures = 0;
  for (;;) {
    await jobWait(delay);
    if (!followIsCurrent(follow)) return null;
    let job;
    try {
      const { res, data, error } = await jobRequest(`/ops/exam-timetable/jobs/${follow.id}/`, { headers: jobHeaders() });
      if (res.status === 404) throw jobError('lost', JOB_TEXT.gone);
      if (res.status === 429) {
        // Polls are not throttled; if something is, wait as long as it asks.
        delay = (Number(res.headers?.get?.('Retry-After')) || 0) * 1000 || JOB_POLL.backoff.at(-1);
        continue;
      }
      if (error) throw error;
      // Access withdrawn, or a request the server will never accept: asking
      // again changes nothing, and "reconnecting" would be a lie.
      if (res.status === 403) throw jobError('lost', JOB_TEXT.noAccess);
      if (res.status >= 400 && res.status < 500 && res.status !== 408) throw jobError('lost', JOB_TEXT.gone);
      if (!res.ok || !data.ok) throw examResponseError(data);
      job = data.job;
    } catch (err) {
      if (!followIsCurrent(follow)) return null;
      if (err.examJobKind) throw err;
      if (err.examRequestKind === 'auth') {
        // Signed out, but the job goes on. Keep asking, slowly: signing in
        // again in another tab shares the cookie, and the next answer resumes.
        // Said once, in the panel, with the way back in - never "retry", which
        // would run a job that is still running a second time.
        if (!follow.signedOut) {
          markSignedOut(follow);
          if (!follow.revealed) revealJobPanel(follow, { focus: follow.own });
        }
        delay = JOB_POLL.slow;
        continue;
      }
      // Anything else is the network or a passing server error: the job may
      // well still be running, so it is never reported as failed for that.
      failures += 1;
      if (failures >= 2 && !follow.reconnecting) {
        follow.reconnecting = true;
        if (!follow.revealed) revealJobPanel(follow, { focus: follow.own });
        paintJobPanel(follow);
        announceJob(follow, JOB_TEXT.reconnecting, () => follow.reconnecting);
      }
      delay = JOB_POLL.backoff[Math.min(failures, JOB_POLL.backoff.length) - 1];
      continue;
    }
    if (!followIsCurrent(follow)) return null;
    failures = 0;
    follow.reconnecting = false;
    follow.signedOut = false;
    follow.job = job;
    follow.owner = job.owner || follow.owner;
    follow.canCancel = follow.own || Boolean(job.can_cancel);
    // Someone has asked it to stop: no second Stop, here or on another page,
    // and no "could not stop it" beside "stopping".
    if (job.stopping) {
      follow.cancelling = true;
      if (follow.cancelAnswer === 'refused') follow.cancelAnswer = null;
    }
    const over = jobIsOver(job);
    if (over) {
      // Ended: a stall reveal now would show a finished job as running, the
      // clock stops at its end, and no stage is announced after it.
      clearTimeout(follow.revealTimer);
      clearInterval(_jobTicker);
      clearTimeout(_jobAnnounceTimer);
    }
    // Shown only once it has been seen running past the threshold, so a short
    // job is known to have ended before anything is shown.
    if (!over && !follow.revealed && Date.now() - follow.startedAt >= JOB_POLL.reveal) revealJobPanel(follow, { focus: follow.own });
    paintJobPanel(follow);
    if (over) return job;
    if (jobIsWaiting(follow) && follow.mine && follow.revealed && !follow.queuedSaid) {
      follow.queuedSaid = true;
      announceJob(follow, JOB_TEXT.queued(true, job.waiting_for), () => jobIsWaiting(follow));
    }
    if (!follow.revealed) delay = JOB_POLL.quick;
    else delay = Date.now() - follow.startedAt > JOB_POLL.slowAfter ? JOB_POLL.slow : JOB_POLL.steady;
  }
}

// Signed out, but the job goes on: said once, in the panel, with the way back
// in. Stop is hidden meanwhile; if it had focus, focus stays in the panel.
function markSignedOut(follow) {
  const hadStop = document.activeElement === $('examJobCancel');
  follow.signedOut = true;
  follow.cancelling = false;
  follow.cancelAnswer = null;
  paintJobPanel(follow);
  if (hadStop) $('examJobTitle').focus({ preventScroll: true });
  announceJob(follow, JOB_TEXT.signedOut, () => follow.signedOut);
}

// The finished action's own answer; asked a few times, because the run is
// already saved and a registrar told only "retry" would save it twice.
async function fetchJobResult(jobId) {
  let delay = 0;
  for (let attempt = 0; attempt < JOB_POLL.resultRetries; attempt += 1) {
    if (delay) await jobWait(delay);
    try {
      const { res, data, error } = await jobRequest(`/ops/exam-timetable/jobs/${jobId}/result/`, { headers: jobHeaders() });
      if (!error) return { res, data };
      if (error.examRequestKind === 'auth') return null;
    } catch (_) {
      // Lost or too slow: asked again below.
    }
    delay = JOB_POLL.backoff[Math.min(attempt, JOB_POLL.backoff.length - 1)];
  }
  return null;
}

// `own`: this page submitted it, so "the timetable on screen" is the one it
// was working on. Seen from anywhere else, no board on screen is involved.
function jobEndMessage(job, mine, own = false, lost = '') {
  const onScreen = own && job.kind !== 'build';
  if (job.status === 'cancelled') {
    return (job.cancelled_by ? JOB_TEXT.cancelledBy(job.cancelled_by, onScreen) : JOB_TEXT.cancelled(onScreen)) + lost;
  }
  if (job.error_code === 'server_restarted') return JOB_TEXT.restarted(mine, lost);
  if (job.error_code === 'timed_out') return JOB_TEXT.timedOut(mine, lost);
  if (job.error_code === 'never_started') return JOB_TEXT.neverStarted(mine, lost);
  if (job.error_code === 'access_changed') return JOB_TEXT.accessChanged(mine, lost);
  const stage = JOB_STAGE[job.current?.key] || jobTitles(job.kind).running;
  return JOB_TEXT.failed(stage, mine, lost);
}

const actionLabel = button => (button?.textContent || '').replace(/\s+/g, ' ').trim();

// Submit an action; resolve to { res, data } exactly as the old single request
// did, whether the server ran it at once or as a job. A refusal because a job
// is running also carries `refusal`: whether the panel now shows that job.
async function submitExamAction(payload, kind, origin) {
  const res = await fetch('/ops/exam-timetable/build/', {
    // Only a page that can follow a job asks for one.
    method: 'POST', headers: { ...jobHeaders(), 'X-Exam-Jobs': '1' }, body: JSON.stringify(payload),
  });
  if (res.status !== 202) {
    const data = await readExamResponse(res);
    if (res.status === 409 && data.error_code === 'job_in_progress') {
      // Show that job where the registrar is looking, with why this action
      // did not start.
      const action = actionLabel(origin);
      const shown = await resumeExamJob({ refusal: { action, mine: Boolean(data.active_job?.mine) }, origin });
      return { res, data, refusal: { shown, action } };
    }
    return { res, data };
  }
  const submitted = await readExamResponse(res);
  return followOwnJob(submitted.job, kind, origin);
}

async function followOwnJob(job, kind, origin) {
  // An ended panel still on screen goes: its buttons must never act on this
  // job, and a short action must not be shown just because one was up already.
  if (_jobFollow?.outcome) hideJobPanel(_jobFollow);
  // An older outcome still owed is superseded: the server offers only the
  // registrar's latest job, and this one is it.
  _ownEndingOwed = null;
  _ownActionsAccepted += 1;
  const follow = startFollow(job, { own: true, kind, origin });
  follow.draftAtRisk = kind === 'save_loaded_changes' || hasUnsavedEdits();
  follow.revealTimer = setTimeout(() => revealJobPanel(follow, { focus: true }), JOB_POLL.stall);
  let final;
  try {
    final = await pollExamJob(follow);
  } catch (err) {
    finishFollow(follow, null, 'lost', err.message);
    reloadHistoryForJob();
    throw err;
  }
  if (!final) throw jobError('superseded', '');
  if (final.status !== 'succeeded') {
    const outcome = final.status === 'cancelled' ? 'cancelled' : 'failed';
    const message = jobEndMessage(final, true, true);
    finishFollow(follow, final, outcome, message);
    throw jobError(outcome, message);
  }
  const fetched = await fetchJobResult(final.id);
  if (!fetched) {
    if (final.result_run_id) {
      // Saved, but its answer never came: offer it, so nobody saves it twice.
      follow.offer = true;
      finishFollow(follow, final, 'done', JOB_TEXT.savedUnfetched);
      reloadHistoryForJob();
      throw jobError('unfetched', JOB_TEXT.savedUnfetched);
    }
    finishFollow(follow, final, noRunOutcome(final), JOB_TEXT.unfetchedNoRun);
    throw jobError('unfetched', JOB_TEXT.unfetchedNoRun);
  }
  if (follow.revealed) await jobPause(Math.max(0, follow.revealedAt + JOB_POLL.minShown - Date.now()));
  const revealed = follow.revealed;
  const { res, data } = fetched;
  if (res.ok && data.ok && data.run_id) finishFollow(follow, final, 'done', JOB_TEXT.savedOwn, { quiet: true });
  // A Fix with nothing it could move saves nothing; the report says why.
  else if (res.ok && data.ok && data.saved === false && revealed) finishFollow(follow, final, 'done', final.kind === 'optimize_loaded' ? (isPlainObject(data.optimisation) || isPlainObject(data.minimum_change) ? JOB_TEXT.optimiseNoBetter : T.optimizeNoBetter) : JOB_TEXT.noMoves);
  // Any other answer - inputs the action refused - is reported as it always was.
  else hideJobPanel(follow);
  return { ...fetched, revealed };
}

// A success that saved no run: a Fix with nothing to move finished; anything
// else was the action turning the request down.
// Optimize ends the same way when it finds nothing better than the board.
const noRunOutcome = job => (['minimum_change_repair', 'optimize_loaded'].includes(job.kind) && !job.refused ? 'done' : 'refused');

// On page load, on a Check the solver turned away, or refused because a job is
// running: follow the job that holds the lane without taking the builder, or
// show how the registrar's own latest job ended while the page was closed.
// Resolves to 'shown' once the panel shows it, 'ended' if the job it would
// show has ended, or 'unknown' if the server could not say; the job is then
// followed in the background.
async function resumeExamJob({ refusal = null, origin = null, owed = null } = {}) {
  let job;
  let ownEnding = null;
  // Asked about by id, the ending this page was promised is kept past the
  // server's hour: it was news when the page was given it.
  const url = `/ops/exam-timetable/jobs/active/${owed ? `?owed=${encodeURIComponent(owed)}` : ''}`;
  try {
    const { res, data } = await jobRequest(url, { headers: jobHeaders() });
    if (!res.ok || !data) return 'unknown';
    job = data.job;
    ownEnding = data.ending?.mine ? data.ending : null;
  } catch (_) {
    return 'unknown';
  }
  const current = _jobFollow;
  if (current && !current.outcome) {
    // Already following it: say why this action did not start.
    if (refusal && (!job || job.id === current.id)) {
      tellRefusal(current, refusal, origin);
      return 'shown';
    }
    return 'unknown';
  }
  if (!job) return 'ended';
  if (jobIsOver(job)) {
    // Between the refusal and this answer it ended: nothing holds the lane. An
    // ending already on screen is not replaced by an older one.
    // The ending owed, with the panel taken meanwhile: it waits for the panel.
    if (owed && current && String(job.id) === owed) return 'deferred';
    if (refusal || !job.mine || current || _jobsSeenHere.has(String(job.id))) return 'ended';
    await showJobEnding(job, null);
    return 'shown';
  }
  const follow = startFollow(job, { origin });
  if (!job.mine && ownEnding) _ownEndingOwed = String(ownEnding.id);
  revealJobPanel(follow);
  if (refusal) tellRefusal(follow, refusal, origin);
  watchJob(follow);
  return 'shown';
}

function tellRefusal(follow, refusal, origin) {
  if (!followIsCurrent(follow)) return;
  follow.refusal = refusal;
  if (origin) follow.origin = origin;
  if (!follow.revealed) revealJobPanel(follow);
  paintJobPanel(follow);
  focusJobPanel();
  announceJob(follow, refusalText(follow));
}

async function watchJob(follow) {
  let final;
  try {
    final = await pollExamJob(follow);
  } catch (err) {
    finishFollow(follow, null, 'lost', err.message);
    reloadHistoryForJob();
    return;
  }
  if (!final || !followIsCurrent(follow)) return;
  reloadHistoryForJob();
  await showJobEnding(final, follow);
}

// A registrar back while someone else's job ran was promised their own outcome
// on return. Once that job's ending is closed, or its timetable opened - the
// panel free - the server is asked again about it: what it says then is
// current (seen elsewhere meanwhile, or its run deleted, it is not offered).
// An action of their own supersedes it (followOwnJob). An answer that does not
// come is asked for again, a few times; the panel taken meanwhile, it waits.
let _ownEndingOwed = null;      // the id of that job
let _ownActionsAccepted = 0;
async function offerPendingOwnEnding() {
  const owed = _ownEndingOwed;
  if (!owed) return;
  _ownEndingOwed = null;
  const actions = _ownActionsAccepted;
  for (let attempt = 0; ; attempt += 1) {
    const shown = await resumeExamJob({ owed });
    // An action of their own since has superseded it.
    if (actions !== _ownActionsAccepted) return;
    // The panel taken meanwhile, or no answer over and over: still owed, and
    // asked for when the panel is next free.
    const waits = shown === 'deferred' || (shown === 'unknown' && (_jobFollow || attempt >= JOB_POLL.backoff.length));
    if (waits) {
      if (!_ownEndingOwed) _ownEndingOwed = owed;
      return;
    }
    if (shown !== 'unknown') return;
    await jobWait(JOB_POLL.backoff[attempt]);
  }
}

// Jobs this page has marked seen: never offered again, whatever a lost or
// slower acknowledgement leaves the server saying. (Reading a job's answer
// needs no entry: the server acknowledges it before answering.) An ending only
// drawn is not acknowledged: replaced before the registrar acted on it, it is
// offered again once the panel is free.
const _jobsSeenHere = new Set();
// Jobs of the registrar's own this page has shown, by how it first met them:
// 'own' (asked for here), 'followed' (from another page), 'away' (found on
// opening). Shown again, they are not news "from while the page was closed",
// and their next step is the one they first had.
const _jobsEndedHere = new Map();

// How a job this page did not submit ended: followed here, or found on opening.
async function showJobEnding(job, follow) {
  const mine = Boolean(job.mine);
  // Met before on this page, it is not news from while the page was closed.
  const met = _jobsEndedHere.get(job.id);
  if (job.status === 'succeeded' && job.has_run) {
    // A saved timetable: open it here, or leave it in Saved timetables.
    let message = job.kind === 'save_loaded_changes'
      ? JOB_TEXT.changesSavedByOther(job.owner, String(job.result_run_id) === String(_currentRunId))
      : JOB_TEXT.savedByOther(job.owner);
    if (mine) {
      message = follow || met
        ? JOB_TEXT.finishedSaved
        : JOB_TEXT.finishedAway(clockTime(job.finished_at), jobDay(job.finished_at, job.now));
    }
    offerJobResult(job, message, follow);
    return;
  }
  // Found on opening, the registrar's own is said to be theirs - and the draft
  // it took is only on the page that asked for it.
  const away = !follow && mine && !met ? JOB_TEXT.yoursWhileAway(clockTime(job.submitted_at), jobDay(job.submitted_at, job.now)) : '';
  const how = follow ? (follow.own ? 'own' : 'followed') : (met || 'away');
  const lost = mine && how === 'away' && !['build', 'add_courses'].includes(job.kind) ? JOB_TEXT.draftGone : '';
  if (job.status === 'succeeded') {
    // Ended without a new timetable. The registrar's own is told why: its
    // stored answer (fetching it also marks it seen), and what to do next.
    const outcome = noRunOutcome(job);
    // Save never makes a new timetable, so its refusal is not "no new timetable";
    // a refusal about the timetable it rewrites is a whole sentence already.
    const notSaved = (reason, code = null) => {
      if (['save_target_changed', 'save_target_gone'].includes(code)) return reason;
      return job.kind === 'save_loaded_changes' ? JOB_TEXT.nothingSaved(reason) : JOB_TEXT.notSaved(reason);
    };
    let message = outcome === 'done' ? (job.kind === 'optimize_loaded' ? T.optimizeNoBetter : JOB_TEXT.movedNothing) : notSaved('');
    let next = '';
    if (mine) {
      const fetched = await fetchJobResult(job.id);
      if (fetched && !(fetched.res.ok && fetched.data?.ok)) {
        const code = fetched.data?.code || fetched.data?.error_code;
        message = notSaved(jobRefusalReason(fetched.data), code);
        if (['inputs_changed', 'check_required'].includes(code)) next = JOB_TEXT.recheck[how];
      }
    } else {
      message += JOB_TEXT.actionsFree;
    }
    endShownJob(job, follow, outcome, away + message + lost + next);
    return;
  }
  const outcome = job.status === 'cancelled' ? 'cancelled' : 'failed';
  endShownJob(job, follow, outcome, away + jobEndMessage(job, mine, false, mine ? lost : '') + (mine ? '' : JOB_TEXT.actionsFree));
}

// End the follow it was watched on; one found on opening takes the panel only
// if nothing else has taken it meanwhile.
function endShownJob(job, follow, outcome, message) {
  if (follow) {
    finishFollow(follow, job, outcome, message);
  } else if (!_jobFollow) {
    const found = startFollow(job);
    found.metAway = true;
    finishFollow(found, job, outcome, message);
  }
}

function offerJobResult(job, message, follow = null) {
  // Its timetable already on the board - opened from Saved timetables before
  // this page heard the job had ended: nothing to offer, and "not open on this
  // page" would be untrue. The news has been taken up.
  // A Save from elsewhere rewrote that timetable in place: the board here is
  // older than it, so it is offered, never taken as already shown.
  const rewroteThisOne = job.kind === 'save_loaded_changes' && !(follow && follow.own);
  if (!rewroteThisOne && job.result_run_id != null && String(job.result_run_id) === String(_currentRunId)) {
    if (job.mine) markJobSeen(job.id);
    if (follow && followIsCurrent(follow)) {
      const hadFocus = $('examJobPanel').contains(document.activeElement);
      hideJobPanel(follow);
      if (hadFocus) focusPastJobPanel();
      offerPendingOwnEnding();
    }
    return;
  }
  const focusInPanel = $('examJobPanel').contains(document.activeElement);
  const offer = follow && followIsCurrent(follow) ? follow : startFollow(job);
  clearInterval(_jobTicker);
  offer.job = job;
  offer.offer = true;
  offer.outcome = 'done';
  offer.message = message;
  offer.cancelling = false;
  offer.reconnecting = false;
  if (offer.mine && !_jobsEndedHere.has(offer.id)) _jobsEndedHere.set(offer.id, offer.own ? 'own' : follow ? 'followed' : 'away');
  revealJobPanel(offer);
  paintJobPanel(offer);
  announceJob(offer, jobEndingText(offer));
  // Stop, which may have had focus, is gone now.
  if (focusInPanel) $('examJobTitle').focus({ preventScroll: true });
  jobLaneChanged();
}

function markJobSeen(jobId) {
  _jobsSeenHere.add(String(jobId));
  jobRequest(`/ops/exam-timetable/jobs/${jobId}/seen/`, { method: 'POST', headers: jobHeaders() }).catch(() => {});
}

$('examJobCancel')?.addEventListener('click', async () => {
  const follow = _jobFollow;
  if (!follow?.revealed || follow.outcome || follow.cancelling || !follow.canCancel) return;
  if (!follow.mine) {
    // Stopping a colleague's work: say whose, and that they will be told.
    const started = jobHasStarted(follow.job);
    const since = Date.parse(started ? follow.job.started_at : follow.job.submitted_at);
    const confirmed = await dlg.confirm({
      title: JOB_TEXT.stopOther.title(follow.owner),
      body: JOB_TEXT.stopOther.body(follow.owner, duration((Date.now() + follow.clockOffset - since) / 1000), started),
      icon: 'warning',
      confirmLabel: JOB_TEXT.stopOther.confirm,
      cancelLabel: JOB_TEXT.stopOther.keep,
      confirmClass: 'danger',
      // Resolved once focus is back on Stop, so what follows moves it on.
      waitForClose: true,
    });
    if (!followIsCurrent(follow)) {
      // The panel moved on while the dialog was open - its run opened on the
      // board, or an owed ending of mine took it - and the dialog gave focus
      // back to a Stop that is hidden: in a browser, to nothing.
      const at = document.activeElement;
      const lost = !at || at === document.body || ($('examJobPanel').contains(at) && Boolean(at.closest('[hidden]')));
      if (lost) {
        if ($('examJobPanel').hidden) focusPastJobPanel();
        else $('examJobTitle').focus({ preventScroll: true });
      }
      return;
    }
    if (follow.outcome) {
      // It ended while the dialog was open (its ending is said as the page
      // comes back); Stop, where the dialog returns focus, is gone.
      $('examJobTitle').focus({ preventScroll: true });
      return;
    }
    if (!confirmed || follow.cancelling) return;
  }
  follow.cancelling = true;
  follow.cancelAnswer = null;
  paintJobPanel(follow);
  announceJob(follow, JOB_TEXT.cancelling, () => follow.cancelling);
  let answer = 'refused';
  try {
    const { res, data, error } = await jobRequest(`/ops/exam-timetable/jobs/${follow.id}/cancel/`, { method: 'POST', headers: jobHeaders() });
    // Signed out, the request lands on the sign-in page - a 200 that stopped nothing.
    if (error?.examRequestKind === 'auth') answer = 'signed_out';
    else if (res.ok && !error) answer = 'accepted';
    else if (res.status === 409) {
      // It ended first. Only a success that saved something was "saved"; any
      // other ending the next poll reports as it is.
      const ended = data?.job;
      if (ended?.status === 'succeeded') answer = ended.has_run ? 'too_late' : 'too_late_no_run';
      else answer = 'ended';
    }
  } catch (_) {
    answer = 'refused';
  }
  // Accepted: it stays "stopping" until the job itself says it stopped.
  if (answer === 'accepted' || !followIsCurrent(follow) || follow.outcome) return;
  if (answer === 'signed_out') {
    markSignedOut(follow);
    return;
  }
  // A stop sent from elsewhere has reached it meanwhile: it is stopping anyway.
  if (answer === 'refused' && follow.job?.stopping) return;
  follow.cancelling = false;
  follow.cancelAnswer = answer === 'ended' ? null : answer;
  paintJobPanel(follow);
  if (answer === 'refused') announceJob(follow, JOB_TEXT.cancelFailed);
  else if (answer === 'too_late') announceJob(follow, JOB_TEXT.cancelTooLate);
  else if (answer === 'too_late_no_run') announceJob(follow, JOB_TEXT.cancelTooLateNoRun);
});

$('examJobOpen')?.addEventListener('click', async () => {
  const follow = _jobFollow;
  const open = $('examJobOpen');
  // Never the run already on the board: an offer is not drawn for it
  // (offerJobResult), and loading it from anywhere takes the offer up
  // (settleJobPanel).
  if (!follow?.revealed || !follow.offer || !follow.job?.result_run_id || open.getAttribute('aria-disabled') === 'true') return;
  // aria-disabled, not disabled: focus stays on the button while it loads.
  open.setAttribute('aria-disabled', 'true');
  try {
    // loadRun asks before discarding a draft; if the registrar keeps it, the
    // offer stays, and nothing has been marked seen. Opened - or found deleted -
    // loadRun settles the panel.
    await loadRun(follow.job.result_run_id, { addReport: follow.job.kind === 'add_courses', optimiseReport: follow.job.kind === 'optimize_loaded' });
  } finally {
    open.setAttribute('aria-disabled', 'false');
  }
});

// The board shows another timetable now, or none: a panel offering the one on
// the board has been taken up, and one saying the registrar's own result "is
// open below" no longer is true.
function settleJobPanel() {
  const follow = _jobFollow;
  if (!follow?.revealed || !follow.outcome || !followIsCurrent(follow)) return;
  const onBoard = String(follow.job?.result_run_id) === String(_currentRunId);
  const stale = follow.offer ? onBoard : follow.own && follow.outcome === 'done' && follow.job?.result_run_id != null && !onBoard;
  if (!stale) return;
  if (follow.offer && follow.mine) markJobSeen(follow.id);
  hideJobPanel(follow);
  offerPendingOwnEnding();
}

// The timetable a panel names was deleted: nothing is left to open, and the
// panel says so instead of offering it, or calling it open below. A load
// that found it gone has already said so aloud, so that one repaints quietly.
function jobRunGone(runId, { announce = true } = {}) {
  const follow = _jobFollow;
  if (!follow?.revealed || !followIsCurrent(follow) || !(follow.offer || follow.outcome === 'done')) return;
  if (String(follow.job?.result_run_id) !== String(runId)) return;
  const hadOpen = document.activeElement === $('examJobOpen');
  if (follow.offer && follow.mine) markJobSeen(follow.id);
  follow.offer = false;
  follow.message = JOB_TEXT.runDeleted;
  paintJobPanel(follow);
  if (announce) announceJob(follow, follow.message);
  // Open, which had focus, is gone.
  if (hadOpen) $('examJobTitle').focus({ preventScroll: true });
}

// Where the keyboard goes when the panel it was in goes: the button that
// started the job if it can take it, else the board, else the setup.
function focusPastJobPanel(origin = null) {
  const usable = element => element && !element.disabled && !element.closest('[inert], [hidden], .d-none, details:not([open])');
  const fallback = $(examView() === 'setup' ? 'examSetupDetails' : 'examEditHeading');
  const target = usable(origin) ? origin : fallback;
  if (!target) return;
  if (!target.matches('button, a, input, select, textarea, summary')) target.setAttribute('tabindex', '-1');
  // Scrolled to: the button that started it is usually far below the panel.
  target.focus();
}

$('examJobClose')?.addEventListener('click', () => {
  const follow = _jobFollow;
  if (!follow?.revealed) return;
  if (follow.offer && follow.mine) markJobSeen(follow.id);
  const origin = follow.origin;
  hideJobPanel(follow);
  focusPastJobPanel(origin);
  offerPendingOwnEnding();
});

// A job's outcome, or a refusal because one is running, is news, not an error,
// and it is said once, where the registrar is looking.
function reportJobOutcome(err) {
  // The registrar's own job: the panel shows how it ended, and says it.
  if (err.examJobKind) {
    setupSays('');
    return;
  }
  // A Save the busy solver turned away: the board's check line says it.
  if (err.examRequestKind === 'solver-busy') {
    setupSays(err.message);
    return;
  }
  // Refused because a job holds the lane: the panel says so when it could
  // show that job. When the job had already ended, nothing waits any more.
  const refusal = err.examRefusal;
  if (refusal?.shown === 'shown') {
    setupSays('');
    return;
  }
  showJobNotice(refusal?.shown === 'ended' ? JOB_TEXT.refusedEnded(refusal.action) : err.message);
}

// The setup's own status line says news while the setup is open. Away from it,
// news goes to the board, and is said aloud there.
function showJobNotice(message) {
  if (examView() === 'setup') {
    setupSays(message, 'info', true);
    $('etStatus').dataset.jobNotice = message;
    return;
  }
  setupSays('');
  const notice = $('examEditorNotice');
  notice.textContent = message;
  notice.hidden = false;
  $('examJobLive').textContent = message;
}

function clearJobNotice() {
  const notice = $('examEditorNotice');
  if (notice) {
    notice.hidden = true;
    notice.textContent = '';
  }
  // Said in the status line instead, it goes the same way - and only if the
  // line still says it.
  const status = $('etStatus');
  if (status?.dataset.jobNotice !== undefined) {
    const stillSaysIt = status.textContent === status.dataset.jobNotice;
    delete status.dataset.jobNotice;
    // Written over since by something else: that is not the notice's to clear.
    if (stillSaysIt) setupSays('');
  }
}

// ``prepared``: a payload already built and checked (Add courses builds it
// before its list closes, so a refusal keeps the registrar's ticks).
async function runLoadedRunAction(mode, button, busyText, successText, prepared = null) {
  if (_builderBusy) return;
  clearRepairReport();
  clearJobNotice();
  let payload = prepared || collectLoadedRunPayload(mode);
  if (!payload) return;
  cancelDraftChecks();
  let focusAfterAction = false;
  button.disabled = true;
  setBuilderBusy(true);
  setupSays(busyText);
  try {
    if (mode === 'save_loaded_changes') {
      if (_evaluatedEditorSignature !== editorSignature() || !_currentResultData?.input_fingerprint) {
        if (!await refreshDraftImpact({ force: true })) throw _checkRequestError || new Error(_checkError || (IS_AR ? 'تحقق من التغييرات قبل الحفظ.' : 'Check changes before saving.'));
      }
      if (!_reviewedInputFingerprint || _currentResultData.input_fingerprint !== _reviewedInputFingerprint) {
        _checkState = 'review';
        throw new Error(lockChangesSinceSave().length ? LOCK_TEXT.reviewBeforeSave : IS_AR ? 'تغيّرت بيانات المصدر أو لم يتم التحقق منها. انقر «تحقق من التغييرات» لمراجعتها قبل الحفظ.' : 'Source data changed or has not been reviewed. Click Check changes to review it before saving.');
      }
      payload = collectLoadedRunPayload(mode);
      if (!payload) return;
      payload.expected_input_fingerprint = _currentResultData.input_fingerprint;
    }
    payload.editor_revision = _editorRevision;
    const { res, data, revealed, refusal } = await submitExamAction(payload, mode, button);
    // The panel moved the view to the top of the page: bring the registrar back
    // to the board, where the result - or the report of why nothing moved - is.
    focusAfterAction = Boolean(revealed);
    if (!res.ok || !data.ok) {
      if (data.error_code === 'inputs_changed') {
        _evaluatedEditorSignature = null;
        _checkState = 'error';
        _checkError = data.error;
      }
      throw Object.assign(examResponseError(data), { examRefusal: refusal });
    }
    clearExamRequestError('save-optimize');
    clearExamCourseSourceError();
    if (data.saved === false) {
      // The repair moved nothing, so the server saved nothing: the board on
      // screen - and any unsaved drags on it - is still the registrar's draft.
      setupSays(mode === 'optimize_loaded' ? T.optimizeNoBetter : T.repairUnchanged);
      if (data.minimum_change) showRepairReport(data.minimum_change, { saved: false });
      if (data.optimisation) showOptimisationReport(data.optimisation, { saved: false, panelShown: Boolean(revealed) });
      return;
    }
    hydrateHeaderFromRun({ ...data, label: payload.label });
    renderResults(data);
    _loadedRunForRebuild = true;
    _scheduleHasDraftMoves = false;
    updatePinBar();
    updateLoadedRunActions();
    // Optimize saved something other than a better timetable (pins, locks,
    // links, settings or courses changed): never call that an optimised run.
    const notOptimised = mode === 'optimize_loaded' && isPlainObject(data.optimisation) && data.optimisation.improved !== true;
    setupSays(mode === 'add_courses' ? addCoursesStatus(data.add_courses) : (notOptimised ? T.timetableSaved : successText), 'done');
    // renderResults collapses the setup section that holds etStatus, so the
    // repair report goes to the editing area where it stays visible.
    if (data.minimum_change) showRepairReport(data.minimum_change);
    if (mode === 'optimize_loaded' && data.optimisation) showOptimisationReport(data.optimisation);
    if (mode === 'add_courses') {
      // Saved: the ticks were used.
      _addSent = null;
      clearExamRequestError('add-courses');
      if (data.add_courses) showAddCoursesReport(data.add_courses);
    }
    loadHistory();
  } catch (err) {
    if (err.examJobKind || err.examInfo) reportJobOutcome(err);
    else {
      setupSays(T.error + ': ' + showExamRequestError(err, 'save-optimize'), 'critical');
    }
  } finally {
    button.disabled = false;
    setBuilderBusy(false);
    updateLoadedRunActions();
    // The panel moved the view away, so the result is brought back; otherwise
    // the viewport stays, and focus never stays on the body after the button
    // that had it went inert.
    if (focusAfterAction) focusExamEditor();
    else if (document.activeElement === document.body) {
      // Save disables itself once nothing is unsaved; the board keeps focus then.
      // An Improve choice hands back to the menu's button: the menu is closed.
      const target = menuReturnPoint(button);
      if (target && !target.disabled && !target.closest('[hidden], .d-none')) target.focus({ preventScroll: true });
      else focusExamView();
    }
  }
}

$('saveLoadedBtn')?.addEventListener('click', () => {
  runLoadedRunAction('save_loaded_changes', $('saveLoadedBtn'), T.savingLoaded, T.savedChanges);
});

$('optimizeLoadedBtn')?.addEventListener('click', () => {
  runLoadedRunAction('optimize_loaded', $('optimizeLoadedBtn'), T.optimizing, T.optimized);
});

$('minChangeBtn')?.addEventListener('click', () => {
  runLoadedRunAction('minimum_change_repair', $('minChangeBtn'), T.repairing, T.repaired);
});

let _programCourses = {};   // { programName: Set([course_code, ...]) }

/* ── Fixed exam times: identity is stable even when display suffixes change. ── */
let _pinnedCourses = {};    // course_identity → { course_code, course_identity, course_name, day, period }
let _courseMetadata = {};

/* ── Linked exams: courses examined as one exam, keyed by identity. ── */
// Each link is { members: [{ course_identity, course_code, course_name }] },
// in the order the registrar made them: that order is the request's, so a
// refusal naming linked_exams[i] names the row the registrar sees.
let _linkedExams = [];
let _pendingLinkMembers = [];  // identities chosen in the picker, not linked yet
let _linkError = null;         // the server's refusal, while the links it judged stand
let _linkNotice = null;        // { text, error, key } said after a link action, while `key` holds
let _linkDialog = null;        // { identities, options } while the time is chosen

/* ── Locked days and periods: editor state, saved with the timetable like pins and links. ── */
// Each lock is { day, period?, day_identity }: a whole day, or one period of
// it, by the header's own labels. A lock keeps what the SAVED run holds there -
// exams, rooms, invigilators - so a new or changed lock needs a Check, then a Save.
let _examLocks = [];
// After Load courses from a saved run with locks, the run a Build keeps them
// from: { runId, run } - the saved run, whose cells and exams the Build keeps.
let _lockSource = null;
// A lock keeps saved rooms: a run saved without rooms gets them on its next
// Check and Save first.
let _roomsForLocks = false;

/* ── Current run ID (for export) ── */
let _currentRunId = null;

/* ── The running term, as the server said it last ("1448/1") ── */
// A new timetable is of this one. An opened one is of its own, whichever runs
// by now: every answer about a timetable names both.
let _runningTerm = $('examCoursesTerm').textContent;
const ofAnotherTerm = data => Boolean(data?.exam_term) && data.exam_term !== data.running_term;

/* ── KPI drilldown data ── */
let _drillData = { conflicts: [], overload: [], heavy: [], 'thin-courses': [], 'thin-clash': [] };
let _slotsByIndex = {};
let _currentResultData = null;
let _draftImpactSeq = 0;
let _loadedRunForRebuild = false;
let _scheduleHasDraftMoves = false;
let _builderBusy = false;
let _savedEditorSignature = null;
let _observedEditorSignature = null;
let _evaluatedEditorSignature = null;
let _savedResultData = null;
let _evaluatedReportDirty = false;
let _evaluatedInputsChanged = false;
let _reviewedInputFingerprint = null;
let _editorRevision = 0;
let _repairReportRevision = null;  // the board revision the repair report describes
let _renderingResults = false;
let _checkState = 'checked';
let _checkError = '';
// A 'waiting' Check from live update tries again by itself; one the registrar
// asked for (Check, Save) waits for them to ask again.
let _checkWaitLive = false;
let _checkRequestError = null;
let _sourceCoursesRejected = false;
let _sourceRebuildRequired = false;
let _checkTimer = null;
let _checkPromise = null;
let _queuedCheck = false;
let _undoCommands = [];
let _redoCommands = [];
let _moveCourseCode = null;
// The exam side panel: the exam it shows, by code, and the run it
// opened on (another run on the board closes it).
let _inspectorCode = null;
let _inspectorRunId = null;
let _inspectorSharedAll = false;
let _inspectorTimesAll = false;
// Its other times: one request at a time, for one exam on one board. `data`
// is the answer for `signature`, which the Move dialog reuses for that board.
const _inspectorRank = { seq: 0, code: null, signature: null, data: null, timer: null, controller: null };
// The options the panel lists, by the index each button carries.
let _inspectorOptions = [];
let _foundExamIdentity = null;
// The phone's day agenda: the day it shows, and the run that day
// belongs to (another run opens on its first day with exams).
let _agendaDay = null;
let _agendaRunId;
let _drillCourseMetadata = new Map();
// The exams the last checked report keeps in locked cells, by code: a report
// row made only of them gets a lock mark.
let _drillLockedCodes = new Set();
let _departmentContext = null;
let _departmentRequestToken = 0;
let _departmentBusy = false;
let _savedRunsTotal = null;  // saved runs anywhere, once history answers
const LIVE_UPDATE_KEY = 'exam-timetable-live-update';
const LIVE_UPDATE_DELAY = 450;
const examReview = window.ExamReview?.createController({ document, isArabic: IS_AR });
if ($('examLiveUpdate')) {
  try { $('examLiveUpdate').checked = localStorage.getItem(LIVE_UPDATE_KEY) !== 'off'; } catch (_) { $('examLiveUpdate').checked = true; }
}

// Snapshot the inputs and placements that determine the exported timetable.
// Reverting an edit restores export availability without creating another run.
function editorSignature() {
  const periods = [...document.querySelectorAll('#etPeriodsRepeater .et-period-row')]
    .map(row => [row.querySelector('.et-period-start').value.trim(), row.querySelector('.et-period-end').value.trim()]);
  const courses = getCheckedCourseEntries().map(course => [course.course_code, course.course_identity]).sort();
  const pins = Object.values(_pinnedCourses).map(pin => [pin.course_identity, pin.day, pin.period]).sort();
  // A link edit is a timetable edit: it needs a Check before Save.
  const links = linkSignature();
  // So is a lock: by day and period, never by course code.
  const locks = lockSignatureOf(_examLocks);
  const placements = (_currentResultData?.schedule || []).map(entry =>
    [entry.course_identity || entry.course_code, entry.day, entry.period]).sort();
  return JSON.stringify({
    label: $('etLabel').value.trim(),
    days: generateDayLabels(), dayCount: $('etNumDays').value.trim(), periods,
    maxPerDay: $('etMaxPerDay').value.trim(),
    programs: getCheckedValues('progList').sort(), sections: checkedGroups(),
    relaxThin: $('etRelaxThin').checked,
    thinThreshold: $('etRelaxThin').checked ? $('etThinThreshold').value.trim() : '',
    randomize: $('etRandomize').checked, courses, pins, links, locks, placements,
    // Rooms asked for, so that the run can be locked: a change to Save.
    ...(_roomsForLocks ? { rooms: 'assign' } : {}),
  });
}

// QA added after runs were already saved. Each is a pure function of the
// placements (editorSignature, and the schedule below) and the enrolments
// (input_fingerprint), so a Check measuring it for the first time on an old
// run changes nothing the registrar decided: it must not read as unsaved.
const QA_ADDED_AFTER_SAVED_RUNS = ['multi_exam_day_students', 'same_day_exam_pairs'];

// Compare the saved report with a fresh evaluation, excluding timestamps.
// Inputs can change while placements stay identical; that still needs a save.
// ``unrecorded`` names QA keys the saved report never measured.
function reportSignature(data, unrecorded = []) {
  const qa = { ...(data.qa || {}) };
  for (const key of unrecorded) delete qa[key];
  // Building may omit empty room QA; fixed-placement evaluation authors it.
  // Normalize equivalent defaults without hiding real capacity/staffing changes.
  qa.rooms = {
    rooms_available: 0, rooms_used: 0, total_demand: 0, total_capacity_used: 0, avg_utilization: 0,
    unassigned_room_sections: [], room_double_bookings: [], invigilators_per_day: {},
    invigilators_total: 0, invigilators_total_M: 0, invigilators_total_F: 0,
    ...(qa.rooms || {}),
  };
  qa.room_feasibility_violations ??= [];
  // This records how a prior optimizer reached its result, not its current QA.
  delete qa.rebalance_moves;
  const stable = value => {
    if (Array.isArray(value)) return value.map(stable);
    if (!value || typeof value !== 'object') return value;
    return Object.fromEntries(Object.keys(value).sort().filter(key => !['snapshot_timestamp', 'created_at', 'generated_at'].includes(key)).map(key => [key, stable(value[key])]));
  };
  return JSON.stringify(stable({
    qa, courses_count: data.courses_count, students_count: data.students_count,
    operations_snapshot: data.operations_snapshot || null,
    conflicts_count: data.conflicts_count, conflicts: data.conflicts || [], credit_map: data.credit_map || {},
    section_enrollment: data.section_enrollment || {}, primary_status: data.primary_status, status_flags: data.status_flags || [],
    schedule: (data.schedule || []).map(entry => ({ identity: entry.course_identity || entry.course_code,
      day: entry.day, period: entry.period, rooms: entry.rooms || [] })).sort((a, b) => a.identity.localeCompare(b.identity)),
  }));
}

function hasUnsavedEdits() {
  return Boolean(_currentResultData && _savedEditorSignature !== null
    && (editorSignature() !== _savedEditorSignature || _evaluatedReportDirty));
}

function needsExamSourceRebuild() {
  return Boolean(_currentResultData && (_sourceRebuildRequired || _currentResultData.enrollment_source !== 'scraper_timetable'));
}

function updateExportState() {
  const button = $('exportXlsx');
  const sourceBlocked = needsExamSourceRebuild() || _sourceCoursesRejected;
  const blocked = sourceBlocked || _builderBusy || _scheduleHasDraftMoves || ['loading', 'error', 'review'].includes(_checkState);
  button.classList.toggle('d-none', !_currentRunId);
  button.classList.toggle('disabled', blocked);
  button.setAttribute('aria-disabled', String(blocked));
  const checkBeforeExport = sourceBlocked ? (IS_AR ? 'راجع مصدر المقررات وأعد بناء الجدول قبل التصدير.' : 'Review the course source and rebuild before exporting.')
    : (IS_AR ? 'تحقق من التغييرات قبل التصدير.' : 'Check changes before exporting.');
  button.title = sourceBlocked ? checkBeforeExport : _scheduleHasDraftMoves ? T.saveBeforeExport : blocked ? checkBeforeExport : T.exportReady;
  if (_currentRunId && !blocked) button.href = `/ops/exam-timetable/${_currentRunId}/export.xlsx`;
  else button.removeAttribute('href');
  // In the Export menu an export that waits says why under its name.
  setMenuReason(button, blocked ? button.title : '');
  // The status label: over its value, so no colon.
  $('kStatusLabel').textContent = _currentResultData && (sourceBlocked || _evaluatedEditorSignature !== editorSignature() || ['loading', 'error'].includes(_checkState))
    ? (IS_AR ? 'الحالة السابقة (غير محدثة)' : 'Previous status (outdated)')
    : (IS_AR ? 'الحالة' : 'Status');
  const departmentButton = $('departmentFilesBtn');
  departmentButton.classList.toggle('d-none', !_currentRunId);
  departmentButton.disabled = blocked || !_currentRunId;
  departmentButton.title = blocked ? button.title : '';
  setMenuReason(departmentButton, departmentButton.title);
  if (_departmentContext && !departmentContextIsCurrent()) invalidateDepartmentExport();
  // Student data stays in view and says why it waits, not only greyed out.
  const studentButton = $('examStudentDataBtn');
  const studentReason = studentExportBlockReason();
  studentButton.setAttribute('aria-disabled', String(Boolean(studentReason)));
  studentButton.title = studentReason;
  $('examStudentDataReason').textContent = studentReason;
  setMenuReason(studentButton, studentReason);
  updateViewLinks();
}

function setMenuReason(item, reason) {
  const line = item?.querySelector('[data-menu-reason]');
  if (!line) return;
  if (line.textContent !== reason) line.textContent = reason;
  line.hidden = !reason;
}

/* The views' addresses follow the run on the board. Student lists (a tab, and a
   link in the bar while there are no tabs) opens that saved run, else the newest
   saved; with none saved anywhere it waits and says why. */
function updateViewLinks() {
  const run = _currentRunId ? `?run=${encodeURIComponent(_currentRunId)}` : '';
  const page = window.location.pathname;
  $('examTimetableTab').href = page + run;
  $('examMatrixTab').href = page + (run && `${run}&view=matrix`);
  $('examSetupTab').href = page + (run && `${run}&view=setup`);
  const none = !run && _savedRunsTotal === 0;
  for (const link of document.querySelectorAll('[data-roster-link]')) {
    link.href = link.dataset.base + run;
    link.setAttribute('aria-disabled', String(none));
    if (none) link.setAttribute('aria-describedby', 'examRosterTabReason');
    else link.removeAttribute('aria-describedby');
  }
  $('examRosterTabReason').hidden = !none;
}
document.addEventListener('click', event => {
  if (event.target.closest('[data-roster-link][aria-disabled="true"]')) event.preventDefault();
});

/* Student data follows the Department files rule, and names the reason. */
function studentExportBlockReason() {
  if (!_currentRunId) return $('examStudentDataBtn').dataset.noRunReason;
  if (!departmentExportBlocked()) return '';
  if (needsExamSourceRebuild() || _sourceCoursesRejected) {
    return IS_AR ? 'راجع مصدر المقررات وأعد بناء الجدول قبل التصدير.' : 'Review the course source and rebuild before exporting.';
  }
  if (hasUnsavedEdits()) return T.saveBeforeExport;
  return IS_AR ? 'تحقق من التغييرات قبل التصدير.' : 'Check changes before exporting.';
}

/* Department exports always use the saved run captured when the dialog opens. */
function departmentExportBlocked() {
  return !_currentRunId || _builderBusy || needsExamSourceRebuild() || _sourceCoursesRejected
    || hasUnsavedEdits() || _scheduleHasDraftMoves || ['loading', 'error', 'review'].includes(_checkState);
}

function exportContextIsCurrent(context) {
  return Boolean(context) && !departmentExportBlocked()
    && context.runId === _currentRunId
    && context.signature === editorSignature()
    && context.revision === _editorRevision;
}

function departmentContextIsCurrent() {
  return exportContextIsCurrent(_departmentContext);
}

function departmentExportError(message) {
  $('examDepartmentError').textContent = message;
  $('examDepartmentError').hidden = !message;
}

function departmentExportBusy(busy, message = '') {
  _departmentBusy = busy;
  $('examDepartmentForm').setAttribute('aria-busy', String(busy));
  $('examDepartmentFields').disabled = busy || !_departmentContext;
  $('downloadExamDepartments').disabled = busy || !_departmentContext || $('examDepartmentFields').hidden;
  $('examDepartmentStatus').textContent = message;
  $('examDepartmentStatus').hidden = !message;
}

function invalidateDepartmentExport() {
  _departmentRequestToken++;
  _departmentContext = null;
  departmentExportBusy(false);
  $('examDepartmentFields').hidden = true;
  departmentExportError(IS_AR ? 'تغيّر الجدول أو بدأت عملية أخرى. أغلق هذه النافذة، ثم افحص التغييرات واحفظها قبل فتح ملفات الأقسام مجدداً.'
    : 'The timetable changed or another operation started. Close this dialog, then check and save changes before reopening Department files.');
}

function closeDepartmentExport() {
  _departmentRequestToken++;
  _departmentContext = null;
  departmentExportBusy(false);
  const dialog = $('examDepartmentDialog');
  if (dialog.close) dialog.close();
  else dialog.removeAttribute('open');
  // Department files is in the Export menu, closed by now.
  menuReturnPoint($('departmentFilesBtn')).focus({ preventScroll: true });
}

function syncDepartmentSelection() {
  const choices = [...$('examDepartmentList').querySelectorAll('input')];
  const selected = choices.filter(input => input.checked).length;
  $('examDepartmentAll').checked = selected > 0 && selected === choices.length;
  $('examDepartmentAll').indeterminate = selected > 0 && selected < choices.length;
}

function renderDepartmentOptions(data) {
  const departments = Array.isArray(data.departments) ? data.departments : [];
  if (!departments.length) throw new Error(IS_AR ? 'لا توجد أقسام متاحة في هذا الجدول المحفوظ.' : 'No departments are available in this saved timetable.');
  const preferred = departments.find(item => item.id === 'ai-ds'
    || (item.programs || []).some(program => /^(AI|AI2|DS|DS2)$/i.test(program))) || departments[0];
  $('examDepartmentList').replaceChildren();
  departments.forEach(department => {
    const label = document.createElement('label');
    const checkbox = document.createElement('input');
    checkbox.type = 'checkbox';
    checkbox.name = 'departments';
    checkbox.value = department.id;
    checkbox.checked = department === preferred;
    const text = document.createElement('span');
    const name = document.createElement('strong');
    name.textContent = department.name;
    const programs = document.createElement('small');
    const codes = document.createElement('bdi');
    codes.dir = 'ltr';
    codes.textContent = (department.programs || []).filter(Boolean).join(', ') || (IS_AR ? 'غير مسجل' : 'Not recorded');
    programs.append((IS_AR ? 'البرامج: ' : 'Programs: '), codes);
    const counts = document.createElement('small');
    counts.textContent = IS_AR ? `${arabicCount(department.course_count, AR_COURSES_N)}، ${arabicCount(department.student_sittings, AR_SITTINGS_N, shownCount(department.student_sittings))}`
      : `${plural(department.course_count, 'course', 'courses')}, ${shownCount(department.student_sittings)} student ${department.student_sittings === 1 ? 'sitting' : 'sittings'}`;
    text.append(name, programs, counts);
    label.append(checkbox, text);
    $('examDepartmentList').append(label);
  });
  syncDepartmentSelection();
  $('examDepartmentGenders').replaceChildren();
  const genderLabels = IS_AR ? { M: 'طلاب', F: 'طالبات', U: 'غير مسجل' }
    : { M: 'Male students', F: 'Female students', U: 'Not recorded' };
  (data.genders || []).filter(gender => genderLabels[gender]).forEach(gender => {
    const label = document.createElement('label');
    label.className = 'tick';
    const checkbox = document.createElement('input');
    checkbox.type = 'checkbox';
    checkbox.name = 'genders';
    checkbox.value = gender;
    checkbox.checked = true;
    label.append(checkbox, genderLabels[gender]);
    $('examDepartmentGenders').append(label);
  });
  $('examDepartmentDates').replaceChildren();
  (data.days || []).forEach(day => {
    const label = document.createElement('label');
    const input = document.createElement('input');
    input.type = 'date';
    input.dataset.day = day;
    input.className = 'form-control';
    label.append(daySaid(day), input);
    $('examDepartmentDates').append(label);
  });
  $('examDepartmentDatesDetails').open = false;
  $('examDepartmentLanguage').value = 'ar';
  $('examDepartmentFields').hidden = false;
}

function departmentResponseError(data) {
  if (data.code === 'operations_snapshot_required') return new Error(IS_AR
    ? 'افحص التغييرات واحفظ هذا الجدول لتجهيز ملفات الأقسام.'
    : 'Check changes and save this timetable to prepare department exports.');
  return examResponseError(data);
}

async function openDepartmentExport() {
  updateLoadedRunActions();
  if (departmentExportBlocked() || $('examDepartmentDialog').open) return;
  _departmentContext = { runId: _currentRunId, signature: editorSignature(), revision: _editorRevision };
  const token = ++_departmentRequestToken;
  $('examDepartmentFields').hidden = true;
  departmentExportError('');
  departmentExportBusy(true, IS_AR ? 'جارٍ تحميل الأقسام…' : 'Loading departments…');
  const dialog = $('examDepartmentDialog');
  if (dialog.showModal) dialog.showModal();
  else dialog.setAttribute('open', '');
  $('closeExamDepartment').focus({ preventScroll: true });
  try {
    const response = await fetch(`/ops/exam-timetable/${_departmentContext.runId}/departments/?language=${IS_AR ? 'ar' : 'en'}`, {
      headers: { 'X-CSRFToken': getCsrfToken() || CSRF },
    });
    const data = await readExamResponse(response);
    if (token !== _departmentRequestToken) return;
    if (!departmentContextIsCurrent()) { invalidateDepartmentExport(); return; }
    if (!response.ok || !data.ok) throw departmentResponseError(data);
    renderDepartmentOptions(data);
  } catch (error) {
    if (token === _departmentRequestToken) departmentExportError(error instanceof TypeError
      ? (IS_AR ? 'تعذر تحميل الأقسام. تحقق من الاتصال ثم أعد المحاولة.' : 'Could not load departments. Check your connection and retry.') : error.message);
  } finally {
    if (token === _departmentRequestToken) departmentExportBusy(false);
  }
}

async function downloadDepartmentFiles(event) {
  event.preventDefault();
  if (_departmentBusy) return;
  if (!departmentContextIsCurrent()) { invalidateDepartmentExport(); return; }
  const selected = name => [...$('examDepartmentForm').querySelectorAll(`input[name="${name}"]:checked`)].map(input => input.value);
  const departments = selected('departments');
  const genders = selected('genders');
  if (!departments.length || !genders.length) {
    departmentExportError(!departments.length
      ? (IS_AR ? 'اختر قسماً واحداً على الأقل.' : 'Select at least one department.')
      : (IS_AR ? 'اختر فئة طلاب واحدة على الأقل.' : 'Select at least one student group.'));
    return;
  }
  const dates = {};
  for (const input of $('examDepartmentDates').querySelectorAll('input')) {
    if (!input.validity.valid) {
      $('examDepartmentDatesDetails').open = true;
      departmentExportError(IS_AR ? 'أدخل تاريخاً صحيحاً أو اترك الحقل فارغاً.' : 'Enter a valid date or leave the field blank.');
      input.focus();
      return;
    }
    if (input.value) dates[input.dataset.day] = input.value;
  }
  const token = ++_departmentRequestToken;
  const runId = _departmentContext.runId;
  departmentExportError('');
  departmentExportBusy(true, IS_AR ? 'جارٍ تجهيز الملفات…' : 'Preparing files…');
  let objectUrl;
  try {
    const response = await fetch(`/ops/exam-timetable/${runId}/departments/export/`, {
      method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCsrfToken() || CSRF },
      body: JSON.stringify({ departments, genders, language: $('examDepartmentLanguage').value, dates }),
    });
    if (token !== _departmentRequestToken) return;
    if (!departmentContextIsCurrent()) { invalidateDepartmentExport(); return; }
    const contentType = response.headers?.get('content-type') || '';
    if (!response.ok || response.redirected || !/application\/(?:vnd\.openxmlformats-officedocument\.spreadsheetml\.sheet|zip|octet-stream)/i.test(contentType)) {
      throw departmentResponseError(await readExamResponse(response));
    }
    const blob = await response.blob();
    if (token !== _departmentRequestToken) return;
    if (!departmentContextIsCurrent()) { invalidateDepartmentExport(); return; }
    const disposition = response.headers.get('content-disposition') || '';
    const filename = disposition.match(/filename="([^"]+)"/i)?.[1]
      || disposition.match(/filename=([^;\s]+)/i)?.[1]
      || (departments.length > 1 ? 'department-exams.zip' : 'department-exams.xlsx');
    objectUrl = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = objectUrl;
    link.download = filename.replace(/[\\/]/g, '_');
    document.body.append(link);
    link.click();
    link.remove();
    departmentExportBusy(false, IS_AR ? 'بدأ تنزيل الملفات.' : 'File download started.');
  } catch (error) {
    if (token === _departmentRequestToken) {
      departmentExportBusy(false);
      departmentExportError(error instanceof TypeError ? (IS_AR ? 'تعذر تنزيل الملفات. تحقق من الاتصال ثم أعد المحاولة.' : 'Could not download files. Check your connection and retry.') : error.message);
    }
  } finally {
    // The browser has consumed the download click before releasing the blob URL.
    if (objectUrl) setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
    if (token === _departmentRequestToken && _departmentBusy) departmentExportBusy(false);
  }
}

/* The student data dialog (static/js/exam-student-export.js) exports the
   saved run on the board, under the Department files rule, and reads the
   page only through this hook. */
window.examStudentExportHost = Object.freeze({
  blockReason: studentExportBlockReason,
  context: () => ({ runId: _currentRunId, signature: editorSignature(), revision: _editorRevision }),
  isCurrent: exportContextIsCurrent,
  savedRun: () => cloneData(_savedResultData),
  readResponse: readExamResponse,
  csrf: () => getCsrfToken() || CSRF,
  closeDepartmentFiles: closeDepartmentExport,
});

/* The course drawer (static/js/exam-roster-drawer.js) shows the saved run
   behind the board and says what the draft has moved; read-only. */
window.examRosterHost = Object.freeze({
  runId: () => _currentRunId,
  savedRun: () => _savedResultData,
  currentSchedule: () => _currentResultData?.schedule || [],
  unsavedMoves: movedSinceSave,
  hasUnsavedChanges: () => hasUnsavedEdits() || _scheduleHasDraftMoves,
  blockReason: studentExportBlockReason,
  csrf: () => getCsrfToken() || CSRF,
});

$('departmentFilesBtn').addEventListener('click', openDepartmentExport);
$('closeExamDepartment').addEventListener('click', closeDepartmentExport);
$('examDepartmentDialog').addEventListener('cancel', event => { event.preventDefault(); closeDepartmentExport(); });
$('examDepartmentForm').addEventListener('submit', downloadDepartmentFiles);
$('examDepartmentList').addEventListener('change', syncDepartmentSelection);
$('examDepartmentAll').addEventListener('change', event => {
  $('examDepartmentList').querySelectorAll('input').forEach(input => { input.checked = event.target.checked; });
  syncDepartmentSelection();
});

// Delegation also covers newly added period rows. Course bulk links call
// updateCourseCount, while pins and drag/drop use updatePinBar.
['input', 'change'].forEach(eventName => $('examSettingsControls').addEventListener(eventName, event => {
  if (!event.target.matches('input, select')) return;
  // A refusal was of the form as it stood.
  if ($('etStatus').dataset.tone === 'warning') setupSays('');
  if (!event.target.closest('#examPinEditor, #examLinkEditor')) updateLoadedRunActions();
}));

function setBuilderBusy(busy) {
  _builderBusy = busy;
  updateBuildSummary();
  // Keep the status live region readable while preventing edits to a request
  // already in flight. Inert also covers course-selection links and dragging.
  for (const id of ['examSettingsControls', 'schedGrid', 'pinBar', 'historyList', 'historyPages', 'examRunActions', 'examEditToolbar', 'examChangesTray', 'examReviewPanel', 'examMoveDialog', 'examLinkDialog', 'examInspector']) {
    const element = $(id);
    if (!element) continue;
    element.inert = busy;
    element.setAttribute('aria-busy', String(busy));
    element.classList.toggle('et-builder-busy', busy);
  }
  // Recompute action availability after either entering or leaving a request.
  // A loaded result is rendered while busy; its disabled buttons must be
  // released when the request finishes, even if no editor value changed.
  updateLoadedRunActions();
  // A Check left waiting for the solver lost its retry to the busy builder;
  // with the builder free, it is owed now.
  if (!busy && _checkState === 'waiting' && _checkWaitLive) scheduleDraftCheck({ delay: 0 });
}

function updateBuildSummary() {
  const selected = getCheckedValues('courseList').length;
  const days = generateDayLabels().length;
  const periods = readExamPeriods().periods.length;
  const pins = Object.values(_pinnedCourses).length;
  const links = _linkedExams.length;
  $('examBuildSummary').textContent = !_coursesLoaded
    ? (IS_AR ? 'حمّل المقررات للمتابعة.' : 'Load courses to continue.')
    : (IS_AR ? `${selected} مقرر، ${days} أيام، ${periods} فترات يومياً، ${pins} مثبت`
      : `${selected} courses, ${days} days, ${periods} periods a day, ${pins} fixed`)
      + (links ? (IS_AR ? `، ${links} مرتبط` : `, ${links} linked`) : '')
      + (_examLocks.length ? LOCK_TEXT.summary(_examLocks.length) : '');
  scheduleSetupRender();
}

/* ── The setup's summary (docs/EXAM-TIMETABLE-UI.md section 12) ── */
// Each part of the form says how it stands, and the summary beside them says
// what a Build would make from the form as it stands and the first thing it
// would refuse, with Build itself. Both only read the form: a problem is found
// quietly (buildQuietly), never said the loud way, and no editor is drawn
// again. Many changes in one task draw them once.
const AR_CREDITS = { one: 'ساعة واحدة', two: 'ساعتان', few: '{n} ساعات', many: '{n} ساعةً', other: '{n} ساعة' };
const SETUP_TEXT = IS_AR ? {
  state: {
    saved: 'جدول محفوظ مفتوح',
    load: 'حمّل المقررات للمتابعة',
    choose: 'اختر مقرراً واحداً على الأقل',
    check: 'راجع الإعداد قبل البناء',
    name: 'سمِّ الجدول لبنائه',
    ready: 'جاهز للبناء',
  },
  stepSaid: { done: '، مكتمل', problem: '، يحتاج إلى مراجعة', todo: '، لم يكتمل', optional: '، اختياري' },
  countSaid: (key, count) => `، ${{ courses: 'المحدد', fixed: 'الثابت', linked: 'المرتبط', locked: 'المقفل' }[key]}: ${shownCount(count)}`,
  shuffle: on => (on ? 'مفعّل' : 'غير مفعّل'),
  programs: (count, total) => (count === total ? `الكل ${total}` : `${count} من ${total}`),
  group: { F: 'طالبات', M: 'طلاب' },
  credits: n => arabicCount(Number(n), AR_CREDITS, String(n)),
  students: n => arabicCount(n, AR_RUN_STUDENTS, shownCount(n)),
  anyTime: 'أي وقت',
  fixedSaid: (code, where) => `الموعد الثابت لـ${isolateLtr(code)}: ${where}`,
  linkedSaid: (code, codes) => `ما يُعقد مع ${isolateLtr(code)} في موعد واحد: ${codes}`,
  ofCourses: total => ` من ${arabicCount(total, AR_COURSES_GEN, shownCount(total))}`,
  shownOf: (shown, total) => `يظهر ${shownCount(shown)} من ${arabicCount(total, AR_COURSES_GEN, shownCount(total))}`,
  noDays: 'لا أيام ولا فترات بعد',
  calendar: ({ days, weeks, periods, pinned, locked }) => `أيام الاختبارات: ${arabicCount(days, AR_RUN_DAYS)}، ${arabicCount(periods, AR_RUN_PERIODS)} في اليوم`
    + (weeks ? `، الأسابيع: ${weeks}` : '')
    + (pinned ? `، فترات فيها مواعيد ثابتة: ${pinned}` : '') + (locked ? `، فترات مقفلة: ${locked}` : ''),
  keyPinned: 'موعد ثابت',
  keyLocked: 'مقفل',
} : {
  state: {
    saved: 'A saved timetable is open',
    load: 'Load courses to continue',
    choose: 'Select at least one course',
    check: 'Check the setup before building',
    name: 'Name the timetable to build it',
    ready: 'Ready to build',
  },
  stepSaid: { done: ', done', problem: ', needs attention', todo: ', to do', optional: ', optional' },
  countSaid: (key, count) => `, ${shownCount(count)} ${{ courses: 'selected', fixed: 'fixed', linked: 'linked', locked: 'locked' }[key]}`,
  shuffle: on => (on ? 'On' : 'Off'),
  programs: (count, total) => (count === total ? `All ${total}` : `${count} of ${total}`),
  group: { F: 'Women', M: 'Men' },
  credits: n => `${n} credit${Number(n) === 1 ? '' : 's'}`,
  students: n => setupPlural(n, 'student'),
  anyTime: 'Any',
  fixedSaid: (code, where) => `Fixed time of ${code}: ${where}`,
  linkedSaid: (code, codes) => `At the same time as ${code}: ${codes}`,
  ofCourses: total => ` of ${setupPlural(total, 'course')}`,
  shownOf: (shown, total) => `Showing ${shownCount(shown)} of ${setupPlural(total, 'course')}`,
  noDays: 'No days or periods yet',
  calendar: ({ days, weeks, periods, pinned, locked }) => `${setupPlural(days, 'exam day')}${weeks ? ` over ${setupPlural(weeks, 'week')}` : ''}, ${setupPlural(periods, 'period')} a day`
    + (pinned ? `; ${setupPlural(pinned, 'period')} with a fixed exam time` : '') + (locked ? `; ${setupPlural(locked, 'locked period')}` : ''),
  keyPinned: 'Fixed exam',
  keyLocked: 'Locked',
};

function setupPlural(count, word) {
  return `${shownCount(count)} ${word}${count === 1 ? '' : 's'}`;
}

// A saved timetable on the board: Build is hidden, and its own actions change it.
function savedTimetableOpen() {
  return Boolean(_loadedRunForRebuild && _currentResultData
    && Array.isArray(_currentResultData.schedule) && _currentResultData.schedule.length);
}

let _setupRenderQueued = false;
function scheduleSetupRender() {
  if (_setupRenderQueued) return;
  _setupRenderQueued = true;
  queueMicrotask(() => {
    _setupRenderQueued = false;
    renderSetupParts();
    renderBuildPanel();
    renderCourseFacts();
    renderLoadButton();
  });
}

// The first thing a Build would refuse, in the order it checks, or ''. The
// name is left out: a missing name is a step to do (setupReadiness).
function firstBuildProblem() {
  const scope = buildQuietly(readExamScope);
  if (scope.problem) return scope.problem;
  const header = buildQuietly(() => readExamHeader({ label: 'name' }));
  if (header.problem) return header.problem;
  const pins = buildQuietly(() => validatedPinPayload(header.value));
  if (pins.problem) return pins.problem;
  const context = pinContext(header.value);
  if (_linkedExams.some(link => linkProblem(link, context))) return LINK_TEXT.needsReview;
  const threshold = buildQuietly(readThinThresholdForPost);
  if (threshold.problem) return threshold.problem;
  return buildLocksProblem(scope.value);
}

// Where the setup stands: a saved timetable open; courses to load or to
// choose; something a Build would refuse; a name to give; or ready.
function setupReadiness(selected) {
  // Build's own test for a saved timetable, so the two cannot disagree.
  if (_loadedRunForRebuild) return { state: 'saved', note: T.loadedRunAction };
  if (!_coursesLoaded) return { state: 'load' };
  if (!selected.length) return { state: 'choose' };
  const problem = firstBuildProblem();
  if (problem) return { state: 'check', problem };
  return { state: $('etLabel').value.trim() ? 'ready' : 'name' };
}

// How each part stands: [state, count]. A state is done, a count, a problem,
// to do, or optional (a part a Build needs nothing from).
function setupStepStates() {
  const chipsShown = Boolean($('progList').querySelector('input'));
  const scope = buildQuietly(readExamScope);
  // Any name will do here: an empty one is still to do, not a problem.
  const header = buildQuietly(() => readExamHeader({ label: 'name' }));
  const context = pinContext();
  const pins = Object.values(_pinnedCourses);
  const selected = _coursesLoaded ? getCheckedValues('courseList').length : 0;
  const lockProblem = buildLocksProblem(scope.value);
  const counted = (problem, count) => (problem ? ['problem'] : count ? ['count', count] : ['optional']);
  return {
    calendar: header.problem ? ['problem'] : $('etLabel').value.trim() ? ['done'] : ['todo'],
    students: !chipsShown ? ['todo'] : scope.problem ? ['problem'] : _coursesLoaded ? ['done'] : ['todo'],
    courses: !_coursesLoaded ? ['todo'] : selected ? ['count', selected] : ['problem'],
    fixed: counted(pins.some(pin => pinProblem(pin, context)), pins.length),
    linked: counted(_linkedExams.some(link => linkProblem(link, context)), _linkedExams.length),
    advanced: buildQuietly(readThinThresholdForPost).problem ? ['problem'] : ['optional'],
    locked: counted(lockProblem, _examLocks.length),
  };
}

// Said beside the part's own name; a sign there is seen where Build would refuse it.
function renderSetupParts() {
  const states = setupStepStates();
  for (const part of $('examSettingsControls').querySelectorAll('[data-setup-step]')) {
    const key = part.dataset.setupStep;
    const [state, count = 0] = states[key] || ['optional'];
    if (part.dataset.state === state && part.dataset.count === String(count)) continue;
    part.dataset.state = state;
    part.dataset.count = String(count);
    part.querySelector('[data-step-state]').textContent = state === 'count' ? SETUP_TEXT.countSaid(key, count) : SETUP_TEXT.stepSaid[state];
  }
}

// The way to a part of the form: to its name, or to a field of it. A part that
// waits for the courses leads to them.
function goToPart(id, field = null) {
  const wanted = $(id);
  const part = wanted.classList.contains('d-none') ? $('examCoursesSection') : wanted;
  const still = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
  part.scrollIntoView({ behavior: still ? 'auto' : 'smooth', block: 'start' });
  (part === wanted && field && !field.disabled ? field : part.querySelector('h2')).focus({ preventScroll: true });
}

// The name of a fact leads to the part it comes from; what is still missing, or
// wrong, to where it is given.
$('examBuildPanel').addEventListener('click', event => {
  const way = event.target.closest('a[href^="#"]');
  if (!way) return;
  event.preventDefault();
  const part = way.hash.slice(1);
  const field = way.id === 'examBuildProblem' ? $(part).querySelector('[aria-invalid="true"]')
    : way.id === 'examBuildState' ? { load: $('loadCoursesBtn'), name: $('etLabel') }[$('examBuildPanel').dataset.state] : null;
  goToPart(part, field);
});

// The first thing to do for a new timetable; then the way to read the list
// again; beside a saved timetable, the way to a new one.
function renderLoadButton() {
  const button = $('loadCoursesBtn');
  const saved = savedTimetableOpen();
  const first = !_coursesLoaded && !saved;
  button.classList.toggle('btn-primary', first);
  button.classList.toggle('btn-outline-secondary', !first);
  button.classList.toggle('is-again', _coursesLoaded && !saved);
  const words = _coursesLoading ? T.loadingCourses : _coursesLoaded && !saved ? T.loadAgain : T.loadCourses;
  const label = button.querySelector('span');
  if (label.textContent !== words) label.textContent = words;
}

function setFigure(id, value) {
  const element = $(id);
  if (element.textContent !== String(value)) element.textContent = value;
}

function setupScopeFigures() {
  const total = $('progList').querySelectorAll('input').length;
  const groups = getCheckedValues('secList').map(group => SETUP_TEXT.group[group] || group);
  return {
    programs: total ? SETUP_TEXT.programs(getCheckedValues('progList').length, total) : '–',
    groups: groups.map((name, index) => (index ? name.toLocaleLowerCase() : name)).join(IS_AR ? '، ' : ', ') || '–',
  };
}

// The part a Build would stop at, or the one still to be done.
function unfinishedPart(state) {
  if (state === 'check') return $('examSettingsControls').querySelector('[data-state="problem"]')?.id || 'examConfigSection';
  return { load: 'examCoursesSection', choose: 'examCoursesSection', name: 'examConfigSection' }[state] || '';
}

function renderBuildPanel() {
  const selected = _coursesLoaded ? getCheckedValues('courseList') : [];
  const readiness = setupReadiness(selected);
  $('examBuildPanel').dataset.state = readiness.state;
  // One line over Build: the problem itself, or what is still to do.
  const state = $('examBuildState');
  const problem = $('examBuildProblem');
  const way = unfinishedPart(readiness.state);
  state.textContent = SETUP_TEXT.state[readiness.state];
  state.hidden = ['ready', 'check'].includes(readiness.state);
  problem.textContent = readiness.problem || readiness.note || '';
  problem.hidden = !problem.textContent;
  for (const line of [state, problem]) {
    if (way) line.setAttribute('href', `#${way}`);
    else line.removeAttribute('href');
  }
  settleSetupStatus();

  const days = generateDayLabels();
  const { periods } = readExamPeriods();
  const slots = days.length * periods.length;
  const chosen = new Set(selected);
  // A linked exam is one exam, whatever its courses.
  const merged = _linkedExams.reduce((sum, link) => sum
    + Math.max(0, link.members.filter(member => chosen.has(member.course_code)).length - 1), 0);
  const seats = selected.reduce((sum, code) => sum + (Number(_courseMetadata[code]?.enrolled_count) || 0), 0);
  const target = positiveInteger($('etMaxPerDay').value, 10);
  setFigure('examBuildCourses', _coursesLoaded ? shownCount(selected.length) : '–');
  setFigure('examBuildSeats', _coursesLoaded ? shownCount(seats) : '–');
  setFigure('examBuildPerPeriod', _coursesLoaded && slots
    ? ((selected.length - merged) / slots).toLocaleString('en-US', { maximumFractionDigits: 1 }) : '–');
  setFigure('examBuildTarget', target ?? '–');
  setFigure('examBuildPins', shownCount(Object.keys(_pinnedCourses).length));
  setFigure('examBuildLinks', shownCount(_linkedExams.length));
  $('examBuildLocksRow').hidden = !_examLocks.length;
  setFigure('examBuildLocks', shownCount(_examLocks.length));
  const scope = setupScopeFigures();
  setFigure('examBuildPrograms', scope.programs);
  setFigure('examBuildGroups', scope.groups);
  setFigure('examBuildShuffle', SETUP_TEXT.shuffle($('etRandomize').checked));
  renderBuildCalendar(days, periods);
}

// The days a Build has, by week and weekday, each with its periods: those
// with a fixed exam time and those locked are marked. Drawn again only when
// one of those changes.
let _buildCalendarKey = null;
function renderBuildCalendar(days, periods) {
  const sets = lockSets();
  const pinned = new Set(Object.values(_pinnedCourses).map(pin => lockCellKey(pin.day, pin.period)));
  const key = JSON.stringify([days, periods, [...pinned].sort(), [...sets.days].sort(), [...sets.cells].sort()]);
  if (key === _buildCalendarKey) return;
  _buildCalendarKey = key;
  let pinnedCells = 0;
  let lockedCells = 0;
  const element = (tag, className) => Object.assign(document.createElement(tag), { className });
  const dayCell = day => {
    const cell = element('span', 'et-cal-day');
    for (const period of periods) {
      const bar = element('i', 'et-cal-period');
      if (isCellLocked(day, period, sets)) { bar.classList.add('is-locked'); lockedCells += 1; }
      if (pinned.has(lockCellKey(day, period))) { bar.classList.add('is-pinned'); pinnedCells += 1; }
      cell.append(bar);
    }
    return cell;
  };
  const places = days.map(day => WEEK_DAY_LABEL.exec(examDayIdentity(day)));
  const weeks = new Map();
  const rows = [];
  if (places.every(Boolean)) {
    days.forEach((day, index) => {
      const week = Number(places[index][1]);
      if (!weeks.has(week)) weeks.set(week, new Map());
      weeks.get(week).set(places[index][2], day);
    });
    // The weeks are named once there is more than one.
    const weekName = text => (weeks.size > 1 ? [Object.assign(element('span', 'et-cal-week'), { textContent: text })] : []);
    const head = element('div', 'et-cal-row et-cal-head');
    head.append(...weekName(''));
    for (const name of WORK_DAYS) head.append(Object.assign(element('span', ''), { textContent: OVERVIEW_DAY_NAMES[name] }));
    rows.push(head);
    for (const [number, weekDays] of [...weeks].sort((a, b) => a[0] - b[0])) {
      const row = element('div', 'et-cal-row');
      row.append(...weekName(OVERVIEW_TEXT.week(number)));
      for (const name of WORK_DAYS) row.append(weekDays.has(name) ? dayCell(weekDays.get(name)) : element('span', 'et-cal-day is-out'));
      rows.push(row);
    }
  } else {
    // Day names the week grid cannot place (a saved timetable's own): in order.
    const row = element('div', 'et-cal-row et-cal-flow');
    days.forEach(day => row.append(dayCell(day)));
    rows.push(row);
  }
  const calendar = $('examBuildCalendar');
  calendar.replaceChildren(...(days.length && periods.length ? rows : []));
  calendar.hidden = !days.length || !periods.length;
  calendar.setAttribute('aria-label', SETUP_TEXT.calendar({
    // Weeks only where the days sit in week rows: a saved timetable's own day names make no weeks.
    days: days.length, weeks: weeks.size, periods: periods.length, pinned: pinnedCells, locked: lockedCells,
  }));
  // The key of what it holds: said by the picture's own name.
  const keyItem = (className, label) => Object.assign(element('span', `et-cal-key ${className}`), { textContent: label });
  $('examBuildKey').replaceChildren(...[pinnedCells ? keyItem('is-pinned', SETUP_TEXT.keyPinned) : null, lockedCells ? keyItem('is-locked', SETUP_TEXT.keyLocked) : null].filter(Boolean));
  $('examBuildDays').textContent = days.length && periods.length ? OVERVIEW_TEXT.size(days.length, days.length * periods.length) : SETUP_TEXT.noDays;
}

scheduleSetupRender();

/* ── The bar: the open timetable and what can be done with it ── */
// Its name stands in the page's heading; its size and when it was saved, over the
// list of the saved ones; its actions, at the bar's end.
const AR_RUN_COURSES = { one: 'مقرر واحد', two: 'مقرران', few: '{n} مقررات', many: '{n} مقرراً', other: '{n} مقرر' };
const AR_RUN_STUDENTS = { one: 'طالب واحد', two: 'طالبان', few: '{n} طلاب', many: '{n} طالباً', other: '{n} طالب' };
const AR_UNSAVED_CHANGES = { one: 'تغيير واحد لم يُحفظ', two: 'تغييران لم يُحفظا', few: '{n} تغييرات لم تُحفظ', many: '{n} تغييراً لم يُحفظ', other: '{n} تغيير لم يُحفظ' };
const RUN_HEAD_TEXT = IS_AR ? {
  courses: n => arabicCount(n, AR_RUN_COURSES, shownCount(n)),
  students: n => arabicCount(n, AR_RUN_STUDENTS, shownCount(n)),
  saved: 'حُفظ في',
  unsaved: n => arabicCount(n, AR_UNSAVED_CHANGES, shownCount(n)),
  unsavedAny: 'تغييرات لم تُحفظ',
} : {
  courses: n => `${shownCount(n)} ${n === 1 ? 'course' : 'courses'}`,
  students: n => `${shownCount(n)} ${n === 1 ? 'student' : 'students'}`,
  saved: 'saved',
  unsaved: n => `${shownCount(n)} unsaved ${n === 1 ? 'change' : 'changes'}`,
  unsavedAny: 'Unsaved changes',
};
let _runHeaderKey = null;

// A choice in a header menu is hidden once its menu closes: what it hands focus
// back to is the menu's button.
function menuReturnPoint(control) {
  const menu = control?.closest('[role="menu"]');
  return (menu && document.querySelector(`[aria-controls="${menu.id}"]`)) || control;
}

// Which term the courses in the setup are of, and a word beside the name of a
// timetable whose term is not the running one. One that does not say its term
// gets a dash: nothing is guessed.
function renderTerms(data) {
  $('examCoursesTerm').textContent = data ? data.exam_term || '—' : _runningTerm;
  const line = $('examRunTerm');
  line.hidden = !ofAnotherTerm(data);
  if (line.hidden) return;
  line.querySelector('[data-term="own"]').textContent = data.exam_term;
  line.querySelector('[data-term="running"]').textContent = data.running_term;
}

function renderRunHeader() {
  const title = $('examRunTitle');
  const meta = $('examRunSummary');
  if (!title || !meta) return;
  const data = _currentResultData;
  const name = data ? ($('etLabel').value.trim() || data.label || '') : '';
  const titleText = name || title.dataset.empty;
  if (title.textContent !== titleText) title.textContent = titleText;
  renderTerms(data);
  $('examRunActions').hidden = !data;
  const courses = data ? data.courses_count ?? data.schedule?.length ?? 0 : 0;
  const students = data ? data.students_count ?? 0 : 0;
  // When the run on the board was saved, as the server says it: a Save rewrites it in place.
  const saved = data && _currentRunId ? _savedResultData || data : null;
  const key = data ? `${courses}|${students}|${saved?.saved_at || ''}` : '';
  if (key === _runHeaderKey) return;
  _runHeaderKey = key;
  meta.hidden = !data;
  if (!data) {
    meta.textContent = '';
    return;
  }
  const comma = IS_AR ? '، ' : ', ';
  const nodes = [document.createTextNode(`${RUN_HEAD_TEXT.courses(courses)}${comma}${RUN_HEAD_TEXT.students(students)}`)];
  if (saved?.saved_said) {
    const when = document.createElement('time');
    when.dateTime = saved.saved_at;
    when.textContent = saved.saved_said;
    nodes.push(document.createTextNode(`${comma}${RUN_HEAD_TEXT.saved} `), when);
  }
  meta.replaceChildren(...nodes);
}

// The unsaved changes: while the board differs from its saved run the bar says
// how many, and the panel under the words lists them, with Discard.
function updateChangesTray(hasLoadedSchedule) {
  const tray = $('examChangesTray');
  if (!tray) return;
  const shown = Boolean(hasLoadedSchedule && _scheduleHasDraftMoves);
  // Hidden under the keyboard, it hands the keyboard to the open view.
  const focusInside = !shown && tray.contains(document.activeElement);
  tray.hidden = !shown;
  $('examDiscardBtn').disabled = _builderBusy || !_currentRunId;
  if (!shown) $('examChangesDetails').open = false;
  if (focusInside) focusExamView();
}

// Discard: the saved run again. Opening it asks first, as any draft is left.
$('examDiscardBtn')?.addEventListener('click', () => {
  if (!_builderBusy && _currentRunId) loadRun(_currentRunId);
});

// A message at the board's foot lies over its last rows: what scrolls into view
// stays clear of it.
function updateBoardFootBlock() {
  const height = $('examLockRefusal').getBoundingClientRect().height;
  examPage.style.setProperty('--et-foot-block', `${height ? Math.ceil(height + 8) : 0}px`);
}
if (typeof ResizeObserver !== 'undefined') new ResizeObserver(updateBoardFootBlock).observe($('examLockRefusal'));

/* A panel that opens under its button (the saved timetables, the unsaved changes,
   all the figures, checking and help): Escape or a click elsewhere closes it, and
   so does moving on from it; a dialog opened from it (Copy, Delete) keeps it. */
const POP_KEEPERS = 'dialog[open], [aria-modal="true"]';
function closePop(details, { focus = false } = {}) {
  if (!details?.open) return;
  details.open = false;
  if (focus) details.querySelector('summary').focus({ preventScroll: true });
}
const closeRunSwitcher = options => closePop($('examHistoryDetails'), options);
for (const details of document.querySelectorAll('details.et-pop')) {
  // The panel ends inside the window, wherever its button stands; more of it scrolls.
  details.addEventListener('toggle', () => {
    const panel = details.querySelector('.et-pop-panel');
    if (!details.open) return;
    panel.style.setProperty('--et-pop-room', `${Math.max(240, Math.floor(innerHeight - panel.getBoundingClientRect().top - 8))}px`);
    panel.scrollIntoView?.({ block: 'nearest' });
  });
  details.addEventListener('keydown', event => {
    if (event.key !== 'Escape' || !details.open) return;
    event.preventDefault();
    event.stopPropagation();
    closePop(details, { focus: true });
  });
  details.addEventListener('focusout', event => {
    const next = event.relatedTarget;
    if (next && !details.contains(next) && !next.closest(POP_KEEPERS)) closePop(details);
  });
}
document.addEventListener('pointerdown', event => {
  if (document.querySelector(POP_KEEPERS)) return;
  for (const details of document.querySelectorAll('details.et-pop[open]')) {
    if (!details.contains(event.target)) closePop(details);
  }
});

function updateLoadedRunActions() {
  updateBuildSummary();
  if (_currentResultData && _savedEditorSignature !== null) {
    const signature = editorSignature();
    _scheduleHasDraftMoves = signature !== _savedEditorSignature || _evaluatedReportDirty;
    _loadedRunForRebuild = true;
    if (!_renderingResults && signature !== _observedEditorSignature) {
      _observedEditorSignature = signature;
      _editorRevision++;
      _checkState = signature === _evaluatedEditorSignature ? 'checked' : 'stale';
      _checkError = '';
      if (signature === _savedEditorSignature && _savedResultData && !_evaluatedInputsChanged && signature !== _evaluatedEditorSignature) {
        cancelDraftChecks();
        renderResults(_savedResultData, { evaluation: true });
        return;
      }
      scheduleDraftCheck();
    }
  }
  const hasLoadedSchedule = savedTimetableOpen();
  const saveBtn = $('saveLoadedBtn');
  const optimizeBtn = $('optimizeLoadedBtn');
  // The panel says whose job it is and that these wait for it.
  const laneHeld = jobLaneHeldByOther();
  if (saveBtn) {
    saveBtn.classList.toggle('d-none', !hasLoadedSchedule);
    saveBtn.disabled = _builderBusy || laneHeld || needsExamSourceRebuild() || !hasLoadedSchedule || !_scheduleHasDraftMoves;
  }
  if (optimizeBtn) {
    optimizeBtn.classList.toggle('d-none', !hasLoadedSchedule);
    optimizeBtn.disabled = _builderBusy || laneHeld || needsExamSourceRebuild() || !hasLoadedSchedule;
  }
  // Once the board is edited again, the last report describes a board that
  // no longer exists. Unsaved drags alone are not that: a repair that moved
  // nothing leaves them in place, and its report is about exactly that board.
  if (_editorRevision !== _repairReportRevision || !hasLoadedSchedule) clearRepairReport();
  const minChangeBtn = $('minChangeBtn');
  if (minChangeBtn) {
    minChangeBtn.classList.toggle('d-none', !hasLoadedSchedule);
    minChangeBtn.disabled = _builderBusy || laneHeld || needsExamSourceRebuild() || !hasLoadedSchedule;
  }
  const addBtn = $('addCoursesBtn');
  if (addBtn) {
    addBtn.classList.toggle('d-none', !hasLoadedSchedule);
    // Not disabled for unsaved edits: pressing it says why and offers Save.
    addBtn.disabled = _builderBusy || laneHeld || needsExamSourceRebuild() || !hasLoadedSchedule;
  }
  // The header's Improve menu goes with its choices.
  if ($('examImproveAnchor')) $('examImproveAnchor').hidden = !hasLoadedSchedule;
  updateChangesTray(hasLoadedSchedule);
  // Build is not there beside a saved timetable: Load courses says what it does.
  $('loadedRunBuildNote').hidden = !hasLoadedSchedule;
  if (hasLoadedSchedule) $('loadCoursesBtn').setAttribute('aria-describedby', 'loadedRunBuildNote');
  else $('loadCoursesBtn').removeAttribute('aria-describedby');
  $('buildBtn').classList.toggle('d-none', hasLoadedSchedule);
  if (hasLoadedSchedule) {
    $('buildBtn').disabled = true;
    $('buildBtn').title = T.loadedRunAction;
  } else {
    $('buildBtn').disabled = _builderBusy || laneHeld || !_coursesLoaded || !getCheckedValues('courseList').length;
    $('buildBtn').title = '';
  }
  updateExportState();
  updateEditingStatus();
}

// Answers with what the caller has to say of locks that do not come along, if any.
function enterFreshBuildMode() {
  let said = '';
  clearOutsideCourses();
  clearExamCourseSourceError();
  clearJobNotice();
  cancelDraftChecks();
  clearLockRefusal();
  // Leaving a saved run for a new Build: its SAVED locks are what a Build can
  // keep (the draft was discarded), so they come along, with the run they are
  // kept from. Leaving no saved run keeps what the builder already holds.
  // Those of another term's timetable stay with it: the exams they hold are
  // none of the new one's.
  if (_savedResultData) {
    const locked = savedLocks().length > 0;
    const kept = locked && _savedResultData.exam_term === _runningTerm ? _savedResultData : null;
    if (locked && !kept) said = ` ${LOCK_TEXT.stay(_savedResultData.label, _runningTerm)}`;
    _lockSource = kept && { runId: _currentRunId ?? kept.run_id, run: kept };
    restoreLocksFromRun(kept);
  }
  _roomsForLocks = false;
  _currentResultData = null;
  _loadedRunForRebuild = false;
  _scheduleHasDraftMoves = false;
  _currentRunId = null;
  _savedEditorSignature = null;
  _observedEditorSignature = null;
  _evaluatedEditorSignature = null;
  _savedResultData = null;
  _evaluatedReportDirty = false;
  _evaluatedInputsChanged = false;
  _reviewedInputFingerprint = null;
  _foundExamIdentity = null;
  _drillCourseMetadata = new Map();
  _undoCommands = [];
  _redoCommands = [];
  $('etResults').classList.add('d-none');
  showExamView('setup');
  _checkState = 'checked';
  updatePinBar();
  updateLoadedRunActions();
  return said;
}

// The control that opened the details, so closing them returns there: a figure
// of the bar, one of all the figures and a quick metric open the same details.
let _drillOpener = null;
function rememberDrillOpener(element, type) {
  _drillOpener = { element, container: element.closest('[id]'), type };
}
// The opener, or the same control drawn again (the quick metrics are redrawn
// by every status update); null when it is gone. Every click or key that
// opens the details sets the opener first, so it is always theirs.
function drillOpenerTarget() {
  if (!_drillOpener) return null;
  const { container, type } = _drillOpener;
  if (_drillOpener.element.isConnected) return _drillOpener.element;
  return container?.isConnected ? [...container.querySelectorAll('[data-open-drill], .kpi-click[data-drill]')].find(candidate => (candidate.dataset.openDrill || candidate.dataset.drill) === type) || null : null;
}
// A control in a closed panel is reached through the panel's own button.
const drillControlWay = element => element?.closest('details:not([open])')?.querySelector('summary') || element;
const drillControlShown = element => {
  const folded = element.closest('details:not([open])');
  return !element.closest('[hidden], .d-none') && (!folded || element === folded.querySelector('summary'));
};

function closeDrill(restoreFocus = false) {
  const openers = [...document.querySelectorAll('[data-open-drill][aria-expanded="true"]')];
  const opener = restoreFocus === true ? drillOpenerTarget() : null;
  // The control that opened the details, or the way to it; if it is out of
  // sight, the first in sight that opens them.
  const candidates = [opener, ...openers, document.querySelector('.kpi-click.active')].filter(Boolean);
  const reached = opener && drillControlShown(drillControlWay(opener)) ? opener : null;
  const activeCard = reached || candidates.find(drillControlShown) || candidates[0];
  // A Check closes and reopens the details without a click: the opener stays
  // for that; a close that returns focus has used it.
  if (restoreFocus === true) _drillOpener = null;
  document.querySelectorAll('[data-open-drill]').forEach(button => button.setAttribute('aria-expanded', 'false'));
  $('kpiDrill').classList.add('d-none');
  document.querySelectorAll('.kpi-click.active').forEach(el => {
    el.classList.remove('active');
    el.setAttribute('aria-expanded', 'false');
  });
  if (restoreFocus === true) {
    const mappingNoticeClosed = activeCard?.id === 'examSectionMappingReview' && activeCard.closest('[hidden], .d-none');
    if (mappingNoticeClosed) focusExamView();
    else drillControlWay(activeCard)?.focus({ preventScroll: true });
  }
}

// Render helpers — each returns {title, head, body, colspan} for openDrill
function hideLegacyQaWarnings() {
  const panel = $('qaWarnings');
  if (!panel) return;
  panel.hidden = true;
  panel.classList.add('d-none');
  const body = $('qaBody');
  if (body) body.innerHTML = '';
}

function cloneData(data) {
  return JSON.parse(JSON.stringify(data || {}));
}

// A count a saved run never measured is null, shown as "—": never a zero.
const recordedCount = value => (Number.isFinite(value) ? value : null);
function showRecordedCount(element, value) {
  const count = recordedCount(value);
  if (count != null) { element.textContent = shownCount(count); return; }
  element.innerHTML = `<span aria-hidden="true">—</span><span class="visually-hidden">${IS_AR ? 'لم يُحسب' : 'Not calculated'}</span>`;
}

// The most invigilators one day needs; null when the run never counted them.
function busiestDayInvigilators(data) {
  const days = Object.values(data.qa?.rooms?.invigilators_per_day || {});
  return days.length ? Math.max(...days.map(counts => Number(counts?.total) || 0)) : null;
}

const EXAM_METRICS = [
  { id: 'kCourses', value: data => data.courses_count ?? data.qa?.total_courses ?? 0 },
  { id: 'kStudents', value: data => data.students_count ?? data.qa?.total_students ?? 0 },
  { id: 'kSlots', value: data => data.qa?.slots_used ?? 0 },
  { id: 'kMaxDay', value: data => data.qa?.max_exams_per_day_per_student ?? 0, lower: true },
  { id: 'kMultiExamDay', value: data => recordedCount(data.qa?.multi_exam_day_students), lower: true },
  { id: 'kOver2', value: data => data.qa?.students_over_limit_per_day ?? data.qa?.students_over_2_per_day ?? 0, lower: true,
    quick: IS_AR ? 'تجاوز الحد اليومي' : 'Over daily limit', drill: 'overload' },
  { id: 'kConflicts', value: data => data.qa?.conflict_count ?? 0, lower: true,
    quick: IS_AR ? 'التعارضات' : 'Clashes', drill: 'conflicts' },
  { id: 'kMaxCredit', value: data => data.qa?.max_credit_load_per_day ?? 0, lower: true },
  { id: 'kHeavyDay', value: data => data.qa?.heavy_day_students ?? 0, lower: true },
  { id: 'kRoomsUsed', value: data => data.qa?.rooms?.rooms_used ?? 0 },
  { id: 'kRoomUtil', value: data => Math.round(Number(data.qa?.rooms?.avg_utilization ?? 0) * 100), suffix: '%' },
  { id: 'kRoomUnassigned', value: data => data.qa?.rooms?.unassigned_room_sections?.length ?? 0, lower: true,
    quick: IS_AR ? 'مجموعات دون قاعة' : 'Groups without a room', drill: 'room-unassigned' },
  { id: 'kRoomDouble', value: data => data.qa?.rooms?.room_double_bookings?.length ?? 0, lower: true },
  { id: 'kInvigilators', value: data => recordedCount(data.qa?.rooms?.invigilators_total) },
  { id: 'kInvigilatorsDay', value: data => busiestDayInvigilators(data) },
  { id: 'kMultiSittingCount', value: data => data.qa?.multi_sitting_sections ?? 0 },
  { id: 'kThinCount', value: data => data.qa?.thin_courses?.length ?? 0 },
  { id: 'kThinClash', value: data => data.qa?.thin_clash_risk?.length ?? 0, lower: true },
];

function hasCurrentEvaluation() {
  return Boolean(_currentResultData && !needsExamSourceRebuild() && !_sourceCoursesRejected && _evaluatedEditorSignature === editorSignature()
    && ['checked', 'review'].includes(_checkState));
}

function metricComparison(metric, fresh) {
  if (needsExamSourceRebuild()) return { text: IS_AR ? 'تقرير سابق: مصدر المقررات يحتاج مراجعة' : 'An earlier report: the course source needs review', modifier: 'is-stale', compact: '' };
  if (!fresh) return { text: IS_AR ? 'من آخر فحص، قبل تغييراتك' : 'From the last check, before your changes', modifier: 'is-stale', compact: '' };
  const baseline = _savedResultData?.input_fingerprint;
  const current = _currentResultData?.input_fingerprint;
  if (!baseline || !current) return { text: IS_AR ? 'افحص واحفظ لبدء المقارنات' : 'Check and save to start comparisons', modifier: 'is-neutral' };
  if (baseline !== current) {
    const text = lockChangesSinceSave().length ? LOCK_TEXT.comparisonPaused : IS_AR ? 'المقارنة متوقفة: تغيّرت بيانات الجدول' : 'Comparison paused: timetable data changed';
    return { text, modifier: 'is-neutral' };
  }
  const suffix = metric.suffix || '';
  const saved = metric.value(_savedResultData);
  const checked = metric.value(_currentResultData);
  if (saved == null || checked == null) {
    // One side never measured this metric (a run saved before it existed).
    const shown = value => (value == null ? '—' : `${value}${suffix}`);
    return {
      text: IS_AR ? `المحفوظ ${shown(saved)} ← المفحوص ${shown(checked)}` : `Saved ${shown(saved)} → Checked ${shown(checked)}`,
      modifier: saved == null && checked == null ? 'is-neutral is-unchanged' : 'is-neutral',
      compact: `${shown(saved)} → ${shown(checked)}`,
    };
  }
  const before = Number(saved);
  const after = Number(checked);
  const difference = after - before;
  const change = difference ? `${difference > 0 ? '+' : '−'}${Math.abs(difference)}${metric.suffix ? (IS_AR ? ' نقطة' : ' pp') : ''}` : (IS_AR ? 'دون تغيير' : 'unchanged');
  return {
    text: IS_AR ? `المحفوظ ${before}${suffix} ← المفحوص ${after}${suffix} (${change})` : `Saved ${before}${suffix} → Checked ${after}${suffix} (${change})`,
    modifier: before === after ? 'is-neutral is-unchanged' : difference && metric.lower ? (difference < 0 ? 'is-better' : 'is-worse') : 'is-neutral',
    compact: `${before}${suffix} → ${after}${suffix}${difference ? ` (${change})` : ''}`,
    // The change alone ("−2"), for the figures of the bar; empty when unchanged.
    delta: difference ? change : '',
    saved: before,
  };
}

function updateMetricComparisons() {
  if (!_currentResultData || !_savedResultData) return;
  const fresh = hasCurrentEvaluation();
  for (const metric of EXAM_METRICS) {
    const value = $(metric.id);
    if (!value) continue;
    let delta = value.parentElement.querySelector('.et-kpi-delta');
    if (!delta) {
      delta = document.createElement('small');
      value.insertAdjacentElement('afterend', delta);
    }
    const comparison = metricComparison(metric, fresh);
    delta.className = `et-kpi-delta ${comparison.modifier}`;
    delta.textContent = comparison.text;
  }
  if ($('examQuickMetrics')) {
    const focused = document.activeElement?.closest?.('[data-open-drill]')?.dataset.openDrill;
    const metrics = ['kConflicts', 'kOver2', 'kRoomUnassigned'].map(id => EXAM_METRICS.find(metric => metric.id === id));
    $('examQuickMetrics').innerHTML = metrics.map(metric => {
      const comparison = metricComparison(metric, fresh);
      return `<button type="button" class="et-quick-metric" data-open-drill="${metric.drill}" aria-controls="kpiDrill" aria-expanded="${!$('kpiDrill').classList.contains('d-none') && $('kpiDrill').dataset.type === metric.drill}" ${_builderBusy ? 'disabled' : ''}><span class="et-quick-label">${metric.quick}</span><strong class="et-quick-value">${escapeAttr(metric.value(_currentResultData))}</strong><small class="et-quick-delta ${comparison.modifier}" dir="ltr" title="${escapeAttr(comparison.text)}">${escapeAttr(comparison.compact || '—')}</small></button>`;
    }).join('');
    const context = metricComparison(metrics[0], fresh);
    const contextText = context.compact ? (IS_AR ? 'المحفوظ، ثم آخر فحص' : 'Saved, then the latest check') : context.text;
    $('examQuickMetrics').insertAdjacentHTML('beforeend', `<small class="et-quick-context">${escapeAttr(contextText)}</small>`);
    if (focused) [...$('examQuickMetrics').querySelectorAll('[data-open-drill]')].find(button => button.dataset.openDrill === focused)?.focus({ preventScroll: true });
  }
}

/* ── The figures in the line of tabs ── */
// Seven figures of the latest check. One with cases behind it is a button that opens
// them ([data-open-drill]). A figure shows its change since the saved run by the
// full summary's own rule (metricComparison), and says what it counts on a hover.
const AR_GROUPS_WITHOUT_ROOM = { one: 'مجموعة واحدة دون قاعة', two: 'مجموعتان دون قاعة', few: '{n} مجموعات دون قاعة', many: '{n} مجموعة دون قاعة', other: '{n} مجموعة دون قاعة' };
const AR_ROOMS_DOUBLE_BOOKED = { one: 'قاعة واحدة محجوزة مرتين', two: 'قاعتان محجوزتان مرتين', few: '{n} قاعات محجوزة مرتين', many: '{n} قاعة محجوزة مرتين', other: '{n} قاعة محجوزة مرتين' };
const AR_INVIGILATORS = { one: 'مراقب واحد', two: 'مراقبان', few: '{n} مراقبين', many: '{n} مراقباً', other: '{n} مراقب' };
// A count as the page writes it: "1,526", in both languages.
const shownCount = count => Number(count).toLocaleString('en-US');

const HEALTH_TEXT = IS_AR ? {
  clashes: 'طلاب لديهم اختباران في الوقت نفسه',
  limit: n => `طلاب تجاوزوا الحد: ${arabicCount(n, AR_DAY_EXAMS, shownCount(n))} في اليوم`,
  students: 'طلاب لديهم اختباران أو أكثر في يوم واحد على الأقل',
  seats: (used, capacity) => `${shownCount(used)} من ${arabicCount(capacity, AR_DAY_SEATS, shownCount(capacity))}`,
  noRooms: 'لم تُسند القاعات',
  invigilators: most => `المطلوبون في كل القاعات${most == null ? '' : `، وأكبر عدد في يوم واحد ${shownCount(most)}`}`,
  rooms: 'مجموعات دون قاعة وقاعات محجوزة مرتين',
  unassigned: n => arabicCount(n, AR_GROUPS_WITHOUT_ROOM, shownCount(n)),
  double: n => arabicCount(n, AR_ROOMS_DOUBLE_BOOKED, shownCount(n)),
  notCalculated: 'لم يُحسب',
} : {
  clashes: 'Students with two exams at the same time',
  limit: n => `Students over the limit of ${shownCount(n)} exam${n === 1 ? '' : 's'} a day`,
  students: 'Students with two exams or more on at least one day',
  seats: (used, capacity) => `${shownCount(used)} of ${shownCount(capacity)} seats`,
  noRooms: 'Rooms not assigned',
  invigilators: most => `Needed in all the rooms${most == null ? '' : `, the most in one day ${shownCount(most)}`}`,
  rooms: 'Room groups without a room, and rooms booked twice',
  unassigned: n => `${shownCount(n)} without a room`,
  double: n => `${shownCount(n)} booked twice`,
  notCalculated: 'Not calculated',
};

// Whether the run's rooms were assigned: the run says so, or, saved before it
// did, the seats its rooms hold.
function examRoomsAssigned(data) {
  if (typeof data?.assign_rooms === 'boolean') return data.assign_rooms;
  return Number(data?.qa?.rooms?.total_capacity_used) > 0;
}

const examMetric = id => EXAM_METRICS.find(metric => metric.id === id);
const HEALTH_METRICS = {
  courses: examMetric('kCourses'),
  clashes: examMetric('kConflicts'),
  'over-limit': examMetric('kOver2'),
  'multi-day': examMetric('kMultiExamDay'),
  seats: examMetric('kRoomUtil'),
  // Staff to find: more or fewer is neither better nor worse.
  invigilators: examMetric('kInvigilators'),
  rooms: { value: data => (data.qa?.rooms?.unassigned_room_sections?.length ?? 0) + (data.qa?.rooms?.room_double_bookings?.length ?? 0), lower: true },
};

function renderHealthStrip() {
  const strip = $('examHealthStrip');
  const data = _currentResultData;
  if (!strip || !data) return;
  const fresh = hasCurrentEvaluation();
  const qa = data.qa || {};
  const rooms = qa.rooms || {};
  const roomsAssigned = examRoomsAssigned(data);
  const write = (element, text) => { if (element && element.textContent !== text) element.textContent = text; };
  // One figure (null: none, shown as a dash), what it counts, and its change
  // since the saved run.
  const figure = (key, value, note, { warn = false, compare = true, said = null } = {}) => {
    const cell = strip.querySelector(`[data-health="${key}"]`);
    if (!cell) return;
    if (note && cell.title !== note) cell.title = note;
    const shown = cell.querySelector('[data-health-value]');
    write(shown, value == null ? '—' : typeof value === 'number' ? shownCount(value) : String(value));
    if (value == null) shown.setAttribute('aria-hidden', 'true');
    else shown.removeAttribute('aria-hidden');
    shown.classList.toggle('is-warn', warn);
    const comparison = compare ? metricComparison(HEALTH_METRICS[key], fresh) : {};
    const delta = comparison.delta || '';
    const change = cell.querySelector('[data-health-change]');
    if (change) {
      write(change, delta);
      change.className = `et-fig-change${delta ? ` ${comparison.modifier}` : ''}`;
    }
    // Read with the figure: its change in words, or that it is the last check's.
    const told = delta || comparison.modifier === 'is-stale' ? comparison.text : '';
    write(cell.querySelector('[data-health-said]'), said ?? (value == null ? HEALTH_TEXT.notCalculated : told));
  };

  figure('courses', shownCount(HEALTH_METRICS.courses.value(data)), '');
  const clashes = HEALTH_METRICS.clashes.value(data);
  figure('clashes', shownCount(clashes), HEALTH_TEXT.clashes, { warn: clashes > 0 });
  const overLimit = HEALTH_METRICS['over-limit'].value(data);
  figure('over-limit', shownCount(overLimit), HEALTH_TEXT.limit(Number(qa.max_per_day ?? 2)), { warn: overLimit > 0 });
  // A saved run that never measured it shows a dash, as the full summary does.
  const multiDay = HEALTH_METRICS['multi-day'].value(data);
  figure('multi-day', multiDay == null ? null : shownCount(multiDay), HEALTH_TEXT.students);

  // Room problems: each kind is named, and opens its own cases.
  const problems = { 'room-unassigned': 0, 'room-double': 0 };
  if (roomsAssigned) {
    figure('seats', `${HEALTH_METRICS.seats.value(data)}%`, HEALTH_TEXT.seats(Number(rooms.total_demand ?? 0), Number(rooms.total_capacity_used ?? 0)));
    const invigilators = HEALTH_METRICS.invigilators.value(data);
    figure('invigilators', invigilators == null ? null : shownCount(invigilators), HEALTH_TEXT.invigilators(busiestDayInvigilators(data)));
    problems['room-unassigned'] = rooms.unassigned_room_sections?.length ?? 0;
    problems['room-double'] = rooms.room_double_bookings?.length ?? 0;
    figure('rooms', shownCount(HEALTH_METRICS.rooms.value(data)), HEALTH_TEXT.rooms);
  } else {
    // A run built without rooms has no seats and no room problems to count, and no invigilators.
    for (const key of ['seats', 'rooms']) figure(key, null, HEALTH_TEXT.noRooms, { compare: false, said: HEALTH_TEXT.noRooms });
  }
  strip.querySelector('[data-health="invigilators"]')?.toggleAttribute('hidden', !roomsAssigned);
  const roomsCell = strip.querySelector('[data-health="rooms"]');
  const links = roomsCell?.querySelector('[data-health-links]');
  if (links) {
    const any = problems['room-unassigned'] + problems['room-double'] > 0;
    roomsCell.querySelector('[data-health-value]').hidden = any;
    links.hidden = !any;
    for (const link of links.querySelectorAll('[data-open-drill]')) {
      const count = problems[link.dataset.openDrill];
      link.hidden = !count;
      write(link, (link.dataset.openDrill === 'room-double' ? HEALTH_TEXT.double : HEALTH_TEXT.unassigned)(count));
    }
  }
  // As the quick metrics: no details while the builder is busy.
  strip.querySelectorAll('[data-open-drill]').forEach(button => { button.disabled = _builderBusy; });
  fitHealthStrip();
}

// Where the line has no room for all its figures, whole ones leave it, the quiet
// ones first; exams without a room never do. All of them are behind the status.
function fitHealthStrip() {
  const strip = $('examHealthStrip');
  if (!strip) return;
  const cell = key => strip.querySelector(`[data-health="${key}"]`);
  const toSettle = cell('rooms')?.querySelector('[data-health-links]:not([hidden])');
  const steps = [
    [strip, 'is-brief'], [cell('courses'), 'is-out'], [cell('invigilators'), 'is-out'], [cell('seats'), 'is-out'],
    [cell('rooms'), toSettle ? 'is-nameless' : 'is-out'], [cell('multi-day'), 'is-out'], [cell('over-limit'), 'is-out'],
  ];
  strip.classList.remove('is-brief');
  strip.querySelectorAll('.et-fig').forEach(figure => figure.classList.remove('is-out', 'is-nameless'));
  for (const [part, leaves] of steps) {
    // A figure with no room left stands in a second line, out of sight.
    if (strip.scrollHeight <= strip.clientHeight + 1) return;
    part?.classList.add(leaves);
  }
}
if (typeof ResizeObserver !== 'undefined' && $('examHealthStrip')) new ResizeObserver(fitHealthStrip).observe($('examHealthStrip'));

function currentExamByIdentity(identity) {
  return _currentResultData?.schedule?.find(entry => (entry.course_identity || entry.course_code) === identity) || null;
}

function currentExamIsSelected(entry) {
  return Boolean(entry && getCheckedValues('courseList').includes(entry.course_code));
}

/* Say exactly what the minimum-change repair did. The move list is the point
   of the button: a registrar who pressed "fewest moves" needs to see which
   exams moved and where, not just that a run was saved. */
const AR_PLURAL = typeof Intl !== 'undefined' && Intl.PluralRules ? new Intl.PluralRules('ar') : null;
// Arabic agrees in five forms (one, two, few 3-10, many 11-99, other 100+);
// a 1-versus-more test gets every count from two upward wrong.
// The form follows the count; `shown` is how the count is written ("1,526").
function arabicCount(count, forms, shown = String(count)) {
  const category = AR_PLURAL ? AR_PLURAL.select(count) : (count === 1 ? 'one' : 'other');
  return (forms[category] || forms.other).replace('{n}', shown);
}

const AR_SECONDS = { one: 'ثانية واحدة', two: 'ثانيتين', few: '{n} ثوانٍ', many: '{n} ثانيةً', other: '{n} ثانية' };
const AR_EXAMS = { one: 'اختبار واحد', two: 'اختبارين', few: '{n} اختبارات', many: '{n} اختباراً', other: '{n} اختبار' };
const AR_REMAINING = { one: 'بقيت مخالفة واحدة', two: 'بقيت مخالفتان', few: 'بقيت {n} مخالفات', many: 'بقيت {n} مخالفةً', other: 'بقيت {n} مخالفة' };
const AR_UNSEATED = {
  one: 'تعذّر إيجاد موعد لاختبار واحد، فنُقل',
  two: 'تعذّر إيجاد موعد لاختبارين، فنُقلا',
  few: 'تعذّر إيجاد موعد لـ{n} اختبارات، فنُقلت',
  many: 'تعذّر إيجاد موعد لـ{n} اختباراً، فنُقلت',
  other: 'تعذّر إيجاد موعد لـ{n} اختبار، فنُقلت',
};

const REPAIR_TEXT = {
  moved: count => IS_AR ? `تم نقل ${arabicCount(count, AR_EXAMS)}` : `Moved ${count} exam${count === 1 ? '' : 's'}`,
  proven: () => IS_AR ? '، وهذا أقل عدد ممكن' : ', the fewest possible',
  showAll: count => IS_AR ? `عرض جميع التنقلات (${count})` : `Show all ${count} moves`,
  remainingCount: count => IS_AR
    ? arabicCount(count, AR_REMAINING)
    : `${count} rule break${count === 1 ? ' remains' : 's remain'}`,
  remaining: count => IS_AR
    ? `${REPAIR_TEXT.remainingCount(count)} بين اختبارات مثبّتة أو نقلتَها منذ آخر حفظ، ولم يُغيَّر موعد أيٍّ منها.`
    : `${REPAIR_TEXT.remainingCount(count)} between pinned exams or exams you moved since the last save; those exams were left where they are.`,
  unseated: count => IS_AR
    ? `${arabicCount(count, AR_UNSEATED)} إلى «${T.overflow}»:`
    : `${count} exam${count === 1 ? '' : 's'} could not be placed, so ${count === 1 ? 'it was' : 'they were'} moved to the ${T.overflow}:`,
  widened: () => IS_AR
    ? 'بعض هذه الاختبارات لم يكن في أي تعارض، ونُقل لإفساح المجال.'
    : 'Some of these exams were not in any clash; they were moved to make room.',
  stillOverflow: count => IS_AR
    ? `لا توجد تعارضات تحتاج إصلاحاً، لكن عدد الاختبارات في «${T.overflow}»: ${count}. استخدم «تحسين الجدول الحالي» لإعادة جدولتها.`
    : `No clashes to repair, but ${count} exam${count === 1 ? ' is' : 's are'} still in the ${T.overflow}. Use Optimize current timetable to place ${count === 1 ? 'it' : 'them'}.`,
  nothing: () => IS_AR
    ? 'لا يوجد ما يحتاج إصلاحاً: لا تعارض بين الاختبارات، ولا يجتمع اختباران من الفصل الدراسي نفسه في يوم واحد.'
    : 'Nothing to repair: no exams clash, and no study term has two exams on the same day.',
  failed: count => IS_AR
    ? `تعذّر إكمال الإصلاح، فلم يُنقل أي اختبار${count ? `، و${REPAIR_TEXT.remainingCount(count)}` : ''}. أعد المحاولة أو استخدم «تحسين الجدول الحالي».`
    : `The repair could not finish, so no exam was moved.${count ? ` ${REPAIR_TEXT.remainingCount(count)}.` : ''} Try again, or use Optimize current timetable.`,
  saved: () => IS_AR ? 'حُفظت النتيجة جدولاً جديداً في «الجداول المحفوظة».' : 'Saved as a new timetable in Saved timetables.',
  linkedClash: count => IS_AR
    ? `${arabicCount(count, AR_LINK_CLASH_REPAIR)} لا يفصل الإصلاح المقررات المرتبطة أبداً؛ ألغِ الربط أو راجع التسجيل.`
    : `${count} student${count === 1 ? ' is' : 's are'} registered in two linked courses: each sits two papers at one time. The repair never separates linked courses; unlink them or review the registration.`,
};

function repairMoveItem(move) {
  const arrow = IS_AR ? '←' : '→';
  // The arrow is decorative; the hidden word is what a screen reader hears.
  return `<li><strong><bdi dir="ltr">${escapeAttr(move.course_code)}</bdi></strong> `
    + `<bdi>${escapeAttr(examLocation(move.from))}</bdi> `
    + `<span aria-hidden="true">${arrow}</span><span class="visually-hidden">${IS_AR ? ' إلى ' : ' to '}</span> `
    + `<bdi>${escapeAttr(examLocation(move.to))}</bdi></li>`;
}

function describeMinimumChange(report, { saved = true } = {}) {
  // Whatever the server did is already done when this renders, so a malformed
  // report must degrade to a plainer message rather than throw a red "Error".
  const moves = (Array.isArray(report?.moves) ? report.moves : [])
    .filter(move => move && typeof move.course_code === 'string' && move.from && move.to);
  const unseated = (Array.isArray(report?.unseated) ? report.unseated : [])
    .filter(code => typeof code === 'string');
  const remaining = Number(report?.violations_after) || 0;
  // Exams already parked in Overflow are not clashes this repair can see, but
  // the board is not finished while they are there.
  const alreadyOverflow = Number(report?.already_overflow) || 0;
  // Students in two linked courses: a clash no repair may separate.
  const linkedClash = Number(report?.linked_clash_students) || 0;
  // Exams in locked cells, never moved, and breaches among them alone.
  const lockedCount = Number(report?.locked_count) || 0;
  const lockedViolations = Math.min(remaining, Number(report?.locked_violations) || 0);
  const solved = ['OPTIMAL', 'FEASIBLE'].includes(report?.status);

  if (!solved) {
    // Never blame the registrar for a solver that did not finish.
    return { html: `<p>${escapeAttr(REPAIR_TEXT.failed(remaining))}</p>`, clean: false };
  }
  const parts = [];
  // "No exams clash" would be untrue while students sit two linked papers at once.
  if (!moves.length && !unseated.length && !remaining && (alreadyOverflow || !linkedClash)) {
    parts.push(`<p>${escapeAttr(alreadyOverflow ? REPAIR_TEXT.stillOverflow(alreadyOverflow) : REPAIR_TEXT.nothing())}</p>`);
  }
  if (moves.length) {
    const lead = `${REPAIR_TEXT.moved(moves.length)}${report?.proven_minimal ? REPAIR_TEXT.proven() : ''}:`;
    const shown = moves.slice(0, 6).map(repairMoveItem).join('');
    const rest = moves.length > 6
      ? `<details><summary>${escapeAttr(REPAIR_TEXT.showAll(moves.length))}</summary><ul>${moves.slice(6).map(repairMoveItem).join('')}</ul></details>`
      : '';
    parts.push(`<p>${escapeAttr(lead)}</p><ul>${shown}</ul>${rest}`);
    if (report?.widened) parts.push(`<p>${escapeAttr(REPAIR_TEXT.widened())}</p>`);
  }
  if (unseated.length) {
    const codes = unseated.map(code => `<bdi dir="ltr">${escapeAttr(code)}</bdi>`).join(IS_AR ? '، ' : ', ');
    parts.push(`<p>${escapeAttr(REPAIR_TEXT.unseated(unseated.length))} ${codes}.</p>`);
  }
  if (remaining - lockedViolations) parts.push(`<p>${escapeAttr(REPAIR_TEXT.remaining(remaining - lockedViolations))}</p>`);
  if (lockedViolations) parts.push(`<p class="et-repair-locked">${escapeAttr(LOCK_TEXT.fixLockedRemain(lockedViolations))}</p>`);
  if (lockedCount) parts.push(`<p class="et-repair-locked">${escapeAttr(LOCK_TEXT.fixKept(lockedCount))}</p>`);
  if (linkedClash) parts.push(`<p class="et-repair-linked">${escapeAttr(REPAIR_TEXT.linkedClash(linkedClash))}</p>`);
  if (saved) parts.push(`<p>${escapeAttr(REPAIR_TEXT.saved())}</p>`);
  return { html: parts.join(''), clean: !remaining && !unseated.length && !alreadyOverflow && !linkedClash };
}

function showRepairReport(report, options) {
  const region = $('examRepairReport');
  if (!region) return;
  _repairReportRevision = _editorRevision;
  const summary = describeMinimumChange(report, options);
  region.classList.toggle('is-clean', summary.clean);
  region.classList.toggle('is-partial', !summary.clean);
  region.innerHTML = summary.html;
}

/* ── Optimize: what the search changed on the board ── */
// Optimize looks for a better timetable starting from the one on screen. It
// saves one only when it finds it; the numbers below are the server's, said in
// the registrar's words. The internal spacing score is never shown.
const AR_FIXED_KEPT = {
  one: 'بقي اختبار واحد مثبّت أو مقفل في موعده',
  two: 'بقي اختباران مثبّتان أو مقفلان في موعديهما',
  few: 'بقيت {n} اختبارات مثبّتة أو مقفلة في مواعيدها',
  many: 'بقي {n} اختباراً مثبّتاً أو مقفلاً في موعده',
  other: 'بقي {n} اختبار مثبّت أو مقفل في موعده',
};
const AR_SENT_TO_OVERFLOW = {
  one: 'نُقل اختبار واحد',
  two: 'نُقل اختباران',
  few: 'نُقلت {n} اختبارات',
  many: 'نُقل {n} اختباراً',
  other: 'نُقل {n} اختبار',
};
const AR_MOVED_BY_PINS = {
  one: 'نُقل اختبار واحد',
  two: 'نُقل اختباران',
  few: 'نُقلت {n} اختبارات',
  many: 'نُقل {n} اختباراً',
  other: 'نُقل {n} اختبار',
};
const AR_PLACE_BY_HAND = { one: 'حدّد موعده يدوياً.', two: 'حدّد موعديهما يدوياً.', other: 'حدّد مواعيدها يدوياً.' };
const OPTIMISE_TEXT = {
  found: () => IS_AR ? 'وجد التحسين جدولاً أفضل.' : 'Optimize found a better timetable.',
  // Saved although no better timetable was found: pins or locks were applied
  // (moved > 0, possibly moving unpinned exams to make room), or the request
  // changed courses, pins, links, locks or settings and nothing moved.
  notBetter: moved => IS_AR
    ? (moved
      ? `لم يجد التحسين جدولاً أفضل. طُبّقت التثبيتات والأقفال، ف${arabicCount(moved, AR_MOVED_BY_PINS)}، وحُفظ الجدول.`
      : 'لم يجد التحسين جدولاً أفضل. لم يُنقل أي اختبار، وحُفظ الجدول بالمقررات والتثبيتات والروابط والأقفال والإعدادات الحالية.')
    : (moved
      ? `Optimize found no better timetable. Your pins and locks were applied, which moved ${moved} exam${moved === 1 ? '' : 's'}; the timetable was saved.`
      : 'Optimize found no better timetable. No exam was moved; the timetable was saved with your current courses, pins, links, locks and settings.'),
  // Exams of one program and term spread over more days (the only gain).
  spreadOut: () => IS_AR
    ? 'زادت الأيام الفاصلة بين اختبارات البرنامج الواحد في الفصل الدراسي نفسه.'
    : 'Exams of the same program and term now have more days between them.',
  // The sentence a job panel has already said; the report then starts here.
  screenStays: () => IS_AR
    ? 'يبقى الجدول المعروض، بما فيه تغييراتك غير المحفوظة، كما هو.'
    : 'The timetable on screen, including any changes you have not saved, stays as it is.',
  noBetter: () => `${T.optimizeNoBetter} ${OPTIMISE_TEXT.screenStays()}`,
  ruleBreaks: () => IS_AR ? 'مخالفات القواعد بين الاختبارات القابلة للنقل' : 'Rule breaks among movable exams',
  // The "to clear rule breaks" reason is only certain when rule breaks fell.
  sentToOverflow: (count, clearedBreaks) => {
    if (IS_AR) return `${clearedBreaks ? 'لإزالة المخالفات ' : ''}${arabicCount(count, AR_SENT_TO_OVERFLOW)} إلى «${T.overflow}». ${arabicCount(count, AR_PLACE_BY_HAND)}`;
    const sentence = `${count} exam${count === 1 ? ' was' : 's were'} sent to the ${T.overflow}.`;
    return `${clearedBreaks ? `To clear rule breaks, ${sentence}` : sentence} Place ${count === 1 ? 'it' : 'them'} by hand.`;
  },
  multiExamDay: () => IS_AR ? 'طلاب لديهم اختباران أو أكثر في يوم واحد' : 'Students with 2+ exams in a day',
  overLimit: () => IS_AR ? 'طلاب تجاوزوا الحد اليومي للاختبارات' : 'Students over the daily exam limit',
  heavyDay: () => IS_AR ? 'طلاب لديهم يوم اختبارات مرتفع الساعات المعتمدة' : 'Students with a heavy-credit day',
  unseated: () => IS_AR ? `اختبارات في «${T.overflow}»` : `Exams in the ${T.overflow}`,
  // The busiest day's invigilator total as the rooms really came out.
  invigilatorPeak: () => IS_AR ? 'أكبر عدد مراقبين في يوم واحد' : 'Most invigilators needed in one day',
  moved: (moved, fixed) => {
    if (IS_AR) {
      const kept = fixed ? `، و${arabicCount(fixed, AR_FIXED_KEPT)}` : '';
      return moved ? `تم نقل ${arabicCount(moved, AR_EXAMS)}${kept}.` : `لم يُنقل أي اختبار${kept}.`;
    }
    const kept = fixed ? `${fixed} pinned or locked exam${fixed === 1 ? '' : 's'} stayed where ${fixed === 1 ? 'it was' : 'they were'}` : '';
    if (moved) return `${moved} exam${moved === 1 ? '' : 's'} moved${kept ? `; ${kept}` : ''}.`;
    return kept ? `No exam was moved; ${kept}.` : 'No exam was moved.';
  },
};

// The other times one exam could move to (the Move dialog), judged level by
// level as Optimize judges a timetable: the server's LEVELS, in its order.
// One level of Optimize's is missing on purpose - the invigilators over the
// busiest day: an estimate that outranked the students a move really spares.
const MOVE_TEXT = {
  levels: ['rule_breaks', 'unseated', 'seats_short', 'over_limit', 'heavy_day', 'multi_exam_day', 'spacing'],
  verdict: {
    better: IS_AR ? 'أفضل' : 'Better',
    same: IS_AR ? 'دون تغيير' : 'No change',
    worse: IS_AR ? 'أسوأ' : 'Worse',
  },
  level: {
    rule_breaks: () => OPTIMISE_TEXT.ruleBreaks(),
    unseated: () => OPTIMISE_TEXT.unseated(),
    seats_short: () => IS_AR ? 'طلاب بلا مقعد اختبار' : 'Students without an exam seat',
    over_limit: () => OPTIMISE_TEXT.overLimit(),
    heavy_day: () => OPTIMISE_TEXT.heavyDay(),
    multi_exam_day: () => OPTIMISE_TEXT.multiExamDay(),
  },
  // The spacing penalty is no count anyone reads: it says which way it went.
  spacing: better => better
    ? (IS_AR ? 'اختبارات البرنامج والفصل الدراسي نفسه أكثر تباعداً' : 'Exams of one program and term further apart')
    : (IS_AR ? 'اختبارات البرنامج والفصل الدراسي نفسه أكثر تقارباً' : 'Exams of one program and term closer together'),
  now: place => IS_AR ? `موعده الآن: ${place}` : `Now ${place}`,
  together: () => IS_AR ? 'تُنقل المقررات المرتبطة معاً.' : 'Linked courses move together.',
  clashes: items => IS_AR
    ? `يتعارض في هذا الوقت مع ${items.map(item => `${lockCodes(item.courses)} (${arabicCount(item.students, AR_STUDENT_COUNT)})`).join('، ')}`
    : `Clashes at this time with ${items.map(item => `${item.courses.join(' + ')} (${item.students} student${item.students === 1 ? '' : 's'})`).join(', ')}`,
  sameDay: codes => IS_AR
    ? `في اليوم نفسه مع ${lockCodes(codes)} من البرنامج والفصل الدراسي نفسيهما`
    : `Same program and term on this day as ${codes.join(', ')}`,
  loading: () => IS_AR ? 'جارٍ ترتيب الأوقات الأخرى لهذا الاختبار…' : 'Ranking the other times for this exam…',
  summary: (better, same, worse) => IS_AR
    ? `أفضل: ${better}، دون تغيير: ${same}، أسوأ: ${worse}`
    : `Better: ${better}, no change: ${same}, worse: ${worse}`,
  noneAsGood: () => IS_AR
    ? 'لا يوجد وقت آخر يُبقي الجدول بالجودة نفسها. الأوقات أدناه مرتبة من الأقل ضرراً.'
    : 'No other time keeps the timetable as good as it is now. The times below are ranked from the least harm.',
  noOther: () => IS_AR ? 'لا يوجد وقت آخر مفتوح لهذا الاختبار.' : 'There is no other open time for this exam.',
  worse: count => IS_AR ? `مواعيد تجعل الجدول أسوأ: ${count}` : `${count} that ${count === 1 ? 'makes' : 'make'} the timetable worse`,
  failed: message => IS_AR ? `تعذّر ترتيب الأوقات الأخرى: ${message}` : `Other times could not be ranked: ${message}`,
  sourceReview: () => IS_AR
    ? 'راجِع مصدر المقررات أولاً، ثم تُرتَّب الأوقات الأخرى.'
    : 'Review the course source first; then the other times can be ranked.',
  notMovable: () => IS_AR
    ? 'هذا الاختبار مثبت أو في خلية مقفلة، لذا يبقى في مكانه.'
    : 'This exam is pinned or in a locked period, so it stays where it is.',
  // Only Arabic needs it: in English the server's own sentence is shown.
  refused: () => 'لم يقبل الخادم الجدول المعروض كما هو. أعد تحميل الجدول ثم حاول مرة أخرى.',
  serverFault: () => 'حدث خطأ في الخادم، ولم يُنقل أو يُحفظ أي شيء. أعد المحاولة.',
  pinned: () => IS_AR
    ? 'هذا الاختبار مثبت. ألغِ تثبيته لعرض أوقات أخرى له ونقله.'
    : 'This exam is pinned. Unpin it to see other times for it and move it.',
};

const isPlainObject = value => value !== null && typeof value === 'object' && !Array.isArray(value);

function describeOptimisation(report, { saved = true, panelShown = false } = {}) {
  // Absent or malformed numbers count as none: the save is already done. A
  // number that is not finite, or absurdly large, is not a count either.
  const count = value => {
    const n = Math.max(0, Math.round(Number(value))) || 0;
    return Number.isFinite(n) ? Math.min(n, 999999) : 0;
  };
  const before = isPlainObject(report?.before) ? report.before : {};
  const known = isPlainObject(report?.after) && Object.keys(report.after).length > 0;
  const after = known ? report.after : {};
  const improved = report?.improved === true;
  const arrow = IS_AR ? '←' : '→';
  // Before then after, as the language reads; the arrow is decorative and the
  // hidden words are what a screen reader hears: "from 443 to 85".
  const pair = (from, to) => `<span class="visually-hidden">${IS_AR ? 'من ' : 'from '}</span><bdi dir="ltr">${escapeAttr(from)}</bdi> `
    + `<span aria-hidden="true">${arrow}</span><span class="visually-hidden">${IS_AR ? ' إلى ' : ' to '}</span> <bdi dir="ltr">${escapeAttr(to)}</bdi>`;
  const items = [];
  const line = (label, key) => {
    const was = count(before[key]);
    const now = count(after[key]);
    if (!was && !now) return;
    items.push(`<li>${escapeAttr(label)}: ${saved ? pair(was, now) : `<bdi dir="ltr">${escapeAttr(now)}</bdi>`}</li>`);
  };
  // A saved timetable that is not better has no student numbers to compare:
  // its "before" is the board as submitted, not a worse timetable.
  if (!saved || improved) {
    line(OPTIMISE_TEXT.ruleBreaks(), 'rule_breaks');
    line(OPTIMISE_TEXT.multiExamDay(), 'multi_exam_day');
    line(OPTIMISE_TEXT.overLimit(), 'over_limit');
    line(OPTIMISE_TEXT.heavyDay(), 'heavy_day');
    line(OPTIMISE_TEXT.unseated(), 'unseated');
  }
  // The invigilator peak: only when the server measured both timetables. Shown
  // even when equal, and a rise is a caution.
  const peakNumber = value => (typeof value === 'number' && Number.isFinite(value) && value >= 0 ? Math.min(Math.round(value), 999999) : null);
  const peak = saved && isPlainObject(report?.invigilator_peak) ? report.invigilator_peak : {};
  const peakBefore = peakNumber(peak.before);
  const peakAfter = peakNumber(peak.after);
  const peakShown = peakBefore !== null && peakAfter !== null;
  if (peakShown) items.push(`<li>${escapeAttr(OPTIMISE_TEXT.invigilatorPeak())}: ${pair(peakBefore, peakAfter)}</li>`);
  const parts = [];
  if (!saved) {
    // A job panel has already said the first sentence; a screen reader must not hear it twice.
    parts.push(`<p>${escapeAttr(panelShown ? OPTIMISE_TEXT.screenStays() : OPTIMISE_TEXT.noBetter())}</p>`);
  } else {
    parts.push(`<p>${escapeAttr(improved ? OPTIMISE_TEXT.found() : OPTIMISE_TEXT.notBetter(count(report?.moved)))}</p>`);
  }
  if (items.length) parts.push(`<ul>${items.join('')}</ul>`);
  // A gain that no shown number carries: say it plainly, without the score.
  const spacing = value => (typeof value === 'number' && Number.isFinite(value) ? value : null);
  const spacingBefore = spacing(before.spacing);
  const spacingAfter = spacing(after.spacing);
  if (saved && improved && spacingBefore !== null && spacingAfter !== null && spacingAfter < spacingBefore) {
    parts.push(`<p>${escapeAttr(OPTIMISE_TEXT.spreadOut())}</p>`);
  }
  if (saved) {
    if (improved) parts.push(`<p>${escapeAttr(OPTIMISE_TEXT.moved(count(report?.moved), count(report?.fixed)))}</p>`);
    // Rule breaks come first, even at the price of an exam in the Overflow,
    // and a pin may push another exam there on a timetable that is no better:
    // either way the exam needs a place by hand, and the report must say so.
    // The server counts exams seated before and now in the Overflow; older
    // saved runs lack it, so the net rise stands in.
    const sent = report?.sent_to_overflow === undefined
      ? count(after.unseated) - count(before.unseated)
      : count(report.sent_to_overflow);
    if (sent > 0) parts.push(`<p>${escapeAttr(OPTIMISE_TEXT.sentToOverflow(sent, improved && count(before.rule_breaks) > count(after.rule_breaks)))}</p>`);
    parts.push(`<p>${escapeAttr(REPAIR_TEXT.saved())}</p>`);
  }
  // Clean only when the server gave the numbers of the board and none is left.
  const clean = known && !count(after.rule_breaks) && !count(after.unseated) && !count(after.over_limit) && !count(after.staff_excess)
    && !(peakShown && peakAfter > peakBefore);
  return { html: parts.join(''), clean };
}

function showOptimisationReport(report, options) {
  // No report to read (the flag is off, or the answer is not an object): say nothing.
  if (!isPlainObject(report)) return;
  const region = $('examRepairReport');
  if (!region) return;
  _repairReportRevision = _editorRevision;
  let summary;
  try {
    summary = describeOptimisation(report, options);
  } catch (_) {
    // The answer is already applied when this renders: a report it cannot
    // read must never turn that into an error.
    summary = { html: `<p>${escapeAttr(options?.saved === false ? T.optimizeNoBetter : T.optimized)}</p>`, clean: false };
  }
  region.classList.toggle('is-clean', summary.clean);
  region.classList.toggle('is-partial', !summary.clean);
  region.innerHTML = summary.html;
}

function clearRepairReport() {
  const region = $('examRepairReport');
  if (!region || !region.innerHTML) return;
  region.innerHTML = '';
  region.classList.remove('is-clean', 'is-partial');
}
$('examReportClose')?.addEventListener('click', () => { clearRepairReport(); focusExamEditor(); });

/* ── Add courses: new courses into the saved timetable on the board ── */
// A committee builds part of its courses, perfects the board, then adds the
// rest to THAT board. The list shows every course of the timetable's own
// programs and students - no Load courses - with the courses already in it
// marked and never selectable; only the new ones can be ticked. The server
// places them, moving an existing exam only when that is the one way to seat
// a new one, and saves a new timetable beside this one.
const AR_COURSES_N = { one: 'مقرر واحد', two: 'مقرران', few: '{n} مقررات', many: '{n} مقرراً', other: '{n} مقرر' };
const AR_SITTINGS_N = { one: 'تسجيل اختبار واحد', two: 'تسجيلا اختبار', few: '{n} تسجيلات اختبار', many: '{n} تسجيل اختبار', other: '{n} تسجيل اختبار' };
const AR_COURSES_GEN = { one: 'مقرر واحد', two: 'مقررين', few: '{n} مقررات', many: '{n} مقرراً', other: '{n} مقرر' };
const AR_ADD_N = { one: 'إضافة مقرر واحد', two: 'إضافة مقررين', few: 'إضافة {n} مقررات', many: 'إضافة {n} مقرراً', other: 'إضافة {n} مقرر' };
const AR_ADDED_N = { one: 'أُضيف مقرر واحد', two: 'أُضيف مقرران', few: 'أُضيفت {n} مقررات', many: 'أُضيف {n} مقرراً', other: 'أُضيف {n} مقرر' };
const AR_MOVED_N = { one: 'نُقل اختبار واحد موجود', two: 'نُقل اختباران موجودان', few: 'نُقلت {n} اختبارات موجودة', many: 'نُقل {n} اختباراً موجوداً', other: 'نُقل {n} اختبار موجود' };
const AR_PERIODS_N = { one: 'فترة واحدة', two: 'فترتين', few: '{n} فترات', many: '{n} فترةً', other: '{n} فترة' };
const AR_GROUPS_N = { one: 'مجموعة واحدة', two: 'مجموعتين', few: '{n} مجموعات', many: '{n} مجموعةً', other: '{n} مجموعة' };
const AR_BREAKS_N = { one: 'مخالفة واحدة موجودة', two: 'مخالفتان موجودتان', few: '{n} مخالفات موجودة', many: '{n} مخالفةً موجودة', other: '{n} مخالفة موجودة' };
const AR_CHOSEN_N = { one: 'مقرر واحد مختار للإضافة', two: 'مقرران مختاران للإضافة', few: '{n} مقررات مختارة للإضافة', many: '{n} مقرراً مختاراً للإضافة', other: '{n} مقرر مختار للإضافة' };

// A course code, a day or a period reads left to right inside Arabic.
const addCode = code => (IS_AR ? isolateLtr(String(code)) : String(code));
const addCodes = codes => (codes || []).map(addCode).join(IS_AR ? '، ' : ', ');
const plural = (count, one, many) => `${count} ${count === 1 ? one : many}`;

const ADD_TEXT = {
  scope: (programs, groups) => {
    const all = IS_AR ? 'الكل' : 'all';
    const people = ['M', 'F'].filter(group => groups.includes(group)).concat(groups.filter(group => !['M', 'F'].includes(group)))
      .map(group => (IS_AR ? SETUP_TEXT.group[group] : SETUP_TEXT.group[group]?.toLocaleLowerCase()) || group);
    return IS_AR
      ? `البرامج: ${programs.length ? isolateLtr(programs.join(', ')) : all}؛ الطلاب: ${people.join('، ') || all}`
      : `Programs: ${programs.join(', ') || all}; students: ${people.join(', ') || all}`;
  },
  inTimetable: where => (IS_AR ? `في الجدول، ${isolate(where)}` : `In timetable, ${where}`),
  inTimetableOverflow: IS_AR ? `في الجدول، غير موزَّع (${T.overflow})` : `In timetable, not placed (${T.overflow})`,
  alreadyThere: IS_AR ? 'موجود في هذا الجدول' : 'already in this timetable',
  // "Current" registrations are the running term's. A timetable of another term
  // names its own, and is not told to drop an exam: it may long have been held.
  noRegistrations: data => {
    if (ofAnotherTerm(data)) return IS_AR ? `لا توجد تسجيلات للفصل ${isolateLtr(data.exam_term)}` : `no registrations of term ${data.exam_term}`;
    return IS_AR ? 'لا توجد تسجيلات حالية' : 'no current registrations';
  },
  addsAs: code => (IS_AR ? `يُضاف باسم ${isolateLtr(code)}` : `Added as ${code}`),
  sameCode: codes => (IS_AR ? `الرمز نفسه لـ${addCodes(codes)} في هذا الجدول` : `Same code as ${codes.join(', ')} in this timetable`),
  rowName: (code, name) => (IS_AR ? `إضافة ${isolateLtr(code)} — ${name}` : `Add ${code} — ${name}`),
  count: (shown, total, chosen) => (IS_AR
    ? `عرض ${shown} من ${arabicCount(total, AR_COURSES_GEN)}، ${arabicCount(chosen, AR_CHOSEN_N)}`
    : `Showing ${shown} of ${plural(total, 'course', 'courses')}, ${chosen} chosen to add`),
  submit: count => {
    if (!count) return IS_AR ? 'إضافة المقررات' : 'Add courses';
    return IS_AR ? arabicCount(count, AR_ADD_N) : `Add ${plural(count, 'course', 'courses')}`;
  },
  noneTicked: IS_AR ? 'حدّد مقرراً واحداً على الأقل لإضافته.' : 'Tick at least one course to add.',
  loading: IS_AR ? 'جارٍ تحميل مقررات برامج هذا الجدول وطلابه…' : "Loading the courses of this timetable's programs and students…",
  loadFailed: IS_AR ? 'تعذّر تحميل قائمة المقررات.' : 'The course list could not be loaded.',
  nothingToAdd: IS_AR ? 'جميع مقررات هذه البرامج وهؤلاء الطلاب موجودة في الجدول بالفعل.' : 'Every course of these programs and students is already in this timetable.',
  missing: (codes, data) => {
    const one = codes.length === 1;
    if (ofAnotherTerm(data)) {
      return IS_AR
        ? `لم تعد لـ${addCodes(codes)} تسجيلات للفصل ${isolateLtr(data.exam_term)}. لا يمكن إضافة مقررات ما ${one ? 'دام' : 'دامت'} في هذا الجدول.`
        : `${codes.join(', ')} ${one ? 'has' : 'have'} no registrations of term ${data.exam_term} any more. No courses can be added while ${one ? 'it is' : 'they are'} in this timetable.`;
    }
    return IS_AR
      ? `لم تعد لـ${addCodes(codes)} تسجيلات حالية. ${one ? 'احذفه' : 'احذفها'} من هذا الجدول واحفظه أولاً، ثم أضف المقررات.`
      : `${codes.join(', ')} ${one ? 'has' : 'have'} no current registrations. Remove ${one ? 'it' : 'them'} from this timetable and save it first, then add courses.`;
  },
  badName: IS_AR ? 'أدخل اسماً للجدول الجديد من سطر واحد، من 1 إلى 120 حرفاً.' : 'Enter a single-line name for the new timetable, 1 to 120 characters.',
  // The reason itself, where the registrar is looking, and where to fix it:
  // the status line that also says it sits in the setup section, behind this list.
  cannotSend: reason => (IS_AR
    ? `تعذّر إرسال إعدادات الجدول.${reason ? ` ${reason}` : ''} أغلق القائمة وصحّحها في «الإعداد».`
    : `The timetable settings could not be sent.${reason ? ` ${reason}` : ''} Close this list and correct them in Setup.`),
  unsaved: IS_AR
    ? 'احفظ تغييراتك، أو افتح الجدول المحفوظ مجدداً من «الجداول المحفوظة» لتجاهلها. تعمل إضافة المقررات على الجدول المحفوظ.'
    : 'Save your changes, or open the saved timetable again from Saved timetables to discard them. Adding courses works on the saved timetable.',
  defaultName: label => {
    const suffix = IS_AR ? ' + مقررات مضافة' : ' + added courses';
    let prefix = '';
    for (const character of String(label || '').trim()) {
      if (prefix.length + character.length > 120 - suffix.length) break;
      prefix += character;
    }
    return prefix.trimEnd() + suffix;
  },
  setupHeading: IS_AR ? 'مقررات أخرى لهذه البرامج' : 'Other courses of these programs',
  setupNone: IS_AR ? 'جميع مقررات هذه البرامج وهؤلاء الطلاب في هذا الجدول.' : 'Every course of these programs and students is in this timetable.',
  setupLoading: IS_AR ? 'جارٍ تحميل بقية المقررات…' : 'Loading the other courses…',
  setupFailed: IS_AR ? 'تعذّر تحميل بقية المقررات. افتح «الإعداد» مجدداً للمحاولة.' : 'The other courses could not be loaded. Open Setup again to retry.',
  inBadge: IS_AR ? 'في الجدول' : 'In timetable',
  setupCount: (shown, total, inRun) => (IS_AR
    ? `عرض ${shown} من ${arabicCount(total, AR_COURSES_GEN)}، ${inRun} في هذا الجدول`
    : `Showing ${shown} of ${plural(total, 'course', 'courses')}, ${inRun} in this timetable`),
  // The report.
  headline: (placed, requested, moved, proven) => {
    if (!moved) {
      if (placed === requested) return IS_AR ? `${arabicCount(placed, AR_ADDED_N)} دون نقل أي اختبار موجود.` : `Added ${plural(placed, 'course', 'courses')}. No existing exam moved.`;
      return IS_AR
        ? `أُضيف ${placed} من ${arabicCount(requested, AR_COURSES_GEN)} دون نقل أي اختبار موجود.`
        : `Added ${placed} of ${plural(requested, 'course', 'courses')}. No existing exam moved.`;
    }
    const added = placed === requested
      ? (IS_AR ? arabicCount(placed, AR_ADDED_N) : `Added ${plural(placed, 'course', 'courses')}`)
      : (IS_AR ? `أُضيف ${placed} من ${arabicCount(requested, AR_COURSES_GEN)}` : `Added ${placed} of ${plural(requested, 'course', 'courses')}`);
    return IS_AR
      ? `${added}. ${arabicCount(moved, AR_MOVED_N)} لإفساح المجال، وهو ${proven ? 'أقل عدد ممكن' : 'أقل عدد وُجد'}.`
      : `${added}. ${plural(moved, 'existing exam', 'existing exams')} moved to make room: the fewest ${proven ? 'possible' : 'found'}.`;
  },
  placedTitle: IS_AR ? 'مواعيد المقررات المضافة' : 'Where the new courses were placed',
  movedTitle: IS_AR ? 'الاختبارات الموجودة التي نُقلت' : 'Existing exams moved',
  madeRoomFor: codes => (IS_AR ? `لإفساح المجال لـ${addCodes(codes)}` : `to make room for ${codes.join(', ')}`),
  notPlacedTitle: IS_AR ? `لم تُوزَّع (${T.overflow})` : `Not placed (${T.overflow})`,
  showAll: count => (IS_AR ? `عرض الكل (${count})` : `Show all ${count}`),
  reason: row => {
    const blocked = row?.blocked_by || {};
    switch (row?.reason) {
      case 'bucket_days_full': {
        const bucket = Array.isArray(blocked.bucket) ? blocked.bucket[0] : null;
        if (bucket?.program) {
          return IS_AR
            ? `لبرنامج ${isolateLtr(bucket.program)} في المستوى ${bucket.programme_term} اختبار في كل يوم متاح.`
            : `${bucket.program} term ${bucket.programme_term} already has an exam on every open day.`;
        }
        return IS_AR ? 'لخطته الدراسية اختبار في كل يوم متاح.' : 'Its study term already has an exam on every open day.';
      }
      case 'blocked_by_fixed_exams': {
        const fixed = Array.isArray(blocked.fixed) ? blocked.fixed : [];
        return IS_AR
          ? `كل فترة متاحة تتعارض مع اختبارات لطلابه لا يمكن نقلها (مثبتة أو مقفلة أو نقلتها أنت${fixed.length ? `: ${addCodes(fixed)}` : ''}).`
          : `Every open period clashes with exams its students sit that cannot move (pinned, locked or moved by you${fixed.length ? `: ${fixed.join(', ')}` : ''}).`;
      }
      case 'only_locked_periods_free':
        return IS_AR ? 'الفترات الوحيدة المتاحة له مقفلة.' : 'The only periods free for it are locked.';
      case 'search_limit':
        return IS_AR ? 'توقف البحث عند حد العمل. استخدم «إصلاح بأقل تغيير» أو ضعه يدوياً.' : 'The search stopped at its work limit. Use Fix with fewest moves or place it by hand.';
      default:
        return IS_AR ? 'تعذّر إفساح مكان له دون نقل مزيد من الاختبارات. استخدم «إصلاح بأقل تغيير» أو ضعه يدوياً.' : 'No place could be made without moving more exams. Use Fix with fewest moves or place it by hand.';
    }
  },
  untouched: count => (IS_AR
    ? `تُركت ${arabicCount(count, AR_BREAKS_N)} في الجدول المحفوظ كما هي. استخدم «إصلاح بأقل تغيير» لإزالتها.`
    : `${plural(count, 'rule break', 'rule breaks')} already in the saved timetable ${count === 1 ? 'was' : 'were'} left as ${count === 1 ? 'it was' : 'they were'}. Use Fix with fewest moves to clear ${count === 1 ? 'it' : 'them'}.`),
  roomsChanged: count => (IS_AR
    ? `أُعيد توزيع القاعات في ${arabicCount(count, AR_PERIODS_N)}، وبقيت بقية القاعات كما حُفظت.`
    : `Rooms were reassigned in ${plural(count, 'period', 'periods')}; all other rooms are as saved.`),
  sectionsChanged: count => (IS_AR
    ? `تغيّرت التسجيلات منذ حفظ هذا الجدول في ${arabicCount(count, AR_GROUPS_N)} من شعب الاختبارات الموجودة.`
    : `Registrations changed since this timetable was saved for ${plural(count, 'section group', 'section groups')} of existing exams.`),
  unassigned: count => (IS_AR
    ? `لم تُخصَّص قاعة بعد لـ${arabicCount(count, AR_GROUPS_N)} من مجموعات المقررات المضافة.`
    : `${plural(count, 'section group', 'section groups')} of the new courses ${count === 1 ? 'has' : 'have'} no room yet.`),
};

// Why the server refused to add courses, in the page's words.
const ADD_REFUSALS = {
  add_courses_invalid: ['The courses to add could not be read. Close the list and open Add courses… again.', 'تعذّرت قراءة المقررات المطلوب إضافتها. أغلق القائمة وافتح «إضافة مقررات…» من جديد.'],
  add_courses_none: ['Tick at least one course to add.', 'حدّد مقرراً واحداً على الأقل لإضافته.'],
  add_courses_source_required: ['Open the saved timetable, then add courses to it.', 'افتح الجدول المحفوظ، ثم أضف المقررات إليه.'],
  add_courses_unsaved_changes: [
    'Save your changes, or open the saved timetable again from Saved timetables to discard them. Adding courses works on the saved timetable.',
    'احفظ تغييراتك، أو افتح الجدول المحفوظ مجدداً من «الجداول المحفوظة» لتجاهلها. تعمل إضافة المقررات على الجدول المحفوظ.',
  ],
  add_courses_already_in_timetable: ['This course is already in the timetable.', 'هذا المقرر موجود في الجدول بالفعل.'],
  add_courses_outside_scope: ["This course has none of this timetable's students.", 'لا يوجد لهذا المقرر أحد من طلاب هذا الجدول.'],
  add_courses_unavailable: ['This course has no registrations in the imported student timetables any more. Open Add courses… again to see the current list.', 'لم يعد لهذا المقرر تسجيلات في الجداول الدراسية المستوردة. افتح «إضافة مقررات…» مجدداً لرؤية القائمة الحالية.'],
};

function addCoursesRefusal(data) {
  const message = (ADD_REFUSALS[data.code] || ADD_REFUSALS.add_courses_invalid)[IS_AR ? 1 : 0];
  const courses = Array.isArray(data.courses) ? data.courses.map(String).filter(Boolean) : [];
  const error = new Error(courses.length ? `${message} (${addCodes(courses)})` : message);
  error.examRequestKind = 'add-courses';
  error.examAddCode = data.code;
  return error;
}

// Adding works on the saved board. A name or the shuffle setting is not a
// board edit; anything else Save would save is.
function addCoursesBlockedReason() {
  if (!_currentResultData || _savedEditorSignature === null) return '';
  const board = text => {
    try {
      const value = JSON.parse(text);
      delete value.label;
      delete value.randomize;
      return JSON.stringify(value);
    } catch (_) {
      return text;
    }
  };
  return board(editorSignature()) !== board(_savedEditorSignature) ? ADD_TEXT.unsaved : '';
}

function loadedScheduleShown() {
  return Boolean(_loadedRunForRebuild && _currentResultData && Array.isArray(_currentResultData.schedule) && _currentResultData.schedule.length);
}

async function fetchScopeCourses(runId) {
  const res = await fetch(`/ops/exam-timetable/${encodeURIComponent(runId)}/scope-courses/`, {
    headers: { 'X-CSRFToken': getCsrfToken() || CSRF },
  });
  const data = await readExamResponse(res);
  if (!res.ok || !data.ok) throw examResponseError(data);
  return data;
}

function addSearchText(course) {
  return [course.course_code, course.add_code, course.timetable_course_code, course.source_course_code, course.course_name || '', ...(course.programs || [])]
    .filter(Boolean).join(' ').toLocaleLowerCase();
}

function addPlacementText(course) {
  if (course.placement?.overflow) return ADD_TEXT.inTimetableOverflow;
  return ADD_TEXT.inTimetable(placeSaid(course.placement?.day || '', course.placement?.period));
}

let _addDialog = null;   // { runId, opener, data } while the list is open
let _addDialogSeq = 0;
// What was sent last from the list: { runId, identities, name }. A refusal
// (the server's, or a colleague's job holding the queue) must not cost the
// registrar their ticks - the re-selection the owner asked never to need. Kept
// until a new timetable is saved, or the list is dismissed.
let _addSent = null;

function addCoursesError(message, focus = null) {
  const error = $('examAddCoursesError');
  if (!error) return;
  error.textContent = message;
  error.hidden = !message;
  if (message && focus) focus.focus();
}

function openAddCoursesDialog(opener, { search = '' } = {}) {
  const dialog = $('examAddCoursesDialog');
  // The dialog is rendered only for those who may save: no dialog, no Add.
  if (!dialog || _builderBusy || !loadedScheduleShown() || !_currentRunId) return;
  if (needsExamSourceRebuild()) return;
  const blocked = addCoursesBlockedReason();
  if (blocked) {
    // Said where the registrar is looking, and Save offered: a disabled
    // button would have hidden why.
    const refusal = new Error(blocked);
    refusal.examRequestKind = 'add-courses';
    showExamRequestError(refusal, 'add-courses');
    const save = $('saveLoadedBtn');
    if (save && !save.disabled && !save.classList.contains('d-none')) save.focus();
    return;
  }
  clearExamRequestError('add-courses');
  const seq = ++_addDialogSeq;
  _addDialog = { runId: _currentRunId, opener: opener || $('addCoursesBtn'), data: null };
  const scope = _currentResultData.enrollment_scope || {};
  $('examAddCoursesScope').textContent = ADD_TEXT.scope(scope.programs || [], scope.sections || []);
  $('examAddCoursesSearch').value = search;
  $('examAddCoursesShow').value = 'all';
  const again = _addSent?.runId === _currentRunId ? _addSent : null;
  $('examAddCoursesName').value = again?.name || ADD_TEXT.defaultName($('etLabel').value || _currentResultData.label || '');
  $('examAddCoursesMissing').hidden = true;
  addCoursesError('');
  if (dialog.showModal) dialog.showModal();
  else dialog.setAttribute('open', '');
  $('examAddCoursesSearch').focus();
  loadAddCourses(seq);
}

async function loadAddCourses(seq) {
  const list = $('examAddCoursesList');
  $('retryAddCourses').hidden = true;
  list.setAttribute('aria-busy', 'true');
  list.innerHTML = String(safeHtml`<p class="et-add-empty">${ADD_TEXT.loading}</p>`);
  $('examAddCoursesCount').textContent = '';
  $('confirmAddCourses').textContent = ADD_TEXT.submit(0);
  let data;
  try {
    // Asked every time the list opens: a course can gain or lose its
    // registrations while the page stays open.
    data = await fetchScopeCourses(_addDialog.runId);
  } catch (err) {
    if (seq !== _addDialogSeq) return;
    list.setAttribute('aria-busy', 'false');
    list.innerHTML = String(safeHtml`<p class="et-add-empty">${ADD_TEXT.loadFailed}</p>`);
    addCoursesError(['auth', 'term-unknown'].includes(err?.examRequestKind) ? err.message : ADD_TEXT.loadFailed);
    $('retryAddCourses').hidden = false;
    return;
  }
  if (seq !== _addDialogSeq || !_addDialog) return;
  _addDialog.data = data;
  list.setAttribute('aria-busy', 'false');
  renderAddCourses();
}

// A course of the scope: a tick where it can be added, and a check where it is in the timetable already,
// with its time. `said` is what the name alone does not say: where it is, or under which code it comes.
function addCourseRow(course, data) {
  const inside = Boolean(course.in_timetable);
  const code = (inside ? course.timetable_course_code : course.add_code) || course.course_code;
  const name = courseDisplayName(course.course_name);
  const said = inside ? safeHtml`<span class="et-add-badge">${course.missing ? ADD_TEXT.noRegistrations(data) : addPlacementText(course)}</span><span class="visually-hidden">${ADD_TEXT.alreadyThere}</span>`
    : [code !== course.course_code && ADD_TEXT.addsAs(code), course.same_code_as?.length && ADD_TEXT.sameCode(course.same_code_as)]
      .filter(Boolean).map(note => safeHtml`<span class="et-add-note">${note}</span>`);
  const facts = safeHtml`<span class="et-course-code" dir="ltr">${code}</span><span class="et-add-course"><span class="et-course-name">${name}</span>${course.is_online ? safeHtml` <span class="et-online">${IS_AR ? 'إلكتروني' : 'Online'}</span>` : ''}</span><span class="et-add-said">${said}</span>
    <bdi class="et-add-programs" dir="ltr">${(course.programs || []).join(', ') || '–'}</bdi><span class="et-add-students"><span class="et-add-unit">${IS_AR ? 'الطلاب' : 'Students'} </span>${course.enrolled_count ?? '–'}</span>`;
  return inside
    ? safeHtml`<div class="et-add-row is-in" data-search="${addSearchText(course)}" data-state="in">${uiIcon('check', 16)}${facts}</div>`
    : safeHtml`<label class="et-add-row" data-search="${addSearchText(course)}" data-state="out"><input type="checkbox" value="${course.course_identity}" data-code="${code}" aria-label="${ADD_TEXT.rowName(code, name || code)}">${facts}</label>`;
}

function renderAddCourses() {
  const data = _addDialog?.data;
  const list = $('examAddCoursesList');
  if (!data) return;
  const missing = (Array.isArray(data.missing) ? data.missing : []).map(row => String(row.course_code || '')).filter(Boolean);
  $('examAddCoursesMissing').hidden = !missing.length;
  $('examAddCoursesMissing').textContent = missing.length ? ADD_TEXT.missing(missing, data) : '';
  const courses = [...(Array.isArray(data.courses) ? data.courses : [])]
    .sort((a, b) => String(a.in_timetable ? a.timetable_course_code : a.add_code || a.course_code)
      .localeCompare(String(b.in_timetable ? b.timetable_course_code : b.add_code || b.course_code), 'en', { numeric: true }));
  const missingRows = (Array.isArray(data.missing) ? data.missing : []).map(row => ({
    course_code: row.course_code, timetable_course_code: row.course_code, course_identity: row.course_identity, in_timetable: true, missing: true,
  }));
  const addable = courses.filter(course => !course.in_timetable);
  list.innerHTML = String(safeHtml`<div class="et-add-heads" aria-hidden="true"><span>${IS_AR ? 'المقرر' : 'Course'}</span><span>${IS_AR ? 'البرامج' : 'Programs'}</span><span>${IS_AR ? 'الطلاب' : 'Students'}</span></div>${[...courses, ...missingRows].map(course => addCourseRow(course, data))}${addable.length ? '' : safeHtml`<p class="et-add-empty">${ADD_TEXT.nothingToAdd}</p>`}`);
  // Sent before and refused: ticked again - only those still addable.
  const again = _addSent?.runId === _addDialog?.runId ? new Set(_addSent.identities) : null;
  list.querySelectorAll('input[type=checkbox]').forEach(box => {
    if (again?.has(box.value)) box.checked = true;
  });
  list.querySelectorAll('input[type=checkbox]').forEach(box => box.addEventListener('change', () => {
    addCoursesError('');
    filterAddCourses();
  }));
  filterAddCourses();
}

function filterAddCourses() {
  const list = $('examAddCoursesList');
  const rows = [...list.querySelectorAll('.et-add-row')];
  const terms = $('examAddCoursesSearch').value.trim().toLocaleLowerCase().split(/\s+/).filter(Boolean);
  const show = $('examAddCoursesShow').value;
  let shown = 0;
  for (const row of rows) {
    const box = row.querySelector('input[type=checkbox]');
    const state = show === 'all' || (show === 'addable' && box) || (show === 'chosen' && box?.checked);
    row.hidden = !state || !terms.every(term => row.dataset.search.includes(term));
    if (!row.hidden) shown += 1;
  }
  const chosen = list.querySelectorAll('input[type=checkbox]:checked').length;
  $('examAddCoursesCount').textContent = ADD_TEXT.count(shown, rows.length, chosen);
  $('confirmAddCourses').textContent = ADD_TEXT.submit(chosen);
}

function closeAddCoursesDialog({ restoreFocus = true, dismissed = false } = {}) {
  const dialog = $('examAddCoursesDialog');
  if (!dialog) return;
  if (dismissed) _addSent = null;
  const opener = _addDialog?.opener;
  _addDialogSeq += 1;
  _addDialog = null;
  if (dialog.close) dialog.close();
  else dialog.removeAttribute('open');
  $('examAddCoursesList').innerHTML = '';
  if (restoreFocus && opener?.isConnected) opener.focus({ preventScroll: true });
}

function submitAddCourses() {
  const data = _addDialog?.data;
  if (!data) return;
  const missing = (Array.isArray(data.missing) ? data.missing : []).map(row => String(row.course_code || '')).filter(Boolean);
  if (missing.length) { addCoursesError(ADD_TEXT.missing(missing, data)); return; }
  const ticked = [...$('examAddCoursesList').querySelectorAll('input[type=checkbox]:checked')];
  if (!ticked.length) { addCoursesError(ADD_TEXT.noneTicked, $('examAddCoursesSearch')); return; }
  const name = $('examAddCoursesName').value.trim();
  if (!name || name.length > 120 || [...name].some(character => character.charCodeAt(0) < 32 || character.charCodeAt(0) === 127)) { addCoursesError(ADD_TEXT.badName, $('examAddCoursesName')); return; }
  // Built and checked before the list closes: a refusal here keeps the ticks.
  // The name is the list's own; the setup's name field is not asked for.
  setupSays('');
  const payload = collectLoadedRunPayload('add_courses', { label: name });
  if (!payload) { addCoursesError(ADD_TEXT.cannotSend($('etStatus').textContent.trim())); return; }
  // Only what was ticked: a course already in the timetable is never sent.
  payload.added_courses = ticked.map(box => ({ course_identity: box.value, course_code: box.dataset.code }));
  _addSent = { runId: _addDialog.runId, identities: ticked.map(box => box.value), name };
  closeAddCoursesDialog({ restoreFocus: false });
  runLoadedRunAction('add_courses', $('addCoursesBtn'), T.addingCourses, T.coursesAdded, payload);
}

$('addCoursesBtn')?.addEventListener('click', event => openAddCoursesDialog(event.currentTarget));
$('courseOutsideAdd')?.addEventListener('click', event => openAddCoursesDialog(event.currentTarget, { search: $('courseSearch').value.trim() }));
$('examAddCoursesSearch')?.addEventListener('input', filterAddCourses);
$('examAddCoursesShow')?.addEventListener('change', filterAddCourses);
$('confirmAddCourses')?.addEventListener('click', submitAddCourses);
$('cancelAddCourses')?.addEventListener('click', () => closeAddCoursesDialog({ dismissed: true }));
$('retryAddCourses')?.addEventListener('click', () => {
  if (!_addDialog) return;
  addCoursesError('');
  loadAddCourses(++_addDialogSeq);
});
$('examAddCoursesDialog')?.addEventListener('cancel', event => { event.preventDefault(); closeAddCoursesDialog({ dismissed: true }); });

/* The setup list of a saved timetable: its own courses, then the rest of its
   scope, found by the same search. Fetched when the registrar opens the setup
   section on that timetable, or searches it - never on load - and forgotten
   when the run changes. */
let _outsideRunId = null;
let _outsideSeq = 0;

function clearOutsideCourses() {
  _outsideRunId = null;
  _outsideSeq += 1;
  $('courseOutsideGroup').hidden = true;
  $('courseOutsideList').replaceChildren();
  $('courseOutsideStatus').textContent = '';
  $('courseOutsideHeading').textContent = '';
}

async function ensureOutsideCourses() {
  const group = $('courseOutsideGroup');
  if (examView() !== 'setup') return;
  if (!loadedScheduleShown() || !_currentRunId || _builderBusy || needsExamSourceRebuild() || _sourceCoursesRejected) return;
  if (_outsideRunId === _currentRunId) return;
  const runId = _currentRunId;
  _outsideRunId = runId;
  const seq = ++_outsideSeq;
  group.hidden = false;
  $('courseOutsideHeading').textContent = ADD_TEXT.setupHeading;
  $('courseOutsideStatus').textContent = ADD_TEXT.setupLoading;
  $('courseOutsideList').replaceChildren();
  let data;
  try {
    data = await fetchScopeCourses(runId);
  } catch (err) {
    if (seq !== _outsideSeq) return;
    _outsideRunId = null;
    $('courseOutsideStatus').textContent = err?.examRequestKind === 'term-unknown' ? err.message : ADD_TEXT.setupFailed;
    return;
  }
  if (seq !== _outsideSeq || runId !== _currentRunId) return;
  const outside = (Array.isArray(data.courses) ? data.courses : []).filter(course => !course.in_timetable)
    .sort((a, b) => String(a.add_code || a.course_code).localeCompare(String(b.add_code || b.course_code), 'en', { numeric: true }));
  $('courseOutsideHeading').append(' ', Object.assign(document.createElement('span'), { className: 'n', textContent: shownCount(outside.length) }));
  $('courseOutsideStatus').textContent = outside.length ? '' : ADD_TEXT.setupNone;
  $('courseOutsideList').innerHTML = String(safeHtml`${outside.map(course => safeHtml`<tr class="et-course-option" data-search="${addSearchText(course)}" data-online="${course.is_online ? '1' : '0'}">${courseFactCells(course, course.add_code || course.course_code)}</tr>`)}`);
  filterCourseList();
}

// When the registrar opens the setup by its tab, or searches its courses. Not
// when the page opens it to point at a field: that is no request to read anything.
$('courseSearch')?.addEventListener('focus', () => ensureOutsideCourses());

/* The report of an Add, where Fix's report goes. */
function addReportItems(items, render) {
  const shown = items.slice(0, 6).map(render).join('');
  const rest = items.length > 6
    ? `<details><summary>${escapeAttr(ADD_TEXT.showAll(items.length))}</summary><ul>${items.slice(6).map(render).join('')}</ul></details>`
    : '';
  return `<ul>${shown}</ul>${rest}`;
}

function describeAddCourses(report) {
  const added = (Array.isArray(report?.added) ? report.added : []).filter(row => row && typeof row.course_code === 'string');
  const moves = (Array.isArray(report?.moves) ? report.moves : []).filter(move => move && typeof move.course_code === 'string' && move.from && move.to);
  const notPlaced = (Array.isArray(report?.not_placed) ? report.not_placed : []).filter(row => row && typeof row.course_code === 'string');
  const requested = Number(report?.requested_count) || added.length;
  const placed = Number.isFinite(Number(report?.placed_count)) ? Number(report.placed_count) : added.filter(row => row.placed).length;
  const parts = [`<p><strong>${escapeAttr(ADD_TEXT.headline(placed, requested, moves.length, Boolean(report?.proven_minimal)))}</strong></p>`];
  const onBoard = added.filter(row => row.placed);
  if (onBoard.length) {
    const entries = new Map((_currentResultData?.schedule || []).map(entry => [entry.course_code, entry]));
    parts.push(`<p class="et-add-report-title">${escapeAttr(ADD_TEXT.placedTitle)}</p>`);
    parts.push(addReportItems(onBoard, row => {
      const entry = entries.get(row.course_code);
      const label = `${IS_AR ? 'إظهار في الجدول' : 'Find in timetable'}: ${row.course_code} — ${courseDisplayName(entry?.course_name)}`;
      const find = entry
        ? ` <button type="button" class="et-add-find" data-find-exam="${escapeAttr(entry.course_identity || entry.course_code)}" aria-label="${escapeAttr(label)}">${IS_AR ? 'إظهار' : 'Find'}</button>`
        : '';
      return `<li><strong><bdi dir="ltr">${escapeAttr(row.course_code)}</bdi></strong> <bdi dir="ltr">${escapeAttr(examLocation(row.placed))}</bdi>${find}</li>`;
    }));
  }
  if (moves.length) {
    parts.push(`<p class="et-add-report-title">${escapeAttr(ADD_TEXT.movedTitle)}</p>`);
    parts.push(addReportItems(moves, move => {
      const why = Array.isArray(move.made_room_for) && move.made_room_for.length
        ? ` <span class="et-add-why">${escapeAttr(ADD_TEXT.madeRoomFor(move.made_room_for))}</span>` : '';
      return repairMoveItem(move).replace(/<\/li>$/, `${why}</li>`);
    }));
  }
  if (notPlaced.length) {
    parts.push(`<p class="et-add-report-title">${escapeAttr(ADD_TEXT.notPlacedTitle)}</p>`);
    parts.push(addReportItems(notPlaced, row => `<li><strong><bdi dir="ltr">${escapeAttr(row.course_code)}</bdi></strong> — ${escapeAttr(ADD_TEXT.reason(row))}</li>`));
  }
  const untouched = Number(report?.untouched_violations) || 0;
  if (untouched) parts.push(`<p>${escapeAttr(ADD_TEXT.untouched(untouched))}</p>`);
  const locked = Number(report?.locked_count) || 0;
  if (locked) parts.push(`<p class="et-repair-locked">${escapeAttr(LOCK_TEXT.fixKept(locked))}</p>`);
  const rooms = Array.isArray(report?.rooms_changed) ? report.rooms_changed : [];
  const periods = new Set(rooms.map(row => `${row?.day}|${row?.period}`)).size;
  if (periods) parts.push(`<p>${escapeAttr(ADD_TEXT.roomsChanged(periods))}</p>`);
  const sections = Number(report?.sections_changed) || 0;
  if (sections) parts.push(`<p>${escapeAttr(ADD_TEXT.sectionsChanged(sections))}</p>`);
  const unassigned = Number(report?.unassigned_added) || 0;
  if (unassigned) parts.push(`<p>${escapeAttr(ADD_TEXT.unassigned(unassigned))}</p>`);
  const linkedClash = Number(report?.linked_clash_students) || 0;
  if (linkedClash) parts.push(`<p class="et-repair-linked">${escapeAttr(REPAIR_TEXT.linkedClash(linkedClash))}</p>`);
  parts.push(`<p>${escapeAttr(REPAIR_TEXT.saved())}</p>`);
  return { html: parts.join(''), clean: !notPlaced.length && !untouched && !unassigned };
}

// The status line of a finished Add: never "added" when some were not - a
// screen reader hears it beside the report, and the two must agree.
function addCoursesStatus(report) {
  const requested = Number(report?.requested_count);
  const placed = Number(report?.placed_count);
  if (Number.isFinite(requested) && Number.isFinite(placed) && placed < requested) return T.coursesSavedNotAll;
  return T.coursesAdded;
}

function showAddCoursesReport(report) {
  const region = $('examRepairReport');
  if (!region) return;
  _repairReportRevision = _editorRevision;
  let summary;
  try {
    summary = describeAddCourses(report);
  } catch (_) {
    // The courses are already added when this renders: a report it cannot
    // read must never turn that into an error.
    summary = { html: `<p>${escapeAttr(T.coursesAdded)}</p>`, clean: false };
  }
  region.classList.toggle('is-clean', summary.clean);
  region.classList.toggle('is-partial', !summary.clean);
  region.innerHTML = summary.html;
  updateDrillActionAvailability();
}

// A day, and a day and time, as they are said: "Week 2, Mon", "Week 2, Mon 10:30".
// A label that is no weekday stays as the run has it.
function daySaid(day) {
  const place = WEEK_DAY_LABEL.exec(String(day));
  if (place) return `${IS_AR ? `الأسبوع ${place[1]}، ` : `Week ${place[1]}, `}${WEEK_DAY_NAMES[place[2]]}`;
  return WEEK_DAY_NAMES[day] || String(day ?? '');
}
function placeSaid(day, period = '') {
  return [daySaid(day), String(period || '').split('-')[0]].filter(Boolean).join(' ');
}

function examLocation(entry) {
  if (!entry) return IS_AR ? 'غير مثبت' : 'Not pinned';
  if (entry.day === 'OVERFLOW') return T.overflow;
  return placeSaid(entry.day, entry.period);
}

// Find and Move for an exam named in a list.
function examActionMarkup(entry, { allowStaleMove = false, allowMove = true, courseLabel = '' } = {}) {
  const identity = entry?.course_identity || entry?.course_code || '';
  const label = courseLabel || `${entry?.course_code || ''} — ${courseDisplayName(entry?.course_name)}`;
  const find = `${IS_AR ? 'إظهار في الجدول' : 'Find in timetable'}: ${label}`;
  const move = `${IS_AR ? 'نقل' : 'Move'}: ${label}`;
  return safeHtml`<span class="et-drill-actions"><button type="button" class="btn btn-icon btn-ghost" data-find-exam="${identity}" aria-label="${find}" title="${find}">${findIcon}</button>${allowMove
    ? safeHtml`<button type="button" class="btn btn-icon btn-ghost" data-move-exam="${identity}" data-allow-unchecked="${allowStaleMove ? 'true' : 'false'}" aria-label="${move}" title="${move}">${uiIcon('swap', 16)}</button>` : ''}</span>${allowMove ? safeHtml`<small class="et-drill-action-note"></small>` : ''}`;
}

// Exams the draft has placed elsewhere than the saved run (selected courses).
function movedSinceSave() {
  if (!_currentResultData || !_savedResultData) return [];
  const selected = new Set(getCheckedValues('courseList'));
  const baseline = new Map((_savedResultData.schedule || []).map(entry => [entry.course_identity || entry.course_code, entry]));
  return (_currentResultData.schedule || []).filter(entry => {
    const before = baseline.get(entry.course_identity || entry.course_code);
    return selected.has(entry.course_code) && before && (before.day !== entry.day || before.period !== entry.period);
  });
}

function updateChangeReview() {
  if (!$('examChangesContent') || !_currentResultData || !_savedResultData) return;
  const focused = document.activeElement;
  const focusedAction = focused?.closest?.('#examChangesContent') && (focused.hasAttribute('data-find-exam') ? 'data-find-exam' : focused.hasAttribute('data-move-exam') ? 'data-move-exam' : null);
  const focusedIdentity = focusedAction ? focused.getAttribute(focusedAction) : null;
  const focusedKind = focused?.closest?.('[data-change-kind]')?.dataset.changeKind;
  const baseline = new Map((_savedResultData.schedule || []).map(entry => [entry.course_identity || entry.course_code, entry]));
  const moved = movedSinceSave();
  const savedPins = new Map((_savedResultData.pinned || []).map(pin => {
    const course = (_savedResultData.schedule || []).find(entry => entry.course_code === pin.course_code);
    return [pin.course_identity || course?.course_identity || pin.course_code, pin];
  }));
  const pinChanges = [...new Set([...savedPins.keys(), ...Object.keys(_pinnedCourses)])].filter(identity => {
    const before = savedPins.get(identity);
    const after = _pinnedCourses[identity];
    return (!before !== !after) || (before && after && (before.day !== after.day || before.period !== after.period));
  });
  const linkChanges = linkChangesSinceSave();
  const lockChanges = lockChangesSinceSave();
  const changeTotal = moved.length + pinChanges.length + linkChanges.length + lockChanges.length;
  // Unsaved with nothing to list: the source data changed since the save.
  $('examTrayTitle').textContent = changeTotal ? RUN_HEAD_TEXT.unsaved(changeTotal) : RUN_HEAD_TEXT.unsavedAny;
  // Where it was and where it is; the words before each are for a screen reader.
  const times = (before, after) => safeHtml`<span class="et-change-times"><span class="visually-hidden">${IS_AR ? 'المحفوظ: ' : 'Saved: '}</span><bdi>${before}</bdi> <span aria-hidden="true">${IS_AR ? '←' : '→'}</span> <span class="visually-hidden">${IS_AR ? 'الحالي: ' : 'Current: '}</span><bdi>${after}</bdi></span>`;
  const row = (entry, before, after, kind) => safeHtml`<li class="et-change-item" data-change-identity="${entry.course_identity || entry.course_code}" data-change-kind="${kind}"><span class="et-change-course"><strong><bdi dir="ltr">${entry.course_code}</bdi></strong> <span class="et-course-name">${courseDisplayName(entry.course_name)}</span></span>${times(examLocation(before), examLocation(after))}${examActionMarkup(entry, { allowStaleMove: true })}</li>`;
  const movedRows = moved.map(entry => row(entry, baseline.get(entry.course_identity || entry.course_code), entry, 'placement'));
  const pinRows = pinChanges.map(identity => {
    const entry = currentExamByIdentity(identity) || baseline.get(identity) || _pinnedCourses[identity] || savedPins.get(identity);
    return row(entry, savedPins.get(identity), _pinnedCourses[identity], 'pin');
  });
  const linkRows = linkChanges.map(change => {
    const codes = change.members.map((member, index) => safeHtml`${index ? ' + ' : ''}<bdi dir="ltr">${member.course_code}</bdi>`);
    const names = change.members.map(member => courseDisplayName(member.course_name)).filter(Boolean).join(IS_AR ? '، ' : ', ');
    const state = linked => linked ? (IS_AR ? 'مرتبطة' : 'Linked') : (IS_AR ? 'غير مرتبطة' : 'Not linked');
    const first = currentExamByIdentity(change.members[0].course_identity) || change.members[0];
    // Find and Move act on the first course: on the whole link only while it is one.
    const actions = examActionMarkup(first, { allowStaleMove: true, courseLabel: change.saved ? '' : change.members.map(member => member.course_code).join(' + ') });
    return safeHtml`<li class="et-change-item" data-change-identity="${change.members[0].course_identity}" data-change-kind="link" data-change-link="${change.key}"><span class="et-change-course"><strong>${codes}</strong> <span class="et-course-name">${names}</span></span>${times(state(change.saved), state(!change.saved))}${actions}</li>`;
  });
  // A lock is a day or a period of it: listed by where it is, never by course.
  const lockRows = lockChanges.map(change => safeHtml`<li class="et-change-item et-change-lock" data-change-kind="lock" data-change-lock="${lockItemKey(change)}"><span class="et-change-course"><strong class="et-lock-where">${lockIcon(!change.saved)}<bdi>${placeSaid(change.day, change.period)}</bdi></strong> <span class="et-course-name">${change.period ? '' : LOCK_TEXT.wholeDay}</span></span>${times(LOCK_TEXT.lockedState(change.saved), LOCK_TEXT.lockedState(!change.saved))}</li>`);
  const group = (key, title, rows) => (rows.length ? safeHtml`<section class="et-change-group" data-change-group="${key}"><h4 class="side-h">${title} <span class="n">${rows.length}</span></h4><ul class="et-change-list">${rows}</ul></section>` : '');
  const anyLinks = _linkedExams.length || (_savedResultData.linked_exams || []).length;
  const none = anyLinks
    ? (IS_AR ? 'لم تتغير مواعيد الاختبارات أو تثبيتاتها أو روابطها عن الجدول المحفوظ.' : 'Exam placements, pins and linked exams match the saved timetable.')
    : (IS_AR ? 'لم تتغير مواعيد الاختبارات أو تثبيتاتها عن الجدول المحفوظ.' : 'Exam placements and pins match the saved timetable.');
  $('examChangesContent').innerHTML = String(safeHtml`${[
    group('placements', IS_AR ? 'مواعيد الاختبارات' : 'Exam times', movedRows),
    group('pins', IS_AR ? 'التثبيتات' : 'Pins', pinRows),
    group('links', IS_AR ? 'الاختبارات المرتبطة' : 'Linked exams', linkRows),
    group('locks', LOCK_TEXT.changesGroup, lockRows),
  ]}${changeTotal ? '' : safeHtml`<p class="et-change-empty">${none}</p>`}`);
  if (focusedAction) [...$('examChangesContent').querySelectorAll(`[${focusedAction}]`)].find(button => button.getAttribute(focusedAction) === focusedIdentity && button.closest('[data-change-kind]')?.dataset.changeKind === focusedKind)?.focus({ preventScroll: true });
}

// Calculation freshness and persistence are independent. Only the saved
// signature controls export; a successful check never marks a draft saved.
function updateEditingStatus() {
  const hasSchedule = Boolean(_currentResultData?.schedule?.length);
  const sourceRebuild = needsExamSourceRebuild();
  const fresh = hasSchedule && hasCurrentEvaluation();
  const state = sourceRebuild ? 'source' : _checkState;
  if ($('examEditToolbar')) $('examEditToolbar').classList.toggle('d-none', !hasSchedule);
  if ($('checkDraftBtn')) $('checkDraftBtn').disabled = !hasSchedule || _builderBusy || sourceRebuild;
  $('examSourceReviewNotice').hidden = !sourceRebuild;
  if ($('undoExamBtn')) $('undoExamBtn').disabled = _builderBusy || !_undoCommands.length;
  if ($('redoExamBtn')) $('redoExamBtn').disabled = _builderBusy || !_redoCommands.length;
  const labels = {
    checked: IS_AR ? 'تم الفحص' : 'Checked',
    stale: IS_AR ? 'تغييرات لم تُفحص' : 'Changes not checked',
    loading: IS_AR ? 'جارٍ الفحص…' : 'Checking…',
    error: IS_AR ? 'تعذّر الفحص' : 'Check failed',
    waiting: IS_AR ? 'في انتظار الخادم' : 'Waiting for the server',
    review: IS_AR ? 'بيانات المصدر تحتاج مراجعة' : 'Source data needs review',
    source: IS_AR ? 'مراجعة مصدر المقررات مطلوبة' : 'Course source review required',
  };
  // A lock change moves the input fingerprint on purpose (the locks are part
  // of what Save keeps): that review is worded as the lock change it is.
  const lockReview = _currentResultData && lockChangesSinceSave().length > 0;
  if (lockReview) labels.review = LOCK_TEXT.reviewLabel;
  const checkStatus = $('examCheckStatus');
  const checkText = hasSchedule ? labels[state] || labels.stale : '';
  if (checkStatus && checkStatus.textContent !== checkText) checkStatus.textContent = checkText;
  $('etResults').dataset.calculationState = hasSchedule ? state : '';
  // Nothing to press while the figures are the board's own, or on their way by themselves.
  $('checkDraftBtn').hidden = state === 'checked' || state === 'loading' || (state === 'stale' && $('examLiveUpdate').checked);
  // On the board only the day heads' invigilators are the check's: the rest is the board's own.
  for (const id of ['examSummaryCards', 'examHealthStrip', 'kStatusBanner', 'kpiDrill', 'schedGrid']) {
    $(id)?.classList.toggle('et-calculation-stale', hasSchedule && !fresh);
  }
  // Only what has to be read before going on; that a check is due, or on its way,
  // is said in the line above the board.
  const banner = $('draftImpactBanner');
  if (banner) {
    const bannerText = !hasSchedule || sourceRebuild ? ''
      : state === 'review'
        ? (lockReview ? LOCK_TEXT.reviewBanner : IS_AR ? 'انقر «فحص التغييرات» لمراجعة بيانات المصدر المحدثة قبل الحفظ.' : 'Click Check changes to review the updated source data before saving.')
        : state === 'error' || state === 'waiting' ? _checkError : '';
    banner.classList.toggle('d-none', !bannerText);
    if (banner.textContent !== bannerText) banner.textContent = bannerText;
  }
  renderRunHeader();
  updateMetricComparisons();
  renderHealthStrip();
  updateChangeReview();
  updateSectionMappingNotice();
  updateDrillActionAvailability();
  updateExportState();
  // The links are the editor's, as the board draws them: a Link or Unlink is
  // shown in Shared students before any Check.
  examReview?.update(_currentResultData && { ..._currentResultData, linked_exams: linkPayload() }, {
    stale: !fresh, blocked: sourceRebuild || _sourceCoursesRejected,
    visibleCodes: _coursesLoaded ? getCheckedValues('courseList') : null,
  });
  window.ExamRosterDrawer?.paintLinks();
  renderLinkWarnings();
  updateLinkBar();
  renderLockLine();
  renderLockBar();
  // The side panel follows the board, its review model and its student lists.
  renderExamInspector();
}

function cancelDraftChecks() {
  clearTimeout(_checkTimer);
  _checkTimer = null;
  _queuedCheck = false;
  _draftImpactSeq++;
}

function scheduleDraftCheck({ delay = LIVE_UPDATE_DELAY } = {}) {
  clearTimeout(_checkTimer);
  _checkTimer = null;
  if (!_currentResultData || needsExamSourceRebuild() || _builderBusy || !_scheduleHasDraftMoves
      || _evaluatedEditorSignature === editorSignature() || !$('examLiveUpdate')?.checked) return;
  _checkTimer = setTimeout(() => {
    _checkTimer = null;
    refreshDraftImpact();
  }, delay);
}

function updateCurrentScheduleMove(courseCode, day, period) {
  const entry = _currentResultData?.schedule?.find(item => item.course_code === courseCode);
  if (!entry) return;
  const slot = _currentResultData.slots.find(item => item.day === day && item.period === period);
  if (!slot) return;
  entry.day = day;
  entry.period = period;
  entry.slot_index = slot.index;
}

async function refreshDraftImpact({ force = false, review = false } = {}) {
  clearTimeout(_checkTimer);
  _checkTimer = null;
  if (!_currentResultData?.schedule?.length || needsExamSourceRebuild()) return false;
  if (_checkPromise) {
    _queuedCheck = true;
    await _checkPromise;
    // A waiting manual Check/Save must review the latest revision itself.
    if (force && (_evaluatedEditorSignature !== editorSignature() || (review && _currentResultData?.input_fingerprint !== _reviewedInputFingerprint))) return refreshDraftImpact({ force: true, review });
    return _evaluatedEditorSignature === editorSignature();
  }
  _checkRequestError = null;
  const payload = collectLoadedRunPayload('check_draft');
  if (!payload) {
    const workspaceAnchor = captureExamWorkspaceAnchor();
    _checkState = 'error';
    _checkError = $('etStatus').textContent;
    updateEditingStatus();
    restoreExamWorkspaceAnchor(workspaceAnchor);
    return false;
  }
  const revision = _editorRevision;
  const runId = _currentRunId;
  const signature = editorSignature();
  const seq = ++_draftImpactSeq;
  payload.editor_revision = revision;
  // A live retry while the solver is busy keeps saying it is waiting: it does
  // not flash "Checking…" and back on every attempt.
  if (force || _checkState !== 'waiting') {
    const loadingAnchor = captureExamWorkspaceAnchor();
    _checkState = 'loading';
    _checkError = '';
    updateEditingStatus();
    restoreExamWorkspaceAnchor(loadingAnchor);
  }
  const task = (async () => {
    try {
      const res = await fetch('/ops/exam-timetable/draft-impact/', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCsrfToken() || CSRF },
        body: JSON.stringify(payload),
      });
      const data = await readExamResponse(res);
      if (seq !== _draftImpactSeq || runId !== _currentRunId || revision !== _editorRevision || signature !== editorSignature()) return false;
      if (!res.ok || !data.ok) {
        const error = examResponseError(data);
        const retryAfter = Number(res.headers?.get?.('Retry-After'));
        if (retryAfter > 0) error.examRetryAfter = retryAfter * 1000;
        throw error;
      }
      if (data.editor_revision !== revision) throw new Error(IS_AR ? 'نتيجة فحص قديمة. أعد الفحص.' : 'The check response does not match this edit. Check again.');
      const checkedPlacements = new Map((data.schedule || []).map(entry => [entry.course_identity || entry.course_code, entry]));
      if (checkedPlacements.size !== payload.base_schedule.length || payload.base_schedule.some(entry => {
        const checked = checkedPlacements.get(entry.course_identity || entry.course_code);
        return !checked || checked.day !== entry.day || checked.period !== entry.period;
      })) throw new Error(IS_AR ? 'لا تطابق نتيجة الفحص المواعيد الحالية. أعد المحاولة.' : 'The check result does not match the current placements. Retry.');
      const workspaceAnchor = captureExamWorkspaceAnchor();
      clearExamRequestError('check');
      clearExamCourseSourceError();
      _evaluatedEditorSignature = signature;
      _checkState = 'checked';
      renderResults(data, { evaluation: true, preserveViewport: false });
      if (review) _reviewedInputFingerprint = data.input_fingerprint;
      else if (!_reviewedInputFingerprint || data.input_fingerprint !== _reviewedInputFingerprint) _checkState = 'review';
      updateLoadedRunActions();
      restoreExamWorkspaceAnchor(workspaceAnchor);
      return true;
    } catch (err) {
      if (seq === _draftImpactSeq && runId === _currentRunId && revision === _editorRevision) {
        const workspaceAnchor = captureExamWorkspaceAnchor();
        _checkRequestError = err;
        let changed = true;
        if (err.examRequestKind === 'solver-busy') {
          // Not a failure: the solver is someone else's for now. Say so where
          // the board is, show the job holding it, and check again after.
          // Live, it tries again by itself; Check and Save were asked for, so
          // the registrar is told to ask again - each in its own words.
          let waitText = JOB_TEXT.checkWaitLive(err.examHolder);
          if (force) waitText = review ? JOB_TEXT.checkWaitManual(err.examHolder) : JOB_TEXT.saveWait(err.examHolder);
          changed = _checkState !== 'waiting' || _checkError !== waitText;
          _checkState = 'waiting';
          _checkError = waitText;
          _checkWaitLive = !force;
          if (!force) scheduleDraftCheck({ delay: err.examRetryAfter || JOB_POLL.checkRetry });
          // An ended panel still on screen is not the job holding the solver.
          if (err.examHolder?.kind === 'exam_job' && (!_jobFollow || _jobFollow.outcome)) resumeExamJob();
        } else {
          _checkState = 'error';
          _checkError = showExamRequestError(err, 'check');
        }
        // Unchanged, repainting would only make the board's live lines speak again.
        if (changed) updateLoadedRunActions();
        restoreExamWorkspaceAnchor(workspaceAnchor);
      }
      return false;
    }
  })();
  _checkPromise = task;
  try { return await task; }
  finally {
    if (_checkPromise === task) _checkPromise = null;
    if (_queuedCheck) {
      _queuedCheck = false;
      scheduleDraftCheck();
    }
  }
}

$('examLiveUpdate')?.addEventListener('change', () => {
  try { localStorage.setItem(LIVE_UPDATE_KEY, $('examLiveUpdate').checked ? 'on' : 'off'); } catch (_) { /* Storage may be disabled. */ }
  cancelDraftChecks();
  if (!['error', 'review'].includes(_checkState)) {
    _checkState = _evaluatedEditorSignature === editorSignature() ? 'checked' : 'stale';
  }
  scheduleDraftCheck();
  updateEditingStatus();
});
$('checkDraftBtn')?.addEventListener('click', () => {
  if (!_builderBusy) refreshDraftImpact({ force: true, review: true });
});
$('reviewExamCourseSource')?.addEventListener('click', reviewExamCourseSource);

function uniqueByOrder(items) {
  const seen = new Set();
  const out = [];
  for (const item of items) {
    if (item == null || item === '' || seen.has(item)) continue;
    seen.add(item);
    out.push(item);
  }
  return out;
}

// The program and student chips of a saved run's scope (an empty list: all).
function applyScopeChips(scope) {
  for (const [key, containerId, countId] of [
    ['programs', 'progList', 'progCount'],
    ['sections', 'secList', 'secCount'],
  ]) {
    const selected = scope?.[key];
    if (!Array.isArray(selected)) continue;
    const inputs = [...$(containerId).querySelectorAll('input')];
    for (const cb of inputs) cb.checked = !selected.length || selected.includes(cb.value);
    updateChipCount(containerId, countId, inputs.length);
  }
}

function hydrateHeaderFromRun(data) {
  restorePinsFromRun(data);
  restoreLinksFromRun(data);
  $('etLabel').value = data.label ?? '';
  applyScopeChips(data.enrollment_scope);

  const slots = Array.isArray(data.slots) ? data.slots : [];
  const days = uniqueByOrder(slots.map(s => s.day).filter(Boolean));
  const periods = uniqueByOrder(slots.map(s => s.period).filter(Boolean));

  if (days.length) {
    _loadedRunDaysOverride = days;
    const firstDayToken = String(days[0]).split('-').at(-1);
    if (WORK_DAYS.includes(firstDayToken)) $('etStartDay').value = firstDayToken;
    $('etNumDays').value = String(days.length);
  }

  if (periods.length) {
    setPeriodRows(periods);
  }

  $('etMaxPerDay').value = String(data.qa?.max_per_day ?? 2);
  checkCalendarNumbers();

  const thinThreshold = Number(data.qa?.thin_threshold ?? 0);
  $('etRelaxThin').checked = thinThreshold > 0;
  showThinThreshold();
  $('etThinThreshold').value = String(thinThreshold > 0 ? thinThreshold : 4);

  const schedule = Array.isArray(data.schedule) ? data.schedule : [];
  const enrollmentCount = (code) => {
    const rows = data.section_enrollment?.[code];
    if (!Array.isArray(rows)) return '';
    return rows.reduce((sum, row) => sum + (parseInt(row.student_count, 10) || 0), 0);
  };
  const courseRows = [];
  const seenCourses = new Set();
  for (const entry of schedule) {
    const code = String(entry.course_code || '').trim();
    if (!code || seenCourses.has(code)) continue;
    seenCourses.add(code);
    const sourceCode = sourceCodeFromDisplay(code, entry.source_course_code);
    courseRows.push({
      course_code: code,
      source_course_code: sourceCode,
      course_name: entry.course_name || '',
      course_identity: entry.course_identity || '',
      course_label: entry.course_label || '',
      programs: entry.programs || [],
      enrolled_count: entry.enrolled_count ?? enrollmentCount(code),
      credit_hours: data.credit_map?.[code] ?? data.credit_map?.[sourceCode] ?? '',
      is_online: !!entry.is_online,
    });
  }
  const storedCourses = Array.isArray(data.courses) ? data.courses : [];
  for (const rawCode of storedCourses) {
    const code = String(rawCode || '').trim();
    if (!code || seenCourses.has(code)) continue;
    seenCourses.add(code);
    const sourceCode = sourceCodeFromDisplay(code);
    courseRows.push({
      course_code: code,
      source_course_code: sourceCode,
      course_name: '',
      course_identity: '',
      enrolled_count: enrollmentCount(code),
      credit_hours: data.credit_map?.[code] ?? data.credit_map?.[sourceCode] ?? '',
      is_online: false,
    });
  }
  if (courseRows.length) renderCourseList(courseRows);
  else clearCoursePreview();
}

function checkedExamReference(reference) {
  const key = typeof reference === 'string' ? reference : reference?.course_identity || reference?.course_code || reference?.code;
  return _drillCourseMetadata.get(key) || null;
}

function drillCourseMarkup(reference, options = {}) {
  const entry = checkedExamReference(reference);
  const code = entry?.course_code || (typeof reference === 'string' ? reference : reference?.course_code || reference?.code || '');
  const course = entry || { course_code: code, course_name: reference?.course_name || '' };
  const identity = entry?.course_identity || entry?.course_code || '';
  return examCourseCardMarkup(course, {
    identity,
    actions: examActionMarkup(entry, { ...options, courseLabel: `${code} — ${courseDisplayName(course.course_name) || code}` }),
  });
}

function drillCourseListMarkup(references) {
  return safeHtml`<span class="et-drill-course-list">${(references || []).map(reference => drillCourseMarkup(reference))}</span>`;
}

function studentGroupLabel(gender) {
  return gender === 'F' ? (IS_AR ? 'طالبات (F)' : 'Female students (F)')
    : gender === 'M' ? (IS_AR ? 'طلاب (M)' : 'Male students (M)') : String(gender || '—');
}

function sectionMappingLabel(status) {
  return status === 'ambiguous' ? (IS_AR ? 'عدة شعب محتملة' : 'Multiple possible sections')
    : status === 'missing' ? (IS_AR ? 'الشعبة غير مسجلة' : 'Section not recorded')
      : (IS_AR ? 'بيانات الشعبة غير متاحة' : 'Section information unavailable');
}

function sectionMappingReason(reason) {
  if (reason === 'no_recorded_section') return IS_AR ? 'لا توجد شعبة مقرر مسجلة لهذه التسجيلات.' : 'No teaching section is recorded for these enrollments.';
  if (reason === 'multiple_recorded_sections') return IS_AR ? 'تطابق هذه التسجيلات أكثر من شعبة مقرر مسجلة.' : 'These enrollments match more than one recorded teaching section.';
  return String(reason || '');
}

function examSectionMarkup(section, { showStudents = false, showGender = false } = {}) {
  // Official labels are data, including literal slashes and punctuation.
  // Room grouping is separate metadata, never a suffix parsed from the name.
  const official = String(section.section || '');
  const name = official.trim() ? official : sectionMappingLabel(section.mapping_status);
  const index = Number(section.room_group_index), count = Number(section.room_group_count);
  const group = Number.isInteger(index) && Number.isInteger(count) && index > 0 && count >= index && count > 1
    ? (IS_AR ? `مجموعة قاعة ${index} من ${count}` : `Room group ${index} of ${count}`) : '';
  const gap = official.trim() && ['missing', 'ambiguous'].includes(section.mapping_status) ? sectionMappingLabel(section.mapping_status) : '';
  return safeHtml`<div class="et-section-detail"><strong class="et-official-section"><bdi>${name}</bdi></strong>${showGender && section.gender ? safeHtml`<small>${studentGroupLabel(section.gender)}</small>` : ''}${
    group ? safeHtml`<small class="et-room-group">${group}</small>` : ''}${gap ? safeHtml`<small class="et-section-gap">${gap}</small>` : ''}${
    showStudents ? safeHtml`<small>${section.student_count ?? 0} ${T.students}</small>` : ''}</div>`;
}

function roomSectionsMarkup(row) {
  if (Array.isArray(row.section_parts) && row.section_parts.length) {
    return row.section_parts.map(part => examSectionMarkup(part, { showStudents: row.section_parts.length > 1 }));
  }
  return [examSectionMarkup(row), row.room_group ? safeHtml`<small class="et-room-group">${IS_AR ? 'مجموعة القاعة:' : 'Room group:'} <bdi>${row.room_group}</bdi></small>` : ''];
}

const AR_ENROLLMENTS = { one: 'تسجيل مقرر واحد', two: 'تسجيلا مقررين', few: '{n} تسجيلات مقررات', many: '{n} تسجيل مقرر', other: '{n} تسجيل مقرر' };
function updateSectionMappingNotice() {
  const notice = $('examSectionMappingNotice');
  if (!notice) return;
  const mapping = _currentResultData?.qa?.section_mapping;
  const missing = Number(mapping?.missing_enrollments || 0);
  const ambiguous = Number(mapping?.ambiguous_enrollments || 0);
  notice.hidden = !missing && !ambiguous;
  const previous = hasCurrentEvaluation() ? '' : (IS_AR ? 'آخر تحقق: ' : 'Last checked: ');
  const message = previous + (IS_AR
    ? `${[missing && `${arabicCount(missing, AR_ENROLLMENTS)} دون شعبة مسجلة`, ambiguous && `${missing ? ambiguous : arabicCount(ambiguous, AR_ENROLLMENTS)} بعدة شعب محتملة`].filter(Boolean).join('، و')}. راجع سجلات التسجيل لتأكيد الشعب.`
    : `${[missing && `${plural(missing, 'course enrollment has', 'course enrollments have')} no recorded section`, ambiguous && `${missing ? plural(ambiguous, 'has', 'have') : plural(ambiguous, 'course enrollment has', 'course enrollments have')} several possible sections`].filter(Boolean).join(', and ')}. Confirm the sections in the enrollment records.`);
  if ($('examSectionMappingText').textContent !== message) $('examSectionMappingText').textContent = message;
  const button = $('examSectionMappingReview');
  button.hidden = !mapping?.details?.length;
  button.disabled = _builderBusy;
}

function updateDrillActionAvailability() {
  const fresh = hasCurrentEvaluation();
  const selected = new Set(getCheckedValues('courseList'));
  const entries = new Map((_currentResultData?.schedule || []).map(entry => [entry.course_identity || entry.course_code, entry]));
  document.querySelectorAll('[data-find-exam], [data-move-exam]').forEach(button => {
    const entry = entries.get(button.dataset.findExam ?? button.dataset.moveExam);
    const selectable = entry && selected.has(entry.course_code);
    let reason = '';
    if (_builderBusy) reason = IS_AR ? 'انتظر اكتمال العملية الحالية.' : 'Wait for the current request to finish.';
    else if (!selectable) reason = IS_AR ? 'المقرر غير متاح ضمن التحديد الحالي.' : 'Course is unavailable in the current selection.';
    else if (button.hasAttribute('data-move-exam')) {
      const locked = lockedPlaceOf(entry.course_code);
      if (locked) reason = LOCK_TEXT.lockedOut(entry.course_code, locked.day, locked.period);
      else if (groupPin(entry.course_code)) reason = IS_AR ? 'ألغِ التثبيت للنقل.' : 'Unpin to move.';
      else if (needsExamSourceRebuild() && button.dataset.allowUnchecked !== 'true') reason = IS_AR ? 'راجع مصدر المقررات وأعد البناء قبل النقل من هذه التفاصيل السابقة.' : 'Review the course source and rebuild before moving from these previous details.';
      else if (!fresh && button.dataset.allowUnchecked !== 'true') reason = IS_AR ? 'تحقق من التغييرات قبل النقل من هذه التفاصيل السابقة.' : 'Check changes before moving from these previous details.';
    }
    button.disabled = Boolean(reason);
    button.title = reason || button.getAttribute('aria-label') || '';
    if (button.hasAttribute('data-move-exam')) {
      const note = button.closest('.et-drill-course')?.querySelector('.et-drill-action-note') || button.parentElement.querySelector('.et-drill-action-note');
      if (note) { note.textContent = reason; note.hidden = !reason; }
    }
  });
  const notice = $('examDrillNotice');
  if (notice) {
    notice.hidden = fresh || !_currentResultData;
    notice.textContent = fresh ? '' : needsExamSourceRebuild()
      ? (IS_AR ? 'هذه تفاصيل الجدول السابق. يمكنك إظهار المقرر في موضعه الحالي؛ راجع مصدر المقررات وأعد البناء لتحديث التفاصيل.' : 'These are details from the earlier timetable. Find shows the course at its current position; review the course source and rebuild to refresh these details.')
      : (IS_AR ? 'هذه تفاصيل آخر تحقق. يمكنك إظهار المقرر في موضعه الحالي؛ تحقق من التغييرات لتحديث التفاصيل وإتاحة النقل منها.' : 'These are the last checked details. Find shows the course at its current position; Check changes to refresh the details and enable Move here.');
  }
}

function revealExamChip(chip) {
  selectAgendaDayOf(chip);
  // To the middle of whatever scrolls the board; sideways, the column that
  // stays in view must not cover the card.
  chip.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'auto' });
  const grid = $('schedGrid');
  const viewport = grid.getBoundingClientRect();
  if (!viewport.width || !viewport.height) return;
  const rowHeader = chip.closest('tr')?.querySelector('th[scope="row"]')?.getBoundingClientRect();
  const target = chip.getBoundingClientRect();
  const { scroller, top, bottom } = examWorkspaceViewport(grid);
  if (bottom > top && target.height <= bottom - top - 16) {
    if (target.top < top + 8) scroller.scrollTop += target.top - top - 8;
    else if (target.bottom > bottom - 8) scroller.scrollTop += target.bottom - bottom + 8;
  }
  const left = viewport.left + (IS_AR ? 8 : (rowHeader?.width || 0) + 8);
  const right = viewport.right - (IS_AR ? (rowHeader?.width || 0) + 8 : 8);
  if (target.left < left) grid.scrollLeft += target.left - left;
  else if (target.right > right) grid.scrollLeft += target.right - right;
}

function findExamInTimetable(identity) {
  if (_builderBusy) return;
  const entry = currentExamByIdentity(identity);
  if (!currentExamIsSelected(entry)) return;
  showExamView('board');
  const chip = [...$('schedGrid').querySelectorAll('.et-course')].find(item => item.dataset.course === entry.course_code);
  if (!chip) return;
  _foundExamIdentity = identity;
  $('schedGrid').querySelectorAll('.et-found-exam').forEach(item => item.classList.remove('et-found-exam'));
  chip.classList.add('et-found-exam');
  selectAgendaDayOf(chip);
  chip.focus({ preventScroll: true });
  revealExamChip(chip);
  if ($('examFindStatus')) $('examFindStatus').textContent = `${entry.course_code} — ${courseDisplayName(entry.course_name)}${IS_AR ? '، ' : ', '}${examLocation(entry)}`;
}

document.addEventListener('click', event => {
  const find = event.target.closest('[data-find-exam]');
  if (find && !find.disabled) { findExamInTimetable(find.dataset.findExam); return; }
  const move = event.target.closest('[data-move-exam]');
  if (!move || move.disabled || _builderBusy) return;
  const entry = currentExamByIdentity(move.dataset.moveExam);
  if (!currentExamIsSelected(entry) || (!hasCurrentEvaluation() && move.dataset.allowUnchecked !== 'true')) return;
  openExamMoveDialog(entry.course_code);
});

// A time of the checked run, by its number or as "Mon:08:00-10:00", and the state
// of a case, in the lists below.
function slotSaid(value) {
  const slot = _slotsByIndex[value];
  if (slot) return placeSaid(slot.day, slot.period);
  const label = /^([^:]+):(.+)$/.exec(String(value));
  return label ? placeSaid(label[1], label[2]) : `#${value}`;
}
const casePill = (tone, text, extra = '') => safeHtml`<span class="pill-status${extra}" data-tone="${tone}">${text}</span>`;
const caseHead = cells => safeHtml`<tr>${cells.map(cell => (Array.isArray(cell) ? safeHtml`<th class="num">${cell[0]}</th>` : safeHtml`<th>${cell}</th>`))}</tr>`;
const caseList = items => items.map((item, index) => safeHtml`${index ? (IS_AR ? '، ' : ', ') : ''}${item}`);
const caseWhen = text => safeHtml`<bdi class="et-case-when">${text}</bdi>`;

const _drillRenderers = {
  'section-mapping'(rows) {
    return {
      title: IS_AR ? 'شعب المقررات التي تحتاج مراجعة' : 'Teaching sections requiring review',
      head: caseHead(IS_AR ? ['المقرر', 'فئة الطلاب', ['الطلاب'], 'المشكلة', 'التفاصيل'] : ['Course', 'Student group', ['Students'], 'Issue', 'Details']),
      body: rows.map(row => safeHtml`<tr><td>${drillCourseMarkup(row, { allowMove: false })}</td><td>${studentGroupLabel(row.gender)}</td><td class="num">${row.student_count ?? 0}</td><td>${sectionMappingLabel(row.mapping_status)}</td><td>${sectionMappingReason(row.reason)}</td></tr>`),
      colspan: 5,
    };
  },
  'room-unassigned'(rows) {
    return {
      title: IS_AR ? 'مجموعات دون قاعة' : 'Unassigned room groups',
      head: caseHead(IS_AR ? ['المقرر', 'الموعد', 'الشعبة ومجموعة القاعة', 'فئة الطلاب', ['الطلاب']] : ['Course', 'Time', 'Teaching section and room group', 'Student group', ['Students']]),
      body: rows.map(row => safeHtml`<tr><td>${rowLockMark(row)}${drillCourseMarkup(row)}</td><td>${caseWhen(placeSaid(row.day || '', row.period))}</td><td>${roomSectionsMarkup(row)}</td><td>${studentGroupLabel(row.gender)}</td><td class="num">${row.student_count ?? 0}</td></tr>`),
      colspan: 5,
    };
  },
  'room-double'(rows) {
    return {
      title: IS_AR ? 'تعارضات حجز القاعات' : 'Room double bookings',
      head: caseHead(IS_AR ? ['القاعة', 'الموعد', 'المقررات'] : ['Room', 'Time', 'Courses']),
      body: rows.map(row => safeHtml`<tr><td>${rowLockMark(row, row.courses)}<bdi dir="ltr">${row.room_code || ''}</bdi></td><td>${caseWhen(slotSaid(row.slot_index))}</td><td>${drillCourseListMarkup(row.courses)}</td></tr>`),
      colspan: 3,
    };
  },
  conflicts(rows) {
    const between = IS_AR ? '، ' : ', ';
    return {
      title: IS_AR ? 'التعارضات' : 'Clashes',
      head: caseHead(IS_AR ? ['النوع', 'الطالب أو المجموعة', 'الموعد', 'المقررات'] : ['Kind', 'Student or group', 'Time', 'Courses']),
      // A student in two linked courses sits both papers at one time: a real
      // clash that no tool may separate, so it says what it is.
      note: rows.some(r => r.kind === 'linked-same-slot') ? (IS_AR
        ? 'تعارض الاختبار المرتبط: طالب مسجل في مقررين مرتبطين يؤدي ورقتين في وقت واحد. لا يفصل «إصلاح بأقل تغيير» المقررات المرتبطة؛ ألغِ الربط أو راجع التسجيل.'
        : 'A linked-exam clash is a student registered in two linked courses: two papers at one time. Fix with fewest moves never separates linked courses; unlink them or review the registration.') : '',
      body: rows.map(r => {
        const isBucket = r.kind === 'bucket-day';
        const kind = isBucket ? casePill('warning', IS_AR ? 'مجموعة' : 'Bucket')
          : r.kind === 'linked-same-slot' ? casePill('critical', IS_AR ? 'تعارض اختبار مرتبط' : 'Linked-exam clash', ' et-linked-clash')
            : casePill('critical', IS_AR ? 'طالب' : 'Student');
        const who = isBucket ? `${r.program || ''}${between}${IS_AR ? 'الفصل' : 'Term'} ${r.programme_term ?? ''}` : r.student_id;
        return safeHtml`<tr><td>${rowLockMark(r, r.courses)}${kind}</td><td><bdi>${who}</bdi></td><td>${caseWhen(isBucket ? daySaid(r.day || '') : slotSaid(r.slot_index))}</td><td>${drillCourseListMarkup(r.courses)}</td></tr>`;
      }),
      colspan: 4,
    };
  },
  overload(rows) {
    return {
      title: IS_AR ? 'الطلاب فوق الحد اليومي' : 'Students over the daily limit',
      head: caseHead(IS_AR ? ['الطالب', 'اليوم', ['الاختبارات'], 'المقررات'] : ['Student', 'Day', ['Exams'], 'Courses']),
      body: rows.map(r => safeHtml`<tr><td><bdi>${r.student_id}</bdi></td><td>${caseWhen(daySaid(r.day))}</td><td class="num et-case-count">${r.count}</td><td>${drillCourseListMarkup(r.courses)}</td></tr>`),
      colspan: 4,
    };
  },
  heavy(rows) {
    return {
      title: IS_AR ? 'الطلاب في يوم ثقيل' : 'Students with a heavy day',
      head: caseHead(IS_AR ? ['الطالب', 'اليوم', ['مجموع الساعات'], 'الشدة', 'المقررات'] : ['Student', 'Day', ['Credit hours'], 'Severity', 'Courses']),
      body: rows.map(r => safeHtml`<tr><td><bdi>${r.student_id}</bdi></td><td>${caseWhen(daySaid(r.day))}</td><td class="num">${r.total_credits}</td><td>${r.penalty >= 100
        ? casePill('critical', IS_AR ? 'حرج' : 'Critical') : casePill('warning', IS_AR ? 'مرتفع' : 'High')}</td><td>${drillCourseListMarkup(r.courses)}</td></tr>`),
      colspan: 5,
    };
  },
  // Exam pairs and how many students sit both on that day. Never students.
  // The count comes second so a phone shows it without scrolling past cards.
  'same-day-pairs'(rows) {
    const examCell = exam => safeHtml`${drillCourseMarkup(exam?.code || '')}<small class="et-pair-period"><bdi dir="ltr">${exam?.period || ''}</bdi></small>`;
    const clash = safeHtml`<span class="pill-status et-pair-clash" data-tone="critical" title="${IS_AR ? 'في الفترة نفسها، ومحسوب أيضاً ضمن التعارضات' : 'Same period, also counted under Clashes'}">${IS_AR ? 'تعارض' : 'Clash'}<span class="visually-hidden">${IS_AR ? ': في الفترة نفسها' : ': same period'}</span></span>`;
    return {
      title: IS_AR ? 'أزواج الاختبارات في اليوم نفسه' : 'Exam pairs on the same day',
      // A student is in every pair they sit on a day, so pairs outnumber the card.
      note: IS_AR
        ? 'يُحسب الطالب في كل زوج يؤديه في اليوم نفسه (ثلاثة اختبارات تكوّن ثلاثة أزواج)، لذا قد يزيد مجموع الأعداد على الرقم أعلاه.'
        : 'A student is counted in every pair they sit on the same day (three exams make three pairs), so these counts can add up to more than the figure above.',
      head: caseHead(IS_AR ? ['اليوم', ['طلاب يؤدون الاختبارين'], 'الاختبار الأول', 'الاختبار الثاني'] : ['Day', ['Students sitting both'], 'First exam', 'Second exam']),
      body: rows.map(row => {
        const [first, second] = row.courses || [];
        return safeHtml`<tr><td class="et-pair-day">${caseWhen(daySaid(row.day || ''))}</td><td class="num"><strong class="et-pair-count">${row.student_count ?? 0}</strong>${row.clash ? safeHtml` ${clash}` : ''}</td><td>${examCell(first)}</td><td>${examCell(second)}</td></tr>`;
      }),
      colspan: 4,
      empty: Array.isArray(_drillData['same-day-pairs'])
        ? (IS_AR ? 'لا يوجد طالب لديه أكثر من اختبار في يوم واحد.' : 'No student has more than one exam on a day.')
        : (IS_AR ? 'لم يُحسب هذا المؤشر لهذا الجدول المحفوظ. افحص التغييرات لحسابه.' : 'Not calculated for this saved timetable. Check changes to calculate it.'),
    };
  },
  'thin-courses'(rows) {
    return {
      title: IS_AR ? 'مقررات صغيرة سُمح بتعارضها' : 'Small courses allowed to clash',
      head: caseHead(IS_AR ? ['المقرر', ['الطلاب'], ['تعارضات أُسقطت'], 'المقررات المتعارضة'] : ['Course', ['Students'], ['Clashes allowed'], 'With these courses']),
      body: rows.map(r => safeHtml`<tr><td>${drillCourseMarkup(r.course_code)}</td><td class="num">${r.total_students}</td><td class="num">${r.dropped_edges}</td><td>${drillCourseListMarkup(r.neighbours)}</td></tr>`),
      colspan: 4,
    };
  },
  'multi-sitting'(rows) {
    return {
      title: IS_AR ? 'شعب موزعة على قاعات' : 'Sections split across rooms',
      head: caseHead(IS_AR ? ['المقرر', 'شعبة المقرر', ['الطلاب'], ['أكبر سعة قاعة'], ['مجموعات القاعات'], 'المواعيد', 'القاعات', 'الحالة']
        : ['Course', 'Teaching section', ['Students'], ['Largest room'], ['Room groups'], 'Times', 'Rooms', 'State']),
      body: rows.map(r => safeHtml`<tr><td>${rowLockMark(r, [r.course_code])}${drillCourseMarkup(r.course_identity || r.course_code)}</td><td>${examSectionMarkup(r, { showGender: true })}</td><td class="num">${r.enrolment || 0}</td><td class="num">${r.max_room_cap || 0}</td><td class="num">${r.sittings || 0}</td><td>${
        caseList([...new Set(r.slots || [])].map(slot => caseWhen(slotSaid(slot))))}</td><td>${
        caseList((r.rooms || []).map(room => safeHtml`<bdi dir="ltr" class="et-case-room">${!room || room === 'UNASSIGNED' ? (IS_AR ? 'دون قاعة' : 'Unassigned') : room}</bdi>`))}</td><td>${
        r.incomplete ? casePill('warning', IS_AR ? 'غير مكتمل' : 'Incomplete') : casePill('ok', IS_AR ? 'مكتمل' : 'Complete')}</td></tr>`),
      colspan: 8,
    };
  },
  // What the report found inside locked cells, grouped by kind: reported, never moved.
  'exam-locks'(rows) {
    const capacity = rows.some(row => row.kind === 'room_over_capacity');
    return {
      title: LOCK_TEXT.drillTitle,
      note: [LOCK_TEXT.drillNote, capacity ? LOCK_TEXT.capacityNote : ''].filter(Boolean).join(' '),
      head: caseHead(LOCK_TEXT.drillHead),
      body: rows.map(issue => {
        const kind = LOCK_ISSUE[issue.kind];
        return safeHtml`<tr class="et-lock-issue" data-lock-issue="${issue.kind}"><td><span class="et-lock-kind">${kind?.label || String(issue.kind || '')}</span></td><td>${caseWhen(placeSaid(issue.day || '', issue.period))}</td><td>${kind ? kind.detail(issue) : ''}</td></tr>`;
      }),
      colspan: 3,
      empty: Array.isArray(_drillData['exam-locks']) ? LOCK_TEXT.drillEmpty : LOCK_TEXT.barUnchecked,
    };
  },
  'thin-clash'(rows) {
    return {
      title: IS_AR ? 'تعارضات المقررات الصغيرة' : 'Clashes of the small courses',
      head: caseHead(IS_AR ? ['الطالب', 'الموعد', 'المقررات المتعارضة'] : ['Student', 'Time', 'Courses that clash']),
      body: rows.map(r => safeHtml`<tr><td><bdi>${r.student_id}</bdi></td><td>${caseWhen(slotSaid(r.slot_index))}</td><td>${drillCourseListMarkup(r.courses)}</td></tr>`),
      colspan: 3,
    };
  },
};

function openDrill(type, { navigate = false } = {}) {
  const panel = $('kpiDrill');
  const rows = _drillData[type] || [];
  const renderer = _drillRenderers[type];
  if (!renderer) {
    console.warn('Unknown drill type:', type);
    return;
  }

  // Toggle off if already open on same type
  const isOpen = !panel.classList.contains('d-none');
  if (isOpen && panel.dataset.type === type) { closeDrill(); return; }

  // Mark active card
  document.querySelectorAll('.kpi-click.active').forEach(el => {
    el.classList.remove('active');
    el.setAttribute('aria-expanded', 'false');
  });
  const card = document.querySelector(`.kpi-click[data-drill="${type}"]`);
  if (card) {
    card.classList.add('active');
    card.setAttribute('aria-expanded', 'true');
  }
  panel.dataset.type = type;

  const r = renderer(rows);
  $('kpiDrillTitle').textContent = r.title;
  $('kpiDrillNote').textContent = rows.length ? (r.note || '') : '';
  $('kpiDrillNote').hidden = !$('kpiDrillNote').textContent;
  $('kpiDrillHead').innerHTML = String(r.head);
  $('kpiDrillBody').innerHTML = String(safeHtml`${rows.length
    ? r.body
    : safeHtml`<tr><td colspan="${r.colspan}" class="et-drill-none">${r.empty || (IS_AR ? 'لا توجد بيانات' : 'No records')}</td></tr>`}`);
  panel.classList.remove('d-none');
  updateDrillActionAvailability();
  examReview?.refresh();
  document.querySelectorAll('[data-open-drill]').forEach(button => button.setAttribute('aria-expanded', String(button.dataset.openDrill === type)));
  if (navigate) {
    const title = $('kpiDrillTitle');
    title.setAttribute('tabindex', '-1');
    title.focus({ preventScroll: true });
    title.scrollIntoView({ block: 'start', inline: 'nearest', behavior: 'auto' });
  }
}

// Click handlers for KPI cards
document.addEventListener('click', (e) => {
  const card = e.target.closest('.kpi-click, [data-open-drill]');
  if (card && !_builderBusy) {
    const type = card.dataset.drill || card.dataset.openDrill;
    if (type) {
      rememberDrillOpener(card, type);
      openDrill(type, { navigate: true });
    }
    return;
  }
});

document.addEventListener('keydown', (event) => {
  if (event.key !== 'Enter' && event.key !== ' ') return;
  const card = event.target.closest?.('.kpi-click[role="button"]');
  if (!card || _builderBusy) return;
  event.preventDefault();
  if (!event.repeat && card.dataset.drill) {
    rememberDrillOpener(card, card.dataset.drill);
    openDrill(card.dataset.drill, { navigate: true });
  }
});

$('kpiDrillClose').addEventListener('click', () => closeDrill(true));

// Rebuild lookup from buckets_summary each time results arrive.
function buildProgramCoursesMap(bucketsSummary) {
  _programCourses = {};
  if (!Array.isArray(bucketsSummary)) return;
  for (const b of bucketsSummary) {
    const prog = (b.program || '').toLowerCase();
    if (!prog) continue;
    if (!_programCourses[prog]) _programCourses[prog] = new Set();
    for (const c of (b.courses || [])) _programCourses[prog].add(c.toLowerCase());
  }
}

/* ── Render Results ── */
function renderResults(data, { evaluation = false, preserveViewport = true } = {}) {
  // A new board: a notice about the one before no longer applies. A Check
  // re-renders the same board, and leaves it.
  if (!evaluation) clearJobNotice();
  const workspaceAnchor = evaluation && preserveViewport ? captureExamWorkspaceAnchor() : null;
  const openDrillType = !$('kpiDrill').classList.contains('d-none') ? $('kpiDrill').dataset.type : null;
  const matrixScroll = { left: $('etMatrixViewport').scrollLeft, top: $('etMatrixViewport').scrollTop };
  const matrixFocusKey = document.activeElement?.closest('[data-matrix-key]')?.dataset.matrixKey;
  _renderingResults = true;
  _runningTerm = data.running_term;
  if (evaluation) {
    const inputChanged = Boolean(_savedResultData?.input_fingerprint && data.input_fingerprint
      && _savedResultData.input_fingerprint !== data.input_fingerprint);
    const unrecorded = QA_ADDED_AFTER_SAVED_RUNS.filter(key => !Object.hasOwn(_savedResultData?.qa || {}, key));
    _evaluatedReportDirty = inputChanged || reportSignature(data, unrecorded) !== reportSignature(_savedResultData || {}, unrecorded);
    _evaluatedInputsChanged = inputChanged || (editorSignature() === _savedEditorSignature && _evaluatedReportDirty);
    if (!_evaluatedReportDirty && data.input_fingerprint && _savedResultData && !_savedResultData.input_fingerprint) {
      _savedResultData.input_fingerprint = data.input_fingerprint;
    }
    const calculated = new Map((data.schedule || []).map(entry => [entry.course_identity || entry.course_code, entry]));
    const placements = _currentResultData.schedule.map(entry => {
      const checked = calculated.get(entry.course_identity || entry.course_code);
      return { ...entry, ...(checked || {}), course_code: entry.course_code, course_identity: entry.course_identity,
        day: entry.day, period: entry.period, slot_index: entry.slot_index };
    });
    _currentResultData = { ..._currentResultData, ...cloneData(data), schedule: placements,
      run_id: _currentRunId, rebuild_mode: _currentResultData.rebuild_mode,
      pinned: Object.values(_pinnedCourses).map(pin => ({ ...pin })),
      linked_exams: linkPayload(), exam_locks: lockPayload() };
    data = _currentResultData;
  } else {
    cancelDraftChecks();
    restorePinsFromRun(data);
    // Before the saved signature is taken below: restored later, the page
    // would send no links, and the first Check would say the inputs changed.
    restoreLinksFromRun(data);
    // The same for the saved locks. A new board is its own source of locks.
    restoreLocksFromRun(data);
    _lockSource = null;
    _roomsForLocks = false;
    clearLockRefusal();
    _currentResultData = cloneData(data);
    // A new board (built, opened or saved) is the baseline its moved dots are
    // drawn against below, never the board before it.
    _savedResultData = cloneData(_currentResultData);
    _undoCommands = [];
    _redoCommands = [];
    _editorRevision = 0;
    _foundExamIdentity = null;
  }
  hideLegacyQaWarnings();
  _checkState = 'checked';
  _checkError = '';
  _linkError = null;
  buildProgramCoursesMap(data.buckets_summary);
  $('etResults').classList.remove('d-none');

  // Track run_id for Excel export link
  _currentRunId = data.run_id ?? null;
  const exportBtn = $('exportXlsx');
  if (_currentRunId) {
    exportBtn.href = `/ops/exam-timetable/${_currentRunId}/export.xlsx`;
    exportBtn.classList.remove('d-none');
  } else {
    exportBtn.classList.add('d-none');
  }

  // Show seed info if the timetable was built with randomised tie-breaking
  const seedInfo = $('etSeedInfo');
  if (data.seed != null) {
    seedInfo.textContent = IS_AR ? `بذرة: ${data.seed}` : `Seed: ${data.seed}`;
    seedInfo.classList.remove('d-none');
  } else {
    seedInfo.classList.add('d-none');
  }

  // KPIs
  $('kCourses').textContent  = shownCount(data.courses_count ?? data.qa?.total_courses ?? 0);
  $('kStudents').textContent = shownCount(data.students_count ?? data.qa?.total_students ?? 0);
  $('kSlots').textContent    = data.qa?.slots_used ?? 0;
  $('kMaxDay').textContent   = data.qa?.max_exams_per_day_per_student ?? 0;
  showRecordedCount($('kMultiExamDay'), data.qa?.multi_exam_day_students);

  const mpd = data.qa?.max_per_day ?? 2;
  $('kOverLabel').textContent = IS_AR
    ? `طلاب تجاوزوا ${arabicCount(mpd, AR_EXAMS)} في اليوم`
    : `Students with more than ${mpd} a day`;

  const overLimit = data.qa?.students_over_limit_per_day ?? data.qa?.students_over_2_per_day ?? 0;
  $('kOver2').textContent = shownCount(overLimit);
  $('kOver2').className   = 'v' + (overLimit > 0 ? ' warn' : '');

  const cc = data.qa?.conflict_count ?? 0;
  $('kConflicts').textContent = shownCount(cc);
  $('kConflicts').className   = 'v' + (cc > 0 ? ' warn' : '');

  // Credit KPIs
  const maxCr = data.qa?.max_credit_load_per_day ?? 0;
  $('kMaxCredit').textContent = maxCr;
  $('kMaxCredit').className   = 'v' + (maxCr > 8 ? ' warn' : '');
  const hd = data.qa?.heavy_day_students ?? 0;
  $('kHeavyDay').textContent = shownCount(hd);
  $('kHeavyDay').className   = 'v' + (hd > 0 ? ' warn' : '');

  // Room KPIs
  const rqa = data.qa?.rooms ?? {};
  $('kRoomsUsed').textContent = rqa.rooms_used ?? 0;
  const util = Number(rqa.avg_utilization ?? 0);
  $('kRoomUtil').textContent = `${(util * 100).toFixed(0)}%`;
  const unassigned = (rqa.unassigned_room_sections ?? []).length;
  $('kRoomUnassigned').textContent = unassigned;
  $('kRoomUnassigned').className = 'v' + (unassigned > 0 ? ' warn' : '');
  const doubleB = (rqa.room_double_bookings ?? []).length;
  $('kRoomDouble').textContent = doubleB;
  $('kRoomDouble').className = 'v' + (doubleB > 0 ? ' warn' : '');
  const staffed = examRoomsAssigned(data);
  $('kRoomSeats').hidden = !staffed;
  $('kRoomSeats').textContent = HEALTH_TEXT.seats(Number(rqa.total_demand ?? 0), Number(rqa.total_capacity_used ?? 0));
  // The invigilators those rooms need, in the men's and the women's apart where there are both.
  for (const [id, count] of [['kInvigilators', rqa.invigilators_total], ['kInvigilatorsDay', busiestDayInvigilators(data)]]) {
    $(id).parentElement.hidden = !staffed;
    showRecordedCount($(id), count);
  }
  const sides = [rqa.invigilators_total_M, rqa.invigilators_total_F];
  $('kInvigilatorsSplit').hidden = !sides.every(count => recordedCount(count) > 0);
  ['kInvigilatorsM', 'kInvigilatorsF'].forEach((id, index) => { $(id).textContent = shownCount(sides[index] ?? 0); });

  // Thin-relaxation KPIs — only shown when threshold > 0
  const thinThreshold = data.qa?.thin_threshold ?? 0;
  const thinCourses = data.qa?.thin_courses ?? [];
  const thinClash = data.qa?.thin_clash_risk ?? [];
  if (thinThreshold > 0) {
    $('kThinRow').classList.remove('d-none');
    $('kThinCount').textContent = thinCourses.length;
    $('kThinClash').textContent = thinClash.length;
    $('kThinClash').className = 'v' + (thinClash.length > 0 ? ' warn' : '');
  } else {
    $('kThinRow').classList.add('d-none');
  }

  // v2 honest status surface: primary_status + status_flags banner.
  // Always shown for v2+ payloads (the data is universally present);
  // hidden only when the payload pre-dates v2 entirely.
  const primaryStatus = data.primary_status;
  const statusFlags = Array.isArray(data.status_flags) ? data.status_flags : [];
  const banner = $('kStatusBanner');
  const copyMap = $('statusCopyMap');
  if (primaryStatus && copyMap) {
    banner.classList.remove('d-none');
    const labelKey = primaryStatus.replace(/-/g, '_');
    // Defensive fallback: an unknown primary_status value (a future
    // backend enum we don't yet know about) renders the raw key as
    // its label and a dot without a tone — never throws, never
    // silently disappears. The registrar sees an honest "I don't
    // recognise this status" signal rather than a missing card.
    const primaryLabel = copyMap.dataset[labelKey] || primaryStatus;
    const primaryEl = $('kStatusPrimary');
    primaryEl.textContent = primaryLabel;
    primaryEl.title = primaryLabel; // A narrow line cuts it short.
    primaryEl.dataset.tone = ({
      clean: 'ok',
      clean_with_approved_thin_conflicts: 'ok',
      requires_room_action: 'warning',
      requires_section_review: 'warning',
      contains_overflow: 'warning',
      contains_manual_override: 'warning',
      contains_workload_warnings: 'warning',
      infeasible: 'critical',
    })[labelKey] || 'none';
    // The flags beside it, deduplicated and ordered by
    // registrar-action severity (most-actionable first), with unknown
    // flags appended alphabetically so a future backend addition is
    // visible (with the raw key) rather than swallowed.
    //
    // Severity order (peer-review confirmed): room action requires
    // physical-world fix > overflow is a registrar-visible scheduling
    // failure > manual override is a deliberate registrar bypass >
    // workload warnings need review before policy-approved thin conflicts >
    // multi-sitting required is a logistics fact > legacy_incomplete_qa
    // is a metadata caveat last.
    const FLAG_DISPLAY_ORDER = [
      'room_action_required',
      'overflow',
      'manual_override',
      'section_mapping_incomplete',
      'daily_limit_exceeded',
      'heavy_credit_day',
      'approved_thin_conflicts',
      'multi_sitting_required',
      'legacy_incomplete_qa',
    ];
    const flagsEl = $('kStatusFlags');
    flagsEl.replaceChildren();
    const uniqueFlags = [...new Set(statusFlags)];
    uniqueFlags.sort((a, b) => {
      const ai = FLAG_DISPLAY_ORDER.indexOf(a.replace(/-/g, '_'));
      const bi = FLAG_DISPLAY_ORDER.indexOf(b.replace(/-/g, '_'));
      // Known flags ordered by severity; unknowns appended alphabetically.
      if (ai === -1 && bi === -1) return a.localeCompare(b);
      if (ai === -1) return 1;
      if (bi === -1) return -1;
      return ai - bi;
    });
    uniqueFlags.forEach((flag, index) => {
      const flagKey = flag.replace(/-/g, '_');
      // Same defensive fallback as primary_status: unknown flag renders
      // the raw key, never disappears.
      const flagLabel = copyMap.getAttribute(`data-flag-${flagKey}`) || flag;
      const item = document.createElement('span');
      item.className = 'et-status-flag';
      item.textContent = flagLabel;
      flagsEl.append(...(index ? [IS_AR ? '، ' : ', '] : []), item);
    });
    flagsEl.hidden = !uniqueFlags.length;
  } else {
    banner.classList.add('d-none');
  }

  // This tile counts teaching sections split across room groups.
  // Hide it when no sections require more than one room group.
  const msCount = data.qa?.multi_sitting_sections ?? 0;
  if (msCount > 0) {
    $('kMultiSittingRow').classList.remove('d-none');
    $('kMultiSittingCount').textContent = msCount;
    $('kMultiSittingCount').className = 'v warn';
  } else {
    $('kMultiSittingRow').classList.add('d-none');
  }

  // Build slot lookup so the thin-clash drill can show day/period for
  // each slot_index instead of a bare integer.
  _slotsByIndex = {};
  for (const s of (data.slots || [])) {
    _slotsByIndex[s.index] = s;
  }

  // Freeze identity resolution with this checked report, never with a later draft.
  _drillCourseMetadata = new Map();
  for (const entry of data.schedule || []) {
    _drillCourseMetadata.set(entry.course_code, { ...entry });
    _drillCourseMetadata.set(entry.course_identity || entry.course_code, { ...entry });
  }
  // The exams this report says its locked cells keep.
  _drillLockedCodes = new Set((data.qa?.exam_locks?.cells || []).flatMap(cell => (cell?.courses || [])
    .map(course => (typeof course === 'string' ? course : course?.course_code)).filter(Boolean)));
  // Store drilldown data + close any open panel
  // The server says which clashes are inside a link (linked_same_slot).
  const linkedClashes = new Set((data.qa?.manual_override_details ?? [])
    .filter(row => row?.kind === 'linked_same_slot').map(row => `${row.student_id}|${row.slot_index}`));
  _drillData = {
    conflicts:       [
      ...(data.qa?.same_slot_conflicts ?? []).map(r => ({ ...r, kind: linkedClashes.has(`${r.student_id}|${r.slot_index}`) ? 'linked-same-slot' : 'same-slot' })),
      ...(data.qa?.bucket_day_violations ?? []).map(r => ({ ...r, kind: 'bucket-day' })),
    ],
    overload:        data.qa?.overload_details ?? [],
    heavy:           data.qa?.heavy_day_details ?? [],
    'same-day-pairs': Array.isArray(data.qa?.same_day_exam_pairs) ? data.qa.same_day_exam_pairs : null,
    'thin-courses':  data.qa?.thin_courses ?? [],
    'thin-clash':    data.qa?.thin_clash_risk ?? [],
    'multi-sitting': data.qa?.multi_sitting_details ?? [],
    'section-mapping': data.qa?.section_mapping?.details ?? [],
    'room-unassigned': data.qa?.rooms?.unassigned_room_sections ?? [],
    'room-double': data.qa?.rooms?.room_double_bookings ?? [],
    // What the report found inside locked cells; null before any report.
    'exam-locks': Array.isArray(data.qa?.exam_locks?.issues) ? lockIssueRows(data.qa.exam_locks.issues) : null,
  };
  closeDrill();
  hideLegacyQaWarnings();

  // Schedule grid
  const schedule = data.schedule ?? [];
  const slots    = data.slots ?? [];
  renderScheduleGrid(schedule, slots);

  // Conflict matrix
  renderConflictMatrix(data.conflicts ?? [], data.courses ?? []);
  if (evaluation && examView() === 'matrix') {
    $('etMatrixViewport').scrollLeft = matrixScroll.left;
    $('etMatrixViewport').scrollTop = matrixScroll.top;
  }
  if (evaluation && matrixFocusKey) {
    const matrixTarget = [...$('matrixGrid').querySelectorAll('[data-matrix-key]')]
      .find(element => element.dataset.matrixKey === matrixFocusKey);
    (matrixTarget || $('etMatrixViewport')).focus({ preventScroll: true });
  }
  _observedEditorSignature = editorSignature();
  _evaluatedEditorSignature = _observedEditorSignature;
  if (!evaluation) {
    _savedEditorSignature = _observedEditorSignature;
    _evaluatedReportDirty = false;
    _evaluatedInputsChanged = false;
    _reviewedInputFingerprint = data.input_fingerprint || null;
    _scheduleHasDraftMoves = false;
    for (const id of ['examSummaryDetails', 'examChangesDetails']) $(id).open = false;
    showExamView('board');
  }
  _renderingResults = false;
  updateLoadedRunActions();
  if (evaluation && openDrillType) openDrill(openDrillType);
  restoreExamWorkspaceAnchor(workspaceAnchor);
}

// "Show it on the board": a target, which the shared icons do not have.
const findIcon = safeHtml`<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true" focusable="false"><circle cx="12" cy="12" r="7"/><circle cx="12" cy="12" r="2"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3"/></svg>`;
function onlineMarkMarkup(course) {
  const label = IS_AR ? 'مقرر عن بُعد' : 'Online course';
  return course?.is_online ? safeHtml`<span class="et-sign et-course-online" role="img" aria-label="${label}" title="${label}">${uiIcon('globe', 12)}</span>` : '';
}

// A card of the board: the exam's code, small marks of what it is and what holds
// it, and at its end its students - or what the colours show instead, in
// .et-review-badges (exam-review.js). Its button covers the card: the keyboard's
// way to the side panel. The day agenda, with room for it, also shows the name.
// `notes` are states its name carries, as "locked" in a locked cell.
function boardCardMarkup(code, course, { classes = '', draggable = false, locked = false, open = false, named = false, marks = [], notes = [] }) {
  const name = courseDisplayName(course?.course_name);
  const note = notes.filter(Boolean).join(IS_AR ? '، ' : ', ');
  const label = `${code} — ${name || code}`;
  const said = `${label}${note ? ` (${note})` : ''}`;
  const count = course?.enrolled_count;
  return safeHtml`<span class="et-course ${classes}" role="group" tabindex="-1" aria-label="${said}" title="${said}" data-course="${code}" data-exam-note="${note}" data-locked="${locked ? 'true' : 'false'}" draggable="${draggable ? 'true' : 'false'}"><button type="button" class="et-open" data-exam-details="${code}" aria-controls="examInspector" aria-expanded="${open ? 'true' : 'false'}" aria-label="${INSPECTOR_TEXT.details}: ${label}"></button><strong class="et-course-code">${code}</strong>${marks}${onlineMarkMarkup(course)}${named && name ? safeHtml`<span class="et-course-name">${name}</span>` : ''}<span class="et-review-badges"></span>${Number.isSafeInteger(count) && count >= 0 ? safeHtml`<span class="et-count" aria-hidden="true">${shownCount(count)}</span>` : ''}</span>`;
}

// An exam in the details: its code and name, with what can be done about it.
function examCourseCardMarkup(course, { identity = '', actions = '' }) {
  const code = String(course?.course_code || '');
  const name = courseDisplayName(course?.course_name);
  const label = `${code} — ${name || code}`;
  return safeHtml`<span class="et-drill-course" role="group" aria-label="${label}" title="${label}" data-course-identity="${identity}"><strong class="et-course-code">${code}</strong>${onlineMarkMarkup(course)}${name ? safeHtml`<span class="et-course-name">${name}</span>` : ''}<span class="et-review-badges"></span>${actions}</span>`;
}

/* ── Week grids ── */
// A run of more than five days whose labels are all the setup form's week
// days (W1-Sun ... W3-Thu) is drawn one table per week, days across and
// periods down (docs/EXAM-TIMETABLE-UI.md, section 7). A run of five days or
// fewer, or a saved one with other labels, keeps the day-rows table. Returns
// [{ number, days: Map(weekday -> label) }] in week order, or null.
const WEEK_DAY_LABEL = /^W([1-9][0-9]*)-(Sun|Mon|Tue|Wed|Thu)$/;
function examBoardWeeks(dayOrder) {
  if (dayOrder.length <= WORK_DAYS.length) return null;
  const weeks = new Map();
  for (const day of dayOrder) {
    const match = WEEK_DAY_LABEL.exec(String(day));
    if (!match) return null;
    const number = Number(match[1]);
    if (!weeks.has(number)) weeks.set(number, new Map());
    weeks.get(number).set(match[2], day);
  }
  return [...weeks].sort((a, b) => a[0] - b[0]).map(([number, days]) => ({ number, days }));
}

const WEEK_DAY_NAMES = IS_AR
  ? { Sun: 'الأحد', Mon: 'الاثنين', Tue: 'الثلاثاء', Wed: 'الأربعاء', Thu: 'الخميس' }
  : { Sun: 'Sun', Mon: 'Mon', Tue: 'Tue', Wed: 'Wed', Thu: 'Thu' };
const AR_DAY_EXAMS = { one: 'اختبار واحد', two: 'اختباران', few: '{n} اختبارات', many: '{n} اختباراً', other: '{n} اختبار' };
const AR_DAY_SEATS = { one: 'مقعد واحد', two: 'مقعدان', few: '{n} مقاعد', many: '{n} مقعداً', other: '{n} مقعد' };
// What a moved card's name adds: "CS113 — Programming II (moved since the last save)".
const MOVED_SINCE_SAVE_NOTE = IS_AR ? 'نُقل منذ آخر حفظ' : 'moved since the last save';

// A day's invigilators at the latest check, from the rooms' own count; none for a
// run without rooms or a day it has no count of.
function dayInvigilators(day) {
  const data = _currentResultData;
  const total = data && examRoomsAssigned(data) ? data.qa?.rooms?.invigilators_per_day?.[day]?.total : null;
  if (!Number.isSafeInteger(total) || total < 0) return null;
  const shown = shownCount(total);
  const words = IS_AR ? arabicCount(total, AR_INVIGILATORS, shown) : `${shown} invigilator${total === 1 ? '' : 's'}`;
  return { shown, words, said: IS_AR ? `${words} في آخر فحص` : `${words} at the latest check` };
}

// The person and the number; on a phone, where nothing can be pointed at, its word too.
function dayInvigilatorsMarkup(staff, { inWords = false } = {}) {
  if (!staff) return '';
  return safeHtml`<span class="et-day-invigilators" title="${staff.said}">${uiIcon('user', 12)}<span aria-hidden="true">${inWords ? staff.words : staff.shown}</span><span class="visually-hidden">${staff.said}</span></span>`;
}

// "6 exams, 1,002 seats", then the day's invigilators. A seat is one for each
// student in each exam that day, so the seats the day's rooms must hold; they are
// said only when every exam's enrolment is known. All of it in words is in its title.
function weekDayFactsMarkup(entries, day, { inWords = false } = {}) {
  if (!entries.length) return safeHtml`<span class="et-week-day-line"><span class="et-week-day-facts">${IS_AR ? 'لا اختبارات' : 'No exams'}</span></span>`;
  const exams = IS_AR ? arabicCount(entries.length, AR_DAY_EXAMS) : `${entries.length} exam${entries.length === 1 ? '' : 's'}`;
  const staff = dayInvigilators(day);
  const line = (facts, whole) => safeHtml`<span class="et-week-day-line" title="${[whole, staff?.said].filter(Boolean).join('. ')}"><span class="et-week-day-facts">${facts}</span>${dayInvigilatorsMarkup(staff, { inWords })}</span>`;
  const counts = entries.map(entry => entry?.enrolled_count);
  if (!counts.every(count => Number.isSafeInteger(count) && count >= 0)) return line(exams, exams);
  const total = counts.reduce((sum, count) => sum + count, 0);
  const shown = shownCount(total);
  const seats = IS_AR ? arabicCount(total, AR_DAY_SEATS, shown) : `${shown} seat${total === 1 ? '' : 's'}`;
  // The unit is a part of its own: a narrow column head leaves it out of sight.
  const [count, unit] = seats.startsWith(shown) ? [shown, seats.slice(shown.length)] : [seats, ''];
  return line(safeHtml`${exams}<span class="et-week-day-seats">${IS_AR ? '، ' : ', '}${count}<span class="et-week-day-unit">${unit}</span></span>`,
    IS_AR ? `${exams}، ${seats}: مقعد لكل طالب في كل اختبار` : `${exams}, ${seats}: one for each student in each exam`);
}

// A day's column head: its name, what it holds and its lock. Its place in the
// timetable ("Day 4") is said, not shown.
function weekDayHeadMarkup(name, { day = null, number = null, entries = null, lock = '' } = {}) {
  const facts = entries ? weekDayFactsMarkup(entries, day) : safeHtml`<span class="visually-hidden">${IS_AR ? 'ليس يوم اختبار' : 'Not an exam day'}</span>`;
  const place = number ? safeHtml`<span class="et-week-day-number visually-hidden"> ${IS_AR ? `اليوم ${number}` : `Day ${number}`} </span>` : '';
  return safeHtml`<span class="et-week-day-head"><span class="et-grid-day-label">${WEEK_DAY_NAMES[name] || name}</span>${place}${facts}${lock}</span>`;
}

// A period's row head in the week grids: its start over its end. The text
// stays the period's own ("08:00-10:00"); the dash is read, not shown.
function boardPeriodLabel(period) {
  const match = /^(\d{1,2}:\d{2})\s*-\s*(\d{1,2}:\d{2})$/.exec(String(period));
  const text = match
    ? safeHtml`<span class="et-period-start">${match[1]}</span><span class="et-period-dash">-</span><span class="et-period-end">${match[2]}</span>`
    : period;
  return safeHtml`<span class="et-grid-period-label"><bdi dir="ltr">${text}</bdi></span>`;
}

/* ── The period overview ── */
// Every period of the run at a glance, among all its figures: one bar a period,
// darker for more seats (a seat for each student in each exam, as the day
// heads count them), the days in their weeks as the board draws them.
// Selecting a day takes the board to it.
const AR_RUN_DAYS = { one: 'يوم واحد', two: 'يومان', few: '{n} أيام', many: '{n} يوماً', other: '{n} يوم' };
const AR_RUN_PERIODS = { one: 'فترة واحدة', two: 'فترتان', few: '{n} فترات', many: '{n} فترةً', other: '{n} فترة' };
const OVERVIEW_DAY_NAMES = IS_AR
  ? { Sun: 'أحد', Mon: 'اثنين', Tue: 'ثلاثاء', Wed: 'أربعاء', Thu: 'خميس' }
  : { Sun: 'Sun', Mon: 'Mon', Tue: 'Tue', Wed: 'Wed', Thu: 'Thu' };
// The seats each shade starts at, 1 to 6; the key under the overview says so.
// 0 is a period without exams; "unknown", one whose seats are not all known.
const PERIOD_HEAT_STEPS = [1, 150, 300, 450, 600, 800];
const periodHeat = ({ exams, seats }) => (!exams ? 0 : seats == null ? 'unknown'
  : Math.max(1, PERIOD_HEAT_STEPS.filter(step => seats >= step).length));
const OVERVIEW_TEXT = IS_AR ? {
  size: (days, periods) => `${arabicCount(days, AR_RUN_DAYS, shownCount(days))}، ${arabicCount(periods, AR_RUN_PERIODS, shownCount(periods))}`,
  week: number => `الأسبوع ${number}`,
  exams: n => arabicCount(n, AR_DAY_EXAMS, shownCount(n)),
  seats: n => arabicCount(n, AR_DAY_SEATS, shownCount(n)),
  noExams: 'لا اختبارات',
  seatsUnknown: 'المقاعد غير معروفة',
  busiest: 'الأكثر ازدحاماً',
  quietest: 'الأقل ازدحاماً',
  and: '، ',
  then: '؛ ',
} : {
  size: (days, periods) => `${shownCount(days)} day${days === 1 ? '' : 's'}, ${shownCount(periods)} period${periods === 1 ? '' : 's'}`,
  week: number => `Week ${number}`,
  exams: n => `${shownCount(n)} exam${n === 1 ? '' : 's'}`,
  seats: n => `${shownCount(n)} seat${n === 1 ? '' : 's'}`,
  noExams: 'no exams',
  seatsUnknown: 'seats not known',
  busiest: 'Busiest',
  quietest: 'Quietest',
  and: ', ',
  then: '; ',
};

// A day's name in the overview: its weekday, short, over its number in the
// run ("Sun" over "1"); a saved run's own label stands alone.
function overviewDayPlace(day, number) {
  const weekday = WEEK_DAY_LABEL.exec(String(day))?.[2] ?? (WORK_DAYS.includes(day) ? day : null);
  return weekday ? { name: OVERVIEW_DAY_NAMES[weekday], number: String(number) } : { name: String(day), number: '' };
}

// A period's exams, and its seats: null when an exam's enrolment is unknown.
function periodLoad(grid, coursesByCode, day, period) {
  const counts = (grid[day]?.[period] || []).map(code => coursesByCode.get(code)?.enrolled_count);
  const known = counts.every(count => Number.isSafeInteger(count) && count >= 0);
  return { exams: counts.length, seats: known ? counts.reduce((sum, count) => sum + count, 0) : null };
}
// "2 exams, 621 seats", or "no exams": what a period's bar or a day's tab says.
const periodLoadText = ({ exams, seats }) => (!exams ? OVERVIEW_TEXT.noExams
  : `${OVERVIEW_TEXT.exams(exams)}${OVERVIEW_TEXT.and}${seats == null ? OVERVIEW_TEXT.seatsUnknown : OVERVIEW_TEXT.seats(seats)}`);

function renderPeriodOverview({ dayOrder = [], periodOrder = [], grid = {}, coursesByCode = new Map(), weeks = null } = {}) {
  const section = $('examPeriodOverview');
  if (!section) return;
  section.hidden = !dayOrder.length || !periodOrder.length;
  if (section.hidden) return;
  const periodOf = (day, period) => periodLoad(grid, coursesByCode, day, period);
  const numbers = new Map(dayOrder.map((day, index) => [day, index + 1]));
  const places = new Map(dayOrder.map(day => [day, overviewDayPlace(day, numbers.get(day))]));
  const placeText = day => `${places.get(day).name} ${places.get(day).number}`.trim();
  const periodText = periodLoadText;
  let busiest = null;
  let quietest = null;
  const dayButton = day => {
    const periods = periodOrder.map(period => ({ period, ...periodOf(day, period) }));
    for (const entry of periods) {
      if (!entry.seats) continue;
      if (!busiest || entry.seats > busiest.seats) busiest = { day, ...entry };
      if (!quietest || entry.seats < quietest.seats) quietest = { day, ...entry };
    }
    // The name starts with what the button shows, then reads what its bars show.
    const label = `${placeText(day)}: ${periods.map(entry => `${entry.period}: ${periodText(entry)}`).join(OVERVIEW_TEXT.then)}`;
    const { name, number } = places.get(day);
    const bars = periods.map(entry => safeHtml`<i class="et-heat" data-heat="${periodHeat(entry)}" title="${placeSaid(day, entry.period)}: ${periodText(entry)}"></i>`);
    return safeHtml`<button type="button" class="et-overview-day" data-overview-day="${day}" aria-label="${label}"><span class="et-overview-day-name"><bdi>${name}</bdi></span><span class="et-overview-bars">${bars}</span><span class="et-overview-day-number">${number}</span></button>`;
  };
  const groups = weeks
    ? weeks.map(({ number, days }) => safeHtml`<div class="et-overview-week" role="group" aria-labelledby="examOverviewWeek${number}"><p id="examOverviewWeek${number}" class="et-overview-week-label">${OVERVIEW_TEXT.week(number)}</p><div class="et-overview-days">${WORK_DAYS.map(name => (days.has(name)
      ? dayButton(days.get(name))
      : safeHtml`<span class="et-overview-day et-no-day" aria-hidden="true"><span class="et-overview-day-name">${OVERVIEW_DAY_NAMES[name]}</span></span>`))}</div></div>`)
    : safeHtml`<div class="et-overview-week et-overview-run"><div class="et-overview-days">${dayOrder.map(dayButton)}</div></div>`;
  $('examPeriodOverviewDays').innerHTML = String(safeHtml`${groups}`);
  $('examPeriodOverviewSize').textContent = OVERVIEW_TEXT.size(dayOrder.length, dayOrder.length * periodOrder.length);
  const extreme = (element, title, entry) => {
    element.hidden = !entry;
    element.innerHTML = entry ? String(safeHtml`${title}: <b>${placeSaid(entry.day, entry.period)}</b>${OVERVIEW_TEXT.and}${OVERVIEW_TEXT.seats(entry.seats)}`) : '';
  };
  extreme($('examPeriodBusiest'), OVERVIEW_TEXT.busiest, busiest);
  // One period with exams is the busiest and the quietest: it is named once.
  extreme($('examPeriodQuietest'), OVERVIEW_TEXT.quietest, quietest && (quietest.day !== busiest.day || quietest.period !== busiest.period) ? quietest : null);
}

// Takes the board to a day: focus moves to its head, which shows for a moment
// where the board now is.
let _boardDayTargetTimer = null;
// Brings a day's head to the top of the board's view, below the agenda's strip of
// days (the agenda shows the day first). Returns the head.
function scrollBoardDayIntoView(day) {
  const grid = $('schedGrid');
  selectAgendaDay(day);
  const head = [...grid.querySelectorAll('[data-board-day]')].find(element => element.dataset.boardDay === day);
  if (!head) return null;
  head.scrollIntoView({ block: 'start', inline: 'nearest', behavior: 'auto' });
  const { scroller, top } = examWorkspaceViewport(grid);
  const box = head.getBoundingClientRect();
  if (box.top < top + 8) scroller.scrollTop += box.top - top - 8;
  return head;
}
function revealBoardDay(day) {
  const grid = $('schedGrid');
  const head = scrollBoardDayIntoView(day);
  if (!head) return;
  head.setAttribute('tabindex', '-1');
  head.focus({ preventScroll: true });
  grid.querySelectorAll('.et-day-target').forEach(element => element.classList.remove('et-day-target'));
  head.classList.add('et-day-target');
  clearTimeout(_boardDayTargetTimer);
  _boardDayTargetTimer = setTimeout(() => head.classList.remove('et-day-target'), 1600);
}

document.addEventListener('click', event => {
  const button = event.target.closest?.('[data-overview-day]');
  if (!button) return;
  showExamView('board');
  revealBoardDay(button.dataset.overviewDay);
});

/* ── The phone's day agenda ──
   At 600 px and narrower the board is one exam day at a time: a strip of the
   days (tabs, each with its weekday, its number in the run and a bar a period
   shaded by its seats), then the chosen day's periods, each with its exams.
   One layout is in the page at a time: crossing 600 px draws the other. */
const AGENDA_QUERY = window.matchMedia?.('(max-width: 600px)') ?? null;
const examAgendaMode = () => Boolean(AGENDA_QUERY?.matches);
// The layout the board holds now: what a click or a key acts on.
const examAgendaShown = () => Boolean($('schedGrid')?.classList.contains('et-agenda'));
const AGENDA_DAY_NAMES = IS_AR ? WEEK_DAY_NAMES
  : { Sun: 'Sunday', Mon: 'Monday', Tue: 'Tuesday', Wed: 'Wednesday', Thu: 'Thursday' };
const AGENDA_TEXT = IS_AR ? {
  days: 'أيام الاختبارات',
  day: (name, number) => `${name}، اليوم ${number}`,
  week: (number, total) => `الأسبوع ${number} من ${total}`,
  noExams: 'لا اختبارات',
  hit: '، فيه نتيجة للبحث',
} : {
  days: 'Exam days',
  day: (name, number) => `${name}, day ${number}`,
  week: (number, total) => `Week ${number} of ${total}`,
  noExams: 'No exams',
  hit: ', has a search match',
};

// The strip of days, then every day's periods, all but the chosen day hidden.
// A period's cards are the board's own (cellChips).
function examAgendaMarkup({ dayOrder, periodOrder, grid, coursesByCode, weeks, locks, cellChips, chosen }) {
  const weekOf = new Map((weeks || []).flatMap(({ number, days }) => [...days.values()].map(day => [day, number])));
  const tabs = [];
  const panels = [];
  dayOrder.forEach((day, index) => {
    const number = index + 1;
    const weekday = WEEK_DAY_LABEL.exec(String(day))?.[2] ?? (WORK_DAYS.includes(day) ? day : null);
    const title = weekday ? AGENDA_TEXT.day(AGENDA_DAY_NAMES[weekday], number) : safeHtml`<bdi dir="ltr">${day}</bdi>`;
    const loads = periodOrder.map(period => periodLoad(grid, coursesByCode, day, period));
    const total = {
      exams: loads.reduce((sum, load) => sum + load.exams, 0),
      seats: loads.some(load => load.seats == null) ? null : loads.reduce((sum, load) => sum + load.seats, 0),
    };
    const selected = day === chosen;
    const week = weekOf.get(day);
    // A new week starts a little apart in the strip.
    const weekStart = index > 0 && week !== undefined && week !== weekOf.get(dayOrder[index - 1]);
    const bars = loads.map(load => safeHtml`<i class="et-heat" data-heat="${periodHeat(load)}"></i>`);
    // The tab reads what it shows ("Sun 1"), then the day's exams and seats.
    const face = weekday
      ? safeHtml`<span class="et-agenda-tab-name">${OVERVIEW_DAY_NAMES[weekday]}</span> <span class="et-agenda-tab-number">${number}</span>`
      : safeHtml`<span class="et-agenda-tab-number"><bdi dir="ltr">${day}</bdi></span>`;
    tabs.push(safeHtml`<button type="button" role="tab" id="etAgendaTab${index}" class="et-agenda-tab${weekStart ? ' et-agenda-week-start' : ''}" data-agenda-day="${day}" aria-selected="${selected ? 'true' : 'false'}" aria-controls="etAgendaDay${index}" tabindex="${selected ? '0' : '-1'}">${face}<span class="visually-hidden">: ${periodLoadText(total)}</span><span class="et-agenda-hit" data-agenda-hit hidden><span class="visually-hidden">${AGENDA_TEXT.hit}</span></span><span class="et-agenda-tab-bars" aria-hidden="true">${bars}</span></button>`);
    const dayLocked = locks.days.has(day);
    const entries = periodOrder.flatMap(period => grid[day]?.[period] || []).map(code => coursesByCode.get(code));
    const weekLine = week === undefined ? '' : safeHtml`<span class="et-agenda-week">${AGENDA_TEXT.week(week, weeks.length)}</span>`;
    const periods = periodOrder.map((period, periodIndex) => {
      const codes = grid[day]?.[period] || [];
      const locked = isCellLocked(day, period, locks);
      const { exams, seats } = loads[periodIndex];
      const facts = !exams ? AGENDA_TEXT.noExams
        : seats == null ? OVERVIEW_TEXT.exams(exams) : `${OVERVIEW_TEXT.exams(exams)}${OVERVIEW_TEXT.and}${OVERVIEW_TEXT.seats(seats)}`;
      return safeHtml`<section class="et-agenda-period${locked ? ' et-locked' : ''}${codes.length ? '' : ' et-empty'}" data-day="${day}" data-period="${period}" data-board-row="${day}|${period}" data-locked="${locked ? 'true' : 'false'}"><div class="et-agenda-period-head"><h4 class="et-agenda-period-title">${boardPeriodLabel(period)}</h4><span class="et-agenda-period-facts">${facts}</span>${cellLockMarkup(day, period, locked, dayLocked)}</div>${codes.length ? safeHtml`<div class="et-slot-courses">${cellChips(codes)}</div>` : ''}</section>`;
    });
    panels.push(safeHtml`<section role="tabpanel" id="etAgendaDay${index}" class="et-agenda-day" data-agenda-panel="${day}" aria-labelledby="etAgendaTab${index}"${selected ? '' : ' hidden'}><div class="et-agenda-head${dayLocked ? ' et-locked' : ''}"><div class="et-agenda-title-row"><h3 class="et-agenda-title" data-board-day="${day}" tabindex="-1">${title}</h3>${weekLine}${dayLockMarkup(day, dayLocked)}</div>${weekDayFactsMarkup(entries, day, { inWords: true })}</div>${periods}</section>`);
  });
  return safeHtml`<div class="et-agenda-days" role="tablist" aria-label="${AGENDA_TEXT.days}">${tabs}</div>${panels}`;
}

// Brings a day's tab into the strip's view, sideways only: the page stays put.
function scrollAgendaTabIntoView(tab) {
  const strip = tab?.parentElement;
  const frame = strip?.getBoundingClientRect();
  if (!frame?.width) return;
  const box = tab.getBoundingClientRect();
  if (box.left < frame.left + 16) strip.scrollLeft += box.left - frame.left - 16;
  else if (box.right > frame.right - 16) strip.scrollLeft += box.right - frame.right + 16;
}

// Shows a day of the agenda: its tab selected and in view, its periods shown.
// Returns whether the agenda holds the day.
function selectAgendaDay(day, { focus = false } = {}) {
  const grid = $('schedGrid');
  if (!grid?.classList.contains('et-agenda')) return false;
  const tabs = [...grid.querySelectorAll('[data-agenda-day]')];
  const tab = tabs.find(item => item.dataset.agendaDay === day);
  if (!tab) return false;
  _agendaDay = day;
  _agendaRunId = _currentRunId;
  for (const item of tabs) {
    item.setAttribute('aria-selected', String(item === tab));
    item.tabIndex = item === tab ? 0 : -1;
  }
  for (const panel of grid.querySelectorAll('[data-agenda-panel]')) panel.hidden = panel.dataset.agendaPanel !== day;
  scrollAgendaTabIntoView(tab);
  if (focus) tab.focus({ preventScroll: true });
  return true;
}

// Find, the side panel, the Move dialog and the conflict matrix reveal a card
// on any day: its day is shown first, before the card takes the keyboard, as a
// browser gives no focus to what is in a hidden day.
function selectAgendaDayOf(chip) {
  const panel = chip?.closest?.('[data-agenda-panel]');
  if (panel?.hidden) selectAgendaDay(panel.dataset.agendaPanel);
}

// A day chosen far down the page: its head comes up under the strip.
function scrollAgendaDayIntoView(day) {
  const grid = $('schedGrid');
  const panel = [...grid.querySelectorAll('[data-agenda-panel]')].find(item => item.dataset.agendaPanel === day);
  if (!panel) return;
  const { scroller, top } = examWorkspaceViewport(grid);
  const box = panel.getBoundingClientRect();
  if (box.top < top) scroller.scrollTop += box.top - top;
}

// The board's cells, or the agenda's periods, in the window: kept by an
// observer, since a change of width is reported after the window has changed
// and the page has flowed again. A turn of the phone reads from it the day
// that was in view.
const _boardCellsInView = new Set();
const _boardCellObserver = typeof IntersectionObserver === 'function'
  ? new IntersectionObserver(entries => {
    for (const entry of entries) {
      if (entry.isIntersecting && entry.target.isConnected) _boardCellsInView.add(entry.target);
      else _boardCellsInView.delete(entry.target);
    }
  })
  : null;
function observeBoardCells() {
  if (!_boardCellObserver) return;
  _boardCellObserver.disconnect();
  _boardCellsInView.clear();
  $('schedGrid').querySelectorAll('[data-day][data-period]').forEach(cell => _boardCellObserver.observe(cell));
}
// The day the window showed: `prefer` while it was in view, else the first;
// null when none was.
function boardDayInView(prefer = null) {
  const days = [...$('schedGrid').querySelectorAll('[data-day][data-period]')].filter(cell => _boardCellsInView.has(cell)).map(cell => cell.dataset.day);
  return days.includes(prefer) ? prefer : days[0] ?? null;
}

// A search marks the days that hold a match.
function markAgendaHits() {
  const grid = $('schedGrid');
  for (const tab of grid.querySelectorAll('[data-agenda-day]')) {
    const hit = tab.querySelector('[data-agenda-hit]');
    if (hit) hit.hidden = !$(tab.getAttribute('aria-controls'))?.querySelector('.et-highlight');
  }
}

/* ── Render schedule as day×period grid ── */
// Builds the board: the week grids above, or a table of rows = days,
// columns = periods; cells hold course chips. Dragging moves an unpinned
// exam; pinning is a separate explicit action. Courses that couldn't be
// placed appear in the OVERFLOW row at the bottom, or the Not placed strip.
function renderScheduleGrid(schedule, slots) {
  const selected = new Set(getCheckedValues('courseList'));
  if (_coursesLoaded) schedule = schedule.filter(entry => selected.has(entry.course_code));
  const container = $('schedGrid');
  const agenda = examAgendaMode();
  const active = document.activeElement;
  const focusedCourse = active?.closest?.('.et-course')?.dataset.course;
  const focusedOpener = Boolean(active?.matches?.('[data-exam-details]'));
  // A lock button is found again by its day and period after the re-render.
  const focusedLock = active?.matches?.('[data-lock-day]') ? [active.dataset.lockDay, active.dataset.lockPeriod || ''] : null;
  // A period's lock sits in every week of the week grids: its week tells them apart.
  const focusedColumn = active?.matches?.('[data-lock-column]') ? [active.dataset.lockColumn, active.dataset.lockWeek || ''] : null;
  const scrollLeft = container.scrollLeft;
  // The agenda's strip keeps its place across a redraw.
  const agendaStripLeft = container.querySelector('.et-agenda-days')?.scrollLeft ?? 0;
  const coursesByCode = new Map(schedule.map(entry => [entry.course_code, entry]));
  const linkByCode = linkedCodeIndex();
  const locks = lockSets();
  // An exam the draft has placed elsewhere than the saved run carries a dot.
  const movedCodes = new Set(movedSinceSave().map(entry => entry.course_code));
  const courseChip = code => {
    const course = coursesByCode.get(code);
    const pinned = Boolean(groupPin(code));
    const moved = movedCodes.has(code);
    // In a locked cell nothing moves or pins in or out: the card says so.
    const locked = Boolean(course && course.day !== 'OVERFLOW' && isCellLocked(course.day, course.period, locks));
    const partners = (linkByCode.get(code) || []).filter(other => other !== code);
    const inspected = code === _inspectorCode && inspectorIsOpen();
    return boardCardMarkup(code, course, {
      classes: [pinned && 'et-pinned', locked && 'et-in-locked', moved && 'et-moved', inspected && 'et-inspected'].filter(Boolean).join(' '),
      draggable: !agenda && !pinned && !locked,
      locked,
      open: inspected,
      named: agenda,
      marks: [pinned && safeHtml`<span class="et-sign et-pin-mark" aria-hidden="true">${uiIcon('pin', 12)}</span>`, linkLabelMarkup(partners)],
      notes: [pinned && INSPECTOR_TEXT.pinned.toLocaleLowerCase(), locked && LOCK_TEXT.locked.toLocaleLowerCase(), moved && MOVED_SINCE_SAVE_NOTE],
    });
  };
  // Members sharing a cell are drawn together, in one labelled group.
  const cellChips = codes => {
    const drawn = new Set();
    return codes.map(code => {
      if (drawn.has(code)) return '';
      const link = linkByCode.get(code);
      const together = link ? codes.filter(other => link.includes(other)) : [code];
      together.forEach(other => drawn.add(other));
      if (together.length < 2) return courseChip(code);
      return safeHtml`<div class="et-link-group" role="group" aria-label="${linkGroupLabel(together)}" data-link-group="${together.join('+')}">${together.map(courseChip)}</div>`;
    });
  };
  if (!schedule.length) {
    container.classList.remove('et-agenda');
    container.style.setProperty('--exam-period-count', '1');
    container.classList.remove('et-board-weeks');
    container.innerHTML = String(safeHtml`<div class="empty-state"><p class="empty-title">${IS_AR ? 'لا اختبارات في هذا الجدول' : 'No exams in this timetable'}</p></div>`);
    renderPeriodOverview();
    return;
  }

  // Extract ordered unique days and periods from the slots array (preserves creation order)
  const dayOrder = [];
  const periodOrder = [];
  const daySet = new Set();
  const periodSet = new Set();
  for (const s of slots) {
    if (!daySet.has(s.day))    { daySet.add(s.day);       dayOrder.push(s.day); }
    if (!periodSet.has(s.period)) { periodSet.add(s.period); periodOrder.push(s.period); }
  }

  // Build lookup: grid[day][period] = [course_code, ...]
  const grid = {};
  const overflowCourses = [];
  for (const e of schedule) {
    if (e.day === 'OVERFLOW') {
      overflowCourses.push(e.course_code);
      continue;
    }
    if (!grid[e.day]) grid[e.day] = {};
    if (!grid[e.day][e.period]) grid[e.day][e.period] = [];
    grid[e.day][e.period].push(e.course_code);
  }

  // If there are days in schedule not in slots (shouldn't happen, but defensive)
  for (const e of schedule) {
    if (e.day !== 'OVERFLOW' && !daySet.has(e.day)) {
      daySet.add(e.day);
      dayOrder.push(e.day);
    }
    if (e.day !== 'OVERFLOW' && !periodSet.has(e.period)) {
      periodSet.add(e.period);
      periodOrder.push(e.period);
    }
  }

  // One cell of either layout: the drop target of its day and period.
  const cellMarkup = (day, period, dayLocked) => {
    const courses = grid[day]?.[period] || [];
    const locked = isCellLocked(day, period, locks);
    return safeHtml`<td role="cell" class="${courses.length ? '' : 'et-empty'}${locked ? ' et-locked' : ''}" data-day="${day}" data-period="${period}" data-locked="${locked ? 'true' : 'false'}">${cellLockMarkup(day, period, locked, dayLocked)}${courses.length
      ? safeHtml`<div class="et-slot-courses">${cellChips(courses)}</div>` : safeHtml`<span class="visually-hidden">${AGENDA_TEXT.noExams}</span>`}</td>`;
  };

  container.style.setProperty('--exam-period-count', String(Math.max(1, periodOrder.length)));
  const weeks = examBoardWeeks(dayOrder);
  container.classList.toggle('et-board-weeks', !agenda && Boolean(weeks));
  container.classList.toggle('et-agenda', agenda);
  // Exams the build could not place: one strip after the board.
  const unplaced = overflowCourses.length ? safeHtml`<section class="et-unplaced" aria-labelledby="etUnplacedTitle" data-board-row="OVERFLOW"><h3 id="etUnplacedTitle" class="et-unplaced-title" title="${T.overflow}">${IS_AR ? 'لم تُوزَّع' : 'Not placed'} <span class="n et-unplaced-count">${overflowCourses.length}</span></h3><div class="et-slot-courses">${cellChips(overflowCourses)}</div></section>` : '';
  let board;
  if (agenda) {
    // The day kept while the run stays (Undo, Check, Discard); another run
    // opens on its first day with exams. A card that had the keyboard keeps
    // it: the agenda opens on its day.
    if (_agendaRunId !== _currentRunId || !dayOrder.includes(_agendaDay)) {
      _agendaDay = dayOrder.find(day => periodOrder.some(period => grid[day]?.[period]?.length)) ?? dayOrder[0];
    }
    const focusedDay = coursesByCode.get(focusedCourse)?.day;
    if (dayOrder.includes(focusedDay)) _agendaDay = focusedDay;
    _agendaRunId = _currentRunId;
    board = examAgendaMarkup({ dayOrder, periodOrder, grid, coursesByCode, weeks, locks, cellChips, chosen: _agendaDay });
  } else if (weeks) {
    // One table per week: days across, periods down. A weekday the timetable
    // does not use (before its first day, after its last) takes no drop. The
    // tables are laid out as grids, so their roles are written out.
    const dayNumbers = new Map(dayOrder.map((day, index) => [day, index + 1]));
    board = weeks.map(({ number, days }) => {
      const weekName = IS_AR ? `الأسبوع ${number}` : `Week ${number}`;
      const caption = IS_AR ? `${weekName}: الأيام في الأعمدة وفترات الاختبار في الصفوف.` : `${weekName}: days are columns and exam periods are rows.`;
      const heads = WORK_DAYS.map(name => {
        const day = days.get(name);
        if (!day) return safeHtml`<th role="columnheader" scope="col" class="et-no-day">${weekDayHeadMarkup(name)}</th>`;
        const dayLocked = locks.days.has(day);
        const entries = periodOrder.flatMap(period => grid[day]?.[period] || []).map(code => coursesByCode.get(code));
        return safeHtml`<th role="columnheader" scope="col" class="${dayLocked ? 'et-locked' : ''}" data-board-day="${day}">${weekDayHeadMarkup(name, { day, number: dayNumbers.get(day), entries, lock: dayLockMarkup(day, dayLocked) })}</th>`;
      });
      const rows = periodOrder.map(period => {
        const columnLocked = isColumnLocked(period, locks);
        return safeHtml`<tr role="row" data-board-row="W${number}|${period}"><th role="rowheader" scope="row" class="${columnLocked ? 'et-locked' : ''}">${boardPeriodLabel(period)}${columnLockMarkup(period, columnLocked, number)}</th>${WORK_DAYS.map(name => (days.has(name)
          ? cellMarkup(days.get(name), period, locks.days.has(days.get(name))) : safeHtml`<td role="cell" class="et-no-day"></td>`))}</tr>`;
      });
      return safeHtml`<table role="table" class="et-grid et-week-grid" data-week="${number}"><caption class="visually-hidden">${caption}</caption><thead role="rowgroup"><tr role="row"><th role="columnheader" scope="col" class="et-week-corner"><span class="et-week-name">${weekName}</span></th>${heads}</tr></thead><tbody role="rowgroup">${rows}</tbody></table>`;
    });
  } else {
    // A few days, or a saved run's own day names: a row a day, periods across.
    const heads = periodOrder.map(period => {
      const columnLocked = isColumnLocked(period, locks);
      return safeHtml`<th role="columnheader" scope="col" class="${columnLocked ? 'et-locked' : ''}"><span class="et-week-day-head"><span class="et-grid-period-label"><bdi dir="ltr">${period}</bdi></span>${columnLockMarkup(period, columnLocked)}</span></th>`;
    });
    const rows = dayOrder.map(day => {
      const dayLocked = locks.days.has(day);
      const staff = periodOrder.some(period => grid[day]?.[period]?.length) ? dayInvigilators(day) : null;
      return safeHtml`<tr role="row" data-board-row="${day}"><th role="rowheader" scope="row" class="${dayLocked ? 'et-locked' : ''}" data-board-day="${day}"><span class="et-grid-day-label"><bdi>${daySaid(day)}</bdi></span>${dayInvigilatorsMarkup(staff)}${dayLockMarkup(day, dayLocked)}</th>${periodOrder.map(period => cellMarkup(day, period, dayLocked))}</tr>`;
    });
    board = safeHtml`<table role="table" class="et-grid et-day-grid"><caption class="visually-hidden">${IS_AR ? 'جدول الاختبارات: الصفوف للأيام والأعمدة لفترات الاختبار.' : 'Exam timetable: rows are days and columns are exam periods.'}</caption><thead role="rowgroup"><tr role="row"><th role="columnheader" scope="col" class="et-week-corner"><span class="visually-hidden">${IS_AR ? 'اليوم' : 'Day'}</span></th>${heads}</tr></thead><tbody role="rowgroup">${rows}</tbody></table>`;
  }
  container.innerHTML = String(safeHtml`${board}${unplaced}`);
  // On the agenda the strip of days stands for the overview.
  renderPeriodOverview(agenda ? {} : { dayOrder, periodOrder, grid, coursesByCode, weeks });
  if (agenda) {
    const strip = container.querySelector('.et-agenda-days');
    if (strip) strip.scrollLeft = agendaStripLeft;
    scrollAgendaTabIntoView(container.querySelector('[data-agenda-day][aria-selected="true"]'));
  }
  observeBoardCells();
  observeExamGrid();
  if (_foundExamIdentity) {
    const found = currentExamByIdentity(_foundExamIdentity);
    [...container.querySelectorAll('.et-course')].find(chip => chip.dataset.course === found?.course_code)?.classList.add('et-found-exam');
  }
  container.scrollLeft = scrollLeft;
  if (focusedCourse) {
    const chip = examCardFor(focusedCourse);
    ((focusedOpener && chip?.querySelector('[data-exam-details]')) || chip)?.focus({ preventScroll: true });
  }
  if (focusedLock) {
    [...container.querySelectorAll('[data-lock-day]')].find(button => button.dataset.lockDay === focusedLock[0]
      && (button.dataset.lockPeriod || '') === focusedLock[1])?.focus({ preventScroll: true });
  }
  if (focusedColumn !== null) {
    const buttons = [...container.querySelectorAll('[data-lock-column]')].filter(button => button.dataset.lockColumn === focusedColumn[0]);
    (buttons.find(button => (button.dataset.lockWeek || '') === focusedColumn[1]) || buttons[0])?.focus({ preventScroll: true });
  }
  $('schedFilter').dispatchEvent(new Event('input'));
  updateEditingStatus();
}

/* ── Schedule Filter ── */
// Three filter modes (auto-detected from input):
//   "AI"   → a program's plan: highlight all courses of its study plan
//   "CS*"  → prefix match: highlight courses whose code starts with "CS"
//   "101"  → substring fallback: highlight courses whose code contains "101"
// Multiple space-separated terms are OR'd: "CS101 MATH201" highlights both.
// Matching chips get .et-highlight; non-matching get .et-dim.
$('schedFilter').addEventListener('input', function() {
  const raw = this.value.trim().toLowerCase();
  const allChips = $('schedGrid').querySelectorAll('.et-course');
  // A cell of the board, or a period of the agenda.
  const allCells = $('schedGrid').querySelectorAll('[data-day][data-period]');

  if (!raw) {
    allChips.forEach(c => { c.classList.remove('et-highlight', 'et-dim'); });
    allCells.forEach(c => { c.classList.remove('et-dim'); });
    markAgendaHits();
    return;
  }

  // Build a match function for a single term
  function buildMatchFn(term) {
    if (term.endsWith('*')) {
      const prefix = term.slice(0, -1);
      return (code) => code.startsWith(prefix);
    } else if (_programCourses[term]) {
      const progCourses = _programCourses[term];
      return (code) => progCourses.has(code);
    } else {
      if ([...allChips].some(chip => chip.dataset.course.toLowerCase() === term)) return code => code === term;
      return (code) => code.includes(term);
    }
  }

  // Support multiple space-separated terms (OR logic)
  const tokens = raw.match(/\S+(?:\s+\(\d+\))?/g) || [];
  const fns = tokens.map(buildMatchFn);
  const matchFn = (code) => fns.some(fn => fn(code));

  allChips.forEach(chip => {
    const code = (chip.dataset.course || '').toLowerCase();
    if (matchFn(code)) {
      chip.classList.add('et-highlight');
      chip.classList.remove('et-dim');
    } else {
      chip.classList.remove('et-highlight');
      chip.classList.add('et-dim');
    }
  });

  allCells.forEach(cell => {
    if (cell.classList.contains('et-empty')) {
      cell.classList.add('et-dim');
    }
  });
  markAgendaHits();
});

/* ── Fixed exam editor and shared pin state ── */
function pinIdentity(course) {
  return course.course_identity || course.course_code;
}

function pinForCourse(code) {
  const course = _courseMetadata[code];
  return course ? _pinnedCourses[pinIdentity(course)] : null;
}

function reconcilePinsWithCourses() {
  const byIdentity = new Map(Object.values(_courseMetadata).map(course => [pinIdentity(course), course]));
  for (const [identity, pin] of Object.entries(_pinnedCourses)) {
    const course = byIdentity.get(identity);
    if (course) {
      pin.course_code = course.course_code;
      pin.course_name = course.course_name || '';
    }
  }
}

function restorePinsFromRun(data) {
  const courses = new Map((data.schedule || []).map(course => [course.course_code, course]));
  const startDay = data.slots?.[0]?.day || $('etStartDay').value;
  _pinnedCourses = {};
  for (const pin of data.pinned || []) {
    const course = courses.get(pin.course_code);
    if (!course) continue;
    const identity = pinIdentity(course);
    _pinnedCourses[identity] = { ...pin, course_identity: identity, course_name: course.course_name || '', day_identity: examDayIdentity(pin.day, startDay) };
  }
}

function pinContext(header) {
  const periodState = header ? { periods: header.periods, errors: [] } : readExamPeriods();
  const days = header?.days || generateDayLabels();
  return {
    days, periods: periodState.periods, selected: new Set(getCheckedValues('courseList')),
    error: periodState.errors[0]?.message || (!days.length ? T.invalidDays : ''),
    errorField: periodState.errors[0]?.field || $('etNumDays'),
  };
}

function pinProblem(pin, context) {
  if (!_coursesLoaded) return T.pinNeedsCourses;
  const course = _courseMetadata[pin.course_code];
  if (!course || pinIdentity(course) !== pin.course_identity) return T.pinUnavailable;
  if (!context.selected.has(pin.course_code)) return T.pinNotSelected;
  if (!context.days.some(day => day === pin.day && examDayIdentity(day) === pin.day_identity)
    || !context.periods.includes(pin.period)) return T.pinSlotUnavailable;
  return lockPinProblem(pin.course_code, pin.day, pin.period);
}

function pinOptions(id, choices, placeholder) {
  const select = $(id);
  const selected = select.value;
  const selectedIdentity = select.selectedOptions[0]?.dataset.identity;
  const retained = choices.find(([value, , identity]) => selectedIdentity ? identity === selectedIdentity : value === selected);
  select.innerHTML = `<option value="">${escapeAttr(placeholder)}</option>` + choices.map(([value, label, identity]) =>
    `<option value="${escapeAttr(value)}"${identity ? ` data-identity="${escapeAttr(identity)}"` : ''}>${escapeAttr(label)}</option>`).join('');
  select.value = retained ? retained[0] : '';
  select.disabled = !_coursesLoaded || !choices.length;
}

function renderPinDayOptions(days) {
  const select = $('examPinDay');
  const selectedIdentity = select.selectedOptions[0]?.dataset.identity;
  if (selectedIdentity) select.dataset.dayIdentity = selectedIdentity;
  const retainedIdentity = select.dataset.dayIdentity;
  const choices = days.map(day => [day, daySaid(day), examDayIdentity(day)]);
  pinOptions('examPinDay', choices, T.chooseOne);
  if (retainedIdentity) {
    select.value = choices.find(([, , identity]) => identity === retainedIdentity)?.[0] || '';
  }
}

function selectPinnedDay(pin) {
  const select = $('examPinDay');
  select.dataset.dayIdentity = pin.day_identity;
  select.value = [...select.options].find(option => option.dataset.identity === pin.day_identity)?.value || '';
}

// The native select remains the canonical value/identity authority. The visible
// combobox only searches its options and commits through the existing change path.
// The Fixed exam times and Linked exams pickers share it; `prefix` names their
// elements (examPinCourse, examPinCourseSearch, ...), `onSearch` re-renders
// their editor while the registrar types.
function createCoursePicker(prefix, onSearch) {
  const select = $(`${prefix}Course`), input = $(`${prefix}CourseSearch`);
  const root = $(`${prefix}CoursePicker`), toggle = $(`${prefix}CourseToggle`);
  const popup = $(`${prefix}CoursePopup`), list = $(`${prefix}CourseResults`);
  let searching = false, previousIdentity = '', active = -1, matches = [];
  const compactCode = value => String(value).replace(/[\s\-–—]/g, '').toLocaleLowerCase();
  const options = () => [...select.options].filter(option => option.value);

  function positionPopup() {
    if (popup.hidden) return;
    const rect = root.getBoundingClientRect();
    const below = window.innerHeight - rect.bottom - 12, above = rect.top - 12;
    const upwards = below < 180 && above > below;
    root.dataset.placement = upwards ? 'above' : 'below';
    list.style.maxHeight = `${Math.max(80, Math.min(300, upwards ? above : below))}px`;
  }

  function highlight(index, scroll = false) {
    active = matches.length ? Math.max(0, Math.min(index, matches.length - 1)) : -1;
    [...list.children].forEach((option, i) => {
      option.classList.toggle('is-active', i === active);
      option.setAttribute('aria-selected', String(i === active));
    });
    const option = list.children[active];
    if (!option) input.removeAttribute('aria-activedescendant');
    else {
      input.setAttribute('aria-activedescendant', option.id);
      if (scroll) {
        const top = option.offsetTop, bottom = top + option.offsetHeight;
        if (top < list.scrollTop) list.scrollTop = top;
        else if (bottom > list.scrollTop + list.clientHeight) list.scrollTop = bottom - list.clientHeight;
      }
    }
  }

  function render() {
    const query = searching ? input.value.trim().toLocaleLowerCase() : '';
    const codeQuery = compactCode(query);
    const availableOptions = options();
    const looksLikeCode = /^[a-z]+\d+(?:\(\d+\))?$/.test(codeQuery);
    const terms = query.split(/\s+/).filter(Boolean);
    matches = availableOptions.filter(option => {
      const course = _courseMetadata[option.value];
      const text = `${option.textContent} ${(course?.programs || []).join(' ')}`.toLocaleLowerCase();
      // Do not assemble "CS 111" from plan CS and course GS111. Names such
      // as "Calculus 1" can match within the name itself, independently of codes.
      if (looksLikeCode) return compactCode(option.value).includes(codeQuery)
        || compactCode(course?.source_course_code || '').includes(codeQuery)
        || compactCode(course?.course_name || '').includes(codeQuery);
      return terms.every(term => text.includes(term))
        || (codeQuery && compactCode(course?.source_course_code || option.value).includes(codeQuery));
    });
    // Code matches lead name/plan matches when a short prefix is entered.
    if (codeQuery) matches.sort((a, b) => Number(compactCode(b.value).startsWith(codeQuery))
      - Number(compactCode(a.value).startsWith(codeQuery)));
    list.innerHTML = matches.map((option, index) => {
      const course = _courseMetadata[option.value];
      const plans = course?.programs?.join(', ') || '';
      return `<div id="${prefix}CourseOption-${index}" role="option" data-value="${escapeAttr(option.value)}" aria-selected="false" class="et-course-picker-option"><strong dir="ltr">${escapeAttr(option.value)}</strong><span>${escapeAttr(courseDisplayName(course?.course_name) || option.textContent)}</span>${plans ? `<small>${escapeAttr(plans)}</small>` : ''}</div>`;
    }).join('');
    $(`${prefix}CourseEmpty`).hidden = matches.length > 0;
    $(`${prefix}CourseSearchStatus`).textContent = IS_AR ? `${matches.length} مقرر مطابق` : `${matches.length} matching courses`;
    const selectedIndex = matches.findIndex(option => option.value === select.value);
    highlight(selectedIndex < 0 ? 0 : selectedIndex);
    positionPopup();
  }

  function close() {
    popup.hidden = true;
    input.setAttribute('aria-expanded', 'false');
    toggle.setAttribute('aria-expanded', 'false');
    input.removeAttribute('aria-activedescendant');
  }

  function open() {
    if (input.disabled) return;
    popup.hidden = false;
    input.setAttribute('aria-expanded', 'true');
    toggle.setAttribute('aria-expanded', 'true');
    render();
  }

  function commit(value) {
    if (!options().some(option => option.value === value)) return;
    searching = false;
    previousIdentity = '';
    select.value = value;
    close();
    select.dispatchEvent(new Event('change', { bubbles: true }));
    input.focus();
    close();
  }

  input.addEventListener('focus', () => {
    open();
    if (!searching && select.value) input.select();
  });
  input.addEventListener('click', open);
  input.addEventListener('input', () => {
    if (!searching) previousIdentity = select.selectedOptions[0]?.dataset.identity || '';
    searching = true;
    select.value = '';
    onSearch();
    open();
  });
  input.addEventListener('keydown', event => {
    if (event.isComposing) return;
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      if (popup.hidden) { open(); highlight(event.key === 'ArrowUp' ? matches.length - 1 : 0, true); }
      else highlight(active + (event.key === 'ArrowDown' ? 1 : -1), true);
    } else if (event.key === 'Enter' && !popup.hidden) {
      event.preventDefault();
      if (matches[active]) commit(matches[active].value);
    } else if (event.key === 'Escape') {
      event.preventDefault();
      if (searching) {
        select.value = options().find(option => option.dataset.identity === previousIdentity)?.value || '';
        searching = false;
        previousIdentity = '';
        select.dispatchEvent(new Event('change', { bubbles: true }));
      }
      close();
    } else if (event.key === 'Tab') close();
  });
  input.addEventListener('blur', close);
  // Keep focus in the input while clicking/tapping a result; do not select on
  // pointerdown, which would mistake a touch-scroll gesture for a selection.
  list.addEventListener('pointerdown', event => {
    if (event.target.closest('[role="option"]')) event.preventDefault();
  });
  list.addEventListener('click', event => {
    const option = event.target.closest('[role="option"]');
    if (option) commit(option.dataset.value);
  });
  toggle.addEventListener('pointerdown', event => event.preventDefault());
  toggle.addEventListener('click', () => {
    const wasOpen = !popup.hidden;
    input.focus();
    if (wasOpen) close(); else open();
  });
  window.addEventListener('resize', positionPopup);
  document.addEventListener('scroll', positionPopup, true);

  return {
    sync() {
      input.disabled = select.disabled;
      toggle.disabled = select.disabled;
      if (input.disabled) { searching = false; previousIdentity = ''; close(); }
      if (!searching) input.value = select.value ? select.selectedOptions[0].textContent : '';
      if (!popup.hidden) render();
    },
    selected() { searching = false; previousIdentity = ''; },
    close,
  };
}
const pinCoursePicker = createCoursePicker('examPin', () => renderPinEditor());
const linkCoursePicker = createCoursePicker('examLink', () => renderLinkEditor());

function renderPinEditor() {
  const pins = Object.entries(_pinnedCourses);
  $('examPinEditor').classList.toggle('d-none', !_coursesLoaded && !pins.length);
  const context = pinContext();
  const courses = Object.values(_courseMetadata).filter(course => context.selected.has(course.course_code));
  pinOptions('examPinCourse', courses.map(course => [course.course_code, `${course.course_code} — ${courseDisplayName(course.course_name) || course.course_code}`, pinIdentity(course)]), T.choosePinCourse);
  pinCoursePicker.sync();
  renderPinDayOptions(context.days);
  pinOptions('examPinPeriod', context.periods.map(period => [period, period]), T.chooseOne);
  $('applyExamPin').disabled = !_coursesLoaded || Boolean(context.error) || !$('examPinCourse').value || !$('examPinDay').value || !$('examPinPeriod').value;
  $('applyExamPin').textContent = groupPin($('examPinCourse').value) ? T.updatePin : T.pinCourse;
  $('clearExamPins').classList.toggle('d-none', !pins.length);
  $('examPinTable').classList.toggle('d-none', !pins.length);
  let invalid = false;
  $('examPinRows').innerHTML = String(safeHtml`${pins.sort((a, b) => a[1].course_code.localeCompare(b[1].course_code)).map(([identity, pin]) => {
    const problem = pinProblem(pin, context);
    invalid ||= Boolean(problem);
    const name = courseDisplayName(pin.course_name);
    const of = `${pin.course_code} ${name}`;
    return safeHtml`<tr class="${problem ? 'et-pin-invalid' : ''}" data-pin-identity="${identity}"><td><span class="et-held"><bdi class="et-course-code" dir="ltr">${pin.course_code}</bdi><span class="et-course-name">${name}</span></span>${problem ? safeHtml`<small class="et-pin-problem">${problem}</small>` : ''}</td>
      <td class="et-held-time">${daySaid(pin.day)} <bdi dir="ltr">${pin.period}</bdi></td><td class="et-held-acts"><button type="button" class="btn btn-sm btn-ghost" data-pin-edit="${identity}" aria-label="${T.pinEdit}: ${of}">${T.pinEdit}</button><button type="button" class="btn btn-sm btn-ghost" data-pin-remove="${identity}" aria-label="${T.pinRemove}: ${of}">${T.pinRemove}</button></td></tr>`;
  })}`);
  const selectedCourse = $('examPinCourse').value;
  const selectedDay = $('examPinDay').value;
  const selectedPeriod = $('examPinPeriod').value;
  const selectionStarted = selectedCourse || selectedDay || selectedPeriod;
  const selectionHint = selectionStarted
    ? (!selectedCourse ? T.choosePinCourse : !selectedDay ? T.choosePinDay : !selectedPeriod ? T.choosePinPeriod : '') : '';
  // Read aloud only: what is wrong is seen on its own row and field.
  $('examPinNotice').textContent = context.error || (invalid ? T.pinNeedsReview : selectionHint || (pins.length ? T.pinsReady : T.pinsEmpty));
  // Pins, days, periods and the selection all shape the linked exams too,
  // and whether each lock can be kept.
  renderLinkEditor();
  renderLockEditor();
}

function validatedPinPayload(header) {
  const context = pinContext(header);
  if (Object.values(_pinnedCourses).some(pin => pinProblem(pin, context))) {
    if (_quietProblem === null) renderPinEditor();
    return inputError(T.pinNeedsReview, $('examPinCourse'));
  }
  return Object.values(_pinnedCourses).map(({ course_code, day, period }) => ({ course_code, day, period }));
}

function manualSnapshot() {
  return { pins: cloneData(_pinnedCourses), links: cloneData(_linkedExams), locks: cloneData(_examLocks), rooms: _roomsForLocks,
    placements: (_currentResultData?.schedule || []).map(entry => ({
      identity: entry.course_identity || entry.course_code, day: entry.day, period: entry.period, slot_index: entry.slot_index,
    })) };
}

function refreshManualEditor() {
  updatePinBar();
  if (_currentResultData) renderScheduleGrid(_currentResultData.schedule, _currentResultData.slots);
}

function runManualCommand(mutate) {
  if (_builderBusy) return false;
  const workspaceAnchor = captureExamWorkspaceAnchor();
  const before = manualSnapshot();
  mutate();
  const after = manualSnapshot();
  if (JSON.stringify(before) === JSON.stringify(after)) return false;
  if (_currentResultData) {
    _undoCommands.push({ before, after });
    if (_undoCommands.length > 100) _undoCommands.shift();
    _redoCommands = [];
  }
  // An edit that went through: a refusal said before it no longer applies.
  clearLockRefusal();
  refreshManualEditor();
  restoreExamWorkspaceAnchor(workspaceAnchor);
  return true;
}

function restoreManualSnapshot(snapshot) {
  const workspaceAnchor = captureExamWorkspaceAnchor();
  _pinnedCourses = cloneData(snapshot.pins);
  _linkedExams = cloneData(snapshot.links || []);
  _examLocks = cloneData(snapshot.locks || []);
  _roomsForLocks = Boolean(snapshot.rooms);
  clearLockRefusal();
  const placements = new Map(snapshot.placements.map(entry => [entry.identity, entry]));
  for (const entry of _currentResultData?.schedule || []) {
    const placement = placements.get(entry.course_identity || entry.course_code);
    if (placement) Object.assign(entry, { day: placement.day, period: placement.period, slot_index: placement.slot_index });
  }
  refreshManualEditor();
  restoreExamWorkspaceAnchor(workspaceAnchor);
}

function undoManualEdit() {
  if (_builderBusy || !_undoCommands.length) return;
  const command = _undoCommands.pop();
  _redoCommands.push(command);
  restoreManualSnapshot(command.before);
}

function redoManualEdit() {
  if (_builderBusy || !_redoCommands.length) return;
  const command = _redoCommands.pop();
  _undoCommands.push(command);
  restoreManualSnapshot(command.after);
}

function setCoursePin(code, day, period) {
  const course = _courseMetadata[code];
  if (!course) return false;
  // Never into or out of a locked cell (rule 6).
  const locked = lockPinProblem(code, day, period);
  if (locked) return refuseLockedEdit(locked);
  // A linked course is pinned with its link: every member, at one time.
  const codes = linkedCodes(code).filter(member => _courseMetadata[member]);
  return runManualCommand(() => {
    for (const member of codes) {
      const meta = _courseMetadata[member];
      _pinnedCourses[pinIdentity(meta)] = { course_code: member, course_identity: pinIdentity(meta), course_name: meta.course_name || '', day, day_identity: examDayIdentity(day), period };
      if (_currentResultData) updateCurrentScheduleMove(member, day, period);
    }
  });
}

function removeCoursePin(identity) {
  return runManualCommand(() => { for (const member of linkIdentities(identity)) delete _pinnedCourses[member]; });
}

function clearCoursePins() {
  return runManualCommand(() => { _pinnedCourses = {}; });
}

// A linked exam moves as one: every member, in one Undo step.
function moveExamCourse(code, day, period) {
  if (_builderBusy) return false;
  const entry = _currentResultData?.schedule?.find(item => item.course_code === code);
  const members = linkedCodes(code).map(member => _currentResultData?.schedule?.find(item => item.course_code === member)).filter(Boolean);
  if (!entry || members.every(item => item.day === day && item.period === period)) return false;
  // Nothing moves into or out of a locked cell (rule 6), before any request.
  const locked = lockMoveProblem(code, day, period);
  if (locked) return refuseLockedEdit(locked);
  if (groupPin(code)) return inputError(IS_AR ? 'ألغِ تثبيت الاختبار قبل نقله، أو غيّر موعده في «مواعيد ثابتة» من الإعداد.' : 'Unpin to move, or change its time under Fixed times in Setup.');
  if (!_currentResultData.slots.some(slot => slot.day === day && slot.period === period)) return false;
  return runManualCommand(() => members.forEach(item => updateCurrentScheduleMove(item.course_code, day, period)));
}

function toggleExamPin(code) {
  const entry = _currentResultData?.schedule?.find(item => item.course_code === code);
  if (!entry || entry.day === 'OVERFLOW' || _builderBusy) return;
  // A card in a locked cell is closed to pins too, until the cell is unlocked.
  const place = lockedPlaceOf(code);
  if (place) { refuseLockedEdit(LOCK_TEXT.lockedOut(code, place.day, place.period)); return; }
  const pin = groupPin(code);
  if (pin) removeCoursePin(pin.course_identity);
  else setCoursePin(code, entry.day, entry.period);
}

$('undoExamBtn')?.addEventListener('click', undoManualEdit);
$('redoExamBtn')?.addEventListener('click', redoManualEdit);
document.addEventListener('keydown', event => {
  if (!event.target.closest?.('#etResults, #examRunActions') || event.target.closest('input, textarea, select, [contenteditable="true"]')
      || !(event.ctrlKey || event.metaKey) || event.altKey) return;
  const key = event.key.toLowerCase();
  if (key !== 'z' && key !== 'y') return;
  event.preventDefault();
  if (key === 'y' || event.shiftKey) redoManualEdit();
  else undoManualEdit();
});

$('examPinCourse').addEventListener('change', () => {
  pinCoursePicker.selected();
  const pin = groupPin($('examPinCourse').value);
  if (pin) {
    selectPinnedDay(pin);
    $('examPinPeriod').value = pin.period;
  }
  renderPinEditor();
});
$('examPinDay').addEventListener('change', () => {
  $('examPinDay').dataset.dayIdentity = $('examPinDay').selectedOptions[0]?.dataset.identity || '';
  renderPinEditor();
});
$('examPinPeriod').addEventListener('change', renderPinEditor);
$('clearExamPins').addEventListener('click', clearCoursePins);
$('examPinRows').addEventListener('click', event => {
  const remove = event.target.closest('[data-pin-remove]');
  if (remove) return removeCoursePin(remove.dataset.pinRemove);
  const edit = event.target.closest('[data-pin-edit]');
  if (!edit) return;
  const pin = _pinnedCourses[edit.dataset.pinEdit];
  if (!pin) return;
  const course = _courseMetadata[pin.course_code];
  if (!_coursesLoaded || !course || pinIdentity(course) !== pin.course_identity) {
    return inputError(T.pinUnavailable, $('examPinCourse'));
  }
  if (!pinContext().selected.has(pin.course_code)) {
    return inputError(T.pinNotSelected, $('examPinCourse'));
  }
  $('examPinCourse').value = pin.course_code;
  pinCoursePicker.selected();
  selectPinnedDay(pin);
  $('examPinPeriod').value = pin.period;
  renderPinEditor();
  $('examPinCourseSearch').focus();
});
$('applyExamPin').addEventListener('click', () => {
  const code = $('examPinCourse').value;
  const day = $('examPinDay').value;
  const period = $('examPinPeriod').value;
  const context = pinContext();
  if (context.error) return inputError(context.error, context.errorField);
  if (!_coursesLoaded || !context.selected.has(code)) return inputError(T.choosePinCourse, $('examPinCourse'));
  if (!context.days.includes(day) || !context.periods.includes(period)) return inputError(T.pinSlotUnavailable);
  if (_currentResultData) {
    const slots = context.days.flatMap(d => context.periods.map(p => ({ day: d, period: p })));
    slots.forEach((slot, index) => { slot.index = index; });
    const otherEntries = _currentResultData.schedule.filter(entry => entry.course_code !== code && entry.day !== 'OVERFLOW');
    if (otherEntries.some(entry => !slots.some(slot => slot.day === entry.day && slot.period === entry.period))) {
      return inputError(T.pinSettingsChanged);
    }
    _currentResultData.slots = slots;
    let overflowIndex = slots.length;
    for (const entry of _currentResultData.schedule) {
      const slot = slots.find(candidate => candidate.day === entry.day && candidate.period === entry.period);
      entry.slot_index = slot ? slot.index : overflowIndex++;
    }
  }
  setCoursePin(code, day, period);
});

/* ── Manual placement and independent pin controls ── */
function updatePinBar() {
  const n = Object.keys(_pinnedCourses).length;
  $('pinBar').classList.toggle('d-none', n === 0);
  $('pinCount').textContent = T.pinCount(n);
  updateLoadedRunActions();
  renderPinEditor();
  updateLinkBar();
}

$('schedGrid').addEventListener('dragstart', event => {
  // A press that became a drag is no click on the card.
  cancelCardClick();
  const chip = event.target.closest('.et-course');
  if (!chip || event.target.closest('button') || _builderBusy || groupPin(chip.dataset.course) || chip.dataset.locked === 'true') {
    event.preventDefault();
    return;
  }
  event.dataTransfer.setData('text/plain', chip.dataset.course);
  event.dataTransfer.effectAllowed = 'move';
  _dragCode = chip.dataset.course;
  _dragRefusedCell = null;
});
// A browser fires no drop on a cell that refused the drag (a locked one), so
// the refusal is said when the drag ends there: the card being dragged, and the
// locked cell the pointer was last over. Tracked page-wide, so a drag that
// left the board for anywhere else ends without a word.
let _dragCode = null;
let _dragRefusedCell = null;
document.addEventListener('dragover', event => {
  if (_dragCode) _dragRefusedCell = event.target?.closest?.('#schedGrid td[data-day][data-locked="true"]') || null;
});
$('schedGrid').addEventListener('dragover', event => {
  const cell = event.target.closest('td[data-day]');
  if (!cell || _builderBusy) return;
  // A locked cell takes no drop: the browser shows it cannot, and so does the cell.
  if (cell.dataset.locked === 'true') {
    $('schedGrid').querySelectorAll('.et-drag-over').forEach(item => item.classList.remove('et-drag-over'));
    cell.classList.add('et-drag-refused');
    return;
  }
  event.preventDefault();
  event.dataTransfer.dropEffect = 'move';
  $('schedGrid').querySelectorAll('.et-drag-over').forEach(item => item.classList.remove('et-drag-over'));
  cell.classList.add('et-drag-over');
});
$('schedGrid').addEventListener('dragleave', event => event.target.closest('td')?.classList.remove('et-drag-over', 'et-drag-refused'));
$('schedGrid').addEventListener('dragend', () => {
  $('schedGrid').querySelectorAll('.et-drag-over, .et-drag-refused').forEach(item => item.classList.remove('et-drag-over', 'et-drag-refused'));
  const code = _dragCode;
  const refused = _dragRefusedCell;
  _dragCode = null;
  _dragRefusedCell = null;
  // Released over a locked cell: nothing moved, and the page says why. A drag
  // that ended anywhere else was last over something that cleared the cell.
  if (!code || !refused?.isConnected || _builderBusy) return;
  const { day, period } = refused.dataset;
  refuseLockedEdit(lockMoveProblem(code, day, period) || LOCK_TEXT.lockedIn(day, period));
});
$('schedGrid').addEventListener('drop', event => {
  event.preventDefault();
  $('schedGrid').querySelectorAll('.et-drag-over, .et-drag-refused').forEach(item => item.classList.remove('et-drag-over', 'et-drag-refused'));
  const cell = event.target.closest('td[data-day]');
  if (!cell) return;
  moveExamCourse(event.dataTransfer.getData('text/plain'), cell.dataset.day, cell.dataset.period);
});
// A click on a card opens the side panel for its exam, once
// it is clear the click was not the first half of a double-click (which
// pins): a second click within this wait cancels it. Windows' own double-click
// time is 500 ms by default, so a slower wait would turn a double-click into
// an opening; any other use of the board in the meantime cancels it too. The
// card's button, the keyboard's way in, opens the panel at once.
const CARD_CLICK_DELAY = Number.isFinite(window.__examCardClickDelay) ? window.__examCardClickDelay : 500;
let _cardClickTimer = null;
function cancelCardClick() {
  clearTimeout(_cardClickTimer);
  _cardClickTimer = null;
}
$('schedGrid').addEventListener('dblclick', event => {
  cancelCardClick();
  // On the day agenda a tap opens the panel; nothing pins on a double tap.
  if (examAgendaShown() || event.target.closest('button')) return;
  const chip = event.target.closest('.et-course');
  if (chip) toggleExamPin(chip.dataset.course);
});
$('schedGrid').addEventListener('click', event => {
  // Whatever this click is, a card click still waiting is over.
  cancelCardClick();
  const dayTab = event.target.closest('[data-agenda-day]');
  if (dayTab) {
    if (selectAgendaDay(dayTab.dataset.agendaDay)) scrollAgendaDayIntoView(dayTab.dataset.agendaDay);
    return;
  }
  const column = event.target.closest('[data-lock-column]');
  if (column) { toggleColumnLock(column.dataset.lockColumn); return; }
  const lock = event.target.closest('[data-lock-day]');
  if (lock) { toggleLock(lock.dataset.lockDay, lock.dataset.lockPeriod); return; }
  // A card's button opens the panel for its exam, or closes it when it shows that exam.
  const details = event.target.closest('[data-exam-details]');
  if (details) {
    if (_builderBusy) return;
    if (inspectorIsOpen() && _inspectorCode === details.dataset.examDetails) closeExamInspector({ restoreFocus: false });
    else openExamInspector(details.dataset.examDetails);
    return;
  }
  const chip = event.target.closest('.et-course');
  if (!chip || event.target.closest('button, a, input, select, summary') || _builderBusy) return;
  // On the day agenda a tap opens the panel at once: no double tap pins there.
  if (examAgendaShown()) { openExamInspector(chip.dataset.course); return; }
  if (event.detail > 1) return;
  const code = chip.dataset.course;
  _cardClickTimer = setTimeout(() => {
    _cardClickTimer = null;
    openExamInspector(code);
  }, CARD_CLICK_DELAY);
});
// The day tabs from the keyboard: the arrows step through the days (mirrored
// in Arabic), Home and End go to the first and the last.
$('schedGrid').addEventListener('keydown', event => {
  const tab = event.target.closest?.('[data-agenda-day]');
  if (!tab || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
  const tabs = [...$('schedGrid').querySelectorAll('[data-agenda-day]')];
  const index = tabs.indexOf(tab);
  const step = { ArrowRight: IS_AR ? -1 : 1, ArrowLeft: IS_AR ? 1 : -1 }[event.key];
  const next = step ? tabs[(index + step + tabs.length) % tabs.length]
    : event.key === 'Home' ? tabs[0] : event.key === 'End' ? tabs.at(-1) : null;
  if (!next) return;
  event.preventDefault();
  if (selectAgendaDay(next.dataset.agendaDay, { focus: true })) scrollAgendaDayIntoView(next.dataset.agendaDay);
});
// Crossing 600 px draws the other layout. A board in view stays on its day:
// the agenda opens on the day the window showed (a card with the keyboard keeps
// its own), and the board comes to the agenda's day.
AGENDA_QUERY?.addEventListener?.('change', () => {
  if (!_currentResultData) return;
  // The agenda's own day, when the board still shows it (a turn and back).
  const day = boardDayInView(_agendaDay);
  if (day && examAgendaMode()) {
    _agendaDay = day;
    _agendaRunId = _currentRunId;
  }
  renderScheduleGrid(_currentResultData.schedule, _currentResultData.slots);
  if (day) scrollBoardDayIntoView(examAgendaMode() ? _agendaDay : day);
});

// The other times for the exam in the Move dialog. A request belongs to one
// opening of the dialog for one board: anything else answers too late.
let _moveSuggestSeq = 0;
// The options the dialog lists, by the index each radio carries.
let _moveSuggestOptions = [];
// Built with safeHtml, which escapes every value it is given.
function moveChangeMarkup(option) {
  const changes = option.changes || {};
  const chips = MOVE_TEXT.levels.filter(level => Number(changes[level])).map(level => {
    const change = Number(changes[level]);
    const tone = change < 0 ? 'is-better' : 'is-worse';
    if (level === 'spacing') return safeHtml`<span class="et-move-change ${tone}">${MOVE_TEXT.spacing(change < 0)}</span>`;
    const signed = `${change > 0 ? '+' : '−'}${Math.abs(change)}`;
    return safeHtml`<span class="et-move-change ${tone}">${MOVE_TEXT.level[level]()}&nbsp;<bdi dir="ltr">${signed}</bdi></span>`;
  });
  const clashes = Array.isArray(option.clashes_with) ? option.clashes_with.filter(item => Array.isArray(item?.courses)) : [];
  const sameDay = Array.isArray(option.same_day_with) ? option.same_day_with.map(String) : [];
  const details = [
    clashes.length ? safeHtml`<span class="et-move-detail is-clash">${MOVE_TEXT.clashes(clashes)}</span>` : '',
    sameDay.length ? safeHtml`<span class="et-move-detail">${MOVE_TEXT.sameDay(sameDay)}</span>` : '',
  ];
  return safeHtml`${chips.length ? safeHtml`<span class="et-move-changes">${chips}</span>` : ''}${details}`;
}
function moveOptionMarkup(option, index) {
  const verdict = ['better', 'same', 'worse'].includes(option.verdict) ? option.verdict : 'worse';
  const when = placeSaid(option.day, option.period);
  return safeHtml`<label class="et-move-option is-${verdict}" data-suggest-day="${option.day}" data-suggest-period="${option.period}"><input type="radio" name="examMoveSuggestion" value="${index}"><span><bdi class="et-move-option-when">${when}</bdi>${moveChangeMarkup(option)}</span><span class="et-move-verdict">${MOVE_TEXT.verdict[verdict]}</span></label>`;
}
function resetMoveSuggestions() {
  _moveSuggestSeq++;
  $('examMoveSuggestStatus').textContent = '';
  $('examMoveSuggestStatus').classList.remove('is-error');
  $('examMoveSuggestList').hidden = true;
  $('examMoveSuggestList').innerHTML = '';
  $('examMoveWorse').hidden = true;
  $('examMoveWorse').open = false;
  $('examMoveWorseList').innerHTML = '';
}
function showMoveSuggestError(message) {
  $('examMoveSuggestStatus').textContent = MOVE_TEXT.failed(message);
  $('examMoveSuggestStatus').classList.add('is-error');
}
// The options as the server ranked them, kept only where the board on screen
// has that cell open: a move there is the same move a drag would make. The
// better and unchanged times are kept apart from the worse ones. The Move
// dialog and the side panel list the same times.
function rankedMoveOptions(code, data) {
  const cellKey = (day, period) => JSON.stringify([day, period]);
  const open = new Set((_currentResultData?.slots || []).map(slot => cellKey(slot.day, slot.period)));
  const options = (Array.isArray(data.options) ? data.options : []).filter(option =>
    option && open.has(cellKey(option.day, option.period)) && !lockMoveProblem(code, option.day, option.period));
  const keep = options.filter(option => option.verdict === 'better' || option.verdict === 'same');
  const worse = options.filter(option => !keep.includes(option));
  return { options, keep, worse, better: keep.filter(option => option.verdict === 'better').length };
}
function renderMoveSuggestions(code, data) {
  const { options, keep, worse, better } = rankedMoveOptions(code, data);
  $('examMoveSuggestStatus').textContent = !options.length ? MOVE_TEXT.noOther()
    : keep.length ? MOVE_TEXT.summary(better, keep.length - better, worse.length) : MOVE_TEXT.noneAsGood();
  _moveSuggestOptions = options;
  $('examMoveSuggestList').innerHTML = keep.map(option => moveOptionMarkup(option, options.indexOf(option))).join('');
  $('examMoveSuggestList').hidden = !keep.length;
  $('examMoveWorseList').innerHTML = worse.map(option => moveOptionMarkup(option, options.indexOf(option))).join('');
  $('examMoveWorseSummary').textContent = MOVE_TEXT.worse(worse.length);
  $('examMoveWorse').hidden = !worse.length;
  // Nothing as good: the least harmful times are what there is to choose from.
  $('examMoveWorse').open = Boolean(worse.length) && !keep.length;
  syncMoveSuggestion();
}
// The day and period chosen below, shown as the option they are, if any.
function syncMoveSuggestion() {
  const day = $('examMoveDay').value;
  const period = $('examMovePeriod').value;
  for (const input of $('examMoveDialog').querySelectorAll('input[name="examMoveSuggestion"]')) {
    const option = _moveSuggestOptions[Number(input.value)];
    input.checked = Boolean(option) && option.day === day && option.period === period;
  }
}
async function loadMoveSuggestions(code, payload) {
  resetMoveSuggestions();
  const seq = _moveSuggestSeq;
  // The board asked about: an answer for any other board is not this one's.
  const signature = editorSignature();
  const current = () => seq === _moveSuggestSeq && _moveCourseCode === code && $('examMoveDialog').open
    && signature === editorSignature();
  if (!payload) {
    showMoveSuggestError(needsExamSourceRebuild() ? MOVE_TEXT.sourceReview() : ($('etStatus').textContent.trim() || T.reqFailed));
    return;
  }
  $('examMoveSuggestStatus').textContent = MOVE_TEXT.loading();
  try {
    const data = await requestMoveOptions(code, payload);
    if (!current()) return;
    renderMoveSuggestions(code, data);
  } catch (err) {
    if (!current()) return;
    showMoveSuggestError(moveOptionsFailure(err));
  }
}
// The other times for one exam, ranked by the server for the board in the
// payload: the answer, or an Error worded for the page. It changes nothing.
async function requestMoveOptions(code, payload, { signal } = {}) {
  const res = await fetch('/ops/exam-timetable/move-options/', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCsrfToken() || CSRF },
    body: JSON.stringify(payload),
    signal,
  });
  const data = await readExamResponse(res);
  if (!res.ok || !data.ok) {
    const refusal = data.error_code || data.code;
    if (refusal === 'exam_not_movable') throw new Error(MOVE_TEXT.notMovable());
    // A refusal with a code is one the page words itself (links, locks,
    // courses); one without is the server's own English sentence: a
    // refusal of the board (4xx), or a fault of the server's (5xx).
    if (!refusal && IS_AR) throw new Error(res.status >= 500 ? MOVE_TEXT.serverFault() : MOVE_TEXT.refused());
    throw examResponseError(data);
  }
  if (data.course_code !== code) throw new Error(T.reqFailed);
  return data;
}
function moveOptionsFailure(err) {
  return err instanceof TypeError
    ? (IS_AR ? 'تعذّر الوصول إلى الخادم. تحقّق من الاتصال وأعد المحاولة.' : 'Could not reach the server. Check your connection and retry.')
    : (err?.message || T.reqFailed);
}
function moveSuggestPayload(entry) {
  const payload = collectLoadedRunPayload('check_draft');
  if (!payload) return null;
  return {
    ...payload,
    mode: 'move_options',
    course_code: entry.course_code,
    course_identity: entry.course_identity || entry.course_code,
    editor_revision: _editorRevision,
  };
}
$('examMoveDialog')?.addEventListener('change', event => {
  const input = event.target.closest?.('input[name="examMoveSuggestion"]');
  if (!input) return;
  const option = _moveSuggestOptions[Number(input.value)];
  if (!option) return;
  $('examMoveDay').value = option.day;
  $('examMovePeriod').value = option.period;
  showMoveError('');
});

// `from`: the control that has the keyboard again when the dialog closes (the side panel's Move…, or a
// Move in a list of cases); without it, the exam's own button on the board.
let _moveReturnFocus = null;
function openExamMoveDialog(code, { from = null } = {}) {
  const entry = _currentResultData?.schedule?.find(item => item.course_code === code);
  if (!entry || _builderBusy || groupPin(code) || !currentExamIsSelected(entry)) return;
  const place = lockedPlaceOf(code);
  if (place) { refuseLockedEdit(LOCK_TEXT.lockedOut(code, place.day, place.period)); return; }
  // The side panel's answer for this board, when it holds one, is the same
  // answer: no second request.
  const ranked = inspectorRanking(entry.course_code);
  // Read before the dialog opens: a refusal it writes to the page must not
  // take focus from inside the dialog.
  const suggestPayload = ranked ? null : moveSuggestPayload(entry);
  _moveCourseCode = entry.course_code;
  _moveReturnFocus = from;
  showMoveError('');
  const members = linkedCodes(code);
  $('examMoveTitle').textContent = members.length > 1
    ? (IS_AR ? 'نقل الاختبارات المرتبطة: ' : 'Move linked exams: ') + members.join(IS_AR ? '، ' : ', ')
    : (IS_AR ? 'نقل الاختبار: ' : 'Move exam: ') + `${entry.course_code} ${courseDisplayName(entry.course_name) || ''}`.trim();
  $('examMoveHelp').textContent = `${entry.day === 'OVERFLOW' ? INSPECTOR_TEXT.notPlaced() : MOVE_TEXT.now(placeSaid(entry.day, entry.period))}${members.length > 1 ? `. ${MOVE_TEXT.together()}` : ''}`;
  pinOptions('examMoveDay', uniqueByOrder(_currentResultData.slots.map(slot => slot.day)).map(day => [day, daySaid(day)]), T.chooseOne);
  pinOptions('examMovePeriod', uniqueByOrder(_currentResultData.slots.map(slot => slot.period)).map(period => [period, period]), T.chooseOne);
  $('examMoveDay').value = entry.day === 'OVERFLOW' ? '' : entry.day;
  $('examMovePeriod').value = entry.day === 'OVERFLOW' ? '' : entry.period;
  const dialog = $('examMoveDialog');
  resetMoveSuggestions();
  if (dialog.showModal) dialog.showModal();
  else dialog.setAttribute('open', '');
  $('examMoveDay').focus();
  if (ranked) renderMoveSuggestions(entry.course_code, ranked);
  else loadMoveSuggestions(entry.course_code, suggestPayload);
}
function closeExamMoveDialog({ reveal = false } = {}) {
  const dialog = $('examMoveDialog');
  // An answer still on its way finds the dialog closed, and is dropped.
  _moveSuggestOptions = [];
  if (dialog?.close) dialog.close();
  else dialog?.removeAttribute('open');
  const chip = [...$('schedGrid').querySelectorAll('.et-course')].find(item => item.dataset.course === _moveCourseCode);
  // A move shows the exam's new day on the agenda, whose cards have no Move.
  if (reveal && chip) selectAgendaDayOf(chip);
  const back = _moveReturnFocus?.isConnected && !_moveReturnFocus.closest('[hidden]') ? _moveReturnFocus
    : chip?.querySelector('[data-exam-details]') || (examAgendaShown() ? chip : null);
  back?.focus({ preventScroll: true });
  if (reveal && chip) revealExamChip(chip);
  _moveCourseCode = null;
  _moveReturnFocus = null;
}
// A choice the dialog cannot make is said inside it, which stays open.
function showMoveError(message) {
  const error = $('examMoveError');
  if (!error) return;
  error.textContent = message;
  error.hidden = !message;
}
['examMoveDay', 'examMovePeriod'].forEach(id => $(id)?.addEventListener('change', () => {
  showMoveError('');
  syncMoveSuggestion();
}));
$('confirmExamMove')?.addEventListener('click', () => {
  const day = $('examMoveDay').value;
  const period = $('examMovePeriod').value;
  if (!day || !period) {
    (!day ? $('examMoveDay') : $('examMovePeriod')).focus();
    return;
  }
  const locked = lockMoveProblem(_moveCourseCode, day, period);
  if (locked) {
    showMoveError(locked);
    $('examMoveDay').focus();
    return;
  }
  const moved = moveExamCourse(_moveCourseCode, day, period);
  closeExamMoveDialog({ reveal: moved === true });
});
$('cancelExamMove')?.addEventListener('click', closeExamMoveDialog);
$('examMoveDialog')?.addEventListener('cancel', event => { event.preventDefault(); closeExamMoveDialog(); });
// The cross of a dialog is the way out that Esc is.
for (const id of ['examMoveDialog', 'examLinkDialog', 'examAddCoursesDialog', 'examDepartmentDialog']) {
  $(id)?.querySelector('[data-dialog-close]').addEventListener('click', () => $(id).dispatchEvent(new Event('cancel', { cancelable: true })));
}

/* ── The exam side panel (docs/EXAM-TIMETABLE-UI.md, section 11) ──
   One exam at a time: where it sits and what holds it there; its students,
   seats, rooms and sections; the exams it shares students with; and its
   other times, ranked as the Move dialog ranks them. It only reads the board:
   its buttons act through the board's own commands (Move, Pin, the move a
   drag makes), so Undo and the unsaved-changes tray cover them. Where it sits
   is the stylesheet's: beside the board where the workspace has room for
   both, over the board's end where it has not. */
const AR_SHARED_STUDENTS = { one: 'طالب مشترك واحد', two: 'طالبان مشتركان', few: '{n} طلاب مشتركين', many: '{n} طالباً مشتركاً', other: '{n} طالب مشترك' };
const AR_BUILDINGS = { one: 'مبنى واحد', two: 'مبنيين', few: '{n} مبانٍ', many: '{n} مبنى', other: '{n} مبنى' };
const INSPECTOR_TEXT = {
  details: IS_AR ? 'التفاصيل' : 'Details',
  term: term => IS_AR ? `الفصل ${term}` : `Term ${term}`,
  notPlaced: () => IS_AR ? `لم يُوزَّع (${T.overflow})` : `Not placed (${T.overflow})`,
  pinned: IS_AR ? 'مثبت' : 'Pinned',
  locked: IS_AR ? 'في فترة مقفلة' : 'In a locked period',
  linked: codes => IS_AR ? `مرتبط مع ${codes.join('، ')}` : `Linked with ${codes.join(', ')}`,
  moved: IS_AR ? 'نُقل منذ آخر حفظ' : 'Moved since the last save',
  notPinnable: IS_AR ? 'اختبار لم يُوزَّع لا يُثبَّت: انقله إلى وقت أولاً.' : 'An exam that is not placed cannot be pinned: move it to a time first.',
  notCalculated: IS_AR ? 'لم يُحسب' : 'Not calculated',
  gender: (women, men) => !men ? (IS_AR ? 'كلهن طالبات' : 'all women') : !women ? (IS_AR ? 'كلهم طلاب' : 'all men')
    : IS_AR ? `طالبات ${countText(women)}، طلاب ${countText(men)}` : `${countText(women)} women, ${countText(men)} men`,
  buildings: count => IS_AR ? `في ${arabicCount(count, AR_BUILDINGS)}` : `in ${count} building${count === 1 ? '' : 's'}`,
  noRooms: IS_AR ? 'دون قاعات' : 'Rooms not assigned',
  sectionsMissing: count => IS_AR ? `${count} غير مسجلة` : `${count} not recorded`,
  sameTime: count => IS_AR ? `${count} في الوقت نفسه` : `${count} at the same time`,
  sameDay: count => IS_AR ? `${count} في اليوم نفسه` : `${count} on the same day`,
  noShared: IS_AR ? 'لا يشترك أي اختبار آخر محدد في طلابه.' : 'No other selected exam shares its students.',
  sharedUnavailable: IS_AR ? 'بيانات الطلاب المشتركين غير متاحة. تحقق من التغييرات لتحديثها.' : 'Shared-student data is unavailable. Check changes to refresh it.',
  sharedBlocked: IS_AR ? 'راجع مصدر المقررات وأعد البناء قبل استخدام علاقات الطلاب.' : 'Review the course source and rebuild before using student relationships.',
  all: count => IS_AR ? `الكل ${count}` : `All ${count}`,
  showAll: IS_AR ? 'عرض الكل' : 'Show all',
  fewer: IS_AR ? 'عرض أقل' : 'Fewer',
  noClash: IS_AR ? 'لا تعارض' : 'No clash',
  clash: IS_AR ? 'تعارض' : 'Clash',
  move: IS_AR ? 'نقل' : 'Move',
  moveTo: (code, when, word) => IS_AR ? `نقل ${isolateLtr(code)} إلى ${isolate(when)}: ${word}` : `Move ${code} to ${when}: ${word}`,
  free: code => IS_AR ? `متاح لـ ${isolateLtr(code)}` : `Free for ${code}`,
  relation: {
    'same-period': IS_AR ? 'في الوقت نفسه' : 'Same time',
    'same-day': IS_AR ? 'في اليوم نفسه' : 'Same day',
    'adjacent-day': IS_AR ? 'بفارق يوم' : 'A day apart',
    linked: IS_AR ? 'مرتبط' : 'Linked',
    unscheduled: IS_AR ? 'لم يُوزَّع' : 'Not placed',
  },
  peer: (code, name, students, when, relation) => IS_AR
    ? `${isolateLtr(code)} — ${name}: ${arabicCount(students, AR_SHARED_STUDENTS, students.toLocaleString('en-US'))}، ${isolate(when)}${relation ? `، ${relation}` : ''}`
    : `${code} — ${name}: ${students.toLocaleString('en-US')} shared student${students === 1 ? '' : 's'}, ${when}${relation ? `, ${relation}` : ''}`,
  roomsWithout: IS_AR ? 'بُني هذا الجدول دون قاعات.' : 'This timetable was built without rooms.',
  roomsNone: IS_AR ? 'لم تُخصَّص له قاعة بعد: يُخصِّصها الفحص التالي.' : 'No room yet: the next check assigns one.',
  roomsUnplaced: IS_AR ? 'لم يُوزَّع، فلا قاعة له.' : 'Not placed, so it has no room.',
  roomsStale: IS_AR ? 'قاعات آخر فحص: افحص التغييرات لتخصيص القاعات للجدول كما هو الآن.' : 'Rooms from the last check: check the changes to assign rooms to the board as it is now.',
  roomSeats: (students, capacity) => IS_AR ? `${students} من ${capacity}` : `${students} of ${capacity}`,
};
const INSPECTOR_RANK_DELAY = 400;

const countText = count => Number(count).toLocaleString('en-US');
function inspectorEntry(code = _inspectorCode) {
  return code ? _currentResultData?.schedule?.find(item => item.course_code === code) || null : null;
}
function inspectorIsOpen() {
  return Boolean(_inspectorCode) && $('examInspector')?.hidden === false;
}
function examCardFor(code) {
  return [...$('schedGrid').querySelectorAll('.et-course')].find(item => item.dataset.course === code) || null;
}
// The card whose exam the panel shows is marked, and its button says so.
function markInspectedCard() {
  const shown = inspectorIsOpen() ? _inspectorCode : null;
  for (const card of $('schedGrid').querySelectorAll('.et-course')) {
    const on = card.dataset.course === shown;
    card.classList.toggle('et-inspected', on);
    card.querySelector('[data-exam-details]')?.setAttribute('aria-expanded', String(on));
  }
  markOpenExam();
}

// With an exam open the board shows the exams that share its students, and, once
// its other times are ranked, where it could sit as well as now and with no clash.
// The words for both stand above the board while something is marked.
function markOpenExam() {
  const grid = $('schedGrid');
  const entry = inspectorIsOpen() ? inspectorEntry() : null;
  const shared = new Set(entry ? inspectorPeers(entry).peers.map(peer => peer.course.course_code) : []);
  const ranked = entry ? inspectorRanking(entry.course_code) : null;
  const free = new Set((ranked ? rankedMoveOptions(entry.course_code, ranked).keep : [])
    .filter(option => !(option.clashes_with || []).length).map(option => lockCellKey(option.day, option.period)));
  let cards = 0;
  for (const card of grid.querySelectorAll('.et-course')) {
    const on = shared.has(card.dataset.course);
    card.classList.toggle('is-shared', on);
    if (on) cards += 1;
  }
  let cells = 0;
  for (const cell of grid.querySelectorAll('[data-day][data-period]')) {
    const on = free.has(lockCellKey(cell.dataset.day, cell.dataset.period));
    cell.classList.toggle('is-free', on);
    if (on) cells += 1;
  }
  const key = $('examOpenKey');
  key.hidden = !cards && !cells;
  key.querySelector('.is-shared').hidden = !cards;
  key.querySelector('.is-free').hidden = !cells;
  if (cells) key.querySelector('.is-free').textContent = INSPECTOR_TEXT.free(entry.course_code);
}

function openExamInspector(code, { focus = true } = {}) {
  const entry = inspectorEntry(code);
  if (!entry || _builderBusy || !currentExamIsSelected(entry)) return false;
  if (_inspectorCode !== code) {
    _inspectorSharedAll = false;
    _inspectorTimesAll = false;
    resetInspectorRanking();
  }
  _inspectorCode = code;
  _inspectorRunId = _currentRunId;
  const panel = $('examInspector');
  panel.hidden = false;
  panel.closest('.et-schedule-layout')?.classList.add('et-has-inspector');
  syncInspectorCover();
  markInspectedCard();
  renderExamInspector();
  showSharedNumbers();
  if (focus && inspectorIsOpen()) $('examInspectorTitle').focus({ preventScroll: true });
  return inspectorIsOpen();
}

// Coloured by shared students, the board counts from the open exam.
function showSharedNumbers() {
  const entry = inspectorIsOpen() ? inspectorEntry() : null;
  if (entry && examReview?.getState().mode === 'students') examReview.focusCourse(entry.course_identity || entry.course_code);
}
$('examReviewMode')?.addEventListener('change', showSharedNumbers);

// Where the workspace has no room to dock it, the panel lies over the board's
// end (position: fixed). The page's back-to-top button is fixed above the whole
// page, so it would sit on the panel's foot: the class tells the page's CSS to
// set it aside while the panel lies there. Called on open, on close and when
// the board's size changes (the dock comes and goes with the workspace width).
function syncInspectorCover() {
  const panel = $('examInspector');
  const covers = Boolean(panel && !panel.hidden && getComputedStyle(panel).position === 'fixed');
  document.body.classList.toggle('et-inspector-covers', covers);
}

function closeExamInspector({ restoreFocus = true } = {}) {
  const panel = $('examInspector');
  const code = _inspectorCode;
  const hadFocus = Boolean(panel?.contains(document.activeElement));
  resetInspectorRanking();
  _inspectorCode = null;
  _inspectorRunId = null;
  if (!panel || panel.hidden) return;
  panel.hidden = true;
  panel.closest('.et-schedule-layout')?.classList.remove('et-has-inspector');
  syncInspectorCover();
  markInspectedCard();
  // The keyboard goes back to the card; to the board when the card is gone.
  if (!restoreFocus || !hadFocus) return;
  const card = examCardFor(code);
  selectAgendaDayOf(card);
  (card?.querySelector('[data-exam-details]') || $('schedGrid')).focus({ preventScroll: true });
}

// The panel follows the board: called whenever the editor's state is shown.
function renderExamInspector() {
  if (!inspectorIsOpen()) return;
  const entry = inspectorEntry();
  // The exam left the board (another run, a new build, its course unticked).
  if (!entry || _currentRunId !== _inspectorRunId || !currentExamIsSelected(entry)) {
    closeExamInspector();
    return;
  }
  const code = entry.course_code;
  const name = courseDisplayName(entry.course_name) || '';
  $('examInspectorCode').textContent = code;
  $('examInspectorName').textContent = name;
  const programs = Array.isArray(entry.programs) ? entry.programs.filter(program => typeof program === 'string' && program) : [];
  const term = /^[1-9][0-9]?$/.test(String(entry.term ?? '')) ? INSPECTOR_TEXT.term(entry.term) : '';
  $('examInspectorMeta').textContent = [term, ...programs].filter(Boolean).join(IS_AR ? '، ' : ', ');
  $('examInspectorMeta').hidden = !$('examInspectorMeta').textContent;
  const placed = entry.day !== 'OVERFLOW';
  $('examInspectorWhen').replaceChildren(placed ? Object.assign(document.createElement('bdi'), { textContent: examLocation(entry) }) : INSPECTOR_TEXT.notPlaced());
  $('examInspectorWhen').title = placed ? entry.period : '';
  $('examInspectorWhen').classList.toggle('is-unplaced', !placed);

  // What holds it where it is.
  const pin = groupPin(code);
  const place = lockedPlaceOf(code);
  const partners = linkedCodes(code).filter(other => other !== code);
  const moved = movedSinceSave().some(item => item.course_code === code);
  const states = [
    pin && ['is-pinned', INSPECTOR_TEXT.pinned],
    place && ['is-locked', INSPECTOR_TEXT.locked],
    partners.length && ['is-linked', INSPECTOR_TEXT.linked(partners)],
    moved && ['is-moved', INSPECTOR_TEXT.moved],
  ].filter(Boolean);
  $('examInspectorState').replaceChildren(...states.map(([tone, text]) => Object.assign(document.createElement('li'), { className: tone, textContent: text })));
  $('examInspectorState').hidden = !states.length;

  // Move or Pin that cannot act stays reachable and says why, under the buttons.
  const moveRefusal = place ? LOCK_TEXT.lockedOut(code, place.day, place.period) : pin ? MOVE_TEXT.pinned() : '';
  const pinRefusal = place ? LOCK_TEXT.lockedOut(code, place.day, place.period) : !placed ? INSPECTOR_TEXT.notPinnable : '';
  const note = [...new Set([moveRefusal, pinRefusal].filter(Boolean))].join(' ');
  $('examInspectorActionNote').textContent = note;
  $('examInspectorActionNote').hidden = !note;
  for (const [id, refusal] of [['examInspectorMove', moveRefusal], ['examInspectorPin', pinRefusal]]) {
    const button = $(id);
    if (refusal) {
      button.setAttribute('aria-disabled', 'true');
      button.setAttribute('aria-describedby', 'examInspectorActionNote');
    } else {
      button.removeAttribute('aria-disabled');
      button.removeAttribute('aria-describedby');
    }
  }
  $('examInspectorPin').setAttribute('aria-pressed', String(Boolean(pin)));
  const roster = window.ExamRosterDrawer?.rosterFor?.(code) || null;
  $('examInspectorRoster').hidden = !roster;
  $('examInspectorRosterCount').textContent = roster ? countText(roster.count) : '';
  if (roster) $('examInspectorRoster').dataset.rosterExam = roster.exam;

  renderInspectorFacts(entry);
  renderInspectorShared(entry);
  renderInspectorRooms(entry);
  syncInspectorRanking(entry);
  markOpenExam();
}

function inspectorSpan(className, text, hidden = false) {
  // Two figures of one line each keep their own order in Arabic.
  const span = document.createElement('bdi');
  if (className) span.className = className;
  span.textContent = text;
  if (hidden) span.setAttribute('aria-hidden', 'true');
  return span;
}
// A figure the run never measured is a dash, read as "Not calculated" (or as
// the reason given).
function inspectorFact(id, value, detail = '') {
  $(id).replaceChildren(...(value === null
    ? [inspectorSpan('et-inspector-figure', '—', true), inspectorSpan('visually-hidden', detail || INSPECTOR_TEXT.notCalculated)]
    : [inspectorSpan('et-inspector-figure', value), ...(detail ? [inspectorSpan('et-inspector-figure-detail', detail)] : [])]));
}
function inspectorRooms(entry) {
  return (Array.isArray(entry.rooms) ? entry.rooms : []).filter(room => room?.room_code && room.room_code !== 'UNASSIGNED');
}
function renderInspectorFacts(entry) {
  const count = entry.enrolled_count;
  const groups = Array.isArray(_currentResultData?.section_enrollment?.[entry.course_code]) ? _currentResultData.section_enrollment[entry.course_code] : [];
  const byGender = gender => groups.filter(group => group?.gender === gender).reduce((sum, group) => sum + (Number(group?.student_count) || 0), 0);
  if (Number.isSafeInteger(count) && count >= 0) {
    const women = byGender('F');
    const men = byGender('M');
    // The split only where it accounts for every student.
    inspectorFact('examInspectorStudents', countText(count), women + men === count && count > 0 ? INSPECTOR_TEXT.gender(women, men) : '');
  } else {
    inspectorFact('examInspectorStudents', null);
  }
  const rooms = inspectorRooms(entry);
  const used = rooms.reduce((sum, room) => sum + (Number(room.student_count) || 0), 0);
  const capacity = rooms.reduce((sum, room) => sum + (Number(room.room_capacity) || 0), 0);
  if (rooms.length && capacity > 0) {
    inspectorFact('examInspectorSeats', INSPECTOR_TEXT.roomSeats(countText(used), countText(capacity)), `${Math.round((used / capacity) * 100)}%`);
  } else {
    inspectorFact('examInspectorSeats', null, _currentResultData?.assign_rooms === false ? INSPECTOR_TEXT.noRooms : '');
  }
  if (rooms.length) {
    const buildings = new Set(rooms.map(room => String(room.building || '').trim()).filter(Boolean));
    inspectorFact('examInspectorRoomCount', countText(new Set(rooms.map(room => room.room_code)).size), buildings.size ? INSPECTOR_TEXT.buildings(buildings.size) : '');
  } else {
    inspectorFact('examInspectorRoomCount', null, _currentResultData?.assign_rooms === false ? INSPECTOR_TEXT.noRooms : '');
  }
  if (groups.length) {
    const missing = groups.filter(group => group?.mapping_status !== 'mapped').length;
    inspectorFact('examInspectorSections', countText(groups.length), missing ? INSPECTOR_TEXT.sectionsMissing(countText(missing)) : '');
  } else {
    inspectorFact('examInspectorSections', null);
  }
}

// The exams that share students with this one, most shared first. Counts are
// pairs measured from enrolments, as the board's Shared students colours say,
// never summed into students.
function inspectorPeers(entry) {
  const snapshot = examReview?.snapshot?.();
  const model = snapshot?.model;
  const identity = entry.course_identity || entry.course_code;
  if (!model || snapshot.blocked) return { status: snapshot?.blocked ? INSPECTOR_TEXT.sharedBlocked : INSPECTOR_TEXT.sharedUnavailable, peers: [], usable: false };
  if (!model.overlapsAvailable) return { status: INSPECTOR_TEXT.sharedUnavailable, peers: [], usable: false };
  const source = model.byIdentity.get(identity) || entry;
  const partners = model.links.get(identity) || new Set();
  const peers = [...(model.overlaps.get(identity) || new Map())]
    .map(([other, students]) => ({ course: model.byIdentity.get(other), students, linked: partners.has(other) }))
    .filter(peer => peer.course)
    .map(peer => ({ ...peer, relation: window.ExamReview.relationship(source, peer.course, model.slots, peer.linked) }))
    .sort((a, b) => b.students - a.students || String(a.course.course_code).localeCompare(String(b.course.course_code)));
  return { status: '', peers, usable: true };
}
function inspectorPeerMarkup(peer, most) {
  const course = peer.course;
  const name = courseDisplayName(course.course_name) || course.course_code;
  const placed = course.day && course.day !== 'OVERFLOW';
  const when = placed ? examLocation(course) : INSPECTOR_TEXT.relation.unscheduled;
  const relation = ['same-period', 'same-day', 'adjacent-day', 'linked'].includes(peer.relation) ? INSPECTOR_TEXT.relation[peer.relation] : '';
  const share = Math.max(4, Math.round((peer.students / most) * 100));
  const label = INSPECTOR_TEXT.peer(course.course_code, name, peer.students, when, relation);
  return safeHtml`<li><button type="button" class="et-peer is-${peer.relation}" data-inspector-peer="${course.course_code}" aria-label="${label}" title="${label}"><bdi dir="ltr" class="et-peer-code">${course.course_code}</bdi><span class="et-peer-bar" data-share="${share}" aria-hidden="true"></span><span class="et-peer-count">${peer.students.toLocaleString('en-US')}</span><span class="et-peer-when"><bdi>${when}</bdi>${relation && placed ? safeHtml`${IS_AR ? '، ' : ', '}<span class="et-peer-relation">${relation}</span>` : ''}</span></button></li>`;
}
const INSPECTOR_PEERS_SHOWN = 5;
const INSPECTOR_TIMES_SHOWN = 4;
// The panel's short lists open whole from a word that says how many there are.
function inspectorMore(id, total, shown, all, word = INSPECTOR_TEXT.all(total)) {
  const more = $(id);
  more.hidden = total <= shown;
  more.textContent = all ? INSPECTOR_TEXT.fewer : word;
  more.setAttribute('aria-expanded', String(all));
}
function renderInspectorShared(entry) {
  const { status, peers, usable } = inspectorPeers(entry);
  const list = $('examInspectorShared');
  $('examInspectorSharedBoard').hidden = !peers.length;
  $('examInspectorSharedCount').textContent = peers.length || '';
  inspectorMore('examInspectorSharedMore', peers.length, INSPECTOR_PEERS_SHOWN, _inspectorSharedAll, INSPECTOR_TEXT.showAll);
  if (!usable || !peers.length) {
    $('examInspectorSharedStatus').textContent = status || INSPECTOR_TEXT.noShared;
    list.replaceChildren();
    list.hidden = true;
    return;
  }
  const clashes = peers.filter(peer => peer.relation === 'same-period').length;
  const sameDay = peers.filter(peer => peer.relation === 'same-day').length;
  $('examInspectorSharedStatus').textContent = [clashes ? INSPECTOR_TEXT.sameTime(clashes) : '', sameDay ? INSPECTOR_TEXT.sameDay(sameDay) : ''].filter(Boolean).join(IS_AR ? '، ' : ', ');
  const shown = _inspectorSharedAll ? peers : peers.slice(0, INSPECTOR_PEERS_SHOWN);
  const focusedPeer = document.activeElement?.closest?.('#examInspectorShared [data-inspector-peer]')?.dataset.inspectorPeer;
  list.innerHTML = shown.map(peer => inspectorPeerMarkup(peer, peers[0].students)).join('');
  list.querySelectorAll('.et-peer-bar').forEach(bar => bar.style.setProperty('--et-share', `${bar.dataset.share}%`));
  list.hidden = false;
  if (focusedPeer) [...list.querySelectorAll('[data-inspector-peer]')].find(button => button.dataset.inspectorPeer === focusedPeer)?.focus({ preventScroll: true });
}

function renderInspectorRooms(entry) {
  const rooms = inspectorRooms(entry)
    .slice().sort((a, b) => String(a.building || '').localeCompare(String(b.building || '')) || String(a.room_code).localeCompare(String(b.room_code)));
  const placed = entry.day !== 'OVERFLOW';
  const status = !placed ? INSPECTOR_TEXT.roomsUnplaced
    : _currentResultData?.assign_rooms === false ? INSPECTOR_TEXT.roomsWithout
      : !rooms.length ? INSPECTOR_TEXT.roomsNone
        : hasCurrentEvaluation() ? '' : INSPECTOR_TEXT.roomsStale;
  $('examInspectorRoomsStatus').textContent = status;
  $('examInspectorRoomsStatus').hidden = !status;
  const list = $('examInspectorRoomList');
  list.innerHTML = (placed ? rooms : []).map(room => {
    const sections = (Array.isArray(room.merged_from) && room.merged_from.length ? room.merged_from : [room.section]).filter(Boolean).join(' + ');
    return safeHtml`<li><bdi dir="ltr" class="et-inspector-room-code">${room.room_code}</bdi><span class="et-inspector-room-section"><bdi dir="ltr">${sections}</bdi></span><span class="et-inspector-room-seats">${INSPECTOR_TEXT.roomSeats(countText(Number(room.student_count) || 0), countText(Number(room.room_capacity) || 0))}</span></li>`;
  }).join('');
  list.hidden = !list.children.length;
}

// The other times. A pinned or locked exam asks for nothing: the panel says
// why it stays. Otherwise the list follows the board: a change to it drops
// the list at once and asks again a moment later.
function resetInspectorRanking() {
  clearTimeout(_inspectorRank.timer);
  _inspectorRank.timer = null;
  _inspectorRank.controller?.abort();
  _inspectorRank.controller = null;
  _inspectorRank.seq++;
  _inspectorRank.code = null;
  _inspectorRank.signature = null;
  _inspectorRank.data = null;
  _inspectorOptions = [];
}
function showInspectorTimes(status, { error = false } = {}) {
  $('examInspectorTimesStatus').textContent = status;
  $('examInspectorTimesStatus').classList.toggle('is-error', error);
  _inspectorOptions = [];
  $('examInspectorTimesMore').hidden = true;
  $('examInspectorTimes').replaceChildren();
  $('examInspectorTimes').hidden = true;
  $('examInspectorWorseList').replaceChildren();
  $('examInspectorWorse').hidden = true;
  $('examInspectorWorse').open = false;
}
function inspectorRankRefusal(entry) {
  const place = lockedPlaceOf(entry.course_code);
  if (place) return LOCK_TEXT.lockedOut(entry.course_code, place.day, place.period);
  if (groupPin(entry.course_code)) return MOVE_TEXT.pinned();
  if (needsExamSourceRebuild()) return MOVE_TEXT.sourceReview();
  return '';
}
function syncInspectorRanking(entry) {
  const refusal = inspectorRankRefusal(entry);
  // Said under the buttons, a reason is not said again where the times would be.
  $('examInspectorTimesHeading').closest('section').hidden = Boolean(refusal) && refusal === $('examInspectorActionNote').textContent;
  if (refusal) {
    resetInspectorRanking();
    showInspectorTimes(refusal);
    return;
  }
  const signature = editorSignature();
  // Asked for, or answered, for this exam on this board: nothing to do.
  if (_inspectorRank.code === entry.course_code && _inspectorRank.signature === signature) return;
  const opening = _inspectorRank.code !== entry.course_code;
  resetInspectorRanking();
  _inspectorRank.code = entry.course_code;
  _inspectorRank.signature = signature;
  showInspectorTimes(MOVE_TEXT.loading());
  // A new exam is asked about at once; a board that changed waits a moment, so
  // a run of edits sends one request.
  const ask = () => {
    _inspectorRank.timer = null;
    // The builder is at work and the board may change under it: ask once it is done.
    if (_builderBusy) _inspectorRank.timer = setTimeout(ask, INSPECTOR_RANK_DELAY);
    else loadInspectorRanking(entry.course_code, signature);
  };
  if (opening) ask();
  else _inspectorRank.timer = setTimeout(ask, INSPECTOR_RANK_DELAY);
}
async function loadInspectorRanking(code, signature) {
  const seq = _inspectorRank.seq;
  const current = () => seq === _inspectorRank.seq && inspectorIsOpen() && _inspectorCode === code && signature === editorSignature();
  const entry = inspectorEntry(code);
  // The Move dialog's request, built quietly: a problem is said here, in the
  // panel, and the setup is left as it is.
  const { value: payload, problem } = entry ? buildQuietly(() => moveSuggestPayload(entry)) : { value: null, problem: '' };
  if (!current()) return;
  if (!payload) {
    showInspectorTimes(MOVE_TEXT.failed(needsExamSourceRebuild() ? MOVE_TEXT.sourceReview() : (problem || T.reqFailed)), { error: true });
    return;
  }
  const controller = new AbortController();
  _inspectorRank.controller = controller;
  try {
    const data = await requestMoveOptions(code, payload, { signal: controller.signal });
    if (!current()) return;
    _inspectorRank.data = data;
    renderInspectorTimes(code, data);
  } catch (err) {
    if (!current() || err?.name === 'AbortError') return;
    showInspectorTimes(MOVE_TEXT.failed(moveOptionsFailure(err)), { error: true });
  } finally {
    if (_inspectorRank.controller === controller) _inspectorRank.controller = null;
  }
}
// A time: what it means for the students in one word, Move, and under them what
// else would change.
function inspectorTimeMarkup(code, option, index) {
  const verdict = ['better', 'same', 'worse'].includes(option.verdict) ? option.verdict : 'worse';
  const when = placeSaid(option.day, option.period);
  const clash = (option.clashes_with || []).length > 0;
  const word = verdict === 'same' && !clash ? INSPECTOR_TEXT.noClash : clash && verdict !== 'better' ? INSPECTOR_TEXT.clash : MOVE_TEXT.verdict[verdict];
  const changed = MOVE_TEXT.levels.some(level => Number(option.changes?.[level])) || clash || (option.same_day_with || []).length > 0;
  return safeHtml`<li class="et-time is-${verdict}${clash ? ' is-clash' : ''}"><bdi class="et-time-when" title="${option.period}">${when}</bdi><span class="et-time-word">${word}</span><button type="button" class="btn btn-sm btn-outline-secondary" data-inspector-option="${index}" aria-label="${INSPECTOR_TEXT.moveTo(code, when, word)}">${INSPECTOR_TEXT.move}</button>${changed ? moveChangeMarkup(option) : ''}</li>`;
}
function renderInspectorTimes(code, data) {
  const { options, keep, worse } = rankedMoveOptions(code, data);
  showInspectorTimes(!options.length ? MOVE_TEXT.noOther() : keep.length ? '' : MOVE_TEXT.noneAsGood());
  _inspectorOptions = options;
  const row = option => inspectorTimeMarkup(code, option, options.indexOf(option));
  $('examInspectorTimes').innerHTML = (_inspectorTimesAll ? keep : keep.slice(0, INSPECTOR_TIMES_SHOWN)).map(row).join('');
  $('examInspectorTimes').hidden = !keep.length;
  inspectorMore('examInspectorTimesMore', keep.length, INSPECTOR_TIMES_SHOWN, _inspectorTimesAll);
  $('examInspectorWorseList').innerHTML = worse.map(row).join('');
  $('examInspectorWorseSummary').textContent = MOVE_TEXT.worse(worse.length);
  $('examInspectorWorse').hidden = !worse.length;
  // Nothing as good: the least harmful times are what there is to choose from.
  $('examInspectorWorse').open = Boolean(worse.length) && !keep.length;
  markOpenExam();
}
// The answer the panel holds for this exam on the board as it is now, if any.
function inspectorRanking(code) {
  return _inspectorRank.code === code && _inspectorRank.data && _inspectorRank.signature === editorSignature() ? _inspectorRank.data : null;
}

$('examInspectorClose')?.addEventListener('click', () => closeExamInspector());
$('examInspector')?.addEventListener('keydown', event => {
  if (event.key !== 'Escape' || event.defaultPrevented) return;
  event.preventDefault();
  closeExamInspector();
});
$('examInspector')?.addEventListener('click', event => {
  if (_builderBusy) return;
  const code = _inspectorCode;
  if (!code) return;
  const time = event.target.closest('[data-inspector-option]');
  if (time) {
    const option = _inspectorOptions[Number(time.dataset.inspectorOption)];
    if (!option) return;
    // The move a drag would make, in one Undo step. The board shows where the
    // exam went, and the keyboard goes to its new time in the panel.
    if (moveExamCourse(code, option.day, option.period) !== true) return;
    const chip = examCardFor(code);
    if (chip) revealExamChip(chip);
    if (inspectorIsOpen()) $('examInspectorWhen').focus({ preventScroll: true });
    return;
  }
  const peer = event.target.closest('[data-inspector-peer]');
  if (peer) {
    if (!openExamInspector(peer.dataset.inspectorPeer)) return;
    const chip = examCardFor(peer.dataset.inspectorPeer);
    if (chip) revealExamChip(chip);
    return;
  }
  const button = event.target.closest('button');
  if (!button || button.getAttribute('aria-disabled') === 'true') return;
  if (button.id === 'examInspectorMove') openExamMoveDialog(code, { from: button });
  else if (button.id === 'examInspectorPin') toggleExamPin(code);
  else if (button.id === 'examInspectorRoster') window.ExamRosterDrawer?.open(button.dataset.rosterExam, button);
  else if (button.id === 'examInspectorSharedMore') {
    _inspectorSharedAll = !_inspectorSharedAll;
    renderExamInspector();
  } else if (button.id === 'examInspectorTimesMore') {
    _inspectorTimesAll = !_inspectorTimesAll;
    const ranked = inspectorRanking(code);
    if (ranked) renderInspectorTimes(code, ranked);
  } else if (button.id === 'examInspectorSharedBoard') {
    const entry = inspectorEntry(code);
    examReview?.focusCourse(entry?.course_identity || code);
    const chip = examCardFor(code);
    if (chip) revealExamChip(chip);
  }
});

// Clear all pins
$('clearPins').addEventListener('click', (e) => {
  e.preventDefault();
  clearCoursePins();
});

/* ── Linked exams: the builder section, the alignment dialog and the board ── */
// A link is courses the committee examines as one exam: always the same day
// and period, moved, pinned and sent to the Overflow slot together. Each
// course keeps its own card, sections and student lists; the board draws the
// members of a link as one group. The server refuses any request that would
// split a link, so every edit here keeps the members together.
const AR_LINK_COURSES = { one: 'ربط مقرر واحد', two: 'ربط مقررين', few: 'ربط {n} مقررات', many: 'ربط {n} مقرراً', other: 'ربط {n} مقرر' };
const AR_LINKED_EXAMS = { one: 'اختبار مرتبط واحد', two: 'اختباران مرتبطان', few: '{n} اختبارات مرتبطة', many: '{n} اختباراً مرتبطاً', other: '{n} اختبار مرتبط' };
// Whole sentences per plural form, so the adjective and the verb agree with the count.
const AR_LINK_CLASH_WARNING = {
  one: 'طالب واحد مسجل في مقررين مرتبطين: يؤدي ورقتين في وقت واحد (تعارض اختبار مرتبط).',
  two: 'طالبان مسجلان في مقررين مرتبطين: يؤدي كلٌّ منهما ورقتين في وقت واحد (تعارض اختبار مرتبط).',
  few: '{n} طلاب مسجلون في مقررين مرتبطين: يؤدي كلٌّ منهم ورقتين في وقت واحد (تعارض اختبار مرتبط).',
  many: '{n} طالباً مسجلاً في مقررين مرتبطين: يؤدي كلٌّ منهم ورقتين في وقت واحد (تعارض اختبار مرتبط).',
  other: '{n} طالب مسجل في مقررين مرتبطين: يؤدي كلٌّ منهم ورقتين في وقت واحد (تعارض اختبار مرتبط).',
};
const AR_LINK_CLASH_REPAIR = {
  one: 'طالب واحد مسجل في مقررين مرتبطين، فيؤدي ورقتين في وقت واحد.',
  two: 'طالبان مسجلان في مقررين مرتبطين، فيؤديان ورقتين في وقت واحد.',
  few: '{n} طلاب مسجلون في مقررين مرتبطين، فيؤدون ورقتين في وقت واحد.',
  many: '{n} طالباً مسجلاً في مقررين مرتبطين، فيؤدون ورقتين في وقت واحد.',
  other: '{n} طالب مسجل في مقررين مرتبطين، فيؤدون ورقتين في وقت واحد.',
};
const AR_MIXED_LINKS = { one: 'ربط واحد يجمع', two: 'ربطان يجمعان', few: '{n} روابط تجمع', many: '{n} ربطاً تجمع', other: '{n} ربط تجمع' };
const AR_ONLINE_LINKED = { one: 'مقرر مرتبط واحد يُدرَّس', two: 'مقرران مرتبطان يُدرَّسان', few: '{n} مقررات مرتبطة تُدرَّس', many: '{n} مقرراً مرتبطاً يُدرَّس', other: '{n} مقرر مرتبط يُدرَّس' };
const LINK_TEXT = {
  chooseCourse: IS_AR ? 'اختر مقرراً لإضافته' : 'Choose a course to add',
  link: IS_AR ? 'ربط المقررات' : 'Link courses',
  linkN: n => (IS_AR ? arabicCount(n, AR_LINK_COURSES) : `Link ${n} courses`),
  unlink: IS_AR ? 'إلغاء الربط' : 'Unlink',
  removePending: IS_AR ? 'إزالة من الربط الجديد' : 'Remove from the new link',
  empty: IS_AR ? 'لا توجد اختبارات مرتبطة. يُجدول كل مقرر محدد بمفرده.' : 'No linked exams. Each selected course is scheduled on its own.',
  ready: IS_AR ? 'تُعقد المقررات المرتبطة دائماً في اليوم والفترة نفسيهما، وتُنقل وتُثبَّت معاً.' : 'Linked courses always sit at the same day and period, and move and pin together.',
  addAnother: IS_AR ? 'أضف مقرراً آخر على الأقل للربط.' : 'Add at least one more course to link.',
  // Names the button as it reads with `n` courses chosen.
  readyToLink: n => (IS_AR ? `انقر «${LINK_TEXT.linkN(n)}» لتُختبر هذه المقررات اختباراً واحداً.` : `Select ${LINK_TEXT.linkN(n)} to examine these courses as one exam.`),
  needsReview: IS_AR ? 'راجع الاختبارات المرتبطة المعلّمة قبل المتابعة.' : 'Resolve the highlighted linked exams before continuing.',
  needsCourses: IS_AR ? 'حمّل المقررات للتحقق من الاختبارات المرتبطة.' : 'Load courses to check the linked exams.',
  tooFew: IS_AR ? 'يحتاج الاختبار المرتبط إلى مقررين على الأقل.' : 'A linked exam needs at least two courses.',
  unavailable: IS_AR ? 'مقرر مرتبط غير موجود ضمن الفلاتر الحالية. أعد تحميله أو ألغِ الربط.' : 'A linked course is unavailable in the current filters. Reload it or unlink.',
  notSelected: IS_AR ? 'أعد تحديد المقررات المرتبطة أو ألغِ ربطها.' : 'Reselect the linked courses or unlink them.',
  pinsDisagree: IS_AR ? 'المقررات المرتبطة مثبتة في مواعيد مختلفة. ثبّتها في موعد واحد أو ألغِ تثبيتها.' : 'The linked courses are pinned to different times. Pin them to one time, or unpin them.',
  split: IS_AR ? 'تُعقد المقررات المرتبطة في مواعيد مختلفة. انقلها معاً أو ألغِ ربطها.' : 'The linked courses sit at different times. Move them together, or unlink them.',
  pinnedApart: codes => (IS_AR
    ? `المقررات ${codes.join('، ')} مثبتة في مواعيد مختلفة. ألغِ تثبيت أحدها أو ثبّتها في موعد واحد قبل ربطها.`
    : `${codes.join(', ')} are pinned to different times. Unpin one, or pin them to one time, before linking them.`),
  linked: codes => (IS_AR ? `تم ربط ${codes.join('، ')}.` : `Linked ${codes.join(', ')}.`),
  unlinked: codes => (IS_AR ? `أُلغي ربط ${codes.join('، ')}.` : `Unlinked ${codes.join(', ')}.`),
  fixed: IS_AR ? 'موعد ثابت' : 'Fixed time',
  atBuild: IS_AR ? 'يُحدد عند البناء' : 'Chosen when you build',
  lastChecked: IS_AR ? 'آخر تحقق: ' : 'Last checked: ',
};
// The server's refusals, by code: [English, Arabic].
const LINK_REFUSALS = {
  linked_exams_invalid: ['This link could not be read. Unlink it and link the courses again.', 'تعذرت قراءة هذا الربط. ألغِ الربط ثم اربط المقررات من جديد.'],
  linked_exams_too_few_members: ['A linked exam needs at least two courses.', 'يحتاج الاختبار المرتبط إلى مقررين على الأقل.'],
  linked_exams_course_repeated: ['A course can be in only one linked exam.', 'لا يمكن أن يكون المقرر في أكثر من اختبار مرتبط واحد.'],
  linked_exams_course_not_selected: ['A linked course is not selected for this timetable. Reselect it or unlink it.', 'مقرر مرتبط غير محدد لهذا الجدول. أعد تحديده أو ألغِ الربط.'],
  linked_exams_pins_disagree: ['Linked courses are pinned to different times. Pin them to one time, or unpin them.', 'المقررات المرتبطة مثبتة في مواعيد مختلفة. ثبّتها في موعد واحد أو ألغِ تثبيتها.'],
  linked_exams_split: ['Linked courses must sit at the same day and period. Move them together, then check again.', 'يجب أن تُعقد المقررات المرتبطة في اليوم والفترة نفسيهما. انقلها معاً ثم تحقق مجدداً.'],
};

// Why the server refused a locked day or period: the page words every refusal
// itself, then names the cell and the exams the server named. The lock buttons
// come next; until then only a refusal of a request can mention a lock.
const LOCK_REFUSALS = {
  exam_locks_invalid: ['This lock could not be read. Unlock it, then lock the day or period again.', 'تعذرت قراءة هذا القفل. ألغِ القفل ثم اقفل اليوم أو الفترة من جديد.'],
  exam_locks_outside_timetable: ['A locked day or period is not in this timetable any more. Unlock it, or add the day and period back.', 'يوم أو فترة مقفلة لم تعد في هذا الجدول. ألغِ القفل، أو أعد إضافة اليوم والفترة.'],
  exam_locks_repeated: ['This day or period is locked twice.', 'هذا اليوم أو هذه الفترة مقفلة مرتين.'],
  exam_locks_source_required: ['A lock keeps a saved timetable as it is. Load the saved timetable, then lock it.', 'يُبقي القفل الجدول المحفوظ كما هو. حمّل الجدول المحفوظ ثم اقفله.'],
  exam_locks_source_incomplete: ['This saved timetable has no complete rooms for its locked exams. Check changes, then Save changes, to assign its rooms again. Then lock it.', 'لا تتوفر في هذا الجدول المحفوظ قاعات كاملة للاختبارات المقفلة. افحص التغييرات ثم احفظها لإعادة توزيع قاعاته، ثم اقفله.'],
  exam_locks_scope_changed: ['The locked days were saved for other programs or sections. Choose the saved programs and sections, or unlock the days.', 'حُفظت الأيام المقفلة لبرامج أو شعب أخرى. اختر البرامج والشعب المحفوظة، أو ألغِ قفل الأيام.'],
  exam_locks_term_changed: ["These locks are of a saved timetable of another term. Take them out of the new timetable's list; the saved timetable keeps its own.", 'هذه الأقفال لجدول محفوظ من فصل آخر. أزلها من قائمة الجدول الجديد؛ يحتفظ الجدول المحفوظ بأقفاله.'],
  exam_locks_course_not_selected: ['An exam of a locked day or period is not selected for this timetable. Select it again, or unlock it.', 'اختبار في يوم أو فترة مقفلة غير محدد لهذا الجدول. أعد تحديده، أو ألغِ القفل.'],
  exam_locks_link_outside: ['A locked exam is linked to an exam outside its locked period. Unlock it, or unlink the courses.', 'اختبار مقفل مرتبط باختبار خارج فترته المقفلة. ألغِ القفل، أو ألغِ ربط المقررات.'],
  exam_locks_link_room_shared: ['These linked courses share a room in a locked period. Unlock it before unlinking them.', 'تتشارك هذه المقررات المرتبطة قاعة في فترة مقفلة. ألغِ القفل قبل إلغاء ربطها.'],
  exam_locks_pinned_elsewhere: ['This exam is in a locked period. Unlock it to pin the exam elsewhere.', 'هذا الاختبار في فترة مقفلة. ألغِ القفل لتثبيته في موعد آخر.'],
  exam_locks_pin_in_locked_cell: ['An exam cannot be pinned to a locked period. Unlock it first.', 'لا يمكن تثبيت اختبار في فترة مقفلة. ألغِ القفل أولاً.'],
  exam_locks_moved_out: ['This exam is in a locked period. Unlock it to move the exam.', 'هذا الاختبار في فترة مقفلة. ألغِ القفل لنقل الاختبار.'],
  exam_locks_moved_in: ['An exam cannot be placed in a locked period. Unlock it first.', 'لا يمكن وضع اختبار في فترة مقفلة. ألغِ القفل أولاً.'],
  exam_locks_cell_unsaved: ['This day or period has unsaved changes. Save the timetable, then lock it.', 'في هذا اليوم أو هذه الفترة تغييرات غير محفوظة. احفظ الجدول ثم اقفله.'],
};

function examLocksRefusal(data) {
  const message = (LOCK_REFUSALS[data.code] || LOCK_REFUSALS.exam_locks_invalid)[IS_AR ? 1 : 0];
  const cell = data.cell && typeof data.cell === 'object'
    ? [data.cell.day, data.cell.period].filter(part => typeof part === 'string' && part).join(' ')
    : '';
  const courses = Array.isArray(data.courses) ? data.courses.map(String).filter(Boolean).join(', ') : '';
  // Day labels, periods and course codes read left to right inside Arabic.
  const named = [cell, courses].filter(Boolean).map(text => (IS_AR ? isolateLtr(text) : text));
  const error = new Error(named.length ? `${message} (${named.join(IS_AR ? '، ' : '; ')})` : message);
  error.examRequestKind = 'exam-locks';
  error.examLockCode = data.code;
  return error;
}

// Order-free: the server saves links in code order, the page in the order made.
function linkSignatureOf(links) {
  return JSON.stringify((Array.isArray(links) ? links : [])
    .map(link => JSON.stringify((link?.members || []).map(member => String(member?.course_identity || '')).sort()))
    .sort());
}
function linkSignature() {
  return linkSignatureOf(_linkedExams);
}

// What a notice in the section was said of: the links, the courses chosen and
// the pins. Once any of them changes, it no longer describes the page.
function linkNoticeKey() {
  const pins = Object.entries(_pinnedCourses).map(([identity, pin]) => [identity, pin.day, pin.period]).sort();
  return JSON.stringify([linkSignature(), _pendingLinkMembers, pins]);
}
function sayLinkNotice(text, error = false) {
  _linkNotice = { text, error, key: linkNoticeKey() };
}

// Links made or undone since the save, each once: `saved` says it was the
// saved run's (and is undone now), else it is new.
function linkChangesSinceSave() {
  if (!_savedResultData) return [];
  const savedEntries = new Map((_savedResultData.schedule || []).map(entry => [entry.course_identity || entry.course_code, entry]));
  const saved = new Map();
  for (const link of Array.isArray(_savedResultData.linked_exams) ? _savedResultData.linked_exams : []) {
    const members = (Array.isArray(link?.members) ? link.members : []).map(member => {
      const identity = String(member?.course_identity || '');
      const entry = currentExamByIdentity(identity) || savedEntries.get(identity);
      return { course_identity: identity, course_code: entry?.course_code || String(member?.course_code || identity), course_name: entry?.course_name || '' };
    }).filter(member => member.course_identity);
    if (members.length) saved.set(linkSignatureOf([{ members }]), members);
  }
  const current = new Map(_linkedExams.map(link => [linkSignatureOf([link]), link.members]));
  return [
    ...[...current].filter(([key]) => !saved.has(key)).map(([key, members]) => ({ key, members, saved: false })),
    ...[...saved].filter(([key]) => !current.has(key)).map(([key, members]) => ({ key, members, saved: true })),
  ];
}

// What a request carries: identity is the authority, the code a courtesy.
function linkPayload() {
  return _linkedExams.map(link => ({
    members: link.members.map(({ course_identity, course_code }) => ({ course_identity, course_code })),
  }));
}

function scheduleEntryFor(code) {
  return _currentResultData?.schedule?.find(entry => entry.course_code === code) || null;
}

function courseForIdentity(identity) {
  return Object.values(_courseMetadata).find(course => pinIdentity(course) === identity)
    || _currentResultData?.schedule?.find(entry => (entry.course_identity || entry.course_code) === identity) || null;
}

function identityOfCode(code) {
  const course = _courseMetadata[code] || scheduleEntryFor(code);
  return course ? pinIdentity(course) : code;
}

function linkForIdentity(identity) {
  return _linkedExams.find(link => link.members.some(member => member.course_identity === identity)) || null;
}

// The identities pinned, unpinned or moved together with `identity`.
function linkIdentities(identity) {
  const link = linkForIdentity(identity);
  return link ? link.members.map(member => member.course_identity) : [identity];
}

// The codes that move and pin as one with `code`: its link's, or itself.
function linkedCodes(code) {
  const link = linkForIdentity(identityOfCode(code));
  return link ? link.members.map(member => member.course_code) : [code];
}

// A link is pinned when any member is: it cannot move without all of them.
function groupPin(code) {
  for (const member of linkedCodes(code)) {
    const pin = pinForCourse(member);
    if (pin) return pin;
  }
  return null;
}

// Each linked code to its link's codes, for one render of the board.
function linkedCodeIndex() {
  const index = new Map();
  for (const link of _linkedExams) {
    const codes = link.members.map(member => member.course_code);
    for (const code of codes) index.set(code, codes);
  }
  return index;
}

// The mark of a linked exam on its card, with the courses it sits with.
function linkLabelMarkup(partners) {
  if (!partners.length) return '';
  const said = IS_AR ? 'اختبار مرتبط مع' : 'Linked exam, with';
  const comma = IS_AR ? '، ' : ', ';
  return safeHtml`<span class="et-sign et-link-label" title="${said} ${partners.join(comma)}">${uiIcon('link', 12)}<span class="visually-hidden">${said} ${partners.map((code, index) => safeHtml`${index ? comma : ''}<bdi dir="ltr">${code}</bdi>`)}</span></span>`;
}

function linkGroupLabel(codes) {
  return (IS_AR ? 'اختبار مرتبط: ' : 'Linked exam: ') + codes.join(IS_AR ? '، ' : ', ');
}

function restoreLinksFromRun(data) {
  const entries = new Map((data.schedule || []).map(entry => [entry.course_identity || entry.course_code, entry]));
  _linkedExams = (Array.isArray(data.linked_exams) ? data.linked_exams : []).map(link => ({
    members: (Array.isArray(link?.members) ? link.members : []).map(member => {
      const identity = String(member?.course_identity || '');
      const entry = entries.get(identity);
      return { course_identity: identity, course_code: entry?.course_code || String(member?.course_code || identity), course_name: entry?.course_name || '' };
    }).filter(member => member.course_identity),
  })).filter(link => link.members.length);
  _pendingLinkMembers = [];
  _linkError = null;
  _linkNotice = null;
}

// Display codes are renumbered with the population; identities are not.
function reconcileLinksWithCourses() {
  const byIdentity = new Map(Object.values(_courseMetadata).map(course => [pinIdentity(course), course]));
  for (const link of _linkedExams) {
    for (const member of link.members) {
      const course = byIdentity.get(member.course_identity);
      if (course) {
        member.course_code = course.course_code;
        member.course_name = course.course_name || '';
      }
    }
  }
  _pendingLinkMembers = _pendingLinkMembers.filter(identity => byIdentity.has(identity));
}

const linkPlaceKey = entry => (!entry ? '' : entry.day === 'OVERFLOW' ? 'OVERFLOW' : JSON.stringify([entry.day, entry.period]));

// Why a link cannot go to the server as it stands, or ''.
function linkProblem(link, context) {
  if (!_coursesLoaded) return LINK_TEXT.needsCourses;
  if (link.members.length < 2) return LINK_TEXT.tooFew;
  for (const member of link.members) {
    const course = _courseMetadata[member.course_code];
    if (!course || pinIdentity(course) !== member.course_identity) return LINK_TEXT.unavailable;
    if (!context.selected.has(member.course_code)) return LINK_TEXT.notSelected;
  }
  const pinTimes = new Set(link.members.map(member => pinForCourse(member.course_code)).filter(Boolean)
    .map(pin => JSON.stringify([pin.day, pin.period])));
  if (pinTimes.size > 1) return LINK_TEXT.pinsDisagree;
  if (_currentResultData?.schedule?.length
    && new Set(link.members.map(member => linkPlaceKey(scheduleEntryFor(member.course_code)))).size > 1) return LINK_TEXT.split;
  return '';
}

function validatedLinkPayload() {
  const context = pinContext();
  if (_linkedExams.some(link => linkProblem(link, context))) {
    renderLinkEditor();
    return inputError(LINK_TEXT.needsReview, $('examLinkRows').querySelector('.et-link-invalid [data-link-remove]') || $('examLinkCourse'));
  }
  return linkPayload();
}

// A refusal from the server, worded for the registrar and kept for its row.
function linkedExamsRefusal(code, field) {
  const match = /^linked_exams\[(\d+)\](?:\.members\[(\d+)\])?/.exec(String(field || ''));
  const link = match ? _linkedExams[Number(match[1])] : null;
  const message = (LINK_REFUSALS[code] || LINK_REFUSALS.linked_exams_invalid)[IS_AR ? 1 : 0];
  const codes = link ? link.members.map(member => member.course_code).join(' + ') : '';
  const error = new Error(codes ? (IS_AR ? `الاختبار المرتبط ${codes}: ${message}` : `Linked exam ${codes}: ${message}`) : message);
  error.examRequestKind = 'linked-exams';
  error.examLinkIndex = link ? Number(match[1]) : null;
  error.examLinkMember = link && match[2] !== undefined ? Number(match[2]) : null;
  error.examLinkMessage = message;
  return error;
}

function recordLinkError(error) {
  _linkError = { signature: linkSignature(), index: error.examLinkIndex, member: error.examLinkMember, message: error.examLinkMessage };
  _linkNotice = null;
  renderLinkEditor();
}

function reviewLinkedExams() {
  if (_builderBusy) return;
  showExamView('setup');
  renderLinkEditor();
  const target = $('examLinkRows').querySelector('.et-link-invalid [data-link-remove]');
  if (target) target.focus({ preventScroll: true });
  else {
    $('examLinkHeading').setAttribute('tabindex', '-1');
    $('examLinkHeading').focus({ preventScroll: true });
  }
  $('examLinkEditor').scrollIntoView({ block: 'center', behavior: 'smooth' });
}

function linkWarnings(counts) {
  const items = [];
  const students = Number(counts?.students_in_two_linked_courses) || 0;
  const mixed = Number(counts?.mixed_credit_links) || 0;
  const online = Number(counts?.online_courses) || 0;
  if (students) {
    items.push(IS_AR
      ? arabicCount(students, AR_LINK_CLASH_WARNING)
      : `${students} student${students === 1 ? ' is' : 's are'} registered in two linked courses: each sits two papers at one time (a linked-exam clash).`);
  }
  if (mixed) {
    items.push(IS_AR
      ? `${arabicCount(mixed, AR_MIXED_LINKS)} مقررات بساعات معتمدة مختلفة.`
      : `${mixed} link${mixed === 1 ? ' joins' : 's join'} courses with different credit hours.`);
  }
  if (online) {
    items.push(IS_AR
      ? `${arabicCount(online, AR_ONLINE_LINKED)} عن بُعد.`
      : `${online} linked course${online === 1 ? ' is' : 's are'} taught online.`);
  }
  return items;
}

// What the last check or build counted about the links: never a reason to
// refuse a save, and labelled as the last check's while edits are unchecked.
function currentLinkWarnings() {
  const counts = _currentResultData?.qa?.linked_exams;
  if (!_linkedExams.length || !counts) return [];
  const previous = hasCurrentEvaluation() ? '' : LINK_TEXT.lastChecked;
  return linkWarnings(counts).map(text => previous + text);
}

function renderLinkWarnings() {
  const warnings = currentLinkWarnings();
  const html = warnings.map(text => `<li>${escapeAttr(text)}</li>`).join('');
  if ($('examLinkWarningList').innerHTML !== html) $('examLinkWarningList').innerHTML = html;
  $('examLinkWarnings').hidden = !warnings.length;
}

function updateLinkBar() {
  const bar = $('linkBar');
  if (!bar) return;
  const count = _linkedExams.length;
  bar.classList.toggle('d-none', !count || !_currentResultData);
  $('linkCount').textContent = IS_AR ? arabicCount(count, AR_LINKED_EXAMS) : `${count} linked exam${count === 1 ? '' : 's'}`;
  const warnings = currentLinkWarnings().join(' ');
  if ($('linkBarWarnings').textContent !== warnings) $('linkBarWarnings').textContent = warnings;
}

function linkPlaceMarkup(entry) {
  return entry ? safeHtml`<bdi>${examLocation(entry)}</bdi>` : '–';
}

function linkTimeMarkup(link) {
  const pin = link.members.map(member => pinForCourse(member.course_code)).find(Boolean);
  if (pin) return safeHtml`${linkPlaceMarkup(pin)} <small>${LINK_TEXT.fixed}</small>`;
  const entry = link.members.map(member => scheduleEntryFor(member.course_code)).find(Boolean);
  return entry ? linkPlaceMarkup(entry) : safeHtml`<small>${LINK_TEXT.atBuild}</small>`;
}

let _linkRowsMarkup = '';
let _linkPendingMarkup = '';
function renderLinkEditor() {
  scheduleSetupRender();
  const editor = $('examLinkEditor');
  if (!editor) return;
  editor.classList.toggle('d-none', !_coursesLoaded && !_linkedExams.length);
  if (_linkError && _linkError.signature !== linkSignature()) _linkError = null;
  const context = pinContext();
  const linked = new Set(_linkedExams.flatMap(link => link.members.map(member => member.course_identity)));
  const selectedCourses = Object.values(_courseMetadata).filter(course => context.selected.has(course.course_code));
  const selectedIdentities = new Set(selectedCourses.map(pinIdentity));
  _pendingLinkMembers = _pendingLinkMembers.filter(identity => !linked.has(identity) && selectedIdentities.has(identity));
  if (_linkNotice && _linkNotice.key !== linkNoticeKey()) _linkNotice = null;
  const choices = selectedCourses
    .filter(course => !linked.has(pinIdentity(course)) && !_pendingLinkMembers.includes(pinIdentity(course)))
    .sort((a, b) => a.course_code.localeCompare(b.course_code, 'en', { numeric: true }))
    .map(course => [course.course_code, `${course.course_code} — ${courseDisplayName(course.course_name) || course.course_code}`, pinIdentity(course)]);
  pinOptions('examLinkCourse', choices, LINK_TEXT.chooseCourse);
  // Kept usable when every course is linked or chosen: it then says so, and
  // the search a registrar is typing in never goes disabled under them.
  $('examLinkCourse').disabled = !_coursesLoaded;
  linkCoursePicker.sync();

  const pendingHtml = String(safeHtml`${_pendingLinkMembers.map(identity => {
    const course = courseForIdentity(identity);
    const code = course?.course_code || identity;
    const label = `${LINK_TEXT.removePending}: ${code} — ${courseDisplayName(course?.course_name) || code}`;
    return safeHtml`<li class="et-link-chip" data-link-pending="${identity}"><bdi dir="ltr" class="et-course-code">${code}</bdi><span class="et-course-name">${courseDisplayName(course?.course_name)}</span><button type="button" class="et-link-chip-remove" data-link-pending-remove="${identity}" aria-label="${label}" title="${label}">${uiIcon('close', 13)}</button></li>`;
  })}`);
  if (pendingHtml !== _linkPendingMarkup) {
    $('examLinkPending').innerHTML = pendingHtml;
    _linkPendingMarkup = pendingHtml;
  }
  $('examLinkPending').hidden = !_pendingLinkMembers.length;
  const apply = $('applyExamLink');
  apply.disabled = !_coursesLoaded || _pendingLinkMembers.length < 2;
  apply.textContent = _pendingLinkMembers.length >= 2 ? LINK_TEXT.linkN(_pendingLinkMembers.length) : LINK_TEXT.link;

  $('examLinkTable').classList.toggle('d-none', !_linkedExams.length);
  let invalid = false;
  const rowsHtml = String(safeHtml`${_linkedExams.map((link, index) => {
    const refused = _linkError?.index === index ? _linkError : null;
    const problem = refused?.message || linkProblem(link, context);
    invalid ||= Boolean(problem);
    const codes = link.members.map(member => member.course_code).join(IS_AR ? '، ' : ', ');
    return safeHtml`<tr class="${problem ? 'et-link-invalid' : ''}" data-link-index="${index}"><td>${link.members.map((member, position) => safeHtml`<span class="et-held et-link-member${refused?.member === position ? ' is-invalid' : ''}"><bdi dir="ltr" class="et-course-code">${member.course_code}</bdi><span class="et-course-name">${courseDisplayName(member.course_name)}</span></span>`)}${problem ? safeHtml`<small class="et-link-problem">${problem}</small>` : ''}</td>
      <td class="et-held-time">${linkTimeMarkup(link)}</td><td class="et-held-acts"><button type="button" class="btn btn-sm btn-ghost" data-link-remove="${index}" aria-label="${LINK_TEXT.unlink}: ${codes}">${LINK_TEXT.unlink}</button></td></tr>`;
  })}`);
  if (rowsHtml !== _linkRowsMarkup) {
    // Rebuilt only when it changed, so a focused Unlink is not dropped.
    const focused = document.activeElement?.closest?.('[data-link-remove]')?.dataset.linkRemove;
    $('examLinkRows').innerHTML = rowsHtml;
    _linkRowsMarkup = rowsHtml;
    if (focused !== undefined) $('examLinkRows').querySelector(`[data-link-remove="${focused}"]`)?.focus({ preventScroll: true });
  }
  renderLinkWarnings();

  let text = '', error = false;
  // The refusal of the click just made, then any problem with the links as
  // they stand: a success message never covers either.
  if (_linkNotice?.error) ({ text, error } = _linkNotice);
  else if (invalid) { text = LINK_TEXT.needsReview; error = true; }
  else if (_linkError) { text = _linkError.message; error = true; }
  else if (_linkNotice) text = _linkNotice.text;
  else if (_pendingLinkMembers.length === 1) text = LINK_TEXT.addAnother;
  else if (_pendingLinkMembers.length > 1) text = LINK_TEXT.readyToLink(_pendingLinkMembers.length);
  else text = _linkedExams.length ? LINK_TEXT.ready : LINK_TEXT.empty;
  if ($('examLinkNotice').textContent !== text) $('examLinkNotice').textContent = text;
  // Seen where no row says it: the refusal of a press, or what a link still needs.
  const seen = error ? Boolean(_linkNotice?.error) || !invalid : _pendingLinkMembers.length === 1;
  $('examLinkNotice').classList.toggle('is-problem', error);
  $('examLinkNotice').classList.toggle('visually-hidden', !seen);
}

// How the chosen courses come to share one time. On a board they may sit
// apart: the registrar then chooses among their current times, unless one is
// pinned - its time is the only one. Courses pinned to two times cannot link.
function linkAlignment(identities) {
  const codes = identities.map(identity => courseForIdentity(identity)?.course_code || identity);
  const pins = codes.map(code => [code, pinForCourse(code)]).filter(([, pin]) => pin);
  const pinTimes = [...new Map(pins.map(([, pin]) => [JSON.stringify([pin.day, pin.period]), pin])).values()];
  if (pinTimes.length > 1) return { error: LINK_TEXT.pinnedApart(pins.map(([code]) => code)) };
  const pin = pinTimes[0] || null;
  if (!_currentResultData?.schedule?.length) return { place: pin ? { day: pin.day, period: pin.period } : null };
  const entries = codes.map(scheduleEntryFor);
  if (pin) {
    const at = entry => entry && entry.day === pin.day && entry.period === pin.period;
    if (entries.every(at)) return { place: null };
    return { options: [{ day: pin.day, period: pin.period, codes: codes.filter((code, index) => at(entries[index])) }], preferred: 0, pinned: pins.map(([code]) => code) };
  }
  const placed = codes.map((code, index) => ({ code, entry: entries[index] })).filter(({ entry }) => entry && entry.day !== 'OVERFLOW');
  if (!placed.length) return { place: null };
  const options = [];
  for (const { code, entry } of [...placed].sort((a, b) => a.entry.slot_index - b.entry.slot_index)) {
    const option = options.find(item => item.day === entry.day && item.period === entry.period);
    if (option) option.codes.push(code);
    else options.push({ day: entry.day, period: entry.period, codes: [code] });
  }
  if (options.length === 1 && placed.length === entries.length) return { place: null };
  // The largest course's time first, as the server prefers it; lowest code on a tie.
  const size = code => Number(_courseMetadata[code]?.enrolled_count ?? scheduleEntryFor(code)?.enrolled_count) || 0;
  const leader = [...placed].sort((a, b) => (size(b.code) - size(a.code)) || a.code.localeCompare(b.code, 'en', { numeric: true }))[0];
  return { options, preferred: options.findIndex(option => option.codes.includes(leader.code)) };
}

// One Undo step: the link, its members moved to `place`, and - when one of
// them is pinned - every member pinned at that time, as the link is.
function linkCourses(identities, place) {
  const members = identities.map(identity => {
    const course = courseForIdentity(identity);
    return { course_identity: identity, course_code: course?.course_code || identity, course_name: course?.course_name || '' };
  });
  const pin = members.map(member => pinForCourse(member.course_code)).find(Boolean);
  return runManualCommand(() => {
    _linkedExams.push({ members });
    for (const member of members) {
      if (pin && _courseMetadata[member.course_code]) {
        _pinnedCourses[member.course_identity] = { course_code: member.course_code, course_identity: member.course_identity, course_name: member.course_name, day: pin.day, day_identity: pin.day_identity, period: pin.period };
      }
      if (place && _currentResultData) updateCurrentScheduleMove(member.course_code, place.day, place.period);
    }
  });
}

function finishLink(identities, place) {
  const codes = identities.map(identity => courseForIdentity(identity)?.course_code || identity);
  if (!linkCourses(identities, place)) return false;
  _pendingLinkMembers = [];
  sayLinkNotice(LINK_TEXT.linked(codes));
  renderLinkEditor();
  $('examLinkCourseSearch').focus({ preventScroll: true });
  linkCoursePicker.close();
  return true;
}

function openLinkDialog(identities, plan) {
  _linkDialog = { identities, options: plan.options };
  const codes = identities.map(identity => courseForIdentity(identity)?.course_code || identity);
  const inList = items => items.map((code, index) => safeHtml`${index ? (IS_AR ? '، ' : ', ') : ''}<bdi dir="ltr">${code}</bdi>`);
  $('examLinkDialogHelp').innerHTML = String(plan.pinned
    ? (IS_AR
      ? safeHtml`${inList(plan.pinned)} مثبّت، لذا تأخذ الاختبارات المرتبطة موعده وتُنقل البقية إليه.`
      : safeHtml`${inList(plan.pinned)} ${plan.pinned.length === 1 ? 'is' : 'are'} pinned, so the linked exams take that time and the others move to it.`)
    : safeHtml`${IS_AR
      ? 'تُعقد هذه المقررات الآن في مواعيد مختلفة. اختر الموعد الذي ستشترك فيه، فتُنقل البقية إليه. يمكنك التراجع عن ذلك.'
      : 'These courses sit at different times now. Choose the time they will share; the others move to it. Undo reverses it.'}`);
  // Where a course sits now is said at that time; the others are named over the times.
  const elsewhere = codes.filter(code => !plan.options.some(option => option.codes.includes(code)));
  $('examLinkDialogMembers').innerHTML = String(safeHtml`${elsewhere.map(code => safeHtml`<li><bdi dir="ltr" class="et-course-code">${code}</bdi> <span>${linkPlaceMarkup(scheduleEntryFor(code))}</span></li>`)}`);
  $('examLinkDialogMembers').hidden = !elsewhere.length;
  $('examLinkOptions').innerHTML = String(safeHtml`${plan.options.map((option, index) => safeHtml`<label><input type="radio" name="examLinkOption" value="${index}"${index === plan.preferred ? ' checked' : ''}><span><bdi>${placeSaid(option.day, option.period)}</bdi>${!option.codes.length ? ''
    : IS_AR ? safeHtml`<small>الموعد الحالي لـ${inList(option.codes)}</small>`
      : safeHtml`<small>where ${inList(option.codes)} ${option.codes.length === 1 ? 'sits' : 'sit'} now</small>`}</span></label>`)}`);
  const dialog = $('examLinkDialog');
  if (dialog.showModal) dialog.showModal();
  else dialog.setAttribute('open', '');
  ($('examLinkOptions').querySelector('input:checked') || $('examLinkOptions').querySelector('input'))?.focus();
}

function closeLinkDialog({ restoreFocus = false } = {}) {
  const dialog = $('examLinkDialog');
  if (dialog?.close) dialog.close();
  else dialog?.removeAttribute('open');
  _linkDialog = null;
  if (restoreFocus) ($('applyExamLink').disabled ? $('examLinkCourseSearch') : $('applyExamLink')).focus({ preventScroll: true });
}

$('examLinkCourse').addEventListener('change', () => {
  linkCoursePicker.selected();
  const course = _courseMetadata[$('examLinkCourse').value];
  if (course && !_pendingLinkMembers.includes(pinIdentity(course))) {
    _pendingLinkMembers.push(pinIdentity(course));
    _linkNotice = null;
  }
  $('examLinkCourse').value = '';
  renderLinkEditor();
});
$('examLinkPending').addEventListener('click', event => {
  const remove = event.target.closest('[data-link-pending-remove]');
  if (!remove || _builderBusy) return;
  const index = _pendingLinkMembers.indexOf(remove.dataset.linkPendingRemove);
  _pendingLinkMembers = _pendingLinkMembers.filter(identity => identity !== remove.dataset.linkPendingRemove);
  _linkNotice = null;
  renderLinkEditor();
  const buttons = [...$('examLinkPending').querySelectorAll('[data-link-pending-remove]')];
  (buttons[Math.min(index, buttons.length - 1)] || $('examLinkCourseSearch')).focus({ preventScroll: true });
});
$('applyExamLink').addEventListener('click', () => {
  if (_builderBusy) return;
  const identities = [..._pendingLinkMembers];
  if (!_coursesLoaded || identities.length < 2) return inputError(LINK_TEXT.addAnother, $('examLinkCourse'));
  const plan = linkAlignment(identities);
  const lockedMember = identities.map(identity => courseForIdentity(identity)?.course_code).filter(Boolean)
    .map(code => [code, lockedPlaceOf(code)]).find(([, place]) => place);
  if (!plan.error && lockedMember) {
    const [code, place] = lockedMember;
    const together = identities.every(identity => {
      const entry = currentExamByIdentity(identity);
      return entry && entry.day === place.day && entry.period === place.period;
    });
    // Two courses already in one locked cell may link: nothing moves.
    if (!together) plan.error = LOCK_TEXT.linkLocked(code, place.day, place.period);
  }
  if (plan.error) {
    // Said beside the button, which keeps focus: focusing the course search
    // would open its list over the reason.
    sayLinkNotice(plan.error, true);
    renderLinkEditor();
    $('applyExamLink').focus({ preventScroll: true });
    return null;
  }
  if (plan.options?.length) return openLinkDialog(identities, plan);
  return finishLink(identities, plan.place);
});
$('examLinkRows').addEventListener('click', event => {
  const remove = event.target.closest('[data-link-remove]');
  if (!remove || _builderBusy) return;
  const index = Number(remove.dataset.linkRemove);
  const link = _linkedExams[index];
  if (!link) return;
  const codes = link.members.map(member => member.course_code);
  if (linkSharesLockedRoom(link)) {
    sayLinkNotice(LOCK_REFUSALS.exam_locks_link_room_shared[IS_AR ? 1 : 0], true);
    renderLinkEditor();
    remove.focus({ preventScroll: true });
    return;
  }
  if (!runManualCommand(() => { _linkedExams.splice(index, 1); })) return;
  sayLinkNotice(LINK_TEXT.unlinked(codes));
  renderLinkEditor();
  const buttons = [...$('examLinkRows').querySelectorAll('[data-link-remove]')];
  (buttons[Math.min(index, buttons.length - 1)] || $('examLinkCourseSearch')).focus({ preventScroll: true });
});
// Linked courses whose saved room is shared inside a locked cell: unlinking
// them would leave that saved room double booked (the server refuses it too).
function linkSharesLockedRoom(link) {
  if (!_savedResultData || !_examLocks.length) return false;
  const saved = new Map((_savedResultData.schedule || []).map(entry => [entry.course_identity || entry.course_code, entry]));
  const savedCodes = new Set(link.members.map(member => saved.get(member.course_identity)?.course_code).filter(Boolean));
  return link.members.some(member => {
    const entry = saved.get(member.course_identity);
    if (!entry || !lockedPlaceOf(member.course_code)) return false;
    return (entry.rooms || []).some(room => (room?.room_shared_with || []).some(partner => savedCodes.has(String(partner)) && String(partner) !== entry.course_code));
  });
}

$('confirmExamLink')?.addEventListener('click', () => {
  if (!_linkDialog || _builderBusy) return;
  const chosen = $('examLinkOptions').querySelector('input:checked');
  if (!chosen) {
    $('examLinkOptions').querySelector('input')?.focus();
    return;
  }
  const option = _linkDialog.options[Number(chosen.value)];
  const identities = _linkDialog.identities;
  closeLinkDialog();
  finishLink(identities, { day: option.day, period: option.period });
});
$('cancelExamLink')?.addEventListener('click', () => closeLinkDialog({ restoreFocus: true }));
$('examLinkDialog')?.addEventListener('cancel', event => { event.preventDefault(); closeLinkDialog({ restoreFocus: true }); });

/* ── Locked days and periods: the board's lock buttons, the rules they keep, the report ── */
// A locked day or period is closed: no exam moves into or out of it, its rooms
// and invigilators stay exactly as saved, and its exams still count for their
// students. The server keeps every one of those rules; the page refuses what
// it can see before sending anything, and says why. Lock state is placed by
// day and period, never by course code: codes renumber when the population does.
const AR_LOCK_CHANGES = {
  one: 'تغيير واحد في الأقفال لم يُحفظ',
  two: 'تغييران في الأقفال لم يُحفظا',
  few: '{n} تغييرات في الأقفال لم تُحفظ',
  many: '{n} تغييراً في الأقفال لم يُحفظ',
  other: '{n} تغيير في الأقفال لم يُحفظ',
};
const AR_LOCKED_CELLS = { one: 'فترة مقفلة واحدة', two: 'فترتان مقفلتان', few: '{n} فترات مقفلة', many: '{n} فترةً مقفلة', other: '{n} فترة مقفلة' };
// The same, as the object of a verb: "يُبقي البناء فترتين مقفلتين".
const AR_LOCKED_CELLS_KEPT = { one: 'فترة مقفلة واحدة', two: 'فترتين مقفلتين', few: '{n} فترات مقفلة', many: '{n} فترةً مقفلة', other: '{n} فترة مقفلة' };
const AR_LOCK_ISSUES = { one: 'مشكلة واحدة', two: 'مشكلتان', few: '{n} مشكلات', many: '{n} مشكلةً', other: '{n} مشكلة' };
const AR_STUDENTS_SIT = { one: 'طالب واحد يؤدي', two: 'طالبان يؤديان', few: '{n} طلاب يؤدون', many: '{n} طالباً يؤدون', other: '{n} طالب يؤدون' };
const AR_STUDENT_COUNT = { one: 'طالب واحد', two: 'طالبان', few: '{n} طلاب', many: '{n} طالباً', other: '{n} طالب' };

// A day, or a day and a time, inside a sentence.
function lockWhereText(day, period) {
  const text = placeSaid(day, period);
  return IS_AR ? isolate(text) : text;
}
function lockCode(code) { return IS_AR ? isolateLtr(String(code)) : String(code); }
function lockCodes(codes) { return (codes || []).map(lockCode).join(IS_AR ? '، ' : ', '); }
function lockPlural(count, one, many) { return `${count} ${count === 1 ? one : many}`; }

const LOCK_TEXT = {
  locked: IS_AR ? 'مقفل' : 'Locked',
  lockDayName: day => (IS_AR ? `قفل اليوم: ${lockWhereText(day)}` : `Lock the day: ${lockWhereText(day)}`),
  lockPeriodName: (day, period) => (IS_AR ? `قفل الفترة: ${lockWhereText(day, period)}` : `Lock the period: ${lockWhereText(day, period)}`),
  lockColumnName: period => (IS_AR ? `قفل الفترة ${lockWhereText(period)} في كل الأيام` : `Lock period ${period} on every day`),
  unlockColumnHint: period => (IS_AR ? `${lockWhereText(period)} مقفلة في كل الأيام. انقر لإلغاء قفلها في كل الأيام.` : `${period} is locked on every day. Press to unlock it on every day.`),
  columnLocked: period => (IS_AR ? `${lockWhereText(period)} مقفلة في كل الأيام` : `${period} is locked on every day`),
  unlockDayHint: day => (IS_AR ? `${lockWhereText(day)} مقفل. انقر لإلغاء قفله.` : `${lockWhereText(day)} is locked. Press to unlock it.`),
  unlockPeriodHint: (day, period) => (IS_AR ? `${lockWhereText(day, period)} مقفلة. انقر لإلغاء قفلها.` : `${lockWhereText(day, period)} is locked. Press to unlock it.`),
  unlockPeriodOfDayHint: (day, period) => (IS_AR
    ? `${lockWhereText(day, period)} مقفلة مع يومها. انقر لإلغاء قفل هذه الفترة وحدها؛ تبقى بقية فترات ${lockWhereText(day)} مقفلة.`
    : `${lockWhereText(day, period)} is locked with its day. Press to unlock this period only; the rest of ${lockWhereText(day)} stays locked.`),
  dayLocked: day => (IS_AR ? `${lockWhereText(day)} مقفل` : `${lockWhereText(day)} is locked`),
  lockedIn: (day, period) => (IS_AR ? `${lockWhereText(day, period)} مقفلة. ألغِ قفلها أولاً.` : `${lockWhereText(day, period)} is locked. Unlock it first.`),
  lockedOut: (code, day, period) => (IS_AR
    ? `${lockCode(code)} في فترة مقفلة (${lockWhereText(day, period)}). ألغِ قفلها أولاً.`
    : `${code} is in a locked period (${lockWhereText(day, period)}). Unlock it first.`),
  unsaved: (day, period) => (IS_AR
    ? `احفظ تغييراتك أولاً: في ${lockWhereText(day, period)} تغييرات لم تُحفظ بعد. احفظ الجدول ثم اقفلها.`
    : `Save your changes first: ${lockWhereText(day, period)} has changes that are not saved yet. Save the timetable, then lock it.`),
  noRooms: IS_AR
    ? 'حُفظ هذا الجدول دون قاعات، والقفل يُبقي القاعات المحفوظة. ستُوزَّع القاعات عند «فحص التغييرات» ثم «حفظ التغييرات»؛ اقفل بعد ذلك.'
    : 'This timetable was saved without rooms, and a lock keeps the saved rooms. Rooms will be assigned when you Check changes, then Save changes; lock it after that.',
  roomsPending: IS_AR
    ? 'ستُوزَّع القاعات عند «فحص التغييرات» ثم «حفظ التغييرات»، ثم يمكنك قفل الأيام والفترات.'
    : 'Rooms will be assigned when you Check changes, then Save changes. Lock days and periods after that.',
  unsavedChanges: count => (IS_AR
    ? `${arabicCount(count, AR_LOCK_CHANGES)}. انقر «فحص التغييرات» ثم «حفظ التغييرات».`
    : `${lockPlural(count, 'lock change', 'lock changes')} not saved. Check changes, then Save changes.`),
  saveLocksFirst: action => (IS_AR
    ? `تغييرات الأقفال لم تُحفظ بعد. انقر «فحص التغييرات» ثم «حفظ التغييرات»، ثم استخدم «${action}».`
    : `Lock changes are not saved yet. Check changes, then Save changes, then use ${action}.`),
  reviewBeforeSave: IS_AR
    ? 'افحص تغييرات الأقفال قبل الحفظ: انقر «فحص التغييرات» ثم «حفظ التغييرات».'
    : 'Review the lock changes before saving: Check changes, then Save changes.',
  reviewLabel: IS_AR ? 'تغييرات الأقفال تحتاج فحصاً' : 'Lock changes need a Check',
  reviewBanner: IS_AR
    ? 'تغيّر ما يُبقيه الحفظ. انقر «فحص التغييرات» لمراجعة الفترات المقفلة، ثم «حفظ التغييرات».'
    : 'Locks change what Save keeps. Click Check changes to review the locked periods, then Save changes.',
  comparisonPaused: IS_AR ? 'المقارنة متوقفة: تغيّرت الأقفال' : 'Comparison paused: locks changed',
  outside: (day, period) => (IS_AR
    ? `${lockWhereText(day, period)} لم يعد ضمن إعدادات الجدول. ألغِ القفل، أو أعد الإعدادات.`
    : `${lockWhereText(day, period)} is not in the timetable settings any more. Unlock it, or change the settings back.`),
  notSelected: (code, day, period) => (IS_AR
    ? `${lockCode(code)}، في فترة مقفلة (${lockWhereText(day, period)})، غير محدد لهذا الجدول. أعد تحديده، أو ألغِ القفل.`
    : `${code}, in a locked period (${lockWhereText(day, period)}), is not selected for this timetable. Select it again, or unlock it.`),
  wholeDay: IS_AR ? 'اليوم كاملاً' : 'whole day',
  introLoaded: IS_AR
    ? 'لا يدخل أي اختبار إلى يوم أو فترة مقفلة ولا يخرج منها، وتبقى قاعاتها ومراقبوها كما حُفظت. يعمل البناء والتحسين والإصلاح حولها.'
    : 'Nothing moves into or out of a locked day or period, and its rooms and invigilators stay as saved. Build, Optimize and Fix work around it.',
  introBuild: label => (IS_AR
    ? `يُبقي البناء هذه كما حُفظت في «${isolate(label)}» بقاعاتها، ويعيد بناء ما عداها حولها. ألغِ قفل أيٍّ منها ليتمكن البناء من تغييره.`
    : `Build keeps these exactly as saved in “${label}”, rooms included, and rebuilds everything else around them. Unlock one to let Build change it.`),
  stay: (label, term) => (IS_AR
    ? `يحتفظ «${isolate(label)}» بأقفاله: الجدول الجديد للفصل ${isolateLtr(term)}.`
    : `“${label}” keeps its locks: the new timetable is of term ${term}.`),
  unlock: IS_AR ? 'إلغاء القفل' : 'Unlock',
  unlockName: (day, period) => (IS_AR ? `إلغاء قفل ${lockWhereText(day, period)}` : `Unlock ${lockWhereText(day, period)}`),
  exams: count => (IS_AR ? arabicCount(count, AR_DAY_EXAMS) : lockPlural(count, 'exam', 'exams')),
  needsReview: IS_AR ? 'راجع الأقفال المعلّمة قبل المتابعة.' : 'Resolve the highlighted locks before continuing.',
  buildKeeps: (cells, exams) => (IS_AR
    ? `يُبقي البناء ${arabicCount(cells, AR_LOCKED_CELLS_KEPT)} (تضم ${arabicCount(exams, AR_EXAMS)}) ويعيد بناء كل ما عداها حولها.`
    : `Build keeps ${lockPlural(cells, 'locked period', 'locked periods')} (${lockPlural(exams, 'exam', 'exams')}) and rebuilds everything else around them.`),
  buildTitle: IS_AR ? 'البناء حول الفترات المقفلة؟' : 'Build around the locked periods?',
  buildHow: IS_AR
    ? 'لتسمح للبناء بتغيير فترة مقفلة، ألغِ قفلها أولاً في «المقفل».'
    : 'To let Build change a locked period, unlock it first under Locked.',
  buildConfirm: IS_AR ? 'بناء' : 'Build',
  cancel: IS_AR ? 'إلغاء' : 'Cancel',
  barCount: (cells, exams) => (IS_AR
    ? `${arabicCount(cells, AR_LOCKED_CELLS)}، ${arabicCount(exams, AR_DAY_EXAMS)}`
    : `${lockPlural(cells, 'locked period', 'locked periods')}, ${lockPlural(exams, 'exam', 'exams')}`),
  barIssues: count => (IS_AR
    ? (count ? `${arabicCount(count, AR_LOCK_ISSUES)} في الفترات المقفلة` : 'لا مشكلات في الفترات المقفلة')
    : (count ? `${lockPlural(count, 'issue', 'issues')} in locked periods` : 'No issues in locked periods')),
  barUnchecked: IS_AR ? 'افحص التغييرات لمعرفة حال الفترات المقفلة.' : 'Check changes to report on the locked periods.',
  lastChecked: IS_AR ? 'آخر تحقق: ' : 'Last checked: ',
  drillTitle: IS_AR ? 'الفترات المقفلة' : 'Locked periods',
  drillNote: IS_AR ? 'الاختبار المقفل لا يُنقل. ألغِ القفل للإصلاح.' : 'Locked exams are not moved. Unlock to fix.',
  capacityNote: IS_AR
    ? 'المقاعد المحفوظة تتجاوز سعة الاختبار الحالية: وُزِّعت قاعات هذا الجدول قبل أن تعتمد القاعات سعة الاختبار. تبقى كما حُفظت ما دامت مقفلة.'
    : "Saved seats exceed today's exam capacity: this timetable was roomed before rooms used their exam capacity. They stay as saved while locked.",
  drillEmpty: IS_AR ? 'لا مشكلات في الفترات المقفلة.' : 'No issues in the locked periods.',
  drillHead: IS_AR ? ['المشكلة', 'الموعد', 'التفاصيل'] : ['Issue', 'Time', 'Details'],
  rowLock: IS_AR ? 'مقفل، فلم يُنقل. ألغِ القفل للإصلاح.' : 'Locked, so not moved. Unlock to fix.',
  fixKept: count => (IS_AR
    ? `بقيت الاختبارات في الفترات المقفلة في مواضعها (${arabicCount(count, AR_DAY_EXAMS)}).`
    : `${lockPlural(count, 'exam', 'exams')} in locked periods ${count === 1 ? 'was' : 'were'} not moved.`),
  fixLockedRemain: count => (IS_AR
    ? `${arabicCount(count, AR_REMAINING)} بين اختبارات مقفلة فقط، ولم تُنقل. ألغِ القفل لإصلاحها.`
    : `${lockPlural(count, 'rule break is', 'rule breaks are')} among locked exams only, which were not moved. Unlock to fix.`),
  linkLocked: (code, day, period) => (IS_AR
    ? `${lockCode(code)} في فترة مقفلة (${lockWhereText(day, period)})، فلا يُنقل أي مقرر إليها أو منها لربطه. ألغِ القفل أولاً.`
    : `${code} is in a locked period (${lockWhereText(day, period)}): no course can move into or out of it to link. Unlock it first.`),
  changesGroup: IS_AR ? 'الأيام والفترات المقفلة' : 'Locked days and periods',
  lockedState: locked => (locked ? (IS_AR ? 'مقفل' : 'Locked') : (IS_AR ? 'غير مقفل' : 'Not locked')),
  summary: count => (IS_AR ? `، ${count} مقفل` : `, ${count} locked`),
};

// Each kind the server reports inside a locked cell: its name and its sentence.
const LOCK_ISSUE_ORDER = ['clash', 'bucket_day', 'registrations_changed', 'unassigned', 'room_unavailable', 'room_over_capacity', 'room_cohort_changed', 'double_booking'];
const LOCK_ISSUE = {
  clash: {
    label: IS_AR ? 'تعارض طلاب' : 'Student clash',
    detail: issue => {
      const count = Number(issue.student_count) || 0;
      return IS_AR
        ? `${arabicCount(count, AR_STUDENTS_SIT)} ${lockCodes(issue.courses)} في الوقت نفسه.`
        : `${lockPlural(count, 'student sits', 'students sit')} ${lockCodes(issue.courses)} at the same time.`;
    },
  },
  bucket_day: {
    label: IS_AR ? 'فصل دراسي واحد في يوم واحد' : 'Same study term, same day',
    detail: issue => (IS_AR
      ? `${lockCode(issue.program || '')}، الفصل الدراسي ${issue.programme_term ?? ''}: ${lockCodes(issue.courses)} في اليوم نفسه.`
      : `${issue.program || ''}, study term ${issue.programme_term ?? ''}: ${lockCodes(issue.courses)} on the same day.`),
  },
  registrations_changed: {
    label: IS_AR ? 'تغيّرت التسجيلات' : 'Registrations changed',
    detail: issue => {
      const who = `${lockCode(issue.course_code || '')} ${lockCode(issue.section || '')} (${studentGroupLabel(issue.gender)})`;
      const saved = Number(issue.saved_count) || 0;
      const live = Number(issue.live_count) || 0;
      const change = issue.change;
      if (IS_AR) {
        if (change === 'new') return `${who}: مجموعة جديدة منذ الحفظ (${arabicCount(live, AR_STUDENT_COUNT)}) دون قاعة محفوظة.`;
        if (change === 'gone') return `${who}: لم تعد موجودة منذ الحفظ، وتبقى مقاعدها المحفوظة (${saved}) محجوزة.`;
        if (change === 'swapped') return `${who}: العدد نفسه (${live}) بطلاب مختلفين.`;
        return `${who}: تغيّر عدد الطلاب من ${saved} إلى ${live}${live > saved ? '؛ لا مقاعد محفوظة للطلاب الجدد' : ''}.`;
      }
      if (change === 'new') return `${who}: a new group since the save (${lockPlural(live, 'student', 'students')}), with no saved room.`;
      if (change === 'gone') return `${who}: gone since the save; its ${saved} saved seats stay booked.`;
      if (change === 'swapped') return `${who}: the same ${live} seats, different students.`;
      return `${who}: ${saved} → ${live} students${live > saved ? '; the new students have no saved seat' : ''}.`;
    },
  },
  unassigned: {
    label: IS_AR ? 'طلاب دون قاعة' : 'Students without a room',
    detail: issue => {
      const count = Number(issue.student_count) || 0;
      return IS_AR
        ? `${lockCode(issue.course_code || '')} ${lockCode(issue.section || '')}: ${arabicCount(count, AR_STUDENT_COUNT)} دون قاعة.`
        : `${issue.course_code || ''} ${issue.section || ''}: ${lockPlural(count, 'student', 'students')} without a room.`;
    },
  },
  room_unavailable: {
    label: IS_AR ? 'قاعة لم تعد متاحة' : 'Room no longer available',
    detail: issue => (IS_AR
      ? `${lockCode(issue.room_code || '')} لم تعد ضمن قاعات الاختبار الحالية (${lockCodes(issue.courses)}).`
      : `${issue.room_code || ''} is not among today's exam rooms (${lockCodes(issue.courses)}).`),
  },
  room_over_capacity: {
    label: IS_AR ? 'تجاوز سعة الاختبار' : 'Over exam capacity',
    detail: issue => (IS_AR
      ? `${lockCode(issue.room_code || '')}: المقاعد المحفوظة ${Number(issue.seated) || 0}، وسعة الاختبار الحالية ${Number(issue.room_capacity) || 0}. المقاعد المحفوظة تتجاوز سعة الاختبار الحالية.`
      : `${issue.room_code || ''}: ${Number(issue.seated) || 0} saved seats, today's exam capacity ${Number(issue.room_capacity) || 0}. The saved seats exceed today's exam capacity.`),
  },
  room_cohort_changed: {
    label: IS_AR ? 'تغيّرت فئة طلاب القاعة' : 'Room student group changed',
    detail: issue => (IS_AR
      ? `حُفظت ${lockCode(issue.room_code || '')} لـ${studentGroupLabel(issue.saved_gender)}، وهي الآن لـ${studentGroupLabel(issue.gender)}.`
      : `${issue.room_code || ''} was saved for ${studentGroupLabel(issue.saved_gender)}; it now serves ${studentGroupLabel(issue.gender)}.`),
  },
  double_booking: {
    label: IS_AR ? 'قاعة محجوزة مرتين' : 'Room double booked',
    detail: issue => (IS_AR
      ? `${lockCode(issue.room_code || '')} محجوزة لـ${lockCodes(issue.courses)} في الوقت نفسه.`
      : `${issue.room_code || ''} holds ${lockCodes(issue.courses)} at the same time.`),
  },
};

function lockIcon(locked) {
  // The shared icon is a closed padlock; this is the same one, open.
  return locked ? uiIcon('lock', 14)
    : safeHtml`<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><rect width="18" height="11" x="3" y="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 9.6-2"/></svg>`;
}

function lockCellKey(day, period) { return JSON.stringify([String(day), String(period)]); }
function lockItemKey(item) { return JSON.stringify([String(item.day), item.period ? String(item.period) : '']); }

// A saved or sent list, read leniently: a day, or a day and one period.
function lockItems(raw) {
  return (Array.isArray(raw) ? raw : []).filter(item => item && typeof item.day === 'string' && item.day)
    .map(item => (typeof item.period === 'string' && item.period ? { day: item.day, period: item.period } : { day: item.day }));
}

function lockSignatureOf(items) {
  return JSON.stringify(lockItems(items).map(lockItemKey).sort());
}

function savedLocks() {
  return lockItems(_savedResultData?.exam_locks);
}

function restoreLocksFromRun(data) {
  const startDay = data?.slots?.[0]?.day || $('etStartDay').value;
  _examLocks = lockItems(data?.exam_locks).map(item => ({ ...item, day_identity: examDayIdentity(item.day, startDay) }));
}

// The days and periods of the board on screen, in its own order.
function boardDays() { return uniqueByOrder((_currentResultData?.slots || []).map(slot => slot.day)); }
function boardPeriods() { return uniqueByOrder((_currentResultData?.slots || []).map(slot => slot.period)); }

// In header order: a whole day before its periods, as the server saves them.
function sortLocks(items, days, periods) {
  const at = (list, value) => { const index = list.indexOf(value); return index < 0 ? list.length : index; };
  return [...items].sort((a, b) => (at(days, a.day) - at(days, b.day))
    || ((a.period ? at(periods, a.period) : -1) - (b.period ? at(periods, b.period) : -1)));
}

function lockPayload() {
  const days = _currentResultData ? boardDays() : generateDayLabels();
  const periods = _currentResultData ? boardPeriods() : readExamPeriods().periods;
  return sortLocks(_examLocks, days, periods).map(item => (item.period ? { day: item.day, period: item.period } : { day: item.day }));
}

function lockSets(items = _examLocks) {
  const days = new Set();
  const cells = new Set();
  for (const item of items) {
    if (item.period) cells.add(lockCellKey(item.day, item.period));
    else days.add(item.day);
  }
  return { days, cells };
}

function isCellLocked(day, period, sets = lockSets()) {
  return sets.days.has(day) || sets.cells.has(lockCellKey(day, period));
}

// Where a locked exam sits: on the board, or - before a Build - where the saved
// run it is kept from has it. Null for an exam in no locked cell.
function lockedPlaceOf(code, sets = lockSets()) {
  if (!_examLocks.length) return null;
  if (_currentResultData) {
    const entry = scheduleEntryFor(code);
    return entry && entry.day !== 'OVERFLOW' && isCellLocked(entry.day, entry.period, sets) ? entry : null;
  }
  const identity = identityOfCode(code);
  const entry = (_lockSource?.run?.schedule || []).find(item => (item.course_identity || item.course_code) === identity);
  return entry && entry.day !== 'OVERFLOW' && isCellLocked(entry.day, entry.period, sets) ? entry : null;
}

// Locks added or taken away since the save, each once: `saved` says it was the
// saved run's and is undone now.
function lockChangesSinceSave() {
  if (!_savedResultData) return [];
  const saved = new Map(savedLocks().map(item => [lockItemKey(item), item]));
  const current = new Map(_examLocks.map(item => [lockItemKey(item), item]));
  const changes = [
    ...[...current].filter(([key]) => !saved.has(key)).map(([, item]) => ({ day: item.day, period: item.period, saved: false })),
    ...[...saved].filter(([key]) => !current.has(key)).map(([, item]) => ({ day: item.day, period: item.period, saved: true })),
  ];
  return sortLocks(changes, boardDays(), boardPeriods());
}

// The exams in one cell of a schedule, by identity: what a lock would keep.
function cellIdentities(schedule, day, period) {
  return (schedule || []).filter(entry => entry.day === day && entry.period === period)
    .map(entry => entry.course_identity || entry.course_code).sort();
}

// Why a lock cannot be added here now, or ''. A lock keeps what the SAVED run
// holds, so a cell must match it; the server says the same (exam_locks_cell_unsaved).
function newLockProblem(day, period) {
  if (!_currentResultData || !_savedResultData) return LOCK_REFUSALS.exam_locks_source_required[IS_AR ? 1 : 0];
  for (const each of period ? [period] : boardPeriods()) {
    const now = cellIdentities(_currentResultData.schedule, day, each);
    const before = cellIdentities(_savedResultData.schedule, day, each);
    if (JSON.stringify(now) !== JSON.stringify(before)) return LOCK_TEXT.unsaved(day, each);
  }
  return '';
}

// Why moving `code` (with its link) to (day, period) would break a lock, or ''.
function lockMoveProblem(code, day, period) {
  if (!_examLocks.length) return '';
  const sets = lockSets();
  for (const member of linkedCodes(code)) {
    const place = lockedPlaceOf(member, sets);
    if (place) return LOCK_TEXT.lockedOut(member, place.day, place.period);
  }
  return isCellLocked(day, period, sets) ? LOCK_TEXT.lockedIn(day, period) : '';
}

// Why pinning `code` to (day, period) would pin into or out of a locked cell, or ''.
function lockPinProblem(code, day, period) {
  if (!_examLocks.length) return '';
  const sets = lockSets();
  let inside = true;
  for (const member of linkedCodes(code)) {
    const place = lockedPlaceOf(member, sets);
    if (place && (place.day !== day || place.period !== period)) return LOCK_TEXT.lockedOut(member, place.day, place.period);
    if (!place) inside = false;
  }
  return !inside && isCellLocked(day, period, sets) ? LOCK_TEXT.lockedIn(day, period) : '';
}

// A lock whose day or period the settings no longer have, by label and by day
// identity (a changed start day relabels the days), or ''.
function lockHeaderProblem(header) {
  for (const item of _examLocks) {
    const dayKept = header.days.some(day => day === item.day && examDayIdentity(day) === item.day_identity);
    if (!dayKept || (item.period && !header.periods.includes(item.period))) return LOCK_TEXT.outside(item.day, item.period);
  }
  return '';
}

// Said at the board, and in the setup's status line: a refusal made before any
// request. The board's alert keeps to the foot of the viewport while the board
// is in view, so a refusal far down the board is seen where it happened.
let _refusalReturnFocus = null;
function refuseLockedEdit(message) {
  if (_quietProblem !== null) {
    _quietProblem = message;
    return null;
  }
  const alert = $('examLockRefusal');
  if (alert && !$('etResults').classList.contains('d-none')) {
    $('examLockRefusalText').textContent = message;
    alert.hidden = false;
    // The control that was refused, for the keyboard to return to on Close.
    const active = document.activeElement;
    if (active !== $('examLockRefusalClose')) _refusalReturnFocus = active && $('etResults').contains(active) ? active : null;
  }
  setupSays(message, 'warning');
  return null;
}

function clearLockRefusal() {
  const alert = $('examLockRefusal');
  if (alert && !alert.hidden) {
    alert.hidden = true;
    $('examLockRefusalText').textContent = '';
  }
}
$('examLockRefusalClose')?.addEventListener('click', () => {
  // Closed from the keyboard: focus goes back to the refused control, or the
  // board - never to the top of the page.
  const refocus = document.activeElement === $('examLockRefusalClose');
  const back = _refusalReturnFocus?.isConnected ? _refusalReturnFocus : $('schedGrid');
  _refusalReturnFocus = null;
  clearLockRefusal();
  if (refocus) back?.focus({ preventScroll: true });
});

// Lock or unlock a whole day (no period) or one period. Locking one period of
// a locked day is not offered: its button unlocks just that period, and the
// day's other periods stay locked one by one.
function toggleLock(day, period) {
  if (_builderBusy || !CAN_EDIT_EXAM_TIMETABLE || !_currentResultData) return false;
  const sets = lockSets();
  const locking = period ? !isCellLocked(day, period, sets) : !sets.days.has(day);
  if (locking) {
    if (_savedResultData && _savedResultData.assign_rooms !== true) {
      // A lock keeps saved rooms; this run has none yet. Its next Check and
      // Save assign them - one Undo step - and the lock comes after that.
      runManualCommand(() => { _roomsForLocks = true; });
      refuseLockedEdit(LOCK_TEXT.noRooms);
      return false;
    }
    const problem = newLockProblem(day, period);
    if (problem) {
      refuseLockedEdit(problem);
      return false;
    }
  }
  const startDay = _currentResultData.slots?.[0]?.day;
  const identity = examDayIdentity(day, startDay);
  return runManualCommand(() => {
    if (!period) {
      _examLocks = _examLocks.filter(item => item.day !== day);
      if (locking) _examLocks.push({ day, day_identity: identity });
    } else if (locking) {
      _examLocks.push({ day, period, day_identity: identity });
    } else if (sets.days.has(day)) {
      _examLocks = _examLocks.filter(item => item.day !== day);
      for (const other of boardPeriods()) if (other !== period) _examLocks.push({ day, period: other, day_identity: identity });
    } else {
      _examLocks = _examLocks.filter(item => item.day !== day || item.period !== period);
    }
    _examLocks = sortLocks(_examLocks, boardDays(), boardPeriods());
  });
}

// A period is locked on every day when each of the board's days holds it
// locked, by its day's lock or its own.
function isColumnLocked(period, sets = lockSets()) {
  const days = boardDays();
  return days.length > 0 && days.every(day => isCellLocked(day, period, sets));
}

// Lock or unlock one period on every day, as one Undo step. Locking adds the
// period lock of each day not yet locked there, and needs each of those cells
// to match the saved run: one unsaved cell refuses the whole column, so a
// column is never half locked. Unlocking takes the period out of every day,
// keeping the other periods of a locked day locked (as toggleLock does).
function toggleColumnLock(period) {
  if (_builderBusy || !CAN_EDIT_EXAM_TIMETABLE || !_currentResultData) return false;
  const sets = lockSets();
  const days = boardDays();
  const locking = !isColumnLocked(period, sets);
  if (locking) {
    if (_savedResultData && _savedResultData.assign_rooms !== true) {
      runManualCommand(() => { _roomsForLocks = true; });
      refuseLockedEdit(LOCK_TEXT.noRooms);
      return false;
    }
    for (const day of days) {
      if (isCellLocked(day, period, sets)) continue;
      const problem = newLockProblem(day, period);
      if (problem) {
        refuseLockedEdit(problem);
        return false;
      }
    }
  }
  const startDay = _currentResultData.slots?.[0]?.day;
  return runManualCommand(() => {
    for (const day of days) {
      const identity = examDayIdentity(day, startDay);
      if (locking) {
        if (!isCellLocked(day, period, sets)) _examLocks.push({ day, period, day_identity: identity });
      } else if (sets.days.has(day)) {
        _examLocks = _examLocks.filter(item => item.day !== day);
        for (const other of boardPeriods()) if (other !== period) _examLocks.push({ day, period: other, day_identity: identity });
      } else {
        _examLocks = _examLocks.filter(item => item.day !== day || item.period !== period);
      }
    }
    _examLocks = sortLocks(_examLocks, boardDays(), boardPeriods());
  });
}

// What the board shows as locked: cells and the exams in them.
function boardLockFacts() {
  const sets = lockSets();
  let cells = 0;
  for (const day of boardDays()) for (const period of boardPeriods()) if (isCellLocked(day, period, sets)) cells += 1;
  const selected = _coursesLoaded ? new Set(getCheckedValues('courseList')) : null;
  const exams = (_currentResultData?.schedule || []).filter(entry => entry.day !== 'OVERFLOW'
    && (!selected || selected.has(entry.course_code)) && isCellLocked(entry.day, entry.period, sets)).length;
  return { cells, exams };
}

// Markup for a day's lock control in its header, and a period's in its cell.
// safeHtml escapes each value; the result goes into either layout's markup.
function dayLockMarkup(day, locked) {
  if (!CAN_EDIT_EXAM_TIMETABLE) {
    return locked ? safeHtml`<span class="et-lock-mark" role="img" aria-label="${LOCK_TEXT.dayLocked(day)}" title="${LOCK_TEXT.dayLocked(day)}">${lockIcon(true)}</span>` : '';
  }
  const name = LOCK_TEXT.lockDayName(day);
  return safeHtml`<button type="button" class="et-lock-toggle et-lock-day" data-lock-day="${day}" aria-pressed="${locked ? 'true' : 'false'}" aria-label="${name}" title="${locked ? LOCK_TEXT.unlockDayHint(day) : name}">${lockIcon(locked)}</button>`;
}

function cellLockMarkup(day, period, locked, dayLocked) {
  if (!CAN_EDIT_EXAM_TIMETABLE && !locked) return '';
  const said = locked ? safeHtml`<span class="et-lock-badge visually-hidden">${LOCK_TEXT.locked}</span>` : '';
  let control = safeHtml`<span class="et-lock-mark" aria-hidden="true">${lockIcon(true)}</span>`;
  if (CAN_EDIT_EXAM_TIMETABLE) {
    const name = LOCK_TEXT.lockPeriodName(day, period);
    const hint = !locked ? name : dayLocked ? LOCK_TEXT.unlockPeriodOfDayHint(day, period) : LOCK_TEXT.unlockPeriodHint(day, period);
    control = safeHtml`<button type="button" class="et-lock-toggle et-lock-period" data-lock-day="${day}" data-lock-period="${period}" aria-pressed="${locked ? 'true' : 'false'}" aria-label="${name}" title="${hint}">${lockIcon(locked)}</button>`;
  }
  return safeHtml`<span class="et-cell-lockbar">${said}${control}</span>`;
}

// A period's control in its header: locks it on every day. The week grids
// draw it in every week; `week` tells those copies apart, so focus comes back
// to the one pressed.
function columnLockMarkup(period, locked, week = '') {
  if (!CAN_EDIT_EXAM_TIMETABLE) {
    return locked ? safeHtml`<span class="et-lock-mark" role="img" aria-label="${LOCK_TEXT.columnLocked(period)}" title="${LOCK_TEXT.columnLocked(period)}">${lockIcon(true)}</span>` : '';
  }
  const name = LOCK_TEXT.lockColumnName(period);
  return safeHtml`<button type="button" class="et-lock-toggle et-lock-column" data-lock-column="${period}" data-lock-week="${week}" aria-pressed="${locked ? 'true' : 'false'}" aria-label="${name}" title="${locked ? LOCK_TEXT.unlockColumnHint(period) : name}">${lockIcon(locked)}</button>`;
}

// "N lock changes not saved", or that rooms come first.
function renderLockLine() {
  const line = $('examLockLine');
  if (!line) return;
  const changes = _currentResultData ? lockChangesSinceSave().length : 0;
  const text = changes ? LOCK_TEXT.unsavedChanges(changes) : (_roomsForLocks && _currentResultData ? LOCK_TEXT.roomsPending : '');
  if (line.textContent !== text) line.textContent = text;
  line.hidden = !text;
}

// The board's lock summary, with the last check's issue count and the way to them.
function renderLockBar() {
  const bar = $('lockBar');
  if (!bar) return;
  const shown = Boolean(_currentResultData && _examLocks.length);
  bar.classList.toggle('d-none', !shown);
  if (!shown) return;
  const { cells, exams } = boardLockFacts();
  const count = LOCK_TEXT.barCount(cells, exams);
  if ($('lockCount').textContent !== count) $('lockCount').textContent = count;
  const report = _currentResultData.qa?.exam_locks;
  const unchecked = !report || lockChangesSinceSave().length > 0 && !hasCurrentEvaluation();
  const issues = unchecked ? LOCK_TEXT.barUnchecked
    : `${hasCurrentEvaluation() ? '' : LOCK_TEXT.lastChecked}${LOCK_TEXT.barIssues(Number(report.issue_count) || (report.issues || []).length)}`;
  if ($('lockBarIssues').textContent !== issues) $('lockBarIssues').textContent = issues;
  $('lockBarIssues').hidden = !unchecked && !(Number(report.issue_count) || (report.issues || []).length);
  const review = $('lockBarReview');
  review.hidden = !report;
  review.disabled = _builderBusy;
}

// The builder's list of locks: on a loaded board, and - after Load courses -
// what a Build keeps, each with the reason it cannot be kept, if any.
function lockListProblem(item) {
  if (_currentResultData) return '';
  const header = { days: generateDayLabels(), periods: readExamPeriods().periods };
  const outside = () => LOCK_TEXT.outside(item.day, item.period);
  if (!header.days.some(day => day === item.day && examDayIdentity(day) === item.day_identity)) return outside();
  if (item.period && !header.periods.includes(item.period)) return outside();
  const selected = _coursesLoaded ? new Set(getCheckedCourseEntries().map(entry => entry.course_identity || entry.course_code)) : null;
  for (const entry of lockSourceEntries(item)) {
    if (!header.periods.includes(entry.period)) return LOCK_TEXT.outside(entry.day, entry.period);
    if (selected && !selected.has(entry.course_identity || entry.course_code)) return LOCK_TEXT.notSelected(entry.course_code, entry.day, entry.period);
  }
  return '';
}

function lockSourceEntries(item) {
  return (_lockSource?.run?.schedule || []).filter(entry => entry.day === item.day && entry.day !== 'OVERFLOW'
    && (!item.period || entry.period === item.period));
}

function lockItemExamCount(item) {
  if (_currentResultData) {
    return (_currentResultData.schedule || []).filter(entry => entry.day === item.day && entry.day !== 'OVERFLOW' && (!item.period || entry.period === item.period)).length;
  }
  return lockSourceEntries(item).length;
}

let _lockRowsMarkup = '';
function renderLockEditor() {
  scheduleSetupRender();
  const editor = $('examLockEditor');
  if (!editor) return;
  editor.classList.toggle('d-none', !_examLocks.length);
  if (!_examLocks.length && !_lockRowsMarkup) return;
  const intro = _currentResultData ? LOCK_TEXT.introLoaded : _lockSource ? LOCK_TEXT.introBuild(_lockSource.run?.label || '') : '';
  if ($('examLockIntro').textContent !== intro) $('examLockIntro').textContent = intro;
  let invalid = false;
  const rows = _examLocks.map(item => {
    const problem = lockListProblem(item);
    invalid ||= Boolean(problem);
    const name = LOCK_TEXT.unlockName(item.day, item.period);
    return String(safeHtml`<li class="${problem ? 'et-lock-invalid' : ''}" data-lock-item="${lockItemKey(item)}"><span class="et-lock-chip">${lockIcon(true)}<bdi>${item.period ? placeSaid(item.day, item.period) : daySaid(item.day)}</bdi>${item.period ? '' : safeHtml` <span>${LOCK_TEXT.wholeDay}</span>`}<small>${LOCK_TEXT.exams(lockItemExamCount(item))}</small>${CAN_EDIT_EXAM_TIMETABLE
      ? safeHtml`<button type="button" class="et-lock-chip-remove" data-lock-remove="${lockItemKey(item)}" aria-label="${name}" title="${name}">${uiIcon('close', 13)}</button>` : ''}</span>${problem ? safeHtml`<small class="et-lock-problem">${problem}</small>` : ''}</li>`);
  }).join('');
  if (rows !== _lockRowsMarkup) {
    // Rebuilt only when it changed, so a focused Unlock is not dropped.
    const focused = document.activeElement?.closest?.('[data-lock-remove]')?.dataset.lockRemove;
    $('examLockRows').innerHTML = rows;
    _lockRowsMarkup = rows;
    if (focused) [...$('examLockRows').querySelectorAll('[data-lock-remove]')].find(button => button.dataset.lockRemove === focused)?.focus({ preventScroll: true });
  }
  let text = '';
  if (invalid) text = LOCK_TEXT.needsReview;
  else if (!_currentResultData && _lockSource && _examLocks.length) {
    const facts = buildLockFacts({ days: generateDayLabels(), periods: readExamPeriods().periods });
    text = LOCK_TEXT.buildKeeps(facts.cells, facts.exams);
  }
  if ($('examLockNotice').textContent !== text) $('examLockNotice').textContent = text;
}

// A Build's locks: the cells it keeps in this header and the saved exams in them.
function buildLockFacts(header) {
  const sets = lockSets();
  let cells = 0;
  for (const day of header.days) for (const period of header.periods) if (isCellLocked(day, period, sets)) cells += 1;
  const exams = (_lockSource?.run?.schedule || []).filter(entry => entry.day !== 'OVERFLOW' && isCellLocked(entry.day, entry.period, sets)).length;
  return { cells, exams };
}

// Why a Build cannot keep the locks as they stand, or ''. With no scope (none
// chosen, which a Build refuses first) only the locks themselves are checked.
function buildLocksProblem(scope) {
  if (!_examLocks.length || !_lockSource) return '';
  const saved = _lockSource.run?.enrollment_scope || {};
  const same = (a, b) => JSON.stringify([...(a || [])].map(String).sort()) === JSON.stringify([...(b || [])].map(String).sort());
  if (scope && (!same(scope.programs, saved.programs) || !same(scope.sections, saved.sections))) {
    return LOCK_REFUSALS.exam_locks_scope_changed[IS_AR ? 1 : 0];
  }
  for (const item of _examLocks) {
    const problem = lockListProblem(item);
    if (problem) return problem;
  }
  return '';
}

// What a Build sends for its locks, or null (refused, with the reason said).
// None kept: exactly the Build without locks.
function validatedBuildLocks(header, scope) {
  if (!_examLocks.length || !_lockSource) return { keep: false };
  const problem = buildLocksProblem(scope);
  if (problem) {
    renderLockEditor();
    showExamView('setup');
    return refuseLockedEdit(problem);
  }
  const facts = buildLockFacts(header);
  return { keep: true, runId: _lockSource.runId, locks: lockPayload(), ...facts };
}

// The review list's rows: the report kept inside locked cells, by kind.
function lockIssueRows(issues) {
  const rank = kind => { const index = LOCK_ISSUE_ORDER.indexOf(kind); return index < 0 ? LOCK_ISSUE_ORDER.length : index; };
  return [...(issues || [])].filter(issue => issue && typeof issue === 'object')
    .map((issue, index) => ({ issue, index }))
    .sort((a, b) => (rank(a.issue.kind) - rank(b.issue.kind)) || (a.index - b.index))
    .map(({ issue }) => issue);
}

// A small lock on a report row the server says sits inside locked cells.
function rowLockMark(row, codes = []) {
  const all = Array.isArray(codes) ? codes.map(code => (typeof code === 'string' ? code : code?.course_code || code?.code)).filter(Boolean) : [];
  const locked = row?.locked === true || (_drillLockedCodes.size > 0 && all.length > 0 && all.every(code => _drillLockedCodes.has(code)));
  return locked ? safeHtml`<span class="et-row-lock" role="img" aria-label="${LOCK_TEXT.rowLock}" title="${LOCK_TEXT.rowLock}">${lockIcon(true)}</span>` : '';
}

$('examLockRows')?.addEventListener('click', event => {
  const remove = event.target.closest('[data-lock-remove]');
  if (!remove || _builderBusy || !CAN_EDIT_EXAM_TIMETABLE) return;
  const item = _examLocks.find(lock => lockItemKey(lock) === remove.dataset.lockRemove);
  if (!item) return;
  const index = _examLocks.indexOf(item);
  if (_currentResultData) toggleLock(item.day, item.period);
  else runManualCommand(() => { _examLocks = _examLocks.filter(lock => lock !== item); });
  const buttons = [...$('examLockRows').querySelectorAll('[data-lock-remove]')];
  (buttons[Math.min(index, buttons.length - 1)] || $('examLockHeading')).focus({ preventScroll: true });
});

/* ── Conflict Matrix ── */
// Renders an N×N heatmap of shared students between every course pair.
// Color scale: 0 (transparent) → 1-2 (yellow) → 3-5 (orange) → 6-10 (red) → 11+ (dark red).
// Interactive features:
//   • Crosshair hover: row highlight via CSS, column via JS .cm-col-hl class
//   • Click header → fill schedule filter with that course
//   • Click conflict cell → fill schedule filter with BOTH row & column courses
function renderConflictMatrix(conflicts, courses) {
  const container = $('matrixGrid');
  const emptyEl = $('etMatrixEmpty');
  const viewportEl = $('etMatrixViewport');

  const any = conflicts.length > 0 && courses.length > 1;
  emptyEl.hidden = any;
  viewportEl.hidden = !any;
  if (!any) {
    container.replaceChildren();
    return;
  }

  // Build adjacency map from edge list
  const adj = new Map(courses.map(code => [code, new Map()]));
  for (const e of conflicts) {
    if (!adj.has(e.course_a) || !adj.has(e.course_b)) continue;
    adj.get(e.course_a).set(e.course_b, e.shared);
    adj.get(e.course_b).set(e.course_a, e.shared);
  }

  // Color class by shared-student count
  function cmClass(n) {
    if (n === 0) return 'cm-0';
    if (n <= 2) return 'cm-1';
    if (n <= 5) return 'cm-2';
    if (n <= 10) return 'cm-3';
    return 'cm-4';
  }

  // Build HTML table
  let html = '<table class="et-matrix">';
  const matrixKey = (...parts) => escapeAttr(JSON.stringify(parts));

  // Header row: empty corner + rotated course labels
  html += '<thead><tr><th></th>';
  for (const c of courses) {
    html += `<th scope="col" role="button" tabindex="0" data-matrix-key="${matrixKey('column', c)}" aria-label="${escapeAttr(`${IS_AR ? 'تمييز الاختبار' : 'Highlight exam'}: ${c}`)}"><span>${escapeAttr(c)}</span></th>`;
  }
  html += '</tr></thead>';

  // Body: one row per course
  html += '<tbody>';
  for (let i = 0; i < courses.length; i++) {
    const rowCourse = courses[i];
    html += `<tr><th scope="row" role="button" tabindex="0" data-matrix-key="${matrixKey('row', rowCourse)}" aria-label="${escapeAttr(`${IS_AR ? 'تمييز الاختبار' : 'Highlight exam'}: ${rowCourse}`)}">${escapeAttr(rowCourse)}</th>`;
    for (let j = 0; j < courses.length; j++) {
      const colCourse = courses[j];
      if (i === j) {
        html += '<td class="cm-diag"></td>';
      } else {
        const n = adj.get(rowCourse)?.get(colCourse) ?? 0;
        const cls = cmClass(n);
        const label = n > 0 ? n : '';
        const tooltip = n > 0
          ? `${rowCourse} \u2194 ${colCourse}: ${n} ${T.students}`
          : `${rowCourse} \u2194 ${colCourse}: 0`;
        html += `<td class="${cls}" title="${escapeAttr(tooltip)}"${n > 0 ? ` role="button" tabindex="0" data-matrix-key="${matrixKey('pair', rowCourse, colCourse)}" aria-label="${escapeAttr(tooltip)}"` : ''}>${label}</td>`;
      }
    }
    html += '</tr>';
  }
  html += '</tbody></table>';
  container.innerHTML = html;

  // ── Crosshair hover (column highlight via JS, row via CSS tr:hover) ──
  const tbl = container.querySelector('.et-matrix');
  if (tbl) {
    tbl.addEventListener('mouseover', (e) => {
      const cell = e.target.closest('td, th');
      if (!cell) return;
      const ci = [...cell.parentElement.children].indexOf(cell);
      tbl.querySelectorAll('.cm-col-hl').forEach(el => el.classList.remove('cm-col-hl'));
      if (ci > 0) {
        tbl.querySelectorAll('tr').forEach(r => {
          if (r.children[ci]) r.children[ci].classList.add('cm-col-hl');
        });
      }
    });
    tbl.addEventListener('mouseleave', () => {
      tbl.querySelectorAll('.cm-col-hl').forEach(el => el.classList.remove('cm-col-hl'));
    });

    // ── Click-to-filter: click a course header or conflict cell → filter schedule grid ──
    tbl.addEventListener('click', (e) => {
      const target = e.target.closest('th, td');
      if (!target) return;
      let courseCode = '';
      if (target.tagName === 'TH') {
        const span = target.querySelector('span');
        courseCode = span ? span.textContent.trim() : target.textContent.trim();
      } else if (target.tagName === 'TD' && !target.classList.contains('cm-diag') && !target.classList.contains('cm-0')) {
        // Conflict cell → both row and column courses
        const th = target.parentElement.querySelector('th');
        const rowCourse = th ? th.textContent.trim() : '';
        const ci = [...target.parentElement.children].indexOf(target);
        const headerCells = tbl.querySelector('thead tr').children;
        const colSpan = headerCells[ci] ? headerCells[ci].querySelector('span') : null;
        const colCourse = colSpan ? colSpan.textContent.trim() : '';
        courseCode = rowCourse && colCourse ? `${rowCourse} ${colCourse}` : rowCourse || colCourse;
      }
      if (courseCode) {
        if ($('matrixPanel').classList.contains('matrix-fullscreen')) $('matrixFullscreen').click();
        showExamView('board');
        const filter = $('schedFilter');
        filter.value = courseCode;
        filter.dispatchEvent(new Event('input'));
        const matched = $('schedGrid').querySelector('.et-highlight');
        if (matched) selectAgendaDayOf(matched);
        matched?.focus({ preventScroll: true });
        if (matched) revealExamChip(matched);
      }
    });
    tbl.addEventListener('keydown', event => {
      if (!['Enter', ' '].includes(event.key) || !event.target.matches('[role="button"]')) return;
      event.preventDefault();
      if (!event.repeat) event.target.click();
    });
  }
}

/* ── History ── */
let _historyPage = 1;
let _historyRequest = 0;

async function loadHistory(page) {
  const requestedPage = page === undefined ? _historyPage : Math.max(1, Number(page) || 1);
  const request = ++_historyRequest;
  $('historyList').setAttribute('aria-busy', 'true');
  try {
    const res = await fetch(`/ops/exam-timetable/list/?page=${requestedPage}`, {
      headers: { 'X-CSRFToken': getCsrfToken() || CSRF },
    });
    const data = await readExamResponse(res);
    if (request !== _historyRequest) return;
    if (!res.ok || !data.ok) throw examResponseError(data);
    clearExamRequestError('history');

    const runs = data.runs ?? [];
    const totalPages = data.total_pages ?? 1;
    const total = data.total ?? 0;
    _historyPage = data.page ?? 1;
    _savedRunsTotal = data.total ?? runs.length;
    $('examSavedCount').textContent = shownCount(_savedRunsTotal);
    $('examSavedCount').hidden = !_savedRunsTotal;
    updateViewLinks();
    const kept = captureHistoryFocus();

    if (!runs.length) {
      $('historyList').innerHTML = `<p class="et-history-none">${T.noHistory}</p>`;
      $('historyPagination').classList.add('d-none');
      restoreHistoryFocus(kept);
      return;
    }

    $('historyList').innerHTML = String(safeHtml`${runs.map(r => {
      // The server says it per timetable once roles decide; before that, the page does.
      const canCopy = r.can_edit !== false;
      const canDelete = r.can_delete ?? CAN_DELETE_EXAM_TIMETABLE;
      const between = IS_AR ? '، ' : ', ';
      const term = r.exam_term ? (IS_AR ? `الفصل ${isolateLtr(r.exam_term)}` : `Term ${r.exam_term}`) : '';
      const beside = [term, canCopy ? '' : (IS_AR ? 'عرض فقط' : 'View only')].filter(Boolean).map(fact => `${between}${fact}`).join('');
      const open = `${IS_AR ? 'تحميل الجدول' : 'Load run'}: ${[r.label, term].filter(Boolean).join(between)}`;
      const copy = `${IS_AR ? 'نسخ الجدول' : 'Copy run'}: ${r.label}`;
      const remove = `${IS_AR ? 'حذف الجدول' : 'Delete run'}: ${r.label}`;
      return safeHtml`<div class="et-history-item${String(r.id) === String(_currentRunId) ? ' active' : ''}" data-id="${r.id}"><button type="button" class="et-run-info" aria-label="${open}"><strong><bdi>${r.label}</bdi></strong><small><time datetime="${r.saved_at}">${r.saved_said}</time>${beside}</small></button>${canCopy
        ? safeHtml`<button type="button" class="btn btn-icon btn-ghost et-copy-btn" data-id="${r.id}" data-label="${r.label}" title="${copy}" aria-label="${copy}" aria-haspopup="dialog">${uiIcon('copy', 16)}</button>` : ''}${canDelete
        ? safeHtml`<button type="button" class="btn btn-icon btn-ghost et-del-btn" data-id="${r.id}" data-label="${r.label}" title="${remove}" aria-label="${remove}">${uiIcon('trash', 16)}</button>` : ''}</div>`;
    })}`);

    // Click on run info → load run
    $('historyList').querySelectorAll('.et-run-info').forEach(el => {
      el.addEventListener('click', () => loadRun(el.closest('.et-history-item').dataset.id));
    });

    $('historyList').querySelectorAll('.et-copy-btn').forEach(btn => {
      btn.addEventListener('click', event => { event.stopPropagation(); copyRun(btn.dataset.id, btn.dataset.label, btn); });
    });

    // Click on delete button → confirm & delete
    $('historyList').querySelectorAll('.et-del-btn').forEach(btn => {
      btn.addEventListener('click', (e) => { e.stopPropagation(); deleteRun(btn.dataset.id, btn.dataset.label); });
    });

    // Pagination
    if (totalPages > 1) {
      const from = (_historyPage - 1) * 10 + 1;
      const to = Math.min(_historyPage * 10, total);
      $('historyShowing').textContent = T.showingRuns.replace('{from}', from).replace('{to}', to).replace('{total}', total);
      renderHistoryPagination(totalPages);
      $('historyPagination').classList.remove('d-none');
    } else {
      $('historyPagination').classList.add('d-none');
    }
    restoreHistoryFocus(kept);
  } catch (err) {
    if (request === _historyRequest) showExamRequestError(err, 'history');
  } finally {
    if (request === _historyRequest) $('historyList').removeAttribute('aria-busy');
  }
}

// Reloaded while someone reads it - a job ending in the background, or their
// own page change - the list and its pager keep the keyboard's place: the same
// control, or its nearest stand-in, and never the page body.
function captureHistoryFocus() {
  const active = document.activeElement;
  if (!active || active === document.body) return null;
  if ($('historyList').contains(active)) {
    const rows = Array.from($('historyList').querySelectorAll('.et-history-item'));
    const row = active.closest('.et-history-item');
    return {
      region: 'list',
      id: row?.dataset.id,
      index: Math.max(0, rows.indexOf(row)),
      kind: ['et-run-info', 'et-copy-btn', 'et-del-btn'].find(name => active.classList.contains(name)),
    };
  }
  if ($('historyPages').contains(active)) {
    return { region: 'pages', nav: active.dataset.historyNav || '', page: active.dataset.historyPage };
  }
  return null;
}

function restoreHistoryFocus(kept) {
  // Only focus that the re-render dropped - or left on a control now hidden -
  // is put back; never taken from elsewhere.
  const active = document.activeElement;
  if (!kept || (active && active !== document.body && !active.closest('.d-none, [hidden]'))) return;
  let target = null;
  if (kept.region === 'list') {
    const rows = Array.from($('historyList').querySelectorAll('.et-history-item'));
    const row = rows.find(item => item.dataset.id === String(kept.id)) || rows[Math.min(kept.index, rows.length - 1)];
    target = row?.querySelector(`.${kept.kind || 'et-run-info'}`) || row?.querySelector('.et-run-info');
  } else {
    const buttons = Array.from($('historyPages').querySelectorAll('[data-history-page]'));
    target = buttons.find(button => (kept.nav
      ? button.dataset.historyNav === kept.nav
      : !button.dataset.historyNav && button.dataset.historyPage === kept.page));
    if (!target || target.disabled) target = buttons.find(button => button.getAttribute('aria-current') === 'page');
  }
  if (!target || target.disabled || target.closest('.d-none, [hidden]')) target = $('examHistorySummary');
  target?.focus({ preventScroll: true });
}

function renderHistoryPagination(pages) {
  const turn = (way, page, off, label) => safeHtml`<button type="button" class="pg-btn" data-history-page="${page}" data-history-nav="${way}" aria-label="${label}"${off ? ' disabled' : ''}>${uiIcon(way === 'prev' ? 'chevron-back' : 'chevron-forward', 15)}</button>`;
  const numbers = [];
  for (let i = 1; i <= pages; i++) {
    if (pages > 7 && i > 2 && i < pages - 1 && Math.abs(i - _historyPage) > 1) {
      if (i === 3 || i === pages - 2) numbers.push(safeHtml`<span class="et-pagination-ellipsis">…</span>`);
      continue;
    }
    numbers.push(safeHtml`<button type="button" class="pg-btn${i === _historyPage ? ' active' : ''}" data-history-page="${i}" aria-label="${IS_AR ? 'صفحة' : 'Page'} ${i}" aria-current="${i === _historyPage ? 'page' : 'false'}">${i}</button>`);
  }
  $('historyPages').innerHTML = String(safeHtml`${turn('prev', _historyPage - 1, _historyPage <= 1, IS_AR ? 'الصفحة السابقة' : 'Previous page')}${numbers}${turn('next', _historyPage + 1, _historyPage >= pages, IS_AR ? 'الصفحة التالية' : 'Next page')}`);
}

$('historyPages').addEventListener('click', event => {
  const button = event.target.closest('[data-history-page]');
  if (button && !button.disabled && !_builderBusy) loadHistory(Number(button.dataset.historyPage));
});

async function deleteRun(runId, label) {
  if (!CAN_DELETE_EXAM_TIMETABLE || _builderBusy) return;
  const ok = await dlg.confirm({
    title: T.deleteRun,
    body: T.deleteRunBody + `<p style="margin-top:6px;"><strong>${escapeAttr(label)}</strong></p>`,
    icon: 'danger',
    confirmLabel: T.deleteConfirm,
    confirmClass: 'danger',
  });
  if (!ok || _builderBusy) return;
  setBuilderBusy(true);

  try {
    const res = await fetch(`/ops/exam-timetable/${runId}/delete/`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCsrfToken() || CSRF },
      body: JSON.stringify({ confirm: 'DELETE' }),
    });
    const data = await readExamResponse(res);
    if (!res.ok || !data.ok) throw examResponseError(data);
    clearExamRequestError('delete');

    notify.success(T.deleted);
    jobRunGone(runId);

    // If the deleted run was the currently loaded one, hide the results panel.
    // We hide (not clear innerHTML) so the DOM elements remain for the next build.
    if (String(_currentRunId) === String(runId)) {
      enterFreshBuildMode();
      setupSays('');
      const exportBtn = $('exportXlsx');
      if (exportBtn) { exportBtn.classList.add('d-none'); exportBtn.removeAttribute('href'); }
    }
    // A deleted run can no longer be where a Build keeps its locks from.
    if (_lockSource && String(_lockSource.runId) === String(runId)) {
      _lockSource = null;
      _examLocks = [];
      updatePinBar();
    }

    loadHistory();
  } catch (err) {
    showExamRequestError(err, 'delete');
  } finally {
    setBuilderBusy(false);
  }
}

// Load a previously saved run from the database and render it (read-only view).
async function confirmDiscardDraft({ waitForClose = false } = {}) {
  if (!hasUnsavedEdits()) return true;
  return dlg.confirm({
    title: IS_AR ? 'تجاهل التغييرات غير المحفوظة؟' : 'Discard unsaved changes?',
    body: IS_AR ? 'لم تُحفظ التغييرات اليدوية. المتابعة ستستبدل المسودة الحالية.' : 'Your manual changes have not been saved. Continuing will replace the current draft.',
    icon: 'warning',
    confirmLabel: IS_AR ? 'تجاهل التغييرات' : 'Discard changes',
    confirmClass: 'danger',
    waitForClose,
  });
}

function defaultCopyRunLabel(label) {
  const suffix = IS_AR ? ' — نسخة' : ' — Copy';
  let prefix = '';
  for (const character of String(label || '').trim()) {
    if (prefix.length + character.length > 120 - suffix.length) break;
    prefix += character;
  }
  return prefix.trimEnd() + suffix;
}

async function copyRun(runId, label, trigger) {
  if (_builderBusy) return;
  const context = { runId: _currentRunId, signature: editorSignature(), revision: _editorRevision };
  const contextIsCurrent = () => context.runId === _currentRunId
    && context.signature === editorSignature() && context.revision === _editorRevision;
  const changedMessage = IS_AR ? 'تغيّر الجدول أثناء تجهيز النسخة. أعد المحاولة.' : 'The timetable changed while preparing the copy. Try again.';
  let navigateToResult = false;
  // Where the keyboard goes back to if the list is re-rendered meanwhile - a
  // job ending in the background reloads it - and the button is gone.
  const rows = Array.from($('historyList').querySelectorAll('.et-history-item'));
  const kept = { region: 'list', id: String(runId), index: Math.max(0, rows.indexOf(trigger?.closest('.et-history-item'))), kind: 'et-copy-btn' };
  setBuilderBusy(true);
  try {
    const name = await dlg.prompt({
      title: IS_AR ? 'نسخ الجدول المحفوظ' : 'Copy saved timetable',
      body: `<p><strong>${escapeAttr(label)}</strong></p><p>${IS_AR ? 'ستُنشأ نسخة مستقلة من الإصدار المحفوظ. يبقى الجدول الأصلي كما هو.' : 'Create a separate copy of the saved version. The original timetable stays unchanged.'}</p>`,
      inputLabel: IS_AR ? 'اسم النسخة' : 'Copy name',
      inputHint: IS_AR ? 'حتى 120 حرفاً.' : 'Up to 120 characters.',
      defaultValue: defaultCopyRunLabel(label), maxLength: 120, required: true, waitForClose: true,
      confirmLabel: IS_AR ? 'نسخ' : 'Copy', cancelLabel: IS_AR ? 'إلغاء' : 'Cancel',
    });
    if (name === false || name == null) return;
    if (typeof name !== 'string' || !name.trim() || name.trim().length > 120) {
      throw new Error(IS_AR ? 'أدخل اسماً للنسخة من 1 إلى 120 حرفاً.' : 'Enter a copy name of 1 to 120 characters.');
    }
    if (!contextIsCurrent()) throw new Error(changedMessage);
    if (!await confirmDiscardDraft({ waitForClose: true })) return;
    if (!contextIsCurrent()) throw new Error(changedMessage);
    setupSays(IS_AR ? 'جارٍ نسخ الجدول المحفوظ...' : 'Copying saved timetable...');
    const res = await fetch(`/ops/exam-timetable/${encodeURIComponent(runId)}/copy/`, {
      method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCsrfToken() || CSRF },
      body: JSON.stringify({ label: name.trim() }),
    });
    const data = await readExamResponse(res);
    if (!res.ok || !data.ok) throw examResponseError(data);
    clearExamRequestError('copy');
    // Keep newer editor state even if a non-UI update bypassed the lock.
    const message = contextIsCurrent()
      ? (IS_AR ? 'تم إنشاء النسخة وفتحها.' : 'Copy created and opened.')
      : (IS_AR ? 'حُفظت النسخة في السجل. احتُفظ بالجدول الحالي لأنه تغيّر أثناء النسخ.' : 'Copy saved in history. The current timetable was kept because it changed while copying.');
    if (contextIsCurrent()) {
      cancelDraftChecks();
      clearExamCourseSourceError();
      hydrateHeaderFromRun(data);
      renderResults(data);
      _loadedRunForRebuild = true;
      _scheduleHasDraftMoves = false;
      updatePinBar();
      navigateToResult = true;
      settleJobPanel();
    }
    setupSays(message, 'done');
    notify.success(message);
    await loadHistory(1);
  } catch (error) {
    setupSays(T.error + ': ' + showExamRequestError(error, 'copy'), 'critical');
  } finally {
    setBuilderBusy(false);
    if (navigateToResult) {
      closeRunSwitcher();
      focusExamEditor();
    } else if (trigger?.isConnected) trigger.focus({ preventScroll: true });
    else restoreHistoryFocus(kept);
    // A queued live check may have reached its timer while the dialog was open.
    scheduleDraftCheck();
  }
}

window.addEventListener('beforeunload', event => {
  if (!hasUnsavedEdits()) return;
  event.preventDefault();
  event.returnValue = '';
});

// Resolves to 'loaded', 'gone' (deleted meanwhile), 'failed', or nothing when
// it did not try (busy, or the registrar kept their draft).
// ``addReport``: an Add courses result opened from its job, whose report the
// registrar has not seen yet.
// ``optimiseReport``: the same for an Optimize result.
async function loadRun(runId, { addReport = false, optimiseReport = false } = {}) {
  if (_builderBusy) return undefined;
  if (!await confirmDiscardDraft() || _builderBusy) return undefined;
  cancelDraftChecks();
  setBuilderBusy(true);
  setupSays(T.loadingRun);

  let navigateToResult = false;
  let outcome = 'failed';
  try {
    const res = await fetch(`/ops/exam-timetable/${runId}/`, {
      headers: { 'X-CSRFToken': getCsrfToken() || CSRF },
    });
    const data = await readExamResponse(res);
    if (!res.ok || !data.ok) throw examResponseError(data);
    clearExamRequestError('load');
    clearExamCourseSourceError();
    if (data.read_url) {
      // Not this person's to change: it opens on the page for reading.
      window.location.assign(data.read_url);
      return 'elsewhere';
    }

    hydrateHeaderFromRun(data);
    renderResults(data);
    navigateToResult = true;
    _loadedRunForRebuild = true;
    _scheduleHasDraftMoves = false;
    updatePinBar();
    if (addReport && data.add_courses) showAddCoursesReport(data.add_courses);
    if (optimiseReport && data.optimisation) showOptimisationReport(data.optimisation);
    setupSays(T.done, 'done');

    // Highlight active
    $('historyList').querySelectorAll('.et-history-item').forEach(el => {
      el.classList.toggle('active', el.dataset.id === String(runId));
    });
    outcome = 'loaded';
    settleJobPanel();
  } catch (err) {
    if (err.examRunGone) {
      outcome = 'gone';
      // However it was asked for - Open, or its row - a panel naming it says
      // so, and the list stops showing it.
      jobRunGone(runId, { announce: false });
      loadHistory();
    }
    setupSays(T.error + ': ' + showExamRequestError(err, 'load'), 'critical');
  } finally {
    setBuilderBusy(false);
    if (navigateToResult) {
      closeRunSwitcher();
      focusExamEditor();
    }
  }
  return outcome;
}

// Show in timetable (Student lists): ?run=<id>[&focus=<course>] loads that
// saved run and finds the exam; its tabs, ?run=<id>&view=matrix (or setup), open
// that view of it. The address is then cleaned, so a reload starts fresh; it
// never carries more than a run, a view and a course.
async function openRunFromAddress() {
  const params = new URLSearchParams(window.location.search);
  const run = params.get('run');
  if (!run || !/^[0-9]{1,18}$/.test(run)) return;
  const focus = params.get('focus');
  const view = params.get('view');
  try { window.history.replaceState(window.history.state, '', window.location.pathname); } catch (_) { /* a sandboxed frame */ }
  if (await loadRun(run) !== 'loaded') return;
  if (view === 'matrix' || view === 'setup') showExamView(view);
  if (!focus) return;
  const entry = _currentResultData?.schedule?.find(item => item.course_code === focus);
  if (entry) findExamInTimetable(entry.course_identity || entry.course_code);
}

// Load history on page load
loadHistory();
resumeExamJob();
openRunFromAddress();

/* ── Export Excel click feedback ── */
$('exportXlsx')?.addEventListener('click', function(event) {
  updateLoadedRunActions();
  if (_builderBusy || needsExamSourceRebuild() || _sourceCoursesRejected || _scheduleHasDraftMoves || !_currentRunId || ['loading', 'error', 'review'].includes(_checkState)) {
    event.preventDefault();
    if (_scheduleHasDraftMoves) inputError(T.saveBeforeExport, $('saveLoadedBtn'));
    return;
  }
  if (this.href && this.href !== '#') {
    notify.success(IS_AR ? 'جارٍ تحميل ملف إكسل...' : 'Downloading Excel file...');
  }
});

/* ── Matrix Zoom Controls ── */
(function() {
  let zoom = 1.0;
  const scaler = $('etMatrixScaler');
  const level  = $('etZoomLevel');
  const viewport = $('etMatrixViewport');
  if (!scaler || !level) return;
  const minimumZoom = () => viewport?.clientWidth && scaler.scrollWidth
    ? Math.min(0.5, viewport.clientWidth / scaler.scrollWidth) : 0.5;

  function updateZoom() {
    scaler.style.transform = 'scale(' + zoom + ')';
    level.textContent = Math.round(zoom * 100) + '%';
    $('etZoomIn').disabled = zoom >= 2;
    $('etZoomOut').disabled = zoom <= minimumZoom();
  }

  $('etZoomIn')?.addEventListener('click', () => {
    zoom = Math.min(2.0, +(zoom + 0.1).toFixed(2));
    updateZoom();
  });

  $('etZoomOut')?.addEventListener('click', () => {
    zoom = Math.max(minimumZoom(), +(zoom - 0.1).toFixed(2));
    updateZoom();
  });

  $('etZoomFit')?.addEventListener('click', () => {
    const viewport = $('etMatrixViewport');
    if (!viewport || !scaler) return;
    const vw = viewport.clientWidth;
    const sw = scaler.scrollWidth;
    if (!vw || !sw) return;
    zoom = Math.min(1.5, vw / sw);
    updateZoom();
  });
})();

/* ── Matrix Fullscreen Toggle ── */
(function() {
  let originalParent = null;
  let originalNext = null;
  let originalFocus = null;
  let originalOverflow = '';
  let background = [];
  const panel = $('matrixPanel');
  const btn = $('matrixFullscreen');
  if (!panel || !btn) return;

  function setFullscreen(entering) {
    if (entering) {
      originalParent = panel.parentElement;
      originalNext = panel.nextElementSibling;
      originalFocus = document.activeElement;
      originalOverflow = document.body.style.overflow;
      // Escape the app shell's transformed stacking context.
      document.body.appendChild(panel);
      background = [...document.body.children].filter(element => element !== panel)
        .map(element => ({ element, inert: element.inert }));
      background.forEach(({ element }) => { element.inert = true; });
      panel.classList.add('matrix-fullscreen');
      panel.setAttribute('role', 'dialog');
      panel.setAttribute('aria-modal', 'true');
      document.body.style.overflow = 'hidden';
      document.addEventListener('keydown', onKeyDown);
      btn.focus({ preventScroll: true });
    } else {
      panel.classList.remove('matrix-fullscreen');
      panel.removeAttribute('role');
      panel.removeAttribute('aria-modal');
      background.forEach(({ element, inert }) => { element.inert = inert; });
      background = [];
      pageExposedAgain();
      document.body.style.overflow = originalOverflow;
      document.removeEventListener('keydown', onKeyDown);
      if (originalParent) {
        if (originalNext?.parentElement === originalParent) originalParent.insertBefore(panel, originalNext);
        else originalParent.appendChild(panel);
      }
      if (originalFocus?.isConnected) originalFocus.focus({ preventScroll: true });
    }
    btn.title = entering ? (IS_AR ? 'إنهاء ملء الشاشة' : 'Exit fullscreen') : (IS_AR ? 'ملء الشاشة' : 'Fullscreen');
    btn.setAttribute('aria-label', btn.title);
    btn.setAttribute('aria-expanded', String(entering));
  }
  function onKeyDown(event) {
    if (event.key === 'Escape') {
      event.preventDefault();
      setFullscreen(false);
    } else if (event.key === 'Tab') {
      const focusable = [...panel.querySelectorAll('button:not(:disabled), [tabindex="0"]')]
        .filter(element => !element.closest('.d-none, [hidden]'));
      const first = focusable[0], last = focusable.at(-1);
      if (event.shiftKey && (document.activeElement === first || !panel.contains(document.activeElement))) {
        event.preventDefault(); last?.focus();
      } else if (!event.shiftKey && (document.activeElement === last || !panel.contains(document.activeElement))) {
        event.preventDefault(); first?.focus();
      }
    }
  }
  btn.addEventListener('click', () => setFullscreen(!panel.classList.contains('matrix-fullscreen')));
})();

// Only explicit loading/building navigates to the workspace. Automatic checks
// preserve the visible course even when earlier rows change height.
function examWorkspaceViewport(grid) {
  let scroller = grid.parentElement;
  while (scroller && !(scroller.scrollHeight > scroller.clientHeight
    && /^(auto|scroll|overlay)$/.test(getComputedStyle(scroller).overflowY))) scroller = scroller.parentElement;
  scroller ||= document.scrollingElement || document.documentElement;
  const documentScroller = scroller === document.scrollingElement || scroller === document.documentElement || scroller === document.body;
  const bounds = documentScroller ? { top: 0, bottom: window.innerHeight } : scroller.getBoundingClientRect();
  let top = Math.max(0, bounds.top);
  const bottom = Math.min(window.innerHeight, bounds.bottom);
  // The agenda's strip of days sticks at the top: what lies under it is hidden.
  const strip = grid.querySelector?.('.et-agenda-days');
  if (strip) {
    const stripRect = strip.getBoundingClientRect();
    if (stripRect.height && stripRect.top < bottom && stripRect.bottom > top) top = Math.max(top, stripRect.bottom);
  }
  return { scroller, top, bottom };
}

function captureExamWorkspaceAnchor() {
  const grid = $('schedGrid');
  const rect = grid?.getBoundingClientRect();
  if (!rect?.width || !rect.height) return null;
  const { scroller, top, bottom } = examWorkspaceViewport(grid);
  if (rect.bottom <= top || rect.top >= bottom || bottom <= top) return null;
  const anchor = { grid, scroller, top: rect.top };
  const dayWidth = grid.querySelector('tbody th[scope="row"]')?.getBoundingClientRect().width || 0;
  const left = rect.left + (IS_AR ? 0 : dayWidth);
  const right = rect.right - (IS_AR ? dayWidth : 0);
  for (const chip of grid.querySelectorAll('.et-course')) {
    const box = chip.getBoundingClientRect();
    if (!box.width || box.bottom <= top || box.top >= bottom || box.right <= left || box.left >= right) continue;
    const cell = chip.closest('[data-day][data-period]');
    const row = chip.closest('[data-board-row]');
    anchor.course = chip.dataset.course;
    anchor.day = cell?.dataset.day;
    anchor.period = cell?.dataset.period;
    anchor.courseTop = box.top;
    // A row is found again by its key: the day, or the week and period in the
    // week grids, where every week repeats the period headings.
    anchor.rowKey = row?.dataset.boardRow;
    anchor.rowTop = row?.getBoundingClientRect().top;
    break;
  }
  if (!anchor.course) {
    // An empty period still has a meaningful visible day to preserve.
    const row = [...grid.querySelectorAll('[data-board-row]')].find(item => {
      const box = item.getBoundingClientRect();
      return box.height > 0 && box.bottom > top && box.top < bottom;
    });
    if (row) {
      anchor.rowKey = row.dataset.boardRow;
      anchor.rowTop = row.getBoundingClientRect().top;
    }
  }
  return anchor;
}

function restoreExamWorkspaceAnchor(anchor) {
  if (!anchor?.grid.isConnected || !anchor.scroller.isConnected) return;
  // Reading the new box accounts for the browser's own scroll anchoring.
  // Correct only the remaining displacement, without navigating an offscreen
  // workspace or changing its independently preserved horizontal position.
  let difference = anchor.grid.getBoundingClientRect().top - anchor.top;
  if (anchor.course || anchor.rowKey) {
    const chip = [...anchor.grid.querySelectorAll('.et-course')].find(item => item.dataset.course === anchor.course);
    const cell = chip?.closest('[data-day][data-period]');
    if (chip && cell?.dataset.day === anchor.day && cell?.dataset.period === anchor.period) {
      difference = chip.getBoundingClientRect().top - anchor.courseTop;
    } else {
      // A moved course must not take the viewport with it. Keep its old day
      // in view; an explicit Move dialog separately reveals the destination.
      const row = [...anchor.grid.querySelectorAll('[data-board-row]')].find(item => item.dataset.boardRow === anchor.rowKey);
      if (row) difference = row.getBoundingClientRect().top - anchor.rowTop;
    }
  }
  if (Number.isFinite(difference) && Math.abs(difference) >= 0.5) anchor.scroller.scrollTop += difference;
}

function focusExamEditor() {
  if (_builderBusy) return;
  showExamView('board');
  examPage.scrollTop = 0;
  focusExamView();
}

function updateExamGridGeometry() {
  const grid = $('schedGrid');
  // The agenda's strip of days stays over its day: the keyboard's scroll stops below it.
  const strip = grid?.querySelector('.et-agenda-days');
  if (strip) grid.style.setProperty('--et-agenda-strip-block', `${Math.ceil(strip.getBoundingClientRect().height)}px`);
  // What the days hold stands beside their names where every head has the room for it,
  // and under them, in all the heads together, where one has not.
  const cut = line => line.scrollHeight > line.clientHeight + 1 || line.scrollWidth > line.clientWidth + 1;
  grid?.classList.remove('et-heads-under');
  grid?.classList.toggle('et-heads-under', [...grid.querySelectorAll('.et-week-day-head > .et-week-day-line')].some(cut));
  // The keyboard's scroll stops below the days of a week, however high they are.
  const heads = [...grid?.querySelectorAll('.et-week-grid > thead') ?? []].map(head => Math.ceil(head.getBoundingClientRect().height));
  if (heads.length) examPage.style.setProperty('--et-heads-block', `${Math.max(...heads)}px`);
  syncInspectorCover();
}
// In the next frame: what it does to the heads may change the height it was called for.
const _examGridSizes = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(() => requestAnimationFrame(updateExamGridGeometry));
function observeExamGrid() {
  const grid = $('schedGrid');
  _examGridSizes?.disconnect();
  for (const part of [grid, grid?.querySelector('.et-agenda-days')]) if (part) _examGridSizes?.observe(part, { box: 'border-box' });
  updateExamGridGeometry();
}
observeExamGrid();
window.addEventListener('resize', updateExamGridGeometry);
// Letters have their own width once their font is there.
document.fonts?.addEventListener('loadingdone', () => { fitHealthStrip(); updateExamGridGeometry(); });
