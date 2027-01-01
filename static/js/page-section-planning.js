/* ── Section Planning — client-side logic ── */
const IS_AR = document.documentElement.lang === 'ar';
const T = {
  generate:    IS_AR ? 'توليد' : 'Generate',
  generating:  IS_AR ? 'جارٍ توليد الخطة…' : 'Generating…',
  done:        IS_AR ? 'تم حساب خطة الشعب بنجاح.' : 'Section plan generated successfully.',
  fillAll:     IS_AR ? 'أدخل السنة والفصل.' : 'Enter the term and the year.',
  noAnswer:    IS_AR ? 'لم يستجب الخادم. تحقق من الاتصال وحاول مرة أخرى.' : 'The server did not answer. Check the connection and try again.',
  exporting:   IS_AR ? 'جارٍ التصدير…' : 'Exporting…',
  exported:    IS_AR ? 'تم تصدير الملف.' : 'The file is ready.',
  full:        IS_AR ? 'ممتلئ' : 'Full',
  underfilled: IS_AR ? 'ناقص' : 'Underfilled',
  departmentsOf: program => IS_AR ? `أقسام ${program}` : `Departments of ${program}`,
  noRecs:      IS_AR ? 'لا يحتاج أي مقرر إلى شعبة.' : 'No course needs a section.',
  allProgs:    IS_AR ? 'كل البرامج' : 'All programs',
  plan:        IS_AR ? 'الخطة:' : 'Plan:',
  term:        (term, year) => IS_AR ? `الفصل ${term}، ${year}` : `Term ${term}, ${year}`,
  /* The side a plan is for: a room's and a student's section are M or F. */
  sections:    { M: IS_AR ? 'طلاب' : 'Male', F: IS_AR ? 'طالبات' : 'Female' },
  forSection:  { M: IS_AR ? 'للطلاب' : 'for men', F: IS_AR ? 'للطالبات' : 'for women' },
  chooseSection: IS_AR ? 'اختر الطلاب أو الطالبات.' : 'Choose Male or Female.',
  badSection:  IS_AR ? 'اختيار غير صالح: اختر الطلاب أو الطالبات.' : 'That choice is not valid: choose Male or Female.',
  /* A resolved elective fills a slot: "AI463 ← AI1". In a right-to-left line
   * the arrow is mirrored so it still points from the slot to the course. */
  fills:       IS_AR ? '→' : '←',
  fillsTitle:  slot => IS_AR ? `يملأ الخانة الاختيارية ${slot}` : `Fills elective slot ${slot}`,
  source: {
    rule:      () => IS_AR ? 'الحد العام' : 'general limit',
    programme: () => IS_AR ? 'محفوظ' : 'saved',
    slot:      slots => IS_AR ? `حد ${slots}` : `${slots} limit`,
    draft:     () => IS_AR ? 'مسودة' : 'draft',
  },
  dropReason: {
    no_eligible_course: IS_AR ? 'لا مقرر مؤهَّل له الطالب' : 'no course the student is eligible for',
    courses_exhausted:  IS_AR ? 'مقرراتها تملأ خانات الطالب الأخرى' : "its courses already fill the student's other slots",
  },
  dropped: n => IS_AR
    ? `طلبات لخانات اختيارية لم تصبح مقررات وليست في الخطة: ${n}`
    : `${n} elective-slot request${n === 1 ? '' : 's'} became no course and ${n === 1 ? 'is' : 'are'} not in the plan`,
  /* A slot with no elective to plan this term. */
  slotEmpty:   IS_AR ? 'لم يُختر مقرر' : 'No course chosen',
  slotInvalid: IS_AR ? 'لا يمكن استخدام المقررات المختارة' : 'The chosen courses cannot be used',
  /* A project, training or a 101 course: somebody opens its sections, no timetable has it. */
  offTimetable: IS_AR ? 'خارج الجدول' : 'Not on the timetable',
};

/* Counts in words: the noun agrees with its number, through the CLDR plural
 * rules (English one/other; Arabic zero/one/two/few/many/other), never
 * "1 courses". In Arabic text the number is a left-to-right island. */
const PLURAL = new Intl.PluralRules(IS_AR ? 'ar' : 'en');
const NOUNS = {
  course:  IS_AR ? { zero: 'مقرر', one: 'مقرر', two: 'مقرران', few: 'مقررات', many: 'مقرراً', other: 'مقرر' }
                 : { one: 'course', other: 'courses' },
  section: IS_AR ? { zero: 'شعبة', one: 'شعبة', two: 'شعبتان', few: 'شعب', many: 'شعبة', other: 'شعبة' }
                 : { one: 'section', other: 'sections' },
  student: IS_AR ? { zero: 'طالب', one: 'طالب', two: 'طالبان', few: 'طلاب', many: 'طالباً', other: 'طالب' }
                 : { one: 'student', other: 'students' },
};
function nounFor(n, noun) {
  const forms = NOUNS[noun];
  return forms[PLURAL.select(n)] || forms.other;
}
function countText(n, noun) {
  const value = Number(n) || 0;
  return `${value} ${nounFor(value, noun)}`;
}
function countHtml(n, noun) {
  const value = Number(n) || 0;
  return safeHtml`<bdi>${value}</bdi> ${nounFor(value, noun)}`;
}

/* Students with no recorded section are in neither plan: said, never pooled.
 * The verb (and in Arabic the pronoun) agrees with the number. */
function noSectionText(n) {
  const one = PLURAL.select(n) === 'one';
  if (!IS_AR) return `${countText(n, 'student')} ${one ? 'has' : 'have'} no recorded section and ${one ? 'is' : 'are'} not in this plan.`;
  const them = { one: 'فهو', two: 'فهما' }[PLURAL.select(n)] || 'فهم';
  return `${countText(n, 'student')} بلا شطر مسجَّل، ${them} خارج هذه الخطة.`;
}

/* Nor are students who left the university, said the same way. */
function leftStudentsText(n) {
  const one = PLURAL.select(n) === 'one';
  if (!IS_AR) return `${countText(n, 'student')} ${one ? 'has' : 'have'} left the university and ${one ? 'is' : 'are'} not in this plan.`;
  const [left, them] = { one: ['غادر', 'فهو'], two: ['غادرا', 'فهما'] }[PLURAL.select(n)] || ['غادروا', 'فهم'];
  return `${countText(n, 'student')} ${left} الجامعة، ${them} خارج هذه الخطة.`;
}

/* "← AI1": the elective slots a course fills, said alike in the list of limits
 * and in the results. */
function fillsHtml(slots) {
  const named = slots.join(', ');
  return named && safeHtml` <span class="sp-slot" title="${T.fillsTitle(named)}">${T.fills} <bdi>${named}</bdi></span>`;
}

const CSRF = document.querySelector('[name=csrfmiddlewaretoken]')?.value
  || 'djCsrfToken';

const $ = id => document.getElementById(id);
/* What the person's roles allow here; the server checks every save again. With no
   programme typed, the page works on their own programmes of the chosen section: one
   person can plan the men of one department and the women of another. */
const ACCESS = JSON.parse($('spAccess')?.textContent || '{}');
const ownProgrammes = () => ((ACCESS.programmes || {})[chosenSection()] || []).join(',');
const CAN_EDIT = ACCESS.can_edit !== false;
const EVERY_PROGRAMME = ACCESS.every_programme !== false;
const askedProgrammes = () => $('spProgram').value.trim().toUpperCase() || ownProgrammes();

/* Codes beside each other, each a left-to-right island. */
const codesHtml = codes => codes.map((code, i) => safeHtml`${i ? (IS_AR ? '، ' : ', ') : ''}<bdi>${code}</bdi>`);
/* Codes typed with a comma between them, as one list: each once, upper-case, in order. */
const codesOf = text => [...new Set(String(text || '').split(',').map(code => code.trim().toUpperCase()).filter(Boolean))].sort();

/* ── The tabs ──
 * The plan's courses, departments and programs, and the two lists of what is saved. ux-controls.js
 * gives them the arrow keys and aria-selected; here a tab opens its panel. Departments and Programs
 * are offered while a plan has them, and are not in the page otherwise: the arrow keys go to every
 * tab that is there. */
const COURSES_TAB = $('spTabCourses'), DEPARTMENTS_TAB = $('spTabDepartments'), PROGRAMS_TAB = $('spTabPrograms');
const LIMITS_TAB = $('spToggleAdv'), MEETINGS_TAB = $('spToggleMeet');
const tabsOffered = () => [...$('spTabs').querySelectorAll('[role="tab"]')];
const panelOf = tab => $(tab.getAttribute('aria-controls'));
const openTab = () => tabsOffered().find(tab => tab.classList.contains('active'));
function showTab(tab) {
  tabsOffered().forEach(each => {
    each.classList.toggle('active', each === tab);
    panelOf(each).hidden = each !== tab;
  });
  $('spPane').dataset.view = tab.dataset.view;
  if (tab === LIMITS_TAB) readLimits();
  if (tab === MEETINGS_TAB) readMeetings();
}
function offerTab(tab, count) {
  if (count) {
    tab.hidden = false;
    tab.querySelector('.ux-tab-count').textContent = count;
    $('spTabs').insertBefore(tab, LIMITS_TAB);
    return;
  }
  const open = tab === openTab();
  tab.remove();
  panelOf(tab).hidden = true;
  if (open) showTab(COURSES_TAB);
}
offerTab(DEPARTMENTS_TAB, 0);
offerTab(PROGRAMS_TAB, 0);
$('spTabs').addEventListener('click', event => {
  const tab = event.target.closest('[role="tab"]');
  if (tab) showTab(tab);
});

/* A course code in plain text (a status line) of an Arabic sentence: a
 * left-to-right island (FSI ... PDI), so a list of codes keeps its order. */
const ltrIsland = code => String.fromCharCode(0x2068) + code + String.fromCharCode(0x2069);

/* ── Per-course seat limits ──
 * A limit belongs to a programme and to one section, its men or its women.
 * Editing a row makes a DRAFT: it is used as a what-if on Generate, marked
 * "Modified", and never written until the user presses Save, reviews the exact
 * rows (course · programme · old → new) and confirms. Discard drops drafts
 * only; removing a saved limit is its own confirmed action. Nothing here
 * writes on input, change or blur.
 *
 * Drafts live in `_drafts`, by section and course, apart from the rows: what is
 * typed for the men stays theirs while the women's list is on screen, and a
 * course that a programme change hides gets its draft back when shown. The
 * rows on screen belong to `_advProgram` and `_advSide`, which change only once
 * the new rows are rendered; while a list is loading, or after it failed,
 * nothing can be saved, so a save always names the programmes and the section
 * whose rows are on screen. */
const LIMIT_MIN = 1, LIMIT_MAX = 500;
const LIMITS_URL = '/ops/section-planning/limits/';
let _advCourses = [];     // cached course list from server
let _advLoaded = false;   // rendered at least once?
let _advProgram = '';     // the programme(s) whose rows are on screen
let _advSide = '';        // the section whose limits they show, 'M' or 'F' ('' none yet)
let _advSeq = 0;          // the newest course-list request; older answers are dropped
let _advState = 'idle';   // 'idle' | 'none' (no section chosen) | 'loading' | 'ready' | 'failed'
let _advFailWords = '';   // why the list failed
let _limitBusy = false;   // a review or save in flight: one at a time
const _drafts = new Map(); // "M CS211" -> { side, code, raw, all, typed, value }
const draftKey = ({ side, code }) => `${side} ${code}`;
let _scopeCleared = [];    // rows whose "All programmes" a reload cleared: the limit shown changed

const TL = {
  modified:     IS_AR ? 'معدَّل' : 'Modified',
  invalid:      IS_AR ? `رقم صحيح من ${LIMIT_MIN} إلى ${LIMIT_MAX}` : `Whole number ${LIMIT_MIN}–${LIMIT_MAX}`,
  mixed:        IS_AR ? 'مختلف' : 'mixed',
  lowest:       IS_AR ? 'أدنى حد معلن' : 'lowest declared',
  allProgs:     T.allProgs,
  allAria:      code => IS_AR ? `تطبيق حد ${code} على كل البرامج التي تدرّسه` : `Apply the ${code} limit to every program that teaches it`,
  limitAria:    (code, side) => IS_AR ? `الحد الأقصى لشعبة ${code} ${T.forSection[side]}` : `Seat limit of ${code} ${T.forSection[side]}`,
  remove:       IS_AR ? 'إزالة' : 'Remove',
  removeAria:   (code, side) => IS_AR ? `إزالة الحد المحفوظ لـ ${code} ${T.forSection[side]}` : `Remove the saved limit of ${code} ${T.forSection[side]}`,
  drafts:       n => IS_AR ? `${n} تعديل غير محفوظ` : `${n} unsaved change${n === 1 ? '' : 's'}`,
  whatIfs:      n => IS_AR ? `${n} تعديل للتوليد فقط — اختر برنامجاً لحفظه` : `${n} what-if change${n === 1 ? '' : 's'} for Generate — choose a program to save`,
  toFix:        n => IS_AR ? `قيم تحتاج إلى تصحيح قبل الحفظ: ${n}` : `${n} value${n === 1 ? '' : 's'} to fix before saving`,
  hidden:       n => IS_AR ? `${n} تعديل غير محفوظ لمقررات غير معروضة` : `${n} unsaved change${n === 1 ? '' : 's'} for courses not on screen`,
  otherSide:    (n, side) => IS_AR ? `${n} تعديل غير محفوظ ${T.forSection[side]}` : `${n} unsaved change${n === 1 ? '' : 's'} ${T.forSection[side]}`,
  scopeCleared: codes => IS_AR
    ? `${codes.map(ltrIsland).join('، ')}: ${codes.length === 1 ? 'تغيّر الحد المعروض' : 'تغيّرت الحدود المعروضة'} فأُلغي تحديد «كل البرامج»؛ حدّده مرة أخرى لتطبيق الحد المعروض الآن`
    : `${codes.join(', ')}: the limit${codes.length === 1 ? '' : 's'} shown changed, so All programs was cleared; tick it again to apply the limit shown now`,
  noDrafts:     IS_AR ? 'لا توجد تعديلات غير محفوظة' : 'No unsaved changes',
  needProgram:  IS_AR ? 'اختر برنامجاً أولاً: الحدود تُحفظ لكل برنامج.' : 'Choose a program first: limits are saved per program.',
  fixInvalid:   IS_AR ? 'صحّح القيم غير الصالحة قبل الحفظ.' : 'Fix the invalid values before saving.',
  listLoading:  IS_AR ? 'جارٍ تحميل قائمة المقررات…' : 'The course list is loading…',
  listFailed:   IS_AR ? 'لم تُحمَّل قائمة المقررات، فلا يمكن الحفظ. غيّر البرنامج أو حاول مرة أخرى.' : "The course list didn't load, so nothing can be saved. Change the program or try again.",
  nothing:      IS_AR ? 'لا شيء يتغيّر: الحدود المحفوظة مطابقة.' : 'Nothing to change: the saved limits already match.',
  saveTitle:    (n, side) => IS_AR ? `حفظ ${n} من حدود الشعب ${T.forSection[side]}؟` : `Save ${n} seat limit${n === 1 ? '' : 's'} ${T.forSection[side]}?`,
  removeTitle:  (code, side) => `${TL.removeAria(code, side)}${IS_AR ? '؟' : '?'}`,
  saveIntro:    IS_AR ? 'ستُحفظ هذه الحدود للبرامج المذكورة فقط، ويُسجَّل كل تغيير في سجل التدقيق.' : 'Only the rows below change, for the programs named. Each change is recorded in the audit log.',
  removeIntro:  IS_AR ? 'بعد الإزالة يُطبَّق الحد الافتراضي على هذا المقرر.' : 'After removal the default applies to this course.',
  unchanged:    n => IS_AR ? `${n} صف مطابق أصلاً ولن يتغيّر.` : `${n} row${n === 1 ? ' already matches' : 's already match'} and will not change.`,
  thCourse:     IS_AR ? 'المقرر' : 'Course',
  thProgram:    IS_AR ? 'البرنامج' : 'Program',
  thOld:        IS_AR ? 'المحفوظ الآن' : 'Saved now',
  thNew:        IS_AR ? 'الجديد' : 'New',
  scopeAll:     T.allProgs,
  none:         IS_AR ? '— (الافتراضي)' : '— (default)',
  removed:      IS_AR ? 'يُزال (الافتراضي)' : 'removed (default)',
  confirmSave:  n => IS_AR ? `حفظ ${n} تغيير` : `Save ${n} change${n === 1 ? '' : 's'}`,
  confirmRemove: IS_AR ? 'إزالة الحد' : 'Remove limit',
  keepEditing:  IS_AR ? 'متابعة التعديل' : 'Keep editing',
  checking:     IS_AR ? 'جارٍ التحقق…' : 'Checking…',
  saving:       IS_AR ? 'جارٍ الحفظ…' : 'Saving…',
  saveBtn:      IS_AR ? 'حفظ الحدود…' : 'Save limits…',
  saved:        (n, side) => IS_AR ? `حُفظ ${n} حد ${T.forSection[side]} وسُجّل في سجل التدقيق.` : `Saved ${n} seat limit${n === 1 ? '' : 's'} ${T.forSection[side]}; each change is in the audit log.`,
  leave:        IS_AR ? 'لديك حدود غير محفوظة.' : 'You have unsaved seat limits.',
};

/* Server refusals carry a stable code; the words are the page's. Only what a
 * person's roles cover the server says itself, in the page's language: it names
 * the programmes and the section they hold. */
const TOO_MANY = () => IS_AR ? 'طلبات كثيرة. انتظر قليلاً ثم حاول.' : 'Too many requests. Wait a moment and try again.';
const outsideArea = data => (data && data.code === 'OUTSIDE_AREA' && data.error) || '';
const LIMIT_ERRORS = {
  invalid_json:             () => IS_AR ? 'تعذّر قراءة الطلب.' : 'The request could not be read.',
  programs_required:        () => TL.needProgram,
  unknown_program:          d => IS_AR ? `برنامج غير معروف: ${d.program || ''}` : `Unknown program: ${d.program || ''}`,
  changes_required:         () => TL.nothing,
  too_many_changes:         d => IS_AR ? `احفظ ${d.max || ''} مقرراً كحد أقصى في المرة الواحدة.` : `Save at most ${d.max || ''} courses at a time.`,
  invalid_course:           () => IS_AR ? 'تغيير بلا رمز مقرر.' : 'A change is missing its course code.',
  duplicate_course:         d => IS_AR ? `${d.course_code || ''} مكرر في الحفظ نفسه.` : `${d.course_code || ''} appears twice in one save.`,
  invalid_limit:            d => IS_AR ? `حد ${d.course_code || ''} يجب أن يكون رقماً صحيحاً من ${LIMIT_MIN} إلى ${LIMIT_MAX}.` : `The limit for ${d.course_code || ''} must be a whole number from ${LIMIT_MIN} to ${LIMIT_MAX}.`,
  invalid_scope:            d => IS_AR ? `نطاق ${d.course_code || ''} غير صالح.` : `The scope for ${d.course_code || ''} is not valid.`,
  side_required:            () => T.chooseSection,
  course_not_in_programmes: d => IS_AR ? `${d.course_code || ''} لا يُدرَّس في البرامج المعروضة.` : `${d.course_code || ''} is not taught by the programs on screen.`,
  preview_stale:            () => IS_AR ? 'تغيّرت الحدود المحفوظة منذ المراجعة. اضغط حفظ مرة أخرى لمراجعة القائمة الجديدة.' : 'The saved limits changed since you reviewed them. Press Save again to review the new list.',
  limit_changed:            () => IS_AR ? 'تغيّر حد أثناء الحفظ فلم يُحفظ شيء. اضغط حفظ مرة أخرى.' : 'A limit changed while saving, so nothing was saved. Press Save again.',
  audit_unavailable:        () => IS_AR ? 'تعذّر تسجيل التغيير في سجل التدقيق، لذلك لم يُحفظ شيء. حاول مرة أخرى.' : "Couldn't record the change in the audit log, so nothing was saved. Try again.",
};
/* The saved limits moved under the page: reload them before the next review. */
const STALE_LIMIT_CODES = new Set(['preview_stale', 'limit_changed']);
function limitError(data, status) {
  if (outsideArea(data)) return outsideArea(data);
  const make = data && LIMIT_ERRORS[data.code];
  if (make) return make(data);
  if (status === 429) return TOO_MANY();
  if (status === 401 || status === 403) return IS_AR ? 'لا تملك صلاحية حفظ الحدود.' : 'You are not allowed to save limits.';
  return T.reqFailed;
}

/* Generate and Export refusals, in the page's words too. */
const REQUEST_ERRORS = {
  generate_failed:  () => IS_AR ? 'تعذّر حساب الخطة.' : 'The plan could not be computed.',
  export_failed:    () => IS_AR ? 'تعذّر إنشاء الملف.' : 'The file could not be made.',
  invalid_json:     () => LIMIT_ERRORS.invalid_json(),
  invalid_term:     () => IS_AR ? 'السنة أو الفصل غير صالح.' : 'The term or the year is not valid.',
  invalid_capacity: () => IS_AR ? 'حدود الشعب يجب أن تكون أرقاماً صحيحة.' : 'Section limits must be whole numbers.',
  section_required: () => T.chooseSection,
  section_invalid:  () => T.badSection,
};
/* Refusals about the section are said at the Section control, not the status line. */
const SECTION_ERRORS = new Set(['section_required', 'section_invalid']);
function requestError(data, status) {
  if (outsideArea(data)) return outsideArea(data);
  const make = data && REQUEST_ERRORS[data.code];
  if (make) return make(data);
  if (status === 429) return TOO_MANY();
  if (status === 401 || status === 403) return IS_AR ? 'لا تملك صلاحية هذا الإجراء.' : 'You are not allowed to do this.';
  return T.reqFailed;
}

/* Once their tab is open, or a limit is about to be changed in the plan itself. */
function readLimits() {
  if (_advState === 'loading') return;
  if (!_advLoaded || _advState === 'failed' || askedProgrammes() !== _advProgram) loadAdvancedCourses();
}

function advPrograms() {
  return _advProgram ? _advProgram.split(',').map(p => p.trim()).filter(Boolean) : [];
}

/* Latin digits whatever the keyboard: Arabic-Indic and Persian 30 are 30. */
function latinDigits(text) {
  return String(text).replace(/[٠-٩]/g, d => String(d.charCodeAt(0) - 0x0660))
                     .replace(/[۰-۹]/g, d => String(d.charCodeAt(0) - 0x06F0));
}

/* The limit a row starts from. With programmes on screen: their saved limit
 * when every programme that teaches the course agrees, "mixed" otherwise.
 * With none: the lowest limit any programme declares, which is what Generate
 * applies to every student (nothing can be saved or removed from there); "mixed"
 * where each department has its own. */
function savedLimitOf(course) {
  if (course.limit_scope === 'by_department') return { value: null, mixed: true, any: false, lowest: false };
  if (course.limit_scope === 'lowest_declared') {
    const value = Number.isInteger(course.programme_max) ? course.programme_max : null;
    return { value, mixed: false, any: false, lowest: value != null };
  }
  const limits = course.programme_limits || {};
  const values = Object.values(limits).filter(v => Number.isInteger(v));
  const taught = course.programmes || [];
  if (!values.length) return { value: null, mixed: false, any: false, lowest: false };
  const uniq = [...new Set(values)];
  if (uniq.length === 1 && values.length === taught.length) return { value: uniq[0], mixed: false, any: true, lowest: false };
  return { value: null, mixed: true, any: true, lowest: false };
}

/* What each programme on screen saved, or each department counts with, where
 * that is not one number: "AI 30 · AI2 —". */
function limitsApart(course) {
  if (course.limit_scope === 'by_department') return Object.entries(course.department_limits || {});
  const limits = course.programme_limits || {};
  return (course.programmes || []).map(prog => [prog, limits[prog] ?? '—']);
}

async function loadAdvancedCourses() {
  const seq = ++_advSeq;
  const side = chosenSection();
  if (!side) {
    /* Men and women have limits of their own: with no section there are none to show. */
    _advState = 'none';
    $('spAdvBody').innerHTML = advEmptyRow(T.chooseSection);
    updateAdvState();
    return;
  }
  const local4  = parseInt($('spCapLocal4').value, 10) || 25;
  const localO  = parseInt($('spCapLocalOther').value, 10) || 40;
  const ext     = parseInt($('spCapExternal').value, 10) || 50;
  const prog    = askedProgrammes();
  let url = `/ops/section-planning/courses/?section=${side}&max_local_4cr=${local4}&max_local_other=${localO}&max_external=${ext}`;
  if (prog) url += `&program=${encodeURIComponent(prog)}`;
  /* The term decides which courses the elective slots stand for. */
  const year = parseInt($('spYear').value, 10), term = parseInt($('spSemester').value, 10);
  if (year && term) url += `&year=${year}&semester=${term}`;
  _advState = 'loading';
  updateAdvState();
  const failed = data => {
    _advState = 'failed';
    _advFailWords = outsideArea(data) || TL.listFailed;
    sayListFailed($('spAdvBody'), ADV_LABELS.length, _advFailWords);
    updateAdvState();
  };
  try {
    const res = await fetch(url, { headers: { 'X-CSRFToken': CSRF } });
    const data = await res.json().catch(() => ({}));
    if (seq !== _advSeq) return;   // a newer request owns the panel
    if (!res.ok || !data.ok) { failed(data); return; }
    _advCourses = data.courses || [];
    _advProgram = prog;
    _advSide = side;
    _advLoaded = true;
    _advState = 'ready';
    renderAdvancedTable(_advCourses);
    $('spAdvCount').textContent = countText(_advCourses.length, 'course');
  } catch (err) {
    if (seq === _advSeq) failed(null);
  }
}

const saidRow = (words, columns) => safeHtml`<tr role="row"><td role="cell" colspan="${columns}" class="sp-said">${words}</td></tr>`;
const ADV_LABELS = [...$('spAdvPanel').querySelectorAll('thead th')].map(th => th.firstChild.textContent.trim());
const advEmptyRow = words => saidRow(words, ADV_LABELS.length);

/* Under a slot that has no elective to plan this term: why. Said once when every
 * programme on screen has it so, per programme otherwise. */
function slotStateHtml(course) {
  const entries = course.slot_electives || [];
  const words = entry => (entry.status === 'not_published' ? T.slotEmpty : T.slotInvalid);
  const empty = entries.filter(entry => entry.status !== 'ready');
  const alike = empty.length === entries.length && new Set(empty.map(words)).size === 1;
  const lines = alike ? [['', words(empty[0])]] : empty.map(entry => [entry.program, words(entry)]);
  return lines.map(([prog, text]) => safeHtml`<div class="sp-cell-sub">${prog && safeHtml`<bdi>${prog}</bdi>: `}${text}</div>`);
}

/* One course. An elective that is mapped to a slot this term is a course like any
 * other, right after its slot and with a limit of its own ("AI463 ← AI1"); without
 * one its slot's limit is its default. */
function advRowHtml(c) {
  const saved = savedLimitOf(c);
  const slots = [...new Set((c.fills || []).map(its => its.slot))];
  const under = saved.mixed
    ? safeHtml`<bdi>${limitsApart(c).map(([name, limit]) => `${name}\u00a0${limit}`).join(' · ')}</bdi>`
    : saved.lowest && TL.lowest;
  const name = courseDisplayName(c.course_name);
  const [, , hours, standard, limit] = ADV_LABELS;
  return safeHtml`<tr role="row" class="${slots.length ? 'sp-adv-sub' : ''}" data-code="${c.course_code}" data-side="${_advSide}" data-slots="${slots.join(' ')}" data-name="${foldSearch(name)}" data-saved="${saved.value}" data-mixed="${saved.mixed ? '1' : ''}">
    <td role="cell" class="mc-primary sp-c-code"><bdi class="cr-id">${c.course_code}</bdi>${fillsHtml(slots)}</td>
    <td role="cell" class="mc-primary sp-c-name">${name}${slotStateHtml(c)}</td>
    <td role="cell" class="num mc-hide sp-c-hours" data-label="${hours}">${c.credit_hours}</td>
    <td role="cell" class="num sp-c-default adv-default" data-label="${standard}">${c.default_max}</td>
    <td role="cell" class="sp-c-max" data-label="${limit}"><div class="sp-set"><input type="text" inputmode="numeric" autocomplete="off"
        class="form-control form-control-sm adv-input"
        value="${saved.value}"
        placeholder="${saved.mixed ? TL.mixed : c.default_max}"
        aria-label="${TL.limitAria(c.course_code, _advSide)}">${under && safeHtml`<span class="sp-adv-src">${under}</span>`}<span class="sp-adv-state" aria-live="polite"></span></div></td>
    <td role="cell" class="sp-c-all"${EVERY_PROGRAMME ? '' : ' hidden'}><label class="sp-adv-all"><input type="checkbox" class="adv-all"
        aria-label="${TL.allAria(c.course_code)}"><span aria-hidden="true">${TL.allProgs}</span></label></td>
    <td role="cell" class="sp-c-act">${saved.any && CAN_EDIT && safeHtml`<button type="button" class="btn btn-ghost btn-sm adv-remove" aria-label="${TL.removeAria(c.course_code, _advSide)}">${TL.remove}</button>`}</td>
  </tr>`;
}

function renderAdvancedTable(courses) {
  const tbody = $('spAdvBody');
  _scopeCleared = [];
  $('spAdvSide').textContent = T.forSection[_advSide];
  if (!courses.length) {
    tbody.innerHTML = advEmptyRow(IS_AR ? 'لا توجد مقررات لهذا البرنامج.' : 'This program has no courses.');
    updateAdvState();
    return;
  }
  tbody.innerHTML = safeHtml`${courses.map(advRowHtml)}`;
  /* Drafts only: inputs mark the row, nothing is sent until Save. A reload
   * (after a refused save, or another programme) gives a draft back its
   * value only if the user typed it. A row changed only in scope ("All
   * programmes" ticked on the limit it showed) is kept only while the row
   * still shows that limit: a limit someone else saved in the meantime is
   * never turned back, and a ticked box always means a pending change. When
   * the limit shown changed (or is gone, or mixed), the box is cleared and the
   * panel says so, for the user to tick it again on the value now shown. */
  tbody.querySelectorAll('tr[data-code]').forEach(tr => {
    const inp = tr.querySelector('.adv-input');
    const all = tr.querySelector('.adv-all');
    const prior = _drafts.get(draftKey(tr.dataset));
    if (prior?.typed) {
      inp.value = prior.raw;
      all.checked = prior.all;
    } else if (prior?.all) {
      if (draftOf(tr).value === prior.value) all.checked = true;
      else _scopeCleared.push(tr.dataset.code);
    }
    inp.addEventListener('input', () => editedRow(tr));
    inp.addEventListener('blur', () => leftRow(tr));
    all.addEventListener('change', () => editedRow(tr));
    tr.querySelector('.adv-remove')?.addEventListener('click', () => removeSavedLimit(tr));
    refreshAdvRow(tr);
    rememberDraft(tr);
  });
  showFoundLimits();   // the search may have been typed before the list came
  updateAdvState();
}

/* The user acts on a row again: the note about it has been read. */
function editedRow(tr) {
  _scopeCleared = _scopeCleared.filter(code => code !== tr.dataset.code);
  refreshAdvRow(tr); rememberDraft(tr); updateAdvState();
}
/* An emptied saved limit is not a removal: that has its own button. */
function leftRow(tr) {
  const inp = tr.querySelector('.adv-input');
  if (!inp.value.trim() && tr.dataset.saved !== '') inp.value = tr.dataset.saved;
  refreshAdvRow(tr); rememberDraft(tr); updateAdvState();
}

/* A limit as it is typed: its number, or null when it is none. */
function limitNumber(raw) {
  const value = /^\d+$/.test(raw) ? Number(raw) : NaN;
  return value >= LIMIT_MIN && value <= LIMIT_MAX ? value : null;
}

/* What one row asks for, read from its fields. */
function draftOf(tr) {
  const inp = tr.querySelector('.adv-input');
  const all = Boolean(tr.querySelector('.adv-all')?.checked);
  const raw = latinDigits(inp.value.trim());
  const saved = tr.dataset.saved === '' ? null : Number(tr.dataset.saved);
  const mixed = tr.dataset.mixed === '1';
  const { code, side } = tr.dataset;
  const base = { code, side, raw: inp.value, all, value: null, invalid: false, changed: false, draft: false };
  if (!raw) return base;
  const value = limitNumber(raw);
  if (value === null) return { ...base, invalid: true };
  const changed = mixed || value !== saved;
  return { ...base, value, changed, draft: changed || all };
}

/* Keep a row's draft (or forget it once it matches the saved limit again).
 * `typed`: the value is the user's own (a change, or one still to fix), not
 * the saved limit the row was pre-filled with. `value`: the limit the row
 * showed, which an untyped ("All programmes" only) draft applies. */
function rememberDraft(tr) {
  const { side, code, raw, all, value, changed, invalid, draft } = draftOf(tr);
  if (draft || invalid) _drafts.set(draftKey({ side, code }), { side, code, raw, all, typed: changed || invalid, value });
  else _drafts.delete(draftKey({ side, code }));
}

function advRows() { return [...$('spAdvBody').querySelectorAll('tr[data-code]')]; }
function advRow(code) { return advRows().find(tr => tr.dataset.code === code) || null; }
function currentDrafts() { return advRows().map(draftOf).filter(d => d.draft && !d.invalid); }
function invalidDrafts() { return advRows().map(draftOf).filter(d => d.invalid); }
/* The drafts with no row on screen: of courses the programmes on screen do not
 * have, and of the other section. */
function hiddenDrafts() {
  const shown = new Set(advRows().map(tr => draftKey(tr.dataset)));
  return [..._drafts.values()].filter(d => !shown.has(draftKey(d)));
}

function refreshAdvRow(tr) {
  const d = draftOf(tr);
  const state = tr.querySelector('.sp-adv-state');
  tr.classList.toggle('sp-adv-draft', d.draft && !d.invalid);
  tr.classList.toggle('sp-adv-invalid', d.invalid);
  tr.querySelector('.adv-input').setAttribute('aria-invalid', d.invalid ? 'true' : 'false');
  state.textContent = d.invalid ? TL.invalid : (d.draft ? TL.modified : '');
}

/* Why Save cannot run now ('' when it can, given drafts). */
function saveBlockReason(invalid) {
  if (_advState === 'none') return T.chooseSection;
  if (_advState === 'loading') return TL.listLoading;
  if (_advState === 'failed') return _advFailWords;
  if (!advPrograms().length) return TL.needProgram;
  if (invalid.length) return TL.fixInvalid;
  return '';
}

/* The panel's status line says what is pending and, when Save is off, why:
 * Save stays focusable (aria-disabled), and describes itself with this line. */
function updateAdvState() {
  /* Typed in the plan before the list was ever read: of its rows too, once they come. */
  const unread = _advLoaded ? [] : [..._drafts.values()];
  const drafts = [...currentDrafts(), ...unread.filter(d => d.value !== null)];
  const invalid = [...invalidDrafts(), ...unread.filter(d => d.value === null)];
  const hidden = _advLoaded ? hiddenDrafts() : [];
  const here = hidden.filter(d => d.side === _advSide).length;
  const elsewhere = hidden.length - here;
  const scoped = advPrograms().length > 0;
  $('spAdvBadge').textContent = drafts.length + hidden.length || '';
  const reason = saveBlockReason(invalid);
  const parts = [];
  if (drafts.length) parts.push(scoped || _advState !== 'ready' ? TL.drafts(drafts.length) : TL.whatIfs(drafts.length));
  if (invalid.length) parts.push(TL.toFix(invalid.length));
  if (here) parts.push(TL.hidden(here));
  if (elsewhere) parts.push(TL.otherSide(elsewhere, _advSide === 'M' ? 'F' : 'M'));
  if (_scopeCleared.length) parts.push(TL.scopeCleared(_scopeCleared));
  if (drafts.length && (_advState === 'loading' || _advState === 'failed')) parts.push(reason);
  $('spAdvDrafts').textContent = parts.length ? parts.join(' · ') : TL.noDrafts;
  const btn = $('spAdvSaveDb');
  btn.setAttribute('aria-disabled', _limitBusy || reason || !drafts.length ? 'true' : 'false');
  btn.title = reason;
  $('spAdvReset').disabled = _limitBusy || (!drafts.length && !invalid.length && !hidden.length);
  $('spAdvFoot').toggleAttribute('data-idle', !parts.length && !_limitBusy);
  showPlanLimits();
}

/* What-if for Generate: only values the user CHANGED, never pre-filled saved ones,
 * and only those of the section the plan is for. They are read from the drafts:
 * while that section's list is loading, the rows on screen are the other one's. */
function collectOverrides(side) {
  const overrides = {};
  _drafts.forEach(d => { if (d.side === side && d.typed && d.value != null) overrides[d.code] = d.value; });
  return overrides;
}

/* By code or by name; a slot is found with the electives that fill it. */
function showFoundLimits() {
  const wanted = foldSearch($('spAdvSearch').value);
  advRows().forEach(tr => {
    const { code, slots, name } = tr.dataset;
    tr.hidden = Boolean(wanted) && !`${foldSearch(code)} ${foldSearch(slots)} ${name}`.includes(wanted);
  });
}
$('spAdvSearch').addEventListener('input', showFoundLimits);

/* Discard drafts, on screen or not: back to the saved values. Never a request. */
function discardDrafts() {
  _drafts.clear();
  _scopeCleared = [];
  advRows().forEach(tr => {
    tr.querySelector('.adv-input').value = tr.dataset.saved;
    tr.querySelector('.adv-all').checked = false;
    refreshAdvRow(tr);
  });
  updateAdvState();
}
$('spAdvReset').onclick = () => {
  discardDrafts();
  /* The button is now off: keep the keyboard in the panel. */
  findField().focus();
};
/* The field that finds a course in what is open. */
const findField = () => (openTab() === LIMITS_TAB ? $('spAdvSearch') : $('spDeptFilter'));

/* A JSON POST to one of the panels' save endpoints: the answer and its body. */
async function postJson(url, body) {
  const res = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': CSRF },
    body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  return { res, data };
}

function postLimits(body) {
  return postJson(LIMITS_URL, body);
}

/* Beside a programme in a review: that "All programmes" brought it there. */
const widened = c => (c.scope === 'all_programmes' ? safeHtml` <div class="sp-cell-sub">${TL.scopeAll}</div>` : '');

/* A course in a review or a list: its code, and its name under it. */
const courseHtml = c => safeHtml`<bdi class="cr-id">${c.course_code}</bdi>${c.course_name && safeHtml`<div class="sp-cell-sub"><bdi>${courseDisplayName(c.course_name)}</bdi></div>`}`;
function limitTableHtml(changes) {
  return safeHtml`<table class="sp-limit-review">
      <thead><tr><th>${TL.thCourse}</th><th>${TL.thProgram}</th><th>${TL.thOld}</th><th>${TL.thNew}</th></tr></thead>
      <tbody>${changes.map(c => safeHtml`<tr>
        <td>${courseHtml(c)}</td>
        <td><bdi>${c.program}</bdi>${widened(c)}</td>
        <td class="text-center">${c.old ?? TL.none}</td>
        <td class="text-center"><strong>${c.new ?? TL.removed}</strong></td>
      </tr>`)}</tbody></table>`;
}

/* Preview, confirm, commit, for the section on screen. Says what happened:
 *   saved  – the server's answer to the commit
 *   noop   – the preview changed nothing (the saved limits already match)
 *   reload – the saved limits on screen may be out of date: reload them */
async function reviewAndSave(changes, { title, intro, confirmText, onCommit }) {
  const programs = advPrograms();
  if (!programs.length) { showStatus(TL.needProgram, 'warn'); return {}; }
  const preview = await postLimits({ programs, changes, dry_run: true });
  if (!preview.res.ok || !preview.data.ok) {
    showStatus(limitError(preview.data, preview.res.status), 'err');
    return { reload: STALE_LIMIT_CODES.has(preview.data.code) };
  }
  const planned = preview.data.changes || [];
  if (!planned.length) { showStatus(TL.nothing, 'warn'); return { noop: true, reload: true }; }
  const { unchanged } = preview.data;
  const ok = await dlg.confirm({
    title: title(planned.length),
    body: String(safeHtml`<p>${intro}</p>${limitTableHtml(planned)}${unchanged ? safeHtml`<p class="fs-sm text-t3">${TL.unchanged(unchanged)}</p>` : ''}`),
    kind: 'warning',
    confirmText: confirmText(planned.length),
    cancelText: TL.keepEditing,
    /* A review: the keyboard starts on "Keep editing", never on the write. */
    initialFocus: 'cancel',
    waitForClose: true,
  });
  if (!ok) return {};
  if (onCommit) onCommit();
  const commit = await postLimits({ programs, changes, dry_run: false, preview_token: preview.data.preview_token });
  if (!commit.res.ok || !commit.data.ok) {
    showStatus(limitError(commit.data, commit.res.status), 'err');
    return { reload: STALE_LIMIT_CODES.has(commit.data.code) };
  }
  return { saved: commit.data, reload: true };
}

/* After the panel is reloaded its rows are new: put the keyboard back. */
function focusAfterLimits(code = null) {
  const field = code && advRow(code)?.querySelector('.adv-input');
  if (field) { field.focus(); return; }
  const btn = $('spAdvSaveDb');
  (btn.getAttribute('aria-disabled') === 'true' ? findField() : btn).focus();
}

/* Save drafts (the confirmed, audited write). */
$('spAdvSaveDb').onclick = async () => {
  if (_limitBusy) return;
  const invalid = invalidDrafts();
  const reason = saveBlockReason(invalid);
  if (reason) { showStatus(reason, invalid.length ? 'err' : 'warn'); return; }
  const drafts = currentDrafts();
  if (!drafts.length) { showStatus(TL.nothing, 'warn'); return; }
  const btn = $('spAdvSaveDb');
  /* Not `disabled`: the focused button would drop the keyboard to the page. */
  _limitBusy = true;
  btn.setAttribute('aria-busy', 'true');
  btn.textContent = TL.checking;
  updateAdvState();
  let outcome = {};
  try {
    const side = _advSide;
    const changes = drafts.map(d => ({ course_code: d.code, side: d.side, max_capacity: d.value, all_programmes: d.all }));
    outcome = await reviewAndSave(changes, {
      title: n => TL.saveTitle(n, side), intro: TL.saveIntro, confirmText: TL.confirmSave,
      onCommit: () => { btn.textContent = TL.saving; },
    });
    if (outcome.saved) showStatus(TL.saved(outcome.saved.changed_count, side), 'ok');
    /* Saved, or nothing to save: those drafts are done with. */
    if (outcome.saved || outcome.noop) drafts.forEach(d => _drafts.delete(draftKey(d)));
    if (outcome.reload) await loadAdvancedCourses();
  } catch (err) {
    showNoAnswer(err);
  } finally {
    _limitBusy = false;
    btn.removeAttribute('aria-busy');
    btn.textContent = TL.saveBtn;
    updateAdvState();
    if (outcome.reload) focusAfterLimits();
  }
};

/* Remove one saved limit: explicit, confirmed, audited. Other drafts are kept. */
async function removeSavedLimit(tr) {
  if (_limitBusy) return;
  const reason = saveBlockReason([]);
  if (reason) { showStatus(reason, 'warn'); return; }
  const { code, side } = tr.dataset;
  const all = Boolean(tr.querySelector('.adv-all')?.checked);
  _limitBusy = true;
  updateAdvState();
  let outcome = {};
  try {
    outcome = await reviewAndSave(
      [{ course_code: code, side, max_capacity: null, all_programmes: all }],
      { title: () => TL.removeTitle(code, side), intro: TL.removeIntro, confirmText: () => TL.confirmRemove },
    );
    if (outcome.saved) {
      showStatus(TL.saved(outcome.saved.changed_count, side), 'ok');
      _drafts.delete(draftKey({ side, code }));
    }
    if (outcome.reload) await loadAdvancedCourses();
  } catch (err) {
    showNoAnswer(err);
  } finally {
    _limitBusy = false;
    updateAdvState();
    if (outcome.reload) focusAfterLimits(code);
  }
}

window.addEventListener('beforeunload', e => {
  /* What-ifs with no programme on screen cannot be saved: nothing to lose. */
  const unsaved = (advPrograms().length ? currentDrafts().length : 0) + hiddenDrafts().length;
  if (!unsaved) return;
  e.preventDefault();
  e.returnValue = TL.leave;
});

/* Reload when the general limits change, or the term, which has electives of its
 * own (drafts are kept) */
['spCapLocal4', 'spCapLocalOther', 'spCapExternal', 'spYear', 'spSemester'].forEach(id => {
  $(id).addEventListener('change', () => {
    if (_advState !== 'idle') loadAdvancedCourses();
  });
});

/* Reload when program input changes (courses are program-specific; drafts are kept) */
$('spProgram').addEventListener('change', () => {
  if (_advState !== 'idle') loadAdvancedCourses();
});

/* ── A programme's weekly meetings (its 3-credit courses) ──
 * How each 3-credit course of a programme meets each week: not set (the
 * programme leaves it to the others), Standard (2 × 75 min) or 2 × 100 min.
 * It is saved on the programme's study plan, and a timetable GENERATED from
 * then on copies what its programmes agree on; saved scenarios keep their own.
 * As with the seat limits, a choice is a DRAFT until Save, a review (course ·
 * programme · now → new) and a confirm; nothing is sent on change.
 *
 * It is no what-if: this page sizes sections and never reads weekly meetings,
 * so these drafts never reach getPayload(). A row is a course IDENTITY
 * (CODE::NAME, `data-key`), never a bare code: MATH243 is two courses. Drafts
 * belong to the programmes on screen (`_meetProgram`, which changes only once
 * the new programmes' rows are rendered): when the programmes change they are
 * dropped, and the panel says so, so a choice is never saved for programmes it
 * was not made for. The panel asks the server only once it is opened, and
 * never with no programme on screen. The words of the three choices, and the
 * minutes in them, are the server's. */
const MEET_URL = '/ops/section-planning/meeting-patterns/';
const MEET_SAVE_URL = '/ops/section-planning/meeting-patterns/save/';
/* A mixed row's own option: its programmes keep their different values. Never sent. */
const MEET_KEEP = 'keep';
let _meetChoices = [];        // the three votes in the server's words
let _meetProgram = '';        // the programmes whose rows are on screen ('' none)
let _meetSeq = 0;             // the newest list request; older answers are dropped
let _meetState = 'idle';      // 'idle' | 'loading' | 'ready' | 'failed' | 'none'
let _meetBusy = false;        // a review or save in flight: one at a time
const _meetDrafts = new Map(); // course key -> { value, all, typed, saved }
let _meetDropNote = '';       // drafts a programme change dropped, said until the next edit
let _meetReloadNotes = [];    // what the last reload did to drafts, said until the next edit
let _meetFailWords = '';      // why the list failed when trying again cannot help ('' otherwise)

const TM = {
  chooseProgram: IS_AR ? 'اختر برنامجاً أولاً: اللقاءات الأسبوعية تُحدَّد لكل برنامج.' : 'Choose a program first: weekly meetings are set per program.',
  noCourses:     IS_AR ? 'لا مقرر من ٣ ساعات في هذه البرامج تُختار له اللقاءات الأسبوعية.' : 'These programs have no 3-credit course whose weekly meetings can be chosen.',
  listLoading:   IS_AR ? 'جارٍ تحميل اللقاءات الأسبوعية…' : 'The weekly meetings are loading…',
  listFailed:    IS_AR ? 'لم تُحمَّل اللقاءات الأسبوعية، فلا يمكن الحفظ. غيّر البرنامج أو حاول مرة أخرى.' : "The weekly meetings didn't load, so nothing can be saved. Change the program or try again.",
  listNotAllowed: IS_AR ? 'لا تملك صلاحية عرض اللقاءات الأسبوعية أو حفظها.' : 'You are not allowed to see or save weekly meetings.',
  mixed:         IS_AR ? 'البرامج مختلفة' : 'Programs differ',
  partly:        IS_AR ? 'محدد لبعض البرامج فقط' : 'Set for some programs only',
  selectAria:    label => IS_AR ? `اللقاءات الأسبوعية لـ ${label}` : `Weekly meetings for ${label}`,
  allAria:       (label, others) => IS_AR ? `تطبيق اختيار ${label} على كل البرامج التي تدرّسه، ومنها: ${others}` : `Apply the ${label} choice to every program that teaches it, also: ${others}`,
  alsoTaught:    IS_AR ? 'يدرّسه أيضاً:' : 'Also taught by:',
  clearOnly:     reason => IS_AR ? `لم يعد يُختار له (${reason})، ويمكن مسحه فقط.` : `No longer offered (${reason}); it can only be cleared.`,
  /* The rule counts every programme's row of the course: at different credit
     hours the programmes never agree, whatever they set. */
  creditsDiffer: IS_AR
    ? 'تدرّسه برامجه بساعات معتمدة مختلفة، فتبقى الجداول التي تُنشأ من الآن على لقاءاته الأسبوعية القياسية.'
    : 'Its programs teach it at different credit hours, so timetables generated from now on keep its standard weekly meetings.',
  /* Why a row may not take a value (programme_meeting_patterns.ineligibility). */
  reasons: {
    not_three_credits: IS_AR ? 'ليس من ٣ ساعات' : 'not 3 credits',
    not_named:         IS_AR ? 'بلا اسم مقرر في خطة الدراسة' : 'no course name in the study plan',
    placeholder:       IS_AR ? 'خانة اختيارية' : 'an elective slot',
    excluded:          IS_AR ? 'لا يدخل الجدول' : 'not on the timetable',
    policy:            IS_AR ? 'مقرر إنجليزي بلقاءات ثابتة' : 'an English course with fixed meetings',
  },
  dropped:       (n, progs) => IS_AR
    ? `أُسقط ${n} تعديل غير محفوظ لـ ${ltrIsland(progs)}: تغيّرت البرامج المعروضة`
    : `${n} unsaved change${n === 1 ? '' : 's'} for ${progs} ${n === 1 ? 'was' : 'were'} dropped: the programs on screen changed`,
  gone:          n => IS_AR
    ? `أُسقط ${n} تعديل غير محفوظ: لم يعد المقرر يقبل هذا الاختيار لهذه البرامج`
    : `${n} unsaved change${n === 1 ? '' : 's'} dropped: the course no longer takes that choice for these programs`,
  scopeCleared:  codes => IS_AR
    ? `${codes.map(ltrIsland).join('، ')}: تغيّرت القيمة المحفوظة فأُلغي تحديد «كل البرامج»؛ حدّده مرة أخرى لتطبيق القيمة المعروضة الآن`
    : `${codes.join(', ')}: the saved value changed, so All programs was cleared; tick it again to apply the value shown now`,
  saveBtn:       IS_AR ? 'حفظ اللقاءات الأسبوعية…' : 'Save weekly meetings…',
  saveTitle:     n => IS_AR ? `حفظ ${n} من اختيارات اللقاءات الأسبوعية؟` : `Save ${n} weekly-meetings choice${n === 1 ? '' : 's'}?`,
  saveIntro:     IS_AR
    ? 'تتغيّر الصفوف أدناه فقط، للبرامج المذكورة، ويُسجَّل كل تغيير في سجل التدقيق. تُطبَّق على الجداول التي تُنشأ من الآن، للطلاب والطالبات؛ وتحتفظ السيناريوهات المحفوظة بلقاءاتها.'
    : 'Only the rows below change, for the programs named, and each change is recorded in the audit log. It applies to timetables generated from now on, Male and Female alike; saved scenarios keep their own.',
  saved:         n => IS_AR ? `حُفظ ${n} من اختيارات اللقاءات الأسبوعية وسُجّل في سجل التدقيق.` : `Saved ${n} weekly-meetings choice${n === 1 ? '' : 's'}; each change is in the audit log.`,
  nothing:       IS_AR ? 'لا شيء يتغيّر: القيم المحفوظة مطابقة.' : 'Nothing to change: the saved values already match.',
  skippedCount:  n => IS_AR ? `${n} صف لا يقبل هذا الاختيار.` : `${n} row${n === 1 ? '' : 's'} cannot take that choice.`,
  skippedHead:   IS_AR ? 'لا يُطبَّق على:' : 'Not set on:',
  coOwners:      IS_AR ? 'يدرّسه أيضاً (يحتفظ كل برنامج بقيمته):' : 'Also taught by (each keeps its own value):',
  otherName:     IS_AR ? 'مخطط باسم آخر — حدّد صفه الخاص.' : 'is planned under another name — set its own row.',
  scenariosHead: IS_AR ? 'جداول مسودة محفوظة تدرّسه (تحتفظ بلقاءاتها الأسبوعية):' : 'Saved draft timetables that teach it (they keep their own weekly meetings):',
  scenarioDiffers: (now, wanted) => IS_AR
    ? `الآن ${now}، وافتراضي البرامج ${wanted}: افتحه واضغط «استخدام افتراضي البرامج»`
    : `now ${now}; the program default is ${wanted}: open it and press “Use programme defaults”`,
  scenarioMatches: IS_AR ? 'مطابق لافتراضي البرامج' : 'already matches the program default',
  scenarioMixed:   IS_AR ? 'برامجه مختلفة: يبقى كما هو' : 'its programs differ: it stays as it is',
  scenarioNone:    IS_AR ? 'لا قيمة لبرامجه: يبقى كما هو' : 'no program default there: it stays as it is',
  scenariosMore:   n => IS_AR ? `وجداول مسودة أخرى عددها ${n} لم تُذكر.` : `and ${n} more draft timetable${n === 1 ? '' : 's'}, not listed.`,
  notAllowed:    IS_AR ? 'لا تملك صلاحية حفظ اللقاءات الأسبوعية.' : 'You are not allowed to save weekly meetings.',
  leave:         IS_AR ? 'لديك اختيارات لقاءات أسبوعية غير محفوظة.' : 'You have unsaved weekly-meetings choices.',
};

/* A course in a status line: its code, an LTR island in Arabic. */
const courseOf = d => {
  const code = d.course_code || String(d.course_key || '').split('::')[0];
  return IS_AR ? ltrIsland(code) : code;
};
const MEET_ERRORS = {
  invalid_json:             () => LIMIT_ERRORS.invalid_json(),
  programs_required:        () => TM.chooseProgram,
  unknown_program:          d => IS_AR ? `برنامج غير معروف: ${d.program || ''}` : `Unknown program: ${d.program || ''}`,
  changes_required:         () => TM.nothing,
  too_many_changes:         d => IS_AR ? `احفظ ${d.max || ''} مقرراً كحد أقصى في المرة الواحدة.` : `Save at most ${d.max || ''} courses at a time.`,
  invalid_course:           () => IS_AR ? 'تغيير بلا مقرر.' : 'A change is missing its course.',
  duplicate_course:         d => IS_AR ? `${courseOf(d)} مكرر في الحفظ نفسه.` : `${courseOf(d)} appears twice in one save.`,
  invalid_pattern:          d => IS_AR ? `اختيار اللقاءات الأسبوعية لـ ${courseOf(d)} غير صالح.` : `The weekly meetings chosen for ${courseOf(d)} are not a valid choice.`,
  invalid_scope:            d => IS_AR ? `نطاق ${courseOf(d)} غير صالح.` : `The scope for ${courseOf(d)} is not valid.`,
  course_not_in_programmes: d => IS_AR ? `${courseOf(d)} لا يُدرَّس في البرامج المعروضة.` : `${courseOf(d)} is not taught by the programs on screen.`,
  preview_stale:            () => IS_AR ? 'تغيّرت اللقاءات الأسبوعية المحفوظة منذ المراجعة. اضغط حفظ مرة أخرى لمراجعة القائمة الجديدة.' : 'The saved weekly meetings changed since you reviewed them. Press Save again to review the new list.',
  row_changed:              () => IS_AR ? 'تغيّر مقرر أثناء الحفظ فلم يُحفظ شيء. اضغط حفظ مرة أخرى.' : 'A course changed while saving, so nothing was saved. Press Save again.',
  audit_unavailable:        () => LIMIT_ERRORS.audit_unavailable(),
};
/* The saved values moved under the page: reload them before the next review. */
const STALE_MEET_CODES = new Set(['preview_stale', 'row_changed']);
function meetError(data, status) {
  if (outsideArea(data)) return outsideArea(data);
  const make = data && MEET_ERRORS[data.code];
  if (make) return make(data);
  if (status === 429) return TOO_MANY();
  if (status === 401 || status === 403) return TM.notAllowed;
  return T.reqFailed;
}

/* The programmes typed, as one key: upper-case, each once, sorted ("AI2,DS2"),
 * so "AI2, DS2" and "DS2,AI2" are the same programmes on screen. */
function typedProgrammes() {
  return codesOf(askedProgrammes()).join(',');
}
function meetPrograms() {
  return _meetProgram ? _meetProgram.split(',') : [];
}

/* One of the three votes in the page's language, in the server's words. */
function choiceLabel(value) {
  const choice = _meetChoices.find(c => c.value === (value || ''));
  if (!choice) return String(value || '');
  return IS_AR ? (choice.label_ar || choice.label) : choice.label;
}
/* Each choice once, after the programs that made it: "AI2, DS2 2 × 100 min". */
function programmesByChoice(list) {
  const groups = new Map();
  list.forEach(p => {
    const choice = p.meeting_pattern || '';
    groups.set(choice, [...(groups.get(choice) || []), p.program]);
  });
  return [...groups].map(([choice, programs]) => safeHtml`${codesHtml(programs)} ${choiceLabel(choice)}`);
}
const programmeValues = list => programmesByChoice(list).map((html, i) => safeHtml`${i ? ' · ' : ''}${html}`);
const programmeValuesText = list => list.map(p => `${p.program} ${choiceLabel(p.meeting_pattern)}`).join(IS_AR ? '، ' : ', ');

/* Once their tab is open. */
function readMeetings() {
  if (_meetState === 'loading') return;
  if (_meetState === 'idle' || _meetState === 'failed' || typedProgrammes() !== _meetProgram) loadMeetingPatterns();
}

/* The rows on screen become `prog`'s. Drafts made for other programmes are
 * dropped, and the panel says so: a choice is saved only for the programmes it
 * was made for. */
function adoptMeetProgramme(prog) {
  if (prog === _meetProgram) return;
  const dropped = _meetDrafts.size;
  _meetDropNote = dropped ? TM.dropped(dropped, meetPrograms().join(', ')) : '';
  _meetReloadNotes = [];
  _meetDrafts.clear();
  _meetProgram = prog;
}

const MEET_LABELS = [...$('spMeetPanel').querySelectorAll('thead th')].map(th => th.firstChild.textContent.trim());
const meetEmptyRow = words => saidRow(words, MEET_LABELS.length);

async function loadMeetingPatterns() {
  const seq = ++_meetSeq;
  const prog = typedProgrammes();
  if (!prog) {
    adoptMeetProgramme('');
    _meetState = 'none';
    $('spMeetBody').innerHTML = meetEmptyRow(TM.chooseProgram);
    $('spMeetCount').textContent = '';
    updateMeetState();
    return;
  }
  _meetState = 'loading';
  updateMeetState();
  const failed = (data, status) => {
    _meetState = 'failed';
    /* Refused for the user's role: trying again cannot help, so say why. */
    _meetFailWords = outsideArea(data) || (status === 401 || status === 403 ? TM.listNotAllowed : '');
    const words = _meetFailWords || (data && MEET_ERRORS[data.code] ? meetError(data) : TM.listFailed);
    sayListFailed($('spMeetBody'), MEET_LABELS.length, words);
    updateMeetState();
  };
  try {
    const res = await fetch(`${MEET_URL}?program=${encodeURIComponent(prog)}`, { headers: { 'X-CSRFToken': CSRF } });
    const data = await res.json().catch(() => ({}));
    if (seq !== _meetSeq) return;   // a newer request owns the panel
    if (!res.ok || !data.ok) { failed(data, res.status); return; }
    const rows = Array.isArray(data.courses) ? data.courses : [];
    _meetChoices = Array.isArray(data.choices) ? data.choices : [];
    adoptMeetProgramme(prog);
    _meetState = 'ready';
    renderMeetTable(rows);
    $('spMeetCount').textContent = countText(rows.length, 'course');
  } catch (err) {
    if (seq === _meetSeq) failed(null);
  }
}

/* What the programmes on screen HOLD for a row, which is not what the rule
 * decides: a programme that has not set a value abstains from the rule, yet a
 * row shows one value only when every programme on screen stores that same
 * value ("" not set included). Otherwise the row is drawn as mixed, so any
 * value chosen is a change sent for every programme on screen (the server
 * writes only the rows that differ): with AI2 2 × 100 and DS2 not set,
 * choosing 2 × 100 gives it to DS2 too. `partly`: one value, and programmes
 * that have not set it. */
function meetSavedOf(row) {
  const values = [...new Set((row.programmes || []).map(p => p.meeting_pattern || ''))];
  if (values.length <= 1) return { saved: values.length ? values[0] : (row.meeting_pattern || ''), mixed: false, partly: false };
  return { saved: '', mixed: true, partly: values.filter(Boolean).length === 1 };
}

function meetRowHtml(row) {
  const { saved, mixed, partly } = meetSavedOf(row);
  const name = courseDisplayName(row.course_name);
  const label = [row.course_code, name].filter(Boolean).join(' ');
  const [, onScreen, weekly] = MEET_LABELS;
  const owners = row.co_owners || [];
  const taught = row.programmes || [];
  /* A row that may no longer vote offers only clearing, beside what it holds. */
  const choices = row.clear_only
    ? _meetChoices.filter(c => c.value === '' || taught.some(p => p.meeting_pattern === c.value))
    : _meetChoices;
  return safeHtml`<tr role="row" data-key="${row.course_key}" data-course="${row.course_code}" data-saved="${saved}" data-mixed="${mixed ? '1' : ''}">
    <td role="cell" class="mc-primary sp-m-course">${courseHtml(row)}</td>
    <td role="cell" class="sp-m-programs" data-label="${onScreen}">${programmesByChoice(taught).map(html => safeHtml`<div class="sp-meet-prog">${html}</div>`)}</td>
    <td role="cell" class="sp-m-choice" data-label="${weekly}"><select class="form-select form-select-sm meet-select" aria-label="${TM.selectAria(label)}">${mixed ? safeHtml`<option value="${MEET_KEEP}">${partly ? TM.partly : TM.mixed}</option>` : ''}${choices.map(c => safeHtml`<option value="${c.value}">${IS_AR ? (c.label_ar || c.label) : c.label}</option>`)}</select>${row.clear_only ? safeHtml`<div class="sp-meet-clear-only">${TM.clearOnly(TM.reasons[row.reason] || row.reason || '')}</div>` : ''}${row.credit_hours_differ ? safeHtml`<div class="sp-meet-credits">${TM.creditsDiffer}</div>` : ''}<span class="sp-adv-state" aria-live="polite"></span></td>
    <td role="cell" class="sp-m-all">${owners.length ? safeHtml`<label class="sp-adv-all"><input type="checkbox" class="meet-all" aria-label="${TM.allAria(label, programmeValuesText(owners))}"><span aria-hidden="true">${TL.allProgs}</span></label><div class="sp-meet-owners">${TM.alsoTaught} ${programmeValues(owners)}</div>` : ''}</td>
  </tr>`;
}

/* The rows shown, each starting from its saved value. A reload for the same
 * programmes (after a save, or one refused) gives a draft back its value if
 * the user chose it; a row changed only in scope ("All programmes" ticked on
 * the value it showed) keeps it only while the row still shows that value, so
 * a value someone else saved meanwhile is never applied everywhere unasked.
 * A draft the rows can no longer take is dropped. Each is said. */
function renderMeetTable(rows) {
  const tbody = $('spMeetBody');
  tbody.innerHTML = rows.length ? safeHtml`${rows.map(meetRowHtml)}` : meetEmptyRow(TM.noCourses);
  const shown = new Set();
  const cleared = [];
  let gone = 0;
  meetRows().forEach(tr => {
    const key = tr.dataset.key;
    const select = tr.querySelector('.meet-select');
    const all = tr.querySelector('.meet-all');
    if (!CAN_EDIT) select.disabled = true;
    if (!EVERY_PROGRAMME) tr.querySelector('.sp-m-all').hidden = true;
    shown.add(key);
    select.value = tr.dataset.mixed === '1' ? MEET_KEEP : tr.dataset.saved;
    const prior = _meetDrafts.get(key);
    if (prior?.typed && [...select.options].some(o => o.value === prior.value)) {
      select.value = prior.value;
      if (all) all.checked = prior.all;
    } else if (prior?.all && all && tr.dataset.mixed !== '1' && tr.dataset.saved === prior.saved) {
      all.checked = true;
    } else if (prior) {
      if (prior.typed) gone++;
      else cleared.push(tr.dataset.course);
    }
    const edited = () => {
      _meetDropNote = '';
      _meetReloadNotes = [];
      syncMeetAll(tr); refreshMeetRow(tr); rememberMeetDraft(tr); updateMeetState();
    };
    select.addEventListener('change', edited);
    all?.addEventListener('change', edited);
    syncMeetAll(tr);
    refreshMeetRow(tr);
    rememberMeetDraft(tr);
  });
  for (const key of [..._meetDrafts.keys()]) {
    if (!shown.has(key)) { _meetDrafts.delete(key); gone++; }
  }
  _meetReloadNotes = [];
  if (gone) _meetReloadNotes.push(TM.gone(gone));
  if (cleared.length) _meetReloadNotes.push(TM.scopeCleared(cleared));
  updateMeetState();
}

/* "All programmes" widens a VALUE: on a mixed row it waits until one is chosen. */
function syncMeetAll(tr) {
  const all = tr.querySelector('.meet-all');
  if (!all) return;
  const waiting = tr.querySelector('.meet-select').value === MEET_KEEP;
  if (waiting) all.checked = false;
  all.disabled = waiting;
}

/* What one row asks for. A mixed row asks nothing until a value is chosen. */
function meetDraftOf(tr) {
  const select = tr.querySelector('.meet-select');
  const value = select.value === MEET_KEEP ? null : select.value;
  const all = value !== null && Boolean(tr.querySelector('.meet-all')?.checked);
  const changed = value !== null && (tr.dataset.mixed === '1' || value !== tr.dataset.saved);
  return { key: tr.dataset.key, code: tr.dataset.course, value, all, changed, draft: changed || all };
}

/* Keep a row's draft, or forget it once it asks for nothing. `typed`: the user
 * chose the value; `saved`: the value the row showed (what a scope-only draft
 * applies everywhere). */
function rememberMeetDraft(tr) {
  const d = meetDraftOf(tr);
  if (d.draft) _meetDrafts.set(d.key, { value: d.value, all: d.all, typed: d.changed, saved: tr.dataset.saved });
  else _meetDrafts.delete(d.key);
}

function meetRows() { return [...$('spMeetBody').querySelectorAll('tr[data-key]')]; }
function currentMeetDrafts() { return meetRows().map(meetDraftOf).filter(d => d.draft); }

function refreshMeetRow(tr) {
  const d = meetDraftOf(tr);
  tr.classList.toggle('sp-adv-draft', d.draft);
  tr.querySelector('.sp-adv-state').textContent = d.draft ? TL.modified : '';
}

/* Why Save cannot run now ('' when it can, given drafts). */
function meetBlockReason() {
  if (_meetState === 'loading') return TM.listLoading;
  if (_meetState === 'failed') return _meetFailWords || TM.listFailed;
  if (!_meetProgram) return TM.chooseProgram;
  return '';
}

/* The panel's status line says what is pending, what a reload or a programme
 * change did to drafts, and, when Save is off, why: Save stays focusable
 * (aria-disabled) and describes itself with this line. */
function updateMeetState() {
  const drafts = currentMeetDrafts();
  $('spMeetBadge').textContent = drafts.length || '';
  const reason = meetBlockReason();
  const parts = [];
  if (drafts.length) parts.push(TL.drafts(drafts.length));
  if (_meetDropNote) parts.push(_meetDropNote);
  parts.push(..._meetReloadNotes);
  if (drafts.length && (_meetState === 'loading' || _meetState === 'failed')) parts.push(reason);
  $('spMeetDrafts').textContent = parts.length ? parts.join(' · ') : TL.noDrafts;
  const btn = $('spMeetSaveDb');
  btn.setAttribute('aria-disabled', _meetBusy || reason || !drafts.length ? 'true' : 'false');
  btn.title = reason;
  $('spMeetReset').disabled = _meetBusy || !drafts.length;
  $('spMeetFoot').toggleAttribute('data-idle', !parts.length && !_meetBusy);
}

/* Discard drafts: back to the saved values. Never a request. */
function discardMeetDrafts() {
  _meetDrafts.clear();
  _meetDropNote = '';
  _meetReloadNotes = [];
  meetRows().forEach(tr => {
    tr.querySelector('.meet-select').value = tr.dataset.mixed === '1' ? MEET_KEEP : tr.dataset.saved;
    const all = tr.querySelector('.meet-all');
    if (all) all.checked = false;
    syncMeetAll(tr);
    refreshMeetRow(tr);
  });
  updateMeetState();
}
$('spMeetReset').onclick = () => {
  discardMeetDrafts();
  /* The button is now off: keep the keyboard in the panel. */
  (meetRows()[0]?.querySelector('.meet-select') || $('spMeetSaveDb')).focus();
};

const scenarioUrl = id => `/timetable-workspace/?scenario=${encodeURIComponent(id)}`;
/* A saved draft timetable the change reaches: it keeps its own weekly meetings,
 * so the review says whether it now differs from its programmes' default. */
function scenarioWords(s) {
  const now = choiceLabel(s.budget_pattern || 'standard');
  if (s.differs) return TM.scenarioDiffers(now, choiceLabel(s.programme_pattern));
  if (s.status === 'agree') return TM.scenarioMatches;
  if (s.status === 'mixed') return TM.scenarioMixed;
  return TM.scenarioNone;
}

/* What a changed course means elsewhere: the programmes that keep their own
 * value, the course's other names, and the draft timetables it reaches. */
function meetAfterHtml(course) {
  const owners = course.co_owners || [];
  const others = course.same_code_elsewhere || [];
  const scenarios = course.scenarios || [];
  /* The server names the newest drafts it reaches and counts the rest. */
  const more = Number(course.scenarios_more) || 0;
  if (!owners.length && !others.length && !scenarios.length) return '';
  return safeHtml`<div class="sp-meet-after" data-key="${course.course_key}">
    <p class="fs-sm mb-0"><bdi class="cr-id">${course.course_code}</bdi> <bdi>${courseDisplayName(course.course_name)}</bdi></p>
    ${owners.length ? safeHtml`<p class="fs-sm text-t3 mb-0 sp-meet-owners">${TM.coOwners} ${programmeValues(owners)}</p>` : ''}
    ${others.map(o => safeHtml`<p class="fs-sm text-t3 mb-0 sp-meet-other"><bdi class="cr-id">${course.course_code}</bdi> <bdi>${courseDisplayName(o.course_name)}</bdi> (<bdi>${(o.programmes || []).join(', ')}</bdi>) ${TM.otherName}</p>`)}
    ${scenarios.length ? safeHtml`<p class="fs-sm text-t3 mb-0">${TM.scenariosHead}</p>
    <ul class="fs-sm sp-meet-scenarios">${scenarios.map(s => safeHtml`<li data-scenario="${s.id}"><a href="${scenarioUrl(s.id)}"><bdi>${s.name}</bdi></a> <bdi>(#${s.id})</bdi> — ${scenarioWords(s)}</li>`)}</ul>
    ${more ? safeHtml`<p class="fs-sm text-t3 mb-0 sp-meet-scenarios-more">${TM.scenariosMore(more)}</p>` : ''}` : ''}
  </div>`;
}

function meetReviewHtml(data) {
  const changes = data.changes || [];
  const skipped = data.skipped || [];
  return safeHtml`<p>${TM.saveIntro}</p>
    <table class="sp-limit-review sp-meet-review">
      <thead><tr><th>${TL.thCourse}</th><th>${TL.thProgram}</th><th>${TL.thOld}</th><th>${TL.thNew}</th></tr></thead>
      <tbody>${changes.map(c => safeHtml`<tr>
        <td>${courseHtml(c)}</td>
        <td><bdi>${c.program}</bdi>${widened(c)}</td>
        <td>${choiceLabel(c.old)}</td>
        <td><strong>${choiceLabel(c.new)}</strong></td>
      </tr>`)}</tbody></table>
    ${skipped.length ? safeHtml`<p class="fs-sm text-t3 sp-meet-skipped">${TM.skippedHead} ${skipped.map((s, i) => safeHtml`${i ? ' · ' : ''}<bdi class="cr-id">${s.course_code}</bdi> (<bdi>${s.program}</bdi>): ${TM.reasons[s.reason] || s.reason}`)}</p>` : ''}
    ${data.unchanged ? safeHtml`<p class="fs-sm text-t3">${TL.unchanged(data.unchanged)}</p>` : ''}
    ${(data.courses || []).map(meetAfterHtml)}`;
}

/* Preview, confirm, commit (as the seat limits' review). Says what happened:
 * saved, noop (the preview changed nothing), reload (the rows may be stale). */
async function reviewMeetings(programs, changes, onCommit) {
  const preview = await postJson(MEET_SAVE_URL, { programs, changes, dry_run: true });
  if (!preview.res.ok || !preview.data.ok) {
    showStatus(meetError(preview.data, preview.res.status), 'err');
    return { reload: STALE_MEET_CODES.has(preview.data.code) };
  }
  const planned = preview.data.changes || [];
  if (!planned.length) {
    const skipped = (preview.data.skipped || []).length;
    showStatus(skipped ? `${TM.nothing} ${TM.skippedCount(skipped)}` : TM.nothing, 'warn');
    return { noop: true, reload: true };
  }
  const ok = await dlg.confirm({
    title: TM.saveTitle(planned.length),
    body: String(meetReviewHtml(preview.data)),
    kind: 'warning',
    confirmText: TL.confirmSave(planned.length),
    cancelText: TL.keepEditing,
    /* A review: the keyboard starts on "Keep editing", never on the write. */
    initialFocus: 'cancel',
    waitForClose: true,
  });
  if (!ok) return {};
  onCommit();
  const commit = await postJson(MEET_SAVE_URL, { programs, changes, dry_run: false, preview_token: preview.data.preview_token });
  if (!commit.res.ok || !commit.data.ok) {
    showStatus(meetError(commit.data, commit.res.status), 'err');
    return { reload: STALE_MEET_CODES.has(commit.data.code) };
  }
  return { saved: commit.data, reload: true };
}

/* Save drafts (the confirmed, audited write), for the programmes on screen. */
$('spMeetSaveDb').onclick = async () => {
  if (_meetBusy) return;
  const reason = meetBlockReason();
  if (reason) { showStatus(reason, 'warn'); return; }
  const drafts = currentMeetDrafts();
  if (!drafts.length) { showStatus(TM.nothing, 'warn'); return; }
  const btn = $('spMeetSaveDb');
  /* Not `disabled`: the focused button would drop the keyboard to the page. */
  _meetBusy = true;
  btn.setAttribute('aria-busy', 'true');
  btn.textContent = TL.checking;
  updateMeetState();
  const changes = drafts.map(d => ({ course_key: d.key, meeting_pattern: d.value, all_programmes: d.all }));
  try {
    const outcome = await reviewMeetings(meetPrograms(), changes, () => { btn.textContent = TL.saving; });
    if (outcome.saved) showStatus(TM.saved(outcome.saved.changed_count), 'ok');
    /* Saved, or nothing to save: those drafts are done with. */
    if (outcome.saved || outcome.noop) changes.forEach(c => _meetDrafts.delete(c.course_key));
    if (outcome.reload) await loadMeetingPatterns();
  } catch (err) {
    showNoAnswer(err);
  } finally {
    _meetBusy = false;
    btn.removeAttribute('aria-busy');
    btn.textContent = TM.saveBtn;
    updateMeetState();
  }
};

window.addEventListener('beforeunload', e => {
  if (!currentMeetDrafts().length) return;
  e.preventDefault();
  e.returnValue = TM.leave;
});

/* The programmes on screen changed: their rows, and drafts only for them. */
$('spProgram').addEventListener('change', () => {
  if (_meetState !== 'idle') loadMeetingPatterns();
});

/* ── Section: one per plan, M or F ──
 * Native radios in the scope form. Nothing is chosen on a first visit; the
 * last choice is remembered in this browser (a preference: Reset keeps it).
 * Storage is a convenience only: the page works when it is missing or throws.
 * Men and women have seat limits of their own and can have other electives, so
 * the courses are read again with it (drafts are kept). */
const SECTION_KEY = 'sectionPlanning.section';
const sectionRadios = () => [...document.querySelectorAll('#spSectionGroup input[name="spSection"]')];
function chosenSection() {
  return sectionRadios().find(radio => radio.checked)?.value || '';
}
function clearSectionMessage() {
  $('spSectionMsg').textContent = '';
  $('spSectionGroup').removeAttribute('aria-invalid');
}
/* The box shows the own programmes, and goes with the section until something else is
 * typed in it. Says whether it changed. */
let _ownShown = '';
function showOwnProgrammes() {
  const box = $('spProgram'), before = box.value;
  box.placeholder = codesOf(ownProgrammes()).join(', ') || T.allProgs;
  if (before.trim() && before !== _ownShown) return false;
  box.value = _ownShown = ownProgrammes();
  return box.value !== before;
}
/* Said at the control (an alert), and the keyboard is taken there. */
function showSectionMessage(text) {
  hideStatus();
  $('spSectionGroup').setAttribute('aria-invalid', 'true');
  $('spSectionMsg').textContent = text;
  const radios = sectionRadios();
  (radios.find(radio => radio.checked) || radios[0]).focus();
}
(function rememberSection() {
  let stored = null;
  try { stored = window.localStorage.getItem(SECTION_KEY); } catch (_) { stored = null; }
  const radio = sectionRadios().find(r => r.value === stored);
  if (radio) radio.checked = true;
  showOwnProgrammes();
  sectionRadios().forEach(r => r.addEventListener('change', () => {
    if (!r.checked) return;
    clearSectionMessage();
    try { window.localStorage.setItem(SECTION_KEY, r.value); } catch (_) { /* not remembered: still chosen */ }
    if (showOwnProgrammes() && _meetState !== 'idle') loadMeetingPatterns();
    if (_advState !== 'idle') loadAdvancedCourses();
  }));
})();

/* ── Collect payload ── */
function getPayload() {
  const section = chosenSection();
  const overrides = collectOverrides(section);
  const payload = {
    year:            parseInt($('spYear').value, 10) || 0,
    semester:        parseInt($('spSemester').value, 10) || 0,
    section,
    program:         askedProgrammes(),
    max_local_4cr:   parseInt($('spCapLocal4').value, 10) || 25,
    max_local_other: parseInt($('spCapLocalOther').value, 10) || 40,
    max_external:    parseInt($('spCapExternal').value, 10) || 50,
  };
  if (Object.keys(overrides).length) payload.course_overrides = overrides;
  return payload;
}

/* ── At work ──
 * The button says so, with the shared ring before its words (which also runs the line across the top
 * of the window); the plan on screen, which is of before, stands back. */
function working(on) {
  const btn = $('spGenerate');
  btn.disabled = on;
  if (!on) {
    $('spPane').removeAttribute('aria-busy');
    btn.textContent = T.generate;
    return;
  }
  $('spPane').setAttribute('aria-busy', 'true');
  const words = document.createElement('span');
  words.className = 'ux-loading sp-works';
  words.textContent = T.generating;
  btn.replaceChildren(words);
}

/* ── Status messages ── */
const TONES = { ok: 'done', warn: 'warning', err: 'critical' };
function showStatus(msg, type) {
  const el = $('spStatus');
  el.className = 'page-note';
  el.dataset.tone = TONES[type] || TONES.err;
  /* An error interrupts (an alert); anything else waits its turn. */
  el.setAttribute('role', type === 'err' ? 'alert' : 'status');
  el.setAttribute('aria-live', type === 'err' ? 'assertive' : 'polite');
  el.textContent = msg;
}
/* A request that came to nothing: the reason itself is for the console. */
function showNoAnswer(err) {
  console.error(err);
  showStatus(T.noAnswer, 'err');
}
/* For who hears the page, where the eye sees it happen. */
function sayUnseen(msg) {
  hideStatus();
  $('spStatus').className = 'visually-hidden';
  $('spStatus').textContent = msg;
}
/* A list that did not come: its words stand where its rows would, or above the rows of before. */
function sayListFailed(body, columns, words) {
  if (body.querySelector('tr[data-code], tr[data-key]')) { showStatus(words, 'err'); return; }
  body.innerHTML = saidRow(words, columns);
  sayUnseen(words);
}
/* Emptied, never display:none: a live region has to be in the page before its
 * words change, or a screen reader may not read them. Empty and classless, it
 * takes no room. */
function hideStatus() {
  const el = $('spStatus');
  el.textContent = '';
  el.className = '';
  delete el.dataset.tone;
  el.setAttribute('role', 'status');
  el.setAttribute('aria-live', 'polite');
}

/* ── Render results ── */
let _lastPayload = null;
/* "Our" departments come from the server (section_planning.LOCAL_DEPARTMENTS). */
const LOCAL_DEPTS = new Set((() => {
  try { return JSON.parse($('spLocalDepartments')?.textContent || '[]'); } catch (_) { return []; }
})());

/* Sorting is wired once per table (the shared sorter adds listeners on each
 * call, so wiring on every render sorted a column once per render). A new
 * result keeps the column the user sorted by: the sorter keeps each header's
 * next direction, so sorting that header twice lands on the one it shows. */
function wireSortOnce(table) {
  if (!table || table.dataset.sortWired || typeof wireSortableTable !== 'function') return;
  table.dataset.sortWired = '1';
  wireSortableTable(table.id);
}
function keepSort(table) {
  const th = table.querySelector('thead th[data-dir]');
  if (th) { th.click(); th.click(); }
}

/* ── What the plan on screen is for ──
 * The fields at the side say it, until they name another plan; then a line over this one does:
 * "Plan: AI · Term 1, 1448 · Female". The side is the one it was generated for (the server's
 * answer), and the files hold exactly this plan. Codes are left-to-right islands. */
function planScopeHtml(payload, data) {
  const codes = codesOf(payload.program);
  const scope = codes.length ? codesHtml(codes) : T.allProgs;
  const term = T.term(data.semester ?? payload.semester, data.year ?? payload.year);
  return safeHtml`${T.plan} ${scope} · ${term} · ${T.sections[data.section || payload.section] || ''}`;
}
const scopeOf = payload => [payload.year, payload.semester, payload.section, ...codesOf(payload.program)].join(' ');
const scopeMoved = () => Boolean(_lastPayload) && scopeOf(getPayload()) !== scopeOf(_lastPayload);
$('spScopeForm').addEventListener('change', () => {
  $('spResultsScope').hidden = !scopeMoved();
  showPlanLimits();
});

/* A plan's columns are the server's (the template's #spTable), copied before anything wires it: the
 * table of each program takes the same head, and every cell carries its column's name for a phone,
 * which lays a course out as a block (.mobile-cards). */
const PLAN_HEAD = $('spTable').tHead.cloneNode(true);
const PLAN_COLUMNS = [...PLAN_HEAD.querySelectorAll('th')].map(th => ({ cls: th.className, label: th.textContent.trim() }));
const CARD_ROLE = { 'sp-c-code': 'mc-primary', 'sp-c-name': 'mc-primary', 'num sp-c-hours': 'mc-hide', 'num sp-c-avg': 'mc-hide' };
wireSortOnce($('spTable'));   // after the head is copied: the copies start unsorted

/* What each department opens of a course, "CS 2 × 20", when each opens the sections of its
 * own students (programmes of several departments planned together). And the row's Max, with
 * the highest of their limits where they differ: "20–25". */
function departmentsHtml(row) {
  const opened = (row.departments || []).filter(its => its.sections);
  return opened.map(its => safeHtml`<div class="sp-cell-sub"><bdi>${its.short} ${its.sections} × ${its.max_per_section}</bdi></div>`);
}
function maxText(row) {
  const most = Math.max(row.max_per_section, ...(row.departments || []).filter(its => its.sections).map(its => its.max_per_section));
  return most > row.max_per_section ? `${row.max_per_section}–${most}` : String(row.max_per_section);
}

/* The limit the plan counts with, and where it comes from. In the plan itself it is a field (see
 * showPlanLimits); its number stands before the field too, unseen, for the sorter reads a cell's words. */
function limitHtml(row, i, editable) {
  const shown = maxText(row);
  const source = T.source[row.limit_source] ? T.source[row.limit_source]((row.slots || []).join(', ')) : '';
  if (!editable) return safeHtml`<bdi title="${source}">${shown}</bdi><span class="sp-limit-src" hidden>${source}</span>`;
  const own = row.limit_source === 'programme' && shown === String(row.max_per_section) ? shown : '';
  return safeHtml`<span hidden>${shown}</span><input type="text" inputmode="numeric" autocomplete="off" class="form-control form-control-sm sp-limit"
      data-code="${row.course_code}" data-max="${row.max_per_section}" data-shown="${shown}" data-own="${own}" value="${own}" placeholder="${shown}" title="${source}"
      aria-label="${TL.limitAria(row.course_code, _lastPayload.section)}" aria-describedby="spLimitFrom${i}"><span class="sp-limit-src" id="spLimitFrom${i}" hidden>${source}</span>`;
}

/* What a row is when it is no course with classes: said with its name, and then not how full it is. */
function kindHtml(row) {
  const [look, words] = row.off_timetable ? ['pill-muted', T.offTimetable]
    : row.no_course ? ['pill-a', row.no_course === 'invalid_mapping' ? T.slotInvalid : T.slotEmpty] : [];
  return words && safeHtml`\u2002<span class="pill-status ${look}">${words}</span>`;
}

/* How full its sections are: a bar and the number, and a word where it asks for attention. */
function fillHtml(row) {
  const state = row.off_timetable || row.no_course ? '' : row.status;
  const word = { full: T.full, underfilled: T.underfilled }[state];
  return safeHtml`<div class="sp-fill"><span class="sp-share">${row.fill_percent}%</span><svg class="bar-of" data-tone="${state === 'full' ? 'warning' : ''}" viewBox="0 0 100 10" preserveAspectRatio="none" aria-hidden="true" focusable="false"><rect width="${Math.min(100, row.fill_percent)}" height="10"></rect></svg>${word && safeHtml`<span class="pill-status pill-a">${word}</span>`}</div>`;
}

/* ── The rows of a plan ── */
function planRowsHtml(plan, { editable = false } = {}) {
  if (!plan.length) return saidRow(T.noRecs, PLAN_COLUMNS.length);
  return safeHtml`${plan.map((row, i) => {
    const programs = Array.isArray(row.programs) ? row.programs.filter(Boolean) : [];
    const cells = [
      safeHtml`<bdi class="cr-id">${row.course_code}</bdi>${fillsHtml(row.slots || [])}`,
      safeHtml`${courseDisplayName(row.course_name)}${programs.length ? safeHtml`\u2002<span class="sp-of">${programs.map((code, n) => safeHtml`${n ? ' · ' : ''}<bdi>${code}</bdi>`)}</span>` : ''}${kindHtml(row)}`,
      row.credit_hours,
      row.total_students,
      limitHtml(row, i, editable),
      safeHtml`<strong>${row.num_sections}</strong>${departmentsHtml(row)}`,
      row.avg_per_section,
      fillHtml(row),
    ];
    return safeHtml`<tr role="row" data-code="${row.course_code}">${cells.map((html, c) => {
      const { cls, label } = PLAN_COLUMNS[c];
      return safeHtml`<td role="cell" class="${cls} ${CARD_ROLE[cls] || ''}" data-label="${label}">${html}</td>`;
    })}</tr>`;
  })}`;
}

/* ── The limits in the plan itself ──
 * A field holds the limit of the course itself: the saved one, or the one being typed, which is the
 * very draft of the list of limits. Where it has none, the limit that holds stands in it in grey.
 * The plan stays as it was made until Generate is pressed again, so a row whose limit is another one
 * by now stands back (.sp-was). A limit is saved for the programs and the side that the fields at the
 * side name: while those name another plan, nothing can be typed in this one. */
const listIsOfPlan = () => _advState === 'ready' && _advSide === _lastPayload.section
  && codesOf(_advProgram).join() === codesOf(_lastPayload.program).join();

function showPlanLimits() {
  if (!_lastPayload) return;
  const { section: side } = _lastPayload, moved = scopeMoved();
  const rows = new Map(listIsOfPlan() ? advRows().map(tr => [tr.dataset.code, tr]) : []);
  $('spTable').querySelectorAll('.sp-limit').forEach(field => {
    const { code, max, own, shown } = field.dataset;
    const row = rows.get(code), mixed = row?.dataset.mixed === '1';
    const draft = _drafts.get(draftKey({ side, code }));
    const typed = draft?.typed ? draft : null;
    const saved = row ? row.dataset.saved : own;
    const without = row && !mixed ? row.querySelector('.adv-default').textContent : '';
    if (field !== document.activeElement) field.value = typed ? typed.raw : saved;
    field.placeholder = without || shown;
    field.disabled = moved;
    field.classList.toggle('is-draft', Boolean(typed) && typed.value !== null);
    field.setAttribute('aria-invalid', String(Boolean(typed) && typed.value === null));
    const now = typed ? typed.value : saved || without;
    field.closest('tr').classList.toggle('sp-was', Boolean(now) && String(now) !== max);
  });
}

/* Typed in the plan: its row in the list takes it; before the list is read, the draft waits for it. */
function typedInPlan(field) {
  const { code, own } = field.dataset;
  const { section: side } = _lastPayload;
  const row = listIsOfPlan() && advRow(code);
  if (row) {
    row.querySelector('.adv-input').value = field.value;
    editedRow(row);
    return;
  }
  const raw = latinDigits(field.value.trim());
  const key = draftKey({ side, code });
  if (!raw || raw === own) _drafts.delete(key);
  else _drafts.set(key, { side, code, raw: field.value, all: Boolean(_drafts.get(key)?.all), typed: true, value: limitNumber(raw) });
  updateAdvState();
}
(function limitsInPlan() {
  const limitAt = event => event.target.closest('.sp-limit');
  $('spTable').addEventListener('focusin', event => { if (limitAt(event)) readLimits(); });
  $('spTable').addEventListener('input', event => { if (limitAt(event)) typedInPlan(limitAt(event)); });
  $('spTable').addEventListener('focusout', event => {
    const field = limitAt(event), row = field && _lastPayload && listIsOfPlan() && advRow(field.dataset.code);
    if (row) leftRow(row);
    else if (field) showPlanLimits();
  });
})();

/* ── Department summary: every department in the result, in two groups by
 * the server's list of our departments (ours; then the service departments,
 * whose sections are requested from them), with the section's sections.
 * The total row adds the departments up; the server's summary is the same
 * plan, so it equals the result's KPIs. What is not on the timetable comes
 * after the total, which leaves it out. ── */
const TS = {
  dept:       IS_AR ? 'القسم' : 'Department',
  courses:    IS_AR ? 'المقررات' : 'Courses',
  seats:      IS_AR ? 'المقاعد المطلوبة' : 'Places needed',
  sections:   IS_AR ? 'الشعب' : 'Sections',
  hours:      IS_AR ? 'ساعات التدريس' : 'Teaching hours',
  hoursTitle: IS_AR ? 'ساعات المقرر × عدد الشعب' : 'Credit hours × sections',
  ours:       IS_AR ? 'أقسامنا' : 'Our departments',
  service:    IS_AR ? 'الأقسام الخدمية (شعب تُطلب منها)' : 'Service departments (sections to request)',
  subtotal:   IS_AR ? 'المجموع الفرعي' : 'Subtotal',
  total:      IS_AR ? 'المجموع' : 'Total',
};
/* Sections first: on a phone they show before the table scrolls sideways. */
const SUM_COLS = ['sections', 'courses', 'students', 'total_credits'];

function sumDepartments(depts) {
  const total = Object.fromEntries(SUM_COLS.map(key => [key, 0]));
  depts.forEach(d => SUM_COLS.forEach(key => { total[key] += Number(d[key]) || 0; }));
  return total;
}

const NUMBER = new Intl.NumberFormat('en-US');
function sumCells(d) {
  return SUM_COLS.map(key => safeHtml`<td data-col="${key}"><bdi>${NUMBER.format(Number(d[key]) || 0)}</bdi></td>`);
}
/* A group of departments; `adds` names the row that adds them up, when it has one. */
function sumGroup(key, label, rows, adds) {
  return safeHtml`<tbody data-group="${key}">
      <tr class="table-group-row"><th scope="rowgroup" colspan="${SUM_COLS.length + 1}">${label}</th></tr>
      ${rows.map(d => safeHtml`<tr data-dept="${d.department}"><th scope="row"><bdi>${d.department}</bdi></th>${sumCells(d)}</tr>`)}
      ${adds && safeHtml`<tr class="sp-sum-sub" data-subtotal="${key}"><th scope="row">${adds}</th>${sumCells(sumDepartments(rows))}</tr>`}
    </tbody>`;
}

function buildDeptSummaryHtml(summary) {
  const { departments: depts = [], off_timetable: { departments: off = [] } = {} } = summary || {};
  if (!depts.length && !off.length) return '';
  const groups = [
    ['ours', TS.ours, depts.filter(d => LOCAL_DEPTS.has(d.department))],
    ['service', TS.service, depts.filter(d => !LOCAL_DEPTS.has(d.department))],
  ].filter(([, , rows]) => rows.length);
  return safeHtml`<table class="table sp-sum-table">
      <thead><tr><th scope="col"><span>${TS.dept}</span></th>${[TS.sections, TS.courses, TS.seats].map(text => safeHtml`<th scope="col">${text}</th>`)}<th scope="col" title="${TS.hoursTitle}">${TS.hours}</th></tr></thead>
      ${groups.map(([key, label, rows]) => sumGroup(key, label, rows, groups.length > 1 && TS.subtotal))}
      <tbody><tr class="sp-sum-total" data-sum-total><th scope="row">${TS.total}</th>${sumCells(sumDepartments(depts))}</tr></tbody>
      ${off.length > 0 && sumGroup('off', T.offTimetable, off, off.length > 1 && TS.total)}
    </table>`;
}

/* ── KPIs: the section's students, courses, sections and fill; students with
 * no recorded section, and those who left, stated, never pooled ── */
function renderDroppedSlots(electives) {
  const e = electives || {};
  $('spElectiveNote').classList.toggle('d-none', !e.dropped_total);
  $('spElectiveSaid').textContent = e.dropped_total ? T.dropped(e.dropped_total) : '';
  $('spElectiveList').innerHTML = safeHtml`${(e.dropped || []).map(d =>
    safeHtml`<li><bdi>${d.program} ${d.slot}</bdi>: ${T.dropReason[d.reason] || d.reason} (${d.students})</li>`)}`;
}

function renderKpis(data, summary) {
  const s = summary || {};
  $('spKpiStudents').textContent = NUMBER.format(data.student_count || 0);
  $('spKpiCourses').textContent = NUMBER.format(s.total_courses || 0);
  $('spKpiPlaces').textContent = NUMBER.format(s.total_students || 0);
  $('spKpiSections').textContent = NUMBER.format(s.total_sections || 0);
  const off = (s.off_timetable || {}).total_sections || 0;
  $('spKpiOff').textContent = NUMBER.format(off);
  $('spKpiOffTile').classList.toggle('d-none', !off);
  $('spKpiFill').textContent = (s.avg_fill_percent || 0) + '%';
  renderDroppedSlots(data.electives);
  const missing = Number(data.no_section) || 0;
  const left = Number(data.left_students) || 0;
  const note = $('spNoSectionNote');
  note.textContent = [missing && noSectionText(missing), left && leftStudentsText(left)].filter(Boolean).join(' ');
  note.classList.toggle('d-none', !missing && !left);
}

/* ── The plan ──
 * One program, or every student at once: one plan. Several programs: the plan they share (they share
 * their sections, as the timetable builder pools them), and the plan of each under its own tab. */
function renderPlan(data, payload) {
  const many = data.mode === 'multi';
  const plan = (many ? data.combined_plan : data.plan) || [];
  const summary = (many ? data.combined_summary : data.summary) || {};
  const programs = many ? data.programs || [] : [];
  $('spNone').hidden = true;
  $('spResults').classList.remove('d-none');
  $('spResultsScope').innerHTML = planScopeHtml(payload, data);
  $('spResultsScope').hidden = !scopeMoved();
  renderKpis(data, summary);
  $('spTable').tBodies[0].innerHTML = planRowsHtml(plan, { editable: true });
  keepSort($('spTable'));
  applyDeptFilter();
  showPlanLimits();
  const departments = plan.length ? buildDeptSummaryHtml(summary) : '';
  $('spDeptSummary').innerHTML = safeHtml`${departments}`;
  const counted = [...(summary.departments || []), ...(summary.off_timetable?.departments || [])];
  offerTab(DEPARTMENTS_TAB, departments ? new Set(counted.map(d => d.department)).size : 0);
  $('spMultiPrograms').replaceChildren(...programs.map(programBlock));
  $('spMultiPrograms').querySelectorAll('.sp-plan-table').forEach(wireSortOnce);
  offerTab(PROGRAMS_TAB, programs.length);
  $('spExport').disabled = $('spExportRosters').disabled = false;
}

/* One program of several: what it comes to, and behind that its own plan and its departments. */
let _programTables = 0;
function programBlock(prog) {
  const plan = prog.plan || [], summary = prog.summary || {};
  const departments = buildDeptSummaryHtml(summary);
  const block = document.createElement('details');
  block.className = 'list-pane sp-prog';
  block.innerHTML = safeHtml`<summary><h2><bdi>${prog.program}</bdi></h2><span class="sp-prog-count">${countHtml(prog.student_count, 'student')}
      · ${countHtml(summary.total_courses, 'course')}
      · ${countHtml(summary.total_sections, 'section')}</span></summary>
    <div class="table-wrap bleed"><table class="table mobile-cards sp-plan-table" id="spProgram${++_programTables}" role="table"><tbody role="rowgroup">${planRowsHtml(plan)}</tbody></table></div>
    ${departments && safeHtml`<section class="table-wrap bleed" aria-label="${T.departmentsOf(prog.program)}">${departments}</section>`}`;
  block.querySelector('.sp-plan-table').prepend(PLAN_HEAD.cloneNode(true));
  return block;
}

/* ── Generate: the scope form's submit, so Enter in Year, Semester or
 * Program runs it too. Generate is the form's only submit button; the seat
 * limits' Save lives outside the form, so Enter never saves. A plan is for
 * one section: with none chosen, nothing is asked of the server. ── */
async function runGenerate() {
  if ($('spGenerate').disabled) return;   // one Generate at a time
  const payload = getPayload();
  if (!payload.year || !payload.semester) {
    showStatus(T.fillAll, 'err');
    return;
  }
  if (!payload.section) {
    showSectionMessage(T.chooseSection);
    return;
  }
  clearSectionMessage();

  hideStatus();
  working(true);

  try {
    const res = await fetch('/ops/section-planning/generate/', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': CSRF },
      body: JSON.stringify(payload),
    });

    const data = await res.json().catch(() => ({}));

    if (!res.ok || !data.ok) {
      reportRefusal(data, res.status);
      return;
    }

    _lastPayload = payload;
    renderPlan(data, payload);
    if ([LIMITS_TAB, MEETINGS_TAB].includes(openTab())) showTab(COURSES_TAB);
    sayUnseen(T.done);   // the one success channel: no toast as well
    showPlanOnPhone();

  } catch (err) {
    showNoAnswer(err);
  } finally {
    working(false);
  }
}
/* Where the plan stands under its fields, it is brought into view. */
function showPlanOnPhone() {
  if (window.matchMedia?.('(max-width: 768px)').matches) $('spPane').scrollIntoView({ block: 'start' });
}
$('spScopeForm').addEventListener('submit', event => {
  event.preventDefault();   // never a page load: the plan comes back as JSON
  runGenerate();
});

/* A refusal in the page's words: about the section, at the Section control. */
function reportRefusal(data, status) {
  if (data && SECTION_ERRORS.has(data.code)) showSectionMessage(requestError(data, status));
  else showStatus(requestError(data, status), 'err');
}

/* The file name the server gave the download (it names the section), else
 * one made the same way from the export's own stem. */
function downloadName(res, payload, stem) {
  const header = (res.headers && typeof res.headers.get === 'function' && res.headers.get('Content-Disposition')) || '';
  const encoded = /filename\*\s*=\s*UTF-8''([^;]+)/i.exec(header);
  if (encoded) {
    try { return decodeURIComponent(encoded[1].trim()); } catch (_) { /* the plain name, then */ }
  }
  const plain = /filename\s*=\s*(?:"([^"]+)"|([^;]+))/i.exec(header);
  const name = plain ? (plain[1] || plain[2] || '').trim() : '';
  return name || `${stem || 'section_plan'}_${payload.year}_${payload.semester}_${payload.section}.xlsx`;
}

/* ── Export: exactly the result on screen (its payload, its section), even
 * if the scope fields or the Section radio changed since. Two files from the
 * one result — the plan, and the students the plan's counts are made of — so
 * both go through here and differ only in their endpoint. ── */
async function runExport(button, { url, stem }) {
  if (!_lastPayload) return;

  const words = button.querySelector('span'), idle = words.textContent;
  button.disabled = true;
  words.textContent = T.exporting;

  try {
    const exportPayload = { ..._lastPayload };
    const deptFilter = ($('spDeptFilter').value || '').trim().toUpperCase();
    if (deptFilter) exportPayload.dept_filter = deptFilter;

    const res = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': CSRF },
      body: JSON.stringify(exportPayload),
    });

    if (!res.ok) {
      const errData = await res.json().catch(() => ({}));
      reportRefusal(errData, res.status);
      return;
    }

    /* Download the blob as .xlsx */
    const blob = await res.blob();
    const objectUrl = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = objectUrl;
    a.download = downloadName(res, exportPayload, stem);
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(objectUrl);

    if (typeof notify !== 'undefined') notify.success(T.exported);

  } catch (err) {
    showNoAnswer(err);
  } finally {
    button.disabled = !_lastPayload;   // Reset may have taken the plan away meanwhile
    words.textContent = idle;
  }
}

/* The plan: a row per course, the sections it needs. */
$('spExport').onclick = () => runExport($('spExport'), {
  url: '/ops/section-planning/export/',
  stem: 'section_plan',
});

/* The students: a row per student per course, the roster behind every count.
 * It names who registers a course, never which numbered section they sit in. */
$('spExportRosters').onclick = () => runExport($('spExportRosters'), {
  url: '/ops/section-planning/export-rosters/',
  stem: 'section_rosters',
});

/* ── Reset: every field above it as the page opens with it, and no plan. The chosen side is a
 * preference, not a draft, so it stays chosen. ── */
const FIELDS = ['spProgram', 'spSemester', 'spYear', 'spCapLocal4', 'spCapLocalOther', 'spCapExternal'];
const AT_FIRST = Object.fromEntries(FIELDS.map(id => [id, $(id).value]));
$('spReset').onclick = () => {
  FIELDS.forEach(id => { $(id).value = AT_FIRST[id]; });
  $('spProgram').value = '';
  showOwnProgrammes();
  hideStatus();
  clearSectionMessage();
  _lastPayload = null;
  $('spNone').hidden = false;
  $('spResults').classList.add('d-none');
  $('spTable').tBodies[0].replaceChildren();
  $('spDeptSummary').replaceChildren();
  $('spMultiPrograms').replaceChildren();
  offerTab(DEPARTMENTS_TAB, 0);
  offerTab(PROGRAMS_TAB, 0);
  $('spDeptFilter').value = '';
  $('spExport').disabled = $('spExportRosters').disabled = true;

  /* Drop drafts (never saved limits), and show the panel for the cleared scope. */
  discardDrafts();
  if (_advState !== 'idle') loadAdvancedCourses();
  /* The same for the weekly meetings: with no programme it asks nothing. */
  discardMeetDrafts();
  if (_meetState !== 'idle') loadMeetingPatterns();
};

/* ── The courses of the plan by the beginning of their codes ("CS", "CS, AI"). The two files take the
 * same codes, so they hold the courses that are on screen. ── */
function applyDeptFilter() {
  const wanted = codesOf($('spDeptFilter').value);
  const rows = [...$('spTable').tBodies[0].querySelectorAll('tr[data-code]')];
  rows.forEach(tr => { tr.hidden = wanted.length > 0 && !wanted.some(code => tr.dataset.code.toUpperCase().startsWith(code)); });
  $('spNoMatch').hidden = !rows.length || rows.some(tr => !tr.hidden);
}
$('spDeptFilter').addEventListener('input', applyDeptFilter);

/* "/" goes to the field that finds a course. */
document.addEventListener('keydown', event => {
  if (event.key !== '/' || event.ctrlKey || event.metaKey || event.altKey || event.defaultPrevented) return;
  if (event.target.closest?.('input, textarea, select, [contenteditable="true"], dialog, .dlg-backdrop')) return;
  const field = findField();
  if (!field.offsetParent) return;
  event.preventDefault();
  field.focus();
});
