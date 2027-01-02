/* ═══════════════════════════════════════════════════════════════
   Instructor Management — Client-side logic
   ═══════════════════════════════════════════════════════════════ */

// ── STATE ──
let allInstructors = [];
let isEditMode = false;

const IS_AR = document.documentElement.lang === 'ar';

const T = {
  // ── Loading & errors ──
  loading:              IS_AR ? 'جارٍ التحميل…' : 'Loading…',
  failedLoadInstructors: IS_AR ? 'تعذّر تحميل هيئة التدريس' : 'Failed to load instructors',
  failedLoadSections:   IS_AR ? 'تعذّر تحميل الشعب' : 'Failed to load sections',
  failedLoadCourses:    IS_AR ? 'تعذّر تحميل المقررات' : 'Failed to load courses',
  failedLoadReport:     IS_AR ? 'تعذّر تحميل التقرير' : 'Failed to load report',
  networkError:         IS_AR ? 'خطأ في الاتصال' : 'Network error',

  // ── Success messages ──
  instructorSaved:      IS_AR ? 'تم حفظ بيانات عضو هيئة التدريس' : 'Instructor saved successfully',
  assignmentUpdated:    IS_AR ? 'تم تحديث التوزيع' : 'Assignment updated',
  bulkAssignCompleted:  IS_AR ? 'تم تطبيق التوزيع المجمع' : 'Bulk assignment completed',

  // ── Empty states ──
  noInstructors:        IS_AR ? 'لا يوجد أعضاء هيئة تدريس' : 'No instructors found',
  noSections:           IS_AR ? 'لا توجد شعب في هذا السيناريو' : 'No sections in this scenario',
  noCourses:            IS_AR ? 'لا توجد مقررات لهذا البرنامج' : 'No courses for this program',
  noReportData:         IS_AR ? 'لا توجد بيانات للتقرير' : 'No report data available',
  selectProgram:        IS_AR ? 'اختر برنامج وشعبة' : 'Select a program and section',
  noMatch:              IS_AR ? 'لا توجد مقررات مطابقة للبحث' : 'No courses match your search',
  startTyping:          IS_AR ? 'ابدأ بكتابة اسم المدرس…' : 'Start typing instructor name…',

  // ── Status labels ──
  active:               IS_AR ? 'نشط' : 'Active',
  inactive:             IS_AR ? 'غير نشط' : 'Inactive',
  published:            IS_AR ? 'منشور' : 'Published',

  // ── Load status ──
  under:                IS_AR ? 'أقل من المطلوب' : 'Under',
  at:                   IS_AR ? 'في الحد المطلوب' : 'At Capacity',
  over:                 IS_AR ? 'فوق الحد المسموح' : 'Overloaded',
  na:                   IS_AR ? 'لا حد أسبوعي' : 'No weekly limit',

  // ── Actions ──
  edit:                 IS_AR ? 'تعديل' : 'Edit',
  activate:             IS_AR ? 'تفعيل' : 'Activate',
  deactivate:           IS_AR ? 'تعطيل' : 'Deactivate',
  times:                IS_AR ? 'الأوقات' : 'Times',
  teachingTimes:        IS_AR ? 'أوقات التدريس' : 'Teaching times',
  assign:               IS_AR ? 'توزيع' : 'Assign',
  unassign:             IS_AR ? 'إلغاء التوزيع' : 'Unassign',
  bulkAssign:           IS_AR ? 'توزيع مجمع' : 'Bulk Assign',

  // ── Form validation ──
  nameRequired:         IS_AR ? 'الاسم مطلوب' : 'Name is required',
  selectInstructor:     IS_AR ? 'يرجى اختيار عضو هيئة تدريس' : 'Please select an instructor',
  selectSections:       IS_AR ? 'يرجى اختيار الشعب' : 'Please select sections',
  selectCourses:        IS_AR ? 'يرجى اختيار المقررات' : 'Please select courses',
  alreadyNamed:         IS_AR ? 'هذا المدرس مضاف إلى هذه المقررات من قبل' : 'This instructor already teaches these courses',

  // ── Confirmation ──
  confirmDeactivate:    IS_AR ? 'هل تريد تعطيل هذا العضو؟' : 'Deactivate this instructor?',
  confirmUnassign:      IS_AR ? 'هل تريد إلغاء هذا التوزيع؟' : 'Remove this assignment?',

  // ── Scenario notices ──
  scenarioPublished:    IS_AR ? 'هذا السيناريو منشور - لا يمكن تعديل التوزيعات' : 'This scenario is published - assignments cannot be modified',
  selectScenario:       IS_AR ? 'يرجى اختيار سيناريو' : 'Please select a scenario',

  // ── Course assignment labels ──
  addAssign:            IS_AR ? '+ توزيع' : '+ Assign',
  assignTo:             (code) => IS_AR ? `إسناد مدرس إلى \u2066${code}\u2069` : `Assign an instructor to ${code}`,
  elective:             IS_AR ? 'اختياري' : 'Elective',
  offeredThisTerm:      IS_AR ? 'مطروح هذا الفصل' : 'Offered this term',
  notOfferedThisTerm:   IS_AR ? 'في الدليل — غير مطروح هذا الفصل' : 'In catalogue — not offered this term',
  electiveSlot:         IS_AR ? 'خانة اختياري' : 'Elective slot',
  slotHint:             IS_AR ? 'لا يوجد مقرر مرتبط بهذه الخانة هذا الفصل — اربط مقرراً أولاً' : 'No course is mapped to this elective slot this term — map one first',
  maxSections:          IS_AR ? 'الحد الأعلى للشعب' : 'Max sections',
  maxDefault:           IS_AR ? 'افتراضي' : 'Default',
  addInstructor:        IS_AR ? '+ إضافة عضو هيئة تدريس' : '+ Add instructor',
  removeInstructor:     IS_AR ? 'إزالة' : 'Remove',
  removeAll:            IS_AR ? 'إزالة الكل' : 'Remove all',
  hoursInvalid:         IS_AR ? 'الحد الأسبوعي: أدخل عددًا صحيحًا من 1 إلى 40، أو اتركه فارغًا' : 'Weekly limit: enter a whole number from 1 to 40, or leave it blank',
  limitInvalid:         IS_AR ? 'أدخل عددًا صحيحًا من 1 إلى 99، أو اتركه فارغًا' : 'Enter a whole number from 1 to 99, or leave it blank',
  legacy:               IS_AR ? 'قديم' : 'Legacy',
  orphanHint:           IS_AR ? 'مُسند إلى رمز لم يعد يُجدول — يمكن إزالته' : 'Assigned to a code that is no longer scheduled — you can clear it',

  // ── Report labels ──
  instructor:           IS_AR ? 'عضو هيئة التدريس' : 'Instructor',
  department:           IS_AR ? 'القسم' : 'Department',
  sections:             IS_AR ? 'الشعب' : 'Sections',
  courses:              IS_AR ? 'المقررات' : 'Courses',
  creditHours:          IS_AR ? 'الساعات المعتمدة' : 'Credit Hours',
  contactHours:         IS_AR ? 'ساعات الاتصال' : 'Contact Hours',
  teachingDays:         IS_AR ? 'أيام التدريس' : 'Teaching Days',
  clashes:              IS_AR ? 'التعارضات' : 'Clashes',
  loadStatus:           IS_AR ? 'حالة العبء' : 'Load Status',
  totalRow:             IS_AR ? 'الإجمالي' : 'Total',
  programs:             IS_AR ? 'البرامج' : 'Programmes',
  distinctCourses:      IS_AR ? 'مقررات مختلفة' : 'Distinct',
  withLoad:             IS_AR ? 'لهم عبء' : 'With a load',
  coursesAssigned:      IS_AR ? 'مقررات مُسندة' : 'Courses assigned',
  overLimit:            IS_AR ? 'فوق الحد' : 'Over the limit',
  noLimit:              IS_AR ? 'بلا حد أسبوعي' : 'No weekly limit',
  summary:              IS_AR ? 'ملخص الأعباء' : 'Load summary',
  confirmDeactivateBody: (name) => IS_AR
    ? `لن يظهر ${name} في البحث عند الإسناد، وتبقى إسناداته الحالية. يمكن تفعيله لاحقاً.`
    : `${name} will no longer appear when assigning courses; existing assignments stay. You can activate them again later.`,
  deactivateConfirm:    IS_AR ? 'تعطيل' : 'Deactivate',
  instructorActivated:  IS_AR ? 'تم تفعيل عضو هيئة التدريس' : 'Instructor activated',
  instructorDeactivated: IS_AR ? 'تم تعطيل عضو هيئة التدريس' : 'Instructor deactivated',
  editTitle:            IS_AR ? 'تعديل عضو هيئة تدريس' : 'Edit instructor',
  severalMatch:         (n) => IS_AR
    ? `يطابق النص ${n} من أعضاء هيئة التدريس؛ اكتب الاسم كاملاً.`
    : `${n} instructors match; type the full name.`,
  addTitle:             IS_AR ? 'إضافة عضو هيئة تدريس' : 'Add instructor',
  term:                 (n) => (n === null || n === undefined || n === '') ? '—' : (IS_AR ? `ف${n}` : `T${n}`),

  // ── Time labels ──
  sunday:               IS_AR ? 'الأحد' : 'Sun',
  monday:               IS_AR ? 'الإثنين' : 'Mon',
  tuesday:              IS_AR ? 'الثلاثاء' : 'Tue',
  wednesday:            IS_AR ? 'الأربعاء' : 'Wed',
  thursday:             IS_AR ? 'الخميس' : 'Thu',

  // ── Counts ──
  nInstructors:      (n) => IS_AR
    ? pluralAr(n, { zero: 'لا أعضاء نشطون', one: 'عضو نشط واحد', two: 'عضوان نشطان', few: '{n} أعضاء نشطين', many: '{n} عضواً نشطاً', other: '{n} عضو نشط' })
    : `${n} active ${n === 1 ? 'instructor' : 'instructors'}`,
  nSections:         (n) => IS_AR ? `${n} شعبة` : `${n} sections`,
  nSelected:         (n) => IS_AR ? `${n} محدد` : `${n} selected`,
  nAssigned:         (n) => IS_AR ? `تم توزيع ${n}` : `${n} assigned`,
  nSkipped:          (n) => IS_AR ? `تم تخطي ${n}` : `${n} skipped`,
};

// ── CSRF Token helper ──
/* What the person's roles allow here; the server checks every save again. A teacher
   shared with another department is shown, and changed only by a role for all of
   their programmes. */
const IM_ACCESS = JSON.parse(document.getElementById('imAccess')?.textContent || '{}');
const imMayAssign = () => IM_ACCESS.can_assign !== false;
const imMayChange = instructor => IM_ACCESS.can_edit !== false && instructor.can_manage !== false;
// The sides whose teachers they show: of this programme, or of all while none is chosen.
const imSides = program => ['M', 'F'].filter(side => !IM_ACCESS.sides
  || (program ? [IM_ACCESS.sides[program] || []] : Object.values(IM_ACCESS.sides)).some(sides => sides.includes(side)));

function getCsrfToken() {
  return djCsrfToken || document.querySelector('[name=csrfmiddlewaretoken]')?.value || '';
}

// ── Notification helper ──
// notify is already available from notify.js loaded in base.html

// ── DOM helpers ──
const $ = id => document.getElementById(id);
const $$ = selector => document.querySelectorAll(selector);

// ── Tab Management ──
let currentTab = 'assignments';

function imSwitchTab(tab) {
  // Close the assign popover if it's open — it's a body-level element, so
  // switching tabs would otherwise leave it floating over the new tab.
  if (typeof ca !== 'undefined' && ca.hideAssignPopover) ca.hideAssignPopover();

  // The global tabs (ux-tabs): `.active` marks the tab; UXControls keeps
  // aria-selected, the roving tabindex and the arrow keys.
  $$('.im-tabs [data-im-tab]').forEach(btn => btn.classList.toggle('active', btn.dataset.imTab === tab));
  $$('.im-pane').forEach(pane => { pane.hidden = pane.id !== `imTab${tab.charAt(0).toUpperCase() + tab.slice(1)}`; });

  currentTab = tab;

  // The roster is read once (the page's count needs it) and again on Refresh
  // or after a change; the report is read each time it is shown.
  if (tab === 'roster') {
    if (imRosterLoaded) imFilterInstructors(); else imLoadInstructors();
  } else if (tab === 'report') {
    imLoadReport();
  }
}

// ── API Calls ──

async function imApiCall(endpoint, options = {}) {
  try {
    const response = await fetch(endpoint, {
      headers: {
        'Content-Type': 'application/json',
        'X-CSRFToken': getCsrfToken(),
        ...options.headers
      },
      ...options
    });

    if (!response.ok) {
      // The server's own words when it gives them ("already exists"), else
      // the status.
      let body = null;
      try { body = await response.json(); } catch (_) { body = null; }
      const refusal = new Error(body?.error?.message || `HTTP ${response.status}`);
      refusal.question = body?.error?.details?.question;
      refusal.code = body?.error?.code;
      throw refusal;
    }

    return await response.json();
  } catch (error) {
    console.error('API call failed:', error);
    throw error;
  }
}

// ── Load Instructors ──
let imRosterLoaded = false;

async function imLoadInstructors(options = {}) {
  // `focus`: a selector for the control that should have the keyboard once the
  // table is drawn again (the one it had was in the old rows). An event
  // (Refresh) carries none.
  const focus = typeof options?.focus === 'string' ? options.focus : '';
  try {
    // Every instructor, active or not: "Show inactive" and the search filter
    // here, so neither needs another request.
    const data = await imApiCall('/ops/instructors/list/?include_inactive=1');

    if (data.ok) {
      allInstructors = data.instructors;
      imRosterLoaded = true;
      imFilterInstructors();
      const lost = !document.activeElement || document.activeElement === document.body || !document.activeElement.isConnected;
      if (focus && lost) document.querySelector(focus)?.focus();
      $('imInstructorCount').textContent = T.nInstructors(allInstructors.filter(i => i.is_active).length);
    } else {
      throw new Error(data.error?.message || 'Failed to load instructors');
    }
  } catch (error) {
    notify.error(T.failedLoadInstructors + ': ' + error.message);
    imRenderInstructorTable([]); // Empty table
  }
}

function imRenderInstructorTable(instructors = null) {
  const tbody = $('imInstructorTable').getElementsByTagName('tbody')[0];
  const data = instructors || allInstructors;

  if (data.length === 0) {
    tbody.innerHTML = `<tr><td colspan="8" class="empty-note">${T.noInstructors}</td></tr>`;
    return;
  }

  // safeHtml escapes every value; the teaching-times pill comes from
  // instructor-time-rules.js, driven by the list's own `time_rules`.
  const dash = safeHtml`<span class="im-none" aria-label="—">—</span>`;
  const rules = window.InstructorTimeRules;
  tbody.innerHTML = data.map(instructor => {
    const id = Number(instructor.id);
    const name = instructor.full_name;
    const other = imOtherName(instructor);
    const department = imField(instructor.department);
    const email = imField(instructor.email);
    const employee = imField(instructor.employee_no);
    const action = instructor.is_active ? T.deactivate : T.activate;
    return String(safeHtml`<tr>
      <td>
        <div class="im-instructor-name">
          <strong>${name}</strong>
          ${other ? safeHtml`<span class="im-name-other">${other}</span>` : ''}
        </div>
      </td>
      <td>${department || dash}</td>
      <td>${email ? safeHtml`<bdi dir="ltr">${email}</bdi>` : dash}</td>
      <td>${employee ? safeHtml`<bdi dir="ltr">${employee}</bdi>` : dash}</td>
      <td class="text-center">${instructor.max_weekly_hours || dash}</td>
      <td>${rules ? rules.pill(instructor.time_rules) : dash}</td>
      <td><span class="pill-status ${instructor.is_active ? 'pill-g' : 'pill-muted'}">${instructor.is_active ? T.active : T.inactive}</span></td>
      <td>
        ${imMayChange(instructor) ? safeHtml`<div class="im-row-actions">
          <button type="button" class="btn btn-sm btn-neutral" data-im-edit="${id}" aria-label="${T.edit} — ${name}">${T.edit}</button>
          <button type="button" class="btn btn-sm btn-neutral" data-im-rules="${id}" aria-label="${T.teachingTimes} — ${name}">${T.times}</button>
          <button type="button" class="btn btn-sm btn-neutral" data-im-active="${id}" data-im-to="${instructor.is_active ? '0' : '1'}"
                  aria-label="${action} — ${name}">${action}</button>
        </div>` : dash}
      </td>
    </tr>`);
  }).join('');
}

/* Teaching times: the rules editor (instructor-time-rules.js), opened from
   the row. A save redraws the roster (the row's pill) before the dialog
   closes, so the keyboard goes back to the new Times button. */
function imOpenTimeRules(instructorId) {
  const instructor = allInstructors.find(i => i.id === instructorId);
  if (!instructor || !window.InstructorTimeRules) return;
  window.InstructorTimeRules.open(instructor, {
    returnFocus: () => document.querySelector(`[data-im-rules="${Number(instructorId)}"]`),
    dayNames: [T.sunday, T.monday, T.tuesday, T.wednesday, T.thursday],
    onSaved: (id, timeRules) => {
      const row = allInstructors.find(i => i.id === id);
      if (row) row.time_rules = timeRules;
      imFilterInstructors();
    },
  });
}

/* The second name under a roster name: the Arabic one, shown only when it
   says something the first does not (imports often store one name twice). */
function imOtherName(instructor) {
  const other = imField(instructor.full_name_ar);
  return other && other.trim() !== String(instructor.full_name || '').trim() ? other : '';
}

function imFilterInstructors() {
  const search = $('imInstructorSearch').value.toLowerCase().trim();
  const includeInactive = $('imIncludeInactive').checked;

  let filtered = allInstructors;

  if (!includeInactive) {
    filtered = filtered.filter(i => i.is_active);
  }

  if (search) {
    filtered = filtered.filter(i =>
      i.full_name.toLowerCase().includes(search) ||
      (i.full_name_ar && i.full_name_ar.includes(search)) ||
      (i.email && i.email.toLowerCase().includes(search)) ||
      (i.department && i.department.toLowerCase().includes(search)) ||
      (i.employee_no && i.employee_no.toLowerCase().includes(search))
    );
  }

  imRenderInstructorTable(filtered);
}

// ── Instructor CRUD ──

function imCreateInstructor() {
  isEditMode = false;
  $('imInstructorModalLabel').textContent = T.addTitle;
  imClearInstructorForm();
  // The "seed from advisor" picker is only meaningful when creating.
  const seed = $('imAdvisorSeedGroup');
  if (seed) seed.hidden = false;
  imLoadAdvisors();
  imShowInstructorModal(() => $('imCreateInstructor'));
}

// ── Advisor seed typeahead (custom dropdown — replaces the native datalist,
// which rendered an unstyleable list that overflowed the modal) ──
let imAdvisors = [];
let imAdvisorActiveIdx = -1;

async function imLoadAdvisors() {
  try {
    const data = await imApiCall('/ops/instructors/advisors/');
    if (data && data.ok) imAdvisors = data.advisors || [];
  } catch (e) { /* advisor seeding is optional — fail silent */ }
  // The picker may already be open on the empty list it had before.
  const picker = $('imAdvisorPicker');
  if (picker && document.activeElement === picker) imRenderAdvisorResults(picker.value);
}

function imRenderAdvisorResults(query) {
  const panel = $('imAdvisorResults');
  if (!panel) return;
  const raw = (query || '').trim();
  const q = raw.toLowerCase();
  const matches = imAdvisors.filter(a =>
    imField(a.full_name) &&  // skip junk advisors with no usable name ("null"/empty)
    (!q ||
      a.full_name.toLowerCase().includes(q) ||
      (a.email && a.email.toLowerCase().includes(q)) ||
      (a.full_name_ar && a.full_name_ar.includes(raw)))
  ).slice(0, 50);

  imAdvisorActiveIdx = -1;
  if (matches.length === 0) {
    panel.innerHTML = '<div class="im-ac-empty">' +
      (IS_AR ? 'لا يوجد مرشد مطابق' : 'No advisor matches') + '</div>';
  } else {
    panel.innerHTML = matches.map(a => {
      const idx = imAdvisors.indexOf(a);
      const sub = imField(a.department) || imField(a.email) || '';
      const badge = a.already_instructor
        ? `<span class="im-ac-badge">${IS_AR ? 'مُضاف' : 'added'}</span>` : '';
      return `<div class="im-ac-opt" role="option" data-idx="${idx}" onclick="imPickAdvisor(${idx})">
        <div class="im-ac-main"><strong>${escapeHtml(a.full_name)}</strong>${badge}</div>
        ${sub ? `<div class="im-ac-sub">${escapeHtml(sub)}</div>` : ''}
      </div>`;
    }).join('');
  }
  panel.style.display = 'block';
  $('imAdvisorPicker').setAttribute('aria-expanded', 'true');
}

function imHideAdvisorResults() {
  const panel = $('imAdvisorResults');
  if (panel) panel.style.display = 'none';
  const inp = $('imAdvisorPicker');
  if (inp) inp.setAttribute('aria-expanded', 'false');
  imAdvisorActiveIdx = -1;
}

function imMoveAdvisor(delta, opts) {
  if (!opts.length) return;
  let i = imAdvisorActiveIdx + delta;
  if (i < 0) i = opts.length - 1;
  if (i >= opts.length) i = 0;
  imAdvisorActiveIdx = i;
  opts.forEach((o, idx) => o.classList.toggle('is-active', idx === i));
  opts[i].scrollIntoView({ block: 'nearest' });
}

function imPickAdvisor(idx) {
  const a = imAdvisors[idx];
  if (!a) return;
  $('imInstructorName').value = a.full_name || '';
  imNames().clear();
  if (imField(a.email)) $('imInstructorEmail').value = a.email;
  if (imField(a.department)) $('imInstructorDepartment').value = a.department;
  if (imField(a.full_name_ar)) $('imInstructorNameAr').value = a.full_name_ar;
  $('imAdvisorPicker').value = a.full_name || '';
  imHideAdvisorResults();
  $('imInstructorName').focus();
}

function imEditInstructor(instructorId) {
  const instructor = allInstructors.find(i => i.id === instructorId);
  if (!instructor) return;

  isEditMode = true;
  $('imInstructorModalLabel').textContent = T.editTitle;
  imSayInForm('');
  imNames().clear();
  const seed = $('imAdvisorSeedGroup');
  if (seed) seed.hidden = true;

  $('imInstructorId').value = instructor.id;
  $('imInstructorName').value = instructor.full_name;
  $('imInstructorNameAr').value = imField(instructor.full_name_ar);
  $('imInstructorEmail').value = imField(instructor.email);
  $('imInstructorEmployeeNo').value = imField(instructor.employee_no);
  $('imInstructorDepartment').value = imField(instructor.department);
  $('imInstructorMaxHours').value = instructor.max_weekly_hours || '';
  $('imInstructorMaxHours').removeAttribute('aria-invalid');
  $('imInstructorActive').checked = instructor.is_active;

  // At close focus returns to this row's Edit; after a save the table is
  // drawn again and imLoadInstructors puts it on the new Edit.
  imShowInstructorModal(() => document.querySelector(`[data-im-edit="${Number(instructorId)}"]`) || $('imCreateInstructor'));
}

function imClearInstructorForm() {
  $('imInstructorId').value = '';
  if ($('imAdvisorPicker')) $('imAdvisorPicker').value = '';
  imHideAdvisorResults();
  $('imInstructorName').value = '';
  $('imInstructorNameAr').value = '';
  $('imInstructorEmail').value = '';
  $('imInstructorEmployeeNo').value = '';
  $('imInstructorDepartment').value = '';
  $('imInstructorMaxHours').value = '';
  $('imInstructorMaxHours').removeAttribute('aria-invalid');
  $('imInstructorActive').checked = true;
  imNames().clear();
  imSayInForm('');
}

function imShowInstructorModal(returnFocus) {
  const dialog = $('imInstructorDialog');
  window.UXControls.dialog.open(dialog, {
    initialFocus: () => (isEditMode ? $('imInstructorName') : $('imAdvisorPicker')),
    returnFocus,
  });
}

function imHideInstructorModal() {
  window.UXControls.dialog.close($('imInstructorDialog'));
}

/* The form's own message line: a toast behind a modal dialog is never seen. */
function imSayInForm(text) {
  const line = $('imInstructorError');
  if (!line) return;
  line.textContent = text;
  line.hidden = !text;
}

/* "Is it the same person?", asked inside the form. */
let imNameQuestion = null;
function imNames() {
  imNameQuestion ||= window.NameQuestion.forInput($('imInstructorName'), $('imNameQuestion'));
  return imNameQuestion;
}

async function imSaveInstructor() {
  const name = $('imInstructorName').value.trim();
  if (!name) {
    imSayInForm(T.nameRequired);
    $('imInstructorName').setAttribute('aria-invalid', 'true');
    $('imInstructorName').focus();
    return;
  }
  $('imInstructorName').removeAttribute('aria-invalid');
  // The browser gives '' for letters in a number field: a mistake, not "no limit".
  const hours = $('imInstructorMaxHours');
  const typedHours = hours.value.trim();
  if (hours.validity?.badInput || (typedHours && !(/^\d+$/.test(typedHours) && typedHours >= 1 && typedHours <= 40))) {
    imSayInForm(T.hoursInvalid);
    hours.setAttribute('aria-invalid', 'true');
    hours.focus();
    return;
  }
  hours.removeAttribute('aria-invalid');
  imSayInForm('');

  const payload = {
    full_name: name,
    full_name_ar: $('imInstructorNameAr').value.trim() || null,
    email: $('imInstructorEmail').value.trim() || null,
    employee_no: $('imInstructorEmployeeNo').value.trim() || null,
    department: $('imInstructorDepartment').value.trim() || null,
    max_weekly_hours: typedHours ? Number(typedHours) : null,
    is_active: $('imInstructorActive').checked,
    person: imNames().answer(),
  };

  if (isEditMode) {
    payload.id = parseInt($('imInstructorId').value);
  }

  try {
    const endpoint = isEditMode ? '/ops/instructors/update/' : '/ops/instructors/create/';
    const data = await imApiCall(endpoint, {
      method: 'POST',
      body: JSON.stringify(payload)
    });

    if (data.ok) {
      imHideInstructorModal();
      notify.success(T.instructorSaved);
      imLoadInstructors({ focus: isEditMode ? `[data-im-edit="${Number(payload.id)}"]` : '#imCreateInstructor' });
    } else {
      throw new Error(data.error?.message || 'Failed to save instructor');
    }
  } catch (error) {
    imSayInForm(error.message);
    if (error.question) imNames().ask(error.question);
  }
}

async function imToggleInstructorActive(instructorId, isActive) {
  if (!isActive) {
    const who = allInstructors.find(i => i.id === instructorId);
    const ok = await dlg.confirm({
      title: T.confirmDeactivate,
      body: `<p>${escapeHtml(T.confirmDeactivateBody(who ? who.full_name : ''))}</p>`,
      kind: 'warning',
      confirmText: T.deactivateConfirm,
    });
    if (!ok) return;
  }
  try {
    const data = await imApiCall('/ops/instructors/set-active/', {
      method: 'POST',
      body: JSON.stringify({ id: instructorId, is_active: isActive })
    });

    if (data.ok) {
      notify.success(isActive ? T.instructorActivated : T.instructorDeactivated);
      imLoadInstructors({ focus: `[data-im-active="${Number(instructorId)}"]` });
    } else {
      throw new Error(data.error?.message || 'Failed to update instructor');
    }
  } catch (error) {
    notify.error(error.message);
  }
}

// ── Load Report (scenario-independent: per-instructor over course assignments) ──
async function imLoadReport() {
  $('imReportContent').innerHTML = `<div class="im-assignment-notice"><span>${T.loading || 'Loading…'}</span></div>`;
  try {
    const data = await imApiCall('/ops/instructors/load-report/');
    if (data.ok) {
      imRenderReport(data);
    } else {
      throw new Error(data.error?.message || 'Failed to load report');
    }
  } catch (error) {
    notify.error(T.failedLoadReport + ': ' + error.message);
    $('imReportContent').innerHTML = `
      <div class="im-assignment-notice">
        <svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12" y2="8"/></svg>
        <span>${T.noReportData}</span>
      </div>`;
  }
}

function imRenderReport(data) {
  if (!data.rows || data.rows.length === 0) {
    $('imReportContent').innerHTML = `
      <div class="im-assignment-notice">
        <svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12" y2="8"/></svg>
        <span>${T.noReportData}</span>
      </div>`;
    return;
  }

  const rows = [...data.rows].sort((a, b) => (Number(b.total_credit_hours) || 0) - (Number(a.total_credit_hours) || 0)
    || (Number(b.course_count) || 0) - (Number(a.course_count) || 0)
    || String(a.full_name || '').localeCompare(String(b.full_name || ''), IS_AR ? 'ar' : 'en'));
  const count = status => rows.filter(row => row.load_status === status).length;
  const over = count('over');
  const stat = (label, value, tone = '') => `<div class="ux-stat"${tone ? ` data-tone="${tone}"` : ''}><dt>${label}</dt><dd>${value}</dd></div>`;
  let html = `<section class="ux-stat-strip im-report-summary" aria-label="${T.summary}"><div class="ux-stat-group"><dl>`
    + stat(T.withLoad, rows.filter(row => Number(row.course_count) > 0).length)
    + stat(T.coursesAssigned, data.totals ? data.totals.course_count : '—')
    + stat(T.creditHours, data.totals ? data.totals.total_credit_hours : '—')
    + stat(T.overLimit, over, over ? 'warning' : 'ok')
    + stat(T.noLimit, count('na'))
    + '</dl></div></section>';
  html += '<div class="table-wrap">';
  html += `<table class="tbl-card im-table im-report-table" id="imReportTable" aria-label="${escapeHtml(T.loadStatus)}">`;
  html += '<thead><tr>';
  html += `
    <th scope="col">${T.instructor}</th>
    <th scope="col">${T.department}</th>
    <th scope="col">${T.programs}</th>
    <th scope="col" class="text-center">${T.courses}</th>
    <th scope="col" class="text-center">${T.distinctCourses}</th>
    <th scope="col" class="text-center">${T.creditHours}</th>
    <th scope="col">${T.loadStatus}</th>
  `;
  html += '</tr></thead><tbody>';

  rows.forEach(row => {
    const loadStatusClass = { under: 'pill-b', at: 'pill-g', over: 'pill-a' }[row.load_status] || 'pill-muted';

    const other = imOtherName(row);
    const dash = '<span class="im-none" aria-label="—">—</span>';
    // No weekly limit set: there is nothing to measure the load against, so
    // it is said in plain words, not as a status badge.
    const status = row.load_status === 'na'
      ? `<span class="im-none">${T.na}</span>`
      : `<span class="pill-status ${loadStatusClass}">${T[row.load_status] || escapeHtml(row.load_status)}</span>`;
    html += `<tr>
      <td>
        <div class="im-instructor-name">
          <strong>${escapeHtml(row.full_name)}</strong>
          ${other ? `<span class="im-name-other">${escapeHtml(other)}</span>` : ''}
        </div>
      </td>
      <td>${imField(row.department) ? escapeHtml(imField(row.department)) : dash}</td>
      <td>${(row.programs || []).map(p => `<span class="cr-id">${escapeHtml(p)}</span>`).join(' ') || dash}</td>
      <td class="text-center">${row.course_count}</td>
      <td class="text-center">${row.distinct_courses}</td>
      <td class="text-center">${row.total_credit_hours}</td>
      <td>${status}</td>
    </tr>`;
  });

  // Add totals row
  if (data.totals) {
    html += `<tr class="im-report-totals">
      <td><strong>${T.totalRow}</strong></td>
      <td></td>
      <td></td>
      <td class="text-center"><strong>${data.totals.course_count}</strong></td>
      <td></td>
      <td class="text-center"><strong>${data.totals.total_credit_hours}</strong></td>
      <td></td>
    </tr>`;
  }

  html += '</tbody></table></div>';

  $('imReportContent').innerHTML = html;
  imCards('imReportTable', { title: [0] });
}

// ── Utility Functions ──

/* On a phone each row of a table is a card (wireMobileCards). Its cells say what they are by
   the heading of their column; those of the `title`, and the `plain` ones, need no heading. */
function imCards(id, { title, plain = [], hide, action }) {
  const heads = [...$(id).tHead.rows[0].cells].map(th => th.querySelector('abbr')?.title || th.textContent.trim());
  wireMobileCards(id, {
    labels: heads.map((words, at) => ([...title, ...plain, action].includes(at) ? '' : words)),
    primaryCols: title, hideCols: hide, actionCol: action,
  });
}

/* A course name as people write it. The registrar stores names in capitals
   ("INTRODUCTION TO CHEMISTRY"); such a name is shown in title case, with
   short joining words in lower case and Roman numerals and known acronyms
   kept. A name that already has lower case is shown as stored. */
const IM_KEEP_UPPER = new Set(['I', 'II', 'III', 'IV', 'V', 'VI', 'VII', 'VIII', 'IX', 'X',
  'AI', 'IT', 'IS', 'CS', 'DS', 'UI', 'UX', 'IOT', 'API', 'SQL', 'OS', 'ML', 'NLP', 'HCI', 'GIS', 'ERP', 'ICT', 'OOP', 'CAD', 'PC', 'GPU', 'CPU', 'VR', 'AR']);
const IM_LOWER = new Set(['A', 'AN', 'AND', 'AS', 'AT', 'BY', 'FOR', 'FROM', 'IN', 'OF', 'ON', 'OR', 'THE', 'TO', 'WITH']);
function imCourseName(name) {
  const text = String(name ?? '').trim();
  if (!text || /[a-z]/.test(text) || !/[A-Z]/.test(text)) return text;
  let first = true;
  return text.replace(/[A-Z][A-Z'’]*/g, word => {
    const out = IM_KEEP_UPPER.has(word) ? word
      : (!first && IM_LOWER.has(word)) ? word.toLowerCase()
      : word.charAt(0) + word.slice(1).toLowerCase();
    first = false;
    return out;
  });
}

/* Text for HTML, safe in text AND in a quoted attribute: names and codes
   from the server go into aria-label and data-* as well as cells. */
function escapeHtml(text) {
  if (text === null || text === undefined) return '';
  return String(text).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

// Normalise placeholder-ish values to a blank string. Messy imports/seeds can
// store the literal strings "None"/"null", which would otherwise render as text
// in the roster/report instead of an em-dash.
function imField(value) {
  if (value === null || value === undefined) return '';
  const s = String(value).trim();
  const low = s.toLowerCase();
  return s === '' || low === 'none' || low === 'null' ? '' : s;
}

// ── Event Handlers ──
if ($('imAdvisorPicker')) {
  const _picker = $('imAdvisorPicker');
  _picker.addEventListener('input', function () { imRenderAdvisorResults(this.value); });
  _picker.addEventListener('focus', function () { imRenderAdvisorResults(this.value); });
  _picker.addEventListener('keydown', function (e) {
    const opts = $$('#imAdvisorResults .im-ac-opt');
    if (e.key === 'Escape') { imHideAdvisorResults(); }
    else if (e.key === 'ArrowDown') { e.preventDefault(); imMoveAdvisor(1, opts); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); imMoveAdvisor(-1, opts); }
    else if (e.key === 'Enter') {
      e.preventDefault();
      const t = opts[imAdvisorActiveIdx] || opts[0];
      if (t) t.click();
    }
  });
  // Close on click outside the seed group.
  document.addEventListener('click', function (e) {
    if (!e.target.closest('#imAdvisorSeedGroup')) imHideAdvisorResults();
  });
}

// ============================================================
// COURSE ASSIGNMENT MODULE (ca namespace)
// ============================================================

const ca = {
  // ── State ──
  courses: [],
  selectedCourses: new Set(),
  currentProgram: '',
  currentSection: 'M',
  popoverVisible: false,
  activePopoverCourse: null,
  popoverTrigger: null,   // element to restore focus to on close
  activeOptIndex: -1,     // keyboard-highlighted result index
  searchSeq: 0,           // request token: drop stale typeahead responses
  pendingFocus: null,     // {code, selector} to focus after the next render
  queue: Promise.resolve(), // saves of the table run one at a time, in order
  stale: false,             // a refresh after a save failed: reload before the next save

  // Run `task` after every earlier one has finished (a failure never breaks the chain).
  enqueue(task) {
    const run = this.queue.then(task);
    this.queue = run.catch(() => {});
    return run;
  },

  // ── Main loader ──
  // quiet: refresh in place after a save: no "Loading…" row, the table stays as it is.
  async loadCourses({ quiet = false } = {}) {
    const program = $('caProgram').value.trim();
    this.markSection(program);
    const section = this.currentSection;

    if (program !== this.currentProgram) {
      // Ticked courses belong to the programme they were ticked in.
      this.selectedCourses.clear();
      this.updateBulkBar();
    }
    this.currentProgram = program;
    if (!program) {
      this.renderEmptyTable();
      return;
    }
    const tbody = $('caTable').querySelector('tbody');
    if (!quiet) tbody.innerHTML = '<tr><td colspan="7" class="empty-note">' + T.loading + '</td></tr>';
    // The user moved to another programme or section while this was loading.
    const moved = () => program !== this.currentProgram || section !== this.currentSection;

    try {
      const params = new URLSearchParams({ program, section });
      const data = await imApiCall(`/ops/instructors/course-assignments/?${params}`);
      if (moved()) return;

      if (data.ok) {
        this.courses = data.courses || [];
        this.stale = false;
        this.renderTable();
        this.updateStatusPills();
      } else {
        throw new Error(data.error?.message || T.failedLoadCourses);
      }
    } catch (error) {
      if (moved()) return;
      notify.error(T.failedLoadCourses + ': ' + error.message);
      if (quiet) {
        // The table on screen may lack the save that asked for this refresh.
        this.stale = true;
        this.renderTable();
      } else {
        this.renderEmptyTable();
      }
    }
  },

  // ── Section toggle ──
  // A radio group: the chosen side is the group's tab stop. One that the roles do not show
  // cannot be chosen, and the other one is then.
  markSection(program) {
    const sides = imSides(program);
    if (!sides.includes(this.currentSection)) this.currentSection = sides[0];
    $$('#caSection [data-sec]').forEach(btn => {
      const isActive = btn.dataset.sec === this.currentSection;
      btn.setAttribute('aria-checked', String(isActive));
      btn.tabIndex = isActive ? 0 : -1;
      btn.disabled = !sides.includes(btn.dataset.sec);
    });
  },

  setSection(section) {
    this.currentSection = section;
    this.markSection(this.currentProgram);
    this.selectedCourses.clear();
    this.updateBulkBar();

    if (this.currentProgram) {
      this.loadCourses();
    }
  },

  // ── Table rendering ──
  // discardTyped {code, selector}: that control shows what is stored, not what was typed.
  renderTable({ discardTyped = null } = {}) {
    if (!this.currentProgram) {
      this.renderEmptyTable();
      return;
    }
    const tbody = $('caTable').querySelector('tbody');
    const kept = this.captureFocus(tbody, discardTyped);

    if (this.courses.length === 0) {
      tbody.innerHTML = '<tr><td colspan="7" class="empty-note">' + T.noCourses + '</td></tr>';
      return;
    }

    tbody.innerHTML = this.courses.map((course, idx) => {
      const checked = this.selectedCourses.has(course.course_code) ? 'checked' : '';
      // A kept placeholder (unmapped elective slot) or an orphan (a code no longer
      // scheduled) can never fan onto a section, so new assignment to it is
      // disabled — assigning there would recreate the very orphan this fix
      // removes. Existing assignments stay clearable via the chip's × button.
      const unschedulable = course.is_placeholder || course.is_orphan;
      const mayAssign = imMayAssign();
      const unschedulableHint = course.is_placeholder ? T.slotHint : T.orphanHint;
      let assignmentCell;
      // Codes travel in data attributes (escaped), never inside inline script.
      const code = escapeHtml(course.course_code);
      const teachers = this.teachersOf(course);
      if (!mayAssign) {
        assignmentCell = teachers.length
          ? String(safeHtml`<div class="ca-teachers">${teachers.map(t => safeHtml`<div class="ca-teacher"><span class="ca-teacher-name">${t.full_name}</span></div>`)}</div>`)
          : '<span class="im-none" aria-label="—">—</span>';
      } else if (teachers.length) {
        // Every linked teacher with an optional limit; one teacher's × clears the
        // course, with several it removes only that teacher.
        const single = teachers.length === 1;
        const raw = course.course_code;
        const rows = teachers.map(t => {
          const id = Number(t.id);
          const limit = Number.isInteger(t.max_sections) ? t.max_sections : '';
          const removeLabel = `${single ? T.unassign : T.removeInstructor} ${t.full_name} — ${raw}`;
          const removeButton = single
            ? safeHtml`<button type="button" class="ca-teacher-x" data-ca-clear="${raw}" aria-label="${removeLabel}">×</button>`
            : safeHtml`<button type="button" class="ca-teacher-x" data-ca-remove="${id}" data-ca-code="${raw}" aria-label="${removeLabel}">×</button>`;
          return safeHtml`<div class="ca-teacher">
             <span class="ca-teacher-name">${t.full_name}</span>
             <label class="ca-limit"><span class="ca-limit-label">${T.maxSections}</span>
               <input type="number" class="ca-limit-input" min="1" max="99" step="1" inputmode="numeric"
                      placeholder="${T.maxDefault}" value="${limit}" data-ca-limit="${id}" data-ca-code="${raw}"
                      aria-describedby="caLimitsHelp" aria-label="${T.maxSections} — ${t.full_name} — ${raw}"></label>
             ${removeButton}
           </div>`;
        });
        const add = unschedulable ? '' : safeHtml`<button type="button" class="ca-assign-add" data-ca-assign="${raw}"
                   aria-haspopup="dialog" aria-label="${T.addInstructor.replace(/^\+\s*/, '')} — ${raw}">${T.addInstructor}</button>`;
        const all = single ? '' : safeHtml`<button type="button" class="ca-assign-add" data-ca-clear="${raw}"
                   aria-label="${T.removeAll} — ${raw}">${T.removeAll}</button>`;
        assignmentCell = safeHtml`<div class="ca-teachers">${rows}<div class="ca-teachers-actions">${add}${all}</div></div>`.toString();
      } else if (unschedulable) {
        assignmentCell = `<button type="button" class="ca-assign-add" disabled aria-disabled="true"
                   title="${escapeHtml(unschedulableHint)}" aria-label="${escapeHtml(unschedulableHint)}">${T.addAssign}</button>`;
      } else {
        assignmentCell = `<button type="button" class="ca-assign-add" data-ca-assign="${code}"
                   aria-haspopup="dialog" aria-label="${T.assign} — ${code}">${T.addAssign}</button>`;
      }

      // Course-code badge: real elective (offered/not-offered), an unmapped
      // elective slot, or a legacy orphaned assignment. The distinction is also
      // exposed as visually-hidden text so it isn't colour/tooltip-only (a11y).
      let tag = '';
      if (course.is_elective) {
        const lbl = course.offered_this_term ? T.offeredThisTerm : T.notOfferedThisTerm;
        tag = `<span class="ca-elective-tag${course.offered_this_term ? ' is-offered' : ''}" title="${escapeHtml(lbl)}">${T.elective}<span class="sr-only"> — ${escapeHtml(lbl)}</span></span>`;
      } else if (course.is_placeholder) {
        tag = `<span class="ca-elective-tag" title="${escapeHtml(T.slotHint)}">${T.electiveSlot}<span class="sr-only"> — ${escapeHtml(T.slotHint)}</span></span>`;
      } else if (course.is_orphan) {
        tag = `<span class="ca-elective-tag ca-tag-warn" title="${escapeHtml(T.orphanHint)}">${T.legacy}<span class="sr-only"> — ${escapeHtml(T.orphanHint)}</span></span>`;
      }

      const cr = (course.credit_hours === null || course.credit_hours === undefined) ? '—' : course.credit_hours;

      // Un-schedulable rows can't be assigned, so they can't be bulk-selected either.
      const cbDisabled = unschedulable || !mayAssign ? 'disabled aria-disabled="true"' : '';

      return `<tr data-course="${code}">
        <td><label class="im-tick"><input type="checkbox" ${checked} ${cbDisabled} data-ca-course="${code}" aria-label="${code}"></label></td>
        <td class="im-col-num">${idx + 1}</td>
        <td><bdi class="cr-id">${code}</bdi>${tag}</td>
        <td>${escapeHtml(imCourseName(course.course_name))}</td>
        <td class="text-center">${T.term(course.programme_term)}</td>
        <td class="text-center">${cr}</td>
        <td class="ca-assign-cell">${assignmentCell}</td>
      </tr>`;
    }).join('');
    if (this.restoreFocus(kept)) this.pendingFocus = null;
    else this.applyPendingFocus();
  },

  // The control of the table that has the keyboard, so a re-render can give it back
  // with the text typed in it and not yet saved.
  captureFocus(tbody, discardTyped) {
    const el = document.activeElement;
    if (!el || !tbody.contains(el)) return null;
    const row = el.closest('tr[data-course]');
    if (!row) return null;
    let selector = null;
    for (const attr of ['data-ca-limit', 'data-ca-remove']) {
      if (el.hasAttribute(attr)) selector = `[${attr}="${el.getAttribute(attr)}"]`;
    }
    for (const attr of ['data-ca-assign', 'data-ca-clear', 'data-ca-course']) {
      if (!selector && el.hasAttribute(attr)) selector = `[${attr}]`;
    }
    if (!selector) return null;
    const code = row.dataset.course;
    // Only text the user typed and has not saved: an untouched box takes the
    // refreshed value.
    const keepText = el.hasAttribute('data-ca-limit') && el.value !== el.defaultValue
      && !(discardTyped && discardTyped.code === code && discardTyped.selector === selector);
    return {
      code, selector,
      text: keepText ? el.value : null,
      from: keepText ? el.selectionStart : null,
      to: keepText ? el.selectionEnd : null,
    };
  },

  restoreFocus(kept) {
    if (!kept) return false;
    const row = [...$$('#caTable tbody tr[data-course]')].find(r => r.dataset.course === kept.code);
    const el = row && row.querySelector(kept.selector);
    if (!el) return false;
    if (kept.text !== null) el.value = kept.text;
    el.focus();
    if (kept.text !== null && kept.from !== null && el.setSelectionRange) {
      try { el.setSelectionRange(kept.from, kept.to); } catch (error) { /* a number box has no selection */ }
    }
    return true;
  },

  // A re-render replaces the row; give the keyboard back to where it was, but only
  // when nothing else has it (a control of the table keeps its own focus, above).
  applyPendingFocus() {
    const want = this.pendingFocus;
    this.pendingFocus = null;
    if (!want) return;
    const active = document.activeElement;
    if (active && active !== document.body) return;
    const row = [...$$('#caTable tbody tr[data-course]')].find(r => r.dataset.course === want.code);
    const el = row && row.querySelector(want.selector);
    if (el && el.focus) el.focus();
  },

  // Everyone linked to a course: the primary first, then the others.
  teachersOf(course) {
    return [course.instructor, ...(course.co_instructors || [])].filter(Boolean);
  },

  teacherPayload(teachers) {
    return teachers.map(t => ({ id: t.id, max_sections: Number.isInteger(t.max_sections) ? t.max_sections : null }));
  },

  renderEmptyTable() {
    this.courses = [];
    const tbody = $('caTable').querySelector('tbody');
    tbody.innerHTML = '<tr><td colspan="7" class="empty-note">' + T.selectProgram + '</td></tr>';
    this.updateStatusPills(0, 0);
  },

  // ── Course filtering ──
  filterCourses() {
    const query = $('caSearch').value.toLowerCase().trim();
    let visible = 0;
    $$('#caTable tbody tr[data-course]').forEach(row => {
      const courseCode = row.dataset.course;
      const course = this.courses.find(c => c.course_code === courseCode);
      if (!course) return;

      const matches = !query ||
        course.course_code.toLowerCase().includes(query) ||
        String(course.course_name || '').toLowerCase().includes(query) ||
        this.teachersOf(course).some(t => String(t.full_name || '').toLowerCase().includes(query));

      row.style.display = matches ? '' : 'none';
      if (matches) visible++;
    });

    // Distinguish "search found nothing" from "no courses loaded"
    const existing = $('caNoMatch');
    if (visible === 0 && this.courses.length > 0) {
      if (!existing) {
        $('caTable').querySelector('tbody').insertAdjacentHTML(
          'beforeend',
          `<tr id="caNoMatch"><td colspan="7" class="empty-note">${T.noMatch}</td></tr>`
        );
      }
    } else if (existing) {
      existing.remove();
    }
  },

  // ── Selection management ──
  toggleCourse(courseCode, checkbox) {
    if (checkbox.checked) {
      this.selectedCourses.add(courseCode);
    } else {
      this.selectedCourses.delete(courseCode);
    }
    this.updateBulkBar(checkbox);
  },

  toggleAllCourses(checkbox) {
    const visibleCheckboxes = $$('#caTable tbody tr[data-course]:not([style*="display: none"]) input[type="checkbox"]:not([disabled])');
    visibleCheckboxes.forEach(cb => {
      cb.checked = checkbox.checked;
      const courseCode = cb.closest('tr').dataset.course;
      if (checkbox.checked) {
        this.selectedCourses.add(courseCode);
      } else {
        this.selectedCourses.delete(courseCode);
      }
    });
    this.updateBulkBar(checkbox);
  },

  // ── Bulk assignment bar ──
  // It comes and goes above the courses. The box that was `ticked` stays where it is on the
  // screen, as far as the page can be scrolled (Safari does not see to that by itself).
  updateBulkBar(ticked = null) {
    const count = this.selectedCourses.size;
    const bar = $('caBulkbar');
    const page = ticked?.closest('main');
    const top = () => ticked.closest('label').getBoundingClientRect().top;
    const before = page && top();

    bar.classList.toggle('d-none', !count);
    if (count) $('caBulkCount').textContent = count;
    if (!page) return;
    page.scrollTop += top() - before;
    // On a phone the bar stays at the top of the screen: a box that is under it comes out.
    page.scrollTop -= Math.max(0, bar.getBoundingClientRect().bottom - top());
  },

  // ── Status pills ──
  updateStatusPills(assignedCount = null, unassignedCount = null) {
    if (assignedCount === null) {
      assignedCount = this.courses.filter(c => c.instructor).length;
      unassignedCount = this.courses.filter(c => !c.instructor).length;
    }

    const assignedPill = $('caAssigned');
    const unassignedPill = $('caUnassigned');

    if (assignedPill) {
      assignedPill.querySelector('.ca-pill-count').textContent = assignedCount;
    }
    if (unassignedPill) {
      unassignedPill.querySelector('.ca-pill-count').textContent = unassignedCount;
    }
  },

  // ── Assignment popover ──
  showAssignPopover(courseCode, event, opener = null) {
    event.stopPropagation();
    this.hideAssignPopover();

    this.activePopoverCourse = courseCode;
    this.popoverTrigger = opener || event.currentTarget || event.target;
    this.activeOptIndex = -1;
    const popover = $('caPop');
    const searchInput = $('caPopSearch');
    const trigger = this.popoverTrigger;
    $('caPopFor').textContent = T.assignTo(courseCode);

    // `position: fixed` only resolves against the viewport when no ancestor is
    // transformed. The page wrapper (.content-wrap) carries a transform, which
    // would otherwise re-anchor the popover to the wrapper and throw it
    // off-screen. Hoisting to <body> once makes fixed positioning correct.
    if (popover.parentElement !== document.body) document.body.appendChild(popover);

    const gap = 6;
    const margin = 8;
    const isRTL = document.documentElement.dir === 'rtl';
    const rect = trigger.getBoundingClientRect();

    popover.style.display = 'flex';

    // Horizontal: the trigger's leading edge (the right one in RTL), on the screen.
    const pw = popover.offsetWidth;
    const left = isRTL ? rect.right - pw : rect.left;
    popover.style.left = Math.max(margin, Math.min(left, window.innerWidth - pw - margin)) + 'px';

    // Vertical: under the trigger, or over it where a whole list (250px) has no room
    // below and more above. It is held by the edge beside the trigger: the names come
    // later, and it grows away from it, as far as there is room.
    const above = rect.top - gap - margin;
    const below = window.innerHeight - rect.bottom - gap - margin;
    const over = below < 250 && above > below;
    popover.style.top = over ? 'auto' : rect.bottom + gap + 'px';
    popover.style.bottom = over ? window.innerHeight - rect.top + gap + 'px' : 'auto';
    popover.style.maxHeight = (over ? above : below) + 'px';
    popover.setAttribute('aria-hidden', 'false');
    if (trigger.setAttribute) trigger.setAttribute('aria-expanded', 'true');

    this.popoverVisible = true;

    // Focus search
    setTimeout(() => searchInput.focus(), 50);

    // Load initial results
    this.searchInstructors('');
  },

  hideAssignPopover() {
    if (!this.popoverVisible) return;

    const popover = $('caPop');
    popover.style.display = 'none';
    popover.setAttribute('aria-hidden', 'true');
    $('caPopSearch').removeAttribute('aria-activedescendant');

    const active = document.activeElement;
    const keyboardFree = !active || active === document.body || popover.contains(active);
    this.popoverVisible = false;
    this.activePopoverCourse = null;
    this.activeOptIndex = -1;

    // Clear search
    $('caPopSearch').value = '';

    // Return focus to the trigger if it still exists (it won't after a
    // re-render following a successful assign — guarded to avoid throwing).
    const trigger = this.popoverTrigger;
    if (trigger) {
      if (trigger.setAttribute) trigger.setAttribute('aria-expanded', 'false');
      if (keyboardFree && document.contains(trigger) && trigger.focus) trigger.focus();
    }
    this.popoverTrigger = null;
  },

  // ── Keyboard navigation within the results list ──
  moveActiveOpt(delta) {
    const opts = $$('#caPopResults .ca-pop-opt');
    if (!opts.length) return;
    let i = this.activeOptIndex + delta;
    if (i < 0) i = opts.length - 1;
    if (i >= opts.length) i = 0;
    this.activeOptIndex = i;
    opts.forEach((o, idx) => o.classList.toggle('is-active', idx === i));
    opts[i].scrollIntoView({ block: 'nearest' });
    $('caPopSearch').setAttribute('aria-activedescendant', opts[i].id);
  },

  // ── Instructor search ──
  async searchInstructors(query) {
    const resultsDiv = $('caPopResults');
    this.activeOptIndex = -1;
    $('caPopSearch').removeAttribute('aria-activedescendant');

    if (!query.trim()) {
      resultsDiv.innerHTML = '<div class="ca-pop-hint">' + T.startTyping + '</div>';
      return;
    }

    const seq = ++this.searchSeq;   // request token
    resultsDiv.innerHTML = '<div class="ca-pop-loading">' + T.loading + '</div>';

    try {
      const params = new URLSearchParams({ q: query.trim(), picker: '1' });
      const data = await imApiCall(`/ops/instructors/list/?${params}`);

      if (seq !== this.searchSeq) return;   // a newer search superseded this one
      if (data.ok) {
        this.renderInstructorResults(data.instructors || []);
      }
    } catch (error) {
      if (seq !== this.searchSeq) return;
      resultsDiv.innerHTML = '<div class="ca-pop-error">' + T.networkError + '</div>';
    }
  },

  renderInstructorResults(instructors) {
    const resultsDiv = $('caPopResults');
    this.activeOptIndex = -1;

    if (instructors.length === 0) {
      resultsDiv.innerHTML = '<div class="ca-pop-hint">' + T.noInstructors + '</div>';
      return;
    }

    resultsDiv.innerHTML = instructors.map((inst, idx) =>
      `<div class="ca-pop-opt" id="caPopOpt${idx}" role="option" aria-selected="false"
            data-id="${Number(inst.id)}">
         <strong>${escapeHtml(inst.full_name)}</strong>
         ${imField(inst.department) ? `<div class="ca-pop-dept">${escapeHtml(imField(inst.department))}</div>` : ''}
       </div>`
    ).join('');
  },

  // ── Assignment actions ──
  // The picker ADDS a teacher: the others stay, with their limits.
  async assignInstructor(instructorId) {
    const code = this.activePopoverCourse;
    if (!code) return;
    await this.saveTeachers(code, list => {
      if (list.some(t => t.id === instructorId)) return null;   // already linked: nothing to add
      return [...list, { id: instructorId, max_sections: null }];
    }, '[data-ca-assign]', { closePopover: true });
  },

  // Save the teachers of some courses of the table ([course, its teachers]), all of them or
  // none. `seen` says which list was changed here: the server refuses the save when somebody
  // else has saved another one meanwhile.
  postLists(lists) {
    return imApiCall('/ops/instructors/course-assignments/set/', {
      method: 'POST',
      body: JSON.stringify({
        section: this.currentSection,
        lists: lists.map(([course, instructors]) => ({
          program: this.currentProgram, course_code: course.course_code, seen: course.version, instructors,
        })),
      }),
    });
  },

  // Change a course's whole teacher list (order kept: the first is the primary).
  // `build` gets the list as it stands WHEN THIS RUNS (after every earlier save and
  // its refresh) and returns the list to post, or null for no change.
  saveTeachers(code, build, focusSelector, { closePopover = false } = {}) {
    const program = this.currentProgram;
    const section = this.currentSection;
    return this.enqueue(async () => {
      const stored = { discardTyped: focusSelector ? { code, selector: focusSelector } : null };
      if (program !== this.currentProgram || section !== this.currentSection) {
        if (closePopover) this.hideAssignPopover();
        return;
      }
      // Never build a list from a table that failed to refresh: it may lack an
      // earlier save, and posting it would undo that save.
      if (this.stale) {
        await this.loadCourses({ quiet: true });   // reports its own failure
        if (this.stale) {
          if (closePopover) this.hideAssignPopover();
          this.renderTable(stored);
          return;
        }
      }
      try {
        const course = this.courses.find(c => c.course_code === code);
        const list = course ? build(this.teacherPayload(this.teachersOf(course))) : null;
        if (!list) {
          if (closePopover) this.hideAssignPopover();
          return;
        }
        await this.postLists([[course, list]]);
        notify.success(T.assignmentUpdated);
        if (closePopover) this.hideAssignPopover();
        this.pendingFocus = focusSelector ? { code, selector: focusSelector } : null;
        await this.loadCourses({ quiet: true }); // refresh in place, before the next save
      } catch (error) {
        notify.error(error.message);
        // put back what the server still holds
        this.renderTable(stored);
        if (error.code === 'STALE') await this.loadCourses({ quiet: true });
      }
    });
  },

  async saveLimit(code, instructorId, input) {
    const raw = input.value.trim();
    const selector = `[data-ca-limit="${instructorId}"]`;
    // A number box reports '' for text it cannot read ("2e", "-"). That is a
    // typing mistake, never a request to clear the saved limit.
    const unreadable = !!(input.validity && input.validity.badInput);
    let limit = null;
    if (unreadable || raw !== '') {
      limit = !unreadable && /^\d+$/.test(raw) ? Number(raw) : NaN;
      if (!(limit >= 1 && limit <= 99)) {
        notify.error(T.limitInvalid);
        this.renderTable({ discardTyped: { code, selector } });
        return;
      }
    }
    await this.saveTeachers(code, list => {
      const current = list.find(t => t.id === instructorId);
      if (!current || current.max_sections === limit) return null;
      return list.map(t => (t.id === instructorId ? { ...t, max_sections: limit } : t));
    }, selector);
  },

  async removeTeacher(code, instructorId) {
    await this.saveTeachers(code, list => list.filter(t => t.id !== instructorId), '[data-ca-assign]');
  },

  async clearAssignment(courseCode, event) {
    event.stopPropagation();
    await this.saveTeachers(courseCode, list => (list.length ? [] : null), '[data-ca-assign]');
  },

  // ── Bulk assignment ──
  async executeBulkAssign() {
    if (this.selectedCourses.size === 0) {
      notify.error(T.selectCourses);
      return;
    }

    const typeahead = $('caBulkTypeahead');
    const query = typeahead.value.trim();

    if (!query) {
      notify.error(T.selectInstructor);
      return;
    }

    // The instructor the user named: an exact name, else the only active
    // instructor whose name contains the text. Several matches assign nothing.
    try {
      if (!imRosterLoaded) await imLoadInstructors();
      const wanted = query.toLowerCase();
      const active = allInstructors.filter(i => i.is_active);
      const named = i => [i.full_name, imField(i.full_name_ar)].filter(Boolean).map(n => n.toLowerCase());
      const exact = active.filter(i => named(i).includes(wanted));
      const partial = active.filter(i => named(i).some(n => n.includes(wanted)));
      const matches = exact.length ? exact : partial;
      if (matches.length !== 1) {
        notify.warning(matches.length ? T.severalMatch(matches.length) : T.selectInstructor);
        return;
      }

      const { id } = matches[0];
      const program = this.currentProgram;
      const section = this.currentSection;
      await this.enqueue(async () => {
        // Its turn, after every earlier save: from the lists as they are by now.
        if (this.stale) await this.loadCourses({ quiet: true });
        if (this.stale || program !== this.currentProgram || section !== this.currentSection) return;
        // Who teaches one of the courses already stays there.
        const lists = this.courses
          .filter(course => this.selectedCourses.has(course.course_code))
          .map(course => [course, this.teacherPayload(this.teachersOf(course))])
          .filter(([, teachers]) => !teachers.some(t => t.id === id))
          .map(([course, teachers]) => [course, [...teachers, { id, max_sections: null }]]);
        if (lists.length) {
          await this.postLists(lists);
          notify.success(T.bulkAssignCompleted + ': ' + T.nAssigned(lists.length));
        } else {
          notify.warning(T.alreadyNamed);
        }
        this.selectedCourses.clear();
        this.updateBulkBar();
        typeahead.value = '';
        await this.loadCourses({ quiet: true });
      });
    } catch (error) {
      notify.error(error.message);
      if (error.code === 'STALE') await this.enqueue(() => this.loadCourses({ quiet: true }));
    }
  }
};

// ── Event handlers for search/keyboard ──
let caSearchTimeout;
if ($('caPopSearch')) {
  $('caPopSearch').addEventListener('input', function() {
    clearTimeout(caSearchTimeout);
    caSearchTimeout = setTimeout(() => {
      ca.searchInstructors(this.value);
    }, 300);
  });
}

// Hide popover on outside click
document.addEventListener('click', function(event) {
  if (ca.popoverVisible && !$('caPop').contains(event.target)) {
    ca.hideAssignPopover();
  }
});

// The popover is position:fixed, so it detaches from its row on scroll —
// close it instead of letting it float disconnected. Capture phase catches
// scrolls inside any container, its own list among them: that one may be scrolled.
// On a phone it stands at the top, beside no row (global.css), and the keyboard
// that opens for it can move the page.
window.addEventListener('scroll', function(event) {
  if (!ca.popoverVisible || $('caPop').contains(event.target)) return;
  if (window.matchMedia?.('(max-width: 768px)').matches) return;
  ca.hideAssignPopover();
}, true);

// How much of the screen the keyboard leaves: on a phone the popover ends there. What is
// enlarged with two fingers shows less of the page, on as much of the screen.
window.visualViewport?.addEventListener('resize', function() {
  const { height, scale } = window.visualViewport;
  $('caPop').style.setProperty('--seen', height * scale + 'px');
});

// Keyboard navigation for popover: Arrow keys highlight, Enter selects the
// highlighted result (or the first if none), Escape closes. ArrowDown no
// longer assigns immediately — that was an accidental irreversible action.
if ($('caPopSearch')) {
  $('caPopSearch').addEventListener('keydown', function(event) {
    const opts = $$('#caPopResults .ca-pop-opt');
    if (event.key === 'Escape') {
      event.preventDefault();
      ca.hideAssignPopover();
    } else if (event.key === 'ArrowDown') {
      event.preventDefault();
      ca.moveActiveOpt(1);
    } else if (event.key === 'ArrowUp') {
      event.preventDefault();
      ca.moveActiveOpt(-1);
    } else if (event.key === 'Enter') {
      event.preventDefault();
      const target = opts[ca.activeOptIndex] || opts[0];
      if (target) target.click();
    }
  });
}

// ── Initialization ──
function imWire() {
  if (IM_ACCESS.can_edit === false) document.getElementById('imCreateInstructor').hidden = true;
  if (!imMayAssign()) document.getElementById('caSelectAll').closest('label').hidden = true;
  imCards('caTable', { title: [2, 3], plain: imMayAssign() ? [0, 6] : [0], hide: [1] });
  imCards('imInstructorTable', { title: [0], action: 7 });
  ca.markSection('');
  $$('.im-tabs [data-im-tab]').forEach(btn => btn.addEventListener('click', () => imSwitchTab(btn.dataset.imTab)));

  // Assignments
  $('caProgram').addEventListener('change', () => ca.loadCourses());
  $('caSearch').addEventListener('input', () => ca.filterCourses());
  $('caSelectAll').addEventListener('change', event => ca.toggleAllCourses(event.target));
  $('caBulkAssign').addEventListener('click', () => ca.executeBulkAssign());
  const seg = $('caSection');
  seg.addEventListener('click', event => {
    const btn = event.target.closest('[data-sec]');
    if (btn) ca.setSection(btn.dataset.sec);
  });
  seg.addEventListener('keydown', event => {
    // A radio group's arrows choose (mirrored in Arabic).
    if (!['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(event.key)) return;
    event.preventDefault();
    const items = [...seg.querySelectorAll('[data-sec]:not(:disabled)')];
    if (items.length < 2) return;
    const at = items.findIndex(btn => btn.getAttribute('aria-checked') === 'true');
    const rtl = getComputedStyle(seg).direction === 'rtl';
    const step = event.key === 'ArrowDown' ? 1 : event.key === 'ArrowUp' ? -1
      : ((event.key === 'ArrowRight') !== rtl ? 1 : -1);
    const next = items[(at + step + items.length) % items.length];
    ca.setSection(next.dataset.sec);
    next.focus();
  });
  // A picked result: the option carries the instructor's id as data.
  $('caPopResults').addEventListener('click', event => {
    const opt = event.target.closest('.ca-pop-opt');
    if (opt) ca.assignInstructor(Number(opt.dataset.id));
  });
  const table = $('caTable');
  table.addEventListener('click', event => {
    const clear = event.target.closest('[data-ca-clear]');
    if (clear) { ca.clearAssignment(clear.dataset.caClear, event); return; }
    const remove = event.target.closest('[data-ca-remove]');
    if (remove) { ca.removeTeacher(remove.dataset.caCode, Number(remove.dataset.caRemove)); return; }
    const assign = event.target.closest('[data-ca-assign]');
    if (assign && !assign.disabled) ca.showAssignPopover(assign.dataset.caAssign, event, assign);
  });
  table.addEventListener('change', event => {
    const limit = event.target.closest('[data-ca-limit]');
    if (limit) { ca.saveLimit(limit.dataset.caCode, Number(limit.dataset.caLimit), limit); return; }
    const box = event.target.closest('[data-ca-course]');
    if (box) ca.toggleCourse(box.dataset.caCourse, box);
  });

  // Roster
  $('imInstructorSearch').addEventListener('input', imFilterInstructors);
  $('imIncludeInactive').addEventListener('change', imFilterInstructors);
  $('imRefresh').addEventListener('click', imLoadInstructors);
  $('imCreateInstructor').addEventListener('click', imCreateInstructor);
  $('imInstructorTable').addEventListener('click', event => {
    const edit = event.target.closest('[data-im-edit]');
    if (edit) { imEditInstructor(Number(edit.dataset.imEdit)); return; }
    const times = event.target.closest('[data-im-rules]');
    if (times) { imOpenTimeRules(Number(times.dataset.imRules)); return; }
    const toggle = event.target.closest('[data-im-active]');
    if (toggle) imToggleInstructorActive(Number(toggle.dataset.imActive), toggle.dataset.imTo === '1');
  });

  // The dialog: Save submits (Enter in a field too); a way out closes it.
  $('imInstructorForm').addEventListener('submit', event => {
    event.preventDefault();
    imSaveInstructor();
  });
}

document.addEventListener('DOMContentLoaded', function() {
  imWire();
  imSwitchTab('assignments');
  // The page's count of active instructors, whichever tab is open.
  imLoadInstructors();
});
