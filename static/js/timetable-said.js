/* What the two timetable workspace pages say the same way, in both languages.

   The server answers with English sentences and codes, and stores them so. On
   the Arabic page each is shown in Arabic by its exact text: serverSaid for a
   text of the server, saidName for a name a person typed (a board, a teacher),
   which is never translated. A code stays in Latin letters, set apart by an
   isolate, and saidHtml draws what is set apart in <bdi>. On the English page
   every text goes on as it came. The words of a run's results are here too
   (RESULT_WORDS).

   Loaded before the page's script, after shared-utils.js (safeHtml, pluralAr).
   In the page as window.TimetableSaid. */
(function () {
'use strict';
const IS_AR = (typeof LANGUAGE_CODE === 'string' ? LANGUAGE_CODE : document.documentElement.lang) === 'ar';
const COMMA = IS_AR ? '، ' : ', ';

/* A code or a time among Arabic words: its own direction, whatever stands beside it. */
const ltrIsolate = text => `${String.fromCharCode(0x2066)}${text}${String.fromCharCode(0x2069)}`;
/* The room as the page says it. A class without one is stored with the placer's mark UNASSIGNED (or with
   nothing): the Arabic page says so in words, the English one shows what is stored. */
const roomSaid = room => (IS_AR && String(room || '').trim().toUpperCase() === 'UNASSIGNED' ? 'بلا قاعة' : room);
/* A board the system named ("Term 4", timetable_generate.py) in the page's
   language, as the graph page has it; a name a person typed stays as they typed it. */
function boardName(label) {
  return IS_AR ? String(label ?? '').replace(/^Term (\d+)$/, 'المستوى $1') : label;
}
/* The programme a student is in; one without any is stored as UNKNOWN. */
const planSaid = plan => (IS_AR && plan === 'UNKNOWN' ? 'بلا برنامج' : plan);
/* An answer for a window both workspace pages share, which shows the boards'
   names as it gets them. */
function withBoardNames(answer) {
  return IS_AR && answer ? JSON.parse(JSON.stringify(answer), (key, value) => (key === 'board_label' ? boardName(value) : value)) : answer;
}
/* Which way a timetable's name runs in its list. One longer than its place is cut at its end,
   whichever way it runs; words of both languages are read as the page is. */
const nameDir = name => (/[a-z]/i.test(name) && /[\u0600-\u06FF]/.test(name) ? '' : 'auto');
/* A name a person typed (a board, a teacher, a scenario) inside a sentence stays as it was
   typed, also one that is a word of the server's own, such as a board called F. */
function saidName(name) {
  if (!IS_AR) return name;
  const own = boardName(name);
  return !own || /[\u0600-\u06FF]/.test(own) ? own : ltrIsolate(own);
}
/* A day (a stored class may be on one the tables have no column for), and a time. */
const DAYS_AR = { SUN: 'الأحد', MON: 'الاثنين', TUE: 'الثلاثاء', WED: 'الأربعاء', THU: 'الخميس', FRI: 'الجمعة', SAT: 'السبت' };
const saidDay = day => (IS_AR && DAYS_AR[day]) || day;
const saidAt = (day, start) => `${saidDay(day)} ${repairCode(start)}`;
const saidWhen = (day, start, end) => (IS_AR ? `${saidDay(day)} ${ltrIsolate(`${start}–${end}`)}` : `${day} ${start}-${end}`);
const secondsSaid = n => (IS_AR ? `${n} ث` : `${n}s`);
/* The credit hours of a course; the English pages shorten them each in its own way. */
const creditsSaid = (n, english = 'h') => (IS_AR
  ? pluralAr(n, { one: 'ساعة واحدة', two: 'ساعتان', few: '{n} ساعات', many: '{n} ساعة', other: '{n} ساعة' }) : `${n}${english}`);
/* A number with its word: in Arabic the number follows, so none takes a wrong plural. */
const repairCount = (arabic, english) => (IS_AR ? n => `${arabic}: ${n}` : english);
function repairModeLabel(mode) {
  const labels = {
    conservative: IS_AR ? 'متحفظ' : 'Conservative',
    balanced: IS_AR ? 'متوازن' : 'Balanced',
    simulation: IS_AR ? 'محاكاة' : 'Simulation',
  };
  return labels[String(mode || '').toLowerCase()] || labels.conservative;
}

/* What the server says to the repair panel, on the Arabic page: its codes and its
   sentences, each by its exact text. They stay English in the server and in
   what it stores (core/services/timetable_repair.py and the services it asks);
   tests/test_timetable_repair_arabic.py collects them there and fails when one
   has no Arabic here. */
const REPAIR_SAID_AR = {
  // States
  safe: 'آمن', caution: 'يحتاج إلى مراجعة', blocked: 'موقوف', fresh: 'حديث', stale: 'قديم', not_applicable: 'لا ينطبق', ready: 'جاهز',
  passed: 'ناجح', failed: 'فشل', informational: 'للعلم', pending: 'قيد الانتظار', running: 'قيد التنفيذ', completed: 'مكتمل', cancelled: 'أُلغي',
  approved: 'تم الاعتماد', rejected: 'مرفوض', applied: 'تم التطبيق', rolled_back: 'تم الاسترجاع', skipped: 'متروك', Skipped: 'متروك', SKIPPED: 'متروك',
  draft: 'مسودة', building: 'قيد البناء', empty: 'لا إصلاحات جاهزة',
  // The solver's answer
  optimal: 'الحل الأمثل', feasible: 'حل ممكن', infeasible: 'لا حل', model_invalid: 'مسألة غير صالحة', unknown: 'غير معروف', not_solved: 'لم يُحل',
  'Not solved': 'لم يُحل', solver_unavailable: 'المحرك غير متاح', data_unavailable: 'لا بيانات كافية', data_invalid: 'بيانات غير صالحة',
  too_large: 'أكبر من حد الحساب', budget_exhausted: 'انتهى الوقت', candidate_solver_error: 'خطأ في الحساب', candidate_worker_error: 'خطأ في الحساب',
  not_run_readonly_phase: 'لم يُحسب', not_run: 'لم يُحسب', rejected_before_solver: 'مرفوض قبل الحساب',
  // How it was found
  min_cost_flow: 'التدفق الأقل كلفة', profile_pattern_cp_sat: `أنماط الطلاب (${ltrIsolate('CP-SAT')})`,
  large_neighbourhood_cp_sat: `بحث محدود (${ltrIsolate('LNS')})`, student_level_cp_sat: `لكل طالب وحده (${ltrIsolate('CP-SAT')})`,
  not_tested: 'لم يُختبر', solver: 'المحرك', 'solver hint': 'تلميح للمحرك',
  current_assignment_cp_sat_hint: 'تلميحات من الشعب الحالية', profile_current_pattern_cp_sat_hint: 'تلميحات من أنماط الطلاب الحالية',
  hint_api_unavailable_or_rejected: 'المحرك لا يقبل التلميحات', profile_solver_used: 'استُخدم الحساب بالأنماط',
  not_simple_one_course_case: 'ليست حالة بسيطة بمقرر واحد', single_course_capacity_min_cost_flow: 'مقاعد مقرر واحد',
  'simple one-course cases only': 'للحالات البسيطة بمقرر واحد فقط', not_applicable_to_selected_solver: 'لا ينطبق على الطريقة المستخدمة',
  min_cost_flow_used: 'استُخدم التدفق الأقل كلفة', not_needed: 'لم يُحتج إليه', 'not needed': 'لم يُحتج إليه',
  no_feasible_bounded_neighbourhood: 'لا حل في المجموعات التي جُرّبت', in_memory_then_audited_bulk_persist: 'حساب ثم حفظ النتائج دفعة واحدة',
  target_course_direct: 'طلاب المقرر المطلوب', capacity_pressure: 'الشعب شبه الممتلئة', target_conflict_frontier: 'المتعارضون مع المقرر المطلوب',
  multi_course_frontier: 'طلاب عدة مقررات', whole_component_capped: 'أكبر مجموعة مسموح بها', blocked_only: 'الطلاب العالقون وحدهم',
  'blocked students plus students currently occupying the target course': 'الطلاب العالقون ومن يدرسون المقرر المطلوب الآن',
  'students occupying target-course sections with limited remaining capacity': 'طلاب شعب المقرر المطلوب التي قلّت مقاعدها',
  'students in sections that overlap candidate target-course options': 'طلاب الشعب التي تتعارض مع شعب المقرر المطلوب',
  'multi-course students most likely to participate in a cascade': 'طلاب عدة مقررات، وهم الأقرب إلى التغيير بالتتابع',
  'largest bounded component allowed by interactive limits': 'أكبر مجموعة تسمح بها حدود الحساب',
  'blocked students only; no existing student movement': 'الطلاب العالقون وحدهم، بلا نقل لأي طالب مسجل',
  'incumbent changed students plus blocked target-course demand': 'من غيّرهم أفضل حل حتى الآن والطلاب العالقون',
  'incumbent changed students plus current target-course occupants': 'من غيّرهم أفضل حل حتى الآن ومن يدرسون المقرر المطلوب الآن',
  current_section_missing_from_options: 'شعبة حالية ليست بين الخيارات', variable_limit_exceeded: 'تجاوز حد المتغيرات',
  fixed_occupancy_exceeds_capacity: 'الطلاب الثابتون أكثر من المقاعد', conflict_edge_limit_exceeded: 'تجاوز حد التعارضات',
  current_assignment_variable_missing: 'شعبة حالية غير موجودة في الحساب', solver_status_not_feasible: 'لم يجد المحرك حلاً',
  // Its goals, in order, and the criteria of the rank
  min: 'الأقل أفضل', max: 'الأكثر أفضل', ranking: 'الترتيب', exact_repair_lexicographic: 'ترتيب بالإصلاح الدقيق', preview_fallback_lexicographic: 'ترتيب بالأثر المتوقع',
  maximize_blocked_recovery: 'أكبر عدد من الطلاب الذين لم يعودوا عالقين', maximize_requested_course_recovery: 'تسجيل أكبر عدد من المقررات المطلوبة', minimize_moved_students: 'نقل أقل عدد من الطلاب',
  minimize_section_changes: 'أقل تغيير في الشعب', minimize_timetable_quality_penalty: 'أقل نقص في جودة الجدول', protect_existing: 'مقررات مسجلة تُفقد', minimize_unresolved: 'طلاب ما زالوا عالقين',
  recover_blocked: 'طلاب لم يعودوا عالقين', recover_requested_courses: 'مقررات مطلوبة تحققت', minimize_quality_penalty: 'نقص جودة الجدول',
  minimize_unresolved_students_delta: 'تغيّر عدد الطلاب العالقين', minimize_unresolved_courses_delta: 'تغيّر عدد الطلبات العالقة',
  maximize_newly_unblocked_students: 'طلاب لم يعودوا عالقين', maximize_improved_students: 'طلاب يتحسّن وضعهم', avoid_worsened_students: 'طلاب يسوء وضعهم',
  avoid_newly_blocked: 'طلاب يصبحون عالقين', avoid_clash_increase: 'تعارضات زائدة', quick_critical: 'التعارضات الحرجة', quick_warning: 'التحذيرات', quick_impact: 'مقدار الأثر',
  'Keeps existing registrations protected and leaves no blocked students unresolved.': 'يحفظ التسجيل الحالي كله، ولا يبقى طالب عالقاً.',
  'Requires no existing-student section movement.': 'لا ينقل أي طالب مسجل إلى شعبة أخرى.',
  'Best lexicographic balance of protection, recovery and disruption.': 'أفضل موازنة بين حفظ التسجيل وتقليل الطلاب العالقين وقلة التغيير.',
  'Rejected before solver by hard feasibility checks.': 'مرفوض قبل الحساب لمخالفته القيود الأساسية.',
  'Student repair solver did not produce an applicable solution.': 'لم يجد الحساب حلاً يمكن تطبيقه.',
  'Ranked by preview impact because no exact solved repair metrics were available.': 'رُتّب بالأثر المتوقع لعدم وجود نتيجة دقيقة.',
  // A student's change, and the requests
  unchanged: 'بلا تغيير', moved_section: 'نقل إلى شعبة أخرى', newly_registered: 'تسجيل جديد', unresolved: 'ما زال عالقاً', lost_course: 'مقرر يُفقد', locked: 'مقفل',
  explicit_request: 'طلب مُدخل', explicit_student_id: 'رقم مُدخل', scenario_course_demand: 'طلبات الجدول', split_repair_panel: 'لوحة الإصلاح',
  manual_repair_panel: 'أُدخل في لوحة الإصلاح', manual_request: 'طلب مُدخل يدوياً', manual_blocked_student_list: 'قائمة مُدخلة يدوياً', scenario_request_rows_target_course: 'طلب المقرر في الجدول',
  normal: 'عادي', manual_approval: 'تلزمه موافقة', special_case: 'حالة خاصة', cannot_move: 'لا يُنقل', graduating: 'متوقع تخرجه', fixed: 'ثابت', priority_minimise_disruption: 'أقل تغيير ممكن',
  // Why an option cannot be approved, or needs care
  UNKNOWN: 'سبب غير معروف', REPAIR_SIMULATION_ONLY: 'محاكاة فقط', REPAIR_CANDIDATE_NOT_FEASIBLE: 'غير ممكن', REPAIR_CANDIDATE_NOT_SOLVED: 'لم يُحل',
  REPAIR_CANDIDATE_NOT_TESTED: 'لم يُختبر (انتهى الوقت)', REPAIR_MOVES_ANOTHER_SECTION: 'ينقل شعبة أخرى أيضاً', REPAIR_PARTNER_NOT_FULLY_CHECKED: 'الشعبة الأخرى لم تُفحص كاملة',
  REPAIR_EXISTING_LOSS_BLOCKED: 'مقررات مسجلة تُفقد', REPAIR_NO_STUDENT_CHANGES: 'لا تغيير لأي طالب', REPAIR_ALREADY_APPLIED: 'سبق تطبيقه', REPAIR_ALREADY_ROLLED_BACK: 'سبق استرجاعه',
  REPAIR_UNRESOLVED_REMAIN: 'يبقى طلاب عالقون', REPAIR_MOVES_EXISTING_STUDENTS: 'ينقل طلاباً مسجلين', REPAIR_MULTI_COURSE_CASCADE: 'يغيّر عدة مقررات بالتتابع', REPAIR_RUN_STALE: 'التحليل قديم',
  REPAIR_RUN_NOT_COMPLETED: 'التحليل لم يكتمل', REPAIR_RUN_FINGERPRINT_MISSING: 'لا بصمة للتحليل', REPAIR_RUN_FINGERPRINT_ERROR: 'تعذّر حساب البصمة', REPAIR_CANDIDATE_STALE: 'الخيار قديم',
  REPAIR_STALE_PLACEMENT: 'تغيّر موعد الشعبة', REPAIR_TARGET_PLACEMENT_MISSING: 'اللقاء غير موجود', REPAIR_SNAPSHOT_INCOMPLETE: 'الموعد السابق غير محفوظ',
  REPAIR_STALE_STUDENT_ASSIGNMENT: 'تغيّرت شعبة طالب', REPAIR_CHANGE_INVALID: 'تغيير غير صالح', REPAIR_ROLLBACK_STALE_PLACEMENT: 'تغيّر موعد الشعبة بعد الإصلاح',
  REPAIR_ROLLBACK_STALE_STUDENT_ASSIGNMENT: 'تغيّرت شعبة طالب بعد الإصلاح', REPAIR_ROLLBACK_CHANGE_INVALID: 'تغيير لا يمكن استرجاعه', SCENARIO_PUBLISHED: 'الجدول منشور',
  REPAIR_BASELINE_UNAVAILABLE: 'الشعب الحالية غير متاحة', REPAIR_NOT_APPROVED: 'غير معتمد', REPAIR_CANDIDATE_NOT_FOUND: 'الخيار غير موجود',
  REPAIR_GLOBAL_PLAN_INVALID_OPPORTUNITY: 'لا خيار للإصلاح', REPAIR_GLOBAL_PLAN_TRIAL_TIME: 'انتهى وقت التجربة', REPAIR_GLOBAL_PLAN_TRIAL_ERROR: 'خطأ أثناء التجربة',
  DESTINATION_ROOM_OVERLAP: 'القاعة لإصلاح آخر في الخطة',
  'Simulation runs are analysis-only.': 'المحاكاة للتحليل فقط.',
  "The run's time budget ran out before this candidate was tested.": 'انتهى وقت التحليل قبل اختبار هذا الخيار.',
  'Only feasible candidates can be approved.': 'لا يُعتمد إلا خيار ممكن.',
  'The student repair solver did not produce an applicable solution.': 'لم يجد الحساب حلاً يمكن تطبيقه.',
  'The candidate would lose existing registrations.': 'يفقد بعض الطلاب بهذا الخيار مقررات مسجلة.',
  'No audited student changes are available to apply.': 'لا يوجد تغيير لأي طالب يمكن تطبيقه.',
  'This candidate has already been applied.': 'سبق تطبيق هذا الخيار.',
  'This candidate was already rolled back.': 'سبق استرجاع هذا الخيار.',
  'Some blocked students remain unresolved.': 'يبقى بعض الطلاب عالقين.',
  'Existing students will be moved between sections.': 'يُنقل طلاب مسجلون بين الشعب.',
  'The solution requires a multi-course cascade.': 'يحتاج الحل إلى تغيير عدة مقررات بالتتابع.',
  'the other section': 'الشعبة الأخرى', 'another section': 'شعبة أخرى',
  // The checks before approve and apply
  target_placement_snapshot: 'موعد الشعبة', hard_feasibility: 'القيود الأساسية', student_assignments: 'شعب الطلاب', candidate_is_not_actionable: 'لا يمكن اعتماد هذا الخيار',
  'Scoped placement snapshot still matches the analysis snapshot.': 'لم يتغير موعد الشعبة منذ التحليل.',
  'Room, instructor, lock and timetable feasibility still pass for the selected scope.': 'القاعة والمدرس والأقفال والجدول ما زالت تسمح بالنقل.',
  'Current student assignments still match the audited proposal.': 'لم تتغير شعب الطلاب منذ التحليل.',
  'Candidate is no longer feasible; run a fresh analysis': 'لم يعد هذا الخيار ممكناً؛ أجرِ تحليلاً جديداً',
  'Target placement changed after analysis; run a fresh repair analysis': 'تغيّر موعد الشعبة بعد التحليل؛ أجرِ تحليلاً جديداً',
  'One or more scoped placements no longer exist': 'لم يعد أحد اللقاءات المنقولة موجوداً',
  'Target placement no longer exists': 'لم يعد اللقاء موجوداً',
  'Repair run has no target placement': 'لا لقاء محدد لهذا التحليل',
  'Before snapshot does not contain the target placement': 'الموعد السابق للشعبة غير محفوظ',
  'Candidate includes lost-course changes and cannot be applied': 'يفقد بعض الطلاب بهذا الخيار مقررات، فلا يمكن تطبيقه',
  'The seating this repair was worked out from is no longer on the board; run a fresh repair analysis': 'تغيّر توزيع الطلاب الذي حُسب عليه الإصلاح؛ أجرِ تحليلاً جديداً',
  'Student assignment changed after analysis; run a fresh repair analysis': 'تغيّرت شعبة طالب بعد التحليل؛ أجرِ تحليلاً جديداً',
  'Destination assignment already exists for a proposed move': 'أحد الطلاب مسجل من قبل في الشعبة التي يُنقل إليها',
  'Student already has this course after analysis; run a fresh repair analysis': 'سُجّل المقرر لأحد الطلاب بعد التحليل؛ أجرِ تحليلاً جديداً',
  'Existing-course change is missing a before section': 'تغيير بلا شعبة سابقة',
  'Moved-section change is missing an after section': 'نقل بلا شعبة جديدة',
  'New registration change is missing an after section': 'تسجيل جديد بلا شعبة',
  // The checks before a rollback
  scenario_mutable: 'الجدول قابل للتعديل', target_placement_applied: 'موعد الشعبة بعد الإصلاح', before_snapshot_available: 'الموعد السابق محفوظ', repair_owned_assignments: 'تغييرات الإصلاح',
  no_applied_repair_candidate: 'لا إصلاح مطبَّق',
  'Cannot rollback a published scenario': 'لا يمكن الاسترجاع في جدول منشور',
  'Scenario is still mutable.': 'ما زال الجدول قابلاً للتعديل.',
  'Scoped placements still match the applied repair candidate.': 'ما زالت الشعبة في الموعد الذي وضعها فيه الإصلاح.',
  'Original placement snapshots are available for rollback.': 'الموعد السابق محفوظ ويمكن استرجاعه.',
  'Scoped placement changed after repair was applied; manual review is required': 'تغيّر موعد الشعبة بعد تطبيق الإصلاح؛ تلزم مراجعة يدوية',
  'Rollback change is missing an applied section': 'تغيير بلا شعبة مطبَّقة',
  'Rollback move is missing a before or after section': 'نقل بلا شعبة سابقة أو جديدة',
  'Applied student assignment is missing; manual review is required': 'لم تعد موجودة شعبة طالب وضعها الإصلاح؛ تلزم مراجعة يدوية',
  'Applied student assignment was modified after repair; manual review is required': 'غُيّرت شعبة طالب بعد أن وضعها الإصلاح؛ تلزم مراجعة يدوية',
  'Rollback destination already exists; manual review is required': 'الطالب مسجل من قبل في الشعبة السابقة؛ تلزم مراجعة يدوية',
  'Repair-owned student assignment changes are still rollback-safe.': 'ما زال استرجاع تغييرات الإصلاح آمناً.',
  // Whether the analysis still holds
  analysis_completed: 'اكتمال التحليل', scenario_fingerprint: 'بيانات الجدول', repair_lifecycle: 'حالة الإصلاح',
  'Repair analysis completed successfully.': 'اكتمل التحليل بنجاح.',
  'Only completed repair analyses can be trusted for approval.': 'لا يُعتمد إلا على تحليل مكتمل.',
  'No analysis fingerprint was stored for this repair run.': 'لم تُحفظ بصمة لهذا التحليل.',
  'Run a fresh analysis so the recommendation can be tied to a scenario fingerprint.': 'أجرِ تحليلاً جديداً لتُحفظ معه بصمة الجدول.',
  'Current scenario fingerprint could not be calculated.': 'تعذّر حساب بصمة الجدول الحالي.',
  'Run a fresh analysis; current scenario fingerprint could not be calculated.': 'أجرِ تحليلاً جديداً؛ تعذّر حساب بصمة الجدول الحالي.',
  'Current timetable, assignments, rooms and eligibility inputs match the analysis snapshot.': 'الجدول وشعب الطلاب والقاعات والأهلية كما كانت عند التحليل.',
  'Current timetable, assignments, rooms or eligibility inputs changed after the analysis.': 'تغيّر الجدول أو شعب الطلاب أو القاعات أو الأهلية بعد التحليل.',
  'Current scenario state changed after this analysis; run a fresh repair analysis before approval.': 'تغيّر الجدول بعد هذا التحليل؛ أجرِ تحليلاً جديداً قبل الاعتماد.',
  'No applied or rolled-back repair blocks this analysis from being reviewed.': 'لا يمنع مراجعةَ هذا التحليل إصلاحٌ مطبَّق ولا مسترجَع.',
  'The repair candidate has already been applied; use rollback readiness for the operational state.': 'سبق تطبيق الإصلاح؛ انظر جاهزية الاسترجاع لمعرفة وضعه الآن.',
  'The applied repair has been rolled back; run a fresh analysis for new recommendations.': 'استُرجع ما قبل الإصلاح؛ أجرِ تحليلاً جديداً للحصول على خيارات جديدة.',
  'Run a fresh repair analysis before trusting or applying this recommendation.': 'أجرِ تحليلاً جديداً قبل اعتماد هذا الخيار أو تطبيقه.',
  'This repair run still matches the current scenario inputs.': 'ما زال هذا التحليل مطابقاً للجدول الحالي.',
  // The timeline
  repair_analysis_started: 'بدأ التحليل', repair_analysis_completed: 'اكتمل التحليل', repair_analysis_failed: 'فشل التحليل', 'Analysis failed': 'فشل التحليل',
  repair_candidate_approved: 'اعتُمد خيار', repair_candidate_applied: 'طُبّق خيار', repair_candidate_rolled_back: 'استُرجع ما قبل الخيار',
  repair_candidate_student_solver_completed: 'حُسب خيار', repair_candidate_student_solver_not_solved: 'خيار لم يُحل',
  repair_evaluator_baseline_materialized: 'حُفظت شعب الطلاب الحالية', repair_partner_moves_dropped: 'تُركت خيارات تنقل شعبتين',
  repair_approval_pending: 'الاعتماد: قيد الانتظار', repair_approval_approved: 'الاعتماد: تم', repair_approval_rejected: 'الاعتماد: مرفوض',
  repair_approval_applied: 'الاعتماد: تم التطبيق', repair_approval_rolled_back: 'الاعتماد: تم الاسترجاع',
  'Not tested: the time budget ran out first': 'لم يُختبر: انتهى الوقت قبله',
  'Read-only analysis created. Applying changes is disabled in this phase.': 'أُنشئ تحليل للقراءة فقط. التطبيق غير متاح في هذه المرحلة.',
  'Superseded by another approved repair candidate.': 'حلّ محله خيار آخر معتمد.',
  'Candidate approved for controlled repair application.': 'اعتُمد الخيار للتطبيق.',
  'Repair candidate applied.': 'طُبّق الخيار.', 'Repair candidate rolled back.': 'استُرجع ما قبل الخيار.',
  'Approved from split workspace repair panel': 'اعتُمد من لوحة الإصلاح', 'Approved from direct slot optimisation click': 'اعتُمد من الخانة مباشرة',
  'Approved from split workspace global repair plan.': 'اعتُمد ضمن خطة الإصلاح.',
  // Why the solver gave nothing
  'OR-Tools CP-SAT is not installed': 'محرك الحساب غير مثبّت على الخادم',
  'No affected students were available for exact repair': 'لا طلاب يشملهم الإصلاح الدقيق',
  'No exact StudentTermSection rows or whole-scenario evaluator assignment baseline exist for this scenario': 'لا توجد شعب محددة للطلاب في هذا الجدول',
  'Duplicate current section assignments exist for at least one student/course': 'لطالب واحد على الأقل شعبتان في المقرر نفسه',
  'Current section assignments were not available as solver options': 'شعب الطلاب الحالية ليست بين خيارات الحساب',
  'Affected component exceeded the interactive solver variable limit': 'الطلاب المتأثرون أكثر من حد الحساب',
  'Affected component exceeded the interactive conflict-edge limit': 'التعارضات أكثر من حد الحساب',
  'Current assignment variable was not created': 'شعبة حالية غير موجودة في الحساب',
  'Not tested: the time budget ran out before this candidate was checked': 'لم يُختبر: انتهى الوقت قبل فحص هذا الخيار',
  // Why a student stays blocked, and why a section does not suit a student
  NO_ELIGIBLE_TARGET_SECTION: 'لا شعبة مناسبة', NO_TARGET_SECTION_OPTIONS: 'لا شعب للمقرر', NO_CAPACITY_AFTER_REPAIR: 'لا مقاعد بعد الإصلاح',
  TIMETABLE_CLASH_WITH_PROTECTED_COURSES: 'تعارض مع مقررات محمية', CAPACITY_OR_TIMETABLE_BLOCKED: 'لا مقاعد أو تعارض', CONSERVATIVE_SOLVER_NOT_SELECTED: 'لم يشمله أفضل حل',
  'No target section satisfies eligibility and protection rules': 'لا توجد شعبة تحقق شروط الأهلية والحماية',
  'No target course sections were available in the affected component': 'لا توجد شعب للمقرر المطلوب بين الشعب المتأثرة',
  'All eligible target sections are full after protecting existing registrations': 'كل الشعب المناسبة ممتلئة بعد حفظ التسجيل الحالي',
  "Every eligible target section clashes with the student's protected courses": 'كل الشعب المناسبة تتعارض مع مقررات الطالب المحمية',
  'Eligible target sections are blocked by capacity or timetable clashes': 'الشعب المناسبة ممتلئة أو متعارضة',
  'The conservative solver could not include this student at the optimum': 'لم يتسع أفضل حل لهذا الطالب',
  PROTECTED_STUDENT: 'طالب محمي', PROTECTED_ASSIGNMENT: 'تسجيل محمي', LOCKED_SECTION: 'شعبة مقفلة', CLOSED_SECTION: 'شعبة مغلقة', UNPLACED_SECTION: 'شعبة بلا موعد',
  PROGRAM_MISMATCH: 'برنامج آخر', SECTION_GENDER_MISMATCH: 'شعبة الشطر الآخر', COHORT_TERM_MISMATCH: 'مستوى آخر', MANUAL_COHORT_RESTRICTION: 'شعبة لدفعة محددة', CAMPUS_MISMATCH: 'مقر آخر',
  INSTRUCTOR_CONFLICT: 'تعارض المدرس', ONLINE_SECTION_HAS_PHYSICAL_ROOM: 'شعبة عن بُعد لها قاعة', PHYSICAL_ROOM_REQUIRED: 'تلزمها قاعة', ROOM_INVENTORY_MISSING: 'قاعة غير مسجلة',
  ROOM_SECTION_MISMATCH: 'قاعة الشطر الآخر', ROOM_TYPE_MISMATCH: 'نوع القاعة غير مناسب', ROOM_CAPACITY_MISMATCH: 'القاعة أصغر من الشعبة', ROOM_DEPARTMENT_MISMATCH: 'قاعة قسم آخر',
  COURSE_ALREADY_TAKEN_OR_STUDYING: 'مقرر منجز أو قيد الدراسة', MISSING_PREREQUISITES: 'متطلبات سابقة ناقصة',
  // Why an option was refused before the solver
  TARGET_PLACEMENT_LOCKED: 'اللقاء مقفل', TIME_OR_INSTRUCTOR_CONFLICT: 'تعارض في الوقت أو المدرس', INSTRUCTOR_UNAVAILABLE: 'المدرس غير متاح', NO_POLICY_CLEAN_ROOM: 'لا قاعة متاحة',
  MOVE_SCOPE_INVALID_DAY: 'يوم غير صالح', MOVE_SCOPE_SOURCE_DAY_INVALID: 'اليوم الحالي غير صالح', MOVE_SCOPE_COMPANION_OUT_OF_WEEK: 'لقاء خارج أيام الأسبوع',
  MOVE_SCOPE_COMPANION_TIME_INVALID: 'لقاء خارج أوقات اليوم', MOVE_SCOPE_PLACEMENT_MISSING: 'لقاء غير موجود', MOVE_SCOPE_SELF_OVERLAP: 'لقاءات الشعبة تتعارض', H15_OVERLAP_EFFECT: 'تعارض يصبح حرجاً',
  PARTNER_SECTION_EXTERNAL: 'الشعبة الأخرى مشتركة', PARTNER_SECTION_ON_ANOTHER_BOARD: 'الشعبة الأخرى على لوحة أخرى', COURSE_SECTION_PATTERN_REQUIRED: 'يلزم النمط الأسبوعي الكامل',
  'Target placement is locked': 'اللقاء مقفل',
  "The section's instructor cannot teach at this time": 'مدرس الشعبة غير متاح في هذا الوقت',
  'No clean room is available': 'لا توجد قاعة متاحة بلا تعارض',
  'Move scope cannot map the selected session to the target day': 'لا يمكن نقل اللقاء المحدد إلى هذا اليوم',
  'A session in this move scope has an invalid current day': 'أحد اللقاءات المنقولة في يوم غير صالح',
  'A scoped companion session would move outside the teaching week': 'يقع أحد اللقاءات المنقولة خارج أيام الدراسة',
  'A scoped companion session would move outside a valid day time': 'يقع أحد اللقاءات المنقولة خارج أوقات الدراسة',
  'A scoped placement no longer exists': 'لم يعد أحد اللقاءات المنقولة موجوداً',
  'The scoped section sessions would overlap each other': 'تتعارض لقاءات الشعبة المنقولة فيما بينها',
  'The other section is now shared with another scenario': 'أصبحت الشعبة الأخرى مشتركة مع جدول آخر',
  'The other section is now placed on another board too': 'أصبحت الشعبة الأخرى موضوعة على لوحة أخرى أيضاً',
  'ENG101/ENG102 require four continuous 180-minute meetings on SUN, MON, WED, THU, all 09:00–12:00 or all 13:00–16:00. Switch the complete section pattern.':
    `يحتاج ${ltrIsolate('ENG101')} و${ltrIsolate('ENG102')} إلى أربعة لقاءات مدة كل منها 180 دقيقة، أيام الأحد والاثنين والأربعاء والخميس، كلها ${ltrIsolate('09:00–12:00')} أو كلها ${ltrIsolate('13:00–16:00')}. غيّر نمط الشعبة كاملاً.`,
  'A complete English section needs exactly four meetings per board.': 'تحتاج شعبة الإنجليزية الكاملة إلى أربعة لقاءات في اللوحة.',
  'The complete English pattern intersects a blocked teaching interval.': 'يقع نمط الإنجليزية الكامل في وقت محجوب.',
  // What the whole-board plan leaves out, and why it is not built
  'Global plan opportunity has no repair candidate': 'لا يوجد خيار لهذا الإصلاح',
  'Candidate destination overlaps another selected global-plan room/time.': 'يتعارض موعد هذا الخيار أو قاعته مع إصلاح آخر في الخطة.',
  'Not tried with the items before it in time; build a new plan once this one is applied.': 'انتهى الوقت قبل تجربته مع البنود السابقة؛ ابنِ خطة جديدة بعد تطبيق هذه.',
  'Simulation repair runs are analysis-only and cannot be approved or applied': 'المحاكاة للتحليل فقط، فلا تُعتمد ولا تُطبَّق',
  "The run's time budget ran out before this candidate was tested": 'انتهى وقت التحليل قبل اختبار هذا الخيار',
  'Only feasible solved candidates can be approved or applied': 'لا يُعتمد ولا يُطبَّق إلا خيار له حل',
  'Candidate has no exact solved student repair proposal': 'لا حل دقيق لهذا الخيار',
  'Candidate would lose existing registrations and cannot be applied': 'يفقد بعض الطلاب بهذا الخيار مقررات مسجلة، فلا يمكن تطبيقه',
  'Candidate has no audited student changes to apply': 'لا يوجد في هذا الخيار تغيير لأي طالب',
  'Cannot modify a published scenario': 'لا يمكن تعديل جدول منشور',
  'This repair run has already been applied': 'سبق تطبيق هذا الإصلاح',
  'Candidate must be approved before it can be applied': 'لا يُطبَّق الخيار قبل اعتماده',
  'Cannot materialize evaluator assignment baseline without scenario demand students': 'لا طلبات للطلاب في هذا الجدول',
  'Current evaluator assignment baseline is unavailable for apply': 'شعب الطلاب الحالية غير متاحة للتطبيق',
  'Repair candidate not found': 'الخيار غير موجود',
  'Scenario not found': 'الجدول غير موجود', 'Global repair plan not found': 'خطة الإصلاح غير موجودة', 'Invalid global repair plan payload': 'طلب بناء الخطة غير صالح',
  'scenario_id is required': 'لم يُحدد الجدول', 'course_keys must be an array': 'قائمة المقررات غير صالحة', 'limits must be an object': 'حدود الحساب غير صالحة',
  'Your roles do not include this.': 'لا تشمل أدوارك هذا الإجراء.', 'General Advisor access required': 'يلزم دور المرشد العام',
};

/* Its sentences with a number, a code or a name in them. */
const REPAIR_SAID_PATTERNS_AR = [
  [/^(\d+) critical timetable issue\(s\)$/, n => `مشكلات حرجة في الجدول: ${n}`],
  [/^The move leaves (\d+) students who need both courses no clash-free pair of sections, so an overlap it does not touch becomes critical$/,
    n => `بعد النقل لا تبقى شعبتان بلا تعارض لطلاب يحتاجون إلى المقررين معاً (عددهم ${n})، فيصبح تعارض لم يمسه النقل حرجاً`],
  [/^Not approvable: (.+)\.$/, gap => `لا يمكن اعتماده: ${repairSaid(gap)}.`],
  [/^This two-section move cannot be approved: (.+)$/, gap => `لا يمكن اعتماد نقل الشعبتين: ${repairSaid(gap)}`],
  [/^the search has no record that it saw (.+)$/, section => `لا يُعرف هل شمل الحساب ${repairSaid(section)}`],
  [/^(.+) has more students than the search could check$/, section => `طلاب ${repairSaid(section)} أكثر مما يتسع له الحساب`],
  [/^the search had to leave students out to check (.+) too$/, section => `ترك الحساب بعض الطلاب ليشمل ${repairSaid(section)}`],
  [/^It also moves (.+): both move together\.$/, section => `ينقل ${repairSaid(section)} أيضاً، وتُنقل الشعبتان معاً.`],
  [/^Repair analysis status is (\w+)\.$/, state => `حالة التحليل: ${repairSaid(state)}.`],
  [/^Repair lifecycle is already (\w+)\.$/, state => `حالة الإصلاح: ${repairSaid(state)}.`],
  [/^Approval status: (\w*)$/, state => `حالة الاعتماد: ${repairSaid(state)}`],
  [/^(\S+) (\S*); recovered (\d+), requested (\d+), moved (\d+)$/, (how, state, recovered, requested, moved) => (
    `${repairSaid(how)}، ${repairSaid(state)}؛ لم يعودوا عالقين: ${recovered}، مقررات مطلوبة تحققت: ${requested}، طلاب يُنقلون: ${moved}`)],
  [/^(\d+) feasible \/ (\d+) candidates$/, (some, all) => `خيارات ممكنة: ${some} من ${all}`],
  [/^(\d+) feasible \/ (\d+) candidates; (\d+) not tested \(time ran out\)$/, (some, all, untested) => `خيارات ممكنة: ${some} من ${all}؛ لم تُختبر (انتهى الوقت): ${untested}`],
  [/^Applied (\S*); rollback available$/, id => `تم تطبيق ${ltrIsolate(id)}؛ الاسترجاع متاح`],
  [/^Rolled back (\S*)$/, id => `تم الاسترجاع: ${ltrIsolate(id)}`],
  [/^Approved (\S*)$/, id => `تم اعتماد ${ltrIsolate(id)}`],
  [/^Approved by global repair plan (\S+)\.$/, id => `اعتُمد ضمن خطة الإصلاح ${ltrIsolate(id)}.`],
  [/^Mode (\w*); target placement (\d*)$/, (mode, id) => `الوضع: ${repairModeLabel(mode)}${id ? `؛ اللقاء ${id}` : ''}`],
  [/^No section options exist for required course (.+)$/, course => `لا شعب متاحة للمقرر المطلوب ${ltrIsolate(course)}`],
  [/^No (\w+) no-loss assignment was found for this candidate$/, mode => `لا حل لهذا الخيار من دون فقد مقررات (${repairModeLabel(mode)})`],
  [/^Recovers (\d+) blocked student\(s\) with no existing registration loss\.$/, n => `لا يُفقد أي مقرر مسجل. طلاب لم يعودوا عالقين: ${n}.`],
  [/^Recovers (\d+) blocked student\(s\) plus (\d+) additional requested course\(s\) with no existing registration loss\.$/,
    (n, more) => `لا يُفقد أي مقرر مسجل. طلاب لم يعودوا عالقين: ${n}، ومقررات مطلوبة أخرى تحققت: ${more}.`],
  [/^adaptive_incumbent_cascade_g(\d+)$/, n => `توسيع أفضل حل بالتتابع، الجولة ${n}`],
  [/^adaptive_incumbent_target_frontier_g(\d+)$/, n => `توسيع أفضل حل بطلاب المقرر المطلوب، الجولة ${n}`],
  [/^adaptive_union_\w+_g(\d+)$/, n => `دمج مجموعتين، الجولة ${n}`],
  [/^hybrid of incumbent neighbourhood and (\S+)$/, name => `دمج أفضل حل حتى الآن مع: ${repairSaid(name)}`],
  [/^Not applyable after the items before it: (.+)$/, why => `لا يمكن تطبيقه بعد البنود السابقة: ${repairSaid(why)}`],
  // A failure of the program itself keeps its own technical words.
  [/^([A-Z]\w*(?:Error|Exception)\b.*)$/, error => `خطأ في الحساب: ${ltrIsolate(error)}`],
];

/* What the server said, in the page's language. English stays as it came
   (`english`: as the panel has always written it). A text with no Arabic here,
   such as a note a person typed, is shown as it is. */
function repairSaid(said, english = said) {
  if (!IS_AR) return english;
  const text = String(said ?? '');
  if (Object.hasOwn(REPAIR_SAID_AR, text)) return REPAIR_SAID_AR[text];
  for (const [pattern, arabic] of REPAIR_SAID_PATTERNS_AR) {
    const found = pattern.exec(text);
    if (found) return arabic(...found.slice(1));
  }
  return saidName(text);
}
/* The same for a code the English panel writes with spaces: "moved section". */
const repairState = code => repairSaid(code, String(code || '').replace(/_/g, ' '));
/* A code (a section, a room, an option) among Arabic words. */
const repairCode = text => (IS_AR && text ? ltrIsolate(text) : text);
/* A text of the panel as HTML: each part it isolates stands in <bdi>. The style
   sheet keeps a short part (a code, a section, a time) on one line. */
const REPAIR_ISOLATE = new RegExp(`[${String.fromCharCode(0x2066, 0x2069)}]`);
const repairPart = part => (part.length < 16 ? safeHtml`<bdi class="tws-one">${part}</bdi>` : safeHtml`<bdi>${repairJoints(part)}</bdi>`);
function repairHtml(text) {
  return safeHtml`${String(text ?? '').split(REPAIR_ISOLATE).map((part, i) => (i % 2 ? repairPart(part) : repairJoints(part)))}`;
}
/* A long code, such as a course's key ("AI2::PROGRAM_ELECTIVE_COURSE_II"), may go on
   in the next line after its "::" and "_". As one word it took the row, and left the
   text beside it one letter a line. */
const repairJoints = text => text.split(/(\S{16,})/).map((word, i) => (i % 2
  ? word.split(/(::|_)/).map((part, j) => (j % 2 ? safeHtml`${part}<wbr>` : part)) : word));
/* The same for the rest of the page, whose English stays as it was written. In a
   flex box use esc(text) instead: its parts would lose the spaces between them. */
const saidHtml = text => (IS_AR ? repairHtml(text) : text);

/* What the server says outside the repair panel: its next actions, publish
   checks, evidence of a time or a room, results of a run and refusals, each by
   its exact text. They stay English in the server and in what it stores;
   tests/test_timetable_split_page_arabic.py collects them there and fails when
   one has no Arabic here or among the repair panel's (REPAIR_SAID_AR). */
const SERVER_SAID_AR = {
  // The card of a run
  'PR7 async planner disabled': 'التشغيل في الخلفية متوقف', 'cannot cancel': 'لم يعد بالإمكان إلغاء هذا التشغيل',
  'authentication required': 'سجّل الدخول أولاً', 'not found': 'التشغيل غير موجود', 'result not ready': 'النتيجة غير جاهزة',
  // The next actions
  'Publish blocker': 'حاجز نشر', 'Resolve before publishing': 'يُحل قبل النشر', 'Preview candidate slots': 'معاينة الخانات المرشحة',
  'Move one section': 'نقل إحدى الشعبتين', 'Open room mode': 'اختيار القاعة', 'Full-section wizard required': 'توضع الشعبة بكل لقاءاتها معاً',
  'Click required section': 'انقر الشعبة المطلوبة',
  readiness_blocker: 'جاهزية النشر', student_time_clash: 'تعارض زمني', instructor_clash: 'تعارض مدرس', room_clash: 'تعارض قاعة',
  unassigned_room: 'بلا قاعة', missing_section: 'شعبة ناقصة',
  // The publish checks
  'No boards in this scenario': 'الجدول بلا لوحات',
  // The evidence of a time
  'Placement evidence': 'ملاحظة', 'Clean target': 'خانة سليمة', 'Timetable quality pressure': 'نقص في جودة الجدول',
  'Students share another course at this time.': 'لهؤلاء الطلاب مقرر آخر في هذا الوقت.',
  'No direct conflict, student pressure, or quality penalty detected.': 'لا تعارض ولا طلاب متأثرون ولا نقص في جودة الجدول.',
  'Consecutive-day pattern': 'أيام متتالية', 'The complete section uses adjacent teaching days.': 'لقاءات الشعبة في أيام دراسية متتالية.',
  'Mixed slot pattern': 'أوقات مختلفة',
  'The complete section cannot keep the same time index for all meetings.': 'لا يمكن أن تجتمع الشعبة في الوقت نفسه في كل أيامها.',
  'Clean full pattern': 'نمط كامل سليم',
  'All required meetings fit without direct conflict or student pressure.': 'كل اللقاءات المطلوبة بلا تعارض ولا طلاب متأثرين.',
  'Uses weaker teaching slots': 'أوقات أقل تفضيلاً', weak_slot: 'أوقات أقل تفضيلاً',
  'Uneven day distribution': 'توزيع غير متوازن على الأيام', day_balance: 'توزيع غير متوازن على الأيام',
  'Consumes spare capacity': 'شعب قلّت مقاعدها الشاغرة', spare_capacity: 'شعب قلّت مقاعدها الشاغرة',
  'Uneven same-course section load': 'شعب المقرر غير متوازنة', section_balance: 'شعب المقرر غير متوازنة',
  'Requires room changes': 'يحتاج إلى تغيير القاعات', room_change: 'تغيير القاعات',
  'Creates heavy student days': 'أيام مزدحمة للطلاب', student_day_overload: 'أيام مزدحمة للطلاب',
  // A room
  lecture: 'قاعة محاضرات', lab: 'معمل', M: 'شطر الطلاب', F: 'شطر الطالبات',
  'needs lecture room': 'تلزمها قاعة محاضرات', 'needs lab room': 'يلزمها معمل', 'needs M room': 'تلزمها قاعة في شطر الطلاب', 'needs F room': 'تلزمها قاعة في شطر الطالبات',
  'outside board programme pool': 'ليست من قاعات برنامج اللوحة', 'room occupied at this time': 'القاعة مشغولة في هذا الوقت',
  scenario_course_requests: 'طلبات الجدول',
  // The mark of a complete pattern
  'Best pattern': 'أفضل نمط', 'Least bad pattern': 'أقل الأنماط ضرراً', 'Clean pattern': 'نمط سليم', 'Risky pattern': 'نمط فيه مخاطرة',
  // A scenario, and the rows of a plan
  published: 'منشور',
  'Program Elective': 'اختياري تخصص', 'Free Elective': 'اختياري حر', 'University Elective': 'اختياري جامعة', Elective: 'اختياري',
  // The ways a rebuild tries
  compact: 'مضغوط', morning: 'صباحي', balanced: 'متوازن', load_balanced: 'موزون الأعباء', hybrid: 'مختلط', adaptive: 'تكيّفي',
  // A run: how far it is, how it ended
  queued: 'في الانتظار', succeeded: 'اكتمل', greedy: 'بناء أولي', sa: 'تحسين متدرج', cpsat: 'تحسين دقيق', chain: 'نقلات متسلسلة', rooming_repair: 'توزيع القاعات',
  snapshot: 'قراءة البيانات', solve: 'حساب الجدول', rooming: 'توزيع القاعات', seating: 'تعيين الطلاب', persist: 'حفظ الجدول',
  'planner result missing': 'لا توجد نتيجة', 'No student profiles found for scenario': 'لا بيانات طلاب لهذا الجدول',
  'No candidates generated': 'لم يُبنَ أي جدول مرشح', 'No placements found — nothing to optimise': 'لا شعب موضوعة، فلا شيء يُحسَّن',
  'the server restarted before the job could start; nothing was changed': 'أُعيد تشغيل الخادم قبل بدء العملية، فلم يتغير شيء',
  'the solver was busy before the job could start; nothing was changed': 'كان محرك الحساب مشغولاً فلم تبدأ العملية، ولم يتغير شيء',
  'the planner process failed before the job could start; nothing was changed': 'توقفت عملية الجدولة قبل أن تبدأ، فلم يتغير شيء',
  'the planner process stopped unexpectedly before the job finished; nothing was changed': 'توقفت عملية الجدولة قبل أن تنتهي، فلم يتغير شيء',
  'reconciled: the server stopped before the job finished (stale job swept)': 'توقف الخادم قبل انتهاء العملية',
  'The person who started this no longer has a role for it, so nothing was changed. لم يعد لدى من بدأ هذه العملية دور يسمح بها، فلم يتغير شيء.':
    'لم يعد لدى من بدأ هذه العملية دور يسمح بها، فلم يتغير شيء.',
  'English section requires a complete weekly pattern': 'إحدى شعب الإنجليزية بلا نمط أسبوعي كامل',
  'English board copies must each use the same complete weekly pattern': 'لإحدى شعب الإنجليزية نمط ناقص، أو نمطان مختلفان على لوحتين',
  // What a run would have made worse
  'Same-board time overlaps (same course)': 'تداخل شعب المقرر نفسه داخل اللوحة', 'Same-board instructor clashes': 'تعارض المدرسين داخل اللوحة',
  'Same-board room clashes': 'تعارض القاعات داخل اللوحة', 'Instructor double-bookings (all boards)': 'مدرسون في مكانين معاً (كل اللوحات)',
  'High-risk unresolved (T1/T2)': 'طلاب الخطر (الفئتان 1 و2)', 'Student time clashes': 'تعارضات الطلاب الزمنية',
  'Tier-1 unassigned (core)': 'مقررات أساسية غير معينة (الفئة 1)', 'Tier-2 over tolerance': 'الفئة 2 فوق الحد المسموح',
  'Tier-A unresolved students': 'طلاب الخطر A', 'Unresolved students': 'طلاب غير محلولين', 'Unassigned courses': 'مقررات غير معينة',
  'English access violations': 'مخالفات إتاحة الإنجليزية', 'Sections left without a teacher': 'شعب بلا مدرس', 'Required sections dropped': 'شعب مطلوبة أُسقطت',
  'Instructor teaching-time rules broken by this run': 'مخالفات أوقات تدريس المدرسين',
  'Instructor day-off evidence missing': 'لا بيانات لأيام راحة المدرسين', 'Instructors given a fifth working day': 'مدرسون صار لهم يوم عمل خامس',
  'Spare days off given up without a student gain': 'أيام راحة تُركت بلا فائدة للطلاب',
  'Instructor idle rose while total instructor idle did not fall': 'زاد انتظار مدرسين ولم ينقص مجموع الانتظار',
  'A section without a teacher would be handed to a teacher at a blocked week': 'شعبة بلا مدرس ستُسند إلى مدرس في أوقات لا يدرّس فيها',
  'Total instructor working days': 'مجموع أيام عمل المدرسين', 'Total instructor idle minutes': 'مجموع دقائق انتظار المدرسين',
  'Total instructor working days evidence missing': 'لا بيانات لمجموع أيام عمل المدرسين', 'Total instructor idle minutes evidence missing': 'لا بيانات لمجموع دقائق انتظار المدرسين',
  // What the new engine says of its timetable
  'student seating could not be confirmed within the time budget': 'لم يتأكد تعيين الطلاب في الوقت المحدد',
  // Refusals: who asks
  'Authentication required': 'سجّل الدخول مرة أخرى.', 'Set your own password on your profile page first.': 'عيّن أولاً كلمة مرور خاصة بك من صفحة حسابك.',
  'Your account has no role yet. Please contact the administrator.': 'لم يُحدَّد لحسابك دور بعد. يُرجى التواصل مع مدير النظام.',
  'Exam Committee access is limited to exam timetables and your account.': 'دور لجنة الاختبارات لجداول الاختبارات وحسابك فقط.',
  'Rate limit exceeded. Please try again later.': 'طلبات كثيرة في وقت قصير. حاول مرة أخرى بعد قليل.',
  // Refusals: the scenario and its boards
  'Cannot modify published scenario': 'لا يمكن تعديل جدول منشور', 'Cannot modify published scenario.': 'لا يمكن تعديل جدول منشور.',
  'Cannot edit published scenario': 'لا يمكن تعديل جدول منشور', 'Scenario is already published': 'الجدول منشور من قبل',
  'Board not found': 'اللوحة غير موجودة', 'Placement not found': 'اللقاء غير موجود', 'TermSection not found': 'الشعبة غير موجودة', 'Section not found': 'الشعبة غير موجودة',
  'Slot template not found': 'قالب الأوقات غير موجود', 'Saved times not found': 'الأوقات المحفوظة غير موجودة',
  'Another saved list has this name': 'هذا الاسم مستخدم لأوقات أخرى محفوظة', 'slots must name a column': 'أدخل وقتاً واحداً على الأقل',
  'Too many saved lists': 'امتلأت قائمة الأوقات المحفوظة', 'These times were changed since you opened them': 'تغيّرت هذه الأوقات بعد أن فتحتها',
  'Only the person who saved these times may change them': 'يغيّر هذه الأوقات من حفظها فقط',
  "Only the college's settings change the default times": 'لا يغيّر الأوقات الافتراضية إلا من لديه إعدادات الكلية',
  'name is required': 'الاسم مطلوب', 'scenario_id and label are required': 'الجدول واسم اللوحة مطلوبان',
  'year, semester, and program are required': 'السنة والفصل والبرنامج مطلوبة', 'year and semester must be integers': 'السنة والفصل يُكتبان بالأرقام',
  'academic_year must be 4 digits': 'تُكتب السنة بأربعة أرقام', 'term must be 1, 2, or 3': 'الفصل 1 أو 2 أو 3',
  'Some time slots are not valid': 'بعض الأوقات غير صالحة',
  'Flagged default columns (online windows, policy columns) must stay as they are': 'تبقى الأعمدة الخاصة (أوقات المقررات عن بُعد وأعمدة الإنجليزية) كما هي',
  'Unknown timetable engine': 'محرك الجدولة غير معروف',
  'Cannot rebuild a scenario with physical section copies on another scenario; resolve shared section ownership first.':
    'لا يمكن إعادة بناء هذا الجدول: بعض شعبه موضوعة في جدول آخر أيضاً. حدّد أولاً أي جدول يملك هذه الشعب المشتركة.',
  'The new scheduler engine builds on its own fixed grid: custom time slots need the current generator.': 'للمحرك الجديد أوقاته الثابتة؛ استخدم المولّد الحالي مع الأوقات المخصصة.',
  'The new scheduler engine does not know which sections of a course may be at the same time: use the current generator.': 'لا يعرف المحرك الجديد أي شعب المقرر يجوز أن تكون في وقت واحد: استخدم المولّد الحالي.',
  'The new scheduler engine cannot avoid late classes: use the current generator.': 'لا يتجنّب المحرك الجديد الأوقات المتأخرة: استخدم المولّد الحالي.',
  'Choose Male (M) or Female (F).': `اختر طلاب ${ltrIsolate('(M)')} أو طالبات ${ltrIsolate('(F)')}.`,
  'Scheduler requires 1-8 runs, positive finite search/confirmation budgets, and clash_tolerance between 0 and 1.': 'إعدادات المحرك الجديد غير صالحة.',
  'This scenario has no columns to block': 'لا أعمدة أوقات في هذا الجدول لحجبها', 'start must be a column start of this scenario': 'الوقت ليس بداية عمود في هذا الجدول',
  'This scenario is being updated by a planner job. Wait for it to finish.': 'تعمل عملية جدولة على هذا الجدول الآن. انتظر حتى تنتهي.',
  'Another timetable action is using the solver. Retrying shortly.': 'محرك الحساب مشغول بعملية أخرى. ستُعاد المحاولة بعد قليل.',
  'The server is busy with other previews. Retrying shortly.': 'الخادم مشغول بمعاينات أخرى. ستُعاد المحاولة بعد قليل.',
  // Refusals: a section and its time
  'Duplicate placement for this section/day/time': 'لهذه الشعبة لقاء في هذا اليوم والوقت من قبل', 'Duplicate placement for this section/day/time on this board': 'لهذه الشعبة لقاء في هذا اليوم والوقت على هذه اللوحة',
  'Duplicate placement at new position': 'لهذه الشعبة لقاء في الموعد الجديد من قبل', 'Duplicate English section placement': 'شعبة الإنجليزية موضوعة من قبل',
  'Duplicate placement at English pattern destination': 'لشعبة الإنجليزية لقاء في الموعد الجديد من قبل',
  "TermSection is outside this board's scenario or programme": 'الشعبة ليست من جدول هذه اللوحة أو برنامجها',
  "Section is outside the target board's scenario or programme.": 'الشعبة ليست من جدول هذه اللوحة أو برنامجها.',
  'This section is also placed by another scenario.': 'هذه الشعبة موضوعة في جدول آخر أيضاً.',
  'This section is also placed by another scenario, which owns its time and room.': 'هذه الشعبة موضوعة في جدول آخر، وهو الذي يحدد وقتها وقاعتها.',
  'Placement is locked: its days and times cannot change (its room can). Pass override: true to force.': 'اللقاء مقفل: لا يتغير يومه ولا وقته، ويمكن تغيير قاعته.',
  'Placement is locked. Pass override: true to force.': 'اللقاء مقفل.', 'Placement is locked: its time cannot change. Unlock it first.': 'اللقاء مقفل: لا يتغير وقته. افتح القفل أولاً.',
  'English section contains locked placements. Pass override: true to force.': 'في شعبة الإنجليزية لقاءات مقفلة.',
  'An English section moves by its own weekly patterns.': 'تُنقل شعبة الإنجليزية بنمطها الأسبوعي كاملاً.',
  'English sections require exactly four continuous 180-minute meetings in one complete pattern.': 'يلزم لشعبة الإنجليزية أربعة لقاءات متصلة، مدة كل منها 180 دقيقة، بنمط واحد كامل.',
  'English section switches keep SUN, MON, WED and THU unchanged.': 'تبقى شعبة الإنجليزية في أيامها: الأحد والاثنين والأربعاء والخميس.',
  'This course does not have a fixed weekly section pattern.': 'ليس لهذا المقرر نمط أسبوعي ثابت.', 'Select an English morning or afternoon section pattern.': 'اختر النمط الصباحي أو المسائي لشعبة الإنجليزية.',
  'Pattern history contains a placement outside this section.': 'في المواعيد السابقة لقاء ليس من هذه الشعبة.',
  'This section already has a class that starts then on that day': 'لهذه الشعبة لقاء يبدأ في الوقت نفسه من ذلك اليوم',
  'This is not a start time a class had. Use HH:MM.': `ليس هذا وقت بداية سابقاً للقاء. اكتبه بالصيغة ${ltrIsolate('HH:MM')}.`,
  'At least one planned meeting is required.': 'يلزم لقاء واحد على الأقل.', 'A complete planned section pattern must use one meeting per day.': 'لا يكون لنمط الشعبة أكثر من لقاء في اليوم الواحد.',
  'Duplicate planned section meeting target.': 'تكرر أحد اللقاءات في النمط.',
  // Refusals: a course and its demand
  'Sections must be between 1 and 100.': 'عدد الشعب من 1 إلى 100.', 'A course code is required (maximum 100 characters).': 'رمز المقرر مطلوب، ولا يزيد على 100 حرف.',
  'Enter a course code, 1–12 credit hours and capacity 1–1000.': `أدخل رمز المقرر، والساعات من ${ltrIsolate('1–12')}، والسعة من ${ltrIsolate('1–1000')}.`,
  'Choose the department that opens the section.': 'اختر القسم الذي يفتح الشعبة.',
  'Programme term must be between 1 and 20.': 'المستوى من 1 إلى 20.', "Change the weekly meetings with the course's weekly-meetings control.": 'غيّر اللقاءات الأسبوعية من خيار اللقاءات في المقرر.',
  'Grouping sections by programme is not enabled.': 'ترتيب الشعب حسب البرنامج غير مفعّل.',
  'This section belongs to the registrar; cap it in a scenario that owns it.': 'هذه الشعبة لدى القبول والتسجيل؛ لا يُضبط حدها إلا في جدول يملكها.',
  'Max students must be a whole number from 1 to 500, or empty for the course default.': 'الحد الأعلى للطلاب عدد صحيح من 1 إلى 500، أو اتركه فارغاً ليكون حد المقرر.',
  // Refusals: a section's teacher
  "This section is the registrar's, so its teacher cannot be changed here.": 'هذه الشعبة لدى القبول والتسجيل، فلا يتغيّر مدرسها هنا.',
  'This section is also in another timetable, so its teacher cannot be changed here.': 'هذه الشعبة في جدول آخر أيضاً، فلا يتغيّر مدرسها هنا.',
  "This timetable's teachers come from the Instructors page.": 'يأخذ هذا الجدول مدرسيه من صفحة هيئة التدريس.',
  "Somebody else has changed this section's teacher.": 'غيّر شخص آخر مدرس هذه الشعبة.',
  'This teacher is not on the list any more.': 'لم يعد هذا المدرس في القائمة.',
  'This teacher has the section already, in another role.': 'لهذا المدرس دور آخر في هذه الشعبة.',
  'The department that teaches this course has not chosen this teacher for it.': 'هذا المدرس ليس ممن اختارهم القسم الذي يدرّس المقرر.',
  'This change cannot be undone any more.': 'لم يعد بالإمكان التراجع عن هذا التغيير.',
  'This section is not on this board.': 'هذه الشعبة ليست على هذه اللوحة.', 'A section is not on this board.': 'إحدى الشعب ليست على هذه اللوحة.',
  "Choose one of this scenario's programmes, Shared, or automatic.": 'اختر أحد برامج الجدول، أو «مشتركة»، أو «تلقائي».',
  "Choose a group from 1 to 30, or the lane's own packing.": 'اختر مجموعة من 1 إلى 30، أو التوزيع التلقائي للمسار.',
  'This section belongs to another scenario or to the registrar; mark it there.': 'هذه الشعبة لجدول آخر أو للقبول والتسجيل؛ غيّرها هناك.',
  "Choose one of this scenario's programmes, or Any.": 'اختر أحد برامج هذا الجدول، أو «الكل».',
  // Refusals: a copy
  'Could not reserve a copy name. Please try again.': 'تعذّر حجز اسم للنسخة. حاول مرة أخرى.',
  'A scenario with this name already exists for this year and term.': 'يوجد جدول بهذا الاسم في السنة والفصل نفسيهما.',
  'Different physical sections share the same course key and section label. Resolve those section identities before copying this scenario.': 'في الجدول شعبتان مختلفتان بالمقرر والرقم نفسيهما. صحّحهما قبل النسخ.',
  'A referenced section has conflicting instructor allocations in different scopes. Resolve those allocations before copying this scenario.': 'لإحدى الشعب مدرسون مختلفون في أكثر من نطاق. صحّح إسنادها قبل النسخ.',
  'name must not contain a null character.': 'في الاسم رمز غير صالح.', 'name must contain valid Unicode text.': 'في الاسم رمز غير صالح.',
  // Refusals: the electives
  'Men and women now have their own elective courses. Reload the page, then save.': 'صار لكل من الطلاب والطالبات مقرراتهم الاختيارية. حدّث الصفحة ثم احفظ.',
  'Somebody else has changed this list meanwhile.': 'غيّر شخص آخر هذه القائمة في هذه الأثناء.',
  'academic_year must contain four digits': 'تُكتب السنة بأربعة أرقام', 'term must be 1, 2 or 3': 'الفصل 1 أو 2 أو 3', 'programme is required': 'البرنامج مطلوب', 'programme required': 'البرنامج مطلوب',
  'programme has no declared requirements': 'لا خطة مسجلة لهذا البرنامج', 'duplicate normalized mapping': 'ربط مكرر',
  'placeholder_code and course_code must be nonempty': 'خانة المقرر الاختياري ورمز المقرر مطلوبان',
  'slot credits must be a verified positive integer': 'ساعات الخانة غير معروفة', 'course not found in catalogue': 'المقرر ليس في قائمة المقررات الاختيارية',
  'not an elective slot for this programme': 'ليست خانة مقرر اختياري في هذا البرنامج', 'course has no compatible catalogue owner': 'المقرر الاختياري لبرنامج آخر',
  'mapping resolves to no course': 'ربط بلا مقرر', 'catalogue course code is missing': 'مقرر اختياري بلا رمز', 'ambiguous canonical placeholder identity': 'للخانة أكثر من تعريف',
  'ambiguous canonical catalogue identity': 'للمقرر أكثر من تعريف', 'ambiguous normalized option in one publication': 'المقرر مكرر في الربط نفسه',
};
const SAID_DAY = '(SUN|MON|TUE|WED|THU|FRI|SAT)';
const SAID_TIME = '(\\d\\d:\\d\\d)';
const SAID_WHEN = `${SAID_DAY} ${SAID_TIME}-${SAID_TIME}`;
/* The days and times inside a sentence of the server, as the page writes them. */
const saidTimes = text => text
  .replace(new RegExp(SAID_WHEN, 'g'), (_, day, start, end) => saidWhen(day, start, end))
  .replace(new RegExp(`${SAID_DAY} ${SAID_TIME}`, 'g'), (_, day, start) => saidAt(day, start));
/* "2 × 100 min" in the digits the course list writes it with. */
const saidLengths = text => `${text.replace(/ min$/, '').replace(/\d/g, digit => '٠١٢٣٤٥٦٧٨٩'[digit])} دقيقة`;
const saidSections = text => text.split(' / ').map(repairCode).join(' / ');
/* What the server names of a longer list, and how many it does not. */
function saidExamples(text, words) {
  const [, named, more] = /^(.*?)(?: \+(\d+) more)?$/.exec(text);
  return `${named.split('; ').map(words).join('؛ ')}${more ? ` (وغيرها: ${more})` : ''}`;
}
/* Its sentences with a number, a code or a name in them. */
const SERVER_SAID_PATTERNS_AR = [
  // A time, two times, and where they are
  [`^${SAID_WHEN}$`, (day, start, end) => saidWhen(day, start, end)],
  [`^(?:(Room )?(.+): )?${SAID_DAY} ${SAID_TIME}(?:-${SAID_TIME})? vs ${SAID_DAY} ${SAID_TIME}(?:-${SAID_TIME})?$`, (room, who, day, start, end, day2, start2, end2) => {
    const [one, other] = [[day, start, end], [day2, start2, end2]].map(at => (at[2] ? saidWhen(...at) : saidAt(...at)));
    return `${who ? `${room ? `القاعة ${repairCode(who)}` : saidName(who)}: ` : ''}${one} مع ${other}`;
  }],
  [`^Same-board overlap at (.+)$`, when => `تداخل داخل اللوحة: ${saidTimes(when)}`],
  [`^(?:(.+): )?(\\S+) is at ${SAID_WHEN}$`, (board, section, ...at) => `${board ? `${saidName(board)}: ` : ''}${repairCode(section)}، ${saidWhen(...at)}`],
  [`^(.+) at ${SAID_WHEN}$`, (where, ...at) => `${saidName(where)}، ${saidWhen(...at)}`],
  [`^(.+?):? ${SAID_WHEN}$`, (where, ...at) => `${saidName(where)}: ${saidWhen(...at)}`],
  // The evidence of a time or a room
  [/^Same course section (.+)$/, section => `شعبة أخرى من المقرر نفسه: ${repairCode(section)}`],
  [/^(\d+) students also need (.+)$/, (n, section) => `طلاب يحتاجون إلى ${repairCode(section)} أيضاً: ${n}`],
  [/^Instructor clash: (.+)$/, who => `تعارض مدرس: ${saidName(who)}`],
  [/^Room clash: (.+)$/, room => `تعارض قاعة: ${repairCode(room)}`],
  [/^(\S+) already uses this room$/, section => `${repairCode(section)} في هذه القاعة`],
  [/^Room occupied on (.+): (.+)$/, (board, room) => `القاعة ${repairCode(room)} مشغولة على ${saidName(board)}`],
  [/^Room (.+)$/, room => `القاعة ${repairCode(room)}`],
  [/^(\d+) affected student\(s\)$/, n => `الطلاب المتأثرون: ${n}`],
  [/^Soft quality penalty \+(\d+)\.$/, n => `نقص في الجودة بمقدار ${n}.`],
  [/^needs (.+) room$/, type => `يلزمها نوع آخر من القاعات: ${serverSaid(type)}`],
  [/^capacity (\d+) < (\d+)$/, (seats, wanted) => `مقاعدها ${seats}، والمطلوب ${wanted}`],
  [/^(\d+) time\/instructor issue\(s\)$/, n => `مشكلات في الوقت أو المدرس: ${n}`],
  // The next actions
  [/^Fix time clash on (.+)$/, board => `حل تعارض زمني على ${saidName(board)}`],
  [/^Free instructor on (.+)$/, board => `حل تعارض مدرس على ${saidName(board)}`],
  [/^Assign another room on (.+)$/, board => `تعيين قاعة أخرى على ${saidName(board)}`],
  [/^Choose room for (.+)$/, section => `اختيار قاعة للشعبة ${repairCode(section)}`],
  [/^Place (\d+) more section\(s\) of (.+)$/, (n, course) => `وضع شعب أخرى من ${repairCode(course)}: ${n}`],
  [/^Demand (\d+); planned (\d+); used (\d+)$/, (demand, planned, used) => `الطلب: ${demand}؛ الشعب المخططة: ${planned}؛ الموضوعة: ${used}`],
  [/^([^:]*): (\S+(?: \/ \S+)+)$/, (who, sections) => `${saidName(who)}: ${saidSections(sections)}`],
  [/^(\S+(?: \/ \S+)+)$/, sections => saidSections(sections)],
  // The publish checks
  [/^Board '(.*)' has no placements$/, board => `اللوحة «${saidName(board)}» بلا شعب موضوعة`],
  [/^Board '(.*)': (\d+) critical conflicts$/, (board, n) => `اللوحة «${saidName(board)}»، التعارضات الحرجة: ${n}`],
  [/^Board '(.*)': (\d+) placement\(s\) on blocked slots$/, (board, n) => `اللوحة «${saidName(board)}»، لقاءات في أوقات محجوبة: ${n}`],
  [/^Board '(.*)': (\d+) room conflicts$/, (board, n) => `اللوحة «${saidName(board)}»، قاعات محجوزة مرتين: ${n}`],
  [/^Board '(.*)': (\d+) sections without rooms$/, (board, n) => `اللوحة «${saidName(board)}»، لقاءات بلا قاعة: ${n}`],
  [/^Board '(.*)': (\d+) warnings$/, (board, n) => `اللوحة «${saidName(board)}»، التحذيرات: ${n}`],
  [/^Board “(.*)”: (\d+) meeting\(s\) outside the teacher’s teaching times\.$/, (board, n) => `اللوحة «${saidName(board)}»، لقاءات خارج أوقات تدريس المدرس: ${n}`],
  [/^(\S+): (\d+) more teacher\(s\) needed than one for each two sections without a teacher$/, (code, n) => `${ltrIsolate(code)}، مدرّسون مطلوبون أكثر من مدرّس لكل شعبتين بلا مدرّس: ${n}`],
  [/^(\d+) cross-board conflicts with (\d+)\+ shared students$/, (n, shared) => `تداخلات بين اللوحات، يشترك في كل منها ${shared} طالباً أو أكثر: ${n}`],
  [/^English access: (.+) × (.+): (\d+) students? who needs? both cannot take both$/, (english, course, n) => (
    `إتاحة الإنجليزية: ${repairCode(english)} × ${repairCode(course)}: ${pluralAr(Number(n), {
      one: 'طالب واحد يحتاج المقررين ولا يستطيع أخذهما معاً', two: 'طالبان يحتاجان المقررين ولا يستطيعان أخذهما معاً',
      few: '{n} طلاب يحتاجون المقررين ولا يستطيعون أخذهما معاً', many: '{n} طالباً يحتاجون المقررين ولا يستطيعون أخذهما معاً', other: '{n} طالب يحتاجون المقررين ولا يستطيعون أخذهما معاً' })}`)],
  [/^Missing required section: (.+) needs (\d+) more \(planned (\d+), used (\d+)\)$/, (course, n, planned, used) => (
    `شعب مطلوبة من ${repairCode(course)} لم توضع: ${n} (المخططة: ${planned}، الموضوعة: ${used})`)],
  [/^Incomplete section pattern: (.+) has (\d+)\/(\d+) meetings$/, (section, placed, expected) => `شعبة غير مكتملة: ${repairCode(section)}، لقاءاتها الموضوعة ${placed} من ${expected}`],
  [/^Invalid English section pattern (\S+): (.+)$/, (section, why) => `نمط غير مسموح لشعبة الإنجليزية ${repairCode(section)}: ${serverSaid(why)}`],
  [/^(.+) meets (.+) a week, and this scenario has no in-person 100-minute column for its in-person sections$/, (course, lengths) => (
    `المقرر ${repairCode(course)} مضبوط على ${saidLengths(lengths)} أسبوعياً، وليس في هذا الجدول عمود مدته ١٠٠ دقيقة للمحاضرات الحضورية`)],
  [/^Board '(.*)': (\S+ \S+) meets ([\d +]+ min) a week; this scenario teaches \S+ as (.+)$/, (board, section, placed, expected) => (
    `اللوحة «${saidName(board)}»: تجتمع ${repairCode(section)} بواقع ${saidLengths(placed)}، لكن المقرر مضبوط على ${saidLengths(expected)}`)],
  [new RegExp(`^Board '(.*)': (\\S+ \\S+) meets in (.+) \\(${SAID_WHEN}\\), a window kept for online courses$`), (board, section, window, ...at) => (
    `اللوحة «${saidName(board)}»: تجتمع ${repairCode(section)} في «${saidName(window.replace(/^Online (?=\d)/, 'عن بُعد '))}» (${saidWhen(...at)})، وهي فترة مخصصة للمقررات عن بُعد`)],
  [/^(\d+) sections? at different days or times on different boards: (.+)$/, (n, list) => (
    `شعب في أيام أو أوقات مختلفة بين اللوحات: ${n}. ${saidExamples(list, one => one.replace(/^(\S+ \S+) \((.+)\)$/, (_, section, boards) => (
      `${repairCode(section)} (${boards.split(' / ').map(board => board.replace(/^(.*?): (.+)$/, (__, name, times) => `${saidName(name)}: ${saidTimes(times).replace(/, /g, '، ')}`)).join(' / ')})`)))}`)],
  [/^(\d+) meetings in a room also booked on another board at that time: (.+)$/, (n, list) => (
    `لقاءات في قاعة محجوزة على لوحة أخرى في الوقت نفسه: ${n}. ${saidExamples(list, one => one.replace(new RegExp(`^(.+) ${SAID_WHEN} \\((.+)\\)$`), (_, room, day, start, end, classes) => (
      `${repairCode(room)} ${saidWhen(day, start, end)} (${classes.split(', ').map(held => held.replace(/^(\S+ \S+) on (.+)$/, (__, section, boards) => (
        `${repairCode(section)} على ${boards.split(' + ').map(saidName).join(' + ')}`))).join('، ')})`)))}`)],
  // A run
  [/^Planner finalisation failed: ([\s\S]+)$/, why => `تعذّر حفظ نتيجة الجدولة: ${ltrIsolate(why)}`],
  [/^(?:Optimiser|Teacher map|Teacher recompute) error: ([\s\S]+)$/, why => serverArabic(why) || `خطأ في الحساب: ${ltrIsolate(why)}`],
  [/^the scheduler produced no timetable \((\w*)\)\. ?([\s\S]*)$/, (status, note) => `لم يجد المحرك الجديد جدولاً (${ltrIsolate(status)}). ${serverSaid(note)}`.trim()],
  [/^INFEASIBLE: no timetable satisfies these rules/, () => 'لا جدول يحقق هذه القواعد مهما طال الوقت؛ يلزم تغيير أحد القيود أو البيانات.'],
  [/^no assignment found within (\d+)s$/, n => `لم يوجد حل خلال ${n} ثانية.`],
  [/^(.+) must use one complete English weekly pattern$/, course => `يلزم ${repairCode(course.split('::')[0])} نمط أسبوعي كامل للإنجليزية`],
  [/^(.+) contains an invalid English teaching day$/, course => `في ${repairCode(course.split('::')[0])} يوم ليس من أيام شعب الإنجليزية`],
  [/^this scenario is for (\S+)(?: genders)? but the build was asked for (\w)\. A timetable is single-gender/, (has, asked) => (
    `هذا الجدول ${has === 'ALL' ? 'للشطرين معاً' : `ل${serverSaid(has)}`}، والبناء مطلوب ل${serverSaid(asked)}. كل جدول لشطر واحد؛ أعد التوليد مع تحديد الشعبة ${ltrIsolate(asked)}.`)],
  [/^(\d+) placement\(s\) in this scenario are locked\. This engine rebuilds the whole week/, n => (
    `في هذا الجدول لقاءات مقفلة: ${n}. يبني المحرك الجديد الأسبوع كله ويحذفها؛ افتح أقفالها أولاً، أو ابنِ في جدول جديد.`)],
  [/^no (M|F) students in \[(.*)\] — nothing to schedule$/, (side, programmes) => `لا طلاب في ${serverSaid(side)} لهذه البرامج: ${ltrIsolate(programmes.replace(/'/g, ''))}`],
  [/^(\d+) course\(s\) were withheld from the board because fewer than (\d+) students wanted them, and must be taken in another section elsewhere in the college: (.+)\. Every figure below is computed without them\.$/,
    (n, limit, list) => `مقررات لم توضع لأن من يطلبونها أقل من ${limit}: ${n}. تُؤخذ مع شعبة أخرى في الكلية: ${list.split(', ').map(repairCode).join('، ')}. الأرقام أدناه لا تشملها.`],
  [/^(\d+) student\(s\) wanted ONLY withheld courses and have no timetable at all; no per-student figure counts them$/, n => `طلاب لا يطلبون إلا هذه المقررات، فلا جدول لهم ولا تشملهم الأرقام: ${n}`],
  [/^(\d+) meeting\(s\) have no legal slot and were not placed; the figures below cover only what was placed$/, n => `لقاءات لا وقت مسموحاً لها فلم توضع: ${n}. الأرقام أدناه لما وُضع فقط`],
  [/^(\d+) meeting\(s\) could not be placed at all — every figure below is measured over what WAS placed, so it flatters this board: (.*)$/,
    (n, list) => `لقاءات تعذّر وضعها: ${n}. الأرقام أدناه لما وُضع فقط، فتبدو أفضل من الواقع: ${ltrIsolate(list)}`],
  [/^(\d+) 'mainly for programme' mark\(s\) were on sections this run no longer has and were dropped: (.+)$/, (n, list) => (
    `علامات «لبرنامج معين» على شعب لم تعد في هذا الجدول، فأُزيلت: ${n}. ${list.split(', ').map(repairCode).join('، ')}`)],
  [/^instructor teaching-time rules (?:left no timetable|.+?); the sections of (.+) were released \(left unassigned\) so every class is still placed$/,
    names => `لم تسمح أوقات تدريس بعض المدرسين بجدول كامل، فتُركت شعبهم بلا مدرس لتوضع كل اللقاءات: ${names.split(', ').map(saidName).join('، ')}`],
  [/^teaching-time rules kept instructors off sections they would otherwise have taught .+?: ([\s\S]+)$/, list => (
    `منعت أوقات التدريس بعض المدرسين من شعب كانت ستُسند إليهم؛ أُسندت كل منها إلى مدرس آخر أو بقيت بلا مدرس: ${saidExamples(list, one => one.replace(/^(.*?): (.+)$/, (_, who, sections) => `${saidName(who)}: ${sections.split(', ').map(repairCode).join('، ')}`))}`)],
  [/^no timetable keeps every section within (.+) of itself; the rule was dropped$/, () => 'لا يوجد جدول يجعل كل شعبة في الوقت نفسه من كل يوم، فتُركت هذه القاعدة'],
  [/^dropping the same-hour rule did not help either — this cohort is infeasible for another reason; run sch_validate$/, () => 'لم يفد ترك قاعدة الوقت الواحد أيضاً: لا جدول ممكناً لسبب آخر'],
  [/^dropping the same-hour rule did not help either — this cohort is unsolved after (\d+)s .*$/, n => `لم يفد ترك قاعدة الوقت الواحد أيضاً: لم يوجد حل خلال ${n} ثانية. جرّب وقتاً أطول`],
  // A failure of the program itself, as a run stores it (its last lines come after the
  // dots), keeps its own technical words.
  [/^(\w+): ([\s\S]+?)\n\.\.\.\n[\s\S]*$/, (name, why) => serverArabic(why) || `خطأ في الحساب: ${ltrIsolate(`${name}: ${why}`)}`],
  // What a run would have made worse
  [/^Instructor (.+) (working days|idle minutes)( evidence missing)?$/, (who, what, missing) => (
    `${missing ? 'لا بيانات ل' : ''}${what === 'idle minutes' ? 'دقائق انتظار' : 'أيام عمل'} المدرس ${saidName(who)}`)],
  [/^Idle minutes over (\d+) per spare day given up$/, n => `دقائق انتظار تزيد على ${n} لكل يوم راحة تُرك`],
  // Refusals
  [/^Insufficient role: requires \w+$/, () => serverSaid('Your roles do not include this.')],
  [/^Scenario '(.*)' already exists for (.+)$/, (name, term) => `يوجد جدول باسم «${saidName(name)}» في ${ltrIsolate(term)}`],
  [/^Cannot publish: (\d+) blockers?$/, n => `لا يمكن النشر. حواجز النشر: ${n}`],
  [/^Board '(.*)' already exists in this scenario$/, name => `توجد لوحة باسم «${saidName(name)}» في هذا الجدول`],
  [/^This change would leave (\d+) meeting\(s\) off the grid and remove (\d+) flagged column\(s\)$/, (n, columns) => `بهذا التعديل تبقى لقاءات خارج الجدول: ${n}، وتُحذف أعمدة خاصة: ${columns}`],
  [/^This timetable is for (.+)\. A board for (.+) belongs in a timetable of its own\.$/, (has, other) => `هذا الجدول لبرامج ${ltrIsolate(has)}. ولوحة ${ltrIsolate(other)} مكانها جدول آخر.`],
  [/^(.+) is not in this scenario's section budget\.$/, course => `${course === 'This course' ? 'المقرر' : `المقرر ${repairCode(course)}`} ليس بين شعب هذا الجدول.`],
  [/^(.+)'s programme default has changed since the page was drawn; it was not saved\. Read the list again\.$/, course => `تغيّر إعداد ${repairCode(course)} في البرنامج بعد فتح الصفحة، فلم يُحفظ. حدّث القائمة.`],
  [/^(.+)'s programmes differ on its weekly meetings, so there is no programme default to use\.$/, course => `تختلف برامج ${repairCode(course)} في لقاءاته الأسبوعية، فلا إعداد واحداً لها.`],
  [/^No programme of this scenario has set (.+)'s weekly meetings\.$/, course => `لم يحدد أي برنامج في هذا الجدول لقاءات ${repairCode(course)} الأسبوعية.`],
  [/^(.+) names two courses in this scenario's programmes, so its programme default cannot be told; open the course by its name\.$/, course => `الرمز ${repairCode(course)} لمقررين في برامج هذا الجدول، فلا يُعرف إعداده؛ افتح المقرر باسمه.`],
  [/^(.+) needs a complete (\d+)-meeting section pattern\.$/, (course, n) => `يحتاج ${repairCode(course)} إلى نمط كامل للشعبة، لقاءاته: ${n}.`],
  [/^(.+) only needs one planned meeting target\.$/, course => `يحتاج ${repairCode(course)} إلى لقاء واحد فقط.`],
  [/^(.+) meets in its fixed English weekly pattern; its weekly meetings cannot be changed\.$/, course => `للمقرر ${repairCode(course)} نمط أسبوعي ثابت للإنجليزية، فلا تتغير لقاءاته.`],
  [/^Invalid planned meeting time: (.*)\.$/, when => `وقت لقاء غير صالح: ${ltrIsolate(when)}.`],
  [/^Unknown weekly meeting pattern: (.*)\.$/, pattern => `نمط لقاءات أسبوعي غير معروف: ${ltrIsolate(pattern)}.`],
  [/^(.+) has (.+) credit hours; (?:(.+) a week is|its weekly meetings can be chosen) only for (\d+)-credit courses\.$/, (course, hours, lengths, wanted) => (
    `ساعات ${course === 'This course' ? 'المقرر' : repairCode(course)}: ${hours === 'unknown' ? 'غير معروفة' : hours}. ${lengths ? `${saidLengths(lengths)} أسبوعياً` : 'اختيار اللقاءات الأسبوعية'} للمقررات ذات الساعات ${wanted} فقط.`)],
  [/^name must be text of at most (\d+) characters\.$/, n => `الحد الأقصى لعدد أحرف الاسم: ${n}.`],
  [/^seed must be an integer between 0 and (\d+)$/, n => `بذرة التشغيل رقم من 0 إلى ${n}`],
  [/^The day (.+) is not on the timetable\. Use one of .+\.$/, day => `اليوم ${ltrIsolate(day)} ليس في الجدول. الأيام من الأحد إلى الخميس.`],
  [/^The (start|end) time (.+) is not a time of day\. Use HH:MM, from 00:00 to 23:59\.$/, (name, time) => (
    `وقت ${name === 'start' ? 'البداية' : 'النهاية'} ${ltrIsolate(time)} غير صحيح. اكتبه بالصيغة ${ltrIsolate('HH:MM')}، من ${ltrIsolate('00:00')} إلى ${ltrIsolate('23:59')}.`)],
  [/^A class from (.+) to (.+) is not possible\. The end must be later than the start\.$/, (start, end) => `لا يمكن لقاء من ${ltrIsolate(start)} إلى ${ltrIsolate(end)}: النهاية بعد البداية.`],
  [/^The start time (.+) is not possible\. Use a time that ends in 0 or 5: the students' seating counts in steps of five minutes\.$/, start => `لا يمكن البدء في ${ltrIsolate(start)}. اختر وقتاً آخره 0 أو 5؛ يُحسب جدول الطلاب كل خمس دقائق.`],
  [/^The capacity (.+) is not possible\. Use a whole number from (\d+) to (\d+)\.$/, (seats, from, to) => `السعة ${ltrIsolate(seats)} غير ممكنة. اكتب رقماً من ${from} إلى ${to}.`],
  [/^The (.+?) (".*"|\S+) is too long\. Use at most (\d+) characters\.$/, (_name, text, n) => `النص ${ltrIsolate(text)} طويل. الحد الأقصى لعدد الأحرف: ${n}.`],
  [/^catalogue entry has no programme: (.+)$/, list => `مقررات اختيارية بلا برنامج: ${ltrIsolate(list)}`],
  [/^cross-programme mapping from (.+)$/, list => `المقرر الاختياري لبرنامج آخر: ${ltrIsolate(list)}`],
  [/^course credits must be a verified positive integer: (.+)$/, list => `ساعات المقرر غير معروفة: ${ltrIsolate(list)}`],
  [/^credit mismatch \(slot (\d+)h\): (.+)$/, (hours, list) => `ساعات المقرر غير ساعات الخانة (${hours}): ${ltrIsolate(list)}`],
  [/^(\S+) -> (\S+): ([^;]+)$/, (slot, course, why) => `${repairCode(slot)} ← ${repairCode(course)}: ${serverSaid(why)}`],
].map(([pattern, arabic]) => [new RegExp(pattern), arabic]);

/* The Arabic of a text of the server; '' when the page has none. */
function serverArabic(said) {
  const text = String(said ?? '');
  const exact = [SERVER_SAID_AR, REPAIR_SAID_AR].find(table => Object.hasOwn(table, text));
  if (exact) return exact[text];
  for (const [pattern, arabic] of SERVER_SAID_PATTERNS_AR.concat(REPAIR_SAID_PATTERNS_AR)) {
    const found = pattern.exec(text);
    if (found) return arabic(...found.slice(1));
  }
  // Several sentences in one (the electives' refusals): all of them, or none.
  const parts = text.split('; ').map((part, _i, all) => (all.length > 1 ? serverArabic(part) : ''));
  return parts.every(Boolean) ? parts.join('؛ ') : '';
}
/* What the server said, in the page's language; a text with no Arabic here, such
   as a name a person typed, stays as it is. */
const serverSaid = text => (IS_AR ? serverArabic(text) || saidName(String(text ?? '')) : text);
/* A refusal in the page's language; one with no Arabic (serverArabic) goes on as
   it came, and who shows it sets it apart. */
const refusalSaid = text => (IS_AR && text && serverArabic(text)) || text;

/* The late classes a run counted in a timetable that avoids them, or null. A result that was
   not applied says nothing of the timetable. */
const lateClasses = result => {
  const left = result?.safety_blocked ? null : result?.quality_score?.late_classes;
  return Number.isFinite(left) ? left : null;
};
/* The window with the results of a run. The tables read from the other side in
   Arabic; the English words stay as they were. */
const RESULT_WORDS = {
  near: IS_AR ? 'right' : 'left',
  far: IS_AR ? 'left' : 'right',
  arrow: IS_AR ? '←' : '→',
  strategy: IS_AR ? 'الطريقة' : 'Strategy',
  tierA: IS_AR ? 'الخطر A' : 'Tier-A',
  unresolvedShort: IS_AR ? 'غير محلول' : 'Unres.',
  clash: IS_AR ? 'تعارض' : 'Clash',
  gapsShort: IS_AR ? 'فراغ' : 'Gaps',
  quality: IS_AR ? 'الجودة' : 'Quality',
  localSearch: IS_AR ? ' + بحث محلي' : ' + local search',
  notApplied: IS_AR ? 'لم تُطبَّق النتيجة' : 'Result not applied',
  notAppliedWhy: IS_AR
    ? 'رُفضت نتيجة المحسّن لأنها تضر بتسجيل الطلاب أو بالقيود الأساسية أو بأيام عمل المدرسين.'
    : "The optimiser candidate was rejected because it worsened protected student enrolment, hard operational constraints, or an instructor's working days.",
  unchanged: IS_AR ? 'لم يتغير شيء في الجدول.' : 'No timetable changes were applied.',
  // One thing the run made worse. Rows that concern courses (a dropped required
  // section) name the first few.
  regression(row) {
    const [before, after] = [row.before, row.after].map(n => Number(n || 0).toLocaleString('en-US'));
    const labels = Array.isArray(row.course_labels) ? row.course_labels : [];
    const more = labels.length > 3 ? (IS_AR ? `${COMMA}وغيرها: ${labels.length - 3}` : ` +${labels.length - 3}`) : '';
    const courses = labels.length ? ` (${labels.slice(0, 3).map(repairCode).join(COMMA)}${more})` : '';
    return `${serverSaid(row.label || row.metric)}: ${IS_AR ? `من ${before} إلى ${after}` : `${before} -> ${after}`}${courses}`;
  },
  tradeoff: (students, before, after) => (IS_AR
    ? `في المقابل زاد عدد ${students ? 'الطلاب الذين قد تتداخل مقرراتهم' : 'التداخلات عبر اللوحات'} من ${before} إلى ${after}.`
    : `Tradeoff: ${students ? 'students with potential course-demand overlaps' : 'cross-board overlaps'} increased from ${before} to ${after}.`),
  instructorsFirst: IS_AR
    ? 'تُقدَّم أيام المدرسين وانتظارهم عند الاختيار، مع حماية تسجيل الطلاب.'
    : 'Instructor days and idle lead quality selection, with hard student enrolment protected.',
  studentsFirst: IS_AR
    ? 'يبقى تقليل عدد الطلاب غير المحلولين هو الهدف الأول.'
    : 'Student unresolved outcome remains the primary optimisation target.',
  unresolved: IS_AR ? 'طلاب غير محلولين' : 'Unresolved',
  clashes: IS_AR ? 'التعارضات' : 'Clashes',
  gaps: IS_AR ? 'دقائق الفراغ' : 'Gaps',
  crossStudents: IS_AR ? 'طلاب قد تتداخل مقرراتهم' : 'Potential demand overlap students',
  crossBoards: IS_AR ? 'التداخلات عبر اللوحات' : 'Cross-board demand overlaps',
  overlaps: repairCount('التداخلات المحتملة في طلب المقررات', n => `${n} potential course-demand overlaps`),
  stillStudents: IS_AR ? 'ما زالت مقررات بعض الطلاب قد تتداخل، وعددهم' : 'Students with potential course-demand overlaps remain',
  stillBoards: IS_AR ? 'بقيت تداخلات عبر اللوحات، وعددها' : 'Cross-board overlaps remain',
  stillHelp: IS_AR ? 'لتقليل العدد استخدم الحل الموجَّه أو «إعادة بناء كاملة».' : 'Use guided fixes or Full rebuild to target this metric.',
  // How many classes start late in a timetable that avoids them, and how many did before the
  // run; nothing for every other timetable.
  late(result) {
    const left = lateClasses(result), before = result?.baseline_late_classes;
    if (left === null) return '';
    const were = Number.isFinite(before) && before !== left ? `${before} ${RESULT_WORDS.arrow} ` : '';
    return `${IS_AR ? 'لقاءات في أوقات متأخرة' : 'Late classes'}: ${were}${left}`;
  },
  fewerLate: result => lateClasses(result) !== null && lateClasses(result) < result.baseline_late_classes,
  // A way to build ("compact_0"), and a part of the timetable's quality ("weak_slot")
  way: id => serverSaid(String(id || '').replace(/_\d+$/, '')),
  // A section's key ("CS112::PROGRAMMING_I_S2") is said by its code on the Arabic page.
  section: key => (IS_AR ? repairCode(String(key || '').replace(/^([^:_]+)(?:::.*)?_([^_]+)$/, '$1 $2')) : key),
  part: name => (IS_AR ? serverSaid(name) : String(name).replace(/_/g, ' ')),
};

globalThis.TimetableSaid = {
  ltrIsolate, roomSaid, planSaid, boardName, withBoardNames, nameDir, saidName, saidDay, saidAt, saidWhen, secondsSaid, creditsSaid, repairCount,
  repairModeLabel, repairSaid, repairState, repairCode, repairHtml, saidHtml, serverArabic, serverSaid, refusalSaid, RESULT_WORDS,
};
}());
