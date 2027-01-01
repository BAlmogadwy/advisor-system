/* page-advisor-portfolio.js: an advisor's students, and the list of advisors.

   One answer of the server holds all the students of an advisor. This page searches, filters, sorts
   and pages them by itself, and fills the panel beside the list from the row that is open. */
let allStudents = [];
let summaryCache = {};
//: What the courses are called, by program and code.
let courseNames = {};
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
//: How many rows to ask the server for, not how many to show: the ceiling in advisor_views.py.
const SERVER_PAGE_SIZE = 500;
//: The server's own total, which is not the same as the number of rows received.
let rosterTotal = 0;
let batchSelected = new Set();
//: The student who is open, beside the list or in the dialog.
let selectedSid = null;
let advisorLoadGeneration = 0;

const IS_AR = document.documentElement.lang === 'ar';
const PAGE = document.querySelector('main[data-page="advisor-portfolio"]');
/* The risk score at which a student is "high risk": core/services/advisors.py HIGH_RISK_SCORE. */
const HIGH_RISK_SCORE = 8;

const countOfStudents = n => {
  const said = n.toLocaleString('en-US');
  return IS_AR
    ? pluralAr(n, { zero: 'لا طلاب', one: 'طالب واحد', two: 'طالبان', few: `${said} طلاب`, many: `${said} طالبًا`, other: `${said} طالب` })
    : `${said} student${n === 1 ? '' : 's'}`;
};

const T = {
  copied:             IS_AR ? 'تم النسخ'                            : 'Copied to clipboard',
  copiedShort:        IS_AR ? 'تم النسخ!'                           : 'Copied!',
  copyFailed:         IS_AR ? 'فشل النسخ — استخدم Ctrl+C'           : 'Copy failed — use Ctrl+C',

  // The advisors
  loadingAdvisors:    IS_AR ? 'جارٍ تحميل المرشدين…'                : 'Loading advisors…',
  failedLoadAdvisors: IS_AR ? 'تعذّر تحميل قائمة المرشدين'          : 'Failed to load the advisor list',
  noAdvisors:         IS_AR ? 'لا يوجد مرشدون لعرضهم'               : 'No advisors to show',
  noAdvisorsHint:     IS_AR ? 'قد لا يكون لحسابك أقسام مسندة. راجع مدير النظام.' : 'Your account may have no departments assigned. Ask a system administrator.',
  noAdvisorMatches:   IS_AR ? 'لا يوجد مرشد مطابق'                  : 'No advisor matches',
  noAdvisorHint:      IS_AR ? 'جرّب جزءًا من الاسم أو رمز البرنامج.' : 'Try part of the name, or a program code.',
  unnamedAdvisor:     IS_AR ? 'بدون اسم'                            : 'No name on record',
  advisorCount:    (n, total) => IS_AR
    ? pluralAr(n, { zero: 'لا مرشدين', one: 'مرشد واحد', two: 'مرشدان', few: '{n} مرشدين', many: '{n} مرشدًا', other: '{n} مرشد' }) + '، ' + countOfStudents(total)
    : `${n} advisor${n === 1 ? '' : 's'}, ${countOfStudents(total)}`,

  // The students of one
  loadingStudents:    IS_AR ? 'جارٍ تحميل الطلاب…'                  : 'Loading students…',
  failedLoadStudents: IS_AR ? 'تعذّر تحميل الطلاب'                  : 'Failed to load students',
  networkFailure:     IS_AR ? 'خطأ في الاتصال'                       : 'Network failure',
  mappingNotReady:    IS_AR ? 'ربط الطلاب بالمرشدين غير جاهز بعد.'  : 'Student-advisor mapping is not ready yet.',
  mappingNotReadyShort: IS_AR ? 'الربط غير جاهز'                    : 'Mapping not ready',
  advisorNotFound:    IS_AR ? 'لم يُعثر على هذا المرشد'              : 'Advisor not found',
  noAdvisorSelected:  IS_AR ? 'لم يتم اختيار مرشد'                  : 'No advisor selected',
  chooseAdvisorHint:  IS_AR ? 'اختر مرشدًا أعلاه لتحميل قائمة طلابه' : 'Choose an advisor above to load their roster',
  /* A department head is sent only their departments' students, so an empty
     answer says nothing about the others. */
  noStudentsOfYours:  IS_AR ? 'لا يوجد طلاب من أقسامك مسندون إلى هذا المرشد' : 'No students of your departments are assigned to this advisor',
  noStudentsAssigned: IS_AR ? 'لا يوجد طلاب مسندون إلى هذا المرشد'  : 'No students are assigned to this advisor',
  noStudentsMatch:    IS_AR ? 'لم يُعثر على طلاب مطابقين'           : 'No students match filters',
  showingFirst:    (n, total) => IS_AR
    ? `يُعرض أول ${n} من ${total} طالبًا في هذا الجدول. تصدير CSV يشمل القائمة كاملة.`
    : `This table holds the first ${n} of ${total} students. The CSV export covers the full list.`,
  showingRange:    (from, to, total) => IS_AR
    ? safeHtml`<bdi dir="ltr">${from}–${to}</bdi> من ${total}`
    : safeHtml`${from}–${to} of ${total}`,
  twoPlus:            IS_AR ? 'ينقصهم مقرران فأكثر'                  : 'Missing 2 or more',
  previousPage:       IS_AR ? 'الصفحة السابقة'                       : 'Previous page',
  nextPage:           IS_AR ? 'الصفحة التالية'                       : 'Next page',
  selectStudent:   (id) => IS_AR ? `تحديد الطالب ${id}`              : `Select student ${id}`,
  allPrograms:        IS_AR ? 'الكل'                                : 'All',

  // What a figure is, where the rows are blocks and their columns have no heads
  gpa:                IS_AR ? 'المعدل'                               : 'GPA',
  risk:               IS_AR ? 'الخطورة'                              : 'Risk',
  hoursOf:            IS_AR ? 'الساعات'                              : 'Hours',
  missing:            IS_AR ? 'ناقصة'                                : 'Missing',
  waiting:            IS_AR ? 'ينتظر'                                : 'Waiting',

  // The GPA at the foot of the list
  noGpaData:          IS_AR ? 'لا توجد معدلات بعد'                  : 'No GPA data yet',
  gpaRanges:          IS_AR
    ? ['أقل من 2', safeHtml`<bdi dir="ltr">2–3</bdi>`, safeHtml`<bdi dir="ltr">3–3.5</bdi>`, '3.5 فأكثر']
    : ['below 2', '2–3', '3–3.5', '3.5 and up'],
  average:            IS_AR ? 'المتوسط'                              : 'Average',

  // How a student stands
  lowGpa:             IS_AR ? 'المعدل منخفض'                         : 'Low GPA',
  noHours:            IS_AR ? 'بلا ساعات'                            : 'No hours',
  behind:             IS_AR ? 'متأخر عن الخطة'                       : 'Behind',
  male:               IS_AR ? 'طالب'                                 : 'Male',
  female:             IS_AR ? 'طالبة'                                : 'Female',

  // What a student waits for
  today:              IS_AR ? 'اليوم'                                : 'Today',
  days:            (n) => IS_AR
    ? pluralAr(n, { one: 'يوم واحد', two: 'يومان', few: '{n} أيام', many: '{n} يومًا', other: '{n} يوم' })
    : `${n} day${n === 1 ? '' : 's'}`,
  requests:           IS_AR ? 'تعديل الجدول'                         : 'Timetable change',
  feedback:           IS_AR ? 'ملاحظة على الجدول'                    : 'Timetable feedback',
  questions:          IS_AR ? 'سؤال'                                 : 'Question',
  comma:              IS_AR ? '، '                                   : ', ',

  // The open student
  gpaBelow:           IS_AR ? 'المعدل أقل من 2.0'                    : 'GPA below 2.0',
  noRegisteredHours:  IS_AR ? 'بلا ساعات مسجّلة'                     : 'No registered hours',
  hours:           (n) => IS_AR
    ? pluralAr(n, { zero: 'بلا ساعات مسجّلة', one: 'ساعة واحدة', two: 'ساعتان', few: '{n} ساعات', many: '{n} ساعة', other: '{n} ساعة' })
    : n ? `${n} hour${n === 1 ? '' : 's'}` : 'No registered hours',
  patterns: {
    odd:  IS_AR ? 'تُفحص مقررات فصول الخطة الفردية فقط (1، 3، 5، 7)، لأن الفصل الحالي فردي.'
      : 'Only courses of the odd plan terms (1, 3, 5, 7) are looked at, as this term is an odd one.',
    even: IS_AR ? 'تُفحص مقررات فصول الخطة الزوجية فقط (2، 4، 6، 8)، لأن الفصل الحالي زوجي.'
      : 'Only courses of the even plan terms (2, 4, 6, 8) are looked at, as this term is an even one.',
  },

  // Copy and export
  noStudentsSelected: IS_AR ? 'لم يتم اختيار طلاب'                  : 'No students selected',
  exportedStudents:(n) => IS_AR ? `تم تصدير ${countOfStudents(n)}`   : `Exported ${countOfStudents(n)}`,
  noStudentsCopy:     IS_AR ? 'لا يوجد طلاب للنسخ'                   : 'No students to copy',
  noHighRisk:         IS_AR ? 'لا يوجد طلاب بخطورة عالية'            : 'No high-risk students',
};

/* ── The registrar's standing, in words: short for the list, and whole ──
   `tone` decides how loudly the Status column says it, `rank` where it sorts:
   what needs a person first. A status that is not listed is shown as recorded, written
   to be read: the registrar keeps them in capitals. */
const STANDINGS = {
  'ACTIVE':                           IS_AR ? ['منتظم'] : ['Active'],
  'GRADUATION EXPECTED':              IS_AR ? ['متوقع تخرجه'] : ['Graduation expected'],
  'ACTIVE WITH ACADEMIC WARNING 1':   IS_AR ? ['إنذار 1', 'إنذار أكاديمي 1'] : ['Warning 1', 'Academic warning 1'],
  'ACTIVE WITH ACADEMIC WARNING 2':   IS_AR ? ['إنذار 2', 'إنذار أكاديمي 2'] : ['Warning 2', 'Academic warning 2'],
  'ACTIVE WITH LAST ACADEMIC WARNING': IS_AR ? ['إنذار أخير', 'إنذار أكاديمي أخير'] : ['Final warning', 'Final academic warning'],
  'ACTIVE-LAST WARNING EXCEPTION':    IS_AR ? ['إنذار أخير', 'إنذار أخير (استثناء)'] : ['Final warning', 'Final warning (exception)'],
};
function standing(student) {
  const recorded = String(student.status || '').split(/\s+/).filter(Boolean).join(' ');
  const key = recorded.toUpperCase();
  const [text, whole = text] = STANDINGS[key]
    || [recorded.slice(0, 1).toUpperCase() + recorded.slice(1).toLowerCase() || '–'];
  if (key.includes('WARNING')) return { text, whole, tone: 'warning', rank: 0 };
  if (key === 'ACTIVE' || key === 'GRADUATION EXPECTED') return { text, whole, tone: 'plain', rank: 3 };
  return { text, whole, tone: 'other', rank: recorded ? 2 : 3 };
}

/* ── Empty, loading and failed: said in the table, where the rows would be ── */
function showTableState(tableId, icon, title, hint = '') {
  const table = q(tableId);
  const columns = table.querySelectorAll('thead th').length;
  table.querySelector('tbody').innerHTML = safeHtml`<tr class="ap-none" role="row"><td role="cell" colspan="${columns}"><div class="empty-state"><span class="empty-icon">${uiIcon(icon, 28)}</span><div class="empty-title">${title}</div>${hint ? safeHtml`<div class="empty-hint">${hint}</div>` : ''}</div></td></tr>`;
}

function normalizeProgram(value) {
  return String(value || '').trim().toUpperCase();
}

function selectedProgram() {
  return normalizeProgram(q('apProgramFilter').value);
}

/* The options come from this roster, so an exact program can be selected without
   guessing whether AI and AI2 (or DS and DS2) are separate curricula. */
function renderProgramControls(programBreakdown) {
  const entries = Object.entries(programBreakdown || {})
    .filter(([program]) => normalizeProgram(program))
    .sort((a, b) => Number(b[1]) - Number(a[1]) || String(a[0]).localeCompare(String(b[0])));
  q('apProgramFilter').innerHTML = safeHtml`<option value="">${T.allPrograms}</option>${entries.map(([program, count]) => safeHtml`<option value="${normalizeProgram(program)}">${program} (${Number(count) || 0})</option>`)}`;
}

async function copyText(text, triggerBtn) {
  try {
    await navigator.clipboard.writeText(text);
    notify.success(T.copied);
    if (triggerBtn) {
      const words = triggerBtn.querySelector('span');
      const before = words.textContent;
      words.textContent = T.copiedShort;
      triggerBtn.disabled = true;
      setTimeout(() => { words.textContent = before; triggerBtn.disabled = false; }, 2000);
    }
  }
  catch { notify.warning(T.copyFailed); }
}

/* ═══ The advisors: the directory, the picker, and which one is open ═══ */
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
  showTableState('apAdvisorTable', 'clock', T.loadingAdvisors);
  try {
    const res = await fetch('/report/advisors/');
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !Array.isArray(data.items)) {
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

const studentsOf = a => Number(a.student_count) || 0;

/* ``said``: what each column is called, which a row says itself where it is a block. */
function advisorRow(a, said) {
  /* A count of nobody is not news: it is drawn quietly, the rest in red. */
  const count = (n, column) => safeHtml`<td role="cell" class="num ${n ? '' : 'ap-none-of'}" data-label="${said[column]}"><span class="${n ? 'ap-bad' : 'ap-zero'}">${n}</span></td>`;
  /* The bar is as long as the average is high: a grade is at most 5. */
  const mean = gpa => safeHtml`<span class="ap-bar"><svg class="bar-of ap-calm" viewBox="0 0 100 10" preserveAspectRatio="none" aria-hidden="true" focusable="false"><rect width="${Math.min(100, gpa * 20).toFixed(1)}" height="10"></rect></svg>${gpa.toFixed(2)}</span>`;
  return safeHtml`<tr class="ap-row" role="row" data-advisor="${a.advisor_id}">
      <th scope="row" role="rowheader" class="ap-adv"><a href="${advisorHref(a.advisor_id)}"><bdi>${advisorName(a)}</bdi></a></th>
      <td role="cell" class="ap-progs">${advisorPrograms(a) ? safeHtml`<bdi dir="ltr">${advisorPrograms(a)}</bdi>` : nothing}</td>
      <td role="cell" class="num" data-label="${said[2]}">${studentsOf(a)}</td>
      <td role="cell" class="ap-mean num ${a.avg_gpa == null ? 'ap-none-of' : ''}" data-label="${said[3]}">${a.avg_gpa == null ? nothing : mean(Number(a.avg_gpa))}</td>
      ${count(Number(a.low_gpa_count) || 0, 4)}
      ${count(Number(a.academic_warning_count) || 0, 5)}
    </tr>`;
}

function renderDirectory() {
  const table = q('apAdvisorTable');
  const heads = [...table.tHead.rows[0].cells];
  const said = heads.map(head => `${head.textContent.trim()}:`);
  /* Who has the most students first, and by name where they have as many. */
  const most = [...advisors].sort((a, b) => studentsOf(b) - studentsOf(a));
  table.tBodies[0].innerHTML = safeHtml`${most.map(a => advisorRow(a, said))}`;
  clearTableSort(table);
  heads[2].dataset.dir = 'desc';
  heads[2].setAttribute('aria-sort', 'descending');
  filterDirectory();
}

/* Rows are hidden, not redrawn, so a search keeps the order they are sorted in. */
function filterDirectory() {
  if (!advisorsLoaded) return;
  const tbody = q('apAdvisorTable').querySelector('tbody');
  const shown = findAdvisors(q('apDirectorySearch').value);
  const ids = new Set(shown.map(a => String(a.advisor_id)));
  tbody.querySelectorAll('tr[data-advisor]').forEach(tr => { tr.hidden = !ids.has(tr.dataset.advisor); });
  tbody.querySelector('.ap-directory-none')?.remove();
  if (!shown.length) {
    const row = tbody.insertRow();
    row.className = 'ap-none ap-directory-none';
    const cell = row.insertCell();
    cell.colSpan = 6;
    const [title, hint] = advisors.length ? [T.noAdvisorMatches, T.noAdvisorHint] : [T.noAdvisors, T.noAdvisorsHint];
    cell.innerHTML = safeHtml`<div class="empty-state"><div class="empty-title">${title}</div><div class="empty-hint">${hint}</div></div>`;
  }
  q('apDirectoryCount').textContent = T.advisorCount(shown.length, shown.reduce((sum, a) => sum + studentsOf(a), 0));
}

/* The address says which advisor is open, so Back, a bookmark and a link work. */
function openFromAddress() {
  const params = new URLSearchParams(location.search);
  const id = (params.get('advisor_id') || params.get('advisor') || '').trim();
  clearPortfolio();
  PAGE.dataset.view = id ? 'students' : 'directory';
  if (id) loadStudents(id);
}

function goToAdvisor(id) {
  history.pushState(null, '', id ? advisorHref(id) : location.pathname);
  openFromAddress();
  document.querySelector('.page-header')?.scrollIntoView({ block: 'start' });
}

/* ═══ The students of one advisor ═══ */
async function loadStudents(advisorId) {
  const loadGeneration = ++advisorLoadGeneration;
  rosterLoaded = false;
  currentAdvisorId = advisorId;
  currentPage = 1;
  batchSelected.clear();
  updateBatchBar();
  renderProgramControls();
  showTableState('apTable', 'clock', T.loadingStudents);
  showAdvisorInPicker();

  try {
    /* The whole roster in one answer, up to the server's ceiling: every row is then searched,
       filtered, sorted and paged here. Above 500 the counts stay true (`data.count`), the page says
       that it holds the first 500, and the CSV export, which asks for no page, has them all. */
    const res = await fetch(
      `/report/students-by-advisor/?advisor_id=${encodeURIComponent(advisorId)}&page=1&page_size=${SERVER_PAGE_SIZE}`
    );
    const data = await res.json();
    if (loadGeneration !== advisorLoadGeneration) return;
    if (!res.ok || !Array.isArray(data?.items)) {
      const msg = String(data?.error || data?.message || `HTTP ${res.status}`);
      showTableState('apTable', 'alert', T.failedLoadStudents, msg);
      notify.error(T.failedLoadStudents, msg.slice(0, 80));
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
    courseNames = data.course_names || {};
    rosterLoaded = true;
    summaryCache = data.summary || {};
    rosterTotal = Number.isFinite(data.count) ? data.count : allStudents.length;
    q('apTruncatedNote').hidden = rosterTotal <= allStudents.length;
    q('apTruncatedNote').querySelector('p').textContent = T.showingFirst(allStudents.length, rosterTotal);

    renderProgramControls(summaryCache.program_breakdown);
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
  const input = q('apAdvisorPicker');
  if (!input) return;
  const advisor = currentAdvisor() || loaded;
  /* An id alone is shown only once the roster has come without a name for it;
     before that the name may still be on its way. */
  pickerText = advisor ? advisorName(advisor) : rosterLoaded ? String(currentAdvisorId) : '';
  if (document.activeElement !== input) input.value = pickerText;
}

function clearPortfolio() {
  advisorLoadGeneration++;
  currentAdvisorId = '';
  rosterLoaded = false;
  allStudents = [];
  courseNames = {};
  summaryCache = {};
  filteredStudents = [];
  closeStudent();
  /* The next roster opens whole: not under the last one's search, filter or sort. */
  currentSort = null;
  clearTableSort(q('apTable'));
  q('apSearch').value = '';
  markFocus('all');
  batchSelected.clear();
  updateBatchBar();
  pickerText = '';
  if (q('apAdvisorPicker')) q('apAdvisorPicker').value = '';
  showTableState('apTable', 'user', T.noAdvisorSelected, T.chooseAdvisorHint);
  /* What was said of the last roster is not true of the next. */
  q('apFoot').hidden = true;
  q('apTruncatedNote').hidden = true;
  q('apInsights').replaceChildren();
  q('apPagination').replaceChildren();
  document.querySelectorAll('#apFilters .ux-tab-count').forEach(count => { count.textContent = ''; });
  offerHighRisk(false);
  renderProgramControls();
  /* No roster, no file: until the next one is loaded the link would still
     download the last advisor's students. */
  updateCsvLink();
}

/* ═══ What is counted ═══ */
const missingCourses = s => (Array.isArray(s.high_priority_missing_courses) ? s.high_priority_missing_courses : []);
const isHighRisk = s => Number(s.risk_score || 0) >= HIGH_RISK_SCORE;
const termHours = s => Number(s.current_term_registered_hours || 0);

/* Which students each tab lists. Its count is the length of that list. */
const LISTS = {
  all: () => true,
  attention: s => Boolean(s.needs_attention),
  highrisk: isHighRisk,
  risk: s => s.gpa != null && Number(s.gpa) < 2.0,
  missing: s => Boolean(s.has_high_priority_missing),
  zerohours: s => termHours(s) === 0,
};

/* The students that the search and the program leave. */
function studentsInScope() {
  const search = q('apSearch').value.trim().toLowerCase();
  const program = selectedProgram();
  return allStudents.filter(s => (!program || normalizeProgram(s.program) === program)
    && (!search || [s.student_id, s.name].some(one => String(one || '').toLowerCase().includes(search))));
}

function summarizeStudents(students) {
  const gpas = students.filter(s => s.gpa != null).map(s => Number(s.gpa)).filter(Number.isFinite);
  const count = focus => students.filter(LISTS[focus]).length;
  return {
    student_count: students.length,
    needs_attention_count: count('attention'),
    very_high_risk_count: count('highrisk'),
    low_gpa_count: count('risk'),
    high_priority_missing_count: count('missing'),
    zero_current_term_hours_count: count('zerohours'),
    two_plus_high_priority_missing_count: students.filter(s => missingCourses(s).length >= 2).length,
    avg_gpa: gpas.length ? gpas.reduce((sum, gpa) => sum + gpa, 0) / gpas.length : null,
    gpa_distribution: [
      gpas.filter(gpa => gpa < 2).length,
      gpas.filter(gpa => gpa >= 2 && gpa < 3).length,
      gpas.filter(gpa => gpa >= 3 && gpa < 3.5).length,
      gpas.filter(gpa => gpa >= 3.5).length,
    ],
  };
}

/* The server has counted the students beyond the first 500 too, for the whole roster and for each
   program. A search is counted here. */
function summaryInScope(students) {
  const own = summarizeStudents(students);
  if (rosterTotal <= allStudents.length || q('apSearch').value.trim()) return own;
  const program = selectedProgram();
  if (program) return { ...own, ...summaryCache.program_summaries?.[program] };
  return { ...own, ...summaryCache, student_count: rosterTotal };
}

function renderCounts(students) {
  const s = summaryInScope(students);
  const counts = {
    all: s.student_count,
    attention: s.needs_attention_count,
    highrisk: s.very_high_risk_count,
    risk: s.low_gpa_count,
    missing: s.high_priority_missing_count,
    zerohours: s.zero_current_term_hours_count,
  };
  document.querySelectorAll('#apFilters .ux-tab').forEach(tab => {
    tab.querySelector('.ux-tab-count').textContent = Number(counts[tab.dataset.focus]) || 0;
  });
  const twoPlus = Number(s.two_plus_high_priority_missing_count || 0);
  q('apInsights').innerHTML = twoPlus ? safeHtml`${T.twoPlus}: <b>${twoPlus}</b>` : '';
  const buckets = s.gpa_distribution || [];
  q('apSpread').innerHTML = buckets.some(Number)
    ? safeHtml`<span>${T.gpa}</span>${buckets.map((n, i) => safeHtml`<span>${T.gpaRanges[i]}: <b>${n}</b></span>`)}${s.avg_gpa == null ? '' : safeHtml`<span>${T.average} <b>${Number(s.avg_gpa).toFixed(2)}</b></span>`}`
    : safeHtml`<span>${T.noGpaData}</span>`;
}

/* An action on nobody is not offered. */
function offerHighRisk(some) {
  q('apCopyMore').hidden = !some;
  q('apCopy').classList.toggle('btn-split', some);
}

/* ═══ The list: filtered, sorted, a page of it ═══ */
function markFocus(focus) {
  currentFocus = focus;
  document.querySelectorAll('#apFilters .ux-tab').forEach(tab => {
    const on = tab.dataset.focus === focus;
    tab.classList.toggle('active', on);
    tab.setAttribute('aria-pressed', String(on));
  });
}

function setFocus(tab) {
  markFocus(tab.dataset.focus);
  currentPage = 1;
  apFilter();
}

/* What each header sorts by. `null` is no value: last, whichever way. */
const statusRank = s => {
  const { rank } = standing(s);
  return rank !== 0 && s.needs_attention ? 1 : rank;
};
const waits = s => (Array.isArray(s.waiting) ? s.waiting : []);
const SORT_VALUES = {
  id:      s => Number(s.student_id) || 0,
  name:    s => String(s.name || '') || null,
  program: s => String(s.program || '') || null,
  status:  statusRank,
  gpa:     s => (s.gpa == null ? null : Number(s.gpa)),
  risk:    s => Number(s.risk_score || 0),
  hours:   termHours,
  missing: s => missingCourses(s).length,
  waiting: s => (waits(s).length ? Number(waits(s)[0].days) : null),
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
  const inScope = studentsInScope();
  filteredStudents = inScope.filter(LISTS[currentFocus]).sort(compareStudents);
  renderCounts(inScope);
  offerHighRisk(allStudents.some(isHighRisk));
  updateCsvLink();
  renderPage();
}

function renderPage() {
  const total = filteredStudents.length;
  const pages = Math.ceil(total / PAGE_SIZE) || 1;
  if (currentPage > pages) currentPage = pages;
  const start = (currentPage - 1) * PAGE_SIZE;

  q('apFoot').hidden = !allStudents.length;
  q('apPages').classList.toggle('visually-hidden', pages === 1);
  q('apShowing').innerHTML = total === 0
    ? safeHtml`${T.noStudentsMatch}`
    : T.showingRange(start + 1, Math.min(start + PAGE_SIZE, total), total);
  renderPagination(pages);
  renderTable(filteredStudents.slice(start, start + PAGE_SIZE));
  syncCheckAll();
  keepStudentOpen();
}

function renderPagination(pages) {
  const shown = Array.from({ length: pages }, (_, i) => i + 1)
    .filter(i => pages <= 7 || i === 1 || i === pages || Math.abs(i - currentPage) <= 1);
  q('apPagination').innerHTML = pages === 1 ? '' : safeHtml`<button type="button" class="pg-btn" data-page="${currentPage - 1}" aria-label="${T.previousPage}" ${currentPage <= 1 ? 'disabled' : ''}>${uiIcon('chevron-back', 15)}</button>${shown.map((i, at) => safeHtml`${at && i - shown[at - 1] > 1 ? safeHtml`<span class="ap-gap">…</span>` : ''}<button type="button" class="pg-btn ${i === currentPage ? 'active' : ''}" data-page="${i}" aria-current="${i === currentPage ? 'page' : 'false'}">${i}</button>`)}<button type="button" class="pg-btn" data-page="${currentPage + 1}" aria-label="${T.nextPage}" ${currentPage >= pages ? 'disabled' : ''}>${uiIcon('chevron-forward', 15)}</button>`;
}

function goPage(page) {
  currentPage = page;
  renderPage();
  q('apTable').scrollIntoView({ block: 'start' });
  /* The button that was pressed has been drawn again. */
  q('apPagination').querySelector('.active')?.focus({ preventScroll: true });
}

/* Long names, first, second and last: the open student has the whole name. */
const fullName = s => String(s.shown_name || s.name || '').trim() || '–';
function shortName(s) {
  const parts = fullName(s).split(/\s+/);
  return parts.length > 3 ? `${parts[0]} ${parts[1]} ${parts[parts.length - 1]}` : parts.join(' ');
}

/* What the list says of a student in a word, and whether that is the registrar's own. A warning of
   the registrar outranks everything the page works out for itself, and of that what weighs most is
   named. */
function statusOf(s) {
  const own = standing(s);
  if (own.tone === 'warning') return { ...own, tone: 'pill-r', recorded: true };
  if (own.tone === 'other') return { tone: 'pill-muted', text: own.text, whole: own.whole, recorded: true };
  const reasons = Array.isArray(s.attention_reasons) ? s.attention_reasons : [];
  if (reasons.includes('low_gpa')) return { tone: 'pill-r', text: T.lowGpa };
  if (reasons.includes('zero_current_term_hours')) return { tone: 'pill-a', text: T.noHours };
  if (s.needs_attention) return { tone: 'pill-a', text: T.behind };
  return { tone: 'pill-g', text: own.text, whole: own.whole, recorded: true };
}
const pill = (tone, text) => safeHtml`<span class="pill-status ${tone}"><span>${text}</span></span>`;

const nothing = safeHtml`<span class="ap-zero">–</span>`;
const daysText = n => (Number(n) ? T.days(Number(n)) : T.today);
const waitText = one => safeHtml`<span class="${one.late ? 'ap-late' : ''}">${daysText(one.days)}</span>`;

/* The first codes, and how many more. Where the column is narrow the second one is among those. */
function missingCell(s) {
  const codes = missingCourses(s).map(c => String(c.course_code || '–'));
  if (!codes.length) return nothing;
  const more = (n, when) => (n > 0 ? safeHtml` <bdi dir="ltr" class="ap-rest ${when}">+${n}</bdi>` : '');
  return safeHtml`<bdi dir="ltr">${codes[0]}${codes[1] ? safeHtml`<span class="ap-two">, ${codes[1]}</span>` : ''}</bdi>${more(codes.length - 2, 'ap-two')}${more(codes.length - 1, 'ap-one')}`;
}

const shownRisk = s => Number(s.risk_score || 0).toFixed(1);
const SHOWS_WAITING = Boolean(document.querySelector('#apTable .ap-wait'));

function studentRow(s) {
  const sid = String(s.student_id);
  const gpa = s.gpa == null ? null : Number(s.gpa);
  const hours = termHours(s);
  const { tone, text } = statusOf(s);
  const none = some => (some ? '' : 'ap-none-of');
  return safeHtml`<tr class="ap-row" role="row" data-sid="${sid}" data-ref="${sid}" tabindex="0">
      <td role="cell" class="pick"><label class="tick"><input type="checkbox" class="ap-check" autocomplete="off"><span>${T.selectStudent(sid)}</span></label></td>
      <td role="cell" class="ap-id"><bdi dir="ltr">${sid}</bdi></td>
      <td role="cell" class="ap-name"><bdi>${shortName(s)}</bdi></td>
      <td role="cell" class="ap-prog"><bdi dir="ltr">${s.program || '–'}</bdi></td>
      <td role="cell" class="ap-state">${pill(tone, text)}</td>
      <td role="cell" class="ap-gpa num" data-label="${T.gpa}">${gpa === null ? nothing : safeHtml`<span class="${gpa < 2 ? 'ap-bad' : ''}">${gpa.toFixed(2)}</span>`}</td>
      <td role="cell" class="ap-risk num" data-label="${T.risk}">${Number(s.risk_score || 0) ? safeHtml`<span class="${isHighRisk(s) ? 'ap-bad' : ''}">${shownRisk(s)}</span>` : nothing}</td>
      <td role="cell" class="ap-hours num" data-label="${T.hoursOf}"><span class="${hours ? '' : 'ap-late'}">${hours}</span></td>
      <td role="cell" class="ap-miss ${none(missingCourses(s).length)}" data-label="${T.missing}">${missingCell(s)}</td>
      ${SHOWS_WAITING ? safeHtml`<td role="cell" class="ap-wait num ${none(waits(s).length)}" data-label="${T.waiting}">${waits(s).length ? waitText(waits(s)[0]) : nothing}</td>` : ''}
    </tr>`;
}

function renderTable(rows) {
  if (!rows.length) {
    /* Nobody assigned is not nobody matching. */
    if (allStudents.length) showTableState('apTable', 'search', T.noStudentsMatch);
    else showTableState('apTable', 'user', (USER_ROLE === 'GENERAL_ACADEMIC_ADVISOR' || USER_ROLE === 'STAFF') ? T.noStudentsOfYours : T.noStudentsAssigned);
    return;
  }
  const tbody = q('apTable').querySelector('tbody');
  tbody.innerHTML = safeHtml`${rows.map(studentRow)}`;
  tbody.querySelectorAll('tr[data-sid]').forEach(tr => {
    tr.querySelector('.ap-check').checked = batchSelected.has(tr.dataset.sid);
  });
}

/* ═══ The open student: beside the list, or in a dialog where the window has no room for it ═══ */
const room = window.matchMedia('(min-width: 1025px)');
const CLOSED = 'list-beside:advisor-portfolio'; // the key list-page.js keeps it under
const studentRows = () => [...q('apTable').querySelectorAll('tbody tr[data-sid]')];
const rowOf = sid => studentRows().find(row => row.dataset.sid === String(sid)) || null;
const sheetIsOpen = () => q('apSheet').open;

function rememberClosed(closed) {
  try {
    if (closed) localStorage.setItem(CLOSED, 'closed'); else localStorage.removeItem(CLOSED);
  } catch { /* Nothing is kept in this browser. */ }
}
function wasClosed() {
  try { return localStorage.getItem(CLOSED) === 'closed'; } catch { return false; }
}

const nameOfCourse = (s, code) => courseNames[String(s.program || '')]?.[String(code || '').toUpperCase().replace(/\s+/g, '')] || '';
/* Two decimals, as the score is kept, and one where the second says nothing. */
const points = n => Number(n || 0).toFixed(2).replace(/0$/, '');
const courseRow = (s, code, end) => safeHtml`<li><span class="row-in"><bdi dir="ltr" class="row-code">${code}</bdi><span class="row-name"><bdi>${nameOfCourse(s, code)}</bdi></span><span class="row-end">${end}</span></span></li>`;
const reasonRow = (words, end) => safeHtml`<li><span class="row-in"><span class="row-name">${words}</span><span class="row-end">${end}</span></span></li>`;

function fillStudent(s) {
  const sid = String(s.student_id);
  const fact = (id, value, shown = true) => {
    q(id).hidden = !shown;
    q(id).querySelector('dd').innerHTML = safeHtml`${value}`;
  };
  const status = statusOf(s);
  q('apWho').textContent = fullName(s);
  q('apWhoId').textContent = sid;
  q('apWhoProgram').textContent = s.program || '–';
  q('apWhoSide').textContent = { M: T.male, F: T.female }[String(s.section || '').toUpperCase()] || s.section || '';
  q('apWhoState').innerHTML = safeHtml`${pill(status.tone, status.whole || status.text)}`;

  q('apOpenStudent').href = `/?student_id=${encodeURIComponent(sid)}#student`;
  q('apPlanNext').href = `/planner/?student=${encodeURIComponent(sid)}`;
  q('apGraduationAction').href = `/advisor-portfolio/students/${encodeURIComponent(sid)}/graduation/`;
  const missing = missingCourses(s);
  q('apCopyMissing').hidden = !missing.length;

  fact('apFactWaiting', waits(s).map(one => safeHtml`<span><a href="${one.url}" target="_blank" rel="noopener">${T[one.kind]}</a>${T.comma}${waitText(one)}</span>`), waits(s).length > 0);
  fact('apFactGpa', s.gpa == null ? '–' : safeHtml`<span class="${Number(s.gpa) < 2 ? 'ap-bad' : ''}">${Number(s.gpa).toFixed(2)}</span>`);
  fact('apFactStanding', standing(s).whole, !status.recorded);
  fact('apFactEarned', Number(s.total_earned_credits || 0));
  fact('apFactRegistered', Number(s.total_registered_credits || 0));
  /* Most registration numbers ARE the student ID, which stands above. */
  fact('apFactNumber', s.registration_no || '–', String(s.registration_no || '') !== sid);

  const parts = s.risk_parts || {};
  q('apRisk').textContent = shownRisk(s);
  q('apRisk').classList.toggle('ap-bad', isHighRisk(s));
  q('apRiskRows').innerHTML = safeHtml`${parts.gpa ? reasonRow(T.gpaBelow, points(parts.gpa)) : ''}${parts.no_hours ? reasonRow(T.noRegisteredHours, points(parts.no_hours)) : ''}${missing.map(c => courseRow(s, c.course_code || '–', points(c.score)))}`;
  q('apNoMissing').hidden = missing.length > 0;
  q('apRiskMeans').querySelector('span').textContent = T.patterns[missing[0]?.term_pattern] || '';

  q('apTermHours').textContent = T.hours(termHours(s));
  q('apTermRows').innerHTML = safeHtml`${(s.this_term || []).map(c => courseRow(s, c.code, c.hours))}`;
}

function markOpenRow() {
  for (const row of studentRows()) {
    const on = row.dataset.sid === selectedSid;
    row.classList.toggle('selected', on);
    if (on) row.setAttribute('aria-current', 'true'); else row.removeAttribute('aria-current');
  }
}

/* `pressed`: by the reader. Else the list shows its first one by itself, which only the panel does. */
function openStudent(sid, pressed = true) {
  const s = allStudents.find(one => String(one.student_id) === String(sid));
  if (!s) return;
  selectedSid = String(sid);
  fillStudent(s);
  markOpenRow();
  const place = room.matches ? q('apSide') : q('apSheet');
  place.querySelector('.beside-in').append(q('apStudent'));
  if (room.matches) {
    place.hidden = false;
    if (pressed) rememberClosed(false);
  } else if (!sheetIsOpen()) {
    UXControls.dialog.open(place, { initialFocus: () => q('apOpenStudent'), returnFocus: () => rowOf(selectedSid) });
  }
  place.scrollTop = 0;
}

function closeStudent() {
  const row = rowOf(selectedSid);
  q('apSide').hidden = true;
  if (sheetIsOpen()) UXControls.dialog.close(q('apSheet'));
  selectedSid = null;
  markOpenRow();
  return row;
}

/* After a filter, a sort or another page: whoever is open stays open while the page lists them, and
   else the first one is, unless the reader has put the panel away. */
function keepStudentOpen() {
  if (!room.matches || rowOf(selectedSid)) { markOpenRow(); return; }
  const [first] = studentRows();
  if (first && (selectedSid || !wasClosed())) openStudent(first.dataset.sid, false);
  else closeStudent();
}

function putPanelAway() {
  const row = closeStudent();
  rememberClosed(true);
  row?.focus({ preventScroll: true });
}

q('apSide').querySelector('.beside-close').addEventListener('click', putPanelAway);
q('apSheet').addEventListener('ux-dialog-close', () => { selectedSid = null; markOpenRow(); });
room.addEventListener('change', () => {
  const sid = selectedSid;
  closeStudent();
  if (sid && room.matches) openStudent(sid, false); else keepStudentOpen();
});

q('apTable').addEventListener('click', event => {
  const row = event.target.closest('tbody tr[data-sid]');
  if (!row || event.target.closest('button, a, input, label') || String(window.getSelection())) return;
  openStudent(row.dataset.sid);
});
q('apTable').addEventListener('keydown', event => {
  if (!event.target.matches('tbody tr[data-sid]') || (event.key !== 'Enter' && event.key !== ' ')) return;
  event.preventDefault();
  openStudent(event.target.dataset.sid);
});
q('apTable').addEventListener('change', event => {
  const row = event.target.closest('.ap-check') && event.target.closest('tbody tr[data-sid]');
  if (row) toggleBatch(row.dataset.sid, event.target.checked);
});

/* The keys go through the list: down or j, up or k, round its ends. */
document.addEventListener('keydown', event => {
  // A widget that has already handled the key keeps it, and so does a field.
  if (event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey) return;
  if (event.target.closest('input, textarea, select, [contenteditable]')) return;
  const inDialog = event.target.closest('dialog');
  if (event.key === '/' && !inDialog) {
    const field = q(PAGE.dataset.view === 'students' ? 'apSearch' : 'apDirectorySearch');
    event.preventDefault();
    field.focus();
    field.select();
    return;
  }
  if (PAGE.dataset.view !== 'students' || (inDialog && inDialog !== q('apSheet'))) return;
  const step = { ArrowDown: 1, j: 1, ArrowUp: -1, k: -1 }[event.key];
  const rows = studentRows();
  if (step && rows.length) {
    event.preventDefault();
    const at = rows.findIndex(row => row.dataset.sid === selectedSid);
    const next = rows[at === -1 ? (step === 1 ? 0 : rows.length - 1) : (at + step + rows.length) % rows.length];
    openStudent(next.dataset.sid);
    if (!sheetIsOpen()) next.focus({ preventScroll: true });
    next.scrollIntoView({ block: 'nearest' });
  } else if (event.key === 'Escape' && selectedSid && room.matches) {
    event.preventDefault();
    putPanelAway();
  }
});

function copyMissing(sid) {
  const s = allStudents.find(one => String(one.student_id) === String(sid));
  if (s) copyText(missingCourses(s).map(c => `${c.course_code}(${Number(c.score || 0).toFixed(2)})`).join(', '));
}
q('apCopyOne').addEventListener('click', () => copyText(selectedSid));
q('apCopyMissing').addEventListener('click', () => copyMissing(selectedSid));

/* ═══ The students who are ticked ═══ */
function toggleBatch(sid, checked) {
  if (checked) batchSelected.add(String(sid));
  else batchSelected.delete(String(sid));
  updateBatchBar();
  syncCheckAll();
}

/* The header box speaks for the rows on this page, whichever page it is. */
function syncCheckAll() {
  const boxes = studentRows().map(row => row.querySelector('.ap-check'));
  const ticked = boxes.filter(box => box.checked).length;
  q('apCheckAll').checked = boxes.length > 0 && ticked === boxes.length;
  q('apCheckAll').indeterminate = ticked > 0 && ticked < boxes.length;
}

function toggleAllChecks(checked) {
  for (const row of studentRows()) {
    row.querySelector('.ap-check').checked = checked;
    if (checked) batchSelected.add(row.dataset.sid); else batchSelected.delete(row.dataset.sid);
  }
  updateBatchBar();
}

function clearBatch() {
  batchSelected.clear();
  studentRows().forEach(row => { row.querySelector('.ap-check').checked = false; });
  syncCheckAll();
  updateBatchBar();
}

function updateBatchBar() {
  q('apBatchCount').textContent = batchSelected.size;
  q('apBatchBar').hidden = batchSelected.size === 0;
}

function copySelectedIds(triggerBtn) {
  if (batchSelected.size) copyText(Array.from(batchSelected).join(','), triggerBtn);
}

function exportSelectedCsv() {
  if (!batchSelected.size) { notify.warning(T.noStudentsSelected); return; }
  const selected = allStudents.filter(s => batchSelected.has(String(s.student_id)));
  const header = 'student_id,name,program,section,gpa,risk_score,needs_attention,has_hp_missing,term_hours';
  const rows = selected.map(s => [s.student_id, `"${s.name || ''}"`, s.program || '', s.section || '', s.gpa ?? '', s.risk_score || 0, s.needs_attention ? 1 : 0, s.has_high_priority_missing ? 1 : 0, termHours(s)].join(','));
  const csv = '\ufeff' + header + '\n' + rows.join('\n');
  const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = `portfolio_selected_${new Date().toISOString().slice(0, 10)}.csv`;
  a.click();
  URL.revokeObjectURL(a.href);
  notify.success(T.exportedStudents(selected.length));
}

q('apCheckAll').addEventListener('change', event => toggleAllChecks(event.target.checked));
q('apCopySelected').addEventListener('click', event => copySelectedIds(event.currentTarget));
q('apExportSelected').addEventListener('click', exportSelectedCsv);
q('apClearSelected').addEventListener('click', clearBatch);

/* ═══ What the list leaves as: numbers to copy, and the file ═══ */
function copyFilteredIds(triggerBtn) {
  if (!filteredStudents.length) { notify.warning(T.noStudentsCopy); return; }
  copyText(filteredStudents.map(s => s.student_id).join(','), triggerBtn);
}

function copyHighRiskIds() {
  const ids = allStudents.filter(isHighRisk).map(s => s.student_id);
  if (!ids.length) { notify.warning(T.noHighRisk); return; }
  copyText(ids.join(','));
}

function updateCsvLink() {
  if (!currentAdvisorId) { q('apCsvLink').href = '#'; return; }
  const search = q('apSearch').value.trim();
  const program = q('apProgramFilter').value.trim();
  q('apCsvLink').href = `/export/students-by-advisor.csv?advisor_id=${encodeURIComponent(currentAdvisorId)}&search=${encodeURIComponent(search)}&focus=${encodeURIComponent(currentFocus)}&program_filter=${encodeURIComponent(program)}`;
}

q('apCopyIds').addEventListener('click', event => copyFilteredIds(event.currentTarget));
q('apCopyAll').addEventListener('click', () => copyFilteredIds());
q('apCopyHighRisk').addEventListener('click', copyHighRiskIds);

/* ═══ What narrows the list ═══ */
const debouncedApFilter = debounce(() => { currentPage = 1; apFilter(); }, 250);
q('apSearch').addEventListener('input', debouncedApFilter);
document.querySelectorAll('form.page-find').forEach(form => form.addEventListener('submit', event => event.preventDefault()));
q('apFilters').addEventListener('click', event => {
  const tab = event.target.closest('.ux-tab');
  if (tab) setFocus(tab);
});
q('apPagination').addEventListener('click', event => {
  const button = event.target.closest('[data-page]');
  if (button) goPage(Number(button.dataset.page));
});
q('apProgramFilter').addEventListener('change', () => {
  currentPage = 1;
  apFilter();
});
/* The roster is paged, so its headers sort the roster, not the fifty rows drawn. */
wireSortableTable('apTable', {
  onSort: sort => { currentSort = sort; currentPage = 1; apFilter(); },
});
/* A phone's bar has room for signs: the program stands at the end of the tabs there, and the sign
   that copies opens its menu when there is more than one thing to copy. */
const phone = window.matchMedia('(max-width: 768px)');
function fitBar() {
  if (phone.matches) q('apLineEnd').prepend(q('apProgram'));
  else q('apFind').after(q('apProgram'));
  q('apCopyAll').hidden = !phone.matches;
}
phone.addEventListener('change', fitBar);
fitBar();

/* ═══ Which view opens ═══
   The values the template writes, and not their names as text, which once were
   true for nobody. `typeof`, because they are `const` in a script of their own:
   a template without it must not stop this one. */
const USER_ROLE = typeof userRole === 'string' ? userRole : '';
const USER_ADVISOR_ID = typeof userAdvisorId === 'string' ? userAdvisorId : '';
const HIDE_ADVISOR_PICKER =
  typeof hideAdvisorPicker === 'boolean' ? hideAdvisorPicker : false;

if (HIDE_ADVISOR_PICKER) {
  // An advisor: their own students, immediately
  loadStudents(USER_ADVISOR_ID);
} else if (q('apAdvisorTable')) {
  // Whoever oversees several: the directory, or the advisor the address names
  wireSortableTable('apAdvisorTable');
  wireSearchPicker(q('apAdvisorPicker'), q('apAdvisorResults'), {
    find: findAdvisors,
    render: a => safeHtml`<div class="im-ac-main"><strong><bdi>${advisorName(a)}</bdi></strong></div><div class="im-ac-sub"><bdi>${advisorPrograms(a) || '—'}</bdi> · ${countOfStudents(Number(a.student_count) || 0)}</div>`,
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
