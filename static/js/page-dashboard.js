const IS_AR = document.documentElement.lang === 'ar';
  const T = {
    // ── Common / Shared ──
    loading: IS_AR ? 'جارٍ التحميل...' : 'Loading...',
    running: IS_AR ? 'جارٍ التنفيذ...' : 'Running...',
    checking: IS_AR ? 'جارٍ التحقق...' : 'Checking...',
    saving: IS_AR ? 'جارٍ الحفظ...' : 'Saving...',
    run: IS_AR ? 'تشغيل' : 'Run',
    load: IS_AR ? 'تحميل' : 'Load',
    check: IS_AR ? 'فحص' : 'Check',
    cancel: IS_AR ? 'إلغاء' : 'Cancel',
    view: IS_AR ? 'عرض' : 'View',
    copy: IS_AR ? 'نسخ' : 'Copy',
    copied: IS_AR ? 'تم النسخ' : 'Copied',
    lastUpdate: IS_AR ? 'آخر تحديث' : 'Last update',
    failed: IS_AR ? 'فشل' : 'failed',

    // ── Batch Preview ──
    noBatchData: IS_AR ? 'لا توجد بيانات حتى الآن' : 'No batch data yet',
    setBatchFilters: IS_AR ? 'يُرجى تحديد السنة والفصل أعلاه، ثم الضغط على <strong>تشغيل المعاينة</strong>' : 'Set filters and click Run Preview',
    runBatchHint: IS_AR ? 'شغّل المعاينة لعرض أفضل المقررات الموصى بها.' : 'Run a batch preview to see top course recommendations.',
    batchPreview: IS_AR ? 'معاينة الدفعة' : 'Batch preview',
    runPreview: IS_AR ? 'تشغيل المعاينة' : 'Run Preview',
    batchLoadFailed: IS_AR ? 'تعذّر تحميل ملخص الدفعة.' : 'Failed to load batch summary.',
    batchRecFailed: IS_AR ? 'تعذّر تحميل التوصيات.' : 'Failed to load recommendations.',
    noRecsFound: IS_AR ? 'لم يتم العثور على توصيات.' : 'No recommendations found.',
    noCoursesDisplay: IS_AR ? 'لا توجد مقررات لعرضها.' : 'No courses to display.',
    studentsRecommended: IS_AR ? 'طالب حصل على توصية' : 'students recommended',
    batchLoaded: IS_AR ? 'تم تحميل ملخص الدفعة' : 'Batch summary loaded',

    // ── Prerequisites ──
    noPrereqRows: IS_AR ? 'لم يتم العثور على بيانات المتطلبات.' : 'No prerequisite rows found.',
    noGraphData: IS_AR ? 'لا توجد بيانات رسم بياني' : 'No graph data',
    noPrereqMap: IS_AR ? 'لا يتوفر مخطط متطلبات مسبقة' : 'No prerequisite map available',
    prereqsLoaded: IS_AR ? 'تم تحميل المتطلبات' : 'Prerequisites loaded',
    pgByTerm: IS_AR ? 'حسب الفصل' : 'By term',
    pgByChain: IS_AR ? 'حسب السلسلة' : 'By chain',
    pgLayoutLabel: IS_AR ? 'تخطيط الرسم البياني' : 'Graph layout',
    pgNoTermBand: IS_AR ? 'لا مقررات مرتبطة' : 'no linked courses',
    pgFoundation: IS_AR ? 'أساسي' : 'Foundation',
    pgTerminal: IS_AR ? 'نهائي' : 'Terminal',
    pgIntermediate: IS_AR ? 'وسيط' : 'Intermediate',
    pgInferred: IS_AR ? 'فصل غير معلن (مستنتج)' : 'Term not declared (inferred)',
    pgGate: IS_AR ? 'بوابة ساعات معتمدة' : 'Credit-hour gate',
    pgHoverHint: IS_AR ? 'مرّر المؤشر لتتبع السلاسل' : 'Hover to trace chains',
    pgGateTip: (n) => IS_AR
      ? `بوابة ${n} ساعة معتمدة — ليست مقرراً وليس لها فصل معلن؛ تُعرض قبل أول مقرر يطلبها.`
      : `${n}-credit-hour gate — not a course and has no declared term; shown one term before the first course that requires it.`,
    pgInferredTip: IS_AR
      ? 'غير معلن في خطة هذا البرنامج — الفصل مستنتج من المقررات التي تعتمد عليه.'
      : 'Not declared in this program plan — term inferred from the courses that depend on it.',
    pgTermTip: (t) => IS_AR ? `الفصل ${t}` : `Term ${t}`,
    pgSameTermWarn: (n) => IS_AR
      ? `${n} متطلب مسبق معلن في نفس فصل المقرر الذي يحتاجه — لا يمكن تحقيقه كما هو معلن.`
      : `${n} prerequisite(s) declared in the same term as the course that needs them — not satisfiable as declared.`,
    pgBackwardWarn: (n) => IS_AR
      ? `${n} متطلب مسبق معلن في فصل لاحق للمقرر الذي يحتاجه.`
      : `${n} prerequisite(s) declared in a later term than the course that needs them.`,

    // ── Plan Viewer ──
    loadPlan: IS_AR ? 'تحميل الخطة' : 'Load Plan',
    noCourseSelected: IS_AR ? 'لم يتم اختيار مقرر.' : 'No course selected.',
    noPrereqData: IS_AR ? 'لم يتم تحميل بيانات المتطلبات.' : 'No prerequisite data loaded.',
    noPlanRows: IS_AR ? 'لم يتم العثور على صفوف الخطة.' : 'No plan rows found.',
    noTermDist: IS_AR ? 'لا يتوفر توزيع للفصول.' : 'No term distribution available.',
    noTermCards: IS_AR ? 'لا تتوفر بطاقات الفصول.' : 'No term cards available.',
    termLabel: (term, count, credits) => IS_AR ? `الفصل ${term} (${count} مقرر، ${credits} ساعة)` : `Term ${term} (${count} courses, ${credits} credits)`,
    showPrereqFor: (c) => IS_AR ? `عرض متطلبات ${c}` : `Show prerequisites for ${c}`,
    termHeading: (term) => IS_AR ? `الفصل ${term}` : `Term ${term}`,
    listSep: IS_AR ? '، ' : ', ',
    /* A word, not a dash: "—" is ambiguous between "no prerequisites" and "not
       known", and those are exactly the two states this column must keep
       apart — so each gets its own word. */
    noPrereqsShort: IS_AR ? 'لا يوجد' : 'None',
    prereqsUnknownShort: IS_AR ? 'غير متاح' : 'Unavailable',
    prereqColumnFailed: IS_AR ? 'تعذّر تحميل المتطلبات السابقة' : 'Could not load prerequisites',
    prereqColumnFailedHint: IS_AR
      ? 'عُرضت الخطة، لكن عمود المتطلبات السابقة غير متاح. افتح تبويب المتطلبات السابقة لمقرر واحد.'
      : 'The plan loaded, but the Prerequisites column is unavailable. Open the Prerequisites tab for a single course.',
    planContext: (program, courses, terms, credits) => IS_AR
      ? `${program} · ${terms} فصل · ${courses} مقرر · ${credits} ساعة`
      : `${program} · ${terms} terms · ${courses} courses · ${credits} credits`,
    termSummary: (courses, credits) => IS_AR ? `المقررات: ${courses} | الساعات: ${credits}` : `Courses: ${courses} | Credits: ${credits}`,
    planLoaded: IS_AR ? 'تم تحميل خطة البرنامج' : 'Program plan loaded',

    // ── Student Plan Matrix ──
    courseInspector: IS_AR ? 'فاحص المقررات' : 'Course Inspector',
    live: IS_AR ? 'مباشر' : 'LIVE',
    inspectorHint: IS_AR ? 'اضغط على أي صف مقرر لعرض سبب القفل والمتطلبات الناقصة وأثر الفتح.' : 'Click any course row to inspect lock reason, missing prereqs, and unlock impact.',
    passedAlready: IS_AR ? 'اجتاز المقرر مسبقاً' : 'Passed already',
    currentlyStudying: IS_AR ? 'يدرس المقرر حالياً' : 'Currently studying',
    canRegister: IS_AR ? 'مؤهل للتسجيل الآن' : 'Eligible to register now',
    lockedPrereqs: IS_AR ? 'مقفل (متطلبات غير مستوفاة)' : 'Locked (prerequisites not satisfied)',
    passed: IS_AR ? 'اجتاز' : 'Passed',
    studying: IS_AR ? 'يدرس' : 'Studying',
    canRegisterShort: IS_AR ? 'مؤهل' : 'Can register',
    locked: IS_AR ? 'مقفل' : 'Locked',
    none: IS_AR ? 'لا يوجد' : 'None',
    prerequisites: IS_AR ? 'المتطلبات' : 'Prerequisites',
    missing: IS_AR ? 'ناقصة' : 'Missing',
    unlocks: IS_AR ? 'يفتح' : 'Unlocks',
    electiveUnnamed: IS_AR ? 'لم يحدد القسم المقرر بعد' : 'not named by the department yet',
    electiveUsed: IS_AR ? 'مقرراته مجتازة أو قيد الدراسة' : 'its courses are all passed or being taken',
    noDownstream: IS_AR ? 'لا توجد مقررات لاحقة تعتمد عليه.' : 'No direct downstream courses found.',
    topImportance: IS_AR ? 'الأعلى أهمية' : 'TOP IMPORTANCE',
    actionPlan: IS_AR ? 'خطة العمل' : 'Action Plan',
    balanced: IS_AR ? 'متوازن' : 'Balanced',
    maxImp: IS_AR ? 'أقصى أهمية' : 'Max Imp',
    noCoursesThisTerm: IS_AR ? 'لا توجد مقررات في هذا الفصل للفلتر الحالي.' : 'No courses in this term for current filter.',
    termSection: (term) => IS_AR ? `الفصل ${term}` : `Term ${term}`,
    course: IS_AR ? 'المقرر' : 'Course',
    ch: IS_AR ? 'س.م' : 'CH',
    status: IS_AR ? 'الحالة' : 'Status',
    imp: IS_AR ? 'الأهمية' : 'Imp.',
    enterStudentFirst: IS_AR ? 'أدخل رقم الطالب أولاً.' : 'Please enter student ID first.',
    loadingPlanMatrix: IS_AR ? 'جارٍ تحميل مصفوفة الخطة...' : 'Loading plan matrix...',
    failedLoadPlan: IS_AR ? 'تعذّر تحميل خطة الطالب.' : 'Failed to load student plan.',
    failedRenderPlan: IS_AR ? 'تعذّر عرض مصفوفة خطة الطالب.' : 'Unable to render student plan matrix.',
    loadPlanBtn: IS_AR ? 'تحميل الخطة' : 'Load plan',
    importance: IS_AR ? 'الأهمية' : 'Importance',
    statusSort: IS_AR ? 'الحالة' : 'Status',
    code: IS_AR ? 'الرمز' : 'Code',
    compact: IS_AR ? 'مختصر' : 'Compact',
    studentMeta: (sid, prog) => IS_AR ? `الطالب ${sid} • البرنامج ${prog}` : `Student ${sid} • Program ${prog}`,
    highRiskAlert: (n) => IS_AR ? `خطر عالي: ${n} مقرر متاح فقط للتسجيل` : `High risk: only ${n} can-register courses available`,
    lowFlexAlert: (n) => IS_AR ? `تنبيه: مرونة محدودة (${n} مقرر متاح للتسجيل)` : `Warning: low flexibility (${n} can-register courses)`,
    heavyLockAlert: (n) => IS_AR ? `حمل قفل كبير: ${n} مقرر مقفل` : `Heavy lock load: ${n} locked courses`,
    criticalBlocker: (code, blocks) => IS_AR ? `عائق حرج: ${code} يحجب ${blocks} مقرر` : `Critical blocker: ${code} blocks ${blocks} courses`,
    riskAlerts: IS_AR ? 'تنبيهات المخاطر' : 'RISK ALERTS',
    passFirst: IS_AR ? 'الأولوية للاجتياز' : 'PASS FIRST',
    clickToFilter: IS_AR ? '(اضغط للتصفية)' : '(click to filter)',

    // ── Scrape ──
    idle: IS_AR ? 'خامل' : 'Idle',
    scrapeRunning: IS_AR ? 'قيد التنفيذ' : 'Running',
    scrapeFailed: IS_AR ? 'فشل' : 'Failed',
    scrapeStatusUnavailable: IS_AR ? 'تعذّر تحميل حالة أداة الجلب.' : 'Could not load scraper status.',
    scrapeControlUnavailable: IS_AR ? 'العملية تعمل لكن مقبض التحكم فُقد بعد إعادة تشغيل خدمة الويب. لا يمكن إيقاف معرّف عملية غير موثوق؛ أعد تشغيل الخدمة أو الحاوية قبل أي تشغيل جديد.' : 'The scraper is running, but its control handle was lost after a web restart. An unverified PID cannot be stopped; restart the service or container before another run.',
    noLogsYet: IS_AR ? 'لا توجد سجلات حتى الآن.' : 'No logs yet.',
    noScrapeHistory: IS_AR ? 'لا يوجد سجل عمليات' : 'No scrape history',
    runScrapeHint: IS_AR ? 'شغّل عملية جلب لعرض السجل هنا' : 'Run a scrape to see history here',
    started: IS_AR ? 'بدأ' : 'started',
    stopped: IS_AR ? 'توقف' : 'stopped',
    startScrapeTitle: IS_AR ? 'بدء جلب البيانات؟' : 'Start batch scraping?',
    startScrapeBody: IS_AR ? 'سيتم تشغيل أداة الجلب في الخلفية.' : 'This will run the scraper in the background.',
    concurrencyLabel: IS_AR ? 'التزامن:' : 'Concurrency:',
    csvLabel: IS_AR ? 'ملف CSV:' : 'CSV:',
    csvDefault: IS_AR ? 'الافتراضي data/students_list.csv' : 'default data/students_list.csv',
    startScraping: IS_AR ? 'بدء الجلب' : 'Start scraping',
    failedStartScrape: (err) => IS_AR ? `تعذّر بدء الجلب: ${err}` : `Failed to start scrape: ${err}`,
    stopScrapeTitle: IS_AR ? 'إيقاف عملية الجلب؟' : 'Stop scraping process?',
    stopScrapeBody: IS_AR ? 'سيتم إرسال إشارة إيقاف. قد يُكمل الطالب الجاري معالجته.' : 'This will send a stop signal. Any in-progress student may still complete.',
    stopScraping: IS_AR ? 'إيقاف الجلب' : 'Stop scraping',
    failedStopScrape: (err) => IS_AR ? `تعذّر إيقاف الجلب: ${err}` : `Failed to stop scrape: ${err}`,

    readTermLabel: IS_AR ? 'الفصل الذي يُقرأ:' : 'Term to read:',
    sourceLabel: IS_AR ? 'مصدر الطلاب:' : 'Student source:',
    databaseStudents: IS_AR ? 'الطلاب الحاليون في قاعدة البيانات' : 'Current database students',
    databaseStudentsReady: (eligible, excluded) => IS_AR ? `${eligible} طالب مؤهلون للجلب؛ تم استبعاد ${excluded} سجل غير حالي أو غير صالح.` : `${eligible} current students are eligible to scrape; ${excluded} terminal, inactive, or invalid records are excluded.`,
    databaseRosterDescription: (eligible, excluded) => IS_AR ? `${eligible} مؤهلون، ${excluded} مستبعدون` : `${eligible} eligible, ${excluded} excluded`,
    databaseStudentsInvalid: (count) => IS_AR ? `لا يمكن البدء: توجد ${count} سجلات طلاب ناقصة أو غير صالحة.` : `Cannot start: ${count} database student records are incomplete or invalid.`,
    databaseStudentsEmpty: IS_AR ? 'لا يوجد طلاب في قاعدة البيانات.' : 'There are no students in the database.',
    databaseStudentsNoneEligible: IS_AR ? 'لا يوجد طلاب حاليون مؤهلون للجلب في قاعدة البيانات.' : 'There are no eligible current students to scrape.',
    databaseSourceUnavailable: IS_AR ? 'تعذّر فحص طلاب قاعدة البيانات.' : 'Could not inspect the database student roster.',
    csvSource: IS_AR ? 'ملف CSV' : 'CSV file',
    csvSourceReady: IS_AR ? 'سيتم استخدام ملف CSV المحدد، أو data/students_list.csv عند ترك المسار فارغًا.' : 'The selected CSV will be used, or data/students_list.csv when the path is empty.',
    invalidConcurrency: IS_AR ? 'يجب أن يكون عدد المسارات بين 1 و8.' : 'Concurrency must be between 1 and 8.',

    // ── Debug Report ──
    debugReport: IS_AR ? 'تقرير التشخيص' : 'Debug report',
    networkErrorDebug: IS_AR ? 'خطأ في الاتصال أثناء تحميل تقرير التشخيص.' : 'Network error while loading debug report.',
    debugFailed: IS_AR ? 'فشل تقرير التشخيص' : 'Debug report failed',
    failedLoadDebug: IS_AR ? 'تعذّر تحميل تقرير التشخيص.' : 'Failed to load debug report.',
    debugCopied: IS_AR ? 'تم نسخ ملخص التشخيص' : 'Debug summary copied',
    debugLoaded: IS_AR ? 'تم تحميل تقرير التشخيص' : 'Debug report loaded',
    debugMeta: (count, section, program, join) => IS_AR ? `تم تحميل ${count} طالب • الفلاتر: الشعبة=${section} البرنامج=${program} سنة الالتحاق=${join}.` : `Loaded ${count} students • filters: section=${section} program=${program} join=${join}.`,

    // ── Conflict Matrix ──
    conflictMatrix: IS_AR ? 'مصفوفة التعارض' : 'Conflict Matrix',
    conflictMatrixLoaded: IS_AR ? 'تم تحميل مصفوفة التعارض' : 'Conflict matrix loaded',
    conflictMatrixFailed: IS_AR ? 'فشل تحميل مصفوفة التعارض' : 'Conflict matrix failed',
    networkErrorConflict: IS_AR ? 'خطأ في الاتصال أثناء تحميل مصفوفة التعارض.' : 'Network error while loading conflict matrix.',
    conflictMeta: (students, courses, conflicts) => IS_AR ? `${students} طالب • ${courses} مقرر • ${conflicts} تعارض` : `${students} students \u2022 ${courses} courses \u2022 ${conflicts} conflicts`,

    // ── Eligibility ──
    eligibility: IS_AR ? 'الأهلية' : 'Eligibility',
    networkErrorEligibility: IS_AR ? 'خطأ في الاتصال أثناء تحميل تقرير الأهلية.' : 'Network error while loading eligibility report.',
    eligibilityFailed: IS_AR ? 'فشل تقرير الأهلية' : 'Eligibility report failed',
    failedLoadEligibility: IS_AR ? 'تعذّر تحميل تقرير الأهلية.' : 'Failed to load eligibility report.',
    noEligibleIds: IS_AR ? 'لا يوجد طلاب مؤهلون لهذا الفلتر.' : 'No eligible student IDs for this filter.',
    eligibilityLoaded: IS_AR ? 'تم تحميل تقرير الأهلية' : 'Eligibility report loaded',
    idsCopied: (n) => IS_AR ? `تم نسخ ${n} رقم طالب — الصقها في صفحة التوافر الجماعي` : `Copied ${n} student IDs — paste into Group Availability`,
    noIdsToCopy: IS_AR ? 'لا توجد أرقام مؤهلة للنسخ. شغّل الفحص أولاً.' : 'No eligible IDs to copy. Run a check first.',

    // ── Advisor ──
    emailInvalid: IS_AR ? 'البريد الإلكتروني غير صالح أو مستخدم مسبقاً.' : 'Email is invalid or already used.',
    advisorIdInvalid: IS_AR ? 'رقم المرشد غير صالح أو موجود مسبقاً.' : 'Advisor ID is invalid or already exists.',
    deptRequired: IS_AR ? 'يرجى إدخال قسم واحد على الأقل.' : 'Please provide at least one department.',
    nameRequired: IS_AR ? 'يرجى إدخال اسم المرشد.' : 'Please provide advisor full name.',
    advisorIdReq: IS_AR ? 'رقم المرشد مطلوب.' : 'Advisor ID is required.',
    fullNameReq: IS_AR ? 'الاسم الكامل مطلوب.' : 'Full name is required.',
    emailReq: IS_AR ? 'البريد الإلكتروني مطلوب.' : 'Email is required.',
    deptReqShort: IS_AR ? 'القسم مطلوب.' : 'Department(s) is required.',
    fixFieldsRetry: IS_AR ? 'صحّح الحقول المظللة وأعد المحاولة.' : 'Please correct highlighted fields and retry.',
    emailFormatError: IS_AR ? 'أدخل صيغة بريد إلكتروني صحيحة (مثال: advisor@uni.edu).' : 'Enter a valid email format (example: advisor@uni.edu).',
    advisorSaved: (id, name) => IS_AR ? `تم حفظ المرشد: ${id} • ${name}` : `Advisor saved: ${id} • ${name}`,
    advisorSavedToast: IS_AR ? 'تم حفظ المرشد' : 'Advisor saved',
    saveAdvisor: IS_AR ? 'حفظ المرشد' : 'Save advisor',
    enabling: IS_AR ? 'جارٍ التفعيل...' : 'Enabling...',
    enableFailed: IS_AR ? 'تعذّر تفعيل عمود students.advisor_id.' : 'Failed to enable students.advisor_id.',
    enableColumnFailed: IS_AR ? 'فشل تفعيل عمود المرشد' : 'Enable advisor column failed',
    columnCreated: IS_AR ? 'تم إنشاء عمود students.advisor_id.' : 'students.advisor_id column created.',
    columnExists: IS_AR ? 'عمود students.advisor_id موجود مسبقاً.' : 'students.advisor_id already exists.',
    columnReady: IS_AR ? 'عمود المرشد جاهز' : 'Advisor column ready',
    enableColumn: IS_AR ? 'تفعيل عمود students.advisor_id' : 'Enable students.advisor_id',
    pasteCsvFirst: IS_AR ? 'الصق بيانات CSV أولاً.' : 'Paste CSV mapping first.',
    applying: IS_AR ? 'جارٍ التطبيق...' : 'Applying...',
    csvMappingFailed: IS_AR ? 'تعذّر تطبيق ربط CSV.' : 'Failed to apply CSV mapping.',
    mappingFailed: IS_AR ? 'فشل ربط المرشدين' : 'Advisor mapping failed',
    mappingApplied: (updated, errors) => IS_AR ? `تم التطبيق: تحديث=${updated}، أخطاء=${errors}` : `Mapping applied: updated=${updated}, errors=${errors}`,
    mappingAppliedToast: IS_AR ? 'تم تطبيق ربط المرشدين' : 'Advisor mapping applied',
    applyCsvMapping: IS_AR ? 'تطبيق ربط CSV' : 'Apply CSV mapping',
    provideStudentAdvisor: IS_AR ? 'أدخل رقم الطالب ورقم المرشد.' : 'Provide valid student ID and advisor ID.',
    singleAssignFailed: IS_AR ? 'فشل التعيين الفردي' : 'Single assignment failed',
    assigning: IS_AR ? 'جارٍ التعيين...' : 'Assigning...',
    failedAssignStudent: IS_AR ? 'تعذّر تعيين الطالب.' : 'Failed to assign student.',
    assignResult: (sid, aid, updated, errors) => IS_AR ? `تم تعيين الطالب ${sid} للمرشد ${aid}. تحديث=${updated}، أخطاء=${errors}` : `Assigned student ${sid} to advisor ${aid}. updated=${updated}, errors=${errors}`,
    studentAssigned: IS_AR ? 'تم تعيين الطالب' : 'Student assigned',
    assignOne: IS_AR ? 'تعيين طالب واحد' : 'Assign one student',

    // ── High Priority ──
    highPriorityReport: IS_AR ? 'تقرير الأولوية العالية' : 'High priority report',
    hpFailed: IS_AR ? 'فشل تقرير المقررات ذات الأولوية' : 'Missing high priority failed',
    runReport: IS_AR ? 'تشغيل التقرير' : 'Run report',
    hpMeta: (count, discount, minScore, topK) => IS_AR ? `الطلاب المُبلغ عنهم: ${count} • الخصم=${discount} • الحد الأدنى=${minScore} • أعلى=${topK}` : `Flagged students: ${count} • discount=${discount} • min_score=${minScore} • top_k=${topK}`,
    hpSoonerNote: (hours) => IS_AR ? `النواقص للنمط الآخر: ما له شعبة متاحة للطالب ويقدّم موعد تخرجه إذا أُضيف إلى جدول الفصل المختار (الحد الأعلى ${hours} ساعة). لا يفحص المقاعد ولا تعارض الأوقات.` : `Missing other: only what has an open section for the student and brings graduation forward if added to the timetable of the chosen term (at most ${hours} hours). Seats and clashing class times are not checked.`,
    hpSooner: (n) => IS_AR ? (n === 1 ? 'أبكر بفصل' : n === 2 ? 'أبكر بفصلين' : `أبكر بـ${n} ${n <= 10 ? 'فصول' : 'فصلًا'}`) : `${n} ${n === 1 ? 'term' : 'terms'} sooner`,
    hpElective: (slot) => IS_AR ? safeHtml`المقرر الاختياري <bdi>${slot}</bdi>` : `elective ${slot}`,
    hpNeedsSwap: IS_AR ? 'الجدول ممتلئ: بدلًا من مقرر آخر' : 'timetable full: in place of another course',
    hpTermsOnly: (terms) => {
      const each = terms.map((one) => one.split('/')).map(([year, term]) => (IS_AR ? `السنة ${year}، الفصل ${term}` : `year ${year}, semester ${term}`));
      return IS_AR ? `خيار «يقرّب التخرج» يقارن بجدول الطالب في الفصل. اختر: ${each.join('، أو ')}.` : `"Shortens graduation" compares with the timetable students have in the term. Choose ${each.join(', or ')}.`;
    },
    noFlaggedStudents: IS_AR ? 'لا يوجد طلاب مُبلغ عنهم.' : 'No flagged students.',
    hpLoaded: IS_AR ? 'تم تحميل تقرير الأولوية العالية' : 'Missing high priority report loaded',
    hpDefaults: IS_AR ? 'القيم الافتراضية' : 'Using defaults',
    hpChanged: IS_AR ? 'قيم معدّلة' : 'Changed',
    hpJoinYearsInvalid: IS_AR ? 'اكتب سنة الالتحاق هكذا: 45 أو 1445. ولأكثر من سنة: 44, 45.' : 'Write the join year like 45 or 1445. For more than one: 44, 45.',

    // ── Export ──
    linkCopied: (label, path) => IS_AR ? `تم نسخ ${label}: ${path}` : `${label} copied to clipboard: ${path}`,
    labelCopied: (label) => IS_AR ? `تم نسخ ${label}` : `${label} copied`,
    studentCsvLink: IS_AR ? 'رابط CSV الطالب' : 'Student CSV link',
    requiredFilters: IS_AR ? 'الفلاتر المطلوبة' : 'required filters',
    exportBlocked: (missing) => IS_AR ? `التصدير محظور: أكمل ${missing} أولاً.` : `Export blocked: fill ${missing} first.`,

    // ── preciseError remediation ──
    csrfBlocked: IS_AR ? 'تم حظر الطلب بسبب رمز الأمان (CSRF). حدّث الصفحة وأعد المحاولة.' : 'Request blocked by security token (CSRF). Refresh page and retry.',
    invalidParams: (fb) => IS_AR ? `معلمات الطلب غير صالحة. ${fb}` : `Invalid request parameters. ${fb}`,
    endpointNotFound: (fb) => IS_AR ? `نقطة النهاية غير موجودة. ${fb}` : `Endpoint not found. ${fb}`,
    serverError: (code, fb) => IS_AR ? `خطأ في الخادم (${code}). ${fb}` : `Server error (${code}). ${fb}`,
    remediation: IS_AR ? 'الإجراء التصحيحي' : 'Remediation',
    remPickProgram: IS_AR ? 'اختر برنامجاً من قائمة أقسامك المسموحة ثم أعد المحاولة.' : 'Pick a program from your allowed department list, then retry.',
    remChooseProgram: IS_AR ? 'اختر برنامجاً ضمن أقسامك المسموحة.' : 'Choose a program within your allowed departments.',
    remAdvisorMismatch: IS_AR ? 'استخدم طالباً معيّناً لرقم مرشدك، أو بدّل الصلاحية للتحقق في وضع التشخيص.' : 'Use a student assigned to your advisor ID, or switch role for QA in DEBUG.',
    remDeptMismatch: IS_AR ? 'استخدم طالباً من نطاق قسمك.' : 'Use a student from your department scope.',
    remStudentNotFound: IS_AR ? 'تحقق من رقم الطالب وتأكد من وجوده في جدول الطلاب.' : 'Check the student ID and confirm the student exists in students table.',
    verifyScope: IS_AR ? 'تحقق من صلاحيات دورك واختر بيانات ضمن نطاقك.' : 'verify your role scope and choose in-scope data.',
    allowed: IS_AR ? 'المسموح' : 'Allowed',

    // ── Command Palette ──
    paletteHint: IS_AR ? 'أدخل رقم طالب للانتقال مباشرة لخطته' : 'Type a student ID to jump directly to their plan',
    openPlan: IS_AR ? 'فتح الخطة' : 'Open plan',
    directNav: IS_AR ? 'انتقال مباشر' : 'Direct navigation',
    navToStudentPlan: IS_AR ? 'الانتقال لخطة الطالب' : 'Navigate to student plan',
    noMatchesFound: IS_AR ? 'لم يتم العثور على نتائج' : 'No matches found',
    openingPlan: (sid) => IS_AR ? `جارٍ فتح خطة الطالب ${sid}` : `Opening student plan for ${sid}`,

    // ── Keyboard Help ──
    kbShortcuts: IS_AR ? 'اختصارات لوحة المفاتيح' : 'Keyboard shortcuts',
    kbOpenSearch: IS_AR ? 'فتح البحث السريع' : 'Open quick search',
    kbCloseDialog: IS_AR ? 'إغلاق النافذة / لوحة البحث' : 'Close dialog / palette',
    kbShowHelp: IS_AR ? 'عرض هذه المساعدة' : 'Show this help',
    kbSortColumn: IS_AR ? 'ترتيب عمود الجدول' : 'Sort table column',
    kbClickHeader: IS_AR ? 'اضغط على رأس العمود' : 'Click column header',

    // ── Strings the panels' scripts write after load ──
    /* Words from fixed vocabularies the server sends (recommendation mode,
       trace status, scrape action): translated for display only, never
       compared. Any other value passes through unchanged. */
    modeLabel: (m) => (IS_AR ? ({ strict: 'صارم', relaxed: 'مرن' }[m] || m) : m),
    traceStatus: (s) => (IS_AR ? ({ PASSED: 'مُجتاز', STUDYING: 'قيد الدراسة', MISSING: 'ناقص' }[s] || s) : s),
    scrapeAction: (a) => (IS_AR ? ({ started: 'بدأ', stopped: 'توقف', finished: 'اكتمل', failed: 'فشل' }[a] || a) : a),
    /* The status line is technical: Arabic labels, Latin values. The path is
       isolated (FSI…PDI) so its slashes and dots keep their order. */
    scrapeStatusLine: (action, path) => IS_AR
      ? `الإجراء: ${action} · السجل: ⁨${path}⁩`
      : `action=${action} log=${path}`,
    networkError: IS_AR ? 'خطأ في الاتصال' : 'Network error',
    networkRequestFailed: IS_AR ? 'خطأ في الاتصال بالشبكة.' : 'Network request failed.',
    networkRetriesFailed: IS_AR ? 'تعذّر الاتصال بالشبكة بعد عدة محاولات' : 'Network request failed after retries',
    missingRequired: (label, fields) => IS_AR ? `${label}: حقول مطلوبة غير مكتملة (${fields})` : `${label}: missing required fields (${fields})`,
    unknownTerm: IS_AR ? 'غير معروف' : 'Unknown',
    clear: IS_AR ? 'مسح' : 'Clear',
    creditsLbl: IS_AR ? 'الساعات' : 'Credits',
    termWord: IS_AR ? 'الفصل' : 'Term',
    impShort: IS_AR ? 'الأهمية' : 'Imp',
    termShort: IS_AR ? 'الفصل ' : 'T',
    blockerFilter: (code) => IS_AR ? ` • تصفية حسب العائق: ${code}` : ` • blocker filter: ${code}`,
    loadingPrereqsFor: (c) => IS_AR ? `جارٍ تحميل المتطلبات السابقة للمقرر ${c}...` : `Loading prerequisites for ${c}...`,
    failedPrereqsFor: (c) => IS_AR ? `تعذّر تحميل المتطلبات السابقة للمقرر ${c}.` : `Failed to load prerequisites for ${c}.`,
    failedLoadPrereqs: IS_AR ? 'تعذّر تحميل المتطلبات السابقة' : 'Failed to load prerequisites',
    noPrereqsFor: (c, p) => IS_AR ? `لا توجد متطلبات سابقة للمقرر ${c} في البرنامج ${p}.` : `No prerequisites found for ${c} in program ${p}.`,
    noPrereqLinks: IS_AR ? 'لا توجد روابط متطلبات سابقة.' : 'No prerequisite links found.',
    prereqsFor: (c, n) => IS_AR ? `المتطلبات السابقة للمقرر ${c} (عدد الروابط: ${n})` : `Prerequisites for ${c} (${n} link(s))`,
    failedRefreshScrape: IS_AR ? 'تعذّر تحديث حالة الجلب' : 'Failed to refresh scrape status',
    failedStartScrapeTitle: IS_AR ? 'تعذّر بدء الجلب' : 'Failed to start scrape',
    failedStopScrapeTitle: IS_AR ? 'تعذّر إيقاف الجلب' : 'Failed to stop scrape',
    oracleSelectFile: IS_AR ? 'يُرجى اختيار ملف Oracle.' : 'Please select an Oracle file.',
    oracleProgramSection: IS_AR ? 'البرنامج والشعبة مطلوبان.' : 'Program and Section are required.',
    parsing: IS_AR ? 'جارٍ التحليل…' : 'Parsing…',
    oracleGenerated: (count, path, skipped) => IS_AR
      ? `✅ تم إنشاء القائمة — عدد الطلاب: ${count}، الملف: ⁨${path}⁩ (عدد المتجاوَزين: ${skipped})`
      : `✅ Generated ${count} students → ${path} (skipped: ${skipped})`,
    studentListGenerated: (n) => IS_AR ? `تم إنشاء قائمة الطلاب — عدد الطلاب: ${n}` : `Student list generated: ${n} students`,
    failedGenerateCsv: IS_AR ? 'تعذّر إنشاء ملف CSV' : 'Failed to generate CSV',
    unableLoadDebug: IS_AR ? 'تعذّر تحميل تقرير التشخيص.' : 'Unable to load debug report.',
    debugSummary: (sid, prog, real, next, recs) => IS_AR
      ? `الطالب ${sid} (${prog})\nالفصل الفعلي: ${real}، الفصل التالي: ${next}\nالمقررات الموصى بها: ${recs}`
      : `Student ${sid} (${prog})\nReal→Next: ${real}→${next}\nRecommended: ${recs}`,
    viewTrace: IS_AR ? 'عرض التتبع' : 'View trace',
    copySummary: IS_AR ? 'نسخ الملخص' : 'Copy summary',
    copiedBang: IS_AR ? 'تم النسخ!' : 'Copied!',
    noStudentsMatched: IS_AR ? 'لا يوجد طلاب مطابقون للمرشحات.' : 'No students matched filters.',
    prereqsLbl: IS_AR ? 'المتطلبات السابقة' : 'Prereqs',
    noPrereqStatus: IS_AR ? 'لا توجد حالة للمتطلبات السابقة' : 'No prerequisite status',
    noTraceDetails: IS_AR ? 'لا توجد تفاصيل تتبع لهذا الطالب.' : 'No trace details for this student.',
    unableLoadEligibility: IS_AR ? 'تعذّر تحميل تقرير الأهلية.' : 'Unable to load eligibility report.',
    advisorSaveFailed: IS_AR ? 'تعذّر حفظ المرشد' : 'Advisor save failed',
    failedSaveAdvisor: IS_AR ? 'تعذّر حفظ المرشد.' : 'Failed to save advisor.',
    seedFailedMeta: IS_AR ? 'فشل بذر المرشدين.' : 'Seed advisors failed.',
    seedPreview: IS_AR ? 'معاينة البذر' : 'Preview seed',
    seedPreviewing: IS_AR ? 'جاري المعاينة...' : 'Previewing...',
    seedPreviewFailed: IS_AR ? 'فشلت معاينة البذر.' : 'Seed preview failed.',
    seedNothingToDo: IS_AR ? 'لا شيء للبذر. التفاصيل في المعاينة.' : 'Nothing to seed. The preview has the details.',
    seedPreviewReady: IS_AR ? 'راجع المعاينة ثم أكّد. لم يتغير شيء بعد.' : 'Check the preview, then confirm. Nothing has changed yet.',
    seedSummaryAccounts: (n) => IS_AR
      ? `حسابات دخول جديدة للمرشدين: ${n}. تأخذ جميعها كلمة المرور الأولى التي تكتبها أدناه، وعلى كل مرشد تغييرها عند أول تسجيل دخول.`
      : `New advisor sign-ins: ${n}. They all get the first password you type below, and each advisor must change it at first sign-in.`,
    seedSummaryNoAccounts: IS_AR ? 'لا حاجة إلى حسابات دخول جديدة. أكّد لتطبيق ما في المعاينة.' : 'No new sign-ins are needed. Confirm to apply the preview.',
    seedTypePassword: IS_AR ? 'اكتب كلمة المرور الأولى المشتركة مرتين.' : 'Type the shared first password twice.',
    seedPasswordsDiffer: IS_AR ? 'كلمتا المرور غير متطابقتين. اكتبهما مرة أخرى.' : 'The two passwords differ. Type them again.',
    seedStale: IS_AR ? 'تغيّرت البيانات بعد المعاينة، فلم يتغير شيء. اعرض المعاينة مرة أخرى.' : 'The data changed after the preview, so nothing was changed. Preview again.',
    seedCancelled: IS_AR ? 'أُلغي البذر. لم يتغير شيء.' : 'Seed cancelled. Nothing was changed.',
    seedSeeding: IS_AR ? 'جاري البذر...' : 'Seeding...',
    seedConfirm: IS_AR ? 'بذر المرشدين' : 'Seed Advisors',
    seedSucceeded: IS_AR ? 'تم بذر المرشدين بنجاح' : 'Advisors seeded successfully',
    seedFailedToast: IS_AR ? 'فشل بذر المرشدين' : 'Seed advisors failed',
    unknownError: IS_AR ? 'خطأ غير معروف' : 'Unknown error',
    done: IS_AR ? 'تم' : 'Done',
    networkErrorReport: IS_AR ? 'خطأ في الاتصال أثناء تحميل التقرير.' : 'Network error while loading report.',
    failedLoadReport: IS_AR ? 'تعذّر تحميل التقرير.' : 'Failed to load report.',
    exportLink: IS_AR ? 'رابط التصدير' : 'Export link',
    /* Export filters a link still lacks, named for the reader; English keeps
       the query-parameter names it always showed. */
    exportField: (f) => (IS_AR ? ({ year: 'السنة', semester: 'الفصل', student_id: 'الرقم الجامعي', course_code: 'رمز المقرر', advisor_id: 'معرّف المرشد', join_years: 'سنوات الالتحاق' }[f] || f) : f),
    /* requireFields names the empty inputs by element id; Arabic names them
       by what they hold. */
    requiredFieldName: (id) => (IS_AR ? (/Year$/.test(id) ? 'السنة' : /Semester$/.test(id) ? 'الفصل' : /Course$/.test(id) ? 'رمز المقرر' : id) : id),
    rowsPerPage: IS_AR ? 'عدد الصفوف في الصفحة' : 'Rows per page',
  };
  const links = document.querySelectorAll('.nav-link[data-target]');
  const panels = document.querySelectorAll('.panel');
  /* Panel descriptions for the page_intro subtitle. Overview is absent on
     purpose: it shows no subtitle at all. A panel with no entry here clears
     the box, rather than leaving the previous panel's sentence sitting
     under the wrong screen. */
  const PANEL_SUBS = {
    student:      IS_AR ? 'احصل على قائمة توصيات لكل طالب وصدّرها فوراً.' : 'Get a per-student recommendation list and export it instantly.',
    batch:        IS_AR ? 'معاينة التوصيات على مستوى الدفعة وتصدير CSV.' : 'Run cohort-level preview, inspect top courses, and export aggregate CSV.',
    prereq:       IS_AR ? 'استكشف روابط المتطلبات حسب البرنامج أو المقرر.' : 'Explore prerequisite links by program and optionally by a specific course.',
    plan:         IS_AR ? 'استعراض متطلبات البرنامج الكاملة وتوزيع الفصول وإجمالي الساعات.' : 'Inspect full program requirements, term breakdown, and credit totals.',
    scrape:       IS_AR ? 'أداة السحب الدفعي — تعمل في الخلفية مع بث مباشر.' : 'Batch scraper — runs scrape_students command in background with live log streaming.',
    debug:        IS_AR ? 'تتبع توصيات الطالب للتصحيح والتحقق.' : 'Student-level recommendation trace for debugging and validation.',
    eligibility:  IS_AR ? 'تحقق من أهلية الطلاب لتسجيل مقرر معين.' : 'Check which students are eligible to register for a specific course.',
    advisoradmin: IS_AR ? 'إنشاء المرشدين وإدارة تعيين الطلاب للمرشدين.' : 'Create advisors and manage student-to-advisor assignments.',
    exports:      IS_AR ? 'روابط سريعة لجميع التصديرات التشغيلية.' : 'Quick links for all operational exports in one place.',
    highpriority: IS_AR ? 'تقرير الطلاب الذين يفتقدون مقررات فتح عالية الأولوية.' : 'Flag students missing high-impact unlock courses; export XLSX for advisor intervention.',
  };
  const PANEL_TITLES = {
    overview: IS_AR ? 'مركز القيادة' : 'Dashboard Command Center',
  };
  function activatePanel(target) {
    links.forEach(l => l.classList.remove('active'));
    panels.forEach(p => p.classList.remove('active'));
    const link = Array.from(links).find((l) => l.dataset.target === target);
    const titleText = link?.textContent?.trim() || PANEL_TITLES[target] || target;
    if (link) {
      link.classList.add('active');
    }
    const current = q('currentModule');
    if (current) current.textContent = titleText;
    /* Update page intro subtitle */
    const introSub = q('pageIntroSub');
    if (introSub) introSub.textContent = PANEL_SUBS[target] || '';
    const panel = document.getElementById(target);
    if (panel) {
      panel.classList.add('active');
      /* Auto-focus the primary input of the activated panel */
      const PANEL_FOCUS = {
        student:'studentIdInput', batch:'batchYear', prereq:'preProgram',
        scrape:'scrapeConcurrency', debug:'dbgYear', conflictmatrix:'cmYear',
        eligibility:'elCourse', advisoradmin:'advId', highpriority:'hpYear',
        plan:'planProgram'
      };
      requestAnimationFrame(() => {
        if (target === 'overview') return;
        const focusId = PANEL_FOCUS[target];
        const focusEl = focusId ? document.getElementById(focusId) : null;
        if (focusEl) { focusEl.focus({ preventScroll: true }); return; }
        const heading = panel.querySelector('h2, h3, h4');
        if (heading) {
          if (!heading.hasAttribute('tabindex')) heading.setAttribute('tabindex', '-1');
          heading.focus({ preventScroll: true });
        }
      });
    }
  }

  links.forEach(link => link.addEventListener('click', async (e) => {
    e.preventDefault();
    const target = link.dataset.target;
    if (!target) return;
    activatePanel(target);
    // pushState updates the URL without triggering the browser's
    // native scroll-to-anchor behaviour that location.hash causes.
    history.pushState(null, '', '#' + target);

    if (target === 'scrape' && q('scrape')) {
      await Promise.all([refreshScrapeStatus(), syncScrapeSourceUi()]);
    }
  }));


  /* ── Custom dialog open/close helpers for dlg-backdrop modals ── */
  function openDlgModal(el) {
    el.classList.remove('d-none');
    el.style.display = 'flex';
    const box = el.querySelector('.dlg-box');
    if (box) { box.style.animation = ''; void box.offsetWidth; box.style.animation = 'dlg-slide-up 0.22s cubic-bezier(0.34,1.56,0.64,1)'; }
  }
  function closeDlgModal(el) {
    const box = el.querySelector('.dlg-box');
    if (box) box.style.animation = 'dlg-slide-up 0.15s ease reverse';
    setTimeout(() => { el.classList.add('d-none'); el.style.display = ''; }, 140);
  }
  document.querySelectorAll('.dlg-backdrop .dlg-close').forEach(btn => {
    btn.addEventListener('click', () => closeDlgModal(btn.closest('.dlg-backdrop')));
  });
  document.querySelectorAll('.dlg-backdrop').forEach(bd => {
    bd.addEventListener('click', e => { if (e.target === bd) closeDlgModal(bd); });
  });
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape') {
      const open = document.querySelector('.dlg-backdrop[id][style*="display: flex"], .dlg-backdrop[id][style*="display:flex"]');
      if (open) closeDlgModal(open);
    }
  });

  q('resetBatch').onclick = () => {
    q('batchProgram').value = '';
    q('batchSection').value = '';
    q('batchMode').value = Array.from(q('batchMode').options).find((one) => one.defaultSelected).value;
    const tbody = document.querySelector('#batchTable tbody');
    if (tbody) tbody.innerHTML = `<tr><td colspan="5"><div class="ap-empty"><span class="ap-empty-icon"><span class="i empty-icon-32"><svg viewBox="0 0 24 24"><line x1="18" y1="20" x2="18" y2="10"/><line x1="12" y1="20" x2="12" y2="4"/><line x1="6" y1="20" x2="6" y2="14"/></svg></span></span><div class="ap-empty-title">${T.noBatchData}</div><div class="ap-empty-hint">${T.setBatchFilters}</div></div></td></tr>`;
    q('batchMetrics').classList.add('d-none');
    q('batchCsv').href = '#';
    q('batchXlsx').href = '#';
    q('batchTopChips').innerHTML = `<div class="empty-note">${T.runBatchHint}</div>`;
    const bpEl = document.getElementById('batchPager'); if (bpEl) bpEl.innerHTML = '';
    syncExportCenterLinks();
  };

  function batchProgramTags(row) {
    const programs = Array.isArray(row.programs) ? row.programs.filter(Boolean) : [];
    if (!row.show_programs || programs.length === 0) return '';
    return `<span style="display:inline-flex;flex-wrap:wrap;gap:4px;margin-inline-end:6px;vertical-align:middle">${programs.map(p => `<span class="sp-pill sp-pill-ext">${esc(p)}</span>`).join('')}</span>`;
  }

  function batchCourseNameHtml(row) {
    const name = String(row.course_name || '').trim();
    if (!name && !row.show_programs) return '<span class="color-t3">-</span>';
    return `${batchProgramTags(row)}<span>${name ? esc(name) : '-'}</span>`;
  }

  q('runBatch').onclick = async () => {
    if (!requireFields(['batchYear','batchSemester'], 'batchMeta', T.batchPreview)) return;
    const runBtn = q('runBatch');
      showSkeleton('batchTable', 5);
    runBtn.disabled = true;
    runBtn.textContent = T.running;

    const year = q('batchYear').value, semester = q('batchSemester').value;
    const program = q('batchProgram').value, section = q('batchSection').value;
    const mode = q('batchMode').value;
    const url = `/report/summary/?year=${encodeURIComponent(year)}&semester=${encodeURIComponent(semester)}&program=${encodeURIComponent(program)}&section=${encodeURIComponent(section)}&mode=${encodeURIComponent(mode)}`;

    const tbody = document.querySelector('#batchTable tbody');
    if (tbody) {
      tbody.innerHTML = `<tr><td colspan="5" class="empty-note">${T.running}</td></tr>`;
    }

    let res, data;
    try {
      res = await fetch(url);
      data = await res.json();
    } catch (err) {
      if (tbody) tbody.innerHTML = `<tr><td colspan="5" class="text-danger">${T.networkError}</td></tr>`;
      q('batchMeta').textContent = preciseError(null, null, T.batchLoadFailed, err);
      q('batchMeta').className = 'meta-banner meta-danger mb-14';
      q('batchMetrics').classList.add('d-none');
      notify.error(T.batchLoadFailed, err.message || String(err));
      runBtn.disabled = false;
      runBtn.textContent = T.runPreview;
      return;
    }

    q('batchMeta').textContent = '';
    q('batchMeta').className = 'meta-banner meta-danger mb-14 d-none';
    q('batchCsv').href = `/export/aggregate.csv?year=${encodeURIComponent(year)}&semester=${encodeURIComponent(semester)}&program=${encodeURIComponent(program)}&section=${encodeURIComponent(section)}&mode=${encodeURIComponent(mode)}`;
    q('batchXlsx').href = `/export/aggregate.xlsx?year=${encodeURIComponent(year)}&semester=${encodeURIComponent(semester)}&program=${encodeURIComponent(program)}&section=${encodeURIComponent(section)}&mode=${encodeURIComponent(mode)}`;

    if (!res.ok || !Array.isArray(data.top_recommended_courses)) {
      if (tbody) {
        tbody.innerHTML = `<tr><td colspan="5" class="text-danger">${preciseError(res, data, T.batchLoadFailed)}</td></tr>`;
      }
      q('batchTopChips').innerHTML = `<div class="empty-note">${T.batchRecFailed}</div>`;
      q('batchMetrics').classList.add('d-none');
      runBtn.disabled = false;
      runBtn.textContent = T.runPreview;
      return;
    }

    q('batchMetricTerm').textContent = `${data.year}/${data.semester}`;
    q('batchMetricStudents').textContent = String(data.student_count ?? 0);
    q('batchMetricTopCount').textContent = String(data.top_recommended_courses.length);
    q('batchMetricMode').textContent = T.modeLabel(data.mode || (data.strict_passed_only ? 'strict' : 'relaxed'));
    q('batchMetrics').classList.remove('d-none');

    if (tbody) {
      if (data.top_recommended_courses.length === 0) {
        tbody.innerHTML = `<tr><td colspan="5" class="empty-note">${T.noRecsFound}</td></tr>`;
        q('batchTopChips').innerHTML = `<div class="empty-note">${T.noCoursesDisplay}</div>`;
      } else {
        const maxCount = Math.max(...data.top_recommended_courses.map((x) => Number(x.count) || 0), 1);
        tbody.innerHTML = data.top_recommended_courses
          .map((row, idx) => {
            const count = Number(row.count) || 0;
            const pct = Math.max(3, Math.round((count / maxCount) * 100));
            const fillCls = idx < 3 ? 'cr-fill-hi' : idx < 8 ? 'cr-fill-md' : 'cr-fill-lo';
            return `<tr class="cr-row"><td class="font-mono fw-bold" style="color:${idx < 3 ? 'var(--teal)' : 'var(--t3)'}; font-size:12px">${idx + 1}</td><td><span class="cr-id">${esc(row.course_code || '')}</span></td><td>${batchCourseNameHtml(row)}</td><td><span class="font-mono fw-semibold" style="font-size:13px">${count}</span></td><td><div class="cr-bar"><div class="cr-track" style="width:100px;"><div class="cr-fill ${fillCls}" style="width:${pct}%"></div></div><span class="cr-txt">${pct}%</span></div></td></tr>`;
          })
          .join('');

        const top5 = data.top_recommended_courses.slice(0, 5);
        q('batchTopChips').innerHTML = top5
          .map((x, i) => `<div class="rec"><div><div class="rec-code">${esc(x.course_code || '')}</div><div class="rec-pre">${batchCourseNameHtml(x)}</div><div class="rec-pre">${x.count} ${T.studentsRecommended}</div></div><span class="pill-status pill-g"><span class="pill-dot"></span>#${i + 1}</span></div>`)
          .join('');
      }
    }

    toast(T.batchLoaded, true);
    runBtn.disabled = false;
    runBtn.textContent = T.runPreview;
    paginateTable('batchTable', 'batchPager', 25);
  };

  /* ── Normalize prereq data: split comma-separated prerequisites ── */
  function normalizePrereqs(items) {
    const out = [];
    items.forEach(row => {
      const course = String(row.course_code).trim();
      String(row.prerequisite_course_code).split(',').map(s => s.trim()).filter(Boolean).forEach(p => {
        out.push({ course_code: course, prerequisite_course_code: p });
      });
    });
    return out;
  }

  /* ── Prereq graph helpers ── */

  /* still used by the prerequisite TABLE below the graph */
  function pgEsc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, c => (
      { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }

  /* The graph renderer lives in static/js/prereq-graph.js so the advisor
     dashboard and the student portal share ONE implementation. This wrapper
     supplies the dashboard's own i18n strings. */
  function renderPrereqGraph(items, container, opts) {
    if (!window.PrereqGraph) return;
    return window.PrereqGraph.render(items, container, Object.assign({}, opts || {}, {
      t: {
        termHeading: T.termHeading,
        pgNoTermBand: T.pgNoTermBand,
        pgGateTip: T.pgGateTip,
        pgInferredTip: T.pgInferredTip,
        pgTermTip: T.pgTermTip,
        pgGate: T.pgGate,
        pgInferred: T.pgInferred,
        pgFoundation: T.pgFoundation,
        pgIntermediate: T.pgIntermediate,
        pgTerminal: T.pgTerminal,
        pgHoverHint: T.pgHoverHint,
        pgSameTermWarn: T.pgSameTermWarn,
        pgBackwardWarn: T.pgBackwardWarn,
      },
    }));
  }

  /* Graph state: the last loaded edges + the plan terms behind the band axis.
     Kept so the layout toggle can redraw without another round trip. */
  let pgItems = [];
  let pgPlan = { termOf: {}, nameOf: {} };
  let pgMode = 'term';

  function pgDrawGraph() {
    const box = q('preGraph');
    if (!box || !pgItems.length) return;
    renderPrereqGraph(pgItems, box, { termOf: pgPlan.termOf, nameOf: pgPlan.nameOf, mode: pgMode });
    [['pgModeTerm', 'term'], ['pgModeDepth', 'depth']].forEach(([id, m]) => {
      const b = q(id);
      if (!b) return;
      b.classList.toggle('is-on', pgMode === m);
      b.setAttribute('aria-pressed', pgMode === m ? 'true' : 'false');
    });
  }

  [['pgModeTerm', 'term'], ['pgModeDepth', 'depth']].forEach(([id, m]) => {
    const b = q(id);
    if (b) b.onclick = () => { pgMode = m; pgDrawGraph(); };
  });

  q('loadPre').onclick = async () => {
    const btn = q('loadPre');
    showSkeleton('preTable', 3);
    btn.disabled = true;
    btn.textContent = T.loading;

    const program = q('preProgram').value, code = q('preCourse').value;
    let res, data;
    try {
      res = await fetch(`/report/prerequisites/?program=${encodeURIComponent(program)}&course_code=${encodeURIComponent(code)}`);
      data = await res.json();
      /* programme terms drive the graph's vertical axis; a failure here only
         costs the term bands, so it must not fail the whole load */
      try {
        const planRes = await fetch(`/report/program-plan/?program=${encodeURIComponent(program)}`);
        const plan = await planRes.json();
        pgPlan = { termOf: {}, nameOf: {} };
        if (planRes.ok && Array.isArray(plan.items)) {
          plan.items.forEach(it => {
            pgPlan.termOf[it.course_code] = it.programme_term;
            if (it.course_name) pgPlan.nameOf[it.course_code] = it.course_name;
          });
        }
      } catch (planErr) {
        pgPlan = { termOf: {}, nameOf: {} };
      }
    } catch (err) {
      notify.error(T.noPrereqRows, err.message || String(err));
      btn.disabled = false; btn.textContent = T.load;
      return;
    }

    const tbody = document.querySelector('#preTable tbody');
    const preGraph = q('preGraph');
    if (!tbody || !preGraph) { btn.disabled = false; btn.textContent = T.load; return; }

    if (!res.ok || !Array.isArray(data.items) || data.items.length === 0) {
      tbody.innerHTML = `<tr><td colspan="3" class="empty-note">${T.noPrereqRows}</td></tr>`;
      q('preMetrics').classList.add('d-none');
      const lc = q('preLinkCount'); if (lc) lc.classList.add('d-none');
      const px = q('preXlsx'); if (px) px.classList.add('d-none');
      preGraph.innerHTML = `<div class="empty-state"><span class="empty-icon"><span class="i empty-icon-32"><svg viewBox="0 0 24 24"><circle cx="18" cy="18" r="3"/><circle cx="6" cy="6" r="3"/><path d="M6 21V9a9 9 0 0 0 9 9"/></svg></span></span><div class="empty-title">${T.noGraphData}</div><div class="empty-hint">${T.noPrereqMap}</div></div>`;
      btn.disabled = false; btn.textContent = T.load; return;
    }

    /* normalize: split comma-separated prerequisites into individual edges */
    const norm = normalizePrereqs(data.items);
    const allSet = new Set(norm.flatMap(x => [x.course_code, x.prerequisite_course_code]));
    q('preMetricProgram').textContent = data.program || '-';
    q('preMetricCourses').textContent = String(allSet.size);
    q('preMetricLinks').textContent = String(norm.length);
    q('preMetrics').classList.remove('d-none');
    const lc = q('preLinkCount');
    if (lc) { lc.classList.remove('d-none'); q('preLinkNum').textContent = String(norm.length); }

    /* table — card-rows: one row per individual prerequisite edge */
    tbody.innerHTML = norm
      .map(row => `<tr class="cr-row"><td><span class="cr-id">${pgEsc(row.course_code)}</span></td><td class="text-center" style="padding:6px 0"><svg width="20" height="12" viewBox="0 0 20 12" style="vertical-align:middle"><path d="M2 6h16M14 2l4 4-4 4" fill="none" stroke="var(--teal)" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" opacity="0.5"/></svg></td><td><span class="font-mono fw-semibold" style="font-size:12px; color:var(--royal)">${pgEsc(row.prerequisite_course_code)}</span></td></tr>`)
      .join('');

    /* SVG dependency graph */
    pgItems = norm;
    pgDrawGraph();

    /* XLSX export link */
    const preXlsx = q('preXlsx');
    if (preXlsx) {
      preXlsx.href = `/export/prerequisites.xlsx?program=${encodeURIComponent(program)}&course_code=${encodeURIComponent(code)}`;
      preXlsx.classList.remove('d-none');
    }

    toast(T.prereqsLoaded, true);
    btn.disabled = false; btn.textContent = T.load;
  };

  async function loadPrereqsForPlanCourse(program, courseCode) {
    const meta = q('planPrereqMeta');
    const tbody = document.querySelector('#planPrereqTable tbody');
    if (!meta || !tbody) return;

    meta.textContent = T.loadingPrereqsFor(courseCode);
    let res, data;
    try {
      res = await fetch(`/report/prerequisites/?program=${encodeURIComponent(program)}&course_code=${encodeURIComponent(courseCode)}`);
      data = await res.json();
    } catch (err) {
      meta.textContent = T.failedPrereqsFor(courseCode);
      notify.error(T.failedLoadPrereqs, err.message || String(err));
      return;
    }

    if (!res.ok || !Array.isArray(data.items) || data.items.length === 0) {
      meta.textContent = T.noPrereqsFor(courseCode, program);
      tbody.innerHTML = `<tr><td colspan="2" class="empty-note">${T.noPrereqLinks}</td></tr>`;
      return;
    }

    meta.textContent = T.prereqsFor(courseCode, data.items.length);
    tbody.innerHTML = data.items
      .map((row) => `<tr><td>${row.course_code}</td><td>${row.prerequisite_course_code}</td></tr>`)
      .join('');
  }

  /* Course codes are compared the way report_views.normalize_code does it, so
     a plan row and a prerequisite row match even when one carries a space. */
  const planCodeKey = (code) => String(code ?? '').toUpperCase().replace(/\s+/g, '');

  /* The plan panel's four views. `.active` marks the tab; ux-controls.js keeps
     aria-selected, the roving tabindex and the arrow keys, the same way the
     instructor-management tabs work. */
  function selectPlanTab(name) {
    const tabs = [...document.querySelectorAll('#planTabs [data-plan-tab]')];
    if (!tabs.some(btn => btn.dataset.planTab === name)) return;
    tabs.forEach((btn) => {
      const on = btn.dataset.planTab === name;
      btn.classList.toggle('active', on);
      const pane = q(`planView${btn.dataset.planTab}`);
      if (pane) pane.hidden = !on;
    });
  }

  q('loadPlan').onclick = async () => {
    const btn = q('loadPlan');
    showSkeleton('planTable', 4);
    btn.disabled = true;
    btn.textContent = T.loading;

    const program = q('planProgram').value;
    let res, data;
    try {
      res = await fetch(`/report/program-plan/?program=${encodeURIComponent(program)}`);
      data = await res.json();
    } catch (err) {
      notify.error(T.noPlanRows, err.message || String(err));
      btn.disabled = false;
      btn.textContent = T.loadPlan;
      return;
    }

    const tbody = document.querySelector('#planTable tbody');
    const termBars = q('termBars');
    const termCards = q('termCards');
    const prereqMeta = q('planPrereqMeta');
    const prereqTbody = document.querySelector('#planPrereqTable tbody');
    if (!tbody || !termBars || !termCards || !prereqMeta || !prereqTbody) {
      btn.disabled = false;
      btn.textContent = T.loadPlan;
      return;
    }

    prereqMeta.textContent = T.noCourseSelected;
    prereqTbody.innerHTML = `<tr><td colspan="2" class="empty-note">${T.noPrereqData}</td></tr>`;

    if (!res.ok || !Array.isArray(data.items) || data.items.length === 0) {
      tbody.innerHTML = `<tr><td colspan="4" class="empty-note">${T.noPlanRows}</td></tr>`;
      termBars.innerHTML = `<div class="empty-note">${T.noTermDist}</div>`;
      termCards.innerHTML = `<div class="empty-note">${T.noTermCards}</div>`;
      q('planMetrics').classList.add('d-none');
      const emptyContext = q('planContext');
      if (emptyContext) emptyContext.textContent = '';
      btn.disabled = false;
      btn.textContent = T.loadPlan;
      return;
    }

    const totalCredits = data.items.reduce((acc, row) => acc + (row.credit_hours || 0), 0);
    q('planMetricProgram').textContent = data.program || '-';
    q('planMetricCount').textContent = String(data.count ?? data.items.length);
    q('planMetricCredits').textContent = String(totalCredits);
    q('planMetrics').classList.remove('d-none');

    /* Every prerequisite link in the program, in ONE request, so the course
       list can carry them inline instead of making the reader click each
       course. A failure here must not cost the plan — but it must not be
       allowed to read as an ANSWER either: an empty map and a program whose
       courses genuinely have no prerequisites look identical, and printing
       "None" for a gated course is worse than printing nothing. So the column
       has three states, and `prereqsKnown` decides between the last two:
       listed, "None", and "unavailable". */
    const prereqByCourse = new Map();
    let prereqsKnown = false;
    try {
      /* The plan is already on screen behind this await: a prerequisite
         endpoint that never answers must not leave the button disabled and
         the skeleton up for ever. */
      const preAbort = new AbortController();
      const preTimer = setTimeout(() => preAbort.abort(), 10000);
      let preRes;
      let preData;
      try {
        preRes = await fetch(`/report/prerequisites/?program=${encodeURIComponent(program)}`, { signal: preAbort.signal });
        preData = await preRes.json();
      } finally {
        clearTimeout(preTimer);
      }
      if (preRes.ok && Array.isArray(preData.items)) {
        preData.items.forEach((link) => {
          const key = planCodeKey(link.course_code);
          const requires = String(link.prerequisite_course_code ?? '').trim();
          if (!key || !requires) return;
          if (!prereqByCourse.has(key)) prereqByCourse.set(key, []);
          prereqByCourse.get(key).push(requires);
        });
        prereqsKnown = true;
      }
    } catch (err) {
      /* Left unknown on purpose; the toast below says so. */
    }
    if (!prereqsKnown) notify.error(T.prereqColumnFailed, T.prereqColumnFailedHint);

    const termMap = {};
    const termCredits = {};
    const termCourses = {};
    const termRows = {};
    data.items.forEach((row) => {
      const term = String(row.programme_term ?? T.unknownTerm);
      termMap[term] = (termMap[term] || 0) + 1;
      termCredits[term] = (termCredits[term] || 0) + (Number(row.credit_hours) || 0);
      if (!termCourses[term]) termCourses[term] = [];
      termCourses[term].push({
        code: String(row.course_code),
        name: String(row.course_name || '').trim(),
      });
      if (!termRows[term]) termRows[term] = [];
      termRows[term].push(row);
    });

    /* Terms in plan order, with anything unnumbered last. */
    const orderedTerms = Object.keys(termRows).sort((a, b) => {
      const an = Number(a);
      const bn = Number(b);
      if (Number.isNaN(an) && Number.isNaN(bn)) return a.localeCompare(b);
      if (Number.isNaN(an)) return 1;
      if (Number.isNaN(bn)) return -1;
      return an - bn;
    });

    /* The term lives in a group subhead rather than being repeated down a
       column. Sorting any column flattens the groups (shared-ux.js). */
    const loadedProgram = data.program || '';
    tbody.innerHTML = orderedTerms
      .map((term) => {
        const head = `<tr class="table-group-row"><th scope="colgroup" colspan="4">${esc(T.termLabel(term, termMap[term], termCredits[term]))}</th></tr>`;
        const body = termRows[term]
          .map((row) => {
            const name = String(row.course_name || '').trim();
            const code = String(row.course_code ?? '');
            const requires = prereqByCourse.get(planCodeKey(code)) || [];
            /* The class is an inline ternary of literals and the text is
               escaped, so this adds no raw HTML sink to
               tests/fixtures/html_sink_allowlist.json. */
            const requiresText = requires.length ? requires.join(T.listSep)
              : (prereqsKnown ? T.noPrereqsShort : T.prereqsUnknownShort);
            return `<tr><td><button type="button" class="btn btn-link p-0 plan-course-link" data-program="${esc(loadedProgram)}" data-course="${esc(code)}">${esc(code)}</button></td><td>${esc(name || '-')}</td><td><span class="course-prereqs${requires.length ? '' : ' is-none'}">${esc(requiresText)}</span></td><td>${esc(row.credit_hours ?? '-')}</td></tr>`;
          })
          .join('');
        return head + body;
      })
      .join('');

    const planContext = q('planContext');
    if (planContext) planContext.textContent = T.planContext(loadedProgram, data.items.length, orderedTerms.length, totalCredits);

    const max = Math.max(...Object.values(termMap));
    termBars.innerHTML = Object.entries(termMap)
      .sort((a, b) => Number(a[0]) - Number(b[0]))
      .map(([term, count]) => {
        const pct = Math.round((Number(count) / max) * 100);
        const credits = termCredits[term] || 0;
        return `<div class="mb-2"><div class="small mb-1">${T.termLabel(term, count, credits)}</div><div class="progress" role="progressbar" aria-valuemin="0" aria-valuemax="${max}" aria-valuenow="${count}"><div class="progress-bar" style="width:${pct}%">${count}</div></div></div>`;
      })
      .join('');

    termCards.innerHTML = Object.keys(termCourses)
      .sort((a, b) => Number(a) - Number(b))
      .map((term) => {
        const chips = termCourses[term]
          .map((course) => {
            const title = course.name ? `${course.code} - ${course.name}` : T.showPrereqFor(course.code);
            return `<button type="button" class="pill plan-course-link" data-program="${data.program || ''}" data-course="${course.code}" title="${title}">${course.code}</button>`;
          })
          .join('');
        return `<div class="col-md-4"><div class="term-card"><h4>${T.termHeading(term)}</h4><div class="small text-secondary mb-2">${T.termSummary(termMap[term], termCredits[term])}</div><div>${chips}</div></div></div>`;
      })
      .join('');

    document.querySelectorAll('.plan-course-link').forEach((el) => {
      el.addEventListener('click', async () => {
        const course = el.getAttribute('data-course') || '';
        const prog = el.getAttribute('data-program') || program;
        if (!course || !prog) return;
        /* The prerequisites live in their own tab now, so bring it forward —
           otherwise the click would load a table nobody can see. */
        /* The pane holding this button is about to be hidden, which would drop
           focus to <body> and send a keyboard user back to the top of the
           page. Move focus to the tab we are opening instead. */
        selectPlanTab('Prereq');
        const prereqTab = q('planTabPrereq');
        if (prereqTab) prereqTab.focus();
        await loadPrereqsForPlanCourse(prog, course);
      });
    });

    toast(T.planLoaded, true);
    btn.disabled = false;
    btn.textContent = T.loadPlan;
  };

  let studentPlanData = null;
  let studentPlanFilterMode = 'all';
  let studentPlanFocusedTerm = null;
  let studentPlanSortMode = 'term';
  let studentPlanCompact = false;
  let studentPlanBlockedBy = null;
  let studentPlanExpandAll = false;
  let studentPlanSelectedCourse = null;

  function detectNextSuggestedTerm(terms) {
    for (const t of terms) {
      const hasCanRegister = (t.courses || []).some((c) => c.status === 'not_taken' && c.can_register);
      if (hasCanRegister) return t.term;
    }
    return null;
  }

  function selectTargetPlanCourses(pool, targetCredits, strategy) {
    const candidates = pool
      .filter((c) => Number(c.credit_hours || 0) > 0)
      .slice(0, 18);

    let best = { usedCredits: 0, score: -1e9, picks: [] };

    function evalPicks(picks, usedCredits) {
      const totalImportance = picks.reduce((s, c) => s + Number(c.importance_score || 0), 0);
      const termCounts = {};
      picks.forEach((c) => {
        const t = String(c.programme_term ?? '0');
        termCounts[t] = (termCounts[t] || 0) + 1;
      });
      const concentrationPenalty = Object.values(termCounts).reduce((s, n) => s + Number(n) * Number(n), 0);
      const fitBonus = usedCredits / Math.max(targetCredits, 1);
      let score = totalImportance * 10 + fitBonus;
      if (strategy === 'balanced') score -= concentrationPenalty * 0.9;
      return score;
    }

    function dfs(i, picks, usedCredits) {
      const currentScore = evalPicks(picks, usedCredits);
      if (
        usedCredits > best.usedCredits ||
        (usedCredits === best.usedCredits && currentScore > best.score)
      ) {
        best = { usedCredits, score: currentScore, picks: picks.slice() };
      }
      if (i >= candidates.length) return;

      for (let j = i; j < candidates.length; j++) {
        const c = candidates[j];
        const ch = Number(c.credit_hours || 0);
        if (usedCredits + ch > targetCredits) continue;
        picks.push(c);
        dfs(j + 1, picks, usedCredits + ch);
        picks.pop();
      }
    }

    dfs(0, [], 0);
    return best;
  }

  /* A course of the plan; an elective of it is named by the courses mapped to it this term. */
  function planCode(c) {
    if (!c.electives) return c.course_code;
    const codes = c.electives.map((e) => e.course_code).join(' / ');
    return codes ? `${codes} (${c.course_code})` : `${c.course_code}: ${c.electives_used ? T.electiveUsed : T.electiveUnnamed}`;
  }

  function renderCourseDrawer() {
    const drawer = q('studentCourseDrawer');
    if (!drawer) return;
    if (!studentPlanSelectedCourse) {
      drawer.innerHTML = `<div class="cp-h"><span class="i i-faint"><svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg></span><div class="cp-t">${T.courseInspector}</div><span class="cp-live">${T.live}</span></div><div class="cp-b"><div class="empty-note">${T.inspectorHint}</div></div>`;
      return;
    }

    const c = studentPlanSelectedCourse;
    const statusText = c.status === 'passed'
      ? T.passedAlready
      : c.status === 'studying'
      ? T.currentlyStudying
      : c.can_register
      ? T.canRegister
      : T.lockedPrereqs;
    const statusPill = c.status === 'passed'
      ? `<span class="pill-status pill-g"><span class="pill-dot"></span>${T.passed}</span>`
      : c.status === 'studying'
      ? `<span class="pill-status pill-b"><span class="pill-dot"></span>${T.studying}</span>`
      : c.can_register
      ? `<span class="pill-status pill-g"><span class="pill-dot"></span>${T.canRegisterShort}</span>`
      : `<span class="pill-status pill-r"><span class="pill-dot"></span>${T.locked}</span>`;
    const missing = (c.missing_prereqs || []).length ? (c.missing_prereqs || []).join(', ') : T.none;
    const prereqs = (c.prerequisites || []).length ? (c.prerequisites || []).join(', ') : T.none;

    const downstream = [];
    const allTerms = studentPlanData?.terms || [];
    allTerms.forEach((t) => {
      (t.courses || []).forEach((x) => {
        if (Array.isArray(x.prerequisites) && x.prerequisites.includes(c.course_code)) downstream.push(String(x.course_code));
      });
    });

    drawer.innerHTML = `
      <div class="cp-h">
        <span class="i i-faint"><svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg></span>
        <div class="cp-t">${esc(planCode(c))}</div>
        ${statusPill}
      </div>
      <div class="cp-b">
        <div class="rec" style="cursor:default;margin-bottom:12px">
          <div>
            <div class="rec-code">${esc(planCode(c))}</div>
            <div class="rec-pre">${T.creditsLbl}: ${c.credit_hours ?? '-'} &middot; ${T.termWord} ${c.programme_term ?? '-'} &middot; ${T.importance} ${Number(c.importance_score || 0).toFixed(2)}</div>
          </div>
        </div>
        <div class="kv" style="margin-bottom:6px"><strong class="text-t3 fs-11 text-caps" style="letter-spacing:0.05em">${T.prerequisites}</strong><div style="margin-top:2px;font-size:13px">${prereqs}</div></div>
        <div class="kv text-danger" style="margin-bottom:6px"><strong class="text-danger fs-11 text-caps" style="letter-spacing:0.05em">${T.missing}</strong><div style="margin-top:2px;font-size:13px">${missing}</div></div>
        <div style="border-top:var(--border-subtle);margin:10px 0;"></div>
        <div class="kv"><strong class="text-t3 fs-11 text-caps" style="letter-spacing:0.05em">${T.unlocks}</strong><div style="margin-top:4px">${downstream.length ? downstream.map(d => `<span class="pill">${d}</span>`).join(' ') : `<span class="empty-note">${T.noDownstream}</span>`}</div></div>
      </div>`;
  }

  function bindCourseRowClicks() {
    document.querySelectorAll('.course-row').forEach((row) => {
      row.addEventListener('click', () => {
        const payload = row.getAttribute('data-course-json');
        if (!payload) return;
        try {
          studentPlanSelectedCourse = JSON.parse(decodeURIComponent(payload));
        } catch {
          return;
        }
        document.querySelectorAll('.course-row').forEach((r) => r.classList.remove('active'));
        row.classList.add('active');
        renderCourseDrawer();
        /* On narrow viewports where sticky won't help, scroll drawer into view */
        const drawer = q('studentCourseDrawer');
        if (drawer && window.innerWidth < 992) {
          drawer.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        }
      });
    });
  }

  function renderStudentPlanTerms() {
    const container = q('studentPlanTerms');
    const topImportant = q('studentPlanTopImportant');
    const actionPlan = q('studentPlanActionPlan');
    if (!container || !topImportant || !actionPlan || !studentPlanData) return;

    let terms = studentPlanData.terms || [];
    if (studentPlanFocusedTerm !== null) {
      terms = terms.filter((t) => t.term === studentPlanFocusedTerm);
    }

    const meta = q('studentPlanMeta');
    if (meta && studentPlanData) {
      const blockerNote = studentPlanBlockedBy ? T.blockerFilter(studentPlanBlockedBy) : '';
      meta.textContent = T.studentMeta(studentPlanData.student_id, studentPlanData.program) + blockerNote;
    }

    const allCourses = terms.flatMap((t) => Array.isArray(t.courses) ? t.courses : []);
    const topImportantCourses = allCourses
      .slice()
      .sort((a, b) => Number(b.importance_score || 0) - Number(a.importance_score || 0))
      .slice(0, 5);
    topImportant.innerHTML = topImportantCourses.length
      ? `<div class="fs-11 fw-semibold text-t3 font-mono" style="margin-bottom:6px; letter-spacing:0.04em">${T.topImportance}</div><div class="d-flex flex-wrap" style="gap:6px">${topImportantCourses.map((c, i) => `<span class="pill-status ${i === 0 ? 'pill-g' : 'pill-b'} font-mono fs-11"><span class="pill-dot"></span>${esc(planCode(c))} <span style="opacity:0.6">${Number(c.importance_score || 0).toFixed(1)}</span></span>`).join('')}</div>`
      : '';

    const targetCredits = Number(q('spTargetCredits')?.value || 18);
    const strategy = String(q('spTargetStrategy')?.value || 'max');
    const canRegisterPool = allCourses
      .filter((c) => c.status === 'not_taken' && c.can_register)
      .sort((a, b) => Number(b.importance_score || 0) - Number(a.importance_score || 0));

    const planResult = selectTargetPlanCourses(canRegisterPool, targetCredits, strategy);
    const selected = planResult.picks || [];
    const usedCredits = planResult.usedCredits || 0;

    actionPlan.innerHTML = selected.length
      ? `<div class="cpanel mb-0"><div class="cp-h"><span class="cp-t">${T.actionPlan}</span><span class="pill-status pill-g fs-10"><span class="pill-dot"></span>${strategy === 'balanced' ? T.balanced : T.maxImp} • ${usedCredits}/${targetCredits} ${T.ch}</span></div><div class="cp-b" style="padding:8px 12px">${selected.map((c, i) => `<div class="plan-item"><div><div class="title">${esc(planCode(c))}</div><div class="sub">${T.impShort} ${Number(c.importance_score || 0).toFixed(1)} • ${T.termShort}${c.programme_term ?? '-'} • ${c.credit_hours ?? '-'} ${T.ch}</div></div><span class="pill-status pill-g fs-10"><span class="pill-dot"></span>#${i + 1}</span></div>`).join('')}</div></div>`
      : '';

    container.innerHTML = terms.map((termObj) => {
      let rows = Array.isArray(termObj.courses) ? termObj.courses : [];
      if (studentPlanFilterMode === 'can-only') {
        rows = rows.filter((c) => c.status === 'not_taken' && c.can_register);
      } else if (studentPlanFilterMode === 'locked-only') {
        rows = rows.filter((c) => c.status === 'not_taken' && !c.can_register);
      }
      if (studentPlanBlockedBy) {
        rows = rows.filter((c) => Array.isArray(c.missing_prereqs) && c.missing_prereqs.includes(studentPlanBlockedBy));
      }
      if (studentPlanSortMode === 'importance') {
        rows = rows.slice().sort((a, b) => Number(b.importance_score || 0) - Number(a.importance_score || 0));
      } else if (studentPlanSortMode === 'status') {
        const rank = { passed: 0, studying: 1, not_taken: 2 };
        rows = rows.slice().sort((a, b) => (rank[a.status] ?? 9) - (rank[b.status] ?? 9));
      } else if (studentPlanSortMode === 'code') {
        rows = rows.slice().sort((a, b) => String(a.course_code).localeCompare(String(b.course_code)));
      }

      const total = rows.length;
      const passedN = rows.filter((c) => c.status === 'passed').length;
      const studyingN = rows.filter((c) => c.status === 'studying').length;
      const canN = rows.filter((c) => c.status === 'not_taken' && c.can_register).length;
      const lockedN = rows.filter((c) => c.status === 'not_taken' && !c.can_register).length;

      const tbody = rows.length
        ? rows.map((c) => {
            let cls = '';
            if (c.status === 'passed') cls = 'status-passed';
            else if (c.status === 'studying') cls = 'status-studying';
            else if (c.status === 'not_taken' && c.can_register) cls = 'status-can-register';
            const prereqText = (c.prerequisites || []).join(', ') || '-';
            const missingText = (c.missing_prereqs || []).join(', ');
            const statusBadge = c.status === 'passed'
              ? `<span class="pill-status pill-g"><span class="pill-dot"></span>${T.passed}</span>`
              : c.status === 'studying'
              ? `<span class="pill-status pill-b"><span class="pill-dot"></span>${T.studying}</span>`
              : c.can_register
              ? `<span class="pill-status pill-g can-register-pill"><span class="pill-dot"></span>${T.canRegisterShort}</span>`
              : `<span class="pill-status pill-r"><span class="pill-dot"></span>${T.locked}</span>`;
            const importanceNum = Number(c.importance_score || 0);
            const importance = importanceNum.toFixed(2);
            const impClass = importanceNum >= 2 ? 'importance-high' : importanceNum >= 1 ? 'importance-mid' : 'importance-low';
            const prereqCell = missingText ? `${prereqText}<div class="missing-prereq mt-1">${T.missing}: ${missingText}</div>` : prereqText;
            const rowPayload = encodeURIComponent(JSON.stringify({
              course_code: c.course_code,
              electives: c.electives,
              credit_hours: c.credit_hours,
              programme_term: c.programme_term,
              status: c.status,
              can_register: c.can_register,
              prerequisites: c.prerequisites || [],
              missing_prereqs: c.missing_prereqs || [],
              importance_score: c.importance_score || 0,
            }));
            return `<tr class="cr-row ${cls} course-row" data-course-json="${rowPayload}"><td><span class="cr-id">${esc(planCode(c))}</span></td><td class="font-mono" style="font-size:12px">${c.credit_hours ?? '-'}</td><td>${statusBadge}</td><td class="fs-11">${prereqCell}</td><td class="${impClass}">${importance}</td></tr>`;
          }).join('')
        : `<tr><td colspan="5" class="empty-note">${T.noCoursesThisTerm}</td></tr>`;

      const compactClass = studentPlanCompact ? 'table-compact' : '';
      return `<details class="term-details" ${studentPlanExpandAll ? 'open' : ''}><summary class="term-summary"><div class="term-header-sticky"><h4>${T.termSection(termObj.term)}</h4><div class="d-flex" style="gap:5px; margin-inline-start:auto">${passedN ? `<span class="pill-status pill-g fs-10"><span class="pill-dot"></span>${passedN}</span>` : ''}${studyingN ? `<span class="pill-status pill-b fs-10"><span class="pill-dot"></span>${studyingN}</span>` : ''}${canN ? `<span class="pill-status pill-g fs-10" style="background:rgba(0,174,218,0.08); color:var(--sky); border-color:rgba(0,174,218,0.16)"><span class="pill-dot"></span>${canN}</span>` : ''}${lockedN ? `<span class="pill-status pill-r fs-10"><span class="pill-dot"></span>${lockedN}</span>` : ''}</div></div></summary><div style="padding:0 12px 12px"><table class="tbl-card mb-0 ${compactClass}" style="border-spacing:0 4px"><thead><tr><th scope="col">${T.course}</th><th scope="col">${T.ch}</th><th scope="col">${T.status}</th><th scope="col">${T.prerequisites}</th><th scope="col">${T.imp}</th></tr></thead><tbody>${tbody}</tbody></table></div></details>`;
    }).join('');

    bindCourseRowClicks();
    renderCourseDrawer();
  }

  function updateFilterPressed(activeId) {
    ['spShowAll', 'spShowCanOnly', 'spShowLockedOnly'].forEach(id => {
      const el = q(id);
      if (el) el.setAttribute('aria-pressed', id === activeId ? 'true' : 'false');
    });
  }
  q('spShowAll').onclick = () => {
    studentPlanFilterMode = 'all';
    studentPlanFocusedTerm = null;
    studentPlanBlockedBy = null;
    updateFilterPressed('spShowAll');
    renderStudentPlanTerms();
  };
  q('spShowCanOnly').onclick = () => {
    studentPlanFilterMode = 'can-only';
    studentPlanFocusedTerm = null;
    studentPlanBlockedBy = null;
    updateFilterPressed('spShowCanOnly');
    renderStudentPlanTerms();
  };
  q('spShowLockedOnly').onclick = () => {
    studentPlanFilterMode = 'locked-only';
    studentPlanFocusedTerm = null;
    studentPlanBlockedBy = null;
    updateFilterPressed('spShowLockedOnly');
    renderStudentPlanTerms();
  };
  q('spFocusNext').onclick = () => {
    if (!studentPlanData) return;
    studentPlanFilterMode = 'all';
    studentPlanBlockedBy = null;
    studentPlanFocusedTerm = detectNextSuggestedTerm(studentPlanData.terms || []);
    renderStudentPlanTerms();
  };
  q('spSortImportance').onclick = () => {
    studentPlanSortMode = studentPlanSortMode === 'importance' ? 'term' : 'importance';
    q('spSortImportance').textContent = studentPlanSortMode === 'importance' ? T.importance + ' ✓' : T.importance;
    renderStudentPlanTerms();
  };
  q('spSortStatus').onclick = () => {
    studentPlanSortMode = studentPlanSortMode === 'status' ? 'term' : 'status';
    q('spSortStatus').textContent = studentPlanSortMode === 'status' ? T.statusSort + ' ✓' : T.statusSort;
    renderStudentPlanTerms();
  };
  q('spSortCode').onclick = () => {
    studentPlanSortMode = studentPlanSortMode === 'code' ? 'term' : 'code';
    q('spSortCode').textContent = studentPlanSortMode === 'code' ? T.code + ' ✓' : T.code;
    renderStudentPlanTerms();
  };
  q('spCompact').onclick = () => {
    studentPlanCompact = !studentPlanCompact;
    q('spCompact').textContent = studentPlanCompact ? T.compact + ' ✓' : T.compact;
    renderStudentPlanTerms();
  };
  q('spBuildTargetPlan').onclick = () => {
    if (!studentPlanData) return;
    renderStudentPlanTerms();
  };
  q('spTargetCredits').onchange = () => {
    if (!studentPlanData) return;
    renderStudentPlanTerms();
  };
  q('spTargetStrategy').onchange = () => {
    if (!studentPlanData) return;
    renderStudentPlanTerms();
  };
  q('spExpandAll').onclick = () => {
    studentPlanExpandAll = true;
    renderStudentPlanTerms();
  };
  q('spCollapseAll').onclick = () => {
    studentPlanExpandAll = false;
    renderStudentPlanTerms();
  };
  q('spPrintPdf').onclick = () => window.print();

  q('loadStudentPlan').onclick = async () => {
    const studentId = q('studentIdInput').value;
    const container = q('studentPlanTerms');
    const meta = q('studentPlanMeta');
    if (!container || !meta) return;
    if (!studentId) {
      meta.textContent = T.enterStudentFirst;
      return;
    }

      showSkeleton('planTable', 4);
    q('loadStudentPlan').disabled = true;
    q('loadStudentPlan').innerHTML = `<span class="i i-sm" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/></svg></span>${T.loading}`;
    container.innerHTML = `<div class="empty-note">${T.loadingPlanMatrix}</div>`;

    let res, data;
    try {
      res = await fetch(`/report/student-plan/?student_id=${encodeURIComponent(studentId)}`);
      data = await res.json();
    } catch (err) {
      meta.textContent = T.failedLoadPlan;
      container.innerHTML = `<div class="empty-note">${T.failedRenderPlan}</div>`;
      q('studentPlanRiskAlerts').innerHTML = '';
      q('studentPlanTopImportant').innerHTML = '';
      q('studentPlanHints').innerHTML = '';
      q('studentPlanActionPlan').innerHTML = '';
      studentPlanSelectedCourse = null;
      renderCourseDrawer();
      q('studentPlanMetrics').classList.add('d-none');
      q('studentPlanActions').classList.add('d-none');
      q('studentPlanLegend').classList.add('d-none');
      q('studentEmptyState').style.display = '';
      q('loadStudentPlan').disabled = false;
      q('loadStudentPlan').innerHTML = `<span class="i i-sm" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/></svg></span>${T.loadPlanBtn}`;
      notify.error(T.failedLoadPlan, err.message || String(err));
      return;
    }

    if (!res.ok || !Array.isArray(data.terms)) {
      meta.textContent = preciseError(res, data, T.failedLoadPlan);
      container.innerHTML = `<div class="empty-note">${preciseError(res, data, T.failedRenderPlan)}</div>`;
      q('studentPlanRiskAlerts').innerHTML = '';
      q('studentPlanTopImportant').innerHTML = '';
      q('studentPlanHints').innerHTML = '';
      q('studentPlanActionPlan').innerHTML = '';
      studentPlanSelectedCourse = null;
      renderCourseDrawer();
      q('studentPlanMetrics').classList.add('d-none');
      q('studentPlanActions').classList.add('d-none');
      q('studentPlanLegend').classList.add('d-none');
      q('studentEmptyState').style.display = '';
      q('loadStudentPlan').disabled = false;
      q('loadStudentPlan').innerHTML = `<span class="i i-sm" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/></svg></span>${T.loadPlanBtn}`;
      return;
    }

    studentPlanData = data;
    studentPlanFilterMode = 'all';
    studentPlanFocusedTerm = null;
    studentPlanSortMode = 'term';
    studentPlanCompact = false;
    studentPlanExpandAll = false;
    studentPlanSelectedCourse = null;
    q('spSortImportance').textContent = T.importance;
    q('spSortStatus').textContent = T.statusSort;
    q('spSortCode').textContent = T.code;
    q('spCompact').textContent = T.compact;
    q('spTargetCredits').value = '18';
    q('spTargetStrategy').value = 'max';

    meta.textContent = T.studentMeta(data.student_id, data.program);
    const passed = data.summary?.passed ?? 0;
    const studying = data.summary?.studying ?? 0;
    const canReg = data.summary?.not_taken_can_register ?? 0;
    const locked = data.summary?.not_taken_locked ?? 0;
    const total = passed + studying + canReg + locked || 1;
    q('spPassed').textContent = String(passed);
    q('spStudying').textContent = String(studying);
    q('spCan').textContent = String(canReg);
    q('spLocked').textContent = String(locked);

    /* Generate sparklines from term distribution */
    function fillSpark(id, values) {
      const el = q(id); if (!el) return;
      const mx = Math.max(...values, 1);
      el.innerHTML = values.map(v => `<div class="b" style="height:${Math.round((v/mx)*100)}%"></div>`).join('');
    }
    const termStats = (data.terms || []).map(t => {
      const cs = t.courses || [];
      return { p: cs.filter(c=>c.status==='passed').length, s: cs.filter(c=>c.status==='studying').length, cr: cs.filter(c=>c.status==='not_taken'&&c.can_register).length, l: cs.filter(c=>c.status==='not_taken'&&!c.can_register).length };
    });
    fillSpark('spSparkPassed', termStats.map(t=>t.p));
    fillSpark('spSparkStudying', termStats.map(t=>t.s));
    fillSpark('spSparkCan', termStats.map(t=>t.cr));
    fillSpark('spSparkLocked', termStats.map(t=>t.l));

    q('studentEmptyState').style.display = 'none';
    q('studentPlanMetrics').classList.remove('d-none');
    q('studentPlanActions').classList.remove('d-none');
    q('studentPlanLegend').classList.remove('d-none');
    q('spCsvExport').href = `/export/student-plan.csv?student_id=${encodeURIComponent(studentId)}`;

    const canCount = Number(data.summary?.not_taken_can_register ?? 0);
    const lockedCount = Number(data.summary?.not_taken_locked ?? 0);
    const hints = Array.isArray(data.blocker_hints) ? data.blocker_hints : [];
    const riskChips = [];
    if (canCount <= 2) {
      riskChips.push(`<span class="alert-chip danger">${T.highRiskAlert(canCount)}</span>`);
    } else if (canCount <= 4) {
      riskChips.push(`<span class="alert-chip warn">${T.lowFlexAlert(canCount)}</span>`);
    }
    if (lockedCount >= 10) {
      riskChips.push(`<span class="alert-chip warn">${T.heavyLockAlert(lockedCount)}</span>`);
    }
    const critical = hints.filter((h) => Number(h.blocks || 0) >= 3).slice(0, 3);
    critical.forEach((h) => {
      riskChips.push(`<span class="alert-chip danger">${T.criticalBlocker(h.course_code, h.blocks)}</span>`);
    });
    q('studentPlanRiskAlerts').innerHTML = riskChips.length
      ? `<div class="fs-11 fw-semibold text-t3 font-mono" style="margin-bottom:6px; letter-spacing:0.04em">${T.riskAlerts}</div><div class="d-flex flex-wrap" style="gap:6px">${riskChips.join('')}</div>`
      : '';


    q('studentPlanHints').innerHTML = hints.length
      ? `<div class="fs-11 fw-semibold text-t3 font-mono" style="margin-bottom:6px; letter-spacing:0.04em">${T.passFirst} <span style="opacity:0.5">${T.clickToFilter}</span></div><div class="d-flex flex-wrap align-items-center" style="gap:6px">${hints.map((h) => `<button type="button" class="hint-chip hint-filter" data-blocker="${h.course_code}"><svg width="10" height="10" viewBox="0 0 24 24" style="fill:none;stroke:currentColor;stroke-width:2.5;stroke-linecap:round;stroke-linejoin:round"><rect x="3" y="11" width="18" height="11" rx="2" ry="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/></svg>${h.course_code} → ${h.blocks}</button>`).join('')}<button type="button" id="clearBlockerFilter" class="fb-dd fs-11" style="padding:4px 12px">${T.clear}</button></div>`
      : '';

    document.querySelectorAll('.hint-filter').forEach((el) => {
      el.addEventListener('click', () => {
        const blocker = el.getAttribute('data-blocker');
        studentPlanBlockedBy = blocker || null;
        studentPlanFilterMode = 'locked-only';
        studentPlanFocusedTerm = null;
        renderStudentPlanTerms();
      });
    });
    const clearBtn = document.getElementById('clearBlockerFilter');
    if (clearBtn) {
      clearBtn.addEventListener('click', () => {
        studentPlanBlockedBy = null;
        renderStudentPlanTerms();
      });
    }

    renderStudentPlanTerms();

    q('loadStudentPlan').disabled = false;
    q('loadStudentPlan').innerHTML = `<span class="i i-sm" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/></svg></span>${T.loadPlanBtn}`;
  };

  const scrapePanel = q('scrape');
  let scrapeAutoTimer = null;
  let scrapeIsRunning = false;
  let scrapeStatusKnown = false;
  let scrapeDatabaseReady = false;
  let scrapeDatabaseCount = null;
  let scrapeDatabaseExcluded = null;
  let scrapeDatabaseRosterToken = '';
  let scrapeSourceRequestId = 0;
  let scrapeStatusRequestId = 0;

  function selectedScrapeSource() {
    return q('scrapeSource')?.value === 'csv' ? 'csv' : 'database';
  }

  function updateScrapeStartAvailability() {
    const startButton = q('scrapeStart');
    if (!scrapePanel || !startButton) return;
    const databaseBlocked = selectedScrapeSource() === 'database' && !scrapeDatabaseReady;
    startButton.disabled = !scrapeStatusKnown || scrapeIsRunning || databaseBlocked;
  }

  async function refreshScrapeSourceSummary() {
    if (!scrapePanel) return;
    const meta = q('scrapeSourceMeta');
    if (!meta) return;
    const requestId = ++scrapeSourceRequestId;
    const requestedSource = selectedScrapeSource();
    scrapeDatabaseReady = false;
    scrapeDatabaseCount = null;
    scrapeDatabaseExcluded = null;
    scrapeDatabaseRosterToken = '';
    updateScrapeStartAvailability();
    if (requestedSource !== 'database') {
      meta.className = 'meta-banner meta-info mb-10';
      meta.textContent = T.csvSourceReady;
      return;
    }

    meta.className = 'meta-banner meta-info mb-10';
    meta.textContent = IS_AR ? 'جارٍ فحص طلاب قاعدة البيانات…' : 'Checking database student roster…';
    try {
      const res = await fetch('/ops/scrape/source-summary/');
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.error || `${T.databaseSourceUnavailable} (${res.status})`);
      }
      if (!data.ok || !data.database) {
        throw new Error(data.error || T.databaseSourceUnavailable);
      }
      if (requestId !== scrapeSourceRequestId || selectedScrapeSource() !== requestedSource) return;
      const summary = data.database;
      scrapeDatabaseCount = Number(summary.valid ?? 0);
      scrapeDatabaseExcluded = Number(summary.excluded ?? 0);
      scrapeDatabaseRosterToken = typeof summary.roster_token === 'string' ? summary.roster_token : '';
      scrapeDatabaseReady = Boolean(summary.ready);
      if (scrapeDatabaseReady && !scrapeDatabaseRosterToken) {
        throw new Error(T.databaseSourceUnavailable);
      }
      if (scrapeDatabaseReady) {
        meta.className = 'meta-banner meta-info mb-10';
        meta.textContent = T.databaseStudentsReady(scrapeDatabaseCount, scrapeDatabaseExcluded);
      } else if (Number(summary.total ?? 0) === 0) {
        meta.className = 'meta-banner meta-danger mb-10';
        meta.textContent = T.databaseStudentsEmpty;
      } else if (Number(summary.valid ?? 0) === 0) {
        meta.className = 'meta-banner meta-danger mb-10';
        meta.textContent = T.databaseStudentsNoneEligible;
      } else {
        meta.className = 'meta-banner meta-danger mb-10';
        meta.textContent = T.databaseStudentsInvalid(Number(summary.invalid ?? 0));
      }
    } catch (err) {
      if (requestId !== scrapeSourceRequestId || selectedScrapeSource() !== requestedSource) return;
      console.error('[refreshScrapeSourceSummary] Request failed:', err);
      scrapeDatabaseReady = false;
      scrapeDatabaseRosterToken = '';
      meta.className = 'meta-banner meta-danger mb-10';
      meta.textContent = T.databaseSourceUnavailable;
    }
    updateScrapeStartAvailability();
  }

  async function syncScrapeSourceUi() {
    if (!scrapePanel) return;
    const isCsv = selectedScrapeSource() === 'csv';
    q('scrapeCsvWrap').classList.toggle('d-none', !isCsv);
    q('scrapeCsv').disabled = !isCsv;
    await refreshScrapeSourceSummary();
  }

  const scrapeSourceSelect = q('scrapeSource');
  if (scrapeSourceSelect) scrapeSourceSelect.onchange = syncScrapeSourceUi;

  function stopScrapeAutoRefresh() {
    if (scrapeAutoTimer !== null) {
      clearInterval(scrapeAutoTimer);
      scrapeAutoTimer = null;
    }
  }

  function startScrapeAutoRefresh() {
    if (!scrapePanel || scrapeAutoTimer !== null) return;
    scrapeAutoTimer = setInterval(async () => {
      const scrapePanelVisible = scrapePanel.classList.contains('active');
      if (!scrapePanelVisible) return;
      await refreshScrapeStatus();
    }, 3000);
  }

  async function refreshScrapeStatus() {
    if (!scrapePanel) return;
    const requestId = ++scrapeStatusRequestId;
    let res, data;
    try {
      res = await fetch('/ops/scrape/status/');
      data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.error || `${T.scrapeStatusUnavailable} (${res.status})`);
      }
      if (typeof data.running !== 'boolean') {
        throw new Error(T.scrapeStatusUnavailable);
      }
      if (requestId !== scrapeStatusRequestId) return;
    } catch (err) {
      if (requestId !== scrapeStatusRequestId) return;
      console.error('[refreshScrapeStatus] Request failed:', err);
      scrapeStatusKnown = false;
      updateScrapeStartAvailability();
      q('scrapeStop').disabled = true;
      const statusMeta = q('scrapeMeta');
      statusMeta.className = 'meta-banner meta-danger meta-mono mb-10';
      statusMeta.textContent = T.scrapeStatusUnavailable;
      stopScrapeAutoRefresh();
      notify.error(T.failedRefreshScrape, err.message || String(err));
      return;
    }

    scrapeStatusKnown = true;
    scrapeIsRunning = Boolean(data.running);

    const hasFailureTrace = typeof data.log_tail === 'string' && data.log_tail.includes('Traceback');
    let statusHtml = '<span class="status-dot status-stopped"></span>' + T.idle;
    if (data.running) {
      statusHtml = '<span class="status-dot status-running"></span>' + T.scrapeRunning;
    } else if (data.last_action === 'failed' || hasFailureTrace) {
      statusHtml = '<span class="status-dot status-failed"></span>' + T.scrapeFailed;
    }

    q('scrapeMetricStatus').innerHTML = statusHtml;
    q('scrapeMetricPid').textContent = String(data.pid ?? '-');
    q('scrapeMetricStarted').textContent = String(data.started_at ?? '-');
    q('scrapeMetricStopped').textContent = String(data.stopped_at ?? '-');

    const statusMeta = q('scrapeMeta');
    if (data.running && data.process_control_available === false) {
      statusMeta.className = 'meta-banner meta-warn meta-mono mb-10';
      statusMeta.textContent = T.scrapeControlUnavailable;
    } else {
      statusMeta.className = 'meta-banner meta-info meta-mono mb-10';
      statusMeta.textContent = T.scrapeStatusLine(T.scrapeAction(data.last_action ?? '-'), data.log_path ?? '-');
    }
    q('scrapeUpdatedAt').textContent = `${T.lastUpdate}: ${new Date().toLocaleTimeString(IS_AR ? 'ar-SA' : 'en-US')}`;
    const logEl = q('scrapeOut');
    const rawLog = data.log_tail || '';
    if (!rawLog) {
      logEl.innerHTML = `<span class="scrape-term-empty">${T.noLogsYet}</span>`;
    } else {
      /* esc() from shared-utils.js handles HTML entities */
      logEl.innerHTML = rawLog.split('\n').map(line => {
        const l = esc(line);
        /* colorize timestamps like [HH:MM:SS] or [YYYY-MM-DD HH:MM:SS] */
        let colored = l.replace(/^(\[[\d\-: ]+\])/, '<span class="t-ts">$1</span>');
        /* colorize success markers */
        colored = colored.replace(/(✓|OK|SUCCESS|DONE|completed)/gi, '<span class="t-ok">$1</span>');
        /* colorize error/fail markers */
        colored = colored.replace(/(✗|ERROR|FAIL|Traceback|Exception|timeout)/gi, '<span class="t-er">$1</span>');
        /* colorize warnings */
        colored = colored.replace(/(WARNING|WARN|retry|retrying)/gi, '<span class="t-wrn">$1</span>');
        /* highlight numbers like counts 423/764 */
        colored = colored.replace(/(\d+)\s*\/\s*(\d+)/g, '<span class="t-hl">$1</span>/$2');
        return '<div>' + colored + '</div>';
      }).join('');
    }
    if (data.running) {
      logEl.scrollTop = logEl.scrollHeight;
    }

    updateScrapeStartAvailability();
    q('scrapeStop').disabled = !scrapeIsRunning || data.process_control_available === false;

    const historyBody = document.querySelector('#scrapeHistoryTable tbody');
    if (historyBody) {
      const history = Array.isArray(data.history) ? data.history : [];
      const cntEl = document.getElementById('scrapeHistoryCnt');
      const pagerEl = document.getElementById('scrapeHistPager');
      if (history.length === 0) {
        historyBody.innerHTML = `<tr><td colspan="5"><div class="empty-state"><span class="i empty-icon-muted"><svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg></span><div class="empty-title">${T.noScrapeHistory}</div><div class="empty-hint">${T.runScrapeHint}</div></div></td></tr>`;
        if (cntEl) cntEl.textContent = '0';
        if (pagerEl) pagerEl.classList.add('d-none');
      } else {
        const allRows = history.slice().reverse().map((h) => {
          const evt = String(h.event ?? '-');
          const evtPill = evt === 'started' ? 'pill-g' : evt === 'stopped' ? 'pill-a' : evt === 'failed' ? 'pill-r' : 'pill-b';
          const evtLabel = evt === 'started' ? T.started : evt === 'stopped' ? T.stopped : evt === 'failed' ? T.failed : T.scrapeAction(evt);
          let source = '-';
          if (h.student_source === 'database') {
            const count = h.student_count === null || h.student_count === undefined ? '' : ` (${h.student_count})`;
            source = `${T.databaseStudents}${count}`;
          } else if (h.student_source === 'csv' || h.students_csv) {
            source = h.students_csv || T.csvDefault;
          }
          if (h.read_term) source = `${h.read_term} · ${source}`;
          return `<tr class="cr-row"><td class="font-mono fs-11 text-t3">${esc(h.at ?? '-')}</td><td><span class="pill ${evtPill} fs-11" style="padding:3px 10px"><span class="pill-dot" style="width:6px;height:6px;border-radius:50%;display:inline-block;margin-inline-end:5px;background:currentColor;opacity:0.5"></span>${esc(evtLabel)}</span></td><td class="font-mono">${esc(h.pid ?? '-')}</td><td>${esc(h.concurrency ?? '-')}</td><td class="font-mono fs-11" style="max-width:200px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap">${esc(source)}</td></tr>`;
        });
        if (cntEl) cntEl.textContent = history.length;
        /* ── Paginate scrape history (5 rows per page) ── */
        const PER_PAGE = 5;
        const total = allRows.length;
        const pages = Math.ceil(total / PER_PAGE);
        let curPage = 1;
        const prevBtn = document.getElementById('shPrev');
        const nextBtn = document.getElementById('shNext');
        const pageNum = document.getElementById('shPageNum');
        const pageStart = document.getElementById('shPageStart');
        const pageEnd = document.getElementById('shPageEnd');
        const pageTotal = document.getElementById('shPageTotal');
        function renderHistPage() {
          const start = (curPage - 1) * PER_PAGE;
          const end = Math.min(start + PER_PAGE, total);
          historyBody.innerHTML = allRows.slice(start, end).join('');
          if (pageStart) pageStart.textContent = start + 1;
          if (pageEnd) pageEnd.textContent = end;
          if (pageTotal) pageTotal.textContent = total;
          if (pageNum) pageNum.textContent = curPage + ' / ' + pages;
          if (prevBtn) prevBtn.disabled = curPage <= 1;
          if (nextBtn) nextBtn.disabled = curPage >= pages;
        }
        if (pagerEl) {
          pagerEl.classList.toggle('d-none', pages <= 1);
          if (prevBtn) prevBtn.onclick = () => { if (curPage > 1) { curPage--; renderHistPage(); } };
          if (nextBtn) nextBtn.onclick = () => { if (curPage < pages) { curPage++; renderHistPage(); } };
        }
        renderHistPage();
      }
    }

    if (data.running) {
      startScrapeAutoRefresh();
    } else {
      stopScrapeAutoRefresh();
    }
  }

  const scrapeStartButton = q('scrapeStart');
  if (scrapeStartButton) scrapeStartButton.onclick = async () => {
    const concurrency = Number(q('scrapeConcurrency').value || '2');
    if (!Number.isInteger(concurrency) || concurrency < 1 || concurrency > 8) {
      notify.error(T.invalidConcurrency);
      return;
    }
    const readTerm = q('scrapeTerm').value;
    const studentSource = selectedScrapeSource();
    const studentsCsv = studentSource === 'csv' ? (q('scrapeCsv').value || '') : '';
    if (studentSource === 'database' && !scrapeDatabaseReady) {
      notify.error(T.databaseSourceUnavailable);
      await refreshScrapeSourceSummary();
      return;
    }
    const sourceDescription = studentSource === 'database'
      ? `${T.databaseStudents}: ${T.databaseRosterDescription(scrapeDatabaseCount, scrapeDatabaseExcluded)}`
      : `${T.csvSource}: ${studentsCsv || T.csvDefault}`;

    const ok = await dlg.confirm({
      title: T.startScrapeTitle,
      body: `<p>${T.startScrapeBody}</p>
             <p><strong>${T.readTermLabel}</strong> <bdi>${esc(readTerm)}</bdi><br>
             <strong>${T.concurrencyLabel}</strong> ${concurrency}<br>
             <strong>${T.sourceLabel}</strong> ${esc(sourceDescription)}</p>`,
      confirmText: T.startScraping,
      cancelText: T.cancel,
      kind: 'info',
    });
    if (!ok) return;

    scrapeStatusKnown = false;
    updateScrapeStartAvailability();
    q('scrapeStop').disabled = true;
    try {
      const res = await fetch('/ops/scrape/start/', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/x-www-form-urlencoded;charset=UTF-8',
          'X-CSRFToken': csrfToken,
        },
        body: new URLSearchParams({
          concurrency: String(concurrency),
          read_term: readTerm,
          student_source: studentSource,
          students_csv: studentsCsv,
          database_roster_token: studentSource === 'database' ? scrapeDatabaseRosterToken : '',
        }),
      });
      const data = await res.json();
      q('scrapeMeta').textContent = JSON.stringify(data, null, 2);
      if (!res.ok) notify.error(T.failedStartScrape(data.error || res.statusText));
    } catch (err) {
      q('scrapeMeta').textContent = T.failedStartScrape(err);
      notify.error(T.failedStartScrapeTitle, err.message || String(err));
    }
    await Promise.all([refreshScrapeStatus(), syncScrapeSourceUi()]);
  };

  const scrapeStopButton = q('scrapeStop');
  if (scrapeStopButton) scrapeStopButton.onclick = async () => {
    const ok = await dlg.confirm({
      title: T.stopScrapeTitle,
      body: `<p>${T.stopScrapeBody}</p>`,
      confirmText: T.stopScraping,
      kind: 'warning',
    });
    if (!ok) return;

    scrapeStatusKnown = false;
    updateScrapeStartAvailability();
    scrapeStopButton.disabled = true;
    try {
      const res = await fetch('/ops/scrape/stop/', {
        method: 'POST',
        headers: { 'X-CSRFToken': csrfToken },
      });
      const data = await res.json();
      q('scrapeMeta').textContent = JSON.stringify(data, null, 2);
      if (!res.ok) notify.error(T.failedStopScrape(data.error || res.statusText));
    } catch (err) {
      q('scrapeMeta').textContent = T.failedStopScrape(err);
      notify.error(T.failedStopScrapeTitle, err.message || String(err));
    }
    await refreshScrapeStatus();
  };

  /* ── Oracle Student List Generator ──────────────────────────── */
  const oracleStudentsButton = q('oracleStudentsBtn');
  if (oracleStudentsButton) oracleStudentsButton.onclick = async () => {
    const fileInput = q('oracleStudentsFile');
    const program = q('oracleStudentsProgram').value.trim();
    const section = q('oracleStudentsSection').value.trim();
    const resultEl = q('oracleStudentsResult');

    if (!fileInput.files.length) {
      notify.error(T.oracleSelectFile);
      return;
    }
    if (!program || !section) {
      notify.error(T.oracleProgramSection);
      return;
    }

    const fd = new FormData();
    fd.append('file', fileInput.files[0]);
    fd.append('program', program);
    fd.append('section', section);

    q('oracleStudentsBtn').disabled = true;
    resultEl.classList.remove('d-none');
    resultEl.textContent = T.parsing;

    try {
      const res = await fetch('/ops/scrape/oracle-students-csv/', {
        method: 'POST',
        headers: { 'X-CSRFToken': csrfToken },
        body: fd,
      });
      const data = await res.json();
      if (data.ok) {
        resultEl.textContent = T.oracleGenerated(data.count, data.path, data.skipped);
        // The generated file is an explicit CSV scrape source.
        q('scrapeSource').value = 'csv';
        await syncScrapeSourceUi();
        q('scrapeCsv').value = data.path;
        notify.success(T.studentListGenerated(data.count));
      } else {
        resultEl.textContent = `❌ ${data.error}`;
        notify.error(data.error);
      }
    } catch (err) {
      resultEl.textContent = `❌ ${err.message || err}`;
      notify.error(T.failedGenerateCsv, err.message || String(err));
    } finally {
      q('oracleStudentsBtn').disabled = false;
    }
  };

  function toast(message, ok = true) {
    /* Proxy to new notify engine */
    if (ok) notify.success(message);
    else    notify.error(message);
  }

  function requireFields(fieldIds, metaId, label) {
    const missing = fieldIds.filter((id) => !(String(q(id)?.value || '').trim()));
    if (!missing.length) return true;
    const msg = T.missingRequired(label, missing.map(T.requiredFieldName).join(T.listSep));
    const meta = q(metaId);
    /* A successful run hides its banner; a later validation failure has to
       bring it back or the message lands in a hidden element. */
    if (meta) { meta.textContent = msg; meta.classList.remove('d-none'); }
    toast(msg, false);
    return false;
  }

  async function fetchJsonWithRetry(url, retries = 2, delayMs = 350) {
    let lastNetworkErr = null;

    for (let attempt = 0; attempt <= retries; attempt++) {
      let res;
      try {
        res = await fetch(url);           /* only throws on actual network failure */
      } catch (networkErr) {
        /* Real network failure (offline, DNS, CORS) — worth retrying */
        lastNetworkErr = networkErr;
        if (attempt < retries) await new Promise((r) => setTimeout(r, delayMs * (attempt + 1)));
        continue;
      }

      /* We got an HTTP response — parse it regardless of status */
      let data = null;
      const ct = res.headers.get('content-type') || '';
      if (ct.includes('application/json') || ct.includes('text/json')) {
        try { data = await res.json(); } catch { /* JSON parse failed despite content-type */ }
      } else {
        /* Server sent non-JSON (HTML error page, plain text, etc.) */
        let body = '';
        try { body = await res.text(); } catch { /* ignore */ }
        /* Synthesise a data object with enough info for preciseError to surface */
        const snippet = body.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim().slice(0, 300);
        data = {
          error: `HTTP ${res.status} ${res.statusText}${snippet ? ': ' + snippet : ''}`,
          _raw_status: res.status,
          _raw_body: snippet,
        };
      }

      return { res, data };    /* always return — never retry HTTP errors */
    }

    /* Only reach here on repeated genuine network failures */
    throw lastNetworkErr || new Error(T.networkRetriesFailed);
  }

  function preciseError(res, data, fallback, err) {
    const status = Number(res?.status || 0);
    const apiMsg = (data && (data.error || data.message || data.detail)) ? String(data.error || data.message || data.detail) : '';
    const errMsg = err ? String(err) : '';
    const reason = String(data?.reason_code || '');

    let msg = apiMsg || errMsg || fallback;

    if (status === 403 && msg.toLowerCase().includes('csrf')) {
      msg = T.csrfBlocked;
    } else if (status === 400 && !apiMsg) {
      msg = T.invalidParams(fallback);
    } else if (status === 404) {
      msg = T.endpointNotFound(fallback);
    } else if (status >= 500 && !apiMsg) {
      msg = T.serverError(status, fallback);
    }

    const remediationByReason = {
      PROGRAM_SCOPE_MISSING_PROGRAM: T.remPickProgram,
      PROGRAM_SCOPE_OUTSIDE_ALLOWED: T.remChooseProgram,
      STUDENT_SCOPE_ADVISOR_MISMATCH: T.remAdvisorMismatch,
      STUDENT_SCOPE_DEPARTMENT_MISMATCH: T.remDeptMismatch,
      STUDENT_SCOPE_NOT_FOUND: T.remStudentNotFound,
    };
    const allowed = Array.isArray(data?.allowed_programs) ? data.allowed_programs : [];
    if (reason && remediationByReason[reason]) {
      msg = `${msg} ${T.remediation}: ${remediationByReason[reason]}`;
      if (allowed.length) msg += ` ${T.allowed}: ${allowed.join(', ')}`;
    } else if (status === 403) {
      msg = `${msg} ${T.remediation}: ${T.verifyScope}`;
    }

    return status ? `${msg} [HTTP ${status}${reason ? ` | ${reason}` : ''}]` : msg;
  }

  /* ── DB Admin JS → moved to standalone page at /db-admin/ ── */


  q('dbgRun').onclick = async () => {
    if (!requireFields(['dbgYear','dbgSemester'], 'dbgMeta', T.debugReport)) return;
    const btn = q('dbgRun');
    btn.disabled = true;
    btn.innerHTML = '<span class="i i-sm" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M5 12h14M12 5l7 7-7 7"/></svg></span>' + T.running;
    const url = `/report/recommendation-debug/?year=${encodeURIComponent(q('dbgYear').value)}&semester=${encodeURIComponent(q('dbgSemester').value)}&section=${encodeURIComponent(q('dbgSection').value)}&program=${encodeURIComponent(q('dbgProgram').value)}&join_years=${encodeURIComponent(q('dbgJoin').value)}&limit=${encodeURIComponent(q('dbgLimit').value)}&mode=${encodeURIComponent(q('dbgMode').value)}`;
    q('dbgCsv').href = `/export/recommendation-debug.csv?year=${encodeURIComponent(q('dbgYear').value)}&semester=${encodeURIComponent(q('dbgSemester').value)}&section=${encodeURIComponent(q('dbgSection').value)}&program=${encodeURIComponent(q('dbgProgram').value)}&join_years=${encodeURIComponent(q('dbgJoin').value)}&limit=${encodeURIComponent(q('dbgLimit').value)}&mode=${encodeURIComponent(q('dbgMode').value)}`;
    q('dbgXlsx').href = `/export/recommendation-debug.xlsx?year=${encodeURIComponent(q('dbgYear').value)}&semester=${encodeURIComponent(q('dbgSemester').value)}&section=${encodeURIComponent(q('dbgSection').value)}&program=${encodeURIComponent(q('dbgProgram').value)}&join_years=${encodeURIComponent(q('dbgJoin').value)}&limit=${encodeURIComponent(q('dbgLimit').value)}&mode=${encodeURIComponent(q('dbgMode').value)}`;
    const tbody = document.querySelector('#dbgTable tbody');
    if (!tbody) return;

    let res, data;
    try {
      ({ res, data } = await fetchJsonWithRetry(url));
    } catch (err) {
      tbody.innerHTML = `<tr><td colspan="7" class="text-danger">${T.networkErrorDebug}</td></tr>`;
      q('dbgMeta').textContent = preciseError(null, null, T.unableLoadDebug, err);
      q('dbgMeta').className = 'meta-banner meta-danger';
      q('dbgSummary').classList.add('d-none');
      toast(T.debugFailed, false);
      btn.disabled = false;
      btn.innerHTML = '<span class="i i-sm" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M5 12h14M12 5l7 7-7 7"/></svg></span>' + T.run;
      return;
    }

    if (!res.ok || !Array.isArray(data.items)) {
      tbody.innerHTML = `<tr><td colspan="7" class="text-danger">${T.failedLoadDebug}</td></tr>`;
      q('dbgMeta').textContent = preciseError(res, data, T.failedLoadDebug);
      q('dbgMeta').className = 'meta-banner meta-warn';
      q('dbgSummary').classList.add('d-none');
      btn.disabled = false;
      btn.innerHTML = '<span class="i i-sm" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M5 12h14M12 5l7 7-7 7"/></svg></span>' + T.run;
      return;
    }
    /* The count is the summary line's first figure; section, program, join and
       mode are the filter inputs directly above, unchanged since the run. */
    q('dbgMeta').textContent = '';
    q('dbgMeta').className = 'meta-banner meta-info d-none';
    const withRec = (data.items || []).filter((x) => (x.recommended_courses || []).length > 0).length;
    q('dbgCount').textContent = String(data.count || 0);
    q('dbgWithRec').textContent = String(withRec);
    q('dbgWithoutRec').textContent = String((data.count || 0) - withRec);
    q('dbgSummary').classList.remove('d-none');
    if (q('dbgTableCnt')) q('dbgTableCnt').textContent = String(data.count || 0);
    tbody.innerHTML = data.items.map((x) => {
      const tracePayload = encodeURIComponent(JSON.stringify(x.recommendation_details || []));
      const summary = T.debugSummary(x.student_id, x.program, x.real_term, x.next_term, (x.recommended_courses || []).join(', ') || '-');
      const recList = (x.recommended_courses || []);
      const recHtml = recList.length ? recList.map(r => `<span class="pill-status pill-g fs-10" style="margin:1px"><span class="pill-dot"></span>${r}</span>`).join('') : '<span class="text-t3 fs-11">—</span>';
      return `<tr class="cr-row">
        <td><span class="cr-id">${x.student_id}</span></td>
        <td class="font-mono" style="font-size:12px">${x.program}</td>
        <td class="font-mono fs-11">${x.real_term} → ${x.next_term}</td>
        <td class="fs-11">${(x.passed || []).slice(0,4).join(', ')}${(x.passed || []).length > 4 ? ' ...' : ''}</td>
        <td class="fs-11">${(x.studying || []).join(', ') || '-'}</td>
        <td>${recHtml}</td>
        <td style="white-space:nowrap"><div class="trace-actions"><button type="button" class="trace-btn trace-btn-view dbg-trace" data-trace="${tracePayload}" title="${T.viewTrace}"><span class="i" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/></svg></span>${T.view}</button><button type="button" class="trace-btn trace-btn-copy dbg-copy" data-summary="${encodeURIComponent(summary)}" title="${T.copySummary}"><span class="i" aria-hidden="true"><svg viewBox="0 0 24 24"><rect x="9" y="9" width="13" height="13" rx="2" ry="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg></span>${T.copy}</button></div></td>
      </tr>`;
    }).join('') || `<tr><td colspan="7" class="empty-note">${T.noStudentsMatched}</td></tr>`;

    document.querySelectorAll('.dbg-trace').forEach((b) => {
      b.addEventListener('click', () => {
        const raw = b.getAttribute('data-trace') || '';
        const body = q('debugTraceBody');
        if (!body) return;
        let items = [];
        try { items = JSON.parse(decodeURIComponent(raw)); } catch {}
        body.innerHTML = Array.isArray(items) && items.length
          ? items.map((it) => `<div class="plan-item"><div class="title">${it.course_code}</div><div class="sub">${T.prereqsLbl}: ${esc((it.prerequisites || []).join(', ') || T.none)}</div><div class="sub">${it.prerequisite_status && it.prerequisite_status.length ? it.prerequisite_status.map((s) => `<span class="pill-status ${s.status === 'PASSED' ? 'pill-g' : s.status === 'STUDYING' ? 'pill-b' : 'pill-r'} fs-10" style="margin:1px"><span class="pill-dot"></span>${s.prerequisite}: ${esc(T.traceStatus(s.status))}</span>`).join(' ') : T.noPrereqStatus}</div></div>`).join('')
          : `<div class="empty-note">${T.noTraceDetails}</div>`;
        const modalEl = q('debugTraceModal');
        if (modalEl) openDlgModal(modalEl);
      });
    });
    document.querySelectorAll('.dbg-copy').forEach((b) => {
      b.addEventListener('click', async () => {
        const s = decodeURIComponent(b.getAttribute('data-summary') || '');
        await navigator.clipboard.writeText(s);
        b.classList.add('copied');
        const orig = b.innerHTML;
        b.innerHTML = '<span class="i i-xxs"><svg viewBox="0 0 24 24"><path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/><polyline points="22 4 12 14.01 9 11.01"/></svg></span>' + T.copiedBang;
        setTimeout(() => { b.innerHTML = orig; b.classList.remove('copied'); }, 1500);
        toast(T.debugCopied, true);
      });
    });

    toast(T.debugLoaded, true);
    btn.disabled = false;
    btn.innerHTML = '<span class="i i-sm" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M5 12h14M12 5l7 7-7 7"/></svg></span>' + T.run;
    paginateTable('dbgTable', 'dbgPager', 25);
  };

  /* ── Conflict Matrix ── */
  q('cmRun').onclick = async () => {
    if (!requireFields(['cmYear','cmSemester'], 'cmMeta', T.conflictMatrix)) return;
    const btn = q('cmRun');
    btn.disabled = true;
    btn.innerHTML = '<span class="i i-sm" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/><polyline points="22 4 12 14.01 9 11.01"/></svg></span>' + T.loading;

    const url = `/report/conflict-matrix/?year=${encodeURIComponent(q('cmYear').value)}&semester=${encodeURIComponent(q('cmSemester').value)}&section=${encodeURIComponent(q('cmSection').value)}&program=${encodeURIComponent(q('cmProgram').value)}&join_years=${encodeURIComponent(q('cmJoin').value)}&limit=${encodeURIComponent(q('cmLimit').value)}`;
    q('cmXlsx').href = `/export/conflict-matrix.xlsx?year=${encodeURIComponent(q('cmYear').value)}&semester=${encodeURIComponent(q('cmSemester').value)}&section=${encodeURIComponent(q('cmSection').value)}&program=${encodeURIComponent(q('cmProgram').value)}&join_years=${encodeURIComponent(q('cmJoin').value)}&limit=${encodeURIComponent(q('cmLimit').value)}`;

    let res, data;
    try {
      ({ res, data } = await fetchJsonWithRetry(url));
    } catch (err) {
      q('cmMeta').textContent = T.networkErrorConflict;
      q('cmMeta').className = 'meta-banner meta-error meta-mono mb-14';
      btn.disabled = false;
      btn.innerHTML = '<span class="i i-sm" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M5 12h14M12 5l7 7-7 7"/></svg></span>' + T.run;
      return;
    }

    if (!res.ok || !Array.isArray(data.courses)) {
      toast(T.conflictMatrixFailed, false);
      q('cmMeta').textContent = data.error || T.conflictMatrixFailed;
      q('cmMeta').className = 'meta-banner meta-error meta-mono mb-14';
      btn.disabled = false;
      btn.innerHTML = '<span class="i i-sm" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M5 12h14M12 5l7 7-7 7"/></svg></span>' + T.run;
      return;
    }

    const courses = data.courses;
    const matrix = data.matrix;
    const n = courses.length;

    // Count non-zero off-diagonal conflicts
    let conflictCount = 0;
    for (let i = 0; i < n; i++) for (let j = i + 1; j < n; j++) if (matrix[i][j] > 0) conflictCount++;

    // Find max off-diagonal value for heat-map scaling
    let maxVal = 1;
    for (let i = 0; i < n; i++) for (let j = 0; j < n; j++) if (i !== j && matrix[i][j] > maxVal) maxVal = matrix[i][j];

    // Update metrics
    q('cmMetrics').classList.remove('d-none');
    q('cmStudentCount').textContent = data.student_count;
    q('cmCourseCount').textContent = n;
    q('cmConflictCount').textContent = conflictCount;

    /* Student count is the summary line's first figure and the filters are the
       inputs above, so the message is gone -- and the three consts that only
       fed it went with it. */
    q('cmMeta').textContent = '';
    q('cmMeta').className = 'meta-banner meta-info meta-mono mb-14 d-none';

    // Build matrix table
    let html = '<table class="cm-table"><thead><tr><th class="cm-corner"></th>';
    courses.forEach(c => {
      html += `<th class="cm-col-hdr"><span>${c}</span></th>`;
    });
    html += '</tr></thead><tbody>';

    courses.forEach((rowCourse, i) => {
      html += `<tr><th class="cm-row-hdr">${rowCourse}</th>`;
      matrix[i].forEach((val, j) => {
        if (i === j) {
          html += `<td class="cm-cell cm-diag">${val}</td>`;
        } else if (val === 0) {
          html += `<td class="cm-cell cm-zero">0</td>`;
        } else {
          const t = Math.min(val / maxVal, 1);
          /* teal → royal gradient: low=soft teal, high=deep royal */
          const r = Math.round(10 + (64 - 10) * t);
          const g = Math.round(142 - (142 - 86) * t);
          const b = Math.round(110 + (227 - 110) * t);
          const alpha = 0.12 + t * 0.65;
          const textColor = t > 0.45 ? '#fff' : 'var(--ink)';
          html += `<td class="cm-cell" style="background:rgba(${r},${g},${b},${alpha.toFixed(2)});color:${textColor}">${val}</td>`;
        }
      });
      html += '</tr>';
    });
    html += '</tbody></table>';

    q('cmMatrixWrap').innerHTML = html;
    toast(T.conflictMatrixLoaded, true);
    btn.disabled = false;
    btn.innerHTML = '<span class="i i-sm" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M5 12h14M12 5l7 7-7 7"/></svg></span>' + T.run;
  };

  q('elRun').onclick = async () => {
    if (!requireFields(['elCourse'], 'elMeta', T.eligibility)) return;
    const btn = q('elRun');
    btn.disabled = true;
    btn.innerHTML = '<span class="i i-sm" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/><polyline points="22 4 12 14.01 9 11.01"/></svg></span>' + T.checking;
    const url = `/report/course-eligibility/?course_code=${encodeURIComponent(q('elCourse').value)}&section=${encodeURIComponent(q('elSection').value)}&program=${encodeURIComponent(q('elProgram').value)}&join_years=${encodeURIComponent(q('elJoin').value)}&mode=${encodeURIComponent(q('elMode').value)}`;
    q('elCsv').href = `/export/course-eligibility.csv?course_code=${encodeURIComponent(q('elCourse').value)}&section=${encodeURIComponent(q('elSection').value)}&program=${encodeURIComponent(q('elProgram').value)}&join_years=${encodeURIComponent(q('elJoin').value)}&mode=${encodeURIComponent(q('elMode').value)}`;
    const tbody = document.querySelector('#elTable tbody');
    if (!tbody) return;

    let res, data;
    try {
      ({ res, data } = await fetchJsonWithRetry(url));
    } catch (err) {
      q('elMeta').textContent = preciseError(null, null, T.unableLoadEligibility, err);
      q('elMeta').className = 'meta-banner meta-danger';
      q('elSummary').classList.add('d-none');
      tbody.innerHTML = `<tr><td class="text-danger">${T.networkErrorEligibility}</td></tr>`;
      toast(T.eligibilityFailed, false);
      btn.disabled = false;
      btn.innerHTML = '<span class="i i-sm" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/><polyline points="22 4 12 14.01 9 11.01"/></svg></span>' + T.check;
      return;
    }
    if (!res.ok || !Array.isArray(data.per_program)) {
      q('elMeta').textContent = preciseError(res, data, T.failedLoadEligibility);
      q('elMeta').className = 'meta-banner meta-warn';
      q('elSummary').classList.add('d-none');
      tbody.innerHTML = `<tr><td class="text-danger">${T.failedLoadEligibility}</td></tr>`;
      btn.disabled = false;
      btn.innerHTML = '<span class="i i-sm" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/><polyline points="22 4 12 14.01 9 11.01"/></svg></span>' + T.check;
      return;
    }

    const eligibleIds = [];
    (data.per_program || []).forEach((p) => {
      (p.eligible_student_ids || []).forEach((sid) => eligibleIds.push(sid));
    });

    /* Was: `Course X • mode=Y • IDs=N` -- the same three values the summary
       line below writes, two lines later in this same function. */
    q('elMeta').textContent = '';
    q('elMeta').className = 'meta-banner meta-info d-none';
    q('elCount').textContent = String(eligibleIds.length);
    q('elModeBadge').textContent = T.modeLabel(data.strict_passed_only ? 'strict' : 'relaxed');
    q('elCourseBadge').textContent = String(data.course_code || '-');
    q('elSummary').classList.remove('d-none');
    if (q('elTableCnt')) q('elTableCnt').textContent = String(eligibleIds.length);

    tbody.innerHTML = eligibleIds.length
      ? eligibleIds.map((sid) => `<tr class="cr-row"><td><span class="cr-id">${sid}</span></td></tr>`).join('')
      : `<tr><td class="empty-note">${T.noEligibleIds}</td></tr>`;

    toast(T.eligibilityLoaded, true);
    btn.disabled = false;
    btn.innerHTML = '<span class="i i-sm" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/><polyline points="22 4 12 14.01 9 11.01"/></svg></span>' + T.check;
    paginateTable('elTable', 'elPager', 25);
  };

  function clearAdvisorFieldErrors() {
    ['advId','advName','advEmail','advDept'].forEach((id) => q(id)?.classList.remove('input-invalid'));
    ['advIdErr','advNameErr','advEmailErr','advDeptErr'].forEach((id) => {
      const el = q(id);
      if (!el) return;
      el.textContent = '';
      el.style.display = 'none';
    });
  }

  function setAdvisorFieldError(inputId, errId, msg) {
    const inp = q(inputId);
    const err = q(errId);
    if (inp) inp.classList.add('input-invalid');
    if (err) {
      err.textContent = msg;
      err.style.display = 'block';
    }
  }

  function mapAdvisorSaveErrorToFields(msg) {
    const m = String(msg || '').toLowerCase();
    if (m.includes('email')) {
      setAdvisorFieldError('advEmail', 'advEmailErr', T.emailInvalid);
      return true;
    }
    if (m.includes('advisor id') || m.includes('advisor_id')) {
      setAdvisorFieldError('advId', 'advIdErr', T.advisorIdInvalid);
      return true;
    }
    if (m.includes('department')) {
      setAdvisorFieldError('advDept', 'advDeptErr', T.deptRequired);
      return true;
    }
    if (m.includes('full_name') || m.includes('full name')) {
      setAdvisorFieldError('advName', 'advNameErr', T.nameRequired);
      return true;
    }
    return false;
  }

  ['advId','advName','advEmail','advDept'].forEach((id) => q(id)?.addEventListener('input', clearAdvisorFieldErrors));

  const advNames = q('advNameQuestion') ? window.NameQuestion.forInput(q('advName'), q('advNameQuestion')) : null;
  const advSaveBtn = q('advSave');
  if (advSaveBtn) advSaveBtn.onclick = async () => {
    clearAdvisorFieldErrors();
    const advisor_id = (q('advId').value || '').trim();
    const full_name = (q('advName').value || '').trim();
    const email = (q('advEmail').value || '').trim();
    const department = (q('advDept').value || '').trim();

    if (!advisor_id || !full_name || !email || !department) {
      if (!advisor_id) setAdvisorFieldError('advId', 'advIdErr', T.advisorIdReq);
      if (!full_name) setAdvisorFieldError('advName', 'advNameErr', T.fullNameReq);
      if (!email) setAdvisorFieldError('advEmail', 'advEmailErr', T.emailReq);
      if (!department) setAdvisorFieldError('advDept', 'advDeptErr', T.deptReqShort);
      q('advMeta').textContent = T.fixFieldsRetry;
      toast(T.advisorSaveFailed, false);
      return;
    }

    const emailOk = /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email);
    if (!emailOk) {
      setAdvisorFieldError('advEmail', 'advEmailErr', T.emailFormatError);
      q('advMeta').textContent = T.fixFieldsRetry;
      toast(T.advisorSaveFailed, false);
      return;
    }

    const btn = q('advSave');
    btn.disabled = true;
    btn.textContent = T.saving;

    try {
      const res = await fetch('/ops/advisors/upsert/', {
        method: 'POST',
        headers: csrfHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({ advisor_id, full_name, email, department, person: advNames.answer() }),
      });
      const data = await res.json();
      if (!res.ok) {
        const msg = preciseError(res, data, T.failedSaveAdvisor);
        mapAdvisorSaveErrorToFields(msg);
        q('advMeta').textContent = msg;
        if (data.question) advNames.ask(data.question);
        toast(T.advisorSaveFailed, false);
        return;
      }
      advNames.clear();
      q('advMeta').textContent = T.advisorSaved(advisor_id, full_name);
      toast(T.advisorSavedToast, true);
    } catch (err) {
      q('advMeta').textContent = preciseError(null, null, T.networkRequestFailed, err);
      toast(T.advisorSaveFailed, false);
    } finally {
      btn.disabled = false;
      btn.textContent = T.saveAdvisor;
    }
  };

  const advEnsureColumnBtn = q('advEnsureColumn');
  if (advEnsureColumnBtn) advEnsureColumnBtn.onclick = async () => {
    const btn = q('advEnsureColumn');
    btn.disabled = true;
    btn.textContent = T.enabling;
    try {
      const res = await fetch('/ops/advisors/ensure-students-column/', { method: 'POST', headers: csrfHeaders() });
      const data = await res.json();
      if (!res.ok) {
        q('advMeta').textContent = preciseError(res, data, T.enableFailed);
        toast(T.enableColumnFailed, false);
        return;
      }
      q('advMeta').textContent = data.added ? T.columnCreated : T.columnExists;
      toast(T.columnReady, true);
    } catch (err) {
      q('advMeta').textContent = preciseError(null, null, T.networkRequestFailed, err);
      toast(T.enableColumnFailed, false);
    } finally {
      btn.disabled = false;
      btn.textContent = T.enableColumn;
    }
  };

  /* ── Seed Advisors from Student Data: preview, then confirm ── */
  // The preview is the seed's dry run and writes nothing. The confirm sends back
  // the preview's fingerprint, so the server refuses a seed that is no longer the
  // one shown, with the shared first password typed twice; both fields are
  // cleared as soon as the request is built.
  let advSeedFingerprint = null;
  let advSeedNewAccounts = 0;
  let advSeedQuestions = [];
  const advSeedOutput = q('advSeedOutput');
  const advSeedConfirm = q('advSeedConfirm');
  const advSeedPassword = q('advSeedPassword');
  const advSeedPasswordAgain = q('advSeedPasswordAgain');

  function advSeedClearPasswords() {
    if (advSeedPassword) advSeedPassword.value = '';
    if (advSeedPasswordAgain) advSeedPasswordAgain.value = '';
  }

  function advSeedReset() {
    advSeedFingerprint = null;
    advSeedNewAccounts = 0;
    advSeedClearPasswords();
    if (q('advSeedQuestionsBox')) q('advSeedQuestionsBox').hidden = true;
    if (advSeedConfirm) advSeedConfirm.classList.add('d-none');
  }

  /* An answer makes one more sign-in, unless it names somebody who already has one. */
  function advSeedNeedsPassword(answers) {
    return advSeedNewAccounts > 0 || advSeedQuestions.some(question => {
      const answer = answers[question.key];
      const person = question.people.find(one => String(one.id) === answer);
      return Boolean(answer) && !(person && person.signs_in);
    });
  }

  function advSeedShowOutput(text) {
    advSeedOutput.textContent = text;
    advSeedOutput.classList.remove('d-none');
  }

  const advSeedBtn = q('advSeedBtn');
  const advSeedConfirmBtn = q('advSeedConfirmBtn');
  const advSeedCancelBtn = q('advSeedCancelBtn');
  if (advSeedBtn) advSeedBtn.onclick = async () => {
    advSeedReset();
    advSeedBtn.disabled = true;
    advSeedBtn.textContent = T.seedPreviewing;
    advSeedShowOutput(IS_AR ? 'جاري المعالجة...' : 'Processing...');

    try {
      const res = await fetch('/ops/advisors/seed/preview/', {
        method: 'POST',
        headers: csrfHeaders(),
      });
      const data = await res.json();
      if (!res.ok) {
        q('advMeta').textContent = preciseError(res, data, T.seedPreviewFailed);
        advSeedShowOutput(data.error || T.unknownError);
        toast(T.seedPreviewFailed, false);
        return;
      }
      advSeedShowOutput(data.output || '');
      if (!data.fingerprint) {
        q('advMeta').textContent = T.seedNothingToDo;
        return;
      }
      advSeedFingerprint = data.fingerprint;
      advSeedNewAccounts = Number(data.new_accounts) || 0;
      q('advSeedSummary').textContent = advSeedNewAccounts
        ? T.seedSummaryAccounts(advSeedNewAccounts)
        : T.seedSummaryNoAccounts;
      advSeedQuestions = Array.isArray(data.questions) ? data.questions : [];
      // An answer can make a sign-in too.
      q('advSeedPasswordRow').classList.toggle('d-none', !advSeedNewAccounts && !advSeedQuestions.length);
      window.NameQuestion.show(q('advSeedQuestions'), advSeedQuestions, { later: true });
      q('advSeedQuestionsBox').hidden = advSeedQuestions.length === 0;
      advSeedConfirm.classList.remove('d-none');
      q('advMeta').textContent = T.seedPreviewReady;
      (q('advSeedQuestions').querySelector('select') || (advSeedNewAccounts ? advSeedPassword : advSeedConfirmBtn)).focus();
    } catch (err) {
      q('advMeta').textContent = preciseError(null, null, T.networkRequestFailed, err);
      advSeedShowOutput(err.message || T.networkError);
      toast(T.seedPreviewFailed, false);
    } finally {
      advSeedBtn.disabled = false;
      advSeedBtn.textContent = T.seedPreview;
    }
  };

  if (advSeedConfirmBtn) advSeedConfirmBtn.onclick = async () => {
    if (!advSeedFingerprint) return;
    const password = advSeedPassword.value;
    const passwordAgain = advSeedPasswordAgain.value;
    const answers = window.NameQuestion.answers(q('advSeedQuestions'));
    if (advSeedNeedsPassword(answers) && !password) {
      q('advMeta').textContent = T.seedTypePassword;
      advSeedPassword.focus();
      return;
    }
    if (password !== passwordAgain) {
      q('advMeta').textContent = T.seedPasswordsDiffer;
      advSeedClearPasswords();
      advSeedPassword.focus();
      return;
    }
    const body = JSON.stringify({
      fingerprint: advSeedFingerprint,
      password,
      password_again: passwordAgain,
      answers,
    });
    advSeedClearPasswords();
    advSeedBtn.disabled = true;
    advSeedConfirmBtn.disabled = true;
    if (advSeedCancelBtn) advSeedCancelBtn.disabled = true;
    advSeedConfirmBtn.textContent = T.seedSeeding;

    try {
      const res = await fetch('/ops/advisors/seed/', {
        method: 'POST',
        headers: csrfHeaders({ 'Content-Type': 'application/json' }),
        body,
      });
      const data = await res.json();
      if (!res.ok) {
        if (res.status === 409) {
          advSeedReset();
          // The table on screen is the stale preview: take it away.
          advSeedOutput.textContent = '';
          advSeedOutput.classList.add('d-none');
          q('advMeta').textContent = T.seedStale;
        } else {
          q('advMeta').textContent = preciseError(res, data, T.seedFailedMeta);
        }
        toast(T.seedFailedToast, false);
        return;
      }
      advSeedReset();
      advSeedShowOutput(data.output || T.done);
      q('advMeta').textContent = T.seedSucceeded;
      toast(IS_AR ? 'تم بذر المرشدين' : 'Advisors seeded', true);
    } catch (err) {
      q('advMeta').textContent = preciseError(null, null, T.networkRequestFailed, err);
      toast(T.seedFailedToast, false);
    } finally {
      advSeedBtn.disabled = false;
      advSeedConfirmBtn.disabled = false;
      if (advSeedCancelBtn) advSeedCancelBtn.disabled = false;
      advSeedConfirmBtn.textContent = T.seedConfirm;
      // Still confirming (a refused password, a failed request): back to the
      // fields. Done or stale: back to the preview button.
      (advSeedFingerprint ? (advSeedNewAccounts ? advSeedPassword : advSeedConfirmBtn) : advSeedBtn).focus();
    }
  };

  if (advSeedPasswordAgain) advSeedPasswordAgain.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && advSeedConfirmBtn) advSeedConfirmBtn.click();
  });

  if (advSeedCancelBtn) advSeedCancelBtn.onclick = () => {
    advSeedReset();
    q('advMeta').textContent = T.seedCancelled;
  };

  const advAssignCsvBtn = q('advAssignCsvBtn');
  if (advAssignCsvBtn) advAssignCsvBtn.onclick = async () => {
    const csv_text = (q('advAssignCsv').value || '').trim();
    if (!csv_text) {
      q('advMeta').textContent = T.pasteCsvFirst;
      return;
    }

    const btn = q('advAssignCsvBtn');
    btn.disabled = true;
    btn.textContent = T.applying;
    try {
      const res = await fetch('/ops/advisors/assign-students/', {
        method: 'POST',
        headers: csrfHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({ csv_text }),
      });
      const data = await res.json();
      if (!res.ok) {
        q('advMeta').textContent = preciseError(res, data, T.csvMappingFailed);
        toast(T.mappingFailed, false);
        return;
      }
      q('advMeta').textContent = T.mappingApplied(data.updated, data.errors_count);
      toast(T.mappingAppliedToast, true);
    } catch (err) {
      q('advMeta').textContent = preciseError(null, null, T.networkRequestFailed, err);
      toast(T.mappingFailed, false);
    } finally {
      btn.disabled = false;
      btn.textContent = T.applyCsvMapping;
    }
  };

  const advAssignOneBtn = q('advAssignOneBtn');
  if (advAssignOneBtn) advAssignOneBtn.onclick = async () => {
    const sidRaw = (q('advAssignStudentId').value || '').trim();
    const aidRaw = (q('advAssignAdvisorId').value || '').trim();
    const sid = Number(sidRaw);

    if (!sidRaw || !Number.isInteger(sid) || sid <= 0 || !aidRaw) {
      q('advMeta').textContent = T.provideStudentAdvisor;
      toast(T.singleAssignFailed, false);
      return;
    }

    const btn = q('advAssignOneBtn');
    btn.disabled = true;
    btn.textContent = T.assigning;
    try {
      const res = await fetch('/ops/advisors/assign-students/', {
        method: 'POST',
        headers: csrfHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({ mappings: [{ student_id: sid, advisor_id: aidRaw }] }),
      });
      const data = await res.json();
      if (!res.ok) {
        q('advMeta').textContent = preciseError(res, data, T.failedAssignStudent);
        toast(T.singleAssignFailed, false);
        return;
      }
      q('advMeta').textContent = T.assignResult(sid, aidRaw, data.updated, data.errors_count);
      toast(T.studentAssigned, true);
    } catch (err) {
      q('advMeta').textContent = preciseError(null, null, T.networkRequestFailed, err);
      toast(T.singleAssignFailed, false);
    } finally {
      btn.disabled = false;
      btn.textContent = T.assignOne;
    }
  };

  function requestSidebarBadgeUpdate() {
    if (typeof window.updateSidebarBadges === 'function') {
      window.updateSidebarBadges();
    }
    document.dispatchEvent(new Event('dashboard:badges:update'));
  }

  function syncHighPriorityParity() {
    const semester = Number(q('hpSemester')?.value);
    if ((semester === 1 || semester === 2) && q('hpParity')) {
      q('hpParity').value = String(semester - 1);
    }
  }

  /* The report and both of its Excel buttons ask for what the filters say now. */
  function hpQuery() {
    const params = {
      year: 'hpYear', semester: 'hpSemester', section: 'hpSection', program: 'hpProgram',
      join_years: 'hpJoin', term_parity: 'hpParity', discount: 'hpDiscount',
      min_score: 'hpMinScore', top_k: 'hpTopK', studying_counts_as_passed: 'hpStudying',
      missing_other: 'hpOther',
    };
    return Object.entries(params)
      .map(([name, id]) => `${name}=${encodeURIComponent((q(id)?.value || '').trim())}`)
      .join('&');
  }

  /* 45 or 1445, one or more: as _parse_join_years reads them on the server. */
  function hpJoinYearsValid(value) {
    return value.split(/[,\u060c\s]+/).every((part) => /^\p{Nd}{0,7}$/u.test(part)
      && !/^(19|20|\u0661\u0669|\u0662\u0660)\p{Nd}{2}$/u.test(part));
  }

  /* What to say when graduation is asked about for a term that is neither running nor being planned, or ''. */
  function hpWrongTerm() {
    const other = q('hpOther');
    if (other?.value !== 'sooner') return '';
    const terms = other.dataset.terms.split(' ');
    const asked = [q('hpYear').value, q('hpSemester').value].map(Number);
    /* Digits of another keyboard are no Number: the server reads those. */
    if (asked.some(Number.isNaN)) return '';
    return terms.includes(asked.join('/')) ? '' : T.hpTermsOnly(terms);
  }

  /* An elective of the plan is named by the courses mapped to it. */
  const hpCourse = (x) => `${(x.electives || [x.course_code]).join('/')}(${Number(x.score).toFixed(2)})`;

  function hpCourses(courses) {
    if (!courses?.length) return '-';
    return courses.map((x, i) => {
      const elective = x.electives ? safeHtml` <span class="small text-secondary">${T.hpElective(x.course_code)}</span>` : '';
      return safeHtml`${i ? ', ' : ''}<bdi>${hpCourse(x)}</bdi>${elective}`;
    });
  }

  function hpOtherCell(courses, onlySooner) {
    if (!onlySooner || !courses?.length) return hpCourses(courses);
    return courses.map((x) => {
      const elective = x.electives ? [T.hpElective(x.course_code), ' • '] : '';
      const swap = x.needs_swap ? ` (${T.hpNeedsSwap})` : '';
      return safeHtml`<div><bdi>${hpCourse(x)}</bdi> <span class="small text-secondary">${elective}${T.hpSooner(Number(x.terms_sooner))}${swap}</span></div>`;
    });
  }

  function hpIsDefault(el) {
    if (el instanceof HTMLSelectElement) return el.options[el.selectedIndex]?.defaultSelected;
    /* The server takes its default for an empty box. */
    return !el.value.trim() || Number(el.value) === Number(el.defaultValue);
  }

  function syncHighPriorityFilters() {
    syncHighPriorityParity();
    const href = `/export/missing-high-priority.xlsx?${hpQuery()}`;
    ['hpXlsx', 'exHighPriorityXlsx'].forEach((id) => { if (q(id)) q(id).href = href; });
    const badge = document.querySelector('.hp-adv-defaults-badge');
    const advanced = ['hpDiscount', 'hpMinScore', 'hpTopK', 'hpStudying'].map(q).filter(Boolean);
    if (badge) badge.textContent = advanced.every(hpIsDefault) ? T.hpDefaults : T.hpChanged;
  }

  ['input', 'change'].forEach((type) => q('highpriority')?.addEventListener(type, syncHighPriorityFilters));
  /* Before the click that downloads: a value the browser filled in sends no event. */
  ['hpXlsx', 'exHighPriorityXlsx'].forEach((id) => q(id)?.addEventListener('click', syncHighPriorityFilters));
  syncHighPriorityFilters();

  q('hpRun').onclick = async () => {
    if (!requireFields(['hpYear','hpSemester'], 'hpMeta', T.highPriorityReport)) return;
    if (!hpJoinYearsValid(q('hpJoin').value)) {
      q('hpMeta').textContent = T.hpJoinYearsInvalid;
      toast(T.hpJoinYearsInvalid, false);
      return;
    }
    const wrongTerm = hpWrongTerm();
    if (wrongTerm) {
      q('hpMeta').textContent = wrongTerm;
      toast(wrongTerm, false);
      return;
    }
    syncHighPriorityFilters();
    const btn = q('hpRun');
    btn.disabled = true;
    btn.textContent = T.running;
    const url = `/report/missing-high-priority/?${hpQuery()}`;

    const tbody = document.querySelector('#hpTable tbody');
    if (!tbody) return;
    showSkeleton('hpTable', 5);

    let res, data;
    try {
      ({ res, data } = await fetchJsonWithRetry(url));
    } catch (err) {
      q('hpMeta').textContent = preciseError(null, null, T.networkRequestFailed, err);
      tbody.innerHTML = `<tr><td colspan="5" class="text-danger">${T.networkErrorReport}</td></tr>`;
      requestSidebarBadgeUpdate();
      toast(T.hpFailed, false);
      btn.disabled = false;
      btn.textContent = T.runReport;
      return;
    }
    if (!res.ok || !Array.isArray(data.items)) {
      q('hpMeta').textContent = preciseError(res, data, T.failedLoadReport);
      tbody.innerHTML = `<tr><td colspan="5" class="text-danger">${T.failedLoadReport}</td></tr>`;
      requestSidebarBadgeUpdate();
      btn.disabled = false;
      btn.textContent = T.runReport;
      return;
    }

    q('hpMeta').textContent = T.hpMeta(data.count, data.params?.discount, data.params?.min_score, data.params?.top_k_per_student);
    const onlySooner = data.params?.missing_other === 'sooner';
    if (onlySooner) q('hpMeta').textContent += ` • ${T.hpSoonerNote(data.params.most_hours)}`;
    const rows = data.items.map((r) => safeHtml`<tr><td>${r.student_id}</td><td>${r.program}</td><td>${hpCourses(r.missing_this_parity)}</td><td>${hpOtherCell(r.missing_other, onlySooner)}</td><td>${r.missing_total}</td></tr>`);
    tbody.innerHTML = String(rows.length ? safeHtml`${rows}` : safeHtml`<tr><td colspan="5" class="empty-note">${T.noFlaggedStudents}</td></tr>`);
    toast(T.hpLoaded, true);
    btn.disabled = false;
    btn.textContent = T.runReport;
    paginateTable('hpTable', 'hpPager', 25);
    requestSidebarBadgeUpdate();
  };

  async function copyLinkFrom(elId, label) {
    const el = q(elId);
    if (!el) return;
    const href = el.getAttribute('href') || '';
    if (!href || href === '#') return;
    const absolute = new URL(href, window.location.origin).toString();
    await navigator.clipboard.writeText(absolute);
    const scrapeMeta = q('scrapeMeta');
    if (scrapeMeta) scrapeMeta.textContent = T.linkCopied(label, absolute);
    toast(T.labelCopied(label), true);
  }

  const copyStudentBtn = q('copyStudentCsv');
  if (copyStudentBtn) {
    copyStudentBtn.onclick = async () => copyLinkFrom('studentCsvLink', T.studentCsvLink);
  }

  function syncExportCenterLinks() {
    const sid = q('studentIdInput')?.value || '';
    const year = q('batchYear')?.value || q('dbgYear')?.value || '';
    const sem = q('batchSemester')?.value || q('dbgSemester')?.value || '';
    q('exStudentCsv').href = sid && year !== '' && sem !== '' ? `/export/student.csv?student_id=${encodeURIComponent(sid)}&year=${encodeURIComponent(year)}&semester=${encodeURIComponent(sem)}&mode=${encodeURIComponent(q('studentRecommendationMode')?.value || 'strict')}` : '#';
    q('exAggregateCsv').href = `/export/aggregate.csv?year=${encodeURIComponent(q('batchYear')?.value || '')}&semester=${encodeURIComponent(q('batchSemester')?.value || '')}&program=${encodeURIComponent(q('batchProgram')?.value || '')}&section=${encodeURIComponent(q('batchSection')?.value || '')}&mode=${encodeURIComponent(q('batchMode')?.value || 'strict')}`;
    q('exPlanCsv').href = sid ? `/export/student-plan.csv?student_id=${encodeURIComponent(sid)}` : '#';
    q('exDebugCsv').href = `/export/recommendation-debug.csv?year=${encodeURIComponent(q('dbgYear')?.value || '')}&semester=${encodeURIComponent(q('dbgSemester')?.value || '')}&section=${encodeURIComponent(q('dbgSection')?.value || '')}&program=${encodeURIComponent(q('dbgProgram')?.value || '')}&join_years=${encodeURIComponent(q('dbgJoin')?.value || '')}&limit=${encodeURIComponent(q('dbgLimit')?.value || '')}`;
    q('exEligibilityCsv').href = `/export/course-eligibility.csv?course_code=${encodeURIComponent(q('elCourse')?.value || '')}&section=${encodeURIComponent(q('elSection')?.value || '')}&program=${encodeURIComponent(q('elProgram')?.value || '')}&join_years=${encodeURIComponent(q('elJoin')?.value || '')}&mode=${encodeURIComponent(q('elMode')?.value || 'strict')}`;
    q('exAdvisorCsv').href = '/advisor-portfolio/';  // portfolio is now standalone
    syncHighPriorityFilters();
    requestSidebarBadgeUpdate();
  }

  document.querySelectorAll('.ex-copy').forEach((b) => {
    b.addEventListener('click', async () => {
      const id = b.getAttribute('data-link-id') || '';
      if (!id) return;
      await copyLinkFrom(id, T.exportLink);
    });
  });

  ['studentIdInput','studentRecommendationMode','batchYear','batchSemester','batchProgram','batchSection','batchMode','dbgYear','dbgSemester','dbgSection','dbgProgram','dbgJoin','dbgLimit','dbgMode','cmYear','cmSemester','cmSection','cmProgram','cmJoin','cmLimit','elCourse','elSection','elProgram','elJoin','elMode','hpYear','hpSemester','hpSection','hpProgram','hpJoin','hpParity','hpDiscount','hpMinScore','hpTopK','hpStudying','hpOther'].forEach((id) => {
    const el = q(id);
    if (el) el.addEventListener('change', syncExportCenterLinks);
  });
  syncExportCenterLinks();

  q('elCopyIds')?.addEventListener('click', async () => {
    // A second click inside the 1.5s "Copied" flash would save the flash as
    // the label and leave the button reading "Copied" for good.
    if (q('elCopyIds').classList.contains('copied')) return;
    // Scrape every eligible ID from the table (paginateTable only hides rows, so all are in the DOM).
    const ids = Array.from(document.querySelectorAll('#elTable .cr-id'))
      .map((el) => el.textContent.trim())
      .filter(Boolean);
    if (!ids.length) { toast(T.noIdsToCopy, false); return; }
    const text = ids.join('\n'); // Group Availability parses any non-digit separator; newline = one ID per line.
    try {
      await navigator.clipboard.writeText(text);
    } catch (e) {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.focus();
      ta.select();
      try { document.execCommand('copy'); } finally { ta.remove(); }
    }
    const btn = q('elCopyIds');
    const orig = btn.innerHTML;
    btn.classList.add('copied');
    btn.innerHTML = '<span class="i i-sm" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/><polyline points="22 4 12 14.01 9 11.01"/></svg></span>' + T.copied;
    setTimeout(() => { btn.innerHTML = orig; btn.classList.remove('copied'); }, 1500);
    toast(T.idsCopied(ids.length), true);
  });

  function exportMissingFields(href) {
    if (!href || href.endsWith('#')) return [T.requiredFilters];
    try {
      const u = new URL(href, window.location.origin);
      const p = u.searchParams;
      if (u.pathname.includes('/export/aggregate.csv')) {
        const out = [];
        if (!p.get('year')) out.push('year');
        if (!p.get('semester')) out.push('semester');
        return out;
      }
      if (u.pathname.includes('/export/student.csv') || u.pathname.includes('/export/student-plan.csv')) {
        return !p.get('student_id') ? ['student_id'] : [];
      }
      if (u.pathname.includes('/export/recommendation-debug.csv')) {
        const out = [];
        if (!p.get('year')) out.push('year');
        if (!p.get('semester')) out.push('semester');
        return out;
      }
      if (u.pathname.includes('/export/course-eligibility.csv')) {
        return !p.get('course_code') ? ['course_code'] : [];
      }
      if (u.pathname.includes('/export/students-by-advisor.csv')) {
        return !p.get('advisor_id') ? ['advisor_id'] : [];
      }
      if (u.pathname.includes('/export/missing-high-priority.xlsx')) {
        const out = [];
        if (!p.get('year')) out.push('year');
        if (!['1', '2'].includes(p.get('semester'))) out.push('semester');
        if (!hpJoinYearsValid(p.get('join_years') || '')) out.push('join_years');
        return out;
      }
      return [];
    } catch {
      return [T.requiredFilters];
    }
  }

  [
    'studentCsvLink','batchCsv','spCsv','dbgCsv','elCsv','hpXlsx',
    'exStudentCsv','exAggregateCsv','exPlanCsv','exDebugCsv','exEligibilityCsv','exAdvisorCsv','exHighPriorityXlsx'
  ].forEach((id) => {
    const a = q(id);
    if (!a || !(a instanceof HTMLAnchorElement)) return;
    a.addEventListener('click', (ev) => {
      const wrongTerm = a.pathname === '/export/missing-high-priority.xlsx' && hpWrongTerm();
      if (wrongTerm) {
        ev.preventDefault();
        toast(wrongTerm, false);
        return;
      }
      const missing = exportMissingFields(a.href);
      if (missing.length) {
        ev.preventDefault();
        toast(T.exportBlocked(missing.map(T.exportField).join(T.listSep)), false);
        return;
      }
      // Let the browser handle download directly to preserve server filename.
      window.location.href = a.href;
      ev.preventDefault();
    });
  });

  const scrapeRefreshButton = q('scrapeRefresh');
  if (scrapeRefreshButton) scrapeRefreshButton.onclick = refreshScrapeStatus;

  /* ─────────────────────────────────────────────────────────────
     SKELETON ENGINE
  ───────────────────────────────────────────────────────────── */
  function showSkeleton(tableId, colCount = 4, rowCount = 4) {
    const table = document.getElementById(tableId);
    if (!table) return;
    const tbody = table.querySelector('tbody');
    if (!tbody) return;
    const widths = ['40%','70%','55%','80%','45%','65%','35%','75%'];
    tbody.innerHTML = Array.from({ length: rowCount }, () =>
      `<tr class="skel-row">${Array.from({ length: colCount }, (_, i) =>
        `<td><div class="skel-cell" style="width:${widths[(i * 3 + Math.floor(Math.random()*3)) % widths.length]}"></div></td>`
      ).join('')}</tr>`
    ).join('');
  }

  /* ─────────────────────────────────────────────────────────────
     KEYBOARD SHORTCUT HELP  (?  key)
  ───────────────────────────────────────────────────────────── */
  document.addEventListener('keydown', e => {
    if (e.key !== '?' || e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA') return;
    const existing = document.getElementById('kbd-help-overlay');
    if (existing) { existing.remove(); return; }

    const overlay = document.createElement('div');
    overlay.id = 'kbd-help-overlay';
    overlay.className = 'kbd-help-backdrop';
    overlay.innerHTML = `
      <div class="kbd-help-box">
        <h3>${T.kbShortcuts}</h3>
        <div class="kbd-row"><span class="kbd-desc">${T.kbOpenSearch}</span><span class="kbd-key"><kbd>⌘</kbd><kbd>K</kbd></span></div>
        <div class="kbd-row"><span class="kbd-desc">${T.kbCloseDialog}</span><span class="kbd-key"><kbd>Esc</kbd></span></div>
        <div class="kbd-row"><span class="kbd-desc">${T.kbShowHelp}</span><span class="kbd-key"><kbd>?</kbd></span></div>
        <div class="kbd-row"><span class="kbd-desc">${T.kbSortColumn}</span><span class="kbd-desc">${T.kbClickHeader}</span></div>
      </div>`;
    document.body.appendChild(overlay);
    overlay.addEventListener('click', e => { if (e.target === overlay) overlay.remove(); });
    document.addEventListener('keydown', function closeHelp(e) {
      if (e.key === 'Escape' || e.key === '?') { overlay.remove(); document.removeEventListener('keydown', closeHelp); }
    }, { once: false });
  });

  /* ── Client-side table pagination ── */
  function paginateTable(tableId, pagerId, perPage) {
    perPage = perPage || 25;
    const table = document.getElementById(tableId);
    const pager = document.getElementById(pagerId);
    if (!table || !pager) return;

    const tbody = table.querySelector('tbody');
    if (!tbody) return;

    const allRows = Array.from(tbody.querySelectorAll('tr'));
    /* If the table shows an empty-state / empty-note placeholder, or has 0 real data rows, hide pager */
    const hasEmpty = allRows.length <= 1 && (
      tbody.querySelector('.empty-state, .empty-note, .ap-empty') ||
      allRows.length === 0
    );
    if (hasEmpty) { pager.innerHTML = ''; return; }

    const totalRows = allRows.length;
    /* Hide pager entirely when total rows fit within default page size */
    if (totalRows <= perPage) { pager.innerHTML = ''; return; }

    let currentPage = 1;
    let rowsPerPage = perPage;

    function render() {
      const total = totalRows;
      const totalPages = rowsPerPage === 0 ? 1 : Math.ceil(total / rowsPerPage);
      if (currentPage > totalPages) currentPage = totalPages;
      if (currentPage < 1) currentPage = 1;

      const start = rowsPerPage === 0 ? 0 : (currentPage - 1) * rowsPerPage;
      const end = rowsPerPage === 0 ? total : Math.min(start + rowsPerPage, total);

      allRows.forEach((row, i) => {
        row.style.display = (i >= start && i < end) ? '' : 'none';
      });

      const showStart = total === 0 ? 0 : start + 1;
      const showEnd = end;
      const isAr = typeof IS_AR !== 'undefined' && IS_AR;
      const prevLabel = isAr ? 'السابق' : 'Prev';
      const nextLabel = isAr ? 'التالي' : 'Next';
      const pageLabel = isAr ? '\u0635\u0641\u062D\u0629' : 'Page';
      const ofLabel = isAr ? '\u0645\u0646' : 'of';
      const showingLabel = isAr ? '\u0639\u0631\u0636' : 'Showing';
      const allLabel = isAr ? '\u0627\u0644\u0643\u0644' : 'All';

      pager.innerHTML =
        '<span class="tbl-pager-info">' + showingLabel + ' ' + showStart + '\u2013' + showEnd + ' ' + ofLabel + ' ' + total + '</span>' +
        '<span class="tbl-pager-nav d-flex align-items-center" style="gap:8px">' +
          '<button type="button" class="tbl-pg-prev" ' + (currentPage <= 1 ? 'disabled' : '') + ' aria-label="' + prevLabel + '">\u2039 ' + prevLabel + '</button>' +
          '<span class="tbl-pg-num">' + pageLabel + ' ' + currentPage + ' ' + ofLabel + ' ' + totalPages + '</span>' +
          '<button type="button" class="tbl-pg-next" ' + (currentPage >= totalPages ? 'disabled' : '') + ' aria-label="' + nextLabel + '">' + nextLabel + ' \u203A</button>' +
        '</span>' +
        '<span class="tbl-pager-size d-flex align-items-center" style="gap:4px">' +
          '<label for="' + pagerId + 'Sel" style="margin:0;font-weight:400">' + (isAr ? '\u0635\u0641\u0648\u0641' : 'Rows') + ':</label>' +
          '<select id="' + pagerId + 'Sel" aria-label="' + T.rowsPerPage + '">' +
            '<option value="10"' + (rowsPerPage === 10 ? ' selected' : '') + '>10</option>' +
            '<option value="25"' + (rowsPerPage === 25 ? ' selected' : '') + '>25</option>' +
            '<option value="50"' + (rowsPerPage === 50 ? ' selected' : '') + '>50</option>' +
            '<option value="0"' + (rowsPerPage === 0 ? ' selected' : '') + '>' + allLabel + '</option>' +
          '</select>' +
        '</span>';

      const prevBtn = pager.querySelector('.tbl-pg-prev');
      const nextBtn = pager.querySelector('.tbl-pg-next');
      const sel = pager.querySelector('select');

      if (prevBtn) prevBtn.onclick = function() { if (currentPage > 1) { currentPage--; render(); } };
      if (nextBtn) nextBtn.onclick = function() { if (currentPage < totalPages) { currentPage++; render(); } };
      if (sel) sel.onchange = function() { rowsPerPage = parseInt(sel.value, 10); currentPage = 1; render(); };
    }

    render();
  }

  /* Wire up sortable tables (provided by shared-ux.js) */
  wireSortableTable('batchTable');
  wireSortableTable('preTable');
  wireSortableTable('planTable');
  document.querySelectorAll('#planTabs [data-plan-tab]').forEach((btn) => {
    btn.addEventListener('click', () => selectPlanTab(btn.dataset.planTab));
  });
  wireSortableTable('planPrereqTable');
  wireSortableTable('dbgTable');
  wireSortableTable('elTable');
  wireSortableTable('exportsTable');
  wireSortableTable('hpTable');

  const hashTargetRaw = (window.location.hash || '').replace('#', '');
  /* Redirect hash routes for panels that moved to standalone pages */
  const standaloneRedirects = { advisorportfolio: '/advisor-portfolio/', advisors: '/advisor-portfolio/', usermgmt: '/user-management/', dbadmin: '/db-admin/' };
  if (standaloneRedirects[hashTargetRaw]) { window.location.href = standaloneRedirects[hashTargetRaw]; }
  const hashTarget = hashTargetRaw;
  // If the form was submitted (student_id in query string), force student panel
  const urlParams = new URLSearchParams(window.location.search);
  const inferredPanel = urlParams.has('student_id') ? 'student' : null;
  const startPanel = hashTarget || inferredPanel;
  if (startPanel && document.getElementById(startPanel)) {
    activatePanel(startPanel);
  } else {
    // Default to overview panel when no hash is present
    activatePanel('overview');
  }

  window.addEventListener('hashchange', () => {
    const raw = (window.location.hash || '').replace('#', '');
    if (standaloneRedirects[raw]) { window.location.href = standaloneRedirects[raw]; return; }
    const target = raw || inferredPanel || 'overview';
    if (document.getElementById(target)) {
      activatePanel(target);
    }
  });

  if (scrapePanel) {
    syncScrapeSourceUi();
    refreshScrapeStatus();
  }
  /* -- User Management JS → moved to standalone page at /user-management/ -- */

  /* ═══════════════════════════════════════════════════════════════
     ENHANCEMENT JS — Student Context, Issues 14/15/20/28
     ═══════════════════════════════════════════════════════════════ */

  /* ── Student Context Sidebar: populate when student plan loads ── */
  (() => {
    const sidebar = q('studentCtxSidebar');
    if (!sidebar) return;

    function updateStudentCtx() {
      if (!studentPlanData) {
        sidebar.classList.add('hidden');
        return;
      }
      sidebar.classList.remove('hidden');

      const d = studentPlanData;
      const s = d.summary || {};
      q('studentCtxId').textContent = d.student_id || '--';
      q('studentCtxProgram').textContent = d.program || '--';
      q('studentCtxGpa').textContent = d.gpa != null ? String(Number(d.gpa).toFixed(2)) : '--';

      const passed = Number(s.passed || 0);
      const studying = Number(s.studying || 0);
      const canReg = Number(s.not_taken_can_register || 0);
      const locked = Number(s.not_taken_locked || 0);
      const total = passed + studying + canReg + locked;

      /* Credits: derive from courses if available */
      const allCourses = (d.terms || []).flatMap(t => t.courses || []);
      const earnedCredits = allCourses.filter(c => c.status === 'passed').reduce((a, c) => a + (Number(c.credit_hours) || 0), 0);
      const totalCredits = allCourses.reduce((a, c) => a + (Number(c.credit_hours) || 0), 0);

      q('studentCtxEarned').textContent = String(earnedCredits) + ' ' + T.ch;
      q('studentCtxRemaining').textContent = String(totalCredits - earnedCredits) + ' ' + T.ch;
      q('studentCtxPrereqMet').textContent = String(passed);
      q('studentCtxPrereqPending').textContent = String(locked);

      const profileLink = q('studentCtxFullProfile');
      if (profileLink && d.student_id) {
        profileLink.href = `/planner/?student=${d.student_id}`;
        profileLink.classList.remove('d-none');
      }
    }

    /* Watch the student plan meta for changes to know when data loaded */
    const meta = q('studentPlanMeta');
    if (meta) {
      new MutationObserver(updateStudentCtx).observe(meta, { childList: true, characterData: true, subtree: true });
    }
  })();

  /* Issue #14 double-click wrapper removed — dlg.confirm() already provides
     a proper confirmation dialog before starting the scrape. */

  /* ── Issue #15: Export button loading state ── */
  (() => {
    const exportIds = [
      'exStudentCsv', 'exAggregateCsv', 'exPlanCsv', 'exDebugCsv',
      'exEligibilityCsv', 'exAdvisorCsv', 'exHighPriorityXlsx',
      'batchCsv', 'dbgCsv', 'elCsv', 'hpXlsx', 'spCsvExport'
    ];
    exportIds.forEach(id => {
      const el = q(id);
      if (!el) return;
      el.addEventListener('click', () => {
        /* Only add loading state if the link actually has a valid href */
        const href = el.getAttribute('href') || '';
        if (!href || href === '#') return;
        el.classList.add('ux-loading');
        el.style.pointerEvents = 'none';
        setTimeout(() => {
          el.classList.remove('ux-loading');
          el.style.pointerEvents = '';
        }, 3000);
      });
    });
  })();

  /* ── Issue #20: Batch progress indicator ── */
  (() => {
    const origRunBatch = q('runBatch');
    if (!origRunBatch) return;
    const progressWrap = q('batchProgressWrap');
    const progressBar = q('batchProgressBar');
    if (!progressWrap || !progressBar) return;

    let batchProgressInterval = null;

    const origOnClick = origRunBatch.onclick;
    origRunBatch.onclick = async (e) => {
      /* Show progress bar */
      progressWrap.classList.remove('d-none');
      progressBar.style.width = '0%';
      let pct = 0;
      batchProgressInterval = setInterval(() => {
        pct += Math.random() * 12 + 3;
        if (pct > 90) pct = 90;
        progressBar.style.width = pct + '%';
      }, 300);

      if (origOnClick) await origOnClick.call(origRunBatch, e);

      /* Complete progress */
      clearInterval(batchProgressInterval);
      progressBar.style.width = '100%';
      setTimeout(() => {
        progressWrap.classList.add('d-none');
        progressBar.style.width = '0%';
      }, 600);
    };
  })();

  /* ── Issue #28: Scrape terminal expand/collapse toggle ── */
  (() => {
    const toggleBtn = q('scrapeTermToggle');
    const termBody = q('scrapeOut');
    const label = q('scrapeTermToggleLabel');
    if (!toggleBtn || !termBody) return;

    toggleBtn.addEventListener('click', () => {
      const isExpanded = termBody.classList.toggle('expanded');
      if (label) label.textContent = IS_AR
        ? (isExpanded ? 'تصغير' : 'توسيع')
        : (isExpanded ? 'Collapse' : 'Expand');
    });
  })();
