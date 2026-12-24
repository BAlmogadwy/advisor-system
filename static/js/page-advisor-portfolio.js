/* ═══════════════════════════════════════════════════════════════
   STATE
   ═══════════════════════════════════════════════════════════════ */
let allStudents = [];
let summaryCache = {};
let filteredStudents = [];
let currentAdvisorId = '';
let currentFocus = 'all';
//: The column the person sorted by ({ key, dir }), or null: attention first, then GPA.
let currentSort = null;
//: Every advisor this person may open, as /report/advisors/ lists them.
let advisors = [];
//: Whether each list has ARRIVED. Until then "empty" says nothing about it, and a
//: search or a filter must not paint over the loading or error message.
let advisorsLoaded = false;
let rosterLoaded = false;
let currentPage = 1;
const PAGE_SIZE = 50;
//: How many rows to ASK the server for. Distinct from PAGE_SIZE, which is how
//: many to SHOW at a time — they were accidentally equal, which is what made the
//: truncation invisible. 500 is the ceiling in advisor_views.py.
const SERVER_PAGE_SIZE = 500;
//: The server's own total, which is not the same as the number of rows received.
let rosterTotal = 0;
let batchSelected = new Set();
let selectedSid = null;
let advisorLoadGeneration = 0;
let graduationRequestController = null;
let graduationRequestGeneration = 0;
let graduationBaseline = 'registered_timetable';
let graduationGraphMode = 'term';
let graduationRenderedGraph = null;
let graduationBandLabels = {};

const IS_AR = document.documentElement.lang === 'ar';

const T = {
  // ── Clipboard ──
  copied:             IS_AR ? 'تم النسخ'                            : 'Copied to clipboard',
  copyFailed:         IS_AR ? 'فشل النسخ — استخدم Ctrl+C'           : 'Copy failed — use Ctrl+C',

  // ── Advisors dropdown ──
  loadingAdvisors:    IS_AR ? 'جارٍ تحميل المرشدين…'                : 'Loading advisors…',
  noAdvisors:         IS_AR ? 'لا يوجد مرشدون لعرضهم'               : 'No advisors to show',
  noAdvisorsHint:     IS_AR ? 'قد لا يكون لحسابك أقسام مسندة. راجع مدير النظام.' : 'Your account may have no departments assigned. Ask a system administrator.',
  advisorNotFound:    IS_AR ? 'لم يُعثر على هذا المرشد'              : 'Advisor not found',
  /* A department head is sent only their departments' students, so an empty
     answer says nothing about the others. */
  noStudentsOfYours:  IS_AR ? 'لا يوجد طلاب من أقسامك مسندون إلى هذا المرشد' : 'No students of your departments are assigned to this advisor',
  noStudentsAssigned: IS_AR ? 'لا يوجد طلاب مسندون إلى هذا المرشد'  : 'No students are assigned to this advisor',
  noAdvisorMatches:   IS_AR ? 'لا يوجد مرشد مطابق'                  : 'No advisor matches',
  noAdvisorHint:      IS_AR ? 'جرّب جزءًا من الاسم أو رمز البرنامج.' : 'Try part of the name, or a program code.',
  advisorCount:    (n, total) => IS_AR
    ? pluralAr(n, { zero: 'لا مرشدين', one: 'مرشد واحد', two: 'مرشدان', few: '{n} مرشدين', many: '{n} مرشدًا', other: '{n} مرشد' }) + ' · ' + pluralAr(total, { zero: 'لا طلاب', one: 'طالب واحد', two: 'طالبان', few: '{n} طلاب', many: '{n} طالبًا', other: '{n} طالب' })
    : `${n} advisor${n === 1 ? '' : 's'} · ${total.toLocaleString('en-US')} student${total === 1 ? '' : 's'}`,
  studentCount:    (n) => IS_AR
    ? pluralAr(n, { zero: 'لا طلاب', one: 'طالب واحد', two: 'طالبان', few: '{n} طلاب', many: '{n} طالبًا', other: '{n} طالب' })
    : `${n} student${n === 1 ? '' : 's'}`,

  // ── Load students ──
  loadingStudents:    IS_AR ? 'جارٍ تحميل الطلاب…'                  : 'Loading students…',
  failedLoadStudents: IS_AR ? 'تعذّر تحميل الطلاب'                  : 'Failed to load students',
  failedLoadAdvisors: IS_AR ? 'تعذّر تحميل قائمة المرشدين'          : 'Failed to load the advisor list',
  showingFirst:    (n, total) => IS_AR
    ? `يُعرض أول ${n} من ${total} طالبًا في هذا الجدول. تصدير CSV يشمل القائمة كاملة.`
    : `This table holds the first ${n} of ${total} students. The CSV export covers the full list.`,
  mappingNotReady:    IS_AR ? 'ربط الطلاب بالمرشدين غير جاهز بعد.'  : 'Student-advisor mapping is not ready yet.',
  mappingNotReadyShort: IS_AR ? 'الربط غير جاهز'                    : 'Mapping not ready',
  networkFailure:     IS_AR ? 'خطأ في الاتصال'                       : 'Network failure',

  // ── Clear state ──
  noAdvisorSelected:  IS_AR ? 'لم يتم اختيار مرشد'                  : 'No advisor selected',
  chooseAdvisorHint:  IS_AR ? 'اختر مرشدًا أعلاه لتحميل قائمة طلابه' : 'Choose an advisor above to load their roster',

  // ── Insights ── (only what no tile or filter count already says)
  hpMissing2Plus:  (n) => IS_AR ? `${n} ينقصهم مقرران أو أكثر`       : `${n} missing 2 or more courses`,
  noGpaData:          IS_AR ? 'لا توجد معدلات بعد'                  : 'No GPA data yet',
  gpaChartLabel:   (b) => IS_AR
    ? `توزيع المعدل: أقل من 2: ${b[0]}، 2–3: ${b[1]}، 3–3.5: ${b[2]}، 3.5 فأكثر: ${b[3]}`
    : `GPA distribution: below 2: ${b[0]}, 2–3: ${b[1]}, 3–3.5: ${b[2]}, 3.5+: ${b[3]}`,
  unnamedAdvisor:     IS_AR ? 'بدون اسم'                            : 'No name on record',
  selectStudent:   (id) => IS_AR ? `تحديد الطالب ${id}`              : `Select student ${id}`,
  allPrograms:        IS_AR ? 'كل البرامج'                          : 'All programs',

  // ── Table status ──
  noStudentsMatch:    IS_AR ? 'لم يُعثر على طلاب مطابقين'           : 'No students match filters',
  showingRange:   (s,e,t) => IS_AR ? `عرض <strong>${s}–${e}</strong> من <strong>${t}</strong> طالب` : `Showing <strong>${s}–${e}</strong> of <strong>${t}</strong> students`,
  attention:          IS_AR ? 'يحتاج متابعة'                         : 'Attention',

  // ── Reason map ──
  lowGpa:             IS_AR ? 'معدل منخفض'                          : 'Low GPA',
  hpMissing:          IS_AR ? 'مقررات ناقصة'                         : 'Missing courses',
  zeroHours:          IS_AR ? 'بدون ساعات'                           : 'Zero hours',

  // ── Student facts ──
  status:             IS_AR ? 'الحالة'                               : 'Status',
  termHours:          IS_AR ? 'ساعات الفصل'                          : 'Term Hours',

  // ── Drawer ──
  close:              IS_AR ? 'إغلاق'                                : 'Close',
  studentDetails:     IS_AR ? 'تفاصيل الطالب'                       : 'Student details',
  none:               IS_AR ? 'لا يوجد'                              : 'None',
  noHpMissing:        IS_AR ? 'لا توجد مقررات ذات أولوية عالية ناقصة.' : 'No high-priority missing courses.',
  needsAttention:     IS_AR ? 'يحتاج متابعة — '                      : 'Needs attention — ',
  academicInfo:       IS_AR ? 'المعلومات الأكاديمية'                 : 'Academic Info',
  gpa:                IS_AR ? 'المعدل التراكمي'                      : 'GPA',
  riskScore:          IS_AR ? 'درجة الخطورة'                        : 'Risk Score',
  registrationNo:     IS_AR ? 'رقم القيد'                            : 'Registration No',
  credits:            IS_AR ? 'الساعات'                              : 'Credits',
  earned:             IS_AR ? 'المكتسبة'                             : 'Earned',
  registered:         IS_AR ? 'المسجلة'                              : 'Registered',
  highPriorityMissing:IS_AR ? 'مقررات ذات أولوية عالية ناقصة'        : 'High-priority courses missing',
  openPlanner:        IS_AR ? 'فتح مخطط الجدول'                      : 'Open Timetable Builder',
  copyId:             IS_AR ? 'نسخ المعرّف'                          : 'Copy ID',
  copyHpCourses:      IS_AR ? 'نسخ المقررات الناقصة'                 : 'Copy missing courses',

  // ── Graduation plan panel ──
  graduationPlan:     IS_AR ? 'خطة إكمال التخرج'                    : 'Graduation Plan',
  graduationPanelTitle: IS_AR ? 'مسار إكمال الخطة الدراسية'          : 'Degree-plan completion path',
  graduationTabsLabel: IS_AR ? 'مصدر مقررات فصل البداية'             : 'Starting-term course source',
  registeredBaseline: IS_AR ? 'المسجّل'                              : 'Registered',
  recommendedBaseline: IS_AR ? 'الموصى به'                           : 'Recommended',
  registeredExplanation: IS_AR
    ? 'يبدأ التقدير من جدول الطالب المسجّل فعليًا.'
    : "Starts from the student's actual registered timetable.",
  recommendedExplanation: IS_AR
    ? 'يبدأ التقدير من مقررات فصل البداية التي يوصي بها النظام.'
    : 'Starts from the courses the system recommends for the starting term.',
  graduationAdvisory: IS_AR
    ? 'تقدير إرشادي للانتهاء من متطلبات الخطة، وليس قرار تخرج رسميًا. لا يغيّر أي سجل.'
    : 'Advisory estimate for completing the degree plan, not an official graduation decision. Nothing is saved.',
  loadingGraduation:  IS_AR ? 'جارٍ حساب مسار إكمال الخطة…'          : 'Calculating the degree-plan path…',
  failedGraduation:   IS_AR ? 'تعذّر تحميل خطة إكمال التخرج.'        : 'Could not load the graduation plan.',
  retry:              IS_AR ? 'إعادة المحاولة'                       : 'Retry',
  noGraduationData:   IS_AR ? 'لا تتوفر بيانات خطة دراسية لهذا الطالب.' : 'No degree-plan data is available for this student.',
  progressSummary:    IS_AR ? 'ملخص التقدم'                          : 'Progress summary',
  program:            IS_AR ? 'البرنامج'                             : 'Program',
  planProgress:       IS_AR ? 'مقررات الخطة المجتازة'                : 'Plan courses completed',
  coursesRemaining:   IS_AR ? 'المقررات المتبقية'                    : 'Courses remaining',
  creditsRemaining:   IS_AR ? 'الساعات المتبقية'                    : 'Credits remaining',
  projectedTerms:     IS_AR ? 'الفصول التقديرية'                    : 'Projected terms',
  lowerBound:         IS_AR ? 'الحد الأدنى'                          : 'Lower bound',
  exactEstimate:      IS_AR ? 'تقدير مكتمل'                          : 'Complete estimate',
  incompleteEstimate: IS_AR ? 'تعذّر بناء تقدير كامل'               : 'Full estimate unavailable',
  planningBaseline:   IS_AR ? 'فصل البداية ومصدره'                   : 'Starting term and provenance',
  registeredProvenance: IS_AR ? 'الجدول المسجّل فعليًا'              : 'Actual registered timetable',
  recommendedProvenance: IS_AR ? 'توصيات النظام لفصل البداية'        : 'System recommendations for the starting term',
  planningTerm:       IS_AR ? 'فصل البداية'                          : 'Starting term',
  baselineCredits:    IS_AR ? 'ساعات فصل البداية'                    : 'Starting-term credits',
  baselineCourses:    IS_AR ? 'مقررات فصل البداية المفترض اجتيازها' : 'Starting-term courses assumed passed',
  noBaselineCourses:  IS_AR ? 'لم تُرجع الخدمة مقررات مفصّلة لفصل البداية.' : 'No detailed starting-term courses were returned.',
  fullTermPlan:       IS_AR ? 'الخطة الكاملة حسب الفصل'              : 'Full term-by-term plan',
  sequence:           IS_AR ? 'الترتيب'                              : 'Step',
  academicTerm:       IS_AR ? 'الفصل الأكاديمي'                      : 'Academic term',
  termState:          IS_AR ? 'حالة الفصل'                           : 'Term state',
  plannedCourses:     IS_AR ? 'المقررات'                             : 'Courses',
  termCredits:        IS_AR ? 'الساعات'                              : 'Credits',
  planned:            IS_AR ? 'مقررات مخططة'                         : 'Courses planned',
  waiting:            IS_AR ? 'فصل انتظار'                           : 'Waiting term',
  waitingForPrereqs:  IS_AR ? 'لا مقررات — انتظار إتاحة المتطلبات السابقة' : 'No courses — waiting for prerequisites to unlock',
  noFutureTerms:      IS_AR ? 'لا توجد فصول مستقبلية مطلوبة في هذا السيناريو.' : 'No future terms are needed in this scenario.',
  unresolvedBlockers: IS_AR ? 'العوائق غير المحلولة'                 : 'Unresolved blockers',
  noBlockers:         IS_AR ? 'لا توجد عوائق غير محلولة.'            : 'No unresolved blockers.',
  blockerDetailsMissing: IS_AR ? 'لم تُرجع الخدمة تفاصيل للعوائق المتبقية.' : 'No details were returned for the remaining blockers.',
  missingPrereqs:     IS_AR ? 'متطلبات سابقة ناقصة'                  : 'Missing prerequisites',
  creditGate:         IS_AR ? 'شرط الساعات'                          : 'Credit-hour gate',
  required:           IS_AR ? 'المطلوب'                              : 'required',
  effective:          IS_AR ? 'المحتسب'                              : 'effective',
  remaining:          IS_AR ? 'المتبقي'                              : 'remaining',
  prerequisiteTree:   IS_AR ? 'شجرة المتطلبات السابقة'              : 'Prerequisite tree',
  byProjectedTerm:    IS_AR ? 'حسب الفصل التقديري'                  : 'By projected term',
  byPrerequisiteChain: IS_AR ? 'حسب سلسلة المتطلبات'                 : 'By prerequisite chain',
  noPrerequisiteTree: IS_AR ? 'لا تتوفر خريطة متطلبات لهذا السيناريو.' : 'No prerequisite map is available for this scenario.',
  graphLabel:         IS_AR ? 'خريطة تفاعلية لمسار إكمال الخطة'     : 'Interactive map of the degree-plan completion path',
  readOnly:           IS_AR ? 'للقراءة فقط'                          : 'Read only',

  // ── HP table headers ──
  course:             IS_AR ? 'المقرر'                               : 'Course',
  score:              IS_AR ? 'الدرجة'                               : 'Score',
  planTermPattern:    IS_AR ? 'نمط فصول الخطة'                    : 'Plan-term pattern',
  oddPlanTerms:       IS_AR ? 'فردي (1، 3، 5، 7)'                  : 'Odd (1, 3, 5, 7)',
  evenPlanTerms:      IS_AR ? 'زوجي (2، 4، 6، 8)'                  : 'Even (2, 4, 6, 8)',
  currentTermPattern: IS_AR ? 'مطابق لنمط الفصل الحالي'             : 'Matches current term',

  // ── GPA chart ──
  nStudentsTitle:  (n) => IS_AR ? `${n} طالب`                       : `${n} students`,

  // ── Batch & export ──
  noStudentsSelected: IS_AR ? 'لم يتم اختيار طلاب'                  : 'No students selected',
  exportedStudents:(n) => IS_AR ? `تم تصدير ${n} طالب`               : `Exported ${n} students`,
  noStudentsCopy:     IS_AR ? 'لا يوجد طلاب للنسخ'                   : 'No students to copy',
  noHighRisk:         IS_AR ? 'لا يوجد طلاب بخطورة عالية'            : 'No high-risk students',
};

/* q, esc, safeHtml, foldSearch, pluralAr, csrfHeaders — provided by shared-utils.js */

/* ── The registrar's standing, in words ──
   `tone` decides how loudly the Status column says it, `rank` where it sorts:
   what needs a person first. A status that is not listed is shown as recorded. */
const STANDINGS = {
  'ACTIVE':                           IS_AR ? 'منتظم'                : 'Active',
  'GRADUATION EXPECTED':              IS_AR ? 'متوقع تخرجه'          : 'Graduation expected',
  'ACTIVE WITH ACADEMIC WARNING 1':   IS_AR ? 'إنذار أكاديمي 1'      : 'Academic warning 1',
  'ACTIVE WITH ACADEMIC WARNING 2':   IS_AR ? 'إنذار أكاديمي 2'      : 'Academic warning 2',
  'ACTIVE WITH LAST ACADEMIC WARNING': IS_AR ? 'إنذار أكاديمي أخير'  : 'Final academic warning',
  'ACTIVE-LAST WARNING EXCEPTION':    IS_AR ? 'إنذار أخير (استثناء)' : 'Final warning (exception)',
};
function standing(student) {
  const recorded = String(student.status || '').split(/\s+/).filter(Boolean).join(' ');
  const key = recorded.toUpperCase();
  const text = STANDINGS[key] || recorded || '—';
  if (key.includes('WARNING')) return { text, tone: 'warning', rank: 0 };
  if (!recorded || key === 'ACTIVE' || key === 'GRADUATION EXPECTED') return { text, tone: 'plain', rank: 3 };
  return { text, tone: 'other', rank: 2 };
}

/* ── Empty, loading and failed states: the system's .empty-state ── */
const STATE_ICONS = {
  person: safeHtml`<path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/>`,
  search: safeHtml`<circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/>`,
  busy: safeHtml`<circle cx="12" cy="12" r="9"/><polyline points="12 7 12 12 15 14"/>`,
  alert: safeHtml`<path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/>`,
};
function showTableState(tableId, icon, title, hint = '') {
  const table = q(tableId);
  const columns = table.querySelectorAll('thead th').length;
  table.querySelector('tbody').innerHTML = String(safeHtml`<tr><td colspan="${columns}"><div class="empty-state"><span class="empty-icon"><span class="i" aria-hidden="true"><svg viewBox="0 0 24 24">${STATE_ICONS[icon]}</svg></span></span><div class="empty-title">${title}</div>${hint ? safeHtml`<div class="empty-hint">${hint}</div>` : ''}</div></td></tr>`);
}

function normalizeProgram(value) {
  return String(value || '').trim().toUpperCase();
}

function selectedProgram() {
  return normalizeProgram(q('apProgramFilter')?.value);
}

function resetProgramFilterControl() {
  const select = q('apProgramFilter');
  if (!select) return;
  select.innerHTML = `<option value="">${T.allPrograms}</option>`;
  select.value = '';
}

function syncProgramPills() {
  const selected = selectedProgram();
  document.querySelectorAll('#apPrograms .ap-prog-pill').forEach(btn => {
    const active = normalizeProgram(btn.dataset.program) === selected && selected !== '';
    btn.setAttribute('aria-pressed', active ? 'true' : 'false');
  });
}

function renderProgramControls(programBreakdown) {
  const entries = Object.entries(programBreakdown || {})
    .filter(([program]) => normalizeProgram(program))
    .sort((a, b) => Number(b[1]) - Number(a[1]) || String(a[0]).localeCompare(String(b[0])));

  const select = q('apProgramFilter');
  const previous = selectedProgram();
  if (select) {
    select.innerHTML = `<option value="">${T.allPrograms}</option>` + entries
      .map(([program, count]) => `<option value="${esc(normalizeProgram(program))}">${esc(program)} (${Number(count) || 0})</option>`)
      .join('');
    select.value = entries.some(([program]) => normalizeProgram(program) === previous)
      ? previous
      : '';
  }

  q('apPrograms').innerHTML = entries.length
    ? entries.map(([program, count]) => `
        <button type="button" class="ap-prog-pill" data-program="${esc(normalizeProgram(program))}"
                aria-pressed="false" onclick="setProgramFilter(this.dataset.program)">
          ${esc(program)} <span class="ap-prog-n">${Number(count) || 0}</span>
        </button>`).join('')
    : '<span class="ap-programs-none">—</span>';
  syncProgramPills();
}

function setProgramFilter(program) {
  const select = q('apProgramFilter');
  if (!select) return;
  const requested = normalizeProgram(program);
  const next = selectedProgram() === requested ? '' : requested;
  const valid = Array.from(select.options).some(option => normalizeProgram(option.value) === next);
  select.value = valid ? next : '';
  currentPage = 1;
  apFilter();
}

async function copyText(text, triggerBtn) {
  try {
    await navigator.clipboard.writeText(text);
    notify.success(T.copied);
    if (triggerBtn) {
      const orig = triggerBtn.innerHTML;  // keeps the icon, not only the label
      triggerBtn.textContent = IS_AR ? 'تم النسخ!' : 'Copied!';
      triggerBtn.disabled = true;
      setTimeout(() => { triggerBtn.innerHTML = orig; triggerBtn.disabled = false; }, 2000);
    }
  }
  catch { notify.warning(T.copyFailed); }
}

/* notify — provided by notify.js */

/* ═══════════════════════════════════════════════════════════════
   ADVISORS — the directory, the picker, and which one is open
   ═══════════════════════════════════════════════════════════════ */
/* A name can be missing: an import once stored it as the text "null", and the
   server sends "" for such placeholders. */
const advisorName = a => String(a?.full_name || '').trim() || T.unnamedAdvisor;
const advisorPrograms = a => String(a?.department || '').split(',').map(p => p.trim()).filter(Boolean).join(', ');
const currentAdvisor = () => advisors.find(a => String(a.advisor_id) === String(currentAdvisorId));

function findAdvisors(query) {
  const words = foldSearch(query).split(' ').filter(Boolean);
  return words.length ? advisors.filter(a => words.every(w => a.searchText.includes(w))) : advisors;
}

async function loadAdvisors() {
  /* No list, nothing to pick from: the field waits for it rather than say
     "no advisor matches" of names it does not have. */
  q('apAdvisorPicker').disabled = true;
  showTableState('apAdvisorTable', 'busy', T.loadingAdvisors);
  try {
    const res = await fetch('/report/advisors/');
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !Array.isArray(data.items)) {
      /* Said in the table, not only in a toast: a bare `return` here once left
         an empty page that explained nothing. */
      const msg = String(data?.error || data?.message || `HTTP ${res.status}`);
      showTableState('apAdvisorTable', 'alert', T.failedLoadAdvisors, msg);
      notify.error(T.failedLoadAdvisors, msg.slice(0, 120));
      return;
    }
    const collator = new Intl.Collator('ar', { numeric: true });
    advisors = data.items
      .map(a => ({ ...a, searchText: foldSearch(`${a.full_name || ''} ${advisorPrograms(a)} ${a.advisor_id}`) }))
      .sort((a, b) => collator.compare(foldSearch(a.full_name) || '\uffff', foldSearch(b.full_name) || '\uffff'));
    advisorsLoaded = true;
    renderDirectory();
    q('apAdvisorPicker').disabled = false;
    if (currentAdvisor()) showAdvisorInPicker();
  } catch {
    showTableState('apAdvisorTable', 'alert', T.failedLoadAdvisors, T.networkFailure);
    notify.error(T.failedLoadAdvisors);
  }
}

const advisorHref = id => `${location.pathname}?advisor_id=${encodeURIComponent(id)}`;

function renderDirectory() {
  /* A count of nobody is not news: it is drawn quietly, the rest in red. */
  const count = n => safeHtml`<span class="tnum ${n ? 'cr-gpa-lo fw-semibold' : 'text-t3'}">${n}</span>`;
  q('apAdvisorTable').querySelector('tbody').innerHTML = String(safeHtml`${advisors.map(a => safeHtml`<tr class="cr-row" data-advisor="${a.advisor_id}">
      <td><a class="cr-nm text-decoration-none" href="${advisorHref(a.advisor_id)}"><bdi>${advisorName(a)}</bdi></a></td>
      <td class="cr-prog">${advisorPrograms(a) || '—'}</td>
      <td class="tnum">${Number(a.student_count) || 0}</td>
      <td class="tnum">${a.avg_gpa == null ? '—' : Number(a.avg_gpa).toFixed(2)}</td>
      <td>${count(Number(a.low_gpa_count) || 0)}</td>
      <td>${count(Number(a.academic_warning_count) || 0)}</td>
    </tr>`)}`);
  filterDirectory();
}

/* Rows are hidden, not redrawn, so a search keeps the order they are sorted in. */
function filterDirectory() {
  if (!advisorsLoaded) return;
  const tbody = q('apAdvisorTable').querySelector('tbody');
  const shown = findAdvisors(q('apDirectorySearch').value);
  const ids = new Set(shown.map(a => String(a.advisor_id)));
  tbody.querySelectorAll('tr[data-advisor]').forEach(tr => tr.classList.toggle('d-none', !ids.has(tr.dataset.advisor)));
  tbody.querySelector('.ap-directory-none')?.remove();
  if (!shown.length) {
    const row = tbody.insertRow();
    row.className = 'ap-directory-none';
    const cell = row.insertCell();
    cell.colSpan = 6;
    const [title, hint] = advisors.length ? [T.noAdvisorMatches, T.noAdvisorHint] : [T.noAdvisors, T.noAdvisorsHint];
    cell.innerHTML = String(safeHtml`<div class="empty-state"><div class="empty-title">${title}</div><div class="empty-hint">${hint}</div></div>`);
  }
  q('apDirectoryCount').textContent = T.advisorCount(shown.length, shown.reduce((sum, a) => sum + (Number(a.student_count) || 0), 0));
}

/* One view at a time: the directory, or one advisor's students. */
function showView(portfolio) {
  q('apDirectory')?.classList.toggle('d-none', portfolio);
  q('apPortfolio').classList.toggle('d-none', !portfolio);
  q('apScope').classList.toggle('d-none', !portfolio);
}

/* The address says which advisor is open, so Back, a bookmark and a link work. */
function openFromAddress() {
  const params = new URLSearchParams(location.search);
  const id = (params.get('advisor_id') || params.get('advisor') || '').trim();
  closeDrawerNow();
  clearPortfolio();
  showView(Boolean(id));
  if (id) loadStudents(id);
}

function goToAdvisor(id) {
  history.pushState(null, '', id ? advisorHref(id) : location.pathname);
  openFromAddress();
  document.querySelector('.page-header')?.scrollIntoView({ block: 'start' });
}

/* ═══════════════════════════════════════════════════════════════
   LOAD STUDENTS
   ═══════════════════════════════════════════════════════════════ */
async function loadStudents(advisorId) {
  const loadGeneration = ++advisorLoadGeneration;
  rosterLoaded = false;
  currentAdvisorId = advisorId;
  currentPage = 1;
  batchSelected.clear();
  updateBatchBar();
  resetProgramFilterControl();
  q('apPrograms').innerHTML = '';

  showTableState('apTable', 'busy', T.loadingStudents);
  showAdvisorInPicker();

  try {
    /* `page_size` explicitly. Omitting it took the server default of 50, and
       the client's own PAGE_SIZE is also 50 — so its pager saw exactly one page
       and hid itself, and ten of sixty advisees were unreachable with no control
       to reach them.

       500 is the server's ceiling. The slice happens after the whole roster is
       built, so a larger page issues NO ADDITIONAL SQL QUERIES — measured, 8 at
       page_size=50 and 8 at 500. That is the whole of the measurement, and it is
       not the whole of the cost: Python enrichment, risk and recommendation
       computation, JSON serialisation, response bytes, browser memory and DOM
       filtering all still scale with the roster. 500 rows measured ~284 KB.

       THE CONTRACT this establishes, which is not arbitrary pagination:
         <= 500 advisees  fully interactive here — every row loaded, filtered,
                          sorted and paged client-side.
         >  500 advisees  the totals stay truthful (`data.count`), the screen says
                          plainly that it holds a prefix, and the COMPLETE roster
                          is reachable through the CSV export, which passes no
                          page_size and so returns everything.
       Genuine server-side paging would be needed to interact with row 501 in this
       table. No adviser is near that today (largest measured roster: 27). */
    const res = await fetch(
      `/report/students-by-advisor/?advisor_id=${encodeURIComponent(advisorId)}&page=1&page_size=${SERVER_PAGE_SIZE}`
    );
    const data = await res.json();
    if (loadGeneration !== advisorLoadGeneration) return;
    if (!res.ok || !Array.isArray(data?.items)) {
      const msg = String(data?.error || data?.message || `HTTP ${res.status}`);
      showTableState('apTable', 'alert', T.failedLoadStudents, msg);
      notify.error(T.failedLoadStudents, msg.slice(0,80));
      return;
    }
    if (!data.items.length && !data.advisor && !HIDE_ADVISOR_PICKER) {
      pickerText = '';
      q('apAdvisorPicker').value = '';
      showTableState('apTable', 'search', T.advisorNotFound, T.chooseAdvisorHint);
      return;
    }
    if (data.mapping_ready === false) {
      showTableState('apTable', 'alert', T.mappingNotReady);
      notify.warning(T.mappingNotReadyShort);
      return;
    }

    allStudents = data.items;
    rosterLoaded = true;
    summaryCache = data.summary || {};
    /* The server's count, NOT allStudents.length. The chips used to report the
       size of the slice, so a 60-student adviser read "50 students" beside an
       attention count of 60 — the page contradicting itself. */
    rosterTotal = Number.isFinite(data.count) ? data.count : allStudents.length;

    /* And if the roster genuinely exceeds what one request returns, say so
       rather than quietly showing a prefix. */
    const truncated = q('apTruncatedNote');
    if (truncated) {
      truncated.classList.toggle('d-none', rosterTotal <= allStudents.length);
      truncated.textContent = T.showingFirst(allStudents.length, rosterTotal);
    }
    q('apMetricsWrap').classList.remove('d-none');

    renderProgramControls(summaryCache.program_breakdown);
    updateCsvLink();
    apFilter();
    showAdvisorInPicker(data.advisor);
  } catch (err) {
    if (loadGeneration !== advisorLoadGeneration) return;
    showTableState('apTable', 'alert', T.failedLoadStudents, T.networkFailure);
    notify.error(T.networkFailure);
  }
}

/* The picker shows who is open; the roster's own answer names an advisor the
   directory does not list. */
let pickerText = '';
function showAdvisorInPicker(loaded = null) {
  const advisor = currentAdvisor() || loaded;
  /* An id alone is shown only once the roster has come without a name for it;
     before that the name may still be on its way. */
  pickerText = advisor ? advisorName(advisor) : rosterLoaded ? String(currentAdvisorId) : '';
  const input = q('apAdvisorPicker');
  if (document.activeElement !== input) input.value = pickerText;
}

function clearPortfolio() {
  advisorLoadGeneration++;
  currentAdvisorId = '';
  rosterLoaded = false;
  allStudents = [];
  summaryCache = {};
  filteredStudents = [];
  /* The next roster opens whole: not under the last one's search, filter or sort. */
  currentSort = null;
  clearTableSort(q('apTable'));
  q('apSearch').value = '';
  markFocus('all');
  batchSelected.clear();
  updateBatchBar();
  pickerText = '';
  q('apAdvisorPicker').value = '';
  q('apMetricsWrap').classList.add('d-none');
  showTableState('apTable', 'person', T.noAdvisorSelected, T.chooseAdvisorHint);
  q('apRowCount').classList.add('d-none');
  q('apShowing').innerHTML = '';
  q('apPagination').innerHTML = '';
  q('apInsights').innerHTML = '';
  q('apPrograms').innerHTML = '';
  q('apGpaChart').innerHTML = '';
  q('apTruncatedNote').classList.add('d-none');
  /* The chips' counts were the last roster's; updatePillCounts adds the next. */
  document.querySelectorAll('#apFilters .fb-dd-count').forEach(badge => badge.remove());
  q('apCopyHighRisk').classList.add('d-none');
  resetProgramFilterControl();
  /* No roster, no file: until the next one is loaded the link would still
     download the last advisor's students. */
  updateCsvLink();
}

/* ═══════════════════════════════════════════════════════════════
   METRICS — Fix #6, #7, #11, #12, #14
   ═══════════════════════════════════════════════════════════════ */
function updateMetrics() {
  const program = selectedProgram();
  const search = (q('apSearch')?.value || '').trim().toLowerCase();
  let scopedStudents = program
    ? allStudents.filter(student => normalizeProgram(student.program) === program)
    : allStudents;
  /* A search narrows the tiles too: they open the list they count, and the
     chips and rows already honour it ("High Risk 3" opened 1 row). */
  if (search) {
    scopedStudents = scopedStudents.filter(student =>
      String(student.student_id || '').toLowerCase().includes(search)
      || String(student.name || '').toLowerCase().includes(search));
  }
  const serverProgramSummary = program && !search ? summaryCache.program_summaries?.[program] : null;
  const s = search ? summarizeStudents(scopedStudents)
    : program ? (serverProgramSummary || summarizeStudents(scopedStudents)) : summaryCache;
  const scopedTotal = search ? scopedStudents.length
    : program ? Number(s.student_count ?? scopedStudents.length) : rosterTotal;

  q('mAttention').textContent = s.needs_attention_count || 0;
  q('mHighRisk').textContent = s.very_high_risk_count || 0;
  q('mStudents').textContent = scopedTotal;
  q('mAvgGpa').textContent = s.avg_gpa != null ? Number(s.avg_gpa).toFixed(2) : '—';
  q('mHpMissing').textContent = s.high_priority_missing_count || 0;
  /* Three red tiles all reading 0 is alarm without cause: an alert tile is
     coloured only while it counts somebody. */
  [['mAttention', s.needs_attention_count], ['mHighRisk', s.very_high_risk_count],
   ['mHpMissing', s.high_priority_missing_count]].forEach(([id, n]) => {
    q(id)?.closest('.mc')?.classList.toggle('is-zero', !Number(n));
  });

  /* Insights. High risk, low GPA and zero hours each already have a tile or a
     filter count; repeating them here said every number twice. */
  const twoPlus = Number(s.two_plus_high_priority_missing_count || 0);
  const chips = [];
  if (twoPlus > 0) chips.push(`<span class="ap-insight ap-insight-warn"><span class="i i-xxs" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg></span> ${T.hpMissing2Plus(twoPlus)}</span>`);
  q('apInsights').innerHTML = chips.join('');

  // GPA mini-chart
  buildGpaChart(scopedStudents, s.gpa_distribution);
}

function summarizeStudents(students) {
  const gpas = students
    .filter(student => student.gpa != null)
    .map(student => Number(student.gpa))
    .filter(Number.isFinite);
  const avgGpa = gpas.length
    ? Math.round((gpas.reduce((sum, gpa) => sum + gpa, 0) / gpas.length) * 1000) / 1000
    : null;

  return {
    avg_gpa: avgGpa,
    low_gpa_count: gpas.filter(gpa => gpa < 2).length,
    gpa_distribution: [
      gpas.filter(gpa => gpa < 2).length,
      gpas.filter(gpa => gpa >= 2 && gpa < 3).length,
      gpas.filter(gpa => gpa >= 3 && gpa < 3.5).length,
      gpas.filter(gpa => gpa >= 3.5).length,
    ],
    student_count: students.length,
    needs_attention_count: students.filter(student => student.needs_attention).length,
    very_high_risk_count: students.filter(isHighRisk).length,
    high_priority_missing_count: students.filter(student => student.has_high_priority_missing).length,
    zero_current_term_hours_count: students.filter(
      student => Number(student.current_term_registered_hours || 0) === 0
    ).length,
    two_plus_high_priority_missing_count: students.filter(student =>
      Array.isArray(student.high_priority_missing_courses)
      && student.high_priority_missing_courses.length >= 2
    ).length,
  };
}

function buildGpaChart(students = allStudents, serverBuckets = null) {
  const buckets = Array.isArray(serverBuckets) && serverBuckets.length === 4
    ? serverBuckets.map(value => Number(value) || 0)
    : [0, 0, 0, 0]; // <2, 2-3, 3-3.5, 3.5+
  if (!Array.isArray(serverBuckets) || serverBuckets.length !== 4) {
    students.forEach(s => {
      if (s.gpa == null) return;
      const g = Number(s.gpa);
      if (g < 2) buckets[0]++;
      else if (g < 3) buckets[1]++;
      else if (g < 3.5) buckets[2]++;
      else buckets[3]++;
    });
  }
  const chart = q('apGpaChart');
  const total = buckets.reduce((sum, n) => sum + n, 0);
  /* A 4% floor drew four stub bars titled "0 students" for a roster with no
     GPA at all — a chart of nothing that read as data. */
  q('apGpaLabels')?.classList.toggle('d-none', total === 0);
  chart.classList.toggle('is-empty', total === 0);
  if (total === 0) {
    chart.removeAttribute('aria-label');
    chart.setAttribute('role', 'note');
    chart.textContent = T.noGpaData;
    return;
  }
  chart.setAttribute('role', 'img');
  chart.setAttribute('aria-label', T.gpaChartLabel(buckets));
  const max = Math.max(...buckets, 1);
  const colors = ['ap-gpa-bar-danger', 'ap-gpa-bar-warn', 'ap-gpa-bar-ok', 'ap-gpa-bar-great'];
  chart.innerHTML = buckets.map((n, i) =>
    `<div class="ap-gpa-bar ${colors[i]}${n ? '' : ' is-zero'}" style="height:${Math.round(n / max * 100)}%" title="${T.nStudentsTitle(n)}"></div>`
  ).join('');
}

/* ═══════════════════════════════════════════════════════════════
   FILTER + RENDER — Fix #1, #4, #8, #10
   ═══════════════════════════════════════════════════════════════ */
/* The risk score at which a student is "high risk" — core/services/advisors.py
   HIGH_RISK_SCORE. The tile, its chip and Copy High-Risk IDs all use it. */
const HIGH_RISK_SCORE = 8;
const isHighRisk = s => Number(s.risk_score || 0) >= HIGH_RISK_SCORE;

function markFocus(focus) {
  currentFocus = focus;
  document.querySelectorAll('#apFilters .fb-dd, #apMetrics .mc-drill').forEach(control => {
    const on = control.dataset.focus === focus;
    control.classList.toggle('active', on);
    control.setAttribute('aria-pressed', on ? 'true' : 'false');
  });
}

function setFocus(btn) {
  markFocus(btn.dataset.focus);
  currentPage = 1;
  apFilter();
}

/* A tile opens the list it counts — through the chip, so there is one path. */
q('apMetrics')?.addEventListener('click', event => {
  const tile = event.target.closest('.mc-drill');
  if (!tile) return;
  /* A pressed tile un-presses back to All, as aria-pressed promises. */
  const focus = tile.classList.contains('active') ? 'all' : tile.dataset.focus;
  const chip = document.querySelector(`#apFilters .fb-dd[data-focus="${focus}"]`);
  if (chip) setFocus(chip);
  if (focus !== 'all') q('apTable').scrollIntoView({ behavior: 'smooth', block: 'start' });
});

/* What each header sorts by. `null` is no value: last, whichever way. */
const missingCourses = s => (Array.isArray(s.high_priority_missing_courses) ? s.high_priority_missing_courses : []);
const statusRank = s => {
  const { rank } = standing(s);
  return rank !== 0 && s.needs_attention ? 1 : rank;
};
const SORT_VALUES = {
  id:      s => Number(s.student_id) || 0,
  name:    s => String(s.name || '') || null,
  program: s => String(s.program || '') || null,
  status:  statusRank,
  gpa:     s => (s.gpa == null ? null : Number(s.gpa)),
  risk:    s => Number(s.risk_score || 0),
  hours:   s => Number(s.current_term_registered_hours || 0),
  missing: s => missingCourses(s).length,
};

function compareStudents(a, b) {
  if (currentSort) {
    const value = SORT_VALUES[currentSort.key];
    const av = value(a), bv = value(b);
    if (av === null || bv === null) {
      if (av !== bv) return av === null ? 1 : -1;
    } else {
      const order = typeof av === 'string' ? av.localeCompare(bv, undefined, { numeric: true }) : av - bv;
      if (order) return currentSort.dir === 'desc' ? -order : order;
    }
  }
  // The order a roster opens in, and the tie-break of every sort: attention first, then lowest GPA.
  const attA = a.needs_attention ? 1 : 0, attB = b.needs_attention ? 1 : 0;
  if (attA !== attB) return attB - attA;
  const gA = a.gpa == null ? 99 : Number(a.gpa), gB = b.gpa == null ? 99 : Number(b.gpa);
  if (gA !== gB) return gA - gB;
  return Number(a.student_id || 0) - Number(b.student_id || 0);
}

function apFilter() {
  if (!rosterLoaded) return;
  const search = (q('apSearch')?.value || '').trim().toLowerCase();
  const progFilter = selectedProgram();

  let rows = [...allStudents];

  if (search) {
    rows = rows.filter(s => String(s.student_id||'').toLowerCase().includes(search) || String(s.name||'').toLowerCase().includes(search));
  }
  if (progFilter) {
    rows = rows.filter(s => normalizeProgram(s.program) === progFilter);
  }
  if (currentFocus === 'attention') rows = rows.filter(s => s.needs_attention);
  else if (currentFocus === 'highrisk') rows = rows.filter(isHighRisk);
  else if (currentFocus === 'risk') rows = rows.filter(s => s.gpa != null && Number(s.gpa) < 2.0);
  else if (currentFocus === 'missing') rows = rows.filter(s => s.has_high_priority_missing);
  else if (currentFocus === 'zerohours') rows = rows.filter(s => Number(s.current_term_registered_hours || 0) === 0);

  rows.sort(compareStudents);

  filteredStudents = rows;
  syncProgramPills();
  updateMetrics();
  updateCsvLink();
  renderPage();
  updatePillCounts();
}

function updatePillCounts() {
  const search = (q('apSearch')?.value || '').trim().toLowerCase();
  const progFilter = selectedProgram();
  let base = [...allStudents];
  if (search) base = base.filter(s => String(s.student_id||'').toLowerCase().includes(search) || String(s.name||'').toLowerCase().includes(search));
  if (progFilter) base = base.filter(s => normalizeProgram(s.program) === progFilter);

  const counts = {
    all:       base.length,
    attention: base.filter(s => s.needs_attention).length,
    highrisk:  base.filter(isHighRisk).length,
    risk:      base.filter(s => s.gpa != null && Number(s.gpa) < 2.0).length,
    missing:   base.filter(s => s.has_high_priority_missing).length,
    zerohours: base.filter(s => Number(s.current_term_registered_hours || 0) === 0).length,
  };
  /* An action on nobody is not offered. */
  q('apCopyHighRisk').classList.toggle('d-none', !allStudents.some(isHighRisk));
  document.querySelectorAll('#apFilters .fb-dd').forEach(btn => {
    const key = btn.dataset.focus;
    let badge = btn.querySelector('.fb-dd-count');
    if (!badge) { badge = document.createElement('span'); badge.className = 'fb-dd-count'; btn.appendChild(badge); }
    badge.textContent = counts[key] ?? '';
  });
}

function renderPage() {
  const total = filteredStudents.length;
  const pages = Math.ceil(total / PAGE_SIZE) || 1;
  if (currentPage > pages) currentPage = pages;

  const start = (currentPage - 1) * PAGE_SIZE;
  const pageRows = filteredStudents.slice(start, start + PAGE_SIZE);

  q('apShowing').innerHTML = total === 0
    ? T.noStudentsMatch
    : T.showingRange(start + 1, Math.min(start + PAGE_SIZE, total), total);

  q('apRowCount').classList.toggle('d-none', total === 0);
  renderPagination(pages);
  renderTable(pageRows);
  syncCheckAll();
}

function renderPagination(pages) {
  const wrap = q('apPagination');
  if (pages <= 1) { wrap.innerHTML = ''; return; }
  let html = `<button class="pg-btn" onclick="goPage(${currentPage-1})" ${currentPage<=1?'disabled':''}>‹</button>`;
  for (let i = 1; i <= pages; i++) {
    if (pages > 7 && i > 2 && i < pages - 1 && Math.abs(i - currentPage) > 1) {
      if (i === 3 || i === pages - 2) html += '<span class="text-t3" style="padding:0 0.2rem">…</span>';
      continue;
    }
    html += `<button class="pg-btn ${i===currentPage?'active':''}" onclick="goPage(${i})">${i}</button>`;
  }
  html += `<button class="pg-btn" onclick="goPage(${currentPage+1})" ${currentPage>=pages?'disabled':''}>›</button>`;
  wrap.innerHTML = html;
}

function goPage(p) { currentPage = p; renderPage(); q('apTable').scrollIntoView({ behavior:'smooth', block:'start' }); }

/* Long names, first, second and last: the drawer has the whole name. */
function shortName(n) {
  const parts = String(n || '').trim().split(/\s+/).filter(Boolean);
  if (!parts.length) return '—';
  return parts.length > 3 ? `${parts[0]} ${parts[1]} ${parts[parts.length - 1]}` : parts.join(' ');
}

function attentionReasons(s) {
  const words = { low_gpa: T.lowGpa, high_priority_missing: T.hpMissing, zero_current_term_hours: T.zeroHours };
  return (Array.isArray(s.attention_reasons) ? s.attention_reasons : [])
    .map(r => words[r] || r).join(IS_AR ? '، ' : ', ');
}

const pill = (tone, text, title = '') =>
  safeHtml`<span class="pill-status ${tone}" title="${title}"><span class="pill-dot"></span>${text}</span>`;

/* The registrar's warning outranks everything the page works out for itself. */
function statusCell(s) {
  const { text, tone } = standing(s);
  const reasons = attentionReasons(s);
  if (tone === 'warning') return pill('pill-r', text, reasons);
  if (tone === 'other') return pill('pill-muted', text, reasons);
  if (s.needs_attention) return pill('pill-a', T.attention, reasons);
  return safeHtml`<span class="text-t3">${text}</span>`;
}

/* A score is coloured only when it says something: seventy green zeros do not. */
function riskCell(s) {
  const score = Number(s.risk_score || 0);
  if (score >= HIGH_RISK_SCORE) return pill('pill-r', score.toFixed(1));
  if (score >= 4) return pill('pill-a', score.toFixed(1));
  return safeHtml`<span class="tnum text-t3">${score.toFixed(1)}</span>`;
}

const gpaTone = g => (g < 2.0 ? 'cr-gpa-lo' : g < 3.0 ? 'cr-gpa-md' : 'cr-gpa-hi');
const MISSING_SHOWN = 2;

function studentRow(s) {
  const sid = String(s.student_id);
  const gpa = s.gpa == null ? null : Number(s.gpa);
  const hours = Number(s.current_term_registered_hours || 0);
  const codes = missingCourses(s).map(c => String(c.course_code || '—'));
  const more = codes.length - MISSING_SHOWN;
  const missing = codes.length
    ? safeHtml`<bdi class="font-mono" dir="ltr" title="${codes.join(', ')}">${codes.slice(0, MISSING_SHOWN).join(', ')}${more > 0 ? ` +${more}` : ''}</bdi>`
    : safeHtml`<span class="text-t3">—</span>`;
  return safeHtml`<tr class="cr-row ${sid === String(selectedSid) ? 'selected' : ''}" data-sid="${sid}" tabindex="0">
      <td><input type="checkbox" class="ap-check" aria-label="${T.selectStudent(sid)}"></td>
      <td><span class="cr-id">${sid}</span></td>
      <td><span class="cr-nm">${shortName(s.name)}</span></td>
      <td class="cr-prog">${s.program || '—'}</td>
      <td>${statusCell(s)}</td>
      <td>${gpa === null ? safeHtml`<span class="text-t3">—</span>` : safeHtml`<span class="cr-gpa ${gpaTone(gpa)}">${gpa.toFixed(2)}</span>`}</td>
      <td>${riskCell(s)}</td>
      <td><span class="tnum ${hours ? '' : 'cr-gpa-lo fw-semibold'}">${hours}</span></td>
      <td>${missing}</td>
    </tr>`;
}

function renderTable(rows) {
  if (!rows.length) {
    /* Nobody assigned is not nobody matching. */
    if (allStudents.length) showTableState('apTable', 'search', T.noStudentsMatch);
    else showTableState('apTable', 'person', (USER_ROLE === 'GENERAL_ACADEMIC_ADVISOR' || USER_ROLE === 'STAFF') ? T.noStudentsOfYours : T.noStudentsAssigned);
    return;
  }
  const tbody = q('apTable').querySelector('tbody');
  tbody.innerHTML = String(safeHtml`${rows.map(studentRow)}`);
  tbody.querySelectorAll('tr[data-sid]').forEach(tr => {
    tr.querySelector('.ap-check').checked = batchSelected.has(tr.dataset.sid);
  });
}

/* ═══════════════════════════════════════════════════════════════
   ROW → DRAWER
   ═══════════════════════════════════════════════════════════════ */
q('apTable').addEventListener('click', event => {
  const row = event.target.closest('tbody tr[data-sid]');
  if (!row || event.target.closest('button, a, input, label')) return;
  openDrawer(row.dataset.sid);
});
q('apTable').addEventListener('keydown', event => {
  if (!event.target.matches('tbody tr[data-sid]') || (event.key !== 'Enter' && event.key !== ' ')) return;
  event.preventDefault();
  openDrawer(event.target.dataset.sid);
});
q('apTable').addEventListener('change', event => {
  const row = event.target.closest('.ap-check') && event.target.closest('tbody tr[data-sid]');
  if (row) toggleBatch(row.dataset.sid, event.target.checked);
});

function openDrawer(sid) {
  const s = allStudents.find(x => String(x.student_id) === String(sid));
  if (!s) return;

  cancelGraduationRequest();
  graduationBaseline = 'registered_timetable';
  graduationGraphMode = 'term';
  graduationRenderedGraph = null;
  graduationBandLabels = {};
  selectedSid = sid;
  // Highlight row
  document.querySelectorAll('#apTable tbody tr.cr-row').forEach(r => r.classList.toggle('selected', r.dataset.sid == sid));

  const gpa = s.gpa == null ? '—' : Number(s.gpa).toFixed(2);
  const reasons = attentionReasons(s) || T.none;
  const hpList = missingCourses(s);
  const termPatternLabel = c => c.term_pattern === 'odd'
    ? T.oddPlanTerms
    : c.term_pattern === 'even'
      ? T.evenPlanTerms
      : T.currentTermPattern;
  const hpHtml = hpList.length
    ? safeHtml`<div class="table-wrap"><table class="table table-sm mb-0"><thead><tr><th scope="col">${T.course}</th><th scope="col">${T.score}</th><th scope="col">${T.planTermPattern}</th></tr></thead><tbody>${hpList.map(c => safeHtml`<tr><td>${c.course_code || '—'}</td><td>${Number(c.score || 0).toFixed(2)}</td><td>${termPatternLabel(c)}</td></tr>`)}</tbody></table></div>`
    : safeHtml`<span class="empty-note">${T.noHpMissing}</span>`;
  const icon = shape => safeHtml`<span class="i i-xs" aria-hidden="true"><svg viewBox="0 0 24 24">${shape}</svg></span>`;
  const fact = (label, value) => safeHtml`<div class="ap-drawer-kv-item"><div class="ap-drawer-kv-label">${label}</div>${value}</div>`;

  /* Most registration numbers ARE the student ID, which the header already says. */
  const sameNumber = String(s.registration_no || '') === String(sid);
  const plannerHref = `/planner/?student=${encodeURIComponent(sid)}`;
  const graduationHref = `/advisor-portfolio/students/${encodeURIComponent(sid)}/graduation/`;

  q('apDrawerWrap').innerHTML = String(safeHtml`
    <div class="ap-drawer-backdrop" onclick="closeDrawer()"></div>
    <div class="ap-drawer" role="dialog" aria-modal="true" aria-label="${T.studentDetails}">
      <button type="button" class="ap-drawer-close" onclick="closeDrawer()" aria-label="${T.close}">${icon(safeHtml`<line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/>`)}</button>
      <div class="ap-drawer-name">${s.name || '—'}</div>
      <div class="ap-drawer-id"><span class="ap-drawer-id-pill">ID: ${sid}</span> · ${s.program || '—'} · ${s.section || '—'}</div>

      ${s.needs_attention ? safeHtml`<div class="meta-banner meta-warn mb-3 d-flex align-items-center gap-2">${icon(STATE_ICONS.alert)}<span>${T.needsAttention}${reasons}</span></div>` : ''}

      <div class="ap-drawer-section">
        <div class="ap-drawer-section-title">${T.academicInfo}</div>
        <div class="ap-drawer-kv">
          ${fact(T.gpa, safeHtml`<strong>${gpa}</strong>`)}
          ${fact(T.riskScore, riskCell(s))}
          ${fact(T.status, standing(s).text)}
          ${sameNumber ? '' : fact(T.registrationNo, s.registration_no || '—')}
        </div>
      </div>

      <div class="ap-drawer-section">
        <div class="ap-drawer-section-title">${T.credits}</div>
        <div class="ap-drawer-kv">
          ${fact(T.termHours, safeHtml`<strong>${s.current_term_registered_hours || 0}</strong>`)}
          ${fact(T.earned, s.total_earned_credits || 0)}
          ${fact(T.registered, s.total_registered_credits || 0)}
        </div>
      </div>

      <div class="ap-drawer-section">
        <div class="ap-drawer-section-title">${T.highPriorityMissing}</div>
        ${hpHtml}
      </div>

      <div class="ap-drawer-actions">
        <a href="${plannerHref}" target="_blank" rel="noopener" class="btn btn-sm btn-outline-primary">${icon(safeHtml`<rect x="3" y="4" width="18" height="18" rx="2" ry="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/>`)} ${T.openPlanner}</a>
        <a class="btn btn-sm btn-outline-primary" id="apGraduationAction" href="${graduationHref}" target="_blank" rel="noopener">${icon(safeHtml`<path d="M3 3h18v18H3z"/><path d="M7 15l3-3 2 2 5-6"/>`)} ${T.graduationPlan}</a>
        <button type="button" class="btn btn-sm btn-export" onclick="copyText(selectedSid, this)" title="${IS_AR ? 'نسخ معرّف الطالب إلى الحافظة' : 'Copy student ID to clipboard'}">${T.copyId}</button>
        ${hpList.length ? safeHtml`<button type="button" class="btn btn-sm btn-export" onclick="copyHpCourses(selectedSid, this)" title="${IS_AR ? 'نسخ المقررات الناقصة إلى الحافظة' : 'Copy the missing courses to clipboard'}">${T.copyHpCourses}</button>` : ''}
      </div>
    </div>`);

  // Focus trap + Escape key
  drawerPreviousFocus = document.activeElement;
  document.addEventListener('keydown', drawerKeyHandler);
  // Focus close button after animation settles
  requestAnimationFrame(() => {
    const closeBtn = q('apDrawerWrap').querySelector('.ap-drawer-close');
    if (closeBtn) closeBtn.focus();
  });
}

let drawerPreviousFocus = null;

/* Leaving the view takes its drawer along, with no closing animation to wait for. */
function closeDrawerNow() {
  if (!q('apDrawerWrap').firstChild) return;
  cancelGraduationRequest();
  document.removeEventListener('keydown', drawerKeyHandler);
  drawerPreviousFocus = null;
  selectedSid = null;
  q('apDrawerWrap').replaceChildren();
}

function closeDrawer() {
  const wrap = q('apDrawerWrap');
  const drawer = wrap.querySelector('.ap-drawer');
  const backdrop = wrap.querySelector('.ap-drawer-backdrop');
  cancelGraduationRequest();
  graduationRenderedGraph = null;
  graduationBandLabels = {};
  if (drawer) drawer.classList.add('closing');
  if (backdrop) backdrop.classList.add('closing');
  setTimeout(() => {
    wrap.innerHTML = '';
    selectedSid = null;
    document.querySelectorAll('#apTable tbody tr.selected').forEach(r => r.classList.remove('selected'));
  }, 200);
  document.removeEventListener('keydown', drawerKeyHandler);
  if (drawerPreviousFocus) { drawerPreviousFocus.focus(); drawerPreviousFocus = null; }
}

function drawerKeyHandler(e) {
  if (e.key === 'Escape') { closeDrawer(); return; }
  if (e.key !== 'Tab') return;
  const drawer = q('apDrawerWrap').querySelector('.ap-drawer');
  if (!drawer) return;
  const FOCUSABLE = 'a[href],button:not([disabled]),input:not([disabled]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])';
  const els = Array.from(drawer.querySelectorAll(FOCUSABLE));
  if (!els.length) return;
  const first = els[0], last = els[els.length - 1];
  if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
  else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
}

/* ═══════════════════════════════════════════════════════════════
   GRADUATION PLAN — read-only, per-student drawer panel
   ═══════════════════════════════════════════════════════════════ */
function cancelGraduationRequest() {
  graduationRequestGeneration += 1;
  if (graduationRequestController) graduationRequestController.abort();
  graduationRequestController = null;
}

function openGraduationPlan(sid) {
  if (String(selectedSid) !== String(sid)) return;
  const panel = q('apGraduationPanel');
  const action = q('apGraduationAction');
  const drawer = q('apDrawerWrap')?.querySelector('.ap-drawer');
  if (!panel || !action || !drawer) return;

  if (!panel.hidden) {
    q(graduationBaseline === 'registered_timetable' ? 'apGradRegisteredTab' : 'apGradRecommendedTab')?.focus();
    return;
  }

  panel.hidden = false;
  action.setAttribute('aria-expanded', 'true');
  drawer.classList.add('ap-drawer--graduation');
  graduationBaseline = 'registered_timetable';
  selectGraduationBaseline('registered_timetable', { force: true, focus: false });
  requestAnimationFrame(() => q('apGradRegisteredTab')?.focus());
}

function graduationBaselineKeydown(event) {
  const tabs = Array.from(q('apGraduationPanel')?.querySelectorAll('[role="tab"]') || []);
  if (!tabs.length || !tabs.includes(event.target)) return;
  const current = tabs.indexOf(event.target);
  let next = null;
  if (event.key === 'ArrowRight' || event.key === 'ArrowDown') next = (current + 1) % tabs.length;
  else if (event.key === 'ArrowLeft' || event.key === 'ArrowUp') next = (current - 1 + tabs.length) % tabs.length;
  else if (event.key === 'Home') next = 0;
  else if (event.key === 'End') next = tabs.length - 1;
  if (next === null) return;
  event.preventDefault();
  const baseline = tabs[next].dataset.baseline;
  selectGraduationBaseline(baseline, { focus: true });
}

function selectGraduationBaseline(mode, options = {}) {
  if (!['registered_timetable', 'recommended_current_term'].includes(mode)) return;
  const panel = q('apGraduationPanel');
  const content = q('apGraduationContent');
  if (!panel || !content || panel.hidden) return;

  graduationBaseline = mode;
  const activeTab = mode === 'registered_timetable' ? q('apGradRegisteredTab') : q('apGradRecommendedTab');
  panel.querySelectorAll('[role="tab"]').forEach(tab => {
    const active = tab.dataset.baseline === mode;
    tab.classList.toggle('is-active', active);
    tab.setAttribute('aria-selected', String(active));
    tab.tabIndex = active ? 0 : -1;
  });
  q('apGraduationTabPanel')?.setAttribute('aria-labelledby', activeTab?.id || 'apGradRegisteredTab');
  if (options.focus) activeTab?.focus();

  const needsLoad = options.force || content.dataset.baseline !== mode;
  if (needsLoad) loadGraduationPlan(String(selectedSid), mode);
}

function retryGraduationPlan() {
  if (selectedSid == null) return;
  loadGraduationPlan(String(selectedSid), graduationBaseline);
}

function graduationApiMessage(payload, fallback) {
  if (!payload || typeof payload !== 'object') return fallback;
  const direct = payload.error || payload.message || payload.detail;
  if (typeof direct === 'string' && direct.trim()) return direct.trim();
  if (direct && typeof direct === 'object' && typeof direct.message === 'string') return direct.message;
  return fallback;
}

function unpackGraduationPayload(payload) {
  if (!payload || typeof payload !== 'object') return { report: null, presentation: {} };
  const containers = [payload];
  if (payload.data && typeof payload.data === 'object') containers.push(payload.data);
  if (payload.graduation && typeof payload.graduation === 'object') containers.push(payload.graduation);

  let report = null;
  const reportKeys = ['report', 'graduation_report', 'graduation'];
  containers.some(container => {
    for (const key of reportKeys) {
      const candidate = container[key];
      if (candidate && typeof candidate === 'object' && !Array.isArray(candidate)) {
        if ('term_plan' in candidate || 'planning_baseline_kind' in candidate || 'plan_courses_total' in candidate) {
          report = candidate;
          return true;
        }
      }
    }
    if ('term_plan' in container || 'planning_baseline_kind' in container || 'plan_courses_total' in container) {
      report = container;
      return true;
    }
    return false;
  });

  let presentation = {};
  for (const container of containers) {
    const candidate = container.presentation || container.graduation_presentation;
    if (candidate && typeof candidate === 'object' && !Array.isArray(candidate)) {
      presentation = candidate;
      break;
    }
  }
  if (!Object.keys(presentation).length && report?.presentation && typeof report.presentation === 'object') {
    presentation = report.presentation;
  }
  return { report, presentation };
}

function renderGraduationState(kind, message = '') {
  const content = q('apGraduationContent');
  if (!content) return;
  graduationRenderedGraph = null;
  graduationBandLabels = {};
  if (kind === 'loading') {
    content.innerHTML = `<div class="ap-grad-state ap-grad-state-loading" role="status">
      <span class="ap-grad-spinner" aria-hidden="true"></span><span>${T.loadingGraduation}</span>
    </div>`;
    return;
  }
  if (kind === 'error') {
    content.innerHTML = `<div class="ap-grad-state ap-grad-state-error" role="alert">
      <strong>${T.failedGraduation}</strong>
      ${message ? `<span>${esc(message)}</span>` : ''}
      <button type="button" class="ap-grad-retry" onclick="retryGraduationPlan()">${T.retry}</button>
    </div>`;
    return;
  }
  content.innerHTML = `<div class="ap-grad-state ap-grad-state-empty" role="status">${T.noGraduationData}</div>`;
}

async function loadGraduationPlan(sid, mode) {
  const content = q('apGraduationContent');
  if (!content || String(selectedSid) !== String(sid) || graduationBaseline !== mode) return;

  if (graduationRequestController) graduationRequestController.abort();
  graduationRequestGeneration += 1;
  const generation = graduationRequestGeneration;
  const controller = typeof AbortController === 'function' ? new AbortController() : null;
  graduationRequestController = controller;
  content.dataset.baseline = mode;
  renderGraduationState('loading');

  const endpoint = `/api/advisor-portfolio/students/${encodeURIComponent(sid)}/graduation/?baseline=${encodeURIComponent(mode)}`;
  try {
    const options = { headers: { Accept: 'application/json' }, credentials: 'same-origin' };
    if (controller) options.signal = controller.signal;
    const response = await fetch(endpoint, options);
    const payload = response.status === 204 ? null : await response.json().catch(() => ({}));
    if (
      generation !== graduationRequestGeneration
      || String(selectedSid) !== String(sid)
      || graduationBaseline !== mode
    ) return;
    if (payload?.code === 'GRADUATION_REPORT_UNAVAILABLE') {
      renderGraduationState('empty');
      return;
    }
    if (!response.ok || payload?.ok === false) {
      throw new Error(graduationApiMessage(payload, `HTTP ${response.status}`));
    }
    const { report, presentation } = unpackGraduationPayload(payload);
    if (!report) {
      renderGraduationState('empty');
      return;
    }
    renderGraduationReport(report, presentation);
  } catch (error) {
    if (error?.name === 'AbortError') return;
    if (
      generation !== graduationRequestGeneration
      || String(selectedSid) !== String(sid)
      || graduationBaseline !== mode
    ) return;
    renderGraduationState('error', error?.message || T.networkFailure);
  } finally {
    if (generation === graduationRequestGeneration) graduationRequestController = null;
  }
}

function graduationNumber(value) {
  if (value === null || value === undefined || value === '') return null;
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}

function graduationCourseRows(value) {
  return Array.isArray(value) ? value.filter(row => row && typeof row === 'object') : [];
}

function graduationCourseCode(row) {
  return String(row?.code || row?.course_code || '').trim().toUpperCase();
}

function renderGraduationCourseList(rows, emptyText) {
  if (!rows.length) return `<p class="ap-grad-muted">${emptyText}</p>`;
  return `<ul class="ap-grad-course-list">${rows.map(row => {
    const code = graduationCourseCode(row) || '—';
    const name = String(row.name || row.course_name || '').trim();
    const credits = graduationNumber(row.credits ?? row.credit_hours);
    return `<li>
      <bdi class="ap-grad-course-code" dir="ltr">${esc(code)}</bdi>
      ${name ? `<span class="ap-grad-course-name">${esc(name)}</span>` : ''}
      ${credits !== null ? `<span class="ap-grad-course-credits">${credits} ${T.termCredits}</span>` : ''}
    </li>`;
  }).join('')}</ul>`;
}

function renderGraduationTermCourses(term) {
  let rows = graduationCourseRows(term?.courses);
  if (!rows.length && Array.isArray(term?.course_codes)) {
    rows = term.course_codes.map(code => ({ code }));
  }
  if (!rows.length) return `<span class="ap-grad-wait-text">${T.waitingForPrereqs}</span>`;
  return `<ul class="ap-grad-term-courses">${rows.map(row => {
    const code = graduationCourseCode(row) || '—';
    const name = String(row.name || row.course_name || '').trim();
    const credits = graduationNumber(row.credits ?? row.credit_hours);
    return `<li><bdi dir="ltr">${esc(code)}</bdi>${name ? `<span>${esc(name)}</span>` : ''}${credits !== null ? `<small>${credits}</small>` : ''}</li>`;
  }).join('')}</ul>`;
}

function renderGraduationTermTable(report) {
  const terms = Array.isArray(report.term_plan) ? report.term_plan : [];
  if (!terms.length) return `<div class="ap-grad-state ap-grad-state-empty">${T.noFutureTerms}</div>`;
  const rows = terms.map((term, index) => {
    const courses = graduationCourseRows(term?.courses);
    const codes = Array.isArray(term?.course_codes) ? term.course_codes : [];
    const waiting = term?.waiting_term === true || (!courses.length && !codes.length);
    const sequence = graduationNumber(term?.sequence) ?? index + 1;
    const year = graduationNumber(term?.academic_year);
    const academicTerm = graduationNumber(term?.term);
    const credits = graduationNumber(term?.credits) ?? 0;
    return `<tr class="${waiting ? 'ap-grad-waiting-row' : ''}">
      <td>${sequence}</td>
      <td><bdi dir="ltr">${year ?? '—'}/${academicTerm ?? '—'}</bdi></td>
      <td><span class="ap-grad-term-state ${waiting ? 'is-waiting' : 'is-planned'}">${waiting ? T.waiting : T.planned}</span></td>
      <td>${renderGraduationTermCourses(term)}</td>
      <td>${credits}</td>
    </tr>`;
  }).join('');
  return `<div class="ap-grad-table-scroll" role="region" tabindex="0" aria-label="${T.fullTermPlan}">
    <table class="ap-grad-term-table">
      <caption class="visually-hidden">${T.fullTermPlan}</caption>
      <thead><tr>
        <th scope="col">${T.sequence}</th>
        <th scope="col">${T.academicTerm}</th>
        <th scope="col">${T.termState}</th>
        <th scope="col">${T.plannedCourses}</th>
        <th scope="col">${T.termCredits}</th>
      </tr></thead>
      <tbody>${rows}</tbody>
    </table>
  </div>`;
}

function renderGraduationBlockers(report, presentation) {
  const source = Array.isArray(report.unresolved_requirements)
    ? report.unresolved_requirements
    : (Array.isArray(presentation?.unresolved_requirements) ? presentation.unresolved_requirements : []);
  if (!source.length) {
    return `<div class="ap-grad-blocker-empty">${report.simulation_completed === false ? T.blockerDetailsMissing : T.noBlockers}</div>`;
  }
  return `<ul class="ap-grad-blockers">${source.map(row => {
    const code = graduationCourseCode(row) || '—';
    const name = String(row?.name || row?.course_name || '').trim();
    const prerequisites = Array.isArray(row?.missing_course_prerequisites)
      ? row.missing_course_prerequisites
      : (Array.isArray(row?.missing_prerequisites) ? row.missing_prerequisites : []);
    const gate = row?.credit_hour_gate && typeof row.credit_hour_gate === 'object' ? row.credit_hour_gate : null;
    const required = graduationNumber(gate?.required);
    const effective = graduationNumber(gate?.effective_in_scenario ?? gate?.effective);
    const remaining = graduationNumber(gate?.remaining);
    const details = [];
    if (prerequisites.length) {
      details.push(`${T.missingPrereqs}: ${prerequisites.map(value => esc(String(value).toUpperCase())).join(', ')}`);
    }
    if (gate && (required !== null || effective !== null || remaining !== null)) {
      details.push(`${T.creditGate}: ${T.required} ${required ?? '—'}, ${T.effective} ${effective ?? '—'}, ${T.remaining} ${remaining ?? '—'}`);
    }
    return `<li>
      <div><bdi class="ap-grad-course-code" dir="ltr">${esc(code)}</bdi>${name ? `<span>${esc(name)}</span>` : ''}</div>
      ${details.length ? `<p>${details.join(' · ')}</p>` : ''}
    </li>`;
  }).join('')}</ul>`;
}

function graduationPresentationGraph(report, presentation) {
  if (presentation?.graph && typeof presentation.graph === 'object') {
    return { graph: presentation.graph, labels: presentation.band_labels || {} };
  }
  if (report?.graduation_presentation?.graph && typeof report.graduation_presentation.graph === 'object') {
    return {
      graph: report.graduation_presentation.graph,
      labels: report.graduation_presentation.band_labels || {},
    };
  }
  if (report?.scenario_graph && typeof report.scenario_graph === 'object') {
    return { graph: report.scenario_graph, labels: {} };
  }
  return { graph: null, labels: {} };
}

function normalizeGraduationGraph(source) {
  if (!source || typeof source !== 'object') return null;
  const items = (Array.isArray(source.items) ? source.items : []).filter(row => (
    row && typeof row === 'object' && row.course_code && row.prerequisite_course_code
  ));
  const extraNodes = Array.from(new Set((Array.isArray(source.extraNodes) ? source.extraNodes : [])
    .map(code => String(code || '').trim().toUpperCase()).filter(Boolean)));
  items.forEach(row => {
    const course = String(row.course_code || '').trim().toUpperCase();
    const prerequisite = String(row.prerequisite_course_code || '').trim().toUpperCase();
    if (course && !extraNodes.includes(course)) extraNodes.push(course);
    if (prerequisite && !extraNodes.includes(prerequisite)) extraNodes.push(prerequisite);
  });
  if (!extraNodes.length) return null;

  const pickMap = (values, transform = value => value) => Object.fromEntries(
    Object.entries(values && typeof values === 'object' ? values : {})
      .filter(([code]) => extraNodes.includes(String(code).toUpperCase()))
      .map(([code, value]) => [String(code).toUpperCase(), transform(value)])
  );
  return {
    items: items.map(row => ({
      course_code: String(row.course_code).trim().toUpperCase(),
      prerequisite_course_code: String(row.prerequisite_course_code).trim().toUpperCase(),
    })),
    termOf: pickMap(source.termOf, value => {
      const number = graduationNumber(value);
      return number === null ? value : number;
    }),
    nameOf: pickMap(source.nameOf, value => String(value || '')),
    statusOf: pickMap(source.statusOf, value => String(value || '').toLowerCase()),
    extraNodes,
  };
}

/* Keep the unfinished path and its immediate completed prerequisites legible.
   If the plan is already complete, retain the full graph rather than showing an
   unexplained empty map. */
function focusGraduationGraph(source) {
  const graph = normalizeGraduationGraph(source);
  if (!graph) return null;
  const kept = new Set(graph.extraNodes.filter(code => graph.statusOf[code] !== 'passed'));
  if (!kept.size) return graph;
  graph.items.forEach(edge => {
    if (kept.has(edge.course_code) && graph.statusOf[edge.prerequisite_course_code] === 'passed') {
      kept.add(edge.prerequisite_course_code);
    }
  });
  const filterMap = values => Object.fromEntries(Object.entries(values || {}).filter(([code]) => kept.has(code)));
  return {
    items: graph.items.filter(edge => kept.has(edge.course_code) && kept.has(edge.prerequisite_course_code)),
    termOf: filterMap(graph.termOf),
    nameOf: filterMap(graph.nameOf),
    statusOf: filterMap(graph.statusOf),
    extraNodes: Array.from(kept),
  };
}

function localizeGraduationBand(value) {
  const label = String(value ?? '');
  if (label === 'Completed before the scenario') return IS_AR ? 'مجتاز قبل فصل البداية' : label;
  if (label.startsWith('Recommended starting term ')) {
    const term = label.slice('Recommended starting term '.length);
    return IS_AR ? `مقررات فصل البداية الموصى بها: ${term}` : `Recommended starting-term courses ${term}`;
  }
  if (label.startsWith('Registered timetable ')) {
    const term = label.slice('Registered timetable '.length);
    return IS_AR ? `الجدول المسجّل لفصل البداية: ${term}` : label;
  }
  if (label.startsWith('Planning baseline ')) {
    const term = label.slice('Planning baseline '.length);
    return IS_AR ? `فصل البداية: ${term}` : `Starting term ${term}`;
  }
  if (label.startsWith('Projected ')) {
    const term = label.slice('Projected '.length);
    return IS_AR ? `فصل تقديري: ${term}` : `Projected term ${term}`;
  }
  return label;
}

function graduationBandLabel(number) {
  const label = graduationBandLabels[String(number)];
  if (label !== undefined) return localizeGraduationBand(label);
  return IS_AR ? `الفصل ${number}` : `Term ${number}`;
}

function graduationGraphStrings() {
  return {
    termHeading: graduationBandLabel,
    pgNoTermBand: IS_AR ? 'خارج الفصول المرتبة' : 'Outside the projected terms',
    pgGateTip: hours => IS_AR ? `شرط الساعات المعتمدة: ${hours}` : `Credit-hour requirement: ${hours}`,
    pgInferredTip: IS_AR ? 'موضع تقديري' : 'Position inferred',
    pgTermTip: graduationBandLabel,
    pgGate: T.creditGate,
    pgInferred: IS_AR ? 'موضع تقديري' : 'inferred position',
    pgFoundation: IS_AR ? 'بداية السلسلة' : 'chain start',
    pgIntermediate: IS_AR ? 'وسط السلسلة' : 'chain middle',
    pgTerminal: IS_AR ? 'نهاية السلسلة' : 'chain end',
    pgHoverHint: IS_AR ? 'مرّر على مقرر لإبراز سلسلته' : 'hover to highlight a chain',
    pgPassed: IS_AR ? 'مجتاز قبل البداية' : 'completed before the scenario',
    pgStudying: IS_AR ? 'مسجّل ويُفترض اجتيازه' : 'registered; assumed passed',
    pgOpen: graduationBaseline === 'recommended_current_term'
      ? (IS_AR ? 'موصى به أو مخطط' : 'recommended or planned')
      : (IS_AR ? 'مخطط في السيناريو' : 'planned in the scenario'),
    pgLocked: IS_AR ? 'غير محلول' : 'unresolved',
    pgSameTermWarn: count => IS_AR
      ? `${count} علاقة متطلب داخل الفصل نفسه.`
      : `${count} prerequisite relation(s) within one projected term.`,
    pgBackwardWarn: count => IS_AR
      ? `${count} علاقة يظهر فيها المتطلب بعد المقرر.`
      : `${count} prerequisite relation(s) scheduled after their course.`,
  };
}

function renderGraduationGraphFallback(host) {
  if (!graduationRenderedGraph) return;
  const byTerm = new Map();
  graduationRenderedGraph.extraNodes.forEach(code => {
    const term = graduationNumber(graduationRenderedGraph.termOf[code]);
    const key = term === null ? Number.MAX_SAFE_INTEGER : term;
    if (!byTerm.has(key)) byTerm.set(key, []);
    byTerm.get(key).push(code);
  });
  const prerequisites = {};
  graduationRenderedGraph.items.forEach(edge => {
    if (!prerequisites[edge.course_code]) prerequisites[edge.course_code] = [];
    prerequisites[edge.course_code].push(edge.prerequisite_course_code);
  });
  host.innerHTML = `<div class="ap-grad-tree-fallback">${Array.from(byTerm.entries())
    .sort((a, b) => a[0] - b[0])
    .map(([term, codes]) => `<section>
      <h4>${term === Number.MAX_SAFE_INTEGER ? T.prerequisiteTree : graduationBandLabel(term)}</h4>
      <ul>${codes.sort().map(code => `<li>
        <bdi dir="ltr">${esc(code)}</bdi>
        ${prerequisites[code]?.length ? `<span>← ${prerequisites[code].map(item => esc(item)).join(', ')}</span>` : ''}
      </li>`).join('')}</ul>
    </section>`).join('')}</div>`;
}

function drawGraduationGraph() {
  const host = q('apGraduationGraph');
  if (!host || !graduationRenderedGraph) return;
  host.innerHTML = '';
  host.setAttribute('dir', 'ltr');
  if (!window.PrereqGraph?.render) {
    renderGraduationGraphFallback(host);
    return;
  }
  window.PrereqGraph.render(graduationRenderedGraph.items, host, {
    termOf: graduationRenderedGraph.termOf,
    nameOf: graduationRenderedGraph.nameOf,
    statusOf: graduationRenderedGraph.statusOf,
    extraNodes: graduationRenderedGraph.extraNodes,
    mode: graduationGraphMode,
    t: graduationGraphStrings(),
  });
}

function setGraduationGraphMode(mode) {
  if (!['term', 'depth'].includes(mode) || !graduationRenderedGraph) return;
  graduationGraphMode = mode;
  document.querySelectorAll('#apGraduationGraphModes [data-graph-mode]').forEach(button => {
    const active = button.dataset.graphMode === mode;
    button.classList.toggle('is-active', active);
    button.setAttribute('aria-pressed', String(active));
  });
  drawGraduationGraph();
}

function renderGraduationReport(report, presentation) {
  const content = q('apGraduationContent');
  if (!content) return;

  const total = graduationNumber(report.plan_courses_total);
  const passed = graduationNumber(report.plan_courses_passed);
  const percent = Math.max(0, Math.min(100, graduationNumber(report.percent_courses) ?? 0));
  const remainingCourses = graduationNumber(report.remaining_courses);
  const remainingCredits = graduationNumber(report.remaining_credits);
  const exactTerms = graduationNumber(
    report.estimated_terms_including_planning_baseline ?? report.estimated_terms_including_current
  );
  const lowerTerms = graduationNumber(
    report.lower_bound_terms_including_planning_baseline ?? report.lower_bound_terms_including_current
  );
  const exactAvailable = report.simulation_completed === true && exactTerms !== null;
  const displayedTerms = exactAvailable ? exactTerms : (lowerTerms !== null ? `≥ ${lowerTerms}` : '—');
  const baselineKind = report.planning_baseline_kind || graduationBaseline;
  const baselineCourses = graduationCourseRows(
    report.planning_baseline_courses_assumed_passed
      || report.planning_baseline?.courses_assumed_passed
      || report.current_courses_assumed_passed
  );
  const baselineYear = graduationNumber(
    report.planning_baseline_academic_year ?? report.planning_baseline?.academic_year
  );
  const baselineTerm = graduationNumber(report.planning_baseline_term ?? report.planning_baseline?.term);
  const baselineCredits = graduationNumber(
    report.planning_baseline_credits ?? report.planning_baseline?.credits ?? report.registered_credits_at_planning_baseline
  ) ?? 0;
  const provenanceLabel = baselineKind === 'recommended_current_term'
    ? T.recommendedProvenance
    : T.registeredProvenance;
  const provenanceDescription = baselineKind === 'recommended_current_term'
    ? T.recommendedExplanation
    : T.registeredExplanation;
  const graphData = graduationPresentationGraph(report, presentation);
  graduationRenderedGraph = focusGraduationGraph(graphData.graph);
  graduationBandLabels = graphData.labels && typeof graphData.labels === 'object' ? graphData.labels : {};
  graduationGraphMode = 'term';

  content.innerHTML = `
    <section class="ap-grad-section" aria-labelledby="apGradSummaryTitle">
      <h3 id="apGradSummaryTitle">${T.progressSummary}</h3>
      <div class="ap-grad-summary-grid">
        <div class="ap-grad-metric"><span>${T.program}</span><strong>${esc(report.program || '—')}</strong></div>
        <div class="ap-grad-metric"><span>${T.planProgress}</span><strong>${passed ?? '—'} / ${total ?? '—'}</strong><small>${percent}%</small></div>
        <div class="ap-grad-metric"><span>${T.coursesRemaining}</span><strong>${remainingCourses ?? '—'}</strong></div>
        <div class="ap-grad-metric"><span>${T.creditsRemaining}</span><strong>${remainingCredits ?? '—'}</strong></div>
        <div class="ap-grad-metric ap-grad-metric-emphasis"><span>${T.projectedTerms}</span><strong>${displayedTerms}</strong><small>${exactAvailable ? T.exactEstimate : T.incompleteEstimate}</small></div>
      </div>
      <div class="ap-grad-progress" role="progressbar" aria-label="${T.planProgress}" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${percent}">
        <span style="width:${percent}%"></span>
      </div>
    </section>

    <section class="ap-grad-section" aria-labelledby="apGradBaselineTitle">
      <h3 id="apGradBaselineTitle">${T.planningBaseline}</h3>
      <div class="ap-grad-provenance">
        <div><strong>${provenanceLabel}</strong><p>${provenanceDescription}</p></div>
        <dl>
          <div><dt>${T.planningTerm}</dt><dd><bdi dir="ltr">${baselineYear ?? '—'}/${baselineTerm ?? '—'}</bdi></dd></div>
          <div><dt>${T.baselineCredits}</dt><dd>${baselineCredits}</dd></div>
        </dl>
      </div>
      <h4>${T.baselineCourses}</h4>
      ${renderGraduationCourseList(baselineCourses, T.noBaselineCourses)}
    </section>

    <section class="ap-grad-section" aria-labelledby="apGradTermsTitle">
      <h3 id="apGradTermsTitle">${T.fullTermPlan}</h3>
      ${renderGraduationTermTable(report)}
    </section>

    <section class="ap-grad-section" aria-labelledby="apGradBlockersTitle">
      <h3 id="apGradBlockersTitle">${T.unresolvedBlockers}</h3>
      ${renderGraduationBlockers(report, presentation)}
    </section>

    <section class="ap-grad-section" aria-labelledby="apGradGraphTitle">
      <div class="ap-grad-graph-head">
        <h3 id="apGradGraphTitle">${T.prerequisiteTree}</h3>
        ${graduationRenderedGraph ? `<div class="ap-grad-graph-modes" id="apGraduationGraphModes" role="group" aria-label="${T.prerequisiteTree}">
          <button type="button" class="is-active" data-graph-mode="term" aria-pressed="true" onclick="setGraduationGraphMode('term')">${T.byProjectedTerm}</button>
          <button type="button" data-graph-mode="depth" aria-pressed="false" onclick="setGraduationGraphMode('depth')">${T.byPrerequisiteChain}</button>
        </div>` : ''}
      </div>
      ${graduationRenderedGraph
        ? `<div class="ap-grad-graph-scroll" role="region" tabindex="0" aria-label="${T.graphLabel}"><div class="ap-grad-graph" id="apGraduationGraph" role="img" aria-label="${T.graphLabel}"></div></div>`
        : `<div class="ap-grad-state ap-grad-state-empty">${T.noPrerequisiteTree}</div>`}
    </section>`;

  if (graduationRenderedGraph) requestAnimationFrame(drawGraduationGraph);
}

function copyHpCourses(sid, triggerBtn) {
  const s = allStudents.find(x => String(x.student_id) === String(sid));
  if (!s) return;
  const courses = Array.isArray(s.high_priority_missing_courses) ? s.high_priority_missing_courses : [];
  const txt = courses.map(c => `${c.course_code}(${Number(c.score||0).toFixed(2)})`).join(', ');
  copyText(txt, triggerBtn);
}

/* ═══════════════════════════════════════════════════════════════
   BATCH SELECTION — Fix #15
   ═══════════════════════════════════════════════════════════════ */
function toggleBatch(sid, checked) {
  if (checked) batchSelected.add(String(sid));
  else batchSelected.delete(String(sid));
  updateBatchBar();
  syncCheckAll();
}

/* The header box speaks for the rows on this page, whichever page it is. */
function syncCheckAll() {
  const boxes = Array.from(document.querySelectorAll('#apTable tbody .ap-check'));
  const ticked = boxes.filter(cb => cb.checked).length;
  q('apCheckAll').checked = boxes.length > 0 && ticked === boxes.length;
  q('apCheckAll').indeterminate = ticked > 0 && ticked < boxes.length;
}

function toggleAllChecks(master) {
  const cbs = document.querySelectorAll('#apTable tbody .ap-check');
  cbs.forEach(cb => {
    const tr = cb.closest('tr');
    const sid = tr?.dataset?.sid;
    if (sid) { cb.checked = master.checked; if (master.checked) batchSelected.add(sid); else batchSelected.delete(sid); }
  });
  updateBatchBar();
}

function clearBatch() {
  batchSelected.clear();
  document.querySelectorAll('#apTable tbody .ap-check').forEach(cb => cb.checked = false);
  syncCheckAll();
  updateBatchBar();
}

function updateBatchBar() {
  q('apBatchCount').textContent = batchSelected.size;
  q('apBatchBar').classList.toggle('active', batchSelected.size > 0);
}

function copySelectedIds(triggerBtn) {
  if (!batchSelected.size) return;
  copyText(Array.from(batchSelected).join(','), triggerBtn);
}

function exportSelectedCsv() {
  if (!batchSelected.size) { notify.warning(T.noStudentsSelected); return; }
  const selected = allStudents.filter(s => batchSelected.has(String(s.student_id)));
  const header = 'student_id,name,program,section,gpa,risk_score,needs_attention,has_hp_missing,term_hours';
  const rows = selected.map(s => [s.student_id,`"${s.name||''}"`,s.program||'',s.section||'',s.gpa??'',s.risk_score||0,s.needs_attention?1:0,s.has_high_priority_missing?1:0,s.current_term_registered_hours||0].join(','));
  const csv = '\ufeff' + header + '\n' + rows.join('\n');
  const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = `portfolio_selected_${new Date().toISOString().slice(0,10)}.csv`;
  a.click();
  URL.revokeObjectURL(a.href);
  notify.success(T.exportedStudents(selected.length));
}

/* ═══════════════════════════════════════════════════════════════
   COPY IDS + CSV LINK — Fix #5
   ═══════════════════════════════════════════════════════════════ */
function copyFilteredIds(triggerBtn) {
  if (!filteredStudents.length) { notify.warning(T.noStudentsCopy); return; }
  copyText(filteredStudents.map(s => s.student_id).join(','), triggerBtn);
}

function copyHighRiskIds(triggerBtn) {
  const ids = allStudents.filter(isHighRisk).map(s => s.student_id);
  if (!ids.length) { notify.warning(T.noHighRisk); return; }
  copyText(ids.join(','), triggerBtn);
}

function updateCsvLink() {
  if (!currentAdvisorId) { q('apCsvLink').href = '#'; return; }
  const search = (q('apSearch')?.value || '').trim();
  const prog = (q('apProgramFilter')?.value || '').trim();
  q('apCsvLink').href = `/export/students-by-advisor.csv?advisor_id=${encodeURIComponent(currentAdvisorId)}&search=${encodeURIComponent(search)}&focus=${encodeURIComponent(currentFocus)}&program_filter=${encodeURIComponent(prog)}`;
}

/* wireSortableTable — provided by shared-ux.js */

/* ═══════════════════════════════════════════════════════════════
   KEYBOARD NAVIGATION — Fix #13
   ═══════════════════════════════════════════════════════════════ */
document.addEventListener('keydown', e => {
  // Nested widgets (notably the graduation baseline tabs) own their arrow keys.
  if (e.defaultPrevented) return;
  // Ignore if typing in input
  if (['INPUT','TEXTAREA','SELECT'].includes(e.target.tagName)) return;

  const rows = Array.from(document.querySelectorAll('#apTable tbody tr[data-sid]'));
  if (!rows.length) return;

  const currentIdx = rows.findIndex(r => r.dataset.sid == selectedSid);

  if (e.key === 'ArrowDown' || e.key === 'j') {
    e.preventDefault();
    const next = currentIdx < rows.length - 1 ? currentIdx + 1 : 0;
    openDrawer(rows[next].dataset.sid);
    rows[next].scrollIntoView({ block: 'nearest' });
  } else if (e.key === 'ArrowUp' || e.key === 'k') {
    e.preventDefault();
    const prev = currentIdx > 0 ? currentIdx - 1 : rows.length - 1;
    openDrawer(rows[prev].dataset.sid);
    rows[prev].scrollIntoView({ block: 'nearest' });
  } else if (e.key === 'Escape') {
    closeDrawer();
  }
});

/* Debounced filter wrappers — debounce() provided by shared-ux.js */
const debouncedApFilter = debounce(() => { currentPage = 1; apFilter(); }, 250);

/* The options come from this roster, so an exact program can be selected without
   guessing whether AI and AI2 (or DS and DS2) are separate curricula. */
q('apProgramFilter').addEventListener('change', () => {
  currentPage = 1;
  apFilter();
});

/* ═══════════════════════════════════════════════════════════════
   INIT
   ═══════════════════════════════════════════════════════════════ */
/* The roster is paged, so its headers sort the roster, not the fifty rows drawn. */
wireSortableTable('apTable', {
  onSort: sort => { currentSort = sort; currentPage = 1; apFilter(); },
});

/* Mobile card layout for ≤768px */
wireMobileCards('apTable', {
  labels: IS_AR
    ? ['', 'المعرف', '', 'البرنامج', 'الحالة', 'المعدل', 'المخاطر', 'ساعات الفصل', 'مقررات ناقصة']
    : ['', 'ID', '', 'Program', 'Status', 'GPA', 'Risk', 'Term hours', 'Missing courses'],
  primaryCols: [2],
  hideCols: [0],
});

/* The values the template writes, NOT their names.
 *
 * These were `'userRole'` and `'userAdvisorId'` — the identifiers as string
 * literals — so the test below was `'userRole' === 'ADVISOR'`, false for
 * everyone, and no adviser has ever taken the own-portfolio branch.
 *
 * It was a DEAD END, not a degraded path. `advisor_portfolio.html` puts `d-none`
 * on the adviser bar for exactly `role == 'ADVISOR'`, so the else branch fell
 * through to a picker the same user could not see: an empty table telling them
 * to "choose an advisor above", pointing at nothing.
 *
 * `typeof` rather than a bare reference: these are `const` in a separate inline
 * <script>, so a template edit that drops that block would throw a ReferenceError
 * at the top level of this file and take the rest of the page's JavaScript with
 * it. Degrading to the picker is the safe failure.
 */
const USER_ROLE = typeof userRole === 'string' ? userRole : '';
const USER_ADVISOR_ID = typeof userAdvisorId === 'string' ? userAdvisorId : '';

const HIDE_ADVISOR_PICKER =
  typeof hideAdvisorPicker === 'boolean' ? hideAdvisorPicker : false;

if (HIDE_ADVISOR_PICKER) {
  // Advisor role: their own students, immediately
  loadStudents(USER_ADVISOR_ID);
} else if (q('apDirectory')) {
  // Super admin / general advisor: the directory, or the advisor the address names
  wireSortableTable('apAdvisorTable');
  wireMobileCards('apAdvisorTable', {
    labels: IS_AR
      ? ['', 'البرامج', 'الطلاب', 'متوسط المعدل', 'معدل أقل من 2.0', 'إنذار أكاديمي']
      : ['', 'Programs', 'Students', 'Avg GPA', 'GPA below 2.0', 'Academic warning'],
    primaryCols: [0],
  });
  wireSearchPicker(q('apAdvisorPicker'), q('apAdvisorResults'), {
    find: findAdvisors,
    render: a => safeHtml`<div class="im-ac-main"><strong><bdi>${advisorName(a)}</bdi></strong></div><div class="im-ac-sub"><bdi>${advisorPrograms(a) || '—'}</bdi> · ${T.studentCount(Number(a.student_count) || 0)}</div>`,
    pick: a => { if (a !== currentAdvisor()) goToAdvisor(a.advisor_id); },
    current: () => pickerText,
    isCurrent: a => a === currentAdvisor(),
    empty: T.noAdvisorMatches,
  });
  q('apDirectorySearch').addEventListener('input', filterDirectory);
  /* The name is a real link: a plain click stays in the page, any other click
     (a new tab, a copy of the address) is the browser's. */
  const plainClick = e => e.button === 0 && !e.metaKey && !e.ctrlKey && !e.shiftKey && !e.altKey;
  q('apAdvisorTable').addEventListener('click', e => {
    const row = e.target.closest('tr[data-advisor]');
    if (!row || !plainClick(e)) return;
    e.preventDefault();
    goToAdvisor(row.dataset.advisor);
  });
  q('apAllAdvisors').addEventListener('click', e => {
    if (!plainClick(e)) return;
    e.preventDefault();
    goToAdvisor('');
  });
  window.addEventListener('popstate', openFromAddress);
  /* The address decides the view, so it does not wait for the list: a link to
     one advisor used to show the directory until every advisor had loaded. */
  openFromAddress();
  loadAdvisors();
}

/* Mark sidebar link active */
document.querySelectorAll('.sidebar .nav-link').forEach(link => {
  if (link.getAttribute('href') === '/advisor-portfolio/') link.classList.add('active');
});
